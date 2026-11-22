"""Survey: what do the printed plan details give the hole and weld proposals? (M2.3 follow-up)

Runs ``detail_proposals`` over every printed detail it is given and reports, per detail, what is
printed and what is not.  It READS ONLY: it builds no ``SuppliedHoleDetail``, no weld record and no
confirmation, and nothing here is wired into a pipeline.

* A detail "has a hole note" only when ONE note prints both a hole count and a hole diameter, by
  the same rule ``propose_hole_detail`` uses (a bolt count such as 2/M16 is never a hole count).
* A detail "has a weld size" only when a note prints a fillet with a size, by the rule
  ``propose_weld_record`` uses.  Welding words anywhere in the detail (including general notes)
  are listed as mentions, with whether a size is printed beside them.
* Chains are not chosen here: which printed chain runs along a plate's length or width is a
  person's statement, so the survey never builds a ``HoleProposal`` from guessed chains.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from app.cad_engine.detail_proposals import (
    _WELD_SIZE, HoleProposal, Refusal, WeldProposal, propose_hole_detail, propose_weld_record)

__all__ = ["survey_detail", "survey_details", "NOT_PRINTED", "summarise"]

NOT_PRINTED = "NOT PRINTED"

_WELD_WORDS = re.compile(r"\bweld(?:ed|ing|s)?\b|\bfillet\b|\bCFW\b|\bFW\b|\bFWAR\b|\bbutt\b", re.I)
_PLATE_WORDS = re.compile(r"\bplate\b|\bstiffener\b|\bPL\b|\bcleat\b|\bangle\b", re.I)
_GAUGE_WORDS = re.compile(r"\bgauge\b", re.I)
_HOLE_REFUSALS = ("HOLE COUNT NOT PRINTED", "HOLE DIAMETER NOT PRINTED",
                  "THE NOTE PRINTS MORE THAN ONE HOLE")


def _text(item: Any) -> str:
    return " ".join(str(getattr(item, "text", "")).split())


def _dimension_indexes(items: Sequence[Any]) -> list[int]:
    return [i for i, it in enumerate(items) if getattr(it, "kind", None) == "dimension"]


def _hole_note_printed(detail: Any, index: int, dims: list[int]) -> tuple[bool, tuple[str, ...]]:
    """True when the note prints a hole count AND diameter (judged by the proposal's own rule)."""
    a = dims[0] if dims else index
    b = dims[1] if len(dims) > 1 else a
    result = propose_hole_detail(detail, "SURVEY", hole_note_item=index,
                                 length_chain_item=a, width_chain_item=b)
    if isinstance(result, HoleProposal):
        return True, ()
    reasons = tuple(r for r in result.reasons if r.startswith(_HOLE_REFUSALS))
    return (not reasons), reasons


def survey_detail(detail: Any) -> dict[str, Any]:
    items = list(getattr(detail, "items", None) or ())
    dims = _dimension_indexes(items)
    hole_notes: list[dict[str, Any]] = []
    hole_misses: list[str] = []
    weld_notes: list[dict[str, Any]] = []
    weld_mentions: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        kind, text = getattr(it, "kind", None), _text(it)
        if kind == "note":
            ok, reasons = _hole_note_printed(detail, i, dims)
            if ok:
                hole_notes.append({"item": i, "text": text})
            elif text:
                hole_misses.append(text)
            weld = propose_weld_record(detail, weld_note_item=i)
            if isinstance(weld, WeldProposal):
                weld_notes.append({"item": i, "text": text, "size_mm": weld.size_mm,
                                   "side": weld.side or NOT_PRINTED})
        if _WELD_WORDS.search(text):
            weld_mentions.append({"item": i, "kind": kind, "text": text,
                                  "size_printed": bool(_WELD_SIZE.search(text))})
    bolts = [{"item": i, "text": _text(it), "value": getattr(it, "value", None)}
             for i, it in enumerate(items) if getattr(it, "kind", None) == "bolt"]
    plates = [{"item": i, "text": _text(it)} for i, it in enumerate(items)
              if _PLATE_WORDS.search(_text(it)) and getattr(it, "kind", None) != "dimension"]
    gauge = [{"item": i, "text": _text(it)} for i, it in enumerate(items)
             if _GAUGE_WORDS.search(_text(it))]
    chains = [{"item": i, "text": _text(items[i]), "value": getattr(items[i], "value", None)}
              for i in dims]
    return {
        "detail_id": getattr(detail, "detail_id", None),
        "sheet": getattr(detail, "sheet", None),
        "title": getattr(detail, "title", None),
        "hole_note_with_count_and_diameter": hole_notes,
        "hole_count": "PRINTED" if hole_notes else NOT_PRINTED,
        "hole_diameter": "PRINTED" if hole_notes else NOT_PRINTED,
        "weld_size": weld_notes if weld_notes else NOT_PRINTED,
        "weld_side": ([w["side"] for w in weld_notes] if weld_notes else NOT_PRINTED),
        "weld_length": NOT_PRINTED if not weld_notes else "READ ONLY WHEN A PERSON PICKS IT",
        "weld_mentions": weld_mentions,
        "bolt_notes": bolts,
        "plate_and_stiffener_words": plates,
        "gauge_words": gauge,
        "printed_chains": chains,
        "proposal_possible": bool(hole_notes) or bool(weld_notes),
    }


def survey_details(details: Sequence[Any]) -> list[dict[str, Any]]:
    return [survey_detail(d) for d in details]


def summarise(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    return {
        "details": n,
        "with_hole_count_and_diameter": sum(1 for r in rows if r["hole_note_with_count_and_diameter"]),
        "with_weld_size": sum(1 for r in rows if isinstance(r["weld_size"], list)),
        "with_any_weld_word": sum(1 for r in rows if r["weld_mentions"]),
        "weld_mentions_with_size": sum(1 for r in rows for m in r["weld_mentions"] if m["size_printed"]),
        "with_bolt_note": sum(1 for r in rows if r["bolt_notes"]),
        "with_gauge_words": sum(1 for r in rows if r["gauge_words"]),
        "proposal_possible": sum(1 for r in rows if r["proposal_possible"]),
    }
