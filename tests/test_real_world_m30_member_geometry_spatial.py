"""M30 — member geometry and spatial interpretation tests.

Synthetic fixtures cover controlled edge cases. The real-evidence tests read only the
admitted capture files and the M28 member schedule; no package is modified.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine.member_geometry_interpretation import (
    DERIVED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    apply_interpretations,
    build_grid_coordinate_model,
    build_spatial_register,
    build_spatial_schedule,
    interpret_all_members,
    interpret_member,
    member_drawing_eligibility,
    parse_dimension_chain,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
MEMBER_SCHEDULE = (
    REPO / "artifacts" / "a006-m28-production-package" / "schedules" /
    "member_schedule.json")


def _source(drawing="S401", page=12, revision="E", citation=None):
    citation = citation or (
        f"38958_60 Sarsfield Structural drawings.pdf {drawing} page {page} "
        f"rev {revision}")
    return {
        "source_id": "a006-design-structural-38958",
        "file_name": "38958_60 Sarsfield Structural drawings.pdf",
        "drawing_number": drawing, "page_number": page,
        "revision": revision, "citation": citation,
    }


def _member(**overrides):
    value = {
        "member_id": "SS-M-TEST",
        "source_mark": "TB1",
        "section": "75x5 SHS",
        "section_profile": None,
        "section_profile_classification": None,
        "section_profile_basis": None,
        "grade": None,
        "length_mm": None,
        "quantity": None,
        "grid_reference": None,
        "level": None,
        "orientation": None,
        "citations": [_source()["citation"]],
        "drawing_eligibility": {
            "review_supported": True,
            "fabrication_supported": False,
        },
        "member_relationships": [],
        "design_grouping": [],
    }
    value.update(overrides)
    return value


def _chain(segments, *, mark=None, member_id=None, complete=True,
           axis="GRID_C_TO_K", observation_id="chain-1"):
    return {
        "observation_id": observation_id,
        "kind": "DIMENSION_CHAIN",
        "field": "length",
        "mark": mark,
        "member_id": member_id,
        "axis": axis,
        "segments": segments,
        "complete": complete,
        "classification": FACT,
        "source": _source(),
        "evidence_text": "synthetic printed dimension chain",
    }


def _bubbles():
    return [{
        "drawing_number": "S101", "page_number": 4,
        "positions_px": {
            "C": 100, "D": 200, "E": 300, "F": 400,
            "G": 500, "H": 600, "J": 700, "K": 800},
    }]


def _grid_model():
    chain = _chain([
        {"from_grid": "C", "to_grid": "D", "value_mm": 5950},
        {"from_grid": "D", "to_grid": "E", "value_mm": 4000},
        {"from_grid": "E", "to_grid": "F", "value_mm": 2000},
        {"from_grid": "F", "to_grid": "G", "value_mm": 2000},
        {"from_grid": "G", "to_grid": "H", "value_mm": 4000},
        {"from_grid": "H", "to_grid": "J", "value_mm": 5950},
        {"from_grid": "J", "to_grid": "K", "value_mm": 2050},
    ], observation_id="plan-chain")
    return build_grid_coordinate_model([chain], _bubbles())


# ======================================================================================
# 1-4. Dimension chains
# ======================================================================================
def test_explicit_member_length_extraction():
    member = _member()
    chain = _chain([
        {"from_grid": "A", "to_grid": "B", "value_mm": 3000},
        {"from_grid": "B", "to_grid": "C", "value_mm": 2000},
    ], mark="TB1", member_id="SS-M-TEST")
    result = interpret_member(member, geometry_observations=[chain])
    assert result["length"]["value_mm"] == 5000
    assert result["length"]["classification"] == DERIVED
    assert result["length"]["method"] == "DIMENSION_CHAIN_SUM"
    assert "3000" in result["length"]["calculation"]
    assert "5000" in result["length"]["calculation"]


def test_complete_dimension_chain_derivation():
    model = _grid_model()
    assert len(model["axes"]) == 1
    axis = model["axes"][0]
    assert axis["total_mm"] == 25950
    coordinates = {item["grid"]: item["coordinate_mm"]
                   for item in axis["grid_coordinates"]}
    assert coordinates == {
        "C": 0, "D": 5950, "E": 9950, "F": 11950,
        "G": 13950, "H": 17950, "J": 23900, "K": 25950}
    assert axis["coordinate_classification"] == DERIVED
    assert axis["segment_classification"] == FACT
    assert axis["origin_grid"] == "C"
    assert axis["origin_coordinate_mm"] == 0
    assert "not a project survey datum" in axis["origin_note"]


def test_incomplete_dimension_chain_rejection():
    member = _member()
    chain = _chain([
        {"from_grid": "A", "to_grid": "B", "value_mm": 3000},
        {"from_grid": "B", "to_grid": "C", "value_mm": 2000},
    ], mark="TB1", complete=False)
    parsed = parse_dimension_chain(chain, ["A", "B", "C"])
    assert parsed["status"] != "COMPLETE"
    assert parsed["total_mm"] is None
    result = interpret_member(member, geometry_observations=[chain])
    assert result["length"]["value_mm"] is None
    assert result["length"]["status"] == NOT_ESTABLISHED
    assert "complete" in " ".join(result["length"]["blockers"]).lower()


def test_source_citation_retention():
    member = _member()
    chain = _chain([
        {"from_grid": "A", "to_grid": "B", "value_mm": 3000},
        {"from_grid": "B", "to_grid": "C", "value_mm": 2000},
    ], mark="TB1")
    result = interpret_member(member, geometry_observations=[chain])
    assert _source()["citation"] in result["length"]["sources"]
    model = _grid_model()
    assert model["axes"][0]["source"]["citation"] == _source()["citation"]


# ======================================================================================
# 5-8. Grid, level, cross-sheet and occurrence
# ======================================================================================
def test_grid_reference_association_and_proximity_rejection():
    explicit = interpret_member(
        _member(),
        location_observations=[{
            "evidence_id": "g1", "mark": "TB1", "kind": "GRID_REFERENCE",
            "grid_reference": "H-J", "directness": "DIRECT",
            "source": _source()}])
    assert explicit["grid_reference"]["value"] == "H-J"
    assert explicit["grid_reference"]["classification"] == FACT

    proximity = interpret_member(
        _member(),
        spatial_observations=[{
            "observation_id": "s1", "mark": "TB1",
            "kind": "PLAN_LABEL_GRAPHICAL",
            "adjacent_gridlines": ["H", "J"], "grid_band": "H-J",
            "graphical_direction": "HORIZONTAL", "confidence": "HIGH",
            "source": _source()}])
    assert proximity["grid_reference"]["value"] is None
    assert proximity["grid_reference"]["status"] == NOT_ESTABLISHED
    assert proximity["grid_reference"]["classification"] == INFERENCE
    assert proximity["grid_reference"]["graphical_observations"]
    assert "proximity" not in json.dumps(proximity["grid_reference"]).lower()


def test_level_association_and_plan_context_rejection():
    explicit = interpret_member(
        _member(),
        location_observations=[{
            "evidence_id": "l1", "mark": "TB1", "kind": "LEVEL",
            "value": "FFL 22.900", "directness": "DIRECT",
            "source": _source()}])
    assert explicit["level"]["value"] == "FFL 22.900"
    assert explicit["level"]["classification"] == FACT

    context = interpret_member(
        _member(),
        geometry_observations=[{
            "observation_id": "ffl", "kind": "LEVEL_REFERENCE",
            "value": "FFL 22.750", "classification": FACT,
            "source": _source()}])
    assert context["level"]["value"] is None
    assert context["level"]["status"] == NOT_ESTABLISHED
    assert context["level"]["plan_level_context"][0]["value"] == "FFL 22.750"
    assert context["level"]["plan_level_context"][0]["assigned_to_member"] is False


def test_cross_sheet_member_reconciliation():
    member = _member()
    location = [
        {"evidence_id": "a", "mark": "TB1", "kind": "MEMBER_LABEL",
         "source": _source(drawing="S101", page=4, revision="F")},
        {"evidence_id": "b", "mark": "TB1", "kind": "MEMBER_LABEL",
         "source": _source(drawing="S102", page=5, revision="F")},
    ]
    spatial = [{
        "observation_id": "c", "mark": "TB1", "kind": "PLAN_LABEL_GRAPHICAL",
        "source": _source(drawing="S102", page=5, revision="F")}]
    result = interpret_member(
        member, location_observations=location,
        spatial_observations=spatial)
    assert result["cross_sheet"]["occurrence_sheets"] == ["S101", "S102"]
    assert result["cross_sheet"]["occurrence_count"] == 3
    assert result["cross_sheet"]["status"] == (
        "RECONCILED_APPEARANCES_NOT_QUANTITY")


def test_repeated_occurrence_is_not_physical_quantity():
    member = _member()
    location = [
        {"evidence_id": f"l{i}", "mark": "TB1", "kind": "MEMBER_LABEL",
         "source": _source(drawing=f"S10{i}", page=3 + i, revision="F")}
        for i in range(3)]
    result = interpret_member(member, location_observations=location)
    assert result["quantity"]["value"] is None
    assert result["quantity"]["status"] == NOT_ESTABLISHED
    assert result["quantity"]["appearance_count"] == 3
    assert "not physical quantities" in " ".join(
        result["quantity"]["blockers"])


# ======================================================================================
# 9-12. Section, grade, orientation, association
# ======================================================================================
def test_section_designation_and_profile_separation():
    result = interpret_member(_member(section="75x5 SHS"))
    assert result["section"]["value"] == "75x5 SHS"
    assert result["section"]["classification"] == FACT
    assert result["profile"]["status"] == "COMPLETE"
    assert result["profile"]["classification"] == DERIVED
    assert result["profile"]["value"]["depth"] == 75
    assert result["profile"]["value"]["width"] == 75
    assert result["profile"]["value"]["wall_thickness"] == 5
    assert result["grade"]["value"] is None
    assert result["grade"]["status"] == NOT_ESTABLISHED


def test_unsupported_material_grade_rejection():
    result = interpret_member(_member(section="250UC73"))
    assert result["section"]["classification"] == FACT
    assert result["profile"]["value"] is None
    assert result["profile"]["status"] == NOT_ESTABLISHED
    assert "no catalogue geometry" in " ".join(
        result["profile"]["blockers"])
    assert result["grade"]["value"] is None
    assert result["grade"]["classification"] == NOT_ESTABLISHED


def test_unsupported_orientation_rejection():
    result = interpret_member(
        _member(),
        spatial_observations=[{
            "observation_id": "o1", "mark": "TB1",
            "kind": "PLAN_LABEL_GRAPHICAL",
            "graphical_direction": "VERTICAL", "source": _source()}])
    assert result["orientation"]["value"] is None
    assert result["orientation"]["status"] == NOT_ESTABLISHED
    assert result["orientation"]["graphical_observations"][0][
        "status"] == "OBSERVED_NOT_ASSIGNED"


def test_unsupported_member_association_rejection():
    existing = [{"connection_id": "SS-CX-1", "kind": "PRINTED"}]
    result = interpret_member(
        _member(member_relationships=existing),
        location_observations=[{
            "evidence_id": "a1", "mark": "TB1", "kind": "MEMBER_TO_MEMBER",
            "relationship": "UNASSIGNED_DETAIL_MEMBER", "directness": "AMBIGUOUS",
            "evidence_text": "the section matches but the member is unlabelled",
            "source": _source()}])
    assert result["associations"]["existing_member_relationships"] == existing
    assert result["associations"]["explicit_relationship_evidence"] == []
    assert result["associations"]["rejected_ambiguous_observations"]
    assert "section similarity" in result["associations"]["note"].lower()


# ======================================================================================
# 13-15. Coordinates, preservation, eligibility
# ======================================================================================
def test_spatial_coordinate_provenance():
    plan_chain = _chain([
        {"from_grid": "C", "to_grid": "D", "value_mm": 5950},
        {"from_grid": "D", "to_grid": "E", "value_mm": 4000},
        {"from_grid": "E", "to_grid": "F", "value_mm": 2000},
        {"from_grid": "F", "to_grid": "G", "value_mm": 2000},
        {"from_grid": "G", "to_grid": "H", "value_mm": 4000},
        {"from_grid": "H", "to_grid": "J", "value_mm": 5950},
        {"from_grid": "J", "to_grid": "K", "value_mm": 2050},
    ], observation_id="plan-chain")
    member_chain = _chain([
        {"from_grid": "H", "to_grid": "J", "value_mm": 5950},
    ], mark="TB1", observation_id="member-chain")
    model = build_grid_coordinate_model([plan_chain], _bubbles())
    result = interpret_member(
        _member(), geometry_observations=[plan_chain, member_chain],
        location_observations=[{
            "evidence_id": "g1", "mark": "TB1", "kind": "GRID_REFERENCE",
            "grid_reference": "H-J", "directness": "DIRECT",
            "source": _source()}],
        grid_model=model)
    assert result["start_coordinate"]["value"] == {
        "grid": "H", "axis": "GRID_C_TO_K", "coordinate_mm": 17950}
    assert result["end_coordinate"]["value"] == {
        "grid": "J", "axis": "GRID_C_TO_K", "coordinate_mm": 23900}
    assert result["start_coordinate"]["classification"] == DERIVED
    assert result["start_coordinate"]["provenance"]["origin_grid"] == "C"
    assert result["start_coordinate"]["provenance"]["source"]


def test_existing_evidence_is_preserved_and_never_overwritten():
    member = _member(length_mm=1234, quantity=2, grade="300")
    chain = _chain([
        {"from_grid": "A", "to_grid": "B", "value_mm": 3000},
        {"from_grid": "B", "to_grid": "C", "value_mm": 2000},
    ], mark="TB1")
    result = interpret_member(member, geometry_observations=[chain])
    assert result["length"]["value_mm"] == 5000
    updated = apply_interpretations([member], [result])
    assert updated[0]["length_mm"] == 1234
    assert updated[0]["quantity"] == 2
    assert updated[0]["grade"] == "300"
    reconciliation = updated[0]["reconciliation_required"]
    assert {item["field"] for item in reconciliation} == {"length_mm"}
    assert reconciliation[0]["action"] == "existing admitted value preserved"


def test_member_drawing_eligibility_is_fail_closed():
    interpretation = {
        "length": {"value_mm": 5000},
        "quantity": {"value": 1},
        "grade": {"value": "300"},
        "grid_reference": {"value": "H-J"},
        "level": {"value": "FFL 22.900"},
        "start_coordinate": {"value": {"grid": "H"}},
        "end_coordinate": {"value": {"grid": "J"}},
        "orientation": {"value": "VERTICAL"},
        "profile": {"status": "COMPLETE"},
    }
    eligibility = member_drawing_eligibility(
        interpretation, {"review_supported": True})
    assert eligibility["fabrication_supported"] is False
    assert eligibility["missing_requirements"] == ["engineering_approval"]
    assert "engineering approval" in " ".join(eligibility["blockers"]).lower()


def test_duplicate_member_identity_is_rejected():
    with pytest.raises(ValueError, match="duplicate member identity"):
        interpret_all_members([
            _member(), _member(source_mark="TB2")])


# ======================================================================================
# Real admitted evidence
# ======================================================================================
def _real_evidence():
    geometry = json.loads(
        (CAPTURES / "a006-design-member-geometry-evidence.json").read_text())
    location = json.loads(
        (CAPTURES / "a006-design-member-location-evidence.json").read_text())
    spatial = json.loads(
        (CAPTURES / "a006-design-m16-spatial-observations.json").read_text())
    members = json.loads(MEMBER_SCHEDULE.read_text())
    model = build_grid_coordinate_model(
        geometry["observations"], spatial["grid_bubbles"])
    interpretations = interpret_all_members(
        members, geometry_observations=geometry["observations"],
        location_observations=location["observations"],
        spatial_observations=spatial["observations"], grid_model=model)
    return model, interpretations, members


def test_real_grid_chain_is_derived_with_provenance():
    model, _, _ = _real_evidence()
    assert len(model["axes"]) == 1
    axis = model["axes"][0]
    assert axis["axis"] == "GRID_C_TO_K"
    assert axis["total_mm"] == 25950
    assert len(axis["grid_coordinates"]) == 8
    assert axis["source"]["citation"] == (
        "SAR16_construction_A1sheets_160318.pdf C-02.03 page 8 rev C")
    assert axis["structural_member_applicability"] == NOT_ESTABLISHED


def test_real_14_members_remain_unresolved_but_preserved():
    model, interpretations, members = _real_evidence()
    assert len(interpretations) == 14
    assert len({item["member_id"] for item in interpretations}) == 14
    for item in interpretations:
        assert item["length"]["value_mm"] is None
        assert item["length"]["status"] == NOT_ESTABLISHED
        assert item["grid_reference"]["value"] is None
        assert item["level"]["value"] is None
        assert item["orientation"]["value"] is None
        assert item["quantity"]["value"] is None
        assert item["start_coordinate"]["value"] is None
        assert item["end_coordinate"]["value"] is None
        assert item["drawing_eligibility"]["fabrication_supported"] is False
        assert item["existing_evidence_preserved"] is True
    by_mark = {item["source_mark"]: item for item in interpretations}
    for mark in ("B15", "B16", "B17"):
        assert by_mark[mark]["grid_reference"]["classification"] == INFERENCE
        assert by_mark[mark]["grid_reference"]["graphical_observations"]
        assert by_mark[mark]["orientation"]["value"] is None
    # Existing sections and derived profiles are preserved.
    source = {item["source_mark"]: item for item in members}
    assert by_mark["B15"]["section"]["value"] == source["B15"]["section"]
    assert by_mark["B16"]["profile"]["preserved"] is True
    assert by_mark["B16"]["profile"]["status"] == "COMPLETE"
    assert by_mark["B17"]["profile"]["preserved"] is True
    assert by_mark["B2"]["profile"]["status"] == "PARTIAL"
    assert by_mark["B7"]["profile"]["status"] == "COMPLETE"


def test_real_spatial_register_and_schedule_counts():
    model, interpretations, _ = _real_evidence()
    register = build_spatial_register(interpretations, model)
    schedule = build_spatial_schedule(interpretations)
    assert register["member_count"] == 14
    assert register["grid_axis_count"] == 1
    assert register["grid_coordinate_count"] == 8
    assert register["members_with_length_established"] == 0
    assert register["members_with_grid_established"] == 0
    assert register["members_with_coordinates_established"] == 0
    assert register["members_fabrication_supported"] == 0
    assert len(schedule) == 14
    assert all(row["length_mm"] is None for row in schedule)
    assert all(row["fabrication_supported"] is False for row in schedule)
