"""M1.24 — structural spatial model tests.

Offline synthetic tests for the representation and reconciliation rules, plus
integration checks against the /tmp/m1_24 package when it is present.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine import structural_spatial_model as sms
from app.cad_engine import structural_spatial_model_verifier as verifier
from app.cad_engine import raster_line_detection as rld

LIVE = Path("/tmp/m1_24")
LIVE_MODEL = LIVE / "structural_spatial_model.json"
LIVE_COMPARISON = LIVE / "a007_spatial_comparison.json"
LIVE_READY = LIVE_MODEL.exists() and LIVE_COMPARISON.exists()


def _label(text, x=0.45, y=0.45, w=0.012, h=0.01, rotation=0):
    return {
        "text": text,
        "observation_id": "p04-test-0001",
        "source_file": "test.ocr.json",
        "source_sha256": "0" * 64,
        "confidence": 1.0,
        "rotation_deg": rotation,
        "bbox_normalized_top_origin": {
            "x": x, "y": y, "w": w, "h": h},
        "bbox_px": [x * 1000, y * 1000, (x + w) * 1000, (y + h) * 1000],
    }


def _candidate(p0, p1, score=0.8, theta=0.0):
    return {
        "p0_px": p0,
        "p1_px": p1,
        "theta_deg": theta,
        "length_px": ((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5,
        "density": 2.0,
        "votes": 100,
        "score": score,
        "label_distance_px": 5.0,
        "proximity_score": 0.9,
        "length_score": 0.8,
        "density_score": 0.7,
        "orientation_score": 0.9,
        "grid_penalty": 0.0,
        "hatch_penalty": 0.0,
        "parallel_neighbours": 0,
        "clipped_by_window": False,
        "window_px": [300, 300, 700, 700],
    }


def _occurrence(occurrence_id, mark, sheet, page, p0, p1, grid=None):
    grid = grid or {
        "vertical": {"span": ["H", "J"], "nearest": "H",
                     "complete": True, "basis": "TEST"},
        "horizontal": {"span": ["1", "2"], "nearest": "1",
                       "complete": True, "basis": "TEST"},
        "complete": True,
        "basis": "BOTH_AXES_LABELLED",
    }
    return sms.build_member_occurrence(
        occurrence_id=occurrence_id,
        mark=mark,
        section={"value": "200PFC", "family": "PFC",
                 "nominal_depth_mm": 200, "status": "OBSERVED"},
        sheet=sheet,
        revision="F",
        page=page,
        label_observation=_label(mark),
        geometry_candidates=[_candidate(p0, p1)],
        vertical_grid_lines=[
            {"label": "H", "position": 0.2},
            {"label": "J", "position": 0.6},
        ],
        horizontal_grid_lines=[
            {"label": "1", "position": 0.2},
            {"label": "2", "position": 0.6},
        ],
        detail_callouts=[],
        page_width=1000,
        page_height=1000,
        source_image={"file": "page-04.png", "sha256": "0" * 64,
                      "width_px": 1000, "height_px": 1000},
    )


def test_mark_resolution_exact_and_variant():
    marks = {"B7", "B14", "R1", "C2"}
    assert sms.resolve_member_mark("B7", marks)["status"] == "EXACT_M1_23_MARK"
    variant = sms.resolve_member_mark("R14", marks)
    assert variant["status"] == "OCR_VARIANT"
    assert variant["value"] is None
    assert sms.resolve_member_mark("Z99", marks)["status"] == "NOT_A_M1_23_MARK"


def test_grid_label_sequence_inference_between_anchors():
    peaks = [
        {"index": 0, "position": 0.10, "score": 100},
        {"index": 1, "position": 0.20, "score": 90},
        {"index": 2, "position": 0.30, "score": 80},
        {"index": 3, "position": 0.40, "score": 70},
    ]
    direct = [
        {"label": "A", "position": 0.10},
        {"label": "D", "position": 0.40},
    ]
    lines = sms.infer_grid_labels(
        peaks, direct, sms.GRID_LETTER_SEQUENCE, axis="VERTICAL")
    assert [line["label"] for line in lines] == ["A", "B", "C", "D"]
    assert lines[0]["label_status"] == "DIRECT_OCR"
    assert lines[1]["label_status"] == "SEQUENCE_INFERRED"
    assert len(lines[1]["label_evidence"]) == 3


def test_unmatched_grid_peak_stays_unresolved():
    peaks = [{"index": 0, "position": 0.1, "score": 100},
             {"index": 1, "position": 0.5, "score": 90}]
    direct = [{"label": "A", "position": 0.1}]
    lines = sms.infer_grid_labels(
        peaks, direct, sms.GRID_LETTER_SEQUENCE, axis="VERTICAL")
    assert lines[1]["label"] is None
    assert lines[1]["label_status"] == "UNRESOLVED"


def test_grid_reference_requires_both_axes():
    vertical = [{"label": "H", "position": 0.2},
                {"label": "J", "position": 0.6}]
    horizontal = [{"label": "1", "position": 0.2},
                  {"label": "2", "position": 0.6}]
    complete = sms.grid_reference_for_point(0.3, 0.3, vertical, horizontal)
    assert complete["complete"] is True
    assert complete["vertical"]["span"] == ["H", "J"]
    partial = sms.grid_reference_for_point(
        0.3, 0.3, vertical, [{"label": "1", "position": 0.2}])
    assert partial["complete"] is False


def test_occurrence_geometry_is_candidate_and_not_physical():
    occurrence = _occurrence(
        "S101-B7-01", "B7", "S101", 4, [400, 500], [600, 500])
    assert occurrence["geometry"]["status"] == "CANDIDATE"
    selected = occurrence["geometry"]["selected"]
    assert selected["physical_interpretation"] == "NONE"
    assert selected["not_physical_member_end"] is True
    assert occurrence["physical_dimensions"] is False
    assert occurrence["confidence"] in ("HIGH", "MODERATE")


def test_intersection_is_geometric_only_and_never_a_connection():
    horizontal = _occurrence(
        "S101-B7-01", "B7", "S101", 4, [400, 500], [600, 500])
    vertical = _occurrence(
        "S101-C2-01", "C2", "S101", 4, [500, 400], [500, 600],
        grid={"vertical": {"span": ["H", "J"], "nearest": "H",
                           "complete": True, "basis": "TEST"},
              "horizontal": {"span": ["1", "2"], "nearest": "1",
                             "complete": True, "basis": "TEST"},
              "complete": True, "basis": "TEST"})
    intersections = sms.compute_intersections(
        [horizontal, vertical],
        detail_callouts_by_page={4: []},
        connection_texts_by_page={4: []})
    assert len(intersections) == 1
    assert intersections[0]["status"] == "GEOMETRIC_INTERSECTION_ONLY"
    assert intersections[0]["connection_established"] is False
    assert intersections[0]["point_normalized"] == [0.5, 0.5]


def test_reconciliation_does_not_establish_identity():
    left = _occurrence(
        "S101-B7-01", "B7", "S101", 4, [400, 500], [600, 500])
    right = _occurrence(
        "S102-B7-01", "B7", "S102", 5, [400, 500], [600, 500])
    reconciled = sms.reconcile_occurrences([left, right])
    item = next(row for row in reconciled if row["mark"] == "B7")
    assert item["status"] == "SAME_MARK_SAME_GRID_COLUMN_CANDIDATE"
    assert item["identity_established"] is False
    assert item["inference"] == "CANDIDATE_ONLY"


def test_a007_section_family_only_is_not_an_association():
    occurrence = _occurrence(
        "S101-B7-01", "B7", "S101", 4, [400, 500], [600, 500])
    model = {
        "schema": sms.SCHEMA,
        "version": sms.VERSION,
        "member_occurrences": [occurrence],
        "fingerprint": "0" * 64,
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    comparison = sms.compare_a007_to_spatial(model, {
        "targets": [{
            "target_id": "CMP-0001", "target_type": "MEMBER",
            "mark": "006X", "designation": "200X75PFC",
            "grade": "300+", "length_mm": 7821, "quantity": 1,
            "drawing_reference": "A007"}],
        "provenance": {},
    })
    target = comparison["targets"][0]
    assert target["status"] == "SECTION_FAMILY_ONLY"
    assert target["explicit_evidence"] == []
    assert comparison["summary"]["associated_count"] == 0
    assert comparison["summary"]["overall_status"] == (
        "NO_COMPONENT_ASSOCIATION_ESTABLISHED")


def _minimal_model():
    occurrence = _occurrence(
        "S101-B7-01", "B7", "S101", 4, [400, 500], [600, 500])
    model = {
        "schema": sms.SCHEMA,
        "version": sms.VERSION,
        "coordinate_system": sms.COORDINATE_SYSTEM,
        "source": {"sha256": verifier.EXPECTED_SOURCE_SHA256},
        "pages": [{"sheet": "S101", "revision": "F", "page": 4,
                   "image": {"file": "page-04.png",
                             "sha256": "0" * 64}}],
        "member_occurrences": [occurrence],
        "grid_lines": [{"grid_line_id": "S101-V01", "axis": "VERTICAL",
                        "label": "H", "label_status": "DIRECT_OCR",
                        "position": 0.2}],
        "grid_intersections": [],
        "member_intersections": [],
        "accounting": {"member_occurrence_count": 1,
                       "intersection_count": 0},
        "engineering_approval": False,
        "fabrication_ready": False,
    }
    model["fingerprint"] = sms.spatial_fingerprint(model)
    return model


def test_verifier_rejects_physical_length():
    model = _minimal_model()
    model["member_occurrences"][0]["length_mm"] = 7821
    model["fingerprint"] = sms.spatial_fingerprint(model)
    report = verifier.verify_spatial_model(model)
    assert report["checks"]["no_physical_dimension_fields"]["passed"] is False


def test_verifier_rejects_established_connection():
    model = _minimal_model()
    model["member_intersections"] = [{
        "intersection_id": "X", "member_occurrence_ids": ["S101-B7-01"],
        "status": "GEOMETRIC_INTERSECTION_ONLY",
        "connection_established": True}]
    model["fingerprint"] = sms.spatial_fingerprint(model)
    report = verifier.verify_spatial_model(model)
    assert report["checks"]["no_unsupported_connections"]["passed"] is False


def test_line_extension_is_visible_extent_not_physical():
    import numpy as np
    mask = np.zeros((200, 200), dtype=bool)
    mask[100, 20:180] = True
    result = rld.extend_segment_along_line(
        mask, p0_px=[90, 100], p1_px=[110, 100], max_gap_px=2)
    assert result["endpoint_basis"] == "VISIBLE_LINEWORK_EXTENT"
    assert result["not_physical_member_end"] is True
    assert result["physical_interpretation"] == "NONE"


@pytest.mark.skipif(not LIVE_READY, reason="M1.24 package is not present")
def test_live_package_priority_members_and_no_connections():
    model = json.loads(LIVE_MODEL.read_text(encoding="utf-8"))
    comparison = json.loads(LIVE_COMPARISON.read_text(encoding="utf-8"))
    assert sms.validate_spatial_model(model) == []
    marks = {item["mark"] for item in model["priority_members"]}
    assert {"B7", "B6"} <= marks
    coverage = model.get("priority_member_coverage", {})
    assert coverage["C2"]["status"] == "NO_PLAN_OCCURRENCE_READ"
    assert model["accounting"]["connections_established"] == 0
    assert comparison["summary"]["associated_count"] == 0
    assert comparison["summary"]["overall_status"] == (
        "NO_COMPONENT_ASSOCIATION_ESTABLISHED")


@pytest.mark.skipif(not LIVE_READY, reason="M1.24 package is not present")
def test_live_package_passes_independent_verifier():
    model = json.loads(LIVE_MODEL.read_text(encoding="utf-8"))
    comparison = json.loads(LIVE_COMPARISON.read_text(encoding="utf-8"))
    schedule = json.loads(Path("/tmp/m1_23/sarsfield_member_schedule.json")
                          .read_text(encoding="utf-8"))
    report = verifier.verify_spatial_model(
        model,
        m1_23_schedule=schedule,
        source_path="/Users/chad/sarsfield-source/"
                    "38958_60 Sarsfield Structural drawings.pdf",
        m1_23_schedule_path="/tmp/m1_23/sarsfield_member_schedule.json",
        m1_23_schedule_sha256=__import__("hashlib").sha256(
            Path("/tmp/m1_23/sarsfield_member_schedule.json")
            .read_bytes()).hexdigest(),
        page_dir="/tmp/m1_24/pages300",
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]
    a007 = verifier.verify_a007_comparison(
        comparison, model,
        m1_21=json.loads(Path("/tmp/m1_21/a007_component_model.json")
                         .read_text(encoding="utf-8")),
        m1_20=json.loads(Path("/tmp/m1_20/a007_interpretation.json")
                         .read_text(encoding="utf-8")),
        m1_21_path="/tmp/m1_21/a007_component_model.json",
        m1_20_path="/tmp/m1_20/a007_interpretation.json",
    )
    assert a007["passed"], [
        name for name, check in a007["checks"].items()
        if not check["passed"]]


@pytest.mark.skipif(
    not (Path("/tmp/m1_20/a007_interpretation.json").exists()
         and Path("/tmp/m1_21/a007_component_model.json").exists()
         and Path("/tmp/m1_22/structural_evidence_register.json").exists()
         and Path("/tmp/m1_23/sarsfield_member_schedule.json").exists()),
    reason="frozen prior milestones are not available")
def test_prior_milestone_artifacts_unchanged():
    report = verifier.verify_prior_artifacts(
        m1_20_path="/tmp/m1_20/a007_interpretation.json",
        m1_21_path="/tmp/m1_21/a007_component_model.json",
        m1_22_register_path="/tmp/m1_22/structural_evidence_register.json",
        m1_23_schedule_path="/tmp/m1_23/sarsfield_member_schedule.json",
        m1_23_traceability_path="/tmp/m1_23/a007_traceability.json",
        structural_source_path="/Users/chad/sarsfield-source/"
                               "38958_60 Sarsfield Structural drawings.pdf",
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]
