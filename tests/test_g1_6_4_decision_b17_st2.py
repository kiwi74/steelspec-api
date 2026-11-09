"""G1.6.4 Slice 2 — B17/ST2 invariant preservation tests.

The B17 and ST2 project models are built from the existing G1.1/G1.4/G1.5
reconstruction adapters, without reading any PDF or fabrication output.  The
mandatory Slice 2 invariant is that a human decision never changes those
design facts.
"""
from __future__ import annotations

import pytest

from app.cad_engine.engine_adapters import SarsfieldCrossDrawingCasePort
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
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
from app.cad_engine.human_decision import (
    AUTHENTICATION_AUTHENTICATED,
    AUTHORITY_AUTHORITATIVE,
    AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    AUTHORITY_REFERRED,
    APPROVAL_NOT_AN_APPROVAL,
    ENGINEERING_CONFIRMATION,
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REFERRED,
    OWNER_ENGINEER,
    OWNER_FABRICATOR,
    ProjectRoleVerification,
    RESPONSE_ADD_COMMENT,
    RESPONSE_CONFIRM,
    RESPONSE_PROVIDE_VALUE,
    DecisionActor,
    build_decision_request_record,
    record_decision,
    request_decision,
)
from app.cad_engine.investigation_contracts import (
    REQUEST_MISSING,
    InvestigationRequest,
)
from app.cad_engine.investigation_human_decision_state import (
    InvestigationHumanDecisionState,
)
from app.cad_engine.investigation_human_decision_transaction import (
    apply_human_decision_round,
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

B17_FIELDS = (
    "section", "length", "grid_band_span_mm", "member_type", "quantity",
    "grade", "start", "end", "fabrication_orientation",
    "fabrication_assembly",
)
ST2_FIELDS = (
    "design_identity", "stringer_cut_length", "rise_ffl_discrepancy_mm",
    "rise_deck_discrepancy_mm", "structural_connections",
    "section_ee_st2_instance_ambiguity", "stringer_project_quantity",
    "st2_instance_count", "b6_association", "stair_slope_geometry_mm",
    "fabrication_orientation", "fabrication_assembly",
)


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


def _actor(*, role, basis, identity):
    return DecisionActor(
        identity=identity,
        role=role,
        identity_status=IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
        authentication_status=AUTHENTICATION_AUTHENTICATED,
        authority_basis=basis)


def _fabricator():
    return _actor(
        role=OWNER_FABRICATOR,
        basis=AUTHORITY_FABRICATOR_PREFERENCE,
        identity="user-fabricator-1")


def _engineer():
    return _actor(
        role=OWNER_ENGINEER,
        basis=AUTHORITY_ENGINEER_CONFIRMATION,
        identity="user-engineer-1")


def _build_model(case, entity_id, entity_type, fields):
    port = SarsfieldCrossDrawingCasePort(case)
    model = ProjectModel(
        project_id="P1",
        revision=0,
        entities=(ProjectEntity(
            entity_id=entity_id, entity_type=entity_type),))
    for field in fields:
        request = InvestigationRequest(
            project_id="P1",
            entity_id=entity_id,
            field=field,
            question=f"What is {field}?",
            reason=REQUEST_MISSING,
            project_revision=model.revision)
        for finding in port.investigate(request, model):
            model = model.apply_finding(finding)
    return model


@pytest.fixture(scope="module")
def b17_model():
    sources = default_sarsfield_design_sources()
    member = reconstruct_member_from_design_evidence(**_evidence())
    case = build_b17_case(member, admitted_sources=sources)
    return _build_model(case, "B17", "MEMBER", B17_FIELDS)


@pytest.fixture(scope="module")
def st2_model():
    sources = default_sarsfield_design_sources()
    feature = ST2FeatureReconstructor().reconstruct(
        admitted_sources=sources)
    case = build_st2_case(feature)
    return _build_model(case, "ST2", "FEATURE", ST2_FIELDS)


def _state(model):
    return InvestigationHumanDecisionState.from_model(model)


def _default_response_kind(request):
    if RESPONSE_PROVIDE_VALUE in request.allowed_response_kinds:
        return RESPONSE_PROVIDE_VALUE
    if RESPONSE_ADD_COMMENT in request.allowed_response_kinds:
        return RESPONSE_ADD_COMMENT
    return request.allowed_response_kinds[0]


def _decide_and_apply(
    state, *, entity_id, field, actor, verifier,
    response_kind=None, response_value=None, category=None,
):
    request = request_decision(
        project_id="P1",
        entity_id=entity_id,
        field=field,
        question=f"What is {field}?",
        why_blocking=f"{field} blocks the package",
        project_revision=state.revision,
        category=category)
    if response_kind is None:
        response_kind = _default_response_kind(request)
        if response_kind == RESPONSE_CONFIRM and not response_value:
            response_kind = request.allowed_response_kinds[0]
    record = build_decision_request_record(request)
    decision = record_decision(
        request,
        actor=actor,
        response_kind=response_kind,
        model=state.ledger.model,
        ledger=state.ledger,
        response_value=response_value,
        role_verifier=verifier,
        existing_decisions=state.human_decisions)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    return result, decision


def _unchanged(result, model):
    return (
        result.state.model.findings == model.findings
        and result.state.model.entities == model.entities
        and result.state.model.evidence_inventory == model.evidence_inventory
        and result.state.model.contradictions == model.contradictions
        and result.state.model.unresolved == model.unresolved)


# ---------------------------------------------------------------------------
# B17
# ---------------------------------------------------------------------------
def test_b17_invariants_are_preserved_by_a_fabricator_decision(b17_model):
    state = _state(b17_model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    result, decision = _decide_and_apply(
        state, entity_id="B17", field="fabrication_mark",
        actor=_fabricator(), verifier=verifier, response_value="B17-M1")
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert _unchanged(result, b17_model)

    section = b17_model.field("B17", "section")
    length = b17_model.field("B17", "length")
    grid = b17_model.field("B17", "grid_band_span_mm")
    member_type = b17_model.field("B17", "member_type")
    quantity = b17_model.field("B17", "quantity")
    assert section.status == FACT
    assert section.value == "250x250x8 SHS"
    assert length.status == INFERENCE
    assert length.value == 380.0
    assert length.admitted is False
    assert grid.status == INFERENCE
    assert grid.value == 2050.0
    assert grid.field == "grid_band_span_mm"
    assert length.value != grid.value
    assert member_type.status == CONFLICTED
    assert member_type.value is None
    assert quantity.status == UNRESOLVED
    for field in ("grade", "start", "end", "fabrication_orientation",
                  "fabrication_assembly"):
        assert b17_model.field("B17", field).status == NOT_ESTABLISHED


def test_b17_fabricator_decision_cannot_resolve_design_facts(b17_model):
    state = _state(b17_model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    for field in (
            "length", "quantity", "member_type", "grade", "start", "end",
            "fabrication_orientation", "fabrication_assembly"):
        result, decision = _decide_and_apply(
            state, entity_id="B17", field=field, actor=_fabricator(),
            verifier=verifier)
        assert decision.authority_status in (
            AUTHORITY_REFERRED, AUTHORITY_RECORDED_NOT_AUTHORITATIVE)
        assert _unchanged(result, b17_model)
    assert b17_model.field("B17", "length").status == INFERENCE
    assert b17_model.field("B17", "quantity").status == UNRESOLVED
    assert b17_model.field("B17", "member_type").status == CONFLICTED
    assert b17_model.field(
        "B17", "fabrication_orientation").status == NOT_ESTABLISHED
    assert b17_model.field(
        "B17", "fabrication_assembly").status == NOT_ESTABLISHED


# ---------------------------------------------------------------------------
# ST2
# ---------------------------------------------------------------------------
def test_st2_invariants_are_preserved_by_a_fabricator_decision(st2_model):
    state = _state(st2_model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    result, decision = _decide_and_apply(
        state, entity_id="ST2", field="fabrication_mark",
        actor=_fabricator(), verifier=verifier, response_value="ST2-M1")
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert _unchanged(result, st2_model)

    cut = st2_model.field("ST2", "stringer_cut_length")
    ffl = st2_model.field("ST2", "rise_ffl_discrepancy_mm")
    deck = st2_model.field("ST2", "rise_deck_discrepancy_mm")
    connections = st2_model.field("ST2", "structural_connections")
    section_ee = st2_model.field(
        "ST2", "section_ee_st2_instance_ambiguity")
    project_quantity = st2_model.field("ST2", "stringer_project_quantity")
    instance_count = st2_model.field("ST2", "st2_instance_count")
    b6 = st2_model.field("ST2", "b6_association")
    slope = st2_model.field("ST2", "stair_slope_geometry_mm")

    assert cut.status == NOT_ESTABLISHED
    assert cut.value is None
    assert ffl.status == ENGINEERING_APPROVAL_REQUIRED
    assert deck.status == ENGINEERING_APPROVAL_REQUIRED
    assert connections.status == ENGINEERING_APPROVAL_REQUIRED
    assert section_ee.status == UNRESOLVED
    assert project_quantity.status == UNRESOLVED
    assert instance_count.status == UNRESOLVED
    assert b6.status == NOT_ESTABLISHED
    assert b6.value is None
    assert slope.status == DERIVED
    assert slope.value == 4768.4
    slope_finding = next(
        item for item in st2_model.findings
        if item.field == "stair_slope_geometry_mm")
    assert "never a stringer cut length" in slope_finding.statement
    assert "4,768.4" in slope_finding.statement
    assert cut.value != slope.value


def test_st2_fabricator_cannot_become_engineering_approval(st2_model):
    state = _state(st2_model)
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    for field in (
            "stringer_cut_length", "rise_ffl_discrepancy_mm",
            "rise_deck_discrepancy_mm", "structural_connections",
            "section_ee_st2_instance_ambiguity", "stringer_project_quantity",
            "st2_instance_count", "b6_association"):
        result, decision = _decide_and_apply(
            state, entity_id="ST2", field=field, actor=_fabricator(),
            verifier=verifier)
        assert decision.authority_status in (
            AUTHORITY_REFERRED, AUTHORITY_RECORDED_NOT_AUTHORITATIVE)
        assert _unchanged(result, st2_model)
    assert st2_model.field("ST2", "stringer_cut_length").status == (
        NOT_ESTABLISHED)
    assert st2_model.field("ST2", "rise_ffl_discrepancy_mm").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2_model.field("ST2", "rise_deck_discrepancy_mm").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2_model.field("ST2", "structural_connections").status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2_model.field("ST2", "b6_association").status == NOT_ESTABLISHED


def test_st2_engineering_confirmation_is_not_an_approval(st2_model):
    state = _state(st2_model)
    verifier = TrustedRoleVerifier({("P1", "user-engineer-1", "ENGINEER")})
    result, decision = _decide_and_apply(
        state, entity_id="ST2", field="stringer_cut_length",
        actor=_engineer(), verifier=verifier,
        category=ENGINEERING_CONFIRMATION, response_kind=RESPONSE_CONFIRM,
        response_value="4768.4 mm")
    assert decision.category == ENGINEERING_CONFIRMATION
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert decision.lifecycle_status == LIFECYCLE_RECORDED
    assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
    assert decision.fabrication_permission_granted is False
    assert _unchanged(result, st2_model)
    assert st2_model.field("ST2", "stringer_cut_length").status == (
        NOT_ESTABLISHED)
    assert st2_model.field("ST2", "stair_slope_geometry_mm").status == DERIVED


def test_every_b17_st2_decision_is_not_an_approval(b17_model, st2_model):
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    for model, entity_id in ((b17_model, "B17"), (st2_model, "ST2")):
        state = _state(model)
        _, decision = _decide_and_apply(
            state, entity_id=entity_id, field="fabrication_mark",
            actor=_fabricator(), verifier=verifier, response_value="MARK")
        assert decision.approval_status == APPROVAL_NOT_AN_APPROVAL
        assert decision.fabrication_permission_granted is False
        assert decision.formal_approval_required is False
