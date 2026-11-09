"""M5 — DESIGN-SOURCE MEMBER GEOMETRY AND SPATIAL EVIDENCE.

WHAT THIS IS
============
An evidence layer for member geometry, built on the M1 source registry, the M2 design
member register/reconstruction and the M3 visual evidence. It records, for every design
member:

    section, member type, explicit length, explicit dimensions, quantity,
    start/end coordinates, grid reference, level, orientation,
    dimension-chain observations, member relationships, detail references,
    revision/page provenance

Every field is independently classified:

    FACT            printed on the cited admitted design page
    DERIVED         computed from a complete, explicit, unambiguous dimension chain
    INFERENCE       suggested by the source but not established by it
    UNRESOLVED      the sources disagree or the chain is incomplete
    NOT_ESTABLISHED no admitted design observation states it

THE TWO HARD RULES
==================
1. A member length is populated ONLY by an explicit printed length or by a complete
   dimension chain assigned to that member. A plan-level grid chain is NEVER treated as a
   member length, and a member is NEVER assigned to a span by visual proximity or scale.
2. No geometry is fabricated. Missing or contradictory values remain None and are listed.
   The package geometry status is BLOCKED; this module has no fabrication-readiness
   vocabulary.

SOURCE AUTHORITY
================
Observations are admitted only when their source id is in the existing
`a006_source_registry` and its role is one of the DESIGN_SOURCE_ROLES. A FAB/ISO/ASSY/GA
or other comparison source is refused before any value is read. This module imports the
existing reconstruction and does not create a second source registry or member model.

WHAT THIS DOES NOT DO
=====================
It reads no PDF, calls no model, writes nothing and does not assert A006 membership. A006 is
an optional comparison target after SteelSpec's own package is frozen; it is not a design
dependency here.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_assembly_reconstruction import (
    A006AssemblyReconstruction,
    reconstruct_a006_assembly_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import (
    DesignMemberScheduleEnrichment,
)
from app.cad_engine.a006_member_location_evidence import MemberLocationEvidence
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)

__all__ = [
    "GEOMETRY_EVIDENCE_SCHEMA",
    "GEOMETRY_OBSERVATIONS_SCHEMA",
    "GEOMETRY_STATUS_BLOCKED",
    "GEOMETRY_STATUSES",
    "CLASS_FACT",
    "CLASS_DERIVED",
    "CLASS_INFERENCE",
    "CLASS_UNRESOLVED",
    "CLASS_NOT_ESTABLISHED",
    "CLASSIFICATIONS",
    "FIELD_SECTION",
    "FIELD_MEMBER_TYPE",
    "FIELD_LENGTH",
    "FIELD_QUANTITY",
    "FIELD_START",
    "FIELD_END",
    "FIELD_GRID_REFERENCE",
    "FIELD_LEVEL",
    "FIELD_ORIENTATION",
    "FIELD_DETAIL_REFERENCE",
    "FIELD_REVISION_APPLICABILITY",
    "FIELDS",
    "KIND_LENGTH",
    "KIND_QUANTITY",
    "KIND_DIMENSION_CHAIN",
    "KIND_POINT",
    "KIND_GRID_REFERENCE",
    "KIND_LEVEL_REFERENCE",
    "KIND_ORIENTATION",
    "KIND_SECTION",
    "KINDS",
    "GEOMETRY_REFUSED_SCHEMA",
    "GEOMETRY_REFUSED_SOURCE_ROLE",
    "GEOMETRY_REFUSED_OBSERVATION",
    "GEOMETRY_REFUSED_DUPLICATE",
    "GEOMETRY_REFUSALS",
    "GeometryEvidenceRefused",
    "GeometrySource",
    "GeometryObservation",
    "DimensionChainEvidence",
    "MemberRelationshipEvidence",
    "GeometryField",
    "MemberGeometryEvidence",
    "MemberGeometryEvidenceSet",
    "parse_geometry_observations",
    "load_geometry_observations",
    "member_geometry_evidence_for_project",
]

GEOMETRY_EVIDENCE_SCHEMA = "steelspec-member-geometry-evidence-1"
GEOMETRY_OBSERVATIONS_SCHEMA = "steelspec-member-geometry-observations-1"

GEOMETRY_STATUS_BLOCKED = "BLOCKED"
GEOMETRY_STATUSES = (GEOMETRY_STATUS_BLOCKED,)

CLASS_FACT = "FACT"
CLASS_DERIVED = "DERIVED"
CLASS_INFERENCE = "INFERENCE"
CLASS_UNRESOLVED = "UNRESOLVED"
CLASS_NOT_ESTABLISHED = "NOT_ESTABLISHED"
CLASSIFICATIONS = (
    CLASS_FACT, CLASS_DERIVED, CLASS_INFERENCE, CLASS_UNRESOLVED, CLASS_NOT_ESTABLISHED)

FIELD_SECTION = "section"
FIELD_MEMBER_TYPE = "member_type"
FIELD_LENGTH = "length"
FIELD_QUANTITY = "quantity"
FIELD_START = "start"
FIELD_END = "end"
FIELD_GRID_REFERENCE = "grid_reference"
FIELD_LEVEL = "level"
FIELD_ORIENTATION = "orientation"
FIELD_DETAIL_REFERENCE = "detail_reference"
FIELD_REVISION_APPLICABILITY = "revision_applicability"
FIELDS = (
    FIELD_SECTION, FIELD_MEMBER_TYPE, FIELD_LENGTH, FIELD_QUANTITY,
    FIELD_START, FIELD_END, FIELD_GRID_REFERENCE, FIELD_LEVEL,
    FIELD_ORIENTATION, FIELD_DETAIL_REFERENCE, FIELD_REVISION_APPLICABILITY,
)

KIND_LENGTH = "LENGTH"
KIND_QUANTITY = "QUANTITY"
KIND_DIMENSION_CHAIN = "DIMENSION_CHAIN"
KIND_POINT = "POINT"
KIND_GRID_REFERENCE = "GRID_REFERENCE"
KIND_LEVEL_REFERENCE = "LEVEL_REFERENCE"
KIND_ORIENTATION = "ORIENTATION"
#: A design-schedule section designation read directly from an admitted design page. It is
#: an observation of the section field, not a member length or an inferred profile.
KIND_SECTION = "SECTION"
KINDS = (
    KIND_LENGTH, KIND_QUANTITY, KIND_DIMENSION_CHAIN, KIND_POINT,
    KIND_GRID_REFERENCE, KIND_LEVEL_REFERENCE, KIND_ORIENTATION, KIND_SECTION,
)

GEOMETRY_REFUSED_SCHEMA = "MEMBER_GEOMETRY_REFUSED_SCHEMA"
GEOMETRY_REFUSED_SOURCE_ROLE = "MEMBER_GEOMETRY_REFUSED_SOURCE_ROLE"
GEOMETRY_REFUSED_OBSERVATION = "MEMBER_GEOMETRY_REFUSED_OBSERVATION"
GEOMETRY_REFUSED_DUPLICATE = "MEMBER_GEOMETRY_REFUSED_DUPLICATE"
GEOMETRY_REFUSALS = (
    GEOMETRY_REFUSED_SCHEMA,
    GEOMETRY_REFUSED_SOURCE_ROLE,
    GEOMETRY_REFUSED_OBSERVATION,
    GEOMETRY_REFUSED_DUPLICATE,
)

#: The fields whose absence blocks member geometry. Section/type/detail are descriptive;
#: length/quantity/start/end/grid/level/orientation are the geometric facts a package needs.
_REQUIRED_GEOMETRY_FIELDS = (
    FIELD_LENGTH, FIELD_QUANTITY, FIELD_START, FIELD_END,
    FIELD_GRID_REFERENCE, FIELD_LEVEL, FIELD_ORIENTATION,
)


class GeometryEvidenceRefused(ValueError):
    """A geometry observation or geometry claim that cannot be admitted."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value > 0 else None


@dataclasses.dataclass(frozen=True)
class GeometrySource:
    """One admitted design page an observation is cited to."""
    source_id: str
    file_name: str
    role: str
    drawing_number: str | None
    page_number: int
    revision: str | None
    citation: str

    @property
    def complete(self) -> bool:
        return bool(self.drawing_number and self.revision)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "citation": self.citation,
            "citation_complete": self.complete,
        }


@dataclasses.dataclass(frozen=True)
class GeometryObservation:
    """One printed or derived geometry observation, with its classification."""
    observation_id: str
    mark: str | None
    field: str
    kind: str
    value: Any
    unit: str | None
    classification: str
    source: GeometrySource
    evidence_text: str
    axis: str | None = None
    segments_mm: tuple[float | int, ...] = ()
    complete: bool = True
    calculation: str | None = None
    related_mark: str | None = None
    note: str | None = None

    @property
    def derived_total_mm(self) -> float | int | None:
        if self.kind != KIND_DIMENSION_CHAIN or not self.complete or not self.segments_mm:
            return None
        if any(_positive_number(segment) is None for segment in self.segments_mm):
            return None
        return sum(self.segments_mm)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "mark": self.mark,
            "field": self.field,
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "classification": self.classification,
            "source": self.source.as_mapping(),
            "evidence_text": self.evidence_text,
            "axis": self.axis,
            "segments_mm": list(self.segments_mm),
            "complete": self.complete,
            "calculation": self.calculation,
            "related_mark": self.related_mark,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class GeometryField:
    """One member field, its evidence class, value and sources."""
    field: str
    value: Any
    unit: str | None
    classification: str
    sources: tuple[GeometrySource, ...] = ()
    statement: str = ""
    calculation: str | None = None

    @property
    def stated(self) -> bool:
        return self.classification in (CLASS_FACT, CLASS_DERIVED) and self.value is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "classification": self.classification,
            "sources": [source.as_mapping() for source in self.sources],
            "statement": self.statement,
            "calculation": self.calculation,
        }


@dataclasses.dataclass(frozen=True)
class DimensionChainEvidence:
    """A dimension chain, plan-level or member-assigned. A plan chain is NOT a length."""
    observation_id: str
    mark: str | None
    axis: str | None
    segments_mm: tuple[float | int, ...]
    total_mm: float | int | None
    complete: bool
    classification: str
    source: GeometrySource
    evidence_text: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "mark": self.mark,
            "axis": self.axis,
            "segments_mm": list(self.segments_mm),
            "total_mm": self.total_mm,
            "complete": self.complete,
            "classification": self.classification,
            "source": self.source.as_mapping(),
            "evidence_text": self.evidence_text,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class MemberRelationshipEvidence:
    evidence_id: str
    mark: str
    related_mark: str | None
    kind: str
    relationship: str | None
    directness: str
    status: str
    evidence_text: str
    source: GeometrySource
    basis: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "mark": self.mark,
            "related_mark": self.related_mark,
            "kind": self.kind,
            "relationship": self.relationship,
            "directness": self.directness,
            "status": self.status,
            "evidence_text": self.evidence_text,
            "source": self.source.as_mapping(),
            "basis": self.basis,
        }


@dataclasses.dataclass(frozen=True)
class MemberGeometryEvidence:
    mark: str
    register_status: str
    steel_state: str
    fields: tuple[GeometryField, ...]
    relationships: tuple[MemberRelationshipEvidence, ...]
    missing_fields: tuple[str, ...]
    unresolved_fields: tuple[str, ...]
    status: str
    notes: tuple[str, ...]

    def field(self, name: str) -> GeometryField:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "register_status": self.register_status,
            "steel_state": self.steel_state,
            "fields": {item.field: item.as_mapping() for item in self.fields},
            "relationships": [item.as_mapping() for item in self.relationships],
            "missing_fields": list(self.missing_fields),
            "unresolved_fields": list(self.unresolved_fields),
            "status": self.status,
            "notes": list(self.notes),
        }


@dataclasses.dataclass(frozen=True)
class MemberGeometryEvidenceSet:
    project_id: str
    assembly_reference: str
    members: tuple[MemberGeometryEvidence, ...]
    dimension_chains: tuple[DimensionChainEvidence, ...]
    plan_observations: tuple[GeometryObservation, ...]
    member_count: int
    steel_member_count: int
    length_stated_count: int
    derived_length_count: int
    quantity_stated_count: int
    position_stated_count: int
    grid_stated_count: int
    level_stated_count: int
    orientation_stated_count: int
    geometry_status: str
    blockers: tuple[dict[str, Any], ...]
    admitted_source_ids: tuple[str, ...]
    generation_fingerprint: str | None
    notes: tuple[str, ...]

    @property
    def independent_verification(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    @property
    def engineering_approved(self) -> bool:
        return False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": GEOMETRY_EVIDENCE_SCHEMA,
            "project_id": self.project_id,
            "assembly_reference": self.assembly_reference,
            "geometry_status": self.geometry_status,
            "independent_verification": self.independent_verification,
            "fabrication_ready": self.fabrication_ready,
            "engineering_approved": self.engineering_approved,
            "member_count": self.member_count,
            "steel_member_count": self.steel_member_count,
            "length_stated_count": self.length_stated_count,
            "derived_length_count": self.derived_length_count,
            "quantity_stated_count": self.quantity_stated_count,
            "position_stated_count": self.position_stated_count,
            "grid_stated_count": self.grid_stated_count,
            "level_stated_count": self.level_stated_count,
            "orientation_stated_count": self.orientation_stated_count,
            "members": [item.as_mapping() for item in self.members],
            "dimension_chains": [item.as_mapping() for item in self.dimension_chains],
            "plan_observations": [
                item.as_mapping() for item in self.plan_observations],
            "blockers": list(self.blockers),
            "admitted_source_ids": list(self.admitted_source_ids),
            "generation_fingerprint": self.generation_fingerprint,
            "notes": list(self.notes),
        }


def _source_from_mapping(value: Mapping[str, Any], registry: SourceRegistry) -> GeometrySource:
    if not isinstance(value, Mapping):
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, "observation source must be an object.")
    source_id = _text(value.get("source_id"))
    if source_id is None:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, "observation source names no source_id.")
    registered = registry.by_id(source_id)
    if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_SOURCE_ROLE,
            f"source {source_id!r} is not an admitted DESIGN source; geometry observations "
            "may come only from the admitted architectural/structural design documents.",
        )
    page = value.get("page_number")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, "observation source page_number must be positive.")
    drawing_number = _text(value.get("drawing_number"))
    revision = _text(value.get("revision"))
    citation = _text(value.get("citation"))
    if citation is None:
        drawing = drawing_number or "UNSTATED DRAWING"
        rev = revision or "UNSTATED REV"
        citation = f"{registered.file_name} {drawing} page {page} rev {rev}"
    return GeometrySource(
        source_id=source_id,
        file_name=registered.file_name,
        role=registered.role,
        drawing_number=drawing_number,
        page_number=page,
        revision=revision,
        citation=citation,
    )


def _observation_from_mapping(
    value: Mapping[str, Any], registry: SourceRegistry,
) -> GeometryObservation:
    if not isinstance(value, Mapping):
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, "observation must be an object.")
    observation_id = _text(value.get("observation_id"))
    field = _text(value.get("field"))
    kind = _text(value.get("kind"))
    classification = _text(value.get("classification"))
    evidence_text = _text(value.get("evidence_text"))
    if observation_id is None or field is None or kind is None \
            or classification is None or evidence_text is None:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION,
            "observation requires observation_id, field, kind, classification and "
            "evidence_text.")
    if field not in FIELDS:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, f"unsupported observation field {field!r}.")
    if kind not in KINDS:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION, f"unsupported observation kind {kind!r}.")
    if classification not in CLASSIFICATIONS:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION,
            f"unsupported classification {classification!r}.")
    expected_field = {
        KIND_LENGTH: FIELD_LENGTH,
        KIND_QUANTITY: FIELD_QUANTITY,
        KIND_DIMENSION_CHAIN: FIELD_LENGTH,
        KIND_GRID_REFERENCE: FIELD_GRID_REFERENCE,
        KIND_LEVEL_REFERENCE: FIELD_LEVEL,
        KIND_ORIENTATION: FIELD_ORIENTATION,
        KIND_SECTION: FIELD_SECTION,
    }.get(kind)
    if expected_field is not None and field != expected_field:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION,
            f"kind {kind!r} must carry field {expected_field!r}, not {field!r}.")
    if kind == KIND_POINT and field not in (FIELD_START, FIELD_END):
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION,
            "a POINT observation must carry field 'start' or 'end'.")
    mark = _text(value.get("mark"))
    if mark is None and kind != KIND_DIMENSION_CHAIN and field != FIELD_LEVEL:
        # A plan-level level reference or dimension chain may have no member; every other
        # geometry observation must name the member it supports.
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_OBSERVATION,
            "a member geometry observation must name its mark.")
    source = _source_from_mapping(value.get("source") or {}, registry)
    segments: tuple[float | int, ...] = ()
    if kind == KIND_DIMENSION_CHAIN:
        raw_segments = value.get("segments_mm")
        if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes)):
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_OBSERVATION,
                "a dimension chain requires segments_mm.")
        segments = tuple(raw_segments)
        if not segments or any(_positive_number(segment) is None for segment in segments):
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_OBSERVATION,
                "every dimension-chain segment must be a positive number.")
        if classification not in (CLASS_FACT, CLASS_UNRESOLVED):
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_OBSERVATION,
                "a dimension chain's segment readings are FACT or UNRESOLVED, never "
                "inference.")
    stated = classification in (CLASS_FACT, CLASS_DERIVED, CLASS_INFERENCE)
    if stated and kind != KIND_DIMENSION_CHAIN:
        raw_value = value.get("value")
        if kind == KIND_LENGTH and _positive_number(raw_value) is None:
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_OBSERVATION,
                "a stated LENGTH must carry a positive number.")
        if kind == KIND_QUANTITY:
            if isinstance(raw_value, bool) or not isinstance(raw_value, int) \
                    or raw_value < 1:
                raise GeometryEvidenceRefused(
                    GEOMETRY_REFUSED_OBSERVATION,
                    "a stated QUANTITY must carry a positive whole number.")
        if kind == KIND_POINT:
            if not isinstance(raw_value, Mapping) or not (
                    _positive_number(raw_value.get("x_mm")) is not None
                    or _positive_number(raw_value.get("y_mm")) is not None):
                raise GeometryEvidenceRefused(
                    GEOMETRY_REFUSED_OBSERVATION,
                    "a POINT must carry an object with at least one finite x_mm/y_mm.")
        if kind in (
                KIND_GRID_REFERENCE, KIND_LEVEL_REFERENCE, KIND_ORIENTATION,
                KIND_SECTION) \
                and _text(raw_value) is None:
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_OBSERVATION,
                f"a stated {kind} must carry a non-empty string.")
    return GeometryObservation(
        observation_id=observation_id,
        mark=mark,
        field=field,
        kind=kind,
        value=value.get("value"),
        unit=value.get("unit"),
        classification=classification,
        source=source,
        evidence_text=evidence_text,
        axis=_text(value.get("axis")),
        segments_mm=segments,
        complete=bool(value.get("complete", True)),
        calculation=_text(value.get("calculation")),
        related_mark=_text(value.get("related_mark")),
        note=_text(value.get("note")),
    )


def parse_geometry_observations(
    value: Mapping[str, Any], *, registry: SourceRegistry | None = None,
) -> tuple[GeometryObservation, ...]:
    """Parse an observation document, refusing non-design sources and duplicates."""
    if not isinstance(value, Mapping):
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_SCHEMA, "geometry observations must be an object.")
    if value.get("schema") != GEOMETRY_OBSERVATIONS_SCHEMA:
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_SCHEMA,
            f"schema {value.get('schema')!r} is not {GEOMETRY_OBSERVATIONS_SCHEMA!r}.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    raw = value.get("observations") or ()
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise GeometryEvidenceRefused(
            GEOMETRY_REFUSED_SCHEMA, "observations must be a list.")
    observations: list[GeometryObservation] = []
    seen: set[str] = set()
    for item in raw:
        observation = _observation_from_mapping(item, reg)
        if observation.observation_id in seen:
            raise GeometryEvidenceRefused(
                GEOMETRY_REFUSED_DUPLICATE,
                f"observation_id {observation.observation_id!r} appears more than once.")
        seen.add(observation.observation_id)
        observations.append(observation)
    return tuple(observations)


def load_geometry_observations(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[GeometryObservation, ...]:
    return parse_geometry_observations(
        json.loads(Path(path).read_text(encoding="utf-8")), registry=registry)


def _unique(values: Sequence[Any]) -> tuple[Any, ...]:
    seen: list[Any] = []
    for value in values:
        if value is None:
            continue
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _field_from_observations(
    field: str,
    observations: Sequence[GeometryObservation],
    *,
    unit: str | None = None,
    missing_statement: str,
) -> GeometryField:
    explicit = [
        item for item in observations
        if item.field == field and item.classification in (CLASS_FACT, CLASS_DERIVED)
    ]
    inferred = [
        item for item in observations
        if item.field == field and item.classification == CLASS_INFERENCE
    ]
    unresolved = [
        item for item in observations
        if item.field == field and item.classification == CLASS_UNRESOLVED
    ]
    values = _unique([item.value for item in explicit])
    if len(values) > 1:
        return GeometryField(
            field=field, value=None, unit=unit, classification=CLASS_UNRESOLVED,
            sources=tuple(item.source for item in explicit),
            statement=(
                f"the admitted design observations state more than one {field} value "
                f"{list(values)}; none is chosen."),
        )
    if unresolved:
        return GeometryField(
            field=field, value=None, unit=unit, classification=CLASS_UNRESOLVED,
            sources=tuple(item.source for item in unresolved),
            statement="; ".join(item.evidence_text for item in unresolved),
        )
    if values:
        chosen = next(item for item in explicit if item.value == values[0])
        return GeometryField(
            field=field, value=values[0], unit=unit,
            classification=chosen.classification,
            sources=tuple(item.source for item in explicit),
            statement=chosen.evidence_text,
            calculation=chosen.calculation,
        )
    inferred_values = _unique([item.value for item in inferred])
    if len(inferred_values) > 1:
        return GeometryField(
            field=field, value=None, unit=unit, classification=CLASS_UNRESOLVED,
            sources=tuple(item.source for item in inferred),
            statement=(
                f"the inference observations state more than one {field} value "
                f"{list(inferred_values)}; none is promoted to a fact."),
        )
    if inferred_values:
        chosen = inferred[0]
        return GeometryField(
            field=field, value=chosen.value, unit=unit,
            classification=CLASS_INFERENCE,
            sources=tuple(item.source for item in inferred),
            statement=chosen.evidence_text,
        )
    return GeometryField(
        field=field, value=None, unit=unit, classification=CLASS_NOT_ESTABLISHED,
        statement=missing_statement,
    )


def _length_field(
    mark: str,
    observations: Sequence[GeometryObservation],
) -> GeometryField:
    explicit = [
        item for item in observations
        if item.mark == mark and item.field == FIELD_LENGTH
        and item.classification in (CLASS_FACT, CLASS_DERIVED)
    ]
    chains = [
        item for item in observations
        if item.mark == mark and item.kind == KIND_DIMENSION_CHAIN
    ]
    values: list[tuple[Any, GeometryObservation, str | None, str]] = [
        (item.value, item, None, item.classification) for item in explicit
        if _positive_number(item.value) is not None
    ]
    for chain in chains:
        total = chain.derived_total_mm
        if total is not None:
            calculation = " + ".join(str(segment) for segment in chain.segments_mm)
            values.append((
                total, chain,
                f"derived from dimension chain {chain.observation_id}: "
                f"{calculation} = {total} mm; source {chain.source.citation}.",
                CLASS_DERIVED))
    distinct = _unique([value for value, _, _, _ in values])
    if len(distinct) > 1:
        return GeometryField(
            field=FIELD_LENGTH, value=None, unit="mm",
            classification=CLASS_UNRESOLVED,
            sources=tuple(item.source for _, item, _, _ in values),
            statement=(
                "the explicit length/dimension-chain readings disagree "
                f"{list(distinct)}; no length is chosen."),
        )
    if values:
        value, item, calculation, classification = values[0]
        return GeometryField(
            field=FIELD_LENGTH, value=value, unit="mm",
            classification=classification,
            sources=(item.source,),
            statement=item.evidence_text,
            calculation=calculation or item.calculation,
        )
    incomplete = [
        item for item in chains if not item.complete
        or item.derived_total_mm is None
    ]
    if incomplete:
        return GeometryField(
            field=FIELD_LENGTH, value=None, unit="mm",
            classification=CLASS_UNRESOLVED,
            sources=tuple(item.source for item in incomplete),
            statement=(
                "the dimension chain is incomplete or contains an unread segment, so no "
                "member length is derived."),
        )
    return GeometryField(
        field=FIELD_LENGTH, value=None, unit="mm",
        classification=CLASS_NOT_ESTABLISHED,
        statement=(
            "no explicit member length and no complete member-assigned dimension chain "
            "is present; drawing scale and grid proximity are never used."),
    )


def _relationships_for(
    mark: str,
    reconstruction: A006AssemblyReconstruction,
) -> tuple[MemberRelationshipEvidence, ...]:
    result: list[MemberRelationshipEvidence] = []
    for item in reconstruction.relationships:
        if mark not in (item.mark, item.related_mark):
            continue
        result.append(MemberRelationshipEvidence(
            evidence_id=item.evidence_id,
            mark=item.mark,
            related_mark=item.related_mark,
            kind=item.kind,
            relationship=item.relationship,
            directness=item.directness,
            status=item.status,
            evidence_text=item.evidence_text,
            source=GeometrySource(
                source_id=item.citation.source_id,
                file_name=item.citation.file_name,
                role=item.citation.role,
                drawing_number=item.citation.drawing_number,
                page_number=item.citation.page_number,
                revision=item.citation.revision,
                citation=item.citation.citation,
            ),
            basis=item.basis,
        ))
    return tuple(result)


def _member_geometry(
    *,
    mark: str,
    register_status: str,
    steel_state: str,
    section_value: str | None,
    section_sources: tuple[GeometrySource, ...],
    section_classification: str,
    section_statement: str,
    member_type: str | None,
    member_type_sources: tuple[GeometrySource, ...],
    detail_reference: str | None,
    detail_sources: tuple[GeometrySource, ...],
    observations: Sequence[GeometryObservation],
    relationships: tuple[MemberRelationshipEvidence, ...],
    revision_field: GeometryField,
) -> MemberGeometryEvidence:
    member_observations = tuple(
        item for item in observations if item.mark == mark)
    # An admitted section designation read directly from a design schedule supersedes the
    # OCR-derived register value for THIS observation overlay. The register value is not
    # deleted: it remains in the register and in the capture lineage; the report records
    # the supersession. A disagreement between explicit section observations stays
    # UNRESOLVED and no value is chosen.
    section_observations = tuple(
        item for item in member_observations if item.field == FIELD_SECTION)
    explicit_sections = tuple(
        item for item in section_observations
        if item.classification in (CLASS_FACT, CLASS_DERIVED))
    unresolved_sections = tuple(
        item for item in section_observations
        if item.classification == CLASS_UNRESOLVED)
    if explicit_sections or unresolved_sections:
        explicit_values = _unique([item.value for item in explicit_sections])
        if len(explicit_values) > 1 or unresolved_sections:
            conflicting = explicit_sections + unresolved_sections
            section = GeometryField(
                field=FIELD_SECTION, value=None, unit=None,
                classification=CLASS_UNRESOLVED,
                sources=tuple(item.source for item in conflicting),
                statement=(
                    "the admitted design section observations disagree "
                    f"{list(explicit_values) or 'and one observation is unresolved'}; "
                    "no section is chosen."),
            )
        else:
            chosen = explicit_sections[0]
            section = GeometryField(
                field=FIELD_SECTION, value=explicit_values[0], unit=None,
                classification=chosen.classification,
                sources=tuple(item.source for item in explicit_sections),
                statement=chosen.evidence_text,
            )
    else:
        section = GeometryField(
            field=FIELD_SECTION, value=section_value, unit=None,
            classification=section_classification, sources=section_sources,
            statement=section_statement)
    if member_type and member_type_sources:
        type_classification = CLASS_FACT
        type_statement = "the admitted design schedule states the member type."
    elif member_type:
        type_classification = CLASS_UNRESOLVED
        type_statement = (
            "the capture states a member type, but no admitted design page with a complete "
            "drawing/revision identity supports it.")
    else:
        type_classification = CLASS_NOT_ESTABLISHED
        type_statement = "no member type is stated."
    member_type_field = GeometryField(
        field=FIELD_MEMBER_TYPE, value=member_type, unit=None,
        classification=type_classification, sources=member_type_sources,
        statement=type_statement)
    if detail_reference and detail_sources:
        detail_classification = CLASS_FACT
        detail_statement = "the design detail/plan names this reference."
    elif detail_reference:
        detail_classification = CLASS_UNRESOLVED
        detail_statement = (
            "the capture names a detail reference, but no admitted design page with a "
            "complete drawing/revision identity supports it.")
    else:
        detail_classification = CLASS_NOT_ESTABLISHED
        detail_statement = "no detail/connection reference is stated."
    detail = GeometryField(
        field=FIELD_DETAIL_REFERENCE, value=detail_reference, unit=None,
        classification=detail_classification, sources=detail_sources,
        statement=detail_statement)
    fields = (
        section,
        member_type_field,
        _length_field(mark, member_observations),
        _field_from_observations(
            FIELD_QUANTITY, member_observations, unit="each",
            missing_statement=(
                "no explicit member quantity is stated; a repeated label is not a count.")),
        _field_from_observations(
            FIELD_START, member_observations, unit="mm",
            missing_statement=(
                "no explicit member start coordinate is stated; none is inferred from "
                "grid proximity.")),
        _field_from_observations(
            FIELD_END, member_observations, unit="mm",
            missing_statement=(
                "no explicit member end coordinate is stated; none is inferred from grid "
                "proximity.")),
        _field_from_observations(
            FIELD_GRID_REFERENCE, member_observations, unit=None,
            missing_statement=(
                "no explicit member-to-grid statement is printed; grid lines alone do not "
                "place a member.")),
        _field_from_observations(
            FIELD_LEVEL, member_observations, unit=None,
            missing_statement=(
                "no explicit member level/elevation is stated; a plan-level FFL is not "
                "assigned to a member.")),
        _field_from_observations(
            FIELD_ORIENTATION, member_observations, unit=None,
            missing_statement=(
                "no orientation is printed; drawing orientation is graphical and is not "
                "promoted to a member fact.")),
        detail,
        revision_field,
    )
    missing = tuple(
        item.field for item in fields
        if item.classification == CLASS_NOT_ESTABLISHED)
    unresolved = tuple(
        item.field for item in fields
        if item.classification == CLASS_UNRESOLVED)
    required_missing = tuple(
        item.field for item in fields
        if item.field in _REQUIRED_GEOMETRY_FIELDS
        and item.classification in (CLASS_NOT_ESTABLISHED, CLASS_UNRESOLVED))
    status = "BLOCKED" if required_missing else "GEOMETRY_COMPLETE"
    return MemberGeometryEvidence(
        mark=mark,
        register_status=register_status,
        steel_state=steel_state,
        fields=fields,
        relationships=relationships,
        missing_fields=missing,
        unresolved_fields=unresolved,
        status=status,
        notes=(
            "FACT = printed; DERIVED = complete member-assigned dimension chain; INFERENCE "
            "= suggested but not established; UNRESOLVED = sources disagree or a chain is "
            "incomplete; NOT_ESTABLISHED = no admitted design observation states it.",
        ),
    )


def _revision_field(
    observations: Sequence[GeometryObservation],
    citations: Sequence[GeometrySource],
) -> GeometryField:
    revisions = _unique([source.revision for source in citations])
    if len(revisions) > 1:
        return GeometryField(
            field=FIELD_REVISION_APPLICABILITY, value=None, unit=None,
            classification=CLASS_UNRESOLVED,
            sources=tuple(citations),
            statement=(
                f"the observations cite more than one revision {list(revisions)}; which "
                "revision governs this member is not resolved."),
        )
    if revisions:
        return GeometryField(
            field=FIELD_REVISION_APPLICABILITY, value=revisions[0], unit=None,
            classification=CLASS_FACT, sources=tuple(citations),
            statement="the observations cite one revision for this member.")
    return GeometryField(
        field=FIELD_REVISION_APPLICABILITY, value=None, unit=None,
        classification=CLASS_NOT_ESTABLISHED, statement="no revision is stated.")


def _citations_for_member(
    mark: str,
    reconstruction: A006AssemblyReconstruction,
    observations: Sequence[GeometryObservation],
) -> tuple[GeometrySource, ...]:
    sources: list[GeometrySource] = []
    for item in reconstruction.member_evidence:
        if item.mark != mark:
            continue
        for citation in item.citations:
            sources.append(GeometrySource(
                source_id=citation.source_id,
                file_name=citation.file_name,
                role=citation.role,
                drawing_number=citation.drawing_number,
                page_number=citation.page_number,
                revision=citation.revision,
                citation=citation.citation,
            ))
    for item in reconstruction.excluded_members:
        if item.mark != mark:
            continue
        for citation in item.citations:
            sources.append(GeometrySource(
                source_id=citation.source_id,
                file_name=citation.file_name,
                role=citation.role,
                drawing_number=citation.drawing_number,
                page_number=citation.page_number,
                revision=citation.revision,
                citation=citation.citation,
            ))
    sources.extend(
        item.source for item in observations if item.mark == mark)
    seen: set[tuple[str, str | None, int, str | None]] = set()
    unique: list[GeometrySource] = []
    for source in sources:
        key = (source.source_id, source.drawing_number, source.page_number, source.revision)
        if key in seen:
            continue
        seen.add(key)
        unique.append(source)
    return tuple(unique)


def member_geometry_evidence_for_project(
    project_id: str,
    *,
    assembly_reference: str = "A006",
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: Any = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
    reconstruction: A006AssemblyReconstruction | None = None,
    geometry_observations: Sequence[GeometryObservation] = (),
) -> MemberGeometryEvidenceSet:
    """Build the member geometry evidence set for every design mark.

    Explicit/derived facts are populated only from admitted design observations. Everything
    else remains NOT_ESTABLISHED/UNRESOLVED. The geometry status is BLOCKED and the module
    makes no fabrication-readiness or approval claim.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    evidence = reconstruction
    if evidence is None:
        evidence = reconstruct_a006_assembly_for_project(
            project_id,
            assembly_reference=assembly_reference,
            repository=repository,
            registry=reg,
            generation=generation,
            enrichment=enrichment,
            location_evidence=location_evidence,
        )
    observations = tuple(geometry_observations)

    members: list[MemberGeometryEvidence] = []
    for item in evidence.member_evidence:
        citations = _citations_for_member(item.mark, evidence, observations)
        complete_sources = tuple(
            citation for citation in citations if citation.complete)
        members.append(_member_geometry(
            mark=item.mark,
            register_status=item.register_status,
            steel_state=item.steel_state,
            section_value=item.section,
            section_sources=complete_sources,
            section_classification=(
                CLASS_FACT
                if item.evidence_basis == "FACT" and complete_sources
                else CLASS_UNRESOLVED),
            section_statement=(
                item.evidence_text if complete_sources else
                item.evidence_text + " No admitted design page with a complete "
                "drawing/revision identity supports the section."),
            member_type=item.member_type,
            member_type_sources=complete_sources,
            detail_reference=item.detail_reference,
            detail_sources=complete_sources,
            observations=observations,
            relationships=_relationships_for(item.mark, evidence),
            revision_field=_revision_field(observations, citations),
        ))
    for item in evidence.excluded_members:
        citations = _citations_for_member(item.mark, evidence, observations)
        complete_sources = tuple(
            citation for citation in citations if citation.complete)
        sections = _unique(item.sections)
        members.append(_member_geometry(
            mark=item.mark,
            register_status=item.status,
            steel_state="UNRESOLVED",
            section_value=sections[0] if len(sections) == 1 else None,
            section_sources=complete_sources,
            section_classification=(
                CLASS_FACT
                if len(sections) == 1 and complete_sources
                else CLASS_UNRESOLVED),
            section_statement=(
                item.reason if complete_sources else
                item.reason + " No admitted design page with a complete drawing/revision "
                "identity supports the section."),
            member_type=None,
            member_type_sources=(),
            detail_reference=None,
            detail_sources=(),
            observations=observations,
            relationships=_relationships_for(item.mark, evidence),
            revision_field=_revision_field(observations, citations),
        ))

    chains: list[DimensionChainEvidence] = []
    for item in observations:
        if item.kind != KIND_DIMENSION_CHAIN:
            continue
        total = item.derived_total_mm
        if item.mark is None:
            statement = (
                "PLAN-LEVEL dimension chain. It is recorded as explicit spatial evidence "
                "and is NOT a member length; no member is assigned to a span.")
        else:
            statement = (
                f"member-assigned dimension chain; "
                + ("a length is derived only when the chain is complete."
                   if total is not None else
                   "the chain is incomplete, so no member length is derived."))
        chains.append(DimensionChainEvidence(
            observation_id=item.observation_id,
            mark=item.mark,
            axis=item.axis,
            segments_mm=item.segments_mm,
            total_mm=total,
            complete=item.complete,
            classification=item.classification,
            source=item.source,
            evidence_text=item.evidence_text,
            statement=statement,
        ))

    steel_members = [item for item in members if item.steel_state == "STEEL"]
    length_stated = sum(
        1 for item in members if item.field(FIELD_LENGTH).classification == CLASS_FACT)
    derived_length = sum(
        1 for item in members if item.field(FIELD_LENGTH).classification == CLASS_DERIVED)
    quantity_stated = sum(
        1 for item in members if item.field(FIELD_QUANTITY).stated)
    position_stated = sum(
        1 for item in members
        if item.field(FIELD_START).stated and item.field(FIELD_END).stated)
    grid_stated = sum(
        1 for item in members if item.field(FIELD_GRID_REFERENCE).stated)
    level_stated = sum(
        1 for item in members if item.field(FIELD_LEVEL).stated)
    orientation_stated = sum(
        1 for item in members if item.field(FIELD_ORIENTATION).stated)

    blockers: list[dict[str, Any]] = []
    if length_stated + derived_length < len(members):
        blockers.append({
            "code": "MEMBER_LENGTH_NOT_ESTABLISHED",
            "statement": (
                f"{len(members) - length_stated - derived_length} design member(s) have no "
                "explicit length or complete member-assigned dimension chain."),
        })
    if position_stated < len(members):
        blockers.append({
            "code": "MEMBER_POSITION_NOT_ESTABLISHED",
            "statement": (
                f"{len(members) - position_stated} member(s) have no explicit start/end "
                "coordinates; proximity to grid lines is never used."),
        })
    if quantity_stated < len(members):
        blockers.append({
            "code": "MEMBER_QUANTITY_NOT_ESTABLISHED",
            "statement": (
                f"{len(members) - quantity_stated} member(s) have no printed quantity."),
        })
    if grid_stated < len(members):
        blockers.append({
            "code": "MEMBER_GRID_REFERENCE_NOT_ESTABLISHED",
            "statement": (
                "the design plans print grid lines but not an explicit member-to-grid "
                "assignment."),
        })
    if level_stated < len(members):
        blockers.append({
            "code": "MEMBER_LEVEL_NOT_ESTABLISHED",
            "statement": (
                "plan-level FFL/elevation notes exist, but no member is explicitly assigned "
                "to a level."),
        })
    if orientation_stated < len(members):
        blockers.append({
            "code": "MEMBER_ORIENTATION_NOT_ESTABLISHED",
            "statement": (
                "no member orientation is printed; drawing orientation is graphical and is "
                "not promoted to a fact."),
        })
    blockers.append({
        "code": "MEMBER_ASSEMBLY_MEMBERSHIP_NOT_ASSERTED",
        "statement": (
            "design membership remains NOT_ASSERTED; geometry does not establish an "
            "assembly or a fabrication package."),
    })

    return MemberGeometryEvidenceSet(
        project_id=project_id,
        assembly_reference=assembly_reference,
        members=tuple(members),
        dimension_chains=tuple(chains),
        plan_observations=tuple(
            item for item in observations if item.mark is None),
        member_count=len(members),
        steel_member_count=len(steel_members),
        length_stated_count=length_stated,
        derived_length_count=derived_length,
        quantity_stated_count=quantity_stated,
        position_stated_count=position_stated,
        grid_stated_count=grid_stated,
        level_stated_count=level_stated,
        orientation_stated_count=orientation_stated,
        geometry_status=GEOMETRY_STATUS_BLOCKED,
        blockers=tuple(blockers),
        admitted_source_ids=evidence.admitted_source_ids,
        generation_fingerprint=evidence.generation_fingerprint,
        notes=(
            "This is design-source geometry evidence, not a fabrication model. Missing "
            "facts are NOT_ESTABLISHED/UNRESOLVED and are listed as blockers.",
            "A plan-level dimension chain is explicit spatial evidence, but it is never "
            "converted into a member length without an explicit member assignment.",
            "No A006 membership is asserted. A006 remains an optional comparison target "
            "after SteelSpec's own package is frozen and comparison is authorised.",
        ),
    )
