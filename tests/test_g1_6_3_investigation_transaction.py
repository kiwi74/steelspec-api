"""G1.6.3 — atomic investigation-round transaction tests."""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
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
from app.cad_engine.investigation_contracts import (
    EVENT_FINDING,
    EVENT_OUTCOME,
    EVENT_REQUEST,
    EVENT_RESOLVED,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
)
from app.cad_engine.investigation_transaction import (
    RoundEvent,
    apply_investigation_round,
)
from app.cad_engine.project_structural_model import (
    EvidenceInventory,
    EvidenceInventoryEntry,
    ProjectEntity,
    ProjectModel,
    apply_finding,
    merge_field_findings,
)

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None

_AUTHORITY = {
    FACT: AUTHORITY_SOURCE_SUPPORTED,
    DERIVED: AUTHORITY_DERIVED,
    INFERENCE: AUTHORITY_SOURCE_SUPPORTED,
    UNRESOLVED: AUTHORITY_REFERRAL,
    NOT_ESTABLISHED: AUTHORITY_MISSING,
    CONFLICTED: AUTHORITY_CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED: AUTHORITY_REFERRAL,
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


def _model(*, revision=0, inventory=None, findings=(), events=()):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(
            ProjectEntity(entity_id="B17", entity_type="MEMBER"),
            ProjectEntity(entity_id="ST2", entity_type="FEATURE"),
        ),
        evidence_inventory=inventory or EvidenceInventory(),
        findings=tuple(findings),
        events=tuple(events))


def _finding(
    *,
    revision=0,
    entity_id="B17",
    field="section",
    status=FACT,
    value="250x250x8 SHS",
    unit=None,
    engine_id="E1",
    engine_version="1.0",
    authority=None,
    evidence=None,
    request_id="REQ-1",
    statement="evidence-backed finding",
    **overrides,
):
    if authority is None:
        authority = _AUTHORITY[status]
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    values = dict(
        project_id="P1",
        entity_id=entity_id,
        field=field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version=engine_version,
        project_revision=revision,
        value=value,
        unit=unit,
        request_id=request_id,
        evidence=evidence,
        statement=statement,
        **overrides)
    return Finding(**values)


# --------------------------------------------------------------------------------------
# Equivalence and multi-finding atomicity
# --------------------------------------------------------------------------------------
def test_single_finding_transaction_matches_apply_finding():
    model = _model()
    finding = _finding()
    expected = apply_finding(model, finding)
    result = apply_investigation_round(model, findings=(finding,))
    assert result.revision_advanced is True
    assert result.model == expected
    assert result.applied_finding_ids == (finding.finding_id,)
    assert result.model.revision == 1
    assert result.model.field("B17", "section").status == FACT


def test_multiple_findings_apply_atomically_at_one_revision():
    model = _model()
    first = _finding()
    second = _finding(field="grade", value="Grade 350")
    result = apply_investigation_round(model, findings=(second, first))
    assert result.model.revision == 1
    assert result.model.field("B17", "section").status == FACT
    assert result.model.field("B17", "grade").status == FACT
    assert result.applied_finding_ids == tuple(sorted(
        (first.finding_id, second.finding_id)))
    assert [item.sequence for item in result.model.events] == [0, 1]
    assert [item.kind for item in result.model.events] == [
        EVENT_FINDING, EVENT_FINDING]


def test_late_failure_leaves_input_model_unchanged():
    model = _model()
    before = model.as_mapping()
    valid = _finding()
    invalid = _finding(
        field="grade", input_finding_ids=("FD-MISSING",))
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(model, findings=(valid, invalid))
    assert exc.value.code == "UNKNOWN_INPUT_FINDING"
    assert model.as_mapping() == before


def test_empty_transaction_returns_the_same_model():
    model = _model()
    result = apply_investigation_round(model, findings=())
    assert result.model is model
    assert result.revision_advanced is False
    assert result.new_events == ()


def test_transaction_is_idempotent_for_duplicate_findings():
    finding = _finding()
    model = _model(findings=(finding,))
    result = apply_investigation_round(model, findings=(finding,))
    assert result.revision_advanced is False
    assert result.model is model
    assert result.applied_finding_ids == ()

    once = apply_investigation_round(_model(), findings=(finding, finding))
    assert once.applied_finding_ids == (finding.finding_id,)
    assert once.model.revision == 1


# --------------------------------------------------------------------------------------
# Staleness, references and supersession
# --------------------------------------------------------------------------------------
def test_stale_finding_is_refused():
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(
            _model(revision=1), findings=(_finding(revision=0),))
    assert exc.value.code == "STALE_FINDING"


def test_unknown_input_finding_is_refused():
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(
            _model(), findings=(_finding(
                input_finding_ids=("FD-MISSING",)),))
    assert exc.value.code == "UNKNOWN_INPUT_FINDING"


def test_input_dependency_cycle_is_refused():
    base = _finding()
    first = _finding(
        field="section",
        input_finding_ids=(),
        request_id="REQ-A")
    second = _finding(
        field="grade",
        input_finding_ids=(first.finding_id,),
        request_id="REQ-B")
    first_with_back_edge = _finding(
        field="section",
        input_finding_ids=(second.finding_id,),
        request_id="REQ-A")
    # input_finding_ids is deliberately outside the finding identity, so the
    # back-edge has the same id as the first finding.
    assert first_with_back_edge.finding_id == first.finding_id
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(
            _model(), findings=(first_with_back_edge, second))
    assert exc.value.code == "INPUT_DEPENDENCY_CYCLE"


def test_same_batch_supersession_is_refused():
    first = _finding(value="250x250x8 SHS")
    second = _finding(
        value="250 SHS", supersedes=(first.finding_id,), request_id="REQ-2")
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(_model(), findings=(first, second))
    assert exc.value.code == "SAME_BATCH_SUPERSESSION"


def test_supersession_marks_history_and_updates_field():
    model = _model()
    first = _finding()
    after_first = apply_finding(model, first)
    second = _finding(
        revision=1,
        value="250 SHS",
        request_id="REQ-2",
        supersedes=(first.finding_id,))
    result = apply_investigation_round(after_first, findings=(second,))
    assert result.model.revision == 2
    assert result.superseded_finding_ids == (first.finding_id,)
    field = result.model.field("B17", "section")
    assert field.status == FACT
    assert field.value == "250 SHS"
    old = next(
        item for item in result.model.findings
        if item.finding_id == first.finding_id)
    assert old.superseded_by == second.finding_id


def test_unknown_superseded_finding_is_refused():
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(
            _model(), findings=(_finding(supersedes=("FD-MISSING",)),))
    assert exc.value.code == "UNKNOWN_SUPERSEDED_FINDING"


def test_supersession_scope_mismatch_is_refused():
    model = _model()
    first = _finding(field="section")
    after_first = apply_finding(model, first)
    second = _finding(
        revision=1, field="grade", value="Grade 350",
        request_id="REQ-2", supersedes=(first.finding_id,))
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(after_first, findings=(second,))
    assert exc.value.code == "SUPERSESSION_SCOPE_MISMATCH"


def test_cross_engine_supersession_is_refused():
    model = _model()
    first = _finding(engine_id="E1")
    after_first = apply_finding(model, first)
    second = _finding(
        revision=1, engine_id="E2", value="250 SHS",
        request_id="REQ-2", supersedes=(first.finding_id,))
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(after_first, findings=(second,))
    assert exc.value.code == "CROSS_ENGINE_SUPERSESSION_FORBIDDEN"


# --------------------------------------------------------------------------------------
# Merge semantics
# --------------------------------------------------------------------------------------
def test_different_engine_disagreement_creates_a_contradiction():
    first = _finding(engine_id="E1", value="250x250x8 SHS")
    second = _finding(engine_id="E2", value="250 SHS")
    result = apply_investigation_round(
        _model(), findings=(first, second))
    field = result.model.field("B17", "section")
    assert field.status == CONFLICTED
    assert field.value is None
    assert result.model.contradictions
    assert result.model.contradictions[0].status == CONFLICTED
    assert result.new_contradiction_ids
    assert "B17.section" in result.model.unresolved
    assert set(field.fact_finding_ids) == {
        first.finding_id, second.finding_id}


def test_fact_and_inference_preserved_separately():
    fact = _finding(engine_id="E1", value="250x250x8 SHS")
    inference = _finding(
        engine_id="E2", status=INFERENCE, value="250x250x8 SHS",
        request_id="REQ-2")
    result = apply_investigation_round(
        _model(), findings=(fact, inference))
    field = result.model.field("B17", "section")
    assert field.status == FACT
    assert field.fact_finding_ids == (fact.finding_id,)
    assert field.inference_finding_ids == (inference.finding_id,)
    assert field.inference_corroborates_fact is False


def test_two_inferences_never_become_fact():
    first = _finding(
        engine_id="E1", status=INFERENCE, value="250 SHS")
    second = _finding(
        engine_id="E2", status=INFERENCE, value="250 SHS",
        request_id="REQ-2")
    result = apply_investigation_round(
        _model(), findings=(first, second))
    field = result.model.field("B17", "section")
    assert field.status == INFERENCE
    assert field.value == "250 SHS"
    assert field.fact_finding_ids == ()


def test_unit_conflict_is_conflicted():
    first = _finding(engine_id="E1", value=380.0, unit="mm")
    second = _finding(
        engine_id="E2", value=0.38, unit="m", request_id="REQ-2")
    result = apply_investigation_round(
        _model(), findings=(first, second))
    field = result.model.field("B17", "section")
    assert field.status == CONFLICTED
    assert field.value is None


def test_merge_equivalence_with_public_merge_primitive():
    first = _finding(engine_id="E1", value="250x250x8 SHS")
    second = _finding(
        engine_id="E2", status=INFERENCE, value="250x250x8 SHS",
        request_id="REQ-2")
    merged = merge_field_findings("B17", "section", (first, second))
    result = apply_investigation_round(
        _model(), findings=(first, second))
    assert result.model.field("B17", "section").as_mapping() == (
        merged.as_mapping())


# --------------------------------------------------------------------------------------
# Authority restrictions
# --------------------------------------------------------------------------------------
def test_transaction_rejects_human_confirmation_authority():
    finding = _finding(
        status=INFERENCE,
        authority=AUTHORITY_ENGINEER_CONFIRMATION)
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(_model(), findings=(finding,))
    assert exc.value.code == "FINDING_AUTHORITY_FORBIDDEN"


# --------------------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------------------
def test_round_events_are_appended_in_deterministic_order():
    model = _model()
    finding = _finding()
    events = (
        RoundEvent(
            EVENT_REQUEST, "COORD",
            payload={
                "request_id": finding.request_id,
                "entity_id": "B17",
                "field": "section",
            }),
        RoundEvent(
            EVENT_RESOLVED, "COORD",
            payload={
                "entity_id": "B17",
                "field": "section",
                "outcome": "RESOLVED",
            }),
    )
    result = apply_investigation_round(
        model, findings=(finding,), events=events)
    assert [item.sequence for item in result.model.events] == [0, 1, 2]
    assert [item.kind for item in result.model.events] == [
        EVENT_FINDING, EVENT_REQUEST, EVENT_RESOLVED]
    assert result.model.outcome_for("B17", "section") == "RESOLVED"


def test_round_event_finding_is_refused():
    with pytest.raises(InvestigationRefused) as exc:
        RoundEvent(EVENT_FINDING, "COORD", payload={})
    assert exc.value.code == "USE_TRANSACTION_FINDING_EVENT"


def test_round_event_outcome_is_validated():
    with pytest.raises(InvestigationRefused) as exc:
        RoundEvent(EVENT_OUTCOME, "COORD", payload={"outcome": "NOPE"})
    assert exc.value.code == "ROUND_EVENT_OUTCOME_INVALID"
    with pytest.raises(InvestigationRefused) as exc:
        RoundEvent(
            EVENT_RESOLVED, "COORD",
            payload={"outcome": "ESCALATED"})
    assert exc.value.code == "ROUND_EVENT_OUTCOME_INVALID"


def test_event_only_round_advances_one_revision():
    model = _model()
    event = RoundEvent(
        EVENT_REQUEST, "COORD", payload={"request_id": "REQ-1"})
    result = apply_investigation_round(model, events=(event,))
    assert result.model.revision == 1
    assert result.applied_finding_ids == ()
    assert len(result.new_events) == 1


# --------------------------------------------------------------------------------------
# Evidence inventory
# --------------------------------------------------------------------------------------
def test_evidence_inventory_replacement_is_atomic():
    address = _address()
    model = _model(inventory=EvidenceInventory((
        EvidenceInventoryEntry(address=address, state="UNEXAMINED"),)))
    finding = _finding()
    replacement = EvidenceInventory((
        EvidenceInventoryEntry(
            address=address, state="EXAMINED",
            examined_by=finding.engine_id,
            finding_ids=(finding.finding_id,)),))
    result = apply_investigation_round(
        model, findings=(finding,), evidence_inventory=replacement)
    entry = result.model.evidence_inventory.examined[0]
    assert entry.address.address_id == address.address_id
    assert entry.examined_by == finding.engine_id
    assert entry.finding_ids == (finding.finding_id,)
    assert result.model.revision == 1


def test_evidence_not_in_inventory_is_refused():
    other = _address(drawing_number="S999", page_number=9)
    model = _model(inventory=EvidenceInventory((
        EvidenceInventoryEntry(address=other, state="UNEXAMINED"),)))
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(model, findings=(_finding(),))
    assert exc.value.code == "EVIDENCE_NOT_IN_INVENTORY"


def test_not_present_evidence_is_refused():
    address = _address()
    model = _model(inventory=EvidenceInventory((
        EvidenceInventoryEntry(
            address=address, state="NOT_PRESENT",
            note="not in the admitted set"),)))
    with pytest.raises(InvestigationRefused) as exc:
        apply_investigation_round(model, findings=(_finding(),))
    assert exc.value.code == "EVIDENCE_STATE_CONFLICT"


# --------------------------------------------------------------------------------------
# Immutability
# --------------------------------------------------------------------------------------
def test_input_model_and_findings_are_not_mutated():
    model = _model()
    finding = _finding()
    before_model = model.as_mapping()
    before_finding = finding.as_mapping()
    apply_investigation_round(model, findings=(finding,))
    assert model.as_mapping() == before_model
    assert finding.as_mapping() == before_finding
    assert model.revision == 0
