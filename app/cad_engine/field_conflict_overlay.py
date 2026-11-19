"""M31 — reviewed field-conflict overlay and field-status projection.

WHAT THIS IS
============
A typed, cited record of a field whose recorded value is NOT admitted because the original
design evidence does not support it.  The first (and, in M31, only) record is:

    SS-PT-0014.bolt_grade
        recorded value: 8.8  (M13 capture, retained as historical evidence)
        admitted status: CONFLICTED
        original detail: 41/S101 prints "10mm PL + 4 - M16 CHEMSETS"; the detail prints no
        grade for the four chemical anchors.  The "2 - M16 8.8/S BOLTS" belong to the
        separate 10mm web cleat SS-PT-0013.
        resolution: M30C Q5, responsible structural engineer.

THE HARD RULES
==============
1. The overlay NEVER replaces the recorded value, never invents a replacement grade and never
   promotes the field to FACT or DERIVED.
2. The recorded value is preserved on the part and in the raw-capture registers; the
   ``field_status`` mapping and ``conflicted_fields`` tuple are the only additions.
3. A conflict must cite both the original design detail and the M30B evidence report.
4. A conflict on an unknown entity/field is refused.
5. A conflicted field is not a decided value.  Downstream rendering must show the conflict.

This module is pure apart from the projection helpers: it reads no PDF, database or file.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    NOT_ESTABLISHED,
    STATUSES,
    is_decided,
    resolve_status,
    status_for_value,
    translate_completeness_classification,
    translate_component_classification,
    translate_component_status,
    validate_status,
)

__all__ = [
    "FieldConflict",
    "ConflictRefused",
    "validate_conflict",
    "validate_conflicts",
    "apply_conflicts_to_parts",
    "conflict_for",
    "conflicts_for_entity",
    "build_field_conflict_register",
    "build_field_status_register",
    "conflict_as_mapping",
]

FIELD_STATUS_REGISTER_SCHEMA = "steelspec-field-status-register-1"
FIELD_CONFLICT_REGISTER_SCHEMA = "steelspec-field-conflict-register-1"

#: The M30B report filename contains "A006" as a SteelSpec milestone label; it is an
#: evidence reference, not an A006 design authority.  Only external fabrication-side
#: sources are refused in a conflict citation.  The package source register separately
#: refuses A006 as a generation source.
_PROHIBITED_SOURCE = re.compile(
    r"(?:^|[^A-Z0-9])(ASSY|FABS?|ISO)(?:[^A-Z0-9]|$)", re.IGNORECASE)


class ConflictRefused(ValueError):
    """The conflict overlay is malformed, unsupported or would invent a value."""


@dataclasses.dataclass(frozen=True)
class FieldConflict:
    """One reviewed field conflict.

    ``recorded_value`` is what the package historically recorded.  It is evidence of the
    capture, not an admitted design value.  ``admitted_status`` is the M31 status for the
    field and must be ``CONFLICTED``.
    """

    conflict_id: str
    entity_type: str
    entity_id: str
    field: str
    recorded_value: Any
    recorded_value_source: str
    original_design_evidence: str
    citations: tuple[str, ...]
    required_resolution: str
    resolution_authority: str
    admitted_status: str = CONFLICTED
    no_replacement_value: bool = True
    raw_capture_preserved: bool = True

    def statement(self) -> str:
        return (
            f"{self.field} is CONFLICTED. Recorded value {self.recorded_value!r} "
            f"({self.recorded_value_source}). {self.original_design_evidence} "
            f"Required resolution: {self.required_resolution} "
            f"Authority: {self.resolution_authority}.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "recorded_value": self.recorded_value,
            "recorded_value_source": self.recorded_value_source,
            "admitted_status": self.admitted_status,
            "original_design_evidence": self.original_design_evidence,
            "citations": list(self.citations),
            "required_resolution": self.required_resolution,
            "resolution_authority": self.resolution_authority,
            "no_replacement_value": self.no_replacement_value,
            "raw_capture_preserved": self.raw_capture_preserved,
            "statement": self.statement(),
        }


def conflict_as_mapping(conflict: FieldConflict) -> dict[str, Any]:
    return conflict.as_mapping()


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConflictRefused(f"{name} must be a non-empty string.")
    return value.strip()


def validate_conflict(conflict: FieldConflict) -> FieldConflict:
    if not isinstance(conflict, FieldConflict):
        raise ConflictRefused("conflict must be a FieldConflict.")
    _text(conflict.conflict_id, "conflict_id")
    if conflict.entity_type not in ("PART", "MEMBER", "CONNECTION", "ASSEMBLY"):
        raise ConflictRefused(
            "entity_type must be PART, MEMBER, CONNECTION or ASSEMBLY.")
    _text(conflict.entity_id, "entity_id")
    _text(conflict.field, "field")
    if conflict.recorded_value is None:
        raise ConflictRefused("recorded_value must not be None.")
    _text(conflict.recorded_value_source, "recorded_value_source")
    _text(conflict.original_design_evidence, "original_design_evidence")
    _text(conflict.required_resolution, "required_resolution")
    _text(conflict.resolution_authority, "resolution_authority")
    if conflict.admitted_status != CONFLICTED:
        raise ConflictRefused(
            f"admitted_status must be {CONFLICTED!r} (got {conflict.admitted_status!r}).")
    if conflict.no_replacement_value is not True:
        raise ConflictRefused(
            "a conflict must not propose a replacement value "
            "(no_replacement_value must be True).")
    if conflict.raw_capture_preserved is not True:
        raise ConflictRefused(
            "a conflict must preserve the raw capture (raw_capture_preserved must be True).")
    citations = tuple(conflict.citations or ())
    if len(citations) < 2:
        raise ConflictRefused(
            "a conflict must cite both the original design detail and the M30B report.")
    for citation in citations:
        text = _text(citation, "citation")
        if _PROHIBITED_SOURCE.search(text):
            raise ConflictRefused(
                f"a prohibited fabrication-side citation is not allowed: {text!r}")
    if not any("M30B" in citation for citation in citations):
        raise ConflictRefused("a conflict must cite the M30B evidence report.")
    if not any("M30B" not in citation for citation in citations):
        raise ConflictRefused("a conflict must cite the original design detail.")
    return conflict


def validate_conflicts(
    conflicts: Iterable[FieldConflict],
) -> tuple[FieldConflict, ...]:
    values = tuple(conflicts or ())
    seen: set[tuple[str, str, str]] = set()
    for conflict in values:
        validate_conflict(conflict)
        key = (conflict.entity_type, conflict.entity_id, conflict.field)
        if key in seen:
            raise ConflictRefused(f"duplicate conflict for {key}.")
        seen.add(key)
    return values


def conflict_for(
    conflicts: Sequence[FieldConflict], entity_type: str, entity_id: str,
    field: str,
) -> FieldConflict | None:
    for conflict in conflicts:
        if (conflict.entity_type == entity_type
                and conflict.entity_id == entity_id
                and conflict.field == field):
            return conflict
    return None


def conflicts_for_entity(
    conflicts: Sequence[FieldConflict], entity_type: str, entity_id: str,
) -> tuple[FieldConflict, ...]:
    return tuple(
        conflict for conflict in conflicts
        if conflict.entity_type == entity_type
        and conflict.entity_id == entity_id)


def apply_conflicts_to_parts(
    parts: Sequence[Any], conflicts: Sequence[FieldConflict],
) -> tuple[Any, ...]:
    """Add conflict status to parts WITHOUT changing their recorded values.

    The part's recorded attribute (for example ``bolt_grade == "8.8"``) is compared with the
    conflict's ``recorded_value``.  A mismatch is refused: the overlay may only annotate the
    value the package actually recorded.
    """
    validated = validate_conflicts(conflicts)
    if not validated:
        return tuple(parts)
    updated: list[Any] = []
    for part in parts:
        matching = conflicts_for_entity(validated, "PART", part.part_id)
        if not matching:
            updated.append(part)
            continue
        field_status = dict(getattr(part, "field_status", {}) or {})
        conflicted_fields = set(getattr(part, "conflicted_fields", ()) or ())
        conflict_statements = dict(
            getattr(part, "conflict_statements", {}) or {})
        conflict_ids = dict(getattr(part, "conflict_ids", {}) or {})
        for conflict in matching:
            if not hasattr(part, conflict.field):
                raise ConflictRefused(
                    f"{part.part_id} has no field {conflict.field!r}.")
            current = getattr(part, conflict.field)
            if current != conflict.recorded_value:
                raise ConflictRefused(
                    f"{part.part_id}.{conflict.field} records {current!r}, not the "
                    f"conflict's recorded value {conflict.recorded_value!r}.")
            field_status[conflict.field] = CONFLICTED
            conflicted_fields.add(conflict.field)
            conflict_statements[conflict.field] = conflict.statement()
            conflict_ids[conflict.field] = conflict.conflict_id
        updated.append(dataclasses.replace(
            part,
            field_status=field_status,
            conflicted_fields=tuple(sorted(conflicted_fields)),
            conflict_statements=conflict_statements,
            conflict_ids=conflict_ids,
        ))
    return tuple(updated)


# ======================================================================================
# Projections
# ======================================================================================
def _part_field_value(part: Any, field: str) -> Any:
    if field == "fabrication_mark":
        return getattr(part, "fabrication_mark", None)
    if field == "approval_status":
        return getattr(part, "approval_status", None)
    return getattr(part, field, None)


def _part_field_status(part: Any, field: str) -> tuple[str, str | None]:
    overrides = dict(getattr(part, "field_status", {}) or {})
    if field in overrides:
        return validate_status(overrides[field]), "M31_CONFLICT_OVERLAY"
    if field == "approval_status":
        approval = getattr(part, "approval_status", None)
        if approval == "APPROVED_FOR_FABRICATION":
            return FACT, "APPROVAL_RECORDED"
        return ENGINEERING_APPROVAL_REQUIRED, "APPROVAL_ABSENT"
    if field == "fabrication_mark":
        return NOT_ESTABLISHED, "NO_APPROVED_FABRICATION_MARK"
    value = _part_field_value(part, field)
    source_status = None
    evidence_status = getattr(part, "field_evidence_status", None) or {}
    if isinstance(evidence_status, Mapping):
        source_status = evidence_status.get(field)
    translated = (
        translate_component_status(source_status)
        if source_status is not None else None)
    if translated is not None:
        return translated, source_status
    if source_status is not None:
        # M2 re-audit F2: a supplied evidence status the vocabulary cannot read
        # (OBSERVED, CONFIRMED, ASSUMED, CANDIDATE, anything else) must never be
        # rescued into FACT just because the field has a value. Fail closed.
        return NOT_ESTABLISHED, f"UNRECOGNISED_EVIDENCE_STATUS:{source_status!r}"
    if field == "weld_evidence" and value is None:
        return NOT_ESTABLISHED, "NO_WELD_CALL_OUT_NOT_NO_WELD"
    return status_for_value(value), None


def _part_rows(part: Any, conflicts: Sequence[FieldConflict]) -> list[dict[str, Any]]:
    fields = (
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
        "hole_count", "hole_diameter_mm", "hole_centres_mm",
        "bolt_quantity", "bolt_size", "bolt_grade",
        "material_grade", "quantity", "weld_evidence",
        "approval_status", "fabrication_mark",
    )
    rows: list[dict[str, Any]] = []
    for field in fields:
        status, source_status = _part_field_status(part, field)
        conflict = conflict_for(conflicts, "PART", part.part_id, field)
        if conflict is not None:
            status = CONFLICTED
        rows.append({
            "entity_type": "PART",
            "entity_id": part.part_id,
            "field": field,
            "status": status,
            "admitted": is_decided(status),
            "value": _part_field_value(part, field),
            "source_status": source_status,
            "citation": getattr(part, "citation", None),
            "conflict_id": conflict.conflict_id if conflict is not None else None,
            "required_resolution": (
                conflict.required_resolution if conflict is not None else
                "Obtain the engineer's structured approval."
                if status == ENGINEERING_APPROVAL_REQUIRED else None),
        })
    return rows


_MEMBER_FIELDS = (
    "section", "length", "quantity", "grade", "grid_reference", "level",
    "orientation", "start", "end", "detail_reference",
)


def _member_rows(member: Any, conflicts: Sequence[FieldConflict]) -> list[dict[str, Any]]:
    classifications = dict(getattr(member, "field_classifications", {}) or {})
    rows: list[dict[str, Any]] = []
    for field in _MEMBER_FIELDS:
        value = (
            getattr(member, f"{field}_mm", None)
            if field == "length" else getattr(member, field, None))
        status = classifications.get(field)
        if status is None:
            status = status_for_value(value)
        else:
            status = validate_status(status)
        conflict = conflict_for(conflicts, "MEMBER", member.member_id, field)
        if conflict is not None:
            status = CONFLICTED
        rows.append({
            "entity_type": "MEMBER",
            "entity_id": member.member_id,
            "field": field,
            "status": status,
            "admitted": is_decided(status),
            "value": value,
            "source_status": classifications.get(field),
            "citation": (
                member.citations[0] if getattr(member, "citations", ()) else None),
            "conflict_id": conflict.conflict_id if conflict is not None else None,
            "required_resolution": (
                conflict.required_resolution if conflict is not None else
                "Obtain the engineer's structured approval."
                if status == ENGINEERING_APPROVAL_REQUIRED else None),
        })
    return rows


def _connection_rows(
    connection: Any, conflicts: Sequence[FieldConflict],
) -> list[dict[str, Any]]:
    evidence = dict(getattr(connection, "connection_field_evidence", {}) or {})
    rows: list[dict[str, Any]] = []
    if not evidence:
        evidence = {}
    for field, entry in sorted(evidence.items()):
        item = dict(entry) if isinstance(entry, Mapping) else {}
        raw = item.get("classification")
        status = translate_completeness_classification(raw) or NOT_ESTABLISHED
        conflict = conflict_for(
            conflicts, "CONNECTION", connection.connection_id, field)
        if conflict is not None:
            status = CONFLICTED
        rows.append({
            "entity_type": "CONNECTION",
            "entity_id": connection.connection_id,
            "field": field,
            "status": status,
            "admitted": is_decided(status),
            "value": item.get("value"),
            "source_status": raw,
            "citation": getattr(connection, "citation", None),
            "conflict_id": conflict.conflict_id if conflict is not None else None,
            "required_resolution": (
                conflict.required_resolution if conflict is not None else
                "Obtain the engineer's structured approval."
                if status == ENGINEERING_APPROVAL_REQUIRED else None),
        })
    if "approval" not in evidence:
        rows.append({
            "entity_type": "CONNECTION",
            "entity_id": connection.connection_id,
            "field": "approval",
            "status": ENGINEERING_APPROVAL_REQUIRED,
            "admitted": False,
            "value": getattr(connection, "approval_status", None),
            "source_status": "APPROVAL_ABSENT",
            "citation": getattr(connection, "citation", None),
            "conflict_id": None,
            "required_resolution": "Obtain the engineer's structured approval.",
        })
    return rows


def build_field_status_register(
    package: Any, conflicts: Sequence[FieldConflict], *,
    generated_on: str,
) -> dict[str, Any]:
    validated = validate_conflicts(conflicts)
    records: list[dict[str, Any]] = []
    for part in getattr(package, "parts", ()) or ():
        records.extend(_part_rows(part, validated))
    for member in getattr(package, "members", ()) or ():
        records.extend(_member_rows(member, validated))
    for connection in getattr(package, "connections", ()) or ():
        records.extend(_connection_rows(connection, validated))
    status_counts = {
        status: sum(1 for row in records if row["status"] == status)
        for status in STATUSES
    }
    return {
        "schema": FIELD_STATUS_REGISTER_SCHEMA,
        "package_id": getattr(
            getattr(package, "identity", None), "package_id", None),
        "generated_on": generated_on,
        "record_count": len(records),
        "status_counts": status_counts,
        "conflict_count": sum(
            1 for row in records if row["status"] == CONFLICTED),
        "records": records,
        "statement": (
            "One canonical M31 status per part, member and connection field. A "
            "CONFLICTED field is not a decided value; it is exposed, never resolved by "
            "inference."),
    }


def build_field_conflict_register(
    package_id: str | None, conflicts: Sequence[FieldConflict], *,
    generated_on: str,
) -> dict[str, Any]:
    validated = validate_conflicts(conflicts)
    return {
        "schema": FIELD_CONFLICT_REGISTER_SCHEMA,
        "package_id": package_id,
        "generated_on": generated_on,
        "count": len(validated),
        "conflicts": [conflict.as_mapping() for conflict in validated],
        "statement": (
            "Reviewed field conflicts. Each record preserves the recorded value, cites the "
            "original design detail and M30B, and requires an engineer's written resolution. "
            "No replacement value is proposed."),
    }
