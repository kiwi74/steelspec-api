"""M1.56H9 — S401 DETAIL 31 COMPLETENESS/REFUSAL INVARIANTS.

These tests guard the refusal assessment: Detail 31 must not be promoted to a
fabrication package while its dimensions, quantities, steel grade, weld callouts,
applicability and human approval are missing.

The assessment is a source-investigation artifact, not a fabrication drawing.  The tests
read it and assert that missing information stays visible and that no drawing or approval
was manufactured.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ARTIFACT_DIR = (
    Path(__file__).resolve().parents[1]
    / "artifacts/m156h9-detail31-completeness")
ASSESSMENT = ARTIFACT_DIR / "detail31_completeness_assessment.json"


@pytest.fixture(scope="module")
def assessment() -> dict:
    assert ASSESSMENT.exists(), "the H9 completeness assessment artifact is missing"
    return json.loads(ASSESSMENT.read_text(encoding="utf-8"))


def _walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def test_detail31_is_refused_not_fabrication_ready(assessment):
    assert assessment["detail31_verdict"].startswith("INCOMPLETE")
    assert assessment["fabrication_package_generated"] is False
    assert assessment["drawings_generated"] is False
    assert assessment["fabrication_ready"] is False
    assert assessment["fabrication_authority"] is False


def test_missing_dimensions_remain_visible(assessment):
    fields = assessment["completeness_fields"]
    for name in (
            "member_lengths", "cut_lengths", "hole_diameters_and_positions",
            "component_quantities", "overall_assembly_dimensions"):
        assert fields[name]["status"] == "NOT_ESTABLISHED", name


def test_material_grade_is_not_established(assessment):
    fields = assessment["completeness_fields"]
    assert fields["material_steel_grade"]["status"] == "NOT_ESTABLISHED"
    assert "no steel grade" in fields["material_steel_grade"]["value"].lower()


def test_quantities_are_not_defaulted(assessment):
    for mapping in _walk(assessment):
        if "quantity" in mapping:
            assert not isinstance(mapping["quantity"], (int, float)), mapping
    fields = assessment["completeness_fields"]
    assert fields["component_quantities"]["status"] == "NOT_ESTABLISHED"
    assert "no counts" in fields["component_quantities"]["value"].lower()


def test_general_weld_notes_are_not_misapplied(assessment):
    fields = assessment["completeness_fields"]
    assert fields["weld_types_and_extents"]["status"] == "NOT_ESTABLISHED"
    assert "no weld callout" in fields["weld_types_and_extents"]["value"].lower()
    general = [
        item for item in assessment["verified_component_evidence"]
        if item["component"] == "general steelwork notes"]
    assert general and general[0]["status"] == "GENERAL_NOT_SPECIFIC"


def test_nearby_details_do_not_establish_applicability(assessment):
    applicability = assessment["applicability"]
    assert applicability["keyed_to_sheet"] == "S102"
    assert applicability["st2_reference_printed"] is False
    assert applicability["b14_reference_printed"] is False
    assert applicability["status"] == "NOT_ESTABLISHED"
    fields = assessment["completeness_fields"]
    assert fields["applicability_to_st2_or_b14"]["status"] == "NOT_ESTABLISHED"


def test_ai_observation_is_not_a_human_confirmation(assessment):
    fields = assessment["completeness_fields"]
    assert fields["reviewer_and_approval_status"]["status"] == \
        "AI_AWAITING_REVIEW"
    assert assessment["human_confirmation"]["obtained"] is False
    assert assessment["human_confirmation"]["status"] == "AI_AWAITING_REVIEW"


def test_no_component_or_assembly_is_sufficiently_specified(assessment):
    smallest = assessment["smallest_viable_subassembly"]
    assert smallest["verdict"] == "NONE"
    assert "no component" in smallest["reason"].lower()
    alternatives = assessment["alternative_candidates"]
    assert alternatives
    assert all(item["verdict"] == "INCOMPLETE" for item in alternatives)


def test_no_drawing_or_cad_file_was_generated():
    forbidden = {".pdf", ".dxf", ".dwg", ".step", ".stp", ".ifc"}
    generated = [
        path for path in ARTIFACT_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in forbidden]
    assert generated == []


def test_source_provenance_is_preserved(assessment):
    source = assessment["source"]
    assert source["sheet"] == "S401"
    assert source["revision"] == "E"
    assert source["page"] == 12
    assert "DETAIL 31" in source["detail"]
    assert source["detail_scale"] == "1:10"
    assert source["units"].startswith("mm")
    structural = Path(
        source.get("structural_file_path") or source["structural_file_name"])
    if structural.exists():
        observed = hashlib.sha256(structural.read_bytes()).hexdigest()
        assert observed == source["structural_sha256"]
    else:
        pytest.skip("the structural source is not available locally")
    for name in source["source_crops"].values():
        assert (ARTIFACT_DIR / name).exists()
