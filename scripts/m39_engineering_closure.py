"""M39 — engineering decision closure and controlled evidence admission package.

Reads the M38 decision and query registers, builds the 71-question engineer clarification
package, creates the response register and controlled-admission specification, and writes a new
M39 package copied from M38.

No engineering response is invented.  No fabrication-ready drawing is generated.  M30-M38 are
read only.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.engineering_clarification import (  # noqa: E402
    admission_specification,
    build_dashboard,
    build_questions,
    build_response_register,
    build_special_issues,
    build_traceability,
    readmission_plan,
    response_template,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.drawing_generator.engineer_clarification_document import (  # noqa: E402
    render_clarification_pdf,
    write_clarification_markdown,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
M34_PACKAGE = REPO / "artifacts" / "a006-m34-production-package"
M35_PACKAGE = REPO / "artifacts" / "a006-m35-production-package"
M36_PACKAGE = REPO / "artifacts" / "a006-m36-production-package"
M37_PACKAGE = REPO / "artifacts" / "a006-m37-production-package"
M38_PACKAGE = REPO / "artifacts" / "a006-m38-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m39-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m39-recovery"
REPORTS = Path("/Users/chad/Documents/steelspec-reports")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
STRUCTURAL_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/"
    "38958_60 Sarsfield Structural drawings.pdf")
EXPECTED_M38_MANIFEST = (
    "98822ae3a29bde1058246a094da046c0768df6ec7cf6a1106a414f502290b133")
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m39-production-package/",
    "artifacts/a006-m39-recovery/",
    ".m39tmp/", ".m39-test-tmp/",
)
_NEW_M39_FILES = {
    "app/cad_engine/engineering_clarification.py",
    "app/drawing_generator/engineer_clarification_document.py",
    "scripts/m39_engineering_closure.py",
    "tests/test_m39_engineering_clarification.py",
    "tests/test_real_world_m39_decision_closure.py",
    "tests/test_real_world_m39_package_integration.py",
}
_M39_REGISTERS = (
    "m39-decision-review-register",
    "m39-decision-entity-traceability",
    "m39-special-issues-register",
    "m39-engineer-response-register",
    "m39-engineer-response-template",
    "m39-controlled-admission-specification",
    "m39-outstanding-decision-dashboard",
    "m39-clarification-document-register",
    "m39-clarification-image-register",
    "m39-readmission-plan",
    "m39-review-register",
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
        if relative in _NEW_M39_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m39-pre-existing-dirty-baseline-1",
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


def _recorded_values() -> dict[str, dict[str, Any]]:
    values: dict[str, dict[str, Any]] = {}
    for row in _read_json(
            M34_PACKAGE / "schedules" / "plate_schedule.json") or ():
        component_id = str(row.get("part_id") or "")
        values[component_id] = {
            "outline_length_mm": row.get("length_mm"),
            "outline_width_mm": row.get("width_mm"),
            "outline_thickness_mm": row.get("thickness_mm"),
            "bolt_quantity": row.get("bolt_quantity"),
            "bolt_size": row.get("bolt_size"),
            "bolt_grade": row.get("bolt_grade"),
            "bolt_type": row.get("bolt_type"),
        }
    for row in _read_json(
            M34_PACKAGE / "schedules" / "connection_schedule.json") or ():
        connection_id = str(row.get("connection_id") or "")
        first = (row.get("bolt_evidence") or [{}])[0]
        weld = (row.get("weld_evidence") or [{}])[0]
        values[connection_id] = {
            "bolt_quantity": first.get("quantity"),
            "bolt_size": first.get("nominal_size"),
            "bolt_grade": first.get("grade"),
            "bolt_type": first.get("type"),
            "weld_type": weld.get("type"),
            "weld_size": weld.get("size_mm"),
            "weld_extent": weld.get("extent"),
        }
    for row in _read_json(
            M37_PACKAGE / "registers" /
            "m37-multi-detail-feature-register.json").get(
                "bound_features") or ():
        entity_id = str(row.get("entity_id") or "")
        field = str(row.get("field") or "")
        values.setdefault(entity_id, {})[field] = row.get("value")
    for row in _read_json(
            M38_PACKAGE / "registers" /
            "m38-query-reassessment-register.json").get("records") or ():
        if row.get("outcome") in (
                "RESOLVED_BY_EXISTING_FACT_EVIDENCE",
                "RESOLVED_BY_DETAIL_EVIDENCE"):
            entity_id = str(row.get("entity_id") or "")
            field = str(row.get("field") or "")
            if row.get("value") is not None:
                values.setdefault(entity_id, {})[field] = row.get("value")
    return values


def _detail_bubble_index() -> dict[str, dict[str, Any]]:
    rows = _read_json(
        M37_PACKAGE / "registers" /
        "m37-detail-bubble-register.json")["bubbles"]
    output: dict[str, dict[str, Any]] = {}
    for row in rows:
        reference = row.get("detail_reference")
        if reference and reference not in output:
            output[reference] = row
    return output


def _detail_bubble_rows() -> list[dict[str, Any]]:
    return _read_json(
        M37_PACKAGE / "registers" /
        "m37-detail-bubble-register.json")["bubbles"]


def _render_detail_crops(
    pairs: Sequence[tuple[str, int]], output_dir: Path,
) -> dict[tuple[str, int], Path]:
    """Render crops of the original design detail for specific detail/page pairs."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    rows = _detail_bubble_rows()
    by_page: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for reference, page_number in pairs:
        candidates = [
            row for row in rows
            if row.get("detail_reference") == reference
            and int(row.get("page_number") or 0) == page_number]
        if not candidates:
            candidates = [
                row for row in rows
                if row.get("detail_reference") == reference]
        if not candidates:
            continue
        bubble = candidates[0]
        by_page.setdefault(page_number, []).append((reference, bubble))
    output_dir.mkdir(parents=True, exist_ok=True)
    images: dict[tuple[str, int], Path] = {}
    work_root = REPO / ".m39tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=work_root) as tmp:
            for page_number, items in by_page.items():
                prefix = Path(tmp) / f"page{page_number}"
                subprocess.run(
                    ["pdftoppm", "-f", str(page_number),
                     "-l", str(page_number), "-r", "220", "-png",
                     str(STRUCTURAL_PDF), str(prefix)],
                    check=True, capture_output=True, text=True)
                matches = sorted(Path(tmp).glob(f"page{page_number}-*.png"))
                if not matches:
                    continue
                image = Image.open(matches[0])
                scale = 220 / 72.0
                for reference, bubble in items:
                    cx, cy = bubble["centre"]
                    x0 = max(0, (cx - 260) * scale)
                    x1 = min(image.width, (cx + 260) * scale)
                    y0 = max(0, (cy - 420) * scale)
                    y1 = min(image.height, (cy + 45) * scale)
                    crop = image.crop((int(x0), int(y0), int(x1), int(y1)))
                    safe = re.sub(r"[^A-Za-z0-9]+", "-", reference).strip("-")
                    path = output_dir / f"{safe}-p{page_number}.png"
                    crop.save(path)
                    images[(reference, page_number)] = path
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    return images


def _update_bom_and_schedules(
    decision_ids_by_entity: Mapping[str, Sequence[str]],
    dashboard_rows: Mapping[str, Mapping[str, Any]],
) -> None:
    bom_path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(bom_path)
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        if identifier in decision_ids_by_entity:
            row["m39_engineering_closure"] = {
                "decision_ids": list(decision_ids_by_entity[identifier]),
                "response_status": dashboard_rows.get(
                    identifier, {}).get("response_status", "AWAITING_RESPONSE"),
                "fabrication_ready": False,
            }
    bom["m39_engineering_closure"] = {
        "decision_count": len(decision_ids_by_entity),
        "response_register": "registers/m39-engineer-response-register.json",
        "clarification_package": (
            "clarification/STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M39 issues engineering clarification and a controlled response "
            "workflow. It does not change BOM admission or release status."),
    }
    _write_json(bom_path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))

    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component_id = str(row.get("part_id") or "")
        if component_id in decision_ids_by_entity:
            row["m39_decision_ids"] = list(
                decision_ids_by_entity[component_id])
            row["m39_response_status"] = "AWAITING_RESPONSE"
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        connection_id = str(row.get("connection_id") or "")
        if connection_id in decision_ids_by_entity:
            row["m39_decision_ids"] = list(
                decision_ids_by_entity[connection_id])
            row["m39_response_status"] = "AWAITING_RESPONSE"
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))


def _update_completeness(summary: Mapping[str, Any]) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m39_engineering_closure"] = {
        "generated_on": DATE.isoformat(),
        "summary": dict(summary),
        "decision_register": "registers/m39-decision-review-register.json",
        "response_register": "registers/m39-engineer-response-register.json",
        "clarification_package": (
            "clarification/STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M39 engineering clarification and controlled response workflow. It "
            "does not change the M23 field counts or any release gate."),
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
    decision_issue = (
        "SS-QA-" + hashlib.sha256(
            b"M39|DECISIONS-AWAITING").hexdigest()[:12].upper())
    package_issue = (
        "SS-QA-" + hashlib.sha256(
            b"M39|CLARIFICATION-ISSUED").hexdigest()[:12].upper())
    qa_records = [
        {
            "affected_object": "M39-DECISION-REGISTER",
            "category": "ENGINEERING_DECISION",
            "classification": "ENGINEERING_APPROVAL_REQUIRED",
            "code": "M39_DECISIONS_AWAITING_RESPONSE",
            "evidence_references": [
                "registers/m39-decision-review-register.json",
                "registers/m39-engineer-response-register.json"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": decision_issue,
            "required_resolution": (
                "Obtain signed/approved responses for every M39 decision and "
                "admit them through the controlled admission gate."),
            "severity": "CRITICAL",
            "source_engine": "M39",
            "statement": (
                f"{summary['decision_count']} engineering decisions are "
                "awaiting the responsible structural engineer's response."),
        },
        {
            "affected_object": "M39-CLARIFICATION-PACKAGE",
            "category": "ENGINEERING_DECISION",
            "classification": "FACT",
            "code": "M39_CLARIFICATION_PACKAGE_ISSUED",
            "evidence_references": [
                "clarification/STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"],
            "impact": "INFORMATIONAL",
            "issue_id": package_issue,
            "required_resolution": "No action; the package is issued.",
            "severity": "INFORMATIONAL",
            "source_engine": "M39",
            "statement": (
                "The 71-decision engineer clarification package and response "
                "register have been issued."),
        },
    ]
    added_qa = 0
    for record in qa_records:
        if record["issue_id"] not in existing_qa:
            qa.setdefault("records", []).append(record)
            added_qa += 1
    added_unresolved = 0
    if decision_issue not in existing_unresolved:
        unresolved.setdefault("records", []).append({
            "affected_object": "M39-DECISION-REGISTER",
            "category": "ENGINEERING_DECISION",
            "classification": "ENGINEERING_APPROVAL_REQUIRED",
            "code": "M39_DECISIONS_AWAITING_RESPONSE",
            "evidence_references": qa_records[0]["evidence_references"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": decision_issue,
            "required_resolution": qa_records[0]["required_resolution"],
            "severity": "CRITICAL",
            "source_engine": "M39",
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
                f"M39 found release gate {gate} already true; refusing to proceed")
    readiness["m39_engineering_closure"] = {
        "summary": dict(summary),
        "decision_register": "registers/m39-decision-review-register.json",
        "response_register": "registers/m39-engineer-response-register.json",
        "clarification_package": (
            "clarification/STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "Engineering clarification is outstanding. All four release gates "
            "remain false."),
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
            counts[f"m39_{key}"] = value
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    blocks = {}
    for name in _M39_REGISTERS:
        blocks[name.replace("m39-", "").replace("-", "_")] = {
            "path": f"registers/{name}.json",
            "sha256": _sha256(PACKAGE_DIR / "registers" / f"{name}.json"),
        }
    manifest["m39_engineering_closure"] = {
        **blocks,
        "summary": dict(summary),
        "source_sha256": (
            "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"),
        "clarification_package": (
            "clarification/STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"),
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M39 engineering decision closure and controlled evidence admission. "
            "No fabrication-ready drawing; NOT FOR FABRICATION."),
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


def _counts(values: Iterable[Any]) -> dict[str, int]:
    output: dict[str, int] = {}
    for value in values:
        key = str(value)
        output[key] = output.get(key, 0) + 1
    return dict(sorted(output.items()))


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if not M38_PACKAGE.is_dir():
        raise RuntimeError("the M38 package is required")
    manifest_hash = _sha256(M38_PACKAGE / "package-manifest.json")
    if manifest_hash != EXPECTED_M38_MANIFEST:
        raise RuntimeError(
            f"M38 manifest hash is {manifest_hash}; expected "
            f"{EXPECTED_M38_MANIFEST}. Refusing to proceed.")
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M39 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M39 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE), ("M35", M35_PACKAGE),
        ("M36", M36_PACKAGE), ("M37", M37_PACKAGE), ("M38", M38_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    decisions_register = _read_json(
        M38_PACKAGE / "registers" /
        "m38-engineering-decision-register.json")
    query_register = _read_json(
        M38_PACKAGE / "registers" /
        "m38-query-reassessment-register.json")
    coverage_register = _read_json(
        M37_PACKAGE / "registers" /
        "m37-detail-coverage-register.json")
    feature_register = _read_json(
        M37_PACKAGE / "registers" /
        "m37-multi-detail-feature-register.json")
    source_register = _read_json(
        M38_PACKAGE / "registers" /
        "m38-source-verification-register.json")
    cross_checks = _read_json(
        M38_PACKAGE / "registers" /
        "m38-cross-detail-check-register.json")["checks"]
    connection_rows = {
        row["connection_id"]: row
        for row in _read_json(
            M34_PACKAGE / "schedules" / "connection_schedule.json")}
    recorded = _recorded_values()

    questions = build_questions(
        decisions=decisions_register["decisions"],
        query_rows=query_register["records"],
        coverage_register=coverage_register,
        feature_register=feature_register,
        source_register=source_register,
        cross_checks=cross_checks,
        connection_rows=connection_rows,
        recorded=recorded)
    if len(questions) != 71:
        raise RuntimeError(f"M39 built {len(questions)} questions; expected 71")
    decision_ids = [item.decision_id for item in questions]
    if len(set(decision_ids)) != 71:
        raise RuntimeError("M39 did not retain one question per M38 decision")
    priority_counts = _counts(item.priority for item in questions)
    if priority_counts != {"CRITICAL": 28, "HIGH": 39, "MEDIUM": 4}:
        raise RuntimeError(
            f"M39 priority counts are {priority_counts}; expected 28/39/4")
    status_counts = _counts(item.status for item in questions)
    traceability = build_traceability(questions)
    special_issues = build_special_issues(questions)
    response_register = build_response_register(questions)
    template = response_template()
    admission = admission_specification()
    readmission = readmission_plan(decisions_register["decisions"], ())
    dashboard = build_dashboard(questions, response_register)
    decision_ids_by_entity: dict[str, list[str]] = {}
    for decision_id, entry in traceability["by_decision"].items():
        for entity_id in (*entry["components"], *entry["connections"]):
            decision_ids_by_entity.setdefault(entity_id, []).append(decision_id)

    # Detail crops for the engineer-facing package.
    package_clarification = PACKAGE_DIR / "clarification"
    if not PACKAGE_DIR.exists():
        shutil.copytree(M38_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    coverage_rows = {
        item["entity_id"]: item
        for item in coverage_register["entities"]}
    detail_bubble_index = _detail_bubble_index()
    question_pairs: dict[str, set[tuple[str, int]]] = {}
    all_pairs: set[tuple[str, int]] = set()
    for question in questions:
        pairs: set[tuple[str, int]] = set()
        for entity_id in (
                *question.affected_components, *question.affected_connections):
            row = coverage_rows.get(entity_id) or {}
            reference = row.get("detail_reference")
            page = row.get("bubble_page")
            if reference in question.detail_references and page:
                pairs.add((reference, int(page)))
        if not pairs:
            for reference in question.detail_references:
                bubble = detail_bubble_index.get(reference)
                if bubble and bubble.get("page_number"):
                    pairs.add((reference, int(bubble["page_number"])))
        question_pairs[question.decision_id] = pairs
        all_pairs.update(pairs)
    images_by_pair = _render_detail_crops(
        sorted(all_pairs), package_clarification / "detail-crops")
    images = {
        decision_id: next(
            (images_by_pair[pair] for pair in question_pairs[decision_id]
             if pair in images_by_pair), None)
        for decision_id in question_pairs}
    images = {key: value for key, value in images.items() if value is not None}

    pdf_path = REPORTS / "STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"
    md_path = REPORTS / "STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.md"
    render_clarification_pdf(
        questions, special_issues, pdf_path,
        project_id=PROJECT, package_id=package_id, issue_date=DATE,
        sources=source_register["sources"], images=images)
    write_clarification_markdown(
        questions, special_issues, md_path,
        project_id=PROJECT, package_id=package_id, issue_date=DATE,
        sources=source_register["sources"])
    shutil.copy2(pdf_path, package_clarification / pdf_path.name)
    shutil.copy2(md_path, package_clarification / md_path.name)

    image_register = {
        "schema": "steelspec-m39-clarification-image-register-1",
        "generated_on": DATE.isoformat(),
        "image_count": len(images_by_pair),
        "source_sha256": source_register["sources"][0]["actual_sha256"],
        "images": [
            {
                "detail_reference": reference,
                "path": str(path.relative_to(PACKAGE_DIR)),
                "sha256": _sha256(path),
                "source_page": page_number,
                "source_file": STRUCTURAL_PDF.name,
            }
            for (reference, page_number), path in sorted(images_by_pair.items())],
        "statement": (
            "Crops are from the admitted original structural design PDF. No "
            "fabrication drawing was used."),
    }

    summary = {
        "decision_count": len(questions),
        "priority_counts": priority_counts,
        "status_counts": status_counts,
        "critical_count": priority_counts.get("CRITICAL", 0),
        "high_count": priority_counts.get("HIGH", 0),
        "medium_count": priority_counts.get("MEDIUM", 0),
        "special_issue_count": len(special_issues),
        "response_count": len(response_register),
        "awaiting_response_count": len(response_register),
        "admitted_response_count": 0,
        "clarification_image_count": len(images_by_pair),
        "clarification_decisions_with_image": len(images),
        "clarification_pdf_sha256": _sha256(pdf_path),
        "clarification_markdown_sha256": _sha256(md_path),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
    }

    # Write registers.
    _write_json(
        PACKAGE_DIR / "registers" / "m39-decision-review-register.json", {
            "schema": "steelspec-m39-decision-review-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "decision_count": len(questions),
            "priority_counts": priority_counts,
            "status_counts": status_counts,
            "decisions": [item.as_dict() for item in questions],
            "statement": (
                "One entry per M38 decision, retaining every affected entity "
                "and field and attaching the original design evidence."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m39-decision-entity-traceability.json", traceability)
    _write_json(
        PACKAGE_DIR / "registers" / "m39-special-issues-register.json", {
            "schema": "steelspec-m39-special-issues-1",
            "generated_on": DATE.isoformat(),
            "issue_count": len(special_issues),
            "issues": special_issues,
            "statement": (
                "The specific issues required by the M39 scope, each linked to "
                "the decisions that cover it or explicitly marked already "
                "verified/outside structural authority."),
        })
    _write_json(
        PACKAGE_DIR / "registers" / "m39-engineer-response-register.json", {
            "schema": "steelspec-m39-engineer-response-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "record_count": len(response_register),
            "records": response_register,
            "statement": (
                "One response record per decision, initially awaiting response. "
                "No response is admitted automatically."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m39-engineer-response-template.json", template)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m39-controlled-admission-specification.json", admission)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m39-outstanding-decision-dashboard.json", dashboard)
    _write_json(
        PACKAGE_DIR / "registers" / "m39-clarification-image-register.json",
        image_register)
    _write_json(
        PACKAGE_DIR / "registers" / "m39-readmission-plan.json", readmission)
    _write_json(
        PACKAGE_DIR / "registers" / "m39-clarification-document-register.json", {
            "schema": "steelspec-m39-clarification-document-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "documents": [
                {
                    "kind": "PDF",
                    "path": f"clarification/{pdf_path.name}",
                    "sha256": _sha256(pdf_path),
                    "byte_size": pdf_path.stat().st_size,
                },
                {
                    "kind": "MARKDOWN",
                    "path": f"clarification/{md_path.name}",
                    "sha256": _sha256(md_path),
                    "byte_size": md_path.stat().st_size,
                },
            ],
            "statement": (
                "The engineer-facing clarification package. It is not a "
                "fabrication drawing and is not an engineering approval."),
        })
    _write_json(
        PACKAGE_DIR / "registers" / "m39-review-register.json", {
            "schema": "steelspec-m39-review-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "sheet_count": 0,
            "clarification_document_count": 2,
            "statement": (
                "M39 issues an engineer clarification package and response "
                "workflow. It generates no fabrication drawings."),
        })

    _update_bom_and_schedules(
        decision_ids_by_entity,
        {row["decision_id"]: row for row in dashboard["rows"]})
    _update_completeness(summary)
    qa_update = _update_qa_and_unresolved(summary)
    readiness = _update_readiness(summary)
    manifest = _update_manifest(summary)
    audit = _audit_summary()

    # Guards.
    if len(questions) != 71:
        raise RuntimeError("M39 did not retain all 71 decisions")
    if priority_counts != {"CRITICAL": 28, "HIGH": 39, "MEDIUM": 4}:
        raise RuntimeError("M39 priority counts changed")
    if len(special_issues) != 16:
        raise RuntimeError("M39 did not cover the 16 specific issues")
    if not pdf_path.is_file() or not md_path.is_file():
        raise RuntimeError("M39 clarification documents were not generated")
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M39 changed release gate {gate}")
    if readiness["m39_engineering_closure"]["fabrication_ready"]:
        raise RuntimeError("M39 claimed fabrication readiness")
    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M39 changed the {name} package")
    mismatches = _verify_baseline(baseline)
    if mismatches:
        raise RuntimeError(
            "M39 changed a pre-existing file: "
            + json.dumps(mismatches[:10]))

    # Recovery evidence.
    for name in _M39_REGISTERS:
        path = PACKAGE_DIR / "registers" / f"{name}.json"
        if path.is_file():
            shutil.copy2(path, RECOVERY_DIR / f"{name}.json")
    shutil.copy2(pdf_path, RECOVERY_DIR / pdf_path.name)
    shutil.copy2(md_path, RECOVERY_DIR / md_path.name)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m39-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_m35_m36_m37_m38_unchanged": True,
        "fabrication_side_evidence_accessed": False,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m39-preservation-verification-1",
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
        "prohibited_source_access": False,
        "statement": (
            "The M39 pre-existing baseline was re-verified. M39 added new files "
            "only; no pre-existing file or M30-M38 package changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m39-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M39_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "reports": [str(pdf_path), str(md_path)],
        "package_new_registers": [
            f"registers/{name}.json" for name in _M39_REGISTERS],
        "package_new_documents": [
            f"clarification/{pdf_path.name}",
            f"clarification/{md_path.name}",
        ],
        "package_new_sheets": "none (no fabrication drawings)",
        "m30_m31_m32_m33_m34_m35_m36_m37_m38_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M39_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
        "clarification_pdf": str(pdf_path),
        "clarification_markdown": str(md_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
