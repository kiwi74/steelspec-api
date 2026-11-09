"""M33 — design annotation and dimension-witness extraction package integration.

Reads the admitted original design PDFs and the existing OCR/visual evidence, reconstructs the
A1 C-K chain from text and vector witness lines, adapts the structural OCR observations, builds
the 14 member annotation/witness associations, and integrates the results into a new M33
package copied from M32.

The M30, M31 and M32 packages are read only and are never overwritten.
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
from collections.abc import Sequence
from pathlib import Path
from typing import Any

os.environ.setdefault("SUPABASE_URL", "https://m33-local.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m33-local-placeholder-not-a-credential")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.design_annotation_extraction import (  # noqa: E402
    AnnotationConflict,
    adapt_structured_observations,
    build_annotation_register,
    build_chain_register,
    build_conflict_register,
    build_member_annotation_association,
    build_witness_register,
    classify_text_annotations,
    detect_member_to_grid_statements,
    extract_pdf_text_words,
    extract_svg_witness_lines,
    reconcile_annotations,
    reconstruct_grid_chain,
)
from app.cad_engine.member_spatial_association import (  # noqa: E402
    association_summary,
    build_all_member_associations,
)
from app.cad_engine.package_coherence_audit import audit_package  # noqa: E402
from app.cad_engine.field_evidence_status import (  # noqa: E402
    CONFLICTED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.drawing_generator.member_annotation_witness_sheet import (  # noqa: E402
    MemberAnnotationWitnessSheet,
    render_member_annotation_witness_sheet,
)

M30_PACKAGE = REPO / "artifacts" / "a006-m30-production-package"
M31_PACKAGE = REPO / "artifacts" / "a006-m31-production-package"
M32_PACKAGE = REPO / "artifacts" / "a006-m32-production-package"
PACKAGE_DIR = REPO / "artifacts" / "a006-m33-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m33-recovery"
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
A1_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A1sheets_160318.pdf")
A3_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A3sheets_160318.pdf")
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
    "artifacts/a006-m33-production-package/",
    "artifacts/a006-m33-recovery/",
)
_NEW_M33_FILES = {
    "app/cad_engine/design_annotation_extraction.py",
    "app/drawing_generator/member_annotation_witness_sheet.py",
    "tests/test_real_world_m33_design_annotation_witness.py",
    "tests/test_real_world_m33_package_integration.py",
    "scripts/m33_design_annotation_witness.py",
}
_SECTION_TOKEN = re.compile(
    r"\b\d{2,4}\s+(?:SHS|RHS|RHJ|PFC|UB|UC)\b", re.IGNORECASE)
_A1_SOURCE = {
    "source_id": "a006-design-architectural-a1-160318",
    "file_name": A1_PDF.name,
    "role": "DESIGN_ARCHITECTURAL",
    "drawing_number": "C-02.03",
    "page_number": 8,
    "revision": "C",
    "citation": f"{A1_PDF.name} C-02.03 page 8 rev C",
}
_STRUCTURAL_SOURCE = {
    "source_id": "a006-design-structural-38958",
    "file_name": STRUCTURAL_PDF.name,
    "role": "DESIGN_STRUCTURAL",
    "drawing_number": "S101",
    "page_number": 4,
    "revision": "F",
    "citation": f"{STRUCTURAL_PDF.name} S101 page 4 rev F",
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
        f"{package_id}|MEMBER_ANNOTATION_WITNESS|{member_id}".encode("utf-8")
    ).hexdigest()[:8].upper()
    return f"SS-DWG-MAW-{digest}"


def _baseline_payload() -> dict[str, Any]:
    files: dict[str, str] = {}
    for path in sorted(REPO.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(REPO))
        if relative in _NEW_M33_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m33-pre-existing-dirty-baseline-1",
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


def _load_members_and_grid() -> tuple[Any, Any, Any]:
    members = _read_json(M32_PACKAGE / "schedules" / "member_schedule.json")
    grid = _read_json(
        M32_PACKAGE / "registers" / "grid-coordinate-register.json")
    register = _read_json(
        CAPTURES / "a006-design-member-register.json")["register"]["rows"]
    return members, grid, register


def _extract_a1() -> tuple[Any, Any, Any, dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="m33-a1-") as tmp:
        svg = Path(tmp) / "a1p8.svg"
        subprocess.run(
            ["pdftocairo", "-svg", "-f", "8", "-l", "8",
             str(A1_PDF), str(svg)],
            capture_output=True, text=True, check=True)
        words = extract_pdf_text_words(A1_PDF, 8)
        witnesses = extract_svg_witness_lines(svg, source=_A1_SOURCE)
    members, grid, register = _load_members_and_grid()
    marks = {row.get("source_mark") for row in members}
    annotations = classify_text_annotations(
        words, member_marks=marks, grid_labels=list("ABCDEFGHJK"),
        source=_A1_SOURCE, page_number=8)
    chain = reconstruct_grid_chain(
        annotations, witnesses, axis="GRID_C_TO_K",
        expected_grids=list("CDEFGHJK"), grid_model=grid,
        source=_A1_SOURCE)
    return annotations, witnesses, chain, {
        "word_count": len(words),
        "annotation_count": len(annotations),
        "witness_count": len(witnesses),
        "chain_complete": bool(chain and chain.complete),
        "chain_total_mm": chain.total_mm if chain else None,
    }


def _extract_structural() -> tuple[Any, Any, dict[str, Any]]:
    words = extract_pdf_text_words(STRUCTURAL_PDF, 4)
    with tempfile.TemporaryDirectory(prefix="m33-s101-") as tmp:
        svg = Path(tmp) / "s101p4.svg"
        subprocess.run(
            ["pdftocairo", "-svg", "-f", "4", "-l", "4",
             str(STRUCTURAL_PDF), str(svg)],
            capture_output=True, text=True, check=True)
        raw = extract_svg_witness_lines(svg, source=_STRUCTURAL_SOURCE)
    witnesses = tuple(
        dataclasses.replace(
            item, classification=INFERENCE,
            note=(
                "Unassociated structural vector linework; the structural PDF "
                "has no text layer, so no dimension text is bound to this line."))
        for item in raw)
    return words, witnesses, {
        "text_layer_word_count": len(words),
        "vector_linework_count": len(witnesses),
        "text_layer_available": bool(words),
    }


def _search_a3() -> dict[str, Any]:
    result = subprocess.run(
        ["pdftotext", "-layout", str(A3_PDF), "-"],
        capture_output=True, text=True, check=True)
    pages = result.stdout.split("\f")
    matches = [
        index + 1 for index, page in enumerate(pages)
        if "5,950" in page and "4,000" in page and "2,050" in page]
    return {
        "page_count": len(pages),
        "matching_chain_pages": matches,
        "corroborating_chain_found": bool(matches),
    }


def _structured_inputs() -> tuple[Any, ...]:
    spatial = _read_json(
        CAPTURES / "a006-design-m16-spatial-observations.json")["observations"]
    location = _read_json(
        CAPTURES / "a006-design-member-location-evidence.json")["observations"]
    detail = _read_json(
        CAPTURES / "a006-design-member-detail-associations.json")["observations"]
    geometry = _read_json(
        CAPTURES / "a006-design-member-geometry-evidence.json")["observations"]
    register = _read_json(
        CAPTURES / "a006-design-member-register.json")["register"]["rows"]
    return spatial, location, detail, geometry, register


def _structured_conflicts(
    location: Sequence[dict[str, Any]],
    detail: Sequence[dict[str, Any]],
    register: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any]] = set()
    for item in location:
        if item.get("status") != "CONFLICTED":
            continue
        key = (item.get("mark"), item.get("related_mark"))
        if key in seen:
            continue
        seen.add(key)
        conflicts.append({
            "conflict_id": f"M33-LOCATION-{item.get('evidence_id')}",
            "mark": item.get("mark"),
            "field": "MEMBER_TO_MEMBER",
            "values": [
                item.get("related_mark") or item.get("related_label") or
                "UNLABELLED"],
            "sources": [item.get("source")],
            "statement": (
                item.get("evidence_text") or item.get("note") or
                "Conflicting member association retained."),
        })
    b14_details = sorted({
        item.get("detail_reference") for item in detail
        if item.get("mark") == "B14" and item.get("status") == "AMBIGUOUS"
        and item.get("detail_reference")})
    if len(b14_details) > 1:
        conflicts.append({
            "conflict_id": "M33-B14-DETAIL-AMBIGUOUS",
            "mark": "B14",
            "field": "DETAIL_REFERENCE",
            "values": b14_details,
            "sources": [
                item.get("source") for item in detail
                if item.get("mark") == "B14"
                and item.get("status") == "AMBIGUOUS"],
            "statement": (
                "Two plan callouts at B14 are ambiguous; neither detail is "
                "promoted to a confirmed member detail."),
            "classification": UNRESOLVED,
        })
    b17 = next((row for row in register if row.get("mark") == "B17"), None)
    b17_sections = b17.get("sections") or () if b17 else ()
    b17_text = " ".join(
        str(item.get("evidence_text") or "") for item in detail
        if item.get("mark") == "B17")
    match = _SECTION_TOKEN.search(b17_text)
    if b17_sections and match:
        detail_section = match.group(0)
        if detail_section.replace(" ", "").upper() != str(
                b17_sections[0]).replace(" ", "").upper():
            conflicts.append({
                "conflict_id": "M33-B17-SECTION",
                "mark": "B17",
                "field": "SECTION",
                "values": [str(b17_sections[0]), detail_section],
                "sources": [
                    item.get("source") for item in detail
                    if item.get("mark") == "B17"],
                "statement": (
                    f"The member register prints {b17_sections[0]}; detail 38 "
                    f"prints {detail_section}; the full member section "
                    "designation is conflicted."),
            })
    return conflicts


def _member_summary(association: dict[str, Any]) -> dict[str, Any]:
    m33 = association.get("m33") or {}
    return {
        "annotation_count": m33.get("annotation_count"),
        "explicit_member_to_grid_statement_count": len(
            m33.get("explicit_member_to_grid_statements") or ()),
        "member_assigned_dimension_chain_count": len(
            m33.get("member_assigned_dimension_chains") or ()),
        "conflict_count": len(m33.get("conflicts") or ()),
        "length_status": m33.get("length_status"),
        "length_mm": m33.get("length_mm"),
        "grid_association_status": m33.get("grid_association_status"),
        "grid_reference": m33.get("grid_reference"),
        "start_position_status": m33.get("start_position_status"),
        "end_position_status": m33.get("end_position_status"),
        "floor_level_context_status": m33.get("floor_level_context_status"),
        "floor_level_context": m33.get("floor_level_context"),
        "member_top_level_status": m33.get("member_top_level_status"),
        "member_bottom_level_status": m33.get("member_bottom_level_status"),
        "member_centreline_elevation_status": m33.get(
            "member_centreline_elevation_status"),
        "graphical_direction_status": m33.get("graphical_direction_status"),
        "fabrication_orientation_status": m33.get(
            "fabrication_orientation_status"),
        "quantity_status": m33.get("quantity_status"),
        "detail_reference_status": m33.get("detail_reference_status"),
        "detail_reference": m33.get("detail_reference"),
        "unresolved_fields": list(m33.get("unresolved_fields") or ()),
    }


def _write_sheets(
    associations: list[dict[str, Any]], chain_summary: dict[str, Any],
    package_id: str,
) -> tuple[MemberAnnotationWitnessSheet, ...]:
    root = PACKAGE_DIR / "drawing-production" / "member-annotation-witness-sheets"
    root.mkdir(parents=True, exist_ok=True)
    sheets: list[MemberAnnotationWitnessSheet] = []
    for association in associations:
        m33 = association.get("m33") or {}
        drawing_number = _drawing_number(package_id, association["member_id"])
        path = root / f"{drawing_number}-member-annotation-witness.pdf"
        render_member_annotation_witness_sheet(
            association,
            list(m33.get("annotations") or ()),
            list(m33.get("conflicts") or ()),
            chain_summary, path, package_id=package_id, project_id=PROJECT,
            issue_date=DATE, drawing_number=drawing_number)
        sheets.append(MemberAnnotationWitnessSheet(
            drawing_id=drawing_number,
            drawing_number=drawing_number,
            member_id=str(association["member_id"]),
            source_mark=str(association["source_mark"]),
            path=str(path.relative_to(PACKAGE_DIR / "drawing-production")),
            sha256=_sha256(path),
            byte_size=path.stat().st_size,
            annotation_count=len(m33.get("annotations") or ()),
            conflict_count=len(m33.get("conflicts") or ()),
            explicit_grid_statement_count=len(
                m33.get("explicit_member_to_grid_statements") or ()),
            member_assigned_chain_count=len(
                m33.get("member_assigned_dimension_chains") or ()),
            length_status=str(m33.get("length_status")),
            grid_status=str(m33.get("grid_association_status")),
            fabrication_orientation_status=str(
                m33.get("fabrication_orientation_status")),
            quantity_status=str(m33.get("quantity_status")),
            unresolved_fields=tuple(m33.get("unresolved_fields") or ()),
        ))
    return tuple(sheets)


def _update_member_schedule(associations: list[dict[str, Any]]) -> None:
    path = PACKAGE_DIR / "schedules" / "member_schedule.json"
    rows = _read_json(path)
    by_id = {item["member_id"]: item for item in associations}
    for row in rows:
        association = by_id.get(str(row.get("member_id")))
        if association is not None:
            row["m33_annotation_witness"] = _member_summary(association)
    _write_json(path, rows)
    _write_csv(PACKAGE_DIR / "schedules" / "member_schedule.csv", rows)


def _update_member_registers(
    associations: list[dict[str, Any]], summary: dict[str, Any],
) -> None:
    by_id = {item["member_id"]: item for item in associations}
    for relative in (
            "registers/member-evidence-register.json",
            "registers/member-drawing-eligibility.json"):
        path = PACKAGE_DIR / relative
        payload = _read_json(path)
        for record in payload.get("records", []):
            association = by_id.get(str(record.get("member_id")))
            if association is not None:
                record["m33_annotation_witness"] = _member_summary(association)
        payload["m33_design_annotation_witness"] = {
            "register": "registers/member-annotation-association-register.json",
            "schedule": "schedules/member_annotation_association_schedule.json",
            "review_register": (
                "registers/member-annotation-witness-review-register.json"),
            "summary": summary,
            "statement": (
                "M33 design annotation and dimension-witness evidence. It is "
                "retained beside the M32 geometry statuses and does not promote "
                "an unsupported member value."),
        }
        _write_json(path, payload)


def _update_completeness(
    associations: list[dict[str, Any]], summary: dict[str, Any],
) -> None:
    path = PACKAGE_DIR / "registers" / "whole-project-completeness-register.json"
    payload = _read_json(path)
    payload["m33_design_annotation_witness"] = {
        "schema": "steelspec-m33-design-annotation-witness-projection-1",
        "member_count": len(associations),
        "summary": summary,
        "members": associations,
        "statement": (
            "M33 projection. The existing M22 completeness fields and counts are "
            "unchanged; this section records the extracted annotations, witness "
            "evidence, conflicts and retained M32 statuses."),
    }
    _write_json(path, payload)


def _m33_qa_records(
    associations: list[dict[str, Any]], chain: Any, conflicts: list[Any],
    extraction: dict[str, Any],
) -> list[dict[str, Any]]:
    marks = [item["source_mark"] for item in associations]
    statements = [
        item for association in associations
        for item in (association.get("m33") or {}).get(
            "explicit_member_to_grid_statements") or ()]
    member_chains = [
        item for association in associations
        for item in (association.get("m33") or {}).get(
            "member_assigned_dimension_chains") or ()]
    return [
        {
            "issue_id": "SS-QA-M33-DESIGN-ANNOTATION-EXTRACTION-RECORDED",
            "code": "DESIGN_ANNOTATION_EXTRACTION_RECORDED",
            "severity": "INFORMATIONAL",
            "category": "DESIGN_ANNOTATION",
            "affected_object": "M33",
            "statement": (
                f"M33 extracted {extraction['a1_annotation_count']} A1 text "
                f"annotation(s), {extraction['a1_witness_count']} A1 witness "
                f"line(s), {extraction['structured_annotation_count']} "
                f"structured OCR/visual annotation(s), and "
                f"{extraction['structural_vector_count']} structural vector "
                f"line(s). The C-K chain was "
                f"{'reconstructed' if extraction['chain_complete'] else 'not reconstructed'} "
                f"({extraction['chain_total_mm']} mm, "
                f"{extraction['chain_segment_count']} segments). The structural "
                f"PDF text layer is "
                f"{'available' if extraction['structural_text_layer'] else 'absent'}."),
            "required_resolution": (
                "Retain the extraction methods, sources, confidence and statuses. "
                "Do not promote a graphical/proximity reading to a member fact."),
            "evidence_references": [
                _A1_SOURCE["citation"], _STRUCTURAL_SOURCE["citation"]],
            "impact": "INFORMATIONAL",
            "source_engine": "M33",
            "classification": FACT,
        },
        {
            "issue_id": "SS-QA-M33-MEMBER-TO-GRID-STATEMENT-NOT-FOUND",
            "code": "MEMBER_TO_GRID_STATEMENT_NOT_FOUND",
            "severity": "BLOCKING",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M33",
            "statement": (
                f"0 explicit member-to-grid statement(s) were found for "
                f"{len(marks)} member(s): {', '.join(marks)}. The A1 text layer, "
                "the structural OCR/visual evidence and the structural vector "
                "linework do not name a member's grid intersections."),
            "required_resolution": (
                "Provide an explicit printed member-to-grid statement or a written "
                "engineer decision; do not infer a grid from proximity or drawing "
                "presentation."),
            "evidence_references": [_A1_SOURCE["citation"],
                                    _STRUCTURAL_SOURCE["citation"]],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M33",
            "classification": NOT_ESTABLISHED,
        },
        {
            "issue_id": "SS-QA-M33-MEMBER-DIMENSION-WITNESS-NOT-FOUND",
            "code": "MEMBER_DIMENSION_WITNESS_NOT_FOUND",
            "severity": "BLOCKING",
            "category": "MEMBER_GEOMETRY",
            "affected_object": "M33",
            "statement": (
                f"0 member-assigned dimension chain(s) were found. "
                f"{'One' if chain else 'No'} plan-level C-K grid chain was "
                f"reconstructed from the A1 text and witness lines; it is grid "
                "arithmetic, not a member length, and is not assigned to any "
                "member."),
            "required_resolution": (
                "Provide a printed member length or a complete member-assigned "
                "dimension chain with explicit member witnesses."),
            "evidence_references": [_A1_SOURCE["citation"],
                                    _STRUCTURAL_SOURCE["citation"]],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M33",
            "classification": NOT_ESTABLISHED,
        },
        {
            "issue_id": "SS-QA-M33-CROSS-DRAWING-CONFLICT-VISIBLE",
            "code": "CROSS_DRAWING_CONFLICT_VISIBLE",
            "severity": "BLOCKING",
            "category": "EVIDENCE_CONFLICT",
            "affected_object": "M33",
            "statement": (
                f"{len(conflicts)} cross-drawing/annotation conflict(s) remain "
                "visible and unresolved. No competing value is chosen."),
            "required_resolution": (
                "Retain every competing value and its source; obtain a written "
                "engineering or design-team resolution before promotion."),
            "evidence_references": sorted({
                str(source.get("citation")) for conflict in conflicts
                for value in (conflict.get("values") or ())
                for source in (value.get("sources") or ())
                if isinstance(source, dict) and source.get("citation")}),
            "impact": "BLOCKS_FABRICATION_READINESS",
            "source_engine": "M33",
            "classification": CONFLICTED if conflicts else FACT,
        },
    ]


def _update_qa_and_unresolved(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    existing = {item.get("issue_id") for item in qa.get("records") or ()}
    new_records = [
        item for item in records if item["issue_id"] not in existing]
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


def _update_readiness(
    chain: Any, conflicts: int,
) -> None:
    path = PACKAGE_DIR / "package-readiness.json"
    readiness = _read_json(path)
    blockers = list(readiness.get("blockers") or ())
    new_blockers = [
        (
            "M33 design annotation and dimension-witness extraction: 0 of 14 "
            "members have an explicit member-to-grid statement or a "
            "member-assigned dimension chain."),
        (
            f"M33 cross-drawing/annotation conflicts remain visible: {conflicts}."),
    ]
    if chain is not None:
        new_blockers.append(
            "M33 plan-level C-K chain reconstructed as grid arithmetic only "
            f"({chain.total_mm:g} mm); it is not a member length.")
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
    associations: list[dict[str, Any]], chain: Any, conflicts: int,
    extraction: dict[str, Any],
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
        "member_annotation_association_schedule.json")
    qa = _read_json(PACKAGE_DIR / "registers" / "project-qa-register.json")
    unresolved = _read_json(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    schedule_records = 0
    for schedule_path in sorted((PACKAGE_DIR / "schedules").glob("*.json")):
        payload = _read_json(schedule_path)
        if isinstance(payload, list):
            schedule_records += len(payload)
    counts = manifest.setdefault("counts", {})
    counts["m33_annotation_association_records"] = len(schedule)
    counts["m33_annotation_witness_sheets"] = 14
    counts["m33_explicit_member_to_grid_statements"] = 0
    counts["m33_member_assigned_dimension_chains"] = 0
    counts["m33_cross_drawing_conflicts"] = conflicts
    counts["m33_a1_chain_complete"] = bool(chain and chain.complete)
    counts["m33_a1_chain_total_mm"] = chain.total_mm if chain else None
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
    manifest["m33_design_annotation_witness"] = {
        "annotation_register": "registers/design-annotation-register.json",
        "annotation_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "design-annotation-register.json"),
        "witness_register": "registers/dimension-witness-register.json",
        "witness_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "dimension-witness-register.json"),
        "chain_register": "registers/dimension-chain-register.json",
        "chain_register_sha256": _sha256(
            PACKAGE_DIR / "registers" / "dimension-chain-register.json"),
        "conflict_register": (
            "registers/cross-drawing-reconciliation-register.json"),
        "conflict_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "cross-drawing-reconciliation-register.json"),
        "member_register": (
            "registers/member-annotation-association-register.json"),
        "member_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "member-annotation-association-register.json"),
        "review_register": (
            "registers/member-annotation-witness-review-register.json"),
        "review_register_sha256": _sha256(
            PACKAGE_DIR / "registers" /
            "member-annotation-witness-review-register.json"),
        "schedule": "schedules/member_annotation_association_schedule.json",
        "schedule_sha256": _sha256(
            PACKAGE_DIR / "schedules" /
            "member_annotation_association_schedule.json"),
        "extraction": extraction,
        "member_count": len(associations),
        "member_sheet_count": 14,
        "chain_complete": bool(chain and chain.complete),
        "chain_total_mm": chain.total_mm if chain else None,
        "conflict_count": conflicts,
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "M33 design annotation and dimension-witness extraction. Evidence "
            "only; no member length, position, elevation, orientation or quantity "
            "was invented, and no release gate changed."),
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
                f"{PACKAGE_DIR} already exists; M33 does not overwrite a prior package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M33 does not overwrite prior recovery.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in (("M30", M30_PACKAGE), ("M31", M31_PACKAGE),
                           ("M32", M32_PACKAGE))}

    a1_annotations, a1_witnesses, chain, a1_extraction = _extract_a1()
    a3_search = _search_a3()
    structural_words, structural_witnesses, structural_extraction = (
        _extract_structural())
    spatial, location, detail, geometry, register = _structured_inputs()
    structured_annotations = adapt_structured_observations(
        spatial_observations=spatial, location_observations=location,
        detail_observations=detail, geometry_observations=geometry,
        member_register_rows=register)
    all_annotations = tuple(a1_annotations) + tuple(structured_annotations)
    structured_conflict_inputs = _structured_conflicts(
        location, detail, register)
    conflicts = reconcile_annotations(
        all_annotations, structured_conflicts=structured_conflict_inputs)
    members, grid, _ = _load_members_and_grid()
    marks = {row.get("source_mark") for row in members}
    statements = detect_member_to_grid_statements(
        all_annotations, member_marks=marks, grid_labels=list("ABCDEFGHJK"))
    chains = tuple([chain] if chain else ())

    m32_associations = build_all_member_associations(
        members, grid_model=grid, location_observations=location,
        spatial_observations=spatial, detail_observations=detail,
        geometry_observations=geometry, register_rows=register)
    association_mappings: list[dict[str, Any]] = []
    for association in m32_associations:
        association_mappings.append(build_member_annotation_association(
            association, annotations=all_annotations,
            statements=statements, chains=chains, conflicts=conflicts))

    chain_summary = {
        "chain_id": chain.chain_id if chain else None,
        "grid_count": len(chain.grid_labels) if chain else 0,
        "segment_count": len(chain.segments) if chain else 0,
        "total_mm": chain.total_mm if chain else None,
        "complete": bool(chain and chain.complete),
        "member_assigned": bool(chain and chain.member_mark),
        "limitation": chain.limitation if chain else None,
    }
    extraction = {
        "a1_word_count": a1_extraction["word_count"],
        "a1_annotation_count": a1_extraction["annotation_count"],
        "a1_witness_count": a1_extraction["witness_count"],
        "a3_search": a3_search,
        "structural_text_layer_word_count": structural_extraction[
            "text_layer_word_count"],
        "structural_text_layer": structural_extraction["text_layer_available"],
        "structural_vector_count": structural_extraction[
            "vector_linework_count"],
        "structured_annotation_count": len(structured_annotations),
        "chain_complete": a1_extraction["chain_complete"],
        "chain_total_mm": a1_extraction["chain_total_mm"],
        "chain_segment_count": len(chain.segments) if chain else 0,
        "explicit_member_to_grid_statement_count": len(statements),
        "member_assigned_dimension_chain_count": sum(
            1 for item in chains if item.member_mark),
        "conflict_count": len(conflicts),
    }

    shutil.copytree(M32_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(PACKAGE_DIR / "package-manifest.json")["package_id"]

    _write_json(
        PACKAGE_DIR / "registers" / "design-annotation-register.json",
        build_annotation_register(
            all_annotations, generated_on=DATE.isoformat(),
            sources=(
                _A1_SOURCE, _STRUCTURAL_SOURCE,
                *[item.get("source") for item in spatial
                  if item.get("source")])))
    _write_json(
        PACKAGE_DIR / "registers" / "dimension-witness-register.json",
        build_witness_register(
            tuple(a1_witnesses) + structural_witnesses, chains,
            generated_on=DATE.isoformat()))
    _write_json(
        PACKAGE_DIR / "registers" / "dimension-chain-register.json",
        build_chain_register(chains, generated_on=DATE.isoformat()))
    _write_json(
        PACKAGE_DIR / "registers" /
        "cross-drawing-reconciliation-register.json",
        build_conflict_register(conflicts, generated_on=DATE.isoformat()))
    member_register = {
        "schema": "steelspec-member-annotation-association-register-1",
        "generated_on": DATE.isoformat(),
        "member_count": len(association_mappings),
        "members": association_mappings,
        "statement": (
            "M33 member annotation/witness associations. M32 field statuses are "
            "retained; M33 evidence is joined without promoting an unsupported "
            "member value."),
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "member-annotation-association-register.json", member_register)
    schedule_rows = [
        {
            "member_id": item["member_id"],
            "source_mark": item["source_mark"],
            "section": item.get("section"),
            "member_type": item.get("member_type"),
            **_member_summary(item),
        }
        for item in association_mappings]
    _write_json(
        PACKAGE_DIR / "schedules" /
        "member_annotation_association_schedule.json", schedule_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" /
        "member_annotation_association_schedule.csv", schedule_rows)
    sheets = _write_sheets(
        association_mappings, chain_summary, package_id)
    review_register = {
        "schema": "steelspec-member-annotation-witness-review-register-1",
        "package_id": package_id,
        "sheet_count": len(sheets),
        "statement": (
            "One A3 member annotation/witness review sheet per member. Every "
            "sheet is NOT FOR FABRICATION and does not change member drawing "
            "eligibility."),
        "sheets": [
            dict(item.as_mapping(), package_path=(
                f"drawing-production/{item.path}")) for item in sheets],
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "member-annotation-witness-review-register.json", review_register)

    _update_member_schedule(association_mappings)
    m32_summary = association_summary(m32_associations)
    summary = {
        "member_count": len(association_mappings),
        "explicit_member_to_grid_statement_count": len(statements),
        "member_assigned_dimension_chain_count": sum(
            1 for item in chains if item.member_mark),
        "conflict_count": len(conflicts),
        "m32_members_with_length": m32_summary["members_with_length"],
        "m32_members_with_grid_assignment": m32_summary[
            "members_with_grid_assignment"],
        "m32_members_with_start_end": m32_summary["members_with_start_end"],
        "m32_members_with_fabrication_orientation": m32_summary[
            "members_with_fabrication_orientation"],
        "m32_members_with_quantity": m32_summary["members_with_quantity"],
        "m32_members_with_inference_grid": m32_summary[
            "members_with_inference_grid"],
        "m32_members_with_conflicted_grid": m32_summary[
            "members_with_conflicted_grid"],
        "m32_members_grid_not_established": m32_summary[
            "members_grid_not_established"],
    }
    _update_member_registers(association_mappings, summary)
    _update_completeness(association_mappings, summary)
    qa_records = _m33_qa_records(
        association_mappings, chain,
        [item.as_mapping() for item in conflicts], extraction)
    qa_update = _update_qa_and_unresolved(qa_records)
    _update_readiness(chain, len(conflicts))
    manifest = _update_manifest(
        association_mappings, chain, len(conflicts), extraction)
    audit = _audit_summary()

    # Verify the real result and the package.
    if len(association_mappings) != 14:
        raise RuntimeError("M33 did not evaluate all 14 members")
    if not chain or not chain.complete or abs(chain.total_mm - 25950) > 1:
        raise RuntimeError("M33 did not reconstruct the complete C-K chain")
    if len(chain.segments) != 7 or len(chain.grid_labels) != 8:
        raise RuntimeError("M33 C-K chain segmentation is incomplete")
    if statements:
        raise RuntimeError("M33 found an explicit member-to-grid statement unexpectedly")
    if any(item.member_mark for item in chains):
        raise RuntimeError("M33 found a member-assigned chain unexpectedly")
    for item in association_mappings:
        m33 = item["m33"]
        if m33["length_status"] != NOT_ESTABLISHED:
            raise RuntimeError(
                f"M33 established an unsupported length for {item['source_mark']}")
        if m33["fabrication_orientation_status"] != NOT_ESTABLISHED:
            raise RuntimeError(
                f"M33 established an unsupported orientation for {item['source_mark']}")
        if m33["quantity_status"] != NOT_ESTABLISHED:
            raise RuntimeError(
                f"M33 established an unsupported quantity for {item['source_mark']}")
    if len(sheets) != 14:
        raise RuntimeError("M33 did not generate 14 review sheets")
    sheet_text: dict[str, str] = {}
    for sheet in sheets:
        path = PACKAGE_DIR / "drawing-production" / sheet.path
        if not path.is_file():
            raise RuntimeError(f"M33 sheet missing: {sheet.path}")
        text = _pdf_text(path)
        sheet_text[sheet.source_mark] = text
        if "NOT FOR FABRICATION" not in text.upper():
            raise RuntimeError(f"M33 sheet lost the banner: {sheet.source_mark}")
        if sheet.source_mark not in text:
            raise RuntimeError(f"M33 sheet lost the member mark: {sheet.source_mark}")
    readiness = _read_json(PACKAGE_DIR / "package-readiness.json")
    for gate in (
            "fabrication_ready", "engineering_approved",
            "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M33 changed release gate {gate}")

    for name, root in (("M30", M30_PACKAGE), ("M31", M31_PACKAGE),
                       ("M32", M32_PACKAGE)):
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M33 changed the {name} package")

    mismatches = _verify_baseline(baseline)
    unauthorized = [
        item for item in mismatches
        if item["path"] != "app/cad_engine/package_coherence_audit.py"]
    if unauthorized:
        raise RuntimeError(
            "M33 changed an unauthorised pre-existing file: "
            + json.dumps(unauthorized[:10]))

    _write_json(
        RECOVERY_DIR / "design-annotation-register.json",
        _read_json(PACKAGE_DIR / "registers" / "design-annotation-register.json"))
    _write_json(
        RECOVERY_DIR / "dimension-witness-register.json",
        _read_json(PACKAGE_DIR / "registers" / "dimension-witness-register.json"))
    _write_json(
        RECOVERY_DIR / "dimension-chain-register.json",
        _read_json(PACKAGE_DIR / "registers" / "dimension-chain-register.json"))
    _write_json(
        RECOVERY_DIR / "cross-drawing-reconciliation-register.json",
        _read_json(
            PACKAGE_DIR / "registers" /
            "cross-drawing-reconciliation-register.json"))
    _write_json(
        RECOVERY_DIR / "member-annotation-association-register.json",
        member_register)
    _write_json(
        RECOVERY_DIR / "member-annotation-witness-review-register.json",
        review_register)
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m33-verification-1",
        "generated_on": DATE.isoformat(),
        "extraction": extraction,
        "chain": chain.as_mapping() if chain else None,
        "summary": summary,
        "sheet_count": len(sheets),
        "sheet_checks": {
            "all_banners": True,
            "all_member_marks": True,
        },
        "readiness": readiness,
        "audit": audit,
        "qa_update": qa_update,
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m33-preservation-verification-1",
        "generated_on": DATE.isoformat(),
        "baseline_file_count": baseline["file_count"],
        "mismatches": mismatches,
        "unexpected_changes": unauthorized,
        "authorized_existing_modification": [
            "app/cad_engine/package_coherence_audit.py"],
        "statement": (
            "The M33 pre-existing baseline was re-verified. The only changed "
            "pre-existing file is the authorised M33 audit schedule integration. "
            "No M30, M31 or M32 package changed. No unrelated dirty or untracked "
            "file changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m33-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M33_FILES),
        "files_modified": ["app/cad_engine/package_coherence_audit.py"],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "package_new_artifacts": [
            "registers/design-annotation-register.json",
            "registers/dimension-witness-register.json",
            "registers/dimension-chain-register.json",
            "registers/cross-drawing-reconciliation-register.json",
            "registers/member-annotation-association-register.json",
            "registers/member-annotation-witness-review-register.json",
            "schedules/member_annotation_association_schedule.json",
            "schedules/member_annotation_association_schedule.csv",
            "drawing-production/member-annotation-witness-sheets/"
            "(14 A3 review sheets)",
        ],
        "m30_package_unchanged": True,
        "m31_package_unchanged": True,
        "m32_package_unchanged": True,
        "unauthorised_changes": unauthorized,
    })

    print(json.dumps({
        "verdict": "M33_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "member_count": len(association_mappings),
        "sheet_count": len(sheets),
        "artifact_count": len(manifest.get("artifacts", [])),
        "extraction": extraction,
        "chain": chain_summary,
        "summary": summary,
        "audit": audit,
        "m30_m31_m32_unchanged": True,
        "unexpected_preservation_changes": unauthorized,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
