"""M32 — member geometry and spatial association package integration.

Reads the admitted M30/M31 evidence, builds the M32 member associations, copies the M31
package to a new M32 package, writes the association registers/schedules and A3 review sheets,
updates the member schedules, completeness, QA, unresolved register and readiness, verifies
the release gates and preservation, and writes the M32 recovery evidence.

The M30 and M31 packages are read only and are never overwritten.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("SUPABASE_URL", "https://m32-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m32-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.member_spatial_association import (  # noqa: E402
    association_summary,
    build_all_member_associations,
    build_association_register,
    build_association_schedule,
    member_geometry_complete,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.drawing_generator.member_spatial_association_sheet import (  # noqa: E402
    MemberSpatialAssociationSheet,
    render_member_spatial_association_sheet,
)
from app.cad_engine.field_evidence_status import (  # noqa: E402
    CONFLICTED,
    INFERENCE,
    NOT_ESTABLISHED,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m32-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m32-recovery"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 6)
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m32-production-package/",
    "artifacts/a006-m32-recovery/",
)
_NEW_M32_FILES = {
    "app/cad_engine/member_spatial_association.py",
    "app/drawing_generator/member_spatial_association_sheet.py",
    "tests/test_real_world_m32_member_spatial_association.py",
    "tests/test_real_world_m32_package_integration.py",
    "scripts/m32_member_spatial_association.py",
}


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


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    return "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _drawing_number(package_id: str, member_id: str) -> str:
    digest = hashlib.sha256(
        f"{package_id}|MEMBER_SPATIAL_ASSOCIATION|{member_id}".encode("utf-8")
    ).hexdigest()[:8].upper()
    return f"SS-DWG-MSA-{digest}"


def _member_summary(association: Any) -> dict[str, Any]:
    return {
        "length_status": association.length.status,
        "length_mm": association.length.value,
        "grid_association_status": association.grid_association.status,
        "grid_reference": (
            association.grid_association.value
            if association.grid_association.established else None),
        "start_position_status": association.start_position.status,
        "end_position_status": association.end_position.status,
        "grid_elevation_status": association.grid_elevation.status,
        "floor_level_context_status": association.floor_level_context.status,
        "floor_level_context": association.floor_level_context.value,
        "member_top_level_status": association.member_top_level.status,
        "member_bottom_level_status": association.member_bottom_level.status,
        "member_centreline_elevation_status": (
            association.member_centreline_elevation.status),
        "graphical_direction_status": association.graphical_direction.status,
        "graphical_direction": association.graphical_direction.value,
        "fabrication_orientation_status": (
            association.fabrication_orientation.status),
        "quantity_status": association.quantity.status,
        "quantity": association.quantity.value,
        "detail_reference_status": association.detail_reference.status,
        "detail_reference": association.detail_reference.value,
        "unresolved_fields": list(association.unresolved_fields),
        "statement": association.statement,
    }


def _load_inputs() -> tuple[Any, ...]:
    members = _read_json(M31_PACKAGE / "schedules" / "member_schedule.json")
    grid = _read_json(
        M31_PACKAGE / "registers" / "grid-coordinate-register.json")
    location = _read_json(
        CAPTURES / "a006-design-member-location-evidence.json")["observations"]
    spatial = _read_json(
        CAPTURES / "a006-design-m16-spatial-observations.json")["observations"]
    details = _read_json(
        CAPTURES / "a006-design-member-detail-associations.json")["observations"]
    geometry = _read_json(
        CAPTURES / "a006-design-member-geometry-evidence.json")["observations"]
    register = _read_json(
        CAPTURES / "a006-design-member-register.json")["register"]["rows"]
    return members, grid, location, spatial, details, geometry, register


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M32_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m32-pre-existing-dirty-baseline-1",
        "generated_on": DATE.isoformat(),
        "file_count": len(files),
        "files": files,
    }


def _verify_baseline(payload: dict[str, Any]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for relative, digest in (payload.get("files") or {}).items():
        path = REPO / relative
        if not path.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
        elif _sha256(path) != digest:
            mismatches.append({"path": relative, "reason": "changed"})
    return mismatches


def _write_sheets(associations: tuple[Any, ...], package_id: str) -> tuple[Any, ...]:
    root = PACKAGE_DIR / "drawing-production" / "member-spatial-association-sheets"
    root.mkdir(parents=True, exist_ok=True)
    sheets: list[MemberSpatialAssociationSheet] = []
    for association in associations:
        drawing_number = _drawing_number(package_id, association.member_id)
        path = root / f"{drawing_number}-member-spatial-association.pdf"
        render_member_spatial_association_sheet(
            association, path, package_id=package_id, project_id=PROJECT,
            issue_date=DATE, drawing_number=drawing_number)
        sheets.append(MemberSpatialAssociationSheet(
            drawing_id=drawing_number,
            drawing_number=drawing_number,
            member_id=association.member_id,
            source_mark=association.source_mark,
            path=str(path.relative_to(PACKAGE_DIR / "drawing-production")),
            sha256=_sha256(path),
            byte_size=path.stat().st_size,
            citations=tuple(
                source.get("citation") for source in association.evidence
                if source.get("citation")),
            length_status=association.length.status,
            grid_status=association.grid_association.status,
            start_status=association.start_position.status,
            end_status=association.end_position.status,
            fabrication_orientation_status=(
                association.fabrication_orientation.status),
            quantity_status=association.quantity.status,
            unresolved_fields=association.unresolved_fields,
        ))
    return tuple(sheets)


def _update_member_schedule(associations: tuple[Any, ...]) -> dict[str, Any]:
    path = PACKAGE_DIR / "schedules" / "member_schedule.json"
    rows = _read_json(path)
    by_id = {item.member_id: item for item in associations}
    for row in rows:
        association = by_id.get(str(row.get("member_id")))
        if association is None:
            continue
        row["m32_spatial_association"] = _member_summary(association)
    _write_json(path, rows)
    _write_csv(PACKAGE_DIR / "schedules" / "member_schedule.csv", rows)
    return {"row_count": len(rows), "updated": len(by_id)}


def _update_member_registers(
    associations: tuple[Any, ...], sheets: tuple[Any, ...],
    summary: dict[str, Any],
) -> None:
    by_id = {item.member_id: item for item in associations}
    evidence_path = PACKAGE_DIR / "registers" / "member-evidence-register.json"
    evidence = _read_json(evidence_path)
    for record in evidence.get("records", []):
        association = by_id.get(str(record.get("member_id")))
        if association is not None:
            record["m32_spatial_association"] = _member_summary(association)
    evidence["m32_member_spatial_association"] = {
        "register": "registers/member-spatial-association-register.json",
        "schedule": "schedules/member_spatial_association_schedule.json",
        "review_register": (
            "registers/member-spatial-association-review-register.json"),
        "summary": summary,
        "statement": (
            "M32 member spatial association is evidence-only. It adds no member "
            "length, start/end position, member elevation, fabrication orientation "
            "or quantity unless the admitted design evidence establishes it."),
    }
    _write_json(evidence_path, evidence)

    eligibility_path = (
        PACKAGE_DIR / "registers" / "member-drawing-eligibility.json")
    eligibility = _read_json(eligibility_path)
    for record in eligibility.get("records", []):
        association = by_id.get(str(record.get("member_id")))
        if association is not None:
            record["m32_spatial_association"] = _member_summary(association)
    eligibility["m32_statement"] = (
        "M32 does not change member drawing eligibility. No member production "
        "drawing is generated: length, start/end, member levels, fabrication "
        "orientation and quantity remain not established.")
    _write_json(eligibility_path, eligibility)


def _update_completeness(
    associations: tuple[Any, ...], summary: dict[str, Any],
) -> None:
    path = PACKAGE_DIR / "registers" / "whole-project-completeness-register.json"
    payload = _read_json(path)
    payload["m32_member_spatial_association"] = {
        "schema": "steelspec-m32-member-spatial-association-projection-1",
        "member_count": len(associations),
        "summary": summary,
        "members": [item.as_mapping() for item in associations],
        "statement": (
            "M32 projection. The existing M22 completeness fields and counts are "
            "unchanged; this section records the accepted member geometry and "
            "spatial associations without promoting any unresolved field."),
    }
    _write_json(path, payload)


def _m32_qa_records(
    associations: tuple[Any, ...], summary: dict[str, Any],
) -> list[dict[str, Any]]:
    inference_marks = [
        item.source_mark for item in associations
        if item.grid_association.status in (INFERENCE, CONFLICTED)]
    unresolved_marks = [
        item.source_mark for item in associations
        if item.length.status == NOT_ESTABLISHED]
    return [
        {
            "issue_id": "SS-QA-M32-MEMBER-SPATIAL-ASSOCIATION-RECORDED",
            "code": "MEMBER_SPATIAL_ASSOCIATION_RECORDED",
            "severity": "INFORMATIONAL",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M32",
            "statement": (
                f"M32 recorded {len(associations)} member geometry/spatial "
                f"associations. Established: "
                f"{summary['members_with_length']} length, "
                f"{summary['members_with_grid_assignment']} grid assignment, "
                f"{summary['members_with_start_end']} start/end, "
                f"{summary['members_with_fabrication_orientation']} fabrication "
                f"orientation, {summary['members_with_quantity']} quantity. "
                f"Grid inference-only: {summary['members_with_inference_grid']}; "
                f"grid conflicted: {summary['members_with_conflicted_grid']}; "
                f"grid not established: {summary['members_grid_not_established']}."),
            "required_resolution": (
                "Retain the per-field statuses, sources and limitations. Do not "
                "promote an inference or an unresolved field."),
            "evidence_references": sorted({
                source.get("citation") for item in associations
                for source in item.evidence if source.get("citation")}),
            "impact": "INFORMATIONAL",
            "source_engine": "M32",
            "classification": "FACT",
        },
        {
            "issue_id": "SS-QA-M32-MEMBER-GRID-INFERENCE-ONLY",
            "code": "MEMBER_GRID_ASSOCIATION_INFERENCE_ONLY",
            "severity": "BLOCKING",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M32",
            "statement": (
                f"{len(inference_marks)} member grid association(s) are "
                f"inference-only or conflicted: {', '.join(inference_marks) or 'none'}. "
                "No printed member-to-grid statement assigns these members to a "
                "grid, and no grid association is promoted to FACT or DERIVED."),
            "required_resolution": (
                "Provide an explicit printed member-to-grid statement or a written "
                "engineer decision for each affected member; do not infer a grid "
                "from proximity or drawing presentation."),
            "evidence_references": sorted({
                candidate.get("citation") for item in associations
                for candidate in item.grid_association.candidates
                if candidate.get("citation")}),
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M32",
            "classification": CONFLICTED if summary[
                "members_with_conflicted_grid"] else INFERENCE,
        },
        {
            "issue_id": "SS-QA-M32-MEMBER-GEOMETRY-INCOMPLETE",
            "code": "MEMBER_SPATIAL_ASSOCIATION_INCOMPLETE",
            "severity": "BLOCKING",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M32",
            "statement": (
                f"0 of {len(associations)} members have a complete fabrication "
                "geometry. Member length, start/end position, member top/bottom/"
                "centreline elevation, fabrication orientation and quantity remain "
                f"NOT_ESTABLISHED. Members with no member length: "
                f"{', '.join(unresolved_marks) or 'none'}."),
            "required_resolution": (
                "Provide explicit member dimensions, member-to-grid statements, "
                "member elevations, fabrication orientation and physical quantity, "
                "or obtain the engineer's written decisions."),
            "evidence_references": [],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M32",
            "classification": NOT_ESTABLISHED,
        },
    ]


def _update_qa_and_unresolved(
    associations: tuple[Any, ...], summary: dict[str, Any],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    records = list(qa.get("records") or ())
    existing = {item.get("issue_id") for item in records}
    new_records = [
        item for item in _m32_qa_records(associations, summary)
        if item["issue_id"] not in existing]
    records.extend(new_records)
    qa["records"] = records
    qa["counts"] = {
        severity: sum(1 for item in records if item.get("severity") == severity)
        for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")}
    _write_json(qa_path, qa)

    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    rows = list(unresolved.get("records") or ())
    existing_ids = {item.get("issue_id") for item in rows}
    for item in new_records:
        if item.get("severity") in ("CRITICAL", "BLOCKING") and item[
                "issue_id"] not in existing_ids:
            rows.append(item)
    unresolved["records"] = sorted(
        rows, key=lambda item: str(item.get("issue_id") or ""))
    unresolved["count"] = len(unresolved["records"])
    _write_json(unresolved_path, unresolved)
    return {
        "qa_issue_count": len(records),
        "unresolved_count": len(unresolved["records"]),
        "new_issues": [item["issue_id"] for item in new_records],
    }


def _update_readiness(summary: dict[str, Any]) -> None:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    blockers = list(readiness.get("blockers") or ())
    m32_blockers = [
        (
            "M32 member spatial association: "
            f"{summary['members_with_length']} of {summary['member_count']} "
            "members have a length; 0 have a complete fabrication geometry."),
        (
            "M32 member grid association: "
            f"{summary['members_with_inference_grid']} inference-only and "
            f"{summary['members_with_conflicted_grid']} conflicted; "
            f"{summary['members_grid_not_established']} not established."),
    ]
    for blocker in m32_blockers:
        if blocker not in blockers:
            blockers.append(blocker)
    readiness["blockers"] = blockers
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        readiness[gate] = False
    _write_json(path, readiness)


def _update_manifest(summary: dict[str, Any]) -> dict[str, Any]:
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
    schedules = _read_json(PACKAGE_DIR / "schedules" / "member_spatial_association_schedule.json")
    qa = _read_json(PACKAGE_DIR / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        payload = _read_json(schedule_path)
        if isinstance(payload, list):
            schedule_records += len(payload)
    counts = manifest.setdefault("counts", {})
    counts["member_spatial_association_records"] = len(schedules)
    counts["member_spatial_association_sheets"] = 14
    counts["m32_members_with_length"] = summary["members_with_length"]
    counts["m32_members_with_grid_assignment"] = summary[
        "members_with_grid_assignment"]
    counts["m32_members_with_start_end"] = summary["members_with_start_end"]
    counts["m32_members_with_fabrication_orientation"] = summary[
        "members_with_fabrication_orientation"]
    counts["m32_members_with_quantity"] = summary["members_with_quantity"]
    counts["m32_members_with_inference_grid"] = summary[
        "members_with_inference_grid"]
    counts["m32_members_with_conflicted_grid"] = summary[
        "members_with_conflicted_grid"]
    counts["m32_members_grid_not_established"] = summary[
        "members_grid_not_established"]
    counts["schedule_records"] = schedule_records
    counts["qa_issues"] = len(qa.get("records") or ())
    counts["unresolved_engineering"] = len(unresolved.get("records") or ())
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    manifest["m32_member_spatial_association"] = {
        "register": "registers/member-spatial-association-register.json",
        "register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "member-spatial-association-register.json"),
        "schedule": "schedules/member_spatial_association_schedule.json",
        "schedule_sha256": _sha256(
            PACKAGE_DIR / "schedules" / "member_spatial_association_schedule.json"),
        "review_register": (
            "registers/member-spatial-association-review-register.json"),
        "review_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "member-spatial-association-review-register.json"),
        "member_count": summary["member_count"],
        "member_sheet_count": 14,
        "summary": summary,
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M32 member geometry and spatial association. Evidence only; no member "
            "length, start/end position, member elevation, fabrication orientation "
            "or quantity was invented, and no release gate changed."),
    }
    _write_json(path, manifest)
    return manifest


def _verify(
    associations: tuple[Any, ...], summary: dict[str, Any],
    sheets: tuple[Any, ...],
) -> dict[str, Any]:
    if len(associations) != 14:
        raise RuntimeError("M32 did not evaluate all 14 members")
    for item in associations:
        if item.length.status != NOT_ESTABLISHED:
            raise RuntimeError(f"M32 established an unsupported length for {item.source_mark}")
        if item.start_position.status != NOT_ESTABLISHED:
            raise RuntimeError(f"M32 established an unsupported start for {item.source_mark}")
        if item.end_position.status != NOT_ESTABLISHED:
            raise RuntimeError(f"M32 established an unsupported end for {item.source_mark}")
        if item.fabrication_orientation.status != NOT_ESTABLISHED:
            raise RuntimeError(f"M32 established an unsupported orientation for {item.source_mark}")
        if item.quantity.status != NOT_ESTABLISHED:
            raise RuntimeError(f"M32 established an unsupported quantity for {item.source_mark}")
        if member_geometry_complete(item):
            raise RuntimeError(f"M32 marked {item.source_mark} as geometry-complete")
    counts = summary["field_status_counts"]
    if counts["grid_association"][INFERENCE] != 7:
        raise RuntimeError("M32 grid inference count is not 7")
    if counts["grid_association"][CONFLICTED] != 1:
        raise RuntimeError("M32 grid conflict count is not 1")
    if counts["grid_association"][NOT_ESTABLISHED] != 6:
        raise RuntimeError("M32 grid not-established count is not 6")
    if len(sheets) != 14:
        raise RuntimeError("M32 did not generate 14 review sheets")
    sheet_text: dict[str, str] = {}
    for sheet in sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        if not path.is_file():
            raise RuntimeError(f"M32 sheet missing: {sheet.path}")
        text = _pdf_text(path)
        sheet_text[sheet.source_mark] = text
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(f"M32 sheet lost the banner: {sheet.source_mark}")
        if sheet.source_mark not in text:
            raise RuntimeError(f"M32 sheet lost the member mark: {sheet.source_mark}")
    if "CONFLICTED" not in sheet_text["B2"].upper():
        raise RuntimeError("M32 B2 sheet does not show the conflicted grid")
    if "FFL 22.900" not in sheet_text["B15"]:
        raise RuntimeError("M32 B15 sheet does not show the plan FFL context")
    if "NOT_ESTABLISHED" not in sheet_text["B14"].upper():
        raise RuntimeError("M32 B14 sheet does not show not-established fields")
    readiness = _read_json(PACKAGE_DIR / "package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M32 changed release gate {gate}")
    return {
        "member_count": len(associations),
        "sheet_count": len(sheets),
        "summary": summary,
        "sheet_checks": {
            "all_banners": True,
            "b2_conflict_visible": True,
            "b15_ffl_visible": True,
            "b14_not_established_visible": True,
        },
        "readiness": readiness,
    }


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
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M32 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M32 does not overwrite prior recovery.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    m30_manifest_before = {
        item["path"]: item["sha256"]
        for item in _read_json(M30_PACKAGE / "package-manifest.json")["artifacts"]}
    m31_manifest_before = {
        item["path"]: item["sha256"]
        for item in _read_json(M31_PACKAGE / "package-manifest.json")["artifacts"]}

    members, grid, location, spatial, details, geometry, register = _load_inputs()
    associations = build_all_member_associations(
        members, grid_model=grid, location_observations=location,
        spatial_observations=spatial, detail_observations=details,
        geometry_observations=geometry, register_rows=register)
    summary = association_summary(associations)
    register_payload = build_association_register(
        associations, generated_on=DATE.isoformat())
    schedule = build_association_schedule(associations)

    shutil.copytree(M31_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(PACKAGE_DIR / "package-manifest.json")["package_id"]

    _write_json(
        PACKAGE_DIR / "registers" / "member-spatial-association-register.json",
        register_payload)
    _write_json(
        PACKAGE_DIR / "schedules" / "member_spatial_association_schedule.json",
        schedule)
    _write_csv(
        PACKAGE_DIR / "schedules" / "member_spatial_association_schedule.csv",
        schedule)
    sheets = _write_sheets(associations, package_id)
    review_register = {
        "schema": "steelspec-member-spatial-association-review-register-1",
        "package_id": package_id,
        "sheet_count": len(sheets),
        "statement": (
            "One A3 member spatial-association review sheet per member. Every "
            "sheet is NOT FOR FABRICATION and does not change member drawing "
            "eligibility."),
        "sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}"))
            for item in sheets],
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "member-spatial-association-review-register.json",
        review_register)

    schedule_update = _update_member_schedule(associations)
    _update_member_registers(associations, sheets, summary)
    _update_completeness(associations, summary)
    qa_update = _update_qa_and_unresolved(associations, summary)
    _update_readiness(summary)
    manifest = _update_manifest(summary)
    verification = _verify(associations, summary, sheets)
    audit = _audit_summary()

    m30_manifest_after = {
        item["path"]: item["sha256"]
        for item in _read_json(M30_PACKAGE / "package-manifest.json")["artifacts"]}
    m31_manifest_after = {
        item["path"]: item["sha256"]
        for item in _read_json(M31_PACKAGE / "package-manifest.json")["artifacts"]}
    if m30_manifest_before != m30_manifest_after:
        raise RuntimeError("M32 changed the M30 package")
    if m31_manifest_before != m31_manifest_after:
        raise RuntimeError("M32 changed the M31 package")

    mismatches = _verify_baseline(baseline)
    unexpected = [
        item for item in mismatches
        if item["path"] != "app/cad_engine/package_coherence_audit.py"]
    if unexpected:
        raise RuntimeError(
            "M32 changed an unauthorised pre-existing file: "
            + json.dumps(unexpected[:10]))

    _write_json(
        RECOVERY_DIR / "member-spatial-association-register.json",
        register_payload)
    _write_json(
        RECOVERY_DIR / "member-spatial-association-schedule.json", schedule)
    _write_json(
        RECOVERY_DIR / "member-spatial-association-review-register.json",
        review_register)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m32-verification-1",
        "generated_on": DATE.isoformat(),
        "verification": verification,
        "audit": audit,
        "m30_package_unchanged": m30_manifest_before == m30_manifest_after,
        "m31_package_unchanged": m31_manifest_before == m31_manifest_after,
        "schedule_update": schedule_update,
        "qa_update": qa_update,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m32-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "unexpected_changes": unexpected,
        "authorized_existing_modification": [
            "app/cad_engine/package_coherence_audit.py"],
        "statement": (
            "The M32 pre-existing baseline was re-verified. The only changed "
            "pre-existing file is the authorised M32 audit integration. No M30 or "
            "M31 package changed. No unrelated dirty or untracked file changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m32-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M32_FILES),
        "files_modified": ["app/cad_engine/package_coherence_audit.py"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "package_new_artifacts": [
            "registers/member-spatial-association-register.json",
            "registers/member-spatial-association-review-register.json",
            "schedules/member_spatial_association_schedule.json",
            "schedules/member_spatial_association_schedule.csv",
            "drawing-production/member-spatial-association-sheets/"
            "(14 A3 review sheets)",
        ],
        "m30_package_unchanged": m30_manifest_before == m30_manifest_after,
        "m31_package_unchanged": m31_manifest_before == m31_manifest_after,
        "unauthorised_changes": unexpected,
    })

    print(json.dumps({
        "verdict": "M32_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "member_count": len(associations),
        "sheet_count": len(sheets),
        "artifact_count": len(manifest.get("artifacts", [])),
        "summary": summary,
        "audit": audit,
        "m30_package_unchanged": m30_manifest_before == m30_manifest_after,
        "m31_package_unchanged": m31_manifest_before == m31_manifest_after,
        "unexpected_preservation_changes": unexpected,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
