"""M22 — WHOLE-PROJECT COMPLETENESS AND EVIDENCE CLOSURE.

Focused tests over the real Sarsfield M21 package and admitted M20/M21 evidence. No
database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m22-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m22-integration-placeholder-not-a-credential")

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
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
    write_m19_registers,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_geometry_reconstruction import (  # noqa: E402
    build_project_spatial_model,
    reconstruct_relationships_and_assemblies,
    recover_member_geometry,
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
M21_PACKAGE = REPO / "artifacts" / "a006-m21-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m22-recovery" /
    "pre-existing-dirty-baseline.json")


def _build_m22_package(output: Path, *, m14, m15, m16):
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
    inputs = _m14_inputs()
    output.mkdir(parents=True, exist_ok=True)
    write_admission_registers(output, m14[1])
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m18_result)
    write_m19_registers(output, m19_result)
    write_m20_registers(output, m20_result)
    write_m21_registers(output, m21_result)
    write_m22_registers(output, m22_result)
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
        completeness_evidence=completeness_evidence_mapping(m22_result),
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m19_result, m20_result, m21_result, m22_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m22-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m22-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m22-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m22-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m22(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m22-package") / "package"
    return _build_m22_package(output, m14=m14, m15=m15, m16=m16)


def _schedule(package):
    return {
        row["connection_id"]: row
        for row in package.schedules["connection_schedule"]}


def _bom(package):
    return {row.steel_spec_id: row for row in package.bom}


# ======================================================================================
# 1. M21 graph integrity and confidence contract
# ======================================================================================
def test_m21_graph_is_preserved_and_confidence_is_normalised(m22):
    _, _, m21_result, _, _ = m22
    assert len(m21_result.nodes) == 56
    assert len(m21_result.relationships) == 38
    assert m21_result.summary["classification_counts"] == {
        "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}
    assert m21_result.summary["confidence_counts"] == {
        "HIGH": 22, "MEDIUM": 14, "LOW": 2}
    for relationship in m21_result.relationships:
        assert relationship.confidence in (
            "HIGH", "MEDIUM", "LOW", "NOT_STATED")
    numeric = next(
        item for item in m21_result.relationships
        if item.relationship_id == "SS-REL-71A6771972")
    assert numeric.confidence_raw == 72
    assert numeric.confidence == "HIGH"
    contract = m21_result.summary["confidence_contract"]
    assert contract["values"] == ["HIGH", "MEDIUM", "LOW", "NOT_STATED"]


# ======================================================================================
# 2. Completeness entity and field counts
# ======================================================================================
def test_completeness_covers_every_entity(m22):
    _, _, _, result, _ = m22
    assert result.summary["entity_count"] == 57
    assert result.summary["member_count"] == 14
    assert result.summary["part_count"] == 16
    assert result.summary["connection_count"] == 26
    assert result.summary["assembly_entity_count"] == 1
    assert result.summary["field_count"] == 703
    assert result.summary["recovered_field_count"] == 258
    assert result.summary["remaining_field_count"] == 445
    assert result.summary["newly_recovered_field_count"] == 15
    assert len(result.entities) == 57
    assert len(result.recovered_fields) == 258
    assert len(result.remaining_fields) == 445


def test_remaining_fields_are_categorised(m22):
    _, _, _, result, _ = m22
    assert result.category_counts == {
        "C_NOT_ESTABLISHED_IN_SOURCE": 268,
        "D_ENGINEERING_DECISION": 177,
    }
    assert "A_RECOVERABLE_FROM_EXISTING_EVIDENCE" not in result.category_counts
    assert "B_DERIVABLE_FROM_COMPLETE_CHAIN" not in result.category_counts


# ======================================================================================
# 3. Evidence recovery
# ======================================================================================
def test_printed_plate_rectangles_are_complete(m22):
    _, _, _, result, _ = m22
    assert result.summary["plate_status_counts"] == {
        "COMPLETE_FROM_COMPONENT": 1,
        "COMPLETE_PRINTED": 2,
        "INCOMPLETE": 7,
        "NO_PLATE_RECORD": 13,
        "PARTIAL": 3,
    }
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "CONNECTION"}
    for connection_id, expected in (
            ("SS-CX-0005", {"width_mm": 250, "depth_mm": 90, "thickness_mm": 10}),
            ("SS-CX-0009", {"width_mm": 200, "depth_mm": 80, "thickness_mm": 8})):
        field = next(
            item for item in by_entity[connection_id].fields
            if item.field == "plate_1_geometry")
        assert field.value == expected
        assert field.status == "COMPLETE_PRINTED"
        assert field.classification == "FACT"
        assert field.newly_recovered is True


def test_component_plate_geometry_is_recovered(m22):
    _, _, _, result, _ = m22
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "CONNECTION"}
    field = next(
        item for item in by_entity["SS-CX-0020"].fields
        if item.field == "plate_1_geometry")
    assert field.value == {"length_mm": 240}
    assert field.status == "COMPLETE_FROM_COMPONENT"
    assert field.classification == "DERIVED"
    assert "SS-PT-0016" in field.note
    field = next(
        item for item in by_entity["SS-CX-0024"].fields
        if item.field == "plate_2_geometry")
    assert field.value == {"length_mm": 350, "width_mm": 250}
    assert field.status == "COMPLETE_FROM_COMPONENT"
    partial = next(
        item for item in by_entity["SS-CX-0011"].fields
        if item.field == "plate_1_partial_geometry")
    assert partial.value == {"inplane_dimension_mm": 70}
    assert partial.status == "PARTIAL_COMPONENT_EVIDENCE"
    partial = next(
        item for item in by_entity["SS-CX-0016"].fields
        if item.field == "plate_1_partial_geometry")
    assert partial.value == {"inplane_dimension_mm": 145}


def test_component_weld_evidence_is_recovered(m22):
    _, _, _, result, _ = m22
    assert result.summary["weld_status_counts"] == {
        "COMPONENT_EVIDENCE_AVAILABLE": 8,
        "NOT_STATED_NOT_NO_WELD": 16,
        "PRINTED_REQUIREMENT": 2,
    }
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "CONNECTION"}
    for connection_id, requirement in (
            ("SS-CX-0003", "D12 STA - 400 CRS, PLUG WELD TO FLANGE / D12 ALONG"),
            ("SS-CX-0010", "6mm fillet weld"),
            ("SS-CX-0020", "6 FWAR"),
            ("SS-CX-0024", "6mm fillet weld")):
        field = next(
            item for item in by_entity[connection_id].fields
            if item.field == "weld_requirement")
        assert requirement in field.value
        assert field.classification == "FACT"
        assert field.newly_recovered is True
    four = next(
        item for item in by_entity["SS-CX-0004"].fields
        if item.field == "weld_requirement_detail")
    assert four.newly_recovered is True
    # A missing weld call-out is never reported as NO_WELD.
    missing = next(
        item for item in by_entity["SS-CX-0001"].fields
        if item.field == "weld_requirement")
    assert missing.status == "NOT_STATED_NOT_NO_WELD"
    assert "not NO_WELD" in missing.note


def test_bolt_conflicts_are_not_promoted(m22):
    _, _, _, result, _ = m22
    assert result.summary["bolt_status_counts"] == {
        "COMPLETE_PRINTED": 10,
        "COMPONENT_EVIDENCE_AVAILABLE": 3,
        "CONFLICTED": 3,
        "INCOMPLETE": 4,
        "NOT_STATED": 6,
    }
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "CONNECTION"}
    for connection_id in ("SS-CX-0006", "SS-CX-0017", "SS-CX-0024"):
        conflict = next(
            item for item in by_entity[connection_id].fields
            if item.field == "bolt_group_conflict")
        assert conflict.status == "CONFLICTED"
        assert conflict.classification == "UNRESOLVED"


# ======================================================================================
# 4. No invented facts
# ======================================================================================
def test_member_lengths_quantities_and_grades_remain_null(m22):
    _, _, _, result, package = m22
    for member in package.package.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "MEMBER"}
    for entity in by_entity.values():
        for field_name in ("length", "quantity", "grade"):
            field = next(
                item for item in entity.fields if item.field == field_name)
            assert field.value is None
            assert field.recovered is False


def test_part_grade_quantity_and_holes_remain_unresolved(m22):
    _, _, _, result, package = m22
    for part in package.package.parts:
        assert part.material_grade is None
        assert part.quantity is None
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "PART"}
    for entity in by_entity.values():
        grade = next(
            item for item in entity.fields if item.field == "material_grade")
        assert grade.recovered is False
        quantity = next(
            item for item in entity.fields if item.field == "quantity")
        assert quantity.recovered is False
        hole = next(
            item for item in entity.fields if item.field == "hole_diameter_mm")
        assert hole.recovered is False


def test_connection_hole_geometry_is_never_invented(m22):
    _, _, _, result, _ = m22
    by_entity = {
        item.entity_id: item for item in result.entities
        if item.entity_type == "CONNECTION"}
    for entity in by_entity.values():
        hole = next(
            item for item in entity.fields if item.field == "hole_geometry")
        assert hole.status == "NOT_ESTABLISHED"
        assert hole.classification == "NOT_ESTABLISHED"
        assert hole.recovered is False


# ======================================================================================
# 5. Package integration
# ======================================================================================
def test_connection_schedule_carries_completeness(m22):
    _, _, _, _, package = m22
    schedule = _schedule(package)
    assert schedule["SS-CX-0005"]["completeness"]["plate_geometry_status"] == (
        "COMPLETE_PRINTED")
    assert schedule["SS-CX-0020"]["completeness"]["plate_geometry_status"] == (
        "COMPLETE_FROM_COMPONENT")
    assert schedule["SS-CX-0020"]["completeness"]["weld_evidence_status"] == (
        "COMPONENT_EVIDENCE_AVAILABLE")
    assert schedule["SS-CX-0024"]["completeness"]["bolt_group_status"] == (
        "CONFLICTED")
    assert schedule["SS-CX-0011"]["completeness"]["plate_geometry_status"] == (
        "PARTIAL")
    for row in schedule.values():
        assert "completeness" in row
        assert row["completeness"]["hole_geometry_status"] == "NOT_ESTABLISHED"


def test_bom_rows_carry_completeness(m22):
    _, _, _, _, package = m22
    bom = _bom(package)
    b15 = next(
        row for row in bom.values() if row.source_mark == "B15")
    assert b15.completeness_status == "INCOMPLETE"
    assert b15.remaining_field_count > 0
    part = bom["SS-PT-0008"]
    assert part.completeness_status == "INCOMPLETE"
    assert part.remaining_field_count > 0
    for row in package.bom:
        if row.steel_spec_id.startswith(("SS-M-", "SS-PT-")):
            assert row.completeness_status in ("COMPLETE", "INCOMPLETE")


def test_completeness_registers_are_written(m22):
    _, _, _, result, package = m22
    root = Path(package.output_dir) / "registers"
    completeness_path = root / "whole-project-completeness-register.json"
    closure_path = root / "evidence-closure-register.json"
    assert completeness_path.is_file()
    assert closure_path.is_file()
    completeness = json.loads(completeness_path.read_text())
    assert completeness["entity_count"] == 57
    assert completeness["recovered_field_count"] == 258
    assert completeness["remaining_field_count"] == 445
    closure = json.loads(closure_path.read_text())
    assert len(closure["newly_recovered_fields"]) == 15
    assert closure["category_counts"] == result.category_counts
    assert closure["confidence_contract"]["values"] == [
        "HIGH", "MEDIUM", "LOW", "NOT_STATED"]


# ======================================================================================
# 6. QA, manifest and preservation
# ======================================================================================
def test_qa_and_unresolved_changes(m22):
    _, _, _, _, package = m22
    codes = [item.code for item in package.qa]
    assert codes.count("EVIDENCE_CLOSURE_RECOVERED") == 1
    assert codes.count("EVIDENCE_CLOSURE_UNRESOLVED") == 1
    assert len(package.qa) == 713
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 136
    assert [item["code"] for item in unresolved["records"]].count(
        "EVIDENCE_CLOSURE_UNRESOLVED") == 1


def test_manifest_and_pdfs_are_preserved(m22):
    _, _, _, _, package = m22
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 85
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m21_manifest = json.loads(
        (M21_PACKAGE / "package-manifest.json").read_text())
    m21_pdfs = {
        item["path"]: item["sha256"]
        for item in m21_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m22_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m21_pdfs == m22_pdfs
    assert manifest["package_id"] == m21_manifest["package_id"]


def test_m18_to_m21_outputs_are_preserved(m22):
    _, _, _, _, package = m22
    counts = package.manifest["counts"]
    assert counts["admitted_parts"] == 16
    assert counts["steel_candidate_members"] == 14
    assert counts["connections"] == 26
    assert counts["assemblies"] == 0
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["member_drawing_pdfs"] == 0
    assert counts["assembly_drawing_pdfs"] == 0
    root = Path(package.output_dir) / "registers"
    for name in (
            "member-evidence-register.json",
            "connection-evidence-register.json",
            "structural-relationship-register.json",
            "assembly-reconstruction-register.json"):
        assert (root / name).is_file()
    drawing = json.loads((root / "drawing-register.json").read_text())
    entries = drawing.get("entries") or drawing.get("records") or []
    assert any(item.get("relationship_ids") for item in entries)


def test_drawing_eligibility_is_unchanged(m22):
    _, _, _, result, package = m22
    counts = package.manifest["counts"]
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    assert result.summary["connection_review_drawing_count"] == 21
    assert result.summary["connection_fabrication_drawing_count"] == 0
    assert result.summary["assembly_confirmed_count"] == 0


def test_release_gates_are_preserved(m22):
    _, _, _, _, package = m22
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    first = _build_m22_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)
    second = _build_m22_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)
    assert first[3].as_mapping() == second[3].as_mapping()
    assert first[4].manifest["counts"] == second[4].manifest["counts"]
    assert [item["sha256"] for item in first[4].manifest["artifacts"]] == [
        item["sha256"] for item in second[4].manifest["artifacts"]]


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
