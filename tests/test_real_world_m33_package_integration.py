"""M33 — downstream package integration tests.

Verifies the M33 annotation/witness registers, 14 member associations, conflicts, schedules,
QA/unresolved records, readiness and rendered A3 sheets.  Also proves M30, M31 and M32 remain
unchanged and that no member fabrication geometry is manufactured.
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
MARKS = {
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1"}


def _require() -> None:
    if not M33.is_dir():
        pytest.skip("the M33 package has not been built")


def _read(relative: str):
    return json.loads((M33 / relative).read_text(encoding="utf-8"))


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
    return _read("registers/member-annotation-association-register.json")


@pytest.fixture(scope="module")
def review_register():
    _require()
    return _read("registers/member-annotation-witness-review-register.json")


def test_package_counts_and_manifest_section(manifest):
    counts = manifest["counts"]
    assert counts["m33_annotation_association_records"] == 14
    assert counts["m33_annotation_witness_sheets"] == 14
    assert counts["m33_explicit_member_to_grid_statements"] == 0
    assert counts["m33_member_assigned_dimension_chains"] == 0
    assert counts["m33_cross_drawing_conflicts"] == 7
    assert counts["m33_a1_chain_complete"] is True
    assert counts["m33_a1_chain_total_mm"] == 25950
    assert counts["member_drawing_pdfs"] == 0
    assert len(manifest["artifacts"]) == 195
    assert "m33_design_annotation_witness" in manifest
    assert "m32_member_spatial_association" in manifest
    assert "m31_field_status" in manifest


def test_annotation_register_counts_and_sources():
    register = _read("registers/design-annotation-register.json")
    assert register["annotation_count"] == 309
    assert register["kind_counts"]["DIMENSION"] > 0
    assert register["kind_counts"]["GRID_LABEL"] > 0
    assert register["kind_counts"]["MEMBER_LABEL"] > 0
    assert register["kind_counts"]["DETAIL_CALLOUT"] > 0
    assert register["sources"]
    methods = {item["extraction_method"] for item in register["annotations"]}
    assert "PDF_TEXT_LAYER_BBOX" in methods
    assert "PAGE_IMAGE_OCR_AND_VISUAL_VERIFICATION" in methods


def test_witness_and_chain_registers_hold_real_a1_chain():
    witnesses = _read("registers/dimension-witness-register.json")
    assert witnesses["witness_count"] == 1613
    assert witnesses["chain_count"] == 1
    chain = witnesses["chains"][0]
    assert chain["complete"] is True
    assert chain["member_mark"] is None
    assert chain["total_mm"] == 25950
    assert len(chain["grid_labels"]) == 8
    assert len(chain["segments"]) == 7
    assert len(chain["witness_ids"]) == 7
    assert "not a member length" in (chain["limitation"] or "")
    chains = _read("registers/dimension-chain-register.json")
    assert chains["chain_count"] == 1


def test_conflicts_are_visible_and_traceable():
    register = _read("registers/cross-drawing-reconciliation-register.json")
    assert register["conflict_count"] == 7
    ids = {item["conflict_id"] for item in register["conflicts"]}
    assert "CONFLICT-B2-GRID_ASSOCIATION_CANDIDATE" in ids
    assert "M33-LOCATION-b8-c1-callout" in ids
    assert "M33-LOCATION-c1-b8-callout" in ids
    assert "M33-B14-DETAIL-AMBIGUOUS" in ids
    assert "M33-B17-SECTION" in ids
    for conflict in register["conflicts"]:
        assert conflict["values"]
        assert conflict["classification"] == "CONFLICTED"


def test_member_associations_retain_m32_and_add_m33(associations):
    assert associations["member_count"] == 14
    assert {item["source_mark"] for item in associations["members"]} == MARKS
    for item in associations["members"]:
        m33 = item["m33"]
        assert m33["length_status"] == "NOT_ESTABLISHED"
        assert m33["length_mm"] is None
        assert m33["start_position_status"] == "NOT_ESTABLISHED"
        assert m33["end_position_status"] == "NOT_ESTABLISHED"
        assert m33["fabrication_orientation_status"] == "NOT_ESTABLISHED"
        assert m33["quantity_status"] == "NOT_ESTABLISHED"
        assert m33["explicit_member_to_grid_statements"] == []
        assert m33["member_assigned_dimension_chains"] == []
        assert item["m32"]["grid_association"]["status"] in (
            "INFERENCE", "CONFLICTED", "NOT_ESTABLISHED")


def test_member_schedule_and_registers_carry_m33():
    rows = _read("schedules/member_schedule.json")
    assert len(rows) == 14
    for row in rows:
        assert row.get("m32_spatial_association")
        assert row.get("m33_annotation_witness")
        assert row["m33_annotation_witness"]["length_status"] == "NOT_ESTABLISHED"
        assert row["m33_annotation_witness"]["quantity_status"] == "NOT_ESTABLISHED"
    evidence = _read("registers/member-evidence-register.json")
    assert "m33_design_annotation_witness" in evidence
    eligibility = _read("registers/member-drawing-eligibility.json")
    assert "m33_design_annotation_witness" in eligibility
    for record in eligibility["records"]:
        assert record["drawing_eligibility"]["fabrication_supported"] is False
    completeness = _read("registers/whole-project-completeness-register.json")
    projection = completeness.get("m33_design_annotation_witness")
    assert projection
    assert projection["member_count"] == 14


def test_qa_and_unresolved_contain_m33_records():
    qa = _read("registers/project-qa-register.json")
    codes = {
        item.get("code") for item in qa["records"]
        if item.get("source_engine") == "M33"}
    assert codes == {
        "DESIGN_ANNOTATION_EXTRACTION_RECORDED",
        "MEMBER_TO_GRID_STATEMENT_NOT_FOUND",
        "MEMBER_DIMENSION_WITNESS_NOT_FOUND",
        "CROSS_DRAWING_CONFLICT_VISIBLE",
    }
    unresolved = _read("registers/unresolved-engineering-register.json")
    unresolved_codes = {
        item.get("code") for item in unresolved["records"]
        if item.get("source_engine") == "M33"}
    assert unresolved_codes == {
        "MEMBER_TO_GRID_STATEMENT_NOT_FOUND",
        "MEMBER_DIMENSION_WITNESS_NOT_FOUND",
        "CROSS_DRAWING_CONFLICT_VISIBLE",
    }
    assert unresolved["count"] == len(unresolved["records"])


def test_readiness_keeps_four_gates_false_and_m33_blockers():
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert any(
        blocker.startswith("M33 design annotation")
        for blocker in readiness["blockers"])
    assert any(
        blocker.startswith("M33 cross-drawing")
        for blocker in readiness["blockers"])
    assert any(
        "plan-level C-K chain" in blocker
        for blocker in readiness["blockers"])


def test_14_m33_sheets_exist_and_have_banner(review_register):
    assert review_register["sheet_count"] == 14
    assert len(review_register["sheets"]) == 14
    for sheet in review_register["sheets"]:
        path = M33 / "drawing-production" / sheet["path"]
        assert path.is_file(), sheet["path"]
        text = _pdf_text(path)
        assert "NOT FOR FABRICATION" in text.upper()
        assert sheet["source_mark"] in text
        assert sheet["not_for_fabrication"] is True


def _sheet_text(mark: str) -> str:
    register = _read("registers/member-annotation-witness-review-register.json")
    sheet = next(
        item for item in register["sheets"] if item["source_mark"] == mark)
    return _pdf_text(M33 / "drawing-production" / sheet["path"])


def test_b2_sheet_shows_conflicted_grid():
    text = _sheet_text("B2")
    assert "CONFLICTED" in text.upper()
    assert "GRID_ASSOCIATION_CANDIDATE" in text.upper()


def test_b14_sheet_shows_ambiguous_detail_conflict():
    text = _sheet_text("B14")
    assert "CONFLICT" in text.upper()
    assert "39/S402" in text
    assert "41/S402" in text


def test_b17_sheet_shows_section_conflict():
    text = _sheet_text("B17")
    assert "250x250x8 SHS" in text
    assert "250 SHS" in text
    assert "SECTION" in text.upper()


def test_b15_sheet_shows_ffl_context():
    text = _sheet_text("B15")
    assert "FFL 22.900" in text
    assert "INFERENCE" in text.upper()


def test_manifest_hashes_all_m33_artifacts(manifest):
    for artifact in manifest["artifacts"]:
        path = M33 / artifact["path"]
        assert path.is_file(), artifact["path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == artifact["sha256"], artifact["path"]
        assert path.stat().st_size == artifact["byte_size"]


def test_m30_m31_m32_packages_are_unchanged():
    _require()
    for root in (M30, M31, M32):
        manifest = json.loads(
            (root / "package-manifest.json").read_text(encoding="utf-8"))
        for artifact in manifest["artifacts"]:
            path = root / artifact["path"]
            assert path.is_file(), f"{root.name}: {artifact['path']}"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == artifact["sha256"], f"{root.name}: {artifact['path']}"


def test_m33_preserves_m31_and_m32_package_sections():
    field_status = _read("registers/field-status-register.json")
    rows = [
        item for item in field_status["records"]
        if item.get("entity_id") == "SS-PT-0014"
        and item.get("field") == "bolt_grade"]
    assert len(rows) == 1
    assert rows[0]["status"] == "CONFLICTED"
    m32 = _read("registers/member-spatial-association-register.json")
    assert m32["member_count"] == 14
    readiness = _read("package-readiness.json")
    assert any(
        "SS-PT-0014.bolt_grade" in blocker
        for blocker in readiness["blockers"])


def test_extraction_metadata_records_structural_text_layer_absence():
    section = _read("package-manifest.json")["m33_design_annotation_witness"]
    extraction = section["extraction"]
    assert extraction["a1_annotation_count"] == 142
    assert extraction["a1_witness_count"] == 686
    assert extraction["structural_text_layer"] is False
    assert extraction["structural_text_layer_word_count"] == 0
    assert extraction["structural_vector_count"] == 927
    assert extraction["a3_search"]["corroborating_chain_found"] is False
    assert extraction["chain_complete"] is True
    assert extraction["chain_total_mm"] == 25950
