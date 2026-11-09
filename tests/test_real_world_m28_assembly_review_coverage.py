"""M28 — ASSEMBLY EVIDENCE AND REVIEW COVERAGE.

Focused tests over the real Sarsfield M27 package with the opt-in assembly-candidate
review sheet pipeline. No database, Storage, network, secret, prohibited fabrication
document or fabrication drawing is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m28-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m28-integration-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.drawing_generator.assembly_review_sheet import (  # noqa: E402
    BANNER,
    CANDIDATE_WARNING,
)
from tests.test_real_world_m25_member_review_coverage import (  # noqa: E402
    _build_m25_package,
    m13_baseline,
    m14,
    m15,
    m16,
)

REPO = Path(__file__).resolve().parents[1]
M27_PACKAGE = REPO / "artifacts" / "a006-m27-production-package"
DATE = datetime.date(2026, 11, 6)
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m28-recovery" /
    "pre-existing-dirty-baseline.json")


@pytest.fixture(scope="module")
def m28(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m28-package") / "package"
    return _build_m25_package(
        output, m14=m14, m15=m15, m16=m16, part_review_sheets=True,
        connection_review_sheets=True, assembly_review_sheets=True)


def _register(package):
    return json.loads(
        (Path(package.output_dir) / "registers" /
         "assembly-review-register.json").read_text())


def _sheet(package):
    sheets = _register(package)["sheets"]
    assert len(sheets) == 1
    return sheets[0]


def _sheet_text(package):
    sheet = _sheet(package)
    root = Path(package.output_dir)
    return "\n".join(
        page.extract_text() or ""
        for page in PdfReader(root / sheet["package_path"]).pages)


def _m27_manifest():
    return json.loads((M27_PACKAGE / "package-manifest.json").read_text())


def _review_pdfs(manifest, *, exclude_assembly=False):
    return {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(".pdf") and "review" in item["path"]
        and (not exclude_assembly or "assembly-review" not in item["path"])}


# ======================================================================================
# 1. Coverage and candidate status
# ======================================================================================
def test_every_supported_candidate_receives_exactly_one_sheet(m28):
    _, package = m28
    register = _register(package)
    assert register["sheet_count"] == 1
    assert {item["candidate_id"] for item in register["sheets"]} == {
        "SS-ASC-0001"}
    assert len({item["drawing_number"] for item in register["sheets"]}) == 1
    assert len({item["package_path"] for item in register["sheets"]}) == 1
    counts = package.manifest["counts"]
    assert counts["assembly_review_sheet_pdfs"] == 1
    assert counts["assembly_review_register_entries"] == 1
    assert counts["assembly_drawing_pdfs"] == 0


def test_ss_asc_0001_is_a_candidate_not_a_fabrication_assembly(m28):
    _, package = m28
    sheet = _sheet(package)
    assert sheet["candidate_id"] == "SS-ASC-0001"
    assert sheet["candidate_type"] == "DESIGN_GROUPING_ASSEMBLY_CANDIDATE"
    assert sheet["confirmed"] is False
    assert sheet["fabrication_assembly_confirmed"] is False
    assert sheet["status"] == "CANDIDATE_GEOMETRY_UNRESOLVED"
    assert package.package.assemblies == ()
    reconstruction = json.loads(
        (Path(package.output_dir) / "registers" /
         "assembly-reconstruction-register.json").read_text())
    assert reconstruction["confirmed_assembly_count"] == 0
    assert reconstruction["confirmed_assemblies"] == []
    assert package.manifest["assembly_review"]["confirmed_assembly_count"] == 0
    assert package.manifest["counts"]["confirmed_fabrication_assemblies"] == 0
    assert CANDIDATE_WARNING in _sheet_text(package)


def test_b15_b16_b17_grouping_retains_original_classification(m28):
    _, package = m28
    sheet = _sheet(package)
    assert sheet["member_marks"] == ["B15", "B16", "B17"]
    assert sheet["member_ids"] == ["SS-M-0009", "SS-M-0010", "SS-M-0011"]
    assert sheet["membership_classification"] == "FACT"
    assert sheet["design_grouping_id"] == "SS-DG-3B522F5F23"
    assert sheet["source_detail"] == "38/S101"
    assert sheet["source_citation"] == (
        "38958_60 Sarsfield Structural drawings.pdf S401 page 12 rev E")
    relationships = {
        item["relationship_type"]: item for item in sheet["relationships"]}
    assert relationships["LABELED_IN_SAME_DETAIL_GROUP"]["classification"] == "FACT"
    assert relationships["CONNECTION_BOLTED"]["classification"] == "FACT"
    for item in sheet["relationships"]:
        assert item["source_citation"]
        assert item["statement"]
        if item["relationship_type"] in (
                "LABELED_IN_SAME_DETAIL_GROUP", "CONNECTION_BOLTED"):
            assert "not a fabrication assembly" in item["statement"].lower()


def test_design_grouping_is_not_promoted_to_fabrication_membership(m28):
    _, package = m28
    sheet = _sheet(package)
    assert sheet["physical_membership_status"] == "NOT_ESTABLISHED"
    assert sheet["placement_status"] == "NOT_ESTABLISHED"
    assert sheet["orientation_status"] == "NOT_ESTABLISHED"
    text = _sheet_text(package)
    assert "DESIGN GROUPING" in text
    assert "NOT A CONFIRMED FABRICATION ASSEMBLY" in text
    assert "NO GEOMETRIC OR PLACEMENT VIEW IS DRAWN" in text
    # No fabrication-assembly drawing was produced or counted.
    assert package.manifest["counts"]["assembly_drawing_pdfs"] == 0
    assert not [
        item for item in package.drawing_register
        if item.category == "ASSEMBLY" and item.output_filename]


# ======================================================================================
# 2. No invented geometry, quantities or applicability
# ======================================================================================
def test_no_member_length_quantity_grade_or_placement_is_invented(m28):
    _, package = m28
    sheet = _sheet(package)
    for member in sheet["member_evidence"]:
        assert member["length_mm"] is None
        assert member["quantity"] is None
        assert member["grade"] is None
        assert member["placement_status"] == "NOT_ESTABLISHED"
        assert member["orientation_status"] == "NOT_ESTABLISHED"
        assert member["section"]
        assert member["section_classification"] == "FACT"
    assert sheet["geometry_status"] == "UNRESOLVED"
    text = _sheet_text(package)
    assert "NOT ESTABLISHED" in text
    assert "NOT TO SCALE" not in text  # no schematic is drawn at all
    for member in sheet["member_evidence"]:
        # The sheet carries no printed length/quantity/grade values.
        assert member["length_mm"] is None
        assert member["quantity"] is None
        assert member["grade"] is None


def test_connection_applicability_remains_unresolved(m28):
    _, package = m28
    sheet = _sheet(package)
    assert sheet["connection_applicability_status"] == "UNRESOLVED"
    assert sheet["connection_associations"]
    for item in sheet["connection_associations"]:
        assert item["fabrication_applicability"] == "UNRESOLVED"
        assert item["association_classification"] in (
            "FACT", "DERIVED", "INFERENCE", "NOT_ESTABLISHED", "UNRESOLVED")
    assert {
        item["connection_id"] for item in sheet["connection_associations"]} >= {
            "SS-CX-0003", "SS-CX-0004", "SS-CX-0007", "SS-CX-0008", "SS-CX-0020"}


def test_all_source_citations_are_admitted_and_traceable(m28):
    _, package = m28
    sheet = _sheet(package)
    assert sheet["citations"]
    for citation in sheet["citations"]:
        assert "page" in citation.lower()
        assert "rev" in citation.lower()
    assert sheet["source_citation"] in sheet["citations"]
    for item in sheet["relationships"]:
        assert item["source_citation"] in sheet["citations"]


def test_candidate_sheet_carries_both_mandatory_warnings(m28):
    _, package = m28
    text = _sheet_text(package)
    assert BANNER in text
    assert CANDIDATE_WARNING in text
    assert "NOT FOR FABRICATION" in text
    assert "ENGINEERING APPROVAL REQUIRED" in text
    assert "CONFIRMED FABRICATION ASSEMBLY" in text


# ======================================================================================
# 3. Preservation and package integration
# ======================================================================================
def test_existing_56_review_sheets_are_byte_identical(m28):
    _, package = m28
    m27 = _m27_manifest()
    assert len([
        path for path in _review_pdfs(
            m27, exclude_assembly=True) if path.endswith(".pdf")]) == 56
    assert _review_pdfs(m27, exclude_assembly=True) == _review_pdfs(
        package.manifest, exclude_assembly=True)


def test_existing_part_and_connection_pdfs_are_unchanged(m28):
    _, package = m28
    m27 = _m27_manifest()

    def drawings(manifest):
        return {
            item["path"]: item["sha256"]
            for item in manifest["artifacts"]
            if item["path"].endswith(("-part.pdf", "-connection.pdf"))
            and "review" not in item["path"]}

    assert drawings(m27) == drawings(package.manifest)
    assert len(drawings(package.manifest)) == 27


def test_assembly_candidate_schedule_references_the_sheet(m28):
    _, package = m28
    schedule = package.schedules["assembly_candidate_schedule"]
    sheet = _sheet(package)
    assert len(schedule) == 1
    row = schedule[0]
    assert row["candidate_id"] == sheet["candidate_id"]
    assert row["assembly_review_sheet_number"] == sheet["drawing_number"]
    assert row["assembly_review_sheet_path"] == sheet["package_path"]
    assert row["assembly_review_sheet_sha256"] == sheet["sha256"]
    assert package.manifest["counts"]["schedule_records"] == (
        _m27_manifest()["counts"]["schedule_records"] + 1)


def test_manifest_checksums_and_counts(m28):
    _, package = m28
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    counts = manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["assemblies"] == 0
    assert counts["confirmed_fabrication_assemblies"] == 0
    assert counts["assembly_review_sheet_pdfs"] == 1
    assert counts["assembly_drawing_pdfs"] == 0
    assert counts["member_review_sheet_pdfs"] == 14
    assert counts["part_review_sheet_pdfs"] == 16
    assert counts["connection_review_sheet_pdfs"] == 26
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_pdfs_total"] == 27
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    register_path = root / "registers" / "assembly-review-register.json"
    assert manifest["assembly_review"]["sha256"] == hashlib.sha256(
        register_path.read_bytes()).hexdigest()
    assert manifest["assembly_review"]["sheet_count"] == 1


def test_fabrication_gates_are_unchanged(m28):
    _, package = m28
    assert package.readiness.fabrication_ready is False
    assert package.readiness.engineering_approved is False
    assert package.readiness.independent_verification is False
    assert package.readiness.release_authorized is False
    assert package.readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    for connection in package.package.connections:
        assert connection.drawing_eligibility["fabrication_supported"] is False


def test_m21_graph_and_m23_decisions_are_unchanged(m28):
    m28_result, package = m28
    graph = json.loads(
        (Path(package.output_dir) / "registers" /
         "structural-relationship-register.json").read_text())
    assert len(graph["nodes"]) == 56
    assert len(graph["relationships"]) == 38
    reconstruction = json.loads(
        (Path(package.output_dir) / "registers" /
         "assembly-reconstruction-register.json").read_text())
    assert reconstruction["assembly_candidate_count"] == 1
    assert reconstruction["confirmed_assembly_count"] == 0
    assert len(m28_result.decision_fields) == 177
    assert m28_result.class_counts == {
        "C_CONNECTED_ADMITTED_EVIDENCE": 3,
        "C_NOT_ESTABLISHED_IN_SOURCE": 77,
        "D_GENUINE_ENGINEERING_DECISION": 97,
    }


def test_qa_register_records_assembly_review_sheets(m28):
    _, package = m28
    codes = [item.code for item in package.qa]
    assert codes.count("ASSEMBLY_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("CONNECTION_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("PART_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("MEMBER_REVIEW_SHEETS_GENERATED") == 1
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 137


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m25_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True, connection_review_sheets=True,
        assembly_review_sheets=True)
    second = _build_m25_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True, connection_review_sheets=True,
        assembly_review_sheets=True)
    assert first[0].as_mapping() == second[0].as_mapping()
    assert first[1].manifest["counts"] == second[1].manifest["counts"]
    assert [item["sha256"] for item in first[1].manifest["artifacts"]] == [
        item["sha256"] for item in second[1].manifest["artifacts"]]


def test_unrelated_dirty_work_is_unchanged():
    assert DIRTY_BASELINE.is_file()
    baseline = json.loads(DIRTY_BASELINE.read_text())
    assert baseline["file_count"] == len(baseline["files"])
    assert baseline["file_count"] > 0
    for relative, digest in baseline["files"].items():
        path = REPO / relative
        assert path.is_file(), f"pre-existing file disappeared: {relative}"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == digest, f"pre-existing file changed: {relative}"
