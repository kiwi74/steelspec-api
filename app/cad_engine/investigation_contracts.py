"""G1.6.1 — investigation contracts.

Immutable, deterministic contracts that let the existing specialist engines
communicate through a future investigation coordinator.  This module defines
vocabulary, identity, provenance and validation only.  It contains no engine
registry, no engine port, no coordinator and no investigation execution.

The evidence-status vocabulary is the existing
``app.cad_engine.field_evidence_status`` vocabulary.  The authority vocabulary
is the existing ``app.cad_engine.evidence_promotion`` vocabulary plus the
engine verification role.  Investigation outcomes are a separate vocabulary:
``EVIDENCE_EXHAUSTED`` is an outcome, never a field status.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)
from app.cad_engine.evidence_promotion import (
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_SUPERSEDED,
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
    validate_status,
)
from app.cad_engine.geometry_evidence import GeometrySource

__all__ = [
    "InvestigationRefused",
    "canonical_json",
    "identity",
    "EvidenceAddress",
    "EntityAlias",
    "InvestigationBudget",
    "EngineCapability",
    "InvestigationRequest",
    "Finding",
    "Challenge",
    "Contradiction",
    "Escalation",
    "InvestigationEvent",
    "FIELD_STATUSES",
    "INVESTIGATION_OUTCOMES",
    "AUTHORITY_CLASSES",
    "FINDING_AUTHORITY_CLASSES",
    "FABRICATOR_AUTHORITY_CLASSES",
    "AUTHORITY_VERIFICATION",
    "ALIAS_TYPES",
    "ALIAS_AUTHORITIES",
    "AUTO_MERGE_FORBIDDEN_ALIAS_TYPES",
    "REQUEST_REASONS",
    "CHALLENGE_BASES",
    "CHALLENGE_STATUSES",
    "CONTRADICTION_STATUSES",
    "ESCALATION_KINDS",
    "ESCALATION_STATUSES",
    "EVENT_KINDS",
    "OUTCOME_EVENT_KINDS",
    "ENTITY_TYPES",
    "EVIDENCE_INVENTORY_STATES",
    "PROJECT_SCHEMA",
]

PROJECT_SCHEMA = "steelspec-g1.6-project-model-1"

#: The canonical field-status vocabulary, re-exported from the existing module.
FIELD_STATUSES = STATUSES

#: Investigation outcomes are deliberately separate from field statuses.
INVESTIGATION_OUTCOMES = (
    "NOT_STARTED",
    "PENDING",
    "RESOLVED",
    "CONTRADICTED",
    "EVIDENCE_EXHAUSTED",
    "BUDGET_EXHAUSTED",
    "ESCALATED",
)

AUTHORITY_VERIFICATION = "VERIFICATION"
AUTHORITY_CLASSES = (
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_DERIVED,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_MISSING,
    AUTHORITY_CONFLICTED,
    AUTHORITY_SUPERSEDED,
    AUTHORITY_REFERRAL,
    AUTHORITY_VERIFICATION,
)
FABRICATOR_AUTHORITY_CLASSES = frozenset({
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
})
#: Findings are design/evidence claims.  A fabricator decision is an
#: Escalation kind, never a Finding that could update a design field.
FINDING_AUTHORITY_CLASSES = tuple(
    item for item in AUTHORITY_CLASSES
    if item not in FABRICATOR_AUTHORITY_CLASSES)

ALIAS_EXPLICIT_PRINTED = "EXPLICIT_PRINTED"
ALIAS_ENGINE_EVIDENCE = "ENGINE_EVIDENCE"
ALIAS_HUMAN_DECLARED = "HUMAN_DECLARED"
ALIAS_NOT_AUTHORISED = "NOT_AUTHORISED"
ALIAS_AUTHORITIES = (
    ALIAS_EXPLICIT_PRINTED,
    ALIAS_ENGINE_EVIDENCE,
    ALIAS_HUMAN_DECLARED,
    ALIAS_NOT_AUTHORISED,
)

ALIAS_PRINTED_MARK = "PRINTED_MARK"
ALIAS_MEMBER_ID = "MEMBER_ID"
ALIAS_FEATURE_ID = "FEATURE_ID"
ALIAS_PACKAGE_ID = "PACKAGE_ID"
ALIAS_CONNECTION_ID = "CONNECTION_ID"
ALIAS_OCCURRENCE_ID = "OCCURRENCE_ID"
ALIAS_LABEL = "LABEL"
ALIAS_SECTION_MATCH = "SECTION_MATCH"
ALIAS_GRAPHICAL_PROXIMITY = "GRAPHICAL_PROXIMITY"
ALIAS_REPEATED_APPEARANCE = "REPEATED_APPEARANCE"
ALIAS_TYPES = (
    ALIAS_PRINTED_MARK,
    ALIAS_MEMBER_ID,
    ALIAS_FEATURE_ID,
    ALIAS_PACKAGE_ID,
    ALIAS_CONNECTION_ID,
    ALIAS_OCCURRENCE_ID,
    ALIAS_LABEL,
    ALIAS_SECTION_MATCH,
    ALIAS_GRAPHICAL_PROXIMITY,
    ALIAS_REPEATED_APPEARANCE,
)
#: These alias kinds are evidence, never automatic identity authority.
AUTO_MERGE_FORBIDDEN_ALIAS_TYPES = frozenset({
    ALIAS_SECTION_MATCH,
    ALIAS_GRAPHICAL_PROXIMITY,
    ALIAS_REPEATED_APPEARANCE,
})
IDENTITY_ALIAS_TYPES = frozenset(ALIAS_TYPES) - AUTO_MERGE_FORBIDDEN_ALIAS_TYPES

REQUEST_MISSING = "MISSING"
REQUEST_CONFLICT = "CONFLICT"
REQUEST_CHALLENGE = "CHALLENGE"
REQUEST_DEPENDENCY = "DEPENDENCY"
REQUEST_NEW_EVIDENCE = "NEW_EVIDENCE"
REQUEST_HUMAN_DECISION = "HUMAN_DECISION"
REQUEST_REASONS = (
    REQUEST_MISSING,
    REQUEST_CONFLICT,
    REQUEST_CHALLENGE,
    REQUEST_DEPENDENCY,
    REQUEST_NEW_EVIDENCE,
    REQUEST_HUMAN_DECISION,
)

CHALLENGE_EVIDENCE = "EVIDENCE"
CHALLENGE_CALCULATION = "CALCULATION"
CHALLENGE_APPLICABILITY = "APPLICABILITY"
CHALLENGE_AUTHORITY = "AUTHORITY"
CHALLENGE_STALE = "STALE"
CHALLENGE_IDENTITY = "IDENTITY"
CHALLENGE_BASES = (
    CHALLENGE_EVIDENCE,
    CHALLENGE_CALCULATION,
    CHALLENGE_APPLICABILITY,
    CHALLENGE_AUTHORITY,
    CHALLENGE_STALE,
    CHALLENGE_IDENTITY,
)

CHALLENGE_OPEN = "OPEN"
CHALLENGE_UPHELD = "UPHELD"
CHALLENGE_REJECTED = "REJECTED"
CHALLENGE_ESCALATED = "ESCALATED"
CHALLENGE_STATUSES = (
    CHALLENGE_OPEN,
    CHALLENGE_UPHELD,
    CHALLENGE_REJECTED,
    CHALLENGE_ESCALATED,
)

CONTRADICTION_STATUSES = (CONFLICTED, ENGINEERING_APPROVAL_REQUIRED)

ESCALATION_DESIGN_FACT = "DESIGN_FACT"
ESCALATION_ENGINEERING_APPROVAL = "ENGINEERING_APPROVAL"
ESCALATION_FABRICATOR_DECISION = "FABRICATOR_DECISION"
ESCALATION_KINDS = (
    ESCALATION_DESIGN_FACT,
    ESCALATION_ENGINEERING_APPROVAL,
    ESCALATION_FABRICATOR_DECISION,
)
ESCALATION_OPEN = "OPEN"
ESCALATION_DECIDED = "DECIDED"
ESCALATION_WITHDRAWN = "WITHDRAWN"
ESCALATION_SUPERSEDED = "SUPERSEDED"
ESCALATION_STATUSES = (
    ESCALATION_OPEN,
    ESCALATION_DECIDED,
    ESCALATION_WITHDRAWN,
    ESCALATION_SUPERSEDED,
)

EVENT_REQUEST = "REQUEST"
EVENT_FINDING = "FINDING"
EVENT_CHALLENGE = "CHALLENGE"
EVENT_CONTRADICTION = "CONTRADICTION"
EVENT_ESCALATION = "ESCALATION"
EVENT_DECISION = "DECISION"
EVENT_SUPERSESSION = "SUPERSESSION"
EVENT_REVISION = "REVISION"
EVENT_OUTCOME = "OUTCOME"
EVENT_EVIDENCE_EXHAUSTED = "EVIDENCE_EXHAUSTED"
EVENT_BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
EVENT_RESOLVED = "RESOLVED"
EVENT_ESCALATED = "ESCALATED"
EVENT_KINDS = (
    EVENT_REQUEST,
    EVENT_FINDING,
    EVENT_CHALLENGE,
    EVENT_CONTRADICTION,
    EVENT_ESCALATION,
    EVENT_DECISION,
    EVENT_SUPERSESSION,
    EVENT_REVISION,
    EVENT_OUTCOME,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_BUDGET_EXHAUSTED,
    EVENT_RESOLVED,
    EVENT_ESCALATED,
)
OUTCOME_EVENT_KINDS = frozenset({
    EVENT_OUTCOME,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_BUDGET_EXHAUSTED,
    EVENT_RESOLVED,
    EVENT_ESCALATED,
})
_EXPECTED_OUTCOME_BY_EVENT = {
    EVENT_EVIDENCE_EXHAUSTED: "EVIDENCE_EXHAUSTED",
    EVENT_BUDGET_EXHAUSTED: "BUDGET_EXHAUSTED",
    EVENT_RESOLVED: "RESOLVED",
    EVENT_ESCALATED: "ESCALATED",
}

ENTITY_TYPES = (
    "PROJECT",
    "MEMBER",
    "FEATURE",
    "CONNECTION",
    "COMPONENT",
    "DETAIL",
    "GRID",
    "LEVEL",
    "ASSEMBLY",
)

EVIDENCE_EXAMINED = "EXAMINED"
EVIDENCE_UNEXAMINED = "UNEXAMINED"
EVIDENCE_NOT_PRESENT = "NOT_PRESENT"
EVIDENCE_INVENTORY_STATES = (
    EVIDENCE_EXAMINED,
    EVIDENCE_UNEXAMINED,
    EVIDENCE_NOT_PRESENT,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PROHIBITED_SOURCE_TOKENS = (
    "assy", "fab", "iso", "fabricat", "draughtsman",
    "a006-m30", "a006_m30", "a006/m30",
    "m30-production", "m30_production",
)


class InvestigationRefused(ValueError):
    """Raised when a contract would violate identity, authority or determinism."""

    def __init__(self, code: str, statement: str) -> None:
        self.code = code
        self.statement = statement
        super().__init__(f"{code}: {statement}")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    """Deterministic JSON used for ids and digests."""
    return json.dumps(
        _canonical(value), sort_keys=True, separators=(",", ":"), default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def identity(prefix: str, *parts: Any) -> str:
    """A deterministic content id with a stable, sorted payload."""
    if not _text(prefix):
        raise InvestigationRefused("ID_PREFIX_MISSING", "id prefix is required.")
    return f"{prefix}-{_digest(list(parts))[:20].upper()}"


def _unique_tuple(values: Sequence[Any], *, name: str) -> tuple[Any, ...]:
    result = tuple(values)
    if len(set(result)) != len(result):
        raise InvestigationRefused(
            "DUPLICATE_VALUE", f"{name} contains a duplicate value.")
    return result


def _validate_authority(value: str, *, allowed: Sequence[str], name: str) -> str:
    if value not in allowed:
        raise InvestigationRefused(
            "AUTHORITY_CLASS_INVALID",
            f"{name} {value!r} is not one of {list(allowed)}.")
    return value


@dataclasses.dataclass(frozen=True)
class EvidenceAddress:
    """One admitted design-evidence address.

    Identity is the content hash, not the filename.  Only design roles may be
    represented.  A location (page/detail/annotation/bbox/location reference)
    is required for a FACT-bearing address.
    """

    source_id: str
    file_name: str
    role: str
    content_sha256: str | None = None
    drawing_number: str | None = None
    revision: str | None = None
    page_number: int | None = None
    detail_reference: str | None = None
    annotation_reference: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    bbox_coordinate_system: str | None = None
    location_reference: str | None = None

    def __post_init__(self) -> None:
        for name in ("source_id", "file_name", "role"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "EVIDENCE_ADDRESS_INCOMPLETE", f"{name} is required.")
        if self.role not in DESIGN_SOURCE_ROLES:
            raise InvestigationRefused(
                "SOURCE_ROLE_NOT_ADMITTED",
                f"evidence role {self.role!r} is not a design role.")
        if self.content_sha256 is not None and not _SHA256.fullmatch(
                str(self.content_sha256).lower()):
            raise InvestigationRefused(
                "SOURCE_SHA_INVALID",
                "content_sha256 must be a lowercase 64-character digest.")
        if self.page_number is not None and (
                not isinstance(self.page_number, int)
                or isinstance(self.page_number, bool)
                or self.page_number < 1):
            raise InvestigationRefused(
                "EVIDENCE_PAGE_INVALID",
                "page_number must be a positive integer.")
        if self.bbox is not None:
            if not isinstance(self.bbox, (list, tuple)) or len(self.bbox) != 4:
                raise InvestigationRefused(
                    "EVIDENCE_BBOX_INVALID", "bbox must carry four numbers.")
            if not all(
                    isinstance(item, (int, float))
                    and not isinstance(item, bool) for item in self.bbox):
                raise InvestigationRefused(
                    "EVIDENCE_BBOX_INVALID", "bbox must carry finite numbers.")

    @property
    def has_location(self) -> bool:
        return bool(
            self.page_number is not None
            or self.detail_reference
            or self.annotation_reference
            or self.bbox
            or self.location_reference)

    @property
    def address_id(self) -> str:
        return identity("EA", self.as_mapping())

    def admit(
        self, *, registry: SourceRegistry | None = None,
    ) -> "EvidenceAddress":
        """Admit the address through the existing design-source registry."""
        reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
        if not isinstance(reg, SourceRegistry):
            raise InvestigationRefused(
                "SOURCE_REGISTRY_INVALID", "registry must be a SourceRegistry.")
        registered = reg.by_id(self.source_id)
        if registered is None:
            raise InvestigationRefused(
                "SOURCE_NOT_ADMITTED",
                f"source {self.source_id!r} is not registered.")
        blob = f"{self.source_id} {self.file_name}".lower()
        for token in _PROHIBITED_SOURCE_TOKENS:
            if token in blob:
                raise InvestigationRefused(
                    "PROHIBITED_SOURCE",
                    f"source {self.source_id!r} names a fabrication-side or "
                    f"prohibited source ({token}).")
        if not registered.generation_permitted:
            raise InvestigationRefused(
                "SOURCE_ROLE_NOT_ADMITTED",
                f"source {self.source_id!r} has generation role "
                f"{registered.role!r}; only design roles are admitted.")
        if self.role != registered.role or self.role not in DESIGN_SOURCE_ROLES:
            raise InvestigationRefused(
                "SOURCE_ROLE_MISMATCH",
                f"address role {self.role!r} does not match the registry role "
                f"{registered.role!r}.")
        if self.file_name != registered.file_name:
            raise InvestigationRefused(
                "SOURCE_IDENTITY_MISMATCH",
                f"address file {self.file_name!r} does not match the registry "
                f"file {registered.file_name!r}.")
        if not self.content_sha256:
            raise InvestigationRefused(
                "SOURCE_CONTENT_HASH_REQUIRED",
                "an admitted evidence address needs its content SHA-256.")
        if self.content_sha256.lower() != registered.content_sha256.lower():
            raise InvestigationRefused(
                "SOURCE_SHA_MISMATCH",
                "the address content SHA-256 does not match the registry.")
        if not self.has_location:
            raise InvestigationRefused(
                "EVIDENCE_LOCATION_MISSING",
                "an admitted evidence address needs a page, detail, annotation, "
                "bbox or location reference.")
        return self

    @classmethod
    def from_geometry_source(cls, source: GeometrySource) -> "EvidenceAddress":
        if not isinstance(source, GeometrySource):
            raise InvestigationRefused(
                "SOURCE_INVALID", "source must be a GeometrySource.")
        return cls(
            source_id=source.source_id,
            file_name=source.file_name,
            role=source.role,
            content_sha256=source.document_sha256,
            drawing_number=source.drawing_number,
            revision=source.revision,
            page_number=source.page_number,
            detail_reference=source.detail_reference,
            annotation_reference=source.annotation_reference,
            bbox=source.bbox)

    def to_geometry_source(self) -> GeometrySource:
        return GeometrySource(
            source_id=self.source_id,
            file_name=self.file_name,
            role=self.role,
            drawing_number=self.drawing_number,
            revision=self.revision,
            page_number=self.page_number,
            detail_reference=self.detail_reference,
            annotation_reference=self.annotation_reference,
            bbox=self.bbox,
            document_sha256=self.content_sha256)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "content_sha256": self.content_sha256,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "detail_reference": self.detail_reference,
            "annotation_reference": self.annotation_reference,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "bbox_coordinate_system": self.bbox_coordinate_system,
            "location_reference": self.location_reference,
        }


@dataclasses.dataclass(frozen=True)
class EntityAlias:
    """One explicit, traceable alias for a canonical entity.

    Section matches, graphical proximity and repeated appearances are
    observation aliases: they are retained but never grant merge authority.
    """

    entity_id: str
    alias_type: str
    alias_value: str
    authority: str
    authority_reference: str | None = None
    evidence: EvidenceAddress | None = None
    statement: str = ""

    def __post_init__(self) -> None:
        for name in ("entity_id", "alias_value", "statement"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "ALIAS_INCOMPLETE", f"{name} is required.")
        if self.alias_type not in ALIAS_TYPES:
            raise InvestigationRefused(
                "ALIAS_TYPE_INVALID",
                f"unknown alias type {self.alias_type!r}.")
        if self.authority not in ALIAS_AUTHORITIES:
            raise InvestigationRefused(
                "ALIAS_AUTHORITY_INVALID",
                f"unknown alias authority {self.authority!r}.")
        if self.evidence is not None and not isinstance(
                self.evidence, EvidenceAddress):
            raise InvestigationRefused(
                "ALIAS_EVIDENCE_INVALID",
                "alias evidence must be an EvidenceAddress.")
        if self.alias_type in AUTO_MERGE_FORBIDDEN_ALIAS_TYPES and (
                self.authority in (ALIAS_EXPLICIT_PRINTED,
                                   ALIAS_HUMAN_DECLARED)):
            raise InvestigationRefused(
                "AUTOMATIC_IDENTITY_MERGE_FORBIDDEN",
                f"{self.alias_type!r} is evidence, not identity authority; it "
                "cannot be an explicit/human merge alias.")
        if self.authority == ALIAS_EXPLICIT_PRINTED:
            if self.evidence is None:
                raise InvestigationRefused(
                    "ALIAS_EVIDENCE_REQUIRED",
                    "an explicit printed alias needs its evidence address.")
            self.evidence.admit()
        if self.authority == ALIAS_HUMAN_DECLARED and not _text(
                self.authority_reference):
            raise InvestigationRefused(
                "ALIAS_AUTHORITY_REFERENCE_REQUIRED",
                "a human-declared alias needs its decision/reference id.")

    @property
    def normalized_value(self) -> str:
        return re.sub(r"\s+", " ", self.alias_value.strip()).casefold()

    @property
    def merge_authorised(self) -> bool:
        return bool(
            self.alias_type in IDENTITY_ALIAS_TYPES
            and self.authority in (ALIAS_EXPLICIT_PRINTED,
                                   ALIAS_HUMAN_DECLARED))

    @property
    def alias_id(self) -> str:
        return identity(
            "XA", self.entity_id, self.alias_type, self.normalized_value,
            self.authority, self.authority_reference or "")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "alias_id": self.alias_id,
            "entity_id": self.entity_id,
            "alias_type": self.alias_type,
            "alias_value": self.alias_value,
            "normalized_value": self.normalized_value,
            "authority": self.authority,
            "authority_reference": self.authority_reference,
            "evidence": (
                self.evidence.as_mapping() if self.evidence else None),
            "merge_authorised": self.merge_authorised,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class InvestigationBudget:
    max_attempts_per_field: int = 3
    max_rounds: int = 3
    max_challenge_depth: int = 2
    max_requests_per_entity: int = 20
    max_total_requests: int = 200
    no_progress_threshold: int = 1

    def __post_init__(self) -> None:
        for name in (
                "max_attempts_per_field", "max_rounds", "max_challenge_depth",
                "max_requests_per_entity", "max_total_requests",
                "no_progress_threshold"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise InvestigationRefused(
                    "BUDGET_INVALID",
                    f"{name} must be a positive integer.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "max_attempts_per_field": self.max_attempts_per_field,
            "max_rounds": self.max_rounds,
            "max_challenge_depth": self.max_challenge_depth,
            "max_requests_per_entity": self.max_requests_per_entity,
            "max_total_requests": self.max_total_requests,
            "no_progress_threshold": self.no_progress_threshold,
        }


@dataclasses.dataclass(frozen=True)
class EngineCapability:
    engine_id: str
    engine_version: str
    entity_types: tuple[str, ...]
    fields: tuple[str, ...]
    request_kinds: tuple[str, ...]
    finding_kinds: tuple[str, ...]
    authority_class: str
    pure: bool = True
    deterministic: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        for name in ("entity_types", "fields", "request_kinds", "finding_kinds"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("engine_id", "engine_version"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "ENGINE_CAPABILITY_INCOMPLETE", f"{name} is required.")
        for name in ("entity_types", "fields", "request_kinds", "finding_kinds"):
            values = getattr(self, name)
            if not values:
                raise InvestigationRefused(
                    "ENGINE_CAPABILITY_INCOMPLETE", f"{name} is required.")
            for value in values:
                if not _text(value):
                    raise InvestigationRefused(
                        "ENGINE_CAPABILITY_INVALID",
                        f"{name} contains an empty value.")
            _unique_tuple(values, name=name)
        for value in self.entity_types:
            if value not in ENTITY_TYPES:
                raise InvestigationRefused(
                    "ENGINE_ENTITY_TYPE_INVALID",
                    f"unknown entity type {value!r}.")
        _validate_authority(
            self.authority_class, allowed=AUTHORITY_CLASSES,
            name="engine authority_class")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "engine_id": self.engine_id,
            "engine_version": self.engine_version,
            "entity_types": list(self.entity_types),
            "fields": list(self.fields),
            "request_kinds": list(self.request_kinds),
            "finding_kinds": list(self.finding_kinds),
            "authority_class": self.authority_class,
            "pure": self.pure,
            "deterministic": self.deterministic,
            "description": self.description,
        }


@dataclasses.dataclass(frozen=True)
class InvestigationRequest:
    project_id: str
    entity_id: str
    field: str
    question: str
    reason: str
    project_revision: int
    request_id: str = ""
    required_evidence: tuple[str, ...] = ()
    allowed_engine_ids: tuple[str, ...] = ()
    parent_request_id: str | None = None
    causation_ids: tuple[str, ...] = ()
    priority: int = 50
    budget: InvestigationBudget = dataclasses.field(
        default_factory=InvestigationBudget)

    def __post_init__(self) -> None:
        for name in (
                "required_evidence", "allowed_engine_ids", "causation_ids"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("project_id", "entity_id", "field", "question"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "REQUEST_INCOMPLETE", f"{name} is required.")
        if self.reason not in REQUEST_REASONS:
            raise InvestigationRefused(
                "REQUEST_REASON_INVALID",
                f"unknown request reason {self.reason!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "REQUEST_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if not isinstance(self.priority, int) or isinstance(
                self.priority, bool) or not 0 <= self.priority <= 100:
            raise InvestigationRefused(
                "REQUEST_PRIORITY_INVALID", "priority must be 0-100.")
        if not isinstance(self.budget, InvestigationBudget):
            raise InvestigationRefused(
                "REQUEST_BUDGET_INVALID",
                "budget must be an InvestigationBudget.")
        if self.parent_request_id is not None and not _text(
                self.parent_request_id):
            raise InvestigationRefused(
                "REQUEST_PARENT_INVALID", "parent_request_id must be non-empty.")
        if not self.request_id:
            object.__setattr__(self, "request_id", identity(
                "IR", self.project_id, self.entity_id, self.field,
                self.reason, self.project_revision, self.question,
                self.parent_request_id or "", self.causation_ids))
        if self.parent_request_id == self.request_id:
            raise InvestigationRefused(
                "REQUEST_SELF_PARENT", "a request cannot be its own parent.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "question": self.question,
            "reason": self.reason,
            "project_revision": self.project_revision,
            "required_evidence": list(self.required_evidence),
            "allowed_engine_ids": list(self.allowed_engine_ids),
            "parent_request_id": self.parent_request_id,
            "causation_ids": list(self.causation_ids),
            "priority": self.priority,
            "budget": self.budget.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class Finding:
    project_id: str
    entity_id: str
    field: str
    status: str
    authority_class: str
    engine_id: str
    engine_version: str
    project_revision: int
    value: Any = None
    unit: str | None = None
    request_id: str = ""
    finding_id: str = ""
    evidence: tuple[EvidenceAddress, ...] = ()
    claim_ids: tuple[str, ...] = ()
    input_finding_ids: tuple[str, ...] = ()
    calculation: str | None = None
    calculation_inputs: tuple[Any, ...] = ()
    conflicts: tuple[str, ...] = ()
    missing: str | None = None
    statement: str = ""
    supersedes: tuple[str, ...] = ()
    superseded_by: str | None = None
    applicability: str = "DIRECT"
    challengeable: bool = True

    def __post_init__(self) -> None:
        for name in (
                "evidence", "claim_ids", "input_finding_ids",
                "calculation_inputs", "conflicts", "supersedes"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in (
                "project_id", "entity_id", "field", "engine_id",
                "engine_version", "statement"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "FINDING_INCOMPLETE", f"{name} is required.")
        validate_status(self.status)
        _validate_authority(
            self.authority_class, allowed=FINDING_AUTHORITY_CLASSES,
            name="finding authority_class")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "FINDING_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if self.applicability not in (
                "DIRECT", "INFERRED", "UNRESOLVED", "NOT_APPLICABLE"):
            raise InvestigationRefused(
                "FINDING_APPLICABILITY_INVALID",
                f"unknown applicability {self.applicability!r}.")
        if any(not isinstance(item, EvidenceAddress) for item in self.evidence):
            raise InvestigationRefused(
                "FINDING_EVIDENCE_INVALID",
                "every finding evidence item must be an EvidenceAddress.")
        _unique_tuple(self.evidence, name="evidence")
        _unique_tuple(self.claim_ids, name="claim_ids")
        _unique_tuple(self.input_finding_ids, name="input_finding_ids")
        _unique_tuple(self.conflicts, name="conflicts")
        _unique_tuple(self.supersedes, name="supersedes")
        if self.superseded_by is not None and not _text(self.superseded_by):
            raise InvestigationRefused(
                "FINDING_SUPERSESSION_INVALID",
                "superseded_by must be a non-empty id when supplied.")
        if self.finding_id and self.finding_id in self.supersedes:
            raise InvestigationRefused(
                "FINDING_SELF_SUPERSESSION",
                "a finding cannot supersede itself.")
        if self.superseded_by == self.finding_id:
            raise InvestigationRefused(
                "FINDING_SELF_SUPERSESSION",
                "a finding cannot be superseded by itself.")
        if self.status == FACT:
            if self.value is None:
                raise InvestigationRefused(
                    "FACT_WITHOUT_VALUE", "a FACT finding needs a value.")
            if self.authority_class != AUTHORITY_SOURCE_SUPPORTED:
                raise InvestigationRefused(
                    "FACT_AUTHORITY_INVALID",
                    "a FACT finding needs source-supported authority.")
            if not self.evidence:
                raise InvestigationRefused(
                    "FACT_WITHOUT_SOURCE",
                    "a FACT finding needs an admitted evidence address.")
            for address in self.evidence:
                address.admit()
        if self.status == DERIVED:
            if self.value is None:
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_VALUE",
                    "a DERIVED finding needs a value.")
            if self.authority_class not in (
                    AUTHORITY_DERIVED, AUTHORITY_VERIFICATION):
                raise InvestigationRefused(
                    "DERIVED_AUTHORITY_INVALID",
                    "a DERIVED finding needs derived/verification authority.")
            if not _text(self.calculation):
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_CALCULATION",
                    "a DERIVED finding needs its calculation.")
            if not self.calculation_inputs and not self.input_finding_ids:
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_INPUTS",
                    "a DERIVED finding needs traceable calculation inputs.")
            if not self.evidence and not self.input_finding_ids:
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_PROVENANCE",
                    "a DERIVED finding needs evidence or input findings.")
        if self.status == NOT_ESTABLISHED and self.value is not None:
            raise InvestigationRefused(
                "NOT_ESTABLISHED_WITH_VALUE",
                "a NOT_ESTABLISHED finding cannot carry a value.")
        if self.status == CONFLICTED and not self.conflicts:
            raise InvestigationRefused(
                "CONFLICTED_WITHOUT_CONFLICT",
                "a CONFLICTED finding must name its conflicting readings.")
        if not self.finding_id:
            object.__setattr__(self, "finding_id", identity(
                "FD", self.project_id, self.entity_id, self.field,
                self.status, self.engine_id, self.engine_version,
                self.project_revision, self.value, self.unit,
                self.request_id, self.evidence, self.calculation,
                self.calculation_inputs, self.conflicts, self.statement))
        if self.finding_id in self.supersedes:
            raise InvestigationRefused(
                "FINDING_SELF_SUPERSESSION",
                "a finding cannot supersede itself.")
        if self.superseded_by == self.finding_id:
            raise InvestigationRefused(
                "FINDING_SELF_SUPERSESSION",
                "a finding cannot be superseded by itself.")

    @property
    def admitted(self) -> bool:
        return self.status in DECIDED_STATUSES and self.value is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "status": self.status,
            "authority_class": self.authority_class,
            "engine_id": self.engine_id,
            "engine_version": self.engine_version,
            "project_revision": self.project_revision,
            "value": self.value,
            "unit": self.unit,
            "request_id": self.request_id,
            "evidence": [item.as_mapping() for item in self.evidence],
            "claim_ids": list(self.claim_ids),
            "input_finding_ids": list(self.input_finding_ids),
            "calculation": self.calculation,
            "calculation_inputs": list(self.calculation_inputs),
            "conflicts": list(self.conflicts),
            "missing": self.missing,
            "statement": self.statement,
            "supersedes": list(self.supersedes),
            "superseded_by": self.superseded_by,
            "applicability": self.applicability,
            "challengeable": self.challengeable,
        }


@dataclasses.dataclass(frozen=True)
class Challenge:
    project_id: str
    target_finding_id: str
    challenger_engine_id: str
    challenger_engine_version: str
    project_revision: int
    basis: str
    statement: str
    evidence: tuple[EvidenceAddress, ...] = ()
    requested_reinvestigation: bool = True
    status: str = CHALLENGE_OPEN
    contradiction_id: str | None = None
    challenge_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "evidence", tuple(self.evidence))
        for name in (
                "project_id", "target_finding_id", "challenger_engine_id",
                "challenger_engine_version", "statement"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "CHALLENGE_INCOMPLETE", f"{name} is required.")
        if self.basis not in CHALLENGE_BASES:
            raise InvestigationRefused(
                "CHALLENGE_BASIS_INVALID",
                f"unknown challenge basis {self.basis!r}.")
        if self.status not in CHALLENGE_STATUSES:
            raise InvestigationRefused(
                "CHALLENGE_STATUS_INVALID",
                f"unknown challenge status {self.status!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "CHALLENGE_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if any(not isinstance(item, EvidenceAddress) for item in self.evidence):
            raise InvestigationRefused(
                "CHALLENGE_EVIDENCE_INVALID",
                "every challenge evidence item must be an EvidenceAddress.")
        if self.basis == CHALLENGE_EVIDENCE and not self.evidence:
            raise InvestigationRefused(
                "CHALLENGE_EVIDENCE_REQUIRED",
                "an EVIDENCE challenge needs evidence.")
        if not self.evidence and not _text(self.statement):
            raise InvestigationRefused(
                "CHALLENGE_WITHOUT_BASIS",
                "a challenge needs evidence or a stated defect.")
        if not self.challenge_id:
            object.__setattr__(self, "challenge_id", identity(
                "CH", self.project_id, self.target_finding_id,
                self.challenger_engine_id, self.challenger_engine_version,
                self.project_revision, self.basis, self.statement,
                self.evidence))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "challenge_id": self.challenge_id,
            "project_id": self.project_id,
            "target_finding_id": self.target_finding_id,
            "challenger_engine_id": self.challenger_engine_id,
            "challenger_engine_version": self.challenger_engine_version,
            "project_revision": self.project_revision,
            "basis": self.basis,
            "statement": self.statement,
            "evidence": [item.as_mapping() for item in self.evidence],
            "requested_reinvestigation": self.requested_reinvestigation,
            "status": self.status,
            "contradiction_id": self.contradiction_id,
        }


@dataclasses.dataclass(frozen=True)
class Contradiction:
    project_id: str
    entity_id: str
    field: str
    finding_ids: tuple[str, ...]
    status: str
    required_authority: str
    statement: str
    project_revision: int
    escalation_id: str | None = None
    contradiction_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "finding_ids", tuple(self.finding_ids))
        for name in ("project_id", "entity_id", "field", "statement"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "CONTRADICTION_INCOMPLETE", f"{name} is required.")
        if len(self.finding_ids) < 2:
            raise InvestigationRefused(
                "CONTRADICTION_FINDINGS_REQUIRED",
                "a contradiction needs at least two findings.")
        _unique_tuple(self.finding_ids, name="finding_ids")
        if self.status not in CONTRADICTION_STATUSES:
            raise InvestigationRefused(
                "CONTRADICTION_STATUS_INVALID",
                f"unknown contradiction status {self.status!r}.")
        _validate_authority(
            self.required_authority, allowed=AUTHORITY_CLASSES,
            name="contradiction required_authority")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "CONTRADICTION_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if not self.contradiction_id:
            object.__setattr__(self, "contradiction_id", identity(
                "CT", self.project_id, self.entity_id, self.field,
                self.finding_ids, self.status, self.project_revision))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "contradiction_id": self.contradiction_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "finding_ids": list(self.finding_ids),
            "status": self.status,
            "required_authority": self.required_authority,
            "statement": self.statement,
            "project_revision": self.project_revision,
            "escalation_id": self.escalation_id,
        }


@dataclasses.dataclass(frozen=True)
class Escalation:
    project_id: str
    kind: str
    affected_entities: tuple[str, ...]
    affected_fields: tuple[str, ...]
    why_blocking: str
    required_authority: str
    project_revision: int
    contradiction_ids: tuple[str, ...] = ()
    question_ids: tuple[str, ...] = ()
    task_ids: tuple[str, ...] = ()
    blocking: bool = True
    status: str = ESCALATION_OPEN
    decision_reference: str | None = None
    escalation_id: str = ""

    def __post_init__(self) -> None:
        for name in (
                "affected_entities", "affected_fields", "contradiction_ids",
                "question_ids", "task_ids"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("project_id", "why_blocking"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "ESCALATION_INCOMPLETE", f"{name} is required.")
        if self.kind not in ESCALATION_KINDS:
            raise InvestigationRefused(
                "ESCALATION_KIND_INVALID",
                f"unknown escalation kind {self.kind!r}.")
        if self.status not in ESCALATION_STATUSES:
            raise InvestigationRefused(
                "ESCALATION_STATUS_INVALID",
                f"unknown escalation status {self.status!r}.")
        _validate_authority(
            self.required_authority, allowed=AUTHORITY_CLASSES,
            name="escalation required_authority")
        if not self.affected_entities or not self.affected_fields:
            raise InvestigationRefused(
                "ESCALATION_SCOPE_REQUIRED",
                "an escalation needs affected entities and fields.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "ESCALATION_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if self.kind == ESCALATION_FABRICATOR_DECISION and (
                self.required_authority not in FABRICATOR_AUTHORITY_CLASSES):
            raise InvestigationRefused(
                "FABRICATOR_AUTHORITY_REQUIRED",
                "a fabricator decision escalation needs a fabricator authority "
                "class.")
        if self.kind != ESCALATION_FABRICATOR_DECISION and (
                self.required_authority in FABRICATOR_AUTHORITY_CLASSES):
            raise InvestigationRefused(
                "DESIGN_FACT_CANNOT_USE_FABRICATOR_AUTHORITY",
                "a design/engineering escalation cannot use a fabricator "
                "authority class.")
        if self.kind == ESCALATION_ENGINEERING_APPROVAL and (
                self.required_authority != AUTHORITY_ENGINEER_APPROVAL):
            raise InvestigationRefused(
                "ENGINEER_APPROVAL_AUTHORITY_REQUIRED",
                "an engineering-approval escalation needs formal engineer "
                "approval authority.")
        if self.kind == ESCALATION_DESIGN_FACT and self.required_authority not in (
                AUTHORITY_SOURCE_SUPPORTED,
                AUTHORITY_ENGINEER_CONFIRMATION,
                AUTHORITY_DESIGNER_CLARIFICATION,
                AUTHORITY_DERIVED,
                AUTHORITY_VERIFICATION):
            raise InvestigationRefused(
                "DESIGN_FACT_AUTHORITY_REQUIRED",
                "a design-fact escalation needs a design/derived/engineering "
                "confirmation authority.")
        if not self.escalation_id:
            object.__setattr__(self, "escalation_id", identity(
                "ES", self.project_id, self.kind, self.affected_entities,
                self.affected_fields, self.contradiction_ids,
                self.required_authority, self.project_revision))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "escalation_id": self.escalation_id,
            "project_id": self.project_id,
            "kind": self.kind,
            "affected_entities": list(self.affected_entities),
            "affected_fields": list(self.affected_fields),
            "why_blocking": self.why_blocking,
            "required_authority": self.required_authority,
            "project_revision": self.project_revision,
            "contradiction_ids": list(self.contradiction_ids),
            "question_ids": list(self.question_ids),
            "task_ids": list(self.task_ids),
            "blocking": self.blocking,
            "status": self.status,
            "decision_reference": self.decision_reference,
        }


@dataclasses.dataclass(frozen=True)
class InvestigationEvent:
    project_id: str
    project_revision: int
    sequence: int
    kind: str
    actor: str
    causation_ids: tuple[str, ...] = ()
    payload: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    payload_digest: str = ""
    event_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "causation_ids", tuple(self.causation_ids))
        for name in ("project_id", "actor"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "EVENT_INCOMPLETE", f"{name} is required.")
        if self.kind not in EVENT_KINDS:
            raise InvestigationRefused(
                "EVENT_KIND_INVALID", f"unknown event kind {self.kind!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "EVENT_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if not isinstance(self.sequence, int) or isinstance(
                self.sequence, bool) or self.sequence < 0:
            raise InvestigationRefused(
                "EVENT_SEQUENCE_INVALID", "sequence must be a non-negative integer.")
        if not isinstance(self.payload, Mapping):
            raise InvestigationRefused(
                "EVENT_PAYLOAD_INVALID", "payload must be a mapping.")
        payload = dict(self.payload)
        if self.kind in OUTCOME_EVENT_KINDS:
            outcome = payload.get("outcome")
            if self.kind == EVENT_OUTCOME:
                if outcome not in INVESTIGATION_OUTCOMES:
                    raise InvestigationRefused(
                        "EVENT_OUTCOME_INVALID",
                        f"unknown investigation outcome {outcome!r}.")
            else:
                expected = _EXPECTED_OUTCOME_BY_EVENT[self.kind]
                if outcome is not None and outcome != expected:
                    raise InvestigationRefused(
                        "EVENT_OUTCOME_INVALID",
                        f"{self.kind} must carry outcome {expected!r}, not "
                        f"{outcome!r}.")
                payload["outcome"] = expected
        object.__setattr__(self, "payload", MappingProxyType(payload))
        digest = _digest(payload)
        if self.payload_digest and self.payload_digest != digest:
            raise InvestigationRefused(
                "EVENT_PAYLOAD_DIGEST_MISMATCH",
                "payload_digest does not match the canonical payload.")
        object.__setattr__(self, "payload_digest", digest)
        if not self.event_id:
            object.__setattr__(self, "event_id", identity(
                "EV", self.project_id, self.project_revision, self.sequence,
                self.kind, self.actor, self.causation_ids, dict(self.payload)))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "project_id": self.project_id,
            "project_revision": self.project_revision,
            "sequence": self.sequence,
            "kind": self.kind,
            "actor": self.actor,
            "causation_ids": list(self.causation_ids),
            "payload": dict(self.payload),
            "payload_digest": self.payload_digest,
        }
