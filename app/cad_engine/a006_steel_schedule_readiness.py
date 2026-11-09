"""A006 STEEL MEMBER SCHEDULE READINESS — A READ-ONLY, STEEL-FOCUSED PROJECTION.

WHAT THIS IS
============
The strongest evidence-backed steel member schedule the admitted design sources currently
support, projected from the existing candidate schedule. It does not extract, infer A006
membership, invent dimensions or claim fabrication readiness.

ELIGIBILITY
===========
A candidate row enters only when ALL hold:

  1. it is already an `AGREED` candidate with one agreed section;
  2. its section text contains an explicit steel-section token (`PFC`, `UB`, `UC`, `SHS`,
     `RHS`, `RHJ`, `RHU`, or a plate/flat-bar token), unless the section is a composite
     counted-member-plus-plate designation. A plate token inside such a composite does not
     establish that the whole member is a steel member; the composite is left unresolved
     and excluded until reviewed;
  3. its member type is a single source-backed steel-compatible type (`beam`, `column`,
     `joist`) and is not itself a conflicted field.

A timber `SG8` section, a concrete footing/pad, a block wall, or an unclassified section is
NOT assumed to be steel. It is excluded with the reason recorded.

WHAT A ROW CARRIES
==================
The original mark, section family and every source citation are preserved. Detail
references, connection references, levels, location evidence and member relationships are
copied from the candidate/enrichment/location layers. Length, quantity, grade, grid
reference and connection geometry are explicitly null/unknown when the admitted design
documents do not state them. Conflicting/ambiguous evidence is retained, not resolved.

The projection is separate from frozen design generation: it records the generation
fingerprint and changes nothing.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_design_generation import DesignSourceGeneration
from app.cad_engine.a006_design_member_register import (
    REGISTER_AGREED,
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (
    DesignMemberScheduleCandidate,
    DesignMemberScheduleCandidates,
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
    STATUS_OBSERVED,
    MemberLocationEvidence,
)
from app.cad_engine.a006_source_registry import SourceRegistry

__all__ = [
    "READINESS_SCHEMA",
    "SECTION_STEEL",
    "SECTION_NON_STEEL",
    "SECTION_COMPOSITE",
    "SECTION_UNCLASSIFIED",
    "FAMILY_COMPOSITE_MEMBER_PLATE",
    "FIELD_SOURCE_CONFIRMED",
    "FIELD_UNRESOLVED",
    "FIELD_NOT_STATED",
    "STEEL_MEMBER_TYPES",
    "SteelSectionClassification",
    "classify_steel_section",
    "ExcludedSteelCandidate",
    "SteelScheduleReadinessRow",
    "SteelScheduleReadiness",
    "build_steel_schedule_readiness",
    "steel_schedule_readiness_for_project",
]

READINESS_SCHEMA = "steelspec-a006-steel-schedule-readiness-1"

SECTION_STEEL = "STEEL"
SECTION_NON_STEEL = "NON_STEEL"
#: A section that joins a counted member designation to a plate/flat-bar, e.g.
#: `2/190x45 + 180x6 PL`. The plate is real evidence, but it does not make the WHOLE
#: member a steel section. The classification is deliberately unresolved: the readiness
#: projection excludes it until a reviewer decides the member's schedule category.
SECTION_COMPOSITE = "COMPOSITE"
SECTION_UNCLASSIFIED = "UNCLASSIFIED"

FAMILY_COMPOSITE_MEMBER_PLATE = "COMPOSITE_MEMBER_PLATE"

FIELD_SOURCE_CONFIRMED = "SOURCE_CONFIRMED"
FIELD_UNRESOLVED = "UNRESOLVED_OR_CONFLICTED"
FIELD_NOT_STATED = "NOT_STATED"

STEEL_MEMBER_TYPES = frozenset({"beam", "column", "joist"})

#: Steel section families, matched on the section text the schedule prints. The patterns
#: intentionally require a numeric designation so a bare word cannot classify a section.
_STEEL_PATTERNS = (
    ("PFC", re.compile(r"\b\d{2,4}\s*PFC\b", re.IGNORECASE)),
    ("UB", re.compile(r"\b\d{2,4}\s*UB\s*\d+\b", re.IGNORECASE)),
    ("UC", re.compile(r"\b\d{2,4}\s*UC\s*\d+\b", re.IGNORECASE)),
    ("SHS", re.compile(
        r"\b\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\s*SHS\b",
        re.IGNORECASE)),
    ("RHS", re.compile(
        r"\b\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\s*RHS\b",
        re.IGNORECASE)),
    ("RHJ", re.compile(
        r"\b\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\s*RHJ\b",
        re.IGNORECASE)),
    ("RHU", re.compile(
        r"\b\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\s*RHU\b",
        re.IGNORECASE)),
    ("PLATE_OR_FLAT_BAR", re.compile(
        r"\b\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?\s*(?:PL|FL|FB)\b",
        re.IGNORECASE)),
)

#: Non-steel families. Checked FIRST, so a concrete description that contains a steel-like
#: number cannot be misread as steel.
_NON_STEEL_PATTERNS = (
    ("TIMBER", re.compile(r"\bSG\d+\b|\bTIMBER\b|\bWOOD\b", re.IGNORECASE)),
    ("CONCRETE", re.compile(
        r"\bCONC(?:RETE)?\b|\bFOOTING\b|\bPAD\b", re.IGNORECASE)),
    ("MASONRY", re.compile(
        r"\bBLOCK\s+(?:WALL|LINTEL)\b|\bMASONRY\b", re.IGNORECASE)),
)

#: Composite member-plus-plate designations. Checked BEFORE the steel patterns so a plate
#: token cannot classify the whole composite as steel. The pattern requires an explicit
#: counted member (`2/190x45`) joined by `+` to a plate/flat-bar (`180x6 PL`); a plain
#: plate such as `180x6 PL` remains a steel plate, and a timber section that names SG8
#: is already caught by the non-steel check above.
_COMPOSITE_PATTERNS = (
    (FAMILY_COMPOSITE_MEMBER_PLATE, re.compile(
        r"\b\d+/\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?\b\s*\+\s*"
        r"\d+(?:\.\d+)?\s*[xX]\s*\d+(?:\.\d+)?\s*(?:PL|FL|FB)\b",
        re.IGNORECASE)),
)


@dataclasses.dataclass(frozen=True)
class SteelSectionClassification:
    """The section family the printed designation supports, and the token that proves it."""
    section: str
    state: str
    family: str | None
    matched_token: str | None
    basis: str

    @property
    def is_steel(self) -> bool | None:
        if self.state == SECTION_STEEL:
            return True
        if self.state == SECTION_NON_STEEL:
            return False
        return None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "section": self.section,
            "state": self.state,
            "family": self.family,
            "matched_token": self.matched_token,
            "basis": self.basis,
        }


def classify_steel_section(section: Any) -> SteelSectionClassification:
    """Classify a printed section designation, without assuming unclassified text is steel."""
    text = section if isinstance(section, str) else ""
    stripped = text.strip()
    if not stripped:
        return SteelSectionClassification(
            section=text, state=SECTION_UNCLASSIFIED, family=None,
            matched_token=None, basis="no section text")
    for family, pattern in _NON_STEEL_PATTERNS:
        match = pattern.search(stripped)
        if match is not None:
            return SteelSectionClassification(
                section=stripped, state=SECTION_NON_STEEL, family=family,
                matched_token=match.group(0),
                basis=f"the section states {family.lower()} ({match.group(0)!r})")
    for family, pattern in _COMPOSITE_PATTERNS:
        match = pattern.search(stripped)
        if match is not None:
            return SteelSectionClassification(
                section=stripped, state=SECTION_COMPOSITE, family=family,
                matched_token=match.group(0),
                basis=(
                    "the section joins a counted member designation and a steel plate "
                    f"({match.group(0)!r}); the plate token does not establish that the "
                    "whole member is a steel section, so its schedule category is "
                    "unresolved"))
    for family, pattern in _STEEL_PATTERNS:
        match = pattern.search(stripped)
        if match is not None:
            return SteelSectionClassification(
                section=stripped, state=SECTION_STEEL, family=family,
                matched_token=match.group(0),
                basis=f"the section states a steel {family} designation "
                      f"({match.group(0)!r})")
    return SteelSectionClassification(
        section=stripped, state=SECTION_UNCLASSIFIED, family=None,
        matched_token=None,
        basis="no recognised steel or non-steel section family")


@dataclasses.dataclass(frozen=True)
class ExcludedSteelCandidate:
    mark: str
    member_type: str | None
    section: str
    section_state: str
    section_family: str | None
    reason: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "member_type": self.member_type,
            "section": self.section,
            "section_state": self.section_state,
            "section_family": self.section_family,
            "reason": self.reason,
        }


@dataclasses.dataclass(frozen=True)
class SteelScheduleReadinessRow:
    mark: str
    source_native_mark: str
    member_type: str
    section: str
    section_family: str
    section_basis: str
    sources: tuple[dict[str, Any], ...]
    supporting_sources: tuple[dict[str, Any], ...]
    source_ids: tuple[str, ...]
    citations: tuple[str, ...]
    detail_reference: str | None
    connection_references: tuple[str, ...]
    level_contexts: tuple[str, ...]
    location_evidence: tuple[dict[str, Any], ...]
    member_relationships: tuple[dict[str, Any], ...]
    grid_reference: str | None
    grid_reference_state: str
    location_ambiguous: bool
    connectivity_ambiguous: bool
    evidence_conflicts: tuple[str, ...]
    assembly_reference: None
    a006_membership_status: str
    length_mm: None
    quantity: None
    grade: None
    connection_geometry: None
    field_states: tuple[tuple[str, str], ...]
    source_confirmed_fields: tuple[str, ...]
    unresolved_fields: tuple[str, ...]
    not_stated_fields: tuple[str, ...]
    blocking_gaps: tuple[str, ...]
    readiness_state: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "source_native_mark": self.source_native_mark,
            "member_type": self.member_type,
            "section": self.section,
            "section_family": self.section_family,
            "section_basis": self.section_basis,
            "sources": [dict(source) for source in self.sources],
            "supporting_sources": [dict(source)
                                   for source in self.supporting_sources],
            "source_ids": list(self.source_ids),
            "citations": list(self.citations),
            "detail_reference": self.detail_reference,
            "connection_references": list(self.connection_references),
            "level_contexts": list(self.level_contexts),
            "location_evidence": [dict(item) for item in self.location_evidence],
            "member_relationships": [dict(item)
                                     for item in self.member_relationships],
            "grid_reference": self.grid_reference,
            "grid_reference_state": self.grid_reference_state,
            "location_ambiguous": self.location_ambiguous,
            "connectivity_ambiguous": self.connectivity_ambiguous,
            "evidence_conflicts": list(self.evidence_conflicts),
            "assembly_reference": self.assembly_reference,
            "a006_membership_status": self.a006_membership_status,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "grade": self.grade,
            "connection_geometry": self.connection_geometry,
            "field_states": dict(self.field_states),
            "source_confirmed_fields": list(self.source_confirmed_fields),
            "unresolved_fields": list(self.unresolved_fields),
            "not_stated_fields": list(self.not_stated_fields),
            "blocking_gaps": list(self.blocking_gaps),
            "readiness_state": self.readiness_state,
        }


@dataclasses.dataclass(frozen=True)
class SteelScheduleReadiness:
    """The steel candidate schedule and every candidate the evidence does not admit."""
    project_id: str
    rows: tuple[SteelScheduleReadinessRow, ...]
    excluded: tuple[ExcludedSteelCandidate, ...]
    candidate_row_count: int
    eligibility_rule: str
    generation_fingerprint: str | None
    notes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": READINESS_SCHEMA,
            "project_id": self.project_id,
            "assembly_reference": None,
            "a006_membership_status": "NOT_ASSERTED",
            "a006_schedule_populated": False,
            "design_generation_impact": "NONE",
            "independent_verification": False,
            "fabrication_ready": False,
            "engineering_approved": False,
            "eligibility_rule": self.eligibility_rule,
            "candidate_row_count": self.candidate_row_count,
            "steel_candidate_count": len(self.rows),
            "excluded_candidate_count": len(self.excluded),
            "generation_fingerprint": self.generation_fingerprint,
            "rows": [row.as_mapping() for row in self.rows],
            "excluded_candidates": [row.as_mapping() for row in self.excluded],
            "notes": list(self.notes),
        }


def _field_states(
    row: DesignMemberScheduleCandidate,
) -> tuple[dict[str, str], tuple[str, ...], tuple[str, ...]]:
    """Source-confirmed / unresolved / not-stated fields, without choosing a value."""
    states: dict[str, str] = {
        "section": FIELD_SOURCE_CONFIRMED,
        "member_type": FIELD_SOURCE_CONFIRMED,
    }
    if row.detail_reference is not None:
        states["detail_reference"] = FIELD_SOURCE_CONFIRMED
    else:
        states["detail_reference"] = FIELD_NOT_STATED
    if row.connection_references:
        states["connection_reference"] = FIELD_SOURCE_CONFIRMED
    else:
        states["connection_reference"] = FIELD_NOT_STATED

    direct_location = any(
        item["directness"] in (DIRECTNESS_DIRECT, DIRECTNESS_DRAWING_ESTABLISHED)
        for item in row.location_evidence)
    if direct_location:
        states["location"] = FIELD_SOURCE_CONFIRMED
    elif row.location_evidence:
        states["location"] = FIELD_UNRESOLVED
    else:
        states["location"] = FIELD_NOT_STATED

    if row.member_relationships:
        if all(item["status"] == STATUS_OBSERVED
               for item in row.member_relationships):
            states["member_relationships"] = FIELD_SOURCE_CONFIRMED
        else:
            states["member_relationships"] = FIELD_UNRESOLVED
    else:
        states["member_relationships"] = FIELD_NOT_STATED

    if row.grid_reference is not None and row.grid_reference_state == "STATED":
        states["grid_reference"] = FIELD_SOURCE_CONFIRMED
    elif row.grid_reference_state in ("AMBIGUOUS", "CONFLICTING"):
        states["grid_reference"] = FIELD_UNRESOLVED
    else:
        states["grid_reference"] = FIELD_NOT_STATED

    for field in ("length_mm", "quantity", "grade", "connection_geometry",
                  "assembly_reference"):
        states[field] = FIELD_NOT_STATED

    if row.evidence_conflicts:
        states["detail_evidence"] = FIELD_UNRESOLVED

    ordered = tuple(sorted(states.items()))
    confirmed = tuple(sorted(name for name, state in states.items()
                             if state == FIELD_SOURCE_CONFIRMED))
    unresolved = tuple(sorted(name for name, state in states.items()
                              if state == FIELD_UNRESOLVED))
    not_stated = tuple(sorted(name for name, state in states.items()
                              if state == FIELD_NOT_STATED))
    return dict(ordered), confirmed, unresolved


def _supporting_sources(
    candidate: DesignMemberScheduleCandidate,
) -> tuple[dict[str, Any], ...]:
    """Every enrichment/location citation that supports a projected field."""
    items: list[dict[str, Any]] = []
    for observation in candidate.field_observations:
        citation = observation.get("citation")
        if not citation:
            continue
        items.append({
            "source_id": observation.get("source_id"),
            "drawing_number": observation.get("drawing_number"),
            "revision": observation.get("revision"),
            "page_number": observation.get("page_number"),
            "citation": citation,
            "evidence_kind": observation.get("classification"),
        })
    for observation in candidate.location_evidence:
        source = observation.get("source") or {}
        citation = source.get("citation")
        if not citation:
            continue
        items.append({
            "source_id": source.get("source_id"),
            "drawing_number": source.get("drawing_number"),
            "revision": source.get("revision"),
            "page_number": source.get("page_number"),
            "citation": citation,
            "evidence_kind": observation.get("kind"),
        })
    seen: list[tuple[Any, ...]] = []
    distinct: list[dict[str, Any]] = []
    for item in items:
        key = (
            item["source_id"], item["drawing_number"], item["revision"],
            item["page_number"], item["citation"])
        if key not in seen:
            seen.append(key)
            distinct.append(item)
    return tuple(distinct)


def _row(candidate: DesignMemberScheduleCandidate,
         classification: SteelSectionClassification) -> SteelScheduleReadinessRow:
    states, confirmed, unresolved = _field_states(candidate)
    not_stated = tuple(sorted(name for name, state in states.items()
                              if state == FIELD_NOT_STATED))
    blocking = tuple(sorted(set(
        ["length_mm", "quantity", "grade", "grid_reference", "connection_geometry"]
        + list(unresolved))))
    supporting = _supporting_sources(candidate)
    citations: list[str] = []
    for citation in (
            tuple(candidate.citations)
            + tuple(item["citation"] for item in supporting)):
        if citation not in citations:
            citations.append(citation)
    source_ids = sorted(
        {source.source_id for source in candidate.sources}
        | {item["source_id"] for item in supporting if item["source_id"]})
    return SteelScheduleReadinessRow(
        mark=candidate.mark,
        source_native_mark=candidate.mark,
        member_type=candidate.member_type or "UNRESOLVED",
        section=candidate.section,
        section_family=classification.family or "UNCLASSIFIED",
        section_basis=classification.basis,
        sources=tuple(source.as_mapping() for source in candidate.sources),
        supporting_sources=supporting,
        source_ids=tuple(source_ids),
        citations=tuple(citations),
        detail_reference=candidate.detail_reference,
        connection_references=candidate.connection_references,
        level_contexts=candidate.level_contexts,
        location_evidence=candidate.location_evidence,
        member_relationships=candidate.member_relationships,
        grid_reference=candidate.grid_reference,
        grid_reference_state=candidate.grid_reference_state,
        location_ambiguous=candidate.location_ambiguous,
        connectivity_ambiguous=candidate.connectivity_ambiguous,
        evidence_conflicts=candidate.evidence_conflicts,
        assembly_reference=None,
        a006_membership_status="NOT_ASSERTED",
        length_mm=None,
        quantity=None,
        grade=None,
        connection_geometry=None,
        field_states=tuple(sorted(states.items())),
        source_confirmed_fields=confirmed,
        unresolved_fields=unresolved,
        not_stated_fields=not_stated,
        blocking_gaps=blocking,
        readiness_state="PARTIAL_EVIDENCE",
    )


def build_steel_schedule_readiness(
    candidates: DesignMemberScheduleCandidates,
) -> SteelScheduleReadiness:
    """Select steel candidates from the existing candidate schedule, or exclude them."""
    if not isinstance(candidates, DesignMemberScheduleCandidates):
        raise TypeError("candidates must be a DesignMemberScheduleCandidates.")
    rows: list[SteelScheduleReadinessRow] = []
    excluded: list[ExcludedSteelCandidate] = []
    for candidate in candidates.rows:
        classification = classify_steel_section(candidate.section)
        if classification.state != SECTION_STEEL:
            excluded.append(ExcludedSteelCandidate(
                mark=candidate.mark,
                member_type=candidate.member_type,
                section=candidate.section,
                section_state=classification.state,
                section_family=classification.family,
                reason=classification.basis + "; not a steel member candidate",
            ))
            continue
        member_type_ok = (
            candidate.member_type in STEEL_MEMBER_TYPES
            and "member_type" not in candidate.conflicting_evidence)
        if not member_type_ok:
            excluded.append(ExcludedSteelCandidate(
                mark=candidate.mark,
                member_type=candidate.member_type,
                section=candidate.section,
                section_state=classification.state,
                section_family=classification.family,
                reason="steel section, but the member type is unresolved or not a "
                       "steel-compatible type",
            ))
            continue
        rows.append(_row(candidate, classification))

    rows.sort(key=lambda row: row.mark)
    excluded.sort(key=lambda row: row.mark)
    return SteelScheduleReadiness(
        project_id=candidates.project_id,
        rows=tuple(rows),
        excluded=tuple(excluded),
        candidate_row_count=len(candidates.rows),
        eligibility_rule=(
            "AGREED candidate row + explicit steel section token (PFC/UB/UC/SHS/RHS/RHJ/"
            "RHU/plate or flat bar) + a single source-backed beam/column/joist member type. "
            "A composite counted-member-plus-plate section is left unresolved and excluded: "
            "a plate token inside it does not establish that the whole member is steel. "
            "Timber SG8, concrete footings/pads, block walls and unclassified sections are "
            "excluded, never assumed steel."
        ),
        generation_fingerprint=candidates.generation_fingerprint,
        notes=(
            "Steel-focused readiness projection only. It is not an A006 schedule, not a "
            "fabrication schedule and not engineering approval.",
            "Section, member type and citations are source-confirmed. Detail/connection "
            "references and location evidence are copied from the existing overlays.",
            "Length, quantity, grade, grid reference and connection geometry are null where "
            "the admitted design documents do not state them.",
            "Conflicting and ambiguous evidence is retained; no preferred value is chosen.",
            "assembly_reference is null and A006 membership is NOT_ASSERTED for every row.",
        ),
    )


def steel_schedule_readiness_for_project(
    project_id: str,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    generation: DesignSourceGeneration | None = None,
    enrichment: DesignMemberScheduleEnrichment | None = None,
    location_evidence: MemberLocationEvidence | None = None,
) -> SteelScheduleReadiness:
    """Build the register and candidate schedule through the existing gates, then project."""
    register = design_member_register_for_project(
        project_id, repository=repository, registry=registry, generation=generation)
    candidates = design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location_evidence)
    return build_steel_schedule_readiness(candidates)
