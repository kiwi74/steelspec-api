"""G1.5 Slice 2 — Sarsfield B17/ST2 cross-drawing case adapter tests."""
from __future__ import annotations

import json

import pytest

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.member_geometry_reconstruction import (
    reconstruct_member_from_design_evidence,
)
from app.cad_engine.sarsfield_cross_drawing_cases import (
    build_b17_case,
    build_st2_case,
)
from app.cad_engine.sarsfield_feature_interpretations import (
    ST2FeatureReconstructor,
    default_sarsfield_design_sources,
)
from tests.test_g1_4_b17_feature_generalisation import _evidence


def _b17_fixture():
    member = reconstruct_member_from_design_evidence(**_evidence())
    return build_b17_case(
        member, admitted_sources=default_sarsfield_design_sources())


def _st2_fixture():
    feature = ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    return build_st2_case(feature)


@pytest.fixture(scope="module")
def b17():
    return _b17_fixture()


@pytest.fixture(scope="module")
def st2():
    return _st2_fixture()


def _reading(case, field):
    return next(
        reading for reading in case.reconciliation.readings
        if reading.field == field)


def _match(case, entity_id):
    return next(
        match for match in case.reconciliation.matches
        if match.entity_id == entity_id)


# --------------------------------------------------------------------------------------
# B17
# --------------------------------------------------------------------------------------
def test_b17_design_identity_is_separate_from_instance_and_quantity(b17):
    match = b17.design_identity_match
    assert b17.design_identity_status == FACT
    assert match.match_status == "SAME_ENTITY"
    assert match.evidence_status == FACT
    assert match.confidence == "HIGH"
    assert b17.physical_instance_status == "UNRESOLVED"
    assert match.instance_status == "UNRESOLVED"
    assert b17.quantity_status == UNRESOLVED
    assert match.quantity_status == UNRESOLVED
    assert any(
        "plan label" in item for item in match.unresolved_conditions)


def test_b17_schedule_section_and_detail_provenance(b17):
    mark = b17.result("mark")
    section = b17.result("section")
    callout = b17.result("detail_callout")
    actual = b17.result("actual_detail")
    bubble = b17.result("detail_bubble_label")
    assert mark.final_status == FACT
    assert mark.value == "B17"
    assert section.final_status == FACT
    assert section.value == "250x250x8 SHS"
    assert any(
        source.drawing_number == "S101" and source.revision == "F"
        for source in section.sources)
    assert callout.final_status == FACT
    assert callout.value == "38/S401"
    assert actual.final_status == FACT
    assert actual.value == "Detail 38 on S401 page 12 rev E"
    assert any(
        source.drawing_number == "S401"
        and source.page_number == 12
        and source.revision == "E"
        for source in actual.sources)
    assert bubble.final_status == FACT
    assert bubble.value == "38/S101"
    assert callout.value != bubble.value


def test_b17_callout_and_bubble_are_separate_matches(b17):
    callout = _match(b17, "38/S401")
    bubble = _match(b17, "38/S101")
    assert callout.match_status == "SAME_FEATURE"
    assert callout.evidence_status == FACT
    assert bubble.match_status == "RELATED"
    assert bubble.evidence_status == INFERENCE
    assert callout.match_id != bubble.match_id


def test_b17_length_candidate_remains_inference(b17):
    result = b17.result("length")
    reading = _reading(b17, "length")
    assert result.final_status == INFERENCE
    assert result.value == 380.0
    assert result.admitted is False
    assert result.arithmetic_status == "COMPLETE"
    assert "22,880 - 22,500 = 380 mm" in (result.calculation or "")
    assert reading.value == 380.0
    assert reading.status == INFERENCE
    assert reading.applicability == "INFERRED"
    assert "22,880 - 22,500 = 380 mm" in (reading.calculation or "")
    assert b17.applicability_status == INFERENCE


def test_b17_380_candidate_post_is_not_b17(b17):
    post = _match(b17, "250SHS post detail 11")
    assert post.match_status == "RELATED"
    assert post.evidence_status == INFERENCE
    assert post.match_id != b17.design_identity_match.match_id
    assert "A-B17-A3-POST" not in b17.design_identity_match.appearance_ids


def test_b17_grid_span_never_becomes_member_length(b17):
    grid = b17.result("grid_band_span_mm")
    length = b17.result("length")
    assert grid.final_status == INFERENCE
    assert grid.value == 2050.0
    assert grid.admitted is False
    assert grid.arithmetic_status == "COMPLETE"
    assert grid.target_field != "length"
    assert "2050" not in (length.calculation or "")
    assert length.value == 380.0


def test_b17_design_grouping_is_not_a_fabrication_assembly(b17):
    grouping = b17.result("design_grouping")
    assembly = b17.result("fabrication_assembly")
    assert grouping.final_status == FACT
    assert "not a fabrication assembly" in grouping.statement
    assert "B17" in str(grouping.value)
    assert assembly.final_status == NOT_ESTABLISHED
    assert assembly.admitted is False


def test_b17_unresolved_conditions_remain_unresolved(b17):
    assert b17.result("member_type").final_status == CONFLICTED
    assert b17.result("grade").final_status == NOT_ESTABLISHED
    assert b17.result("quantity").final_status == UNRESOLVED
    assert b17.result("start").final_status == NOT_ESTABLISHED
    assert b17.result("end").final_status == NOT_ESTABLISHED
    assert b17.result("start_end").final_status == NOT_ESTABLISHED
    assert b17.result("member_top_level").final_status == NOT_ESTABLISHED
    assert b17.result("member_bottom_level").final_status == NOT_ESTABLISHED
    assert b17.result("orientation").final_status == INFERENCE
    assert b17.result("fabrication_orientation").final_status == (
        NOT_ESTABLISHED)
    assert b17.result("fabrication_assembly").final_status == NOT_ESTABLISHED
    assert b17.unresolved_conditions
    assert any("length" in item.lower() for item in b17.unresolved_conditions)


def test_b17_member_type_conflict_preserves_both_readings(b17):
    result = b17.result("member_type")
    reading = _reading(b17, "member_type")
    text = (result.statement + " " + reading.statement).lower()
    assert result.final_status == CONFLICTED
    assert result.value is None
    assert "beam" in text
    assert "vert" in text
    assert reading.status == CONFLICTED


def test_b17_no_approval_or_fabrication_permission(b17):
    mapping = b17.as_mapping()
    assert "approval" not in mapping
    assert "fabrication_permission" not in mapping
    assert "cad_permitted" not in mapping
    assert "fabrication_package_permitted" not in mapping


# --------------------------------------------------------------------------------------
# ST2
# --------------------------------------------------------------------------------------
def test_st2_design_identity_and_detail_provenance(st2):
    assert st2.design_identity_status == FACT
    assert st2.physical_instance_status == "UNRESOLVED"
    assert st2.quantity_status == UNRESOLVED
    identity = st2.result("design_identity")
    detail = st2.result("detail_reference")
    section = st2.result("section")
    assert identity.final_status == FACT
    assert identity.value == "ST2"
    assert any(
        source.drawing_number == "C-04.06"
        and source.page_number == 21
        and source.revision == "B"
        for source in identity.sources)
    assert detail.final_status == FACT
    assert detail.value == "C-07.74 detail 74"
    assert any(
        source.drawing_number == "C-07.74"
        and source.page_number == 57
        and source.revision == "B"
        for source in detail.sources)
    assert section.final_status == FACT
    assert section.value == "250PFC"


def test_st2_printed_geometry_is_preserved(st2):
    expected = {
        "riser_count": 15,
        "riser_height_mm": 181,
        "tread_count": 14,
        "tread_depth_mm": 305,
        "going_mm": 280,
        "nosing_mm": 25,
    }
    for name, value in expected.items():
        result = st2.result(name)
        assert result.final_status == FACT
        assert result.value == value
    assert st2.result("total_rise_mm").final_status == DERIVED
    assert st2.result("total_rise_mm").value == 2715.0
    assert st2.result("horizontal_run_mm").final_status == DERIVED
    assert st2.result("horizontal_run_mm").value == 3920.0
    assert st2.result("stair_slope_geometry_mm").final_status == DERIVED
    assert st2.result("stair_slope_geometry_mm").value == 4768.4
    assert st2.result("stair_pitch_deg").final_status == DERIVED
    assert st2.result("stair_pitch_deg").value == 34.71
    assert "never a stringer cut length" in (
        st2.result("stair_slope_geometry_mm").statement)


def test_st2_alternative_305_interpretation_is_unresolved(st2):
    alternative = st2.result("horizontal_run_alternative")
    reading = _reading(st2, "horizontal_run_alternative")
    assert alternative.final_status == UNRESOLVED
    assert alternative.value is None
    assert reading.value == 4270.0
    assert reading.status == UNRESOLVED
    assert "305" in reading.statement
    assert "nosing" in reading.statement.lower()
    assert "14 x 305 = 4,270 mm" in (reading.calculation or "")
    assert st2.result("horizontal_run_mm").final_status == DERIVED
    assert st2.result("horizontal_run_mm").value == 3920.0
    assert st2.result("stair_slope_alternative").final_status == UNRESOLVED
    assert st2.result("stair_pitch_alternative").final_status == UNRESOLVED


def test_st2_levels_and_discrepancies(st2):
    assert st2.result("lower_level_mm").value == 20200.0
    assert st2.result("main_ffl_mm").value == 22900.0
    assert st2.result("deck_level_mm").value == 22880.0
    assert st2.result("ffl_to_lower_level_mm").final_status == DERIVED
    assert st2.result("ffl_to_lower_level_mm").value == 2700.0
    assert st2.result("deck_to_lower_level_mm").final_status == DERIVED
    assert st2.result("deck_to_lower_level_mm").value == 2680.0
    for name, value in (
            ("rise_ffl_discrepancy_mm", 15.0),
            ("rise_deck_discrepancy_mm", 35.0)):
        result = st2.result(name)
        reading = _reading(st2, name)
        assert result.final_status == ENGINEERING_APPROVAL_REQUIRED
        assert result.value is None
        assert reading.value == value
        assert reading.status == ENGINEERING_APPROVAL_REQUIRED
        assert "governing stair top interface" in reading.statement
    assert st2.result("level_discrepancy_resolution").final_status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2.result("stair_top_interface").final_status == NOT_ESTABLISHED
    assert st2.result("stair_bottom_interface").final_status == (
        NOT_ESTABLISHED)


def test_st2_unresolved_structural_items(st2):
    assert st2.result("stringer_cut_length").final_status == NOT_ESTABLISHED
    assert st2.result("stringer_cut_length").value is None
    assert st2.result("stringer_end_conditions").final_status == (
        NOT_ESTABLISHED)
    assert st2.result("structural_connections").final_status == (
        ENGINEERING_APPROVAL_REQUIRED)
    assert st2.result("grade").final_status == NOT_ESTABLISHED
    assert st2.result("fabrication_orientation").final_status == (
        NOT_ESTABLISHED)
    assert st2.result("fabrication_assembly").final_status == NOT_ESTABLISHED
    assert st2.result("stringer_project_quantity").final_status == (
        UNRESOLVED)
    assert st2.result("st2_instance_count").final_status == UNRESOLVED
    assert st2.applicability_status == NOT_ESTABLISHED


def test_st2_slope_is_not_a_cut_length(st2):
    slope = st2.result("stair_slope_geometry_mm")
    cut = st2.result("stringer_cut_length")
    assert slope.final_status == DERIVED
    assert slope.value == 4768.4
    assert "never a stringer cut length" in slope.statement
    assert cut.final_status == NOT_ESTABLISHED
    assert cut.value is None
    assert cut.admitted is False
    assert st2.applicability_status == NOT_ESTABLISHED


def test_st2_section_ee_remains_an_unresolved_possible_instance(st2):
    result = st2.result("section_ee_st2_instance_ambiguity")
    section_ee = _match(st2, "ST2 (Section EE)")
    assert result.final_status == UNRESOLVED
    assert section_ee.match_status == "AMBIGUOUS"
    assert section_ee.evidence_status == UNRESOLVED
    assert section_ee.instance_status == "UNRESOLVED"
    assert section_ee.match_id != st2.design_identity_match.match_id
    assert "A-ST2-SECTION-EE" not in st2.design_identity_match.appearance_ids
    assert any(
        "second instance" in item for item in section_ee.unresolved_conditions)


def test_st2_b6_is_not_an_st2_stringer(st2):
    b6 = _match(st2, "B6")
    association = st2.result("b6_association")
    assert b6.match_status == "RELATED"
    assert b6.evidence_status == INFERENCE
    assert b6.match_id != st2.design_identity_match.match_id
    assert "A-B6-SECTION-MATCH" not in (
        st2.design_identity_match.appearance_ids)
    assert association.final_status == NOT_ESTABLISHED
    assert association.value is None
    reading = _reading(st2, "b6_association")
    assert "section match" in reading.statement.lower()


def test_st2_material_standard_is_not_a_grade(st2):
    standard = st2.result("material_standard")
    assert standard.final_status == FACT
    assert standard.value == "NZS 3404"
    assert "not a member grade" in standard.statement
    assert st2.result("grade").final_status == NOT_ESTABLISHED


def test_st2_no_approval_or_fabrication_permission(st2):
    mapping = st2.as_mapping()
    assert "approval" not in mapping
    assert "fabrication_permission" not in mapping
    assert "cad_permitted" not in mapping
    assert "fabrication_package_permitted" not in mapping


# --------------------------------------------------------------------------------------
# Cross-cutting
# --------------------------------------------------------------------------------------
def test_cases_are_deterministic_and_json_serializable(b17, st2):
    first = _b17_fixture()
    second = _b17_fixture()
    assert first.as_mapping() == second.as_mapping()
    first_st2 = _st2_fixture()
    second_st2 = _st2_fixture()
    assert first_st2.as_mapping() == second_st2.as_mapping()
    json.dumps(b17.as_mapping(), sort_keys=True)
    json.dumps(st2.as_mapping(), sort_keys=True)


def test_input_features_are_not_mutated():
    member = reconstruct_member_from_design_evidence(**_evidence())
    feature = ST2FeatureReconstructor().reconstruct(
        admitted_sources=default_sarsfield_design_sources())
    before_st2 = feature.as_mapping()
    build_st2_case(feature)
    assert feature.as_mapping() == before_st2
    # The B17 feature is built inside the adapter from the immutable member.
    before_member = member.as_mapping()
    build_b17_case(
        member, admitted_sources=default_sarsfield_design_sources())
    assert member.as_mapping() == before_member


def test_source_provenance_is_preserved_in_results(b17, st2):
    b17_section = b17.result("section")
    b17_length = b17.result("length")
    st2_detail = st2.result("detail_reference")
    st2_identity = st2.result("design_identity")
    st2_b6 = _reading(st2, "b6_association")
    assert any(
        source.drawing_number == "S101" for source in b17_section.sources)
    assert any(
        source.drawing_number == "C-07.11" for source in b17_length.sources)
    assert any(
        source.drawing_number == "C-07.74" and source.page_number == 57
        for source in st2_detail.sources)
    assert any(
        source.drawing_number == "C-04.06" and source.page_number == 21
        for source in st2_identity.sources)
    assert any(
        source.drawing_number in ("S101", "S102") for source in st2_b6.sources)
