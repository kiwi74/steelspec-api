"""M2.5 (T5.1): the member cutting list (A3 landscape, draft).

One row per member run, from the member-run manifest.  It shows, for each run, what the package can
and cannot say about a piece a shop would cut:

* GRID LENGTH is measured off the plan against the grid (``OBSERVED_SCALED``): printed with a "~"
  and never called a dimension;
* CUT LENGTH is shown only where the run's own cut calculation produced one (both ends identified on a
  used basis and a confirmed deduction for each end type: ``DERIVED_CUT``) together with that
  calculation's arithmetic; otherwise NOT ESTABLISHED and what the run is waiting on;
* GRADE and QUANTITY are shown only from a record that names its source; otherwise NOT ESTABLISHED;
* the fabrication mark is whatever the run sheet already printed (NOT ASSIGNED unless a mark policy
  was approved and a mark supplied);
* a total is given ONLY when every row has a cut length, a grade and a quantity, and then it is the sum
  of quantity times cut length; otherwise no total is given and the sheet says how many rows are
  incomplete.  No Sarsfield run has a cut length today, so no total is ever printed for it.

Nothing here is read from a shop drawing, assumed or inferred.  The sheet carries the NOT FOR
FABRICATION banner and is opt-in.
"""
from __future__ import annotations

import datetime
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _Canvas, _table
from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

__all__ = [
    "CUTTING_LIST_NUMBER", "STATUS_DERIVED", "STATUS_NONE", "STATUS_CONFLICTED",
    "build_cutting_list", "render_cutting_list",
]

CUTTING_LIST_NUMBER = "SS-SCH-M-003"
NOT_ESTABLISHED = "NOT ESTABLISHED"
NOT_ASSIGNED = "NOT ASSIGNED"
STATUS_DERIVED = "CUT LENGTH DERIVED"
STATUS_NONE = "NO CUT LENGTH"
STATUS_CONFLICTED = "CONFLICTED"
ROWS_PER_PAGE = 28
_WIDTHS = (16, 24, 20, 34, 26, 14, 24, 24, 32, 62, 104)
_HEADERS = ("PLAN MARK", "FAB MARK", "RUN", "SECTION AS PRINTED", "GRADE", "QTY", "GRID LENGTH (MM)",
            "CUT LENGTH (MM)", "STATUS", "END DEDUCTIONS (CUT ARITHMETIC)", "WAITING ON / SOURCE")


def _positive(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _grade(record: Any) -> tuple[str, str]:
    if isinstance(record, Mapping) and _text(record.get("grade")) and _text(record.get("source")):
        return _text(record["grade"]), f"GRADE FROM {_text(record['source'])}"
    return NOT_ESTABLISHED, ""


def _quantity(record: Any) -> tuple[int | None, str]:
    if (isinstance(record, Mapping) and isinstance(record.get("quantity"), int)
            and not isinstance(record.get("quantity"), bool) and record["quantity"] > 0
            and _text(record.get("source"))):
        return record["quantity"], f"QUANTITY FROM {_text(record['source'])}"
    return None, ""


def build_cutting_list(
    runs: Sequence[Mapping[str, Any]], *, grades: Mapping[str, Any] | None = None,
    quantities: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Rows, a total (only when every row is complete) and a summary.  Inputs are not changed."""
    grades, quantities = grades or {}, quantities or {}
    rows: list[dict[str, Any]] = []
    for run in runs:
        instance = str(run.get("instance"))
        cut = run.get("cut_length_mm")
        has_cut = _positive(cut)
        grid = run.get("grid_length_mm")
        grade, grade_note = _grade(grades.get(instance))
        qty, qty_note = _quantity(quantities.get(instance))
        conflicted = run.get("cut_status") == "CONFLICTED"
        waiting = "; ".join(str(w) for w in run.get("waiting_on") or [])
        if conflicted:
            status = STATUS_CONFLICTED
        else:
            status = STATUS_DERIVED if has_cut else STATUS_NONE
        notes = [n for n in (grade_note, qty_note) if n]
        if not has_cut and waiting:
            notes.insert(0, f"WAITING ON: {waiting}")
        mark_text = _text(run.get("fabrication_mark"))
        rows.append({
            "plan_mark": str(run.get("mark") or ""),
            "fab_mark": mark_text or NOT_ASSIGNED,
            "run": instance,
            "section": str(run.get("section") or "NOT STATED"),
            "grade": grade,
            "quantity": qty,
            "grid_length_mm": float(grid) if _positive(grid) else None,
            "cut_length_mm": float(cut) if has_cut and not conflicted else None,
            "status": status,
            "arithmetic": (str(run.get("arithmetic") or "") if has_cut and not conflicted
                           else NOT_ESTABLISHED),
            "notes": "; ".join(notes),
        })
    incomplete = [r for r in rows if r["cut_length_mm"] is None or r["quantity"] is None
                  or r["grade"] == NOT_ESTABLISHED]
    total = (sum(r["quantity"] * r["cut_length_mm"] for r in rows) if rows and not incomplete else None)
    return {
        "rows": rows, "total_cut_length_mm": total,
        "summary": {"runs": len(rows), "with_cut_length": sum(1 for r in rows if r["cut_length_mm"] is not None),
                    "conflicted": sum(1 for r in rows if r["status"] == STATUS_CONFLICTED),
                    "with_grade": sum(1 for r in rows if r["grade"] != NOT_ESTABLISHED),
                    "with_quantity": sum(1 for r in rows if r["quantity"] is not None),
                    "incomplete_rows": len(incomplete)},
    }


def _cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    grid = f"(~{row['grid_length_mm']:g})" if row["grid_length_mm"] is not None else NOT_ESTABLISHED
    cut = f"{row['cut_length_mm']:g}" if row["cut_length_mm"] is not None else NOT_ESTABLISHED
    return (row["plan_mark"], row["fab_mark"], row["run"], row["section"], row["grade"],
            "—" if row["quantity"] is None else str(row["quantity"]), grid, cut, row["status"],
            row["arithmetic"], row["notes"])


def render_cutting_list(
    path: str | Path, *, cutting_list: Mapping[str, Any], package_id: str, project_id: str,
    issue_date: datetime.date, drawing_number: str = CUTTING_LIST_NUMBER, revision: str = "A",
    notes: Sequence[str] = (),
) -> Path:
    rows = list(cutting_list.get("rows") or [])
    if not rows:
        raise ValueError("a cutting list needs at least one row")
    total = cutting_list.get("total_cut_length_mm")
    summary = cutting_list.get("summary") or {}
    pages = [rows[i:i + ROWS_PER_PAGE] for i in range(0, len(rows), ROWS_PER_PAGE)]
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft member cutting list")
    for number, chunk in enumerate(pages, start=1):
        metadata = SheetMetadata(
            project_name=project_id, package_id=package_id, drawing_number=str(drawing_number),
            drawing_title="MEMBER CUTTING LIST (DRAFT)", revision=str(revision), date=issue_date.isoformat(),
            scale="NTS", units="mm", status=BANNER_INCOMPLETE, drawn_by="STEELSPEC",
            checked_by="NOT CHECKED", approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
            sheet_number=number, sheet_count=len(pages), sheet_class="SCHEDULE", source="MEMBER-RUN MANIFEST")
        zones = draw_sheet_frame(cv, metadata, title="MEMBER CUTTING LIST (DRAFT)")
        bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        _table(cv, 14, zones.tables[3], _WIDTHS, _HEADERS, [_cells(r) for r in chunk],
               title=f"CUTTING LIST — {project_id}", size=5.6, line_mm=2.6, bottom=bottom)
        if number == len(pages):
            line = (f"TOTAL CUT LENGTH: {total:g} MM (QUANTITY TIMES CUT LENGTH, EVERY ROW COMPLETE)." if total is not None
                    else f"NO TOTAL IS GIVEN: {summary.get('incomplete_rows', len(rows))} OF {len(rows)} ROWS LACK "
                         "A CUT LENGTH, A GRADE OR A QUANTITY.")
            draw_notes_area(cv, [
                f"SUMMARY: {summary.get('runs', len(rows))} RUNS; CUT LENGTH FOR {summary.get('with_cut_length', 0)}; "
                f"GRADE FOR {summary.get('with_grade', 0)}; QUANTITY FOR {summary.get('with_quantity', 0)}; "
                f"{summary.get('conflicted', 0)} CONFLICTED.",
                line,
                "GRID LENGTH IS MEASURED OFF THE DESIGN PLAN AGAINST THE GRID, NOT PRINTED AND NOT CONFIRMED.  A CUT "
                "LENGTH IS SHOWN ONLY WHERE BOTH ENDS ARE IDENTIFIED ON A USED BASIS AND A NAMED PERSON CONFIRMED "
                "THE DEDUCTION FOR EACH END TYPE.",
                "GRADE AND QUANTITY ARE SHOWN ONLY FROM A RECORD THAT NAMES ITS SOURCE.  A RUN IS ONE POSITION ON "
                "THE PLAN: HOW MANY IDENTICAL PIECES IT STANDS FOR IS NOT ASSUMED.",
                f"PACKAGE {package_id}.  FABRICATION MARKS ARE NOT ASSIGNED UNLESS AN APPROVED MARK POLICY "
                "SUPPLIED THEM.", *notes], zones.notes)
        if number < len(pages):
            cv.c.showPage()
    cv.save()
    return Path(path)
