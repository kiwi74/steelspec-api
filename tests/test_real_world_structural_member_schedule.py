"""M1.23 — structural member schedule extraction and traceability tests.

These tests are deliberately offline.  They use synthetic OCR readings for the
unit behaviour and, when the M1.23 output package is present under /tmp/m1_23,
the real Sarsfield extraction for the integration checks.  Nothing here talks
to Supabase, Storage, a model provider or a live service.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_member_schedule as sms
from app.cad_engine import structural_member_schedule_verifier as verifier

LIVE_PACKAGE = Path("/tmp/m1_23")
LIVE_SCHEDULE = LIVE_PACKAGE / "sarsfield_member_schedule.json"
LIVE_TRACEABILITY = LIVE_PACKAGE / "a007_traceability.json"
LIVE_REQUIRED = LIVE_SCHEDULE.exists() and LIVE_TRACEABILITY.exists()


_OBSERVATION_INDEX = itertools.count()


def _observation(page, scale, text, x, y, *, w=0.02, h=0.012,
                 confidence=1.0, index=None):
    return sms.Observation(
        page=page,
        scale=scale,
        text=text,
        confidence=confidence,
        bbox=sms.BBox(x, y, w, h),
        source_file=f"{scale}.ocr.json",
        source_sha256="0" * 64,
        index=(next(_OBSERVATION_INDEX) if index is None else index),
    )


def _synthetic_panel_observations(rows, *, page=4, sheet="S101",
                                  revision="F"):
    """Build a title anchor and one row per (mark, description) pair."""
    observations = [
        _observation(page, "100dpi", "BEAM SCHEDULE", 0.500, 0.400,
                     w=0.050, h=0.012, index=0),
        _observation(page, "100dpi", sheet, 0.920, 0.030,
                     w=0.030, h=0.012, index=1),
        _observation(page, "100dpi", revision, 0.967, 0.030,
                     w=0.009, h=0.012, index=2),
    ]
    index = 3
    for position, (mark, description) in enumerate(rows):
        y = 0.370 - position * 0.020
        if mark:
            observations.append(_observation(
                page, "100dpi", mark, 0.475, y, w=0.012, h=0.012,
                index=index))
            index += 1
        if description:
            observations.append(_observation(
                page, "300dpi", description, 0.495, y, w=0.100, h=0.008,
                index=index))
            index += 1
    return observations


def _panel(observations):
    panels = sms.detect_schedule_panels(4, "S101", observations)
    assert panels
    return next(panel for panel in panels if panel.kind == "BEAM")


def _payload(observations):
    return {"observations": [
        {"text": item.text, "confidence": item.confidence,
         "x": item.bbox.x, "y": item.bbox.y,
         "w": item.bbox.w, "h": item.bbox.h}
        for item in observations
    ]}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def test_mark_parsing_and_combined_ocr_tokens():
    assert sms.parse_member_mark("B7") == "B7"
    assert sms.parse_member_mark("c3") == "C3"
    assert sms.parse_member_mark("200PFC") is None
    assert sms.parse_member_mark("BG") is None
    assert sms.split_mark_prefix("B4 2/140x45 SG8") == ("B4", "2/140X45 SG8")
    assert sms.split_mark_prefix("200PFC") == (None, "200PFC")


def test_section_designations():
    def primary(text):
        return sms.select_section(text)

    assert primary("200PFC")["family"] == "PFC"
    assert primary("200PFC")["nominal_depth_mm"] == 200
    assert primary("250UB31")["family"] == "UB"
    assert primary("250UB31")["nominal_depth_mm"] == 250
    assert primary("89x6 SHS")["kind"] == "STEEL_HOLLOW_SECTION"
    assert primary("89x6 SHS")["thickness_mm"] == 6
    assert primary("200x100x5 RHJ")["family"] == "RHJ"
    assert primary("75X12FL")["kind"] == "STEEL_PLATE"
    assert primary("2/190x45 SG8")["kind"] == "TIMBER"
    assert primary("2/190x45 + 180x6 PL, M12 BOLTS")["kind"] == "MIXED"
    assert primary("400x190 BLOCK LINTEL")["kind"] == "CONCRETE_OR_MASONRY"
    assert primary("200X75PFC")["nominal_depth_mm"] == 200
    assert primary("200X75PFC")["nominal_width_mm"] == 75


def test_section_component_subset_is_not_a_conflict():
    richer = "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED"
    poorer = "180x6 PL"
    observations = [
        _observation(4, "100dpi", "BEAM SCHEDULE", 0.500, 0.400,
                     w=0.050, h=0.012),
        _observation(4, "100dpi", "B1", 0.475, 0.370),
        _observation(4, "100dpi", richer, 0.495, 0.370, w=0.100, h=0.008),
        _observation(4, "300dpi", poorer, 0.495, 0.370, w=0.040, h=0.008),
    ]
    panel = _panel(observations)
    rows = sms.reconstruct_panel_rows(
        panel, observations, page_image=None, page_width=None,
        page_height=None)
    assert len(rows) == 1
    row = rows[0]
    assert row["fields"]["description"]["status"] == "OBSERVED"
    assert row["fields"]["section"]["kind"] == "MIXED"
    assert row["status"] == "EXTRACTED"


# ---------------------------------------------------------------------------
# Row reconstruction
# ---------------------------------------------------------------------------

def test_two_scale_fusion_reads_mark_and_description():
    observations = _synthetic_panel_observations([
        ("B7", "200PFC"),
        ("B6", "250PFC"),
    ])
    panel = _panel(observations)
    rows = sms.reconstruct_panel_rows(
        panel, observations, page_image=None, page_width=None,
        page_height=None)
    assert [row["fields"]["member_mark"]["value"] for row in rows] == [
        "B7", "B6"]
    assert [row["fields"]["section"]["value"] for row in rows] == [
        "200PFC", "250PFC"]
    assert rows[0]["fields"]["length_mm"]["status"] == "NOT_PRESENT_IN_SCHEDULE"
    assert rows[0]["fields"]["quantity"]["status"] == "NOT_PRESENT_IN_SCHEDULE"
    assert rows[0]["fields"]["material_grade"]["status"] == (
        "NOT_PRESENT_IN_SCHEDULE")


def test_missing_mark_is_never_filled_in():
    observations = _synthetic_panel_observations([
        (None, "200PFC"),
    ])
    panel = _panel(observations)
    rows = sms.reconstruct_panel_rows(
        panel, observations, page_image=None, page_width=None,
        page_height=None)
    row = rows[0]
    assert row["fields"]["member_mark"]["value"] is None
    assert row["fields"]["member_mark"]["status"] == "NOT_OBSERVED"
    assert row["status"] == "PARTIAL"
    assert "member_mark" in row["unresolved_fields"]
    assert row["fields"]["length_mm"]["value"] is None


def test_conflicting_marks_are_flagged_not_resolved():
    observations = [
        _observation(4, "100dpi", "BEAM SCHEDULE", 0.500, 0.400,
                     w=0.050, h=0.012),
        _observation(4, "100dpi", "B7", 0.475, 0.370),
        _observation(4, "300dpi", "B6", 0.475, 0.370),
        _observation(4, "300dpi", "200PFC", 0.495, 0.370,
                     w=0.040, h=0.008),
    ]
    panel = _panel(observations)
    rows = sms.reconstruct_panel_rows(
        panel, observations, page_image=None, page_width=None,
        page_height=None)
    row = rows[0]
    assert row["fields"]["member_mark"]["value"] is None
    assert row["fields"]["member_mark"]["status"] == "CONFLICTED"
    assert set(row["fields"]["member_mark"]["observed_exact_marks"]) == {
        "B6", "B7"}
    assert row["status"] == "CONFLICTED"
    assert "MEMBER_MARK_CONFLICT" in row["review_flags"]


# ---------------------------------------------------------------------------
# Extraction / consolidation
# ---------------------------------------------------------------------------

def _synthetic_schedule():
    observations = _synthetic_panel_observations([
        ("B7", "200PFC"),
        ("B6", "250PFC"),
    ])
    payload = _payload(observations)
    pages = [{
        "page": 4,
        "manifest": {
            "sheet": "S101", "revision": "F",
            "title": "Main Level Floor & Foundation Plan",
            "page_image": "page-04.png",
            "page_image_sha256": "0" * 64,
        },
        "corpora": [{
            "scale": "100dpi",
            "source_file": "synthetic.ocr.json",
            "sha256": "0" * 64,
            "width": 3312,
            "height": 2339,
            "payload": payload,
        }],
    }]
    return sms.extract_member_schedule(
        pages,
        source={"schema": "steelspec-structural-source-manifest-1",
                "file": "synthetic.pdf", "sha256": "0" * 64,
                "page_count": 1})


def test_extract_and_validate_synthetic_schedule():
    schedule = _synthetic_schedule()
    assert sms.validate_schedule_structure(schedule) == []
    assert schedule["accounting"]["row_count"] == 2
    assert schedule["accounting"]["rows_with_length"] == 0
    assert schedule["accounting"]["rows_with_quantity"] == 0
    marks = [row["fields"]["member_mark"]["value"]
             for row in schedule["consolidated_rows"]]
    assert marks == ["B7", "B6"]


def test_unresolved_fields_never_name_a_populated_field():
    schedule = _synthetic_schedule()
    for row in schedule["rows"]:
        for name in row["unresolved_fields"]:
            assert row["fields"][name]["value"] is None
    for row in schedule["rows"]:
        for name in ("length_mm", "quantity", "material_grade",
                     "grid_location"):
            assert row["fields"][name]["value"] is None
            assert row["fields"][name]["status"] == (
                "NOT_PRESENT_IN_SCHEDULE")


def test_consolidated_marks_carry_evidence():
    schedule = _synthetic_schedule()
    for row in schedule["consolidated_rows"]:
        mark = row["fields"]["member_mark"]
        if mark["value"] is not None:
            assert mark["evidence"]
            assert mark["value"] in {
                item["value"] for item in mark["evidence"]}


def test_a007_corpus_search_keeps_hits_and_ignores_sheet_numbers():
    observations = {1: [
        _observation(1, "100dpi", "006X", 0.1, 0.1),
        _observation(1, "100dpi", "S105", 0.9, 0.03),
        _observation(1, "100dpi", "200PFC", 0.1, 0.2),
    ]}
    result = sms.search_a007_evidence(observations)
    assert result["hit_counts"]["006X"] == 1
    assert result["hit_counts"]["105"] == 0
    assert result["hit_counts"]["200PFC"] == 1


def test_consolidation_corroborates_without_inventing():
    schedule = _synthetic_schedule()
    # A second sheet repeats the schedule but OCR missed the first mark.
    observations = _synthetic_panel_observations([
        (None, "200PFC"),
        ("B6", "250PFC"),
    ], page=5, sheet="S102")
    payload = _payload(observations)
    pages = [{
        "page": 4,
        "manifest": {"sheet": "S101", "revision": "F",
                     "title": "Synthetic", "page_image": "page-04.png",
                     "page_image_sha256": "0" * 64},
        "corpora": [{
            "scale": "100dpi", "source_file": "a.json",
            "sha256": "0" * 64, "width": 1000, "height": 1000,
            "payload": _payload(_synthetic_panel_observations([
                ("B7", "200PFC"), ("B6", "250PFC")]))}],
    }, {
        "page": 5,
        "manifest": {"sheet": "S102", "revision": "F",
                     "title": "Synthetic", "page_image": "page-05.png",
                     "page_image_sha256": "0" * 64},
        "corpora": [{
            "scale": "100dpi", "source_file": "b.json",
            "sha256": "0" * 64, "width": 1000, "height": 1000,
            "payload": payload}],
    }]
    schedule = sms.extract_member_schedule(
        pages,
        source={"schema": "steelspec-structural-source-manifest-1",
                "file": "synthetic.pdf", "sha256": "0" * 64,
                "page_count": 2})
    consolidated = schedule["consolidated_rows"]
    assert len(consolidated) == 2
    b6 = next(row for row in consolidated
              if row["fields"]["member_mark"]["value"] == "B6")
    assert b6["fields"]["member_mark"]["cross_sheet_corroborated"] is True
    b7 = next(row for row in consolidated
              if row["fields"]["member_mark"]["value"] == "B7")
    assert b7["fields"]["member_mark"]["sheets_with_mark"] == ["S101"]


# ---------------------------------------------------------------------------
# Traceability rules
# ---------------------------------------------------------------------------

def _traceability_schedule(mark="B7", designation="200PFC",
                           family="PFC", depth=200):
    row = {
        "consolidated_row_id": "BEAM-R07",
        "panel_kind": "BEAM",
        "row_index": 7,
        "status": "EXTRACTED",
        "fields": {
            "member_mark": {"value": mark, "status": "OBSERVED"},
            "section": {"value": designation, "status": "OBSERVED",
                        "kind": "STEEL_OPEN_SECTION", "family": family,
                        "nominal_depth_mm": depth,
                        "nominal_width_mm": None, "thickness_mm": None},
            "drawing_references": {"value": ["S101"], "status": "OBSERVED"},
            "length_mm": {"value": None,
                          "status": "NOT_PRESENT_IN_SCHEDULE"},
            "quantity": {"value": None,
                         "status": "NOT_PRESENT_IN_SCHEDULE"},
            "material_grade": {"value": None,
                               "status": "NOT_PRESENT_IN_SCHEDULE"},
            "grid_location": {"value": None,
                              "status": "NOT_PRESENT_IN_SCHEDULE"},
        },
    }
    return {
        "schema": sms.SCHEMA,
        "version": sms.VERSION,
        "fingerprint": "0" * 64,
        "consolidated_rows": [row],
    }


def test_section_family_only_is_never_an_association():
    schedule = _traceability_schedule()
    a007 = {"targets": [{
        "target_id": "CMP-0001", "target_type": "MEMBER",
        "mark": "006X", "designation": "200X75PFC",
        "grade": "300+", "length_mm": 7821, "quantity": 1,
        "drawing_reference": "A007",
    }]}
    result = sms.compare_a007_to_structural(schedule, a007)
    target = result["targets"][0]
    assert target["status"] == "SECTION_FAMILY_ONLY"
    assert target["explicit_evidence"] == []
    assert target["structural_candidates"][0]["mark"] == "B7"
    assert result["summary"]["associated_count"] == 0
    assert result["summary"]["overall_status"] == (
        "NO_COMPONENT_ASSOCIATION_ESTABLISHED")


def test_verifier_rejects_a_mark_without_evidence():
    schedule = _synthetic_schedule()
    row = schedule["rows"][0]
    row["fields"]["member_mark"]["value"] = "Z99"
    row["fields"]["member_mark"]["observed"] = []
    schedule["fingerprint"] = sms.schedule_fingerprint(schedule)
    report = verifier.verify_schedule(schedule)
    check = report["checks"]["asserted_marks_are_observed"]
    assert check["passed"] is False
    assert check["detail"]


def test_verifier_rejects_manufactured_length():
    schedule = _synthetic_schedule()
    row = schedule["rows"][0]
    row["fields"]["length_mm"] = {"value": 7821, "status": "OBSERVED"}
    schedule["fingerprint"] = sms.schedule_fingerprint(schedule)
    report = verifier.verify_schedule(schedule)
    assert report["checks"][
        "no_manufactured_length_quantity_grade_grid"]["passed"] is False


# ---------------------------------------------------------------------------
# Live package integration (skipped when /tmp/m1_23 is not present)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not LIVE_REQUIRED,
                    reason="M1.23 output package is not present")
def test_live_priority_members_and_no_association():
    schedule = json.loads(LIVE_SCHEDULE.read_text(encoding="utf-8"))
    traceability = json.loads(LIVE_TRACEABILITY.read_text(encoding="utf-8"))
    assert sms.validate_schedule_structure(schedule) == []

    consolidated = schedule["consolidated_rows"]
    by_mark = {
        row["fields"]["member_mark"]["value"]: row
        for row in consolidated
        if row["fields"]["member_mark"]["value"]
    }
    assert by_mark["B7"]["fields"]["section"]["value"] == "200PFC"
    assert by_mark["C2"]["fields"]["section"]["value"] == "200PFC"
    assert by_mark["B6"]["fields"]["section"]["value"] == "250PFC"

    assert traceability["summary"]["associated_count"] == 0
    assert traceability["summary"]["overall_status"] == (
        "NO_COMPONENT_ASSOCIATION_ESTABLISHED")
    assert traceability["summary"]["section_family_only_count"] == 3
    for target in traceability["targets"]:
        assert target["status"] != "ASSOCIATED"
        if target["status"] == "SECTION_FAMILY_ONLY":
            assert target["explicit_evidence"] == []
            assert {candidate["mark"] for candidate in
                    target["structural_candidates"]} <= {"B7", "C2"}


@pytest.mark.skipif(not LIVE_SCHEDULE.exists(),
                    reason="M1.23 schedule output is not present")
def test_live_schedule_passes_independent_verifier():
    schedule = json.loads(LIVE_SCHEDULE.read_text(encoding="utf-8"))
    corpora = {"100dpi": [], "300dpi": [], "200dpi": []}
    sources = {
        "100dpi": Path("/tmp/m1_22/ocr_out"),
        "300dpi": Path("/tmp/m1_23/ocr300"),
        "200dpi": Path("/tmp/m1_23/ocr200"),
    }
    for label, directory in sources.items():
        for path in sorted(directory.glob("page-*.png.ocr.json")):
            page = int(path.name.split(".")[0].split("-")[1])
            corpora[label].append({
                "page": page,
                "payload": json.loads(path.read_text(encoding="utf-8")),
            })
    if not corpora["100dpi"]:
        pytest.skip("OCR corpus is not available")
    index = verifier.build_ocr_index(corpora)
    report = verifier.verify_schedule(
        schedule,
        ocr_index=index,
        source_path="/Users/chad/sarsfield-source/"
                    "38958_60 Sarsfield Structural drawings.pdf",
        prior_page_dir="/tmp/m1_22/pages",
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]


@pytest.mark.skipif(not LIVE_TRACEABILITY.exists(),
                    reason="M1.23 traceability output is not present")
def test_live_traceability_passes_independent_verifier():
    schedule = json.loads(LIVE_SCHEDULE.read_text(encoding="utf-8"))
    traceability = json.loads(LIVE_TRACEABILITY.read_text(encoding="utf-8"))
    m21_path = Path("/tmp/m1_21/a007_component_model.json")
    m20_path = Path("/tmp/m1_20/a007_interpretation.json")
    if not (m21_path.exists() and m20_path.exists()):
        pytest.skip("frozen A007 evidence is not available")
    report = verifier.verify_traceability(
        traceability,
        schedule,
        a007_component_model=json.loads(m21_path.read_text(encoding="utf-8")),
        a007_interpretation=json.loads(m20_path.read_text(encoding="utf-8")),
        a007_component_model_path=m21_path,
        a007_interpretation_path=m20_path,
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]


@pytest.mark.skipif(
    not (Path("/tmp/m1_21/a007_component_model.json").exists()
         and Path("/tmp/m1_20/a007_interpretation.json").exists()
         and Path("/tmp/m1_22/structural_evidence_register.json").exists()),
    reason="frozen M1 inputs are not available")
def test_prior_milestone_artifacts_unchanged():
    report = verifier.verify_prior_artifacts(
        m1_21_path="/tmp/m1_21/a007_component_model.json",
        m1_20_path="/tmp/m1_20/a007_interpretation.json",
        m1_22_register_path="/tmp/m1_22/structural_evidence_register.json",
        m1_22_source_manifest_path=(
            "/tmp/m1_22/structural_source_manifest.json"),
        structural_source_path=(
            "/Users/chad/sarsfield-source/"
            "38958_60 Sarsfield Structural drawings.pdf"),
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]
