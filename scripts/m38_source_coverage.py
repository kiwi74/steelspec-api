"""M38 — complete design-source evidence coverage and engineering-query consolidation.

Verifies the admitted structural, A1 and A3 PDFs, builds a page-by-page evidence corpus for
all 96 pages, reassesses the 437 M37 engineering queries, consolidates them into
decision-level engineering questions, and writes a new M38 package copied from M37.

No fabrication-side document is opened.  No new drawings are generated.  M30-M37 are read only.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.cad_engine.design_source_coverage import (  # noqa: E402
    SourceDocument,
    build_page_corpus,
    build_page_coverage_register,
)
from app.cad_engine.m38_query_reassessment import (  # noqa: E402
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    GENUINELY_ABSENT,
    RESOLVED_BY_DETAIL_EVIDENCE,
    RESOLVED_BY_EXISTING_FACT,
    QueryOutcome,
    build_clarification_register,
    build_decision_register,
    build_detail_evidence,
    reassess_query,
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
PACKAGE_DIR = REPO / "artifacts" / "a006-m38-production-package"
RECOVERY_DIR = REPO / "artifacts" / "a006-m38-recovery"
PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
DATE = datetime.date(2026, 11, 7)
STRUCTURAL_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/"
    "38958_60 Sarsfield Structural drawings.pdf")
A1_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A1sheets_160318.pdf")
A3_PDF = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A3sheets_160318.pdf")
CAPTURES = REPO / "artifacts" / "a006-design-source-captures"
EXPECTED = {
    "a006-design-structural-38958": {
        "file_name": STRUCTURAL_PDF.name,
        "sha256": "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
        "page_count": 13,
        "role": "DESIGN_STRUCTURAL",
    },
    "a006-design-architectural-a1-160318": {
        "file_name": A1_PDF.name,
        "sha256": "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0",
        "page_count": 25,
        "role": "DESIGN_ARCHITECTURAL",
    },
    "a006-design-architectural-a3-160318": {
        "file_name": A3_PDF.name,
        "sha256": "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1",
        "page_count": 58,
        "role": "DESIGN_ARCHITECTURAL",
    },
}
TARGETED_M31_PDFS = (
    "drawing-production/drawings/SS-DWG-P-E3B0A5CB-part.pdf",
    "drawing-production/part-review-sheets/SS-DWG-PR-C0F941BA-part-review.pdf",
)
_RELEASE_GATES = (
    "fabrication_ready", "engineering_approved",
    "independent_verification", "release_authorized")
_EXCLUDED_BASELINE_PREFIXES = (
    ".git/", ".venv/", ".venv-old/", "__pycache__/", ".pytest_cache/",
    "artifacts/a006-m38-production-package/",
    "artifacts/a006-m38-recovery/",
    ".m38tmp/", ".m38-test-tmp/",
)
_NEW_M38_FILES = {
    "app/cad_engine/design_source_coverage.py",
    "app/cad_engine/m38_query_reassessment.py",
    "scripts/m38_source_coverage.py",
    "tests/test_m38_source_coverage_engine.py",
    "tests/test_real_world_m38_source_coverage.py",
    "tests/test_real_world_m38_package_integration.py",
}
_M38_REGISTERS = (
    "m38-source-verification-register",
    "m38-page-coverage-register",
    "m38-design-evidence-register",
    "m38-query-reassessment-register",
    "m38-engineering-decision-register",
    "m38-engineer-clarification-register",
    "m38-cross-detail-check-register",
    "m38-source-coverage-gaps",
    "m38-readiness-assessment",
    "m38-review-register",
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
        if relative in _NEW_M38_FILES:
            continue
        if any(relative.startswith(prefix) for prefix in _EXCLUDED_BASELINE_PREFIXES):
            continue
        files[relative] = _sha256(path)
    return {
        "schema": "steelspec-m38-pre-existing-dirty-baseline-1",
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


def _architectural_identities() -> dict[str, dict[int, dict[str, Any]]]:
    a1 = _read_json(CAPTURES / "SAR16_A1_page_extractions_attempt1.json")
    a3 = _read_json(CAPTURES / "SAR16_A3_page_extractions.json")
    return {
        "a006-design-architectural-a1-160318": {
            int(row["page_number"]): row for row in a1},
        "a006-design-architectural-a3-160318": {
            int(row["page_number"]): row for row in a3},
    }


def _structural_pages_and_identities() -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    ocr = _read_json(
        M34_PACKAGE / "registers" / "structural-ocr-register.json")
    identities_rows = _read_json(
        CAPTURES / "a006-design-source-page-identity.json")
    identities: dict[int, dict[str, Any]] = {}
    for row in identities_rows:
        if row.get("source_id") != "a006-design-structural-38958":
            continue
        page = row.get("page_number")
        if page is None:
            continue
        identities[int(page)] = row
    return ocr["pages"], identities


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
    # M37 bound features are recorded facts for the entities they were bound to.
    for row in _read_json(
            M37_PACKAGE / "registers" /
            "m37-multi-detail-feature-register.json").get(
                "bound_features") or ():
        entity_id = str(row.get("entity_id") or "")
        field = str(row.get("field") or "")
        values.setdefault(entity_id, {})[field] = row.get("value")
    return values


def _family_pages(corpus: Sequence[Any]) -> dict[str, list[Any]]:
    output: dict[str, list[Any]] = {}
    for page in corpus:
        for hit in page.pattern_hits:
            output.setdefault(hit.family, []).append(page)
    return {key: list({(page.source.source_id, page.page_number): page
                       for page in value}.values())
            for key, value in output.items()}


def _entity_pages(
    entity_id: str,
    *,
    queries: Sequence[Mapping[str, Any]],
    coverage_rows: Mapping[str, Mapping[str, Any]],
    connections: Mapping[str, Mapping[str, Any]],
) -> set[tuple[str, int]]:
    pages: set[tuple[str, int]] = set()
    detail = coverage_rows.get(entity_id, {}).get("detail_reference")
    bubble_page = coverage_rows.get(entity_id, {}).get("bubble_page")
    if bubble_page:
        pages.add(("a006-design-structural-38958", int(bubble_page)))
    row = connections.get(entity_id) or {}
    for mark in row.get("connects_members") or ():
        # Member marks appear in the structural pagination; the page is not
        # re-derived here, so only the entity's own detail page is marked.
        _ = mark
    return pages


def _search_pages(
    corpus: Sequence[Any], pattern: str, *,
    sources: Sequence[str] | None = None, limit: int = 20,
) -> list[dict[str, Any]]:
    regex = re.compile(pattern, re.I)
    output = []
    for page in corpus:
        if sources and page.source.source_id not in sources:
            continue
        match = regex.search(page.text)
        if not match:
            continue
        start = max(0, match.start() - 120)
        end = min(len(page.text), match.end() + 180)
        output.append({
            "source_id": page.source.source_id,
            "file_name": page.source.file_name,
            "page_number": page.page_number,
            "drawing_number": page.drawing_number,
            "revision": page.revision,
            "text": match.group(0),
            "context": re.sub(r"\s+", " ", page.text[start:end]).strip(),
        })
        if len(output) >= limit:
            break
    return output


def _cross_detail_checks(corpus: Sequence[Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    checks.append({
        "check_id": "M38-XD-001",
        "entity_id": "SS-PT-0003",
        "question": "Does detail 25/S101 exist, and where is the 250x90x10 plate callout?",
        "search_25": _search_pages(corpus, r"25\s*/\s*S101|S101\s*/\s*25"),
        "search_29": _search_pages(corpus, r"29\s*/\s*S101|S101\s*/\s*29"),
        "search_250x90": _search_pages(corpus, r"250\s*[xX]\s*90"),
        "status": "CONFLICTED",
        "statement": (
            "Detail 25/S101 has no detail bubble in the structural set. The "
            "250x90x10 PL callout is on the uncited detail 29/S101. The "
            "engineer must confirm the intended detail association."),
        "replacement_value_proposed": False,
    })
    anchor_hits = _search_pages(
        corpus, r"CHEMSET|CHEMICAL\s+ANCHOR|M16", sources=(
            "a006-design-structural-38958",))
    checks.append({
        "check_id": "M38-XD-002",
        "entity_id": "SS-PT-0014",
        "question": "Is an anchor grade printed anywhere in the structural set?",
        "hits": anchor_hits,
        "status": "CONFLICTED",
        "statement": (
            "The structural pages print CHEMSET/M16 anchor callouts but no "
            "anchor grade. The M30B 8.8 conflict remains unresolved."),
        "replacement_value_proposed": False,
    })
    weld_hits = _search_pages(
        corpus, r"6\s*mm\s*FILLET|FILLET\s+WELD\s+ALL\s+ROUND|COACH\s+SCREW",
        sources=("a006-design-structural-38958",))
    checks.append({
        "check_id": "M38-XD-003",
        "entity_id": "SS-PT-0013 / SS-PT-0011",
        "question": "Where is the 6mm fillet weld printed?",
        "hits": weld_hits,
        "status": "VERIFIED",
        "statement": (
            "The 6mm FILLET WELD ALL ROUND is on detail 35/S102 and is bound "
            "to SS-PT-0011/SS-CX-0017. Detail 41/S101 has no weld callout. The "
            "M36 misattribution conflict remains preserved."),
        "replacement_value_proposed": False,
    })
    a3_pages = [
        page for page in corpus
        if page.source.source_id == "a006-design-architectural-a3-160318"
        and page.page_number in (15, 27)]
    checks.append({
        "check_id": "M38-XD-004",
        "entity_ids": ["SS-CX-0025", "SS-CX-0026"],
        "question": "What do A3 pages 15 and 27 establish for the two architectural references?",
        "pages": [
            {
                "page_number": page.page_number,
                "drawing_number": page.drawing_number,
                "revision": page.revision,
                "word_count": page.word_count,
                "context": re.sub(r"\s+", " ", page.text)[:3000],
            } for page in a3_pages],
        "status": "OUTSIDE_STRUCTURAL_AUTHORITY",
        "statement": (
            "A3 pages 15/27 contain architectural details with 'refer engineer "
            "detail' and a welded steel collar note. They do not establish "
            "structural member identity, connection geometry or engineering "
            "approval for SS-CX-0025/0026."),
        "replacement_value_proposed": False,
    })
    member_hits = _search_pages(
        corpus, r"\b(?:B1[4-7]|C1|B1|B2|B3|B5|B6|B7|B8|B12|B15|B16|B17)\b",
        sources=("a006-design-architectural-a1-160318",
                 "a006-design-architectural-a3-160318"),
        limit=30)
    checks.append({
        "check_id": "M38-XD-005",
        "question": "Do the architectural drawings carry the structural member marks?",
        "hits": member_hits,
        "status": "NO_NEW_STRUCTURAL_AUTHORITY",
        "statement": (
            "Member-mark-like strings occur in architectural text but do not "
            "establish structural member geometry, applicability or approval."),
        "replacement_value_proposed": False,
    })
    return checks


def _update_bom(
    decision_ids_by_entity: Mapping[str, Sequence[str]],
    outcome_counts: Mapping[str, Mapping[str, int]],
    decision_count: int,
) -> None:
    path = PACKAGE_DIR / "bom" / "bill-of-materials.json"
    bom = _read_json(path)
    for row in bom.get("rows") or ():
        identifier = str(row.get("steel_spec_id") or "")
        if identifier in decision_ids_by_entity:
            row["m38_query_reassessment"] = {
                "decision_ids": list(decision_ids_by_entity[identifier]),
                "outcome_counts": dict(outcome_counts.get(identifier, {})),
                "fabrication_ready": False,
            }
    bom["m38_source_coverage"] = {
        "decision_count": decision_count,
        "registers": {
            "queries": "registers/m38-query-reassessment-register.json",
            "decisions": "registers/m38-engineering-decision-register.json",
            "clarifications": "registers/m38-engineer-clarification-register.json",
        },
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M38 reassesses design-source coverage and consolidates engineering "
            "queries. It does not change BOM admission or release status."),
    }
    _write_json(path, bom)
    _write_csv(
        PACKAGE_DIR / "bom" / "bill-of-materials.csv",
        list(bom.get("rows") or ()))


def _update_schedules(
    decision_ids_by_entity: Mapping[str, Sequence[str]],
    outcome_counts: Mapping[str, Mapping[str, int]],
) -> None:
    plate_path = PACKAGE_DIR / "schedules" / "plate_schedule.json"
    plate_rows = _read_json(plate_path) or []
    for row in plate_rows:
        component_id = str(row.get("part_id") or "")
        if component_id in decision_ids_by_entity:
            row["m38_decision_ids"] = list(
                decision_ids_by_entity[component_id])
            row["m38_outcome_counts"] = dict(
                outcome_counts.get(component_id, {}))
    _write_json(plate_path, plate_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "plate_schedule.csv", list(plate_rows))

    connection_path = PACKAGE_DIR / "schedules" / "connection_schedule.json"
    connection_rows = _read_json(connection_path) or []
    for row in connection_rows:
        connection_id = str(row.get("connection_id") or "")
        if connection_id in decision_ids_by_entity:
            row["m38_decision_ids"] = list(
                decision_ids_by_entity[connection_id])
            row["m38_outcome_counts"] = dict(
                outcome_counts.get(connection_id, {}))
    _write_json(connection_path, connection_rows)
    _write_csv(
        PACKAGE_DIR / "schedules" / "connection_schedule.csv",
        list(connection_rows))


def _update_completeness(summary: Mapping[str, Any]) -> None:
    path = (
        PACKAGE_DIR / "registers" /
        "whole-project-completeness-register.json")
    register = _read_json(path)
    register["m38_source_coverage"] = {
        "generated_on": DATE.isoformat(),
        "summary": dict(summary),
        "query_register": "registers/m38-query-reassessment-register.json",
        "decision_register": "registers/m38-engineering-decision-register.json",
        "clarification_register": (
            "registers/m38-engineer-clarification-register.json"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "statement": (
            "M38 source coverage and engineering-decision consolidation. It "
            "does not change the M23 recovered/remaining counts or any gate."),
    }
    _write_json(path, register)


def _update_qa_and_unresolved(
    decisions: Sequence[Any],
) -> dict[str, Any]:
    qa_path = PACKAGE_DIR / "registers" / "project-qa-register.json"
    qa = _read_json(qa_path)
    unresolved_path = (
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    unresolved = _read_json(unresolved_path)
    existing_qa = {item.get("issue_id") for item in qa.get("records") or ()}
    existing_unresolved = {
        item.get("issue_id") for item in unresolved.get("records") or ()}
    added_qa = 0
    added_unresolved = 0
    decisions_issue_id = (
        "SS-QA-" + hashlib.sha256(
            ("M38|DECISIONS|" + str(len(decisions))).encode()).hexdigest()[:12].upper())
    decision_record = {
        "affected_object": "M38-DECISION-REGISTER",
        "category": "ENGINEERING_DECISION",
        "classification": "UNRESOLVED",
        "code": "M38_ENGINEERING_DECISIONS_OPEN",
        "evidence_references": [
            "registers/m38-engineering-decision-register.json"],
        "impact": "BLOCKS_FABRICATION_READINESS",
        "issue_id": decisions_issue_id,
        "required_resolution": (
            "Resolve every open decision in the M38 engineering-decision "
            "register with the responsible structural engineer."),
        "severity": "CRITICAL",
        "source_engine": "M38",
        "statement": (
            f"{len(decisions)} consolidated engineering decisions remain open "
            "across the 16 components and 26 connections."),
    }
    coverage_issue_id = (
        "SS-QA-" + hashlib.sha256(
            b"M38|SOURCE-COVERAGE").hexdigest()[:12].upper())
    coverage_record = {
        "affected_object": "M38-SOURCE-COVERAGE",
        "category": "ENGINEERING_DECISION",
        "classification": "FACT",
        "code": "M38_SOURCE_COVERAGE_COMPLETE",
        "evidence_references": [
            "registers/m38-page-coverage-register.json"],
        "impact": "INFORMATIONAL",
        "issue_id": coverage_issue_id,
        "required_resolution": "No action; the page coverage is recorded.",
        "severity": "INFORMATIONAL",
        "source_engine": "M38",
        "statement": (
            "All 96 pages of the three admitted design PDFs are covered by the "
            "source-verification and page-coverage registers."),
    }
    for record in (decision_record, coverage_record):
        if record["issue_id"] not in existing_qa:
            qa.setdefault("records", []).append(record)
            added_qa += 1
    if decisions_issue_id not in existing_unresolved:
        unresolved.setdefault("records", []).append({
            "affected_object": decision_record["affected_object"],
            "category": decision_record["category"],
            "classification": decision_record["classification"],
            "code": decision_record["code"],
            "evidence_references": decision_record["evidence_references"],
            "impact": "BLOCKS_FABRICATION_READINESS",
            "issue_id": decisions_issue_id,
            "required_resolution": decision_record["required_resolution"],
            "severity": "CRITICAL",
            "source_engine": "M38",
            "statement": decision_record["statement"],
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
                f"M38 found release gate {gate} already true; refusing to proceed")
    readiness["m38_source_coverage"] = {
        "summary": dict(summary),
        "decision_register": "registers/m38-engineering-decision-register.json",
        "clarification_register": (
            "registers/m38-engineer-clarification-register.json"),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
        "statement": (
            "Source coverage and decision consolidation are evidence work. They "
            "are not manufacturing readiness; all four gates remain false."),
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
            counts[f"m38_{key}"] = value
    manifest["qa"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "project-qa-register.json")
    manifest["qa"]["counts"] = dict(qa.get("counts") or {})
    manifest["unresolved_engineering"]["sha256"] = _sha256(
        PACKAGE_DIR / "registers" / "unresolved-engineering-register.json")
    manifest["unresolved_engineering"]["count"] = len(
        unresolved.get("records") or ())
    manifest["readiness"] = _read_json(PACKAGE_DIR / "package-readiness.json")
    blocks = {}
    for name in _M38_REGISTERS:
        blocks[name.replace("m38-", "").replace("-", "_")] = {
            "path": f"registers/{name}.json",
            "sha256": _sha256(PACKAGE_DIR / "registers" / f"{name}.json"),
        }
    manifest["m38_source_coverage"] = {
        **blocks,
        "summary": dict(summary),
        "source_sha256": {
            key: value["sha256"] for key, value in EXPECTED.items()},
        "four_release_gates_false": True,
        "fabrication_side_evidence_accessed": False,
        "statement": (
            "M38 complete design-source evidence coverage and engineering-query "
            "consolidation. Evidence only; NOT FOR FABRICATION."),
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
    counts: dict[str, int] = {}
    for value in values:
        key = str(value)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def main() -> int:
    overwrite = "--overwrite" in sys.argv[1:]
    if not M37_PACKAGE.is_dir():
        raise RuntimeError("the M37 package is required")
    if PACKAGE_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{PACKAGE_DIR} already exists; M38 does not overwrite a prior "
                "package.")
        shutil.rmtree(PACKAGE_DIR)
    if RECOVERY_DIR.exists():
        if not overwrite:
            raise FileExistsError(
                f"{RECOVERY_DIR} already exists; M38 does not overwrite prior "
                "recovery evidence.")
        shutil.rmtree(RECOVERY_DIR)
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)

    baseline = _baseline_payload()
    _write_json(RECOVERY_DIR / "pre-existing-dirty-baseline.json", baseline)

    package_roots = (
        ("M30", M30_PACKAGE), ("M31", M31_PACKAGE), ("M32", M32_PACKAGE),
        ("M33", M33_PACKAGE), ("M34", M34_PACKAGE), ("M35", M35_PACKAGE),
        ("M36", M36_PACKAGE), ("M37", M37_PACKAGE))
    source_hashes = {
        name: {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        for name, root in package_roots}

    # Phase 0 — source identity and page counts.
    sources: list[SourceDocument] = []
    source_rows = []
    for source_id, expected in EXPECTED.items():
        path = (
            STRUCTURAL_PDF if source_id == "a006-design-structural-38958"
            else A1_PDF if source_id == "a006-design-architectural-a1-160318"
            else A3_PDF)
        actual = _sha256(path) if path.is_file() else None
        from pypdf import PdfReader
        page_count = len(PdfReader(str(path)).pages) if path.is_file() else 0
        row = {
            "source_id": source_id,
            "file_name": expected["file_name"],
            "path": str(path),
            "role": expected["role"],
            "expected_sha256": expected["sha256"],
            "actual_sha256": actual,
            "expected_page_count": expected["page_count"],
            "actual_page_count": page_count,
            "verified": (
                actual == expected["sha256"]
                and page_count == expected["page_count"]),
        }
        source_rows.append(row)
        if not row["verified"]:
            raise RuntimeError(
                f"M38 source identity mismatch for {source_id}: {row}")
        sources.append(SourceDocument(
            source_id=source_id, file_name=expected["file_name"],
            path=str(path), role=expected["role"], sha256=actual,
            page_count=page_count))
    _write_json(
        RECOVERY_DIR / "source-verification.json", {
            "schema": "steelspec-m38-source-verification-1",
            "generated_on": DATE.isoformat(),
            "sources": source_rows,
            "statement": (
                "All three admitted PDFs match their recorded SHA-256 and page "
                "count. No substitute source was used."),
        })

    structural_pages, structural_identities = _structural_pages_and_identities()
    architectural_identities = _architectural_identities()
    corpus = build_page_corpus(
        sources=sources, structural_ocr_pages=structural_pages,
        structural_identities=structural_identities,
        architectural_identities=architectural_identities)
    page_register = build_page_coverage_register(corpus)

    # Phase 1 — design evidence register.
    evidence_rows = []
    for page in corpus:
        for hit in page.pattern_hits:
            evidence_rows.append({
                "source_id": page.source.source_id,
                "file_name": page.source.file_name,
                "page_number": page.page_number,
                "drawing_number": page.drawing_number,
                "revision": page.revision,
                "family": hit.family,
                "text": hit.text,
                "context": hit.context,
                "bbox": list(hit.bbox) if hit.bbox else None,
            })
    # Keep the register manageable but complete per page/family; cap contexts.
    evidence_register = {
        "schema": "steelspec-m38-design-evidence-1",
        "generated_on": DATE.isoformat(),
        "record_count": len(evidence_rows),
        "family_counts": _counts(row["family"] for row in evidence_rows),
        "source_counts": _counts(row["source_id"] for row in evidence_rows),
        "records": evidence_rows,
        "statement": (
            "Classified printed evidence across every page of every admitted "
            "source. Pattern presence is not an admitted value; it is a search "
            "result with page provenance."),
    }

    # Phase 2 — reassess every M37 query.
    m37_queries = _read_json(
        M37_PACKAGE / "registers" /
        "m37-engineering-query-register.json")["queries"]
    m37_features = _read_json(
        M37_PACKAGE / "registers" /
        "m37-multi-detail-feature-register.json")
    m37_coverage = _read_json(
        M37_PACKAGE / "registers" /
        "m37-detail-coverage-register.json")
    detail_evidence = build_detail_evidence(m37_features)
    recorded = _recorded_values()
    coverage_rows = {
        item["entity_id"]: item for item in m37_coverage["entities"]}
    detail_entities: dict[str, set[str]] = {}
    for item in m37_coverage["entities"]:
        if item.get("detail_reference"):
            detail_entities.setdefault(
                item["detail_reference"], set()).add(item["entity_id"])
    connections = {
        row["connection_id"]: row
        for row in _read_json(
            M34_PACKAGE / "schedules" / "connection_schedule.json")}
    family_pages = _family_pages(corpus)

    # M38 supplements the M37 register with anchor embedment/installation
    # queries for the entities whose details establish chemical anchors.  These
    # fields were not present in the M37 model vocabulary.
    anchor_entities = (
        "SS-PT-0003", "SS-PT-0008", "SS-PT-0014",
        "SS-CX-0002", "SS-CX-0006", "SS-CX-0010", "SS-CX-0011")
    supplemental_queries: list[dict[str, Any]] = []
    for entity_id in anchor_entities:
        coverage = coverage_rows.get(entity_id) or {}
        for field, decision in (
                ("anchor_embedment_mm",
                 "Confirm the anchor embedment/drill depth required."),
                ("anchor_installation_requirement",
                 "Confirm the anchor installation requirement and system.")):
            supplemental_queries.append({
                "entity_type": (
                    "PART" if entity_id.startswith("SS-PT-") else "CONNECTION"),
                "entity_id": entity_id,
                "field": field,
                "status": "NOT_ESTABLISHED",
                "category": "ABSENT_FROM_DETAIL",
                "detail_reference": coverage.get("detail_reference"),
                "references": [],
                "reason": (
                    "anchor embedment/installation is not established for this "
                    "entity by the cited detail"),
                "required_decision": decision,
                "conflict_id": None,
                "blocks_fabrication": True,
                "source": "M38_SUPPLEMENTAL",
            })
    all_queries = list(m37_queries) + supplemental_queries

    outcomes: list[QueryOutcome] = []
    for query in all_queries:
        entity_id = str(query.get("entity_id") or "")
        reference = query.get("detail_reference")
        query = dict(query)
        query["recorded_bolt_size"] = (
            recorded.get(entity_id, {}).get("bolt_size")
            or (recorded.get(entity_id, {}).get("nominal_size"))
            or "")
        outcome = reassess_query(
            query, detail_evidence=detail_evidence,
            recorded=recorded.get(entity_id, {}),
            detail_entity_count=len(
                detail_entities.get(str(reference or ""), ())),
            family_pages=family_pages,
            entity_pages=_entity_pages(
                entity_id, queries=all_queries,
                coverage_rows=coverage_rows, connections=connections))
        outcomes.append(outcome)
    m37_outcomes = [
        item for item in outcomes
        if item.query.get("source") != "M38_SUPPLEMENTAL"]
    if len(m37_outcomes) != 437:
        raise RuntimeError(
            f"M38 reassessed {len(m37_outcomes)} M37 queries; expected 437")
    if len(outcomes) != 437 + len(supplemental_queries):
        raise RuntimeError(
            f"M38 produced {len(outcomes)} outcomes; expected "
            f"{437 + len(supplemental_queries)}")

    decision_register = build_decision_register(outcomes)
    decisions = decision_register
    clarification = build_clarification_register(decisions)
    decision_ids_by_entity: dict[str, list[str]] = {}
    outcome_counts: dict[str, dict[str, int]] = {}
    for decision in decisions:
        for affect in decision.affects:
            entity_id = str(affect.get("entity_id"))
            decision_ids_by_entity.setdefault(entity_id, []).append(
                decision.decision_id)
            bucket = outcome_counts.setdefault(entity_id, {})
            bucket[affect["outcome"]] = bucket.get(affect["outcome"], 0) + 1

    # Phase 4 — cross-detail checks.
    cross_checks = _cross_detail_checks(corpus)

    outcome_counts_total = _counts(item.category for item in outcomes)
    decision_status_counts = _counts(item.status for item in decisions)
    priority_counts = _counts(item.priority for item in decisions)
    summary = {
        "source_count": len(sources),
        "page_count": len(corpus),
        "pages_with_words": sum(1 for page in corpus if page.word_count),
        "m37_query_count": 437,
        "supplemental_query_count": len(supplemental_queries),
        "query_count": len(outcomes),
        "outcome_counts": outcome_counts_total,
        "resolved_query_count": (
            outcome_counts_total.get(RESOLVED_BY_EXISTING_FACT, 0)
            + outcome_counts_total.get(RESOLVED_BY_DETAIL_EVIDENCE, 0)),
        "genuinely_absent_count": outcome_counts_total.get(
            GENUINELY_ABSENT, 0),
        "conflicted_query_count": outcome_counts_total.get(CONFLICTED, 0),
        "approval_required_count": outcome_counts_total.get(
            ENGINEERING_APPROVAL_REQUIRED, 0),
        "decision_count": len(decisions),
        "decision_status_counts": decision_status_counts,
        "decision_priority_counts": priority_counts,
        "critical_decisions": priority_counts.get("CRITICAL", 0),
        "cross_detail_check_count": len(cross_checks),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "release_authorized": False,
    }

    # Phase 5 — package integration.
    shutil.copytree(M37_PACKAGE, PACKAGE_DIR)
    package_id = _read_json(
        PACKAGE_DIR / "package-manifest.json")["package_id"]

    source_register = {
        "schema": "steelspec-m38-source-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "sources": source_rows,
        "statement": (
            "All admitted PDFs were verified by SHA-256 and page count before "
            "processing. No fabrication-side document was opened."),
    }
    _write_json(
        PACKAGE_DIR / "registers" /
        "m38-source-verification-register.json", source_register)
    _write_json(
        PACKAGE_DIR / "registers" / "m38-page-coverage-register.json",
        page_register)
    _write_json(
        PACKAGE_DIR / "registers" / "m38-design-evidence-register.json",
        evidence_register)
    _write_json(
        PACKAGE_DIR / "registers" /
        "m38-query-reassessment-register.json", {
            "schema": "steelspec-m38-query-reassessment-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "query_count": len(outcomes),
            "outcome_counts": outcome_counts_total,
            "records": [item.as_dict() for item in outcomes],
            "statement": (
                "Every M37 query has one documented outcome. No inference is "
                "promoted to FACT."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m38-engineering-decision-register.json", {
            "schema": "steelspec-m38-engineering-decision-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "decision_count": len(decisions),
            "status_counts": decision_status_counts,
            "priority_counts": priority_counts,
            "decisions": [item.as_dict() for item in decisions],
            "statement": (
                "M37 entity/field queries consolidated into underlying "
                "engineering decisions while retaining every affected entity."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m38-engineer-clarification-register.json", {
            "schema": "steelspec-m38-engineer-clarification-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "count": len(clarification),
            "clarifications": clarification,
            "statement": (
                "Prioritised engineer clarification register. Every item blocks "
                "fabrication readiness."),
        })
    _write_json(
        PACKAGE_DIR / "registers" /
        "m38-cross-detail-check-register.json", {
            "schema": "steelspec-m38-cross-detail-check-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "check_count": len(cross_checks),
            "checks": cross_checks,
            "statement": (
                "Cross-detail and cross-discipline checks. No entity is "
                "silently rebound to a different detail."),
        })
    _write_json(
        PACKAGE_DIR / "registers" / "m38-source-coverage-gaps.json", {
            "schema": "steelspec-m38-source-coverage-gaps-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "empty_pages": [
                {"source_id": page.source.source_id,
                 "page_number": page.page_number}
                for page in corpus if not page.word_count],
            "detail_not_located": [
                item["entity_id"] for item in m37_coverage["entities"]
                if item.get("coverage_status") == "DETAIL_NOT_LOCATED"],
            "no_detail_reference": [
                item["entity_id"] for item in m37_coverage["entities"]
                if item.get("coverage_status") == "NO_DETAIL_REFERENCE"],
            "outside_source_scope": [
                item["entity_id"] for item in m37_coverage["entities"]
                if item.get("coverage_status") == "OUTSIDE_SOURCE_SCOPE"],
            "statement": (
                "Explicit remaining coverage gaps after the complete page scan."),
        })
    _write_json(
        PACKAGE_DIR / "registers" / "m38-readiness-assessment.json", {
            "schema": "steelspec-m38-readiness-assessment-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "summary": summary,
            "release_gates": {gate: False for gate in _RELEASE_GATES},
            "fabrication_ready": False,
            "statement": (
                "The design evidence remains insufficient for fabrication. All "
                "four release gates are false."),
        })
    _write_json(
        PACKAGE_DIR / "registers" / "m38-review-register.json", {
            "schema": "steelspec-m38-review-register-1",
            "generated_on": DATE.isoformat(),
            "package_id": package_id,
            "sheet_count": 0,
            "statement": (
                "M38 generates no drawings. It establishes design-source "
                "coverage and consolidates engineering decisions."),
        })

    _update_bom(decision_ids_by_entity, outcome_counts, len(decisions))
    _update_schedules(decision_ids_by_entity, outcome_counts)
    _update_completeness(summary)
    qa_update = _update_qa_and_unresolved(decisions)
    readiness = _update_readiness(summary)
    manifest = _update_manifest(summary)
    audit = _audit_summary()

    # Guards.
    if len(corpus) != 96:
        raise RuntimeError(f"M38 covered {len(corpus)} pages; expected 96")
    if len(outcomes) != 437 + len(supplemental_queries):
        raise RuntimeError(
            "M38 did not reassess all M37 and supplemental queries")
    if not decisions:
        raise RuntimeError("M38 produced no engineering decisions")
    for gate in _RELEASE_GATES:
        if readiness.get(gate) is not False:
            raise RuntimeError(f"M38 changed release gate {gate}")
    if readiness["m38_source_coverage"]["fabrication_ready"]:
        raise RuntimeError("M38 claimed fabrication readiness")
    for name, root in package_roots:
        after = {
            item["path"]: item["sha256"]
            for item in _read_json(root / "package-manifest.json")["artifacts"]}
        if source_hashes[name] != after:
            raise RuntimeError(f"M38 changed the {name} package")
    mismatches = _verify_baseline(baseline)
    if mismatches:
        raise RuntimeError(
            "M38 changed a pre-existing file: "
            + json.dumps(mismatches[:10]))

    # Recovery evidence.
    for name in _M38_REGISTERS:
        path = PACKAGE_DIR / "registers" / f"{name}.json"
        if path.is_file():
            shutil.copy2(path, RECOVERY_DIR / f"{name}.json")
    _write_json(RECOVERY_DIR / "package-manifest.json", manifest)
    _write_json(RECOVERY_DIR / "verification.json", {
        "schema": "steelspec-m38-verification-1",
        "generated_on": DATE.isoformat(),
        "package_id": package_id,
        "sources": source_rows,
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "m30_m31_m32_m33_m34_m35_m36_m37_unchanged": True,
        "fabrication_side_evidence_accessed": False,
    })
    _write_json(RECOVERY_DIR / "preservation-verification.json", {
        "schema": "steelspec-m38-preservation-verification-1",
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
        "prohibited_source_access": False,
        "statement": (
            "The M38 pre-existing baseline was re-verified. M38 added new files "
            "only; no pre-existing file or M30-M37 package changed."),
    })
    _write_json(RECOVERY_DIR / "changed-file-manifest.json", {
        "schema": "steelspec-m38-changed-file-manifest-1",
        "generated_on": DATE.isoformat(),
        "files_added": sorted(_NEW_M38_FILES),
        "files_modified": [],
        "package": str(PACKAGE_DIR.relative_to(REPO)),
        "recovery": str(RECOVERY_DIR.relative_to(REPO)),
        "package_new_registers": [
            f"registers/{name}.json" for name in _M38_REGISTERS],
        "package_new_sheets": "none",
        "m30_m31_m32_m33_m34_m35_m36_m37_unchanged": True,
        "unauthorised_changes": mismatches,
    })

    print(json.dumps({
        "verdict": "M38_CORE_COMPLETE",
        "package": str(PACKAGE_DIR),
        "summary": summary,
        "qa_update": qa_update,
        "audit": audit,
        "release_gates": {
            gate: readiness.get(gate) for gate in _RELEASE_GATES},
        "preservation_mismatches": mismatches,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
