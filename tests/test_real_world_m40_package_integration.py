"""M40 — package integration and preservation tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine.package_coherence_audit import audit_package

REPO = Path(__file__).resolve().parents[1]
M30 = REPO / "artifacts" / "a006-m30-production-package"
M31 = REPO / "artifacts" / "a006-m31-production-package"
M32 = REPO / "artifacts" / "a006-m32-production-package"
M33 = REPO / "artifacts" / "a006-m33-production-package"
M34 = REPO / "artifacts" / "a006-m34-production-package"
M35 = REPO / "artifacts" / "a006-m35-production-package"
M36 = REPO / "artifacts" / "a006-m36-production-package"
M37 = REPO / "artifacts" / "a006-m37-production-package"
M38 = REPO / "artifacts" / "a006-m38-production-package"
M39 = REPO / "artifacts" / "a006-m39-production-package"
M40 = REPO / "artifacts" / "a006-m40-production-package"
RECOVERY = REPO / "artifacts" / "a006-m40-recovery"
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)


def _require() -> None:
    if not M40.is_dir():
        pytest.skip("the M40 package has not been built")


def _read(relative: str):
    return json.loads((M40 / relative).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@pytest.fixture(scope="module")
def manifest():
    _require()
    return _read("package-manifest.json")


def test_package_counts(manifest):
    counts = manifest["counts"]
    assert counts["m40_critical_decision_count"] == 28
    assert counts["m40_m39_decision_count"] == 71
    assert counts["m40_production_response_count"] == 0
    assert counts["m40_responses_received"] == 0
    assert counts["m40_responses_admitted"] == 0
    assert counts["m40_responses_incomplete"] == 0
    assert counts["m40_responses_rejected"] == 0
    assert counts["m40_decisions_partially_resolved"] == 0
    assert counts["m40_decisions_awaiting_reverification"] == 0
    assert counts["m40_decisions_fully_reverified"] == 0
    assert counts["m40_decisions_still_blocking"] == 28
    assert counts["m40_synthetic_fixture_count"] == 12
    assert counts["m40_synthetic_fixtures_in_production"] == 0
    assert counts["m40_reverification_plan_count"] == 0
    assert counts["m40_fabrication_ready"] is False
    assert counts["qa_issues"] == 790
    assert counts["unresolved_engineering"] == 196
    assert counts["schedule_records"] == 229
    assert len(manifest["artifacts"]) == 324
    block = manifest["m40_engineering_response_intake"]
    assert block["four_release_gates_false"] is True
    assert block["synthetic_fixtures_in_production"] == 0
    assert block["m39_manifest_sha256"] == (
        "3a80fae7453bbd4042941e28331a482d158366dda737d09d299d2e29a303d4dc")


def test_every_package_file_is_hashed(manifest):
    listed = {item["path"]: item for item in manifest["artifacts"]}
    actual = {
        str(path.relative_to(M40)) for path in M40.rglob("*")
        if path.is_file() and path.name != "package-manifest.json"}
    assert set(listed) == actual
    for relative, item in listed.items():
        path = M40 / relative
        assert path.stat().st_size == item["byte_size"], relative
        assert _sha256(path) == item["sha256"], relative


def test_registers_and_empty_production_intake():
    assert _read("registers/m40-critical-decision-register.json")[
        "counts"]["critical_decisions"] == 28
    assert _read("registers/m40-response-intake-register.json")[
        "received_count"] == 0
    assert _read("registers/m40-response-document-register.json")[
        "count"] == 0
    assert _read("registers/m40-reverification-plan-register.json")[
        "count"] == 0
    assert _read("registers/m40-audit-provenance-register.json")[
        "event_count"] == 29
    fixtures = _read("registers/m40-synthetic-fixture-register.json")
    assert fixtures["loaded_into_production"] is False
    assert fixtures["fixture_count"] == 12
    review = _read("registers/m40-review-register.json")
    assert review["sheet_count"] == 0


def test_bom_and_schedule_integration():
    bom = _read("bom/bill-of-materials.json")
    rows = {row.get("steel_spec_id"): row for row in bom["rows"]}
    assert rows["SS-PT-0013"]["m40_critical_intake"]["critical_decision_ids"]
    assert rows["SS-PT-0013"]["m40_critical_intake"]["response_status"] == (
        "AWAITING_RESPONSE")
    assert "m40_engineering_response_intake" in bom
    plate_schedule = {
        row["part_id"]: row
        for row in _read("schedules/plate_schedule.json")}
    assert plate_schedule["SS-PT-0013"]["m40_critical_decision_ids"]
    assert plate_schedule["SS-PT-0013"]["m40_response_status"] == (
        "AWAITING_RESPONSE")
    connection_schedule = {
        row["connection_id"]: row
        for row in _read("schedules/connection_schedule.json")}
    assert connection_schedule["SS-CX-0009"]["m40_critical_decision_ids"]


def test_completeness_and_readiness():
    completeness = _read(
        "registers/whole-project-completeness-register.json")
    block = completeness["m40_engineering_response_intake"]
    assert block["summary"]["critical_decision_count"] == 28
    assert block["fabrication_ready"] is False
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert readiness["m40_engineering_response_intake"][
        "fabrication_ready"] is False


def test_qa_and_unresolved_traceability(manifest):
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    m40_qa = [
        item for item in qa["records"]
        if str(item.get("source_engine")) == "M40"]
    m40_unresolved = [
        item for item in unresolved["records"]
        if str(item.get("source_engine")) == "M40"]
    assert len(m40_qa) == 2
    assert len(m40_unresolved) == 1
    codes = {item["code"] for item in m40_qa}
    assert codes == {
        "M40_CRITICAL_RESPONSES_OUTSTANDING", "M40_RESPONSE_INTAKE_READY"}
    qa_ids = {str(item.get("issue_id")) for item in qa["records"]}
    for record in m40_unresolved:
        assert str(record["issue_id"]) in qa_ids
        assert record["severity"] in ("CRITICAL", "BLOCKING")
    assert manifest["counts"]["qa_issues"] == len(qa["records"])
    assert manifest["counts"]["unresolved_engineering"] == len(
        unresolved["records"])


def test_m30_to_m39_packages_are_unchanged():
    for root in (M30, M31, M32, M33, M34, M35, M36, M37, M38, M39):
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
            "m34_package_unchanged", "m35_package_unchanged",
            "m36_package_unchanged", "m37_package_unchanged",
            "m38_package_unchanged", "m39_package_unchanged"):
        assert preservation[key] is True
    assert preservation["prohibited_source_access"] is False


def test_recovery_evidence_is_complete():
    for relative in (
            "pre-existing-dirty-baseline.json",
            "m40-critical-decision-register.json",
            "m40-outstanding-critical-dashboard.json",
            "m40-response-intake-register.json",
            "m40-response-document-register.json",
            "m40-reverification-plan-register.json",
            "m40-audit-provenance-register.json",
            "m40-controlled-intake-specification.json",
            "m40-synthetic-fixture-register.json",
            "package-manifest.json",
            "verification.json",
            "preservation-verification.json",
            "changed-file-manifest.json"):
        assert (RECOVERY / relative).is_file(), relative
    changed = json.loads(
        (RECOVERY / "changed-file-manifest.json").read_text(encoding="utf-8"))
    assert changed["files_modified"] == []
    assert changed["m30_m31_m32_m33_m34_m35_m36_m37_m38_m39_unchanged"] is True


def test_package_coherence_audit_accepts_with_known_limitation(manifest):
    counts = manifest["counts"]
    result = audit_package(
        M40,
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
