"""M57 — the authenticated write route for source-issue decisions.

    POST /production/review/{project_id}/source-issues

The route records ONE reviewer decision about one drawing's source issues. It performs no
engineering inference: the governing/superseded identities, the exact issues under evaluation,
the rationale and the evidence are the reviewer's own, and the project/reviewer/revision are
server-controlled.

ORDER (every step an existing authority)
========================================
    AUTH              app.main (`require_reviewer`)
    AUTHORIZATION     app.main (`_authorized_project`)
    BODY SHAPE        this module — strict, before any read/write
    CLAIM             J44 (liveness)
    EXPECTED REVISION J46/J22 (the review/source-set revision)
    DOCUMENT IDENTITY the project's own `project_documents` rows: id, SHA-256, revision
    PRIOR DECISION    an optional supersedes_decision_id belongs to this project/drawing
    WRITE             the append-only repository (one row)
    CLAIM RELEASE     J44

The current authorization admits the project owner; the decision records
`authority_basis = PROJECT_OWNER`. That proves ownership, NOT qualified source/document
authority. Because the application cannot distinguish the two, the composition REFUSES to
record a real decision until a governance model explicitly establishes that authority
(`SOURCE_ISSUE_AUTHORITY_ESTABLISHED`). `authority_established` exists only as an explicit
test seam; no request field can reach it.

ORDER when authority is established: AUTH -> AUTHORIZATION -> BODY SHAPE -> AUTHORITY
PREREQUISITE -> CLAIM -> EXPECTED REVISION -> DOCUMENT IDENTITY -> PRIOR DECISION -> WRITE.
The authority refusal happens before any store read or write.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.source_issue_decisions import (
    AUTHORITY_BASIS_PROJECT_OWNER,
    AUTHORITY_BASIS_WORKSPACE_APPROVER,
    DECISION_KINDS,
    SOURCE_ISSUE_AUTHORITY_ESTABLISHED,
    SOURCE_ISSUE_AUTHORITY_GAP,
    SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY,
    SOURCE_ISSUE_DECISION_CONTRADICTORY,
    SOURCE_ISSUE_DECISION_INVALID,
    SOURCE_ISSUE_DECISION_MISSING,
    SOURCE_ISSUE_DECISION_PROJECT,
    SOURCE_ISSUE_DECISION_SCOPE,
    SOURCE_ISSUE_DECISION_STALE,
    SourceIssueDecision,
    SourceIssueDecisionRefused,
)
from app.engineering_data.source_issue_decision_repository import (
    record_source_issue_decision as _record_decision,
    source_issue_decisions_for_project as _read_decisions,
)

__all__ = [
    "ROUTE_PATH",
    "SOURCE_ISSUE_DECISION_INVALID",
    "SOURCE_ISSUE_DECISION_MISSING",
    "SOURCE_ISSUE_DECISION_CONTRADICTORY",
    "SOURCE_ISSUE_DECISION_SCOPE",
    "SOURCE_ISSUE_DECISION_STALE",
    "SOURCE_ISSUE_DECISION_PROJECT",
    "SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY",
    "SOURCE_ISSUE_DECISION_REFUSED_CLAIM",
    "SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION",
    "SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT",
    "SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION",
    "SourceIssueDecisionRefused",
    "parse_decision_body",
    "record_source_issue_decision",
]

ROUTE_PATH = "/production/review/{project_id}/source-issues"

SOURCE_ISSUE_DECISION_REFUSED_CLAIM = "SOURCE_ISSUE_DECISION_REFUSED_CLAIM"
SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION = (
    "SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION")
SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT = "SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT"
SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION = (
    "SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION")

_CLIENT_FIELDS = (
    "expected_revision", "drawing_number", "decision_kind",
    "governing_document_id", "governing_document_sha256", "governing_revision",
    "superseded_document_id", "superseded_document_sha256", "superseded_revision",
    "issue_identities", "rationale", "evidence", "supersedes_decision_id",
)
_SERVER_FIELDS = (
    "project_id", "reviewer", "recorded_at", "review_revision", "id", "authority_basis",
    "decision_id",
)
_REQUIRED = (
    "expected_revision", "drawing_number", "decision_kind", "issue_identities",
    "rationale", "evidence",
)
_IDENTITY_FIELDS = ("document_sha256", "drawing_number", "revision")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_MISSING, f"{name} must be a non-empty string.")
    return value.strip()


def _optional(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _identity(value: Any, index: int) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"issue_identities[{index}] must be an object.")
    unknown = sorted(set(value) - set(_IDENTITY_FIELDS))
    if unknown:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"issue_identities[{index}] names unknown field(s) {unknown}.")
    return {name: _text(value.get(name), f"issue_identities[{index}].{name}")
            for name in _IDENTITY_FIELDS}


def parse_decision_body(body: Any) -> dict[str, Any]:
    """The request body as this route accepts it, or a stated refusal."""
    if not isinstance(body, Mapping):
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"the request body must be an object (got {type(body).__name__}).")
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"the request names field(s) the server owns: {owned}. The project, reviewer, "
            "revision, authority basis and timestamp are server-controlled.",
        )
    unknown = sorted(named - set(_CLIENT_FIELDS))
    if unknown:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID, f"the request names unknown field(s) {unknown}.")
    missing = sorted(name for name in _REQUIRED if name not in body)
    if missing:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_MISSING,
            f"the request is missing required field(s) {missing}.")
    expected = body.get("expected_revision")
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            "expected_revision must be a non-negative whole number.")
    kind = _text(body.get("decision_kind"), "decision_kind")
    if kind not in DECISION_KINDS:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {kind!r}).")
    identities = body.get("issue_identities")
    if not isinstance(identities, Sequence) or isinstance(identities, (str, bytes)) \
            or not identities:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_MISSING,
            "issue_identities must be a non-empty array of exact source issues.")
    parsed = {
        "expected_revision": expected,
        "drawing_number": _text(body.get("drawing_number"), "drawing_number"),
        "decision_kind": kind,
        "governing_document_id": _optional(
            body.get("governing_document_id"), "governing_document_id"),
        "governing_document_sha256": _optional(
            body.get("governing_document_sha256"), "governing_document_sha256"),
        "governing_revision": _optional(
            body.get("governing_revision"), "governing_revision"),
        "superseded_document_id": _optional(
            body.get("superseded_document_id"), "superseded_document_id"),
        "superseded_document_sha256": _optional(
            body.get("superseded_document_sha256"), "superseded_document_sha256"),
        "superseded_revision": _optional(
            body.get("superseded_revision"), "superseded_revision"),
        "issue_identities": [
            _identity(value, index) for index, value in enumerate(identities, start=1)
        ],
        "rationale": _text(body.get("rationale"), "rationale"),
        "evidence": _text(body.get("evidence"), "evidence"),
        "supersedes_decision_id": _optional(
            body.get("supersedes_decision_id"), "supersedes_decision_id"),
    }
    return parsed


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


def _document_for_issue(
    *,
    documents: Mapping[str, Mapping[str, Any]],
    document_id: str | None,
    sha256: str,
    revision: str,
    label: str,
) -> tuple[str, Mapping[str, Any]]:
    by_sha = [
        (doc_id, row) for doc_id, row in documents.items()
        if row.get("content_sha256") == sha256
    ]
    if document_id is not None:
        row = documents.get(document_id)
        if row is None:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
                f"{label} document {document_id!r} is not a document of this project.")
        if row.get("content_sha256") is not None and row.get("content_sha256") != sha256:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
                f"{label} document {document_id!r} has SHA-256 {row.get('content_sha256')!r}, "
                f"not the stated {sha256!r}.")
        if row.get("revision_label") is not None \
                and str(row.get("revision_label")) != revision:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
                f"{label} document {document_id!r} records revision "
                f"{row.get('revision_label')!r}, not the stated {revision!r}.")
        return document_id, row
    if len(by_sha) != 1:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
            f"{label} must identify exactly one project document by SHA-256 {sha256!r} "
            f"(found {len(by_sha)}); a document is never chosen by similarity.")
    document_id, row = by_sha[0]
    if row.get("revision_label") is not None \
            and str(row.get("revision_label")) != revision:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_REFUSED_DOCUMENT,
            f"{label} document records revision {row.get('revision_label')!r}, not the "
            f"stated {revision!r}.")
    return document_id, row


def record_source_issue_decision(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    decisions_reader=None,
    decisions_writer=None,
    client=None,
    head_revision: int | None = None,
    authority_established: bool | None = None,
    authority_basis: str | None = None,
) -> Mapping[str, Any]:
    """Record one source-issue decision, or refuse it by its own code.

    `authority_established` is a TEST SEAM, never a request field. Production callers omit
    it, so the governance prerequisite below refuses every real write while
    `SOURCE_ISSUE_AUTHORITY_ESTABLISHED` is False.

    `authority_basis` is supplied by the SERVER, never by a request: the route passes
    `WORKSPACE_APPROVER` only when the database has said the authenticated person holds the
    approver role in the project's workspace. That one basis establishes the prerequisite for this
    call and is stored with the decision. Any other value is refused; `None` keeps the existing
    behaviour (owner basis, refused while the constant is False).
    """
    if authority_basis not in (None, AUTHORITY_BASIS_WORKSPACE_APPROVER):
        raise ValueError(
            f"authority_basis may only be {AUTHORITY_BASIS_WORKSPACE_APPROVER!r} or omitted "
            f"(got {authority_basis!r}).")
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty string.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty string.")
    values = parse_decision_body(body)

    approver = authority_basis == AUTHORITY_BASIS_WORKSPACE_APPROVER
    established = approver or (
        SOURCE_ISSUE_AUTHORITY_ESTABLISHED
        if authority_established is None else authority_established)
    if not established:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY,
            "no source-issue decision was recorded: " + SOURCE_ISSUE_AUTHORITY_GAP,
        )

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    reader = decisions_reader if decisions_reader is not None else _read_decisions
    writer = decisions_writer if decisions_writer is not None else _record_decision

    # SHAPE/CONTRADICTION first, before any read or write. The server supplies the project,
    # reviewer, revision and authority basis; the body supplied the rest.
    try:
        decision = SourceIssueDecision(
            project_id=project_id,
            drawing_number=values["drawing_number"],
            decision_kind=values["decision_kind"],
            issue_identities=tuple(values["issue_identities"]),
            rationale=values["rationale"],
            evidence=values["evidence"],
            review_revision=head_revision if head_revision is not None else 0,
            reviewer=reviewer,
            governing_issue=(
                None if values["governing_document_sha256"] is None else {
                    "document_sha256": values["governing_document_sha256"],
                    "drawing_number": values["drawing_number"],
                    "revision": values["governing_revision"],
                }
            ),
            superseded_issue=(
                None if values["superseded_document_sha256"] is None else {
                    "document_sha256": values["superseded_document_sha256"],
                    "drawing_number": values["drawing_number"],
                    "revision": values["superseded_revision"],
                }
            ),
            authority_basis=(
                AUTHORITY_BASIS_WORKSPACE_APPROVER if approver else AUTHORITY_BASIS_PROJECT_OWNER),
            supersedes_decision_id=values["supersedes_decision_id"],
        )
    except SourceIssueDecisionRefused:
        raise
    except (TypeError, ValueError) as invalid:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID, str(invalid)) from invalid

    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise
    try:
        head = (head_revision if head_revision is not None
                else _default_head(project_id, client=client))
        try:
            from app.production_review.project_workflow_resumption import (
                check_expected_revision,
            )
            check_expected_revision(values["expected_revision"], head_revision=head)
        except Exception as refused:  # noqa: BLE001
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION,
                    f"the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})",
                ) from refused
            raise

        # Rebuild with the server-controlled head, never the pre-read placeholder.
        decision = dataclasses.replace(decision, review_revision=head)

        documents = {
            str(row.get("id")): row
            for row in store.project_documents_for_project(project_id)
            if isinstance(row, Mapping) and row.get("id") is not None
        }
        governing_document_id = None
        superseded_document_id = None
        if decision.governing_issue is not None:
            governing_document_id, _row = _document_for_issue(
                documents=documents,
                document_id=values["governing_document_id"],
                sha256=decision.governing_issue.document_sha256,
                revision=decision.governing_issue.revision or "",
                label="governing",
            )
        if decision.superseded_issue is not None:
            superseded_document_id, _row = _document_for_issue(
                documents=documents,
                document_id=values["superseded_document_id"],
                sha256=decision.superseded_issue.document_sha256,
                revision=decision.superseded_issue.revision or "",
                label="superseded",
            )
        for index, identity in enumerate(values["issue_identities"], start=1):
            _document_for_issue(
                documents=documents,
                document_id=None,
                sha256=identity["document_sha256"],
                revision=identity["revision"],
                label=f"issue_identities[{index}]",
            )

        if decision.supersedes_decision_id is not None:
            prior = tuple(
                existing for existing in reader(project_id, client=client)
                if existing.decision_id == decision.supersedes_decision_id
            )
            if len(prior) != 1:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION,
                    f"prior decision {decision.supersedes_decision_id!r} is not recorded for "
                    "this project.")
            if prior[0].drawing_number != decision.drawing_number:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION,
                    "the prior decision belongs to a different drawing.")

        try:
            written = writer(
                project_id, decision,
                governing_document_id=governing_document_id,
                superseded_document_id=superseded_document_id,
                client=client,
            )
        except SourceIssueDecisionRefused:
            raise
        except Exception as error:  # noqa: BLE001
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_INVALID,
                f"the decision could not be recorded: {error}",
            ) from error
        return {
            "decision_id": written.decision_id,
            "drawing_number": written.drawing_number,
            "decision_kind": written.decision_kind,
            "governing_issue": (
                None if written.governing_issue is None else written.governing_issue.key),
            "superseded_issue": (
                None if written.superseded_issue is None else written.superseded_issue.key),
            "review_revision": written.review_revision,
            "reviewer": written.reviewer,
            "authority_basis": written.authority_basis,
            "recorded_at": written.recorded_at,
        }
    finally:
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001
            pass
