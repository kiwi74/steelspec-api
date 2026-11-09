"""G1.6.4 Slice 1 — decision ledger and atomic transaction tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_DERIVED,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.investigation_challenge import (
    ACTOR_ENGINE,
    CHALLENGE_ACCEPTED,
    CHALLENGE_OPEN,
    CHALLENGE_SUPERSEDED,
    ChallengeActor,
    ChallengeDecision,
    ChallengePolicy,
    ChallengeRecord,
    ChallengeRequest,
    ChallengeTransition,
    build_challenge_record,
)
from app.cad_engine.investigation_contradiction import (
    CASE_CHALLENGE_OPEN,
    CASE_ESCALATED,
    CASE_OPEN,
    CASE_RESOLVED_BY_DECISION,
    CASE_RESOLVED_BY_EVIDENCE,
    DECISION_REQUIRED,
    DESIGN_SOURCE_CONFLICT,
    ContradictionCase,
    ContradictionTransition,
)
from app.cad_engine.investigation_contracts import (
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_CALCULATION,
    CHALLENGE_EVIDENCE,
    CHALLENGE_IDENTITY,
    CHALLENGE_STALE,
    ESCALATION_ENGINEERING_APPROVAL,
    ESCALATION_OPEN,
    Contradiction,
    Escalation,
    EvidenceAddress,
    Finding,
    InvestigationBudget,
    InvestigationRefused,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.investigation_decision_transaction import (
    DecisionEvent,
    apply_decision_round,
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
    return _address(
        drawing_number="S999", page_number=1, revision="A")


def _finding(
    finding_id,
    *,
    value="250x250x8 SHS",
    status=FACT,
    field="section",
    evidence=None,
    engine_id="E1",
    supersedes=(),
):
    authority = {
        FACT: AUTHORITY_SOURCE_SUPPORTED,
        DERIVED: AUTHORITY_DERIVED,
        INFERENCE: AUTHORITY_SOURCE_SUPPORTED,
        NOT_ESTABLISHED: AUTHORITY_MISSING,
        UNRESOLVED: AUTHORITY_REFERRAL,
    }[status]
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    return Finding(
        project_id="P1",
        entity_id="B17",
        field=field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version="1.0",
        project_revision=0,
        value=value,
        request_id=f"REQ-{finding_id}",
        finding_id=finding_id,
        evidence=tuple(evidence),
        calculation="22,880 - 22,500 = 380 mm" if status == DERIVED else None,
        calculation_inputs=(22880.0, 22500.0, 380.0) if status == DERIVED else (),
        statement="evidence-backed finding",
        supersedes=tuple(supersedes))


def _contradiction(
    finding_ids,
    *,
    status="CONFLICTED",
    field="section",
    required_authority=AUTHORITY_ENGINEER_CONFIRMATION,
):
    return Contradiction(
        project_id="P1",
        entity_id="B17",
        field=field,
        finding_ids=tuple(finding_ids),
        status=status,
        required_authority=required_authority,
        statement="two admitted readings disagree",
        project_revision=0)


def _model(
    findings=None,
    contradiction=None,
    *,
    revision=0,
    contradictions=(),
):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),),
        findings=tuple(findings or ()),
        contradictions=(
            tuple(contradictions)
            or ((contradiction,) if contradiction else ())))


def _base_model(*, extra_findings=(), status="CONFLICTED",
                required_authority=AUTHORITY_ENGINEER_CONFIRMATION):
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(
        ("FD-1", "FD-2"), status=status,
        required_authority=required_authority)
    return _model(
        (first, second, *extra_findings), contradiction)


def _challenge(model):
    target = next(
        item for item in model.findings
        if item.finding_id == "FD-1")
    request = ChallengeRequest(
        project_id="P1",
        project_revision=model.revision,
        target_finding_id=target.finding_id,
        target_entity_id=target.entity_id,
        target_field=target.field,
        basis=CHALLENGE_EVIDENCE,
        statement="a new admitted source states the other value",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2",
            engine_version="1.0"),
        evidence=(_new_address(),),
        evidence_relevance="the new source states the other value")
    decision = ChallengePolicy().evaluate(request, model=model)
    return build_challenge_record(request, decision)


def _forged_challenge(
    model,
    *,
    basis=CHALLENGE_EVIDENCE,
    target_finding_id="FD-1",
    request_revision=None,
    actor=None,
    evidence=(),
    evidence_relevance="the evidence states the same section",
    calculation=None,
    calculation_inputs=(),
    calculation_defect=None,
    applicability_basis=None,
    identity_basis=None,
    identity_evidence=(),
    authority_reference=None,
    challenger_value=None,
    parent_challenge_id=None,
    depth=1,
    request_target_field=None,
    decision_overrides=None,
    record_overrides=None,
):
    """Build a record with a forged accepted decision, bypassing the policy."""
    target = next(
        item for item in model.findings
        if item.finding_id == target_finding_id)
    request = ChallengeRequest(
        project_id="P1",
        project_revision=(
            model.revision if request_revision is None else request_revision),
        target_finding_id=target.finding_id,
        target_entity_id=target.entity_id,
        target_field=(
            target.field if request_target_field is None
            else request_target_field),
        basis=basis,
        statement="forged challenge",
        actor=actor or ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2",
            engine_version="1.0"),
        evidence=tuple(evidence),
        evidence_relevance=evidence_relevance,
        calculation=calculation,
        calculation_inputs=tuple(calculation_inputs),
        calculation_defect=calculation_defect,
        applicability_basis=applicability_basis,
        identity_basis=identity_basis,
        identity_evidence=tuple(identity_evidence),
        authority_reference=authority_reference,
        challenger_value=challenger_value,
        parent_challenge_id=parent_challenge_id)
    values = dict(
        accepted=True,
        code=CHALLENGE_ACCEPTED,
        statement=f"{basis} challenge accepted for investigation.",
        challenge_id=request.challenge_id,
        depth=depth,
        dedupe_key=request.dedupe_key,
        target_entity_id=target.entity_id,
        target_field=target.field,
        target_revision=target.project_revision)
    if decision_overrides:
        values.update(decision_overrides)
    decision = ChallengeDecision(**values)
    record = build_challenge_record(request, decision)
    if record_overrides:
        record = dataclasses.replace(record, **record_overrides)
    return record


def _case(model, *, cause=DESIGN_SOURCE_CONFLICT):
    return ContradictionCase.from_contradiction(
        model.contradictions[0], model=model, cause=cause)


# --------------------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------------------
def test_ledger_from_model_is_deterministic_and_json_serializable():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    assert state.revision == 0
    mapping = state.as_mapping()
    assert mapping == state.as_mapping()
    json.dumps(mapping, sort_keys=True)
    assert mapping["challenges"] == []
    assert mapping["contradiction_cases"] == []
    assert mapping["audit_events"] == []


def test_ledger_rejects_broken_supersession_links():
    model = _base_model()
    challenge = _challenge(model)
    broken = dataclasses.replace(
        challenge, supersedes_challenge_id="CH-MISSING")
    with pytest.raises(InvestigationRefused):
        InvestigationDecisionState(
            project_id="P1", model=model, challenges=(broken,))


def test_ledger_rejects_case_with_unknown_challenge():
    model = _base_model()
    case = _case(model)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=0,
        reason="challenge",
        challenge_id="CH-MISSING")
    updated = case.transition(transition)
    with pytest.raises(InvestigationRefused):
        InvestigationDecisionState(
            project_id="P1", model=model,
            contradiction_cases=(updated,))


# --------------------------------------------------------------------------------------
# Atomic application
# --------------------------------------------------------------------------------------
def test_transaction_applies_challenge_and_case_in_one_revision():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    case = _case(model)
    before = model.as_mapping()
    result = apply_decision_round(
        state, challenges=(challenge,), cases=(case,))
    assert result.revision_advanced is True
    assert result.state.model.revision == 1
    assert result.state.challenges == (challenge,)
    assert result.state.contradiction_cases == (case,)
    assert result.new_event_ids
    sequences = [
        item.sequence for item in result.state.model.events]
    assert sequences == list(range(len(sequences)))
    assert result.state.model.findings == model.findings
    assert result.state.model.contradictions == model.contradictions
    assert result.state.model.evidence_inventory == model.evidence_inventory
    assert result.state.model.unresolved == model.unresolved
    # The input state and model are unchanged.
    assert state.model.as_mapping() == before
    assert state.challenges == ()


def test_transaction_is_atomic_on_late_failure():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    case = _case(model)
    bad = ContradictionTransition(
        case_id="CC-MISSING",
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=0,
        reason="unknown case",
        challenge_id=challenge.challenge_id)
    with pytest.raises(InvestigationRefused):
        apply_decision_round(
            state, challenges=(challenge,), case_transitions=(bad,))
    assert state.model.revision == 0
    assert state.challenges == ()
    assert state.contradiction_cases == ()
    assert state.model.events == model.events


def test_transaction_is_deterministic():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    case = _case(model)
    first = apply_decision_round(
        state, challenges=(challenge,), cases=(case,))
    second = apply_decision_round(
        state, challenges=(challenge,), cases=(case,))
    assert first.as_mapping() == second.as_mapping()


def test_stale_challenge_is_rejected():
    model = _model(
        (_finding("FD-1"),), revision=1)
    state = InvestigationDecisionState.from_model(model)
    target = model.findings[0]
    request = ChallengeRequest(
        project_id="P1", project_revision=0,
        target_finding_id=target.finding_id,
        target_entity_id=target.entity_id,
        target_field=target.field,
        basis=CHALLENGE_EVIDENCE,
        statement="stale",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2",
            engine_version="1.0"),
        evidence=(_new_address(),),
        evidence_relevance="new evidence")
    decision = ChallengeDecision(
        accepted=True, code=CHALLENGE_ACCEPTED, statement="seeded",
        challenge_id=request.challenge_id, depth=1,
        dedupe_key=request.dedupe_key,
        target_entity_id=target.entity_id,
        target_field=target.field,
        target_revision=target.project_revision)
    record = build_challenge_record(request, decision)
    with pytest.raises(InvestigationRefused) as exc:
        apply_decision_round(state, challenges=(record,))
    assert exc.value.code == "STALE_CHALLENGE"


def test_stale_case_transition_is_rejected():
    model = _base_model()
    case = _case(model)
    state = InvestigationDecisionState(
        project_id="P1", model=model,
        contradiction_cases=(case,))
    # The model is revision 0; a transition at revision 1 is future, and one
    # at revision 0 would be current.  Build a model at revision 1 instead.
    model_one = _model(
        model.findings, contradictions=model.contradictions, revision=1)
    case_one = _case(model_one)
    state_one = InvestigationDecisionState(
        project_id="P1", model=model_one,
        contradiction_cases=(case_one,))
    transition = ContradictionTransition(
        case_id=case_one.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=0,
        reason="stale transition",
        challenge_id="CH-1")
    with pytest.raises(InvestigationRefused) as exc:
        apply_decision_round(state_one, case_transitions=(transition,))
    assert exc.value.code == "STALE_CASE_TRANSITION"


# --------------------------------------------------------------------------------------
# Findings are never changed
# --------------------------------------------------------------------------------------
def test_challenge_never_changes_findings():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    result = apply_decision_round(state, challenges=(challenge,))
    assert result.state.model.findings == model.findings
    assert result.state.model.findings[0].status == model.findings[0].status
    assert result.state.model.findings[0].superseded_by is None


def test_cross_engine_supersession_is_rejected():
    first = _finding("FD-1", value="250x250x8 SHS", engine_id="E1")
    second = _finding("FD-2", value="250 SHS", engine_id="E2")
    third = _finding(
        "FD-3", value="250 SHS", engine_id="E3",
        supersedes=("FD-2",))
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second, third), contradiction)
    state = InvestigationDecisionState.from_model(model)
    case = _case(model)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_EVIDENCE,
        project_revision=0,
        reason="cross-engine supersession",
        resolution_finding_ids=("FD-3",))
    with pytest.raises(InvestigationRefused) as exc:
        apply_decision_round(
            state,
            cases=(case,),
            case_transitions=(transition,))
    assert exc.value.code == "CROSS_ENGINE_SUPERSESSION_FORBIDDEN"


# --------------------------------------------------------------------------------------
# Lifecycle through the transaction
# --------------------------------------------------------------------------------------
def test_evidence_resolution_preserves_original_findings():
    third = _finding("FD-3", value="250x250x8 SHS")
    model = _base_model(extra_findings=(third,))
    state = InvestigationDecisionState.from_model(model)
    case = _case(model)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_EVIDENCE,
        project_revision=0,
        reason="new admitted evidence resolves the field",
        resolution_finding_ids=("FD-3",))
    result = apply_decision_round(
        state, cases=(case,), case_transitions=(transition,))
    updated = result.state.case_by_id(case.case_id)
    assert updated.status == CASE_RESOLVED_BY_EVIDENCE
    assert updated.resolution_finding_ids == ("FD-3",)
    assert updated.original_finding_ids == ("FD-1", "FD-2")
    assert result.state.model.findings == model.findings


def test_decision_resolution_does_not_change_findings():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    case = _case(model)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_DECISION,
        project_revision=0,
        reason="a recorded decision resolves the question",
        decision_reference="DECISION-REF-1")
    result = apply_decision_round(
        state, cases=(case,), case_transitions=(transition,))
    updated = result.state.case_by_id(case.case_id)
    assert updated.status == CASE_RESOLVED_BY_DECISION
    assert updated.decision_reference == "DECISION-REF-1"
    assert updated.resolution_finding_ids == ()
    assert result.state.model.findings == model.findings


def test_case_escalation_updates_model_and_ledger():
    model = _base_model(
        status=ENGINEERING_APPROVAL_REQUIRED,
        required_authority=AUTHORITY_ENGINEER_APPROVAL)
    state = InvestigationDecisionState.from_model(model)
    case = _case(model)
    escalation = Escalation(
        project_id="P1",
        kind=ESCALATION_ENGINEERING_APPROVAL,
        affected_entities=("B17",),
        affected_fields=("section",),
        why_blocking="formal engineering approval is required",
        required_authority=AUTHORITY_ENGINEER_APPROVAL,
        project_revision=0,
        contradiction_ids=(case.contradiction_id,),
        status=ESCALATION_OPEN)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_ESCALATED,
        project_revision=0,
        reason="refer to engineering",
        escalation_id=escalation.escalation_id)
    result = apply_decision_round(
        state,
        cases=(case,),
        escalations=(escalation,),
        case_transitions=(transition,))
    updated = result.state.case_by_id(case.case_id)
    assert updated.status == CASE_ESCALATED
    assert updated.escalation_id == escalation.escalation_id
    assert escalation in result.state.model.escalations
    reference = next(
        item for item in result.state.escalation_references
        if item.escalation_id == escalation.escalation_id)
    assert reference.case_id == case.case_id
    assert result.state.model.findings == model.findings


def test_challenge_transition_history_is_preserved():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    challenge = _challenge(model)
    first = apply_decision_round(state, challenges=(challenge,))
    transition = ChallengeTransition(
        challenge_id=challenge.challenge_id,
        from_status=CHALLENGE_OPEN,
        to_status="WITHDRAWN",
        project_revision=1,
        reason="withdrawn after review")
    second = apply_decision_round(
        first.state, challenge_transitions=(transition,))
    updated = second.state.challenge_by_id(challenge.challenge_id)
    assert updated.status == "WITHDRAWN"
    assert updated.history == (transition,)
    assert updated.request == challenge.request
    assert second.state.model.findings == model.findings


def test_supersession_links_and_history():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    first = _challenge(model)
    after_first = apply_decision_round(state, challenges=(first,))
    # A second challenge at the new revision supersedes the first.
    second_request = ChallengeRequest(
        project_id="P1",
        project_revision=after_first.state.model.revision,
        target_finding_id="FD-1",
        target_entity_id="B17",
        target_field="section",
        basis=CHALLENGE_EVIDENCE,
        statement="a different new source",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E3",
            engine_version="1.0"),
        evidence=(_address(
            drawing_number="S998", page_number=2, revision="B"),),
        evidence_relevance="a different new source",
        supersedes_challenge_id=first.challenge_id)
    decision = ChallengePolicy().evaluate(
        second_request, model=after_first.state.model,
        existing_challenges=after_first.state.challenges)
    second = build_challenge_record(second_request, decision)
    result = apply_decision_round(
        after_first.state, challenges=(second,))
    old = result.state.challenge_by_id(first.challenge_id)
    new = result.state.challenge_by_id(second.challenge_id)
    assert old.status == CHALLENGE_SUPERSEDED
    assert old.superseded_by_challenge_id == second.challenge_id
    assert new.supersedes_challenge_id == first.challenge_id
    assert old.history[-1].to_status == CHALLENGE_SUPERSEDED
    assert result.state.model.findings == model.findings


def test_custom_decision_event_is_recorded():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    event = DecisionEvent(
        kind="REVISION",
        actor="COORD",
        payload={"note": "slice 1 audit"})
    result = apply_decision_round(state, events=(event,))
    assert result.revision_advanced is True
    assert result.state.model.revision == 1
    assert len(result.state.audit_events) == 1
    assert result.state.audit_events[0].kind == "REVISION"


# --------------------------------------------------------------------------------------
# Policy re-verification: forged/mismatched records cannot enter the ledger
# --------------------------------------------------------------------------------------
def _assert_not_policy_verified(call):
    with pytest.raises(InvestigationRefused) as exc:
        call()
    assert exc.value.code == "CHALLENGE_NOT_POLICY_VERIFIED"


def test_forged_evidence_without_evidence_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, evidence=(), evidence_relevance=None)
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_unadmitted_evidence_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    unadmitted = _address(
        source_id="not-registered", file_name="not-registered.pdf")
    record = _forged_challenge(model, evidence=(unadmitted,))
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_calculation_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(model, basis=CHALLENGE_CALCULATION)
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_applicability_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, basis=CHALLENGE_APPLICABILITY,
        applicability_basis="section match only")
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_identity_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(model, basis=CHALLENGE_IDENTITY)
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_authority_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(model, basis=CHALLENGE_AUTHORITY)
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_stale_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(model, basis=CHALLENGE_STALE)
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_bare_engine_disagreement_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, evidence=(), evidence_relevance=None,
        challenger_value="250 SHS")
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_duplicate_dedupe_key_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    first = _challenge(model)
    after_first = apply_decision_round(state, challenges=(first,))
    second = _forged_challenge(
        after_first.state.model, evidence=(_new_address(),))
    # The second request differs only in its statement (and therefore its
    # challenge id); its dedupe key is the same as the first challenge.
    assert second.dedupe_key == first.dedupe_key
    assert second.challenge_id != first.challenge_id
    _assert_not_policy_verified(
        lambda: apply_decision_round(
            after_first.state, challenges=(second,)))


def test_per_field_budget_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    first = _challenge(model)
    after_first = apply_decision_round(state, challenges=(first,))
    second = _forged_challenge(
        after_first.state.model,
        evidence=(_address(
            drawing_number="S998", page_number=2, revision="B"),))
    _assert_not_policy_verified(
        lambda: apply_decision_round(
            after_first.state,
            challenges=(second,),
            budget=InvestigationBudget(
                max_attempts_per_field=1,
                max_challenge_depth=10,
                max_total_requests=200)))


def test_total_budget_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    first = _challenge(model)
    after_first = apply_decision_round(state, challenges=(first,))
    second = _forged_challenge(
        after_first.state.model,
        evidence=(_address(
            drawing_number="S998", page_number=2, revision="B"),))
    _assert_not_policy_verified(
        lambda: apply_decision_round(
            after_first.state,
            challenges=(second,),
            budget=InvestigationBudget(
                max_attempts_per_field=10,
                max_challenge_depth=10,
                max_total_requests=1)))


def test_challenge_depth_budget_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    first = _challenge(model)
    after_first = apply_decision_round(state, challenges=(first,))
    child = _forged_challenge(
        after_first.state.model,
        parent_challenge_id=first.challenge_id,
        depth=2,
        evidence=(_address(
            drawing_number="S998", page_number=2, revision="B"),))
    _assert_not_policy_verified(
        lambda: apply_decision_round(
            after_first.state,
            challenges=(child,),
            budget=InvestigationBudget(
                max_attempts_per_field=10,
                max_challenge_depth=1,
                max_total_requests=200)))


def test_stale_request_revision_is_rejected():
    model = _model(
        (_finding("FD-1"), _finding("FD-2")),
        _contradiction(("FD-1", "FD-2")),
        revision=1)
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, request_revision=0,
        record_overrides={
            "created_revision": 1, "updated_revision": 1})
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_request_record_target_mismatch_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, request_target_field="grade")
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_decision_code_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, evidence=(_new_address(),),
        decision_overrides={"code": "NOT_A_POLICY_CODE"})
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_forged_decision_dedupe_key_is_rejected():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _forged_challenge(
        model, evidence=(_new_address(),),
        decision_overrides={"dedupe_key": ("bogus",)})
    _assert_not_policy_verified(
        lambda: apply_decision_round(state, challenges=(record,)))


def test_valid_policy_built_record_is_still_accepted():
    model = _base_model()
    state = InvestigationDecisionState.from_model(model)
    record = _challenge(model)
    result = apply_decision_round(state, challenges=(record,))
    stored = result.state.challenge_by_id(record.challenge_id)
    assert stored is not None
    assert stored.status == CHALLENGE_OPEN
    assert stored.decision == record.decision
    assert result.state.model.revision == 1


# --------------------------------------------------------------------------------------
# B17/ST2 regression invariants
# --------------------------------------------------------------------------------------
def test_b17_and_st2_findings_are_unchanged_by_disagreement_records():
    from tests.test_g1_6_3_real_engine_refresh import (
        B17CaseRefreshDriver,
        B17FeatureRefreshDriver,
        B17MemberRefreshDriver,
        B17_TARGET_FIELDS,
        ST2CaseRefreshDriver,
        ST2FeatureRefreshDriver,
        ST2_TARGET_FIELDS,
        _run,
    )
    from app.cad_engine.investigation_contradiction import (
        ContradictionCase as Case,
    )

    b17_run = _run(
        (B17MemberRefreshDriver(), B17FeatureRefreshDriver(),
         B17CaseRefreshDriver()),
        "B17", B17_TARGET_FIELDS + ("identity",))
    b17_model = b17_run.model
    b17_contradiction = next(
        item for item in b17_model.contradictions
        if item.field == "member_type")
    b17_case = Case.from_contradiction(
        b17_contradiction, model=b17_model, cause=DESIGN_SOURCE_CONFLICT)
    b17_state = InvestigationDecisionState.from_model(b17_model)
    b17_target = next(
        item for item in b17_model.findings
        if item.finding_id in b17_contradiction.finding_ids)
    b17_request = ChallengeRequest(
        project_id="P1",
        project_revision=b17_model.revision,
        target_finding_id=b17_target.finding_id,
        target_entity_id=b17_target.entity_id,
        target_field=b17_target.field,
        basis=CHALLENGE_EVIDENCE,
        statement="a new admitted source",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2",
            engine_version="1.0"),
        evidence=(_new_address(),),
        evidence_relevance="a new admitted source")
    b17_challenge = build_challenge_record(
        b17_request,
        ChallengePolicy().evaluate(b17_request, model=b17_model))
    b17_transition = ContradictionTransition(
        case_id=b17_case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=b17_model.revision,
        reason="a legitimate evidence challenge is open",
        challenge_id=b17_challenge.challenge_id)
    b17_after = apply_decision_round(
        b17_state,
        challenges=(b17_challenge,),
        cases=(b17_case,),
        case_transitions=(b17_transition,))
    assert b17_after.state.model.findings == b17_model.findings
    assert b17_after.state.model.field("B17", "section").status == FACT
    assert b17_after.state.model.field("B17", "section").value == "250x250x8 SHS"
    length = b17_after.state.model.field("B17", "length")
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert length.admitted is False
    grid = b17_after.state.model.field("B17", "grid_band_span_mm")
    assert grid.status == INFERENCE
    assert grid.value == 2050.0
    assert b17_after.state.model.field("B17", "member_type").status == CONFLICTED
    assert b17_after.state.model.field("B17", "quantity").status == UNRESOLVED
    for name in ("grade", "start", "end", "member_top_level",
                 "member_bottom_level", "fabrication_orientation"):
        assert b17_after.state.model.field("B17", name).status == NOT_ESTABLISHED

    st2_run = _run(
        (ST2FeatureRefreshDriver(), ST2CaseRefreshDriver()),
        "ST2", ST2_TARGET_FIELDS + ("identity",))
    st2_model = st2_run.model
    st2_contradiction = next(
        item for item in st2_model.contradictions
        if item.status == ENGINEERING_APPROVAL_REQUIRED)
    st2_case = Case.from_contradiction(
        st2_contradiction, model=st2_model, cause=DECISION_REQUIRED)
    st2_state = InvestigationDecisionState.from_model(st2_model)
    st2_target = next(
        item for item in st2_model.findings
        if item.finding_id in st2_contradiction.finding_ids)
    st2_request = ChallengeRequest(
        project_id="P1",
        project_revision=st2_model.revision,
        target_finding_id=st2_target.finding_id,
        target_entity_id=st2_target.entity_id,
        target_field=st2_target.field,
        basis=CHALLENGE_EVIDENCE,
        statement="a new admitted source",
        actor=ChallengeActor(
            actor_type=ACTOR_ENGINE, engine_id="E2",
            engine_version="1.0"),
        evidence=(_new_address(),),
        evidence_relevance="a new admitted source")
    st2_challenge = build_challenge_record(
        st2_request,
        ChallengePolicy().evaluate(st2_request, model=st2_model))
    st2_transition = ContradictionTransition(
        case_id=st2_case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=st2_model.revision,
        reason="a legitimate evidence challenge is open",
        challenge_id=st2_challenge.challenge_id)
    st2_after = apply_decision_round(
        st2_state,
        challenges=(st2_challenge,),
        cases=(st2_case,),
        case_transitions=(st2_transition,))
    assert st2_after.state.model.findings == st2_model.findings
    assert st2_after.state.model.field(
        "ST2", "stringer_cut_length").status == NOT_ESTABLISHED
    assert st2_after.state.model.field(
        "ST2", "structural_connections").status == ENGINEERING_APPROVAL_REQUIRED
    assert st2_after.state.model.field(
        "ST2", "section_ee_st2_instance_ambiguity").status == UNRESOLVED
    assert st2_after.state.model.field(
        "ST2", "stringer_project_quantity").status == UNRESOLVED
    assert st2_after.state.model.field(
        "ST2", "b6_association").status != FACT
    assert st2_after.state.model.field(
        "ST2", "stair_slope_geometry_mm").status == DERIVED
    assert st2_after.state.model.field(
        "ST2", "stair_slope_geometry_mm").value == 4768.4
