"""M6B — CONTROLLED RECONCILIATION OF RECOVERED DESIGN EVIDENCE.

Focused, read-only tests. They load the M6A recovery artifacts through the existing
source/evidence validators, prove the original M1–M5 records are preserved, and refuse
prohibited or over-promoted evidence.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m6b-reconciliation.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m6b-reconciliation-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
    parse_location_evidence,
)
from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY  # noqa: E402
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    CONFIDENCE_HIGH,
    CONFIDENCE_MEDIUM,
    RECONCILIATION_REFUSED_CONFIDENCE,
    RECONCILIATION_REFUSED_SOURCE_ROLE,
    ReconciliationRefused,
    association_confidence,
    load_component_recoveries,
    load_member_detail_associations,
    load_page_identity_recoveries,
    parse_component_recoveries,
    parse_member_detail_associations,
)
from tests.test_real_world_a006_source_role_gate import FABS  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ARTIFACTS = REPO / "artifacts" / "a006-design-source-captures"
PAGE_IDENTITY = ARTIFACTS / "a006-design-page-identity-recoveries.json"
ASSOCIATIONS = ARTIFACTS / "a006-design-member-detail-associations.json"
COMPONENTS = ARTIFACTS / "a006-design-component-evidence-recoveries.json"
ORIGINAL_PAGE_IDENTITY = ARTIFACTS / "a006-design-source-page-identity.json"
ORIGINAL_LOCATIONS = ARTIFACTS / "a006-design-member-location-evidence.json"


# ======================================================================================
# 1. A1 page identity — recovery separate from the original.
# ======================================================================================
def test_a1_page_7_identity_is_recovered_and_the_original_is_preserved():
    recoveries = load_page_identity_recoveries(PAGE_IDENTITY)
    assert len(recoveries) == 1
    recovery = recoveries[0]
    assert recovery.confidence == "HIGH"
    assert recovery.original_preserved is True
    assert recovery.recovered["drawing_number"] == "C-02.02"
    assert recovery.recovered["revision"] == "B"
    assert recovery.recovered["date"] == "16/03/2018"
    assert recovery.recovered["title"] == "upper level plan - proposed"
    assert "page 7 rev B" in recovery.source.citation

    original = json.loads(ORIGINAL_PAGE_IDENTITY.read_text())
    a1_p7 = [
        row for row in original
        if row.get("source_id") == "a006-design-architectural-a1-160318"
        and row.get("page_number") == 7
    ]
    assert a1_p7
    assert a1_p7[0].get("drawing_number") is None
    assert a1_p7[0].get("revision") is None


# ======================================================================================
# 2. Member/detail associations — existing location-evidence schema, confidence preserved.
# ======================================================================================
def test_associations_load_through_the_existing_location_evidence_schema():
    evidence = load_member_detail_associations(ASSOCIATIONS)
    assert len(evidence.observations) == 14
    assert {item.kind for item in evidence.observations} == {"DETAIL_CALLOUT"}
    assert all(item.source.source_id in {
        "a006-design-architectural-a1-160318",
        "a006-design-architectural-a3-160318",
        "a006-design-structural-38958",
    } for item in evidence.observations)

    high = [item for item in evidence.observations
            if association_confidence(item) == CONFIDENCE_HIGH]
    medium = [item for item in evidence.observations
              if association_confidence(item) == CONFIDENCE_MEDIUM]
    assert len(high) == 11
    assert len(medium) == 3
    assert {item.mark for item in medium} == {"B14", "C1"}
    assert all(item.status == "AMBIGUOUS" for item in medium)

    by_key = {(item.mark, item.detail_reference) for item in evidence.observations}
    assert ("B6", "21/S401") in by_key
    assert ("B6", "22/S401") in by_key
    assert ("B15", "20/S401") in by_key
    assert ("B15", "26/S401") in by_key
    assert ("B15", "38/S101") in by_key
    assert ("B16", "38/S101") in by_key
    assert ("B17", "38/S101") in by_key
    assert ("B2", "29/S102") in by_key
    assert ("J1", "29/S102") in by_key
    assert ("C1", "30/S102") in by_key
    assert ("B14", "41/S402") in by_key
    assert ("B14", "39/S402") in by_key


def test_associations_parse_with_the_original_location_loader():
    payload = json.loads(ASSOCIATIONS.read_text())
    evidence = parse_location_evidence(payload)
    assert len(evidence.observations) == 14
    original = load_location_evidence(ORIGINAL_LOCATIONS)
    assert len(original.observations) == 25


def test_a_prohibited_source_cannot_supply_an_association():
    payload = json.loads(ASSOCIATIONS.read_text())
    payload["observations"][0]["source"]["source_id"] = FABS.source_id
    payload["observations"][0]["source"]["file_name"] = FABS.file_name
    with pytest.raises(ReconciliationRefused) as refused:
        parse_member_detail_associations(payload)
    assert refused.value.code == RECONCILIATION_REFUSED_SOURCE_ROLE


def test_a_medium_confidence_association_cannot_be_marked_observed():
    payload = json.loads(ASSOCIATIONS.read_text())
    payload["observations"][0]["directness"] = "AMBIGUOUS"
    payload["observations"][0]["status"] = "OBSERVED"
    with pytest.raises(ReconciliationRefused) as refused:
        parse_member_detail_associations(payload)
    assert refused.value.code == RECONCILIATION_REFUSED_CONFIDENCE


# ======================================================================================
# 3. Component recoveries — original preserved, corrections separate, no promotion.
# ======================================================================================
def test_component_recoveries_load_and_every_original_is_preserved():
    recoveries = load_component_recoveries(COMPONENTS)
    assert len(recoveries) == 19
    assert all(item.original_preserved is True for item in recoveries)
    assert all(item.original_record for item in recoveries)
    assert all(item.field_observations for item in recoveries)
    assert all(
        item.source.source_id == "a006-design-structural-38958"
        for item in recoveries)
    assert all(
        field.classification in {
            "FACT", "DERIVED", "INFERENCE", "UNRESOLVED", "NOT_ESTABLISHED"}
        for item in recoveries for field in item.field_observations)


def test_recovered_values_are_the_m6a_printed_values():
    by_id = {item.recovery_id: item for item in load_component_recoveries(COMPONENTS)}

    cleat = by_id["M6A-COMP-24-S101"]
    assert cleat.recovered_evidence["dimensions_as_printed"] == [180, 70, 6]
    assert cleat.recovered_evidence["fasteners"][0]["quantity"] == 2

    thickness = by_id["M6A-COMP-28-S101"]
    assert thickness.recovered_evidence["dimensions_as_printed"] == [10]
    assert thickness.field_observations[0].field == "thickness"
    assert thickness.field_observations[0].original == "13mm"
    assert thickness.field_observations[0].recovered == "10mm"

    top_plate = by_id["M6A-COMP-35-S102"]
    assert top_plate.recovered_evidence["dimensions_as_printed"] == [90, 45]
    assert any("M12 4.6/S" in item["description"]
               for item in top_plate.recovered_evidence["fasteners"])

    weld = by_id["M6A-COMP-20-S101"]
    assert weld.recovered_evidence["welds"][0]["size"] == "D12"
    assert weld.recovered_evidence["welds"][0]["spacing"] == "400 CRS"

    b17 = by_id["M6A-ADD-38-B17-END-PLATE"]
    assert b17.recovered_evidence["dimensions_as_printed"] == [250, 240, 10]
    assert b17.proposed_reconciliation


def test_unresolved_or_not_established_fields_carry_no_recovered_value():
    for item in load_component_recoveries(COMPONENTS):
        for field in item.field_observations:
            if field.classification in ("UNRESOLVED", "NOT_ESTABLISHED"):
                assert field.recovered is None, (item.recovery_id, field.field)


def test_a_medium_confidence_reading_cannot_be_promoted_to_fact():
    payload = json.loads(COMPONENTS.read_text())
    payload["recoveries"][0]["field_observations"][0]["confidence"] = "MEDIUM"
    with pytest.raises(ReconciliationRefused) as refused:
        parse_component_recoveries(payload)
    assert refused.value.code == RECONCILIATION_REFUSED_CONFIDENCE


def test_a_prohibited_source_cannot_supply_component_evidence():
    payload = json.loads(COMPONENTS.read_text())
    payload["recoveries"][0]["source"]["source_id"] = FABS.source_id
    payload["recoveries"][0]["source"]["file_name"] = FABS.file_name
    with pytest.raises(ReconciliationRefused) as refused:
        parse_component_recoveries(payload)
    assert refused.value.code == RECONCILIATION_REFUSED_SOURCE_ROLE


def test_an_unpreserved_original_is_refused():
    payload = json.loads(COMPONENTS.read_text())
    payload["recoveries"][0]["original_preserved"] = False
    with pytest.raises(ReconciliationRefused) as refused:
        parse_component_recoveries(payload)
    assert refused.value.code == "RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED"


# ======================================================================================
# 4. Original M4/M5 records remain unchanged.
# ======================================================================================
def test_the_existing_m4_component_inventory_is_unchanged():
    from tests.test_real_world_a006_design_source_extraction import (
        capture_available, design_store, generate,
    )
    if not capture_available():
        pytest.skip("the real design captures are not present")
    from app.cad_engine.design_component_inventory import (
        design_component_inventory_for_project,
    )
    store = design_store()
    inventory = design_component_inventory_for_project(
        store.project_id, assembly_reference="A006",
        repository=store, generation=generate())
    assert len(inventory.components) == 14
    assert inventory.review_allowed_count == 2
    assert inventory.fabrication_ready_count == 0
    assert inventory.package_status == "BLOCKED"


def test_the_reconciliation_artifacts_are_json_serialisable():
    page = load_page_identity_recoveries(PAGE_IDENTITY)
    components = load_component_recoveries(COMPONENTS)
    assert json.loads(json.dumps([item.as_mapping() for item in page]))
    assert json.loads(json.dumps([item.as_mapping() for item in components]))
    evidence = load_member_detail_associations(ASSOCIATIONS)
    assert json.loads(json.dumps(evidence.as_mapping()))
