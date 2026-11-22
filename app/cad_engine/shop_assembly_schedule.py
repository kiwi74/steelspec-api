"""M2.4 (T4.3): the assembly schedule sheet (A3 landscape, draft).

Prints the rows from :func:`assembly_register.build_assembly_register`: one line per assembly sheet
and a second table of the member ends that name a detail but are not in any assembly, each with its
reason.  There is no quantity or total anywhere: a mark is NOT ASSIGNED and a quantity is NOT
ESTABLISHED until a person with authority states them.  The sheet carries the NOT FOR FABRICATION
banner and is opt-in.
"""
from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _Canvas, _table
from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

__all__ = ["ASSEMBLY_SCHEDULE_NUMBER", "render_assembly_schedule"]

ASSEMBLY_SCHEDULE_NUMBER = "SS-SCH-A-001"
ROWS_PER_PAGE = 24
_ASM_W = (24, 14, 24, 60, 14, 24, 24, 12, 12, 12, 24, 154)
_ASM_H = ("DRAWING", "DETAIL", "SECTION", "MEMBER ENDS LISTED", "ENDS", "MARK", "QTY", "PL", "BLT",
          "WLD", "FIT", "FIT REASONS / STATUS")
_LEFT_W = (30, 14, 20, 20, 316)
_LEFT_H = ("RUN", "END", "DETAIL", "", "REASON NOT ASSEMBLED")


def _asm_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    reasons = "; ".join(row.get("fit_reasons") or []) or "ALL PLACEMENTS AND ASSOCIATIONS ESTABLISHED"
    return (row["drawing_number"], row["detail"], row["section"], ", ".join(row["members"]),
            str(row["member_end_count"]), row["mark"], row["quantity"], str(row["plate_records"]),
            str(row["bolt_records"]), str(row["weld_records"]), row["fit_status"],
            f"{reasons}.  {row['status']}")


def _left_cells(row: Mapping[str, Any]) -> tuple[str, ...]:
    return (row["run"], row["side"], row["detail"], "", row["reason"])


def render_assembly_schedule(
    path: str | Path, *, register: Mapping[str, Any], package_id: str, project_id: str,
    issue_date: datetime.date, drawing_number: str = ASSEMBLY_SCHEDULE_NUMBER, revision: str = "A",
    notes: Sequence[str] = (),
) -> Path:
    rows = list(register.get("rows") or [])
    left_out = list(register.get("not_assembled") or [])
    if not (rows or left_out):
        raise ValueError("nothing to schedule")
    blocks = [("ASSEMBLY SCHEDULE (DRAFT)", _ASM_W, _ASM_H, [_asm_cells(r) for r in rows]),
              ("MEMBER ENDS THAT NAME A DETAIL BUT ARE NOT IN AN ASSEMBLY", _LEFT_W, _LEFT_H,
               [_left_cells(r) for r in left_out])]
    pages: list[tuple[str, tuple, tuple, list]] = []
    for title, widths, headers, cells in blocks:
        if not cells:
            continue
        chunks = [cells[i:i + ROWS_PER_PAGE] for i in range(0, len(cells), ROWS_PER_PAGE)]
        for number, chunk in enumerate(chunks, start=1):
            suffix = f" ({number} OF {len(chunks)})" if len(chunks) > 1 else ""
            pages.append((title + suffix, widths, headers, chunk))
    summary = register.get("summary") or {}
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft assembly schedule")
    for index, (title, widths, headers, chunk) in enumerate(pages, start=1):
        metadata = SheetMetadata(
            project_name=project_id, package_id=package_id, drawing_number=str(drawing_number),
            drawing_title=title, revision=str(revision), date=issue_date.isoformat(), scale="NTS",
            units="mm", status=BANNER_INCOMPLETE, drawn_by="STEELSPEC", checked_by="NOT CHECKED",
            approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED", sheet_number=index,
            sheet_count=len(pages), sheet_class="SCHEDULE", source="CONNECTION RECORD")
        zones = draw_sheet_frame(cv, metadata, title="ASSEMBLY SCHEDULE (DRAFT)")
        bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        _table(cv, 14, zones.tables[3], widths, headers, chunk, title=f"{title} — {project_id}",
               size=5.6, line_mm=2.6, bottom=bottom)
        draw_notes_area(cv, [
            "AN ASSEMBLY HERE IS A PRINTED CONNECTION DETAIL ON ONE SECTION THAT A MEMBER END'S OWN "
            "EVIDENCE POINTS AT.  IT IS NOT AN ASSEMBLY MARK.  NOTHING IS GROUPED BY PROXIMITY, "
            "SECTION, LENGTH OR A SIMILAR MARK.",
            "MARK: NOT ASSIGNED (NO MARK POLICY).  QTY: NOT ESTABLISHED (HOW MANY TIMES A DETAIL "
            "OCCURS ON THE JOB IS NOT PRINTED).  ENDS IS A COUNT OF MEMBER ENDS LISTED, NOT A "
            "QUANTITY, AND NO TOTAL IS GIVEN.",
            "FIT: FITTED ONLY WHEN EVERY MEMBER HAS A PLACEMENT WITH A NAMED SOURCE AND EVERY PLATE "
            "NAMES ITS MEMBER AND ITS CONTACT EVIDENCE.  OTHERWISE NOT FITTED, AND THE FITTING SHEET "
            "SHOWS THE SECTION AND PLATES BESIDE EACH OTHER.",
            f"{summary.get('ends_without_detail_reference', 0)} MEMBER ENDS NAME NO DETAIL: NO "
            "MEMBERSHIP STATEMENT EXISTS FOR THEM, SO THEY ARE COUNTED HERE AND NOT LISTED.",
            f"PACKAGE {package_id}.  FABRICATION MARKS ARE NOT ASSIGNED.", *notes], zones.notes)
        if index < len(pages):
            cv.c.showPage()
    cv.save()
    return Path(path)
