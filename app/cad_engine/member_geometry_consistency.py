"""ASSEMBLY / COMPONENT-DETAIL CONSISTENCY FOR REVIEWED MEMBER-FACE HOLES.

The member-hole group is cut ONCE in `generate_geometry()` into the member's own
local solid. That same cut solid is placed into the assembly and is the basis of
the component detail. This verifier compares the placed assembly member with the
carried local cut/detail result and fails closed when they disagree.

SUPPORTED TRANSFORM
===================
The verifier supports the FULL rigid transform `place_member_geometry()` applies:
the declared translation AND rotation are read from the placement's own `cq.Location`,
mapped forward for the expected local centres and inverse-mapped for the measured placed
face. A rotation is never approximated with a translated axis-aligned bounding box.
A transform that is not finite/rigid (including a reflection) is rejected explicitly.
The placed solid is also inverse-moved and compared with the SAME local cut solid; a
declared transform that disagrees with the actual solid fails.

WHAT IT CHECKS
==============
  * reviewed identity, section, length and quantity;
  * selected face and datum/end mapping;
  * the local detail's measured holes against the reviewed centres;
  * the placed member's selected-face hole count/diameter/centres, inverse-mapped
    through the actual rigid transform into the local face frame;
  * rigid-transform correspondence: the placed solid inverse-moved by the declared
    transform is compared with the SAME local cut solid (volume and local-frame bounds);
  * review provenance and the recorded member source identity.

A placed member with zero holes versus a two-hole detail FAILS. A correctly cut and
rigidly placed member PASSES — including rotated placements. Missing group/detail
evidence is UNVERIFIED; a non-rigid or invalid transform is refused explicitly.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

from app.cad_engine.member_face_holes import MemberFaceHole, MemberFaceHoleResult
from app.cad_engine.member_hole_group import (
    DATUM_START,
    FACE_OUTER_HORIZONTAL,
    FACE_OUTER_VERTICAL,
    SUPPORTED_PROVENANCE,
    MemberHoleGroup,
)
from app.cad_engine.rigid_transform import (
    RigidTransform,
    RigidTransformError,
    RigidTransformNonRigidError,
    rigid_transform_from_placement,
)

__all__ = [
    "CONSISTENCY_VERIFIED",
    "CONSISTENCY_UNVERIFIED",
    "CONSISTENCY_FAILED",
    "MemberHoleConsistencyFinding",
    "MemberHoleConsistencyResult",
    "MemberHoleFaceSelectionError",
    "PlacedFaceFrame",
    "PlacedFaceMeasurement",
    "select_placed_member_face",
    "measure_placed_face",
    "measure_placed_face_holes",
    "verify_member_hole_consistency",
]

CONSISTENCY_VERIFIED = "VERIFIED"
CONSISTENCY_UNVERIFIED = "UNVERIFIED"
CONSISTENCY_FAILED = "FAILED"

_TOLERANCE_MM = 1e-6
_TOLERANCE_VOLUME = 1e-3


def _close(a: float, b: float, tolerance: float = _TOLERANCE_MM) -> bool:
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=tolerance)


def _float_or_zero(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


@dataclasses.dataclass(frozen=True)
class MemberHoleConsistencyFinding:
    code: str
    detail: str


@dataclasses.dataclass(frozen=True)
class MemberHoleConsistencyResult:
    status: str
    findings: tuple[MemberHoleConsistencyFinding, ...]
    local_holes: tuple[MemberFaceHole, ...]
    placed_holes: tuple[MemberFaceHole, ...]
    placement_mm: tuple[float, float, float] | None
    provenance: str | None
    source_identity: tuple[str, ...]
    #: The declared placement rotations, in degrees. Additive; defaulted so every existing
    #: construction remains valid.
    placement_rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)


class MemberHoleFaceSelectionError(ValueError):
    """The reviewed face cannot be uniquely selected/measured on the placed member."""


@dataclasses.dataclass(frozen=True)
class PlacedFaceFrame:
    """The transformed selected face and its own in-plane axes, in ASSEMBLY coordinates."""
    face: Any
    normal: tuple[float, float, float]
    across_axis: tuple[float, float, float]
    along_axis: tuple[float, float, float]
    plane_origin_mm: tuple[float, float, float]


def _local_face_frame(group: MemberHoleGroup):
    """(outward normal, across axis, along axis) in the member's LOCAL frame."""
    if group.face == FACE_OUTER_HORIZONTAL:
        return (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    if group.face == FACE_OUTER_VERTICAL:
        return (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    raise MemberHoleFaceSelectionError(
        f"member {group.member_mark!r}: face {group.face!r} has no supported EA face frame")


def _vectors_close(left, right, tolerance: float = 1e-6) -> bool:
    return all(_close(a, b, tolerance) for a, b in zip(left, right))


def _points_close(left, right, tolerance: float = 1e-6) -> bool:
    return len(left) == len(right) and all(
        _vectors_close(a, b, tolerance) for a, b in zip(left, right))


def _local_face_point(group: MemberHoleGroup, hole: MemberFaceHole):
    """A reviewed face-frame hole as a 3D point on the member's LOCAL outer face."""
    if group.face == FACE_OUTER_HORIZONTAL:
        return (hole.face_x_mm, 0.0, hole.face_y_mm)
    return (0.0, hole.face_x_mm, hole.face_y_mm)


def _dot(left, right) -> float:
    return sum(a * b for a, b in zip(left, right))


def _normalise(vector) -> tuple[float, float, float]:
    length = math.sqrt(_dot(vector, vector))
    if not math.isfinite(length) or length <= 0:
        raise MemberHoleFaceSelectionError(
            f"the transformed face normal {vector!r} is not a finite, non-zero direction")
    return tuple(component / length for component in vector)


def select_placed_member_face(
    geometry, group: MemberHoleGroup, transform: RigidTransform,
) -> PlacedFaceFrame:
    """Locate the ONE placed face corresponding to the reviewed local outer face.

    The face is selected by the TRANSFORMED outward normal and the transformed face plane
    (the local origin lies on it). This works for any rigid rotation; no `<Y`/`<X` axis
    assumption survives the transform. Zero candidates (edge-on/absent) and more than one
    candidate (ambiguous) are refused explicitly.
    """
    solid = geometry.solid.val() if hasattr(geometry.solid, "val") else geometry.solid
    normal_local, across_local, along_local = _local_face_frame(group)
    normal = _normalise(transform.forward_direction(normal_local))
    across = transform.forward_direction(across_local)
    along = transform.forward_direction(along_local)
    origin = transform.translation_mm

    candidates = []
    for face in solid.Faces():
        if face.geomType() != "PLANE":
            continue
        measured_normal = tuple(float(value) for value in face.normalAt().toTuple())
        if not _vectors_close(measured_normal, normal, 1e-6):
            continue
        centre = tuple(float(value) for value in face.Center().toTuple())
        if not _close(_dot(normal, tuple(centre[i] - origin[i] for i in range(3))), 0.0):
            continue
        candidates.append(face)

    if len(candidates) != 1:
        state = "absent" if not candidates else f"ambiguous ({len(candidates)} candidates)"
        raise MemberHoleFaceSelectionError(
            f"member {group.member_mark!r}: the reviewed face {group.face!r} is {state} on "
            f"the placed member under the declared rigid transform (expected normal "
            f"{tuple(round(value, 6) for value in normal)!r}); the face is not visible as "
            "ONE face and no holes are inferred")

    return PlacedFaceFrame(
        face=candidates[0],
        normal=normal,
        across_axis=across,
        along_axis=along,
        plane_origin_mm=origin,
    )


@dataclasses.dataclass(frozen=True)
class PlacedFaceMeasurement:
    """The measured placed face, its local-frame holes AND its assembly-space centres.

    `assembly_centres_mm` is kept so the verifier can compare the reviewed local centres
    FORWARD-mapped through the declared transform with what the solid actually carries;
    `holes` is the same measurement INVERSE-mapped into the local face frame.
    """
    frame: PlacedFaceFrame
    holes: tuple[MemberFaceHole, ...]
    assembly_centres_mm: tuple[tuple[float, float, float], ...]


def measure_placed_face(
    geometry, group: MemberHoleGroup, transform: RigidTransform,
) -> PlacedFaceMeasurement:
    """Measure the placed selected face's circular voids in BOTH frames.

    Each assembly-space centre is inverse-mapped by the SAME rigid transform that placed
    the solid; the diameter is a rigid invariant. A void that is not one circular edge is
    refused rather than approximated.
    """
    frame = select_placed_member_face(geometry, group, transform)
    measured: list[MemberFaceHole] = []
    assembly_centres: list[tuple[float, float, float]] = []
    for wire in frame.face.innerWires():
        edges = [edge for edge in wire.Edges() if edge.geomType() == "CIRCLE"]
        if len(edges) != 1:
            raise MemberHoleFaceSelectionError(
                f"member {group.member_mark!r}: a hole void on the selected face is not a "
                "single circular edge; it is not measured or drawn as a hole")
        radius = edges[0].Length() / (2 * math.pi)
        centre = tuple(float(value) for value in wire.Center().toTuple())
        assembly_centres.append(centre)
        centre_local = transform.inverse_point(centre)
        face_x = centre_local[0] if group.face == FACE_OUTER_HORIZONTAL \
            else centre_local[1]
        measured.append(MemberFaceHole(
            face_x_mm=round(float(face_x), 6),
            face_y_mm=round(float(centre_local[2]), 6),
            diameter_mm=round(float(radius) * 2.0, 6),
        ))
    return PlacedFaceMeasurement(
        frame=frame,
        holes=tuple(sorted(measured, key=lambda hole: (hole.face_x_mm, hole.face_y_mm))),
        assembly_centres_mm=tuple(sorted(assembly_centres)),
    )


def measure_placed_face_holes(
    geometry, group: MemberHoleGroup, transform: RigidTransform,
) -> tuple[MemberFaceHole, ...]:
    """The local-frame holes only (compatibility wrapper over `measure_placed_face`)."""
    return measure_placed_face(geometry, group, transform).holes


def _expected_local_holes(group: MemberHoleGroup) -> tuple[MemberFaceHole, ...]:
    expected = []
    for along, across in group.centres:
        face_y = along if group.datum_end == DATUM_START else group.length_mm - along
        expected.append(MemberFaceHole(
            face_x_mm=round(float(across), 6),
            face_y_mm=round(float(face_y), 6),
            diameter_mm=round(float(group.diameter_mm), 6),
        ))
    return tuple(sorted(expected, key=lambda hole: (hole.face_x_mm, hole.face_y_mm)))


def verify_member_hole_consistency(
    placed_member, group: MemberHoleGroup | None,
    local_result: MemberFaceHoleResult | None,
) -> MemberHoleConsistencyResult:
    findings: list[MemberHoleConsistencyFinding] = []
    validated = getattr(placed_member, "validated_member", None)
    geometry = getattr(placed_member, "geometry", None)
    placement = getattr(placed_member, "placement", None)
    quantity = getattr(placed_member, "quantity", None)
    source_identity: list[str] = []

    if group is None or local_result is None or validated is None \
            or geometry is None or placement is None:
        findings.append(MemberHoleConsistencyFinding(
            "MEMBER_HOLE_EVIDENCE_MISSING",
            "reviewed member-hole group, validated member, local cut result or placement "
            "is absent; consistency is not established"))
        return MemberHoleConsistencyResult(
            CONSISTENCY_UNVERIFIED, tuple(findings), (), (), None, None, ())

    def fail(code: str, detail: str) -> None:
        findings.append(MemberHoleConsistencyFinding(code, detail))

    if group.member_mark != validated.mark:
        fail("MEMBER_HOLE_IDENTITY",
             f"group member_mark {group.member_mark!r} vs member {validated.mark!r}")
    if group.section_name.strip().upper() != str(validated.section).strip().upper():
        fail("MEMBER_HOLE_SECTION",
             f"group section {group.section_name!r} vs member {validated.section!r}")
    if not _close(group.length_mm, float(validated.length_mm)):
        fail("MEMBER_HOLE_LENGTH",
             f"group length {group.length_mm:g} vs member {validated.length_mm:g}")
    if quantity is None or group.quantity != quantity:
        fail("MEMBER_HOLE_QUANTITY",
             f"group quantity {group.quantity!r} vs member quantity {quantity!r}")
    if group.provenance not in SUPPORTED_PROVENANCE:
        fail("MEMBER_HOLE_PROVENANCE",
             f"group provenance {group.provenance!r} is not a human-review label")
    if not group.source_citation.strip():
        fail("MEMBER_HOLE_SOURCE", "group carries no source citation")
    source_identity.extend(
        f"{ref.get('drawing_id') or '?'} page {ref.get('page') or '?'}"
        for ref in (getattr(validated, "source_refs", ()) or ())
        if isinstance(ref, dict)
    )
    if group.source_page is not None and any(
            isinstance(ref, dict) and ref.get("page") is not None
            for ref in (getattr(validated, "source_refs", ()) or ())):
        pages = {
            ref.get("page") for ref in (getattr(validated, "source_refs", ()) or ())
            if isinstance(ref, dict) and ref.get("page") is not None
        }
        if group.source_page not in pages:
            fail("MEMBER_HOLE_SOURCE",
                 f"reviewed source page {group.source_page!r} is not among the member's "
                 f"recorded pages {sorted(pages)!r}")

    if local_result.face != group.face:
        fail("MEMBER_HOLE_FACE", f"detail face {local_result.face!r} vs group {group.face!r}")
    if local_result.datum_end != group.datum_end:
        fail("MEMBER_HOLE_DATUM",
             f"detail datum {local_result.datum_end!r} vs group {group.datum_end!r}")

    expected_local = _expected_local_holes(group)
    local_holes = tuple(local_result.measured_holes)
    if len(local_holes) != len(expected_local) or any(
            not (_close(a.face_x_mm, b.face_x_mm)
                 and _close(a.face_y_mm, b.face_y_mm)
                 and _close(a.diameter_mm, b.diameter_mm))
            for a, b in zip(local_holes, expected_local)):
        fail("MEMBER_HOLE_LOCAL_DETAIL",
             f"local detail holes {local_holes!r} do not match the reviewed centres "
             f"{expected_local!r}")

    carried = getattr(geometry, "member_face_result", None)
    if carried is None or carried.measured_holes != local_holes:
        fail("MEMBER_HOLE_CARRIED_DETAIL",
             "the assembly member does not carry the same local cut result used for the "
             "component detail")

    placed_holes: tuple[MemberFaceHole, ...] = ()
    transform: RigidTransform | None = None
    try:
        transform = rigid_transform_from_placement(placement)
    except RigidTransformNonRigidError as error:
        fail("MEMBER_HOLE_TRANSFORM_NON_RIGID", str(error))
    except RigidTransformError as error:
        # The transform cannot be evaluated: the evidence is incomplete, not a proven
        # geometric contradiction. Reported UNVERIFIED, never passed.
        findings.append(MemberHoleConsistencyFinding(
            "MEMBER_HOLE_TRANSFORM_INVALID", str(error)))

    if transform is not None:
        face_measured = False
        measurement = None
        try:
            measurement = measure_placed_face(geometry, group, transform)
            placed_holes = measurement.holes
            face_measured = True
        except MemberHoleFaceSelectionError as error:
            fail("MEMBER_HOLE_PLACED_FACE", str(error))
            placed_holes = ()
        except Exception as error:  # noqa: BLE001 — measurement failure is a finding
            fail("MEMBER_HOLE_PLACED_MEASURE",
                 f"the placed face could not be measured "
                 f"({type(error).__name__}: {error})")
            placed_holes = ()
        if face_measured and (
                len(placed_holes) != len(local_holes) or any(
                    not (_close(a.face_x_mm, b.face_x_mm)
                         and _close(a.face_y_mm, b.face_y_mm)
                         and _close(a.diameter_mm, b.diameter_mm))
                    for a, b in zip(placed_holes, local_holes))):
            fail("MEMBER_HOLE_PLACED_HOLES",
                 f"placed member holes {placed_holes!r} do not match the local cut "
                 f"{local_holes!r} after the inverse rigid transform")
        if face_measured:
            # FORWARD mapping: the reviewed local centres, moved by the declared transform,
            # must be the assembly-space centres the solid actually carries. The inverse
            # comparison above is the same correspondence read the other way; both are
            # required so neither direction can drift silently.
            expected_assembly = sorted(
                transform.forward_point(_local_face_point(group, hole))
                for hole in expected_local)
            if not _points_close(expected_assembly,
                                 measurement.assembly_centres_mm):
                fail("MEMBER_HOLE_PLACED_HOLES",
                     f"reviewed centres forward-mapped through the declared transform "
                     f"{expected_assembly!r} do not match the placed face's measured "
                     f"assembly centres {measurement.assembly_centres_mm!r}")

        # The declared transform must genuinely map the placed solid back onto the SAME
        # local cut solid. This uses the library's inverse; it never compares a rotated
        # solid's axis-aligned box with the local box.
        try:
            placed_solid = geometry.solid.val() if hasattr(geometry.solid, "val") \
                else geometry.solid
            local_solid = local_result.member_solid.val() \
                if hasattr(local_result.member_solid, "val") else local_result.member_solid
            inverse_placed = placed_solid.moved(transform.inverse_location)
            placed_volume = float(inverse_placed.Volume())
            local_volume = float(local_solid.Volume())
            placed_bounds = inverse_placed.BoundingBox()
            local_bounds = local_solid.BoundingBox()
            if not _close(placed_volume, local_volume, _TOLERANCE_VOLUME):
                fail("MEMBER_HOLE_ROUND_TRIP",
                     f"the placed solid inverse-mapped by the declared transform has "
                     f"volume {placed_volume:g} mm³, not the local cut's "
                     f"{local_volume:g} mm³; the declared placement is not the transform "
                     "that produced the placed solid")
            elif not all(_close(p, l) for p, l in (
                    (placed_bounds.xmin, local_bounds.xmin),
                    (placed_bounds.ymin, local_bounds.ymin),
                    (placed_bounds.zmin, local_bounds.zmin),
                    (placed_bounds.xlen, local_bounds.xlen),
                    (placed_bounds.ylen, local_bounds.ylen),
                    (placed_bounds.zlen, local_bounds.zlen))):
                fail("MEMBER_HOLE_ROUND_TRIP",
                     "the placed solid inverse-mapped by the declared transform does not "
                     "occupy the same local-frame bounds as the local cut solid; the "
                     "declared placement disagrees with the placed geometry")
        except Exception as error:  # noqa: BLE001 — measurement failure is a finding
            fail("MEMBER_HOLE_PLACED_MEASURE",
                 f"the placed/local geometry could not be measured "
                 f"({type(error).__name__}: {error})")

    if not findings:
        status = CONSISTENCY_VERIFIED
    elif any(finding.code in {
            "MEMBER_HOLE_IDENTITY", "MEMBER_HOLE_SECTION", "MEMBER_HOLE_LENGTH",
            "MEMBER_HOLE_QUANTITY", "MEMBER_HOLE_PROVENANCE", "MEMBER_HOLE_SOURCE",
            "MEMBER_HOLE_FACE", "MEMBER_HOLE_DATUM", "MEMBER_HOLE_LOCAL_DETAIL",
            "MEMBER_HOLE_CARRIED_DETAIL", "MEMBER_HOLE_PLACED_FACE",
            "MEMBER_HOLE_PLACED_HOLES", "MEMBER_HOLE_ROUND_TRIP",
            "MEMBER_HOLE_PLACED_MEASURE", "MEMBER_HOLE_TRANSFORM_NON_RIGID"}
            for finding in findings):
        status = CONSISTENCY_FAILED
    else:
        status = CONSISTENCY_UNVERIFIED

    rotations = (
        (_float_or_zero(getattr(placement, "rotation_x", 0.0)),
         _float_or_zero(getattr(placement, "rotation_y", 0.0)),
         _float_or_zero(getattr(placement, "rotation_z", 0.0)))
        if transform is None else transform.rotation_deg
    )
    return MemberHoleConsistencyResult(
        status=status,
        findings=tuple(findings),
        local_holes=local_holes,
        placed_holes=placed_holes,
        placement_mm=(
            _float_or_zero(getattr(placement, "x", 0.0)),
            _float_or_zero(getattr(placement, "y", 0.0)),
            _float_or_zero(getattr(placement, "z", 0.0)),
        ),
        provenance=group.provenance,
        source_identity=tuple(source_identity),
        placement_rotation_deg=rotations,
    )
