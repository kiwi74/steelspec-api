"""M35 — downstream package integration and preservation tests.

Verifies the M35 package registers, schedules, BOM integration, QA/unresolved
traceability, rendered geometry sheets, release gates, coherence audit and
M30-M34 preservation.  These tests never modify the package.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.package_coherence_audit import audit_package

REPO = Path(__file__).resolve().parents[1]
M30 = REPO / "artifacts" / "a006-m30-production-package"
M31 = REPO / "artifacts" / "a006-m31-production-package"
M32 = REPO / "artifacts" / "a006-m32-production-package"
M33 = REPO / "artifacts" / "a006-m33-production-package"
M34 = REPO / "artifacts" / "a006-m34-production-package"
M35 = REPO / "artifacts" / "a006-m35-production-package"
RECOVERY = REPO / "artifacts" / "a006-m35-recovery"
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)


def _require() -> None:
    if not M35.is_dir():
        pytest.skip("the M35 package has not been built")


def _read(relative: str):
    return json.loads((M35 / relative).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pdf_text(path: Path) -> str:
    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


@pytest.fixture(scope="module")
def manifest():
    _require()
    return _read("package-manifest.json")


def test_package_counts_and_status_totals(manifest):
    counts = manifest["counts"]
    assert counts["m35_component_count"] == 16
    assert counts["m35_connection_count"] == 26
    assert counts["m35_component_sheets"] == 16
    assert counts["m35_connection_sheets"] == 7
    assert counts["m35_components_geometrically_complete"] == 0
    assert counts["m35_components_partial"] == 16
    assert counts["m35_components_not_reconstructable"] == 0
    assert counts["m35_connections_geometrically_complete"] == 0
    assert counts["m35_connections_partial"] == 19
    assert counts["m35_connections_not_reconstructable"] == 7
    assert counts["m35_outline_complete_components"] == 6
    assert counts["m35_components_with_hole_pattern"] == 1
    assert counts["m35_components_with_hole_diameter"] == 0
    assert counts["m35_conflicted_fields"] == 1
    assert counts["m35_fabrication_ready"] is False
    assert counts["admitted_parts"] == 16
    assert counts["connections"] == 26
    block = manifest["m35_component_connection_geometry"]
    assert block["four_release_gates_false"] is True
    assert block["fabrication_side_evidence_accessed"] is False
    assert block["component_summary"]["fabrication_ready_count"] == 0
    assert block["connection_summary"]["fabrication_ready_count"] == 0


def test_every_package_file_is_hashed_in_the_manifest(manifest):
    listed = {item["path"]: item for item in manifest["artifacts"]}
    actual = {
        str(path.relative_to(M35)) for path in M35.rglob("*")
        if path.is_file() and path.name != "package-manifest.json"}
    assert set(listed) == actual
    for relative, item in listed.items():
        path = M35 / relative
        assert path.stat().st_size == item["byte_size"], relative
        assert _sha256(path) == item["sha256"], relative


def test_component_and_connection_registers_are_consistent():
    components = _read("registers/component-geometry-register.json")
    connections = _read("registers/connection-geometry-register.json")
    assert components["component_count"] == 16
    assert len(components["components"]) == 16
    assert connections["connection_count"] == 26
    assert len(connections["connections"]) == 26

    by_id = {item["component_id"]: item for item in components["components"]}
    plate = by_id["SS-PT-0014"]
    assert plate["geometry_status"] == "PARTIALLY_RECONSTRUCTABLE"
    assert plate["outline_complete"] is True
    assert plate["outline"]["length"]["value"] == 350
    assert plate["outline"]["width"]["value"] == 250
    assert plate["outline"]["thickness"]["value"] == 10
    assert plate["hole_pattern_established"] is True
    assert plate["hole_diameters_established"] is False
    assert [
        item["centre"]["value"] for item in plate["holes"]] == [
        [170.0, 40.0], [320.0, 40.0], [170.0, 210.0], [320.0, 210.0]]
    grade = next(
        item for item in plate["fastener_fields"]
        if item["field"] == "bolt_grade")
    assert grade["status"] == "CONFLICTED"
    assert grade["established"] is False
    assert grade["value"] == "8.8"

    cleat = by_id["SS-PT-0013"]
    assert cleat["outline_complete"] is False
    assert cleat["holes"] == []
    cleat_grade = next(
        item for item in cleat["fastener_fields"]
        if item["field"] == "bolt_grade")
    assert cleat_grade["status"] == "FACT"
    assert cleat_grade["established"] is True
    assert cleat_grade["value"] == "8.8"

    by_connection = {
        item["connection_id"]: item for item in connections["connections"]}
    connection = by_connection["SS-CX-0024"]
    assert connection["geometry_status"] == "PARTIALLY_RECONSTRUCTABLE"
    kinds = {
        item["fastener_kind"]: item
        for item in connection["fastener_groups"]}
    assert set(kinds) == {"BOLT", "CHEMICAL_ANCHOR"}
    assert kinds["BOLT"]["quantity"] == 2
    assert kinds["BOLT"]["grade"] == "8.8"
    assert kinds["BOLT"]["grade_admitted"] is True
    assert kinds["CHEMICAL_ANCHOR"]["quantity"] == 4
    assert kinds["CHEMICAL_ANCHOR"]["grade"] == "8.8"
    assert kinds["CHEMICAL_ANCHOR"]["grade_status"] == "CONFLICTED"
    assert kinds["CHEMICAL_ANCHOR"]["grade_admitted"] is False
    assert kinds["CHEMICAL_ANCHOR"]["positions_established"] is True
    assert kinds["BOLT"]["positions_established"] is False


def test_conflict_register_preserves_m30b_and_proposes_no_replacement():
    register = _read("registers/geometry-conflict-register.json")
    assert register["count"] == 1
    record = register["conflicts"][0]
    assert record["entity_id"] == "SS-PT-0014"
    assert record["field"] == "bolt_grade"
    assert record["recorded_value"] == "8.8"
    assert record["admitted"] is False
    assert record["replacement_value_proposed"] is False
    assert record["conflict_id"] == "M30B-SS-PT-0014-ANCHOR-GRADE"
    assert any("M30B" in item for item in record["citations"])
    assert any(
        "38958_60 Sarsfield Structural drawings.pdf" in item
        for item in record["citations"])
    assert "SS-CX-0024" in record["propagated_to"]


def test_bom_and_schedules_carry_the_geometry_integration():
    bom = _read("bom/bill-of-materials.json")
    rows = {row.get("steel_spec_id"): row for row in bom["rows"]}
    plate = rows["SS-PT-0014"]["component_geometry"]
    assert plate["geometry_status"] == "PARTIALLY_RECONSTRUCTABLE"
    assert plate["fastener_grade"] == "8.8"
    assert plate["fastener_grade_status"] == "CONFLICTED"
    assert plate["fastener_grade_admitted"] is False
    assert plate["hole_diameters_established"] is False
    assert plate["drawing_path"]
    cleat = rows["SS-PT-0013"]["component_geometry"]
    assert cleat["fastener_grade_status"] == "FACT"
    assert cleat["fastener_grade_admitted"] is True
    assert "m35_component_connection_geometry" in bom

    plate_schedule = {
        row["part_id"]: row
        for row in _read("schedules/plate_schedule.json")}
    assert plate_schedule["SS-PT-0014"]["geometry_status"] == (
        "PARTIALLY_RECONSTRUCTABLE")
    assert plate_schedule["SS-PT-0014"]["component_geometry"][
        "fastener_grade_admitted"] is False

    connection_schedule = {
        row["connection_id"]: row
        for row in _read("schedules/connection_schedule.json")}
    connection = connection_schedule["SS-CX-0024"]
    assert connection["geometry_status"] == "PARTIALLY_RECONSTRUCTABLE"
    assert connection["connection_geometry"]["fasteners_complete"] is False
    assert connection["connection_geometry"]["interfaces_established"] is False
    groups = {
        item["fastener_kind"]: item
        for item in connection["connection_geometry"]["fastener_groups"]}
    assert groups["BOLT"]["grade_status"] == "FACT"
    assert groups["CHEMICAL_ANCHOR"]["grade_status"] == "CONFLICTED"


def test_unresolved_and_qa_registers_are_traceable(manifest):
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    m35_qa = [
        item for item in qa["records"]
        if str(item.get("source_engine")) == "M35"]
    m35_unresolved = [
        item for item in unresolved["records"]
        if str(item.get("source_engine")) == "M35"]
    assert len(m35_qa) == 43
    assert len(m35_unresolved) == 43
    qa_ids = {str(item.get("issue_id")) for item in qa["records"]}
    for record in m35_unresolved:
        assert str(record["issue_id"]) in qa_ids
        assert record["severity"] in ("CRITICAL", "BLOCKING")
        assert record["statement"]
        assert record["required_resolution"]
    assert unresolved["count"] == len(unresolved["records"])
    assert manifest["counts"]["qa_issues"] == len(qa["records"])
    assert manifest["counts"]["unresolved_engineering"] == len(
        unresolved["records"])
    codes = {item["code"] for item in m35_qa}
    assert "M35_ANCHOR_GRADE_CONFLICT" in codes
    assert "M35_COMPONENT_GEOMETRY_INCOMPLETE" in codes
    assert "M35_CONNECTION_GEOMETRY_INCOMPLETE" in codes


def test_completeness_register_integrates_geometry_without_changing_m23_counts():
    register = _read(
        "registers/whole-project-completeness-register.json")
    block = register["m35_component_connection_geometry"]
    assert block["component_summary"]["component_count"] == 16
    assert block["connection_summary"]["connection_count"] == 26
    assert block["component_statuses"]["SS-PT-0014"] == (
        "PARTIALLY_RECONSTRUCTABLE")
    assert block["component_statuses"]["SS-PT-0013"] == (
        "PARTIALLY_RECONSTRUCTABLE")
    assert block["fabrication_ready"] is False
    assert register["engineering_approved"] is False
    assert register["fabrication_ready"] is False
    assert register["independent_verification"] is False


def test_release_gates_remain_false():
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False, gate
    assert readiness["m35_component_connection_geometry"][
        "fabrication_ready"] is False
    assert readiness["m35_component_connection_geometry"][
        "engineering_approved"] is False


def test_all_geometry_sheets_are_not_for_fabrication():
    register = _read(
        "registers/component-connection-geometry-review-register.json")
    assert register["component_sheet_count"] == 16
    assert register["connection_sheet_count"] == 7
    assert "NOT FOR FABRICATION" in register["statement"].upper()
    for sheet in register["component_sheets"] + register["connection_sheets"]:
        assert sheet["not_for_fabrication"] is True
        assert sheet["banner"] == (
            "NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE")
        path = M35 / sheet["package_path"]
        assert path.is_file()
        assert _sha256(path) == sheet["sha256"]
        text = _pdf_text(path)
        assert "NOT FOR FABRICATION" in text.upper()
        assert not re.search(r"Ø\s*\d", text), (
            f"{sheet['drawing_number']} contains a fabricated hole diameter")
        if sheet["drawing_class"] == "COMPONENT_GEOMETRY_RECONSTRUCTION":
            assert sheet["component_id"] in text
        else:
            assert sheet["connection_id"] in text


def test_ss_pt_0014_sheet_shows_anchors_and_no_diameter():
    register = _read(
        "registers/component-connection-geometry-review-register.json")
    sheet = next(
        item for item in register["component_sheets"]
        if item["component_id"] == "SS-PT-0014")
    text = _pdf_text(M35 / sheet["package_path"])
    assert "CHEMICAL ANCHOR" in text
    assert "Ø NOT ESTABLISHED" in text
    assert "350" in text and "250" in text and "10 mm" in text


def test_provenance_register_has_no_unsourced_established_values():
    register = _read("registers/geometry-provenance-register.json")
    assert register["record_count"] > 0
    for record in register["records"]:
        assert record["established"] is True
        source = record["source"]
        assert source is not None
        assert source["file_name"]
        assert source["citation"]
        if record["status"] == "DERIVED":
            assert record["calculation"]


def test_missing_register_records_every_blocker_with_a_reason():
    register = _read("registers/geometry-missing-field-register.json")
    assert register["record_count"] > 0
    for record in register["records"]:
        assert record["status"] in ("UNRESOLVED", "NOT_ESTABLISHED")
        assert record["reason"]
        assert record["blocking"] is True


def test_m30_to_m34_packages_are_unchanged():
    for root in (M30, M31, M32, M33, M34):
        manifest = json.loads(
            (root / "package-manifest.json").read_text(encoding="utf-8"))
        for item in manifest["artifacts"]:
            path = root / item["path"]
            assert path.is_file(), item["path"]
            assert _sha256(path) == item["sha256"], item["path"]
    preservation = json.loads(
        (RECOVERY / "preservation-verification.json").read_text(
            encoding="utf-8"))
    assert preservation["mismatches"] == []
    for key in (
            "m30_package_unchanged", "m31_package_unchanged",
            "m32_package_unchanged", "m33_package_unchanged",
            "m34_package_unchanged"):
        assert preservation[key] is True
    assert preservation["prohibited_source_access"] is False


def test_recovery_evidence_is_complete():
    for relative in (
            "pre-existing-dirty-baseline.json",
            "component-geometry-register.json",
            "connection-geometry-register.json",
            "geometry-provenance-register.json",
            "geometry-missing-field-register.json",
            "geometry-conflict-register.json",
            "component-connection-geometry-review-register.json",
            "package-manifest.json",
            "verification.json",
            "preservation-verification.json",
            "changed-file-manifest.json"):
        assert (RECOVERY / relative).is_file(), relative
    changed = json.loads(
        (RECOVERY / "changed-file-manifest.json").read_text(encoding="utf-8"))
    assert changed["files_modified"] == []
    assert changed["m30_m31_m32_m33_m34_unchanged"] is True
    verification = json.loads(
        (RECOVERY / "verification.json").read_text(encoding="utf-8"))
    assert verification["fabrication_side_evidence_accessed"] is False
    assert verification["m30_m31_m32_m33_m34_unchanged"] is True


def test_package_coherence_audit_accepts_with_known_limitation(manifest):
    counts = manifest["counts"]
    result = audit_package(
        M35,
        expected_counts={
            "schedule_records": counts["schedule_records"],
            "qa_issues": counts["qa_issues"],
            "unresolved_engineering": counts["unresolved_engineering"],
            "artifact_count": len(manifest["artifacts"]),
        },
        allowed_pdf_changes=TARGETED_M31_PDFS,
    )
    assert result.verdict in (
        "M29_ACCEPTED", "M29_ACCEPTED_WITH_LIMITATIONS")
    failures = [
        item for item in result.checks if item.status == "FAIL"]
    assert all(item.severity == "INFORMATIONAL" for item in failures)
    assert {item.check_id for item in failures} <= {"F09"}
