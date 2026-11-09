"""M37 — package integration and preservation tests."""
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
RECOVERY = REPO / "artifacts" / "a006-m37-recovery"
EXPECTED_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)


def _require() -> None:
    if not M37.is_dir():
        pytest.skip("the M37 package has not been built")


def _read(relative: str):
    return json.loads((M37 / relative).read_text(encoding="utf-8"))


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
    assert counts["m37_detail_pages_scanned"] == 5
    assert counts["m37_bubble_count"] == 60
    assert counts["m37_bubble_verified_count"] == 45
    assert counts["m37_bubble_partial_count"] == 15
    assert counts["m37_cited_detail_reference_count"] == 19
    assert counts["m37_detail_matched_count"] == 34
    assert counts["m37_detail_ambiguous_count"] == 0
    assert counts["m37_detail_not_found_count"] == 6
    assert counts["m37_component_count"] == 16
    assert counts["m37_connection_count"] == 26
    assert counts["m37_component_feature_bound"] == 9
    assert counts["m37_connection_feature_bound"] == 1
    assert counts["m37_entities_with_bound_features"] == 10
    assert counts["m37_bound_feature_count"] == 34
    assert counts["m37_engineering_query_count"] == 437
    assert counts["m37_conflict_count"] == 3
    assert counts["m37_fabrication_ready"] is False
    assert counts["qa_issues"] == 784
    assert counts["unresolved_engineering"] == 193
    assert counts["schedule_records"] == 229
    block = manifest["m37_multi_detail_verification"]
    assert block["source_sha256"] == EXPECTED_SHA
    assert block["four_release_gates_false"] is True
    assert block["fabrication_side_evidence_accessed"] is False


def test_every_package_file_is_hashed(manifest):
    listed = {item["path"]: item for item in manifest["artifacts"]}
    actual = {
        str(path.relative_to(M37)) for path in M37.rglob("*")
        if path.is_file() and path.name != "package-manifest.json"}
    assert set(listed) == actual
    for relative, item in listed.items():
        path = M37 / relative
        assert path.stat().st_size == item["byte_size"], relative
        assert _sha256(path) == item["sha256"], relative


def test_source_and_register_counts():
    source = _read("registers/m37-source-verification-register.json")
    assert source["status"] == "VERIFIED"
    assert source["actual_sha256"] == EXPECTED_SHA
    assert source["detail_pages_scanned"] == [9, 10, 11, 12, 13]

    bubbles = _read("registers/m37-detail-bubble-register.json")
    assert bubbles["bubble_count"] == 60
    assert len(bubbles["bubbles"]) == 60

    coverage = _read("registers/m37-detail-coverage-register.json")
    assert coverage["entity_count"] == 42
    assert coverage["coverage_status_counts"] == {
        "DETAIL_NOT_LOCATED": 3,
        "DETAIL_VERIFIED_NO_FEATURE": 24,
        "FEATURE_BOUND": 10,
        "NO_DETAIL_REFERENCE": 3,
        "OUTSIDE_SOURCE_SCOPE": 2,
    }

    features = _read("registers/m37-multi-detail-feature-register.json")
    assert features["bound_feature_count"] == 34
    assert len(features["details"]) >= 19
    assert len(features["bound_features"]) == 34

    queries = _read("registers/m37-engineering-query-register.json")
    assert queries["count"] == 437
    assert queries["category_counts"]["CONFLICT"] == 4
    assert queries["category_counts"]["DETAIL_NOT_LOCATED"] == 31

    unresolved = _read("registers/m37-unresolved-callout-register.json")
    assert unresolved["count"] > 0
    review = _read("registers/m37-review-register.json")
    assert review["sheet_count"] == 0
    assert "no new status-only drawings" in review["statement"].lower()


def test_bom_and_schedule_integration():
    bom = _read("bom/bill-of-materials.json")
    rows = {row.get("steel_spec_id"): row for row in bom["rows"]}
    plate = rows["SS-PT-0001"]["m37_detail_verification"]
    assert plate["coverage_status"] == "FEATURE_BOUND"
    assert plate["detail_reference"] == "24/S101"
    assert plate["bound_feature_count"] == 3
    assert "m37_multi_detail_verification" in bom

    plate_schedule = {
        row["part_id"]: row
        for row in _read("schedules/plate_schedule.json")}
    assert plate_schedule["SS-PT-0001"]["m37_coverage_status"] == (
        "FEATURE_BOUND")
    assert set(plate_schedule["SS-PT-0001"]["m37_bound_features"]) == {
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm"}
    assert plate_schedule["SS-PT-0011"]["m37_detail_reference"] == "35/S102"

    connection_schedule = {
        row["connection_id"]: row
        for row in _read("schedules/connection_schedule.json")}
    assert connection_schedule["SS-CX-0018"]["m37_coverage_status"] == (
        "FEATURE_BOUND")
    assert connection_schedule["SS-CX-0024"]["m37_coverage_status"] == (
        "DETAIL_VERIFIED_NO_FEATURE")


def test_completeness_and_readiness():
    completeness = _read(
        "registers/whole-project-completeness-register.json")
    block = completeness["m37_multi_detail_verification"]
    assert block["summary"]["engineering_query_count"] == 437
    assert block["fabrication_ready"] is False
    readiness = _read("package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False
    assert readiness["m37_multi_detail_verification"][
        "fabrication_ready"] is False


def test_qa_and_unresolved_traceability(manifest):
    qa = _read("registers/project-qa-register.json")
    unresolved = _read("registers/unresolved-engineering-register.json")
    m37_qa = [
        item for item in qa["records"]
        if str(item.get("source_engine")) == "M37"]
    m37_unresolved = [
        item for item in unresolved["records"]
        if str(item.get("source_engine")) == "M37"]
    assert len(m37_qa) == 2
    assert len(m37_unresolved) == 2
    qa_ids = {str(item.get("issue_id")) for item in qa["records"]}
    for record in m37_unresolved:
        assert str(record["issue_id"]) in qa_ids
        assert record["severity"] in ("CRITICAL", "BLOCKING")
    codes = {item["code"] for item in m37_qa}
    assert codes == {
        "M37_DETAIL_NOT_LOCATED", "M37_ENGINEERING_QUERIES_OPEN"}
    assert manifest["counts"]["qa_issues"] == len(qa["records"])
    assert manifest["counts"]["unresolved_engineering"] == len(
        unresolved["records"])


def test_m30_to_m36_packages_are_unchanged():
    for root in (M30, M31, M32, M33, M34, M35, M36):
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
            "m36_package_unchanged"):
        assert preservation[key] is True
    assert preservation["prohibited_source_access"] is False


def test_recovery_evidence_is_complete():
    for relative in (
            "pre-existing-dirty-baseline.json",
            "m37-source-verification-register.json",
            "m37-detail-bubble-register.json",
            "m37-detail-coverage-register.json",
            "m37-multi-detail-feature-register.json",
            "m37-unresolved-callout-register.json",
            "m37-engineering-query-register.json",
            "m37-verified-feature-schedule.json",
            "package-manifest.json",
            "verification.json",
            "preservation-verification.json",
            "changed-file-manifest.json"):
        assert (RECOVERY / relative).is_file(), relative
    changed = json.loads(
        (RECOVERY / "changed-file-manifest.json").read_text(encoding="utf-8"))
    assert changed["files_modified"] == []
    assert changed["m30_m31_m32_m33_m34_m35_m36_unchanged"] is True


def test_package_coherence_audit_accepts_with_known_limitation(manifest):
    counts = manifest["counts"]
    result = audit_package(
        M37,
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
