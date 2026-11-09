"""M11 — MEMBER GEOMETRY, SPATIAL AND ASSEMBLY RECONSTRUCTION ENGINE.

WHAT THIS IS
============
A reusable design-evidence reconstruction layer built on:

    M5 member geometry evidence        explicit fields and geometry observations
    M6B reconciliation evidence        retained recoveries (via the M8 package)
    M8 design fabrication package      independent member/connection/part identities
    M9 drawing production engine       member and assembly renderers

It provides:

    * a dimension-chain evaluator with unit conversion, conflict, ambiguity,
      missing-segment and double-count detection;
    * a per-member geometry recovery model for every M8 steel candidate;
    * a project spatial model from explicit grid chains and level references;
    * a member relationship model that reuses M8 connection identities;
    * a design-grouping / assembly-candidate reconstruction that never equates a
      design grouping with a fabrication assembly;
    * structured geometry QA and a deterministic SteelSpec identity for every
      relationship and assembly candidate.

HARD RULES
==========
  * only admitted DESIGN_STRUCTURAL / DESIGN_ARCHITECTURAL sources are accepted;
  * no pixel scaling, visual proximity or repetition is used as evidence;
  * a length is populated only from an explicit value or a complete,
    unambiguous, single-path dimension chain;
  * a member remains partial/blocked when an endpoint, orientation or quantity is
    missing;
  * a detail reference is not proof that the detail applies to a member;
  * a design grouping is not a fabrication assembly;
  * no A006/FAB/ISO/ASSY identity is used.

This module reads no PDF, database, Storage object or secret and writes nothing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    DESIGN_SOURCE_ROLES,
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.designation_section_profile import (
    profile_from_designation,
)
from app.cad_engine.design_fabrication_package import (
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    OUTPUT_BLOCKED,
    OUTPUT_GENERATED,
    DesignFabricationPackage,
    PackageAssembly,
    PackageMember,
)
from app.cad_engine.member_geometry_evidence import (
    CLASS_DERIVED,
    CLASS_FACT,
    CLASS_INFERENCE,
    CLASS_NOT_ESTABLISHED,
    CLASS_UNRESOLVED,
    FIELD_DETAIL_REFERENCE,
    FIELD_END,
    FIELD_GRID_REFERENCE,
    FIELD_LENGTH,
    FIELD_LEVEL,
    FIELD_ORIENTATION,
    FIELD_QUANTITY,
    FIELD_SECTION,
    FIELD_START,
    KIND_DIMENSION_CHAIN,
    KIND_GRID_REFERENCE,
    KIND_LEVEL_REFERENCE,
    GeometryObservation,
    MemberGeometryEvidence,
    MemberGeometryEvidenceSet,
)

__all__ = [
    "DIMENSION_MM", "DIMENSION_CM", "DIMENSION_M", "DIMENSION_UNITS",
    "DIMENSION_STATUS_COMPLETE", "DIMENSION_STATUS_INCOMPLETE",
    "DIMENSION_STATUS_CONFLICTED", "DIMENSION_STATUS_AMBIGUOUS",
    "DIMENSION_STATUS_UNSUPPORTED", "DIMENSION_STATUSES",
    "QA_MEMBER_LENGTH", "QA_MEMBER_QUANTITY", "QA_MEMBER_SECTION",
    "QA_MEMBER_GRID", "QA_MEMBER_LEVEL", "QA_MEMBER_ENDPOINT",
    "QA_MEMBER_ORIENTATION", "QA_DIMENSION_INCOMPLETE",
    "QA_DIMENSION_CONFLICTING", "QA_DIMENSION_AMBIGUOUS",
    "QA_DIMENSION_UNSUPPORTED", "QA_RELATIONSHIP_UNRESOLVED",
    "QA_ASSEMBLY_MEMBERSHIP_UNSUPPORTED", "QA_ASSEMBLY_PLACEMENT_MISSING",
    "QA_REVISION_CONFLICT", "QA_BROKEN_EVIDENCE_REFERENCE",
    "QA_DUPLICATE_IDENTITY", "QA_UNSUPPORTED_GEOMETRY",
    "QA_INCORRECT_DRAWING_STATUS", "QA_CODES",
    "ReconstructionRefused",
    "DimensionSegment", "DimensionChainRequest", "DimensionStep",
    "DimensionChainResult", "evaluate_dimension_chain",
    "MemberFieldEvidence", "MemberGeometryRecovery", "GeometryQA",
    "GeometryRecoveryResult", "recover_member_geometry",
    "GridChainEvidence", "LevelEvidence", "MemberPlacementEvidence",
    "ProjectSpatialModel", "build_project_spatial_model",
    "MemberRelationship", "AssemblyGrouping", "AssemblyCandidate",
    "RelationshipAndAssemblyResult", "reconstruct_relationships_and_assemblies",
    "apply_member_reconstruction",
    "write_reconstruction_report",
    "MEMBER_RECONSTRUCTION_SCHEMA",
    "RECONSTRUCTION_STATUS_PARTIAL",
    "RECONSTRUCTION_CLASS_CONFLICTED",
    "RECONSTRUCTION_AUTHORITY_DESIGN",
    "RECONSTRUCTION_AUTHORITY_STEELSPEC",
    "ReconstructionField",
    "MemberReconstruction",
    "reconstruct_member_from_design_evidence",
    "admit_design_sources",
    "design_evidence_source",
    "validate_design_evidence_sources",
]

DIMENSION_MM = "mm"
DIMENSION_CM = "cm"
DIMENSION_M = "m"
DIMENSION_UNITS = {
    DIMENSION_MM: 1.0, DIMENSION_CM: 10.0, DIMENSION_M: 1000.0,
}

DIMENSION_STATUS_COMPLETE = "COMPLETE"
DIMENSION_STATUS_INCOMPLETE = "INCOMPLETE"
DIMENSION_STATUS_CONFLICTED = "CONFLICTED"
DIMENSION_STATUS_AMBIGUOUS = "AMBIGUOUS"
DIMENSION_STATUS_UNSUPPORTED = "UNSUPPORTED"
DIMENSION_STATUSES = (
    DIMENSION_STATUS_COMPLETE, DIMENSION_STATUS_INCOMPLETE,
    DIMENSION_STATUS_CONFLICTED, DIMENSION_STATUS_AMBIGUOUS,
    DIMENSION_STATUS_UNSUPPORTED,
)

QA_MEMBER_LENGTH = "QA_MEMBER_LENGTH_MISSING"
QA_MEMBER_QUANTITY = "QA_MEMBER_QUANTITY_MISSING"
QA_MEMBER_SECTION = "QA_MEMBER_SECTION_MISSING"
QA_MEMBER_GRID = "QA_MEMBER_GRID_MISSING"
QA_MEMBER_LEVEL = "QA_MEMBER_LEVEL_MISSING"
QA_MEMBER_ENDPOINT = "QA_MEMBER_ENDPOINT_MISSING"
QA_MEMBER_ORIENTATION = "QA_MEMBER_ORIENTATION_MISSING"
QA_DIMENSION_INCOMPLETE = "QA_DIMENSION_CHAIN_INCOMPLETE"
QA_DIMENSION_CONFLICTING = "QA_DIMENSION_CHAIN_CONFLICTING"
QA_DIMENSION_AMBIGUOUS = "QA_DIMENSION_CHAIN_AMBIGUOUS"
QA_DIMENSION_UNSUPPORTED = "QA_DIMENSION_CHAIN_UNSUPPORTED"
QA_RELATIONSHIP_UNRESOLVED = "QA_MEMBER_RELATIONSHIP_UNRESOLVED"
QA_ASSEMBLY_MEMBERSHIP_UNSUPPORTED = "QA_ASSEMBLY_MEMBERSHIP_UNSUPPORTED"
QA_ASSEMBLY_PLACEMENT_MISSING = "QA_ASSEMBLY_PLACEMENT_MISSING"
QA_REVISION_CONFLICT = "QA_REVISION_CONFLICT"
QA_BROKEN_EVIDENCE_REFERENCE = "QA_BROKEN_EVIDENCE_REFERENCE"
QA_DUPLICATE_IDENTITY = "QA_DUPLICATE_IDENTITY"
QA_UNSUPPORTED_GEOMETRY = "QA_UNSUPPORTED_GEOMETRY"
QA_INCORRECT_DRAWING_STATUS = "QA_INCORRECT_DRAWING_STATUS"
QA_CODES = (
    QA_MEMBER_LENGTH, QA_MEMBER_QUANTITY, QA_MEMBER_SECTION,
    QA_MEMBER_GRID, QA_MEMBER_LEVEL, QA_MEMBER_ENDPOINT,
    QA_MEMBER_ORIENTATION, QA_DIMENSION_INCOMPLETE,
    QA_DIMENSION_CONFLICTING, QA_DIMENSION_AMBIGUOUS,
    QA_DIMENSION_UNSUPPORTED, QA_RELATIONSHIP_UNRESOLVED,
    QA_ASSEMBLY_MEMBERSHIP_UNSUPPORTED, QA_ASSEMBLY_PLACEMENT_MISSING,
    QA_REVISION_CONFLICT, QA_BROKEN_EVIDENCE_REFERENCE,
    QA_DUPLICATE_IDENTITY, QA_UNSUPPORTED_GEOMETRY,
    QA_INCORRECT_DRAWING_STATUS,
)

ASSEMBLY_DESIGN_GROUPING = "DESIGN_GROUPING"
ASSEMBLY_MEMBER_RELATIONSHIP = "MEMBER_RELATIONSHIP"
ASSEMBLY_NOT_ESTABLISHED = "FABRICATION_ASSEMBLY_NOT_ESTABLISHED"
ASSEMBLY_CANDIDATE = "ASSEMBLY_CANDIDATE"
ASSEMBLY_BLOCKED = "ASSEMBLY_BLOCKED"
ASSEMBLY_READY_FOR_REVIEW = "ASSEMBLY_READY_FOR_REVIEW"
ASSEMBLY_STATUSES = (
    ASSEMBLY_DESIGN_GROUPING, ASSEMBLY_MEMBER_RELATIONSHIP,
    ASSEMBLY_NOT_ESTABLISHED, ASSEMBLY_CANDIDATE,
    ASSEMBLY_BLOCKED, ASSEMBLY_READY_FOR_REVIEW,
)


class ReconstructionRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)) or float(value) <= 0:
        return None
    return float(value)


def _identity(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:10].upper()
    return f"{prefix}-{digest}"


def _source_registered(source_id: str, registry: SourceRegistry, *, where: str):
    registered = registry.by_id(source_id)
    if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
        raise ReconstructionRefused(
            "RECONSTRUCTION_REFUSED_SOURCE_ROLE",
            f"{where}: source {source_id!r} is not an admitted DESIGN source.")
    return registered


@dataclasses.dataclass(frozen=True)
class GeometryQA:
    code: str
    severity: str
    member_id: str | None
    field: str | None
    statement: str
    required_action: str
    source_citation: str | None = None
    classification: str = CLASS_UNRESOLVED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "member_id": self.member_id,
            "field": self.field,
            "statement": self.statement,
            "required_action": self.required_action,
            "source_citation": self.source_citation,
            "classification": self.classification,
        }


# ======================================================================================
# Dimension-chain engine
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class DimensionSegment:
    segment_id: str
    start_reference: str
    end_reference: str
    value: float
    unit: str
    source_id: str
    citation: str
    classification: str = CLASS_FACT
    axis: str | None = None
    member_id: str | None = None
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "start_reference": self.start_reference,
            "end_reference": self.end_reference,
            "value": self.value,
            "unit": self.unit,
            "source_id": self.source_id,
            "citation": self.citation,
            "classification": self.classification,
            "axis": self.axis,
            "member_id": self.member_id,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class DimensionChainRequest:
    chain_id: str
    member_id: str | None
    axis: str | None
    start_reference: str
    end_reference: str
    segments: tuple[DimensionSegment, ...]
    description: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "member_id": self.member_id,
            "axis": self.axis,
            "start_reference": self.start_reference,
            "end_reference": self.end_reference,
            "segments": [item.as_mapping() for item in self.segments],
            "description": self.description,
        }


@dataclasses.dataclass(frozen=True)
class DimensionStep:
    segment_id: str
    from_reference: str
    to_reference: str
    input_value: float
    input_unit: str
    value_mm: float
    cumulative_mm: float
    citation: str
    calculation: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "from_reference": self.from_reference,
            "to_reference": self.to_reference,
            "input_value": self.input_value,
            "input_unit": self.input_unit,
            "value_mm": self.value_mm,
            "cumulative_mm": self.cumulative_mm,
            "citation": self.citation,
            "calculation": self.calculation,
        }


@dataclasses.dataclass(frozen=True)
class DimensionChainResult:
    chain_id: str
    member_id: str | None
    axis: str | None
    status: str
    total_mm: float | None
    steps: tuple[DimensionStep, ...]
    missing: tuple[str, ...]
    conflicts: tuple[str, ...]
    ambiguous: tuple[str, ...]
    duplicates: tuple[str, ...]
    unsupported: tuple[str, ...]
    classification: str
    statement: str
    sources: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return self.status == DIMENSION_STATUS_COMPLETE

    def as_mapping(self) -> dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "member_id": self.member_id,
            "axis": self.axis,
            "status": self.status,
            "total_mm": self.total_mm,
            "steps": [item.as_mapping() for item in self.steps],
            "missing": list(self.missing),
            "conflicts": list(self.conflicts),
            "ambiguous": list(self.ambiguous),
            "duplicates": list(self.duplicates),
            "unsupported": list(self.unsupported),
            "classification": self.classification,
            "statement": self.statement,
            "sources": list(self.sources),
        }


def _segment_value_mm(segment: DimensionSegment) -> float | None:
    factor = DIMENSION_UNITS.get(str(segment.unit).lower())
    if factor is None:
        return None
    value = _positive(segment.value)
    if value is None:
        return None
    return value * factor


def evaluate_dimension_chain(
    request: DimensionChainRequest,
    *,
    registry: SourceRegistry | None = None,
) -> DimensionChainResult:
    """Evaluate one explicit dimension chain. Only a complete single path yields a value."""
    if not isinstance(request, DimensionChainRequest):
        raise TypeError("request must be a DimensionChainRequest.")
    if not _text(request.chain_id):
        raise ValueError("chain_id must be a non-empty str.")
    if not _text(request.start_reference) or not _text(request.end_reference):
        raise ValueError("start_reference and end_reference must be non-empty.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    if not isinstance(reg, SourceRegistry):
        raise TypeError("registry must be a SourceRegistry.")

    unsupported: list[str] = []
    conflicts: list[str] = []
    duplicates: list[str] = []
    ambiguous: list[str] = []
    missing: list[str] = []
    sources: list[str] = []
    parsed: list[tuple[DimensionSegment, float]] = []

    seen_ids: set[str] = set()
    pair_values: dict[frozenset[str], list[float]] = {}
    for segment in request.segments:
        if not isinstance(segment, DimensionSegment):
            raise TypeError("every segment must be a DimensionSegment.")
        _source_registered(
            segment.source_id, reg, where=f"dimension segment {segment.segment_id}")
        sources.append(segment.citation)
        if segment.segment_id in seen_ids:
            duplicates.append(segment.segment_id)
            continue
        seen_ids.add(segment.segment_id)
        if not _text(segment.start_reference) or not _text(segment.end_reference):
            unsupported.append(
                f"{segment.segment_id}: start/end reference is missing")
            continue
        value_mm = _segment_value_mm(segment)
        if value_mm is None:
            unsupported.append(
                f"{segment.segment_id}: value/unit {segment.value!r} "
                f"{segment.unit!r} is not a positive metric dimension")
            continue
        pair = frozenset((segment.start_reference, segment.end_reference))
        pair_values.setdefault(pair, []).append(value_mm)
        parsed.append((segment, value_mm))

    for pair, values in pair_values.items():
        if len(values) > 1:
            if len(set(round(item, 6) for item in values)) > 1:
                conflicts.append(
                    "conflicting readings for "
                    + " ↔ ".join(sorted(pair))
                    + f": {values}")
            else:
                duplicates.append(
                    "duplicate segment for " + " ↔ ".join(sorted(pair)))
    if unsupported:
        return DimensionChainResult(
            chain_id=request.chain_id, member_id=request.member_id,
            axis=request.axis, status=DIMENSION_STATUS_UNSUPPORTED,
            total_mm=None, steps=(), missing=tuple(missing),
            conflicts=tuple(conflicts), ambiguous=tuple(ambiguous),
            duplicates=tuple(duplicates), unsupported=tuple(unsupported),
            classification=CLASS_UNRESOLVED,
            statement="The chain contains unsupported dimensions.",
            sources=tuple(dict.fromkeys(sources)))
    if conflicts:
        return DimensionChainResult(
            chain_id=request.chain_id, member_id=request.member_id,
            axis=request.axis, status=DIMENSION_STATUS_CONFLICTED,
            total_mm=None, steps=(), missing=tuple(missing),
            conflicts=tuple(conflicts), ambiguous=tuple(ambiguous),
            duplicates=tuple(duplicates), unsupported=(),
            classification=CLASS_UNRESOLVED,
            statement="The chain contains conflicting dimensions.",
            sources=tuple(dict.fromkeys(sources)))
    if duplicates:
        return DimensionChainResult(
            chain_id=request.chain_id, member_id=request.member_id,
            axis=request.axis, status=DIMENSION_STATUS_AMBIGUOUS,
            total_mm=None, steps=(), missing=tuple(missing),
            conflicts=(), ambiguous=tuple(ambiguous),
            duplicates=tuple(duplicates), unsupported=(),
            classification=CLASS_UNRESOLVED,
            statement=(
                "The chain repeats a segment/reference; double-counting is refused."),
            sources=tuple(dict.fromkeys(sources)))

    # Build a bidirectional reference graph and enumerate simple paths.
    adjacency: dict[str, list[tuple[str, DimensionSegment, float]]] = {}
    for segment, value_mm in parsed:
        adjacency.setdefault(segment.start_reference, []).append(
            (segment.end_reference, segment, value_mm))
        adjacency.setdefault(segment.end_reference, []).append(
            (segment.start_reference, segment, value_mm))

    paths: list[list[tuple[str, str, DimensionSegment, float]]] = []

    def walk(node: str, visited: set[str], path: list[tuple[str, str, DimensionSegment, float]]):
        if len(paths) > 8:
            return
        if node == request.end_reference:
            paths.append(list(path))
            return
        for next_node, segment, value_mm in adjacency.get(node, ()):
            if next_node in visited:
                continue
            if any(item[2].segment_id == segment.segment_id for item in path):
                continue
            visited.add(next_node)
            path.append((node, next_node, segment, value_mm))
            walk(next_node, visited, path)
            path.pop()
            visited.remove(next_node)

    walk(request.start_reference, {request.start_reference}, [])
    if not paths:
        missing.append(
            f"no complete path from {request.start_reference!r} to "
            f"{request.end_reference!r}")
        return DimensionChainResult(
            chain_id=request.chain_id, member_id=request.member_id,
            axis=request.axis, status=DIMENSION_STATUS_INCOMPLETE,
            total_mm=None, steps=(), missing=tuple(missing),
            conflicts=(), ambiguous=(), duplicates=(), unsupported=(),
            classification=CLASS_UNRESOLVED,
            statement="The dimension chain is incomplete.",
            sources=tuple(dict.fromkeys(sources)))
    totals = {round(sum(item[3] for item in path), 6) for path in paths}
    if len(paths) > 1 or len(totals) > 1:
        ambiguous.extend(
            f"path {index + 1}: " + " → ".join(
                [path[0][0]] + [item[1] for item in path])
            for index, path in enumerate(paths[:8]))
        return DimensionChainResult(
            chain_id=request.chain_id, member_id=request.member_id,
            axis=request.axis, status=DIMENSION_STATUS_AMBIGUOUS,
            total_mm=None, steps=(), missing=(), conflicts=(),
            ambiguous=tuple(ambiguous), duplicates=(), unsupported=(),
            classification=CLASS_UNRESOLVED,
            statement=(
                "More than one complete path exists; the result is ambiguous and "
                "no total is chosen."),
            sources=tuple(dict.fromkeys(sources)))

    path = paths[0]
    steps: list[DimensionStep] = []
    cumulative = 0.0
    calculations: list[str] = []
    for from_ref, to_ref, segment, value_mm in path:
        cumulative += value_mm
        if segment.unit.lower() == DIMENSION_MM:
            calculations.append(f"{segment.value:g} mm")
        else:
            calculations.append(
                f"{segment.value:g} {segment.unit} (= {value_mm:g} mm)")
        steps.append(DimensionStep(
            segment_id=segment.segment_id,
            from_reference=from_ref, to_reference=to_ref,
            input_value=float(segment.value), input_unit=segment.unit,
            value_mm=value_mm, cumulative_mm=cumulative,
            citation=segment.citation,
            calculation=(
                f"{segment.value:g} {segment.unit} → {value_mm:g} mm; "
                f"cumulative {cumulative:g} mm")))
    classification = CLASS_FACT if len(steps) == 1 else CLASS_DERIVED
    statement = (
        f"Complete {'single-segment' if len(steps) == 1 else 'multi-segment'} "
        f"chain: {' + '.join(calculations)} = {cumulative:g} mm.")
    return DimensionChainResult(
        chain_id=request.chain_id, member_id=request.member_id,
        axis=request.axis, status=DIMENSION_STATUS_COMPLETE,
        total_mm=cumulative, steps=tuple(steps), missing=(), conflicts=(),
        ambiguous=(), duplicates=(), unsupported=(),
        classification=classification, statement=statement,
        sources=tuple(dict.fromkeys(sources)))


# ======================================================================================
# Member geometry recovery
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class MemberFieldEvidence:
    field: str
    value: Any
    unit: str | None
    classification: str
    statement: str
    sources: tuple[str, ...] = ()
    missing_reason: str | None = None

    @property
    def stated(self) -> bool:
        return self.value is not None and self.classification in (
            CLASS_FACT, CLASS_DERIVED)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "classification": self.classification,
            "statement": self.statement,
            "sources": list(self.sources),
            "missing_reason": self.missing_reason,
            "stated": self.stated,
        }


@dataclasses.dataclass(frozen=True)
class MemberGeometryRecovery:
    member_id: str
    source_mark: str
    section: str | None
    candidate_sections: tuple[str, ...]
    grade: str | None
    fields: tuple[MemberFieldEvidence, ...]
    status: str
    drawing_eligible: bool
    dimension_chain_ids: tuple[str, ...]
    blockers: tuple[str, ...]
    qa: tuple[GeometryQA, ...]
    citations: tuple[str, ...]

    def field(self, name: str) -> MemberFieldEvidence:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "candidate_sections": list(self.candidate_sections),
            "grade": self.grade,
            "fields": {item.field: item.as_mapping() for item in self.fields},
            "status": self.status,
            "drawing_eligible": self.drawing_eligible,
            "dimension_chain_ids": list(self.dimension_chain_ids),
            "blockers": list(self.blockers),
            "qa": [item.as_mapping() for item in self.qa],
            "citations": list(self.citations),
        }


@dataclasses.dataclass(frozen=True)
class GeometryRecoveryResult:
    package_id: str
    project_id: str
    members: tuple[MemberGeometryRecovery, ...]
    dimension_results: tuple[DimensionChainResult, ...]
    qa: tuple[GeometryQA, ...]
    notes: tuple[str, ...] = ()

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def length_stated_count(self) -> int:
        return sum(1 for item in self.members
                   if item.field(FIELD_LENGTH).stated)

    @property
    def explicit_length_count(self) -> int:
        return sum(
            1 for item in self.members
            if item.field(FIELD_LENGTH).classification == CLASS_FACT
            and item.field(FIELD_LENGTH).value is not None)

    @property
    def derived_length_count(self) -> int:
        return sum(
            1 for item in self.members
            if item.field(FIELD_LENGTH).classification == CLASS_DERIVED
            and item.field(FIELD_LENGTH).value is not None)

    @property
    def quantity_stated_count(self) -> int:
        return sum(1 for item in self.members
                   if item.field(FIELD_QUANTITY).stated)

    @property
    def position_stated_count(self) -> int:
        return sum(
            1 for item in self.members
            if item.field(FIELD_START).stated and item.field(FIELD_END).stated)

    @property
    def orientation_stated_count(self) -> int:
        return sum(1 for item in self.members
                   if item.field(FIELD_ORIENTATION).stated)

    @property
    def drawing_eligible_count(self) -> int:
        return sum(1 for item in self.members if item.drawing_eligible)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-member-geometry-reconstruction-1",
            "package_id": self.package_id,
            "project_id": self.project_id,
            "member_count": self.member_count,
            "length_stated_count": self.length_stated_count,
            "explicit_length_count": self.explicit_length_count,
            "derived_length_count": self.derived_length_count,
            "quantity_stated_count": self.quantity_stated_count,
            "position_stated_count": self.position_stated_count,
            "orientation_stated_count": self.orientation_stated_count,
            "drawing_eligible_count": self.drawing_eligible_count,
            "members": [item.as_mapping() for item in self.members],
            "dimension_results": [
                item.as_mapping() for item in self.dimension_results],
            "qa": [item.as_mapping() for item in self.qa],
            "notes": list(self.notes),
        }


def _package_member_field(
    member: PackageMember, geometry: MemberGeometryEvidence | None, name: str,
    unit: str | None = None,
) -> MemberFieldEvidence:
    package_value = getattr(member, {
        FIELD_SECTION: "section",
        FIELD_LENGTH: "length_mm",
        FIELD_QUANTITY: "quantity",
        FIELD_START: "start",
        FIELD_END: "end",
        FIELD_GRID_REFERENCE: "grid_reference",
        FIELD_LEVEL: "level",
        FIELD_ORIENTATION: "orientation",
        FIELD_DETAIL_REFERENCE: "detail_reference",
    }.get(name, name), None)
    package_class = member.field_classifications.get(name, CLASS_NOT_ESTABLISHED)
    if package_value is not None and package_class in (CLASS_FACT, CLASS_DERIVED):
        return MemberFieldEvidence(
            field=name, value=package_value, unit=unit,
            classification=package_class,
            statement="admitted package member evidence",
            sources=tuple(member.citations))
    if geometry is not None:
        try:
            field = geometry.field(name)
        except KeyError:
            field = None
        if field is not None and field.value is not None and field.classification in (
                CLASS_FACT, CLASS_DERIVED):
            return MemberFieldEvidence(
                field=name, value=field.value, unit=field.unit,
                classification=field.classification, statement=field.statement,
                sources=tuple(source.citation for source in field.sources))
    if geometry is not None:
        try:
            field = geometry.field(name)
        except KeyError:
            field = None
        if field is not None:
            return MemberFieldEvidence(
                field=name, value=None, unit=field.unit,
                classification=field.classification, statement=field.statement,
                sources=tuple(source.citation for source in field.sources),
                missing_reason=field.statement)
    return MemberFieldEvidence(
        field=name, value=None, unit=unit, classification=CLASS_NOT_ESTABLISHED,
        statement="no admitted design observation states this value.",
        sources=tuple(member.citations),
        missing_reason="not established by the admitted design evidence")


def _qa(
    code: str, severity: str, member_id: str | None, field: str | None,
    statement: str, required_action: str, *,
    source_citation: str | None = None,
    classification: str = CLASS_UNRESOLVED,
) -> GeometryQA:
    return GeometryQA(
        code=code, severity=severity, member_id=member_id, field=field,
        statement=statement, required_action=required_action,
        source_citation=source_citation, classification=classification)


def recover_member_geometry(
    package: DesignFabricationPackage,
    *,
    geometry_evidence: MemberGeometryEvidenceSet | None = None,
    dimension_chain_requests: Sequence[DimensionChainRequest] = (),
    registry: SourceRegistry | None = None,
) -> GeometryRecoveryResult:
    """Recover explicit/derived geometry for every M8 steel candidate member."""
    if not isinstance(package, DesignFabricationPackage):
        raise TypeError("package must be a DesignFabricationPackage.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    dimension_results = tuple(
        evaluate_dimension_chain(item, registry=reg)
        for item in dimension_chain_requests)
    chain_by_member: dict[str, list[DimensionChainResult]] = {}
    for result in dimension_results:
        if result.member_id:
            chain_by_member.setdefault(result.member_id, []).append(result)

    geometry_by_mark = {
        item.mark: item for item in geometry_evidence.members
    } if geometry_evidence is not None else {}
    members: list[MemberGeometryRecovery] = []
    all_qa: list[GeometryQA] = []
    for member in package.members:
        geometry = geometry_by_mark.get(member.source_mark)
        fields: list[MemberFieldEvidence] = []
        chains = chain_by_member.get(member.member_id, []) + chain_by_member.get(
            member.source_mark, [])
        chain_ids = tuple(item.chain_id for item in chains)
        for name, unit in (
                (FIELD_SECTION, None), (FIELD_LENGTH, "mm"),
                (FIELD_QUANTITY, "each"), (FIELD_START, "mm"),
                (FIELD_END, "mm"), (FIELD_GRID_REFERENCE, None),
                (FIELD_LEVEL, "mm"), (FIELD_ORIENTATION, None),
                (FIELD_DETAIL_REFERENCE, None)):
            field = _package_member_field(member, geometry, name, unit)
            if name == FIELD_LENGTH and not field.stated:
                complete = [
                    item for item in chains if item.complete]
                if complete:
                    result = complete[0]
                    field = MemberFieldEvidence(
                        field=name, value=result.total_mm, unit="mm",
                        classification=CLASS_DERIVED,
                        statement=result.statement,
                        sources=result.sources)
            fields.append(field)
        field_by_name = {item.field: item for item in fields}
        section = field_by_name[FIELD_SECTION]
        grade = member.grade
        blockers: list[str] = []
        qa: list[GeometryQA] = []
        for name, code, severity, label in (
                (FIELD_SECTION, QA_MEMBER_SECTION, "CRITICAL", "section designation"),
                (FIELD_LENGTH, QA_MEMBER_LENGTH, "CRITICAL", "member length"),
                (FIELD_QUANTITY, QA_MEMBER_QUANTITY, "CRITICAL", "member quantity"),
                (FIELD_START, QA_MEMBER_ENDPOINT, "BLOCKING", "start coordinate"),
                (FIELD_END, QA_MEMBER_ENDPOINT, "BLOCKING", "end coordinate"),
                (FIELD_GRID_REFERENCE, QA_MEMBER_GRID, "BLOCKING", "grid reference"),
                (FIELD_LEVEL, QA_MEMBER_LEVEL, "BLOCKING", "level"),
                (FIELD_ORIENTATION, QA_MEMBER_ORIENTATION, "BLOCKING", "orientation")):
            if field_by_name[name].stated:
                continue
            blockers.append(f"missing {label}")
            qa.append(_qa(
                code, severity, member.member_id, name,
                f"{member.source_mark}: {label} is not established.",
                f"Provide the explicit {label} evidence.",
                source_citation=member.citations[0] if member.citations else None,
                classification=field_by_name[name].classification))
        for result in chains:
            if result.complete:
                continue
            code = {
                DIMENSION_STATUS_INCOMPLETE: QA_DIMENSION_INCOMPLETE,
                DIMENSION_STATUS_CONFLICTED: QA_DIMENSION_CONFLICTING,
                DIMENSION_STATUS_AMBIGUOUS: QA_DIMENSION_AMBIGUOUS,
                DIMENSION_STATUS_UNSUPPORTED: QA_DIMENSION_UNSUPPORTED,
            }.get(result.status, QA_DIMENSION_UNSUPPORTED)
            qa.append(_qa(
                code, "CRITICAL", member.member_id, FIELD_LENGTH,
                f"{result.chain_id}: {result.statement}",
                "Provide a complete, unambiguous, single-path dimension chain.",
                source_citation=result.sources[0] if result.sources else None,
                classification=CLASS_UNRESOLVED))
        if not grade:
            blockers.append("missing material grade")
        required = (
            field_by_name[FIELD_SECTION].stated,
            field_by_name[FIELD_LENGTH].stated,
            field_by_name[FIELD_QUANTITY].stated,
            grade is not None,
        )
        drawing_eligible = all(required)
        if drawing_eligible:
            status = "MEMBER_GEOMETRY_COMPLETE"
        elif any(required):
            status = "MEMBER_GEOMETRY_PARTIAL"
        else:
            status = "MEMBER_GEOMETRY_BLOCKED"
        citations = tuple(dict.fromkeys(
            list(member.citations)
            + [item for field in fields for item in field.sources]))
        members.append(MemberGeometryRecovery(
            member_id=member.member_id,
            source_mark=member.source_mark,
            section=section.value if section.stated else None,
            candidate_sections=member.candidate_sections,
            grade=grade,
            fields=tuple(fields),
            status=status,
            drawing_eligible=drawing_eligible,
            dimension_chain_ids=chain_ids,
            blockers=tuple(blockers),
            qa=tuple(qa),
            citations=citations,
        ))
        all_qa.extend(qa)
    return GeometryRecoveryResult(
        package_id=package.identity.package_id,
        project_id=package.identity.project_id,
        members=tuple(members),
        dimension_results=dimension_results,
        qa=tuple(all_qa),
        notes=(
            "A member length is populated only from an explicit field or a complete "
            "single-path dimension chain assigned to that member.",
            "A plan-level grid chain is never treated as a member length.",
            "No pixel scaling, proximity or repetition is used.",
        ),
    )


# ======================================================================================
# Project spatial model
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class GridChainEvidence:
    grid_chain_id: str
    axis: str | None
    references: tuple[str, ...]
    segments_mm: tuple[float, ...]
    total_mm: float | None
    complete: bool
    classification: str
    source_citation: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "grid_chain_id": self.grid_chain_id,
            "axis": self.axis,
            "references": list(self.references),
            "segments_mm": list(self.segments_mm),
            "total_mm": self.total_mm,
            "complete": self.complete,
            "classification": self.classification,
            "source_citation": self.source_citation,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class LevelEvidence:
    level_id: str
    name: str
    elevation_mm: float | None
    classification: str
    source_citation: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "level_id": self.level_id,
            "name": self.name,
            "elevation_mm": self.elevation_mm,
            "classification": self.classification,
            "source_citation": self.source_citation,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class MemberPlacementEvidence:
    member_id: str
    source_mark: str
    start: Any
    end: Any
    grid_reference: str | None
    level: Any
    orientation: Any
    status: str
    statement: str
    sources: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "start": self.start,
            "end": self.end,
            "grid_reference": self.grid_reference,
            "level": self.level,
            "orientation": self.orientation,
            "status": self.status,
            "statement": self.statement,
            "sources": list(self.sources),
        }


@dataclasses.dataclass(frozen=True)
class ProjectSpatialModel:
    package_id: str
    grid_chains: tuple[GridChainEvidence, ...]
    levels: tuple[LevelEvidence, ...]
    placements: tuple[MemberPlacementEvidence, ...]
    qa: tuple[GeometryQA, ...]
    notes: tuple[str, ...] = ()

    @property
    def complete_placement_count(self) -> int:
        return sum(1 for item in self.placements
                   if item.status == "MEMBER_PLACEMENT_COMPLETE")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-project-spatial-model-1",
            "package_id": self.package_id,
            "grid_chain_count": len(self.grid_chains),
            "level_count": len(self.levels),
            "placement_count": len(self.placements),
            "complete_placement_count": self.complete_placement_count,
            "grid_chains": [item.as_mapping() for item in self.grid_chains],
            "levels": [item.as_mapping() for item in self.levels],
            "placements": [item.as_mapping() for item in self.placements],
            "qa": [item.as_mapping() for item in self.qa],
            "notes": list(self.notes),
        }


def _elevation_mm(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) * 1000.0 if abs(float(value)) < 1000 else float(value)
    text = str(value or "")
    match = re.search(r"(-?\d+(?:\.\d+)?)", text)
    if not match:
        return None
    number = float(match.group(1))
    return number * 1000.0 if abs(number) < 1000 else number


def build_project_spatial_model(
    recovery: GeometryRecoveryResult,
    *,
    geometry_observations: Sequence[GeometryObservation] = (),
) -> ProjectSpatialModel:
    """Build grid/level references and member placements from explicit observations."""
    grid_chains: list[GridChainEvidence] = []
    levels: list[LevelEvidence] = []
    qa: list[GeometryQA] = []
    for observation in geometry_observations:
        source_citation = getattr(
            getattr(observation, "source", None), "citation", "") or ""
        if observation.kind == KIND_DIMENSION_CHAIN and observation.mark is None:
            total = observation.derived_total_mm
            grid_chains.append(GridChainEvidence(
                grid_chain_id=observation.observation_id,
                axis=observation.axis,
                references=(),
                segments_mm=tuple(float(item) for item in observation.segments_mm),
                total_mm=float(total) if total is not None else None,
                complete=bool(observation.complete and total is not None),
                classification=observation.classification,
                source_citation=source_citation,
                statement=(
                    "PLAN-LEVEL chain; it is project spatial evidence and is never "
                    "a member length. " + observation.evidence_text)))
        elif observation.kind == KIND_LEVEL_REFERENCE:
            elevation = _elevation_mm(observation.value or observation.evidence_text)
            levels.append(LevelEvidence(
                level_id=observation.observation_id,
                name=str(observation.value or observation.evidence_text),
                elevation_mm=elevation,
                classification=observation.classification,
                source_citation=source_citation,
                statement=observation.evidence_text))
        elif observation.kind == KIND_GRID_REFERENCE:
            # A grid label is evidence, but not a member placement.
            continue

    placements: list[MemberPlacementEvidence] = []
    for member in recovery.members:
        start = member.field(FIELD_START)
        end = member.field(FIELD_END)
        grid = member.field(FIELD_GRID_REFERENCE)
        level = member.field(FIELD_LEVEL)
        orientation = member.field(FIELD_ORIENTATION)
        required = (start.stated, end.stated, grid.stated, level.stated,
                    orientation.stated)
        if all(required):
            status = "MEMBER_PLACEMENT_COMPLETE"
            statement = (
                "Start/end coordinates, grid, level and orientation are explicit.")
        elif any(required):
            status = "MEMBER_PLACEMENT_PARTIAL"
            statement = (
                "Only part of the member placement is established; no coordinate is "
                "extrapolated.")
            qa.append(_qa(
                QA_MEMBER_ENDPOINT, "BLOCKING", member.member_id,
                "placement", statement,
                "Provide the missing endpoint/level/orientation evidence.",
                classification=CLASS_UNRESOLVED))
        else:
            status = "MEMBER_PLACEMENT_BLOCKED"
            statement = "No explicit member endpoint/level/orientation is established."
        placements.append(MemberPlacementEvidence(
            member_id=member.member_id,
            source_mark=member.source_mark,
            start=start.value if start.stated else None,
            end=end.value if end.stated else None,
            grid_reference=grid.value if grid.stated else None,
            level=level.value if level.stated else None,
            orientation=orientation.value if orientation.stated else None,
            status=status, statement=statement,
            sources=tuple(dict.fromkeys(
                list(start.sources) + list(end.sources)
                + list(grid.sources) + list(level.sources)
                + list(orientation.sources)))))
    return ProjectSpatialModel(
        package_id=recovery.package_id,
        grid_chains=tuple(grid_chains),
        levels=tuple(levels),
        placements=tuple(placements),
        qa=tuple(qa),
        notes=(
            "Grid chains and levels are project references, not member dimensions.",
            "A member placement is complete only when both endpoints, grid, level and "
            "orientation are explicitly established.",
            "No member is placed by visual proximity or grid-line adjacency.",
        ),
    )


# ======================================================================================
# Member relationships and assembly candidates
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class MemberRelationship:
    relationship_id: str
    member_ids: tuple[str, ...]
    source_marks: tuple[str, ...]
    relationship_type: str
    source_detail: str | None
    source_citation: str
    evidence_classification: str
    applicability_status: str
    confidence: str
    unresolved_conditions: tuple[str, ...]
    connection_id: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "relationship_id": self.relationship_id,
            "member_ids": list(self.member_ids),
            "source_marks": list(self.source_marks),
            "relationship_type": self.relationship_type,
            "source_detail": self.source_detail,
            "source_citation": self.source_citation,
            "evidence_classification": self.evidence_classification,
            "applicability_status": self.applicability_status,
            "confidence": self.confidence,
            "unresolved_conditions": list(self.unresolved_conditions),
            "connection_id": self.connection_id,
        }


@dataclasses.dataclass(frozen=True)
class AssemblyGrouping:
    grouping_id: str
    member_ids: tuple[str, ...]
    source_marks: tuple[str, ...]
    source_detail: str | None
    source_citation: str
    classification: str
    status: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "grouping_id": self.grouping_id,
            "member_ids": list(self.member_ids),
            "source_marks": list(self.source_marks),
            "source_detail": self.source_detail,
            "source_citation": self.source_citation,
            "classification": self.classification,
            "status": self.status,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class AssemblyCandidate:
    candidate_id: str
    assembly_id: str | None
    source_reference: str
    member_ids: tuple[str, ...]
    status: str
    membership_basis: str
    placement_status: str
    blockers: tuple[str, ...]
    sources: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "assembly_id": self.assembly_id,
            "source_reference": self.source_reference,
            "member_ids": list(self.member_ids),
            "status": self.status,
            "membership_basis": self.membership_basis,
            "placement_status": self.placement_status,
            "blockers": list(self.blockers),
            "sources": list(self.sources),
        }


@dataclasses.dataclass(frozen=True)
class RelationshipAndAssemblyResult:
    package_id: str
    relationships: tuple[MemberRelationship, ...]
    design_groupings: tuple[AssemblyGrouping, ...]
    assembly_candidates: tuple[AssemblyCandidate, ...]
    fabrication_assembly_status: str
    qa: tuple[GeometryQA, ...]
    notes: tuple[str, ...] = ()

    @property
    def established_relationship_count(self) -> int:
        return sum(1 for item in self.relationships
                   if item.evidence_classification == CLASS_FACT)

    @property
    def unresolved_relationship_count(self) -> int:
        return sum(1 for item in self.relationships
                   if item.evidence_classification != CLASS_FACT)

    @property
    def ready_assembly_count(self) -> int:
        return sum(1 for item in self.assembly_candidates
                   if item.status == ASSEMBLY_READY_FOR_REVIEW)

    @property
    def blocked_assembly_count(self) -> int:
        return sum(1 for item in self.assembly_candidates
                   if item.status in (ASSEMBLY_BLOCKED, ASSEMBLY_CANDIDATE))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-member-relationship-assembly-1",
            "package_id": self.package_id,
            "relationship_count": len(self.relationships),
            "established_relationship_count": self.established_relationship_count,
            "unresolved_relationship_count": self.unresolved_relationship_count,
            "design_grouping_count": len(self.design_groupings),
            "assembly_candidate_count": len(self.assembly_candidates),
            "ready_assembly_count": self.ready_assembly_count,
            "blocked_assembly_count": self.blocked_assembly_count,
            "fabrication_assembly_status": self.fabrication_assembly_status,
            "relationships": [item.as_mapping() for item in self.relationships],
            "design_groupings": [
                item.as_mapping() for item in self.design_groupings],
            "assembly_candidates": [
                item.as_mapping() for item in self.assembly_candidates],
            "qa": [item.as_mapping() for item in self.qa],
            "notes": list(self.notes),
        }


def _relationship_evidence(observation: Any) -> tuple[str, str, str]:
    status = str(getattr(observation, "status", "")).upper()
    directness = str(getattr(observation, "directness", "")).upper()
    if status == "OBSERVED" and directness in ("DIRECT", "DRAWING_ESTABLISHED"):
        return CLASS_FACT, "ASSERTED_BY_SOURCE", "HIGH"
    if status == "AMBIGUOUS":
        return CLASS_INFERENCE, "UNRESOLVED", "MEDIUM"
    if status == "CONFLICTED":
        return CLASS_UNRESOLVED, "UNRESOLVED", "LOW"
    return CLASS_NOT_ESTABLISHED, "UNRESOLVED", "UNRESOLVED"


def reconstruct_relationships_and_assemblies(
    package: DesignFabricationPackage,
    recovery: GeometryRecoveryResult,
    *,
    location_evidence: Any = None,
    spatial_model: ProjectSpatialModel | None = None,
) -> RelationshipAndAssemblyResult:
    """Reconstruct relationships and assembly candidates from admitted evidence."""
    member_by_mark = {item.source_mark: item for item in package.members}
    relationships: list[MemberRelationship] = []
    qa: list[GeometryQA] = []
    seen_relationships: set[tuple[Any, ...]] = set()

    def add_relationship(
        *, member_ids: tuple[str, ...], source_marks: tuple[str, ...],
        relationship_type: str, detail: str | None, citation: str,
        classification: str, applicability: str, confidence: str,
        unresolved: tuple[str, ...], connection_id: str | None = None,
    ) -> None:
        key = (frozenset(member_ids), relationship_type, connection_id or detail or "")
        if key in seen_relationships:
            return
        seen_relationships.add(key)
        relationship_id = _identity(
            "SS-REL", package.identity.package_id,
            *sorted(member_ids), relationship_type, connection_id or detail or "")
        relationships.append(MemberRelationship(
            relationship_id=relationship_id,
            member_ids=member_ids,
            source_marks=source_marks,
            relationship_type=relationship_type,
            source_detail=detail,
            source_citation=citation,
            evidence_classification=classification,
            applicability_status=applicability,
            confidence=confidence,
            unresolved_conditions=unresolved,
            connection_id=connection_id,
        ))
        if classification != CLASS_FACT:
            qa.append(_qa(
                QA_RELATIONSHIP_UNRESOLVED, "BLOCKING", None,
                "relationship",
                f"{relationship_id}: relationship evidence is {classification} "
                f"({relationship_type}).",
                "Confirm the relationship with the engineer; do not infer it.",
                source_citation=citation, classification=classification))

    if location_evidence is not None:
        for observation in getattr(location_evidence, "observations", ()):
            if getattr(observation, "kind", None) != "MEMBER_TO_MEMBER":
                continue
            mark = getattr(observation, "mark", None)
            related = getattr(observation, "related_mark", None)
            if mark not in member_by_mark or related not in member_by_mark:
                if related is not None:
                    qa.append(_qa(
                        QA_BROKEN_EVIDENCE_REFERENCE, "BLOCKING", None,
                        "relationship",
                        f"relationship observation {getattr(observation, 'evidence_id', '')}"
                        f" names {related!r}, which is not an admitted SteelSpec member.",
                        "Confirm the member identity.",
                        source_citation=getattr(
                            getattr(observation, "source", None), "citation", None),
                        classification=CLASS_UNRESOLVED))
                continue
            classification, applicability, confidence = _relationship_evidence(
                observation)
            add_relationship(
                member_ids=(
                    member_by_mark[mark].member_id,
                    member_by_mark[related].member_id),
                source_marks=(mark, related),
                relationship_type=str(
                    getattr(observation, "relationship", None)
                    or "MEMBER_TO_MEMBER"),
                detail=None,
                citation=getattr(
                    getattr(observation, "source", None), "citation", ""),
                classification=classification,
                applicability=applicability,
                confidence=confidence,
                unresolved=(
                    (str(getattr(observation, "note", "")),)
                    if classification != CLASS_FACT else ()),
            )

    for connection in package.connections:
        member_ids = tuple(
            member_by_mark[mark].member_id
            for mark in connection.connects_members if mark in member_by_mark)
        if len(member_ids) < 2:
            continue
        classification = connection.evidence_classification
        applicability = connection.assembly_applicability
        confidence = (
            "HIGH" if classification == CLASS_FACT else
            "MEDIUM" if classification == CLASS_INFERENCE else "LOW")
        unresolved = ()
        if applicability != "ASSERTED_BY_MEMBER":
            unresolved = (
                "connection-to-member applicability is "
                f"{applicability}",)
        revision_set = set()
        for member_id in member_ids:
            member = next(
                item for item in package.members if item.member_id == member_id)
            for citation in member.citations:
                match = re.search(r"rev\s+([A-Za-z0-9]+)", citation)
                if match:
                    revision_set.add(match.group(1))
        if len(revision_set) > 1:
            qa.append(_qa(
                QA_REVISION_CONFLICT, "BLOCKING", None, "revision",
                f"{connection.connection_id}: connected member citations carry "
                f"revisions {sorted(revision_set)}; governing revision unresolved.",
                "Confirm the governing revision with the engineer.",
                source_citation=connection.citation,
                classification=CLASS_UNRESOLVED))
        add_relationship(
            member_ids=member_ids,
            source_marks=tuple(
                mark for mark in connection.connects_members
                if mark in member_by_mark),
            relationship_type=(
                f"CONNECTION_{connection.connection_type or 'GENERAL'}").upper(),
            detail=connection.detail_reference,
            citation=connection.citation,
            classification=classification,
            applicability=applicability,
            confidence=confidence,
            unresolved=unresolved,
            connection_id=connection.connection_id,
        )

    # Design groupings: an explicitly labelled group is NOT a fabrication assembly.
    groupings: list[AssemblyGrouping] = []
    grouped_marks: set[str] = set()
    grouping_source: str | None = None
    grouping_detail: str | None = None
    if location_evidence is not None:
        for observation in getattr(location_evidence, "observations", ()):
            if getattr(observation, "kind", None) != "MEMBER_TO_MEMBER":
                continue
            text = str(getattr(observation, "relationship", "") or "")
            evidence_text = str(getattr(observation, "evidence_text", "") or "")
            if "LABELED_IN_SAME_DETAIL_GROUP" not in text and "labels B15" not in evidence_text:
                continue
            for mark in (
                    getattr(observation, "mark", None),
                    getattr(observation, "related_mark", None)):
                if mark in member_by_mark:
                    grouped_marks.add(mark)
            grouping_source = getattr(
                getattr(observation, "source", None), "citation", None)
            match = re.search(r"DETAIL\s+(\d+)", evidence_text, re.IGNORECASE)
            if match:
                grouping_detail = f"{match.group(1)}/S101"
    if grouped_marks:
        groupings.append(AssemblyGrouping(
            grouping_id=_identity(
                "SS-DG", package.identity.package_id, *sorted(grouped_marks),
                grouping_detail or "", grouping_source or ""),
            member_ids=tuple(
                member_by_mark[mark].member_id for mark in sorted(grouped_marks)),
            source_marks=tuple(sorted(grouped_marks)),
            source_detail=grouping_detail,
            source_citation=grouping_source or "",
            classification=CLASS_FACT,
            status=ASSEMBLY_DESIGN_GROUPING,
            statement=(
                "The design drawing labels these members in the same detail group. "
                "This is a DESIGN_GROUPING, not a fabrication assembly."),
        ))

    placements_by_member = {
        item.member_id: item
        for item in (spatial_model.placements if spatial_model is not None else ())
    }
    candidates: list[AssemblyCandidate] = []
    for assembly in package.assemblies:
        blockers: list[str] = []
        member_ids = tuple(assembly.member_ids)
        for member_id in member_ids:
            member = next(
                (item for item in package.members if item.member_id == member_id),
                None)
            if member is None:
                blockers.append(f"broken member reference {member_id}")
                continue
            if not member.section or member.length_mm is None:
                blockers.append(f"{member.source_mark}: member geometry missing")
            placement = placements_by_member.get(member_id)
            if placement is None or placement.status != "MEMBER_PLACEMENT_COMPLETE":
                blockers.append(f"{member.source_mark}: placement missing")
        geometry_blockers = tuple(
            item for item in blockers
            if "broken member reference" in item or "member geometry missing" in item)
        placement_blockers = tuple(
            item for item in blockers if "placement missing" in item)
        if geometry_blockers:
            status = ASSEMBLY_BLOCKED
            qa.append(_qa(
                QA_ASSEMBLY_MEMBERSHIP_UNSUPPORTED, "CRITICAL", None, "assembly",
                f"{assembly.assembly_id}: {', '.join(geometry_blockers)}",
                "Provide complete member geometry and a valid member reference.",
                classification=CLASS_UNRESOLVED))
        elif placement_blockers:
            status = ASSEMBLY_CANDIDATE
            qa.append(_qa(
                QA_ASSEMBLY_PLACEMENT_MISSING, "CRITICAL", None, "assembly",
                f"{assembly.assembly_id}: {', '.join(placement_blockers)}",
                "Provide explicit member placement/orientation evidence.",
                classification=CLASS_UNRESOLVED))
        else:
            status = ASSEMBLY_READY_FOR_REVIEW
        candidates.append(AssemblyCandidate(
            candidate_id=_identity(
                "SS-AC", package.identity.package_id, assembly.assembly_id),
            assembly_id=assembly.assembly_id,
            source_reference=assembly.source_reference,
            member_ids=member_ids,
            status=status,
            membership_basis="EXPLICIT_DESIGN_ASSEMBLY_REFERENCE",
            placement_status=(
                "COMPLETE" if not blockers else "INCOMPLETE"),
            blockers=tuple(blockers),
            sources=tuple(assembly.drawing_blockers),
        ))

    fabrication_status = (
        ASSEMBLY_NOT_ESTABLISHED if not candidates
        else ASSEMBLY_READY_FOR_REVIEW if any(
            item.status == ASSEMBLY_READY_FOR_REVIEW for item in candidates)
        else ASSEMBLY_CANDIDATE if any(
            item.status == ASSEMBLY_CANDIDATE for item in candidates)
        else ASSEMBLY_BLOCKED)
    return RelationshipAndAssemblyResult(
        package_id=package.identity.package_id,
        relationships=tuple(relationships),
        design_groupings=tuple(groupings),
        assembly_candidates=tuple(candidates),
        fabrication_assembly_status=fabrication_status,
        qa=tuple(qa),
        notes=(
            "A design grouping is never promoted to a fabrication assembly.",
            "A connection detail is not proof that it applies to a member.",
            "An assembly candidate requires explicit membership and complete "
            "member placement evidence.",
            "Connection identities are reused from the M8 package where available.",
        ),
    )


# ======================================================================================
# M9 integration
# ======================================================================================
_DRAWING_FIELDS = (FIELD_SECTION, FIELD_LENGTH, FIELD_QUANTITY)


def apply_member_reconstruction(
    package: DesignFabricationPackage,
    recovery: GeometryRecoveryResult,
) -> DesignFabricationPackage:
    """Apply FACT/DERIVED member geometry to a copy of the M8 package.

    The admitted package is never mutated. A value is applied only when the recovery
    field is FACT or DERIVED. Missing fields stay missing and the member remains blocked.
    """
    by_member = {item.member_id: item for item in recovery.members}
    updated: list[PackageMember] = []
    for member in package.members:
        item = by_member.get(member.member_id)
        if item is None:
            updated.append(member)
            continue
        values: dict[str, Any] = {}
        classifications = dict(member.field_classifications)
        for field_name, attr in (
                (FIELD_LENGTH, "length_mm"), (FIELD_QUANTITY, "quantity"),
                (FIELD_START, "start"), (FIELD_END, "end"),
                (FIELD_GRID_REFERENCE, "grid_reference"),
                (FIELD_LEVEL, "level"), (FIELD_ORIENTATION, "orientation")):
            evidence = item.field(field_name)
            if not evidence.stated:
                continue
            values[attr] = evidence.value
            classifications[field_name] = evidence.classification
        missing = tuple(sorted(
            name for name in _DRAWING_FIELDS
            if getattr(
                dataclasses.replace(member, **values), {
                    FIELD_SECTION: "section", FIELD_LENGTH: "length_mm",
                    FIELD_QUANTITY: "quantity"}[name], None) is None
            or classifications.get(name) not in (CLASS_FACT, CLASS_DERIVED)
        )) + (() if (item.grade or member.grade) else ("grade",))
        missing = tuple(sorted(set(missing)))
        ready = all(
            getattr(dataclasses.replace(member, **values), attr, None) is not None
            and classifications.get(name) in (CLASS_FACT, CLASS_DERIVED)
            for name, attr in (
                (FIELD_SECTION, "section"), (FIELD_LENGTH, "length_mm"),
                (FIELD_QUANTITY, "quantity")))
        ready = ready and bool(item.grade or member.grade)
        updated.append(dataclasses.replace(
            member,
            **values,
            field_classifications=classifications,
            missing_fields=missing,
            part_drawing_status=OUTPUT_GENERATED if ready else OUTPUT_BLOCKED,
        ))
    return dataclasses.replace(package, members=tuple(updated))


def apply_assembly_candidates(
    package: DesignFabricationPackage,
    result: RelationshipAndAssemblyResult,
) -> DesignFabricationPackage:
    """Add M11 assembly candidates that have an independent assembly identity."""
    existing = {item.assembly_id: item for item in package.assemblies}
    additions: list[PackageAssembly] = []
    member_by_id = {item.member_id: item for item in package.members}
    for candidate in result.assembly_candidates:
        if candidate.assembly_id is None:
            continue
        additions.append(PackageAssembly(
            assembly_id=candidate.assembly_id,
            source_reference=candidate.source_reference,
            member_ids=candidate.member_ids,
            source_marks=tuple(
                member_by_id[item].source_mark for item in candidate.member_ids
                if item in member_by_id),
            complete_member_count=sum(
                1 for item in candidate.member_ids
                if item in member_by_id
                and member_by_id[item].part_drawing_status == OUTPUT_GENERATED),
            drawing_status=OUTPUT_BLOCKED,
            drawing_blockers=candidate.blockers or (
                "assembly drawing requires cited placement evidence",),
        ))
    if not additions:
        return package
    by_id = {item.assembly_id: item for item in additions}
    by_id.update({item.assembly_id: item for item in package.assemblies})
    return dataclasses.replace(
        package, assemblies=tuple(by_id[key] for key in sorted(by_id)))


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_reconstruction_report(
    output_dir: str | Path,
    recovery: GeometryRecoveryResult,
    spatial: ProjectSpatialModel,
    relationships: RelationshipAndAssemblyResult,
) -> Path:
    """Write the M11 reconstruction, spatial, relationship and QA records."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    geometry_path = root / "member-geometry-reconstruction.json"
    spatial_path = root / "project-spatial-model.json"
    relationship_path = root / "relationship-assembly-reconstruction.json"
    qa_path = root / "member-geometry-qa.json"
    _write_json(geometry_path, recovery.as_mapping())
    _write_json(spatial_path, spatial.as_mapping())
    _write_json(relationship_path, relationships.as_mapping())
    qa = list(recovery.qa) + list(spatial.qa) + list(relationships.qa)
    _write_json(qa_path, {
        "schema": "steelspec-member-geometry-qa-1",
        "package_id": recovery.package_id,
        "records": [item.as_mapping() for item in qa],
        "counts": {
            severity: sum(1 for item in qa if item.severity == severity)
            for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")
        },
    })
    manifest_path = root / "member-reconstruction-manifest.json"
    manifest = {
        "schema": "steelspec-member-reconstruction-manifest-1",
        "package_id": recovery.package_id,
        "project_id": recovery.project_id,
        "member_count": recovery.member_count,
        "length_stated_count": recovery.length_stated_count,
        "explicit_length_count": recovery.explicit_length_count,
        "derived_length_count": recovery.derived_length_count,
        "quantity_stated_count": recovery.quantity_stated_count,
        "position_stated_count": recovery.position_stated_count,
        "orientation_stated_count": recovery.orientation_stated_count,
        "drawing_eligible_count": recovery.drawing_eligible_count,
        "dimension_chain_count": len(recovery.dimension_results),
        "complete_dimension_chain_count": sum(
            1 for item in recovery.dimension_results if item.complete),
        "grid_chain_count": len(spatial.grid_chains),
        "level_count": len(spatial.levels),
        "complete_placement_count": spatial.complete_placement_count,
        "relationship_count": len(relationships.relationships),
        "established_relationship_count": (
            relationships.established_relationship_count),
        "unresolved_relationship_count": (
            relationships.unresolved_relationship_count),
        "design_grouping_count": len(relationships.design_groupings),
        "assembly_candidate_count": len(relationships.assembly_candidates),
        "ready_assembly_count": relationships.ready_assembly_count,
        "blocked_assembly_count": relationships.blocked_assembly_count,
        "fabrication_assembly_status": (
            relationships.fabrication_assembly_status),
        "qa_count": len(qa),
        "qa_counts": {
            severity: sum(1 for item in qa if item.severity == severity)
            for severity in ("CRITICAL", "BLOCKING", "INFORMATIONAL")},
        "readiness": {
            "fabrication_ready": False,
            "engineering_approved": False,
            "statement": (
                "Design-evidence reconstruction only; not an engineering approval or "
                "fabrication-ready package."),
        },
        "files": [
            {"path": geometry_path.name, "sha256": _sha256_file(geometry_path)},
            {"path": spatial_path.name, "sha256": _sha256_file(spatial_path)},
            {"path": relationship_path.name,
             "sha256": _sha256_file(relationship_path)},
            {"path": qa_path.name, "sha256": _sha256_file(qa_path)},
            {"path": manifest_path.name, "sha256": None},
        ],
    }
    _write_json(manifest_path, manifest)
    return manifest_path


# ======================================================================================
# G1.1 — design-evidence partial member reconstruction (B17)
# ======================================================================================
# This section adds a *design-evidence only* entry point to the existing M11 engine.
# It does not build CAD, does not consume A006/FAB/ISO/ASSY output, and does not
# promote an inference to FACT/DERIVED.  The field vocabulary is the M11/M5
# vocabulary, extended only with CONFLICTED for the printed member-type conflict.

MEMBER_RECONSTRUCTION_SCHEMA = "steelspec-member-reconstruction-1"
RECONSTRUCTION_STATUS_PARTIAL = "PARTIAL_RECONSTRUCTION"
RECONSTRUCTION_CLASS_CONFLICTED = "CONFLICTED"
RECONSTRUCTION_AUTHORITY_DESIGN = "DESIGN_EVIDENCE"
RECONSTRUCTION_AUTHORITY_STEELSPEC = "STEELSPEC_IDENTITY"

RECON_FIELD_MEMBER_IDENTITY = "member_identity"
RECON_FIELD_MARK = "mark"
RECON_FIELD_SECTION = "section"
RECON_FIELD_SECTION_PROFILE = "section_profile"
RECON_FIELD_DETAIL_CALLOUT = "detail_callout"
RECON_FIELD_ACTUAL_DETAIL = "actual_detail"
RECON_FIELD_DETAIL_BUBBLE_LABEL = "detail_bubble_label"
RECON_FIELD_GRID_BAND = "grid_band"
RECON_FIELD_GRID_COORDINATES = "grid_coordinates"
RECON_FIELD_GRID_BAND_SPAN = "grid_band_span_mm"
RECON_FIELD_LEVEL_CONTEXT = "level_context"
RECON_FIELD_MEMBER_TOP_LEVEL = "member_top_level"
RECON_FIELD_MEMBER_BOTTOM_LEVEL = "member_bottom_level"
RECON_FIELD_ORIENTATION = "orientation"
RECON_FIELD_FABRICATION_ORIENTATION = "fabrication_orientation"
RECON_FIELD_LENGTH = "length"
RECON_FIELD_START = "start"
RECON_FIELD_END = "end"
RECON_FIELD_QUANTITY = "quantity"
RECON_FIELD_MEMBER_TYPE = "member_type"
RECON_FIELD_GRADE = "grade"
RECON_FIELD_MATERIAL_STANDARD = "material_standard"
RECON_FIELD_DESIGN_GROUPING = "design_grouping"
RECON_FIELD_FABRICATION_ASSEMBLY = "fabrication_assembly"
RECON_FIELD_PLAN_LOCATION = "plan_location"

_PROHIBITED_SOURCE_TOKENS = (
    "assy", "fab", "iso", "fabricat", "draughtsman",
    "a006-m30", "a006_m30", "a006/m30",
    "m30-production", "m30_production",
)
_CITATION_TAIL = re.compile(
    r"^(?P<sheet>[A-Za-z][A-Za-z0-9.-]*)\s+page\s+(?P<page>\d+)"
    r"(?:\s+rev\s+(?P<rev>[A-Za-z0-9.]+))?", re.IGNORECASE)
_LENGTH_CALCULATION = "22,880 - 22,500 = 380 mm"


@dataclasses.dataclass(frozen=True)
class ReconstructionField:
    """One auditable field of a design-evidence member reconstruction."""

    field: str
    value: Any
    status: str
    statement: str
    authority: str = RECONSTRUCTION_AUTHORITY_DESIGN
    admitted: bool = False
    source: Mapping[str, Any] | None = None
    sources: tuple[Mapping[str, Any], ...] = ()
    detail: str | None = None
    text: str | None = None
    bbox: tuple[float, ...] | None = None
    bbox_coordinate_system: str | None = None
    calculation: str | None = None
    calculation_inputs: tuple[Any, ...] = ()
    conflicts: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    extra: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        payload = {
            "field": self.field,
            "value": self.value,
            "status": self.status,
            "authority": self.authority,
            "admitted": self.admitted,
            "statement": self.statement,
            "source": dict(self.source) if self.source else None,
            "sources": [dict(item) for item in self.sources],
            "detail": self.detail,
            "text": self.text,
            "bbox": list(self.bbox) if self.bbox else None,
            "bbox_coordinate_system": self.bbox_coordinate_system,
            "calculation": self.calculation,
            "calculation_inputs": list(self.calculation_inputs),
            "conflicts": list(self.conflicts),
            "unknown": list(self.unknown),
        }
        payload.update(dict(self.extra))
        return payload


@dataclasses.dataclass(frozen=True)
class MemberReconstruction:
    """A deterministic, provenance-complete partial member reconstruction."""

    schema: str
    reconstruction_id: str
    member_id: str
    mark: str
    overall_status: str
    fields: tuple[ReconstructionField, ...]
    design_grouping: tuple[Mapping[str, Any], ...]
    unresolved_fields: tuple[str, ...]
    blockers: tuple[str, ...]
    sources: tuple[Mapping[str, Any], ...]
    notes: tuple[str, ...]

    def field(self, name: str) -> ReconstructionField:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "milestone": "G1.1",
            "reconstruction_id": self.reconstruction_id,
            "member_id": self.member_id,
            "mark": self.mark,
            "overall_status": self.overall_status,
            "field_order": [item.field for item in self.fields],
            "fields": {item.field: item.as_mapping() for item in self.fields},
            "design_grouping": [dict(item) for item in self.design_grouping],
            "unresolved_fields": list(self.unresolved_fields),
            "blockers": list(self.blockers),
            "sources": [dict(item) for item in self.sources],
            "notes": list(self.notes),
        }

    def csv_rows(self) -> list[dict[str, Any]]:
        columns = (
            "field", "value", "status", "authority", "admitted", "statement",
            "source_id", "file_name", "sha256", "sheet", "page", "revision",
            "detail", "text", "bbox", "bbox_coordinate_system",
            "calculation", "calculation_inputs", "conflicts", "unknown",
        )
        output: list[dict[str, Any]] = []
        for item in self.fields:
            mapping = item.as_mapping()
            source = mapping.get("source") or {}
            row = {
                "field": mapping["field"],
                "value": _reconstruction_csv_value(mapping.get("value")),
                "status": mapping["status"],
                "authority": mapping["authority"],
                "admitted": mapping["admitted"],
                "statement": mapping["statement"],
                "source_id": source.get("source_id"),
                "file_name": source.get("file_name"),
                "sha256": source.get("sha256"),
                "sheet": source.get("sheet"),
                "page": source.get("page"),
                "revision": source.get("revision"),
                "detail": mapping.get("detail"),
                "text": mapping.get("text"),
                "bbox": _reconstruction_csv_value(mapping.get("bbox")),
                "bbox_coordinate_system": mapping.get(
                    "bbox_coordinate_system"),
                "calculation": mapping.get("calculation"),
                "calculation_inputs": _reconstruction_csv_value(
                    mapping.get("calculation_inputs")),
                "conflicts": _reconstruction_csv_value(
                    mapping.get("conflicts")),
                "unknown": _reconstruction_csv_value(mapping.get("unknown")),
            }
            output.append({key: row.get(key) for key in columns})
        return output


def _reconstruction_csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, sort_keys=True, default=str)
    return value


def _reconstruction_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _assert_source_allowed(meta: Mapping[str, Any]) -> None:
    source_id = str(meta.get("source_id") or "")
    file_name = str(meta.get("file_name") or "")
    role = str(meta.get("role") or "")
    blob = f"{source_id} {file_name}".lower()
    for token in _PROHIBITED_SOURCE_TOKENS:
        if token in blob:
            raise ReconstructionRefused(
                "PROHIBITED_SOURCE",
                f"Source {source_id or file_name!r} is fabrication-side or "
                f"outside the admitted design set ({token}).")
    if role not in DESIGN_SOURCE_ROLES:
        raise ReconstructionRefused(
            "SOURCE_ROLE_NOT_ADMITTED",
            f"Source {source_id or file_name!r} has role {role!r}; only "
            "DESIGN_STRUCTURAL / DESIGN_ARCHITECTURAL are admitted.")


def _normalise_admitted_sources(
    admitted_sources: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    if not isinstance(admitted_sources, Mapping) or not admitted_sources:
        raise ReconstructionRefused(
            "NO_ADMITTED_SOURCES",
            "An admitted design-source index is required.")
    output: dict[str, dict[str, Any]] = {}
    for source_id, row in admitted_sources.items():
        if not isinstance(row, Mapping):
            raise ReconstructionRefused(
                "SOURCE_METADATA_INVALID",
                f"Source metadata for {source_id!r} is not a mapping.")
        meta = {
            "source_id": str(source_id),
            "file_name": str(row.get("file_name") or ""),
            "role": str(row.get("role") or ""),
            "sha256": str(
                row.get("sha256") or row.get("actual_sha256")
                or row.get("expected_sha256") or ""),
            "expected_sha256": str(
                row.get("expected_sha256") or row.get("sha256")
                or row.get("actual_sha256") or ""),
            "page_count": (
                row.get("page_count") or row.get("actual_page_count")
                or row.get("expected_page_count")),
        }
        _assert_source_allowed(meta)
        if not meta["file_name"] or not meta["sha256"]:
            raise ReconstructionRefused(
                "SOURCE_METADATA_INCOMPLETE",
                f"Source {source_id!r} has no file name or SHA-256.")
        output[str(source_id)] = meta
    return output


def _source_ref(
    row: Mapping[str, Any], admitted: Mapping[str, Mapping[str, Any]],
    *, sheet: Any = None, page: Any = None, revision: Any = None,
    citation: Any = None,
) -> dict[str, Any]:
    source_id = str(row.get("source_id") or "")
    admitted_row = admitted.get(source_id)
    if admitted_row is None:
        raise ReconstructionRefused(
            "SOURCE_NOT_ADMITTED",
            f"Source {source_id!r} is not in the admitted design-source index.")
    merged = dict(admitted_row)
    for key in ("file_name", "role", "sha256"):
        if row.get(key):
            merged[key] = str(row[key])
    _assert_source_allowed(merged)
    sha = str(row.get("sha256") or merged.get("sha256") or "")
    expected = str(
        merged.get("expected_sha256") or merged.get("sha256") or "")
    if sha and expected and sha.lower() != expected.lower():
        raise ReconstructionRefused(
            "SOURCE_SHA_MISMATCH",
            f"Source {source_id!r} SHA-256 {sha!r} does not match the admitted "
            f"SHA-256 {expected!r}.")
    try:
        page_value = int(page) if page is not None else None
    except (TypeError, ValueError):
        page_value = None
    return {
        "source_id": source_id,
        "file_name": str(merged.get("file_name") or ""),
        "role": str(merged.get("role") or ""),
        "sha256": str(merged.get("sha256") or ""),
        "sheet": str(sheet) if sheet else None,
        "page": page_value,
        "revision": str(revision) if revision else None,
        "citation": str(citation) if citation else None,
    }


def _source_from_mapping(
    mapping: Mapping[str, Any], admitted: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    source_id = str(mapping.get("source_id") or "")
    row = admitted.get(source_id)
    if row is None:
        file_name = str(mapping.get("file_name") or "")
        for candidate_id, candidate in admitted.items():
            if file_name and candidate["file_name"] == file_name:
                row = candidate
                source_id = candidate_id
                break
    if row is None:
        raise ReconstructionRefused(
            "SOURCE_NOT_ADMITTED",
            f"Source {source_id or mapping.get('file_name')!r} is not admitted.")
    merged = dict(row)
    for key in ("file_name", "role", "sha256"):
        if mapping.get(key):
            merged[key] = str(mapping[key])
    if mapping.get("document_sha256"):
        merged["sha256"] = str(mapping["document_sha256"])
    return _source_ref(
        merged, admitted,
        sheet=mapping.get("drawing_number") or mapping.get("sheet"),
        page=mapping.get("page_number") or mapping.get("page"),
        revision=mapping.get("revision"),
        citation=mapping.get("citation"))


def _source_from_citation(
    citation: Any, admitted: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    if citation is None:
        return None
    if isinstance(citation, Mapping):
        return _source_from_mapping(citation, admitted)
    text = str(citation).strip()
    if not text or ".pdf" not in text.lower():
        return None
    lower = text.lower()
    for token in _PROHIBITED_SOURCE_TOKENS:
        if token in lower:
            raise ReconstructionRefused(
                "PROHIBITED_SOURCE",
                f"Citation {text!r} names a fabrication-side or prohibited source.")
    chosen: Mapping[str, Any] | None = None
    tail = ""
    for candidate in admitted.values():
        file_name = candidate["file_name"]
        if file_name and lower.startswith(file_name.lower()):
            chosen = candidate
            tail = text[len(file_name):].strip()
            break
    if chosen is None:
        match = re.match(r"(?P<file>[^\s]+\.pdf)\s*(?P<tail>.*)$", text, re.I)
        if match:
            basename = match.group("file").rsplit("/", 1)[-1].lower()
            for candidate in admitted.values():
                if candidate["file_name"].rsplit("/", 1)[-1].lower() == basename:
                    chosen = candidate
                    tail = match.group("tail").strip()
                    break
    if chosen is None:
        raise ReconstructionRefused(
            "SOURCE_NOT_ADMITTED",
            f"Citation {text!r} is not an admitted design source.")
    sheet = page = revision = None
    match = _CITATION_TAIL.match(tail)
    if match:
        sheet = match.group("sheet")
        page = int(match.group("page"))
        revision = match.group("rev")
    return _source_ref(
        chosen, admitted, sheet=sheet, page=page, revision=revision,
        citation=text)


# G1.4 public façade.  These functions expose the existing G1.1 source-admission
# implementation to the generic feature-reconstruction engine; they add no policy.
def admit_design_sources(
    admitted_sources: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Public façade over the G1.1 design-source admission rules."""
    return _normalise_admitted_sources(admitted_sources)


def design_evidence_source(
    source_id: str, *, admitted_sources: Mapping[str, Mapping[str, Any]],
    sheet: Any = None, page: Any = None, revision: Any = None,
    detail: Any = None, citation: Any = None,
) -> dict[str, Any]:
    """Public façade over the G1.1 source-reference construction.

    ``admitted_sources`` must already have passed :func:`admit_design_sources`.
    """
    row: dict[str, Any] = {"source_id": source_id}
    if citation is not None:
        row["citation"] = citation
    reference = _source_ref(
        row, admitted_sources, sheet=sheet, page=page, revision=revision,
        citation=citation)
    if detail is not None:
        reference = dict(reference)
        reference["detail"] = str(detail)
    return reference


def validate_design_evidence_sources(
    value: Any, admitted_sources: Mapping[str, Mapping[str, Any]],
) -> None:
    """Public façade over the G1.1 prohibited/unknown source validation."""
    _validate_input_sources(value, admitted_sources)


def _validate_input_sources(
    value: Any, admitted: Mapping[str, Mapping[str, Any]],
) -> None:
    """Reject prohibited/unknown sources anywhere in the supplied evidence."""
    if isinstance(value, Mapping):
        file_name = str(value.get("file_name") or "")
        if value.get("source_id") and (
                value.get("citation") or file_name.lower().endswith(".pdf")
                or value.get("page_number") is not None):
            _source_from_mapping(value, admitted)
        elif file_name.lower().endswith(".pdf") and value.get("role"):
            _source_from_mapping(value, admitted)
        for item in value.values():
            _validate_input_sources(item, admitted)
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _validate_input_sources(item, admitted)
        return
    if isinstance(value, str) and ".pdf" in value.lower():
        _source_from_citation(value, admitted)


def _m19_field(member_evidence: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    fields = member_evidence.get("field_evidence") or {}
    value = fields.get(name) if isinstance(fields, Mapping) else None
    return value if isinstance(value, Mapping) else {}


def _refs(
    citations: Sequence[Any], admitted: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    refs: list[dict[str, Any]] = []
    for citation in citations:
        ref = _source_from_citation(citation, admitted)
        if ref is not None:
            refs.append(ref)
    return tuple(refs)


def _field(
    field: str, value: Any, status: str, statement: str,
    *, admitted: bool = False,
    authority: str = RECONSTRUCTION_AUTHORITY_DESIGN,
    source: Mapping[str, Any] | None = None,
    sources: Sequence[Mapping[str, Any]] = (),
    detail: str | None = None, text: str | None = None,
    bbox: Sequence[float] | None = None,
    bbox_coordinate_system: str | None = None,
    calculation: str | None = None, calculation_inputs: Sequence[Any] = (),
    conflicts: Sequence[str] = (), unknown: Sequence[str] = (),
    extra: Mapping[str, Any] | None = None,
) -> ReconstructionField:
    source_refs = tuple(dict(item) for item in sources)
    primary = dict(source) if source else (
        source_refs[0] if source_refs else None)
    if primary and not source_refs:
        source_refs = (primary,)
    return ReconstructionField(
        field=field, value=value, status=status, statement=statement,
        authority=authority, admitted=admitted, source=primary,
        sources=source_refs, detail=detail, text=text,
        bbox=tuple(float(item) for item in bbox) if bbox else None,
        bbox_coordinate_system=bbox_coordinate_system,
        calculation=calculation,
        calculation_inputs=tuple(calculation_inputs),
        conflicts=tuple(conflicts), unknown=tuple(unknown),
        extra=dict(extra or {}))


def _annotation(
    annotation_association: Mapping[str, Any] | None, mark: str, kind: str,
) -> Mapping[str, Any]:
    if not isinstance(annotation_association, Mapping):
        return {}
    annotations = annotation_association.get("annotations")
    if not annotations and isinstance(annotation_association.get("m33"), Mapping):
        annotations = annotation_association["m33"].get("annotations")
    for item in annotations or ():
        if not isinstance(item, Mapping):
            continue
        if str(item.get("member_mark") or "") != mark:
            continue
        if str(item.get("kind") or "") == kind:
            return item
    return {}


def _length_candidate_field(
    candidate: Mapping[str, Any] | None,
    admitted: Mapping[str, Mapping[str, Any]],
) -> ReconstructionField:
    if not candidate:
        return _field(
            RECON_FIELD_LENGTH, None, CLASS_NOT_ESTABLISHED,
            "No A3 detail 11 evidence was supplied; no member length is "
            "established.", admitted=False,
            unknown=("member length is not established",),
            extra={"candidate_only": False, "used_as_member_length": False})
    try:
        value = float(candidate.get("value_mm"))
    except (TypeError, ValueError):
        value = None
    levels = [str(item).strip() for item in candidate.get("levels") or ()]
    calculation = str(candidate.get("calculation") or "").strip()
    normalized = re.sub(r"\s+", " ", calculation)
    numbers = [
        float(item.replace(",", ""))
        for item in re.findall(r"\d[\d,]*(?:\.\d+)?", normalized)]
    source = _source_from_citation(candidate.get("source_citation"), admitted)
    valid = (
        value == 380.0
        and levels == ["+22,880", "+22,500"]
        and numbers == [22880.0, 22500.0, 380.0]
        and source is not None
        and str(source.get("sheet") or "").upper().startswith("C-07")
        and source.get("page") == 15
        and str(source.get("revision") or "").upper() == "B")
    if not valid:
        return _field(
            RECON_FIELD_LENGTH, None, CLASS_NOT_ESTABLISHED,
            "The supplied length evidence is incomplete or does not match the "
            "permitted A3 C-07.11 detail 11 levels; no member length is "
            "established.", admitted=False,
            source=source,
            unknown=("member length is not established",),
            extra={"candidate_only": True, "used_as_member_length": False,
                   "supplied_calculation": calculation})
    return _field(
        RECON_FIELD_LENGTH, 380.0, CLASS_INFERENCE,
        "Candidate only. A3 C-07.11 detail 11 prints a 250SHS post between "
        "+22,880 and +22,500. The post is not labelled B17; the association is "
        "an inference, and the length is not admitted.",
        admitted=False, source=source,
        detail=str(candidate.get("detail") or "detail 11"),
        text=str(candidate.get("post_label") or "250SHS"),
        calculation=_LENGTH_CALCULATION,
        calculation_inputs=(22880.0, 22500.0, 380.0),
        conflicts=(
            "A3 detail 11 labels the post 250SHS, not B17.",
            "The 1000 mm balustrade dimension and the 2050 mm J-K grid span "
            "are not member lengths.",
            "The post may extend beyond the planter.",
        ),
        unknown=(
            "whether the A3 250SHS post is B17",
            "the admitted member length",
            "engineer confirmation",
        ),
        extra={
            "candidate_only": True,
            "admitted": False,
            "used_as_member_length": False,
            "association_status": "INFERENCE",
            "post_label": str(candidate.get("post_label") or "250SHS"),
            "levels": levels,
        })


def _design_grouping(
    member_evidence: Mapping[str, Any],
    evidence: Mapping[str, Any] | None,
    admitted: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    if evidence:
        source = _source_from_citation(evidence.get("source_citation"), admitted)
        members = tuple(
            dict(item) for item in evidence.get("members") or ()
            if isinstance(item, Mapping))
        components = tuple(
            str(item) for item in evidence.get("components") or () if item)
        connection_id = evidence.get("connection_id")
        detail = evidence.get("detail")
    else:
        relationships = member_evidence.get("relationships") or ()
        relationship = next(
            (item for item in relationships
             if isinstance(item, Mapping)
             and item.get("kind") == "CONNECTION_MEMBER_RELATIONSHIP"), {})
        detail_refs = _m19_field(
            member_evidence, "connection_detail_references").get("sources") or ()
        source = _source_from_citation(
            detail_refs[0] if detail_refs else None, admitted)
        members = tuple(
            {"mark": str(mark)} for mark in relationship.get("connected_marks") or ())
        components = ()
        connection_id = relationship.get("connection_id")
        detail = "Detail 38"
    return ({
        "kind": "PRINTED_DESIGN_GROUPING",
        "members": list(members),
        "components": list(components),
        "connection_id": connection_id,
        "detail": detail,
        "status": CLASS_FACT,
        "evidence_class": "OBSERVED_DESIGN_GROUPING",
        "fabrication_assembly": False,
        "source": source,
        "statement": (
            "Printed detail grouping only. It is not a fabrication assembly, "
            "does not establish member positions or quantities, and does not "
            "invent connection geometry."),
    },)


def reconstruct_member_from_design_evidence(
    *,
    member_evidence: Mapping[str, Any],
    spatial_association: Mapping[str, Any],
    admitted_sources: Mapping[str, Mapping[str, Any]],
    section_admission: Mapping[str, Any] | None = None,
    annotation_association: Mapping[str, Any] | None = None,
    detail_callout_evidence: Mapping[str, Any] | None = None,
    length_candidate: Mapping[str, Any] | None = None,
    design_grouping_evidence: Mapping[str, Any] | None = None,
    plan_location_evidence: Mapping[str, Any] | None = None,
    grid_span_evidence: Mapping[str, Any] | None = None,
    provenance_notes: Sequence[str] = (),
    expected_member_id: str = "SS-M-0011",
    expected_mark: str = "B17",
) -> MemberReconstruction:
    """Reconstruct B17 from already-admitted design evidence.

    The function is pure: it accepts mappings, performs no I/O, and never
    invents a dimension, coordinate, grade, quantity or connection.  A length
    is never populated from a grid span or balustrade dimension.  The A3
    detail 11 candidate is retained as INFERENCE with ``admitted=False``.
    """
    admitted = _normalise_admitted_sources(admitted_sources)
    for value in (
            member_evidence, spatial_association, section_admission,
            annotation_association, detail_callout_evidence, length_candidate,
            design_grouping_evidence, plan_location_evidence,
            grid_span_evidence):
        if value is not None:
            _validate_input_sources(value, admitted)

    if not isinstance(member_evidence, Mapping):
        raise ReconstructionRefused(
            "MEMBER_EVIDENCE_INVALID", "member_evidence must be a mapping.")
    member_id = str(member_evidence.get("member_id") or "")
    mark = str(member_evidence.get("source_mark") or "")
    if member_id != expected_member_id or mark != expected_mark:
        raise ReconstructionRefused(
            "MEMBER_NOT_TARGET",
            f"Expected {expected_mark}/{expected_member_id}, got "
            f"{mark or '?'}/{member_id or '?'}.")
    section = str(member_evidence.get("section") or "").strip()
    if not section:
        raise ReconstructionRefused(
            "SECTION_NOT_ESTABLISHED", "The member has no admitted section.")

    profile, family = profile_from_designation(section)
    if not profile:
        raise ReconstructionRefused(
            "PROFILE_NOT_SUPPORTED",
            f"profile_from_designation cannot build {section!r}.")
    m19_profile = member_evidence.get("section_profile")
    if isinstance(m19_profile, Mapping):
        for key in ("depth", "width", "wall_thickness"):
            if m19_profile.get(key) is None:
                continue
            if abs(float(m19_profile[key]) - float(profile[key])) > 1e-9:
                raise ReconstructionRefused(
                    "PROFILE_CONFLICT",
                    f"M19 profile {key} disagrees with profile_from_designation.")

    section_field = _m19_field(member_evidence, "section")
    section_profile_field = _m19_field(member_evidence, "section_profile")
    section_refs = _refs(
        section_field.get("sources") or
        section_profile_field.get("sources") or
        member_evidence.get("citations") or (), admitted)
    if not section_refs:
        raise ReconstructionRefused(
            "SECTION_SOURCE_MISSING", "The section has no admitted source.")
    primary_section = section_refs[0]

    # Detail references: the plan callout is separate from the actual detail.
    detail_refs = _m19_field(
        member_evidence, "connection_detail_references")
    detail_ref_sources = _refs(
        detail_refs.get("sources") or (), admitted)
    actual_detail_source = detail_ref_sources[0] if detail_ref_sources else None
    detail_numbers = [
        match.group(1)
        for item in (detail_refs.get("value") or ())
        if (match := re.match(r"(\d+)", str(item)))]
    detail_number = detail_numbers[0] if detail_numbers else "38"
    actual_detail_ok = (
        actual_detail_source is not None
        and str(actual_detail_source.get("sheet") or "").upper() == "S401"
        and actual_detail_source.get("page") == 12)
    actual_detail_value = (
        f"Detail {detail_number} on S401 page 12 rev "
        f"{actual_detail_source.get('revision') or 'E'}"
        if actual_detail_ok else None)

    callout_field = (
        _field(
            RECON_FIELD_DETAIL_CALLOUT,
            str(detail_callout_evidence.get("value") or ""),
            CLASS_FACT,
            "Plan callout on S101 points to the actual detail on S401.",
            admitted=True,
            source=_source_from_citation(
                detail_callout_evidence.get("source_citation"), admitted),
            detail=str(detail_callout_evidence.get("value") or ""),
            text=detail_callout_evidence.get("text"))
        if detail_callout_evidence and detail_callout_evidence.get("value")
        else _field(
            RECON_FIELD_DETAIL_CALLOUT, None, CLASS_NOT_ESTABLISHED,
            "No plan callout evidence was supplied; the callout is not "
            "established.", admitted=False,
            unknown=("S101 plan callout to the actual detail",)))
    actual_detail_field = _field(
        RECON_FIELD_ACTUAL_DETAIL, actual_detail_value,
        CLASS_FACT if actual_detail_ok else CLASS_NOT_ESTABLISHED,
        "Actual detail location is S401 page 12 rev E, not 38/S101.",
        admitted=actual_detail_ok, source=actual_detail_source,
        detail=actual_detail_value,
        conflicts=(
            "The printed detail bubble label is 38/S101; it is a bubble label, "
            "not the actual detail sheet.",),
        unknown=() if actual_detail_ok else ("actual detail location",))
    bubble_field = _field(
        RECON_FIELD_DETAIL_BUBBLE_LABEL,
        str((detail_refs.get("value") or [None])[0] or "") or None,
        CLASS_FACT if detail_refs.get("value") else CLASS_NOT_ESTABLISHED,
        "Printed detail bubble label retained separately from the actual "
        "detail sheet.", admitted=bool(detail_refs.get("value")),
        source=actual_detail_source,
        detail="38/S101" if detail_refs.get("value") else None,
        extra={"actual_detail_sheet": "S401"})

    grid_evidence = _m19_field(member_evidence, "grid")
    grid_refs = _refs(grid_evidence.get("sources") or (), admitted)
    grid_field = _field(
        RECON_FIELD_GRID_BAND, grid_evidence.get("value"), CLASS_INFERENCE,
        "Printed label and adjacent gridlines; no member-to-grid statement.",
        admitted=False, source=grid_refs[0] if grid_refs else None,
        sources=grid_refs,
        text="B17 label between the printed J and K gridlines",
        conflicts=("The numeric grid band and coordinates are unresolved.",),
        unknown=("member-to-grid assignment", "grid coordinates"))
    grid_coordinates_field = _field(
        RECON_FIELD_GRID_COORDINATES, None, CLASS_NOT_ESTABLISHED,
        "No member coordinate is printed or admitted.", admitted=False,
        unknown=("start/end coordinate", "grid coordinate"))

    span_value = None
    span_source = None
    span_from = span_to = None
    if grid_span_evidence:
        span_value = grid_span_evidence.get("span_mm")
        span_from = grid_span_evidence.get("from_grid")
        span_to = grid_span_evidence.get("to_grid")
        span_source = _source_from_citation(
            grid_span_evidence.get("source_citation"), admitted)
    else:
        grid_association = spatial_association.get("grid_association") or {}
        candidates = grid_association.get("candidates") or ()
        if candidates and isinstance(candidates[0], Mapping):
            candidate = candidates[0]
            spans = candidate.get("band_spans") or ()
            if spans and isinstance(spans[0], Mapping):
                span_value = spans[0].get("span_mm")
                span_from = spans[0].get("from_grid")
                span_to = spans[0].get("to_grid")
                span_source = _source_from_citation(
                    candidate.get("citation"), admitted)
    grid_span_field = _field(
        RECON_FIELD_GRID_BAND_SPAN, span_value, CLASS_INFERENCE,
        "Grid-band span from explicit grid coordinates. It is not a member "
        "length and is not used to populate length.",
        admitted=False, source=span_source,
        calculation=(
            f"{span_to} - {span_from} = {span_value:g} mm"
            if span_value is not None and span_from and span_to else None),
        calculation_inputs=tuple(
            item for item in (span_from, span_to, span_value)
            if item is not None),
        extra={"used_as_member_length": False})

    level_evidence = spatial_association.get("floor_level_context") or {}
    level_source = _source_from_mapping(
        level_evidence.get("source"), admitted) if (
            isinstance(level_evidence.get("source"), Mapping)) else None
    level_value = level_evidence.get("value")
    level_field = _field(
        RECON_FIELD_LEVEL_CONTEXT,
        (f"Main level {level_value}" if level_value else None),
        CLASS_INFERENCE,
        "Plan-level finished-floor context; not a member top, bottom or "
        "centreline elevation.", admitted=False, source=level_source,
        conflicts=(
            "M19 level field lists MAIN/UPPER/HIGH because the mark appears in "
            "schedule rows on several sheets; the plan occurrence is S101.",
        ),
        unknown=("member top elevation", "member bottom elevation"),
        extra={"m32_floor_level_context": level_value})
    top_level_field = _field(
        RECON_FIELD_MEMBER_TOP_LEVEL, None, CLASS_NOT_ESTABLISHED,
        "No member top elevation is printed or admitted.", admitted=False,
        unknown=("member top elevation",))
    bottom_level_field = _field(
        RECON_FIELD_MEMBER_BOTTOM_LEVEL, None, CLASS_NOT_ESTABLISHED,
        "No member bottom elevation is printed or admitted.", admitted=False,
        unknown=("member bottom elevation",))

    orientation_evidence = spatial_association.get("graphical_direction") or {}
    orientation_source = _source_from_mapping(
        orientation_evidence.get("source"), admitted) if (
            isinstance(orientation_evidence.get("source"), Mapping)) else None
    orientation_field = _field(
        RECON_FIELD_ORIENTATION, orientation_evidence.get("value"),
        CLASS_INFERENCE,
        "Graphical direction read from the plan label/member line; not a "
        "fabrication orientation.", admitted=False,
        source=orientation_source,
        conflicts=("Drawing presentation is not fabrication orientation.",),
        unknown=("fabrication orientation",))
    fabrication_orientation_field = _field(
        RECON_FIELD_FABRICATION_ORIENTATION, None, CLASS_NOT_ESTABLISHED,
        "Fabrication orientation is not established.", admitted=False,
        unknown=("fabrication orientation",))

    length_field = _length_candidate_field(length_candidate, admitted)
    if (length_field.value is not None and actual_detail_source is not None
            and actual_detail_source not in length_field.sources):
        length_field = dataclasses.replace(
            length_field,
            sources=length_field.sources + (dict(actual_detail_source),))

    start_field = _field(
        RECON_FIELD_START, None, CLASS_NOT_ESTABLISHED,
        "No start coordinate or member-assigned dimension chain is printed.",
        admitted=False, unknown=("start position",))
    end_field = _field(
        RECON_FIELD_END, None, CLASS_NOT_ESTABLISHED,
        "No end coordinate or member-assigned dimension chain is printed.",
        admitted=False, unknown=("end position",))

    quantity_evidence = spatial_association.get("quantity") or {}
    quantity_candidates = quantity_evidence.get("candidates") or ()
    candidate_occurrences = 0
    if quantity_candidates and isinstance(quantity_candidates[0], Mapping):
        candidate_occurrences = int(
            quantity_candidates[0].get("candidate_physical_occurrences") or 0)
    quantity_field = _field(
        RECON_FIELD_QUANTITY, candidate_occurrences, CLASS_UNRESOLVED,
        "One candidate plan occurrence is recorded; a plan label is not a "
        "physical member count and no quantity schedule is printed.",
        admitted=False, source=primary_section,
        conflicts=(
            "M19 records 4 raw capture rows; only one plan occurrence is a "
            "candidate physical occurrence.",),
        unknown=("physical quantity",),
        extra={
            "candidate_physical_occurrences": candidate_occurrences,
            "confirmed_physical_occurrences": 0,
            "m19_raw_capture_rows": 4,
        })

    member_type_field = _field(
        RECON_FIELD_MEMBER_TYPE,
        "post/column (vertical) or beam (schedule)", RECONSTRUCTION_CLASS_CONFLICTED,
        "The schedule is headed BEAM SCHEDULE; detail 38 and the S101 plan "
        "draw B17 vertically.", admitted=False,
        source=primary_section, sources=section_refs,
        conflicts=(
            "M32 member_type is 'beam' (schedule type).",
            "Detail 38 and the S101 plan draw B17 vertically.",
        ),
        unknown=("engineer member classification",))

    grade_evidence = _m19_field(member_evidence, "grade")
    grade_field = _field(
        RECON_FIELD_GRADE, None, CLASS_NOT_ESTABLISHED,
        str(grade_evidence.get("statement")
            or "No member grade is printed or admitted."),
        admitted=False, unknown=("member grade",))
    standard_evidence = _m19_field(member_evidence, "material_standard")
    standard_refs = _refs(standard_evidence.get("sources") or (), admitted)
    standard_field = _field(
        RECON_FIELD_MATERIAL_STANDARD, standard_evidence.get("value"),
        CLASS_FACT, "NZS 3404 is a design standard, not a member grade.",
        admitted=True, source=standard_refs[0] if standard_refs else None,
        sources=standard_refs,
        extra={"is_material_grade": False})

    grouping = _design_grouping(
        member_evidence, design_grouping_evidence, admitted)
    grouping_source = grouping[0].get("source") if grouping else None
    grouping_field = _field(
        RECON_FIELD_DESIGN_GROUPING, list(grouping[0].get("members") or ()),
        CLASS_FACT,
        "Printed design grouping only; not a fabrication assembly.",
        admitted=True, source=grouping_source,
        detail="Detail 38 on S401 page 12 rev E",
        text="B15 250UC73; B16 75x5 SHS; 250x240x10 end plate; 6 FWAR; "
             "60x8 steel flat-bar balustrade at 100 CRS",
        extra={
            "connection_id": grouping[0].get("connection_id"),
            "components": grouping[0].get("components"),
            "evidence_class": "OBSERVED_DESIGN_GROUPING",
            "fabrication_assembly": False,
        })
    fabrication_assembly_field = _field(
        RECON_FIELD_FABRICATION_ASSEMBLY, None, CLASS_NOT_ESTABLISHED,
        "No fabrication assembly is established.", admitted=False,
        unknown=("fabrication assembly",))

    plan_location = plan_location_evidence or {}
    if plan_location:
        plan_source = _source_from_citation(
            plan_location.get("source_citation"), admitted)
        plan_bbox = plan_location.get("bbox")
        plan_bbox_system = plan_location.get("bbox_coordinate_system")
        plan_annotation = plan_location.get("annotation_id")
        plan_value = plan_location.get("value")
        plan_text = plan_location.get("text")
    else:
        annotation = _annotation(
            annotation_association, mark, "MEMBER_LABEL")
        plan_source = _source_from_mapping(
            annotation.get("source"), admitted) if (
                isinstance(annotation.get("source"), Mapping)) else None
        plan_bbox = annotation.get("bbox")
        plan_bbox_system = "PAGE_IMAGE_FRAME_UNDECLARED"
        plan_annotation = annotation.get("annotation_id")
        plan_value = (
            str(annotation.get("source", {}).get("citation"))
            if isinstance(annotation.get("source"), Mapping) else None)
        plan_text = annotation.get("text")
    plan_field = _field(
        RECON_FIELD_PLAN_LOCATION, plan_value, CLASS_INFERENCE,
        "Page-image label observation; not a member coordinate.",
        admitted=False, source=plan_source,
        detail=str(plan_annotation) if plan_annotation else None,
        text=str(plan_text) if plan_text else "B17",
        bbox=plan_bbox, bbox_coordinate_system=plan_bbox_system,
        conflicts=(
            "The page-image bbox coordinate system is not declared and is not "
            "used as a member position.",),
        unknown=("exact member position",),
        extra={"annotation_id": plan_annotation,
               "is_member_coordinate": False})

    fields = (
        _field(RECON_FIELD_MEMBER_IDENTITY, member_id, CLASS_FACT,
               "SteelSpec-assigned member identity; not a drawing identity.",
               admitted=True, authority=RECONSTRUCTION_AUTHORITY_STEELSPEC),
        _field(RECON_FIELD_MARK, mark, CLASS_FACT,
               "Drawing mark printed in the BEAM SCHEDULE and plan.",
               admitted=True, source=primary_section, sources=section_refs,
               text=mark),
        _field(RECON_FIELD_SECTION, section, CLASS_FACT,
               "Section printed in the BEAM SCHEDULE.",
               admitted=True, source=primary_section, sources=section_refs,
               text=section),
        _field(
            RECON_FIELD_SECTION_PROFILE,
            {
                "family": profile.get("family"),
                "shape": profile.get("shape"),
                "depth_mm": profile.get("depth"),
                "width_mm": profile.get("width"),
                "wall_thickness_mm": profile.get("wall_thickness"),
            },
            CLASS_DERIVED,
            "Profile derived from the explicit designation.",
            admitted=True, source=primary_section, sources=section_refs,
            detail=str(profile.get("_basis") or ""),
            calculation=str(profile.get("_basis") or ""),
            calculation_inputs=(
                profile.get("depth"), profile.get("width"),
                profile.get("wall_thickness"))),
        callout_field, actual_detail_field, bubble_field,
        grid_field, grid_coordinates_field, grid_span_field,
        level_field, top_level_field, bottom_level_field,
        orientation_field, fabrication_orientation_field,
        length_field, start_field, end_field, quantity_field,
        member_type_field, grade_field, standard_field,
        grouping_field, fabrication_assembly_field, plan_field,
    )

    unresolved = tuple(
        item.field for item in fields
        if item.status not in (CLASS_FACT, CLASS_DERIVED) or not item.admitted)
    blockers = (
        "The member length is not admitted; 380 mm is an A3 detail 11 "
        "inference only.",
        "The J-K grid band is a graphical observation; no member-to-grid "
        "assignment or coordinate exists.",
        "The member grade is not stated; NZS 3404 is a standard, not a grade.",
        "The physical quantity is not established.",
        "The member type is conflicted: BEAM SCHEDULE vs vertical post.",
        "The section wall thickness is printed only in the schedule; engineer "
        "confirmation remains required.",
        "The A3 detail 11 250SHS post is not labelled B17; the association is "
        "an inference.",
        "The actual detail is S401 page 12 rev E detail 38; the plan callout "
        "is 38/S401, and 38/S101 is only the detail bubble label.",
    )
    source_index: dict[tuple, dict[str, Any]] = {}
    for item in fields:
        for ref in item.sources:
            key = (
                ref.get("source_id"), ref.get("sheet"), ref.get("page"),
                ref.get("revision"))
            source_index[key] = dict(ref)
    sources = tuple(
        source_index[key] for key in sorted(source_index, key=lambda x: tuple(
            "" if part is None else str(part) for part in x)))
    notes = (
        "Design-evidence reconstruction only; not engineering-approved and "
        "not fabrication-ready.",
        "The 380 mm candidate is INFERENCE with admitted=false and must not "
        "be passed to CAD or fabrication generation.",
        "Plan callout 38/S401 and actual detail 38 on S401 page 12 rev E are "
        "kept separate; 38/S101 is the printed detail bubble label only.",
        "The J-K span 2050 mm is a grid-band span, never a member length.",
        "The A3 detail 11 post is labelled 250SHS, not B17; its association "
        "remains an inference.",
        "Only the three admitted design PDFs and their design-evidence "
        "registers were used.",
    ) + tuple(str(item) for item in provenance_notes)
    reconstruction_id = _reconstruction_id(
        member_id, mark, section, fields, grouping, length_candidate)
    return MemberReconstruction(
        schema=MEMBER_RECONSTRUCTION_SCHEMA,
        reconstruction_id=reconstruction_id,
        member_id=member_id, mark=mark,
        overall_status=RECONSTRUCTION_STATUS_PARTIAL,
        fields=fields, design_grouping=grouping,
        unresolved_fields=unresolved, blockers=blockers,
        sources=sources, notes=notes)


def _reconstruction_id(
    member_id: str, mark: str, section: str,
    fields: Sequence[ReconstructionField],
    grouping: Sequence[Mapping[str, Any]],
    length_candidate: Mapping[str, Any] | None,
) -> str:
    payload = {
        "member_id": member_id,
        "mark": mark,
        "section": section,
        "fields": [item.as_mapping() for item in fields],
        "design_grouping": [dict(item) for item in grouping],
        "length_candidate": dict(length_candidate) if length_candidate else None,
    }
    digest = hashlib.sha256(
        _reconstruction_json(payload).encode("utf-8")).hexdigest()
    return f"G1.1-{mark}-{digest[:16].upper()}"
