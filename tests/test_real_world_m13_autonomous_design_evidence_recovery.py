"""M13 — AUTONOMOUS DESIGN EVIDENCE RECOVERY AND MODEL CLOSURE.

Focused tests over the real admitted Sarsfield design captures and one synthetic refused
source. No database, Storage, network, secret, PDF write or prohibited fabrication-side
document is used. The only files opened are the admitted design-source capture artifacts
under `artifacts/a006-design-source-captures/`.
"""
from __future__ import annotations

import copy
import datetime
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m13-recovery.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m13-recovery-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_assembly_reconstruction import (  # noqa: E402
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import load_enrichment  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    DEFAULT_SOURCE_REGISTRY,
    FABRICATION_COMPARISON_SOURCE_ID,
)
from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    AUTONOMOUS_EVIDENCE_SCHEMA,
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_UNRESOLVED,
    CONFIDENCE_HIGH,
    KIND_COMPONENT_OUTLINE,
    KIND_MEMBER_SECTION,
    AutonomousEvidenceRefused,
    DesignObservation,
    _new_record,
    augment_component_inventory,
    component_recovery_records,
    derive_member_section_observations,
    geometry_observations_for_package,
    load_authoritative_structural_pages,
    parse_autonomous_evidence,
    recover_design_evidence,
    reconcile_observations,
    to_millimetres,
)
from app.cad_engine.design_component_inventory import (  # noqa: E402
    design_component_inventory_for_project,
)
from app.cad_engine.design_evidence_reconciliation import (  # noqa: E402
    load_component_recoveries,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    PROJECT,
    _MultiSourceStore,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
DATE = datetime.date(2026, 11, 6)
SOURCE_MARKS = (
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1")


def _load(name: str):
    return json.loads((CAPTURES / name).read_text(encoding="utf-8"))


def _store() -> _MultiSourceStore:
    return _MultiSourceStore()


def _inputs():
    return {
        "store": _store(),
        "enrichment": load_enrichment(
            CAPTURES / "a006-design-member-schedule-enrichment.json"),
        "location": load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        "geometry": load_geometry_observations(
            CAPTURES / "a006-design-member-geometry-evidence.json"),
        "recoveries": load_component_recoveries(
            CAPTURES / "a006-design-component-evidence-recoveries.json"),
    }


def _recover(included_marks=SOURCE_MARKS):
    return recover_design_evidence(
        PROJECT, capture_dir=CAPTURES, included_marks=included_marks)


def _base_inventory(inputs):
    reconstruction = reconstruct_a006_assembly_for_project(
        PROJECT,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
    )
    return design_component_inventory_for_project(
        PROJECT,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        reconstruction=reconstruction,
    )


def _build_package(output: Path, *, inputs=None):
    inputs = inputs or _inputs()
    recovery = _recover()
    inventory = augment_component_inventory(
        _base_inventory(inputs), recovery)
    return build_project_package(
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
        project_weld_evidence=True,
        issue_date=DATE,
    )


@pytest.fixture(scope="module")
def recovery():
    return _recover()


@pytest.fixture(scope="module")
def m13_package(tmp_path_factory):
    return _build_package(tmp_path_factory.mktemp("m13-package"))


# ======================================================================================
# 1. Evidence extraction and provenance
# ======================================================================================
def test_authoritative_structural_pages_use_the_latest_correction(recovery):
    pages = recovery.structural_pages
    # The corrected S101-S103 readings are the effective schedule cells.
    assert "B12" in json.dumps(pages[4])
    assert "250UC73" in json.dumps(pages[4])
    assert "250x250x8 SHS" in json.dumps(pages[4])
    assert "250PFC" in json.dumps(pages[4])
    # The earlier capture is not deleted from disk; the lineage file records the winner.
    assert pages[4]["_capture_file"].startswith(
        "38958_structural_page_extractions_correction")
    assert (CAPTURES / "38958_structural_page_extractions.json").is_file()


def test_every_observation_carries_complete_provenance(recovery):
    assert recovery.observations
    for item in recovery.observations:
        source = item.source
        assert source.source_id
        assert source.file_name.endswith(".pdf")
        assert source.role in ("DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL")
        assert source.page_number >= 1
        assert source.page_count >= source.page_number
        assert len(source.content_sha256) == 64
        assert source.citation
        assert item.evidence_text
        assert item.classification in (
            CLASS_FACT, "DERIVED", "INFERENCE", CLASS_UNRESOLVED,
            "NOT_ESTABLISHED")
        assert item.observation_id
    assert len({item.observation_id for item in recovery.observations}) == len(
        recovery.observations)


def test_member_section_extraction_uses_the_corrected_schedules(recovery):
    by_mark = {item.mark: item for item in recovery.members}
    assert by_mark["B12"].section == "200x100x5 RHJ"
    assert by_mark["B15"].section == "250UC73"
    assert by_mark["B16"].section == "75x5 SHS"
    assert by_mark["B17"].section == "250x250x8 SHS"
    assert by_mark["B6"].section == "250PFC"
    assert by_mark["C1"].section == "89x6 SHS"
    for mark in ("B12", "B15", "B16", "B17", "B6", "C1"):
        assert by_mark[mark].section_classification == CLASS_FACT
        assert len(by_mark[mark].section_sources) >= 3
    # The timber/composite marks are not promoted to steel facts.
    assert by_mark["B1"].section is None
    assert by_mark["B3"].section is None
    assert by_mark["B1"].section_classification == CLASS_UNRESOLVED
    assert by_mark["B3"].section_classification == CLASS_UNRESOLVED


def test_member_sections_are_observations_not_inferred_lengths(recovery):
    for item in recovery.effective_observations:
        if item.kind == KIND_MEMBER_SECTION:
            assert item.field == "section"
            assert item.unit is None
            assert item.normalized_value is None or isinstance(
                item.normalized_value, str)
    # No member length, quantity or grade is invented anywhere in the recovery.
    for member in recovery.members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None


def test_source_role_is_refused_before_any_value_is_read():
    document = {
        "schema": AUTONOMOUS_EVIDENCE_SCHEMA,
        "observations": [{
            "observation_id": "synthetic-fab-source",
            "subject_type": "MEMBER",
            "subject_id": "B6",
            "field": "section",
            "kind": "MEMBER_SECTION",
            "raw_value": "250PFC",
            "normalized_value": "250PFC",
            "classification": "FACT",
            "confidence": "HIGH",
            "evidence_text": "A FAB page states a section.",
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
    with pytest.raises(AutonomousEvidenceRefused) as excinfo:
        parse_autonomous_evidence(document)
    assert excinfo.value.code == "M13_RECOVERY_REFUSED_SOURCE_ROLE"


# ======================================================================================
# 2. Dimension chains, units and conflicts
# ======================================================================================
def test_complete_dimension_chain_derives_the_41_s101_base_plate(recovery):
    by_id = {item.component_id: item for item in recovery.components}
    plate = by_id["SS-41-S101-P13-02"]
    assert plate.complete_outline is True
    assert (plate.outline_length_mm, plate.outline_width_mm,
            plate.outline_thickness_mm) == (350, 250, 10)
    assert plate.dimension_chain is not None
    assert plate.dimension_chain.complete is True
    assert plate.dimension_chain.total_mm == 350
    assert "170 + 150 + 30 = 350" in plate.dimension_chain.calculation
    assert "40 + 170 + 40 = 250" in plate.dimension_chain.calculation


def test_incomplete_dimension_chain_does_not_derive_a_length():
    document = {
        "schema": AUTONOMOUS_EVIDENCE_SCHEMA,
        "observations": [{
            "observation_id": "incomplete-chain",
            "subject_type": "MEMBER",
            "subject_id": "B99",
            "field": "length",
            "kind": "MEMBER_SECTION",
            "raw_value": "170 + ?",
            "normalized_value": None,
            "classification": "UNRESOLVED",
            "confidence": "UNRESOLVED",
            "evidence_text": "A chain with an unread segment.",
            "source": {
                "source_id": "a006-design-structural-38958",
                "drawing_number": "S101",
                "page_number": 4,
                "revision": "F",
                "citation": "S101 page 4 rev F",
            },
        }],
    }
    observations = parse_autonomous_evidence(document)
    assert observations[0].normalized_value is None
    assert observations[0].classification == CLASS_UNRESOLVED


def test_unit_conversion_is_explicit_and_unknown_units_are_refused():
    assert to_millimetres(1, "m") == 1000.0
    assert to_millimetres(2.5, "cm") == 25.0
    assert to_millimetres(1, "in") == 25.4
    with pytest.raises(AutonomousEvidenceRefused):
        to_millimetres(1, "furlong")


def test_revision_conflict_preserves_both_readings():
    base = {
        "observation_id": "conflict-a",
        "subject_type": "MEMBER",
        "subject_id": "B6",
        "field": "section",
        "kind": "MEMBER_SECTION",
        "raw_value": "250PFC",
        "normalized_value": "250PFC",
        "classification": "FACT",
        "confidence": "HIGH",
        "evidence_text": "S101 prints 250PFC.",
        "source": {
            "source_id": "a006-design-structural-38958",
            "drawing_number": "S101",
            "page_number": 4,
            "revision": "F",
            "citation": "S101 page 4 rev F",
        },
    }
    second = copy.deepcopy(base)
    second.update({
        "observation_id": "conflict-b",
        "raw_value": "200PFC",
        "normalized_value": "200PFC",
        "evidence_text": "S99 prints 200PFC.",
        "source": {
            "source_id": "a006-design-structural-38958",
            "drawing_number": "S99",
            "page_number": 4,
            "revision": "F",
            "citation": "S99 page 4 rev F",
        },
    })
    observations = parse_autonomous_evidence({
        "schema": AUTONOMOUS_EVIDENCE_SCHEMA,
        "observations": [base, second],
    })
    effective, conflicts = reconcile_observations(observations)
    assert effective == ()
    assert len(conflicts) == 1
    assert set(conflicts[0].values) == {"250PFC", "200PFC"}
    assert conflicts[0].resolution == CLASS_UNRESOLVED


def test_ocr_variant_is_superseded_by_the_higher_precedence_visual_read(recovery):
    by_id = {item.component_id: item for item in recovery.components}
    cleat = by_id["SS-24-S101-P11-01"]
    assert cleat.outline_thickness_mm == 8
    superseded = [
        item for item in recovery.conflicts
        if "SS-24-S101-P11-01" in item.conflict_id
        and item.field == "outline"
        and item.resolution == "SUPERSEDED"]
    assert len(superseded) == 1
    assert "8" in json.dumps(superseded[0].values)


# ======================================================================================
# 3. Component closure and occurrence reconciliation
# ======================================================================================
def test_full_component_outlines_are_established_from_printed_designations(recovery):
    by_id = {item.component_id: item for item in recovery.components}
    cleat24 = by_id["SS-24-S101-P11-01"]
    assert cleat24.complete_outline is True
    assert (cleat24.outline_length_mm, cleat24.outline_width_mm,
            cleat24.outline_thickness_mm) == (180, 70, 8)
    cleat32 = by_id["SS-32-S102-P12-01"]
    assert cleat32.complete_outline is True
    assert (cleat32.outline_length_mm, cleat32.outline_width_mm,
            cleat32.outline_thickness_mm) == (150, 80, 6)
    assert cleat32.is_new is True
    b17_plate = by_id["SS-38-S101-P12-02"]
    assert b17_plate.complete_outline is True
    assert (b17_plate.outline_length_mm, b17_plate.outline_width_mm,
            b17_plate.outline_thickness_mm) == (250, 240, 10)
    assert b17_plate.is_new is True


def test_incomplete_component_outlines_are_not_invented(recovery):
    by_id = {item.component_id: item for item in recovery.components}
    # 26/S101 prints 250x10, not a third dimension; the physical count is unresolved.
    assert by_id["SS-26-S101-P12-01"].complete_outline is False
    assert by_id["SS-26-S101-P12-01"].occurrence_status == (
        "MULTIPLE_PRINTED_COMPONENTS_PHYSICAL_COUNT_UNRESOLVED")
    assert by_id["SS-26-S101-P12-01-OCC02"].complete_outline is False
    # 41/S101 prints a web cleat and a separate base plate; they are not merged.
    assert by_id["SS-41-S101-P13-01"].component_role == "CLEAT"
    assert by_id["SS-41-S101-P13-02"].component_role == "PLATE"
    assert by_id["SS-41-S101-P13-01"].component_id != (
        by_id["SS-41-S101-P13-02"].component_id)


def test_bolt_diameter_is_never_used_as_a_hole_diameter(recovery):
    plate = {item.component_id: item for item in recovery.components}[
        "SS-41-S101-P13-02"]
    assert plate.holes is not None
    assert plate.holes["hole_count"] == 4
    assert plate.holes["hole_diameter_mm"] is None
    assert plate.fasteners[0]["size"] == "M16"
    assert plate.fasteners[0]["quantity"] == 4
    # No component weld evidence is created from an absent weld call-out.
    for item in recovery.components:
        if item.component_id == "SS-24-S101-P11-01":
            assert item.welds == ()


def test_absence_of_a_weld_callout_is_not_no_weld(recovery):
    for item in recovery.components:
        if item.welds:
            assert any(
                weld.get("verbatim") or weld.get("description")
                for weld in item.welds)
    # The engine never emits a NO_WELD status; only printed weld requirements exist.
    assert all(
        weld.get("verbatim") or weld.get("description")
        for item in recovery.components for weld in item.welds)


# ======================================================================================
# 4. Connection applicability
# ======================================================================================
def test_connection_applicability_is_only_promoted_from_printed_member_marks(recovery):
    by_detail = {item.detail_reference: item for item in recovery.connections}
    assert by_detail["38/S101"].member_marks == ("B15", "B16", "B17")
    assert by_detail["20/S101"].member_marks == ("B15",)
    assert by_detail["26/S101"].member_marks == ("B15",)
    assert by_detail["30/S102"].member_marks == ("C1",)
    assert by_detail["29/S102"].member_marks == ("B2",)
    # A shared section alone does not establish applicability.
    assert "25/S101" not in by_detail


def test_connection_applicability_is_connected_to_the_package(m13_package):
    connections = {
        item.connection_id: item for item in m13_package.package.connections}
    for connection in connections.values():
        if connection.detail_reference == "38/S101":
            assert connection.connects_members == ("B15", "B16", "B17")
            assert connection.assembly_applicability == "ASSERTED_BY_MEMBER"
            assert connection.package_status == (
                "CONNECTION_PRINTED_APPLICABILITY_ASSERTED")


# ======================================================================================
# 5. Package integration and identity preservation
# ======================================================================================
def test_m12_package_integration_counts(m13_package):
    counts = m13_package.manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    assert counts["assemblies"] == 0
    assert counts["part_drawing_pdfs"] == 6
    assert counts["member_drawing_pdfs"] == 0
    assert counts["assembly_drawing_pdfs"] == 0
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_pdfs_total"] == 27
    assert counts["drawing_register_entries"] == 59
    assert counts["blocked_drawing_entries"] == 32
    assert counts["bom_rows"] == 67


def test_existing_identities_are_preserved_and_new_parts_are_appended(m13_package):
    parts = m13_package.package.parts
    assert [item.part_id for item in parts[:14]] == [
        f"SS-PT-{index:04d}" for index in range(1, 15)]
    assert [item.part_id for item in parts[14:]] == [
        "SS-PT-0015", "SS-PT-0016"]
    assert [item.source_component_id for item in parts[:14]] == [
        "SS-24-S101-P11-01", "SS-20-S101-P12-01", "SS-25-S101-P12-01",
        "SS-26-S101-P12-01", "SS-26-S101-P12-01-OCC02",
        "SS-22-S101-P12-01", "SS-23-S101-P12-01", "SS-28-S101-P12-01",
        "SS-30-S102-P12-01", "SS-34-S102-P12-01", "SS-35-S102-P12-01",
        "SS-38-S101-P12-01", "SS-41-S101-P13-01", "SS-41-S101-P13-02",
    ]
    assert [item.member_id for item in m13_package.package.members] == [
        f"SS-M-{index:04d}" for index in range(1, 15)]
    assert [item.connection_id for item in m13_package.package.connections] == [
        f"SS-CX-{index:04d}" for index in range(1, 27)]


def test_new_part_drawings_are_generated_and_blocked_accounting_is_honest(m13_package):
    generated = [
        item for item in m13_package.drawing_register
        if item.category == "PART" and item.output_filename]
    blocked = [
        item for item in m13_package.drawing_register
        if item.category == "PART" and item.output_filename is None]
    assert len(generated) == 6
    assert len(blocked) == 10
    # The four newly generated part drawings are the recovered full outlines.
    generated_components = {
        item.related_identity for item in generated}
    assert {
        "SS-PT-0001", "SS-PT-0014", "SS-PT-0015", "SS-PT-0016",
    } <= generated_components


def test_member_drawings_remain_blocked_because_lengths_quantities_grades_are_missing(
        m13_package):
    members = m13_package.package.members
    for member in members:
        assert member.length_mm is None
        assert member.quantity is None
        assert member.grade is None
    member_entries = [
        item for item in m13_package.drawing_register
        if item.category == "MEMBER"]
    assert len(member_entries) == 14
    assert all(item.output_filename is None for item in member_entries)


def test_qa_is_not_suppressed(m13_package):
    codes = {item.code for item in m13_package.qa}
    for code in (
            "ENGINEERING_APPROVAL_ABSENT",
            "QA_MISSING_DIMENSION",
            "QA_UNRESOLVED_CONNECTION_APPLICABILITY",
            "QA_MEMBER_LENGTH_MISSING",
            "QA_BOM_ITEM_NOT_ESTABLISHED"):
        assert code in codes, code
    assert len(m13_package.qa) >= 700
    assert len(m13_package.manifest["artifacts"]) == 59


def test_release_gates_are_preserved(m13_package):
    readiness = m13_package.readiness
    assert readiness.package_generated is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == (
        "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION")
    for part in m13_package.package.parts:
        assert part.approval_status == "NOT_APPROVED"
    assert m13_package.package.fabrication_ready is False


def test_output_is_deterministic(tmp_path):
    first = _build_package(tmp_path / "first")
    second = _build_package(tmp_path / "second")
    assert first.manifest["counts"] == second.manifest["counts"]
    assert first.manifest["drawing_register"] == second.manifest["drawing_register"]
    assert first.manifest["schedules"] == second.manifest["schedules"]
    assert first.manifest["bom"] == second.manifest["bom"]
    assert first.manifest["qa"] == second.manifest["qa"]
    assert first.manifest["readiness"] == second.manifest["readiness"]
    assert [item["sha256"] for item in first.manifest["artifacts"]] == [
        item["sha256"] for item in second.manifest["artifacts"]]


# ======================================================================================
# 6. Component evidence admission
# ======================================================================================
def test_new_component_record_is_review_eligible_but_not_fabrication_ready(recovery):
    closure = {
        item.component_id: item for item in recovery.components}[
        "SS-32-S102-P12-01"]
    record = _new_record(closure)
    from app.cad_engine.component_evidence import (
        admit_operational_record,
        assess_fabrication_ready,
        assess_review_drawing,
    )
    admitted = admit_operational_record(record)
    assert assess_review_drawing(admitted).allowed is True
    assert assess_fabrication_ready(admitted).allowed is False
    assert admitted.approval_status == "NOT_APPROVED"


def test_existing_component_original_is_retained_in_the_recovery_model(m13_package):
    # The M6B recovery model still carries the original M4 values beside the M13 update.
    part_recoveries = [
        item for item in m13_package.package.part_recoveries
        if item.part_id == "SS-PT-0001"]
    assert part_recoveries
    assert any(
        item.recovered_evidence.get("printed_text")
        for item in part_recoveries)
    assert any(
        "190" in str(item.original_values.get("dimensions", ""))
        for item in part_recoveries)
