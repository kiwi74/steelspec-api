"""M2.0 — evidence vocabulary and named-person confirmation tests.

The tests use synthetic people and authority references.  They prove the
mechanics only; they do not claim that any real person is authorised.
"""
from __future__ import annotations

import dataclasses
import types

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine import evidence_vocabulary as ev
from app.cad_engine import field_evidence_status as fes
from app.cad_engine import human_decision as hd
from app.cad_engine.detailer_practice import AssumedValue
from app.cad_engine.evidence_vocabulary import (
    ASSUMED,
    CONFIRMED,
    DERIVED,
    OBSERVED,
    UNRESOLVED,
    USER_FACING_STATUSES,
    Assumption,
    ConfirmationRecord,
    ConfirmationRefused,
    EvidenceDisposition,
    EvidenceRuleViolation,
    ObservationRecord,
    legacy_to_user_facing,
    promotion_to_user_facing,
)
from app.cad_engine.geometry_evidence import (
    GeometryField,
    GeometrySource,
    assumed_field,
    conflicted_field,
    confirmed_field,
    derived_field,
    fact_field,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
)
from tests.confirmation_test_support import (
    synthetic_confirmation,
    trusted_project_role_verification,
)

SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


def _confirmation(**overrides) -> ConfirmationRecord:
    """Synthetic valid confirmation, with the test-support token attached."""
    return synthetic_confirmation(**overrides)


def _assumption(**overrides) -> Assumption:
    values = dict(
        rule_id="R4",
        source_citation="S001 note 4",
        drawing_flag="A1: BOLT GRADE 8.8/S ASSUMED R4 — CONFIRM AT ENGINEER APPROVAL",
    )
    values.update(overrides)
    return Assumption(**values)


def _source() -> GeometrySource:
    return GeometrySource(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", drawing_number="S401", revision="E",
        page_number=12, detail_reference="24/S101")


def test_the_five_user_facing_statuses_are_exactly_the_required_set():
    assert USER_FACING_STATUSES == (OBSERVED, DERIVED, ASSUMED, UNRESOLVED, CONFIRMED)


def test_legacy_fact_is_observed_not_confirmed():
    disposition = legacy_to_user_facing(
        FACT, source_present=True, value_present=True)
    assert disposition.status == OBSERVED
    assert disposition.confirmation is None
    assert disposition.blocked is False


def test_valid_confirmation_makes_a_source_supported_fact_confirmed():
    disposition = legacy_to_user_facing(
        FACT, source_present=True, value_present=True,
        confirmation=_confirmation())
    assert disposition.status == CONFIRMED
    assert disposition.confirmation is not None
    assert disposition.confirmation.valid


@pytest.mark.parametrize("overrides", [
    {"confirmed_by": ""},
    {"source_reference": ""},
    {"confirmed_on": "not-a-date"},
    {"project_id": ""},
    {"entity_id": ""},
    {"authority_basis": ""},
    {"authority_basis": "NONE"},
    {"authority_basis": " NONE "},
    {"authority_basis": "none"},
    {"authority_basis": " none "},
])
def test_a_confirmation_missing_a_required_element_is_refused_at_construction(
        overrides):
    with pytest.raises(ConfirmationRefused):
        _confirmation(**overrides)


@pytest.mark.parametrize("overrides", [
    {"authority_verified": False},
    {"identity_status": "UNVERIFIED_EXTERNAL_RESPONDENT"},
    {"value": None},
    {"_authority_token": None},
])
def test_an_invalid_confirmation_never_produces_confirmed(overrides):
    record = _confirmation(**overrides)
    assert record.valid is False
    disposition = legacy_to_user_facing(
        FACT, source_present=True, value_present=True, confirmation=record)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.reason == "CONFIRMATION_RECORD_INVALID"


def test_user_facing_confirmed_without_a_valid_record_is_unresolved():
    record = _confirmation(_authority_token=None)
    assert record.valid is False
    disposition = legacy_to_user_facing(CONFIRMED, confirmation=record)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.reason == "CONFIRMED_WITHOUT_VALID_RECORD"


def test_confirmation_assert_valid_refuses_an_unverified_record():
    record = _confirmation(authority_verified=False)
    assert record.valid is False
    assert "AUTHORITY_NOT_VERIFIED" in record.invalid_reasons
    with pytest.raises(ConfirmationRefused):
        record.assert_valid()


def test_legacy_fact_without_a_source_is_unresolved_and_blocked():
    disposition = legacy_to_user_facing(FACT)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.reason == "FACT_WITHOUT_SOURCE"


def test_conflicted_and_missing_remain_blocked_or_missing():
    conflicted = legacy_to_user_facing(CONFLICTED, conflict_id="C-1")
    assert conflicted.status == UNRESOLVED
    assert conflicted.blocked is True
    missing = legacy_to_user_facing(NOT_ESTABLISHED)
    assert missing.status == UNRESOLVED
    assert missing.blocked is False
    approval = legacy_to_user_facing(ENGINEERING_APPROVAL_REQUIRED)
    assert approval.status == UNRESOLVED
    assert approval.requires_approval is True


def test_inference_is_assumed_only_with_rule_source_and_visible_flag():
    plain = legacy_to_user_facing(INFERENCE)
    assert plain.status == UNRESOLVED
    assert plain.reason == "INFERENCE_NOT_RULE_BACKED"

    assumed = legacy_to_user_facing(INFERENCE, assumption=_assumption())
    assert assumed.status == ASSUMED
    assert assumed.requires_approval is True
    with pytest.raises(EvidenceRuleViolation):
        _assumption(rule_id="")
    with pytest.raises(EvidenceRuleViolation):
        _assumption(source_citation="")
    with pytest.raises(EvidenceRuleViolation):
        _assumption(drawing_flag="")


def test_assumed_without_a_valid_assumption_is_blocked():
    disposition = legacy_to_user_facing(ASSUMED)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True


def test_observation_capture_never_requires_engineer_approval():
    observation = ObservationRecord(
        field="weld_size", value="6", source_reference="detail 38/S401",
        captured_by="SYNTHETIC FABRICATOR", captured_on="2026-11-13",
        interpretation="The printed size looks like 6 mm.",
        question="Is the weld all round?",
        proposed_resolution="Confirm with the engineer.")
    assert observation.status == OBSERVED
    assert observation.as_mapping()["approval_required"] is False
    with pytest.raises(EvidenceRuleViolation):
        ObservationRecord(field="weld_size", value="6", approval_required=True)


def test_evidence_disposition_refuses_confirmed_without_a_valid_record():
    with pytest.raises(ConfirmationRefused):
        EvidenceDisposition(status=CONFIRMED)
    with pytest.raises(EvidenceRuleViolation):
        EvidenceDisposition(status=ASSUMED)


def test_geometry_field_preserves_legacy_status_and_adds_user_facing_status():
    source = _source()
    observed = fact_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source)
    assert observed.status == FACT
    assert observed.user_facing_status == OBSERVED
    assert observed.confirmed is False

    confirmed = confirmed_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source,
        project_id="P-SYNTHETIC",
        confirmation=_confirmation(
            field="outline_thickness_mm", value=10))
    assert confirmed.status == FACT
    assert confirmed.user_facing_status == CONFIRMED
    assert confirmed.confirmed is True

    assumed = assumed_field(
        "PART", "P1", "hole_diameter_mm", 18, assumption=_assumption(),
        source=source)
    assert assumed.status == INFERENCE
    assert assumed.user_facing_status == ASSUMED

    conflicted = conflicted_field(
        "PART", "P1", "bolt_grade", conflict_id="C-1",
        reason="two readings", recorded_value="8.8")
    assert conflicted.user_facing_status == UNRESOLVED
    assert conflicted.confirmation_disposition.blocked is True

    derived = derived_field(
        "PART", "P1", "outline_length_mm", 350, source=source,
        calculation="170 + 180")
    assert derived.user_facing_status == DERIVED


def test_promoted_source_supported_fact_is_observed_until_confirmed():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})

    def claim(confirmation=None):
        return ep.EvidenceClaim(
            entity_type="PART", entity_id="SS-PT-T1",
            field="outline_thickness_mm", value=8,
            source_status="A_PRINTED_FACT",
            authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
            supporting_text="180x70x8 CLEAT", method="OCR_CALLOUT",
            detail_scope="24/S101", origin="TEST",
            confirmation=confirmation)

    observed_decision = ep.evaluate_claim(claim(), context)
    assert observed_decision.status == ep.PROMOTED_FACT
    assert observed_decision.user_facing_status == OBSERVED
    assert observed_decision.user_facing_status != CONFIRMED

    confirmed_decision = ep.evaluate_claim(
        claim(_confirmation(
            field="outline_thickness_mm", value=8,
            entity_id="SS-PT-T1")), context)
    assert confirmed_decision.status == ep.PROMOTED_FACT
    # The convenience property has no project context, so it must fail closed.
    assert confirmed_decision.user_facing_status == UNRESOLVED
    confirmed = promotion_to_user_facing(
        confirmed_decision, project_id="P-SYNTHETIC")
    assert confirmed.status == CONFIRMED


def test_ai_extraction_is_observed_candidate_never_confirmed():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})
    claim = ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1", field="bolt_size",
        value="M12", source_status="A_PRINTED_FACT",
        authority=ep.AUTHORITY_AI_EXTRACTED, source=source,
        supporting_text="M12 BOLTS", method="OCR_CALLOUT",
        detail_scope="24/S101", origin="TEST")
    decision = ep.evaluate_claim(claim, context)
    assert decision.status == ep.CANDIDATE
    disposition = promotion_to_user_facing(decision)
    assert disposition.status == OBSERVED
    assert disposition.status != CONFIRMED


def test_blocked_promotion_is_unresolved_and_blocked():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})
    claim = ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1", field="bolt_grade",
        value="HD", source_status="A_PRINTED_FACT",
        authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
        supporting_text="H.D. BOLTS", method="OCR_CALLOUT",
        detail_scope="24/S101", origin="TEST")
    decision = ep.evaluate_claim(claim, context)
    assert decision.status == ep.BLOCKED_SEMANTIC
    disposition = promotion_to_user_facing(decision)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True


def test_confirmation_must_match_the_field_and_value():
    source = _source()
    with pytest.raises(ConfirmationRefused):
        fact_field(
            "PART", "P1", "outline_thickness_mm", 10, source=source,
            project_id="P-SYNTHETIC",
            confirmation=_confirmation(field="bolt_grade", value="8.8/S"))
    with pytest.raises(ConfirmationRefused):
        fact_field(
            "PART", "P1", "outline_thickness_mm", 10, source=source,
            project_id="P-SYNTHETIC",
            confirmation=_confirmation(
                field="outline_thickness_mm", value=12))


def test_promotion_refuses_a_confirmation_for_another_field():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})
    claim = ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1",
        field="outline_thickness_mm", value=8,
        source_status="A_PRINTED_FACT",
        authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
        supporting_text="180x70x8 CLEAT", method="OCR_CALLOUT",
        detail_scope="24/S101", origin="TEST",
        confirmation=_confirmation(
            field="bolt_grade", value="8.8/S", entity_id="SS-PT-T1"))
    decision = ep.evaluate_claim(claim, context)
    disposition = promotion_to_user_facing(
        decision, project_id="P-SYNTHETIC")
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.reason == "CONFIRMATION_FIELD_MISMATCH"


def test_project_role_authority_remains_unestablished():
    assert hd.PROJECT_ROLE_AUTHORITY_ESTABLISHED is False


def _engineering_decision(
    *, verified: bool, trusted: bool = True,
) -> hd.HumanDecision:
    if trusted:
        verification = trusted_project_role_verification(
            verified=verified,
            project_id="P-SYNTHETIC",
            user_id="eng-1",
            role=hd.OWNER_ENGINEER,
            authority_reference="SYNTHETIC-TEST-ROLE-1" if verified else None,
            verification_basis=(
                "SYNTHETIC_TEST_PROJECT_ROLE_VERIFICATION" if verified
                else "NONE"),
            blocking_reasons=() if verified else ("NO_TEST_ROLE",))
    else:
        verification = hd.ProjectRoleVerification(
            verified=verified,
            project_id="P-SYNTHETIC",
            user_id="eng-1",
            role=hd.OWNER_ENGINEER,
            authority_reference="SYNTHETIC-TEST-ROLE-1" if verified else None,
            verification_basis=(
                "SYNTHETIC_TEST_PROJECT_ROLE_VERIFICATION" if verified
                else "NONE"),
            blocking_reasons=() if verified else ("NO_TEST_ROLE",))
    actor = hd.DecisionActor(
        identity="eng-1",
        role=hd.OWNER_ENGINEER,
        identity_status=hd.IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
        authority_basis=hd.AUTHORITY_ENGINEER_CONFIRMATION,
        authentication_status=hd.AUTHENTICATION_AUTHENTICATED,
        project_role_verification=verification)
    return hd.HumanDecision(
        request_id="REQ-1",
        project_id="P-SYNTHETIC",
        entity_id="B2",
        field="section",
        category=hd.ENGINEERING_CONFIRMATION,
        owner=hd.OWNER_ENGINEER,
        required_authority=hd.AUTHORITY_ENGINEER_CONFIRMATION,
        actor=actor,
        response_kind=hd.RESPONSE_CONFIRM,
        project_revision=1,
        response_value="200UB30",
        rationale="SYNTHETIC_TEST_FIXTURE",
        source_provenance=hd.SourceProvenance(
            document_reference="S101 rev F page 5",
            channel="SYNTHETIC_TEST"),
        decided_at="2026-11-13",
        lifecycle_status=hd.LIFECYCLE_RECORDED,
        authority_status=hd.AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    )


def test_confirmation_from_decision_requires_a_trusted_verified_role():
    verified = hd.confirmation_from_decision(_engineering_decision(verified=True))
    assert verified.valid is True
    assert verified.confirmed_by == "eng-1"
    assert verified.role == hd.OWNER_ENGINEER
    assert verified.authority_verified is True
    assert verified.authority_trusted is True
    assert verified.project_id == "P-SYNTHETIC"
    assert verified.entity_id == "B2"

    unverified = hd.confirmation_from_decision(
        _engineering_decision(verified=False))
    assert unverified.valid is False
    assert "AUTHORITY_NOT_VERIFIED" in unverified.invalid_reasons
    disposition = legacy_to_user_facing(
        FACT, source_present=True, value_present=True,
        confirmation=unverified)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True


def test_hand_built_verified_verification_is_untrusted():
    forged = hd.confirmation_from_decision(
        _engineering_decision(verified=True, trusted=False))
    assert forged.valid is False
    assert "AUTHORITY_NOT_TRUSTED" in forged.invalid_reasons


def test_hand_built_confirmation_record_is_untrusted():
    hand_built = ConfirmationRecord(
        field="section", value="200UB30", confirmed_by="eng-1",
        role="ENGINEER", confirmed_on="2026-11-13",
        source_reference="S101 rev F page 5",
        project_id="P-SYNTHETIC", entity_id="B2",
        authority_reference="SYNTHETIC-TEST-ROLE-1",
        authority_verified=True,
        authority_basis="SYNTHETIC_TEST_PROJECT_ROLE_VERIFICATION",
        identity_status="AUTHENTICATED_WORKSPACE_MEMBER")
    assert hand_built.valid is False
    assert "AUTHORITY_NOT_TRUSTED" in hand_built.invalid_reasons


def test_production_verifier_remains_fail_closed():
    verification = hd.UnavailableProjectRoleVerifier().verify_project_role(
        project_id="P-SYNTHETIC", user_id="eng-1",
        claimed_role=hd.OWNER_ENGINEER,
        identity_status=hd.IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER)
    assert verification.verified is False
    assert verification.authority_trusted is False
    decision = _engineering_decision(verified=True)
    decision = dataclasses.replace(
        decision,
        actor=dataclasses.replace(
            decision.actor, project_role_verification=verification))
    record = hd.confirmation_from_decision(decision)
    assert record.valid is False
    assert "AUTHORITY_NOT_VERIFIED" in record.invalid_reasons


def test_confirmation_from_decision_rejects_project_and_user_mismatch():
    decision = _engineering_decision(verified=True)
    project_mismatch = dataclasses.replace(decision, project_id="P-OTHER")
    record = hd.confirmation_from_decision(project_mismatch)
    assert record.valid is False
    assert "AUTHORITY_NOT_VERIFIED" in record.invalid_reasons

    user_mismatch = dataclasses.replace(
        decision, actor=dataclasses.replace(decision.actor, identity="other"))
    record = hd.confirmation_from_decision(user_mismatch)
    assert record.valid is False
    assert "AUTHORITY_NOT_VERIFIED" in record.invalid_reasons


def test_confirmation_from_decision_rejects_role_lifecycle_and_category():
    decision = _engineering_decision(verified=True)
    with pytest.raises(ConfirmationRefused) as role_error:
        hd.confirmation_from_decision(dataclasses.replace(
            decision,
            actor=dataclasses.replace(decision.actor, role=hd.OWNER_FABRICATOR)))
    assert role_error.value.args[0] == "CONFIRMATION_ROLE_MISMATCH"

    with pytest.raises(ConfirmationRefused) as lifecycle_error:
        hd.confirmation_from_decision(dataclasses.replace(
            decision, lifecycle_status=hd.LIFECYCLE_OPEN))
    assert lifecycle_error.value.args[0] == "CONFIRMATION_DECISION_NOT_RECORDED"

    with pytest.raises(ConfirmationRefused) as category_error:
        hd.confirmation_from_decision(dataclasses.replace(
            decision, category=hd.DESIGN_FACT))
    assert category_error.value.args[0] == "CONFIRMATION_CATEGORY_INVALID"


def test_confirmation_from_decision_rejects_field_and_value_overrides():
    decision = _engineering_decision(verified=True)
    with pytest.raises(ConfirmationRefused) as field_error:
        hd.confirmation_from_decision(decision, field="other_field")
    assert field_error.value.args[0] == "CONFIRMATION_FIELD_MISMATCH"
    with pytest.raises(ConfirmationRefused) as value_error:
        hd.confirmation_from_decision(decision, value="999UB999")
    assert value_error.value.args[0] == "CONFIRMATION_VALUE_MISMATCH"


def test_confirmation_from_decision_requires_a_response_value():
    decision = dataclasses.replace(
        _engineering_decision(verified=True), response_value=None)
    with pytest.raises(ConfirmationRefused) as error:
        hd.confirmation_from_decision(decision)
    assert error.value.args[0] == "CONFIRMATION_VALUE_REQUIRED"


def test_confirmation_from_decision_requires_a_source_and_date():
    decision = _engineering_decision(verified=True)
    no_source = dataclasses.replace(
        decision, source_provenance=None)
    with pytest.raises(ConfirmationRefused):
        hd.confirmation_from_decision(no_source)
    no_date = dataclasses.replace(decision, decided_at=None)
    with pytest.raises(ConfirmationRefused):
        hd.confirmation_from_decision(no_date)


def test_with_confirmation_refuses_mismatched_field_and_value():
    source = _source()
    base = fact_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source,
        project_id="P-SYNTHETIC")
    with pytest.raises(ConfirmationRefused) as field_error:
        base.with_confirmation(_confirmation(field="bolt_grade", value=10))
    assert field_error.value.args[0] == "CONFIRMATION_FIELD_MISMATCH"

    with pytest.raises(ConfirmationRefused) as value_error:
        base.with_confirmation(_confirmation(
            field="outline_thickness_mm", value=12))
    assert value_error.value.args[0] == "CONFIRMATION_VALUE_MISMATCH"


def test_direct_geometry_field_refuses_mismatched_confirmation():
    source = _source()
    with pytest.raises(ConfirmationRefused) as error:
        GeometryField(
            entity_type="PART", entity_id="P1",
            field="outline_thickness_mm", value=10, status=FACT,
            source=source, project_id="P-SYNTHETIC",
            confirmation=_confirmation(field="bolt_grade", value="8.8/S"))
    assert error.value.args[0] == "CONFIRMATION_FIELD_MISMATCH"


def test_confirmation_attachment_requires_matching_project_and_entity():
    source = _source()
    base = fact_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source,
        project_id="P-SYNTHETIC")
    with pytest.raises(ConfirmationRefused) as project_error:
        base.with_confirmation(_confirmation(
            field="outline_thickness_mm", value=10, project_id="P-OTHER"))
    assert project_error.value.args[0] == "CONFIRMATION_PROJECT_MISMATCH"

    with pytest.raises(ConfirmationRefused) as entity_error:
        base.with_confirmation(_confirmation(
            field="outline_thickness_mm", value=10, entity_id="P2"))
    assert entity_error.value.args[0] == "CONFIRMATION_ENTITY_MISMATCH"

    no_project = fact_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source)
    with pytest.raises(ConfirmationRefused) as missing_error:
        no_project.with_confirmation(_confirmation(
            field="outline_thickness_mm", value=10))
    assert missing_error.value.args[0] == "CONFIRMATION_PROJECT_REQUIRED"


def test_none_confirmation_value_never_confirms_a_geometry_field():
    source = _source()
    record = _confirmation(field="outline_thickness_mm", value=None)
    assert record.valid is False
    assert "CONFIRMATION_VALUE_MISSING" in record.invalid_reasons

    field = fact_field(
        "PART", "P1", "outline_thickness_mm", 10, source=source,
        project_id="P-SYNTHETIC", confirmation=record)
    assert field.user_facing_status == UNRESOLVED
    assert field.confirmed is False
    assert field.confirmation_disposition.blocked is True

    with pytest.raises(ConfirmationRefused):
        confirmed_field(
            "PART", "P1", "outline_thickness_mm", 10, source=source,
            project_id="P-SYNTHETIC", confirmation=record)


def test_remaining_legacy_statuses_map_fail_closed():
    not_established = legacy_to_user_facing(NOT_ESTABLISHED)
    assert not_established.status == UNRESOLVED
    assert not_established.reason == "NOT_ESTABLISHED"

    unresolved = legacy_to_user_facing("UNRESOLVED")
    assert unresolved.status == UNRESOLVED
    assert unresolved.reason == "UNRESOLVED"

    unrecognised = legacy_to_user_facing("SOMETHING_ELSE")
    assert unrecognised.status == UNRESOLVED
    assert unrecognised.blocked is True
    assert unrecognised.reason == "UNRECOGNISED_LEGACY_STATUS"


def test_derived_and_observed_require_explicit_provenance():
    derived = legacy_to_user_facing(DERIVED)
    assert derived.status == UNRESOLVED
    assert derived.blocked is True
    assert derived.reason == "DERIVED_WITHOUT_SOURCE"
    assert legacy_to_user_facing(
        DERIVED, source_present=True).reason == "DERIVED_WITHOUT_CALCULATION"

    observed = legacy_to_user_facing(OBSERVED)
    assert observed.status == UNRESOLVED
    assert observed.blocked is True
    assert observed.reason == "OBSERVATION_WITHOUT_SOURCE"
    assert legacy_to_user_facing(
        OBSERVED, source_present=True).reason == "OBSERVATION_WITHOUT_VALUE"

    fact = legacy_to_user_facing(FACT, source_present=True)
    assert fact.status == UNRESOLVED
    assert fact.blocked is True
    assert fact.reason == "VALUE_MISSING"


def test_promoted_derived_requires_source_and_calculation():
    with_calc = types.SimpleNamespace(
        status=ep.PROMOTED_DERIVED,
        claim=types.SimpleNamespace(
            source=object(), calculation="1 + 1", value=2))
    assert promotion_to_user_facing(with_calc).status == DERIVED

    no_calc = types.SimpleNamespace(
        status=ep.PROMOTED_DERIVED,
        claim=types.SimpleNamespace(
            source=object(), calculation=None, value=2))
    disposition = promotion_to_user_facing(no_calc)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True

    no_source = types.SimpleNamespace(
        status=ep.PROMOTED_DERIVED,
        claim=types.SimpleNamespace(
            source=None, calculation="1 + 1", value=2))
    disposition = promotion_to_user_facing(no_source)
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True


def test_requires_approval_maps_assumed_only_with_a_rule():
    decision = types.SimpleNamespace(status=ep.REQUIRES_APPROVAL, claim=None)
    without_rule = promotion_to_user_facing(decision)
    assert without_rule.status == UNRESOLVED
    assert without_rule.requires_approval is True
    assert without_rule.reason == "REQUIRES_APPROVAL_WITHOUT_RULE"

    with_rule = promotion_to_user_facing(
        decision, assumption=_assumption())
    assert with_rule.status == ASSUMED
    assert with_rule.requires_approval is True


def test_candidate_without_source_is_unresolved():
    decision = types.SimpleNamespace(
        status=ep.CANDIDATE,
        claim=types.SimpleNamespace(source=None))
    disposition = promotion_to_user_facing(decision)
    assert disposition.status == UNRESOLVED
    assert disposition.reason == "CANDIDATE_WITHOUT_SOURCE"


def test_fabricator_decision_promotion_is_observed_never_confirmed():
    claim = ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1",
        field="fabrication_mark", value="PM-1",
        source_status="A_PRINTED_FACT",
        authority=ep.AUTHORITY_FABRICATOR_PREFERENCE,
        source=None, origin="TEST")
    decision = ep.evaluate_claim(claim)
    assert decision.status == ep.FABRICATOR_DECISION
    disposition = promotion_to_user_facing(decision)
    assert disposition.status == OBSERVED
    assert disposition.status != CONFIRMED


def test_promotion_none_confirmation_value_never_confirms():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})
    claim = ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1",
        field="outline_thickness_mm", value=8,
        source_status="A_PRINTED_FACT",
        authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
        supporting_text="180x70x8 CLEAT", method="OCR_CALLOUT",
        detail_scope="24/S101", origin="TEST",
        confirmation=_confirmation(
            field="outline_thickness_mm", value=None,
            entity_id="SS-PT-T1"))
    decision = ep.evaluate_claim(claim, context)
    assert decision.status == ep.PROMOTED_FACT
    disposition = promotion_to_user_facing(
        decision, project_id="P-SYNTHETIC")
    assert disposition.status == UNRESOLVED
    assert disposition.blocked is True
    assert disposition.status != CONFIRMED


def test_promotion_requires_matching_project_and_entity():
    source = ep.SourceAddress(
        source_id="synthetic-source", file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E", detail_reference="24/S101",
        bbox=(10.0, 20.0, 30.0, 40.0))
    context = ep.PromotionContext(
        admitted_source_ids=frozenset({"synthetic-source"}),
        entity_details={"SS-PT-T1": frozenset({"24/S101"})})

    def decision(confirmation):
        decision = ep.evaluate_claim(
            ep.EvidenceClaim(
                entity_type="PART", entity_id="SS-PT-T1",
                field="outline_thickness_mm", value=8,
                source_status="A_PRINTED_FACT",
                authority=ep.AUTHORITY_SOURCE_SUPPORTED, source=source,
                supporting_text="180x70x8 CLEAT", method="OCR_CALLOUT",
                detail_scope="24/S101", origin="TEST",
                confirmation=confirmation),
            context)
        assert decision.status == ep.PROMOTED_FACT
        return decision

    project_mismatch = promotion_to_user_facing(
        decision(_confirmation(
            field="outline_thickness_mm", value=8,
            entity_id="SS-PT-T1", project_id="P-OTHER")),
        project_id="P-SYNTHETIC")
    assert project_mismatch.status == UNRESOLVED
    assert project_mismatch.reason == "CONFIRMATION_PROJECT_MISMATCH"

    entity_mismatch = promotion_to_user_facing(
        decision(_confirmation(
            field="outline_thickness_mm", value=8,
            entity_id="OTHER")),
        project_id="P-SYNTHETIC")
    assert entity_mismatch.status == UNRESOLVED
    assert entity_mismatch.reason == "CONFIRMATION_ENTITY_MISMATCH"

    missing_project = promotion_to_user_facing(
        decision(_confirmation(
            field="outline_thickness_mm", value=8,
            entity_id="SS-PT-T1")))
    assert missing_project.status == UNRESOLVED
    assert missing_project.reason == "CONFIRMATION_PROJECT_REQUIRED"

    value_mismatch = promotion_to_user_facing(
        decision(_confirmation(
            field="outline_thickness_mm", value=9,
            entity_id="SS-PT-T1")),
        project_id="P-SYNTHETIC")
    assert value_mismatch.status == UNRESOLVED
    assert value_mismatch.reason == "CONFIRMATION_VALUE_MISMATCH"


def test_assumption_adapts_a_real_assumed_value():
    value = AssumedValue(
        field="bolt_grade", value=8.8, unit="", rule_id="R4",
        rule_title="High-strength bolts",
        source_citation="S001 note 4", basis="SHOP_STANDARD")
    assumption = Assumption.from_assumed_value(value)
    assert assumption.rule_id == "R4"
    assert assumption.source_citation == "S001 note 4"
    assert "ASSUMED (R4)" in assumption.drawing_flag
    assert assumption.valid is True


def test_mirrored_promotion_constants_match_evidence_promotion():
    assert ev.PROMOTION_PROMOTED_FACT == ep.PROMOTED_FACT
    assert ev.PROMOTION_PROMOTED_DERIVED == ep.PROMOTED_DERIVED
    assert ev.PROMOTION_CANDIDATE == ep.CANDIDATE
    assert ev.PROMOTION_REQUIRES_APPROVAL == ep.REQUIRES_APPROVAL
    assert ev.PROMOTION_FABRICATOR_DECISION == ep.FABRICATOR_DECISION
    assert ev.PROMOTION_BLOCKED_CONFLICT == ep.BLOCKED_CONFLICT
    assert ev.PROMOTION_BLOCKED_PREFIX == "BLOCKED_"
    assert all(
        status.startswith(ev.PROMOTION_BLOCKED_PREFIX)
        for status in ep.BLOCKED_STATUSES)


def test_user_facing_constants_are_the_same_objects():
    assert ev.OBSERVED is fes.OBSERVED
    assert ev.ASSUMED is fes.ASSUMED
    assert ev.CONFIRMED is fes.CONFIRMED
    assert ev.USER_FACING_STATUSES is fes.USER_FACING_STATUSES
