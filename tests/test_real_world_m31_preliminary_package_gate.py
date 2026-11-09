"""M31 — preliminary package gate FS01–FS10 tests.

The positive test runs the gate over the real M31 package.  Every negative test copies the
package to a temporary directory, makes one contradictory change, and proves the gate fails
closed with the expected check code.  No negative test weakens a safety property.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.cad_engine.preliminary_package_gate import evaluate_preliminary_package

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
TARGET = "SS-PT-0014"
FIELD = "bolt_grade"


def _require_package() -> None:
    if not PACKAGE.is_dir():
        pytest.skip("the M31 package has not been built")


def _copy(tmp_path: Path) -> Path:
    destination = tmp_path / "package"
    shutil.copytree(PACKAGE, destination)
    return destination


def _read(root: Path, relative: str) -> object:
    return json.loads((root / relative).read_text(encoding="utf-8"))


def _write(root: Path, relative: str, payload: object) -> None:
    (root / relative).write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _failure_codes(root: Path) -> set[str]:
    result = evaluate_preliminary_package(root)
    return {check.code for check in result.checks if not check.passed}


def test_m31_package_gate_passes_all_checks():
    _require_package()
    result = evaluate_preliminary_package(PACKAGE)
    assert result.passed
    assert result.failed_codes == ()
    assert [check.code for check in result.checks] == [
        f"FS{number:02d}" for number in range(1, 11)]


def test_gate_fails_when_conflict_is_promoted_to_fact(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    status = _read(root, "registers/field-status-register.json")
    for row in status["records"]:
        if (row.get("entity_id") == TARGET and row.get("field") == FIELD):
            row["status"] = "FACT"
            row["admitted"] = True
    _write(root, "registers/field-status-register.json", status)
    plate = _read(root, "schedules/plate_schedule.json")
    for row in plate:
        if row.get("part_id") == TARGET:
            row["bolt_grade_status"] = "FACT"
            row["bolt_grade_admitted"] = True
            row["field_evidence"][FIELD]["classification"] = "FACT"
    _write(root, "schedules/plate_schedule.json", plate)
    failures = _failure_codes(root)
    assert "FS01" in failures or "FS02" in failures
    assert "FS03" in failures
    assert "FS08" in failures


def test_gate_fails_when_conflict_missing_from_unresolved_register(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    unresolved = _read(root, "registers/unresolved-engineering-register.json")
    unresolved["records"] = [
        item for item in unresolved["records"]
        if not (
            item.get("affected_object") == TARGET
            and "CONFLICT" in str(item.get("code") or "").upper())]
    unresolved["count"] = len(unresolved["records"])
    _write(root, "registers/unresolved-engineering-register.json", unresolved)
    assert "FS02" in _failure_codes(root)


def test_gate_fails_when_readiness_claims_fabrication(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    readiness = _read(root, "package-readiness.json")
    readiness["fabrication_ready"] = True
    _write(root, "package-readiness.json", readiness)
    assert "FS06" in _failure_codes(root)


def test_gate_fails_on_prohibited_source(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    sources = _read(root, "registers/source-revision-register.json")
    sources["sources"].append({
        "source_id": "fabricator-output",
        "file_name": "FAB-001.pdf",
        "included": True,
    })
    _write(root, "registers/source-revision-register.json", sources)
    assert "FS07" in _failure_codes(root)


def test_gate_fails_when_conflicted_bom_is_confirmed(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    bom = _read(root, "bom/bill-of-materials.json")
    for row in bom["rows"]:
        if row.get("steel_spec_id") == TARGET:
            row["status"] = "ESTABLISHED"
            row["bolt_grade_status"] = "FACT"
            row["bolt_grade_admitted"] = True
    _write(root, "bom/bill-of-materials.json", bom)
    failures = _failure_codes(root)
    assert "FS08" in failures
    assert "FS10" in failures


def test_gate_fails_when_conflict_citation_loses_m30b(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    conflicts = _read(root, "registers/field-conflict-register.json")
    for item in conflicts["conflicts"]:
        item["citations"] = [
            citation for citation in item["citations"]
            if "M30B" not in citation]
    _write(root, "registers/field-conflict-register.json", conflicts)
    assert "FS09" in _failure_codes(root)


def test_gate_fails_when_part_review_pdf_is_missing(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    (root / "drawing-production/part-review-sheets/"
     "SS-DWG-PR-C0F941BA-part-review.pdf").unlink()
    assert "FS03" in _failure_codes(root)


def test_gate_fails_when_part_review_register_drops_conflict(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    register = _read(root, "registers/part-review-register.json")
    for sheet in register["sheets"]:
        if sheet.get("part_id") == TARGET:
            sheet["conflicted_fields"] = []
    _write(root, "registers/part-review-register.json", register)
    failures = _failure_codes(root)
    assert "FS03" in failures
    assert "FS08" in failures


def test_gate_fails_when_plate_schedule_drops_conflict(tmp_path):
    _require_package()
    root = _copy(tmp_path)
    plate = _read(root, "schedules/plate_schedule.json")
    for row in plate:
        if row.get("part_id") == TARGET:
            row["bolt_grade_status"] = "NOT_ESTABLISHED"
    _write(root, "schedules/plate_schedule.json", plate)
    failures = _failure_codes(root)
    assert "FS03" in failures
    assert "FS08" in failures
