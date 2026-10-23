"""M64 — DRAWING AND VERIFICATION FOR THE WELDED SHS-TO-PFC TEE.

WHAT THIS DRAWS
===============
One A4-landscape sheet for the actual SHS/PFC solids and the one reviewed fillet weld:

  * ELEVATION (looking along the weld run) — the true HLR-visible outlines of the two
    placed sections and the weld triangle, with the member marks/sections;
  * PLAN (looking across one leg) — the same solids and the weld band over the run;
  * CALLOUT — FILLET, size, LEG/THROAT basis, 45°, run length, root line and leg
    directions, all from the reviewed specification;
  * MEASURED evidence — run length, leg, throat, weld bounding box and volume, and the
    measured distances to both members;
  * the explicit boundary: reviewed geometry, NOT engineering approval and NOT
    fabrication readiness.

SOURCE BOUNDARY
===============
The captured "SHS to PFC" descriptor is evidence that the topology occurs; it is NOT a
weld definition. The drawing prints the reviewed values, and the captured descriptor is
shown only as an advisory audit line when present.

VERIFICATION READS THE PDF
==========================
`verify_welded_shs_pfc_drawing()` re-derives the expected projected geometry from the
ACTUAL placed solids and weld solid, then checks:
  * the callout and every measured text value are present;
  * the PDF's own content stream contains the mapped projected vertices of the weld
    triangle/band AND sampled visible outline vertices of BOTH placed members.
A missing/altered callout or altered vector geometry therefore fails.
"""
from __future__ import annotations

import dataclasses
import math
import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

from app.cad_engine.solid_projection import ProjectionView, project_solids
from app.cad_engine.welded_shs_pfc import WeldedShsPfcGeometry

__all__ = [
    "WELDED_SHS_PFC_DRAWING_TOLERANCE_PT",
    "WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION",
    "WeldedShsPfcDrawingPlan",
    "WeldedShsPfcDrawingVerification",
    "build_welded_shs_pfc_drawing_plan",
    "generate_welded_shs_pfc_drawing_pdf",
    "verify_welded_shs_pfc_drawing",
]

WELDED_SHS_PFC_DRAWING_TOLERANCE_PT = 0.02
WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION = "m64-welded-shs-pfc-drawing-1"

_PAGE = landscape(A4)
_ELEV_VIEW = ProjectionView(
    direction=(0.0, 0.0, -1.0), x_axis=(0.0, 1.0, 0.0), label="ELEVATION")
_PLAN_VIEW = ProjectionView(
    direction=(0.0, -1.0, 0.0), x_axis=(0.0, 0.0, 1.0), label="PLAN")


def _fmt(value: float) -> str:
    return f"{value:g}"


@dataclasses.dataclass(frozen=True)
class _ViewLayout:
    region: tuple[float, float, float, float]  # x0, y0, x1, y1 in points
    scale: float
    origin: tuple[float, float]

    def page_point(self, point: tuple[float, float]) -> tuple[float, float]:
        x0, y0, _x1, _y1 = self.region
        return (
            x0 + (point[0] - self.origin[0]) * self.scale,
            y0 + (point[1] - self.origin[1]) * self.scale,
        )


def _layout_for_points(points, region) -> _ViewLayout:
    x0, y0, x1, y1 = region
    margin = 10.0
    width = max(1e-9, x1 - x0 - 2 * margin)
    height = max(1e-9, y1 - y0 - 2 * margin)
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    span_x = max(max(xs) - min(xs), 1e-9)
    span_y = max(max(ys) - min(ys), 1e-9)
    scale = min(width / span_x, height / span_y)
    return _ViewLayout(region=region, scale=scale, origin=(min(xs), min(ys)))


@dataclasses.dataclass(frozen=True)
class WeldedShsPfcDrawingPlan:
    elevation: _ViewLayout
    plan: _ViewLayout
    text_lines: tuple[str, ...]
    weld_elevation_points: tuple[tuple[float, float], ...]
    weld_plan_points: tuple[tuple[float, float], ...]
    member_points: dict[str, tuple[tuple[float, float], ...]]
    member_drawings: tuple[tuple[str, Any], ...] = ()
    weld_elevation_drawing: Any = None
    weld_plan_drawing: Any = None
    verifier_version: str = WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION


@dataclasses.dataclass(frozen=True)
class WeldedShsPfcDrawingVerification:
    verified: bool
    checks: tuple[str, ...]
    failures: tuple[str, ...]
    verifier_version: str = WELDED_SHS_PFC_DRAWING_VERIFIER_VERSION


def build_welded_shs_pfc_drawing_plan(
    geometry: WeldedShsPfcGeometry,
) -> WeldedShsPfcDrawingPlan:
    """The deterministic drawing plan from the ACTUAL solids and weld."""
    shs = geometry.shs_member.geometry.solid
    pfc = geometry.pfc_member.geometry.solid
    weld = geometry.weld_solid
    # Project each solid independently so every drawn edge belongs to a known body and
    # the verifier can tie its sampled vertices back to that body.
    elevation_parts = (
        ("SHS", project_solids((shs,), _ELEV_VIEW)),
        ("PFC", project_solids((pfc,), _ELEV_VIEW)),
        ("WELD", project_solids((weld,), _ELEV_VIEW)),
    )
    plan_parts = (
        ("SHS", project_solids((shs,), _PLAN_VIEW)),
        ("PFC", project_solids((pfc,), _PLAN_VIEW)),
        ("WELD", project_solids((weld,), _PLAN_VIEW)),
    )
    # Use the union bounds for one common layout scale in each view.
    elev_points = [p for _, d in elevation_parts for e in d.visible_edges for p in e.points]
    plan_points = [p for _, d in plan_parts for e in d.visible_edges for p in e.points]
    elev_layout = _layout_for_points(elev_points, (16.0, 330.0, 430.0, 570.0))
    plan_layout = _layout_for_points(plan_points, (16.0, 90.0, 430.0, 300.0))
    member_drawings = tuple(
        (label, drawing) for label, drawing in elevation_parts if label != "WELD")
    weld_elevation_drawing = elevation_parts[2][1]
    weld_plan_drawing = plan_parts[2][1]

    spec = geometry.specification
    lines = [
        f"WELDED SHS-PFC TEE — {spec.connection_id or 'UNIDENTIFIED'}",
        f"SHS: {spec.shs_member_mark}  {geometry.shs_member.geometry.section_name}",
        f"PFC: {spec.pfc_member_mark}  {geometry.pfc_member.geometry.section_name}",
        f"WELD: {spec.weld_type} {_fmt(spec.weld_size_mm)} mm "
        f"{spec.size_basis}, {_fmt(spec.fillet_angle_deg)}°",
        f"RUN: {_fmt(geometry.run_length_mm)} mm",
        f"LEG: {_fmt(geometry.weld_leg_mm)} mm   THROAT: {_fmt(geometry.weld_throat_mm)} mm",
        f"ROOT START: {tuple(_fmt(v) for v in geometry.root_start_mm)}",
        f"ROOT END: {tuple(_fmt(v) for v in geometry.root_end_mm)}",
        f"PROJECT FRAME: project coordinates (mm / degrees)",
        f"MEASURED: bbox {tuple(_fmt(v) for v in geometry.weld_bbox_mm)}",
        f"VOLUME: {_fmt(geometry.weld_volume_mm3)} mm³",
        f"DISTANCE SHS: {_fmt(geometry.shs_distance_mm)} mm   "
        f"PFC: {_fmt(geometry.pfc_distance_mm)} mm",
        "REVIEWED GEOMETRY — NOT ENGINEERING APPROVAL / NOT FABRICATION READY",
    ]
    if spec.captured_weld_descriptor:
        lines.append(
            f"CAPTURED DESCRIPTOR (audit only, never a reviewed value): "
            f"{spec.captured_weld_descriptor}")
    if spec.source_document_id is not None or spec.source_page is not None:
        lines.append(
            f"SOURCE: {spec.source_document_id or 'not stated'} "
            f"page {spec.source_page if spec.source_page is not None else 'not stated'}")

    weld_elevation_points = tuple(
        point for edge in weld_elevation_drawing.visible_edges for point in edge.points)
    weld_plan_points = tuple(
        point for edge in weld_plan_drawing.visible_edges for point in edge.points)
    # Sample member outline vertices so verification is not text-only.
    member_points: dict[str, tuple[tuple[float, float], ...]] = {}
    for label, drawing in member_drawings:
        points = tuple(
            point for edge in drawing.visible_edges for point in edge.points)
        step = max(1, len(points) // 12)
        member_points[label] = points[::step][:12]
    return WeldedShsPfcDrawingPlan(
        elevation=elev_layout,
        plan=plan_layout,
        text_lines=tuple(lines),
        weld_elevation_points=weld_elevation_points,
        weld_plan_points=weld_plan_points,
        member_points=member_points,
        member_drawings=member_drawings,
        weld_elevation_drawing=weld_elevation_drawing,
        weld_plan_drawing=weld_plan_drawing,
    )


def _draw_projected(c: canvas.Canvas, layout: _ViewLayout, drawing, *,
                    color, width: float) -> None:
    c.setStrokeColor(color)
    c.setLineWidth(width)
    for edge in drawing.visible_edges:
        points = [layout.page_point(point) for point in edge.points]
        if len(points) < 2:
            continue
        path = c.beginPath()
        path.moveTo(*points[0])
        for point in points[1:]:
            path.lineTo(*point)
        c.drawPath(path, stroke=1, fill=0)


def _draw_weld(c: canvas.Canvas, layout: _ViewLayout, drawing) -> None:
    _draw_projected(
        c, layout, drawing, color=HexColor("#9c2626"), width=1.4)


def generate_welded_shs_pfc_drawing_pdf(
    geometry: WeldedShsPfcGeometry, output_path: str | Path,
) -> Path:
    """Render the reviewed SHS/PFC geometry and weld to one A4 landscape PDF."""
    plan = build_welded_shs_pfc_drawing_plan(geometry)
    buffer = __import__("io").BytesIO()
    c = canvas.Canvas(buffer, pagesize=_PAGE, invariant=1)
    width, height = _PAGE
    c.setLineWidth(1)
    c.rect(12, 12, width - 24, height - 24, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(20, height - 30, plan.text_lines[0])

    c.setFont("Helvetica-Bold", 10)
    c.drawString(16, 578, "ELEVATION (ALONG WELD RUN)")
    for _label, drawing in plan.member_drawings:
        _draw_projected(
            c, plan.elevation, drawing, color=HexColor("#22303c"), width=0.7)
    _draw_weld(c, plan.elevation, plan.weld_elevation_drawing)

    c.setFont("Helvetica-Bold", 10)
    c.drawString(16, 308, "PLAN (ACROSS WELD)")
    for label, drawing in plan.member_drawings:
        # The plan uses the same member solids; re-project in the plan view.
        plan_drawing = project_solids(
            ((geometry.shs_member.geometry.solid if label == "SHS"
              else geometry.pfc_member.geometry.solid),), _PLAN_VIEW)
        _draw_projected(
            c, plan.plan, plan_drawing, color=HexColor("#22303c"), width=0.7)
    _draw_weld(c, plan.plan, plan.weld_plan_drawing)

    c.setFont("Helvetica", 8.5)
    y = 560
    for line in plan.text_lines[1:]:
        c.drawString(450, y, line)
        y -= 12
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawString(20, 20, "HLR outlines of the ACTUAL placed solids; weld edges in red.")
    c.showPage()
    c.save()
    output_path = Path(output_path)
    output_path.write_bytes(buffer.getvalue())
    return output_path


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _stream_points(stream: str) -> tuple[tuple[float, float], ...]:
    """Only path move/line operators are coordinates; text and graphics state are not."""
    return tuple(
        (float(x), float(y))
        for x, y, _op in re.findall(
            r"(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?) ([ml])\b", stream)
    )


def _contains(points, expected, tolerance: float) -> bool:
    return any(
        abs(point[0] - expected[0]) <= tolerance
        and abs(point[1] - expected[1]) <= tolerance
        for point in points
    )


def verify_welded_shs_pfc_drawing(
    path: str | Path, geometry: WeldedShsPfcGeometry,
) -> WeldedShsPfcDrawingVerification:
    """Verify the actual PDF against the actual solids/weld, text and vector points."""
    path = Path(path)
    checks: list[str] = []
    failures: list[str] = []
    try:
        reader = PdfReader(path)
        text = _normalise(" ".join(page.extract_text() or "" for page in reader.pages))
        stream = "\n".join(
            page.get_contents().get_data().decode("latin-1", errors="replace")
            for page in reader.pages if page.get_contents() is not None
        )
    except Exception as error:  # noqa: BLE001
        return WeldedShsPfcDrawingVerification(
            verified=False, checks=(), failures=(f"the PDF could not be read: {error}",))

    plan = build_welded_shs_pfc_drawing_plan(geometry)
    missing_text = [line for line in plan.text_lines if _normalise(line) not in text]
    if missing_text:
        failures.append(f"missing drawing text: {missing_text}")
    else:
        checks.append(f"all {len(plan.text_lines)} reviewed/measured text lines are present")

    points = _stream_points(stream)
    # Weld vertices are the strongest tie to the actual generated weld.
    weld_expected = [
        plan.elevation.page_point(point) for point in plan.weld_elevation_points
    ] + [plan.plan.page_point(point) for point in plan.weld_plan_points]
    missing_weld = [
        point for point in weld_expected
        if not _contains(points, point, WELDED_SHS_PFC_DRAWING_TOLERANCE_PT)
    ]
    if missing_weld:
        failures.append(
            f"{len(missing_weld)} projected weld vertex/vertices are absent from the PDF "
            "content stream")
    else:
        checks.append(
            f"all {len(weld_expected)} projected weld vertices are present in the vector "
            "content stream")

    for label, expected_points in plan.member_points.items():
        missing = [
            plan.elevation.page_point(point) for point in expected_points
            if not _contains(
                points, plan.elevation.page_point(point),
                WELDED_SHS_PFC_DRAWING_TOLERANCE_PT)
        ]
        if missing:
            failures.append(
                f"{len(missing)} projected {label} outline vertex/vertices are absent from "
                "the PDF content stream")
        else:
            checks.append(
                f"sampled {label} outline vertices are present at the projected positions")

    return WeldedShsPfcDrawingVerification(
        verified=not failures, checks=tuple(checks), failures=tuple(failures))
