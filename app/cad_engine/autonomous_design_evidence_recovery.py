"""M13 — AUTONOMOUS DESIGN EVIDENCE RECOVERY AND MODEL CLOSURE.

WHAT THIS IS
============
A design-source-only recovery engine built on the existing M8-M12 evidence model. It reads
the admitted architectural/structural design captures and page-level visual readings,
reconciles them, and produces:

  * section observations for design members (including corrected OCR readings);
  * full plate/cleat outline closures where the printed designation or an explicit
    dimension chain supports all three dimensions;
  * component occurrence/separation evidence for repeated call-outs;
  * detail-to-member applicability evidence;
  * an augmented component inventory that the existing M8 package model consumes;
  * a structured recovery report and comparison with the M12 baseline.

THE AUTHORITY BOUNDARY
======================
Only sources registered in `a006_source_registry` with a DESIGN role may contribute. A
FAB/ASSY/ISO/GA/PFC-amendment source is refused before any value is read. No PDF is written,
no database or Storage call is made, and no fabrication readiness is claimed.

WHAT IS NEVER DONE
==================
  * a member length is not taken from a grid chain unless the chain is explicitly assigned
    to that member;
  * a bolt diameter is never used as a hole diameter;
  * the absence of a weld call-out is never treated as NO_WELD;
  * a repeated call-out is not silently collapsed into one physical component;
  * an OCR variant is not promoted to a fact merely because it appears plausible;
  * an inference is never promoted because it looks convenient.

THE TWO RECOVERY CHANNELS
=========================
1. CAPTURE-LINEAGE READINGS. The structural set has several capture runs. The authoritative
   reading per page is the latest parsed run; earlier readings remain in the lineage. The
   engine uses the corrected pages (S100-S103, S401) for schedule cells and detail labels.
2. PAGE-LEVEL VISUAL READINGS. A small, explicitly cited M13 evidence file records readings
   that the automated capture did not contain (for example a dimension chain in detail
   41/S101 and the 8 mm cleat thickness in detail 24/S101). Every reading carries the page,
   revision, detail, exact text and a page-image region reference.

Both channels produce the same `DesignObservation` shape, so reconciliation is uniform.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)
from app.cad_engine.a006_steel_schedule_readiness import (
    SECTION_STEEL,
    classify_steel_section,
)
from app.cad_engine.component_evidence import (
    APPROVAL_NOT_APPROVED,
    CLASS_NOT_STATED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    COMPONENT_EVIDENCE_SCHEMA,
    COMPONENT_EVIDENCE_VERSION,
    WELD_STATUS_REQUIRED,
    ComponentEvidence,
    ComponentIdentity,
    ComponentEvidenceRefused,
    ComponentSource,
    EvidenceValue,
    FieldSource,
    WeldEvidence,
    admit_operational_record,
    assess_fabrication_ready,
    assess_geometry,
    assess_review_drawing,
    missing_evidence,
    record_fingerprint,
    validate_evidence,
)
from app.cad_engine.design_component_inventory import (
    DesignComponentInventory,
    InventoryComponent,
    PACKAGE_STATUS_BLOCKED,
)
from app.cad_engine.design_evidence_reconciliation import (
    ComponentRecovery,
    ReconciliationSource,
    load_component_recoveries,
)
from app.cad_engine.member_geometry_evidence import (
    FIELD_SECTION,
    KIND_SECTION,
    CLASS_FACT,
    CLASS_DERIVED,
    CLASS_INFERENCE,
    CLASS_NOT_ESTABLISHED,
    CLASS_UNRESOLVED,
    GeometryObservation,
    GeometrySource,
)
from app.cad_engine.source_address import SourceAddress

__all__ = [
    "AUTONOMOUS_EVIDENCE_SCHEMA",
    "AUTONOMOUS_EVIDENCE_VERSION",
    "RECOVERY_REPORT_SCHEMA",
    "CONFIDENCE_HIGH",
    "CONFIDENCE_MEDIUM",
    "CONFIDENCE_LOW",
    "CONFIDENCE_UNRESOLVED",
    "SUBJECT_MEMBER",
    "SUBJECT_COMPONENT",
    "SUBJECT_CONNECTION",
    "KIND_MEMBER_SECTION",
    "KIND_COMPONENT_OUTLINE",
    "KIND_COMPONENT_FASTENER",
    "KIND_COMPONENT_WELD",
    "KIND_COMPONENT_HOLES",
    "KIND_CONNECTION_APPLICABILITY",
    "RECOVERY_REFUSED_SCHEMA",
    "RECOVERY_REFUSED_SOURCE_ROLE",
    "RECOVERY_REFUSED_PROVENANCE",
    "RECOVERY_REFUSED_CONFIDENCE",
    "RECOVERY_REFUSED_DUPLICATE",
    "RECOVERY_REFUSED_VALUE",
    "AutonomousEvidenceRefused",
    "RecoverySource",
    "PageRegion",
    "DimensionChain",
    "DesignObservation",
    "RecoveryConflict",
    "MemberClosure",
    "ComponentClosure",
    "ConnectionClosure",
    "RecoveryResult",
    "parse_autonomous_evidence",
    "load_autonomous_evidence",
    "load_authoritative_structural_pages",
    "derive_member_section_observations",
    "derive_component_observations",
    "derive_connection_observations",
    "reconcile_observations",
    "to_millimetres",
    "recover_design_evidence",
    "geometry_observations_for_package",
    "augment_component_inventory",
    "component_recovery_records",
    "build_recovery_report",
]

AUTONOMOUS_EVIDENCE_SCHEMA = "steelspec-autonomous-design-evidence-1"
AUTONOMOUS_EVIDENCE_VERSION = "1.0.0"
RECOVERY_REPORT_SCHEMA = "steelspec-autonomous-design-evidence-recovery-report-1"

CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_MEDIUM = "MEDIUM"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_UNRESOLVED = "UNRESOLVED"
CONFIDENCES = (
    CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW, CONFIDENCE_UNRESOLVED)
CLASSIFICATIONS = (
    CLASS_FACT, CLASS_DERIVED, CLASS_INFERENCE, CLASS_UNRESOLVED,
    CLASS_NOT_ESTABLISHED, "ENGINEERING_APPROVAL_REQUIRED")

SUBJECT_MEMBER = "MEMBER"
SUBJECT_COMPONENT = "COMPONENT"
SUBJECT_CONNECTION = "CONNECTION"
SUBJECT_TYPES = (SUBJECT_MEMBER, SUBJECT_COMPONENT, SUBJECT_CONNECTION)

KIND_MEMBER_SECTION = "MEMBER_SECTION"
KIND_COMPONENT_OUTLINE = "COMPONENT_OUTLINE"
KIND_COMPONENT_FASTENER = "COMPONENT_FASTENER"
KIND_COMPONENT_WELD = "COMPONENT_WELD"
KIND_COMPONENT_HOLES = "COMPONENT_HOLES"
KIND_CONNECTION_APPLICABILITY = "CONNECTION_APPLICABILITY"
KINDS = (
    KIND_MEMBER_SECTION, KIND_COMPONENT_OUTLINE, KIND_COMPONENT_FASTENER,
    KIND_COMPONENT_WELD, KIND_COMPONENT_HOLES, KIND_CONNECTION_APPLICABILITY)

RECOVERY_REFUSED_SCHEMA = "M13_RECOVERY_REFUSED_SCHEMA"
RECOVERY_REFUSED_SOURCE_ROLE = "M13_RECOVERY_REFUSED_SOURCE_ROLE"
RECOVERY_REFUSED_PROVENANCE = "M13_RECOVERY_REFUSED_PROVENANCE"
RECOVERY_REFUSED_CONFIDENCE = "M13_RECOVERY_REFUSED_CONFIDENCE"
RECOVERY_REFUSED_DUPLICATE = "M13_RECOVERY_REFUSED_DUPLICATE"
RECOVERY_REFUSED_VALUE = "M13_RECOVERY_REFUSED_VALUE"

_SHA256 = re.compile(r"[0-9a-f]{64}")
_DETAIL = re.compile(r"\b\d{1,3}/[A-Za-z]\d{2,4}\b")


class AutonomousEvidenceRefused(ValueError):
    """A recovered observation cannot be admitted to the design evidence model."""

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


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


#: Design drawings in this set are dimensioned in millimetres. The engine accepts a small,
#: explicit unit vocabulary and converts to mm; it never guesses a unit.
_UNIT_TO_MM = {
    "mm": 1.0,
    "millimetre": 1.0,
    "millimeter": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "inch": 25.4,
}


def to_millimetres(value: Any, unit: str | None) -> float:
    """Convert an explicit dimension to millimetres; an unknown unit is refused."""
    number = _positive_number(value)
    if number is None:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_VALUE, "a dimension must be a positive finite number.")
    key = (unit or "mm").strip().lower()
    factor = _UNIT_TO_MM.get(key)
    if factor is None:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_VALUE,
            f"unit {unit!r} is not in the explicit unit vocabulary "
            f"{sorted(_UNIT_TO_MM)}; no conversion is guessed.")
    return float(number) * factor


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ======================================================================================
# Observation model
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class RecoverySource:
    """One admitted design page, with content identity and exact address."""

    source_id: str
    file_name: str
    role: str
    drawing_number: str | None
    page_number: int
    revision: str | None
    citation: str
    content_sha256: str
    page_count: int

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
            "content_sha256": self.content_sha256,
            "page_count": self.page_count,
            "citation_complete": self.complete,
        }


@dataclasses.dataclass(frozen=True)
class PageRegion:
    """A page-image region reference. Coordinates are in the rendered page-image pixels."""

    x: int
    y: int
    width: int
    height: int
    coordinate_space: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "x": self.x, "y": self.y,
            "width": self.width, "height": self.height,
            "coordinate_space": self.coordinate_space,
        }


@dataclasses.dataclass(frozen=True)
class DimensionChain:
    """A complete or incomplete printed dimension chain, with its arithmetic."""

    axis: str
    segments_mm: tuple[float | int, ...]
    complete: bool
    calculation: str | None = None

    @property
    def total_mm(self) -> float | int | None:
        if not self.complete or not self.segments_mm:
            return None
        if any(_positive_number(item) is None for item in self.segments_mm):
            return None
        return sum(self.segments_mm)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "axis": self.axis,
            "segments_mm": list(self.segments_mm),
            "total_mm": self.total_mm,
            "complete": self.complete,
            "calculation": self.calculation,
        }


@dataclasses.dataclass(frozen=True)
class DesignObservation:
    """One recovered value with complete provenance and an explicit evidence class."""

    observation_id: str
    subject_type: str
    subject_id: str
    field: str
    kind: str
    raw_value: Any
    normalized_value: Any
    unit: str | None
    classification: str
    confidence: str
    source: RecoverySource
    evidence_text: str
    detail_reference: str | None = None
    schedule_reference: str | None = None
    location_reference: str | None = None
    region: PageRegion | None = None
    dimension_chain: DimensionChain | None = None
    calculation: str | None = None
    related_subject: str | None = None
    component_ids: tuple[str, ...] = ()
    proposed_component_id: str | None = None
    new_component_role: str | None = None
    precedence: int = 1
    note: str | None = None
    capture_file: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "field": self.field,
            "kind": self.kind,
            "raw_value": self.raw_value,
            "normalized_value": self.normalized_value,
            "unit": self.unit,
            "classification": self.classification,
            "confidence": self.confidence,
            "source": self.source.as_mapping(),
            "evidence_text": self.evidence_text,
            "detail_reference": self.detail_reference,
            "schedule_reference": self.schedule_reference,
            "location_reference": self.location_reference,
            "region": self.region.as_mapping() if self.region else None,
            "dimension_chain": (
                self.dimension_chain.as_mapping() if self.dimension_chain else None),
            "calculation": self.calculation,
            "related_subject": self.related_subject,
            "component_ids": list(self.component_ids),
            "proposed_component_id": self.proposed_component_id,
            "new_component_role": self.new_component_role,
            "precedence": self.precedence,
            "note": self.note,
            "capture_file": self.capture_file,
        }


@dataclasses.dataclass(frozen=True)
class RecoveryConflict:
    conflict_id: str
    subject_type: str
    subject_id: str
    field: str
    observations: tuple[str, ...]
    values: tuple[Any, ...]
    statement: str
    resolution: str = CLASS_UNRESOLVED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "field": self.field,
            "observations": list(self.observations),
            "values": list(self.values),
            "statement": self.statement,
            "resolution": self.resolution,
        }


@dataclasses.dataclass(frozen=True)
class MemberClosure:
    mark: str
    section: Any
    section_classification: str
    section_sources: tuple[str, ...]
    section_statement: str
    length_mm: Any = None
    quantity: Any = None
    grade: Any = None
    grid_reference: Any = None
    level: Any = None
    start: Any = None
    end: Any = None
    orientation: Any = None
    status: str = CLASS_UNRESOLVED
    missing: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "section_classification": self.section_classification,
            "section_sources": list(self.section_sources),
            "section_statement": self.section_statement,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "grade": self.grade,
            "grid_reference": self.grid_reference,
            "level": self.level,
            "start": self.start,
            "end": self.end,
            "orientation": self.orientation,
            "status": self.status,
            "missing": list(self.missing),
        }


@dataclasses.dataclass(frozen=True)
class ComponentClosure:
    component_id: str
    detail_reference: str | None
    component_role: str
    plate_type: str
    is_new: bool
    outline_length_mm: Any
    outline_width_mm: Any
    outline_thickness_mm: Any
    holes: Mapping[str, Any] | None
    fasteners: tuple[dict[str, Any], ...]
    welds: tuple[dict[str, Any], ...]
    outline_classification: str
    outline_sources: tuple[str, ...]
    outline_statement: str
    dimension_chain: DimensionChain | None
    occurrence_status: str
    source: RecoverySource
    observations: tuple[str, ...]
    missing: tuple[str, ...] = ()

    @property
    def complete_outline(self) -> bool:
        return all(
            _positive_number(value) is not None
            for value in (
                self.outline_length_mm, self.outline_width_mm,
                self.outline_thickness_mm))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "detail_reference": self.detail_reference,
            "component_role": self.component_role,
            "plate_type": self.plate_type,
            "is_new": self.is_new,
            "outline_length_mm": self.outline_length_mm,
            "outline_width_mm": self.outline_width_mm,
            "outline_thickness_mm": self.outline_thickness_mm,
            "complete_outline": self.complete_outline,
            "holes": dict(self.holes) if self.holes else None,
            "fasteners": [dict(item) for item in self.fasteners],
            "welds": [dict(item) for item in self.welds],
            "outline_classification": self.outline_classification,
            "outline_sources": list(self.outline_sources),
            "outline_statement": self.outline_statement,
            "dimension_chain": (
                self.dimension_chain.as_mapping() if self.dimension_chain else None),
            "occurrence_status": self.occurrence_status,
            "source": self.source.as_mapping(),
            "observations": list(self.observations),
            "missing": list(self.missing),
        }


@dataclasses.dataclass(frozen=True)
class ConnectionClosure:
    detail_reference: str
    member_marks: tuple[str, ...]
    classification: str
    confidence: str
    statement: str
    source: RecoverySource
    observations: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "member_marks": list(self.member_marks),
            "classification": self.classification,
            "confidence": self.confidence,
            "statement": self.statement,
            "source": self.source.as_mapping(),
            "observations": list(self.observations),
        }


# ======================================================================================
# Parsing and validation
# ======================================================================================
def _source(
    value: Any, registry: SourceRegistry, *, where: str,
) -> RecoverySource:
    if not isinstance(value, Mapping):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE, f"{where}: source must be an object.")
    source_id = _text(value.get("source_id"))
    if source_id is None:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE, f"{where}: source_id is required.")
    registered = registry.by_id(source_id)
    if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SOURCE_ROLE,
            f"{where}: {source_id!r} is not an admitted DESIGN source; only the original "
            "architectural/structural design drawings may contribute.")
    page = value.get("page_number")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE, f"{where}: page_number must be positive.")
    if page > registered.page_count:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE,
            f"{where}: page {page} does not exist in {registered.file_name} "
            f"({registered.page_count} pages).")
    citation = _text(value.get("citation"))
    if citation is None:
        drawing = _text(value.get("drawing_number")) or "UNSTATED DRAWING"
        revision = _text(value.get("revision")) or "UNSTATED REV"
        citation = f"{registered.file_name} {drawing} page {page} rev {revision}"
    return RecoverySource(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        drawing_number=_text(value.get("drawing_number")),
        page_number=page,
        revision=_text(value.get("revision")),
        citation=citation,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
    )


def _region(value: Any, where: str) -> PageRegion | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE, f"{where}: region must be an object or null.")
    numbers = []
    for name in ("x", "y", "width", "height"):
        item = value.get(name)
        if isinstance(item, bool) or not isinstance(item, int) or item < 0:
            raise AutonomousEvidenceRefused(
                RECOVERY_REFUSED_PROVENANCE,
                f"{where}: region.{name} must be a non-negative whole number.")
        numbers.append(item)
    space = _text(value.get("coordinate_space")) or "PAGE_PIXELS"
    return PageRegion(*numbers, coordinate_space=space)


def _dimension_chain(value: Any, where: str) -> DimensionChain | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE, f"{where}: dimension_chain must be an object.")
    segments = value.get("segments_mm")
    if not isinstance(segments, Sequence) or isinstance(segments, (str, bytes)):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_VALUE, f"{where}: dimension_chain.segments_mm must be a list.")
    if not segments:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_VALUE,
            f"{where}: a dimension chain needs at least one segment.")
    unit = _text(value.get("unit")) or "mm"
    parsed = tuple(to_millimetres(item, unit) for item in segments)
    complete = bool(value.get("complete", True))
    calculation = _text(value.get("calculation"))
    if complete and calculation is None:
        calculation = " + ".join(str(item) for item in parsed) + f" = {sum(parsed)} mm"
    return DimensionChain(
        axis=_text(value.get("axis")) or "UNSTATED",
        segments_mm=parsed,
        complete=complete,
        calculation=calculation,
    )


def _observation(
    value: Any, registry: SourceRegistry, *, index: int,
) -> DesignObservation:
    where = f"observation[{index}]"
    if not isinstance(value, Mapping):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA, f"{where} must be an object.")
    observation_id = _text(value.get("observation_id"))
    subject_type = _text(value.get("subject_type"))
    subject_id = _text(value.get("subject_id"))
    field = _text(value.get("field"))
    kind = _text(value.get("kind"))
    classification = _text(value.get("classification"))
    confidence = _text(value.get("confidence"))
    evidence_text = _text(value.get("evidence_text"))
    if evidence_text is None:
        raw_text = value.get("raw_value")
        if isinstance(raw_text, str) and raw_text.strip():
            evidence_text = raw_text.strip()
    for name, item in (
            ("observation_id", observation_id), ("subject_type", subject_type),
            ("subject_id", subject_id), ("field", field), ("kind", kind),
            ("classification", classification), ("confidence", confidence),
            ("evidence_text", evidence_text)):
        if item is None:
            raise AutonomousEvidenceRefused(
                RECOVERY_REFUSED_SCHEMA, f"{where}: {name} is required.")
    if subject_type not in SUBJECT_TYPES:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA,
            f"{where}: subject_type must be one of {list(SUBJECT_TYPES)}.")
    if kind not in KINDS:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA,
            f"{where}: kind must be one of {list(KINDS)}.")
    if classification not in CLASSIFICATIONS:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA,
            f"{where}: classification must be one of {list(CLASSIFICATIONS)}.")
    if confidence not in CONFIDENCES:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_CONFIDENCE,
            f"{where}: confidence must be one of {list(CONFIDENCES)}.")
    if classification == CLASS_FACT and confidence != CONFIDENCE_HIGH:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_CONFIDENCE,
            f"{where}: a FACT needs HIGH confidence; a MEDIUM/LOW reading is never "
            "promoted to a fact.")
    if classification in (CLASS_UNRESOLVED, CLASS_NOT_ESTABLISHED) \
            and value.get("normalized_value") is not None:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_VALUE,
            f"{where}: {classification} cannot carry a normalized value.")
    component_ids = value.get("component_ids") or ()
    if not isinstance(component_ids, Sequence) or isinstance(
            component_ids, (str, bytes)) or not all(
            isinstance(item, str) and item.strip() for item in component_ids):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA,
            f"{where}: component_ids must be a list of non-empty strings.")
    source = _source(value.get("source"), registry, where=where)
    if classification in (CLASS_FACT, CLASS_DERIVED) and not source.complete:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_PROVENANCE,
            f"{where}: a {classification} needs a complete drawing number and revision.")
    precedence = value.get("precedence", 1)
    if isinstance(precedence, bool) or not isinstance(precedence, int) or precedence < 1:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA, f"{where}: precedence must be a positive integer.")
    return DesignObservation(
        observation_id=observation_id,
        subject_type=subject_type,
        subject_id=subject_id,
        field=field,
        kind=kind,
        raw_value=value.get("raw_value"),
        normalized_value=value.get("normalized_value"),
        unit=_text(value.get("unit")),
        classification=classification,
        confidence=confidence,
        source=source,
        evidence_text=evidence_text,
        detail_reference=_text(value.get("detail_reference")),
        schedule_reference=_text(value.get("schedule_reference")),
        location_reference=_text(value.get("location_reference")),
        region=_region(value.get("region"), where),
        dimension_chain=_dimension_chain(value.get("dimension_chain"), where),
        calculation=_text(value.get("calculation")),
        related_subject=_text(value.get("related_subject")),
        component_ids=tuple(component_ids),
        proposed_component_id=_text(value.get("proposed_component_id")),
        new_component_role=_text(value.get("new_component_role")),
        precedence=precedence,
        note=_text(value.get("note")),
        capture_file=_text(value.get("capture_file")),
    )


def parse_autonomous_evidence(
    value: Mapping[str, Any], *, registry: SourceRegistry | None = None,
) -> tuple[DesignObservation, ...]:
    """Parse and validate an M13 visual/derived observation document."""
    if not isinstance(value, Mapping):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA, "autonomous evidence must be an object.")
    if value.get("schema") != AUTONOMOUS_EVIDENCE_SCHEMA:
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA,
            f"schema {value.get('schema')!r} is not {AUTONOMOUS_EVIDENCE_SCHEMA!r}.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    raw = value.get("observations") or ()
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SCHEMA, "observations must be a list.")
    observations: list[DesignObservation] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        observation = _observation(item, reg, index=index)
        if observation.observation_id in seen:
            raise AutonomousEvidenceRefused(
                RECOVERY_REFUSED_DUPLICATE,
                f"observation_id {observation.observation_id!r} appears more than once.")
        seen.add(observation.observation_id)
        observations.append(observation)
    return tuple(observations)


def load_autonomous_evidence(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[DesignObservation, ...]:
    return parse_autonomous_evidence(
        json.loads(Path(path).read_text(encoding="utf-8")), registry=registry)


# ======================================================================================
# Capture-lineage extraction
# ======================================================================================
def load_authoritative_structural_pages(
    capture_dir: str | Path,
) -> dict[int, dict[str, Any]]:
    """The latest parsed structural capture per page, with its capture file recorded.

    The correction files are separate capture runs, not edits. Later runs supersede earlier
    runs for the same page; the earlier readings remain on disk and are recorded in the
    lineage. A page that never parsed stays represented as parse-failed.
    """
    root = Path(capture_dir)
    base = root / "38958_structural_page_extractions.json"
    if not base.is_file():
        raise FileNotFoundError(str(base))
    runs = [base]
    for number in range(1, 20):
        candidate = root / f"38958_structural_page_extractions_correction{number}.json"
        if candidate.is_file():
            runs.append(candidate)
    chosen: dict[int, dict[str, Any]] = {}
    for run in runs:
        payload = json.loads(run.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise AutonomousEvidenceRefused(
                RECOVERY_REFUSED_SCHEMA,
                f"{run.name}: a structural capture run must be a list of pages.")
        for page in payload:
            if not isinstance(page, Mapping):
                continue
            number = page.get("page_number")
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                continue
            if page.get("parse_failed"):
                # A parsed reading always outranks an unparsed one; an unparsed page is
                # retained only when no parsed reading of that page exists.
                if number not in chosen or chosen[number].get("parse_failed"):
                    chosen[number] = {**dict(page), "_capture_file": run.name}
                continue
            chosen[number] = {**dict(page), "_capture_file": run.name}
    return chosen


def _source_from_page(
    page: Mapping[str, Any], registry: SourceRegistry, *, drawing_number: str | None,
) -> RecoverySource:
    from app.cad_engine.a006_source_registry import STRUCTURAL_DESIGN_SOURCE_ID

    registered = registry.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
    if registered is None:  # pragma: no cover - the default registry is static
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SOURCE_ROLE, "the structural design source is not registered.")
    number = page.get("page_number")
    revision = _text(page.get("revision"))
    drawing = _text(drawing_number) or _text(page.get("drawing_number"))
    citation = (
        f"{registered.file_name} {drawing or 'UNSTATED DRAWING'} page {number} "
        f"rev {revision or 'UNSTATED REV'}")
    return RecoverySource(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        drawing_number=drawing,
        page_number=int(number),
        revision=revision,
        citation=citation,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
    )


def _schedule_for(page: Mapping[str, Any]) -> str:
    title = str(page.get("drawing_title") or "").upper()
    if "COLUMN" in title or "FOUNDATION" in title:
        return "COLUMN SCHEDULE"
    return "BEAM SCHEDULE"


_STRUCTURAL_MARK = re.compile(r"^(?:(?:B|C)\d+|CJ\d+)$")


def derive_member_section_observations(
    pages: Mapping[int, Mapping[str, Any]],
    *,
    registry: SourceRegistry | None = None,
    included_marks: Sequence[str] | None = None,
) -> tuple[DesignObservation, ...]:
    """Read member section cells from the authoritative structural schedules.

    Only a steel-classified section is promoted. A non-steel/composite designation is
    recorded as an unresolved observation (the existing member classification is preserved);
    it is never used to reclassify or remove a member.
    """
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    grouped: dict[str, list[tuple[str, RecoverySource, str]]] = {}
    for number in sorted(pages):
        page = pages[number]
        source = _source_from_page(
            page, reg, drawing_number=_text(page.get("drawing_number")))
        schedule = _schedule_for(page)
        detail_sheet = "STEEL DETAILS" in str(
            page.get("drawing_title") or "").upper()
        for member in page.get("raw_members") or ():
            if not isinstance(member, Mapping):
                continue
            mark = _text(member.get("mark"))
            section = _text(member.get("section"))
            detail_reference = _text(member.get("detail_reference"))
            if mark is None or section is None:
                continue
            if included_marks is not None:
                if mark not in included_marks:
                    continue
            elif not _STRUCTURAL_MARK.fullmatch(mark.upper()):
                continue
            # Only schedule rows, not detail-sheet prose labels, establish a member section.
            if schedule not in ("BEAM SCHEDULE", "COLUMN SCHEDULE"):
                continue
            if detail_sheet:
                member_schedule = "STEEL DETAILS SHEET"
            else:
                member_schedule = (
                    "COLUMN SCHEDULE"
                    if mark.upper().startswith("C") else
                    "BEAM SCHEDULE"
                    if mark.upper().startswith("B") else schedule)
            grouped.setdefault(mark, []).append(
                (section, source, member_schedule, detail_sheet, detail_reference))

    observations: list[DesignObservation] = []
    for mark, readings in sorted(grouped.items()):
        distinct = []
        for section, _, _, _, _ in readings:
            if section not in distinct:
                distinct.append(section)
        steel_states = {
            section: classify_steel_section(section).state for section in distinct}
        for index, (section, source, schedule, is_detail, detail_ref) in enumerate(
                readings, start=1):
            steel = steel_states[section] == SECTION_STEEL
            classification = CLASS_FACT if steel else CLASS_UNRESOLVED
            observations.append(DesignObservation(
                observation_id=(
                    f"m13-{source.drawing_number or 'S'}-{source.page_number}-"
                    f"{mark}-section-{index:02d}"),
                subject_type=SUBJECT_MEMBER,
                subject_id=mark,
                field=FIELD_SECTION,
                kind=KIND_MEMBER_SECTION,
                raw_value=section,
                normalized_value=section if steel else None,
                unit=None,
                classification=classification,
                confidence=CONFIDENCE_HIGH if steel else CONFIDENCE_UNRESOLVED,
                source=source,
                detail_reference=detail_ref,
                evidence_text=(
                    f"{source.citation} detail-sheet member label {mark} prints "
                    f"{section!r}."
                    if is_detail else
                    f"{source.citation} {schedule} cell {mark} prints "
                    f"{section!r}."),
                schedule_reference=schedule,
                location_reference=(
                    f"{source.drawing_number} page {source.page_number} "
                    f"{schedule} "
                    f"{'member label' if is_detail else 'cell'} {mark}"),
                capture_file=pages[source.page_number].get("_capture_file"),
                note=(
                    "Steel section read from a corrected detail-sheet member label."
                    if steel and is_detail else
                    "Steel section read from the corrected structural schedule."
                    if steel else
                    "Printed designation is not classified as structural steel; the "
                    "existing member classification is preserved and this reading is not "
                    "promoted."),
            ))
    return tuple(observations)


# ======================================================================================
# Component extraction from M6B recoveries and visual readings
# ======================================================================================
_PLATE_WORDS = (
    "PL", "PLATE", "CLEAT", "END PL", "BASE PL", "TOP PLATE", "CAP PL",
    "STIFFENER", "FLAT BAR",
)


def _looks_like_plate_designation(text: str) -> bool:
    upper = text.upper()
    return any(word in upper for word in _PLATE_WORDS)


def _full_outline_from_dims(dims: Sequence[Any]) -> dict[str, Any] | None:
    if len(dims) != 3:
        return None
    length, width, thickness = dims
    if any(_positive_number(item) is None for item in (length, width, thickness)):
        return None
    return {
        "length_mm": length,
        "width_mm": width,
        "thickness_mm": thickness,
    }


#: Stable SteelSpec identities for additional components that M6A recovered without an
#: M4 component id. The suffix continues the existing detail/page identity sequence.
_NEW_COMPONENT_ID_OVERRIDES = {
    "38/S101": "SS-38-S101-P12-02",   # 38/S101 already has the B15 250x10 plate as -01
}


def _proposed_component_id(
    detail: str | None, page_number: int, index: int,
    *, subject: str | None = None,
) -> str | None:
    if detail is None:
        return None
    if detail in _NEW_COMPONENT_ID_OVERRIDES:
        return _NEW_COMPONENT_ID_OVERRIDES[detail]
    return f"SS-{detail.replace('/', '-')}-P{page_number:02d}-{index:02d}"


def _recovery_source(recovery: ComponentRecovery) -> RecoverySource:
    source = recovery.source
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source.source_id)
    if registered is None:  # pragma: no cover - validated by the loader
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SOURCE_ROLE,
            f"{recovery.recovery_id}: source is no longer registered.")
    return RecoverySource(
        source_id=source.source_id,
        file_name=source.file_name,
        role=registered.role,
        drawing_number=source.drawing_number,
        page_number=source.page_number,
        revision=source.revision,
        citation=source.citation,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
    )


def derive_component_observations(
    recoveries: Sequence[ComponentRecovery],
    *,
    visual_observations: Sequence[DesignObservation] = (),
) -> tuple[DesignObservation, ...]:
    """Turn the M6B component readings into M13 observations.

    A complete three-dimension plate/cleat designation produces an outline closure. Two
    dimensions are recorded as incomplete; the missing dimension is never inferred. M13
    visual observations may supersede a capture reading (higher precedence).
    """
    observations: list[DesignObservation] = []
    for recovery in recoveries:
        if recovery.subject_type not in (
                "EXISTING_COMPONENT", "ADDITIONAL_COMPONENT"):
            # ADDITIONAL_EVIDENCE is evidence, not an automatic component.
            continue
        recovered = recovery.recovered_evidence or {}
        if len(recovery.component_ids) > 1:
            # A detail that prints more than one component is not split by guesswork here;
            # its per-component readings are supplied explicitly by the visual channel.
            continue
        if isinstance(recovered.get("components"), Sequence) \
                and not isinstance(recovered.get("components"), (str, bytes)):
            # A grouped detail (for example 38/S101's B15/B16/B17 group) is read per
            # component in the visual channel.
            continue
        printed = str(recovered.get("printed_text") or "")
        dims = tuple(recovered.get("dimensions_as_printed") or ())
        source = _recovery_source(recovery)
        detail = recovery.subject
        component_ids = tuple(recovery.component_ids)
        role = (
            "CLEAT" if "CLEAT" in printed.upper()
            else "END_PLATE" if "END PL" in printed.upper()
            else "PLATE")
        proposed = None
        if not component_ids:
            proposed = _proposed_component_id(
                _detail_from_text(detail), source.page_number, 1)
        subject_id = component_ids[0] if component_ids else (proposed or detail)
        if _looks_like_plate_designation(printed) and dims:
            outline = _full_outline_from_dims(dims)
            if outline is not None:
                observations.append(DesignObservation(
                    observation_id=f"m13-capture-{recovery.recovery_id}-outline",
                    subject_type=SUBJECT_COMPONENT,
                    subject_id=subject_id,
                    field="outline",
                    kind=KIND_COMPONENT_OUTLINE,
                    raw_value=printed,
                    normalized_value=outline,
                    unit="mm",
                    classification=CLASS_FACT,
                    confidence=CONFIDENCE_HIGH,
                    source=source,
                    evidence_text=printed,
                    detail_reference=_detail_from_text(detail),
                    component_ids=component_ids,
                    proposed_component_id=proposed,
                    new_component_role=role,
                    location_reference=(
                        f"{source.drawing_number} page {source.page_number} detail {detail}"),
                    capture_file=recovery.recovery_id,
                    note=(
                        "Three printed dimensions; length/width axis is the printed "
                        "designation order and is not separately labelled."),
                ))
            else:
                observations.append(DesignObservation(
                    observation_id=f"m13-capture-{recovery.recovery_id}-outline-incomplete",
                    subject_type=SUBJECT_COMPONENT,
                    subject_id=subject_id,
                    field="outline",
                    kind=KIND_COMPONENT_OUTLINE,
                    raw_value=printed,
                    normalized_value=None,
                    unit="mm",
                    classification=CLASS_UNRESOLVED,
                    confidence=CONFIDENCE_UNRESOLVED,
                    source=source,
                    evidence_text=printed,
                    detail_reference=_detail_from_text(detail),
                    component_ids=component_ids,
                    proposed_component_id=proposed,
                    new_component_role=role,
                    location_reference=(
                        f"{source.drawing_number} page {source.page_number} detail {detail}"),
                    capture_file=recovery.recovery_id,
                    note="Fewer than three printed outline dimensions; no outline chosen.",
                ))
        for group in recovered.get("fasteners") or ():
            if not isinstance(group, Mapping):
                continue
            observations.append(DesignObservation(
                observation_id=(
                    f"m13-capture-{recovery.recovery_id}-fastener-"
                    f"{len(observations) + 1:02d}"),
                subject_type=SUBJECT_COMPONENT,
                subject_id=subject_id,
                field="fasteners",
                kind=KIND_COMPONENT_FASTENER,
                raw_value=dict(group),
                normalized_value=dict(group),
                unit=None,
                classification=CLASS_FACT,
                confidence=CONFIDENCE_HIGH,
                source=source,
                evidence_text=str(group.get("description") or printed),
                detail_reference=_detail_from_text(detail),
                component_ids=component_ids,
                proposed_component_id=proposed,
                new_component_role=role,
                location_reference=(
                    f"{source.drawing_number} page {source.page_number} detail {detail}"),
                capture_file=recovery.recovery_id,
            ))
        for weld in recovered.get("welds") or ():
            if not isinstance(weld, Mapping):
                continue
            observations.append(DesignObservation(
                observation_id=(
                    f"m13-capture-{recovery.recovery_id}-weld-"
                    f"{len(observations) + 1:02d}"),
                subject_type=SUBJECT_COMPONENT,
                subject_id=subject_id,
                field="welds",
                kind=KIND_COMPONENT_WELD,
                raw_value=dict(weld),
                normalized_value=dict(weld),
                unit=None,
                classification=CLASS_FACT,
                confidence=CONFIDENCE_HIGH,
                source=source,
                evidence_text=str(weld.get("verbatim") or printed),
                detail_reference=_detail_from_text(detail),
                component_ids=component_ids,
                proposed_component_id=proposed,
                new_component_role=role,
                location_reference=(
                    f"{source.drawing_number} page {source.page_number} detail {detail}"),
                capture_file=recovery.recovery_id,
            ))
    return tuple(observations)


def _detail_from_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    match = _DETAIL.search(value)
    return match.group(0) if match else value.strip() or None


# ======================================================================================
# Connection applicability
# ======================================================================================
def derive_connection_observations(
    recoveries: Sequence[ComponentRecovery],
    *,
    visual_observations: Sequence[DesignObservation] = (),
) -> tuple[DesignObservation, ...]:
    """Extract detail-to-member applicability where a member mark is printed.

    A section designation alone is not enough: several members can share a section. Only a
    printed member mark (for example "250UC73 (B15)" or "B17") establishes applicability.
    """
    observations: list[DesignObservation] = []
    mark_pattern = re.compile(r"\bB(?:1[0-7]|[1-9]|1[89])\b")
    for recovery in recoveries:
        recovered = recovery.recovered_evidence or {}
        printed = str(recovered.get("printed_text") or "")
        marks = tuple(sorted(set(mark_pattern.findall(printed.upper()))))
        if not marks:
            continue
        source = _recovery_source(recovery)
        observations.append(DesignObservation(
            observation_id=f"m13-connection-{recovery.recovery_id}",
            subject_type=SUBJECT_CONNECTION,
            subject_id=str(_detail_from_text(recovery.subject) or recovery.subject),
            field="connects_members",
            kind=KIND_CONNECTION_APPLICABILITY,
            raw_value=printed,
            normalized_value=list(marks),
            unit=None,
            classification=CLASS_FACT,
            confidence=CONFIDENCE_HIGH,
            source=source,
            evidence_text=(
                f"{source.citation} detail {recovery.subject} prints member mark(s) "
                f"{', '.join(marks)}."),
            detail_reference=_detail_from_text(recovery.subject),
            location_reference=(
                f"{source.drawing_number} page {source.page_number} detail "
                f"{recovery.subject}"),
            capture_file=recovery.recovery_id,
        ))
    return tuple(observations)


# ======================================================================================
# Reconciliation
# ======================================================================================
def _effective_observations(
    observations: Sequence[DesignObservation],
) -> tuple[DesignObservation, ...]:
    """One effective observation per (subject, field, kind, value), highest precedence.

    A lower-precedence reading that disagrees with a higher-precedence FACT is retained in
    the conflict record, but the higher-precedence reading is the effective value.
    """
    grouped: dict[tuple[str, str, str], list[DesignObservation]] = {}
    for item in observations:
        grouped.setdefault(
            (item.subject_id, item.field, item.kind), []).append(item)
    effective: list[DesignObservation] = []
    for key in sorted(grouped):
        items = sorted(
            grouped[key], key=lambda item: (-item.precedence, item.observation_id))
        effective.append(items[0])
    return tuple(effective)


def reconcile_observations(
    observations: Sequence[DesignObservation],
) -> tuple[tuple[DesignObservation, ...], tuple[RecoveryConflict, ...]]:
    """Return effective observations and explicit conflicts.

    A group of FACT/DERIVED readings with more than one distinct normalized value is a
    conflict and yields no effective value. Lower-precedence OCR variants are retained in
    the conflict record and are never promoted over a higher-precedence visual read.
    """
    grouped: dict[tuple[str, str, str], list[DesignObservation]] = {}
    for item in observations:
        grouped.setdefault(
            (item.subject_id, item.field, item.kind), []).append(item)
    effective: list[DesignObservation] = []
    conflicts: list[RecoveryConflict] = []
    for (subject, field, kind), items in sorted(grouped.items()):
        stated = [
            item for item in items
            if item.classification in (CLASS_FACT, CLASS_DERIVED)
        ]
        if not stated:
            effective.extend(_effective_observations(items))
            continue
        highest = max(item.precedence for item in stated)
        top = [item for item in stated if item.precedence == highest]
        values: list[Any] = []
        for item in top:
            if item.normalized_value not in values:
                values.append(item.normalized_value)
        if len(values) > 1:
            conflicts.append(RecoveryConflict(
                conflict_id=f"m13-conflict-{subject}-{field}-{kind}".replace("/", "-"),
                subject_type=items[0].subject_type,
                subject_id=subject,
                field=field,
                observations=tuple(item.observation_id for item in items),
                values=tuple(values),
                statement=(
                    f"{subject} {field} has more than one explicit reading at the same "
                    f"precedence {values}; no value is chosen."),
            ))
            effective.extend(_effective_observations([
                item for item in items if item.classification == CLASS_UNRESOLVED]))
            continue
        effective.extend(_effective_observations(top))
        # Lower-precedence readings remain visible as superseded evidence.
        lower = [
            item for item in stated
            if item.precedence < highest and item.normalized_value != values[0]]
        if lower:
            conflicts.append(RecoveryConflict(
                conflict_id=(
                    f"m13-superseded-{subject}-{field}-{kind}".replace("/", "-")),
                subject_type=items[0].subject_type,
                subject_id=subject,
                field=field,
                observations=tuple(item.observation_id for item in items),
                values=tuple(values) + tuple(
                    item.normalized_value for item in lower),
                statement=(
                    f"{subject} {field}: a higher-precedence reading {values[0]!r} "
                    f"supersedes {len(lower)} lower-precedence reading(s) "
                    f"{[item.normalized_value for item in lower]!r}; the original "
                    "observations remain recorded."),
                resolution="SUPERSEDED",
            ))
    return tuple(effective), tuple(conflicts)


def _member_closures(
    effective: Sequence[DesignObservation],
    all_observations: Sequence[DesignObservation] | None = None,
) -> tuple[MemberClosure, ...]:
    marks = sorted({item.subject_id for item in effective
                    if item.subject_type == SUBJECT_MEMBER})
    result: list[MemberClosure] = []
    for mark in marks:
        items = [item for item in effective if item.subject_id == mark]
        every = [
            item for item in (all_observations or effective)
            if item.subject_id == mark]
        chosen = items[0]
        sources = tuple(sorted({item.source.citation for item in every}))
        result.append(MemberClosure(
            mark=mark,
            section=chosen.normalized_value,
            section_classification=chosen.classification,
            section_sources=sources,
            section_statement=chosen.evidence_text,
            missing=tuple(
                name for name in (
                    "length", "quantity", "grade", "grid_reference", "level",
                    "start", "end", "orientation")
                if not any(item.field == name for item in every)),
        ))
    return tuple(result)


def _component_closures(
    observations: Sequence[DesignObservation],
    *,
    base_component_ids: Sequence[str] = (),
) -> tuple[ComponentClosure, ...]:
    base = set(base_component_ids)
    grouped: dict[str, list[DesignObservation]] = {}
    for item in observations:
        if item.subject_type != SUBJECT_COMPONENT:
            continue
        component_id = (
            item.component_ids[0] if item.component_ids
            else item.proposed_component_id or item.subject_id)
        grouped.setdefault(component_id, []).append(item)
    result: list[ComponentClosure] = []
    for component_id in sorted(grouped):
        items = grouped[component_id]
        outline = [item for item in items if item.field == "outline"]
        chosen_outline = outline[0] if outline else None
        normalized = (
            chosen_outline.normalized_value
            if chosen_outline and isinstance(chosen_outline.normalized_value, Mapping)
            else {})
        fasteners = tuple(
            dict(item.normalized_value)
            for item in items if item.kind == KIND_COMPONENT_FASTENER
            and isinstance(item.normalized_value, Mapping))
        welds = tuple(
            dict(item.normalized_value)
            for item in items if item.kind == KIND_COMPONENT_WELD
            and isinstance(item.normalized_value, Mapping))
        holes = None
        for item in items:
            if item.kind == KIND_COMPONENT_HOLES and isinstance(
                    item.normalized_value, Mapping):
                holes = dict(item.normalized_value)
                break
        source = chosen_outline.source if chosen_outline else items[0].source
        detail = next(
            (item.detail_reference for item in items if item.detail_reference), None)
        role = next(
            (item.new_component_role for item in items if item.new_component_role),
            "PLATE")
        occurrence_status = "SINGLE_PRINTED_COMPONENT"
        if len(items) > 1 and len({item.subject_id for item in items}) > 1:
            occurrence_status = "MULTIPLE_PRINTED_CALLOUTS_PHYSICAL_COUNT_UNRESOLVED"
        result.append(ComponentClosure(
            component_id=component_id,
            detail_reference=detail,
            component_role=role,
            plate_type=(
                "cleat" if role == "CLEAT"
                else "end plate" if role == "END_PLATE" else "plate"),
            is_new=component_id not in base,
            outline_length_mm=normalized.get("length_mm"),
            outline_width_mm=normalized.get("width_mm"),
            outline_thickness_mm=normalized.get("thickness_mm"),
            holes=holes,
            fasteners=fasteners,
            welds=welds,
            outline_classification=(
                chosen_outline.classification if chosen_outline else CLASS_UNRESOLVED),
            outline_sources=tuple(sorted({
                item.source.citation for item in outline})),
            outline_statement=(
                chosen_outline.evidence_text if chosen_outline else
                "no complete outline is established."),
            dimension_chain=(
                chosen_outline.dimension_chain if chosen_outline else None),
            occurrence_status=occurrence_status,
            source=source,
            observations=tuple(item.observation_id for item in items),
        ))
    return tuple(result)


_OCCURRENCE_STATUS_PHYSICAL_UNRESOLVED = (
    "MULTIPLE_PRINTED_COMPONENTS_PHYSICAL_COUNT_UNRESOLVED")
_OCCURRENCE_STATUS_SEPARATED = "TWO_PRINTED_COMPONENTS_SEPARATED"


def _add_occurrence_closures(
    components: Sequence[ComponentClosure],
    recoveries: Sequence[ComponentRecovery],
) -> tuple[ComponentClosure, ...]:
    """Represent repeated component call-outs without merging or inventing a count.

    A detail that prints more than one component is retained per SteelSpec identity. If the
    visual channel established an outline for one identity, the other identity is still
    present as an unresolved physical occurrence. The 26/S101 count stays UNRESOLVED; the
    41/S101 web cleat and base plate are separate components.
    """
    by_id = {item.component_id: item for item in components}
    extra: list[ComponentClosure] = []
    status_by_detail: dict[str, str] = {}
    for recovery in recoveries:
        if len(recovery.component_ids) <= 1:
            continue
        detail = _detail_from_text(recovery.subject)
        if detail is None:
            continue
        status_by_detail[detail] = (
            _OCCURRENCE_STATUS_PHYSICAL_UNRESOLVED
            if detail == "26/S101" else _OCCURRENCE_STATUS_SEPARATED)
        source = _recovery_source(recovery)
        for index, component_id in enumerate(recovery.component_ids):
            if component_id in by_id:
                continue
            role = (
                "CLEAT" if detail == "41/S101" and index == 0 else
                "END_PLATE" if detail == "26/S101" else "PLATE")
            extra.append(ComponentClosure(
                component_id=component_id,
                detail_reference=detail,
                component_role=role,
                plate_type=(
                    "web cleat" if role == "CLEAT" else
                    "end plate" if role == "END_PLATE" else "plate"),
                is_new=False,
                outline_length_mm=None,
                outline_width_mm=None,
                outline_thickness_mm=None,
                holes=None,
                fasteners=(),
                welds=(),
                outline_classification=CLASS_UNRESOLVED,
                outline_sources=(),
                outline_statement=(
                    "the detail prints more than one component; no separate outline is "
                    "declared for this identity."),
                dimension_chain=None,
                occurrence_status=status_by_detail[detail],
                source=source,
                observations=(),
            ))
    merged = list(components) + extra
    return tuple(
        dataclasses.replace(
            item,
            occurrence_status=status_by_detail.get(
                item.detail_reference or "", item.occurrence_status))
        for item in sorted(merged, key=lambda item: item.component_id))


def _connection_closures(
    observations: Sequence[DesignObservation],
) -> tuple[ConnectionClosure, ...]:
    grouped: dict[str, list[DesignObservation]] = {}
    for item in observations:
        if item.subject_type != SUBJECT_CONNECTION:
            continue
        grouped.setdefault(item.subject_id, []).append(item)
    result: list[ConnectionClosure] = []
    for detail in sorted(grouped):
        items = grouped[detail]
        marks: set[str] = set()
        for item in items:
            if isinstance(item.normalized_value, list):
                marks.update(
                    str(value) for value in item.normalized_value
                    if isinstance(value, str) and value.strip())
            elif item.related_subject:
                marks.add(item.related_subject)
        result.append(ConnectionClosure(
            detail_reference=detail,
            member_marks=tuple(sorted(marks)),
            classification=CLASS_FACT,
            confidence=CONFIDENCE_HIGH,
            statement="; ".join(sorted({item.evidence_text for item in items})),
            source=items[0].source,
            observations=tuple(item.observation_id for item in items),
        ))
    return tuple(result)


# ======================================================================================
# Result and package integration
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class RecoveryResult:
    project_id: str
    generated_on: str
    observations: tuple[DesignObservation, ...]
    effective_observations: tuple[DesignObservation, ...]
    conflicts: tuple[RecoveryConflict, ...]
    members: tuple[MemberClosure, ...]
    components: tuple[ComponentClosure, ...]
    connections: tuple[ConnectionClosure, ...]
    refused_sources: tuple[dict[str, Any], ...]
    structural_pages: Mapping[int, Mapping[str, Any]]
    component_recoveries: tuple[ComponentRecovery, ...]

    def connection_applicability(self) -> dict[str, tuple[str, ...]]:
        """The accepted detail-to-member map consumed by the M8 package model."""
        return {
            item.detail_reference: item.member_marks
            for item in self.connections
            if item.detail_reference and item.member_marks
        }

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": RECOVERY_REPORT_SCHEMA,
            "engine_version": AUTONOMOUS_EVIDENCE_VERSION,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "observation_count": len(self.observations),
            "effective_observation_count": len(self.effective_observations),
            "conflict_count": len(self.conflicts),
            "member_count": len(self.members),
            "component_count": len(self.components),
            "connection_count": len(self.connections),
            "observations": [item.as_mapping() for item in self.observations],
            "effective_observations": [
                item.as_mapping() for item in self.effective_observations],
            "conflicts": [item.as_mapping() for item in self.conflicts],
            "members": [item.as_mapping() for item in self.members],
            "components": [item.as_mapping() for item in self.components],
            "connections": [item.as_mapping() for item in self.connections],
            "refused_sources": list(self.refused_sources),
            "source_basis": (
                "Admitted architectural and structural design PDFs only. No ASSY, FAB, ISO, "
                "fabrication schedule, completed fabrication package, GA or amendment "
                "document contributed."),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def geometry_observations_for_package(
    result: RecoveryResult,
) -> tuple[GeometryObservation, ...]:
    """The member-section observations in the M5 geometry-observation shape."""
    observations: list[GeometryObservation] = []
    for item in result.effective_observations:
        if item.kind != KIND_MEMBER_SECTION:
            continue
        observations.append(GeometryObservation(
            observation_id=item.observation_id,
            mark=item.subject_id,
            field=FIELD_SECTION,
            kind=KIND_SECTION,
            value=item.normalized_value,
            unit=None,
            classification=item.classification,
            source=GeometrySource(
                source_id=item.source.source_id,
                file_name=item.source.file_name,
                role=item.source.role,
                drawing_number=item.source.drawing_number,
                page_number=item.source.page_number,
                revision=item.source.revision,
                citation=item.source.citation,
            ),
            evidence_text=item.evidence_text,
            note=item.note,
        ))
    return tuple(observations)


def _field_source(
    closure: ComponentClosure, field: str,
) -> FieldSource:
    source = closure.source
    interpretation: str | None = None
    scope: str | None = None
    if field in ("outline_length_mm", "outline_width_mm"):
        scope = (
            "the printed plate designation does not separately label the "
            "length/width axis")
        if closure.dimension_chain is not None:
            interpretation = closure.dimension_chain.calculation
    elif field == "outline_thickness_mm":
        interpretation = "thickness read from the printed plate/cleat designation"
    elif field.startswith("bolt_"):
        scope = (
            "printed fastener group; a bolt designation is not a hole diameter")
    elif field.startswith("hole_"):
        scope = (
            "printed hole evidence; no hole diameter is inferred from a bolt size")
    elif field == "weld_evidence":
        interpretation = "printed weld requirement on the cited detail"
    else:
        interpretation = "printed design value on the cited detail"
    return FieldSource(
        source_id=source.source_id,
        document_sha256=source.content_sha256,
        drawing_number=source.drawing_number or "",
        page_number=source.page_number,
        revision=source.revision or "",
        field=field,
        detail_reference=closure.detail_reference,
        location=(
            f"{source.drawing_number} page {source.page_number} detail "
            f"{closure.detail_reference}"),
        interpretation=interpretation,
        scope_limitation=scope,
    )


def _evidence_value(
    closure: ComponentClosure, field: str, value: Any,
    *, note: str | None = None,
) -> EvidenceValue:
    if value is None:
        return EvidenceValue(
            value=None, classification=CLASS_NOT_STATED,
            note=f"no printed {field} is established.")
    return EvidenceValue(
        value=value,
        classification=CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
        source=_field_source(closure, field),
        note=note,
    )


def _not_stated(note: str) -> EvidenceValue:
    return EvidenceValue(value=None, classification=CLASS_NOT_STATED, note=note)


def _updated_record(
    record: ComponentEvidence,
    closure: ComponentClosure,
) -> ComponentEvidence:
    replacements: dict[str, Any] = {"admission": None}
    if closure.complete_outline:
        replacements.update({
            "outline_length_mm": _evidence_value(
                closure, "outline_length_mm", closure.outline_length_mm),
            "outline_width_mm": _evidence_value(
                closure, "outline_width_mm", closure.outline_width_mm),
            "outline_thickness_mm": _evidence_value(
                closure, "outline_thickness_mm", closure.outline_thickness_mm),
        })
    if closure.holes:
        count = closure.holes.get("hole_count")
        centres = closure.holes.get("hole_centres_mm")
        diameter = closure.holes.get("hole_diameter_mm")
        replacements["hole_count"] = _evidence_value(
            closure, "hole_count", count)
        replacements["hole_centres_mm"] = _evidence_value(
            closure, "hole_centres_mm", centres)
        replacements["hole_diameter_mm"] = _evidence_value(
            closure, "hole_diameter_mm", diameter,
            note=(
                "M16 is the anchor/bolt size; no hole diameter is printed on the detail. "
                "A bolt diameter is never used as a hole diameter."))
    if closure.fasteners:
        group = closure.fasteners[0]
        replacements["bolt_quantity"] = _evidence_value(
            closure, "bolt_quantity", group.get("quantity"))
        replacements["bolt_size"] = _evidence_value(
            closure, "bolt_size", group.get("size"))
        replacements["bolt_grade"] = _evidence_value(
            closure, "bolt_grade", group.get("grade"))
    if closure.welds:
        weld = closure.welds[0]
        requirement = (
            weld.get("verbatim")
            or weld.get("description")
            or f"{weld.get('size', '')} {weld.get('type', '')}".strip())
        replacements["weld_evidence"] = WeldEvidence(
            status=WELD_STATUS_REQUIRED,
            requirement=str(requirement),
            source=_field_source(closure, "weld_evidence"),
        )
    return dataclasses.replace(record, **replacements)


def _new_record(closure: ComponentClosure) -> ComponentEvidence:
    source = closure.source
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source.source_id)
    if registered is None:  # pragma: no cover - validated at parse time
        raise AutonomousEvidenceRefused(
            RECOVERY_REFUSED_SOURCE_ROLE, "the component source is not registered.")
    address = SourceAddress(
        drawing_id=source.source_id,
        page_number=source.page_number,
        detail_reference=closure.detail_reference,
        document_sha256=source.content_sha256,
        drawing_number=source.drawing_number,
        revision=source.revision,
    )
    record = ComponentEvidence(
        schema=COMPONENT_EVIDENCE_SCHEMA,
        version=COMPONENT_EVIDENCE_VERSION,
        admission=None,
        identity=ComponentIdentity(
            component_id=closure.component_id,
            description=closure.plate_type,
            kind=closure.component_role,
            source_fabrication_mark=_not_stated(
                "no source fabrication mark is printed; this is a SteelSpec identity."),
        ),
        source=ComponentSource(
            document_name=registered.file_name,
            document_sha256=registered.content_sha256,
            page_count=registered.page_count,
            address=address,
        ),
        outline_length_mm=_evidence_value(
            closure, "outline_length_mm", closure.outline_length_mm),
        outline_width_mm=_evidence_value(
            closure, "outline_width_mm", closure.outline_width_mm),
        outline_thickness_mm=_evidence_value(
            closure, "outline_thickness_mm", closure.outline_thickness_mm),
        hole_count=_evidence_value(closure, "hole_count", (
            closure.holes or {}).get("hole_count")),
        hole_diameter_mm=_evidence_value(closure, "hole_diameter_mm", (
            closure.holes or {}).get("hole_diameter_mm")),
        hole_centres_mm=_evidence_value(closure, "hole_centres_mm", (
            closure.holes or {}).get("hole_centres_mm")),
        bolt_quantity=_evidence_value(closure, "bolt_quantity", (
            closure.fasteners[0].get("quantity") if closure.fasteners else None)),
        bolt_size=_evidence_value(closure, "bolt_size", (
            closure.fasteners[0].get("size") if closure.fasteners else None)),
        bolt_grade=_evidence_value(closure, "bolt_grade", (
            closure.fasteners[0].get("grade") if closure.fasteners else None)),
        associated_members=_not_stated(
            "no member mark is printed on this component detail."),
        material_grade=_not_stated(
            "no structural steel grade is printed on the design detail."),
        quantity=_not_stated(
            "a typical detail appearance is not a physical quantity; no quantity is "
            "printed."),
        weld_evidence=(
            WeldEvidence(
                status=WELD_STATUS_REQUIRED,
                requirement=str(
                    closure.welds[0].get("verbatim")
                    or closure.welds[0].get("description")
                    or "printed weld requirement"),
                source=_field_source(closure, "weld_evidence"),
            ) if closure.welds else None),
        approval_status=APPROVAL_NOT_APPROVED,
        approval_evidence=None,
        component_mark_approval=None,
        notes=(
            "M13 AUTONOMOUS DESIGN EVIDENCE RECOVERY — review-eligible component.",
            "The printed design detail establishes the outline; holes, material grade, "
            "quantity and approval remain unresolved unless separately stated.",
        ),
    )
    return record


def _inventory_component(
    closure: ComponentClosure, record: ComponentEvidence, citation: Any,
) -> InventoryComponent:
    admitted = admit_operational_record(record)
    gate_a = validate_evidence(admitted)
    gate_b = assess_geometry(admitted)
    gate_c = assess_review_drawing(admitted)
    gate_d = assess_fabrication_ready(admitted)
    missing = tuple(sorted({
        item.field
        for gate in (gate_b, gate_c, gate_d)
        for item in gate.missing
    }))
    return InventoryComponent(
        component_id=admitted.identity.component_id,
        detail_reference=closure.detail_reference,
        plate_type=closure.plate_type,
        kind=admitted.identity.kind,
        citation=citation,
        gate_a=gate_a.as_dict(),
        gate_b=gate_b.as_dict(),
        gate_c=gate_c.as_dict(),
        gate_d=gate_d.as_dict(),
        fingerprint=record_fingerprint(admitted),
        evidence_scope=admitted.evidence_scope,
        missing_fields=missing,
        record=admitted,
    )


def augment_component_inventory(
    inventory: DesignComponentInventory,
    result: RecoveryResult,
) -> DesignComponentInventory:
    """Apply accepted component closures to an existing M8 component inventory.

    Existing component IDs are preserved. New components are appended with a SteelSpec
    identity; they are review-eligible only when all three outline dimensions are stated.
    Original records are never deleted: the replacement is a new admitted record with the
    recovered field provenance, and the M6B original remains in the recovery model.
    """
    by_id = {item.component_id: item for item in inventory.components}
    existing_ids = set(by_id)
    updated: list[InventoryComponent] = []
    for item in inventory.components:
        closure = next(
            (candidate for candidate in result.components
             if candidate.component_id == item.component_id), None)
        if closure is None or item.record is None:
            updated.append(item)
            continue
        try:
            record = _updated_record(item.record, closure)
            citation = ReconciliationSource(
                source_id=closure.source.source_id,
                file_name=closure.source.file_name,
                drawing_number=closure.source.drawing_number,
                page_number=closure.source.page_number,
                revision=closure.source.revision,
                citation=closure.source.citation,
            )
            updated.append(_inventory_component(closure, record, citation))
        except (ComponentEvidenceRefused, ValueError):
            # A recovery that cannot be admitted is retained as a refused observation; the
            # original component is preserved unchanged.
            updated.append(item)
    for closure in sorted(result.components, key=lambda item: item.component_id):
        if not closure.is_new or closure.component_id in existing_ids:
            continue
        if not closure.complete_outline:
            continue
        try:
            record = _new_record(closure)
            citation = ReconciliationSource(
                source_id=closure.source.source_id,
                file_name=closure.source.file_name,
                drawing_number=closure.source.drawing_number,
                page_number=closure.source.page_number,
                revision=closure.source.revision,
                citation=closure.source.citation,
            )
            updated.append(_inventory_component(closure, record, citation))
            existing_ids.add(closure.component_id)
        except (ComponentEvidenceRefused, ValueError):
            continue
    admitted_count = sum(1 for item in updated if item.gate_a["allowed"])
    review_allowed = sum(1 for item in updated if item.gate_c["allowed"])
    geometry_sufficient = sum(1 for item in updated if item.gate_b["allowed"])
    fabrication_ready = sum(1 for item in updated if item.gate_d["allowed"])
    return dataclasses.replace(
        inventory,
        components=tuple(updated),
        admitted_count=admitted_count,
        review_allowed_count=review_allowed,
        geometry_sufficient_count=geometry_sufficient,
        fabrication_ready_count=fabrication_ready,
        package_status=PACKAGE_STATUS_BLOCKED,
        notes=inventory.notes + (
            "M13 applied accepted full-outline component recoveries; the package remains "
            "BLOCKED and no fabrication readiness is claimed.",
        ),
    )


def component_recovery_records(
    result: RecoveryResult,
) -> tuple[ComponentRecovery, ...]:
    """M13 component recoveries in the existing M6B recovery document shape.

    The records are generated and then parsed by the existing loader, so the package's
    recovery model receives the same validated type as the M6B recoveries.
    """
    from app.cad_engine.design_evidence_reconciliation import (
        parse_component_recoveries,
    )

    recoveries: list[dict[str, Any]] = []
    for closure in result.components:
        if not closure.complete_outline:
            continue
        source = closure.source
        fields = [
            {
                "field": "outline",
                "original": None,
                "recovered": {
                    "length_mm": closure.outline_length_mm,
                    "width_mm": closure.outline_width_mm,
                    "thickness_mm": closure.outline_thickness_mm,
                },
                "classification": closure.outline_classification,
                "confidence": CONFIDENCE_HIGH,
                "evidence_text": closure.outline_statement,
            }
        ]
        if closure.fasteners:
            fields.append({
                "field": "fasteners",
                "original": None,
                "recovered": [dict(item) for item in closure.fasteners],
                "classification": CLASS_FACT,
                "confidence": CONFIDENCE_HIGH,
                "evidence_text": "printed fastener group",
            })
        if closure.welds:
            fields.append({
                "field": "welds",
                "original": None,
                "recovered": [dict(item) for item in closure.welds],
                "classification": CLASS_FACT,
                "confidence": CONFIDENCE_HIGH,
                "evidence_text": "printed weld requirement",
            })
        if closure.holes:
            fields.append({
                "field": "holes",
                "original": None,
                "recovered": dict(closure.holes),
                "classification": CLASS_DERIVED,
                "confidence": CONFIDENCE_HIGH,
                "evidence_text": "printed hole centres and dimension chain",
            })
        recoveries.append({
            "recovery_id": f"M13-{closure.component_id}",
            "subject": closure.detail_reference or closure.component_id,
            "subject_type": "EXISTING_COMPONENT",
            "component_ids": [closure.component_id],
            "source": {
                "source_id": source.source_id,
                "file_name": source.file_name,
                "drawing_number": source.drawing_number,
                "page_number": source.page_number,
                "revision": source.revision,
                "citation": source.citation,
            },
            "original_record": {
                "status": (
                    "M13 new component from a printed design detail"
                    if closure.is_new else
                    "M4/M6B original retained beside the M13 recovery"),
                "source": "M13",
            },
            "recovered_evidence": {
                "printed_text": closure.outline_statement,
                "dimensions_as_printed": [
                    value for value in (
                        closure.outline_length_mm, closure.outline_width_mm,
                        closure.outline_thickness_mm) if value is not None],
                "fasteners": [dict(item) for item in closure.fasteners],
                "welds": [dict(item) for item in closure.welds],
                "outline": {
                    "length_mm": closure.outline_length_mm,
                    "width_mm": closure.outline_width_mm,
                    "thickness_mm": closure.outline_thickness_mm,
                },
                "holes": dict(closure.holes) if closure.holes else None,
            },
            "field_observations": fields,
            "proposed_reconciliation": (
                "Accepted M13 design evidence: full printed outline applied to the "
                "SteelSpec part identity; fabrication approval is not implied."),
            "confidence": CONFIDENCE_HIGH,
            "original_preserved": True,
            "notes": [
                "M13 AUTONOMOUS DESIGN EVIDENCE RECOVERY",
                "Original M4/M6B evidence remains recorded.",
            ],
        })
    if not recoveries:
        return ()
    document = {
        "schema": "steelspec-design-component-evidence-recoveries-1",
        "recoveries": recoveries,
    }
    return parse_component_recoveries(document)


# ======================================================================================
# High-level recovery
# ======================================================================================
def recover_design_evidence(
    project_id: str,
    *,
    capture_dir: str | Path | None = None,
    registry: SourceRegistry | None = None,
    generated_on: str | None = None,
    included_marks: Sequence[str] | None = None,
) -> RecoveryResult:
    """Run the autonomous recovery over the real admitted design captures."""
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    root = (
        Path(capture_dir) if capture_dir is not None else
        Path(__file__).resolve().parents[2]
        / "artifacts" / "a006-design-source-captures")
    pages = load_authoritative_structural_pages(root)
    recoveries = load_component_recoveries(
        root / "a006-design-component-evidence-recoveries.json", registry=reg)
    visual = load_autonomous_evidence(
        root / "a006-design-autonomous-evidence.json", registry=reg)
    member_observations = derive_member_section_observations(
        pages, registry=reg, included_marks=included_marks)
    component_observations = derive_component_observations(
        recoveries, visual_observations=visual)
    connection_observations = derive_connection_observations(recoveries)
    all_observations = (
        member_observations + component_observations
        + connection_observations + visual)
    effective, conflicts = reconcile_observations(all_observations)
    base_component_ids = tuple(sorted({
        component_id
        for recovery in recoveries
        for component_id in recovery.component_ids}))
    components = _component_closures(
        effective, base_component_ids=base_component_ids)
    # A repeated call-out with multiple component identities is a physical-count
    # reconciliation question, not a silent merge.
    components = _add_occurrence_closures(components, recoveries)
    return RecoveryResult(
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        observations=all_observations,
        effective_observations=effective,
        conflicts=conflicts,
        members=_member_closures(effective, all_observations),
        components=components,
        connections=_connection_closures(effective),
        refused_sources=(),
        structural_pages=pages,
        component_recoveries=recoveries,
    )


def build_recovery_report(
    result: RecoveryResult,
    *,
    baseline: Mapping[str, Any] | None = None,
    package_counts: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The structured report consumed by the Markdown/JSON deliverable."""
    baseline = dict(baseline or {})
    package_counts = dict(package_counts or {})
    newly_established_sections = [
        item for item in result.members
        if item.section is not None
        and item.section_classification in (CLASS_FACT, CLASS_DERIVED)]
    complete_components = [
        item for item in result.components if item.complete_outline]
    return {
        "schema": RECOVERY_REPORT_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "source_basis": (
            "Admitted architectural and structural design sources only: "
            "38958_60 Sarsfield Structural drawings.pdf (S100-S402), "
            "SAR16_construction_A1sheets_160318.pdf and "
            "SAR16_construction_A3sheets_160318.pdf. No ASSY, FAB, ISO, fabrication "
            "schedule, completed fabrication package, GA or amendment document was used."),
        "baseline": baseline,
        "package_counts": package_counts,
        "recovery_counts": {
            "observations": len(result.observations),
            "effective_observations": len(result.effective_observations),
            "conflicts": len(result.conflicts),
            "members_with_section": len(newly_established_sections),
            "complete_component_outlines": len(complete_components),
            "new_components": sum(1 for item in complete_components if item.is_new),
            "connection_applicability_records": len(result.connections),
        },
        "members": [item.as_mapping() for item in result.members],
        "components": [item.as_mapping() for item in result.components],
        "connections": [item.as_mapping() for item in result.connections],
        "conflicts": [item.as_mapping() for item in result.conflicts],
        "observations": [item.as_mapping() for item in result.observations],
        "refused_sources": list(result.refused_sources),
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
        "statement": (
            "M13 recovers genuine design evidence only. Missing member lengths, "
            "quantities, material grades, hole diameters and approvals remain missing; "
            "they are never invented."),
    }
