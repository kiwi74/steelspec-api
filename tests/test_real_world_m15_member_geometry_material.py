"""M15 — AUTONOMOUS MEMBER GEOMETRY AND MATERIAL RECOVERY.

Focused tests over the real Sarsfield M14 package and admitted design-source captures. No
database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m15-geometry.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m15-geometry-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    component_recovery_records,
    geometry_observations_for_package,
    load_authoritative_structural_pages,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.designation_section_profile import (  # noqa: E402
    profile_from_designation,
)
from app.cad_engine.drawing_production_engine import _section_profile  # noqa: E402
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    BLOCKED_CONNECTION_IDS,
    STATUS_A,
    STATUS_B,
    STATUS_C,
    STATUS_D,
    M15EvidenceRefused,
    build_m15_result,
    load_visual_observations,
    write_m15_registers,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    section_admissions_mapping,
    write_admission_registers,
)
from tests.test_real_world_m14_evidence_admission import (  # noqa: E402
    _build_m14_package,
    _inputs as _m14_inputs,
)
from tests.test_real_world_m13_autonomous_design_evidence_recovery import (  # noqa: E402
    _build_package as _build_m13_package,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M14_PACKAGE = REPO / "artifacts" / "a006-m14-production-package"
DATE = datetime.date(2026, 11, 6)
PRIORITY = ("B12", "B15", "B16", "B6", "C1", "B17")


def _build_m15_package(output: Path, *, m14, admission, recovery):
    inputs = _m14_inputs()
    pages = load_authoritative_structural_pages(CAPTURES)
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    visual = load_visual_observations(
        CAPTURES / "a006-design-m15-visual-observations.json")
    prior = json.loads(
        (REPO / "artifacts" / "m156h7-member-takeoff" /
         "member_occurrence_takeoff.json").read_text())
    result = build_m15_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        members=m14.package.members,
        connections=m14.package.connections,
        blocked_connection_ids=BLOCKED_CONNECTION_IDS,
        pages=pages,
        location_evidence=location,
        visual_observations=visual,
        prior_takeoff=prior,
        generated_on=DATE.isoformat(),
    )
    write_admission_registers(output, admission)
    write_m15_registers(output, result)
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
    return result, package


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m15-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m15-m14-model")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m15-package")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


# ======================================================================================
# 1. Evidence matrix and source gaps
# ======================================================================================
def test_matrix_covers_all_14_members(m15):
    result, _ = m15
    assert len(result.members) == 14
    assert {item.mark for item in result.members} == {
        "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
        "B15", "B16", "B17", "B3", "B6", "C1"}


def test_no_member_length_quantity_grade_or_position_is_recovered(m15):
    result, package = m15
    for item in result.members:
        assert item.length.status == STATUS_C
        assert item.quantity.status == STATUS_B
        assert item.grade.status == STATUS_C
        assert item.start_end.status == STATUS_C
        assert item.length.value is None
        assert item.quantity.value is None
        assert item.grade.value is None
        assert item.start_end.value is None
    for member in package.package.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
    assert result.summary["length_recovered"] == 0
    assert result.summary["quantity_recovered"] == 0
    assert result.summary["grade_recovered"] == 0
    assert result.summary["start_end_recovered"] == 0


def test_grid_and_level_witnesses_are_not_admitted(m15):
    result, package = m15
    by_mark = {item.mark: item for item in result.members}
    for mark in ("B5", "B6", "B8", "B14", "B16", "C1"):
        assert by_mark[mark].grid.status == STATUS_B, mark
        assert by_mark[mark].grid.value
    for mark in ("B1", "B2", "B3", "B7", "B12", "B15", "B17", "C2"):
        assert by_mark[mark].grid.status == STATUS_D, mark
    for item in result.members:
        assert item.level.status == STATUS_B
        assert item.level.value
    for mark in ("B5", "B6", "B14"):
        assert by_mark[mark].orientation.status == STATUS_B, mark
    for mark in ("B1", "B2", "B3", "B7", "B8", "B12", "B15", "B16",
                 "B17", "C1", "C2"):
        assert by_mark[mark].orientation.status == STATUS_D, mark
    for member in package.package.members:
        assert member.grid_reference is None
        assert member.level is None
        assert member.orientation is None


def test_quantity_is_not_derived_from_repeated_labels(m15):
    result, _ = m15
    by_mark = {item.mark: item for item in result.occurrences}
    assert by_mark["B5"].plan_label_occurrences == 1
    assert by_mark["B6"].plan_label_occurrences == 3
    assert by_mark["B14"].plan_label_occurrences == 1
    assert by_mark["B6"].candidate_physical_occurrences == 2
    for item in result.occurrences:
        assert item.quantity is None
        assert item.quantity_status == "QTY NOT ESTABLISHED"


def test_no_member_material_grade_is_assumed(m15):
    result, package = m15
    assert result.summary["member_grade_established"] == 0
    kinds = {item.kind for item in result.material_grade}
    assert "MATERIAL_STANDARD_NOTE" in kinds
    assert "BOLT_GRADE_NOTE" in kinds
    assert all(not item.is_steel_grade for item in result.material_grade)
    record = {
        item.evidence_id: item for item in result.material_grade}[
        "m15-a1-a3-steel-grade-search"]
    assert "no project-wide" in record.exact_text
    for member in package.package.members:
        assert member.grade is None


# ======================================================================================
# 2. Section profile capability
# ======================================================================================
def test_designation_profiles_are_derived_from_explicit_dimensions():
    profile, family = profile_from_designation("75x5 SHS")
    assert family == "SHS"
    assert profile["depth"] == 75
    assert profile["width"] == 75
    assert profile["wall_thickness"] == 5

    profile, family = profile_from_designation("200x100x5 RHJ")
    assert family == "RHS"
    assert profile["depth"] == 200
    assert profile["width"] == 100
    assert profile["wall_thickness"] == 5
    assert "RHJ" in profile["_basis"]

    assert profile_from_designation("250UC73") == (None, None)
    assert profile_from_designation("150UB18") == (None, None)


def test_section_profile_statuses_are_honest(m15):
    result, _ = m15
    by_mark = {item.mark: item for item in result.members}
    for mark in ("B7", "B12", "B16", "B17", "C1"):
        assert by_mark[mark].section_profile.status == STATUS_A, mark
    for mark in ("B2", "B6"):
        assert by_mark[mark].section_profile.status == STATUS_B, mark
    for mark in ("B14", "B5", "B8", "C2", "B15", "B1", "B3"):
        assert by_mark[mark].section_profile.status == STATUS_C, mark
    profile, _ = _section_profile("250x250x8 SHS")
    assert profile["depth"] == 250
    assert profile["wall_thickness"] == 8


def test_member_drawings_remain_blocked_after_profile_recovery(m15):
    _, package = m15
    counts = package.manifest["counts"]
    assert counts["member_drawing_pdfs"] == 0
    member_entries = [
        item for item in package.drawing_register
        if item.category == "MEMBER"]
    assert len(member_entries) == 14
    assert all(item.output_filename is None for item in member_entries)
    by_identity = {item.related_identity: item for item in member_entries}
    for member in package.package.members:
        blockers = by_identity[member.member_id].blockers
        assert any("missing length" in blocker for blocker in blockers)
        assert any("missing grade" in blocker for blocker in blockers)
        assert any("missing quantity" in blocker for blocker in blockers)
    for mark in ("B12", "B16", "B17", "C1"):
        member = next(
            item for item in package.package.members if item.source_mark == mark)
        blockers = by_identity[member.member_id].blockers
        assert "section profile not resolved" not in blockers


# ======================================================================================
# 3. Connections, registers and preservation
# ======================================================================================
def test_five_blocked_connections_remain_blocked(m15):
    result, package = m15
    assert len(result.connections) == 5
    assert result.summary["connection_newly_supported"] == 0
    by_id = {item.connection_id: item for item in result.connections}
    assert by_id["SS-CX-0022"].investigation == (
        "MEMBER_REINFORCEMENT_ONLY_NO_CONNECTION_PLATE")
    assert by_id["SS-CX-0023"].investigation == (
        "MEMBER_REINFORCEMENT_ONLY_NO_CONNECTION_PLATE")
    assert by_id["SS-CX-0025"].investigation == "NO_ADMITTED_ENGINEER_DETAIL"
    assert by_id["SS-CX-0026"].investigation == "DERIVED_MEMBER_ASSOCIATION_ONLY"
    assert "B15" in " ".join(by_id["SS-CX-0026"].recovered)
    assert by_id["SS-CX-0026"].newly_supported is False
    for item in result.connections:
        assert item.newly_supported is False
    blocked = [
        item for item in package.drawing_register
        if item.category == "CONNECTION" and item.output_filename is None]
    assert len(blocked) == 5


def test_m15_registers_are_in_the_package_manifest(m15):
    _, package = m15
    paths = {item["path"] for item in package.manifest["artifacts"]}
    for name in (
            "registers/member-section-admissions.json",
            "registers/cross-revision-reconciliation.json",
            "registers/member-geometry-recovery.json",
            "registers/material-grade-evidence.json",
            "registers/member-occurrence-quantity.json",
            "registers/connection-recovery.json"):
        assert name in paths, name
    assert len(package.manifest["artifacts"]) == 65


def test_m14_registers_and_revision_conflicts_are_preserved(m15):
    _, package = m15
    root = Path(package.output_dir)
    admission = json.loads(
        (root / "registers/member-section-admissions.json").read_text())
    assert admission["newly_admitted_count"] == 6
    assert admission["withheld_count"] == 2
    cross = json.loads(
        (root / "registers/cross-revision-reconciliation.json").read_text())
    assert cross["record_count"] == 7
    assert len(cross["qa_records_preserved"]) == 8
    qa_codes = [item.code for item in package.qa]
    assert qa_codes.count("QA_CONFLICTING_REVISION") == 7
    assert qa_codes.count("QA_REVISION_CONFLICT") == 1


def test_part_and_connection_pdfs_are_preserved_from_m14(m15):
    _, package = m15
    m14_manifest = json.loads(
        (M14_PACKAGE / "package-manifest.json").read_text())
    m14_pdfs = {
        item["path"]: item["sha256"]
        for item in m14_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m15_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m14_pdfs == m15_pdfs
    assert package.manifest["counts"]["part_drawing_pdfs"] == 6
    assert package.manifest["counts"]["connection_drawing_pdfs"] == 21


def test_release_gates_are_preserved(m15):
    _, package = m15
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    assert package.package.fabrication_ready is False


# ======================================================================================
# 4. Source role, determinism and M14 preservation
# ======================================================================================
def test_visual_evidence_source_role_is_refused():
    payload = {
        "schema": "steelspec-m15-design-evidence-1",
        "observations": [{
            "observation_id": "synthetic-fab",
            "kind": "MATERIAL_STANDARD_NOTE",
            "source": {
                "source_id": FABRICATION_COMPARISON_SOURCE_ID,
                "file_name": "FABS.pdf",
                "drawing_number": "FAB-044",
                "page_number": 1,
                "revision": "2",
                "citation": "FABS.pdf FAB-044 page 1 rev 2",
            },
            "exact_text": "A FAB page states a grade.",
        }],
    }
    path = Path("/tmp/m15-synthetic-refused.json")
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(M15EvidenceRefused) as excinfo:
        load_visual_observations(path)
    assert excinfo.value.code == "M15_REFUSED_SOURCE_ROLE"


def test_output_is_deterministic(tmp_path, m14):
    m14_package, admission, recovery = m14
    first, first_package = _build_m15_package(
        tmp_path / "first", m14=m14_package, admission=admission,
        recovery=recovery)
    second, second_package = _build_m15_package(
        tmp_path / "second", m14=m14_package, admission=admission,
        recovery=recovery)
    assert first.as_mapping() == second.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert first_package.manifest["drawing_register"] == (
        second_package.manifest["drawing_register"])
    assert first_package.manifest["schedules"] == second_package.manifest["schedules"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]
