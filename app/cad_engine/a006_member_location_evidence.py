"""A006 MEMBER LOCATION AND CONNECTIVITY EVIDENCE — A READ-ONLY OVERLAY.

WHAT THIS IS
============
A small, additive evidence layer for the design member locations and member-to-member
connectivity visible on the admitted structural drawings. It records the SOURCE-NATIVE label,
the sheet/level, any detail callout, and whether the relationship is:

    DIRECT              the drawing prints the label/callout/text
    DRAWING_ESTABLISHED the drawing's own labelled geometry establishes the relationship
    AMBIGUOUS           the drawing suggests it but does not establish it

It records only what a person can point at on the cited sheet. A grid observation with no
explicit member-to-grid statement is recorded as AMBIGUOUS with `grid_reference = null`,
never converted from proximity, scale or a grid span.

WHAT IT DOES NOT DO
===================
  * it does not infer A006 membership, dimensions or quantities;
  * it does not choose between conflicting observations;
  * it does not edit a capture, the register or the frozen generation;
  * it does not admit a fabrication/comparison source.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "LOCATION_EVIDENCE_SCHEMA",
    "DIRECTNESS_DIRECT",
    "DIRECTNESS_DRAWING_ESTABLISHED",
    "DIRECTNESS_AMBIGUOUS",
    "STATUS_OBSERVED",
    "STATUS_AMBIGUOUS",
    "STATUS_CONFLICTED",
    "STATUS_NOT_ESTABLISHED",
    "KIND_MEMBER_LABEL",
    "KIND_GRID_REFERENCE",
    "KIND_LEVEL_CONTEXT",
    "KIND_DETAIL_CALLOUT",
    "KIND_MEMBER_TO_MEMBER",
    "KIND_NO_VERIFIED_CALLOUT",
    "LocationSource",
    "MemberLocationObservation",
    "MemberLocationEvidence",
    "EMPTY_LOCATION_EVIDENCE",
    "parse_location_evidence",
    "load_location_evidence",
]

LOCATION_EVIDENCE_SCHEMA = "steelspec-a006-member-location-evidence-1"

DIRECTNESS_DIRECT = "DIRECT"
DIRECTNESS_DRAWING_ESTABLISHED = "DRAWING_ESTABLISHED"
DIRECTNESS_AMBIGUOUS = "AMBIGUOUS"
DIRECTNESSES = (
    DIRECTNESS_DIRECT, DIRECTNESS_DRAWING_ESTABLISHED, DIRECTNESS_AMBIGUOUS)

STATUS_OBSERVED = "OBSERVED"
STATUS_AMBIGUOUS = "AMBIGUOUS"
STATUS_CONFLICTED = "CONFLICTED"
STATUS_NOT_ESTABLISHED = "NOT_ESTABLISHED"
STATUSES = (
    STATUS_OBSERVED, STATUS_AMBIGUOUS, STATUS_CONFLICTED, STATUS_NOT_ESTABLISHED)

KIND_MEMBER_LABEL = "MEMBER_LABEL"
KIND_GRID_REFERENCE = "GRID_REFERENCE"
KIND_LEVEL_CONTEXT = "LEVEL_CONTEXT"
KIND_DETAIL_CALLOUT = "DETAIL_CALLOUT"
KIND_MEMBER_TO_MEMBER = "MEMBER_TO_MEMBER"
KIND_NO_VERIFIED_CALLOUT = "NO_VERIFIED_CALLOUT"
KINDS = (
    KIND_MEMBER_LABEL, KIND_GRID_REFERENCE, KIND_LEVEL_CONTEXT,
    KIND_DETAIL_CALLOUT, KIND_MEMBER_TO_MEMBER, KIND_NO_VERIFIED_CALLOUT)


@dataclasses.dataclass(frozen=True)
class LocationSource:
    source_id: str
    file_name: str
    drawing_number: str | None
    revision: str | None
    page_number: int
    citation: str

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "LocationSource":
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
class MemberLocationObservation:
    """ONE relationship printed, drawn or suggested on one cited sheet."""
    evidence_id: str
    mark: str
    kind: str
    source_native_label: str | None
    directness: str
    status: str
    source: LocationSource
    evidence_text: str
    related_mark: str | None = None
    related_label: str | None = None
    relationship: str | None = None
    grid_reference: str | None = None
    level_context: str | None = None
    detail_reference: str | None = None
    note: str | None = None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "mark": self.mark,
            "kind": self.kind,
            "source_native_label": self.source_native_label,
            "related_mark": self.related_mark,
            "related_label": self.related_label,
            "relationship": self.relationship,
            "grid_reference": self.grid_reference,
            "level_context": self.level_context,
            "detail_reference": self.detail_reference,
            "directness": self.directness,
            "status": self.status,
            "source": self.source.as_mapping(),
            "evidence_text": self.evidence_text,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class MemberLocationEvidence:
    observations: tuple[MemberLocationObservation, ...]
    notes: tuple[str, ...]
    generated_on: str | None = None

    def for_mark(self, mark: str) -> tuple[MemberLocationObservation, ...]:
        return tuple(item for item in self.observations if item.mark == mark)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": LOCATION_EVIDENCE_SCHEMA,
            "generated_on": self.generated_on,
            "observation_count": len(self.observations),
            "marks": sorted({item.mark for item in self.observations}),
            "observations": [item.as_mapping() for item in self.observations],
            "notes": list(self.notes),
        }


EMPTY_LOCATION_EVIDENCE = MemberLocationEvidence(observations=(), notes=())


def _source(value: Mapping[str, Any] | None, *, where: str) -> LocationSource:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}: source must be an object.")
    return LocationSource.from_mapping(value)


def parse_location_evidence(value: Mapping[str, Any]) -> MemberLocationEvidence:
    if not isinstance(value, Mapping):
        raise ValueError("location evidence must be a JSON object.")
    if value.get("schema") != LOCATION_EVIDENCE_SCHEMA:
        raise ValueError(
            f"location evidence schema {value.get('schema')!r} is not "
            f"{LOCATION_EVIDENCE_SCHEMA!r}.")
    observations = []
    for index, item in enumerate(value.get("observations") or ()):
        where = f"observation {index}"
        if item.get("kind") not in KINDS:
            raise ValueError(f"{where}: unsupported kind {item.get('kind')!r}.")
        if item.get("directness") not in DIRECTNESSES:
            raise ValueError(f"{where}: unsupported directness {item.get('directness')!r}.")
        if item.get("status") not in STATUSES:
            raise ValueError(f"{where}: unsupported status {item.get('status')!r}.")
        if not (isinstance(item.get("mark"), str) and item["mark"].strip()):
            raise ValueError(f"{where}: mark is required.")
        if not (isinstance(item.get("evidence_text"), str)
                and item["evidence_text"].strip()):
            raise ValueError(f"{where}: evidence_text is required.")
        observations.append(MemberLocationObservation(
            evidence_id=str(item["evidence_id"]),
            mark=str(item["mark"]),
            kind=str(item["kind"]),
            source_native_label=item.get("source_native_label"),
            directness=str(item["directness"]),
            status=str(item["status"]),
            source=_source(item.get("source"), where=where),
            evidence_text=str(item["evidence_text"]),
            related_mark=item.get("related_mark"),
            related_label=item.get("related_label"),
            relationship=item.get("relationship"),
            grid_reference=item.get("grid_reference"),
            level_context=item.get("level_context"),
            detail_reference=item.get("detail_reference"),
            note=item.get("note"),
        ))
    return MemberLocationEvidence(
        observations=tuple(observations),
        notes=tuple(value.get("notes") or ()),
        generated_on=value.get("generated_on"),
    )


def load_location_evidence(path: str | Path) -> MemberLocationEvidence:
    return parse_location_evidence(
        json.loads(Path(path).read_text(encoding="utf-8")))
