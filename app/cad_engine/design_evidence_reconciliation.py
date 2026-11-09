"""M6B — CONTROLLED RECONCILIATION OF RECOVERED DESIGN EVIDENCE.

WHAT THIS IS
============
A read-only loader/validator for the M6A recovery records. It admits the recovered
page identity, member/detail associations and component-evidence corrections into the
existing evidence architecture WITHOUT overwriting the original observations:

    a006-design-page-identity-recoveries.json       original capture retained, recovery separate
    a006-design-member-detail-associations.json     existing location-evidence schema
    a006-design-component-evidence-recoveries.json  proposed corrections, original retained

RULES
=====
  * every recorded fact cites an admitted DESIGN source (the A006 source registry);
  * a comparison/fabrication source is refused before any value is read;
  * an original record is never replaced: every component recovery states
    `original_preserved: true` and the original M4 value alongside the recovered one;
  * MEDIUM/LOW confidence cannot be recorded as FACT; unresolved/not-established values
    cannot carry a recovered value;
  * no fabrication readiness, approval or A006 membership is claimed.

This module reads no PDF, writes nothing and imports no fabrication/package path.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_member_location_evidence import (
    MemberLocationEvidence,
    MemberLocationObservation,
    parse_location_evidence,
)
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)

__all__ = [
    "PAGE_IDENTITY_RECOVERIES_SCHEMA",
    "COMPONENT_RECOVERIES_SCHEMA",
    "CONFIDENCE_HIGH",
    "CONFIDENCE_MEDIUM",
    "CONFIDENCE_LOW",
    "CONFIDENCE_UNRESOLVED",
    "CONFIDENCES",
    "CLASSIFICATIONS",
    "SUBJECT_EXISTING_COMPONENT",
    "SUBJECT_ADDITIONAL_COMPONENT",
    "SUBJECT_ADDITIONAL_EVIDENCE",
    "SUBJECT_TYPES",
    "RECONCILIATION_REFUSED_SCHEMA",
    "RECONCILIATION_REFUSED_SOURCE_ROLE",
    "RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED",
    "RECONCILIATION_REFUSED_CONFIDENCE",
    "RECONCILIATION_REFUSED_FIELD",
    "RECONCILIATION_REFUSED_DUPLICATE",
    "RECONCILIATION_REFUSALS",
    "ReconciliationRefused",
    "ReconciliationSource",
    "PageIdentityRecovery",
    "FieldRecovery",
    "ComponentRecovery",
    "association_confidence",
    "parse_page_identity_recoveries",
    "load_page_identity_recoveries",
    "parse_member_detail_associations",
    "load_member_detail_associations",
    "parse_component_recoveries",
    "load_component_recoveries",
]

PAGE_IDENTITY_RECOVERIES_SCHEMA = "steelspec-design-page-identity-recoveries-1"
COMPONENT_RECOVERIES_SCHEMA = "steelspec-design-component-evidence-recoveries-1"

CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_MEDIUM = "MEDIUM"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_UNRESOLVED = "UNRESOLVED"
CONFIDENCES = (
    CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW, CONFIDENCE_UNRESOLVED)

CLASSIFICATIONS = (
    "FACT", "DERIVED", "INFERENCE", "UNRESOLVED", "NOT_ESTABLISHED")

SUBJECT_EXISTING_COMPONENT = "EXISTING_COMPONENT"
SUBJECT_ADDITIONAL_COMPONENT = "ADDITIONAL_COMPONENT"
SUBJECT_ADDITIONAL_EVIDENCE = "ADDITIONAL_EVIDENCE"
SUBJECT_TYPES = (
    SUBJECT_EXISTING_COMPONENT,
    SUBJECT_ADDITIONAL_COMPONENT,
    SUBJECT_ADDITIONAL_EVIDENCE,
)

RECONCILIATION_REFUSED_SCHEMA = "RECONCILIATION_REFUSED_SCHEMA"
RECONCILIATION_REFUSED_SOURCE_ROLE = "RECONCILIATION_REFUSED_SOURCE_ROLE"
RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED = (
    "RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED")
RECONCILIATION_REFUSED_CONFIDENCE = "RECONCILIATION_REFUSED_CONFIDENCE"
RECONCILIATION_REFUSED_FIELD = "RECONCILIATION_REFUSED_FIELD"
RECONCILIATION_REFUSED_DUPLICATE = "RECONCILIATION_REFUSED_DUPLICATE"
RECONCILIATION_REFUSALS = (
    RECONCILIATION_REFUSED_SCHEMA,
    RECONCILIATION_REFUSED_SOURCE_ROLE,
    RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED,
    RECONCILIATION_REFUSED_CONFIDENCE,
    RECONCILIATION_REFUSED_FIELD,
    RECONCILIATION_REFUSED_DUPLICATE,
)


class ReconciliationRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class ReconciliationSource:
    source_id: str
    file_name: str
    drawing_number: str | None
    page_number: int
    revision: str | None
    citation: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "citation": self.citation,
        }


def _source(value: Any, registry: SourceRegistry) -> ReconciliationSource:
    if not isinstance(value, Mapping):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "a recovery source must be an object.")
    source_id = _text(value.get("source_id"))
    if source_id is None:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "a recovery source names no source_id.")
    registered = registry.by_id(source_id)
    if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SOURCE_ROLE,
            f"source {source_id!r} is not an admitted DESIGN source; recovered design "
            "evidence may come only from the admitted architectural/structural drawings.")
    page = value.get("page_number")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA,
            "a recovery source page_number must be a positive whole number.")
    citation = _text(value.get("citation"))
    if citation is None:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "a recovery source requires its citation.")
    return ReconciliationSource(
        source_id=source_id,
        file_name=registered.file_name,
        drawing_number=_text(value.get("drawing_number")),
        page_number=page,
        revision=_text(value.get("revision")),
        citation=citation,
    )


@dataclasses.dataclass(frozen=True)
class PageIdentityRecovery:
    recovery_id: str
    source: ReconciliationSource
    page_number: int
    original_record: Mapping[str, Any]
    recovered: Mapping[str, Any]
    confidence: str
    original_preserved: bool
    note: str | None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "source": self.source.as_mapping(),
            "page_number": self.page_number,
            "original_record": dict(self.original_record),
            "recovered": dict(self.recovered),
            "confidence": self.confidence,
            "original_preserved": self.original_preserved,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class FieldRecovery:
    field: str
    original: Any
    recovered: Any
    classification: str
    confidence: str
    evidence_text: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "original": self.original,
            "recovered": self.recovered,
            "classification": self.classification,
            "confidence": self.confidence,
            "evidence_text": self.evidence_text,
        }


@dataclasses.dataclass(frozen=True)
class ComponentRecovery:
    recovery_id: str
    subject: str
    subject_type: str
    component_ids: tuple[str, ...]
    source: ReconciliationSource
    original_record: Mapping[str, Any]
    recovered_evidence: Mapping[str, Any]
    field_observations: tuple[FieldRecovery, ...]
    proposed_reconciliation: str
    confidence: str
    original_preserved: bool
    notes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "subject": self.subject,
            "subject_type": self.subject_type,
            "component_ids": list(self.component_ids),
            "source": self.source.as_mapping(),
            "original_record": dict(self.original_record),
            "recovered_evidence": dict(self.recovered_evidence),
            "field_observations": [
                item.as_mapping() for item in self.field_observations],
            "proposed_reconciliation": self.proposed_reconciliation,
            "confidence": self.confidence,
            "original_preserved": self.original_preserved,
            "notes": list(self.notes),
        }


def _confidence(value: Any, where: str) -> str:
    confidence = _text(value)
    if confidence not in CONFIDENCES:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_CONFIDENCE,
            f"{where}: confidence must be one of {list(CONFIDENCES)}.")
    return confidence


def parse_page_identity_recoveries(
    value: Mapping[str, Any], *, registry: SourceRegistry | None = None,
) -> tuple[PageIdentityRecovery, ...]:
    if not isinstance(value, Mapping):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "page identity recoveries must be an object.")
    if value.get("schema") != PAGE_IDENTITY_RECOVERIES_SCHEMA:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA,
            f"schema {value.get('schema')!r} is not {PAGE_IDENTITY_RECOVERIES_SCHEMA!r}.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    raw = value.get("recoveries")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "recoveries must be a list.")
    result: list[PageIdentityRecovery] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA, "a recovery must be an object.")
        recovery_id = _text(item.get("recovery_id"))
        if recovery_id is None:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA, "a recovery requires recovery_id.")
        if recovery_id in seen:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_DUPLICATE,
                f"recovery_id {recovery_id!r} appears more than once.")
        seen.add(recovery_id)
        if item.get("original_preserved") is not True:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED,
                f"{recovery_id}: original_preserved must be true; a recovery never "
                "replaces the original record.")
        page = item.get("page_number")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: page_number must be positive.")
        recovered = item.get("recovered")
        if not isinstance(recovered, Mapping) or not recovered:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: recovered evidence must be a non-empty object.")
        result.append(PageIdentityRecovery(
            recovery_id=recovery_id,
            source=_source(item.get("source"), reg),
            page_number=page,
            original_record=item.get("original_record")
            if isinstance(item.get("original_record"), Mapping) else {},
            recovered=recovered,
            confidence=_confidence(item.get("confidence"), recovery_id),
            original_preserved=True,
            note=_text(item.get("note")),
        ))
    return tuple(result)


def load_page_identity_recoveries(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[PageIdentityRecovery, ...]:
    return parse_page_identity_recoveries(
        json.loads(Path(path).read_text(encoding="utf-8")), registry=registry)


def association_confidence(observation: MemberLocationObservation) -> str:
    """Map the existing directness/status vocabulary to M6A's confidence vocabulary."""
    if observation.status == "OBSERVED" and observation.directness in (
            "DIRECT", "DRAWING_ESTABLISHED"):
        return CONFIDENCE_HIGH
    if observation.status == "AMBIGUOUS" or observation.directness == "AMBIGUOUS":
        return CONFIDENCE_MEDIUM
    if observation.status in ("CONFLICTED", "NOT_ESTABLISHED"):
        return CONFIDENCE_UNRESOLVED
    return CONFIDENCE_LOW


def parse_member_detail_associations(
    value: Mapping[str, Any], *, registry: SourceRegistry | None = None,
) -> MemberLocationEvidence:
    """Parse recovered associations with the EXISTING location-evidence schema.

    The existing parser validates the observation shape; this function additionally
    requires every cited source to be an admitted DESIGN source. The returned object is
    the existing `MemberLocationEvidence`, so a caller can pass it to the existing
    reconstruction without a second association model.
    """
    evidence = parse_location_evidence(value)
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    for observation in evidence.observations:
        source_id = observation.source.source_id
        registered = reg.by_id(source_id)
        if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SOURCE_ROLE,
                f"association {observation.evidence_id!r} cites {source_id!r}, which is "
                "not an admitted DESIGN source.")
        if observation.status == "OBSERVED" and observation.directness == "AMBIGUOUS":
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_CONFIDENCE,
                f"association {observation.evidence_id!r} is ambiguous but claims "
                "OBSERVED; confidence cannot be promoted.")
    return evidence


def load_member_detail_associations(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> MemberLocationEvidence:
    return parse_member_detail_associations(
        json.loads(Path(path).read_text(encoding="utf-8")), registry=registry)


def _field_recovery(value: Any, where: str) -> FieldRecovery:
    if not isinstance(value, Mapping):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_FIELD, f"{where}: field observation must be an object.")
    field = _text(value.get("field"))
    evidence_text = _text(value.get("evidence_text"))
    classification = _text(value.get("classification"))
    if field is None or evidence_text is None:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_FIELD,
            f"{where}: a field observation requires field and evidence_text.")
    if classification not in CLASSIFICATIONS:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_FIELD,
            f"{where}: classification must be one of {list(CLASSIFICATIONS)}.")
    confidence = _confidence(value.get("confidence"), where)
    recovered = value.get("recovered")
    if classification in ("UNRESOLVED", "NOT_ESTABLISHED") and recovered is not None:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_FIELD,
            f"{where}: {field} is {classification} but carries a recovered value.")
    if classification == "FACT" and confidence != CONFIDENCE_HIGH:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_CONFIDENCE,
            f"{where}: {field} is FACT at {confidence} confidence; a medium/low "
            "association or reading is never promoted to a fact.")
    return FieldRecovery(
        field=field,
        original=value.get("original"),
        recovered=recovered,
        classification=classification,
        confidence=confidence,
        evidence_text=evidence_text,
    )


def parse_component_recoveries(
    value: Mapping[str, Any], *, registry: SourceRegistry | None = None,
) -> tuple[ComponentRecovery, ...]:
    if not isinstance(value, Mapping):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "component recoveries must be an object.")
    if value.get("schema") != COMPONENT_RECOVERIES_SCHEMA:
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA,
            f"schema {value.get('schema')!r} is not {COMPONENT_RECOVERIES_SCHEMA!r}.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    raw = value.get("recoveries")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ReconciliationRefused(
            RECONCILIATION_REFUSED_SCHEMA, "recoveries must be a list.")
    result: list[ComponentRecovery] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA, "a recovery must be an object.")
        recovery_id = _text(item.get("recovery_id"))
        subject = _text(item.get("subject"))
        subject_type = _text(item.get("subject_type"))
        proposed = _text(item.get("proposed_reconciliation"))
        if recovery_id is None or subject is None or subject_type is None \
                or proposed is None:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                "a component recovery requires recovery_id, subject, subject_type and "
                "proposed_reconciliation.")
        if recovery_id in seen:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_DUPLICATE,
                f"recovery_id {recovery_id!r} appears more than once.")
        seen.add(recovery_id)
        if subject_type not in SUBJECT_TYPES:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: subject_type must be one of {list(SUBJECT_TYPES)}.")
        if item.get("original_preserved") is not True:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_ORIGINAL_NOT_PRESERVED,
                f"{recovery_id}: original_preserved must be true; a recovery never "
                "replaces the original M4 record.")
        original_record = item.get("original_record")
        if not isinstance(original_record, Mapping):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: original_record must be present, even when the subject "
                "was not in the M4 inventory.")
        recovered = item.get("recovered_evidence")
        if not isinstance(recovered, Mapping) or not recovered:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: recovered_evidence must be a non-empty object.")
        raw_fields = item.get("field_observations") or ()
        if not isinstance(raw_fields, Sequence) or isinstance(raw_fields, (str, bytes)):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: field_observations must be a list.")
        fields = tuple(
            _field_recovery(field, f"{recovery_id}[{index}]")
            for index, field in enumerate(raw_fields, start=1))
        if not fields:
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: at least one field observation is required.")
        component_ids = item.get("component_ids") or ()
        if not isinstance(component_ids, Sequence) or isinstance(
                component_ids, (str, bytes)) or not all(
                isinstance(item, str) and item.strip() for item in component_ids):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: component_ids must be a list of non-empty strings.")
        notes = item.get("notes") or ()
        if not isinstance(notes, Sequence) or isinstance(notes, (str, bytes)) or not all(
                isinstance(note, str) and note.strip() for note in notes):
            raise ReconciliationRefused(
                RECONCILIATION_REFUSED_SCHEMA,
                f"{recovery_id}: notes must be a list of non-empty strings.")
        result.append(ComponentRecovery(
            recovery_id=recovery_id,
            subject=subject,
            subject_type=subject_type,
            component_ids=tuple(component_ids),
            source=_source(item.get("source"), reg),
            original_record=original_record,
            recovered_evidence=recovered,
            field_observations=fields,
            proposed_reconciliation=proposed,
            confidence=_confidence(item.get("confidence"), recovery_id),
            original_preserved=True,
            notes=tuple(notes),
        ))
    return tuple(result)


def load_component_recoveries(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[ComponentRecovery, ...]:
    return parse_component_recoveries(
        json.loads(Path(path).read_text(encoding="utf-8")), registry=registry)
