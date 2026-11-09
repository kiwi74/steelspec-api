"""A006 DESIGN MEMBER SCHEDULE ENRICHMENT — A READ-ONLY EVIDENCE OVERLAY.

WHAT THIS IS
============
A small, additive overlay of source-verified observations that the existing candidate
projection can apply WITHOUT rebuilding the register or editing any capture. It records:

    mark + field + value + source drawing/revision/page/citation + evidence text

It can also record that a captured value is superseded by the printed sheet, and that a
field is conflicted by the sources. Nothing here writes, extracts, infers A006 membership or
fills a value the drawings do not state.

THE RULES
=========
  * An observation is DIRECTLY_STATED only when the cited schedule/detail prints it.
  * A supersede names the exact captured value it replaces and the printed evidence; the
    original capture remains in the register.
  * A CONFLICTING result is explicit: the projection exposes the observations and leaves the
    field null. It never picks a winner.
  * This module performs no reads itself; `load_enrichment` reads a caller-provided file.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "ENRICHMENT_SCHEMA",
    "CLASSIFICATION_DIRECTLY_STATED",
    "CLASSIFICATION_CONFLICTING",
    "CLASSIFICATION_EVIDENCE_CONFLICT",
    "EnrichmentSource",
    "EnrichmentObservation",
    "EnrichmentSupersede",
    "EnrichmentConflict",
    "DesignMemberScheduleEnrichment",
    "EMPTY_ENRICHMENT",
    "parse_enrichment",
    "load_enrichment",
]

ENRICHMENT_SCHEMA = "steelspec-a006-design-member-schedule-enrichment-1"
CLASSIFICATION_DIRECTLY_STATED = "DIRECTLY_STATED"
CLASSIFICATION_CONFLICTING = "CONFLICTING"
CLASSIFICATION_EVIDENCE_CONFLICT = "EVIDENCE_CONFLICT"


@dataclasses.dataclass(frozen=True)
class EnrichmentSource:
    source_id: str
    file_name: str
    drawing_number: str | None
    revision: str | None
    page_number: int
    citation: str

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "EnrichmentSource":
        return cls(
            source_id=str(value["source_id"]),
            file_name=str(value["file_name"]),
            drawing_number=value.get("drawing_number"),
            revision=value.get("revision"),
            page_number=int(value["page_number"]),
            citation=str(value["citation"]),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "citation": self.citation,
        }


@dataclasses.dataclass(frozen=True)
class EnrichmentObservation:
    mark: str
    field: str
    value: Any
    classification: str
    source: EnrichmentSource
    evidence_text: str
    reference_kind: str | None = None
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "field": self.field,
            "value": self.value,
            "classification": self.classification,
            "source": self.source.as_mapping(),
            "evidence_text": self.evidence_text,
            "reference_kind": self.reference_kind,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class EnrichmentSupersede:
    """A captured value the printed sheet does not support, and the value it does state."""
    mark: str
    field: str
    drawing_number: str
    page_number: int
    previous_value: str
    corrected_value: str
    reason: str
    source: EnrichmentSource

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "field": self.field,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "previous_value": self.previous_value,
            "corrected_value": self.corrected_value,
            "reason": self.reason,
            "source": self.source.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class EnrichmentConflict:
    mark: str
    field: str
    values: tuple[Any, ...]
    classification: str
    statement: str
    sources: tuple[EnrichmentSource, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "field": self.field,
            "values": list(self.values),
            "classification": self.classification,
            "statement": self.statement,
            "sources": [source.as_mapping() for source in self.sources],
        }


@dataclasses.dataclass(frozen=True)
class DesignMemberScheduleEnrichment:
    observations: tuple[EnrichmentObservation, ...]
    supersedes: tuple[EnrichmentSupersede, ...]
    conflicts: tuple[EnrichmentConflict, ...]
    unrecoverable: Mapping[str, str]
    notes: tuple[str, ...]
    generated_on: str | None = None

    def observations_for(self, mark: str, field: str) -> tuple[EnrichmentObservation, ...]:
        return tuple(
            observation for observation in self.observations
            if observation.mark == mark and observation.field == field)

    def conflict_for(self, mark: str, field: str) -> EnrichmentConflict | None:
        for conflict in self.conflicts:
            if conflict.mark == mark and conflict.field == field:
                return conflict
        return None

    def supersedes_for(self, mark: str, field: str) -> tuple[EnrichmentSupersede, ...]:
        return tuple(
            rule for rule in self.supersedes
            if rule.mark == mark and rule.field == field)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": ENRICHMENT_SCHEMA,
            "generated_on": self.generated_on,
            "observations": [observation.as_mapping()
                             for observation in self.observations],
            "supersedes": [rule.as_mapping() for rule in self.supersedes],
            "conflicts": [conflict.as_mapping() for conflict in self.conflicts],
            "unrecoverable": dict(self.unrecoverable),
            "notes": list(self.notes),
        }


EMPTY_ENRICHMENT = DesignMemberScheduleEnrichment(
    observations=(), supersedes=(), conflicts=(), unrecoverable={}, notes=())


def _source(value: Mapping[str, Any] | None, *, where: str) -> EnrichmentSource:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}: source must be an object.")
    return EnrichmentSource.from_mapping(value)


def _observations(values: Sequence[Mapping[str, Any]]) -> tuple[EnrichmentObservation, ...]:
    observations = []
    for index, value in enumerate(values):
        where = f"observation {index}"
        if value.get("classification") not in (
                CLASSIFICATION_DIRECTLY_STATED, CLASSIFICATION_CONFLICTING):
            raise ValueError(f"{where}: unsupported classification.")
        if "mark" not in value or "field" not in value:
            raise ValueError(f"{where}: mark and field are required.")
        if not isinstance(value.get("evidence_text"), str) or not value["evidence_text"].strip():
            raise ValueError(f"{where}: evidence_text is required.")
        observations.append(EnrichmentObservation(
            mark=str(value["mark"]),
            field=str(value["field"]),
            value=value.get("value"),
            classification=str(value["classification"]),
            source=_source(value.get("source"), where=where),
            evidence_text=str(value["evidence_text"]),
            reference_kind=value.get("reference_kind"),
            note=value.get("note"),
        ))
    return tuple(observations)


def parse_enrichment(value: Mapping[str, Any]) -> DesignMemberScheduleEnrichment:
    if not isinstance(value, Mapping):
        raise ValueError("enrichment must be a JSON object.")
    if value.get("schema") != ENRICHMENT_SCHEMA:
        raise ValueError(
            f"enrichment schema {value.get('schema')!r} is not {ENRICHMENT_SCHEMA!r}.")
    supersedes = []
    for index, item in enumerate(value.get("supersedes") or ()):
        where = f"supersede {index}"
        supersedes.append(EnrichmentSupersede(
            mark=str(item["mark"]),
            field=str(item["field"]),
            drawing_number=str(item["drawing_number"]),
            page_number=int(item["page_number"]),
            previous_value=str(item["previous_value"]),
            corrected_value=str(item["corrected_value"]),
            reason=str(item["reason"]),
            source=_source(item.get("source"), where=where),
        ))
    conflicts = []
    for index, item in enumerate(value.get("conflicts") or ()):
        where = f"conflict {index}"
        sources = tuple(_source(source, where=where)
                        for source in item.get("sources") or ())
        conflicts.append(EnrichmentConflict(
            mark=str(item["mark"]),
            field=str(item["field"]),
            values=tuple(item.get("values") or ()),
            classification=str(item["classification"]),
            statement=str(item["statement"]),
            sources=sources,
        ))
    return DesignMemberScheduleEnrichment(
        observations=_observations(value.get("observations") or ()),
        supersedes=tuple(supersedes),
        conflicts=tuple(conflicts),
        unrecoverable=dict(value.get("unrecoverable") or {}),
        notes=tuple(value.get("notes") or ()),
        generated_on=value.get("generated_on"),
    )


def load_enrichment(path: str | Path) -> DesignMemberScheduleEnrichment:
    return parse_enrichment(json.loads(Path(path).read_text(encoding="utf-8")))
