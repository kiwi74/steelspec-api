"""MILESTONE 7L-T — recording a human FABRICATION MARK IDENTITY decision.

One authenticated, project-authorized write: it records a reviewer's own answer to "are these
captured spellings ONE fabrication mark, and if so which spelling is it?". It merges nothing
itself, rewrites no capture, resolves no section, and decides no gate — the schedule composer
applies the record only when it is approved, exactly as it always decided.

THE ORDER IS THE SAFETY PROPERTY, and it is J63E1's own: shape rules first, so a contradictory
decision cannot be built; then liveness (the project's review claim); then staleness (the revision
the decision was made against); then the facts it cites — every candidate spelling must be a mark
this project actually has, and any evidence document must be the project's own; and only then the
one insert, whose own constraints have the last word.

WHY THE CANDIDATES ARE CHECKED AGAINST THE PROJECT'S MARKS. An identity decision is a choice
between spellings that were CAPTURED. A spelling the project never recorded is not a collision
that exists, and recording a decision about it would create a mark rather than settle one.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.member_mark_identities import validate_identity_decision
from app.engineering_data.member_mark_identity_decision_repository import (
    MEMBER_MARK_IDENTITY_REFUSED_DUPLICATE,
    MEMBER_MARK_IDENTITY_REFUSED_STORE_UNAVAILABLE,
    MEMBER_MARK_IDENTITY_REFUSED_UNKNOWN_DOCUMENT,
    MemberMarkIdentityRefused,
    record_member_mark_identity_decision,
)

__all__ = [
    "MarkIdentityRefused",
    "record_mark_identity",
    "parse_mark_identity_body",
    "INPUT_REFUSED_NOT_A_MAPPING",
    "INPUT_REFUSED_UNKNOWN_FIELD",
    "INPUT_REFUSED_SERVER_OWNED_FIELD",
    "INPUT_REFUSED_INVALID_FIELD",
    "INPUT_REFUSED_MISSING_FIELD",
    "REFUSED_MARKS_UNKNOWN",
    "REFUSED_DOCUMENT_NOT_OWNED",
    "REFUSED_STALE_REVISION",
    "REFUSED_DUPLICATE",
    "REFUSED_CLAIM",
    "REFUSED_STORE_UNAVAILABLE",
]

INPUT_REFUSED_NOT_A_MAPPING = "MARK_IDENTITY_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "MARK_IDENTITY_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "MARK_IDENTITY_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_INVALID_FIELD = "MARK_IDENTITY_INPUT_REFUSED_INVALID_FIELD"
#: A field the request must carry and does not. `expected_revision` is one of them: a decision
#: that does not say which revision it was made against cannot be judged stale, and defaulting it
#: to "the current one" would let a stale answer be applied as if it were current.
INPUT_REFUSED_MISSING_FIELD = "MARK_IDENTITY_INPUT_REFUSED_MISSING_FIELD"

#: What a request must carry. `canonical_mark`, `evidence_document_id` and `evidence_page` are
#: NOT here: whether they are required depends on `decision_kind`, which the shape validator
#: decides against the record's own rules.
REQUIRED_FIELDS = ("expected_revision", "candidate_marks", "decision_kind", "rationale")

REFUSED_MARKS_UNKNOWN = "MARK_IDENTITY_REFUSED_MARKS_UNKNOWN"
REFUSED_DOCUMENT_NOT_OWNED = "MARK_IDENTITY_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_STALE_REVISION = "MARK_IDENTITY_REFUSED_STALE_REVISION"
REFUSED_DUPLICATE = "MARK_IDENTITY_REFUSED_DUPLICATE"
REFUSED_CLAIM = "MARK_IDENTITY_REFUSED_CLAIM"
REFUSED_STORE_UNAVAILABLE = "MARK_IDENTITY_REFUSED_STORE_UNAVAILABLE"

#: What a client may say. Everything else — the project, the reviewer, the revision the decision
#: is recorded at, and the timestamp — is established server-side.
REQUEST_FIELDS = (
    "candidate_marks",
    "canonical_mark",
    "decision_kind",
    "rationale",
    "evidence_document_id",
    "evidence_page",
    "expected_revision",
)
#: Fields a client may NOT supply, because the server owns them. `reviewer` and `review_revision`
#: are here rather than merely undocumented: a caller who tries to name one is told.
SERVER_OWNED_FIELDS = ("project_id", "reviewer", "review_revision", "recorded_at", "id")


class MarkIdentityRefused(ValueError):
    """A mark identity decision this application refused, with its own code."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_mark_identity_body(body: Any) -> dict[str, Any]:
    """The request body as this route's own values, or a refusal. Reads nothing, writes nothing."""
    if not isinstance(body, Mapping):
        raise MarkIdentityRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body is {type(body).__name__} rather than an object",
        )
    owned = sorted(name for name in SERVER_OWNED_FIELDS if name in body)
    if owned:
        raise MarkIdentityRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request body names {owned}. The project comes from the URL, the reviewer from "
            "the access token, and the revision and timestamp from the store",
        )
    unknown = sorted(name for name in body if name not in REQUEST_FIELDS)
    if unknown:
        raise MarkIdentityRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"the request body carries {unknown}; a mark identity decision is "
            f"{list(REQUEST_FIELDS)}",
        )
    missing = sorted(name for name in REQUIRED_FIELDS if name not in body)
    if missing:
        raise MarkIdentityRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request body is missing {missing}. Every one of {list(REQUIRED_FIELDS)} is "
            "required: a decision that does not state the revision it was made against cannot "
            "be judged stale",
        )
    return dict(body)


def _default_store():
    from app.engineering_data import repository

    return repository


def _default_claims():
    # The claim store is J44's `app.production_review.project_review_claim`, the same module
    # every sibling decision route reaches. `app.engineering_data.project_review_claim_repository`
    # does not exist and never did, so this seam raised ImportError on every call that did not
    # inject its own — which is to say, on every production request to the route.
    from app.production_review import project_review_claim as claims

    return claims


def _default_head(project_id: str, *, client) -> int:
    from app.production_review_resolution import _review_store

    return _review_store().latest_recorded_revision(project_id, client=client) or 0


def record_mark_identity(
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
    """Record one mark identity decision, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline. The caller has already authenticated
    and authorized this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_mark_identity_body(body)

    # SHAPE FIRST, before any read or write: a contradictory decision cannot be built.
    try:
        validate_identity_decision(
            decision_kind=values.get("decision_kind"),
            rationale=values.get("rationale"),
            candidate_marks=values.get("candidate_marks"),
            canonical_mark=values.get("canonical_mark"),
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
        )
    except ValueError as invalid:
        raise MarkIdentityRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    record = decisions if decisions is not None else record_member_mark_identity_decision

    # CLAIM — liveness. A second reviewer working the project is refused, not interleaved.
    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise MarkIdentityRefused(
                REFUSED_CLAIM,
                "the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})",
            ) from refused
        raise

    try:
        # EXPECTED REVISION — J46's own check against J22's own rows, never a local counter.
        head = head_revision if head_revision is not None else _default_head(project_id,
                                                                            client=client)
        try:
            from app.production_review.project_workflow_resumption import (
                check_expected_revision,
            )

            check_expected_revision(values.get("expected_revision"), head_revision=head)
        except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise MarkIdentityRefused(
                    REFUSED_STALE_REVISION,
                    "the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})",
                ) from refused
            raise

        # EVERY CANDIDATE IS A MARK THE PROJECT HAS. An identity decision is a choice between
        # spellings that were CAPTURED; a spelling nobody recorded is not a collision, and
        # recording a decision about it would create a mark rather than settle one.
        marks = {row.get("mark") for row in store.member_rows_for_project(project_id)
                 if isinstance(row, Mapping)}
        unknown = sorted(set(values["candidate_marks"]) - marks)
        if unknown:
            raise MarkIdentityRefused(
                REFUSED_MARKS_UNKNOWN,
                f"{unknown} are not marks of project {project_id!r}; a mark identity decision "
                "settles spellings the project actually recorded, and never invents one.",
            )

        # DOCUMENT OWNED — evidence from another project is refused.
        if values.get("evidence_document_id"):
            documents = {row.get("id") for row in store.project_documents_for_project(project_id)
                         if isinstance(row, Mapping)}
            if values["evidence_document_id"] not in documents:
                raise MarkIdentityRefused(
                    REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {values['evidence_document_id']!r} is not a document of project "
                    f"{project_id!r}; evidence is only ever the project's own.",
                )

        # WRITE — one row. The database has the last word on the document FK, the check that the
        # canonical spelling is one of the candidates, uniqueness and append-only.
        try:
            return record(
                project_id,
                candidate_marks=values["candidate_marks"],
                canonical_mark=values.get("canonical_mark"),
                decision_kind=values["decision_kind"],
                rationale=values["rationale"],
                review_revision=head,
                reviewer=reviewer,
                evidence_document_id=values.get("evidence_document_id"),
                evidence_page=values.get("evidence_page"),
                client=client,
            )
        except MemberMarkIdentityRefused as refused:
            code = {
                MEMBER_MARK_IDENTITY_REFUSED_DUPLICATE: REFUSED_DUPLICATE,
                MEMBER_MARK_IDENTITY_REFUSED_UNKNOWN_DOCUMENT: REFUSED_DOCUMENT_NOT_OWNED,
                MEMBER_MARK_IDENTITY_REFUSED_STORE_UNAVAILABLE: REFUSED_STORE_UNAVAILABLE,
            }.get(refused.code, refused.code)
            raise MarkIdentityRefused(code, refused.detail) from refused
    finally:
        # Release, and never let a release failure replace the outcome that is travelling.
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
