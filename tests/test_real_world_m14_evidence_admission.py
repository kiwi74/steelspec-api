"""M14 — RECOVERED EVIDENCE ADMISSION AND CROSS-REVISION RECONCILIATION.

Focused tests over the real Sarsfield M13 package and the admitted design-source captures.
No database, Storage, network, secret, prohibited fabrication-side document or PDF write is
used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m14-admission.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m14-admission-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import load_enrichment  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import DEFAULT_SOURCE_REGISTRY  # noqa: E402
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    augment_component_inventory,
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_component_recoveries,
    load_member_detail_associations,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    CROSS_REVISION_DRAWING_LOCAL,
    DECISION_ADMITTED,
    DECISION_ALREADY_ADMITTED,
    DECISION_WITHHELD_NOT_ESTABLISHED,
    MATERIALITY_NOT_MATERIAL,
    admit_recovered_evidence,
    section_admissions_mapping,
    write_admission_registers,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    PROJECT,
    _MultiSourceStore,
)
from tests.test_real_world_m13_autonomous_design_evidence_recovery import (  # noqa: E402
    _build_package as _build_m13_package,
    _recover,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
DATE = datetime.date(2026, 11, 6)
PRIORITY = {
    "B12": "200x100x5 RHJ",
    "B15": "250UC73",
    "B16": "75x5 SHS",
    "B6": "250PFC",
    "C1": "89x6 SHS",
    "B17": "250x250x8 SHS",
}


def _inputs():
    return {
        "store": _MultiSourceStore(),
        "enrichment": load_enrichment(
            CAPTURES / "a006-design-member-schedule-enrichment.json"),
        "location": load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        "geometry": load_geometry_observations(
            CAPTURES / "a006-design-member-geometry-evidence.json"),
        "recoveries": load_component_recoveries(
            CAPTURES / "a006-design-component-evidence-recoveries.json"),
        "associations": load_member_detail_associations(
            CAPTURES / "a006-design-member-detail-associations.json"),
    }


def _build_m14_package(output: Path, *, baseline):
    inputs = _inputs()
    recovery = _recover()
    admission = admit_recovered_evidence(
        recovery,
        package_members=baseline.package.members,
        package_connections=baseline.package.connections,
        qa_records=baseline.qa,
        associations=inputs["associations"],
    )
    reconstruction = reconstruct_a006_assembly_for_project(
        PROJECT,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
    )
    inventory = design_component_inventory_for_project(
        PROJECT,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        reconstruction=reconstruction,
    )
    inventory = augment_component_inventory(inventory, recovery)
    write_admission_registers(output, admission)
    package = build_project_package(
        PROJECT, output,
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
    return package, admission, recovery


@pytest.fixture(scope="module")
def m13_baseline(tmp_path_factory):
    return _build_m13_package(tmp_path_factory.mktemp("m14-m13-baseline"))


@pytest.fixture(scope="module")
def m14(tmp_path_factory, m13_baseline):
    output = tmp_path_factory.mktemp("m14-package")
    package, admission, recovery = _build_m14_package(
        output, baseline=m13_baseline)
    return package, admission, recovery


# ======================================================================================
# 1. Section admission and provenance
# ======================================================================================
def test_priority_sections_are_admitted_as_facts(m14):
    _, admission, _ = m14
    by_mark = {item.mark: item for item in admission.sections}
    for mark, section in PRIORITY.items():
        item = by_mark[mark]
        assert item.decision == DECISION_ADMITTED, mark
        assert item.section == section
        assert item.classification == "FACT"
        assert item.package_eligible is True
        assert item.agreement == "UNANIMOUS_MULTI_SOURCE"
        assert len(item.sources) >= 2


def test_admission_provenance_is_preserved(m14):
    _, admission, _ = m14
    registry = DEFAULT_SOURCE_REGISTRY
    by_mark = {item.mark: item for item in admission.sections}
    for mark in PRIORITY:
        item = by_mark[mark]
        assert len({source.citation for source in item.sources}) >= 2
        for source in item.sources:
            registered = registry.by_id(source.source_id)
            assert registered is not None
            assert source.content_sha256 == registered.content_sha256
            assert source.drawing_number
            assert source.page_number >= 1
            assert source.revision
            assert source.citation
            assert source.evidence_text
            assert source.observation_id


def test_superseded_ocr_variants_are_preserved(m14):
    _, admission, _ = m14
    by_mark = {item.mark: item for item in admission.sections}
    assert "200x100x5 RHU" in {
        item.value for item in by_mark["B12"].superseded}
    assert "200x100x6 RHU" in {
        item.value for item in by_mark["B12"].superseded}
    assert "290UC73" in {
        item.value for item in by_mark["B15"].superseded}
    assert "75x6 SHS" in {
        item.value for item in by_mark["B16"].superseded}
    assert "200PFC" in {
        item.value for item in by_mark["B6"].superseded}
    assert "89x5 SHS" in {
        item.value for item in by_mark["C1"].superseded}


def test_withheld_members_remain_withheld(m14):
    _, admission, _ = m14
    by_mark = {item.mark: item for item in admission.sections}
    for mark in ("B1", "B3"):
        assert by_mark[mark].decision == DECISION_WITHHELD_NOT_ESTABLISHED
        assert by_mark[mark].section is None
        assert by_mark[mark].package_eligible is False


# ======================================================================================
# 2. Member status independent of section status
# ======================================================================================
def test_member_status_is_independent_of_section_status(m14):
    package, _, _ = m14
    by_mark = {item.source_mark: item for item in package.package.members}
    for mark, section in PRIORITY.items():
        member = by_mark[mark]
        assert member.section == section
        assert member.field_classifications["section"] == "FACT"
        assert "section" not in member.missing_fields
        assert member.missing_fields == ("grade", "length", "quantity")
        assert member.package_status == "MEMBER_UNRESOLVED_CANDIDATE"
        assert member.evidence_status == "UNRESOLVED_DESIGN_EVIDENCE"
        assert member.part_drawing_status == "BLOCKED"
        assert member.section_admission is not None
        assert member.section_admission["decision"] == DECISION_ADMITTED


def test_member_drawings_remain_blocked(m14):
    package, _, _ = m14
    counts = package.manifest["counts"]
    assert counts["member_drawing_pdfs"] == 0
    member_entries = [
        item for item in package.drawing_register
        if item.category == "MEMBER"]
    assert len(member_entries) == 14
    assert all(item.output_filename is None for item in member_entries)
    assert all(
        any("missing length" in blocker for blocker in item.blockers)
        for item in member_entries)


# ======================================================================================
# 3. Cross-revision reconciliation
# ======================================================================================
def test_cross_revision_records_are_preserved(m14):
    _, admission, _ = m14
    assert len(admission.cross_revision) == 7
    assert len(admission.qa_records_preserved) == 8
    for item in admission.cross_revision:
        assert item.decision == CROSS_REVISION_DRAWING_LOCAL
        assert item.materiality == MATERIALITY_NOT_MATERIAL
        assert item.evidence
        assert item.remaining_uncertainty
        assert item.qa_record_ids
    codes = {
        code for item in admission.cross_revision for code in item.qa_codes}
    assert "QA_CONFLICTING_REVISION" in codes
    assert "QA_REVISION_CONFLICT" in codes


def test_b17_cross_revision_handling(m14):
    _, admission, _ = m14
    b17 = {item.mark: item for item in admission.sections}["B17"]
    assert b17.section == "250x250x8 SHS"
    assert b17.decision == DECISION_ADMITTED
    assert b17.cross_revision_note is not None
    assert "S401" in b17.cross_revision_note
    assert "250 SHS" in b17.cross_revision_note
    assert "250x240x10" in b17.cross_revision_note
    assert "wall thickness" in b17.cross_revision_note
    assert any(
        item.detail_reference == "38/S101" for item in b17.corroborating)


def test_cross_revision_qa_is_not_suppressed(m14):
    package, _, _ = m14
    qa_codes = [item.code for item in package.qa]
    assert qa_codes.count("QA_CONFLICTING_REVISION") == 7
    assert qa_codes.count("QA_REVISION_CONFLICT") == 1


# ======================================================================================
# 4. Downstream consistency
# ======================================================================================
def test_downstream_member_schedule_shows_admitted_sections(m14):
    package, _, _ = m14
    rows = {
        row["source_mark"]: row
        for row in package.schedules["member_schedule"]}
    for mark, section in PRIORITY.items():
        row = rows[mark]
        assert row["section"] == section
        assert row["evidence_classes"]["section"] == "FACT"
        assert row["section_admission"]["decision"] == DECISION_ADMITTED
        assert row["part_drawing_status"] == "BLOCKED"

    reconstruction = json.loads(
        (Path(package.output_dir) / "reconstruction" /
         "member-geometry-reconstruction.json").read_text())
    records = {item["source_mark"]: item for item in reconstruction["members"]}
    for mark in PRIORITY:
        record = records[mark]
        assert record["fields"]["section"]["stated"] is True
        assert record["fields"]["section"]["classification"] == "FACT"
        assert "missing section designation" not in record["blockers"]
        assert record["drawing_eligible"] is False


def test_admission_registers_are_in_the_package_manifest(m14):
    package, _, _ = m14
    paths = {item["path"] for item in package.manifest["artifacts"]}
    assert "registers/member-section-admissions.json" in paths
    assert "registers/cross-revision-reconciliation.json" in paths
    assert len(package.manifest["artifacts"]) == 61
    for relative in (
            "registers/member-section-admissions.json",
            "registers/cross-revision-reconciliation.json"):
        path = Path(package.output_dir) / relative
        assert path.is_file()
        payload = json.loads(path.read_text())
        assert payload["schema"]


def test_part_and_connection_drawings_are_preserved(m13_baseline, m14):
    m13 = m13_baseline
    m14_package, _, _ = m14
    assert m14_package.package.identity.package_id == (
        m13.package.identity.package_id)
    assert m14_package.manifest["counts"]["part_drawing_pdfs"] == 6
    assert m14_package.manifest["counts"]["connection_drawing_pdfs"] == 21
    assert m14_package.manifest["counts"]["member_drawing_pdfs"] == 0
    m13_hashes = {
        item["path"]: item["sha256"]
        for item in m13.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    m14_hashes = {
        item["path"]: item["sha256"]
        for item in m14_package.manifest["artifacts"]
        if item["path"].endswith(("-part.pdf", "-connection.pdf"))}
    assert m13_hashes == m14_hashes


def test_m13_baseline_sections_remain_unresolved(m13_baseline):
    by_mark = {
        item.source_mark: item for item in m13_baseline.package.members}
    for mark in PRIORITY:
        member = by_mark[mark]
        assert member.field_classifications["section"] == "UNRESOLVED"
        assert "section" in member.missing_fields


# ======================================================================================
# 5. Gates and determinism
# ======================================================================================
def test_release_gates_are_preserved(m14):
    package, _, _ = m14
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


def test_output_is_deterministic(tmp_path, m13_baseline):
    first, _, _ = _build_m14_package(tmp_path / "first", baseline=m13_baseline)
    second, _, _ = _build_m14_package(tmp_path / "second", baseline=m13_baseline)
    assert first.manifest["counts"] == second.manifest["counts"]
    assert first.manifest["drawing_register"] == second.manifest["drawing_register"]
    assert first.manifest["schedules"] == second.manifest["schedules"]
    assert first.manifest["qa"] == second.manifest["qa"]
    assert first.manifest["readiness"] == second.manifest["readiness"]
    assert [item["sha256"] for item in first.manifest["artifacts"]] == [
        item["sha256"] for item in second.manifest["artifacts"]]
