"""M37 — real multi-detail verification tests.

Reads the M37 registers produced from the admitted structural PDF, and independently re-runs
bubble discovery on page 12 from the original vector linework.  No fabrication-side source is
used.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from app.cad_engine.design_page_verification import (
    extract_svg_stroke_segments,
    sha256_file,
)
from app.cad_engine.detail_bubble_discovery import (
    BUBBLE_VERIFIED,
    discover_bubbles,
)

REPO = Path(__file__).resolve().parents[1]
M37 = REPO / "artifacts" / "a006-m37-production-package"
PDF = Path("/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
EXPECTED_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


def _require() -> None:
    if not M37.is_dir():
        pytest.skip("the M37 package has not been built")


def _read(relative: str):
    return json.loads((M37 / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registers():
    _require()
    return {
        "bubbles": _read("registers/m37-detail-bubble-register.json"),
        "coverage": _read("registers/m37-detail-coverage-register.json"),
        "features": _read("registers/m37-multi-detail-feature-register.json"),
        "queries": _read("registers/m37-engineering-query-register.json"),
        "unresolved": _read("registers/m37-unresolved-callout-register.json"),
    }


def test_source_identity():
    assert PDF.is_file()
    assert sha256_file(PDF) == EXPECTED_SHA


def test_page_twelve_bubble_discovery_from_vector_linework():
    if not PDF.is_file():
        pytest.skip("the admitted structural PDF is unavailable")
    work_root = REPO / ".m37-test-tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=work_root) as tmp:
            work_dir = Path(tmp)
            svg = work_dir / "page12.svg"
            subprocess.run(
                ["pdftocairo", "-svg", "-f", "12", "-l", "12",
                 str(PDF), str(svg)],
                check=True, capture_output=True, text=True)
            segments = extract_svg_stroke_segments(svg)
            ocr = json.loads(
                (REPO / "artifacts" / "a006-m34-production-package" /
                 "registers" / "structural-ocr-register.json").read_text())
            words = next(
                page["words"] for page in ocr["pages"]
                if int(page["page_number"]) == 12)
            bubbles = discover_bubbles(
                page_number=12, drawing_number="S401", revision="E",
                segments=segments, words=words)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    assert len(bubbles) >= 15
    numbers = {item.detail_number for item in bubbles}
    assert "24" in numbers
    assert "29" in numbers
    # The page OCR misses some small drawing numbers; targeted OCR in the
    # builder resolves them.  The register test below covers the verified refs.
    assert any(item.detail_number == "24" for item in bubbles)


def test_bubble_register_counts_and_pages(registers):
    register = registers["bubbles"]
    assert register["bubble_count"] == 60
    bubbles = register["bubbles"]
    assert sum(1 for item in bubbles if item["status"] == BUBBLE_VERIFIED) == 45
    assert {item["page_number"] for item in bubbles} == {9, 10, 11, 12, 13}
    references = {
        (item["detail_reference"], item["page_number"])
        for item in bubbles if item["detail_reference"]}
    assert ("41/S101", 13) in references
    assert ("24/S101", 12) in references
    assert ("24/S101", 11) in references
    assert ("35/S102", 12) in references
    assert ("29/S101", 12) in references
    assert not any(ref == "25/S101" for ref, _ in references)


def test_coverage_is_explicit_for_all_42_entities(registers):
    coverage = registers["coverage"]
    assert coverage["entity_count"] == 42
    assert coverage["component_count"] == 16
    assert coverage["connection_count"] == 26
    counts = coverage["coverage_status_counts"]
    assert counts["FEATURE_BOUND"] == 10
    assert counts["DETAIL_VERIFIED_NO_FEATURE"] == 24
    assert counts["DETAIL_NOT_LOCATED"] == 3
    assert counts["NO_DETAIL_REFERENCE"] == 3
    assert counts["OUTSIDE_SOURCE_SCOPE"] == 2
    rows = {item["entity_id"]: item for item in coverage["entities"]}
    assert rows["SS-PT-0013"]["coverage_status"] == "FEATURE_BOUND"
    assert rows["SS-PT-0014"]["coverage_status"] == "FEATURE_BOUND"
    assert rows["SS-CX-0024"]["coverage_status"] == (
        "DETAIL_VERIFIED_NO_FEATURE")
    assert rows["SS-PT-0003"]["coverage_status"] == "DETAIL_NOT_LOCATED"
    assert rows["SS-CX-0005"]["coverage_status"] == "DETAIL_NOT_LOCATED"
    assert rows["SS-CX-0025"]["coverage_status"] == "OUTSIDE_SOURCE_SCOPE"


def test_printed_plate_and_fastener_callouts_are_bound(registers):
    details = registers["features"]["details"]
    bound = {
        (item["entity_id"], item["field"]): item["value"]
        for detail in details for item in detail["bound_features"]}
    assert bound[("SS-PT-0001", "outline_length_mm")] == 180
    assert bound[("SS-PT-0001", "outline_width_mm")] == 70
    assert bound[("SS-PT-0001", "outline_thickness_mm")] == 8
    assert bound[("SS-PT-0005", "outline_width_mm")] == 250
    assert bound[("SS-PT-0005", "outline_thickness_mm")] == 10
    assert bound[("SS-PT-0005", "bolt_quantity")] == 4
    assert bound[("SS-PT-0005", "bolt_size")] == "M20"
    assert bound[("SS-PT-0005", "bolt_grade")] == "8.8/S"
    assert bound[("SS-PT-0008", "outline_thickness_mm")] == 10
    assert bound[("SS-PT-0008", "bolt_quantity")] == 2
    assert bound[("SS-PT-0008", "bolt_size")] == "M12"
    assert bound[("SS-PT-0008", "bolt_type")] == "CHEMSET"
    assert bound[("SS-PT-0016", "outline_length_mm")] == 250
    assert bound[("SS-PT-0016", "outline_width_mm")] == 240
    assert bound[("SS-PT-0016", "outline_thickness_mm")] == 10
    assert bound[("SS-CX-0018", "bolt_quantity")] == 2
    assert bound[("SS-CX-0018", "bolt_size")] == "M12"


def test_detail_35_binds_the_six_mm_weld_to_ss_pt_0011(registers):
    detail = next(
        item for item in registers["features"]["details"]
        if item["detail_reference"] == "35/S102"
        and item["bubble"] and item["bubble"]["page_number"] == 12)
    fields = {
        (item["entity_id"], item["field"]): item["value"]
        for item in detail["bound_features"]}
    assert fields[("SS-PT-0011", "weld_type")] == "fillet"
    assert fields[("SS-PT-0011", "weld_size")] == 6
    assert fields[("SS-PT-0011", "weld_extent")] == "all round"
    assert fields[("SS-PT-0011", "bolt_quantity")] == 2
    assert fields[("SS-PT-0011", "bolt_size")] == "M12"
    assert fields[("SS-PT-0011", "bolt_type")] == "COACH SCREWS"
    assert not any(
        entity_id == "SS-PT-0013" and field.startswith("weld")
        for entity_id, field in fields)


def test_cross_detail_citation_conflict_for_ss_pt_0003(registers):
    queries = registers["queries"]["queries"]
    conflict = next(
        item for item in queries
        if item["entity_id"] == "SS-PT-0003"
        and item["field"] == "detail_association"
        and item["category"] == "CONFLICT")
    assert conflict["detail_reference"] == "29/S101"
    assert conflict["conflict_id"] == "M37-CROSS-DETAIL-29/S101"
    assert conflict["blocks_fabrication"] is True
    # The cited detail 25/S101 still has no bubble.
    assert any(
        item["entity_id"] == "SS-PT-0003"
        and item["category"] == "DETAIL_NOT_LOCATED"
        for item in queries)


def test_existing_conflicts_are_preserved(registers):
    queries = registers["queries"]["queries"]
    conflicts = {
        item["conflict_id"] for item in queries
        if item["category"] == "CONFLICT"}
    assert "M30B-SS-PT-0014-ANCHOR-GRADE" in conflicts
    assert "M36-SS-PT-0013-WELD-MISATTRIBUTION" in conflicts
    anchor = next(
        item for item in queries
        if item["entity_id"] == "SS-PT-0014"
        and item["field"] == "bolt_grade")
    assert anchor["status"] == "CONFLICTED"


def test_no_hole_diameter_is_established_or_invented(registers):
    details = registers["features"]["details"]
    for detail in details:
        for feature in detail["bound_features"]:
            assert "diameter" not in feature["field"]
    queries = registers["queries"]["queries"]
    diameter_queries = [
        item for item in queries if "diameter" in item["field"]]
    assert diameter_queries
    for item in diameter_queries:
        assert item["status"] in ("NOT_ESTABLISHED", "UNRESOLVED", "CONFLICTED")
        assert item["blocks_fabrication"] is True


def test_m36_priority_fields_are_not_reopened(registers):
    queries = registers["queries"]["queries"]
    verified = {
        ("SS-PT-0014", "outline_length_mm"),
        ("SS-PT-0014", "outline_width_mm"),
        ("SS-PT-0014", "hole_001_centre_mm"),
        ("SS-PT-0013", "outline_thickness_mm"),
    }
    remaining = {(item["entity_id"], item["field"]) for item in queries}
    assert not (verified & remaining)


def test_engineering_query_register_is_complete_and_traceable(registers):
    register = registers["queries"]
    assert register["count"] == 437
    categories = register["category_counts"]
    assert categories["ABSENT_FROM_DETAIL"] == 347
    assert categories["CONFLICT"] == 4
    assert categories["DETAIL_NOT_LOCATED"] == 31
    assert categories["NO_DETAIL_REFERENCE"] == 43
    assert categories["OUTSIDE_SOURCE_SCOPE"] == 12
    keys = set()
    for item in register["queries"]:
        key = (item["entity_type"], item["entity_id"], item["field"])
        assert key not in keys
        keys.add(key)
        assert item["required_decision"]
        assert item["reason"]
        assert item["blocks_fabrication"] is True
        assert item["category"] in (
            "ABSENT_FROM_DETAIL", "CONFLICT", "DETAIL_NOT_LOCATED",
            "NO_DETAIL_REFERENCE", "OUTSIDE_SOURCE_SCOPE", "AMBIGUOUS")
