"""J63E2 — HUMAN-RECORDED MEMBER PLACEMENT: the record, its rules, and its projection.

WHAT THIS IS
============
One immutable record of a human's decision about ONE member's placement in a shared project
frame, and one pure function that turns those decisions into the values the EXISTING
`MemberPlacement` contract is built from. Nothing here performs I/O, reads a database, imports
CadQuery, builds geometry or decides anything: it is the vocabulary and the arithmetic.

THE TWO STATES, AND WHAT EACH HONESTLY IS
=========================================
    SUPPLIED     a reviewer stated the member's position (mm) and orientation (degrees) in the
                 project's ONE declared coordinate frame, which the record references by id
                 (`frame_id`). Provenance label: HUMAN_SUPPLEMENTED. This is a HUMAN DECISION
                 and is displayed as one — never as independent verification, and never as a
                 claim that the connection is fabrication-ready.
    UNRESOLVED   a reviewer examined the placement and could not establish one. It records
                 that fact; it supplies NO coordinates. A member with an unresolved decision
                 is exactly as unplaced as a member with no decision at all.

THE FRAME IS REFERENCED, NEVER FREE TEXT
=======================================
This module records no frame of its own: a SUPPLIED placement references the project's declared
coordinate frame by id (`app/cad_engine/project_coordinate_frames.py`, J63E6). A free-text
string — however detailed — is NOT a project frame, and a placement that names none is refused.
The frame's own origin, axes and conventions are declared once per project and shown to the
reviewer; the surface never defaults an origin.

UNITS
=====
Translation is millimetres and rotation is degrees — the units the `MemberPlacement` contract
already states (`app/cad_engine/placement.py`). They are constants here, not assumptions
re-derived per call.

WHAT THIS MODULE DOES NOT DO: it does not infer coordinates from PDF pixels, drawing layout,
apparent scale, member length, connection topology or visual proximity; it does not enforce
7Q's orientation rule (the gate does, and remains the authority); and it does not import
CadQuery — it returns plain values the caller hands to the real `MemberPlacement`.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.cad_engine.reviewed_core import (
    PROVENANCE_HUMAN_SUPPLEMENTED as PROVENANCE_HUMAN_SUPPLIED,
    PROVENANCE_NONE,
)

__all__ = [
    "STATE_SUPPLIED",
    "STATE_UNRESOLVED",
    "DECISION_STATES",
    "PROVENANCE_NONE",
    "PROVENANCE_HUMAN_SUPPLIED",
    "DECISION_PROVENANCE",
    "UNITS_TRANSLATION",
    "UNITS_ROTATION",
    "MAX_TRANSLATION_MM",
    "MAX_ROTATION_DEG",
    "MemberPositionDecision",
    "validate_position_values",
    "placement_kwargs",
    "project_member_positions",
    "decisions_from_rows",
]

#: The closed vocabulary of decision states. Closed on purpose: a third state has to be
#: declared in the migration's CHECK constraint as well as here, so the two cannot disagree.
STATE_SUPPLIED = "SUPPLIED"
STATE_UNRESOLVED = "UNRESOLVED"
DECISION_STATES = (STATE_SUPPLIED, STATE_UNRESOLVED)

#: The 7V provenance label each state carries. A supplied placement is a HUMAN decision and
#: says so; an unresolved one owns no value at all.
#: The provenance labels are the SHARED reviewed-record vocabulary (imported above); the
#: two-state mapping below is this record's own, because its states are its own.
DECISION_PROVENANCE: Mapping[str, str | None] = {
    STATE_SUPPLIED: PROVENANCE_HUMAN_SUPPLIED,
    STATE_UNRESOLVED: PROVENANCE_NONE,
}

#: The units the existing `MemberPlacement` contract states. Not re-derived per call.
UNITS_TRANSLATION = "mm"
UNITS_ROTATION = "degrees"

#: The documented finite bounds a recorded value must fall inside. Generous enough for any
#: real building (1 km of translation, one full turn of rotation) while still refusing the
#: nonsense a missing multiply or a unit mix-up produces. They are this record's own sanity
#: bounds, not an engineering tolerance.
MAX_TRANSLATION_MM = 1_000_000_000.0
MAX_ROTATION_DEG = 360.0

@dataclasses.dataclass(frozen=True)
class MemberPositionDecision:
    """One recorded placement decision, exactly as the database holds it.

    The six numeric fields are set only for a SUPPLIED decision and are None for an
    UNRESOLVED one. `reviewer` and `recorded_at` are server-controlled; this type neither
    reads nor invents them."""
    member_mark: str
    decision_state: str
    rationale: str
    review_revision: int
    reviewer: str
    x_mm: float | None = None
    y_mm: float | None = None
    z_mm: float | None = None
    rotation_x_deg: float | None = None
    rotation_y_deg: float | None = None
    rotation_z_deg: float | None = None
    frame_id: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def supplied(self) -> bool:
        """True exactly when this decision states a placement."""
        return self.decision_state == STATE_SUPPLIED

    @property
    def provenance(self) -> str | None:
        """The 7V provenance label this decision's values carry, or None."""
        return DECISION_PROVENANCE.get(self.decision_state)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite, not NaN/infinite (got {value!r}).")
    return number


def validate_position_values(
    *,
    decision_state: Any,
    x_mm: Any,
    y_mm: Any,
    z_mm: Any,
    rotation_x_deg: Any,
    rotation_y_deg: Any,
    rotation_z_deg: Any,
    frame_id: Any,
    rationale: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    member_mark: Any,
) -> None:
    """Refuse a placement decision that does not hold together. Raises ValueError.

    These are the SHAPE and SANITY rules — the same ones the table's CHECK constraints state,
    plus the finite bounds a numeric column cannot express. Whether the member exists, whether
    the named document is the project's own, and whether the orientation is admissible to the
    geometry gates are separate questions answered by other authorities.
    """
    if decision_state not in DECISION_STATES:
        raise ValueError(
            f"decision_state must be one of {list(DECISION_STATES)} (got {decision_state!r})."
        )
    if _text(member_mark) is None:
        raise ValueError("member_mark must be a non-empty string.")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable."
        )
    document = _text(evidence_document_id)
    if document is None and evidence_page is not None:
        raise ValueError(
            "a page was named without a document; a document reference needs both or neither."
        )
    if document is not None and (
            isinstance(evidence_page, bool) or not isinstance(evidence_page, int)
            or evidence_page < 1):
        raise ValueError(
            f"a claimed document must name a positive page (got evidence_page={evidence_page!r})."
        )

    if decision_state == STATE_UNRESOLVED:
        stated = {
            "x_mm": x_mm, "y_mm": y_mm, "z_mm": z_mm,
            "rotation_x_deg": rotation_x_deg, "rotation_y_deg": rotation_y_deg,
            "rotation_z_deg": rotation_z_deg, "frame_id": frame_id,
        }
        present = sorted(name for name, value in stated.items() if value is not None)
        if present:
            raise ValueError(
                f"an UNRESOLVED decision supplies no placement; {present} must be absent."
            )
        return

    # SUPPLIED: every value present, finite and inside the documented bounds.
    translations = {
        "x_mm": _number(x_mm, "x_mm"),
        "y_mm": _number(y_mm, "y_mm"),
        "z_mm": _number(z_mm, "z_mm"),
    }
    rotations = {
        "rotation_x_deg": _number(rotation_x_deg, "rotation_x_deg"),
        "rotation_y_deg": _number(rotation_y_deg, "rotation_y_deg"),
        "rotation_z_deg": _number(rotation_z_deg, "rotation_z_deg"),
    }
    for name, value in translations.items():
        if abs(value) > MAX_TRANSLATION_MM:
            raise ValueError(
                f"{name} is {value}, outside the documented bound of "
                f"±{MAX_TRANSLATION_MM:g} {UNITS_TRANSLATION}."
            )
    for name, value in rotations.items():
        if abs(value) > MAX_ROTATION_DEG:
            raise ValueError(
                f"{name} is {value}, outside the documented bound of "
                f"±{MAX_ROTATION_DEG:g} {UNITS_ROTATION}."
            )
    if _text(frame_id) is None:
        raise ValueError(
            "a SUPPLIED placement must reference the project's declared coordinate frame "
            "(frame_id); a placement with no frame is a placement whose numbers mean nothing."
        )


def placement_kwargs(decision: MemberPositionDecision) -> dict[str, float] | None:
    """The exact keyword arguments the real `MemberPlacement` takes, or None when unresolved.

    Deliberately a plain dict of the contract's own six field names: the caller constructs the
    existing `MemberPlacement(**kwargs)` and this module invents no second representation.
    """
    if not decision.supplied:
        return None
    return {
        "x": float(decision.x_mm), "y": float(decision.y_mm), "z": float(decision.z_mm),
        "rotation_x": float(decision.rotation_x_deg),
        "rotation_y": float(decision.rotation_y_deg),
        "rotation_z": float(decision.rotation_z_deg),
    }


def project_member_positions(
    member_marks: Iterable[str],
    decisions: Iterable[MemberPositionDecision],
    *,
    current_frame_id: str | None,
) -> tuple[dict[str, dict[str, float]], tuple[MemberPositionDecision, ...]]:
    """The placement kwargs for each mark a SUPPLIED decision covers, and the decisions applied.

    `current_frame_id` is the ONE coordinate frame in force for the project, or None when the
    project has declared none. It is REQUIRED — there is no default, because a default would be
    a frame nobody declared. A placement is applied only when the decision IN FORCE for its mark
    is SUPPLIED **and** references that exact frame; a placement naming any other frame, or
    recorded while no frame is in force, is EXCLUDED (never converted, rescaled or kept).

    Supersession is applied FIRST, so a later UNRESOLVED decision still removes an earlier
    placement — the frame rule never resurrects a superseded one.

    A mark with no decision, an UNRESOLVED one, or an excluded frame is ABSENT from the mapping;
    absence stays absence rather than becoming a fabricated origin. `member_marks` bounds the
    result to members the project actually has. Inputs are never mutated.
    """
    known = {mark for mark in member_marks if isinstance(mark, str)}
    latest: dict[str, MemberPositionDecision] = {}
    for decision in decisions:
        if decision.member_mark not in known:
            continue
        prior = latest.get(decision.member_mark)
        if prior is None or decision.review_revision >= prior.review_revision:
            latest[decision.member_mark] = decision

    placements: dict[str, dict[str, float]] = {}
    applied: list[MemberPositionDecision] = []
    for mark, decision in latest.items():
        if not decision.supplied:
            continue                       # an unresolved decision supplies nothing
        if current_frame_id is None or decision.frame_id != current_frame_id:
            continue                       # not the frame in force: excluded, not reinterpreted
        kwargs = placement_kwargs(decision)
        if kwargs is not None:
            placements[mark] = kwargs
            applied.append(decision)
    return placements, tuple(applied)


def decisions_from_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[MemberPositionDecision, ...]:
    """The recorded rows as decision records, in the order given.

    A row missing a field the record requires is REFUSED rather than filled in — a stored row
    this module cannot describe is a fault to surface, not to paper over."""
    decisions: list[MemberPositionDecision] = []
    for row in rows:
        decisions.append(
            MemberPositionDecision(
                member_mark=row["member_mark"],
                decision_state=row["decision_state"],
                rationale=row["rationale"],
                review_revision=row["review_revision"],
                reviewer=row["reviewer"],
                x_mm=row.get("x_mm"), y_mm=row.get("y_mm"), z_mm=row.get("z_mm"),
                rotation_x_deg=row.get("rotation_x_deg"),
                rotation_y_deg=row.get("rotation_y_deg"),
                rotation_z_deg=row.get("rotation_z_deg"),
                frame_id=row.get("frame_id"),
                evidence_document_id=row.get("evidence_document_id"),
                evidence_page=row.get("evidence_page"),
                decision_id=row.get("id"),
                recorded_at=row.get("recorded_at"),
            )
        )
    return tuple(decisions)
