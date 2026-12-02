"""J63E1 — THE PRODUCTION ROUTE THAT RECORDS A MEMBER SECTION IDENTITY.

WHAT THIS IS
============
One authenticated, project-authorized write route:

    POST /production/review/{project_id}/section-identities

It records ONE human decision about ONE member's section identity, and nothing else. It is the
counterpart of the read-only reviewer evidence page: that page shows what a decision would be
about; this route is how the decision is recorded.

WHAT IT COMPOSES, IN ORDER (every step an existing authority)
=============================================================
    AUTH              app/main.py (`require_reviewer`)
    AUTHORIZATION     app/main.py (`_authorized_project`)
    BODY PARSE        this module — strict, and the FIRST thing that runs
    CLAIM             app.production_review.project_review_claim (J44) — liveness
    EXPECTED REVISION app.production_review.project_workflow_resumption (J46)
    MEMBER SELECTED   the exact persisted steel_members row (member_id), in stable order
    SOURCE TOKEN      the member's own raw section_name_raw, verbatim
    DRAWING LINEAGE   the member's source drawing, its project ownership and its revision
    SECTION EXISTS    the catalogue — exact name; every geometry field its family needs
    CATALOGUE BIND    the exact row values and a digest the decision carries
    DOCUMENT OWNED    the project's own documents — evidence from another project is refused
    SUPERSESSION      explicit prior, member-local sequence, governing-only, cycle-refused
    WRITE             app.engineering_data.member_section_decision_repository (one row)
    CLAIM RELEASE     J44

THE BODY CARRIES ONLY THE DECISION. `project_id`, the reviewer, the review revision, the
decision sequence, the source drawing/document/revision, the catalogue binding and the
timestamp are SERVER-CONTROLLED. A body naming any of them is REFUSED rather than quietly
corrected. `review_revision` remains the truthful J22 revision; a correction is ordered by its
own `decision_sequence`, never by inventing or advancing a review revision.

WHAT THE ROUTE DOES NOT DO. It generates no drawing, resolves no suffix fallback, creates no
catalogue row, takes no gate decision and changes no status. Recording a decision changes no
gate outcome: the existing identity rule and every downstream gate re-decide exactly as before.
A `RESOLVED_HUMAN` decision is a HUMAN decision, and is never presented as authoritative
verification. The route authenticates and authorizes a reviewer; it does NOT verify an
engineering qualification, and a resolved identity is not a dimensional approval, engineering
approval or fabrication readiness.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.cad_engine.member_section_identities import (
    DECISION_CONTRACT_VERSION_SCOPED,
    DECISION_KINDS,
    MemberSectionDecision,
    catalogue_binding,
    catalogue_geometry_missing,
    decisions_from_rows,
    governing_decision_for,
    validate_decision_values,
    validate_scoped_decision,
    validate_supersession,
)
from app.engineering_data.member_section_decision_repository import (
    MemberDecisionRefused,
    record_member_section_decision,
)
from app.engineering_data.section_matcher import RESOLUTION_EXACT

__all__ = [
    "ROUTE_PATH",
    "INPUT_REFUSED_NOT_A_MAPPING",
    "INPUT_REFUSED_UNKNOWN_FIELD",
    "INPUT_REFUSED_SERVER_OWNED_FIELD",
    "INPUT_REFUSED_MISSING_FIELD",
    "INPUT_REFUSED_INVALID_FIELD",
    "REFUSED_MEMBER_UNKNOWN",
    "REFUSED_MEMBER_MISMATCH",
    "REFUSED_MEMBER_NOT_SELECTED",
    "REFUSED_SOURCE_TOKEN_MISMATCH",
    "REFUSED_SOURCE_CONTEXT_UNAVAILABLE",
    "REFUSED_DRAWING_NOT_OWNED",
    "REFUSED_DRAWING_REVISION_MISMATCH",
    "REFUSED_UNKNOWN_SECTION",
    "REFUSED_CATALOGUE_GEOMETRY_MISSING",
    "REFUSED_DOCUMENT_NOT_OWNED",
    "REFUSED_STALE_REVISION",
    "REFUSED_DUPLICATE",
    "REFUSED_SUPERSESSION_UNKNOWN",
    "REFUSED_SUPERSESSION_CROSS_MEMBER",
    "REFUSED_SUPERSESSION_NOT_GOVERNING",
    "REFUSED_SUPERSESSION_REQUIRED",
    "REFUSED_SUPERSESSION_DUPLICATE",
    "REFUSED_SUPERSESSION_CYCLE",
    "REFUSED_DECISION_AMBIGUOUS",
    "REFUSED_CLAIM",
    "MemberIdentityRefused",
    "MemberSectionDecisionRequest",
    "MemberSectionDecisionResponse",
    "RefusalResponse",
    "parse_decision_body",
    "record_member_identity",
]

#: The route this module composes. Declared here so "which path records an identity" has one
#: answer in the codebase. The path carries none of the vocabulary J20's guard forbids.
ROUTE_PATH = "/production/review/{project_id}/section-identities"


class MemberSectionDecisionRequest(BaseModel):
    """The CLIENT-OWNED fields of one section-identity decision.

    The decision sequence, source drawing/document/revision scope, catalogue binding and
    contract version are SERVER-OWNED and are deliberately not declared here. They are
    derived from the member row and the catalogue, never accepted from a request.

    `supersedes_decision_id` is the one exception: an explicit correction must name the
    prior decision it corrects. The server still validates that it is the CURRENT governing
    decision for this exact member and derives the new sequence; the client does not choose
    the sequence, the source scope or the binding.

    Extra fields are allowed at the schema level so the runtime parser can refuse an
    unknown or server-owned field with its own named code; OpenAPI does not silently widen
    the accepted contract.
    """

    model_config = ConfigDict(extra="allow")

    expected_revision: int = Field(ge=0)
    member_id: str = Field(min_length=1)
    member_mark: str = Field(min_length=1)
    drawing_token: str = Field(min_length=1)
    drawing_revision: str | None = None
    decision_kind: Literal[
        "RESOLVED_DOCUMENT", "RESOLVED_HUMAN", "UNRESOLVED", "REJECTED"
    ]
    resolved_section_name: str | None = None
    rationale: str = Field(min_length=1)
    evidence_document_id: str | None = None
    evidence_page: int | None = Field(default=None, ge=1)
    supersedes_decision_id: str | None = None


class MemberSectionDecisionResponse(BaseModel):
    """The recorded decision, as the route returns it."""

    member_id: str | None = None
    member_mark: str
    decision_kind: str
    resolved_section_name: str | None = None
    reviewer: str
    review_revision: int
    decision_sequence: int
    supersedes_decision_id: str | None = None
    catalogue_binding_digest: str | None = None
    recorded_at: str | None = None


class RefusalResponse(BaseModel):
    """One named refusal, in the shape the production routes already use."""

    model_config = ConfigDict(extra="allow")

    refusal: str
    reason: str

INPUT_REFUSED_NOT_A_MAPPING = "MEMBER_IDENTITY_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "MEMBER_IDENTITY_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "MEMBER_IDENTITY_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_MISSING_FIELD = "MEMBER_IDENTITY_INPUT_REFUSED_MISSING_FIELD"
INPUT_REFUSED_INVALID_FIELD = "MEMBER_IDENTITY_INPUT_REFUSED_INVALID_FIELD"

REFUSED_MEMBER_UNKNOWN = "MEMBER_IDENTITY_REFUSED_MEMBER_UNKNOWN"
REFUSED_MEMBER_MISMATCH = "MEMBER_IDENTITY_REFUSED_MEMBER_MISMATCH"
REFUSED_MEMBER_NOT_SELECTED = "MEMBER_IDENTITY_REFUSED_MEMBER_NOT_SELECTED"
REFUSED_SOURCE_TOKEN_MISMATCH = "MEMBER_IDENTITY_REFUSED_SOURCE_TOKEN_MISMATCH"
REFUSED_SOURCE_CONTEXT_UNAVAILABLE = "MEMBER_IDENTITY_REFUSED_SOURCE_CONTEXT_UNAVAILABLE"
REFUSED_DRAWING_NOT_OWNED = "MEMBER_IDENTITY_REFUSED_DRAWING_NOT_OWNED"
REFUSED_DRAWING_REVISION_MISMATCH = "MEMBER_IDENTITY_REFUSED_DRAWING_REVISION_MISMATCH"
REFUSED_UNKNOWN_SECTION = "MEMBER_IDENTITY_REFUSED_UNKNOWN_SECTION"
REFUSED_CATALOGUE_GEOMETRY_MISSING = \
    "MEMBER_IDENTITY_REFUSED_CATALOGUE_GEOMETRY_MISSING"
REFUSED_DOCUMENT_NOT_OWNED = "MEMBER_IDENTITY_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_STALE_REVISION = "MEMBER_IDENTITY_REFUSED_STALE_REVISION"
REFUSED_DUPLICATE = "MEMBER_IDENTITY_REFUSED_DUPLICATE"
REFUSED_SUPERSESSION_UNKNOWN = "MEMBER_IDENTITY_REFUSED_SUPERSESSION_UNKNOWN"
REFUSED_SUPERSESSION_CROSS_MEMBER = \
    "MEMBER_IDENTITY_REFUSED_SUPERSESSION_CROSS_MEMBER"
REFUSED_SUPERSESSION_NOT_GOVERNING = \
    "MEMBER_IDENTITY_REFUSED_SUPERSESSION_NOT_GOVERNING"
REFUSED_SUPERSESSION_REQUIRED = "MEMBER_IDENTITY_REFUSED_SUPERSESSION_REQUIRED"
REFUSED_SUPERSESSION_DUPLICATE = "MEMBER_IDENTITY_REFUSED_SUPERSESSION_DUPLICATE"
REFUSED_SUPERSESSION_CYCLE = "MEMBER_IDENTITY_REFUSED_SUPERSESSION_CYCLE"
REFUSED_DECISION_AMBIGUOUS = "MEMBER_IDENTITY_REFUSED_DECISION_AMBIGUOUS"
REFUSED_CLAIM = "MEMBER_IDENTITY_REFUSED_CLAIM"

#: Fields a caller MAY send.
_CLIENT_FIELDS = (
    "expected_revision", "member_id", "member_mark", "drawing_token",
    "drawing_revision", "decision_kind", "resolved_section_name", "rationale",
    "evidence_document_id", "evidence_page", "supersedes_decision_id",
)
#: Fields the SERVER owns. A body naming any of them is refused, not ignored.
_SERVER_FIELDS = (
    "project_id", "reviewer", "recorded_at", "review_revision", "id", "decision_id",
    "decision_sequence", "source_drawing_id", "source_document_id",
    "source_drawing_revision", "catalogue_binding", "decision_contract_version",
)
_REQUIRED = (
    "expected_revision", "member_id", "member_mark", "drawing_token", "decision_kind",
    "rationale",
)


class MemberIdentityRefused(ValueError):
    """A refusal, named by its own code so the caller can branch on it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_decision_body(body: Any) -> dict[str, Any]:
    """The request body as the fields this route accepts, or a stated refusal.

    Strict in both directions: an unknown field and a server-owned field are both refused,
    because a request that tries to name the reviewer, the revision or the project is answered
    rather than quietly corrected.
    """
    if not isinstance(body, Mapping):
        raise MemberIdentityRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body must be an object (got {type(body).__name__}).",
        )
    named = set(body)
    owned = sorted(named & set(_SERVER_FIELDS))
    if owned:
        raise MemberIdentityRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request names field(s) the server owns: {owned}. The project, the reviewer, "
            "the revision and the timestamp are decided by the server, never by a request.",
        )
    unknown = sorted(named - set(_CLIENT_FIELDS))
    if unknown:
        raise MemberIdentityRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"the request names unknown field(s): {unknown}.",
        )
    missing = sorted(name for name in _REQUIRED if name not in body)
    if missing:
        raise MemberIdentityRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request is missing required field(s): {missing}.",
        )
    for name in (
        "member_id", "member_mark", "drawing_token", "decision_kind", "rationale",
    ):
        value = body.get(name)
        if not isinstance(value, str) or not value.strip():
            raise MemberIdentityRefused(
                INPUT_REFUSED_INVALID_FIELD, f"{name} must be a non-empty string.",
            )
    for name in ("drawing_revision", "supersedes_decision_id"):
        value = body.get(name)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise MemberIdentityRefused(
                INPUT_REFUSED_INVALID_FIELD,
                f"{name} must be a non-empty string when supplied.",
            )
    if body["decision_kind"] not in DECISION_KINDS:
        raise MemberIdentityRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"decision_kind must be one of {list(DECISION_KINDS)} "
            f"(got {body['decision_kind']!r}).",
        )
    expected = body["expected_revision"]
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        raise MemberIdentityRefused(
            INPUT_REFUSED_INVALID_FIELD,
            f"expected_revision must be a non-negative whole number (got {expected!r}).",
        )
    return {name: body.get(name) for name in _CLIENT_FIELDS}


def _default_store():
    from app.engineering_data import repository as project_store

    return project_store


def _default_catalogue():
    from app.production_connection_review import section_matcher_for_review

    return section_matcher_for_review()


def _default_claims():
    from app.production_review import project_review_claim

    return project_review_claim


def _default_head(project_id: str, *, client) -> int:
    from app.engineering_data.connection_review_repository import latest_recorded_revision

    revision = latest_recorded_revision(project_id, client=client)
    return revision if isinstance(revision, int) else 0


def _member_context_rows(store, project_id: str) -> tuple[Mapping[str, Any], ...]:
    """The persisted members a decision can address, in the store's stable order."""
    read = getattr(store, "member_decision_context_rows_for_project", None)
    rows = read(project_id) if callable(read) else store.member_rows_for_project(project_id)
    return tuple(row for row in (rows or ()) if isinstance(row, Mapping))


def _recorded_decisions(store, project_id: str):
    read = getattr(store, "member_section_decisions_for_project", None)
    if not callable(read):
        return ()
    try:
        return decisions_from_rows(read(project_id) or ())
    except ValueError as invalid:
        raise MemberIdentityRefused(
            REFUSED_DECISION_AMBIGUOUS,
            f"the project's recorded section decisions could not be read as decisions "
            f"({invalid}).",
        ) from invalid


def _drawing_scope(
    store, project_id: str, member: Mapping[str, Any],
) -> tuple[str, str | None, str | None]:
    """The member's drawing lineage, validated against this project.

    Returns `(source_drawing_id, source_document_id, source_drawing_revision)`. A missing
    member lineage, a missing drawing row, a drawing of another project, or a document of
    another project all refuse; none is filled in.
    """
    drawing_id = member.get("source_drawing_id")
    if not isinstance(drawing_id, str) or not drawing_id.strip():
        raise MemberIdentityRefused(
            REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
            f"member {member.get('id')!r} records no source drawing lineage; a decision "
            "cannot be scoped to a drawing it cannot name.",
        )
    read_drawing = getattr(store, "drawing_by_id", None)
    if not callable(read_drawing):
        raise MemberIdentityRefused(
            REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
            "the project store cannot read the member's source drawing row.",
        )
    drawing = read_drawing(drawing_id)
    if not isinstance(drawing, Mapping) or drawing.get("id") != drawing_id:
        raise MemberIdentityRefused(
            REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
            f"the member's source drawing {drawing_id!r} does not exist.",
        )
    read_sets = getattr(store, "drawing_sets_for_project", None)
    if not callable(read_sets):
        raise MemberIdentityRefused(
            REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
            "the project store cannot read the project's drawing sets.",
        )
    set_ids = {
        row.get("id") for row in (read_sets(project_id) or ())
        if isinstance(row, Mapping)
    }
    if drawing.get("drawing_set_id") not in set_ids:
        raise MemberIdentityRefused(
            REFUSED_DRAWING_NOT_OWNED,
            f"drawing {drawing_id!r} is not a drawing of project {project_id!r}.",
        )
    document_id = drawing.get("document_id")
    if document_id is not None:
        read_documents = getattr(store, "project_documents_for_project", None)
        if not callable(read_documents):
            raise MemberIdentityRefused(
                REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
                "the project store cannot read the project's documents.",
            )
        document_ids = {
            row.get("id") for row in (read_documents(project_id) or ())
            if isinstance(row, Mapping)
        }
        if document_id not in document_ids:
            raise MemberIdentityRefused(
                REFUSED_DRAWING_NOT_OWNED,
                f"the source drawing's document {document_id!r} is not a document of project "
                f"{project_id!r}.",
            )
    source_page = member.get("source_page")
    page_count = drawing.get("page_count")
    if source_page is not None:
        if isinstance(source_page, bool) or not isinstance(source_page, int) \
                or source_page < 1:
            raise MemberIdentityRefused(
                REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
                f"member {member.get('id')!r} records source_page {source_page!r}; a page "
                "is a positive whole number.",
            )
        if isinstance(page_count, int) and not isinstance(page_count, bool) \
                and source_page > page_count:
            raise MemberIdentityRefused(
                REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
                f"member {member.get('id')!r} records source_page {source_page}, but the "
                f"source drawing has only {page_count} page(s).",
            )
    revision = drawing.get("revision")
    revision = str(revision).strip() if revision is not None and str(revision).strip() else None
    return drawing_id, document_id, revision


def _supersession(
    existing,
    *,
    project_id: str,
    member_id: str,
    member_mark: str,
    supersedes_decision_id: str | None,
) -> tuple[int, str | None]:
    """The decision sequence and explicit prior this write must carry.

    A first decision is sequence 1 with no prior. Once a decision exists for the member,
    a new one MUST name the current governing decision; the sequence is prior + 1. This is
    what makes a correction possible without a new J22 revision, while keeping the
    workflow revision truthful.
    """
    if supersedes_decision_id is None:
        governing = governing_decision_for(
            existing, member_id=member_id, member_mark=member_mark)
        if governing is not None:
            raise MemberIdentityRefused(
                REFUSED_SUPERSESSION_REQUIRED,
                f"member {member_id!r} already has a governing decision "
                f"({governing.decision_id!r}); a correction must name it in "
                "supersedes_decision_id.",
            )
        return 1, None

    by_id = {
        decision.decision_id: decision for decision in existing
        if decision.decision_id is not None
    }
    prior = by_id.get(supersedes_decision_id)
    if prior is None:
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_UNKNOWN,
            f"superseded decision {supersedes_decision_id!r} is not recorded for this "
            "project.",
        )
    if prior.project_id not in (None, project_id):
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_CROSS_MEMBER,
            f"superseded decision {prior.decision_id!r} belongs to another project.",
        )
    if prior.member_id is not None:
        if prior.member_id != member_id:
            raise MemberIdentityRefused(
                REFUSED_SUPERSESSION_CROSS_MEMBER,
                f"a decision for member {member_id!r} cannot supersede a decision for "
                f"member {prior.member_id!r}.",
            )
    elif prior.member_mark != member_mark:
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_CROSS_MEMBER,
            f"a decision for mark {member_mark!r} cannot supersede a legacy decision for "
            f"mark {prior.member_mark!r}.",
        )
    if any(
        decision.supersedes_decision_id == prior.decision_id for decision in existing
    ):
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_DUPLICATE,
            f"decision {prior.decision_id!r} has already been superseded.",
        )
    governing = governing_decision_for(
        existing, member_id=member_id, member_mark=member_mark)
    if governing is None or governing.decision_id != prior.decision_id:
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_NOT_GOVERNING,
            f"decision {prior.decision_id!r} is not the governing decision for member "
            f"{member_id!r}; a correction supersedes the current decision, never an older "
            "one.",
        )
    # Cycle guard, before the write. A malformed stored chain is refused, never followed.
    seen: set[str] = set()
    cursor = prior
    while cursor is not None and cursor.supersedes_decision_id:
        if cursor.decision_id in seen:
            raise MemberIdentityRefused(
                REFUSED_SUPERSESSION_CYCLE,
                "the stored supersession chain contains a cycle.",
            )
        seen.add(cursor.decision_id)
        next_id = cursor.supersedes_decision_id
        cursor = by_id.get(next_id)
        if cursor is None:
            raise MemberIdentityRefused(
                REFUSED_SUPERSESSION_UNKNOWN,
                f"the stored supersession chain names unknown prior {next_id!r}.",
            )
    if cursor is not None and cursor.decision_id in seen:
        raise MemberIdentityRefused(
            REFUSED_SUPERSESSION_CYCLE,
            "the stored supersession chain contains a cycle.",
        )
    return prior.decision_sequence + 1, prior.decision_id


def record_member_identity(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    catalogue=None,
    claims=None,
    decisions=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Record one member section-identity decision, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline: `store` (the project's member rows
    and documents), `catalogue` (the section matcher), `claims` (J44), `decisions` (the store
    of decisions) and `client` (the database client the claim and the write use). The caller has
    already authenticated and authorized this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_decision_body(body)

    # Shape rules first, before any read or write: a contradictory decision cannot be built.
    try:
        validate_decision_values(
            decision_kind=values["decision_kind"],
            rationale=values["rationale"],
            resolved_section_name=values.get("resolved_section_name"),
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
            member_mark=values["member_mark"],
            drawing_token=values["drawing_token"],
        )
    except ValueError as invalid:
        raise MemberIdentityRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    record = decisions if decisions is not None else record_member_section_decision

    # CLAIM — liveness. A second reviewer working the project is refused, not interleaved.
    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise MemberIdentityRefused(
                REFUSED_CLAIM,
                f"the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise

    try:
        # EXPECTED REVISION — J46's own check against J22's own rows, never a local counter.
        head = head_revision if head_revision is not None else _default_head(project_id, client=client)
        try:
            from app.production_review.project_workflow_resumption import check_expected_revision

            check_expected_revision(values["expected_revision"], head_revision=head)
        except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise MemberIdentityRefused(
                    REFUSED_STALE_REVISION,
                    f"the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})",
                ) from refused
            raise

        # MEMBER KNOWN — the decision names a PERSISTED member, not merely a mark. The
        # reader is ordered, so the member a duplicate mark consolidates on is deterministic.
        member_rows = _member_context_rows(store, project_id)
        by_id = {
            row.get("id"): row for row in member_rows
            if isinstance(row.get("id"), str)
        }
        member = by_id.get(values["member_id"])
        if member is None:
            raise MemberIdentityRefused(
                REFUSED_MEMBER_UNKNOWN,
                f"member {values['member_id']!r} is not a persisted member of project "
                f"{project_id!r}; a decision addresses a steel_members row, not a mark.",
            )
        selected_by_mark: dict[str, str] = {}
        for row in member_rows:
            mark = row.get("mark")
            if isinstance(mark, str) and mark not in selected_by_mark \
                    and isinstance(row.get("id"), str):
                selected_by_mark[mark] = row["id"]
        if selected_by_mark.get(values["member_mark"]) != values["member_id"]:
            raise MemberIdentityRefused(
                REFUSED_MEMBER_NOT_SELECTED,
                f"member {values['member_id']!r} is a persisted row for mark "
                f"{values['member_mark']!r}, but it is not the row the reconstruction selects "
                "for that mark. A decision for its duplicate cannot resolve the selected row, "
                "and is refused rather than silently ineffective.",
            )
        if member.get("project_id") not in (None, project_id):
            raise MemberIdentityRefused(
                REFUSED_MEMBER_UNKNOWN,
                f"member {values['member_id']!r} belongs to another project.",
            )
        if member.get("mark") != values["member_mark"]:
            raise MemberIdentityRefused(
                REFUSED_MEMBER_MISMATCH,
                f"member {values['member_id']!r} carries mark {member.get('mark')!r}, not "
                f"{values['member_mark']!r}.",
            )

        # SOURCE TOKEN — the decision must name the member's OWN captured token. The token
        # is never re-spelled, uppercased or normalised into agreement.
        raw_token = member.get("section_name_raw")
        if not isinstance(raw_token, str) or not raw_token.strip():
            raise MemberIdentityRefused(
                REFUSED_SOURCE_CONTEXT_UNAVAILABLE,
                f"member {values['member_id']!r} records no raw source section token; a "
                "decision cannot be scoped to a token that was never captured.",
            )
        if raw_token.strip() != values["drawing_token"].strip():
            raise MemberIdentityRefused(
                REFUSED_SOURCE_TOKEN_MISMATCH,
                f"member {values['member_id']!r} records raw source token {raw_token!r}, not "
                f"{values['drawing_token']!r}.",
            )

        # SOURCE DRAWING — the member's own drawing lineage, owned by this project.
        source_drawing_id, source_document_id, source_drawing_revision = _drawing_scope(
            store, project_id, member)
        requested_revision = values.get("drawing_revision")
        if requested_revision is not None:
            if source_drawing_revision is None:
                raise MemberIdentityRefused(
                    REFUSED_DRAWING_REVISION_MISMATCH,
                    "the source drawing states no revision, so the requested drawing "
                    "revision cannot be validated.",
                )
            if requested_revision.strip() != source_drawing_revision:
                raise MemberIdentityRefused(
                    REFUSED_DRAWING_REVISION_MISMATCH,
                    f"the source drawing is revision {source_drawing_revision!r}, not "
                    f"{requested_revision!r}.",
                )
        try:
            validate_scoped_decision(
                project_id=project_id,
                member_row=member,
                member_id=values["member_id"],
                member_mark=values["member_mark"],
                drawing_token=values["drawing_token"],
                source_drawing_id=source_drawing_id,
                source_document_id=source_document_id,
                source_drawing_revision=source_drawing_revision,
                requested_drawing_revision=values.get("drawing_revision"),
            )
        except ValueError as invalid:
            raise MemberIdentityRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

        # SECTION EXISTS AND CAN BE BUILT — an exact catalogue row, with every geometry field
        # its family's builder requires, and a binding over the exact data used.
        binding = None
        if values.get("resolved_section_name"):
            catalogue = catalogue if catalogue is not None else _default_catalogue()
            name = values["resolved_section_name"]
            outcome = catalogue.resolve(name)
            row = getattr(outcome, "catalogue_row", None)
            if getattr(outcome, "resolution", None) != RESOLUTION_EXACT \
                    or not isinstance(row, Mapping) or row.get("name") != name:
                raise MemberIdentityRefused(
                    REFUSED_UNKNOWN_SECTION,
                    f"the catalogue has no section named exactly {name!r}; a recorded identity "
                    "must be an existing catalogue section, never a substitution.",
                )
            missing = catalogue_geometry_missing(row)
            if missing:
                raise MemberIdentityRefused(
                    REFUSED_CATALOGUE_GEOMETRY_MISSING,
                    f"catalogue section {name!r} is missing required geometry field(s) "
                    f"{list(missing)}; a resolved decision is never bound to a section that "
                    "cannot be built.",
                )
            binding = catalogue_binding(
                row,
                reference_identity=getattr(catalogue, "reference_identity", None),
                catalogue_version=getattr(catalogue, "catalogue_version", None),
            )

        # DOCUMENT OWNED — evidence from another project is refused.
        if values.get("evidence_document_id"):
            documents = {
                row.get("id") for row in store.project_documents_for_project(project_id)
                if isinstance(row, Mapping)
            }
            if values["evidence_document_id"] not in documents:
                raise MemberIdentityRefused(
                    REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {values['evidence_document_id']!r} is not a document of project "
                    f"{project_id!r}; evidence is only ever the project's own.",
                )

        # SUPERSESSION — explicit, governing-only, and ordered by a decision-local sequence.
        # `review_revision` remains the truthful J22 revision; it is NOT advanced to make a
        # correction possible.
        existing = _recorded_decisions(store, project_id)
        try:
            decision_sequence, supersedes_id = _supersession(
                existing,
                project_id=project_id,
                member_id=values["member_id"],
                member_mark=values["member_mark"],
                supersedes_decision_id=values.get("supersedes_decision_id"),
            )
        except MemberIdentityRefused:
            raise
        except Exception as invalid:  # ambiguous governing history, malformed chain
            raise MemberIdentityRefused(
                REFUSED_DECISION_AMBIGUOUS,
                f"the project's recorded decisions cannot determine one governing decision "
                f"({invalid}).",
            ) from invalid

        # Final pure check: shape, scope, and supersession coherence, BEFORE the one write.
        new_decision = MemberSectionDecision(
            member_mark=values["member_mark"],
            drawing_token=values["drawing_token"],
            decision_kind=values["decision_kind"],
            rationale=values["rationale"],
            review_revision=head,
            reviewer=reviewer,
            resolved_section_name=values.get("resolved_section_name"),
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
            member_id=values["member_id"],
            source_drawing_id=source_drawing_id,
            source_document_id=source_document_id,
            source_drawing_revision=source_drawing_revision,
            decision_sequence=decision_sequence,
            supersedes_decision_id=supersedes_id,
            catalogue_binding=binding,
            decision_contract_version=DECISION_CONTRACT_VERSION_SCOPED,
            project_id=project_id,
        )
        try:
            validate_decision_values(
                decision_kind=new_decision.decision_kind,
                rationale=new_decision.rationale,
                resolved_section_name=new_decision.resolved_section_name,
                evidence_document_id=new_decision.evidence_document_id,
                evidence_page=new_decision.evidence_page,
                member_mark=new_decision.member_mark,
                drawing_token=new_decision.drawing_token,
                member_id=new_decision.member_id,
                source_drawing_id=new_decision.source_drawing_id,
                source_document_id=new_decision.source_document_id,
                source_drawing_revision=new_decision.source_drawing_revision,
                decision_sequence=new_decision.decision_sequence,
                supersedes_decision_id=new_decision.supersedes_decision_id,
                catalogue_binding=new_decision.catalogue_binding,
                decision_contract_version=new_decision.decision_contract_version,
            )
            validate_supersession(new_decision=new_decision, existing=existing)
        except ValueError as invalid:
            raise MemberIdentityRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

        # WRITE — one row. The database has the last word on the member/drawing/document
        # FKs, the member-scoped sequence, supersession and append-only.
        try:
            return record(
                project_id,
                member_mark=values["member_mark"],
                drawing_token=values["drawing_token"],
                decision_kind=values["decision_kind"],
                rationale=values["rationale"],
                review_revision=head,
                reviewer=reviewer,
                resolved_section_name=values.get("resolved_section_name"),
                evidence_document_id=values.get("evidence_document_id"),
                evidence_page=values.get("evidence_page"),
                member_id=values["member_id"],
                source_drawing_id=source_drawing_id,
                source_document_id=source_document_id,
                source_drawing_revision=source_drawing_revision,
                decision_sequence=decision_sequence,
                supersedes_decision_id=supersedes_id,
                catalogue_binding=binding,
                decision_contract_version=DECISION_CONTRACT_VERSION_SCOPED,
                client=client,
            )
        except MemberDecisionRefused as refused:
            code = {
                "MEMBER_DECISION_REFUSED_DUPLICATE": REFUSED_DUPLICATE,
                "MEMBER_DECISION_REFUSED_UNKNOWN_SECTION": REFUSED_UNKNOWN_SECTION,
                "MEMBER_DECISION_REFUSED_UNKNOWN_DOCUMENT": REFUSED_DOCUMENT_NOT_OWNED,
                "MEMBER_DECISION_REFUSED_SUPERSESSION_DUPLICATE":
                    REFUSED_SUPERSESSION_DUPLICATE,
                "MEMBER_DECISION_REFUSED_SUPERSESSION_NOT_GOVERNING":
                    REFUSED_SUPERSESSION_NOT_GOVERNING,
                "MEMBER_DECISION_REFUSED_SUPERSESSION_CROSS_MEMBER":
                    REFUSED_SUPERSESSION_CROSS_MEMBER,
                "MEMBER_DECISION_REFUSED_SUPERSESSION_CYCLE":
                    REFUSED_SUPERSESSION_CYCLE,
                # M66G2's database-side scope guard. The route validates these facts before
                # writing, so reaching one means the persisted rows changed under the
                # request; it is still a refusal of the request's scope, not an unknown
                # failure, and it is reported in the same codomain.
                "MEMBER_DECISION_REFUSED_SCOPE_MEMBER_UNKNOWN":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_PROJECT_MISMATCH":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_MARK_MISMATCH":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_TOKEN_MISMATCH":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_DRAWING_UNKNOWN":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_DRAWING_SET_UNKNOWN":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_PROJECT_UNKNOWN":
                    INPUT_REFUSED_INVALID_FIELD,
                "MEMBER_DECISION_REFUSED_SCOPE_DOCUMENT_UNKNOWN":
                    INPUT_REFUSED_INVALID_FIELD,
            }.get(refused.code, refused.code)
            raise MemberIdentityRefused(code, refused.detail) from refused
    finally:
        # Release, and never let a release failure replace the outcome that is travelling.
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
