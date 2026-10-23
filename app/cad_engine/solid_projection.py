"""TRUE ORTHOGRAPHIC PROJECTION OF PLACED SOLIDS (HLR).

The connection elevation used to draw one axis-aligned bounding box per member. That
is not the member's outline: a rotated or non-rectangular solid projects to a different
shape inside the same box. This module projects the ACTUAL placed solids with Open
CASCADE's hidden-line-removal algorithm and returns the visible/hidden 2D edge sets.

WHAT THE LIBRARY PROVIDES (verified against the CAD stack, not assumed)
=======================================================================
  * `HLRBRep_Algo` + `HLRAlgo_Projector(gp_Ax2(...))` — a true orthographic projection
    with hidden-line classification (`VCompound`, `Rg1LineVCompound`, `OutLineVCompound`
    for visible; `HCompound`, `OutLineHCompound` for hidden).
  * The projected edges are expressed in the projector plane's own 2D coordinates.
  * Edges are discretised with `GCPnts_QuasiUniformDeflection` (the same facility
    CadQuery's SVG exporter uses).
  * `BRepLib.BuildCurves3d_s` is called before sampling, as CadQuery's exporter does, to
    make the HLR compounds safe to convert.

THE CONNECTION ELEVATION VIEW
=============================
`CONNECTION_ELEVATION_VIEW` fixes the camera on the −X side looking toward +X, with the
plane's horizontal axis along project +Z. The measured projected coordinates are therefore

    (plane_x, plane_y) = (project_z, project_y)

which is the established elevation convention (length horizontal, depth vertical).
The origin and uniform scale below are the layout contract shared with 7AG; they are
presentation only. Engineering values come from the placed solids.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

from OCP.BRepLib import BRepLib
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from cadquery.occ_impl.shapes import Shape, TOLERANCE

__all__ = [
    "CONNECTION_ELEVATION_VIEW",
    "CONNECTION_ELEVATION_ORIGIN_MM",
    "CONNECTION_ELEVATION_SCALE",
    "ProjectionError",
    "ProjectionView",
    "ProjectedEdge",
    "ProjectedDrawing",
    "project_solids",
    "assembly_projection_solids",
    "projected_drawing_evidence",
    "verify_projected_drawing",
    "ProjectedOutlineCheck",
    "ProjectedOutlineVerification",
]

DISCRETIZATION_TOLERANCE = 1e-3
#: The established connection-elevation layout (A3 landscape, mm / points).
CONNECTION_ELEVATION_ORIGIN_MM = (16.0, 246.0)
CONNECTION_ELEVATION_SCALE = 1 / 20


class ProjectionError(ValueError):
    """A projection that cannot be established from the placed solids."""


@dataclasses.dataclass(frozen=True)
class ProjectionView:
    """An orthographic camera: plane normal (camera side) and plane horizontal axis."""
    direction: tuple[float, float, float]
    x_axis: tuple[float, float, float]
    label: str


#: Camera on the -X side, looking toward +X; plane horizontal axis = project +Z.
#: Measured plane coordinates are (project_z, project_y).
CONNECTION_ELEVATION_VIEW = ProjectionView(
    direction=(-1.0, 0.0, 0.0),
    x_axis=(0.0, 0.0, 1.0),
    label="CONNECTION ELEVATION",
)


@dataclasses.dataclass(frozen=True)
class ProjectedEdge:
    """One discretised edge in the view plane's 2D coordinates (mm)."""
    points: tuple[tuple[float, float], ...]
    visible: bool


@dataclasses.dataclass(frozen=True)
class ProjectedDrawing:
    """The true projected visible/hidden edges of an assembly's placed solids."""
    view: ProjectionView
    edges: tuple[ProjectedEdge, ...]

    @property
    def visible_edges(self) -> tuple[ProjectedEdge, ...]:
        return tuple(edge for edge in self.edges if edge.visible)

    @property
    def hidden_edges(self) -> tuple[ProjectedEdge, ...]:
        return tuple(edge for edge in self.edges if not edge.visible)

    def _points(self) -> tuple[tuple[float, float], ...]:
        return tuple(point for edge in self.edges for point in edge.points)

    @property
    def x_min(self) -> float:
        return min(point[0] for point in self._points())

    @property
    def x_max(self) -> float:
        return max(point[0] for point in self._points())

    @property
    def y_min(self) -> float:
        return min(point[1] for point in self._points())

    @property
    def y_max(self) -> float:
        return max(point[1] for point in self._points())

    @property
    def x_extent_mm(self) -> float:
        return self.x_max - self.x_min

    @property
    def y_extent_mm(self) -> float:
        return self.y_max - self.y_min

    def to_page(self, point_2d: tuple[float, float],
                origin_mm: tuple[float, float] = CONNECTION_ELEVATION_ORIGIN_MM,
                scale: float = CONNECTION_ELEVATION_SCALE) -> tuple[float, float]:
        """Map a view-plane point to page mm with the documented elevation frame."""
        ox, oy = origin_mm
        return (ox + (point_2d[0] - self.x_min) * scale,
                oy + (point_2d[1] - self.y_min) * scale)


@dataclasses.dataclass(frozen=True)
class ProjectedOutlineCheck:
    code: str
    passed: bool
    detail: str


@dataclasses.dataclass(frozen=True)
class ProjectedOutlineVerification:
    status: str
    checks: tuple[ProjectedOutlineCheck, ...]
    drawing: ProjectedDrawing

    @property
    def failures(self) -> tuple[ProjectedOutlineCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


def _shape_of(solid):
    if hasattr(solid, "wrapped"):
        return solid
    if hasattr(solid, "val"):
        return solid.val()
    raise ProjectionError(
        f"a projected input is neither a CadQuery shape nor a Workplane "
        f"({type(solid).__name__})")


def assembly_projection_solids(assembly):
    """(solids, members) for an assembly: every placed member solid + the plate.

    Handles both reviewed assembly shapes (`members` for multi-member, `member_a`/
    `member_b` for two-member). This is the ONE collection rule shared by the drawing
    generator and 7AG's outline verification.
    """
    members = getattr(assembly, "members", None)
    if members is None:
        members = tuple(
            member for member in (
                getattr(assembly, "member_a", None),
                getattr(assembly, "member_b", None),
            ) if member is not None
        )
    else:
        members = tuple(members)
    solids = [member.geometry.solid for member in members]
    plate = getattr(getattr(assembly, "connection_geometry", None), "plate", None)
    if plate is not None:
        solids.append(plate)
    return tuple(solids), members


def _discretise(compound, visible: bool) -> tuple[ProjectedEdge, ...]:
    if compound is None or compound.IsNull():
        return ()
    BRepLib.BuildCurves3d_s(compound, TOLERANCE)
    edges: list[ProjectedEdge] = []
    for edge in Shape(compound).Edges():
        curve = edge._geomAdaptor()
        first = curve.FirstParameter()
        last = curve.LastParameter()
        discretised = GCPnts_QuasiUniformDeflection(
            curve, DISCRETIZATION_TOLERANCE, first, last)
        if not discretised.IsDone():
            raise ProjectionError(
                "an HLR-projected edge could not be discretised; the projection is "
                "refused rather than drawn from a partial edge")
        points = tuple(
            (float(discretised.Value(index + 1).X()),
             float(discretised.Value(index + 1).Y()))
            for index in range(discretised.NbPoints())
        )
        if len(points) < 2:
            continue
        edges.append(ProjectedEdge(points=points, visible=visible))
    return tuple(edges)


def project_solids(solids, view: ProjectionView) -> ProjectedDrawing:
    """Project the ACTUAL placed solids with hidden-line removal.

    Every supplied solid participates in the same HLR calculation, so hidden edges are
    those occluded by the assembly, not merely the back edges of one solid. An empty
    projection, a non-finite edge, or a zero-extent view is refused.
    """
    shapes = tuple(_shape_of(solid) for solid in solids)
    if not shapes:
        raise ProjectionError("no placed solids were supplied for projection")
    for shape in shapes:
        if shape.wrapped is None or shape.wrapped.IsNull():
            raise ProjectionError("a supplied placed solid is null; it is not projected")

    coordinate_system = gp_Ax2(
        gp_Pnt(), gp_Dir(*view.direction), gp_Dir(*view.x_axis))
    algorithm = HLRBRep_Algo()
    for shape in shapes:
        algorithm.Add(shape.wrapped)
    algorithm.Projector(HLRAlgo_Projector(coordinate_system))
    algorithm.Update()
    algorithm.Hide()
    shapes_out = HLRBRep_HLRToShape(algorithm)

    visible: list[ProjectedEdge] = []
    visible.extend(_discretise(shapes_out.VCompound(), True))
    visible.extend(_discretise(shapes_out.Rg1LineVCompound(), True))
    visible.extend(_discretise(shapes_out.OutLineVCompound(), True))
    hidden: list[ProjectedEdge] = []
    hidden.extend(_discretise(shapes_out.HCompound(), False))
    hidden.extend(_discretise(shapes_out.OutLineHCompound(), False))

    drawing = ProjectedDrawing(view=view, edges=tuple((*visible, *hidden)))
    if not drawing.edges:
        raise ProjectionError(
            "the projection produced no edges; the view is refused rather than drawn "
            "empty")
    if not drawing.visible_edges:
        raise ProjectionError(
            "the projection produced no VISIBLE edges; the view is refused rather than "
            "drawn as hidden-only geometry")
    for point in drawing._points():
        if not (math.isfinite(point[0]) and math.isfinite(point[1])):
            raise ProjectionError(
                "the projection contains a non-finite coordinate; it is refused")
    if drawing.x_extent_mm <= 0 or drawing.y_extent_mm <= 0:
        raise ProjectionError(
            f"the projection has a zero or negative extent "
            f"({drawing.x_extent_mm!r} × {drawing.y_extent_mm!r} mm); it is refused")
    return drawing


def projected_drawing_evidence(drawing: ProjectedDrawing) -> tuple[str, ...]:
    """The deterministic evidence lines printed on the sheet and checked by 7AG."""
    return (
        "ELEVATION: HLRBRep (PLACED SOLIDS)",
        f"ELEVATION EDGES: {len(drawing.visible_edges)} VISIBLE / "
        f"{len(drawing.hidden_edges)} HIDDEN",
        f"ELEVATION EXTENT: {drawing.x_extent_mm:g} × {drawing.y_extent_mm:g} mm",
    )


def verify_projected_drawing(drawing: ProjectedDrawing,
                             solids) -> ProjectedOutlineVerification:
    """Verify a projected drawing against the SAME source solids and a fresh projection.

    Checks (all measurable, none an approval):
      * the drawing is non-empty and has visible edges;
      * every projected point lies inside the source solids' projected extents;
      * the drawing's union extents equal the source solids' projected extents;
      * a fresh HLR pass over the same solids reproduces the same edge count and extents.
    """
    checks: list[ProjectedOutlineCheck] = []

    def add(code: str, passed: bool, detail: str) -> None:
        checks.append(ProjectedOutlineCheck(code, passed, detail))

    try:
        fresh = project_solids(solids, drawing.view)
    except ProjectionError as error:
        add("ELEVATION_PROJECTION_RECOMPUTED", False,
            f"the projection could not be recomputed from the placed solids: {error}")
        return ProjectedOutlineVerification("FAILED", tuple(checks), drawing)

    add("ELEVATION_PROJECTION_PRESENT", bool(drawing.visible_edges),
        f"{len(drawing.visible_edges)} visible edge(s), "
        f"{len(drawing.hidden_edges)} hidden edge(s)")

    solids_bounds = []
    for solid in solids:
        bounds = _shape_of(solid).BoundingBox()
        solids_bounds.append(bounds)
    x_min = min(bounds.zmin for bounds in solids_bounds)
    x_max = max(bounds.zmax for bounds in solids_bounds)
    y_min = min(bounds.ymin for bounds in solids_bounds)
    y_max = max(bounds.ymax for bounds in solids_bounds)
    outside = [
        point for point in drawing._points()
        if not (x_min - 1e-6 <= point[0] <= x_max + 1e-6
                and y_min - 1e-6 <= point[1] <= y_max + 1e-6)
    ]
    add("ELEVATION_PROJECTION_WITHIN_SOLIDS", not outside,
        "every projected point lies within the placed solids' projected extents"
        if not outside else
        f"{len(outside)} projected point(s) lie outside the source solids' extents")

    extents_match = (
        math.isclose(drawing.x_min, x_min, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(drawing.x_max, x_max, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(drawing.y_min, y_min, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(drawing.y_max, y_max, rel_tol=0.0, abs_tol=1e-6)
    )
    add("ELEVATION_PROJECTION_EXTENTS", extents_match,
        f"projection extent ({drawing.x_min:g}, {drawing.y_min:g})–"
        f"({drawing.x_max:g}, {drawing.y_max:g}) mm vs source solids "
        f"({x_min:g}, {y_min:g})–({x_max:g}, {y_max:g}) mm")

    same_counts = (
        len(fresh.visible_edges) == len(drawing.visible_edges)
        and len(fresh.hidden_edges) == len(drawing.hidden_edges)
        and math.isclose(fresh.x_min, drawing.x_min, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(fresh.x_max, drawing.x_max, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(fresh.y_min, drawing.y_min, rel_tol=0.0, abs_tol=1e-6)
        and math.isclose(fresh.y_max, drawing.y_max, rel_tol=0.0, abs_tol=1e-6)
    )
    add("ELEVATION_PROJECTION_RECOMPUTED", same_counts,
        f"fresh projection: {len(fresh.visible_edges)} visible / "
        f"{len(fresh.hidden_edges)} hidden; drawing: "
        f"{len(drawing.visible_edges)} visible / {len(drawing.hidden_edges)} hidden")

    status = "VERIFIED" if all(check.passed for check in checks) else "FAILED"
    return ProjectedOutlineVerification(status, tuple(checks), drawing)
