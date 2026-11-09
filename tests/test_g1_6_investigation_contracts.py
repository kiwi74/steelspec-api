"""G1.6.1 — investigation contract tests."""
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
    AUTHORITY_FABRICATOR_INTERPRETATION,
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
    STATUSES,
    UNRESOLVED,
    validate_status,
)
from app.cad_engine.investigation_contracts import (
    ALIAS_ENGINE_EVIDENCE,
    ALIAS_EXPLICIT_PRINTED,
    ALIAS_HUMAN_DECLARED,
    ALIAS_NOT_AUTHORISED,
    ALIAS_PRINTED_MARK,
    ALIAS_SECTION_MATCH,
    AUTHORITY_CLASSES,
    CHALLENGE_CALCULATION,
    CHALLENGE_EVIDENCE,
    CHALLENGE_OPEN,
    CONTRADICTION_STATUSES,
    ESCALATION_DESIGN_FACT,
    ESCALATION_ENGINEERING_APPROVAL,
    ESCALATION_FABRICATOR_DECISION,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_OUTCOME,
    EVENT_REQUEST,
    INVESTIGATION_OUTCOMES,
    EngineCapability,
    EntityAlias,
    EvidenceAddress,
    Escalation,
    Finding,
    InvestigationBudget,
    InvestigationEvent,
    InvestigationRefused,
    InvestigationRequest,
    Challenge,
    Contradiction,
)
from app.cad_engine.investigation_contracts import canonical_json, identity

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
A1_REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id(
    "a006-design-architectural-a1-160318")
assert REGISTERED is not None and A1_REGISTERED is not None


def _address(**overrides):
    values = dict(
        source_id=REGISTERED.source_id,
        file_name=REGISTERED.file_name,
        role=REGISTERED.role,
        content_sha256=REGISTERED.content_sha256,
        drawing_number="S101",
        page_number=4,
        revision="F",
    )
    values.update(overrides)
    return EvidenceAddress(**values)


def _finding(**overrides):
    values = dict(
        project_id="P1",
        entity_id="B17",
        field="section",
        status=FACT,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        engine_id="G1.4",
        engine_version="1.0",
        project_revision=0,
        value="250x250x8 SHS",
        request_id="REQ-1",
        evidence=(_address(),),
        statement="printed in the BEAM SCHEDULE",
    )
    values.update(overrides)
    return Finding(**values)


# --------------------------------------------------------------------------------------
# Evidence address
# --------------------------------------------------------------------------------------
def test_evidence_address_admits_registered_design_source_and_round_trips():
    address = _address(detail_reference="38")
    assert address.admit() is address
    assert address.has_location is True
    assert address.address_id.startswith("EA-")

    source = address.to_geometry_source()
    assert source.source_id == REGISTERED.source_id
    assert source.page_number == 4
    assert source.document_sha256 == REGISTERED.content_sha256
    rebuilt = EvidenceAddress.from_geometry_source(source)
    assert rebuilt.as_mapping() == address.as_mapping()


def test_evidence_address_rejects_unknown_source_and_role():
    unknown = EvidenceAddress(
        source_id="not-registered", file_name="design.pdf",
        role="DESIGN_STRUCTURAL", content_sha256="a" * 64,
        drawing_number="S101", page_number=4, revision="F")
    with pytest.raises(InvestigationRefused) as exc:
        unknown.admit()
    assert exc.value.code == "SOURCE_NOT_ADMITTED"

    with pytest.raises(InvestigationRefused) as exc:
        EvidenceAddress(
            source_id=REGISTERED.source_id, file_name=REGISTERED.file_name,
            role="ASSEMBLY_COMPARISON", content_sha256=REGISTERED.content_sha256,
            drawing_number="S101", page_number=4, revision="F")
    assert exc.value.code == "SOURCE_ROLE_NOT_ADMITTED"


def test_evidence_address_rejects_mismatched_identity_hash_and_location():
    with pytest.raises(InvestigationRefused) as exc:
        _address(file_name="other.pdf").admit()
    assert exc.value.code == "SOURCE_IDENTITY_MISMATCH"

    with pytest.raises(InvestigationRefused) as exc:
        _address(content_sha256="0" * 64).admit()
    assert exc.value.code == "SOURCE_SHA_MISMATCH"

    no_location = _address(drawing_number=None, page_number=None)
    with pytest.raises(InvestigationRefused) as exc:
        no_location.admit()
    assert exc.value.code == "EVIDENCE_LOCATION_MISSING"

    no_hash = _address(content_sha256=None)
    with pytest.raises(InvestigationRefused) as exc:
        no_hash.admit()
    assert exc.value.code == "SOURCE_CONTENT_HASH_REQUIRED"


def test_evidence_address_rejects_prohibited_source_name():
    address = _address(file_name="ASSY.pdf")
    with pytest.raises(InvestigationRefused) as exc:
        address.admit()
    assert exc.value.code == "PROHIBITED_SOURCE"


def test_evidence_address_rejects_malformed_digest_and_page():
    with pytest.raises(InvestigationRefused) as exc:
        _address(content_sha256="not-a-digest")
    assert exc.value.code == "SOURCE_SHA_INVALID"

    with pytest.raises(InvestigationRefused) as exc:
        _address(page_number=0)
    assert exc.value.code == "EVIDENCE_PAGE_INVALID"


# --------------------------------------------------------------------------------------
# Aliases and identity
# --------------------------------------------------------------------------------------
def test_explicit_alias_is_merge_authorised_and_observation_alias_is_not():
    explicit = EntityAlias(
        entity_id="B17", alias_type=ALIAS_PRINTED_MARK, alias_value="B17",
        authority=ALIAS_EXPLICIT_PRINTED, evidence=_address(),
        statement="printed mark in the schedule")
    assert explicit.merge_authorised is True
    assert explicit.normalized_value == "b17"

    observation = EntityAlias(
        entity_id="B17", alias_type=ALIAS_SECTION_MATCH,
        alias_value="250PFC", authority=ALIAS_NOT_AUTHORISED,
        statement="section match only")
    assert observation.merge_authorised is False

    engine_alias = EntityAlias(
        entity_id="B17", alias_type=ALIAS_PRINTED_MARK, alias_value="B17",
        authority=ALIAS_ENGINE_EVIDENCE,
        statement="engine evidence only")
    assert engine_alias.merge_authorised is False


def test_observation_alias_cannot_claim_explicit_merge_authority():
    for alias_type in (
            "SECTION_MATCH", "GRAPHICAL_PROXIMITY", "REPEATED_APPEARANCE"):
        with pytest.raises(InvestigationRefused) as exc:
            EntityAlias(
                entity_id="B17", alias_type=alias_type,
                alias_value="250PFC", authority=ALIAS_EXPLICIT_PRINTED,
                evidence=_address(),
                statement="must not merge")
        assert exc.value.code == "AUTOMATIC_IDENTITY_MERGE_FORBIDDEN"


def test_human_alias_requires_a_reference_and_explicit_alias_requires_evidence():
    with pytest.raises(InvestigationRefused) as exc:
        EntityAlias(
            entity_id="B17", alias_type=ALIAS_PRINTED_MARK,
            alias_value="B17", authority=ALIAS_HUMAN_DECLARED,
            statement="human declared")
    assert exc.value.code == "ALIAS_AUTHORITY_REFERENCE_REQUIRED"

    with pytest.raises(InvestigationRefused) as exc:
        EntityAlias(
            entity_id="B17", alias_type=ALIAS_PRINTED_MARK,
            alias_value="B17", authority=ALIAS_EXPLICIT_PRINTED,
            statement="printed")
    assert exc.value.code == "ALIAS_EVIDENCE_REQUIRED"

    human = EntityAlias(
        entity_id="B17", alias_type=ALIAS_PRINTED_MARK, alias_value="B17",
        authority=ALIAS_HUMAN_DECLARED, authority_reference="DEC-1",
        statement="human declared")
    assert human.merge_authorised is True


# --------------------------------------------------------------------------------------
# Budget and capability
# --------------------------------------------------------------------------------------
def test_budget_validation_and_serialization():
    budget = InvestigationBudget()
    assert budget.max_attempts_per_field == 3
    assert set(budget.as_mapping()) == {
        "max_attempts_per_field", "max_rounds", "max_challenge_depth",
        "max_requests_per_entity", "max_total_requests",
        "no_progress_threshold"}
    with pytest.raises(InvestigationRefused) as exc:
        InvestigationBudget(max_attempts_per_field=0)
    assert exc.value.code == "BUDGET_INVALID"


def test_engine_capability_validation():
    capability = EngineCapability(
        engine_id="G1.5", engine_version="1.0",
        entity_types=("MEMBER", "FEATURE"),
        fields=("length", "grid_span"),
        request_kinds=("MISSING", "CONFLICT"),
        finding_kinds=("FACT", "DERIVED", "INFERENCE"),
        authority_class=AUTHORITY_DERIVED)
    assert capability.pure is True
    assert capability.as_mapping()["engine_id"] == "G1.5"

    with pytest.raises(InvestigationRefused) as exc:
        EngineCapability(
            engine_id="X", engine_version="1",
            entity_types=("MEMBER",), fields=("length",),
            request_kinds=("MISSING",), finding_kinds=("FACT",),
            authority_class="NOT_A_REAL_AUTHORITY")
    assert exc.value.code == "AUTHORITY_CLASS_INVALID"

    with pytest.raises(InvestigationRefused) as exc:
        EngineCapability(
            engine_id="X", engine_version="1",
            entity_types=("MEMBER",), fields=("length", "length"),
            request_kinds=("MISSING",), finding_kinds=("FACT",),
            authority_class=AUTHORITY_DERIVED)
    assert exc.value.code == "DUPLICATE_VALUE"

    with pytest.raises(InvestigationRefused) as exc:
        EngineCapability(
            engine_id="X", engine_version="1",
            entity_types=("NOT_A_TYPE",), fields=("length",),
            request_kinds=("MISSING",), finding_kinds=("FACT",),
            authority_class=AUTHORITY_DERIVED)
    assert exc.value.code == "ENGINE_ENTITY_TYPE_INVALID"


# --------------------------------------------------------------------------------------
# Requests and findings
# --------------------------------------------------------------------------------------
def test_request_ids_are_deterministic_and_validated():
    first = InvestigationRequest(
        project_id="P1", entity_id="B17", field="length",
        question="What is the member length?", reason="MISSING",
        project_revision=0)
    second = InvestigationRequest(
        project_id="P1", entity_id="B17", field="length",
        question="What is the member length?", reason="MISSING",
        project_revision=0)
    other = InvestigationRequest(
        project_id="P1", entity_id="B17", field="grade",
        question="What is the member grade?", reason="MISSING",
        project_revision=0)
    assert first.request_id == second.request_id
    assert first.request_id != other.request_id

    with pytest.raises(InvestigationRefused) as exc:
        InvestigationRequest(
            project_id="P1", entity_id="B17", field="length",
            question="?", reason="NOT_A_REASON", project_revision=0)
    assert exc.value.code == "REQUEST_REASON_INVALID"

    with pytest.raises(InvestigationRefused) as exc:
        InvestigationRequest(
            project_id="P1", entity_id="B17", field="length",
            question="?", reason="MISSING", project_revision=0,
            request_id="REQ-1", parent_request_id="REQ-1")
    assert exc.value.code == "REQUEST_SELF_PARENT"


def test_finding_validation_and_deterministic_identity():
    first = _finding()
    second = _finding()
    assert first.finding_id == second.finding_id
    assert first.admitted is True
    assert first.evidence[0].content_sha256 == REGISTERED.content_sha256

    with pytest.raises(ValueError):
        _finding(status="NOT_A_STATUS")
    with pytest.raises(InvestigationRefused) as exc:
        _finding(status=FACT, evidence=())
    assert exc.value.code == "FACT_WITHOUT_SOURCE"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(status=FACT, authority_class=AUTHORITY_AI_AWAITING_REVIEW)
    assert exc.value.code == "FACT_AUTHORITY_INVALID"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(
            status=DERIVED, authority_class=AUTHORITY_DERIVED, value=380,
            calculation=None, calculation_inputs=(1, 2))
    assert exc.value.code == "DERIVED_WITHOUT_CALCULATION"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(
            status=DERIVED, authority_class=AUTHORITY_DERIVED, value=380,
            calculation="1 + 2 = 3", calculation_inputs=())
    assert exc.value.code == "DERIVED_WITHOUT_INPUTS"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(
            status=NOT_ESTABLISHED, authority_class=AUTHORITY_MISSING,
            value="not allowed")
    assert exc.value.code == "NOT_ESTABLISHED_WITH_VALUE"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(
            status=CONFLICTED, authority_class=AUTHORITY_CONFLICTED,
            value=None, conflicts=())
    assert exc.value.code == "CONFLICTED_WITHOUT_CONFLICT"
    with pytest.raises(InvestigationRefused) as exc:
        _finding(authority_class=AUTHORITY_FABRICATOR_INTERPRETATION)
    assert exc.value.code == "AUTHORITY_CLASS_INVALID"


def test_finding_supersession_self_reference_is_refused():
    with pytest.raises(InvestigationRefused):
        _finding(supersedes=("FD-SAME",), finding_id="FD-SAME")


# --------------------------------------------------------------------------------------
# Challenge, contradiction and escalation
# --------------------------------------------------------------------------------------
def test_challenge_requires_evidence_for_an_evidence_basis():
    with pytest.raises(InvestigationRefused) as exc:
        Challenge(
            project_id="P1", target_finding_id="FD-1",
            challenger_engine_id="Q", challenger_engine_version="1",
            project_revision=0, basis=CHALLENGE_EVIDENCE,
            statement="the evidence does not say that")
    assert exc.value.code == "CHALLENGE_EVIDENCE_REQUIRED"

    challenge = Challenge(
        project_id="P1", target_finding_id="FD-1",
        challenger_engine_id="Q", challenger_engine_version="1",
        project_revision=0, basis=CHALLENGE_CALCULATION,
        statement="the arithmetic double-counts a segment")
    assert challenge.status == CHALLENGE_OPEN
    assert challenge.challenge_id.startswith("CH-")


def test_contradiction_requires_two_findings_and_valid_status():
    contradiction = Contradiction(
        project_id="P1", entity_id="B17", field="length",
        finding_ids=("FD-1", "FD-2"), status=CONFLICTED,
        required_authority=AUTHORITY_ENGINEER_APPROVAL,
        statement="the findings disagree", project_revision=2)
    assert contradiction.contradiction_id.startswith("CT-")
    with pytest.raises(InvestigationRefused) as exc:
        Contradiction(
            project_id="P1", entity_id="B17", field="length",
            finding_ids=("FD-1",), status=CONFLICTED,
            required_authority=AUTHORITY_ENGINEER_APPROVAL,
            statement="one finding is not a contradiction",
            project_revision=2)
    assert exc.value.code == "CONTRADICTION_FINDINGS_REQUIRED"
    with pytest.raises(InvestigationRefused) as exc:
        Contradiction(
            project_id="P1", entity_id="B17", field="length",
            finding_ids=("FD-1", "FD-2"), status=UNRESOLVED,
            required_authority=AUTHORITY_ENGINEER_APPROVAL,
            statement="not a contradiction status", project_revision=2)
    assert exc.value.code == "CONTRADICTION_STATUS_INVALID"


def test_escalation_authority_is_kind_specific():
    design = Escalation(
        project_id="P1", kind=ESCALATION_DESIGN_FACT,
        affected_entities=("B17",), affected_fields=("length",),
        why_blocking="the member length is not printed",
        required_authority=AUTHORITY_SOURCE_SUPPORTED, project_revision=1)
    assert design.kind == ESCALATION_DESIGN_FACT

    approval = Escalation(
        project_id="P1", kind=ESCALATION_ENGINEERING_APPROVAL,
        affected_entities=("ST2",), affected_fields=("top_interface",),
        why_blocking="the governing top interface is unresolved",
        required_authority=AUTHORITY_ENGINEER_APPROVAL, project_revision=1)
    assert approval.kind == ESCALATION_ENGINEERING_APPROVAL

    fabricator = Escalation(
        project_id="P1", kind=ESCALATION_FABRICATOR_DECISION,
        affected_entities=("B17",), affected_fields=("fabrication_orientation",),
        why_blocking="a fabrication preference is needed",
        required_authority=AUTHORITY_FABRICATOR_INTERPRETATION,
        project_revision=1)
    assert fabricator.blocking is True

    with pytest.raises(InvestigationRefused) as exc:
        Escalation(
            project_id="P1", kind=ESCALATION_ENGINEERING_APPROVAL,
            affected_entities=("ST2",), affected_fields=("top_interface",),
            why_blocking="approval needed",
            required_authority=AUTHORITY_SOURCE_SUPPORTED,
            project_revision=1)
    assert exc.value.code == "ENGINEER_APPROVAL_AUTHORITY_REQUIRED"

    with pytest.raises(InvestigationRefused) as exc:
        Escalation(
            project_id="P1", kind=ESCALATION_DESIGN_FACT,
            affected_entities=("B17",), affected_fields=("length",),
            why_blocking="design fact needed",
            required_authority=AUTHORITY_FABRICATOR_INTERPRETATION,
            project_revision=1)
    assert exc.value.code == "DESIGN_FACT_CANNOT_USE_FABRICATOR_AUTHORITY"


# --------------------------------------------------------------------------------------
# Investigation outcome is separate from field status
# --------------------------------------------------------------------------------------
def test_evidence_exhausted_is_an_outcome_not_a_field_status():
    assert "EVIDENCE_EXHAUSTED" in INVESTIGATION_OUTCOMES
    assert "EVIDENCE_EXHAUSTED" not in STATUSES
    with pytest.raises(ValueError):
        validate_status("EVIDENCE_EXHAUSTED")

    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_EVIDENCE_EXHAUSTED, actor="COORD",
        payload={"entity_id": "B17", "field": "length"})
    assert event.payload["outcome"] == "EVIDENCE_EXHAUSTED"
    assert event.payload_digest
    assert event.event_id.startswith("EV-")

    with pytest.raises(InvestigationRefused) as exc:
        InvestigationEvent(
            project_id="P1", project_revision=0, sequence=0,
            kind=EVENT_OUTCOME, actor="COORD", payload={})
    assert exc.value.code == "EVENT_OUTCOME_INVALID"


def test_event_identity_is_deterministic_and_payload_is_immutable():
    first = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_REQUEST, actor="COORD",
        payload={"request_id": "REQ-1", "field": "length"})
    second = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_REQUEST, actor="COORD",
        payload={"request_id": "REQ-1", "field": "length"})
    assert first.event_id == second.event_id
    assert first.payload_digest == second.payload_digest
    with pytest.raises(TypeError):
        first.payload["field"] = "grade"


# --------------------------------------------------------------------------------------
# Immutability, serialization and authority vocabulary
# --------------------------------------------------------------------------------------
def test_contracts_are_immutable_and_json_serializable():
    address = _address()
    finding = _finding()
    request = InvestigationRequest(
        project_id="P1", entity_id="B17", field="length",
        question="What is the length?", reason="MISSING",
        project_revision=0)
    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_REQUEST, actor="COORD", payload={"request_id": "REQ-1"})
    for value, field_name in (
            (address, "source_id"), (finding, "value"),
            (request, "field"), (event, "kind")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, field_name, "changed")
    for value in (address, finding, request, event):
        json.dumps(value.as_mapping(), sort_keys=True)


def test_sequence_inputs_are_frozen_to_tuples():
    request = InvestigationRequest(
        project_id="P1", entity_id="B17", field="length",
        question="What is the length?", reason="MISSING",
        project_revision=0, required_evidence=["a"],
        allowed_engine_ids=["E"], causation_ids=["C"])
    assert isinstance(request.required_evidence, tuple)
    assert isinstance(request.allowed_engine_ids, tuple)
    assert isinstance(request.causation_ids, tuple)

    finding = _finding(
        evidence=[_address()], claim_ids=["c"], input_finding_ids=["f"],
        conflicts=[], supersedes=[])
    assert isinstance(finding.evidence, tuple)
    assert isinstance(finding.claim_ids, tuple)
    assert isinstance(finding.input_finding_ids, tuple)

    event = InvestigationEvent(
        project_id="P1", project_revision=0, sequence=0,
        kind=EVENT_REQUEST, actor="COORD", causation_ids=["REQ-1"],
        payload={"request_id": "REQ-1"})
    assert isinstance(event.causation_ids, tuple)


def test_canonical_json_and_identity_are_deterministic():
    left = {"b": [2, 1], "a": {"y": True, "x": None}}
    right = {"a": {"x": None, "y": True}, "b": [2, 1]}
    assert canonical_json(left) == canonical_json(right)
    assert identity("X", left) == identity("X", right)
    assert identity("X", left) != identity("Y", left)


def test_authority_vocabulary_is_explicit_and_fabricator_is_distinct():
    assert AUTHORITY_SOURCE_SUPPORTED in AUTHORITY_CLASSES
    assert AUTHORITY_DERIVED in AUTHORITY_CLASSES
    assert AUTHORITY_ENGINEER_APPROVAL in AUTHORITY_CLASSES
    assert AUTHORITY_FABRICATOR_INTERPRETATION in AUTHORITY_CLASSES
    assert AUTHORITY_CONFLICTED in AUTHORITY_CLASSES
    assert AUTHORITY_MISSING in AUTHORITY_CLASSES
    assert AUTHORITY_REFERRAL in AUTHORITY_CLASSES
