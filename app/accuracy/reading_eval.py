"""Reading test: score a reading of connection details against an answer key.

An answer key lists, per printed detail, the facts a correct reading must contain (``facts``) and things a
reading must NOT attach to that detail (``forbidden``: a neighbouring detail's label, a timber size read as steel).
A *reading* is ``{"<detail number>": [item, ...]}`` where an item is one of

    {"kind": "section",  "designation": "250UC73"}
    {"kind": "plate",    "dims_mm": [250, 240, 10]}          # plate, cleat, flat, stiffener: any printed dimensions
    {"kind": "fastener", "size": "M20", "qty": 4, "grade": "8.8/S"}   # bolt, anchor, screw
    {"kind": "weld",     "size_mm": 6, "type": "fillet"}
    {"kind": "timber",   ...}                                  # never scored as steel

Scoring is exact and mechanical, so two readers can be compared on the same sheet:

* a fact is FOUND when one item of the same kind matches every field the fact states (a plate's dimensions as a
  multiset; a fastener's size, and its quantity and grade when the key gives them);
* a FORBIDDEN hit is an item that matches a forbidden entry: the mistake that put M45 and a timber joist on sheets;
* items matching neither are counted as UNKEYED.  They are not errors (the key lists the clear facts, not every
  note on the detail), so no precision figure is claimed.

The key is itself a reading by Claude that no person has confirmed; the score measures agreement with that key.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = ["load_key", "score_detail", "score_reading", "rows_to_reading", "render_markdown", "KeyError_"]

_FASTENER_KINDS = {"fastener", "bolt", "anchor", "screw"}
_PLATE_KINDS = {"plate", "cleat", "flat", "stiffener"}


class KeyError_(ValueError):
    """A malformed answer key."""


def load_key(path: str | Path) -> dict[str, Any]:
    key = json.loads(Path(path).read_text())
    details = key.get("details")
    if not isinstance(details, Mapping) or not details:
        raise KeyError_("an answer key needs a non-empty 'details' mapping")
    for number, detail in details.items():
        if not detail.get("facts"):
            raise KeyError_(f"detail {number} has no facts")
        for fact in (*detail["facts"], *detail.get("forbidden", [])):
            if _family(fact) is None:
                raise KeyError_(f"detail {number}: unknown kind in {fact!r}")
    return key


def _family(item: Mapping[str, Any]) -> str | None:
    kind = str(item.get("kind") or "").lower()
    if kind in _FASTENER_KINDS:
        return "fastener"
    if kind in _PLATE_KINDS:
        return "plate"
    return kind if kind in ("section", "weld", "timber") else None


def _text(value: Any) -> str:
    return re.sub(r"[\s_\-]+", "", str(value or "")).upper()


def _numbers(values: Any) -> tuple[float, ...]:
    if isinstance(values, (int, float)) and not isinstance(values, bool):
        values = [values]
    out = []
    for v in values if isinstance(values, (list, tuple)) else []:
        try:
            if not isinstance(v, bool):
                out.append(round(float(v), 2))
        except (TypeError, ValueError):
            continue
    return tuple(sorted(out))


def _matches(fact: Mapping[str, Any], item: Mapping[str, Any]) -> bool:
    family = _family(fact)
    if family is None or _family(item) != family:
        return False
    if family == "section":
        return _text(fact.get("designation")) == _text(item.get("designation")).replace("MM", "")
    if family == "plate":
        return bool(_numbers(fact.get("dims_mm"))) and _numbers(fact.get("dims_mm")) == _numbers(item.get("dims_mm"))
    if family == "fastener":
        if _text(fact.get("size")) != _text(item.get("size")):
            return False
        if fact.get("qty") is not None and fact["qty"] != item.get("qty"):
            return False
        return not fact.get("grade") or _text(fact["grade"]) == _text(item.get("grade"))
    if family == "weld":
        if fact.get("size_mm") is not None and _numbers(fact["size_mm"]) != _numbers(item.get("size_mm")):
            return False
        return not fact.get("type") or _text(fact["type"]) in _text(item.get("type"))
    return False


def _label(fact: Mapping[str, Any]) -> str:
    family = _family(fact)
    if family == "section":
        return f"section {fact.get('designation')}"
    if family == "plate":
        return "plate " + " x ".join(f"{n:g}" for n in sorted(_numbers(fact.get("dims_mm")), reverse=True))
    if family == "fastener":
        qty = f"{fact['qty']}-" if fact.get("qty") is not None else ""
        return f"fastener {qty}{fact.get('size')}" + (f" {fact['grade']}" if fact.get("grade") else "")
    return f"weld {fact.get('size_mm') if fact.get('size_mm') is not None else ''} {fact.get('type') or ''}".strip()


def score_detail(items: Sequence[Mapping[str, Any]], detail: Mapping[str, Any]) -> dict[str, Any]:
    items = [i for i in items if isinstance(i, Mapping)]
    facts, forbidden = list(detail["facts"]), list(detail.get("forbidden", []))
    found = [f for f in facts if any(_matches(f, i) for i in items)]
    missed = [f for f in facts if f not in found]
    hits = [f for f in forbidden if any(_matches(f, i) for i in items)]
    unkeyed = [i for i in items if _family(i) not in (None, "timber")
               and not any(_matches(f, i) for f in (*facts, *forbidden))]
    return {"facts": len(facts), "found": len(found), "missed": [_label(f) for f in missed],
            "forbidden_hits": [_label(f) for f in hits], "unkeyed": len(unkeyed)}


def score_reading(reading: Mapping[str, Sequence[Mapping[str, Any]]], key: Mapping[str, Any]) -> dict[str, Any]:
    per = {number: score_detail(reading.get(number) or reading.get(str(number)) or [], detail)
           for number, detail in key["details"].items()}
    facts = sum(d["facts"] for d in per.values())
    found = sum(d["found"] for d in per.values())
    return {
        "details": per,
        "summary": {
            "details": len(per), "facts": facts, "found": found,
            "recall": round(found / facts, 3) if facts else None,
            "forbidden_hits": sum(len(d["forbidden_hits"]) for d in per.values()),
            "details_fully_right": sum(1 for d in per.values() if d["found"] == d["facts"] and not d["forbidden_hits"]),
            "details_with_nothing_read": sum(1 for n in per if not (reading.get(n) or reading.get(str(n)))),
            "unkeyed_items": sum(d["unkeyed"] for d in per.values()),
        },
    }


def _first_number(value: Any) -> float | None:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*$", str(value if value is not None else ""))
    return float(m.group(1)) if m else None


def rows_to_reading(rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """SteelSpec connection rows (bolt_rows / weld_rows / plate_rows) as a reading, so a stored read can be scored.

    Only printed values count: a grade or hole filled from an assumed rule is left out.
    """
    out: dict[str, list[dict[str, Any]]] = {}

    def number_of(row: Mapping[str, Any]) -> str | None:
        m = re.match(r"^\s*(\d+)\s*/", str(row.get("detail") or ""))
        return m.group(1) if m else None

    for row in rows.get("plate_rows", []):
        n = number_of(row)
        dims = [v for v in (_first_number(row.get(k)) for k in ("thickness", "width", "length")) if v]
        if n and dims and "NOT A STEEL PART" not in str(row.get("type") or "").upper():
            out.setdefault(n, []).append({"kind": "plate", "dims_mm": dims})
    for row in rows.get("bolt_rows", []):
        n = number_of(row)
        if n and re.match(r"^(M\d+|\d+G)", str(row.get("size") or "").upper()):
            grade = str(row.get("grade") or "")
            printed = row.get("grade_status") == "FACT" and "ASSUMED" not in grade.upper()
            size = re.match(r"^(M\d+|\d+G)", str(row["size"]).upper()).group(1)
            out.setdefault(n, []).append({"kind": "fastener", "size": size, "qty": row.get("qty_per_detail"),
                                          "grade": grade if printed else None})
    for row in rows.get("section_rows", []):
        n = number_of(row)
        if n and row.get("designation"):
            out.setdefault(n, []).append({"kind": "section", "designation": row["designation"]})
    for row in rows.get("weld_rows", []):
        n = number_of(row)
        if n:
            out.setdefault(n, []).append({"kind": "weld", "size_mm": _first_number(row.get("size")),
                                          "type": str(row.get("type") or "")})
    return out


def render_markdown(results: Mapping[str, Mapping[str, Any]], *, title: str) -> str:
    """``results`` is ``{reader name: score_reading(...) [+ optional "usage"]}``."""
    lines = [f"# {title}", "",
             "| Reader | Facts found | Recall | Wrong-detail / timber-as-steel hits | Details fully right | Details with nothing read |",
             "|---|---|---|---|---|---|"]
    for name, res in results.items():
        s = res["summary"]
        lines.append(f"| {name} | {s['found']} of {s['facts']} | {s['recall']:.0%} | {s['forbidden_hits']} | "
                     f"{s['details_fully_right']} of {s['details']} | {s['details_with_nothing_read']} |")
    for name, res in results.items():
        usage = res.get("usage")
        lines += ["", f"## {name}"]
        if usage:
            lines.append(f"Tokens: {usage.get('input_tokens', 0):,} in, {usage.get('output_tokens', 0):,} out; "
                         f"{usage.get('seconds', 0):.0f} s; {usage.get('failed', 0)} failed calls.")
        for number, d in res["details"].items():
            if d["missed"] or d["forbidden_hits"]:
                lines.append(f"- Detail {number}: found {d['found']} of {d['facts']}."
                             + (f" Missed: {'; '.join(d['missed'])}." if d["missed"] else "")
                             + (f" WRONGLY READ: {'; '.join(d['forbidden_hits'])}." if d["forbidden_hits"] else ""))
    lines += ["", "The answer key is a reading by Claude that no person has confirmed. Unkeyed items are not errors."]
    return "\n".join(lines) + "\n"
