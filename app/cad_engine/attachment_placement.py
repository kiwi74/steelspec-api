"""M59 — EXPLICIT REVIEWED ATTACHMENT PLACEMENT AND ORIENTATION.

WHAT WAS MISSING
================
`ConnectionAttachment` (7M) names WHICH member and WHICH axial end surface a
connection attaches to (`START`/`END`). `ConnectionLocation` (7J) places the
connection plate in the project frame. Neither expresses, per member, the
OFFSET from that member's attachment surface to the connection plate's own
reference origin, nor the connection reference frame's orientation as an
explicit reviewed statement. The Selby CL004-to-PL008 attachment is the
concrete gap: the source explicitly does not dimension it.

WHAT THIS IS
============
One immutable, human-supplied record per connected member:

    member_mark
    surface_reference          START | END (the existing 7M vocabulary)
    plate_face_reference       LO | HI (the connection plate interface face)
    frame_id                   the project's declared coordinate frame (J63E6)
    offset_mm                  (x, y, z) from the resolved member attachment
                               face's area centroid to the connection plate's
                               LOCAL ORIGIN, in the project frame axes
    rotation_deg               (rx, ry, rz) of the connection reference frame,
                               in the project frame, same convention as
                               `ConnectionLocation`/`MemberPlacement`
    source_citation
    provenance                 HUMAN_REVIEWED | HUMAN_SUPPLEMENTED

UNITS AND CONVENTION — THE EXISTING ONE, NOT A COMPETING ONE
============================================================
Millimetres, degrees, right-handed. The rotation is the exact
`cq.Location(x, y, z, rx, ry, rz)` convention `MemberPlacement` and
`ConnectionLocation` already use (rotation about the reference origin before
translation). No new Euler order, matrix form or unit system is introduced.

The anchor is the resolved attachment face's AREA CENTROID as returned by the
CAD kernel (`Face.Center()`), and the target is the connection plate's own
local origin (the same point `ConnectionLocation` translates). Both are
geometric facts of the exact reviewed inputs; neither is an inferred
engineering dimension. The reviewer supplies every number.

WHY THE OFFSET IS CHECKABLE
===========================
For a consistent record:

    face_centroid_mm + offset_mm == connection_location_translation_mm
    placement.rotation_deg       == connection_location_rotation_deg

within the documented tolerances. The gate verifies both against the ACTUAL
placed member face and the actual built plate. A missing or contradictory
placement blocks; nothing is defaulted to zero, to a member centre, or to an
assumed orientation.

WHAT THIS IS NOT
================
It is not engineering approval, structural adequacy, fabrication readiness or a
source-issue decision. It is not an AI-extracted value: there is no AI path to
this record, and `provenance` is assigned by the workflow, never chosen by the
client. It never positions a member or the connection by itself — it is
evidence the existing assembly/validation chain checks.
"""
from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.reviewed_core import (
    PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)

#: This module is PURE (no CAD import): the gate, the exception contract and the re-run all
#: consume it. The vocabulary and bounds below are COPIED from the existing owners and pinned
#: to them by tests, exactly as `project_source_set` copies the document-role vocabulary.
SURFACE_REFERENCES = ("START", "END")
MAX_TRANSLATION_MM = 1_000_000_000.0
MAX_ROTATION_DEG = 360.0

__all__ = [
    "PROVENANCE_HUMAN_REVIEWED",
    "PROVENANCE_HUMAN_SUPPLEMENTED",
    "PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS",
    "SUPPORTED_ATTACHMENT_PROVENANCE",
    "UNITS_TRANSLATION_MM",
    "UNITS_ROTATION_DEGREES",
    "ROTATION_CONVENTION",
    "PLATE_FACE_LO",
    "PLATE_FACE_HI",
    "SUPPORTED_PLATE_FACE_REFERENCES",
    "ATTACHMENT_PLACEMENT_REQUIRED_FIELDS",
    "ATTACHMENT_PLACEMENT_OPTIONAL_FIELDS",
    "ATTACHMENT_PLACEMENT_SERVER_OWNED_FIELDS",
    "ATTACHMENT_PLACEMENT_ANSWER_FIELDS",
    "SURFACE_REFERENCES",
    "ATTACHMENT_PLACEMENT_TOLERANCE_MM",
    "ATTACHMENT_ROTATION_TOLERANCE_DEG",
    "AttachmentPlacementError",
    "AttachmentPlacement",
    "attachment_placements_from_answer",
    "attachment_placement_problems",
    "validate_attachment_placements",
    "bind_attachment_placement_answer_to_current_frame",
]

#: The provenance labels are the SHARED reviewed-record vocabulary (imported above).
SUPPORTED_ATTACHMENT_PROVENANCE = (
    PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED,
)

UNITS_TRANSLATION_MM = "mm"
UNITS_ROTATION_DEGREES = "degrees"
ROTATION_CONVENTION = (
    "cq.Location(x, y, z, rotation_x, rotation_y, rotation_z): millimetres and "
    "degrees, right-handed, rotation about the reference origin before translation "
    "— the same convention MemberPlacement and ConnectionLocation use."
)

#: The connection plate's own interface faces. `LO` is the plate's local `<Z`
#: face and `HI` its `>Z` face. The existing supported rotation scope keeps the
#: plate's Z axis aligned with the project Z axis for validation (7Q's documented
#: limitation); this reference is never inferred from proximity.
PLATE_FACE_LO = "LO"
PLATE_FACE_HI = "HI"
SUPPORTED_PLATE_FACE_REFERENCES = (PLATE_FACE_LO, PLATE_FACE_HI)

ATTACHMENT_PLACEMENT_REQUIRED_FIELDS = (
    "member_mark", "surface_reference", "plate_face_reference", "frame_id",
    "offset_mm", "rotation_deg", "source_citation",
)
ATTACHMENT_PLACEMENT_OPTIONAL_FIELDS = ("source_page", "source_document_sha256")
#: `provenance` is assigned by the workflow, never by the client. An answer that
#: names it is refused rather than quietly corrected.
ATTACHMENT_PLACEMENT_SERVER_OWNED_FIELDS = ("provenance",)
ATTACHMENT_PLACEMENT_ANSWER_FIELDS = (
    ATTACHMENT_PLACEMENT_REQUIRED_FIELDS + ATTACHMENT_PLACEMENT_OPTIONAL_FIELDS
)

#: The gates' own alignment tolerance, re-stated for this pure module and pinned by a test
#: to `connection_geometry_consistency.GEOMETRIC_ALIGNMENT_TOLERANCE_MM` (1.0 mm).
ATTACHMENT_PLACEMENT_TOLERANCE_MM = 1.0
ATTACHMENT_ROTATION_TOLERANCE_DEG = 1e-6

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class AttachmentPlacementError(ValueError):
    """A reviewed attachment placement that does not hold together."""


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AttachmentPlacementError(f"{name} must be a non-empty string.")
    return value.strip()


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _number(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AttachmentPlacementError(
            f"{name} must be a real number (got {value!r}); a missing value is never "
            "defaulted to zero.")
    try:
        number = float(value)
    except OverflowError:
        raise AttachmentPlacementError(
            f"{name} must be finite; the supplied integer is too large to represent."
        ) from None
    if math.isnan(number) or math.isinf(number):
        raise AttachmentPlacementError(f"{name} must be finite, not NaN/infinite.")
    return number


def _triple(value: Any, name: str, bound: float, unit: str) -> tuple[float, float, float]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) \
            or len(value) != 3:
        raise AttachmentPlacementError(
            f"{name} must be a three-number [x, y, z] sequence (got {value!r}).")
    numbers = tuple(_number(item, f"{name}[{index}]") for index, item in enumerate(value))
    for index, number in enumerate(numbers):
        if abs(number) > bound:
            raise AttachmentPlacementError(
                f"{name}[{index}] is {number}, outside the documented bound of "
                f"±{bound:g} {unit}.")
    return numbers  # type: ignore[return-value]


@dataclasses.dataclass(frozen=True)
class AttachmentPlacement:
    """One explicit reviewed placement of the connection relative to one member.

    The offset is measured FROM the resolved member attachment face's area
    centroid TO the connection plate's local origin, in project-frame axes. The
    rotation is the connection reference frame's orientation in that frame.
    """

    member_mark: str
    surface_reference: str
    plate_face_reference: str
    frame_id: str
    offset_mm: tuple[float, float, float]
    rotation_deg: tuple[float, float, float]
    source_citation: str
    provenance: str = PROVENANCE_HUMAN_SUPPLEMENTED
    source_page: int | None = None
    source_document_sha256: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "member_mark", _text(self.member_mark, "member_mark"))
        surface = _text(self.surface_reference, "surface_reference")
        if surface not in SURFACE_REFERENCES:
            raise AttachmentPlacementError(
                f"surface_reference must be one of {list(SURFACE_REFERENCES)} "
                f"(got {surface!r}); a surface is never defaulted to END or START.")
        object.__setattr__(self, "surface_reference", surface)
        face = _text(self.plate_face_reference, "plate_face_reference")
        if face not in SUPPORTED_PLATE_FACE_REFERENCES:
            raise AttachmentPlacementError(
                f"plate_face_reference must be one of "
                f"{list(SUPPORTED_PLATE_FACE_REFERENCES)} (got {face!r}).")
        object.__setattr__(self, "plate_face_reference", face)
        object.__setattr__(self, "frame_id", _text(self.frame_id, "frame_id"))
        object.__setattr__(
            self, "offset_mm",
            _triple(self.offset_mm, "offset_mm", MAX_TRANSLATION_MM,
                    UNITS_TRANSLATION_MM))
        object.__setattr__(
            self, "rotation_deg",
            _triple(self.rotation_deg, "rotation_deg", MAX_ROTATION_DEG,
                    UNITS_ROTATION_DEGREES))
        object.__setattr__(
            self, "source_citation", _text(self.source_citation, "source_citation"))
        provenance = _text(self.provenance, "provenance")
        if provenance not in SUPPORTED_ATTACHMENT_PROVENANCE:
            raise AttachmentPlacementError(
                f"provenance must be one of {list(SUPPORTED_ATTACHMENT_PROVENANCE)} "
                f"(got {provenance!r}); there is no AI-extraction path to this record.")
        object.__setattr__(self, "provenance", provenance)
        if self.source_page is not None:
            if isinstance(self.source_page, bool) or not isinstance(self.source_page, int) \
                    or self.source_page < 1:
                raise AttachmentPlacementError(
                    f"source_page must be a positive integer (got {self.source_page!r}).")
        sha = _optional_text(self.source_document_sha256, "source_document_sha256")
        if sha is not None:
            sha = sha.lower()
            if not _SHA256.fullmatch(sha):
                raise AttachmentPlacementError(
                    "source_document_sha256 must be a 64-character SHA-256 digest.")
        object.__setattr__(self, "source_document_sha256", sha)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "member_mark": self.member_mark,
            "surface_reference": self.surface_reference,
            "plate_face_reference": self.plate_face_reference,
            "frame_id": self.frame_id,
            "offset_mm": list(self.offset_mm),
            "rotation_deg": list(self.rotation_deg),
            "source_citation": self.source_citation,
        }
        if self.source_page is not None:
            payload["source_page"] = self.source_page
        if self.source_document_sha256 is not None:
            payload["source_document_sha256"] = self.source_document_sha256
        return payload


def attachment_placements_from_answer(
    answer: Any,
    *,
    provenance: str = PROVENANCE_HUMAN_SUPPLEMENTED,
) -> tuple[AttachmentPlacement, ...]:
    """Validate one ATTACHMENT_PLACEMENT_VALUE payload and build its records.

    SHAPE AND SANITY ONLY. Member existence and coverage are checked against the
    connection's own member set by `attachment_placement_problems`; geometric
    consistency is checked against the actual assembly by
    `attachment_placement_geometry_problems`. Nothing is defaulted.
    """
    if isinstance(answer, (str, bytes)) or not isinstance(answer, (list, tuple)) \
            or not answer:
        raise AttachmentPlacementError(
            "ATTACHMENT_PLACEMENT_VALUE requires a non-empty sequence of "
            "attachment-placement objects (got "
            f"{type(answer).__name__}).")
    placements: list[AttachmentPlacement] = []
    seen_marks: set[str] = set()
    for index, entry in enumerate(answer, start=1):
        if not isinstance(entry, Mapping):
            raise AttachmentPlacementError(
                f"attachment placement {index} must be an object (got {entry!r}).")
        owned = sorted(set(entry) & set(ATTACHMENT_PLACEMENT_SERVER_OWNED_FIELDS))
        if owned:
            raise AttachmentPlacementError(
                f"attachment placement {index} names server-owned field(s) {owned}; "
                "provenance is assigned by the workflow, never chosen by the client.")
        unknown = sorted(set(entry) - set(ATTACHMENT_PLACEMENT_ANSWER_FIELDS))
        if unknown:
            raise AttachmentPlacementError(
                f"attachment placement {index} names unknown field(s) {unknown}.")
        missing = [name for name in ATTACHMENT_PLACEMENT_REQUIRED_FIELDS
                   if name not in entry]
        if missing:
            raise AttachmentPlacementError(
                f"attachment placement {index} is missing required field(s) {missing}; "
                "no offset, rotation, frame, surface or citation is ever inferred.")
        placement = AttachmentPlacement(
            member_mark=entry["member_mark"],
            surface_reference=entry["surface_reference"],
            plate_face_reference=entry["plate_face_reference"],
            frame_id=entry["frame_id"],
            offset_mm=entry["offset_mm"],
            rotation_deg=entry["rotation_deg"],
            source_citation=entry["source_citation"],
            provenance=provenance,
            source_page=entry.get("source_page"),
            source_document_sha256=entry.get("source_document_sha256"),
        )
        if placement.member_mark in seen_marks:
            raise AttachmentPlacementError(
                f"member {placement.member_mark!r} has more than one attachment "
                "placement; each connected member has exactly one.")
        seen_marks.add(placement.member_mark)
        placements.append(placement)
    return tuple(placements)


def _coerce(placements: Sequence[Any]) -> tuple[AttachmentPlacement, ...]:
    values: list[AttachmentPlacement] = []
    for entry in placements:
        if isinstance(entry, AttachmentPlacement):
            values.append(entry)
        elif isinstance(entry, Mapping):
            values.append(attachment_placements_from_answer([entry], provenance=(
                entry.get("provenance") or PROVENANCE_HUMAN_SUPPLEMENTED))[0])
        else:
            raise AttachmentPlacementError(
                f"an attachment placement must be an AttachmentPlacement or a mapping "
                f"(got {entry!r}).")
    return tuple(values)


def _location_rotation(location: Any) -> tuple[float, float, float] | None:
    if not isinstance(location, Mapping):
        return None
    values = tuple(location.get(name) for name in (
        "rotation_x", "rotation_y", "rotation_z"))
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           for value in values):
        return None
    return tuple(float(value) for value in values)  # type: ignore[return-value]


def attachment_placement_problems(
    placements: Sequence[Any],
    *,
    connected_members: Sequence[str],
    location: Any = None,
    require_complete: bool = True,
) -> tuple[str, ...]:
    """Why these placements cannot support the connection, before any geometry.

    Checks identity, exact coverage, frame agreement and rotation agreement with
    the reviewed connection location. The offset is checked against the actual
    member face and built plate by `attachment_placement_geometry_problems`.
    """
    problems: list[str] = []
    try:
        values = _coerce(placements)
    except AttachmentPlacementError as invalid:
        return (str(invalid),)

    if not values:
        return (
            "No explicit attachment placement is recorded. Every connected member "
            "needs member_mark, surface_reference, plate_face_reference, frame_id, "
            "offset_mm, rotation_deg and a source citation; no offset is defaulted to "
            "zero and no orientation is assumed.",
        ) if require_complete else ()

    marks = [value.member_mark for value in values]
    duplicates = sorted({mark for mark in marks if marks.count(mark) > 1})
    if duplicates:
        problems.append(
            f"duplicate attachment placement for member mark(s) {duplicates}; each "
            "connected member has exactly one.")
    expected = {str(mark) for mark in connected_members}
    unknown = sorted(set(marks) - expected)
    if unknown:
        problems.append(
            f"attachment placement names member mark(s) {unknown} that are not among "
            f"this connection's connected members {sorted(expected)}.")
    if require_complete:
        missing = sorted(expected - set(marks))
        if missing:
            problems.append(
                f"no attachment placement is recorded for connected member(s) {missing}; "
                "every connected member needs exactly one explicit placement.")

    frames = {value.frame_id for value in values}
    if len(frames) > 1:
        problems.append(
            f"attachment placements name different coordinate frames {sorted(frames)}; "
            "one connection is placed in one declared frame.")
    location_frame = location.get("frame_id") if isinstance(location, Mapping) else None
    if isinstance(location_frame, str) and location_frame.strip() \
            and frames and frames != {location_frame}:
        problems.append(
            f"attachment placement frame(s) {sorted(frames)} do not match the reviewed "
            f"connection location's frame {location_frame!r}.")

    # M62 — even when no independent location is supplied, the placements must state ONE
    # orientation. This is the pre-geometry counterpart of the M61 geometry derivation.
    first_rotation = values[0].rotation_deg
    for value in values[1:]:
        if any(abs(value.rotation_deg[index] - first_rotation[index])
               > ATTACHMENT_ROTATION_TOLERANCE_DEG for index in range(3)):
            problems.append(
                f"attachment placement for member {value.member_mark!r} states "
                f"rotation_deg {value.rotation_deg!r}, which differs from member "
                f"{values[0].member_mark!r}'s {first_rotation!r}; the placements do not "
                "state ONE connection orientation.")
            break

    location_rotation = _location_rotation(location)
    if location_rotation is not None:
        for value in values:
            if any(abs(value.rotation_deg[index] - location_rotation[index])
                   > ATTACHMENT_ROTATION_TOLERANCE_DEG for index in range(3)):
                problems.append(
                    f"attachment placement for member {value.member_mark!r} states "
                    f"rotation_deg {value.rotation_deg!r}, which does not match the "
                    f"reviewed connection location rotation {location_rotation!r}; the "
                    "connection reference frame has ONE orientation.")
    return tuple(problems)


def validate_attachment_placements(
    placements: Sequence[Any],
    *,
    connected_members: Sequence[str],
    location: Any = None,
    require_complete: bool = True,
) -> None:
    """Raise AttachmentPlacementError with every pre-geometry problem, or return."""
    problems = attachment_placement_problems(
        placements, connected_members=connected_members, location=location,
        require_complete=require_complete,
    )
    if problems:
        raise AttachmentPlacementError(" ".join(problems))


def bind_attachment_placement_answer_to_current_frame(
    answer: Any, *, current_frame_id: str | None,
) -> tuple[Any, str | None]:
    """Compare every placement's frame identity with the project's CURRENT frame.

    Returns `(answer_copy, None)` when every entry names the current frame, else
    `(None, reason)`. Coordinates are carried verbatim; no frame is chosen here.
    A missing/unknown current frame and a missing/stale identity are refusals.
    """
    if not isinstance(current_frame_id, str) or not current_frame_id.strip():
        return None, "the project has no ONE coordinate frame in force"
    if isinstance(answer, (str, bytes)) or not isinstance(answer, (list, tuple)) \
            or not answer:
        return None, "the attachment placement answer is not a non-empty sequence"
    copied: list[dict[str, Any]] = []
    for index, entry in enumerate(answer, start=1):
        if not isinstance(entry, Mapping):
            return None, f"attachment placement {index} is not an object"
        frame = entry.get("frame_id")
        if not isinstance(frame, str) or not frame.strip():
            return None, f"attachment placement {index} names no frame identity"
        if frame != current_frame_id:
            return None, (
                f"attachment placement {index} names frame {frame!r}, but the frame in "
                f"force is {current_frame_id!r}")
        copied.append(dict(entry))
    return tuple(copied), None
