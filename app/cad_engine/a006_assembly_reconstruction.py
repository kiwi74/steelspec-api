"""A006 EVIDENCE-BACKED ASSEMBLY RECONSTRUCTION — DESIGN SOURCES ONLY.

WHAT THIS IS
============
A read-only reconstruction of what the ADMITTED design sources establish about A006. It
composes the existing layers rather than restating them:

    a006_source_registry          which documents may contribute
    a006_design_member_register   every captured member/section observation, per page
    a006_design_schedule_candidate the agreed, multi-page member candidates
    a006_member_location_evidence the printed member/relationship evidence, per sheet
    the admitted pages' own raw_connections  the printed connection details

The result distinguishes, for every item:

    FACT          printed on an admitted design page and cited to drawing/page/revision
    INFERENCE     suggested by the drawing but not established by it
    UNRESOLVED    the sources disagree, or a required fact is not stated
    NOT_ESTABLISHED  the evidence does not establish the proposition at all

A006 MEMBERSHIP IS ASSERTED ONLY WHEN AN ADMITTED DESIGN PAGE SAYS SO
=====================================================================
The reconstruction does not infer A006 membership from a mark, a detail, a sheet, a note,
proximity, the shop drawings or the existence of a steel schedule. A member enters
`assembly_members` only when an admitted design page's own `assembly_reference` states the
requested assembly. In the current Sarsfield design captures no page states A006, so the
result is EMPTY and every member row is listed as evidence that does NOT establish A006
membership. That is the correct fail-closed result, not an incomplete implementation.

CONNECTIONS ARE NOT ASSOCIATED BY COINCIDENCE
=============================================
A printed connection detail is recorded as a FACT about that detail. Its A006
applicability is a SEPARATE conclusion. A connection is `ASSERTED_BY_MEMBER` only when it
names a member whose A006 membership is asserted by a design page. A connection that names
a design member without A006 membership is `MEMBER_NOT_A006`; a connection that names no
member is `NOT_ESTABLISHED`. A detail on the same sheet as a member is never assumed to
apply to it.

WHAT THIS MODULE DOES NOT DO
============================
  * it never reads a PDF or calls a model;
  * it never admits ASSY, FABS, GA, the PFC amendment, an ISO, a fabrication schedule or a
    completed fabrication package: the source-role gate runs first;
  * it never chooses a conflicted section, length, grid reference, detail reference or
    assembly reference;
  * it never invents a member relationship, connection geometry, position or dimension;
  * it writes nothing and does not mutate a frozen `DesignSourceGeneration`.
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
from app.cad_engine.a006_design_member_register import (
    REGISTER_CONFLICTED,
    MemberRegisterRow,
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (
    DesignMemberScheduleCandidate,
    design_member_schedule_candidates,
)
from app.cad_engine.a006_design_schedule_enrichment import (
    DesignMemberScheduleEnrichment,
)
from app.cad_engine.a006_member_location_evidence import (
    DIRECTNESS_AMBIGUOUS,
    DIRECTNESS_DIRECT,
    DIRECTNESS_DRAWING_ESTABLISHED,
    KIND_MEMBER_TO_MEMBER,
    STATUS_AMBIGUOUS,
    STATUS_CONFLICTED,
    STATUS_NOT_ESTABLISHED,
    STATUS_OBSERVED,
    MemberLocationEvidence,
    MemberLocationObservation,
)
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    PURPOSE_DESIGN_GENERATION,
    ObservedSource,
    SourceRegistry,
    assert_registry_does_not_reclassify_known_sources,
    classify_source,
)
from app.cad_engine.a006_steel_schedule_readiness import classify_steel_section
from app.production_assembly_schedule import (
    RecordedDocument,
    recorded_documents_for_project,
)

__all__ = [
    "RECONSTRUCTION_SCHEMA",
    "MEMBERSHIP_NOT_ASSERTED",
    "MEMBERSHIP_ASSERTED_BY_SOURCE",
    "MEMBERSHIP_STATUSES",
    "RECONSTRUCTION_STATE_EMPTY",
    "RECONSTRUCTION_STATE_EVIDENCE_ONLY",
    "RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED",
    "RECONSTRUCTION_STATES",
    "BASIS_FACT",
    "BASIS_INFERENCE",
    "BASIS_UNRESOLVED",
    "BASIS_NOT_ESTABLISHED",
    "BASES",
    "CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER",
    "CONNECTION_APPLICABILITY_MEMBER_NOT_A006",
    "CONNECTION_APPLICABILITY_NOT_ESTABLISHED",
    "CONNECTION_APPLICABILITIES",
    "UNRESOLVED_MEMBERSHIP_NOT_ASSERTED",
    "UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED",
    "UNRESOLVED_MEMBER_EVIDENCE_NOT_AGREED",
    "UNRESOLVED_MEMBER_CITATION_INCOMPLETE",
    "UNRESOLVED_MEMBER_RELATIONSHIP_UNSUPPORTED",
    "UNRESOLVED_LENGTHS_NOT_STATED",
    "UNRESOLVED_QUANTITIES_NOT_STATED",
    "UNRESOLVED_GRID_LOCATIONS_NOT_STATED",
    "UNRESOLVED_CONNECTIONS_NOT_ASSOCIATED",
    "UNRESOLVED_CONNECTION_GEOMETRY_NOT_DERIVED",
    "UNRESOLVED_POSITIONS_NOT_DERIVED",
    "UNRESOLVED_REVISION_APPLICABILITY_UNRESOLVED",
    "UNRESOLVED_FROZEN_SCHEDULE_EMPTY",
    "ReconstructionCitation",
    "MemberEvidence",
    "ExcludedMemberEvidence",
    "RelationshipEvidence",
    "ConnectionEvidence",
    "UnresolvedItem",
    "A006AssemblyReconstruction",
    "reconstruct_a006_assembly_for_project",
]

RECONSTRUCTION_SCHEMA = "steelspec-a006-assembly-reconstruction-1"

MEMBERSHIP_NOT_ASSERTED = "NOT_ASSERTED"
MEMBERSHIP_ASSERTED_BY_SOURCE = "ASSERTED_BY_SOURCE"
MEMBERSHIP_STATUSES = (MEMBERSHIP_NOT_ASSERTED, MEMBERSHIP_ASSERTED_BY_SOURCE)

RECONSTRUCTION_STATE_EMPTY = "EMPTY"
RECONSTRUCTION_STATE_EVIDENCE_ONLY = "EVIDENCE_ONLY"
RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED = "ASSEMBLY_ESTABLISHED"
RECONSTRUCTION_STATES = (
    RECONSTRUCTION_STATE_EMPTY,
    RECONSTRUCTION_STATE_EVIDENCE_ONLY,
    RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED,
)

BASIS_FACT = "FACT"
BASIS_INFERENCE = "INFERENCE"
BASIS_UNRESOLVED = "UNRESOLVED"
BASIS_NOT_ESTABLISHED = "NOT_ESTABLISHED"
BASES = (BASIS_FACT, BASIS_INFERENCE, BASIS_UNRESOLVED, BASIS_NOT_ESTABLISHED)

CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER = "ASSERTED_BY_MEMBER"
CONNECTION_APPLICABILITY_MEMBER_NOT_A006 = "MEMBER_NOT_A006"
CONNECTION_APPLICABILITY_NOT_ESTABLISHED = "NOT_ESTABLISHED"
CONNECTION_APPLICABILITIES = (
    CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER,
    CONNECTION_APPLICABILITY_MEMBER_NOT_A006,
    CONNECTION_APPLICABILITY_NOT_ESTABLISHED,
)

UNRESOLVED_MEMBERSHIP_NOT_ASSERTED = "A006_MEMBERSHIP_NOT_ASSERTED"
UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED = "A006_MEMBER_EVIDENCE_CONFLICTED"
UNRESOLVED_MEMBER_EVIDENCE_NOT_AGREED = "A006_MEMBER_EVIDENCE_NOT_AGREED"
UNRESOLVED_MEMBER_CITATION_INCOMPLETE = "A006_MEMBER_CITATION_INCOMPLETE"
UNRESOLVED_MEMBER_RELATIONSHIP_UNSUPPORTED = "A006_MEMBER_RELATIONSHIP_UNSUPPORTED"
UNRESOLVED_LENGTHS_NOT_STATED = "A006_LENGTHS_NOT_STATED"
UNRESOLVED_QUANTITIES_NOT_STATED = "A006_QUANTITIES_NOT_STATED"
UNRESOLVED_GRID_LOCATIONS_NOT_STATED = "A006_GRID_LOCATIONS_NOT_STATED"
UNRESOLVED_CONNECTIONS_NOT_ASSOCIATED = "A006_CONNECTIONS_NOT_ASSOCIATED"
UNRESOLVED_CONNECTION_GEOMETRY_NOT_DERIVED = "A006_CONNECTION_GEOMETRY_NOT_DERIVED"
UNRESOLVED_POSITIONS_NOT_DERIVED = "A006_POSITIONS_NOT_DERIVED"
UNRESOLVED_REVISION_APPLICABILITY_UNRESOLVED = "A006_REVISION_APPLICABILITY_UNRESOLVED"
UNRESOLVED_FROZEN_SCHEDULE_EMPTY = "A006_FROZEN_SCHEDULE_EMPTY"

#: The wording a reader is given for each basis. It is part of the wire form so no caller
#: can present an inference as a fact by relabelling a field.
BASIS_LEGEND = {
    BASIS_FACT: "printed on an admitted design page and cited to drawing/page/revision",
    BASIS_INFERENCE: "suggested by the cited design page but NOT established by it",
    BASIS_UNRESOLVED: "the admitted design sources disagree or do not state the fact",
    BASIS_NOT_ESTABLISHED: "the design evidence does not establish the proposition",
}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _unique(values: Sequence[Any]) -> tuple[Any, ...]:
    seen: list[Any] = []
    for value in values:
        if value is None:
            continue
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _same_assembly(value: Any, assembly_reference: str) -> bool:
    if not isinstance(value, str):
        return False
    return value.strip().upper() == assembly_reference.strip().upper()


def _citation(
    *,
    source_id: str,
    file_name: str,
    role: str,
    document_id: str | None,
    drawing_id: str | None,
    drawing_number: str | None,
    revision: str | None,
    page_number: int,
) -> "ReconstructionCitation":
    drawing = drawing_number or "UNSTATED DRAWING"
    rev = revision or "UNSTATED REV"
    return ReconstructionCitation(
        source_id=source_id,
        file_name=file_name,
        role=role,
        document_id=document_id,
        drawing_id=drawing_id,
        drawing_number=drawing_number,
        revision=revision,
        page_number=page_number,
        citation=f"{file_name} {drawing} page {page_number} rev {rev}",
    )


@dataclasses.dataclass(frozen=True)
class ReconstructionCitation:
    """One source page a fact is cited to. The citation is never inferred from a mark."""
    source_id: str
    file_name: str
    role: str
    document_id: str | None
    drawing_id: str | None
    drawing_number: str | None
    revision: str | None
    page_number: int
    citation: str

    @property
    def complete(self) -> bool:
        return bool(self.drawing_number and self.revision)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "citation": self.citation,
            "citation_complete": self.complete,
        }


@dataclasses.dataclass(frozen=True)
class MemberEvidence:
    """One design mark's printed member evidence. It is NOT an A006 member row."""
    mark: str
    section: str
    member_type: str | None
    steel_state: str
    steel_family: str | None
    register_status: str
    a006_membership: str
    membership_basis: str
    evidence_basis: str
    quantity: int | None
    length_mm: float | int | None
    grid_reference: str | None
    detail_reference: str | None
    assembly_references: tuple[str, ...]
    citations: tuple[ReconstructionCitation, ...]
    evidence_text: str
    unresolved_fields: tuple[str, ...]
    conflicting_fields: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "member_type": self.member_type,
            "steel_state": self.steel_state,
            "steel_family": self.steel_family,
            "register_status": self.register_status,
            "a006_membership": self.a006_membership,
            "membership_basis": self.membership_basis,
            "evidence_basis": self.evidence_basis,
            "quantity": self.quantity,
            "length_mm": self.length_mm,
            "grid_reference": self.grid_reference,
            "detail_reference": self.detail_reference,
            "assembly_references": list(self.assembly_references),
            "citations": [citation.as_mapping() for citation in self.citations],
            "evidence_text": self.evidence_text,
            "unresolved_fields": list(self.unresolved_fields),
            "conflicting_fields": list(self.conflicting_fields),
        }


@dataclasses.dataclass(frozen=True)
class ExcludedMemberEvidence:
    """A design mark the candidate projection could not admit, with the reason."""
    mark: str
    status: str
    reason: str
    sections: tuple[str, ...]
    missing_fields: tuple[str, ...]
    a006_membership: str
    evidence_basis: str
    citations: tuple[ReconstructionCitation, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "status": self.status,
            "reason": self.reason,
            "sections": list(self.sections),
            "missing_fields": list(self.missing_fields),
            "a006_membership": self.a006_membership,
            "evidence_basis": self.evidence_basis,
            "citations": [citation.as_mapping() for citation in self.citations],
        }


@dataclasses.dataclass(frozen=True)
class RelationshipEvidence:
    """One printed member-to-member relationship, with its A006 applicability separated."""
    evidence_id: str
    mark: str
    related_mark: str | None
    kind: str
    relationship: str | None
    directness: str
    status: str
    evidence_text: str
    citation: ReconstructionCitation
    a006_applicability: str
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
            "citation": self.citation.as_mapping(),
            "a006_applicability": self.a006_applicability,
            "basis": self.basis,
        }


@dataclasses.dataclass(frozen=True)
class ConnectionEvidence:
    """One printed connection record. Its A006 applicability is a separate conclusion."""
    detail_reference: str | None
    connection_type: str | None
    connects_members: tuple[str, ...]
    cited_by_marks: tuple[str, ...]
    bolts: tuple[Mapping[str, Any], ...]
    plates: tuple[Mapping[str, Any], ...]
    welds: tuple[Mapping[str, Any], ...]
    material: Any
    confidence: Any
    citation: ReconstructionCitation
    a006_applicability: str
    basis: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "detail_reference": self.detail_reference,
            "connection_type": self.connection_type,
            "connects_members": list(self.connects_members),
            "cited_by_marks": list(self.cited_by_marks),
            "bolts": [dict(item) for item in self.bolts],
            "plates": [dict(item) for item in self.plates],
            "welds": [dict(item) for item in self.welds],
            "material": self.material,
            "confidence": self.confidence,
            "citation": self.citation.as_mapping(),
            "a006_applicability": self.a006_applicability,
            "basis": self.basis,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class UnresolvedItem:
    code: str
    statement: str
    marks: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "statement": self.statement,
            "marks": list(self.marks),
            "sources": list(self.sources),
        }


@dataclasses.dataclass(frozen=True)
class A006AssemblyReconstruction:
    """The design-evidence reconstruction. It is a statement about evidence, not a package."""
    project_id: str
    assembly_reference: str
    membership_status: str
    membership_basis: str
    state: str
    member_evidence: tuple[MemberEvidence, ...]
    assembly_members: tuple[str, ...]
    excluded_members: tuple[ExcludedMemberEvidence, ...]
    location_observations: tuple[RelationshipEvidence, ...]
    relationships: tuple[RelationshipEvidence, ...]
    connections: tuple[ConnectionEvidence, ...]
    unresolved: tuple[UnresolvedItem, ...]
    admitted_source_ids: tuple[str, ...]
    excluded_sources: tuple[ExcludedSource, ...]
    generation_fingerprint: str | None
    frozen_schedule_populated: bool | None
    notes: tuple[str, ...]

    @property
    def design_generation_impact(self) -> str:
        return "NONE"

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
            "schema": RECONSTRUCTION_SCHEMA,
            "project_id": self.project_id,
            "assembly_reference": self.assembly_reference,
            "membership_status": self.membership_status,
            "membership_basis": self.membership_basis,
            "state": self.state,
            "design_generation_impact": self.design_generation_impact,
            "independent_verification": self.independent_verification,
            "fabrication_ready": self.fabrication_ready,
            "engineering_approved": self.engineering_approved,
            "assembly_members": list(self.assembly_members),
            "member_evidence": [item.as_mapping() for item in self.member_evidence],
            "excluded_members": [item.as_mapping() for item in self.excluded_members],
            "location_observations": [
                item.as_mapping() for item in self.location_observations],
            "relationships": [item.as_mapping() for item in self.relationships],
            "connections": [item.as_mapping() for item in self.connections],
            "unresolved": [item.as_mapping() for item in self.unresolved],
            "admitted_source_ids": list(self.admitted_source_ids),
            "excluded_sources": [source.as_mapping()
                                 for source in self.excluded_sources],
            "generation_fingerprint": self.generation_fingerprint,
            "frozen_schedule_populated": self.frozen_schedule_populated,
            "basis_legend": dict(BASIS_LEGEND),
            "notes": list(self.notes),
        }


def _candidate_citations(row: DesignMemberScheduleCandidate) -> tuple[ReconstructionCitation, ...]:
    return tuple(
        _citation(
            source_id=source.source_id,
            file_name=source.file_name,
            role=source.role,
            document_id=source.document_id,
            drawing_id=source.drawing_id,
            drawing_number=source.drawing_number,
            revision=source.revision,
            page_number=source.page_number,
        )
        for source in row.sources
    )


def _observation_citations(row: MemberRegisterRow) -> tuple[ReconstructionCitation, ...]:
    return tuple(
        _citation(
            source_id=observation.source_id,
            file_name=observation.file_name,
            role=observation.role,
            document_id=observation.document_id,
            drawing_id=observation.drawing_id,
            drawing_number=observation.drawing_number,
            revision=observation.revision,
            page_number=observation.page_number,
        )
        for observation in row.observations
    )


def _member_evidence(
    row: DesignMemberScheduleCandidate,
    membership_marks: frozenset[str],
) -> MemberEvidence:
    classification = classify_steel_section(row.section)
    asserted = row.mark in membership_marks
    citations = _candidate_citations(row)
    # A candidate row is AGREED across its cited pages, so the printed section is a FACT
    # about those pages. Single-source corroboration is not "agreement", but the value is
    # still printed rather than inferred; `register_status` carries that distinction.
    basis = BASIS_FACT
    return MemberEvidence(
        mark=row.mark,
        section=row.section,
        member_type=row.member_type,
        steel_state=classification.state,
        steel_family=classification.family,
        register_status=row.register_status,
        a006_membership=(
            MEMBERSHIP_ASSERTED_BY_SOURCE if asserted else MEMBERSHIP_NOT_ASSERTED),
        membership_basis=(
            "an admitted design page states this mark belongs to "
            f"{row.assembly_reference or 'the requested assembly'}"
            if asserted else
            "no admitted design page states an assembly reference for this mark"),
        evidence_basis=basis,
        quantity=row.quantity,
        length_mm=row.length_mm,
        grid_reference=row.grid_reference,
        detail_reference=row.detail_reference,
        assembly_references=row.assembly_references,
        citations=citations,
        evidence_text=(
            f"{row.mark}: the admitted design pages state section {row.section!r}."
        ),
        unresolved_fields=row.unresolved_fields,
        conflicting_fields=row.evidence_conflicts,
    )


def _excluded_member(
    row: MemberRegisterRow,
    *,
    reason: str,
    membership_marks: frozenset[str],
) -> ExcludedMemberEvidence:
    return ExcludedMemberEvidence(
        mark=row.mark,
        status=row.status,
        reason=reason,
        sections=row.sections,
        missing_fields=row.missing_fields,
        a006_membership=(
            MEMBERSHIP_ASSERTED_BY_SOURCE if row.mark in membership_marks
            else MEMBERSHIP_NOT_ASSERTED),
        evidence_basis=BASIS_UNRESOLVED,
        citations=_observation_citations(row),
    )


def _relationship_basis(observation: MemberLocationObservation) -> str:
    if observation.status == STATUS_NOT_ESTABLISHED:
        return BASIS_NOT_ESTABLISHED
    if observation.directness == DIRECTNESS_AMBIGUOUS or observation.status in (
            STATUS_AMBIGUOUS, STATUS_CONFLICTED):
        return BASIS_INFERENCE
    if observation.directness in (DIRECTNESS_DIRECT, DIRECTNESS_DRAWING_ESTABLISHED) \
            and observation.status == STATUS_OBSERVED:
        return BASIS_FACT
    return BASIS_UNRESOLVED


def _relationship_applicability(
    observation: MemberLocationObservation,
    membership_marks: frozenset[str],
) -> str:
    if observation.mark in membership_marks or (
            observation.related_mark is not None
            and observation.related_mark in membership_marks):
        return "ASSERTED_BY_MEMBER"
    return "NOT_ASSERTED"


def _relationship_evidence(
    observation: MemberLocationObservation,
    *,
    registry: SourceRegistry,
    membership_marks: frozenset[str],
) -> RelationshipEvidence:
    registered = registry.by_id(observation.source.source_id)
    role = registered.role if registered is not None else "UNREGISTERED"
    return RelationshipEvidence(
        evidence_id=observation.evidence_id,
        mark=observation.mark,
        related_mark=observation.related_mark,
        kind=observation.kind,
        relationship=observation.relationship,
        directness=observation.directness,
        status=observation.status,
        evidence_text=observation.evidence_text,
        citation=_citation(
            source_id=observation.source.source_id,
            file_name=observation.source.file_name,
            role=role,
            document_id=None,
            drawing_id=None,
            drawing_number=observation.source.drawing_number,
            revision=observation.source.revision,
            page_number=observation.source.page_number,
        ),
        a006_applicability=_relationship_applicability(
            observation, membership_marks),
        basis=_relationship_basis(observation),
    )


def _connection_applicability(
    connects_members: Sequence[str],
    cited_by_marks: Sequence[str],
    membership_marks: frozenset[str],
) -> tuple[str, str, str]:
    named = set(connects_members) | set(cited_by_marks)
    if named & set(membership_marks):
        return (
            CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER,
            BASIS_FACT,
            "the connection names a member whose A006 membership is stated by an admitted "
            "design page.",
        )
    if named:
        return (
            CONNECTION_APPLICABILITY_MEMBER_NOT_A006,
            BASIS_INFERENCE,
            "the connection names a design member, but no admitted design page states that "
            "member belongs to A006; the connection is not associated with A006 by this "
            "evidence.",
        )
    return (
        CONNECTION_APPLICABILITY_NOT_ESTABLISHED,
        BASIS_NOT_ESTABLISHED,
        "the connection detail is printed on an admitted design page, but the page does not "
        "state which member or assembly it applies to. Being in the same drawing set is not "
        "evidence of A006 applicability.",
    )


def _admitted_documents(
    project_id: str,
    *,
    repository: Any,
    registry: SourceRegistry,
) -> list[tuple[RecordedDocument, str, str]]:
    """Every admitted design document, with its registered source id and role."""
    documents = recorded_documents_for_project(
        project_id, repository=repository, with_document_identity=True)
    admitted: list[tuple[RecordedDocument, str, str]] = []
    for document in documents:
        observed = ObservedSource(
            content_sha256=document.content_sha256,
            page_count=document.page_count,
            document_id=document.document_id,
            byte_size=document.byte_size,
        )
        classification = classify_source(
            observed, registry=registry, purpose=PURPOSE_DESIGN_GENERATION)
        if not classification.generation_permitted or classification.source is None:
            continue
        if not document.lineage_consistent:
            continue
        admitted.append((
            document, classification.source.source_id, classification.source.role))
    return admitted


def _connection_evidence(
    *,
    admitted: Sequence[tuple[RecordedDocument, str, str]],
    candidate_rows: Sequence[DesignMemberScheduleCandidate],
    membership_marks: frozenset[str],
    registry: SourceRegistry,
) -> tuple[ConnectionEvidence, ...]:
    references_by_mark = {
        row.mark: {
            reference for reference in (
                row.detail_reference,
                *row.connection_references,
            )
            if isinstance(reference, str) and reference.strip()
        }
        for row in candidate_rows
    }
    evidence: list[ConnectionEvidence] = []
    for document, source_id, role in admitted:
        registered = registry.by_id(source_id)
        file_name = (
            registered.file_name if registered is not None
            else source_id)
        for page in document.pages:
            if not isinstance(page, Mapping):
                continue
            page_number = page.get("page_number")
            if isinstance(page_number, bool) or not isinstance(page_number, int):
                continue
            drawing_number = _text(page.get("drawing_number"))
            revision = _text(page.get("revision"))
            for raw in page.get("raw_connections") or ():
                if not isinstance(raw, Mapping):
                    continue
                detail_reference = _text(raw.get("detail_reference"))
                connects_members = tuple(
                    item for item in (raw.get("connects_members") or ())
                    if isinstance(item, str) and item.strip())
                cited_by_marks = tuple(sorted(
                    mark for mark, references in references_by_mark.items()
                    if detail_reference is not None and detail_reference in references
                ))
                applicability, basis, statement = _connection_applicability(
                    connects_members, cited_by_marks, membership_marks)
                evidence.append(ConnectionEvidence(
                    detail_reference=detail_reference,
                    connection_type=_text(raw.get("connection_type")),
                    connects_members=connects_members,
                    cited_by_marks=cited_by_marks,
                    bolts=tuple(dict(item) for item in (raw.get("bolts") or ())
                                if isinstance(item, Mapping)),
                    plates=tuple(dict(item) for item in (raw.get("plates") or ())
                                 if isinstance(item, Mapping)),
                    welds=tuple(dict(item) for item in (raw.get("welds") or ())
                                if isinstance(item, Mapping)),
                    material=raw.get("material"),
                    confidence=raw.get("confidence"),
                    citation=_citation(
                        source_id=source_id,
                        file_name=file_name,
                        role=role,
                        document_id=document.document_id,
                        drawing_id=document.drawing_id,
                        drawing_number=drawing_number,
                        revision=revision,
                        page_number=page_number,
                    ),
                    a006_applicability=applicability,
                    basis=basis,
                    statement=statement,
                ))
    return tuple(evidence)


def reconstruct_a006_assembly_for_project(
    project_id: str,
    *,
    assembly_reference: str = "A006",
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: DesignSourceGeneration | None = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
) -> A006AssemblyReconstruction:
    """Reconstruct A006 from admitted design evidence, or state that it is not established.

    The source-role gate runs first. Every member row is listed with its citations; a mark
    enters `assembly_members` only when an admitted design page explicitly states the
    requested assembly. Connections are listed with their A006 applicability decided
    separately from their existence. The frozen generation is never mutated.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    if not (isinstance(assembly_reference, str) and assembly_reference.strip()):
        raise ValueError("assembly_reference must be a non-empty str.")
    assembly = assembly_reference.strip()
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    assert_registry_does_not_reclassify_known_sources(reg)

    register = design_member_register_for_project(
        project_id, repository=repository, registry=reg, generation=generation)
    candidates = design_member_schedule_candidates(
        register,
        assembly_reference=assembly,
        enrichment=enrichment,
        location_evidence=location_evidence,
    )

    membership_marks = frozenset(
        row.mark for row in register.rows
        if any(_same_assembly(value, assembly) for value in row.assembly_references)
    )
    membership_status = (
        MEMBERSHIP_ASSERTED_BY_SOURCE if membership_marks else MEMBERSHIP_NOT_ASSERTED)
    if membership_marks:
        sources = sorted({
            citation.source_id
            for row in register.rows if row.mark in membership_marks
            for citation in _observation_citations(row)
        })
        membership_basis = (
            f"{len(membership_marks)} design mark(s) are explicitly stated as "
            f"{assembly} on an admitted design page; sources: {sources}."
        )
    else:
        membership_basis = (
            f"no admitted design page states {assembly} as the assembly for any member. "
            "Membership is therefore NOT_ASSERTED; no mark, detail, sheet or schedule is "
            "promoted into an A006 member."
        )

    candidate_by_mark = {row.mark: row for row in candidates.rows}
    excluded_by_mark = {row.mark: row for row in candidates.excluded_rows}

    member_evidence = tuple(
        _member_evidence(row, membership_marks) for row in candidates.rows)
    excluded_members = tuple(
        _excluded_member(
            row,
            reason=(
                excluded_by_mark[row.mark].reason
                if row.mark in excluded_by_mark
                else "the register row was not admitted to the candidate projection"
            ),
            membership_marks=membership_marks,
        )
        for row in register.rows
        if row.mark not in candidate_by_mark
    )

    location_observations = tuple(
        _relationship_evidence(
            observation, registry=reg, membership_marks=membership_marks)
        for observation in (
            location_evidence.observations
            if location_evidence is not None else ()
        )
    )
    relationships = tuple(
        item for item in location_observations
        if item.kind == KIND_MEMBER_TO_MEMBER
    )

    admitted = _admitted_documents(
        project_id, repository=repository, registry=reg)
    connections = _connection_evidence(
        admitted=admitted,
        candidate_rows=candidates.rows,
        membership_marks=membership_marks,
        registry=reg,
    )

    if membership_marks:
        state = (
            RECONSTRUCTION_STATE_ASSEMBLY_ESTABLISHED
            if any(mark in candidate_by_mark for mark in membership_marks)
            else RECONSTRUCTION_STATE_EVIDENCE_ONLY
        )
    else:
        state = RECONSTRUCTION_STATE_EMPTY

    assembly_members = tuple(sorted(
        mark for mark in membership_marks if mark in candidate_by_mark))

    unresolved: list[UnresolvedItem] = []
    if not membership_marks:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_MEMBERSHIP_NOT_ASSERTED,
            f"no admitted design page states {assembly} for any member. The current "
            "design-only EMPTY state is preserved; shop-drawing or fabricator naming is "
            "never substituted for a design statement.",
        ))
    conflicted_marks = tuple(sorted(
        item.mark for item in excluded_members if item.status == REGISTER_CONFLICTED))
    if conflicted_marks:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_MEMBER_EVIDENCE_CONFLICTED,
            f"{len(conflicted_marks)} design mark(s) have conflicting section evidence. "
            "No value is chosen for them.",
            marks=conflicted_marks,
        ))
    if excluded_members:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_MEMBER_EVIDENCE_NOT_AGREED,
            f"{len(excluded_members)} design mark(s) are not eligible for an agreed "
            "reading (conflict, missing section, single source or incomplete evidence). "
            "No value is chosen for them.",
            marks=tuple(sorted(item.mark for item in excluded_members)),
        ))
    incomplete_citations = tuple(sorted({
        citation.citation
        for item in member_evidence for citation in item.citations
        if not citation.complete
    }))
    if incomplete_citations:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_MEMBER_CITATION_INCOMPLETE,
            f"{len(incomplete_citations)} member citation(s) lack a stated drawing number "
            "or revision; the member evidence is retained but its page identity is "
            "incomplete.",
            sources=incomplete_citations,
        ))
    unsupported_relationships = tuple(
        item.evidence_id for item in relationships
        if item.basis in (BASIS_INFERENCE, BASIS_NOT_ESTABLISHED, BASIS_UNRESOLVED))
    if unsupported_relationships:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_MEMBER_RELATIONSHIP_UNSUPPORTED,
            f"{len(unsupported_relationships)} member relationship(s) are AMBIGUOUS, "
            "CONFLICTED or NOT_ESTABLISHED on the cited sheet; none is promoted to a "
            "member membership or a connection.",
            sources=unsupported_relationships,
        ))
    if member_evidence and all(item.length_mm is None for item in member_evidence):
        unresolved.append(UnresolvedItem(
            UNRESOLVED_LENGTHS_NOT_STATED,
            "no admitted design member observation states a member length; length is not "
            "inferred from scale, grid spans or shop drawings.",
        ))
    if member_evidence and all(item.quantity is None for item in member_evidence):
        unresolved.append(UnresolvedItem(
            UNRESOLVED_QUANTITIES_NOT_STATED,
            "no admitted design member observation states a member quantity; quantity is "
            "not inferred from repeated labels or shop drawings.",
        ))
    if member_evidence and all(item.grid_reference is None for item in member_evidence):
        unresolved.append(UnresolvedItem(
            UNRESOLVED_GRID_LOCATIONS_NOT_STATED,
            "no admitted design page states an explicit member-to-grid reference; "
            "location is not inferred from proximity or drawing scale.",
        ))
    unassociated = tuple(
        item for item in connections
        if item.a006_applicability != CONNECTION_APPLICABILITY_ASSERTED_BY_MEMBER)
    if connections and unassociated:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_CONNECTIONS_NOT_ASSOCIATED,
            f"{len(unassociated)} printed connection record(s) cannot be associated with "
            f"{assembly} from design evidence. A detail is not applied merely because it "
            "appears in the same drawing set.",
            sources=tuple(sorted({
                item.citation.citation for item in unassociated})),
        ))
    unresolved.append(UnresolvedItem(
        UNRESOLVED_CONNECTION_GEOMETRY_NOT_DERIVED,
        "no connection geometry (plate sizes, bolt groups, weld geometry) is derived by "
        "this reconstruction.",
    ))
    unresolved.append(UnresolvedItem(
        UNRESOLVED_POSITIONS_NOT_DERIVED,
        "no member position, level or attachment location is derived by this "
        "reconstruction.",
    ))
    revisions = _unique([
        citation.revision
        for item in member_evidence for citation in item.citations
    ])
    if len(revisions) > 1:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_REVISION_APPLICABILITY_UNRESOLVED,
            f"the admitted design pages state more than one revision {list(revisions)}; "
            "which revision governs A006 is not resolved here.",
        ))
    if generation is not None and not generation.schedule.rows:
        unresolved.append(UnresolvedItem(
            UNRESOLVED_FROZEN_SCHEDULE_EMPTY,
            "the frozen design-source generation remains EMPTY. This reconstruction does "
            "not populate it or promote member evidence into the assembly schedule.",
        ))

    return A006AssemblyReconstruction(
        project_id=project_id,
        assembly_reference=assembly,
        membership_status=membership_status,
        membership_basis=membership_basis,
        state=state,
        member_evidence=member_evidence,
        assembly_members=assembly_members,
        excluded_members=excluded_members,
        location_observations=location_observations,
        relationships=relationships,
        connections=connections,
        unresolved=tuple(unresolved),
        admitted_source_ids=candidates.admitted_source_ids,
        excluded_sources=candidates.excluded_sources,
        generation_fingerprint=(
            generation_fingerprint(generation)
            if generation is not None else candidates.generation_fingerprint),
        frozen_schedule_populated=(
            bool(generation.schedule.rows) if generation is not None else None),
        notes=(
            "This is a design-evidence reconstruction, not a fabrication package. It "
            "performs no engineering or dimensional verification and claims no "
            "fabrication readiness.",
            "FACT means printed on the cited admitted design page. INFERENCE means the "
            "drawing suggests it but does not establish it. UNRESOLVED means the sources "
            "disagree or do not state it. NOT_ESTABLISHED means the design evidence does "
            "not support the proposition.",
            "Assembly membership is asserted only by an explicit design-page assembly "
            "reference; no shop-drawing mark, detail or schedule is used.",
        ),
    )
