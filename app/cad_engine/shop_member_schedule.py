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

from app.cad_engine.plan_naming import PLATE_NUMBERING_ASSUMPTION, name_schedule_rows, parse_plan_name
from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _Canvas, _table
from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

__all__ = ["render_member_schedule", "schedule_status", "ROWS_PER_PAGE"]

ROWS_PER_PAGE = 28
_WIDTHS = (14, 20, 36, 38, 26, 34, 14, 10, 188)
_HEADERS = ("MARK", "RUN", "SECTION AS PRINTED", "SECTION READ AS", "LENGTH (MM)",
            "LENGTH STATUS", "CONF.", "QTY", "REMARKS")
# With plan names in use two columns follow MARK; the remarks column gives up the width.
_NAMED_WIDTHS = (14, 20, 34, 20, 36, 38, 26, 34, 14, 10, 134)
_NAMED_HEADERS = ("MARK", "PLAN NAME", "PLATE CODES", "RUN", "SECTION AS PRINTED", "SECTION READ AS",
                  "LENGTH (MM)", "LENGTH STATUS", "CONF.", "QTY", "REMARKS")


# With plan end details a column sits before REMARKS; the remarks column gives up the width.
_END_DETAIL_WIDTH = 60
_END_DETAIL_HEADER = "PLAN END DETAILS (A | B)"


def _uses_end_details(rows: Sequence[Mapping[str, Any]]) -> bool:
    """End details are shown when any row carries an ``end_details`` mapping (see plan_beam_end_links)."""
    return any(isinstance(row.get("end_details"), Mapping) for row in rows)


def _layout(naming: bool, details: bool) -> tuple[tuple[int, ...], tuple[str, ...]]:
    widths = list(_NAMED_WIDTHS if naming else _WIDTHS)
    headers = list(_NAMED_HEADERS if naming else _HEADERS)
    if details:
        widths[-1] -= _END_DETAIL_WIDTH
        widths.insert(len(widths) - 1, _END_DETAIL_WIDTH)
        headers.insert(len(headers) - 1, _END_DETAIL_HEADER)
    return tuple(widths), tuple(headers)


def _end_detail_cell(row: Mapping[str, Any]) -> str:
    details = row.get("end_details")
    if not isinstance(details, Mapping):
        return "NOT READ"
    return str(details.get("cell") or "NOT ESTABLISHED")


def _uses_naming(rows: Sequence[Mapping[str, Any]]) -> bool:
    """Plan names are shown when any row carries a ``plan_name`` or ``plate_keys`` key."""
    return any("plan_name" in row or "plate_keys" in row for row in rows)


def _length_cell(row: Mapping[str, Any]) -> tuple[str, str]:
    length, status = row.get("length_mm"), row.get("length_status") or "NOT_ESTABLISHED"
    if status == "FACT" and isinstance(length, (int, float)):
        return f"{length:g}", "FACT"
    if status == "SCALED_UNCONFIRMED" and isinstance(length, (int, float)):
        return f"(~{length:g})", "SCALED_UNCONFIRMED"
    return "NOT ESTABLISHED", "NOT_ESTABLISHED"


def schedule_status(rows: Sequence[Mapping[str, Any]]) -> str:
    """The review banner stays unless every row has an established length and section."""
    naming = _uses_naming(rows)
    details = _uses_end_details(rows)
    for row in rows:
        if (row.get("length_status") != "FACT"
                or row.get("section_status") not in ("FACT", "EXACT")):
            return BANNER_INCOMPLETE
        if details and not (isinstance(row.get("end_details"), Mapping)
                            and row["end_details"].get("complete") is True):
            return BANNER_INCOMPLETE
        if naming and parse_plan_name(row.get("plan_name")) is None:
            return BANNER_INCOMPLETE
    if naming and not name_schedule_rows(rows).complete:
        return BANNER_INCOMPLETE
    return "FOR ENGINEER APPROVAL — SCHEDULE COMPLETE"


def _row_cells(row: Mapping[str, Any], naming_cells: tuple[str, str] | None = None,
               end_cell: str | None = None) -> tuple[str, ...]:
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
    cells = (str(row.get("mark", "")), str(row.get("run") or ""),
             str(row.get("printed_section") or "NOT STATED"), read, length, length_status,
             str(row.get("confidence") or ""), "—" if qty is None else str(qty),
             str(row.get("remarks") or ""))
    if end_cell is not None:
        cells = cells[:-1] + (end_cell,) + cells[-1:]
    if naming_cells is None:
        return cells
    return (cells[0], naming_cells[0], naming_cells[1]) + cells[1:]


def _end_detail_notes(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    issues = [f"{r.get('mark', '')}: {i}" for r in rows
              if isinstance(r.get("end_details"), Mapping)
              for i in r["end_details"].get("issues", ())]
    notes = [
        "PLAN END DETAILS ARE THE DETAIL BUBBLES DRAWN AT EACH BEAM END ON THE MDS PLAN (A LEADER LINE "
        "TO A MARKER ON THE BEAM END). A IS THE LEFT OR TOP END ON THE PLAN, B THE RIGHT OR BOTTOM END. "
        "THE BEAM NAME IS THE NEAREST PLAN LABEL: A CANDIDATE, NOT CONFIRMED. A \"?\" MARKS AN END WHERE "
        "MORE THAN ONE BEAM MEETS. AN END THE DETAIL DOES NOT DIMENSION IS FLAGGED, NOT WORKED OUT.",
    ]
    chosen = [(r.get("mark", ""), r["end_details"]["selection"]) for r in rows
              if isinstance(r.get("end_details"), Mapping)
              and isinstance(r["end_details"].get("selection"), Mapping)]
    if chosen:
        notes.append(
            "WHERE SEVERAL BEAMS SHARE A PLAN NAME, THE ROW'S BEAM IS THE ONE A NAMED PERSON CHOSE "
            "(THEIR AUTHORITY IS NOT VERIFIED HERE; NOT CONFIRMED).")
        notes += [f"BEAM CHOSEN: {mark} IS {sel['ref']}, CHOSEN BY {sel['selected_by']}" for mark, sel in chosen[:3]]
        if len(chosen) > 3:
            notes.append(f"BEAMS CHOSEN: {len(chosen)} IN ALL, FIRST 3 SHOWN.")
    notes += [f"END DETAIL ISSUE: {i}" for i in issues[:3]]
    if len(issues) > 3:
        notes.append(f"END DETAIL ISSUES: {len(issues)} IN ALL, FIRST 3 SHOWN.")
    return notes


def render_member_schedule(
    rows: Sequence[Mapping[str, Any]], path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, drawing_number: str = "SS-SCH-M-001", revision: str = "A",
    notes: Sequence[str] = (),
) -> Path:
    """Render ``rows`` as a draft member schedule, paginated at ``ROWS_PER_PAGE`` rows."""
    if not rows:
        raise ValueError("a member schedule needs at least one row")
    status = schedule_status(rows)
    naming = name_schedule_rows(rows) if _uses_naming(rows) else None
    details = _uses_end_details(rows)
    widths, headers = _layout(naming is not None, details)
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
        metadata = SheetMetadata(
            project_name=project_id,
            package_id=package_id,
            drawing_number=str(drawing_number),
            drawing_title="MEMBER SCHEDULE (DRAFT)",
            revision=str(revision),
            date=issue_date.isoformat(),
            scale="NTS",
            units="mm",
            status=status,
            drawn_by="STEELSPEC",
            checked_by="NOT CHECKED",
            approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
            sheet_number=page_no,
            sheet_count=len(pages),
            sheet_class="SCHEDULE",
            source="MEMBER-RUN MANIFEST",
        )
        zones = draw_sheet_frame(cv, metadata, title="MEMBER SCHEDULE (DRAFT)")
        table_bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        first = (page_no - 1) * ROWS_PER_PAGE
        table_rows = [
            _row_cells(
                r,
                None if naming is None else (naming.plan_name_cells[first + i], naming.plate_cells[first + i]),
                _end_detail_cell(r) if details else None)
            for i, r in enumerate(chunk)]
        _table(cv, 14, zones.tables[3], widths, headers, table_rows,
               title=f"MEMBER RUNS — {project_id}", size=5.6, line_mm=2.6,
               bottom=table_bottom)
        if page_no == len(pages):
            summary = (f"{counts['runs']} RUNS.  LENGTH: {counts['length_fact']} ESTABLISHED, "
                       f"{counts['length_scaled']} SCALED FROM THE DESIGN PLAN (NOT CONFIRMED), "
                       f"{counts['runs'] - counts['length_fact'] - counts['length_scaled']} "
                       f"NOT ESTABLISHED.  SECTION: {counts['section_assumed']} READ FROM "
                       f"SHORTHAND (ASSUMED, CONFIRM AT APPROVAL), "
                       f"{counts['section_unresolved']} NOT RESOLVED.")
            schedule_notes = [
                f"SUMMARY: {summary}",
                "ALL DIMENSIONS IN MILLIMETRES.  A BRACKETED \"~\" LENGTH IS SCALED FROM "
                "THE DESIGN PLAN AGAINST THE GRID, NOT PRINTED AND NOT CONFIRMED; THE "
                "DESIGN SHEETS STATE DO NOT SCALE.",
                "NO TOTAL LENGTH OR MASS IS GIVEN: IT WOULD ADD LENGTHS THAT ARE NOT "
                "ESTABLISHED.",
                f"PACKAGE {package_id}.  FABRICATION MARKS, GRADES AND QUANTITIES ARE NOT "
                "ASSIGNED.",
                *(() if naming is None else (
                    "PLAN NAME IS THE NAME PRINTED ON THE PLAN, NEVER THE SHOP MARK. PLATE CODES COUNT PER "
                    "BEAM FROM 001 IN ROW ORDER. " + PLATE_NUMBERING_ASSUMPTION,
                    *(f"NAMING ISSUE: {issue}" for issue in naming.issues[:6]),
                    *((f"NAMING ISSUES: {len(naming.issues)} IN ALL, FIRST 6 SHOWN.",) if len(naming.issues) > 6 else ()),
                )),
                *(() if not details else _end_detail_notes(rows)),
                *notes,
            ]
            draw_notes_area(cv, schedule_notes, zones.notes)
        if page_no < len(pages):
            cv.c.showPage()
    cv.save()
    return Path(path)
