"""ASSEMBLY PROJECTION OF REVIEWED EA MEMBER-FACE HOLES.

The reviewed member-hole group is cut ONCE into the member's LOCAL solid before
placement (`generate_geometry()`), and that same cut solid is what the assembly
carries. This module projects the holes of that PLACED solid into the member face's
own 2D view for the connection/assembly drawing.

WHAT IT READS
=============
Nothing is rebuilt and no coordinate is typed in. The projection is measured from:

  * `PlacedMember.geometry.solid`         — the placed, already-cut project-space solid;
  * `PlacedMember.placement`              — the explicit rigid transform that produced it;
  * `PlacedMember.geometry.member_hole_group`
                                          — the reviewed group the solid was cut from;
  * `PlacedMember.geometry.member_face_result`
                                          — the SAME local cut result the component detail used.

The placed member's selected outer face is located by the TRANSFORMED outward normal
(any rigid rotation is supported); its measured centres are inverse-mapped through the
SAME `RigidTransform` that placed the solid and compared with the reviewed centres in the
local face frame. The same `verify_member_hole_consistency()` check used by the dispatch
must say VERIFIED.

FAIL-CLOSED RULES
=================
  * No group                     -> no projection (None); existing drawings are unchanged.
  * Group/geometry disagreement  -> refuse; no detail and no projection.
  * Invalid/non-rigid transform  -> refuse; the transform is never approximated.
  * Selected face not visible    -> refuse. The face must be the ONE placed face with the
    transformed outward normal and the transformed face plane. Zero or multiple candidates
    (edge-on/absent/ambiguous) are reported precisely; no guessed holes are drawn.
  * Count/diameter/centre mismatch -> refuse. A projection that disagrees with the
    reviewed group is never drawn.

VISIBILITY
==========
The projection is a TRUE FACE-ON orthographic view along the selected face's measured
outward normal, whose 2D basis is the transformed across/along axes. The face is
therefore visible in the selected member-face view. Separately, the projection reports
whether the face is visible in the EXISTING CONNECTION ELEVATION (whose viewing axis is
project X): `FACE_ON` there would show true circles, `EDGE_ON` shows a line, and
`OBLIQUE` would show ellipses. The connection elevation is never given manufactured
circles; the dedicated face view carries the true projection.

THE FACE VIEW CONTRACT
======================
The connection sheet reserves one measured free area for a member face view. The origin,
uniform scale and region below are the contract between the drawing generator (which draws
the view) and 7AG (which verifies the drawn vector circles against the same projected
coordinates). They are layout facts only; the engineering values always come from the
placed solid and the reviewed group.
"""
from __future__ import annotations

import dataclasses
import math

from app.cad_engine.member_face_holes import MemberFaceHole, MemberFaceHoleResult
from app.cad_engine.member_geometry_consistency import (
    CONSISTENCY_VERIFIED,
    MemberHoleFaceSelectionError,
    measure_placed_face,
    verify_member_hole_consistency,
)
from app.cad_engine.member_hole_group import (
    DATUM_START,
    FACE_OUTER_HORIZONTAL,
    FACE_OUTER_VERTICAL,
    MemberHoleGroup,
)
from app.cad_engine.member_hole_occlusion import (
    HoleVisibility,
    OcclusionAssessmentError,
    assess_face_hole_occlusion,
)
from app.cad_engine.rigid_transform import (
    RigidTransformError,
    rigid_transform_from_placement,
)

__all__ = [
    "MEMBER_FACE_VIEW_ORIGIN_MM",
    "MEMBER_FACE_VIEW_SCALE",
    "MEMBER_FACE_VIEW_REGION_MM",
    "MEMBER_FACE_VIEW_INFO_ORIGIN_MM",
    "MAXIMUM_ASSEMBLY_FACE_PROJECTIONS",
    "VISIBILITY_FACE_ON",
    "VISIBILITY_EDGE_ON",
    "VISIBILITY_OBLIQUE",
    "FACE_VIEW_VISIBILITY",
    "connection_elevation_visibility",
    "MemberFaceProjectionError",
    "MemberFaceProjection",
    "project_placed_member_face_holes",
    "assembly_member_hole_projections",
]

#: The dedicated member-face view looks along the measured outward normal: the selected
#: face is FACE_ON by construction. The connection elevation's own visibility is reported
#: separately and never used to manufacture circles.
VISIBILITY_FACE_ON = "FACE_ON"
VISIBILITY_EDGE_ON = "EDGE_ON"
VISIBILITY_OBLIQUE = "OBLIQUE"
FACE_VIEW_VISIBILITY = VISIBILITY_FACE_ON

#: Page-space origin (bottom-left of the face rectangle) and the one uniform scale of the
#: assembly member-face view. The reserved region is the free area between the connection
#: detail (left), the title block (right), the notes/source list (above) and the sheet's
#: content margin. A face that does not fit at this documented scale is REFUSED rather than
#: clipped or drawn at an undocumented scale.
MEMBER_FACE_VIEW_ORIGIN_MM = (145.0, 40.0)
MEMBER_FACE_VIEW_SCALE = 0.5
MEMBER_FACE_VIEW_REGION_MM = (133.0, 22.0, 262.0, 137.0)
#: The summary block sits to the right of the face, below the view title.
MEMBER_FACE_VIEW_INFO_ORIGIN_MM = (204.0, 125.0)

#: The sheet's reserved area holds ONE reviewed member-face group. More than one is refused
#: rather than silently choosing or overlapping them.
MAXIMUM_ASSEMBLY_FACE_PROJECTIONS = 1

_TOLERANCE_MM = 1e-6
_TOLERANCE_DIRECTION = 1e-6


def connection_elevation_visibility(
    normal: tuple[float, float, float],
) -> str:
    """How the selected face appears in the EXISTING connection elevation.

    That elevation projects project Z horizontally and project Y vertically, so its
    viewing axis is project X. A face whose outward normal is parallel to X is FACE_ON
    (true circles), perpendicular is EDGE_ON (a line), and anything else is OBLIQUE
    (ellipses — never drawn as circles).
    """
    axial = abs(float(normal[0]))
    if axial >= 1.0 - _TOLERANCE_DIRECTION:
        return VISIBILITY_FACE_ON
    if axial <= _TOLERANCE_DIRECTION:
        return VISIBILITY_EDGE_ON
    return VISIBILITY_OBLIQUE


class MemberFaceProjectionError(ValueError):
    """A reviewed member-face group that cannot be projected from the placed member."""


@dataclasses.dataclass(frozen=True)
class MemberFaceProjection:
    """One reviewed member-face group projected from the PLACED member solid.

    `holes` are measured in the face's own frame: `face_x_mm` across the leg,
    `face_y_mm` along the member (from the physical START end, already datum-mapped).
    """
    member_mark: str
    face: str
    datum_end: str
    face_normal: tuple[float, float, float]
    width_mm: float
    length_mm: float
    thickness_mm: float
    holes: tuple[MemberFaceHole, ...]
    placement_mm: tuple[float, float, float]
    placement_rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
    #: The transformed in-plane basis, in assembly coordinates. The face view draws the
    #: local (across, along) coordinates; these axes are the evidence those coordinates
    #: come from the transformed face.
    face_across_axis: tuple[float, float, float] = (1.0, 0.0, 0.0)
    face_along_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    face_view_visibility: str = FACE_VIEW_VISIBILITY
    connection_elevation_visibility: str = VISIBILITY_EDGE_ON
    #: One record per hole, sorted with `holes`; measured against the OTHER placed
    #: assembly solids along the transformed outward normal. Empty when no occlusion
    #: assessment was supplied.
    hole_visibility: tuple[HoleVisibility, ...] = ()
    provenance: str = ""
    source_citation: str = ""
    consistency_status: str = CONSISTENCY_VERIFIED


def _expected_holes(group: MemberHoleGroup) -> tuple[MemberFaceHole, ...]:
    expected = []
    for along, across in group.centres:
        face_y = along if group.datum_end == DATUM_START else group.length_mm - along
        expected.append(MemberFaceHole(
            face_x_mm=round(float(across), 6),
            face_y_mm=round(float(face_y), 6),
            diameter_mm=round(float(group.diameter_mm), 6),
        ))
    return tuple(sorted(expected, key=lambda hole: (hole.face_x_mm, hole.face_y_mm)))


def _same_holes(left: tuple[MemberFaceHole, ...],
                right: tuple[MemberFaceHole, ...]) -> bool:
    if len(left) != len(right):
        return False
    return all(
        math.isclose(a.face_x_mm, b.face_x_mm, rel_tol=0.0, abs_tol=_TOLERANCE_MM)
        and math.isclose(a.face_y_mm, b.face_y_mm, rel_tol=0.0, abs_tol=_TOLERANCE_MM)
        and math.isclose(a.diameter_mm, b.diameter_mm, rel_tol=0.0, abs_tol=_TOLERANCE_MM)
        for a, b in zip(left, right)
    )


def project_placed_member_face_holes(
    placed_member, *, occluder_solids=(),
) -> MemberFaceProjection | None:
    """Project one PlacedMember's reviewed face holes, or None when it carries no group.

    `occluder_solids` are the OTHER placed assembly solids; each hole is assessed against
    them along the transformed outward normal. Supplying none means the face view is
    projected with no assembly occlusion evidence (all holes remain VISIBLE by the
    nine-sample rule, with an empty occluder set).

    Every precondition fails closed with `MemberFaceProjectionError`; no value is adjusted.
    """
    geometry = getattr(placed_member, "geometry", None)
    group = getattr(geometry, "member_hole_group", None)
    if group is None:
        return None
    if not isinstance(group, MemberHoleGroup):
        raise MemberFaceProjectionError(
            "the assembly member's member_hole_group is not a MemberHoleGroup "
            f"(got {type(group).__name__}); an arbitrary mapping is never projected")

    validated = getattr(placed_member, "validated_member", None)
    placement = getattr(placed_member, "placement", None)
    local_result = getattr(geometry, "member_face_result", None)
    if validated is None or placement is None or local_result is None:
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the reviewed member-hole group was not applied "
            "to the placed assembly member (validated member, placement or local cut result "
            "is absent); the assembly projection is never rebuilt independently")
    if not isinstance(local_result, MemberFaceHoleResult):
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the carried local cut result is not a "
            f"MemberFaceHoleResult (got {type(local_result).__name__})")
    if getattr(geometry, "member_hole_group", None) != group:
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the assembly member carries a different reviewed "
            "member-hole group; no projection is drawn")

    try:
        transform = rigid_transform_from_placement(placement)
    except RigidTransformError as error:
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the placement transform is invalid or not "
            f"rigid: {error}; no projection is drawn") from error

    consistency = verify_member_hole_consistency(placed_member, group, local_result)
    if consistency.status != CONSISTENCY_VERIFIED:
        detail = "; ".join(
            f"{finding.code}: {finding.detail}" for finding in consistency.findings)
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: assembly/detail consistency is "
            f"{consistency.status}: {detail}; no projection is drawn")

    try:
        measurement = measure_placed_face(geometry, group, transform)
        frame = measurement.frame
        measured = measurement.holes
    except MemberHoleFaceSelectionError as error:
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the reviewed face is not visible/measurable "
            f"under the declared rigid transform: {error}") from error

    expected = _expected_holes(group)
    if not _same_holes(measured, expected):
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the placed face carries {measured!r}, which does "
            f"not match the reviewed centres {expected!r} after the inverse rigid transform; "
            "no projection is drawn")

    face = FACE_OUTER_HORIZONTAL if group.face == FACE_OUTER_HORIZONTAL else \
        FACE_OUTER_VERTICAL

    width_mm, length_mm, thickness_mm = (
        float(value) for value in local_result.face_dimensions_mm)

    # A rigid transform preserves the face's AREA. An axis-aligned bounding box of a
    # rotated face does not, so area is the rotation-safe check that the selected face is
    # the same face the local cut result measured. The face's measured area EXCLUDES its
    # hole voids, so those measured circle areas are added back before comparing with the
    # full leg face.
    expected_area = width_mm * length_mm
    hole_void_area = sum(
        math.pi * (hole.diameter_mm / 2.0) ** 2 for hole in measured)
    measured_area = float(frame.face.Area()) + hole_void_area
    if not math.isclose(measured_area, expected_area, rel_tol=0.0, abs_tol=1e-3):
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the placed face measures area "
            f"{measured_area:g} mm² (face {float(frame.face.Area()):g} + {len(measured)} "
            f"hole void(s) {hole_void_area:g}), not the local cut result's "
            f"{expected_area:g} mm² ({width_mm:g} × {length_mm:g} mm); the placed "
            "geometry is not the same face the reviewed group was cut into")

    try:
        hole_visibility = assess_face_hole_occlusion(
            group, frame, measured, transform, occluder_solids)
    except OcclusionAssessmentError as error:
        raise MemberFaceProjectionError(
            f"member {group.member_mark!r}: the hole visibility could not be assessed "
            f"against the placed assembly solids: {error}; no projection is drawn") from error

    return MemberFaceProjection(
        member_mark=str(group.member_mark),
        face=face,
        datum_end=str(group.datum_end),
        face_normal=frame.normal,
        width_mm=width_mm,
        length_mm=length_mm,
        thickness_mm=thickness_mm,
        holes=measured,
        placement_mm=transform.translation_mm,
        placement_rotation_deg=transform.rotation_deg,
        face_across_axis=frame.across_axis,
        face_along_axis=frame.along_axis,
        face_view_visibility=FACE_VIEW_VISIBILITY,
        connection_elevation_visibility=connection_elevation_visibility(frame.normal),
        hole_visibility=hole_visibility,
        provenance=str(group.provenance),
        source_citation=str(group.source_citation),
        consistency_status=consistency.status,
    )


def assembly_member_hole_projections(
    assembly, *, extra_occluder_solids=(),
) -> tuple[MemberFaceProjection, ...]:
    """Every reviewed member-face projection the assembly carries, in member order.

    Handles both reviewed assembly shapes (`members` for multi-member, `member_a`/
    `member_b` for two-member). A member with no reviewed group contributes nothing.

    `extra_occluder_solids` are ADDITIONAL placed solids used ONLY for the hole-visibility
    assessment (e.g. a synthetic occluder in a controlled test). They are not added to the
    assembly, never appear in the title block/elevation and never become reviewed members.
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

    # Occlusion is assessed against the OTHER placed member solids and the generated
    # connection plate. The selected member's own solid is excluded: the projected face
    # is an outer face and the outward ray leaves it.
    plate = getattr(getattr(assembly, "connection_geometry", None), "plate", None)
    all_solids = [member.geometry.solid for member in members]
    if plate is not None:
        all_solids.append(plate)
    all_solids.extend(extra_occluder_solids)

    projections: list[MemberFaceProjection] = []
    for member in members:
        occluders = tuple(
            solid for solid in all_solids if solid is not member.geometry.solid)
        projection = project_placed_member_face_holes(
            member, occluder_solids=occluders)
        if projection is not None:
            projections.append(projection)
    return tuple(projections)
