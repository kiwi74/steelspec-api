"""G1.6.4 Slice 2 — typed human-decision contract tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import FACT
from app.cad_engine.human_decision import (
    APPROVAL_NOT_AN_APPROVAL,
    AUTHENTICATION_AUTHENTICATED,
    AUTHENTICATION_UNVERIFIED,
    AUTHORITY_AUTHORITATIVE,
    AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    AUTHORITY_REFERRED,
    AUTHORITY_REJECTED,
    CONFLICT_REQUIRES_RECONCILIATION,
    DECISION_CATEGORIES,
    DECISION_RESPONSE_KINDS,
    DESIGN_FACT,
    ENGINEERING_CONFIRMATION,
    FABRICATOR_DECISION,
    FORMAL_ENGINEERING_APPROVAL,
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT,
    LIFECYCLE_OPEN,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REFERRED,
    LIFECYCLE_REJECTED,
    OWNER_FABRICATOR,
    OWNER_ENGINEER,
    OWNER_UNRESOLVED,
    ProjectRoleVerification,
    RESPONSE_ADD_COMMENT,
    RESPONSE_APPROVE_REFERENCE,
    RESPONSE_CONFIRM,
    RESPONSE_PROVIDE_DIMENSION,
    RESPONSE_PROVIDE_VALUE,
    DecisionActor,
    DecisionReinvestigationPlan,
    DecisionRequestTransition,
    HumanDecision,
    SourceProvenance,
    build_decision_request_record,
    plan_reinvestigation,
    record_decision,
    request_decision,
)
from app.cad_engine.investigation_contracts import (
    EvidenceAddress,
    Finding,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.project_structural_model import ProjectEntity, ProjectModel

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None

AUTH_BY_STATUS = {
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER: AUTHENTICATION_AUTHENTICATED,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT: AUTHENTICATION_UNVERIFIED,
}


def _address(**overrides):
    values = dict(
        source_id=REGISTERED.source_id,
        file_name=REGISTERED.file_name,
        role=REGISTERED.role,
        content_sha256=REGISTERED.content_sha256,
        drawing_number="S101",
        page_number=4,
        revision="F")
    values.update(overrides)
    return EvidenceAddress(**values)


def _finding(
    *,
    field="fabrication_mark",
    value="OLD-MARK",
    project_revision=0,
):
    return Finding(
        project_id="P1",
        entity_id="B17",
        field=field,
        status=FACT,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        engine_id="E1",
        engine_version="1.0",
        project_revision=project_revision,
        value=value,
        evidence=(_address(),),
        statement="printed manufacturing mark")


def _model(*, revision=0, findings=()):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),),
        findings=tuple(findings))


def _ledger(model):
    return InvestigationDecisionState.from_model(model)


class TrustedRoleVerifier:
    """Test-only stand-in for a trusted server-side project-role result."""

    def __init__(self, allowed=()):
        self.allowed = frozenset(allowed)

    def verify_project_role(
        self, *, project_id, user_id, claimed_role, identity_status,
    ):
        if (project_id, user_id, claimed_role) in self.allowed:
            return ProjectRoleVerification(
                verified=True,
                project_id=project_id,
                user_id=user_id,
                role=claimed_role,
                authority_reference=(
                    f"trusted:{project_id}:{user_id}:{claimed_role}"),
                verification_basis="TEST_TRUSTED_PROJECT_ROLE")
        return ProjectRoleVerification(
            verified=False,
            project_id=project_id,
            user_id=user_id,
            role=claimed_role,
            verification_basis="NO_PRODUCTION_PROJECT_ROLE_AUTHORITY",
            blocking_reasons=("NO_PROJECT_ROLE_AUTHORITY_CONFIGURED",))


def _actor(
    *,
    role=OWNER_FABRICATOR,
    status=IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    basis=AUTHORITY_FABRICATOR_PREFERENCE,
    identity="user-fabricator-1",
):
    return DecisionActor(
        identity=identity,
        role=role,
        identity_status=status,
        authentication_status=AUTH_BY_STATUS[status],
        authority_basis=basis)


def _request(field="fabrication_mark", *, revision=0, category=None, **kwargs):
    return request_decision(
        project_id="P1",
        entity_id="B17",
        field=field,
        question=f"What is {field}?",
        why_blocking=f"{field} blocks the package",
        project_revision=revision,
        category=category,
        **kwargs)


def _record(request, actor, *, verifier=None, model=None, ledger=None,
            response_kind=RESPONSE_PROVIDE_VALUE, response_value="NEW-MARK",
            existing_decisions=(), **kwargs):
    model = model or _model()
    ledger = ledger or _ledger(model)
    return record_decision(
        request,
        actor=actor,
        response_kind=response_kind,
        model=model,
        ledger=ledger,
        response_value=response_value,
        role_verifier=verifier,
        existing_decisions=existing_decisions,
        **kwargs)


# ---------------------------------------------------------------------------
# Determinism and contracts
# ---------------------------------------------------------------------------
def test_request_ids_are_deterministic_and_json_serializable():
    first = _request()
    second = _request()
    assert first.request_id == second.request_id
    assert first.as_mapping() == second.as_mapping()
    json.dumps(first.as_mapping(), sort_keys=True)
    changed = request_decision(
        project_id="P1",
        entity_id="B17",
        field="fabrication_mark",
        question="A different question",
        why_blocking="a different reason",
        project_revision=0)
    assert changed.request_id != first.request_id


def test_fabricator_request_is_first_without_engineer_signature():
    request = _request("fabrication_mark")
    assert request.category == FABRICATOR_DECISION
    assert request.owner == OWNER_FABRICATOR
    assert request.fabricator_first is True
    assert RESPONSE_PROVIDE_VALUE in request.allowed_response_kinds
    mapping = request.as_mapping()
    assert not any("sign" in str(key).lower() for key in mapping)
    assert not any(
        "sign" in str(value).lower()
        for value in mapping.values() if isinstance(value, str))


def test_decision_ids_include_content_and_are_deterministic():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    actor = _actor()
    request = _request()
    first = _record(request, actor, verifier=verifier)
    second = _record(request, actor, verifier=verifier)
    assert first.decision_id == second.decision_id
    assert first.as_mapping() == second.as_mapping()
    different_value = _record(
        request, actor, verifier=verifier, response_value="OTHER")
    assert different_value.decision_id != first.decision_id
    different_actor = _record(
        request, _actor(identity="user-fabricator-2"), verifier=verifier,
        response_value="NEW-MARK")
    assert different_actor.decision_id != first.decision_id


def test_decision_carries_explicit_non_approval_and_no_permission():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    decision = _record(_request(), _actor(), verifier=verifier)
    assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert decision.fabrication_permission_granted is False
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert decision.lifecycle_status == LIFECYCLE_RECORDED


# ---------------------------------------------------------------------------
# Authority matrix
# ---------------------------------------------------------------------------
def test_authoritative_fabricator_decision_with_trusted_role():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    decision = _record(_request(), _actor(), verifier=verifier)
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert decision.fabricator_authority_verified is True
    assert decision.actor.project_role_verification is not None
    assert decision.actor.project_role_verification.verified is True


def test_caller_supplied_fabricator_role_without_trust_is_not_authoritative():
    decision = _record(_request(), _actor(), verifier=None)
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert decision.evaluation_code == "DECISION_PROJECT_ROLE_NOT_VERIFIED"
    assert decision.fabricator_authority_verified is False


def test_trusted_role_for_another_project_or_user_is_not_authoritative():
    other_project = TrustedRoleVerifier({("P2", "user-fabricator-1", "FABRICATOR")})
    assert _record(_request(), _actor(), verifier=other_project).authority_status \
        == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    other_user = TrustedRoleVerifier({("P1", "someone-else", "FABRICATOR")})
    assert _record(_request(), _actor(), verifier=other_user).authority_status \
        == AUTHORITY_RECORDED_NOT_AUTHORITATIVE


def test_unverified_external_respondent_is_referred():
    verifier = TrustedRoleVerifier({("P1", "user-external", "FABRICATOR")})
    actor = _actor(
        status=IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT,
        identity="user-external")
    decision = _record(_request(), actor, verifier=verifier)
    assert decision.authority_status == AUTHORITY_REFERRED
    assert decision.lifecycle_status == LIFECYCLE_REFERRED
    assert decision.evaluation_code == (
        "DECISION_EXTERNAL_RESPONDENT_NOT_AUTHORITATIVE")


def test_fabricator_cannot_decide_design_fact_quantity_identity_or_approval():
    fabricator = _actor()
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})

    design = _record(
        _request("section"), fabricator, verifier=verifier,
        response_value="250x250x8 SHS")
    assert design.authority_status == AUTHORITY_REFERRED
    assert design.evaluation_code == (
        "DECISION_FABRICATOR_CANNOT_DECIDE_DESIGN_FACT")

    quantity = _record(
        _request("quantity"), fabricator, verifier=verifier,
        response_kind=RESPONSE_ADD_COMMENT, response_value=None)
    assert quantity.authority_status == AUTHORITY_REFERRED

    identity = _record(
        _request("identity"), fabricator, verifier=verifier,
        response_kind=RESPONSE_ADD_COMMENT, response_value=None)
    assert identity.authority_status == AUTHORITY_REFERRED

    approval = _record(
        _request("engineering_approval"), fabricator, verifier=verifier,
        response_kind=RESPONSE_ADD_COMMENT, response_value=None)
    assert approval.authority_status == AUTHORITY_REJECTED
    assert approval.evaluation_code == "DECISION_AUTHORITY_INVALID"


def test_engineering_confirmation_is_recorded_not_authoritative():
    verifier = TrustedRoleVerifier({("P1", "user-engineer-1", "ENGINEER")})
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_CONFIRMATION,
        identity="user-engineer-1")
    decision = _record(
        _request("section", category=ENGINEERING_CONFIRMATION), actor,
        verifier=verifier, response_kind=RESPONSE_CONFIRM,
        response_value="250x250x8 SHS")
    assert decision.category == ENGINEERING_CONFIRMATION
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert decision.lifecycle_status == LIFECYCLE_RECORDED
    assert decision.further_confirmation_required is True
    assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert decision.fabrication_permission_granted is False


def test_formal_approval_reference_is_not_an_approval():
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_APPROVAL,
        identity="user-engineer-1")
    decision = _record(
        _request("engineering_approval"), actor,
        response_kind=RESPONSE_APPROVE_REFERENCE,
        response_value=None,
        formal_approval_reference="G1.4-APPROVAL-REF-1")
    assert decision.category == FORMAL_ENGINEERING_APPROVAL
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert decision.lifecycle_status == LIFECYCLE_RECORDED
    assert decision.formal_approval_required is True
    assert decision.formal_approval_reference == "G1.4-APPROVAL-REF-1"
    assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert decision.fabrication_permission_granted is False

    without_reference = _record(
        _request("engineering_approval"), actor,
        response_kind=RESPONSE_APPROVE_REFERENCE,
        response_value=None)
    assert without_reference.authority_status == AUTHORITY_REFERRED
    assert without_reference.evaluation_code == (
        "DECISION_FORMAL_APPROVAL_REFERENCE_REQUIRED")


def test_no_decision_can_assert_approval_or_permission():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    decision = _record(_request(), _actor(), verifier=verifier)
    with pytest.raises(InvestigationRefused) as approval:
        dataclasses.replace(decision, approval_status="APPROVED")
    assert approval.value.code == "DECISION_PERMISSION_FORBIDDEN"
    with pytest.raises(InvestigationRefused) as permission:
        dataclasses.replace(decision, fabrication_permission_granted=True)
    assert permission.value.code == "DECISION_PERMISSION_FORBIDDEN"


# ---------------------------------------------------------------------------
# Stale / duplicate / conflicting
# ---------------------------------------------------------------------------
def test_stale_decision_is_rejected():
    model = _model(revision=1, findings=(_finding(project_revision=1),))
    ledger = _ledger(model)
    request = _request(revision=0)
    decision = _record(request, _actor(), model=model, ledger=ledger)
    assert decision.authority_status == AUTHORITY_REJECTED
    assert decision.lifecycle_status == LIFECYCLE_REJECTED
    assert decision.refusal_code == "STALE_DECISION_REQUEST"


def test_future_decision_is_rejected():
    model = _model(revision=0)
    ledger = _ledger(model)
    request = _request(revision=0)
    decision = _record(
        request, _actor(), model=model, ledger=ledger, project_revision=1)
    assert decision.refusal_code == "FUTURE_DECISION"


def test_duplicate_decision_is_rejected():
    request = _request()
    first = _record(request, _actor())
    duplicate = _record(
        request, _actor(), existing_decisions=(first,))
    assert duplicate.authority_status == AUTHORITY_REJECTED
    assert duplicate.refusal_code == "DUPLICATE_DECISION"


def test_second_response_to_recorded_request_is_rejected():
    request = _request()
    first = _record(request, _actor(), response_value="FIRST")
    second = _record(
        request, _actor(), response_value="SECOND",
        existing_decisions=(first,))
    assert second.authority_status == AUTHORITY_REJECTED
    assert second.refusal_code == "DECISION_ALREADY_RECORDED"


def test_conflicting_human_responses_are_preserved():
    verifier = TrustedRoleVerifier({("P1", "user-engineer-1", "ENGINEER")})
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_CONFIRMATION,
        identity="user-engineer-1")
    first = _record(
        _request("section", category=ENGINEERING_CONFIRMATION), actor,
        verifier=verifier, response_kind=RESPONSE_CONFIRM,
        response_value="250x250x8 SHS")
    second_request = request_decision(
        project_id="P1", entity_id="B17", field="section",
        question="A second, different question about section",
        why_blocking="conflicting readings",
        project_revision=0, category=ENGINEERING_CONFIRMATION)
    second = _record(
        second_request, actor, verifier=verifier,
        response_kind=RESPONSE_CONFIRM, response_value="250 SHS",
        existing_decisions=(first,))
    assert second.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert second.conflict_status == CONFLICT_REQUIRES_RECONCILIATION
    assert first.decision_id in second.conflicting_decision_ids
    assert second.reconciliation_required is True


def test_conflict_with_existing_finding_is_preserved():
    finding = _finding(value="OLD-MARK")
    model = _model(findings=(finding,))
    ledger = _ledger(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    decision = _record(
        _request(), _actor(), verifier=verifier, model=model, ledger=ledger,
        response_value="NEW-MARK")
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert decision.conflict_status == CONFLICT_REQUIRES_RECONCILIATION
    assert finding.finding_id in decision.conflicting_finding_ids
    assert decision.reconciliation_required is True


# ---------------------------------------------------------------------------
# Lifecycle and supersession
# ---------------------------------------------------------------------------
def test_request_lifecycle_history_is_append_only():
    request = _request()
    record = build_decision_request_record(request)
    assert record.status == LIFECYCLE_OPEN
    assert record.history == ()
    transition = DecisionRequestTransition(
        request_id=request.request_id,
        from_status=LIFECYCLE_OPEN,
        to_status=LIFECYCLE_RECORDED,
        project_revision=0,
        reason="recorded",
        decision_id="HD-TEST")
    updated = record.transition(transition)
    assert record.status == LIFECYCLE_OPEN
    assert updated.status == LIFECYCLE_RECORDED
    assert updated.history == (transition,)
    assert updated.decision_id == "HD-TEST"


def test_supersession_is_a_new_record_not_a_mutation():
    first_request = _request()
    first = _record(first_request, _actor(), response_value="FIRST")
    second_request = request_decision(
        project_id="P1", entity_id="B17", field="fabrication_mark",
        question="A revised manufacturing mark question",
        why_blocking="the fabricator revised the preference",
        project_revision=0)
    second = _record(
        second_request, _actor(), response_value="SECOND",
        existing_decisions=(first,),
        supersedes_decision_id=first.decision_id)
    assert second.supersedes_decision_id == first.decision_id
    assert first.superseded_by_decision_id is None
    assert first.response_value == "FIRST"
    assert second.response_value == "SECOND"


# ---------------------------------------------------------------------------
# Evidence and provenance
# ---------------------------------------------------------------------------
def test_unadmitted_evidence_is_rejected():
    bad = EvidenceAddress(
        source_id="not-registered",
        file_name="design.pdf",
        role=REGISTERED.role,
        content_sha256="a" * 64,
        page_number=1)
    decision = _record(
        _request(), _actor(), evidence_refs=(bad,))
    assert decision.refusal_code == "DECISION_EVIDENCE_NOT_ADMITTED"


def test_prohibited_source_is_rejected():
    bad = _address(file_name="ASSY.pdf")
    decision = _record(
        _request(), _actor(), evidence_refs=(bad,))
    assert decision.refusal_code == "DECISION_EVIDENCE_NOT_ADMITTED"
    assert "PROHIBITED_SOURCE" in (decision.refusal_statement or "")


def test_source_provenance_is_context_not_design_evidence():
    provenance = SourceProvenance(
        document_reference="S101 rev F",
        revision="F",
        sha256="b" * 64,
        channel="WORKSPACE",
        identity_reference="user-fabricator-1")
    model = _model()
    ledger = _ledger(model)
    decision = _record(
        _request(), _actor(), model=model, ledger=ledger,
        source_provenance=provenance)
    assert decision.source_provenance.revision == "F"
    assert decision.source_provenance.sha256 == "b" * 64
    assert model.findings == ()
    assert model.evidence_inventory.as_mapping() == (
        _model().evidence_inventory.as_mapping())
    with pytest.raises(InvestigationRefused) as exc:
        SourceProvenance(sha256="not-a-sha")
    assert exc.value.code == "DECISION_PROVENANCE_SHA_INVALID"


# ---------------------------------------------------------------------------
# Pure Slice 3 plan
# ---------------------------------------------------------------------------
def test_plans_are_pure_and_never_execute():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    decision = _record(_request(), _actor(), verifier=verifier)
    plan = plan_reinvestigation(decision)
    assert isinstance(plan, DecisionReinvestigationPlan)
    assert plan.decision_id == decision.decision_id
    assert plan.authority_status == AUTHORITY_AUTHORITATIVE
    assert plan.executes_investigation is False
    assert plan.release_gates_satisfied is False
    assert plan.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert plan.fabrication_permission_granted is False
    json.dumps(plan.as_mapping(), sort_keys=True)

    rejected = _record(
        _request(), _actor(), response_kind=RESPONSE_PROVIDE_DIMENSION)
    assert plan_reinvestigation(rejected) is None
    with pytest.raises(InvestigationRefused) as exc:
        dataclasses.replace(plan, executes_investigation=True)
    assert exc.value.code == "DECISION_REINVESTIGATION_EXECUTES"


def test_decision_categories_are_the_four_declared_categories():
    assert DECISION_CATEGORIES == (
        DESIGN_FACT,
        FABRICATOR_DECISION,
        ENGINEERING_CONFIRMATION,
        FORMAL_ENGINEERING_APPROVAL,
    )
    assert RESPONSE_PROVIDE_VALUE in DECISION_RESPONSE_KINDS
    assert RESPONSE_CONFIRM in DECISION_RESPONSE_KINDS
    assert RESPONSE_APPROVE_REFERENCE in DECISION_RESPONSE_KINDS
