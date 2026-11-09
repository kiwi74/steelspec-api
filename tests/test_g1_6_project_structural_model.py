"""G1.6.1 — revisioned project model tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_CONFLICTED,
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
from app.cad_engine.investigation_contracts import (
    ALIAS_EXPLICIT_PRINTED,
    ALIAS_NOT_AUTHORISED,
    ALIAS_PRINTED_MARK,
    ALIAS_SECTION_MATCH,
    ESCALATION_DESIGN_FACT,
    EVENT_ESCALATION,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_FINDING,
    Finding,
    InvestigationEvent,
    InvestigationRefused,
    EvidenceAddress,
    EntityAlias,
    Contradiction,
    Escalation,
)
from app.cad_engine.project_structural_model import (
    EvidenceInventory,
    EvidenceInventoryEntry,
    ProjectEntity,
    ProjectField,
    ProjectModel,
    apply_event,
    apply_finding,
    history_digest,
    merge_field_findings,
    model_digest,
)

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
A1_REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id(
    "a006-design-architectural-a1-160318")
assert REGISTERED is not None and A1_REGISTERED is not None


def _address(registered=REGISTERED, drawing="S101", page=4, revision="F"):
    return EvidenceAddress(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        content_sha256=registered.content_sha256,
        drawing_number=drawing,
        page_number=page,
        revision=revision)


def _finding(
    *,
    status: str = FACT,
    value="250x250x8 SHS",
    revision: int = 0,
    entity_id: str = "B17",
    field: str = "section",
    project_id: str = "P1",
    authority=None,
    evidence=None,
    calculation=None,
    inputs=(),
    conflicts=(),
    statement="finding",
    engine_id="E",
    engine_version="1",
    request_id="REQ-1",
    finding_id="",
    supersedes=(),
    superseded_by=None,
):
    if authority is None:
        authority = {
            FACT: AUTHORITY_SOURCE_SUPPORTED,
            DERIVED: AUTHORITY_DERIVED,
            INFERENCE: AUTHORITY_AI_AWAITING_REVIEW,
            NOT_ESTABLISHED: AUTHORITY_MISSING,
            CONFLICTED: AUTHORITY_CONFLICTED,
            ENGINEERING_APPROVAL_REQUIRED: AUTHORITY_REFERRAL,
        }[status]
    if evidence is None:
        evidence = () if status == NOT_ESTABLISHED else (_address(),)
    return Finding(
        project_id=project_id,
        entity_id=entity_id,
        field=field,
        status=status,
        authority_class=authority,
        engine_id=engine_id,
        engine_version=engine_version,
        project_revision=revision,
        value=value,
        request_id=request_id,
        finding_id=finding_id,
        evidence=evidence,
        calculation=calculation,
        calculation_inputs=inputs,
        conflicts=conflicts,
        statement=statement,
        supersedes=supersedes,
        superseded_by=superseded_by)


def _not_established_field(field="length"):
    return ProjectField(
        field=field, value=None, unit=None, status=NOT_ESTABLISHED,
        statement="no admitted evidence establishes this field.",
        authority_class=AUTHORITY_MISSING)


def _model(*, revision=0, entities=None, findings=(), events=(),
           contradictions=(), escalations=(), inventory=None):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=tuple(entities or (
            ProjectEntity(entity_id="B17", entity_type="MEMBER",
                          fields=(_not_established_field(),)),)),
        evidence_inventory=inventory or EvidenceInventory(),
        findings=tuple(findings),
        events=tuple(events),
        contradictions=tuple(contradictions),
        escalations=tuple(escalations))


# --------------------------------------------------------------------------------------
# ProjectField
# --------------------------------------------------------------------------------------
def test_project_field_validation():
    fact = ProjectField(
        field="section", value="250x250x8 SHS", unit=None, status=FACT,
        statement="printed",
        evidence=(_address(),), finding_ids=("F1",),
        fact_finding_ids=("F1",), authority_class=AUTHORITY_SOURCE_SUPPORTED)
    assert fact.admitted is True

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="section", value="250x250x8 SHS", unit=None, status=FACT,
            statement="printed", evidence=(), finding_ids=("F1",),
            fact_finding_ids=("F1",),
            authority_class=AUTHORITY_SOURCE_SUPPORTED)
    assert exc.value.code == "FACT_WITHOUT_SOURCE"

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="section", value="250x250x8 SHS", unit=None, status=FACT,
            statement="printed", evidence=(_address(),), finding_ids=("F1",),
            fact_finding_ids=(), authority_class=AUTHORITY_SOURCE_SUPPORTED)
    assert exc.value.code == "FACT_WITHOUT_FINDING"

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="section", value="x", unit=None, status=FACT,
            statement="printed", evidence=(_address(),), finding_ids=("F1",),
            fact_finding_ids=("F1",),
            authority_class=AUTHORITY_AI_AWAITING_REVIEW)
    assert exc.value.code == "FACT_AUTHORITY_INVALID"

    derived = ProjectField(
        field="length", value=3, unit="mm", status=DERIVED,
        statement="derived", finding_ids=("F2",),
        calculation="1 + 2 = 3", inputs=(1, 2),
        authority_class=AUTHORITY_DERIVED)
    assert derived.admitted is True

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="length", value=3, unit="mm", status=DERIVED,
            statement="derived", finding_ids=("F2",),
            calculation=None, inputs=(1, 2),
            authority_class=AUTHORITY_DERIVED)
    assert exc.value.code == "DERIVED_WITHOUT_CALCULATION"

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="length", value=1, unit=None, status=NOT_ESTABLISHED,
            statement="missing", authority_class=AUTHORITY_MISSING)
    assert exc.value.code == "NOT_ESTABLISHED_WITH_VALUE"

    with pytest.raises(InvestigationRefused) as exc:
        ProjectField(
            field="length", value=None, unit=None, status=CONFLICTED,
            statement="conflict", authority_class=AUTHORITY_CONFLICTED)
    assert exc.value.code == "CONFLICTED_WITHOUT_FINDINGS"


# --------------------------------------------------------------------------------------
# Merge semantics
# --------------------------------------------------------------------------------------
def test_merge_fact_and_inference_preserves_both():
    fact = _finding(status=FACT, value="250x250x8 SHS")
    inference = _finding(
        status=INFERENCE, value="250x250x8 SHS",
        authority=AUTHORITY_AI_AWAITING_REVIEW)
    merged = merge_field_findings("B17", "section", (fact, inference))
    assert merged.status == FACT
    assert merged.value == "250x250x8 SHS"
    assert merged.fact_finding_ids == (fact.finding_id,)
    assert merged.inference_finding_ids == (inference.finding_id,)
    assert merged.inference_corroborates_fact is False
    assert merged.evidence


def test_merge_fact_and_disagreeing_inference_is_conflicted():
    fact = _finding(status=FACT, value="250x250x8 SHS")
    inference = _finding(
        status=INFERENCE, value="250 SHS",
        authority=AUTHORITY_AI_AWAITING_REVIEW)
    merged = merge_field_findings("B17", "section", (fact, inference))
    assert merged.status == CONFLICTED
    assert merged.value is None
    assert merged.fact_finding_ids == (fact.finding_id,)
    assert merged.inference_finding_ids == (inference.finding_id,)
    assert fact.finding_id in merged.conflict_finding_ids
    assert inference.finding_id in merged.conflict_finding_ids


def test_multiple_inferences_never_become_fact():
    first = _finding(
        status=INFERENCE, value="250x250x8 SHS", engine_id="E1",
        request_id="REQ-1")
    second = _finding(
        status=INFERENCE, value="250x250x8 SHS", engine_id="E2",
        request_id="REQ-2")
    merged = merge_field_findings("B17", "section", (first, second))
    assert merged.status == INFERENCE
    assert merged.fact_finding_ids == ()
    assert merged.inference_finding_ids == tuple(sorted(
        (first.finding_id, second.finding_id)))
    assert merged.inference_corroborates_fact is False

    conflicting = _finding(
        status=INFERENCE, value="250 SHS", engine_id="E3",
        request_id="REQ-3")
    merged_conflict = merge_field_findings(
        "B17", "section", (first, conflicting))
    assert merged_conflict.status == CONFLICTED
    assert merged_conflict.value is None


def test_facts_and_derived_conflicts():
    first = _finding(status=FACT, value="250x250x8 SHS")
    second = _finding(status=FACT, value="250 SHS")
    merged = merge_field_findings("B17", "section", (first, second))
    assert merged.status == CONFLICTED

    derived_same = _finding(
        status=DERIVED, value="250x250x8 SHS",
        calculation="profile", inputs=(250, 250, 8))
    merged_same = merge_field_findings(
        "B17", "section", (first, derived_same))
    assert merged_same.status == FACT

    derived_different = _finding(
        status=DERIVED, value="250 SHS",
        calculation="profile", inputs=(250,))
    merged_different = merge_field_findings(
        "B17", "section", (first, derived_different))
    assert merged_different.status == CONFLICTED


def test_merge_without_findings_is_not_established():
    merged = merge_field_findings("B17", "length", ())
    assert merged.status == NOT_ESTABLISHED
    assert merged.value is None


# --------------------------------------------------------------------------------------
# Entity identity and aliases
# --------------------------------------------------------------------------------------
def test_entity_alias_requires_matching_entity_and_explicit_authority():
    alias = EntityAlias(
        entity_id="B17", alias_type=ALIAS_PRINTED_MARK, alias_value="B17",
        authority=ALIAS_EXPLICIT_PRINTED, evidence=_address(),
        statement="printed mark")
    entity = ProjectEntity(
        entity_id="B17", entity_type="MEMBER", aliases=(alias,))
    assert entity.aliases[0].merge_authorised is True

    with pytest.raises(InvestigationRefused) as exc:
        ProjectEntity(
            entity_id="B17", entity_type="MEMBER",
            aliases=(dataclasses.replace(alias, entity_id="OTHER"),))
    assert exc.value.code == "ENTITY_ALIAS_MISMATCH"


def test_section_match_does_not_merge_but_explicit_mark_conflict_does():
    section_alias_a = EntityAlias(
        entity_id="ST2", alias_type=ALIAS_SECTION_MATCH,
        alias_value="250PFC", authority=ALIAS_NOT_AUTHORISED,
        statement="section match only")
    section_alias_b = EntityAlias(
        entity_id="B6", alias_type=ALIAS_SECTION_MATCH,
        alias_value="250PFC", authority=ALIAS_NOT_AUTHORISED,
        statement="section match only")
    # Section matches may repeat across entities without merging.
    model = ProjectModel(
        project_id="P1", revision=0,
        entities=(
            ProjectEntity(
                entity_id="ST2", entity_type="FEATURE",
                aliases=(section_alias_a,)),
            ProjectEntity(
                entity_id="B6", entity_type="MEMBER",
                aliases=(section_alias_b,))))
    assert len(model.entities) == 2

    explicit_a = EntityAlias(
        entity_id="ST2", alias_type=ALIAS_PRINTED_MARK,
        alias_value="ST2", authority=ALIAS_EXPLICIT_PRINTED,
        evidence=_address(), statement="printed mark")
    explicit_b = EntityAlias(
        entity_id="B6", alias_type=ALIAS_PRINTED_MARK,
        alias_value="ST2", authority=ALIAS_EXPLICIT_PRINTED,
        evidence=_address(), statement="printed mark")
    with pytest.raises(InvestigationRefused) as exc:
        ProjectModel(
            project_id="P1", revision=0,
            entities=(
                ProjectEntity(
                    entity_id="ST2", entity_type="FEATURE",
                    aliases=(explicit_a,)),
                ProjectEntity(
                    entity_id="B6", entity_type="MEMBER",
                    aliases=(explicit_b,))))
    assert exc.value.code == "ALIAS_CONFLICT"


# --------------------------------------------------------------------------------------
# Revisions, stale findings and supersession
# --------------------------------------------------------------------------------------
def test_apply_finding_revision_and_stale_refusal():
    model = _model()
    finding = _finding(revision=0)
    next_model = model.apply_finding(finding)
    assert next_model.revision == 1
    assert next_model.field("B17", "section").status == FACT
    assert next_model.history_digest() != model.history_digest()
    assert next_model.model_digest() != model.model_digest()

    # Re-applying the same finding is idempotent.
    assert next_model.apply_finding(finding) == next_model

    stale = _finding(revision=0, value="another")
    with pytest.raises(InvestigationRefused) as exc:
        next_model.apply_finding(stale)
    assert exc.value.code == "STALE_FINDING"

    future = _finding(revision=2)
    with pytest.raises(InvestigationRefused) as exc:
        next_model.apply_finding(future)
    assert exc.value.code == "STALE_FINDING"

    with pytest.raises(InvestigationRefused) as exc:
        model.apply_finding(_finding(entity_id="OTHER"))
    assert exc.value.code == "UNKNOWN_ENTITY"

    with pytest.raises(InvestigationRefused) as exc:
        model.apply_finding(_finding(project_id="P2"))
    assert exc.value.code == "PROJECT_MISMATCH"


def test_supersession_preserves_history_and_updates_field():
    model = _model()
    first = _finding(revision=0, value="250x250x8 SHS")
    m1 = model.apply_finding(first)
    second = _finding(
        revision=1, value="250 SHS", supersedes=(first.finding_id,))
    m2 = m1.apply_finding(second)
    field = m2.field("B17", "section")
    assert field.status == FACT
    assert field.value == "250 SHS"
    assert field.fact_finding_ids == (second.finding_id,)
    old = next(item for item in m2.findings
               if item.finding_id == first.finding_id)
    assert old.superseded_by == second.finding_id
    assert old.evidence
    assert m2.history_digest() != m1.history_digest()

    with pytest.raises(InvestigationRefused) as exc:
        m2.apply_finding(_finding(
            revision=2, value="again", supersedes=(first.finding_id,)))
    assert exc.value.code == "ALREADY_SUPERSEDED"

    with pytest.raises(InvestigationRefused) as exc:
        m2.apply_finding(_finding(
            revision=2, value="again", supersedes=("FD-MISSING",)))
    assert exc.value.code == "UNKNOWN_SUPERSEDED_FINDING"


def test_conflict_creates_contradiction_and_unresolved_entry():
    model = _model()
    first = _finding(revision=0, value="250x250x8 SHS")
    m1 = model.apply_finding(first)
    second = _finding(revision=1, value="250 SHS")
    m2 = m1.apply_finding(second)
    field = m2.field("B17", "section")
    assert field.status == CONFLICTED
    assert field.value is None
    assert first.finding_id in field.fact_finding_ids
    assert second.finding_id in field.fact_finding_ids
    assert m2.contradictions
    contradiction = m2.contradictions[0]
    assert contradiction.status == CONFLICTED
    assert contradiction.required_authority == AUTHORITY_ENGINEER_CONFIRMATION
    assert "B17.section" in m2.unresolved


# --------------------------------------------------------------------------------------
# Events and outcomes
# --------------------------------------------------------------------------------------
def test_outcome_is_separate_from_field_status_and_escalation_is_recorded():
    model = _model()
    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "length"})
    m1 = model.apply_event(event)
    assert m1.outcome_for("B17", "length") == "EVIDENCE_EXHAUSTED"
    assert m1.field("B17", "length").status == NOT_ESTABLISHED
    assert m1.revision == 1
    assert m1.apply_event(event) == m1

    escalation = Escalation(
        project_id="P1", kind=ESCALATION_DESIGN_FACT,
        affected_entities=("B17",), affected_fields=("length",),
        why_blocking="the member length is not printed",
        required_authority=AUTHORITY_SOURCE_SUPPORTED,
        project_revision=1)
    escalation_event = InvestigationEvent(
        project_id="P1", project_revision=1, sequence=1,
        kind=EVENT_ESCALATION, actor="COORD",
        payload={"escalation_id": escalation.escalation_id})
    m2 = m1.apply_event(escalation_event, escalation=escalation)
    assert len(m2.escalations) == 1
    assert m2.revision == 2


def test_stale_and_malformed_events_are_refused():
    model = _model()
    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "length"})
    m1 = model.apply_event(event)

    stale = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=1,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "grade"})
    with pytest.raises(InvestigationRefused) as exc:
        m1.apply_event(stale)
    assert exc.value.code == "STALE_EVENT"

    wrong_sequence = InvestigationEvent(
        project_id="P1", project_revision=1, sequence=5,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "grade"})
    with pytest.raises(InvestigationRefused) as exc:
        m1.apply_event(wrong_sequence)
    assert exc.value.code == "EVENT_SEQUENCE_INVALID"

    finding_event = InvestigationEvent(
        project_id="P1", project_revision=1, sequence=1,
        kind=EVENT_FINDING, actor="E", payload={"finding_id": "FD-1"})
    with pytest.raises(InvestigationRefused) as exc:
        m1.apply_event(finding_event)
    assert exc.value.code == "USE_APPLY_FINDING"


# --------------------------------------------------------------------------------------
# Evidence inventory
# --------------------------------------------------------------------------------------
def test_evidence_inventory_states_and_exhaustion():
    address = _address()
    examined = EvidenceInventoryEntry(
        address=address, state="EXAMINED", examined_by="E")
    inventory = EvidenceInventory((examined,))
    assert inventory.examined == (examined,)
    assert inventory.is_exhausted is True
    assert inventory.entry_for(address) == examined

    with pytest.raises(InvestigationRefused) as exc:
        EvidenceInventoryEntry(address=address, state="EXAMINED")
    assert exc.value.code == "INVENTORY_EXAMINER_REQUIRED"

    with pytest.raises(InvestigationRefused) as exc:
        EvidenceInventoryEntry(
            address=address, state="UNEXAMINED", finding_ids=("FD-1",))
    assert exc.value.code == "INVENTORY_UNEXAMINED_HAS_FINDINGS"

    with pytest.raises(InvestigationRefused) as exc:
        EvidenceInventoryEntry(address=address, state="NOT_PRESENT")
    assert exc.value.code == "INVENTORY_NOTE_REQUIRED"

    unexamined = EvidenceInventoryEntry(
        address=address, state="UNEXAMINED")
    assert EvidenceInventory((unexamined,)).is_exhausted is False
    assert EvidenceInventory().is_exhausted is False

    not_present = EvidenceInventoryEntry(
        address=_address(drawing="S999", page=9), state="NOT_PRESENT",
        note="not in the supplied admitted set")
    assert EvidenceInventory((examined, not_present)).is_exhausted is True


# --------------------------------------------------------------------------------------
# Digests, provenance and model validation
# --------------------------------------------------------------------------------------
def test_model_and_history_digests_are_deterministic():
    model = _model()
    same = _model()
    assert model.model_digest() == same.model_digest()
    assert model.history_digest() == same.history_digest()
    json.dumps(model.as_mapping(), sort_keys=True)

    finding = _finding(revision=0)
    next_model = model.apply_finding(finding)
    assert next_model.model_digest() != model.model_digest()
    assert next_model.history_digest() != model.history_digest()
    assert next_model.model_digest() != model.model_digest()
    assert model_digest(next_model) == next_model.model_digest()
    assert history_digest(next_model) == next_model.history_digest()

    other_address = _address(A1_REGISTERED, "C-02.03", 8, "C")
    other = _finding(revision=0, evidence=(other_address,))
    other_model = model.apply_finding(other)
    assert other_model.model_digest() != next_model.model_digest()


def test_provenance_is_preserved_through_merge_and_supersession():
    model = _model()
    first = _finding(revision=0)
    m1 = model.apply_finding(first)
    field = m1.field("B17", "section")
    assert field.evidence
    assert field.evidence[0].content_sha256 == REGISTERED.content_sha256
    assert field.evidence[0].drawing_number == "S101"

    second = _finding(
        revision=1, value="250 SHS", supersedes=(first.finding_id,))
    m2 = m1.apply_finding(second)
    old = next(item for item in m2.findings
               if item.finding_id == first.finding_id)
    assert old.evidence
    assert old.superseded_by == second.finding_id
    assert m2.field("B17", "section").finding_ids == (second.finding_id,)


def test_model_rejects_broken_references_and_future_history():
    with pytest.raises(InvestigationRefused) as exc:
        ProjectModel(
            project_id="P1", revision=0,
            entities=(ProjectEntity(
                entity_id="B17", entity_type="MEMBER",
                fields=(ProjectField(
                    field="section", value="x", unit=None, status=FACT,
                    statement="printed", evidence=(_address(),),
                    finding_ids=("FD-MISSING",),
                    fact_finding_ids=("FD-MISSING",),
                    authority_class=AUTHORITY_SOURCE_SUPPORTED),)),))
    assert exc.value.code == "MODEL_BROKEN_FINDING_REFERENCE"

    future = _finding(revision=5)
    with pytest.raises(InvestigationRefused) as exc:
        _model(findings=(future,))
    assert exc.value.code == "MODEL_FUTURE_REVISION"

    other_project = _finding(project_id="P2")
    with pytest.raises(InvestigationRefused) as exc:
        _model(findings=(other_project,))
    assert exc.value.code == "MODEL_PROJECT_MISMATCH"


def test_sequence_inputs_are_frozen_to_tuples():
    field = ProjectField(
        field="section", value="250x250x8 SHS", unit=None, status=FACT,
        statement="printed", evidence=[_address()], finding_ids=["F1"],
        fact_finding_ids=["F1"],
        authority_class=AUTHORITY_SOURCE_SUPPORTED)
    assert isinstance(field.evidence, tuple)
    assert isinstance(field.finding_ids, tuple)
    entity = ProjectEntity(
        entity_id="B17", entity_type="MEMBER",
        fields=[_not_established_field()])
    assert isinstance(entity.fields, tuple)
    model = ProjectModel(
        project_id="P1", revision=0, entities=[entity], unresolved=[])
    assert isinstance(model.entities, tuple)
    assert isinstance(model.unresolved, tuple)


def test_model_is_immutable():
    model = _model()
    with pytest.raises(dataclasses.FrozenInstanceError):
        model.revision = 99
    finding = _finding(revision=0)
    next_model = model.apply_finding(finding)
    assert model.revision == 0
    assert next_model.revision == 1
    assert model.findings == ()
    assert next_model.findings == (finding,)


def test_module_level_wrappers_match_methods():
    model = _model()
    finding = _finding(revision=0)
    assert apply_finding(model, finding) == model.apply_finding(finding)
    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "length"})
    assert apply_event(model, event) == model.apply_event(event)
