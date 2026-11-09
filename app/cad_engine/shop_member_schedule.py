"""Draft member schedule (A3 landscape): one row per member run, honest about every basis.

A draughtsperson's package opens with a member list.  This renders one from plain rows built by
the caller (so it depends on no engine) and reuses the shop-sheet drawing helpers.

Truthfulness rules (same as the other sheets):

* a length is printed plain only when its status is FACT; a SCALED_UNCONFIRMED length is printed
  with a "~" in brackets; anything else prints NOT ESTABLISHED;
* a section read from shorthand shows the designation it was read as and that it is an
  assumption (rule id), never as printed;
* the schedule carries the NOT FOR FABRICATION banner unless every row is FACT for length and
  section, which the callers' data cannot yet claim; totals are never computed from lengths that
  are not FACT.
"""
from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _RED, _Canvas, _table, _wrap

__all__ = ["render_member_schedule", "schedule_status", "ROWS_PER_PAGE"]

ROWS_PER_PAGE = 28
_WIDTHS = (14, 20, 36, 38, 26, 34, 14, 10, 188)
_HEADERS = ("MARK", "RUN", "SECTION AS PRINTED", "SECTION READ AS", "LENGTH (MM)",
            "LENGTH STATUS", "CONF.", "QTY", "REMARKS")


def _length_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    length, status = row.get("length_mm"), row.get("length_status") or "NOT_ESTABLISHED"
    if status == "FACT" and isinstance(length, (int, float)):
        return f"{length:g}", "FACT"
    if status == "SCALED_UNCONFIRMED" and isinstance(length, (int, float)):
        return f"(~{length:g})", "SCALED_UNCONFIRMED"
    return "NOT ESTABLISHED", "NOT_ESTABLISHED"


def schedule_status(rows: Sequence[Mapping[str, Any]]) -> str:
    """The review banner stays unless every row has an established length and section."""
    for row in rows:
        if (row.get("length_status") != "FACT"
                or row.get("section_status") not in ("FACT", "EXACT")):
            return BANNER_INCOMPLETE
    return "FOR ENGINEER APPROVAL — SCHEDULE COMPLETE"


def _row_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    length, length_status = _length_cell(row)
    read_as = row.get("resolved_section")
    section_status = row.get("section_status")
    if section_status == "ASSUMED_STANDARD_PRACTICE" and read_as:
        read = f"{read_as} (ASSUMED {row.get('rule_id') or 'R11'})"
    elif section_status == "UNRESOLVED":
        read = "NOT RESOLVED"
    else:
        read = read_as or "NOT ESTABLISHED"
    qty = row.get("quantity")
    return (str(row.get("mark", "")), str(row.get("run") or ""),
            str(row.get("printed_section") or "NOT STATED"), read, length, length_status,
            str(row.get("confidence") or ""), "—" if qty is None else str(qty),
            str(row.get("remarks") or ""))


def render_member_schedule(
    rows: Sequence[Mapping[str, Any]], path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, drawing_number: str = "SS-SCH-M-001", revision: str = "A",
    notes: Sequence[str] = (),
) -> Path:
    """Render ``rows`` as a draft member schedule, paginated at ``ROWS_PER_PAGE`` rows."""
    if not rows:
        raise ValueError("a member schedule needs at least one row")
    status = schedule_status(rows)
    pages = [rows[i:i + ROWS_PER_PAGE] for i in range(0, len(rows), ROWS_PER_PAGE)]
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft member schedule")
    counts = {
        "runs": len(rows),
        "length_fact": sum(1 for r in rows if r.get("length_status") == "FACT"),
        "length_scaled": sum(1 for r in rows if r.get("length_status") == "SCALED_UNCONFIRMED"),
        "section_assumed": sum(1 for r in rows
                               if r.get("section_status") == "ASSUMED_STANDARD_PRACTICE"),
        "section_unresolved": sum(1 for r in rows if r.get("section_status") == "UNRESOLVED"),
    }
    for page_no, chunk in enumerate(pages, start=1):
        cv.rect(6, 6, 408, 285, width=1.2)
        cv.rect(9, 9, 402, 279, width=0.35)
        cv.text(14, 281, "MEMBER SCHEDULE (DRAFT)", size=11, bold=True)
        cv.text(300, 281, f"DRAWING {drawing_number}", size=8, bold=True)
        cv.text(300, 276, f"REV {revision}   {issue_date.isoformat()}   SHEET {page_no} OF {len(pages)}",
                size=7)
        cv.text(14, 274, status, size=10, bold=True,
                color=_RED if status == BANNER_INCOMPLETE else colors_blue())
        y = _table(cv, 14, 262, _WIDTHS, _HEADERS, [_row_cells(r) for r in chunk],
                   title=f"MEMBER RUNS — {project_id}", size=6.2, line_mm=3.0)
        if page_no == len(pages):
            y -= 6
            summary = (f"{counts['runs']} RUNS.  LENGTH: {counts['length_fact']} ESTABLISHED, "
                       f"{counts['length_scaled']} SCALED FROM THE DESIGN PLAN (NOT CONFIRMED), "
                       f"{counts['runs'] - counts['length_fact'] - counts['length_scaled']} "
                       f"NOT ESTABLISHED.  SECTION: {counts['section_assumed']} READ FROM "
                       f"SHORTHAND (ASSUMED, CONFIRM AT APPROVAL), "
                       f"{counts['section_unresolved']} NOT RESOLVED.")
            cv.text(14, y, summary, size=6.8, bold=True)
            y -= 6
            for index, note in enumerate((
                    "ALL DIMENSIONS IN MILLIMETRES.  A BRACKETED \"~\" LENGTH IS SCALED FROM "
                    "THE DESIGN PLAN AGAINST THE GRID, NOT PRINTED AND NOT CONFIRMED; THE "
                    "DESIGN SHEETS STATE DO NOT SCALE.",
                    "NO TOTAL LENGTH OR MASS IS GIVEN: IT WOULD ADD LENGTHS THAT ARE NOT "
                    "ESTABLISHED.",
                    f"PACKAGE {package_id}.  FABRICATION MARKS, GRADES AND QUANTITIES ARE NOT "
                    "ASSIGNED."), start=1):
                cv.text(14, y, f"{index}. {note}", size=6.2)
                y -= 3.4
            for index, note in enumerate(notes, start=4):
                for line in _wrap(f"{index}. {note}", "Helvetica", 6.2, 385):
                    cv.text(14, y, line, size=6.2)
                    y -= 3.4
        if page_no < len(pages):
            cv.c.showPage()
    cv.save()
    return Path(path)


def colors_blue():
    from app.cad_engine.shop_part_sheet import _BLUE
    return _BLUE
