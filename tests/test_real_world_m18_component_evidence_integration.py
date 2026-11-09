"""M18 — END-TO-END COMPONENT EVIDENCE INTEGRATION.

Focused tests over the real Sarsfield M17 package and component evidence. No database,
Storage, network, secret, prohibited fabrication document or PDF write is used.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m18-integration.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m18-integration-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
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
M17_PACKAGE = REPO / "artifacts" / "a006-m17-production-package"
DIRTY_BASELINE = (
    REPO / "artifacts" / "a006-m18-recovery" /
    "pre-existing-dirty-baseline.json")
DATE = datetime.date(2026, 11, 6)
SUPERSEDED = ("M6A-ADD-32-S102", "M6A-ADD-38-B17-END-PLATE")


def _build_m18_package(output: Path, *, m14, admission, recovery, m15_result,
                       m16_result, m16_package):
    observations = load_component_observations(
        CAPTURES / "a006-design-m17-component-observations.json")
    blocked = [
        item.related_identity for item in m16_package.drawing_register
        if item.category == "CONNECTION" and item.output_filename is None]
    m17_result = build_m17_result(
        project_id="7801b2e5-8991-4283-90cf-731fda82c57d",
        parts=m16_package.package.parts,
        connections=m16_package.package.connections,
        candidates=m16_package.package.part_candidates,
        blocked_connection_ids=blocked,
        observations=observations,
        generated_on=DATE.isoformat(),
        unprinted_capture_is_unresolved=True,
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
    inventory = augment_inventory_with_m17(inventory, m17_result)
    write_admission_registers(output, admission)
    write_m15_registers(output, m15_result)
    write_m16_registers(output, m16_result)
    write_m17_registers(output, m17_result)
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
        superseded_candidate_recovery_ids=SUPERSEDED,
        project_weld_evidence=True,
        issue_date=DATE,
    )
    return m17_result, package, inventory


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m18-m13"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m18-m14")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


@pytest.fixture(scope="module")
def m15(tmp_path_factory, m14):
    m14_package, admission, recovery = m14
    output = tmp_path_factory.mktemp("m18-m15")
    result, package = _build_m15_package(
        output, m14=m14_package, admission=admission, recovery=recovery)
    return result, package


@pytest.fixture(scope="module")
def m16(tmp_path_factory, m14, m15):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    output = tmp_path_factory.mktemp("m18-m16")
    result, package = _build_m16_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result)
    return result, package


@pytest.fixture(scope="module")
def m18(tmp_path_factory, m14, m15, m16):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    m16_result, m16_package = m16
    output = tmp_path_factory.mktemp("m18-package")
    result, package, inventory = _build_m18_package(
        output, m14=m14_package, admission=admission, recovery=recovery,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    return result, package, inventory


# ======================================================================================
# 1. BOM integration
# ======================================================================================
def test_bom_part_rows_carry_independent_plate_fields(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    assert rows["SS-PT-0010"].length_mm == 145
    assert rows["SS-PT-0010"].width_mm is None
    assert rows["SS-PT-0008"].width_mm == 70
    assert rows["SS-PT-0008"].thickness_mm == 10
    assert rows["SS-PT-0008"].length_mm is None
    assert rows["SS-PT-0011"].width_mm == 90
    # The unprinted 12 mm M4 capture is not an admitted thickness, and the printed
    # 45 mm partial outline is not an admitted length.
    assert rows["SS-PT-0011"].thickness_mm is None
    assert rows["SS-PT-0011"].length_mm is None
    assert rows["SS-PT-0007"].width_mm == 90
    assert rows["SS-PT-0013"].length_mm is None


def test_bom_bolt_hole_and_weld_fields_remain_separate(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    part = rows["SS-PT-0011"]
    assert part.bolt_type == "coach screw"
    assert part.bolt_quantity == 2
    assert part.bolt_size == "M12"
    assert part.bolt_diameter_mm is None
    assert part.bolt_grade == "4.6/S"
    assert part.hole_count is None
    assert part.hole_diameter_mm is None
    assert part.hole_centres_mm is None
    assert part.weld_type == "fillet weld"
    assert part.weld_size == "6mm"
    assert part.weld_extent == "all round"
    for part_id in ("SS-PT-0007", "SS-PT-0008", "SS-PT-0010", "SS-PT-0013"):
        assert rows[part_id].bolt_type is None
        assert rows[part_id].bolt_diameter_mm is None
    plate41 = rows["SS-PT-0014"]
    assert plate41.hole_count == 4
    assert plate41.hole_diameter_mm is None
    assert len(plate41.hole_centres_mm) == 4
    assert rows["SS-PT-0008"].weld_type == "fillet weld"
    assert rows["SS-PT-0008"].weld_size == "6mm"
    assert rows["SS-PT-0007"].weld_type == "fillet weld"
    assert rows["SS-PT-0013"].weld_type == "fillet weld"


def test_bom_field_evidence_preserves_classification_and_source(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    length = rows["SS-PT-0010"].field_evidence["outline_length_mm"]
    assert length["value"] == 145
    assert length["classification"] == "SUPPORTED_WITH_SCOPE_LIMITATION"
    assert length["status"] == "B_DERIVED"
    assert length["evidence_classification"] == "DERIVED"
    assert length["admitted"] is True
    assert length["source"]["document_sha256"]
    assert "34/S102" in length["source"]["detail_reference"]
    thickness = rows["SS-PT-0008"].field_evidence["outline_thickness_mm"]
    assert thickness["value"] == 10
    assert thickness["classification"] == "EXPLICITLY_SUPPORTED"
    assert thickness["status"] == "A_PRINTED_FACT"
    assert rows["SS-PT-0008"].field_evidence["outline_thickness_mm"][
        "source"]["document_sha256"] == (
            "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
    assert "hole_diameter_mm" not in rows["SS-PT-0011"].field_evidence


def test_unadmitted_partial_outline_is_evidence_not_a_value(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    part = rows["SS-PT-0011"]
    assert part.length_mm is None
    assert part.thickness_mm is None
    length = part.field_evidence["outline_length_mm"]
    assert length["value"] == 45
    assert length["classification"] == "AMBIGUOUS"
    assert length["status"] == "D_AMBIGUOUS_OBSERVATION"
    assert length["admitted"] is False
    assert length["source"]["content_sha256"]
    thickness = part.field_evidence["outline_thickness_mm"]
    assert thickness["value"] == 12
    assert thickness["classification"] == "AMBIGUOUS"
    assert thickness["admitted"] is False
    assert "12 mm thickness" in thickness["note"]
    # The M17 register keeps the observation even though the package does not admit it.
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "component-evidence-matrix.json").read_text())
    record = next(
        item for item in register["records"] if item["part_id"] == "SS-PT-0011")
    assert record["cells"]["length"]["value"] == 45
    assert record["cells"]["thickness"]["value"] == 12
    assert record["cells"]["thickness"]["status"] == "D_AMBIGUOUS_OBSERVATION"


def test_bom_unknown_fields_remain_null(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    for part_id in ("SS-PT-0008", "SS-PT-0010", "SS-PT-0011",
                    "SS-PT-0007", "SS-PT-0013"):
        row = rows[part_id]
        assert row.material_grade is None
        assert row.quantity is None
        assert row.hole_diameter_mm is None
        assert row.slot_geometry is None
        assert row.approval_status == "NOT_APPROVED"
    assert rows["SS-PT-0010"].width_mm is None
    assert rows["SS-PT-0008"].length_mm is None
    assert rows["SS-PT-0011"].length_mm is None
    assert rows["SS-PT-0011"].thickness_mm is None


# ======================================================================================
# 2. Candidate dedupe and package integration
# ======================================================================================
def test_duplicate_candidates_are_not_active(m18):
    _, package, _ = m18
    assert len(package.package.part_candidates) == 1
    assert package.package.part_candidates[0].candidate_id == "SS-PC-0002"
    candidate_entries = [
        item for item in package.drawing_register
        if item.category == "PART_CANDIDATE"]
    assert len(candidate_entries) == 1
    assert candidate_entries[0].related_identity == "SS-PC-0002"
    candidate_bom = [
        row for row in package.bom if row.status == "CANDIDATE"]
    assert len(candidate_bom) == 1
    assert candidate_bom[0].steel_spec_id == "SS-PC-0002"
    statuses = {
        item.recovery_id: item.package_status
        for item in package.package.recovery_links}
    assert statuses["M6A-ADD-32-S102"] == "SUPERSEDED_BY_ADMITTED_PART"
    assert statuses["M6A-ADD-38-B17-END-PLATE"] == "SUPERSEDED_BY_ADMITTED_PART"
    assert statuses["M6A-ADD-36-S102"] == (
        "PACKAGE_RECOVERY_ADDITIONAL_COMPONENT_CANDIDATE")


def test_m17_evidence_propagates_to_all_package_outputs(m18):
    _, package, _ = m18
    plate_rows = {
        row["part_id"]: row
        for row in package.schedules["plate_schedule"]}
    assert plate_rows["SS-PT-0008"]["width_mm"] == 70
    assert plate_rows["SS-PT-0008"]["thickness_mm"] == 10
    assert plate_rows["SS-PT-0010"]["length_mm"] == 145
    assert plate_rows["SS-PT-0011"]["width_mm"] == 90
    assert plate_rows["SS-PT-0011"]["length_mm"] is None
    assert plate_rows["SS-PT-0011"]["thickness_mm"] is None
    assert plate_rows["SS-PT-0011"]["bolt_type"] == "coach screw"
    assert plate_rows["SS-PT-0011"]["weld_type"] == "fillet weld"
    assert plate_rows["SS-PT-0011"]["weld_size"] == "6mm"
    assert plate_rows["SS-PT-0011"]["weld_extent"] == "all round"
    assert plate_rows["SS-PT-0014"]["hole_count"] == 4
    assert plate_rows["SS-PT-0014"]["hole_diameter_mm"] is None
    assert plate_rows["SS-PT-0014"]["field_evidence"]["hole_count"][
        "status"] == "B_DERIVED"
    parts = {item.part_id: item for item in package.package.parts}
    assert parts["SS-PT-0007"].weld_evidence is not None
    assert parts["SS-PT-0008"].weld_evidence is not None
    assert parts["SS-PT-0010"].weld_evidence is not None
    assert parts["SS-PT-0011"].weld_evidence is not None
    assert parts["SS-PT-0013"].weld_evidence is not None
    component_register = json.loads(
        (Path(package.output_dir) / "registers" /
         "component-evidence-matrix.json").read_text())
    assert component_register["component_count"] == 16
    assert component_register["summary"]["geometry_recovery_count"] == 2


def test_all_five_6mm_fillet_callouts_are_present(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    for part_id in ("SS-PT-0007", "SS-PT-0008", "SS-PT-0010",
                    "SS-PT-0011", "SS-PT-0013"):
        assert rows[part_id].weld_type == "fillet weld"
        assert rows[part_id].weld_size == "6mm"
        assert rows[part_id].field_evidence["weld_evidence"]["value"]
    assert rows["SS-PT-0007"].field_evidence["weld_evidence"]["value"] == (
        "6mm fillet weld")
    assert rows["SS-PT-0011"].field_evidence["weld_evidence"]["value"] == (
        "6mm fillet weld all round")


def test_superseded_readings_keep_their_provenance(m18):
    _, package, _ = m18
    geometry = json.loads(
        (Path(package.output_dir) / "registers" /
         "component-geometry-recovery.json").read_text())
    record = next(
        item for item in geometry["records"]
        if item["part_id"] == "SS-PT-0008")
    assert record["original_fields"]["outline_thickness_mm"] == 13
    assert record["recovered_fields"]["outline_thickness_mm"] == 10
    rows = {row.steel_spec_id: row for row in package.bom}
    weld_note = rows["SS-PT-0007"].field_evidence["weld_evidence"][
        "source"]["interpretation"]
    assert "50x10" in weld_note
    assert "not adopted" in weld_note


def test_41s101_hole_centres_do_not_invent_a_diameter(m18):
    _, package, _ = m18
    rows = {row.steel_spec_id: row for row in package.bom}
    plate = rows["SS-PT-0014"]
    assert plate.hole_count == 4
    assert plate.hole_centres_mm == (
        [[170, 40], [320, 40], [170, 210], [320, 210]])
    assert plate.hole_diameter_mm is None
    assert plate.field_evidence["hole_count"]["evidence_classification"] == "DERIVED"
    assert "hole_diameter_mm" not in plate.field_evidence


def test_no_new_part_drawings_and_blockers_updated(m18):
    _, package, _ = m18
    counts = package.manifest["counts"]
    assert counts["part_drawing_pdfs"] == 6
    assert counts["member_drawing_pdfs"] == 0
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 30
    part_entries = {
        item.related_identity: item for item in package.drawing_register
        if item.category == "PART"}
    assert len(part_entries) == 16
    generated = [
        item for item in part_entries.values() if item.output_filename]
    assert {item.related_identity for item in generated} == {
        "SS-PT-0001", "SS-PT-0003", "SS-PT-0006",
        "SS-PT-0014", "SS-PT-0015", "SS-PT-0016"}
    blocked_parts = [
        item for item in part_entries.values() if item.output_filename is None]
    assert len(blocked_parts) == 10
    assert "missing outline_length_mm" not in part_entries[
        "SS-PT-0010"].blockers
    assert "missing outline_width_mm" in part_entries[
        "SS-PT-0010"].blockers
    assert "missing outline_width_mm" not in part_entries[
        "SS-PT-0008"].blockers
    assert "missing outline_length_mm" in part_entries[
        "SS-PT-0008"].blockers
    assert "missing outline_length_mm" in part_entries[
        "SS-PT-0011"].blockers
    assert "missing outline_thickness_mm" in part_entries[
        "SS-PT-0011"].blockers
    assert part_entries["SS-PT-0011"].output_filename is None


def test_manifest_checksums_and_pdf_preservation(m18):
    _, package, _ = m18
    root = Path(package.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert len(manifest["artifacts"]) == 75
    import hashlib
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    m17_manifest = json.loads(
        (M17_PACKAGE / "package-manifest.json").read_text())
    m17_pdfs = {
        item["path"]: item["sha256"]
        for item in m17_manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m18_pdfs = {
        item["path"]: item["sha256"]
        for item in manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m17_pdfs == m18_pdfs
    assert manifest["package_id"] == m17_manifest["package_id"]


def test_qa_reduction_is_only_duplicate_candidate_records(m18):
    _, package, _ = m18
    m17_qa = json.loads(
        (M17_PACKAGE / "registers" / "project-qa-register.json").read_text())
    m17_counts = {}
    for record in m17_qa["records"]:
        m17_counts[record["code"]] = m17_counts.get(record["code"], 0) + 1
    m18_counts = {}
    for record in package.qa:
        m18_counts[record.code] = m18_counts.get(record.code, 0) + 1
    assert m18_counts.get("QA_BOM_ITEM_NOT_ESTABLISHED", 0) == 31
    assert m18_counts.get("QA_DRAWING_BLOCKED", 0) == 30
    assert m18_counts.get("QA_MISSING_DIMENSION", 0) == 43
    assert m18_counts.get("QA_MISSING_PROVENANCE", 0) == 2
    assert m18_counts.get("ADDITIONAL_COMPONENT_CANDIDATE_NOT_ADMITTED", 0) == 1
    assert len(package.qa) == 667


def test_m17_registers_are_preserved(m18):
    _, package, _ = m18
    root = Path(package.output_dir) / "registers"
    assert (root / "component-evidence-matrix.json").is_file()
    assert (root / "component-geometry-recovery.json").is_file()
    assert (root / "component-fastener-weld-evidence.json").is_file()
    assert (root / "component-candidate-reconciliation.json").is_file()
    assert (root / "member-section-admissions.json").is_file()
    assert (root / "cross-revision-reconciliation.json").is_file()


def test_release_gates_are_preserved(m18):
    _, package, _ = m18
    readiness = package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")


def test_source_register_contains_only_design_sources(m18):
    _, package, _ = m18
    register = json.loads(
        (Path(package.output_dir) / "registers" /
         "source-revision-register.json").read_text())
    assert len(register["sources"]) == 3
    assert all(item["included"] for item in register["sources"])
    assert {item["role"] for item in register["sources"]} == {
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}
    for item in register["sources"]:
        assert item["source_id"] in (
            "a006-design-structural-38958",
            "a006-design-architectural-a1-160318",
            "a006-design-architectural-a3-160318")


def test_output_is_deterministic(tmp_path, m14, m15, m16):
    m14_package, admission, recovery = m14
    m15_result, _ = m15
    m16_result, m16_package = m16
    first, first_package, _ = _build_m18_package(
        tmp_path / "first", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    second, second_package, _ = _build_m18_package(
        tmp_path / "second", m14=m14_package, admission=admission,
        recovery=recovery, m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package)
    assert first.as_mapping() == second.as_mapping()
    assert first_package.manifest["counts"] == second_package.manifest["counts"]
    assert [item["sha256"] for item in first_package.manifest["artifacts"]] == [
        item["sha256"] for item in second_package.manifest["artifacts"]]


def test_unrelated_dirty_work_is_unchanged():
    import hashlib
    assert DIRTY_BASELINE.is_file()
    baseline = json.loads(DIRTY_BASELINE.read_text())
    assert baseline["file_count"] == len(baseline["files"])
    assert baseline["file_count"] > 0
    for relative, digest in baseline["files"].items():
        path = REPO / relative
        assert path.is_file(), f"pre-existing file disappeared: {relative}"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == digest, f"pre-existing file changed: {relative}"
