"""A006 STEEL SCHEDULE COMPLETENESS — FIELD STATES, PROVENANCE AND NON-INFERENCE.

WHAT THIS PROVES
================
The completeness audit covers every current steel-readiness row and every audited field.
Section and member type are supported by multiple admitted observations; length, quantity,
grade, connection geometry, assembly reference and A006 membership are not stated in the
design sources; detail references are stated but are not connection geometry; location
conflicts stay conflicting; and a dimension printed on a connection detail is never
promoted to a member length. The audit is deterministic and does not mutate the candidate
or readiness projections or the frozen generation.
"""
from __future__ import annotations

import dataclasses
import json
import os

os.environ.setdefault("SUPABASE_URL", "https://a006-completeness.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-completeness-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import generation_fingerprint  # noqa: E402
from app.cad_engine.a006_design_member_register import (  # noqa: E402
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    design_member_schedule_candidates,
)
from app.cad_engine.a006_design_schedule_enrichment import load_enrichment  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_steel_completeness import (  # noqa: E402
    COMPLETENESS_FIELDS,
    FIELD_A006_MEMBERSHIP,
    FIELD_ASSEMBLY_REFERENCE,
    FIELD_CONNECTION_GEOMETRY,
    FIELD_DETAIL_CONNECTION_REFERENCE,
    FIELD_GRADE,
    FIELD_GRID_LOCATION,
    FIELD_LENGTH,
    FIELD_MEMBER_TYPE,
    FIELD_QUANTITY,
    FIELD_SECTION,
    STATE_CONFLICTING,
    STATE_EXPLICITLY_STATED,
    STATE_NOT_APPLICABLE,
    STATE_NOT_STATED,
    STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS,
    build_steel_row_completeness,
    build_steel_schedule_completeness,
)
from app.cad_engine.a006_steel_schedule_readiness import (  # noqa: E402
    build_steel_schedule_readiness,
)
from tests.test_real_world_a006_design_source_extraction import (  # noqa: E402
    CAPTURE_DIR,
    capture_available,
    design_store,
    generate,
)


@pytest.fixture(scope="module")
def setup():
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    enrichment = load_enrichment(
        CAPTURE_DIR / "a006-design-member-schedule-enrichment.json")
    location = load_location_evidence(
        CAPTURE_DIR / "a006-design-member-location-evidence.json")
    candidates = design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location)
    readiness = build_steel_schedule_readiness(candidates)
    audit = build_steel_schedule_completeness(candidates, readiness)
    return store, generation, register, candidates, readiness, audit


def _row(audit, mark):
    return next(row for row in audit.rows if row.mark == mark)


# ======================================================================================
# 1. Coverage and states.
# ======================================================================================
def test_audit_covers_every_steel_row_and_every_field(setup):
    _, _, _, _, readiness, audit = setup
    assert [row.mark for row in audit.rows] == [row.mark for row in readiness.rows]
    assert audit.as_mapping()["row_count"] == len(readiness.rows) == 11
    for row in audit.rows:
        assert [field.field for field in row.fields] == list(COMPLETENESS_FIELDS)
        assert all(field.state in {
            STATE_EXPLICITLY_STATED,
            STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS,
            STATE_CONFLICTING,
            STATE_NOT_STATED,
            STATE_NOT_APPLICABLE,
        } for field in row.fields)

    # Every audited field applies to every steel row; absence is NOT_STATED, not
    # inapplicability.
    mapping = audit.as_mapping()
    assert mapping["state_totals"][STATE_NOT_APPLICABLE] == 0
    assert any("NOT_APPLICABLE is not used" in note for note in audit.notes)


def test_section_and_member_type_are_supported_by_multiple_observations(setup):
    _, _, _, _, _, audit = setup
    for row in audit.rows:
        section = row.field(FIELD_SECTION)
        assert section.state == STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS
        assert section.value == row.section
        citations = {item["citation"] for item in section.observations}
        assert len(citations) >= 2
        assert all(item["drawing_number"] and item["page_number"] is not None
                   and item["revision"] for item in section.observations)

        member_type = row.field(FIELD_MEMBER_TYPE)
        assert member_type.state == STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS
        assert member_type.value == row.member_type
        assert member_type.observations


def test_length_quantity_grade_geometry_assembly_and_membership_are_not_stated(setup):
    _, _, _, _, _, audit = setup
    for row in audit.rows:
        for field_name in (
                FIELD_LENGTH, FIELD_QUANTITY, FIELD_GRADE,
                FIELD_CONNECTION_GEOMETRY, FIELD_ASSEMBLY_REFERENCE,
                FIELD_A006_MEMBERSHIP):
            field = row.field(field_name)
            assert field.state == STATE_NOT_STATED, (row.mark, field_name)
            assert field.value is None or field_name in (
                FIELD_A006_MEMBERSHIP,), (row.mark, field_name)
        assert "No member length" in row.field(FIELD_LENGTH).note
        assert "No steel grade" in row.field(FIELD_GRADE).note
        assert "No connection geometry" in row.field(FIELD_CONNECTION_GEOMETRY).note
        assert "No design source states an assembly reference" in (
            row.field(FIELD_ASSEMBLY_REFERENCE).note)
        assert "NOT_ASSERTED" in row.field(FIELD_A006_MEMBERSHIP).note


# ======================================================================================
# 2. Detail references are not connection geometry; grid conflicts stay visible.
# ======================================================================================
def test_detail_reference_is_stated_but_not_connection_geometry(setup):
    _, _, _, _, _, audit = setup
    expected = {
        "B15": ("38/S101", "S401", 12, "E"),
        "B16": ("38/S101", "S401", 12, "E"),
        "B8": ("30/S401", "S102", 5, "F"),
        "C1": ("30/S102", "S401", 12, "E"),
    }
    for mark, (reference, drawing, page, revision) in expected.items():
        row = _row(audit, mark)
        detail = row.field(FIELD_DETAIL_CONNECTION_REFERENCE)
        assert detail.state == STATE_EXPLICITLY_STATED, mark
        assert detail.value["detail_reference"] == reference, mark
        assert any(item["drawing_number"] == drawing
                   and item["page_number"] == page
                   and item["revision"] == revision
                   for item in detail.observations), mark
        geometry = row.field(FIELD_CONNECTION_GEOMETRY)
        assert geometry.state == STATE_NOT_STATED, mark
        assert geometry.value is None
        assert "not a member length or a complete connection model" in geometry.note

    for mark in ("B12", "B14", "B2", "B5", "B6", "B7", "C2"):
        assert _row(audit, mark).field(
            FIELD_DETAIL_CONNECTION_REFERENCE).state == STATE_NOT_STATED


def test_grid_location_conflicts_are_kept(setup):
    _, _, _, _, _, audit = setup
    for mark in ("B6", "B8", "B16", "C1"):
        field = _row(audit, mark).field(FIELD_GRID_LOCATION)
        assert field.state == STATE_CONFLICTING, mark
        assert field.value is None
        assert field.observations
        assert "no grid reference is inferred" in field.note
    for mark in ("B12", "B14", "B15", "B2", "B5", "B7", "C2"):
        assert _row(audit, mark).field(FIELD_GRID_LOCATION).state == STATE_NOT_STATED


# ======================================================================================
# 3. A detail dimension is not a member length.
# ======================================================================================
def test_dimension_on_detail_is_not_promoted_to_member_length(setup):
    _, _, _, candidates, readiness, _ = setup
    candidate = next(row for row in candidates.rows if row.mark == "B16")
    readiness_row = next(row for row in readiness.rows if row.mark == "B16")
    dimension_observation = {
        "field": "stated_dimensions",
        "value": "250x240x10",
        "active": True,
        "classification": "DETAIL_DIMENSION",
        "source_id": candidate.sources[0].source_id,
        "drawing_number": "S401",
        "revision": "E",
        "page_number": 12,
        "citation": "38958_60 Sarsfield Structural drawings.pdf S401 page 12 rev E",
        "evidence_text": "End-plate dimension shown on the connection detail.",
        "reference_kind": None,
        "note": "A detail dimension, not a member length.",
    }
    synthetic = dataclasses.replace(
        candidate,
        stated_dimensions=("250x240x10",),
        field_observations=candidate.field_observations + (dimension_observation,),
    )
    row = build_steel_row_completeness(synthetic, readiness_row)
    length = row.field(FIELD_LENGTH)
    assert length.state == STATE_NOT_STATED
    assert length.value is None
    assert "not a member length" in length.note
    dimensions = [item for item in length.observations
                  if item.get("kind") == "DIMENSION_NOT_MEMBER_LENGTH"]
    assert len(dimensions) == 1
    assert dimensions[0]["value"] == "250x240x10"
    assert dimensions[0]["drawing_number"] == "S401"
    assert dimensions[0]["page_number"] == 12
    assert dimensions[0]["revision"] == "E"


# ======================================================================================
# 4. Determinism, non-mutation and frozen generation.
# ======================================================================================
def test_audit_is_deterministic_and_does_not_mutate_its_inputs(setup):
    _, _, _, candidates, readiness, audit = setup
    before_candidates = json.dumps(candidates.as_mapping(), sort_keys=True)
    before_readiness = json.dumps(readiness.as_mapping(), sort_keys=True)
    again = build_steel_schedule_completeness(candidates, readiness)
    assert json.dumps(audit.as_mapping(), sort_keys=True) == json.dumps(
        again.as_mapping(), sort_keys=True)
    assert json.dumps(candidates.as_mapping(), sort_keys=True) == before_candidates
    assert json.dumps(readiness.as_mapping(), sort_keys=True) == before_readiness


def test_audit_preserves_frozen_generation(setup):
    _, generation, _, _, _, audit = setup
    assert audit.generation_fingerprint == generation_fingerprint(generation)
    assert generation.schedule.rows == ()
    payload = audit.as_mapping()
    assert payload["design_generation_impact"] == "NONE"
    assert payload["fabrication_ready"] is False
    assert payload["independent_verification"] is False
    assert payload["engineering_approved"] is False
