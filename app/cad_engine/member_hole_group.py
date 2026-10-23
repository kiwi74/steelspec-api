"""EXPLICITLY REVIEWED MEMBER-FACE HOLE GROUP.

A member-face hole group is a HUMAN-REVIEWED statement about holes in one EA angle
member — separate from the connection plate's own hole group. It is not inferred from
drawing text, extraction confidence, a section label, or another member's geometry.

SOURCE BOUNDARY
===============
The Selby CL004 detail is EVIDENCE: it shows 2 x 18 holes on a 165 x 90 leg face with
the chains 38|90|37 and 45|45. It does not state which leg/face the detail maps onto,
a datum/end orientation for the asymmetric 38|37 chain, or the CL004-to-PL008
attachment offset/orientation. Those remain HUMAN DECISIONS. This module records the
reviewer's explicit choices; it never chooses them from the source text.

FACE FRAMES (supported, closed set)
===================================
The EA profile is an L-shape in the member's local X/Y plane, extruded along +Z from
z=0 (START) to z=length (END):
  * OUTER_HORIZONTAL: the outer face at y=0, spanning x in [0, width], normal -Y.
    Hole axis along Y. Face coordinates: across_leg = x, along_length = z (or
    length - z when datum_end == END).
  * OUTER_VERTICAL: the outer face at x=0, spanning y in [0, width], normal -X.
    Hole axis along X. Face coordinates: across_leg = y, along_length = z (or
    length - z when datum_end == END).

Only the two OUTER faces are supported in this slice. The inner faces at y=thickness
and x=thickness are not rectangular full-leg faces and their face selection is
ambiguous without more geometry; they are refused rather than approximated.

THE HOLE-ONLY FACE ZONE
=======================
The other leg meets the outer face at the corner. A hole whose across coordinate is
within one radius of the corner would also cut the other leg, so the reviewed centre
must satisfy thickness + radius < across_leg < width - radius. The face detail still
shows the full leg width; it does not pretend the whole width is clear of the other
leg.
"""
from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Mapping
from typing import Any

from app.cad_engine.reviewed_core import (
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)

__all__ = [
    "FACE_OUTER_HORIZONTAL",
    "FACE_OUTER_VERTICAL",
    "SUPPORTED_FACES",
    "DATUM_START",
    "DATUM_END",
    "SUPPORTED_DATUMS",
    "PROVENANCE_HUMAN_REVIEWED",
    "PROVENANCE_HUMAN_SUPPLEMENTED",
    "SUPPORTED_PROVENANCE",
    "MemberHoleValidationError",
    "MemberHoleGroup",
    "MEMBER_HOLE_ANSWER_FIELDS",
    "MEMBER_HOLE_ANSWER_OPTIONAL_FIELDS",
    "member_hole_group_from_answer",
]

FACE_OUTER_HORIZONTAL = "OUTER_HORIZONTAL"
FACE_OUTER_VERTICAL = "OUTER_VERTICAL"
SUPPORTED_FACES = (FACE_OUTER_HORIZONTAL, FACE_OUTER_VERTICAL)

DATUM_START = "START"
DATUM_END = "END"
SUPPORTED_DATUMS = (DATUM_START, DATUM_END)

#: The provenance labels are the SHARED reviewed-record vocabulary (imported above).
SUPPORTED_PROVENANCE = (PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED)

_SHA256 = re.compile(r"[0-9a-f]{64}")

#: The complete reviewed-answer schema. Every required key must be present; unknown keys
#: (including a caller-chosen `provenance`) are refused. Provenance is the HUMAN_* label
#: the workflow assigns to a supplied reviewed answer, not a reviewer-selectable field.
MEMBER_HOLE_ANSWER_FIELDS = (
    "member_mark",
    "section_name",
    "section_family",
    "length_mm",
    "quantity",
    "face",
    "datum_end",
    "hole_count",
    "diameter_mm",
    "centres",
    "source_citation",
)
MEMBER_HOLE_ANSWER_OPTIONAL_FIELDS = (
    "source_page",
    "source_document_sha256",
    "unresolved_notes",
)


class MemberHoleValidationError(ValueError):
    """A reviewed member-hole group that does not hold together."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MemberHoleValidationError(f"{field} must be a non-empty string")
    return value.strip()


def _positive_float(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MemberHoleValidationError(f"{field} must be a real number (got {value!r})")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise MemberHoleValidationError(f"{field} must be positive and finite (got {value!r})")
    return number


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise MemberHoleValidationError(f"{field} must be a positive integer (got {value!r})")
    return value


@dataclasses.dataclass(frozen=True)
class MemberHoleGroup:
    """One explicitly reviewed hole group on one EA member's outer leg face.

    `centres` are `(along_length_mm, across_leg_mm)` in the face frame defined by
    `face` and `datum_end`. They are the reviewer's coordinates, never derived from
    the sheet's chains.
    """
    member_mark: str
    section_name: str
    section_family: str
    length_mm: float
    quantity: int
    face: str
    datum_end: str
    hole_count: int
    diameter_mm: float
    centres: tuple[tuple[float, float], ...]
    source_citation: str
    provenance: str
    source_page: int | None = None
    source_document_sha256: str | None = None
    unresolved_notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "member_mark", _text(self.member_mark, "member_mark"))
        object.__setattr__(self, "section_name", _text(self.section_name, "section_name"))
        object.__setattr__(self, "section_family", _text(self.section_family, "section_family"))
        object.__setattr__(self, "length_mm", _positive_float(self.length_mm, "length_mm"))
        object.__setattr__(self, "quantity", _positive_int(self.quantity, "quantity"))
        object.__setattr__(self, "face", _text(self.face, "face"))
        object.__setattr__(self, "datum_end", _text(self.datum_end, "datum_end"))
        object.__setattr__(self, "hole_count", _positive_int(self.hole_count, "hole_count"))
        object.__setattr__(self, "diameter_mm", _positive_float(self.diameter_mm, "diameter_mm"))
        object.__setattr__(self, "source_citation", _text(self.source_citation, "source_citation"))
        object.__setattr__(self, "provenance", _text(self.provenance, "provenance"))

        if self.section_family.upper() != "EA":
            raise MemberHoleValidationError(
                f"section_family must be 'EA' for this capability (got {self.section_family!r})")
        if self.face not in SUPPORTED_FACES:
            raise MemberHoleValidationError(
                f"face must be one of {list(SUPPORTED_FACES)} (got {self.face!r})")
        if self.datum_end not in SUPPORTED_DATUMS:
            raise MemberHoleValidationError(
                f"datum_end must be one of {list(SUPPORTED_DATUMS)} (got {self.datum_end!r})")
        if self.provenance not in SUPPORTED_PROVENANCE:
            raise MemberHoleValidationError(
                f"provenance must be one of {list(SUPPORTED_PROVENANCE)} "
                f"(got {self.provenance!r}); an AI-extracted or unattributed value is never "
                "a reviewed member-hole group")
        if self.source_page is not None:
            _positive_int(self.source_page, "source_page")
        if self.source_document_sha256 is not None:
            if not isinstance(self.source_document_sha256, str) \
                    or not _SHA256.fullmatch(self.source_document_sha256):
                raise MemberHoleValidationError(
                    "source_document_sha256 must be a lowercase 64-character SHA-256 when supplied")
        if not isinstance(self.centres, tuple) or not self.centres:
            raise MemberHoleValidationError("centres must be a non-empty tuple of pairs")
        cleaned: list[tuple[float, float]] = []
        for index, pair in enumerate(self.centres, start=1):
            if isinstance(pair, (str, bytes)) or not isinstance(pair, (list, tuple)) \
                    or len(pair) != 2:
                raise MemberHoleValidationError(
                    f"centres entry {index} must be a (along_length_mm, across_leg_mm) pair "
                    f"(got {pair!r})")
            along = _positive_float(pair[0], f"centres[{index}].along_length_mm")
            across = _positive_float(pair[1], f"centres[{index}].across_leg_mm")
            cleaned.append((along, across))
        cleaned_tuple = tuple(cleaned)
        if len(cleaned_tuple) != self.hole_count:
            raise MemberHoleValidationError(
                f"hole_count is {self.hole_count} but {len(cleaned_tuple)} centres were supplied")
        object.__setattr__(self, "centres", cleaned_tuple)
        if not isinstance(self.unresolved_notes, tuple) or not all(
                isinstance(note, str) and note.strip() for note in self.unresolved_notes):
            raise MemberHoleValidationError(
                "unresolved_notes must be a tuple of non-empty strings")

    def bind(self, validated_member, quantity: int) -> None:
        """Bind this reviewed group to one validated EA member, or refuse.

        Checks identity, section, family, length, quantity, the face frame and the
        hole geometry. It never adjusts a value to make the group fit.
        """
        if self.member_mark != validated_member.mark:
            raise MemberHoleValidationError(
                f"member_mark {self.member_mark!r} does not match the member "
                f"{validated_member.mark!r}")
        if str(validated_member.section).strip().upper() != self.section_name.upper():
            raise MemberHoleValidationError(
                f"section_name {self.section_name!r} does not match the member section "
                f"{validated_member.section!r}")
        properties = validated_member.section_properties or {}
        if str(properties.get("family") or "").strip().upper() != "EA":
            raise MemberHoleValidationError(
                f"member {validated_member.mark!r} is not an EA profile; member-face holes "
                "are supported on EA members only")
        try:
            length_mm = float(validated_member.length_mm)
        except (TypeError, ValueError):
            raise MemberHoleValidationError(
                f"member {validated_member.mark!r} has no numeric length") from None
        if not math.isclose(length_mm, self.length_mm, rel_tol=0.0, abs_tol=1e-9):
            raise MemberHoleValidationError(
                f"length_mm {self.length_mm!r} does not match the member length "
                f"{length_mm!r}")
        if quantity != self.quantity:
            raise MemberHoleValidationError(
                f"quantity {self.quantity!r} does not match the member quantity {quantity!r}")
        width = properties.get("width")
        thickness = properties.get("thickness")
        for field_name, value in (("width", width), ("thickness", thickness)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(float(value)) or float(value) <= 0:
                raise MemberHoleValidationError(
                    f"member section has no positive finite {field_name} for the face frame")
        width = float(width)
        thickness = float(thickness)
        radius = self.diameter_mm / 2.0
        if not (radius < length_mm - radius):
            raise MemberHoleValidationError("the member is too short for the reviewed hole diameter")
        resolved: list[tuple[float, float]] = []
        for index, (along, across) in enumerate(self.centres, start=1):
            along_face = along if self.datum_end == DATUM_START else length_mm - along
            if not (radius < along_face < length_mm - radius):
                raise MemberHoleValidationError(
                    f"centre {index} along_length {along!r} lies outside the face's "
                    f"length ({length_mm:g} mm) with the reviewed diameter")
            if not (thickness + radius < across < width - radius):
                raise MemberHoleValidationError(
                    f"centre {index} across_leg {across!r} is outside the single-leg hole "
                    f"zone ({thickness + radius:g} < across < {width - radius:g} mm); a "
                    "hole in the corner would also cut the other leg")
            resolved.append((along_face, across))
        for i, (a1, b1) in enumerate(resolved):
            for j, (a2, b2) in enumerate(resolved):
                if j <= i:
                    continue
                distance = math.hypot(a1 - a2, b1 - b2)
                if distance < self.diameter_mm:
                    raise MemberHoleValidationError(
                        f"centres {i + 1} and {j + 1} are {distance:g} mm apart, less than the "
                        f"reviewed diameter {self.diameter_mm:g} mm; overlapping holes are refused")


def member_hole_group_from_answer(
        answer: Any, *, provenance: str = PROVENANCE_HUMAN_SUPPLEMENTED,
) -> MemberHoleGroup:
    """Build one MemberHoleGroup from a complete reviewed answer mapping.

    This is shape/contract validation only. The workflow binds the returned group to
    the actual assembly member (`MemberHoleGroup.bind`) before dispatch. Missing,
    unknown or contradictory keys are refused; nothing is defaulted from the drawing.
    """
    if not isinstance(answer, Mapping):
        raise MemberHoleValidationError(
            f"the member-hole review answer must be a mapping (got {type(answer).__name__})")
    keys = set(answer)
    required = set(MEMBER_HOLE_ANSWER_FIELDS)
    optional = set(MEMBER_HOLE_ANSWER_OPTIONAL_FIELDS)
    missing = sorted(required - keys)
    unknown = sorted(keys - required - optional)
    if missing:
        raise MemberHoleValidationError(
            f"the member-hole review answer is missing {missing}")
    if unknown:
        raise MemberHoleValidationError(
            f"the member-hole review answer has unknown key(s) {unknown}; a reviewer "
            "cannot choose the provenance label and no other field is inferred")
    centres = answer["centres"]
    if isinstance(centres, (str, bytes)) or not isinstance(centres, (list, tuple)):
        raise MemberHoleValidationError(
            "centres must be a sequence of (along_length_mm, across_leg_mm) pairs")
    notes = answer.get("unresolved_notes", ())
    if isinstance(notes, (str, bytes)) or not isinstance(notes, (list, tuple)):
        raise MemberHoleValidationError("unresolved_notes must be a sequence of strings")
    return MemberHoleGroup(
        member_mark=answer["member_mark"],
        section_name=answer["section_name"],
        section_family=answer["section_family"],
        length_mm=answer["length_mm"],
        quantity=answer["quantity"],
        face=answer["face"],
        datum_end=answer["datum_end"],
        hole_count=answer["hole_count"],
        diameter_mm=answer["diameter_mm"],
        centres=tuple(tuple(pair) if isinstance(pair, (list, tuple)) else pair
                      for pair in centres),
        source_citation=answer["source_citation"],
        provenance=provenance,
        source_page=answer.get("source_page"),
        source_document_sha256=answer.get("source_document_sha256"),
        unresolved_notes=tuple(notes),
    )
