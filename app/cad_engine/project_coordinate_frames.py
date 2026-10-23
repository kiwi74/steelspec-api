"""J63E6 — THE PROJECT COORDINATE FRAME: one declared frame per project.

WHAT THIS IS
============
The record of a human's declaration of the ONE project-wide coordinate frame every supplied
member placement is expressed in, plus a pure reader that names the frame currently in force.
Nothing here performs I/O, imports CadQuery, builds geometry or decides anything.

WHY A FRAME RECORD EXISTS
=========================
`MemberPlacement` carries six numbers and NO frame (`app/cad_engine/placement.py`: "no
coordinate-system abstraction beyond 'one shared project frame'"). J63E2 recorded a per-member
free-text frame, which meant two members could be placed in different frames and projected
together — a defect the J63E3 audit confirmed and J63E4 reported. A frame is therefore declared
ONCE per project and every supplied placement REFERENCES it. No arbitrary free-text string
qualifies as a project frame.

WHAT THE DECLARATION IS, AND IS NOT
===================================
It is a HUMAN DECLARATION of the origin, axes, units and handedness the millimetre values are
measured in, optionally citing a source document. It is NOT independent engineering approval:
nothing here verifies that the declaration matches the drawing's datum, and no reviewer's
statement makes it engineer-verified. The reviewer screen must say so.

UNITS ARE FIXED
===============
Millimetres, degrees and a right-handed system — the only convention the geometry contract
supports. They are constants here and in the table's CHECK constraints, so code and schema
cannot disagree and no conversion is ever performed.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "UNITS_MM",
    "ROTATION_UNITS_DEGREES",
    "HANDEDNESS_RIGHT_HANDED",
    "PREFERRED_SOURCE_ROLES",
    "ACCEPTED_SOURCE_ROLES",
    "FRAME_STATE_CURRENT",
    "FRAME_STATE_NONE_DECLARED",
    "FRAME_STATE_AMBIGUOUS",
    "FRAME_STATE_UNREADABLE",
    "FRAME_STATE_NOT_READ",
    "FRAME_STATES",
    "ProjectCoordinateFrame",
    "validate_frame_declaration",
    "frame_from_rows",
    "current_frame",
    "current_frame_state",
    "source_role_is_preferred",
]

#: The states a project's "current frame" can be in — ONE closed vocabulary, shared by every
#: surface that reports it. NONE_DECLARED and AMBIGUOUS are DIFFERENT facts and are never merged:
#: one says no frame is in force, the other says more than one is, and NEITHER names a frame.
#: UNREADABLE says the store could not be read; NOT_READ says the caller did not ask. No state
#: here is a frame, and none of them is ever turned into one.
FRAME_STATE_CURRENT = "CURRENT"
FRAME_STATE_NONE_DECLARED = "NONE_DECLARED"
FRAME_STATE_AMBIGUOUS = "AMBIGUOUS"
FRAME_STATE_UNREADABLE = "UNREADABLE"
FRAME_STATE_NOT_READ = "NOT_READ"
FRAME_STATES = (
    FRAME_STATE_CURRENT,
    FRAME_STATE_NONE_DECLARED,
    FRAME_STATE_AMBIGUOUS,
    FRAME_STATE_UNREADABLE,
    FRAME_STATE_NOT_READ,
)

#: The fixed conventions. Stored on every row so the declaration is self-describing, and
#: pinned in the migration's CHECK constraints so the two cannot disagree.
UNITS_MM = "mm"
ROTATION_UNITS_DEGREES = "degrees"
HANDEDNESS_RIGHT_HANDED = "RIGHT_HANDED"

#: Which document roles a frame declaration should rest on. A PREFERENCE, not an authority
#: claim: a preferred role does not make the declaration correct, and citing any document does
#: not make it authoritative.
PREFERRED_SOURCE_ROLES = ("STRUCTURAL_GA", "SCHEDULE")
#: Roles a declaration may cite. DETAIL is accepted because a set-out detail may genuinely
#: carry the datum; every other role is refused rather than silently tolerated.
ACCEPTED_SOURCE_ROLES = PREFERRED_SOURCE_ROLES + ("DETAIL",)


@dataclasses.dataclass(frozen=True)
class ProjectCoordinateFrame:
    """One declared frame, exactly as the database holds it.

    `current` is the ONE frame in force for the project: the database keeps it unique per
    project, and invalidation retires it without deleting it. A frame is never rewritten."""
    project_id: str
    frame_revision: int
    name: str
    origin_description: str
    x_axis_description: str
    y_axis_description: str
    z_axis_description: str
    units: str
    rotation_units: str
    handedness: str
    rationale: str
    declared_by: str
    current: bool = True
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    frame_id: str | None = None
    declared_at: str | None = None

    @property
    def is_current(self) -> bool:
        return bool(self.current)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def validate_frame_declaration(
    *,
    name: Any,
    origin_description: Any,
    x_axis_description: Any,
    y_axis_description: Any,
    z_axis_description: Any,
    rationale: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    units: Any,
    rotation_units: Any,
    handedness: Any,
) -> None:
    """Refuse a frame declaration that is not complete and self-consistent. Raises ValueError.

    Every descriptive element is mandatory: a frame declared without its origin, or with one
    axis left blank, is not a frame. The three conventions must be the model's fixed ones —
    this is a declaration, not a place to introduce a second unit system.
    """
    for field_name, value in (
        ("name", name), ("origin_description", origin_description),
        ("x_axis_description", x_axis_description),
        ("y_axis_description", y_axis_description),
        ("z_axis_description", z_axis_description), ("rationale", rationale),
    ):
        if _text(value) is None:
            raise ValueError(f"{field_name} must be a non-empty string.")
    if units != UNITS_MM:
        raise ValueError(f"units must be {UNITS_MM!r} (got {units!r}).")
    if rotation_units != ROTATION_UNITS_DEGREES:
        raise ValueError(f"rotation_units must be {ROTATION_UNITS_DEGREES!r} (got {rotation_units!r}).")
    if handedness != HANDEDNESS_RIGHT_HANDED:
        raise ValueError(f"handedness must be {HANDEDNESS_RIGHT_HANDED!r} (got {handedness!r}).")
    document = _text(evidence_document_id)
    if document is None and evidence_page is not None:
        raise ValueError("a page was named without a document; a source reference needs both.")
    if document is not None and (
            isinstance(evidence_page, bool) or not isinstance(evidence_page, int)
            or evidence_page < 1):
        raise ValueError(
            f"a cited document must name a positive page (got evidence_page={evidence_page!r})."
        )


def frame_from_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[ProjectCoordinateFrame, ...]:
    """The recorded frames as frame records, in the order given.

    A row missing a field the record requires is REFUSED rather than filled in."""
    frames: list[ProjectCoordinateFrame] = []
    for row in rows:
        frames.append(
            ProjectCoordinateFrame(
                project_id=row["project_id"],
                frame_revision=row["frame_revision"],
                name=row["name"],
                origin_description=row["origin_description"],
                x_axis_description=row["x_axis_description"],
                y_axis_description=row["y_axis_description"],
                z_axis_description=row["z_axis_description"],
                units=row["units"],
                rotation_units=row["rotation_units"],
                handedness=row["handedness"],
                rationale=row["rationale"],
                declared_by=row["declared_by"],
                current=bool(row.get("current", False)),
                evidence_document_id=row.get("evidence_document_id"),
                evidence_page=row.get("evidence_page"),
                frame_id=row.get("id"),
                declared_at=row.get("recorded_at") or row.get("declared_at"),
            )
        )
    return tuple(frames)


def current_frame(rows: Sequence[Mapping[str, Any]]) -> ProjectCoordinateFrame | None:
    """The ONE frame in force among `rows`, or None when none is current.

    The database guarantees at most one current frame per project; a row set carrying two is
    a state this function refuses to guess between, and it returns None rather than choosing —
    so a malformed read excludes placements instead of silently picking one frame.
    """
    frames = frame_from_rows(rows)
    current = [frame for frame in frames if frame.is_current]
    if len(current) != 1:
        return None
    return current[0]


def current_frame_state(rows: Sequence[Mapping[str, Any]]):
    """The state of the project's current frame from its CURRENT row set, and the frame when one exists.

    Pure: it reads nothing and declares nothing. No current row is NONE_DECLARED; more than one is
    AMBIGUOUS (this function refuses to choose, exactly as `current_frame` does); exactly one is
    CURRENT. A row set that cannot be decoded, and a single row that carries no usable id, are
    UNREADABLE — never silently reported as "none declared", because a frame that cannot be read
    is not the same fact as no frame at all.
    """
    try:
        frames = frame_from_rows(rows)
    except Exception:
        return FRAME_STATE_UNREADABLE, None
    current = [frame for frame in frames if frame.is_current]
    if not current:
        return FRAME_STATE_NONE_DECLARED, None
    if len(current) > 1:
        return FRAME_STATE_AMBIGUOUS, None
    frame_id = current[0].frame_id
    if not isinstance(frame_id, str) or not frame_id.strip():
        # A frame nothing can name cannot be referenced by an answer.
        return FRAME_STATE_UNREADABLE, None
    return FRAME_STATE_CURRENT, current[0]


def source_role_is_preferred(role: Any) -> bool:
    """Whether a source document's role is one the model PREFERS for a frame declaration.

    A preference only. A preferred role does not make the declaration correct, and a
    non-preferred one does not make it wrong — it is shown so the reviewer can judge."""
    return isinstance(role, str) and role in PREFERRED_SOURCE_ROLES
