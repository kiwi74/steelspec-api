"""J63E6 — THE PRODUCTION ROUTES THAT DECLARE AND INVALIDATE A PROJECT COORDINATE FRAME.

TWO WRITES, ONE CONTRACT:

    POST /production/review/{project_id}/coordinate-frames                DECLARE
    POST /production/review/{project_id}/coordinate-frame-invalidations   INVALIDATE

DECLARE records ONE human declaration of the project's single coordinate frame — the origin,
the three axes, and the fixed units/handedness every supplied placement is expressed in. The
frame is a HUMAN DECLARATION, not engineering approval: nothing here verifies it against the
drawing's datum, and the reviewer screen says so.

INVALIDATE retires the frame in force with a mandatory rationale and an append-only record.
Every placement referencing it is then EXCLUDED from reconstruction — never rewritten,
converted or deleted.

WHAT IS COMPOSED, IN ORDER (every step an existing authority)
=============================================================
    AUTH / AUTHORIZATION   app/main.py
    BODY PARSE             this module — strict, and the FIRST thing that runs
    CLAIM                  app.production_review.project_review_claim (J44)
    EXPECTED REVISION      app.production_review.project_workflow_resumption (J46)
    SOURCE DOCUMENT        the project's own documents, and an accepted role
    WRITE                  app.engineering_data.project_coordinate_frame_repository
    CLAIM RELEASE          J44

SINGLE-CURRENT-FRAME IS THE DATABASE'S, NOT THIS ROUTE'S. The route refuses a second
declaration for a clear message, but the authority is the partial unique index on
`(project_id) WHERE current`: two concurrent declarations cannot both be current, because the
database refuses the second. Invalidation retires the frame through the AFTER INSERT trigger,
in the same transaction as its record.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.project_coordinate_frames import (
    ACCEPTED_SOURCE_ROLES,
    FRAME_STATE_NOT_READ,
    HANDEDNESS_RIGHT_HANDED,
    ROTATION_UNITS_DEGREES,
    UNITS_MM,
    current_frame_state,
    validate_frame_declaration,
)
from app.engineering_data.project_coordinate_frame_repository import (
    FRAME_INVALIDATION_REFUSED_NOT_CURRENT,
    ProjectCoordinateFrameRefused,
    current_frame_rows_for_project,
    record_project_coordinate_frame,
    record_project_coordinate_frame_invalidation,
)

__all__ = [
    "ROUTE_PATH",
    "INVALIDATION_ROUTE_PATH",
    "FRAME_INPUT_REFUSED_NOT_A_MAPPING",
    "FRAME_INPUT_REFUSED_UNKNOWN_FIELD",
    "FRAME_INPUT_REFUSED_SERVER_OWNED_FIELD",
    "FRAME_INPUT_REFUSED_MISSING_FIELD",
    "FRAME_INPUT_REFUSED_INVALID_FIELD",
    "FRAME_REFUSED_ALREADY_CURRENT",
    "FRAME_REFUSED_SOURCE_REQUIRED",
    "FRAME_REFUSED_DOCUMENT_NOT_OWNED",
    "FRAME_REFUSED_ROLE_NOT_ACCEPTED",
    "FRAME_REFUSED_STALE_REVISION",
    "FRAME_REFUSED_CLAIM",
    "FrameRouteRefused",
    "parse_frame_body",
    "current_frame_wire",
    "not_read_frame_wire",
    "parse_invalidation_body",
    "declare_project_frame",
    "invalidate_project_frame",
]

ROUTE_PATH = "/production/review/{project_id}/coordinate-frames"
INVALIDATION_ROUTE_PATH = "/production/review/{project_id}/coordinate-frame-invalidations"

FRAME_INPUT_REFUSED_NOT_A_MAPPING = "FRAME_INPUT_REFUSED_NOT_A_MAPPING"
FRAME_INPUT_REFUSED_UNKNOWN_FIELD = "FRAME_INPUT_REFUSED_UNKNOWN_FIELD"
FRAME_INPUT_REFUSED_SERVER_OWNED_FIELD = "FRAME_INPUT_REFUSED_SERVER_OWNED_FIELD"
FRAME_INPUT_REFUSED_MISSING_FIELD = "FRAME_INPUT_REFUSED_MISSING_FIELD"
FRAME_INPUT_REFUSED_INVALID_FIELD = "FRAME_INPUT_REFUSED_INVALID_FIELD"

FRAME_REFUSED_ALREADY_CURRENT = "FRAME_REFUSED_ALREADY_CURRENT"
FRAME_REFUSED_SOURCE_REQUIRED = "FRAME_REFUSED_SOURCE_REQUIRED"
FRAME_REFUSED_DOCUMENT_NOT_OWNED = "FRAME_REFUSED_DOCUMENT_NOT_OWNED"
FRAME_REFUSED_ROLE_NOT_ACCEPTED = "FRAME_REFUSED_ROLE_NOT_ACCEPTED"
FRAME_REFUSED_STALE_REVISION = "FRAME_REFUSED_STALE_REVISION"
FRAME_REFUSED_CLAIM = "FRAME_REFUSED_CLAIM"

_FRAME_CLIENT_FIELDS = (
    "expected_revision", "name", "origin_description", "x_axis_description",
    "y_axis_description", "z_axis_description", "rationale",
    "evidence_document_id", "evidence_page",
)
_FRAME_REQUIRED = (
    "expected_revision", "name", "origin_description", "x_axis_description",
    "y_axis_description", "z_axis_description", "rationale",
)
_INVALIDATION_CLIENT_FIELDS = ("expected_revision", "frame_id", "rationale")
_INVALIDATION_REQUIRED = ("expected_revision", "frame_id", "rationale")

#: Fields the SERVER owns. A body naming any of them is refused, not ignored.
_SERVER_FIELDS = (
    "project_id", "frame_revision", "declared_by", "declared_at", "invalidated_by",
    "invalidated_at", "id", "frame_id_of_record", "current", "units", "rotation_units",
    "handedness",
)


class FrameRouteRefused(ValueError):
    """A refusal, named by its own code so the caller can branch on it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _parse(body: Any, *, client_fields, required, label: str) -> dict[str, Any]:
    if not isinstance(body, Mapping):
        raise FrameRouteRefused(
            FRAME_INPUT_REFUSED_NOT_A_MAPPING,
            f"the {label} request body must be an object (got {type(body).__name__}).",
        )
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise FrameRouteRefused(
            FRAME_INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request names field(s) the server owns: {owned}. The project, the reviewer, "
            "the frame revision, the timestamp and the units convention are decided by the "
            "server, never by a request.",
        )
    unknown = sorted(named - set(client_fields))
    if unknown:
        raise FrameRouteRefused(
            FRAME_INPUT_REFUSED_UNKNOWN_FIELD, f"the request names unknown field(s): {unknown}.",
        )
    missing = sorted(name for name in required if name not in body)
    if missing:
        raise FrameRouteRefused(
            FRAME_INPUT_REFUSED_MISSING_FIELD,
            f"the request is missing required field(s): {missing}.",
        )
    expected = body["expected_revision"]
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        raise FrameRouteRefused(
            FRAME_INPUT_REFUSED_INVALID_FIELD,
            f"expected_revision must be a non-negative whole number (got {expected!r}).",
        )
    return {name: body.get(name) for name in client_fields}


def parse_frame_body(body: Any) -> dict[str, Any]:
    """The declaration body as the fields this route accepts, or a stated refusal."""
    values = _parse(body, client_fields=_FRAME_CLIENT_FIELDS, required=_FRAME_REQUIRED,
                    label="frame-declaration")
    for name in ("name", "rationale"):
        value = values.get(name)
        if not isinstance(value, str) or not value.strip():
            raise FrameRouteRefused(
                FRAME_INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.")
    return values


def parse_invalidation_body(body: Any) -> dict[str, Any]:
    """The invalidation body as the fields this route accepts, or a stated refusal."""
    values = _parse(body, client_fields=_INVALIDATION_CLIENT_FIELDS,
                    required=_INVALIDATION_REQUIRED, label="frame-invalidation")
    for name in ("frame_id", "rationale"):
        value = values.get(name)
        if not isinstance(value, str) or not value.strip():
            raise FrameRouteRefused(
                FRAME_INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.")
    return values


def _default_store():
    from app.engineering_data import repository as project_store

    return project_store


def _default_claims():
    from app.production_review import project_review_claim

    return project_review_claim


# --------------------------------------------------------------------------------------
# STAGE 7J-E — THE FRAME IN FORCE, AS PLAIN WIRE DATA.
#
# One project-scoped read of the current frame, in the ONE state vocabulary
# `project_coordinate_frames` fixes, so the review-read response can tell a client which frame a
# location answer must name. Nothing is declared, defaulted or invented here: a project with no
# current frame, a project with more than one, and a frame store that cannot be read each state
# themselves, and only CURRENT carries an identity.
# --------------------------------------------------------------------------------------
def _frame_block(state: str, frame: object = None) -> dict[str, Any]:
    """One frame block. Every key is always present; only CURRENT carries values."""
    return {
        "state": state,
        "frame_id": getattr(frame, "frame_id", None),
        "name": getattr(frame, "name", None),
        "units": getattr(frame, "units", None),
        "rotation_units": getattr(frame, "rotation_units", None),
        "handedness": getattr(frame, "handedness", None),
    }


def current_frame_wire(project_id: str, *, client=None) -> dict[str, Any]:
    """The project's current coordinate frame as wire data, or an explicit absence state.

    Composes the EXISTING project-scoped reader (`current_frame_rows_for_project`) with the ONE
    state rule (`current_frame_state`). A read that fails is UNREADABLE — never "none declared".
    """
    try:
        rows = current_frame_rows_for_project(project_id, client=client)
    except Exception:
        from app.cad_engine.project_coordinate_frames import FRAME_STATE_UNREADABLE

        return _frame_block(FRAME_STATE_UNREADABLE)
    state, frame = current_frame_state(rows)
    return _frame_block(state, frame)


def not_read_frame_wire() -> dict[str, Any]:
    """The block for a caller that did not ask for the frame: an explicit NOT_READ, never a claim."""
    return _frame_block(FRAME_STATE_NOT_READ)


def _default_frames():
    from app.engineering_data import project_coordinate_frame_repository as frames

    return frames


def _default_head(project_id: str, *, client) -> int:
    from app.engineering_data.connection_review_repository import latest_recorded_revision

    revision = latest_recorded_revision(project_id, client=client)
    return revision if isinstance(revision, int) else 0


def _check_revision(expected_revision, head_revision: int) -> None:
    try:
        from app.production_review.project_workflow_resumption import check_expected_revision

        check_expected_revision(expected_revision, head_revision=head_revision)
    except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
        if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
            raise FrameRouteRefused(
                FRAME_REFUSED_STALE_REVISION,
                f"the request was made against a revision the project is not at "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise


def _with_claim(project_id, reviewer, claims, client):
    """Acquire the claim, yield, and release on EVERY path. A release failure never replaces
    whatever is travelling."""
    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise FrameRouteRefused(
                FRAME_REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise
    return claim


def _release(claims, project_id, claim, client) -> None:
    try:
        claims.release_project_review_claim(project_id, claim.claim_token, client=client)
    except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
        pass


def declare_project_frame(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    frames=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Declare the project's coordinate frame, or refuse it, stating why."""
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_frame_body(body)
    try:
        validate_frame_declaration(
            name=values["name"], origin_description=values["origin_description"],
            x_axis_description=values["x_axis_description"],
            y_axis_description=values["y_axis_description"],
            z_axis_description=values["z_axis_description"], rationale=values["rationale"],
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
            units=UNITS_MM, rotation_units=ROTATION_UNITS_DEGREES,
            handedness=HANDEDNESS_RIGHT_HANDED,
        )
    except ValueError as invalid:
        raise FrameRouteRefused(FRAME_INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    frames = frames if frames is not None else _default_frames()

    claim = _with_claim(project_id, reviewer, claims, client)
    try:
        head = head_revision if head_revision is not None else _default_head(project_id, client=client)
        _check_revision(values["expected_revision"], head)

        existing = frames.frames_for_project(project_id, client=client)
        if any(bool(row.get("current")) for row in existing if isinstance(row, Mapping)):
            raise FrameRouteRefused(
                FRAME_REFUSED_ALREADY_CURRENT,
                "this project already has a coordinate frame in force; it must be invalidated "
                "before another can be declared, and no placement is reinterpreted by doing so.",
            )
        next_revision = 1 + max(
            [int(row.get("frame_revision", 0)) for row in existing if isinstance(row, Mapping)]
            or [0]
        )

        documents = [
            row for row in store.project_documents_for_project(project_id)
            if isinstance(row, Mapping)
        ]
        document_id = values.get("evidence_document_id")
        if document_id is None and documents:
            raise FrameRouteRefused(
                FRAME_REFUSED_SOURCE_REQUIRED,
                "this project holds source documents, so the frame must cite the one it was "
                "read from; a declaration with no source is not recorded here.",
            )
        if document_id is not None:
            owned = {row.get("id"): row for row in documents}
            if document_id not in owned:
                raise FrameRouteRefused(
                    FRAME_REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {document_id!r} is not a document of project {project_id!r}; "
                    "source evidence is only ever the project's own.",
                )
            role = owned[document_id].get("role")
            if role not in ACCEPTED_SOURCE_ROLES:
                raise FrameRouteRefused(
                    FRAME_REFUSED_ROLE_NOT_ACCEPTED,
                    f"a document whose role is {role!r} is not accepted as a frame source; "
                    f"accepted roles are {list(ACCEPTED_SOURCE_ROLES)}.",
                )

        try:
            return frames.record_project_coordinate_frame(
                project_id,
                frame_revision=next_revision,
                name=values["name"],
                origin_description=values["origin_description"],
                x_axis_description=values["x_axis_description"],
                y_axis_description=values["y_axis_description"],
                z_axis_description=values["z_axis_description"],
                rationale=values["rationale"],
                declared_by=reviewer,
                units=UNITS_MM,
                rotation_units=ROTATION_UNITS_DEGREES,
                handedness=HANDEDNESS_RIGHT_HANDED,
                evidence_document_id=document_id,
                evidence_page=values.get("evidence_page"),
                client=client,
            )
        except ProjectCoordinateFrameRefused as refused:
            raise FrameRouteRefused(refused.code, refused.detail) from refused
    finally:
        _release(claims, project_id, claim, client)


def invalidate_project_frame(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    claims=None,
    frames=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Invalidate the frame in force, or refuse it, stating why."""
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_invalidation_body(body)
    claims = claims if claims is not None else _default_claims()
    frames = frames if frames is not None else _default_frames()

    claim = _with_claim(project_id, reviewer, claims, client)
    try:
        head = head_revision if head_revision is not None else _default_head(project_id, client=client)
        _check_revision(values["expected_revision"], head)

        project_frames = [
            row for row in frames.frames_for_project(project_id, client=client)
            if isinstance(row, Mapping)
        ]
        current = [row for row in project_frames if bool(row.get("current"))]
        named = [row for row in project_frames if row.get("id") == values["frame_id"]]
        if not named or not current or current[0].get("id") != values["frame_id"]:
            raise FrameRouteRefused(
                FRAME_INVALIDATION_REFUSED_NOT_CURRENT,
                f"frame {values['frame_id']!r} is not the frame in force for project "
                f"{project_id!r}; only the current frame can be invalidated.",
            )
        try:
            return frames.record_project_coordinate_frame_invalidation(
                project_id, values["frame_id"], rationale=values["rationale"],
                invalidated_by=reviewer, client=client,
            )
        except ProjectCoordinateFrameRefused as refused:
            # The database's own refusal (already-invalidated, not current, malformed) is
            # carried verbatim: it is the authority, and this route invents no second one.
            raise FrameRouteRefused(refused.code, refused.detail) from refused
    finally:
        _release(claims, project_id, claim, client)
