"""G1.6.2 — engine adapter tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.engine_adapters import (
    CrossDrawingConstraintPort,
    DimensionChainPort,
    FeatureReconstructionPort,
    MemberReconstructionPort,
    SarsfieldCrossDrawingCasePort,
)
from app.cad_engine.engine_registry import EngineRegistry
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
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
    REQUEST_MISSING,
    EvidenceAddress,
    Finding,
    InvestigationRefused,
    InvestigationRequest,
)
from app.cad_engine.member_geometry_reconstruction import (
    DimensionChainRequest,
    DimensionSegment,
    evaluate_dimension_chain,
    reconstruct_member_from_design_evidence,
)
from app.cad_engine.project_structural_model import ProjectEntity, ProjectModel
from app.cad_engine.sarsfield_cross_drawing_cases import (
    build_b17_case,
    build_st2_case,
)
from app.cad_engine.sarsfield_feature_interpretations import (
    B17FeatureAdapter,
    ST2FeatureReconstructor,
    default_sarsfield_design_sources,
)
from tests.test_g1_4_b17_feature_generalisation import _evidence

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None


def _address():
    return EvidenceAddress(
        source_id=REGISTERED.source_id,
        file_name=REGISTERED.file_name,
        role=REGISTERED.role,
        content_sha256=REGISTERED.content_sha256,
        drawing_number="S101",
        page_number=4,
        revision="F")


def _request(
    field: str,
    *,
    entity_id: str = "B17",
    revision: int = 0,
    reason: str = REQUEST_MISSING,
):
    return InvestigationRequest(
        project_id="P1",
        entity_id=entity_id,
        field=field,
        question=f"What is {field}?",
        reason=reason,
        project_revision=revision)


def _model(entity_id: str = "B17", entity_type: str = "MEMBER"):
    return ProjectModel(
        project_id="P1",
        revision=0,
        entities=(
            ProjectEntity(entity_id=entity_id, entity_type=entity_type),))


def _find(
    port,
    field: str,
    *,
    entity_id: str = "B17",
    revision: int = 0,
    model=None,
):
    model = model or _model(entity_id)
    request = _request(field, entity_id=entity_id, revision=revision)
    return port.investigate(request, model)[0]


@pytest.fixture(scope="module")
def sources():
    return default_sarsfield_design_sources()


@pytest.fixture(scope="module")
def b17_member():
    return reconstruct_member_from_design_evidence(**_evidence())


@pytest.fixture(scope="module")
def b17_feature(b17_member, sources):
    return B17FeatureAdapter().reconstruct(
        b17_member, admitted_sources=sources)


@pytest.fixture(scope="module")
def st2_feature(sources):
    return ST2FeatureReconstructor().reconstruct(admitted_sources=sources)


@pytest.fixture(scope="module")
def b17_case(b17_member, sources):
    return build_b17_case(b17_member, admitted_sources=sources)


@pytest.fixture(scope="module")
def st2_case(st2_feature):
    return build_st2_case(st2_feature)


@pytest.fixture(scope="module")
def b17_member_port(b17_member):
    return MemberReconstructionPort(
        b17_member, canonical_entity_id="B17")


@pytest.fixture(scope="module")
def b17_feature_port(b17_feature):
    return FeatureReconstructionPort(
        b17_feature, canonical_entity_id="B17")


@pytest.fixture(scope="module")
def st2_feature_port(st2_feature):
    return FeatureReconstructionPort(
        st2_feature, canonical_entity_id="ST2")


@pytest.fixture(scope="module")
def b17_constraint_port(b17_case):
    return CrossDrawingConstraintPort(
        b17_case.reconciliation, canonical_entity_id="B17",
        entity_type="MEMBER")


@pytest.fixture(scope="module")
def st2_constraint_port(st2_case):
    return CrossDrawingConstraintPort(
        st2_case.reconciliation, canonical_entity_id="ST2",
        entity_type="FEATURE")


@pytest.fixture(scope="module")
def b17_case_port(b17_case):
    return SarsfieldCrossDrawingCasePort(b17_case)


@pytest.fixture(scope="module")
def st2_case_port(st2_case):
    return SarsfieldCrossDrawingCasePort(st2_case)


# --------------------------------------------------------------------------------------
# G1.1 member reconstruction
# --------------------------------------------------------------------------------------
def test_member_port_maps_b17_statuses_and_provenance(b17_member_port):
    section = _find(b17_member_port, "section")
    assert section.status == FACT
    assert section.value == "250x250x8 SHS"
    assert section.authority_class == AUTHORITY_SOURCE_SUPPORTED
    assert section.applicability == "DIRECT"
    assert section.evidence
    assert any(
        address.drawing_number == "S101" for address in section.evidence)
    assert section.claim_ids

    length = _find(b17_member_port, "length")
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert length.authority_class == AUTHORITY_SOURCE_SUPPORTED
    assert length.applicability == "INFERRED"
    assert "22,880 - 22,500 = 380 mm" in (length.calculation or "")
    assert any(
        address.drawing_number == "C-07.11" for address in length.evidence)
    assert length.admitted is False

    grid = _find(b17_member_port, "grid_band_span_mm")
    assert grid.status == INFERENCE
    assert grid.value == 2050.0
    assert grid.field == "grid_band_span_mm"
    assert grid.admitted is False

    member_type = _find(b17_member_port, "member_type")
    assert member_type.status == CONFLICTED
    assert member_type.conflicts

    start = _find(b17_member_port, "start")
    end = _find(b17_member_port, "end")
    grade = _find(b17_member_port, "grade")
    quantity = _find(b17_member_port, "quantity")
    orientation = _find(b17_member_port, "fabrication_orientation")
    assert start.status == NOT_ESTABLISHED and start.value is None
    assert end.status == NOT_ESTABLISHED and end.value is None
    assert grade.status == NOT_ESTABLISHED and grade.value is None
    assert quantity.status == UNRESOLVED
    assert orientation.status == NOT_ESTABLISHED


def test_member_port_refuses_unadmitted_or_missing_fact_source(b17_member):
    section = next(
        field for field in b17_member.fields if field.field == "section")
    bad = dataclasses.replace(
        b17_member,
        fields=tuple(
            dataclasses.replace(field, source=None, sources=())
            if field.field == "section" else field
            for field in b17_member.fields))
    port = MemberReconstructionPort(bad, canonical_entity_id="B17")
    with pytest.raises(InvestigationRefused) as exc:
        _find(port, "section")
    assert exc.value.code == "ADAPTER_FACT_WITHOUT_SOURCE"

    missing_source = {
        "source_id": "not-registered",
        "file_name": "design.pdf",
        "role": "DESIGN_STRUCTURAL",
        "sha256": "a" * 64,
        "sheet": "S101",
        "page": 4,
        "revision": "F",
        "citation": "S101 page 4 rev F",
    }
    bad = dataclasses.replace(
        b17_member,
        fields=tuple(
            dataclasses.replace(field, source=missing_source, sources=())
            if field.field == "section" else field
            for field in b17_member.fields))
    port = MemberReconstructionPort(bad, canonical_entity_id="B17")
    with pytest.raises(InvestigationRefused) as exc:
        _find(port, "section")
    assert exc.value.code == "SOURCE_NOT_ADMITTED"

    prohibited_source = dict(missing_source)
    prohibited_source.update({
        "source_id": REGISTERED.source_id,
        "file_name": "ASSY.pdf",
        "role": REGISTERED.role,
        "sha256": REGISTERED.content_sha256,
    })
    bad = dataclasses.replace(
        b17_member,
        fields=tuple(
            dataclasses.replace(
                field, source=prohibited_source, sources=())
            if field.field == "section" else field
            for field in b17_member.fields))
    port = MemberReconstructionPort(bad, canonical_entity_id="B17")
    with pytest.raises(InvestigationRefused) as exc:
        _find(port, "section")
    assert exc.value.code == "PROHIBITED_SOURCE"


# --------------------------------------------------------------------------------------
# G1.1 dimension chain
# --------------------------------------------------------------------------------------
def _chain(*, member_id="B17", source_id=None, segments=None):
    source_id = source_id or REGISTERED.source_id
    pieces = segments or (
        (200.0, "A", "B"), (180.0, "B", "C"))
    return DimensionChainRequest(
        chain_id="CHAIN-TEST",
        member_id=member_id,
        axis="Z",
        start_reference="A",
        end_reference="C",
        segments=tuple(
            DimensionSegment(
                segment_id=f"SEG-{index}",
                start_reference=start,
                end_reference=end,
                value=value,
                unit="mm",
                source_id=source_id,
                citation="S101 page 4 rev F")
            for index, (value, start, end) in enumerate(pieces, start=1)))


def test_dimension_port_maps_complete_chain_and_refuses_plan_level():
    chain = _chain()
    result = evaluate_dimension_chain(chain)
    port = DimensionChainPort(
        chain, result, canonical_entity_id="B17",
        target_field="length", entity_type="MEMBER")
    finding = _find(port, "length")
    assert finding.status == DERIVED
    assert finding.value == 380.0
    assert finding.unit == "mm"
    assert finding.admitted is True
    assert finding.calculation
    assert finding.evidence
    assert finding.evidence[0].content_sha256 == REGISTERED.content_sha256

    single = _chain(segments=((380.0, "A", "C"),))
    single_result = evaluate_dimension_chain(single)
    single_port = DimensionChainPort(
        single, single_result, canonical_entity_id="B17")
    single_finding = _find(single_port, "length")
    assert single_finding.status == FACT
    assert single_finding.value == 380.0

    plan = _chain(member_id=None)
    plan_result = evaluate_dimension_chain(plan)
    with pytest.raises(InvestigationRefused) as exc:
        DimensionChainPort(
            plan, plan_result, canonical_entity_id="B17")
    assert exc.value.code == "PLAN_LEVEL_CHAIN_REQUIRES_CONSTRAINT_PORT"


def test_dimension_port_maps_conflict_and_incomplete_and_source_failure():
    conflict = _chain(segments=(
        (200.0, "A", "B"), (210.0, "A", "B")))
    conflict_result = evaluate_dimension_chain(conflict)
    assert conflict_result.status == "CONFLICTED"
    conflict_port = DimensionChainPort(
        conflict, conflict_result, canonical_entity_id="B17")
    conflict_finding = _find(conflict_port, "length")
    assert conflict_finding.status == CONFLICTED
    assert conflict_finding.conflicts

    incomplete = _chain(segments=((200.0, "A", "B"),))
    incomplete_result = evaluate_dimension_chain(incomplete)
    incomplete_port = DimensionChainPort(
        incomplete, incomplete_result, canonical_entity_id="B17")
    incomplete_finding = _find(incomplete_port, "length")
    assert incomplete_finding.status == UNRESOLVED
    assert incomplete_finding.missing

    unknown = _chain()
    unknown_result = evaluate_dimension_chain(unknown)
    unknown_chain = dataclasses.replace(
        unknown,
        segments=tuple(
            dataclasses.replace(segment, source_id="not-registered")
            for segment in unknown.segments))
    unknown_port = DimensionChainPort(
        unknown_chain, unknown_result, canonical_entity_id="B17")
    with pytest.raises(InvestigationRefused) as exc:
        _find(unknown_port, "length")
    assert exc.value.code == "ADAPTER_SOURCE_NOT_ADMITTED"


# --------------------------------------------------------------------------------------
# G1.4 feature
# --------------------------------------------------------------------------------------
def test_feature_port_maps_b17_and_st2_statuses(b17_feature_port, st2_feature_port):
    section = _find(b17_feature_port, "section")
    length = _find(b17_feature_port, "length")
    member_type = _find(b17_feature_port, "member_type")
    start = _find(b17_feature_port, "start")
    assert section.status == FACT
    assert section.value == "250x250x8 SHS"
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert length.admitted is False
    assert member_type.status == CONFLICTED
    assert member_type.conflicts
    assert start.status == NOT_ESTABLISHED
    assert start.value is None

    identity = _find(st2_feature_port, "design_identity", entity_id="ST2")
    cut = _find(st2_feature_port, "stringer_cut_length", entity_id="ST2")
    connections = _find(
        st2_feature_port, "structural_connections", entity_id="ST2")
    assert identity.status == FACT
    assert identity.value == "ST2"
    assert cut.status == NOT_ESTABLISHED
    assert cut.value is None
    assert connections.status == ENGINEERING_APPROVAL_REQUIRED


def test_feature_port_excludes_approval_and_permission_fields(
        b17_feature_port, st2_feature_port):
    forbidden = {
        "fabrication_permission", "approval_record_validation",
        "verification_evidence_validation",
        "trusted_attestation_verification", "engineering_approval"}
    for port in (b17_feature_port, st2_feature_port):
        assert forbidden.isdisjoint(port.capability.fields)
        for field in forbidden:
            with pytest.raises(InvestigationRefused) as exc:
                _find(
                    port, field,
                    entity_id=(
                        "ST2" if port is st2_feature_port else "B17"))
            assert exc.value.code == "ADAPTER_FIELD_NOT_AVAILABLE"


# --------------------------------------------------------------------------------------
# G1.5 constraint and Sarsfield case
# --------------------------------------------------------------------------------------
def test_constraint_port_preserves_arithmetic_and_applicability(
        b17_constraint_port, st2_constraint_port):
    length = _find(b17_constraint_port, "length")
    grid = _find(b17_constraint_port, "grid_band_span_mm")
    member_type = _find(b17_constraint_port, "member_type")
    start_end = _find(b17_constraint_port, "start_end")
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert "arithmetic_status=COMPLETE" in length.statement
    assert "applicability_status=INFERENCE" in length.statement
    assert "final_status=INFERENCE" in length.statement
    assert grid.status == INFERENCE
    assert grid.value == 2050.0
    assert member_type.status == CONFLICTED
    assert start_end.status == NOT_ESTABLISHED

    cut = _find(
        st2_constraint_port, "stringer_cut_length", entity_id="ST2")
    discrepancy = _find(
        st2_constraint_port, "rise_ffl_discrepancy_mm", entity_id="ST2")
    connections = _find(
        st2_constraint_port, "structural_connections", entity_id="ST2")
    section_ee = _find(
        st2_constraint_port, "section_ee_st2_instance_ambiguity",
        entity_id="ST2")
    b6 = _find(st2_constraint_port, "b6_association", entity_id="ST2")
    assert cut.status == NOT_ESTABLISHED
    assert cut.value is None
    assert discrepancy.status == ENGINEERING_APPROVAL_REQUIRED
    assert "applicability_status=ENGINEERING_APPROVAL_REQUIRED" in (
        discrepancy.statement)
    assert connections.status == ENGINEERING_APPROVAL_REQUIRED
    assert section_ee.status == UNRESOLVED
    assert b6.status == NOT_ESTABLISHED


def test_sarsfield_case_port_preserves_identity_instance_quantity(
        b17_case_port, st2_case_port, b17_case, st2_case):
    before_b17 = b17_case.as_mapping()
    before_st2 = st2_case.as_mapping()

    b17_identity = _find(b17_case_port, "identity")
    b17_length = _find(b17_case_port, "length")
    b17_grid = _find(b17_case_port, "grid_band_span_mm")
    b17_type = _find(b17_case_port, "member_type")
    assert b17_identity.status == FACT
    assert b17_identity.value == "SAME_ENTITY"
    assert "instance_status=UNRESOLVED" in b17_identity.statement
    assert "quantity_status=UNRESOLVED" in b17_identity.statement
    assert b17_length.status == INFERENCE
    assert b17_length.value == 380.0
    assert b17_grid.status == INFERENCE
    assert b17_grid.value == 2050.0
    assert b17_type.status == CONFLICTED

    st2_identity = _find(
        st2_case_port, "identity", entity_id="ST2")
    st2_cut = _find(
        st2_case_port, "stringer_cut_length", entity_id="ST2")
    st2_discrepancy = _find(
        st2_case_port, "rise_ffl_discrepancy_mm", entity_id="ST2")
    st2_section_ee = _find(
        st2_case_port, "section_ee_st2_instance_ambiguity",
        entity_id="ST2")
    st2_b6 = _find(st2_case_port, "b6_association", entity_id="ST2")
    st2_alt = _find(
        st2_case_port, "horizontal_run_alternative", entity_id="ST2")
    st2_slope = _find(
        st2_case_port, "stair_slope_geometry_mm", entity_id="ST2")
    assert st2_identity.status == FACT
    assert "instance_status=UNRESOLVED" in st2_identity.statement
    assert "quantity_status=UNRESOLVED" in st2_identity.statement
    assert st2_cut.status == NOT_ESTABLISHED
    assert st2_discrepancy.status == ENGINEERING_APPROVAL_REQUIRED
    assert st2_section_ee.status == UNRESOLVED
    assert st2_b6.status == NOT_ESTABLISHED
    assert st2_alt.status == UNRESOLVED
    assert st2_slope.status == DERIVED
    assert "never a stringer cut length" in st2_slope.statement

    assert b17_case.as_mapping() == before_b17
    assert st2_case.as_mapping() == before_st2


# --------------------------------------------------------------------------------------
# Model compatibility, stale findings and determinism
# --------------------------------------------------------------------------------------
def test_findings_apply_to_project_model_at_correct_revision(b17_member_port):
    model = _model("B17")
    request = _request("section", revision=0)
    before = model.as_mapping()
    finding = b17_member_port.investigate(request, model)[0]
    assert model.as_mapping() == before

    first = model.apply_finding(finding)
    assert first.revision == 1
    assert first.field("B17", "section").status == FACT

    inference = Finding(
        project_id="P1", entity_id="B17", field="section",
        status=INFERENCE, authority_class=AUTHORITY_SOURCE_SUPPORTED,
        engine_id="TEST-INFERENCE", engine_version="1",
        project_revision=1, value="250x250x8 SHS",
        request_id="REQ-INF", evidence=(_address(),),
        statement="separate inference for merge compatibility")
    second = first.apply_finding(inference)
    field = second.field("B17", "section")
    assert field.status == FACT
    assert field.fact_finding_ids == (finding.finding_id,)
    assert field.inference_finding_ids == (inference.finding_id,)
    assert field.inference_corroborates_fact is False

    stale = dataclasses.replace(
        finding, value="different", request_id="REQ-STALE", finding_id="")
    with pytest.raises(InvestigationRefused) as exc:
        first.apply_finding(stale)
    assert exc.value.code == "STALE_FINDING"


def test_adapter_findings_are_deterministic(b17_member_port):
    first = _find(b17_member_port, "length")
    second = _find(b17_member_port, "length")
    assert first.finding_id == second.finding_id
    assert first.as_mapping() == second.as_mapping()
    json.dumps(first.as_mapping(), sort_keys=True)


def test_registry_with_adapters_is_deterministic_and_single_port(
        b17_member_port, b17_feature_port, b17_constraint_port,
        b17_case_port, st2_case_port):
    registry = EngineRegistry((
        b17_member_port, b17_feature_port, b17_constraint_port,
        b17_case_port, st2_case_port))
    model = _model("B17")
    request = _request("section")
    matching = registry.ports_for(request, entity_type="MEMBER")
    ids = [port.capability.engine_id for port in matching]
    assert ids == sorted(ids)
    assert b17_member_port.capability.engine_id in ids
    assert b17_feature_port.capability.engine_id in ids
    assert b17_constraint_port.capability.engine_id in ids
    assert b17_case_port.capability.engine_id in ids

    before = model.as_mapping()
    result = registry.investigate(
        b17_member_port.capability.engine_id, request, model)
    assert result
    assert model.as_mapping() == before
    assert result == registry.investigate(
        b17_member_port.capability.engine_id, request, model)

    only_feature = registry.ports_for(
        _request("section", entity_id="B17"), entity_type="MEMBER")
    assert b17_feature_port.capability.engine_id in {
        port.capability.engine_id for port in only_feature}


def test_no_adapter_emits_approval_or_fabricator_authority(
        b17_member_port, b17_feature_port, b17_constraint_port,
        b17_case_port, st2_case_port):
    forbidden_authority = {
        AUTHORITY_ENGINEER_APPROVAL,
        AUTHORITY_FABRICATOR_INTERPRETATION,
        AUTHORITY_FABRICATOR_PREFERENCE,
    }
    samples = (
        (b17_member_port, "B17", ("section", "length", "member_type")),
        (b17_feature_port, "B17", ("section", "length", "member_type")),
        (b17_constraint_port, "B17", ("length", "member_type")),
        (b17_case_port, "B17", ("identity", "length", "member_type")),
        (st2_case_port, "ST2", (
            "identity", "stringer_cut_length",
            "rise_ffl_discrepancy_mm", "structural_connections")),
    )
    for port, entity_id, fields in samples:
        for field in fields:
            finding = _find(port, field, entity_id=entity_id)
            assert finding.authority_class not in forbidden_authority
            assert finding.status in (
                FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
                CONFLICTED, ENGINEERING_APPROVAL_REQUIRED)
