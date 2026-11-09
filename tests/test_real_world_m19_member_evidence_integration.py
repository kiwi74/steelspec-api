"""M19 — END-TO-END MEMBER EVIDENCE INTEGRATION.

Focused tests over the real Sarsfield M14–M16 member evidence and the M18 package. No
database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m19-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m19-integration-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    write_m17_registers,
)
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    drawing_eligibility_mapping,
    member_evidence_mapping,
    unresolved_register_mapping,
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
from tests.test_real_world_m13_autonomous_design_evidence_recovery import (  # noqa: E402
    _build_package as _build_m13_package,
)
from tests.test_real_world_m14_evidence_admission import (  # noqa: E402
    _inputs as _m14_inputs,
    _build_m14_package,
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

REPO = Path(__file__).resolve().parents[1]
M18_PACKAGE = REPO / "artifacts" / "a006-m18-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m19-recovery" /
    "pre-existing-dirty-baseline.json")
COMPLETE_PROFILE_MARKS = {"B7", "B12", "B16", "B17", "C1"}
NO_SECTION_MARKS = {"B1", "B3"}


def _build_m19_package(output: Path, *, m14, m15, m16):
    m18_result, m18_package, inventory = _build_m18_package(
        output.parent / f"{output.name}-m18",
        m14=m14[0], admission=m14[1], recovery=m14[2],
        m15_result=m15[0], m16_result=m16[0], m16_package=m16[1])
    m15_result = m15[0]
    m16_result, m16_package = m16
    m19_result = build_m19_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        package_members=m18_package.package.members,
        admission=m14[1],
        m15=m15_result,
        m16=m16_result,
        package_connections=m18_package.package.connections,
        generated_on=DATE.isoformat(),
    )
    inputs = _m14_inputs()
    output.mkdir(parents=True, exist_ok=True)
    write_admission_registers(output, m14[1])
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m18_result)
    write_m19_registers(output, m19_result)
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
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m19_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m19-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m19-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m19-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m19-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m19(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m19-package") / "package"
    return _build_m19_package(output, m14=m14, m15=m15, m16=m16)


def _members(package):
    return {item.source_mark: item for item in package.package.members}


def _bom(package):
    return {row.steel_spec_id: row for row in package.bom}


def _member_schedule(package):
    return {
        row["source_mark"]: row
        for row in package.schedules["member_schedule"]}


# ======================================================================================
# 1. Member identity and uniqueness
# ======================================================================================
def test_all_14_member_records_are_represented_once(m19):
    _, package = m19
    members = package.package.members
    assert len(members) == 14
    assert len({item.member_id for item in members}) == 14
    assert len({item.source_mark for item in members}) == 14
    assert len(_member_schedule(package)) == 14
    member_bom = [
        row for row in package.bom
        if row.steel_spec_id.startswith("SS-M-")]
    assert len(member_bom) == 14
    assert len({row.source_mark for row in member_bom}) == 14


# ======================================================================================
# 2. M14/M15/M16 propagation
# ======================================================================================
def test_m14_section_admission_propagates(m19):
    _, package = m19
    members = _members(package)
    for mark in NO_SECTION_MARKS:
        assert members[mark].section is None
        assert members[mark].member_field_evidence["section"][
            "classification"] == "NOT_ESTABLISHED"
    assert members["B7"].section == "200PFC"
    assert members["B7"].section_admission["decision"] in (
        "ADMITTED", "ALREADY_ADMITTED")
    assert members["B7"].section_admission["classification"] == "FACT"


def test_m15_section_profile_propagates(m19):
    _, package = m19
    members = _members(package)
    profile = members["B7"].section_profile
    assert profile == {
        "shape": "CHANNEL", "family": "PFC", "depth": 200.0,
        "width": 75.0, "flange_thickness": 12.0, "web_thickness": 6.0}
    assert members["B7"].section_profile_complete is True
    assert members["B7"].section_family == "PFC"
    assert members["B7"].section_catalogue_reference
    tube = members["B12"].section_profile
    assert tube["shape"] == "TUBE"
    assert tube["depth"] == 200.0 and tube["width"] == 100.0
    assert tube["wall_thickness"] == 5.0
    assert "explicit rectangular designation" in tube["_basis"]
    incomplete = members["B2"].section_profile
    assert incomplete["family"] == "UB"
    assert incomplete["depth"] is None
    assert members["B2"].section_profile_complete is False
    assert members["B1"].section_profile is None
    assert members["B1"].section_profile_complete is False


def test_m16_occurrence_and_spatial_evidence_propagates(m19):
    _, package = m19
    members = _members(package)
    b14 = members["B14"]
    assert b14.occurrence_evidence["candidate_physical_occurrences"] == 1
    assert b14.occurrence_evidence["confirmed_physical_occurrences"] == 0
    assert b14.occurrence_evidence["quantity"] is None
    assert b14.spatial_evidence["cells"]["grid"]["value"] == (
        "Printed numeric gridlines 5 and 6")
    assert b14.spatial_evidence["grid_class"] == "B_GRAPHICAL_OBSERVATION"
    assert b14.spatial_evidence["level_class"] == "D_AMBIGUOUS_OBSERVATION"
    assert b14.evidence_confidence["occurrence"] in ("HIGH", "MEDIUM", "LOW")
    bom = _bom(package)[b14.member_id]
    assert bom.occurrence_candidate_count == 1
    assert bom.occurrence_confirmed_count == 0
    assert bom.grid_observation == "Printed numeric gridlines 5 and 6"
    assert bom.graphical_direction
    schedule = _member_schedule(package)["B14"]
    assert schedule["occurrence_evidence"]["quantity"] is None
    assert schedule["spatial_evidence"]["cells"]["level"]["value"]


def test_all_14_occurrence_totals_are_not_quantities(m19):
    result, package = m19
    assert result.summary["occurrence_candidate_total"] == 22
    assert result.summary["occurrence_confirmed_total"] == 0
    assert result.summary["quantity_established_count"] == 0
    for member in package.package.members:
        assert member.quantity is None
        assert member.length_mm is None
        assert member.grade is None
        assert (member.occurrence_evidence or {}).get("quantity") is None


# ======================================================================================
# 3. Distinct concepts and nulls
# ======================================================================================
def test_null_member_length_quantity_and_grade_remain_null(m19):
    _, package = m19
    for member in package.package.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
        assert "length" in member.missing_fields
        assert "quantity" in member.missing_fields
        assert "grade" in member.missing_fields
    member_bom = [
        row for row in package.bom
        if row.steel_spec_id.startswith("SS-M-")]
    for row in member_bom:
        assert row.length_mm is None
        assert row.quantity is None
        assert row.grade is None
        assert row.material_grade is None
    for row in package.schedules["member_schedule"]:
        assert row["length_mm"] is None
        assert row["quantity"] is None
        assert row["grade"] is None


def test_grid_observation_is_not_a_member_grid_assignment(m19):
    _, package = m19
    members = _members(package)
    for member in members.values():
        assert member.grid_reference is None
        grid = member.member_field_evidence["grid"]
        assert grid["admitted"] is False
    b14 = members["B14"]
    assert b14.member_field_evidence["grid"]["value"] == (
        "Printed numeric gridlines 5 and 6")
    assert b14.member_field_evidence["grid"]["classification"] == (
        "GRAPHICAL_OBSERVATION")
    assert b14.member_field_evidence["grid"]["status"] == "B_FOUND_UNRESOLVED"


def test_graphical_direction_is_not_fabrication_orientation(m19):
    _, package = m19
    members = _members(package)
    for member in members.values():
        assert member.orientation is None
        assert member.member_field_evidence["orientation"]["admitted"] is False
    b1 = members["B1"]
    assert b1.member_field_evidence["orientation"]["value"] == "DIAGONAL"
    assert b1.member_field_evidence["orientation"]["classification"] in (
        "GRAPHICAL_OBSERVATION", "AMBIGUOUS", "INFERENCE")


def test_design_grouping_does_not_create_an_assembly(m19):
    _, package = m19
    assert package.manifest["counts"]["assemblies"] == 0
    assert package.package.assemblies == ()
    members = _members(package)
    for member in members.values():
        assert member.assembly_ids == ()
        assert member.design_grouping
        assert all(
            item.get("kind") != "ASSEMBLY"
            for item in member.design_grouping)
    b16_connections = [
        item for item in members["B16"].member_relationships
        if item.get("kind") == "CONNECTION_MEMBER_RELATIONSHIP"]
    assert b16_connections
    assert any(
        "B15" in item.get("connected_marks", ()) or
        "B17" in item.get("connected_marks", ())
        for item in b16_connections)


def test_material_standard_is_not_a_material_grade(m19):
    _, package = m19
    for member in package.package.members:
        assert member.grade is None
        assert member.material_standard is not None
        assert member.material_standard["standard"] == "NZS 3404"
        assert member.material_standard["is_material_grade"] is False
        assert "not a steel grade" in member.material_standard["note"].lower()
        evidence = member.member_field_evidence["material_standard"]
        assert evidence["admitted"] is True
        assert evidence["value"] == "NZS 3404"


def test_section_profile_geometry_is_not_member_length(m19):
    _, package = m19
    b7 = _members(package)["B7"]
    assert b7.section_profile["depth"] == 200.0
    assert b7.length_mm is None
    bom = _bom(package)[b7.member_id]
    assert bom.section_profile["depth"] == 200.0
    assert bom.length_mm is None
    assert bom.width_mm is None
    assert bom.thickness_mm is None


# ======================================================================================
# 4. Register / schedule / BOM consistency
# ======================================================================================
def test_member_schedule_and_bom_are_consistent(m19):
    _, package = m19
    members = _members(package)
    bom = _bom(package)
    schedule = _member_schedule(package)
    for mark, member in members.items():
        row = bom[member.member_id]
        schedule_row = schedule[mark]
        assert row.section == member.section
        assert row.length_mm == member.length_mm
        assert row.quantity == member.quantity
        assert row.grade == member.grade
        assert row.section_profile == (
            dict(member.section_profile)
            if member.section_profile is not None else None)
        assert row.section_profile_complete == member.section_profile_complete
        assert row.material_standard == (
            dict(member.material_standard)
            if member.material_standard is not None else None)
        assert row.field_evidence == {
            key: dict(value)
            for key, value in member.member_field_evidence.items()}
        assert schedule_row["section"] == member.section
        assert schedule_row["section_profile"] == (
            dict(member.section_profile)
            if member.section_profile is not None else None)
        assert schedule_row["length_mm"] is None
        assert schedule_row["quantity"] is None
        assert schedule_row["grade"] is None
        assert schedule_row["member_field_evidence"] == {
            key: dict(value)
            for key, value in member.member_field_evidence.items()}


def test_field_evidence_preserves_status_and_provenance(m19):
    _, package = m19
    b7 = _members(package)["B7"]
    assert b7.member_field_evidence["section"]["classification"] == "FACT"
    assert b7.member_field_evidence["section"]["admitted"] is True
    assert b7.member_field_evidence["section_profile"]["classification"] == "FACT"
    assert b7.member_field_evidence["section_profile"]["admitted"] is True
    assert b7.member_field_evidence["length"]["value"] is None
    assert b7.member_field_evidence["length"]["status"] == "C_SEARCHED_NOT_FOUND"
    assert b7.member_field_evidence["quantity"]["status"] == "B_FOUND_UNRESOLVED"
    assert b7.member_field_evidence["grade"]["classification"] == "NOT_ESTABLISHED"
    assert b7.member_field_evidence["grid"]["sources"]
    assert b7.member_field_evidence["occurrence"]["confidence"]


def test_member_evidence_registers_are_written(m19):
    result, package = m19
    root = Path(package.output_dir) / "registers"
    for name in (
            "member-evidence-register.json",
            "member-evidence-unresolved.json",
            "member-drawing-eligibility.json"):
        assert (root / name).is_file()
    register = json.loads(
        (root / "member-evidence-register.json").read_text())
    assert register["member_count"] == 14
    assert len(register["records"]) == 14
    unresolved = json.loads(
        (root / "member-evidence-unresolved.json").read_text())
    assert unresolved["member_count"] == 14
    eligibility = json.loads(
        (root / "member-drawing-eligibility.json").read_text())
    assert eligibility["summary"]["review_drawings_supported"] == 0
    assert eligibility["summary"]["fabrication_drawings_supported"] == 0
    assert eligibility["summary"]["section_cards_possible"] == 5


# ======================================================================================
# 5. Drawing production
# ======================================================================================
def test_no_member_drawings_are_generated(m19):
    _, package = m19
    counts = package.manifest["counts"]
    assert counts["member_drawing_pdfs"] == 0
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    member_entries = [
        item for item in package.drawing_register if item.category == "MEMBER"]
    assert len(member_entries) == 14
    assert all(item.output_filename is None for item in member_entries)
    for item in member_entries:
        assert "missing length" in item.blockers
        assert "missing grade" in item.blockers
        assert "missing quantity" in item.blockers


def test_review_and_fabrication_member_eligibility_are_separate(m19):
    result, _ = m19
    for member in result.members:
        eligibility = member.drawing_eligibility
        assert eligibility["review_supported"] is False
        assert eligibility["fabrication_supported"] is False
        assert eligibility["section_card_possible"] is (
            member.section_profile_complete)
        assert eligibility["review_reasons"]
        assert eligibility["fabrication_reasons"]
    assert drawing_eligibility_mapping(result)["summary"] == {
        "review_drawings_supported": 0,
        "fabrication_drawings_supported": 0,
        "section_cards_possible": 5,
    }


def test_unresolved_member_fields_are_explicit(m19):
    result, _ = m19
    for member in result.members:
        assert member.unresolved_member_fields
        assert "length" in member.unresolved_member_fields
        assert "quantity" in member.unresolved_member_fields
        assert "grade" in member.unresolved_member_fields
        if not member.section_profile_complete:
            assert "section_profile" in member.unresolved_member_fields
    assert unresolved_register_mapping(result)["member_count"] == 14


# ======================================================================================
# 6. QA, manifests and preservation
# ======================================================================================
def test_qa_and_unresolved_register_carry_member_evidence(m19):
    _, package = m19
    qa_codes = [item.code for item in package.qa]
    assert qa_codes.count("MEMBER_EVIDENCE_UNRESOLVED") == 14
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    codes = [item["code"] for item in unresolved["records"]]
    assert codes.count("MEMBER_EVIDENCE_UNRESOLVED") == 14
    assert unresolved["count"] == len(unresolved["records"])


def test_manifest_checksums_and_pdf_preservation(m19):
    _, package = m19
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 78
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m18_manifest = json.loads((M18_PACKAGE / "package-manifest.json").read_text())
    m18_pdfs = {
        item["path"]: item["sha256"]
        for item in m18_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m19_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m18_pdfs == m19_pdfs
    assert manifest["package_id"] == m18_manifest["package_id"]


def test_release_gates_are_preserved(m19):
    _, package = m19
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_source_register_contains_only_design_sources(m19):
    _, package = m19
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "source-revision-register.json").read_text())
    assert len(register["sources"]) == 3
    assert all(item["included"] for item in register["sources"])
    assert {item["role"] for item in register["sources"]} == {
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}


def test_component_and_connection_outputs_are_intact(m19):
    _, package = m19
    counts = package.manifest["counts"]
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first, first_package = _build_m19_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)
    second, second_package = _build_m19_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)
    assert first.as_mapping() == second.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]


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
