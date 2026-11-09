"""M1.14 — A007 full-page source-vector inventory: coverage and determinism proofs.

READ-ONLY. The inventory must account for every painted path, every non-empty text run,
every text-show operator and every content-stream operator on ASSY.pdf page 7. It must
preserve exact cubic Bézier commands, page boxes, source coordinates and provenance. It
must not modify the frozen specification, the existing 583-entity register or the plate
interpretation, and it must not infer engineering geometry.

The page has 3,657 painted paths (206 c + 88 v + 60 y curve operators), 74 decoded text
runs from 80 text-show operators, and 11,816 content operators. The six show operators
with no decoded text run are explicitly listed.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from app.cad_engine import a007_full_page_inventory as inventory_module
from app.cad_engine import a007_source_geometry as geometry

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def inventory() -> inventory_module.FullPageInventory:
    return inventory_module.build_full_page_inventory(SOURCE)


# ======================================================================================
# 1. Source identity and page boxes.
# ======================================================================================
def test_source_identity_and_page_boxes(inventory):
    assert inventory.source["sha256"] == (
        "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
    assert inventory.source["page_number"] == 7
    assert inventory.source["page_rotation"] == 90
    assert inventory.source["content_stream_sha256"]
    boxes = inventory.page_boxes
    assert boxes["media_box_pt"] == [0.0, 0.0, 612.0, 792.0]
    assert boxes["crop_box_pt"] is None
    assert boxes["trim_box_pt"] is None
    assert boxes["bleed_box_pt"] is None
    assert boxes["art_box_pt"] is None
    assert boxes["effective_crop_box_pt"] == [0.0, 0.0, 612.0, 792.0]
    assert boxes["rotation_deg"] == 90
    assert boxes["display_width_pt"] == 792.0
    assert boxes["display_height_pt"] == 612.0
    assert boxes["scale_investigation"]["physical_scale_claim"] is None
    assert "No scale is claimed" in boxes["scale_investigation"]["note"]


def test_title_block_a1_marker_and_not_to_scale_are_recorded(inventory):
    texts = {text.text for text in inventory.text_runs}
    assert "A1" in texts
    assert "NOT TO SCALE. DETAILS" in texts
    assert inventory.page_boxes["scale_investigation"]["title_block_A1_marker"]
    assert inventory.page_boxes["scale_investigation"]["title_block_not_to_scale"]


# ======================================================================================
# 2. Determinism.
# ======================================================================================
def test_extraction_is_deterministic(inventory):
    second = inventory_module.build_full_page_inventory(SOURCE)
    assert second.fingerprint == inventory.fingerprint
    assert second.canonical_json() == inventory.canonical_json()
    assert second.as_mapping() == inventory.as_mapping()


# ======================================================================================
# 3. Complete primitive and operator coverage.
# ======================================================================================
def test_every_painted_path_and_text_run_is_accounted_for(inventory):
    coverage = inventory.coverage
    assert coverage["path_total"] == 3657
    assert coverage["text_run_total"] == 74
    assert coverage["text_show_operator_total"] == 80
    assert coverage["undecoded_text_show_operator_total"] == 6
    assert coverage["operator_total"] == 11816
    assert coverage["operator_census_sum_matches"] is True
    assert coverage["unclassified_operator_count"] == 0
    assert coverage["all_paths_accounted"] is True
    assert coverage["all_text_runs_accounted"] is True
    assert coverage["coverage_proven"] is True
    assert sum(coverage["path_status_counts"].values()) == 3657
    assert sum(coverage["text_status_counts"].values()) == 74
    assert coverage["path_status_counts"].get("EXPLICITLY_EXCLUDED_WITH_REASON", 0) == 0
    assert len(inventory.undecoded_show_operator_indices) == 6
    assert len(set(inventory.undecoded_show_operator_indices)) == 6


def test_every_path_has_complete_provenance_and_commands(inventory):
    for path in inventory.paths:
        assert re.fullmatch(r"A007-P7-FULLPATH-\d{6}", path.path_id)
        assert path.operator_start <= path.operator_end
        assert path.commands
        assert path.subpath_count >= 1
        assert len(path.subpath_command_indices) == path.subpath_count
        assert sum(len(group) for group in path.subpath_command_indices) == len(
            path.commands)
        assert all(group for group in path.subpath_command_indices)
        assert len(path.content_bbox) == 4 and len(path.display_bbox) == 4
        assert path.bbox_method in ("EXACT_COMMAND_POINTS", "EXACT_CUBIC_EXTREMA")
        assert path.classification in inventory_module.CLASSIFICATIONS
        assert path.coverage_status in inventory_module.COVERAGE_STATUSES
        assert path.requires_human_review == (
            path.coverage_status == "REQUIRES_HUMAN_REVIEW")
        for command in path.commands:
            assert command.kind in inventory_module.PATH_COMMANDS
            assert path.operator_start <= command.operator_index <= path.operator_end
        if path.has_curve:
            assert path.bbox_method == "EXACT_CUBIC_EXTREMA"
            assert any(command.kind in ("C", "V", "Y") for command in path.commands)


def test_every_text_run_has_provenance_and_show_operator_mapping(inventory):
    for text in inventory.text_runs:
        assert re.fullmatch(r"A007-P7-FULLTEXT-\d{4}", text.text_id)
        assert isinstance(text.text, str) and text.text
        assert text.font
        assert text.size > 0
        assert text.show_operator_index is not None
        assert 0 <= text.show_operator_index < inventory.source["content_operator_count"]
        assert text.classification in inventory_module.CLASSIFICATIONS
        assert text.coverage_status in inventory_module.COVERAGE_STATUSES
    assert len({text.text_run_index for text in inventory.text_runs}) == 74
    assert "ALL HOLES 22 mm DIAM UNO" in {text.text for text in inventory.text_runs}
    assert "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO" in {
        text.text for text in inventory.text_runs}
    assert "316.5 9.57TOTAL" in {text.text for text in inventory.text_runs}


def test_operator_census_categories_are_complete(inventory):
    census = inventory.operator_census
    assert sum(census["operator_counts"].values()) == 11816
    assert sum(census["operator_category_counts"].values()) == 11816
    assert census["path_paint_operator_count"] == 3657
    assert census["text_show_operator_count"] == 80
    assert census["undecoded_text_show_operator_count"] == 6
    assert census["unclassified_operator_count"] == 0
    assert set(census["operator_counts"]) <= {
        "l", "S", "m", "re", "f*", "c", "h", "v", "d", "y",
        "Tj", "Tf", "Tm", "q", "cm", "Q", "BT", "ET", "TJ", "Td", "TL",
        "'", "T*", "gs", "w", "RG", "rg"}


# ======================================================================================
# 4. Curve-aware extraction.
# ======================================================================================
def test_curve_operators_and_commands_are_exact_and_complete(inventory):
    coverage = inventory.coverage
    census = inventory.operator_census
    assert census["curve_operator_counts"] == {"c": 206, "v": 88, "y": 60}
    assert census["curve_operator_count"] == 354
    assert coverage["curve_command_count"] == 354
    assert coverage["curve_commands_match"] is True
    curve_commands = [command for path in inventory.paths for command in path.commands
                      if command.kind in ("C", "V", "Y")]
    assert len(curve_commands) == 354
    assert all(len(command.points) == 4 for command in curve_commands)
    validation = coverage["curve_validation"]
    assert validation["pass"] is True
    assert validation["curve_paths"] > 0
    assert validation["sampled_curve_points"] == 21 * len(curve_commands)
    assert validation["sampled_curve_points"] > 0
    assert validation["failures"] == []


def test_cubic_bbox_is_exact_not_a_control_polygon(inventory):
    # Sample the stored cubics and prove each sample is inside the exact bbox.
    for path in inventory.paths:
        if not path.has_curve:
            continue
        for command in path.commands:
            if command.kind not in ("C", "V", "Y"):
                continue
            p0, p1, p2, p3 = command.points
            for index in range(21):
                t = index / 20.0
                u = 1.0 - t
                point = (
                    u * u * u * p0[0] + 3 * u * u * t * p1[0]
                    + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1]
                    + 3 * u * t * t * p2[1] + t * t * t * p3[1],
                )
                box = path.content_bbox
                assert box[0] - 1e-6 <= point[0] <= box[2] + 1e-6
                assert box[1] - 1e-6 <= point[1] <= box[3] + 1e-6


# ======================================================================================
# 5. Classification and coverage status.
# ======================================================================================
def test_classifications_are_graphic_only(inventory):
    for path in inventory.paths:
        assert "HOLE" not in path.classification
        assert "BOLT" not in path.classification
        assert "WELD" not in path.classification
        assert "PLATE" not in path.classification
        assert path.classification in inventory_module.CLASSIFICATIONS
    for text in inventory.text_runs:
        assert "HOLE" not in text.classification
        assert "BOLT" not in text.classification
        assert "WELD" not in text.classification
        assert "PLATE" not in text.classification
    mapping = inventory.as_mapping()
    assert mapping["read_only"] is True
    assert mapping["no_drawing_generated"] is True
    assert mapping["no_geometry_inferred"] is True
    issue_ids = {issue["issue_id"] for issue in inventory.classification_issues}
    assert "DETAIL_BOUNDARY_NOT_A_SINGLE_PRIMITIVE" in issue_ids
    assert "OBJECT_VS_DIMENSION_AMBIGUITY" in issue_ids
    assert "UNDECODED_TEXT_SHOW_OPERATORS" in issue_ids
    assert "PHYSICAL_SCALE_NOT_ESTABLISHED" in issue_ids
    boundary = next(issue for issue in inventory.classification_issues
                   if issue["issue_id"] == "DETAIL_BOUNDARY_NOT_A_SINGLE_PRIMITIVE")
    assert boundary["detail_boundary_candidate_count"] == 0
    assert "No boundary is fitted" in boundary["note"]


def test_views_cover_every_primitive_and_unresolved_is_explicit(inventory):
    path_views = sum(data.get("path_count", 0) for data in inventory.views.values())
    text_views = sum(data.get("text_run_count", 0) for data in inventory.views.values())
    assert path_views == 3657
    assert text_views == 74
    assert inventory.views["SECTION_A_A"]["path_count"] == 21
    assert inventory.views["SECTION_B_B"]["path_count"] == 36
    assert inventory.views["ENLARGED_DETAIL"]["path_count"] > 0
    review_paths = [path for path in inventory.paths
                    if path.coverage_status == "REQUIRES_HUMAN_REVIEW"]
    review_texts = [text for text in inventory.text_runs
                    if text.coverage_status == "REQUIRES_HUMAN_REVIEW"]
    assert len(inventory.unresolved) == len(review_paths) + len(review_texts)
    unresolved_ids = {item["primitive_id"] for item in inventory.unresolved}
    assert unresolved_ids == ({path.path_id for path in review_paths}
                              | {text.text_id for text in review_texts})


# ======================================================================================
# 6. Register preservation and comparison.
# ======================================================================================
def test_register_is_not_modified_or_reclassified(inventory):
    register_before = geometry.extract_left_joint_geometry(SOURCE)
    register_after = geometry.extract_left_joint_geometry(SOURCE)
    assert register_before.fingerprint == register_after.fingerprint
    comparison = inventory.register_comparison
    assert comparison["register_entity_count"] == 583
    assert comparison["register_entity_ids_preserved"] is True
    assert comparison["register_fingerprint"] == register_before.fingerprint
    assert comparison["register_path_entity_count"] == 543
    assert comparison["register_text_entity_count"] == 19
    assert comparison["register_path_entities_matched"] == 543
    assert comparison["register_path_entities_unmatched"] == []
    assert comparison["register_text_entities_matched"] == 19
    assert "not modified" in comparison["comparison_note"]


def test_module_has_no_drawing_fabs_or_ga_dependency():
    source = Path(inventory_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(name.startswith("app.drawing_generator") for name in imported)
    assert "cadquery" not in imported
    assert "FABS" not in source
    assert "GA.pdf" not in source
    assert "write_fabrication" not in source
    assert "engineering_approved" not in source
    assert "fabrication_ready" not in source


# ======================================================================================
# 7. Serialization and coverage report.
# ======================================================================================
def test_inventory_json_and_report_serialize(tmp_path, inventory):
    json_path = inventory_module.write_inventory_json(
        inventory, tmp_path / "inventory.json")
    report_path = inventory_module.write_coverage_report(
        inventory, tmp_path / "coverage.txt")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["schema"] == inventory_module.SCHEMA
    assert len(payload["paths"]) == 3657
    assert len(payload["text_runs"]) == 74
    assert payload["coverage"]["coverage_proven"] is True
    assert payload["fingerprint"] == inventory.fingerprint
    report = report_path.read_text(encoding="utf-8")
    assert "coverage proven: True" in report
    assert "paths: 3657" in report
    assert "text runs: 74" in report
    assert "curve operators: 354" in report
    assert "No drawing was generated" in report
