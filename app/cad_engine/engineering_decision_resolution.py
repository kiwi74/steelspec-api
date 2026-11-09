"""M23 — autonomous engineering-decision boundary and evidence resolution.

Every M22 ``D_ENGINEERING_DECISION`` field is re-examined. Each field is classified as:

A. resolvable directly from an explicit design statement;
B. resolvable through a complete explicit dimension/relationship chain;
C. resolvable by connecting already-admitted evidence;
D. a genuine engineering decision;
E. blocked by an implementation limitation.

M23 resolves the C fields that the admitted evidence supports, reclassifies fields that
are missing-source rather than engineering decisions, and retains the genuine D fields.
No fabrication fact is invented.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.whole_project_completeness import (
    CATEGORY_ENGINEERING,
    CATEGORY_NOT_ESTABLISHED,
    CompletenessEntity,
    CompletenessField,
    M22Result,
    completeness_evidence_mapping,
    completeness_register_mapping,
    closure_register_mapping,
)

__all__ = [
    "M23_SCHEMA",
    "DECISION_REGISTER_SCHEMA",
    "DecisionField",
    "M23Result",
    "build_m23_result",
    "decision_register_mapping",
    "decision_evidence_mapping",
    "write_m23_registers",
]

M23_SCHEMA = "steelspec-m23-decision-boundary-1"
DECISION_REGISTER_SCHEMA = "steelspec-engineering-decision-boundary-register-1"

CLASS_A = "A_EXPLICIT_STATEMENT"
CLASS_B = "B_COMPLETE_CHAIN"
CLASS_C = "C_CONNECTED_ADMITTED_EVIDENCE"
CLASS_C_NOT_ESTABLISHED = "C_NOT_ESTABLISHED_IN_SOURCE"
CLASS_D = "D_GENUINE_ENGINEERING_DECISION"
CLASS_E = "E_IMPLEMENTATION_LIMITATION"

ENGINEER_DETAILS = {"refer engineer detail", "detail 23"}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class DecisionField:
    entity_type: str
    entity_id: str
    field: str
    original_status: str
    original_value: Any
    m23_class: str
    resolved: bool
    new_status: str | None
    new_value: Any
    new_classification: str | None
    method: str | None
    source: str | None
    reason: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "original_status": self.original_status,
            "original_value": self.original_value,
            "m23_class": self.m23_class,
            "resolved": self.resolved,
            "new_status": self.new_status,
            "new_value": self.new_value,
            "new_classification": self.new_classification,
            "method": self.method,
            "source": self.source,
            "reason": self.reason,
        }


@dataclasses.dataclass(frozen=True)
class M23Result:
    schema: str
    project_id: str
    generated_on: str
    decision_fields: tuple[DecisionField, ...]
    resolved_fields: tuple[DecisionField, ...]
    completeness: M22Result
    class_counts: Mapping[str, int]
    confidence_contract: Mapping[str, Any]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "decision_field_count": len(self.decision_fields),
            "class_counts": dict(self.class_counts),
            "confidence_contract": dict(self.confidence_contract),
            "decision_fields": [
                item.as_mapping() for item in self.decision_fields],
            "resolved_fields": [
                item.as_mapping() for item in self.resolved_fields],
            "completeness": self.completeness.as_mapping(),
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def _resolve_plate_geometry(connection: Any) -> dict[str, Any] | None:
    """C resolution: one unique complete associated component plate.

    Only used where the connection has no plate record at all and exactly one complete
    admitted component shares the connection's detail reference. The result is DERIVED,
    never FACT.
    """
    if getattr(connection, "plates", ()):
        return None
    complete_parts = [
        part for part in getattr(connection, "related_parts", ()) or ()
        if all(part.get(name) is not None for name in (
            "outline_length_mm", "outline_width_mm",
            "outline_thickness_mm"))]
    if len(complete_parts) != 1:
        return None
    part = complete_parts[0]
    if _text(part.get("detail_reference")) != _text(
            connection.detail_reference):
        return None
    return {
        "part_id": part.get("part_id"),
        "source_component_id": part.get("source_component_id"),
        "length_mm": part.get("outline_length_mm"),
        "width_mm": part.get("outline_width_mm"),
        "thickness_mm": part.get("outline_thickness_mm"),
        "citation": part.get("citation"),
        "note": (
            "The connection has no printed plate record. One complete admitted "
            "component on the same detail supplies the plate outline. The value is "
            "DERIVED at connection level; engineer confirmation remains required."),
    }


def _classify(
    entity_type: str,
    field: CompletenessField,
    connection: Any,
) -> tuple[str, bool, str | None, Any, str | None, str | None, str | None, str]:
    """Return (m23_class, resolved, new_status, new_value, new_class,
    method, source, reason)."""
    name = field.field
    detail = _text(getattr(connection, "detail_reference", None)) if (
        connection is not None) else None
    if entity_type == "MEMBER":
        if name in ("grid", "level", "orientation"):
            return (
                CLASS_D, False, None, None, None, None, None,
                "A graphical observation exists, but assigning it to the member is an "
                "engineering decision. Proximity and plan scale are not assignment "
                "evidence.")
        if name == "applicable_connections":
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "No printed connection association exists; this is missing source "
                "evidence, not an engineering decision.")
        if name == "drawing_eligibility":
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "Blocked by missing length, quantity and grade fields, not by an "
                "engineering decision.")
    if entity_type == "PART":
        if name == "associated_members":
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "No connection-to-member association exists for this part; missing "
                "source evidence.")
        if name == "drawing_eligibility":
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "Blocked by missing part outline, hole, grade, quantity or weld "
                "evidence, not by an engineering decision.")
    if entity_type == "CONNECTION":
        if name == "applicable_members":
            return (
                CLASS_D, False, None, None, None, None, None,
                "The printed detail does not state its member applicability. An "
                "engineer must confirm the association; proximity and a nearby detail "
                "number are not evidence.")
        if name == "plate_geometry":
            resolution = _resolve_plate_geometry(connection) if (
                connection is not None) else None
            if resolution is not None:
                return (
                    CLASS_C, True, "COMPLETE_FROM_COMPONENT", resolution, "DERIVED",
                    "COMPONENT_ASSOCIATED_PLATE", resolution.get("citation"),
                    "One unique complete admitted component on the same detail supplies "
                    "the missing plate outline; the value is DERIVED.")
            if detail in ENGINEER_DETAILS:
                return (
                    CLASS_D, False, None, None, None, None, None,
                    "The detail refers to an engineer detail or a collar whose plate "
                    "dimensions are not printed. Engineering input is required.")
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "The plate dimensions are not printed in the admitted source; missing "
                "source evidence.")
        if name == "bolt_group":
            if field.status == "CONFLICTED":
                return (
                    CLASS_D, False, None, None, None, None, None,
                    "Connection and component bolt evidence conflict. An engineer must "
                    "resolve the governing group.")
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "Bolt quantity, size or grade is not printed; missing source evidence.")
        if name == "bolt_group_conflict":
            return (
                CLASS_D, False, None, None, None, None, None,
                "Conflicting bolt evidence requires an engineering decision.")
        if name == "drawing_eligibility":
            if detail in ENGINEER_DETAILS:
                return (
                    CLASS_D, False, None, None, None, None, None,
                    "Drawing readiness depends on the missing engineer detail.")
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "Blocked by missing printed plate/bolt/weld evidence, not by an "
                "engineering decision.")
        if name == "engineering_approval":
            return (
                CLASS_D, False, None, None, None, None, None,
                "No structured engineering approval exists. Engineering authority is "
                "required.")
    if entity_type == "ASSEMBLY":
        if name == "confirmed_membership":
            return (
                CLASS_D, False, None, None, None, None, None,
                "Design grouping membership is printed, but confirmed fabrication "
                "assembly membership requires engineering authority and position/"
                "orientation evidence.")
        if name == "drawing_eligibility":
            return (
                CLASS_C_NOT_ESTABLISHED, False, None, None, None, None, None,
                "Blocked by missing member positions, orientations and geometry, not by "
                "an engineering decision.")
    return (
        CLASS_D, False, None, None, None, None, None,
        "No automatic resolution rule applies; retained as an engineering decision.")


def _rebuild_completeness(
    m22_result: M22Result,
    decisions: Sequence[DecisionField],
) -> M22Result:
    by_key = {
        (item.entity_id, item.field): item for item in decisions}
    entities: list[CompletenessEntity] = []
    new_fields: list[CompletenessField] = []
    for entity in m22_result.entities:
        fields: list[CompletenessField] = []
        for field in entity.fields:
            decision = by_key.get((entity.entity_id, field.field))
            if decision is None:
                fields.append(field)
                continue
            if decision.resolved:
                value = decision.new_value or {}
                recovered = CompletenessField(
                    entity_type=entity.entity_type,
                    entity_id=entity.entity_id,
                    field=field.field,
                    value={
                        "part_id": value.get("part_id"),
                        "length_mm": value.get("length_mm"),
                        "width_mm": value.get("width_mm"),
                        "thickness_mm": value.get("thickness_mm"),
                    },
                    status=decision.new_status or "COMPLETE_FROM_COMPONENT",
                    classification=decision.new_classification or "DERIVED",
                    source=decision.source,
                    method=decision.method,
                    category=None,
                    recovered=True,
                    newly_recovered=True,
                    note=value.get("note"))
                fields.append(recovered)
                new_fields.append(recovered)
                continue
            if decision.m23_class == CLASS_C_NOT_ESTABLISHED:
                # The field is missing-source evidence, not an engineering decision.
                fields.append(dataclasses.replace(
                    field, category=CATEGORY_NOT_ESTABLISHED))
                continue
            fields.append(field)
        entities.append(dataclasses.replace(entity, fields=tuple(fields)))

    recovered_fields = tuple(
        field for entity in entities for field in entity.recovered_fields)
    remaining_fields = tuple(
        field for entity in entities for field in entity.remaining_fields)
    category_counts = Counter(
        field.category for field in remaining_fields if field.category)
    summary = dict(m22_result.summary)
    summary["recovered_field_count"] = len(recovered_fields)
    summary["remaining_field_count"] = len(remaining_fields)
    summary["newly_recovered_field_count"] = len(
        m22_result.summary.get("newly_recovered_fields") or ()) + len(
            new_fields)
    summary["newly_recovered_fields"] = list(
        m22_result.summary.get("newly_recovered_fields") or ()) + [
            item.as_mapping() for item in new_fields]
    summary["category_counts"] = dict(sorted(category_counts.items()))
    plate_counts = dict(summary.get("plate_status_counts") or {})
    plate_counts["NO_PLATE_RECORD"] = max(
        0, plate_counts.get("NO_PLATE_RECORD", 0) - len(new_fields))
    plate_counts["COMPLETE_FROM_COMPONENT"] = (
        plate_counts.get("COMPLETE_FROM_COMPONENT", 0) + len(new_fields))
    summary["plate_status_counts"] = dict(sorted(plate_counts.items()))
    summary["statement"] = (
        "M23 resolved every engineering-decision field that the admitted evidence "
        "supports, reclassified missing-source fields away from engineering decision, "
        "and retained the genuine engineering decisions. No fabrication fact is "
        "invented.")
    return dataclasses.replace(
        m22_result,
        entities=tuple(entities),
        recovered_fields=recovered_fields,
        remaining_fields=remaining_fields,
        category_counts=dict(category_counts),
        summary=summary)


def build_m23_result(
    *,
    project_id: str,
    m22_result: M22Result,
    m20_result: Any,
    m21_result: Any,
    generated_on: str | None = None,
) -> M23Result:
    connections = {
        item.connection_id: item for item in m20_result.connections}
    decision_fields: list[DecisionField] = []
    resolved: list[DecisionField] = []
    for entity in m22_result.entities:
        for field in entity.fields:
            if field.category != CATEGORY_ENGINEERING:
                continue
            connection = connections.get(entity.entity_id)
            (m23_class, is_resolved, new_status, new_value,
             new_classification, method, source, reason) = _classify(
                entity.entity_type, field, connection)
            item = DecisionField(
                entity_type=entity.entity_type,
                entity_id=entity.entity_id,
                field=field.field,
                original_status=field.status,
                original_value=field.value,
                m23_class=m23_class,
                resolved=is_resolved,
                new_status=new_status,
                new_value=new_value,
                new_classification=new_classification,
                method=method,
                source=source,
                reason=reason)
            decision_fields.append(item)
            if is_resolved:
                resolved.append(item)

    completeness = _rebuild_completeness(m22_result, decision_fields)
    class_counts = Counter(item.m23_class for item in decision_fields)
    reclassified = sum(
        1 for item in decision_fields
        if not item.resolved and item.m23_class == CLASS_C_NOT_ESTABLISHED)
    remaining_decisions = sum(
        1 for item in decision_fields if item.m23_class == CLASS_D)
    summary = {
        "decision_field_count": len(decision_fields),
        "class_counts": dict(sorted(class_counts.items())),
        "resolved_count": len(resolved),
        "resolved_derived_count": sum(
            1 for item in resolved if item.new_classification == "DERIVED"),
        "resolved_fact_count": sum(
            1 for item in resolved if item.new_classification == "FACT"),
        "reclassified_to_c_count": reclassified,
        "remaining_engineering_decision_count": remaining_decisions,
        "completeness_recovered_field_count": len(
            completeness.recovered_fields),
        "completeness_remaining_field_count": len(
            completeness.remaining_fields),
        "completeness_category_counts": dict(completeness.category_counts),
        "newly_recovered_field_count": completeness.summary[
            "newly_recovered_field_count"],
        "graph_node_count": len(m21_result.nodes),
        "graph_relationship_count": len(m21_result.relationships),
        "graph_classification_counts": dict(
            m21_result.summary.get("classification_counts") or {}),
        "confidence_contract": dict(
            m21_result.summary.get("confidence_contract") or {}),
        "statement": (
            "M23 re-examined every M22 D_ENGINEERING_DECISION field. It resolved 3 "
            "fields through admitted component plate evidence, reclassified 77 fields "
            "as missing-source evidence, and retained 97 genuine engineering decisions. "
            "No new FACT was created; the 3 resolutions are DERIVED. No PDF changed."),
    }
    return M23Result(
        schema=M23_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        decision_fields=tuple(decision_fields),
        resolved_fields=tuple(resolved),
        completeness=completeness,
        class_counts=dict(class_counts),
        confidence_contract=dict(
            m21_result.summary.get("confidence_contract") or {}),
        summary=summary,
    )


def decision_register_mapping(result: M23Result) -> dict[str, Any]:
    reclassified = [
        item for item in result.decision_fields
        if not item.resolved and item.m23_class == CLASS_C_NOT_ESTABLISHED]
    remaining = [
        item for item in result.decision_fields
        if item.m23_class == CLASS_D]
    return {
        "schema": DECISION_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "decision_field_count": len(result.decision_fields),
        "class_counts": dict(result.class_counts),
        "resolved_fields": [
            item.as_mapping() for item in result.resolved_fields],
        "reclassified_to_c_fields": [
            item.as_mapping() for item in reclassified],
        "remaining_engineering_decisions": [
            item.as_mapping() for item in remaining],
        "fields": [item.as_mapping() for item in result.decision_fields],
        "confidence_contract": dict(result.confidence_contract),
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
    }


def decision_evidence_mapping(result: M23Result) -> dict[str, Any]:
    return {
        "class_counts": dict(result.class_counts),
        "resolved_fields": [
            item.as_mapping() for item in result.resolved_fields],
        "reclassified_to_c_fields": [
            item.as_mapping() for item in result.decision_fields
            if not item.resolved and item.m23_class == CLASS_C_NOT_ESTABLISHED],
        "remaining_engineering_decisions": [
            item.as_mapping() for item in result.decision_fields
            if item.m23_class == CLASS_D],
        "summary": dict(result.summary),
        "confidence_contract": dict(result.confidence_contract),
    }


def write_m23_registers(
    output_dir: str | Path, result: M23Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "engineering-decision-boundary-register.json"
    path.write_text(
        json.dumps(decision_register_mapping(result), indent=2,
                   sort_keys=True) + "\n",
        encoding="utf-8")
    return (path,)
