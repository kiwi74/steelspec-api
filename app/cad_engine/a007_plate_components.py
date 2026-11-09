"""A007 PLATE COMPONENTS — the REMAINING source-stated plate rows (ENVELOPE ONLY).

WHAT THIS IS
============
The first A007 component (PL013) is proven by ``a007_pl013_component``.  This module covers
the other source-stated plate rows on the same assembly sheet:

    ASSY.pdf, drawing A007, revision 2, page 7 (SHA-256 ae5a…e93c14)

        PL022  68X10PL  300+  length 175 mm  quantity 2
        PL026  90X6FL   300+  length 247 mm  quantity 2
        PL027  180X6FL  300+  length 246 mm  quantity 1

Each component sheet (FABS.pdf, drawing 006X, revision 2, page 6) prints the same row, so the
two documents AGREE on mark, section, grade, length and quantity for these three marks.

    PL038  75X10FL  300+  length 200 mm

has unambiguous geometry but a QUANTITY CONFLICT: A007 page 7 states QTY 2, while the two
component sheets each state QTY 1 for A007 (032X page 26 and 035X page 29, i.e. 1 + 1).  The
composer refuses to choose, so this module refuses to produce a PL038 drawing.  Its envelope
is not drawn at all: a component sheet's title block states a quantity, and no quantity is
settled.

WHAT IT DOES NOT ESTABLISH
==========================
The source does not establish any plate's holes, cuts, chamfers, bends, datum, placement,
contact face or weld.  The assembly sheet says ``ALL HOLES 22 mm DIAM UNO``; the component
sheets say ``ALL HOLES 14 mm DIAM UNO``.  That conflict is NOT reconciled here: no diameter
is chosen, no hole is drawn, and every sheet states that omitted features are not absent
features.  These are INCOMPLETE component-level geometry demonstrators, not approved
fabrication drawings.

The geometry, renderer and verifier are the existing ones: a CadQuery box, the existing
component plate-detail renderer and the existing single-part identity verifier.  Nothing
here is a parallel CAD or drawing system.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
from pathlib import Path

import cadquery as cq

from app.cad_engine.a007_pl013_component import (
    ComponentArtifact,
    ComponentDrawingRefused,
    parse_flat_section,
)
from app.drawing_generator.interface import generate_component_plate_detail_pdf

__all__ = [
    "ASSY_PDF_SHA256",
    "FABS_PDF_SHA256",
    "SOURCE_DRAWING_ID",
    "SOURCE_DRAWING_NUMBER",
    "SOURCE_REVISION",
    "SOURCE_PAGE",
    "HOLE_NOTE_22",
    "HOLE_NOTE_14",
    "NOTE_HOLES",
    "NOTE_CONFLICT_TEMPLATE",
    "DISCLAIMER",
    "SOURCE_ISSUE_NOTE",
    "PROJECT_WIDE_CONFLICT_NOTE",
    "PL038_QUANTITY_STATEMENTS",
    "PL038_REFUSAL",
    "PlateRow",
    "A007_PLATE_ROWS",
    "row_for",
    "validate_row_section",
    "build_envelope_solid",
    "source_refs",
    "extra_info",
    "render_component",
]

ASSY_PDF_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
FABS_PDF_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
SOURCE_DRAWING_ID = "Sarsfield ASSY"
SOURCE_DRAWING_NUMBER = "A007"
SOURCE_REVISION = "2"
SOURCE_PAGE = 7
COMPONENT_DRAWING_ID = "Sarsfield FABS"
COMPONENT_REVISION = "2"

HOLE_NOTE_22 = "ALL HOLES 22 mm DIAM UNO"
HOLE_NOTE_14 = "ALL HOLES 14 mm DIAM UNO"
NOTE_HOLES = (
    "HOLE EVIDENCE NOT ESTABLISHED — HOLES NOT DRAWN; OMITTED FEATURES ARE NOT "
    "ABSENT FEATURES."
)
NOTE_CONFLICT_TEMPLATE = (
    "A007 p7: 22 mm HOLES; {drawing} p{page}: 14 mm — NOT RECONCILED; NO DIAMETER CHOSEN."
)
DISCLAIMER = (
    "COMPONENT-LEVEL ENVELOPE DEMONSTRATOR — NOT AN APPROVED FABRICATION DRAWING. "
    "No hole, cut, chamfer, bend, weld, contact or 3D placement is claimed. "
    "ENGINEERING APPROVAL AND FABRICATION READINESS ARE NOT GRANTED."
)
SOURCE_ISSUE_NOTE = "SOURCE ISSUE: 30-04-18 ISSUED FOR FABRICATION (LITERAL; STATUS UNKNOWN)."
PROJECT_WIDE_CONFLICT_NOTE = (
    "PROJECT-WIDE A007: CONFLICTED (006x/006X, 032x/032X, 035x/035X; "
    "PL038 QTY 2 vs 1+1 — NOT SETTLED)."
)

#: The three quantity statements the project actually holds for PL038.
PL038_QUANTITY_STATEMENTS = (2, 1, 1)
PL038_REFUSAL = (
    "PL038 geometry is source-stated (75X10FL, 200 mm), but its quantity is NOT settled: "
    "A007 p7 states QTY 2, while FABS p26 (drawing 032X) and p29 (drawing 035X) each state "
    "QTY 1 for A007 (1 + 1). No quantity is chosen, so no PL038 component drawing is "
    "produced."
)
PL038_MARK = "PL038"


@dataclasses.dataclass(frozen=True)
class PlateRow:
    """One source-stated A007 plate row, exactly as the source prints it."""

    mark: str
    section: str
    length_mm: float
    quantity: int
    grade: str
    component_drawing: str
    component_page: int
    #: A committed-capture value that DISAGREES with the source PDF. It is disclosed on the
    #: sheet; the capture is never repaired by inference.
    capture_defect: str | None = None


A007_PLATE_ROWS: dict[str, PlateRow] = {
    "PL022": PlateRow(
        mark="PL022",
        section="68X10PL",
        length_mm=175.0,
        quantity=2,
        grade="300+",
        component_drawing="006X",
        component_page=6,
        capture_defect=(
            "COMMITTED FABS p6 CAPTURE READS 71x12PL / 320 mm; THE PDF PRINTS "
            "68X10PL / 175 mm — CAPTURE NOT REPAIRED."
        ),
    ),
    "PL026": PlateRow(
        mark="PL026",
        section="90X6FL",
        length_mm=247.0,
        quantity=2,
        grade="300+",
        component_drawing="006X",
        component_page=6,
    ),
    "PL027": PlateRow(
        mark="PL027",
        section="180X6FL",
        length_mm=246.0,
        quantity=1,
        grade="300+",
        component_drawing="006X",
        component_page=6,
        capture_defect=(
            "COMMITTED FABS p6 CAPTURE READS 180x6PL; THE PDF PRINTS 180X6FL — "
            "CAPTURE NOT REPAIRED."
        ),
    ),
}


def row_for(mark: str) -> PlateRow:
    """The source row for one renderable mark, or a refusal.

    PL038 has a row on the sheet but no settled quantity, so it is refused here rather than
    carrying a quantity one source states and another contradicts.
    """
    if mark == PL038_MARK:
        raise ComponentDrawingRefused(PL038_REFUSAL)
    try:
        return A007_PLATE_ROWS[mark]
    except KeyError:
        raise ComponentDrawingRefused(
            f"mark {mark!r} is not one of the source-stated A007 plate rows this module "
            f"draws ({', '.join(sorted(A007_PLATE_ROWS))}); no row is invented for it."
        ) from None


def validate_row_section(mark: str, section: str) -> tuple[float, float]:
    """Parse a designation and require it to equal the verified source row for `mark`."""
    row = row_for(mark)
    width, thickness, family = parse_flat_section(section)
    if family not in ("FL", "PL"):
        raise ComponentDrawingRefused(
            f"section {section!r} is not a flat plate family (got {family!r}).")
    if section.strip().upper() != row.section.upper():
        raise ComponentDrawingRefused(
            f"section {section!r} is not the source-stated {row.section!r} for {mark}; "
            "a different designation is never substituted.")
    return width, thickness


def _row_dimensions(row: PlateRow) -> tuple[float, float]:
    return validate_row_section(row.mark, row.section)


def build_envelope_solid(mark: str):
    """The row's rectangular blank. No hole, cut, chamfer or bend is made."""
    row = row_for(mark)
    width, thickness = _row_dimensions(row)
    return cq.Solid.makeBox(width, row.length_mm, thickness)


def source_refs(mark: str) -> tuple[dict[str, object], ...]:
    """The assembly sheet's own row reference — the sheet that states the values drawn.

    The component sheet (FABS) is cited in the drawing's information block, not as a second
    title-block reference: the title block holds ONE byte-verified source address and one
    SHA-256 cell, and two different document hashes are ambiguous there.
    """
    row_for(mark)
    return ({
        "drawing_id": SOURCE_DRAWING_ID,
        "drawing_number": SOURCE_DRAWING_NUMBER,
        "revision": SOURCE_REVISION,
        "page": SOURCE_PAGE,
        "document_sha256": ASSY_PDF_SHA256,
    },)


def note_conflict(row: PlateRow) -> str:
    return NOTE_CONFLICT_TEMPLATE.format(
        drawing=row.component_drawing, page=row.component_page)


def extra_info(mark: str) -> tuple[str, ...]:
    """The sheet's disclosed limitations and source addresses."""
    row = row_for(mark)
    width, _thickness = _row_dimensions(row)
    lines = [
        SOURCE_ISSUE_NOTE,
        (
            f"LOCAL FRAME: X = WIDTH {width:g}, Y = LENGTH {row.length_mm:g}; "
            "NO SOURCE DATUM OR PLACEMENT."
        ),
        (
            f"COMPONENT SHEET: {COMPONENT_DRAWING_ID} drawing {row.component_drawing} "
            f"rev {COMPONENT_REVISION} page {row.component_page} (states 14 mm holes)."
        ),
        f"SOURCE SHA-256 — FABS.pdf: {FABS_PDF_SHA256}",
        PROJECT_WIDE_CONFLICT_NOTE,
    ]
    if row.capture_defect is not None:
        lines.append(row.capture_defect)
    return tuple(lines)


def render_component(
    mark: str, output_path: str | Path, *, date: datetime.date,
) -> ComponentArtifact:
    """Render one A007 plate row through the existing component-detail path.

    `date` is REQUIRED: the renderer would otherwise default to today, which is not a
    deterministic artifact property.  Every identity value comes from the verified row;
    nothing is defaulted (no quantity 1, no ``COMP-<mark>`` number, no ``NOT SPECIFIED``).
    """
    if not isinstance(date, datetime.date):
        raise TypeError(
            "date must be an explicit datetime.date; a component artifact is never "
            "stamped with an implicit 'today'.")
    row = row_for(mark)
    width, thickness = _row_dimensions(row)
    path = generate_component_plate_detail_pdf(
        build_envelope_solid(row.mark),
        output_path,
        mark=row.mark,
        section=row.section,
        length_mm=row.length_mm,
        quantity=row.quantity,
        material=row.grade,
        revision="A",
        date=date,
        drawing_number=f"A007-{row.mark}",
        incomplete_notes=(NOTE_HOLES, note_conflict(row)),
        incomplete_source=(
            f"{SOURCE_DRAWING_ID}.pdf page {SOURCE_PAGE}, drawing {SOURCE_DRAWING_NUMBER} "
            f"revision {SOURCE_REVISION}; content SHA-256 {ASSY_PDF_SHA256}. "
            f"{COMPONENT_DRAWING_ID}.pdf page {row.component_page}, drawing "
            f"{row.component_drawing} revision {COMPONENT_REVISION}; content SHA-256 "
            f"{FABS_PDF_SHA256}"
        ),
        extra_info_lines=extra_info(row.mark),
        source_refs=source_refs(row.mark),
        demonstrator_note=DISCLAIMER,
    )
    path = Path(path)
    return ComponentArtifact(
        path=path,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        mark=row.mark,
        section=row.section,
        width_mm=width,
        length_mm=row.length_mm,
        thickness_mm=thickness,
        quantity=row.quantity,
        source_document_sha256=ASSY_PDF_SHA256,
    )
