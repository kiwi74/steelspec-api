"""M38 — package integration and preservation tests."""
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
RECOVERY = REPO / "artifacts" / "a006-m38-recovery"
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)


def _require() -> None:
    if not M38.is_dir():
        pytest.skip("the M38 package has not been built")


def _read(relative: str):
    return json.loads((M38 / relative).read_text(encoding="utf-8"))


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
    assert counts["m38_source_count"] == 3
    assert counts["m38_page_count"] == 96
    assert counts["m38_pages_with_words"] == 96
    assert counts["m38_m37_query_count"] == 437
    assert counts["m38_supplemental_query_count"] == 14
    assert counts["m38_query_count"] == 451
    assert counts["m38_resolved_query_count"] == 8
    assert counts["m38_genuinely_absent_count"] == 88
    assert counts["m38_conflicted_query_count"] == 5
    assert counts["m38_approval_required_count"] == 26
    assert counts["m38_decision_count"] == 71
    assert counts["m38_critical_decisions"] == 28
    assert counts["m38_cross_detail_check_count"] == 5
    assert counts["m38_fabrication_ready"] is False
    assert counts["qa_issues"] == 786
    assert counts["unresolved_engineering"] == 194
    assert counts["schedule_records"] == 229
    assert len(manifest["artifacts"]) == 282
    block = manifest["m38_source_coverage"]
    assert block["four_release_gates_false"] is True
    assert block["fabrication_side_evidence_accessed"] is False
    assert block["source_sha256"]["a006-design-structural-38958"].startswith(
        "2c46c0da")


def test_every_package_file_is_hashed(manifest):
    listed = {item["path"]: item for item in manifest["artifacts"]}
    actual = {
        str(path.relative_to(M38)) for path in M38.rglob("*")
        if path.is_file() and path.name != "package-manifest.json"}
    assert set(listed) == actual
    for relative, item in listed.items():
        path = M38 / relative
        assert path.stat().st_size == item["byte_size"], relative
        assert _sha256(path) == item["sha256"], relative


def test_registers_are_complete():
    source = _read("registers/m38-source-verification-register.json")
    assert len(source["sources"]) == 3
    assert all(item["verified"] for item in source["sources"])
    pages = _read("registers/m38-page-coverage-register.json")
    assert pages["page_count"] == 96
    assert pages["source_count"] == 3
    evidence = _read("registers/m38-design-evidence-register.json")
    assert evidence["record_count"] > 1000
    queries = _read("registers/m38-query-reassessment-register.json")
    assert queries["query_count"] == 451
    decisions = _read("registers/m38-engineering-decision-register.json")
    assert decisions["decision_count"] == 71
    clarifications = _read(
        "registers/m38-engineer-clarification-register.json")
    assert clarifications["count"] == 71
    cross = _read("registers/m38-cross-detail-check-register.json")
    assert cross["check_count"] == 5
    review = _read("registers/m38-review-register.json")
    assert review["sheet_count"] == 0
    assert "no drawings" in review["statement"].lower()


def test_bom_and_schedule_integration():
    bom = _read("bom/bill-of-materials.json")
    rows = {row.get("steel_spec_id"): row for row in bom["rows"]}
    assert "m38_query_reassessment" in rows["SS-PT-0001"]
    assert rows["SS-PT-0001"]["m38_query_reassessment"]["decision_ids"]
    assert "m38_source_coverage" in bom
    plate_schedule = {
        row["part_id"]: row
        for row in _read("schedules/plate_schedule.json")}
    assert plate_schedule["SS-PT-0014"]["m38_decision_ids"]
    assert plate_schedule["SS-PT-0014"]["m38_outcome_counts"]
    connection_schedule = {
        row["connection_id"]: row
        for row in _read("schedules/connection_schedule.json")}
    assert connection_schedule["SS-CX-0024"]["m38_decision_ids"]


def test_completeness_and_readiness():
    completeness = _read(
        "registers/whole-project-completeness-register.json")
    block = completeness["m38_source_coverage"]
    assert block["summary"]["decision_count"] == 71
    assert block["fabrication_ready"] is False
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert readiness["m38_source_coverage"]["fabrication_ready"] is False


def test_qa_and_unresolved_traceability(manifest):
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    m38_qa = [
        item for item in qa["records"]
        if str(item.get("source_engine")) == "M38"]
    m38_unresolved = [
        item for item in unresolved["records"]
        if str(item.get("source_engine")) == "M38"]
    assert len(m38_qa) == 2
    assert len(m38_unresolved) == 1
    codes = {item["code"] for item in m38_qa}
    assert codes == {
        "M38_ENGINEERING_DECISIONS_OPEN", "M38_SOURCE_COVERAGE_COMPLETE"}
    qa_ids = {str(item.get("issue_id")) for item in qa["records"]}
    for record in m38_unresolved:
        assert str(record["issue_id"]) in qa_ids
        assert record["severity"] in ("CRITICAL", "BLOCKING")
    assert manifest["counts"]["qa_issues"] == len(qa["records"])
    assert manifest["counts"]["unresolved_engineering"] == len(
        unresolved["records"])


def test_m30_to_m37_packages_are_unchanged():
    for root in (M30, M31, M32, M33, M34, M35, M36, M37):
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
            "m36_package_unchanged", "m37_package_unchanged"):
        assert preservation[key] is True
    assert preservation["prohibited_source_access"] is False


def test_recovery_evidence_is_complete():
    for relative in (
            "pre-existing-dirty-baseline.json",
            "source-verification.json",
            "m38-source-verification-register.json",
            "m38-page-coverage-register.json",
            "m38-design-evidence-register.json",
            "m38-query-reassessment-register.json",
            "m38-engineering-decision-register.json",
            "m38-engineer-clarification-register.json",
            "m38-cross-detail-check-register.json",
            "m38-source-coverage-gaps.json",
            "m38-readiness-assessment.json",
            "package-manifest.json",
            "verification.json",
            "preservation-verification.json",
            "changed-file-manifest.json"):
        assert (RECOVERY / relative).is_file(), relative
    changed = json.loads(
        (RECOVERY / "changed-file-manifest.json").read_text(encoding="utf-8"))
    assert changed["files_modified"] == []
    assert changed["m30_m31_m32_m33_m34_m35_m36_m37_unchanged"] is True


def test_package_coherence_audit_accepts_with_known_limitation(manifest):
    counts = manifest["counts"]
    result = audit_package(
        M38,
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
