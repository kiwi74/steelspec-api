"""M16 — AUTONOMOUS MEMBER OCCURRENCE AND SPATIAL EVIDENCE CLOSURE.

Focused tests over the real Sarsfield M15 package and the S100-S103 page-image witnesses.
No database, Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m16-spatial.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-spatial-placeholder-not-a-credential")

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
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_member_detail_associations,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    M16EvidenceRefused,
    STATUS_B,
    STATUS_C,
    build_m16_result,
    load_spatial_observations,
    write_m16_registers,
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
from tests.test_real_world_m15_member_geometry_material import (  # noqa: E402
    _build_m15_package,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M15_PACKAGE = REPO / "artifacts" / "a006-m15-production-package"
DATE = datetime.date(2026, 11, 6)


def _build_m16_package(output: Path, *, m14, admission, recovery, m15_result):
    inputs = _m14_inputs()
    observations = load_spatial_observations(
        CAPTURES / "a006-design-m16-spatial-observations.json")
    location = load_location_evidence(
        CAPTURES / "a006-design-member-location-evidence.json")
    associations = load_member_detail_associations(
        CAPTURES / "a006-design-member-detail-associations.json")
    prior = json.loads(
        (REPO / "artifacts" / "m156h7-member-takeoff" /
         "member_occurrence_takeoff.json").read_text())
    result = build_m16_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        m15=m15_result,
        observations=observations,
        location_evidence=location,
        associations=associations,
        h7_occurrences=prior.get("occurrences", ()),
        generated_on=DATE.isoformat(),
    )
    write_admission_registers(output, admission)
    write_m15_registers(output, m15_result)
    write_m16_registers(output, result)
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
    return _build_m13_package(tmp_path_factory.mktemp("m16-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m16-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m16-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package, admission, recovery


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, m15_package, _, _ = m15
    output = tmp_path_factory.mktemp("m16-package")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package, m15_package


# ======================================================================================
# 1. Coverage closure
# ======================================================================================
def test_m16_closes_the_m15_d_records(m16):
    result, _, _ = m16
    assert result.summary["d_not_adequately_examined"] == 0
    assert result.summary["grid_witness_count"] == 12
    assert result.summary["orientation_witness_count"] == 12
    by_mark = {item.mark: item for item in result.spatial}
    for mark in ("B1", "B2", "B3", "B7", "B8", "B15", "B16", "B17"):
        assert by_mark[mark].grid.status == STATUS_B, mark
        assert by_mark[mark].orientation.status == STATUS_B, mark
    for mark in ("B12", "C2"):
        assert by_mark[mark].grid.status == STATUS_C
        assert by_mark[mark].orientation.status == STATUS_C


def test_grid_witnesses_are_specific_and_classified(m16):
    result, _, _ = m16
    by_mark = {item.mark: item for item in result.spatial}
    assert by_mark["B1"].grid.value == "H-J / J-K"
    assert by_mark["B2"].grid.value == "H-J"
    assert by_mark["B3"].grid.value == "A-B"
    assert by_mark["B7"].grid.value == "F/G-H and J-K"
    assert by_mark["B15"].grid.value == "H-J and east of K"
    assert by_mark["B17"].grid.value == "J-K"
    assert by_mark["B8"].grid.value == "D/E-F/G-H"
    assert by_mark["B16"].grid.value == "J-K"
    assert by_mark["B12"].grid_class == "E_NOT_ESTABLISHED"
    assert by_mark["C2"].grid_class == "E_NOT_ESTABLISHED"


def test_graphical_orientation_is_not_fabrication_orientation(m16):
    result, package, _ = m16
    by_mark = {item.mark: item for item in result.spatial}
    assert by_mark["B1"].orientation.value == "DIAGONAL"
    assert by_mark["B2"].orientation.value == "HORIZONTAL"
    assert by_mark["B7"].orientation.value == "VERTICAL"
    assert by_mark["B15"].orientation.value == "HORIZONTAL_AND_VERTICAL"
    assert by_mark["B17"].orientation.value == "VERTICAL"
    assert by_mark["B8"].orientation.value == "HORIZONTAL"
    assert by_mark["B16"].orientation.value == "VERTICAL"
    assert by_mark["C1"].orientation.value == "VERTICAL_COLUMN"
    for member in package.package.members:
        assert member.orientation is None
        assert member.grid_reference is None
        assert member.level is None


def test_spatial_classes_are_kept_separate(m16):
    result, _, _ = m16
    by_mark = {item.mark: item for item in result.spatial}
    assert by_mark["B2"].grid_class == "B_GRAPHICAL_OBSERVATION"
    assert by_mark["B2"].orientation_class == "B_GRAPHICAL_OBSERVATION"
    assert by_mark["B2"].level_class == "D_AMBIGUOUS_OBSERVATION"
    assert by_mark["B2"].connection_detail_references.status == "A_RECOVERED_ADMITTED"
    assert by_mark["B2"].member_end_references.status == "C_SEARCHED_NOT_FOUND"
    assert by_mark["B12"].grid_class == "E_NOT_ESTABLISHED"


# ======================================================================================
# 2. Occurrence model
# ======================================================================================
def test_occurrence_identities_are_deterministic(m16):
    result, _, _ = m16
    ids = [item.occurrence_id for item in result.occurrences]
    assert len(ids) == len(set(ids))
    assert all(item.startswith("SS-OCC-") for item in ids)
    assert len(result.identities) == 14
    assert {item.mark for item in result.identities} == {
        "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
        "B15", "B16", "B17", "B3", "B6", "C1"}


def test_schedule_plan_and_detail_appearances_are_distinct(m16):
    result, _, _ = m16
    by_mark = {item.mark: item for item in result.identities}
    assert by_mark["B12"].identity_status == "SCHEDULE_ONLY"
    assert by_mark["C2"].identity_status == "SCHEDULE_ONLY"
    assert by_mark["B2"].identity_status == (
        "MULTI_SHEET_PLAN_LABELS_IDENTITY_UNRESOLVED")
    assert by_mark["B6"].identity_status == (
        "MULTI_SHEET_PLAN_LABELS_IDENTITY_UNRESOLVED")
    assert by_mark["B15"].identity_status == "PLAN_AND_DETAIL_APPEARANCES"
    assert by_mark["C1"].identity_status == "PLAN_AND_DETAIL_APPEARANCES"
    for identity in result.identities:
        for occurrence in identity.occurrences:
            assert occurrence.kind in (
                "SCHEDULE_APPEARANCE", "PLAN_LABEL_APPEARANCE",
                "DETAIL_APPEARANCE")


def test_repeated_labels_and_schedule_rows_are_not_quantity(m16):
    result, _, _ = m16
    by_mark = {item.mark: item for item in result.identities}
    assert by_mark["B15"].candidate_physical_occurrences == 4
    assert by_mark["B2"].candidate_physical_occurrences == 4
    assert by_mark["B6"].candidate_physical_occurrences == 2
    for identity in result.identities:
        assert identity.confirmed_physical_occurrences == 0
        assert identity.quantity is None
        assert identity.quantity_status == "QTY NOT ESTABLISHED"
    assert result.summary["quantity_established"] == 0


def test_same_mark_on_multiple_levels_is_ambiguous(m16):
    result, package, _ = m16
    by_mark = {item.mark: item for item in result.spatial}
    assert by_mark["B2"].level.status == STATUS_B
    assert "MAIN_LEVEL_FLOOR_FOUNDATION" in by_mark["B2"].level.value
    assert "UPPER_LEVEL_FLOOR_LOW_ROOF" in by_mark["B2"].level.value
    assert "HIGH_ROOF" in by_mark["B2"].level.value
    for member in package.package.members:
        assert member.level is None


# ======================================================================================
# 3. Provenance, source role and no promotion
# ======================================================================================
def test_occurrence_provenance_is_retained(m16):
    result, _, _ = m16
    plan = [
        item for item in result.occurrences
        if item.kind == "PLAN_LABEL_APPEARANCE"]
    assert plan
    for item in result.occurrences:
        assert item.citation
        assert item.confidence
        assert item.content_sha256
        assert len(item.content_sha256) == 64
    for item in plan:
        assert item.source_drawing
        assert item.page_number
        assert item.region is not None


def test_source_role_is_refused():
    payload = {
        "schema": "steelspec-m16-spatial-observations-1",
        "observations": [{
            "observation_id": "synthetic-fab",
            "mark": "B1",
            "kind": "PLAN_LABEL_GRAPHICAL",
            "source": {
                "source_id": FABRICATION_COMPARISON_SOURCE_ID,
                "file_name": "FABS.pdf",
                "drawing_number": "FAB-044",
                "page_number": 1,
                "revision": "2",
                "citation": "FABS.pdf FAB-044 page 1 rev 2",
            },
            "observed_text": "B1",
            "regions_px": [[0, 0, 10, 10]],
        }],
    }
    path = Path("/tmp/m16-synthetic-refused.json")
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(M16EvidenceRefused) as excinfo:
        load_spatial_observations(path)
    assert excinfo.value.code == "M16_REFUSED_SOURCE_ROLE"


def test_no_quantity_coordinate_or_orientation_is_promoted(m16):
    result, package, _ = m16
    for member in package.package.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
        assert member.grid_reference is None
        assert member.level is None
        assert member.start is None
        assert member.end is None
        assert member.orientation is None
    assert result.summary["quantity_established"] == 0
    assert result.summary["confirmed_physical_occurrences"] == 0


# ======================================================================================
# 4. Package integration and preservation
# ======================================================================================
def test_m16_registers_are_in_the_package_manifest(m16):
    _, package, _ = m16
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
            "registers/cross-sheet-occurrence-relationships.json"):
        assert name in paths, name
    assert len(package.manifest["artifacts"]) == 69


def test_package_counts_and_pdf_preservation(m16):
    _, package, m15_package = m16
    counts = package.manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["part_drawing_pdfs"] == 6
    assert counts["member_drawing_pdfs"] == 0
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["blocked_drawing_entries"] == 32
    assert counts["qa_issues"] == 700
    assert counts["unresolved_engineering"] == 91
    m15_pdfs = {
        item["path"]: item["sha256"]
        for item in m15_package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m16_pdfs = {
        item["path"]: item["sha256"]
        for item in package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m15_pdfs == m16_pdfs
    assert package.package.identity.package_id == (
        m15_package.package.identity.package_id)


def test_m15_and_m14_registers_are_preserved(m16):
    _, package, _ = m16
    root = Path(package.output_dir)
    admission = json.loads(
        (root / "registers/member-section-admissions.json").read_text())
    assert admission["newly_admitted_count"] == 6
    assert admission["withheld_count"] == 2
    cross = json.loads(
        (root / "registers/cross-revision-reconciliation.json").read_text())
    assert cross["record_count"] == 7
    assert len(cross["qa_records_preserved"]) == 8
    assert (root / "registers/member-geometry-recovery.json").is_file()
    assert (root / "registers/material-grade-evidence.json").is_file()


def test_release_gates_are_preserved(m16):
    _, package, _ = m16
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_output_is_deterministic(tmp_path, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _, _, _ = m15
    first, first_package = _build_m16_package(
        tmp_path / "first", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result)
    second, second_package = _build_m16_package(
        tmp_path / "second", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result)
    assert first.as_mapping() == second.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]
