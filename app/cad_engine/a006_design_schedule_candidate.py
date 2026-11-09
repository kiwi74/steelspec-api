"""A006 DESIGN MEMBER SCHEDULE CANDIDATES — A READ-ONLY PROJECTION.

WHAT THIS IS
============
A candidate schedule built ONLY from the design member register's AGREED rows. It turns the
register's mark-level inventory into one row per mark that already has a single agreed
section, while preserving every source observation that supports it.

It is NOT a schedule of the A006 assembly. In the current Sarsfield design evidence no
admitted page states A006, so this projection asserts no membership: every row's
`assembly_reference` is null unless every observation explicitly states the same reference,
and `a006_membership_status` is NOT_ASSERTED unless that explicit reference is the
requestable assembly.

WHAT IT REFUSES TO DO
=====================
  * it does not project a CONFLICTED row (two sections), an INCOMPLETE row (one observation
    states no section), a MISSING_SECTION row, or a SINGLE_SOURCE row (one page only): none
    of those is an agreed multi-page reading;
  * it does not choose a section, member type, assembly reference, length, quantity, grid
    reference or detail reference when the observations disagree; it returns null and
    records the field as conflicting;
  * it does not fill a missing length, quantity, position, connection, grade or weight;
  * it does not admit a fabrication/comparison source. The register's source-role gate runs
    before projection and this module re-checks every observation's role;
  * it does not mutate the frozen generation; it only records its fingerprint.

ELIGIBILITY
===========
`status == AGREED` and exactly one non-empty section. The eligible count is derived from the
register at runtime and is never a constant.

FIELD RULES
===========
For `member_type`, `length_mm`, `quantity`, `grid_reference`, `detail_reference` and
`assembly_reference`:

    one distinct non-null value   -> that value
    no non-null value             -> null, field listed in `missing_evidence`
    more than one distinct value  -> null, field listed in `conflicting_evidence`

`missing_evidence` and `conflicting_evidence` are disjoint; `unresolved_fields` is their
union. The section is the row's one agreed section. `assembly_reference` is not treated as
missing evidence: an unstated assembly is an explicit NOT_ASSERTED state, not a gap the
projection may fill.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from app.cad_engine.a006_design_generation import DesignSourceGeneration, ExcludedSource
from app.cad_engine.a006_design_member_register import (
    REGISTER_AGREED,
    REGISTER_CONFLICTED,
    REGISTER_INCOMPLETE,
    REGISTER_MISSING_SECTION,
    REGISTER_SINGLE_SOURCE,
    DesignMemberRegister,
    MemberObservation,
    MemberRegisterRow,
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_enrichment import (
    CLASSIFICATION_CONFLICTING,
    CLASSIFICATION_EVIDENCE_CONFLICT,
    DesignMemberScheduleEnrichment,
    EMPTY_ENRICHMENT,
)
from app.cad_engine.a006_member_location_evidence import (
    DIRECTNESS_AMBIGUOUS,
    DIRECTNESS_DIRECT,
    DIRECTNESS_DRAWING_ESTABLISHED,
    KIND_GRID_REFERENCE,
    KIND_MEMBER_TO_MEMBER,
    STATUS_AMBIGUOUS,
    STATUS_CONFLICTED,
    STATUS_OBSERVED,
    MemberLocationEvidence,
    EMPTY_LOCATION_EVIDENCE,
)
from app.cad_engine.a006_source_registry import DESIGN_SOURCE_ROLES, SourceRegistry

__all__ = [
    "CANDIDATE_SCHEMA",
    "CANDIDATE_STATUS",
    "A006_MEMBERSHIP_NOT_ASSERTED",
    "A006_MEMBERSHIP_ASSERTED_BY_SOURCE",
    "SOURCE_STATE_STATED",
    "SOURCE_STATE_UNSTATED",
    "SOURCE_STATE_CONFLICTING",
    "CandidateSource",
    "ExcludedRegisterRow",
    "DesignMemberScheduleCandidate",
    "DesignMemberScheduleCandidates",
    "design_member_schedule_candidates",
    "design_member_schedule_candidates_for_project",
]

CANDIDATE_SCHEMA = "steelspec-a006-design-member-schedule-candidates-1"
CANDIDATE_STATUS = "CANDIDATE"

A006_MEMBERSHIP_NOT_ASSERTED = "NOT_ASSERTED"
A006_MEMBERSHIP_ASSERTED_BY_SOURCE = "ASSERTED_BY_SOURCE"

SOURCE_STATE_STATED = "STATED"
SOURCE_STATE_UNSTATED = "UNSTATED"
SOURCE_STATE_CONFLICTING = "CONFLICTING"

#: The fields a candidate carries only when the observations agree. `section` is handled
#: separately because eligibility requires exactly one agreed section.
_OPTIONAL_FIELDS = (
    "member_type",
    "length_mm",
    "quantity",
    "grid_reference",
    "detail_reference",
)

_EXCLUSION_REASONS = {
    REGISTER_CONFLICTED: "section conflict; no section is chosen",
    REGISTER_INCOMPLETE: "one or more observations state no section",
    REGISTER_MISSING_SECTION: "no stated section",
    REGISTER_SINGLE_SOURCE: "single-page reading; not agreed across pages",
}


@dataclasses.dataclass(frozen=True)
class CandidateSource:
    """ONE reported observation supporting a candidate row, with its citation unchanged."""
    source_id: str
    file_name: str
    role: str
    document_id: str
    drawing_id: str
    drawing_number: str | None
    revision: str | None
    page_number: int
    citation: str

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
        }


@dataclasses.dataclass(frozen=True)
class ExcludedRegisterRow:
    """A register row deliberately NOT projected, with the register's own reason."""
    mark: str
    status: str
    reason: str
    sections: tuple[str, ...]
    missing_fields: tuple[str, ...]
    page_citations: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "status": self.status,
            "reason": self.reason,
            "sections": list(self.sections),
            "missing_fields": list(self.missing_fields),
            "page_citations": list(self.page_citations),
        }


@dataclasses.dataclass(frozen=True)
class DesignMemberScheduleCandidate:
    """ONE agreed register row, projected without choosing any unstated value."""
    mark: str
    member_type: str | None
    member_types: tuple[str, ...]
    section: str
    sources: tuple[CandidateSource, ...]
    assembly_reference: str | None
    assembly_references: tuple[str, ...]
    assembly_reference_state: str
    a006_membership_status: str
    a006_membership_basis: str
    length_mm: float | int | None
    quantity: int | None
    grid_reference: str | None
    detail_reference: str | None
    stated_dimensions: tuple[Any, ...]
    connection_references: tuple[str, ...]
    field_observations: tuple[dict[str, Any], ...]
    evidence_conflicts: tuple[str, ...]
    enrichment_applied: bool
    location_evidence: tuple[dict[str, Any], ...]
    member_relationships: tuple[dict[str, Any], ...]
    level_contexts: tuple[str, ...]
    grid_reference_state: str
    location_ambiguous: bool
    connectivity_ambiguous: bool
    location_evidence_applied: bool
    missing_evidence: tuple[str, ...]
    conflicting_evidence: tuple[str, ...]
    unresolved_fields: tuple[str, ...]
    register_status: str
    candidate_status: str

    @property
    def citations(self) -> tuple[str, ...]:
        """Every supporting citation, in the row's deterministic source order."""
        return tuple(source.citation for source in self.sources)

    @property
    def drawing_numbers(self) -> tuple[str | None, ...]:
        return tuple(source.drawing_number for source in self.sources)

    @property
    def revisions(self) -> tuple[str | None, ...]:
        return tuple(source.revision for source in self.sources)

    @property
    def page_numbers(self) -> tuple[int, ...]:
        return tuple(source.page_number for source in self.sources)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "member_type": self.member_type,
            "member_types": list(self.member_types),
            "section": self.section,
            "sources": [source.as_mapping() for source in self.sources],
            "source_ids": sorted({source.source_id for source in self.sources}),
            "drawing_numbers": list(self.drawing_numbers),
            "revisions": list(self.revisions),
            "page_numbers": list(self.page_numbers),
            "citations": list(self.citations),
            "assembly_reference": self.assembly_reference,
            "assembly_references": list(self.assembly_references),
            "assembly_reference_state": self.assembly_reference_state,
            "a006_membership_status": self.a006_membership_status,
            "a006_membership_basis": self.a006_membership_basis,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "grid_reference": self.grid_reference,
            "detail_reference": self.detail_reference,
            "stated_dimensions": list(self.stated_dimensions),
            "connection_references": list(self.connection_references),
            "field_observations": [dict(item) for item in self.field_observations],
            "evidence_conflicts": list(self.evidence_conflicts),
            "enrichment_applied": self.enrichment_applied,
            "location_evidence": [dict(item) for item in self.location_evidence],
            "member_relationships": [dict(item)
                                     for item in self.member_relationships],
            "level_contexts": list(self.level_contexts),
            "grid_reference_state": self.grid_reference_state,
            "location_ambiguous": self.location_ambiguous,
            "connectivity_ambiguous": self.connectivity_ambiguous,
            "location_evidence_applied": self.location_evidence_applied,
            "missing_evidence": list(self.missing_evidence),
            "conflicting_evidence": list(self.conflicting_evidence),
            "unresolved_fields": list(self.unresolved_fields),
            "register_status": self.register_status,
            "candidate_status": self.candidate_status,
        }


@dataclasses.dataclass(frozen=True)
class DesignMemberScheduleCandidates:
    """The read-only candidate projection for ONE requested assembly."""
    project_id: str
    requested_assembly: str
    rows: tuple[DesignMemberScheduleCandidate, ...]
    excluded_rows: tuple[ExcludedRegisterRow, ...]
    admitted_source_ids: tuple[str, ...]
    excluded_sources: tuple[ExcludedSource, ...]
    register_status_counts: tuple[tuple[str, int], ...]
    register_row_count: int
    generation_fingerprint: str | None
    enrichment: DesignMemberScheduleEnrichment
    location_evidence: MemberLocationEvidence
    notes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": CANDIDATE_SCHEMA,
            "project_id": self.project_id,
            "requested_assembly": self.requested_assembly,
            "candidate_status": CANDIDATE_STATUS,
            "design_generation_impact": "NONE",
            "independent_verification": False,
            "fabrication_ready": False,
            "eligible_row_count": len(self.rows),
            "excluded_row_count": len(self.excluded_rows),
            "register_row_count": self.register_row_count,
            "register_status_counts": dict(self.register_status_counts),
            "admitted_source_ids": list(self.admitted_source_ids),
            "excluded_sources": [source.as_mapping()
                                 for source in self.excluded_sources],
            "generation_fingerprint": self.generation_fingerprint,
            "enrichment": self.enrichment.as_mapping(),
            "location_evidence": self.location_evidence.as_mapping(),
            "rows": [row.as_mapping() for row in self.rows],
            "excluded_rows": [row.as_mapping() for row in self.excluded_rows],
            "notes": list(self.notes),
        }


def _distinct(values: Sequence[Any]) -> tuple[Any, ...]:
    """The distinct non-null values, in first-seen order."""
    seen: list[Any] = []
    for value in values:
        if value is None:
            continue
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _source(observation: MemberObservation) -> CandidateSource:
    if observation.role not in DESIGN_SOURCE_ROLES:
        raise ValueError(
            f"candidate projection refused observation {observation.mark!r} from role "
            f"{observation.role!r}; only design-source roles may enter a design-derived "
            "projection.")
    return CandidateSource(
        source_id=observation.source_id,
        file_name=observation.file_name,
        role=observation.role,
        document_id=observation.document_id,
        drawing_id=observation.drawing_id,
        drawing_number=observation.drawing_number,
        revision=observation.revision,
        page_number=observation.page_number,
        citation=observation.citation,
    )


def _field_observations(
    row: MemberRegisterRow,
    field: str,
    enrichment: DesignMemberScheduleEnrichment,
) -> list[dict[str, Any]]:
    """Every capture and enrichment observation for one field, with supersedes applied."""
    rules = {
        (rule.drawing_number, rule.page_number, str(rule.previous_value)): rule
        for rule in enrichment.supersedes_for(row.mark, field)
    }
    items: list[dict[str, Any]] = []
    for observation in row.observations:
        value = getattr(observation, field, None)
        if value is None:
            continue
        rule = rules.get(
            (observation.drawing_number, observation.page_number, str(value)))
        items.append({
            "field": field,
            "value": value,
            "active": rule is None,
            "classification": "CAPTURE_READING",
            "source_id": observation.source_id,
            "drawing_number": observation.drawing_number,
            "revision": observation.revision,
            "page_number": observation.page_number,
            "citation": observation.citation,
            "evidence_text": "Captured reading.",
            "reference_kind": None,
            "note": (f"Superseded by {rule.corrected_value}: {rule.reason}"
                     if rule is not None else None),
        })
    for enriched in enrichment.observations_for(row.mark, field):
        items.append({
            "field": field,
            "value": enriched.value,
            "active": True,
            "classification": enriched.classification,
            "source_id": enriched.source.source_id,
            "drawing_number": enriched.source.drawing_number,
            "revision": enriched.source.revision,
            "page_number": enriched.source.page_number,
            "citation": enriched.source.citation,
            "evidence_text": enriched.evidence_text,
            "reference_kind": enriched.reference_kind,
            "note": enriched.note,
        })
    conflict = enrichment.conflict_for(row.mark, field)
    if conflict is not None and conflict.classification == CLASSIFICATION_CONFLICTING:
        items.append({
            "field": field,
            "value": None,
            "active": True,
            "classification": "CONFLICTING",
            "source_id": None,
            "drawing_number": None,
            "revision": None,
            "page_number": None,
            "citation": None,
            "evidence_text": conflict.statement,
            "reference_kind": None,
            "note": "Sources disagree; no value is chosen.",
        })
    items.sort(key=lambda item: (
        item["field"], item["citation"] or "", str(item["value"]),
        item["classification"]))
    return items


def _resolve_field(items: Sequence[dict[str, Any]]) -> tuple[Any, str]:
    active = [item for item in items if item["active"]]
    if any(item["classification"] == "CONFLICTING" for item in active):
        return None, SOURCE_STATE_CONFLICTING
    values = _distinct([item["value"] for item in active])
    if len(values) == 1:
        return values[0], SOURCE_STATE_STATED
    if not values:
        return None, SOURCE_STATE_UNSTATED
    return None, SOURCE_STATE_CONFLICTING


def _excluded(row: MemberRegisterRow) -> ExcludedRegisterRow:
    reason = _EXCLUSION_REASONS.get(
        row.status, f"register status {row.status!r} is not AGREED")
    if row.status == REGISTER_AGREED and not (
            len(row.sections) == 1 and row.sections[0]):
        reason = "AGREED row does not carry exactly one non-empty section"
    return ExcludedRegisterRow(
        mark=row.mark,
        status=row.status,
        reason=reason,
        sections=row.sections,
        missing_fields=row.missing_fields,
        page_citations=row.page_citations,
    )


def _candidate(
    row: MemberRegisterRow,
    requested_assembly: str,
    enrichment: DesignMemberScheduleEnrichment,
    location_evidence: MemberLocationEvidence,
) -> DesignMemberScheduleCandidate:
    if not (len(row.sections) == 1 and row.sections[0]):
        raise ValueError(f"{row.mark!r} is not an agreed-section row.")
    observations = row.observations
    sources = tuple(sorted(
        (_source(observation) for observation in observations),
        key=lambda source: (
            source.source_id, source.document_id, source.page_number,
            source.drawing_number or "", source.revision or "")))

    values: dict[str, Any] = {}
    states: dict[str, str] = {}
    field_items: list[dict[str, Any]] = []
    for name in _OPTIONAL_FIELDS:
        items = _field_observations(row, name, enrichment)
        field_items.extend(items)
        values[name], states[name] = _resolve_field(items)

    assembly_items = _field_observations(row, "assembly_reference", enrichment)
    field_items.extend(assembly_items)
    assembly_reference, assembly_state = _resolve_field(assembly_items)
    if assembly_state == SOURCE_STATE_STATED:
        if assembly_reference == requested_assembly:
            membership_status = A006_MEMBERSHIP_ASSERTED_BY_SOURCE
            membership_basis = "SOURCE_STATEMENT"
        else:
            membership_status = A006_MEMBERSHIP_NOT_ASSERTED
            membership_basis = "SOURCE_STATES_OTHER_ASSEMBLY"
    elif assembly_state == SOURCE_STATE_CONFLICTING:
        membership_status = A006_MEMBERSHIP_NOT_ASSERTED
        membership_basis = "CONFLICTING_SOURCE_STATEMENT"
    else:
        membership_status = A006_MEMBERSHIP_NOT_ASSERTED
        membership_basis = "NOT_STATED"

    dimension_items = _field_observations(row, "stated_dimensions", enrichment)
    field_items.extend(dimension_items)
    stated_dimensions = _distinct([
        item["value"] for item in dimension_items
        if item["active"] and item["value"] is not None])

    connection_references = _distinct([
        item["value"] for item in field_items
        if item["field"] == "detail_reference" and item["active"]
        and item["reference_kind"] == "CONNECTION_DETAIL"
        and item["value"] is not None])

    evidence_conflicts = tuple(
        conflict.statement for conflict in enrichment.conflicts
        if conflict.mark == row.mark
        and conflict.classification == CLASSIFICATION_EVIDENCE_CONFLICT)

    missing = tuple(sorted(
        name for name in _OPTIONAL_FIELDS if states[name] == SOURCE_STATE_UNSTATED))
    conflicting = tuple(sorted(
        [name for name in _OPTIONAL_FIELDS if states[name] == SOURCE_STATE_CONFLICTING]
        + (["assembly_reference"] if assembly_state == SOURCE_STATE_CONFLICTING else [])))
    unresolved = tuple(sorted(set(missing) | set(conflicting)))

    enrichment_applied = bool(
        enrichment.observations_for(row.mark, "detail_reference")
        or enrichment.observations_for(row.mark, "stated_dimensions")
        or enrichment.supersedes_for(row.mark, "detail_reference")
        or enrichment.conflict_for(row.mark, "detail_reference")
        or enrichment.conflict_for(row.mark, "section"))

    # The location/connectivity overlay is separate from the field enrichment. It cannot
    # change a section, a dimension or a quantity; it can only expose labels, levels,
    # detail callouts, member relationships and an explicitly stated grid reference.
    location_items = location_evidence.for_mark(row.mark)
    location_mappings = tuple(item.as_mapping() for item in location_items)
    member_relationships = tuple(
        item.as_mapping() for item in location_items
        if item.kind == KIND_MEMBER_TO_MEMBER)
    level_contexts = tuple(sorted({
        item.level_context for item in location_items if item.level_context}))
    grid_items = [item for item in location_items if item.kind == KIND_GRID_REFERENCE]
    grid_reference = values["grid_reference"]
    grid_state = "UNSTATED"
    location_ambiguous = False
    missing_set = set(missing)
    conflicting_set = set(conflicting)
    if grid_items:
        usable = [
            item for item in grid_items
            if item.status == STATUS_OBSERVED
            and item.directness in (DIRECTNESS_DIRECT, DIRECTNESS_DRAWING_ESTABLISHED)
            and item.grid_reference
        ]
        if len(grid_items) != len(usable) or len(
                {item.grid_reference for item in usable}) > 1:
            grid_state = "AMBIGUOUS"
            location_ambiguous = True
            missing_set.add("grid_reference")
        elif usable:
            stated = usable[0].grid_reference
            if grid_reference is None:
                grid_reference = stated
                grid_state = "STATED"
                missing_set.discard("grid_reference")
            elif grid_reference == stated:
                grid_state = "STATED"
                missing_set.discard("grid_reference")
            else:
                grid_reference = None
                grid_state = "CONFLICTING"
                location_ambiguous = True
                conflicting_set.add("grid_reference")
        else:
            grid_state = "AMBIGUOUS"
            location_ambiguous = True
            missing_set.add("grid_reference")
    connectivity_ambiguous = any(
        item.status in (STATUS_AMBIGUOUS, STATUS_CONFLICTED)
        for item in location_items if item.kind == KIND_MEMBER_TO_MEMBER)
    missing = tuple(sorted(missing_set))
    conflicting = tuple(sorted(conflicting_set))
    unresolved = tuple(sorted(set(missing) | set(conflicting)))

    return DesignMemberScheduleCandidate(
        mark=row.mark,
        member_type=values["member_type"],
        member_types=row.member_types,
        section=row.sections[0],
        sources=sources,
        assembly_reference=assembly_reference,
        assembly_references=row.assembly_references,
        assembly_reference_state=assembly_state,
        a006_membership_status=membership_status,
        a006_membership_basis=membership_basis,
        length_mm=values["length_mm"],
        quantity=values["quantity"],
        grid_reference=values["grid_reference"],
        detail_reference=values["detail_reference"],
        stated_dimensions=tuple(stated_dimensions),
        connection_references=tuple(connection_references),
        field_observations=tuple(field_items),
        evidence_conflicts=evidence_conflicts,
        enrichment_applied=enrichment_applied,
        location_evidence=location_mappings,
        member_relationships=member_relationships,
        level_contexts=level_contexts,
        grid_reference_state=grid_state,
        location_ambiguous=location_ambiguous,
        connectivity_ambiguous=connectivity_ambiguous,
        location_evidence_applied=bool(location_items),
        missing_evidence=missing,
        conflicting_evidence=conflicting,
        unresolved_fields=unresolved,
        register_status=row.status,
        candidate_status=CANDIDATE_STATUS,
    )


def design_member_schedule_candidates(
    register: DesignMemberRegister,
    *,
    assembly_reference: str = "A006",
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
) -> DesignMemberScheduleCandidates:
    """Project the register's AGREED rows, or refuse anything that is not one."""
    if not isinstance(register, DesignMemberRegister):
        raise TypeError("register must be a DesignMemberRegister.")
    if not (isinstance(assembly_reference, str) and assembly_reference.strip()):
        raise ValueError("assembly_reference must be a non-empty str.")
    if enrichment is not None and not isinstance(
            enrichment, DesignMemberScheduleEnrichment):
        raise TypeError(
            "enrichment must be a DesignMemberScheduleEnrichment or None.")
    if location_evidence is not None and not isinstance(
            location_evidence, MemberLocationEvidence):
        raise TypeError(
            "location_evidence must be a MemberLocationEvidence or None.")
    applied = enrichment if enrichment is not None else EMPTY_ENRICHMENT
    located = (location_evidence if location_evidence is not None
               else EMPTY_LOCATION_EVIDENCE)
    requested = assembly_reference.strip()
    admitted = set(register.admitted_source_ids)

    candidates: list[DesignMemberScheduleCandidate] = []
    excluded: list[ExcludedRegisterRow] = []
    for row in register.rows:
        if row.status != REGISTER_AGREED or not (
                len(row.sections) == 1 and row.sections[0]):
            excluded.append(_excluded(row))
            continue
        if not set(row.source_ids) <= admitted:
            raise ValueError(
                f"candidate projection refused {row.mark!r}: source(s) "
                f"{sorted(set(row.source_ids) - admitted)} are not admitted design sources.")
        candidates.append(_candidate(row, requested, applied, located))

    candidates.sort(key=lambda candidate: candidate.mark)
    excluded.sort(key=lambda row: row.mark)

    return DesignMemberScheduleCandidates(
        project_id=register.project_id,
        requested_assembly=requested,
        rows=tuple(candidates),
        excluded_rows=tuple(excluded),
        admitted_source_ids=register.admitted_source_ids,
        excluded_sources=register.excluded_sources,
        register_status_counts=register.status_counts,
        register_row_count=len(register.rows),
        generation_fingerprint=register.generation_fingerprint,
        enrichment=applied,
        location_evidence=located,
        notes=(
            "Candidate projection only. It is not a fabrication schedule, an "
            "engineering-approved deliverable, or an A006 membership claim.",
            "Only register rows with status AGREED and exactly one agreed section are "
            "projected. CONFLICTED, INCOMPLETE, MISSING_SECTION and SINGLE_SOURCE rows are "
            "listed as excluded and are never forced into the candidate schedule.",
            "No length, quantity, grid/position, connection, grade or weight is filled in. "
            "A field is null when the observations state no value or disagree.",
            "A read-only enrichment overlay may add a source-verified value. Every enriched "
            "value carries its drawing/page citation, a superseded capture remains visible, "
            "and a conflicted field stays null.",
            "A separate read-only location/connectivity overlay exposes member labels, "
            "levels, detail callouts and member relationships. It never assigns a grid "
            "reference from proximity; an ambiguous grid stays null and is flagged.",
            "assembly_reference is null unless every observation explicitly states the same "
            "reference. A006 membership is NOT_ASSERTED unless the design source explicitly "
            "states A006; it is never inferred from a section, detail, proximity or "
            "fabrication mark.",
            "Fabrication/comparison sources are excluded by the register's source-role gate "
            "before projection; the excluded_sources block records them.",
        ),
    )


def design_member_schedule_candidates_for_project(
    project_id: str,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: DesignSourceGeneration | None = None,
    assembly_reference: str = "A006",
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
) -> DesignMemberScheduleCandidates:
    """Build the register through its existing gate, then project its AGREED rows."""
    register = design_member_register_for_project(
        project_id, repository=repository, registry=registry, generation=generation)
    return design_member_schedule_candidates(
        register, assembly_reference=assembly_reference, enrichment=enrichment,
        location_evidence=location_evidence)
