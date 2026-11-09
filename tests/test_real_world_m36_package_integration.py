"""M36 — downstream package integration and preservation tests.

Verifies the M36 registers, BOM/schedule integration, QA/unresolved traceability, verified
sheets, release gates, coherence audit and M30-M35 preservation.  These tests never modify the
package.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.package_coherence_audit import audit_package
from app.cad_engine.detail_41_s101_evidence import EXPECTED_SOURCE_SHA256

REPO = Path(__file__).resolve().parents[1]
M30 = REPO / "artifacts" / "a006-m30-production-package"
M31 = REPO / "artifacts" / "a006-m31-production-package"
M32 = REPO / "artifacts" / "a006-m32-production-package"
M33 = REPO / "artifacts" / "a006-m33-production-package"
M34 = REPO / "artifacts" / "a006-m34-production-package"
M35 = REPO / "artifacts" / "a006-m35-production-package"
M36 = REPO / "artifacts" / "a006-m36-production-package"
RECOVERY = REPO / "artifacts" / "a006-m36-recovery"
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)


def _require() -> None:
    if not M36.is_dir():
        pytest.skip("the M36 package has not been built")


def _read(relative: str):
    return json.loads((M36 / relative).read_text(encoding="utf-8"))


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


def test_package_counts(manifest):
    counts = manifest["counts"]
    assert counts["m36_page_verified_components"] == 2
    assert counts["m36_page_verified_connections"] == 1
    assert counts["m36_detail_label_located"] == 24
    assert counts["m36_detail_label_not_located"] == 13
    assert counts["m36_established_features"] == 14
    assert counts["m36_conflicted_fields"] == 2
    assert counts["m36_unresolved_candidates"] == 18
    assert counts["m36_verified_sheets"] == 3
    assert counts["m36_fabrication_ready"] is False
    assert counts["qa_issues"] == 782
    assert counts["unresolved_engineering"] == 191
    assert counts["schedule_records"] == 222
    block = manifest["m36_design_detail_feature_binding"]
    assert block["detail_reference"] == "41/S101"
    assert block["source_page"] == "S402 page 13 rev B"
    assert block["source_sha256"] == EXPECTED_SOURCE_SHA256
    assert block["four_release_gates_false"] is True
    assert block["fabrication_side_evidence_accessed"] is False


def test_every_package_file_is_hashed(manifest):
    listed = {item["path"]: item for item in manifest["artifacts"]}
    actual = {
        str(path.relative_to(M36)) for path in M36.rglob("*")
        if path.is_file() and path.name != "package-manifest.json"}
    assert set(listed) == actual
    for relative, item in listed.items():
        path = M36 / relative
        assert path.stat().st_size == item["byte_size"], relative
        assert _sha256(path) == item["sha256"], relative


def test_source_verification_register(manifest):
    register = _read("registers/m36-source-verification-register.json")
    assert register["status"] == "VERIFIED"
    assert register["expected_sha256"] == EXPECTED_SOURCE_SHA256
    assert register["actual_sha256"] == EXPECTED_SOURCE_SHA256
    assert register["source"]["file_name"] == (
        "38958_60 Sarsfield Structural drawings.pdf")
    assert register["source"]["page_count"] == 13
    page = register["page_identity"]
    assert page["page_number"] == 13
    assert page["drawing_number"] == "S402"
    assert page["revision"] == "B"
    assert "S402" in register["title_block_ocr"].upper()
    assert manifest["m36_design_detail_feature_binding"]["source_sha256"] == (
        EXPECTED_SOURCE_SHA256)


def test_detail_verification_register():
    register = _read("registers/m36-detail-verification-register.json")
    detail = register["detail"]
    assert detail["detail_reference"] == "41/S101"
    assert detail["drawing_number"] == "S402"
    assert detail["revision"] == "B"
    assert detail["page_number"] == 13
    assert detail["scale"] == "1:10"
    leaders = {item["target_feature_id"]: item for item in register["leaders"]}
    assert set(leaders) == {"SS-PT-0013", "SS-PT-0014"}
    for leader in leaders.values():
        assert leader["association_status"] == "VERIFIED"
        assert leader["text_to_leader_distance_pt"] <= 8.0
        assert leader["arrow_to_target_distance_pt"] <= 3.0
    chains = {item["chain_id"]: item for item in register["chains"]}
    assert chains["D41-HORIZONTAL"]["labels"] == [170.0, 150.0, 30.0]
    assert chains["D41-HORIZONTAL"]["total"] == 350.0
    assert chains["D41-VERTICAL"]["labels"] == [40.0, 170.0, 40.0]
    assert chains["D41-VERTICAL"]["total"] == 250.0
    assert "not a scaled measurement" in chains["D41-VERTICAL"]["calculation"]
    assert len(register["hole_bindings"]) == 4
    assert all(
        item["status"] == "DERIVED" for item in register["hole_bindings"])
    assert register["weld_verification"]["detail_has_weld_callout"] is False
    assert register["weld_verification"]["verified_status"] == "NOT_ESTABLISHED"
    assert register["weld_verification"]["conflict_id"] == (
        "M36-SS-PT-0013-WELD-MISATTRIBUTION")
    assert register["member_applicability"]["status"] == "NOT_ESTABLISHED"
    conflicts = {item["conflict_id"] for item in register["conflicts"]}
    assert conflicts == {
        "M36-SS-PT-0013-WELD-MISATTRIBUTION",
        "M30B-SS-PT-0014-ANCHOR-GRADE",
    }


def test_component_feature_binding_register():
    register = _read("registers/m36-component-feature-binding-register.json")
    assert register["component_count"] == 16
    assert register["page_verified_count"] == 2
    rows = {item["component_id"]: item for item in register["components"]}
    plate = rows["SS-PT-0014"]
    assert plate["verification_status"] == "PAGE_VERIFIED"
    features = {item["field"]: item for item in plate["established_features"]}
    assert features["outline_length_mm"]["value"] == 350.0
    assert features["outline_length_mm"]["status"] == "DERIVED"
    assert features["outline_width_mm"]["value"] == 250.0
    assert features["outline_width_mm"]["status"] == "DERIVED"
    assert features["outline_thickness_mm"]["value"] == 10.0
    assert features["outline_thickness_mm"]["status"] == "FACT"
    hole_centres = [
        features[f"hole_{index:03d}_centre_mm"]["value"]
        for index in range(1, 5)]
    assert hole_centres == [
        [170.0, 40.0], [320.0, 40.0], [170.0, 210.0], [320.0, 210.0]]
    assert all(
        features[f"hole_{index:03d}_centre_mm"]["status"] == "DERIVED"
        for index in range(1, 5))
    fastener = {
        item["field"]: item for item in plate["fastener_fields"]}
    assert fastener["bolt_size"]["value"] == "M16"
    assert fastener["bolt_quantity"]["value"] == 4
    assert fastener["bolt_grade"]["status"] == "CONFLICTED"
    assert fastener["bolt_grade"]["value"] == "8.8"
    assert fastener["bolt_grade"]["established"] is False
    assert fastener["fastener_type"]["value"] == "CHEMICAL_ANCHOR"

    cleat = rows["SS-PT-0013"]
    assert cleat["verification_status"] == "PAGE_VERIFIED"
    cleat_features = {
        item["field"]: item for item in cleat["established_features"]}
    assert "outline_length_mm" not in cleat_features
    assert cleat_features["outline_thickness_mm"]["value"] == 10.0
    cleat_fastener = {
        item["field"]: item for item in cleat["fastener_fields"]}
    assert cleat_fastener["bolt_quantity"]["value"] == 2
    assert cleat_fastener["bolt_grade"]["value"] == "8.8/S"
    assert cleat_fastener["bolt_grade"]["status"] == "FACT"
    assert cleat_fastener["bolt_grade"]["established"] is True


def test_connection_feature_binding_register():
    register = _read("registers/m36-connection-feature-binding-register.json")
    assert register["connection_count"] == 26
    assert register["page_verified_count"] == 1
    row = next(
        item for item in register["connections"]
        if item["connection_id"] == "SS-CX-0024")
    assert row["verification_status"] == "PAGE_VERIFIED"
    groups = {
        item["fastener_kind"]: item for item in row["fastener_groups"]}
    assert set(groups) == {"BOLT", "CHEMICAL_ANCHOR"}
    assert groups["BOLT"]["quantity"] == 2
    assert groups["BOLT"]["grade"] == "8.8/S"
    assert groups["BOLT"]["grade_status"] == "FACT"
    assert groups["BOLT"]["grade_admitted"] is True
    assert groups["BOLT"]["hole_diameter_status"] == "NOT_ESTABLISHED"
    assert groups["BOLT"]["position_count"] == 0
    assert groups["CHEMICAL_ANCHOR"]["quantity"] == 4
    assert groups["CHEMICAL_ANCHOR"]["grade"] == "8.8"
    assert groups["CHEMICAL_ANCHOR"]["grade_status"] == "CONFLICTED"
    assert groups["CHEMICAL_ANCHOR"]["grade_admitted"] is False
    assert groups["CHEMICAL_ANCHOR"]["position_count"] == 4
    assert row["welds"] == []
    assert "member applicability not printed" in row["limitations"]


def test_fastener_register_keeps_every_property_separate():
    register = _read("registers/m36-fastener-verification-register.json")
    assert register["record_count"] == 60
    for record in register["records"]:
        if record.get("group_id") and record.get("connection_id"):
            assert record["hole_diameter_status"] == "NOT_ESTABLISHED"
            assert record["edge_distance_status"] == "NOT_ESTABLISHED"
            assert record["pitch_status"] == "NOT_ESTABLISHED"
            assert record["gauge_status"] == "NOT_ESTABLISHED"


def test_weld_register_records_the_m35_claim_as_a_conflict():
    register = _read("registers/m36-weld-verification-register.json")
    assert register["record_count"] == 17
    cleat = next(
        item for item in register["records"]
        if item.get("component_id") == "SS-PT-0013")
    assert cleat["m36_verification_status"] == "CONFLICTED"
    assert cleat["conflict_id"] == "M36-SS-PT-0013-WELD-MISATTRIBUTION"
    assert cleat["m35_recorded_weld"]["type"] == "fillet weld"
    assert cleat["m35_recorded_weld"]["size"] == 6
    assert register["detail_weld_verification"][
        "detail_has_weld_callout"] is False
    assert register["detail_weld_verification"][
        "replacement_value_proposed"] is False


def test_unresolved_feature_candidates_are_explicit():
    register = _read("registers/m36-unresolved-feature-candidate-register.json")
    assert register["count"] == 18
    for record in register["records"]:
        assert record["status"] == "UNRESOLVED"
        assert record["reason"]


def test_bom_and_schedule_integration():
    bom = _read("bom/bill-of-materials.json")
    rows = {row.get("steel_spec_id"): row for row in bom["rows"]}
    plate = rows["SS-PT-0014"]["m36_component_verification"]
    assert plate["verification_status"] == "PAGE_VERIFIED"
    assert plate["fastener_grade_status"] == "CONFLICTED"
    assert plate["fastener_grade_admitted"] is False
    assert "connection_ids" in rows["SS-PT-0014"]
    assert rows["SS-PT-0014"]["m36_connection_verification"][
        "verification_status"] == "PAGE_VERIFIED"
    assert "m36_design_detail_feature_binding" in bom

    plate_schedule = {
        row["part_id"]: row
        for row in _read("schedules/plate_schedule.json")}
    assert plate_schedule["SS-PT-0014"]["m36_verification_status"] == (
        "PAGE_VERIFIED")
    assert plate_schedule["SS-PT-0013"]["m36_verification_status"] == (
        "PAGE_VERIFIED")
    connection_schedule = {
        row["connection_id"]: row
        for row in _read("schedules/connection_schedule.json")}
    connection = connection_schedule["SS-CX-0024"]
    assert connection["m36_verification_status"] == "PAGE_VERIFIED"
    assert connection["m36_welds"] == []
    kinds = {
        item["fastener_kind"]: item
        for item in connection["m36_fastener_groups"]}
    assert kinds["BOLT"]["grade"] == "8.8/S"
    assert kinds["CHEMICAL_ANCHOR"]["grade_status"] == "CONFLICTED"


def test_completeness_and_readiness_integration():
    completeness = _read(
        "registers/whole-project-completeness-register.json")
    block = completeness["m36_design_detail_feature_binding"]
    assert block["detail_reference"] == "41/S101"
    assert block["fabrication_ready"] is False
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert readiness["m36_design_detail_feature_binding"][
        "fabrication_ready"] is False


def test_qa_and_unresolved_traceability(manifest):
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    m36_qa = [
        item for item in qa["records"]
        if str(item.get("source_engine")) == "M36"]
    m36_unresolved = [
        item for item in unresolved["records"]
        if str(item.get("source_engine")) == "M36"]
    assert len(m36_qa) == 6
    assert len(m36_unresolved) == 3
    qa_ids = {str(item.get("issue_id")) for item in qa["records"]}
    for record in m36_unresolved:
        assert str(record["issue_id"]) in qa_ids
        assert record["severity"] in ("CRITICAL", "BLOCKING")
        assert record["statement"]
        assert record["required_resolution"]
    codes = {item["code"] for item in m36_qa}
    assert "M36_WELD_EVIDENCE_NOT_VERIFIED" in codes
    assert "M36_ANCHOR_GRADE_CONFLICT_REVERIFIED" in codes
    assert "M36_MEMBER_APPLICABILITY_NOT_PRINTED" in codes
    assert manifest["counts"]["qa_issues"] == len(qa["records"])
    assert manifest["counts"]["unresolved_engineering"] == len(
        unresolved["records"])


def test_verified_sheets_are_not_for_fabrication():
    register = _read("registers/m36-review-register.json")
    assert register["sheet_count"] == 3
    assert "NOT FOR FABRICATION" in register["statement"].upper()
    for sheet in register["sheets"]:
        assert sheet["not_for_fabrication"] is True
        path = M36 / sheet["package_path"]
        assert path.is_file()
        assert _sha256(path) == sheet["sha256"]
        text = _pdf_text(path)
        assert "NOT FOR FABRICATION" in text.upper()
        assert sheet["entity_id"] in text
        assert not re.search(r"Ø\s*\d", text)
        assert "PAGE_VERIFIED" in text


def test_m30_to_m35_packages_are_unchanged():
    for root in (M30, M31, M32, M33, M34, M35):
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
            "m34_package_unchanged", "m35_package_unchanged"):
        assert preservation[key] is True
    assert preservation["prohibited_source_access"] is False


def test_recovery_evidence_is_complete():
    for relative in (
            "pre-existing-dirty-baseline.json",
            "m36-source-verification-register.json",
            "m36-page-observation-register.json",
            "m36-detail-verification-register.json",
            "m36-component-feature-binding-register.json",
            "m36-connection-feature-binding-register.json",
            "m36-fastener-verification-register.json",
            "m36-weld-verification-register.json",
            "m36-unresolved-feature-candidate-register.json",
            "package-manifest.json",
            "verification.json",
            "preservation-verification.json",
            "changed-file-manifest.json"):
        assert (RECOVERY / relative).is_file(), relative
    changed = json.loads(
        (RECOVERY / "changed-file-manifest.json").read_text(encoding="utf-8"))
    assert changed["files_modified"] == []
    assert changed["m30_m31_m32_m33_m34_m35_unchanged"] is True
    verification = json.loads(
        (RECOVERY / "verification.json").read_text(encoding="utf-8"))
    assert verification["fabrication_side_evidence_accessed"] is False
    assert verification["m30_m31_m32_m33_m34_m35_unchanged"] is True


def test_package_coherence_audit_accepts_with_known_limitation(manifest):
    counts = manifest["counts"]
    result = audit_package(
        M36,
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
