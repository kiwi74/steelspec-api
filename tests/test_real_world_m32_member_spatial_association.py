"""M32 — member geometry and spatial association engine tests.

The synthetic tests prove the engine's positive paths (explicit length, complete member
dimension chain, explicit member-to-grid, derived start/end, explicit quantity) and its
negative paths (graphical bands, plan-level chains, proximity, conflicting grid statements,
graphical direction, repeated appearances).  The real-data tests evaluate all 14 Sarsfield
members and prove that no unsupported fabrication geometry is promoted.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.cad_engine import member_spatial_association as engine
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

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"


# ======================================================================================
# Synthetic fixtures
# ======================================================================================
def _grid_model() -> dict:
    return {"axes": [{
        "axis": "GRID_C_TO_K",
        "grid_coordinates": [
            {"grid": "C", "coordinate_mm": 0},
            {"grid": "D", "coordinate_mm": 5950},
            {"grid": "E", "coordinate_mm": 9950},
            {"grid": "F", "coordinate_mm": 11950},
            {"grid": "G", "coordinate_mm": 13950},
            {"grid": "H", "coordinate_mm": 17950},
            {"grid": "J", "coordinate_mm": 23900},
            {"grid": "K", "coordinate_mm": 25950},
        ],
    }]}


def _member(**overrides) -> dict:
    member = {
        "member_id": "SS-M-TEST",
        "source_mark": "T1",
        "section": "200UB30",
        "member_type": "beam",
        "length_mm": None,
        "quantity": None,
        "grade": None,
        "section_profile_status": "A_RECOVERED_ADMITTED",
        "section_profile_classification": "FACT",
        "section_profile": {"shape": "I", "depth": 200.0},
        "occurrence_evidence": {},
    }
    member.update(overrides)
    return member


def _source(citation: str = "admitted synthetic detail") -> dict:
    return {
        "citation": citation,
        "drawing_number": "S101",
        "page_number": 4,
        "revision": "F",
        "source_id": "a006-design-structural-38958",
    }


def _observation(**overrides) -> dict:
    item = {
        "mark": "T1",
        "kind": "PLAN_LABEL_GRAPHICAL",
        "grid_band": "C-D",
        "adjacent_gridlines": ["C", "D"],
        "graphical_direction": "HORIZONTAL",
        "confidence": "HIGH",
        "source": _source(),
        "note": "Synthetic printed label between C and D.",
    }
    item.update(overrides)
    return item


# ======================================================================================
# Synthetic positive paths
# ======================================================================================
def test_explicit_member_length_is_fact():
    association = engine.build_member_spatial_association(
        _member(length_mm=4200), grid_model=_grid_model())
    assert association.length.status == FACT
    assert association.length.value == 4200


def test_complete_member_dimension_chain_is_derived():
    chain = {
        "mark": "T1",
        "kind": "DIMENSION_CHAIN",
        "complete": True,
        "segments_mm": [1000, 2000],
        "source": _source(),
    }
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(), geometry_observations=[chain])
    assert association.length.status == DERIVED
    assert association.length.value == 3000
    assert association.length.calculation == "1000 + 2000 = 3000 mm"


def test_explicit_member_to_grid_is_fact_and_derives_start_end():
    member = _member(length_mm=5950)
    location = [{
        "mark": "T1",
        "kind": "MEMBER_TO_GRID",
        "start_grid": "C",
        "end_grid": "D",
        "axis": "GRID_C_TO_K",
        "grid_reference": "C-D",
        "source": _source(),
    }]
    association = engine.build_member_spatial_association(
        member, grid_model=_grid_model(), location_observations=location)
    assert association.grid_association.status == FACT
    assert association.grid_association.value["start_grid"] == "C"
    assert association.grid_association.value["end_grid"] == "D"
    assert association.start_position.status == DERIVED
    assert association.start_position.value["coordinate_mm"] == 0
    assert association.end_position.status == DERIVED
    assert association.end_position.value["coordinate_mm"] == 5950


def test_explicit_quantity_is_fact():
    association = engine.build_member_spatial_association(
        _member(quantity=3), grid_model=_grid_model())
    assert association.quantity.status == FACT
    assert association.quantity.value == 3


def test_confirmed_occurrence_reconciliation_is_derived_quantity():
    member = _member(occurrence_evidence={
        "candidate_physical_occurrences": 4,
        "confirmed_physical_occurrences": 2,
    })
    association = engine.build_member_spatial_association(
        member, grid_model=_grid_model())
    assert association.quantity.status == DERIVED
    assert association.quantity.value == 2


# ======================================================================================
# Synthetic negative / conservative paths
# ======================================================================================
def test_plan_level_chain_is_not_a_member_length():
    plan_chain = {
        "mark": None,
        "kind": "DIMENSION_CHAIN",
        "complete": True,
        "segments_mm": [5950, 4000, 2000],
        "source": _source(),
        "note": "Plan-level grid span only.",
    }
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        geometry_observations=[plan_chain])
    assert association.length.status == NOT_ESTABLISHED
    assert association.length.value is None
    assert "not member lengths" in (association.length.limitation or "")


def test_graphical_band_is_inference_not_a_grid_assignment():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        spatial_observations=[_observation()])
    assert association.grid_association.status == INFERENCE
    assert association.grid_association.value is None
    assert association.grid_association.established is False
    assert association.grid_association.candidates[0]["grid_band"] == "C-D"
    assert association.grid_association.candidates[0]["band_spans"][0][
        "span_mm"] == 5950
    assert "no printed member-to-grid statement" in (
        association.grid_association.limitation or "")


def test_conflicting_grid_statements_are_conflicted():
    location = [
        {"mark": "T1", "kind": "GRID_REFERENCE", "grid_reference": "C-D",
         "source": _source("a")},
        {"mark": "T1", "kind": "GRID_REFERENCE", "grid_reference": "D-E",
         "source": _source("b")},
    ]
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(), location_observations=location)
    assert association.grid_association.status == CONFLICTED
    assert len(association.grid_association.candidates) == 2


def test_grid_band_span_is_not_a_member_length():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        spatial_observations=[_observation()])
    assert association.length.status == NOT_ESTABLISHED
    assert association.length.value is None
    assert "grid arithmetic, not member lengths" in (
        association.length.limitation or "")


def test_no_position_without_both_grid_and_length():
    no_length = engine.build_member_spatial_association(
        _member(),
        grid_model=_grid_model(),
        location_observations=[{
            "mark": "T1", "kind": "MEMBER_TO_GRID", "start_grid": "C",
            "end_grid": "D", "axis": "GRID_C_TO_K", "source": _source()}])
    assert no_length.start_position.status == NOT_ESTABLISHED
    assert no_length.end_position.status == NOT_ESTABLISHED
    no_grid = engine.build_member_spatial_association(
        _member(length_mm=5950), grid_model=_grid_model())
    assert no_grid.start_position.status == NOT_ESTABLISHED
    assert no_grid.end_position.status == NOT_ESTABLISHED


def test_disagreeing_grid_span_and_length_is_unresolved():
    association = engine.build_member_spatial_association(
        _member(length_mm=5000),
        grid_model=_grid_model(),
        location_observations=[{
            "mark": "T1", "kind": "MEMBER_TO_GRID", "start_grid": "C",
            "end_grid": "D", "axis": "GRID_C_TO_K", "source": _source()}])
    assert association.start_position.status == UNRESOLVED
    assert association.end_position.status == UNRESOLVED


def test_ffl_context_is_floor_level_context_not_member_elevation():
    member = _member(occurrence_evidence={
        "candidate_physical_occurrences": 1,
        "confirmed_physical_occurrences": 0,
        "occurrences": [{
            "kind": "PLAN_LABEL_APPEARANCE",
            "source_drawing": "S101",
            "page_number": 4,
        }],
    })
    level = {
        "kind": "LEVEL_REFERENCE",
        "value": "FFL 22.900",
        "source": _source("S101 page 4 rev F"),
    }
    association = engine.build_member_spatial_association(
        member, grid_model=_grid_model(), geometry_observations=[level])
    assert association.floor_level_context.status == INFERENCE
    assert association.floor_level_context.value == "FFL 22.900"
    assert association.member_top_level.status == NOT_ESTABLISHED
    assert association.member_bottom_level.status == NOT_ESTABLISHED
    assert association.member_centreline_elevation.status == NOT_ESTABLISHED
    assert association.grid_elevation.status == NOT_ESTABLISHED


def test_graphical_direction_is_not_fabrication_orientation():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        spatial_observations=[_observation(graphical_direction="VERTICAL")])
    assert association.graphical_direction.status == INFERENCE
    assert association.graphical_direction.value == "VERTICAL"
    assert association.fabrication_orientation.status == NOT_ESTABLISHED


def test_repeated_occurrences_are_not_a_quantity():
    member = _member(occurrence_evidence={
        "candidate_physical_occurrences": 4,
        "confirmed_physical_occurrences": 0,
        "identity_status": "MULTI_SHEET_PLAN_LABELS_IDENTITY_UNRESOLVED",
    })
    association = engine.build_member_spatial_association(
        member, grid_model=_grid_model())
    assert association.quantity.status == NOT_ESTABLISHED
    assert association.quantity.value is None
    assert association.quantity.candidates[0][
        "candidate_physical_occurrences"] == 4


def test_missing_dimension_chain_is_not_established():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model())
    assert association.length.status == NOT_ESTABLISHED
    assert association.grid_association.status == NOT_ESTABLISHED
    assert association.start_position.status == NOT_ESTABLISHED
    assert association.end_position.status == NOT_ESTABLISHED


def test_all_engine_statuses_are_m31_canonical():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        spatial_observations=[_observation()])
    mapping = association.as_mapping()
    for key in (
            "section_profile", "length", "grid_association", "start_position",
            "end_position", "grid_elevation", "floor_level_context",
            "member_top_level", "member_bottom_level",
            "member_centreline_elevation", "graphical_direction",
            "fabrication_orientation", "quantity", "detail_reference", "grade"):
        assert mapping[key]["status"] in STATUSES
        validate_status(mapping[key]["status"])
    assert association.section_status in STATUSES
    assert association.member_type_status in STATUSES


def test_member_geometry_complete_is_strict():
    association = engine.build_member_spatial_association(
        _member(), grid_model=_grid_model(),
        spatial_observations=[_observation()])
    assert engine.member_geometry_complete(association) is False
    established = dataclasses.replace(
        association,
        length=engine.FieldAssociation("length", FACT, 1000, unit="mm"),
        grid_association=engine.FieldAssociation(
            "grid_association", FACT, {"start_grid": "C", "end_grid": "D"}),
        start_position=engine.FieldAssociation(
            "start_position", DERIVED, {"coordinate_mm": 0}),
        end_position=engine.FieldAssociation(
            "end_position", DERIVED, {"coordinate_mm": 1000}),
        member_top_level=engine.FieldAssociation(
            "member_top_level", FACT, 22.9),
        member_bottom_level=engine.FieldAssociation(
            "member_bottom_level", FACT, 22.7),
        fabrication_orientation=engine.FieldAssociation(
            "fabrication_orientation", FACT, "VERTICAL"),
        quantity=engine.FieldAssociation("quantity", FACT, 1),
    )
    assert engine.member_geometry_complete(established) is True


# ======================================================================================
# Real 14-member evaluation
# ======================================================================================
def _require_real_data() -> None:
    if not PACKAGE.is_dir():
        pytest.skip("the M31 package has not been built")


def _real_associations():
    _require_real_data()
    members = json.loads(
        (PACKAGE / "schedules" / "member_schedule.json").read_text())
    grid = json.loads(
        (PACKAGE / "registers" / "grid-coordinate-register.json").read_text())
    location = json.loads(
        (CAPTURES / "a006-design-member-location-evidence.json").read_text())[
            "observations"]
    spatial = json.loads(
        (CAPTURES / "a006-design-m16-spatial-observations.json").read_text())[
            "observations"]
    details = json.loads(
        (CAPTURES / "a006-design-member-detail-associations.json").read_text())[
            "observations"]
    geometry = json.loads(
        (CAPTURES / "a006-design-member-geometry-evidence.json").read_text())[
            "observations"]
    register = json.loads(
        (CAPTURES / "a006-design-member-register.json").read_text())[
            "register"]["rows"]
    return engine.build_all_member_associations(
        members, grid_model=grid, location_observations=location,
        spatial_observations=spatial, detail_observations=details,
        geometry_observations=geometry, register_rows=register)


@pytest.fixture(scope="module")
def real_associations():
    return _real_associations()


def test_real_14_members_have_associations(real_associations):
    assert len(real_associations) == 14
    assert len({item.member_id for item in real_associations}) == 14
    assert {item.source_mark for item in real_associations} == {
        "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
        "B15", "B16", "B17", "B3", "B6", "C1"}


def test_real_no_member_length_is_established(real_associations):
    for item in real_associations:
        assert item.length.status == NOT_ESTABLISHED
        assert item.length.value is None


def test_real_no_member_start_end_or_member_level_is_established(
    real_associations,
):
    for item in real_associations:
        assert item.start_position.status == NOT_ESTABLISHED
        assert item.end_position.status == NOT_ESTABLISHED
        assert item.member_top_level.status == NOT_ESTABLISHED
        assert item.member_bottom_level.status == NOT_ESTABLISHED
        assert item.member_centreline_elevation.status == NOT_ESTABLISHED
        assert item.grid_elevation.status == NOT_ESTABLISHED


def test_real_no_fabrication_orientation_or_quantity_is_established(
    real_associations,
):
    for item in real_associations:
        assert item.fabrication_orientation.status == NOT_ESTABLISHED
        assert item.fabrication_orientation.value is None
        assert item.quantity.status == NOT_ESTABLISHED
        assert item.quantity.value is None


def test_real_grid_association_counts(real_associations):
    summary = engine.association_summary(real_associations)
    counts = summary["field_status_counts"]["grid_association"]
    assert counts[INFERENCE] == 7
    assert counts[CONFLICTED] == 1
    assert counts[NOT_ESTABLISHED] == 6
    assert counts[FACT] == 0
    assert counts[DERIVED] == 0
    assert summary["members_with_grid_assignment"] == 0


def test_real_ffl_context_for_s101_members(real_associations):
    inferred = {
        item.source_mark: item for item in real_associations
        if item.floor_level_context.status == INFERENCE}
    assert set(inferred) == {"B14", "B15", "B16", "B17", "B6"}
    for item in inferred.values():
        assert item.floor_level_context.value == "FFL 22.900"
        assert item.member_top_level.status == NOT_ESTABLISHED


def test_real_detail_references(real_associations):
    by_mark = {item.source_mark: item for item in real_associations}
    assert by_mark["B8"].detail_reference.status == FACT
    assert by_mark["B8"].detail_reference.value == "30/S401"
    assert by_mark["B16"].detail_reference.status == FACT
    assert "38/S101" in str(by_mark["B16"].detail_reference.value)
    assert by_mark["B17"].detail_reference.status == FACT
    assert "38/S101" in str(by_mark["B17"].detail_reference.value)
    assert by_mark["C1"].detail_reference.status == FACT
    assert by_mark["C1"].detail_reference.value == "30/S102"
    assert by_mark["B2"].detail_reference.status == FACT
    assert by_mark["B2"].detail_reference.value == "29/S102"
    assert by_mark["B6"].detail_reference.status == FACT
    assert by_mark["B15"].detail_reference.status == FACT
    assert by_mark["B14"].detail_reference.status == INFERENCE


def test_real_section_and_profile_statuses(real_associations):
    sections = [item.section_status for item in real_associations]
    assert sections.count(FACT) == 12
    assert sections.count(NOT_ESTABLISHED) == 2
    assert [item.member_type_status for item in real_associations].count(
        FACT) == 14
    profiles = [item.section_profile.status for item in real_associations]
    assert profiles.count(FACT) == 1
    assert profiles.count(DERIVED) == 4
    assert profiles.count(UNRESOLVED) == 2
    assert profiles.count(NOT_ESTABLISHED) == 7


def test_real_every_status_is_m31_canonical(real_associations):
    for item in real_associations:
        mapping = item.as_mapping()
        for key in (
                "section_profile", "length", "grid_association",
                "start_position", "end_position", "grid_elevation",
                "floor_level_context", "member_top_level",
                "member_bottom_level", "member_centreline_elevation",
                "graphical_direction", "fabrication_orientation", "quantity",
                "detail_reference", "grade"):
            assert mapping[key]["status"] in STATUSES
            validate_status(mapping[key]["status"])
        assert item.section_status in STATUSES
        assert item.member_type_status in STATUSES


def test_real_no_member_is_geometry_complete(real_associations):
    assert all(
        engine.member_geometry_complete(item) is False
        for item in real_associations)


def test_real_inferred_grid_retains_citations_and_limitations(
    real_associations,
):
    for item in real_associations:
        if item.grid_association.status not in (INFERENCE, CONFLICTED):
            continue
        assert item.grid_association.limitation
        assert item.grid_association.candidates
        for candidate in item.grid_association.candidates:
            if "citation" in candidate:
                assert candidate["citation"]


def test_real_b2_grid_is_conflicted(real_associations):
    b2 = next(item for item in real_associations if item.source_mark == "B2")
    assert b2.grid_association.status == CONFLICTED
    assert len(b2.grid_association.candidates) >= 2
    bands = {
        candidate.get("grid_band")
        for candidate in b2.grid_association.candidates}
    assert {"H-J", "C-D / D-E"}.issubset(bands)


def test_real_register_and_schedule_serialisable(real_associations):
    register = engine.build_association_register(
        real_associations, generated_on="2026-11-06")
    schedule = engine.build_association_schedule(real_associations)
    assert register["member_count"] == 14
    assert len(register["members"]) == 14
    assert len(schedule) == 14
    json.dumps(register)
    json.dumps(schedule)
    assert register["summary"]["members_with_length"] == 0
    assert register["summary"]["members_with_grid_assignment"] == 0
    assert register["summary"]["members_with_quantity"] == 0
