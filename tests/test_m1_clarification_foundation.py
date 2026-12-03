"""M1.0 focused tests — internal production clarification foundation.

No database, Supabase, network or production service is reached. The service uses the
in-memory repository and a deterministic clock/token factory where needed.
"""
from __future__ import annotations

import concurrent.futures
import datetime as _datetime
import hashlib
import inspect
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.production_clarification_workflow import (
    AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
    REVIEW_INSUFFICIENT,
    REVIEW_OUTCOMES,
    REVIEW_SUFFICIENT,
    STATUS_FABRICATOR_REVIEWED,
    ClarificationWorkflowRefused,
    ClarificationWorkflowService,
    InMemoryClarificationRepository,
    build_internal_service,
    workflow_enabled,
)
from app.production_clarification_workflow.domain import (
    CLARIFICATION_ALREADY_ANSWERED,
    EVIDENCE_CROP_SHA_MISMATCH,
    EVIDENCE_DOCUMENT_PROJECT_MISMATCH,
    EVIDENCE_DRAWING_DOCUMENT_MISMATCH,
    EVIDENCE_DRAWING_IDENTITY_UNVERIFIED,
    EVIDENCE_PAGE_INVALID,
    EVIDENCE_SOURCE_SHA_MISMATCH,
    EVIDENCE_SOURCE_SHA_MISSING,
)
from app.production_clarification_workflow.evidence import (
    LiveEvidenceAuthority,
)
from app.production_clarification_workflow.feature_flag import ENV_VAR
from app.production_clarification_workflow.repository import (
    SupabaseClarificationRepository,
    _clarification_from_row,
    _clarification_row,
    _decision_from_row,
    _decision_row,
    _evidence_from_row,
    _evidence_row,
)
from app.visual_clarification.domain import (
    APPROVAL_NOT_AN_APPROVAL,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_REFERRAL,
    FABRICATION_AUTHORITY_NONE,
    IDENTITY_LOCAL_OWNER,
    IDENTITY_UNVERIFIED_LINK,
    RESPONSE_CONFIRM,
    RESPONSE_NEED_FURTHER_INFORMATION,
    RESPONSE_NOT_SURE,
    RESPONSE_SELECT_ALTERNATIVE,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    ROLE_DESIGNER,
    ROLE_PROJECT_OWNER,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    ResponseOption,
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
OWNER = "owner-1"


class Clock:
    def __init__(self) -> None:
        self.now = _datetime.datetime(2026, 11, 5, 12, 0, tzinfo=_datetime.timezone.utc)

    def __call__(self) -> _datetime.datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += _datetime.timedelta(**kwargs)


class Tokens:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"test-token-{self.n:04d}-" + "x" * 32


def engineer_options() -> tuple[ResponseOption, ...]:
    return (
        ResponseOption(
            option_id="041-IS-C1",
            label="041 is C1",
            response_kind=RESPONSE_CONFIRM,
            description="The respondent states that 041 is C1; the drawings do not.",
            authority_state=AUTHORITY_ENGINEER_CONFIRMATION,
        ),
        ResponseOption(
            option_id="043-IS-C1",
            label="043 is C1",
            response_kind=RESPONSE_CONFIRM,
            description="The respondent states that 043 is C1; the drawings do not.",
            authority_state=AUTHORITY_ENGINEER_CONFIRMATION,
        ),
        ResponseOption(
            option_id="NOT-DETERMINABLE",
            label="Not determinable from the drawings",
            response_kind=RESPONSE_NOT_SURE,
            description="The respondent cannot confirm the identity from these sources.",
            authority_state=AUTHORITY_REFERRAL,
            requires_engineer_referral=True,
            is_not_sure=True,
            refers_to_role=ROLE_ENGINEER,
        ),
        ResponseOption(
            option_id="NEED-FURTHER-INFORMATION",
            label="Need further information",
            response_kind=RESPONSE_NEED_FURTHER_INFORMATION,
            description="The respondent needs more evidence.",
            authority_state=AUTHORITY_REFERRAL,
            requires_free_text=True,
        ),
    )


def fabricator_options() -> tuple[ResponseOption, ...]:
    return (
        ResponseOption(
            option_id="SEPARATE-MEMBERS",
            label="Separate members",
            response_kind=RESPONSE_SELECT_ALTERNATIVE,
            description="Shop interpretation of the physical arrangement.",
            authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
        ),
        ResponseOption(
            option_id="NOT-SURE",
            label="Not sure",
            response_kind=RESPONSE_NOT_SURE,
            description="No fabricator interpretation.",
            authority_state=AUTHORITY_REFERRAL,
            is_not_sure=True,
            requires_engineer_referral=True,
            refers_to_role=ROLE_ENGINEER,
        ),
    )


class PermissiveEvidenceAuthority:
    """Test double for the existing service tests; records what it was asked to verify."""

    def __init__(self) -> None:
        self.calls = []

    def verify(self, **kwargs) -> None:
        self.calls.append(kwargs)


def make_service(
    *, enabled: bool = True, default_tokens: bool = False,
    evidence_authority=None,
):
    clock = Clock()
    repo = InMemoryClarificationRepository()
    service = ClarificationWorkflowService(
        repo,
        enabled=enabled,
        clock=clock,
        token_factory=None if default_tokens else Tokens(),
        evidence_authority=(
            evidence_authority
            if evidence_authority is not None
            else PermissiveEvidenceAuthority()
        ),
    )
    return service, repo, clock


def create_question(service, *, engineer: bool = True):
    return service.create_clarification(
        project_id="sarsfield-project",
        subject_key="sarsfield:041-043:C1-identity",
        category=(
            "CATEGORY_3_ENGINEER_OR_DESIGNER_CLARIFICATION" if engineer
            else "CATEGORY_2_FABRICATOR_CAN_ASSIST"
        ),
        component="041/043",
        title="Is 041/043 the structural C1 column?",
        question=(
            "The drawings do not state that 041 or 043 is C1. Please clarify whether "
            "either fabrication mark corresponds to structural column type C1."),
        why=(
            "Section similarity, geometry and location do not establish identity. An "
            "authorised design response is required."),
        interpretation="041/043 are separate 89x6 SHS columns at the A006 beam ends.",
        information_needed="A design-authority confirmation, not a shop interpretation.",
        downstream_impact="Clarification record only; no fabrication release.",
        intended_role=ROLE_ENGINEER if engineer else ROLE_FABRICATOR,
        allowed_roles=(ROLE_ENGINEER,) if engineer else (ROLE_FABRICATOR,),
        options=engineer_options() if engineer else fabricator_options(),
        source_id="a006-design-structural-38958",
        source_sha256=SHA_A,
        revision="2",
        created_by=OWNER,
    )


def bind_evidence(service, clarification_id: str):
    return service.bind_evidence(
        clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        caption="GA1000 3-D view: 041 and 043 are separate columns at the A006 beam ends.",
        role="SOURCE_DRAWING",
        document_id="doc-ga1000",
        source_sha256=SHA_A,
        drawing_id="drawing-ga1000",
        drawing_number="GA1000",
        page_number=1,
        revision="2",
        view_reference="3-D VIEW",
        region=(0.1, 0.2, 0.3, 0.4),
        crop_sha256=SHA_B,
        provenance="LIVE_SOURCE_DOCUMENT",
        scope_limitation="No C1 or Detail 30 cross-reference is printed on this sheet.",
    )


def send_engineer_link(service, clarification_id: str):
    return service.send_clarification(
        clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        recipient_name="External Engineer",
        recipient_email="engineer@example.com",
        role=ROLE_ENGINEER,
    )


# ---------------------------------------------------------------------------
# Authority and lifecycle
# ---------------------------------------------------------------------------
def test_authority_distinctions_are_preserved():
    assert AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED != AUTHORITY_ENGINEER_CONFIRMATION
    assert AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED != AUTHORITY_ENGINEER_APPROVAL
    assert AUTHORITY_ENGINEER_APPROVAL not in (
        AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
        AUTHORITY_FABRICATOR_INTERPRETATION,
    )
    assert REVIEW_SUFFICIENT in REVIEW_OUTCOMES
    assert REVIEW_INSUFFICIENT in REVIEW_OUTCOMES


def test_create_is_draft_without_approval_or_release():
    service, _, _ = make_service()
    record = create_question(service)
    assert record.status == STATUS_DRAFT
    assert record.version == 1
    assert record.fabrication_impact == "NOT_RELEASED"
    assert not hasattr(record, "fabrication_ready")
    assert not hasattr(record, "engineering_approval")


def test_external_response_is_unverified_and_never_engineer_confirmation():
    service, repo, _ = make_service()
    record = create_question(service)
    bind_evidence(service, record.clarification_id)
    issued = send_engineer_link(service, record.clarification_id)

    result = service.record_external_response(
        issued.token,
        respondent_name="External Engineer",
        option_id="041-IS-C1",
    )

    decision = result.decision
    assert decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert decision.authority_state != AUTHORITY_ENGINEER_CONFIRMATION
    assert decision.identity_status == IDENTITY_UNVERIFIED_LINK
    assert decision.respondent_role == ROLE_ENGINEER
    assert decision.respondent_identity == "External Engineer"
    assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert decision.fabrication_authority == FABRICATION_AUTHORITY_NONE
    assert result.clarification.status == STATUS_RESPONSE_RECEIVED
    assert result.share_link.used_at is not None
    assert result.share_link.response_decision_id == decision.decision_id
    assert repo.get_share_link(issued.link.token_id).used_at is not None
    assert repo.get_share_link(issued.link.token_id).response_decision_id == decision.decision_id


def test_fabricator_owner_cannot_answer_an_engineering_question():
    service, _, _ = make_service()
    record = create_question(service)
    send_engineer_link(service, record.clarification_id)

    with pytest.raises(ClarificationWorkflowRefused) as refused:
        service.record_owner_fabricator_response(
            record.clarification_id,
            actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER,
            option_id="041-IS-C1",
        )

    assert refused.value.code == "OWNER_CANNOT_ANSWER_ENGINEERING"


def test_external_response_has_no_role_or_authority_parameter():
    service, _, _ = make_service()
    parameters = inspect.signature(service.record_external_response).parameters
    assert "role" not in parameters
    assert "authority_state" not in parameters
    assert "identity_status" not in parameters
    assert "approval_status" not in parameters

    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    with pytest.raises(TypeError):
        service.record_external_response(
            issued.token, respondent_name="External Engineer",
            option_id="041-IS-C1", role=ROLE_ENGINEER,
        )


def test_send_role_must_be_allowed():
    service, _, _ = make_service()
    record = create_question(service)
    with pytest.raises(ClarificationWorkflowRefused) as refused:
        service.send_clarification(
            record.clarification_id,
            actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER,
            recipient_name="Fabricator",
            recipient_email="fabricator@example.com",
            role=ROLE_FABRICATOR,
        )
    assert refused.value.code == "ROLE_NOT_PERMITTED"


def test_owner_fabricator_response_is_fabricator_interpretation():
    service, _, _ = make_service()
    record = create_question(service, engineer=False)
    issued = service.send_clarification(
        record.clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        recipient_name="External Fabricator",
        recipient_email="fabricator@example.com",
        role=ROLE_FABRICATOR,
    )
    result = service.record_owner_fabricator_response(
        record.clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        option_id="SEPARATE-MEMBERS",
    )
    assert issued.token  # link was issued; the owner answer is a separate path
    assert result.decision.authority_state == AUTHORITY_FABRICATOR_INTERPRETATION
    assert result.decision.identity_status == IDENTITY_LOCAL_OWNER
    assert result.decision.respondent_role == ROLE_FABRICATOR
    assert result.decision.authority_state != AUTHORITY_ENGINEER_CONFIRMATION


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------
def test_token_is_hash_only_and_random():
    service, repo, _ = make_service(default_tokens=True)
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    link = repo.get_share_link(issued.link.token_id)

    assert isinstance(issued.token, str) and len(issued.token) >= 32
    assert link.token_hash == hashlib.sha256(issued.token.encode()).hexdigest()
    assert issued.token != link.token_hash
    assert issued.token not in str(link.to_dict())
    assert not hasattr(link, "token")


def test_default_expiry_is_fourteen_days():
    service, repo, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    link = repo.get_share_link(issued.link.token_id)
    created = _datetime.datetime.fromisoformat(link.created_at)
    expires = _datetime.datetime.fromisoformat(link.expires_at)
    # Chad, 4 Dec 2026: engineer links last 14 days (was 7).
    assert expires - created == _datetime.timedelta(days=14)


def test_expiry_revocation_and_single_submission():
    service, repo, clock = make_service()

    # one submission only
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    with pytest.raises(ClarificationWorkflowRefused) as used:
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    assert used.value.code == "SHARE_LINK_USED"

    # expiry
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    clock.advance(days=15)
    with pytest.raises(ClarificationWorkflowRefused) as expired:
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    assert expired.value.code == "SHARE_LINK_EXPIRED"

    # revocation
    clock = Clock()
    service = ClarificationWorkflowService(repo, enabled=True, clock=clock)
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    service.revoke_share_link(
        issued.link.token_id, actor_role=ROLE_PROJECT_OWNER, actor_identity=OWNER)
    with pytest.raises(ClarificationWorkflowRefused) as revoked:
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    assert revoked.value.code == "SHARE_LINK_REVOKED"


def test_atomic_response_failure_leaves_no_partial_state():
    class FailingAtomicRepository(InMemoryClarificationRepository):
        def __init__(self):
            super().__init__()
            self.fail_once = True

        def record_response_atomic(self, **kwargs):
            if self.fail_once:
                self.fail_once = False
                raise RuntimeError("simulated transaction failure")
            return super().record_response_atomic(**kwargs)

    repo = FailingAtomicRepository()
    service = ClarificationWorkflowService(
        repo, enabled=True, clock=Clock(), token_factory=Tokens(),
        evidence_authority=PermissiveEvidenceAuthority())
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)

    with pytest.raises(RuntimeError):
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="041-IS-C1")

    link = repo.get_share_link(issued.link.token_id)
    assert link.used_at is None
    assert link.response_decision_id is None
    assert repo.list_decisions(record.clarification_id) == ()
    assert repo.get_clarification(record.clarification_id).status == "SENT"

    # A retried atomic operation can succeed exactly once.
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    assert result.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert len(repo.list_decisions(record.clarification_id)) == 1


def test_receipt_remains_viewable_after_one_submission():
    service, _, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    receipt = service.get_receipt(issued.token)
    assert receipt.decision.decision_id == result.decision.decision_id
    assert receipt.share_link.used_at is not None
    assert receipt.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    with pytest.raises(ClarificationWorkflowRefused) as used:
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    assert used.value.code == "SHARE_LINK_USED"


def test_recipient_and_respondent_names_are_required():
    service, _, _ = make_service()
    record = create_question(service)
    with pytest.raises(ClarificationWorkflowRefused) as name:
        service.send_clarification(
            record.clarification_id,
            actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER,
            recipient_name="",
            recipient_email="engineer@example.com",
            role=ROLE_ENGINEER,
        )
    assert name.value.code == "RECIPIENT_NAME_REQUIRED"
    with pytest.raises(ClarificationWorkflowRefused) as email:
        service.send_clarification(
            record.clarification_id,
            actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER,
            recipient_name="External Engineer",
            recipient_email=" ",
            role=ROLE_ENGINEER,
        )
    assert email.value.code == "RECIPIENT_EMAIL_REQUIRED"

    issued = send_engineer_link(service, record.clarification_id)
    with pytest.raises(ClarificationWorkflowRefused) as respondent:
        service.record_external_response(
            issued.token, respondent_name=" ", option_id="041-IS-C1")
    assert respondent.value.code == "RESPONDENT_NAME_REQUIRED"


# ---------------------------------------------------------------------------
# Append-only and evidence
# ---------------------------------------------------------------------------
def test_append_only_records_have_no_mutation_method():
    _, repo, _ = make_service()
    for name in (
        "update_decision", "delete_decision", "update_event", "delete_event",
        "update_review", "delete_review", "update_evidence", "delete_evidence",
    ):
        assert not hasattr(repo, name), name


def test_controlled_update_version_and_evidence_immutability():
    service, repo, _ = make_service()
    record = create_question(service)
    with pytest.raises(ClarificationWorkflowRefused) as conflict:
        repo.update_clarification(
            record.clarification_id,
            expected_version=999,
            status=STATUS_SENT,
            updated_at="2026-11-05T12:00:00+00:00",
            current_decision_id=None,
            current_review_id=None,
            closed_at=None,
            conflict_status="NONE",
        )
    assert conflict.value.code == "VERSION_CONFLICT"

    send_engineer_link(service, record.clarification_id)
    with pytest.raises(ClarificationWorkflowRefused) as immutable:
        bind_evidence(service, record.clarification_id)
    assert immutable.value.code == "EVIDENCE_IMMUTABLE_AFTER_SEND"


def test_evidence_requires_verified_source_identity():
    service, repo, _ = make_service()
    record = create_question(service)
    stored = bind_evidence(service, record.clarification_id)
    assert stored.source_sha256 == SHA_A
    assert stored.crop_sha256 == SHA_B
    assert stored.region == (0.1, 0.2, 0.3, 0.4)
    assert repo.list_evidence(record.clarification_id) == (stored,)

    with pytest.raises(ClarificationWorkflowRefused) as source:
        service.bind_evidence(
            record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER, caption="x", role="SOURCE_DRAWING",
            document_id="doc", source_sha256="not-a-sha", drawing_id=None,
            drawing_number="GA1000", page_number=1, revision="2",
            view_reference=None, region=None, crop_sha256=SHA_B,
            provenance="LIVE_SOURCE_DOCUMENT", scope_limitation=None,
        )
    assert source.value.code == "INVALID_SOURCE_SHA"

    with pytest.raises(ClarificationWorkflowRefused) as region:
        service.bind_evidence(
            record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER, caption="x", role="SOURCE_DRAWING",
            document_id="doc", source_sha256=SHA_A, drawing_id=None,
            drawing_number="GA1000", page_number=1, revision="2",
            view_reference=None, region=(0.5, 0.5, 0.5, 0.5),
            crop_sha256=SHA_B, provenance="LIVE_SOURCE_DOCUMENT",
            scope_limitation=None,
        )
    assert region.value.code == "INVALID_REGION"


def _authority(
    *, document_project="sarsfield-project", document_sha=SHA_A,
    document_pages=1, drawing_project="sarsfield-project",
    drawing_document="doc-ga1000", drawing_pages=1,
    drawing_number="GA1000", revision="2", crop_bytes=b"rendered-crop",
):
    document = {
        "id": "doc-ga1000", "project_id": document_project,
        "storage_path": "uploads/ga1000.pdf", "page_count": document_pages,
        "content_sha256": document_sha, "revision_label": revision,
    }
    drawing = {
        "id": "drawing-ga1000", "project_id": drawing_project,
        "document_id": drawing_document, "page_count": drawing_pages,
    }
    identity = {"drawing_number": drawing_number, "revision": revision}
    return LiveEvidenceAuthority(
        document_reader=lambda _project, _document: document,
        drawing_reader=lambda _drawing: drawing,
        page_identity_reader=lambda _drawing, _page: identity,
        source_reader=lambda _path: b"%PDF-1.4 fake source",
        renderer=lambda _path, _page, _region: crop_bytes,
    )


def test_live_evidence_authority_accepts_matching_source_identity():
    authority = _authority()
    authority.verify(
        project_id="sarsfield-project", document_id="doc-ga1000",
        source_sha256=SHA_A, drawing_id="drawing-ga1000",
        drawing_number="GA1000", page_number=1, revision="2",
        region=(0.0, 0.0, 1.0, 1.0),
        crop_sha256=hashlib.sha256(b"rendered-crop").hexdigest(),
    )


@pytest.mark.parametrize(
    "authority,code,page",
    [
        (_authority(document_project="other-project"),
         EVIDENCE_DOCUMENT_PROJECT_MISMATCH, 1),
        (_authority(document_sha="b" * 64), EVIDENCE_SOURCE_SHA_MISMATCH, 1),
        (_authority(document_sha=None), EVIDENCE_SOURCE_SHA_MISSING, 1),
        (_authority(drawing_document="other-document"),
         EVIDENCE_DRAWING_DOCUMENT_MISMATCH, 1),
        (_authority(document_pages=1), EVIDENCE_PAGE_INVALID, 2),
        (_authority(drawing_number="FABS-041"),
         EVIDENCE_DRAWING_IDENTITY_UNVERIFIED, 1),
    ],
)
def test_live_evidence_authority_refuses_mismatched_identity(authority, code, page):
    with pytest.raises(ClarificationWorkflowRefused) as refused:
        authority.verify(
            project_id="sarsfield-project", document_id="doc-ga1000",
            source_sha256=SHA_A, drawing_id="drawing-ga1000",
            drawing_number="GA1000", page_number=page, revision="2",
            region=(0.0, 0.0, 1.0, 1.0),
            crop_sha256=hashlib.sha256(b"rendered-crop").hexdigest(),
        )
    assert refused.value.code == code


def test_live_evidence_authority_refuses_unverified_crop():
    authority = _authority()
    with pytest.raises(ClarificationWorkflowRefused) as refused:
        authority.verify(
            project_id="sarsfield-project", document_id="doc-ga1000",
            source_sha256=SHA_A, drawing_id="drawing-ga1000",
            drawing_number="GA1000", page_number=1, revision="2",
            region=(0.0, 0.0, 1.0, 1.0),
            crop_sha256="f" * 64,
        )
    assert refused.value.code == EVIDENCE_CROP_SHA_MISMATCH


def test_bind_evidence_refuses_unverified_source_and_stores_nothing():
    authority = _authority(document_project="other-project")
    service, repo, _ = make_service(evidence_authority=authority)
    record = create_question(service)
    with pytest.raises(ClarificationWorkflowRefused) as refused:
        bind_evidence(service, record.clarification_id)
    assert refused.value.code == EVIDENCE_DOCUMENT_PROJECT_MISMATCH
    assert repo.list_evidence(record.clarification_id) == ()


def test_concurrent_owner_and_external_responses_produce_one_answer():
    service, repo, _ = make_service()
    record = create_question(service, engineer=False)
    issued = service.send_clarification(
        record.clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        recipient_name="External Fabricator",
        recipient_email="fabricator@example.com",
        role=ROLE_FABRICATOR,
    )
    barrier = threading.Barrier(2)

    def external():
        barrier.wait()
        try:
            return service.record_external_response(
                issued.token, respondent_name="External Fabricator",
                option_id="SEPARATE-MEMBERS")
        except Exception as error:  # noqa: BLE001 - the test records the refusal
            return error

    def owner():
        barrier.wait()
        try:
            return service.record_owner_fabricator_response(
                record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
                actor_identity=OWNER, option_id="SEPARATE-MEMBERS")
        except Exception as error:  # noqa: BLE001
            return error

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(external), pool.submit(owner)]
        outcomes = [future.result() for future in results]

    successes = [item for item in outcomes if not isinstance(item, Exception)]
    refusals = [item for item in outcomes if isinstance(item, Exception)]
    assert len(successes) == 1
    assert len(refusals) == 1
    assert isinstance(refusals[0], ClarificationWorkflowRefused)
    assert refusals[0].code == CLARIFICATION_ALREADY_ANSWERED
    assert len(repo.list_decisions(record.clarification_id)) == 1


def test_get_evidence_uses_the_actual_primary_key_column():
    service, repo, _ = make_service()
    record = create_question(service)
    evidence = bind_evidence(service, record.clarification_id)
    row = _evidence_row(evidence)
    filters = []

    class _Query:
        def select(self, *_args, **_kwargs):
            return self

        def eq(self, key, value):
            filters.append((key, value))
            return self

        def limit(self, _count):
            return self

        def execute(self):
            return SimpleNamespace(data=[row])

    class _Client:
        def table(self, _name):
            return _Query()

    from_repo = SupabaseClarificationRepository(client=_Client()).get_evidence(
        record.clarification_id, evidence.evidence_id)
    assert from_repo is not None
    assert from_repo.evidence_id == evidence.evidence_id
    assert ("id", evidence.evidence_id) in filters
    assert ("evidence_id", evidence.evidence_id) not in filters


def test_decision_evidence_snapshot_preserves_source_identity():
    service, _, _ = make_service()
    record = create_question(service)
    bind_evidence(service, record.clarification_id)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    snapshot = result.decision.evidence_snapshot
    assert snapshot
    assert snapshot[0]["document_id"] == "doc-ga1000"
    assert snapshot[0]["source_sha256"] == SHA_A
    assert snapshot[0]["drawing_number"] == "GA1000"
    assert snapshot[0]["page_number"] == 1
    assert snapshot[0]["revision"] == "2"
    assert snapshot[0]["crop_sha256"] == SHA_B


# ---------------------------------------------------------------------------
# Reviews, conflict, referral and closure
# ---------------------------------------------------------------------------
def test_sufficiency_review_is_distinct_from_engineering_approval():
    service, _, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")

    review = service.record_fabricator_review(
        record.clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
        outcome=REVIEW_SUFFICIENT,
        note="Fabricator will use this response for their process.",
    )
    assert review.outcome == REVIEW_SUFFICIENT
    assert review.decision_id == result.decision.decision_id
    updated = service.get_audit(
        record.clarification_id,
        actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER,
    )["clarification"]
    assert updated["status"] == STATUS_FABRICATOR_REVIEWED
    assert result.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert result.decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert result.decision.fabrication_authority == FABRICATION_AUTHORITY_NONE


def test_review_outcome_and_availability_are_refused():
    service, _, _ = make_service()
    record = create_question(service)
    with pytest.raises(ClarificationWorkflowRefused) as unavailable:
        service.record_fabricator_review(
            record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER, outcome=REVIEW_SUFFICIENT)
    assert unavailable.value.code == "REVIEW_NOT_AVAILABLE"

    issued = send_engineer_link(service, record.clarification_id)
    service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    with pytest.raises(ClarificationWorkflowRefused) as invalid:
        service.record_fabricator_review(
            record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
            actor_identity=OWNER, outcome="APPROVED")
    assert invalid.value.code == "REVIEW_OUTCOME_INVALID"


def test_conflict_is_preserved_for_review():
    service, _, _ = make_service()
    record = service.create_clarification(
        project_id="sarsfield-project",
        subject_key="sarsfield:conflict",
        category="CATEGORY_3_ENGINEER_OR_DESIGNER_CLARIFICATION",
        component="041",
        title="Conflict",
        question="Conflict question?",
        why="Conflicting option test.",
        interpretation="",
        information_needed="",
        downstream_impact="",
        intended_role=ROLE_ENGINEER,
        allowed_roles=(ROLE_ENGINEER,),
        options=(
            ResponseOption(
                option_id="CONFLICT",
                label="Conflicts with printed evidence",
                response_kind=RESPONSE_CONFIRM,
                description="A deliberately conflicting option.",
                authority_state=AUTHORITY_ENGINEER_CONFIRMATION,
                conflicts_with_evidence=("S401-D30",),
            ),
        ),
        source_id="source",
        source_sha256=SHA_A,
        revision="2",
        created_by=OWNER,
    )
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="CONFLICT")
    assert result.clarification.status == STATUS_REVIEW_REQUIRED
    assert result.decision.conflict_status == "PRINTED_EVIDENCE_DISAGREES"
    assert result.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert result.decision.approval_status == APPROVAL_NOT_AN_APPROVAL


def test_referral_routes_without_duplicate_decision():
    service, repo, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="NOT-DETERMINABLE")
    assert result.clarification.status == STATUS_ROUTED_TO_ENGINEER
    assert result.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert len(repo.list_decisions(record.clarification_id)) == 1
    with pytest.raises(ClarificationWorkflowRefused) as used:
        service.record_external_response(
            issued.token, respondent_name="External Engineer", option_id="NOT-DETERMINABLE")
    assert used.value.code == "SHARE_LINK_USED"


def test_explicit_close_preserves_history_and_no_approval():
    service, repo, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    closed = service.close_clarification(
        record.clarification_id, actor_role=ROLE_PROJECT_OWNER, actor_identity=OWNER)
    assert closed.status == STATUS_CLOSED
    assert closed.closed_at is not None
    assert len(repo.list_decisions(record.clarification_id)) == 1
    assert len(repo.list_events(record.clarification_id)) >= 3
    with pytest.raises(ClarificationWorkflowRefused):
        service.close_clarification(
            record.clarification_id, actor_role=ROLE_PROJECT_OWNER, actor_identity=OWNER)


# ---------------------------------------------------------------------------
# Audit and no release
# ---------------------------------------------------------------------------
def test_audit_is_complete_and_hides_token_hash():
    service, _, _ = make_service()
    record = create_question(service)
    bind_evidence(service, record.clarification_id)
    issued = send_engineer_link(service, record.clarification_id)
    service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    service.record_fabricator_review(
        record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER, outcome=REVIEW_SUFFICIENT, note="Sufficient to me.")

    audit = service.get_audit(
        record.clarification_id, actor_role=ROLE_PROJECT_OWNER, actor_identity=OWNER)
    assert audit["engineering_approval"] is False
    assert audit["fabrication_ready"] is False
    assert len(audit["decisions"]) == 1
    assert len(audit["reviews"]) == 1
    assert len(audit["events"]) >= 4
    assert audit["share_links"]
    assert "token_hash" not in audit["share_links"][0]
    assert issued.token not in str(audit)

    with pytest.raises(ClarificationWorkflowRefused) as actor:
        service.get_audit(
            record.clarification_id, actor_role=ROLE_ENGINEER,
            actor_identity="External Engineer")
    assert actor.value.code == "ACTOR_NOT_PERMITTED"


def test_no_fabrication_readiness_or_release_path():
    service, _, _ = make_service()
    record = create_question(service)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    audit = service.get_audit(
        record.clarification_id, actor_role=ROLE_PROJECT_OWNER, actor_identity=OWNER)

    assert audit["engineering_approval"] is False
    assert audit["fabrication_ready"] is False
    assert result.decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert result.decision.fabrication_authority == FABRICATION_AUTHORITY_NONE
    assert result.decision.authority_state != AUTHORITY_ENGINEER_APPROVAL
    assert "APPROVED_FOR_RELEASE" not in str(audit)
    for name in ("approve", "release", "set_fabrication_ready"):
        assert not hasattr(service, name)


# ---------------------------------------------------------------------------
# Feature flag and H11A separation
# ---------------------------------------------------------------------------
def test_feature_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert workflow_enabled() is False
    monkeypatch.setenv(ENV_VAR, "0")
    assert workflow_enabled() is False
    monkeypatch.setenv(ENV_VAR, "1")
    assert workflow_enabled() is True

    repo = InMemoryClarificationRepository()
    monkeypatch.delenv(ENV_VAR, raising=False)
    disabled = build_internal_service(repo)
    assert disabled.enabled is False
    with pytest.raises(ClarificationWorkflowRefused) as refused:
        disabled.create_clarification(
            project_id="p", subject_key="s", category="CATEGORY_3_ENGINEER_OR_DESIGNER_CLARIFICATION",
            component="c", title="t", question="q", why="w", interpretation="",
            information_needed="", downstream_impact="", intended_role=ROLE_ENGINEER,
            allowed_roles=(ROLE_ENGINEER,), options=engineer_options(),
            source_id="src", source_sha256=SHA_A, revision="1", created_by=OWNER)
    assert refused.value.code == "CLARIFICATION_WORKFLOW_DISABLED"


def test_repository_row_adapters_round_trip_without_database():
    service, repo, _ = make_service()
    record = create_question(service)
    evidence = bind_evidence(service, record.clarification_id)
    issued = send_engineer_link(service, record.clarification_id)
    result = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")

    restored_record = _clarification_from_row(_clarification_row(record))
    assert restored_record == record

    restored_evidence = _evidence_from_row(_evidence_row(evidence))
    assert restored_evidence == evidence

    decision_row = _decision_row(result.decision)
    restored_decision = _decision_from_row(decision_row)
    assert restored_decision.decision_id == result.decision.decision_id
    assert restored_decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert restored_decision.identity_status == IDENTITY_UNVERIFIED_LINK
    assert restored_decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert restored_decision.fabrication_authority == FABRICATION_AUTHORITY_NONE
    assert restored_decision.respondent_identity == "External Engineer"
    assert restored_decision.chosen_option_id == "041-IS-C1"

    link = repo.get_share_link(issued.link.token_id)
    assert link is not None
    assert "token_hash" not in link.public_dict()
    assert issued.token not in repr(link.public_dict())


def test_supabase_atomic_adapter_uses_the_migration_rpc_contract():
    service, repo, _ = make_service()
    record = create_question(service)
    bind_evidence(service, record.clarification_id)
    issued = send_engineer_link(service, record.clarification_id)
    response = service.record_external_response(
        issued.token, respondent_name="External Engineer", option_id="041-IS-C1")
    review = service.record_fabricator_review(
        record.clarification_id, actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER, outcome=REVIEW_SUFFICIENT, note="ok")

    link = repo.get_share_link(issued.link.token_id)
    clarification = repo.get_clarification(record.clarification_id)
    from app.production_clarification_workflow.repository import (
        _clarification_row, _decision_row, _event_row, _link_row, _review_row,
    )
    rows = {
        "send_clarification": _link_row(link),
        "record_clarification_response": _decision_row(response.decision),
        "record_clarification_review": _review_row(review),
        "close_clarification": _clarification_row(clarification),
        "revoke_clarification_link": _link_row(link),
    }
    calls = []

    class _Rpc:
        def __init__(self, name):
            self.name = name

        def execute(self):
            return SimpleNamespace(data=[rows[self.name]])

    class _Client:
        def rpc(self, name, params):
            calls.append((name, params))
            return _Rpc(name)

    adapter = SupabaseClarificationRepository(client=_Client())
    event = service._make_event(
        record.clarification_id, status="SENT", actor_role=ROLE_PROJECT_OWNER,
        actor_identity=OWNER, note="test")
    adapter.send_clarification_atomic(link=link, event=event, updated_at="2026-11-05T12:00:00+00:00")
    adapter.record_response_atomic(
        decision=response.decision, link_id=link.token_id,
        used_at="2026-11-05T12:00:00+00:00", new_status=STATUS_RESPONSE_RECEIVED,
        conflict_status="NONE", event=event)
    adapter.record_review_atomic(
        review=review, event=event, updated_at="2026-11-05T12:00:00+00:00")
    adapter.close_clarification_atomic(
        clarification_id=record.clarification_id,
        closed_at="2026-11-05T12:00:00+00:00", event=event)
    adapter.revoke_share_link_atomic(
        token_id=link.token_id, revoked_at="2026-11-05T12:00:00+00:00", event=event)

    names = [name for name, _ in calls]
    assert names == [
        "send_clarification", "record_clarification_response",
        "record_clarification_review", "close_clarification",
        "revoke_clarification_link",
    ]
    assert set(calls[0][1]) == {"p_link", "p_event", "p_updated_at"}
    assert set(calls[1][1]) == {
        "p_decision", "p_link_id", "p_used_at", "p_new_status",
        "p_conflict_status", "p_event",
    }
    assert set(calls[2][1]) == {"p_review", "p_event", "p_updated_at"}
    assert set(calls[3][1]) == {"p_clarification_id", "p_event", "p_updated_at"}
    assert set(calls[4][1]) == {"p_link_id", "p_event", "p_revoked_at"}


def test_h11a_remains_read_only_and_no_route_is_mounted():
    from app import production_clarifications as h11a

    assert h11a.FUTURE_WORKFLOW["available"] is False
    assert h11a.AUTHORITY_NOT_RECORDED["status"] == "NOT_RECORDED"
    assert "READ-ONLY" in (h11a.__doc__ or "")
    assert "production_clarification_workflow" not in inspect.getsource(h11a)

    root = Path(__file__).resolve().parents[1]
    main_source = (root / "app" / "main.py").read_text(encoding="utf-8")
    # The dashboard stays read-only and never touches the workflow. Since 4 Dec 2026 the workflow is
    # mounted, but only by the engineer-link routes (which the dashboard function does not call).
    dashboard = main_source.split("def production_clarifications_dashboard", 1)[1].split("\n\n\n", 1)[0]
    assert "production_clarification_workflow" not in dashboard
    assert "_engineer_service" not in dashboard
    assert "/production/clarifications/{project_id}" in main_source
