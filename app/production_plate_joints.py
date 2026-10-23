"""J63J1 — THE PRODUCTION ROUTE THAT RECORDS A PLATE JOINT DECISION.

WHAT THIS IS
============
One authenticated, project-authorized write route:

    POST /production/review/{project_id}/plate-joints

It records ONE human decision about how ONE plate is joined to ONE carrier, and nothing else.

WHAT IT COMPOSES, IN ORDER (every step an existing authority)
=============================================================
    AUTH              app/main.py (`require_reviewer`)
    AUTHORIZATION     app/main.py (`_authorized_project`)
    BODY PARSE        this module — strict, and the FIRST thing that runs
    CLAIM             app.production_review.project_review_claim (J44) — liveness
    EXPECTED REVISION app.production_review.project_workflow_resumption (J46)
    MEMBERS KNOWN     the project's own member rows (a mark nobody has cannot be a party)
    DOCUMENT OWNED    the project's own documents — evidence from another project is refused
    WRITE             app.engineering_data.plate_joint_decision_repository (one row)
    CLAIM RELEASE     J44

THE BODY CARRIES ONLY THE DECISION. `project_id`, the reviewer, the revision and the timestamp
are SERVER-CONTROLLED: the project comes from the URL, the reviewer from the request's own
credential, the revision from the recorded rows, and the timestamp from the table. A body naming
any of them is REFUSED rather than quietly corrected.

WHAT THE ROUTE DOES NOT DO. It places nothing, draws nothing, and reads no free text as a
geometry: `joint_face_statement` and `datum_statement` are stored as the reviewer's own words and
are interpreted by nothing here or downstream. It also does NOT resolve the carrier's length — no
authoritative length is available to this route, so an offset is validated for its own shape and
bounded against NO length. The 4540/4541 conflict is settled by its own review mechanism, never by
this route choosing one.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.plate_joint import DECISION_KINDS, validate_joint_decision
from app.engineering_data.plate_joint_decision_repository import (
    PlateJointRefused,
    record_plate_joint_decision,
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
    "REFUSED_STALE_REVISION",
    "REFUSED_DUPLICATE",
    "REFUSED_CLAIM",
    "PlateJointRouteRefused",
    "parse_joint_body",
    "record_plate_joint",
]

#: The route this module composes, declared here so "which path records a joint" has one answer.
ROUTE_PATH = "/production/review/{project_id}/plate-joints"

INPUT_REFUSED_NOT_A_MAPPING = "PLATE_JOINT_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "PLATE_JOINT_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "PLATE_JOINT_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_MISSING_FIELD = "PLATE_JOINT_INPUT_REFUSED_MISSING_FIELD"
INPUT_REFUSED_INVALID_FIELD = "PLATE_JOINT_INPUT_REFUSED_INVALID_FIELD"

REFUSED_MEMBER_UNKNOWN = "PLATE_JOINT_REFUSED_MEMBER_UNKNOWN"
REFUSED_DOCUMENT_NOT_OWNED = "PLATE_JOINT_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_STALE_REVISION = "PLATE_JOINT_REFUSED_STALE_REVISION"
REFUSED_DUPLICATE = "PLATE_JOINT_REFUSED_DUPLICATE"
REFUSED_CLAIM = "PLATE_JOINT_REFUSED_CLAIM"

#: Fields a caller MAY send. The joint and the datum are the reviewer's OWN WORDS.
_CLIENT_FIELDS = (
    "expected_revision", "plate_mark", "carrier_mark", "decision_kind", "rationale",
    "joint_face_statement", "datum_statement", "datum_offset_mm",
    "evidence_document_id", "evidence_page",
)
#: Fields the SERVER owns. A body naming any of them is refused, not ignored.
_SERVER_FIELDS = ("project_id", "reviewer", "recorded_at", "review_revision", "id", "decision_id")
_REQUIRED = ("expected_revision", "plate_mark", "carrier_mark", "decision_kind", "rationale")


class PlateJointRouteRefused(ValueError):
    """A refusal, named by its own code so the caller can branch on it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_joint_body(body: Any) -> dict[str, Any]:
    """The request body as the fields this route accepts, or a stated refusal.

    Strict in both directions: an unknown field and a server-owned field are both refused,
    because a request that tries to name the reviewer, the revision or the project is answered
    rather than quietly corrected.
    """
    if not isinstance(body, Mapping):
        raise PlateJointRouteRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body must be an object (got {type(body).__name__}).",
        )
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise PlateJointRouteRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request names field(s) the server owns: {owned}. The project, the reviewer, "
            "the revision and the timestamp are decided by the server, never by a request.",
        )
    unknown = sorted(named - set(_CLIENT_FIELDS))
    if unknown:
        raise PlateJointRouteRefused(
            INPUT_REFUSED_UNKNOWN_FIELD, f"the request names unknown field(s): {unknown}.")
    missing = sorted(name for name in _REQUIRED if name not in body)
    if missing:
        raise PlateJointRouteRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request is missing required field(s): {missing}.",
        )
    for name in ("plate_mark", "carrier_mark", "decision_kind", "rationale"):
        value = body.get(name)
        if not isinstance(value, str) or not value.strip():
            raise PlateJointRouteRefused(
                INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.")
    if body["decision_kind"] not in DECISION_KINDS:
        raise PlateJointRouteRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"decision_kind must be one of {list(DECISION_KINDS)} "
            f"(got {body['decision_kind']!r}).",
        )
    expected = body["expected_revision"]
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        raise PlateJointRouteRefused(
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


def _default_head(project_id: str, *, client) -> int:
    from app.engineering_data.connection_review_repository import latest_recorded_revision

    revision = latest_recorded_revision(project_id, client=client)
    return revision if isinstance(revision, int) else 0


def record_plate_joint(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    decisions=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Record one plate joint decision, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline: `store` (the project's member rows
    and documents), `claims` (J44), `decisions` (the store of decisions) and `client` (the
    database client the claim and the write use). The caller has already authenticated and
    authorized this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_joint_body(body)

    # Shape rules first, before any read or write: a contradictory decision cannot be built. No
    # carrier length is supplied, so no offset is bounded against one here — see the module note.
    try:
        validate_joint_decision(
            project_id=project_id,
            plate_mark=values["plate_mark"],
            carrier_mark=values["carrier_mark"],
            decision_kind=values["decision_kind"],
            rationale=values["rationale"],
            joint_face_statement=values.get("joint_face_statement"),
            datum_statement=values.get("datum_statement"),
            datum_offset_mm=values.get("datum_offset_mm"),
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
        )
    except ValueError as invalid:
        raise PlateJointRouteRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    record = decisions if decisions is not None else record_plate_joint_decision

    # CLAIM — liveness. A second reviewer working the project is refused, not interleaved.
    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise PlateJointRouteRefused(
                REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise

    try:
        # EXPECTED REVISION — J46's own check against the recorded rows, never a local counter.
        head = head_revision if head_revision is not None else _default_head(project_id, client=client)
        try:
            from app.production_review.project_workflow_resumption import check_expected_revision

            check_expected_revision(values["expected_revision"], head_revision=head)
        except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise PlateJointRouteRefused(
                    REFUSED_STALE_REVISION,
                    f"the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})",
                ) from refused
            raise

        # MEMBERS KNOWN — both marks must be members the project actually has.
        marks = {
            row.get("mark") for row in store.member_rows_for_project(project_id)
            if isinstance(row, Mapping)
        }
        for role in ("plate_mark", "carrier_mark"):
            if values[role] not in marks:
                raise PlateJointRouteRefused(
                    REFUSED_MEMBER_UNKNOWN,
                    f"the {role.replace('_mark', '')} {values[role]!r} is not a member of project "
                    f"{project_id!r}; a joint decision names members the project actually has.",
                )

        # DOCUMENT OWNED — evidence from another project is refused.
        if values.get("evidence_document_id"):
            documents = {
                row.get("id") for row in store.project_documents_for_project(project_id)
                if isinstance(row, Mapping)
            }
            if values["evidence_document_id"] not in documents:
                raise PlateJointRouteRefused(
                    REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {values['evidence_document_id']!r} is not a document of project "
                    f"{project_id!r}; evidence is only ever the project's own.",
                )

        # WRITE — one row. The database has the last word on the document FK, the uniqueness of
        # (plate, revision) and append-only.
        try:
            return record(
                project_id,
                plate_mark=values["plate_mark"],
                carrier_mark=values["carrier_mark"],
                decision_kind=values["decision_kind"],
                rationale=values["rationale"],
                review_revision=head,
                reviewer=reviewer,
                joint_face_statement=values.get("joint_face_statement"),
                datum_statement=values.get("datum_statement"),
                datum_offset_mm=values.get("datum_offset_mm"),
                evidence_document_id=values.get("evidence_document_id"),
                evidence_page=values.get("evidence_page"),
                client=client,
            )
        except PlateJointRefused as refused:
            code = {
                "PLATE_JOINT_REFUSED_DUPLICATE": REFUSED_DUPLICATE,
                "PLATE_JOINT_REFUSED_UNKNOWN_DOCUMENT": REFUSED_DOCUMENT_NOT_OWNED,
            }.get(refused.code, refused.code)
            raise PlateJointRouteRefused(code, refused.detail) from refused
    finally:
        # Release, and never let a release failure replace the outcome that is travelling.
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
