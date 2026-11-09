"""M40 — engineer response intake and controlled re-admission package build.

Reads the M39 decision and response registers, builds the 28-CRITICAL operational view, the
response intake and document verification registers, the re-verification plan register and the
audit/provenance register, and writes a new M40 package copied from M39.

No actual engineer response is assumed.  The production intake registers are empty; synthetic
fixtures live only in tests/fixtures and are marked not-for-production.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.engineer_response_intake import (  # noqa: E402
    SYNTHETIC_FIXTURE_TAG,
    audit_register,
    build_reverification_plan,
    critical_dashboard,
    critical_operational_register,
    intake_specification,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
M34_PACKAGE = REPO / "artifacts" / "a006-m34-production-package"
M35_PACKAGE = REPO / "artifacts" / "a006-m35-production-package"
M36_PACKAGE = REPO / "artifacts" / "a006-m36-production-package"
M37_PACKAGE = REPO / "artifacts" / "a006-m37-production-package"
M38_PACKAGE = REPO / "artifacts" / "a006-m38-production-package"
M39_PACKAGE = REPO / "artifacts" / "a006-m39-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m40-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m40-recovery"
FIXTURES = REPO / "tests" / "fixtures" / "m40_synthetic_responses.json"
DATE = datetime.date(2026, 11, 7)
EXPECTED_M39_MANIFEST = (
    "3a80fae7453bbd4042941e28331a482d158366dda737d09d299d2e29a303d4dc")
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m40-production-package/",
    "artifacts/a006-m40-recovery/",
    ".m40tmp/", ".m40-test-tmp/",
)
_NEW_M40_FILES = {
    "app/cad_engine/engineer_response_intake.py",
    "scripts/m40_response_intake.py",
    "tests/fixtures/m40_synthetic_responses.json",
    "tests/test_m40_response_intake.py",
    "tests/test_real_world_m40_response_intake.py",
    "tests/test_real_world_m40_package_integration.py",
}
_M40_REGISTERS = (
    "m40-critical-decision-register",
    "m40-outstanding-critical-dashboard",
    "m40-response-intake-register",
    "m40-response-document-register",
    "m40-reverification-plan-register",
    "m40-audit-provenance-register",
    "m40-controlled-intake-specification",
    "m40-synthetic-fixture-register",
    "m40-review-register",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys = sorted({key for row in rows for key in row})
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (
                    json.dumps(value, sort_keys=True)
                    if isinstance(value, (dict, list, tuple)) else value)
                for key, value in row.items()})


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M40_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m40-pre-existing-dirty-baseline-1",
        "generated_on": DATE.isoformat(),
        "file_count": len(files),
        "files": files,
    }


def _verify_baseline(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for relative, digest in (payload.get("files") or {}).items():
        path = REPO / relative
        if not path.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    return mismatches


def _critical_entity_map(
    operational: Mapping[str, Any],
) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for row in operational.get("critical_decisions") or ():
        for entity_id in (
                *row.get("affected_components", ()),
                *row.get("affected_connections", ())):
            mapping.setdefault(entity_id, []).append(row["decision_id"])
    return {key: sorted(set(value)) for key, value in mapping.items()}


def _update_bom_and_schedules(
    critical_by_entity: Mapping[str, Sequence[str]],
) -> None:
    bom_path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(bom_path)
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        if identifier in critical_by_entity:
            row["m40_critical_intake"] = {
                "critical_decision_ids": list(critical_by_entity[identifier]),
                "response_status": "AWAITING_RESPONSE",
                "admission_status": "NOT_ADMITTED",
                "fabrication_ready": False,
            }
    bom["m40_engineering_response_intake"] = {
        "critical_decision_count": 28,
        "production_response_count": 0,
        "synthetic_fixtures_in_production": 0,
        "register": "registers/m40-response-intake-register.json",
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M40 intake is ready; no actual engineer response has been received."),
    }
    _write_json(bom_path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))

    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component_id = str(row.get("part_id") or "")
        if component_id in critical_by_entity:
            row["m40_critical_decision_ids"] = list(
                critical_by_entity[component_id])
            row["m40_response_status"] = "AWAITING_RESPONSE"
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        connection_id = str(row.get("connection_id") or "")
        if connection_id in critical_by_entity:
            row["m40_critical_decision_ids"] = list(
                critical_by_entity[connection_id])
            row["m40_response_status"] = "AWAITING_RESPONSE"
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))


def _update_completeness(summary: Mapping[str, Any]) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m40_engineering_response_intake"] = {
        "generated_on": DATE.isoformat(),
        "summary": dict(summary),
        "critical_register": (
            "registers/m40-critical-decision-register.json"),
        "response_register": (
            "registers/m40-response-intake-register.json"),
        "reverification_register": (
            "registers/m40-reverification-plan-register.json"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M40 intake is ready; no actual response has been received. It does "
            "not change the M23 field counts or any release gate."),
    }
    _write_json(path, register)


def _update_qa_and_unresolved(summary: Mapping[str, Any]) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    existing_qa = {item.get("issue_id") for item in qa.get("records") or ()}
    existing_unresolved = {
        item.get("issue_id") for item in unresolved.get("records") or ()}
    outstanding_issue = (
        "SS-QA-" + hashlib.sha256(
            b"M40|CRITICAL-OUTSTANDING").hexdigest()[:12].upper())
    ready_issue = (
        "SS-QA-" + hashlib.sha256(
            b"M40|INTAKE-READY").hexdigest()[:12].upper())
    qa_records = [
        {
            "affected_object": "M40-CRITICAL-DECISION-REGISTER",
            "category": "ENGINEERING_DECISION",
            "classification": "ENGINEERING_APPROVAL_REQUIRED",
            "code": "M40_CRITICAL_RESPONSES_OUTSTANDING",
            "evidence_references": [
                "registers/m40-critical-decision-register.json",
                "registers/m40-response-intake-register.json"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": outstanding_issue,
            "required_resolution": (
                "Receive and admit formal engineer responses for the 28 "
                "CRITICAL decisions, then complete M37/M38 re-verification."),
            "severity": "CRITICAL",
            "source_engine": "M40",
            "statement": (
                "28 CRITICAL decisions are awaiting a formal engineer response; "
                "no response has been admitted."),
        },
        {
            "affected_object": "M40-RESPONSE-INTAKE",
            "category": "ENGINEERING_DECISION",
            "classification": "FACT",
            "code": "M40_RESPONSE_INTAKE_READY",
            "evidence_references": [
                "registers/m40-controlled-intake-specification.json"],
            "impact": "INFORMATIONAL",
            "issue_id": ready_issue,
            "required_resolution": "No action; the intake workflow is ready.",
            "severity": "INFORMATIONAL",
            "source_engine": "M40",
            "statement": (
                "The M40 response intake, document verification and "
                "re-verification planning workflow is implemented."),
        },
    ]
    added_qa = 0
    for record in qa_records:
        if record["issue_id"] not in existing_qa:
            qa.setdefault("records", []).append(record)
            added_qa += 1
    added_unresolved = 0
    if outstanding_issue not in existing_unresolved:
        unresolved.setdefault("records", []).append({
            "affected_object": "M40-CRITICAL-DECISION-REGISTER",
            "category": "ENGINEERING_DECISION",
            "classification": "ENGINEERING_APPROVAL_REQUIRED",
            "code": "M40_CRITICAL_RESPONSES_OUTSTANDING",
            "evidence_references": qa_records[0]["evidence_references"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": outstanding_issue,
            "required_resolution": qa_records[0]["required_resolution"],
            "severity": "CRITICAL",
            "source_engine": "M40",
            "statement": qa_records[0]["statement"],
        })
        added_unresolved += 1
    counts: dict[str, int] = {}
    for item in qa["records"]:
        key = str(item.get("severity") or "UNKNOWN")
        counts[key] = counts.get(key, 0) + 1
    qa["counts"] = dict(sorted(counts.items()))
    _write_json(qa_path, qa)
    unresolved["count"] = len(unresolved.get("records") or ())
    _write_json(unresolved_path, unresolved)
    return {
        "qa_added": added_qa,
        "qa_total": len(qa["records"]),
        "qa_counts": qa["counts"],
        "unresolved_added": added_unresolved,
        "unresolved_total": unresolved["count"],
    }


def _update_readiness(summary: Mapping[str, Any]) -> dict[str, Any]:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(
                f"M40 found release gate {gate} already true; refusing to proceed")
    readiness["m40_engineering_response_intake"] = {
        "summary": dict(summary),
        "critical_register": (
            "registers/m40-critical-decision-register.json"),
        "response_register": (
            "registers/m40-response-intake-register.json"),
        "reverification_register": (
            "registers/m40-reverification-plan-register.json"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "No actual engineer response has been received. All four release "
            "gates remain false."),
    }
    _write_json(path, readiness)
    return readiness


def _update_manifest(summary: Mapping[str, Any]) -> dict[str, Any]:
    path = PACKAGE_DIR / "package-manifest.json"
    manifest = _read_json(path)
    artifacts: list[dict[str, Any]] = []
    for artifact_path in sorted(PACKAGE_DIR.rglob("*")):
        if not artifact_path.is_file() or artifact_path.name == "package-manifest.json":
            continue
        relative = str(artifact_path.relative_to(PACKAGE_DIR))
        artifacts.append({
            "path": relative,
            "sha256": _sha256(artifact_path),
            "byte_size": artifact_path.stat().st_size,
        })
    manifest["artifacts"] = artifacts
    qa = _read_json(PACKAGE_DIR / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    schedule_files: list[str] = []
    schedule_counts: dict[str, int] = {}
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        payload = _read_json(schedule_path)
        schedule_files.append(str(schedule_path.relative_to(PACKAGE_DIR)))
        if isinstance(payload, list):
            schedule_records += len(payload)
            schedule_counts[schedule_path.stem] = len(payload)
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.csv")):
        schedule_files.append(str(schedule_path.relative_to(PACKAGE_DIR)))
    manifest["schedules"] = {
        "files": schedule_files,
        "record_counts": dict(sorted(schedule_counts.items())),
    }
    counts = manifest.setdefault("counts", {})
    counts["schedule_records"] = schedule_records
    counts["qa_issues"] = len(qa.get("records") or ())
    counts["unresolved_engineering"] = len(unresolved.get("records") or ())
    for key, value in summary.items():
        if isinstance(value, (int, float, bool)):
            counts[f"m40_{key}"] = value
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    blocks = {}
    for name in _M40_REGISTERS:
        blocks[name.replace("m40-", "").replace("-", "_")] = {
            "path": f"registers/{name}.json",
            "sha256": _sha256(PACKAGE_DIR / "registers" / f"{name}.json"),
        }
    manifest["m40_engineering_response_intake"] = {
        **blocks,
        "summary": dict(summary),
        "m39_manifest_sha256": EXPECTED_M39_MANIFEST,
        "synthetic_fixtures_in_production": 0,
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M40 engineer response intake and controlled re-admission. No "
            "actual response received; NOT FOR FABRICATION."),
    }
    _write_json(path, manifest)
    return manifest


def _audit_summary() -> dict[str, Any]:
    manifest = _read_json(PACKAGE_DIR / "package-manifest.json")
    counts = manifest.get("counts") or {}
    result = audit_package(
        PACKAGE_DIR,
        expected_counts={
            "schedule_records": counts.get("schedule_records"),
            "qa_issues": counts.get("qa_issues"),
            "unresolved_engineering": counts.get("unresolved_engineering"),
            "artifact_count": len(manifest.get("artifacts") or ()),
        },
        allowed_pdf_changes=TARGETED_M31_PDFS,
    )
    checks = list(getattr(result, "checks", ()) or ())
    failures = [
        {
            "code": getattr(item, "check_id", ""),
            "status": getattr(item, "status", ""),
            "severity": getattr(item, "severity", ""),
            "explanation": getattr(item, "explanation", ""),
        }
        for item in checks if getattr(item, "status", "") == "FAIL"]
    return {
        "verdict": getattr(result, "verdict", None),
        "check_count": len(checks),
        "failure_count": len(failures),
        "failures": failures,
    }


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if not M39_PACKAGE.is_dir():
        raise RuntimeError("the M39 package is required")
    manifest_hash = _sha256(M39_PACKAGE / "package-manifest.json")
    if manifest_hash != EXPECTED_M39_MANIFEST:
        raise RuntimeError(
            f"M39 manifest hash is {manifest_hash}; expected "
            f"{EXPECTED_M39_MANIFEST}. Refusing to proceed.")
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M40 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M40 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE), ("M35", M35_PACKAGE),
        ("M36", M36_PACKAGE), ("M37", M37_PACKAGE), ("M38", M38_PACKAGE),
        ("M39", M39_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    m39_decisions = _read_json(
        M39_PACKAGE / "registers" /
        "m39-decision-review-register.json")
    m39_responses = _read_json(
        M39_PACKAGE / "registers" /
        "m39-engineer-response-register.json")
    m39_readmission = _read_json(
        M39_PACKAGE / "registers" / "m39-readmission-plan.json")
    m39_dashboard = _read_json(
        M39_PACKAGE / "registers" /
        "m39-outstanding-decision-dashboard.json")
    m37_features = _read_json(
        M37_PACKAGE / "registers" /
        "m37-multi-detail-feature-register.json")
    m38_queries = _read_json(
        M38_PACKAGE / "registers" /
        "m38-query-reassessment-register.json")["records"]
    m38_conflicts = [
        item for item in m38_queries if item.get("outcome") == "CONFLICTED"]
    questions = _questions_from_register(m39_decisions)

    operational = critical_operational_register(questions, ())
    if operational["counts"]["critical_decisions"] != 28:
        raise RuntimeError(
            f"M40 found {operational['counts']['critical_decisions']} critical "
            "decisions; expected 28")
    dashboard = critical_dashboard(operational)
    audit = audit_register(
        operational["critical_decisions"], generated_on=DATE.isoformat())
    specification = intake_specification()
    critical_by_entity = _critical_entity_map(operational)

    fixtures = _read_json(FIXTURES)
    if not fixtures.get("synthetic") or not fixtures.get("not_for_production"):
        raise RuntimeError("M40 synthetic fixtures are not marked not-for-production")
    fixture_register = {
        "schema": "steelspec-m40-synthetic-fixture-register-1",
        "generated_on": DATE.isoformat(),
        "fixture_file": str(FIXTURES.relative_to(REPO)),
        "fixture_file_sha256": _sha256(FIXTURES),
        "fixture_count": len(fixtures.get("fixtures") or ()),
        "tag": SYNTHETIC_FIXTURE_TAG,
        "synthetic": True,
        "not_for_production": True,
        "loaded_into_production": False,
        "statement": (
            "These fixtures are for tests only. They are never written to the "
            "M39 or M40 production response registers."),
    }

    summary = {
        "critical_decision_count": operational["counts"]["critical_decisions"],
        "responses_received": operational["counts"]["responses_received"],
        "responses_incomplete": operational["counts"]["responses_incomplete"],
        "responses_rejected": operational["counts"]["responses_rejected"],
        "responses_admitted": operational["counts"]["responses_admitted"],
        "decisions_partially_resolved": operational["counts"][
            "decisions_partially_resolved"],
        "decisions_awaiting_reverification": operational["counts"][
            "decisions_awaiting_reverification"],
        "decisions_fully_reverified": operational["counts"][
            "decisions_fully_reverified"],
        "decisions_still_blocking": operational["counts"][
            "decisions_still_blocking"],
        "m39_decision_count": m39_decisions["decision_count"],
        "production_response_count": 0,
        "m39_response_placeholder_count": m39_responses["record_count"],
        "synthetic_fixture_count": len(fixtures.get("fixtures") or ()),
        "synthetic_fixtures_in_production": 0,
        "reverification_plan_count": 0,
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
    }

    shutil.copytree(M39_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-critical-decision-register.json", operational)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-outstanding-critical-dashboard.json", dashboard)
    _write_json(
        PACKAGE_DIR / "registers" / "m40-response-intake-register.json", {
            "schema": "steelspec-m40-response-intake-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "received_count": 0,
            "records": [],
            "statement": (
                "No actual engineer response has been received. The intake "
                "workflow is ready; synthetic fixtures are not recorded here."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-response-document-register.json", {
            "schema": "steelspec-m40-response-document-1",
            "generated_on": DATE.isoformat(),
            "count": 0,
            "documents": [],
            "statement": (
                "No supporting response document has been registered. A "
                "document must pass identity/revision/SHA verification before "
                "admission."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-reverification-plan-register.json", {
            "schema": "steelspec-m40-reverification-plan-1",
            "generated_on": DATE.isoformat(),
            "count": 0,
            "plans": [],
            "statement": (
                "No re-verification plan exists because no response has been "
                "admitted. Every admitted response will create one."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-audit-provenance-register.json", audit)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-controlled-intake-specification.json", specification)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m40-synthetic-fixture-register.json", fixture_register)
    _write_json(
        PACKAGE_DIR / "registers" / "m40-review-register.json", {
            "schema": "steelspec-m40-review-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "sheet_count": 0,
            "critical_decision_count": 28,
            "statement": (
                "M40 implements response intake and re-verification planning. "
                "It generates no drawings."),
        })

    _update_bom_and_schedules(critical_by_entity)
    _update_completeness(summary)
    qa_update = _update_qa_and_unresolved(summary)
    readiness = _update_readiness(summary)
    manifest = _update_manifest(summary)
    audit_summary = _audit_summary()

    # Guards.
    if summary["critical_decision_count"] != 28:
        raise RuntimeError("M40 did not represent all 28 critical decisions")
    if summary["m39_decision_count"] != 71:
        raise RuntimeError("M40 did not preserve the 71-decision M39 model")
    if summary["responses_received"] != 0 or summary["responses_admitted"] != 0:
        raise RuntimeError("M40 produced an unexpected admitted response")
    if summary["synthetic_fixtures_in_production"] != 0:
        raise RuntimeError("M40 loaded synthetic fixtures into production")
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M40 changed release gate {gate}")
    if readiness["m40_engineering_response_intake"]["fabrication_ready"]:
        raise RuntimeError("M40 claimed fabrication readiness")
    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M40 changed the {name} package")
    mismatches = _verify_baseline(baseline)
    if mismatches:
        raise RuntimeError(
            "M40 changed a pre-existing file: "
            + json.dumps(mismatches[:10]))

    for name in _M40_REGISTERS:
        path = PACKAGE_DIR / "registers" / f"{name}.json"
        if path.is_file():
            shutil.copy2(path, RECOVERY_DIR / f"{name}.json")
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m40-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit_summary,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_m35_m36_m37_m38_m39_unchanged": True,
        "fabrication_side_evidence_accessed": False,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m40-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
        "m34_package_unchanged": True,
        "m35_package_unchanged": True,
        "m36_package_unchanged": True,
        "m37_package_unchanged": True,
        "m38_package_unchanged": True,
        "m39_package_unchanged": True,
        "prohibited_source_access": False,
        "statement": (
            "The M40 pre-existing baseline was re-verified. M40 added new files "
            "only; no pre-existing file or M30-M39 package changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m40-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M40_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "package_new_registers": [
            f"registers/{name}.json" for name in _M40_REGISTERS],
        "package_new_sheets": "none",
        "m30_m31_m32_m33_m34_m35_m36_m37_m38_m39_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M40_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit_summary,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
    }, indent=2))
    return 0


def _questions_from_register(register: Mapping[str, Any]) -> list[Any]:
    """Adapt the M39 decision register entries to the engine's question view."""
    from types import SimpleNamespace

    questions = []
    for item in register.get("decisions") or ():
        questions.append(SimpleNamespace(
            decision_id=item["decision_id"],
            priority=item["priority"],
            family=item["family"],
            status=item["status"],
            title=item["title"],
            question=item["question"],
            affected_components=tuple(item.get("affected_components") or ()),
            affected_connections=tuple(item.get("affected_connections") or ()),
            affected_fields=tuple(item.get("affected_fields") or ()),
            detail_references=tuple(item.get("detail_references") or ()),
            source_references=tuple(item.get("source_references") or ()),
            required_response=item.get("required_response"),
            blocks_fabrication=True))
    return questions


if __name__ == "__main__":
    raise SystemExit(main())
