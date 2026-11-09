"""M26 — COMPLETE PART REVIEW COVERAGE.

Focused tests over the real Sarsfield M25 package with the opt-in part evidence review
sheet pipeline. No database, Storage, network, secret, prohibited fabrication document or
fabrication drawing is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m26-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m26-integration-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.drawing_generator.part_review_sheet import BANNER  # noqa: E402
from tests.test_real_world_m25_member_review_coverage import (  # noqa: E402
    _build_m25_package,
    m13_baseline,
    m14,
    m15,
    m16,
)

REPO = Path(__file__).resolve().parents[1]
M25_PACKAGE = REPO / "artifacts" / "a006-m25-production-package"
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m26-recovery" /
    "pre-existing-dirty-baseline.json")


@pytest.fixture(scope="module")
def m26(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m26-package") / "package"
    return _build_m25_package(
        output, m14=m14, m15=m15, m16=m16, part_review_sheets=True)


def _parts(package):
    return {item.part_id: item for item in package.package.parts}


def _plate_schedule(package):
    return {
        row["part_id"]: row
        for row in package.schedules["plate_schedule"]}


def _register(package):
    return json.loads(
        (Path(package.output_dir) / "registers" /
         "part-review-register.json").read_text())


# ======================================================================================
# 1. Coverage and identity
# ======================================================================================
def test_16_admitted_parts_receive_exactly_one_sheet(m26):
    _, package = m26
    parts = _parts(package)
    register = _register(package)
    assert len(parts) == 16
    assert register["sheet_count"] == 16
    assert len(register["sheets"]) == 16
    assert {item["part_id"] for item in register["sheets"]} == set(parts)
    assert len({item["drawing_number"] for item in register["sheets"]}) == 16
    assert len({item["package_path"] for item in register["sheets"]}) == 16
    assert package.manifest["counts"]["part_review_sheet_pdfs"] == 16
    assert package.manifest["counts"]["part_review_register_entries"] == 16
    assert package.manifest["counts"]["member_review_sheet_pdfs"] == 14
    assert package.manifest["counts"]["member_drawing_pdfs"] == 0


def test_sheet_identity_citations_and_banner(m26):
    _, package = m26
    parts = _parts(package)
    for item in _register(package)["sheets"]:
        part = parts[item["part_id"]]
        assert item["source_component_id"] == part.source_component_id
        assert item["citations"]
        assert item["banner"] == BANNER
        assert item["not_for_fabrication"] is True
        assert item["geometry_status"] in (
            "COMPLETE", "PARTIAL", "NOT_ESTABLISHED")
        assert item["unresolved_fields"] == list(part.missing_fields)
        assert item["fabrication_blockers"]


def test_sheet_files_and_checksums_exist(m26):
    _, package = m26
    root = Path(package.output_dir)
    register = _register(package)
    for item in register["sheets"]:
        path = root / item["package_path"]
        assert path.is_file()
        assert path.stat().st_size == item["byte_size"]
        assert path.stat().st_size > 1000
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    manifest = json.loads((root / "package-manifest.json").read_text())
    artifact_paths = {item["path"] for item in manifest["artifacts"]}
    assert {item["package_path"] for item in register["sheets"]} <= artifact_paths
    assert "registers/part-review-register.json" in artifact_paths
    assert manifest["part_review"]["sha256"] == hashlib.sha256(
        (root / "registers" / "part-review-register.json").read_bytes()
    ).hexdigest()


# ======================================================================================
# 2. Evidence integrity
# ======================================================================================
def test_missing_dimensions_remain_missing(m26):
    _, package = m26
    parts = _parts(package)
    assert parts["SS-PT-0008"].outline_length_mm is None
    assert parts["SS-PT-0010"].outline_width_mm is None
    assert parts["SS-PT-0011"].outline_length_mm is None
    assert parts["SS-PT-0011"].outline_thickness_mm is None
    register = {
        item["part_id"]: item for item in _register(package)["sheets"]}
    assert register["SS-PT-0008"]["geometry_status"] == "PARTIAL"
    assert register["SS-PT-0010"]["geometry_status"] == "PARTIAL"
    assert register["SS-PT-0011"]["geometry_status"] == "PARTIAL"
    assert "outline_length_mm" in register["SS-PT-0008"]["unresolved_fields"]
    assert "outline_width_mm" in register["SS-PT-0010"]["unresolved_fields"]
    assert "outline_length_mm" in register["SS-PT-0011"]["unresolved_fields"]
    assert "outline_thickness_mm" in register["SS-PT-0011"]["unresolved_fields"]
    for part in package.package.parts:
        assert part.outline_length_mm != 0
        assert part.outline_width_mm != 0
        assert part.outline_thickness_mm != 0


def test_hole_diameters_are_never_inferred(m26):
    _, package = m26
    for part in package.package.parts:
        assert part.hole_diameter_mm is None
    plate = _parts(package)["SS-PT-0014"]
    assert plate.hole_count == 4
    assert plate.hole_centres_mm == (
        [[170, 40], [320, 40], [170, 210], [320, 210]])
    assert plate.hole_diameter_mm is None
    register = {
        item["part_id"]: item for item in _register(package)["sheets"]}
    assert "hole_diameter_mm" in register["SS-PT-0014"]["unresolved_fields"]


def test_quantities_grades_and_welds_are_not_invented(m26):
    _, package = m26
    for part in package.package.parts:
        assert part.material_grade is None
        assert part.quantity is None
    assert _parts(package)["SS-PT-0014"].weld_evidence is None
    register = {
        item["part_id"]: item for item in _register(package)["sheets"]}
    for part_id in ("SS-PT-0001", "SS-PT-0008", "SS-PT-0014"):
        row = register[part_id]
        assert "material_grade" in row["unresolved_fields"]
        assert "quantity" in row["unresolved_fields"]
    assert "weld_evidence" in register["SS-PT-0014"]["unresolved_fields"]
    assert "NO WELD CALL-OUT" not in " ".join(
        register["SS-PT-0014"]["unresolved_fields"])


def test_geometry_status_counts(m26):
    _, package = m26
    statuses = [
        item["geometry_status"] for item in _register(package)["sheets"]]
    assert statuses.count("COMPLETE") == 6
    assert statuses.count("PARTIAL") == 10
    assert statuses.count("NOT_ESTABLISHED") == 0


def test_related_members_and_connections_are_conservative(m26):
    _, package = m26
    parts = _parts(package)
    register = {
        item["part_id"]: item for item in _register(package)["sheets"]}
    # 41/S101 part is linked to SS-CX-0024, whose member applicability is unresolved.
    assert "SS-CX-0024" in parts["SS-PT-0014"].connection_ids
    connection = next(
        item for item in package.package.connections
        if item.connection_id == "SS-CX-0024")
    assert connection.member_association_evidence["admitted"] is False
    assert register["SS-PT-0014"]["part_id"] == "SS-PT-0014"


# ======================================================================================
# 3. Package integration and gates
# ======================================================================================
def test_part_and_member_schedules_reference_review_sheets(m26):
    _, package = m26
    plate = _plate_schedule(package)
    register = {
        item["part_id"]: item for item in _register(package)["sheets"]}
    assert len(plate) == 16
    for part_id, row in plate.items():
        sheet = register[part_id]
        assert row["part_review_sheet_number"] == sheet["drawing_number"]
        assert row["part_review_sheet_path"] == sheet["package_path"]
        assert row["part_review_sheet_sha256"] == sheet["sha256"]
    member_register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    assert member_register["sheet_count"] == 14


def test_existing_part_and_connection_pdfs_are_unchanged(m26):
    _, package = m26
    m25_manifest = json.loads(
        (M25_PACKAGE / "package-manifest.json").read_text())
    m25_pdfs = {
        item["path"]: item["sha256"]
        for item in m25_manifest["artifacts"]
        if item["path"].endswith("-part.pdf")
        or item["path"].endswith("-connection.pdf")}
    m26_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if (item["path"].endswith("-part.pdf")
            or item["path"].endswith("-connection.pdf"))
        and "part-review" not in item["path"]}
    assert m25_pdfs == m26_pdfs


def test_manifest_checksums_and_counts(m26):
    _, package = m26
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 118
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    counts = manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["part_review_sheet_pdfs"] == 16
    assert counts["part_review_register_entries"] == 16
    assert counts["member_review_sheet_pdfs"] == 14
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_pdfs_total"] == 27
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30


def test_fabrication_gates_are_unchanged(m26):
    _, package = m26
    assert package.readiness.fabrication_ready is False
    assert package.readiness.engineering_approved is False
    assert package.readiness.independent_verification is False
    assert package.readiness.release_authorized is False
    assert package.readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    for part in package.package.parts:
        assert part.gate_d.get("allowed") is False
        assert part.approval_status != "APPROVED_FOR_FABRICATION"


def test_qa_register_records_part_review_sheets(m26):
    _, package = m26
    codes = [item.code for item in package.qa]
    assert codes.count("PART_REVIEW_SHEETS_GENERATED") == 1
    assert codes.count("MEMBER_REVIEW_SHEETS_GENERATED") == 1
    assert len(package.qa) == 718
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 137


def test_m21_graph_and_m23_decisions_are_unchanged(m26):
    m23_result, package = m26
    graph = json.loads(
        (Path(package.output_dir) / "registers" /
         "structural-relationship-register.json").read_text())
    assert len(graph["nodes"]) == 56
    assert len(graph["relationships"]) == 38
    assert graph["summary"]["classification_counts"] == {
        "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}
    assert len(m23_result.decision_fields) == 177
    assert m23_result.class_counts == {
        "C_CONNECTED_ADMITTED_EVIDENCE": 3,
        "C_NOT_ESTABLISHED_IN_SOURCE": 77,
        "D_GENUINE_ENGINEERING_DECISION": 97,
    }


def test_no_duplicate_identities_or_broken_references(m26):
    _, package = m26
    register = _register(package)
    assert len({item["part_id"] for item in register["sheets"]}) == 16
    assert len({item["drawing_number"] for item in register["sheets"]}) == 16
    assert len({item["path"] for item in register["sheets"]}) == 16
    part_ids = {part.part_id for part in package.package.parts}
    for item in register["sheets"]:
        assert item["part_id"] in part_ids
        for citation in item["citations"]:
            assert citation


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m25_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True)
    second = _build_m25_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16,
        part_review_sheets=True)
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
