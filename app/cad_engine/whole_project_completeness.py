"""M22 — whole-project completeness and evidence closure.

The completeness engine examines every member, part, connection and assembly-candidate
field. It recovers only what the admitted design evidence supports and keeps the rest
explicitly unresolved.

Recovery rules in this milestone:

* a plate with two printed in-plane dimensions (under any printed axis label) and a
  printed thickness has a complete rectangle;
* a plate record missing one dimension may be completed from an associated admitted
  component outline only where the association is unambiguous;
* a printed component weld requirement may be carried as component weld evidence for
  its associated connection;
* a bolt designation is never a hole diameter, and a missing weld call-out is never
  NO_WELD.

No member length, quantity, grade, position, orientation or hole geometry is invented.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "M22_SCHEMA",
    "COMPLETENESS_REGISTER_SCHEMA",
    "CLOSURE_REGISTER_SCHEMA",
    "CompletenessField",
    "CompletenessEntity",
    "M22Result",
    "build_m22_result",
    "completeness_register_mapping",
    "closure_register_mapping",
    "completeness_evidence_mapping",
    "write_m22_registers",
]

M22_SCHEMA = "steelspec-m22-whole-project-completeness-1"
COMPLETENESS_REGISTER_SCHEMA = "steelspec-whole-project-completeness-register-1"
CLOSURE_REGISTER_SCHEMA = "steelspec-evidence-closure-register-1"

CATEGORY_RECOVERABLE = "A_RECOVERABLE_FROM_EXISTING_EVIDENCE"
CATEGORY_DERIVABLE = "B_DERIVABLE_FROM_COMPLETE_CHAIN"
CATEGORY_NOT_ESTABLISHED = "C_NOT_ESTABLISHED_IN_SOURCE"
CATEGORY_ENGINEERING = "D_ENGINEERING_DECISION"

PLATE_ROLE = {
    "end plate": "END_PLATE",
    "base plate": "BASE_PLATE",
    "top plate": "TOP_PLATE",
    "cap plate": "CAP_PLATE",
    "web_cleat": "WEB_CLEAT",
    "web cleat": "WEB_CLEAT",
    "plate": "PLATE",
    "ribbon plate": "PLATE",
}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class CompletenessField:
    entity_type: str
    entity_id: str
    field: str
    value: Any
    status: str
    classification: str
    source: str | None
    method: str | None
    category: str | None
    recovered: bool
    newly_recovered: bool
    note: str | None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "value": self.value,
            "status": self.status,
            "classification": self.classification,
            "source": self.source,
            "method": self.method,
            "category": self.category,
            "recovered": self.recovered,
            "newly_recovered": self.newly_recovered,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class CompletenessEntity:
    entity_type: str
    entity_id: str
    source_reference: str | None
    drawing_status: str | None
    fields: tuple[CompletenessField, ...]

    @property
    def recovered_fields(self) -> tuple[CompletenessField, ...]:
        return tuple(item for item in self.fields if item.recovered)

    @property
    def remaining_fields(self) -> tuple[CompletenessField, ...]:
        return tuple(item for item in self.fields if not item.recovered)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "source_reference": self.source_reference,
            "drawing_status": self.drawing_status,
            "field_count": len(self.fields),
            "recovered_field_count": len(self.recovered_fields),
            "remaining_field_count": len(self.remaining_fields),
            "fields": [item.as_mapping() for item in self.fields],
        }


@dataclasses.dataclass(frozen=True)
class M22Result:
    schema: str
    project_id: str
    generated_on: str
    entities: tuple[CompletenessEntity, ...]
    recovered_fields: tuple[CompletenessField, ...]
    remaining_fields: tuple[CompletenessField, ...]
    category_counts: Mapping[str, int]
    confidence_contract: Mapping[str, Any]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "entity_count": len(self.entities),
            "recovered_field_count": len(self.recovered_fields),
            "remaining_field_count": len(self.remaining_fields),
            "category_counts": dict(self.category_counts),
            "confidence_contract": dict(self.confidence_contract),
            "entities": [item.as_mapping() for item in self.entities],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def _field(
    entity_type: str,
    entity_id: str,
    field: str,
    *,
    value: Any = None,
    status: str,
    classification: str,
    source: str | None = None,
    method: str | None = None,
    category: str | None = None,
    recovered: bool | None = None,
    newly_recovered: bool = False,
    note: str | None = None,
) -> CompletenessField:
    is_recovered = (
        value is not None and classification in ("FACT", "DERIVED")
        if recovered is None else recovered)
    return CompletenessField(
        entity_type=entity_type,
        entity_id=entity_id,
        field=field,
        value=value,
        status=status,
        classification=classification,
        source=source,
        method=method,
        category=None if is_recovered else (category or CATEGORY_NOT_ESTABLISHED),
        recovered=is_recovered,
        newly_recovered=newly_recovered,
        note=note,
    )


def _plate_inplane_count(plate: Mapping[str, Any]) -> int:
    return sum(
        plate.get(name) is not None
        for name in ("length_mm", "width_mm", "depth_mm"))


def _plate_printed_complete(plate: Mapping[str, Any]) -> bool:
    return (
        _plate_inplane_count(plate) >= 2
        and plate.get("thickness_mm") is not None)


def _part_complete_outline(part: Mapping[str, Any]) -> bool:
    return all(
        part.get(name) is not None
        for name in (
            "outline_length_mm", "outline_width_mm", "outline_thickness_mm"))


def _compatible_part(plate: Mapping[str, Any], part: Mapping[str, Any]) -> bool:
    role = PLATE_ROLE.get(
        str(plate.get("type") or "").strip().lower())
    if role is None:
        return False
    return role == str(part.get("component_role") or "")


def _component_dimensions(plate: Mapping[str, Any], part: Mapping[str, Any]) -> dict[str, Any]:
    """Map an associated component outline onto a plate, preserving axis labels."""
    plate_dims = [
        value for value in (
            plate.get("length_mm"), plate.get("width_mm"),
            plate.get("depth_mm")) if value is not None]
    part_dims = [
        value for value in (
            part.get("outline_length_mm"), part.get("outline_width_mm"))
        if value is not None]
    recovered: dict[str, Any] = {}
    if not plate_dims and len(part_dims) == 2:
        recovered["length_mm"] = part_dims[0]
        recovered["width_mm"] = part_dims[1]
    elif not plate_dims and len(part_dims) == 1:
        # One printed in-plane dimension without a plate axis label: carry it as an
        # unassigned in-plane dimension. Do not invent which axis it is.
        recovered["inplane_dimension_mm"] = part_dims[0]
    else:
        missing = [value for value in part_dims if value not in plate_dims]
        if len(missing) == 1:
            if plate.get("length_mm") is None and plate.get("width_mm") is not None:
                recovered["length_mm"] = missing[0]
            elif plate.get("width_mm") is None and plate.get("length_mm") is not None:
                recovered["width_mm"] = missing[0]
            else:
                recovered["inplane_dimension_mm"] = missing[0]
    if plate.get("thickness_mm") is None and (
            part.get("outline_thickness_mm") is not None):
        recovered["thickness_mm"] = part.get("outline_thickness_mm")
    return recovered


def _connection_plate_evidence(connection: Any) -> tuple[dict[str, Any], list[CompletenessField]]:
    plates = tuple(connection.plates)
    parts = tuple(connection.related_parts)
    fields: list[CompletenessField] = []
    if not plates:
        return {
            "status": "NO_PLATE_RECORD",
            "printed_complete_count": 0,
            "component_complete_count": 0,
            "plate_count": 0,
        }, fields

    printed_complete = [item for item in plates if _plate_printed_complete(item)]
    component_complete = 0
    partial_component = 0
    for index, plate in enumerate(plates, start=1):
        if _plate_printed_complete(plate):
            if plate.get("length_mm") is None and plate.get("depth_mm") is not None:
                fields.append(_field(
                    "CONNECTION", connection.connection_id,
                    f"plate_{index}_geometry",
                    value={
                        "width_mm": plate.get("width_mm"),
                        "depth_mm": plate.get("depth_mm"),
                        "thickness_mm": plate.get("thickness_mm"),
                    },
                    status="COMPLETE_PRINTED",
                    classification="FACT",
                    source=connection.citation,
                    method="PRINTED_AXIS_RECTANGLE",
                    newly_recovered=True,
                    note=(
                        "Two printed in-plane dimensions and a printed thickness "
                        "define the rectangle. Depth is retained as the printed "
                        "axis label; no axis is invented.")))
            continue
        compatible = [
            part for part in parts
            if _compatible_part(plate, part)]
        complete_parts = [
            part for part in compatible if _part_complete_outline(part)]
        if len(complete_parts) == 1:
            component_complete += 1
            recovered = _component_dimensions(plate, complete_parts[0])
            fields.append(_field(
                "CONNECTION", connection.connection_id,
                f"plate_{index}_geometry",
                value=recovered,
                status="COMPLETE_FROM_COMPONENT",
                classification="DERIVED",
                source=complete_parts[0].get("citation"),
                method="COMPONENT_ASSOCIATED_OUTLINE",
                newly_recovered=True,
                note=(
                    f"Plate {index} ({plate.get('type')}) completed from admitted "
                    f"component {complete_parts[0].get('part_id')}.")))
            continue
        # A partial component outline may still supply a dimension.
        partial_parts = [
            part for part in compatible
            if any(part.get(name) is not None for name in (
                "outline_length_mm", "outline_width_mm",
                "outline_thickness_mm"))]
        if len(partial_parts) == 1:
            part = partial_parts[0]
            recovered = _component_dimensions(plate, part)
            if recovered:
                partial_component += 1
                fields.append(_field(
                    "CONNECTION", connection.connection_id,
                    f"plate_{index}_partial_geometry",
                    value=recovered,
                    status="PARTIAL_COMPONENT_EVIDENCE",
                    classification="DERIVED",
                    source=part.get("citation"),
                    method="COMPONENT_ASSOCIATED_OUTLINE",
                    newly_recovered=True,
                    note=(
                        f"Plate {index} ({plate.get('type')}) partially completed "
                        f"from admitted component {part.get('part_id')}; the outline "
                        "is not complete.")))
    if len(printed_complete) == len(plates):
        status = "COMPLETE_PRINTED"
    elif component_complete + len(printed_complete) == len(plates):
        status = "COMPLETE_FROM_COMPONENT"
    elif printed_complete or component_complete or partial_component:
        status = "PARTIAL"
    else:
        status = "INCOMPLETE"
    return {
        "status": status,
        "printed_complete_count": len(printed_complete),
        "component_complete_count": component_complete,
        "partial_component_count": partial_component,
        "plate_count": len(plates),
    }, fields


def _connection_weld_evidence(connection: Any) -> tuple[str, list[CompletenessField]]:
    component_welds = [
        (part.get("part_id"), part.get("weld_evidence"))
        for part in connection.related_parts
        if part.get("weld_evidence")]
    fields: list[CompletenessField] = []
    if connection.welds:
        status = "PRINTED_REQUIREMENT"
        if component_welds:
            fields.append(_field(
                "CONNECTION", connection.connection_id,
                "weld_requirement_detail",
                value=[
                    item[1].get("requirement") if isinstance(item[1], Mapping)
                    else str(item[1]) for item in component_welds],
                status="COMPONENT_EVIDENCE_AVAILABLE",
                classification="FACT",
                source=connection.citation,
                method="COMPONENT_WELD_EVIDENCE",
                newly_recovered=True,
                note="Associated component weld evidence supplements the printed call-out."))
        return status, fields
    if component_welds:
        requirements = []
        for part_id, weld in component_welds:
            requirement = (
                weld.get("requirement") if isinstance(weld, Mapping) else str(weld))
            requirements.append(requirement)
        fields.append(_field(
            "CONNECTION", connection.connection_id,
            "weld_requirement",
            value=requirements,
            status="COMPONENT_EVIDENCE_AVAILABLE",
            classification="FACT",
            source=connection.citation,
            method="COMPONENT_WELD_EVIDENCE",
            newly_recovered=True,
            note=(
                "Printed component weld evidence associated through the connection's "
                "part_ids. A missing connection-level call-out is not NO_WELD.")))
        return "COMPONENT_EVIDENCE_AVAILABLE", fields
    return "NOT_STATED_NOT_NO_WELD", fields


def _connection_bolt_evidence(connection: Any) -> tuple[str, list[CompletenessField]]:
    bolts = tuple(connection.bolts)
    component_bolts = [
        part for part in connection.related_parts
        if part.get("bolt_quantity") is not None
        or part.get("bolt_size") is not None
        or part.get("bolt_grade") is not None]
    fields: list[CompletenessField] = []
    complete = any(
        item.get("quantity") is not None
        and item.get("nominal_size") is not None
        and item.get("grade") is not None
        for item in bolts)
    conflicts: list[str] = []
    for bolt in bolts:
        for part in component_bolts:
            if (bolt.get("nominal_size") is not None
                    and part.get("bolt_size") is not None
                    and bolt.get("nominal_size") != part.get("bolt_size")):
                conflicts.append("bolt_size")
            if (bolt.get("quantity") is not None
                    and part.get("bolt_quantity") is not None
                    and bolt.get("quantity") != part.get("bolt_quantity")):
                conflicts.append("bolt_quantity")
    if conflicts:
        fields.append(_field(
            "CONNECTION", connection.connection_id,
            "bolt_group_conflict",
            value=sorted(set(conflicts)),
            status="CONFLICTED",
            classification="UNRESOLVED",
            source=connection.citation,
            category=CATEGORY_ENGINEERING,
            note=(
                "The connection bolt group conflicts with associated component "
                "evidence. Neither value is promoted; engineer confirmation is required.")))
        return "CONFLICTED", fields
    if complete:
        return "COMPLETE_PRINTED", fields
    if bolts and component_bolts:
        return "COMPONENT_EVIDENCE_AVAILABLE", fields
    if bolts:
        return "INCOMPLETE", fields
    return "NOT_STATED", fields


def _member_fields(member: Any, m21_relationships: Any) -> list[CompletenessField]:
    fields: list[CompletenessField] = []
    citations = tuple(getattr(member, "citations", ()) or ())
    evidence = getattr(member, "member_field_evidence", {}) or {}
    fields.append(_field(
        "MEMBER", member.member_id, "section",
        value=member.section,
        status="ESTABLISHED_PRINTED" if member.section else "NOT_ESTABLISHED",
        classification="FACT" if member.section else "NOT_ESTABLISHED",
        source=citations[0] if citations else None,
        method="M14_SECTION_ADMISSION"))
    fields.append(_field(
        "MEMBER", member.member_id, "section_profile",
        value=dict(member.section_profile) if member.section_profile else None,
        status=(
            "COMPLETE" if member.section_profile_complete else
            "PARTIAL" if member.section_profile else "NOT_ESTABLISHED"),
        classification=(
            "FACT" if member.section_profile_complete else
            "DERIVED" if member.section_profile else "NOT_ESTABLISHED"),
        source=citations[0] if citations else None,
        method="M15_SECTION_PROFILE"))
    for name, category in (
            ("length", CATEGORY_NOT_ESTABLISHED),
            ("quantity", CATEGORY_NOT_ESTABLISHED),
            ("grade", CATEGORY_NOT_ESTABLISHED),
            ("start_end", CATEGORY_NOT_ESTABLISHED),
            ("position", CATEGORY_NOT_ESTABLISHED)):
        fields.append(_field(
            "MEMBER", member.member_id, name,
            status="NOT_ESTABLISHED",
            classification="NOT_ESTABLISHED",
            source=citations[0] if citations else None,
            category=category,
            note=evidence.get(name, {}).get("statement")))
    for name in ("grid", "level", "orientation"):
        cell = evidence.get(name) or {}
        fields.append(_field(
            "MEMBER", member.member_id, name,
            value=cell.get("value"),
            status="OBSERVED_NOT_ASSIGNED",
            classification=cell.get("classification") or "UNRESOLVED",
            source=cell.get("source") if isinstance(cell.get("source"), str)
            else citations[0] if citations else None,
            category=CATEGORY_ENGINEERING,
            note=cell.get("statement")))
    connected = sorted({
        item.relationship_id for item in getattr(
            m21_relationships, "relationships", ()) or ()
        if item.relationship_type in (
            "LABELED_IN_SAME_DETAIL_GROUP", "CONNECTION_BOLTED",
            "DETAIL_ASSOCIATION_AT_B8", "DETAIL_CALLOUT_AT_B8")
        and member.member_id in (
            item.source_node_id, item.target_node_id)})
    fields.append(_field(
        "MEMBER", member.member_id, "connected_members",
        value=connected,
        status="OBSERVED" if connected else "NOT_ESTABLISHED",
        classification="FACT" if connected else "NOT_ESTABLISHED",
        source=citations[0] if citations else None,
        method="M21_GRAPH",
        category=None if connected else CATEGORY_NOT_ESTABLISHED))
    applicable_connections = sorted({
        item.relationship_id for item in getattr(
            m21_relationships, "relationships", ()) or ()
        if item.relationship_type == "CONNECTION_ASSOCIATED_TO_MEMBER"
        and item.target_node_id == member.member_id})
    fields.append(_field(
        "MEMBER", member.member_id, "applicable_connections",
        value=applicable_connections,
        status="OBSERVED" if applicable_connections else "NOT_ESTABLISHED",
        classification=(
            "FACT" if applicable_connections else "NOT_ESTABLISHED"),
        source=citations[0] if citations else None,
        method="M21_GRAPH",
        category=None if applicable_connections else CATEGORY_ENGINEERING))
    fields.append(_field(
        "MEMBER", member.member_id, "drawing_eligibility",
        value=dict(member.drawing_eligibility),
        status=(
            "REVIEW_SUPPORTED" if member.drawing_eligibility.get(
                "review_supported") else "BLOCKED"),
        classification=(
            "FACT" if member.drawing_eligibility.get("review_supported")
            else "NOT_ESTABLISHED"),
        source=citations[0] if citations else None,
        method="M19_DRAWING_ELIGIBILITY",
        category=None if member.drawing_eligibility.get("review_supported")
        else CATEGORY_ENGINEERING))
    return fields


def _part_fields(part: Any, connections: Sequence[Any]) -> list[CompletenessField]:
    fields: list[CompletenessField] = []
    citation = getattr(part, "citation", None)
    fields.append(_field(
        "PART", part.part_id, "identity", value=part.source_component_id,
        status="ESTABLISHED", classification="FACT", source=citation,
        method="M18_PART_IDENTITY"))
    for name, attr in (
            ("length_mm", "outline_length_mm"),
            ("width_mm", "outline_width_mm"),
            ("thickness_mm", "outline_thickness_mm")):
        value = getattr(part, attr, None)
        fields.append(_field(
            "PART", part.part_id, name, value=value,
            status="ESTABLISHED" if value is not None else "NOT_ESTABLISHED",
            classification="FACT" if value is not None else "NOT_ESTABLISHED",
            source=citation, method="M18_PART_OUTLINE"))
    complete = all(getattr(part, attr, None) is not None for attr in (
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm"))
    fields.append(_field(
        "PART", part.part_id, "complete_outline",
        value=complete,
        status="COMPLETE" if complete else "INCOMPLETE",
        classification="FACT" if complete else "UNRESOLVED",
        source=citation, method="M18_PART_OUTLINE",
        category=None if complete else CATEGORY_NOT_ESTABLISHED))
    for name, attr in (
            ("hole_count", "hole_count"),
            ("hole_diameter_mm", "hole_diameter_mm"),
            ("hole_centres_mm", "hole_centres_mm")):
        value = getattr(part, attr, None)
        fields.append(_field(
            "PART", part.part_id, name, value=value,
            status="ESTABLISHED" if value is not None else "NOT_ESTABLISHED",
            classification="FACT" if value is not None else "NOT_ESTABLISHED",
            source=citation, method="M18_PART_HOLES",
            category=None if value is not None else CATEGORY_NOT_ESTABLISHED))
    fields.append(_field(
        "PART", part.part_id, "slot_geometry", value=None,
        status="NOT_ESTABLISHED", classification="NOT_ESTABLISHED",
        source=citation, category=CATEGORY_NOT_ESTABLISHED))
    for name, attr in (
            ("bolt_quantity", "bolt_quantity"), ("bolt_size", "bolt_size"),
            ("bolt_grade", "bolt_grade")):
        value = getattr(part, attr, None)
        fields.append(_field(
            "PART", part.part_id, name, value=value,
            status="ESTABLISHED" if value is not None else "NOT_ESTABLISHED",
            classification="FACT" if value is not None else "NOT_ESTABLISHED",
            source=citation, method="M18_PART_BOLTS",
            category=None if value is not None else CATEGORY_NOT_ESTABLISHED))
    weld = getattr(part, "weld_evidence", None)
    fields.append(_field(
        "PART", part.part_id, "weld_evidence", value=weld,
        status="ESTABLISHED" if weld else "NOT_STATED",
        classification="FACT" if weld else "NOT_ESTABLISHED",
        source=citation, method="M17_WELD_EVIDENCE",
        category=None if weld else CATEGORY_NOT_ESTABLISHED,
        note=None if weld else "A missing weld call-out is not NO_WELD."))
    fields.append(_field(
        "PART", part.part_id, "material_grade",
        value=getattr(part, "material_grade", None),
        status="ESTABLISHED" if getattr(part, "material_grade", None) else
        "NOT_ESTABLISHED",
        classification="FACT" if getattr(part, "material_grade", None) else
        "NOT_ESTABLISHED",
        source=citation, method="M18_MATERIAL",
        category=None if getattr(part, "material_grade", None)
        else CATEGORY_NOT_ESTABLISHED))
    fields.append(_field(
        "PART", part.part_id, "quantity", value=getattr(part, "quantity", None),
        status="ESTABLISHED" if getattr(part, "quantity", None) else
        "NOT_ESTABLISHED",
        classification="FACT" if getattr(part, "quantity", None) else
        "NOT_ESTABLISHED",
        source=citation, method="M18_QUANTITY",
        category=None if getattr(part, "quantity", None)
        else CATEGORY_NOT_ESTABLISHED))
    associated_members = sorted({
        mark for connection in connections
        if part.part_id in {
            item.get("part_id") for item in connection.related_parts}
        for mark in (
            connection.member_association.get("member_marks") or ())})
    fields.append(_field(
        "PART", part.part_id, "associated_members",
        value=associated_members,
        status="OBSERVED" if associated_members else "NOT_ESTABLISHED",
        classification="DERIVED" if associated_members else "NOT_ESTABLISHED",
        source=citation, method="M21_GRAPH",
        category=None if associated_members else CATEGORY_ENGINEERING))
    fields.append(_field(
        "PART", part.part_id, "associated_connections",
        value=list(getattr(part, "connection_ids", ()) or ()),
        status="OBSERVED" if getattr(part, "connection_ids", ()) else
        "NOT_ESTABLISHED",
        classification="FACT" if getattr(part, "connection_ids", ()) else
        "NOT_ESTABLISHED",
        source=citation, method="M21_GRAPH",
        category=None if getattr(part, "connection_ids", ())
        else CATEGORY_ENGINEERING))
    review = bool(getattr(part, "gate_c", {}).get("allowed"))
    fields.append(_field(
        "PART", part.part_id, "drawing_eligibility",
        value={"review": review, "fabrication": False},
        status="REVIEW_SUPPORTED" if review else "BLOCKED",
        classification="FACT" if review else "NOT_ESTABLISHED",
        source=citation, method="M18_GATES",
        category=None if review else CATEGORY_ENGINEERING))
    return fields


def _connection_fields(
    connection: Any, plate_status: Mapping[str, Any],
    plate_fields: Sequence[CompletenessField],
    weld_status: str, weld_fields: Sequence[CompletenessField],
    bolt_status: str, bolt_fields: Sequence[CompletenessField],
) -> list[CompletenessField]:
    fields: list[CompletenessField] = list(plate_fields) + list(weld_fields) + list(bolt_fields)
    fields.append(_field(
        "CONNECTION", connection.connection_id, "applicable_members",
        value=connection.member_association.get("member_marks"),
        status=connection.member_association.get("status"),
        classification=connection.member_association.get("classification"),
        source=connection.member_association.get("source"),
        method="M20_CONNECTION_APPLICABILITY",
        category=None if connection.member_association.get("admitted")
        else CATEGORY_ENGINEERING))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "plate_geometry",
        value=plate_status,
        status=plate_status.get("status"),
        classification=(
            "FACT" if plate_status.get("status") == "COMPLETE_PRINTED" else
            "DERIVED" if plate_status.get("status") == "COMPLETE_FROM_COMPONENT"
            else "UNRESOLVED"),
        source=connection.citation, method="M22_PLATE_COMPLETENESS",
        category=None if plate_status.get("status") in (
            "COMPLETE_PRINTED", "COMPLETE_FROM_COMPONENT")
        else CATEGORY_ENGINEERING))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "weld_requirement",
        value=[dict(item) for item in connection.welds],
        status=weld_status,
        classification=(
            "FACT" if weld_status in (
                "PRINTED_REQUIREMENT", "COMPONENT_EVIDENCE_AVAILABLE")
            else "NOT_ESTABLISHED"),
        source=connection.citation, method="M22_WELD_COMPLETENESS",
        category=None if weld_status in (
            "PRINTED_REQUIREMENT", "COMPONENT_EVIDENCE_AVAILABLE")
        else CATEGORY_NOT_ESTABLISHED,
        note=None if weld_status != "NOT_STATED_NOT_NO_WELD" else
        "A missing weld call-out is not NO_WELD."))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "bolt_group",
        value=[item for item in connection.bolts],
        status=bolt_status,
        classification=(
            "FACT" if bolt_status == "COMPLETE_PRINTED" else
            "UNRESOLVED" if bolt_status in (
                "CONFLICTED", "COMPONENT_EVIDENCE_AVAILABLE", "INCOMPLETE")
            else "NOT_ESTABLISHED"),
        source=connection.citation, method="M22_BOLT_COMPLETENESS",
        category=None if bolt_status == "COMPLETE_PRINTED"
        else CATEGORY_ENGINEERING))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "hole_geometry",
        value=connection.holes,
        status="NOT_ESTABLISHED", classification="NOT_ESTABLISHED",
        source=connection.citation, method="M20_HOLE_EVIDENCE",
        category=CATEGORY_NOT_ESTABLISHED,
        note="A bolt designation is not a hole diameter."))
    revision = connection.drawing_number and connection.revision
    fields.append(_field(
        "CONNECTION", connection.connection_id, "governing_detail_revision",
        value={
            "detail_reference": connection.detail_reference,
            "drawing_number": connection.drawing_number,
            "page_number": connection.page_number,
            "revision": connection.revision},
        status="ESTABLISHED" if revision else "NOT_ESTABLISHED",
        classification="FACT" if revision else "NOT_ESTABLISHED",
        source=connection.citation, method="M20_SOURCE_ADDRESS",
        category=None if revision else CATEGORY_ENGINEERING))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "engineering_approval",
        value=None, status="ENGINEERING_APPROVAL_REQUIRED",
        classification="ENGINEERING_APPROVAL_REQUIRED",
        source=connection.citation, method="M20_APPROVAL",
        category=CATEGORY_ENGINEERING))
    review = bool(connection.drawing_eligibility.get("review_supported"))
    fields.append(_field(
        "CONNECTION", connection.connection_id, "drawing_eligibility",
        value=dict(connection.drawing_eligibility),
        status="REVIEW_SUPPORTED" if review else "BLOCKED",
        classification="FACT" if review else "NOT_ESTABLISHED",
        source=connection.citation, method="M20_DRAWING_ELIGIBILITY",
        category=None if review else CATEGORY_ENGINEERING))
    return fields


def _assembly_fields(candidate: Any) -> list[CompletenessField]:
    fields: list[CompletenessField] = []
    entity_id = candidate.candidate_id
    fields.append(_field(
        "ASSEMBLY", entity_id, "design_grouping",
        value=candidate.source_grouping_id,
        status="ESTABLISHED", classification="FACT",
        source=candidate.source_citation, method="M21_DESIGN_GROUPING"))
    fields.append(_field(
        "ASSEMBLY", entity_id, "candidate_membership",
        value=list(candidate.member_ids),
        status="ESTABLISHED", classification=candidate.membership_classification,
        source=candidate.source_citation, method="M21_CANDIDATE"))
    for name, category in (
            ("confirmed_membership", CATEGORY_ENGINEERING),
            ("member_positions", CATEGORY_NOT_ESTABLISHED),
            ("member_orientations", CATEGORY_NOT_ESTABLISHED),
            ("assembly_geometry", CATEGORY_NOT_ESTABLISHED)):
        fields.append(_field(
            "ASSEMBLY", entity_id, name,
            status="NOT_ESTABLISHED", classification="NOT_ESTABLISHED",
            source=candidate.source_citation,
            method="M21_ASSEMBLY", category=category,
            note="; ".join(candidate.blockers)))
    fields.append(_field(
        "ASSEMBLY", entity_id, "drawing_eligibility",
        value={"review": False, "fabrication": False},
        status="BLOCKED", classification="NOT_ESTABLISHED",
        source=candidate.source_citation, method="M21_ASSEMBLY",
        category=CATEGORY_ENGINEERING))
    return fields


def build_m22_result(
    *,
    project_id: str,
    package_members: Sequence[Any],
    package_parts: Sequence[Any],
    m20_result: Any,
    m21_result: Any,
    m19_result: Any = None,
    package_assemblies: Sequence[Any] = (),
    generated_on: str | None = None,
) -> M22Result:
    connections = tuple(m20_result.connections)
    entities: list[CompletenessEntity] = []

    for member in package_members:
        entities.append(CompletenessEntity(
            entity_type="MEMBER", entity_id=member.member_id,
            source_reference=member.source_mark,
            drawing_status=member.part_drawing_status,
            fields=tuple(_member_fields(member, m21_result))))
    for part in package_parts:
        entities.append(CompletenessEntity(
            entity_type="PART", entity_id=part.part_id,
            source_reference=part.source_component_id,
            drawing_status=part.review_drawing_status,
            fields=tuple(_part_fields(part, connections))))
    for connection in connections:
        plate_status, plate_fields = _connection_plate_evidence(connection)
        weld_status, weld_fields = _connection_weld_evidence(connection)
        bolt_status, bolt_fields = _connection_bolt_evidence(connection)
        entities.append(CompletenessEntity(
            entity_type="CONNECTION", entity_id=connection.connection_id,
            source_reference=connection.detail_reference,
            drawing_status=(
                "REVIEW_SUPPORTED" if connection.drawing_eligibility.get(
                    "review_supported") else "BLOCKED"),
            fields=tuple(_connection_fields(
                connection, plate_status, plate_fields,
                weld_status, weld_fields, bolt_status, bolt_fields))))
    for candidate in m21_result.assembly_candidates:
        entities.append(CompletenessEntity(
            entity_type="ASSEMBLY", entity_id=candidate.candidate_id,
            source_reference=candidate.source_detail,
            drawing_status="BLOCKED",
            fields=tuple(_assembly_fields(candidate))))

    recovered_fields = tuple(
        field for entity in entities for field in entity.recovered_fields)
    remaining_fields = tuple(
        field for entity in entities for field in entity.remaining_fields)
    newly_recovered = tuple(
        field for field in recovered_fields if field.newly_recovered)
    category_counts = Counter(
        field.category for field in remaining_fields if field.category)

    plate_status_counts = Counter()
    weld_status_counts = Counter()
    bolt_status_counts = Counter()
    for connection in connections:
        plate_status, _ = _connection_plate_evidence(connection)
        weld_status, _ = _connection_weld_evidence(connection)
        bolt_status, _ = _connection_bolt_evidence(connection)
        plate_status_counts[plate_status.get("status")] += 1
        weld_status_counts[weld_status] += 1
        bolt_status_counts[bolt_status] += 1

    summary = {
        "entity_count": len(entities),
        "member_count": sum(1 for item in entities if item.entity_type == "MEMBER"),
        "part_count": sum(1 for item in entities if item.entity_type == "PART"),
        "connection_count": sum(
            1 for item in entities if item.entity_type == "CONNECTION"),
        "assembly_entity_count": sum(
            1 for item in entities if item.entity_type == "ASSEMBLY"),
        "field_count": len(recovered_fields) + len(remaining_fields),
        "recovered_field_count": len(recovered_fields),
        "remaining_field_count": len(remaining_fields),
        "newly_recovered_field_count": len(newly_recovered),
        "newly_recovered_fields": [item.as_mapping() for item in newly_recovered],
        "category_counts": dict(sorted(category_counts.items())),
        "plate_status_counts": dict(sorted(plate_status_counts.items())),
        "weld_status_counts": dict(sorted(weld_status_counts.items())),
        "bolt_status_counts": dict(sorted(bolt_status_counts.items())),
        "connection_review_drawing_count": sum(
            1 for item in connections
            if item.drawing_eligibility.get("review_supported")),
        "connection_fabrication_drawing_count": 0,
        "assembly_confirmed_count": len(
            m21_result.confirmed_assemblies),
        "graph_node_count": len(m21_result.nodes),
        "graph_relationship_count": len(m21_result.relationships),
        "graph_classification_counts": dict(
            m21_result.summary.get("classification_counts") or {}),
        "confidence_counts": dict(
            m21_result.summary.get("confidence_counts") or {}),
        "statement": (
            "M22 recovered every field that the admitted design evidence supports: "
            "printed plate rectangles, unambiguous component-associated plate "
            "dimensions, and component weld requirements. Member lengths, quantities, "
            "grades, positions, orientations, hole geometry and assembly confirmation "
            "remain unresolved. No fabrication fact is invented."),
    }
    return M22Result(
        schema=M22_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        entities=tuple(entities),
        recovered_fields=recovered_fields,
        remaining_fields=remaining_fields,
        category_counts=dict(category_counts),
        confidence_contract=dict(
            m21_result.summary.get("confidence_contract") or {}),
        summary=summary,
    )


def completeness_register_mapping(result: M22Result) -> dict[str, Any]:
    return {
        "schema": COMPLETENESS_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "entity_count": len(result.entities),
        "recovered_field_count": len(result.recovered_fields),
        "remaining_field_count": len(result.remaining_fields),
        "entities": [item.as_mapping() for item in result.entities],
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
    }


def closure_register_mapping(result: M22Result) -> dict[str, Any]:
    return {
        "schema": CLOSURE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "recovered_fields": [
            item.as_mapping() for item in result.recovered_fields],
        "newly_recovered_fields": [
            item.as_mapping() for item in result.recovered_fields
            if item.newly_recovered],
        "remaining_fields": [
            item.as_mapping() for item in result.remaining_fields],
        "category_counts": dict(result.category_counts),
        "confidence_contract": dict(result.confidence_contract),
        "summary": dict(result.summary),
        "statement": (
            "Every field carries a status and classification. Recovered fields retain "
            "their source and method. Remaining fields are categorised as recoverable, "
            "derivable, not established, or an engineering decision."),
    }


def completeness_evidence_mapping(result: M22Result) -> dict[str, Any]:
    members: dict[str, Any] = {}
    parts: dict[str, Any] = {}
    connections: dict[str, Any] = {}
    for entity in result.entities:
        if entity.entity_type == "MEMBER":
            members[entity.entity_id] = {
                "completeness_status": (
                    "COMPLETE" if not entity.remaining_fields else "INCOMPLETE"),
                "recovered_field_count": len(entity.recovered_fields),
                "remaining_field_count": len(entity.remaining_fields),
            }
        elif entity.entity_type == "PART":
            parts[entity.entity_id] = {
                "completeness_status": (
                    "COMPLETE" if not entity.remaining_fields else "INCOMPLETE"),
                "recovered_field_count": len(entity.recovered_fields),
                "remaining_field_count": len(entity.remaining_fields),
            }
        elif entity.entity_type == "CONNECTION":
            statuses = {
                item.field: item.status for item in entity.fields}
            connections[entity.entity_id] = {
                "completeness_status": (
                    "COMPLETE" if not entity.remaining_fields else "INCOMPLETE"),
                "plate_geometry_status": statuses.get("plate_geometry"),
                "weld_evidence_status": statuses.get("weld_requirement"),
                "bolt_group_status": statuses.get("bolt_group"),
                "hole_geometry_status": statuses.get("hole_geometry"),
                "recovered_field_count": len(entity.recovered_fields),
                "remaining_field_count": len(entity.remaining_fields),
                "recovered_fields": [
                    item.field for item in entity.recovered_fields],
                "recovered_values": {
                    item.field: {
                        "value": item.value,
                        "classification": item.classification,
                        "source": item.source,
                        "method": item.method,
                    }
                    for item in entity.recovered_fields
                    if item.newly_recovered},
                "remaining_fields": [
                    item.field for item in entity.remaining_fields],
            }
    return {
        "members": members,
        "parts": parts,
        "connections": connections,
        "newly_recovered_fields": [
            item.as_mapping() for item in result.recovered_fields
            if item.newly_recovered],
        "remaining_fields": [
            item.as_mapping() for item in result.remaining_fields],
        "category_counts": dict(result.category_counts),
        "summary": dict(result.summary),
        "confidence_contract": dict(result.confidence_contract),
    }


def write_m22_registers(
    output_dir: str | Path, result: M22Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "whole-project-completeness-register.json": (
            completeness_register_mapping(result)),
        "evidence-closure-register.json": closure_register_mapping(result),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)
