"""M23 — AUTONOMOUS ENGINEERING-DECISION BOUNDARY AND EVIDENCE RESOLUTION.

Focused tests over the real Sarsfield M22 decision fields and package. No database,
Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m23-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-integration-placeholder-not-a-credential")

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
M22_PACKAGE = REPO / "artifacts" / "a006-m22-production-package"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m23-recovery" /
    "pre-existing-dirty-baseline.json")


def _build_m23_package(output: Path, *, m14, m15, m16):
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
        completeness_evidence=completeness_evidence_mapping(
            m23_result.completeness),
        decision_evidence=decision_evidence_mapping(m23_result),
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m19_result, m20_result, m21_result, m22_result, m23_result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m23-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m23-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m23-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m23-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m23(tmp_path_factory, m14, m15, m16):
    output = tmp_path_factory.mktemp("m23-package") / "package"
    return _build_m23_package(output, m14=m14, m15=m15, m16=m16)


def _schedule(package):
    return {
        row["connection_id"]: row
        for row in package.schedules["connection_schedule"]}


# ======================================================================================
# 1. Decision boundary
# ======================================================================================
def test_all_177_decision_fields_are_re_examined(m23):
    _, _, _, _, result, _ = m23
    assert len(result.decision_fields) == 177
    assert result.summary["decision_field_count"] == 177
    assert result.class_counts == {
        "C_CONNECTED_ADMITTED_EVIDENCE": 3,
        "C_NOT_ESTABLISHED_IN_SOURCE": 77,
        "D_GENUINE_ENGINEERING_DECISION": 97,
    }
    assert result.summary["resolved_count"] == 3
    assert result.summary["resolved_derived_count"] == 3
    assert result.summary["resolved_fact_count"] == 0
    assert result.summary["reclassified_to_c_count"] == 77
    assert result.summary["remaining_engineering_decision_count"] == 97
    keys = {(item.entity_id, item.field) for item in result.decision_fields}
    assert len(keys) == 177


def test_three_decisions_are_resolved_from_component_evidence(m23):
    _, _, _, _, result, _ = m23
    resolved = {item.entity_id: item for item in result.resolved_fields}
    assert set(resolved) == {"SS-CX-0006", "SS-CX-0012", "SS-CX-0021"}
    expected = {
        "SS-CX-0006": ("SS-PT-0003", 250, 90, 10),
        "SS-CX-0012": ("SS-PT-0001", 180, 70, 8),
        "SS-CX-0021": ("SS-PT-0015", 150, 80, 6),
    }
    for connection_id, (part_id, length, width, thickness) in expected.items():
        item = resolved[connection_id]
        assert item.field == "plate_geometry"
        assert item.m23_class == "C_CONNECTED_ADMITTED_EVIDENCE"
        assert item.resolved is True
        assert item.new_classification == "DERIVED"
        assert item.new_status == "COMPLETE_FROM_COMPONENT"
        assert item.method == "COMPONENT_ASSOCIATED_PLATE"
        assert item.source
        value = item.new_value
        assert value["part_id"] == part_id
        assert value["length_mm"] == length
        assert value["width_mm"] == width
        assert value["thickness_mm"] == thickness
        assert "engineer confirmation remains required" in value["note"]


def test_remaining_decisions_are_genuine_engineering_authority(m23):
    _, _, _, _, result, _ = m23
    remaining = [
        item for item in result.decision_fields
        if item.m23_class == "D_GENUINE_ENGINEERING_DECISION"]
    assert len(remaining) == 97
    fields = [item.field for item in remaining]
    assert fields.count("engineering_approval") == 26
    assert fields.count("applicable_members") == 18
    assert fields.count("grid") == 14
    assert fields.count("level") == 14
    assert fields.count("orientation") == 14
    assert fields.count("bolt_group_conflict") == 3
    assert fields.count("confirmed_membership") == 1
    assert all(item.reason for item in remaining)


def test_reclassified_fields_are_missing_source_not_decisions(m23):
    _, _, _, _, result, _ = m23
    reclassified = [
        item for item in result.decision_fields
        if item.m23_class == "C_NOT_ESTABLISHED_IN_SOURCE" and not item.resolved]
    assert len(reclassified) == 77
    fields = [item.field for item in reclassified]
    assert fields.count("drawing_eligibility") == 28
    assert fields.count("bolt_group") == 13
    assert fields.count("applicable_connections") == 8
    assert fields.count("associated_members") == 10
    assert fields.count("plate_geometry") == 18
    assert all("missing source evidence" in item.reason or
               "not by an engineering decision" in item.reason or
               "not an engineering decision" in item.reason or
               "Blocked by" in item.reason
               for item in reclassified)


# ======================================================================================
# 2. Completeness and graph preservation
# ======================================================================================
def test_completeness_is_updated(m23):
    _, _, _, _, result, _ = m23
    completeness = result.completeness
    assert len(completeness.recovered_fields) == 261
    assert len(completeness.remaining_fields) == 442
    assert completeness.summary["field_count"] == 703
    assert completeness.summary["newly_recovered_field_count"] == 18
    assert completeness.category_counts == {
        "C_NOT_ESTABLISHED_IN_SOURCE": 345,
        "D_ENGINEERING_DECISION": 97,
    }
    assert completeness.summary["plate_status_counts"] == {
        "COMPLETE_FROM_COMPONENT": 4,
        "COMPLETE_PRINTED": 2,
        "INCOMPLETE": 7,
        "NO_PLATE_RECORD": 10,
        "PARTIAL": 3,
    }


def test_m21_graph_is_preserved(m23):
    _, _, m21_result, _, result, _ = m23
    assert len(m21_result.nodes) == 56
    assert len(m21_result.relationships) == 38
    assert result.summary["graph_node_count"] == 56
    assert result.summary["graph_relationship_count"] == 38
    assert result.summary["graph_classification_counts"] == {
        "DERIVED": 1, "FACT": 34, "UNRESOLVED": 3}
    assert result.confidence_contract["values"] == [
        "HIGH", "MEDIUM", "LOW", "NOT_STATED"]
    assert all(
        item.confidence in ("HIGH", "MEDIUM", "LOW", "NOT_STATED")
        for item in m21_result.relationships)


# ======================================================================================
# 3. Package integration
# ======================================================================================
def test_connection_schedule_reflects_resolutions(m23):
    _, _, _, _, _, package = m23
    schedule = _schedule(package)
    expected = {
        "SS-CX-0006": (250, 90, 10),
        "SS-CX-0012": (180, 70, 8),
        "SS-CX-0021": (150, 80, 6),
    }
    for connection_id, (length, width, thickness) in expected.items():
        completeness = schedule[connection_id]["completeness"]
        assert completeness["plate_geometry_status"] == (
            "COMPLETE_FROM_COMPONENT")
        recovered = completeness["recovered_values"]["plate_geometry"]
        assert recovered["value"]["length_mm"] == length
        assert recovered["value"]["width_mm"] == width
        assert recovered["value"]["thickness_mm"] == thickness
        assert recovered["classification"] == "DERIVED"
        assert recovered["source"]
        assert recovered["method"] == "COMPONENT_ASSOCIATED_PLATE"
    assert schedule["SS-CX-0025"]["completeness"][
        "plate_geometry_status"] == "NO_PLATE_RECORD"


def test_registers_are_written(m23):
    _, _, _, _, result, package = m23
    root = Path(package.output_dir) / "registers"
    decision = root / "engineering-decision-boundary-register.json"
    completeness = root / "whole-project-completeness-register.json"
    closure = root / "evidence-closure-register.json"
    assert decision.is_file()
    assert completeness.is_file()
    assert closure.is_file()
    data = json.loads(decision.read_text())
    assert data["decision_field_count"] == 177
    assert data["class_counts"] == result.class_counts
    assert len(data["resolved_fields"]) == 3
    assert len(data["reclassified_to_c_fields"]) == 77
    assert len(data["remaining_engineering_decisions"]) == 97
    assert len(data["fields"]) == 177
    updated = json.loads(completeness.read_text())
    assert updated["recovered_field_count"] == 261
    assert updated["remaining_field_count"] == 442


def test_qa_and_unresolved_changes(m23):
    _, _, _, _, _, package = m23
    codes = [item.code for item in package.qa]
    assert codes.count("DECISION_FIELD_RESOLVED") == 1
    assert codes.count("DECISION_FIELD_RECLASSIFIED") == 1
    assert codes.count("ENGINEERING_DECISION_REQUIRED") == 1
    assert len(package.qa) == 716
    unresolved = json.loads(
        (Path(package.output_dir) / "registers" /
         "unresolved-engineering-register.json").read_text())
    assert unresolved["count"] == 137
    assert [item["code"] for item in unresolved["records"]].count(
        "ENGINEERING_DECISION_REQUIRED") == 1


def test_manifest_and_pdfs_are_preserved(m23):
    _, _, _, _, _, package = m23
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 86
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m22_manifest = json.loads(
        (M22_PACKAGE / "package-manifest.json").read_text())
    m22_pdfs = {
        item["path"]: item["sha256"]
        for item in m22_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m23_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m22_pdfs == m23_pdfs
    assert manifest["package_id"] == m22_manifest["package_id"]


def test_drawing_eligibility_is_unchanged(m23):
    _, _, _, _, _, package = m23
    counts = package.manifest["counts"]
    assert counts["part_drawing_pdfs"] == 6
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["member_drawing_pdfs"] == 0
    assert counts["assembly_drawing_pdfs"] == 0
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30


def test_m18_to_m22_outputs_are_preserved(m23):
    _, _, _, _, _, package = m23
    counts = package.manifest["counts"]
    assert counts["admitted_parts"] == 16
    assert counts["steel_candidate_members"] == 14
    assert counts["connections"] == 26
    assert counts["assemblies"] == 0
    root = Path(package.output_dir) / "registers"
    for name in (
            "member-evidence-register.json",
            "connection-evidence-register.json",
            "structural-relationship-register.json",
            "assembly-reconstruction-register.json",
            "engineering-decision-boundary-register.json"):
        assert (root / name).is_file()


def test_release_gates_are_preserved(m23):
    _, _, _, _, _, package = m23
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
    first = _build_m23_package(
        tmp_path / "first", m14=m14, m15=m15, m16=m16)
    second = _build_m23_package(
        tmp_path / "second", m14=m14, m15=m15, m16=m16)
    assert first[4].as_mapping() == second[4].as_mapping()
    assert first[5].manifest["counts"] == second[5].manifest["counts"]
    assert [item["sha256"] for item in first[5].manifest["artifacts"]] == [
        item["sha256"] for item in second[5].manifest["artifacts"]]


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
