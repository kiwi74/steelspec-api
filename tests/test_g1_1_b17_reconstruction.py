"""G1.1 — B17 design-evidence partial member reconstruction tests."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.cad_engine.member_geometry_reconstruction import (
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_INFERENCE,
    CLASS_NOT_ESTABLISHED,
    CLASS_UNRESOLVED,
    RECONSTRUCTION_AUTHORITY_STEELSPEC,
    RECONSTRUCTION_CLASS_CONFLICTED,
    RECONSTRUCTION_STATUS_PARTIAL,
    ReconstructionRefused,
    reconstruct_member_from_design_evidence,
)

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "artifacts" / "a006-m40-production-package" / "registers"
STRUCTURAL_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
A1_SHA = "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0"
A3_SHA = "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1"


def _load(name: str):
    return json.load(open(REG / name))


def _admitted_sources():
    result = {}
    for source in _load("m38-source-verification-register.json")["sources"]:
        result[source["source_id"]] = {
            "file_name": source.get("file_name"),
            "role": source.get("role"),
            "sha256": source.get("actual_sha256")
            or source.get("expected_sha256"),
            "expected_sha256": source.get("expected_sha256"),
            "page_count": source.get("actual_page_count")
            or source.get("expected_page_count"),
        }
    return result


def _record(name: str, collection: str, member_id: str = "SS-M-0011"):
    return next(
        item for item in _load(name)[collection]
        if item.get("member_id") == member_id)


def _base_kwargs():
    return dict(
        member_evidence=_record(
            "member-evidence-register.json", "records"),
        spatial_association=_record(
            "member-spatial-association-register.json", "members"),
        section_admission=_record(
            "member-section-admissions.json", "records"),
        annotation_association=_record(
            "member-annotation-association-register.json", "members"),
        admitted_sources=_admitted_sources(),
        detail_callout_evidence={
            "value": "38/S401",
            "source_citation": (
                "38958_60 Sarsfield Structural drawings.pdf "
                "S101 page 4 rev F"),
            "text": "38/S401 callout at the B15/B17/B16 group",
        },
        length_candidate={
            "value_mm": 380,
            "source_citation": (
                "SAR16_construction_A3sheets_160318.pdf "
                "C-07.11 page 15 rev B"),
            "detail": "detail 11",
            "levels": ["+22,880", "+22,500"],
            "calculation": "22,880 - 22,500 = 380 mm",
            "post_label": "250SHS",
            "association_status": "INFERENCE",
        },
        design_grouping_evidence={
            "members": [
                {"mark": "B15", "section": "250UC73"},
                {"mark": "B16", "section": "75x5 SHS"},
                {"mark": "B17", "section": "250x250x8 SHS"},
            ],
            "components": [
                "250x240x10 end plate",
                "6 FWAR",
                "60x8 steel flat-bar balustrade at 100 CRS",
            ],
            "connection_id": "SS-CX-0020",
            "detail": "Detail 38 on S401 page 12 rev E",
            "source_citation": (
                "38958_60 Sarsfield Structural drawings.pdf "
                "S401 page 12 rev E"),
        },
        plan_location_evidence={
            "value": "S101 page 4 rev F",
            "source_citation": (
                "38958_60 Sarsfield Structural drawings.pdf "
                "S101 page 4 rev F"),
            "bbox": [4130, 1300],
            "bbox_coordinate_system": "PAGE_IMAGE_FRAME_UNDECLARED",
            "annotation_id": "OBS-00019",
            "text": "B17",
        },
        grid_span_evidence={
            "span_mm": 2050,
            "from_grid": "J",
            "to_grid": "K",
            "source_citation": (
                "SAR16_construction_A1sheets_160318.pdf "
                "C-02.03 page 8 rev C"),
        },
        provenance_notes=[
            "Grid register cites A1 C-02.03 page 8 rev C; the admitted A1 "
            "page 8 footer reads rev A. The J-K span is not a member length.",
        ],
    )


def _reconstruct(**overrides):
    kwargs = _base_kwargs()
    kwargs.update(overrides)
    return reconstruct_member_from_design_evidence(**kwargs)


def test_identity_and_mark_are_facts():
    result = _reconstruct()
    identity = result.field("member_identity")
    mark = result.field("mark")
    assert result.overall_status == RECONSTRUCTION_STATUS_PARTIAL
    assert identity.value == "SS-M-0011"
    assert identity.status == CLASS_FACT
    assert identity.authority == RECONSTRUCTION_AUTHORITY_STEELSPEC
    assert mark.value == "B17"
    assert mark.status == CLASS_FACT


def test_section_and_profile():
    result = _reconstruct()
    section = result.field("section")
    profile = result.field("section_profile")
    assert section.value == "250x250x8 SHS"
    assert section.status == CLASS_FACT
    assert profile.status == CLASS_DERIVED
    assert profile.value["depth_mm"] == 250.0
    assert profile.value["width_mm"] == 250.0
    assert profile.value["wall_thickness_mm"] == 8.0


def test_plan_callout_and_actual_detail_are_separate():
    result = _reconstruct()
    callout = result.field("detail_callout")
    actual = result.field("actual_detail")
    bubble = result.field("detail_bubble_label")
    assert callout.value == "38/S401"
    assert callout.status == CLASS_FACT
    assert actual.value == "Detail 38 on S401 page 12 rev E"
    assert actual.value != "38/S101"
    assert actual.status == CLASS_FACT
    assert actual.source["sheet"] == "S401"
    assert actual.source["page"] == 12
    assert bubble.value == "38/S101"
    assert bubble.status == CLASS_FACT


def test_source_provenance_and_exact_sha():
    result = _reconstruct()
    section = result.field("section")
    assert section.sources
    assert all(item["sha256"] == STRUCTURAL_SHA for item in section.sources)
    length = result.field("length")
    assert any(item["sha256"] == A3_SHA for item in length.sources)
    assert any(item["sha256"] == STRUCTURAL_SHA for item in length.sources)
    level = result.field("level_context")
    assert level.source["sha256"] == STRUCTURAL_SHA
    assert level.source["sheet"] == "S101"
    assert level.source["page"] == 4


def test_grid_band_is_inference_not_a_coordinate():
    result = _reconstruct()
    grid = result.field("grid_band")
    coordinates = result.field("grid_coordinates")
    assert grid.value == "J-K"
    assert grid.status == CLASS_INFERENCE
    assert grid.admitted is False
    assert coordinates.value is None
    assert coordinates.status == CLASS_NOT_ESTABLISHED


def test_level_context_is_inference_not_member_elevation():
    result = _reconstruct()
    level = result.field("level_context")
    top = result.field("member_top_level")
    bottom = result.field("member_bottom_level")
    assert level.value == "Main level FFL 22.900"
    assert level.status == CLASS_INFERENCE
    assert level.admitted is False
    assert level.extra["m32_floor_level_context"] == "FFL 22.900"
    assert top.status == CLASS_NOT_ESTABLISHED
    assert bottom.status == CLASS_NOT_ESTABLISHED


def test_graphical_orientation_is_not_fabrication_orientation():
    result = _reconstruct()
    orientation = result.field("orientation")
    fabrication = result.field("fabrication_orientation")
    assert orientation.value == "VERTICAL"
    assert orientation.status == CLASS_INFERENCE
    assert orientation.admitted is False
    assert fabrication.value is None
    assert fabrication.status == CLASS_NOT_ESTABLISHED


def test_length_candidate_is_380_inference_not_admitted():
    result = _reconstruct()
    length = result.field("length")
    assert length.value == 380.0
    assert length.status == CLASS_INFERENCE
    assert length.admitted is False
    assert length.calculation == "22,880 - 22,500 = 380 mm"
    assert length.calculation_inputs == (22880.0, 22500.0, 380.0)
    assert length.extra["candidate_only"] is True
    assert length.extra["used_as_member_length"] is False


def test_removing_a3_evidence_makes_length_not_established():
    result = _reconstruct(length_candidate=None)
    length = result.field("length")
    assert length.value is None
    assert length.status == CLASS_NOT_ESTABLISHED
    assert length.calculation is None


def test_jk_grid_span_never_populates_member_length():
    result = _reconstruct()
    span = result.field("grid_band_span_mm")
    length = result.field("length")
    assert span.value == 2050
    assert span.status == CLASS_INFERENCE
    assert span.extra["used_as_member_length"] is False
    assert "2050" not in (length.calculation or "")
    no_candidate = _reconstruct(length_candidate=None)
    assert no_candidate.field("length").value is None
    assert no_candidate.field("grid_band_span_mm").value == 2050


def test_quantity_grade_start_and_end_remain_unresolved():
    result = _reconstruct()
    assert result.field("quantity").status == CLASS_UNRESOLVED
    assert result.field("quantity").admitted is False
    assert result.field("grade").status == CLASS_NOT_ESTABLISHED
    assert result.field("grade").value is None
    assert result.field("start").status == CLASS_NOT_ESTABLISHED
    assert result.field("start").value is None
    assert result.field("end").status == CLASS_NOT_ESTABLISHED
    assert result.field("end").value is None


def test_member_type_remains_conflicted():
    result = _reconstruct()
    member_type = result.field("member_type")
    assert member_type.status == RECONSTRUCTION_CLASS_CONFLICTED
    assert member_type.admitted is False
    assert len(member_type.conflicts) >= 2


def test_design_grouping_is_not_a_fabrication_assembly():
    result = _reconstruct()
    grouping = result.field("design_grouping")
    fabrication = result.field("fabrication_assembly")
    assert grouping.status == CLASS_FACT
    assert grouping.admitted is True
    assert grouping.extra["fabrication_assembly"] is False
    assert grouping.extra["connection_id"] == "SS-CX-0020"
    assert fabrication.status == CLASS_NOT_ESTABLISHED
    assert fabrication.value is None


def test_no_coordinate_from_bbox_or_proximity():
    result = _reconstruct()
    plan = result.field("plan_location")
    assert plan.status == CLASS_INFERENCE
    assert plan.extra["is_member_coordinate"] is False
    assert plan.bbox == (4130.0, 1300.0)
    assert plan.bbox_coordinate_system == "PAGE_IMAGE_FRAME_UNDECLARED"
    assert result.field("grid_coordinates").value is None
    assert result.field("start").value is None
    assert result.field("end").value is None


def test_prohibited_sources_are_rejected():
    sources = _admitted_sources()
    sources["fab-source"] = {
        "file_name": "ASSY.pdf",
        "role": "FABRICATION",
        "sha256": "0" * 64,
    }
    with pytest.raises(ReconstructionRefused) as exc:
        _reconstruct(admitted_sources=sources)
    assert exc.value.code in (
        "PROHIBITED_SOURCE", "SOURCE_ROLE_NOT_ADMITTED")

    member = copy.deepcopy(_base_kwargs()["member_evidence"])
    member["citations"] = list(member.get("citations") or ()) + [
        "ASSY.pdf S999 page 1 rev A"]
    with pytest.raises(ReconstructionRefused) as exc:
        _reconstruct(member_evidence=member)
    assert exc.value.code == "PROHIBITED_SOURCE"


def test_reconstruction_id_and_output_are_deterministic():
    first = _reconstruct()
    second = _reconstruct()
    assert first.reconstruction_id == second.reconstruction_id
    assert first.as_mapping() == second.as_mapping()
    assert first.reconstruction_id.startswith("G1.1-B17-")
    assert len(first.reconstruction_id) == len("G1.1-B17-") + 16


def test_existing_m11_and_n11b_entry_points_still_import():
    from app.cad_engine.evidence_promotion import evaluate_claim
    from app.cad_engine.member_geometry_reconstruction import (
        evaluate_dimension_chain,
        recover_member_geometry,
    )

    assert callable(evaluate_claim)
    assert callable(evaluate_dimension_chain)
    assert callable(recover_member_geometry)
