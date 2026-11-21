"""M2.4: end details, holes and welds on a member sheet, only where they are established.

A member sheet used to show a catalogue end view and a text bolt group.  This module decides what may be
said about the holes and welds at each end of one run, and says exactly what is missing for the rest.

Truthfulness rules (plan M2-T2.4, Blair 17 Nov, the standing "plans decide" policy):

* an end is considered only when its type is on a used basis AND its evidence names a printed detail number
  (the same gate ``bolt_list.bolts_at_ends`` uses); an item for any other end is rejected with the reason;
* a hole or weld is ESTABLISHED only when the caller supplies it with ALL of: the printed detail it belongs to
  (it must be the detail named by that end's own evidence), a source citation, the numbers it needs, and a
  named confirmation (name and date).  A missing or malformed field rejects the item and the reason is shown;
  nothing is repaired, rounded, defaulted or guessed;
* a hole is NEVER inferred from a bolt designation, a bolt count, a plate thickness or a hole size;
* a weld record in the package rows for the same detail is shown as "recorded for the detail, NOT PLACED ON THIS
  MEMBER": it is never an established weld;
* a hole is drawn by its position along the member only (its position across is never drawn); a weld is flagged
  at its end;
* a named confirmation is "named, authority not verified", never fact.

This module draws nothing.  It imports no connection-geometry engine and does not use ``observed_end_rules``.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.bolt_list import _row_detail, bolts_at_ends, detail_number

__all__ = [
    "EndDetails", "EstablishedHole", "EstablishedWeld", "NOT_ESTABLISHED", "NOT_PLACED",
    "build_end_details", "end_detail_rows", "detail_key",
]

NOT_ESTABLISHED = "NOT ESTABLISHED"
NOT_PLACED = "RECORDED FOR THE DETAIL; NOT PLACED ON THIS MEMBER"
_SIDES = ("start", "end")
_UNKNOWN = "UNKNOWN"


@dataclasses.dataclass(frozen=True)
class EstablishedHole:
    side: str
    label: str
    along_mm: float          # from that member end, along the member
    across_mm: float         # across the face; listed, never drawn
    diameter_mm: float
    face: str
    detail: str
    source: str
    confirmed_by: str
    confirmed_on: str


@dataclasses.dataclass(frozen=True)
class EstablishedWeld:
    side: str
    label: str
    kind: str
    size_mm: float
    location: str
    detail: str
    source: str
    confirmed_by: str
    confirmed_on: str


@dataclasses.dataclass(frozen=True)
class EndDetails:
    holes: tuple[EstablishedHole, ...] = ()
    welds: tuple[EstablishedWeld, ...] = ()
    rejected: tuple[str, ...] = ()
    rows: tuple[tuple[str, str, str, str], ...] = ()

    @property
    def geometry_established(self) -> bool:
        return bool(self.holes or self.welds)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "geometry_established": self.geometry_established,
            "holes": [dataclasses.asdict(h) for h in self.holes],
            "welds": [dataclasses.asdict(w) for w in self.welds],
            "rejected": list(self.rejected),
        }


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value: Any, *, allow_zero: bool = False) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        return None
    return float(value)


def detail_key(text: Any) -> str | None:
    """The detail number a supplied detail names (``Detail 32/S401`` or ``32/S401`` or ``32``), else None."""
    raw = _text(text)
    if raw is None:
        return None
    number = detail_number(raw if raw.lower().startswith("detail") else f"Detail {raw}")
    if number:
        return number
    return raw if raw.isdigit() else None


def _confirmation(item: Mapping[str, Any]) -> tuple[str, str] | None:
    who, when = _text(item.get("confirmed_by")), _text(item.get("confirmed_on"))
    return (who, when) if who and when else None


def _hole(side: str, label: str, detail: str, item: Any, length_mm: float | None) -> EstablishedHole | str:
    if not isinstance(item, Mapping):
        return "HOLE IS NOT A RECORD"
    along = _number(item.get("along_mm"), allow_zero=True)
    across = _number(item.get("across_mm"), allow_zero=True)
    diameter = _number(item.get("diameter_mm"))
    face, source, confirmed = _text(item.get("face")), _text(item.get("source")), _confirmation(item)
    missing = [name for name, ok in (
        ("along_mm", along is not None), ("across_mm", across is not None), ("diameter_mm", diameter is not None),
        ("face", face), ("source", source), ("named confirmation (confirmed_by and confirmed_on)", confirmed)) if not ok]
    if missing:
        return "HOLE NOT ESTABLISHED: MISSING OR INVALID " + ", ".join(missing).upper()
    if length_mm is not None and along > length_mm:
        return f"HOLE NOT ESTABLISHED: {along:g} ALONG IS BEYOND THE MEMBER LENGTH {length_mm:g}"
    return EstablishedHole(side, label, along, across, diameter, face, detail, source, *confirmed)


def _weld(side: str, label: str, detail: str, item: Any) -> EstablishedWeld | str:
    if not isinstance(item, Mapping):
        return "WELD IS NOT A RECORD"
    kind, location = _text(item.get("kind")), _text(item.get("location"))
    size, source, confirmed = _number(item.get("size_mm")), _text(item.get("source")), _confirmation(item)
    missing = [name for name, ok in (
        ("kind", kind), ("size_mm", size is not None), ("location", location), ("source", source),
        ("named confirmation (confirmed_by and confirmed_on)", confirmed)) if not ok]
    if missing:
        return "WELD NOT ESTABLISHED: MISSING OR INVALID " + ", ".join(missing).upper()
    return EstablishedWeld(side, label, kind.upper(), size, location, detail, source, *confirmed)


def build_end_details(
    ends: Mapping[str, Mapping[str, Any]], supplied: Mapping[str, Any] | None,
    bolt_rows: Sequence[Mapping[str, Any]] = (), weld_rows: Sequence[Mapping[str, Any]] = (),
    *, length_mm: float | None = None, unknown: str = _UNKNOWN,
) -> EndDetails:
    """The established holes and welds for one run, the rejected ones with reasons, and the Table G rows.

    ``ends`` is the run's ``{"start": {...}, "end": {...}}`` classification (type, basis, evidence);
    ``supplied`` is ``{"start": {"detail", "holes": [...], "welds": [...]}, "end": {...}}`` for this run.
    """
    supplied = supplied if isinstance(supplied, Mapping) else {}
    bolts = bolts_at_ends(ends, bolt_rows, unknown=unknown)
    holes: list[EstablishedHole] = []
    welds: list[EstablishedWeld] = []
    rejected: list[str] = []
    rows: list[tuple[str, str, str, str]] = []
    for side in _SIDES:
        tag = "S" if side == "start" else "E"
        info = ends.get(side) or {}
        identified = info.get("type") not in (None, unknown) and bool(info.get("basis"))
        number = detail_number(str(info.get("evidence") or "")) if identified else None
        block = supplied.get(side) if isinstance(supplied.get(side), Mapping) else {}
        items_h, items_w = list(block.get("holes") or ()), list(block.get("welds") or ())

        if not identified:
            reason = "END NOT IDENTIFIED"
        elif not number:
            reason = "NO PRINTED DETAIL NUMBER NAMED FOR THIS END"
        else:
            reason = ""
        # ---- supplied items: all rejected unless the end is identified and the detail is the end's own
        gate = reason
        if not gate:
            named = detail_key(block.get("detail"))
            if named is None:
                gate = "NO PRINTED DETAIL GIVEN WITH THE HOLES AND WELDS"
            elif named != number:
                gate = f"THEY NAME DETAIL {named} BUT THIS END'S OWN DETAIL IS {number}"
        end_holes: list[EstablishedHole] = []
        end_welds: list[EstablishedWeld] = []
        for n, item in enumerate(items_h, start=1):
            if gate:
                rejected.append(f"{tag} HOLE {n}: NOT USED, {gate}")
                continue
            made = _hole(tag, f"H{len(holes) + len(end_holes) + 1}", str(number), item, length_mm)
            (end_holes if isinstance(made, EstablishedHole) else rejected).append(
                made if isinstance(made, EstablishedHole) else f"{tag} HOLE {n}: {made}")
        for n, item in enumerate(items_w, start=1):
            if gate:
                rejected.append(f"{tag} WELD {n}: NOT USED, {gate}")
                continue
            made = _weld(tag, f"W{len(welds) + len(end_welds) + 1}", str(number), item)
            (end_welds if isinstance(made, EstablishedWeld) else rejected).append(
                made if isinstance(made, EstablishedWeld) else f"{tag} WELD {n}: {made}")
        holes.extend(end_holes)
        welds.extend(end_welds)

        # ---- Table G rows for this end.  Bolt groups stay in TABLE E (only mentioned here), so that an end with
        # nothing established takes ONE row and the sheet's right-hand tables still fit.
        has_bolts = any(b["side"] == side.upper() for b in bolts)
        recorded = [r for r in weld_rows if number and _row_detail(r) == number] if identified else []
        side_rejected = [t for t in rejected if t.startswith(f"{tag} ")]
        nothing = not end_holes and not end_welds and not recorded and not side_rejected
        bolt_note = "BOLT GROUP IS IN TABLE E; " if has_bolts else ""
        why_not = reason or (bolt_note + "NO HOLE POSITION OR WELD HAS BEEN ESTABLISHED; NONE IS TAKEN FROM A BOLT DESIGNATION")
        why_holes = reason or (bolt_note + "NO HOLE POSITION HAS BEEN ESTABLISHED; NONE IS TAKEN FROM A BOLT DESIGNATION")
        if nothing:
            rows.append((tag, "DETAIL", (f"Detail {number}" if number else NOT_ESTABLISHED)
                         + ": HOLES AND WELDS NOT ESTABLISHED", why_not))
            continue
        rows.append((tag, "DETAIL", f"Detail {number}" if number else NOT_ESTABLISHED,
                     "NAMED IN THE END EVIDENCE" if number else reason))
        if end_holes:
            for h in end_holes:
                rows.append((tag, h.label,
                             f"HOLE {h.diameter_mm:g} DIA, {h.face.upper()}, {h.along_mm:g} FROM THIS END ALONG, "
                             f"{h.across_mm:g} ACROSS",
                             f"{h.source}; CONFIRMED BY {h.confirmed_by}, {h.confirmed_on}; AUTHORITY NOT VERIFIED"))
        else:
            rows.append((tag, "HOLES", NOT_ESTABLISHED, why_holes))
        if end_welds:
            for w in end_welds:
                rows.append((tag, w.label, f"{w.kind} WELD {w.size_mm:g} MM, {w.location.upper()}",
                             f"{w.source}; CONFIRMED BY {w.confirmed_by}, {w.confirmed_on}; AUTHORITY NOT VERIFIED"))
        elif recorded:
            for r in recorded:
                rows.append((tag, "WELDS", f"{r.get('type')} WELD, SIZE (MM) {r.get('size')}", NOT_PLACED))
        else:
            rows.append((tag, "WELDS", NOT_ESTABLISHED, reason or "NO WELD HAS BEEN ESTABLISHED FOR THIS END"))

    for text in rejected:
        rows.append(("—", "REJECTED", text, "NOT SHOWN AS ESTABLISHED"))
    rows.append(("—", "END DETAIL VIEW",
                 "MARKED ON THE ELEVATION (SEE TABLE G)" if holes or welds else "NOT DRAWN",
                 "ESTABLISHED ITEMS ONLY" if holes or welds else "NO HOLE OR WELD GEOMETRY IS ESTABLISHED"))
    return EndDetails(tuple(holes), tuple(welds), tuple(rejected), tuple(rows))


def end_detail_rows(details: EndDetails) -> tuple[tuple[str, str, str, str], ...]:
    return details.rows
