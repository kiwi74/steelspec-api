"""M48 — DRAWING AND VERIFICATION FOR THE SYNTHETIC WELDED T-JOINT.

WHAT THIS DRAWS
===============
One A4-landscape sheet for the narrow synthetic welded T-joint built by
`app.cad_engine.welded_connection`:

  * an ELEVATION (Y-Z) showing the base plate, the web plate and the fillet-weld triangle,
    with the weld filled and outlined distinctly from the plates;
  * a PLAN (X-Y) showing the two plate footprints and the weld BAND over the explicit run;
  * a weld CALLOUT derived from the reviewed specification;
  * the measured geometry values the drawing was actually built from (weld section points,
    run band, solid bounding box, volume);
  * the reviewed provenance labels and the captured source descriptor, kept separate;
  * the explicit boundary: synthetic, not an A006 decision, not engineering approval and not
    fabrication ready.

VERIFICATION READS THE PDF, NOT THE INTENT
==========================================
`verify_welded_connection_drawing()` re-derives the expected drawing plan from the actual
generated geometry, then checks:
  * the PDF's extracted text contains the callout and every measured geometry line;
  * the PDF's own content stream contains the elevation weld-triangle vertices and the plan
    weld-band corners at the expected coordinates (tolerance 0.02 pt);
  * the plan's coordinates map back to the geometry's measured cross-section, run and bounding
    box.
A missing/altered callout or altered vector geometry therefore fails verification.

SCOPE: this module draws ONLY this synthetic topology. It is not wired into END_PLATE
dispatch and does not claim a general welded-connection drawing capability.
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

from app.cad_engine.welded_connection import WeldedConnectionGeometry
from app.drawing_generator.errors import DrawingValidationError

__all__ = [
    "WELDED_DRAWING_TOLERANCE_PT",
    "WELDED_DRAWING_VERIFIER_VERSION",
    "WeldedDrawingPlan",
    "WeldedDrawingVerification",
    "build_welded_drawing_plan",
    "generate_welded_connection_drawing_pdf",
    "verify_welded_connection_drawing",
]

WELDED_DRAWING_TOLERANCE_PT = 0.02

#: M51A — the stable identity of this M48 verifier. It is recorded WITH a verified drawing,
#: so it names the checks that actually ran. A change to the verification rules must change
#: this identifier.
WELDED_DRAWING_VERIFIER_VERSION = "m48-welded-drawing-verifier-v1"

_PAGE = landscape(A4)
_ELEV_AREA = (42.0, 300.0, 360.0, 230.0)   # x, y, width, height (points)
_PLAN_AREA = (440.0, 300.0, 360.0, 230.0)
_WELD_FILL = HexColor("#c96a2b")
_WELD_LINE = HexColor("#7a3d14")
_PLATE_LINE = HexColor("#33414f")
_TEXT = HexColor("#22303c")
_MUTED = HexColor("#5c6b7a")


@dataclasses.dataclass(frozen=True)
class WeldedDrawingPlan:
    """Every point and string the sheet draws, derived from the generated geometry."""
    callout: str
    geometry_lines: tuple[str, ...]
    provenance_lines: tuple[str, ...]
    elevation_scale: float
    elevation_origin: tuple[float, float]
    plan_scale: float
    plan_origin: tuple[float, float]
    base_elevation: tuple[tuple[float, float], ...]
    web_elevation: tuple[tuple[float, float], ...]
    weld_elevation: tuple[tuple[float, float], ...]
    base_plan: tuple[tuple[float, float], ...]
    web_plan: tuple[tuple[float, float], ...]
    weld_band_plan: tuple[tuple[float, float], ...]
    weld_run_plan: tuple[tuple[float, float], tuple[float, float]]


@dataclasses.dataclass(frozen=True)
class WeldedDrawingVerification:
    """A successful verification, with the checks it performed and the PDF's text."""
    verified: bool
    checks: tuple[str, ...]
    text: str


def _fmt(value: float) -> str:
    return f"{float(value):.2f}"


def _rect(x0: float, y0: float, x1: float, y1: float) -> tuple[tuple[float, float], ...]:
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def _fit(points_u: list[float], points_v: list[float], area: tuple[float, float, float, float],
         padding: float = 12.0) -> tuple[float, tuple[float, float], float, float]:
    x, y, w, h = area
    u_min, u_max = min(points_u), max(points_u)
    v_min, v_max = min(points_v), max(points_v)
    u_span = u_max - u_min
    v_span = v_max - v_min
    if u_span <= 0 or v_span <= 0:
        raise DrawingValidationError(
            "the welded geometry has no positive extent in one drawing direction; a faithful "
            "view cannot be drawn.")
    scale = min((w - 2 * padding) / u_span, (h - 2 * padding) / v_span)
    origin = (
        x + (w - scale * u_span) / 2.0,
        y + (h - scale * v_span) / 2.0,
    )
    return scale, origin, u_min, v_min


def _map(scale: float, origin: tuple[float, float], u_min: float, v_min: float,
         u: float, v: float) -> tuple[float, float]:
    return (origin[0] + (u - u_min) * scale, origin[1] + (v - v_min) * scale)


def _bbox_points(bbox: tuple[float, float, float, float, float, float],
                 *, horizontal: int, vertical: int) -> tuple[tuple[float, float], ...]:
    mins = (bbox[0], bbox[2], bbox[4])   # x, y, z
    maxs = (bbox[1], bbox[3], bbox[5])   # x, y, z
    return _rect(mins[horizontal], mins[vertical], maxs[horizontal], maxs[vertical])


def build_welded_drawing_plan(geometry: WeldedConnectionGeometry) -> WeldedDrawingPlan:
    """Map the ACTUAL generated geometry into the sheet's elevation and plan."""
    if not isinstance(geometry, WeldedConnectionGeometry):
        raise DrawingValidationError(
            f"geometry must be a WeldedConnectionGeometry (got {type(geometry).__name__}).")
    spec = geometry.specification
    weld_bbox = geometry.weld_bounding_box_mm
    base_bbox = geometry.base_bounding_box_mm
    web_bbox = geometry.web_bounding_box_mm

    all_y = [base_bbox[2], base_bbox[3], web_bbox[2], web_bbox[3], weld_bbox[2], weld_bbox[3]]
    all_z = [base_bbox[4], base_bbox[5], web_bbox[4], web_bbox[5], weld_bbox[4], weld_bbox[5]]
    elev_scale, elev_origin, elev_y_min, elev_z_min = _fit(all_y, all_z, _ELEV_AREA)

    all_x = [base_bbox[0], base_bbox[1], web_bbox[0], web_bbox[1], weld_bbox[0], weld_bbox[1]]
    all_plan_y = [base_bbox[2], base_bbox[3], web_bbox[2], web_bbox[3], weld_bbox[2], weld_bbox[3]]
    plan_scale, plan_origin, plan_x_min, plan_y_min = _fit(all_x, all_plan_y, _PLAN_AREA)

    def elev(y: float, z: float) -> tuple[float, float]:
        return _map(elev_scale, elev_origin, elev_y_min, elev_z_min, y, z)

    def plan(x: float, y: float) -> tuple[float, float]:
        return _map(plan_scale, plan_origin, plan_x_min, plan_y_min, x, y)

    base_elevation = tuple(elev(y, z) for y, z in _bbox_points(
        base_bbox, horizontal=1, vertical=2))
    web_elevation = tuple(elev(y, z) for y, z in _bbox_points(
        web_bbox, horizontal=1, vertical=2))
    weld_elevation = tuple(elev(y, z) for y, z in geometry.weld_cross_section_yz)

    base_plan = tuple(plan(x, y) for x, y in _bbox_points(
        base_bbox, horizontal=0, vertical=1))
    web_plan = tuple(plan(x, y) for x, y in _bbox_points(
        web_bbox, horizontal=0, vertical=1))
    weld_band_plan = tuple(plan(x, y) for x, y in _rect(
        weld_bbox[0], weld_bbox[2], weld_bbox[1], weld_bbox[3]))
    weld_center_y = (weld_bbox[2] + weld_bbox[3]) / 2.0
    weld_run_plan = (
        plan(weld_bbox[0], weld_center_y),
        plan(weld_bbox[1], weld_center_y),
    )

    callout = (
        f"CONNECTION {spec.connection_type} - FILLET WELD - CONTINUOUS - "
        f"{float(spec.weld_size_mm):g} mm {spec.size_basis} - "
        f"SIDE {spec.weld_side} - RUN {_fmt(spec.run_start_x_mm)}..{_fmt(spec.run_end_x_mm)} mm"
    )
    geometry_lines = (
        "ELEVATION WELD SECTION YZ: "
        + " ".join(f"({_fmt(y)},{_fmt(z)})" for y, z in geometry.weld_cross_section_yz),
        f"PLAN WELD BAND: X {_fmt(weld_bbox[0])}..{_fmt(weld_bbox[1])}; "
        f"Y {_fmt(weld_bbox[2])}..{_fmt(weld_bbox[3])}",
        f"WELD SOLID BB: X {_fmt(weld_bbox[0])}..{_fmt(weld_bbox[1])}; "
        f"Y {_fmt(weld_bbox[2])}..{_fmt(weld_bbox[3])}; "
        f"Z {_fmt(weld_bbox[4])}..{_fmt(weld_bbox[5])}",
        f"WELD LEG {_fmt(geometry.weld_leg_mm)} mm / "
        f"THROAT {_fmt(geometry.weld_throat_mm)} mm / ANGLE 45 deg",
        f"WELD VOLUME MM3: {_fmt(geometry.weld_volume_mm3)}",
    )
    provenance_lines = (
        "REVIEWED PROVENANCE: "
        + ", ".join(f"{field}={spec.provenance[field]}" for field in sorted(spec.provenance)),
        "CAPTURED SOURCE (preserved; never used to fill reviewed geometry): "
        f"{spec.captured_weld_descriptor or 'not stated'}; "
        f"document {spec.captured_source_document_id or 'not stated'}; "
        f"page {spec.captured_source_page if spec.captured_source_page is not None else 'not stated'}",
        f"PARTICIPATING MEMBERS: BASE {spec.base_plate.mark}; WEB {spec.web_plate.mark}",
    )
    return WeldedDrawingPlan(
        callout=callout,
        geometry_lines=geometry_lines,
        provenance_lines=provenance_lines,
        elevation_scale=elev_scale,
        elevation_origin=elev_origin,
        plan_scale=plan_scale,
        plan_origin=plan_origin,
        base_elevation=base_elevation,
        web_elevation=web_elevation,
        weld_elevation=weld_elevation,
        base_plan=base_plan,
        web_plan=web_plan,
        weld_band_plan=weld_band_plan,
        weld_run_plan=weld_run_plan,
    )


def _polygon(c: canvas.Canvas, points: tuple[tuple[float, float], ...], *,
             fill: Any = None, stroke: Any = _PLATE_LINE, width: float = 0.8) -> None:
    path = c.beginPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    path.close()
    c.setLineWidth(width)
    c.setStrokeColor(stroke)
    if fill is None:
        c.setFillColor(HexColor("#ffffff"))
        c.drawPath(path, stroke=1, fill=0)
    else:
        c.setFillColor(fill)
        c.drawPath(path, stroke=1, fill=1)


def _text_block(c: canvas.Canvas, x: float, y: float, lines: tuple[str, ...], *,
                size: float = 8.5, leading: float = 12.0, color: Any = _TEXT) -> float:
    c.setFont("Helvetica", size)
    c.setFillColor(color)
    for line in lines:
        c.drawString(x, y, line)
        y -= leading
    return y


def _render_welded_drawing(
    plan: WeldedDrawingPlan,
    path: str | Path,
    *,
    include_callout: bool = True,
    callout_override: str | None = None,
) -> Path:
    """Render one plan. The public generator always includes the real callout; this seam
    exists so tests can prove a missing/altered callout fails verification."""
    out = Path(path)
    c = canvas.Canvas(str(out), pagesize=_PAGE, invariant=1)
    c.setPageCompression(0)
    width, height = _PAGE

    c.setFillColor(_TEXT)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(42, height - 38, "SYNTHETIC WELDED T-JOINT - WELD DETAIL (PROOF)")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(_MUTED)
    c.drawString(
        42, height - 52,
        "Two-plate 90-degree T-joint + one continuous 45-degree equal-leg fillet weld. "
        "Synthetic geometry proof; NOT an A006 decision.")
    c.drawString(
        42, height - 64,
        "Not engineering approval. Not fabrication ready. Geometry is the reviewed synthetic "
        "input, not a release.")

    # ELEVATION (Y-Z)
    ex, ey, ew, eh = _ELEV_AREA
    c.setFillColor(_MUTED)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(ex, ey + eh + 10, "ELEVATION (Y-Z) - SECTION THROUGH THE T-JOINT")
    _polygon(c, plan.base_elevation)
    _polygon(c, plan.web_elevation)
    _polygon(c, plan.weld_elevation, fill=_WELD_FILL, stroke=_WELD_LINE, width=1.0)
    c.setFont("Helvetica", 8)
    c.setFillColor(_TEXT)
    c.drawString(plan.base_elevation[0][0] + 4, plan.base_elevation[0][1] + 4, "BASE")
    c.drawString(plan.web_elevation[3][0] + 4, plan.web_elevation[3][1] - 8, "WEB")
    c.drawString(plan.weld_elevation[1][0] + 5, plan.weld_elevation[1][1] + 2, "WELD")

    # PLAN (X-Y)
    px, py, pw, ph = _PLAN_AREA
    c.setFillColor(_MUTED)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(px, py + ph + 10, "PLAN (X-Y) - WELD RUN OVER THE EXPLICIT EXTENT")
    _polygon(c, plan.base_plan)
    _polygon(c, plan.web_plan)
    _polygon(c, plan.weld_band_plan, fill=_WELD_FILL, stroke=_WELD_LINE, width=1.0)
    c.setStrokeColor(_WELD_LINE)
    c.setLineWidth(1.6)
    c.line(*plan.weld_run_plan[0], *plan.weld_run_plan[1])
    c.setFillColor(_TEXT)
    c.setFont("Helvetica", 8)
    c.drawString(plan.base_plan[0][0] + 4, plan.base_plan[0][1] + 4, "BASE")
    c.drawString(plan.web_plan[0][0] + 4, plan.web_plan[0][1] - 10, "WEB")
    c.drawString(plan.weld_band_plan[3][0] + 4, plan.weld_band_plan[3][1] + 2, "WELD BAND")

    # CALLOUT and measured geometry
    y = 250
    c.setFillColor(_TEXT)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(42, y, "WELD CALLOUT")
    y -= 15
    if include_callout:
        y = _text_block(c, 42, y, (callout_override or plan.callout,), size=9.5, color=_TEXT)
    else:
        y = _text_block(c, 42, y, ("WELD CALLOUT NOT RECORDED",), size=9.5, color=_TEXT)
    y -= 4
    c.setFillColor(_MUTED)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(42, y, "MEASURED FROM THE GENERATED SOLID")
    y -= 12
    y = _text_block(c, 42, y, plan.geometry_lines, size=8.0, leading=10.5, color=_TEXT)

    # REVIEW PROVENANCE and CAPTURED SOURCE
    c.setFillColor(_MUTED)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(42, 112, "REVIEW AND SOURCE")
    _text_block(c, 42, 100, plan.provenance_lines, size=7.1, leading=9.2, color=_TEXT)

    c.setFillColor(_MUTED)
    c.setFont("Helvetica", 7.0)
    c.drawString(42, 26, "Synthetic welded-joint geometry proof. No A006 decision. "
                         "Engineering approval and fabrication readiness are FALSE.")
    c.showPage()
    c.save()
    return out


def generate_welded_connection_drawing_pdf(
    geometry: WeldedConnectionGeometry, path: str | Path,
) -> Path:
    """Build the plan from the actual geometry and render the verified drawing."""
    plan = build_welded_drawing_plan(geometry)
    return _render_welded_drawing(plan, path)


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _stream_points(stream: str) -> tuple[tuple[float, float], ...]:
    return tuple(
        (float(x), float(y))
        for x, y, _op in re.findall(r"(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?) ([ml])\b", stream)
    )


def _contains_point(points: tuple[tuple[float, float], ...], expected: tuple[float, float],
                    tolerance: float = WELDED_DRAWING_TOLERANCE_PT) -> bool:
    return any(abs(x - expected[0]) <= tolerance and abs(y - expected[1]) <= tolerance
               for x, y in points)


def verify_welded_connection_drawing(
    path: str | Path, geometry: WeldedConnectionGeometry,
) -> WeldedDrawingVerification:
    """Re-derive the plan from the geometry and read the PDF back. Raises on any mismatch."""
    if not isinstance(geometry, WeldedConnectionGeometry):
        raise DrawingValidationError(
            f"geometry must be a WeldedConnectionGeometry (got {type(geometry).__name__}).")
    plan = build_welded_drawing_plan(geometry)
    reader = PdfReader(str(path))
    if len(reader.pages) != 1:
        raise DrawingValidationError(
            f"the welded drawing must be one page (got {len(reader.pages)}); the verification "
            "does not guess which page is the weld drawing.")
    page = reader.pages[0]
    text = _normalise(page.extract_text() or "")
    checks: list[str] = []

    for expected in (plan.callout, *plan.geometry_lines, *plan.provenance_lines):
        if _normalise(expected) not in text:
            raise DrawingValidationError(
                f"the drawing does not state the reviewed/measured value {expected!r}; the "
                "callout and geometry must agree with the generated joint.")
        checks.append(f"text: {expected[:80]}")

    for required in ("SYNTHETIC WELDED T-JOINT", "NOT an A006 decision",
                     "Not engineering approval", "Not fabrication ready"):
        if _normalise(required) not in text:
            raise DrawingValidationError(
                f"the drawing is missing its boundary statement {required!r}; a synthetic "
                "geometry proof is not a release.")
        checks.append(f"boundary: {required}")

    try:
        stream = page.get_contents().get_data().decode("latin-1")
    except Exception as error:  # noqa: BLE001 — an unreadable stream is a verification failure
        raise DrawingValidationError(
            f"the drawing's vector content could not be read ({error}); the actual geometry "
            "cannot be verified.") from error
    points = _stream_points(stream)
    expected_points = (
        tuple(plan.weld_elevation)
        + tuple(plan.weld_band_plan)
        + tuple(plan.weld_run_plan)
    )
    for expected in expected_points:
        if not _contains_point(points, expected):
            raise DrawingValidationError(
                f"the drawing's vector geometry is missing the expected weld point "
                f"({expected[0]:.2f}, {expected[1]:.2f}); the drawn geometry does not match "
                "the generated weld.")
        checks.append(f"vector: ({expected[0]:.2f}, {expected[1]:.2f})")

    # The plan itself must map back to the measured solid; this is the geometry-to-drawing
    # bridge, not a second source of coordinates.
    weld_bbox = geometry.weld_bounding_box_mm
    drawn_height = abs(plan.weld_elevation[1][1] - plan.weld_elevation[0][1])
    expected_height = plan.elevation_scale * (weld_bbox[5] - weld_bbox[4])
    if abs(drawn_height - expected_height) > WELDED_DRAWING_TOLERANCE_PT:
        raise DrawingValidationError(
            "the elevation plan's weld height does not match the solid's measured Z extent.")
    checks.append("plan: elevation weld height matches the solid")
    if abs(plan.plan_scale * (weld_bbox[1] - weld_bbox[0])) <= 0:
        raise DrawingValidationError(
            "the plan's weld run has zero drawn length; the drawing cannot show the run.")
    checks.append("plan: weld run has a positive drawn length")

    return WeldedDrawingVerification(verified=True, checks=tuple(checks), text=text)
