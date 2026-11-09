"""G1.6.4 Slice 2 — fabricator-first workflow tests."""
from __future__ import annotations

import dataclasses
import json

import pytest

from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY
from app.cad_engine.evidence_promotion import (
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
    MANUFACTURING_FIELDS,
)
from app.cad_engine.field_evidence_status import (
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
)
from app.cad_engine.human_decision import (
    AUTHENTICATION_AUTHENTICATED,
    AUTHENTICATION_UNVERIFIED,
    AUTHORITY_AUTHORITATIVE,
    AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    AUTHORITY_REFERRED,
    AUTHORITY_REJECTED,
    CONFLICT_REQUIRES_RECONCILIATION,
    DESIGN_FACT,
    ENGINEERING_CONFIRMATION,
    FABRICATOR_DECISION,
    FORMAL_ENGINEERING_APPROVAL,
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT,
    LIFECYCLE_OPEN,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REFERRED,
    LIFECYCLE_SUPERSEDED,
    OWNER_FABRICATOR,
    OWNER_ENGINEER,
    OWNER_UNRESOLVED,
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
from app.cad_engine.project_structural_model import (
    ProjectEntity,
    ProjectModel,
    merge_field_findings,
)

REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id("a006-design-structural-38958")
assert REGISTERED is not None

AUTH_BY_STATUS = {
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER: AUTHENTICATION_AUTHENTICATED,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT: AUTHENTICATION_UNVERIFIED,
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


def _finding(
    *,
    field="fabrication_mark",
    value="OLD-MARK",
    status=FACT,
    authority=AUTHORITY_SOURCE_SUPPORTED,
    project_revision=0,
):
    return Finding(
        project_id="P1",
        entity_id="B17",
        field=field,
        status=status,
        authority_class=authority,
        engine_id="E1",
        engine_version="1.0",
        project_revision=project_revision,
        value=value,
        evidence=(_address(),),
        statement=f"{field} evidence")


def _model(*, revision=0, findings=(), unresolved=()):
    return ProjectModel(
        project_id="P1",
        revision=revision,
        entities=(ProjectEntity(entity_id="B17", entity_type="MEMBER"),),
        findings=tuple(findings),
        unresolved=tuple(unresolved))


def _field(model, entity_id, field):
    active = tuple(
        item for item in model.findings
        if item.entity_id == entity_id and item.field == field
        and item.superseded_by is None)
    return merge_field_findings(entity_id, field, active)


class TrustedRoleVerifier:
    """Test-only stand-in for a trusted server-side project-role result."""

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
    status=IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    basis=AUTHORITY_FABRICATOR_PREFERENCE,
    identity="user-fabricator-1",
):
    return DecisionActor(
        identity=identity,
        role=role,
        identity_status=status,
        authentication_status=AUTH_BY_STATUS[status],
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


def _apply(state, request, actor, *, verifier=None, response_kind=None,
           response_value="NEW-MARK"):
    if response_kind is None:
        response_kind = (
            RESPONSE_PROVIDE_VALUE
            if request.category == FABRICATOR_DECISION
            else RESPONSE_ADD_COMMENT)
    record = build_decision_request_record(request)
    decision = record_decision(
        request,
        actor=actor,
        response_kind=response_kind,
        model=state.ledger.model,
        ledger=state.ledger,
        response_value=response_value,
        role_verifier=verifier)
    result = apply_human_decision_round(
        state, requests=(record,), decisions=(decision,),
        role_verifier=verifier)
    return result, decision


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------
def test_all_manufacturing_fields_are_fabricator_owned():
    assert MANUFACTURING_FIELDS == frozenset({
        "fabrication_mark", "orientation", "slot_cutout"})
    for field in sorted(MANUFACTURING_FIELDS):
        request = _request(field)
        assert request.category == FABRICATOR_DECISION
        assert request.owner == OWNER_FABRICATOR
        assert request.fabricator_first is True
        assert request.required_authority == AUTHORITY_FABRICATOR_PREFERENCE


def test_fabricator_request_is_first_without_engineer_signature():
    request = _request("fabrication_mark")
    assert request.allowed_response_kinds
    mapping = request.as_mapping()
    assert not any("sign" in str(key).lower() for key in mapping)
    assert not any(
        "sign" in str(value).lower()
        for value in mapping.values() if isinstance(value, str))


@pytest.mark.parametrize(
    "field", ["fabrication_orientation", "fabrication_assembly"])
def test_fabrication_orientation_and_assembly_are_not_fabricator_owned(field):
    request = _request(field)
    assert request.category == DESIGN_FACT
    assert request.owner == OWNER_UNRESOLVED
    assert request.fabricator_first is False
    with pytest.raises(InvestigationRefused) as exc:
        request_decision(
            project_id="P1", entity_id="B17", field=field,
            question="q", why_blocking="b", project_revision=0,
            category=FABRICATOR_DECISION)
    assert exc.value.code == "DECISION_CATEGORY_NOT_COMPATIBLE"


def test_fabrication_orientation_is_not_aliased_to_orientation():
    orientation = _request("orientation")
    fabrication_orientation = _request("fabrication_orientation")
    assert orientation.category == FABRICATOR_DECISION
    assert orientation.owner == OWNER_FABRICATOR
    assert fabrication_orientation.category == DESIGN_FACT
    assert fabrication_orientation.owner != OWNER_FABRICATOR
    assert orientation.request_id != fabrication_orientation.request_id


def test_quantity_is_not_fabricator_owned_and_request_is_referred():
    request = _request("quantity")
    assert request.category == DESIGN_FACT
    assert request.owner == OWNER_UNRESOLVED
    record = build_decision_request_record(request)
    assert record.status == LIFECYCLE_REFERRED
    assert record.history
    with pytest.raises(InvestigationRefused) as exc:
        request_decision(
            project_id="P1", entity_id="B17", field="quantity",
            question="q", why_blocking="b", project_revision=0,
            category=FABRICATOR_DECISION)
    assert exc.value.code == "DECISION_CATEGORY_NOT_COMPATIBLE"


def test_identity_and_approval_fields_are_not_fabricator_owned():
    identity = _request("identity")
    assert identity.category == DESIGN_FACT
    assert identity.owner == OWNER_UNRESOLVED
    assert build_decision_request_record(identity).status == LIFECYCLE_REFERRED

    approval = _request("engineering_approval")
    assert approval.category == FORMAL_ENGINEERING_APPROVAL
    assert approval.owner == OWNER_ENGINEER
    assert approval.owner != OWNER_FABRICATOR


# ---------------------------------------------------------------------------
# Fabricator-first authority and referral
# ---------------------------------------------------------------------------
def test_fabricator_decision_is_authoritative_only_with_trusted_role():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    state = InvestigationHumanDecisionState.from_model(_model())
    result, decision = _apply(
        state, _request(), _actor(), verifier=verifier)
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert decision.lifecycle_status == LIFECYCLE_RECORDED
    assert result.state.request_by_id(
        decision.request_id).status == LIFECYCLE_RECORDED
    assert result.state.model.findings == state.model.findings


def test_fabricator_on_design_fact_is_referred_not_authoritative():
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    state = InvestigationHumanDecisionState.from_model(_model(
        findings=(_finding(field="section", value="250x250x8 SHS"),)))
    result, decision = _apply(
        state, _request("section"), _actor(), verifier=verifier)
    assert decision.authority_status == AUTHORITY_REFERRED
    assert decision.lifecycle_status == LIFECYCLE_REFERRED
    assert result.state.model.findings == state.model.findings
    field = _field(result.state.model, "B17", "section")
    assert field.status == FACT
    assert field.value == "250x250x8 SHS"


def test_fabricator_on_quantity_is_referred_and_quantity_unresolved():
    state = InvestigationHumanDecisionState.from_model(
        _model(unresolved=("B17.quantity",)))
    result, decision = _apply(
        state, _request("quantity"), _actor(), response_kind=RESPONSE_ADD_COMMENT,
        response_value=None)
    assert decision.authority_status == AUTHORITY_REFERRED
    assert result.state.model.findings == state.model.findings
    assert result.state.model.unresolved == ("B17.quantity",)


@pytest.mark.parametrize(
    "field", ["fabrication_orientation", "fabrication_assembly"])
def test_fabricator_on_unowned_fabrication_fields_is_referred(field):
    state = InvestigationHumanDecisionState.from_model(_model())
    result, decision = _apply(
        state, _request(field), _actor(), response_kind=RESPONSE_ADD_COMMENT,
        response_value=None)
    assert decision.authority_status == AUTHORITY_REFERRED
    assert result.state.model.findings == state.model.findings
    assert f"B17.{field}" not in {
        finding.field for finding in result.state.model.findings}


def test_unverified_external_respondent_is_not_authoritative():
    verifier = TrustedRoleVerifier({("P1", "user-external", "FABRICATOR")})
    actor = _actor(
        status=IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT,
        identity="user-external")
    state = InvestigationHumanDecisionState.from_model(_model())
    result, decision = _apply(
        state, _request(), actor, verifier=verifier)
    assert decision.authority_status == AUTHORITY_REFERRED
    assert decision.lifecycle_status == LIFECYCLE_REFERRED
    assert result.state.model.findings == state.model.findings


def test_referral_request_history_is_immutable():
    request = _request("quantity")
    record = build_decision_request_record(request)
    assert record.status == LIFECYCLE_REFERRED
    transition = record.history[0]
    assert transition.from_status == LIFECYCLE_OPEN
    assert transition.to_status == LIFECYCLE_REFERRED
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.status = LIFECYCLE_OPEN
    assert record.status == LIFECYCLE_REFERRED
    assert record.history == (transition,)
    json.dumps(record.as_mapping(), sort_keys=True)


def test_fabricator_conflict_with_printed_finding_is_preserved():
    finding = _finding(field="fabrication_mark", value="OLD-MARK")
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    state = InvestigationHumanDecisionState.from_model(
        _model(findings=(finding,)))
    result, decision = _apply(
        state, _request(), _actor(), verifier=verifier,
        response_value="NEW-MARK")
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert decision.conflict_status == CONFLICT_REQUIRES_RECONCILIATION
    assert finding.finding_id in decision.conflicting_finding_ids
    assert result.state.model.findings == (finding,)
    assert _field(
        result.state.model, "B17", "fabrication_mark").value == "OLD-MARK"


# ---------------------------------------------------------------------------
# Engineering confirmation is never an approval
# ---------------------------------------------------------------------------
def test_engineering_confirmation_cannot_clear_engineering_approval():
    finding = _finding(
        field="section", value=None, status=ENGINEERING_APPROVAL_REQUIRED,
        authority=AUTHORITY_REFERRAL)
    state = InvestigationHumanDecisionState.from_model(
        _model(findings=(finding,)))
    assert _field(
        state.model, "B17", "section").status == ENGINEERING_APPROVAL_REQUIRED

    verifier = TrustedRoleVerifier({("P1", "user-engineer-1", "ENGINEER")})
    actor = _actor(
        role=OWNER_ENGINEER, basis=AUTHORITY_ENGINEER_CONFIRMATION,
        identity="user-engineer-1")
    result, decision = _apply(
        state, _request("section", category=ENGINEERING_CONFIRMATION), actor,
        verifier=verifier, response_kind=RESPONSE_CONFIRM,
        response_value="250x250x8 SHS")
    assert decision.category == ENGINEERING_CONFIRMATION
    assert decision.authority_status == AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    assert decision.further_confirmation_required is True
    assert _field(
        result.state.model, "B17", "section").status == ENGINEERING_APPROVAL_REQUIRED
    assert result.state.model.findings == (finding,)


def test_fabricator_decision_never_changes_design_fields():
    findings = (
        _finding(field="section", value="250x250x8 SHS", status=FACT),
        _finding(field="fabrication_mark", value="OLD-MARK", status=FACT),
    )
    state = InvestigationHumanDecisionState.from_model(
        _model(findings=findings))
    verifier = TrustedRoleVerifier({("P1", "user-fabricator-1", "FABRICATOR")})
    result, decision = _apply(
        state, _request(), _actor(), verifier=verifier)
    assert decision.authority_status == AUTHORITY_AUTHORITATIVE
    assert result.state.model.findings == state.model.findings
    assert result.state.model.entities == state.model.entities
    assert result.state.model.evidence_inventory == (
        state.model.evidence_inventory)
    assert result.state.model.unresolved == state.model.unresolved
