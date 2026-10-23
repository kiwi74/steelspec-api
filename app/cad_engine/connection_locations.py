"""STAGE 7J — RECORDED CONNECTION LOCATIONS IN PROJECT SPACE.

WHAT THIS IS
============
One typed, immutable record of a connection's EXPLICITLY REVIEWED location in the project's ONE
declared coordinate frame, and one pure reader that derives a project's recorded locations from
its CURRENT recorded review revision. Nothing here writes, imports CadQuery, builds geometry, or
decides any engineering question: it is a vocabulary and a project-scoped read.

THE TYPED VALUE ALREADY EXISTS; THIS BINDS IT
=============================================
`app/cad_engine/connection_location.py` already defines the typed location value — a validated
(x, y, z) in mm and (rotation_x, rotation_y, rotation_z) in degrees — and by design carries NO
identity and NO frame. This module adds exactly what that value cannot carry and must not
duplicate: WHICH project and connection it belongs to, WHICH declared frame the numbers are
expressed in, and WHETHER a location was recorded at all. The value itself is never re-derived,
re-validated or re-rounded here — `real_connection_location_to_connection_location` stays the
only thing that turns recorded numbers into a `ConnectionLocation`.

COORDINATE SYSTEM, UNITS AND FRAME — ESTABLISHED, NOT ASSUMED
=============================================================
Millimetres, degrees and a right-handed system — the constants
`app/cad_engine/project_coordinate_frames.py` (J63E6) fixes, and the same convention
`app/cad_engine/placement.MemberPlacement` states. The REFERENCE FRAME is not chosen here and is
not a free-text string: it is the ONE frame the project has declared (`current_frame`).

A LOCATION IS BOUND TO THE FRAME IT WAS RECORDED AGAINST (STAGE 7J-B)
====================================================================
The coordinates alone do not say which frame they are expressed in, so a reviewed location answer
also names the frame it was measured in, under the `frame_id` key — the same human-supplied
frame reference J63E2 already requires for a member placement. The key travels inside the EXISTING
answer payload (no schema, migration or new store). At read time the named frame is compared with
the frame in force: only when they are the same frame BY ID is the location RECORDED. A frame that
has since been invalidated, replaced, or re-declared under the same name does NOT match, so old
coordinates are never reinterpreted under a new frame. An answer that names no frame (a legacy or
unbound answer) is reported UNAVAILABLE, never bound to whichever frame happens to be current.
This module neither declares a frame nor defaults an origin.

THE STATES
==========
    RECORDED     a reviewed location answer exists, validates, names a frame identity, and that
                 frame IS the frame in force. `location` and the frame's OWN units/handedness/
                 origin are carried.
    ABSENT       no location answer was recorded for this connection. Nothing is invented.
    UNAVAILABLE  the location cannot be established; `reason` says which of `INVALID_LOCATION`,
                 `FRAME_MISSING`, `NO_DECLARED_FRAME`, `FRAME_NOT_CURRENT`, `AMBIGUOUS_ANSWER` or
                 an unreadable read. NO `location` is carried.

WHAT THIS IS NOT
================
The location is kept SEPARATE from the connection's drawing-detail reference and from every member
coordinate: this record carries neither, and nothing here reads them. A RECORDED location is a
HUMAN DECISION whose provenance is HUMAN_SUPPLEMENTED; it is NEVER a claim that the connection is
geometrically correct, consistent, clash-free or fabrication-ready. No coordinate is ever inferred
from a PDF or CAD drawing position, a drawing layout, an apparent scale, member geometry,
connection topology, visual proximity or drawing/list order.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.cad_engine.connection_location import (
    ConnectionLocation,
    real_connection_location_to_connection_location,
)
from app.cad_engine.exception_resolution import ANSWER_LOCATION_VALUE
from app.cad_engine.project_coordinate_frames import current_frame
from app.engineering_data.connection_review_repository import (
    latest_recorded_revision,
    read_connection_review_state,
)
from app.engineering_data.project_coordinate_frame_repository import (
    current_frame_rows_for_project,
)
from app.production_review.project_workflow_resumption import resolutions_from_item

__all__ = [
    "STATUS_RECORDED",
    "STATUS_ABSENT",
    "STATUS_UNAVAILABLE",
    "LOCATION_STATUSES",
    "REASON_INVALID_LOCATION",
    "REASON_NO_DECLARED_FRAME",
    "REASON_FRAME_MISSING",
    "REASON_FRAME_NOT_CURRENT",
    "REASON_AMBIGUOUS_ANSWER",
    "REASON_UNREADABLE",
    "FRAME_ID_FIELD",
    "LOCATION_FRAME_MISSING",
    "LOCATION_FRAME_UNKNOWN",
    "LOCATION_FRAME_STALE",
    "LOCATION_FRAME_UNREADABLE",
    "PROVENANCE_HUMAN_SUPPLIED",
    "RecordedConnectionLocation",
    "ConnectionLocationReport",
    "connection_locations_for_project",
    "current_project_frame",
    "current_frame_identity",
    "bind_location_answer_to_current_frame",
]

#: The three states a connection's location can be in. There is deliberately no fourth: a
#: recorded-but-unusable location and a read that failed are both UNAVAILABLE, distinguished by
#: `reason`, exactly as the brief groups them.
STATUS_RECORDED = "RECORDED"
STATUS_ABSENT = "ABSENT"
STATUS_UNAVAILABLE = "UNAVAILABLE"
LOCATION_STATUSES = (STATUS_RECORDED, STATUS_ABSENT, STATUS_UNAVAILABLE)

#: Why a location is UNAVAILABLE. Never set on a RECORDED or ABSENT record.
REASON_INVALID_LOCATION = "INVALID_LOCATION"      # the recorded answer failed coordinate validation
REASON_NO_DECLARED_FRAME = "NO_DECLARED_FRAME"    # a bound answer, but no frame is in force now
REASON_FRAME_MISSING = "FRAME_MISSING"            # the answer names no usable frame identity
REASON_FRAME_NOT_CURRENT = "FRAME_NOT_CURRENT"    # the named frame is not the frame in force now
REASON_AMBIGUOUS_ANSWER = "AMBIGUOUS_ANSWER"      # more than one answer / a repeated package id
REASON_UNREADABLE = "UNREADABLE"                  # the review state or the frame could not be read

#: The key a recorded location answer uses to name the coordinate frame it was recorded against.
#: It is supplied WITH the coordinates at review time (the reviewer states which declared frame
#: they measured in — the same convention `app/cad_engine/member_positions.py` uses for a member
#: placement), and travels inside the existing answer payload: no schema, migration or new store
#: is involved. An answer that names none is UNBOUND and is never interpreted under a frame
#: chosen at read time.
FRAME_ID_FIELD = "frame_id"

#: A recorded location is a human decision, and says so. It is not an approval and not a
#: verification of anything.
PROVENANCE_HUMAN_SUPPLIED = "HUMAN_SUPPLEMENTED"


@dataclass(frozen=True)
class RecordedConnectionLocation:
    """One connection's recorded location, bound to its project, connection and declared frame.

    `status` is one of `LOCATION_STATUSES`. `location` is present ONLY when `status` is RECORDED;
    a caller must never read coordinates from any other status. The frame fields carry the
    declared frame's OWN units, handedness and origin, so the coordinate semantics travel with the
    numbers rather than being assumed by a reader. `reason` is set only when UNAVAILABLE.
    """

    project_id: str
    review_package_id: str
    connection_id: str | None
    status: str
    location: ConnectionLocation | None = None
    frame_id: str | None = None
    frame_name: str | None = None
    frame_origin_description: str | None = None
    frame_units: str | None = None
    frame_rotation_units: str | None = None
    frame_handedness: str | None = None
    provenance: str | None = None
    reason: str | None = None
    review_revision: int | None = None

    @property
    def is_recorded(self) -> bool:
        """True only for a location that was recorded, validated and framed in project space."""
        return self.status == STATUS_RECORDED


@dataclass(frozen=True)
class ConnectionLocationReport:
    """A project's recorded connection locations, or the statement that they could not be read.

    `available` is False only when the recorded locations could not be established for the whole
    project (the review state could not be read, a recorded revision's snapshot could not be
    reconstructed, or the frame could not be read); no connection then carries a location. When
    it is True, `by_package` names EVERY connection the current revision records — each with its
    own honestly-stated status, ABSENT included.
    """

    available: bool
    review_revision: int | None
    by_package: Mapping[str, RecordedConnectionLocation]


def _unreadable() -> ConnectionLocationReport:
    """The fail-closed answer: the recorded locations could not be established."""
    return ConnectionLocationReport(available=False, review_revision=None, by_package={})


# ======================================================================================
# STAGE 7J-C — the AUTHORITATIVE frame binding, at the resolution boundary.
#
# A location answer names the frame it was measured in, but a client-supplied name is not
# trusted: the boundary reads the project's OWN current frame and requires the two to agree BY
# IDENTITY. Every outcome is a REFUSAL, never a repair — no frame is chosen here, and a stale or
# forged identity is refused rather than corrected.
# ======================================================================================
#: The refusals `bind_location_answer_to_current_frame` can state.
LOCATION_FRAME_MISSING = "LOCATION_FRAME_MISSING"        # the answer names no frame identity
LOCATION_FRAME_UNKNOWN = "LOCATION_FRAME_UNKNOWN"        # the project has no ONE frame in force
LOCATION_FRAME_STALE = "LOCATION_FRAME_STALE"            # the named frame is not the frame in force
LOCATION_FRAME_UNREADABLE = "LOCATION_FRAME_UNREADABLE"  # the frame store could not be read


def current_project_frame(project_id: str, *, client=None):
    """The ONE `ProjectCoordinateFrame` in force for the project, or None when there is not one.

    Composes the existing readers only: `current_frame_rows_for_project` reads the project's
    frames that are in force, and `current_frame` refuses to choose between two. Nothing is
    declared, defaulted or invented here.
    """
    return current_frame(current_frame_rows_for_project(project_id, client=client))


def current_frame_identity(project_id: str, *, client=None) -> str | None:
    """The id of the ONE frame in force for the project, or None when there is not exactly one.

    A frame row with no usable id cannot be named by an answer, so it is reported as None —
    never guessed at.
    """
    frame = current_project_frame(project_id, client=client)
    if frame is None:
        return None
    frame_id = frame.frame_id
    return frame_id if isinstance(frame_id, str) and frame_id.strip() else None


def bind_location_answer_to_current_frame(answer, *, project_id: str, client=None):
    """Bind one submitted location answer to the frame in force, or refuse it.

    Returns a pair. On success `(bound_answer, None)`, where `bound_answer` is a COPY of the
    submitted answer whose `frame_id` is the project's current frame id — the coordinates are
    carried VERBATIM, never transformed, snapped, rounded or inferred. On refusal
    `(None, code)` with one of `LOCATION_FRAME_MISSING`, `LOCATION_FRAME_UNKNOWN`,
    `LOCATION_FRAME_STALE` or `LOCATION_FRAME_UNREADABLE`.

    The submitted identity is only ever COMPARED with the authoritative one: it is never trusted,
    and a mismatch (a forged, unknown, or stale — displayed-before-the-frame-changed — identity)
    is refused rather than repaired.
    """
    submitted = answer.get(FRAME_ID_FIELD) if isinstance(answer, Mapping) else None
    if not isinstance(submitted, str) or not submitted.strip():
        return None, LOCATION_FRAME_MISSING

    try:
        current_id = current_frame_identity(project_id, client=client)
    except Exception:
        return None, LOCATION_FRAME_UNREADABLE

    if current_id is None:
        # No ONE frame is in force, so no location can be placed. The client's value is not
        # accepted as a substitute.
        return None, LOCATION_FRAME_UNKNOWN
    if current_id != submitted:
        return None, LOCATION_FRAME_STALE

    bound = dict(answer)
    bound[FRAME_ID_FIELD] = current_id
    return bound, None


def connection_locations_for_project(
    project_id: str, *, review_instance_id: str | None = None, client=None
) -> ConnectionLocationReport:
    """The project's recorded connection locations, from its CURRENT recorded revision and nothing else.

    Reads the project's review state through the EXISTING repository read (scoped to one project
    and its current revision by construction), takes the recorded LOCATION answer of each
    connection, validates it through the EXISTING location contract, and binds it to the project's
    declared frame. `client` is the caller's read boundary for BOTH reads — the review store and
    the frame store — defaulted to each repository's own production client.

    STAGE 7X — `review_instance_id` narrows both review reads to ONE review instance, so a
    request scoped to one of the project's documents cannot be answered from another
    document's review. It is `None` by default: the project-scoped read every unnamed caller
    already gets. This function never chooses an instance.

    Never raises for a missing, unreadable or unframed review: those are ordinary outcomes this
    function states. Coordinates are only ever produced from a recorded answer this function
    validated; none is inferred from anything else.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty string.")

    try:
        state = read_connection_review_state(
            project_id, review_instance_id=review_instance_id, client=client
        )
    except Exception:
        return _unreadable()

    snapshot = state.snapshot
    if snapshot is None:
        # As in the reviewed-length read: `None` conflates "no revision recorded" with "a
        # revision is recorded but its snapshot could not be reconstructed". The repository's own
        # header read settles which, so an unreadable state never reads as "nothing recorded".
        try:
            recorded_revision = latest_recorded_revision(
                project_id, review_instance_id=review_instance_id, client=client
            )
        except Exception:
            return _unreadable()
        if recorded_revision is not None:
            return _unreadable()
        return ConnectionLocationReport(available=True, review_revision=None, by_package={})

    if snapshot.project_id != state.project_id:
        return _unreadable()

    try:
        answers, ambiguous = _location_answers(snapshot)
    except Exception:
        return _unreadable()

    # The frame is read ONLY when some answer actually names a frame identity: an all-ABSENT
    # project needs none, and a legacy answer that names no frame is settled without it. An
    # unreadable or ambiguous frame makes a bound answer unplaceable, never guessed at.
    frame = None
    if any(_names_a_frame(answer) for answer, _connection in answers.values()):
        try:
            frame = current_frame(current_frame_rows_for_project(project_id, client=client))
        except Exception:
            return _unreadable()

    by_package = {
        package_id: _record(project_id, package_id, connection_id, answer, frame,
                            snapshot.review_revision, ambiguous=package_id in ambiguous)
        for package_id, (answer, connection_id) in answers.items()
    }
    return ConnectionLocationReport(
        available=True, review_revision=snapshot.review_revision, by_package=by_package,
    )


def _names_a_frame(answer) -> bool:
    """True when a recorded answer carries a usable frame identity, so the frame must be read."""
    return isinstance(answer, Mapping) and isinstance(answer.get(FRAME_ID_FIELD), str) \
        and bool(answer[FRAME_ID_FIELD].strip())


def _location_answers(snapshot) -> tuple[dict[str, tuple[object, str | None]], set[str]]:
    """Every connection in the revision as `package_id -> (recorded answer or None, connection_id)`,
    plus the package ids whose answer is AMBIGUOUS.

    Only the LOCATION answer is read; a connection whose recorded tasks carry none is present with
    `None`, so it is reported ABSENT rather than omitted. A package carrying MORE THAN ONE location
    answer, and a review_package_id appearing on more than one item, are both recorded as ambiguous
    rather than resolved by taking the first or the last — no such value is ever selected silently.
    """
    answers: dict[str, tuple[object, str | None]] = {}
    ambiguous: set[str] = set()
    for item in snapshot.items:
        package_id = item.review_package_id
        found = [
            resolution.answer
            for resolution in resolutions_from_item(item)
            if resolution.answer_type == ANSWER_LOCATION_VALUE
        ]
        if len(found) > 1 or package_id in answers:
            # More than one answer in one package, or one package id on several items: the
            # connection's location cannot be established, so neither value is chosen.
            ambiguous.add(package_id)
            answers.setdefault(package_id, (None, item.connection_id))
            continue
        answers[package_id] = (found[0] if found else None, item.connection_id)
    return answers, ambiguous


def _record(project_id, package_id, connection_id, answer, frame, review_revision, *, ambiguous):
    """One connection's record, from its recorded answer, the frame it NAMES, and the frame in force.

    The recorded answer is the ONLY source of coordinates; it is validated by the EXISTING location
    contract. The states are, in order:

      * AMBIGUOUS_ANSWER — the package id is unusable, or more than one answer / a repeated package
        id was found, so no value is selected;
      * ABSENT — no location answer was recorded;
      * INVALID_LOCATION — the answer failed coordinate validation;
      * FRAME_MISSING — the answer names no usable frame identity (a legacy/unbound answer). Its
        coordinates are NEVER interpreted under a frame chosen here;
      * NO_DECLARED_FRAME — the answer names a frame but no frame is in force now;
      * FRAME_NOT_CURRENT — the named frame is not the frame in force now (invalidated, replaced,
        or a same-name frame with a different identity);
      * RECORDED — a validated answer whose named frame IS the frame in force.

    The frame attached to a RECORDED location is therefore the frame the answer itself names. A
    frame that has since changed is never attached to old coordinates, and no coordinate is ever
    inferred, transformed, moved, rotated or re-rounded.
    """
    if ambiguous or not isinstance(package_id, str) or not package_id.strip():
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_UNAVAILABLE, reason=REASON_AMBIGUOUS_ANSWER,
            review_revision=review_revision,
        )

    if answer is None:
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_ABSENT, review_revision=review_revision,
        )

    try:
        # `connection_id` is supplied only so a validation error can name the connection; the
        # contract ignores every field but x/y/z/rotation_*. The answer itself is never mutated.
        location = real_connection_location_to_connection_location(
            {**dict(answer), "connection_id": connection_id or package_id}
        )
    except Exception:
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_UNAVAILABLE, reason=REASON_INVALID_LOCATION,
            review_revision=review_revision,
        )

    recorded_frame_id = answer.get(FRAME_ID_FIELD) if isinstance(answer, Mapping) else None
    if not isinstance(recorded_frame_id, str) or not recorded_frame_id.strip():
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_UNAVAILABLE, reason=REASON_FRAME_MISSING,
            review_revision=review_revision,
        )

    if frame is None:
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_UNAVAILABLE, reason=REASON_NO_DECLARED_FRAME,
            review_revision=review_revision,
        )

    # The frame in force IS the frame the answer named, identified by id (never by name): a frame
    # that was invalidated, replaced, or re-declared under the same name does not match.
    if not isinstance(frame.frame_id, str) or frame.frame_id != recorded_frame_id:
        return RecordedConnectionLocation(
            project_id=project_id, review_package_id=package_id, connection_id=connection_id,
            status=STATUS_UNAVAILABLE, reason=REASON_FRAME_NOT_CURRENT,
            review_revision=review_revision,
        )

    return RecordedConnectionLocation(
        project_id=project_id, review_package_id=package_id, connection_id=connection_id,
        status=STATUS_RECORDED, location=location,
        frame_id=frame.frame_id, frame_name=frame.name,
        frame_origin_description=frame.origin_description,
        frame_units=frame.units, frame_rotation_units=frame.rotation_units,
        frame_handedness=frame.handedness,
        provenance=PROVENANCE_HUMAN_SUPPLIED, review_revision=review_revision,
    )
