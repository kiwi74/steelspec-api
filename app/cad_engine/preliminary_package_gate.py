"""M31 — preliminary package integrity gate (FS01–FS10).

The gate answers one question: is this package a trustworthy PRELIMINARY REVIEW package?
It does not decide engineering, does not release fabrication and never promotes a field.
It fails closed when a status, conflict, approval marker or drawing banner is missing or
contradictory.

FS01  Every field-status record carries a canonical M31 status.
FS02  Every CONFLICTED field is in the conflict register and the unresolved register.
FS03  No conflicted value is rendered as FACT/SUPPORTED on a schedule or drawing.
FS04  Every ENGINEERING_APPROVAL_REQUIRED field has a required resolution and an unresolved record.
FS05  Every review sheet carries NOT FOR FABRICATION.
FS06  All four fabrication-release gates are false.
FS07  No prohibited fabrication-side source citation enters the package.
FS08  Cross-register status consistency for every conflict.
FS09  Every conflict cites the original detail and M30B, and proposes no replacement value.
FS10  No conflicted field is in a confirmed BOM row.

The gate is read-only.  It reads JSON registers and PDF text; it writes nothing.
"""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    STATUSES,
)

__all__ = [
    "GateCheck",
    "PreliminaryPackageGateResult",
    "evaluate_preliminary_package",
]

GATE_SCHEMA = "steelspec-m31-preliminary-package-gate-1"
REVIEW_BANNER = "NOT FOR FABRICATION"
_PROHIBITED_SOURCE = re.compile(
    r"(?:^|[^A-Z0-9])(A0*6|ASSY|FABS?|ISO)(?:[^A-Z0-9]|$)", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class GateCheck:
    code: str
    status: str
    statement: str
    findings: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.status == "PASS"

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "status": self.status,
            "statement": self.statement,
            "findings": list(self.findings),
        }


@dataclasses.dataclass(frozen=True)
class PreliminaryPackageGateResult:
    package_id: str | None
    checks: tuple[GateCheck, ...]
    statement: str

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_codes(self) -> tuple[str, ...]:
        return tuple(check.code for check in self.checks if not check.passed)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": GATE_SCHEMA,
            "package_id": self.package_id,
            "passed": self.passed,
            "status": "PASS" if self.passed else "BLOCKED",
            "checks": [check.as_mapping() for check in self.checks],
            "failed_codes": list(self.failed_codes),
            "statement": self.statement,
        }


def _read_json(root: Path, relative: str) -> Any:
    path = root / relative
    if not path.is_file():
        raise FileNotFoundError(relative)
    return json.loads(path.read_text(encoding="utf-8"))


def _records(payload: Any, key: str) -> list[Mapping[str, Any]]:
    if isinstance(payload, Mapping):
        rows = payload.get(key)
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, Mapping)]
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, Mapping)]
    return []


def _check(code: str, findings: Sequence[str], statement: str) -> GateCheck:
    values = tuple(findings)
    return GateCheck(
        code=code, status="FAIL" if values else "PASS",
        statement=statement, findings=values)


def _pdf_text(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _find_part_review(root: Path, part_id: str) -> Mapping[str, Any] | None:
    try:
        payload = _read_json(root, "registers/part-review-register.json")
    except FileNotFoundError:
        return None
    for sheet in _records(payload, "sheets"):
        if sheet.get("part_id") == part_id:
            return sheet
    return None


def _find_drawing(root: Path, subject_id: str, category: str) -> Mapping[str, Any] | None:
    try:
        payload = _read_json(root, "registers/drawing-register.json")
    except FileNotFoundError:
        return None
    for row in _records(payload, "entries"):
        if (row.get("related_identity") == subject_id
                and row.get("category") == category
                and row.get("output_filename")):
            return row
    return None


def _field_status_record(
    records: Sequence[Mapping[str, Any]], entity_type: str,
    entity_id: str, field: str,
) -> Mapping[str, Any] | None:
    for row in records:
        if (row.get("entity_type") == entity_type
                and row.get("entity_id") == entity_id
                and row.get("field") == field):
            return row
    return None


def _unresolved_has(
    records: Sequence[Mapping[str, Any]], entity_id: str, field: str | None = None,
    *, code_token: str | None = None,
) -> bool:
    for row in records:
        if row.get("affected_object") != entity_id:
            continue
        text = " ".join(str(row.get(key) or "") for key in (
            "code", "statement", "required_resolution"))
        if field is not None and field not in text:
            continue
        if code_token is not None and code_token not in text.upper():
            continue
        return True
    return False


def evaluate_preliminary_package(
    package_dir: str | Path,
) -> PreliminaryPackageGateResult:
    root = Path(package_dir)
    checks: list[GateCheck] = []
    try:
        manifest = _read_json(root, "package-manifest.json")
    except FileNotFoundError:
        manifest = {}
    package_id = manifest.get("package_id") if isinstance(manifest, Mapping) else None

    # FS01 — canonical status vocabulary.
    fs01: list[str] = []
    try:
        status_register = _read_json(root, "registers/field-status-register.json")
    except FileNotFoundError:
        status_register = None
        fs01.append("registers/field-status-register.json is missing")
    status_records = _records(status_register, "records") if status_register else []
    if status_register is not None and not status_records:
        fs01.append("field-status register has no records")
    for row in status_records:
        if row.get("status") not in STATUSES:
            fs01.append(
                f"{row.get('entity_id')}.{row.get('field')} has invalid status "
                f"{row.get('status')!r}")
        if not row.get("entity_type") or not row.get("entity_id") or not row.get("field"):
            fs01.append("a field-status record is missing entity_type/entity_id/field")
    checks.append(_check(
        "FS01", fs01,
        "Every field-status record carries a canonical M31 status."))

    # FS02 — conflicts are registered and unresolved.
    fs02: list[str] = []
    try:
        conflict_register = _read_json(root, "registers/field-conflict-register.json")
    except FileNotFoundError:
        conflict_register = None
        fs02.append("registers/field-conflict-register.json is missing")
    conflicts = _records(conflict_register, "conflicts") if conflict_register else []
    try:
        unresolved = _read_json(root, "registers/unresolved-engineering-register.json")
    except FileNotFoundError:
        unresolved = None
        fs02.append("registers/unresolved-engineering-register.json is missing")
    unresolved_records = _records(unresolved, "records") if unresolved else []
    if conflict_register is not None and not conflicts:
        fs02.append("field-conflict register has no conflicts")
    for conflict in conflicts:
        entity_type = str(conflict.get("entity_type"))
        entity_id = str(conflict.get("entity_id"))
        field = str(conflict.get("field"))
        row = _field_status_record(status_records, entity_type, entity_id, field)
        if row is None or row.get("status") != CONFLICTED:
            fs02.append(
                f"{entity_id}.{field} is not CONFLICTED in the field-status register")
        if not _unresolved_has(
                unresolved_records, entity_id, field, code_token="CONFLICT"):
            fs02.append(
                f"{entity_id}.{field} is missing from the unresolved-engineering register")
    checks.append(_check(
        "FS02", fs02,
        "Every CONFLICTED field is in the conflict register and the unresolved register."))

    # FS03 — no conflicted value rendered as fact.
    fs03: list[str] = []
    try:
        plate_schedule = _read_json(root, "schedules/plate_schedule.json")
    except FileNotFoundError:
        plate_schedule = None
    plate_rows = _records(plate_schedule, "")
    for conflict in conflicts:
        entity_type = str(conflict.get("entity_type"))
        entity_id = str(conflict.get("entity_id"))
        field = str(conflict.get("field"))
        if entity_type != "PART":
            continue
        row = next(
            (item for item in plate_rows if item.get("part_id") == entity_id), None)
        if row is None:
            fs03.append(f"{entity_id} is missing from plate_schedule.json")
            continue
        if row.get("bolt_grade_status") != CONFLICTED:
            fs03.append(
                f"{entity_id}.bolt_grade_status is {row.get('bolt_grade_status')!r}, "
                "not CONFLICTED")
        if row.get("bolt_grade_admitted") is not False:
            fs03.append(
                f"{entity_id}.bolt_grade_admitted is not False")
        evidence = (row.get("field_evidence") or {}).get(field) or {}
        if isinstance(evidence, Mapping) and evidence.get("classification") in (
                "FACT", "SUPPORTED_WITH_SCOPE_LIMITATION"):
            fs03.append(
                f"{entity_id}.{field} field evidence is still "
                f"{evidence.get('classification')!r}")
        sheet = _find_part_review(root, entity_id)
        if sheet is None:
            fs03.append(f"{entity_id} is missing from part-review-register.json")
        else:
            if field not in (sheet.get("conflicted_fields") or ()):
                fs03.append(
                    f"{entity_id} part review sheet does not list {field} as conflicted")
            if REVIEW_BANNER not in str(sheet.get("banner") or "").upper():
                fs03.append(f"{entity_id} part review sheet has no review banner")
            review_path = root / "drawing-production" / str(sheet.get("path") or "")
            if not review_path.is_file():
                fs03.append(f"{entity_id} part review PDF is missing")
            else:
                text = _pdf_text(review_path)
                upper = text.upper()
                if "CONFLICTED" not in upper:
                    fs03.append(f"{entity_id} part review PDF does not print CONFLICTED")
                if "8.8  [SUPPORTED" in text or "8.8 [SUPPORTED" in text:
                    fs03.append(
                        f"{entity_id} part review PDF still shows 8.8 as supported")
        drawing = _find_drawing(root, entity_id, "PART")
        if drawing is None:
            fs03.append(f"{entity_id} has no rendered part drawing")
        else:
            drawing_path = (
                root / "drawing-production" / str(drawing.get("output_filename")))
            if not drawing_path.is_file():
                fs03.append(f"{entity_id} production part PDF is missing")
            else:
                text = _pdf_text(drawing_path)
                upper = text.upper()
                if "GRADE CONFLICTED" not in upper:
                    fs03.append(
                        f"{entity_id} production part PDF has no GRADE CONFLICTED callout")
                if "HOLE DIAMETER NOT STATED" not in upper:
                    fs03.append(
                        f"{entity_id} production part PDF does not withhold the hole diameter")
                if "4 × M16 8.8 — NOMINAL" in text:
                    fs03.append(
                        f"{entity_id} production part PDF still presents 8.8 as the callout")
    checks.append(_check(
        "FS03", fs03,
        "No conflicted value is rendered as FACT/SUPPORTED on a schedule or drawing."))

    # FS04 — approval-required fields have a resolution and unresolved record.
    fs04: list[str] = []
    for row in status_records:
        if row.get("status") != ENGINEERING_APPROVAL_REQUIRED:
            continue
        if not row.get("required_resolution"):
            fs04.append(
                f"{row.get('entity_id')}.{row.get('field')} has no required resolution")
        if not _unresolved_has(
                unresolved_records, str(row.get("entity_id") or ""),
                code_token="APPROVAL"):
            fs04.append(
                f"{row.get('entity_id')}.{row.get('field')} has no approval unresolved record")
    checks.append(_check(
        "FS04", fs04,
        "Every ENGINEERING_APPROVAL_REQUIRED field has a required resolution and an "
        "unresolved record."))

    # FS05 — review banners.
    fs05: list[str] = []
    for relative, key in (
            ("registers/member-review-register.json", "member_id"),
            ("registers/part-review-register.json", "part_id"),
            ("registers/connection-review-register.json", "connection_id"),
            ("registers/assembly-review-register.json", "candidate_id")):
        try:
            payload = _read_json(root, relative)
        except FileNotFoundError:
            fs05.append(f"{relative} is missing")
            continue
        rows = _records(payload, "sheets")
        if not rows:
            fs05.append(f"{relative} has no review sheets")
            continue
        for row in rows:
            banner = str(row.get("banner") or "").upper()
            if REVIEW_BANNER not in banner and not row.get("not_for_fabrication"):
                fs05.append(
                    f"{relative}:{row.get(key)} has no NOT FOR FABRICATION banner")
    checks.append(_check(
        "FS05", fs05,
        "Every review sheet carries NOT FOR FABRICATION."))

    # FS06 — release gates false.
    fs06: list[str] = []
    try:
        readiness = _read_json(root, "package-readiness.json")
    except FileNotFoundError:
        readiness = None
        fs06.append("package-readiness.json is missing")
    if isinstance(readiness, Mapping):
        for gate in (
                "fabrication_ready", "engineering_approved",
                "independent_verification", "release_authorized"):
            if readiness.get(gate) is not False:
                fs06.append(f"{gate} is {readiness.get(gate)!r}, not False")
    checks.append(_check(
        "FS06", fs06,
        "All four fabrication-release gates are false."))

    # FS07 — no prohibited source citation.
    fs07: list[str] = []
    try:
        sources = _read_json(root, "registers/source-revision-register.json")
    except FileNotFoundError:
        sources = None
        fs07.append("registers/source-revision-register.json is missing")
    for source in _records(sources, "sources"):
        # The internal registry ID (for example ``a006-design-structural-38958``) is a
        # SteelSpec source key, not a fabrication-side citation.  Check the document
        # citation/file name/path instead.
        text = " ".join(str(source.get(key) or "") for key in (
            "citation", "document", "path", "file_name"))
        if _PROHIBITED_SOURCE.search(text):
            fs07.append(f"prohibited source citation: {text!r}")
    checks.append(_check(
        "FS07", fs07,
        "No prohibited fabrication-side source citation enters the package."))

    # FS08 — cross-register status consistency.
    fs08: list[str] = []
    try:
        bom = _read_json(root, "bom/bill-of-materials.json")
    except FileNotFoundError:
        bom = None
    bom_rows = _records(bom, "rows")
    for conflict in conflicts:
        entity_type = str(conflict.get("entity_type"))
        entity_id = str(conflict.get("entity_id"))
        field = str(conflict.get("field"))
        row = _field_status_record(status_records, entity_type, entity_id, field)
        if row is None or row.get("status") != CONFLICTED:
            fs08.append(f"{entity_id}.{field} field-status is not CONFLICTED")
        if entity_type == "PART":
            plate = next(
                (item for item in plate_rows if item.get("part_id") == entity_id), None)
            if plate is None or plate.get("bolt_grade_status") != CONFLICTED:
                fs08.append(f"{entity_id} plate schedule is not CONFLICTED")
            sheet = _find_part_review(root, entity_id)
            if sheet is None or field not in (sheet.get("conflicted_fields") or ()):
                fs08.append(f"{entity_id} part review register is not CONFLICTED")
            bom_row = next(
                (item for item in bom_rows if item.get("steel_spec_id") == entity_id),
                None)
            if bom_row is None or bom_row.get("bolt_grade_status") != CONFLICTED:
                fs08.append(f"{entity_id} BOM row is not CONFLICTED")
    checks.append(_check(
        "FS08", fs08,
        "Cross-register status consistency holds for every conflict."))

    # FS09 — conflict citation and no-replacement-value rules.
    fs09: list[str] = []
    for conflict in conflicts:
        citations = [str(item) for item in (conflict.get("citations") or ())]
        if not any("M30B" in item for item in citations):
            fs09.append(
                f"{conflict.get('conflict_id')} does not cite M30B")
        if not any("M30B" not in item for item in citations):
            fs09.append(
                f"{conflict.get('conflict_id')} does not cite the original detail")
        if conflict.get("admitted_status") != CONFLICTED:
            fs09.append(
                f"{conflict.get('conflict_id')} admitted_status is not CONFLICTED")
        if conflict.get("no_replacement_value") is not True:
            fs09.append(
                f"{conflict.get('conflict_id')} proposes a replacement value")
        if conflict.get("raw_capture_preserved") is not True:
            fs09.append(
                f"{conflict.get('conflict_id')} does not preserve the raw capture")
    checks.append(_check(
        "FS09", fs09,
        "Every conflict cites the original detail and M30B, and proposes no replacement "
        "value."))

    # FS10 — conflicted fields are not confirmed BOM rows.
    fs10: list[str] = []
    for conflict in conflicts:
        entity_id = str(conflict.get("entity_id"))
        if conflict.get("entity_type") != "PART":
            continue
        bom_row = next(
            (item for item in bom_rows if item.get("steel_spec_id") == entity_id),
            None)
        if bom_row is None:
            fs10.append(f"{entity_id} is missing from the BOM")
            continue
        if bom_row.get("status") in ("ESTABLISHED", "DERIVED"):
            fs10.append(f"{entity_id} BOM row is {bom_row.get('status')}")
        if bom_row.get("bolt_grade_admitted") is not False:
            fs10.append(f"{entity_id} BOM bolt grade is not marked not-admitted")
    checks.append(_check(
        "FS10", fs10,
        "No conflicted field is in a confirmed BOM row."))

    return PreliminaryPackageGateResult(
        package_id=package_id,
        checks=tuple(checks),
        statement=(
            "Preliminary review package gate. PASS means the package is internally "
            "consistent for preliminary review only; it does not mean fabrication-ready, "
            "engineering-approved or release-authorised."),
    )
