"""M9 — EVIDENCE-DRIVEN DRAWING PRODUCTION ENGINE.

WHAT THIS IS
============
A reusable drawing-production engine that consumes the M8 `DesignFabricationPackage` and
produces SteelSpec-owned drawing sheets for:

    PART        plates, end plates, base plates, cap plates, cleats, stiffeners
    MEMBER      beams, columns, channels, SHS/RHS and other admitted steel members
    ASSEMBLY    explicit assembly membership + reviewed placement evidence

Every sheet is rendered on an A3 landscape SteelSpec layout with its own deterministic
drawing number, title block, revision, source citations, evidence status and review banner.

THE HARD RULES
==============
  * Only admitted design evidence populates a drawing. A missing value is never filled.
  * A hole is drawn only when hole count, diameter and centres are all explicitly stated.
    A bolt designation is never converted into a hole.
  * A member is drawn only when its section, length, quantity and grade are stated; assembly
    drawing additionally requires explicit placement evidence.
  * An assembly is never inferred from proximity. Placement must be supplied as cited
    evidence.
  * Every failure becomes a structured QA record. Nothing is silently suppressed.
  * Review sheets always carry `NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE`.
  * No sheet ever claims engineering approval or fabrication readiness.
  * No A006, FAB, ISO or fabricator-assigned identity is used.

NUMBERING
=========
Drawing numbers are deterministic from package id + drawing class + subject id + revision:

    SS-DWG-P-<8 hex>   part
    SS-DWG-M-<8 hex>   member
    SS-DWG-A-<8 hex>   assembly

They are independent of any fabricator or comparison identifier.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.cad_engine.field_evidence_status import CONFLICTED
from app.cad_engine.design_fabrication_package import (
    DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
    DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION,
    DRAWING_STATUS_FABRICATION_POSSIBLE,
    DRAWING_STATUS_REVIEW_POSSIBLE,
    PART_STATUS_FABRICATION_READY,
    DesignFabricationPackage,
    PackageAssembly,
    PackageConnection,
    PackageMember,
    PackagePart,
    drawing_status_for_member,
    drawing_status_for_part,
)
from app.cad_engine.detailer_practice import (
    STATUS_ASSUMED,
    AssumedValue,
    PracticeProfile,
    assume_hole_diameter,
)
from app.cad_engine.hole_schedule import hole_text
from app.cad_engine.weld_symbols import (
    draw_weld_symbol,
    symbol_refusals,
    weld_facts,
    weld_text,
)
from app.drawing_generator.drafting_style import DEFAULT_STYLE

__all__ = [
    "DRAWING_CLASS_PART",
    "DRAWING_CLASS_MEMBER",
    "DRAWING_CLASS_ASSEMBLY",
    "DRAWING_CLASS_PART_CANDIDATE",
    "DRAWING_CLASS_CONNECTION",
    "DRAWING_CLASSES",
    "EVIDENCE_ONLY_RENDERERS",
    "EVIDENCE_ONLY_BANNER",
    "ConnectionDrawingModel",
    "build_connection_drawing_model",
    "connection_category",
    "QA_SEVERITY_CRITICAL",
    "QA_SEVERITY_BLOCKING",
    "QA_SEVERITY_INFO",
    "QA_SEVERITIES",
    "QA_CODES",
    "REVIEW_BANNER",
    "PLACEMENT_CLASSIFICATION_FACT",
    "PlacementEvidence",
    "DrawingQA",
    "DrawingDimension",
    "DrawingCallout",
    "DrawingView",
    "PartDrawingModel",
    "MemberDrawingModel",
    "AssemblyDrawingModel",
    "DrawingPlanEntry",
    "DrawingArtifact",
    "ScheduleValidation",
    "DrawingProductionResult",
    "drawing_number_for",
    "build_part_drawing_model",
    "build_member_drawing_model",
    "build_assembly_drawing_model",
    "assess_drawing_models",
    "generate_drawing_package",
]

DRAWING_CLASS_PART = "PART"
DRAWING_CLASS_MEMBER = "MEMBER"
DRAWING_CLASS_ASSEMBLY = "ASSEMBLY"
DRAWING_CLASS_PART_CANDIDATE = "PART_CANDIDATE"
DRAWING_CLASS_CONNECTION = "CONNECTION"
DRAWING_CLASSES = (
    DRAWING_CLASS_PART, DRAWING_CLASS_MEMBER,
    DRAWING_CLASS_ASSEMBLY, DRAWING_CLASS_PART_CANDIDATE,
    DRAWING_CLASS_CONNECTION)

#: M2.1 (task M2-T1.1): these entry points draw sheets for EVIDENCE review.  They are not the
#: production route (that is ``scripts/run_package_pipeline.py`` and the ``shop_*`` renderers), so
#: nothing they draw is counted as a production drawing.  The model builders and QA objects in this
#: module are shared with the production route and are not evidence-only.  Nothing is deleted.
EVIDENCE_ONLY_RENDERERS = (
    "render_part_drawing",
    "render_member_drawing",
    "render_assembly_drawing",
    "render_connection_drawing",
    "generate_drawing_package",
)

QA_SEVERITY_CRITICAL = "CRITICAL"
QA_SEVERITY_BLOCKING = "BLOCKING"
QA_SEVERITY_INFO = "INFORMATIONAL"
QA_SEVERITIES = (QA_SEVERITY_CRITICAL, QA_SEVERITY_BLOCKING, QA_SEVERITY_INFO)

QA_MISSING_DIMENSION = "QA_MISSING_DIMENSION"
QA_MISSING_MATERIAL = "QA_MISSING_MATERIAL"
QA_MISSING_QUANTITY = "QA_MISSING_QUANTITY"
QA_MISSING_HOLE_EVIDENCE = "QA_MISSING_HOLE_EVIDENCE"
QA_MISSING_FASTENER_EVIDENCE = "QA_MISSING_FASTENER_EVIDENCE"
QA_MISSING_WELD_EVIDENCE = "QA_MISSING_WELD_EVIDENCE"
QA_MISSING_SOURCE_REFERENCE = "QA_MISSING_SOURCE_REFERENCE"
QA_MISSING_PROVENANCE = "QA_MISSING_PROVENANCE"
QA_MISSING_APPROVAL = "QA_MISSING_APPROVAL"
QA_MISSING_FABRICATION_MARK = "QA_MISSING_FABRICATION_MARK"
QA_MISSING_ASSEMBLY_PLACEMENT = "QA_MISSING_ASSEMBLY_PLACEMENT"
QA_MISSING_MEMBER_GEOMETRY = "QA_MISSING_MEMBER_GEOMETRY"
QA_MISSING_SECTION_PROFILE = "QA_MISSING_SECTION_PROFILE"
QA_MISSING_CONNECTION_REFERENCE = "QA_MISSING_CONNECTION_REFERENCE"
QA_BROKEN_REFERENCE = "QA_BROKEN_REFERENCE"
QA_DUPLICATE_IDENTITY = "QA_DUPLICATE_IDENTITY"
QA_CONFLICTING_IDENTITY = "QA_CONFLICTING_IDENTITY"
QA_INCONSISTENT_VIEW_DIMENSION = "QA_INCONSISTENT_VIEW_DIMENSION"
QA_SCHEDULE_MISMATCH = "QA_SCHEDULE_MISMATCH"
QA_MISSING_TITLE_BLOCK = "QA_MISSING_TITLE_BLOCK"
QA_INCORRECT_RELEASE_STATUS = "QA_INCORRECT_RELEASE_STATUS"
QA_REVIEW_ONLY = "QA_REVIEW_ONLY"
QA_DRAWING_BLOCKED = "QA_DRAWING_BLOCKED"
QA_DIMENSION_UNSUPPORTED = "QA_DIMENSION_UNSUPPORTED"
QA_MISSING_DETAIL_REFERENCE = "QA_MISSING_DETAIL_REFERENCE"
QA_MISSING_MEMBER_IDENTITY = "QA_MISSING_CONNECTED_MEMBER_IDENTITY"
QA_UNRESOLVED_CONNECTION_APPLICABILITY = "QA_UNRESOLVED_CONNECTION_APPLICABILITY"
QA_MISSING_PLATE_GEOMETRY = "QA_MISSING_PLATE_GEOMETRY"
QA_CONFLICTING_REVISION = "QA_CONFLICTING_REVISION"
QA_UNSUPPORTED_GEOMETRY = "QA_UNSUPPORTED_GEOMETRY"
QA_CONFLICTED_FIELD_NOT_RESOLVED = "QA_CONFLICTED_FIELD_NOT_RESOLVED"
QA_CODES = (
    QA_MISSING_DIMENSION, QA_MISSING_MATERIAL, QA_MISSING_QUANTITY,
    QA_MISSING_HOLE_EVIDENCE, QA_MISSING_FASTENER_EVIDENCE,
    QA_MISSING_WELD_EVIDENCE, QA_MISSING_SOURCE_REFERENCE,
    QA_MISSING_PROVENANCE, QA_MISSING_APPROVAL, QA_MISSING_FABRICATION_MARK,
    QA_MISSING_ASSEMBLY_PLACEMENT, QA_MISSING_MEMBER_GEOMETRY,
    QA_MISSING_SECTION_PROFILE, QA_MISSING_CONNECTION_REFERENCE,
    QA_BROKEN_REFERENCE, QA_DUPLICATE_IDENTITY, QA_CONFLICTING_IDENTITY,
    QA_INCONSISTENT_VIEW_DIMENSION, QA_SCHEDULE_MISMATCH,
    QA_MISSING_TITLE_BLOCK, QA_INCORRECT_RELEASE_STATUS, QA_REVIEW_ONLY,
    QA_DRAWING_BLOCKED, QA_DIMENSION_UNSUPPORTED,
    QA_MISSING_DETAIL_REFERENCE, QA_MISSING_MEMBER_IDENTITY,
    QA_UNRESOLVED_CONNECTION_APPLICABILITY, QA_MISSING_PLATE_GEOMETRY,
    QA_CONFLICTING_REVISION, QA_UNSUPPORTED_GEOMETRY,
    QA_CONFLICTED_FIELD_NOT_RESOLVED,
)

REVIEW_BANNER = "NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE"
#: M2.1 (task M2-T1.1), opt-in: printed on a sheet from an evidence-only renderer when asked, so a
#: reader cannot take it for a production drawing.  Off by default (existing sheets are unchanged).
EVIDENCE_ONLY_BANNER = ("EVIDENCE SHEET ONLY — NOT A PRODUCTION DRAWING. PRODUCTION SHEETS COME FROM "
                        "scripts/run_package_pipeline.py")
PLACEMENT_CLASSIFICATION_FACT = "FACT"

_SHEET_W_MM = 420.0
_SHEET_H_MM = 297.0
_MARGIN_MM = 10.0
_TITLE_BLOCK_W_MM = 150.0
_TITLE_BLOCK_H_MM = 55.0
_FONT = DEFAULT_STYLE.type
_LINE = DEFAULT_STYLE.lines
_DIM = DEFAULT_STYLE.dimensions


def _pt(value_mm: float) -> float:
    return value_mm * 2.834645669291339


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)) or float(value) <= 0:
        return None
    return float(value)


def _whole_quantity(value: Any) -> int | None:
    """A printed quantity: a positive whole number.  A bool, zero, a negative or text is not."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _material_text(value: Any) -> str | None:
    """A printed grade as text: non-blank text or a positive number.  Never a container repr."""
    if isinstance(value, str):
        return value.strip() or None
    number = _positive(value)
    return None if number is None else f"{number:g}"


# ======================================================================================
# Data model
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class PlacementEvidence:
    member_id: str
    x_mm: float
    y_mm: float
    z_mm: float
    rotation_z_deg: float
    source_id: str
    citation: str
    classification: str = PLACEMENT_CLASSIFICATION_FACT


@dataclasses.dataclass(frozen=True)
class DrawingQA:
    code: str
    severity: str
    drawing_id: str | None
    subject_id: str | None
    field: str | None
    statement: str
    required_action: str
    source_citation: str | None = None
    classification: str = "UNRESOLVED"

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "drawing_id": self.drawing_id,
            "subject_id": self.subject_id,
            "field": self.field,
            "statement": self.statement,
            "required_action": self.required_action,
            "source_citation": self.source_citation,
            "classification": self.classification,
        }


@dataclasses.dataclass(frozen=True)
class DrawingDimension:
    label: str
    value_mm: float
    classification: str
    source_citation: str | None
    note: str | None = None

    @property
    def supported(self) -> bool:
        return self.classification in ("FACT", "DERIVED") and bool(
            self.source_citation)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "value_mm": self.value_mm,
            "classification": self.classification,
            "source_citation": self.source_citation,
            "note": self.note,
            "supported": self.supported,
        }


@dataclasses.dataclass(frozen=True)
class DrawingCallout:
    kind: str
    text: str
    classification: str
    source_citation: str | None

    @property
    def supported(self) -> bool:
        return self.classification in ("FACT", "DERIVED") and bool(
            self.source_citation)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "classification": self.classification,
            "source_citation": self.source_citation,
            "supported": self.supported,
        }


@dataclasses.dataclass(frozen=True)
class DrawingView:
    name: str
    kind: str
    width_mm: float | None
    height_mm: float | None
    dimensions: tuple[str, ...] = ()
    holes: tuple[tuple[float, float, float], ...] = ()
    profile: Mapping[str, Any] | None = None
    placements: tuple[dict[str, Any], ...] = ()
    note: str | None = None
    #: Detailer Practice Layer: the hole diameter shown is an assumption, not a printed value.
    holes_assumed: bool = False

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "name": self.name,
            "kind": self.kind,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "dimensions": list(self.dimensions),
            "holes": [list(item) for item in self.holes],
            "profile": dict(self.profile) if self.profile else None,
            "placements": [dict(item) for item in self.placements],
            "note": self.note,
        }
        if self.holes_assumed:
            mapping["holes_assumed"] = True
        return mapping


@dataclasses.dataclass(frozen=True)
class PartDrawingModel:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    part_id: str
    source_component_id: str
    detail_reference: str | None
    component_role: str
    revision: str
    status: str
    can_render: bool
    review_banner: bool
    dimensions: tuple[DrawingDimension, ...]
    callouts: tuple[DrawingCallout, ...]
    holes: tuple[tuple[float, float, float], ...]
    material: str | None
    quantity: int | None
    views: tuple[DrawingView, ...]
    source_ids: tuple[str, ...]
    citations: tuple[str, ...]
    evidence_status: str
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    qa: tuple[DrawingQA, ...] = ()
    recovery_ids: tuple[str, ...] = ()
    connection_drawing_numbers: tuple[str, ...] = ()
    conflicted_fields: tuple[str, ...] = ()
    field_status: Mapping[str, str] = dataclasses.field(default_factory=dict)
    conflict_statements: Mapping[str, str] = dataclasses.field(default_factory=dict)
    #: Detailer Practice Layer assumptions applied to this drawing (empty by default).
    assumptions: tuple[AssumedValue, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "part_id": self.part_id,
            "source_component_id": self.source_component_id,
            "detail_reference": self.detail_reference,
            "component_role": self.component_role,
            "revision": self.revision,
            "status": self.status,
            "can_render": self.can_render,
            "review_banner": self.review_banner,
            "dimensions": [item.as_mapping() for item in self.dimensions],
            "callouts": [item.as_mapping() for item in self.callouts],
            "holes": [list(item) for item in self.holes],
            "material": self.material,
            "quantity": self.quantity,
            "views": [item.as_mapping() for item in self.views],
            "source_ids": list(self.source_ids),
            "citations": list(self.citations),
            "evidence_status": self.evidence_status,
            "notes": list(self.notes),
            "blockers": list(self.blockers),
            "qa": [item.as_mapping() for item in self.qa],
            "recovery_ids": list(self.recovery_ids),
            "connection_drawing_numbers": list(self.connection_drawing_numbers),
        }
        if self.conflicted_fields:
            mapping["conflicted_fields"] = list(self.conflicted_fields)
            mapping["field_status"] = dict(self.field_status)
            mapping["conflict_statements"] = dict(self.conflict_statements)
        if self.assumptions:
            mapping["assumptions"] = [item.as_mapping() for item in self.assumptions]
        return mapping


@dataclasses.dataclass(frozen=True)
class MemberDrawingModel:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    member_id: str
    source_mark: str
    section: str | None
    member_type: str | None
    length_mm: float | None
    grade: str | None
    quantity: int | None
    orientation: Any
    detail_reference: str | None
    revision: str
    status: str
    can_render: bool
    review_banner: bool
    dimensions: tuple[DrawingDimension, ...]
    callouts: tuple[DrawingCallout, ...]
    views: tuple[DrawingView, ...]
    source_ids: tuple[str, ...]
    citations: tuple[str, ...]
    evidence_status: str
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    qa: tuple[DrawingQA, ...] = ()
    connection_drawing_numbers: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "member_type": self.member_type,
            "length_mm": self.length_mm,
            "grade": self.grade,
            "quantity": self.quantity,
            "orientation": self.orientation,
            "detail_reference": self.detail_reference,
            "revision": self.revision,
            "status": self.status,
            "can_render": self.can_render,
            "review_banner": self.review_banner,
            "dimensions": [item.as_mapping() for item in self.dimensions],
            "callouts": [item.as_mapping() for item in self.callouts],
            "views": [item.as_mapping() for item in self.views],
            "source_ids": list(self.source_ids),
            "citations": list(self.citations),
            "evidence_status": self.evidence_status,
            "notes": list(self.notes),
            "blockers": list(self.blockers),
            "qa": [item.as_mapping() for item in self.qa],
            "connection_drawing_numbers": list(self.connection_drawing_numbers),
        }


@dataclasses.dataclass(frozen=True)
class AssemblyDrawingModel:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    assembly_id: str
    source_reference: str
    revision: str
    status: str
    can_render: bool
    review_banner: bool
    member_ids: tuple[str, ...]
    placements: tuple[dict[str, Any], ...]
    bom: tuple[dict[str, Any], ...]
    connection_references: tuple[str, ...]
    views: tuple[DrawingView, ...]
    source_ids: tuple[str, ...]
    citations: tuple[str, ...]
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    qa: tuple[DrawingQA, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "assembly_id": self.assembly_id,
            "source_reference": self.source_reference,
            "revision": self.revision,
            "status": self.status,
            "can_render": self.can_render,
            "review_banner": self.review_banner,
            "member_ids": list(self.member_ids),
            "placements": [dict(item) for item in self.placements],
            "bom": [dict(item) for item in self.bom],
            "connection_references": list(self.connection_references),
            "views": [item.as_mapping() for item in self.views],
            "source_ids": list(self.source_ids),
            "citations": list(self.citations),
            "notes": list(self.notes),
            "blockers": list(self.blockers),
            "qa": [item.as_mapping() for item in self.qa],
        }


@dataclasses.dataclass(frozen=True)
class ConnectionDrawingModel:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    connection_id: str
    detail_reference: str | None
    connection_type: str | None
    category: str
    source_id: str
    citation: str
    source_drawing_number: str | None
    revision: str
    source_revision: str | None
    page_number: int
    connects_members: tuple[str, ...]
    member_ids: tuple[str, ...]
    member_drawing_numbers: tuple[str, ...]
    part_ids: tuple[str, ...]
    part_drawing_numbers: tuple[str, ...]
    assembly_ids: tuple[str, ...]
    plates: tuple[dict[str, Any], ...]
    bolts: tuple[dict[str, Any], ...]
    welds: tuple[dict[str, Any], ...]
    dimensions: tuple[DrawingDimension, ...]
    callouts: tuple[DrawingCallout, ...]
    views: tuple[DrawingView, ...]
    applicability_status: str
    evidence_classification: str
    status: str
    can_render: bool
    review_banner: bool
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    qa: tuple[DrawingQA, ...] = ()
    #: Opt-in structured plate and weld text (M2.3).  False keeps the long-standing text, so
    #: default sheets and manifests stay byte-identical; it is not part of ``as_mapping``.
    structured_text: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "connection_type": self.connection_type,
            "category": self.category,
            "source_id": self.source_id,
            "citation": self.citation,
            "source_drawing_number": self.source_drawing_number,
            "revision": self.revision,
            "source_revision": self.source_revision,
            "page_number": self.page_number,
            "connects_members": list(self.connects_members),
            "member_ids": list(self.member_ids),
            "member_drawing_numbers": list(self.member_drawing_numbers),
            "part_ids": list(self.part_ids),
            "part_drawing_numbers": list(self.part_drawing_numbers),
            "assembly_ids": list(self.assembly_ids),
            "plates": [dict(item) for item in self.plates],
            "bolts": [dict(item) for item in self.bolts],
            "welds": [dict(item) for item in self.welds],
            "dimensions": [item.as_mapping() for item in self.dimensions],
            "callouts": [item.as_mapping() for item in self.callouts],
            "views": [item.as_mapping() for item in self.views],
            "applicability_status": self.applicability_status,
            "evidence_classification": self.evidence_classification,
            "status": self.status,
            "can_render": self.can_render,
            "review_banner": self.review_banner,
            "notes": list(self.notes),
            "blockers": list(self.blockers),
            "qa": [item.as_mapping() for item in self.qa],
        }


@dataclasses.dataclass(frozen=True)
class DrawingPlanEntry:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    subject_id: str
    status: str
    can_render: bool
    rendered: bool
    path: str | None
    blockers: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "subject_id": self.subject_id,
            "status": self.status,
            "can_render": self.can_render,
            "rendered": self.rendered,
            "path": self.path,
            "blockers": list(self.blockers),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class DrawingArtifact:
    drawing_id: str
    drawing_class: str
    subject_id: str
    drawing_number: str
    path: str
    sha256: str
    byte_size: int

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_class": self.drawing_class,
            "subject_id": self.subject_id,
            "drawing_number": self.drawing_number,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
        }


@dataclasses.dataclass(frozen=True)
class ScheduleValidation:
    subject_id: str
    drawing_class: str
    present_in_schedule: bool
    schedule_name: str | None
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "subject_id": self.subject_id,
            "drawing_class": self.drawing_class,
            "present_in_schedule": self.present_in_schedule,
            "schedule_name": self.schedule_name,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class DrawingProductionResult:
    package_id: str
    project_id: str
    part_models: tuple[PartDrawingModel, ...]
    member_models: tuple[MemberDrawingModel, ...]
    assembly_models: tuple[AssemblyDrawingModel, ...]
    connection_models: tuple[ConnectionDrawingModel, ...]
    plan: tuple[DrawingPlanEntry, ...]
    qa: tuple[DrawingQA, ...]
    artifacts: tuple[DrawingArtifact, ...]
    schedule_validation: tuple[ScheduleValidation, ...]
    dimensions_supported: int
    callouts_supported: int
    notes: tuple[str, ...] = ()

    @property
    def rendered_part_count(self) -> int:
        return sum(1 for item in self.part_models if item.can_render)

    @property
    def rendered_member_count(self) -> int:
        return sum(1 for item in self.member_models if item.can_render)

    @property
    def rendered_assembly_count(self) -> int:
        return sum(1 for item in self.assembly_models if item.can_render)

    @property
    def rendered_connection_count(self) -> int:
        return sum(1 for item in self.connection_models if item.can_render)

    @property
    def blocked_count(self) -> int:
        return sum(1 for item in self.plan if not item.rendered)

    def gate(self, name: str) -> Any:
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": DRAWING_PRODUCTION_SCHEMA,
            "package_id": self.package_id,
            "project_id": self.project_id,
            "part_model_count": len(self.part_models),
            "member_model_count": len(self.member_models),
            "assembly_model_count": len(self.assembly_models),
            "connection_model_count": len(self.connection_models),
            "part_drawings_rendered": self.rendered_part_count,
            "member_drawings_rendered": self.rendered_member_count,
            "assembly_drawings_rendered": self.rendered_assembly_count,
            "connection_drawings_rendered": self.rendered_connection_count,
            "blocked_drawing_count": self.blocked_count,
            "dimensions_supported": self.dimensions_supported,
            "callouts_supported": self.callouts_supported,
            "part_models": [item.as_mapping() for item in self.part_models],
            "member_models": [item.as_mapping() for item in self.member_models],
            "assembly_models": [
                item.as_mapping() for item in self.assembly_models],
            "connection_models": [
                item.as_mapping() for item in self.connection_models],
            "plan": [item.as_mapping() for item in self.plan],
            "qa": [item.as_mapping() for item in self.qa],
            "artifacts": [item.as_mapping() for item in self.artifacts],
            "schedule_validation": [
                item.as_mapping() for item in self.schedule_validation],
            "notes": list(self.notes),
        }

    def to_json(self) -> str:
        return json.dumps(self.as_mapping(), indent=2, sort_keys=True) + "\n"


DRAWING_PRODUCTION_SCHEMA = "steelspec-drawing-production-1"


# ======================================================================================
# Identities
# ======================================================================================
def drawing_number_for(
    package_id: str, drawing_class: str, subject_id: str, revision: str = "A",
) -> tuple[str, str]:
    if drawing_class not in DRAWING_CLASSES:
        raise ValueError(f"drawing_class must be one of {list(DRAWING_CLASSES)}.")
    prefix = {
        DRAWING_CLASS_PART: "P",
        DRAWING_CLASS_MEMBER: "M",
        DRAWING_CLASS_ASSEMBLY: "A",
        DRAWING_CLASS_PART_CANDIDATE: "C",
        DRAWING_CLASS_CONNECTION: "X",
    }[drawing_class]
    digest = _sha256_text(
        f"{package_id}|{drawing_class}|{subject_id}|{revision}")[:8].upper()
    drawing_id = f"SS-DWG-{prefix}-{digest}"
    return drawing_id, drawing_id


# ======================================================================================
# Part drawing model
# ======================================================================================
def _dimension(
    label: str, value: Any, *, citation: str | None,
    classification: str = "FACT", note: str | None = None,
) -> DrawingDimension | None:
    number = _positive(value)
    if number is None:
        return None
    return DrawingDimension(
        label=label, value_mm=number, classification=classification,
        source_citation=citation, note=note)


def _part_dimensions(part: PackagePart) -> tuple[DrawingDimension, ...]:
    citation = part.citation
    values = (
        _dimension("LENGTH", part.outline_length_mm, citation=citation),
        _dimension("WIDTH", part.outline_width_mm, citation=citation),
        _dimension("THICKNESS", part.outline_thickness_mm, citation=citation),
    )
    return tuple(item for item in values if item is not None)


def _part_holes(
    part: PackagePart, *, diameter_override_mm: float | None = None,
) -> tuple[tuple[float, float, float], ...]:
    count = part.hole_count if isinstance(part.hole_count, int) and not isinstance(
        part.hole_count, bool) and part.hole_count > 0 else None
    diameter = _positive(part.hole_diameter_mm)
    if diameter is None and diameter_override_mm is not None:
        diameter = _positive(diameter_override_mm)
    centres = part.hole_centres_mm
    if count is None or diameter is None or not isinstance(centres, (list, tuple)):
        return ()
    parsed: list[tuple[float, float, float]] = []
    for centre in centres:
        if not isinstance(centre, (list, tuple)) or len(centre) < 2:
            return ()
        x = _positive(centre[0]) if centre[0] != 0 else 0.0
        y = _positive(centre[1]) if centre[1] != 0 else 0.0
        if centre[0] is None or centre[1] is None:
            return ()
        parsed.append((float(centre[0]), float(centre[1]), diameter))
    if len(parsed) != count:
        return ()
    return tuple(parsed)


def _short_conflict_note(part: Any, field: str, statement: Any) -> str:
    """A concise production-drawing note; the full statement stays in the registers."""
    value = getattr(part, field, None)
    if field == "bolt_grade" and value is not None:
        return (
            f"{field}: recorded {value!r} is NOT admitted; detail 41/S101 prints no "
            "grade for the four M16 chemical anchors; the 2 × M16 8.8/S bolts belong "
            "to the separate web cleat SS-PT-0013; engineer confirmation required "
            "(M30C Q5).")
    return str(statement) if statement else (
        f"{field}: the recorded value is not admitted.")


def _parse_weld_evidence(value: Any) -> tuple[DrawingCallout, ...]:
    if value is None:
        return ()
    if isinstance(value, Mapping):
        text = value.get("text") or value.get("description") or value.get("verbatim")
        if text:
            return (DrawingCallout(
                kind="WELD", text=str(text), classification="FACT",
                source_citation=value.get("citation") or value.get("source")),)
        return ()
    text = str(value).strip()
    if not text:
        return ()
    return (DrawingCallout(
        kind="WELD", text=text, classification="FACT", source_citation=None),)


def _qa(
    code: str, severity: str, *, drawing_id: str, subject_id: str,
    field: str | None, statement: str, required_action: str,
    source_citation: str | None = None, classification: str = "UNRESOLVED",
) -> DrawingQA:
    return DrawingQA(
        code=code, severity=severity, drawing_id=drawing_id,
        subject_id=subject_id, field=field, statement=statement,
        required_action=required_action, source_citation=source_citation,
        classification=classification)


def _part_qa(
    part: PackagePart, drawing_id: str, *, can_render: bool,
    dimensions: Sequence[DrawingDimension], holes: Sequence[Any],
) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    subject = part.part_id
    for field, value, label in (
            ("outline_length_mm", part.outline_length_mm, "length"),
            ("outline_width_mm", part.outline_width_mm, "width"),
            ("outline_thickness_mm", part.outline_thickness_mm, "thickness")):
        if _positive(value) is None:
            records.append(_qa(
                QA_MISSING_DIMENSION, QA_SEVERITY_CRITICAL,
                drawing_id=drawing_id, subject_id=subject, field=field,
                statement=f"The plate {label} is not established.",
                required_action="Provide the explicit printed plate dimension.",
                source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if not dimensions:
        records.append(_qa(
            QA_MISSING_DIMENSION, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="outline",
            statement="No explicit plate outline dimension is available.",
            required_action="Provide the printed plate outline.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if part.material_grade is None:
        records.append(_qa(
            QA_MISSING_MATERIAL, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="material_grade",
            statement="The plate material grade is not established.",
            required_action="Provide the structural steel grade.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if part.quantity is None:
        records.append(_qa(
            QA_MISSING_QUANTITY, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="quantity",
            statement="The physical plate quantity is not established.",
            required_action="Provide the printed quantity.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if not holes:
        records.append(_qa(
            QA_MISSING_HOLE_EVIDENCE, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="holes",
            statement=(
                "Hole count, diameter and centres are not all explicitly stated; "
                "holes are withheld and no hole is inferred from a bolt designation."),
            required_action="Provide explicit hole diameter and centre evidence.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if part.bolt_quantity is None or part.bolt_size is None:
        records.append(_qa(
            QA_MISSING_FASTENER_EVIDENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="bolts",
            statement="The fastener call-out is not established.",
            required_action="Provide the printed fastener size and quantity.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if part.weld_evidence is None:
        records.append(_qa(
            QA_MISSING_WELD_EVIDENCE, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="weld_evidence",
            statement=(
                "No sourced weld requirement or NO_WELD_CONFIRMED evidence is stated."),
            required_action="Provide the weld requirement or reviewed no-weld evidence.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    if not part.citation:
        records.append(_qa(
            QA_MISSING_SOURCE_REFERENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="citation",
            statement="The part has no source citation.",
            required_action="Provide the source drawing/page/revision.",
            classification="NOT_ESTABLISHED"))
    if not part.source_id:
        records.append(_qa(
            QA_MISSING_PROVENANCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="source_id",
            statement="The part has no source identity.",
            required_action="Provide the admitted source identity.",
            classification="NOT_ESTABLISHED"))
    if part.approval_status != "APPROVED_FOR_FABRICATION":
        records.append(_qa(
            QA_MISSING_APPROVAL, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="approval",
            statement="No structured engineering approval is recorded.",
            required_action="Obtain the engineer's structured approval.",
            classification="ENGINEERING_APPROVAL_REQUIRED"))
    for field in getattr(part, "conflicted_fields", ()) or ():
        records.append(_qa(
            QA_CONFLICTED_FIELD_NOT_RESOLVED, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field=field,
            statement=(
                f"{field} is CONFLICTED. The recorded value is retained as historical "
                "capture but is not admitted; the original detail does not support it."),
            required_action=(
                "Obtain the responsible engineer's written resolution; do not infer a "
                "replacement value."),
            source_citation=part.citation, classification=CONFLICTED))
    records.append(_qa(
        QA_MISSING_FABRICATION_MARK, QA_SEVERITY_BLOCKING,
        drawing_id=drawing_id, subject_id=subject, field="fabrication_mark",
        statement=(
            f"{part.part_id} is a SteelSpec traceability identity, not an approved "
            "fabrication mark."),
        required_action="Approve the SteelSpec fabrication mark structure.",
        classification="NOT_ESTABLISHED"))
    if can_render:
        records.append(_qa(
            QA_REVIEW_ONLY, QA_SEVERITY_INFO,
            drawing_id=drawing_id, subject_id=subject, field="status",
            statement=REVIEW_BANNER,
            required_action="Retain the review banner until all fabrication evidence exists.",
            source_citation=part.citation, classification="UNRESOLVED"))
    else:
        records.append(_qa(
            QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="drawing",
            statement="The drawing is blocked by missing evidence.",
            required_action="Provide the missing evidence listed on this drawing.",
            source_citation=part.citation, classification="NOT_ESTABLISHED"))
    return tuple(records)


def build_part_drawing_model(
    package: DesignFabricationPackage, part: PackagePart, *, revision: str = "A",
    connection_drawing_numbers: Mapping[str, Sequence[str]] | None = None,
    practice: PracticeProfile | None = None,
) -> PartDrawingModel:
    drawing_id, drawing_number = drawing_number_for(
        package.identity.package_id, DRAWING_CLASS_PART, part.part_id, revision)
    status = drawing_status_for_part(part)
    can_render = status in (
        DRAWING_STATUS_FABRICATION_POSSIBLE, DRAWING_STATUS_REVIEW_POSSIBLE)
    dimensions = _part_dimensions(part)
    holes = _part_holes(part)
    callouts: list[DrawingCallout] = []
    conflicted_fields = tuple(
        getattr(part, "conflicted_fields", ()) or ())
    # Detailer Practice Layer: only when a profile is supplied, only when no hole diameter is
    # printed, and only when the hole count and centres are explicit.
    assumptions: tuple[AssumedValue, ...] = ()
    if not holes and practice is not None:
        assumed = assume_hole_diameter(
            bolt_size=part.bolt_size,
            printed_diameter_mm=part.hole_diameter_mm,
            conflicted_fields=conflicted_fields, profile=practice)
        if assumed is not None:
            assumed_holes = _part_holes(part, diameter_override_mm=assumed.value)
            if assumed_holes:
                holes = assumed_holes
                assumptions = (assumed,)
    field_status = dict(getattr(part, "field_status", {}) or {})
    conflict_statements = dict(
        getattr(part, "conflict_statements", {}) or {})
    bolt_grade_conflict = "bolt_grade" in conflicted_fields
    if part.bolt_quantity is not None and part.bolt_size is not None:
        if bolt_grade_conflict:
            fastener_text = (
                f"{part.bolt_quantity} × {part.bolt_size} — GRADE CONFLICTED "
                "(8.8 RECORDED, NOT ESTABLISHED); HOLE DIAMETER NOT STATED")
            fastener_classification = CONFLICTED
        else:
            fastener_text = (
                f"{part.bolt_quantity} × {part.bolt_size}"
                + (f" {part.bolt_grade}" if part.bolt_grade else "")
                + " — NOMINAL DESIGNATION ONLY; HOLE DIAMETER NOT STATED")
            fastener_classification = "FACT"
        if assumptions:
            fastener_text = fastener_text.replace(
                "HOLE DIAMETER NOT STATED", assumptions[0].drawing_text())
        callouts.append(DrawingCallout(
            kind="FASTENER", text=fastener_text,
            classification=fastener_classification,
            source_citation=part.citation))
    for field in conflicted_fields:
        statement = conflict_statements.get(field) or (
            f"{field} is CONFLICTED; the recorded value is not admitted.")
        callouts.append(DrawingCallout(
            kind="CONFLICT", text=f"CONFLICT — {field}: {statement}",
            classification=CONFLICTED, source_citation=part.citation))
    callouts.extend(_parse_weld_evidence(part.weld_evidence))
    for item in assumptions:
        callouts.append(DrawingCallout(
            kind="ASSUMPTION", text=item.drawing_text(),
            classification=STATUS_ASSUMED, source_citation=item.source_citation))
    blockers = tuple(
        f"missing {field}" for field in part.missing_fields) + tuple(
        f"conflicted {field}" for field in conflicted_fields)
    if status == DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION:
        blockers += (
            "the physical component count / separation is an unresolved engineering "
            "decision.",)
    length = _positive(part.outline_length_mm)
    width = _positive(part.outline_width_mm)
    thickness = _positive(part.outline_thickness_mm)
    views: list[DrawingView] = []
    if can_render and length and width and thickness:
        views = [
            DrawingView("FRONT VIEW", "FRONT", length, width,
                        dimensions=("LENGTH", "WIDTH"), holes=holes,
                        holes_assumed=bool(assumptions)),
            DrawingView("SIDE VIEW", "SIDE", length, thickness,
                        dimensions=("LENGTH", "THICKNESS")),
            DrawingView("PLAN VIEW", "PLAN", width, thickness,
                        dimensions=("WIDTH", "THICKNESS")),
        ]
    notes = tuple(
        [f"DETAIL: {part.detail_reference or 'NOT STATED'}",
         f"COMPONENT ROLE: {part.component_role}",
         f"EVIDENCE STATUS: {part.package_status}",
         f"SOURCE: {part.citation or 'NOT RECORDED'}"]
        + [f"ASSUMED ({item.rule_id}): {item.note_text()}" for item in assumptions]
        + [f"RECOVERY: {item}" for item in part.recovery_ids]
        + [f"CONNECTION DRAWING: {item}" for item in (
            connection_drawing_numbers or {}).get(part.part_id, ())]
        + [f"MISSING: {item}" for item in part.missing_fields]
        + [
            f"CONFLICT: {_short_conflict_note(part, field, conflict_statements.get(field))}"
            for field in conflicted_fields])
    qa = _part_qa(part, drawing_id, can_render=can_render,
                  dimensions=dimensions, holes=holes)
    return PartDrawingModel(
        drawing_id=drawing_id,
        drawing_number=drawing_number,
        drawing_class=DRAWING_CLASS_PART,
        part_id=part.part_id,
        source_component_id=part.source_component_id,
        detail_reference=part.detail_reference,
        component_role=part.component_role,
        revision=revision,
        status=status,
        can_render=can_render,
        review_banner=True,
        dimensions=dimensions,
        callouts=tuple(callouts),
        holes=holes,
        material=_material_text(part.material_grade),
        quantity=_whole_quantity(part.quantity),
        views=tuple(views),
        source_ids=(part.source_id,) if part.source_id else (),
        citations=(part.citation,) if part.citation else (),
        evidence_status=part.package_status,
        notes=notes,
        blockers=blockers,
        qa=qa,
        recovery_ids=part.recovery_ids,
        connection_drawing_numbers=tuple(
            (connection_drawing_numbers or {}).get(part.part_id, ())),
        conflicted_fields=conflicted_fields,
        field_status=field_status,
        conflict_statements=conflict_statements,
        assumptions=assumptions,
    )


# ======================================================================================
# Member drawing model
# ======================================================================================
def _section_profile(
    section: str | None, catalogue: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    if not section:
        return None, None
    from app.engineering_data.section_catalogue import CatalogueMatcher

    row = (CatalogueMatcher(catalogue=catalogue) if catalogue is not None
           else CatalogueMatcher()).match(section)
    if not row:
        # M15 — an explicitly dimensioned designation (SHS/RHS/EA/FLAT) states its own
        # geometry. A UB/UC/PFC weight designation does not; that remains unresolved.
        from app.cad_engine.designation_section_profile import (
            profile_from_designation,
        )

        return profile_from_designation(section)
    family = str(row.get("family") or "").upper()
    if family in ("UB", "UC", "W", "WB", "WC"):
        return {
            "shape": "I", "family": family,
            "depth": row.get("depth"), "width": row.get("flange_width"),
            "flange_thickness": row.get("flange_thickness"),
            "web_thickness": row.get("web_thickness"),
        }, family
    if family in ("PFC", "CHANNEL", "C"):
        return {
            "shape": "CHANNEL", "family": family,
            "depth": row.get("depth"), "width": row.get("flange_width"),
            "flange_thickness": row.get("flange_thickness"),
            "web_thickness": row.get("web_thickness"),
        }, family
    if family in ("SHS", "RHS", "TUBE", "SQUARE", "RECTANGULAR"):
        return {
            "shape": "TUBE", "family": family,
            "depth": row.get("depth") or row.get("height"),
            "width": row.get("width") or row.get("flange_width"),
            "wall_thickness": row.get("wall_thickness") or row.get("thickness"),
        }, family
    if family in ("EA", "ANGLE", "L"):
        return {
            "shape": "ANGLE", "family": family,
            "depth": row.get("depth") or row.get("leg_size"),
            "width": row.get("width") or row.get("leg_size"),
            "thickness": row.get("thickness"),
        }, family
    if family in ("FL", "FLAT", "PL", "PLATE", "FLAT BAR"):
        return {
            "shape": "FLAT", "family": family,
            "width": row.get("width"), "thickness": row.get("thickness"),
        }, family
    return None, family or None


def _member_qa(
    member: PackageMember, drawing_id: str, *, can_render: bool,
    profile: Mapping[str, Any] | None,
) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    subject = member.member_id
    if _positive(member.length_mm) is None:
        records.append(_qa(
            QA_MISSING_DIMENSION, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="length_mm",
            statement="The member length is not established.",
            required_action="Provide the explicit member length.",
            classification="NOT_ESTABLISHED"))
    if not member.section:
        records.append(_qa(
            QA_MISSING_SECTION_PROFILE, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="section",
            statement="No member section is established.",
            required_action="Provide the admitted section designation.",
            classification="NOT_ESTABLISHED"))
    elif profile is None:
        records.append(_qa(
            QA_MISSING_SECTION_PROFILE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="section_profile",
            statement=(
                f"Section {member.section!r} is not answered by the reference catalogue; "
                "no profile geometry is invented."),
            required_action="Provide verified section geometry.",
            classification="NOT_ESTABLISHED"))
    if member.grade is None:
        records.append(_qa(
            QA_MISSING_MATERIAL, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="grade",
            statement="The member material grade is not established.",
            required_action="Provide the structural steel grade.",
            classification="NOT_ESTABLISHED"))
    if member.quantity is None:
        records.append(_qa(
            QA_MISSING_QUANTITY, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="quantity",
            statement="The member quantity is not established.",
            required_action="Provide the member quantity.",
            classification="NOT_ESTABLISHED"))
    if member.orientation is None:
        records.append(_qa(
            QA_MISSING_MEMBER_GEOMETRY, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="orientation",
            statement="The member orientation is not established.",
            required_action="Provide explicit member orientation evidence.",
            classification="NOT_ESTABLISHED"))
    if not member.detail_reference:
        records.append(_qa(
            QA_MISSING_CONNECTION_REFERENCE, QA_SEVERITY_INFO,
            drawing_id=drawing_id, subject_id=subject, field="detail_reference",
            statement="No connection detail reference is stated for this member.",
            required_action="Provide the printed detail reference if one exists.",
            classification="NOT_ESTABLISHED"))
    if not member.citations:
        records.append(_qa(
            QA_MISSING_SOURCE_REFERENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="citations",
            statement="The member has no source citation.",
            required_action="Provide the source drawing/page/revision.",
            classification="NOT_ESTABLISHED"))
    if not member.source_ids:
        records.append(_qa(
            QA_MISSING_PROVENANCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="source_ids",
            statement="The member has no source identity.",
            required_action="Provide the admitted source identity.",
            classification="NOT_ESTABLISHED"))
    records.append(_qa(
        QA_MISSING_APPROVAL, QA_SEVERITY_CRITICAL,
        drawing_id=drawing_id, subject_id=subject, field="approval",
        statement="No structured engineering approval is recorded.",
        required_action="Obtain the engineer's structured approval.",
        classification="ENGINEERING_APPROVAL_REQUIRED"))
    records.append(_qa(
        QA_MISSING_FABRICATION_MARK, QA_SEVERITY_BLOCKING,
        drawing_id=drawing_id, subject_id=subject, field="fabrication_mark",
        statement=(
            f"{member.member_id} is a SteelSpec traceability identity, not an approved "
            "fabrication mark."),
        required_action="Approve the SteelSpec fabrication mark structure.",
        classification="NOT_ESTABLISHED"))
    if can_render:
        records.append(_qa(
            QA_REVIEW_ONLY, QA_SEVERITY_INFO,
            drawing_id=drawing_id, subject_id=subject, field="status",
            statement=REVIEW_BANNER,
            required_action="Retain the review banner until all fabrication evidence exists.",
            classification="UNRESOLVED"))
    else:
        records.append(_qa(
            QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="drawing",
            statement="The member drawing is blocked by missing evidence.",
            required_action="Provide the missing member evidence.",
            classification="NOT_ESTABLISHED"))
    return tuple(records)


def build_member_drawing_model(
    package: DesignFabricationPackage, member: PackageMember, *,
    revision: str = "A",
    connection_drawing_numbers: Mapping[str, Sequence[str]] | None = None,
) -> MemberDrawingModel:
    drawing_id, drawing_number = drawing_number_for(
        package.identity.package_id, DRAWING_CLASS_MEMBER, member.member_id, revision)
    status = drawing_status_for_member(member)
    profile, family = _section_profile(member.section)
    can_render = status == DRAWING_STATUS_REVIEW_POSSIBLE and profile is not None
    blockers: list[str] = []
    if _positive(member.length_mm) is None:
        blockers.append("missing length")
    if not member.section:
        blockers.append("missing section")
    elif profile is None:
        blockers.append("section profile not resolved")
    if member.grade is None:
        blockers.append("missing grade")
    if member.quantity is None:
        blockers.append("missing quantity")
    if not can_render and not blockers:
        blockers.append("member drawing requires all explicit evidence")
    length = _positive(member.length_mm)
    depth = _positive(profile.get("depth")) if profile else None
    width = _positive(profile.get("width")) if profile else None
    dimensions: tuple[DrawingDimension, ...] = ()
    views: tuple[DrawingView, ...] = ()
    if can_render and length:
        dimensions = (DrawingDimension(
            label="MEMBER LENGTH", value_mm=length, classification="FACT",
            source_citation=member.citations[0] if member.citations else None),)
        views = (
            DrawingView(
                "MEMBER ELEVATION", "ELEVATION", length, depth,
                dimensions=("MEMBER LENGTH",),
                note=f"SECTION {member.section}"),
            DrawingView(
                "END VIEW", "END", width, depth, profile=profile,
                note=f"SECTION {member.section} — SCHEMATIC PROFILE"),
        )
    callouts: list[DrawingCallout] = []
    if member.section:
        callouts.append(DrawingCallout(
            "SECTION", member.section, "FACT",
            member.citations[0] if member.citations else None))
    if member.grade:
        callouts.append(DrawingCallout(
            "MATERIAL", member.grade, "FACT",
            member.citations[0] if member.citations else None))
    if member.quantity:
        callouts.append(DrawingCallout(
            "QUANTITY", str(member.quantity), "FACT",
            member.citations[0] if member.citations else None))
    if member.detail_reference:
        callouts.append(DrawingCallout(
            "CONNECTION", member.detail_reference, "FACT",
            member.citations[0] if member.citations else None))
    notes = tuple(
        [f"SOURCE MARK: {member.source_mark}",
         f"EVIDENCE STATUS: {member.evidence_status}",
         f"ORIENTATION: {member.orientation if member.orientation is not None else 'NOT ESTABLISHED'}",
         f"DETAIL: {member.detail_reference or 'NOT STATED'}"]
        + [f"SOURCE: {item}" for item in member.citations]
        + [f"CONNECTION DRAWING: {item}" for item in (
            connection_drawing_numbers or {}).get(member.member_id, ())]
        + [f"MISSING: {item}" for item in member.missing_fields])
    qa = _member_qa(member, drawing_id, can_render=can_render, profile=profile)
    return MemberDrawingModel(
        drawing_id=drawing_id,
        drawing_number=drawing_number,
        drawing_class=DRAWING_CLASS_MEMBER,
        member_id=member.member_id,
        source_mark=member.source_mark,
        section=member.section,
        member_type=member.member_type,
        length_mm=length,
        grade=member.grade,
        quantity=member.quantity,
        orientation=member.orientation,
        detail_reference=member.detail_reference,
        revision=revision,
        status=status,
        can_render=can_render,
        review_banner=True,
        dimensions=dimensions,
        callouts=tuple(callouts),
        views=views,
        source_ids=tuple(member.source_ids),
        citations=tuple(member.citations),
        evidence_status=member.evidence_status,
        notes=notes,
        blockers=tuple(blockers),
        qa=qa,
        connection_drawing_numbers=tuple(
            (connection_drawing_numbers or {}).get(member.member_id, ())),
    )


# ======================================================================================
# Assembly drawing model
# ======================================================================================
def _placement_mapping(item: PlacementEvidence) -> dict[str, Any]:
    return {
        "member_id": item.member_id,
        "x_mm": item.x_mm,
        "y_mm": item.y_mm,
        "z_mm": item.z_mm,
        "rotation_z_deg": item.rotation_z_deg,
        "source_id": item.source_id,
        "citation": item.citation,
        "classification": item.classification,
    }


def _valid_placement(item: PlacementEvidence) -> bool:
    return bool(
        _text(item.member_id)
        and isinstance(item.x_mm, (int, float)) and not isinstance(item.x_mm, bool)
        and isinstance(item.y_mm, (int, float)) and not isinstance(item.y_mm, bool)
        and isinstance(item.z_mm, (int, float)) and not isinstance(item.z_mm, bool)
        and isinstance(item.rotation_z_deg, (int, float))
        and not isinstance(item.rotation_z_deg, bool)
        and math.isfinite(float(item.x_mm)) and math.isfinite(float(item.y_mm))
        and math.isfinite(float(item.z_mm))
        and math.isfinite(float(item.rotation_z_deg))
        and _text(item.source_id) and _text(item.citation)
        and item.classification in ("FACT", "DERIVED"))


def _assembly_qa(
    assembly: PackageAssembly, drawing_id: str, *, can_render: bool,
    blockers: Sequence[str],
) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    subject = assembly.assembly_id
    if not assembly.member_ids:
        records.append(_qa(
            QA_MISSING_MEMBER_GEOMETRY, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="members",
            statement="The assembly has no admitted member identity.",
            required_action="Provide admitted assembly membership.",
            classification="NOT_ESTABLISHED"))
    if any("placement" in item for item in blockers):
        records.append(_qa(
            QA_MISSING_ASSEMBLY_PLACEMENT, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="placement",
            statement="Explicit member placement/orientation evidence is absent.",
            required_action=(
                "Provide cited member placements in a declared coordinate frame."),
            classification="NOT_ESTABLISHED"))
    if any("missing length" in item or "missing section" in item for item in blockers):
        records.append(_qa(
            QA_MISSING_MEMBER_GEOMETRY, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="member_geometry",
            statement="One or more assembly members lack section/length evidence.",
            required_action="Provide the missing member geometry.",
            classification="NOT_ESTABLISHED"))
    records.append(_qa(
        QA_MISSING_APPROVAL, QA_SEVERITY_CRITICAL,
        drawing_id=drawing_id, subject_id=subject, field="approval",
        statement="No structured engineering approval is recorded.",
        required_action="Obtain the engineer's structured approval.",
        classification="ENGINEERING_APPROVAL_REQUIRED"))
    if can_render:
        records.append(_qa(
            QA_REVIEW_ONLY, QA_SEVERITY_INFO,
            drawing_id=drawing_id, subject_id=subject, field="status",
            statement=REVIEW_BANNER,
            required_action="Retain the review banner until all fabrication evidence exists.",
            classification="UNRESOLVED"))
    else:
        records.append(_qa(
            QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="drawing",
            statement="The assembly drawing is blocked.",
            required_action="Provide the missing assembly evidence.",
            classification="NOT_ESTABLISHED"))
    return tuple(records)


def build_assembly_drawing_model(
    package: DesignFabricationPackage,
    assembly: PackageAssembly,
    *,
    placements: Sequence[PlacementEvidence] = (),
    revision: str = "A",
) -> AssemblyDrawingModel:
    drawing_id, drawing_number = drawing_number_for(
        package.identity.package_id, DRAWING_CLASS_ASSEMBLY,
        assembly.assembly_id, revision)
    members = {item.member_id: item for item in package.members}
    placement_by_member = {
        item.member_id: item for item in placements
        if isinstance(item, PlacementEvidence)}
    blockers: list[str] = []
    for member_id in assembly.member_ids:
        member = members.get(member_id)
        if member is None:
            blockers.append(f"broken member reference {member_id}")
            continue
        if _positive(member.length_mm) is None:
            blockers.append(f"{member.source_mark}: missing length")
        if not member.section:
            blockers.append(f"{member.source_mark}: missing section")
        if _positive(member.length_mm) is not None and not member.source_ids:
            blockers.append(f"{member.source_mark}: missing source provenance")
        placement = placement_by_member.get(member_id)
        if placement is None:
            blockers.append(f"{member.source_mark}: missing placement")
        elif not _valid_placement(placement):
            blockers.append(f"{member.source_mark}: invalid placement evidence")
    can_render = bool(assembly.member_ids) and not blockers
    status = (
        DRAWING_STATUS_REVIEW_POSSIBLE if can_render
        else DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE)
    bom: list[dict[str, Any]] = []
    view_placements: list[dict[str, Any]] = []
    connection_refs: list[str] = []
    source_ids: list[str] = []
    citations: list[str] = []
    for position, member_id in enumerate(assembly.member_ids, start=1):
        member = members.get(member_id)
        if member is None:
            continue
        profile, _ = _section_profile(member.section)
        depth = _positive(profile.get("depth")) if profile else None
        width = _positive(profile.get("width")) if profile else None
        placement = placement_by_member.get(member_id)
        bom.append({
            "item": position,
            "balloon": str(position),
            "member_id": member.member_id,
            "source_mark": member.source_mark,
            "section": member.section,
            "length_mm": member.length_mm,
            "quantity": member.quantity,
            "grade": member.grade,
            "source": member.citations[0] if member.citations else None,
        })
        if placement is not None and _valid_placement(placement):
            view_placements.append({
                "balloon": str(position),
                "member_id": member.member_id,
                "source_mark": member.source_mark,
                "x_mm": float(placement.x_mm),
                "y_mm": float(placement.y_mm),
                "z_mm": float(placement.z_mm),
                "rotation_z_deg": float(placement.rotation_z_deg),
                "length_mm": member.length_mm,
                "depth_mm": depth,
                "width_mm": width,
            })
            source_ids.append(placement.source_id)
            citations.append(placement.citation)
        if member.detail_reference:
            connection_refs.append(
                f"{member.source_mark}: {member.detail_reference}")
        source_ids.extend(member.source_ids)
        citations.extend(member.citations)
    views: tuple[DrawingView, ...] = ()
    if can_render:
        views = (DrawingView(
            "ASSEMBLY PLAN", "ASSEMBLY_PLAN", None, None,
            placements=tuple(view_placements),
            note="PLAN VIEW — MEMBER POSITIONS FROM CITED PLACEMENT EVIDENCE"),)
    notes = tuple(
        [f"ASSEMBLY REFERENCE: {assembly.source_reference}",
         f"PACKAGE ASSEMBLY STATUS: {assembly.drawing_status}",
         "PLAN VIEW IS NOT A FABRICATION GEOMETRY CERTIFICATE"]
        + [f"CONNECTION: {item}" for item in connection_refs]
        + [f"SOURCE: {item}" for item in sorted(set(citations))])
    qa = list(_assembly_qa(
        assembly, drawing_id, can_render=can_render, blockers=blockers))
    if blockers:
        qa.append(_qa(
            QA_MISSING_ASSEMBLY_PLACEMENT if any("placement" in item for item in blockers)
            else QA_MISSING_MEMBER_GEOMETRY,
            QA_SEVERITY_CRITICAL, drawing_id=drawing_id,
            subject_id=assembly.assembly_id, field="blockers",
            statement="; ".join(blockers),
            required_action="Resolve every listed assembly blocker.",
            classification="NOT_ESTABLISHED"))
    return AssemblyDrawingModel(
        drawing_id=drawing_id,
        drawing_number=drawing_number,
        drawing_class=DRAWING_CLASS_ASSEMBLY,
        assembly_id=assembly.assembly_id,
        source_reference=assembly.source_reference,
        revision=revision,
        status=status,
        can_render=can_render,
        review_banner=True,
        member_ids=tuple(assembly.member_ids),
        placements=tuple(view_placements),
        bom=tuple(bom),
        connection_references=tuple(connection_refs),
        views=views,
        source_ids=tuple(dict.fromkeys(source_ids)),
        citations=tuple(dict.fromkeys(citations)),
        notes=notes,
        blockers=tuple(blockers),
        qa=tuple(qa),
    )


# ======================================================================================
# Connection drawing model
# ======================================================================================
CONNECTION_CATEGORIES = (
    "BEAM_TO_BEAM_CONNECTION",
    "BEAM_TO_COLUMN_CONNECTION",
    "COLUMN_BASE_CONNECTION",
    "END_PLATE_CONNECTION",
    "CLEAT_CONNECTION",
    "CAP_PLATE_CONNECTION",
    "STIFFENER_CONNECTION",
    "ANCHORED_CONNECTION",
    "WELDED_CONNECTION",
    "MIXED_CONNECTION",
    "GENERAL_CONNECTION",
)


def _plate_types(connection: PackageConnection) -> tuple[str, ...]:
    return tuple(
        str(item.get("type") or "").lower()
        for item in connection.plates if isinstance(item, Mapping))


def connection_category(
    connection: PackageConnection, package: DesignFabricationPackage | None = None,
) -> str:
    text = str(connection.connection_type or "").lower()
    plates = _plate_types(connection)
    if any("stiffener" in item for item in plates):
        return "STIFFENER_CONNECTION"
    if any(item in ("concrete", "slab", "wall") for item in text.split()):
        return "ANCHORED_CONNECTION"
    if "concrete" in text or "slab" in text or "wall" in text:
        return "ANCHORED_CONNECTION"
    if any("base" in item for item in plates):
        return "COLUMN_BASE_CONNECTION"
    if any("cap" in item or "top" in item for item in plates):
        return "CAP_PLATE_CONNECTION"
    if any("cleat" in item or "ribbon" in item for item in plates):
        return "CLEAT_CONNECTION"
    if any("end" in item for item in plates):
        return "END_PLATE_CONNECTION"
    if "weld" in text and not connection.plates:
        return "WELDED_CONNECTION"
    if "mixed" in text:
        return "MIXED_CONNECTION"
    if package is not None and connection.connects_members:
        members = {
            item.source_mark: item for item in package.members}
        types = {
            (members[mark].member_type or "").lower()
            for mark in connection.connects_members if mark in members}
        if "column" in types and "beam" in types:
            return "BEAM_TO_COLUMN_CONNECTION"
        if types and types <= {"beam"} and len(connection.connects_members) >= 2:
            return "BEAM_TO_BEAM_CONNECTION"
    return "GENERAL_CONNECTION"


def _valid_connection_detail(value: str | None) -> tuple[bool, str | None]:
    if not _text(value):
        return False, "no detail reference is stated"
    normalized = str(value).strip()
    if "refer" in normalized.lower() or "engineer" in normalized.lower():
        return False, (
            "the detail reference refers the reader to an engineer/detail that is "
            "not admitted design evidence")
    if re.search(r"\b\d{1,4}/[A-Za-z]\d{2,4}\b", normalized):
        return True, None
    if re.match(r"(?i)^detail\s+\d+", normalized):
        return True, "the detail reference is not in sheet/detail format"
    return False, "the detail reference is not a recognisable design detail reference"


PLATE_OUTLINE_NOT_ESTABLISHED = "PLATE OUTLINE NOT ESTABLISHED — EVIDENCE INCOMPLETE"

_PLATE_LINE_FIELDS = (
    ("LENGTH (MM)", "depth_mm"), ("WIDTH (MM)", "width_mm"),
    ("THICKNESS (MM)", "thickness_mm"))
_PLATE_KNOWN_KEYS = frozenset({"type"} | {key for _, key in _PLATE_LINE_FIELDS})


def _plain_value(value: Any) -> str:
    """Readable text for a printed value; never a Python container repr."""
    if value is None:
        return "NOT STATED"
    if isinstance(value, Mapping):
        return ", ".join(
            f"{str(key).upper()} {_plain_value(item)}"
            for key, item in value.items()) or "NOT STATED"
    if isinstance(value, (list, tuple, set, frozenset)):
        return ", ".join(_plain_value(item) for item in value) or "NOT STATED"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def plate_evidence_line(index: int, plate: Any) -> str:
    """One structured LABEL VALUE line for a plate record as printed.

    Replaces the raw ``dict`` text. A dimension that is absent or not a positive number
    is shown as NOT ESTABLISHED; nothing is filled in or converted.
    """
    if not isinstance(plate, Mapping):
        return f"PLATE {index}: RECORD NOT READABLE"
    parts = [f"TYPE {_plain_value(plate.get('type')).upper()}"]
    for label, key in _PLATE_LINE_FIELDS:
        number = _positive(plate.get(key))
        if number is not None:
            parts.append(f"{label} {_plain_value(number)}")
        elif plate.get(key) is None:
            parts.append(f"{label} NOT ESTABLISHED")
        else:
            parts.append(
                f"{label} NOT ESTABLISHED (PRINTED {_plain_value(plate.get(key))}"
                " IS NOT USABLE)")
    for key in sorted(str(item) for item in plate if item not in _PLATE_KNOWN_KEYS):
        parts.append(f"{key.upper()} {_plain_value(plate.get(key))}")
    return f"PLATE {index}: " + "; ".join(parts)


def _plate_dimensions(connection: PackageConnection) -> tuple[DrawingDimension, ...]:
    rows: list[DrawingDimension] = []
    for index, plate in enumerate(connection.plates, start=1):
        if not isinstance(plate, Mapping):
            continue
        for label, key in (
                ("LENGTH", "depth_mm"), ("WIDTH", "width_mm"),
                ("THICKNESS", "thickness_mm")):
            number = _positive(plate.get(key))
            if number is None:
                continue
            rows.append(DrawingDimension(
                label=f"PLATE {index} {label}", value_mm=number,
                classification="FACT", source_citation=connection.citation,
                note=f"printed plate record {plate.get('type') or 'plate'}"))
    return tuple(rows)


def _complete_plate_outline(
    connection: PackageConnection,
) -> tuple[float, float, float] | None:
    for plate in connection.plates:
        if not isinstance(plate, Mapping):
            continue
        length = _positive(plate.get("depth_mm"))
        width = _positive(plate.get("width_mm"))
        thickness = _positive(plate.get("thickness_mm"))
        if length and width and thickness:
            return length, width, thickness
    return None


def _connection_callouts(connection: PackageConnection, *,
                         structured_text: bool = False) -> tuple[DrawingCallout, ...]:
    callouts: list[DrawingCallout] = []
    for bolt in connection.bolts:
        if not isinstance(bolt, Mapping):
            continue
        size = _text(bolt.get("size"))
        quantity = bolt.get("quantity")
        grade = _text(bolt.get("grade"))
        if size is None and quantity is None and grade is None:
            continue
        quantity_text = (
            str(quantity) if isinstance(quantity, int)
            and not isinstance(quantity, bool) and quantity > 0
            else "QUANTITY NOT ESTABLISHED")
        callouts.append(DrawingCallout(
            kind="FASTENER",
            text=(
                f"{quantity_text} × {size or 'SIZE NOT ESTABLISHED'}"
                + (f" {grade}" if grade else "")
                + " — NOMINAL DESIGNATION ONLY; HOLE DIAMETER NOT STATED"),
            classification=(
                "FACT" if isinstance(quantity, int) and not isinstance(quantity, bool)
                and quantity > 0 and size else "UNRESOLVED"),
            source_citation=connection.citation))
    for weld in connection.welds:
        if not isinstance(weld, Mapping):
            continue
        if structured_text:
            text = weld_text(weld_facts(weld)) if any(weld.values()) else None
        else:
            text = (
                weld.get("verbatim") or weld.get("description")
                or " ".join(str(item) for item in weld.values() if item))
        if text:
            callouts.append(DrawingCallout(
                kind="WELD", text=str(text), classification="FACT",
                source_citation=connection.citation))
    return tuple(callouts)


def _connection_qa(
    connection: PackageConnection, drawing_id: str, *,
    can_render: bool, detail_valid: bool, outline,
    member_ids: Sequence[str], broken_part_ids: Sequence[str],
    conflicting_revision: bool = False, unsupported_geometry: bool = False,
) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    subject = connection.connection_id
    if not detail_valid:
        records.append(_qa(
            QA_MISSING_DETAIL_REFERENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject,
            field="detail_reference",
            statement=(
                f"Detail reference {connection.detail_reference!r} is not usable."),
            required_action="Provide the printed detail reference.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    if not connection.citation or not connection.drawing_number or not connection.revision:
        records.append(_qa(
            QA_MISSING_SOURCE_REFERENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="citation",
            statement="The connection has no complete source citation.",
            required_action="Provide source drawing, page and revision.",
            classification="NOT_ESTABLISHED"))
    if not connection.connects_members and not connection.cited_by_marks:
        records.append(_qa(
            QA_MISSING_MEMBER_IDENTITY, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="members",
            statement="No connected member identity is established.",
            required_action="Provide the printed member association.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    if connection.assembly_applicability != "ASSERTED_BY_MEMBER":
        records.append(_qa(
            QA_UNRESOLVED_CONNECTION_APPLICABILITY, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject,
            field="applicability",
            statement=(
                "The printed detail's member/assembly applicability is unresolved."),
            required_action=(
                "Confirm which member(s) the detail applies to; a shared sheet is "
                "not application evidence."),
            source_citation=connection.citation,
            classification="UNRESOLVED"))
    if outline is None:
        records.append(_qa(
            QA_MISSING_PLATE_GEOMETRY, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="plates",
            statement=(
                "No plate has a complete explicit outline; plate geometry is "
                "withheld."),
            required_action="Provide the printed plate length, width and thickness.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    if not _plate_dimensions(connection):
        records.append(_qa(
            QA_MISSING_DIMENSION, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="dimensions",
            statement="No explicit connection/plate dimension is captured.",
            required_action="Provide explicit printed dimensions.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    records.append(_qa(
        QA_MISSING_HOLE_EVIDENCE, QA_SEVERITY_BLOCKING,
        drawing_id=drawing_id, subject_id=subject, field="holes",
        statement=(
            "No connection hole diameter/centre evidence is captured; holes are "
            "withheld and are never inferred from a bolt designation."),
        required_action="Provide explicit hole geometry.",
        source_citation=connection.citation,
        classification="NOT_ESTABLISHED"))
    if not connection.bolts:
        records.append(_qa(
            QA_MISSING_FASTENER_EVIDENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="bolts",
            statement="No bolt/fastener call-out is captured.",
            required_action="Provide the printed fastener call-out.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    if not connection.welds:
        records.append(_qa(
            QA_MISSING_WELD_EVIDENCE, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="welds",
            statement=(
                "No weld call-out is captured. An absent call-out is not proof that "
                "no weld is required."),
            required_action="Provide the weld requirement or NO_WELD evidence.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    for part_id in broken_part_ids:
        records.append(_qa(
            QA_BROKEN_REFERENCE, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="part_ids",
            statement=f"Broken part reference {part_id!r}.",
            required_action="Restore the part identity or remove the reference.",
            classification="UNRESOLVED"))
    if conflicting_revision:
        records.append(_qa(
            QA_CONFLICTING_REVISION, QA_SEVERITY_CRITICAL,
            drawing_id=drawing_id, subject_id=subject, field="revision",
            statement=(
                "The connection source revision differs from the connected member "
                "citations; governing-revision applicability is unresolved."),
            required_action="Confirm the governing revision with the engineer.",
            source_citation=connection.citation,
            classification="UNRESOLVED"))
    if unsupported_geometry:
        records.append(_qa(
            QA_UNSUPPORTED_GEOMETRY, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="geometry",
            statement=(
                "A captured plate dimension is not a positive finite value; it is "
                "not drawn or corrected."),
            required_action="Provide the valid explicit dimension.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    records.append(_qa(
        QA_MISSING_APPROVAL, QA_SEVERITY_CRITICAL,
        drawing_id=drawing_id, subject_id=subject, field="approval",
        statement="No structured engineering approval is recorded.",
        required_action="Obtain the engineer's structured approval.",
        classification="ENGINEERING_APPROVAL_REQUIRED"))
    if can_render:
        records.append(_qa(
            QA_REVIEW_ONLY, QA_SEVERITY_INFO,
            drawing_id=drawing_id, subject_id=subject, field="status",
            statement=REVIEW_BANNER,
            required_action=(
                "Retain the review banner until the connection is engineered and "
                "approved."),
            source_citation=connection.citation, classification="UNRESOLVED"))
    else:
        records.append(_qa(
            QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=subject, field="drawing",
            statement="The connection drawing is blocked.",
            required_action="Provide the missing connection evidence.",
            source_citation=connection.citation,
            classification="NOT_ESTABLISHED"))
    return tuple(records)


def build_connection_drawing_model(
    package: DesignFabricationPackage,
    connection: PackageConnection,
    *,
    revision: str = "A",
    part_drawing_numbers: Mapping[str, Sequence[str]] | None = None,
    member_drawing_numbers: Mapping[str, Sequence[str]] | None = None,
    structured_text: bool = False,
) -> ConnectionDrawingModel:
    drawing_id, drawing_number = drawing_number_for(
        package.identity.package_id, DRAWING_CLASS_CONNECTION,
        connection.connection_id, revision)
    detail_valid, detail_note = _valid_connection_detail(
        connection.detail_reference)
    outline = _complete_plate_outline(connection)
    has_evidence = bool(
        connection.plates or connection.bolts or connection.welds)
    source_complete = bool(
        connection.citation and connection.drawing_number and connection.revision)
    can_render = bool(detail_valid and source_complete and has_evidence)
    status = (
        DRAWING_STATUS_REVIEW_POSSIBLE if can_render else
        DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE)
    if not detail_valid and "engineer" in str(
            connection.detail_reference or "").lower():
        status = DRAWING_STATUS_BLOCKED_UNRESOLVED_DECISION

    members = {item.source_mark: item for item in package.members}
    member_ids = tuple(
        members[mark].member_id
        for mark in connection.connects_members if mark in members)
    member_numbers = tuple(
        number for member_id in member_ids
        for number in (member_drawing_numbers or {}).get(member_id, ()))
    part_numbers = tuple(
        number for part_id in connection.part_ids
        for number in (part_drawing_numbers or {}).get(part_id, ()))
    assembly_ids = tuple(sorted({
        assembly_id
        for member_id in member_ids
        for member in package.members
        if member.member_id == member_id
        for assembly_id in member.assembly_ids
    }))
    parts = {item.part_id: item for item in package.parts}
    broken_part_ids = tuple(
        part_id for part_id in connection.part_ids if part_id not in parts)
    member_revisions = {
        citation_revision
        for member_id in member_ids
        for member in package.members if member.member_id == member_id
        for citation in member.citations
        for citation_revision in [str(citation).rstrip().split("rev ")[-1]]
        if "rev " in str(citation)
    }
    conflicting_revision = bool(
        connection.revision and member_revisions
        and (len(member_revisions) > 1
             or connection.revision not in member_revisions))
    unsupported_geometry = any(
        isinstance(plate, Mapping)
        and any(
            isinstance(plate.get(key), (int, float))
            and not isinstance(plate.get(key), bool)
            and float(plate.get(key)) <= 0
            for key in ("depth_mm", "width_mm", "thickness_mm"))
        for plate in connection.plates)
    dimensions = _plate_dimensions(connection)
    callouts = _connection_callouts(connection, structured_text=structured_text)
    views: list[DrawingView] = []
    if can_render and outline:
        length, width, thickness = outline
        views = [
            DrawingView("PLAN VIEW", "PLAN", length, width,
                        dimensions=("LENGTH", "WIDTH")),
            DrawingView("ELEVATION", "FRONT", length, thickness,
                        dimensions=("LENGTH", "THICKNESS")),
            DrawingView("SIDE VIEW", "SIDE", width, thickness,
                        dimensions=("WIDTH", "THICKNESS")),
        ]
    elif can_render:
        if structured_text:
            evidence_lines = [PLATE_OUTLINE_NOT_ESTABLISHED] + [
                plate_evidence_line(index, plate)
                for index, plate in enumerate(connection.plates, start=1)
            ] + [f"FASTENER: {item.text}" for item in callouts if item.kind == "FASTENER"]
            if len(evidence_lines) == 1:
                evidence_lines.append("NO PLATE OR FASTENER GEOMETRY CAPTURED")
            evidence_note = " | ".join(evidence_lines)
        else:
            evidence_lines = [
                f"PLATE {index}: {dict(plate)}"
                for index, plate in enumerate(connection.plates, start=1)
            ] + [f"FASTENER: {item.text}" for item in callouts if item.kind == "FASTENER"]
            evidence_note = (
                " | ".join(evidence_lines)
                or "NO PLATE OR FASTENER GEOMETRY CAPTURED")
        views = [DrawingView(
            "DETAIL EVIDENCE", "EVIDENCE", None, None,
            note=evidence_note)]
    blockers: list[str] = []
    if not detail_valid:
        blockers.append(detail_note or "missing detail reference")
    if not source_complete:
        blockers.append("missing complete source citation")
    if not has_evidence:
        blockers.append("no printed plate, bolt or weld evidence")
    if not connection.connects_members:
        blockers.append("connected member identity not established")
    if outline is None:
        blockers.append("no complete plate outline")
    notes = tuple(
        [f"CONNECTION TYPE: {connection.connection_type or 'NOT STATED'}",
         f"CATEGORY: {connection_category(connection, package)}",
         f"APPLICABILITY: {connection.assembly_applicability}",
         f"EVIDENCE CLASS: {connection.evidence_classification}",
         f"DETAIL: {connection.detail_reference or 'NOT STATED'}",
         f"SOURCE: {connection.citation}",
         f"SOURCE REVISION: {connection.revision or 'NOT STATED'}",
         f"MEMBERS: {', '.join(connection.connects_members) or 'NOT ESTABLISHED'}",
         f"PARTS: {', '.join(connection.part_ids) or 'NONE'}"]
        + [f"MEMBER DRAWING: {item}" for item in member_numbers]
        + [f"PART DRAWING: {item}" for item in part_numbers]
        + [f"ASSEMBLY: {item}" for item in assembly_ids]
        + [f"FASTENER: {item.text}" for item in callouts
           if item.kind == "FASTENER"]
        + [f"WELD: {item.text}" for item in callouts if item.kind == "WELD"]
        + ([f"NOTE: {detail_note}"] if detail_note else [])
        + (["ONLY THE FIRST COMPLETE PLATE OUTLINE IS DRAWN; OTHER PLATES ARE "
            "LISTED IN THE EVIDENCE BLOCK"] if outline and len(connection.plates) > 1
           else []))
    qa = _connection_qa(
        connection, drawing_id, can_render=can_render,
        detail_valid=detail_valid, outline=outline,
        member_ids=member_ids, broken_part_ids=broken_part_ids,
        conflicting_revision=conflicting_revision,
        unsupported_geometry=unsupported_geometry)
    return ConnectionDrawingModel(
        drawing_id=drawing_id,
        drawing_number=drawing_number,
        drawing_class=DRAWING_CLASS_CONNECTION,
        connection_id=connection.connection_id,
        detail_reference=connection.detail_reference,
        connection_type=connection.connection_type,
        category=connection_category(connection, package),
        source_id=connection.source_id,
        citation=connection.citation,
        source_drawing_number=connection.drawing_number,
        revision=revision,
        source_revision=connection.revision,
        page_number=connection.page_number,
        connects_members=connection.connects_members,
        member_ids=member_ids,
        member_drawing_numbers=member_numbers,
        part_ids=connection.part_ids,
        part_drawing_numbers=part_numbers,
        assembly_ids=assembly_ids,
        plates=connection.plates,
        bolts=connection.bolts,
        welds=connection.welds,
        dimensions=dimensions,
        callouts=callouts,
        views=tuple(views),
        applicability_status=connection.assembly_applicability,
        evidence_classification=connection.evidence_classification,
        status=status,
        can_render=can_render,
        review_banner=True,
        notes=notes,
        blockers=tuple(blockers),
        qa=qa,
        structured_text=structured_text,
    )


# ======================================================================================
# Schedule cross-reference and global drawing QA
# ======================================================================================
def _schedule_validation(
    package: DesignFabricationPackage,
    part_models: Sequence[PartDrawingModel],
    member_models: Sequence[MemberDrawingModel],
    connection_models: Sequence[ConnectionDrawingModel] = (),
) -> tuple[ScheduleValidation, ...]:
    member_schedule = {
        str(row.get("member_id")) for row in package.schedules.get(
            "member_schedule", ()) if isinstance(row, Mapping)}
    plate_schedule = {
        str(row.get("part_id")) for row in package.schedules.get(
            "plate_schedule", ()) if isinstance(row, Mapping)}
    rows: list[ScheduleValidation] = []
    for model in part_models:
        present = model.part_id in plate_schedule
        rows.append(ScheduleValidation(
            subject_id=model.part_id,
            drawing_class=DRAWING_CLASS_PART,
            present_in_schedule=present,
            schedule_name="plate_schedule",
            statement=(
                "The part appears in the plate schedule."
                if present else
                "The part does not appear in the plate schedule.")))
    for model in member_models:
        present = model.member_id in member_schedule
        rows.append(ScheduleValidation(
            subject_id=model.member_id,
            drawing_class=DRAWING_CLASS_MEMBER,
            present_in_schedule=present,
            schedule_name="member_schedule",
            statement=(
                "The member appears in the member schedule."
                if present else
                "The member does not appear in the member schedule.")))
    bolt_schedule = {
        str(row.get("connection_id")) for row in package.schedules.get(
            "bolt_schedule", ()) if isinstance(row, Mapping)}
    for model in connection_models:
        if not model.bolts:
            continue
        present = model.connection_id in bolt_schedule
        rows.append(ScheduleValidation(
            subject_id=model.connection_id,
            drawing_class=DRAWING_CLASS_CONNECTION,
            present_in_schedule=present,
            schedule_name="bolt_schedule",
            statement=(
                "The connection appears in the bolt schedule."
                if present else
                "The connection does not appear in the bolt schedule.")))
    return tuple(rows)


def assess_drawing_models(
    package: DesignFabricationPackage,
    part_models: Sequence[PartDrawingModel],
    member_models: Sequence[MemberDrawingModel],
    assembly_models: Sequence[AssemblyDrawingModel],
    schedule_validation: Sequence[ScheduleValidation] = (),
    connection_models: Sequence[ConnectionDrawingModel] = (),
) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    drawing_ids: list[str] = []
    subjects: list[tuple[str, str]] = []
    for model in (*part_models, *member_models, *assembly_models, *connection_models):
        drawing_ids.append(model.drawing_number)
        subject = (
            model.part_id if isinstance(model, PartDrawingModel)
            else model.member_id if isinstance(model, MemberDrawingModel)
            else model.assembly_id if isinstance(model, AssemblyDrawingModel)
            else model.connection_id)
        subjects.append((model.drawing_class, subject))
        if not (
                _text(model.drawing_id) and _text(model.drawing_number)
                and _text(model.revision)):
            records.append(_qa(
                QA_MISSING_TITLE_BLOCK, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=subject,
                field="title_block",
                statement="The title block is missing drawing number/revision.",
                required_action="Assign the SteelSpec drawing number and revision.",
                classification="NOT_ESTABLISHED"))
        if not package.identity.package_id or not package.identity.project_id:
            records.append(_qa(
                QA_MISSING_TITLE_BLOCK, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=subject,
                field="project",
                statement="The title block has no SteelSpec package/project identity.",
                required_action="Provide the package and project identity.",
                classification="NOT_ESTABLISHED"))
        if isinstance(model, ConnectionDrawingModel):
            has_provenance = bool(model.source_id and model.citation)
        else:
            has_provenance = bool(
                getattr(model, "source_ids", ())
                and getattr(model, "citations", ()))
        if not has_provenance:
            records.append(_qa(
                QA_MISSING_PROVENANCE, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=subject,
                field="provenance",
                statement="The drawing has no source provenance.",
                required_action="Provide the admitted design source citation.",
                classification="NOT_ESTABLISHED"))
        if (model.status == DRAWING_STATUS_FABRICATION_POSSIBLE
                and not package.fabrication_ready):
            records.append(_qa(
                QA_INCORRECT_RELEASE_STATUS, QA_SEVERITY_CRITICAL,
                drawing_id=model.drawing_id, subject_id=subject,
                field="release_status",
                statement=(
                    "The drawing is marked fabrication-possible but the package is not "
                    "fabrication-ready or engineering-approved."),
                required_action=(
                    "Do not release this drawing as a fabrication drawing."),
                classification="ENGINEERING_APPROVAL_REQUIRED"))
    duplicates = sorted({
        value for value in drawing_ids if drawing_ids.count(value) > 1})
    for value in duplicates:
        records.append(_qa(
            QA_DUPLICATE_IDENTITY, QA_SEVERITY_CRITICAL,
            drawing_id=value, subject_id=None, field="drawing_number",
            statement=f"Duplicate SteelSpec drawing number {value!r}.",
            required_action="Make every drawing identity unique.",
            classification="UNRESOLVED"))
    duplicate_subjects = sorted({
        subject for subject in subjects if subjects.count(subject) > 1})
    for drawing_class, subject in duplicate_subjects:
        records.append(_qa(
            QA_DUPLICATE_IDENTITY, QA_SEVERITY_CRITICAL,
            drawing_id=None, subject_id=subject, field="subject_id",
            statement=(
                f"Duplicate drawing subject {subject!r} in class {drawing_class!r}."),
            required_action="Make every drawing subject identity unique.",
            classification="UNRESOLVED"))
    for model in part_models:
        by_label: dict[str, float] = {}
        for item in model.dimensions:
            if item.label in by_label and by_label[item.label] != item.value_mm:
                records.append(_qa(
                    QA_INCONSISTENT_VIEW_DIMENSION, QA_SEVERITY_CRITICAL,
                    drawing_id=model.drawing_id, subject_id=model.part_id,
                    field=item.label,
                    statement=(
                        f"Dimension {item.label} appears with conflicting values "
                        f"{by_label[item.label]!r} and {item.value_mm!r}."),
                    required_action="Resolve the conflicting view dimensions.",
                    classification="UNRESOLVED"))
            by_label[item.label] = item.value_mm
    for item in schedule_validation:
        if item.present_in_schedule:
            continue
        records.append(_qa(
            QA_SCHEDULE_MISMATCH, QA_SEVERITY_BLOCKING,
            drawing_id=None, subject_id=item.subject_id, field=item.schedule_name,
            statement=item.statement,
            required_action="Reconcile the drawing with its schedule.",
            classification="UNRESOLVED"))
    package_parts = {item.part_id: item for item in package.parts}
    package_members = {item.member_id for item in package.members}
    package_connections = {
        item.connection_id for item in package.connections}
    for model in part_models:
        part = package_parts.get(model.part_id)
        if part is None:
            records.append(_qa(
                QA_BROKEN_REFERENCE, QA_SEVERITY_CRITICAL,
                drawing_id=model.drawing_id, subject_id=model.part_id,
                field="part",
                statement="The drawing subject is not a package part.",
                required_action="Restore the part identity or remove the drawing.",
                classification="UNRESOLVED"))
            continue
        for connection_id in part.connection_ids:
            if connection_id not in package_connections:
                records.append(_qa(
                    QA_BROKEN_REFERENCE, QA_SEVERITY_CRITICAL,
                    drawing_id=model.drawing_id, subject_id=model.part_id,
                    field="connection_ids",
                    statement=(
                        f"Broken connection reference {connection_id!r}."),
                    required_action="Restore the connection or remove the reference.",
                    classification="UNRESOLVED"))
    for model in assembly_models:
        for member_id in model.member_ids:
            if member_id not in package_members:
                records.append(_qa(
                    QA_BROKEN_REFERENCE, QA_SEVERITY_CRITICAL,
                    drawing_id=model.drawing_id, subject_id=model.assembly_id,
                    field="member_ids",
                    statement=f"Broken member reference {member_id!r}.",
                    required_action="Restore the member or remove the reference.",
                    classification="UNRESOLVED"))
    package_part_ids = {item.part_id for item in package.parts}
    package_member_marks = {item.source_mark for item in package.members}
    for model in connection_models:
        for part_id in model.part_ids:
            if part_id not in package_part_ids:
                records.append(_qa(
                    QA_BROKEN_REFERENCE, QA_SEVERITY_CRITICAL,
                    drawing_id=model.drawing_id, subject_id=model.connection_id,
                    field="part_ids",
                    statement=f"Broken part reference {part_id!r}.",
                    required_action="Restore the part or remove the reference.",
                    classification="UNRESOLVED"))
        for mark in model.connects_members:
            if mark not in package_member_marks:
                records.append(_qa(
                    QA_MISSING_MEMBER_IDENTITY, QA_SEVERITY_BLOCKING,
                    drawing_id=model.drawing_id, subject_id=model.connection_id,
                    field="connects_members",
                    statement=(
                        f"Connected mark {mark!r} is not an admitted package member."),
                    required_action=(
                        "Confirm the member identity; do not assume a nearby member."),
                    classification="UNRESOLVED"))
    return tuple(records)


# ======================================================================================
# Sheet rendering
# ======================================================================================
class _Sheet:
    def __init__(
        self, c, *, drawing_number: str, drawing_class: str, subject: str,
        revision: str, package_id: str, project_id: str, banner: bool,
        status: str, issue_date: str, evidence_only_banner: bool = False,
    ) -> None:
        self.evidence_only_banner = evidence_only_banner
        self.c = c
        self.drawing_number = drawing_number
        self.drawing_class = drawing_class
        self.subject = subject
        self.revision = revision
        self.package_id = package_id
        self.project_id = project_id
        self.banner = banner
        self.status = status
        self.issue_date = issue_date
        self._frame()

    def text(self, x, y, value, font=("Helvetica", 7), size=None, color=None):
        c = self.c
        name, default = font
        c.setFont(name, size if size is not None else default)
        if color is not None:
            c.setFillColor(color)
        c.drawString(_pt(x), _pt(y), str(value))
        if color is not None:
            c.setFillColor(colors.black)

    def line(self, x1, y1, x2, y2, width=0.35, color=colors.black, dash=None):
        c = self.c
        c.setStrokeColor(color)
        c.setLineWidth(width)
        if dash:
            c.setDash(dash)
        c.line(_pt(x1), _pt(y1), _pt(x2), _pt(y2))
        if dash:
            c.setDash([])

    def rect(self, x, y, w, h, width=0.75):
        self.c.setStrokeColor(colors.black)
        self.c.setLineWidth(width)
        self.c.rect(_pt(x), _pt(y), _pt(w), _pt(h))

    def circle(self, x, y, r, width=0.6):
        self.c.setStrokeColor(colors.black)
        self.c.setLineWidth(width)
        self.c.circle(_pt(x), _pt(y), _pt(r))

    def _frame(self):
        self.rect(6, 6, 408, 285, width=1.2)
        self.rect(9, 9, 402, 279, width=0.35)
        # Masthead
        self.text(12, 283, "STEELSPEC — DRAWING PRODUCTION ENGINE",
                  _FONT.sheet_title, color=colors.HexColor("#111111"))
        self.text(300, 283, f"DRAWING {self.drawing_number}", _FONT.subtitle)
        self.text(12, 277, f"{self.drawing_class} DRAWING — {self.subject}",
                  _FONT.subtitle)
        self.text(300, 277, f"REV {self.revision}   {self.issue_date}",
                  _FONT.info)
        if self.banner:
            self.c.setFillColor(colors.HexColor("#B00020"))
            self.text(12, 270, REVIEW_BANNER,
                      ("Helvetica-Bold", 10), color=colors.HexColor("#B00020"))
            self.c.setFillColor(colors.black)
        if self.evidence_only_banner:
            self.text(12, 264, EVIDENCE_ONLY_BANNER,
                      ("Helvetica-Bold", 7), color=colors.HexColor("#B00020"))
        # Title block
        x0, y0, w, h = _SHEET_W_MM - 10 - _TITLE_BLOCK_W_MM, 10, \
            _TITLE_BLOCK_W_MM, _TITLE_BLOCK_H_MM
        self.rect(x0, y0, w, h, width=0.6)
        rows = [
            ("PROJECT", self.project_id),
            ("PACKAGE", self.package_id),
            ("SUBJECT", self.subject),
            ("STATUS", self.status),
        ]
        cursor = y0 + h - 8
        for label, value in rows:
            self.text(x0 + 2, cursor, label, _FONT.table_label)
            self.text(x0 + 32, cursor, value, _FONT.table_value, size=6.2)
            cursor -= 9
        self.text(x0 + 2, y0 + 4,
                  "STEELSPEC IDENTITIES ONLY — NO FABRICATOR MARK USED", _FONT.info)

    def view_title(self, x, y, value):
        self.text(x, y, value, _FONT.view_title, size=8.5)
        self.line(x, y - 1.5, x + 40, y - 1.5, width=0.5)

    def dim_h(self, x1, x2, y, label):
        self.line(x1, y, x2, y, width=0.3)
        self.line(x1, y - 1.5, x1, y + 1.5, width=0.3)
        self.line(x2, y - 1.5, x2, y + 1.5, width=0.3)
        self.text((x1 + x2) / 2 - 8, y + 1.8, label, _FONT.dimension)

    def dim_v(self, y1, y2, x, label):
        self.line(x, y1, x, y2, width=0.3)
        self.line(x - 1.5, y1, x + 1.5, y1, width=0.3)
        self.line(x - 1.5, y2, x + 1.5, y2, width=0.3)
        self.text(x + 1.8, (y1 + y2) / 2 - 1, label, _FONT.dimension)

    def notes_block(self, header, lines, x=12, y=62, width=245, bottom=12):
        self.text(x, y, header, _FONT.notes_heading)
        self.line(x, y - 1.5, x + width, y - 1.5, width=0.5)
        cursor = y - 5
        for line in lines:
            wrapped = _wrap(str(line), 110)
            for part in wrapped:
                if cursor < bottom:
                    return
                self.text(x, cursor, part, _FONT.info, size=6.2)
                cursor -= 3.4

    def table(self, x, y, width, rows, headers):
        col_w = width / max(len(headers), 1)
        cursor = y
        for index, header in enumerate(headers):
            self.text(x + index * col_w + 1, cursor, header, _FONT.table_label)
        cursor -= 4
        self.line(x, cursor, x + width, cursor, width=0.4)
        cursor -= 4
        for row in rows:
            for index, value in enumerate(row):
                self.text(x + index * col_w + 1, cursor, value,
                          _FONT.info, size=5.8)
            cursor -= 4.2
            if cursor < 16:
                break


def _wrap(value: str, width: int) -> list[str]:
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if len(current) + len(word) + 1 <= width:
            current = f"{current} {word}".strip()
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _draw_part_view(sheet: _Sheet, x, y, w, h, view: DrawingView,
                    dimensions: Sequence[DrawingDimension]) -> None:
    sheet.view_title(x, y + h + 3, view.name)
    box_w, box_h = w - 12, h - 16
    width = view.width_mm or 1.0
    height = view.height_mm or 1.0
    scale = min(box_w / max(width, 1e-6), box_h / max(height, 1e-6))
    draw_w, draw_h = width * scale, height * scale
    ox = x + (w - draw_w) / 2
    oy = y + 6 + (box_h - draw_h) / 2
    sheet.rect(ox, oy, draw_w, draw_h, width=0.9)
    labels = {item.label: item for item in dimensions}

    def dimension_for(name: str):
        direct = labels.get(name)
        if direct is not None:
            return direct
        return next(
            (item for label, item in labels.items()
             if label.endswith(f" {name}")), None)

    default_horizontal = {
        "FRONT": "LENGTH", "SIDE": "LENGTH", "PLAN": "WIDTH"}.get(
        view.kind, "LENGTH")
    default_vertical = {
        "FRONT": "WIDTH", "SIDE": "THICKNESS", "PLAN": "THICKNESS"}.get(
        view.kind, "WIDTH")
    horizontal = (
        view.dimensions[0] if view.dimensions else default_horizontal)
    vertical = (
        view.dimensions[1] if len(view.dimensions) > 1 else default_vertical)
    item = dimension_for(horizontal)
    if item is not None:
        sheet.dim_h(ox, ox + draw_w, oy - 4, f"{item.value_mm:g}")
    item = dimension_for(vertical)
    if item is not None:
        sheet.dim_v(oy, oy + draw_h, ox - 4, f"{item.value_mm:g}")
    for hole_x, hole_y, diameter in view.holes:
        hx = ox + hole_x * scale
        hy = oy + hole_y * scale
        sheet.circle(hx, hy, max(diameter * scale / 2, 0.4))
    if view.kind == "FRONT":
        if view.holes:
            if view.holes_assumed:
                legend = (f"{len(view.holes)} HOLES Ø {view.holes[0][2]:g} — "
                          "DIAMETER ASSUMED, CENTRES PRINTED")
            else:
                legend = (f"{len(view.holes)} HOLES Ø "
                          f"{view.holes[0][2]:g} — EXPLICIT EVIDENCE")
            sheet.text(x + 2, y + 2, legend, _FONT.info, size=6)
        else:
            sheet.text(x + 2, y + 2,
                       "HOLES WITHHELD — EVIDENCE NOT ESTABLISHED",
                       _FONT.info, size=6)


def _draw_profile(sheet: _Sheet, x, y, w, h, profile: Mapping[str, Any]) -> None:
    shape = str(profile.get("shape") or "UNKNOWN")
    box_w, box_h = w - 14, h - 16
    depth = _positive(profile.get("depth")) or 200.0
    width = _positive(profile.get("width")) or depth
    scale = min(box_w / max(width, 1e-6), box_h / max(depth, 1e-6))
    draw_w, draw_h = width * scale, depth * scale
    ox = x + (w - draw_w) / 2
    oy = y + 6 + (box_h - draw_h) / 2
    if shape == "I":
        flange = draw_h * 0.16
        web = draw_w * 0.28
        sheet.rect(ox, oy + draw_h - flange, draw_w, flange)
        sheet.rect(ox, oy, draw_w, flange)
        sheet.rect(ox + (draw_w - web) / 2, oy + flange, web,
                   draw_h - 2 * flange)
    elif shape == "CHANNEL":
        flange = draw_h * 0.14
        web = draw_w * 0.25
        sheet.rect(ox, oy + draw_h - flange, draw_w, flange)
        sheet.rect(ox, oy, draw_w, flange)
        sheet.rect(ox, oy, web, draw_h)
    elif shape == "TUBE":
        sheet.rect(ox, oy, draw_w, draw_h)
        inset = min(draw_w, draw_h) * 0.18
        sheet.rect(ox + inset, oy + inset,
                   max(draw_w - 2 * inset, 1), max(draw_h - 2 * inset, 1),
                   width=0.35)
    elif shape == "ANGLE":
        leg = min(draw_w, draw_h) * 0.45
        sheet.line(ox, oy + leg, ox, oy + draw_h)
        sheet.line(ox, oy + draw_h, ox + draw_w, oy + draw_h)
        sheet.line(ox, oy + leg, ox + leg, oy + leg)
        sheet.line(ox + leg, oy + leg, ox + leg, oy + draw_h)
    elif shape == "FLAT":
        sheet.rect(ox, oy, draw_w, max(draw_h, 2))
    else:
        sheet.rect(ox, oy, draw_w, draw_h)
    sheet.text(x + 2, y + 2, f"SCHEMATIC {shape} PROFILE", _FONT.info, size=6)


def render_part_drawing(model: PartDrawingModel, path: str | Path, *,
                        package: DesignFabricationPackage,
                        issue_date: datetime.date,
                    evidence_only_banner: bool = False) -> Path:
    c, buffer = _new_canvas()
    sheet = _Sheet(
        c, drawing_number=model.drawing_number,
        drawing_class="PART", subject=model.part_id, revision=model.revision,
        package_id=package.identity.package_id,
        project_id=package.identity.project_id, banner=True,
        status=model.status, issue_date=issue_date.isoformat(),
        evidence_only_banner=evidence_only_banner)
    views = model.views or ()
    slot_w = 80
    for index, view in enumerate(views):
        _draw_part_view(
            sheet, 12 + index * slot_w, 120, 75, 95, view, model.dimensions)
    weld_lines = [
        f"WELD: {item.text}" for item in model.callouts if item.kind == "WELD"]
    fastener_lines = [
        f"FASTENER: {item.text}" for item in model.callouts
        if item.kind == "FASTENER"]
    material_lines = [
        f"MATERIAL: {model.material or 'NOT ESTABLISHED'}",
        f"QUANTITY: {model.quantity if model.quantity is not None else 'NOT ESTABLISHED'}"]
    # A recovered weld is substantive evidence and must not be pushed off the sheet by a
    # long missing-field list. Parts without a weld keep their existing note order exactly,
    # so the M12 baseline drawings are unchanged.
    assumption_lines = [
        f"ASSUMED ({item.rule_id}): {item.drawing_text()}"
        for item in model.assumptions]
    if model.conflicted_fields:
        # The conflict callout is the reason the sheet exists; put it before the long
        # evidence notes so it cannot be pushed off the page.
        lines = (fastener_lines + assumption_lines + material_lines
                 + list(model.notes) + weld_lines)
    elif weld_lines:
        lines = (assumption_lines + weld_lines + material_lines
                 + list(model.notes) + fastener_lines)
    else:
        lines = (assumption_lines + list(model.notes) + fastener_lines
                 + material_lines)
    sheet.notes_block("NOTES / EVIDENCE", lines)
    _finish(c, buffer, path)
    return Path(path)


def render_member_drawing(model: MemberDrawingModel, path: str | Path, *,
                          package: DesignFabricationPackage,
                          issue_date: datetime.date,
                      evidence_only_banner: bool = False) -> Path:
    c, buffer = _new_canvas()
    sheet = _Sheet(
        c, drawing_number=model.drawing_number,
        drawing_class="MEMBER", subject=model.source_mark,
        revision=model.revision,
        package_id=package.identity.package_id,
        project_id=package.identity.project_id, banner=True,
        status=model.status, issue_date=issue_date.isoformat(),
        evidence_only_banner=evidence_only_banner)
    views = list(model.views)
    if views:
        elevation = views[0]
        width = elevation.width_mm or 1.0
        height = elevation.height_mm or 200.0
        box_w, box_h = 200, 95
        scale = min(box_w / max(width, 1e-6), box_h / max(height, 1e-6))
        draw_w, draw_h = width * scale, height * scale
        ox, oy = 20, 130
        sheet.view_title(ox, oy + draw_h + 8, elevation.name)
        sheet.rect(ox, oy, draw_w, draw_h, width=0.9)
        dimension = next(
            (item for item in model.dimensions
             if item.label == "MEMBER LENGTH"), None)
        if dimension:
            sheet.dim_h(ox, ox + draw_w, oy - 4, f"{dimension.value_mm:g}")
        sheet.text(ox + 2, oy + draw_h / 2, f"SECTION {model.section}",
                   _FONT.subtitle, size=8)
        if len(views) > 1:
            end = views[1]
            _draw_profile(sheet, 235, 130, 55, 95, end.profile or {})
            sheet.view_title(235, 233, end.name)
    sheet.notes_block(
        "NOTES / EVIDENCE",
        list(model.notes)
        + [f"SECTION: {model.section or 'NOT ESTABLISHED'}",
           f"LENGTH: {model.length_mm if model.length_mm is not None else 'NOT ESTABLISHED'} mm",
           f"MATERIAL: {model.grade or 'NOT ESTABLISHED'}",
           f"QUANTITY: {model.quantity if model.quantity is not None else 'NOT ESTABLISHED'}"])
    _finish(c, buffer, path)
    return Path(path)


def render_assembly_drawing(model: AssemblyDrawingModel, path: str | Path, *,
                            package: DesignFabricationPackage,
                            issue_date: datetime.date,
                        evidence_only_banner: bool = False) -> Path:
    c, buffer = _new_canvas()
    sheet = _Sheet(
        c, drawing_number=model.drawing_number,
        drawing_class="ASSEMBLY", subject=model.assembly_id,
        revision=model.revision,
        package_id=package.identity.package_id,
        project_id=package.identity.project_id, banner=True,
        status=model.status, issue_date=issue_date.isoformat(),
        evidence_only_banner=evidence_only_banner)
    placements = model.placements
    if placements:
        xs = [item["x_mm"] for item in placements]
        ys = [item["y_mm"] for item in placements]
        lengths = [
            item.get("length_mm") or 1.0 for item in placements]
        min_x, max_x = min(xs), max(
            x + (length if abs(item.get("rotation_z_deg", 0)) < 45 else 0)
            for x, length, item in zip(xs, lengths, placements))
        max_x = max(max_x, max(xs) + max(lengths))
        min_y, max_y = min(ys), max(ys) + max(
            [item.get("width_mm") or 200.0 for item in placements] or [1.0])
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)
        box_w, box_h = 250, 150
        scale = min(box_w / span_x, box_h / span_y)
        ox, oy = 20, 105
        sheet.view_title(ox, oy + box_h + 6, "ASSEMBLY PLAN")
        sheet.rect(ox, oy, span_x * scale, span_y * scale, width=0.4)
        for item in placements:
            px = ox + (item["x_mm"] - min_x) * scale
            py = oy + (item["y_mm"] - min_y) * scale
            length = float(item.get("length_mm") or 0) * scale
            depth = float(item.get("width_mm") or 200.0) * scale
            if length <= 0:
                continue
            sheet.c.saveState()
            sheet.c.translate(_pt(px), _pt(py))
            sheet.c.rotate(float(item.get("rotation_z_deg") or 0))
            sheet.rect(0, -depth / 2, length, depth, width=0.8)
            sheet.c.restoreState()
            sheet.circle(px, py, 3.0, width=0.6)
            sheet.text(px - 1, py - 1, item["balloon"], _FONT.mark_label, size=6)
    sheet.table(
        20, 98, 250,
        [(item["balloon"], item["source_mark"], item["section"] or "—",
          f"{item['length_mm']:g}" if item["length_mm"] else "—",
          str(item["quantity"] or "—"), item["grade"] or "—")
         for item in model.bom],
        ("ITEM", "MARK", "SECTION", "LENGTH", "QTY", "GRADE"))
    sheet.notes_block(
        "NOTES / EVIDENCE",
        list(model.notes))
    _finish(c, buffer, path)
    return Path(path)


def _new_canvas():
    from io import BytesIO

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A3), invariant=1)
    return c, buffer


def _finish(c, buffer, path: str | Path) -> None:
    c.showPage()
    c.save()
    Path(path).write_bytes(buffer.getvalue())


# ======================================================================================
# Plan, QA and generation
# ======================================================================================
def _plan_entry(
    model: Any, *, drawing_class: str, subject_id: str,
) -> DrawingPlanEntry:
    return DrawingPlanEntry(
        drawing_id=model.drawing_id,
        drawing_number=model.drawing_number,
        drawing_class=drawing_class,
        subject_id=subject_id,
        status=model.status,
        can_render=model.can_render,
        rendered=False,
        path=None,
        blockers=tuple(model.blockers),
        statement=(
            "Drawing is rendered for review; NOT FOR FABRICATION."
            if model.can_render else
            "Drawing is blocked; no sheet is produced."),
    )


def _candidate_plan_entries(package: DesignFabricationPackage) -> tuple[
        DrawingPlanEntry, ...]:
    rows: list[DrawingPlanEntry] = []
    for candidate in package.part_candidates:
        drawing_id, drawing_number = drawing_number_for(
            package.identity.package_id, DRAWING_CLASS_PART_CANDIDATE,
            candidate.candidate_id)
        rows.append(DrawingPlanEntry(
            drawing_id=drawing_id,
            drawing_number=drawing_number,
            drawing_class=DRAWING_CLASS_PART_CANDIDATE,
            subject_id=candidate.candidate_id,
            status=DRAWING_STATUS_BLOCKED_MISSING_EVIDENCE,
            can_render=False,
            rendered=False,
            path=None,
            blockers=tuple(
                f"missing {field}" for field in candidate.missing_fields),
            statement=(
                "The additional component is a SteelSpec part candidate, not an "
                "admitted part; no drawing is produced."),
        ))
    return tuple(rows)


def _candidate_qa(package: DesignFabricationPackage) -> tuple[DrawingQA, ...]:
    records: list[DrawingQA] = []
    for candidate in package.part_candidates:
        drawing_id, _ = drawing_number_for(
            package.identity.package_id, DRAWING_CLASS_PART_CANDIDATE,
            candidate.candidate_id)
        records.append(_qa(
            QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
            drawing_id=drawing_id, subject_id=candidate.candidate_id,
            field="candidate",
            statement=(
                f"{candidate.candidate_id} is a part candidate, not an admitted part."),
            required_action="Admit the component before any drawing is produced.",
            source_citation=candidate.citation,
            classification="NOT_ESTABLISHED"))
        for field in candidate.missing_fields:
            records.append(_qa(
                QA_MISSING_DIMENSION if field in (
                    "plate_outline_axis", "component_admission") else
                QA_MISSING_MATERIAL if field == "material_grade" else
                QA_MISSING_QUANTITY if field == "quantity" else
                QA_MISSING_HOLE_EVIDENCE if field.startswith("hole") else
                QA_MISSING_WELD_EVIDENCE if field == "weld_evidence" else
                QA_MISSING_PROVENANCE,
                QA_SEVERITY_BLOCKING, drawing_id=drawing_id,
                subject_id=candidate.candidate_id, field=field,
                statement=f"Candidate field {field} is not established.",
                required_action="Provide the missing admitted design evidence.",
                source_citation=candidate.citation,
                classification="NOT_ESTABLISHED"))
    return tuple(records)


def generate_drawing_package(
    package: DesignFabricationPackage,
    output_dir: str | Path,
    *,
    issue_date: datetime.date | None = None,
    revision: str = "A",
    placements: Sequence[PlacementEvidence] = (),
    overwrite: bool = False,
    practice: PracticeProfile | None = None,
    evidence_only_banner: bool = False,
) -> DrawingProductionResult:
    """Build every evidence-supported drawing and a structured plan for the rest."""
    if not isinstance(package, DesignFabricationPackage):
        raise TypeError("package must be a DesignFabricationPackage.")
    root = Path(output_dir)
    if root.exists() and not root.is_dir():
        raise NotADirectoryError(str(root))
    manifest_path = root / "drawing-manifest.json"
    if manifest_path.exists() and not overwrite:
        raise FileExistsError(
            f"{manifest_path} already exists; pass overwrite=True to replace it.")
    root.mkdir(parents=True, exist_ok=True)
    drawings_dir = root / "drawings"
    drawings_dir.mkdir(exist_ok=True)
    date = issue_date or datetime.date.today()

    part_drawing_number_map = {
        part.part_id: (
            drawing_number_for(
                package.identity.package_id, DRAWING_CLASS_PART,
                part.part_id, revision)[1],)
        for part in package.parts}
    member_drawing_number_map = {
        member.member_id: (
            drawing_number_for(
                package.identity.package_id, DRAWING_CLASS_MEMBER,
                member.member_id, revision)[1],)
        for member in package.members}
    connection_models = tuple(
        build_connection_drawing_model(
            package, connection, revision=revision,
            part_drawing_numbers=part_drawing_number_map,
            member_drawing_numbers=member_drawing_number_map)
        for connection in package.connections)
    part_connection_numbers: dict[str, list[str]] = {}
    member_connection_numbers: dict[str, list[str]] = {}
    for model in connection_models:
        for part_id in model.part_ids:
            part_connection_numbers.setdefault(part_id, []).append(
                model.drawing_number)
        for member_id in model.member_ids:
            member_connection_numbers.setdefault(member_id, []).append(
                model.drawing_number)
    part_models = tuple(
        build_part_drawing_model(
            package, part, revision=revision,
            connection_drawing_numbers=part_connection_numbers,
            practice=practice)
        for part in package.parts)
    member_models = tuple(
        build_member_drawing_model(
            package, member, revision=revision,
            connection_drawing_numbers=member_connection_numbers)
        for member in package.members)
    assembly_models = tuple(
        build_assembly_drawing_model(
            package, assembly, placements=placements, revision=revision)
        for assembly in package.assemblies)

    plan: list[DrawingPlanEntry] = [
        _plan_entry(model, drawing_class=DRAWING_CLASS_PART,
                    subject_id=model.part_id)
        for model in part_models
    ] + [
        _plan_entry(model, drawing_class=DRAWING_CLASS_MEMBER,
                    subject_id=model.member_id)
        for model in member_models
    ] + [
        _plan_entry(model, drawing_class=DRAWING_CLASS_ASSEMBLY,
                    subject_id=model.assembly_id)
        for model in assembly_models
    ] + [
        _plan_entry(model, drawing_class=DRAWING_CLASS_CONNECTION,
                    subject_id=model.connection_id)
        for model in connection_models
    ] + list(_candidate_plan_entries(package))

    schedule_validation = _schedule_validation(
        package, part_models, member_models, connection_models)
    global_qa = list(assess_drawing_models(
        package, part_models, member_models, assembly_models,
        schedule_validation, connection_models))
    for model in part_models:
        global_qa.extend(model.qa)
    for model in member_models:
        global_qa.extend(model.qa)
    for model in assembly_models:
        global_qa.extend(model.qa)
    for model in connection_models:
        global_qa.extend(model.qa)
    global_qa.extend(_candidate_qa(package))

    artifacts: list[DrawingArtifact] = []
    plan_by_id = {item.drawing_id: item for item in plan}
    for model in part_models:
        if not model.can_render:
            continue
        path = drawings_dir / f"{model.drawing_number}-part.pdf"
        try:
            render_part_drawing(model, path, package=package, issue_date=date,
                                 evidence_only_banner=evidence_only_banner)
        except Exception as error:  # partial generation: record, never suppress
            global_qa.append(_qa(
                QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=model.part_id,
                field="render",
                statement=f"Part drawing rendering failed: {error}",
                required_action="Resolve the rendering failure; no sheet was issued.",
                source_citation=model.citations[0] if model.citations else None,
                classification="UNRESOLVED"))
            plan_by_id[model.drawing_id] = dataclasses.replace(
                plan_by_id[model.drawing_id], rendered=False, path=None,
                blockers=plan_by_id[model.drawing_id].blockers + (
                    f"render failure: {error}",))
            continue
        plan_by_id[model.drawing_id] = dataclasses.replace(
            plan_by_id[model.drawing_id],
            rendered=True, path=str(path.relative_to(root)),
            statement="Part review drawing generated; NOT FOR FABRICATION.")
        artifacts.append(DrawingArtifact(
            drawing_id=model.drawing_id,
            drawing_class=DRAWING_CLASS_PART,
            subject_id=model.part_id,
            drawing_number=model.drawing_number,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path), byte_size=path.stat().st_size))
    for model in member_models:
        if not model.can_render:
            continue
        path = drawings_dir / f"{model.drawing_number}-member.pdf"
        try:
            render_member_drawing(model, path, package=package, issue_date=date,
                                   evidence_only_banner=evidence_only_banner)
        except Exception as error:  # partial generation: record, never suppress
            global_qa.append(_qa(
                QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=model.member_id,
                field="render",
                statement=f"Member drawing rendering failed: {error}",
                required_action="Resolve the rendering failure; no sheet was issued.",
                source_citation=model.citations[0] if model.citations else None,
                classification="UNRESOLVED"))
            plan_by_id[model.drawing_id] = dataclasses.replace(
                plan_by_id[model.drawing_id], rendered=False, path=None,
                blockers=plan_by_id[model.drawing_id].blockers + (
                    f"render failure: {error}",))
            continue
        plan_by_id[model.drawing_id] = dataclasses.replace(
            plan_by_id[model.drawing_id],
            rendered=True, path=str(path.relative_to(root)),
            statement="Member review drawing generated; NOT FOR FABRICATION.")
        artifacts.append(DrawingArtifact(
            drawing_id=model.drawing_id,
            drawing_class=DRAWING_CLASS_MEMBER,
            subject_id=model.member_id,
            drawing_number=model.drawing_number,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path), byte_size=path.stat().st_size))
    for model in assembly_models:
        if not model.can_render:
            continue
        path = drawings_dir / f"{model.drawing_number}-assembly.pdf"
        try:
            render_assembly_drawing(model, path, package=package, issue_date=date,
                                     evidence_only_banner=evidence_only_banner)
        except Exception as error:  # partial generation: record, never suppress
            global_qa.append(_qa(
                QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=model.assembly_id,
                field="render",
                statement=f"Assembly drawing rendering failed: {error}",
                required_action="Resolve the rendering failure; no sheet was issued.",
                source_citation=model.citations[0] if model.citations else None,
                classification="UNRESOLVED"))
            plan_by_id[model.drawing_id] = dataclasses.replace(
                plan_by_id[model.drawing_id], rendered=False, path=None,
                blockers=plan_by_id[model.drawing_id].blockers + (
                    f"render failure: {error}",))
            continue
        plan_by_id[model.drawing_id] = dataclasses.replace(
            plan_by_id[model.drawing_id],
            rendered=True, path=str(path.relative_to(root)),
            statement="Assembly review drawing generated; NOT FOR FABRICATION.")
        artifacts.append(DrawingArtifact(
            drawing_id=model.drawing_id,
            drawing_class=DRAWING_CLASS_ASSEMBLY,
            subject_id=model.assembly_id,
            drawing_number=model.drawing_number,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path), byte_size=path.stat().st_size))

    for model in connection_models:
        if not model.can_render:
            continue
        path = drawings_dir / f"{model.drawing_number}-connection.pdf"
        try:
            render_connection_drawing(
                model, path, package=package, issue_date=date,
                evidence_only_banner=evidence_only_banner)
        except Exception as error:  # partial generation: record, never suppress
            global_qa.append(_qa(
                QA_DRAWING_BLOCKED, QA_SEVERITY_BLOCKING,
                drawing_id=model.drawing_id, subject_id=model.connection_id,
                field="render",
                statement=f"Connection drawing rendering failed: {error}",
                required_action="Resolve the rendering failure; no sheet was issued.",
                source_citation=model.citation,
                classification="UNRESOLVED"))
            plan_by_id[model.drawing_id] = dataclasses.replace(
                plan_by_id[model.drawing_id], rendered=False, path=None,
                blockers=plan_by_id[model.drawing_id].blockers + (
                    f"render failure: {error}",))
            continue
        plan_by_id[model.drawing_id] = dataclasses.replace(
            plan_by_id[model.drawing_id],
            rendered=True, path=str(path.relative_to(root)),
            statement=(
                "Connection review drawing generated; NOT FOR FABRICATION."))
        artifacts.append(DrawingArtifact(
            drawing_id=model.drawing_id,
            drawing_class=DRAWING_CLASS_CONNECTION,
            subject_id=model.connection_id,
            drawing_number=model.drawing_number,
            path=str(path.relative_to(root)),
            sha256=_sha256_file(path), byte_size=path.stat().st_size))

    updated_plan = tuple(
        plan_by_id[item.drawing_id] for item in plan)
    dimensions_supported = sum(
        sum(1 for item in model.dimensions if item.supported)
        for model in (*part_models, *member_models, *connection_models)
        if model.can_render)
    callouts_supported = sum(
        sum(1 for item in model.callouts if item.supported)
        for model in (*part_models, *member_models, *connection_models)
        if model.can_render)
    result = DrawingProductionResult(
        package_id=package.identity.package_id,
        project_id=package.identity.project_id,
        part_models=part_models,
        member_models=member_models,
        assembly_models=assembly_models,
        connection_models=connection_models,
        plan=updated_plan,
        qa=tuple(global_qa),
        artifacts=tuple(artifacts),
        schedule_validation=schedule_validation,
        dimensions_supported=dimensions_supported,
        callouts_supported=callouts_supported,
        notes=(
            "Only evidence-supported drawings are rendered.",
            "Every review drawing carries NOT FOR FABRICATION — ENGINEERING "
            "INFORMATION INCOMPLETE.",
            "No drawing is engineering-approved or fabrication-ready.",
            "Drawing numbers are SteelSpec-owned deterministic identities."),
    )

    plan_path = root / "drawing-plan.json"
    qa_path = root / "drawing-qa-register.json"
    _write_json(plan_path, {
        "schema": "steelspec-drawing-plan-1",
        "package_id": package.identity.package_id,
        "plan": [item.as_mapping() for item in updated_plan],
    })
    _write_json(qa_path, {
        "schema": "steelspec-drawing-qa-1",
        "package_id": package.identity.package_id,
        "records": [item.as_mapping() for item in global_qa],
        "counts": {
            severity: sum(
                1 for item in global_qa if item.severity == severity)
            for severity in QA_SEVERITIES
        },
    })
    manifest = result.as_mapping() | {
        "readiness": {
            "fabrication_ready": False,
            "engineering_approved": False,
            "release_status": "NOT_RELEASED",
            "statement": (
                "This drawing set is REVIEW ONLY and is not a fabrication package."),
        },
        "support_artifacts": [
            {"path": "drawing-plan.json",
             "sha256": _sha256_file(plan_path)},
            {"path": "drawing-qa-register.json",
             "sha256": _sha256_file(qa_path)},
            {"path": "drawing-manifest.json", "sha256": None,
             "statement": "Manifest is the package root; its own hash is self-referential."},
        ],
        "source_provenance": {
            "prohibited_sources_used": [],
            "a006_or_fabricator_identifiers_used": [],
        },
    }
    _write_json(manifest_path, manifest)
    return result


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _draw_weld_symbols(sheet: "_Sheet", model: ConnectionDrawingModel) -> None:
    """Weld symbol keys for welds whose record prints type, size, side and location.

    Opt-in (``weld_symbols=True``).  A weld that cannot be drawn is listed with the reason;
    nothing is drawn for an assumed size.  Room for three symbols; the rest are listed.
    """
    drawn = 0
    skipped: list[str] = []
    for index, weld in enumerate(model.welds, start=1):
        facts = weld_facts(weld)
        reasons = symbol_refusals(facts)
        if reasons:
            skipped.append(f"WELD {index}: SYMBOL NOT DRAWN — " + "; ".join(reasons))
        elif drawn >= 3:
            skipped.append(f"WELD {index}: SYMBOL NOT DRAWN — NO ROOM ON THIS SHEET")
        else:
            draw_weld_symbol(sheet, 28 + drawn * 80, 96, facts)
            drawn += 1
    if len(skipped) > 3:
        skipped = skipped[:2] + [f"AND {len(skipped) - 2} MORE WELD SYMBOLS NOT DRAWN"]
    cursor = 77.0
    for line in skipped:
        sheet.text(20, cursor, line, _FONT.info, size=5.8)
        cursor -= 3.5


HOLES_WITHHELD_LINE = "HOLES: WITHHELD — NO EXPLICIT HOLE EVIDENCE"
HOLES_BLOCK_POINTER = "HOLES: SEE THE HOLES BLOCK ON THIS SHEET (FROM THE PLATE HOLE SCHEDULE)"
HOLES_BLOCK_TITLE = "HOLES — FROM THE PLATE HOLE SCHEDULE"
_MAX_HOLE_PARTS = 3
_HOLE_BLOCK_X, _HOLE_BLOCK_Y, _HOLE_BLOCK_BOTTOM, _HOLE_BLOCK_CHARS = 262, 205, 72, 85


def _hole_block_lines(model: ConnectionDrawingModel,
                      hole_rows: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """Structured hole text for this connection (empty when no ``hole_rows`` were passed).

    One entry per part of this connection that has a hole-schedule row (up to three; the rest
    are counted), or one entry saying no part has a row.  Rows for other connections' parts
    are ignored.
    """
    if hole_rows is None:
        return []
    mine = [row for row in hole_rows
            if isinstance(row, Mapping) and row.get("part_id") in model.part_ids]
    if not mine:
        return ["NOT PLACED — NO PART OF THIS CONNECTION HAS A HOLE-SCHEDULE ROW"]
    lines = [hole_text(row) for row in mine[:_MAX_HOLE_PARTS]]
    if len(mine) > _MAX_HOLE_PARTS:
        lines.append(f"AND {len(mine) - _MAX_HOLE_PARTS} MORE PARTS: SEE THE PLATE HOLE SCHEDULE")
    return lines


def _draw_hole_block(sheet: "_Sheet", lines: Sequence[str]) -> None:
    """Hole text in its own block beside the views, never shortened silently.

    If the wrapped text does not fit, the last visible line says so and points to the schedule.
    """
    x, y = _HOLE_BLOCK_X, _HOLE_BLOCK_Y
    sheet.text(x, y, HOLES_BLOCK_TITLE, _FONT.notes_heading)
    sheet.line(x, y - 1.5, x + 140, y - 1.5, width=0.5)
    wrapped: list[str] = []
    for line in lines:
        wrapped.extend(_wrap(str(line), _HOLE_BLOCK_CHARS))
        wrapped.append("")
    capacity = int((y - 5 - _HOLE_BLOCK_BOTTOM) / 3.4)
    if len(wrapped) > capacity:
        wrapped = wrapped[:capacity - 1] + ["CONTINUED — SEE THE PLATE HOLE SCHEDULE"]
    cursor = y - 5
    for text in wrapped:
        sheet.text(x, cursor, text, _FONT.info, size=6.0)
        cursor -= 3.4


def render_connection_drawing(model: ConnectionDrawingModel, path: str | Path, *,
                              package: DesignFabricationPackage,
                              issue_date: datetime.date,
                              weld_symbols: bool = False,
                              evidence_only_banner: bool = False,
                              hole_rows: Sequence[Mapping[str, Any]] | None = None) -> Path:
    c, buffer = _new_canvas()
    sheet = _Sheet(
        c, drawing_number=model.drawing_number,
        drawing_class="CONNECTION", subject=model.connection_id,
        revision=model.revision,
        package_id=package.identity.package_id,
        project_id=package.identity.project_id, banner=True,
        status=model.status, issue_date=issue_date.isoformat(),
        evidence_only_banner=evidence_only_banner)
    if model.views and model.views[0].kind != "EVIDENCE":
        slot_w = 80
        for index, view in enumerate(model.views):
            _draw_part_view(
                sheet, 12 + index * slot_w, 120, 75, 95, view,
                model.dimensions)
    else:
        sheet.view_title(20, 220, "DETAIL EVIDENCE — NO PLATE OUTLINE")
        if model.structured_text:
            lines = [PLATE_OUTLINE_NOT_ESTABLISHED]
            for index, plate in enumerate(model.plates, start=1):
                lines.append(plate_evidence_line(index, plate))
            if not model.plates:
                lines.append("NO PLATE GEOMETRY CAPTURED")
        else:
            lines = []
            for index, plate in enumerate(model.plates, start=1):
                lines.append(f"PLATE {index}: {dict(plate)}")
            if not lines:
                lines.append("NO PLATE GEOMETRY CAPTURED")
        lines.extend(
            f"{item.kind}: {item.text}" for item in model.callouts)
        cursor = 210
        for line in lines:
            sheet.text(20, cursor, line, _FONT.info, size=6.5)
            cursor -= 4.5
    if weld_symbols:
        _draw_weld_symbols(sheet, model)
    hole_lines = _hole_block_lines(model, hole_rows)
    if hole_lines:
        _draw_hole_block(sheet, hole_lines)
    sheet.notes_block(
        "CONNECTION EVIDENCE",
        list(model.notes)
        + [f"APPLICABILITY: {model.applicability_status}",
           f"MEMBER DRAWINGS: {', '.join(model.member_drawing_numbers) or 'NONE'}",
           f"PART DRAWINGS: {', '.join(model.part_drawing_numbers) or 'NONE'}",
           HOLES_BLOCK_POINTER if hole_lines else HOLES_WITHHELD_LINE],
        x=12, y=62, width=245)
    _finish(c, buffer, path)
    return Path(path)
