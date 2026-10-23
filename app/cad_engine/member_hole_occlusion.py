"""VISIBILITY / OCCLUSION OF REVIEWED MEMBER-FACE HOLES IN THE ASSEMBLY.

The dedicated member-face view is a TRUE face-on projection along the selected face's
outward normal. Another placed assembly solid can still stand in front of that face and
hide some or all of a reviewed hole. This module answers that question against the
ACTUAL placed solids; it never changes the reviewed holes or infers an engineering
decision.

METHOD
======
For each hole, nine sample points are taken on the face:
  * the hole centre;
  * eight points around the hole circumference (0°, 45°, … 315°).
From each sample, a line segment is cast OUTWARD along the face normal, away from the
member, far enough to leave the assembly's own bounding volume. The segment is tested
against every other placed solid with Open CASCADE's `BRepExtrema_DistShapeShape`; a
zero distance means the ray meets that solid.

  * no blocked sample            -> VISIBLE
  * every sample blocked         -> FULLY_OCCLUDED
  * some but not all blocked     -> PARTIALLY_OCCLUDED

This is an explicit NINE-SAMPLE test, not a continuous area-coverage calculation. The
sample count and blocked count are reported, so a partial result is never presented as
a precise visible/hidden boundary. If an intersection cannot be evaluated, the
assessment is refused rather than assumed clear.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

import cadquery as cq
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from app.cad_engine.member_face_holes import MemberFaceHole
from app.cad_engine.member_geometry_consistency import PlacedFaceFrame
from app.cad_engine.member_hole_group import FACE_OUTER_HORIZONTAL, MemberHoleGroup
from app.cad_engine.rigid_transform import RigidTransform

__all__ = [
    "HOLE_VISIBLE",
    "HOLE_PARTIALLY_OCCLUDED",
    "HOLE_FULLY_OCCLUDED",
    "HOLE_VISIBILITY_STATUSES",
    "OCCLUSION_SAMPLE_COUNT",
    "OcclusionAssessmentError",
    "HoleVisibility",
    "assess_face_hole_occlusion",
]

HOLE_VISIBLE = "VISIBLE"
HOLE_PARTIALLY_OCCLUDED = "PARTIALLY_OCCLUDED"
HOLE_FULLY_OCCLUDED = "FULLY_OCCLUDED"
HOLE_VISIBILITY_STATUSES = (
    HOLE_VISIBLE, HOLE_PARTIALLY_OCCLUDED, HOLE_FULLY_OCCLUDED,
)

#: One centre + eight circumference samples. Reported on every result.
OCCLUSION_SAMPLE_COUNT = 9
_CIRCUMFERENCE_SAMPLES = 8
_TOUCH_TOLERANCE = 1e-6
_RAY_START_OFFSET_MM = 1e-4


class OcclusionAssessmentError(ValueError):
    """An occlusion test that cannot be evaluated reliably."""


@dataclasses.dataclass(frozen=True)
class HoleVisibility:
    """The occlusion state of one reviewed hole, with its own sample evidence."""
    face_x_mm: float
    face_y_mm: float
    status: str
    blocked_samples: int
    total_samples: int
    blocking_solids: int


def _shape_of(solid):
    if hasattr(solid, "wrapped"):
        return solid
    if hasattr(solid, "val"):
        return solid.val()
    raise OcclusionAssessmentError(
        f"an occluder is neither a CadQuery shape nor a Workplane "
        f"({type(solid).__name__})")


def _local_face_point(group: MemberHoleGroup, hole: MemberFaceHole):
    """The hole centre on the member's LOCAL outer face (assembly-independent)."""
    if group.face == FACE_OUTER_HORIZONTAL:
        return (hole.face_x_mm, 0.0, hole.face_y_mm)
    return (0.0, hole.face_x_mm, hole.face_y_mm)


def _ray_length(solids) -> float:
    if not solids:
        return 100.0
    bounds = [_shape_of(solid).BoundingBox() for solid in solids]
    x_min = min(box.xmin for box in bounds)
    x_max = max(box.xmax for box in bounds)
    y_min = min(box.ymin for box in bounds)
    y_max = max(box.ymax for box in bounds)
    z_min = min(box.zmin for box in bounds)
    z_max = max(box.zmax for box in bounds)
    diagonal = math.sqrt(
        (x_max - x_min) ** 2 + (y_max - y_min) ** 2 + (z_max - z_min) ** 2)
    return 2.0 * diagonal + 10.0


def _ray_blocking_solids(start, end, solids) -> set[int]:
    ray = cq.Edge.makeLine(tuple(start), tuple(end))
    blocking: set[int] = set()
    for index, solid in enumerate(solids):
        distance = BRepExtrema_DistShapeShape(ray.wrapped, _shape_of(solid).wrapped)
        try:
            distance.Perform()
        except Exception as error:  # noqa: BLE001 — unevaluable is a refusal
            raise OcclusionAssessmentError(
                f"a ray/solid distance could not be evaluated "
                f"({type(error).__name__}: {error}); the occlusion state is not "
                "assumed clear") from error
        if not distance.IsDone():
            raise OcclusionAssessmentError(
                "a ray/solid distance did not complete; the occlusion state is not "
                "assumed clear")
        if distance.Value() <= _TOUCH_TOLERANCE:
            blocking.add(index)
    return blocking


def assess_face_hole_occlusion(
    group: MemberHoleGroup,
    frame: PlacedFaceFrame,
    holes: tuple[MemberFaceHole, ...],
    transform: RigidTransform,
    occluder_solids=(),
) -> tuple[HoleVisibility, ...]:
    """Assess every reviewed hole against the OTHER placed assembly solids.

    `occluder_solids` are the solids in front of which the face may lie; the caller
    supplies every other placed solid (and may include the member itself — an outward
    ray from an outer face does not re-enter it). The returned tuple is sorted by the
    same `(face_x, face_y)` key as `holes`.
    """
    solids = tuple(occluder_solids)
    ray_length = _ray_length(solids)
    normal = frame.normal
    across = frame.across_axis
    along = frame.along_axis

    results: list[HoleVisibility] = []
    for hole in holes:
        centre = transform.forward_point(_local_face_point(group, hole))
        radius = hole.diameter_mm / 2.0
        samples = [centre]
        for index in range(_CIRCUMFERENCE_SAMPLES):
            angle = 2.0 * math.pi * index / _CIRCUMFERENCE_SAMPLES
            offset = (
                radius * math.cos(angle) * across[0]
                + radius * math.sin(angle) * along[0],
                radius * math.cos(angle) * across[1]
                + radius * math.sin(angle) * along[1],
                radius * math.cos(angle) * across[2]
                + radius * math.sin(angle) * along[2],
            )
            samples.append(tuple(centre[i] + offset[i] for i in range(3)))

        blocked = 0
        blocking_solids: set[int] = set()
        for sample in samples:
            start = tuple(
                sample[i] + normal[i] * _RAY_START_OFFSET_MM for i in range(3))
            end = tuple(
                sample[i] + normal[i] * (ray_length + _RAY_START_OFFSET_MM)
                for i in range(3))
            hit = _ray_blocking_solids(start, end, solids)
            if hit:
                blocked += 1
                blocking_solids.update(hit)

        if blocked == 0:
            status = HOLE_VISIBLE
        elif blocked >= OCCLUSION_SAMPLE_COUNT:
            status = HOLE_FULLY_OCCLUDED
        else:
            status = HOLE_PARTIALLY_OCCLUDED
        results.append(HoleVisibility(
            face_x_mm=hole.face_x_mm,
            face_y_mm=hole.face_y_mm,
            status=status,
            blocked_samples=blocked,
            total_samples=OCCLUSION_SAMPLE_COUNT,
            blocking_solids=len(blocking_solids),
        ))

    return tuple(sorted(results, key=lambda item: (item.face_x_mm, item.face_y_mm)))
