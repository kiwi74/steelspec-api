"""STAGE 7L-U — recording a human ASSEMBLY MEMBERSHIP decision.

One authenticated, project-authorized write: it records a reviewer's own answer to "which assembly
does this mark belong to, by the source evidence?". It changes nothing itself, rewrites no
capture, resolves no section or mark identity, and decides no gate — the composer applies the
record only when it is approved.

THE ORDER IS THE SAFETY PROPERTY, and it is J63E1's own: shape rules first, so a contradictory
decision cannot be built; then liveness (the project's review claim); then staleness (the revision
the decision was made against); then the facts it cites — the mark must be a member this project
has, the CANDIDATE references must be the ones the recorded evidence actually states for it, and
any evidence document must be the project's own; and only then the one insert, whose own
constraints have the last word.

WHY THE CANDIDATES ARE CHECKED AGAINST THE EVIDENCE, and not merely against the approved value.
A decision resolves a disagreement that EXISTS. A caller who could write its own
`captured_references` could invent a disagreement, approve one side of it, and have the schedule
report a membership no source ever contested. So the candidates must equal what the recorded
evidence states for that mark, and a mismatch is refused rather than reconciled.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.assembly_membership import stated_references
from app.cad_engine.member_assembly_membership_decisions import validate_membership_decision
from app.engineering_data.member_assembly_membership_decision_repository import (
    MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE,
    MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE,
    MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT,
    MemberAssemblyMembershipRefused,
    record_member_assembly_membership_decision,
)

__all__ = [
    "MembershipRefused",
    "record_assembly_membership",
    "parse_membership_body",
    "INPUT_REFUSED_NOT_A_MAPPING",
    "INPUT_REFUSED_UNKNOWN_FIELD",
    "INPUT_REFUSED_SERVER_OWNED_FIELD",
    "INPUT_REFUSED_INVALID_FIELD",
    "INPUT_REFUSED_MISSING_FIELD",
    "REFUSED_MEMBER_UNKNOWN",
    "REFERENCES_NOT_STATED",
    "REFUSED_EVIDENCE_UNAVAILABLE",
    "REFUSED_DOCUMENT_NOT_OWNED",
    "REFUSED_STALE_REVISION",
    "REFUSED_DUPLICATE",
    "REFUSED_CLAIM",
    "REFUSED_STORE_UNAVAILABLE",
]

INPUT_REFUSED_NOT_A_MAPPING = "ASSEMBLY_MEMBERSHIP_INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "ASSEMBLY_MEMBERSHIP_INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "ASSEMBLY_MEMBERSHIP_INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_INVALID_FIELD = "ASSEMBLY_MEMBERSHIP_INPUT_REFUSED_INVALID_FIELD"
#: A field the request must carry and does not. `expected_revision` is one of them: a decision
#: that does not say which revision it was made against cannot be judged stale.
INPUT_REFUSED_MISSING_FIELD = "ASSEMBLY_MEMBERSHIP_INPUT_REFUSED_MISSING_FIELD"

#: What a request must carry. `approved_assembly_reference`, `evidence_document_id` and
#: `evidence_page` are NOT here: whether they are required depends on `decision_kind`, which the
#: shape validator decides against the record's own rules.
REQUIRED_FIELDS = ("expected_revision", "member_mark", "captured_references", "decision_kind",
                   "rationale")

REFUSED_MEMBER_UNKNOWN = "ASSEMBLY_MEMBERSHIP_REFUSED_MEMBER_UNKNOWN"
#: The candidates the caller states are NOT the ones the recorded evidence states.
REFERENCES_NOT_STATED = "ASSEMBLY_MEMBERSHIP_REFUSED_REFERENCES_NOT_STATED"
REFUSED_EVIDENCE_UNAVAILABLE = "ASSEMBLY_MEMBERSHIP_REFUSED_EVIDENCE_UNAVAILABLE"
REFUSED_DOCUMENT_NOT_OWNED = "ASSEMBLY_MEMBERSHIP_REFUSED_DOCUMENT_NOT_OWNED"
REFUSED_STALE_REVISION = "ASSEMBLY_MEMBERSHIP_REFUSED_STALE_REVISION"
REFUSED_DUPLICATE = "ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE"
REFUSED_CLAIM = "ASSEMBLY_MEMBERSHIP_REFUSED_CLAIM"
REFUSED_STORE_UNAVAILABLE = "ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE"

#: What a client may say. Everything else is established server-side.
REQUEST_FIELDS = (
    "member_mark",
    "captured_references",
    "approved_assembly_reference",
    "decision_kind",
    "rationale",
    "evidence_document_id",
    "evidence_page",
    "expected_revision",
)
SERVER_OWNED_FIELDS = ("project_id", "reviewer", "review_revision", "recorded_at", "id")


class MembershipRefused(ValueError):
    """An assembly membership decision this application refused, with its own code."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_membership_body(body: Any) -> dict[str, Any]:
    """The request body as this route's own values, or a refusal. Reads nothing, writes nothing."""
    if not isinstance(body, Mapping):
        raise MembershipRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body is {type(body).__name__} rather than an object")
    owned = sorted(name for name in SERVER_OWNED_FIELDS if name in body)
    if owned:
        raise MembershipRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request body names {owned}. The project comes from the URL, the reviewer from "
            "the access token, and the revision and timestamp from the store")
    unknown = sorted(name for name in body if name not in REQUEST_FIELDS)
    if unknown:
        raise MembershipRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"the request body carries {unknown}; an assembly membership decision is "
            f"{list(REQUEST_FIELDS)}")
    missing = sorted(name for name in REQUIRED_FIELDS if name not in body)
    if missing:
        raise MembershipRefused(
            INPUT_REFUSED_MISSING_FIELD,
            f"the request body is missing {missing}. Every one of {list(REQUIRED_FIELDS)} is "
            "required: a decision that does not state the revision it was made against cannot "
            "be judged stale")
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


def _default_stated_references(project_id: str, mark: str, store) -> tuple[str, ...]:
    """The assembly references the project's RECORDED evidence states for `mark`.

    Read through the same project-wide composition the assembly schedule reads (7L-Q), so a
    decision is checked against exactly the evidence the schedule will be composed from — a second
    reader could only ever disagree with it.
    """
    from app.production_assembly_schedule import (
        AssemblyEvidenceUnavailable,
        recorded_pages_for_project,
    )

    try:
        pages = recorded_pages_for_project(project_id, repository=store)
    except AssemblyEvidenceUnavailable as unavailable:
        raise MembershipRefused(
            REFUSED_EVIDENCE_UNAVAILABLE,
            f"this project's recorded evidence could not be read ({unavailable.code}: "
            f"{unavailable.detail}); a membership decision is checked against the evidence and "
            "none could be obtained",
        ) from unavailable
    return stated_references(mark, pages)


def record_assembly_membership(
    project_id: str,
    *,
    reviewer: str,
    body: Any,
    store=None,
    claims=None,
    decisions=None,
    stated_references_for=None,
    client=None,
    head_revision: int | None = None,
) -> Mapping[str, Any]:
    """Record one assembly membership decision, or refuse it, stating why.

    Every seam is injectable so the whole path runs offline. The caller has already authenticated
    and authorized this project; this function writes only against it.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty str (the authenticated identity).")

    values = parse_membership_body(body)

    # SHAPE FIRST, before any read or write: a contradictory decision cannot be built.
    try:
        validate_membership_decision(
            decision_kind=values.get("decision_kind"),
            rationale=values.get("rationale"),
            member_mark=values.get("member_mark"),
            captured_references=values.get("captured_references"),
            approved_assembly_reference=values.get("approved_assembly_reference"),
            evidence_document_id=values.get("evidence_document_id"),
            evidence_page=values.get("evidence_page"),
        )
    except ValueError as invalid:
        raise MembershipRefused(INPUT_REFUSED_INVALID_FIELD, str(invalid)) from invalid

    store = store if store is not None else _default_store()
    claims = claims if claims is not None else _default_claims()
    record = decisions if decisions is not None else record_member_assembly_membership_decision
    stated_for = stated_references_for if stated_references_for is not None else \
        _default_stated_references

    try:
        claim = claims.acquire_project_review_claim(project_id, reviewer, client=client)
    except Exception as refused:  # noqa: BLE001 — only a claim refusal is translated
        if getattr(refused, "code", "").startswith("CLAIM_REFUSED_"):
            raise MembershipRefused(
                REFUSED_CLAIM,
                "the project's review claim is not available to this reviewer "
                f"({getattr(refused, 'code', '')}: {refused})") from refused
        raise

    try:
        head = head_revision if head_revision is not None else _default_head(project_id,
                                                                            client=client)
        try:
            from app.production_review.project_workflow_resumption import (
                check_expected_revision,
            )

            check_expected_revision(values.get("expected_revision"), head_revision=head)
        except Exception as refused:  # noqa: BLE001 — only the revision refusal is translated
            if getattr(refused, "code", "").startswith("RESUMPTION_EXPECTED_REVISION_"):
                raise MembershipRefused(
                    REFUSED_STALE_REVISION,
                    "the decision was made against a revision the project is not at "
                    f"({getattr(refused, 'code', '')}: {refused})") from refused
            raise

        # THE MARK IS A MEMBER THIS PROJECT HAS.
        marks = {row.get("mark") for row in store.member_rows_for_project(project_id)
                 if isinstance(row, Mapping)}
        if values["member_mark"] not in marks:
            raise MembershipRefused(
                REFUSED_MEMBER_UNKNOWN,
                f"member {values['member_mark']!r} is not a member of project {project_id!r}; a "
                "decision addresses a member the project actually has.")

        # THE CANDIDATES ARE THE ONES THE EVIDENCE STATES. A decision resolves a disagreement that
        # exists; a caller that could name its own candidates could invent one and then approve a
        # side of it, and the schedule would report a membership no source ever contested.
        stated = tuple(stated_for(project_id, values["member_mark"], store))
        claimed = tuple(values["captured_references"])

        # A DUPLICATE is refused before anything is compared, because a submitted list is what
        # the human stated: sending one reference twice is a malformed claim, not an ordering.
        repeated = sorted({r for r in claimed if claimed.count(r) > 1})
        if repeated:
            raise MembershipRefused(
                REFERENCES_NOT_STATED,
                f"the decision names {repeated} more than once. Each captured reference is "
                "stated once: a duplicate is a malformed claim rather than an ordering, and it "
                "is refused rather than collapsed.")

        # THE SAME DISTINCT REFERENCES, in ANY ORDER. The order the recorded evidence yields is
        # the accumulation's, not a finding, and it is not something a caller can be expected to
        # reproduce — so the comparison is over the SET. Nothing else is relaxed: a missing
        # reference and an extra one are both still refused, and the refusal names which.
        if set(claimed) != set(stated):
            missing = sorted(set(stated) - set(claimed))
            extra = sorted(set(claimed) - set(stated))
            raise MembershipRefused(
                REFERENCES_NOT_STATED,
                f"the decision names candidates {sorted(claimed)}, but this project's recorded "
                f"evidence states {sorted(stated)} for {values['member_mark']!r} — "
                f"missing {missing or 'none'}, not stated by the evidence {extra or 'none'}. A "
                "decision settles a disagreement the evidence records, and never one it does "
                "not.")

        # DOCUMENT OWNED — evidence from another project is refused.
        if values.get("evidence_document_id"):
            documents = {row.get("id") for row in store.project_documents_for_project(project_id)
                         if isinstance(row, Mapping)}
            if values["evidence_document_id"] not in documents:
                raise MembershipRefused(
                    REFUSED_DOCUMENT_NOT_OWNED,
                    f"document {values['evidence_document_id']!r} is not a document of project "
                    f"{project_id!r}; evidence is only ever the project's own.")

        try:
            return record(
                project_id,
                member_mark=values["member_mark"],
                captured_references=values["captured_references"],
                approved_assembly_reference=values.get("approved_assembly_reference"),
                decision_kind=values["decision_kind"],
                rationale=values["rationale"],
                review_revision=head,
                reviewer=reviewer,
                evidence_document_id=values.get("evidence_document_id"),
                evidence_page=values.get("evidence_page"),
                client=client,
            )
        except MemberAssemblyMembershipRefused as refused:
            code = {
                MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_DUPLICATE: REFUSED_DUPLICATE,
                MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_UNKNOWN_DOCUMENT: REFUSED_DOCUMENT_NOT_OWNED,
                MEMBER_ASSEMBLY_MEMBERSHIP_REFUSED_STORE_UNAVAILABLE: REFUSED_STORE_UNAVAILABLE,
            }.get(refused.code, refused.code)
            raise MembershipRefused(code, refused.detail) from refused
    finally:
        try:
            claims.release_project_review_claim(project_id, claim.claim_token, client=client)
        except Exception:  # noqa: BLE001 — a released or lost claim is already the truth
            pass
