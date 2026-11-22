"""M2.3 (T3.2) — plate hole schedule: holes shown only where the printed chains place them.

WHAT THIS IS
============
Opt-in rows for a hole schedule, one per package part.  A part's holes are PLACED only when
all of the following hold; otherwise the row says NOT PLACED and lists every reason:

* a source hole call-out (:class:`~app.cad_engine.plate_hole_detail.PlateHoleDetail`) was
  supplied for that part, with a named source drawing;
* the part's own printed length and width are held and positive;
* :func:`~app.cad_engine.plate_hole_detail.resolve_hole_placement` resolves the call-out
  (the chains close on the plate and the datum is stated or provably irrelevant);
* every chain segment is positive, so every edge distance is positive;
* the part's own printed hole count and diameter, when it holds them, agree with the
  call-out, and no hole field of the part is marked as conflicting.

WHAT IT NEVER DOES
==================
* It never makes a hole pattern from a bolt designation, a bolt count or a hole diameter.
* It never reads the part's recorded ``hole_centres_mm`` as a placement.
* An edge distance is the first or last printed chain segment of a placed pattern (read from
  the resolved centres), never a rule-of-thumb minimum.
* A placed pattern is "PLACED FROM PRINTED CHAINS": it is not called a fact.  The row says
  whether a named person confirmed it (name and date; authority not verified) or not.
* The R1 standard-hole assumption (only when a practice profile enables it) fills a missing
  DIAMETER only, flagged ASSUMED; it never adds a hole, a count or a position.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.detailer_practice import (
    STATUS_ASSUMED,
    PracticeProfile,
    assume_hole_diameter,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement

__all__ = [
    "HOLE_NOT_ESTABLISHED",
    "NO_DETAIL",
    "STATUS_NOT_PLACED",
    "STATUS_PLACED",
    "SuppliedHoleDetail",
    "build_hole_rows",
    "hole_text",
]

HOLE_NOT_ESTABLISHED = "NOT ESTABLISHED"
STATUS_PLACED = "PLACED FROM PRINTED CHAINS"
STATUS_NOT_PLACED = "NOT PLACED"
NO_DETAIL = "NO SOURCE HOLE DETAIL SUPPLIED FOR THIS PART"


@dataclasses.dataclass(frozen=True)
class SuppliedHoleDetail:
    """A source hole call-out and, optionally, who confirmed it and when."""

    detail: PlateHoleDetail
    confirmed_by: str | None = None
    confirmed_on: str | None = None


def _num(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value == value and value not in (float("inf"), float("-inf")) and value > 0)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _g(value: float) -> str:
    return f"{value:g}"


def _confirmation(supplied: SuppliedHoleDetail) -> str:
    name, when = _text(supplied.confirmed_by), _text(supplied.confirmed_on)
    if name and when:
        return f"CONFIRMED BY {name} {when} (NAMED, AUTHORITY NOT VERIFIED)"
    return "NOT CONFIRMED BY A NAMED PERSON"


def _source(detail: PlateHoleDetail) -> str:
    drawing = _text(detail.source_drawing)
    if drawing is None:
        return "SOURCE NOT NAMED"
    page = detail.source_page
    if isinstance(page, int) and not isinstance(page, bool) and page > 0:
        return f"{drawing} P{page}"
    return drawing


def _refusals(part: Any, detail: PlateHoleDetail, length: Any, width: Any) -> list[str]:
    reasons: list[str] = []
    if _text(detail.source_drawing) is None:
        reasons.append("THE HOLE DETAIL DOES NOT NAME A SOURCE DRAWING")
    if not _num(length):
        reasons.append("PLATE LENGTH NOT ESTABLISHED")
    if not _num(width):
        reasons.append("PLATE WIDTH NOT ESTABLISHED")
    if reasons:
        return reasons
    placement = resolve_hole_placement(
        detail, plate_along_length_mm=float(length), plate_along_width_mm=float(width))
    if not placement.resolved:
        reasons.extend(item.rstrip(".").upper() for item in placement.reasons)
        return reasons
    segments = tuple(detail.chain_along_length_mm) + tuple(detail.chain_along_width_mm)
    if not all(_num(item) for item in segments):
        reasons.append("A CHAIN SEGMENT IS ZERO, NEGATIVE OR NOT A NUMBER, SO AN EDGE DISTANCE "
                       "WOULD NOT BE POSITIVE")
    if _count(getattr(part, "hole_count", None)) and part.hole_count != detail.quantity:
        reasons.append(f"THE PACKAGE RECORDS {part.hole_count} HOLES BUT THE DETAIL STATES "
                       f"{detail.quantity}")
    printed = getattr(part, "hole_diameter_mm", None)
    if _num(printed) and abs(float(printed) - float(detail.diameter_mm)) > 1e-9:
        reasons.append(f"THE PACKAGE RECORDS A {_g(float(printed))} MM HOLE BUT THE DETAIL "
                       f"STATES {_g(float(detail.diameter_mm))} MM")
    conflicts = [str(name) for name in (getattr(part, "conflicted_fields", None) or ())
                 if "hole" in str(name).lower()]
    if conflicts:
        reasons.append("CONFLICTING EVIDENCE ON: " + ", ".join(sorted(conflicts)))
    return reasons


def _diameter(part: Any, supplied: SuppliedHoleDetail | None,
              practice: PracticeProfile | None) -> tuple[str, str]:
    printed = getattr(part, "hole_diameter_mm", None)
    if _num(printed):
        return _g(float(printed)), "PRINTED IN THE PACKAGE RECORD"
    if supplied is not None and _num(supplied.detail.diameter_mm):
        return _g(float(supplied.detail.diameter_mm)), "PRINTED ON THE SOURCE DETAIL"
    assumed = assume_hole_diameter(
        bolt_size=getattr(part, "bolt_size", None), printed_diameter_mm=None,
        conflicted_fields=tuple(getattr(part, "conflicted_fields", None) or ()),
        profile=practice)
    if assumed is not None:
        return f"{_g(assumed.value)} (ASSUMED {assumed.rule_id})", STATUS_ASSUMED
    return HOLE_NOT_ESTABLISHED, "NOT ESTABLISHED"


def build_hole_rows(
    package: Any,
    supplied: Mapping[str, SuppliedHoleDetail] | None = None,
    practice: PracticeProfile | None = None,
) -> list[dict[str, Any]]:
    """One hole-schedule row per part of ``package`` (rows are plain dictionaries)."""
    supplied = supplied or {}
    rows: list[dict[str, Any]] = []
    for part in package.parts:
        part_id = part.part_id
        entry = supplied.get(part_id)
        length = getattr(part, "outline_length_mm", None)
        width = getattr(part, "outline_width_mm", None)
        diameter, diameter_basis = _diameter(part, entry, practice)
        recorded = [name for name, value in (
            ("COUNT", getattr(part, "hole_count", None)),
            ("DIAMETER", getattr(part, "hole_diameter_mm", None)),
            ("CENTRES", getattr(part, "hole_centres_mm", None))) if value not in (None, "", (), [])]
        row: dict[str, Any] = {
            "part_id": part_id,
            "detail": _text(getattr(part, "detail_reference", None)) or "NOT STATED",
            "count": (str(part.hole_count) if _count(getattr(part, "hole_count", None))
                      else HOLE_NOT_ESTABLISHED),
            "diameter": diameter, "diameter_basis": diameter_basis,
            "status": STATUS_NOT_PLACED,
            "centres": (), "centres_text": HOLE_NOT_ESTABLISHED,
            "edge_length": HOLE_NOT_ESTABLISHED, "edge_width": HOLE_NOT_ESTABLISHED,
            "basis": NO_DETAIL, "confirmation": "—",
            "reasons": (),
        }
        if entry is None:
            if recorded:
                row["reasons"] = (
                    "THE PACKAGE RECORDS HOLE " + ", ".join(recorded)
                    + " BUT NO SOURCE DETAIL WITH CHAINS WAS SUPPLIED",)
            rows.append(row)
            continue
        detail = entry.detail
        row["basis"] = _source(detail)
        row["confirmation"] = _confirmation(entry)
        reasons = _refusals(part, detail, length, width)
        if reasons:
            row["reasons"] = tuple(reasons)
            rows.append(row)
            continue
        placement = resolve_hole_placement(
            detail, plate_along_length_mm=float(length), plate_along_width_mm=float(width))
        xs = [x for x, _ in placement.centres]
        ys = [y for _, y in placement.centres]
        row.update({
            "status": STATUS_PLACED,
            "count": str(detail.quantity),
            "centres": placement.centres,
            "centres_text": "  ".join(f"({_g(x)}, {_g(y)})" for x, y in placement.centres),
            "edge_length": f"{_g(min(xs))} | {_g(float(length) - max(xs))}",
            "edge_width": f"{_g(min(ys))} | {_g(float(width) - max(ys))}",
        })
        rows.append(row)
    return rows


def hole_text(row: Mapping[str, Any]) -> str:
    """One labelled line of hole text for a connection sheet, from one hole-schedule row.

    A row is described as placed only if it says so AND holds at least one centre; a row that
    claims placement without centres is described as not placed.  Nothing is added to the row:
    every number comes from the row, which got it from the printed chains.
    """
    part = _text(row.get("part_id")) or "NOT STATED"
    detail = _text(row.get("detail")) or "NOT STATED"
    count = _text(row.get("count")) or HOLE_NOT_ESTABLISHED
    diameter = _text(row.get("diameter")) or HOLE_NOT_ESTABLISHED
    basis = _text(row.get("diameter_basis"))
    if basis and basis.startswith("ASSUMED") and "ASSUMED" not in diameter:
        diameter = f"{diameter} ({basis})"
    centres = row.get("centres") or ()
    placed = row.get("status") == STATUS_PLACED and len(centres) > 0
    head = f"HOLES — PART {part} (DETAIL {detail}): "
    if not placed:
        reasons = list(row.get("reasons") or ())
        if row.get("status") == STATUS_PLACED:
            reasons.append("THE ROW CLAIMS PLACEMENT BUT HOLDS NO CENTRES")
        if not reasons:
            reasons.append(_text(row.get("basis")) or NO_DETAIL)
        return (head + f"{STATUS_NOT_PLACED}; COUNT {count}; DIAMETER {diameter}; "
                + "; ".join(reasons))
    source = _text(row.get("basis")) or "SOURCE NOT NAMED"
    confirmation = _text(row.get("confirmation")) or "NOT CONFIRMED BY A NAMED PERSON"
    return (head + f"{STATUS_PLACED}; COUNT {count}; DIAMETER {diameter}; "
            f"CENTRES (MM, FROM THE PLATE CORNER) {row.get('centres_text', HOLE_NOT_ESTABLISHED)}; "
            f"EDGE DISTANCES ALONG LENGTH {row.get('edge_length', HOLE_NOT_ESTABLISHED)}; "
            f"ALONG WIDTH {row.get('edge_width', HOLE_NOT_ESTABLISHED)}; "
            f"SOURCE {source}; {confirmation}; LISTED IN TEXT, NOT DRAWN ON THE VIEWS")
