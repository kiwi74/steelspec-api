"""J63E2 — THE PRODUCTION ROUTE THAT RECORDS A MEMBER PLACEMENT DECISION.

WHAT THIS IS
============
One authenticated, project-authorized write route:

    POST /production/review/{project_id}/positions

It records ONE human decision about ONE member's placement — a position in a frame the
reviewer DECLARES, or an explicit statement that the placement could not be resolved. It is a
recording capability, not permission to infer geometry: it computes no coordinate from a
drawing, a page, a scale, a member length or a connection.

WHAT IT COMPOSES, IN ORDER (every step an existing authority)
=============================================================
    AUTH              app/main.py (`require_reviewer`)
    AUTHORIZATION     app/main.py (`_authorized_project`)
    BODY PARSE        this module — strict, and the FIRST thing that runs
    CLAIM             app.production_review.project_review_claim (J44) — liveness
    EXPECTED REVISION app.production_review.project_workflow_resumption (J46)
    MEMBER KNOWN      the project's own member rows
    VALUES VALID      finite, in range, and the frame referenced by id (never free text)
    DOCUMENT OWNED    the project's own documents, when one is cited
    WRITE             app.engineering_data.member_position_decision_repository (one row)
    CLAIM RELEASE     J44

THE BODY CARRIES ONLY THE DECISION. The project, the reviewer, the revision and the timestamp
are SERVER-CONTROLLED; a body naming any of them is REFUSED rather than quietly corrected.

WHAT THE ROUTE DOES NOT DO. It builds no geometry, imports no CAD, sets no status, and
enforces no gate. It does not enforce 7Q's orientation rule — the gate does, and a placement
with a nonzero rotation_x/rotation_y is a recorded HUMAN decision that the gate still refuses.
Recording a decision changes no gate outcome.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.member_positions import (
    DECISION_STATES,
    validate_position_values,
)
from app.cad_engine.project_coordinate_frames import current_frame
from app.engineering_data.member_position_decision_repository import (
    MemberPositionRefused,
    record_member_position_decision,
)

__all__ = [
    "ROUTE_PATH",
    "INPUT_REFUSED_NOT_A_MAPPING",
    "INPUT_REFUSED_UNKNOWN_FIELD",
    "INPUT_REFUSED_SERVER_OWNED_FIELD",
    "INPUT_REFUSED_MISSING_FIELD",
    "INPUT_REFUSED_INVALID_FIELD",
    "REFUSED_MEMBER_UNKNOWN",
    "REFUSED_DOCUMENT_NOT_OWNED",
    "FRAME_NOT_DECLARED",
    "FRAME_MISMATCH",
    "FRAME_NOT_OWNED",
    "REFUSED_STALE_REVISION",
    "REFUSED_DUPLICATE",
    "REFUSED_CLAIM",
    "MemberPositionRouteRefused",
    "parse_position_body",
    "record_member_position",
]

#: The route this module composes. Its path carries none of J20's ten vocabulary words and
#: none of J29's three, so no route guard is narrowed by it.
ROUTE_PATH = "/production/review/{project_id}/positions"

INPUT_REFUSED_NOT_A_MAPPING = "MEMBER_POSITION_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "MEMBER_POSITION_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "MEMBER_POSITION_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_MISSING_FIELD = "MEMBER_POSITION_INPUT_REFUSED_MISSING_FIELD"
INPUT_REFUSED_INVALID_FIELD = "MEMBER_POSITION_INPUT_REFUSED_INVALID_FIELD"

REFUSED_MEMBER_UNKNOWN = "MEMBER_POSITION_REFUSED_MEMBER_UNKNOWN"
#: The project has no coordinate frame in force, or the submitted frame is not it. Either way
#: a supplied placement is refused rather than recorded against a frame nobody declared.
FRAME_NOT_DECLARED = "MEMBER_POSITION_REFUSED_FRAME_NOT_DECLARED"
FRAME_MISMATCH = "MEMBER_POSITION_REFUSED_FRAME_MISMATCH"
#: The database's own insert guard refused it: the referenced frame belongs to another project.
FRAME_NOT_OWNED = "MEMBER_POSITION_REFUSED_FRAME_NOT_OWNED"
REFUSED_DOCUMENT_NOT_OWNED = "MEMBER_POSITION_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_STALE_REVISION = "MEMBER_POSITION_REFUSED_STALE_REVISION"
REFUSED_DUPLICATE = "MEMBER_POSITION_REFUSED_DUPLICATE"
REFUSED_CLAIM = "MEMBER_POSITION_REFUSED_CLAIM"

#: Fields a caller MAY send.
_CLIENT_FIELDS = (
    "expected_revision", "member_mark", "decision_state", "rationale", "frame_id",
    "x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg", "rotation_z_deg",
    "evidence_document_id", "evidence_page",
)
#: Fields the SERVER owns. A body naming any of them is refused, not ignored.
_SERVER_FIELDS = (
    "project_id", "reviewer", "recorded_at", "review_revision", "id", "decision_id",
)
_REQUIRED = ("expected_revision", "member_mark", "decision_state", "rationale")


class MemberPositionRouteRefused(ValueError):
    """A refusal, named by its own code so the caller can branch on it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_position_body(body: Any) -> dict[str, Any]:
    """The request body as the fields this route accepts, or a stated refusal."""
    if not isinstance(body, Mapping):
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body must be an object (got {type(body).__name__}).",
        )
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request names field(s) the server owns: {owned}. The project, the reviewer, "
            "the revision and the timestamp are decided by the server, never by a request.",
        )
    unknown = sorted(named - set(_CLIENT_FIELDS))
    if unknown:
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"the request names unknown field(s): {unknown}.",
        )
    missing = sorted(name for name in _REQUIRED if name not in body)
    if missing:
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request is missing required field(s): {missing}.",
        )
    for name in ("member_mark", "decision_state", "rationale"):
        value = body.get(name)
        if not isinstance(value, str) or not value.strip():
            raise MemberPositionRouteRefused(
                INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.",
            )
    if body["decision_state"] not in DECISION_STATES:
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"decision_state must be one of {list(DECISION_STATES)} "
            f"(got {body['decision_state']!r}).",
        )
    expected = body["expected_revision"]
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        raise MemberPositionRouteRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"expected_revision must be a non-negative whole number (got {expected!r}).",
        )
    return {name: body.get(name) for name in _CLIENT_FIELDS}


def _default_store():
    from app.engineering_data import repository as project_store

    return project_store


def _default_claims():
    from app.production_review import project_review_claim

    return project_review_claim


def _default_frames():
    from app.engineering_data import project_coordinate_frame_repository as frames

    return frames


def _default_head(project_id: str, *, client) -> int:
    from app.engineering_data.connection_review_repository import latest_recorded_revision

    revision = latest_recorded_revision(project_id, client=client)
    return revision if isinstance(revision, int) else 0


def record_member_position(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    decisions=None,
    frames=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Record one member placement decision, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline. The caller has already
    authenticated and authorized this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_position_body(body)

    try:
        validate_position_values(
            decision_state=values["decision_state"],
            x_mm=values.get("x_mm"), y_mm=values.get("y_mm"), z_mm=values.get("z_mm"),
            rotation_x_deg=values.get("rotation_x_deg"),
            rotation_y_deg=values.get("rotation_y_deg"),
            rotation_z_deg=values.get("rotation_z_deg"),
            frame_id=values.get("frame_id"),
            rationale=values["rationale"],
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
            member_mark=values["member_mark"],
        )
    except ValueError as invalid:
        raise MemberPositionRouteRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    record = decisions if decisions is not None else record_member_position_decision

    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise MemberPositionRouteRefused(
                REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise

    try:
        head = head_revision if head_revision is not None \
            else _default_head(project_id, client=client)
        try:
            from app.production_review.project_workflow_resumption import check_expected_revision

            check_expected_revision(values["expected_revision"], head_revision=head)
        except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise MemberPositionRouteRefused(
                    REFUSED_STALE_REVISION,
                    f"the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})",
                ) from refused
            raise

        marks = {
            row.get("mark") for row in store.member_rows_for_project(project_id)
            if isinstance(row, Mapping)
        }
        if values["member_mark"] not in marks:
            raise MemberPositionRouteRefused(
                REFUSED_MEMBER_UNKNOWN,
                f"member {values['member_mark']!r} is not a member of project {project_id!r}; a "
                "decision addresses a member the project actually has.",
            )

        if values.get("evidence_document_id"):
            documents = {
                row.get("id") for row in store.project_documents_for_project(project_id)
                if isinstance(row, Mapping)
            }
            if values["evidence_document_id"] not in documents:
                raise MemberPositionRouteRefused(
                    REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {values['evidence_document_id']!r} is not a document of project "
                    f"{project_id!r}; evidence is only ever the project's own.",
                )

        # THE FRAME — a supplied placement must reference the ONE frame in force. This is the
        # rule that stops two members being placed in different frames: the project has exactly
        # one current frame (the database guarantees it), and a placement naming anything else
        # — or naming none — is refused rather than recorded.
        if values["decision_state"] == "SUPPLIED":
            frames = frames if frames is not None else _default_frames()
            frame = current_frame(
                frames.current_frame_rows_for_project(project_id, client=client))
            if frame is None:
                raise MemberPositionRouteRefused(
                    FRAME_NOT_DECLARED,
                    f"project {project_id!r} has no coordinate frame in force, so a supplied "
                    "placement has no frame its numbers are measured in; declare the frame "
                    "first.",
                )
            if values.get("frame_id") != frame.frame_id:
                raise MemberPositionRouteRefused(
                    FRAME_MISMATCH,
                    f"the placement names frame {values.get('frame_id')!r}, but the frame in "
                    f"force for project {project_id!r} is {frame.frame_id!r}. A placement is "
                    "recorded against the frame in force or not at all.",
                )

        try:
            return record(
                project_id,
                member_mark=values["member_mark"],
                decision_state=values["decision_state"],
                rationale=values["rationale"],
                review_revision=head,
                reviewer=reviewer,
                x_mm=values.get("x_mm"), y_mm=values.get("y_mm"), z_mm=values.get("z_mm"),
                rotation_x_deg=values.get("rotation_x_deg"),
                rotation_y_deg=values.get("rotation_y_deg"),
                rotation_z_deg=values.get("rotation_z_deg"),
                frame_id=values.get("frame_id"),
                evidence_document_id=values.get("evidence_document_id"),
                evidence_page=values.get("evidence_page"),
                client=client,
            )
        except MemberPositionRefused as refused:
            code = {
                "MEMBER_POSITION_REFUSED_DUPLICATE": REFUSED_DUPLICATE,
                "MEMBER_POSITION_REFUSED_UNKNOWN_DOCUMENT": REFUSED_DOCUMENT_NOT_OWNED,
                # The database's insert guard (BEFORE INSERT, `for share`): the frame was
                # invalidated before this insert committed, or is not this project's frame.
                "MEMBER_POSITION_REFUSED_FRAME_NOT_CURRENT": FRAME_MISMATCH,
                "MEMBER_POSITION_REFUSED_FRAME_NOT_IN_PROJECT": FRAME_NOT_OWNED,
            }.get(refused.code, refused.code)
            raise MemberPositionRouteRefused(code, refused.detail) from refused
    finally:
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
