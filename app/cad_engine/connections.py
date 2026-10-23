"""
Connection geometry builders for the CAD engine.

Deliberately narrow: a single connection type (END_PLATE) — a flat
rectangular plate joined to one end of a member, with a bolt-hole
pattern cut through it (a reviewed single hole at an explicit centre,
a 2-hole vertical line, or a 4-hole symmetric grid — see
_compute_hole_centers() and build_plate_with_hole_centres()). No
welds, no other connection types. Kept separate from sections.py on purpose: that module
describes steel section profiles, this one describes what gets
attached to the end of an already-built member solid — and it works
the same way regardless of whether that member is open (PFC, UB) or
hollow (SHS, RHS): attach_end_plate() only ever unions a plate onto
ONE end of the member (START or END — see
CONNECTION_POSITION_START/END below); it has no family-specific logic
and needs none, because a touching-not-overlapping union never
reaches back into the member's own interior (see the SHS end-plate
regression test in tests/test_cad_engine.py for the explicit proof).
A member may carry more than one connection (Milestone 6A) —
interface.py's generate_geometry() calls attach_end_plate() once per
resolved connection, each independently specifying its own
plate/holes/position; this module has no concept of "how many
connections" or "which one is this" — it only ever handles the one
connection it was called with.

MILESTONE 6B: a connection may additionally request PHYSICAL bolt
solids (connection.physical_bolts — a hex-head-and-shaft spec,
optional, None by default) via build_connection_hardware(). These are
a genuinely separate concept from the hole VOIDS attach_end_plate()
already cut into the plate: the hole is fabrication geometry (part of
the steel), the bolt is hardware that passes through it (never
unioned into the steel). build_connection_hardware() derives each
bolt's (x, y) from the exact same _compute_hole_centers() call the
plate's own holes are cut from — never an independent recomputation —
so a bolt's position can never drift out of sync with its hole. See
build_bolt() for the actual hex-head + cylindrical-shaft solid.

MILESTONE 6D: attach_end_plate() now also returns the standalone
positioned plate solid it built (the exact same object it unions into
the member — not a copy rebuilt for inspection) and that plate's own
hole records, MEASURED from its real topology (via
_ordered_plate_hole_records()) rather than copied from the hole spec.
Measuring on the plate's own standalone face — before it is unioned
with the member — sidesteps a real issue discovered in Milestone 6C:
once unioned, a hole whose footprint happens to overlap the member's
own cross-section (e.g. a UB web) can have its cylindrical face split
into several partial arcs by the boolean operation, which breaks any
"just read the diameter off the first circular edge" approach applied
to the final assembled solid. The plate's own pre-union face never has
this problem. interface.py wraps this raw (x, y, z, diameter) data
into the public GeneratedHole contract, pairing each with the bolt
build_connection_hardware() built through the same physical hole.

Built with explicit absolute-coordinate primitives (cq.Solid.makeBox /
makeCylinder / extrudeLinear + boolean cut/union/fuse) rather than
Workplane's chained sketch-then-locate methods, whose local-origin-reset
behaviour after `.faces().workplane()` is easy to get subtly wrong.
Absolute coordinates keep this predictable and directly testable.
"""
import math

import cadquery as cq
from cadquery import Solid, Vector, Wire

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.plate_outline import (
    hole_clearance_reasons,
    outline_from_mapping,
    outline_geometry_reasons,
)
from app.cad_engine.reviewed_core import PROVENANCE_HUMAN_SUPPLEMENTED

REQUIRED_PLATE_FIELDS = ("width", "height", "thickness")
REQUIRED_HOLE_FIELDS = ("diameter", "quantity", "vertical_spacing")
SUPPORTED_HOLE_QUANTITIES = (1, 2, 4)

# Extra length added to each end of the hole-cutting cylinder so the
# boolean cut has no coincident/tangent faces with the plate's own
# top and bottom — a standard CAD robustness margin, not a real
# dimension (the resulting hole is still clipped exactly to the
# plate's actual thickness by the boolean operation itself).
_HOLE_CUT_MARGIN_MM = 5.0


def _compute_hole_centers(width: float, height: float, holes: dict, mark: str) -> list[tuple[float, float]]:
    """
    Returns hole centres (in the plate's own [0,width] x [0,height]
    frame) for the requested pattern — generic across every family
    (not "SHS's pattern" or "UB's pattern"), selected purely by
    `holes['quantity']`:

      - 2: a vertical line, centred horizontally, separated by
        `vertical_spacing` (the pattern this project already had).
      - 4: a symmetric grid, centred both ways, separated by
        `horizontal_spacing` x `vertical_spacing`.

    A single hole is NOT produced here: its centre is explicitly reviewed input and is
    placed by `build_connection_plate()`'s explicit-centre path, never by inferring a
    centred default. Any other quantity is rejected.
    """
    quantity = int(holes["quantity"])
    center_x, center_y = width / 2, height / 2

    if quantity == 1:
        raise GeometryValidationError(
            f"Member '{mark}': a single-hole end-plate pattern requires an explicit "
            "reviewed hole centre; a centre is never inferred."
        )
    if quantity == 2:
        vertical_spacing = float(holes["vertical_spacing"])
        centers = [
            (center_x, center_y - vertical_spacing / 2),
            (center_x, center_y + vertical_spacing / 2),
        ]
    elif quantity == 4:
        if holes.get("horizontal_spacing") is None:
            raise GeometryValidationError(
                f"Member '{mark}': a 4-hole end-plate pattern requires 'horizontal_spacing' "
                "in addition to 'vertical_spacing'."
            )
        horizontal_spacing = float(holes["horizontal_spacing"])
        vertical_spacing = float(holes["vertical_spacing"])
        centers = [
            (center_x - horizontal_spacing / 2, center_y - vertical_spacing / 2),
            (center_x + horizontal_spacing / 2, center_y - vertical_spacing / 2),
            (center_x - horizontal_spacing / 2, center_y + vertical_spacing / 2),
            (center_x + horizontal_spacing / 2, center_y + vertical_spacing / 2),
        ]
    else:
        raise GeometryValidationError(
            f"Member '{mark}': only {sorted(SUPPORTED_HOLE_QUANTITIES)}-hole end-plate patterns "
            f"are supported in this milestone (got quantity={quantity})."
        )

    for x, y in centers:
        if not (0 < x < width and 0 < y < height):
            raise GeometryValidationError(
                f"Member '{mark}': the requested hole pattern places a hole centre outside "
                f"the plate ({width}x{height}mm)."
            )
    return centers


def _plate_outline(plate: dict, width: float, height: float, mark: str):
    """The reviewed outline for this plate, or None. Never inferred.

    A malformed outline, an outline that does not retain the plate's four bounding extents,
    or an outline with no source callout/address is REFUSED before any geometry is built.
    """
    raw = plate.get("outline")
    if raw is None:
        return None
    try:
        outline = outline_from_mapping(
            raw, provenance=PROVENANCE_HUMAN_SUPPLEMENTED)
    except ValueError as error:
        raise GeometryValidationError(
            f"Member '{mark}': the reviewed plate outline is invalid: {error}") from error
    reasons = outline_geometry_reasons(
        outline, width_mm=width, height_mm=height)
    if reasons:
        raise GeometryValidationError(
            f"Member '{mark}': the reviewed plate outline does not describe a valid cut of "
            f"the {width:g} x {height:g} plate: {', '.join(reasons)}.")
    return outline


def _plate_base_solid(plate: dict, width: float, height: float, thickness: float,
                      mark: str) -> Solid:
    """The plate's base prism: a polygon when an outline is reviewed, else the box."""
    outline = _plate_outline(plate, width, height, mark)
    if outline is None:
        return Solid.makeBox(width, height, thickness)
    points = list(outline.vertices) + [outline.vertices[0]]
    solid = cq.Workplane("XY").polyline(points).close().extrude(thickness).val()
    bounds = solid.BoundingBox()
    tolerance = 1e-6
    if (abs(bounds.xmin) > tolerance or abs(bounds.ymin) > tolerance
            or abs(bounds.xlen - width) > tolerance
            or abs(bounds.ylen - height) > tolerance
            or abs(bounds.zlen - thickness) > tolerance):
        raise GeometryValidationError(
            f"Member '{mark}': the reviewed outline does not retain the plate's "
            f"{width:g} x {height:g} x {thickness:g} bounding box; a cut that changes the "
            "plate envelope is refused rather than re-based.")
    return solid


def _check_holes_against_outline(plate: dict, width: float, height: float,
                                 circles: list[tuple[float, float, float]], mark: str) -> None:
    outline = _plate_outline(plate, width, height, mark)
    if outline is None:
        return
    reasons = hole_clearance_reasons(outline, circles)
    if reasons:
        raise GeometryValidationError(
            f"Member '{mark}': a reviewed hole is not wholly inside the reviewed outline "
            f"({', '.join(reasons)}); a hole is never moved, clamped or dropped.")


def build_end_plate_with_holes(plate: dict, holes: dict, mark: str) -> Solid:
    """
    Builds a flat rectangular plate (width x height x thickness),
    footprint [0, width] x [0, height] x [0, thickness] in its own
    local frame, with circular through-holes cut through its
    thickness at the pattern _compute_hole_centers() selects.
    """
    missing_plate = [f for f in REQUIRED_PLATE_FIELDS if plate.get(f) is None]
    if missing_plate:
        raise GeometryValidationError(
            f"Member '{mark}': end plate is missing required field(s) {missing_plate}."
        )
    width = float(plate["width"])
    height = float(plate["height"])
    thickness = float(plate["thickness"])
    if width <= 0 or height <= 0 or thickness <= 0:
        raise GeometryValidationError(
            f"Member '{mark}': end plate dimensions must all be positive "
            f"(width={width}, height={height}, thickness={thickness})."
        )

    missing_holes = [f for f in REQUIRED_HOLE_FIELDS if holes.get(f) is None]
    if missing_holes:
        raise GeometryValidationError(
            f"Member '{mark}': bolt hole pattern is missing required field(s) {missing_holes}."
        )
    diameter = float(holes["diameter"])
    quantity = int(holes["quantity"])

    if diameter <= 0:
        raise GeometryValidationError(f"Member '{mark}': hole diameter must be positive (got {diameter}).")
    if quantity <= 0:
        raise GeometryValidationError(f"Member '{mark}': hole quantity must be positive (got {quantity}).")
    if diameter >= width or diameter >= height:
        raise GeometryValidationError(
            f"Member '{mark}': hole diameter ({diameter}mm) does not fit within the plate "
            f"({width}x{height}mm)."
        )

    hole_centers = _compute_hole_centers(width, height, holes, mark)

    plate_solid = _plate_base_solid(plate, width, height, thickness, mark)
    _check_holes_against_outline(
        plate, width, height,
        [(x, y, diameter / 2) for x, y in hole_centers], mark)
    for x, y in hole_centers:
        cutter = Solid.makeCylinder(
            radius=diameter / 2,
            height=thickness + 2 * _HOLE_CUT_MARGIN_MM,
            pnt=Vector(x, y, -_HOLE_CUT_MARGIN_MM),
            dir=Vector(0, 0, 1),
        )
        plate_solid = plate_solid.cut(cutter)

    return plate_solid


def build_plate_with_hole_centres(plate: dict, holes, mark: str) -> Solid:
    """A flat rectangular plate with through-holes at EXPLICITLY SUPPLIED centres.

    Each hole is `{"x", "y", "diameter"}` in the plate's OWN `[0, width] x [0, height]` frame —
    the exact frame `_compute_hole_centers()` returns centres in — so a caller that has RESOLVED a
    plate's holes from a drawing's own dimension chains (see `app/cad_engine/plate_hole_detail.py`)
    can place them EXACTLY, instead of being forced onto the symmetric grid the older builder
    supports. Built for the PL028 case: `2 x 18` holes at 30/55 from an end, which no grid can hold.

    EVERY hole is checked before anything is cut. A hole must be a real, finite circle that lies
    WHOLLY INSIDE the plate (its edge never reaches a boundary) and must NOT overlap another hole.
    An invalid or ambiguous hole is REFUSED with `GeometryValidationError` — nothing is clamped,
    moved, merged or dropped. `build_end_plate_with_holes()` is untouched: its callers keep the
    grid patterns and the behaviour they already have.
    """
    missing_plate = [f for f in REQUIRED_PLATE_FIELDS if plate.get(f) is None]
    if missing_plate:
        raise GeometryValidationError(
            f"Member '{mark}': plate is missing required field(s) {missing_plate}."
        )
    width = float(plate["width"])
    height = float(plate["height"])
    thickness = float(plate["thickness"])
    if width <= 0 or height <= 0 or thickness <= 0:
        raise GeometryValidationError(
            f"Member '{mark}': plate dimensions must all be positive "
            f"(width={width}, height={height}, thickness={thickness})."
        )

    holes = list(holes or [])
    if not holes:
        raise GeometryValidationError(
            f"Member '{mark}': a plate with explicit hole centres requires at least one hole; "
            "an unresolved pattern supplies no centres and is never drawn as a hole-less plate."
        )

    circles: list[tuple[float, float, float]] = []
    for index, hole in enumerate(holes, start=1):
        if not isinstance(hole, dict):
            raise GeometryValidationError(
                f"Member '{mark}': hole {index} must be a mapping with x/y/diameter (got {hole!r})."
            )
        values = {}
        for name in ("x", "y", "diameter"):
            value = hole.get(name)
            if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
                raise GeometryValidationError(
                    f"Member '{mark}': hole {index} field '{name}' must be a real number "
                    f"(got {value!r})."
                )
            if not math.isfinite(float(value)):
                raise GeometryValidationError(
                    f"Member '{mark}': hole {index} field '{name}' must be finite "
                    f"(got {value!r})."
                )
            values[name] = float(value)
        x, y, diameter = values["x"], values["y"], values["diameter"]
        if diameter <= 0:
            raise GeometryValidationError(
                f"Member '{mark}': hole {index} diameter must be positive (got {diameter})."
            )
        if diameter >= width or diameter >= height:
            raise GeometryValidationError(
                f"Member '{mark}': hole {index} diameter ({diameter}mm) does not fit within the "
                f"plate ({width}x{height}mm)."
            )
        radius = diameter / 2
        if x - radius <= 0 or x + radius >= width or y - radius <= 0 or y + radius >= height:
            raise GeometryValidationError(
                f"Member '{mark}': hole {index} at ({x:g}, {y:g}) r={radius:g} is not wholly "
                f"inside the plate ({width}x{height}mm); an edge-breaching hole is refused, never "
                "moved or clamped."
            )
        circles.append((x, y, radius))

    for i in range(len(circles)):
        for j in range(i + 1, len(circles)):
            x1, y1, r1 = circles[i]
            x2, y2, r2 = circles[j]
            if math.hypot(x1 - x2, y1 - y2) < r1 + r2 - 1e-9:
                raise GeometryValidationError(
                    f"Member '{mark}': holes {i + 1} and {j + 1} overlap (centres "
                    f"({x1:g}, {y1:g}) and ({x2:g}, {y2:g}); radii {r1:g} and {r2:g}); overlapping "
                    "holes are refused, never merged."
                )

    plate_solid = _plate_base_solid(plate, width, height, thickness, mark)
    _check_holes_against_outline(plate, width, height, circles, mark)
    for x, y, radius in circles:
        cutter = Solid.makeCylinder(
            radius=radius,
            height=thickness + 2 * _HOLE_CUT_MARGIN_MM,
            pnt=Vector(x, y, -_HOLE_CUT_MARGIN_MM),
            dir=Vector(0, 0, 1),
        )
        plate_solid = plate_solid.cut(cutter)

    return plate_solid


def build_plate_without_holes(plate: dict, mark: str) -> Solid:
    """A flat rectangular plate with NO hole voids.

    This is the EXPLICITLY REVIEWED `NO_HOLES` geometry, never a default for missing
    hole evidence. The caller (the reviewed adapter) establishes that state first.
    """
    missing_plate = [f for f in REQUIRED_PLATE_FIELDS if plate.get(f) is None]
    if missing_plate:
        raise GeometryValidationError(
            f"Member '{mark}': plate is missing required field(s) {missing_plate}."
        )
    width = float(plate["width"])
    height = float(plate["height"])
    thickness = float(plate["thickness"])
    if not all(math.isfinite(value) and value > 0
               for value in (width, height, thickness)):
        raise GeometryValidationError(
            f"Member '{mark}': plate dimensions must be positive and finite "
            f"(width={width}, height={height}, thickness={thickness})."
        )
    return _plate_base_solid(plate, width, height, thickness, mark)


def build_connection_plate(
    plate_spec: dict,
    holes_spec: dict,
    explicit_centres: tuple[tuple[float, float], ...] | None,
    mark: str,
) -> tuple[Solid, list[tuple[float, float]]]:
    """Build one connection plate and its canonical hole-centre order.

    `holes_spec == {"state": "NO_HOLES"}` is the explicit reviewed no-hole state:
    a solid plate is returned with an empty canonical order. No hole is inferred.

    `explicit_centres` is the EXPLICIT reviewed placement in the plate's own
    drawing axes — `(along_length_mm, along_width_mm)`, the convention
    `plate_hole_detail.resolve_hole_placement()` returns. When present it is
    AUTHORITATIVE: the plate is built with `build_plate_with_hole_centres`,
    mapping along_width -> local x and along_length -> local y (the same
    mapping the local demo uses), and the spacing fields are not consulted.
    When absent, the existing symmetric-grid path is used unchanged.

    Returns (plate_solid, canonical_xy_order). The canonical order is the
    explicit centres in local `(x, y)` coordinates, sorted deterministically;
    it is what pairs each measured hole with the bolt built through it.
    """
    if isinstance(holes_spec, dict) \
            and holes_spec.get("state") == HOLE_STATE_NO_HOLES:
        if explicit_centres is not None:
            raise GeometryValidationError(
                f"Member '{mark}': an explicit NO_HOLES plate cannot also carry "
                "reviewed hole centres."
            )
        return build_plate_without_holes(plate_spec, mark), []

    if explicit_centres is not None:
        diameter = float(holes_spec["diameter"])
        quantity = int(holes_spec["quantity"])
        if len(explicit_centres) != quantity:
            raise GeometryValidationError(
                f"Member '{mark}': {len(explicit_centres)} explicit hole centre(s) were supplied "
                f"but the pattern states {quantity}; the reviewed placement must place exactly "
                "the stated number of holes."
            )
        holes = [
            {"x": float(along_width), "y": float(along_length), "diameter": diameter}
            for along_length, along_width in explicit_centres
        ]
        plate_solid = build_plate_with_hole_centres(plate_spec, holes, mark)
        canonical_xy_order = sorted((hole["x"], hole["y"]) for hole in holes)
        return plate_solid, canonical_xy_order

    plate_solid = build_end_plate_with_holes(plate_spec, holes_spec, mark)
    canonical_xy_order = _compute_hole_centers(
        float(plate_spec["width"]), float(plate_spec["height"]), holes_spec, mark,
    )
    return plate_solid, canonical_xy_order


CONNECTION_POSITION_START = "START"
CONNECTION_POSITION_END = "END"
SUPPORTED_CONNECTION_POSITIONS = (CONNECTION_POSITION_START, CONNECTION_POSITION_END)


def _plate_placement(connection, plate_spec: dict, member_length_mm: float) -> tuple[float, float]:
    """
    Returns (z_offset, outward_dir) for the plate connection.position
    names: z_offset is where the plate's own local Z=0 face lands in
    the member's global frame (exactly the offset attach_end_plate()
    has always used), and outward_dir is the unit Z direction (+1 or
    -1) pointing from the member's face further out, away from the
    member, through the plate. One branch, shared by attach_end_plate()
    (which positions the plate) and build_connection_hardware() (which
    positions bolts relative to that same plate) so the two can never
    disagree about which way "outward" points.
    """
    thickness = float(plate_spec["thickness"])
    if connection.position == CONNECTION_POSITION_START:
        return -thickness, -1.0
    return member_length_mm, 1.0


def _ordered_plate_hole_records(
    plate_wp: cq.Workplane, canonical_xy_order: list[tuple[float, float]]
) -> list[tuple[float, float, float, float]]:
    """
    (x, y, z, diameter) per hole, MEASURED from the plate's own real
    topology (its flat face's innerWires() — never from the hole spec),
    then reordered to match canonical_xy_order: the exact (x, y)
    ordering _compute_hole_centers() produced and
    build_connection_hardware() therefore uses to build bolts. A face's
    innerWires() come back in whatever order OCCT happens to store
    them internally, which is not guaranteed to match that ordering —
    reordering by nearest coordinate match (not by index) is what lets
    interface.py pair GeneratedHole[i] with the bolt actually built
    through that exact physical hole.
    """
    face = plate_wp.faces("<Z").val()
    measured = []
    for wire in face.innerWires():
        edges = [e for e in wire.Edges() if e.geomType() == "CIRCLE"]
        radius = edges[0].Length() / (2 * math.pi)
        cx, cy, cz = wire.Center().toTuple()
        measured.append((cx, cy, cz, radius * 2))

    remaining = list(measured)
    ordered = []
    for target_x, target_y in canonical_xy_order:
        closest = min(remaining, key=lambda r: (r[0] - target_x) ** 2 + (r[1] - target_y) ** 2)
        ordered.append(closest)
        remaining.remove(closest)
    return ordered


def attach_end_plate(
    member_solid: cq.Workplane, connection, member_length_mm: float, mark: str
) -> tuple[cq.Workplane, cq.Workplane, list[tuple[float, float, float, float]], float]:
    """
    Builds the END_PLATE connection's geometry and joins it to the
    member's solid at the end `connection.position` names — "END"
    (Z = member_length_mm, extending the assembly forward, unchanged
    since Milestone 2) or "START" (Z = 0, extending it backward by the
    plate's own thickness). Either way, in the same X/Y frame the
    section profile was built in (see sections.py) — the plate's own
    [0,width] x [0,height] footprint lines up directly with the
    member's [0,flange_width] x [0,depth] footprint with no extra
    alignment step needed. Position validity itself is checked by the
    caller (interface.py's _resolve_connections) before this runs;
    this function only ever branches on the two data values that
    checkpoint already guaranteed — never on section family or a
    connection's index/order.

    Returns (updated_member_solid, positioned_plate, hole_records,
    outward_dir):
      - updated_member_solid: the steel solid (member + plate, minus
        hole voids) — unchanged in meaning since Milestone 2. Physical
        bolt hardware (Milestone 6B) is never unioned in here; see
        build_connection_hardware() for that, kept deliberately separate.
      - positioned_plate: the SAME standalone plate solid that was
        unioned above (Milestone 6D) — not a copy rebuilt for
        inspection — so a caller can reference this connection's own
        steel geometry without re-deriving it from plate.width/height/
        thickness or reverse-engineering `updated_member_solid`.
      - hole_records: that plate's own actual (x, y, z, diameter) hole
        voids, measured from its real topology (see
        _ordered_plate_hole_records()).
      - outward_dir: +1.0 (END) or -1.0 (START) — the same value
        build_connection_hardware() uses to place bolts, exposed so
        interface.py can build a cheap Z-axis orientation hint without
        recomputing it from connection.position a second time.
    """
    if not connection.plates:
        raise GeometryValidationError(f"Member '{mark}': END_PLATE connection has no plate data.")
    no_holes = getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES
    if not connection.bolts and not no_holes:
        raise GeometryValidationError(f"Member '{mark}': END_PLATE connection has no bolt-hole data.")

    plate_spec = connection.plates[0]
    holes_spec = connection.bolts[0] if connection.bolts \
        else {"state": HOLE_STATE_NO_HOLES}

    plate_solid, canonical_xy_order = build_connection_plate(
        plate_spec, holes_spec, getattr(connection, "plate_hole_centres", None), mark,
    )

    z_offset, outward_dir = _plate_placement(connection, plate_spec, member_length_mm)
    positioned_plate = cq.Workplane(obj=plate_solid.moved(cq.Location(Vector(0, 0, z_offset))))

    hole_records = (
        _ordered_plate_hole_records(positioned_plate, canonical_xy_order)
        if canonical_xy_order else []
    )

    updated_member_solid = member_solid.union(positioned_plate)

    return updated_member_solid, positioned_plate, hole_records, outward_dir


REQUIRED_BOLT_FIELDS = ("shaft_diameter", "shaft_length", "head_across_flats", "head_thickness")


def build_bolt(
    x: float, y: float, outward_face_z: float, outward_dir: float, bolt_spec: dict, mark: str
) -> Solid:
    """
    One physical bolt — a hexagonal head fused to a cylindrical shaft,
    forming a single connected solid — centred on (x, y): an ACTUAL
    hole centre in the same global X/Y frame the plate and its holes
    are built in (see build_connection_hardware()), never an
    independently recomputed position. Its axis runs along Z, normal
    to the plate: the head sits flush against the plate's
    outward-facing face (outward_face_z) and extends further outward
    (away from the member, in the outward_dir direction); the shaft
    starts at that same face and runs the opposite way, inward through
    the plate's hole void (and, since shaft_length is deliberately
    longer than the plate is thick, on into where the member's own
    solid sits — geometrically overlapping it, exactly like a real
    bolt shaft would overlap the threaded material it engages; this is
    never a problem because hardware is never unioned with the steel).

    Purely geometric: this function only ever receives a point, a
    direction and a dimension spec. It has no notion of section
    family, connection position/index, or which hole this is — that
    is entirely the caller's concern.
    """
    missing = [f for f in REQUIRED_BOLT_FIELDS if bolt_spec.get(f) is None]
    if missing:
        raise GeometryValidationError(
            f"Member '{mark}': physical bolt is missing required field(s) {missing}."
        )

    shaft_diameter = float(bolt_spec["shaft_diameter"])
    shaft_length = float(bolt_spec["shaft_length"])
    head_across_flats = float(bolt_spec["head_across_flats"])
    head_thickness = float(bolt_spec["head_thickness"])

    if shaft_diameter <= 0 or shaft_length <= 0 or head_across_flats <= 0 or head_thickness <= 0:
        raise GeometryValidationError(
            f"Member '{mark}': physical bolt dimensions must all be positive "
            f"(shaft_diameter={shaft_diameter}, shaft_length={shaft_length}, "
            f"head_across_flats={head_across_flats}, head_thickness={head_thickness})."
        )
    if head_across_flats <= shaft_diameter:
        raise GeometryValidationError(
            f"Member '{mark}': physical bolt head (across flats {head_across_flats}mm) must be "
            f"larger than its shaft (diameter {shaft_diameter}mm)."
        )

    shaft = Solid.makeCylinder(
        radius=shaft_diameter / 2,
        height=shaft_length,
        pnt=Vector(x, y, outward_face_z),
        dir=Vector(0, 0, -outward_dir),
    )

    # Regular hexagon: across-flats (flat-to-flat) = circumradius * sqrt(3).
    head_radius = head_across_flats / math.sqrt(3)
    hex_points = [
        Vector(
            x + head_radius * math.cos(math.radians(60 * k)),
            y + head_radius * math.sin(math.radians(60 * k)),
            outward_face_z,
        )
        for k in range(6)
    ]
    hex_wire = Wire.makePolygon(hex_points, close=True)
    head = Solid.extrudeLinear(hex_wire, [], Vector(0, 0, outward_dir * head_thickness))

    return head.fuse(shaft)


def build_connection_hardware(connection, member_length_mm: float, mark: str) -> list[cq.Workplane]:
    """
    Builds one physical bolt per ACTUAL hole centre for a connection's
    optional `physical_bolts` hardware spec. Returns [] when
    `physical_bolts` is not set (the default) — physical hardware is
    strictly opt-in; every existing END_PLATE connection that only
    ever specified hole voids keeps generating exactly the same steel
    geometry, with no hardware list attached.

    Hole centres come from the exact same _compute_hole_centers() call
    build_end_plate_with_holes() uses to cut the plate's hole voids —
    not a separate recomputation from plate width/height/spacing — so
    a bolt can never disagree with the hole it is meant to pass
    through, even if the hole pattern changes. Returned bolts are
    plain cq.Workplane solids in the member's global frame; the caller
    (interface.py) is responsible for keeping them out of `solid`
    (never unioned with the steel).
    """
    if not connection.physical_bolts:
        return []
    if not connection.plates or not connection.bolts:
        raise GeometryValidationError(
            f"Member '{mark}': physical bolts require plate and hole data on the same connection."
        )

    plate_spec = connection.plates[0]
    holes_spec = connection.bolts[0]
    bolt_spec = connection.physical_bolts

    width = float(plate_spec["width"])
    height = float(plate_spec["height"])
    hole_centers = _compute_hole_centers(width, height, holes_spec, mark)

    z_offset, outward_dir = _plate_placement(connection, plate_spec, member_length_mm)
    thickness = float(plate_spec["thickness"])
    outward_face_z = z_offset + thickness if outward_dir > 0 else z_offset

    return [
        cq.Workplane(obj=build_bolt(x, y, outward_face_z, outward_dir, bolt_spec, mark))
        for x, y in hole_centers
    ]
