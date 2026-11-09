"""M17 — AUTONOMOUS COMPONENT AND PART EVIDENCE CLOSURE.

Focused tests over the real Sarsfield M16 package, the 16 admitted components and the
admitted S401/S402 detail evidence. No database, Storage, network, secret, prohibited
fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m17-component.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m17-component-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    M17EvidenceRefused,
    augment_inventory_with_m17,
    build_m17_result,
    load_component_observations,
    write_m17_registers,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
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
    _build_m14_package,
    _inputs as _m14_inputs,
)
from tests.test_real_world_m15_member_geometry_material import (  # noqa: E402
    _build_m15_package,
)
from tests.test_real_world_m16_member_occurrence_spatial import (  # noqa: E402
    _build_m16_package,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M16_PACKAGE = REPO / "artifacts" / "a006-m16-production-package"
DATE = datetime.date(2026, 11, 6)


def _build_m17_package(
    output: Path, *, m14, admission, recovery, m15_result, m16_result,
    m16_package,
):
    observations = load_component_observations(
        CAPTURES / "a006-design-m17-component-observations.json")
    blocked = [
        item.related_identity for item in m16_package.drawing_register
        if item.category == "CONNECTION" and item.output_filename is None]
    result = build_m17_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        parts=m16_package.package.parts,
        connections=m16_package.package.connections,
        candidates=m16_package.package.part_candidates,
        blocked_connection_ids=blocked,
        observations=observations,
        generated_on=DATE.isoformat(),
    )
    inputs = _m14_inputs()
    reconstruction = reconstruct_a006_assembly_for_project(
        "7801b2e5-8991-4283-90cf-731fda82c57d",
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
    )
    inventory = design_component_inventory_for_project(
        "7801b2e5-8991-4283-90cf-731fda82c57d",
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        reconstruction=reconstruction,
    )
    inventory = augment_component_inventory(inventory, recovery)
    inventory = augment_inventory_with_m17(inventory, result)
    write_admission_registers(output, admission)
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, result)
    package = build_project_package(
        "7801b2e5-8991-4283-90cf-731fda82c57d", output,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(recovery)),
        recoveries=(
            tuple(inputs["recoveries"])
            + component_recovery_records(recovery)),
        connection_applicability=recovery.connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return result, package, inventory


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m17-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m17-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m17-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m17-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m17(tmp_path_factory, m14, m15, m16):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    m16_result, m16_package = m16
    output = tmp_path_factory.mktemp("m17-package")
    result, package, inventory = _build_m17_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    return result, package, inventory, m16_package


# ======================================================================================
# 1. Component matrix and geometry
# ======================================================================================
def test_component_matrix_covers_all_16_parts(m17):
    result, package, _, _ = m17
    assert len(result.matrices) == 16
    assert {item.part_id for item in result.matrices} == {
        f"SS-PT-{index:04d}" for index in range(1, 17)}
    assert len(package.package.parts) == 16
    assert result.summary["component_count"] == 16


def test_geometry_recovery_is_specific_and_provenanced(m17):
    result, package, _, _ = m17
    by_part = {item.part_id: item for item in result.geometry}
    assert by_part["SS-PT-0010"].recovered_fields == {"outline_length_mm": 145}
    assert "35 + 75 + 35 = 145" in by_part["SS-PT-0010"].evidence_text
    assert by_part["SS-PT-0008"].recovered_fields == {
        "outline_width_mm": 70, "outline_thickness_mm": 10}
    assert by_part["SS-PT-0008"].original_fields["outline_thickness_mm"] == 13
    parts = {item.part_id: item for item in package.package.parts}
    assert parts["SS-PT-0010"].outline_length_mm == 145
    assert parts["SS-PT-0010"].outline_width_mm is None
    assert parts["SS-PT-0008"].outline_width_mm == 70
    assert parts["SS-PT-0008"].outline_thickness_mm == 10
    assert parts["SS-PT-0008"].outline_length_mm is None
    # 35/S102 prints 90x45 but no thickness; no full outline is invented.
    assert parts["SS-PT-0011"].outline_length_mm is None
    assert parts["SS-PT-0011"].outline_width_mm == 90
    assert parts["SS-PT-0011"].outline_thickness_mm == 12


def test_weld_and_bolt_evidence(m17):
    result, package, _, _ = m17
    parts = {item.part_id: item for item in package.package.parts}
    for part_id, requirement in (
            ("SS-PT-0007", "6mm fillet weld"),
            ("SS-PT-0008", "6mm fillet weld"),
            ("SS-PT-0010", "6mm fillet weld"),
            ("SS-PT-0011", "6mm fillet weld all round"),
            ("SS-PT-0013", "6mm fillet weld")):
        assert parts[part_id].weld_evidence["requirement"] == requirement
    assert parts["SS-PT-0011"].bolt_quantity == 2
    assert parts["SS-PT-0011"].bolt_size == "M12"
    assert parts["SS-PT-0011"].bolt_grade == "4.6/S"
    assert result.summary["weld_evidence_recovered"] == 5
    assert result.summary["bolt_quantity_recovered"] == 1


def test_bolt_diameter_is_not_a_hole_diameter(m17):
    result, package, _, _ = m17
    for part in package.package.parts:
        if part.hole_diameter_mm is not None:
            assert part.hole_diameter_mm >= 0
        # M17 never promotes M12/M16/M20 to a hole diameter.
        assert part.hole_diameter_mm is None or isinstance(
            part.hole_diameter_mm, (int, float))
    for part_id in ("SS-PT-0002", "SS-PT-0007", "SS-PT-0008",
                    "SS-PT-0010", "SS-PT-0011", "SS-PT-0013"):
        assert package.package.parts[
            int(part_id.split("-")[-1]) - 1].hole_diameter_mm is None
    matrix = {item.part_id: item for item in result.matrices}
    for part_id in ("SS-PT-0002", "SS-PT-0008", "SS-PT-0010"):
        assert matrix[part_id].cells["hole_diameter"].status == "E_NOT_ESTABLISHED"


def test_material_grade_is_not_assumed(m17):
    result, package, _, _ = m17
    for part in package.package.parts:
        assert part.material_grade is None
    for item in result.matrices:
        assert item.cells["material"].status == "E_NOT_ESTABLISHED"


# ======================================================================================
# 2. Candidates, occurrence and quantity
# ======================================================================================
def test_candidate_reconciliation(m17):
    result, _, _, _ = m17
    by_candidate = {item.candidate_id: item for item in result.candidates}
    assert by_candidate["SS-PC-0001"].status == (
        "ALREADY_REPRESENTED_BY_ADMITTED_PART")
    assert by_candidate["SS-PC-0001"].represented_by_part_id == "SS-PT-0015"
    assert by_candidate["SS-PC-0003"].status == (
        "ALREADY_REPRESENTED_BY_ADMITTED_PART")
    assert by_candidate["SS-PC-0003"].represented_by_part_id == "SS-PT-0016"
    assert by_candidate["SS-PC-0002"].status == (
        "DISTINCT_COMPONENT_INCOMPLETE_OUTLINE")
    assert by_candidate["SS-PC-0002"].represented_by_part_id is None
    assert result.summary["candidates_already_represented"] == 2
    assert result.summary["candidates_unresolved"] == 1


def test_component_occurrence_and_quantity_are_not_manufactured(m17):
    result, package, _, _ = m17
    by_part = {item.part_id: item for item in result.occurrences}
    assert by_part["SS-PT-0004"].occurrence_status == "PHYSICAL_COUNT_UNRESOLVED"
    assert by_part["SS-PT-0005"].occurrence_status == "PHYSICAL_COUNT_UNRESOLVED"
    for item in result.occurrences:
        assert item.confirmed_physical_occurrences == 0
        assert item.quantity is None
    for part in package.package.parts:
        assert part.quantity is None


def test_no_new_part_drawings_are_manufactured(m17):
    _, package, inventory, _ = m17
    counts = package.manifest["counts"]
    assert counts["part_drawing_pdfs"] == 6
    assert counts["blocked_drawing_entries"] == 32
    part_entries = [
        item for item in package.drawing_register
        if item.category == "PART"]
    blocked = [item for item in part_entries if item.output_filename is None]
    assert len(blocked) == 10
    assert inventory.review_allowed_count == 6
    for part_id in ("SS-PT-0008", "SS-PT-0010", "SS-PT-0011"):
        part = package.package.parts[
            int(part_id.split("-")[-1]) - 1]
        assert part.gate_c.get("allowed") is False


# ======================================================================================
# 3. Package, registers, QA and preservation
# ======================================================================================
def test_m17_registers_are_in_the_package_manifest(m17):
    _, package, _, _ = m17
    paths = {item["path"] for item in package.manifest["artifacts"]}
    for name in (
            "registers/member-section-admissions.json",
            "registers/cross-revision-reconciliation.json",
            "registers/member-geometry-recovery.json",
            "registers/material-grade-evidence.json",
            "registers/member-occurrence-quantity.json",
            "registers/connection-recovery.json",
            "registers/member-occurrence-register.json",
            "registers/member-spatial-evidence.json",
            "registers/member-coverage-matrix.json",
            "registers/cross-sheet-occurrence-relationships.json",
            "registers/component-evidence-matrix.json",
            "registers/component-geometry-recovery.json",
            "registers/component-fastener-weld-evidence.json",
            "registers/component-occurrence-quantity.json",
            "registers/component-candidate-reconciliation.json",
            "registers/component-connection-impact.json"):
        assert name in paths, name
    assert len(package.manifest["artifacts"]) == 75


def test_package_pdf_preservation_and_qa_changes(m17):
    _, package, _, m16_package = m17
    m16_manifest = json.loads(
        (M16_PACKAGE / "package-manifest.json").read_text())
    m16_pdfs = {
        item["path"]: item["sha256"]
        for item in m16_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m17_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m16_pdfs == m17_pdfs
    assert package.manifest["counts"]["part_drawing_pdfs"] == 6
    assert package.manifest["counts"]["connection_drawing_pdfs"] == 21
    assert package.manifest["counts"]["member_drawing_pdfs"] == 0
    assert package.manifest["counts"]["qa_issues"] < 700
    codes = [item.code for item in package.qa]
    assert codes.count("QA_MISSING_DIMENSION") == 46
    assert codes.count("QA_MISSING_WELD_EVIDENCE") == 35
    assert codes.count("QA_MISSING_FASTENER_EVIDENCE") == 9


def test_part_schedules_reflect_m17_evidence(m17):
    _, package, _, _ = m17
    rows = {
        row["part_id"]: row
        for row in package.schedules["plate_schedule"]}
    assert rows["SS-PT-0008"]["width_mm"] == 70
    assert rows["SS-PT-0008"]["thickness_mm"] == 10
    assert rows["SS-PT-0010"]["length_mm"] == 145
    assert rows["SS-PT-0011"]["quantity"] is None
    assert rows["SS-PT-0007"]["missing_fields"]
    # The part schedule is generated from the updated inventory, so the weld evidence is
    # visible in the package part record; the raw schedule does not carry a weld column.
    parts = {item.part_id: item for item in package.package.parts}
    assert parts["SS-PT-0007"].weld_evidence is not None
    assert parts["SS-PT-0013"].weld_evidence is not None


def test_connection_impact_is_none(m17):
    result, _, _, _ = m17
    assert len(result.connections) == 5
    assert all(not item.changed_by_m17 for item in result.connections)
    assert result.summary["connections_newly_supported"] == 0


def test_m15_and_m16_registers_are_preserved(m17):
    _, package, _, _ = m17
    root = Path(package.output_dir) / "registers"
    admission = json.loads(
        (root / "member-section-admissions.json").read_text())
    assert admission["newly_admitted_count"] == 6
    cross = json.loads(
        (root / "cross-revision-reconciliation.json").read_text())
    assert cross["record_count"] == 7
    coverage = json.loads((root / "member-coverage-matrix.json").read_text())
    assert coverage["summary"]["d_not_adequately_examined"] == 0


def test_release_gates_are_preserved(m17):
    _, package, _, _ = m17
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


# ======================================================================================
# 4. Provenance, source role and determinism
# ======================================================================================
def test_component_observation_provenance():
    observations = load_component_observations(
        CAPTURES / "a006-design-m17-component-observations.json")
    assert observations
    for item in observations:
        assert item.source.get("content_sha256")
        assert len(str(item.source["content_sha256"])) == 64
        assert item.source.get("citation")
        assert item.source.get("page_number") >= 1
        assert item.evidence_text
        if item.region_px is not None:
            assert len(item.region_px) == 4


def test_source_role_is_refused():
    payload = {
        "schema": "steelspec-m17-component-observations-1",
        "observations": [{
            "observation_id": "synthetic-fab",
            "detail_reference": "FAB-1",
            "component_ids": ["SS-1"],
            "field": "outline_width_mm",
            "value": 100,
            "classification": "FACT",
            "confidence": "HIGH",
            "evidence_text": "A FAB page states a width.",
            "source": {
                "source_id": FABRICATION_COMPARISON_SOURCE_ID,
                "file_name": "FABS.pdf",
                "drawing_number": "FAB-044",
                "page_number": 1,
                "revision": "2",
                "citation": "FABS.pdf FAB-044 page 1 rev 2",
            },
        }],
    }
    path = Path("/tmp/m17-synthetic-refused.json")
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(M17EvidenceRefused) as excinfo:
        load_component_observations(path)
    assert excinfo.value.code == "M17_REFUSED_SOURCE_ROLE"


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    m16_result, m16_package = m16
    first, first_package, _ = _build_m17_package(
        tmp_path / "first", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    second, second_package, _ = _build_m17_package(
        tmp_path / "second", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    assert first.as_mapping() == second.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]
