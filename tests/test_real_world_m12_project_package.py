"""M12 — END-TO-END PROJECT PACKAGE ASSEMBLY ENGINE.

Focused tests over the real admitted Sarsfield evidence and one synthetic prohibited-source
fixture. No database, Storage, network, secret or prohibited fabrication-side document is
used.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m12-package.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m12-package-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_schedule_enrichment import (  # noqa: E402
    load_enrichment,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    DRAWING_CLASS_ASSEMBLY,
    DRAWING_CLASS_CONNECTION,
    DRAWING_CLASS_MEMBER,
    DRAWING_CLASS_PART,
    DRAWING_CLASS_PART_CANDIDATE,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    load_geometry_observations,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    BOM_CANDIDATE,
    BOM_DERIVED,
    BOM_ESTABLISHED,
    BOM_EXCLUDED,
    BOM_UNRESOLVED,
    DRAWING_QA_BLOCKED,
    DRAWING_QA_REVIEW,
    ProjectPackageResult,
    build_project_package,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    STRUCTURAL,
    build_store,
)
from tests.test_real_world_m7_design_fabrication_package import (  # noqa: E402
    _connection,
    _page,
    _store,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    PROJECT,
    _MultiSourceStore,
    _recoveries,
)

DATE = datetime.date(2026, 11, 6)
CAPTURES = Path(__file__).resolve().parents[1] / "artifacts" / "a006-design-source-captures"


def _build(output: Path, *, repository=None, overwrite=False) -> ProjectPackageResult:
    return build_project_package(
        PROJECT, output,
        repository=repository if repository is not None else _MultiSourceStore(),
        enrichment=load_enrichment(
            CAPTURES / "a006-design-member-schedule-enrichment.json"),
        location_evidence=load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        geometry_observations=load_geometry_observations(
            CAPTURES / "a006-design-member-geometry-evidence.json"),
        recoveries=_recoveries(),
        issue_date=DATE,
        overwrite=overwrite,
    )


@pytest.fixture(scope="module")
def real_result(tmp_path_factory):
    output = tmp_path_factory.mktemp("m12-real")
    return _build(output)


# ======================================================================================
# 1. Orchestration and package export
# ======================================================================================
def test_complete_project_package_orchestration(real_result):
    result = real_result
    manifest = result.manifest
    counts = manifest["counts"]
    assert counts["steel_candidate_members"] == 14
    assert counts["admitted_parts"] == 14
    assert counts["connections"] == 26
    assert counts["assemblies"] == 0
    assert counts["part_drawing_pdfs"] == 2
    assert counts["member_drawing_pdfs"] == 0
    assert counts["assembly_drawing_pdfs"] == 0
    assert counts["connection_drawing_pdfs"] == 21
    assert counts["drawing_pdfs_total"] == 23
    assert counts["drawing_register_entries"] == 57
    assert counts["blocked_drawing_entries"] == 34
    assert counts["confirmed_bom_items"] == 0
    assert counts["candidate_bom_items"] == 3
    assert manifest["readiness"]["review_package_available"] is True
    assert manifest["readiness"]["fabrication_ready"] is False


def test_package_export_has_every_required_deliverable(real_result):
    root = Path(real_result.output_dir)
    required = (
        "package-manifest.json",
        "package-readiness.json",
        "drawing-production/drawing-manifest.json",
        "drawing-production/drawing-plan.json",
        "drawing-production/drawing-qa-register.json",
        "reconstruction/member-reconstruction-manifest.json",
        "registers/drawing-register.json",
        "registers/project-qa-register.json",
        "registers/unresolved-engineering-register.json",
        "registers/source-revision-register.json",
        "schedules/member_schedule.json",
        "schedules/plate_schedule.json",
        "schedules/bolt_schedule.json",
        "schedules/weld_schedule.json",
        "schedules/connection_schedule.json",
        "schedules/assembly_schedule.json",
        "schedules/material_schedule.json",
        "schedules/drawing_register.json",
        "bom/bill-of-materials.json",
    )
    for relative in required:
        assert (root / relative).exists(), relative


def test_existing_part_and_connection_drawings_remain_intact(real_result):
    result = real_result
    part_artifacts = [
        item for item in result.drawing_result.artifacts
        if item.drawing_class == DRAWING_CLASS_PART]
    connection_artifacts = [
        item for item in result.drawing_result.artifacts
        if item.drawing_class == DRAWING_CLASS_CONNECTION]
    assert len(part_artifacts) == 2
    assert len(connection_artifacts) == 21
    root = Path(result.output_dir) / "drawing-production"
    for artifact in part_artifacts + connection_artifacts:
        assert (root / artifact.path).exists()
    assert result.manifest["drawing_manifest_sha256"] == (
        "9bec20a7fbdec0bb97d35f1f699c90c7b4dda97bfc1840e5cc2492a3a81ad0da")


# ======================================================================================
# 2. Drawing register
# ======================================================================================
def test_drawing_register_accounts_for_every_generated_and_blocked_drawing(real_result):
    register = real_result.drawing_register
    assert len(register) == 57
    by_category = {
        category: [item for item in register if item.category == category]
        for category in (
            DRAWING_CLASS_PART, DRAWING_CLASS_MEMBER,
            DRAWING_CLASS_ASSEMBLY, DRAWING_CLASS_CONNECTION,
            DRAWING_CLASS_PART_CANDIDATE)}
    assert len(by_category[DRAWING_CLASS_PART]) == 14
    assert len(by_category[DRAWING_CLASS_MEMBER]) == 14
    assert len(by_category[DRAWING_CLASS_ASSEMBLY]) == 0
    assert len(by_category[DRAWING_CLASS_CONNECTION]) == 26
    assert len(by_category[DRAWING_CLASS_PART_CANDIDATE]) == 3
    blocked = [item for item in register if item.output_filename is None]
    assert len(blocked) == 34
    assert all(item.blockers for item in blocked)
    assert all(item.qa_status == DRAWING_QA_BLOCKED for item in blocked)
    generated = [item for item in register if item.output_filename]
    assert len(generated) == 23
    assert all(item.qa_status == DRAWING_QA_REVIEW for item in generated)


def test_drawing_identities_are_unique_and_well_formed(real_result):
    register = real_result.drawing_register
    numbers = [item.drawing_number for item in register]
    assert len(numbers) == len(set(numbers))
    identities = [item.drawing_id for item in register]
    assert len(identities) == len(set(identities))
    for item in register:
        assert item.drawing_number.startswith("SS-DWG-")
        for forbidden in ("A006", "FAB-", "ISO-", "ASSY"):
            assert forbidden not in item.drawing_number
        assert item.related_identity
        assert item.manifest_reference


def test_blocked_accounting_is_complete(real_result):
    register = real_result.drawing_register
    blocked = [item for item in register if item.output_filename is None]
    counts = {
        category: sum(1 for item in blocked if item.category == category)
        for category in (
            DRAWING_CLASS_PART, DRAWING_CLASS_MEMBER,
            DRAWING_CLASS_ASSEMBLY, DRAWING_CLASS_CONNECTION,
            DRAWING_CLASS_PART_CANDIDATE)}
    assert counts[DRAWING_CLASS_PART] == 12
    assert counts[DRAWING_CLASS_MEMBER] == 14
    assert counts[DRAWING_CLASS_ASSEMBLY] == 0
    assert counts[DRAWING_CLASS_CONNECTION] == 5
    assert counts[DRAWING_CLASS_PART_CANDIDATE] == 3


def test_drawing_cross_references_are_valid(real_result):
    codes = {item.code for item in real_result.qa}
    assert "QA_BROKEN_MEMBER_REFERENCE" not in codes
    assert "QA_BROKEN_CONNECTION_REFERENCE" not in codes
    assert "QA_SCHEDULE_DRAWING_MISSING" not in codes
    assert "QA_DUPLICATE_DRAWING_IDENTITY" not in codes


# ======================================================================================
# 3. Schedules
# ======================================================================================
def test_coordinated_schedules_use_package_identities(real_result):
    schedules = real_result.schedules
    assert len(schedules["member_schedule"]) == 14
    assert len(schedules["plate_schedule"]) == 14
    assert len(schedules["bolt_schedule"]) == 20
    assert len(schedules["weld_schedule"]) == 2
    assert len(schedules["material_schedule"]) == 28
    assert len(schedules["connection_schedule"]) == 26
    assert len(schedules["assembly_schedule"]) == 0
    assert len(schedules["drawing_register"]) == 57
    for row in schedules["member_schedule"]:
        assert row["member_id"]
        assert row["drawing_number"]
    for row in schedules["plate_schedule"]:
        assert row["part_id"]
        assert row["drawing_number"]
    for row in schedules["connection_schedule"]:
        assert row["connection_id"]
        assert row["drawing_number"]
    assert all(
        item.code not in {
            "QA_SCHEDULE_DRAWING_MISSING", "QA_SCHEDULE_SOURCE_MISSING"}
        for item in real_result.qa)


# ======================================================================================
# 4. BOM
# ======================================================================================
def test_bom_separates_evidence_statuses_and_never_zeroes_missing_quantities(real_result):
    bom = real_result.bom
    counts = {
        status: sum(1 for item in bom if item.status == status)
        for status in (
            BOM_ESTABLISHED, BOM_DERIVED, BOM_CANDIDATE,
            BOM_UNRESOLVED, BOM_EXCLUDED)}
    assert counts == {
        BOM_ESTABLISHED: 0,
        BOM_DERIVED: 0,
        BOM_CANDIDATE: 3,
        BOM_UNRESOLVED: 28,
        BOM_EXCLUDED: 34,
    }
    for row in bom:
        assert row.bom_id.startswith("SS-BOM-")
        assert row.steel_spec_id
        if row.status in (BOM_UNRESOLVED, BOM_CANDIDATE):
            assert row.quantity is None or row.quantity > 0
        if row.status == BOM_CANDIDATE:
            assert row.reasons
    assert real_result.manifest["bom"]["counts"] == {
        BOM_ESTABLISHED: 0, BOM_DERIVED: 0, BOM_CANDIDATE: 3,
        BOM_UNRESOLVED: 28, BOM_EXCLUDED: 34}
    bom_file = json.loads(
        (Path(real_result.output_dir) / "bom" / "bill-of-materials.json").read_text())
    assert bom_file["quantity_complete"] is False


# ======================================================================================
# 5. QA, unresolved register and readiness
# ======================================================================================
def test_project_qa_aggregates_all_engines_without_suppression(real_result):
    qa = real_result.qa
    engines = {item.source_engine for item in qa}
    assert {"M8", "M9/M10", "M11", "M12"} <= engines
    severities = {item.severity for item in qa}
    assert {"CRITICAL", "BLOCKING", "INFORMATIONAL"} <= severities
    assert len(qa) == 703
    codes = {item.code for item in qa}
    for code in (
            "ENGINEERING_APPROVAL_ABSENT",
            "QA_MISSING_DIMENSION",
            "QA_UNRESOLVED_CONNECTION_APPLICABILITY",
            "QA_MEMBER_LENGTH_MISSING",
            "QA_BOM_ITEM_NOT_ESTABLISHED"):
        assert code in codes, code
    assert all(item.issue_id.startswith("SS-QA-") for item in qa)


def test_unresolved_engineering_register_is_populated(real_result):
    path = Path(real_result.output_dir) / "registers" / (
        "unresolved-engineering-register.json")
    register = json.loads(path.read_text())
    assert register["count"] > 0
    assert len(register["records"]) == register["count"]
    assert all(item["severity"] in ("CRITICAL", "BLOCKING")
               for item in register["records"])


def test_release_gates_preserve_all_safeguards(real_result):
    readiness = real_result.readiness
    assert readiness.package_generated is True
    assert readiness.design_evidence_complete is False
    assert readiness.drawing_consistency_passed is True
    assert readiness.review_package_available is True
    assert readiness.fabrication_ready is False
    assert readiness.engineering_approved is False
    assert readiness.independent_verification is False
    assert readiness.release_authorized is False
    assert readiness.status == "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION"
    assert readiness.blockers


def test_source_and_revision_register_is_complete(real_result):
    sources = json.loads(
        (Path(real_result.output_dir) / "registers" / (
            "source-revision-register.json")).read_text())
    assert len(sources["sources"]) == 3
    assert sum(1 for item in sources["sources"] if item["included"]) == 3
    assert sum(1 for item in sources["sources"] if not item["included"]) == 0
    assert {item["role"] for item in sources["sources"]} == {
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"}


# ======================================================================================
# 6. Manifest, checksums and determinism
# ======================================================================================
def test_manifest_artifacts_all_exist_and_checksums_match(real_result):
    root = Path(real_result.output_dir)
    manifest = json.loads((root / "package-manifest.json").read_text())
    assert manifest["schema"] == "steelspec-project-package-1"
    assert len(manifest["artifacts"]) == 55
    for artifact in manifest["artifacts"]:
        path = root / artifact["path"]
        assert path.exists(), artifact["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
        assert artifact["byte_size"] == path.stat().st_size
    assert manifest["drawing_manifest_sha256"] == (
        "9bec20a7fbdec0bb97d35f1f699c90c7b4dda97bfc1840e5cc2492a3a81ad0da")
    assert manifest["readiness"]["fabrication_ready"] is False


def test_package_output_is_deterministic(tmp_path):
    first = _build(tmp_path / "first")
    second = _build(tmp_path / "second")
    assert first.manifest["counts"] == second.manifest["counts"]
    assert first.manifest["drawing_register"] == second.manifest["drawing_register"]
    assert first.manifest["schedules"] == second.manifest["schedules"]
    assert first.manifest["bom"] == second.manifest["bom"]
    assert first.manifest["qa"] == second.manifest["qa"]
    assert first.manifest["readiness"] == second.manifest["readiness"]
    assert first.manifest["drawing_manifest_sha256"] == (
        second.manifest["drawing_manifest_sha256"])
    assert first.manifest["reconstruction_manifest_sha256"] == (
        second.manifest["reconstruction_manifest_sha256"])
    assert [item["sha256"] for item in first.manifest["artifacts"]] == [
        item["sha256"] for item in second.manifest["artifacts"]]
    assert hashlib.sha256(
        (Path(first.output_dir) / "package-manifest.json").read_bytes()
    ).hexdigest() == hashlib.sha256(
        (Path(second.output_dir) / "package-manifest.json").read_bytes()
    ).hexdigest()


# ======================================================================================
# 7. Prohibited sources
# ======================================================================================
def test_prohibited_fabrication_source_never_enters_the_package(tmp_path):
    store = build_store([
        {
            "source": STRUCTURAL,
            "document_id": "doc-structural",
            "drawing_id": "drawing-structural",
            "pages": [
                _page(12, connections=[_connection(detail="25/S101")])],
        },
        {
            "source": FABS,
            "document_id": "doc-fabs",
            "drawing_id": "drawing-fabs",
            "pages": [_page(
                44, connections=[_connection(detail="FAB-25/S101")],
                drawing="FAB-044", revision="2")],
        },
    ], project=PROJECT)
    result = _build(tmp_path, repository=store)
    assert all(
        item.source_id != FABRICATION_COMPARISON_SOURCE_ID
        for item in result.package.connections)
    assert not any(
        "FAB-044" in (item.source_drawing or "")
        or "FAB-25/S101" in (item.source_detail or "")
        for item in result.drawing_register)
    assert not any(
        "FAB-044" in json.dumps(row) for row in result.schedules.values())
    source_register = json.loads(
        (tmp_path / "registers" / "source-revision-register.json").read_text())
    assert any(
        item["source_id"] == FABRICATION_COMPARISON_SOURCE_ID
        and item["included"] is False
        for item in source_register["sources"])
    assert result.manifest["readiness"]["fabrication_ready"] is False
