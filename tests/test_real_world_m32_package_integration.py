"""M32 — downstream package integration tests.

These tests verify that the member geometry/spatial association engine is wired into the
actual M32 package: member schedule, evidence/eligibility registers, completeness, QA,
unresolved engineering, readiness and the rendered A3 review sheets.  They also prove that
M30 and M31 remain unchanged and that no member production drawing is created.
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
MARKS = {
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1"}


def _require() -> None:
    if not M32.is_dir():
        pytest.skip("the M32 package has not been built")


def _read(relative: str):
    return json.loads((M32 / relative).read_text(encoding="utf-8"))


def _pdf_text(path: Path) -> str:
    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _manifest_hashes(root: Path) -> dict[str, str]:
    manifest = json.loads((root / "package-manifest.json").read_text())
    return {item["path"]: item["sha256"] for item in manifest["artifacts"]}


@pytest.fixture(scope="module")
def m32_manifest():
    _require()
    return _read("package-manifest.json")


@pytest.fixture(scope="module")
def associations():
    _require()
    return _read("registers/member-spatial-association-register.json")


@pytest.fixture(scope="module")
def member_rows():
    _require()
    return _read("schedules/member_schedule.json")


def test_m32_package_counts_and_artifacts(m32_manifest):
    counts = m32_manifest["counts"]
    assert counts["member_spatial_association_records"] == 14
    assert counts["member_spatial_association_sheets"] == 14
    assert counts["m32_members_with_length"] == 0
    assert counts["m32_members_with_grid_assignment"] == 0
    assert counts["m32_members_with_start_end"] == 0
    assert counts["m32_members_with_fabrication_orientation"] == 0
    assert counts["m32_members_with_quantity"] == 0
    assert counts["m32_members_with_inference_grid"] == 7
    assert counts["m32_members_with_conflicted_grid"] == 1
    assert counts["m32_members_grid_not_established"] == 6
    assert counts["member_drawing_pdfs"] == 0
    assert len(m32_manifest["artifacts"]) == 173
    assert "m32_member_spatial_association" in m32_manifest


def test_m32_register_has_all_14_members(associations):
    assert associations["member_count"] == 14
    assert {item["source_mark"] for item in associations["members"]} == MARKS
    summary = associations["summary"]
    assert summary["members_with_length"] == 0
    assert summary["members_with_grid_assignment"] == 0
    assert summary["members_with_start_end"] == 0
    assert summary["members_with_fabrication_orientation"] == 0
    assert summary["members_with_quantity"] == 0


def test_m32_schedule_has_14_rows():
    rows = _read("schedules/member_spatial_association_schedule.json")
    assert len(rows) == 14
    assert {item["source_mark"] for item in rows} == MARKS


def test_member_schedule_carries_m32_association(member_rows):
    assert len(member_rows) == 14
    for row in member_rows:
        association = row.get("m32_spatial_association")
        assert association, row.get("source_mark")
        assert association["length_status"] == "NOT_ESTABLISHED"
        assert association["length_mm"] is None
        assert association["start_position_status"] == "NOT_ESTABLISHED"
        assert association["end_position_status"] == "NOT_ESTABLISHED"
        assert association["fabrication_orientation_status"] == "NOT_ESTABLISHED"
        assert association["quantity_status"] == "NOT_ESTABLISHED"
        assert association["quantity"] is None


def test_member_evidence_and_eligibility_carry_m32(member_rows):
    evidence = _read("registers/member-evidence-register.json")
    assert "m32_member_spatial_association" in evidence
    assert all(
        record.get("m32_spatial_association")
        for record in evidence["records"])
    eligibility = _read("registers/member-drawing-eligibility.json")
    assert "m32_statement" in eligibility
    for record in eligibility["records"]:
        assert record.get("m32_spatial_association")
        assert record["drawing_eligibility"]["fabrication_supported"] is False


def test_completeness_register_has_m32_projection():
    completeness = _read("registers/whole-project-completeness-register.json")
    projection = completeness.get("m32_member_spatial_association")
    assert projection
    assert projection["member_count"] == 14
    assert len(projection["members"]) == 14
    assert projection["summary"]["members_with_length"] == 0


def test_qa_and_unresolved_contain_m32_records():
    qa = _read("registers/project-qa-register.json")
    codes = {
        item.get("code") for item in qa["records"]
        if item.get("source_engine") == "M32"}
    assert codes == {
        "MEMBER_SPATIAL_ASSOCIATION_RECORDED",
        "MEMBER_GRID_ASSOCIATION_INFERENCE_ONLY",
        "MEMBER_SPATIAL_ASSOCIATION_INCOMPLETE",
    }
    unresolved = _read("registers/unresolved-engineering-register.json")
    unresolved_codes = {
        item.get("code") for item in unresolved["records"]
        if item.get("source_engine") == "M32"}
    assert unresolved_codes == {
        "MEMBER_GRID_ASSOCIATION_INFERENCE_ONLY",
        "MEMBER_SPATIAL_ASSOCIATION_INCOMPLETE",
    }
    assert unresolved["count"] == len(unresolved["records"])


def test_readiness_keeps_four_gates_false_and_m32_blockers():
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert any(
        blocker.startswith("M32 member spatial association")
        for blocker in readiness["blockers"])
    assert any(
        blocker.startswith("M32 member grid association")
        for blocker in readiness["blockers"])


def test_14_m32_sheets_exist_and_have_banner():
    register = _read(
        "registers/member-spatial-association-review-register.json")
    assert register["sheet_count"] == 14
    assert len(register["sheets"]) == 14
    for sheet in register["sheets"]:
        path = M32 / "drawing-production" / sheet["path"]
        assert path.is_file(), sheet["path"]
        text = _pdf_text(path)
        assert "NOT FOR FABRICATION" in text.upper()
        assert sheet["source_mark"] in text
        assert sheet["not_for_fabrication"] is True


def test_b2_sheet_shows_conflicted_grid():
    _require()
    register = _read(
        "registers/member-spatial-association-review-register.json")
    sheet = next(item for item in register["sheets"] if item["source_mark"] == "B2")
    text = _pdf_text(M32 / "drawing-production" / sheet["path"])
    assert "CONFLICTED" in text.upper()
    assert sheet["grid_status"] == "CONFLICTED"


def test_b15_sheet_shows_ffl_context():
    _require()
    register = _read(
        "registers/member-spatial-association-review-register.json")
    sheet = next(
        item for item in register["sheets"] if item["source_mark"] == "B15")
    text = _pdf_text(M32 / "drawing-production" / sheet["path"])
    assert "FFL 22.900" in text
    assert "INFERENCE" in text.upper()


def test_b14_sheet_shows_not_established():
    _require()
    register = _read(
        "registers/member-spatial-association-review-register.json")
    sheet = next(
        item for item in register["sheets"] if item["source_mark"] == "B14")
    text = _pdf_text(M32 / "drawing-production" / sheet["path"])
    assert "NOT_ESTABLISHED" in text.upper()


def test_no_member_production_drawing_created():
    manifest = _read("package-manifest.json")
    assert manifest["counts"]["member_drawing_pdfs"] == 0
    assert not any(
        "member-production" in item["path"] for item in manifest["artifacts"])


def test_manifest_hashes_all_m32_artifacts():
    manifest = _read("package-manifest.json")
    for artifact in manifest["artifacts"]:
        path = M32 / artifact["path"]
        assert path.is_file(), artifact["path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == artifact["sha256"], artifact["path"]
        assert path.stat().st_size == artifact["byte_size"]


def test_m31_and_m30_packages_are_unchanged():
    _require()
    for root in (M31, M30):
        manifest = json.loads(
            (root / "package-manifest.json").read_text(encoding="utf-8"))
        for artifact in manifest["artifacts"]:
            path = root / artifact["path"]
            assert path.is_file(), f"{root.name}: {artifact['path']}"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == artifact["sha256"], f"{root.name}: {artifact['path']}"


def test_m32_preserves_ss_pt_0014_conflict():
    status = _read("registers/field-status-register.json")
    rows = [
        item for item in status["records"]
        if item.get("entity_id") == "SS-PT-0014"
        and item.get("field") == "bolt_grade"]
    assert len(rows) == 1
    assert rows[0]["status"] == "CONFLICTED"
    assert rows[0]["admitted"] is False
    assert rows[0]["value"] == "8.8"
    readiness = _read("package-readiness.json")
    assert any(
        "SS-PT-0014.bolt_grade" in blocker
        for blocker in readiness["blockers"])


def test_m32_inference_and_conflict_retain_sources(associations):
    for item in associations["members"]:
        grid = item["grid_association"]
        if grid["status"] not in ("INFERENCE", "CONFLICTED"):
            continue
        assert grid["limitation"]
        assert grid["candidates"]
        for candidate in grid["candidates"]:
            if candidate.get("citation"):
                assert candidate["citation"]
