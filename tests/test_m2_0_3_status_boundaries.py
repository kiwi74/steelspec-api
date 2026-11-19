"""M2.0.3 — fail-closed status-boundary regression tests.

These tests prove the three conversion defects are closed:

* ``status_for_value`` never promotes an unknown status to FACT;
* the component/connection geometry engines never turn an unknown admitted
  status into a FACT;
* promotion CANDIDATE preserves unresolved, not-established, assumption,
  approval-required, confirmed-source and promoted-derived distinctions.

They also prove the valid legacy FACT/DERIVED conversions and the fabrication
readiness gates are unchanged.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine import field_evidence_status as fes
from app.cad_engine import evidence_vocabulary as ev
from app.cad_engine.component_geometry_engine import _field_from_entry
from app.cad_engine.connection_geometry_engine import _part_field
from app.cad_engine.evidence_vocabulary import (
    Assumption,
    promotion_to_user_facing,
)
from tests.confirmation_test_support import synthetic_confirmation
from tests.test_real_world_m8_package_model_integration import _build_real

SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
SOURCE_ID = "synthetic-source"
SOURCE_FILES = {SOURCE_ID: "source.pdf"}
SOURCE_ROLES = {SOURCE_ID: "DESIGN_STRUCTURAL"}

UNKNOWN_STATUSES = (
    "OBSERVED",
    "CONFIRMED",
    "ASSUMED",
    "CANDIDATE",
    "REQUIRES_APPROVAL",
    "PROMOTED_DERIVED",
    "ARBITRARY_UNKNOWN_STATUS",
    "C_GRAPHICAL_OBSERVATION",
    "F_NOT_ADEQUATELY_EXAMINED",
)


def _assumption() -> Assumption:
    return Assumption(
        rule_id="R4",
        source_citation="S001 note 4",
        drawing_flag=(
            "A1: BOLT GRADE 8.8/S ASSUMED R4 — "
            "CONFIRM AT ENGINEER APPROVAL"),
        note="SYNTHETIC_TEST_FIXTURE")


def _source_payload(field: str = "outline_thickness_mm") -> dict:
    return {
        "source_id": SOURCE_ID,
        "file_name": "source.pdf",
        "drawing_number": "S401",
        "revision": "E",
        "page_number": 12,
        "detail_reference": "24/S101",
        "annotation_reference": field,
        "document_sha256": "0" * 64,
    }


def _entry(
    *, status: object = "A_PRINTED_FACT", value: object = 10,
    admitted: bool = True, source: bool = True,
    classification: str = "EXPLICITLY_SUPPORTED",
    conflict_id: str | None = None,
) -> dict:
    entry = {
        "value": value,
        "admitted": admitted,
        "classification": classification,
        "source": _source_payload() if source else None,
    }
    if status is not None:
        entry["status"] = status
    if conflict_id is not None:
        entry["conflict_id"] = conflict_id
    return entry


def _component_field(entry: dict):
    return _field_from_entry(
        "PART", "SS-PT-T1", "outline_thickness_mm", entry,
        source_files=SOURCE_FILES, source_roles=SOURCE_ROLES,
        missing_reason="missing synthetic evidence")


def _connection_field(entry: dict):
    return _part_field(
        {"field_evidence": {"outline_thickness_mm": entry}},
        "SS-PT-T1", "outline_thickness_mm",
        source_files=SOURCE_FILES, source_roles=SOURCE_ROLES,
        missing_reason="missing synthetic evidence")


# ---------------------------------------------------------------------------
# Scope A — status_for_value
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", UNKNOWN_STATUSES)
def test_status_for_value_unknown_status_with_value_is_not_fact(status):
    result = fes.status_for_value(10, stated_status=status)
    assert result == fes.NOT_ESTABLISHED
    assert result != fes.FACT
    assert result != fes.CONFIRMED


@pytest.mark.parametrize("status,expected", [
    ("A_PRINTED_FACT", fes.FACT),
    ("B_DERIVED", fes.DERIVED),
    ("C_OBSERVED_NOT_ASSIGNED", fes.INFERENCE),
    ("D_AMBIGUOUS_OBSERVATION", fes.UNRESOLVED),
    ("E_NOT_ESTABLISHED", fes.NOT_ESTABLISHED),
    ("FACT", fes.FACT),
    ("DERIVED", fes.DERIVED),
    ("UNRESOLVED", fes.UNRESOLVED),
    ("NOT_ESTABLISHED", fes.NOT_ESTABLISHED),
    ("ENGINEERING_APPROVAL_REQUIRED", fes.ENGINEERING_APPROVAL_REQUIRED),
])
def test_status_for_value_valid_legacy_statuses_are_preserved(status, expected):
    assert fes.status_for_value(10, stated_status=status) == expected


@pytest.mark.parametrize("classification,expected", [
    ("EXPLICITLY_SUPPORTED", fes.FACT),
    ("NOT_STATED", fes.NOT_ESTABLISHED),
    ("FACT", fes.FACT),
    ("DERIVED", fes.DERIVED),
    ("NOT_ESTABLISHED", fes.NOT_ESTABLISHED),
])
def test_status_for_value_valid_classifications_are_preserved(
        classification, expected):
    assert fes.status_for_value(10, classification=classification) == expected


def test_status_for_value_unknown_classification_is_not_fact():
    assert fes.status_for_value(
        10, classification="ARBITRARY_UNKNOWN_CLASS") == fes.NOT_ESTABLISHED


def test_status_for_value_unknown_status_is_not_rescued_by_classification():
    assert fes.status_for_value(
        10, stated_status="OBSERVED",
        classification="EXPLICITLY_SUPPORTED") == fes.NOT_ESTABLISHED


def test_status_for_value_without_evidence_keeps_legacy_behaviour():
    assert fes.status_for_value(10) == fes.FACT
    assert fes.status_for_value(None) == fes.NOT_ESTABLISHED


# ---------------------------------------------------------------------------
# Scope B — geometry engine fallbacks
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", UNKNOWN_STATUSES)
def test_component_geometry_unknown_status_is_unresolved_not_fact(status):
    field = _component_field(_entry(status=status))
    assert field.status == fes.UNRESOLVED
    assert field.status != fes.FACT
    assert field.user_facing_status == ev.UNRESOLVED
    assert field.user_facing_status != ev.CONFIRMED
    assert "unknown evidence status" in str(field.reason)


@pytest.mark.parametrize("status", UNKNOWN_STATUSES)
def test_connection_geometry_unknown_status_is_unresolved_not_fact(status):
    field = _connection_field(_entry(status=status))
    assert field.status == fes.UNRESOLVED
    assert field.status != fes.FACT
    assert field.user_facing_status == ev.UNRESOLVED
    assert field.user_facing_status != ev.CONFIRMED
    assert "unknown evidence status" in str(field.reason)


def test_component_geometry_missing_status_is_unresolved_not_fact():
    field = _component_field(_entry(status=None))
    assert field.status == fes.UNRESOLVED
    assert "missing evidence status" in str(field.reason)


def test_connection_geometry_missing_status_is_unresolved_not_fact():
    field = _connection_field(_entry(status=None))
    assert field.status == fes.UNRESOLVED
    assert "missing evidence status" in str(field.reason)


@pytest.mark.parametrize("status,expected", [
    ("A_PRINTED_FACT", fes.FACT),
    ("B_DERIVED", fes.DERIVED),
    ("C_OBSERVED_NOT_ASSIGNED", fes.INFERENCE),
    ("D_AMBIGUOUS_OBSERVATION", fes.UNRESOLVED),
    ("ENGINEERING_APPROVAL_REQUIRED", fes.ENGINEERING_APPROVAL_REQUIRED),
    ("CONFLICTED", fes.CONFLICTED),
])
def test_component_geometry_valid_legacy_statuses_are_preserved(
        status, expected):
    entry = _entry(status=status, conflict_id="C-1")
    field = _component_field(entry)
    assert field.status == expected


@pytest.mark.parametrize("status,expected", [
    ("A_PRINTED_FACT", fes.FACT),
    ("B_DERIVED", fes.DERIVED),
    ("C_OBSERVED_NOT_ASSIGNED", fes.INFERENCE),
    ("D_AMBIGUOUS_OBSERVATION", fes.UNRESOLVED),
    ("ENGINEERING_APPROVAL_REQUIRED", fes.ENGINEERING_APPROVAL_REQUIRED),
    ("CONFLICTED", fes.CONFLICTED),
])
def test_connection_geometry_valid_legacy_statuses_are_preserved(
        status, expected):
    entry = _entry(status=status, conflict_id="C-1")
    field = _connection_field(entry)
    assert field.status == expected


def test_component_geometry_unknown_status_without_value_is_not_established():
    field = _component_field(_entry(status="ARBITRARY_UNKNOWN_STATUS", value=None))
    assert field.status == fes.NOT_ESTABLISHED


def test_connection_geometry_unknown_status_without_value_is_not_established():
    field = _connection_field(
        _entry(status="ARBITRARY_UNKNOWN_STATUS", value=None))
    assert field.status == fes.NOT_ESTABLISHED


# ---------------------------------------------------------------------------
# Scope C — promotion mapping
# ---------------------------------------------------------------------------

def _source() -> ep.SourceAddress:
    return ep.SourceAddress(
        source_id=SOURCE_ID, file_name="source.pdf",
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=12,
        drawing_number="S401", revision="E",
        detail_reference="24/S101", bbox=(10.0, 20.0, 30.0, 40.0))


CONTEXT = ep.PromotionContext(
    admitted_source_ids=frozenset({SOURCE_ID}),
    entity_details={"SS-PT-T1": frozenset({"24/S101"})})


def _claim(
    source_status: object, *, value: object = 8,
    authority: str = ep.AUTHORITY_SOURCE_SUPPORTED,
    source: bool = True,
    source_verification_status: str | None = None,
    confirmation: object = None,
) -> ep.EvidenceClaim:
    return ep.EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1",
        field="outline_thickness_mm", value=value,
        source_status=source_status, authority=authority,
        source=_source() if source else None,
        supporting_text="180x70x8 CLEAT" if value is not None else None,
        method="OCR_CALLOUT", detail_scope="24/S101", origin="TEST",
        source_verification_status=source_verification_status,
        confirmation=confirmation)


def _decision(source_status: object, **claim_kwargs) -> ep.PromotionDecision:
    return ep.evaluate_claim(
        _claim(source_status, **claim_kwargs), CONTEXT)


@pytest.mark.parametrize("status", [
    "NOT_ESTABLISHED",
    "UNRESOLVED",
    "PRINTED_PARTIAL",
    "INCOMPLETE",
    "PARTIAL",
    "D_AMBIGUOUS_OBSERVATION",
    "PROMOTED_DERIVED",
    "ARBITRARY_UNKNOWN_STATUS",
])
def test_candidate_unresolved_statuses_never_become_observed(status):
    disposition = promotion_to_user_facing(_decision(status))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED
    assert disposition.status != ev.CONFIRMED
    assert disposition.blocked is True


def test_candidate_not_established_never_becomes_observed():
    disposition = promotion_to_user_facing(_decision("NOT_ESTABLISHED"))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED
    assert disposition.reason == "PROMOTION_NOT_ESTABLISHED"


def test_candidate_unresolved_never_becomes_observed():
    disposition = promotion_to_user_facing(_decision("UNRESOLVED"))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.reason == "PROMOTION_UNRESOLVED"


@pytest.mark.parametrize("status", ["ASSUMED", "INFERENCE"])
def test_candidate_assumption_without_a_rule_is_not_assumed(status):
    disposition = promotion_to_user_facing(_decision(status))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.ASSUMED
    assert disposition.requires_approval is True
    assert disposition.blocked is True
    assert disposition.reason == "ASSUMPTION_WITHOUT_RULE"


@pytest.mark.parametrize("status", ["ASSUMED", "INFERENCE"])
def test_candidate_assumption_with_a_valid_rule_is_assumed(status):
    disposition = promotion_to_user_facing(
        _decision(status), assumption=_assumption())
    assert disposition.status == ev.ASSUMED
    assert disposition.requires_approval is True
    assert disposition.assumption is not None
    assert disposition.assumption.valid is True


@pytest.mark.parametrize("status", ["REQUIRES_APPROVAL"])
def test_candidate_approval_required_without_rule_keeps_requirement(status):
    disposition = promotion_to_user_facing(_decision(status))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED
    assert disposition.requires_approval is True
    assert disposition.reason == "REQUIRES_APPROVAL_WITHOUT_RULE"


def test_candidate_approval_required_with_rule_is_assumed():
    disposition = promotion_to_user_facing(
        _decision("REQUIRES_APPROVAL"), assumption=_assumption())
    assert disposition.status == ev.ASSUMED
    assert disposition.requires_approval is True


def test_legacy_engineering_approval_required_keeps_requirement():
    decision = _decision("ENGINEERING_APPROVAL_REQUIRED")
    assert decision.status == ep.REQUIRES_APPROVAL
    disposition = promotion_to_user_facing(decision)
    assert disposition.status == ev.UNRESOLVED
    assert disposition.requires_approval is True
    assert disposition.reason == "REQUIRES_APPROVAL_WITHOUT_RULE"


def test_candidate_confirmed_source_never_becomes_confirmed():
    disposition = promotion_to_user_facing(
        _decision("CONFIRMED",
                  confirmation=synthetic_confirmation(
                      field="outline_thickness_mm", value=8,
                      entity_id="SS-PT-T1")),
        project_id="P-SYNTHETIC")
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.CONFIRMED
    assert disposition.blocked is True
    assert disposition.reason == "CONFIRMED_SOURCE_NOT_PROMOTED"


def test_candidate_unknown_status_with_valid_confirmation_never_confirms():
    disposition = promotion_to_user_facing(
        _decision("ARBITRARY_UNKNOWN_STATUS",
                  confirmation=synthetic_confirmation(
                      field="outline_thickness_mm", value=8,
                      entity_id="SS-PT-T1")),
        project_id="P-SYNTHETIC")
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.CONFIRMED
    assert disposition.reason == "PROMOTION_CANDIDATE_STATUS_UNRECOGNISED"


@pytest.mark.parametrize("status", [
    "OBSERVED",
    "CANDIDATE",
    "PRINTED_REQUIREMENT",
    "COMPONENT_EVIDENCE_AVAILABLE",
    "REVIEW_SUPPORTED",
])
def test_genuine_candidate_statuses_remain_observed(status):
    disposition = promotion_to_user_facing(_decision(status))
    assert disposition.status == ev.OBSERVED
    assert disposition.status != ev.CONFIRMED


def test_ai_candidate_remains_observed():
    disposition = promotion_to_user_facing(
        _decision("A_PRINTED_FACT", authority=ep.AUTHORITY_AI_EXTRACTED))
    assert disposition.status == ev.OBSERVED
    assert disposition.status != ev.CONFIRMED


def test_missing_authority_candidate_remains_observed():
    disposition = promotion_to_user_facing(
        _decision("A_PRINTED_FACT", authority=ep.AUTHORITY_MISSING))
    assert disposition.status == ev.OBSERVED


def test_missing_authority_does_not_rescue_unresolved_status():
    disposition = promotion_to_user_facing(
        _decision("UNRESOLVED", authority=ep.AUTHORITY_MISSING))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED


def test_label_only_candidate_is_unresolved():
    disposition = promotion_to_user_facing(
        _decision("A_PRINTED_FACT",
                  source_verification_status="DETAIL_LABEL_LOCATED"))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED
    assert disposition.reason == "PROMOTION_CANDIDATE_UNRESOLVED"


def test_promotion_requires_approval_decision_is_preserved():
    claim = _claim("A_PRINTED_FACT")
    decision = ep.PromotionDecision(
        claim=claim, status=ep.REQUIRES_APPROVAL,
        reasons=("R7_APPROVAL_REQUIRED",))
    without_rule = promotion_to_user_facing(decision)
    assert without_rule.status == ev.UNRESOLVED
    assert without_rule.requires_approval is True
    with_rule = promotion_to_user_facing(
        decision, assumption=_assumption())
    assert with_rule.status == ev.ASSUMED
    assert with_rule.requires_approval is True


def test_promoted_derived_decision_is_preserved():
    claim = dataclasses.replace(
        _claim("B_DERIVED"), calculation="1 + 1",
        input_claim_ids=("C1",))
    decision = ep.PromotionDecision(
        claim=claim, status=ep.PROMOTED_DERIVED,
        reasons=("R9_PROMOTED_DERIVED",))
    assert promotion_to_user_facing(decision).status == ev.DERIVED

    no_calc = dataclasses.replace(claim, calculation=None)
    no_calc_decision = ep.PromotionDecision(
        claim=no_calc, status=ep.PROMOTED_DERIVED,
        reasons=("R9_PROMOTED_DERIVED",))
    assert promotion_to_user_facing(no_calc_decision).status == ev.UNRESOLVED


def test_promoted_fact_with_valid_confirmation_still_confirms():
    claim = _claim(
        "A_PRINTED_FACT",
        confirmation=synthetic_confirmation(
            field="outline_thickness_mm", value=8,
            entity_id="SS-PT-T1"))
    decision = ep.PromotionDecision(
        claim=claim, status=ep.PROMOTED_FACT,
        reasons=("R7_PROMOTED_FACT",))
    disposition = promotion_to_user_facing(
        decision, project_id="P-SYNTHETIC")
    assert disposition.status == ev.CONFIRMED


def test_candidate_without_source_is_unresolved():
    disposition = promotion_to_user_facing(
        _decision("OBSERVED", source=False))
    assert disposition.status == ev.UNRESOLVED
    assert disposition.status != ev.OBSERVED
    assert disposition.reason == "CANDIDATE_WITHOUT_SOURCE"


# ---------------------------------------------------------------------------
# Fabrication readiness remains unchanged
# ---------------------------------------------------------------------------

def test_fabrication_readiness_remains_false_for_fail_closed_cases():
    package = _build_real()
    assert package.fabrication_ready is False
    assert package.engineering_approved is False
    for status in (
            "NOT_ESTABLISHED", "UNRESOLVED", "ASSUMED",
            "REQUIRES_APPROVAL", "CANDIDATE"):
        disposition = promotion_to_user_facing(_decision(status))
        assert disposition.status != ev.CONFIRMED
        assert package.fabrication_ready is False
        assert package.engineering_approved is False
