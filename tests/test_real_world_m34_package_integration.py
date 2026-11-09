"""M34 — downstream package integration tests.

Verifies the M34 OCR/geometry registers, 14 member associations, hard-stop determination,
schedules, QA/unresolved records, readiness and rendered A3 sheets.  Also proves M30-M33
remain unchanged and that no member fabrication geometry is manufactured.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

REPO = Path(__file__).resolve().parents[1]
M30 = REPO / "artifacts" / "a006-m30-production-package"
M31 = REPO / "artifacts" / "a006-m31-production-package"
M32 = REPO / "artifacts" / "a006-m32-production-package"
M33 = REPO / "artifacts" / "a006-m33-production-package"
M34 = REPO / "artifacts" / "a006-m34-production-package"
MARKS = {
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1"}


def _require() -> None:
    if not M34.is_dir():
        pytest.skip("the M34 package has not been built")


def _read(relative: str):
    return json.loads((M34 / relative).read_text(encoding="utf-8"))


def _pdf_text(path: Path) -> str:
    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


@pytest.fixture(scope="module")
def manifest():
    _require()
    return _read("package-manifest.json")


@pytest.fixture(scope="module")
def associations():
    _require()
    return _read(
        "registers/member-structural-ocr-association-register.json")


@pytest.fixture(scope="module")
def review_register():
    _require()
    return _read("registers/member-structural-ocr-review-register.json")


def test_package_counts_and_hard_stop(manifest):
    counts = manifest["counts"]
    assert counts["m34_page_count"] == 13
    assert counts["m34_word_count"] == 12980
    assert counts["m34_average_confidence"] == 71.68
    assert counts["m34_segment_count"] == 6206
    assert counts["m34_witness_candidate_count"] == 1383
    assert counts["m34_unassociated_count"] == 4823
    assert counts["m34_leader_candidate_count"] == 0
    assert counts["m34_grid_bubble_count"] == 22
    assert counts["m34_detail_bubble_count"] == 8
    assert counts["m34_member_section_pair_count"] == 20
    assert counts["m34_member_association_records"] == 14
    assert counts["m34_member_sheets"] == 14
    assert counts["m34_hard_stop_triggered"] is True
    assert counts["m34_new_explicit_member_to_grid_statements"] == 0
    assert counts["m34_new_member_assigned_dimension_chains"] == 0
    assert counts["m34_new_member_lengths"] == 0
    assert counts["m34_new_start_end_positions"] == 0
    assert counts["m34_new_member_elevations"] == 0
    assert counts["m34_new_quantities"] == 0
    assert counts["member_drawing_pdfs"] == 0
    assert len(manifest["artifacts"]) == 216
    assert "m34_structural_ocr" in manifest


def test_ocr_register_pages_and_identities():
    register = _read("registers/structural-ocr-register.json")
    assert register["page_count"] == 13
    assert register["word_count"] == 12980
    assert register["average_confidence"] == 71.68
    pages = {item["page_number"]: item for item in register["pages"]}
    assert pages[4]["drawing_number"] == "S101"
    assert pages[4]["revision"] == "F"
    assert pages[5]["drawing_number"] == "S102"
    assert pages[6]["drawing_number"] == "S103"
    for page_number in (4, 5, 6):
        assert len(pages[page_number]["words"]) > 500
        assert pages[page_number]["average_confidence"] > 50
    assert pages[13]["drawing_number"] == "S402"
    assert pages[13]["revision"] == "B"


def test_annotation_register_and_member_section_pairs():
    register = _read("registers/structural-ocr-annotations.json")
    assert register["annotation_count"] > 0
    assert register["section_pair_count"] == 20
    assert register["section_pairs"]
    kinds = {item["kind"] for item in register["annotations"]}
    assert "MEMBER_MARK" in kinds
    assert "SECTION" in kinds
    assert "DETAIL_REFERENCE" in kinds
    assert "LEVEL" in kinds


def test_geometry_register_counts():
    register = _read("registers/structural-geometry-register.json")
    assert register["segment_count"] == 6206
    assert register["kind_counts"]["DIMENSION_LINE_CANDIDATE"] == 1383
    assert register["kind_counts"]["UNASSOCIATED_LINEWORK"] == 4823
    assert register["grid_bubble_count"] == 22
    assert register["detail_bubble_count"] == 8


def test_member_associations_retain_not_established_geometry(associations):
    assert associations["member_count"] == 14
    assert {item["source_mark"] for item in associations["members"]} == MARKS
    for item in associations["members"]:
        assert item["ocr_label_words"]
        assert item["explicit_m2g_count"] == 0
        assert item["member_chain_count"] == 0
        retained = item["retained_statuses"]
        assert retained["length_status"] == "NOT_ESTABLISHED"
        assert retained["start_position_status"] == "NOT_ESTABLISHED"
        assert retained["end_position_status"] == "NOT_ESTABLISHED"
        assert retained["fabrication_orientation_status"] == "NOT_ESTABLISHED"
        assert retained["quantity_status"] == "NOT_ESTABLISHED"
        for key in (
                "explicit_member_to_grid",
                "member_assigned_dimension_chain",
                "member_length",
                "start_end",
                "member_elevation",
                "quantity"):
            assert item["new_evidence"][key] is False


def test_member_schedule_and_registers_carry_m34():
    rows = _read("schedules/member_schedule.json")
    assert len(rows) == 14
    for row in rows:
        assert row.get("m32_spatial_association")
        assert row.get("m33_annotation_witness")
        assert row.get("m34_structural_ocr")
        m34 = row["m34_structural_ocr"]
        assert m34["retained_statuses"]["length_status"] == "NOT_ESTABLISHED"
        assert m34["retained_statuses"]["quantity_status"] == "NOT_ESTABLISHED"
    evidence = _read("registers/member-evidence-register.json")
    assert "m34_structural_ocr" in evidence
    eligibility = _read("registers/member-drawing-eligibility.json")
    assert "m34_structural_ocr" in eligibility
    for record in eligibility["records"]:
        assert record["drawing_eligibility"]["fabrication_supported"] is False
    completeness = _read("registers/whole-project-completeness-register.json")
    projection = completeness.get("m34_structural_ocr")
    assert projection
    assert projection["member_count"] == 14


def test_qa_and_unresolved_contain_m34_records():
    qa = _read("registers/project-qa-register.json")
    codes = {
        item.get("code") for item in qa["records"]
        if item.get("source_engine") == "M34"}
    assert codes == {
        "STRUCTURAL_OCR_EXTRACTION_RECORDED",
        "MEMBER_SPECIFIC_OCR_EVIDENCE_NOT_FOUND",
        "UNASSOCIATED_VECTOR_LINEWORK_RETAINED",
    }
    unresolved = _read("registers/unresolved-engineering-register.json")
    unresolved_codes = {
        item.get("code") for item in unresolved["records"]
        if item.get("source_engine") == "M34"}
    assert unresolved_codes == {"MEMBER_SPECIFIC_OCR_EVIDENCE_NOT_FOUND"}
    assert unresolved["count"] == len(unresolved["records"])


def test_readiness_keeps_four_gates_false_and_m34_hard_stop():
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert any(
        "M34 structural OCR hard stop" in blocker
        for blocker in readiness["blockers"])
    assert any(
        "no inference from proximity" in blocker
        for blocker in readiness["blockers"])


def test_14_m34_sheets_exist_and_have_banner(review_register):
    assert review_register["sheet_count"] == 14
    assert len(review_register["sheets"]) == 14
    for sheet in review_register["sheets"]:
        path = M34 / "drawing-production" / sheet["path"]
        assert path.is_file(), sheet["path"]
        text = _pdf_text(path)
        assert "NOT FOR FABRICATION" in text.upper()
        assert sheet["source_mark"] in text
        assert sheet["not_for_fabrication"] is True
    first = review_register["sheets"][0]
    first_text = _pdf_text(M34 / "drawing-production" / first["path"])
    assert "HARD STOP" in first_text.upper()


def test_manifest_hashes_all_m34_artifacts(manifest):
    for artifact in manifest["artifacts"]:
        path = M34 / artifact["path"]
        assert path.is_file(), artifact["path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == artifact["sha256"], artifact["path"]
        assert path.stat().st_size == artifact["byte_size"]


def test_m30_m31_m32_m33_packages_are_unchanged():
    _require()
    for root in (M30, M31, M32, M33):
        manifest = json.loads(
            (root / "package-manifest.json").read_text(encoding="utf-8"))
        for artifact in manifest["artifacts"]:
            path = root / artifact["path"]
            assert path.is_file(), f"{root.name}: {artifact['path']}"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == artifact["sha256"], f"{root.name}: {artifact['path']}"


def test_m34_preserves_m31_m32_m33_sections():
    field_status = _read("registers/field-status-register.json")
    rows = [
        item for item in field_status["records"]
        if item.get("entity_id") == "SS-PT-0014"
        and item.get("field") == "bolt_grade"]
    assert len(rows) == 1
    assert rows[0]["status"] == "CONFLICTED"
    assert _read("registers/member-spatial-association-register.json")[
        "member_count"] == 14
    assert _read("registers/member-annotation-association-register.json")[
        "member_count"] == 14
    readiness = _read("package-readiness.json")
    assert any(
        "SS-PT-0014.bolt_grade" in blocker
        for blocker in readiness["blockers"])


def test_extraction_metadata_and_hard_stop_statement(manifest):
    section = manifest["m34_structural_ocr"]
    extraction = section["extraction"]
    assert extraction["page_count"] == 13
    assert extraction["word_count"] == 12980
    assert extraction["member_section_pair_count"] == 20
    assert extraction["witness_candidate_count"] == 1383
    assert extraction["unassociated_count"] == 4823
    assert extraction["leader_candidate_count"] == 0
    hard_stop = section["hard_stop"]
    assert hard_stop["hard_stop_triggered"] is True
    assert "Preserve the missing values as NOT_ESTABLISHED" in hard_stop[
        "statement"]
