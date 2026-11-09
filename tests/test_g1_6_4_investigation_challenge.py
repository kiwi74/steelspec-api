"""G1.6.4 Slice 1 — challenge protocol tests."""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import FACT
from app.cad_engine.investigation_challenge import (
    ACTOR_ENGINE,
    ACTOR_HUMAN,
    CHALLENGE_ACCEPTED,
    CHALLENGE_OPEN,
    CHALLENGE_REJECTED,
    CHALLENGE_SUPERSEDED,
    CHALLENGE_WITHDRAWN,
    ChallengeActor,
    ChallengeDecision,
    ChallengePolicy,
    ChallengeRecord,
    ChallengeRequest,
    ChallengeTransition,
    build_challenge_record,
)
from app.cad_engine.investigation_contracts import (
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_CALCULATION,
    CHALLENGE_EVIDENCE,
    CHALLENGE_IDENTITY,
    CHALLENGE_STALE,
    Challenge,
    EvidenceAddress,
    Finding,
    InvestigationBudget,
    InvestigationRefused,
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
        drawing_number="S401", page_number=12, revision="E",
        annotation_reference="A-401-38")


def _finding(
    *,
    finding_id="",
    entity_id="B17",
    field="section",
    status=FACT,
    value="250x250x8 SHS",
    revision=0,
    evidence=None,
    superseded_by=None,
    engine_id="E1",
):
    return Finding(
        project_id="P1",
        entity_id=entity_id,
        field=field,
        status=status,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        engine_id=engine_id,
        engine_version="1.0",
        project_revision=revision,
        value=value,
        request_id="REQ-1",
        finding_id=finding_id,
        evidence=tuple(evidence or (_address(),)),
        statement="evidence-backed finding",
        superseded_by=superseded_by)


def _model(*, findings=None, revision=0):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(
            ProjectEntity(entity_id="B17", entity_type="MEMBER"),
            ProjectEntity(entity_id="ST2", entity_type="FEATURE")),
        findings=tuple(findings or (_finding(),)))


def _engine_actor(engine_id="E2"):
    return ChallengeActor(
        actor_type=ACTOR_ENGINE,
        engine_id=engine_id,
        engine_version="1.0")


def _human_actor(
    *,
    role="ENGINEER",
    authority=AUTHORITY_ENGINEER_CONFIRMATION,
    identity="human-1",
    identity_status="AUTHENTICATED_WORKSPACE_MEMBER",
):
    return ChallengeActor(
        actor_type=ACTOR_HUMAN,
        human_identity=identity,
        human_role=role,
        identity_status=identity_status,
        authority_basis=authority)


def _request(
    *,
    basis=CHALLENGE_EVIDENCE,
    target_finding_id="",
    revision=0,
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
    challenge_id="",
    target_entity_id="B17",
    target_field="section",
):
    return ChallengeRequest(
        project_id="P1",
        project_revision=revision,
        target_finding_id=target_finding_id,
        target_entity_id=target_entity_id,
        target_field=target_field,
        basis=basis,
        statement="challenge statement",
        actor=actor or _engine_actor(),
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
        parent_challenge_id=parent_challenge_id,
        challenge_id=challenge_id)


def _evaluate(request, model, *, existing=(), budget=None):
    return ChallengePolicy().evaluate(
        request, model=model, existing_challenges=existing, budget=budget)


def _record(request, model, *, existing=(), budget=None, case_id=None):
    decision = _evaluate(request, model, existing=existing, budget=budget)
    return build_challenge_record(
        request, decision, contradiction_case_id=case_id)


# --------------------------------------------------------------------------------------
# Legitimate bases
# --------------------------------------------------------------------------------------
def test_engine_evidence_challenge_with_new_evidence_is_accepted():
    model = _model()
    target = model.findings[0]
    request = _request(
        target_finding_id=target.finding_id,
        evidence=(_new_address(),))
    decision = _evaluate(request, model)
    assert decision.accepted is True
    assert decision.code == CHALLENGE_ACCEPTED
    assert decision.target_entity_id == "B17"
    assert decision.target_field == "section"
    record = build_challenge_record(request, decision)
    assert record.status == CHALLENGE_OPEN
    assert record.challenge_id == request.challenge_id
    assert record.core_challenge is not None
    assert isinstance(record.core_challenge, Challenge)
    assert record.core_challenge.target_finding_id == target.finding_id


def test_human_evidence_challenge_is_accepted():
    model = _model()
    request = _request(
        target_finding_id=model.findings[0].finding_id,
        actor=_human_actor(authority=AUTHORITY_SOURCE_SUPPORTED),
        evidence=(_new_address(),))
    assert _evaluate(request, model).accepted is True


def test_calculation_challenge_with_counter_calculation_is_accepted():
    model = _model()
    request = _request(
        basis=CHALLENGE_CALCULATION,
        target_finding_id=model.findings[0].finding_id,
        calculation="22,880 - 22,500 = 380 mm",
        calculation_inputs=(22880.0, 22500.0, 380.0))
    assert _evaluate(request, model).accepted is True


def test_calculation_challenge_with_defect_is_accepted():
    model = _model()
    request = _request(
        basis=CHALLENGE_CALCULATION,
        target_finding_id=model.findings[0].finding_id,
        calculation_defect="the calculation omits the member thickness")
    assert _evaluate(request, model).accepted is True


def test_applicability_challenge_with_source_scope_basis_is_accepted():
    model = _model()
    request = _request(
        basis=CHALLENGE_APPLICABILITY,
        target_finding_id=model.findings[0].finding_id,
        applicability_basis="detail 38 on S401 page 12 is the cited source")
    assert _evaluate(request, model).accepted is True


def test_identity_challenge_with_explicit_evidence_is_accepted():
    model = _model()
    request = _request(
        basis=CHALLENGE_IDENTITY,
        target_finding_id=model.findings[0].finding_id,
        identity_basis="printed mark B17 in the S101 schedule",
        identity_evidence=(_new_address(),))
    assert _evaluate(request, model).accepted is True


def test_authority_challenge_with_human_engineer_is_accepted():
    model = _model()
    request = _request(
        basis=CHALLENGE_AUTHORITY,
        target_finding_id=model.findings[0].finding_id,
        actor=_human_actor(
            role="ENGINEER", authority=AUTHORITY_ENGINEER_CONFIRMATION),
        authority_reference="ENG-CONF-001")
    assert _evaluate(request, model).accepted is True


def test_stale_challenge_with_revision_gap_is_accepted():
    model = _model(revision=1)
    request = _request(
        basis=CHALLENGE_STALE,
        target_finding_id=model.findings[0].finding_id,
        revision=1)
    assert _evaluate(request, model).accepted is True


# --------------------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------------------
def test_evidence_challenge_without_evidence_is_refused():
    model = _model()
    decision = _evaluate(
        _request(target_finding_id=model.findings[0].finding_id), model)
    assert decision.accepted is False
    assert decision.code == "CHALLENGE_EVIDENCE_REQUIRED"


def test_evidence_challenge_without_relevance_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(_new_address(),),
            evidence_relevance=None),
        model)
    assert decision.code == "CHALLENGE_EVIDENCE_RELEVANCE_REQUIRED"


def test_evidence_already_examined_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(_address(),)),
        model)
    assert decision.code == "CHALLENGE_EVIDENCE_ALREADY_EXAMINED"


def test_unadmitted_evidence_is_refused():
    model = _model()
    unadmitted = _address(
        source_id="not-registered", file_name="not-registered.pdf")
    decision = _evaluate(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(unadmitted,)),
        model)
    assert decision.code == "CHALLENGE_EVIDENCE_NOT_ADMITTED"


def test_calculation_challenge_without_basis_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_CALCULATION,
            target_finding_id=model.findings[0].finding_id),
        model)
    assert decision.code == "CHALLENGE_CALCULATION_REQUIRED"


def test_section_match_is_not_an_applicability_basis():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_APPLICABILITY,
            target_finding_id=model.findings[0].finding_id,
            applicability_basis="section match only"),
        model)
    assert decision.code == "CHALLENGE_APPLICABILITY_BASIS_REQUIRED"


def test_identity_challenge_without_evidence_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_IDENTITY,
            target_finding_id=model.findings[0].finding_id,
            identity_basis="printed mark B17"),
        model)
    assert decision.code == "CHALLENGE_IDENTITY_EVIDENCE_REQUIRED"


def test_identity_observation_only_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_IDENTITY,
            target_finding_id=model.findings[0].finding_id,
            identity_basis="section match only",
            identity_evidence=(_new_address(),)),
        model)
    assert decision.code == "IDENTITY_OBSERVATION_IS_NOT_EVIDENCE"


def test_engine_authority_challenge_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_AUTHORITY,
            target_finding_id=model.findings[0].finding_id,
            authority_reference="REF"),
        model)
    assert decision.code == "CHALLENGE_AUTHORITY_REQUIRES_HUMAN"


def test_fabricator_authority_challenge_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_AUTHORITY,
            target_finding_id=model.findings[0].finding_id,
            actor=_human_actor(
                role="FABRICATOR",
                authority=AUTHORITY_FABRICATOR_INTERPRETATION),
            authority_reference="FAB-1"),
        model)
    assert decision.code == "CHALLENGE_AUTHORITY_INVALID"


def test_stale_challenge_without_revision_gap_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            basis=CHALLENGE_STALE,
            target_finding_id=model.findings[0].finding_id),
        model)
    assert decision.code == "CHALLENGE_NOT_STALE"


def test_unknown_target_is_refused():
    model = _model()
    decision = _evaluate(
        _request(
            target_finding_id="FD-MISSING",
            target_entity_id=None,
            target_field=None,
            evidence=(_new_address(),)),
        model)
    assert decision.code == "UNKNOWN_FINDING"


def test_superseded_target_is_refused():
    first = _finding(finding_id="FD-FIRST")
    second = _finding(finding_id="FD-SECOND", value="250 SHS")
    first = dataclasses.replace(first, superseded_by=second.finding_id)
    model = _model(findings=(first, second))
    decision = _evaluate(
        _request(
            target_finding_id=first.finding_id,
            evidence=(_new_address(),)),
        model)
    assert decision.code == "TARGET_SUPERSEDED"


def test_engine_disagreement_alone_is_not_a_challenge():
    model = _model()
    decision = _evaluate(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(),
            challenger_value="250 SHS"),
        model)
    assert decision.code == "DISAGREEMENT_IS_NOT_A_CHALLENGE"


def test_duplicate_challenge_is_refused():
    model = _model()
    request = _request(
        target_finding_id=model.findings[0].finding_id,
        evidence=(_new_address(),))
    first = _record(request, model)
    second = _evaluate(request, model, existing=(first,))
    assert second.code == "DUPLICATE_CHALLENGE"


def test_challenge_cycle_is_refused():
    model = _model()
    target = model.findings[0]
    request_a = _request(
        target_finding_id=target.finding_id,
        evidence=(_new_address(),),
        challenge_id="CH-A",
        parent_challenge_id="CH-B")
    request_b = _request(
        target_finding_id=target.finding_id,
        evidence=(_new_address(),),
        challenge_id="CH-B",
        parent_challenge_id="CH-A")
    decision_a = ChallengeDecision(
        accepted=True, code=CHALLENGE_ACCEPTED, statement="seeded",
        challenge_id=request_a.challenge_id, depth=1,
        dedupe_key=request_a.dedupe_key,
        target_entity_id="B17", target_field="section",
        target_revision=0)
    decision_b = ChallengeDecision(
        accepted=True, code=CHALLENGE_ACCEPTED, statement="seeded",
        challenge_id=request_b.challenge_id, depth=1,
        dedupe_key=request_b.dedupe_key,
        target_entity_id="B17", target_field="section",
        target_revision=0)
    record_a = build_challenge_record(request_a, decision_a)
    record_b = build_challenge_record(request_b, decision_b)
    new_request = _request(
        target_finding_id=target.finding_id,
        evidence=(_address(annotation_reference="NEW-1"),),
        parent_challenge_id=record_a.challenge_id)
    decision = _evaluate(
        new_request, model, existing=(record_a, record_b))
    assert decision.code == "CHALLENGE_CYCLE"


def test_challenge_depth_is_bounded():
    model = _model()
    target = model.findings[0]
    request = _request(
        target_finding_id=target.finding_id,
        evidence=(_new_address(),))
    parent = _record(request, model)
    child_request = _request(
        target_finding_id=target.finding_id,
        evidence=(_address(annotation_reference="NEW-2"),),
        parent_challenge_id=parent.challenge_id)
    decision = _evaluate(
        child_request, model,
        existing=(parent,),
        budget=InvestigationBudget(max_challenge_depth=1))
    assert decision.code == "CHALLENGE_DEPTH_EXCEEDED"


def test_challenge_field_budget_is_bounded():
    model = _model()
    target = model.findings[0]
    first = _record(
        _request(
            target_finding_id=target.finding_id,
            evidence=(_new_address(),)),
        model)
    second_request = _request(
        target_finding_id=target.finding_id,
        evidence=(_address(
            drawing_number="S999", page_number=1, revision="A"),))
    decision = _evaluate(
        second_request, model, existing=(first,),
        budget=InvestigationBudget(max_attempts_per_field=1))
    assert decision.code == "CHALLENGE_BUDGET_EXHAUSTED"


def test_challenge_total_budget_is_bounded():
    model = _model()
    target = model.findings[0]
    first = _record(
        _request(
            target_finding_id=target.finding_id,
            evidence=(_new_address(),)),
        model)
    second_request = _request(
        target_finding_id=target.finding_id,
        evidence=(_address(
            drawing_number="S999", page_number=1, revision="A"),))
    decision = _evaluate(
        second_request, model, existing=(first,),
        budget=InvestigationBudget(
            max_total_requests=1, max_challenge_depth=10))
    assert decision.code == "CHALLENGE_BUDGET_EXHAUSTED"


# --------------------------------------------------------------------------------------
# No finding mutation / contract preservation / determinism
# --------------------------------------------------------------------------------------
def test_challenge_does_not_change_the_target_finding():
    model = _model()
    before = model.as_mapping()
    target = model.findings[0]
    record = _record(
        _request(
            target_finding_id=target.finding_id,
            evidence=(_new_address(),)),
        model)
    assert record.status == CHALLENGE_OPEN
    assert model.as_mapping() == before
    assert model.findings[0].status == target.status
    assert model.findings[0].superseded_by is None


def test_core_challenge_is_only_for_engine_actors():
    model = _model()
    engine_record = _record(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(_new_address(),)),
        model)
    human_record = _record(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(_new_address(),),
            actor=_human_actor(authority=AUTHORITY_SOURCE_SUPPORTED)),
        model)
    assert isinstance(engine_record.core_challenge, Challenge)
    assert human_record.core_challenge is None


def test_challenge_record_is_deterministic():
    model = _model()
    request = _request(
        target_finding_id=model.findings[0].finding_id,
        evidence=(_new_address(),))
    first = _record(request, model)
    second = _record(request, model)
    assert first.challenge_id == second.challenge_id
    assert first.as_mapping() == second.as_mapping()


def test_challenge_transition_preserves_history():
    model = _model()
    record = _record(
        _request(
            target_finding_id=model.findings[0].finding_id,
            evidence=(_new_address(),)),
        model)
    transition = ChallengeTransition(
        challenge_id=record.challenge_id,
        from_status=CHALLENGE_OPEN,
        to_status=CHALLENGE_WITHDRAWN,
        project_revision=1,
        reason="duplicate investigation requested elsewhere")
    updated = record.transition(transition)
    assert updated.status == CHALLENGE_WITHDRAWN
    assert updated.history == (transition,)
    assert updated.request == record.request
    assert updated.dedupe_key == record.dedupe_key
    assert updated.as_mapping()["history"] == [transition.as_mapping()]
