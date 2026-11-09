"""M34 — structural plan OCR and leader/witness binding package integration.

Reads the admitted structural design PDF at 400 DPI, OCRs pages 1-13 with Tesseract, extracts
page-coordinate witness/leader/detail geometry for S101-S103, associates the OCR evidence with
the 14 members, applies the mandatory hard-stop rule, and writes a new M34 package copied from
M33.

The M30, M31, M32 and M33 packages are read only and are never overwritten.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

os.environ.setdefault("SUPABASE_URL", "https://m34-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m34-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.structural_plan_ocr import (  # noqa: E402
    associate_member_evidence,
    build_geometry_register,
    build_member_association_register,
    build_ocr_register,
    classify_ocr_words,
    extract_page_geometry,
    hard_stop_determination,
    ocr_page_image,
    render_page_png,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.cad_engine.field_evidence_status import (  # noqa: E402
    CONFLICTED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
)
from app.drawing_generator.member_structural_ocr_sheet import (  # noqa: E402
    MemberStructuralOCRSheet,
    render_member_structural_ocr_sheet,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
M33_PACKAGE = REPO / "artifacts" / "a006-m33-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m34-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m34-recovery"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
STRUCTURAL_PDF = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m34-production-package/",
    "artifacts/a006-m34-recovery/",
)
_NEW_M34_FILES = {
    "app/cad_engine/structural_plan_ocr.py",
    "app/drawing_generator/member_structural_ocr_sheet.py",
    "tests/test_real_world_m34_structural_plan_ocr.py",
    "tests/test_real_world_m34_package_integration.py",
    "scripts/m34_structural_ocr_witness.py",
}
_PAGE_SIZE_PT = (2384.0, 1684.0)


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
        f"{package_id}|MEMBER_STRUCTURAL_OCR|{member_id}".encode("utf-8")
    ).hexdigest()[:8].upper()
    return f"SS-DWG-MSO-{digest}"


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M34_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m34-pre-existing-dirty-baseline-1",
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


def _page_identities() -> dict[int, dict[str, Any]]:
    rows = _read_json(CAPTURES / "a006-design-source-page-identity.json")
    identities: dict[int, dict[str, Any]] = {}
    for row in rows:
        if row.get("source_id") != "a006-design-structural-38958":
            continue
        page = row.get("page_number")
        if page is None:
            continue
        drawing = row.get("drawing_number")
        revision = row.get("revision")
        identities[int(page)] = {
            "drawing_number": drawing,
            "drawing_title": row.get("drawing_title"),
            "revision": revision,
            "source": {
                "source_id": "a006-design-structural-38958",
                "file_name": STRUCTURAL_PDF.name,
                "role": "DESIGN_STRUCTURAL",
                "drawing_number": drawing,
                "page_number": page,
                "revision": revision,
                "citation": (
                    f"{STRUCTURAL_PDF.name} "
                    f"{drawing or ''} page {page}"
                    + (f" rev {revision}" if revision else "")).strip(),
            },
        }
    return identities


def _ocr_all_pages(work_dir: Path) -> tuple[Any, ...]:
    identities = _page_identities()
    pages: list[Any] = []
    for page_number in range(1, 14):
        identity = identities.get(page_number, {})
        psm_modes = ("4", "11") if page_number >= 3 else ("4",)
        image = render_page_png(
            STRUCTURAL_PDF, page_number, 400, work_dir)
        pages.append(ocr_page_image(
            image, page_number=page_number,
            drawing_number=identity.get("drawing_number"),
            revision=identity.get("revision"),
            source=identity.get("source") or {
                "source_id": "a006-design-structural-38958",
                "file_name": STRUCTURAL_PDF.name,
                "citation": f"{STRUCTURAL_PDF.name} page {page_number}",
                "page_number": page_number},
            page_size_pt=_PAGE_SIZE_PT, psm_modes=psm_modes, dpi=400))
    return tuple(pages)


def _m16_grid_bubbles() -> dict[int, dict[str, Any]]:
    payload = _read_json(
        CAPTURES / "a006-design-m16-spatial-observations.json")
    result: dict[int, dict[str, Any]] = {}
    for item in payload.get("grid_bubbles") or ():
        page = item.get("page_number")
        if page is not None:
            result[int(page)] = dict(item)
    return result


def _extract_geometry(
    work_dir: Path, pages: Sequence[Any],
) -> tuple[Any, ...]:
    words_by_page = {
        page.page_number: page.words for page in pages}
    bubbles = _m16_grid_bubbles()
    all_segments: list[Any] = []
    all_grid_bubbles: list[Any] = []
    all_detail_bubbles: list[Any] = []
    for page_number in (4, 5, 6):
        identity = pages[page_number - 1]
        svg = work_dir / f"page-{page_number:03d}.svg"
        subprocess.run(
            ["pdftocairo", "-svg", "-f", str(page_number),
             "-l", str(page_number), str(STRUCTURAL_PDF), str(svg)],
            capture_output=True, text=True, check=True)
        item = bubbles.get(page_number, {})
        image_size = item.get("image_size") or [2384, 1684]
        scale = (
            _PAGE_SIZE_PT[0] / float(image_size[0]),
            _PAGE_SIZE_PT[1] / float(image_size[1]))
        page_words = words_by_page.get(page_number, ())
        # Corroborate the M16 visual bubble x-position with the OCR grid-label
        # y-position.  Both must agree for a FACT grid bubble; otherwise the
        # bubble remains a candidate.
        positions = []
        for grid, x_px in (item.get("positions_px") or {}).items():
            word = next(
                (candidate for candidate in page_words
                 if candidate.classification == "GRID_LABEL"
                 and candidate.text.upper() == str(grid).upper()), None)
            if word is None:
                continue
            positions.append({
                "grid": grid,
                "x_px": float(x_px) * scale[0],
                "y_px": (word.bbox_pt[1] + word.bbox_pt[3]) / 2,
                "radius": 8,
            })
        segments, grid_bubbles, detail_bubbles = extract_page_geometry(
            svg, page_number=page_number,
            words=page_words,
            source=identity.source,
            grid_bubble_positions=positions,
            grid_bubble_scale=(1.0, 1.0))
        all_segments.extend(segments)
        all_grid_bubbles.extend(grid_bubbles)
        all_detail_bubbles.extend(detail_bubbles)
    return tuple(all_segments), tuple(all_grid_bubbles), tuple(all_detail_bubbles)


def _update_member_schedule(associations: Sequence[Any]) -> None:
    path = PACKAGE_DIR / "schedules" / "member_schedule.json"
    rows = _read_json(path)
    by_id = {item.member_id: item for item in associations}
    for row in rows:
        association = by_id.get(str(row.get("member_id")))
        if association is not None:
            row["m34_structural_ocr"] = association.as_mapping()
    _write_json(path, rows)
    _write_csv(PACKAGE_DIR / "schedules" / "member_schedule.csv", rows)


def _update_member_registers(
    associations: Sequence[Any], summary: Mapping[str, Any],
) -> None:
    by_id = {item.member_id: item for item in associations}
    for relative in (
            "registers/member-evidence-register.json",
            "registers/member-drawing-eligibility.json"):
        path = PACKAGE_DIR / relative
        payload = _read_json(path)
        for record in payload.get("records", []):
            association = by_id.get(str(record.get("member_id")))
            if association is not None:
                record["m34_structural_ocr"] = association.as_mapping()
        payload["m34_structural_ocr"] = {
            "register": (
                "registers/member-structural-ocr-association-register.json"),
            "schedule": (
                "schedules/member_structural_ocr_association_schedule.json"),
            "review_register": (
                "registers/member-structural-ocr-review-register.json"),
            "summary": dict(summary),
            "statement": (
                "M34 structural OCR and geometry evidence. It is retained beside "
                "the M33/M32 statuses and does not promote an unsupported member "
                "value."),
        }
        _write_json(path, payload)


def _update_completeness(
    associations: Sequence[Any], summary: Mapping[str, Any],
) -> None:
    path = PACKAGE_DIR / "registers" / "whole-project-completeness-register.json"
    payload = _read_json(path)
    payload["m34_structural_ocr"] = {
        "schema": "steelspec-m34-structural-ocr-projection-1",
        "member_count": len(associations),
        "summary": dict(summary),
        "members": [item.as_mapping() for item in associations],
        "statement": (
            "M34 projection. The existing completeness fields and counts are "
            "unchanged; this section records the OCR words, geometry candidates "
            "and retained member statuses."),
    }
    _write_json(path, payload)


def _qa_records(
    extraction: Mapping[str, Any], hard_stop: Mapping[str, Any],
) -> list[dict[str, Any]]:
    return [
        {
            "issue_id": "SS-QA-M34-STRUCTURAL-OCR-EXTRACTION-RECORDED",
            "code": "STRUCTURAL_OCR_EXTRACTION_RECORDED",
            "severity": "INFORMATIONAL",
            "category": "STRUCTURAL_OCR",
            "affected_object": "M34",
            "statement": (
                f"M34 OCR processed {extraction['page_count']} structural "
                f"page(s) at 400 DPI and retained {extraction['word_count']} "
                f"word(s) with average confidence "
                f"{extraction['average_confidence']}. Geometry: "
                f"{extraction['segment_count']} segment(s), "
                f"{extraction['witness_candidate_count']} witness/ dimension "
                f"candidate(s), {extraction['unassociated_count']} "
                f"unassociated line(s), {extraction['grid_bubble_count']} grid "
                f"bubble(s), {extraction['detail_bubble_count']} detail "
                f"bubble(s)."),
            "required_resolution": (
                "Retain OCR confidence, alternatives, page coordinates and "
                "geometry statuses. Do not promote OCR confidence into "
                "engineering certainty."),
            "evidence_references": [
                f"{STRUCTURAL_PDF.name} pages 1-13"],
            "impact": "INFORMATIONAL",
            "source_engine": "M34",
            "classification": FACT,
        },
        {
            "issue_id": "SS-QA-M34-MEMBER-SPECIFIC-EVIDENCE-NOT-FOUND",
            "code": "MEMBER_SPECIFIC_OCR_EVIDENCE_NOT_FOUND",
            "severity": "BLOCKING",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M34",
            "statement": hard_stop["statement"],
            "required_resolution": (
                "Preserve the missing member-specific values as NOT_ESTABLISHED. "
                "Do not infer them from proximity, geometry or OCR confidence. "
                "Route the missing design decisions to the responsible engineer."),
            "evidence_references": [
                f"{STRUCTURAL_PDF.name} pages 1-13"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M34",
            "classification": NOT_ESTABLISHED,
        },
        {
            "issue_id": "SS-QA-M34-UNASSOCIATED-LINEWORK-RETAINED",
            "code": "UNASSOCIATED_VECTOR_LINEWORK_RETAINED",
            "severity": "INFORMATIONAL",
            "category": "STRUCTURAL_OCR",
            "affected_object": "M34",
            "statement": (
                f"{extraction['unassociated_count']} stroked structural line(s) "
                "remain unassociated with dimension text or an explicit member "
                "target. They are retained as unassociated page geometry, not "
                "as dimension evidence."),
            "required_resolution": (
                "Do not bind unassociated linework to a member without a printed "
                "dimension/leader relationship."),
            "evidence_references": [
                f"{STRUCTURAL_PDF.name} S101-S103"],
            "impact": "INFORMATIONAL",
            "source_engine": "M34",
            "classification": NOT_ESTABLISHED,
        },
    ]


def _update_qa_and_unresolved(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    existing = {item.get("issue_id") for item in qa.get("records") or ()}
    new_records = [
        dict(item) for item in records if item["issue_id"] not in existing]
    qa["records"] = list(qa.get("records") or ()) + new_records
    qa["counts"] = {
        severity: sum(1 for item in qa["records"]
                      if item.get("severity") == severity)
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
        "qa_issue_count": len(qa["records"]),
        "unresolved_count": len(unresolved["records"]),
        "new_issues": [item["issue_id"] for item in new_records],
    }


def _update_readiness(hard_stop: Mapping[str, Any]) -> None:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    blockers = list(readiness.get("blockers") or ())
    new_blockers = [
        (
            "M34 structural OCR hard stop: the original structural drawings "
            "contain no additional member-specific length, grid, start/end, "
            "elevation or quantity evidence after OCR and geometric association."),
        (
            "M34 member-specific values remain NOT_ESTABLISHED; no inference "
            "from proximity or OCR confidence is permitted."),
    ]
    for blocker in new_blockers:
        if blocker not in blockers:
            blockers.append(blocker)
    readiness["blockers"] = blockers
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        readiness[gate] = False
    _write_json(path, readiness)


def _update_manifest(
    associations: Sequence[Any], extraction: Mapping[str, Any],
    hard_stop: Mapping[str, Any],
) -> dict[str, Any]:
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
    schedule = _read_json(
        PACKAGE_DIR / "schedules" /
        "member_structural_ocr_association_schedule.json")
    qa = _read_json(PACKAGE_DIR / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        payload = _read_json(schedule_path)
        if isinstance(payload, list):
            schedule_records += len(payload)
    counts = manifest.setdefault("counts", {})
    for key, value in extraction.items():
        counts[f"m34_{key}"] = value
    counts["m34_member_association_records"] = len(schedule)
    counts["m34_member_sheets"] = 14
    counts["m34_hard_stop_triggered"] = hard_stop["hard_stop_triggered"]
    counts["m34_new_explicit_member_to_grid_statements"] = hard_stop[
        "new_explicit_member_to_grid_statements"]
    counts["m34_new_member_assigned_dimension_chains"] = hard_stop[
        "new_member_assigned_dimension_chains"]
    counts["m34_new_member_lengths"] = hard_stop["new_member_lengths"]
    counts["m34_new_start_end_positions"] = hard_stop["new_start_end_positions"]
    counts["m34_new_member_elevations"] = hard_stop["new_member_elevations"]
    counts["m34_new_quantities"] = hard_stop["new_quantities"]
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
    manifest["m34_structural_ocr"] = {
        "ocr_register": "registers/structural-ocr-register.json",
        "ocr_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "structural-ocr-register.json"),
        "annotation_register": "registers/structural-ocr-annotations.json",
        "annotation_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "structural-ocr-annotations.json"),
        "geometry_register": "registers/structural-geometry-register.json",
        "geometry_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "structural-geometry-register.json"),
        "member_register": (
            "registers/member-structural-ocr-association-register.json"),
        "member_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "member-structural-ocr-association-register.json"),
        "review_register": (
            "registers/member-structural-ocr-review-register.json"),
        "review_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "member-structural-ocr-review-register.json"),
        "schedule": (
            "schedules/member_structural_ocr_association_schedule.json"),
        "schedule_sha256": _sha256(
            PACKAGE_DIR / "schedules" /
            "member_structural_ocr_association_schedule.json"),
        "extraction": dict(extraction),
        "hard_stop": dict(hard_stop),
        "member_count": len(associations),
        "member_sheet_count": 14,
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M34 structural OCR and leader/witness binding. Evidence only; OCR "
            "confidence is not engineering certainty and no missing member "
            "value was inferred."),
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
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M34 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M34 does not overwrite prior recovery.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in (
            ("M30", M30_PACKAGE), ("M31", M31_PACKAGE),
            ("M32", M32_PACKAGE), ("M33", M33_PACKAGE))}

    with tempfile.TemporaryDirectory(prefix="m34-ocr-") as tmp:
        work_dir = Path(tmp)
        pages = _ocr_all_pages(work_dir)
        all_words: list[Any] = []
        all_annotations: list[Any] = []
        all_pairs: list[Any] = []
        classified_pages: list[Any] = []
        marks = {
            row.get("source_mark")
            for row in _read_json(
                M33_PACKAGE / "schedules" / "member_schedule.json")}
        for page in pages:
            words, annotations, pairs = classify_ocr_words(
                page.words, member_marks=marks,
                grid_labels=list("ABCDEFGHJK"))
            classified_pages.append(dataclasses.replace(page, words=words))
            all_words.extend(words)
            all_annotations.extend(annotations)
            all_pairs.extend(pairs)
        segments, grid_bubbles, detail_bubbles = _extract_geometry(
            work_dir, classified_pages)

    m33_register = _read_json(
        M33_PACKAGE / "registers" /
        "member-annotation-association-register.json")
    associations = tuple(
        associate_member_evidence(
            member, words=tuple(all_words),
            annotations=tuple(all_annotations), segments=segments,
            grid_bubbles=grid_bubbles, section_pairs=tuple(all_pairs),
            chains=())
        for member in m33_register["members"])
    hard_stop = hard_stop_determination(associations)

    witness_candidates = sum(
        1 for item in segments if item.kind == "DIMENSION_LINE_CANDIDATE")
    unassociated = sum(
        1 for item in segments if item.kind == "UNASSOCIATED_LINEWORK")
    leader_candidates = sum(
        1 for item in segments if item.kind == "LEADER_CANDIDATE")
    extraction = {
        "page_count": len(pages),
        "word_count": len(all_words),
        "average_confidence": round(
            sum(item.confidence for item in all_words) / len(all_words), 2
        ) if all_words else 0.0,
        "segment_count": len(segments),
        "witness_candidate_count": witness_candidates,
        "unassociated_count": unassociated,
        "leader_candidate_count": leader_candidates,
        "grid_bubble_count": len(grid_bubbles),
        "detail_bubble_count": len(detail_bubbles),
        "member_section_pair_count": len(all_pairs),
    }
    summary = {
        "member_count": len(associations),
        "hard_stop": dict(hard_stop),
        "new_evidence_counts": {
            "explicit_member_to_grid": hard_stop[
                "new_explicit_member_to_grid_statements"],
            "member_assigned_dimension_chains": hard_stop[
                "new_member_assigned_dimension_chains"],
            "member_lengths": hard_stop["new_member_lengths"],
            "start_end_positions": hard_stop["new_start_end_positions"],
            "member_elevations": hard_stop["new_member_elevations"],
            "quantities": hard_stop["new_quantities"],
        },
    }

    shutil.copytree(M33_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(PACKAGE_DIR / "package-manifest.json")["package_id"]

    ocr_register = build_ocr_register(
        classified_pages, generated_on=DATE.isoformat())
    _write_json(
        PACKAGE_DIR / "registers" / "structural-ocr-register.json",
        ocr_register)
    _write_json(
        PACKAGE_DIR / "registers" / "structural-ocr-annotations.json", {
            "schema": "steelspec-structural-ocr-annotations-1",
            "generated_on": DATE.isoformat(),
            "annotation_count": len(all_annotations),
            "section_pair_count": len(all_pairs),
            "annotations": [item.as_mapping() for item in all_annotations],
            "section_pairs": [dict(item) for item in all_pairs],
            "statement": (
                "OCR annotations and member/section pairs. OCR confidence and "
                "alternatives are retained; no association is promoted by "
                "proximity."),
        })
    geometry_register = build_geometry_register(
        segments, grid_bubbles, detail_bubbles,
        generated_on=DATE.isoformat())
    _write_json(
        PACKAGE_DIR / "registers" / "structural-geometry-register.json",
        geometry_register)
    association_register = build_member_association_register(
        associations, generated_on=DATE.isoformat())
    _write_json(
        PACKAGE_DIR / "registers" /
        "member-structural-ocr-association-register.json",
        association_register)
    schedule_rows = [item.as_mapping() for item in associations]
    _write_json(
        PACKAGE_DIR / "schedules" /
        "member_structural_ocr_association_schedule.json", schedule_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" /
        "member_structural_ocr_association_schedule.csv", schedule_rows)

    sheets: list[MemberStructuralOCRSheet] = []
    sheet_dir = (
        PACKAGE_DIR / "drawing-production" /
        "member-structural-ocr-sheets")
    sheet_dir.mkdir(parents=True, exist_ok=True)
    for association in associations:
        drawing_number = _drawing_number(package_id, association.member_id)
        path = sheet_dir / f"{drawing_number}-member-structural-ocr.pdf"
        render_member_structural_ocr_sheet(
            association.as_mapping(), extraction, hard_stop, path,
            package_id=package_id, project_id=PROJECT, issue_date=DATE,
            drawing_number=drawing_number)
        sheets.append(MemberStructuralOCRSheet(
            drawing_id=drawing_number, drawing_number=drawing_number,
            member_id=association.member_id,
            source_mark=association.source_mark,
            path=str(path.relative_to(PACKAGE_DIR / "drawing-production")),
            sha256=_sha256(path), byte_size=path.stat().st_size,
            ocr_label_count=len(association.ocr_label_words),
            section_pair_count=len(association.section_pairs),
            detail_word_count=len(association.detail_words),
            level_word_count=len(association.level_words),
            dimension_word_count=len(association.dimension_words),
            leader_candidate_count=len(association.leader_candidates),
            explicit_m2g_count=association.explicit_m2g_count,
            member_chain_count=association.member_chain_count,
            length_status=str(association.retained_statuses["length_status"]),
            grid_status=str(
                association.retained_statuses["grid_association_status"]),
            fabrication_orientation_status=str(
                association.retained_statuses[
                    "fabrication_orientation_status"]),
            quantity_status=str(
                association.retained_statuses["quantity_status"]),
            unresolved_fields=association.unresolved_fields))
    review_register = {
        "schema": "steelspec-member-structural-ocr-review-register-1",
        "package_id": package_id,
        "sheet_count": len(sheets),
        "statement": (
            "One A3 member structural OCR/geometry review sheet per member. "
            "Every sheet is NOT FOR FABRICATION and does not change member "
            "drawing eligibility."),
        "sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}")) for item in sheets],
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "member-structural-ocr-review-register.json", review_register)

    _update_member_schedule(associations)
    _update_member_registers(associations, summary)
    _update_completeness(associations, summary)
    qa_records = _qa_records(extraction, hard_stop)
    qa_update = _update_qa_and_unresolved(qa_records)
    _update_readiness(hard_stop)
    manifest = _update_manifest(associations, extraction, hard_stop)
    audit = _audit_summary()

    if len(associations) != 14:
        raise RuntimeError("M34 did not evaluate all 14 members")
    if not hard_stop["hard_stop_triggered"]:
        raise RuntimeError(
            "M34 found new member-specific evidence; review before promotion")
    if len(sheets) != 14:
        raise RuntimeError("M34 did not generate 14 review sheets")
    for association in associations:
        retained = association.retained_statuses
        for key in (
                "length_status", "start_position_status",
                "end_position_status", "fabrication_orientation_status",
                "quantity_status"):
            if retained.get(key) != NOT_ESTABLISHED:
                raise RuntimeError(
                    f"M34 changed {association.source_mark}.{key} unexpectedly")
    for sheet in sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        if not path.is_file():
            raise RuntimeError(f"M34 sheet missing: {sheet.path}")
        text = _pdf_text(path)
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(f"M34 sheet lost the banner: {sheet.source_mark}")
        if sheet.source_mark not in text:
            raise RuntimeError(f"M34 sheet lost the member mark: {sheet.source_mark}")
    readiness = _read_json(PACKAGE_DIR / "package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M34 changed release gate {gate}")

    for name, root in (
            ("M30", M30_PACKAGE), ("M31", M31_PACKAGE),
            ("M32", M32_PACKAGE), ("M33", M33_PACKAGE)):
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M34 changed the {name} package")

    mismatches = _verify_baseline(baseline)
    authorized_existing = {
        "app/cad_engine/package_coherence_audit.py",
        "app/cad_engine/design_annotation_extraction.py",
    }
    unauthorized = [
        item for item in mismatches
        if item["path"] not in authorized_existing]
    if unauthorized:
        raise RuntimeError(
            "M34 changed an unauthorised pre-existing file: "
            + json.dumps(unauthorized[:10]))

    _write_json(
        RECOVERY_DIR / "structural-ocr-register.json", ocr_register)
    _write_json(
        RECOVERY_DIR / "structural-geometry-register.json", geometry_register)
    _write_json(
        RECOVERY_DIR / "member-structural-ocr-association-register.json",
        association_register)
    _write_json(
        RECOVERY_DIR / "member-structural-ocr-review-register.json",
        review_register)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m34-verification-1",
        "generated_on": DATE.isoformat(),
        "extraction": extraction,
        "hard_stop": hard_stop,
        "summary": summary,
        "sheet_count": len(sheets),
        "readiness": readiness,
        "audit": audit,
        "qa_update": qa_update,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m34-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "unexpected_changes": unauthorized,
        "authorized_existing_modification": sorted(authorized_existing),
        "statement": (
            "The M34 pre-existing baseline was re-verified. The only changed "
            "pre-existing files are the authorised M34 audit schedule integration "
            "and the FFL/RL level-pairing fix. No M30, M31, M32 or M33 package "
            "changed. No unrelated dirty or untracked file changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m34-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M34_FILES),
        "files_modified": sorted(authorized_existing),
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "package_new_artifacts": [
            "registers/structural-ocr-register.json",
            "registers/structural-ocr-annotations.json",
            "registers/structural-geometry-register.json",
            "registers/member-structural-ocr-association-register.json",
            "registers/member-structural-ocr-review-register.json",
            "schedules/member_structural_ocr_association_schedule.json",
            "schedules/member_structural_ocr_association_schedule.csv",
            "drawing-production/member-structural-ocr-sheets/"
            "(14 A3 review sheets)",
        ],
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "m33_package_unchanged": True,
        "unauthorised_changes": unauthorized,
    })

    print(json.dumps({
        "verdict": "M34_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "member_count": len(associations),
        "sheet_count": len(sheets),
        "artifact_count": len(manifest.get("artifacts", [])),
        "extraction": extraction,
        "hard_stop": hard_stop,
        "summary": summary,
        "audit": audit,
        "m30_m31_m32_m33_unchanged": True,
        "unexpected_preservation_changes": unauthorized,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
