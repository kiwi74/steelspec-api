"""G1.5 Slice 1 — cross-drawing relationship and geometric constraint engine.

WHAT THIS IS
============
A pure composition layer over the existing SteelSpec evidence primitives.  It
turns drawing appearances into an explicit entity-match graph and a constraint
graph, evaluates constraints with traceable arithmetic, and propagates evidence
status without choosing a winner.

It does not parse a drawing, read a PDF, open a database, call the network or
write a file.  It does not create a second source registry, status vocabulary,
dimension parser or member model.

HARD RULES
==========
1. Identity is evidence, not similarity.  A match carries its basis, confidence
   and unresolved conditions.  Section similarity and visual proximity never
   establish identity.
2. Arithmetic completion is separate from applicability.  A complete 380 mm
   arithmetic chain can still be INFERENCE for the target member.
3. Agreement is not promotion.  Multiple INFERENCE readings remain INFERENCE.
   An explicit FACT is preserved as FACT; an additional INFERENCE is preserved
   separately and is never counted as corroborating FACT.
4. Conflicts and missing information are first-class.  No winner is chosen.
5. No approval and no fabrication permission.  The G1.4 gate remains the only
   permission path.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    STATUSES,
    UNRESOLVED,
    resolve_status,
    validate_status,
)
from app.cad_engine.geometry_evidence import GeometryField, GeometrySource
from app.cad_engine.member_geometry_reconstruction import (
    DIMENSION_STATUS_AMBIGUOUS,
    DIMENSION_STATUS_COMPLETE,
    DIMENSION_STATUS_CONFLICTED,
    DIMENSION_STATUS_INCOMPLETE,
    DIMENSION_STATUS_UNSUPPORTED,
    DimensionChainRequest,
    evaluate_dimension_chain,
)

__all__ = [
    "CrossDrawingRefused",
    "MatchPolicy",
    "DrawingAppearance",
    "EntityMatch",
    "EvidenceReading",
    "FieldReadingResult",
    "Constraint",
    "ConstraintResult",
    "ConflictRecord",
    "MissingInformation",
    "CrossDrawingReconciliation",
    "MATCH_STATUSES",
    "MATCH_SAME_ENTITY", "MATCH_SAME_FEATURE", "MATCH_RELATED",
    "MATCH_AMBIGUOUS", "MATCH_DIFFERENT", "MATCH_UNRESOLVED",
    "MATCH_BASES",
    "MATCH_EXPLICIT_PRINTED_REFERENCE", "MATCH_DETAIL_CALLOUT",
    "MATCH_DETAIL_GROUP", "MATCH_SCHEDULE_MARK", "MATCH_PLAN_LABEL",
    "MATCH_ELEVATION_LABEL", "MATCH_LOCATION_AND_TYPE", "MATCH_SECTION_ONLY",
    "MATCH_GRAPHICAL_PROXIMITY", "MATCH_DETAIL_BUBBLE",
    "MATCH_CONFIDENCES",
    "CONFIDENCE_HIGH", "CONFIDENCE_MEDIUM", "CONFIDENCE_LOW",
    "CONFIDENCE_UNRESOLVED",
    "CONSTRAINT_KINDS",
    "CONSTRAINT_EQUAL", "CONSTRAINT_SUM", "CONSTRAINT_DIFFERENCE",
    "CONSTRAINT_LEVEL_DIFFERENCE", "CONSTRAINT_GRID_SPAN",
    "CONSTRAINT_MEMBER_LENGTH", "CONSTRAINT_START_END",
    "CONSTRAINT_ORIENTATION", "CONSTRAINT_MEMBERSHIP",
    "CONSTRAINT_APPLICABILITY",
    "CONSTRAINT_SCOPES", "SCOPE_MEMBER", "SCOPE_PLAN", "SCOPE_PROJECT",
    "APPLICABILITY_VALUES",
    "APPLICABILITY_DIRECT", "APPLICABILITY_INFERRED",
    "APPLICABILITY_UNRESOLVED", "APPLICABILITY_NOT_APPLICABLE",
    "ARITHMETIC_STATUSES",
    "ARITHMETIC_COMPLETE", "ARITHMETIC_INCOMPLETE", "ARITHMETIC_CONFLICTED",
    "ARITHMETIC_AMBIGUOUS", "ARITHMETIC_UNSUPPORTED",
    "DRAWING_ROLES", "ENTITY_KINDS",
    "DEFAULT_MATCH_POLICIES",
    "admit_source",
    "match_appearances",
    "combine_field_readings",
    "evaluate_constraints",
    "reconcile_cross_drawing",
    "to_geometry_fields",
]

# ======================================================================================
# Vocabulary
# ======================================================================================
MATCH_SAME_ENTITY = "SAME_ENTITY"
MATCH_SAME_FEATURE = "SAME_FEATURE"
MATCH_RELATED = "RELATED"
MATCH_AMBIGUOUS = "AMBIGUOUS"
MATCH_DIFFERENT = "DIFFERENT"
MATCH_UNRESOLVED = "UNRESOLVED"
MATCH_STATUSES = (
    MATCH_SAME_ENTITY, MATCH_SAME_FEATURE, MATCH_RELATED, MATCH_AMBIGUOUS,
    MATCH_DIFFERENT, MATCH_UNRESOLVED,
)
_MATCH_RANK = {
    MATCH_UNRESOLVED: 0, MATCH_DIFFERENT: 1, MATCH_AMBIGUOUS: 2,
    MATCH_RELATED: 3, MATCH_SAME_FEATURE: 4, MATCH_SAME_ENTITY: 5,
}

MATCH_EXPLICIT_PRINTED_REFERENCE = "MATCH_EXPLICIT_PRINTED_REFERENCE"
MATCH_DETAIL_CALLOUT = "MATCH_DETAIL_CALLOUT"
MATCH_DETAIL_GROUP = "MATCH_DETAIL_GROUP"
MATCH_SCHEDULE_MARK = "MATCH_SCHEDULE_MARK"
MATCH_PLAN_LABEL = "MATCH_PLAN_LABEL"
MATCH_ELEVATION_LABEL = "MATCH_ELEVATION_LABEL"
MATCH_LOCATION_AND_TYPE = "MATCH_LOCATION_AND_TYPE"
MATCH_SECTION_ONLY = "MATCH_SECTION_ONLY"
MATCH_GRAPHICAL_PROXIMITY = "MATCH_GRAPHICAL_PROXIMITY"
MATCH_DETAIL_BUBBLE = "MATCH_DETAIL_BUBBLE"
MATCH_BASES = (
    MATCH_EXPLICIT_PRINTED_REFERENCE, MATCH_DETAIL_CALLOUT, MATCH_DETAIL_GROUP,
    MATCH_SCHEDULE_MARK, MATCH_PLAN_LABEL, MATCH_ELEVATION_LABEL,
    MATCH_LOCATION_AND_TYPE, MATCH_SECTION_ONLY, MATCH_GRAPHICAL_PROXIMITY,
    MATCH_DETAIL_BUBBLE,
)

CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_MEDIUM = "MEDIUM"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_UNRESOLVED = "UNRESOLVED"
MATCH_CONFIDENCES = (
    CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW, CONFIDENCE_UNRESOLVED,
)
_CONFIDENCE_RANK = {
    CONFIDENCE_UNRESOLVED: 0, CONFIDENCE_LOW: 1,
    CONFIDENCE_MEDIUM: 2, CONFIDENCE_HIGH: 3,
}

DRAWING_ROLES = (
    "PLAN", "ELEVATION", "SECTION", "SCHEDULE", "DETAIL", "NOTES", "OTHER",
)
ENTITY_KINDS = (
    "MEMBER", "FEATURE", "DETAIL", "CONNECTION", "GRID", "LEVEL",
)

CONSTRAINT_EQUAL = "EQUAL"
CONSTRAINT_SUM = "SUM"
CONSTRAINT_DIFFERENCE = "DIFFERENCE"
CONSTRAINT_LEVEL_DIFFERENCE = "LEVEL_DIFFERENCE"
CONSTRAINT_GRID_SPAN = "GRID_SPAN"
CONSTRAINT_MEMBER_LENGTH = "MEMBER_LENGTH"
CONSTRAINT_START_END = "START_END"
CONSTRAINT_ORIENTATION = "ORIENTATION"
CONSTRAINT_MEMBERSHIP = "MEMBERSHIP"
CONSTRAINT_APPLICABILITY = "APPLICABILITY"
CONSTRAINT_KINDS = (
    CONSTRAINT_EQUAL, CONSTRAINT_SUM, CONSTRAINT_DIFFERENCE,
    CONSTRAINT_LEVEL_DIFFERENCE, CONSTRAINT_GRID_SPAN,
    CONSTRAINT_MEMBER_LENGTH, CONSTRAINT_START_END, CONSTRAINT_ORIENTATION,
    CONSTRAINT_MEMBERSHIP, CONSTRAINT_APPLICABILITY,
)

SCOPE_MEMBER = "MEMBER"
SCOPE_PLAN = "PLAN"
SCOPE_PROJECT = "PROJECT"
CONSTRAINT_SCOPES = (SCOPE_MEMBER, SCOPE_PLAN, SCOPE_PROJECT)

APPLICABILITY_DIRECT = "DIRECT"
APPLICABILITY_INFERRED = "INFERRED"
APPLICABILITY_UNRESOLVED = "UNRESOLVED"
APPLICABILITY_NOT_APPLICABLE = "NOT_APPLICABLE"
APPLICABILITY_VALUES = (
    APPLICABILITY_DIRECT, APPLICABILITY_INFERRED,
    APPLICABILITY_UNRESOLVED, APPLICABILITY_NOT_APPLICABLE,
)

ARITHMETIC_COMPLETE = "COMPLETE"
ARITHMETIC_INCOMPLETE = "INCOMPLETE"
ARITHMETIC_CONFLICTED = "CONFLICTED"
ARITHMETIC_AMBIGUOUS = "AMBIGUOUS"
ARITHMETIC_UNSUPPORTED = "UNSUPPORTED"
ARITHMETIC_STATUSES = (
    ARITHMETIC_COMPLETE, ARITHMETIC_INCOMPLETE, ARITHMETIC_CONFLICTED,
    ARITHMETIC_AMBIGUOUS, ARITHMETIC_UNSUPPORTED,
)

#: The order is "most restrictive first".  A final status is the weaker of the
#: arithmetic baseline and the applicability status.
_STATUS_PRECEDENCE = {
    CONFLICTED: 7,
    ENGINEERING_APPROVAL_REQUIRED: 6,
    UNRESOLVED: 5,
    NOT_ESTABLISHED: 4,
    INFERENCE: 3,
    DERIVED: 2,
    FACT: 1,
}


class CrossDrawingRefused(ValueError):
    """Raised when an input would overclaim, bypass admission or break policy."""

    def __init__(self, code: str, statement: str) -> None:
        self.code = code
        self.statement = statement
        super().__init__(f"{code}: {statement}")


# ======================================================================================
# Determinism helpers
# ======================================================================================
def _identity(prefix: str, *parts: Any) -> str:
    payload = json.dumps(
        [str(part) for part in parts], sort_keys=True, separators=(",", ":"),
        default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:16].upper()}"


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _canonical(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, (list, tuple)):
        return tuple(_canonical(item) for item in value)
    if isinstance(value, Mapping):
        return tuple(sorted(
            (str(key), _canonical(item)) for key, item in value.items()))
    return value


def _values_agree(left: Any, right: Any) -> bool:
    return _canonical(left) == _canonical(right)


def _weaker(left: str, right: str) -> str:
    validate_status(left)
    validate_status(right)
    return left if _STATUS_PRECEDENCE[left] >= _STATUS_PRECEDENCE[right] else right


def _source_key(source: GeometrySource) -> tuple[str, str, str, str, int, str]:
    return (
        source.source_id, source.file_name, source.role,
        source.drawing_number or "", source.page_number or 0,
        source.revision or "")


def _unique_sources(sources: Sequence[GeometrySource]) -> tuple[GeometrySource, ...]:
    found: dict[tuple, GeometrySource] = {}
    for source in sources:
        if not isinstance(source, GeometrySource):
            raise CrossDrawingRefused(
                "SOURCE_INVALID", "every source must be a GeometrySource.")
        found[_source_key(source)] = source
    return tuple(found[key] for key in sorted(found))


_PROHIBITED_SOURCE_TOKENS = (
    "assy", "fab", "iso", "fabricat", "draughtsman",
    "a006-m30", "a006_m30", "a006/m30",
    "m30-production", "m30_production",
)


def admit_source(
    source: GeometrySource, *,
    registry: SourceRegistry | None = None,
) -> GeometrySource:
    """Admit one source through the existing design-source registry.

    Identity is the registry's content hash.  A filename is not identity.  Only
    DESIGN_STRUCTURAL and DESIGN_ARCHITECTURAL roles may contribute.
    """
    if not isinstance(source, GeometrySource):
        raise CrossDrawingRefused(
            "SOURCE_INVALID", "source must be a GeometrySource.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    if not isinstance(reg, SourceRegistry):
        raise CrossDrawingRefused(
            "SOURCE_REGISTRY_INVALID", "registry must be a SourceRegistry.")
    registered = reg.by_id(source.source_id)
    if registered is None:
        raise CrossDrawingRefused(
            "SOURCE_NOT_ADMITTED",
            f"source {source.source_id!r} is not registered.")
    blob = f"{source.source_id} {source.file_name}".lower()
    for token in _PROHIBITED_SOURCE_TOKENS:
        if token in blob:
            raise CrossDrawingRefused(
                "PROHIBITED_SOURCE",
                f"source {source.source_id!r} names a fabrication-side or "
                f"prohibited source ({token}).")
    if not registered.generation_permitted:
        raise CrossDrawingRefused(
            "SOURCE_ROLE_NOT_ADMITTED",
            f"source {source.source_id!r} has generation role "
            f"{registered.role!r}; only design roles are admitted.")
    if source.role != registered.role or source.role not in DESIGN_SOURCE_ROLES:
        raise CrossDrawingRefused(
            "SOURCE_ROLE_MISMATCH",
            f"source {source.source_id!r} declares role {source.role!r}; the "
            f"registry declares {registered.role!r}.")
    if source.file_name != registered.file_name:
        raise CrossDrawingRefused(
            "SOURCE_IDENTITY_MISMATCH",
            f"source {source.source_id!r} declares file {source.file_name!r}; the "
            f"registry declares {registered.file_name!r}.")
    if source.document_sha256 is not None:
        if source.document_sha256.lower() != registered.content_sha256.lower():
            raise CrossDrawingRefused(
                "SOURCE_SHA_MISMATCH",
                f"source {source.source_id!r} SHA-256 does not match the registry.")
    return source


# ======================================================================================
# Match policy
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class MatchPolicy:
    basis: str
    max_match_status: str
    max_evidence_status: str
    confidence: str
    note: str = ""

    def __post_init__(self) -> None:
        if self.basis not in MATCH_BASES:
            raise CrossDrawingRefused(
                "MATCH_BASIS_INVALID", f"unknown match basis {self.basis!r}.")
        if self.max_match_status not in MATCH_STATUSES:
            raise CrossDrawingRefused(
                "MATCH_STATUS_INVALID",
                f"unknown match status {self.max_match_status!r}.")
        if self.max_evidence_status not in STATUSES:
            raise CrossDrawingRefused(
                "EVIDENCE_STATUS_INVALID",
                f"unknown evidence status {self.max_evidence_status!r}.")
        if self.confidence not in MATCH_CONFIDENCES:
            raise CrossDrawingRefused(
                "CONFIDENCE_INVALID",
                f"unknown confidence {self.confidence!r}.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "basis": self.basis,
            "max_match_status": self.max_match_status,
            "max_evidence_status": self.max_evidence_status,
            "confidence": self.confidence,
            "note": self.note,
        }


DEFAULT_MATCH_POLICIES = {
    MATCH_EXPLICIT_PRINTED_REFERENCE: MatchPolicy(
        MATCH_EXPLICIT_PRINTED_REFERENCE, MATCH_SAME_FEATURE, FACT,
        CONFIDENCE_HIGH,
        "A printed reference explicitly names the other drawing/detail."),
    MATCH_DETAIL_CALLOUT: MatchPolicy(
        MATCH_DETAIL_CALLOUT, MATCH_SAME_FEATURE, FACT, CONFIDENCE_HIGH,
        "A printed callout binds the feature to the detail."),
    MATCH_DETAIL_GROUP: MatchPolicy(
        MATCH_DETAIL_GROUP, MATCH_SAME_ENTITY, FACT, CONFIDENCE_HIGH,
        "A printed detail group names the members; it is a design grouping."),
    MATCH_SCHEDULE_MARK: MatchPolicy(
        MATCH_SCHEDULE_MARK, MATCH_SAME_ENTITY, FACT, CONFIDENCE_HIGH,
        "The same mark is printed in schedule rows; quantity is not implied."),
    MATCH_PLAN_LABEL: MatchPolicy(
        MATCH_PLAN_LABEL, MATCH_SAME_ENTITY, INFERENCE, CONFIDENCE_MEDIUM,
        "A plan label is an appearance; it is not a coordinate or quantity."),
    MATCH_ELEVATION_LABEL: MatchPolicy(
        MATCH_ELEVATION_LABEL, MATCH_SAME_ENTITY, INFERENCE, CONFIDENCE_MEDIUM,
        "An elevation label is an appearance; it is not a placement."),
    MATCH_LOCATION_AND_TYPE: MatchPolicy(
        MATCH_LOCATION_AND_TYPE, MATCH_SAME_ENTITY, FACT, CONFIDENCE_MEDIUM,
        "Explicit location/type facts can establish or separate identity."),
    MATCH_SECTION_ONLY: MatchPolicy(
        MATCH_SECTION_ONLY, MATCH_RELATED, INFERENCE, CONFIDENCE_LOW,
        "A section match is never identity."),
    MATCH_GRAPHICAL_PROXIMITY: MatchPolicy(
        MATCH_GRAPHICAL_PROXIMITY, MATCH_RELATED, INFERENCE, CONFIDENCE_LOW,
        "Visual proximity/adjacency is never identity or a coordinate."),
    MATCH_DETAIL_BUBBLE: MatchPolicy(
        MATCH_DETAIL_BUBBLE, MATCH_RELATED, INFERENCE, CONFIDENCE_LOW,
        "A bubble label is not the actual detail location."),
}


# ======================================================================================
# Input records
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class DrawingAppearance:
    appearance_id: str
    entity_kind: str
    printed_identity: str
    drawing_role: str
    source: GeometrySource
    basis: str
    status: str
    statement: str
    related_printed_ids: tuple[str, ...] = ()
    local_reference: str | None = None
    annotation_reference: str | None = None
    bbox: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        for name in ("appearance_id", "printed_identity", "statement"):
            if not _text(getattr(self, name)):
                raise CrossDrawingRefused(
                    "APPEARANCE_INCOMPLETE", f"{name} is required.")
        if self.entity_kind not in ENTITY_KINDS:
            raise CrossDrawingRefused(
                "ENTITY_KIND_INVALID",
                f"unknown entity kind {self.entity_kind!r}.")
        if self.drawing_role not in DRAWING_ROLES:
            raise CrossDrawingRefused(
                "DRAWING_ROLE_INVALID",
                f"unknown drawing role {self.drawing_role!r}.")
        if self.basis not in MATCH_BASES:
            raise CrossDrawingRefused(
                "MATCH_BASIS_INVALID", f"unknown match basis {self.basis!r}.")
        validate_status(self.status)
        if not isinstance(self.source, GeometrySource):
            raise CrossDrawingRefused(
                "SOURCE_INVALID", "appearance source must be a GeometrySource.")
        if not self.source.drawing_number or self.source.page_number is None:
            raise CrossDrawingRefused(
                "SOURCE_PROVENANCE_INCOMPLETE",
                "an appearance source needs a drawing number and page number.")
        if self.bbox is not None and (
                not isinstance(self.bbox, (list, tuple)) or len(self.bbox) != 4):
            raise CrossDrawingRefused(
                "BBOX_INVALID", "bbox must carry four numbers.")
        object.__setattr__(
            self, "related_printed_ids",
            tuple(str(item) for item in self.related_printed_ids if _text(item)))

    @property
    def identity_key(self) -> str:
        return re.sub(r"\s+", " ", self.printed_identity.strip()).casefold()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "appearance_id": self.appearance_id,
            "entity_kind": self.entity_kind,
            "printed_identity": self.printed_identity,
            "drawing_role": self.drawing_role,
            "source": self.source.as_dict(),
            "basis": self.basis,
            "status": self.status,
            "statement": self.statement,
            "related_printed_ids": list(self.related_printed_ids),
            "local_reference": self.local_reference,
            "annotation_reference": self.annotation_reference,
            "bbox": list(self.bbox) if self.bbox is not None else None,
        }


@dataclasses.dataclass(frozen=True)
class EntityMatch:
    match_id: str
    entity_id: str
    appearance_ids: tuple[str, ...]
    match_status: str
    match_basis: str
    confidence: str
    evidence_status: str
    sources: tuple[GeometrySource, ...]
    instance_status: str
    quantity_status: str
    unresolved_conditions: tuple[str, ...] = ()
    statement: str = ""

    def __post_init__(self) -> None:
        if self.match_status not in MATCH_STATUSES:
            raise CrossDrawingRefused(
                "MATCH_STATUS_INVALID",
                f"unknown match status {self.match_status!r}.")
        if self.match_basis not in MATCH_BASES:
            raise CrossDrawingRefused(
                "MATCH_BASIS_INVALID", f"unknown match basis {self.match_basis!r}.")
        if self.confidence not in MATCH_CONFIDENCES:
            raise CrossDrawingRefused(
                "CONFIDENCE_INVALID", f"unknown confidence {self.confidence!r}.")
        validate_status(self.evidence_status)
        if not self.sources:
            raise CrossDrawingRefused(
                "MATCH_WITHOUT_SOURCE", "an entity match needs a source.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "match_id": self.match_id,
            "entity_id": self.entity_id,
            "appearance_ids": list(self.appearance_ids),
            "match_status": self.match_status,
            "match_basis": self.match_basis,
            "confidence": self.confidence,
            "evidence_status": self.evidence_status,
            "sources": [source.as_dict() for source in self.sources],
            "instance_status": self.instance_status,
            "quantity_status": self.quantity_status,
            "unresolved_conditions": list(self.unresolved_conditions),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class EvidenceReading:
    reading_id: str
    entity_id: str
    field: str
    value: Any
    unit: str | None
    status: str
    sources: tuple[GeometrySource, ...]
    statement: str
    calculation: str | None = None
    inputs: tuple[Any, ...] = ()
    match_id: str | None = None
    applicability: str = APPLICABILITY_DIRECT

    def __post_init__(self) -> None:
        for name in ("reading_id", "entity_id", "field", "statement"):
            if not _text(getattr(self, name)):
                raise CrossDrawingRefused(
                    "READING_INCOMPLETE", f"{name} is required.")
        validate_status(self.status)
        if self.applicability not in APPLICABILITY_VALUES:
            raise CrossDrawingRefused(
                "APPLICABILITY_INVALID",
                f"unknown applicability {self.applicability!r}.")
        if not self.sources:
            raise CrossDrawingRefused(
                "READING_WITHOUT_SOURCE", "a reading needs at least one source.")
        if any(not isinstance(source, GeometrySource) for source in self.sources):
            raise CrossDrawingRefused(
                "SOURCE_INVALID", "every reading source must be a GeometrySource.")
        if not any(
                source.drawing_number and source.page_number is not None
                for source in self.sources):
            raise CrossDrawingRefused(
                "READING_SOURCE_PROVENANCE_INCOMPLETE",
                "a reading needs at least one source with a drawing number and "
                "page number.")
        if self.status in (FACT, DERIVED):
            if self.value is None:
                raise CrossDrawingRefused(
                    "DECIDED_READING_WITHOUT_VALUE",
                    "a FACT/DERIVED reading must carry a value.")
        if self.status == DERIVED and not _text(self.calculation):
            raise CrossDrawingRefused(
                "DERIVED_READING_WITHOUT_CALCULATION",
                "a DERIVED reading must record its calculation.")
        if self.status == NOT_ESTABLISHED and self.value is not None:
            raise CrossDrawingRefused(
                "NOT_ESTABLISHED_WITH_VALUE",
                "a NOT_ESTABLISHED reading cannot carry a value.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "reading_id": self.reading_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "status": self.status,
            "sources": [source.as_dict() for source in self.sources],
            "statement": self.statement,
            "calculation": self.calculation,
            "inputs": list(self.inputs),
            "match_id": self.match_id,
            "applicability": self.applicability,
        }


@dataclasses.dataclass(frozen=True)
class FieldReadingResult:
    field: str
    status: str
    value: Any
    unit: str | None
    sources: tuple[GeometrySource, ...]
    decisive_reading_id: str | None
    inferences_preserved: tuple[EvidenceReading, ...] = ()
    facts_preserved: tuple[EvidenceReading, ...] = ()
    derived_support: tuple[EvidenceReading, ...] = ()
    absence_markers: tuple[EvidenceReading, ...] = ()
    conflicts: tuple[str, ...] = ()
    statement: str = ""
    inference_corroborates_fact: bool = False

    def __post_init__(self) -> None:
        validate_status(self.status)
        if self.status in DECIDED_STATUSES and not self.sources:
            raise CrossDrawingRefused(
                "DECIDED_FIELD_WITHOUT_SOURCE",
                "a decided field result needs a source.")

    @property
    def admitted(self) -> bool:
        return self.status in DECIDED_STATUSES and self.value is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "status": self.status,
            "value": self.value,
            "unit": self.unit,
            "admitted": self.admitted,
            "sources": [source.as_dict() for source in self.sources],
            "decisive_reading_id": self.decisive_reading_id,
            "inferences_preserved": [
                reading.as_mapping() for reading in self.inferences_preserved],
            "facts_preserved": [
                reading.as_mapping() for reading in self.facts_preserved],
            "derived_support": [
                reading.as_mapping() for reading in self.derived_support],
            "absence_markers": [
                reading.as_mapping() for reading in self.absence_markers],
            "conflicts": list(self.conflicts),
            "statement": self.statement,
            "inference_corroborates_fact": self.inference_corroborates_fact,
        }


@dataclasses.dataclass(frozen=True)
class Constraint:
    constraint_id: str
    kind: str
    target_field: str
    input_reading_ids: tuple[str, ...] = ()
    expression: str | None = None
    required: bool = True
    sources: tuple[GeometrySource, ...] = ()
    scope: str = SCOPE_MEMBER
    dimension_chain: DimensionChainRequest | None = None
    depends_on: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("constraint_id", "target_field"):
            if not _text(getattr(self, name)):
                raise CrossDrawingRefused(
                    "CONSTRAINT_INCOMPLETE", f"{name} is required.")
        if self.kind not in CONSTRAINT_KINDS:
            raise CrossDrawingRefused(
                "CONSTRAINT_KIND_INVALID", f"unknown constraint kind {self.kind!r}.")
        if self.scope not in CONSTRAINT_SCOPES:
            raise CrossDrawingRefused(
                "CONSTRAINT_SCOPE_INVALID", f"unknown scope {self.scope!r}.")
        if self.kind == CONSTRAINT_MEMBER_LENGTH and self.scope != SCOPE_MEMBER:
            raise CrossDrawingRefused(
                "MEMBER_LENGTH_REQUIRES_MEMBER_SCOPE",
                "a MEMBER_LENGTH constraint must use the MEMBER scope.")
        if self.kind == CONSTRAINT_GRID_SPAN and self.scope == SCOPE_MEMBER:
            raise CrossDrawingRefused(
                "GRID_SPAN_CANNOT_TARGET_MEMBER",
                "a GRID_SPAN is plan/project evidence and cannot use MEMBER scope.")
        if self.kind == CONSTRAINT_GRID_SPAN and self.target_field == "length":
            raise CrossDrawingRefused(
                "GRID_SPAN_IS_NOT_MEMBER_LENGTH",
                "a GRID_SPAN constraint cannot target a member length.")
        if (self.kind == CONSTRAINT_GRID_SPAN
                and self.dimension_chain is not None
                and self.dimension_chain.member_id):
            raise CrossDrawingRefused(
                "MEMBER_CHAIN_IS_NOT_GRID_SPAN",
                "a member-assigned dimension chain is not a plan-level grid span.")
        if self.kind == CONSTRAINT_SUM and self.dimension_chain is None:
            raise CrossDrawingRefused(
                "DIMENSION_CHAIN_REQUIRED",
                "a SUM constraint must reuse a DimensionChainRequest.")
        if (self.kind == CONSTRAINT_SUM
                and self.dimension_chain is not None):
            if self.scope == SCOPE_MEMBER and not self.dimension_chain.member_id:
                raise CrossDrawingRefused(
                    "PLAN_LEVEL_CHAIN_IS_NOT_MEMBER_LENGTH",
                    "a MEMBER-scope SUM cannot use a plan-level dimension chain.")
            if self.scope != SCOPE_MEMBER and self.dimension_chain.member_id:
                raise CrossDrawingRefused(
                    "MEMBER_CHAIN_REQUIRES_MEMBER_SCOPE",
                    "a member-assigned dimension chain cannot be used as a "
                    "plan/project constraint.")
        if (self.kind in (CONSTRAINT_SUM, CONSTRAINT_GRID_SPAN)
                and not self.sources):
            raise CrossDrawingRefused(
                "CONSTRAINT_SOURCES_REQUIRED",
                "a dimension-chain constraint must carry its admitted sources.")
        if (self.kind == CONSTRAINT_MEMBER_LENGTH
                and self.dimension_chain is not None
                and not self.sources):
            raise CrossDrawingRefused(
                "CONSTRAINT_SOURCES_REQUIRED",
                "a member-length chain constraint must carry its admitted "
                "sources.")
        if (self.kind == CONSTRAINT_MEMBER_LENGTH
                and self.dimension_chain is not None
                and not self.dimension_chain.member_id):
            raise CrossDrawingRefused(
                "PLAN_LEVEL_CHAIN_IS_NOT_MEMBER_LENGTH",
                "a plan-level dimension chain is not a member length.")
        if self.dimension_chain is not None and not isinstance(
                self.dimension_chain, DimensionChainRequest):
            raise CrossDrawingRefused(
                "DIMENSION_CHAIN_INVALID",
                "dimension_chain must be a DimensionChainRequest.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "constraint_id": self.constraint_id,
            "kind": self.kind,
            "target_field": self.target_field,
            "input_reading_ids": list(self.input_reading_ids),
            "expression": self.expression,
            "required": self.required,
            "sources": [source.as_dict() for source in self.sources],
            "scope": self.scope,
            "dimension_chain": (
                self.dimension_chain.as_mapping()
                if self.dimension_chain is not None else None),
            "depends_on": list(self.depends_on),
        }


@dataclasses.dataclass(frozen=True)
class ConflictRecord:
    conflict_id: str
    entity_id: str
    field: str
    values: tuple[tuple[Any, tuple[GeometrySource, ...]], ...]
    upstream_ids: tuple[str, ...]
    status: str
    required_resolution: str
    statement: str

    def __post_init__(self) -> None:
        validate_status(self.status)
        if self.status not in (CONFLICTED, ENGINEERING_APPROVAL_REQUIRED):
            raise CrossDrawingRefused(
                "CONFLICT_STATUS_INVALID",
                "a conflict record must be CONFLICTED or "
                "ENGINEERING_APPROVAL_REQUIRED.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "values": [
                {"value": value, "sources": [source.as_dict() for source in sources]}
                for value, sources in self.values],
            "upstream_ids": list(self.upstream_ids),
            "status": self.status,
            "required_resolution": self.required_resolution,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class MissingInformation:
    entity_id: str
    field: str
    reason: str
    required_evidence: str
    blocking: bool = True

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "field": self.field,
            "reason": self.reason,
            "required_evidence": self.required_evidence,
            "blocking": self.blocking,
        }


@dataclasses.dataclass(frozen=True)
class ConstraintResult:
    constraint_id: str
    entity_id: str
    target_field: str
    arithmetic_status: str
    applicability_status: str
    final_status: str
    value: Any
    unit: str | None
    calculation: str | None
    inputs: tuple[Any, ...]
    sources: tuple[GeometrySource, ...]
    conflicts: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    propagated_from: tuple[str, ...] = ()
    inferences_preserved: tuple[EvidenceReading, ...] = ()
    facts_preserved: tuple[EvidenceReading, ...] = ()
    statement: str = ""

    def __post_init__(self) -> None:
        if self.arithmetic_status not in ARITHMETIC_STATUSES:
            raise CrossDrawingRefused(
                "ARITHMETIC_STATUS_INVALID",
                f"unknown arithmetic status {self.arithmetic_status!r}.")
        validate_status(self.applicability_status)
        validate_status(self.final_status)
        if self.final_status in DECIDED_STATUSES and not self.sources:
            raise CrossDrawingRefused(
                "DECIDED_RESULT_WITHOUT_SOURCE",
                "a decided constraint result needs a source.")

    @property
    def admitted(self) -> bool:
        return self.final_status in DECIDED_STATUSES and self.value is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "constraint_id": self.constraint_id,
            "entity_id": self.entity_id,
            "target_field": self.target_field,
            "arithmetic_status": self.arithmetic_status,
            "applicability_status": self.applicability_status,
            "final_status": self.final_status,
            "admitted": self.admitted,
            "value": self.value,
            "unit": self.unit,
            "calculation": self.calculation,
            "inputs": list(self.inputs),
            "sources": [source.as_dict() for source in self.sources],
            "conflicts": list(self.conflicts),
            "missing": list(self.missing),
            "propagated_from": list(self.propagated_from),
            "inferences_preserved": [
                reading.as_mapping() for reading in self.inferences_preserved],
            "facts_preserved": [
                reading.as_mapping() for reading in self.facts_preserved],
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class CrossDrawingReconciliation:
    entity_id: str
    appearances: tuple[DrawingAppearance, ...]
    matches: tuple[EntityMatch, ...]
    readings: tuple[EvidenceReading, ...]
    constraint_results: tuple[ConstraintResult, ...]
    fields: tuple[GeometryField, ...]
    conflicts: tuple[ConflictRecord, ...]
    missing_information: tuple[MissingInformation, ...]
    notes: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-cross-drawing-constraint-1",
            "entity_id": self.entity_id,
            "appearances": [item.as_mapping() for item in self.appearances],
            "matches": [item.as_mapping() for item in self.matches],
            "readings": [item.as_mapping() for item in self.readings],
            "constraint_results": [
                item.as_mapping() for item in self.constraint_results],
            "fields": [item.as_dict() for item in self.fields],
            "conflicts": [item.as_mapping() for item in self.conflicts],
            "missing_information": [
                item.as_mapping() for item in self.missing_information],
            "notes": list(self.notes),
        }


# ======================================================================================
# Matching
# ======================================================================================
def _policy_for(basis: str) -> MatchPolicy:
    policy = DEFAULT_MATCH_POLICIES.get(basis)
    if policy is None:
        raise CrossDrawingRefused(
            "MATCH_POLICY_MISSING", f"no policy for match basis {basis!r}.")
    return policy


def _enforce_policy(appearance: DrawingAppearance) -> MatchPolicy:
    policy = _policy_for(appearance.basis)
    if appearance.status in (FACT, DERIVED):
        if _STATUS_PRECEDENCE[appearance.status] < _STATUS_PRECEDENCE[
                policy.max_evidence_status]:
            raise CrossDrawingRefused(
                "MATCH_POLICY_VIOLATION",
                f"{appearance.appearance_id}: basis {appearance.basis!r} cannot "
                f"claim evidence status {appearance.status!r}; maximum is "
                f"{policy.max_evidence_status!r}.")
    if (_MATCH_RANK[policy.max_match_status] < _MATCH_RANK[MATCH_SAME_ENTITY]
            and appearance.basis in (
                MATCH_SECTION_ONLY, MATCH_GRAPHICAL_PROXIMITY,
                MATCH_DETAIL_BUBBLE)):
        # These bases are explicitly relational; they may never be used to
        # claim a same-entity identity.
        if appearance.status in DECIDED_STATUSES:
            raise CrossDrawingRefused(
                "MATCH_POLICY_VIOLATION",
                f"{appearance.appearance_id}: {appearance.basis!r} cannot be a "
                "decided identity match.")
    return policy


def _component_match(
    appearances: Sequence[DrawingAppearance],
) -> EntityMatch:
    ordered = tuple(sorted(appearances, key=lambda item: item.appearance_id))
    bases = tuple(item.basis for item in ordered)
    match_rank = max(_MATCH_RANK[_policy_for(item.basis).max_match_status]
                     for item in ordered)
    # A conflicting appearance cannot produce a decided match.
    if any(item.status == CONFLICTED for item in ordered):
        match_status = MATCH_AMBIGUOUS
    else:
        match_status = next(
            status for status in MATCH_STATUSES
            if _MATCH_RANK[status] == match_rank)
    if match_rank == _MATCH_RANK[MATCH_RELATED] and all(
            item.basis in (MATCH_SECTION_ONLY, MATCH_GRAPHICAL_PROXIMITY,
                           MATCH_DETAIL_BUBBLE) for item in ordered):
        match_status = MATCH_RELATED
    # Evidence status: an explicit FACT is preserved; an additional INFERENCE is
    # preserved separately and is not treated as corroboration.
    statuses = tuple(item.status for item in ordered)
    if CONFLICTED in statuses:
        evidence_status = CONFLICTED
    elif ENGINEERING_APPROVAL_REQUIRED in statuses:
        evidence_status = ENGINEERING_APPROVAL_REQUIRED
    elif UNRESOLVED in statuses:
        evidence_status = UNRESOLVED
    elif FACT in statuses or DERIVED in statuses:
        evidence_status = FACT if FACT in statuses else DERIVED
    elif INFERENCE in statuses:
        evidence_status = INFERENCE
    else:
        evidence_status = NOT_ESTABLISHED
    if match_status == MATCH_RELATED and evidence_status in DECIDED_STATUSES:
        evidence_status = INFERENCE
    supporting = [
        item for item in ordered
        if item.status in (FACT, DERIVED)
        and _MATCH_RANK[_policy_for(item.basis).max_match_status]
        >= _MATCH_RANK[match_status]]
    confidence = max(
        (item for item in (supporting or ordered)),
        key=lambda item: _CONFIDENCE_RANK[
            _policy_for(item.basis).confidence])
    confidence_value = _policy_for(confidence.basis).confidence
    unresolved: list[str] = []
    if match_status in (MATCH_RELATED, MATCH_AMBIGUOUS, MATCH_UNRESOLVED):
        unresolved.append(
            f"match status {match_status} does not establish a same entity")
    if evidence_status not in DECIDED_STATUSES:
        unresolved.append(
            f"evidence status {evidence_status} is not a decided identity")
    if any(item.basis == MATCH_PLAN_LABEL for item in ordered):
        unresolved.append(
            "a plan label is an appearance, not a physical instance or quantity")
    if any(item.basis == MATCH_GRAPHICAL_PROXIMITY for item in ordered):
        unresolved.append(
            "visual proximity is never identity or a coordinate")
    if any(item.basis == MATCH_SECTION_ONLY for item in ordered):
        unresolved.append("a section match is never identity")
    # Physical instance and quantity are deliberately separate questions.
    if match_status == MATCH_SAME_FEATURE and evidence_status in DECIDED_STATUSES:
        instance_status = "FEATURE_BOUND"
    elif any(item.basis in (
            MATCH_EXPLICIT_PRINTED_REFERENCE, MATCH_DETAIL_CALLOUT,
            MATCH_LOCATION_AND_TYPE)
             for item in ordered) and evidence_status in DECIDED_STATUSES:
        instance_status = "ESTABLISHED"
    else:
        instance_status = "UNRESOLVED"
    quantity_status = "NOT_ESTABLISHED"
    entity_id = _text(ordered[0].printed_identity) or ordered[0].appearance_id
    sources = _unique_sources(
        tuple(source for item in ordered for source in (item.source,)))
    match_id = _identity(
        "XD-MATCH", entity_id, match_status, evidence_status,
        *[item.appearance_id for item in ordered])
    match_basis = max(
        bases,
        key=lambda basis: _MATCH_RANK[
            _policy_for(basis).max_match_status])
    return EntityMatch(
        match_id=match_id,
        entity_id=entity_id,
        appearance_ids=tuple(item.appearance_id for item in ordered),
        match_status=match_status,
        match_basis=match_basis,
        confidence=confidence_value,
        evidence_status=evidence_status,
        sources=sources,
        instance_status=instance_status,
        quantity_status=quantity_status,
        unresolved_conditions=tuple(dict.fromkeys(unresolved)),
        statement=(
            f"{len(ordered)} appearance(s) form {match_status}; evidence is "
            f"{evidence_status}; physical instance is {instance_status}; "
            "quantity is not established."),
    )


def match_appearances(
    appearances: Sequence[DrawingAppearance],
    *,
    registry: SourceRegistry | None = None,
) -> tuple[EntityMatch, ...]:
    """Build deterministic entity matches from explicit appearances.

    Matching is by printed identity and printed related identities only.  A
    section-only or graphical appearance is capped at RELATED/INFERENCE.
    """
    if not appearances:
        return ()
    ordered = tuple(sorted(appearances, key=lambda item: item.appearance_id))
    if len({item.appearance_id for item in ordered}) != len(ordered):
        raise CrossDrawingRefused(
            "DUPLICATE_APPEARANCE",
            "appearance ids must be unique within one match set.")
    policies = [_enforce_policy(item) for item in ordered]
    for item, policy in zip(ordered, policies):
        admit_source(item.source, registry=registry)
        if item.status in DECIDED_STATUSES and (
                _STATUS_PRECEDENCE[item.status]
                < _STATUS_PRECEDENCE[policy.max_evidence_status]):
            raise CrossDrawingRefused(
                "MATCH_POLICY_VIOLATION",
                f"{item.appearance_id}: {item.basis!r} cannot claim {item.status!r}.")
    by_key: dict[str, list[int]] = {}
    for index, item in enumerate(ordered):
        by_key.setdefault(item.identity_key, []).append(index)
    adjacency: dict[int, set[int]] = {index: set() for index in range(len(ordered))}
    for indices in by_key.values():
        for left in indices:
            for right in indices:
                if left != right:
                    adjacency[left].add(right)
    for index, item in enumerate(ordered):
        for related in item.related_printed_ids:
            key = re.sub(r"\s+", " ", related.strip()).casefold()
            for other in by_key.get(key, ()):
                if other != index:
                    adjacency[index].add(other)
                    adjacency[other].add(index)
    seen: set[int] = set()
    components: list[tuple[DrawingAppearance, ...]] = []
    for index in range(len(ordered)):
        if index in seen:
            continue
        stack = [index]
        component: list[int] = []
        seen.add(index)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbour in sorted(adjacency[node]):
                if neighbour not in seen:
                    seen.add(neighbour)
                    stack.append(neighbour)
        components.append(tuple(ordered[item] for item in sorted(component)))
    matches = [_component_match(component) for component in components]
    return tuple(sorted(matches, key=lambda item: item.match_id))


# ======================================================================================
# Field reading combination
# ======================================================================================
def _group_by_value(readings: Sequence[EvidenceReading]) -> list[list[EvidenceReading]]:
    groups: list[list[EvidenceReading]] = []
    for reading in sorted(readings, key=lambda item: item.reading_id):
        for group in groups:
            if _values_agree(group[0].value, reading.value):
                group.append(reading)
                break
        else:
            groups.append([reading])
    return groups


def combine_field_readings(
    field: str,
    readings: Sequence[EvidenceReading],
) -> FieldReadingResult:
    """Combine readings of one field without promoting an inference to FACT.

    FACT + INFERENCE (same value): the explicit FACT is preserved, the
    inference is preserved separately, and the inference is never counted as
    corroboration.  A genuine value disagreement is CONFLICTED.
    """
    if not _text(field):
        raise CrossDrawingRefused("FIELD_REQUIRED", "field is required.")
    if not readings:
        raise CrossDrawingRefused(
            "READINGS_REQUIRED", "at least one reading is required.")
    ordered = tuple(sorted(readings, key=lambda item: item.reading_id))
    if any(item.field != field for item in ordered):
        raise CrossDrawingRefused(
            "FIELD_MISMATCH", "all readings must be for the same field.")
    facts = tuple(item for item in ordered if item.status == FACT)
    derived = tuple(item for item in ordered if item.status == DERIVED)
    inferences = tuple(item for item in ordered if item.status == INFERENCE)
    conflicts = tuple(item for item in ordered if item.status == CONFLICTED)
    unresolved = tuple(item for item in ordered if item.status == UNRESOLVED)
    engineering = tuple(
        item for item in ordered
        if item.status == ENGINEERING_APPROVAL_REQUIRED)
    absences = tuple(item for item in ordered if item.status == NOT_ESTABLISHED)
    all_sources = _unique_sources(
        tuple(source for item in ordered for source in item.sources))

    def result(
        status: str, value: Any, decisive: EvidenceReading | None,
        *, conflict_statements: tuple[str, ...] = (),
        statement: str,
    ) -> FieldReadingResult:
        sources = _unique_sources(
            ((decisive.sources if decisive is not None else ()) + all_sources))
        return FieldReadingResult(
            field=field, status=status, value=value,
            unit=decisive.unit if decisive is not None else None,
            sources=sources,
            decisive_reading_id=(
                decisive.reading_id if decisive is not None else None),
            inferences_preserved=inferences,
            facts_preserved=facts,
            derived_support=derived,
            absence_markers=absences,
            conflicts=conflict_statements,
            statement=statement,
            inference_corroborates_fact=False)

    if conflicts or unresolved or engineering:
        status = (
            CONFLICTED if conflicts else
            ENGINEERING_APPROVAL_REQUIRED if engineering else UNRESOLVED)
        statements = tuple(
            f"{item.reading_id}: {item.status} — {item.statement}"
            for item in conflicts + engineering + unresolved)
        return result(
            status, None, ordered[0], conflict_statements=statements,
            statement=(
                "The field is not decided because at least one reading is "
                f"{status}."))

    if facts:
        fact_groups = _group_by_value(facts)
        if len(fact_groups) > 1:
            return result(
                CONFLICTED, None, facts[0],
                conflict_statements=tuple(
                    f"FACT {item.reading_id} = {item.value!r}"
                    for item in facts),
                statement="Explicit FACT readings disagree; no winner is chosen.")
        fact = facts[0]
        if inferences:
            for inference in inferences:
                if not _values_agree(fact.value, inference.value):
                    return result(
                        CONFLICTED, None, fact,
                        conflict_statements=(
                            f"FACT {fact.reading_id} = {fact.value!r}",
                            f"INFERENCE {inference.reading_id} = "
                            f"{inference.value!r}"),
                        statement=(
                            "An explicit FACT and an INFERENCE disagree; no "
                            "winner is chosen."))
        if derived:
            for item in derived:
                if not _values_agree(fact.value, item.value):
                    return result(
                        CONFLICTED, None, fact,
                        conflict_statements=(
                            f"FACT {fact.reading_id} = {fact.value!r}",
                            f"DERIVED {item.reading_id} = {item.value!r}"),
                        statement=(
                            "An explicit FACT and a DERIVED value disagree; no "
                            "winner is chosen."))
        return result(
            FACT, fact.value, fact,
            statement=(
                "The explicit FACT is preserved. Any INFERENCE is preserved "
                "separately and is not counted as corroboration."))

    if derived:
        derived_groups = _group_by_value(derived)
        if len(derived_groups) > 1:
            return result(
                CONFLICTED, None, derived[0],
                conflict_statements=tuple(
                    f"DERIVED {item.reading_id} = {item.value!r}"
                    for item in derived),
                statement="DERIVED readings disagree; no winner is chosen.")
        decisive = derived[0]
        if inferences:
            for inference in inferences:
                if not _values_agree(decisive.value, inference.value):
                    return result(
                        CONFLICTED, None, decisive,
                        conflict_statements=(
                            f"DERIVED {decisive.reading_id} = {decisive.value!r}",
                            f"INFERENCE {inference.reading_id} = "
                            f"{inference.value!r}"),
                        statement=(
                            "A DERIVED value and an INFERENCE disagree; no "
                            "winner is chosen."))
        return result(
            DERIVED, decisive.value, decisive,
            statement=(
                "The DERIVED value is preserved. Any INFERENCE is preserved "
                "separately and is not counted as corroboration."))

    if inferences:
        groups = _group_by_value(inferences)
        if len(groups) > 1:
            return result(
                CONFLICTED, None, inferences[0],
                conflict_statements=tuple(
                    f"INFERENCE {item.reading_id} = {item.value!r}"
                    for item in inferences),
                statement=(
                    "INFERENCE readings disagree; no value is chosen."))
        return result(
            INFERENCE, inferences[0].value, inferences[0],
            statement=(
                "All readings are INFERENCE. Agreement does not promote them "
                "to FACT or DERIVED."))

    return result(
        NOT_ESTABLISHED, None, None,
        statement="No decided or inferred reading exists for this field.")


# ======================================================================================
# Constraint evaluation
# ======================================================================================
def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _reading_map(readings: Sequence[EvidenceReading]) -> dict[str, EvidenceReading]:
    result: dict[str, EvidenceReading] = {}
    for reading in readings:
        if not isinstance(reading, EvidenceReading):
            raise CrossDrawingRefused(
                "READING_INVALID", "every reading must be an EvidenceReading.")
        if reading.reading_id in result:
            raise CrossDrawingRefused(
                "DUPLICATE_READING",
                f"reading id {reading.reading_id!r} is duplicated.")
        result[reading.reading_id] = reading
    return result


def _source_set(
    readings: Sequence[EvidenceReading],
    constraint: Constraint,
) -> tuple[GeometrySource, ...]:
    return _unique_sources(
        tuple(constraint.sources)
        + tuple(source for reading in readings for source in reading.sources))


def _result(
    constraint: Constraint, entity_id: str, *,
    arithmetic_status: str,
    applicability_status: str,
    value: Any,
    unit: str | None,
    calculation: str | None,
    inputs: tuple[Any, ...],
    sources: tuple[GeometrySource, ...],
    conflicts: tuple[str, ...] = (),
    missing: tuple[str, ...] = (),
    propagated_from: tuple[str, ...] = (),
    inferences_preserved: tuple[EvidenceReading, ...] = (),
    facts_preserved: tuple[EvidenceReading, ...] = (),
    statement: str,
) -> ConstraintResult:
    if arithmetic_status == ARITHMETIC_COMPLETE:
        baseline = (
            FACT if applicability_status == FACT and calculation is None
            else DERIVED)
    elif arithmetic_status == ARITHMETIC_CONFLICTED:
        baseline = CONFLICTED
    elif arithmetic_status == ARITHMETIC_AMBIGUOUS:
        baseline = UNRESOLVED
    else:
        baseline = NOT_ESTABLISHED
    final_status = _weaker(baseline, applicability_status)
    if final_status == DERIVED and not _text(calculation):
        calculation = statement
    return ConstraintResult(
        constraint_id=constraint.constraint_id,
        entity_id=entity_id,
        target_field=constraint.target_field,
        arithmetic_status=arithmetic_status,
        applicability_status=applicability_status,
        final_status=final_status,
        value=value,
        unit=unit,
        calculation=calculation,
        inputs=inputs,
        sources=sources,
        conflicts=conflicts,
        missing=missing,
        propagated_from=propagated_from,
        inferences_preserved=inferences_preserved,
        facts_preserved=facts_preserved,
        statement=statement)


def _applicability_for(
    readings: Sequence[EvidenceReading],
) -> str:
    if not readings:
        return FACT
    statuses = tuple(reading.status for reading in readings)
    if any(reading.applicability in (
            APPLICABILITY_INFERRED, APPLICABILITY_UNRESOLVED,
            APPLICABILITY_NOT_APPLICABLE) for reading in readings):
        if any(reading.applicability == APPLICABILITY_UNRESOLVED
               for reading in readings):
            return UNRESOLVED
        if any(reading.applicability == APPLICABILITY_NOT_APPLICABLE
               for reading in readings):
            return NOT_ESTABLISHED
        return _weaker(resolve_status(*statuses), INFERENCE)
    return resolve_status(*statuses)


def _effective_applicability(
    base_status: str,
    readings: Sequence[EvidenceReading],
) -> str:
    """Apply reading-level applicability without letting resolve_status erase an
    explicit FACT merely because a separately preserved INFERENCE exists."""
    if any(reading.applicability != APPLICABILITY_DIRECT for reading in readings):
        return _weaker(base_status, _applicability_for(readings))
    return base_status


def _combine_multi_field(
    target_field: str,
    readings: Sequence[EvidenceReading],
) -> FieldReadingResult:
    """Combine readings of different fields for a multi-input constraint."""
    ordered = tuple(sorted(readings, key=lambda item: item.reading_id))
    if not ordered:
        raise CrossDrawingRefused(
            "READINGS_REQUIRED", "at least one reading is required.")
    fields = {reading.field for reading in ordered}
    if len(fields) == 1:
        return combine_field_readings(next(iter(fields)), ordered)
    statuses = tuple(reading.status for reading in ordered)
    if CONFLICTED in statuses:
        status = CONFLICTED
    elif ENGINEERING_APPROVAL_REQUIRED in statuses:
        status = ENGINEERING_APPROVAL_REQUIRED
    elif UNRESOLVED in statuses:
        status = UNRESOLVED
    elif NOT_ESTABLISHED in statuses:
        status = NOT_ESTABLISHED
    else:
        status = resolve_status(*statuses)
    value = (
        tuple((reading.field, reading.value) for reading in ordered)
        if status in (FACT, DERIVED, INFERENCE) else None)
    sources = _unique_sources(
        tuple(source for reading in ordered for source in reading.sources))
    inferences = tuple(
        reading for reading in ordered if reading.status == INFERENCE)
    absences = tuple(
        reading for reading in ordered if reading.status == NOT_ESTABLISHED)
    conflicts = tuple(
        f"{reading.reading_id}: {reading.status} — {reading.statement}"
        for reading in ordered
        if reading.status in (
            CONFLICTED, ENGINEERING_APPROVAL_REQUIRED, UNRESOLVED))
    return FieldReadingResult(
        field=target_field,
        status=status,
        value=value,
        unit=None,
        sources=sources,
        decisive_reading_id=(
            ordered[0].reading_id if status in DECIDED_STATUSES else None),
        inferences_preserved=inferences,
        facts_preserved=tuple(
            reading for reading in ordered if reading.status == FACT),
        absence_markers=absences,
        conflicts=conflicts,
        statement=(
            "Multi-input evidence combined with the canonical status order; "
            "INFERENCE is preserved separately and is not counted as "
            "corroboration."),
        inference_corroborates_fact=False)


def _dependency_order(constraints: Sequence[Constraint]) -> tuple[Constraint, ...]:
    by_id = {item.constraint_id: item for item in constraints}
    if len(by_id) != len(constraints):
        raise CrossDrawingRefused(
            "DUPLICATE_CONSTRAINT",
            "constraint ids must be unique.")
    ordered: list[Constraint] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(constraint_id: str) -> None:
        if constraint_id in visited:
            return
        if constraint_id in visiting:
            raise CrossDrawingRefused(
                "CONSTRAINT_CYCLE", f"constraint cycle at {constraint_id!r}.")
        visiting.add(constraint_id)
        constraint = by_id[constraint_id]
        for dependency in sorted(constraint.depends_on):
            if dependency not in by_id:
                raise CrossDrawingRefused(
                    "UNKNOWN_DEPENDENCY",
                    f"{constraint_id!r} depends on unknown {dependency!r}.")
            visit(dependency)
        visiting.remove(constraint_id)
        visited.add(constraint_id)
        ordered.append(constraint)

    for constraint in sorted(constraints, key=lambda item: item.constraint_id):
        visit(constraint.constraint_id)
    return tuple(ordered)


def evaluate_constraints(
    readings: Sequence[EvidenceReading],
    constraints: Sequence[Constraint],
    *,
    entity_id: str | None = None,
    registry: SourceRegistry | None = None,
) -> tuple[ConstraintResult, ...]:
    """Evaluate the constraint graph deterministically.

    Constraints are evaluated in dependency order.  A dependency whose result
    is not decided propagates to the dependent constraint; a missing required
    input becomes NOT_ESTABLISHED with an explicit missing-information string.
    """
    reading_by_id = _reading_map(readings)
    for reading in reading_by_id.values():
        for source in reading.sources:
            admit_source(source, registry=registry)
    constraint_list = tuple(constraints)
    for constraint in constraint_list:
        if not isinstance(constraint, Constraint):
            raise CrossDrawingRefused(
                "CONSTRAINT_INVALID", "every constraint must be a Constraint.")
        for source in constraint.sources:
            admit_source(source, registry=registry)
        for reading_id in constraint.input_reading_ids:
            if reading_id not in reading_by_id:
                raise CrossDrawingRefused(
                    "UNKNOWN_READING",
                    f"{constraint.constraint_id!r} references unknown reading "
                    f"{reading_id!r}.")
    ordered = _dependency_order(constraint_list)
    results: dict[str, ConstraintResult] = {}
    # Per-constraint entity id: an explicit entity_id wins; otherwise the first
    # input reading's entity id is used; otherwise the target field.
    for constraint in ordered:
        input_readings = tuple(
            reading_by_id[reading_id]
            for reading_id in constraint.input_reading_ids)
        resolved_entity = (
            entity_id or (input_readings[0].entity_id if input_readings else None)
            or constraint.target_field)
        sources = _source_set(input_readings, constraint)
        upstream = tuple(
            results[dependency] for dependency in sorted(constraint.depends_on))
        bad_upstream = [
            result for result in upstream
            if result.final_status not in DECIDED_STATUSES]
        if bad_upstream:
            propagated_status = bad_upstream[0].final_status
            for result in bad_upstream[1:]:
                propagated_status = _weaker(propagated_status, result.final_status)
            results[constraint.constraint_id] = _result(
                constraint, resolved_entity,
                arithmetic_status=(
                    ARITHMETIC_CONFLICTED
                    if propagated_status == CONFLICTED
                    else ARITHMETIC_INCOMPLETE),
                applicability_status=propagated_status,
                value=None, unit=None, calculation=None,
                inputs=tuple(
                    (item.constraint_id, item.final_status)
                    for item in upstream),
                sources=sources,
                propagated_from=tuple(
                    item.constraint_id for item in bad_upstream),
                statement=(
                    f"Propagated {propagated_status} from "
                    f"{', '.join(item.constraint_id for item in bad_upstream)}."))
            continue

        statuses = tuple(reading.status for reading in input_readings)
        applicability = _applicability_for(input_readings)
        if any(status == CONFLICTED for status in statuses):
            results[constraint.constraint_id] = _result(
                constraint, resolved_entity,
                arithmetic_status=ARITHMETIC_CONFLICTED,
                applicability_status=CONFLICTED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                conflicts=tuple(
                    f"{reading.reading_id}: CONFLICTED" for reading in input_readings
                    if reading.status == CONFLICTED),
                statement="A required input is CONFLICTED; no winner is chosen.")
            continue
        if any(status == ENGINEERING_APPROVAL_REQUIRED for status in statuses):
            results[constraint.constraint_id] = _result(
                constraint, resolved_entity,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=ENGINEERING_APPROVAL_REQUIRED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=tuple(
                    f"{reading.reading_id}: engineering approval required"
                    for reading in input_readings
                    if reading.status == ENGINEERING_APPROVAL_REQUIRED),
                statement=(
                    "A required input needs an engineering decision; no value "
                    "is chosen."))
            continue
        if any(status == UNRESOLVED for status in statuses):
            results[constraint.constraint_id] = _result(
                constraint, resolved_entity,
                arithmetic_status=ARITHMETIC_AMBIGUOUS,
                applicability_status=UNRESOLVED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=tuple(
                    f"{reading.reading_id}: UNRESOLVED" for reading in input_readings
                    if reading.status == UNRESOLVED),
                statement="A required input is UNRESOLVED; no value is chosen.")
            continue
        missing_required = [
            reading for reading in input_readings
            if reading.status == NOT_ESTABLISHED]
        if constraint.required and missing_required:
            results[constraint.constraint_id] = _result(
                constraint, resolved_entity,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=tuple(
                    f"{reading.reading_id}: {reading.statement}"
                    for reading in missing_required),
                statement=(
                    "A required input is NOT_ESTABLISHED; no value is inferred."))
            continue

        try:
            result = _evaluate_one(
                constraint, resolved_entity, input_readings, sources,
                applicability, registry)
        except CrossDrawingRefused:
            raise
        results[constraint.constraint_id] = result
    return tuple(
        results[constraint.constraint_id]
        for constraint in sorted(constraint_list, key=lambda item: item.constraint_id))


def _evaluate_one(
    constraint: Constraint,
    entity_id: str,
    input_readings: Sequence[EvidenceReading],
    sources: tuple[GeometrySource, ...],
    applicability: str,
    registry: SourceRegistry | None = None,
) -> ConstraintResult:
    kind = constraint.kind
    if kind == CONSTRAINT_EQUAL:
        combined = combine_field_readings(
            constraint.target_field,
            tuple(input_readings)) if input_readings else None
        if combined is None:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None, inputs=(),
                sources=sources, missing=("no readings supplied",),
                statement="No readings were supplied.")
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, input_readings),
            value=combined.value,
            unit=combined.unit,
            calculation=None,
            inputs=tuple(reading.as_mapping() for reading in input_readings),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=combined.statement)

    if kind in (CONSTRAINT_DIFFERENCE, CONSTRAINT_LEVEL_DIFFERENCE):
        if len(input_readings) != 2:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=("exactly two readings are required",),
                statement="A difference needs exactly two readings.")
        left, right = input_readings
        left_value, right_value = _numeric(left.value), _numeric(right.value)
        if left_value is None or right_value is None:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_UNSUPPORTED,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=("both readings must be numeric",),
                statement="A difference needs two numeric readings.")
        difference = round(left_value - right_value, 9)
        calculation = (
            f"{left_value:g} mm - {right_value:g} mm = {difference:g} mm")
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=applicability,
            value=difference, unit="mm", calculation=calculation,
            inputs=(left_value, right_value, difference),
            sources=sources,
            statement=(
                f"{calculation}. Arithmetic is complete; applicability is "
                f"{applicability}."))

    if kind in (CONSTRAINT_SUM, CONSTRAINT_GRID_SPAN):
        chain = constraint.dimension_chain
        if chain is None:
            raise CrossDrawingRefused(
                "DIMENSION_CHAIN_REQUIRED",
                f"{constraint.constraint_id!r} requires a dimension chain.")
        chain_result = evaluate_dimension_chain(chain, registry=registry)
        chain_sources = tuple(
            source for source in constraint.sources)
        if chain_result.status == DIMENSION_STATUS_COMPLETE:
            value = chain_result.total_mm
            calculation = chain_result.statement
            classification = chain_result.classification
            base_applicability = (
                classification if classification in STATUSES else DERIVED)
            final_applicability = _weaker(base_applicability, applicability)
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_COMPLETE,
                applicability_status=final_applicability,
                value=value, unit="mm", calculation=calculation,
                inputs=tuple(
                    (step.segment_id, step.value_mm, step.cumulative_mm)
                    for step in chain_result.steps),
                sources=_unique_sources(chain_sources + sources),
                statement=(
                    f"{calculation} The chain is adopted only for its declared "
                    f"scope ({constraint.scope})."))
        arithmetic = {
            DIMENSION_STATUS_INCOMPLETE: ARITHMETIC_INCOMPLETE,
            DIMENSION_STATUS_CONFLICTED: ARITHMETIC_CONFLICTED,
            DIMENSION_STATUS_AMBIGUOUS: ARITHMETIC_AMBIGUOUS,
            DIMENSION_STATUS_UNSUPPORTED: ARITHMETIC_UNSUPPORTED,
        }[chain_result.status]
        return _result(
            constraint, entity_id,
            arithmetic_status=arithmetic,
            applicability_status=(
                CONFLICTED if arithmetic == ARITHMETIC_CONFLICTED
                else UNRESOLVED if arithmetic == ARITHMETIC_AMBIGUOUS
                else NOT_ESTABLISHED),
            value=chain_result.total_mm,
            unit="mm", calculation=chain_result.statement,
            inputs=tuple(
                (step.segment_id, step.value_mm, step.cumulative_mm)
                for step in chain_result.steps),
            sources=_unique_sources(chain_sources + sources),
            conflicts=chain_result.conflicts,
            missing=chain_result.missing + chain_result.unsupported,
            statement=chain_result.statement)

    if kind == CONSTRAINT_MEMBER_LENGTH:
        explicit = [
            reading for reading in input_readings
            if reading.field == constraint.target_field
            and reading.status in (FACT, DERIVED, INFERENCE)]
        if constraint.dimension_chain is not None:
            chain = constraint.dimension_chain
            chain_result = evaluate_dimension_chain(chain, registry=registry)
            if chain_result.status != DIMENSION_STATUS_COMPLETE:
                return _result(
                    constraint, entity_id,
                    arithmetic_status=ARITHMETIC_INCOMPLETE,
                    applicability_status=NOT_ESTABLISHED,
                    value=None, unit="mm", calculation=chain_result.statement,
                    inputs=tuple(
                        (step.segment_id, step.value_mm, step.cumulative_mm)
                        for step in chain_result.steps),
                    sources=_unique_sources(sources),
                    conflicts=chain_result.conflicts,
                    missing=chain_result.missing + chain_result.unsupported,
                    statement=(
                        "The member-assigned dimension chain is not complete; no "
                        "member length is established."))
            base = (
                INFERENCE if any(item.status == INFERENCE for item in input_readings)
                else _applicability_for(input_readings))
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_COMPLETE,
                applicability_status=base,
                value=chain_result.total_mm, unit="mm",
                calculation=chain_result.statement,
                inputs=tuple(
                    (step.segment_id, step.value_mm, step.cumulative_mm)
                    for step in chain_result.steps),
                sources=_unique_sources(sources),
                statement=(
                    "A complete member-assigned chain supplies the length; the "
                    "chain is not a plan-level grid span."))
        if not explicit:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None, inputs=(),
                sources=sources,
                missing=(
                    "an explicit member length or a complete member-assigned "
                    "dimension chain",),
                statement=(
                    "No explicit member length or member-assigned chain exists; "
                    "a plan-level grid chain is not a member length."))
        combined = combine_field_readings(
            constraint.target_field, tuple(explicit))
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, explicit),
            value=combined.value, unit=combined.unit, calculation=None,
            inputs=tuple(reading.as_mapping() for reading in explicit),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=combined.statement)

    if kind == CONSTRAINT_ORIENTATION:
        orientations = [
            reading for reading in input_readings
            if reading.field in ("orientation", "fabrication_orientation")]
        if not orientations:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None, inputs=(),
                sources=sources,
                missing=("an explicit fabrication orientation reading",),
                statement=(
                    "Graphical direction is not a fabrication orientation; no "
                    "orientation is established."))
        combined = _combine_multi_field(
            constraint.target_field, tuple(orientations))
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, orientations),
            value=combined.value, unit=None, calculation=None,
            inputs=tuple(reading.as_mapping() for reading in orientations),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=combined.statement)

    if kind == CONSTRAINT_MEMBERSHIP:
        combined = (
            _combine_multi_field(constraint.target_field, tuple(input_readings))
            if input_readings else None)
        if combined is None:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None, inputs=(),
                sources=sources,
                missing=("an explicit printed grouping/connection reading",),
                statement="No membership reading exists.")
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, input_readings),
            value=combined.value, unit=None, calculation=None,
            inputs=tuple(reading.as_mapping() for reading in input_readings),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=(
                combined.statement
                + " This is a relationship/design grouping, never a "
                  "fabrication assembly."))

    if kind == CONSTRAINT_APPLICABILITY:
        combined = (
            _combine_multi_field(constraint.target_field, tuple(input_readings))
            if input_readings else None)
        if combined is None:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None, inputs=(),
                sources=sources,
                missing=("an explicit entity binding",),
                statement="No applicability evidence exists.")
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, input_readings),
            value=combined.value, unit=None, calculation=None,
            inputs=tuple(reading.as_mapping() for reading in input_readings),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=combined.statement)

    if kind == CONSTRAINT_START_END:
        by_field = {reading.field: reading for reading in input_readings}
        required = (
            "grid_reference", "length", "orientation")
        missing = [field for field in required if field not in by_field]
        if missing:
            return _result(
                constraint, entity_id,
                arithmetic_status=ARITHMETIC_INCOMPLETE,
                applicability_status=NOT_ESTABLISHED,
                value=None, unit=None, calculation=None,
                inputs=tuple(reading.as_mapping() for reading in input_readings),
                sources=sources,
                missing=tuple(f"missing {field}" for field in missing),
                statement=(
                    "Start/end requires an explicit grid assignment, length and "
                    "orientation."))
        combined = _combine_multi_field(
            constraint.target_field, tuple(input_readings))
        calculation = "; ".join(
            f"{field}={by_field[field].value!r}" for field in required)
        return _result(
            constraint, entity_id,
            arithmetic_status=ARITHMETIC_COMPLETE,
            applicability_status=_effective_applicability(
                combined.status, input_readings),
            value=tuple(
                (field, by_field[field].value) for field in required),
            unit=None, calculation=calculation,
            inputs=tuple(reading.as_mapping() for reading in input_readings),
            sources=_unique_sources(combined.sources + sources),
            conflicts=combined.conflicts,
            inferences_preserved=combined.inferences_preserved,
            facts_preserved=combined.facts_preserved,
            statement=combined.statement)

    raise CrossDrawingRefused(
        "CONSTRAINT_KIND_UNSUPPORTED",
        f"constraint kind {kind!r} is not implemented in Slice 1.")


# ======================================================================================
# Reconciliation and output
# ======================================================================================
def to_geometry_fields(
    results: Sequence[ConstraintResult],
    *,
    entity_id: str | None = None,
) -> tuple[GeometryField, ...]:
    """Convert constraint results to the canonical GeometryField contract."""
    by_field: dict[str, ConstraintResult] = {}
    for result in sorted(results, key=lambda item: item.constraint_id):
        if not isinstance(result, ConstraintResult):
            raise CrossDrawingRefused(
                "RESULT_INVALID", "every result must be a ConstraintResult.")
        existing = by_field.get(result.target_field)
        if existing is None:
            by_field[result.target_field] = result
            continue
        if existing.final_status == result.final_status and _values_agree(
                existing.value, result.value):
            continue
        raise CrossDrawingRefused(
            "DUPLICATE_TARGET_FIELD",
            f"two constraints produce different results for "
            f"{result.target_field!r}; reconcile the readings first.")
    fields: list[GeometryField] = []
    for field in sorted(by_field):
        result = by_field[field]
        source = result.sources[0] if result.sources else None
        reason = result.statement
        if result.final_status == CONFLICTED and not result.conflicts:
            reason = reason or "conflicting readings"
        fields.append(GeometryField(
            entity_type="CROSS_DRAWING",
            entity_id=entity_id or result.entity_id,
            field=field,
            value=(
                None if result.final_status == NOT_ESTABLISHED
                else result.value),
            status=result.final_status,
            unit=result.unit,
            source=source,
            calculation=result.calculation,
            conflict_id=(
                f"XD-CONFLICT-{result.constraint_id}"
                if result.final_status == CONFLICTED else None),
            reason=reason,
            coordinates=None,
            candidates=tuple(
                reading.value
                for reading in (
                    result.facts_preserved + result.inferences_preserved)),
        ))
    return tuple(fields)


def reconcile_cross_drawing(
    entity_id: str,
    appearances: Sequence[DrawingAppearance],
    readings: Sequence[EvidenceReading],
    constraints: Sequence[Constraint],
    *,
    registry: SourceRegistry | None = None,
) -> CrossDrawingReconciliation:
    """Match appearances, evaluate constraints and return a traceable result."""
    if not _text(entity_id):
        raise CrossDrawingRefused("ENTITY_REQUIRED", "entity_id is required.")
    ordered_appearances = tuple(
        sorted(appearances, key=lambda item: item.appearance_id))
    ordered_readings = tuple(
        sorted(readings, key=lambda item: item.reading_id))
    ordered_constraints = tuple(
        sorted(constraints, key=lambda item: item.constraint_id))
    key = re.sub(r"\s+", " ", entity_id.strip()).casefold()
    represented = any(
        item.identity_key == key
        or key in {re.sub(r"\s+", " ", related.strip()).casefold()
                   for related in item.related_printed_ids}
        for item in ordered_appearances)
    if not represented:
        raise CrossDrawingRefused(
            "ENTITY_NOT_REPRESENTED",
            f"no appearance names entity {entity_id!r}.")
    for reading in ordered_readings:
        if reading.entity_id.casefold() != key:
            raise CrossDrawingRefused(
                "READING_ENTITY_MISMATCH",
                f"reading {reading.reading_id!r} belongs to "
                f"{reading.entity_id!r}, not {entity_id!r}.")
    matches = match_appearances(ordered_appearances, registry=registry)
    results = evaluate_constraints(
        ordered_readings, ordered_constraints, entity_id=entity_id,
        registry=registry)
    fields = to_geometry_fields(results, entity_id=entity_id)
    conflicts: list[ConflictRecord] = []
    missing: list[MissingInformation] = []
    for result in results:
        if result.final_status in (CONFLICTED, ENGINEERING_APPROVAL_REQUIRED):
            values = tuple(
                (reading.value, reading.sources)
                for reading in ordered_readings
                if result.target_field == reading.field)
            conflicts.append(ConflictRecord(
                conflict_id=_identity(
                    "XD-CONFLICT", entity_id, result.target_field,
                    result.constraint_id),
                entity_id=entity_id,
                field=result.target_field,
                values=values,
                upstream_ids=(result.constraint_id,),
                status=result.final_status,
                required_resolution=(
                    "Provide an explicit governing source or an engineering "
                    "decision; do not choose a winner."),
                statement=result.statement))
        for item in result.missing:
            missing.append(MissingInformation(
                entity_id=entity_id,
                field=result.target_field,
                reason=item,
                required_evidence=(
                    "the explicit source or decision named by the constraint"),
                blocking=True))
    return CrossDrawingReconciliation(
        entity_id=entity_id,
        appearances=ordered_appearances,
        matches=matches,
        readings=ordered_readings,
        constraint_results=results,
        fields=fields,
        conflicts=tuple(conflicts),
        missing_information=tuple(missing),
        notes=(
            "Matches are evidence-bearing; section and proximity never "
            "establish identity.",
            "Arithmetic completion is separate from applicability.",
            "INFERENCE is preserved separately and is never counted as "
            "corroborating FACT.",
            "Conflicts and missing information are preserved; no winner is "
            "chosen.",
            "No approval or fabrication permission is produced.",
        ))
