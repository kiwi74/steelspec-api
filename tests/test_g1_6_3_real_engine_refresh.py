"""G1.6.3 — bounded real-engine refresh integration tests.

These tests prove that the new invocation layer can drive the existing G1.1,
G1.4 and G1.5 engines afresh and that the coordinator preserves the established
B17/ST2 evidence boundaries.

B17 is genuinely re-invoked from the admitted design evidence.  ST2's current
G1.4 reconstructor ignores its supplied evidence and uses fixed evidence
constants; this test documents that limitation explicitly and does not claim
ST2 is evidence-refreshable.
"""
from __future__ import annotations

from app.cad_engine.a006_source_registry import (
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.engine_adapters import (
    FeatureReconstructionPort,
    MemberReconstructionPort,
    SarsfieldCrossDrawingCasePort,
)
from app.cad_engine.evidence_promotion import AUTHORITY_SOURCE_SUPPORTED
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.investigation_contracts import (
    REQUEST_MISSING,
    REQUEST_REASONS,
    EngineCapability,
    EvidenceAddress,
    InvestigationBudget,
    InvestigationRequest,
)
from app.cad_engine.investigation_coordinator import InvestigationCoordinator
from app.cad_engine.investigation_invocation import (
    ENGINE_FINDING_AUTHORITIES,
    EngineDescriptor,
    InvestigationEvidence,
)
from app.cad_engine.member_geometry_reconstruction import (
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

_FIELD_STATUSES = (
    FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
    CONFLICTED, ENGINEERING_APPROVAL_REQUIRED)

B17_TARGET_FIELDS = (
    "section",
    "length",
    "quantity",
    "member_type",
    "grade",
    "start",
    "end",
    "member_top_level",
    "member_bottom_level",
    "fabrication_orientation",
    "grid_band_span_mm",
)

ST2_TARGET_FIELDS = (
    "stringer_cut_length",
    "rise_ffl_discrepancy_mm",
    "rise_deck_discrepancy_mm",
    "structural_connections",
    "section_ee_st2_instance_ambiguity",
    "stringer_project_quantity",
    "st2_instance_count",
    "b6_association",
    "stair_slope_geometry_mm",
)

B17_MEMBER = "G1.1-MEMBER:B17"
B17_FEATURE = "G1.4-FEATURE:B17"
B17_CASE = "G1.5-SARSFIELD:B17"
ST2_FEATURE = "G1.4-FEATURE:ST2"
ST2_CASE = "G1.5-SARSFIELD:ST2"

_DESIGN_SOURCE_IDS = {
    STRUCTURAL_DESIGN_SOURCE_ID,
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
}


def _address(source_id, drawing, page, revision):
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    assert registered is not None
    return EvidenceAddress(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        content_sha256=registered.content_sha256,
        drawing_number=drawing,
        page_number=page,
        revision=revision)


_ADDRESSES = (
    _address(STRUCTURAL_DESIGN_SOURCE_ID, "S101", 4, "F"),
    _address(A1_ARCHITECTURAL_SOURCE_ID, "C-02.03", 8, "C"),
    _address(A3_ARCHITECTURAL_SOURCE_ID, "C-07.11", 15, "B"),
)

_B17_SOURCES = default_sarsfield_design_sources()
_ST2_SOURCES = default_sarsfield_design_sources()
_B17_INPUTS = _evidence()
_ST2_INPUTS = {"admitted_sources": _ST2_SOURCES}

_ENGINE_INPUTS = {
    B17_MEMBER: _B17_INPUTS,
    B17_FEATURE: _B17_INPUTS,
    B17_CASE: _B17_INPUTS,
    ST2_FEATURE: _ST2_INPUTS,
    ST2_CASE: _ST2_INPUTS,
}


def _capability(engine_id, entity_type, fields):
    return EngineCapability(
        engine_id=engine_id,
        engine_version="1.0",
        entity_types=(entity_type,),
        fields=tuple(fields),
        request_kinds=REQUEST_REASONS,
        finding_kinds=_FIELD_STATUSES,
        authority_class=AUTHORITY_SOURCE_SUPPORTED,
        pure=True,
        deterministic=True)


def _descriptor(engine_id, entity_type, fields):
    return EngineDescriptor(capability=_capability(
        engine_id, entity_type, fields))


class _BaseDriver:
    descriptor: EngineDescriptor

    @property
    def engine_id(self):
        return self.descriptor.engine_id

    @property
    def engine_version(self):
        return self.descriptor.engine_version


class B17MemberRefreshDriver(_BaseDriver):
    descriptor = _descriptor(B17_MEMBER, "MEMBER", B17_TARGET_FIELDS)

    def investigate(self, request, model, evidence):
        inputs = evidence.inputs_for(self.engine_id)
        member = reconstruct_member_from_design_evidence(**inputs)
        port = MemberReconstructionPort(
            member,
            canonical_entity_id=request.entity_id,
            engine_id=self.engine_id,
            engine_version=self.engine_version)
        return port.investigate(request, model)


class B17FeatureRefreshDriver(_BaseDriver):
    descriptor = _descriptor(B17_FEATURE, "MEMBER", B17_TARGET_FIELDS)

    def investigate(self, request, model, evidence):
        inputs = evidence.inputs_for(self.engine_id)
        member = reconstruct_member_from_design_evidence(**inputs)
        feature = B17FeatureAdapter().reconstruct(
            member, admitted_sources=inputs["admitted_sources"])
        port = FeatureReconstructionPort(
            feature,
            canonical_entity_id=request.entity_id,
            engine_id=self.engine_id,
            engine_version=self.engine_version)
        return port.investigate(request, model)


class B17CaseRefreshDriver(_BaseDriver):
    descriptor = _descriptor(
        B17_CASE, "MEMBER", B17_TARGET_FIELDS + ("identity",))

    def investigate(self, request, model, evidence):
        inputs = evidence.inputs_for(self.engine_id)
        member = reconstruct_member_from_design_evidence(**inputs)
        case = build_b17_case(
            member, admitted_sources=inputs["admitted_sources"])
        port = SarsfieldCrossDrawingCasePort(
            case,
            engine_id=self.engine_id,
            engine_version=self.engine_version)
        return port.investigate(request, model)


class ST2FeatureRefreshDriver(_BaseDriver):
    descriptor = _descriptor(ST2_FEATURE, "FEATURE", ST2_TARGET_FIELDS)

    def investigate(self, request, model, evidence):
        # ST2's G1.4 reconstructor ignores the supplied evidence and uses its
        # fixed evidence constants.  The evidence snapshot is only revision-
        # bound here; this is not genuine evidence refresh.
        inputs = evidence.inputs_for(self.engine_id)
        feature = ST2FeatureReconstructor().reconstruct(
            admitted_sources=inputs["admitted_sources"])
        port = FeatureReconstructionPort(
            feature,
            canonical_entity_id=request.entity_id,
            engine_id=self.engine_id,
            engine_version=self.engine_version)
        return port.investigate(request, model)


class ST2CaseRefreshDriver(_BaseDriver):
    descriptor = _descriptor(
        ST2_CASE, "FEATURE", ST2_TARGET_FIELDS + ("identity",))

    def investigate(self, request, model, evidence):
        inputs = evidence.inputs_for(self.engine_id)
        feature = ST2FeatureReconstructor().reconstruct(
            admitted_sources=inputs["admitted_sources"])
        case = build_st2_case(feature)
        port = SarsfieldCrossDrawingCasePort(
            case,
            engine_id=self.engine_id,
            engine_version=self.engine_version)
        return port.investigate(request, model)


class SarsfieldProvider:
    def evidence_for(self, requests, model):
        return InvestigationEvidence(
            project_revision=model.revision,
            addresses=_ADDRESSES,
            engine_inputs=_ENGINE_INPUTS,
            evidence_complete=True)


def _model():
    return ProjectModel(
        project_id="P1",
        revision=0,
        entities=(
            ProjectEntity(entity_id="B17", entity_type="MEMBER"),
            ProjectEntity(entity_id="ST2", entity_type="FEATURE")))


def _requests(entity_id, fields):
    return tuple(
        InvestigationRequest(
            project_id="P1",
            entity_id=entity_id,
            field=field,
            question=f"What is {field}?",
            reason=REQUEST_MISSING,
            project_revision=0)
        for field in fields)


def _run(drivers, entity_id, fields):
    coordinator = InvestigationCoordinator(tuple(drivers), SarsfieldProvider())
    return coordinator.run(_model(), _requests(entity_id, fields))


def _outcomes(run):
    return {field: outcome for _, field, outcome in run.outcomes}


# --------------------------------------------------------------------------------------
# B17
# --------------------------------------------------------------------------------------
def test_b17_multi_engine_refresh_preserves_limitations():
    run = _run(
        (B17MemberRefreshDriver(), B17FeatureRefreshDriver(),
         B17CaseRefreshDriver()),
        "B17", B17_TARGET_FIELDS + ("identity",))

    assert run.dispatches == 34
    assert run.findings_applied == 34
    assert run.rounds == 1
    assert run.model.revision == 2
    assert run.stop_reason == "CONTRADICTED"

    section = run.model.field("B17", "section")
    assert section.status == FACT
    assert section.value == "250x250x8 SHS"
    assert len(section.fact_finding_ids) == 3

    length = run.model.field("B17", "length")
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert length.admitted is False
    assert length.fact_finding_ids == ()

    quantity = run.model.field("B17", "quantity")
    assert quantity.status == UNRESOLVED
    assert quantity.value is None

    identity = run.model.field("B17", "identity")
    assert identity.status == FACT
    assert identity.value == "SAME_ENTITY"
    identity_findings = [
        item for item in run.model.findings
        if item.entity_id == "B17" and item.field == "identity"]
    assert identity_findings
    assert any(
        "instance_status=UNRESOLVED" in item.statement
        for item in identity_findings)
    assert any(
        "quantity_status=UNRESOLVED" in item.statement
        for item in identity_findings)

    member_type = run.model.field("B17", "member_type")
    assert member_type.status == CONFLICTED
    assert member_type.value is None
    assert any(
        item.entity_id == "B17" and item.field == "member_type"
        for item in run.model.contradictions)

    grade = run.model.field("B17", "grade")
    assert grade.status == NOT_ESTABLISHED
    assert grade.value is None
    for name in (
            "start", "end", "member_top_level", "member_bottom_level",
            "fabrication_orientation"):
        field = run.model.field("B17", name)
        assert field.status == NOT_ESTABLISHED, name
        assert field.value is None, name

    grid_span = run.model.field("B17", "grid_band_span_mm")
    assert grid_span.status == INFERENCE
    assert grid_span.value == 2050.0

    outcomes = _outcomes(run)
    assert outcomes["section"] == "RESOLVED"
    assert outcomes["length"] == "EVIDENCE_EXHAUSTED"
    assert outcomes["quantity"] == "EVIDENCE_EXHAUSTED"
    assert outcomes["identity"] == "RESOLVED"
    assert outcomes["member_type"] == "CONTRADICTED"
    assert outcomes["grade"] == "EVIDENCE_EXHAUSTED"


def test_b17_findings_only_cite_admitted_design_sources():
    run = _run(
        (B17MemberRefreshDriver(), B17FeatureRefreshDriver(),
         B17CaseRefreshDriver()),
        "B17", B17_TARGET_FIELDS)
    for finding in run.model.findings:
        for address in finding.evidence:
            assert address.source_id in _DESIGN_SOURCE_IDS
            assert address.role in DESIGN_SOURCE_ROLES
            lower = f"{address.source_id} {address.file_name}".lower()
            for token in ("assy", "fab", "iso", "fabricat", "draughtsman"):
                assert token not in lower, (token, address.file_name)


def test_b17_findings_never_emit_approval_or_permission_authority():
    run = _run(
        (B17MemberRefreshDriver(), B17FeatureRefreshDriver(),
         B17CaseRefreshDriver()),
        "B17", B17_TARGET_FIELDS)
    for finding in run.model.findings:
        assert finding.authority_class in ENGINE_FINDING_AUTHORITIES
        assert "fabrication_permission" not in finding.field
        assert "engineering_approval" not in finding.field


# --------------------------------------------------------------------------------------
# ST2
# --------------------------------------------------------------------------------------
def test_st2_multi_engine_refresh_preserves_limitations():
    run = _run(
        (ST2FeatureRefreshDriver(), ST2CaseRefreshDriver()),
        "ST2", ST2_TARGET_FIELDS + ("identity",))

    assert run.dispatches == 19
    assert run.findings_applied == 19
    assert run.rounds == 1
    assert run.model.revision == 2
    assert run.stop_reason == "ESCALATED"

    cut = run.model.field("ST2", "stringer_cut_length")
    assert cut.status == NOT_ESTABLISHED
    assert cut.value is None

    for name in ("rise_ffl_discrepancy_mm", "rise_deck_discrepancy_mm"):
        field = run.model.field("ST2", name)
        assert field.status == ENGINEERING_APPROVAL_REQUIRED
        assert field.value is None
        values = [
            item.value for item in run.model.findings
            if item.entity_id == "ST2" and item.field == name
            and item.value is not None]
        assert values, name
    assert any(
        item.value == 15.0 for item in run.model.findings
        if item.entity_id == "ST2" and item.field == "rise_ffl_discrepancy_mm")
    assert any(
        item.value == 35.0 for item in run.model.findings
        if item.entity_id == "ST2" and item.field == "rise_deck_discrepancy_mm")

    connections = run.model.field("ST2", "structural_connections")
    assert connections.status == ENGINEERING_APPROVAL_REQUIRED

    section_ee = run.model.field(
        "ST2", "section_ee_st2_instance_ambiguity")
    assert section_ee.status == UNRESOLVED

    for name in ("stringer_project_quantity", "st2_instance_count"):
        assert run.model.field("ST2", name).status == UNRESOLVED

    identity = run.model.field("ST2", "identity")
    assert identity.status == FACT
    assert identity.value == "SAME_ENTITY"
    identity_findings = [
        item for item in run.model.findings
        if item.entity_id == "ST2" and item.field == "identity"]
    assert identity_findings
    assert any(
        "instance_status=UNRESOLVED" in item.statement
        for item in identity_findings)
    assert any(
        "quantity_status=UNRESOLVED" in item.statement
        for item in identity_findings)

    b6 = run.model.field("ST2", "b6_association")
    assert b6.status not in DECIDED_STATUSES
    b6_findings = [
        item for item in run.model.findings
        if item.entity_id == "ST2" and item.field == "b6_association"]
    assert b6_findings
    assert any(
        "section match is not identity" in item.statement
        for item in b6_findings)

    slope = run.model.field("ST2", "stair_slope_geometry_mm")
    assert slope.status == DERIVED
    assert slope.value == 4768.4
    assert cut.status == NOT_ESTABLISHED

    outcomes = _outcomes(run)
    assert outcomes["stringer_cut_length"] == "EVIDENCE_EXHAUSTED"
    assert outcomes["rise_ffl_discrepancy_mm"] == "ESCALATED"
    assert outcomes["rise_deck_discrepancy_mm"] == "ESCALATED"
    assert outcomes["structural_connections"] == "ESCALATED"
    assert outcomes["section_ee_st2_instance_ambiguity"] == "EVIDENCE_EXHAUSTED"
    assert outcomes["identity"] == "RESOLVED"
    assert outcomes["stair_slope_geometry_mm"] == "RESOLVED"


def test_st2_driver_does_not_refresh_from_supplied_evidence():
    driver = ST2FeatureRefreshDriver()
    request = _requests("ST2", ("stringer_cut_length",))[0]
    model = _model()
    first = InvestigationEvidence(
        project_revision=0,
        addresses=_ADDRESSES,
        engine_inputs={
            ST2_FEATURE: {
                "admitted_sources": _ST2_SOURCES,
                "__tag__": "first",
            }},
        evidence_complete=True)
    second = InvestigationEvidence(
        project_revision=0,
        addresses=_ADDRESSES,
        engine_inputs={
            ST2_FEATURE: {
                "admitted_sources": _ST2_SOURCES,
                "__tag__": "second",
            }},
        evidence_complete=True)
    assert first.digest != second.digest
    first_finding = driver.investigate(request, model, first)[0]
    second_finding = driver.investigate(request, model, second)[0]
    assert first_finding == second_finding
    assert first_finding.status == NOT_ESTABLISHED


# --------------------------------------------------------------------------------------
# Determinism
# --------------------------------------------------------------------------------------
def test_repeated_b17_runs_are_deterministic():
    def build():
        return _run(
            (B17MemberRefreshDriver(), B17FeatureRefreshDriver(),
             B17CaseRefreshDriver()),
            "B17", B17_TARGET_FIELDS)

    first = build()
    second = build()
    assert first.as_mapping() == second.as_mapping()
    assert first.model.history_digest() == second.model.history_digest()
