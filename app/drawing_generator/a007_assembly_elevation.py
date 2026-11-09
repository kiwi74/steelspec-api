"""M1.11B — THE A007 ASSEMBLY ELEVATION (reproduction demonstrator).

WHAT THIS SHEET IS
==================
One deterministic A3-landscape PDF that reproduces the supported content of the frozen
A007 specification (`app.cad_engine.a007_reproduction_spec`):

    ASSY.pdf, drawing A007, revision 2, page 7
    SHA-256 ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14
    SPEC FINGERPRINT 1a97071d98e26857017742ec019c45eb29f80cfff39fab5ac98be49678fbe044

It is a REPRODUCTION DEMONSTRATOR, not an engineering-approved fabrication drawing. It
does not read ASSY/FABS/GA during generation; every printed value comes from the frozen
specification, and every comparison-document value present is a conflict statement already
frozen there.

GEOMETRY / EVIDENCE GATE
========================
Before any member position is drawn, every visual element is classified:

    SOURCE_STATED                  the specification prints it
    DETERMINISTICALLY_DERIVED      arithmetic on printed values only
    PRESENTATION_ONLY              layout, line weight, band width, orientation, scale
    NOT_ESTABLISHED                omitted from geometry, stated as text only

The elevation is a SCHEMATIC: the horizontal member's 7821 length and the two verticals'
positions at 88 mm from each end (7821 - 2 x 88 = 7645) are derived only from the printed
dimensions. Member band widths, the downward leg orientation and the 1:40 output scale are
presentation choices; the output scale is valid only at A3 / 100% print size. The source
drawing's scale is NOT established. The 105 / 100 values, the A-A/B-B cut locations,
located welds, bolts, holes, plate positions, 3D coordinates and structural A007 membership
are NOT established and are not drawn.

WHAT THE SHEET REFUSES
======================
  * It does not claim structural-design membership or a verified assembly.
  * It does not draw a member cross-section, a located weld, a bolt, a hole or a plate.
  * It does not choose 22 mm or 14 mm, or settle PL038's 2-vs-1+1 quantity.
  * It does not claim engineering approval, fabrication readiness or visual fidelity.
  * It does not claim the source drawing's scale; the 1:40 scale is this output's own
    presentation scale, valid only at A3 / 100% print size.
  * It never prints a READY state.

The module is pure: it returns PDF bytes, writes no file and calls no model.
"""
from __future__ import annotations

import dataclasses
from io import BytesIO
from typing import Any

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.cad_engine import a007_reproduction_spec as spec_module
from app.drawing_generator import pdf_builder as pb
from app.drawing_generator.errors import DrawingValidationError

__all__ = [
    "SHEET_SCHEMA",
    "PILOT_MARKING",
    "SHEET_TITLE",
    "EXPECTED_SPEC_FINGERPRINT",
    "OUTPUT_SCALE_LABEL",
    "OUTPUT_SCALE_NOTE",
    "DOCUMENT_CONTROL_NOTICE",
    "ADJACENCY_NOTICE",
    "MIN_NOTE_FONT_SIZE",
    "MEMBER_LABEL_MAX_GAP_MM",
    "ELEMENT_SOURCE_STATED",
    "ELEMENT_DETERMINISTICALLY_DERIVED",
    "ELEMENT_PRESENTATION_ONLY",
    "ELEMENT_NOT_ESTABLISHED",
    "ELEMENT_CLASSES",
    "VisualElement",
    "LayoutBox",
    "VISUAL_ELEMENTS",
    "DRAWN_ELEMENT_IDS",
    "OMITTED_ELEMENT_IDS",
    "OMITTED_GEOMETRY",
    "LAYOUT_BOXES",
    "CONFLICT_DISPLAY",
    "DIMENSION_DISPLAY_LINE",
    "SCHEDULE_COLUMNS",
    "vertical_member_label_boxes",
    "build_a007_assembly_elevation_pdf",
    "elevation_manifest",
]

SHEET_SCHEMA = "steelspec-a007-assembly-elevation-1"
PILOT_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"
SHEET_TITLE = "A007 — ASSEMBLY ELEVATION — REPRODUCTION DEMONSTRATOR"
EXPECTED_SPEC_FINGERPRINT = (
    "1a97071d98e26857017742ec019c45eb29f80cfff39fab5ac98be49678fbe044")

ELEMENT_SOURCE_STATED = "SOURCE_STATED"
ELEMENT_DETERMINISTICALLY_DERIVED = "DETERMINISTICALLY_DERIVED"
ELEMENT_PRESENTATION_ONLY = "PRESENTATION_ONLY"
ELEMENT_NOT_ESTABLISHED = "NOT_ESTABLISHED"
ELEMENT_CLASSES = (
    ELEMENT_SOURCE_STATED,
    ELEMENT_DETERMINISTICALLY_DERIVED,
    ELEMENT_PRESENTATION_ONLY,
    ELEMENT_NOT_ESTABLISHED,
)

#: The presentation scale and member-band width. Both are layout choices, not source values.
PRESENTATION_SCALE = 1.0 / 40.0
MEMBER_BAND_MM = 3.0
ELEVATION_X0_MM = 40.0
ELEVATION_BASE_Y_MM = 195.0
END_OFFSET_MM = 88

#: The member mark labels. Each label is anchored to the member it names; the right-hand
#: label is right-aligned to its member band so it cannot be read against the left member.
MEMBER_LABEL_FONT = (pb.FONT_INFO_LABEL[0], 6.6)
LEFT_MEMBER_LABEL_MAX_WIDTH_MM = 95.0
RIGHT_MEMBER_LABEL_MAX_WIDTH_MM = 82.0
MEMBER_LABEL_MAX_GAP_MM = 2.0

#: Output-scale and document-control declarations. The scale is this sheet's own; the
#: source drawing's scale is not established anywhere in the frozen specification.
OUTPUT_SCALE_LABEL = "1:40 — PRESENTATION ONLY"
OUTPUT_SCALE_NOTE = "VALID AT A3 / 100% PRINT SIZE ONLY"
DOCUMENT_CONTROL_NOTICE = "UNCONTROLLED REPRODUCTION — NOT THE ISSUED DRAWING"
ADJACENCY_NOTICE = (
    "MEMBER ADJACENCY IS SCHEMATIC — NO CONNECTION ARRANGEMENT IS ESTABLISHED")
MIN_NOTE_FONT_SIZE = 5.6


@dataclasses.dataclass(frozen=True)
class VisualElement:
    """One proposed visual element and the evidence class that permits it."""

    element_id: str
    description: str
    classification: str
    basis: str

    def __post_init__(self) -> None:
        for name in ("element_id", "description", "classification", "basis"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if self.classification not in ELEMENT_CLASSES:
            raise ValueError(
                f"unknown visual-element class {self.classification!r}")

    def as_mapping(self) -> dict[str, str]:
        return {
            "element_id": self.element_id,
            "description": self.description,
            "classification": self.classification,
            "basis": self.basis,
        }


@dataclasses.dataclass(frozen=True)
class LayoutBox:
    """A page rectangle, in millimetres, used for collision checks."""

    box_id: str
    x0: float
    y0: float
    x1: float
    y1: float

    def __post_init__(self) -> None:
        if not self.box_id.strip():
            raise ValueError("box_id must be a non-empty string")
        if not (0 <= self.x0 < self.x1 <= pb.PAGE_WIDTH_MM):
            raise ValueError(f"{self.box_id}: invalid horizontal bounds")
        if not (0 <= self.y0 < self.y1 <= pb.PAGE_HEIGHT_MM):
            raise ValueError(f"{self.box_id}: invalid vertical bounds")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "box_id": self.box_id,
            "x0": self.x0,
            "y0": self.y0,
            "x1": self.x1,
            "y1": self.y1,
        }


# ======================================================================================
# Every proposed visual element, classified BEFORE drawing.
# ======================================================================================
VISUAL_ELEMENTS = (
    VisualElement(
        "sheet-identity", "A007 drawing number, revision 2 and page 7 identity",
        ELEMENT_SOURCE_STATED,
        "specification target document A007 rev 2 page 7 and title-block conflict statement"),
    VisualElement(
        "material-schedule", "the eight printed schedule rows and quantities",
        ELEMENT_SOURCE_STATED, "specification rows and occurrence count"),
    VisualElement(
        "printed-dimensions-table", "all eight printed elevation dimensions",
        ELEMENT_SOURCE_STATED, "specification dimensions"),
    VisualElement(
        "general-notes", "the hole, weld and steel-grade general notes",
        ELEMENT_SOURCE_STATED, "specification notes"),
    VisualElement(
        "member-identity-and-length",
        "006X / 032X / 035X marks, 200X75PFC sections and printed lengths",
        ELEMENT_SOURCE_STATED, "specification rows"),
    VisualElement(
        "horizontal-span-7821", "the 7821 mm horizontal dimension line",
        ELEMENT_SOURCE_STATED, "specification dimension elevation-overall-7821"),
    VisualElement(
        "vertical-lengths-2772-2777", "the two vertical member dimension lines",
        ELEMENT_SOURCE_STATED,
        "specification dimensions elevation-left-member-2772 and "
        "elevation-right-member-2777"),
    VisualElement(
        "vertical-member-positions",
        "vertical members at 88 mm from each end and 7645 mm apart",
        ELEMENT_DETERMINISTICALLY_DERIVED,
        "7821 - 2 x 88 = 7645, using only the printed dimensions"),
    VisualElement(
        "between-verticals-7645", "the 7645 mm dimension line",
        ELEMENT_DETERMINISTICALLY_DERIVED,
        "the same arithmetic; the value itself is printed"),
    VisualElement(
        "member-band-outlines", "the rectangular member bands",
        ELEMENT_PRESENTATION_ONLY,
        "fixed 3 mm presentation width; no section profile is claimed"),
    VisualElement(
        "leg-orientation", "the vertical members drawn downward from the horizontal",
        ELEMENT_PRESENTATION_ONLY,
        "a schematic layout choice; no source orientation is established"),
    VisualElement(
        "scale-and-label-placement", "the 1:40 output scale and label positions",
        ELEMENT_PRESENTATION_ONLY,
        "layout only; the source drawing's scale is not established and the output scale "
        "is presentation-only, valid at A3 / 100% print size"),
    VisualElement(
        "title-block-and-pilot-banner", "the title block and review banner",
        ELEMENT_PRESENTATION_ONLY, "presentation and safety marking"),
    VisualElement(
        "document-control-notice", "the uncontrolled-reproduction notice",
        ELEMENT_PRESENTATION_ONLY,
        "document-control marking; it makes no geometry claim"),
    VisualElement(
        "member-adjacency-note", "the schematic-adjacency statement",
        ELEMENT_PRESENTATION_ONLY,
        "textual disclosure; no connection arrangement is drawn"),
    VisualElement(
        "conflict-disclosures", "the seven conflict statements",
        ELEMENT_PRESENTATION_ONLY, "textual disclosure of the frozen conflicts"),
    VisualElement(
        "provenance-block", "source references, hashes and the spec fingerprint",
        ELEMENT_PRESENTATION_ONLY, "textual provenance"),
    VisualElement(
        "section-markers", "A-A and B-B section cut markers",
        ELEMENT_NOT_ESTABLISHED,
        "the source prints the section names; their cut locations are not specified"),
    VisualElement(
        "105-100-dimension-lines", "dimension lines for the 105 and 100 values",
        ELEMENT_NOT_ESTABLISHED,
        "the values are printed but their reference is not specified; printed in the "
        "dimension table only"),
    VisualElement(
        "member-cross-sections", "PFC profile outlines",
        ELEMENT_NOT_ESTABLISHED,
        "no section profile dimensions or topology are in the specification"),
    VisualElement(
        "located-welds", "weld symbols placed at a joint",
        ELEMENT_NOT_ESTABLISHED,
        "only a general 6 mm weld note is stated; no located weld is established"),
    VisualElement(
        "bolt-geometry", "bolts or bolt groups",
        ELEMENT_NOT_ESTABLISHED, "no bolt geometry is stated or required by this sheet"),
    VisualElement(
        "hole-geometry", "holes or hole patterns",
        ELEMENT_NOT_ESTABLISHED,
        "22 mm vs 14 mm is unresolved and no hole position is established"),
    VisualElement(
        "plate-positions", "plate locations, including PL038",
        ELEMENT_NOT_ESTABLISHED,
        "plates appear in the schedule only; no plate position is established"),
    VisualElement(
        "connection-detail-circles", "connection detail circles",
        ELEMENT_NOT_ESTABLISHED, "no connection detail geometry is established"),
    VisualElement(
        "3d-placement", "3D coordinates, frame or placement",
        ELEMENT_NOT_ESTABLISHED,
        "no source coordinate, orientation or frame exists in the specification"),
    VisualElement(
        "structural-membership", "structural-design A007 membership",
        ELEMENT_NOT_ESTABLISHED,
        "no structural S-series page states A007 membership"),
    VisualElement(
        "pl038-quantity-resolution", "a chosen PL038 quantity",
        ELEMENT_NOT_ESTABLISHED,
        "2 vs 1 + 1 remains unresolved; the schedule prints 2 with a conflict marker"),
)

DRAWN_ELEMENT_IDS = frozenset(
    element.element_id for element in VISUAL_ELEMENTS
    if element.classification != ELEMENT_NOT_ESTABLISHED)
OMITTED_ELEMENT_IDS = frozenset(
    element.element_id for element in VISUAL_ELEMENTS
    if element.classification == ELEMENT_NOT_ESTABLISHED)

OMITTED_GEOMETRY = (
    "SECTION CUT LOCATIONS A-A / B-B — NOT PLACED.",
    "105 / 100 DIMENSION LINES — VALUES PRINTED IN THE TABLE ONLY.",
    "MEMBER CROSS-SECTION PROFILES — BANDS ONLY.",
    "LOCATED WELD GEOMETRY — GENERAL WELD NOTE ONLY.",
    "BOLT GEOMETRY — NONE DRAWN.",
    "HOLE GEOMETRY / DIAMETER — 22 mm vs 14 mm UNRESOLVED; NONE DRAWN.",
    "PLATE POSITIONS, INCLUDING PL038 — SCHEDULE ONLY.",
    "3D PLACEMENT / COORDINATES / FRAME — NOT ESTABLISHED.",
    "STRUCTURAL A007 MEMBERSHIP — NOT ESTABLISHED.",
    "NO INVENTED COORDINATE, WELD, BOLT, HOLE OR PLATE IS DRAWN.",
)

LAYOUT_BOXES = (
    LayoutBox("elevation-view", 18.0, 108.0, 250.0, 246.0),
    LayoutBox("printed-dimensions", 18.0, 88.0, 250.0, 105.0),
    LayoutBox("geometry-gate", 18.0, 58.0, 250.0, 85.0),
    LayoutBox("omitted-geometry", 18.0, 18.0, 250.0, 55.0),
    LayoutBox("material-schedule", 258.0, 198.0, 402.0, 246.0),
    LayoutBox("general-notes", 258.0, 150.0, 402.0, 196.0),
    LayoutBox("conflicts", 258.0, 94.0, 402.0, 146.0),
    LayoutBox("provenance", 258.0, 64.0, 402.0, 92.0),
    LayoutBox("title-block", 258.0, 18.0, 402.0, 63.0),
)

#: Presentation lines for every frozen conflict. Keys must equal the specification's ids.
CONFLICT_DISPLAY = {
    "pl038-quantity":
        "UNRESOLVED — PL038 QUANTITY: A007 2 vs FABS 032X 1 vs 035X 1 — NO QUANTITY CHOSEN.",
    "hole-diameter-22-vs-14":
        "UNRESOLVED — HOLE DIAMETER: A007 22 mm vs FABS 006X 14 mm — NO DIAMETER CHOSEN; "
        "NO HOLE DRAWN.",
    "mark-case-006x-032x-035x":
        "UNRESOLVED — MARK CASE: PRINTED 006X/032X/035X; CAPTURE 006x/032x/035x — "
        "NOT NORMALISED.",
    "capture-defect-pl022":
        "UNRESOLVED — PL022 CAPTURE: 71x12PL/320 RECORDED; 68X10PL/175 PRINTED — "
        "CAPTURE NOT REPAIRED.",
    "capture-defect-pl027":
        "UNRESOLVED — PL027 CAPTURE: 180x6PL RECORDED; 180X6FL PRINTED — "
        "CAPTURE NOT REPAIRED.",
    "capture-defect-pl013":
        "UNRESOLVED — PL013 CAPTURE: NULL SECTION/LENGTH/QTY RECORDED; 75X12FL/200/2 "
        "PRINTED — CAPTURE NOT REPAIRED.",
    "source-issue-governing-not-established":
        "UNRESOLVED — SOURCE ISSUE: REV 2 30-04-18 ISSUED FOR FABRICATION; 30/5/18 "
        "AMENDMENT — GOVERNING ISSUE NOT ESTABLISHED.",
}

_DIMENSION_LABELS = {
    "elevation-overall-7821": "overall",
    "elevation-inner-7645": "between verticals",
    "elevation-left-end-88": "left end",
    "elevation-right-end-88": "right end",
    "elevation-left-chain-105": "left chain",
    "elevation-left-chain-100": "left chain",
    "elevation-left-member-2772": "left member",
    "elevation-right-member-2777": "right member",
}

DIMENSION_DISPLAY_LINE = " · ".join(
    f"{dimension.value_mm} {_DIMENSION_LABELS[dimension.dimension_id]}"
    for dimension in spec_module.A007_REPRODUCTION_SPEC.dimensions
)

#: The material-schedule columns: (header, x, alignment, maximum value width in mm).
SCHEDULE_HEADER_FONT = ("Helvetica-Bold", MIN_NOTE_FONT_SIZE)
SCHEDULE_COLUMNS = (
    ("MARK", 260.0, "left", 20.0),
    ("SECTION", 282.0, "left", 45.0),
    ("GRADE", 330.0, "left", 18.0),
    ("LENGTH mm", 372.0, "right", 20.0),
    ("QTY", 400.0, "right", 12.0),
)


# ======================================================================================
# Text fitting and block drawing.
# ======================================================================================
def _fit_font(
    text: str,
    font: tuple[str, float],
    max_width_mm: float,
    *,
    minimum: float = 4.8,
) -> tuple[str, float]:
    """The font reduced only as far as needed to keep `text` inside its own width."""
    name, size = font
    limit_pt = max_width_mm * 72.0 / 25.4
    while size > minimum and stringWidth(text, name, size) > limit_pt:
        size = round(size - 0.1, 1)
    if stringWidth(text, name, size) > limit_pt + 0.01:
        raise DrawingValidationError(
            f"text {text!r} does not fit its {max_width_mm:g} mm block")
    return name, size


def _draw_fitted(
    c: canvas.Canvas,
    x_mm: float,
    y_mm: float,
    text: str,
    font: tuple[str, float],
    max_width_mm: float,
    *,
    minimum: float = 4.8,
) -> None:
    name, size = _fit_font(text, font, max_width_mm, minimum=minimum)
    c.setFont(name, size)
    c.drawString(pb._pt(x_mm), pb._pt(y_mm), text)


def _draw_fitted_right(
    c: canvas.Canvas,
    x_mm: float,
    y_mm: float,
    text: str,
    font: tuple[str, float],
    max_width_mm: float,
    *,
    minimum: float = 4.8,
) -> None:
    """As `_draw_fitted`, but `x_mm` is the text's right edge."""
    name, size = _fit_font(text, font, max_width_mm, minimum=minimum)
    c.setFont(name, size)
    c.drawRightString(pb._pt(x_mm), pb._pt(y_mm), text)


def _member_label_text(row: spec_module.ScheduleRow) -> str:
    return f"{row.mark}  {row.section}  x {row.length_mm}"


def _member_label_width_mm(row: spec_module.ScheduleRow, max_width_mm: float) -> float:
    text = _member_label_text(row)
    name, size = _fit_font(text, MEMBER_LABEL_FONT, max_width_mm)
    return stringWidth(text, name, size) * 25.4 / 72.0


def vertical_member_label_boxes() -> dict[str, tuple[float, float]]:
    """Page-space x-extents of the two vertical-member mark labels.

    The 032X label is left-aligned at the horizontal member's start. The 035X label is
    right-aligned to the right member band, so each label stays next to the member it names
    and the two can never be read against the wrong member.
    """
    rows = {row.mark: row for row in spec_module.A007_REPRODUCTION_SPEC.rows}
    horizontal = rows["006X"]
    left = rows["032X"]
    right = rows["035X"]
    x0 = ELEVATION_X0_MM
    right_x = x0 + (horizontal.length_mm - END_OFFSET_MM) * PRESENTATION_SCALE
    left_width = _member_label_width_mm(left, LEFT_MEMBER_LABEL_MAX_WIDTH_MM)
    right_width = _member_label_width_mm(right, RIGHT_MEMBER_LABEL_MAX_WIDTH_MM)
    right_edge = right_x + MEMBER_BAND_MM / 2.0
    return {
        left.mark: (x0, x0 + left_width),
        right.mark: (right_edge - right_width, right_edge),
    }


def _wrap_text(
    text: str,
    font: tuple[str, float],
    max_width_mm: float,
) -> tuple[str, ...]:
    """Word-wrap at the block's own width; a single over-wide word is refused."""
    limit_pt = max_width_mm * 72.0 / 25.4
    words = text.split()
    if not words:
        return ("",)
    lines: list[str] = []
    current = words[0]
    if stringWidth(current, *font) > limit_pt:
        raise DrawingValidationError(
            f"word {current!r} is wider than its {max_width_mm:g} mm block")
    for word in words[1:]:
        candidate = f"{current} {word}"
        if stringWidth(candidate, *font) <= limit_pt:
            current = candidate
        else:
            lines.append(current)
            current = word
            if stringWidth(current, *font) > limit_pt:
                raise DrawingValidationError(
                    f"word {current!r} is wider than its {max_width_mm:g} mm block")
    lines.append(current)
    return tuple(lines)


def _draw_block(
    c: canvas.Canvas,
    box: LayoutBox,
    heading: str,
    lines: tuple[str, ...],
    *,
    body_font: tuple[str, float] = pb.FONT_INFO_LABEL,
    line_height: float = 3.3,
    heading_font: tuple[str, float] = pb.FONT_NOTES_HEADING,
) -> None:
    """One bordered text block that refuses to overflow or clip its own box."""
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(
        pb._pt(box.x0), pb._pt(box.y0),
        pb._pt(box.x1 - box.x0), pb._pt(box.y1 - box.y0),
        stroke=1, fill=0)
    inner_width = box.x1 - box.x0 - 4.0
    y = box.y1 - 4.2
    _draw_fitted(c, box.x0 + 2.0, y, heading, heading_font, inner_width)
    y -= 4.4
    for line in lines:
        for part in _wrap_text(line, body_font, inner_width):
            if y < box.y0 + 1.6:
                raise DrawingValidationError(
                    f"block {box.box_id!r} does not fit its {box.y1 - box.y0:g} mm box")
            _draw_fitted(c, box.x0 + 2.0, y, part, body_font, inner_width)
            y -= line_height


# ======================================================================================
# Validation and manifest.
# ======================================================================================
def _checked_spec(
    spec: spec_module.A007ReproductionSpecification | None,
) -> spec_module.A007ReproductionSpecification:
    spec = spec or spec_module.A007_REPRODUCTION_SPEC
    if not isinstance(spec, spec_module.A007ReproductionSpecification):
        raise TypeError("spec must be an A007ReproductionSpecification")
    if spec.fingerprint != EXPECTED_SPEC_FINGERPRINT:
        raise DrawingValidationError(
            "the frozen A007 specification fingerprint changed: "
            f"{spec.fingerprint} != {EXPECTED_SPEC_FINGERPRINT}")
    if set(CONFLICT_DISPLAY) != {conflict.conflict_id for conflict in spec.conflicts}:
        raise DrawingValidationError(
            "the conflict display set does not match the frozen specification")
    if set(_DIMENSION_LABELS) != {
            dimension.dimension_id for dimension in spec.dimensions}:
        raise DrawingValidationError(
            "the dimension display set does not match the frozen specification")
    for element in VISUAL_ELEMENTS:
        if element.classification == ELEMENT_NOT_ESTABLISHED \
                and element.element_id in DRAWN_ELEMENT_IDS:
            raise DrawingValidationError(
                f"unestablished element {element.element_id!r} is marked as drawn")
    return spec


def _overlaps(first: LayoutBox, second: LayoutBox) -> bool:
    return (
        first.x0 < second.x1 and second.x0 < first.x1
        and first.y0 < second.y1 and second.y0 < first.y1)


def _validate_layout() -> None:
    for box in LAYOUT_BOXES:
        if box.x0 < 16.0 or box.y0 < 16.0:
            raise DrawingValidationError(f"{box.box_id} is outside the content margin")
        if box.x1 > pb.PAGE_WIDTH_MM - 16.0 or box.y1 > pb.PAGE_HEIGHT_MM - 16.0:
            raise DrawingValidationError(f"{box.box_id} is outside the content margin")
    for index, first in enumerate(LAYOUT_BOXES):
        for second in LAYOUT_BOXES[index + 1:]:
            if _overlaps(first, second):
                raise DrawingValidationError(
                    f"layout boxes {first.box_id!r} and {second.box_id!r} overlap")
    if DRAWN_ELEMENT_IDS & OMITTED_ELEMENT_IDS:
        raise DrawingValidationError("a visual element is both drawn and omitted")


def elevation_manifest(
    spec: spec_module.A007ReproductionSpecification | None = None,
) -> dict[str, Any]:
    """The sheet's deterministic manifest, without rendering."""
    spec = _checked_spec(spec)
    _validate_layout()
    return {
        "schema": SHEET_SCHEMA,
        "spec_fingerprint": spec.fingerprint,
        "sheet_title": SHEET_TITLE,
        "pilot_marking": PILOT_MARKING,
        "page": "A3 landscape",
        "row_count": spec.row_count,
        "occurrence_count": spec.occurrence_count,
        "visual_elements": [element.as_mapping() for element in VISUAL_ELEMENTS],
        "drawn_element_ids": sorted(DRAWN_ELEMENT_IDS),
        "omitted_element_ids": sorted(OMITTED_ELEMENT_IDS),
        "omitted_geometry": list(OMITTED_GEOMETRY),
        "layout_boxes": [box.as_mapping() for box in LAYOUT_BOXES],
        "conflict_ids": [conflict.conflict_id for conflict in spec.conflicts],
        "readiness": {
            "review_required": True,
            "engineering_approved": False,
            "fabrication_ready": False,
            "readiness_claimed": False,
            "comparison_phase_started": False,
        },
    }


# ======================================================================================
# Drawing.
# ======================================================================================
def _draw_masthead(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    width = pb.PAGE_WIDTH_MM - 36.0
    _draw_fitted(c, 18.0, 266.0, SHEET_TITLE, pb.FONT_SHEET_TITLE, width)
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawRightString(pb._pt(18.0 + width), pb._pt(266.0), DOCUMENT_CONTROL_NOTICE)
    _draw_fitted(
        c, 18.0, 260.0,
        "PILOT REVIEW — NOT FOR CONSTRUCTION — NOT A FABRICATION-READY DRAWING — "
        "NO ENGINEERING OR DIMENSIONAL VERIFICATION",
        pb.FONT_TB_SUBTITLE, width, minimum=5.0)
    _draw_fitted(
        c, 18.0, 254.0,
        f"SOURCE ASSY.pdf · DRAWING A007 · REV 2 · PAGE 7 · "
        f"EVIDENCE CLASS {spec_module.EVIDENCE_REPRODUCTION_SPECIFICATION} · "
        f"SPEC SHA-256 {spec.fingerprint}",
        pb.FONT_INFO_LABEL, width)
    _draw_fitted(
        c, 18.0, 249.5,
        "STRUCTURAL S-SERIES: NO A007 MEMBERSHIP STATEMENT — CORROBORATION ONLY. "
        "FABS / GA / PFC: COMPARISON EVIDENCE — NOT READ DURING GENERATION.",
        pb.FONT_INFO_LABEL, width, minimum=4.8)


def _draw_elevation(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "elevation-view")
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(
        pb._pt(box.x0), pb._pt(box.y0),
        pb._pt(box.x1 - box.x0), pb._pt(box.y1 - box.y0),
        stroke=1, fill=0)
    _draw_fitted(
        c, box.x0 + 2.0, box.y1 - 4.0,
        "ELEVATION — SCHEMATIC FROM PRINTED DIMENSIONS",
        pb.FONT_VIEW_TITLE, box.x1 - box.x0 - 4.0)
    _draw_fitted(
        c, box.x0 + 2.0, box.y1 - 9.5,
        "SECTIONS A-A / B-B: CUT LOCATIONS NOT ESTABLISHED — NOT PLACED.",
        pb.FONT_INFO_LABEL, box.x1 - box.x0 - 4.0, minimum=4.8)
    _draw_fitted(
        c, box.x0 + 2.0, box.y1 - 14.0,
        "LOCATED CONNECTION GEOMETRY NOT ESTABLISHED — GENERAL WELD NOTE ONLY.",
        pb.FONT_INFO_LABEL, box.x1 - box.x0 - 4.0, minimum=4.8)
    _draw_fitted(
        c, box.x0 + 2.0, box.y1 - 18.5, ADJACENCY_NOTICE,
        pb.FONT_INFO_LABEL, box.x1 - box.x0 - 4.0, minimum=MIN_NOTE_FONT_SIZE)

    row = {item.mark: item for item in spec.rows}
    horizontal = row["006X"]
    left = row["032X"]
    right = row["035X"]

    x0 = ELEVATION_X0_MM
    base_y = ELEVATION_BASE_Y_MM
    length_page = horizontal.length_mm * PRESENTATION_SCALE
    x1 = x0 + length_page
    left_x = x0 + END_OFFSET_MM * PRESENTATION_SCALE
    right_x = x0 + (horizontal.length_mm - END_OFFSET_MM) * PRESENTATION_SCALE
    band = MEMBER_BAND_MM
    leg_top = base_y - band / 2.0

    c.setLineWidth(pb.LW_OBJECT)
    c.rect(pb._pt(x0), pb._pt(base_y - band / 2.0),
           pb._pt(length_page), pb._pt(band), stroke=1, fill=0)
    c.rect(pb._pt(left_x - band / 2.0),
           pb._pt(leg_top - left.length_mm * PRESENTATION_SCALE),
           pb._pt(band), pb._pt(left.length_mm * PRESENTATION_SCALE), stroke=1, fill=0)
    c.rect(pb._pt(right_x - band / 2.0),
           pb._pt(leg_top - right.length_mm * PRESENTATION_SCALE),
           pb._pt(band), pb._pt(right.length_mm * PRESENTATION_SCALE), stroke=1, fill=0)

    label_boxes = vertical_member_label_boxes()
    _draw_fitted(
        c, x0 + 4.0, base_y + band / 2.0 + 3.0,
        _member_label_text(horizontal),
        pb.FONT_MARK_LABEL, 120.0)
    _draw_fitted(
        c, label_boxes[left.mark][0],
        leg_top - left.length_mm * PRESENTATION_SCALE - 3.5,
        _member_label_text(left),
        MEMBER_LABEL_FONT, LEFT_MEMBER_LABEL_MAX_WIDTH_MM,
        minimum=MIN_NOTE_FONT_SIZE)
    _draw_fitted_right(
        c, label_boxes[right.mark][1],
        leg_top - right.length_mm * PRESENTATION_SCALE - 3.5,
        _member_label_text(right),
        MEMBER_LABEL_FONT, RIGHT_MEMBER_LABEL_MAX_WIDTH_MM,
        minimum=MIN_NOTE_FONT_SIZE)

    pb._draw_horizontal_dim(
        c, x0, x1, 214.0, str(horizontal.length_mm),
        ext1_y=base_y + band / 2.0, ext2_y=base_y + band / 2.0)
    pb._draw_horizontal_dim(
        c, left_x, right_x, 207.0,
        str(next(item for item in spec.dimensions
                 if item.dimension_id == "elevation-inner-7645").value_mm),
        ext1_y=base_y + band / 2.0, ext2_y=base_y + band / 2.0)
    pb._draw_vertical_dim(
        c, leg_top, leg_top - left.length_mm * PRESENTATION_SCALE, 32.0,
        str(left.length_mm), ext1_x=left_x - band / 2.0,
        ext2_x=left_x - band / 2.0)
    pb._draw_vertical_dim(
        c, leg_top, leg_top - right.length_mm * PRESENTATION_SCALE, 244.0,
        str(right.length_mm), ext1_x=right_x + band / 2.0,
        ext2_x=right_x + band / 2.0)

    _draw_fitted(
        c, box.x0 + 2.0, box.y0 + 6.0,
        "SCHEMATIC: MEMBER BAND WIDTHS AND LEG ORIENTATION ARE PRESENTATION-ONLY; "
        "LENGTHS ARE PROPORTIONAL TO PRINTED VALUES.",
        (pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE),
        box.x1 - box.x0 - 4.0, minimum=MIN_NOTE_FONT_SIZE)
    _draw_fitted(
        c, box.x0 + 2.0, box.y0 + 2.3,
        "105 / 100 ARE PRINTED VALUES; THEIR REFERENCE IS NOT ESTABLISHED AND THEY ARE "
        "NOT DRAWN AS GEOMETRY.",
        (pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE),
        box.x1 - box.x0 - 4.0, minimum=MIN_NOTE_FONT_SIZE)


def _draw_dimension_table(
    c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification,
) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "printed-dimensions")
    _draw_block(
        c, box,
        "PRINTED DIMENSIONS — ALL EIGHT VALUES AS STATED",
        (
            DIMENSION_DISPLAY_LINE,
            "105 / 100 ARE NOT DRAWN AS GEOMETRY: THEIR REFERENCE IS NOT ESTABLISHED.",
        ),
        body_font=(pb.FONT_INFO_LABEL[0], 6.0),
        line_height=3.5,
    )


def _draw_gate(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "geometry-gate")
    _draw_block(
        c, box,
        "GEOMETRY / EVIDENCE GATE",
        (
            "SOURCE_STATED: A007 identity; marks 006X/032X/035X; sections 200X75PFC; "
            "lengths 7821/2772/2777; 8 printed dimensions; general notes.",
            "DETERMINISTICALLY_DERIVED: vertical members at 88 mm from each end of the "
            "7821 mm member and 7645 mm apart (7821 - 2 x 88 = 7645).",
            "PRESENTATION_ONLY: member band widths; leg orientation (downward); output "
            "scale 1:40 — PRESENTATION ONLY (VALID AT A3 / 100% PRINT SIZE ONLY); label "
            "placement; title block.",
            "NOT_ESTABLISHED: 105/100 reference; A-A/B-B cut locations; located "
            "welds/bolts/holes; plate positions; 3D frame; PL038 quantity; hole diameter; "
            "structural A007 membership.",
        ),
        body_font=(pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE),
        line_height=3.2,
    )


def _draw_omitted(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "omitted-geometry")
    _draw_block(
        c, box,
        "OMITTED GEOMETRY — NOT ESTABLISHED, NOT DRAWN",
        OMITTED_GEOMETRY,
        body_font=(pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE),
        line_height=2.9,
    )


def _draw_material_schedule(
    c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification,
) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "material-schedule")
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(box.x0), pb._pt(box.y0),
           pb._pt(box.x1 - box.x0), pb._pt(box.y1 - box.y0), stroke=1, fill=0)
    _draw_fitted(
        c, box.x0 + 2.0, box.y1 - 4.2,
        f"MATERIAL SCHEDULE — {spec.row_count} ROWS / {spec.occurrence_count} "
        "OCCURRENCES (SOURCE-STATED)",
        pb.FONT_NOTES_HEADING, box.x1 - box.x0 - 4.0)

    columns = SCHEDULE_COLUMNS
    header_y = box.y1 - 10.0
    for label, x, alignment, max_width in columns:
        name, size = _fit_font(
            label, SCHEDULE_HEADER_FONT, max_width, minimum=MIN_NOTE_FONT_SIZE)
        c.setFont(name, size)
        if alignment == "right":
            c.drawRightString(pb._pt(x), pb._pt(header_y), label)
        else:
            c.drawString(pb._pt(x), pb._pt(header_y), label)
    c.setLineWidth(pb.LW_HEAVY_RULE)
    c.line(pb._pt(box.x0), pb._pt(header_y - 1.5),
           pb._pt(box.x1), pb._pt(header_y - 1.5))

    y = header_y - 5.0
    for row in spec.rows:
        qty = f"{row.quantity} †" if row.mark == "PL038" else str(row.quantity)
        values = (
            row.mark, row.section, row.grade, str(row.length_mm), qty)
        for (label, x, alignment, max_width), value in zip(columns, values):
            name, size = _fit_font(value, ("Helvetica", 7.0), max_width, minimum=5.0)
            c.setFont(name, size)
            if alignment == "right":
                c.drawRightString(pb._pt(x), pb._pt(y), value)
            else:
                c.drawString(pb._pt(x), pb._pt(y), value)
        y -= 3.3
    c.setLineWidth(pb.LW_TABLE_RULE)
    c.line(pb._pt(box.x0), pb._pt(y + 0.8), pb._pt(box.x1), pb._pt(y + 0.8))
    _draw_fitted(
        c, box.x0 + 2.0, box.y0 + 2.2,
        "† PL038 QTY 2 IS A CONFLICT (2 vs 1 + 1) — SEE CONFLICTS. "
        "NO QUANTITY IS CHOSEN.",
        (pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE),
        box.x1 - box.x0 - 4.0, minimum=MIN_NOTE_FONT_SIZE)


def _draw_notes(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "general-notes")
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(box.x0), pb._pt(box.y0),
           pb._pt(box.x1 - box.x0), pb._pt(box.y1 - box.y0), stroke=1, fill=0)
    notes = tuple(note.text for note in spec.notes) + (
        "HOLES: 22 mm (A007) vs 14 mm (FABS 006X) — UNRESOLVED; NO HOLES DRAWN.",
        "LOCATED WELD / BOLT / HOLE GEOMETRY: NOT ESTABLISHED — GENERAL WELD NOTE ONLY.",
        "PLATES / PL038 POSITION: NOT ESTABLISHED — SCHEDULE ONLY.",
    )
    source = "ASSY.pdf page 7 A007 general notes; conflict and omission statements from the frozen specification."
    line_height = 3.8
    inner_width_pt = (box.x1 - box.x0 - 4.0) * 72.0 / 25.4
    for line in notes + (source,):
        if stringWidth(line, *pb.FONT_INFO_LABEL) > inner_width_pt:
            raise DrawingValidationError(
                f"the general-notes line {line!r} is wider than its block")
    needed = (len(notes) + 2) * line_height
    if box.y1 - needed < box.y0 + 1.0:
        raise DrawingValidationError("the general-notes block does not fit its box")
    pb._draw_general_notes(
        c, notes, source, (box.x0 + 2.0, box.y1 - 4.2),
        heading="GENERAL NOTES — SOURCE-STATED", line_height=line_height)


def _draw_conflicts(c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "conflicts")
    lines = tuple(
        CONFLICT_DISPLAY[conflict.conflict_id] for conflict in spec.conflicts)
    lines += ("RESOLUTION: UNRESOLVED FOR ALL 7 CONFLICTS — NO VALUE CHOSEN.",)
    _draw_block(
        c, box, "UNRESOLVED CONFLICTS — 7 OF 7 OPEN", lines,
        body_font=(pb.FONT_INFO_LABEL[0], 5.6), line_height=3.2)


def _draw_provenance(
    c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification,
) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "provenance")
    _draw_block(
        c, box, "SOURCE / PROVENANCE",
        (
            f"SPEC {spec.schema} — SHA-256 {spec.fingerprint}",
            f"ASSY.pdf SHA-256 {spec_module.ASSY_SHA256} — REV 2 PAGE 7 — "
            "REPRODUCTION_SPECIFICATION.",
            f"STRUCTURAL SHA-256 {spec_module.STRUCTURAL_SHA256} — NO A007 MEMBERSHIP "
            "STATEMENT.",
            "FABS / GA / PFC: COMPARISON — NOT READ DURING GENERATION.",
            "ENG APPROVED: NO; FAB READY: NO; READINESS: NO; COMPARISON PHASE: NOT STARTED.",
            f"OUTPUT SCALE {OUTPUT_SCALE_LABEL}; {OUTPUT_SCALE_NOTE}.",
        ),
        body_font=(pb.FONT_INFO_LABEL[0], MIN_NOTE_FONT_SIZE), line_height=3.0)


def _draw_title_block(
    c: canvas.Canvas, spec: spec_module.A007ReproductionSpecification,
) -> None:
    box = next(item for item in LAYOUT_BOXES if item.box_id == "title-block")
    width = box.x1 - box.x0
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(box.x0), pb._pt(box.y0),
           pb._pt(width), pb._pt(box.y1 - box.y0), stroke=1, fill=0)
    cursor = box.y1
    c.setFont(*pb.FONT_SHEET_TITLE)
    c.drawString(pb._pt(box.x0 + 3.0), pb._pt(cursor - 6.0), "STEELSPEC")
    cursor -= 8.0
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(
        pb._pt(box.x0 + 3.0), pb._pt(cursor - 4.0),
        "A007 ASSEMBLY ELEVATION — REPRODUCTION DEMONSTRATOR")
    cursor -= 5.5
    c.setLineWidth(pb.LW_HEAVY_RULE)
    c.line(pb._pt(box.x0), pb._pt(cursor), pb._pt(box.x1), pb._pt(cursor))
    cursor = pb._draw_tb_grid_row(
        c, box.x0, cursor, width,
        [("DRAWING NO.", "A007"), ("REV", "2"), ("DATE", "30-04-18")],
        label_font=("Helvetica-Bold", MIN_NOTE_FONT_SIZE))
    cursor = pb._draw_tb_grid_row(
        c, box.x0, cursor, width,
        [("ASSEMBLY", "A007"), ("OUTPUT SCALE", OUTPUT_SCALE_LABEL),
         ("PAGE", "1 OF 1")],
        label_font=("Helvetica-Bold", MIN_NOTE_FONT_SIZE))
    pb._draw_tb_grid_row(
        c, box.x0, cursor, width,
        [("STATUS", PILOT_MARKING), ("MATERIAL", "300+"), ("UNITS", "mm")],
        label_font=("Helvetica-Bold", MIN_NOTE_FONT_SIZE))


# ======================================================================================
# Entry point.
# ======================================================================================
def build_a007_assembly_elevation_pdf(
    spec: spec_module.A007ReproductionSpecification | None = None,
) -> bytes:
    """Build the deterministic A3-landscape A007 elevation PDF and return its bytes."""
    spec = _checked_spec(spec)
    _validate_layout()
    buffer = BytesIO()
    # invariant=1 fixes the PDF metadata date, so repeated builds are byte-identical.
    c = canvas.Canvas(buffer, pagesize=pb.PAGE_SIZE, invariant=1)
    pb._draw_border(c)
    pb._draw_pilot_marking(c, PILOT_MARKING)
    _draw_masthead(c, spec)
    _draw_elevation(c, spec)
    _draw_dimension_table(c, spec)
    _draw_gate(c, spec)
    _draw_omitted(c, spec)
    _draw_material_schedule(c, spec)
    _draw_notes(c, spec)
    _draw_conflicts(c, spec)
    _draw_provenance(c, spec)
    _draw_title_block(c, spec)
    c.showPage()
    c.save()
    return buffer.getvalue()
