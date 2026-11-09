"""M29 — whole-project package coherence audit tests.

The valid-package fixture is a throwaway copy of the real M28 package. Every negative
control mutates a further temporary copy; the actual M28 package is never modified.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from app.cad_engine.package_coherence_audit import audit_package

REPO = Path(__file__).resolve().parents[1]
SOURCE_PACKAGE = REPO / "artifacts" / "a006-m28-production-package"
M27_PACKAGE = REPO / "artifacts" / "a006-m27-production-package"


@pytest.fixture(scope="module")
def valid_package(tmp_path_factory):
    target = tmp_path_factory.mktemp("m29-valid") / "package"
    shutil.copytree(SOURCE_PACKAGE, target)
    return target


def _copy(package: Path, tmp_path: Path) -> Path:
    target = tmp_path / "package"
    shutil.copytree(package, target)
    return target


def _audit(package: Path):
    return audit_package(package, m27_package_dir=M27_PACKAGE)


def _failed(result) -> set[str]:
    return {item.check_id for item in result.checks if item.status == "FAIL"}


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


# ======================================================================================
# 1. Valid package
# ======================================================================================
def test_valid_complete_package_passes(valid_package):
    result = _audit(valid_package)
    assert result.verdict == "M29_ACCEPTED_WITH_LIMITATIONS"
    assert result.summary["critical_failures"] == 0
    assert result.summary["blocking_failures"] == 0
    assert result.summary["blocked_count"] == 0
    assert result.summary["scope"] == {
        "members": 14, "parts": 16, "connections": 26,
        "assembly_candidates": 1, "review_sheets": 57, "artifacts": 149}
    for check in result.checks:
        if check.severity in ("CRITICAL", "BLOCKING"):
            assert check.status == "PASS", (
                check.check_id, check.explanation)
    # The only documented limitation is the package-level QA traceability note.
    assert _failed(result) == {"F09"}
    assert result.summary["finding_severity"] == {"INFORMATIONAL": 17}
    assert all(item.check_id == "F09" for item in result.findings)
    # Preservation checks pass against the independent M27 package.
    statuses = {item.check_id: item.status for item in result.checks}
    assert statuses["D08"] == "PASS"
    assert statuses["D09"] == "PASS"
    assert statuses["A07"] == "PASS"
    assert statuses["E01"] == "PASS"
    assert statuses["E03"] == "PASS"
    assert statuses["F05"] == "PASS"


def test_audit_is_read_only(valid_package):
    before = _tree_hash(valid_package)
    _audit(valid_package)
    assert _tree_hash(valid_package) == before


# ======================================================================================
# 2. Negative controls
# ======================================================================================
def test_duplicate_entity_identity_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "schedules" / "member_schedule.json"
    rows = _load(path)
    rows.append(dict(rows[0]))
    _save(path, rows)
    result = _audit(package)
    assert "A02" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_broken_entity_reference_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "schedules" / "connection_schedule.json"
    rows = _load(path)
    rows[0]["part_ids"] = list(rows[0].get("part_ids") or []) + ["SS-PT-9999"]
    _save(path, rows)
    result = _audit(package)
    assert "A06" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_missing_source_citation_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "registers" / "connection-evidence-register.json"
    payload = _load(path)
    payload["records"][0]["citation"] = None
    _save(path, payload)
    result = _audit(package)
    assert "B03" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_incorrect_evidence_classification_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "registers" / (
        "engineering-decision-boundary-register.json")
    payload = _load(path)
    payload["resolved_fields"][0]["new_classification"] = "FACT"
    _save(path, payload)
    result = _audit(package)
    assert "B05" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_schedule_value_conflicting_with_entity_is_detected(
        valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "schedules" / "member_schedule.json"
    rows = _load(path)
    rows[0]["length_mm"] = 5000
    _save(path, rows)
    result = _audit(package)
    assert "C01" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_missing_drawing_pdf_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    register = _load(package / "registers" / "member-review-register.json")
    target = package / register["sheets"][0]["package_path"]
    target.unlink()
    result = _audit(package)
    assert "D05" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_incorrect_pdf_checksum_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    register = _load(package / "registers" / "part-review-register.json")
    target = package / register["sheets"][0]["package_path"]
    target.write_bytes(target.read_bytes() + b"\n%audit-mutation\n")
    result = _audit(package)
    assert "D05" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_duplicate_drawing_number_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "registers" / "drawing-register.json"
    payload = _load(path)
    payload["entries"].append(dict(payload["entries"][0]))
    _save(path, payload)
    result = _audit(package)
    assert "D01" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_missing_unresolved_blocker_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "registers" / "unresolved-engineering-register.json"
    payload = _load(path)
    payload["records"] = payload["records"][1:]
    _save(path, payload)
    result = _audit(package)
    assert "F02" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_candidate_incorrectly_confirmed_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "registers" / "assembly-review-register.json"
    payload = _load(path)
    payload["sheets"][0]["confirmed"] = True
    _save(path, payload)
    result = _audit(package)
    assert "A07" in _failed(result) or "E02" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_fabrication_ready_assertion_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "package-readiness.json"
    payload = _load(path)
    payload["fabrication_ready"] = True
    _save(path, payload)
    result = _audit(package)
    assert "D10" in _failed(result)
    assert "F05" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_missing_manifest_artifact_is_detected(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    path = package / "package-manifest.json"
    payload = _load(path)
    payload["artifacts"] = payload["artifacts"][1:]
    _save(path, payload)
    result = _audit(package)
    assert "G01" in _failed(result)
    assert "G03" in _failed(result)
    assert result.verdict == "M29_REJECTED"


def test_unexpected_artifact_is_reported(valid_package, tmp_path):
    package = _copy(valid_package, tmp_path)
    (package / "registers" / "unexpected-artifact.json").write_text(
        '{"unexpected": true}\n', encoding="utf-8")
    result = _audit(package)
    assert "G03" in _failed(result)
    finding = next(
        item for item in result.findings
        if item.check_id == "G03"
        and "unexpected-artifact.json" in (item.entity or ""))
    assert "not represented" in finding.explanation


# ======================================================================================
# 3. Preservation of the real package
# ======================================================================================
def test_existing_review_sheets_and_production_pdfs_are_byte_identical():
    m28 = json.loads(
        (SOURCE_PACKAGE / "package-manifest.json").read_text())
    m27 = json.loads((M27_PACKAGE / "package-manifest.json").read_text())

    def production(manifest):
        return {
            item["path"]: item["sha256"]
            for item in manifest["artifacts"]
            if item["path"].endswith(("-part.pdf", "-connection.pdf"))
            and "review" not in item["path"]}

    def reviews(manifest):
        return {
            item["path"]: item["sha256"]
            for item in manifest["artifacts"]
            if item["path"].endswith(".pdf")
            and "review" in item["path"]
            and "assembly-review" not in item["path"]}

    assert len(production(m28)) == 27
    assert production(m28) == production(m27)
    assert len(reviews(m28)) == 56
    assert reviews(m28) == reviews(m27)
    for path, digest in {**production(m28), **reviews(m28)}.items():
        assert hashlib.sha256(
            (SOURCE_PACKAGE / path).read_bytes()).hexdigest() == digest
