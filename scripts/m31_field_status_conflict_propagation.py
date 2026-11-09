"""M31 — field-level evidence status and conflict propagation execution.

Builds a new M31 package from the admitted M13–M23 evidence, applies the reviewed M30B
conflict overlay during the package build, integrates the M30 spatial evidence, post-processes
the registers that are written outside the orchestrator, verifies the PDF text and release
gates, and writes the M31 recovery evidence.

The M30 package is read only and is never overwritten.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

os.environ.setdefault("SUPABASE_URL", "https://m31-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m31-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.autonomous_design_evidence_recovery import (  # noqa: E402
    component_recovery_records,
    geometry_observations_for_package,
)
from app.cad_engine.component_part_evidence_closure import (  # noqa: E402
    write_m17_registers,
)
from app.cad_engine.connection_evidence_integration import (  # noqa: E402
    build_m20_result,
    connection_evidence_mapping,
    write_m20_registers,
)
from app.cad_engine.engineering_decision_resolution import (  # noqa: E402
    build_m23_result,
    decision_evidence_mapping,
    write_m23_registers,
)
from app.cad_engine.field_conflict_overlay import (  # noqa: E402
    FieldConflict,
    build_field_conflict_register,
    build_field_status_register,
)
from app.cad_engine.field_evidence_status import CONFLICTED  # noqa: E402
from app.cad_engine.m30b_field_conflicts import M30B_FIELD_CONFLICTS  # noqa: E402
from app.cad_engine.member_evidence_integration import (  # noqa: E402
    build_m19_result,
    member_evidence_mapping,
    write_m19_registers,
)
from app.cad_engine.member_geometry_interpretation import (  # noqa: E402
    build_grid_coordinate_model,
    integrate_into_package,
    interpret_all_members,
)
from app.cad_engine.member_geometry_material_recovery import (  # noqa: E402
    write_m15_registers,
)
from app.cad_engine.member_geometry_reconstruction import (  # noqa: E402
    build_project_spatial_model,
    reconstruct_relationships_and_assemblies,
    recover_member_geometry,
)
from app.cad_engine.member_occurrence_spatial_evidence import (  # noqa: E402
    write_m16_registers,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.cad_engine.preliminary_package_gate import (  # noqa: E402
    evaluate_preliminary_package,
)
from app.cad_engine.project_package_orchestrator import (  # noqa: E402
    build_project_package,
)
from app.cad_engine.recovered_evidence_admission import (  # noqa: E402
    section_admissions_mapping,
    write_admission_registers,
)
from app.cad_engine.unified_structural_model import (  # noqa: E402
    build_m21_result,
    structural_evidence_mapping,
    write_m21_registers,
)
from app.cad_engine.whole_project_completeness import (  # noqa: E402
    build_m22_result,
    completeness_evidence_mapping,
    write_m22_registers,
)
from scripts.m14_evidence_admission import (  # noqa: E402
    _build_inputs,
    _build_m13_baseline,
    _build_m14,
)
from scripts.m15_member_geometry_material import _build_m15  # noqa: E402
from scripts.m16_member_occurrence_spatial import _build_m16  # noqa: E402
from scripts.m17_component_part_evidence import _build_m17  # noqa: E402

M30_PACKAGE_DIR = REPO / "artifacts" / "a006-m30-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m31-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m31-recovery"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
M30_BASELINE = REPO / "artifacts/a006-m30-recovery/pre-existing-dirty-baseline.json"
M30_CHANGED = REPO / "artifacts/a006-m30-recovery/changed-file-manifest.json"
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
SUPERSEDED_CANDIDATES = (
    "M6A-ADD-32-S102",
    "M6A-ADD-38-B17-END-PLATE",
)
CONFLICT = M30B_FIELD_CONFLICTS[0]
TARGETED_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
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


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _manifest_pdf_hashes(manifest: dict[str, Any]) -> dict[str, str]:
    return {
        item["path"]: item["sha256"]
        for item in manifest.get("artifacts", [])
        if str(item.get("path", "")).endswith(".pdf")}


def _annotate_matrix(root: Path) -> None:
    path = root / "registers" / "component-evidence-matrix.json"
    payload = _read_json(path)
    conflicts = payload.setdefault("conflicts", [])
    if not any(item.get("conflict_id") == CONFLICT.conflict_id for item in conflicts):
        conflicts.append(CONFLICT.as_mapping())
    for record in payload.get("records", []):
        if record.get("part_id") != CONFLICT.entity_id:
            continue
        record["conflicted_fields"] = sorted(set(
            list(record.get("conflicted_fields") or ()) + [CONFLICT.field]))
        record["field_status"] = {
            **dict(record.get("field_status") or {}),
            CONFLICT.field: CONFLICTED,
        }
        cell = record.setdefault("cells", {}).setdefault("bolt", {})
        cell.setdefault("raw_capture_classification", cell.get("classification"))
        cell.setdefault("raw_capture_status", cell.get("status"))
        cell["classification"] = CONFLICTED
        cell["admitted"] = False
        cell["conflict_id"] = CONFLICT.conflict_id
        cell["note"] = CONFLICT.statement()
    payload["conflict_count"] = len(conflicts)
    _write_json(path, payload)


def _annotate_completeness(root: Path) -> None:
    path = root / "registers" / "whole-project-completeness-register.json"
    payload = _read_json(path)
    conflicts = payload.setdefault("conflicts", [])
    if not any(item.get("conflict_id") == CONFLICT.conflict_id for item in conflicts):
        conflicts.append(CONFLICT.as_mapping())
    for entity in payload.get("entities", []):
        if entity.get("entity_id") != CONFLICT.entity_id:
            continue
        if entity.get("entity_type") != "PART":
            continue
        entity["conflicted_fields"] = sorted(set(
            list(entity.get("conflicted_fields") or ()) + [CONFLICT.field]))
        for field in entity.get("fields", []):
            if field.get("field") != CONFLICT.field:
                continue
            field.setdefault(
                "raw_capture_classification", field.get("classification"))
            field.setdefault("raw_capture_status", field.get("status"))
            field["classification"] = CONFLICTED
            field["status"] = CONFLICTED
            field["admitted"] = False
            field["conflict_id"] = CONFLICT.conflict_id
            field["note"] = CONFLICT.statement()
    payload["conflict_count"] = len(conflicts)
    _write_json(path, payload)


def _annotate_decision_boundary(root: Path) -> None:
    path = root / "registers" / "engineering-decision-boundary-register.json"
    payload = _read_json(path)
    conflicts = payload.setdefault("conflicts", [])
    if not any(item.get("conflict_id") == CONFLICT.conflict_id for item in conflicts):
        conflicts.append({
            "conflict_id": CONFLICT.conflict_id,
            "entity_type": CONFLICT.entity_type,
            "entity_id": CONFLICT.entity_id,
            "field": CONFLICT.field,
            "status": CONFLICTED,
            "recorded_value": CONFLICT.recorded_value,
            "required_resolution": CONFLICT.required_resolution,
            "resolution_authority": CONFLICT.resolution_authority,
            "citations": list(CONFLICT.citations),
        })
    payload["open_conflict_count"] = len(conflicts)
    _write_json(path, payload)


def _annotate_review_registers(root: Path) -> None:
    part_path = root / "registers" / "part-review-register.json"
    part_payload = _read_json(part_path)
    for sheet in part_payload.get("sheets", []):
        if sheet.get("part_id") != CONFLICT.entity_id:
            continue
        sheet["conflicted_fields"] = sorted(set(
            list(sheet.get("conflicted_fields") or ()) + [CONFLICT.field]))
        sheet["conflict_ids"] = {
            **dict(sheet.get("conflict_ids") or {}),
            CONFLICT.field: CONFLICT.conflict_id,
        }
        blockers = list(sheet.get("fabrication_blockers") or ())
        label = f"conflicted {CONFLICT.field}"
        if label not in blockers:
            blockers.append(label)
        sheet["fabrication_blockers"] = blockers
    _write_json(part_path, part_payload)

    connection_path = root / "registers" / "connection-review-register.json"
    connection_payload = _read_json(connection_path)
    for sheet in connection_payload.get("sheets", []):
        if CONFLICT.entity_id not in (sheet.get("part_ids") or ()):
            continue
        entries = list(sheet.get("part_conflicts") or ())
        if not any(
                item.get("part_id") == CONFLICT.entity_id
                and item.get("field") == CONFLICT.field
                for item in entries):
            entries.append({
                "part_id": CONFLICT.entity_id,
                "field": CONFLICT.field,
                "status": CONFLICTED,
                "conflict_id": CONFLICT.conflict_id,
                "recorded_value": CONFLICT.recorded_value,
                "required_resolution": CONFLICT.required_resolution,
                "citations": list(CONFLICT.citations),
            })
        sheet["part_conflicts"] = entries
        blockers = list(sheet.get("fabrication_blockers") or ())
        label = f"part {CONFLICT.entity_id} {CONFLICT.field} conflicted"
        if label not in blockers:
            blockers.append(label)
        sheet["fabrication_blockers"] = blockers
    _write_json(connection_path, connection_payload)


def _ensure_readiness(root: Path) -> None:
    path = root / "package-readiness.json"
    payload = _read_json(path)
    blocker = f"1 conflicted field(s) remain: {CONFLICT.entity_id}.{CONFLICT.field}"
    blockers = list(payload.get("blockers") or ())
    if blocker not in blockers:
        blockers.append(blocker)
    payload["blockers"] = blockers
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        payload[gate] = False
    _write_json(path, payload)


def _ensure_qa_and_unresolved(root: Path) -> None:
    qa_path = root / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    records = list(qa.get("records") or ())
    issue = next(
        (item for item in records
         if item.get("code") == "CONFLICTED_FIELD_NOT_RESOLVED"
         and item.get("affected_object") == CONFLICT.entity_id),
        None)
    if issue is None:
        issue = {
            "issue_id": "SS-QA-M31-CONFLICT-SS-PT-0014-BOLT-GRADE",
            "code": "CONFLICTED_FIELD_NOT_RESOLVED",
            "severity": "CRITICAL",
            "category": "EVIDENCE_CONFLICT",
            "affected_object": CONFLICT.entity_id,
            "statement": (
                f"{CONFLICT.entity_id}.{CONFLICT.field} is CONFLICTED. Recorded value "
                f"{CONFLICT.recorded_value!r} is retained as historical capture but is "
                f"not admitted as a decided value. {CONFLICT.original_design_evidence}"),
            "required_resolution": CONFLICT.required_resolution,
            "evidence_references": list(CONFLICT.citations),
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M31",
            "classification": CONFLICTED,
        }
        records.append(issue)
    qa["records"] = records
    qa["counts"] = {
        severity: sum(1 for item in records if item.get("severity") == severity)
        for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")}
    _write_json(qa_path, qa)

    unresolved_path = root / "registers" / "unresolved-engineering-register.json"
    unresolved = _read_json(unresolved_path)
    rows = list(unresolved.get("records") or ())
    if not any(
            item.get("code") == "CONFLICTED_FIELD_NOT_RESOLVED"
            and item.get("affected_object") == CONFLICT.entity_id
            for item in rows):
        rows.append(issue)
    unresolved["records"] = rows
    unresolved["count"] = len(rows)
    _write_json(unresolved_path, unresolved)


def _update_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / "package-manifest.json"
    manifest = _read_json(manifest_path)
    artifacts: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "package-manifest.json":
            continue
        relative = str(path.relative_to(root))
        artifacts.append({
            "path": relative,
            "sha256": _sha256(path),
            "byte_size": path.stat().st_size,
        })
    manifest["artifacts"] = artifacts
    qa = _read_json(root / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        root / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    for path in sorted((root / "schedules").glob("*.json")):
        payload = _read_json(path)
        if isinstance(payload, list):
            schedule_records += len(payload)
    counts = manifest.setdefault("counts", {})
    counts["qa_issues"] = len(qa.get("records") or ())
    counts["unresolved_engineering"] = len(unresolved.get("records") or ())
    counts["schedule_records"] = schedule_records
    counts["conflicted_fields"] = 1
    status = _read_json(root / "registers" / "field-status-register.json")
    counts["field_status_records"] = status.get("record_count", 0)
    manifest["qa"]["sha256"] = _sha256(
        root / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        root / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["part_review"]["sha256"] = _sha256(
        root / "registers" / "part-review-register.json")
    manifest["connection_review"]["sha256"] = _sha256(
        root / "registers" / "connection-review-register.json")
    manifest["readiness"] = _read_json(root / "package-readiness.json")
    manifest["m31_field_status"] = {
        "field_status_register": "registers/field-status-register.json",
        "field_status_register_sha256": _sha256(
            root / "registers" / "field-status-register.json"),
        "field_conflict_register": "registers/field-conflict-register.json",
        "field_conflict_register_sha256": _sha256(
            root / "registers" / "field-conflict-register.json"),
        "conflicted_fields": 1,
        "field_status_records": status.get("record_count", 0),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M31 field-level evidence status. A CONFLICTED field is exposed, not "
            "resolved; no replacement value is proposed and no release gate changed."),
    }
    _write_json(manifest_path, manifest)
    return manifest


def _verify_registers(root: Path) -> dict[str, Any]:
    status = _read_json(root / "registers" / "field-status-register.json")
    record = next(
        (item for item in status.get("records", [])
         if item.get("entity_type") == "PART"
         and item.get("entity_id") == CONFLICT.entity_id
         and item.get("field") == CONFLICT.field),
        None)
    if record is None or record.get("status") != CONFLICTED:
        raise RuntimeError("M31 field-status register does not mark the conflict")
    if record.get("value") != CONFLICT.recorded_value:
        raise RuntimeError("M31 field-status register changed the recorded value")
    if record.get("admitted") is not False:
        raise RuntimeError("M31 field-status register admitted the conflicted value")
    conflicts = _read_json(root / "registers" / "field-conflict-register.json")
    if conflicts.get("count") != 1:
        raise RuntimeError("M31 conflict register count is not 1")
    plate = _read_json(root / "schedules" / "plate_schedule.json")
    row = next(
        (item for item in plate if item.get("part_id") == CONFLICT.entity_id), None)
    if row is None:
        raise RuntimeError("SS-PT-0014 is missing from the plate schedule")
    if row.get("bolt_grade") != CONFLICT.recorded_value:
        raise RuntimeError("M31 changed the recorded plate bolt grade")
    if row.get("bolt_grade_status") != CONFLICTED:
        raise RuntimeError("M31 plate schedule does not mark the conflict")
    if row.get("bolt_grade_admitted") is not False:
        raise RuntimeError("M31 plate schedule admitted the conflict")
    sheet = next(
        (item for item in _read_json(
            root / "registers" / "part-review-register.json").get("sheets", [])
         if item.get("part_id") == CONFLICT.entity_id),
        None)
    if sheet is None or CONFLICT.field not in (sheet.get("conflicted_fields") or ()):
        raise RuntimeError("M31 part review register does not mark the conflict")
    if "NOT FOR FABRICATION" not in str(sheet.get("banner") or "").upper():
        raise RuntimeError("M31 part review sheet lost the review banner")
    unresolved = _read_json(
        root / "registers" / "unresolved-engineering-register.json")
    if not any(
            item.get("code") == "CONFLICTED_FIELD_NOT_RESOLVED"
            and item.get("affected_object") == CONFLICT.entity_id
            for item in unresolved.get("records", [])):
        raise RuntimeError("M31 unresolved register does not contain the conflict")
    readiness = _read_json(root / "package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M31 changed release gate {gate}")
    return {
        "status_record": record,
        "plate_row": row,
        "part_review": sheet,
        "unresolved_count": unresolved.get("count"),
        "readiness": readiness,
    }


def _verify_pdfs(root: Path) -> dict[str, Any]:
    m30_manifest = _read_json(M30_PACKAGE_DIR / "package-manifest.json")
    m31_manifest = _read_json(root / "package-manifest.json")
    m30_pdfs = _manifest_pdf_hashes(m30_manifest)
    m31_pdfs = _manifest_pdf_hashes(m31_manifest)
    changed = sorted(
        path for path in set(m30_pdfs) | set(m31_pdfs)
        if m30_pdfs.get(path) != m31_pdfs.get(path))
    expected = sorted(TARGETED_PDFS)
    if changed != expected:
        raise RuntimeError(
            f"M31 PDF change set is not the targeted set: {changed!r}")
    review = _pdf_text(
        root / "drawing-production/part-review-sheets/"
        "SS-DWG-PR-C0F941BA-part-review.pdf")
    production = _pdf_text(
        root / "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf")
    for label, text in (("review", review), ("production", production)):
        upper = text.upper()
        if "CONFLICTED" not in upper:
            raise RuntimeError(f"M31 {label} PDF does not print CONFLICTED")
        if "NOT FOR FABRICATION" not in upper:
            raise RuntimeError(f"M31 {label} PDF lost the review banner")
    if "GRADE CONFLICTED" not in production.upper():
        raise RuntimeError("M31 production PDF has no GRADE CONFLICTED callout")
    if "HOLE DIAMETER NOT STATED" not in production.upper():
        raise RuntimeError("M31 production PDF does not withhold the hole diameter")
    if "4 × M16 8.8 — NOMINAL" in production:
        raise RuntimeError("M31 production PDF still presents 8.8 as the callout")
    return {
        "changed_pdfs": changed,
        "expected_pdfs": expected,
        "review_text_has_conflict": "CONFLICTED" in review.upper(),
        "production_text_has_conflict": "GRADE CONFLICTED" in production.upper(),
        "production_withholds_hole_diameter": (
            "HOLE DIAMETER NOT STATED" in production.upper()),
        "review_banner_present": (
            "NOT FOR FABRICATION" in review.upper()
            and "NOT FOR FABRICATION" in production.upper()),
    }


def _audit_summary(root: Path) -> dict[str, Any]:
    manifest = _read_json(root / "package-manifest.json")
    counts = manifest.get("counts") or {}
    result = audit_package(
        root,
        expected_counts={
            "schedule_records": counts.get("schedule_records"),
            "qa_issues": counts.get("qa_issues"),
            "unresolved_engineering": counts.get("unresolved_engineering"),
            "artifact_count": len(manifest.get("artifacts") or ()),
        },
        allowed_pdf_changes=TARGETED_PDFS,
    )
    checks = list(getattr(result, "checks", ()) or ())
    failures = [
        {
            "code": getattr(item, "check_id", getattr(item, "code", "")),
            "status": getattr(item, "status", ""),
            "severity": getattr(item, "severity", ""),
            "explanation": getattr(item, "explanation", ""),
            "affected": list(getattr(item, "affected", ()) or ()),
        }
        for item in checks
        if getattr(item, "status", "") == "FAIL"
    ]
    return {
        "verdict": getattr(result, "verdict", None),
        "check_count": len(checks),
        "failure_count": len(failures),
        "failures": failures,
        "mandatory_pass": getattr(result, "mandatory_pass", None),
    }


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M31 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M31 does not overwrite prior recovery.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    m30_manifest_before = _read_json(M30_PACKAGE_DIR / "package-manifest.json")
    m30_hashes_before = {
        item["path"]: item["sha256"]
        for item in m30_manifest_before.get("artifacts", [])}

    inputs = _build_inputs()
    m13_dir = Path(tempfile.mkdtemp(prefix="m31-m13-"))
    m13 = _build_m13_baseline(inputs, m13_dir)
    m14_dir = Path(tempfile.mkdtemp(prefix="m31-m14-"))
    m14_result, admission = _build_m14(inputs, m14_dir, m13)
    m15_dir = Path(tempfile.mkdtemp(prefix="m31-m15-"))
    m15_result, m15_package = _build_m15(
        inputs, m14_result=m14_result, admission=admission, output=m15_dir)
    m16_dir = Path(tempfile.mkdtemp(prefix="m31-m16-"))
    m16_result, m16_package = _build_m16(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, output=m16_dir)
    m17_dir = Path(tempfile.mkdtemp(prefix="m31-m17-"))
    m17_result, m23_package, inventory = _build_m17(
        inputs, m14_result=m14_result, admission=admission,
        m15_result=m15_result, m16_result=m16_result,
        m16_package=m16_package, output=m17_dir,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        unprinted_capture_is_unresolved=True)

    m19_result = build_m19_result(
        project_id=PROJECT,
        package_members=m23_package.package.members,
        admission=admission,
        m15=m15_result,
        m16=m16_result,
        package_connections=m23_package.package.connections,
        generated_on=DATE.isoformat())
    m20_result = build_m20_result(
        project_id=PROJECT,
        package_connections=m23_package.package.connections,
        package_parts=m23_package.package.parts,
        m15=m15_result, admission=admission, m16=m16_result,
        drawing_register=m23_package.drawing_register,
        generated_on=DATE.isoformat())
    reconstruction = recover_member_geometry(m23_package.package)
    spatial = build_project_spatial_model(
        reconstruction,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])))
    m11_relationships = reconstruct_relationships_and_assemblies(
        m23_package.package, reconstruction,
        location_evidence=inputs["location"], spatial_model=spatial)
    m21_result = build_m21_result(
        project_id=PROJECT,
        package_members=m23_package.package.members,
        package_parts=m23_package.package.parts,
        m20_result=m20_result,
        m11_relationships=m11_relationships,
        m19_result=m19_result,
        drawing_register=m23_package.drawing_register,
        package_assemblies=m23_package.package.assemblies,
        generated_on=DATE.isoformat())

    intermediate_dir = Path(tempfile.mkdtemp(prefix="m31-intermediate-"))
    write_admission_registers(intermediate_dir, admission)
    write_m15_registers(intermediate_dir, m15_result)
    write_m16_registers(intermediate_dir, m16_result)
    write_m17_registers(intermediate_dir, m17_result)
    write_m19_registers(intermediate_dir, m19_result)
    write_m20_registers(intermediate_dir, m20_result)
    write_m21_registers(intermediate_dir, m21_result)
    intermediate = build_project_package(
        PROJECT, intermediate_dir,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(inputs["recovery"])),
        connection_applicability=inputs["recovery"].connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        issue_date=DATE)

    m22_result = build_m22_result(
        project_id=PROJECT,
        package_members=intermediate.package.members,
        package_parts=intermediate.package.parts,
        m20_result=m20_result,
        m21_result=m21_result,
        m19_result=m19_result,
        package_assemblies=intermediate.package.assemblies,
        generated_on=DATE.isoformat())
    m23_result = build_m23_result(
        project_id=PROJECT,
        m22_result=m22_result,
        m20_result=m20_result,
        m21_result=m21_result,
        generated_on=DATE.isoformat())

    base_dir = Path(tempfile.mkdtemp(prefix="m31-base-"))
    write_admission_registers(base_dir, admission)
    write_m15_registers(base_dir, m15_result)
    write_m16_registers(base_dir, m16_result)
    write_m17_registers(base_dir, m17_result)
    write_m19_registers(base_dir, m19_result)
    write_m20_registers(base_dir, m20_result)
    write_m21_registers(base_dir, m21_result)
    write_m22_registers(base_dir, m23_result.completeness)
    write_m23_registers(base_dir, m23_result)

    package = build_project_package(
        PROJECT, base_dir,
        repository=inputs["store"],
        enrichment=inputs["enrichment"],
        location_evidence=inputs["location"],
        inventory=inventory,
        geometry_observations=(
            inputs["geometry"]
            + geometry_observations_for_package(inputs["recovery"])),
        recoveries=(
            tuple(inputs["base_recoveries"])
            + component_recovery_records(inputs["recovery"])),
        connection_applicability=inputs["recovery"].connection_applicability(),
        section_admissions=section_admissions_mapping(admission),
        member_evidence=member_evidence_mapping(m19_result),
        connection_evidence=connection_evidence_mapping(m20_result),
        structural_relationship_evidence=structural_evidence_mapping(m21_result),
        structural_relationships=[
            item.as_mapping() for item in m21_result.relationships],
        completeness_evidence=completeness_evidence_mapping(
            m23_result.completeness),
        decision_evidence=decision_evidence_mapping(m23_result),
        member_review_sheets=True,
        part_review_sheets=True,
        connection_review_sheets=True,
        assembly_review_sheets=True,
        superseded_candidate_recovery_ids=SUPERSEDED_CANDIDATES,
        project_weld_evidence=True,
        field_conflicts=M30B_FIELD_CONFLICTS,
        issue_date=DATE)

    # Integrate the accepted M30 spatial evidence into the new M31 package.
    geometry = _read_json(
        CAPTURES / "a006-design-member-geometry-evidence.json")
    location = _read_json(
        CAPTURES / "a006-design-member-location-evidence.json")
    spatial_observations = _read_json(
        CAPTURES / "a006-design-m16-spatial-observations.json")
    members_for_spatial = _read_json(
        base_dir / "schedules" / "member_schedule.json")
    grid_model = build_grid_coordinate_model(
        geometry["observations"], spatial_observations["grid_bubbles"])
    interpretations = interpret_all_members(
        members_for_spatial,
        geometry_observations=geometry["observations"],
        location_observations=location["observations"],
        spatial_observations=spatial_observations["observations"],
        grid_model=grid_model)
    if len(interpretations) != 14:
        raise RuntimeError("M31 did not interpret all 14 members")
    integrate_into_package(
        base_dir, PACKAGE_DIR,
        interpretations=interpretations, grid_model=grid_model,
        generated_on=DATE.isoformat())

    _annotate_matrix(PACKAGE_DIR)
    _annotate_completeness(PACKAGE_DIR)
    _annotate_decision_boundary(PACKAGE_DIR)
    _annotate_review_registers(PACKAGE_DIR)
    _ensure_readiness(PACKAGE_DIR)
    _ensure_qa_and_unresolved(PACKAGE_DIR)
    manifest = _update_manifest(PACKAGE_DIR)

    register_evidence = _verify_registers(PACKAGE_DIR)
    pdf_evidence = _verify_pdfs(PACKAGE_DIR)
    gate = evaluate_preliminary_package(PACKAGE_DIR)
    audit = _audit_summary(PACKAGE_DIR)

    m30_manifest_after = _read_json(M30_PACKAGE_DIR / "package-manifest.json")
    m30_hashes_after = {
        item["path"]: item["sha256"]
        for item in m30_manifest_after.get("artifacts", [])}
    if m30_hashes_before != m30_hashes_after:
        raise RuntimeError("M31 changed the M30 package")

    _write_json(RECOVERY_DIR / "field-status-register.json",
                _read_json(PACKAGE_DIR / "registers" / "field-status-register.json"))
    _write_json(RECOVERY_DIR / "field-conflict-register.json",
                _read_json(PACKAGE_DIR / "registers" / "field-conflict-register.json"))
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "preliminary-package-gate.json", gate.as_mapping())
    _write_json(RECOVERY_DIR / "m29-audit-summary.json", audit)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m31-verification-1",
        "generated_on": DATE.isoformat(),
        "register_evidence": register_evidence,
        "pdf_evidence": pdf_evidence,
        "gate": gate.as_mapping(),
        "audit": audit,
        "m30_package_unchanged": m30_hashes_before == m30_hashes_after,
        "conflict": CONFLICT.as_mapping(),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m31-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "files_added": [
            "app/cad_engine/field_evidence_status.py",
            "app/cad_engine/m30b_field_conflicts.py",
            "app/cad_engine/field_conflict_overlay.py",
            "app/cad_engine/preliminary_package_gate.py",
            "tests/test_real_world_m31_field_status_conflict_propagation.py",
            "tests/test_real_world_m31_preliminary_package_gate.py",
            "scripts/m31_field_status_conflict_propagation.py",
        ],
        "files_modified": [
            "app/cad_engine/design_fabrication_package.py",
            "app/cad_engine/project_package_orchestrator.py",
            "app/cad_engine/drawing_production_engine.py",
            "app/cad_engine/package_coherence_audit.py",
            "app/drawing_generator/part_review_sheet.py",
        ],
        "package_targeted_pdf_changes": pdf_evidence["changed_pdfs"],
        "report": str(
            Path("/Users/chad/Documents/steelspec-reports") /
            "STEELSPEC-A006-M31-FIELD-LEVEL-EVIDENCE-STATUS-AND-CONFLICT-"
            "PROPAGATION-2026-11-06.md"),
    })

    print(json.dumps({
        "verdict": "M31_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "artifact_count": len(manifest.get("artifacts", [])),
        "conflicted_fields": manifest["counts"].get("conflicted_fields"),
        "field_status_records": manifest["counts"].get("field_status_records"),
        "qa_issues": manifest["counts"].get("qa_issues"),
        "unresolved_engineering": manifest["counts"].get("unresolved_engineering"),
        "gate_passed": gate.passed,
        "gate_failed": list(gate.failed_codes),
        "audit": audit,
        "pdf_evidence": pdf_evidence,
        "m30_package_unchanged": m30_hashes_before == m30_hashes_after,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
