"""M1.12B — A007 left-joint source geometry recovery: focused proofs.

WHAT THIS PROVES
================
The register is source-identified, deterministic, source-located and schema-complete.
It preserves every uncertain classification, the 22/14 hole conflict and the 105-left /
100-right discrepancy. No entity is accepted automatically, no drawing is generated and no
engineering or fabrication readiness is claimed. The review package exposes ACCEPT / REJECT /
UNCERTAIN for every entity and starts entirely PENDING.
"""
from __future__ import annotations

import ast
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from app.cad_engine import a007_pdf_verification
from app.cad_engine import a007_source_geometry as geometry

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
SPEC_FINGERPRINT = (
    "1a97071d98e26857017742ec019c45eb29f80cfff39fab5ac98be49678fbe044")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def register() -> geometry.GeometryRegister:
    return geometry.extract_left_joint_geometry(SOURCE)


def _by_type(register: geometry.GeometryRegister, entity_type: str):
    return [entity for entity in register.entities if entity.entity_type == entity_type]


def _by_label(register: geometry.GeometryRegister, label: str):
    return [entity for entity in register.entities if entity.label == label]


def _by_candidate(register: geometry.GeometryRegister, candidate: str):
    return [entity for entity in register.entities
            if entity.candidate_type == candidate]


# ======================================================================================
# 1. Source identity and page identity.
# ======================================================================================
def test_source_pdf_identity_and_page(register):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == geometry.SOURCE_PDF_SHA256
    assert register.source_pdf_sha256 == geometry.SOURCE_PDF_SHA256
    assert register.source_page_number == 7
    assert register.source_page_rotation == 90
    assert register.content_operator_count == 11816
    assert register.text_run_count == 74
    assert register.content_stream_sha256
    for marker in geometry.SOURCE_PAGE_MARKERS:
        assert marker in register.source_page_markers


def test_an_unidentified_source_is_refused():
    with pytest.raises(geometry.SourceIdentityError):
        geometry.extract_left_joint_geometry(b"not a PDF")
    changed = bytearray(SOURCE.read_bytes())
    changed[-10] = (changed[-10] + 1) % 256
    with pytest.raises(geometry.SourceIdentityError):
        geometry.extract_left_joint_geometry(bytes(changed))


# ======================================================================================
# 2. Determinism and stable IDs.
# ======================================================================================
def test_extraction_is_deterministic():
    first = geometry.extract_left_joint_geometry(SOURCE)
    second = geometry.extract_left_joint_geometry(SOURCE)
    assert first.canonical_json() == second.canonical_json()
    assert first.fingerprint == second.fingerprint
    assert [entity.entity_id for entity in first.entities] == [
        entity.entity_id for entity in second.entities]


def test_entity_ids_are_stable_and_unique(register):
    ids = [entity.entity_id for entity in register.entities]
    assert len(ids) == len(set(ids))
    for entity_id in ids:
        assert entity_id.startswith("A007-P7-")
        prefix, number = entity_id.rsplit("-", 1)
        assert prefix in {"A007-P7-PATH", "A007-P7-TEXT", "A007-P7-ASSOC",
                          "A007-P7-ISSUE"}
        assert len(number) == 4 and number.isdigit()
        assert entity_id != "TEMP"


# ======================================================================================
# 3. Coordinate transforms.
# ======================================================================================
def test_coordinate_transforms_are_valid_and_declared(register):
    assert geometry.content_to_display(279.36, 31.92) == (31.92, 279.36)
    assert geometry.display_to_content(31.92, 279.36) == (279.36, 31.92)
    for x, y in ((0, 0), (612, 0), (0, 792), (612, 792), (123.4, 567.8)):
        display = geometry.content_to_display(x, y)
        assert geometry.display_to_content(*display) == (x, y)
    for region in register.regions:
        assert region.content_box == geometry._box_display_to_content(region.display_box)
    text_105 = _by_label(register, "TEXT_105_LEFT_JOINT")[0]
    assert text_105.content_points[0] == pytest.approx((279.36, 31.92))
    assert geometry.content_to_display(*text_105.content_points[0]) == pytest.approx(
        (31.92, 279.36))
    text_100 = _by_label(register, "TEXT_100_RIGHT_JOINT")[0]
    assert geometry.content_to_display(*text_100.content_points[0]) == pytest.approx(
        (619.68, 279.12))


# ======================================================================================
# 4. Schema and source locators.
# ======================================================================================
def test_geometry_register_schema(register):
    mapping = register.as_mapping()
    assert mapping["schema"] == "steelspec-a007-left-joint-source-geometry-1"
    assert mapping["source"]["pdf_sha256"] == geometry.SOURCE_PDF_SHA256
    assert mapping["source"]["page_number"] == 7
    assert mapping["all_pending"] is True
    required = {
        "entity_id", "entity_type", "classification", "source_pdf_sha256",
        "page_number", "source_locator", "coordinate_system", "content_bbox_pt",
        "display_bbox_pt", "content_points_pt", "line_style", "associated_text",
        "extraction_method", "confidence", "review_status", "evidence", "notes",
        "candidate_type", "label", "related_entity_ids",
    }
    for entity in mapping["entities"]:
        assert set(entity) == required
        assert entity["classification"] in geometry.CLASSIFICATIONS
        assert entity["review_status"] == geometry.REVIEW_PENDING
        assert entity["confidence"] in (
            geometry.CONFIDENCE_HIGH, geometry.CONFIDENCE_MODERATE,
            geometry.CONFIDENCE_LOW, geometry.CONFIDENCE_NONE)
        assert entity["source_pdf_sha256"] == geometry.SOURCE_PDF_SHA256
        assert entity["page_number"] == 7
        assert entity["extraction_method"]
        assert entity["coordinate_system"]
        assert entity["source_locator"]["content_stream_sha256"] == (
            register.content_stream_sha256)


def test_source_locators_are_reproducible_ranges(register):
    for entity in register.entities:
        locator = entity.source_locator
        if "operator_start" in locator:
            assert 0 <= locator["operator_start"] <= locator["operator_end"] < (
                register.content_operator_count)
        for start, end in locator.get("operator_ranges", ()):
            assert 0 <= start <= end < register.content_operator_count
        if "text_run_index" in locator:
            assert 0 <= locator["text_run_index"] < register.text_run_count
    circle = _by_type(register, "DETAIL_CIRCLE_CANDIDATE")[0]
    locator = circle.source_locator
    assert locator["member_count"] > 100
    assert len(locator["operator_ranges"]) == locator["member_count"]
    assert locator["inlier_point_count"] >= geometry.DETAIL_CIRCLE_MIN_INLIERS
    assert locator["fit_radius_display_pt"] > 50.0
    assert locator["visual_prior_display_pt"] == [295.0, 465.0, 75.0]


def test_path_inventory_accounts_for_every_selected_path(register):
    inventory = register.path_inventory
    assert inventory["selected_paths"] > 0
    assert inventory["represented_paths"] == inventory["selected_paths"]
    assert inventory["unrepresented_paths"] == 0
    assert inventory["selected_paths"] == (
        inventory["stroked_paths"] + inventory["filled_paths"])


# ======================================================================================
# 5. Required left-joint elements and association evidence.
# ======================================================================================
def test_required_geometry_candidates_are_registered(register):
    for candidate in (
            "HORIZONTAL_MEMBER_OUTLINE_CANDIDATE",
            "VERTICAL_MEMBER_OUTLINE_CANDIDATE",
            "FLANGE_WEB_LINE_CANDIDATE",
            "PLATE_OUTLINE_CANDIDATE",
            "HOLE_OR_BOLT_MARK_CANDIDATE",
            "WELD_LEADER_CANDIDATE",
            "SECTION_LINE_CANDIDATE",
            "SECTION_ARROW_CANDIDATE",
            "DETAIL_CIRCLE_CANDIDATE",
            "DIMENSION_LINE_CANDIDATE"):
        assert _by_candidate(register, candidate), candidate


def test_required_text_observations_are_registered(register):
    for label in (
            "TEXT_88_LEFT_END", "TEXT_88_RIGHT_END", "TEXT_7645",
            "TEXT_105_LEFT_JOINT", "TEXT_100_RIGHT_JOINT",
            "TEXT_SECTION_B_LABEL", "TEXT_MK", "TEXT_WELD_FLANGES",
            "TEXT_WELD_TO_FLGS", "TEXT_WELD_BOTH_SIDES", "TEXT_MEMBER_032X",
            "TEXT_MEMBER_006X"):
        assert _by_label(register, label), label


def test_dimension_associations_carry_source_evidence(register):
    for label in ("DIM_88_LEFT_END", "DIM_7645_BETWEEN_VERTICALS",
                  "DIM_105_LEFT_JOINT"):
        findings = _by_label(register, label)
        assert len(findings) == 1, label
        finding = findings[0]
        assert finding.classification == geometry.CLASSIFICATION_INFERRED
        assert finding.related_entity_ids
        assert finding.evidence
        assert any("not established" in note for note in finding.notes), finding.notes
        assert finding.review_status == geometry.REVIEW_PENDING
    # The 100 finding is deliberately human-review, not an inferred pass.
    finding = _by_label(register, "DIM_100_RIGHT_JOINT_DISCREPANCY")[0]
    assert finding.classification == geometry.CLASSIFICATION_HUMAN
    assert finding.review_status == geometry.REVIEW_PENDING


def test_weld_and_section_annotations_remain_uninterpreted(register):
    weld_labels = {"WELD_TEXT_WELD_FLANGES", "WELD_TEXT_WELD_TO_FLGS",
                   "WELD_TEXT_WELD_BOTH_SIDES"}
    findings = [entity for entity in register.entities
                if entity.entity_type == "WELD_ANNOTATION_ASSOCIATION"]
    assert {finding.label for finding in findings} == weld_labels
    for finding in findings:
        assert finding.classification == geometry.CLASSIFICATION_INFERRED
        assert any("no weld requirement" in note for note in finding.notes)
    sections = [entity for entity in register.entities
                if entity.entity_type == "SECTION_ASSOCIATION"]
    assert len(sections) == 2
    for finding in sections:
        assert finding.classification == geometry.CLASSIFICATION_HUMAN
        assert any("NOT admitted" in note or "not admitted" in note.lower()
                   for note in finding.notes)


# ======================================================================================
# 6. Unresolved matters.
# ======================================================================================
def test_hole_diameter_conflict_is_preserved(register):
    issue = _by_label(register, "HOLE_DIAMETER_22_VS_14")
    assert len(issue) == 1
    issue = issue[0]
    assert issue.classification == geometry.CLASSIFICATION_HUMAN
    assert "22 mm" in issue.evidence and "14 mm" in issue.evidence
    assert any("no diameter" in note for note in issue.notes)
    hole_candidates = _by_candidate(register, "HOLE_OR_BOLT_MARK_CANDIDATE")
    assert hole_candidates
    for candidate in hole_candidates:
        assert candidate.entity_type == "HOLE_OR_BOLT_MARK_CANDIDATE"
        assert candidate.confidence == geometry.CONFIDENCE_LOW
        mapping = candidate.as_mapping()
        assert "diameter_mm" not in mapping
        assert "diameter_mm" not in (candidate.label or "")
        assert any("no hole diameter assigned" in note for note in candidate.notes)
        assert candidate.review_status == geometry.REVIEW_PENDING


def test_105_left_100_right_discrepancy_is_preserved(register):
    issue = _by_label(register, "DIMENSION_105_100_ASSOCIATION")
    assert len(issue) == 1
    issue = issue[0]
    assert issue.classification == geometry.CLASSIFICATION_HUMAN
    assert geometry.FROZEN_100_ASSOCIATION in issue.evidence
    assert "100 text display origin" in issue.evidence
    text_105 = _by_label(register, "TEXT_105_LEFT_JOINT")[0]
    text_100 = _by_label(register, "TEXT_100_RIGHT_JOINT")[0]
    assert geometry._entity_display_origin(text_105)[0] < 100.0
    assert geometry._entity_display_origin(text_100)[0] > 500.0
    assert "left joint" in geometry.FROZEN_100_ASSOCIATION
    # The frozen specification itself is untouched.
    from app.cad_engine import a007_reproduction_spec as spec_module
    assert spec_module.A007_REPRODUCTION_SPEC.fingerprint == SPEC_FINGERPRINT


def test_open_outlines_and_weld_interpretation_are_not_closed(register):
    plate_issue = _by_label(register, "PLATE_PROFILE_COMPLETENESS")[0]
    assert any("open" in note for note in plate_issue.notes)
    weld_issue = _by_label(register, "WELD_INTERPRETATION")[0]
    assert any("no weld size" in note for note in weld_issue.notes)
    detail_issue = _by_label(register, "DETAIL_CIRCLE_REFERENCE")[0]
    assert any("no detail drawing" in note for note in detail_issue.notes)


# ======================================================================================
# 7. No automatic acceptance, no geometry generation, no readiness claim.
# ======================================================================================
def test_no_entity_is_accepted_automatically(register):
    assert register.all_pending is True
    assert register.review_status_counts == {
        geometry.REVIEW_PENDING: len(register.entities),
        geometry.REVIEW_ACCEPT: 0,
        geometry.REVIEW_REJECT: 0,
        geometry.REVIEW_UNCERTAIN: 0,
    }
    mapping = register.as_mapping()
    assert set(mapping["review_template"].values()) == {geometry.REVIEW_PENDING}
    assert len(mapping["review_template"]) == len(register.entities)


def test_no_geometry_generation_or_readiness_dependency():
    source = Path(geometry.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    for forbidden in ("cadquery", "app.drawing_generator", "app.cad_engine.sections",
                      "app.cad_engine.plate_outline", "app.cad_engine.hole_layout"):
        assert not any(name.startswith(forbidden) for name in imported), forbidden
    assert "engineering_approved" not in source
    assert "fabrication_ready" not in source


def test_review_package_starts_pending_and_never_draws(tmp_path, register):
    output = geometry.write_review_package(
        register, tmp_path / "review", source_pdf=SOURCE)
    assert (output / "index.html").exists()
    assert (output / "geometry_register.json").exists()
    assert (output / "decisions.template.json").exists()
    assert (output / "README.txt").exists()
    assert not any(path.suffix.lower() == ".pdf" for path in output.iterdir())

    decisions = json.loads((output / "decisions.template.json").read_text())
    assert decisions["source_pdf_sha256"] == geometry.SOURCE_PDF_SHA256
    assert decisions["decisions"]
    assert set(decisions["decisions"].values()) == {geometry.REVIEW_PENDING}
    assert len(decisions["decisions"]) == len(register.entities)
    assert "ACCEPT" not in set(decisions["decisions"].values())

    html = (output / "index.html").read_text()
    for entity in register.entities:
        assert entity.entity_id in html
    for control in ("ACCEPT", "REJECT", "UNCERTAIN", "Download decisions.json",
                    "Nothing is accepted automatically"):
        assert control in html
    assert "decisions.json" in html

    if shutil.which("pdftoppm"):
        assert (output / "left_joint.png").exists()
        assert (output / "right_reference.png").exists()


def test_the_m111_verifier_and_generated_pdf_are_untouched(register):
    # The M1.11E verifier's frozen constants and the M1.11D digest are not changed by this
    # milestone; the source-geometry module never imports or writes them.
    assert a007_pdf_verification.FROZEN_SPEC_FINGERPRINT == SPEC_FINGERPRINT
    assert a007_pdf_verification.M1_11D_PDF_SHA256 == (
        "d189b3412161cd61121aae9769061f84725b4d7092f250b33af623b48938092f")
    source = Path(geometry.__file__).read_text()
    assert "a007_pdf_verification" not in source
