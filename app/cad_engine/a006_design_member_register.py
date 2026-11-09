"""A006 DESIGN MEMBER REGISTER — DESIGN-SOURCE INVENTORY BEFORE ASSEMBLY.

WHY THIS EXISTS
===============
The design-source schedule path is EMPTY because no admitted design page states `A006` as
an assembly. The design drawings do, however, contain explicit member schedules (B1–B17,
C1–C3) with sections, and those schedules disagree between sheets. Requiring an A006 label
before showing any design member evidence hides the very inventory the engineer needs.

This module builds a read-only register from the admitted design page captures:

    mark -> every page/revision observation, every section value, citations,
            conflicts, missing fields, and whether any page states an assembly reference

It is NOT a schedule, NOT an A006 membership claim and NOT a chosen section. A mark with two
different sections is CONFLICTED; a mark with no section is MISSING_SECTION; a mark with a
section on one page and no section on another is INCOMPLETE. No value is preferred, no length
or position is invented, and fabrication documents are excluded before any row is read.

The register never mutates a frozen `DesignSourceGeneration`; when one is supplied it records
only its fingerprint.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_design_generation import (
    DesignSourceGeneration,
    ExcludedSource,
    generation_fingerprint,
)
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    assert_registry_does_not_reclassify_known_sources,
    PURPOSE_DESIGN_GENERATION,
    ObservedSource,
    SourceRegistry,
    classify_source,
)
from app.production_assembly_schedule import (
    RecordedDocument,
    recorded_documents_for_project,
)

__all__ = [
    "REGISTER_AGREED",
    "REGISTER_SINGLE_SOURCE",
    "REGISTER_CONFLICTED",
    "REGISTER_MISSING_SECTION",
    "REGISTER_INCOMPLETE",
    "REGISTER_STATUSES",
    "MemberObservation",
    "MemberRegisterConflict",
    "MemberRegisterRow",
    "DesignMemberRegister",
    "design_member_register_for_project",
]

REGISTER_AGREED = "AGREED"
REGISTER_SINGLE_SOURCE = "SINGLE_SOURCE"
REGISTER_CONFLICTED = "CONFLICTED"
REGISTER_MISSING_SECTION = "MISSING_SECTION"
REGISTER_INCOMPLETE = "INCOMPLETE"
REGISTER_STATUSES = (
    REGISTER_AGREED,
    REGISTER_SINGLE_SOURCE,
    REGISTER_CONFLICTED,
    REGISTER_MISSING_SECTION,
    REGISTER_INCOMPLETE,
)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, (int, float)) else None


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


@dataclasses.dataclass(frozen=True)
class MemberObservation:
    """One captured member row, with its drawing/page/revision provenance."""
    source_id: str
    file_name: str
    role: str
    document_id: str
    drawing_id: str
    drawing_number: str | None
    page_number: int
    revision: str | None
    mark: str
    member_type: str | None
    section: str | None
    quantity: int | None
    length_mm: float | int | None
    grid_reference: str | None
    detail_reference: str | None
    assembly_reference: str | None

    @property
    def citation(self) -> str:
        drawing = self.drawing_number or "UNSTATED DRAWING"
        revision = self.revision or "UNSTATED REV"
        return f"{self.file_name} {drawing} page {self.page_number} rev {revision}"

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "revision": self.revision,
            "mark": self.mark,
            "member_type": self.member_type,
            "section": self.section,
            "quantity": self.quantity,
            "length_mm": self.length_mm,
            "grid_reference": self.grid_reference,
            "detail_reference": self.detail_reference,
            "assembly_reference": self.assembly_reference,
            "citation": self.citation,
        }


def _section_observations(
    observations: Sequence[MemberObservation],
) -> dict[str, list[str]]:
    values: dict[str, set[str]] = {}
    for observation in observations:
        values.setdefault(observation.section or "UNSTATED", set()).add(
            observation.citation)
    return {section: sorted(citations) for section, citations in sorted(values.items())}


@dataclasses.dataclass(frozen=True)
class MemberRegisterConflict:
    mark: str
    field: str
    values: tuple[str, ...]
    citations: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "field": self.field,
            "values": list(self.values),
            "citations": list(self.citations),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class MemberRegisterRow:
    """One design mark, as every admitted page states it. No section is chosen."""
    mark: str
    status: str
    observations: tuple[MemberObservation, ...]
    sections: tuple[str, ...]
    member_types: tuple[str, ...]
    detail_references: tuple[str, ...]
    grid_references: tuple[str, ...]
    assembly_references: tuple[str, ...]
    conflicts: tuple[MemberRegisterConflict, ...]
    missing_fields: tuple[str, ...]
    source_ids: tuple[str, ...]
    page_citations: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "status": self.status,
            "sections": list(self.sections),
            "section_observations": _section_observations(self.observations),
            "member_types": list(self.member_types),
            "detail_references": list(self.detail_references),
            "grid_references": list(self.grid_references),
            "assembly_references": list(self.assembly_references),
            "assembly_membership_asserted": bool(self.assembly_references),
            "conflicts": [conflict.as_mapping() for conflict in self.conflicts],
            "missing_fields": list(self.missing_fields),
            "source_ids": list(self.source_ids),
            "page_citations": list(self.page_citations),
            "observations": [observation.as_mapping()
                             for observation in self.observations],
        }


@dataclasses.dataclass(frozen=True)
class DesignMemberRegister:
    project_id: str
    admitted_source_ids: tuple[str, ...]
    excluded_sources: tuple[ExcludedSource, ...]
    rows: tuple[MemberRegisterRow, ...]
    conflicts: tuple[MemberRegisterConflict, ...]
    status_counts: tuple[tuple[str, int], ...]
    parse_failed_pages: tuple[tuple[str, int], ...]
    generation_fingerprint: str | None
    notes: tuple[str, ...]

    def row(self, mark: str) -> MemberRegisterRow:
        for row in self.rows:
            if row.mark == mark:
                return row
        raise KeyError(mark)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": "steelspec-a006-design-member-register-1",
            "project_id": self.project_id,
            "admitted_source_ids": list(self.admitted_source_ids),
            "excluded_sources": [source.as_mapping()
                                 for source in self.excluded_sources],
            "generation_fingerprint": self.generation_fingerprint,
            "design_generation_impact": "NONE",
            "status_counts": dict(self.status_counts),
            "row_count": len(self.rows),
            "conflict_count": len(self.conflicts),
            "parse_failed_pages": [
                {"source_id": source_id, "page_number": page_number}
                for source_id, page_number in self.parse_failed_pages
            ],
            "rows": [row.as_mapping() for row in self.rows],
            "conflicts": [conflict.as_mapping() for conflict in self.conflicts],
            "notes": list(self.notes),
        }


def _observed(document: RecordedDocument) -> ObservedSource:
    return ObservedSource(
        content_sha256=document.content_sha256,
        page_count=document.page_count,
        document_id=document.document_id,
        byte_size=document.byte_size,
    )


def _excluded(document: RecordedDocument, code: str, statement: str,
              *, source_id: str | None = None,
              role: str | None = None) -> ExcludedSource:
    return ExcludedSource(
        document_id=document.document_id,
        drawing_id=document.drawing_id,
        source_id=source_id,
        content_sha256=document.content_sha256,
        page_count=document.page_count,
        role=role,
        code=code,
        statement=statement,
    )


def _conflicts_for(mark: str, observations: Sequence[MemberObservation]) -> tuple[
        MemberRegisterConflict, ...]:
    sections = tuple(sorted({
        observation.section for observation in observations
        if observation.section
    }))
    conflicts: list[MemberRegisterConflict] = []
    if len(sections) > 1:
        conflicts.append(MemberRegisterConflict(
            mark=mark,
            field="section",
            values=sections,
            citations=tuple(sorted({
                observation.citation for observation in observations
            })),
            statement=(
                f"{mark} has conflicting captured sections ({', '.join(sections)}); no "
                "section is preferred and the row is not usable as a schedule value until "
                "the drawing conflict is resolved."
            ),
        ))
    return tuple(conflicts)


def _row(mark: str, observations: Sequence[MemberObservation]) -> MemberRegisterRow:
    sections = tuple(sorted({
        observation.section for observation in observations if observation.section
    }))
    missing_section_observations = [
        observation for observation in observations if not observation.section
    ]
    conflicts = _conflicts_for(mark, observations)
    if len(sections) > 1:
        status = REGISTER_CONFLICTED
    elif not sections:
        status = REGISTER_MISSING_SECTION
    elif missing_section_observations:
        status = REGISTER_INCOMPLETE
    elif len({
        (observation.source_id, observation.document_id, observation.page_number)
        for observation in observations
    }) > 1:
        status = REGISTER_AGREED
    else:
        status = REGISTER_SINGLE_SOURCE

    missing_fields: list[str] = []
    if not sections:
        missing_fields.append("section")
    if not any(observation.length_mm is not None for observation in observations):
        missing_fields.append("length_mm")
    if not any(observation.quantity is not None for observation in observations):
        missing_fields.append("quantity")
    if not any(observation.grid_reference for observation in observations):
        missing_fields.append("grid_reference")
    if not any(observation.detail_reference for observation in observations):
        missing_fields.append("detail_reference")

    def _distinct(values) -> tuple[str, ...]:
        return tuple(sorted({value for value in values if value}))

    return MemberRegisterRow(
        mark=mark,
        status=status,
        observations=tuple(sorted(
            observations,
            key=lambda observation: (
                observation.source_id, observation.page_number, observation.section or ""))),
        sections=sections,
        member_types=_distinct(observation.member_type for observation in observations),
        detail_references=_distinct(
            observation.detail_reference for observation in observations),
        grid_references=_distinct(
            observation.grid_reference for observation in observations),
        assembly_references=_distinct(
            observation.assembly_reference for observation in observations),
        conflicts=conflicts,
        missing_fields=tuple(missing_fields),
        source_ids=_distinct(observation.source_id for observation in observations),
        page_citations=_distinct(observation.citation for observation in observations),
    )


def design_member_register_for_project(
    project_id: str,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: DesignSourceGeneration | None = None,
) -> DesignMemberRegister:
    """Build the design member register from admitted design page captures only.

    Fabrication/assembly/reference documents are excluded by the source-role gate before any
    member row is read. No section is chosen, no length/position is invented and no A006
    membership is inferred. The frozen generation is only fingerprinted, never changed.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    if generation is not None and not isinstance(generation, DesignSourceGeneration):
        raise TypeError("generation must be a DesignSourceGeneration or None.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    # The same admission rule as the schedule gate: a custom registry may add synthetic
    # design sources but may not relabel registered comparison/reference material.
    assert_registry_does_not_reclassify_known_sources(reg)

    documents = recorded_documents_for_project(
        project_id, repository=repository, with_document_identity=True)
    admitted: list[tuple[RecordedDocument, Any]] = []
    excluded: list[ExcludedSource] = []
    for document in documents:
        classification = classify_source(
            _observed(document), registry=reg, purpose=PURPOSE_DESIGN_GENERATION)
        if not classification.generation_permitted:
            excluded.append(ExcludedSource(
                document_id=document.document_id,
                drawing_id=document.drawing_id,
                source_id=(classification.source.source_id
                           if classification.source is not None else None),
                content_sha256=document.content_sha256,
                page_count=document.page_count,
                role=classification.role,
                code=classification.refusal_code or "A006_MEMBER_REGISTER_NOT_ADMITTED",
                statement=classification.statement,
            ))
            continue
        if not document.lineage_consistent:
            excluded.append(_excluded(
                document, "A006_MEMBER_REGISTER_LINEAGE_INCONSISTENT",
                "capture rows do not all name this document's drawing and drawing set.",
                source_id=(classification.source.source_id
                           if classification.source is not None else None),
                role=classification.role))
            continue
        admitted.append((document, classification.source))

    observations: list[MemberObservation] = []
    parse_failed: list[tuple[str, int]] = []
    for document, registered in admitted:
        for page in document.pages:
            if not isinstance(page, Mapping):
                continue
            page_number = page.get("page_number")
            if isinstance(page_number, bool) or not isinstance(page_number, int):
                continue
            if page.get("parse_failed"):
                parse_failed.append((document.document_id or "", page_number))
                continue
            for member in page.get("raw_members") or ():
                if not isinstance(member, Mapping):
                    continue
                mark = _text(member.get("mark"))
                if mark is None:
                    continue
                observations.append(MemberObservation(
                    source_id=registered.source_id,
                    file_name=registered.file_name,
                    role=registered.role,
                    document_id=document.document_id or "",
                    drawing_id=document.drawing_id,
                    drawing_number=_text(page.get("drawing_number")),
                    page_number=page_number,
                    revision=_text(page.get("revision")),
                    mark=mark,
                    member_type=_text(member.get("member_type")),
                    section=_text(member.get("section")),
                    quantity=_integer(member.get("quantity")),
                    length_mm=_number(member.get("length_mm")),
                    grid_reference=_text(member.get("grid_reference")),
                    detail_reference=_text(member.get("detail_reference")),
                    assembly_reference=_text(member.get("assembly_reference")),
                ))

    grouped: dict[str, list[MemberObservation]] = {}
    for observation in observations:
        grouped.setdefault(observation.mark, []).append(observation)
    rows = tuple(_row(mark, grouped[mark]) for mark in sorted(grouped))
    conflicts = tuple(
        conflict for row in rows for conflict in row.conflicts)
    counts = {status: 0 for status in REGISTER_STATUSES}
    for row in rows:
        counts[row.status] += 1

    return DesignMemberRegister(
        project_id=project_id,
        admitted_source_ids=tuple(sorted({
            registered.source_id for _, registered in admitted
        })),
        excluded_sources=tuple(excluded),
        rows=rows,
        conflicts=conflicts,
        status_counts=tuple((status, counts[status]) for status in REGISTER_STATUSES),
        parse_failed_pages=tuple(sorted(parse_failed)),
        generation_fingerprint=(
            generation_fingerprint(generation) if generation is not None else None),
        notes=(
            "This register is not a schedule. It records every captured section statement "
            "per design mark; it does not choose a section, assign A006 membership, or "
            "invent length, quantity, position or connection data.",
            "A CONFLICTED row is a review item, not a resolved value.",
            "Fabrication/assembly/reference documents are excluded by the source-role gate "
            "before any member row is read.",
        ),
    )
