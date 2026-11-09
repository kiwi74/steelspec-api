"""A006 MEMBER LOCATION AND CONNECTIVITY EVIDENCE — READ-ONLY OVERLAY TESTS.

WHAT THIS PROVES
================
Direct labels and detail callouts are recorded with their sheet citations; an ambiguous
member-to-grid relationship stays null and flagged; member-to-member evidence distinguishes a
labelled detail group from an unlabelled adjacent member; conflicting observations survive;
the overlay is optional and deterministic; fabrication sources cannot enter; and the frozen
generation is unchanged.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-location.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-location-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import generation_fingerprint  # noqa: E402
from app.cad_engine.a006_design_member_register import (  # noqa: E402
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    design_member_schedule_candidates,
)
from app.cad_engine.a006_design_schedule_enrichment import (  # noqa: E402
    load_enrichment,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    DIRECTNESS_AMBIGUOUS,
    DIRECTNESS_DIRECT,
    DIRECTNESS_DRAWING_ESTABLISHED,
    KIND_DETAIL_CALLOUT,
    KIND_GRID_REFERENCE,
    KIND_MEMBER_LABEL,
    KIND_MEMBER_TO_MEMBER,
    KIND_NO_VERIFIED_CALLOUT,
    LOCATION_EVIDENCE_SCHEMA,
    STATUS_AMBIGUOUS,
    STATUS_CONFLICTED,
    STATUS_NOT_ESTABLISHED,
    STATUS_OBSERVED,
    load_location_evidence,
    parse_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from tests.test_real_world_a006_design_source_extraction import (  # noqa: E402
    capture_available,
    design_store,
    generate,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURE_DIR = REPO / "artifacts" / "a006-design-source-captures"
ENRICHMENT_PATH = CAPTURE_DIR / "a006-design-member-schedule-enrichment.json"
LOCATION_PATH = CAPTURE_DIR / "a006-design-member-location-evidence.json"


@pytest.fixture(scope="module")
def setup():
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    enrichment = load_enrichment(ENRICHMENT_PATH)
    location = load_location_evidence(LOCATION_PATH)
    projection = design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location)
    base = design_member_schedule_candidates(register)
    return store, generation, register, enrichment, location, projection, base


def _row(projection, mark):
    return next(row for row in projection.rows if row.mark == mark)


def _evidence(row, evidence_id):
    return next(item for item in row.location_evidence
                if item["evidence_id"] == evidence_id)


def _relationships(row):
    return row.member_relationships


# ======================================================================================
# 1. Direct labels and detail callouts.
# ======================================================================================
def test_direct_labels_and_detail_callouts_are_recorded(setup):
    _, _, _, _, _, projection, _ = setup

    b16 = _row(projection, "B16")
    callout = _evidence(b16, "b16-detail-38")
    assert callout["kind"] == KIND_DETAIL_CALLOUT
    assert callout["directness"] == DIRECTNESS_DIRECT
    assert callout["status"] == STATUS_OBSERVED
    assert callout["detail_reference"] == "38/S101"
    assert callout["source"]["citation"] == (
        "38958_60 Sarsfield Structural drawings.pdf S401 page 12 rev E")

    c1 = _row(projection, "C1")
    callout = _evidence(c1, "c1-detail-30")
    assert callout["kind"] == KIND_DETAIL_CALLOUT
    assert callout["detail_reference"] == "30/S102"
    assert callout["directness"] == DIRECTNESS_DIRECT

    b8 = _row(projection, "B8")
    callout = _evidence(b8, "b8-detail-30")
    assert callout["kind"] == KIND_DETAIL_CALLOUT
    assert callout["detail_reference"] == "30/S401"
    assert callout["directness"] == DIRECTNESS_DIRECT

    b6 = _row(projection, "B6")
    absent = _evidence(b6, "b6-no-verified-callout")
    assert absent["kind"] == KIND_NO_VERIFIED_CALLOUT
    assert absent["status"] == STATUS_NOT_ESTABLISHED
    assert absent["detail_reference"] is None


def test_member_labels_and_levels_are_source_native(setup):
    _, _, _, _, _, projection, _ = setup
    b8 = _row(projection, "B8")
    labels = [item for item in b8.location_evidence
              if item["kind"] == KIND_MEMBER_LABEL]
    assert labels
    assert all(item["source_native_label"] == "B8" for item in labels)
    assert "UPPER LEVEL FLOOR & LOW ROOF PLAN" in b8.level_contexts

    b6 = _row(projection, "B6")
    assert "HIGH ROOF PLAN" in b6.level_contexts
    b16 = _row(projection, "B16")
    assert "UPPER LEVEL FLOOR & LOW ROOF PLAN" in b16.level_contexts


# ======================================================================================
# 2. Ambiguous grid/location stays null.
# ======================================================================================
def test_ambiguous_grid_is_not_assigned(setup):
    _, _, _, _, _, projection, _ = setup
    for mark in ("B6", "B8", "B16", "C1"):
        row = _row(projection, mark)
        assert row.grid_reference is None
        assert row.grid_reference_state == "AMBIGUOUS"
        assert row.location_ambiguous is True
        assert "grid_reference" in row.missing_evidence
        grids = [item for item in row.location_evidence
                 if item["kind"] == KIND_GRID_REFERENCE]
        assert grids
        assert all(item["grid_reference"] is None for item in grids)
        assert all(item["directness"] == DIRECTNESS_AMBIGUOUS for item in grids)
        assert all(item["status"] == STATUS_AMBIGUOUS for item in grids)


# ======================================================================================
# 3. Member-to-member evidence: labelled vs unlabelled.
# ======================================================================================
def test_labelled_detail_group_is_explicit_and_unlabelled_members_are_ambiguous(
    setup,
):
    _, _, _, _, _, projection, _ = setup
    b16 = _row(projection, "B16")
    labelled = {
        item["related_mark"]: item for item in _relationships(b16)
        if item["directness"] == DIRECTNESS_DRAWING_ESTABLISHED
    }
    assert set(labelled) >= {"B15", "B17"}
    assert all(item["status"] == STATUS_OBSERVED for item in labelled.values())
    assert all(item["relationship"] == "LABELED_IN_SAME_DETAIL_GROUP"
               for item in labelled.values())

    c1 = _row(projection, "C1")
    unlabelled = [
        item for item in _relationships(c1)
        if item["related_mark"] is None and item["related_label"]
        and "unlabelled" in item["related_label"]
    ]
    assert {item["related_label"] for item in unlabelled} == {
        "unlabelled 250PFC", "unlabelled 75x5 SHS"}
    assert all(item["directness"] == DIRECTNESS_AMBIGUOUS for item in unlabelled)
    assert all(item["status"] == STATUS_AMBIGUOUS for item in unlabelled)
    # Section similarity was not used to assign B6 or B16.
    assert all(item["related_mark"] is None for item in unlabelled)

    b16_unlabelled = [
        item for item in _relationships(b16)
        if item.get("related_label") == "unlabelled 75x5 SHS"
    ]
    assert b16_unlabelled
    assert all(item["directness"] == DIRECTNESS_AMBIGUOUS
               for item in b16_unlabelled)


def test_conflicting_member_associations_are_retained(setup):
    _, _, _, _, _, projection, _ = setup
    b8 = _row(projection, "B8")
    b8_c1 = [item for item in _relationships(b8)
             if item.get("related_mark") == "C1"]
    assert b8_c1
    assert all(item["status"] == STATUS_CONFLICTED for item in b8_c1)
    assert all(item["directness"] == DIRECTNESS_AMBIGUOUS for item in b8_c1)
    assert any("230PFC" in item["note"] and "250PFC" in item["note"]
               for item in b8_c1)

    c1 = _row(projection, "C1")
    c1_b8 = [item for item in _relationships(c1)
             if item.get("related_mark") == "B8"]
    assert c1_b8
    assert all(item["status"] == STATUS_CONFLICTED for item in c1_b8)
    # The location overlay never substitutes detail 30's 250PFC for B8's section.
    assert b8.section == "230PFC"


# ======================================================================================
# 4. Optional overlay, determinism and fabrication exclusion.
# ======================================================================================
def test_location_overlay_is_optional(setup):
    _, _, _, _, _, projection, base = setup
    b16 = _row(projection, "B16")
    assert b16.location_evidence_applied is True
    assert b16.location_evidence
    assert b16.member_relationships

    base_b16 = _row(base, "B16")
    assert base_b16.location_evidence_applied is False
    assert base_b16.location_evidence == ()
    assert base_b16.member_relationships == ()
    assert base_b16.level_contexts == ()
    assert base_b16.grid_reference_state == "UNSTATED"
    assert base_b16.grid_reference is None


def test_location_projection_is_deterministic(setup):
    _, _, register, enrichment, location, projection, _ = setup
    again = design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location)
    assert json.dumps(projection.as_mapping(), sort_keys=True) == json.dumps(
        again.as_mapping(), sort_keys=True)


def test_fabrication_source_never_enters_location_evidence(setup):
    _, _, register, _, location, projection, _ = setup
    admitted = set(register.admitted_source_ids)
    assert all(item.source.source_id in admitted for item in location.observations)
    assert FABRICATION_COMPARISON_SOURCE_ID not in {
        item.source.source_id for item in location.observations}
    for row in projection.rows:
        for item in row.location_evidence:
            assert item["source"]["source_id"] in admitted
    fabrication_marks = {"054X", "054x", "055X", "CL006", "PL032", "PL052"}
    assert not ({row.mark for row in projection.rows} & fabrication_marks)


def test_frozen_generation_is_unchanged(setup):
    _, generation, register, enrichment, location, projection, _ = setup
    before = generation_fingerprint(generation)
    before_mapping = generation.as_mapping()
    before_rows = generation.schedule.rows
    assert projection.generation_fingerprint == before
    design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location)
    assert generation_fingerprint(generation) == before
    assert generation.as_mapping() == before_mapping
    assert generation.schedule.rows == before_rows
    assert generation.schedule.rows == ()
    assert projection.as_mapping()["design_generation_impact"] == "NONE"
    assert projection.as_mapping()["independent_verification"] is False
    assert projection.as_mapping()["fabrication_ready"] is False


def test_location_schema_is_validated():
    with pytest.raises(ValueError):
        parse_location_evidence({"schema": "not-the-schema"})
    with pytest.raises(ValueError):
        parse_location_evidence({
            "schema": LOCATION_EVIDENCE_SCHEMA,
            "observations": [{
                "evidence_id": "x", "mark": "B6", "kind": "MEMBER_LABEL",
                "directness": "INVENTED", "status": "OBSERVED",
                "evidence_text": "x",
                "source": {"source_id": "s", "file_name": "f",
                           "drawing_number": "S1", "revision": "A",
                           "page_number": 1, "citation": "f S1 page 1 rev A"},
            }],
        })
