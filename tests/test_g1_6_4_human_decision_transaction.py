"""G1.6.4 Slice 2 — atomic human-decision transaction tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import CONFLICTED, FACT
from app.cad_engine.human_decision import (
    AUTHENTICATION_AUTHENTICATED,
    AUTHORITY_AUTHORITATIVE,
    AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    AUTHORITY_REJECTED,
    ENGINEERING_CONFIRMATION,
    FABRICATOR_DECISION,
    FORMAL_ENGINEERING_APPROVAL,
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    LIFECYCLE_OPEN,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REJECTED,
    LIFECYCLE_SUPERSEDED,
    OWNER_ENGINEER,
    OWNER_FABRICATOR,
    ProjectRoleVerification,
    RESPONSE_APPROVE_REFERENCE,
    RESPONSE_CONFIRM,
    RESPONSE_PROVIDE_VALUE,
    DecisionActor,
    DecisionRequestTransition,
    build_decision_request_record,
    record_decision,
    request_decision,
)
from app.cad_engine.investigation_challenge import (
    ACTOR_ENGINE,
    CHALLENGE_EVIDENCE,
    CHALLENGE_OPEN,
    CHALLENGE_UPHELD,
    ChallengeActor,
    ChallengePolicy,
    ChallengeRequest,
    ChallengeTransition,
    build_challenge_record,
)
from app.cad_engine.investigation_contradiction import (
    CASE_OPEN,
    CASE_RESOLVED_BY_DECISION,
    DESIGN_SOURCE_CONFLICT,
    ContradictionCase,
    ContradictionTransition,
)
from app.cad_engine.investigation_contracts import (
    ESCALATION_DECIDED,
    ESCALATION_ENGINEERING_APPROVAL,
    ESCALATION_FABRICATOR_DECISION,
    ESCALATION_OPEN,
    Contradiction,
    Escalation,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.investigation_human_decision_state import (
    InvestigationHumanDecisionState,
)
from app.cad_engine.investigation_human_decision_transaction import (
    apply_human_decision_round,
)
from app.cad_engine.project_structural_model import ProjectEntity, ProjectModel

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None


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


def _new_address():
    return _address(drawing_number="S999", page_number=1, revision="A")


def _finding(
    *,
    field="fabrication_mark",
    value="OLD-MARK",
    status=FACT,
    authority=AUTHORITY_SOURCE_SUPPORTED,
    engine_id="E1",
    project_revision=0,
):
    return Finding(
        project_id="P1",
        entity_id="B17",
        field=field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version="1.0",
        project_revision=project_revision,
        value=value,
        evidence=(_address(),),
        statement=f"{field} evidence")


def _model(*, revision=0, findings=(), contradictions=(), escalations=()):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),),
        findings=tuple(findings),
        contradictions=tuple(contradictions),
        escalations=tuple(escalations))


class TrustedRoleVerifier:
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
    basis=AUTHORITY_FABRICATOR_PREFERENCE,
    identity="user-fabricator-1",
):
    return DecisionActor(
        identity=identity,
        role=role,
        identity_status=IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
        authentication_status=AUTHENTICATION_AUTHENTICATED,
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


def _build(state, request, actor, *, verifier=None, response_kind=None,
           response_value="NEW-MARK", **kwargs):
    if response_kind is None:
        response_kind = (
            RESPONSE_PROVIDE_VALUE
            if request.category == FABRICATOR_DECISION
            else RESPONSE_CONFIRM)
    kwargs.setdefault(
        "existing_decisions", state.human_decisions)
    record = build_decision_request_record(request)
    decision = record_decision(
        request,
        actor=actor,
        response_kind=response_kind,
        model=state.ledger.model,
        ledger=state.ledger,
        response_value=response_value,
        role_verifier=verifier,
        **kwargs)
    return record, decision


def _challenge(model):
    target = next(
        item for item in model.findings if item.field == "fabrication_mark")
    request = ChallengeRequest(
        project_id="P1",
        project_revision=model.revision,
        target_finding_id=target.finding_id,
        target_entity_id=target.entity_id,
        target_field=target.field,
        basis=CHALLENGE_EVIDENCE,
        statement="a new admitted source states another mark",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2", engine_version="1.0"),
        evidence=(_new_address(),),
        evidence_relevance="the new source states another mark")
    decision = ChallengePolicy().evaluate(request, model=model)
    assert decision.accepted
    return build_challenge_record(request, decision)


def _case(model):
    return ContradictionCase.from_contradiction(
        model.contradictions[0], model=model, cause=DESIGN_SOURCE_CONFLICT)


def _contradiction_model():
    first = _finding(field="section", value="250x250x8 SHS", engine_id="E1")
    second = _finding(field="section", value="250 SHS", engine_id="E2")
    contradiction = Contradiction(
        project_id="P1",
        entity_id="B17",
        field="section",
        finding_ids=(first.finding_id, second.finding_id),
        status=CONFLICTED,
        required_authority=AUTHORITY_ENGINEER_CONFIRMATION,
        statement="two admitted readings disagree",
        project_revision=0)
    return _model(
        findings=(first, second), contradictions=(contradiction,))


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
def test_state_from_ledger_is_deterministic_and_json_serializable():
    model = _model(findings=(_finding(),))
    ledger = InvestigationDecisionState.from_model(model)
    state = InvestigationHumanDecisionState.from_ledger(ledger)
    assert state.revision == 0
    mapping = state.as_mapping()
    assert mapping == state.as_mapping()
    json.dumps(mapping, sort_keys=True)
    assert mapping["decision_requests"] == []
    assert mapping["human_decisions"] == []
    assert mapping["decision_audit_events"] == []


def test_state_rejects_a_decision_without_its_request():
    model = _model()
    ledger = InvestigationDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    request = _request()
    decision = record_decision(
        request, actor=_actor(), response_kind=RESPONSE_PROVIDE_VALUE,
        model=model, ledger=ledger, response_value="NEW-MARK",
        role_verifier=verifier)
    with pytest.raises(InvestigationRefused) as exc:
        InvestigationHumanDecisionState(
            ledger=ledger, human_decisions=(decision,))
    assert exc.value.code == "HUMAN_DECISION_REQUEST_MISSING"


# ---------------------------------------------------------------------------
# Atomic application
# ---------------------------------------------------------------------------
def test_transaction_applies_request_and_decision_at_one_revision():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    before = state.as_mapping()
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    assert result.revision_advanced is True
    assert result.state.revision == 1
    assert result.applied_request_ids == (record.request_id,)
    assert result.applied_decision_ids == (decision.decision_id,)
    assert result.state.request_by_id(record.request_id).status == (
        LIFECYCLE_RECORDED)
    assert result.state.decision_by_id(decision.decision_id) is not None
    assert result.state.decision_audit_events
    assert result.state.model.findings == model.findings
    assert state.as_mapping() == before


def test_transaction_is_deterministic():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    first = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    second = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    assert first.as_mapping() == second.as_mapping()


def test_transaction_is_atomic_on_late_failure():
    model = _contradiction_model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    bad = ContradictionTransition(
        case_id="CC-MISSING",
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_DECISION,
        project_revision=0,
        reason="unknown case",
        decision_reference=decision.decision_id)
    before = state.as_mapping()
    with pytest.raises(InvestigationRefused):
        apply_human_decision_round(
            state, requests=(record,), decisions=(decision,),
            case_transitions=(bad,), role_verifier=verifier)
    assert state.as_mapping() == before
    assert state.model.revision == 0


def test_transaction_rejects_a_forged_decision():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    record, valid = _build(
        state, _request(), _actor(), verifier=None)
    assert valid.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    forged_verification = ProjectRoleVerification(
        verified=True,
        project_id="P1",
        user_id="user-fabricator-1",
        role=OWNER_FABRICATOR,
        authority_reference="forged-authority")
    forged = dataclasses.replace(
        valid,
        actor=dataclasses.replace(
            valid.actor, project_role_verification=forged_verification),
        authority_status=AUTHORITY_AUTHORITATIVE,
        fabricator_authority_verified=True,
        decision_id="")
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, requests=(record,), decisions=(forged,))
    assert exc.value.code == "DECISION_NOT_POLICY_VERIFIED"


def test_transaction_rejects_a_forged_request_record():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    request = _request()
    record = build_decision_request_record(request)
    forged_history = DecisionRequestTransition(
        request_id=request.request_id,
        from_status=LIFECYCLE_OPEN,
        to_status=LIFECYCLE_RECORDED,
        project_revision=0,
        reason="forged",
        decision_id="HD-FORGED")
    forged = dataclasses.replace(
        record,
        status=LIFECYCLE_RECORDED,
        history=(forged_history,),
        decision_id="HD-FORGED")
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(state, requests=(forged,))
    assert exc.value.code == "DECISION_REQUEST_NOT_POLICY_VERIFIED"


def test_transaction_is_idempotent_for_an_identical_batch():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    first = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    stored_request = first.state.decision_requests[0]
    stored_decision = first.state.human_decisions[0]
    second = apply_human_decision_round(
        first.state, requests=(stored_request,),
        decisions=(stored_decision,), role_verifier=verifier)
    assert second.revision_advanced is False
    assert second.state.as_mapping() == first.state.as_mapping()


# ---------------------------------------------------------------------------
# Decision-driven status changes
# ---------------------------------------------------------------------------
def test_authoritative_decision_resolves_fabricator_challenge():
    model = _model(findings=(_finding(),))
    base_ledger = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    ledger = InvestigationDecisionState(
        project_id="P1", model=model,
        challenges=(challenge,),
        escalation_references=base_ledger.escalation_references)
    state = InvestigationHumanDecisionState(ledger=ledger)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(
        state, _request(challenge_id=challenge.challenge_id), _actor(),
        verifier=verifier)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    updated = result.state.ledger.challenge_by_id(challenge.challenge_id)
    assert updated.status == CHALLENGE_UPHELD
    assert updated.resolution_reference == decision.decision_id
    assert result.state.model.findings == model.findings
    assert result.applied_challenge_ids == (challenge.challenge_id,)


def test_authoritative_decision_decides_fabricator_escalation():
    escalation = Escalation(
        project_id="P1",
        kind=ESCALATION_FABRICATOR_DECISION,
        affected_entities=("B17",),
        affected_fields=("fabrication_mark",),
        why_blocking="the manufacturing mark conflicts",
        required_authority=AUTHORITY_FABRICATOR_PREFERENCE,
        project_revision=0,
        status=ESCALATION_OPEN)
    model = _model(findings=(_finding(),), escalations=(escalation,))
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(
        state, _request(escalation_id=escalation.escalation_id), _actor(),
        verifier=verifier)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    updated = next(
        item for item in result.state.model.escalations
        if item.escalation_id == escalation.escalation_id)
    assert updated.status == ESCALATION_DECIDED
    assert updated.decision_reference == decision.decision_id
    assert result.applied_escalation_ids == (escalation.escalation_id,)
    assert result.state.model.findings == model.findings


def test_non_authoritative_decision_cannot_resolve_challenge():
    model = _model(findings=(_finding(),))
    base_ledger = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    ledger = InvestigationDecisionState(
        project_id="P1", model=model, challenges=(challenge,),
        escalation_references=base_ledger.escalation_references)
    state = InvestigationHumanDecisionState(ledger=ledger)
    record, decision = _build(
        state, _request(challenge_id=challenge.challenge_id), _actor(),
        verifier=None)
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    transition = ChallengeTransition(
        challenge_id=challenge.challenge_id,
        from_status=CHALLENGE_OPEN,
        to_status=CHALLENGE_UPHELD,
        project_revision=0,
        reason="non-authoritative decision",
        resolution_reference=decision.decision_id)
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, requests=(record,), decisions=(decision,),
            challenge_transitions=(transition,))
    assert exc.value.code == "CHALLENGE_DECISION_NOT_AUTHORITATIVE"


def test_engineering_decision_cannot_resolve_contradiction_case():
    model = _contradiction_model()
    base_ledger = InvestigationDecisionState.from_model(model)
    case = _case(model)
    ledger = InvestigationDecisionState(
        project_id="P1", model=model, contradiction_cases=(case,),
        escalation_references=base_ledger.escalation_references)
    state = InvestigationHumanDecisionState(ledger=ledger)
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_CONFIRMATION,
        identity="user-engineer-1")
    record, decision = _build(
        state,
        _request("section", category=ENGINEERING_CONFIRMATION,
                 contradiction_case_id=case.case_id),
        actor, response_kind=RESPONSE_CONFIRM,
        response_value="250x250x8 SHS")
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_DECISION,
        project_revision=0,
        reason="a non-authoritative engineering confirmation",
        decision_reference=decision.decision_id)
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, requests=(record,), decisions=(decision,),
            case_transitions=(transition,))
    assert exc.value.code == "CASE_DECISION_NOT_AUTHORITATIVE"
    assert state.model.findings == model.findings


def test_engineering_decision_cannot_decide_escalation():
    escalation = Escalation(
        project_id="P1",
        kind=ESCALATION_ENGINEERING_APPROVAL,
        affected_entities=("B17",),
        affected_fields=("engineering_approval",),
        why_blocking="formal approval is required",
        required_authority=AUTHORITY_ENGINEER_APPROVAL,
        project_revision=0,
        status=ESCALATION_OPEN)
    model = _model(escalations=(escalation,))
    state = InvestigationHumanDecisionState.from_model(model)
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_APPROVAL,
        identity="user-engineer-1")
    record, decision = _build(
        state, _request("engineering_approval",
                        escalation_id=escalation.escalation_id),
        actor, response_kind=RESPONSE_APPROVE_REFERENCE,
        response_value=None,
        formal_approval_reference="G1.4-APPROVAL-REF-1")
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    updated = dataclasses.replace(
        escalation, status=ESCALATION_DECIDED,
        decision_reference=decision.decision_id)
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, requests=(record,), decisions=(decision,),
            escalations=(updated,))
    assert exc.value.code == "ESCALATION_DECISION_NOT_AUTHORITATIVE"


# ---------------------------------------------------------------------------
# Stale, duplicate and superseded
# ---------------------------------------------------------------------------
def test_stale_decision_is_recorded_rejected_but_not_applied():
    model = _model(revision=1, findings=(_finding(project_revision=1),))
    state = InvestigationHumanDecisionState.from_model(model)
    request = _request(revision=1)
    record, decision = _build(
        state, request, _actor(), response_value="NEW-MARK",
        project_revision=0)
    assert decision.lifecycle_status == LIFECYCLE_REJECTED
    assert decision.refusal_code == "STALE_DECISION"
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,))
    stored = result.state.decision_by_id(decision.decision_id)
    assert stored is not None
    assert stored.authority_status == AUTHORITY_REJECTED
    assert result.state.request_by_id(record.request_id).status == (
        LIFECYCLE_OPEN)
    assert result.state.model.findings == model.findings


def test_supersession_links_are_append_only():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    first_record, first = _build(
        state, _request(), _actor(), verifier=verifier,
        response_value="FIRST")
    first_result = apply_human_decision_round(
        state, requests=(first_record,), decisions=(first,),
        role_verifier=verifier)
    second_request = request_decision(
        project_id="P1", entity_id="B17", field="fabrication_mark",
        question="A revised mark question",
        why_blocking="the fabricator revised the preference",
        project_revision=first_result.state.revision)
    second_record, second = _build(
        first_result.state, second_request, _actor(), verifier=verifier,
        response_value="SECOND", supersedes_decision_id=first.decision_id)
    result = apply_human_decision_round(
        first_result.state,
        requests=(second_record,), decisions=(second,),
        role_verifier=verifier)
    old = result.state.decision_by_id(first.decision_id)
    new = result.state.decision_by_id(second.decision_id)
    assert old.superseded_by_decision_id == second.decision_id
    assert new.supersedes_decision_id == first.decision_id
    assert old.response_value == "FIRST"
    assert result.state.request_by_id(
        first_record.request_id).status == LIFECYCLE_SUPERSEDED
    assert result.state.request_by_id(
        second_record.request_id).status == LIFECYCLE_RECORDED


def test_request_transition_validation():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    record = build_decision_request_record(_request())
    bad = DecisionRequestTransition(
        request_id=record.request_id,
        from_status=LIFECYCLE_RECORDED,
        to_status=LIFECYCLE_SUPERSEDED,
        project_revision=0,
        reason="wrong current status",
        superseded_by_request_id="DR-OTHER")
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, requests=(record,), request_transitions=(bad,))
    assert exc.value.code == "DECISION_REQUEST_TRANSITION_MISMATCH"


def test_request_with_unknown_reference_is_rejected():
    model = _model(findings=(_finding(),))
    state = InvestigationHumanDecisionState.from_model(model)
    request = _request(
        challenge_id="CH-MISSING",
        contradiction_case_id="CC-MISSING",
        escalation_id="ES-MISSING")
    record = build_decision_request_record(request)
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(state, requests=(record,))
    assert exc.value.code in (
        "DECISION_REFERENCE_UNKNOWN_CHALLENGE",
        "DECISION_REFERENCE_UNKNOWN_CASE",
        "DECISION_REFERENCE_UNKNOWN_ESCALATION")


def test_non_authoritative_decision_leaves_challenge_open():
    model = _model(findings=(_finding(),))
    base_ledger = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    ledger = InvestigationDecisionState(
        project_id="P1", model=model, challenges=(challenge,),
        escalation_references=base_ledger.escalation_references)
    state = InvestigationHumanDecisionState(ledger=ledger)
    record, decision = _build(
        state, _request(challenge_id=challenge.challenge_id), _actor(),
        verifier=None)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,))
    updated = result.state.ledger.challenge_by_id(challenge.challenge_id)
    assert updated.status == CHALLENGE_OPEN
    assert updated.resolution_reference is None


def test_non_authoritative_decision_leaves_escalation_open():
    escalation = Escalation(
        project_id="P1",
        kind=ESCALATION_FABRICATOR_DECISION,
        affected_entities=("B17",),
        affected_fields=("fabrication_mark",),
        why_blocking="the manufacturing mark conflicts",
        required_authority=AUTHORITY_FABRICATOR_PREFERENCE,
        project_revision=0,
        status=ESCALATION_OPEN)
    model = _model(findings=(_finding(),), escalations=(escalation,))
    state = InvestigationHumanDecisionState.from_model(model)
    record, decision = _build(
        state, _request(escalation_id=escalation.escalation_id), _actor(),
        verifier=None)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,))
    updated = next(
        item for item in result.state.model.escalations
        if item.escalation_id == escalation.escalation_id)
    assert updated.status == ESCALATION_OPEN
    assert updated.decision_reference is None


def test_decision_without_request_is_rejected():
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    with pytest.raises(InvestigationRefused) as exc:
        apply_human_decision_round(
            state, decisions=(decision,), role_verifier=verifier)
    assert exc.value.code == "UNKNOWN_DECISION_REQUEST"


# ---------------------------------------------------------------------------
# Findings, fields and investigation boundaries
# ---------------------------------------------------------------------------
def test_findings_fields_and_evidence_are_never_changed():
    findings = (
        _finding(field="section", value="250x250x8 SHS", status=FACT),
        _finding(field="fabrication_mark", value="OLD-MARK", status=FACT),
    )
    model = _model(findings=findings)
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    assert result.state.model.findings == model.findings
    assert result.state.model.entities == model.entities
    assert result.state.model.evidence_inventory == model.evidence_inventory
    assert result.state.model.contradictions == model.contradictions
    assert result.state.model.unresolved == model.unresolved
    assert result.state.ledger.challenges == state.ledger.challenges


def test_transaction_creates_no_investigation_request_or_coordinator_call():
    import inspect

    import app.cad_engine.investigation_human_decision_transaction as module

    source = inspect.getsource(module)
    assert "investigation_coordinator" not in source
    assert not hasattr(module, "InvestigationRequest")
    model = _model()
    state = InvestigationHumanDecisionState.from_model(model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    record, decision = _build(state, _request(), _actor(), verifier=verifier)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    assert not hasattr(result, "investigation_requests")
    assert result.reinvestigation_plans
    for plan in result.reinvestigation_plans:
        assert plan.executes_investigation is False
        assert plan.release_gates_satisfied is False
