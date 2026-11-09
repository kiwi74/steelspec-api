"""M25 — COMPLETE MEMBER REVIEW COVERAGE.

Focused tests over the real Sarsfield M23 package with the opt-in member evidence review
sheet pipeline. No database, Storage, network, secret, prohibited fabrication document or
fabrication drawing is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m25-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m25-integration-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    write_m17_registers,
)
from app.cad_engine.connection_evidence_integration import (  # noqa: E402
    build_m20_result,
    connection_evidence_mapping,
    write_m20_registers,
)
from app.cad_engine.engineering_decision_resolution import (  # noqa: E402
    build_m23_result,
    decision_evidence_mapping,
    write_m23_registers,
)
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
    write_m19_registers,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    write_m16_registers,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    section_admissions_mapping,
    write_admission_registers,
)
from app.cad_engine.unified_structural_model import (  # noqa: E402
    build_m21_result,
    structural_evidence_mapping,
    write_m21_registers,
)
from app.cad_engine.whole_project_completeness import (  # noqa: E402
    build_m22_result,
    completeness_evidence_mapping,
    write_m22_registers,
)
from app.drawing_generator.member_review_sheet import BANNER  # noqa: E402
from tests.test_real_world_m13_autonomous_design_evidence_recovery import (  # noqa: E402
    _build_package as _build_m13_package,
)
from tests.test_real_world_m14_evidence_admission import (  # noqa: E402
    _build_m14_package,
    _inputs as _m14_inputs,
)
from tests.test_real_world_m15_member_geometry_material import (  # noqa: E402
    _build_m15_package,
)
from tests.test_real_world_m16_member_occurrence_spatial import (  # noqa: E402
    _build_m16_package,
)
from tests.test_real_world_m18_component_evidence_integration import (  # noqa: E402
    _build_m18_package,
)
from tests.test_real_world_m21_unified_structural_model import (  # noqa: E402
    _build_m21_package,
)

REPO = Path(__file__).resolve().parents[1]
M23_PACKAGE = REPO / "artifacts" / "a006-m23-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m25-recovery" /
    "pre-existing-dirty-baseline.json")


def _build_m25_package(
    output: Path, *, m14, m15, m16, part_review_sheets=False,
    connection_review_sheets=False, assembly_review_sheets=False,
):
    m18_result, m18_package, inventory = _build_m18_package(
        output.parent / f"{output.name}-m18",
        m14=m14[0], admission=m14[1], recovery=m14[2],
        m15_result=m15[0], m16_result=m16[0], m16_package=m16[1])
    m19_result, m20_result, m21_result, m21_package = _build_m21_package(
        output.parent / f"{output.name}-m21",
        m14=m14, m15=m15, m16=m16)
    m15_result = m15[0]
    m16_result, m16_package = m16
    m22_result = build_m22_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        package_members=m21_package.package.members,
        package_parts=m21_package.package.parts,
        m20_result=m20_result, m21_result=m21_result,
        m19_result=m19_result,
        package_assemblies=m21_package.package.assemblies,
        generated_on=DATE.isoformat())
    m23_result = build_m23_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        m22_result=m22_result,
        m20_result=m20_result,
        m21_result=m21_result,
        generated_on=DATE.isoformat())
    inputs = _m14_inputs()
    output.mkdir(parents=True, exist_ok=True)
    write_admission_registers(output, m14[1])
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m18_result)
    write_m19_registers(output, m19_result)
    write_m20_registers(output, m20_result)
    write_m21_registers(output, m21_result)
    write_m22_registers(output, m23_result.completeness)
    write_m23_registers(output, m23_result)
    package = build_project_package(
        "7801b2e5-8991-4283-90cf-731fda82c57d", output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(m14[2])),
        recoveries=(
            tuple(inputs["recoveries"])
            + component_recovery_records(m14[2])),
        connection_applicability=m14[2].connection_applicability(),
        section_admissions=section_admissions_mapping(m14[1]),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        structural_relationships=[
            item.as_mapping() for item in m21_result.relationships],
        completeness_evidence=completeness_evidence_mapping(
            m23_result.completeness),
        decision_evidence=decision_evidence_mapping(m23_result),
        member_review_sheets=True,
        part_review_sheets=part_review_sheets,
        connection_review_sheets=connection_review_sheets,
        assembly_review_sheets=assembly_review_sheets,
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m23_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m25-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m25-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m25-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m25-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m25(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m25-package") / "package"
    return _build_m25_package(output, m14=m14, m15=m15, m16=m16)


def _members(package):
    return {item.member_id: item for item in package.package.members}


def _schedule(package):
    return {
        row["member_id"]: row
        for row in package.schedules["member_schedule"]}


# ======================================================================================
# 1. One review sheet per member
# ======================================================================================
def test_all_14_members_receive_exactly_one_review_sheet(m25):
    _, package = m25
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    assert register["sheet_count"] == 14
    assert len(register["sheets"]) == 14
    sheets = package.manifest["member_review"]
    assert sheets["sheet_count"] == 14
    members = _members(package)
    assert len(members) == 14
    sheet_member_ids = {item["member_id"] for item in register["sheets"]}
    assert sheet_member_ids == set(members)
    sheet_numbers = {item["drawing_number"] for item in register["sheets"]}
    assert len(sheet_numbers) == 14
    sheet_paths = {item["package_path"] for item in register["sheets"]}
    assert len(sheet_paths) == 14
    for item in register["sheets"]:
        assert item["not_for_fabrication"] is True
        assert item["banner"] == BANNER
        assert item["source_mark"] == members[item["member_id"]].source_mark
        assert item["citations"]
        assert item["profile_status"] in (
            "COMPLETE", "PARTIAL", "NOT_ESTABLISHED")


def test_sheet_files_and_checksums_exist(m25):
    _, package = m25
    root = Path(package.output_dir)
    register = json.loads(
        (root / "registers" / "member-review-register.json").read_text())
    for item in register["sheets"]:
        path = root / item["package_path"]
        assert path.is_file()
        assert path.stat().st_size == item["byte_size"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
        assert path.stat().st_size > 1000
    manifest = json.loads((root / "package-manifest.json").read_text())
    review_paths = {
        item["package_path"] for item in register["sheets"]}
    artifact_paths = {item["path"] for item in manifest["artifacts"]}
    assert review_paths <= artifact_paths
    assert "registers/member-review-register.json" in artifact_paths
    assert manifest["member_review"]["sha256"] == hashlib.sha256(
        (root / "registers" / "member-review-register.json").read_bytes()
    ).hexdigest()


# ======================================================================================
# 2. Evidence integrity
# ======================================================================================
def test_missing_dimensions_quantities_and_grades_remain_absent(m25):
    _, package = m25
    for member in package.package.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
        assert "length" in member.unresolved_member_fields
        assert "quantity" in member.unresolved_member_fields
        assert "grade" in member.unresolved_member_fields
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    for item in register["sheets"]:
        assert "length" in item["unresolved_fields"]
        assert "quantity" in item["unresolved_fields"]
        assert "grade" in item["unresolved_fields"]
        assert item["fabrication_blockers"]


def test_graphical_observations_are_not_promoted(m25):
    _, package = m25
    for member in package.package.members:
        assert member.grid_reference is None
        assert member.level is None
        assert member.orientation is None
        grid = (member.member_field_evidence or {}).get("grid") or {}
        if grid:
            assert grid.get("admitted") is False
        level = (member.member_field_evidence or {}).get("level") or {}
        if level:
            assert level.get("admitted") is False
        orientation = (member.member_field_evidence or {}).get(
            "orientation") or {}
        if orientation:
            assert orientation.get("admitted") is False


def test_incomplete_profiles_are_not_invented(m25):
    _, package = m25
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    sheets = {item["member_id"]: item for item in register["sheets"]}
    for member in package.package.members:
        sheet = sheets[member.member_id]
        if member.section_profile_complete:
            assert sheet["profile_status"] == "COMPLETE"
            assert member.section_profile is not None
        elif member.section_profile:
            assert sheet["profile_status"] == "PARTIAL"
        else:
            assert sheet["profile_status"] == "NOT_ESTABLISHED"


def test_schedule_carries_member_review_references(m25):
    _, package = m25
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "member-review-register.json").read_text())
    sheets = {item["member_id"]: item for item in register["sheets"]}
    schedule = _schedule(package)
    assert len(schedule) == 14
    for member_id, row in schedule.items():
        sheet = sheets[member_id]
        assert row["member_review_sheet_number"] == sheet["drawing_number"]
        assert row["member_review_sheet_path"] == sheet["package_path"]
        assert row["member_review_sheet_sha256"] == sheet["sha256"]


# ======================================================================================
# 3. Package counts and readiness
# ======================================================================================
def test_package_counts_and_review_sheet_register(m25):
    _, package = m25
    counts = package.manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["member_review_sheet_pdfs"] == 14
    assert counts["member_review_register_entries"] == 14
    assert counts["member_drawing_pdfs"] == 0
    assert counts["drawing_pdfs_total"] == 27
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    assert len(package.manifest["artifacts"]) == 101


def test_review_sheets_do_not_change_fabrication_readiness(m25):
    _, package = m25
    assert package.readiness.fabrication_ready is False
    assert package.readiness.engineering_approved is False
    assert package.readiness.independent_verification is False
    assert package.readiness.release_authorized is False
    assert package.readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    for member in package.package.members:
        assert member.part_drawing_status == "BLOCKED"
        assert member.drawing_eligibility["review_supported"] is False
        assert member.drawing_eligibility["fabrication_supported"] is False


def test_qa_register_records_review_sheets(m25):
    _, package = m25
    codes = [item.code for item in package.qa]
    assert codes.count("MEMBER_REVIEW_SHEETS_GENERATED") == 1
    assert len(package.qa) == 717
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 137


def test_existing_part_and_connection_pdfs_are_unchanged(m25):
    _, package = m25
    m23_manifest = json.loads(
        (M23_PACKAGE / "package-manifest.json").read_text())
    m23_pdfs = {
        item["path"]: item["sha256"]
        for item in m23_manifest["artifacts"]
        if item["path"].endswith("-part.pdf")
        or item["path"].endswith("-connection.pdf")}
    m25_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith("-part.pdf")
        or item["path"].endswith("-connection.pdf")}
    assert m23_pdfs == m25_pdfs


def test_m21_graph_and_m23_decision_counts_are_unchanged(m25):
    m23_result, package = m25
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


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m25_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)
    second = _build_m25_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)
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
