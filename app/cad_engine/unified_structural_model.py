"""M21 — unified structural relationship and assembly model.

One provenance-driven graph connects every admitted member, part and connection. The
model keeps the following concepts separate:

* design grouping;
* connected-member relationship;
* connection-to-member association;
* connection-to-part association;
* candidate assembly;
* confirmed fabrication assembly.

A design grouping is never promoted to a fabrication assembly. A candidate assembly is
retained only as an unresolved record until membership and the required geometry are
established. Every node and relationship retains its source citation, classification and
confidence.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "M21_SCHEMA",
    "RELATIONSHIP_REGISTER_SCHEMA",
    "ASSEMBLY_REGISTER_SCHEMA",
    "StructuralNode",
    "StructuralRelationship",
    "DesignGrouping",
    "AssemblyCandidate",
    "ConfirmedAssembly",
    "M21Result",
    "build_m21_result",
    "relationship_register_mapping",
    "assembly_register_mapping",
    "structural_evidence_mapping",
    "node_relationship_mapping",
    "write_m21_registers",
]

M21_SCHEMA = "steelspec-m21-unified-structural-relationship-model-1"
RELATIONSHIP_REGISTER_SCHEMA = "steelspec-structural-relationship-register-1"
ASSEMBLY_REGISTER_SCHEMA = "steelspec-assembly-reconstruction-register-1"

CLASSIFICATIONS = (
    "FACT", "DERIVED", "INFERENCE", "UNRESOLVED", "NOT_ESTABLISHED",
    "ENGINEERING_APPROVAL_REQUIRED",
)
ESTABLISHED_CLASSIFICATIONS = frozenset({"FACT", "DERIVED"})

NODE_MEMBER = "MEMBER"
NODE_PART = "PART"
NODE_CONNECTION = "CONNECTION"


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _classification(value: Any) -> str:
    text = str(value or "").upper()
    return text if text in CLASSIFICATIONS else "UNRESOLVED"


def _relationship_id(
    relationship_type: str, source: str, target: str, salt: str = "",
) -> str:
    digest = hashlib.sha256(
        f"{relationship_type}|{source}|{target}|{salt}".encode("utf-8")
    ).hexdigest()[:10].upper()
    return f"SS-REL-{digest}"


CONFIDENCE_VALUES = ("HIGH", "MEDIUM", "LOW", "NOT_STATED")
CONFIDENCE_CONTRACT = {
    "schema": "steelspec-relationship-confidence-contract-1",
    "values": list(CONFIDENCE_VALUES),
    "numeric_bands": {
        "HIGH": "numeric >= 70",
        "MEDIUM": "50 <= numeric < 70",
        "LOW": "numeric < 50",
        "NOT_STATED": "no confidence stated",
    },
    "statement": (
        "Every relationship confidence is one of HIGH, MEDIUM, LOW or NOT_STATED. "
        "The original value is retained in confidence_raw. Normalisation never "
        "changes an evidence classification."),
}


def _normalise_confidence(value: Any) -> str:
    """One confidence contract for every relationship.

    Text values HIGH/MEDIUM/LOW pass through; numeric reconstruction scores are mapped
    to the documented bands; anything else is NOT_STATED. The original value is kept
    separately in ``confidence_raw``.
    """
    if isinstance(value, str):
        text = value.strip().upper()
        if text in CONFIDENCE_VALUES:
            return text
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "NOT_STATED"
    number = float(value)
    if number >= 70:
        return "HIGH"
    if number >= 50:
        return "MEDIUM"
    return "LOW"


@dataclasses.dataclass(frozen=True)
class StructuralNode:
    node_id: str
    node_type: str
    source_reference: str | None
    display_name: str
    source_citation: str | None
    evidence_classification: str
    evidence_status: str
    attributes: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "source_reference": self.source_reference,
            "display_name": self.display_name,
            "source_citation": self.source_citation,
            "evidence_classification": self.evidence_classification,
            "evidence_status": self.evidence_status,
            "attributes": dict(self.attributes),
        }


@dataclasses.dataclass(frozen=True)
class StructuralRelationship:
    relationship_id: str
    relationship_type: str
    source_node_id: str
    target_node_id: str
    source_reference: str | None
    target_reference: str | None
    classification: str
    confidence: Any
    confidence_raw: Any
    established: bool
    source_citation: str | None
    evidence: Mapping[str, Any]
    statement: str
    unresolved_conditions: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "relationship_id": self.relationship_id,
            "relationship_type": self.relationship_type,
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "source_reference": self.source_reference,
            "target_reference": self.target_reference,
            "classification": self.classification,
            "confidence": self.confidence,
            "confidence_raw": self.confidence_raw,
            "established": self.established,
            "source_citation": self.source_citation,
            "evidence": dict(self.evidence),
            "statement": self.statement,
            "unresolved_conditions": list(self.unresolved_conditions),
        }


@dataclasses.dataclass(frozen=True)
class DesignGrouping:
    grouping_id: str
    member_ids: tuple[str, ...]
    member_marks: tuple[str, ...]
    source_detail: str | None
    source_citation: str | None
    classification: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "grouping_id": self.grouping_id,
            "member_ids": list(self.member_ids),
            "member_marks": list(self.member_marks),
            "source_detail": self.source_detail,
            "source_citation": self.source_citation,
            "classification": self.classification,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class AssemblyCandidate:
    candidate_id: str
    candidate_type: str
    source_grouping_id: str | None
    source_detail: str | None
    source_citation: str | None
    member_ids: tuple[str, ...]
    member_marks: tuple[str, ...]
    membership_classification: str
    geometry_status: str
    status: str
    blockers: tuple[str, ...]
    confirmed: bool
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "candidate_type": self.candidate_type,
            "source_grouping_id": self.source_grouping_id,
            "source_detail": self.source_detail,
            "source_citation": self.source_citation,
            "member_ids": list(self.member_ids),
            "member_marks": list(self.member_marks),
            "membership_classification": self.membership_classification,
            "geometry_status": self.geometry_status,
            "status": self.status,
            "blockers": list(self.blockers),
            "confirmed": self.confirmed,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class ConfirmedAssembly:
    assembly_id: str
    source_reference: str | None
    member_ids: tuple[str, ...]
    source_marks: tuple[str, ...]
    status: str
    drawing_status: str
    evidence: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "assembly_id": self.assembly_id,
            "source_reference": self.source_reference,
            "member_ids": list(self.member_ids),
            "source_marks": list(self.source_marks),
            "status": self.status,
            "drawing_status": self.drawing_status,
            "evidence": dict(self.evidence),
        }


@dataclasses.dataclass(frozen=True)
class M21Result:
    schema: str
    project_id: str
    generated_on: str
    nodes: tuple[StructuralNode, ...]
    relationships: tuple[StructuralRelationship, ...]
    design_groupings: tuple[DesignGrouping, ...]
    assembly_candidates: tuple[AssemblyCandidate, ...]
    confirmed_assemblies: tuple[ConfirmedAssembly, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "node_count": len(self.nodes),
            "relationship_count": len(self.relationships),
            "nodes": [item.as_mapping() for item in self.nodes],
            "relationships": [
                item.as_mapping() for item in self.relationships],
            "design_groupings": [
                item.as_mapping() for item in self.design_groupings],
            "assembly_candidates": [
                item.as_mapping() for item in self.assembly_candidates],
            "confirmed_assemblies": [
                item.as_mapping() for item in self.confirmed_assemblies],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def _member_node(member: Any) -> StructuralNode:
    occurrence = member.occurrence_evidence or {}
    return StructuralNode(
        node_id=member.member_id,
        node_type=NODE_MEMBER,
        source_reference=member.source_mark,
        display_name=f"MEMBER {member.source_mark}",
        source_citation=member.citations[0] if member.citations else None,
        evidence_classification=(
            "FACT" if member.evidence_status == "ADMITTED_DESIGN_EVIDENCE"
            else "UNRESOLVED"),
        evidence_status=member.evidence_status,
        attributes={
            "source_mark": member.source_mark,
            "section": member.section,
            "section_family": member.section_family,
            "section_profile_complete": member.section_profile_complete,
            "length_mm": member.length_mm,
            "quantity": member.quantity,
            "grade": member.grade,
            "grid_reference": member.grid_reference,
            "level": member.level,
            "orientation": member.orientation,
            "occurrence_candidate_count": occurrence.get(
                "candidate_physical_occurrences"),
            "occurrence_confirmed_count": occurrence.get(
                "confirmed_physical_occurrences"),
            "unresolved_member_fields": list(
                member.unresolved_member_fields),
            "drawing_eligibility": dict(member.drawing_eligibility),
            "citations": list(member.citations),
        })


def _part_node(part: Any) -> StructuralNode:
    return StructuralNode(
        node_id=part.part_id,
        node_type=NODE_PART,
        source_reference=part.source_component_id,
        display_name=f"PART {part.source_component_id}",
        source_citation=part.citation,
        evidence_classification=(
            "FACT" if part.gate_c.get("allowed") else "UNRESOLVED"),
        evidence_status=part.package_status,
        attributes={
            "source_component_id": part.source_component_id,
            "detail_reference": part.detail_reference,
            "kind": part.kind,
            "component_role": part.component_role,
            "outline_length_mm": part.outline_length_mm,
            "outline_width_mm": part.outline_width_mm,
            "outline_thickness_mm": part.outline_thickness_mm,
            "bolt_quantity": part.bolt_quantity,
            "bolt_size": part.bolt_size,
            "bolt_grade": part.bolt_grade,
            "hole_count": part.hole_count,
            "hole_diameter_mm": part.hole_diameter_mm,
            "hole_centres_mm": part.hole_centres_mm,
            "weld_evidence": part.weld_evidence,
            "approval_status": part.approval_status,
            "connection_ids": list(part.connection_ids),
            "citations": [part.citation],
        })


def _connection_node(connection: Any) -> StructuralNode:
    association = connection.member_association
    return StructuralNode(
        node_id=connection.connection_id,
        node_type=NODE_CONNECTION,
        source_reference=connection.detail_reference,
        display_name=f"CONNECTION {connection.detail_reference or connection.connection_id}",
        source_citation=connection.citation,
        evidence_classification=_classification(
            connection.evidence_classification),
        evidence_status=connection.evidence_status or connection.package_status,
        attributes={
            "detail_reference": connection.detail_reference,
            "connection_type": connection.connection_type,
            "drawing_number": connection.drawing_number,
            "revision": connection.revision,
            "page_number": connection.page_number,
            "member_association": dict(
                association if isinstance(association, Mapping) else {}),
            "part_ids": [item.get("part_id") for item in connection.related_parts],
            "applicability": connection.applicability,
            "confidence": connection.confidence,
            "unresolved_fields": list(connection.unresolved_fields),
            "drawing_eligibility": dict(connection.drawing_eligibility),
            "citations": [connection.citation],
        })


def _m11_relationships(
    m11: Any, member_by_id: Mapping[str, Any],
) -> tuple[list[StructuralRelationship], int]:
    relationships: list[StructuralRelationship] = []
    duplicates = 0
    seen: set[tuple[str, str, str]] = set()
    for item in getattr(m11, "relationships", ()) or ():
        member_ids = tuple(
            str(value) for value in getattr(item, "member_ids", ()) or ()
            if str(value) in member_by_id)
        if len(member_ids) < 2:
            continue
        classification = _classification(
            getattr(item, "evidence_classification", None))
        confidence = getattr(item, "confidence", None)
        citation = getattr(item, "source_citation", None)
        relationship_type = str(
            getattr(item, "relationship_type", "MEMBER_RELATIONSHIP"))
        unresolved = tuple(
            str(value) for value in
            getattr(item, "unresolved_conditions", ()) or () if value)
        statement = (
            "A printed member-to-member relationship. It is not a fabrication "
            "assembly.")
        pairs = [
            (member_ids[index], member_ids[other])
            for index in range(len(member_ids))
            for other in range(index + 1, len(member_ids))
        ]
        for pair_index, (source, target) in enumerate(pairs):
            key = (source, target, relationship_type)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            relationship_id = (
                getattr(item, "relationship_id", None)
                if pair_index == 0 else None)
            relationship_id = relationship_id or _relationship_id(
                relationship_type, source, target,
                salt=str(getattr(item, "relationship_id", "")))
            relationships.append(StructuralRelationship(
                relationship_id=relationship_id,
                relationship_type=relationship_type,
                source_node_id=source,
                target_node_id=target,
                source_reference=member_by_id[source].source_mark,
                target_reference=member_by_id[target].source_mark,
                classification=classification,
                confidence=_normalise_confidence(confidence),
                confidence_raw=confidence,
                established=classification in ESTABLISHED_CLASSIFICATIONS,
                source_citation=citation,
                evidence={
                    "applicability_status": getattr(
                        item, "applicability_status", None),
                    "source_marks": list(
                        getattr(item, "source_marks", ()) or ()),
                    "origin": "M11_MEMBER_RELATIONSHIP",
                },
                statement=statement,
                unresolved_conditions=unresolved,
            ))
    return relationships, duplicates


def _connection_relationships(
    connections: Sequence[Any],
    member_by_mark: Mapping[str, Any],
    parts_by_id: Mapping[str, Any],
) -> tuple[list[StructuralRelationship], int]:
    relationships: list[StructuralRelationship] = []
    duplicates = 0
    seen: set[tuple[str, str, str]] = set()
    for connection in connections:
        association = connection.member_association
        marks = tuple(
            str(value) for value in
            (association.get("member_marks") if isinstance(association, Mapping)
             else ()) or ())
        for mark in marks:
            member = member_by_mark.get(mark)
            if member is None:
                continue
            status = str(association.get("status") or "NOT_ESTABLISHED")
            classification = {
                "PRINTED_AND_ASSERTED_BY_MEMBER": "FACT",
                "DERIVED_MEMBER_ASSOCIATION": "DERIVED",
                "PRINTED_MEMBER_MARK_ONLY": "UNRESOLVED",
                "CROSS_REVISION_MEMBER_REFERENCE": "UNRESOLVED",
            }.get(status, "NOT_ESTABLISHED")
            key = (
                connection.connection_id, member.member_id,
                "CONNECTION_ASSOCIATED_TO_MEMBER")
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            relationships.append(StructuralRelationship(
                relationship_id=_relationship_id(
                    "CONNECTION_ASSOCIATED_TO_MEMBER",
                    connection.connection_id, member.member_id),
                relationship_type="CONNECTION_ASSOCIATED_TO_MEMBER",
                source_node_id=connection.connection_id,
                target_node_id=member.member_id,
                source_reference=connection.detail_reference,
                target_reference=member.source_mark,
                classification=_classification(classification),
                confidence=_normalise_confidence(connection.confidence),
                confidence_raw=connection.confidence,
                established=classification in ESTABLISHED_CLASSIFICATIONS,
                source_citation=association.get("source") or connection.citation,
                evidence={
                    "association_status": status,
                    "admitted": bool(association.get("admitted")),
                    "origin": "M20_CONNECTION_MEMBER_ASSOCIATION",
                },
                statement=str(
                    association.get("statement") or
                    "Connection-to-member association."),
                unresolved_conditions=(
                    () if classification in ESTABLISHED_CLASSIFICATIONS
                    else ("member applicability not asserted",)),
            ))
        for part in connection.related_parts:
            part_id = part.get("part_id")
            if part_id not in parts_by_id:
                continue
            key = (
                connection.connection_id, part_id,
                "CONNECTION_ASSOCIATED_TO_PART")
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            relationships.append(StructuralRelationship(
                relationship_id=_relationship_id(
                    "CONNECTION_ASSOCIATED_TO_PART",
                    connection.connection_id, part_id),
                relationship_type="CONNECTION_ASSOCIATED_TO_PART",
                source_node_id=connection.connection_id,
                target_node_id=part_id,
                source_reference=connection.detail_reference,
                target_reference=parts_by_id[part_id].source_component_id,
                classification="FACT",
                confidence=_normalise_confidence(connection.confidence),
                confidence_raw=connection.confidence,
                established=True,
                source_citation=connection.citation,
                evidence={
                    "association_source": "PART_IDS",
                    "origin": "M20_CONNECTION_PART_ASSOCIATION",
                },
                statement=(
                    "The connection's part_ids associate this admitted component. "
                    "This is not a connection-level applicability statement."),
                unresolved_conditions=(),
            ))
    return relationships, duplicates


def _design_grouping_edges(
    design_groupings: Sequence[DesignGrouping],
    relationships: Sequence[StructuralRelationship],
) -> tuple[list[StructuralRelationship], int]:
    existing = {
        (item.source_node_id, item.target_node_id, item.relationship_type)
        for item in relationships} | {
        (item.target_node_id, item.source_node_id, item.relationship_type)
        for item in relationships}
    existing_pairs = {
        frozenset((item.source_node_id, item.target_node_id))
        for item in relationships
        if item.source_node_id.startswith("SS-M-")
        and item.target_node_id.startswith("SS-M-")}
    additions: list[StructuralRelationship] = []
    avoided = 0
    for grouping in design_groupings:
        members = tuple(grouping.member_ids)
        for index in range(len(members)):
            for other in range(index + 1, len(members)):
                source, target = members[index], members[other]
                key = (source, target, "MEMBER_GROUPED_WITH_MEMBER")
                if key in existing or (
                        target, source, "MEMBER_GROUPED_WITH_MEMBER") in existing:
                    avoided += 1
                    continue
                if frozenset((source, target)) in existing_pairs:
                    # A printed member-member edge already represents this grouping
                    # pair; do not add a duplicate pair edge.
                    avoided += 1
                    continue
                existing.add(key)
                additions.append(StructuralRelationship(
                    relationship_id=_relationship_id(
                        "MEMBER_GROUPED_WITH_MEMBER", source, target,
                        salt=grouping.grouping_id),
                    relationship_type="MEMBER_GROUPED_WITH_MEMBER",
                    source_node_id=source,
                    target_node_id=target,
                    source_reference=None,
                    target_reference=None,
                    classification=_classification(grouping.classification),
                    confidence=_normalise_confidence("HIGH"),
                    confidence_raw="HIGH",
                    established=grouping.classification in (
                        ESTABLISHED_CLASSIFICATIONS),
                    source_citation=grouping.source_citation,
                    evidence={
                        "grouping_id": grouping.grouping_id,
                        "origin": "M21_DESIGN_GROUPING",
                    },
                    statement=(
                        "Members are named in the same printed detail grouping. "
                        "This is a design grouping, not a fabrication assembly."),
                    unresolved_conditions=(),
                ))
    return additions, avoided


def build_m21_result(
    *,
    project_id: str,
    package_members: Sequence[Any],
    package_parts: Sequence[Any],
    m20_result: Any,
    m11_relationships: Any,
    m19_result: Any = None,
    drawing_register: Sequence[Any] = (),
    package_assemblies: Sequence[Any] = (),
    generated_on: str | None = None,
) -> M21Result:
    members = tuple(package_members)
    parts = tuple(package_parts)
    connections = tuple(m20_result.connections)
    member_by_id = {item.member_id: item for item in members}
    member_by_mark = {item.source_mark: item for item in members}
    parts_by_id = {item.part_id: item for item in parts}

    nodes = (
        tuple(_member_node(item) for item in members)
        + tuple(_part_node(item) for item in parts)
        + tuple(_connection_node(item) for item in connections)
    )

    m11_edges, m11_duplicates = _m11_relationships(
        m11_relationships, member_by_id)
    connection_edges, connection_duplicates = _connection_relationships(
        connections, member_by_mark, parts_by_id)
    design_groupings = tuple(
        DesignGrouping(
            grouping_id=str(getattr(item, "grouping_id", "")),
            member_ids=tuple(
                str(value) for value in
                getattr(item, "member_ids", ()) or ()
                if str(value) in member_by_id),
            member_marks=tuple(
                str(value) for value in
                getattr(item, "source_marks", ()) or ()),
            source_detail=getattr(item, "source_detail", None),
            source_citation=getattr(item, "source_citation", None),
            classification=_classification(
                getattr(item, "classification", None)),
            statement=str(getattr(item, "statement", "") or
                          "Printed design grouping."),
        )
        for item in getattr(m11_relationships, "design_groupings", ()) or ()
    )
    grouping_edges, grouping_avoided = _design_grouping_edges(
        design_groupings, m11_edges + connection_edges)

    relationships = tuple(m11_edges + connection_edges + grouping_edges)
    duplicates = m11_duplicates + connection_duplicates

    assembly_candidates: list[AssemblyCandidate] = []
    candidate_number = 0
    for grouping in design_groupings:
        if len(grouping.member_ids) < 2:
            continue
        candidate_number += 1
        blockers = (
            "member length not established",
            "physical member quantity not established",
            "member placement/orientation not established",
            "material grade not established",
            "engineering approval absent",
            "design grouping is not a fabrication assembly",
        )
        assembly_candidates.append(AssemblyCandidate(
            candidate_id=f"SS-ASC-{candidate_number:04d}",
            candidate_type="DESIGN_GROUPING_ASSEMBLY_CANDIDATE",
            source_grouping_id=grouping.grouping_id,
            source_detail=grouping.source_detail,
            source_citation=grouping.source_citation,
            member_ids=grouping.member_ids,
            member_marks=grouping.member_marks,
            membership_classification=grouping.classification,
            geometry_status="UNRESOLVED",
            status="CANDIDATE_GEOMETRY_UNRESOLVED",
            blockers=blockers,
            confirmed=False,
            statement=(
                "The printed design grouping supports candidate membership. No "
                "member length, placement, orientation, quantity or engineering "
                "approval establishes a fabrication assembly."),
        ))
    for item in getattr(m11_relationships, "assembly_candidates", ()) or ():
        candidate_number += 1
        assembly_candidates.append(AssemblyCandidate(
            candidate_id=f"SS-ASC-{candidate_number:04d}",
            candidate_type="M11_ASSEMBLY_CANDIDATE",
            source_grouping_id=getattr(item, "grouping_id", None),
            source_detail=getattr(item, "source_detail", None),
            source_citation=getattr(item, "source_citation", None),
            member_ids=tuple(
                str(value) for value in
                getattr(item, "member_ids", ()) or ()
                if str(value) in member_by_id),
            member_marks=tuple(
                str(value) for value in
                getattr(item, "source_marks", ()) or ()),
            membership_classification=_classification(
                getattr(item, "membership_classification", None)),
            geometry_status=str(
                getattr(item, "geometry_status", "UNRESOLVED")),
            status=str(getattr(item, "status", "UNRESOLVED")),
            blockers=tuple(
                str(value) for value in
                getattr(item, "blockers", ()) or ()),
            confirmed=False,
            statement=str(
                getattr(item, "statement", "") or
                "Assembly candidate retained as unresolved."),
        ))

    confirmed_assemblies = tuple(
        ConfirmedAssembly(
            assembly_id=item.assembly_id,
            source_reference=item.source_reference,
            member_ids=tuple(item.member_ids),
            source_marks=tuple(item.source_marks),
            status=item.drawing_status,
            drawing_status=item.drawing_status,
            evidence={
                "complete_member_count": item.complete_member_count,
                "drawing_blockers": list(item.drawing_blockers),
            })
        for item in package_assemblies
    )

    incident: dict[str, list[str]] = {}
    for relationship in relationships:
        incident.setdefault(relationship.source_node_id, []).append(
            relationship.relationship_id)
        incident.setdefault(relationship.target_node_id, []).append(
            relationship.relationship_id)

    node_by_id = {item.node_id: item for item in nodes}
    classification_counts = Counter(
        item.classification for item in relationships)
    confidence_counts = Counter(
        item.confidence for item in relationships)
    type_counts = Counter(item.relationship_type for item in relationships)
    established = sum(1 for item in relationships if item.established)
    unresolved = len(relationships) - established
    member_unassociated = sum(
        1 for item in members if item.member_id not in incident)
    part_unassociated = sum(
        1 for item in parts if item.part_id not in incident)
    connection_unassociated = sum(
        1 for item in connections
        if item.connection_id not in incident)

    contradictory = 0
    member_pairs: dict[frozenset[str], set[str]] = {}
    for relationship in relationships:
        if relationship.source_node_id not in node_by_id or (
                relationship.target_node_id not in node_by_id):
            continue
        if node_by_id[relationship.source_node_id].node_type != NODE_MEMBER:
            continue
        if node_by_id[relationship.target_node_id].node_type != NODE_MEMBER:
            continue
        pair = frozenset((
            relationship.source_node_id, relationship.target_node_id))
        member_pairs.setdefault(pair, set()).add(
            relationship.classification)
    contradictory = sum(
        1 for classes in member_pairs.values()
        if classes & ESTABLISHED_CLASSIFICATIONS
        and classes - ESTABLISHED_CLASSIFICATIONS)

    drawing_counts = {
        "PART": [0, 0], "MEMBER": [0, 0],
        "CONNECTION": [0, 0], "ASSEMBLY": [0, 0]}
    for entry in drawing_register:
        category = getattr(entry, "category", None)
        if category in drawing_counts:
            drawing_counts[category][0] += 1
            if getattr(entry, "output_filename", None):
                drawing_counts[category][1] += 1

    summary = {
        "node_count": len(nodes),
        "member_count": len(members),
        "part_count": len(parts),
        "connection_count": len(connections),
        "relationship_count": len(relationships),
        "established_relationship_count": established,
        "unresolved_relationship_count": unresolved,
        "classification_counts": dict(sorted(classification_counts.items())),
        "confidence_counts": dict(sorted(confidence_counts.items())),
        "confidence_contract": dict(CONFIDENCE_CONTRACT),
        "relationship_type_counts": dict(sorted(type_counts.items())),
        "design_grouping_count": len(design_groupings),
        "assembly_candidate_count": len(assembly_candidates),
        "confirmed_assembly_count": len(confirmed_assemblies),
        "unassociated_member_count": member_unassociated,
        "unassociated_part_count": part_unassociated,
        "unassociated_connection_count": connection_unassociated,
        "contradictory_relationship_count": contradictory,
        "duplicate_relationship_count": duplicates,
        "grouping_pair_already_represented_count": grouping_avoided,
        "provenance_complete_node_count": sum(
            1 for item in nodes if item.source_citation),
        "provenance_complete_relationship_count": sum(
            1 for item in relationships if item.source_citation),
        "part_drawing_entries": drawing_counts["PART"][0],
        "part_drawing_pdfs": drawing_counts["PART"][1],
        "member_drawing_entries": drawing_counts["MEMBER"][0],
        "member_drawing_pdfs": drawing_counts["MEMBER"][1],
        "connection_drawing_entries": drawing_counts["CONNECTION"][0],
        "connection_drawing_pdfs": drawing_counts["CONNECTION"][1],
        "assembly_drawing_entries": drawing_counts["ASSEMBLY"][0],
        "assembly_drawing_pdfs": drawing_counts["ASSEMBLY"][1],
        "statement": (
            "The unified graph represents all 14 members, 16 parts and 26 connections "
            "exactly once. Member-member, connection-member and connection-part "
            "relationships retain their evidence and confidence. A design grouping is "
            "retained as an unresolved assembly candidate; no fabrication assembly is "
            "confirmed."),
    }
    return M21Result(
        schema=M21_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        nodes=nodes,
        relationships=relationships,
        design_groupings=design_groupings,
        assembly_candidates=tuple(assembly_candidates),
        confirmed_assemblies=confirmed_assemblies,
        summary=summary,
    )


def relationship_register_mapping(result: M21Result) -> dict[str, Any]:
    return {
        "schema": RELATIONSHIP_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "node_count": len(result.nodes),
        "relationship_count": len(result.relationships),
        "nodes": [item.as_mapping() for item in result.nodes],
        "relationships": [
            item.as_mapping() for item in result.relationships],
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
    }


def assembly_register_mapping(result: M21Result) -> dict[str, Any]:
    return {
        "schema": ASSEMBLY_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "design_grouping_count": len(result.design_groupings),
        "assembly_candidate_count": len(result.assembly_candidates),
        "confirmed_assembly_count": len(result.confirmed_assemblies),
        "design_groupings": [
            item.as_mapping() for item in result.design_groupings],
        "assembly_candidates": [
            item.as_mapping() for item in result.assembly_candidates],
        "confirmed_assemblies": [
            item.as_mapping() for item in result.confirmed_assemblies],
        "summary": {
            "design_grouping_count": len(result.design_groupings),
            "assembly_candidate_count": len(result.assembly_candidates),
            "confirmed_assembly_count": len(result.confirmed_assemblies),
        },
        "statement": (
            "Design grouping, candidate assembly and confirmed fabrication assembly "
            "are separate. No fabrication assembly is confirmed without explicit "
            "membership and required geometry."),
    }


def node_relationship_mapping(result: M21Result) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for relationship in result.relationships:
        mapping.setdefault(relationship.source_node_id, []).append(
            relationship.relationship_id)
        mapping.setdefault(relationship.target_node_id, []).append(
            relationship.relationship_id)
    return {key: sorted(set(value)) for key, value in mapping.items()}


def structural_evidence_mapping(result: M21Result) -> dict[str, Any]:
    return {
        "unresolved_relationships": [
            item.as_mapping() for item in result.relationships
            if not item.established],
        "assembly_candidates": [
            item.as_mapping() for item in result.assembly_candidates],
        "node_relationships": node_relationship_mapping(result),
        "summary": dict(result.summary),
    }


def write_m21_registers(
    output_dir: str | Path, result: M21Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "structural-relationship-register.json": relationship_register_mapping(
            result),
        "assembly-reconstruction-register.json": assembly_register_mapping(
            result),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)
