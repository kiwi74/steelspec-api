"""M59 — CHECKING AN EXPLICIT ATTACHMENT PLACEMENT AGAINST BUILT GEOMETRY.

This is the CAD-side half of `attachment_placement.py`. It is separate so the
review contract, the automation gate and the re-run can consume the pure record
without importing the CAD engine.

FOR EACH PLACEMENT
==================
  * resolve the explicitly reviewed member surface through the existing 7M
    resolver (`_resolve_single_face`) — never a nearest-face search;
  * read the resolved face's own area centroid from the kernel;
  * require `face_centroid + offset == connection location translation`, within
    the existing 7P alignment tolerance;
  * require the explicit `plate_face_reference` face's normal to oppose the
    member face normal, using the existing 7Q normal tolerance.

Nothing is repositioned, resnapped or repaired. A disagreement is returned as a
stated problem, and the pipeline blocks before drawing generation.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from app.cad_engine.attachment_placement import (
    ATTACHMENT_PLACEMENT_TOLERANCE_MM,
    ATTACHMENT_ROTATION_TOLERANCE_DEG,
    PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
    AttachmentPlacement,
    AttachmentPlacementError,
    PLATE_FACE_HI,
    PLATE_FACE_LO,
    _coerce,
)
from app.cad_engine.connection_attachment import _resolve_single_face
from app.cad_engine.connection_interface_consistency import (
    NORMAL_CONSISTENCY_TOLERANCE,
)

__all__ = [
    "DerivedConnectionTransform",
    "derive_connection_transform_from_placements",
    "attachment_placement_geometry_problems",
    "validate_attachment_placements_against_geometry",
]


@dataclasses.dataclass(frozen=True)
class DerivedConnectionTransform:
    """The ONE connection transform the explicit placements state.

    `translation_mm` is the plate local origin in project space, derived as
    `member face centroid + reviewed offset` for every placement; `rotation_deg` is the
    placement's own reviewed rotation. Problems means the placements do not state ONE
    transform. The pipeline uses this transform for the plate, so the placement is not a
    mere check against a separate location.
    """
    translation_mm: tuple[float, float, float] | None
    rotation_deg: tuple[float, float, float] | None
    problems: tuple[str, ...]
    #: M62 — the derivation's own provenance: the common project frame, the exact source
    #: placement records and the distinct derived label. None/empty until established.
    frame_id: str | None = None
    source_placements: tuple[AttachmentPlacement, ...] = ()
    provenance: str = PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS

    @property
    def established(self) -> bool:
        return self.translation_mm is not None and self.rotation_deg is not None \
            and not self.problems


def derive_connection_transform_from_placements(
    placements: Sequence[Any],
    *,
    placed_members: Sequence[Any],
    attachments: Sequence[Any],
) -> DerivedConnectionTransform:
    """Derive the ONE connection transform every explicit placement states.

    For each placement the resolved member attachment face's area centroid plus the
    reviewed offset gives the plate local origin, and the placement's reviewed rotation
    gives the plate orientation. Every placement must derive the SAME translation and
    rotation (within the existing tolerances), or this returns problems and NO transform:
    a connection whose members state different transforms has no single geometry.
    """
    problems: list[str] = []
    try:
        values = _coerce(placements)
    except AttachmentPlacementError as invalid:
        return DerivedConnectionTransform(None, None, (str(invalid),))
    if not values:
        return DerivedConnectionTransform(
            None, None, ("no explicit attachment placement is recorded",))

    members_by_mark = {member.mark: member for member in placed_members}
    attachments_by_mark = {
        attachment.member_mark: attachment for attachment in attachments}
    derived: list[tuple[str, tuple[float, float, float],
                        tuple[float, float, float]]] = []
    for value in values:
        member = members_by_mark.get(value.member_mark)
        if member is None:
            problems.append(
                f"attachment placement names member {value.member_mark!r}, which is not "
                "one of the placed members.")
            continue
        attachment = attachments_by_mark.get(value.member_mark)
        if attachment is None:
            problems.append(
                f"no reviewed attachment resolves member {value.member_mark!r}.")
            continue
        if attachment.surface_reference != value.surface_reference:
            problems.append(
                f"attachment placement for member {value.member_mark!r} names surface "
                f"{value.surface_reference!r} while the reviewed attachment names "
                f"{attachment.surface_reference!r}.")
            continue
        try:
            face = _resolve_single_face(member, attachment)
        except Exception as invalid:  # the 7M refusal, preserved verbatim
            problems.append(str(invalid))
            continue
        centre = face.Center()
        translation = (
            float(centre.x) + value.offset_mm[0],
            float(centre.y) + value.offset_mm[1],
            float(centre.z) + value.offset_mm[2],
        )
        derived.append((value.member_mark, translation, value.rotation_deg))

    if problems or not derived:
        return DerivedConnectionTransform(None, None, tuple(problems) or (
            "no placement could be resolved against the placed members.",))

    first_mark, first_translation, first_rotation = derived[0]
    for mark, translation, rotation in derived[1:]:
        if any(abs(translation[index] - first_translation[index])
               > ATTACHMENT_PLACEMENT_TOLERANCE_MM for index in range(3)):
            problems.append(
                f"member {mark!r} derives plate origin {translation!r} while member "
                f"{first_mark!r} derives {first_translation!r} "
                f"(tolerance {ATTACHMENT_PLACEMENT_TOLERANCE_MM:g} mm); the reviewed "
                "offset_mm values do not state ONE connection transform.")
        if any(abs(rotation[index] - first_rotation[index])
               > ATTACHMENT_ROTATION_TOLERANCE_DEG for index in range(3)):
            problems.append(
                f"member {mark!r} states rotation {rotation!r} while member "
                f"{first_mark!r} states {first_rotation!r}; the placements do not state "
                "ONE connection orientation.")
    if problems:
        return DerivedConnectionTransform(None, None, tuple(problems))
    return DerivedConnectionTransform(
        first_translation,
        first_rotation,
        (),
        frame_id=values[0].frame_id,
        source_placements=values,
    )


def attachment_placement_geometry_problems(
    placements: Sequence[Any],
    *,
    placed_members: Sequence[Any],
    attachments: Sequence[Any],
    connection_location: Any,
    plate: Any,
) -> tuple[str, ...]:
    """Why the reviewed placements disagree with the ACTUAL assembly geometry."""
    problems: list[str] = []
    try:
        values = _coerce(placements)
    except AttachmentPlacementError as invalid:
        return (str(invalid),)
    if not values:
        return ()

    members_by_mark = {member.mark: member for member in placed_members}
    attachments_by_mark = {
        attachment.member_mark: attachment for attachment in attachments}

    lo_faces = plate.faces("<Z").vals()
    hi_faces = plate.faces(">Z").vals()
    if len(lo_faces) != 1 or len(hi_faces) != 1:
        return (
            f"the generated connection plate must have exactly one <Z and one >Z "
            f"interface face (found {len(lo_faces)}/{len(hi_faces)}); the reviewed "
            "plate_face_reference cannot be checked.",)
    plate_faces = {PLATE_FACE_LO: lo_faces[0], PLATE_FACE_HI: hi_faces[0]}

    target = (
        float(connection_location.x),
        float(connection_location.y),
        float(connection_location.z),
    )
    for value in values:
        member = members_by_mark.get(value.member_mark)
        if member is None:
            problems.append(
                f"attachment placement names member {value.member_mark!r}, which is "
                "not one of the placed members.")
            continue
        attachment = attachments_by_mark.get(value.member_mark)
        if attachment is None:
            problems.append(
                f"no reviewed attachment resolves member {value.member_mark!r}.")
            continue
        if attachment.surface_reference != value.surface_reference:
            problems.append(
                f"attachment placement for member {value.member_mark!r} names surface "
                f"{value.surface_reference!r} while the reviewed attachment names "
                f"{attachment.surface_reference!r}.")
            continue
        try:
            face = _resolve_single_face(member, attachment)
        except Exception as invalid:  # the 7M refusal, preserved verbatim
            problems.append(str(invalid))
            continue

        centre = face.Center()
        centroid = (float(centre.x), float(centre.y), float(centre.z))
        expected_offset = tuple(
            target[index] - centroid[index] for index in range(3))
        if any(abs(value.offset_mm[index] - expected_offset[index])
               > ATTACHMENT_PLACEMENT_TOLERANCE_MM for index in range(3)):
            problems.append(
                f"attachment placement for member {value.member_mark!r} states "
                f"offset_mm {value.offset_mm!r}, but the resolved attachment face "
                f"centroid {centroid!r} and the reviewed connection location "
                f"{target!r} require {expected_offset!r} "
                f"(tolerance {ATTACHMENT_PLACEMENT_TOLERANCE_MM:g} mm); the offset is "
                "not repositioned to agree.")

        plate_face = plate_faces[value.plate_face_reference]
        member_normal = face.normalAt()
        plate_normal = plate_face.normalAt()
        dot = member_normal.dot(plate_normal)
        if dot > -1.0 + NORMAL_CONSISTENCY_TOLERANCE:
            problems.append(
                f"attachment placement for member {value.member_mark!r} names plate "
                f"face {value.plate_face_reference!r}, but the member's "
                f"{value.surface_reference} face normal does not oppose that plate "
                f"face's normal (dot {dot:.6f}, expected <= "
                f"{-1.0 + NORMAL_CONSISTENCY_TOLERANCE:.3f}). The explicit mating "
                "reference does not match the generated geometry.")
    return tuple(problems)


def validate_attachment_placements_against_geometry(
    placements: Sequence[Any],
    *,
    placed_members: Sequence[Any],
    attachments: Sequence[Any],
    connection_location: Any,
    plate: Any,
) -> None:
    """Raise AttachmentPlacementError with every geometry-consistency problem."""
    problems = attachment_placement_geometry_problems(
        placements, placed_members=placed_members, attachments=attachments,
        connection_location=connection_location, plate=plate,
    )
    if problems:
        raise AttachmentPlacementError(" ".join(problems))
