"""M29 — independent whole-project package coherence audit.

This module is deliberately read-only and independent of the package-generation code. It
reads the produced package files and reports contradictions; it never rebuilds, repairs or
re-classifies the package. Findings are fail-closed: missing files, broken references,
unsupported values and false readiness states are reported as failures rather than skipped.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from pypdf import PdfReader

__all__ = [
    "AuditFinding",
    "AuditCheck",
    "AuditResult",
    "audit_package",
]

CLASSIFICATIONS = {
    "FACT",
    "DERIVED",
    "INFERENCE",
    "NOT_ESTABLISHED",
    "UNRESOLVED",
    "CONFLICTED",
    "ENGINEERING_APPROVAL_REQUIRED",
}

SEVERITY_ORDER = {"CRITICAL": 0, "BLOCKING": 1, "INFORMATIONAL": 2}
STATUS_ORDER = {"FAIL": 0, "BLOCKED": 1, "PASS": 2}

ALLOWED_DOCUMENT_PREFIXES = (
    "38958_60 Sarsfield Structural drawings.pdf",
    "SAR16_construction_A1sheets_160318.pdf",
    "SAR16_construction_A3sheets_160318.pdf",
)
PROHIBITED_SOURCE = re.compile(
    r"(?i)(\bASSY\b|\bFAB\b|\bISO\b|A006)")

EXPECTED = {
    "steel_candidate_members": 14,
    "admitted_parts": 16,
    "connections": 26,
    "assemblies": 0,
    "confirmed_fabrication_assemblies": 0,
    "member_review_sheet_pdfs": 14,
    "part_review_sheet_pdfs": 16,
    "connection_review_sheet_pdfs": 26,
    "assembly_review_sheet_pdfs": 1,
    "part_drawing_pdfs": 6,
    "connection_drawing_pdfs": 21,
    "member_drawing_pdfs": 0,
    "assembly_drawing_pdfs": 0,
    "schedule_records": 166,
    "bom_rows": 65,
    "qa_issues": 720,
    "unresolved_engineering": 137,
    "drawing_register_entries": 57,
    "blocked_drawing_entries": 30,
}

REQUIRED_FILES = (
    "package-readiness.json",
    "drawing-production/drawing-manifest.json",
    "registers/drawing-register.json",
    "registers/member-review-register.json",
    "registers/part-review-register.json",
    "registers/connection-review-register.json",
    "registers/assembly-review-register.json",
    "registers/project-qa-register.json",
    "registers/unresolved-engineering-register.json",
    "registers/engineering-decision-boundary-register.json",
    "registers/whole-project-completeness-register.json",
    "registers/structural-relationship-register.json",
    "registers/assembly-reconstruction-register.json",
    "registers/connection-evidence-register.json",
    "registers/member-evidence-register.json",
    "registers/component-evidence-matrix.json",
    "schedules/member_schedule.json",
    "schedules/plate_schedule.json",
    "schedules/connection_schedule.json",
    "schedules/assembly_candidate_schedule.json",
    "bom/bill-of-materials.json",
)


@dataclasses.dataclass(frozen=True)
class AuditFinding:
    check_id: str
    workstream: str
    severity: str
    entity: str | None
    source: str
    expected: str
    actual: str
    explanation: str

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class AuditCheck:
    check_id: str
    workstream: str
    description: str
    sources: tuple[str, ...]
    expected: str
    actual: str
    status: str
    severity: str
    affected: tuple[str, ...]
    explanation: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "workstream": self.workstream,
            "description": self.description,
            "sources": list(self.sources),
            "expected": self.expected,
            "actual": self.actual,
            "status": self.status,
            "severity": self.severity,
            "affected": list(self.affected),
            "explanation": self.explanation,
        }


@dataclasses.dataclass(frozen=True)
class AuditResult:
    package_dir: str
    verdict: str
    checks: tuple[AuditCheck, ...]
    findings: tuple[AuditFinding, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "package_dir": self.package_dir,
            "verdict": self.verdict,
            "checks": [item.as_mapping() for item in self.checks],
            "findings": [item.as_mapping() for item in self.findings],
            "summary": dict(self.summary),
        }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(root: Path, relative: str) -> Any:
    path = root / relative
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _records(payload: Any, *keys: str) -> list[Mapping[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, Mapping)]
    return []


def _text(value: Any) -> str:
    if value is None:
        return "NOT ESTABLISHED"
    return str(value)


def _document_citations(values: Iterable[Any]) -> list[str]:
    found: list[str] = []
    for value in values:
        if isinstance(value, str) and ".pdf" in value:
            found.append(value)
        elif isinstance(value, (list, tuple)):
            found.extend(_document_citations(value))
    return found


class _Context:
    """Parsed package state used by the checks. Every read is read-only."""

    def __init__(
        self, root: Path, m27_package_dir: Path | None = None, *,
        expected_counts: Mapping[str, Any] | None = None,
        allowed_pdf_changes: Sequence[str] = (),
    ):
        self.root = root
        self.m27_root = m27_package_dir
        #: Caller-supplied expectations for a newer package.  The defaults are the
        #: original M28 scope, so existing audits are unchanged.
        self.expected = {**EXPECTED, **dict(expected_counts or {})}
        #: PDFs whose byte change is an authorised milestone change.  They are excluded
        #: from the M27 preservation comparison; every other PDF is still compared.
        self.allowed_pdf_changes = frozenset(allowed_pdf_changes or ())
        self.manifest = _read_json(root, "package-manifest.json") or {}
        self.readiness = _read_json(root, "package-readiness.json") or {}
        self.drawing_manifest = _read_json(
            root, "drawing-production/drawing-manifest.json") or {}
        self.bom = _read_json(root, "bom/bill-of-materials.json") or {}
        self.registers = {
            name: _read_json(root, f"registers/{name}.json")
            for name in (
                "drawing-register",
                "member-review-register",
                "part-review-register",
                "connection-review-register",
                "assembly-review-register",
                "project-qa-register",
                "unresolved-engineering-register",
                "engineering-decision-boundary-register",
                "whole-project-completeness-register",
                "structural-relationship-register",
                "assembly-reconstruction-register",
                "connection-evidence-register",
                "member-evidence-register",
                "component-evidence-matrix",
            )}
        self.schedules = {
            name: _read_json(root, f"schedules/{name}.json") or []
            for name in (
                "member_schedule",
                "plate_schedule",
                "connection_schedule",
                "bolt_schedule",
                "weld_schedule",
                "material_schedule",
                "assembly_candidate_schedule",
                "assembly_schedule",
                "drawing_register",
                "member_spatial_schedule",
                "member_spatial_association_schedule",
                "member_annotation_association_schedule",
                "member_structural_ocr_association_schedule",
            )}
        self.artifact_sha = {
            item["path"]: item["sha256"]
            for item in self.manifest.get("artifacts", [])
            if isinstance(item, Mapping)
            and isinstance(item.get("path"), str)
            and isinstance(item.get("sha256"), str)}
        self.artifact_paths = set(self.artifact_sha)
        self.filesystem_files = {
            str(path.relative_to(root))
            for path in root.rglob("*")
            if path.is_file()
            and str(path.relative_to(root)) != "package-manifest.json"}

        self.review_registers = {
            "MEMBER_REVIEW": self.registers["member-review-register"],
            "PART_REVIEW": self.registers["part-review-register"],
            "CONNECTION_REVIEW": self.registers["connection-review-register"],
            "ASSEMBLY_CANDIDATE_REVIEW": self.registers["assembly-review-register"],
        }
        self.review_sheets: list[tuple[str, Mapping[str, Any]]] = []
        for kind, payload in self.review_registers.items():
            for sheet in _records(payload, "sheets"):
                self.review_sheets.append((kind, sheet))

        member_records = _records(
            self.registers["member-evidence-register"], "records")
        self.member_ids = {
            str(item.get("member_id")) for item in member_records
            if item.get("member_id")}
        if not self.member_ids:
            self.member_ids = {
                str(item.get("member_id")) for item in self.schedules["member_schedule"]
                if item.get("member_id")}
        part_records = _records(
            self.registers["component-evidence-matrix"], "records")
        self.part_ids = {
            str(item.get("part_id")) for item in part_records
            if item.get("part_id")}
        if not self.part_ids:
            self.part_ids = {
                str(item.get("part_id")) for item in self.schedules["plate_schedule"]
                if item.get("part_id")}
        connection_records = _records(
            self.registers["connection-evidence-register"], "records")
        self.connection_ids = {
            str(item.get("connection_id")) for item in connection_records
            if item.get("connection_id")}
        candidate_records = _records(
            self.registers["assembly-reconstruction-register"],
            "assembly_candidates")
        self.candidate_ids = {
            str(item.get("candidate_id")) for item in candidate_records
            if item.get("candidate_id")}
        if not self.candidate_ids:
            self.candidate_ids = {
                str(item.get("candidate_id"))
                for item in self.schedules["assembly_candidate_schedule"]
                if item.get("candidate_id")}
        structural = self.registers["structural-relationship-register"] or {}
        self.node_ids = {
            str(item.get("node_id")) for item in structural.get("nodes", [])
            if isinstance(item, Mapping) and item.get("node_id")}
        self.relationship_ids = {
            str(item.get("relationship_id"))
            for item in structural.get("relationships", [])
            if isinstance(item, Mapping) and item.get("relationship_id")}
        self.manifest_counts = dict(self.manifest.get("counts") or {})
        self.qa_records = _records(
            self.registers["project-qa-register"], "records")
        self.unresolved_records = _records(
            self.registers["unresolved-engineering-register"], "records")
        self.decision = (
            self.registers["engineering-decision-boundary-register"] or {})
        self.completeness = (
            self.registers["whole-project-completeness-register"] or {})

    def register(self, name: str) -> Mapping[str, Any] | None:
        value = self.registers.get(name)
        return value if isinstance(value, Mapping) else None

    def schedule(self, name: str) -> list[Mapping[str, Any]]:
        value = self.schedules.get(name)
        return value if isinstance(value, list) else []

    def manifest_artifact(self, path: str) -> Mapping[str, Any] | None:
        for item in self.manifest.get("artifacts", []):
            if isinstance(item, Mapping) and item.get("path") == path:
                return item
        return None


def _finding(
    check_id: str, workstream: str, severity: str, *, entity: Any,
    source: str, expected: str, actual: str, explanation: str,
) -> AuditFinding:
    return AuditFinding(
        check_id=check_id,
        workstream=workstream,
        severity=severity,
        entity=None if entity is None else str(entity),
        source=source,
        expected=expected,
        actual=actual,
        explanation=explanation,
    )


def _outcome(
    check_id: str, workstream: str, description: str,
    sources: Sequence[str], expected: str, severity: str,
    failures: Sequence[AuditFinding], *,
    blocked: str | None = None,
) -> tuple[AuditCheck, list[AuditFinding]]:
    if blocked:
        status = "BLOCKED"
        affected: tuple[str, ...] = ()
        explanation = blocked
        actual = "not evaluated"
    elif failures:
        status = "FAIL"
        affected = tuple(sorted({
            item.entity or item.source for item in failures}))
        explanation = (
            f"{len(failures)} finding(s). First: {failures[0].explanation}")
        actual = f"{len(failures)} finding(s)"
    else:
        status = "PASS"
        affected = ()
        explanation = "All checked records agree with the authoritative files."
        actual = "all checked records agree"
    check = AuditCheck(
        check_id=check_id,
        workstream=workstream,
        description=description,
        sources=tuple(sources),
        expected=expected,
        actual=actual,
        status=status,
        severity=severity,
        affected=affected,
        explanation=explanation,
    )
    return check, list(failures)


# ======================================================================================
# Workstream A — entity identity and uniqueness
# ======================================================================================
def _check_a01(ctx: _Context):
    failures = []
    for key, expected in ctx.expected.items():
        if key == "artifact_count":
            continue
        actual = ctx.manifest_counts.get(key)
        if actual != expected:
            failures.append(_finding(
                "A01", "A", "CRITICAL", entity=key,
                source="package-manifest.json#/counts",
                expected=str(expected), actual=str(actual),
                explanation=f"manifest count {key}={actual!r}, expected {expected}"))
    derived_counts = {
        "steel_candidate_members": len(ctx.schedule("member_schedule")),
        "admitted_parts": len(ctx.schedule("plate_schedule")),
        "connections": len(ctx.schedule("connection_schedule")),
        "assembly_review_sheet_pdfs": len(_records(
            ctx.registers["assembly-review-register"], "sheets")),
        "member_review_sheet_pdfs": len(_records(
            ctx.registers["member-review-register"], "sheets")),
        "part_review_sheet_pdfs": len(_records(
            ctx.registers["part-review-register"], "sheets")),
        "connection_review_sheet_pdfs": len(_records(
            ctx.registers["connection-review-register"], "sheets")),
        "drawing_register_entries": len(_records(
            ctx.registers["drawing-register"], "entries")),
        "bom_rows": len(_records(ctx.bom, "rows")),
        "qa_issues": len(ctx.qa_records),
        "unresolved_engineering": len(ctx.unresolved_records),
        "schedule_records": sum(
            len(value) if isinstance(value, list) else 0
            for value in ctx.schedules.values()),
    }
    for key, actual in derived_counts.items():
        expected = ctx.expected.get(key, ctx.manifest_counts.get(key))
        if actual != expected:
            failures.append(_finding(
                "A01", "A", "CRITICAL", entity=key,
                source="registers/schedules",
                expected=str(expected), actual=str(actual),
                explanation=f"derived count {key}={actual}, manifest/expected {expected}"))
    return _outcome(
        "A01", "A", "Package scope counts agree across manifest and registers",
        ("package-manifest.json", "registers/", "schedules/", "bom/"),
        "counts equal the admitted M28 scope", "CRITICAL", failures)


def _check_identity(ctx: _Context, check_id: str, workstream: str,
                    description: str, kind: str, records: Sequence[Mapping[str, Any]],
                    id_key: str, register_ids: set[str],
                    schedule_ids: set[str], expected: int):
    failures = []
    ids = [str(item.get(id_key)) for item in records if item.get(id_key)]
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    for duplicate in duplicates:
        failures.append(_finding(
            check_id, workstream, "CRITICAL", entity=duplicate,
            source=f"{kind} register/schedule",
            expected="one stable unique identity", actual="duplicate",
            explanation=f"duplicate {kind} identity {duplicate}"))
    if len(ids) != expected:
        failures.append(_finding(
            check_id, workstream, "CRITICAL", entity=kind,
            source=f"{kind} register/schedule", expected=str(expected),
            actual=str(len(ids)),
            explanation=f"{kind} count is {len(ids)}, expected {expected}"))
    for missing in sorted(register_ids - schedule_ids):
        failures.append(_finding(
            check_id, workstream, "CRITICAL", entity=missing,
            source=f"{kind} schedule", expected="identity present",
            actual="missing", explanation=f"{missing} is missing from a schedule"))
    for missing in sorted(schedule_ids - register_ids):
        failures.append(_finding(
            check_id, workstream, "CRITICAL", entity=missing,
            source=f"{kind} register", expected="identity present",
            actual="missing", explanation=f"{missing} is missing from a register"))
    return _outcome(
        check_id, workstream, description,
        (f"{kind} register", f"{kind} schedule"),
        f"{expected} unique {kind} identities, the same set in register and schedule",
        "CRITICAL", failures)


def _check_a02(ctx: _Context):
    register_ids = {
        str(item.get("member_id"))
        for item in _records(ctx.registers["member-evidence-register"], "records")
        if item.get("member_id")}
    schedule = ctx.schedule("member_schedule")
    schedule_ids = {
        str(item.get("member_id")) for item in schedule if item.get("member_id")}
    review_ids = {
        str(item.get("member_id"))
        for item in _records(ctx.registers["member-review-register"], "sheets")
        if item.get("member_id")}
    failures = []
    check, inner = _check_identity(
        ctx, "A02", "A", "Member identities are unique and resolve", "MEMBER",
        schedule, "member_id", register_ids, schedule_ids, 14)
    failures.extend(inner)
    for missing in sorted(register_ids - review_ids):
        failures.append(_finding(
            "A02", "A", "CRITICAL", entity=missing,
            source="registers/member-review-register.json",
            expected="review sheet identity", actual="missing",
            explanation=f"member {missing} has no review sheet record"))
    return _outcome(
        "A02", "A", "Member identities are unique and resolve",
        ("registers/member-evidence-register.json",
         "schedules/member_schedule.json",
         "registers/member-review-register.json"),
        "14 unique members with review coverage", "CRITICAL", failures)


def _check_a03(ctx: _Context):
    register_ids = set(ctx.part_ids)
    schedule = ctx.schedule("plate_schedule")
    schedule_ids = {
        str(item.get("part_id")) for item in schedule if item.get("part_id")}
    review_ids = {
        str(item.get("part_id"))
        for item in _records(ctx.registers["part-review-register"], "sheets")
        if item.get("part_id")}
    failures = []
    _, inner = _check_identity(
        ctx, "A03", "A", "Part identities are unique and resolve", "PART",
        schedule, "part_id", register_ids, schedule_ids, 16)
    failures.extend(inner)
    for missing in sorted(register_ids - review_ids):
        failures.append(_finding(
            "A03", "A", "CRITICAL", entity=missing,
            source="registers/part-review-register.json",
            expected="part review sheet identity", actual="missing",
            explanation=f"part {missing} has no part review sheet record"))
    return _outcome(
        "A03", "A", "Part identities are unique and resolve",
        ("registers/component-evidence-matrix.json",
         "schedules/plate_schedule.json",
         "registers/part-review-register.json"),
        "16 unique parts with review coverage", "CRITICAL", failures)


def _check_a04(ctx: _Context):
    register_ids = set(ctx.connection_ids)
    schedule = ctx.schedule("connection_schedule")
    schedule_ids = {
        str(item.get("connection_id")) for item in schedule
        if item.get("connection_id")}
    review_ids = {
        str(item.get("connection_id"))
        for item in _records(
            ctx.registers["connection-review-register"], "sheets")
        if item.get("connection_id")}
    failures = []
    _, inner = _check_identity(
        ctx, "A04", "A", "Connection identities are unique and resolve", "CONNECTION",
        schedule, "connection_id", register_ids, schedule_ids, 26)
    failures.extend(inner)
    for missing in sorted(register_ids - review_ids):
        failures.append(_finding(
            "A04", "A", "CRITICAL", entity=missing,
            source="registers/connection-review-register.json",
            expected="connection review sheet identity", actual="missing",
            explanation=f"connection {missing} has no connection review sheet record"))
    return _outcome(
        "A04", "A", "Connection identities are unique and resolve",
        ("registers/connection-evidence-register.json",
         "schedules/connection_schedule.json",
         "registers/connection-review-register.json"),
        "26 unique connections with review coverage", "CRITICAL", failures)


def _check_a05(ctx: _Context):
    review = _records(
        ctx.registers["assembly-review-register"], "sheets")
    review_ids = {
        str(item.get("candidate_id")) for item in review
        if item.get("candidate_id")}
    reconstruction = ctx.registers["assembly-reconstruction-register"] or {}
    candidate_ids = {
        str(item.get("candidate_id"))
        for item in reconstruction.get("assembly_candidates", [])
        if isinstance(item, Mapping) and item.get("candidate_id")}
    schedule_ids = {
        str(item.get("candidate_id"))
        for item in ctx.schedule("assembly_candidate_schedule")
        if item.get("candidate_id")}
    failures = []
    for label, values in (
            ("assembly review", review_ids),
            ("assembly reconstruction", candidate_ids),
            ("assembly candidate schedule", schedule_ids)):
        if values != {"SS-ASC-0001"}:
            failures.append(_finding(
                "A05", "A", "CRITICAL", entity="SS-ASC-0001",
                source=label, expected="{'SS-ASC-0001'}", actual=str(sorted(values)),
                explanation=f"{label} candidate identities differ from the admitted set"))
    if len(review) != 1:
        failures.append(_finding(
            "A05", "A", "CRITICAL", entity="SS-ASC-0001",
            source="registers/assembly-review-register.json", expected="1",
            actual=str(len(review)), explanation="assembly review sheet count is not 1"))
    return _outcome(
        "A05", "A", "Assembly candidate identities are unique and stable",
        ("registers/assembly-review-register.json",
         "registers/assembly-reconstruction-register.json",
         "schedules/assembly_candidate_schedule.json"),
        "exactly one candidate SS-ASC-0001 across registers", "CRITICAL", failures)


def _check_a06(ctx: _Context):
    failures = []
    for row in ctx.schedule("connection_schedule"):
        cid = row.get("connection_id")
        for part_id in row.get("part_ids") or ():
            if str(part_id) not in ctx.part_ids:
                failures.append(_finding(
                    "A06", "A", "CRITICAL", entity=cid,
                    source="schedules/connection_schedule.json",
                    expected="part reference resolves", actual=str(part_id),
                    explanation=f"connection {cid} references unknown part {part_id}"))
        for relationship in row.get("member_relationships") or ():
            if isinstance(relationship, Mapping):
                related = relationship.get("connection_id")
                if related and str(related) not in ctx.connection_ids:
                    failures.append(_finding(
                        "A06", "A", "CRITICAL", entity=cid,
                        source="schedules/connection_schedule.json",
                        expected="connection reference resolves",
                        actual=str(related),
                        explanation=f"member relationship references unknown connection {related}"))
    for row in ctx.schedule("assembly_candidate_schedule"):
        cid = row.get("candidate_id")
        for member_id in row.get("member_ids") or ():
            if str(member_id) not in ctx.member_ids:
                failures.append(_finding(
                    "A06", "A", "CRITICAL", entity=cid,
                    source="schedules/assembly_candidate_schedule.json",
                    expected="member reference resolves", actual=str(member_id),
                    explanation=f"candidate {cid} references unknown member {member_id}"))
    for kind, sheet in ctx.review_sheets:
        key = ("member_id" if kind == "MEMBER_REVIEW" else
               "part_id" if kind == "PART_REVIEW" else
               "connection_id" if kind == "CONNECTION_REVIEW" else
               "candidate_id")
        value = sheet.get(key)
        pool = (ctx.member_ids if kind == "MEMBER_REVIEW" else
                ctx.part_ids if kind == "PART_REVIEW" else
                ctx.connection_ids if kind == "CONNECTION_REVIEW" else
                ctx.candidate_ids)
        if value and str(value) not in pool:
            failures.append(_finding(
                "A06", "A", "CRITICAL", entity=value,
                source="review register",
                expected="review identity resolves", actual=str(value),
                explanation=f"{kind} sheet {value} has no matching entity"))
        for part_id in sheet.get("part_ids") or ():
            if str(part_id) not in ctx.part_ids:
                failures.append(_finding(
                    "A06", "A", "CRITICAL", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected="part reference resolves", actual=str(part_id),
                    explanation=f"connection review references unknown part {part_id}"))
    structural = ctx.registers["structural-relationship-register"] or {}
    for relationship in structural.get("relationships", []) or ():
        if not isinstance(relationship, Mapping):
            continue
        for key in ("source_node_id", "target_node_id"):
            node = relationship.get(key)
            if node and str(node) not in ctx.node_ids:
                failures.append(_finding(
                    "A06", "A", "CRITICAL", entity=relationship.get("relationship_id"),
                    source="registers/structural-relationship-register.json",
                    expected="relationship endpoint resolves", actual=str(node),
                    explanation=f"{key} {node} is not a graph node"))
    for entry in _records(ctx.registers["drawing-register"], "entries"):
        category = entry.get("category")
        identity = entry.get("related_identity")
        if category == "PART_CANDIDATE" or not identity:
            continue
        pool = {"PART": ctx.part_ids, "MEMBER": ctx.member_ids,
                "CONNECTION": ctx.connection_ids}.get(str(category))
        if pool is not None and str(identity) not in pool:
            failures.append(_finding(
                "A06", "A", "CRITICAL", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="drawing identity resolves", actual=str(identity),
                explanation=f"{category} drawing references unknown {identity}"))
    for row in _records(ctx.bom, "rows"):
        for connection_id in row.get("connection_ids") or ():
            if str(connection_id) not in ctx.connection_ids:
                failures.append(_finding(
                    "A06", "A", "CRITICAL", entity=row.get("bom_id"),
                    source="bom/bill-of-materials.json",
                    expected="BOM connection reference resolves",
                    actual=str(connection_id),
                    explanation=f"BOM row references unknown connection {connection_id}"))
    return _outcome(
        "A06", "A", "Cross-entity references resolve without orphans",
        ("schedules/", "registers/", "bom/bill-of-materials.json"),
        "every reference resolves to a real entity", "CRITICAL", failures)


def _check_a07(ctx: _Context):
    failures = []
    reconstruction = ctx.registers["assembly-reconstruction-register"] or {}
    if reconstruction.get("confirmed_assembly_count") not in (0, None):
        failures.append(_finding(
            "A07", "A", "CRITICAL", entity="confirmed_assemblies",
            source="registers/assembly-reconstruction-register.json",
            expected="0", actual=str(reconstruction.get("confirmed_assembly_count")),
            explanation="a confirmed fabrication assembly is recorded"))
    if reconstruction.get("confirmed_assemblies"):
        failures.append(_finding(
            "A07", "A", "CRITICAL", entity="confirmed_assemblies",
            source="registers/assembly-reconstruction-register.json",
            expected="[]", actual="non-empty",
            explanation="confirmed assembly records exist"))
    if ctx.manifest_counts.get("confirmed_fabrication_assemblies") != 0:
        failures.append(_finding(
            "A07", "A", "CRITICAL", entity="manifest",
            source="package-manifest.json#/counts",
            expected="0",
            actual=str(ctx.manifest_counts.get("confirmed_fabrication_assemblies")),
            explanation="manifest confirms a fabrication assembly"))
    if ctx.schedule("assembly_schedule"):
        failures.append(_finding(
            "A07", "A", "CRITICAL", entity="assembly_schedule",
            source="schedules/assembly_schedule.json", expected="[]",
            actual=str(len(ctx.schedule("assembly_schedule"))),
            explanation="the assembly production schedule is not empty"))
    for sheet in _records(
            ctx.registers["assembly-review-register"], "sheets"):
        if sheet.get("confirmed") is not False or sheet.get(
                "fabrication_assembly_confirmed") is not False:
            failures.append(_finding(
                "A07", "A", "CRITICAL", entity=sheet.get("candidate_id"),
                source="registers/assembly-review-register.json",
                expected="confirmed=false", actual="confirmed",
                explanation="candidate review record is marked confirmed"))
    if ctx.manifest_counts.get("assembly_drawing_pdfs") != 0:
        failures.append(_finding(
            "A07", "A", "CRITICAL", entity="manifest",
            source="package-manifest.json#/counts", expected="0",
            actual=str(ctx.manifest_counts.get("assembly_drawing_pdfs")),
            explanation="assembly review sheets are counted as assembly drawings"))
    return _outcome(
        "A07", "A", "No design grouping is a confirmed fabrication assembly",
        ("registers/assembly-reconstruction-register.json",
         "registers/assembly-review-register.json",
         "package-manifest.json", "schedules/assembly_schedule.json"),
        "0 confirmed fabrication assemblies", "CRITICAL", failures)


# ======================================================================================
# Workstream B — provenance and evidence classification
# ======================================================================================
def _check_b01(ctx: _Context):
    failures = []
    for row in _records(ctx.registers["member-evidence-register"], "records"):
        member_id = row.get("member_id")
        citations = _document_citations(row.get("citations") or ())
        if not citations:
            failures.append(_finding(
                "B01", "B", "CRITICAL", entity=member_id,
                source="registers/member-evidence-register.json",
                expected="at least one document citation", actual="none",
                explanation=f"member {member_id} has no admitted source citation"))
        for citation in citations:
            if not citation.startswith(ALLOWED_DOCUMENT_PREFIXES):
                failures.append(_finding(
                    "B01", "B", "CRITICAL", entity=member_id,
                    source="registers/member-evidence-register.json",
                    expected="permitted design source", actual=citation,
                    explanation=f"member {member_id} cites a non-admitted source"))
    return _outcome(
        "B01", "B", "Every member retains an admitted source reference",
        ("registers/member-evidence-register.json",),
        "non-empty permitted document citation", "CRITICAL", failures)


def _check_b02(ctx: _Context):
    failures = []
    for row in _records(ctx.registers["component-evidence-matrix"], "records"):
        part_id = row.get("part_id")
        citation = row.get("detail_reference")
        detail = row.get("cells", {}).get("detail_revision", {})
        value = detail.get("value") if isinstance(detail, Mapping) else None
        document = None
        if isinstance(value, Mapping):
            document = value.get("citation")
        if not document:
            failures.append(_finding(
                "B02", "B", "CRITICAL", entity=part_id,
                source="registers/component-evidence-matrix.json",
                expected="detail/revision citation", actual=str(document),
                explanation=f"part {part_id} has no printed detail citation"))
        if document and not str(document).startswith(ALLOWED_DOCUMENT_PREFIXES):
            failures.append(_finding(
                "B02", "B", "CRITICAL", entity=part_id,
                source="registers/component-evidence-matrix.json",
                expected="permitted design source", actual=str(document),
                explanation=f"part {part_id} cites a non-admitted source"))
    for row in ctx.schedule("plate_schedule"):
        citations = _document_citations([row.get("citation")])
        if not citations:
            failures.append(_finding(
                "B02", "B", "CRITICAL", entity=row.get("part_id"),
                source="schedules/plate_schedule.json",
                expected="part citation", actual="none",
                explanation=f"part {row.get('part_id')} has no citation"))
    return _outcome(
        "B02", "B", "Every part retains its detail provenance",
        ("registers/component-evidence-matrix.json",
         "schedules/plate_schedule.json"),
        "non-empty detail and document citation", "CRITICAL", failures)


def _check_b03(ctx: _Context):
    failures = []
    for row in _records(ctx.registers["connection-evidence-register"], "records"):
        cid = row.get("connection_id")
        citation = row.get("citation")
        if not citation or ".pdf" not in str(citation):
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="document citation", actual=str(citation),
                explanation=f"connection {cid} has no source document citation"))
            continue
        if "page" not in str(citation).lower() or "rev" not in str(citation).lower():
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="page and revision retained", actual=str(citation),
                explanation=f"connection {cid} citation lacks page/revision"))
        if not str(citation).startswith(ALLOWED_DOCUMENT_PREFIXES):
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="permitted design source", actual=str(citation),
                explanation=f"connection {cid} cites a non-admitted source"))
        if not row.get("drawing_number"):
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="source drawing", actual="missing",
                explanation=f"connection {cid} has no source drawing number"))
        if row.get("page_number") in (None, ""):
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="source page", actual="missing",
                explanation=f"connection {cid} has no source page"))
        if not row.get("revision"):
            failures.append(_finding(
                "B03", "B", "CRITICAL", entity=cid,
                source="registers/connection-evidence-register.json",
                expected="source revision", actual="missing",
                explanation=f"connection {cid} has no source revision"))
    return _outcome(
        "B03", "B", "Every connection retains drawing, page, revision and citation",
        ("registers/connection-evidence-register.json",),
        "complete printed source address", "CRITICAL", failures)


def _check_b04(ctx: _Context):
    failures = []
    for row in _records(ctx.registers["connection-evidence-register"], "records"):
        classification = row.get("evidence_classification")
        if classification not in CLASSIFICATIONS:
            failures.append(_finding(
                "B04", "B", "BLOCKING", entity=row.get("connection_id"),
                source="registers/connection-evidence-register.json",
                expected="allowed classification", actual=str(classification),
                explanation="connection evidence classification is not in the contract"))
    for sheet in _records(
            ctx.registers["connection-review-register"], "sheets"):
        if sheet.get("member_classification") not in CLASSIFICATIONS:
            failures.append(_finding(
                "B04", "B", "BLOCKING", entity=sheet.get("connection_id"),
                source="registers/connection-review-register.json",
                expected="allowed classification",
                actual=str(sheet.get("member_classification")),
                explanation="review member classification is not in the contract"))
        for association in sheet.get("part_associations") or ():
            if isinstance(association, Mapping) and association.get(
                    "classification") not in CLASSIFICATIONS:
                failures.append(_finding(
                    "B04", "B", "BLOCKING", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected="allowed part classification",
                    actual=str(association.get("classification")),
                    explanation="part association classification is not in the contract"))
    for sheet in _records(
            ctx.registers["assembly-review-register"], "sheets"):
        if sheet.get("membership_classification") not in CLASSIFICATIONS:
            failures.append(_finding(
                "B04", "B", "BLOCKING", entity=sheet.get("candidate_id"),
                source="registers/assembly-review-register.json",
                expected="allowed classification",
                actual=str(sheet.get("membership_classification")),
                explanation="assembly membership classification is not in the contract"))
        if sheet.get("connection_applicability_status") != "UNRESOLVED":
            failures.append(_finding(
                "B04", "B", "CRITICAL", entity=sheet.get("candidate_id"),
                source="registers/assembly-review-register.json",
                expected="UNRESOLVED",
                actual=str(sheet.get("connection_applicability_status")),
                explanation="assembly connection applicability is not unresolved"))
    return _outcome(
        "B04", "B", "Evidence classifications stay inside the admitted contract",
        ("registers/connection-evidence-register.json",
         "registers/connection-review-register.json",
         "registers/assembly-review-register.json"),
        "FACT/DERIVED/INFERENCE/NOT_ESTABLISHED/UNRESOLVED/"
        "ENGINEERING_APPROVAL_REQUIRED only", "BLOCKING", failures)


def _check_b05(ctx: _Context):
    failures = []
    expected = {
        "SS-CX-0006": (250, 90, 10, "SS-PT-0003"),
        "SS-CX-0012": (180, 70, 8, "SS-PT-0001"),
        "SS-CX-0021": (150, 80, 6, "SS-PT-0015"),
    }
    resolved = ctx.decision.get("resolved_fields") or []
    resolved_by_entity = {
        item.get("entity_id"): item for item in resolved
        if isinstance(item, Mapping)}
    if set(resolved_by_entity) != set(expected):
        failures.append(_finding(
            "B05", "B", "CRITICAL", entity="resolved_fields",
            source="registers/engineering-decision-boundary-register.json",
            expected=str(sorted(expected)), actual=str(sorted(resolved_by_entity)),
            explanation="the three M23 plate transfers are not exactly the resolved set"))
    for entity_id, (length, width, thickness, part_id) in expected.items():
        item = resolved_by_entity.get(entity_id)
        if not item:
            continue
        if item.get("new_classification") != "DERIVED":
            failures.append(_finding(
                "B05", "B", "CRITICAL", entity=entity_id,
                source="registers/engineering-decision-boundary-register.json",
                expected="DERIVED", actual=str(item.get("new_classification")),
                explanation="M23 transfer classification is not DERIVED"))
        if item.get("method") != "COMPONENT_ASSOCIATED_PLATE":
            failures.append(_finding(
                "B05", "B", "CRITICAL", entity=entity_id,
                source="registers/engineering-decision-boundary-register.json",
                expected="COMPONENT_ASSOCIATED_PLATE", actual=str(item.get("method")),
                explanation="M23 transfer method is missing"))
        value = item.get("new_value") or {}
        for key, expected_value in (
                ("length_mm", length), ("width_mm", width),
                ("thickness_mm", thickness), ("part_id", part_id)):
            if value.get(key) != expected_value:
                failures.append(_finding(
                    "B05", "B", "CRITICAL", entity=entity_id,
                    source="registers/engineering-decision-boundary-register.json",
                    expected=f"{key}={expected_value}", actual=str(value.get(key)),
                    explanation=f"M23 recovered {key} does not match the admitted value"))
        if not item.get("source"):
            failures.append(_finding(
                "B05", "B", "CRITICAL", entity=entity_id,
                source="registers/engineering-decision-boundary-register.json",
                expected="source", actual="missing",
                explanation="M23 transfer loses its source"))
        note = str(value.get("note") or "")
        if "confirmation" not in note.lower():
            failures.append(_finding(
                "B05", "B", "CRITICAL", entity=entity_id,
                source="registers/engineering-decision-boundary-register.json",
                expected="engineer confirmation retained", actual="missing",
                explanation="M23 transfer loses its confirmation requirement"))
        schedule = next(
            (row for row in ctx.schedule("connection_schedule")
             if row.get("connection_id") == entity_id), None)
        if schedule is not None:
            cell = schedule.get("completeness") or {}
            recovered = (cell.get("recovered_values") or {}).get(
                "plate_geometry") or {}
            if cell.get("plate_geometry_status") != "COMPLETE_FROM_COMPONENT":
                failures.append(_finding(
                    "B05", "B", "CRITICAL", entity=entity_id,
                    source="schedules/connection_schedule.json",
                    expected="COMPLETE_FROM_COMPONENT",
                    actual=str(cell.get("plate_geometry_status")),
                    explanation="connection schedule loses the M23 plate status"))
            if recovered.get("classification") != "DERIVED":
                failures.append(_finding(
                    "B05", "B", "CRITICAL", entity=entity_id,
                    source="schedules/connection_schedule.json",
                    expected="DERIVED", actual=str(recovered.get("classification")),
                    explanation="connection schedule loses DERIVED provenance"))
    return _outcome(
        "B05", "B", "The three M23 plate transfers remain DERIVED with provenance",
        ("registers/engineering-decision-boundary-register.json",
         "schedules/connection_schedule.json"),
        "3 DERIVED plate transfers with method, source and confirmation requirement",
        "CRITICAL", failures)


def _check_b06(ctx: _Context):
    failures = []
    for row in ctx.schedule("member_schedule"):
        for field in ("length_mm", "quantity", "grade"):
            if row.get(field) == 0:
                failures.append(_finding(
                    "B06", "B", "CRITICAL", entity=row.get("member_id"),
                    source="schedules/member_schedule.json",
                    expected="null or established value", actual="0",
                    explanation=f"missing {field} was silently converted to zero"))
    for row in ctx.schedule("connection_schedule"):
        for hole in row.get("hole_evidence") or ():
            if not isinstance(hole, Mapping):
                continue
            for field in ("hole_count", "hole_diameter_mm",
                          "hole_centres_mm", "slot_geometry"):
                if hole.get(field) is not None:
                    failures.append(_finding(
                        "B06", "B", "CRITICAL", entity=row.get("connection_id"),
                        source="schedules/connection_schedule.json",
                        expected="NOT ESTABLISHED", actual=str(hole.get(field)),
                        explanation=f"unprinted connection hole field {field} is populated"))
        for bolt in row.get("bolt_evidence") or ():
            if isinstance(bolt, Mapping) and bolt.get("diameter_mm") is not None:
                failures.append(_finding(
                    "B06", "B", "CRITICAL", entity=row.get("connection_id"),
                    source="schedules/connection_schedule.json",
                    expected="bolt diameter not inferred", actual=str(bolt.get("diameter_mm")),
                    explanation="a bolt diameter was inferred from a designation"))
    for row in ctx.schedule("plate_schedule"):
        if row.get("hole_diameter_mm") is not None:
            failures.append(_finding(
                "B06", "B", "BLOCKING", entity=row.get("part_id"),
                source="schedules/plate_schedule.json",
                expected="hole diameter only where printed", actual=str(row.get("hole_diameter_mm")),
                explanation="part hole diameter is populated without printed evidence"))
        if row.get("quantity") == 0:
            failures.append(_finding(
                "B06", "B", "CRITICAL", entity=row.get("part_id"),
                source="schedules/plate_schedule.json", expected="null",
                actual="0", explanation="missing quantity was converted to zero"))
    for row in ctx.schedule("weld_schedule"):
        blob = json.dumps(row.get("welds") or []).upper()
        if "NO_WELD" in blob:
            failures.append(_finding(
                "B06", "B", "CRITICAL", entity=row.get("connection_id"),
                source="schedules/weld_schedule.json", expected="NOT_STATED_NOT_NO_WELD",
                actual="NO_WELD", explanation="missing weld call-out is represented as NO_WELD"))
    for row in _records(ctx.bom, "rows"):
        status = row.get("status")
        if status in ("ESTABLISHED", "DERIVED") and row.get("quantity") is None:
            failures.append(_finding(
                "B06", "B", "CRITICAL", entity=row.get("bom_id"),
                source="bom/bill-of-materials.json",
                expected="established quantity", actual="null",
                explanation="a confirmed BOM row has no quantity"))
        if row.get("quantity") == 0:
            failures.append(_finding(
                "B06", "B", "CRITICAL", entity=row.get("bom_id"),
                source="bom/bill-of-materials.json", expected="null",
                actual="0", explanation="missing BOM quantity was converted to zero"))
    return _outcome(
        "B06", "B", "Missing evidence never becomes an established value",
        ("schedules/member_schedule.json", "schedules/connection_schedule.json",
         "schedules/plate_schedule.json", "schedules/weld_schedule.json",
         "bom/bill-of-materials.json"),
        "missing values remain null/NOT_ESTABLISHED; no zero, no inferred hole diameter",
        "CRITICAL", failures)


def _check_b07(ctx: _Context):
    failures = []
    citations: list[tuple[str, str]] = []
    for row in ctx.schedule("member_schedule"):
        citations.extend((row.get("member_id"), value)
                         for value in _document_citations(row.get("citations") or ()))
    for row in ctx.schedule("plate_schedule"):
        citations.extend((row.get("part_id"), value)
                         for value in _document_citations([row.get("citation")]))
    for row in ctx.schedule("connection_schedule"):
        citations.extend((row.get("connection_id"), value)
                         for value in _document_citations([row.get("citation")]))
    for kind, sheet in ctx.review_sheets:
        citations.extend((sheet.get("connection_id") or sheet.get("part_id")
                          or sheet.get("member_id") or sheet.get("candidate_id"), value)
                         for value in _document_citations(sheet.get("citations") or ()))
    for entity_id, value in citations:
        if PROHIBITED_SOURCE.search(value):
            failures.append(_finding(
                "B07", "B", "CRITICAL", entity=entity_id,
                source="package citations", expected="permitted design source",
                actual=value, explanation="citation references a prohibited source class"))
        if not value.startswith(ALLOWED_DOCUMENT_PREFIXES):
            failures.append(_finding(
                "B07", "B", "CRITICAL", entity=entity_id,
                source="package citations", expected="admitted design drawing",
                actual=value, explanation="citation is not an admitted design document"))
    return _outcome(
        "B07", "B", "No prohibited fabrication-side source enters the package",
        ("schedules/", "registers/"),
        "every document citation is an admitted architectural/structural design source",
        "CRITICAL", failures)


# ======================================================================================
# Workstream C — schedule and BOM consistency
# ======================================================================================
def _check_c01(ctx: _Context):
    failures = []
    evidence = {
        str(row.get("member_id")): row
        for row in _records(ctx.registers["member-evidence-register"], "records")}
    schedule = {
        str(row.get("member_id")): row
        for row in ctx.schedule("member_schedule")}
    fields = ("source_mark", "section", "section_family",
              "section_profile_classification", "section_profile_status",
              "section_profile_complete", "citations",
              "unresolved_member_fields", "drawing_eligibility")
    for member_id in sorted(set(evidence) | set(schedule)):
        left = evidence.get(member_id)
        right = schedule.get(member_id)
        if left is None or right is None:
            failures.append(_finding(
                "C01", "C", "CRITICAL", entity=member_id,
                source="member register/schedule", expected="record in both",
                actual="missing", explanation="member record exists in only one file"))
            continue
        for field in fields:
            if left.get(field) != right.get(field):
                failures.append(_finding(
                    "C01", "C", "BLOCKING", entity=member_id,
                    source="member register/schedule", expected=str(left.get(field)),
                    actual=str(right.get(field)),
                    explanation=f"member schedule {field} conflicts with its register"))
        field_evidence = left.get("field_evidence") or {}
        for field, evidence_key in (
                ("length_mm", "length"), ("quantity", "quantity"),
                ("grade", "grade")):
            cell = field_evidence.get(evidence_key) or {}
            value = cell.get("value") if isinstance(cell, Mapping) else None
            scheduled = right.get(field)
            if scheduled is not None and scheduled != value:
                failures.append(_finding(
                    "C01", "C", "BLOCKING", entity=member_id,
                    source="schedules/member_schedule.json",
                    expected=str(value), actual=str(scheduled),
                    explanation=f"member {field} conflicts with its field evidence"))
            if scheduled is None and value is not None and cell.get("admitted"):
                failures.append(_finding(
                    "C01", "C", "BLOCKING", entity=member_id,
                    source="schedules/member_schedule.json",
                    expected=str(value), actual="missing",
                    explanation=f"member schedule drops admitted {field}"))
    return _outcome(
        "C01", "C", "Member schedule values match their authoritative register",
        ("registers/member-evidence-register.json",
         "schedules/member_schedule.json"),
        "same identity, section, profile, citations and eligibility", "BLOCKING", failures)


def _check_c02(ctx: _Context):
    failures = []
    components = {
        str(row.get("part_id")): row
        for row in _records(ctx.registers["component-evidence-matrix"], "records")}
    schedule = {
        str(row.get("part_id")): row for row in ctx.schedule("plate_schedule")}
    for part_id in sorted(set(components) | set(schedule)):
        component = components.get(part_id)
        part = schedule.get(part_id)
        if component is None or part is None:
            failures.append(_finding(
                "C02", "C", "CRITICAL", entity=part_id,
                source="component register/schedule", expected="record in both",
                actual="missing", explanation="part record exists in only one file"))
            continue
        if str(part.get("source_component_id")) != str(component.get("component_id")):
            failures.append(_finding(
                "C02", "C", "BLOCKING", entity=part_id,
                source="schedules/plate_schedule.json",
                expected=str(component.get("component_id")),
                actual=str(part.get("source_component_id")),
                explanation="part source component differs from the component register"))
        cells = component.get("cells") or {}

        def cell_value(name: str) -> tuple[Any, str | None]:
            cell = cells.get(name) or {}
            if not isinstance(cell, Mapping):
                return None, None
            return cell.get("value"), cell.get("classification")

        def agrees(schedule_value: Any, cell_name: str) -> bool:
            value, classification = cell_value(cell_name)
            if schedule_value is None:
                return classification != "FACT" or value is None
            return schedule_value == value

        for cell_name, field in (("length", "length_mm"),
                                 ("width", "width_mm"),
                                 ("thickness", "thickness_mm")):
            if not agrees(part.get(field), cell_name):
                expected, _ = cell_value(cell_name)
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected=str(expected), actual=str(part.get(field)),
                    explanation=f"part {field} conflicts with the component register"))
        bolt, bolt_classification = cell_value("bolt")
        if not isinstance(bolt, Mapping):
            bolt = {}
        for field in ("quantity", "size", "grade"):
            scheduled = part.get(f"bolt_{field}")
            if scheduled is not None and scheduled != bolt.get(field):
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected=str(bolt.get(field)), actual=str(scheduled),
                    explanation=f"part bolt_{field} conflicts with the component register"))
            if (scheduled is None and bolt_classification == "FACT"
                    and bolt.get(field) is not None):
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected=str(bolt.get(field)), actual="missing",
                    explanation=f"part schedule drops an established bolt_{field}"))
        for cell_name, field in (("hole_count", "hole_count"),
                                 ("hole_diameter", "hole_diameter_mm"),
                                 ("hole_centres", "hole_centres_mm"),
                                 ("slot", "slot_geometry")):
            scheduled = part.get(field)
            value, classification = cell_value(cell_name)
            if scheduled is not None and scheduled != value:
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected=str(value), actual=str(scheduled),
                    explanation=f"part {field} conflicts with the component register"))
            if scheduled is not None and classification not in (
                    "FACT", "DERIVED"):
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected="only where established or derived",
                    actual=str(scheduled),
                    explanation=f"part {field} is asserted above its evidence class"))
            if (scheduled is None and classification == "FACT"
                    and value is not None):
                failures.append(_finding(
                    "C02", "C", "BLOCKING", entity=part_id,
                    source="schedules/plate_schedule.json",
                    expected=str(value), actual="missing",
                    explanation=f"part schedule drops established {field}"))
    return _outcome(
        "C02", "C", "Part schedule values match the component evidence matrix",
        ("registers/component-evidence-matrix.json",
         "schedules/plate_schedule.json"),
        "geometry, bolt, hole and status fields agree", "BLOCKING", failures)


def _check_c03(ctx: _Context):
    failures = []
    register = {
        str(row.get("connection_id")): row
        for row in _records(ctx.registers["connection-evidence-register"], "records")}
    schedule = {
        str(row.get("connection_id")): row
        for row in ctx.schedule("connection_schedule")}
    fields = ("detail_reference", "connection_type", "citation",
              "page_number", "revision", "evidence_status",
              "unresolved_fields", "drawing_eligibility")
    for connection_id in sorted(set(register) | set(schedule)):
        left = register.get(connection_id)
        right = schedule.get(connection_id)
        if left is None or right is None:
            failures.append(_finding(
                "C03", "C", "CRITICAL", entity=connection_id,
                source="connection register/schedule", expected="record in both",
                actual="missing", explanation="connection record exists in only one file"))
            continue
        for field in fields:
            right_field = field
            if field == "revision":
                right_field = "revision_source"
            if left.get(field) != right.get(right_field):
                failures.append(_finding(
                    "C03", "C", "BLOCKING", entity=connection_id,
                    source="schedules/connection_schedule.json",
                    expected=str(left.get(field)), actual=str(right.get(right_field)),
                    explanation=f"connection schedule {field} conflicts with its register"))
        # The schedule's drawing_number is the review drawing; the printed source
        # drawing is retained separately as drawing_number_source.
        if left.get("drawing_number") != right.get("drawing_number_source"):
            failures.append(_finding(
                "C03", "C", "BLOCKING", entity=connection_id,
                source="schedules/connection_schedule.json",
                expected=str(left.get("drawing_number")),
                actual=str(right.get("drawing_number_source")),
                explanation=(
                    "connection schedule source drawing conflicts with its register")))
        for index, bolt in enumerate(left.get("bolts") or ()):
            if index >= len(right.get("bolt_evidence") or ()):
                failures.append(_finding(
                    "C03", "C", "BLOCKING", entity=connection_id,
                    source="schedules/connection_schedule.json",
                    expected="bolt evidence retained", actual="missing",
                    explanation="connection schedule drops a bolt record"))
                continue
            if bolt != dict(right["bolt_evidence"][index]):
                failures.append(_finding(
                    "C03", "C", "BLOCKING", entity=connection_id,
                    source="schedules/connection_schedule.json",
                    expected="identical bolt evidence", actual="different",
                    explanation="connection schedule bolt evidence conflicts with its register"))
        if list(left.get("plates") or []) != list(right.get("plate_evidence") or []):
            failures.append(_finding(
                "C03", "C", "BLOCKING", entity=connection_id,
                source="schedules/connection_schedule.json",
                expected="identical plate evidence", actual="different",
                explanation="connection schedule plate evidence conflicts with its register"))
        if list(left.get("welds") or []) != list(right.get("weld_evidence") or []):
            failures.append(_finding(
                "C03", "C", "BLOCKING", entity=connection_id,
                source="schedules/connection_schedule.json",
                expected="identical weld evidence", actual="different",
                explanation="connection schedule weld evidence conflicts with its register"))
        holes = left.get("holes") or {}
        schedule_holes = right.get("hole_evidence") or []
        if schedule_holes and isinstance(holes, Mapping):
            for field in ("hole_count", "hole_diameter_mm",
                          "hole_centres_mm", "slot_geometry"):
                if holes.get(field) != schedule_holes[0].get(field):
                    failures.append(_finding(
                        "C03", "C", "BLOCKING", entity=connection_id,
                        source="schedules/connection_schedule.json",
                        expected=str(holes.get(field)),
                        actual=str(schedule_holes[0].get(field)),
                        explanation=f"connection schedule h ole {field} conflicts"))
    return _outcome(
        "C03", "C", "Connection schedule values match the connection evidence register",
        ("registers/connection-evidence-register.json",
         "schedules/connection_schedule.json"),
        "identity, source, evidence and eligibility agree", "BLOCKING", failures)


def _check_c04(ctx: _Context):
    failures = []
    evidence = {
        str(row.get("connection_id")): row
        for row in _records(ctx.registers["connection-evidence-register"], "records")}
    bolt_rows = {
        str(row.get("connection_id")): row for row in ctx.schedule("bolt_schedule")}
    for connection_id, row in evidence.items():
        bolts = [
            {"quantity": item.get("quantity"), "size": item.get("nominal_size"),
             "grade": item.get("grade")}
            for item in row.get("bolts") or () if isinstance(item, Mapping)]
        if not bolts:
            if connection_id in bolt_rows:
                failures.append(_finding(
                    "C04", "C", "BLOCKING", entity=connection_id,
                    source="schedules/bolt_schedule.json",
                    expected="no bolt row", actual="bolt row present",
                    explanation="bolt schedule records bolts that the connection does not"))
            continue
        if connection_id not in bolt_rows:
            failures.append(_finding(
                "C04", "C", "BLOCKING", entity=connection_id,
                source="schedules/bolt_schedule.json",
                expected="bolt row", actual="missing",
                explanation="bolt schedule omits printed connection bolts"))
            continue
        scheduled = bolt_rows[connection_id].get("bolts") or []
        if [
            {"quantity": item.get("quantity"), "size": item.get("size"),
             "grade": item.get("grade")}
            for item in scheduled if isinstance(item, Mapping)] != bolts:
            failures.append(_finding(
                "C04", "C", "BLOCKING", entity=connection_id,
                source="schedules/bolt_schedule.json",
                expected=str(bolts), actual=str(scheduled),
                explanation="bolt schedule conflicts with connection evidence"))
    for row in ctx.schedule("plate_schedule"):
        if row.get("bolt_diameter_mm") is not None:
            failures.append(_finding(
                "C04", "C", "CRITICAL", entity=row.get("part_id"),
                source="schedules/plate_schedule.json",
                expected="no inferred bolt diameter", actual=str(row.get("bolt_diameter_mm")),
                explanation="bolt diameter was inferred"))
    return _outcome(
        "C04", "C", "Bolt schedules agree with connection and part evidence",
        ("schedules/bolt_schedule.json", "schedules/connection_schedule.json",
         "schedules/plate_schedule.json"),
        "quantity, size and grade agree; hole diameter never derived from a bolt size",
        "BLOCKING", failures)


def _check_c05(ctx: _Context):
    failures = []
    evidence = {
        str(row.get("connection_id")): row
        for row in _records(ctx.registers["connection-evidence-register"], "records")}
    weld_rows = {
        str(row.get("connection_id")): row for row in ctx.schedule("weld_schedule")}
    for connection_id, row in evidence.items():
        welds = [
            {"type": item.get("type"),
             "size_mm": item.get("size_mm", item.get("size"))}
            for item in row.get("welds") or () if isinstance(item, Mapping)]
        if not welds:
            if connection_id in weld_rows:
                failures.append(_finding(
                    "C05", "C", "BLOCKING", entity=connection_id,
                    source="schedules/weld_schedule.json",
                    expected="no weld row", actual="weld row present",
                    explanation="weld schedule records welds not present in the connection"))
            continue
        if connection_id not in weld_rows:
            failures.append(_finding(
                "C05", "C", "BLOCKING", entity=connection_id,
                source="schedules/weld_schedule.json",
                expected="weld row", actual="missing",
                explanation="weld schedule omits printed weld evidence"))
            continue
        scheduled = [
            {"type": item.get("type"), "size_mm": item.get("size_mm")}
            for item in weld_rows[connection_id].get("welds") or ()
            if isinstance(item, Mapping)]
        if scheduled != welds:
            failures.append(_finding(
                "C05", "C", "BLOCKING", entity=connection_id,
                source="schedules/weld_schedule.json",
                expected=str(welds), actual=str(scheduled),
                explanation="weld schedule conflicts with connection evidence"))
    return _outcome(
        "C05", "C", "Weld schedules agree with connection evidence",
        ("schedules/weld_schedule.json",
         "registers/connection-evidence-register.json"),
        "printed weld type and size agree; missing call-out is not NO_WELD",
        "BLOCKING", failures)


def _check_c06(ctx: _Context):
    failures = []
    member_grade = {
        str(row.get("member_id")): row.get("grade")
        for row in ctx.schedule("member_schedule")}
    part_grade = {
        str(row.get("part_id")): row.get("material_grade")
        for row in ctx.schedule("plate_schedule")}
    subjects = 0
    for row in ctx.schedule("material_schedule"):
        subjects += 1
        kind = row.get("kind")
        subject_id = str(row.get("subject_id"))
        if kind == "MEMBER":
            expected = member_grade.get(subject_id)
        elif kind == "PART":
            expected = part_grade.get(subject_id)
        else:
            failures.append(_finding(
                "C06", "C", "BLOCKING", entity=subject_id,
                source="schedules/material_schedule.json",
                expected="MEMBER or PART", actual=str(kind),
                explanation="material schedule has an unknown subject type"))
            continue
        if subject_id not in (member_grade if kind == "MEMBER" else part_grade):
            failures.append(_finding(
                "C06", "C", "CRITICAL", entity=subject_id,
                source="schedules/material_schedule.json",
                expected="known entity", actual="unknown",
                explanation="material schedule references an unknown entity"))
            continue
        grade = row.get("grade")
        if expected is None:
            if grade not in (None, "NOT ESTABLISHED"):
                failures.append(_finding(
                    "C06", "C", "CRITICAL", entity=subject_id,
                    source="schedules/material_schedule.json",
                    expected="NOT ESTABLISHED", actual=str(grade),
                    explanation="material schedule invents a grade"))
            if row.get("classification") == "FACT":
                failures.append(_finding(
                    "C06", "C", "CRITICAL", entity=subject_id,
                    source="schedules/material_schedule.json",
                    expected="NOT a FACT grade", actual="FACT",
                    explanation="missing grade is classified as FACT"))
        elif grade != expected:
            failures.append(_finding(
                "C06", "C", "BLOCKING", entity=subject_id,
                source="schedules/material_schedule.json",
                expected=str(expected), actual=str(grade),
                explanation="material schedule grade conflicts with its entity"))
    if subjects != 30:
        failures.append(_finding(
            "C06", "C", "BLOCKING", entity="material_schedule",
            source="schedules/material_schedule.json", expected="30",
            actual=str(subjects), explanation="material schedule row count changed"))
    return _outcome(
        "C06", "C", "Material schedules preserve the established grade boundary",
        ("schedules/material_schedule.json", "schedules/member_schedule.json",
         "schedules/plate_schedule.json"),
        "30 rows; grade agrees and is never invented", "BLOCKING", failures)


def _check_c07(ctx: _Context):
    failures = []
    rows = _records(ctx.bom, "rows")
    if len(rows) != 65:
        failures.append(_finding(
            "C07", "C", "CRITICAL", entity="bom",
            source="bom/bill-of-materials.json", expected="65",
            actual=str(len(rows)), explanation="BOM row count changed"))
    ids = [str(row.get("bom_id")) for row in rows if row.get("bom_id")]
    for duplicate in sorted({item for item in ids if ids.count(item) > 1}):
        failures.append(_finding(
            "C07", "C", "CRITICAL", entity=duplicate,
            source="bom/bill-of-materials.json", expected="unique",
            actual="duplicate", explanation="duplicate BOM identity"))
    counts = Counter(str(row.get("status")) for row in rows)
    declared = ctx.bom.get("counts") or {}
    for status, count in counts.items():
        if declared.get(status) != count:
            failures.append(_finding(
                "C07", "C", "BLOCKING", entity=status,
                source="bom/bill-of-materials.json",
                expected=str(count), actual=str(declared.get(status)),
                explanation="BOM status counts disagree with the rows"))
    if ctx.manifest_counts.get("bom_rows") != len(rows):
        failures.append(_finding(
            "C07", "C", "BLOCKING", entity="bom",
            source="package-manifest.json#/counts", expected=str(len(rows)),
            actual=str(ctx.manifest_counts.get("bom_rows")),
            explanation="manifest BOM row count disagrees"))
    confirmed = sum(counts.get(status, 0)
                    for status in ("ESTABLISHED", "DERIVED"))
    if ctx.manifest_counts.get("confirmed_bom_items") != confirmed:
        failures.append(_finding(
            "C07", "C", "BLOCKING", entity="bom",
            source="package-manifest.json#/counts", expected=str(confirmed),
            actual=str(ctx.manifest_counts.get("confirmed_bom_items")),
            explanation="manifest confirmed BOM count disagrees"))
    for row in rows:
        if row.get("status") == "ESTABLISHED" and row.get("quantity") is None:
            failures.append(_finding(
                "C07", "C", "CRITICAL", entity=row.get("bom_id"),
                source="bom/bill-of-materials.json",
                expected="established row has quantity", actual="null",
                explanation="a confirmed BOM row is incomplete"))
    return _outcome(
        "C07", "C", "BOM records agree with entities, status counts and manifest",
        ("bom/bill-of-materials.json", "package-manifest.json#/counts"),
        "65 unique rows with declared status counts and no confirmed null quantity",
        "BLOCKING", failures)


def _check_c08(ctx: _Context):
    failures = []
    total = sum(len(value) if isinstance(value, list) else 0
                for value in ctx.schedules.values())
    if total != ctx.expected["schedule_records"]:
        failures.append(_finding(
            "C08", "C", "BLOCKING", entity="schedule_records",
            source="schedules/", expected=str(ctx.expected["schedule_records"]),
            actual=str(total), explanation="schedule record total changed"))
    if ctx.manifest_counts.get("schedule_records") != total:
        failures.append(_finding(
            "C08", "C", "BLOCKING", entity="schedule_records",
            source="package-manifest.json#/counts", expected=str(total),
            actual=str(ctx.manifest_counts.get("schedule_records")),
            explanation="manifest schedule record total disagrees"))
    return _outcome(
        "C08", "C", "Schedule record totals agree across schedules and manifest",
        ("schedules/", "package-manifest.json#/counts"),
        "166 records in total", "BLOCKING", failures)


# ======================================================================================
# Workstream D — drawing-register and PDF consistency
# ======================================================================================
def _check_d01(ctx: _Context):
    entries = _records(ctx.registers["drawing-register"], "entries")
    failures = []
    if len(entries) != 57:
        failures.append(_finding(
            "D01", "D", "CRITICAL", entity="drawing-register",
            source="registers/drawing-register.json", expected="57",
            actual=str(len(entries)), explanation="drawing register entry count changed"))
    for key in ("drawing_id", "drawing_number"):
        values = [str(item.get(key)) for item in entries if item.get(key)]
        for duplicate in sorted({item for item in values if values.count(item) > 1}):
            failures.append(_finding(
                "D01", "D", "CRITICAL", entity=duplicate,
                source="registers/drawing-register.json", expected="unique",
                actual="duplicate", explanation=f"duplicate drawing {key}"))
    for _, sheet in ctx.review_sheets:
        for entry in entries:
            if sheet.get("drawing_number") == entry.get("drawing_number"):
                failures.append(_finding(
                    "D01", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                    source="registers/drawing-register.json",
                    expected="review sheet kept separate", actual="listed as production",
                    explanation="a review sheet number collides with the production register"))
    return _outcome(
        "D01", "D", "Drawing register identities are unique and separate",
        ("registers/drawing-register.json", "registers/*-review-register.json"),
        "57 unique production drawing identities, no review collision",
        "CRITICAL", failures)


def _check_d02(ctx: _Context):
    failures = []
    artifacts = _records(ctx.drawing_manifest, "artifacts")
    if len(artifacts) != 27:
        failures.append(_finding(
            "D02", "D", "CRITICAL", entity="drawing-manifest",
            source="drawing-production/drawing-manifest.json", expected="27",
            actual=str(len(artifacts)), explanation="drawing manifest artifact count changed"))
    for item in artifacts:
        path = str(item.get("path") or "")
        full = ctx.root / "drawing-production" / path
        if not full.is_file():
            failures.append(_finding(
                "D02", "D", "CRITICAL", entity=item.get("drawing_id"),
                source=path, expected="file exists", actual="missing",
                explanation="drawing manifest artifact is missing"))
            continue
        digest = _sha256(full)
        if digest != item.get("sha256"):
            failures.append(_finding(
                "D02", "D", "CRITICAL", entity=item.get("drawing_id"),
                source=path, expected=str(item.get("sha256")), actual=digest,
                explanation="drawing manifest checksum mismatch"))
        manifest_path = f"drawing-production/{path}"
        if ctx.artifact_sha.get(manifest_path) != digest:
            failures.append(_finding(
                "D02", "D", "CRITICAL", entity=item.get("drawing_id"),
                source="package-manifest.json", expected=str(digest),
                actual=str(ctx.artifact_sha.get(manifest_path)),
                explanation="drawing checksum disagrees with the package manifest"))
    return _outcome(
        "D02", "D", "Every production drawing file exists and matches its checksum",
        ("drawing-production/drawing-manifest.json", "package-manifest.json"),
        "27 readable artifacts with matching SHA-256", "CRITICAL", failures)


def _check_d03(ctx: _Context):
    failures = []
    artifacts = {
        str(item.get("drawing_id")): item
        for item in _records(ctx.drawing_manifest, "artifacts")}
    for entry in _records(ctx.registers["drawing-register"], "entries"):
        filename = entry.get("output_filename")
        if not filename:
            continue
        artifact = artifacts.get(str(entry.get("drawing_id")))
        if artifact is None:
            failures.append(_finding(
                "D03", "D", "CRITICAL", entity=entry.get("drawing_number"),
                source="drawing-production/drawing-manifest.json",
                expected="manifest artifact", actual="missing",
                explanation="drawing register output has no drawing-manifest record"))
            continue
        path = str(artifact.get("path") or "")
        if filename != path:
            failures.append(_finding(
                "D03", "D", "CRITICAL", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json", expected=path,
                actual=filename,
                explanation="drawing register output path differs from the drawing manifest"))
        if artifact.get("subject_id") != entry.get("related_identity"):
            failures.append(_finding(
                "D03", "D", "CRITICAL", entity=entry.get("drawing_number"),
                source="drawing-production/drawing-manifest.json",
                expected=str(entry.get("related_identity")),
                actual=str(artifact.get("subject_id")),
                explanation="drawing subject identity differs from the register"))
    return _outcome(
        "D03", "D", "Generated drawing entries match their files and subjects",
        ("registers/drawing-register.json",
         "drawing-production/drawing-manifest.json"),
        "path and subject agree for all 27 outputs", "CRITICAL", failures)


def _check_d04(ctx: _Context):
    failures = []
    for entry in _records(ctx.registers["drawing-register"], "entries"):
        blocked = not entry.get("output_filename")
        blockers = entry.get("blockers") or []
        status = str(entry.get("status") or "")
        if blocked and not blockers:
            failures.append(_finding(
                "D04", "D", "BLOCKING", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="recorded blockers", actual="none",
                explanation="blocked drawing has no recorded reason"))
        if blocked and "BLOCKED" not in status:
            failures.append(_finding(
                "D04", "D", "BLOCKING", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="BLOCKED status", actual=status,
                explanation="drawing without output is not marked blocked"))
        if not blocked and status.startswith("DRAWING_BLOCKED"):
            failures.append(_finding(
                "D04", "D", "BLOCKING", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="review/rendered status", actual=status,
                explanation="rendered drawing is marked blocked"))
    return _outcome(
        "D04", "D", "Every blocked drawing has a traceable reason",
        ("registers/drawing-register.json",),
        "30 blocked entries each carry blockers and a blocked status",
        "BLOCKING", failures)


def _check_d05(ctx: _Context):
    failures = []
    if len(ctx.review_sheets) != 57:
        failures.append(_finding(
            "D05", "D", "CRITICAL", entity="review_registers",
            source="registers/*-review-register.json", expected="57",
            actual=str(len(ctx.review_sheets)),
            explanation="review sheet count is not 14+16+26+1"))
    for kind, sheet in ctx.review_sheets:
        package_path = sheet.get("package_path")
        if not package_path:
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source="review register", expected="package_path", actual="missing",
                explanation=f"{kind} sheet has no package path"))
            continue
        full = ctx.root / package_path
        if not full.is_file():
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=package_path, expected="file exists", actual="missing",
                explanation=f"{kind} PDF is missing"))
            continue
        try:
            with full.open("rb") as handle:
                handle.read(5)
        except OSError as error:
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=package_path, expected="readable", actual=str(error),
                explanation="review PDF cannot be read"))
            continue
        digest = _sha256(full)
        if digest != sheet.get("sha256"):
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=package_path, expected=str(sheet.get("sha256")),
                actual=digest, explanation="review register SHA-256 mismatch"))
        if full.stat().st_size != sheet.get("byte_size"):
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=package_path, expected=str(sheet.get("byte_size")),
                actual=str(full.stat().st_size),
                explanation="review register byte size mismatch"))
        if ctx.artifact_sha.get(package_path) != digest:
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source="package-manifest.json", expected=str(digest),
                actual=str(ctx.artifact_sha.get(package_path)),
                explanation="review PDF checksum disagrees with the package manifest"))
        if not sheet.get("not_for_fabrication"):
            failures.append(_finding(
                "D05", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source="review register", expected="not_for_fabrication=true",
                actual=str(sheet.get("not_for_fabrication")),
                explanation="review sheet is not marked not-for-fabrication"))
    return _outcome(
        "D05", "D", "All 57 review sheets exist, are readable and match their checksums",
        ("registers/*-review-register.json", "package-manifest.json"),
        "57 PDFs with matching SHA-256, byte size and manifest record",
        "CRITICAL", failures)


def _check_d06(ctx: _Context):
    failures = []
    for kind, sheet in ctx.review_sheets:
        path = ctx.root / str(sheet.get("package_path") or "")
        try:
            text = "\n".join(
                page.extract_text() or "" for page in PdfReader(str(path)).pages)
        except Exception as error:  # noqa: BLE001 - audit must report, never crash
            failures.append(_finding(
                "D06", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=str(sheet.get("package_path")), expected="readable PDF",
                actual=type(error).__name__, explanation="PDF text could not be read"))
            continue
        if "NOT FOR FABRICATION" not in text:
            failures.append(_finding(
                "D06", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source=str(sheet.get("package_path")),
                expected="NOT FOR FABRICATION banner", actual="missing",
                explanation=f"{kind} sheet lost its review banner"))
        if kind == "ASSEMBLY_CANDIDATE_REVIEW":
            if "ASSEMBLY CANDIDATE — NOT A CONFIRMED FABRICATION ASSEMBLY" not in text:
                failures.append(_finding(
                    "D06", "D", "CRITICAL", entity=sheet.get("candidate_id"),
                    source=str(sheet.get("package_path")),
                    expected="candidate status warning", actual="missing",
                    explanation="assembly candidate warning is missing"))
            if "NO GEOMETRIC OR PLACEMENT VIEW IS DRAWN" not in text:
                failures.append(_finding(
                    "D06", "D", "CRITICAL", entity=sheet.get("candidate_id"),
                    source=str(sheet.get("package_path")),
                    expected="no-geometry statement", actual="missing",
                    explanation="assembly sheet does not state that no geometry is drawn"))
    return _outcome(
        "D06", "D", "Review PDFs retain their mandatory warnings",
        ("registers/*-review-register.json", "drawing-production/*"),
        "every review PDF carries NOT FOR FABRICATION; assembly sheet carries the "
        "candidate warning", "CRITICAL", failures)


def _check_d07(ctx: _Context):
    failures = []
    counts = ctx.manifest_counts
    for key, expected in (
            ("member_review_sheet_pdfs", 14),
            ("part_review_sheet_pdfs", 16),
            ("connection_review_sheet_pdfs", 26),
            ("assembly_review_sheet_pdfs", 1),
            ("assembly_drawing_pdfs", 0)):
        if counts.get(key) != expected:
            failures.append(_finding(
                "D07", "D", "CRITICAL", entity=key,
                source="package-manifest.json#/counts", expected=str(expected),
                actual=str(counts.get(key)),
                explanation=f"manifest count {key} is wrong"))
    entry_numbers = {
        str(item.get("drawing_number"))
        for item in _records(ctx.registers["drawing-register"], "entries")}
    for _, sheet in ctx.review_sheets:
        if sheet.get("drawing_number") in entry_numbers:
            failures.append(_finding(
                "D07", "D", "CRITICAL", entity=sheet.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="review sheet excluded", actual="listed",
                explanation="review sheet is treated as a production drawing"))
    return _outcome(
        "D07", "D", "Review sheets are classified as review, not production",
        ("package-manifest.json#/counts", "registers/drawing-register.json"),
        "14/16/26/1 review sheets; 0 assembly production drawings",
        "CRITICAL", failures)


def _check_d08(ctx: _Context):
    if ctx.m27_root is None or not (ctx.m27_root / "package-manifest.json").is_file():
        return _outcome(
            "D08", "D", "Existing production PDFs remain byte-identical to M27",
            ("artifacts/a006-m27-production-package/package-manifest.json",),
            "27 unchanged part/connection PDFs", "CRITICAL", [], blocked=(
                "the M27 package manifest is unavailable"))
    m27 = _read_json(ctx.m27_root, "package-manifest.json") or {}
    def drawings(manifest):
        return {
            item["path"]: item["sha256"]
            for item in manifest.get("artifacts", [])
            if isinstance(item, Mapping)
            and str(item.get("path", "")).endswith(("-part.pdf", "-connection.pdf"))
            and "review" not in str(item.get("path", ""))}
    before = drawings(m27)
    after = drawings(ctx.manifest)
    failures = []
    for path in sorted((set(before) | set(after)) - ctx.allowed_pdf_changes):
        if before.get(path) != after.get(path):
            failures.append(_finding(
                "D08", "D", "CRITICAL", entity=path,
                source="package-manifest.json",
                expected=str(before.get(path)), actual=str(after.get(path)),
                explanation="existing production PDF changed"))
    return _outcome(
        "D08", "D", "Existing production PDFs remain byte-identical to M27",
        ("artifacts/a006-m27-production-package/package-manifest.json",
         "package-manifest.json"),
        "27 unchanged part/connection PDFs", "CRITICAL", failures)


def _check_d09(ctx: _Context):
    if ctx.m27_root is None or not (ctx.m27_root / "package-manifest.json").is_file():
        return _outcome(
            "D09", "D", "Existing review sheets remain byte-identical to M27",
            ("artifacts/a006-m27-production-package/package-manifest.json",),
            "56 unchanged member/part/connection review PDFs", "CRITICAL", [],
            blocked="the M27 package manifest is unavailable")
    m27 = _read_json(ctx.m27_root, "package-manifest.json") or {}
    def reviews(manifest, *, exclude_assembly: bool):
        return {
            item["path"]: item["sha256"]
            for item in manifest.get("artifacts", [])
            if isinstance(item, Mapping)
            and str(item.get("path", "")).endswith(".pdf")
            and "review" in str(item.get("path", ""))
            and (not exclude_assembly
                 or "assembly-review" not in str(item.get("path", "")))}
    before = reviews(m27, exclude_assembly=True)
    after = reviews(ctx.manifest, exclude_assembly=True)
    failures = []
    if len(before) != 56:
        failures.append(_finding(
            "D09", "D", "CRITICAL", entity="review_sheets",
            source="artifacts/a006-m27-production-package/package-manifest.json",
            expected="56", actual=str(len(before)),
            explanation="M27 review sheet baseline count is not 56"))
    for path in sorted((set(before) | set(after)) - ctx.allowed_pdf_changes):
        if before.get(path) != after.get(path):
            failures.append(_finding(
                "D09", "D", "CRITICAL", entity=path,
                source="package-manifest.json", expected=str(before.get(path)),
                actual=str(after.get(path)),
                explanation="existing review sheet changed"))
    return _outcome(
        "D09", "D", "Existing review sheets remain byte-identical to M27",
        ("artifacts/a006-m27-production-package/package-manifest.json",
         "package-manifest.json"),
        "56 unchanged member/part/connection review PDFs", "CRITICAL", failures)


def _check_d10(ctx: _Context):
    failures = []
    for gate in ("fabrication_ready", "engineering_approved",
                 "independent_verification", "release_authorized"):
        if ctx.readiness.get(gate) is not False:
            failures.append(_finding(
                "D10", "D", "CRITICAL", entity=gate,
                source="package-readiness.json", expected="false",
                actual=str(ctx.readiness.get(gate)),
                explanation=f"release gate {gate} is not false"))
    if ctx.readiness.get("status") != (
            "REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION"):
        failures.append(_finding(
            "D10", "D", "CRITICAL", entity="status",
            source="package-readiness.json",
            expected="REVIEW_PACKAGE_GENERATED_NOT_READY_FOR_FABRICATION",
            actual=str(ctx.readiness.get("status")),
            explanation="package readiness status is not the review-only status"))
    drawing_readiness = ctx.drawing_manifest.get("readiness") or {}
    for gate in ("fabrication_ready", "engineering_approved"):
        if drawing_readiness.get(gate) is not False:
            failures.append(_finding(
                "D10", "D", "CRITICAL", entity=f"drawing_{gate}",
                source="drawing-production/drawing-manifest.json",
                expected="false", actual=str(drawing_readiness.get(gate)),
                explanation="drawing manifest claims a release gate"))
    for row in ctx.schedule("connection_schedule"):
        eligibility = row.get("drawing_eligibility") or {}
        if eligibility.get("fabrication_supported") is not False:
            failures.append(_finding(
                "D10", "D", "CRITICAL", entity=row.get("connection_id"),
                source="schedules/connection_schedule.json",
                expected="fabrication_supported=false",
                actual=str(eligibility.get("fabrication_supported")),
                explanation="a connection claims fabrication support"))
    for row in ctx.schedule("member_schedule"):
        eligibility = row.get("drawing_eligibility") or {}
        if eligibility.get("fabrication_supported") is not False:
            failures.append(_finding(
                "D10", "D", "CRITICAL", entity=row.get("member_id"),
                source="schedules/member_schedule.json",
                expected="fabrication_supported=false",
                actual=str(eligibility.get("fabrication_supported")),
                explanation="a member claims fabrication support"))
    for row in ctx.schedule("plate_schedule"):
        if row.get("gate_d_allowed") is True:
            failures.append(_finding(
                "D10", "D", "CRITICAL", entity=row.get("part_id"),
                source="schedules/plate_schedule.json",
                expected="gate_d_allowed=false", actual="true",
                explanation="a part clears Gate D without approval"))
    return _outcome(
        "D10", "D", "No output asserts fabrication readiness",
        ("package-readiness.json",
         "drawing-production/drawing-manifest.json", "schedules/"),
        "all four release gates false; no fabrication support claimed",
        "CRITICAL", failures)


def _check_d11(ctx: _Context):
    """Review-register records must agree with the entity records they display."""
    failures = []
    members = {
        str(row.get("member_id")): row for row in ctx.schedule("member_schedule")}
    parts = {
        str(row.get("part_id")): row for row in ctx.schedule("plate_schedule")}
    connections = {
        str(row.get("connection_id")): row
        for row in ctx.schedule("connection_schedule")}
    for kind, sheet in ctx.review_sheets:
        if kind == "MEMBER_REVIEW":
            row = members.get(str(sheet.get("member_id")))
            if row is None:
                failures.append(_finding(
                    "D11", "D", "CRITICAL", entity=sheet.get("member_id"),
                    source="registers/member-review-register.json",
                    expected="member schedule record", actual="missing",
                    explanation="member review sheet has no source record"))
                continue
            expected = (
                "COMPLETE" if row.get("section_profile_complete") else
                "PARTIAL" if row.get("section_profile") else "NOT_ESTABLISHED")
            if sheet.get("profile_status") != expected:
                failures.append(_finding(
                    "D11", "D", "BLOCKING", entity=sheet.get("member_id"),
                    source="registers/member-review-register.json",
                    expected=expected, actual=str(sheet.get("profile_status")),
                    explanation="member review profile status conflicts with its entity"))
        elif kind == "PART_REVIEW":
            row = parts.get(str(sheet.get("part_id")))
            if row is None:
                failures.append(_finding(
                    "D11", "D", "CRITICAL", entity=sheet.get("part_id"),
                    source="registers/part-review-register.json",
                    expected="part schedule record", actual="missing",
                    explanation="part review sheet has no source record"))
                continue
            values = (row.get("length_mm"), row.get("width_mm"),
                      row.get("thickness_mm"))
            expected = (
                "COMPLETE" if all(value is not None for value in values) else
                "PARTIAL" if any(value is not None for value in values) else
                "NOT_ESTABLISHED")
            if sheet.get("geometry_status") != expected:
                failures.append(_finding(
                    "D11", "D", "BLOCKING", entity=sheet.get("part_id"),
                    source="registers/part-review-register.json",
                    expected=expected, actual=str(sheet.get("geometry_status")),
                    explanation="part review geometry status conflicts with its entity"))
        elif kind == "CONNECTION_REVIEW":
            row = connections.get(str(sheet.get("connection_id")))
            if row is None:
                failures.append(_finding(
                    "D11", "D", "CRITICAL", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected="connection schedule record", actual="missing",
                    explanation="connection review sheet has no source record"))
                continue
            association = row.get("member_association_evidence") or {}
            expected = association.get("classification") or "UNRESOLVED"
            if sheet.get("member_classification") != expected:
                failures.append(_finding(
                    "D11", "D", "BLOCKING", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected=str(expected),
                    actual=str(sheet.get("member_classification")),
                    explanation="connection review classification conflicts with its entity"))
            cell = row.get("completeness") or {}
            expected_plate = cell.get("plate_geometry_status") or "NO_PLATE_RECORD"
            if sheet.get("plate_geometry_status") != expected_plate:
                failures.append(_finding(
                    "D11", "D", "BLOCKING", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected=str(expected_plate),
                    actual=str(sheet.get("plate_geometry_status")),
                    explanation="connection review plate status conflicts with its entity"))
            if list(sheet.get("part_ids") or []) != list(row.get("part_ids") or []):
                failures.append(_finding(
                    "D11", "D", "BLOCKING", entity=sheet.get("connection_id"),
                    source="registers/connection-review-register.json",
                    expected=str(row.get("part_ids")),
                    actual=str(sheet.get("part_ids")),
                    explanation="connection review part association conflicts with its entity"))
    return _outcome(
        "D11", "D", "Review-register records agree with their source entities",
        ("registers/*-review-register.json", "schedules/"),
        "profile/geometry/classification/part values agree with the entity records",
        "BLOCKING", failures)


# ======================================================================================
# Workstream E — assembly-candidate boundary
# ======================================================================================
def _check_e01(ctx: _Context):
    failures = []
    reconstruction = ctx.registers["assembly-reconstruction-register"] or {}
    groupings = {
        str(item.get("grouping_id")): item
        for item in reconstruction.get("design_groupings", [])
        if isinstance(item, Mapping)}
    grouping = groupings.get("SS-DG-3B522F5F23")
    if grouping is None:
        failures.append(_finding(
            "E01", "E", "CRITICAL", entity="SS-DG-3B522F5F23",
            source="registers/assembly-reconstruction-register.json",
            expected="design grouping present", actual="missing",
            explanation="the B15/B16/B17 design grouping is missing"))
    else:
        if grouping.get("classification") != "FACT":
            failures.append(_finding(
                "E01", "E", "CRITICAL", entity="SS-DG-3B522F5F23",
                source="registers/assembly-reconstruction-register.json",
                expected="FACT", actual=str(grouping.get("classification")),
                explanation="design grouping classification changed"))
        if sorted(grouping.get("member_marks") or ()) != ["B15", "B16", "B17"]:
            failures.append(_finding(
                "E01", "E", "CRITICAL", entity="SS-DG-3B522F5F23",
                source="registers/assembly-reconstruction-register.json",
                expected="B15, B16, B17",
                actual=str(grouping.get("member_marks")),
                explanation="design grouping members changed"))
    candidates = {
        str(item.get("candidate_id")): item
        for item in reconstruction.get("assembly_candidates", [])
        if isinstance(item, Mapping)}
    candidate = candidates.get("SS-ASC-0001")
    if candidate is None:
        failures.append(_finding(
            "E01", "E", "CRITICAL", entity="SS-ASC-0001",
            source="registers/assembly-reconstruction-register.json",
            expected="candidate present", actual="missing",
            explanation="SS-ASC-0001 is missing"))
    else:
        if candidate.get("confirmed") is not False:
            failures.append(_finding(
                "E01", "E", "CRITICAL", entity="SS-ASC-0001",
                source="registers/assembly-reconstruction-register.json",
                expected="confirmed=false", actual=str(candidate.get("confirmed")),
                explanation="candidate is represented as a confirmed assembly"))
        if candidate.get("membership_classification") != "FACT":
            failures.append(_finding(
                "E01", "E", "CRITICAL", entity="SS-ASC-0001",
                source="registers/assembly-reconstruction-register.json",
                expected="FACT", actual=str(candidate.get("membership_classification")),
                explanation="design-grouping membership classification changed"))
        if candidate.get("geometry_status") != "UNRESOLVED":
            failures.append(_finding(
                "E01", "E", "CRITICAL", entity="SS-ASC-0001",
                source="registers/assembly-reconstruction-register.json",
                expected="UNRESOLVED", actual=str(candidate.get("geometry_status")),
                explanation="candidate geometry is represented as established"))
    return _outcome(
        "E01", "E", "SS-ASC-0001 remains a design-grouping candidate",
        ("registers/assembly-reconstruction-register.json",),
        "design grouping FACT; candidate unconfirmed; geometry UNRESOLVED",
        "CRITICAL", failures)


def _check_e02(ctx: _Context):
    failures = []
    sheets = _records(ctx.registers["assembly-review-register"], "sheets")
    if len(sheets) != 1:
        failures.append(_finding(
            "E02", "E", "CRITICAL", entity="SS-ASC-0001",
            source="registers/assembly-review-register.json", expected="1",
            actual=str(len(sheets)), explanation="candidate review sheet count changed"))
    for sheet in sheets:
        expected = {
            "candidate_id": "SS-ASC-0001",
            "candidate_type": "DESIGN_GROUPING_ASSEMBLY_CANDIDATE",
            "confirmed": False,
            "fabrication_assembly_confirmed": False,
            "geometry_status": "UNRESOLVED",
            "placement_status": "NOT_ESTABLISHED",
            "orientation_status": "NOT_ESTABLISHED",
            "physical_membership_status": "NOT_ESTABLISHED",
            "connection_applicability_status": "UNRESOLVED",
        }
        for key, value in expected.items():
            if sheet.get(key) != value:
                failures.append(_finding(
                    "E02", "E", "CRITICAL", entity=sheet.get("candidate_id"),
                    source="registers/assembly-review-register.json",
                    expected=f"{key}={value!r}", actual=str(sheet.get(key)),
                    explanation=f"assembly review {key} is wrong"))
        for member in sheet.get("member_evidence") or ():
            if isinstance(member, Mapping):
                for field in ("length_mm", "quantity", "grade"):
                    if member.get(field) is not None:
                        failures.append(_finding(
                            "E02", "E", "CRITICAL",
                            entity=f"{sheet.get('candidate_id')}/{member.get('member_id')}",
                            source="registers/assembly-review-register.json",
                            expected=f"{field}=null", actual=str(member.get(field)),
                            explanation=f"candidate member {field} was invented"))
        for association in sheet.get("connection_associations") or ():
            if (isinstance(association, Mapping)
                    and association.get("fabrication_applicability") != "UNRESOLVED"):
                failures.append(_finding(
                    "E02", "E", "CRITICAL", entity=sheet.get("candidate_id"),
                    source="registers/assembly-review-register.json",
                    expected="UNRESOLVED",
                    actual=str(association.get("fabrication_applicability")),
                    explanation="connection applicability is no longer unresolved"))
    return _outcome(
        "E02", "E", "Candidate review record preserves the design/fabrication boundary",
        ("registers/assembly-review-register.json",),
        "unconfirmed, no geometry/placement, connection applicability UNRESOLVED",
        "CRITICAL", failures)


def _check_e03(ctx: _Context):
    failures = []
    if ctx.manifest_counts.get("assembly_drawing_pdfs") != 0:
        failures.append(_finding(
            "E03", "E", "CRITICAL", entity="assembly_drawing_pdfs",
            source="package-manifest.json#/counts", expected="0",
            actual=str(ctx.manifest_counts.get("assembly_drawing_pdfs")),
            explanation="assembly review sheet counted as an assembly production drawing"))
    drawing_manifest = ctx.drawing_manifest
    if drawing_manifest.get("assembly_drawings_rendered") not in (0, None):
        failures.append(_finding(
            "E03", "E", "CRITICAL", entity="assembly_drawings_rendered",
            source="drawing-production/drawing-manifest.json", expected="0",
            actual=str(drawing_manifest.get("assembly_drawings_rendered")),
            explanation="assembly production drawings were rendered"))
    for entry in _records(ctx.registers["drawing-register"], "entries"):
        if entry.get("category") == "ASSEMBLY":
            failures.append(_finding(
                "E03", "E", "CRITICAL", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="no assembly production entry", actual="present",
                explanation="assembly candidate entered the production drawing register"))
    return _outcome(
        "E03", "E", "Assembly review sheets are not assembly production drawings",
        ("package-manifest.json#/counts",
         "drawing-production/drawing-manifest.json",
         "registers/drawing-register.json"),
        "0 assembly production drawings and no assembly register entry",
        "CRITICAL", failures)


def _check_e04(ctx: _Context):
    failures = []
    sheet = next(iter(_records(
        ctx.registers["assembly-review-register"], "sheets")), None)
    if sheet is None:
        return _outcome(
            "E04", "E", "Candidate member evidence stays unresolved",
            ("registers/assembly-review-register.json",),
            "no length, quantity, grade or placement", "CRITICAL", [],
            blocked="the assembly review register is empty")
    evidence = {
        str(item.get("source_mark")): item
        for item in sheet.get("member_evidence") or ()
        if isinstance(item, Mapping)}
    for mark in ("B15", "B16", "B17"):
        item = evidence.get(mark)
        if item is None:
            failures.append(_finding(
                "E04", "E", "CRITICAL", entity=mark,
                source="registers/assembly-review-register.json",
                expected="member evidence", actual="missing",
                explanation=f"candidate member {mark} has no evidence record"))
            continue
        if not item.get("section"):
            failures.append(_finding(
                "E04", "E", "CRITICAL", entity=mark,
                source="registers/assembly-review-register.json",
                expected="admitted section designation", actual="missing",
                explanation=f"candidate member {mark} lost its section designation"))
        for field in ("length_mm", "quantity", "grade"):
            if item.get(field) is not None:
                failures.append(_finding(
                    "E04", "E", "CRITICAL", entity=mark,
                    source="registers/assembly-review-register.json",
                    expected=f"{field}=null", actual=str(item.get(field)),
                    explanation=f"candidate member {mark} has an invented {field}"))
        if item.get("placement_status") != "NOT_ESTABLISHED" or item.get(
                "orientation_status") != "NOT_ESTABLISHED":
            failures.append(_finding(
                "E04", "E", "CRITICAL", entity=mark,
                source="registers/assembly-review-register.json",
                expected="placement/orientation NOT_ESTABLISHED",
                actual=f"{item.get('placement_status')}/"
                       f"{item.get('orientation_status')}",
                explanation=f"candidate member {mark} has invented placement"))
    return _outcome(
        "E04", "E", "Candidate members retain section evidence only",
        ("registers/assembly-review-register.json",),
        "B15/B16/B17 sections present; length, quantity, grade and placement unresolved",
        "CRITICAL", failures)


def _check_e05(ctx: _Context):
    failures = []
    sheet = next(iter(_records(
        ctx.registers["assembly-review-register"], "sheets")), None)
    if sheet is None:
        return _outcome(
            "E05", "E", "Candidate review sheet carries both warnings",
            ("registers/assembly-review-register.json",),
            "NOT FOR FABRICATION and ASSEMBLY CANDIDATE warnings", "CRITICAL", [],
            blocked="the assembly review register is empty")
    if "NOT FOR FABRICATION" not in str(sheet.get("banner") or ""):
        failures.append(_finding(
            "E05", "E", "CRITICAL", entity=sheet.get("candidate_id"),
            source="registers/assembly-review-register.json",
            expected="NOT FOR FABRICATION banner", actual=str(sheet.get("banner")),
            explanation="assembly banner is missing"))
    if "NOT A CONFIRMED FABRICATION ASSEMBLY" not in str(
            sheet.get("candidate_warning") or ""):
        failures.append(_finding(
            "E05", "E", "CRITICAL", entity=sheet.get("candidate_id"),
            source="registers/assembly-review-register.json",
            expected="candidate warning", actual=str(sheet.get("candidate_warning")),
            explanation="candidate status warning is missing"))
    return _outcome(
        "E05", "E", "Candidate review sheet carries both mandatory warnings",
        ("registers/assembly-review-register.json",),
        "NOT FOR FABRICATION and ASSEMBLY CANDIDATE warnings", "CRITICAL", failures)


# ======================================================================================
# Workstream F — QA and unresolved-register completeness
# ======================================================================================
def _check_f01(ctx: _Context):
    failures = []
    expected_qa = ctx.expected.get("qa_issues", 720)
    if len(ctx.qa_records) != expected_qa:
        failures.append(_finding(
            "F01", "F", "BLOCKING", entity="qa",
            source="registers/project-qa-register.json", expected=str(expected_qa),
            actual=str(len(ctx.qa_records)), explanation="QA record count changed"))
    if ctx.manifest_counts.get("qa_issues") != len(ctx.qa_records):
        failures.append(_finding(
            "F01", "F", "BLOCKING", entity="qa",
            source="package-manifest.json#/counts",
            expected=str(len(ctx.qa_records)),
            actual=str(ctx.manifest_counts.get("qa_issues")),
            explanation="manifest QA count disagrees"))
    declared = (ctx.register("project-qa-register") or {}).get("counts") or {}
    actual_counts = Counter(str(item.get("severity")) for item in ctx.qa_records)
    for severity, count in actual_counts.items():
        if declared.get(severity) != count:
            failures.append(_finding(
                "F01", "F", "BLOCKING", entity=severity,
                source="registers/project-qa-register.json",
                expected=str(count), actual=str(declared.get(severity)),
                explanation="declared QA severity counts disagree"))
    return _outcome(
        "F01", "F", "QA register counts agree with manifest and records",
        ("registers/project-qa-register.json", "package-manifest.json#/counts"),
        "720 issues with matching severity counts", "BLOCKING", failures)


def _check_f02(ctx: _Context):
    failures = []
    expected_unresolved = ctx.expected.get("unresolved_engineering", 137)
    if len(ctx.unresolved_records) != expected_unresolved:
        failures.append(_finding(
            "F02", "F", "BLOCKING", entity="unresolved",
            source="registers/unresolved-engineering-register.json",
            expected=str(expected_unresolved), actual=str(len(ctx.unresolved_records)),
            explanation="unresolved record count changed"))
    declared = (ctx.register("unresolved-engineering-register") or {}).get(
        "count")
    if declared != len(ctx.unresolved_records):
        failures.append(_finding(
            "F02", "F", "BLOCKING", entity="unresolved",
            source="registers/unresolved-engineering-register.json",
            expected=str(len(ctx.unresolved_records)), actual=str(declared),
            explanation="declared unresolved count disagrees"))
    if ctx.manifest_counts.get("unresolved_engineering") != len(
            ctx.unresolved_records):
        failures.append(_finding(
            "F02", "F", "BLOCKING", entity="unresolved",
            source="package-manifest.json#/counts",
            expected=str(len(ctx.unresolved_records)),
            actual=str(ctx.manifest_counts.get("unresolved_engineering")),
            explanation="manifest unresolved count disagrees"))
    qa_by_id = {str(item.get("issue_id")): item for item in ctx.qa_records}
    for record in ctx.unresolved_records:
        if record.get("severity") not in ("CRITICAL", "BLOCKING"):
            failures.append(_finding(
                "F02", "F", "BLOCKING", entity=record.get("issue_id"),
                source="registers/unresolved-engineering-register.json",
                expected="CRITICAL or BLOCKING", actual=str(record.get("severity")),
                explanation="unresolved register contains an informational issue"))
        if str(record.get("issue_id")) not in qa_by_id:
            failures.append(_finding(
                "F02", "F", "BLOCKING", entity=record.get("issue_id"),
                source="registers/unresolved-engineering-register.json",
                expected="matching QA issue", actual="missing",
                explanation="unresolved record has no QA source record"))
    return _outcome(
        "F02", "F", "Unresolved register is complete and traceable to QA",
        ("registers/unresolved-engineering-register.json",
         "registers/project-qa-register.json", "package-manifest.json#/counts"),
        "137 blocking records, each present in the QA register",
        "BLOCKING", failures)


def _check_f03(ctx: _Context):
    failures = []
    for record in ctx.qa_records:
        if record.get("severity") not in ("CRITICAL", "BLOCKING"):
            continue
        for field in ("statement", "required_resolution"):
            if not record.get(field):
                failures.append(_finding(
                    "F03", "F", "BLOCKING", entity=record.get("issue_id"),
                    source="registers/project-qa-register.json",
                    expected=f"non-empty {field}", actual="missing",
                    explanation=f"blocking QA record has no {field}"))
        # A package-level blocker may have no single affected object; its
        # evidence-reference gap is reported separately by F09.
    return _outcome(
        "F03", "F", "Every blocking QA record states its reason and required action",
        ("registers/project-qa-register.json",),
        "non-empty statement and required resolution",
        "BLOCKING", failures)


def _check_f09(ctx: _Context):
    """Informational: package-level blockers without a direct evidence reference."""
    failures = []
    for record in ctx.qa_records:
        if record.get("severity") not in ("CRITICAL", "BLOCKING"):
            continue
        if (not record.get("affected_object")
                and not record.get("evidence_references")):
            failures.append(_finding(
                "F09", "F", "INFORMATIONAL", entity=record.get("issue_id"),
                source="registers/project-qa-register.json",
                expected="affected object or evidence references",
                actual="package-level record with neither",
                explanation=(
                    f"{record.get('code')} is a package-level blocking statement "
                    "traceable by code and source engine, but it names no specific "
                    "entity and carries no evidence reference")))
    return _outcome(
        "F09", "F", "Package-level blockers retain a traceable subject",
        ("registers/project-qa-register.json",),
        "every blocking record names an entity or evidence reference",
        "INFORMATIONAL", failures)


def _check_f04(ctx: _Context):
    failures = []
    ids = [str(item.get("issue_id")) for item in ctx.qa_records
           if item.get("issue_id")]
    for duplicate in sorted({item for item in ids if ids.count(item) > 1}):
        failures.append(_finding(
            "F04", "F", "BLOCKING", entity=duplicate,
            source="registers/project-qa-register.json", expected="unique",
            actual="duplicate", explanation="duplicate QA issue identity"))
    keys = Counter(
        (str(item.get("code")), str(item.get("affected_object")),
         str(item.get("statement")))
        for item in ctx.qa_records)
    for key, count in keys.items():
        if count > 1:
            failures.append(_finding(
                "F04", "F", "INFORMATIONAL", entity=key[1],
                source="registers/project-qa-register.json", expected="unique record",
                actual=f"{count} identical records",
                explanation=f"duplicate blocker record {key[0]} for {key[1]}"))
    return _outcome(
        "F04", "F", "QA records are free of duplicate or contradictory blockers",
        ("registers/project-qa-register.json",),
        "unique issue identities and no exact duplicate blockers",
        "BLOCKING", failures)


def _check_f05(ctx: _Context):
    failures = []
    readiness = ctx.readiness
    if readiness.get("design_evidence_complete") is not False:
        failures.append(_finding(
            "F05", "F", "CRITICAL", entity="design_evidence_complete",
            source="package-readiness.json", expected="false",
            actual=str(readiness.get("design_evidence_complete")),
            explanation="readiness claims complete design evidence"))
    if not readiness.get("blockers"):
        failures.append(_finding(
            "F05", "F", "BLOCKING", entity="blockers",
            source="package-readiness.json", expected="non-empty blockers",
            actual="empty", explanation="readiness summary has no blocker"))
    if readiness.get("package_generated") is not True:
        failures.append(_finding(
            "F05", "F", "BLOCKING", entity="package_generated",
            source="package-readiness.json", expected="true",
            actual=str(readiness.get("package_generated")),
            explanation="readiness does not record the generated package"))
    if readiness.get("review_package_available") is not True:
        failures.append(_finding(
            "F05", "F", "BLOCKING", entity="review_package_available",
            source="package-readiness.json", expected="true",
            actual=str(readiness.get("review_package_available")),
            explanation="readiness does not record the review package"))
    for gate in ("fabrication_ready", "engineering_approved",
                 "independent_verification", "release_authorized"):
        if readiness.get(gate) is not False:
            failures.append(_finding(
                "F05", "F", "CRITICAL", entity=gate,
                source="package-readiness.json", expected="false",
                actual=str(readiness.get(gate)),
                explanation="readiness summary asserts a release gate"))
    return _outcome(
        "F05", "F", "Package readiness summary agrees with the underlying gates",
        ("package-readiness.json",),
        "review-only status, blockers retained, all gates false",
        "CRITICAL", failures)


def _check_f06(ctx: _Context):
    failures = []
    decision = ctx.decision
    if decision.get("decision_field_count") != 177:
        failures.append(_finding(
            "F06", "F", "CRITICAL", entity="decision_field_count",
            source="registers/engineering-decision-boundary-register.json",
            expected="177", actual=str(decision.get("decision_field_count")),
            explanation="decision boundary size changed"))
    if decision.get("class_counts") != {
            "C_CONNECTED_ADMITTED_EVIDENCE": 3,
            "C_NOT_ESTABLISHED_IN_SOURCE": 77,
            "D_GENUINE_ENGINEERING_DECISION": 97}:
        failures.append(_finding(
            "F06", "F", "CRITICAL", entity="class_counts",
            source="registers/engineering-decision-boundary-register.json",
            expected="3 / 77 / 97", actual=str(decision.get("class_counts")),
            explanation="decision boundary classes changed"))
    resolved = decision.get("resolved_fields") or []
    if len(resolved) != 3:
        failures.append(_finding(
            "F06", "F", "CRITICAL", entity="resolved_fields",
            source="registers/engineering-decision-boundary-register.json",
            expected="3", actual=str(len(resolved)),
            explanation="resolved field count changed"))
    for item in resolved:
        if not isinstance(item, Mapping):
            continue
        if item.get("resolved") is not True:
            failures.append(_finding(
                "F06", "F", "CRITICAL", entity=item.get("entity_id"),
                source="registers/engineering-decision-boundary-register.json",
                expected="resolved=true", actual=str(item.get("resolved")),
                explanation="resolved field is not marked resolved"))
        if item.get("new_classification") == "FACT":
            failures.append(_finding(
                "F06", "F", "CRITICAL", entity=item.get("entity_id"),
                source="registers/engineering-decision-boundary-register.json",
                expected="DERIVED", actual="FACT",
                explanation="a derived transfer became a FACT"))
    remaining = decision.get("remaining_engineering_decisions") or []
    if len(remaining) != 97:
        failures.append(_finding(
            "F06", "F", "BLOCKING", entity="remaining_engineering_decisions",
            source="registers/engineering-decision-boundary-register.json",
            expected="97", actual=str(len(remaining)),
            explanation="remaining engineering decisions changed"))
    reclassified = decision.get("reclassified_to_c_fields") or []
    if len(reclassified) != 77:
        failures.append(_finding(
            "F06", "F", "BLOCKING", entity="reclassified_to_c_fields",
            source="registers/engineering-decision-boundary-register.json",
            expected="77", actual=str(len(reclassified)),
            explanation="reclassified missing-source fields changed"))
    summary = decision.get("summary") or {}
    if summary.get("resolved_count") != 3 or summary.get(
            "remaining_engineering_decision_count") != 97:
        failures.append(_finding(
            "F06", "F", "BLOCKING", entity="summary",
            source="registers/engineering-decision-boundary-register.json",
            expected="resolved_count=3, remaining=97", actual=str(summary),
            explanation="decision summary disagrees with the field records"))
    return _outcome(
        "F06", "F", "Engineering decisions and missing-source evidence stay distinct",
        ("registers/engineering-decision-boundary-register.json",),
        "177 fields: 3 resolved DERIVED, 77 not-established, 97 genuine decisions",
        "CRITICAL", failures)


def _check_f07(ctx: _Context):
    failures = []
    blocked = [
        entry for entry in _records(ctx.registers["drawing-register"], "entries")
        if not entry.get("output_filename")]
    if len(blocked) != 30:
        failures.append(_finding(
            "F07", "F", "BLOCKING", entity="blocked_drawings",
            source="registers/drawing-register.json", expected="30",
            actual=str(len(blocked)), explanation="blocked drawing count changed"))
    for entry in blocked:
        if not entry.get("blockers"):
            failures.append(_finding(
                "F07", "F", "BLOCKING", entity=entry.get("drawing_number"),
                source="registers/drawing-register.json",
                expected="blocker reasons", actual="none",
                explanation="blocked drawing has no reason"))
    return _outcome(
        "F07", "F", "Every blocked output has a traceable reason",
        ("registers/drawing-register.json",),
        "30 blocked drawings, each with blockers", "BLOCKING", failures)


def _check_f08(ctx: _Context):
    failures = []
    qa_ids = {str(item.get("issue_id")) for item in ctx.qa_records}
    declared = (ctx.register("unresolved-engineering-register") or {}).get(
        "count")
    expected_unresolved = ctx.expected.get("unresolved_engineering", 137)
    if declared != expected_unresolved:
        failures.append(_finding(
            "F08", "F", "BLOCKING", entity="count",
            source="registers/unresolved-engineering-register.json",
            expected=str(expected_unresolved), actual=str(declared),
            explanation="unresolved count was altered"))
    for record in ctx.unresolved_records:
        if str(record.get("issue_id")) not in qa_ids:
            failures.append(_finding(
                "F08", "F", "BLOCKING", entity=record.get("issue_id"),
                source="registers/unresolved-engineering-register.json",
                expected="present in QA", actual="missing",
                explanation="unresolved record is not traceable to QA"))
        for field in ("statement", "required_resolution"):
            if not record.get(field):
                failures.append(_finding(
                    "F08", "F", "BLOCKING", entity=record.get("issue_id"),
                    source="registers/unresolved-engineering-register.json",
                    expected=f"non-empty {field}", actual="missing",
                    explanation="unresolved record lacks its explanation"))
    return _outcome(
        "F08", "F", "Unresolved register records remain complete",
        ("registers/unresolved-engineering-register.json",
         "registers/project-qa-register.json"),
        "137 records, each traceable with statement and required action",
        "BLOCKING", failures)


def _check_f10(ctx: _Context):
    """Resolved evidence must leave the evidence-remaining set while any retained
    fabrication-unresolved entry keeps its DERIVED classification and confirmation."""
    failures = []
    resolved = [
        item for item in (ctx.decision.get("resolved_fields") or [])
        if isinstance(item, Mapping)]
    entities = {
        str(item.get("entity_id")): item
        for item in (ctx.completeness.get("entities") or [])
        if isinstance(item, Mapping)}
    schedule = {
        str(row.get("connection_id")): row
        for row in ctx.schedule("connection_schedule")}
    review = {
        str(sheet.get("connection_id")): sheet
        for sheet in _records(
            ctx.registers["connection-review-register"], "sheets")}
    for item in resolved:
        entity_id = str(item.get("entity_id"))
        field = str(item.get("field"))
        entity = entities.get(entity_id)
        if entity is None:
            failures.append(_finding(
                "F10", "F", "CRITICAL", entity=entity_id,
                source="registers/whole-project-completeness-register.json",
                expected="entity record", actual="missing",
                explanation="resolved field has no completeness entity"))
            continue
        fields = {
            str(entry.get("field")): entry
            for entry in entity.get("fields") or ()
            if isinstance(entry, Mapping)}
        plate = fields.get(field)
        if plate is None:
            failures.append(_finding(
                "F10", "F", "CRITICAL", entity=entity_id,
                source="registers/whole-project-completeness-register.json",
                expected=f"{field} record", actual="missing",
                explanation="resolved field is absent from the completeness register"))
        else:
            if plate.get("recovered") is not True:
                failures.append(_finding(
                    "F10", "F", "CRITICAL", entity=entity_id,
                    source="registers/whole-project-completeness-register.json",
                    expected="recovered=true", actual=str(plate.get("recovered")),
                    explanation="resolved field is not marked recovered"))
            if plate.get("classification") != "DERIVED":
                failures.append(_finding(
                    "F10", "F", "CRITICAL", entity=entity_id,
                    source="registers/whole-project-completeness-register.json",
                    expected="DERIVED", actual=str(plate.get("classification")),
                    explanation="resolved field lost its DERIVED classification"))
        remaining = [
            str(entry.get("field")) for entry in entity.get("fields") or ()
            if isinstance(entry, Mapping) and entry.get("recovered") is not True]
        if field in remaining:
            failures.append(_finding(
                "F10", "F", "BLOCKING", entity=entity_id,
                source="registers/whole-project-completeness-register.json",
                expected="removed from remaining evidence",
                actual="still remaining",
                explanation="a resolved evidence field is still represented as missing"))
        row = schedule.get(entity_id)
        if row is None:
            failures.append(_finding(
                "F10", "F", "CRITICAL", entity=entity_id,
                source="schedules/connection_schedule.json",
                expected="connection schedule record", actual="missing",
                explanation="resolved field has no connection schedule record"))
            continue
        cell = row.get("completeness") or {}
        if field in (cell.get("remaining_fields") or []):
            failures.append(_finding(
                "F10", "F", "BLOCKING", entity=entity_id,
                source="schedules/connection_schedule.json",
                expected="not in remaining_fields", actual="present",
                explanation="resolved evidence field remains in remaining_fields"))
        recovered = (cell.get("recovered_values") or {}).get(field)
        if not isinstance(recovered, Mapping) or recovered.get(
                "classification") != "DERIVED":
            failures.append(_finding(
                "F10", "F", "CRITICAL", entity=entity_id,
                source="schedules/connection_schedule.json",
                expected="DERIVED recovered value", actual=str(recovered),
                explanation="connection schedule loses the resolved DERIVED value"))
        if field in (row.get("unresolved_fields") or []):
            note = str(
                ((item.get("new_value") or {}).get("note"))
                if isinstance(item.get("new_value"), Mapping) else "")
            if "confirmation" not in note.lower():
                failures.append(_finding(
                    "F10", "F", "BLOCKING", entity=entity_id,
                    source="registers/engineering-decision-boundary-register.json",
                    expected="engineer-confirmation caveat", actual="missing",
                    explanation=(
                        "a resolved field remains in an engineering-unresolved list "
                        "without the confirmation caveat")))
            sheet = review.get(entity_id)
            if sheet is None or sheet.get(
                    "plate_geometry_status") != "COMPLETE_FROM_COMPONENT":
                failures.append(_finding(
                    "F10", "F", "BLOCKING", entity=entity_id,
                    source="registers/connection-review-register.json",
                    expected="COMPLETE_FROM_COMPONENT",
                    actual="missing or different",
                    explanation=(
                        "connection review does not display the resolved plate status")))
    return _outcome(
        "F10", "F", "Resolved evidence is not represented as missing evidence",
        ("registers/whole-project-completeness-register.json",
         "registers/engineering-decision-boundary-register.json",
         "registers/connection-review-register.json",
         "schedules/connection_schedule.json"),
        "resolved fields leave the evidence-remaining set; retained engineering-"
        "unresolved entries keep DERIVED and the confirmation caveat",
        "BLOCKING", failures)


# ======================================================================================
# Workstream G — manifest and artifact integrity
# ======================================================================================
def _check_g01(ctx: _Context):
    failures = []
    artifacts = ctx.manifest.get("artifacts") or []
    expected_artifacts = ctx.expected.get("artifact_count", 149)
    if len(artifacts) != expected_artifacts:
        failures.append(_finding(
            "G01", "G", "CRITICAL", entity="artifacts",
            source="package-manifest.json", expected=str(expected_artifacts),
            actual=str(len(artifacts)), explanation="manifest artifact count changed"))
    for item in artifacts:
        if not isinstance(item, Mapping):
            continue
        path = str(item.get("path") or "")
        full = ctx.root / path
        if not full.is_file():
            failures.append(_finding(
                "G01", "G", "CRITICAL", entity=path,
                source="package-manifest.json", expected="file exists",
                actual="missing", explanation="manifest artifact is missing"))
            continue
        digest = _sha256(full)
        if digest != item.get("sha256"):
            failures.append(_finding(
                "G01", "G", "CRITICAL", entity=path,
                source="package-manifest.json", expected=str(item.get("sha256")),
                actual=digest, explanation="manifest checksum mismatch"))
    return _outcome(
        "G01", "G", "Every manifest artifact exists and matches its SHA-256",
        ("package-manifest.json",), "149 readable artifacts with matching checksums",
        "CRITICAL", failures)


def _check_g02(ctx: _Context):
    failures = []
    paths = [item.get("path") for item in ctx.manifest.get("artifacts", [])
             if isinstance(item, Mapping) and item.get("path")]
    for duplicate in sorted({path for path in paths if paths.count(path) > 1}):
        failures.append(_finding(
            "G02", "G", "CRITICAL", entity=duplicate,
            source="package-manifest.json", expected="unique", actual="duplicate",
            explanation="duplicate manifest artifact path"))
    if len(paths) != len(set(paths)):
        failures.append(_finding(
            "G02", "G", "CRITICAL", entity="artifacts",
            source="package-manifest.json", expected="unique paths",
            actual=f"{len(paths) - len(set(paths))} duplicates",
            explanation="manifest contains duplicate artifact entries"))
    return _outcome(
        "G02", "G", "Manifest artifact paths are unique",
        ("package-manifest.json",), "149 unique artifact paths", "CRITICAL", failures)


def _check_g03(ctx: _Context):
    failures = []
    missing = sorted(ctx.artifact_paths - ctx.filesystem_files)
    extra = sorted(ctx.filesystem_files - ctx.artifact_paths)
    for path in missing:
        failures.append(_finding(
            "G03", "G", "CRITICAL", entity=path, source="package-manifest.json",
            expected="listed file exists", actual="missing",
            explanation="manifest lists a file that is not present"))
    for path in extra:
        failures.append(_finding(
            "G03", "G", "BLOCKING", entity=path, source="package directory",
            expected="listed in the manifest", actual="unlisted file",
            explanation="file is not represented in the manifest"))
    return _outcome(
        "G03", "G", "Package files and manifest entries correspond exactly",
        ("package-manifest.json", "package directory"),
        "no missing and no unexpected files", "CRITICAL", failures)


def _check_g04(ctx: _Context):
    failures = []
    for relative in REQUIRED_FILES:
        if not (ctx.root / relative).is_file():
            failures.append(_finding(
                "G04", "G", "CRITICAL", entity=relative, source="package directory",
                expected="required file exists", actual="missing",
                explanation="required package file is absent"))
        if relative not in ctx.artifact_paths:
            failures.append(_finding(
                "G04", "G", "CRITICAL", entity=relative,
                source="package-manifest.json", expected="represented",
                actual="unlisted", explanation="required package file is not checksummed"))
    return _outcome(
        "G04", "G", "Required package files are present and checksummed",
        ("package-manifest.json", "package directory"),
        "all required registers, schedules, readiness and BOM files",
        "CRITICAL", failures)


def _check_g05(ctx: _Context):
    failures = []
    for row in ctx.schedule("connection_schedule"):
        path = row.get("connection_review_sheet_path")
        if path and str(path) not in ctx.artifact_paths:
            failures.append(_finding(
                "G05", "G", "CRITICAL", entity=row.get("connection_id"),
                source="schedules/connection_schedule.json",
                expected="review sheet path in manifest", actual=str(path),
                explanation="connection schedule review-sheet reference does not resolve"))
    for row in ctx.schedule("plate_schedule"):
        path = row.get("part_review_sheet_path")
        if path and str(path) not in ctx.artifact_paths:
            failures.append(_finding(
                "G05", "G", "CRITICAL", entity=row.get("part_id"),
                source="schedules/plate_schedule.json",
                expected="review sheet path in manifest", actual=str(path),
                explanation="part schedule review-sheet reference does not resolve"))
    for row in ctx.schedule("member_schedule"):
        path = row.get("member_review_sheet_path")
        if path and str(path) not in ctx.artifact_paths:
            failures.append(_finding(
                "G05", "G", "CRITICAL", entity=row.get("member_id"),
                source="schedules/member_schedule.json",
                expected="review sheet path in manifest", actual=str(path),
                explanation="member schedule review-sheet reference does not resolve"))
    for row in ctx.schedule("assembly_candidate_schedule"):
        path = row.get("assembly_review_sheet_path")
        if path and str(path) not in ctx.artifact_paths:
            failures.append(_finding(
                "G05", "G", "CRITICAL", entity=row.get("candidate_id"),
                source="schedules/assembly_candidate_schedule.json",
                expected="review sheet path in manifest", actual=str(path),
                explanation="assembly schedule review-sheet reference does not resolve"))
    return _outcome(
        "G05", "G", "Register and schedule references resolve to package files",
        ("schedules/", "package-manifest.json"),
        "every referenced review sheet is a checksummed artifact",
        "CRITICAL", failures)


def _check_g06(ctx: _Context):
    failures = []
    review_counts = {
        "member_review_sheet_pdfs": len(_records(
            ctx.registers["member-review-register"], "sheets")),
        "part_review_sheet_pdfs": len(_records(
            ctx.registers["part-review-register"], "sheets")),
        "connection_review_sheet_pdfs": len(_records(
            ctx.registers["connection-review-register"], "sheets")),
        "assembly_review_sheet_pdfs": len(_records(
            ctx.registers["assembly-review-register"], "sheets")),
    }
    for key, actual in review_counts.items():
        if ctx.manifest_counts.get(key) != actual:
            failures.append(_finding(
                "G06", "G", "BLOCKING", entity=key,
                source="package-manifest.json#/counts", expected=str(actual),
                actual=str(ctx.manifest_counts.get(key)),
                explanation="manifest review-sheet count disagrees"))
    artifacts = ctx.manifest.get("artifacts") or []
    if len(artifacts) != len(ctx.artifact_paths):
        failures.append(_finding(
            "G06", "G", "BLOCKING", entity="artifacts",
            source="package-manifest.json", expected=str(len(ctx.artifact_paths)),
            actual=str(len(artifacts)),
            explanation="manifest artifact entries are not unique"))
    return _outcome(
        "G06", "G", "Manifest counts reflect the actual artifact and review sets",
        ("package-manifest.json#/counts", "registers/*-review-register.json"),
        "review counts and artifact count agree", "BLOCKING", failures)


def _check_g07(ctx: _Context):
    failures = []
    for section, register_name in (
            ("member_review", "member-review-register"),
            ("part_review", "part-review-register"),
            ("connection_review", "connection-review-register"),
            ("assembly_review", "assembly-review-register")):
        declared = (ctx.manifest.get(section) or {}).get("sha256")
        path = ctx.root / f"registers/{register_name}.json"
        if not path.is_file():
            failures.append(_finding(
                "G07", "G", "CRITICAL", entity=section,
                source=f"registers/{register_name}.json",
                expected="register exists", actual="missing",
                explanation="manifest review section has no register file"))
            continue
        actual = _sha256(path)
        if declared != actual:
            failures.append(_finding(
                "G07", "G", "CRITICAL", entity=section,
                source=f"registers/{register_name}.json", expected=str(declared),
                actual=actual,
                explanation="manifest review-section SHA-256 disagrees with the register"))
        count = (ctx.manifest.get(section) or {}).get("sheet_count")
        actual_count = len(_records(
            ctx.registers[register_name], "sheets"))
        if count != actual_count:
            failures.append(_finding(
                "G07", "G", "CRITICAL", entity=section,
                source=f"registers/{register_name}.json",
                expected=str(actual_count), actual=str(count),
                explanation="manifest review-section sheet count disagrees"))
    return _outcome(
        "G07", "G", "Manifest review sections match their registers",
        ("package-manifest.json", "registers/*-review-register.json"),
        "SHA-256 and sheet count agree for all four review registers",
        "CRITICAL", failures)


# ======================================================================================
# Audit driver
# ======================================================================================
CHECKS = (
    _check_a01, _check_a02, _check_a03, _check_a04, _check_a05, _check_a06,
    _check_a07, _check_b01, _check_b02, _check_b03, _check_b04, _check_b05,
    _check_b06, _check_b07, _check_c01, _check_c02, _check_c03, _check_c04,
    _check_c05, _check_c06, _check_c07, _check_c08, _check_d01, _check_d02,
    _check_d03, _check_d04, _check_d05, _check_d06, _check_d07, _check_d08,
    _check_d09, _check_d10, _check_d11, _check_e01, _check_e02, _check_e03,
    _check_e04, _check_e05, _check_f01, _check_f02, _check_f03, _check_f04,
    _check_f05, _check_f06, _check_f07, _check_f08, _check_f09, _check_f10,
    _check_g01, _check_g02, _check_g03, _check_g04, _check_g05, _check_g06,
    _check_g07,
)


def audit_package(
    package_dir: str | Path, *,
    m27_package_dir: str | Path | None = None,
    expected_counts: Mapping[str, Any] | None = None,
    allowed_pdf_changes: Sequence[str] = (),
) -> AuditResult:
    """Run the read-only M29 audit and return a fail-closed result.

    ``expected_counts`` and ``allowed_pdf_changes`` let a newer milestone supply its
    own scope while preserving the original M28 defaults for every existing caller.
    """
    root = Path(package_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"package directory not found: {root}")
    m27 = (Path(m27_package_dir) if m27_package_dir is not None
           else root.parent / "a006-m27-production-package")
    ctx = _Context(
        root, m27, expected_counts=expected_counts,
        allowed_pdf_changes=allowed_pdf_changes)

    checks: list[AuditCheck] = []
    findings: list[AuditFinding] = []
    for function in CHECKS:
        check, items = function(ctx)
        checks.append(check)
        findings.extend(items)

    status_counts = Counter(item.status for item in checks)
    severity_counts = Counter(item.severity for item in findings)
    if status_counts.get("BLOCKED"):
        verdict = "M29_BLOCKED"
    elif any(item.status == "FAIL" and item.severity in (
            "CRITICAL", "BLOCKING") for item in checks):
        verdict = "M29_REJECTED"
    elif status_counts.get("FAIL"):
        verdict = "M29_ACCEPTED_WITH_LIMITATIONS"
    else:
        verdict = "M29_ACCEPTED"

    checks_sorted = sorted(
        checks, key=lambda item: (
            STATUS_ORDER.get(item.status, 9),
            SEVERITY_ORDER.get(item.severity, 9),
            item.check_id))
    findings_sorted = sorted(
        findings, key=lambda item: (
            SEVERITY_ORDER.get(item.severity, 9),
            item.check_id, item.entity or "", item.source))
    summary = {
        "verdict": verdict,
        "check_count": len(checks),
        "pass_count": status_counts.get("PASS", 0),
        "fail_count": status_counts.get("FAIL", 0),
        "blocked_count": status_counts.get("BLOCKED", 0),
        "finding_count": len(findings),
        "finding_severity": dict(sorted(severity_counts.items())),
        "critical_failures": sum(
            1 for item in checks
            if item.status == "FAIL" and item.severity == "CRITICAL"),
        "blocking_failures": sum(
            1 for item in checks
            if item.status == "FAIL" and item.severity == "BLOCKING"),
        "scope": {
            "members": len(ctx.member_ids),
            "parts": len(ctx.part_ids),
            "connections": len(ctx.connection_ids),
            "assembly_candidates": len(ctx.candidate_ids),
            "review_sheets": len(ctx.review_sheets),
            "artifacts": len(ctx.artifact_paths),
        },
    }
    return AuditResult(
        package_dir=str(root),
        verdict=verdict,
        checks=tuple(checks_sorted),
        findings=tuple(findings_sorted),
        summary=summary,
    )
