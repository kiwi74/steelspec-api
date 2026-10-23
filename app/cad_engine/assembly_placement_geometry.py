"""APPLY A REVIEWED ASSEMBLY PLACEMENT TO EXISTING SOLIDS, AND VERIFY IT.

The pure contract lives in `component_placements.py`. This module is the CAD boundary:

  * a MEMBER's local geometry is transformed with the existing `MemberPlacement` /
    `place_member_geometry()` path (never a second transform convention);
  * a PLATE's local geometry is transformed with the same `cq.Location(x, y, z, rx, ry, rz)`
    idiom;
  * the placed solid is INVERSE-moved and compared with the original: volume and local
    bounding-box extents must be unchanged, proving the operation was a rigid placement and
    did not alter holes, outline or dimensions;
  * a DECLARED contact is checked by real geometry: one connected union (no gap) and no
    material intersection (no penetration). Proximity alone is never contact.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence

import cadquery as cq

from app.cad_engine.component_placements import (
    COMPONENT_KIND_MEMBER,
    COMPONENT_KIND_PLATE,
    AssemblyComponentPlacement,
    rigid_kwargs,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import GeneratedMemberGeometry
from app.cad_engine.placement import MemberPlacement, place_member_geometry

__all__ = [
    "CONTACT_GAP",
    "CONTACT_OVERLAP",
    "CONTACT_NOT_DECLARED",
    "CONTACT_TARGET_OCCURRENCE_REQUIRED",
    "CONTACT_FACE_UNSUPPORTED",
    "declared_contact_problems_by_occurrence",
    "PLACEMENT_GEOMETRY_CHANGED",
    "PLACEMENT_NOT_SUPPLIED",
    "PLACEMENT_WRONG_KIND",
    "PlacedComponent",
    "apply_component_placement",
    "verify_rigid_invariance",
    "contact_problems",
    "declared_contact_problems",
]

CONTACT_GAP = "CONTACT_GAP"
CONTACT_OVERLAP = "CONTACT_OVERLAP"
CONTACT_NOT_DECLARED = "CONTACT_NOT_DECLARED"
CONTACT_TARGET_OCCURRENCE_REQUIRED = "CONTACT_TARGET_OCCURRENCE_REQUIRED"
CONTACT_FACE_UNSUPPORTED = "CONTACT_FACE_UNSUPPORTED"
PLACEMENT_GEOMETRY_CHANGED = "PLACEMENT_GEOMETRY_CHANGED"
PLACEMENT_NOT_SUPPLIED = "PLACEMENT_NOT_SUPPLIED"
PLACEMENT_WRONG_KIND = "PLACEMENT_WRONG_KIND"

_VOLUME_TOLERANCE = 1e-6
_OVERLAP_TOLERANCE_MM = 1e-6
#: The same CAD-robustness constant the existing contact check uses: a knife-edge or corner
#: touch is not a contact face.
MIN_CONTACT_OVERLAP_MM = 10.0


@dataclasses.dataclass(frozen=True)
class PlacedComponent:
    """A placed solid, the reviewed decision that produced it, and its rigid invariants."""
    component_id: str
    component_kind: str
    component_mark: str
    occurrence: int
    solid: object
    placement: AssemblyComponentPlacement
    local_volume_mm3: float
    placed_volume_mm3: float
    local_extents_mm: tuple[float, float, float]
    placed_extents_mm: tuple[float, float, float]
    #: For a MEMBER, the whole `GeneratedMemberGeometry` returned by
    #: `place_member_geometry()` (the placed solid plus every unchanged identity and
    #: section field). None for a PLATE, whose local geometry is a raw solid.
    placed_geometry: object | None = None


def _extents(solid) -> tuple[float, float, float]:
    bounds = solid.BoundingBox()
    return (float(bounds.xlen), float(bounds.ylen), float(bounds.zlen))


def verify_rigid_invariance(local_solid, placed_solid, location) -> tuple[str, ...]:
    """Why the placement changed the component's own geometry, or `()`.

    The placed solid is inverse-moved and compared with the original. A rigid transform
    preserves volume and every local extent; a changed hole, outline, thickness or dimension
    does not.
    """
    problems: list[str] = []
    local_volume = float(local_solid.Volume())
    placed_volume = float(placed_solid.Volume())
    if not math.isclose(local_volume, placed_volume, rel_tol=1e-9, abs_tol=_VOLUME_TOLERANCE):
        problems.append(f"{PLACEMENT_GEOMETRY_CHANGED}:volume")
    try:
        restored = placed_solid.moved(location.inverse)
    except Exception as error:  # noqa: BLE001 — an un-invertible transform is a refusal
        return problems + [f"{PLACEMENT_GEOMETRY_CHANGED}:inverse ({error})"]
    local_extents = _extents(local_solid)
    restored_extents = _extents(restored)
    if any(abs(a - b) > _OVERLAP_TOLERANCE_MM for a, b in zip(local_extents, restored_extents)):
        problems.append(f"{PLACEMENT_GEOMETRY_CHANGED}:extents")
    return tuple(problems)


def _location(placement: AssemblyComponentPlacement) -> cq.Location:
    values = rigid_kwargs(placement)
    if values is None:
        raise GeometryValidationError(
            f"{placement.component_id}: an UNRESOLVED placement is never applied.")
    return cq.Location(
        values["x"], values["y"], values["z"],
        values["rotation_x"], values["rotation_y"], values["rotation_z"])


def apply_component_placement(
    local_geometry,
    placement: AssemblyComponentPlacement,
) -> PlacedComponent:
    """Place one reviewed component and verify its local geometry is unchanged.

    `local_geometry` is a `GeneratedMemberGeometry` for a MEMBER or a plate solid for a
    PLATE (the layer adapts, never re-derives the geometry).
    """
    if not isinstance(placement, AssemblyComponentPlacement):
        raise TypeError(
            f"placement must be an AssemblyComponentPlacement (got {type(placement).__name__}).")
    if not placement.supplied:
        raise GeometryValidationError(
            f"{placement.component_id}: an UNRESOLVED placement is never applied; the "
            "component stays unplaced.")
    if placement.component_kind == COMPONENT_KIND_MEMBER:
        if not isinstance(local_geometry, GeneratedMemberGeometry):
            raise TypeError(
                "a MEMBER placement requires a GeneratedMemberGeometry "
                f"(got {type(local_geometry).__name__}).")
        local_solid = local_geometry.solid.val()
        member_placement = MemberPlacement(**rigid_kwargs(placement))
        placed_geometry = place_member_geometry(local_geometry, member_placement)
        placed_solid = placed_geometry.solid.val()
    elif placement.component_kind == COMPONENT_KIND_PLATE:
        local_solid = local_geometry.val() if hasattr(local_geometry, "val") else local_geometry
        location = _location(placement)
        placed_solid = local_solid.moved(location)
        placed_geometry = None
    else:
        raise GeometryValidationError(
            f"{placement.component_id}: unsupported component kind "
            f"{placement.component_kind!r}.")
    location = _location(placement)
    problems = verify_rigid_invariance(local_solid, placed_solid, location)
    if problems:
        raise GeometryValidationError(
            f"{placement.component_id}: the placement did not preserve the component's own "
            f"geometry ({', '.join(problems)}); it is refused rather than drawn.")
    return PlacedComponent(
        component_id=placement.component_id,
        component_kind=placement.component_kind,
        component_mark=placement.component_mark,
        occurrence=placement.occurrence,
        solid=placed_solid,
        placement=placement,
        local_volume_mm3=float(local_solid.Volume()),
        placed_volume_mm3=float(placed_solid.Volume()),
        local_extents_mm=_extents(local_solid),
        placed_extents_mm=_extents(placed_solid),
        placed_geometry=placed_geometry,
    )


def _overlap(solid_a, solid_b, axis: str) -> float:
    bounds_a, bounds_b = solid_a.BoundingBox(), solid_b.BoundingBox()
    low = max(getattr(bounds_a, f"{axis}min"), getattr(bounds_b, f"{axis}min"))
    high = min(getattr(bounds_a, f"{axis}max"), getattr(bounds_b, f"{axis}max"))
    return max(0.0, high - low)


def contact_problems(
    first_solid,
    second_solid,
    *,
    minimum_overlap_mm: float = MIN_CONTACT_OVERLAP_MM,
) -> tuple[str, ...]:
    """Why two solids are not in the declared contact, or `()`.

    Contact means a genuine shared face: the union is ONE connected solid (no gap) and the
    solids do not interpenetrate (no material overlap). A knife-edge/corner touch is not a
    contact face. This is geometry, not mere proximity or a shared frame.
    """
    problems: list[str] = []
    try:
        union = first_solid.fuse(second_solid)
        solid_count = len(union.Solids())
    except Exception as error:  # noqa: BLE001 — a boolean that fails is a refusal
        return (f"{CONTACT_GAP}:union ({error})",)
    if solid_count != 1:
        problems.append(f"{CONTACT_GAP}:{solid_count} solids")
    if _overlap(first_solid, second_solid, "x") < minimum_overlap_mm \
            or _overlap(first_solid, second_solid, "y") < minimum_overlap_mm:
        problems.append(CONTACT_GAP)
    try:
        intersection = first_solid.intersect(second_solid)
        overlap_volume = float(intersection.Volume()) if intersection is not None else 0.0
    except Exception as error:  # noqa: BLE001 — an unmeasurable intersection is a refusal
        return tuple(problems) + (f"{CONTACT_OVERLAP}:intersection ({error})",)
    if not math.isclose(overlap_volume, 0.0, abs_tol=_VOLUME_TOLERANCE):
        problems.append(f"{CONTACT_OVERLAP}:{overlap_volume:g} mm3")
    return tuple(problems)


def declared_contact_problems(
    placed: Mapping[str, PlacedComponent],
    placements: Sequence[AssemblyComponentPlacement],
    *,
    minimum_overlap_mm: float = MIN_CONTACT_OVERLAP_MM,
) -> tuple[str, ...]:
    """Every declared contact that the placed geometry does not satisfy.

    The contact reference is reviewed input; this function only checks the reviewer's own
    statement. A record with no contact reference makes no contact claim and adds nothing.
    """
    problems: list[str] = []
    for placement in placements:
        if placement.contact is None:
            continue
        target = placement.contact.target_component_id
        if target is None:
            continue
        if placement.component_id not in placed or target not in placed:
            problems.append(
                f"{CONTACT_NOT_DECLARED}:{placement.component_id}->{target}")
            continue
        for reason in contact_problems(
                placed[placement.component_id].solid, placed[target].solid,
                minimum_overlap_mm=minimum_overlap_mm):
            problems.append(f"{placement.component_id}->{target}:{reason}")
    return tuple(problems)


def declared_contact_problems_by_occurrence(
    placed: Mapping[tuple[str, int], PlacedComponent],
    placements: Sequence[AssemblyComponentPlacement],
    *,
    minimum_overlap_mm: float = MIN_CONTACT_OVERLAP_MM,
) -> tuple[str, ...]:
    """Occurrence-safe declared-contact verification.

    A target mark that repeats MUST name its `target_occurrence`; guessing an occurrence
    would test a different component than the reviewer declared. A member contact may
    carry only a START/END surface reference and a plate contact only a LO/HI plate-face
    reference: the two vocabularies are not interchangeable and neither is a rotation.
    The margin is fixed by the caller (the production seam never exposes it), so a
    knife-edge touch cannot be admitted by passing zero.
    """
    problems: list[str] = []
    occurrences_by_component: dict[str, set[int]] = {}
    for component_id, occurrence in placed:
        occurrences_by_component.setdefault(component_id, set()).add(occurrence)
    for placement in placements:
        if placement.contact is None:
            continue
        contact = placement.contact
        target = contact.target_component_id
        if target is None:
            if contact.side_label is not None:
                problems.append(
                    f"{CONTACT_FACE_UNSUPPORTED}:{placement.component_id}#"
                    f"{placement.occurrence} (side label with no target)")
            continue
        target_occurrences = sorted(occurrences_by_component.get(target, ()))
        target_occurrence = contact.target_occurrence
        if target_occurrence is None:
            if len(target_occurrences) != 1:
                problems.append(
                    f"{CONTACT_TARGET_OCCURRENCE_REQUIRED}:{placement.component_id}#"
                    f"{placement.occurrence}->{target}")
                continue
            target_occurrence = target_occurrences[0]
        if (placement.component_id, placement.occurrence) not in placed \
                or (target, target_occurrence) not in placed:
            problems.append(
                f"{CONTACT_NOT_DECLARED}:{placement.component_id}#"
                f"{placement.occurrence}->{target}#{target_occurrence}")
            continue
        if placement.component_kind == COMPONENT_KIND_MEMBER \
                and contact.plate_face_reference is not None:
            problems.append(
                f"{CONTACT_FACE_UNSUPPORTED}:{placement.component_id}#"
                f"{placement.occurrence} (a member does not carry a plate-face reference)")
            continue
        if placement.component_kind == COMPONENT_KIND_PLATE \
                and contact.surface_reference is not None:
            problems.append(
                f"{CONTACT_FACE_UNSUPPORTED}:{placement.component_id}#"
                f"{placement.occurrence} (a plate does not carry a member surface "
                "reference)")
            continue
        for reason in contact_problems(
                placed[(placement.component_id, placement.occurrence)].solid,
                placed[(target, target_occurrence)].solid,
                minimum_overlap_mm=minimum_overlap_mm):
            problems.append(
                f"{placement.component_id}#{placement.occurrence}->{target}#"
                f"{target_occurrence}:{reason}")
    return tuple(problems)
