"""
PDF fabrication drawing construction.

IMPORTANT DISTINCTION: this is NOT app/report/pdf_generator.py. That
module produces tables/prose (a data report) via reportlab's
high-level Platypus flowables. This module produces an actual
dimensioned technical drawing — real vector lines, paths, and text on
an A3 landscape sheet — via reportlab's low-level Canvas API, which
Platypus doesn't expose. Same underlying library (already a project
dependency), used for a genuinely different purpose.

ARCHITECTURE RULE, followed throughout, identical to dxf_builder.py:
every shape and dimension drawn here is read back from actual
generated geometry, never re-derived from input specification
metadata. Flange/web thickness labels are derived by inspecting the
actual profile's Y-levels for a 4-level (flange/web/web/flange)
pattern — not copied from input section metadata. That pattern only
exists for I/H-shaped families (UB here); for other families those two
labels are simply omitted, not guessed. Connection detail views (see
MILESTONE 6E below) follow the same rule one level higher up: plate
outline, hole positions, edge distances and spacing are plain
arithmetic on coordinates read from GeneratedConnection — never from
`bolts[0]`/`plates[0]` input metadata.

HOLLOW SECTIONS (SHS, RHS): _extract_end_face_topology() below reads
BOTH the outer boundary and any inner wires from an end face — a
strict superset of what dxf_builder._extract_bottom_profile() does
(outer only), used here in its place. For PFC/UB, an end face has no
inner wires, so behaviour is unchanged. For SHS/RHS, the one inner
wire IS the actual hollow void, drawn as a second closed path — never
two independently-reconstructed rectangles. Wall thickness is derived
from the offset between the outer and inner boundary's own
coordinates. There is no `if family == "SHS"` (or "RHS"/"UB"/"PFC")
anywhere in this module — every view only asks the actual face "does
it have inner wires?" and draws what it finds.

MILESTONE 6E: per-connection detail views (_draw_connection_detail()
and friends) no longer read the member solid's own end face at all —
they consume app.cad_engine.interface.GeneratedConnection directly:
`connection.geometry_bounds` for the plate's own actual bounding box,
`connection.holes` (a list of GeneratedHole — center/diameter already
MEASURED from the real generated plate, not copied from any hole
spec) for every circle and dimension drawn. This replaced the old
_draw_end_plate_view(), which read geometry.solid.faces(">Z") and only
ever supported one connection, always at the member's far end. The
renderer is handed exactly one GeneratedConnection at a time — it has
no notion of "how many connections", "which position", or "which
section family"; build_pdf() decides layout (how many detail views,
which slot) purely from each connection's own `.position` field, never
from list order, so supplying connections in reversed order changes
nothing about which slot START or END geometry ends up in.

MILESTONE 6G: a compact fabrication-information block (PLATE/HOLES/
BOLTS/PATTERN — see _connection_info_lines() and friends) was added
beside each connection detail, summarising what was actually
generated rather than repeating every dimension already on the
drawing. Plate thickness comes from `connection.geometry_bounds.zlen`
(never `plates[0]['thickness']`, and never assuming the plate starts
at Z=0 — zlen is a max-min span, correct regardless of whether the
plate sits at negative Z (START) or beyond length_mm (END)). Hole and
bolt diameters are grouped from `connection.holes`/`connection.hardware`
(via _diameter_groups()) rather than assumed uniform — a connection
with mixed diameters gets one line per distinct value instead of a
single misleading count. A hole-pattern summary (_pattern_summary_line())
is only ever produced when the actual hole centres unambiguously form
a simple vertical line or symmetric rectangular grid; anything else is
silently omitted rather than mislabelled. This replaced the standalone
"Ø.. mm" and "N BOLTS" labels Milestones 6E/6F drew separately — that
information now lives in one place instead of being scattered and
partially duplicated.

MILESTONE 6F: connection details may now also show
a simple 2D orthographic representation of each connection's ACTUAL
physical bolts (connection.hardware — cq.Workplane solids the CAD
engine already built in Milestone 6B, never rebuilt here). See
_bolt_geometry_record() and _draw_connection_hardware(): position,
shaft radius and head extent are all measured directly off each
bolt's own solid (bounding box centre, cylindrical shaft face, overall
bounding-box width) — never read from GeneratedHole.center (a
different, independent geometry source that happens to coincide with
it) or from a physical_bolts input spec. A bolt is drawn as a dashed
"head extent" circle (larger than, and visually distinct from, the
solid hole circle already drawn) plus a small filled dot marking the
shaft/bolt axis — deliberately not a precise hex or a 3D rendering.
Z-axis quantities (shaft length, head thickness) have no meaningful
representation in this plate-face (XY) view and are not attempted
here — see _bolt_geometry_record()'s docstring. hardware remains
strictly optional: connection.hardware == [] draws nothing extra,
leaving the Milestone 6E view unchanged.

A PDF page has a fixed physical size, unlike DXF's infinite model
space — so unlike dxf_builder.py (which draws at true 1:1 scale),
this module applies an explicit drawing scale per view (round,
engineering-style ratios) to fit the real geometry onto the sheet.

DRAWING PRESENTATION STANDARD (current addition): a bordered A3 sheet,
a structured multi-field title block (drawing number, revision, date,
material, units, scale — see DrawingMetadata below), and one
consistent dimension style (line-weight hierarchy, extension-line
gap/overshoot, tick size, text height) applied uniformly across every
view. None of this changes what geometry is measured or how — it's
presentation only. MATERIAL is deliberately not read from anywhere:
GeneratedMemberGeometry doesn't carry it, so it always renders as
"NOT SPECIFIED" unless the caller explicitly supplies one (see
generate_fabrication_drawing_pdf's `material` parameter) — never
invented.

MILESTONE 7AW: the title blocks now COMMUNICATE the reviewed record
rather than only the generated geometry. Every reviewed title block
prints the reviewed CONNECTION LOCATION (the assembly's own
ConnectionLocation, with its documented x/y/z-mm / rotation-degree
semantics — see _connection_location_text(), never a 'FROM BASE'-style
reference frame the record does not name) and each member's reviewed
ATTACH semantics (that member's own ConnectionAttachment, matched by
member mark, refused when absent — never inferred from geometry or
member order). The bottom sheet row gains a deterministic PAGE cell
('1 OF 1' — every sheet here is a single page), and STATUS is no
longer defaulted to 'TEST': DrawingMetadata.status is None unless the
caller supplies one, and no STATUS cell is drawn when it is absent —
the drawing never implies an approval state SteelSpec did not record.
Nothing here reads raw AI extraction, Supabase, test fixtures or
invented values; every new printed value comes from the same reviewed
assembly the builder already consumes.

MILESTONE 7T: a second top-level builder, build_connection_pdf(), for
a REVIEWED TWO-MEMBER CONNECTION (app.cad_engine.reviewed_connection_assembly.
ReviewedTwoMemberConnectionAssembly) rather than a single
GeneratedMemberGeometry. STEP 1 FINDING: GeneratedConnectionAssembly
(the 7K/7L two-member connection geometry) already carries `.plate`
(the actual positioned CadQuery plate solid) and `.holes` (a list of
GeneratedHole, measured off that same plate) in EXACTLY the shape
GeneratedConnection (Milestone 6D, the single-member connection
contract this module already renders via _draw_connection_detail())
uses — the only fields GeneratedConnectionAssembly lacks are
connection_type/position/outward_normal, all copied straight from the
ValidatedConnection/ConnectionAttachment objects the assembly already
carries. _connection_assembly_as_generated_connection() below is
therefore a plain, lossless adapter (no new hole/plate representation,
no rebuild from spec metadata) letting _draw_connection_detail() be
reused COMPLETELY UNCHANGED for the connection detail view (View 2) —
its only new parameter, `title`, defaults to preserving the exact
single-member behaviour for every existing call site.

View 1 (connection elevation, _draw_two_member_elevation()) and View 3
(two-member title block, _draw_two_member_title_block()) are new,
since neither an existing single-member elevation (one member, local
[0, length_mm] frame) nor the existing title block (one member's
mark/section/length) has a project-space, two-member equivalent to
reuse. Both read geometry exclusively from each object's own actual,
already-generated BoundingBox()/mark/section_name/length_mm — never
from plate/hole/member input specs — matching this module's existing
architecture rule stated above. _draw_two_member_title_block() reuses
_draw_tb_grid_row() (the same title-block row primitive
_draw_title_block() already uses) with two member rows instead of one;
no new title-block rendering primitive was needed.
"""
import datetime as _datetime
import math
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.cad_engine.assembly_schedule import AssemblySchedule
from app.cad_engine import drawing_contracts, hole_layout
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.interface import GeneratedConnection
from app.cad_engine.member_face_projection import (
    MAXIMUM_ASSEMBLY_FACE_PROJECTIONS,
    MEMBER_FACE_VIEW_INFO_ORIGIN_MM,
    MEMBER_FACE_VIEW_ORIGIN_MM,
    MEMBER_FACE_VIEW_REGION_MM,
    MEMBER_FACE_VIEW_SCALE,
    MemberFaceProjection,
    MemberFaceProjectionError,
    assembly_member_hole_projections,
)
from app.cad_engine.member_hole_occlusion import (
    HOLE_FULLY_OCCLUDED,
    HOLE_PARTIALLY_OCCLUDED,
    HOLE_VISIBLE,
)
from app.cad_engine.solid_projection import (
    CONNECTION_ELEVATION_ORIGIN_MM,
    CONNECTION_ELEVATION_SCALE,
    CONNECTION_ELEVATION_VIEW,
    ProjectionError,
    assembly_projection_solids,
    project_solids,
    projected_drawing_evidence,
    verify_projected_drawing,
)
from app.cad_engine.multi_member_connection import MEMBER_LABEL_LETTERS, member_label
from app.cad_engine.reviewed_placement_assembly import (
    ReviewedPlacementAssembly,
    placement_display_label,
    placement_sheet_rows,
)
from app.drawing_generator import material_list
from app.drawing_generator.drafting_style import DEFAULT_STYLE as DRAFTING_STYLE
from app.drawing_generator.errors import DrawingValidationError

PAGE_SIZE = landscape(A3)  # 420 x 297 mm
PAGE_WIDTH_MM = PAGE_SIZE[0] / mm
PAGE_HEIGHT_MM = PAGE_SIZE[1] / mm

# Shared with 7AG's outline verification (see app.cad_engine.solid_projection).
ELEVATION_SCALE = CONNECTION_ELEVATION_SCALE   # 4000mm member -> 200mm on the page
ELEVATION_ORIGIN_MM = CONNECTION_ELEVATION_ORIGIN_MM
CROSS_SECTION_SCALE = 1 / 2

# --- Sheet border ---
OUTER_BORDER_INSET_MM = 8
INNER_BORDER_INSET_MM = 12
CONTENT_MARGIN_MM = 16  # nothing (views, dimensions, labels) may be drawn outside this inset

# --- View layout (mm, page coordinates) ---
CROSS_SECTION_ORIGIN_MM = (30, 54)
VIEW_GAP_MM = 50
TITLE_BLOCK_WIDTH_MM = 140
TITLE_BLOCK_ORIGIN_MM = (PAGE_WIDTH_MM - CONTENT_MARGIN_MM - TITLE_BLOCK_WIDTH_MM, CONTENT_MARGIN_MM)

# --- Shop material list ---
# A readable summary of the members a sheet draws, drawn in the sheet's own top-right info area
# (the slot the connection sheet uses for its general notes: NOTES_ORIGIN_MM). It appears ONLY
# when a caller supplies the matched catalogue row(s); with none, no list is drawn and nothing is
# invented. Its position is checked against the elevation and the title block, and against a
# conservative lower bound for the connection-detail column, before anything is drawn.
MATERIAL_LIST_WIDTH_MM = 140
MATERIAL_LIST_ORIGIN_MM = (PAGE_WIDTH_MM - CONTENT_MARGIN_MM - MATERIAL_LIST_WIDTH_MM, 232.0)
MATERIAL_LIST_TITLE_H_MM = 6.5
MATERIAL_LIST_HEADER_H_MM = 6.0
MATERIAL_LIST_ROW_H_MM = 5.2
#: Below this page height the right-hand column is treated as OCCUPIED by the connection-detail
#: view(s) — a deliberately CONSERVATIVE bound; the list must fit ABOVE it or the sheet is refused.
MATERIAL_LIST_BOTTOM_LIMIT_MM = 178.0
#: Column widths, as fractions of the block's width: mark, section, grade, length, qty, kg/m, kg.
_MATERIAL_LIST_COLUMNS = (0.14, 0.20, 0.11, 0.14, 0.08, 0.16, 0.17)

# --- Source-stated sheet material list (Milestone 1) ---
# The draughtsman's own SHOP MATERIAL LIST, printed BESIDE the catalogue comparison. It is a
# separate block from the catalogue-derived list above: the source's line weights and the
# catalogue's kg/m × length × quantity are different statements and must never be substituted.
SOURCE_MATERIAL_LIST_WIDTH_MM = 170
SOURCE_MATERIAL_LIST_ORIGIN_MM = (
    PAGE_WIDTH_MM - CONTENT_MARGIN_MM - SOURCE_MATERIAL_LIST_WIDTH_MM, 232.0)
SOURCE_MATERIAL_LIST_TITLE_H_MM = 6.5
SOURCE_MATERIAL_LIST_HEADER_H_MM = 6.0
SOURCE_MATERIAL_LIST_ROW_H_MM = 4.9
SOURCE_MATERIAL_LIST_NOTE_H_MM = 3.8
#: The source/catalogue/rounding notes plus the SHA-256 line, with clearance above the
#: block's bottom border. The SHA line used to share the border row and be crossed by it.
SOURCE_MATERIAL_LIST_NOTE_LINES = 4
SOURCE_MATERIAL_LIST_BOTTOM_PAD_MM = 3.0
#: The list may extend below the catalogue list's conservative limit because it occupies the
#: right-hand column only; it still refuses to reach the title block or the connection detail.
SOURCE_MATERIAL_LIST_BOTTOM_LIMIT_MM = 150.0
#: mark, section, grade, length, qty, area m2, source kg, catalogue kg.
_SOURCE_MATERIAL_LIST_COLUMNS = (0.11, 0.19, 0.07, 0.11, 0.05, 0.09, 0.16, 0.22)

# --- Connection detail views (Milestone 6E) ---
# A lone connection is drawn at the same size/position the single
# END_PLATE view has always used (to the right of the cross section).
# Two connections are drawn smaller, stacked in that same horizontal
# slot, ordered top-to-bottom by POSITION (never by list order) via
# _CONNECTION_POSITION_ORDER below.
CONNECTION_DETAIL_SINGLE_SCALE = CROSS_SECTION_SCALE
CONNECTION_DETAIL_STACKED_SCALE = 0.24
# The bottom slot's origin must clear the deepest dimension level drawn
# below a detail view's own origin (_DIM_LEVEL_DIAMETER_MM, plus a small
# margin) so nothing falls below CONTENT_MARGIN_MM; the top slot's origin
# must sit far enough above the bottom slot's own title line (its own
# origin + plate height + _TITLE_ABOVE_MM) to leave a clear gap, while
# staying clear of the elevation's dimension line above.
CONNECTION_DETAIL_SLOT_TOP_Y_MM = 148
CONNECTION_DETAIL_SLOT_BOTTOM_Y_MM = 44
_CONNECTION_POSITION_ORDER = {"START": 0, "END": 1}

# --- Dimension style (one consistent style, used everywhere) ---
# Derived from the shared drafting-style tokens so every sheet and every helper uses one
# hierarchy (see app/drawing_generator/drafting_style.py).
DIM_TICK_MM = DRAFTING_STYLE.dimensions.tick_length
DIM_ARROW_LENGTH_MM = DRAFTING_STYLE.dimensions.arrow_length
DIM_ARROW_HALF_WIDTH_MM = DRAFTING_STYLE.dimensions.arrow_half_width
DIM_ARROW_MIN_MM = DRAFTING_STYLE.dimensions.arrow_min_length
DIM_TEXT_OFFSET_MM = DRAFTING_STYLE.dimensions.text_offset
EXT_GAP_MM = DRAFTING_STYLE.dimensions.ext_gap
EXT_OVERSHOOT_MM = DRAFTING_STYLE.dimensions.ext_overshoot

# --- Line-weight hierarchy ---
LW_OBJECT = DRAFTING_STYLE.lines.object
LW_BORDER_OUTER = DRAFTING_STYLE.lines.border_outer
LW_BORDER_INNER = DRAFTING_STYLE.lines.border_inner
LW_TITLE_BLOCK = DRAFTING_STYLE.lines.title_block
LW_TABLE_RULE = DRAFTING_STYLE.lines.table_rule
LW_HEAVY_RULE = DRAFTING_STYLE.lines.heavy_rule
LW_DIMENSION = DRAFTING_STYLE.lines.dimension
LW_EXTENSION = DRAFTING_STYLE.lines.extension
LW_CENTERLINE = DRAFTING_STYLE.lines.centerline
LW_HARDWARE = DRAFTING_STYLE.lines.hardware

CENTERLINE_DASH = [6, 2, 1, 2]  # long dash, short dash — conventional centreline pattern
HARDWARE_DASH = [1.2, 1.2]      # fine dots — visually distinct from centrelines and hole outlines
#: A hidden-geometry convention for a reviewed hole that the placed assembly occludes.
#: It is deliberately distinguishable from a centreline and from a visible solid circle.
HIDDEN_MEMBER_HOLE_DASH = [1.8, 1.2]

# --- Text styles (shared drafting hierarchy) ---
FONT_SHEET_TITLE = DRAFTING_STYLE.type.sheet_title
FONT_VIEW_TITLE = DRAFTING_STYLE.type.view_title
FONT_MARK_LABEL = DRAFTING_STYLE.type.mark_label
FONT_DIM_TEXT = DRAFTING_STYLE.type.dimension
FONT_INFO_LABEL = DRAFTING_STYLE.type.info
FONT_TB_SUBTITLE = DRAFTING_STYLE.type.subtitle
FONT_TB_LABEL = DRAFTING_STYLE.type.table_label
FONT_TB_VALUE = DRAFTING_STYLE.type.table_value
FONT_NOTES_HEADING = DRAFTING_STYLE.type.notes_heading


@dataclass
class DrawingMetadata:
    """
    Presentation metadata for the title block. Internal to this
    module — callers of generate_fabrication_drawing_pdf() supply
    plain values (material, revision, date); build_pdf() assembles
    this. Never a source of geometry: nothing here is drawn as a
    dimension, only as title-block text.
    """
    drawing_number: str
    revision: str = "A"
    date: str = ""
    drawn_by: str = "STEELSPEC"
    checked_by: str = "—"
    units: str = "mm"
    scale: str = "NTS"
    #: The sheet's masthead subtitle. The default is the member/connection sheet's own wording,
    #: so every existing caller keeps the appearance it always had; a component-detail sheet
    #: states its own, so its masthead cannot be mistaken for a production fabrication drawing.
    sheet_subtitle: str = "FABRICATION DRAWING"
    # None (the default) means NO status is drawn at all — the title
    # block carries no STATUS cell, so the drawing never implies an
    # approval/issue state SteelSpec did not record (MILESTONE 7AW).
    # A caller-supplied status is printed verbatim, exactly as before.
    status: str | None = None
    material: str = "NOT SPECIFIED"
    project_id: str | None = None
    #: The SOURCE-SUPPORTED project display name (e.g. "Selby Square"). It is deliberately
    #: separate from `project_id`, which is the internal/workflow identifier. When supplied,
    #: the title block prints PROJECT NAME / PROJECT ID / SOURCE DRAWING on one row; when
    #: absent, the existing PROJECT / SOURCE DRAWING row is unchanged.
    project_name: str | None = None
    source_drawing_id: str | None = None
    #: Source provenance for a sheet whose material list was read from a source drawing. Both
    #: are presentation text; they are printed only when supplied and are never derived.
    source_document_sha256: str | None = None
    source_material_list_citation: str | None = None
    #: SOURCE-STATED mass/area for one component's own material-list row. They are printed
    #: only when supplied and are explicitly labelled SOURCE; a catalogue comparison value
    #: is never passed here or labelled as source.
    source_mass_kg: float | None = None
    source_area_m2: float | None = None
    #: Single-part sheets: the member's OWN preserved source references, as display text
    #: ("<drawing id> page <n>"). None (the default) draws NO source row, so every existing
    #: caller keeps its appearance; an EMPTY tuple is an explicit "none recorded" and draws
    #: SOURCE NOT RECORDED. Values are never parsed from the artifact.
    source_references: tuple[str, ...] | None = None
    #: M8E — the reviewed-placement sheet's own package provenance. The source VIEW is the
    #: placement-review block (not a captured drawing view); the source hash is the
    #: project's recorded source identity, and the citation is the recorded decision id.
    #: They are printed only on the placement sheet; every existing sheet is unchanged.
    sheet_source_view: str | None = None
    sheet_source_citation: str | None = None


def _attachment_placement_text(placement) -> str:
    """M63 — one reviewed attachment placement, verbatim, with its datum and frame.

    The offset is explicitly named as measured FROM the resolved member attachment
    face centroid TO the connection plate's local origin, so it cannot be mistaken
    for a plate dimension or a member length. The rotation uses the existing
    cq.Location convention and the frame identity is printed ON the value. Nothing
    here is re-derived from the projected drawing.
    """
    offset = placement.offset_mm
    rotation = placement.rotation_deg
    return (
        f"FROM {placement.surface_reference} FACE CENTROID TO CONNECTION ORIGIN  "
        f"OFFSET X {offset[0]:g} Y {offset[1]:g} Z {offset[2]:g} mm  "
        f"ROT {rotation[0]:g}/{rotation[1]:g}/{rotation[2]:g}°  "
        f"FRAME {placement.frame_id}"
    )


def _connection_location_text(location) -> str:
    """
    MILESTONE 7AW: the reviewed ConnectionLocation rendered with its own
    established field semantics (connection_location.ConnectionLocation's
    documented contract — x/y/z translations in mm in the shared project
    coordinate system, rotations in degrees). Every number printed here
    IS the reviewed value, verbatim; no reference frame beyond that
    contract is claimed ('FROM BASE'/'FROM TOP'-style labels are never
    invented). All six fields are always printed — a zero rotation is a
    real reviewed value, not an omission.
    """
    return (
        f"X {location.x:g}, Y {location.y:g}, Z {location.z:g} mm, "
        f"RX {location.rotation_x:g}°, RY {location.rotation_y:g}°, "
        f"RZ {location.rotation_z:g}°"
    )


def _draw_sheet_status_row(c, ox: float, cursor: float, width_mm: float,
                           metadata: DrawingMetadata) -> float:
    """
    MILESTONE 7AW: the bottom title-block row every sheet ends with —
    MATERIAL/UNITS/SCALE plus a deterministic PAGE cell ('1 OF 1': every
    sheet this module builds is a single A3 page, so the page count is
    the sheet's own fact, never an input). STATUS is drawn ONLY when the
    caller genuinely supplied one (see DrawingMetadata.status); an absent
    status draws no STATUS cell, so the drawing never implies an approval
    state that was never recorded.
    """
    cols: list[tuple[str, str]] = [
        ("MATERIAL", metadata.material),
        ("UNITS", metadata.units),
        ("SCALE", metadata.scale),
    ]
    if metadata.status:
        cols.append(("STATUS", metadata.status))
    cols.append(("PAGE", "1 OF 1"))
    return _draw_tb_grid_row(c, ox, cursor, width_mm, cols)


def _pt(value_mm: float) -> float:
    return value_mm * mm


def _draw_filled_arrowhead(c, tip_x: float, tip_y: float,
                           direction_x: float, direction_y: float) -> None:
    """A solid filled arrowhead whose TIP is at (tip_x, tip_y), pointing along the direction.

    Drafting convention: the arrowhead sits between the extension line and the dimension
    text, with its base toward the middle of the dimension line. Filled black, like the
    original draughtsman's sheets; the geometry it annotates is untouched.
    """
    norm = math.hypot(direction_x, direction_y)
    if norm == 0:
        return
    ux, uy = direction_x / norm, direction_y / norm
    base_x = tip_x - ux * DIM_ARROW_LENGTH_MM
    base_y = tip_y - uy * DIM_ARROW_LENGTH_MM
    px, py = -uy * DIM_ARROW_HALF_WIDTH_MM, ux * DIM_ARROW_HALF_WIDTH_MM
    path = c.beginPath()
    path.moveTo(_pt(tip_x), _pt(tip_y))
    path.lineTo(_pt(base_x + px), _pt(base_y + py))
    path.lineTo(_pt(base_x - px), _pt(base_y - py))
    path.close()
    c.setFillColorRGB(0.0, 0.0, 0.0)
    c.drawPath(path, stroke=0, fill=1)


def _draw_dimension_end(c, x_mm: float, y_mm: float, ux: float, uy: float,
                        line_length_mm: float) -> None:
    """One dimension endpoint: a filled arrow when the line is long enough, else a tick.

    The tick fallback is the conventional treatment for a dimension too short for opposing
    arrowheads; it prevents the two arrowheads (and the centred text) from colliding.
    """
    if abs(line_length_mm) >= DIM_ARROW_MIN_MM:
        _draw_filled_arrowhead(c, x_mm, y_mm, ux, uy)
        return
    c.setLineWidth(LW_DIMENSION)
    c.line(_pt(x_mm - uy * DIM_TICK_MM), _pt(y_mm + ux * DIM_TICK_MM),
           _pt(x_mm + uy * DIM_TICK_MM), _pt(y_mm - ux * DIM_TICK_MM))


def _draw_leader(c, x1_mm: float, y1_mm: float, x2_mm: float, y2_mm: float) -> None:
    """A thin leader from a label to its feature, with a filled arrow at the feature end."""
    c.setLineWidth(LW_EXTENSION)
    c.line(_pt(x1_mm), _pt(y1_mm), _pt(x2_mm), _pt(y2_mm))
    length = math.hypot(x2_mm - x1_mm, y2_mm - y1_mm)
    if length >= DIM_ARROW_MIN_MM:
        _draw_filled_arrowhead(c, x2_mm, y2_mm, x2_mm - x1_mm, y2_mm - y1_mm)


def _ext_range(from_v: float, to_v: float) -> tuple[float, float]:
    """
    Start/end (in the extension line's own axis) so the line begins a
    small gap away from the measured feature and overshoots slightly
    past the dimension line — standard drafting convention — working
    in either direction.
    """
    if to_v >= from_v:
        return from_v + EXT_GAP_MM, to_v + EXT_OVERSHOOT_MM
    return from_v - EXT_GAP_MM, to_v - EXT_OVERSHOOT_MM


def _draw_horizontal_dim(c, x1_mm: float, x2_mm: float, y_mm: float, label: str,
                          ext1_y: float | None = None, ext2_y: float | None = None) -> None:
    """
    A dimension line with end ticks and a centred label. If ext1_y/ext2_y
    are given, a thin extension line connects the actual feature point
    (x1, ext1_y) / (x2, ext2_y) to the dimension line, with a small gap
    at the feature end and a small overshoot past the dimension line —
    standard drafting practice.
    """
    c.setLineWidth(LW_EXTENSION)
    if ext1_y is not None:
        y_start, y_end = _ext_range(ext1_y, y_mm)
        c.line(_pt(x1_mm), _pt(y_start), _pt(x1_mm), _pt(y_end))
    if ext2_y is not None:
        y_start, y_end = _ext_range(ext2_y, y_mm)
        c.line(_pt(x2_mm), _pt(y_start), _pt(x2_mm), _pt(y_end))

    c.setLineWidth(LW_DIMENSION)
    c.line(_pt(x1_mm), _pt(y_mm), _pt(x2_mm), _pt(y_mm))
    length = abs(x2_mm - x1_mm)
    direction = 1.0 if x2_mm >= x1_mm else -1.0
    _draw_dimension_end(c, x1_mm, y_mm, direction, 0.0, length)
    _draw_dimension_end(c, x2_mm, y_mm, -direction, 0.0, length)
    c.setFont(*FONT_DIM_TEXT)
    c.drawCentredString(_pt((x1_mm + x2_mm) / 2), _pt(y_mm + DIM_TEXT_OFFSET_MM), label)


def _draw_vertical_dim(c, y1_mm: float, y2_mm: float, x_mm: float, label: str,
                        ext1_x: float | None = None, ext2_x: float | None = None) -> None:
    """Same as _draw_horizontal_dim, rotated — see its docstring for ext1_x/ext2_x."""
    c.setLineWidth(LW_EXTENSION)
    if ext1_x is not None:
        x_start, x_end = _ext_range(ext1_x, x_mm)
        c.line(_pt(x_start), _pt(y1_mm), _pt(x_end), _pt(y1_mm))
    if ext2_x is not None:
        x_start, x_end = _ext_range(ext2_x, x_mm)
        c.line(_pt(x_start), _pt(y2_mm), _pt(x_end), _pt(y2_mm))

    c.setLineWidth(LW_DIMENSION)
    c.line(_pt(x_mm), _pt(y1_mm), _pt(x_mm), _pt(y2_mm))
    length = abs(y2_mm - y1_mm)
    direction = 1.0 if y2_mm >= y1_mm else -1.0
    _draw_dimension_end(c, x_mm, y1_mm, 0.0, direction, length)
    _draw_dimension_end(c, x_mm, y2_mm, 0.0, -direction, length)
    c.saveState()
    c.translate(_pt(x_mm - 4), _pt((y1_mm + y2_mm) / 2))
    c.rotate(90)
    c.setFont(*FONT_DIM_TEXT)
    c.drawCentredString(0, 0, label)
    c.restoreState()


def _draw_view_title(c, x_mm: float, y_mm: float, text: str) -> None:
    c.setFont(*FONT_VIEW_TITLE)
    c.drawString(_pt(x_mm), _pt(y_mm), text)


def _draw_border(c) -> None:
    c.setLineWidth(LW_BORDER_OUTER)
    c.rect(_pt(OUTER_BORDER_INSET_MM), _pt(OUTER_BORDER_INSET_MM),
           _pt(PAGE_WIDTH_MM - 2 * OUTER_BORDER_INSET_MM), _pt(PAGE_HEIGHT_MM - 2 * OUTER_BORDER_INSET_MM),
           stroke=1, fill=0)
    c.setLineWidth(LW_BORDER_INNER)
    c.rect(_pt(INNER_BORDER_INSET_MM), _pt(INNER_BORDER_INSET_MM),
           _pt(PAGE_WIDTH_MM - 2 * INNER_BORDER_INSET_MM), _pt(PAGE_HEIGHT_MM - 2 * INNER_BORDER_INSET_MM),
           stroke=1, fill=0)


def _draw_elevation(c, geometry, origin_mm: tuple[float, float], depth_mm: float) -> float:
    """
    Simple side-view outline: a rectangle length x depth. The length
    dimension uses geometry.length_mm — the member's own cut length —
    never the combined solid's bounding box, which includes any
    attached connection's thickness (see module docstring /
    dxf_builder.py). If the solid extends past length_mm (an end
    plate), that extension is drawn edge-on as a second rectangle
    read from the real combined bounding box — not from plate
    thickness metadata. Returns the elevation's drawn length in page mm.
    """
    ox, oy = origin_mm
    length_page = geometry.length_mm * ELEVATION_SCALE
    depth_page = depth_mm * ELEVATION_SCALE

    _draw_view_title(c, ox, oy + depth_page + 20, "ELEVATION")

    c.setLineWidth(LW_OBJECT)
    c.rect(_pt(ox), _pt(oy), _pt(length_page), _pt(depth_page), stroke=1, fill=0)

    c.setFont(*FONT_MARK_LABEL)
    c.drawCentredString(_pt(ox + length_page / 2), _pt(oy + depth_page + 6), geometry.mark)

    _draw_horizontal_dim(c, ox, ox + length_page, oy - 10, f"{geometry.length_mm:g}", ext1_y=oy, ext2_y=oy)

    bbox = geometry.solid.val().BoundingBox()
    if bbox.zmax > geometry.length_mm + 1e-6:
        extra_page = (bbox.zmax - geometry.length_mm) * ELEVATION_SCALE
        c.rect(_pt(ox + length_page), _pt(oy), _pt(extra_page), _pt(depth_page), stroke=1, fill=0)

    return length_page


def _extract_end_face_topology(
    solid, face_selector: str = "<Z"
) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
    """
    Returns (outer_points, inner_wires_points) from one end face of
    the solid. For a simple closed profile (PFC, UB) inner_wires_points
    is empty — a strict superset of what dxf_builder._extract_bottom_profile()
    returns (outer only), so behaviour for PFC/UB is unchanged. For a
    hollow section (SHS, RHS) it has exactly one entry — the actual
    void boundary, read from the real solid, never reconstructed from
    width/depth/thickness metadata.
    """
    face = solid.faces(face_selector).val()
    outer_points = [(v.X, v.Y) for v in face.outerWire().Vertices()]
    inner_wires_points = [[(v.X, v.Y) for v in w.Vertices()] for w in face.innerWires()]
    return outer_points, inner_wires_points


def _draw_closed_path(c, points_page: list[tuple[float, float]]) -> None:
    path = c.beginPath()
    path.moveTo(_pt(points_page[0][0]), _pt(points_page[0][1]))
    for x, y in points_page[1:]:
        path.lineTo(_pt(x), _pt(y))
    path.close()
    c.setLineWidth(LW_OBJECT)
    c.drawPath(path, stroke=1, fill=0)


def _draw_cross_section(c, geometry, origin_mm: tuple[float, float]) -> tuple[float, float]:
    """
    The actual profile, read from the solid's own bottom face (never
    redrawn from depth/flange_width/width/thickness/etc.), scaled and
    drawn as real closed vector path(s) — the outer boundary always,
    plus each inner wire (a hollow section's actual void — SHS, RHS)
    when the face has one. Overall width/depth dimensions, flange/web
    thickness labels (I/H families), and wall-thickness labels (hollow
    families) are added where the profile's own geometry supports
    deriving them. Returns (width_mm, depth_mm) actually used, so the
    caller can lay out any further views without overlap.
    """
    ox, oy = origin_mm
    outer_points, inner_wires_points = _extract_end_face_topology(geometry.solid)
    xs = [p[0] for p in outer_points]
    ys = [p[1] for p in outer_points]
    x_min, y_min = min(xs), min(ys)
    width_mm = max(xs) - x_min
    depth_mm = max(ys) - y_min

    def to_page(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        return [
            (ox + (x - x_min) * CROSS_SECTION_SCALE, oy + (y - y_min) * CROSS_SECTION_SCALE)
            for x, y in points
        ]

    _draw_closed_path(c, to_page(outer_points))
    for inner_points in inner_wires_points:
        _draw_closed_path(c, to_page(inner_points))

    _draw_view_title(c, ox, oy + depth_mm * CROSS_SECTION_SCALE + 8, "CROSS SECTION")

    width_page = width_mm * CROSS_SECTION_SCALE
    depth_page = depth_mm * CROSS_SECTION_SCALE
    _draw_horizontal_dim(c, ox, ox + width_page, oy - 10, f"{width_mm:g}", ext1_y=oy, ext2_y=oy)
    _draw_vertical_dim(c, oy, oy + depth_page, ox - 10, f"{depth_mm:g}", ext1_x=ox, ext2_x=ox)

    # Flange/web thickness, derived from the outer boundary's own
    # geometry — ONLY when the waist level has 4 distinct X-crossings
    # (two flanges, symmetric about a central web: an I/H topology). A
    # 4-level Y-pattern alone is NOT sufficient to detect this: PFC's
    # 8-point C-shape also has exactly 4 distinct Y-levels, but only 2
    # X-crossings at the waist (one-sided web, not a symmetric I/H) —
    # so checking the waist X-crossing count first is what correctly
    # keeps these labels off a PFC (or SHS/RHS, which has only 2
    # Y-levels on its outer boundary anyway) drawing, without any
    # per-family branch anywhere in this module.
    label_y = oy - 24
    y_levels = sorted({round(y, 6) for y in ys})
    if len(y_levels) == 4:
        waist_y = y_levels[1]
        xs_at_waist = sorted(x for x, y in outer_points if abs(y - waist_y) < 1e-6)
        if len(xs_at_waist) == 4:
            flange_thickness_mm = y_levels[1] - y_levels[0]
            web_thickness_mm = xs_at_waist[2] - xs_at_waist[1]
            c.setFont(*FONT_INFO_LABEL)
            c.drawString(_pt(ox), _pt(label_y), f"FLANGE THK: {flange_thickness_mm:g} mm")
            label_y -= 5
            c.drawString(_pt(ox), _pt(label_y), f"WEB THK: {web_thickness_mm:g} mm")

    # Wall thickness, derived from the offset between the outer and
    # inner boundary's own coordinates — only meaningful when there's
    # exactly one inner wire (a genuine hollow section). Checked on
    # both axes (never assuming width == depth) even though only one
    # value is shown, since a uniform-wall hollow profile has the same
    # offset on both.
    if len(inner_wires_points) == 1:
        inner_points = inner_wires_points[0]
        inner_x_min = min(p[0] for p in inner_points)
        inner_y_min = min(p[1] for p in inner_points)
        wall_x_mm = inner_x_min - x_min
        wall_y_mm = inner_y_min - y_min
        c.setFont(*FONT_INFO_LABEL)
        c.drawString(_pt(ox), _pt(label_y), f"WALL THK: {wall_x_mm:g} mm")
        label_y -= 5
        if abs(wall_y_mm - wall_x_mm) > 1e-6:
            # A genuinely asymmetric wall would show up here — the
            # current CAD builder always produces a uniform wall, so
            # this branch is not expected to fire, but the drawing
            # would report it honestly rather than hiding it.
            c.drawString(_pt(ox), _pt(label_y), f"WALL THK (Y): {wall_y_mm:g} mm")

    return width_mm, depth_mm


# --- Connection detail dimension levels (mm, below/above a detail view's
# own origin — one consistent set of offsets regardless of scale/slot,
# chosen so the tightest (stacked, two-connection) layout still clears
# the page's bottom content margin). ---
_DIM_LEVEL_WIDTH_MM = 7      # width dimension, just below the plate
_DIM_LEVEL_SECONDARY_MM = 15  # hole offset / edge-distance chain
_DIM_LEVEL_DIAMETER_MM = 23   # "Ø.. mm" label
_TITLE_ABOVE_MM = 9
_CONNECTION_ID_ABOVE_MM = 2
_CHAIN_RIGHT_GAP_MM = 10


def _connection_view_title(connection) -> str:
    return f"{connection.position} CONNECTION"


def _connection_hole_records(connection) -> list[tuple[float, float, float]]:
    """
    (radius_mm, rel_x_mm, rel_y_mm) for every hole on this connection,
    relative to its own plate's actual bottom-left corner. The ONLY
    geometry sources here are GeneratedConnection.geometry_bounds and
    GeneratedConnection.holes — nothing is recomputed from a
    hole-diameter/spacing specification.
    """
    bounds = connection.geometry_bounds
    return [
        (hole.diameter / 2, hole.center[0] - bounds.xmin, hole.center[1] - bounds.ymin)
        for hole in connection.holes
    ]


def _draw_hole_line_dims(c, ox, oy, plate_right, plate_top, holes,
                          x_rel: float, ys_rel: tuple[float, float], height_mm: float, scale: float) -> None:
    """
    A single vertical line of holes (e.g. a 2-hole END_PLATE pattern):
    one shared vertical centreline through both holes plus a short
    horizontal tick through each; a horizontal offset dimension from
    the plate's left edge to the hole centreline; and a bottom-edge ->
    hole -> hole -> top-edge vertical dimension chain. Every value
    comes from the actual (x_rel, ys_rel) hole coordinates already
    extracted from GeneratedConnection.holes — never a vertical_spacing
    input value.
    """
    y_lo_rel, y_hi_rel = ys_rel
    hole_x_page = ox + x_rel * scale
    y_lo_page, y_hi_page = oy + y_lo_rel * scale, oy + y_hi_rel * scale
    radius_page = holes[0][0] * scale

    c.setLineWidth(LW_CENTERLINE)
    c.setDash(CENTERLINE_DASH)
    c.line(_pt(hole_x_page), _pt(y_lo_page - 2 * radius_page), _pt(hole_x_page), _pt(y_hi_page + 2 * radius_page))
    for _r, rel_x, rel_y in holes:
        page_x, page_y = ox + rel_x * scale, oy + rel_y * scale
        c.line(_pt(page_x - radius_page - 4), _pt(page_y), _pt(page_x + radius_page + 4), _pt(page_y))
    c.setDash([])

    _draw_horizontal_dim(c, ox, hole_x_page, oy - _DIM_LEVEL_SECONDARY_MM, f"{x_rel:g}", ext1_y=oy, ext2_y=oy)

    chain_x = plate_right + _CHAIN_RIGHT_GAP_MM
    _draw_vertical_dim(c, oy, y_lo_page, chain_x, f"{y_lo_rel:g}", ext1_x=plate_right, ext2_x=plate_right)
    _draw_vertical_dim(c, y_lo_page, y_hi_page, chain_x, f"{y_hi_rel - y_lo_rel:g}",
                        ext1_x=plate_right, ext2_x=plate_right)
    _draw_vertical_dim(c, y_hi_page, plate_top, chain_x, f"{height_mm - y_hi_rel:g}",
                        ext1_x=plate_right, ext2_x=plate_right)


def _draw_hole_row_dims(c, ox, oy, plate_right, plate_top, holes,
                        xs_rel: tuple[float, float], y_rel: float,
                        width_mm: float, height_mm: float, scale: float) -> None:
    """
    A single HORIZONTAL row of holes (e.g. a 2-hole plate whose holes lie along its length): one
    shared horizontal centreline through both holes plus a short vertical tick through each; a
    vertical offset dimension from the plate's bottom edge to the hole centreline; and a
    left-edge -> hole -> hole -> right-edge horizontal dimension chain below the plate.

    It is the exact mirror of `_draw_hole_line_dims()` (the vertical line), added because a plate
    whose holes lie in a ROW is as unambiguous as one whose holes lie in a column — one distinct Y
    and two distinct X, with exactly two holes — and until now it drew no dimensions at all.
    Every value comes from the actual (xs_rel, y_rel) hole coordinates already measured off the
    solid, never a spacing input value.
    """
    x_lo_rel, x_hi_rel = xs_rel
    hole_y_page = oy + y_rel * scale
    x_lo_page, x_hi_page = ox + x_lo_rel * scale, ox + x_hi_rel * scale
    radius_page = holes[0][0] * scale

    c.setLineWidth(LW_CENTERLINE)
    c.setDash(CENTERLINE_DASH)
    c.line(_pt(x_lo_page - 2 * radius_page), _pt(hole_y_page),
           _pt(x_hi_page + 2 * radius_page), _pt(hole_y_page))
    for _r, rel_x, rel_y in holes:
        page_x, page_y = ox + rel_x * scale, oy + rel_y * scale
        c.line(_pt(page_x), _pt(page_y - radius_page - 4),
               _pt(page_x), _pt(page_y + radius_page + 4))
    c.setDash([])

    chain_x = plate_right + _CHAIN_RIGHT_GAP_MM
    _draw_vertical_dim(c, oy, hole_y_page, chain_x, f"{y_rel:g}", ext1_x=plate_right,
                       ext2_x=plate_right)

    chain_y = oy - _DIM_LEVEL_SECONDARY_MM
    _draw_horizontal_dim(c, ox, x_lo_page, chain_y, f"{x_lo_rel:g}", ext1_y=oy, ext2_y=oy)
    _draw_horizontal_dim(c, x_lo_page, x_hi_page, chain_y, f"{x_hi_rel - x_lo_rel:g}",
                         ext1_y=oy, ext2_y=oy)
    _draw_horizontal_dim(c, x_hi_page, plate_right, chain_y, f"{width_mm - x_hi_rel:g}",
                         ext1_y=oy, ext2_y=oy)


def _draw_hole_grid_dims(c, ox, oy, plate_right, plate_top, holes,
                          xs_rel: tuple[float, float], ys_rel: tuple[float, float],
                          width_mm: float, height_mm: float, scale: float) -> None:
    """
    A symmetric 2x2 hole grid (e.g. a 4-hole END_PLATE pattern): two
    vertical centrelines (one per hole column) and two horizontal
    centrelines (one per hole row); a left-edge -> spacing -> right-edge
    horizontal dimension chain below the plate, and the equivalent
    bottom-edge -> spacing -> top-edge vertical chain to its right.
    Every value comes from the actual (xs_rel, ys_rel) distinct hole
    coordinates already extracted from GeneratedConnection.holes —
    never horizontal_spacing/vertical_spacing input values.
    """
    x_lo_rel, x_hi_rel = xs_rel
    y_lo_rel, y_hi_rel = ys_rel
    x_lo_page, x_hi_page = ox + x_lo_rel * scale, ox + x_hi_rel * scale
    y_lo_page, y_hi_page = oy + y_lo_rel * scale, oy + y_hi_rel * scale
    radius_page = holes[0][0] * scale

    c.setLineWidth(LW_CENTERLINE)
    c.setDash(CENTERLINE_DASH)
    for x_page in (x_lo_page, x_hi_page):
        c.line(_pt(x_page), _pt(y_lo_page - 2 * radius_page), _pt(x_page), _pt(y_hi_page + 2 * radius_page))
    for y_page in (y_lo_page, y_hi_page):
        c.line(_pt(x_lo_page - 2 * radius_page), _pt(y_page), _pt(x_hi_page + 2 * radius_page), _pt(y_page))
    c.setDash([])

    chain_y = oy - _DIM_LEVEL_SECONDARY_MM
    _draw_horizontal_dim(c, ox, x_lo_page, chain_y, f"{x_lo_rel:g}", ext1_y=oy, ext2_y=oy)
    _draw_horizontal_dim(c, x_lo_page, x_hi_page, chain_y, f"{x_hi_rel - x_lo_rel:g}", ext1_y=oy, ext2_y=oy)
    _draw_horizontal_dim(c, x_hi_page, plate_right, chain_y, f"{width_mm - x_hi_rel:g}", ext1_y=oy, ext2_y=oy)

    chain_x = plate_right + _CHAIN_RIGHT_GAP_MM
    _draw_vertical_dim(c, oy, y_lo_page, chain_x, f"{y_lo_rel:g}", ext1_x=plate_right, ext2_x=plate_right)
    _draw_vertical_dim(c, y_lo_page, y_hi_page, chain_x, f"{y_hi_rel - y_lo_rel:g}",
                        ext1_x=plate_right, ext2_x=plate_right)
    _draw_vertical_dim(c, y_hi_page, plate_top, chain_x, f"{height_mm - y_hi_rel:g}",
                        ext1_x=plate_right, ext2_x=plate_right)


def _bolt_geometry_record(bolt) -> tuple[float, float, float, float]:
    """
    (x_mm, y_mm, shaft_radius_mm, head_radius_mm) for one actual
    generated bolt solid (a cq.Workplane from GeneratedConnection.hardware,
    Milestone 6B), measured entirely from its own real CadQuery geometry
    — never from a physical_bolts input spec, and never from
    GeneratedHole.center (a different, independently-measured geometry
    source that happens to coincide with this one by construction, not
    by substitution):

      - (x, y): the bolt's own bounding-box centre in X/Y. A bolt is
        axisymmetric about its own vertical (Z) axis, so this IS the
        actual bolt axis position — measured from the bolt solid
        itself.
      - shaft_radius_mm: read off the bolt's own cylindrical (shaft)
        face — its circular edge's circumference — the same technique
        this project's CAD tests already use to verify shaft diameter.
      - head_radius_mm: half of the bolt's own overall bounding-box
        width. Every bolt's hex head is wider than its shaft, so the
        bolt's XY bounding box is governed by the head — this is the
        head's actual circumscribed (corner-to-corner) extent, a real
        measured quantity that scales directly with head_across_flats,
        though not numerically equal to it. A schematic circle (not a
        hex outline) is drawn from it — see _draw_connection_hardware()
        — sufficient for "a bolt exists here, at roughly this size"
        without claiming a precise hex drawing.

    Z-axis quantities (shaft length, head thickness) have no
    meaningful representation in the plate-face (XY-projection) view
    this feeds and are deliberately not extracted here.
    """
    bbox = bolt.val().BoundingBox()
    x = (bbox.xmin + bbox.xmax) / 2
    y = (bbox.ymin + bbox.ymax) / 2
    head_radius_mm = max(bbox.xlen, bbox.ylen) / 2

    shaft_faces = [f for f in bolt.val().Faces() if f.geomType() == "CYLINDER"]
    shaft_radius_mm = 0.0
    if shaft_faces:
        circle_edges = [e for e in shaft_faces[0].Edges() if e.geomType() == "CIRCLE"]
        if circle_edges:
            shaft_radius_mm = circle_edges[0].Length() / (2 * math.pi)

    return x, y, shaft_radius_mm, head_radius_mm


def _draw_connection_hardware(c, connection, origin_mm: tuple[float, float], scale: float) -> int:
    """
    A simple 2D orthographic representation of each ACTUAL physical
    bolt in connection.hardware (Milestone 6F): a dashed circle at the
    bolt's own measured head extent, plus a small centre-mark cross at
    its own measured shaft/axis position. A filled dot was tried first
    but rejected: this fixture's shaft radius is close to (START) or
    exactly equal to (END, both Ø20) the hole radius, so a filled
    circle there visually swallows the hole outline underneath it —
    exactly the "double-drawn/confusing" outcome this milestone warns
    against. A centre-mark cross stays legible and clearly distinct
    from the hole circle regardless of the shaft/hole size relationship.
    Consumes ONLY `connection` (never GeneratedMemberGeometry.solid,
    never GeneratedMemberGeometry.hardware, never a ValidatedConnection
    spec). connection.hardware == [] (physical bolts not requested)
    draws nothing — the view is unchanged from Milestone 6E. Returns
    the number of bolts drawn.
    """
    ox, oy = origin_mm
    bounds = connection.geometry_bounds
    x_min, y_min = bounds.xmin, bounds.ymin

    for bolt in connection.hardware:
        bolt_x, bolt_y, shaft_radius_mm, head_radius_mm = _bolt_geometry_record(bolt)
        page_x = ox + (bolt_x - x_min) * scale
        page_y = oy + (bolt_y - y_min) * scale

        c.setLineWidth(LW_HARDWARE)
        c.setDash(HARDWARE_DASH)
        c.circle(_pt(page_x), _pt(page_y), _pt(head_radius_mm * scale), stroke=1, fill=0)
        c.setDash([])

        mark_mm = max(shaft_radius_mm * scale * 0.55, 1.1)  # legible regardless of scale/shaft size
        c.setLineWidth(LW_HARDWARE)
        c.line(_pt(page_x - mark_mm), _pt(page_y), _pt(page_x + mark_mm), _pt(page_y))
        c.line(_pt(page_x), _pt(page_y - mark_mm), _pt(page_x), _pt(page_y + mark_mm))

    return len(connection.hardware)


_INFO_BLOCK_LINE_HEIGHT_MM = 4.0
_INFO_BLOCK_RIGHT_GAP_MM = 20  # beyond the vertical dimension chain, clear of its rotated labels


def _diameter_groups(diameters: list[float]) -> list[tuple[int, float]]:
    """
    (count, diameter_mm) for each distinct diameter present, sorted by
    diameter ascending — groups actual measured diameters, never
    assumes every hole/bolt in a connection shares one value.
    """
    counts = Counter(round(d, 3) for d in diameters)
    return sorted(((count, dia) for dia, count in counts.items()), key=lambda t: t[1])


def _diameter_summary_lines(label: str, diameters: list[float], suffix: str = "") -> list[str]:
    """
    "LABEL: n x Ø.." on one line when every value is the same diameter;
    a "LABEL:" header plus one indented line per distinct diameter when
    they differ (Milestone 6G's mixed-diameter handling). Returns []
    when `diameters` is empty — no invented "0 x Ø0" line.
    """
    if not diameters:
        return []
    groups = _diameter_groups(diameters)
    if len(groups) == 1:
        count, dia = groups[0]
        return [f"{label}: {count} × Ø{dia:g}{suffix}"]
    lines = [f"{label}:"]
    lines.extend(f"  {count} × Ø{dia:g}{suffix}" for count, dia in groups)
    return lines


def _pattern_summary_line(connection) -> str | None:
    """
    "PATTERN: .. V" for a genuine 2-hole vertical line, "PATTERN: .. H"
    for its exact mirror, a genuine 2-hole horizontal row, or
    "PATTERN: .. H x .. V" for a genuine symmetric 4-hole rectangular
    grid — determined from the actual distinct X/Y coordinates in
    connection.holes, and ONLY when the hole count exactly matches
    what that coordinate shape implies (2 holes for 1 distinct X / 2
    distinct Y; 2 holes for 2 distinct X / 1 distinct Y; 4 holes for
    2 distinct X / 2 distinct Y — with only 2
    unique values on each axis, 4 distinct points can only mean every
    combination is present, i.e. a genuine rectangular grid, not a
    coincidence). A MEASURED single hole has no grid, so it reports its
    own measured centre instead: "PATTERN: 1 HOLE X=.. Y=..". Any other
    hole count or coordinate shape returns None — Milestone 6G's "never
    label arbitrary geometry a pattern" safety rule — so an irregular
    layout gets no pattern line at all, rather than a misleading one.
    """
    holes = connection.holes
    if not holes:
        return None
    # ONE classification for the whole repository. It requires the hole COUNT to match the
    # shape, so a diagonal pair is UNSUPPORTED (no line) rather than being misread as a grid.
    layout = hole_layout.classify_centres(
        [(float(hole.center[0]), float(hole.center[1])) for hole in holes])
    return drawing_contracts.format_pattern_line(layout)


def _connection_info_lines(connection) -> list[str]:
    """
    The Milestone 6G fabrication-information summary for one
    connection: PLATE / HOLES / BOLTS / PATTERN, built entirely from
    GeneratedConnection's own generated geometry:
      - PLATE width/height/thickness: connection.geometry_bounds
        (xlen/ylen/zlen) — thickness is a max-min Z span, so it is
        correct whether the plate sits at negative Z (START) or beyond
        the member's length (END); never plates[0]['thickness'].
      - HOLES: connection.holes' own diameters; never bolts[0]['diameter'].
      - BOLTS: each hardware solid's own measured shaft diameter (see
        _bolt_geometry_record()); never physical_bolts['shaft_diameter'].
        Omitted entirely when connection.hardware is empty.
      - PATTERN: see _pattern_summary_line() — omitted unless the
        actual hole layout unambiguously supports it.
    """
    bounds = connection.geometry_bounds
    dimension_label = getattr(connection, "dimension_label", "PLATE")
    lines = [f"{dimension_label}: {bounds.xlen:g} × {bounds.ylen:g} × {bounds.zlen:g} mm"]

    if getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES:
        # An explicit reviewed no-hole plate states the absence plainly; it never
        # prints "0 ×" as though a zero-quantity hole pattern had been reviewed.
        lines.append("HOLES: NONE (REVIEWED NO_HOLES)")
    else:
        lines.extend(_diameter_summary_lines(
            "HOLES", [hole.diameter for hole in connection.holes]))

    bolt_shaft_diameters = [2 * _bolt_geometry_record(bolt)[2] for bolt in connection.hardware]
    lines.extend(_diameter_summary_lines("BOLTS", bolt_shaft_diameters, suffix=" SHAFT"))

    pattern_line = _pattern_summary_line(connection)
    if pattern_line:
        lines.append(pattern_line)

    lines.extend(getattr(connection, "extra_info_lines", ()) or ())
    # M5A — a reviewed BOLT CALL-OUT on a single-member generated connection. The two-member
    # path already carries its rows in `extra_info_lines` and its wrapper connection has no
    # `reviewed_bolt_specifications`, so this adds nothing there (never a duplicate row).
    lines.extend(_reviewed_bolt_callout_lines(connection))
    return lines


def _draw_connection_info_block(c, connection, plate_right: float, plate_top: float) -> None:
    """
    Draws _connection_info_lines() as a small left-aligned text block
    to the right of the plate's own dimension chain — a region with no
    other content at any connection-detail scale/slot this module
    uses, chosen specifically to avoid crossing dimension lines or
    colliding with bolt graphics (Milestone 6G's explicit visual
    requirement).
    """
    lines = _connection_info_lines(connection)
    if not lines:
        return
    info_x = plate_right + _CHAIN_RIGHT_GAP_MM + _INFO_BLOCK_RIGHT_GAP_MM
    c.setFont(*FONT_INFO_LABEL)
    y = plate_top
    for line in lines:
        c.drawString(_pt(info_x), _pt(y), line)
        y -= _INFO_BLOCK_LINE_HEIGHT_MM


def _draw_connection_detail(c, connection, origin_mm: tuple[float, float], scale: float,
                             title: str | None = None) -> tuple[float, float]:
    """
    One connection's detail view — plate outline, hole circles,
    centrelines and dimensions — drawn entirely from the Milestone 6D
    geometry contract: GeneratedConnection.geometry_bounds for the
    plate's own actual bounding box, GeneratedConnection.holes for
    every circle/dimension. This function is handed exactly one
    GeneratedConnection; it never touches GeneratedMemberGeometry.solid,
    so there is no connection topology here to rediscover from raw
    CadQuery faces/wires — unlike the Milestone-2/3 _draw_end_plate_view()
    this replaces, which read geometry.solid.faces(">Z") directly. Works
    identically for any hole pattern shape or section family: it only
    ever asks "how many distinct hole X/Y coordinates are there", never
    "which family" or "how many holes did the input spec request".
    Returns (width_page, height_page) actually drawn.

    `title`, added in Milestone 7T, overrides the default
    "{connection.position} CONNECTION" heading (_connection_view_title())
    — needed because a two-member GeneratedConnectionAssembly's
    `.position`-equivalent field has no single-member positional
    meaning (see pdf_builder.build_connection_pdf()). Every existing
    single-member call site omits it and keeps its exact prior heading.
    """
    ox, oy = origin_mm
    bounds = connection.geometry_bounds
    width_mm, height_mm = bounds.xlen, bounds.ylen
    width_page, height_page = width_mm * scale, height_mm * scale
    plate_right, plate_top = ox + width_page, oy + height_page

    c.setLineWidth(LW_OBJECT)
    outline = getattr(connection, "outline", None)
    if outline:
        # M7 — a cut plate is drawn from its MEASURED outline, as explicit m/l segments (a
        # `rect` operator cannot express a notch and is not what the verifier reads). The
        # dimensions and hole anchors remain on the bounding box, which the outline retains.
        path = c.beginPath()
        for index, (x_mm, y_mm) in enumerate(outline):
            page_x = ox + (float(x_mm) - bounds.xmin) * scale
            page_y = oy + (float(y_mm) - bounds.ymin) * scale
            if index == 0:
                path.moveTo(_pt(page_x), _pt(page_y))
            else:
                path.lineTo(_pt(page_x), _pt(page_y))
        # Draw the closing edge as an explicit `l` (not only `h`), so the verifier's
        # m/l segment reader sees the whole outline.
        first_x = ox + (float(outline[0][0]) - bounds.xmin) * scale
        first_y = oy + (float(outline[0][1]) - bounds.ymin) * scale
        path.lineTo(_pt(first_x), _pt(first_y))
        path.close()
        c.drawPath(path, stroke=1, fill=0)
    else:
        c.rect(_pt(ox), _pt(oy), _pt(width_page), _pt(height_page), stroke=1, fill=0)

    _draw_view_title(c, ox, plate_top + _TITLE_ABOVE_MM, title or _connection_view_title(connection))
    c.setFont(*FONT_INFO_LABEL)
    c.drawString(_pt(ox), _pt(plate_top + _CONNECTION_ID_ABOVE_MM), connection.connection_id)

    holes = _connection_hole_records(connection)
    for radius_mm, rel_x, rel_y in holes:
        page_x, page_y = ox + rel_x * scale, oy + rel_y * scale
        c.setLineWidth(LW_OBJECT)
        c.circle(_pt(page_x), _pt(page_y), _pt(radius_mm * scale), stroke=1, fill=0)

    # Physical bolt hardware (Milestone 6F) — optional; draws nothing when
    # connection.hardware is empty, leaving the Milestone 6E view unchanged.
    # Drawn from connection.hardware alone (this connection's own generated
    # bolts, never GeneratedMemberGeometry.hardware's flat cross-connection
    # list), so ownership is inherently correct — there is nothing here to
    # get wrong by mixing up which bolts belong to this connection.
    _draw_connection_hardware(c, connection, (ox, oy), scale)

    # Fabrication-information summary (Milestone 6G) — PLATE/HOLES/BOLTS/
    # PATTERN, the one place this information now lives (replacing the
    # standalone "Ø.. mm" / "N BOLTS" labels earlier milestones drew).
    _draw_connection_info_block(c, connection, plate_right, plate_top)

    _draw_horizontal_dim(c, ox, plate_right, oy - _DIM_LEVEL_WIDTH_MM, f"{width_mm:g}", ext1_y=oy, ext2_y=oy)
    _draw_vertical_dim(c, oy, plate_top, ox - 10, f"{height_mm:g}", ext1_x=ox, ext2_x=ox)

    distinct_x = sorted({round(rel_x, 6) for _r, rel_x, _ry in holes})
    distinct_y = sorted({round(rel_y, 6) for _r, _rx, rel_y in holes})

    if len(distinct_x) == 1 and len(distinct_y) == 2:
        _draw_hole_line_dims(c, ox, oy, plate_right, plate_top, holes,
                              distinct_x[0], (distinct_y[0], distinct_y[1]), height_mm, scale)
    elif len(distinct_x) == 2 and len(distinct_y) == 1:
        _draw_hole_row_dims(c, ox, oy, plate_right, plate_top, holes,
                            (distinct_x[0], distinct_x[1]), distinct_y[0],
                            width_mm, height_mm, scale)
    elif len(distinct_x) == 2 and len(distinct_y) == 2:
        _draw_hole_grid_dims(c, ox, oy, plate_right, plate_top, holes,
                              (distinct_x[0], distinct_x[1]), (distinct_y[0], distinct_y[1]),
                              width_mm, height_mm, scale)

    return width_page, height_page


# --------------------------------------------------------------------------------------
# COMPONENT-LEVEL PLATE DETAIL — a plate with holes and NO member behind it.
#
# WHY THIS EXISTS: `build_pdf` draws a plate only as a CONNECTION on a member, so a plate
# component on its own (the PL002 proof) had no way to reach a drawing. This entry point takes
# measured bounds and MEASURED hole records and reuses the existing detail-view primitives —
# the same outline, circle, centreline and dimension code — without inventing a member, a
# carrier, a connection object or a weld.
#
# IT IS A GEOMETRY DEMONSTRATOR, and says so on the sheet: no carrier, no assembly and no weld
# is modelled or implied, and the sheet carries no approval state of any kind.
# --------------------------------------------------------------------------------------
#: The region of the sheet a COMPONENT PLATE may occupy, as (left, bottom, right, top) in mm.
#: It is the page's content box minus the room each surrounding element needs: the height
#: dimension chain and its labels on the left; the width dimension chain and the hole grid's
#: own chain below; and, on the right, the hole grid's vertical chain plus the PLATE/HOLES/
#: PATTERN information block (whose text is NOT scaled, so its width must be reserved in full).
#: The top keeps the view title and the demonstrator note clear; the bottom keeps the whole
#: hole chain ABOVE the source-notes band, so a supplied notes block can never collide with it.
from app.cad_engine.component_layout import (  # noqa: E402 — the shared pure layout arithmetic
    COMPONENT_MIN_SCALE,
    COMPONENT_PLATE_REGION_MM,
    component_layout as _pure_component_layout,
)

# --- Source-notes block on a component sheet (the plate region's own free band) ---------------
#: The component sheet's notes origin and lower limit. The band it may use is the strip BELOW the
#: plate region's reserve (bottom 120 mm; its lowest hole chain is 15 mm below the plate origin,
#: i.e. at or above 105 mm) and ABOVE the title block. A component title block has at most five
#: grid rows when source identity + source SHA-256 + source mass/area are all present:
#: origin 16 mm + 9 + 6.5 + 10.5*5 = 84 mm. The limit sits just above that maximum. Notes are
#: drawn DOWNWARD from the origin, so `build_component_plate_pdf` refuses a block that would reach
#: the limit rather than let it run into the title block or over a dimension chain.
COMPONENT_NOTES_ORIGIN_MM = (32.0, 103.0)
COMPONENT_NOTES_BOTTOM_LIMIT_MM = 84.5

#: The heading an INCOMPLETE component sheet's block carries, so the reason a plate is not
#: fabrication-ready is stated on the sheet itself and never inferred from a missing dimension.
COMPONENT_INCOMPLETE_HEADING = "INCOMPLETE — HOLES NOT DRAWN; HUMAN REVIEW REQUIRED"


def _component_layout(plate_bounds) -> tuple[tuple[float, float], float]:
    """The (origin, scale) that fits a plate's MEASURED bounds into the sheet, or a refusal.

    The scale is chosen from the plate's own measured extent against the reserved region, and
    the plate is centred in it; every dimension and hole position is then drawn at that scale,
    so page fit changes the DRAWING and never the model or its measurements. Invalid bounds —
    non-finite, zero or negative — and a plate that cannot fit legibly are refused.
    """
    try:
        return _pure_component_layout(
            float(plate_bounds.xlen), float(plate_bounds.ylen))
    except ValueError as error:
        raise DrawingValidationError(str(error)) from error
#: The view title names the hole count the MEASURED geometry actually has — never a fixed
#: number that a different plate would contradict.
COMPONENT_DETAIL_TITLE_TEMPLATE = "{count}-HOLE PLATE — COMPONENT DETAIL"
#: The title an INCOMPLETE plate sheet carries. "{count}-HOLE PLATE" would misstate the case — a
#: sheet with zero drawn holes is not a plate with no holes; the heading says so plainly.
COMPONENT_INCOMPLETE_TITLE = "PLATE — HOLES NOT DRAWN"
#: The title an explicitly reviewed NO_HOLES plate carries. It must not print
#: "0-HOLE PLATE": a reviewed absence is not a zero-quantity normal pattern.
COMPONENT_NO_HOLES_TITLE = "NO-HOLE PLATE — COMPONENT DETAIL (REVIEWED)"
COMPONENT_DEMONSTRATOR_NOTE = (
    "COMPONENT-LEVEL GEOMETRY DEMONSTRATOR — NOT AN APPROVED FABRICATION DRAWING. "
    "Carrier member, connection assembly and 6 mm FWAR weld are NOT modelled."
)
#: The component sheet's masthead subtitle. It replaces the member/connection template's
#: generic "FABRICATION DRAWING" for THIS sheet only, so the title block states what the sheet
#: is rather than what it is not.
COMPONENT_SHEET_SUBTITLE = "COMPONENT DETAIL — DEMONSTRATOR"


@dataclass(frozen=True)
class _ComponentPlateView:
    """The minimum a detail view reads — bounds, holes — and NOTHING that implies a connection.

    `_draw_connection_detail` asks an object for `geometry_bounds`, `holes` and `hardware`
    (empty here, so no bolts are drawn) and for an identifier to print; this carries exactly
    those, so the existing drawing code is reused rather than copied. `connection_id` is
    deliberately empty: a plate component has no connection identity to state.
    """
    geometry_bounds: Any
    holes: tuple
    connection_id: str = ""
    hardware: tuple = ()
    holes_state: str | None = None
    dimension_label: str = "PLATE"
    extra_info_lines: tuple[str, ...] = ()
    #: M7 — the plate's measured outer outline, when it is not a plain rectangle. Vertices are
    #: in the plate's local (x, y) frame. None keeps the existing `c.rect` path.
    outline: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class _ComponentPlateGeometry:
    """The title block's mark/section/length, and deliberately no `connection_types` — so the
    sheet's connection row is omitted rather than drawn empty."""
    mark: str
    section_name: str
    length_mm: float


def build_component_plate_pdf(plate_bounds, holes, *, mark: str, section: str, length_mm: float,
                              quantity: int = 1, quantity_label: str | None = None,
                              material: str | None = None, revision: str = "A",
                              date: _datetime.date | None = None,
                              drawing_number: str | None = None,
                              general_notes=(), general_notes_source: str | None = None,
                              incomplete_notes=None, incomplete_source: str | None = None,
                              no_holes_confirmed: bool = False,
                              detail_title: str | None = None,
                              dimension_label: str = "PLATE",
                              extra_info_lines: tuple[str, ...] = (),
                              outline: tuple[tuple[float, float], ...] | None = None,
                              source_references: tuple[str, ...] | None = None,
                              source_document_sha256: str | None = None,
                              source_mass_kg: float | None = None,
                              source_area_m2: float | None = None,
                              demonstrator_note: str | None = None,
                              warning_banner: str | None = None) -> bytes:
    """One plate component's detail sheet, from MEASURED bounds and holes.

    `plate_bounds` is the plate solid's own bounding box and `holes` are hole records whose
    centres and diameters were measured from that solid (see
    `interface.generate_component_plate_detail_pdf`, the only intended caller). Nothing here
    recomputes a hole position from a spacing specification, and `status` is deliberately not
    a parameter: a demonstrator sheet carries no approval state.

    `general_notes` / `general_notes_source` are OPTIONAL and opt-in: when supplied they are
    drawn as a source-attributed notes block in the component sheet's own free band (see
    `COMPONENT_NOTES_ORIGIN_MM`), reusing `_validate_general_notes` / `_draw_general_notes`
    unchanged — the same evidence-only mechanism the connection sheet uses. They are SOURCE
    EVIDENCE, not geometry: nothing here places, sizes or draws a weld. A note without its
    source, a source with no note, an over-wide note, and a block that would reach the title
    block are each REFUSED rather than clipped, overlapped or omitted.

    `incomplete_notes` / `incomplete_source` are the OTHER optional block, and they exist for one
    case only: a plate whose HOLES are not established is drawn WITHOUT holes, under an INCOMPLETE
    heading that says so, with one line per reason. Holes are then NOT required (and no hole is
    invented); a plate is hole-less here only because the caller stated why. Supplying both blocks
    is refused — a sheet states either its source notes or why it is incomplete.

    `no_holes_confirmed=True` is the DISTINCT explicit reviewed state: the plate is drawn with
    no holes and the sheet states `NO-HOLES ... (REVIEWED)` / `HOLES: NONE (REVIEWED NO_HOLES)`.
    It is never inferred from an empty hole list; it must be supplied by the reviewed path, and
    it cannot be combined with incomplete_notes (the two statements contradict).
    """
    if not mark or not isinstance(mark, str):
        raise DrawingValidationError("A component plate drawing requires a member mark.")
    if not section or not isinstance(section, str):
        raise DrawingValidationError("A component plate drawing requires a section designation.")
    if not isinstance(length_mm, (int, float)) or isinstance(length_mm, bool) or length_mm <= 0:
        raise DrawingValidationError(
            f"A component plate drawing requires a positive length (got {length_mm!r})."
        )
    if quantity_label is not None and (
            not isinstance(quantity_label, str) or not quantity_label.strip()):
        raise DrawingValidationError(
            f"quantity_label must be a non-empty string or absent (got {quantity_label!r}); "
            "an unknown quantity is never silently defaulted in the title block.")
    if warning_banner is not None and (
            not isinstance(warning_banner, str) or not warning_banner.strip()):
        raise DrawingValidationError(
            f"warning_banner must be a non-empty string or absent (got {warning_banner!r}).")
    if detail_title is not None and (
            not isinstance(detail_title, str) or not detail_title.strip()):
        raise DrawingValidationError("detail_title must be a non-empty string or absent")
    if not isinstance(dimension_label, str) or not dimension_label.strip():
        raise DrawingValidationError("dimension_label must be a non-empty string")
    if not isinstance(extra_info_lines, tuple) or not all(
            isinstance(line, str) and line.strip() for line in extra_info_lines):
        raise DrawingValidationError(
            "extra_info_lines must be a tuple of non-empty strings")

    incomplete = incomplete_notes is not None
    if incomplete and no_holes_confirmed:
        raise DrawingValidationError(
            "A component sheet cannot be both explicitly reviewed as NO_HOLES and marked "
            "incomplete; the two statements contradict each other."
        )
    if incomplete and general_notes:
        raise DrawingValidationError(
            "An incomplete component sheet states why its holes are not drawn; it does not also "
            "carry a separate source-notes block — supply one or the other."
        )
    if not holes and not incomplete and not no_holes_confirmed:
        raise DrawingValidationError(
            "A component plate drawing requires at least one measured hole; a hole-less plate is "
            "not this entry point's case and is never drawn as one with invented holes. A plate "
            "whose holes are not established is drawn with incomplete_notes, never a blank one; "
            "an explicitly reviewed NO_HOLES plate is drawn with no_holes_confirmed=True."
        )

    # The optional block, validated BEFORE anything is drawn (reusing the existing rule): either
    # a source-notes block, or — when the holes are not established — the INCOMPLETE statement.
    # A block that would run down into the title block is refused here rather than clipped.
    if incomplete:
        notes = _validate_general_notes(incomplete_notes, incomplete_source,
                                        origin_mm=COMPONENT_NOTES_ORIGIN_MM)
        notes_source, notes_heading = incomplete_source, COMPONENT_INCOMPLETE_HEADING
    else:
        notes = _validate_general_notes(general_notes, general_notes_source,
                                        origin_mm=COMPONENT_NOTES_ORIGIN_MM)
        notes_source, notes_heading = general_notes_source, NOTES_HEADING
    if notes:
        needed_mm = (len(notes) + 2) * _NOTES_LINE_HEIGHT_MM   # heading + notes + source line
        if COMPONENT_NOTES_ORIGIN_MM[1] - needed_mm < COMPONENT_NOTES_BOTTOM_LIMIT_MM:
            raise DrawingValidationError(
                f"The {len(notes)} note(s) do not fit the component sheet's block above the "
                f"title block ({needed_mm:g} mm needed, "
                f"{COMPONENT_NOTES_ORIGIN_MM[1] - COMPONENT_NOTES_BOTTOM_LIMIT_MM:g} mm available); "
                "they are refused rather than clipped or drawn over the title block."
            )

    metadata = DrawingMetadata(
        drawing_number=drawing_number or f"COMP-{mark}",
        revision=revision,
        date=(date or _datetime.date.today()).strftime("%d/%m/%Y"),
        material=material or "NOT SPECIFIED",
        # The masthead states what this sheet IS, so it cannot be mistaken for a production
        # fabrication drawing — the member and connection sheets keep their own wording.
        sheet_subtitle=COMPONENT_SHEET_SUBTITLE,
        # The member's OWN preserved source references. None draws no SOURCE row; an
        # explicit empty tuple draws SOURCE NOT RECORDED. Nothing is derived here.
        source_references=source_references,
        source_document_sha256=source_document_sha256,
        source_mass_kg=source_mass_kg,
        source_area_m2=source_area_m2,
    )

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    _draw_border(c)

    if warning_banner is not None:
        # A caller-requested safety warning is drawn in the bold view-title face rather than
        # the small info face, so an incomplete component cannot be mistaken for a normal
        # demonstrator.  Existing callers pass no warning_banner and keep the original note.
        c.setFont(*FONT_VIEW_TITLE)
        c.drawString(_pt(CONTENT_MARGIN_MM), _pt(PAGE_SIZE[1] / mm - CONTENT_MARGIN_MM - 4),
                     warning_banner)
    else:
        c.setFont(*FONT_INFO_LABEL)
        c.drawString(_pt(CONTENT_MARGIN_MM), _pt(PAGE_SIZE[1] / mm - CONTENT_MARGIN_MM - 4),
                     demonstrator_note or COMPONENT_DEMONSTRATOR_NOTE)

    # The plate is fitted to the sheet from its OWN measured bounds, so a plate of any size is
    # drawn inside the usable region at a scale that keeps every chain, label and the
    # information block clear — or refused (see _component_layout).
    origin_mm, scale = _component_layout(plate_bounds)
    _draw_connection_detail(
        c, _ComponentPlateView(
            geometry_bounds=plate_bounds, holes=tuple(holes),
            holes_state=HOLE_STATE_NO_HOLES if no_holes_confirmed else None,
            dimension_label=dimension_label,
            extra_info_lines=tuple(extra_info_lines),
            outline=tuple(outline) if outline is not None else None),
        origin_mm, scale,
        title=(detail_title or (
            COMPONENT_INCOMPLETE_TITLE if incomplete
            else COMPONENT_NO_HOLES_TITLE if no_holes_confirmed
            else COMPONENT_DETAIL_TITLE_TEMPLATE.format(count=len(holes)))),
    )
    _draw_title_block(
        c, _ComponentPlateGeometry(mark=mark, section_name=section, length_mm=float(length_mm)),
        quantity, metadata, TITLE_BLOCK_ORIGIN_MM, quantity_label=quantity_label,
    )

    if notes:
        _draw_general_notes(c, notes, notes_source, COMPONENT_NOTES_ORIGIN_MM,
                            heading=notes_heading)

    c.showPage()
    c.save()
    return buffer.getvalue()


def _fit_value_font(value: str, col_width_mm: float) -> tuple[str, float]:
    """The title-block value font, reduced only as far as needed to fit its own cell.

    This is a presentation rule, not a content rule: the value is never truncated, abbreviated
    or reworded. A long drawing number stays complete and legible; it simply uses a smaller
    size when the cell is narrow (the Sarsfield drawing-number overflow is the motivating case).
    """
    font_name, size = FONT_TB_VALUE
    available_pt = max(1.0, (col_width_mm - 4.0) * 72 / 25.4)
    width = stringWidth(value, font_name, size)
    if width <= available_pt:
        return font_name, size
    return font_name, max(5.0, size * available_pt / width)


def _draw_tb_grid_row(c, ox: float, top_y: float, width_mm: float,
                       cols: list[tuple[str, str]],
                       *,
                       label_font: tuple[str, float] | None = None) -> float:
    """
    One title-block row: a label sub-line above a bold value sub-line,
    in `len(cols)` evenly-split columns, with vertical dividers
    between them and a horizontal divider at the bottom. Returns the
    row's bottom Y.

    Labels are bold small caps-weight; values are bold and fitted to their own cell so a long
    drawing number cannot cross into its neighbour. The cell heights and positions are
    unchanged. `label_font` lets a caller state its own label size (the A007 demonstrator
    raises it to its minimum note size); every other caller keeps the shared default.
    """
    label_h, value_h = 4.2, 6.3
    row_h = label_h + value_h
    bottom_y = top_y - row_h
    col_w = width_mm / len(cols)

    for i, (label, value) in enumerate(cols):
        cx = ox + i * col_w
        if i > 0:
            c.setLineWidth(LW_TABLE_RULE)
            c.line(_pt(cx), _pt(bottom_y), _pt(cx), _pt(top_y))
        c.setFont(*(label_font or FONT_TB_LABEL))
        c.drawString(_pt(cx + 2), _pt(top_y - label_h + 1), label)
        c.setFont(*_fit_value_font(value, col_w))
        c.drawString(_pt(cx + 2), _pt(bottom_y + 1.6), value)

    c.setLineWidth(LW_TABLE_RULE)
    c.line(_pt(ox), _pt(bottom_y), _pt(ox + width_mm), _pt(bottom_y))
    return bottom_y


def _draw_title_block(c, geometry, quantity: int, metadata: DrawingMetadata,
                       origin_mm: tuple[float, float], *,
                       quantity_label: str | None = None) -> None:
    """
    Structured title block: sheet title, drawing-admin row (number/
    rev/date), member row (mark/section/length/qty), the sheet status
    row (material/units/scale/page — and status only when supplied),
    and a connection row only when the geometry actually has one —
    never shown on a bare member.
    """
    ox, oy_bottom = origin_mm
    width_mm = TITLE_BLOCK_WIDTH_MM

    connection_types = getattr(geometry, "connection_types", None) or []
    title_h, subtitle_h = 9.0, 6.5
    grid_row_h = 4.2 + 6.3
    has_source_mass = (
        metadata.source_mass_kg is not None or metadata.source_area_m2 is not None)
    has_source_row = metadata.source_references is not None or has_source_mass
    n_grid_rows = (
        3
        + (1 if connection_types else 0)
        + (1 if has_source_row else 0)
        + (1 if has_source_mass else 0)
    )
    total_h = title_h + subtitle_h + grid_row_h * n_grid_rows

    top_y = oy_bottom + total_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(ox), _pt(oy_bottom), _pt(width_mm), _pt(total_h), stroke=1, fill=0)

    cursor = top_y
    c.setFont(*FONT_SHEET_TITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - title_h + 2.5), "STEELSPEC")
    cursor -= title_h
    c.setLineWidth(LW_HEAVY_RULE)
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - subtitle_h + 2), metadata.sheet_subtitle)
    cursor -= subtitle_h
    c.setLineWidth(LW_TABLE_RULE)
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("DRAWING NO.", metadata.drawing_number),
        ("REV", metadata.revision),
        ("DATE", metadata.date),
    ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("MARK", geometry.mark),
        ("SECTION", geometry.section_name),
        ("LENGTH", f"{geometry.length_mm:g} mm"),
        ("QTY", quantity_label if quantity_label is not None else str(quantity)),
    ])
    cursor = _draw_sheet_status_row(c, ox, cursor, width_mm, metadata)
    if has_source_row:
        source_value = (
            "; ".join(metadata.source_references)
            if metadata.source_references else "NOT RECORDED"
        )
        if metadata.source_document_sha256:
            cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
                ("SOURCE", source_value),
                ("SOURCE SHA-256", metadata.source_document_sha256),
            ])
        else:
            cursor = _draw_tb_grid_row(
                c, ox, cursor, width_mm, [("SOURCE", source_value)])
    if has_source_mass:
        # The source list prints weight to 0.1 kg and area to 0.01 m2; keep that precision
        # so a source-stated cell is not restated with a different apparent accuracy.
        mass_value = (
            f"{float(metadata.source_mass_kg):.1f} kg"
            if metadata.source_mass_kg is not None else "NOT RECORDED"
        )
        area_value = (
            f"{float(metadata.source_area_m2):.2f} m²"
            if metadata.source_area_m2 is not None else "NOT RECORDED"
        )
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("SOURCE MASS", mass_value),
            ("SOURCE AREA", area_value),
        ])
    if connection_types:
        label = " + ".join(t.replace("_", " ") for t in connection_types)
        _draw_tb_grid_row(c, ox, cursor, width_mm, [("CONNECTION", label)])


# --- Milestone 7T: two-member reviewed connection drawing ---

_TWO_MEMBER_HOLE_TICK_HALF_MM = 2.0  # a projected mark, not a real dimension


def _connection_assembly_as_generated_connection(assembly):
    """
    Wraps a GeneratedConnectionAssembly's own `.plate`/`.holes`/
    `.hardware` (7K/7L) in the existing GeneratedConnection (Milestone
    6D) shape, so _draw_connection_detail() can be reused completely
    unchanged for the two-member case — and, unchanged, for 7AV's
    multi-member assembly, which carries the same
    connection_geometry.connection_id/plate/holes/hardware and
    connection.connection_type/position attributes. Not a new
    hole/plate representation and not a copy: `.plate` and `.holes`
    are the exact same objects the assembly already carries (see
    module docstring). `connection_type`/`position` are copied from
    the assembly's own ValidatedConnection — real, already-validated
    values, never invented — even though `position` has no
    single-member positional meaning for a two-member connection
    assembly (see build_connection_pdf() and
    build_multi_member_connection_pdf(), which always supply an
    explicit `title` to _draw_connection_detail() so `position` is
    never read for the heading here).
    """
    return GeneratedConnection(
        connection_id=assembly.connection_geometry.connection_id,
        connection_type=assembly.connection.connection_type,
        position=assembly.connection.position,
        plate=assembly.connection_geometry.plate,
        holes=assembly.connection_geometry.holes,
        hardware=assembly.connection_geometry.hardware,
        holes_state=assembly.connection_geometry.holes_state,
        extra_info_lines=(
            _reviewed_hole_feature_lines(
                assembly.connection, assembly.connection_geometry.holes)
            # M5 — a reviewed bolt CALL-OUT is evidence/display only. It is never hardware,
            # never a hole and never the `BOLTS: … SHAFT` line. Absent on every connection
            # that carries no reviewed call-out, so existing output is byte-identical.
            + _reviewed_bolt_callout_lines(assembly.connection)
        ),
    )


def _reviewed_bolt_callout_lines(connection) -> tuple[str, ...]:
    """The reviewed bolt CALL-OUT rows, or no rows at all.

    `reviewed_bolt_specifications` is an explicit, optional attribute of the connection; when it
    is absent (every production path today) this returns nothing and the sheet is unchanged.
    The rows are a source call-out record — never hardware, never a hole, never a drilling
    instruction — and they are drawn only through `extra_info_lines`.
    """
    lines: list[str] = []
    for specification in getattr(connection, "reviewed_bolt_specifications", ()) or ():
        address = getattr(specification, "source_address", None)
        drawing = getattr(address, "drawing_id", None)
        page = getattr(address, "page_number", None)
        detail = getattr(address, "detail_reference", None)
        if not (isinstance(drawing, str) and drawing.strip()
                and isinstance(page, int) and not isinstance(page, bool)
                and isinstance(detail, str) and detail.strip()):
            continue
        lines.extend(drawing_contracts.format_bolt_callout(
            quantity=specification.quantity,
            nominal_size=specification.nominal_size,
            grade_token=specification.grade_token,
            drawing_id=drawing.strip(),
            page=page,
            detail=detail.strip(),
        ))
    return tuple(lines)


def _reviewed_hole_feature_lines(connection, holes) -> tuple[str, ...]:
    """The SOURCE-LOCATED hole feature, from reviewed centres — or no rows at all.

    Emitted only when the connection carries an explicit reviewed centre set and the
    generated plate actually has holes with one unambiguous diameter. The rows state
    the plate void, its reviewed plate-frame centres (along_length, along_width) and
    the source drawing/page. They say plainly that this is NOT bolt hardware and NOT
    a drilling instruction: the source states a finished hole, not a fastener or a
    fabrication method. Nothing is derived from a spacing, and no row is invented when
    the reviewed location is absent.
    """
    centres = getattr(connection, "plate_hole_centres", None)
    if (not holes or centres is None
            or getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES):
        return ()
    diameters = sorted({round(float(hole.diameter), 6) for hole in holes})
    if len(diameters) != 1:
        return ()  # a mixed-diameter set is not one labelled hole feature
    return drawing_contracts.format_hole_feature_rows(
        count=len(holes),
        diameter=diameters[0],
        centres=centres,
        source_refs=getattr(connection, "source_refs", ()) or (),
    )


def _assembly_member_solids(assembly):
    """The assembly's placed member solids plus its generated connection plate."""
    return assembly_projection_solids(assembly)


def _draw_projected_edges(c, drawing) -> None:
    """Draw ONLY the HLR-visible edges of the placed solids as solid linework.

    Hidden edges are deliberately not drawn: the sheet reports their count in the
    elevation evidence block, and no hidden edge is promoted to a visible solid line.
    """
    c.setLineWidth(LW_OBJECT)
    for edge in drawing.visible_edges:
        for (x1, y1), (x2, y2) in zip(edge.points, edge.points[1:]):
            p1 = drawing.to_page((x1, y1))
            p2 = drawing.to_page((x2, y2))
            c.line(_pt(p1[0]), _pt(p1[1]), _pt(p2[0]), _pt(p2[1]))


def _draw_elevation_heading(c, drawing, origin_mm: tuple[float, float]) -> float:
    """The true-outline title and its measured evidence lines; returns the title baseline."""
    ox, oy = origin_mm
    title_y = oy + drawing.y_extent_mm * ELEVATION_SCALE + 20
    _draw_view_title(c, ox, title_y, "CONNECTION ELEVATION — TRUE SOLID OUTLINE")
    c.setFont(*FONT_INFO_LABEL)
    cursor = title_y - 4.5
    for line in projected_drawing_evidence(drawing):
        c.drawString(_pt(ox), _pt(cursor), line)
        cursor -= 3.6
    return title_y


def _draw_projected_elevation(c, assembly, origin_mm: tuple[float, float]):
    """Project the assembly's ACTUAL placed solids, verify, and draw the visible outline."""
    solids, members = _assembly_member_solids(assembly)
    try:
        drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
        verification = verify_projected_drawing(drawing, solids)
    except ProjectionError as error:
        raise DrawingValidationError(
            f"the true connection elevation cannot be projected from the placed solids: "
            f"{error}") from error
    if verification.status != "VERIFIED":
        detail = "; ".join(
            f"{check.code}: {check.detail}" for check in verification.failures)
        raise DrawingValidationError(
            f"the true connection elevation failed its own outline verification: "
            f"{detail}; the sheet is refused rather than drawn from an unverified "
            "projection")
    _draw_projected_edges(c, drawing)
    _draw_elevation_heading(c, drawing, origin_mm)
    return drawing, members


def _draw_two_member_elevation(c, assembly, origin_mm: tuple[float, float],
                               *, envelope_label: str | None = None,
                               envelope_note: str | None = None) -> tuple[float, float]:
    """
    TRUE PROJECTED side elevation of the actual reviewed connection.

    The member and plate OUTLINES are the HLR-visible edges of the ACTUAL placed solids
    (`app.cad_engine.solid_projection`), not axis-aligned bounding boxes. The view is the
    established connection-elevation camera: project Z horizontal, project Y vertical,
    viewing axis project X; the origin and uniform scale are unchanged. A rotated member
    therefore appears as its true silhouette, not as a rectangle.

    The connection plate's own bolt-hole positions are still shown as short projected
    ticks — not circles, which are reserved for the connection detail (View 2) and the
    dedicated member-face view. The overall dimension is the true projected Z extent.

    Returns (width_page, height_page) actually drawn.
    """
    ox, oy = origin_mm
    drawing, members = _draw_projected_elevation(c, assembly, origin_mm)

    c.setFont(*FONT_MARK_LABEL)
    for member in members:
        bbox = member.geometry.solid.val().BoundingBox()
        x1 = drawing.to_page((bbox.zmin, 0.0))[0]
        x2 = drawing.to_page((bbox.zmax, 0.0))[0]
        y_top = drawing.to_page((0.0, bbox.ymax))[1]
        # Keep the mark below the elevation evidence block (the lowest evidence baseline
        # sits 11.7 mm under the title, which is 8.3 mm above the geometry top).
        c.drawCentredString(_pt((x1 + x2) / 2), _pt(y_top + 3.0), member.mark)

    plate_bounds = assembly.connection_geometry.plate.val().BoundingBox()
    plate_mid_x = drawing.to_page(
        ((plate_bounds.zmin + plate_bounds.zmax) / 2, 0.0))[0]
    seen_y_page: set[float] = set()
    for hole in assembly.connection_geometry.holes:
        hy_page = round(drawing.to_page((0.0, hole.center[1]))[1], 3)
        if hy_page in seen_y_page:
            continue
        seen_y_page.add(hy_page)
        c.setLineWidth(LW_OBJECT)
        c.line(_pt(plate_mid_x - _TWO_MEMBER_HOLE_TICK_HALF_MM), _pt(hy_page),
               _pt(plate_mid_x + _TWO_MEMBER_HOLE_TICK_HALF_MM), _pt(hy_page))

    x_end_page = drawing.to_page((drawing.x_max, drawing.y_min))[0]
    dimension_text = f"{drawing.x_extent_mm:g}"
    if envelope_label:
        dimension_text = f"{dimension_text} {envelope_label}"
    _draw_horizontal_dim(c, ox, x_end_page, oy - 10, dimension_text, ext1_y=oy, ext2_y=oy)

    if envelope_note:
        # A concise source-supported footnote, in the free band BELOW the connection detail's
        # plate and dimensions, LEFT of the title block. It is presentation only: the
        # dimension above still comes from the geometry's own z_min/z_max.
        note_font = FONT_INFO_LABEL
        note_x = CONTENT_MARGIN_MM
        note_y = CONTENT_MARGIN_MM + 14.0
        note_width = TITLE_BLOCK_ORIGIN_MM[0] - note_x - 6.0
        width_pt = note_width * 72 / 25.4
        words = envelope_note.split()
        lines: list[str] = []
        current = ""
        for word in words:
            trial = word if not current else f"{current} {word}"
            if stringWidth(trial, *note_font) <= width_pt:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        if note_y - (len(lines) - 1) * 3.6 < CONTENT_MARGIN_MM + 2.0:
            raise DrawingValidationError(
                "the envelope note does not fit the free band below the connection detail; "
                "it is refused rather than overlapping the detail or title block.")
        c.setFont(*note_font)
        for line in lines:
            c.drawString(_pt(note_x), _pt(note_y), line)
            note_y -= 3.6

    return x_end_page - ox, drawing.y_extent_mm * ELEVATION_SCALE


def _draw_two_member_title_block(c, assembly, metadata: DrawingMetadata, origin_mm: tuple[float, float]) -> None:
    """
    The Milestone 7T title block: the same sheet-title/subtitle header
    and admin/status rows _draw_title_block() already draws (built with
    the identical _draw_tb_grid_row() primitive — no new title-block
    rendering logic), with one grid row per member (mark/section/length,
    from that member's own already-validated GeneratedMemberGeometry)
    instead of one grid row for a single member. QTY is omitted — a
    two-member connection drawing names two specific, individually
    marked members, not a repeated quantity of one identical part.

    MILESTONE 7AW: each member row also carries the member's OWN
    reviewed attachment semantics (ATTACH — the ConnectionAttachment
    the reviewed assembly pairs with that member, never inferred), and
    a CONNECTION LOCATION row prints the reviewed ConnectionLocation
    (see _connection_location_text()) between the member rows and the
    sheet status row.

    M63: one ATTACH PLACEMENT row per explicit reviewed placement prints
    the surface, plate face, offset (from the member face centroid to the
    connection origin), rotation and frame. The assembly carries those
    records; an assembly with none adds no row and the sheet is unchanged.
    """
    ox, oy_bottom = origin_mm
    width_mm = TITLE_BLOCK_WIDTH_MM
    member_a = assembly.member_a.geometry
    member_b = assembly.member_b.geometry

    title_h, subtitle_h = 9.0, 6.5
    grid_row_h = 4.2 + 6.3
    # Admin, member A, member B, connection location, status — plus the
    # project row when the caller supplied job identity (Milestone 7AR).
    # Absent identity is never invented: the row is simply not drawn,
    # and the default title-block height is unchanged.
    has_project_row = metadata.project_id is not None or metadata.source_drawing_id is not None
    has_source_hash = metadata.source_document_sha256 is not None
    placement_count = len(getattr(assembly, "attachment_placements", ()) or ())
    n_grid_rows = (
        (6 if has_project_row else 5)
        + (1 if has_source_hash else 0)
        + placement_count
    )
    total_h = title_h + subtitle_h + grid_row_h * n_grid_rows

    top_y = oy_bottom + total_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(ox), _pt(oy_bottom), _pt(width_mm), _pt(total_h), stroke=1, fill=0)

    cursor = top_y
    c.setFont(*FONT_SHEET_TITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - title_h + 2.5), "STEELSPEC")
    cursor -= title_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - subtitle_h + 2), "FABRICATION DRAWING")
    cursor -= subtitle_h
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("DRAWING NO.", metadata.drawing_number),
        ("REV", metadata.revision),
        ("DATE", metadata.date),
    ])
    if has_project_row:
        # Job identity, exactly as the caller supplied it (7AR: the
        # workflow passes its own project id and source drawing id —
        # identifiers, not engineering values). A cell without a value
        # reads NOT SPECIFIED, the title block's established honest
        # vocabulary for missing information.
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("PROJECT", metadata.project_id or "NOT SPECIFIED"),
            ("SOURCE DRAWING", metadata.source_drawing_id or "NOT SPECIFIED"),
        ])
    if has_source_hash:
        # MILESTONE 15 — the exact source document bytes, on the two-member sheet as well
        # as the existing multi-member path. A full-width row: the 64-character hash does
        # not fit a half-width cell. It is source provenance, never a generated identity.
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("SOURCE SHA-256", metadata.source_document_sha256),
        ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("MEMBER A", member_a.mark),
        ("SECTION", member_a.section_name),
        ("LENGTH", f"{member_a.length_mm:g} mm"),
        ("ATTACH", assembly.attachment_a.surface_reference),
    ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("MEMBER B", member_b.mark),
        ("SECTION", member_b.section_name),
        ("LENGTH", f"{member_b.length_mm:g} mm"),
        ("ATTACH", assembly.attachment_b.surface_reference),
    ])
    # M63 — the reviewed per-member placements, verbatim. Their datum and frame are
    # printed with each value; an assembly with no explicit placement adds no row.
    for placement in getattr(assembly, "attachment_placements", ()) or ():
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            (f"ATTACH PLACEMENT — {placement.member_mark}",
             _attachment_placement_text(placement)),
        ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("CONNECTION LOCATION", _connection_location_text(assembly.location)),
    ])
    _draw_sheet_status_row(c, ox, cursor, width_mm, metadata)


# --------------------------------------------------------------------------------------
# MILESTONE 35 — ASSEMBLY MEMBER-FACE VIEW.
#
# The reviewed member-face group is cut ONCE into the placed member solid (see
# app.cad_engine.member_face_projection). When the assembly carries such a group, the
# connection sheet gains ONE face view of that placed member: the selected leg face, the
# MEASURED hole circles and their chains. It is drawn in the sheet's reserved free area and
# never replaces or alters the connection elevation, connection detail, material lists,
# notes or title block. With no reviewed group, this function is never called and every
# existing sheet is unchanged.
# --------------------------------------------------------------------------------------
def _member_face_view_rect(projection: MemberFaceProjection) -> tuple[float, float, float, float]:
    ox, oy = MEMBER_FACE_VIEW_ORIGIN_MM
    return (
        ox, oy,
        ox + projection.width_mm * MEMBER_FACE_VIEW_SCALE,
        oy + projection.length_mm * MEMBER_FACE_VIEW_SCALE,
    )


def _face_normal_text(normal) -> str:
    """`-Y`/`+X` for an axis-aligned transformed normal, otherwise its measured vector."""
    rounded = tuple(round(float(value), 6) for value in normal)
    for index, axis in enumerate("XYZ"):
        if abs(abs(rounded[index]) - 1.0) <= 1e-6 and all(
                abs(rounded[other]) <= 1e-6
                for other in range(3) if other != index):
            return ("+" if rounded[index] > 0 else "-") + axis
    return "(" + ", ".join(f"{value:g}" for value in rounded) + ")"


def _face_rotation_text(rotation_deg) -> str:
    return (f"RX {rotation_deg[0]:g} RY {rotation_deg[1]:g} "
            f"RZ {rotation_deg[2]:g} deg")


def _draw_member_face_view(c, projection: MemberFaceProjection) -> tuple[float, float]:
    """Draw the placed member's reviewed face with its MEASURED holes and evidence.

    Every circle comes from `projection.holes`, which was measured off the placed solid and
    checked against the reviewed group. Dimensions reuse the existing hole-chain primitives.
    A face or summary block that does not fit the reserved area is REFUSED rather than
    clipped, scaled at an undocumented factor or drawn over another view.
    """
    if not isinstance(projection, MemberFaceProjection):
        raise DrawingValidationError(
            "the assembly face view requires a MemberFaceProjection "
            f"(got {type(projection).__name__}); no geometry is inferred.")
    ox, oy, right, top = _member_face_view_rect(projection)
    region = MEMBER_FACE_VIEW_REGION_MM
    if not (region[0] <= ox and region[1] <= oy and right <= region[2] and top <= region[3]):
        raise DrawingValidationError(
            f"the reviewed face {projection.member_mark!r} "
            f"({projection.width_mm:g} × {projection.length_mm:g} mm) does not fit the "
            f"reserved assembly face-view area {region!r} at the documented scale "
            f"{MEMBER_FACE_VIEW_SCALE:g}; the sheet is refused rather than clipped or "
            "drawn at an undocumented scale.")

    title_y = top + _TITLE_ABOVE_MM
    if title_y + FONT_VIEW_TITLE[1] * 25.4 / 72 > region[3]:
        raise DrawingValidationError(
            f"the reviewed face {projection.member_mark!r} leaves no room for its view "
            "title inside the reserved area; the sheet is refused rather than overlapping "
            "the notes or the connection elevation.")
    _draw_view_title(c, ox, title_y, f"MEMBER FACE — {projection.member_mark}")

    c.setLineWidth(LW_OBJECT)
    c.rect(_pt(ox), _pt(oy), _pt(right - ox), _pt(top - oy), stroke=1, fill=0)

    records = [
        (hole.diameter_mm / 2.0, hole.face_x_mm, hole.face_y_mm)
        for hole in projection.holes
    ]
    visibility = projection.hole_visibility
    for index, (radius_mm, face_x, face_y) in enumerate(records):
        state = visibility[index] if index < len(visibility) else None
        occluded = state is not None and state.status != HOLE_VISIBLE
        c.setLineWidth(LW_OBJECT)
        # A hole the placed assembly occludes is NEVER drawn as a visible solid-line
        # circle: it uses the sheet's hidden-geometry convention and the evidence block
        # states the measured occlusion state.
        c.setDash(HIDDEN_MEMBER_HOLE_DASH if occluded else [])
        c.circle(
            _pt(ox + face_x * MEMBER_FACE_VIEW_SCALE),
            _pt(oy + face_y * MEMBER_FACE_VIEW_SCALE),
            _pt(radius_mm * MEMBER_FACE_VIEW_SCALE),
            stroke=1, fill=0,
        )
        c.setDash([])

    # Face dimensions, then the same unambiguous hole chains the component detail uses.
    _draw_horizontal_dim(
        c, ox, right, oy - _DIM_LEVEL_WIDTH_MM,
        f"{projection.width_mm:g}", ext1_y=oy, ext2_y=oy)
    _draw_vertical_dim(
        c, oy, top, ox - 10, f"{projection.length_mm:g}", ext1_x=ox, ext2_x=ox)

    distinct_x = sorted({round(face_x, 6) for _r, face_x, _fy in records})
    distinct_y = sorted({round(face_y, 6) for _r, _fx, face_y in records})
    shape = (len(distinct_x), len(distinct_y))
    if shape == (1, 2) and len(records) == 2:
        _draw_hole_line_dims(
            c, ox, oy, right, top, records, distinct_x[0],
            (distinct_y[0], distinct_y[1]), projection.length_mm,
            MEMBER_FACE_VIEW_SCALE)
    elif shape == (2, 1) and len(records) == 2:
        _draw_hole_row_dims(
            c, ox, oy, right, top, records,
            (distinct_x[0], distinct_x[1]), distinct_y[0],
            projection.width_mm, projection.length_mm, MEMBER_FACE_VIEW_SCALE)
    elif shape == (2, 2) and len(records) == 4:
        _draw_hole_grid_dims(
            c, ox, oy, right, top, records,
            (distinct_x[0], distinct_x[1]), (distinct_y[0], distinct_y[1]),
            projection.width_mm, projection.length_mm, MEMBER_FACE_VIEW_SCALE)
    elif len(records) == 1:
        # A single measured hole has a location, not a spacing chain: offset from each edge.
        face_x, face_y = distinct_x[0], distinct_y[0]
        page_x = ox + face_x * MEMBER_FACE_VIEW_SCALE
        page_y = oy + face_y * MEMBER_FACE_VIEW_SCALE
        radius_page = records[0][0] * MEMBER_FACE_VIEW_SCALE
        c.setLineWidth(LW_CENTERLINE)
        c.setDash(CENTERLINE_DASH)
        c.line(_pt(page_x - radius_page - 3), _pt(page_y),
               _pt(page_x + radius_page + 3), _pt(page_y))
        c.line(_pt(page_x), _pt(page_y - radius_page - 3),
               _pt(page_x), _pt(page_y + radius_page + 3))
        c.setDash([])
        _draw_horizontal_dim(
            c, ox, page_x, oy - _DIM_LEVEL_SECONDARY_MM,
            f"{face_x:g}", ext1_y=oy, ext2_y=oy)
        _draw_vertical_dim(
            c, oy, page_y, right + _CHAIN_RIGHT_GAP_MM,
            f"{face_y:g}", ext1_x=right, ext2_x=right)

    is_rotated = any(abs(float(value)) > 1e-9
                     for value in projection.placement_rotation_deg)
    visible_count = sum(
        1 for item in projection.hole_visibility if item.status == HOLE_VISIBLE)
    partial_count = sum(
        1 for item in projection.hole_visibility
        if item.status == HOLE_PARTIALLY_OCCLUDED)
    hidden_count = sum(
        1 for item in projection.hole_visibility
        if item.status == HOLE_FULLY_OCCLUDED)
    lines = [
        f"FACE: {projection.width_mm:g} × {projection.length_mm:g} × "
        f"{projection.thickness_mm:g} mm",
        *_diameter_summary_lines(
            "HOLES", [hole.diameter_mm for hole in projection.holes]),
        "CENTRES: " + " | ".join(
            f"({hole.face_x_mm:g}, {hole.face_y_mm:g})" for hole in projection.holes),
        f"VIEW: {projection.face}",
        f"NORMAL: {_face_normal_text(projection.face_normal)}",
        f"DATUM: {projection.datum_end}",
        "PLACEMENT: X "
        f"{projection.placement_mm[0]:g} Y {projection.placement_mm[1]:g} "
        f"Z {projection.placement_mm[2]:g} mm"
        + ("" if is_rotated else " (TRANSLATION)"),
    ]
    if is_rotated:
        lines.append(
            f"ROTATION: {_face_rotation_text(projection.placement_rotation_deg)} (RIGID)")
    lines.extend([
        f"ELEVATION: {projection.connection_elevation_visibility}",
        "ELEVATION HOLES: NOT PROJECTED",
        "FACE VIEW: FACE-ON (HOLES PROJECTED)",
        "OCCLUSION: 9 SAMPLES/HOLE, PLACED SOLIDS",
        f"HOLE STATE: {visible_count} VISIBLE, {partial_count} PARTIAL, "
        f"{hidden_count} HIDDEN",
        *[
            f"HOLE {index + 1} ({item.face_x_mm:g}, {item.face_y_mm:g}): "
            f"{item.status} ({item.blocked_samples}/{item.total_samples})"
            for index, item in enumerate(visibility)
        ],
        "PROJECTION: PLACED MEMBER SOLID",
        f"REVIEW PROVENANCE: {projection.provenance}",
        f"ASSEMBLY/DETAIL CONSISTENCY: {projection.consistency_status}",
    ])

    info_x, info_y = MEMBER_FACE_VIEW_INFO_ORIGIN_MM
    if right + 4.0 > info_x:
        raise DrawingValidationError(
            f"the reviewed face {projection.member_mark!r} reaches the summary block at "
            f"X={info_x:g} mm; the sheet is refused rather than overlapping its own "
            "evidence text.")
    widest = max(stringWidth(line, *FONT_INFO_LABEL) * 25.4 / 72 for line in lines)
    info_bottom = info_y - (len(lines) - 1) * _INFO_BLOCK_LINE_HEIGHT_MM
    if info_x + widest > region[2] or info_bottom < region[1]:
        raise DrawingValidationError(
            f"the reviewed face {projection.member_mark!r} summary block "
            f"({widest:.1f} mm wide, bottom {info_bottom:.1f} mm) does not fit the reserved "
            f"area {region!r}; the sheet is refused rather than clipping or overlapping a "
            "view, note or title block.")
    c.setFont(*FONT_INFO_LABEL)
    cursor = info_y
    for line in lines:
        c.drawString(_pt(info_x), _pt(cursor), line)
        cursor -= _INFO_BLOCK_LINE_HEIGHT_MM

    return right - ox, top - oy


def _connection_detail_occupied_rects(assembly) -> tuple[
        tuple[str, tuple[float, float, float, float]], ...]:
    """The connection detail's own plate/dimension/title and summary-block rectangles.

    Measured from the SAME geometry and text the detail view draws, so the face-view
    collision check is a layout guard, never a second geometry source.
    """
    connection = _connection_assembly_as_generated_connection(assembly)
    bounds = connection.geometry_bounds
    ox, oy = CROSS_SECTION_ORIGIN_MM
    scale = CONNECTION_DETAIL_SINGLE_SCALE
    plate_right = ox + bounds.xlen * scale
    plate_top = oy + bounds.ylen * scale
    plate_rect = (
        ox - 14.0, oy - _DIM_LEVEL_DIAMETER_MM,
        plate_right + _CHAIN_RIGHT_GAP_MM,
        plate_top + _TITLE_ABOVE_MM + FONT_VIEW_TITLE[1] * 25.4 / 72,
    )
    info_lines = _connection_info_lines(connection)
    info_x = plate_right + _CHAIN_RIGHT_GAP_MM + _INFO_BLOCK_RIGHT_GAP_MM
    info_width = max(
        (stringWidth(line, *FONT_INFO_LABEL) * 25.4 / 72 for line in info_lines),
        default=0.0,
    )
    info_rect = (
        info_x,
        plate_top - max(len(info_lines) - 1, 0) * _INFO_BLOCK_LINE_HEIGHT_MM - 1.0,
        info_x + info_width,
        plate_top + 1.0,
    )
    return (
        ("the connection detail view", plate_rect),
        ("the connection detail information block", info_rect),
    )


def _require_member_face_view_area(
    occupied: tuple[tuple[str, tuple[float, float, float, float]], ...],
) -> None:
    """Refuse the sheet when the reserved face-view area overlaps another drawn block."""
    region = MEMBER_FACE_VIEW_REGION_MM
    for label, rect in occupied:
        if _rects_overlap(region, rect):
            raise DrawingValidationError(
                "the reviewed member-face projection cannot be placed: its reserved area "
                f"{region!r} overlaps {label} {rect!r}; the sheet is refused rather than "
                "overlapping a view, note or title block.")


def _member_face_projections_for_sheet(
    assembly, *, extra_occluder_solids=(),
) -> tuple[MemberFaceProjection, ...]:
    """The sheet's one reviewed projection, or none; refuses more than one and bad evidence."""
    try:
        projections = assembly_member_hole_projections(
            assembly, extra_occluder_solids=extra_occluder_solids)
    except MemberFaceProjectionError as error:
        raise DrawingValidationError(
            "the reviewed member-face holes cannot be projected onto this sheet: "
            f"{error}") from error
    if len(projections) > MAXIMUM_ASSEMBLY_FACE_PROJECTIONS:
        raise DrawingValidationError(
            f"the sheet reserves ONE assembly member-face view, but the reviewed assembly "
            f"carries {len(projections)} reviewed member-hole groups "
            f"({[p.member_mark for p in projections]}); the sheet is refused rather than "
            "choosing one or overlapping them.")
    return projections


# --------------------------------------------------------------------------------------
# GENERAL NOTES — SOURCE EVIDENCE PRINTED AS WRITTEN, AND NOTHING MORE.
#
# Some requirements on a real sheet live in a general note rather than in a dimension: sheet 008
# of the Selby set carries `ALL WELDS 6 mm FWAR UNO`, which states a weld's type, size and
# treatment but locates nothing. This block prints such a note VERBATIM, with the sheet it came
# from, so a drawing can carry the source's own words without the product modelling the thing
# the note describes. Nothing here is geometry: no weld symbol, no weld solid, no joint, no
# length and no location is drawn or claimed, and a note is only ever printed because a caller
# supplied it AND said where it came from.
# --------------------------------------------------------------------------------------
#: The free right-hand region: right of the connection elevation's own extent, below it, and
#: clear of the title block — with a deliberate margin under the elevation's dimension line.
NOTES_ORIGIN_MM = (256, 232)
#: A WIDE notes band for a full source weld requirement. It sits BELOW the elevation and
#: ABOVE the connection-detail column, leaving the full content width for a line such as the
#: Selby `ALL WELDS 6 mm FWAR UNO` requirement (its validated note is wider than the
#: established top-right slot). The multi-member sheet uses it; the two-member sheet uses it
#: ONLY when a reviewed weld requirement is supplied, so existing two-member notes keep their
#: established position and output.
WIDE_NOTES_ORIGIN_MM = (16.0, 220.0)
MULTI_MEMBER_NOTES_ORIGIN_MM = WIDE_NOTES_ORIGIN_MM
NOTES_HEADING = "GENERAL NOTES"
_NOTES_LINE_HEIGHT_MM = 4.5
_NOTES_SOURCE_PREFIX = "SOURCE: "


def _draw_general_notes(c, notes, source, origin_mm: tuple[float, float] = NOTES_ORIGIN_MM,
                        heading: str = NOTES_HEADING,
                        line_height: float = _NOTES_LINE_HEIGHT_MM) -> None:
    """The caller's notes, verbatim, under a heading with their source.

    Each note is drawn on ONE line and is never reflowed, so its wording reaches the sheet
    exactly as supplied. A note too wide for the block is refused by the caller rather than
    clipped here, so the sheet can never show a note in part. `heading` lets a caller label the
    block for what it is (the connection sheet says NOTES; an incomplete component sheet says so)
    without a second renderer.
    """
    ox, oy = origin_mm
    # The notes block is SOURCE EVIDENCE: it draws TEXT ONLY (no rule, symbol or curve), so
    # the sheet's geometry is provably identical with and without notes.
    c.setFont(*FONT_NOTES_HEADING)
    c.drawString(_pt(ox), _pt(oy), heading)
    y = oy - line_height
    c.setFont(*FONT_INFO_LABEL)
    for note in notes:
        c.drawString(_pt(ox), _pt(y), note)
        y -= line_height
    c.drawString(_pt(ox), _pt(y), f"{_NOTES_SOURCE_PREFIX}{source}")


def _validate_general_notes(general_notes, general_notes_source,
                            origin_mm: tuple[float, float] = NOTES_ORIGIN_MM) -> tuple[str, ...]:
    """The supplied notes as a tuple, or a refusal. Opt-in, and never unattributed.

    A note is SOURCE EVIDENCE, so it is only drawn when a caller supplies it AND names the
    sheet it came from: a note with no source, a source with no note, an empty note and a note
    too wide for the block are each refused rather than drawn, trimmed or wrapped.

    `origin_mm` is the block the width is measured against — the connection sheet's own
    `NOTES_ORIGIN_MM` by default (so its behaviour is unchanged), or a different sheet's own
    notes origin. Nothing else about the rule depends on it.
    """
    if general_notes is None:
        general_notes = ()
    notes = tuple(general_notes)
    if not notes and general_notes_source is None:
        return ()
    if not notes:
        raise DrawingValidationError(
            "A general-notes source was supplied without any notes to attribute; nothing is "
            "drawn for a source with no note."
        )
    if not isinstance(general_notes_source, str) or not general_notes_source.strip():
        raise DrawingValidationError(
            "Every general note must carry the source it came from (a sheet and, where "
            "relevant, a view or notes block); a note with no source is never drawn."
        )
    available_mm = PAGE_WIDTH_MM - CONTENT_MARGIN_MM - origin_mm[0]
    notes = tuple(str(note) for note in notes)
    for note in notes:
        if not note.strip():
            raise DrawingValidationError("A general note must not be empty.")
        if _notes_width_pt(note) > available_mm * 72 / 25.4:
            raise DrawingValidationError(
                f"The general note {note!r} is wider than the notes block ({available_mm:g} mm); "
                "it is refused rather than clipped or reflowed, so the sheet never shows a "
                "source note in part."
            )
    return notes


def _notes_width_pt(text: str) -> float:
    """`text`'s own rendered width in points at the notes font — measured by the same metrics
    the canvas uses, so the refusal above is a measurement rather than an estimate."""
    return stringWidth(text, *FONT_INFO_LABEL)


def build_connection_pdf(
    assembly,
    status: str | None = None,
    *,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    source_material_list=None,
    envelope_label: str | None = None,
    envelope_note: str | None = None,
    general_notes=(),
    general_notes_source: str | None = None,
    notes_origin_mm: tuple[float, float] = NOTES_ORIGIN_MM,
    extra_occluder_solids=(),
) -> bytes:
    """
    Builds the full single-sheet PDF connection drawing (border,
    project-space connection elevation, connection detail view, and a
    two-member title block) for one reviewed two-member connection
    assembly (app.cad_engine.reviewed_connection_assembly.
    ReviewedTwoMemberConnectionAssembly), on an A3 landscape page.

    Every dimension and every drawn shape is read from the assembly's
    own already-generated CAD geometry (member_a.geometry.solid,
    member_b.geometry.solid, connection_geometry.plate,
    connection_geometry.holes) — never rebuilt from plate/hole/member
    input specs (see module docstring's MILESTONE 7T note). The title
    block prints the reviewed CONNECTION LOCATION, each member's reviewed
    ATTACH semantics (MILESTONE 7AW), and — when the assembly carries
    explicit reviewed placements — one ATTACH PLACEMENT row per member
    with its datum, offset, rotation and frame (M63).
    Returns the PDF as bytes — writing it to disk is the caller's job,
    matching build_pdf()'s own convention.

    `status` (MILESTONE 7AW) is now optional and never defaulted: None
    draws no STATUS cell at all — the drawing never implies an approval
    state that was never recorded. A supplied status is printed
    verbatim, exactly as before.

    `notes_origin_mm` is the notes block's own origin. It defaults to the
    established top-right slot, so every existing caller's output is unchanged.
    A reviewed weld requirement's full source line is wider than that slot; its
    caller uses WIDE_NOTES_ORIGIN_MM, the measured free band below the elevation
    and above the connection-detail column.

    `source_material_list` (Milestone 11A) is the draughtsman's own source-stated
    material list. When supplied it is validated and drawn in the standard
    source-list block; the general notes move below the list and the whole layout
    is collision-checked. An UNSTATED source area is printed as NOT STATED —
    never estimated or replaced by a catalogue value. Omitting the list leaves
    every existing two-member sheet byte-identical.
    """
    resolved_date = (date or _datetime.date.today()).strftime("%d/%m/%Y")
    metadata = DrawingMetadata(
        drawing_number=f"FAB-{assembly.connection.connection_id}",
        revision=revision,
        date=resolved_date,
        status=status,
        material=material or "NOT SPECIFIED",
        project_id=project_id,
        source_drawing_id=source_drawing_id,
        # Only an EXPLICIT source-issue hash reaches the title block on this path. A source
        # material list still prints its own SHA-256 inside its block, so a legacy caller
        # that supplies only the list keeps its established title-block layout.
        source_document_sha256=source_document_sha256,
    )

    # A reviewed member-face group (if any) is projected from the PLACED member solid before
    # anything is drawn; bad evidence refuses the whole sheet rather than omitting the view.
    projections = _member_face_projections_for_sheet(
        assembly, extra_occluder_solids=extra_occluder_solids)

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    _draw_border(c)

    elevation_size = _draw_two_member_elevation(
        c, assembly, ELEVATION_ORIGIN_MM,
        envelope_label=envelope_label, envelope_note=envelope_note)

    generated_connection = _connection_assembly_as_generated_connection(assembly)
    _draw_connection_detail(
        c, generated_connection, CROSS_SECTION_ORIGIN_MM, CONNECTION_DETAIL_SINGLE_SCALE,
        title=f"CONNECTION DETAIL — {assembly.connection_geometry.connection_id}",
    )

    occupied_rects: list[tuple[str, tuple[float, float, float, float]]] = [
        *_connection_detail_occupied_rects(assembly),
        ("the connection elevation",
         (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
          ELEVATION_ORIGIN_MM[0] + elevation_size[0],
          ELEVATION_ORIGIN_MM[1] + elevation_size[1] + 26.0)),
        ("the title block",
         (TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
          TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM,
          TITLE_BLOCK_ORIGIN_MM[1] + 200.0)),
    ]

    if source_material_list is not None:
        # MILESTONE 11A — the two-member sheet's source-stated material list. The list lives in
        # the established top-right info area; the general notes move BELOW it so neither block
        # can overlap the other, the elevation or the title block. The block refuses rather
        # than clips or overlaps.
        material_list.validate_source_material_list(source_material_list)
        elevation_rect = (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
                          ELEVATION_ORIGIN_MM[0] + elevation_size[0],
                          ELEVATION_ORIGIN_MM[1] + elevation_size[1] + 26.0)
        has_project_row = (metadata.project_id is not None
                           or metadata.source_drawing_id is not None)
        n_grid_rows = ((6 if has_project_row else 5)
                       + (1 if metadata.source_document_sha256 is not None else 0)
                       + len(getattr(assembly, "attachment_placements", ()) or ()))
        title_block_top = (TITLE_BLOCK_ORIGIN_MM[1] + 9.0 + 6.5
                           + (4.2 + 6.3) * n_grid_rows)
        title_block_rect = (TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
                            TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM, title_block_top)
        list_rect = _source_material_list_rect(
            source_material_list, elevation_rect=elevation_rect,
            title_block_rect=title_block_rect, notes_rect=None)
        _draw_source_material_list(c, source_material_list, list_rect)
        occupied_rects.append(("the source material list", list_rect))

        notes_origin = (SOURCE_MATERIAL_LIST_ORIGIN_MM[0], list_rect[1] - 2.0)
        notes = _validate_general_notes(
            general_notes, general_notes_source, origin_mm=notes_origin)
        if notes:
            notes_line_height = _fitted_notes_line_height(
                notes, notes_origin, title_block_top)
            if notes_line_height is None:
                raise DrawingValidationError(
                    "the general notes would overlap the title block below the source "
                    "material list even at the minimum legible spacing; the sheet is "
                    "refused rather than clipping or overlapping either block.")
            notes_rect = _notes_block_rect(notes, notes_origin, line_height=notes_line_height)
            _draw_general_notes(c, notes, general_notes_source, notes_origin,
                                line_height=notes_line_height)
            occupied_rects.append(("the general notes", notes_rect))
    else:
        # GENERAL NOTES (opt-in): drawn only when a caller supplied source notes AND their
        # source. Nothing is drawn when none is supplied, so every existing caller's sheet is
        # byte-identical. `notes_origin_mm` defaults to the established top-right slot; a
        # reviewed weld requirement's full line uses the documented wide band.
        notes = _validate_general_notes(
            general_notes, general_notes_source, origin_mm=notes_origin_mm)
        if notes:
            _draw_general_notes(c, notes, general_notes_source, notes_origin_mm)
            occupied_rects.append((
                "the general notes",
                _notes_block_rect(notes, notes_origin_mm,
                                  line_height=_NOTES_LINE_HEIGHT_MM),
            ))

    # MILESTONE 35 — the reviewed member-face view, drawn only when the assembly carries a
    # reviewed group. It never changes any other view; the reserved area is collision-checked
    # against every block already placed on the sheet.
    if projections:
        _require_member_face_view_area(tuple(occupied_rects))
        _draw_member_face_view(c, projections[0])

    _draw_two_member_title_block(c, assembly, metadata, TITLE_BLOCK_ORIGIN_MM)

    c.showPage()
    c.save()
    return buffer.getvalue()


# --- Milestone 7AV: multi-member (3+) reviewed connection drawing ---
#
# The two-member drawing above is left COMPLETELY unchanged. The
# multi-member sheet below is the smallest extension that represents
# EVERY member a 3+-member connection names — built with the same
# drawing primitives (_draw_tb_grid_row, _draw_view_title,
# _draw_horizontal_dim, _draw_connection_detail) and the same
# already-validated project-space solids, one grid row and one
# elevation rectangle per member, never a subset and never a
# "main member" selection.


# --- Multi-member elevation: collision-free member labels ---------------------------
# The elevation's member labels used to be drawn at (member centre, member top + 6). For
# members whose extents overlap — the plates at one end of a long carrier — that put several
# labels on top of each other AND inside the carrier's own rectangle. The placement below is
# a small reusable layout component: it treats the member/plate rectangles, the view title,
# the dimension band and every label already placed as occupied, and tries the member's
# natural above position, then its right/left sides, then the band below the elevation. A
# moved label gets a leader line to its own member edge. If no position is free the elevation
# is REFUSED rather than drawn with an overlapping label.
_LABEL_PAD_MM = 1.2
_LABEL_GAP_MM = 1.2
_LABEL_EDGE_MM = 3.0
_LABEL_BELOW_EDGE_MM = 2.5
_LABEL_MAX_ROWS = 4
_LABEL_X_OFFSETS = 3
#: A leader may pass close to another label's box; the label boxes themselves keep the
#: larger `_LABEL_GAP_MM`. This lets a below-carrier label reach its plate without crossing
#: the carrier or a peer label while staying visually separate.
_LEADER_LABEL_GAP_MM = 0.3


@dataclass(frozen=True)
class _ElevationProjection:
    member_boxes: tuple[tuple[str, tuple[float, float, float, float]], ...]
    plate_box: tuple[float, float, float, float]
    to_page_x: Any
    to_page_y: Any
    z_min: float
    z_max: float
    max_depth_page: float
    #: The TRUE HLR projection drawn in this view. Member/plate boxes above are label
    #: layout aids only; they are never drawn as the member outline. Optional so the
    #: existing synthetic label-layout tests can construct the label geometry alone.
    drawing: Any = None


@dataclass(frozen=True)
class _PlacedMemberLabel:
    mark: str
    box: tuple[float, float, float, float]
    leader: tuple[float, float, float, float] | None


def _label_size(mark: str) -> tuple[float, float]:
    width = stringWidth(mark, *FONT_MARK_LABEL) * 25.4 / 72 + 2 * _LABEL_PAD_MM
    height = FONT_MARK_LABEL[1] * 25.4 / 72 + 2 * _LABEL_PAD_MM
    return width, height


def _label_box(cx: float, cy: float, width: float, height: float):
    return (cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2)


def _expanded(box, margin: float):
    return (box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin)


def _segment_hits_box(p1, p2, box, margin: float = 0.0) -> bool:
    """Whether a leader segment touches an (optionally expanded) axis-aligned box."""
    x0, y0, x1, y1 = _expanded(box, margin)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, p1[0] - x0), (dx, x1 - p1[0]),
                 (-dy, p1[1] - y0), (dy, y1 - p1[1])):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _sign_offsets(step: float, count: int) -> list[float]:
    values = [0.0]
    for index in range(count):
        values.append((index + 1) * step)
        values.append(-(index + 1) * step)
    return values


def _elevation_projection(assembly, origin_mm: tuple[float, float]) -> _ElevationProjection:
    """The TRUE projected drawing plus page-space label boxes and mapping functions.

    The member/plate boxes are derived from their placed solids and are used ONLY for
    label collision layout. The drawn outline comes from `drawing` (HLR visible edges).
    """
    ox, oy = origin_mm
    solids, members = _assembly_member_solids(assembly)
    try:
        drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
        verification = verify_projected_drawing(drawing, solids)
    except ProjectionError as error:
        raise DrawingValidationError(
            f"the true connection elevation cannot be projected from the placed solids: "
            f"{error}") from error
    if verification.status != "VERIFIED":
        detail = "; ".join(
            f"{check.code}: {check.detail}" for check in verification.failures)
        raise DrawingValidationError(
            f"the true connection elevation failed its own outline verification: "
            f"{detail}; the sheet is refused rather than drawn from an unverified "
            "projection")

    def to_page_x(x_mm: float) -> float:
        return ox + (x_mm - drawing.x_min) * ELEVATION_SCALE

    def to_page_y(y_mm: float) -> float:
        return oy + (y_mm - drawing.y_min) * ELEVATION_SCALE

    member_boxes = tuple(
        (member.mark, (to_page_x(member.geometry.solid.val().BoundingBox().zmin),
                       to_page_y(member.geometry.solid.val().BoundingBox().ymin),
                       to_page_x(member.geometry.solid.val().BoundingBox().zmax),
                       to_page_y(member.geometry.solid.val().BoundingBox().ymax)))
        for member in members
    )
    bbox_plate = assembly.connection_geometry.plate.val().BoundingBox()
    plate_box = (to_page_x(bbox_plate.zmin), to_page_y(bbox_plate.ymin),
                 to_page_x(bbox_plate.zmax), to_page_y(bbox_plate.ymax))
    return _ElevationProjection(
        member_boxes=member_boxes, plate_box=plate_box,
        to_page_x=to_page_x, to_page_y=to_page_y,
        z_min=drawing.x_min, z_max=drawing.x_max,
        max_depth_page=drawing.y_extent_mm * ELEVATION_SCALE,
        drawing=drawing,
    )


def _label_layout_boxes(projection: _ElevationProjection, origin_mm, x_end_page: float):
    """The three occupied regions a member label must stay clear of, plus its bounds.

    Kept as one helper so the renderer and the layout tests use EXACTLY the same boxes; a
    test that re-derived them could pass while the sheet used a different region.
    """
    ox, oy = origin_mm
    title_y = oy + projection.max_depth_page + 20
    title_width = stringWidth(
        "CONNECTION ELEVATION — TRUE SOLID OUTLINE",
        *FONT_VIEW_TITLE) * 25.4 / 72 + 1.0
    title_height = FONT_VIEW_TITLE[1] * 25.4 / 72 + 1.0
    title_box = (ox, title_y, ox + title_width, title_y + title_height)
    dimension_box = (ox, oy - 12, x_end_page, oy - 10)
    # The three evidence lines sit at title_y-4.5, -8.1 and -11.7; their text rises from
    # those baselines, so a label whose TOP is at or below title_y-12 cannot touch them.
    bounds = (CONTENT_MARGIN_MM, oy - 9,
              PAGE_WIDTH_MM - CONTENT_MARGIN_MM, title_y - 12)
    return title_box, dimension_box, bounds


def _place_member_labels(
    projection: _ElevationProjection, *,
    title_box: tuple[float, float, float, float],
    dimension_box: tuple[float, float, float, float],
    bounds: tuple[float, float, float, float],
) -> tuple[_PlacedMemberLabel, ...]:
    """Place every member label without overlapping geometry, dimensions, the title or a peer.

    Candidate order: above the elevation union (the tallest member's natural position, and
    an option for shorter members with a leader); right of the member; left of the member;
    below the elevation union above the dimension band. A candidate is rejected if its label
    box touches a member/plate rectangle, the title, the dimension band or a placed label,
    or if its leader would cross a placed label, the title or the dimension band. The tallest
    members are placed first so the natural position is not consumed by a short plate.
    """
    if not projection.member_boxes:
        return ()
    union_top = max(box[3] for _mark, box in projection.member_boxes)
    union_bottom = min(box[1] for _mark, box in projection.member_boxes)
    geometry = tuple(box for _mark, box in projection.member_boxes) + (projection.plate_box,)
    placed: list[_PlacedMemberLabel] = []

    # Tallest first; equal-height members keep the ASSEMBLY order, so a stacked group reads
    # in the same order as the title block's MEMBER rows.
    ordered_members = sorted(
        enumerate(projection.member_boxes),
        key=lambda item: (-item[1][1][3], item[0]),
    )
    for _index, (mark, member_box) in ordered_members:
        width, height = _label_size(mark)
        cx = (member_box[0] + member_box[2]) / 2
        cy = (member_box[1] + member_box[3]) / 2
        top_is_union = abs(member_box[3] - union_top) <= 1e-6
        x_offsets = _sign_offsets(width + _LABEL_GAP_MM, _LABEL_X_OFFSETS)
        row_step = height + _LABEL_GAP_MM
        candidates: list = []

        def add_above() -> None:
            for row in range(_LABEL_MAX_ROWS):
                y = union_top + _LABEL_EDGE_MM + height / 2 + row * row_step
                for offset in x_offsets:
                    lx = cx + offset
                    natural = row == 0 and offset == 0 and top_is_union
                    leader = None if natural else (lx, y - height / 2, cx, member_box[3])
                    candidates.append((_label_box(lx, y, width, height), leader))

        def add_side(side: str) -> None:
            for row in range(_LABEL_MAX_ROWS):
                for direction in (1, -1):
                    if row == 0 and direction < 0:
                        continue
                    y = cy + direction * row * row_step
                    if side == "right":
                        lx = member_box[2] + _LABEL_EDGE_MM + width / 2
                    else:
                        lx = member_box[0] - _LABEL_EDGE_MM - width / 2
                    label_box = _label_box(lx, y, width, height)
                    # A "side" label must actually sit beside the elevation band, not far
                    # above or below it: those positions are above/below labels with a long
                    # leader that would cross the carrier. The explicit above/below
                    # candidates handle them with their own, shorter leaders.
                    if label_box[1] >= union_top or label_box[3] <= union_bottom:
                        continue
                    # End at the member's own TOP-EDGE CENTRE. This is distinct when a
                    # member's z extent differs (e.g. PL025); two members with the same
                    # extent still converge, which is an inherent projection limit.
                    leader = (lx - width / 2 if side == "right" else lx + width / 2,
                              y, cx, member_box[3])
                    candidates.append((label_box, leader))

        def add_below() -> None:
            for row in range(_LABEL_MAX_ROWS):
                y = union_bottom - _LABEL_BELOW_EDGE_MM - height / 2 - row * row_step
                for offset in x_offsets:
                    lx = cx + offset
                    candidates.append((_label_box(lx, y, width, height),
                                       (lx, y + height / 2, cx, member_box[1])))

        if top_is_union:
            add_above()
            add_side("right")
            add_side("left")
            add_below()
        else:
            add_side("right")
            add_side("left")
            add_below()
            add_above()

        for label_box, leader in candidates:
            if not (bounds[0] <= label_box[0] and label_box[2] <= bounds[2]
                    and bounds[1] <= label_box[1] and label_box[3] <= bounds[3]):
                continue
            if any(_rects_overlap(_expanded(label_box, _LABEL_GAP_MM), other)
                   for other in geometry):
                continue
            if any(_rects_overlap(_expanded(label_box, _LABEL_GAP_MM), other.box)
                   for other in placed):
                continue
            if any(_rects_overlap(_expanded(label_box, _LABEL_GAP_MM), other)
                   for other in (title_box, dimension_box)):
                continue
            if leader is not None:
                if any(_segment_hits_box(leader[:2], leader[2:], other.box,
                                         _LEADER_LABEL_GAP_MM)
                       for other in placed):
                    continue
                if any(_segment_hits_box(leader[:2], leader[2:], other, _LABEL_GAP_MM)
                       for other in (title_box, dimension_box)):
                    continue
            placed.append(_PlacedMemberLabel(mark, label_box, leader))
            break
        else:
            raise DrawingValidationError(
                f"could not place the label for member {mark!r} without overlapping geometry, "
                f"dimensions, the view title or another label ({len(placed)} label(s) already "
                "placed); the elevation is refused rather than drawn with an overlapping label.")

    return tuple(placed)


def _draw_multi_member_elevation(c, assembly, origin_mm: tuple[float, float]) -> tuple[float, float]:
    """
    TRUE PROJECTED side elevation of the actual reviewed multi-member connection.

    EVERY member's own placed solid (in the connection's own member order) and the
    connection plate's positioned solid participate in ONE hidden-line-removal pass; the
    visible edges are drawn as the true projected outline. No member rectangle is drawn
    and no member is omitted. The view camera, origin and scale are the established
    connection-elevation convention; the plate's bolt-hole positions remain short
    projected ticks. A drawing PROJECTION only — nothing here mutates the CAD geometry.

    Returns (width_page, height_page) actually drawn.
    """
    ox, oy = origin_mm
    projection = _elevation_projection(assembly, origin_mm)
    _draw_projected_edges(c, projection.drawing)
    _draw_elevation_heading(c, projection.drawing, origin_mm)

    plate_x1, _plate_y1, plate_x2, _plate_y2 = projection.plate_box
    plate_mid_x = (plate_x1 + plate_x2) / 2
    # Same projected-mark constant the two-member elevation uses (its
    # name is historical; the semantics — a projected tick, not a real
    # dimension — are identical).
    seen_y_page: set[float] = set()
    for hole in assembly.connection_geometry.holes:
        hy_page = round(projection.to_page_y(hole.center[1]), 3)
        if hy_page in seen_y_page:
            continue
        seen_y_page.add(hy_page)
        c.setLineWidth(LW_OBJECT)
        c.line(_pt(plate_mid_x - _TWO_MEMBER_HOLE_TICK_HALF_MM), _pt(hy_page),
               _pt(plate_mid_x + _TWO_MEMBER_HOLE_TICK_HALF_MM), _pt(hy_page))

    x_end_page = projection.to_page_x(projection.z_max)
    _draw_horizontal_dim(c, ox, x_end_page, oy - 10,
                         f"{projection.z_max - projection.z_min:g}", ext1_y=oy, ext2_y=oy)

    # Labels are placed LAST, over the finished geometry, and are checked against the
    # member/plate rectangles, the view title, the dimension band and each other. A label
    # that cannot be placed refuses the drawing rather than overlapping.
    title_box, dimension_box, bounds = _label_layout_boxes(
        projection, origin_mm, x_end_page)
    for placement in _place_member_labels(
            projection, title_box=title_box, dimension_box=dimension_box, bounds=bounds):
        if placement.leader is not None:
            lx1, ly1, lx2, ly2 = placement.leader
            _draw_leader(c, lx1, ly1, lx2, ly2)
        c.setFont(*FONT_MARK_LABEL)
        label_cx = (placement.box[0] + placement.box[2]) / 2
        baseline = (placement.box[1] + (placement.box[3] - placement.box[1]) / 2
                    - FONT_MARK_LABEL[1] * 25.4 / 72 / 2 + 0.5)
        c.drawCentredString(_pt(label_cx), _pt(baseline), placement.mark)

    return x_end_page - ox, projection.max_depth_page


def _draw_multi_member_title_block(c, assembly, metadata: DrawingMetadata, origin_mm: tuple[float, float]) -> None:
    """
    The Milestone 7AV title block: the same sheet-title/subtitle
    header and admin/status rows _draw_two_member_title_block() draws
    (identical _draw_tb_grid_row() primitive — no new title-block
    rendering logic), with one grid row PER MEMBER instead of two:
    labels "MEMBER A", "MEMBER B", "MEMBER C", ... in the
    connection's own member order (member_label() — the same letter
    vocabulary 7AR/7AS use), each from that member's own
    already-validated GeneratedMemberGeometry. QTY is omitted, for
    the same reason as the two-member block: a multi-member
    connection drawing names specific, individually marked members,
    not a repeated quantity of one identical part. The block's height
    grows with the member count — every member gets its own row, and
    no member is ever dropped to keep the block short.

    MILESTONE 7AW: each member row also carries that member's OWN
    reviewed attachment semantics (ATTACH — the ConnectionAttachment
    whose member_mark is that member's mark, matched explicitly and
    refused when absent, never guessed from member order), and a
    CONNECTION LOCATION row prints the reviewed ConnectionLocation
    (see _connection_location_text()) between the member rows and the
    sheet status row.

    M63: one ATTACH PLACEMENT row per explicit reviewed placement prints
    the surface, plate face, offset, rotation and frame; none adds no row.
    """
    ox, oy_bottom = origin_mm
    width_mm = TITLE_BLOCK_WIDTH_MM

    title_h, subtitle_h = 9.0, 6.5
    grid_row_h = 4.2 + 6.3
    # Admin, one row per member, connection location, status — plus the
    # project row when the caller supplied job identity (Milestone 7AR).
    # Absent identity is never invented: the row is simply not drawn.
    has_project_row = (metadata.project_id is not None
                       or metadata.source_drawing_id is not None
                       or metadata.project_name is not None)
    has_source_provenance = (
        metadata.source_document_sha256 is not None
        or metadata.source_material_list_citation is not None)
    n_grid_rows = (len(assembly.members) + 3 + (1 if has_project_row else 0)
                   + (2 if has_source_provenance else 0)
                   + len(getattr(assembly, "attachment_placements", ()) or ()))
    total_h = title_h + subtitle_h + grid_row_h * n_grid_rows

    top_y = oy_bottom + total_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(ox), _pt(oy_bottom), _pt(width_mm), _pt(total_h), stroke=1, fill=0)

    cursor = top_y
    c.setFont(*FONT_SHEET_TITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - title_h + 2.5), "STEELSPEC")
    cursor -= title_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - subtitle_h + 2), "FABRICATION DRAWING")
    cursor -= subtitle_h
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("DRAWING NO.", metadata.drawing_number),
        ("REV", metadata.revision),
        ("DATE", metadata.date),
    ])
    if has_project_row:
        # Job identity, exactly as the caller supplied it (7AR). When a source-supported
        # DISPLAY name is supplied, it gets its own cell and the internal identifier keeps
        # its own: the two are different facts and must not be conflated.
        if metadata.project_name is not None:
            cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
                ("PROJECT NAME", metadata.project_name),
                ("PROJECT ID", metadata.project_id or "NOT SPECIFIED"),
                ("SOURCE DRAWING", metadata.source_drawing_id or "NOT SPECIFIED"),
            ])
        else:
            cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
                ("PROJECT", metadata.project_id or "NOT SPECIFIED"),
                ("SOURCE DRAWING", metadata.source_drawing_id or "NOT SPECIFIED"),
            ])
    if has_source_provenance:
        # Source identity is printed only when the caller supplied it. Each value gets a
        # FULL-WIDTH row: the 64-character SHA-256 does not fit a half-width title-block cell,
        # and a clipped or overlapping hash is not a provenance record.
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("SOURCE SHA-256", metadata.source_document_sha256 or "NOT RECORDED"),
        ])
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("SOURCE MATERIAL LIST", metadata.source_material_list_citation or "NOT RECORDED"),
        ])
    # The reviewed assembly guarantees exactly one attachment per
    # member mark; the lookup is still explicit per member, and an
    # attachment the assembly does not carry is refused — never
    # guessed from member order (MILESTONE 7AW).
    attachment_by_mark = {a.member_mark: a for a in assembly.attachments}
    for index, member in enumerate(assembly.members):
        geometry = member.geometry
        attachment = attachment_by_mark.get(member.mark)
        if attachment is None:
            raise DrawingValidationError(
                f"Connection '{assembly.connection.connection_id}': the reviewed assembly "
                f"carries no attachment for member '{member.mark}' — refusing to draw an "
                "attachment semantic that was never reviewed."
            )
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            (member_label(index), geometry.mark),
            ("SECTION", geometry.section_name),
            ("LENGTH", f"{geometry.length_mm:g} mm"),
            ("ATTACH", attachment.surface_reference),
        ])
    # M63 — the reviewed per-member placements, verbatim. Their datum and frame are
    # printed with each value; an assembly with no explicit placement adds no row.
    for placement in getattr(assembly, "attachment_placements", ()) or ():
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            (f"ATTACH PLACEMENT — {placement.member_mark}",
             _attachment_placement_text(placement)),
        ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("CONNECTION LOCATION", _connection_location_text(assembly.location)),
    ])
    _draw_sheet_status_row(c, ox, cursor, width_mm, metadata)


def build_multi_member_connection_pdf(
    assembly,
    status: str | None = None,
    *,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    project_name: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    schedule: AssemblySchedule | None = None,
    source_material_list=None,
    relationship_panel=None,
    general_notes=(),
    general_notes_source: str | None = None,
    extra_occluder_solids=(),
) -> bytes:
    """
    Builds the full single-sheet PDF connection drawing (border,
    project-space connection elevation, connection detail view, and a
    per-member title block) for one reviewed multi-member connection
    assembly (app.cad_engine.multi_member_connection.
    ReviewedMultiMemberConnectionAssembly), on an A3 landscape page.

    Every dimension and every drawn shape is read from the assembly's
    own already-generated CAD geometry (each member's own
    geometry.solid, connection_geometry.plate,
    connection_geometry.holes) — never rebuilt from plate/hole/member
    input specs, and never from a subset of the members (see module
    docstring's MILESTONE 7AV note). The connection detail view
    reuses _connection_assembly_as_generated_connection() unchanged:
    a multi-member assembly carries the same
    connection_geometry.connection_id/plate/holes/hardware and
    connection.connection_type/position attributes, and no new
    detail-view representation is needed.

    Refuses (DrawingValidationError) rather than mislabelling when
    the assembly names more members than the single-letter vocabulary
    ("MEMBER A".."MEMBER Z") can label — an explicit boundary, never
    a silent truncation. Returns the PDF as bytes — writing it to
    disk is the caller's job, matching build_pdf()'s own convention.

    `status` (MILESTONE 7AW) is now optional and never defaulted: None
    draws no STATUS cell at all — the drawing never implies an approval
    state that was never recorded. A supplied status is printed
    verbatim, exactly as before.

    `general_notes` / `general_notes_source` are the SAME opt-in source-notes block the
    two-member connection sheet already carries: each note is printed verbatim with the sheet
    it came from, and nothing is inferred from it. On this sheet the block uses its own wider
    band below the elevation (MULTI_MEMBER_NOTES_ORIGIN_MM).

    `source_material_list` is the DRAUGHTSMAN'S own sheet material list
    (`app.drawing_generator.material_list.SourceMaterialList`), printed in its own block with
    the source's line weights, the source's stated totals and a SEPARATE catalogue comparison
    column. It is never substituted for the catalogue-derived schedule and never replaces it;
    supplying both a schedule and a source list is refused (one sheet has one material list).
    Unlike a schedule, the source list MAY be combined with the general notes: the block and
    the notes band are placed with a collision check, so both are readable or the sheet is
    refused. With no source list, the sheet is unchanged.
    """
    notes = _validate_general_notes(
        general_notes, general_notes_source, origin_mm=MULTI_MEMBER_NOTES_ORIGIN_MM)
    if notes and schedule is not None:
        raise DrawingValidationError(
            "the drawing contract does not combine a general-notes block with the shop "
            "material list on this sheet; supply one or the other."
        )
    if source_material_list is not None and schedule is not None:
        raise DrawingValidationError(
            "the drawing contract carries ONE material list per sheet; a catalogue schedule "
            "and a source-stated material list cannot both be printed.")
    if source_material_list is not None:
        material_list.validate_source_material_list(source_material_list)

    if len(assembly.members) > len(MEMBER_LABEL_LETTERS):
        raise DrawingValidationError(
            f"Connection '{assembly.connection.connection_id}': this drawing generator labels "
            f"members 'MEMBER A'..'MEMBER {MEMBER_LABEL_LETTERS[-1]}' only, but the reviewed "
            f"assembly names {len(assembly.members)} members. Refusing rather than truncating or "
            "re-using a label — the member labelling vocabulary itself must be extended first."
        )

    resolved_date = (date or _datetime.date.today()).strftime("%d/%m/%Y")
    metadata = DrawingMetadata(
        drawing_number=f"FAB-{assembly.connection.connection_id}",
        revision=revision,
        date=resolved_date,
        status=status,
        material=material or "NOT SPECIFIED",
        project_id=project_id,
        project_name=project_name,
        source_drawing_id=source_drawing_id,
        source_document_sha256=(
            source_document_sha256
            if source_document_sha256 is not None
            else (source_material_list.source_document_sha256
                  if source_material_list is not None else None)),
        source_material_list_citation=(
            f"{source_material_list.source_drawing_id or 'SOURCE'} "
            f"p{source_material_list.source_page or '?'} material list"
            if source_material_list is not None else None),
    )

    # A reviewed member-face group (if any) is projected from the PLACED member solid before
    # anything is drawn; bad evidence refuses the whole sheet rather than omitting the view.
    projections = _member_face_projections_for_sheet(
        assembly, extra_occluder_solids=extra_occluder_solids)

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    _draw_border(c)

    elevation_size = _draw_multi_member_elevation(c, assembly, ELEVATION_ORIGIN_MM)

    generated_connection = _connection_assembly_as_generated_connection(assembly)
    detail_width, detail_height = _draw_connection_detail(
        c, generated_connection, CROSS_SECTION_ORIGIN_MM, CONNECTION_DETAIL_SINGLE_SCALE,
        title=f"CONNECTION DETAIL — {assembly.connection_geometry.connection_id}",
    )

    occupied_rects: list[tuple[str, tuple[float, float, float, float]]] = [
        *_connection_detail_occupied_rects(assembly),
        ("the connection elevation",
         (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
          ELEVATION_ORIGIN_MM[0] + elevation_size[0],
          ELEVATION_ORIGIN_MM[1] + elevation_size[1] + 26.0)),
        ("the title block",
         (TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
          TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM,
          TITLE_BLOCK_ORIGIN_MM[1] + 200.0)),
    ]

    _draw_multi_member_title_block(c, assembly, metadata, TITLE_BLOCK_ORIGIN_MM)

    # MILESTONE 7L-O — the assembly's OWN schedule, when the caller supplies one. The sheet
    # prints it only for an assembly whose schedule lists exactly the members this sheet draws,
    # collides with nothing, and is settled; anything else is refused (see
    # `_schedule_material_rows`) rather than printed beside a drawing as though it were resolved.
    if schedule is not None:
        rows = _schedule_material_rows(assembly, schedule)
        elevation_rect = (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
                          ELEVATION_ORIGIN_MM[0] + elevation_size[0],
                          ELEVATION_ORIGIN_MM[1] + elevation_size[1] + 26.0)
        title_block_rect = (TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
                            TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM,
                            TITLE_BLOCK_ORIGIN_MM[1] + 52.0)
        list_rect = _material_list_rect(rows, elevation_rect=elevation_rect,
                                        title_block_rect=title_block_rect)
        _draw_material_list(c, rows, list_rect)
        occupied_rects.append(("the shop material list", list_rect))

    notes_origin = MULTI_MEMBER_NOTES_ORIGIN_MM
    # The source-stated list's block is taller than the catalogue list; its notes block uses
    # a slightly tighter line height so the source plate-label note still clears the title
    # block. The text size itself is unchanged.
    notes_line_height = (3.6 if source_material_list is not None
                         else _NOTES_LINE_HEIGHT_MM)
    if source_material_list is not None:
        elevation_rect = (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
                          ELEVATION_ORIGIN_MM[0] + elevation_size[0],
                          ELEVATION_ORIGIN_MM[1] + elevation_size[1] + 26.0)
        # Conservative title-block extent: every member row plus the fixed rows (and the
        # source row when present). Over-estimating can only refuse a list that might not
        # fit, never admit one that overlaps.
        title_block_top = (
            TITLE_BLOCK_ORIGIN_MM[1] + 9.0 + 6.5
            + (4.2 + 6.3) * (
                len(assembly.members) + 6
                + len(getattr(assembly, "attachment_placements", ()) or ())))
        title_block_rect = (
            TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
            TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM, title_block_top,
        )
        list_rect = _source_material_list_rect(
            source_material_list, elevation_rect=elevation_rect,
            title_block_rect=title_block_rect, notes_rect=None)
        _draw_source_material_list(c, source_material_list, list_rect)
        occupied_rects.append(("the source material list", list_rect))
        if notes:
            # The general notes move BELOW the source list, in the material-list column.
            # That column is clear of the connection detail; the default wide notes band
            # (MULTI_MEMBER_NOTES_ORIGIN_MM) would overlap the detail title.
            notes_origin = (SOURCE_MATERIAL_LIST_ORIGIN_MM[0], list_rect[1] - 2.0)
            notes = _validate_general_notes(
                notes, general_notes_source, origin_mm=notes_origin)
            notes_line_height = _fitted_notes_line_height(
                notes, notes_origin, title_block_top,
                preferred=notes_line_height)
            if notes_line_height is None:
                raise DrawingValidationError(
                    "the general notes would overlap the title block below the source "
                    "material list even at the minimum legible spacing; the sheet is "
                    "refused rather than clipping or overlapping either block.")
            notes_rect = _notes_block_rect(notes, notes_origin,
                                           line_height=notes_line_height)
            occupied_rects.append(("the general notes", notes_rect))

    if notes:
        _draw_general_notes(c, notes, general_notes_source, notes_origin,
                            line_height=notes_line_height)
        if not any(label == "the general notes" for label, _rect in occupied_rects):
            occupied_rects.append((
                "the general notes",
                _notes_block_rect(notes, notes_origin, line_height=notes_line_height),
            ))

    # MILESTONE 12 — an OPTIONAL source-reference relationship panel (plate stack / cleat
    # relationship), supplied by the caller that holds the source evidence. It is not model
    # geometry and no relationship is inferred here: the panel draws only what its own source
    # reference states and must report a size that fits the measured free strip. Anything else
    # is refused rather than drawn over a view, note or title block.
    if relationship_panel is not None:
        detail_right = CROSS_SECTION_ORIGIN_MM[0] + detail_width
        right_limit = min(SOURCE_MATERIAL_LIST_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[0])
        if notes:
            right_limit = min(right_limit, notes_origin[0])
        # Clear the detail's own right-hand dimension text, and start below its
        # plate-information text (the detail draws that text above this strip).
        panel_x = detail_right + 14.0
        panel_width = right_limit - panel_x - 6.0
        panel_y = CONTENT_MARGIN_MM + 4.0
        panel_top = min(ELEVATION_ORIGIN_MM[1] - 14.0, 180.0)
        panel_height = panel_top - panel_y - 6.0
        if panel_width < 20.0 or panel_height < 40.0:
            raise DrawingValidationError(
                "no safe free area for the relationship panel between the connection "
                f"detail and the material/title column ({panel_width:.1f} x "
                f"{panel_height:.1f} mm); the sheet is refused rather than overlapping a "
                "view, note or title block.")
        occupied_rects.append((
            "the source-reference relationship panel",
            (panel_x, panel_y, panel_x + panel_width, panel_top),
        ))
        used_width, used_height = relationship_panel(
            c, (panel_x, panel_y), panel_width, panel_height)
        if not (0 < used_width <= panel_width + 1e-6
                and 0 < used_height <= panel_height + 1e-6):
            raise DrawingValidationError(
                "the relationship panel exceeded its allocated free area "
                f"({used_width:.1f} x {used_height:.1f} mm used, "
                f"{panel_width:.1f} x {panel_height:.1f} mm available); it is refused "
                "rather than drawn over another view.")

    # MILESTONE 35 — the reviewed member-face view, drawn only when the assembly carries a
    # reviewed group. It never changes any other view; the reserved area is collision-checked
    # against every block already placed on the sheet.
    if projections:
        _require_member_face_view_area(tuple(occupied_rects))
        _draw_member_face_view(c, projections[0])

    c.showPage()
    c.save()
    return buffer.getvalue()


# --- Shop material list (a readable summary of the members a sheet draws) ---

def _rects_overlap(a, b) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1


def _material_list_rect(rows, *, elevation_rect, title_block_rect) -> tuple[float, float, float, float]:
    """The block's page rectangle, or a refusal when it cannot be placed safely.

    The block is anchored at MATERIAL_LIST_ORIGIN_MM in the sheet's top-right info area and grows
    DOWNWARD. It is refused — never clipped, never drawn over a view — when it would fall into the
    connection-detail column or overlap the elevation or the title block.
    """
    height = MATERIAL_LIST_TITLE_H_MM + MATERIAL_LIST_HEADER_H_MM + MATERIAL_LIST_ROW_H_MM * len(rows)
    x, y_top = MATERIAL_LIST_ORIGIN_MM
    rect = (x, y_top - height, x + MATERIAL_LIST_WIDTH_MM, y_top)
    if rect[1] < MATERIAL_LIST_BOTTOM_LIMIT_MM:
        raise DrawingValidationError(
            f"the shop material list ({len(rows)} row(s), {height:g} mm tall) does not fit above "
            "the connection-detail region on this sheet; it is refused rather than clipped.")
    if _rects_overlap(rect, title_block_rect):
        raise DrawingValidationError(
            "the shop material list would overlap the title block; it is refused rather than "
            "drawn over it.")
    if _rects_overlap(rect, elevation_rect):
        raise DrawingValidationError(
            "the shop material list would overlap the elevation view; it is refused rather than "
            "drawn over it.")
    return rect


def _material_list_row_from_schedule(row) -> material_list.MaterialListRow:
    """One assembly-schedule row as this sheet's own material-list row.

    Every value is COPIED from the schedule's row, including a weight the schedule could not
    authorise — that stays None, so the sheet prints NOT STATED rather than a number nobody
    sourced. Nothing is recomputed here: the schedule already did the weight arithmetic once,
    against the catalogue row its caller supplied.
    """
    return material_list.MaterialListRow(
        mark=row.mark, section=row.section, grade=row.grade, length_mm=float(row.length_mm),
        quantity=row.quantity, unit_weight_kg_per_m=row.unit_weight_kg_per_m,
        total_weight_kg=row.total_weight_kg)


def _schedule_material_rows(
    assembly, schedule: AssemblySchedule,
) -> tuple[material_list.MaterialListRow, ...]:
    """The assembly schedule's rows as material-list rows, or a refusal.

    An assembly schedule reaches a sheet ONLY when it describes THIS assembly unambiguously, and
    each refusal below is a different way of not doing that:

      * it must list exactly the members this sheet draws — a sheet must not print a member it
        does not draw, nor omit one it does;
      * no two of its rows may be one mark spelled differently, because a collision would print
        one member twice and whether they are one member or two is not this generator's to say;
      * no row may be untrustworthy — a member no source placed in the assembly, or statements
        that disagree with each other (7L-N reports both, and neither is settled here).

    A refusal raises before anything is drawn. A sheet that misstates an assembly is worse than
    no sheet.
    """
    if not isinstance(schedule, AssemblySchedule):
        raise DrawingValidationError(
            f"schedule must be an AssemblySchedule (got {type(schedule).__name__}).")

    drawn = {member.mark for member in assembly.members}
    scheduled = set(schedule.marks)
    if scheduled != drawn:
        missing = sorted(drawn - scheduled)
        extra = sorted(scheduled - drawn)
        raise DrawingValidationError(
            "the assembly schedule does not describe this sheet's members: "
            f"unscheduled {missing or 'none'}, not drawn here {extra or 'none'}. A schedule that "
            "is not this assembly's is refused rather than printed beside it.")

    if schedule.spelling_variants:
        collisions = ", ".join("/".join(group) for group in schedule.spelling_variants)
        raise DrawingValidationError(
            f"the assembly schedule contains marks that differ only by letter case ({collisions});"
            " whether they are one member or two is not this generator's to decide, so the sheet "
            "is refused rather than printing the same member twice.")

    if schedule.untrustworthy:
        detail = "; ".join(
            f"{row.mark} ({row.membership_reason}"
            + (f": {row.conflicts[0]}" if row.conflicts else "") + ")"
            for row in schedule.untrustworthy)
        raise DrawingValidationError(
            f"the assembly schedule is {schedule.state} and cannot be printed as settled — "
            f"{detail}. Settle the schedule before drawing it.")

    return tuple(_material_list_row_from_schedule(row) for row in schedule.rows)


def _draw_material_list(c, rows, rect) -> None:
    """The SHOP MATERIAL LIST block: a title line, a header row and one row per member, in a table.

    It states what the sheet already draws — mark, section, grade, length, quantity, the catalogue
    unit weight and the total those imply — and NOTHING about approval, issue status or design
    correctness.
    """
    x0, y0, x1, y1 = rect
    width = x1 - x0
    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(x0 + 1.5), _pt(y1 - MATERIAL_LIST_TITLE_H_MM + 2.0), "SHOP MATERIAL LIST")

    header_bottom = y1 - MATERIAL_LIST_TITLE_H_MM - MATERIAL_LIST_HEADER_H_MM
    edges = [x0]
    for fraction in _MATERIAL_LIST_COLUMNS:
        edges.append(edges[-1] + width * fraction)

    headers = ("MARK", "SECTION", "GRADE", "LENGTH mm", "QTY", "kg/m", "TOTAL kg")
    c.setFont(*FONT_TB_LABEL)
    for index, label in enumerate(headers):
        if index >= 3:
            c.drawRightString(_pt(edges[index + 1] - 1.0), _pt(header_bottom + 1.8), label)
        else:
            c.drawString(_pt(edges[index] + 1.0), _pt(header_bottom + 1.8), label)

    c.setLineWidth(LW_HEAVY_RULE)
    c.line(_pt(x0), _pt(header_bottom), _pt(x1), _pt(header_bottom))
    y = header_bottom
    for row in rows:
        row_bottom = y - MATERIAL_LIST_ROW_H_MM
        values = (row.mark, row.section, row.grade, f"{row.length_mm:g}", str(row.quantity),
                  material_list.format_unit_weight(row.unit_weight_kg_per_m),
                  material_list.format_total_weight(row.total_weight_kg))
        c.setFont(*FONT_INFO_LABEL)
        for index, value in enumerate(values):
            if index >= 3:
                c.drawRightString(_pt(edges[index + 1] - 1.0), _pt(row_bottom + 1.8), value)
            else:
                c.drawString(_pt(edges[index] + 1.0), _pt(row_bottom + 1.8), value)
        c.setLineWidth(LW_TABLE_RULE)
        c.line(_pt(x0), _pt(row_bottom), _pt(x1), _pt(row_bottom))
        y = row_bottom

    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(x0), _pt(y0), _pt(width), _pt(y1 - y0), stroke=1, fill=0)


def _source_material_list_height(rows: int) -> float:
    """The block's full height: title, header, data rows, totals, four note lines, padding."""
    return (SOURCE_MATERIAL_LIST_TITLE_H_MM + SOURCE_MATERIAL_LIST_HEADER_H_MM
            + SOURCE_MATERIAL_LIST_ROW_H_MM * rows
            + SOURCE_MATERIAL_LIST_ROW_H_MM * 2
            + SOURCE_MATERIAL_LIST_NOTE_H_MM * SOURCE_MATERIAL_LIST_NOTE_LINES
            + SOURCE_MATERIAL_LIST_BOTTOM_PAD_MM)


def _source_material_list_rect(
    source_list, *, elevation_rect, title_block_rect, notes_rect=None,
) -> tuple[float, float, float, float]:
    """The source list's page rectangle, or a refusal when it cannot be placed safely.

    The block is anchored at SOURCE_MATERIAL_LIST_ORIGIN_MM in the sheet's top-right info area
    and grows DOWNWARD. It is refused — never clipped, never drawn over a view, the title block,
    or the general-notes block — when it would not fit.
    """
    height = _source_material_list_height(len(source_list.rows))
    x, y_top = SOURCE_MATERIAL_LIST_ORIGIN_MM
    rect = (x, y_top - height, x + SOURCE_MATERIAL_LIST_WIDTH_MM, y_top)
    if rect[1] < SOURCE_MATERIAL_LIST_BOTTOM_LIMIT_MM:
        raise DrawingValidationError(
            f"the source material list ({len(source_list.rows)} row(s), {height:g} mm tall) "
            "does not fit above the title block on this sheet; it is refused rather than "
            "clipped.")
    for name, other in (("elevation view", elevation_rect),
                        ("title block", title_block_rect),
                        ("general notes", notes_rect)):
        if other is not None and _rects_overlap(rect, other):
            raise DrawingValidationError(
                f"the source material list would overlap the {name}; it is refused rather than "
                "drawn over it.")
    return rect


def _draw_source_material_list(c, source_list, rect) -> None:
    """The SOURCE-STATED SHOP MATERIAL LIST block.

    Every row prints the source's own mark, section, grade, length, quantity, area and line
    weight. The catalogue comparison (kg/m × length × quantity) is printed in its OWN column,
    labelled as the catalogue's, and is NEVER substituted for the source weight. The source's
    stated totals are printed verbatim; the rounded row sums and any rounding difference are
    printed beside them, so the reader sees both numbers rather than a smoothed one.
    """
    x0, y0, x1, y1 = rect
    width = x1 - x0
    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(x0 + 1.5), _pt(y1 - SOURCE_MATERIAL_LIST_TITLE_H_MM + 2.0),
                 "SHOP MATERIAL LIST — SOURCE STATED")

    header_bottom = y1 - SOURCE_MATERIAL_LIST_TITLE_H_MM - SOURCE_MATERIAL_LIST_HEADER_H_MM
    edges = [x0]
    for fraction in _SOURCE_MATERIAL_LIST_COLUMNS:
        edges.append(edges[-1] + width * fraction)
    headers = ("MARK", "SECTION", "GRADE", "LENGTH mm", "QTY", "AREA m²",
               "SOURCE kg", "CATALOGUE kg")
    c.setFont(*FONT_TB_LABEL)
    for index, label in enumerate(headers):
        if index >= 3:
            c.drawRightString(_pt(edges[index + 1] - 1.0), _pt(header_bottom + 1.8), label)
        else:
            c.drawString(_pt(edges[index] + 1.0), _pt(header_bottom + 1.8), label)
    c.setLineWidth(LW_HEAVY_RULE)
    c.line(_pt(x0), _pt(header_bottom), _pt(x1), _pt(header_bottom))

    y = header_bottom
    for row in source_list.rows:
        row_bottom = y - SOURCE_MATERIAL_LIST_ROW_H_MM
        catalogue_kg = row.catalogue.total_weight_kg if row.catalogue is not None else None
        values = (row.mark, row.section, row.grade, f"{row.length_mm:g}", str(row.quantity),
                  material_list.format_area_m2(row.area_m2),
                  material_list.format_source_weight(row.source_weight_kg),
                  material_list.format_catalogue_weight(catalogue_kg))
        c.setFont(*FONT_INFO_LABEL)
        for index, value in enumerate(values):
            if index >= 3:
                c.drawRightString(_pt(edges[index + 1] - 1.0), _pt(row_bottom + 1.8), value)
            else:
                c.drawString(_pt(edges[index] + 1.0), _pt(row_bottom + 1.8), value)
        c.setLineWidth(LW_TABLE_RULE)
        c.line(_pt(x0), _pt(row_bottom), _pt(x1), _pt(row_bottom))
        y = row_bottom

    # Source totals, then the rounded row sums, then the documented difference.
    total_rows = (
        ("SOURCE TOTAL", material_list.format_area_m2(source_list.stated_total_area_m2),
         material_list.format_source_weight(source_list.stated_total_weight_kg)),
        ("ROUNDED ROW SUM", material_list.format_area_m2(source_list.total_area_m2),
         material_list.format_source_weight(source_list.total_weight_kg)),
    )
    c.setFont(*FONT_TB_VALUE)
    for label, area_value, weight_value in total_rows:
        row_bottom = y - SOURCE_MATERIAL_LIST_ROW_H_MM
        c.drawString(_pt(edges[0] + 1.0), _pt(row_bottom + 1.8), label)
        c.drawRightString(_pt(edges[6] - 1.0), _pt(row_bottom + 1.8), area_value)
        c.drawRightString(_pt(edges[7] - 1.0), _pt(row_bottom + 1.8), weight_value)
        c.setLineWidth(LW_TABLE_RULE)
        c.line(_pt(x0), _pt(row_bottom), _pt(x1), _pt(row_bottom))
        y = row_bottom

    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(x0), _pt(y0), _pt(width), _pt(y1 - y0), stroke=1, fill=0)

    # Four note lines INSIDE the block: provenance, catalogue meaning, rounding difference
    # (when present) and the source SHA-256. The SHA line has its own line and clearance, so
    # the block's bottom border never crosses it.
    note_y = y - SOURCE_MATERIAL_LIST_NOTE_H_MM
    c.setFont(*FONT_INFO_LABEL)
    c.drawString(_pt(x0 + 1.5), _pt(note_y), f"SOURCE: {source_list.source_citation}")
    note_y -= SOURCE_MATERIAL_LIST_NOTE_H_MM
    c.drawString(_pt(x0 + 1.5), _pt(note_y),
                 "CATALOGUE = section catalogue kg/m × length × qty; comparison only, never a "
                 "substitute for the source weight.")
    rounding_note = source_list.rounding_note
    if rounding_note:
        note_y -= SOURCE_MATERIAL_LIST_NOTE_H_MM
        c.drawString(_pt(x0 + 1.5), _pt(note_y), rounding_note)
    note_y -= SOURCE_MATERIAL_LIST_NOTE_H_MM
    c.drawString(_pt(x0 + 1.5), _pt(note_y),
                 f"SHA-256 {source_list.source_document_sha256}")


def _fitted_notes_line_height(
    notes, origin_mm: tuple[float, float], title_block_top: float,
    *, preferred: float = 3.6, minimum: float = 2.8,
) -> float | None:
    """The largest line height at which the notes block clears the title block below it.

    Used only where the notes share a column with the source material list. The preferred
    spacing preserves every sheet that already fits; when one more source line would
    otherwise force a refusal, the leading is reduced (never the font, and never the text)
    down to the minimum legible spacing. None means even the minimum does not fit, and the
    caller refuses rather than clipping or overlapping.
    """
    line_height = preferred
    while line_height >= minimum - 1e-9:
        rect = _notes_block_rect(notes, origin_mm, line_height=line_height)
        if rect[1] >= title_block_top + 2.0:
            return round(line_height, 2)
        line_height = round(line_height - 0.2, 1)
    return None


def _notes_block_rect(notes, origin_mm: tuple[float, float],
                      line_height: float = _NOTES_LINE_HEIGHT_MM
                      ) -> tuple[float, float, float, float]:
    """The general-notes block's approximate page rectangle, for collision checks only.

    The notes renderer draws each note on one line under a heading and a source line; this
    rectangle covers the heading, every note and the source line, using the widest measured
    line. It is a layout guard, never a claim about the drawing.
    """
    ox, oy = origin_mm
    lines = [NOTES_HEADING, *notes, f"{_NOTES_SOURCE_PREFIX}"]
    widest = max(_notes_width_pt(line) for line in lines) * 25.4 / 72
    # Heading on the origin line, then each note and the source line one line-height apart.
    height = line_height * len(lines)
    return (ox, oy - height, ox + widest, oy)


def _draw_pilot_marking(c, marking: str) -> None:
    """A prominent review banner at the top of a member sheet.

    It is deliberately a separate band from the title block: a reviewer or
    fabricator who opens one member PDF on its own still sees that the sheet is
    a pilot review artifact, not a construction issue.
    """
    c.saveState()
    x0 = CONTENT_MARGIN_MM
    x1 = PAGE_WIDTH_MM - CONTENT_MARGIN_MM
    y0 = PAGE_HEIGHT_MM - 22.0
    height = 8.0
    c.setFillColorRGB(1.0, 0.93, 0.93)
    c.setStrokeColorRGB(0.72, 0.04, 0.04)
    c.setLineWidth(0.8)
    c.rect(_pt(x0), _pt(y0), _pt(x1 - x0), _pt(height), stroke=1, fill=1)
    c.setFillColorRGB(0.62, 0.02, 0.02)
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(_pt((x0 + x1) / 2), _pt(y0 + 2.6), marking)
    c.restoreState()


def build_pdf(
    geometry,
    quantity: int,
    status: str | None = None,
    *,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    section_properties: Any = None,
    source_references: tuple[str, ...] | None = None,
    source_document_sha256: str | None = None,
    pilot_marking: str | None = None,
) -> bytes:
    """
    Builds the full single-sheet PDF fabrication drawing (border,
    elevation, cross section, one connection detail view per resolved
    connection when present, and a structured title block) for one
    member, on an A3 landscape page.
    Returns the PDF as bytes — writing it to disk (or anywhere else)
    is the caller's job, matching how app/report/pdf_generator.py
    already returns bytes rather than writing files itself.

    `pilot_marking` is OPTIONAL presentation text (e.g. a review-package
    warning). When supplied it is drawn as a prominent banner at the top of
    the sheet, so the warning survives when the PDF is viewed or distributed
    individually. It is not an approval status and changes no engineering data.
    """
    resolved_date = (date or _datetime.date.today()).strftime("%d/%m/%Y")
    metadata = DrawingMetadata(
        drawing_number=f"FAB-{geometry.mark}",
        revision=revision,
        date=resolved_date,
        status=status,
        material=material or "NOT SPECIFIED",
        source_references=source_references,
        # STAGE 51K5 — the source document's recorded content hash, printed in the same
        # title-block row the connection/component sheets already use. None draws no row;
        # nothing is inferred.
        source_document_sha256=source_document_sha256,
    )

    if pilot_marking is not None:
        if not isinstance(pilot_marking, str) or not pilot_marking.strip():
            raise DrawingValidationError(
                f"pilot_marking must be a non-empty string or None (got {pilot_marking!r}).")

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    _draw_border(c)
    if pilot_marking is not None:
        _draw_pilot_marking(c, pilot_marking)

    outer_points, _inner_wires_points = _extract_end_face_topology(geometry.solid)
    depth_mm = max(y for _x, y in outer_points) - min(y for _x, y in outer_points)

    length_page = _draw_elevation(c, geometry, ELEVATION_ORIGIN_MM, depth_mm)

    cs_width_mm, _cs_depth_mm = _draw_cross_section(c, geometry, CROSS_SECTION_ORIGIN_MM)

    # Connection detail views (Milestone 6E) — driven entirely by
    # GeneratedMemberGeometry.connections (GeneratedConnection objects),
    # never by connection_count/connection_types alone and never by
    # rediscovering plate/hole geometry from `geometry.solid`. Ordered by
    # each connection's own `.position` (_CONNECTION_POSITION_ORDER), not
    # by list order, so callers may supply connections in any order.
    connections = list(getattr(geometry, "connections", None) or [])
    if connections:
        detail_x = CROSS_SECTION_ORIGIN_MM[0] + cs_width_mm * CROSS_SECTION_SCALE + VIEW_GAP_MM
        ordered = sorted(connections, key=lambda conn: _CONNECTION_POSITION_ORDER.get(conn.position, 99))
        if len(ordered) == 1:
            _draw_connection_detail(
                c, ordered[0], (detail_x, CROSS_SECTION_ORIGIN_MM[1]), CONNECTION_DETAIL_SINGLE_SCALE
            )
        else:
            slot_ys = (CONNECTION_DETAIL_SLOT_TOP_Y_MM, CONNECTION_DETAIL_SLOT_BOTTOM_Y_MM)
            for connection, slot_y in zip(ordered, slot_ys):
                _draw_connection_detail(c, connection, (detail_x, slot_y), CONNECTION_DETAIL_STACKED_SCALE)

    _draw_title_block(c, geometry, quantity, metadata, TITLE_BLOCK_ORIGIN_MM)

    # Shop material list — ONLY when the caller supplies the member's matched catalogue row, so
    # the weight comes from the section catalogue and from nowhere else. Its placement is checked
    # first; a list that cannot fit safely is refused rather than clipped.
    if section_properties is not None:
        row = material_list.material_list_row(
            mark=geometry.mark, section=geometry.section_name, grade=metadata.material,
            length_mm=geometry.length_mm, quantity=quantity, section_properties=section_properties)
        elevation_rect = (ELEVATION_ORIGIN_MM[0], ELEVATION_ORIGIN_MM[1] - 14.0,
                          ELEVATION_ORIGIN_MM[0] + length_page,
                          ELEVATION_ORIGIN_MM[1] + depth_mm * ELEVATION_SCALE + 26.0)
        title_block_rect = (TITLE_BLOCK_ORIGIN_MM[0], TITLE_BLOCK_ORIGIN_MM[1],
                            TITLE_BLOCK_ORIGIN_MM[0] + TITLE_BLOCK_WIDTH_MM,
                            TITLE_BLOCK_ORIGIN_MM[1] + 52.0)
        rect = _material_list_rect((row,), elevation_rect=elevation_rect,
                                   title_block_rect=title_block_rect)
        _draw_material_list(c, (row,), rect)

    c.showPage()
    c.save()
    return buffer.getvalue()


# ======================================================================================
# M8B — the reviewed-placement assembly sheet.
# ======================================================================================
def _placement_projection(assembly: ReviewedPlacementAssembly,
                          origin_mm: tuple[float, float]) -> _ElevationProjection:
    """TRUE HLR projection of every placed component, with label boxes per occurrence."""
    ox, oy = origin_mm
    solids = assembly.solids
    if not solids:
        raise DrawingValidationError(
            "the reviewed placement assembly carries no placed component solid; an empty "
            "assembly is never drawn.")
    try:
        drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
        verification = verify_projected_drawing(drawing, solids)
    except ProjectionError as error:
        raise DrawingValidationError(
            f"the assembly elevation cannot be projected from the placed solids: "
            f"{error}") from error
    if verification.status != "VERIFIED":
        detail = "; ".join(
            f"{check.code}: {check.detail}" for check in verification.failures)
        raise DrawingValidationError(
            f"the assembly elevation failed its own outline verification: {detail}; the "
            "sheet is refused rather than drawn from an unverified projection")

    def to_page_x(x_mm: float) -> float:
        return ox + (x_mm - drawing.x_min) * ELEVATION_SCALE

    def to_page_y(y_mm: float) -> float:
        return oy + (y_mm - drawing.y_min) * ELEVATION_SCALE

    boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    for component in assembly.components:
        bbox = component.solid.BoundingBox()
        boxes.append((placement_display_label(component), (
            to_page_x(bbox.zmin), to_page_y(bbox.ymin),
            to_page_x(bbox.zmax), to_page_y(bbox.ymax))))
    # The label layout helper treats `plate_box` as one more occupied region. Every
    # component already appears in `member_boxes`; reusing the first box keeps the helper's
    # contract without inventing a region the assembly does not contain.
    return _ElevationProjection(
        member_boxes=tuple(boxes), plate_box=boxes[0][1],
        to_page_x=to_page_x, to_page_y=to_page_y,
        z_min=drawing.x_min, z_max=drawing.x_max,
        max_depth_page=drawing.y_extent_mm * ELEVATION_SCALE,
        drawing=drawing,
    )


def _draw_placement_elevation(c, assembly: ReviewedPlacementAssembly,
                              origin_mm: tuple[float, float]) -> tuple[float, float]:
    """Draw the true projected outline and occurrence-qualified component labels."""
    ox, oy = origin_mm
    projection = _placement_projection(assembly, origin_mm)
    _draw_projected_edges(c, projection.drawing)

    title_y = oy + projection.max_depth_page + 20
    _draw_view_title(c, ox, title_y, "ASSEMBLY ELEVATION — TRUE SOLID OUTLINE")
    c.setFont(*FONT_INFO_LABEL)
    cursor = title_y - 4.5
    for line in projected_drawing_evidence(projection.drawing):
        c.drawString(_pt(ox), _pt(cursor), line)
        cursor -= 3.6

    x_end_page = projection.to_page_x(projection.z_max)
    _draw_horizontal_dim(c, ox, x_end_page, oy - 10,
                         f"{projection.z_max - projection.z_min:g}", ext1_y=oy, ext2_y=oy)
    title_box, dimension_box, bounds = _label_layout_boxes(
        projection, origin_mm, x_end_page)
    for placement in _place_member_labels(
            projection, title_box=title_box, dimension_box=dimension_box, bounds=bounds):
        if placement.leader is not None:
            lx1, ly1, lx2, ly2 = placement.leader
            _draw_leader(c, lx1, ly1, lx2, ly2)
        c.setFont(*FONT_MARK_LABEL)
        label_cx = (placement.box[0] + placement.box[2]) / 2
        baseline = (placement.box[1] + (placement.box[3] - placement.box[1]) / 2
                    - FONT_MARK_LABEL[1] * 25.4 / 72 / 2 + 0.5)
        c.drawCentredString(_pt(label_cx), _pt(baseline), placement.mark)
    return x_end_page - ox, projection.max_depth_page


def _draw_placement_title_block(c, assembly: ReviewedPlacementAssembly,
                                metadata: DrawingMetadata,
                                origin_mm: tuple[float, float]) -> None:
    """One row group PER OCCURRENCE; values are the reviewed record, never re-derived."""
    ox, oy_bottom = origin_mm
    width_mm = TITLE_BLOCK_WIDTH_MM
    rows = placement_sheet_rows(assembly)

    title_h, subtitle_h = 9.0, 6.5
    grid_row_h = 4.2 + 6.3
    # admin + (project when supplied) + per-placement groups + two statements + status.
    group_rows = 5
    n_grid_rows = (3 + (1 if metadata.project_id else 0)
                   + 3 + group_rows * len(rows) + 2 + 1)
    total_h = title_h + subtitle_h + grid_row_h * n_grid_rows

    top_y = oy_bottom + total_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.rect(_pt(ox), _pt(oy_bottom), _pt(width_mm), _pt(total_h), stroke=1, fill=0)

    cursor = top_y
    c.setFont(*FONT_SHEET_TITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - title_h + 2.5), "STEELSPEC")
    cursor -= title_h
    c.setLineWidth(LW_TITLE_BLOCK)
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    c.setFont(*FONT_TB_SUBTITLE)
    c.drawString(_pt(ox + 3), _pt(cursor - subtitle_h + 2),
                 "REVIEWED PLACEMENT — FABRICATION DRAWING")
    cursor -= subtitle_h
    c.line(_pt(ox), _pt(cursor), _pt(ox + width_mm), _pt(cursor))

    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("DRAWING NO.", metadata.drawing_number),
        ("REV", metadata.revision),
        ("DATE", metadata.date),
    ])
    if metadata.project_id:
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("PROJECT", metadata.project_id),
            ("SOURCE DRAWING", metadata.source_drawing_id or "NOT SPECIFIED"),
        ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("SOURCE VIEW", metadata.sheet_source_view or "COMPONENT PLACEMENT"),
    ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("SOURCE SHA-256", metadata.source_document_sha256 or "NOT RECORDED"),
    ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("SOURCE CITATION", metadata.sheet_source_citation or "NOT STATED"),
    ])

    for row in rows:
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("COMPONENT", f"{row['label']} — FRAME {row['frame_id']}"),
            ("MARK / KIND / OCCURRENCE",
             f"{row['mark']} / {row['kind']} / {row['occurrence']}"),
        ])
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("X / Y / Z mm",
             f"{row['x_mm']:g} / {row['y_mm']:g} / {row['z_mm']:g}"),
            ("RX / RY / RZ deg",
             f"{row['rotation_x_deg']:g} / {row['rotation_y_deg']:g} / "
             f"{row['rotation_z_deg']:g}"),
        ])
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("PLACEMENT PROVENANCE", str(row["placement_provenance"])),
            ("GEOMETRY PROVENANCE", str(row["geometry_provenance"])),
        ])
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("DECISION", str(row["decision_id"] or "NOT RECORDED")),
            ("REVIEWER / REV", f"{row['reviewer']} / {row['review_revision']}"),
        ])
        contact = row["contact"]
        if contact is None:
            contact_text = "NONE DECLARED — NO CONTACT CLAIM"
        else:
            contact_text = (
                f"TARGET {contact['target'] or 'NOT STATED'}"
                f"#{contact['target_occurrence'] if contact['target_occurrence'] is not None else '?'}"
                f" SURFACE {contact['surface_reference'] or '—'}"
                f" PLATE FACE {contact['plate_face_reference'] or '—'}"
                f" SIDE {contact['side_label'] or '—'} (A SOURCE SIDE, NEVER A ROTATION)")
        cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
            ("CONTACT", contact_text),
        ])

    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("EVIDENCE",
         "NO SOURCE COORDINATE OR ORIENTATION EXISTS — EVERY SUPPLIED PLACEMENT IS A "
         "HUMAN DECISION, NOT A SOURCE-DERIVED FACT"),
    ])
    cursor = _draw_tb_grid_row(c, ox, cursor, width_mm, [
        ("STATUS", "NOT ENGINEERING APPROVAL; NOT FABRICATION-READY"),
    ])
    _draw_sheet_status_row(c, ox, cursor, width_mm, metadata)


def build_reviewed_placement_assembly_pdf(
    assembly: ReviewedPlacementAssembly,
    *,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    drawing_number: str | None = None,
    source_view: str = "COMPONENT PLACEMENT",
    source_citation: str | None = None,
) -> bytes:
    """One A3 assembly sheet: true projected outline + per-occurrence placement rows.

    Every drawn shape comes from the placed component solids; every printed value comes
    from the reviewed records via `placement_sheet_rows`. The sheet states that no source
    coordinate exists and is never an approval or a fabrication-readiness claim.
    """
    if not isinstance(assembly, ReviewedPlacementAssembly):
        raise TypeError(
            "assembly must be a ReviewedPlacementAssembly (got "
            f"{type(assembly).__name__}).")
    if not assembly.complete:
        raise DrawingValidationError(
            "the reviewed placement assembly is not complete; refusing to draw it: "
            + "; ".join(assembly.problems or ("no placed components",)))

    resolved_date = (date or _datetime.date.today()).strftime("%d/%m/%Y")
    metadata = DrawingMetadata(
        drawing_number=drawing_number or assembly.drawing_number,
        revision=revision,
        date=resolved_date,
        status=None,
        material="NOT SPECIFIED",
        project_id=project_id or assembly.project_id,
        source_drawing_id=source_drawing_id,
        source_document_sha256=source_document_sha256,
        sheet_source_view=source_view,
        sheet_source_citation=source_citation,
    )

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    _draw_border(c)
    _draw_placement_elevation(c, assembly, ELEVATION_ORIGIN_MM)
    _draw_placement_title_block(c, assembly, metadata, TITLE_BLOCK_ORIGIN_MM)
    c.showPage()
    c.save()
    return buffer.getvalue()
