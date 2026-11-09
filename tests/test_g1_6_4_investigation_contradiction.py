"""G1.6.4 Slice 1 — contradiction case and lifecycle tests."""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import (
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.investigation_contracts import (
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_CALCULATION,
    CHALLENGE_EVIDENCE,
    CHALLENGE_IDENTITY,
    CHALLENGE_STALE,
    Contradiction,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
)
from app.cad_engine.investigation_contradiction import (
    CASE_CHALLENGE_OPEN,
    CASE_ESCALATED,
    CASE_OPEN,
    CASE_REINVESTIGATION_REQUESTED,
    CASE_RESOLVED_BY_DECISION,
    CASE_RESOLVED_BY_EVIDENCE,
    CASE_SUPERSEDED,
    CASE_UNRESOLVED,
    DECISION_REQUIRED,
    DESIGN_SOURCE_CONFLICT,
    EVIDENCE_GAP,
    ENGINE_CALCULATION_DEFECT,
    ENGINE_INTERPRETATION_DEFECT,
    IDENTITY_ASSOCIATION_DEFECT,
    ContradictionCase,
    ContradictionTransition,
    classify_contradiction,
    contradiction_case_from_model,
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


def _finding(
    finding_id,
    *,
    status=FACT,
    value="250x250x8 SHS",
    field="section",
    evidence=None,
    authority=None,
    calculation=None,
    calculation_inputs=(),
    statement="evidence-backed finding",
    applicability="DIRECT",
    conflicts=(),
):
    authority = authority or {
        FACT: AUTHORITY_SOURCE_SUPPORTED,
        DERIVED: AUTHORITY_DERIVED,
        INFERENCE: AUTHORITY_SOURCE_SUPPORTED,
        NOT_ESTABLISHED: AUTHORITY_MISSING,
        UNRESOLVED: AUTHORITY_REFERRAL,
        "CONFLICTED": AUTHORITY_CONFLICTED,
    }[status]
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    return Finding(
        project_id="P1",
        entity_id="B17",
        field=field,
        status=status,
        authority_class=authority,
        engine_id="E1",
        engine_version="1.0",
        project_revision=0,
        value=value,
        request_id=f"REQ-{finding_id}",
        finding_id=finding_id,
        evidence=tuple(evidence),
        calculation=calculation,
        calculation_inputs=tuple(calculation_inputs),
        statement=statement,
        applicability=applicability,
        conflicts=tuple(conflicts))


def _contradiction(
    finding_ids,
    *,
    status="CONFLICTED",
    field="section",
    required_authority=AUTHORITY_ENGINEER_CONFIRMATION,
    revision=0,
):
    return Contradiction(
        project_id="P1",
        entity_id="B17",
        field=field,
        finding_ids=tuple(finding_ids),
        status=status,
        required_authority=required_authority,
        statement="two admitted readings disagree",
        project_revision=revision)


def _model(findings, contradiction=None, *, revision=0):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),),
        findings=tuple(findings),
        contradictions=((contradiction,) if contradiction else ()))


def _case(model, cause=DESIGN_SOURCE_CONFLICT):
    return ContradictionCase.from_contradiction(
        model.contradictions[0], model=model, cause=cause)


# --------------------------------------------------------------------------------------
# Case construction and preservation
# --------------------------------------------------------------------------------------
def test_case_preserves_original_findings_and_snapshot():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    case = _case(model)
    assert case.status == CASE_OPEN
    assert case.original_finding_ids == ("FD-1", "FD-2")
    assert case.contradiction_id == contradiction.contradiction_id
    assert case.contradiction == contradiction
    assert case.required_authority == AUTHORITY_ENGINEER_CONFIRMATION
    assert case.created_revision == 0
    assert case.updated_revision == 0
    assert case.history == ()
    assert case.as_mapping()["original_finding_ids"] == ["FD-1", "FD-2"]


def test_case_is_deterministic():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert _case(model).as_mapping() == _case(model).as_mapping()


def test_case_requires_a_current_contradiction():
    first = _finding("FD-1")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second))
    with pytest.raises(InvestigationRefused) as exc:
        ContradictionCase.from_contradiction(
            contradiction, model=model, cause=DESIGN_SOURCE_CONFLICT)
    assert exc.value.code == "CONTRADICTION_NOT_CURRENT"


def test_case_has_no_winner_or_rank_fields():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    case = _case(_model((first, second), contradiction))
    for forbidden in ("winner", "rank", "confidence", "preferred"):
        assert not hasattr(case, forbidden)
    assert case.original_finding_ids == ("FD-1", "FD-2")


# --------------------------------------------------------------------------------------
# Cause classification
# --------------------------------------------------------------------------------------
def test_classify_design_source_conflict():
    first = _finding(
        "FD-1", value="250x250x8 SHS", evidence=(_address(),))
    second = _finding(
        "FD-2", value="250 SHS",
        evidence=(_address(
            drawing_number="S401", page_number=12, revision="E"),))
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == DESIGN_SOURCE_CONFLICT


def test_classify_engine_calculation_defect():
    first = _finding(
        "FD-1", status=DERIVED, value=380.0,
        calculation="22,880 - 22,500 = 380 mm",
        calculation_inputs=(22880.0, 22500.0, 380.0))
    second = _finding(
        "FD-2", status=DERIVED, value=390.0,
        calculation="22,880 - 22,490 = 390 mm",
        calculation_inputs=(22880.0, 22500.0, 380.0))
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == ENGINE_CALCULATION_DEFECT


def test_classify_engine_interpretation_defect():
    first = _finding(
        "FD-1", status=INFERENCE, value="250x250x8 SHS",
        applicability="INFERRED")
    second = _finding(
        "FD-2", status=INFERENCE, value="250 SHS",
        applicability="INFERRED")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == ENGINE_INTERPRETATION_DEFECT


def test_classify_identity_association_defect():
    first = _finding(
        "FD-1", status=INFERENCE, field="identity", value="B17",
        statement="section match to B17", applicability="INFERRED")
    second = _finding(
        "FD-2", status=INFERENCE, field="identity", value="B18",
        statement="repeated appearance near B17", applicability="INFERRED")
    contradiction = _contradiction(("FD-1", "FD-2"), field="identity")
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == IDENTITY_ASSOCIATION_DEFECT


def test_classify_evidence_gap():
    first = _finding(
        "FD-1", status=NOT_ESTABLISHED, value=None, evidence=())
    second = _finding(
        "FD-2", status=UNRESOLVED, value=None,
        evidence=(_address(),))
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == EVIDENCE_GAP


def test_classify_decision_required():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(
        ("FD-1", "FD-2"),
        status=ENGINEERING_APPROVAL_REQUIRED,
        required_authority=AUTHORITY_ENGINEER_APPROVAL)
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings) == DECISION_REQUIRED


@pytest.mark.parametrize(
    ("basis", "expected"),
    (
        (CHALLENGE_CALCULATION, ENGINE_CALCULATION_DEFECT),
        (CHALLENGE_IDENTITY, IDENTITY_ASSOCIATION_DEFECT),
        (CHALLENGE_APPLICABILITY, ENGINE_INTERPRETATION_DEFECT),
        (CHALLENGE_AUTHORITY, DECISION_REQUIRED),
        (CHALLENGE_STALE, EVIDENCE_GAP),
        (CHALLENGE_EVIDENCE, DESIGN_SOURCE_CONFLICT),
    ))
def test_classify_with_challenge_basis(basis, expected):
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    assert classify_contradiction(
        contradiction, model.findings,
        challenge_basis=basis) == expected


# --------------------------------------------------------------------------------------
# Lifecycle
# --------------------------------------------------------------------------------------
def _open_case():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    return _model((first, second), contradiction), _case(
        _model((first, second), contradiction))


def test_transition_open_to_challenge_open():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_CHALLENGE_OPEN,
        project_revision=1,
        reason="a legitimate evidence challenge is open",
        challenge_id="CH-1")
    updated = case.transition(transition)
    assert updated.status == CASE_CHALLENGE_OPEN
    assert updated.challenge_ids == ("CH-1",)
    assert updated.history == (transition,)
    assert updated.original_finding_ids == case.original_finding_ids


def test_transition_to_reinvestigation_requested():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_REINVESTIGATION_REQUESTED,
        project_revision=1,
        reason="the challenge requests a fresh investigation")
    updated = case.transition(transition)
    assert updated.status == CASE_REINVESTIGATION_REQUESTED
    assert updated.original_finding_ids == case.original_finding_ids


def test_transition_to_resolved_by_evidence_preserves_original():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    new = _finding("FD-3", value="250x250x8 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second, new), contradiction)
    case = _case(model)
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_EVIDENCE,
        project_revision=1,
        reason="a new admitted source resolves the disagreement",
        resolution_finding_ids=("FD-3",))
    updated = case.transition(transition)
    assert updated.status == CASE_RESOLVED_BY_EVIDENCE
    assert updated.resolution_finding_ids == ("FD-3",)
    assert updated.original_finding_ids == ("FD-1", "FD-2")
    assert updated.history == (transition,)
    assert "FD-1" in updated.original_finding_ids
    assert "FD-2" in updated.original_finding_ids


def test_transition_to_resolved_by_decision_does_not_rewrite_findings():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_DECISION,
        project_revision=1,
        reason="an authorised decision resolves the question",
        decision_reference="DECISION-REF-1")
    updated = case.transition(transition)
    assert updated.status == CASE_RESOLVED_BY_DECISION
    assert updated.decision_reference == "DECISION-REF-1"
    assert updated.resolution_finding_ids == ()
    assert updated.original_finding_ids == case.original_finding_ids


def test_transition_to_unresolved():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_UNRESOLVED,
        project_revision=1,
        reason="no legitimate resolution basis was found")
    updated = case.transition(transition)
    assert updated.status == CASE_UNRESOLVED
    assert updated.history[-1].reason == "no legitimate resolution basis was found"


def test_transition_to_escalated():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_ESCALATED,
        project_revision=1,
        reason="engineering approval is required",
        escalation_id="ES-1")
    updated = case.transition(transition)
    assert updated.status == CASE_ESCALATED
    assert updated.escalation_id == "ES-1"


def test_transition_to_superseded():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_SUPERSEDED,
        project_revision=1,
        reason="a later case supersedes this one",
        superseded_by_case_id="CC-LATER")
    updated = case.transition(transition)
    assert updated.status == CASE_SUPERSEDED
    assert updated.superseded_by_case_id == "CC-LATER"
    assert updated.original_finding_ids == case.original_finding_ids


def test_invalid_lifecycle_transition_is_refused():
    model, case = _open_case()
    with pytest.raises(InvestigationRefused) as exc:
        ContradictionTransition(
            case_id=case.case_id,
            from_status=CASE_RESOLVED_BY_EVIDENCE,
            to_status=CASE_OPEN,
            project_revision=1,
            reason="attempted reopen")
    assert exc.value.code == "CONTRADICTION_TRANSITION_REFUSED"


def test_evidence_resolution_requires_a_new_finding():
    model, case = _open_case()
    transition = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_RESOLVED_BY_EVIDENCE,
        project_revision=1,
        reason="no genuinely new finding",
        resolution_finding_ids=("FD-1",))
    with pytest.raises(InvestigationRefused):
        case.transition(transition)


def test_decision_resolution_cannot_change_findings():
    model, case = _open_case()
    with pytest.raises(InvestigationRefused) as exc:
        ContradictionTransition(
            case_id=case.case_id,
            from_status=CASE_OPEN,
            to_status=CASE_RESOLVED_BY_DECISION,
            project_revision=1,
            reason="decision resolution",
            decision_reference="DEC-1",
            resolution_finding_ids=("FD-1",))
    assert exc.value.code == "CASE_DECISION_CHANGES_FINDINGS"


def test_transition_history_is_contiguous():
    model, case = _open_case()
    first = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_OPEN,
        to_status=CASE_REINVESTIGATION_REQUESTED,
        project_revision=1,
        reason="reinvestigate")
    second = ContradictionTransition(
        case_id=case.case_id,
        from_status=CASE_REINVESTIGATION_REQUESTED,
        to_status=CASE_UNRESOLVED,
        project_revision=2,
        reason="no resolution basis")
    updated = case.transition(first).transition(second)
    assert updated.status == CASE_UNRESOLVED
    assert updated.history == (first, second)
    assert updated.original_finding_ids == case.original_finding_ids


def test_contradiction_case_from_model_convenience():
    first = _finding("FD-1", value="250x250x8 SHS")
    second = _finding("FD-2", value="250 SHS")
    contradiction = _contradiction(("FD-1", "FD-2"))
    model = _model((first, second), contradiction)
    case = contradiction_case_from_model(
        model, contradiction.contradiction_id,
        cause=DESIGN_SOURCE_CONFLICT)
    assert case.contradiction_id == contradiction.contradiction_id
    assert case.cause == DESIGN_SOURCE_CONFLICT
