"""Shop drawing package assembler: one numbered set with a cover sheet, drawing register and summary.

A draughtsperson's package is a set, not a folder of files: a cover sheet, a drawing register, the
sheets in order, every page numbered, the assumptions and open questions stated up front.  This
module builds that set from PDFs the other shop-sheet modules already render.  It draws nothing
about the steelwork itself and never changes a sheet's content.

Truthfulness rules (same as the sheets):

* the package carries the NOT FOR FABRICATION banner unless EVERY sheet is marked ready; one
  incomplete sheet makes the whole set incomplete;
* the assumptions summary lists only rules the caller says were used, with their citation, whether a
  reviewer has signed them off, and how many values each assumed;
* open questions are listed by owner exactly as given; the package never marks one answered;
* a sheet whose PDF is missing, unreadable or empty is an error, not a silent gap in the register;
* page numbers are stamped in the page margin, outside the sheet's own frame, so no sheet is edited.
"""
from __future__ import annotations

import dataclasses
import datetime
import io
import math
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, STAMP_FOR_APPROVAL, _Canvas, _table
from app.drawing_generator.sheet_layout import (
    SheetMetadata,
    draw_notes_area,
    draw_sheet_frame,
    fit_text,
)

__all__ = [
    "PackageSheet",
    "PackageError",
    "package_status",
    "assemble_package",
    "REGISTER_ROWS_PER_PAGE",
    "issues_for_summary",
]

REGISTER_ROWS_PER_PAGE = 26
_MAX_RULE_LINES = 12
_MAX_QUESTION_LINES = 16


class PackageError(ValueError):
    """A sheet or input cannot be put in the package."""


@dataclasses.dataclass(frozen=True)
class PackageSheet:
    """One rendered PDF going into the set."""

    drawing_number: str
    title: str
    path: Path
    #: True only when this sheet carries the for-approval stamp rather than the incomplete banner.
    ready: bool = False
    revision: str = "A"
    status_note: str = ""


def package_status(sheets: Sequence[PackageSheet]) -> str:
    """The set is only as ready as its least ready sheet."""
    if sheets and all(sheet.ready for sheet in sheets):
        return STAMP_FOR_APPROVAL
    return BANNER_INCOMPLETE


def _page_count(sheet: PackageSheet) -> int:
    path = Path(sheet.path)
    if not path.is_file():
        raise PackageError(f"{sheet.drawing_number}: file not found: {path}")
    try:
        pages = len(PdfReader(str(path)).pages)
    except Exception as exc:  # unreadable or encrypted PDF
        raise PackageError(f"{sheet.drawing_number}: cannot read PDF ({exc})") from exc
    if pages < 1:
        raise PackageError(f"{sheet.drawing_number}: PDF has no pages")
    return pages


def issues_for_summary(issues_json: Mapping[str, Any]) -> list[dict[str, str]]:
    """Reduce the issues-list JSON to what the summary page prints: waiting questions only."""
    out = []
    for item in issues_json.get("issues", []):
        if item.get("status") in ("OPEN", "REFERRED"):
            out.append({"id": str(item.get("issue_id", "")), "owner": str(item.get("owner", "")),
                        "title": str(item.get("title", "")),
                        "blocking": "YES" if item.get("blocking") else "no"})
    return out


def _front_metadata(*, number: str, title: str, sheet_no: int, sheet_class: str,
                    package_id: str, project_id: str, issue_date: datetime.date,
                    revision: str, banner: str, front_pages: int) -> SheetMetadata:
    return SheetMetadata(
        project_name=project_id,
        package_id=package_id,
        drawing_number=number,
        drawing_title=title,
        revision=revision,
        date=issue_date.isoformat(),
        scale="NTS",
        units="mm",
        status=banner,
        drawn_by="STEELSPEC",
        checked_by="NOT CHECKED",
        approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
        sheet_number=sheet_no,
        sheet_count=front_pages,
        sheet_class=sheet_class,
        source="PACKAGE FRONT MATTER",
    )


def _front_matter(
    path: Path, sheets: Sequence[PackageSheet], page_starts: Sequence[int], *, package_id: str,
    project_id: str, issue_date: datetime.date, revision: str, banner: str,
    rules_used: Sequence[Mapping[str, Any]], questions: Sequence[Mapping[str, str]],
    front_pages: int, total_pages: int,
    standing_notes: Sequence[Mapping[str, str]] = (), shop: str = "",
) -> None:
    register_pages = max(1, math.ceil(len(sheets) / REGISTER_ROWS_PER_PAGE))
    cv = _Canvas(path)
    cv.c.setTitle(f"SteelSpec shop drawing package {package_id}")
    # --- cover sheet
    draw_sheet_frame(cv, _front_metadata(
        number="SS-COV-001", title="SHOP DRAWING PACKAGE", sheet_no=1, sheet_class="PACKAGE",
        package_id=package_id, project_id=project_id, issue_date=issue_date, revision=revision,
        banner=banner, front_pages=front_pages), title="SHOP DRAWING PACKAGE")
    project_lines, project_pt = fit_text(
        project_id, "Helvetica-Bold", 380.0, 1, max_pt=18.0, min_pt=12.0, step_pt=1.0)
    if "…" in project_lines[-1]:
        # The project name is too long for one legible line; use two and move the
        # package/revision lines down so they cannot collide with it.
        project_lines, project_pt = fit_text(
            project_id, "Helvetica-Bold", 380.0, 2, max_pt=16.0, min_pt=11.0, step_pt=1.0)
        package_y = 218.0
    else:
        package_y = 222.0
    for index, line in enumerate(project_lines):
        cv.text(14, 235 - index * (project_pt * 0.45), line, size=project_pt, bold=True)
    package_lines, package_pt = fit_text(
        f"PACKAGE {package_id}", "Helvetica", 380.0, 2, max_pt=11.0, min_pt=8.0, step_pt=0.5)
    for index, line in enumerate(package_lines):
        cv.text(14, package_y - index * (package_pt * 0.45), line, size=package_pt)
    revision_y = package_y - (len(package_lines) - 1) * (package_pt * 0.45) - 8.0
    revision_lines, revision_pt = fit_text(
        f"REVISION {revision}    ISSUED {issue_date.isoformat()}", "Helvetica", 380.0, 1,
        max_pt=11.0, min_pt=8.0, step_pt=0.5)
    cv.text(14, revision_y, revision_lines[0], size=revision_pt)
    cv.text(14, 200, f"{len(sheets)} DRAWINGS, {total_pages} PAGES INCLUDING THESE FRONT SHEETS", size=10)
    cv.text(14, 186, "CONTENTS", size=9, bold=True)
    cv.text(14, 180, f"FRONT SHEETS: COVER, DRAWING REGISTER, ASSUMPTIONS AND OPEN QUESTIONS{', SHOP STANDING NOTES' if standing_notes else ''}", size=8)
    cv.text(14, 175, "THEN EACH DRAWING IN REGISTER ORDER.  PAGE NUMBERS ARE IN THE MARGIN.", size=8)
    cv.text(14, 150, "READ BEFORE USE", size=9, bold=True)
    for i, line in enumerate((
            "THIS PACKAGE IS PREPARED FROM THE ENGINEER'S DESIGN DRAWINGS FOR THE ENGINEER'S APPROVAL.",
            "VALUES MARKED ASSUMED WERE FILLED FROM STATED STANDARD PRACTICE, NOT READ FROM THE DESIGN "
            "DRAWINGS: EACH MUST BE CONFIRMED AT ENGINEER APPROVAL.",
            "A LENGTH SHOWN IN BRACKETS WITH A TILDE WAS SCALED FROM THE PLANS AND IS NOT CONFIRMED.",
            "NOTHING IN THIS PACKAGE IS ENGINEER APPROVAL.  IT IS NOT FOR FABRICATION UNTIL THE BANNER "
            "ABOVE SAYS OTHERWISE ON EVERY SHEET.")):
        cv.text(14, 143 - i * 5, f"{i + 1}. {line}", size=7.5)
    cv.c.showPage()
    # --- drawing register
    chunks = [list(sheets[i:i + REGISTER_ROWS_PER_PAGE])
              for i in range(0, len(sheets), REGISTER_ROWS_PER_PAGE)] or [[]]
    for n, chunk in enumerate(chunks, start=1):
        zones = draw_sheet_frame(cv, _front_metadata(
            number="SS-REG-001", title="DRAWING REGISTER", sheet_no=1 + n, sheet_class="REGISTER",
            package_id=package_id, project_id=project_id, issue_date=issue_date, revision=revision,
            banner=banner, front_pages=front_pages), title="DRAWING REGISTER")
        rows = []
        for sheet in chunk:
            index = sheets.index(sheet)
            first = page_starts[index]
            last = first + _page_count(sheet) - 1
            pages = f"{first}" if first == last else f"{first}-{last}"
            rows.append((sheet.drawing_number, sheet.title, sheet.revision, pages,
                         "FOR ENGINEER APPROVAL" if sheet.ready else "NOT FOR FABRICATION",
                         sheet.status_note))
        _table(cv, 14, zones.tables[3], (34, 150, 14, 24, 52, 116),
               ("DRAWING", "TITLE", "REV", "PACKAGE PAGES", "STATUS", "NOTE"), rows,
               title=f"{project_id}", size=6.4, line_mm=2.8,
               bottom=zones.title_block[3] + 10.0)
        cv.c.showPage()
    # --- assumptions and open questions
    sheet_no = 2 + register_pages
    zones = draw_sheet_frame(cv, _front_metadata(
        number="SS-SUM-001", title="ASSUMPTIONS AND OPEN QUESTIONS", sheet_no=sheet_no,
        sheet_class="SUMMARY", package_id=package_id, project_id=project_id, issue_date=issue_date,
        revision=revision, banner=banner, front_pages=front_pages),
        title="ASSUMPTIONS AND OPEN QUESTIONS")
    front_table_bottom = zones.title_block[3] + 10.0
    rule_rows = [(str(r.get("rule_id", "")), str(r.get("title", "")), str(r.get("citation", "")),
                  "YES" if r.get("reviewed") else "NO", str(r.get("uses", "")))
                 for r in rules_used[:_MAX_RULE_LINES]]
    y = _table(cv, 14, zones.tables[3], (14, 62, 220, 24, 18),
               ("RULE", "WHAT IT ASSUMES", "SOURCE", "REVIEWED", "USES"), rule_rows,
               title="PRACTICE RULES APPLIED IN THIS PACKAGE (EACH ASSUMED VALUE IS MARKED ON ITS SHEET)",
               size=5.8, line_mm=2.6, bottom=front_table_bottom)
    if len(rules_used) > _MAX_RULE_LINES:
        cv.text(14, y, f"+ {len(rules_used) - _MAX_RULE_LINES} MORE RULES NOT SHOWN", size=6.5)
        y -= 4
    y -= 5
    owners: dict[str, int] = {}
    for q in questions:
        owners[q.get("owner", "")] = owners.get(q.get("owner", ""), 0) + 1
    by_owner = ", ".join(f"{k or 'UNASSIGNED'} {v}" for k, v in sorted(owners.items())) or "NONE"
    q_rows = [(q.get("id", ""), q.get("owner", ""), q.get("blocking", ""), q.get("title", ""))
              for q in questions[:_MAX_QUESTION_LINES]]
    y = _table(cv, 14, y, (28, 28, 18, 228), ("ID", "OWNER", "BLOCKING", "QUESTION"), q_rows,
               title=f"OPEN QUESTIONS: {len(questions)} WAITING ({by_owner})", size=5.8, line_mm=2.6,
               bottom=front_table_bottom)
    if len(questions) > _MAX_QUESTION_LINES:
        cv.text(14, y, f"+ {len(questions) - _MAX_QUESTION_LINES} MORE: SEE THE ISSUES LIST", size=6.5)
    cv.c.showPage()
    # --- shop standing notes (only when a shop library was given)
    if standing_notes:
        zones = draw_sheet_frame(cv, _front_metadata(
            number="SS-STD-001", title="SHOP STANDING NOTES", sheet_no=sheet_no + 1,
            sheet_class="NOTES", package_id=package_id, project_id=project_id,
            issue_date=issue_date, revision=revision, banner=banner, front_pages=front_pages),
            title="SHOP STANDING NOTES")
        rows = [(n["item"], n["value"], n["status"], n["detail"], n["used_by"]) for n in standing_notes]
        standing_table_bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        _table(cv, 14, zones.tables[3], (78, 56, 40, 160, 28),
               ("ITEM", "VALUE", "STATUS", "DETAIL", "USED BY"), rows,
               title=f"WHAT THE SHOP LIBRARY HOLDS FOR {shop.upper() or 'THIS SHOP'}",
               size=6.0, line_mm=2.8, bottom=standing_table_bottom)
        draw_notes_area(cv, [
            "CONFIRMED = THE SHOP'S NAMED FABRICATOR CONFIRMED IT.  IT IS STILL SHOP PRACTICE, NOT ENGINEER APPROVAL.",
            "OBSERVED = SEEN ON REAL JOBS; IT CHANGES NOTHING IN THIS PACKAGE UNTIL THE SHOP CONFIRMS IT.",
            "USED BY R1 / R2 = THE VALUE WAS APPLIED WHERE THE DESIGN DRAWINGS PRINT NONE AND IS MARKED ASSUMED.",
            "SHOWN ONLY = RECORDED FOR THE READER; NO RULE APPLIES IT TO ANY DRAWING YET.",
        ], zones.notes, title="NOTES")
        cv.c.showPage()
    cv.c.save()


def _stamp(page_number: int, total: int, width: float, height: float, banner: str, package_id: str):
    """A one-page overlay with the page number in the margin, outside every sheet's frame."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    c.setFont("Helvetica", 6.5)
    c.drawString(24, 7, f"PACKAGE {package_id}")
    c.drawRightString(width - 24, 7, f"PACKAGE PAGE {page_number} OF {total}")
    c.setFont("Helvetica-Bold", 6.5)
    c.drawCentredString(width / 2, 7, banner)
    c.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def assemble_package(
    sheets: Sequence[PackageSheet], out_path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, revision: str = "A",
    rules_used: Sequence[Mapping[str, Any]] = (), questions: Sequence[Mapping[str, str]] = (),
    standing_notes: Sequence[Mapping[str, str]] = (), shop: str = "",
) -> Path:
    """Merge ``sheets`` behind generated front sheets into one numbered PDF at ``out_path``."""
    if not sheets:
        raise PackageError("a package needs at least one sheet")
    numbers = [s.drawing_number for s in sheets]
    if len(set(numbers)) != len(numbers):
        raise PackageError("drawing numbers must be unique within a package")
    counts = [_page_count(s) for s in sheets]
    register_pages = max(1, math.ceil(len(sheets) / REGISTER_ROWS_PER_PAGE))
    front_pages = 2 + register_pages + (1 if standing_notes else 0)
    starts, cursor = [], front_pages + 1
    for count in counts:
        starts.append(cursor)
        cursor += count
    total = cursor - 1
    banner = package_status(sheets)
    with tempfile.TemporaryDirectory() as tmp:
        front = Path(tmp) / "front.pdf"
        _front_matter(front, sheets, starts, package_id=package_id, project_id=project_id,
                      issue_date=issue_date, revision=revision, banner=banner,
                      rules_used=rules_used, questions=questions, front_pages=front_pages,
                      total_pages=total, standing_notes=standing_notes, shop=shop)
        writer = PdfWriter()
        for source in [front] + [Path(s.path) for s in sheets]:
            for page in PdfReader(str(source)).pages:
                writer.add_page(page)
        if len(writer.pages) != total:
            raise PackageError(f"page count mismatch: expected {total}, built {len(writer.pages)}")
        for number, page in enumerate(writer.pages, start=1):
            page.merge_page(_stamp(number, total, float(page.mediabox.width),
                                   float(page.mediabox.height), banner, package_id))
        writer.add_metadata({"/Title": f"SteelSpec shop drawing package {package_id}",
                             "/Author": "SteelSpec"})
        out = Path(out_path)
        with out.open("wb") as handle:
            writer.write(handle)
    return out
