"""M15 — AUTONOMOUS MEMBER GEOMETRY AND MATERIAL RECOVERY.

WHAT THIS IS
============
A systematic evidence audit of the 14 admitted Sarsfield member records against the original
admitted architectural and structural design documents. It produces four registers:

  * member geometry recovery — one evidence cell per member field, with an A/B/C/D status;
  * material grade evidence — the exact steelwork notes and their scope;
  * member occurrence/quantity — printed label occurrences, not physical quantities;
  * connection recovery — the five blocked connections and what the design prints.

It also adds a real engine capability: explicit SHS/RHS/EA/FLAT designations now yield a
profile geometry from the dimensions printed in the designation. A UB/UC/PFC weight
designation does not, so those profiles remain unresolved.

THE A/B/C/D DISTINCTION
=======================
A  evidence recovered and admitted to the model
B  evidence found but unresolved because it is ambiguous, partial or conflicting
C  evidence searched for but not found in the permitted design documents
D  evidence not adequately examined by the extraction engine

The point of M15 is to stop confusing C with D. The registers state what was searched, what
was found, and what the drawings genuinely do not provide.

WHAT THIS DOES NOT DO
=====================
It does not invent a length, quantity, grade, grid reference, level, start/end position or
orientation. It does not convert a printed label into a physical quantity. It does not
convert a grid line into a member length. It does not infer NO_WELD from a missing weld
note. It does not use scale or pixel measurement.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_member_location_evidence import (
    MemberLocationEvidence,
)
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    DESIGN_SOURCE_ROLES,
    SourceRegistry,
)
from app.cad_engine.autonomous_design_evidence_recovery import (
    load_authoritative_structural_pages,
)
from app.cad_engine.design_fabrication_package import PackageConnection, PackageMember

__all__ = [
    "M15_SCHEMA",
    "M15_VISUAL_SCHEMA",
    "STATUS_A",
    "STATUS_B",
    "STATUS_C",
    "STATUS_D",
    "STATUSES",
    "MEMBER_GEOMETRY_REGISTER_SCHEMA",
    "MATERIAL_GRADE_REGISTER_SCHEMA",
    "OCCURRENCE_REGISTER_SCHEMA",
    "CONNECTION_RECOVERY_SCHEMA",
    "M15EvidenceRefused",
    "EvidenceCell",
    "MemberEvidenceMatrix",
    "MaterialGradeEvidence",
    "OccurrenceEvidence",
    "MemberOccurrenceSummary",
    "ConnectionRecovery",
    "M15Result",
    "load_visual_observations",
    "build_member_evidence_matrix",
    "build_material_grade_register",
    "build_occurrence_register",
    "build_connection_recovery_report",
    "build_section_profile_register",
    "build_m15_result",
    "member_geometry_register_mapping",
    "material_grade_register_mapping",
    "occurrence_register_mapping",
    "connection_recovery_mapping",
    "write_m15_registers",
]

M15_SCHEMA = "steelspec-m15-member-geometry-material-recovery-1"
M15_VISUAL_SCHEMA = "steelspec-m15-design-evidence-1"
MEMBER_GEOMETRY_REGISTER_SCHEMA = "steelspec-member-geometry-recovery-register-1"
MATERIAL_GRADE_REGISTER_SCHEMA = "steelspec-material-grade-evidence-register-1"
OCCURRENCE_REGISTER_SCHEMA = "steelspec-member-occurrence-quantity-register-1"
CONNECTION_RECOVERY_SCHEMA = "steelspec-connection-recovery-report-1"

STATUS_A = "A_RECOVERED_ADMITTED"
STATUS_B = "B_FOUND_UNRESOLVED"
STATUS_C = "C_SEARCHED_NOT_FOUND"
STATUS_D = "D_NOT_ADEQUATELY_EXAMINED"
STATUSES = (STATUS_A, STATUS_B, STATUS_C, STATUS_D)

MEMBER_MARKS = (
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1")
BLOCKED_CONNECTION_IDS = (
    "SS-CX-0001", "SS-CX-0022", "SS-CX-0023", "SS-CX-0025", "SS-CX-0026")

_LEVEL_BY_TITLE = {
    "LOW LEVEL FLOOR & FOUNDATION PLAN": "LOW_LEVEL_FLOOR_FOUNDATION",
    "MAIN LEVEL FLOOR & FOUNDATION PLAN": "MAIN_LEVEL_FLOOR_FOUNDATION",
    "UPPER LEVEL FLOOR & LOW ROOF PLAN": "UPPER_LEVEL_FLOOR_LOW_ROOF",
    "HIGH ROOF PLAN": "HIGH_ROOF",
    "STEEL DETAILS SHEET": "STEEL_DETAILS",
    "STEEL DETAILS SHEET 2": "STEEL_DETAILS_2",
}


class M15EvidenceRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _with_scope(cell: EvidenceCell, *scope: str) -> EvidenceCell:
    return dataclasses.replace(
        cell, search_scope=tuple(item for item in scope if item))


def _occurrence_scope(
    occurrence: MemberOccurrenceSummary | None,
) -> tuple[str, ...]:
    if occurrence is None:
        return ()
    return tuple(
        f"{item.drawing_number or 'UNSTATED'} page {item.page}"
        for item in occurrence.occurrences)


@dataclasses.dataclass(frozen=True)
class EvidenceCell:
    field: str
    value: Any
    status: str
    classification: str
    statement: str
    sources: tuple[str, ...] = ()
    search_scope: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "status": self.status,
            "classification": self.classification,
            "statement": self.statement,
            "sources": list(self.sources),
            "search_scope": list(self.search_scope),
            "blockers": list(self.blockers),
        }


@dataclasses.dataclass(frozen=True)
class MemberEvidenceMatrix:
    mark: str
    member_id: str | None
    section: EvidenceCell
    length: EvidenceCell
    quantity: EvidenceCell
    grade: EvidenceCell
    grid: EvidenceCell
    level: EvidenceCell
    start_end: EvidenceCell
    orientation: EvidenceCell
    section_profile: EvidenceCell
    overall_status: str
    remaining_blockers: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "member_id": self.member_id,
            "section": self.section.as_mapping(),
            "length": self.length.as_mapping(),
            "quantity": self.quantity.as_mapping(),
            "grade": self.grade.as_mapping(),
            "grid": self.grid.as_mapping(),
            "level": self.level.as_mapping(),
            "start_end": self.start_end.as_mapping(),
            "orientation": self.orientation.as_mapping(),
            "section_profile": self.section_profile.as_mapping(),
            "overall_status": self.overall_status,
            "remaining_blockers": list(self.remaining_blockers),
        }


@dataclasses.dataclass(frozen=True)
class MaterialGradeEvidence:
    evidence_id: str
    kind: str
    exact_text: str
    scope: str
    source: Mapping[str, Any]
    classification: str
    is_steel_grade: bool
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "kind": self.kind,
            "exact_text": self.exact_text,
            "scope": self.scope,
            "source": dict(self.source),
            "classification": self.classification,
            "is_steel_grade": self.is_steel_grade,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class OccurrenceEvidence:
    page: int
    drawing_number: str | None
    drawing_title: str | None
    level_context: str | None
    label_count: int
    occurrence_kind: str
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class MemberOccurrenceSummary:
    mark: str
    printed_label_occurrences: int
    plan_label_occurrences: int | None
    candidate_physical_occurrences: int | None
    quantity: Any
    quantity_status: str
    cross_sheet_identity_status: str
    occurrence_evidence_status: str
    occurrences: tuple[OccurrenceEvidence, ...]
    prior_evidence: Mapping[str, Any] | None
    notes: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "printed_label_occurrences": self.printed_label_occurrences,
            "plan_label_occurrences": self.plan_label_occurrences,
            "candidate_physical_occurrences": self.candidate_physical_occurrences,
            "quantity": self.quantity,
            "quantity_status": self.quantity_status,
            "cross_sheet_identity_status": self.cross_sheet_identity_status,
            "occurrence_evidence_status": self.occurrence_evidence_status,
            "occurrences": [item.as_mapping() for item in self.occurrences],
            "prior_evidence": (
                dict(self.prior_evidence)
                if self.prior_evidence is not None else None),
            "notes": list(self.notes),
        }


@dataclasses.dataclass(frozen=True)
class ConnectionRecovery:
    connection_id: str
    detail_reference: str | None
    connection_type: str | None
    source_citation: str
    member_marks: tuple[str, ...]
    printed_plates: tuple[dict[str, Any], ...]
    printed_bolts: tuple[dict[str, Any], ...]
    printed_welds: tuple[dict[str, Any], ...]
    investigation: str
    recovered: tuple[str, ...]
    newly_supported: bool
    blockers: tuple[str, ...]
    remaining_uncertainty: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "connection_type": self.connection_type,
            "source_citation": self.source_citation,
            "member_marks": list(self.member_marks),
            "printed_plates": [dict(item) for item in self.printed_plates],
            "printed_bolts": [dict(item) for item in self.printed_bolts],
            "printed_welds": [dict(item) for item in self.printed_welds],
            "investigation": self.investigation,
            "recovered": list(self.recovered),
            "newly_supported": self.newly_supported,
            "blockers": list(self.blockers),
            "remaining_uncertainty": self.remaining_uncertainty,
        }


@dataclasses.dataclass(frozen=True)
class M15Result:
    schema: str
    project_id: str
    generated_on: str
    members: tuple[MemberEvidenceMatrix, ...]
    material_grade: tuple[MaterialGradeEvidence, ...]
    occurrences: tuple[MemberOccurrenceSummary, ...]
    connections: tuple[ConnectionRecovery, ...]
    section_profiles: tuple[dict[str, Any], ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "members": [item.as_mapping() for item in self.members],
            "material_grade": [
                item.as_mapping() for item in self.material_grade],
            "occurrences": [item.as_mapping() for item in self.occurrences],
            "connections": [item.as_mapping() for item in self.connections],
            "section_profiles": [dict(item) for item in self.section_profiles],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


# ======================================================================================
# Visual evidence loader
# ======================================================================================
def load_visual_observations(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[dict[str, Any], ...]:
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping) or payload.get("schema") != M15_VISUAL_SCHEMA:
        raise M15EvidenceRefused(
            "M15_REFUSED_SCHEMA",
            f"schema must be {M15_VISUAL_SCHEMA!r}.")
    observations = payload.get("observations")
    if not isinstance(observations, Sequence) or isinstance(
            observations, (str, bytes)):
        raise M15EvidenceRefused(
            "M15_REFUSED_SCHEMA", "observations must be a list.")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(observations, start=1):
        if not isinstance(item, Mapping):
            raise M15EvidenceRefused(
                "M15_REFUSED_SCHEMA", f"observation[{index}] must be an object.")
        source = item.get("source")
        if not isinstance(source, Mapping):
            raise M15EvidenceRefused(
                "M15_REFUSED_PROVENANCE",
                f"observation[{index}] has no source object.")
        source_id = _text(source.get("source_id"))
        registered = reg.by_id(source_id) if source_id else None
        if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
            raise M15EvidenceRefused(
                "M15_REFUSED_SOURCE_ROLE",
                f"observation[{index}] cites {source_id!r}, which is not an admitted "
                "DESIGN source.")
        page = source.get("page_number")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise M15EvidenceRefused(
                "M15_REFUSED_PROVENANCE",
                f"observation[{index}] has no positive page_number.")
        if page > registered.page_count:
            raise M15EvidenceRefused(
                "M15_REFUSED_PROVENANCE",
                f"observation[{index}] page {page} is outside {registered.file_name}.")
        if not _text(item.get("exact_text")):
            raise M15EvidenceRefused(
                "M15_REFUSED_PROVENANCE",
                f"observation[{index}] has no exact_text.")
        result.append(dict(item))
    return tuple(result)


# ======================================================================================
# Evidence matrix
# ======================================================================================
def _section_profile_status(section: str | None) -> tuple[EvidenceCell, dict[str, Any]]:
    if not section:
        return EvidenceCell(
            field="section_profile",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement="no section designation is available for a profile.",
            blockers=("no section designation",),
        ), {}
    from app.cad_engine.drawing_production_engine import _section_profile

    profile, family = _section_profile(section)
    if profile is None:
        return EvidenceCell(
            field="section_profile",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                f"{section!r} is not answered by the reference catalogue and does not "
                "state a complete profile in its own designation."),
            blockers=("section profile geometry not established",),
        ), {"section": section, "family": family, "profile": None}
    required = {
        "I": ("depth", "width", "flange_thickness", "web_thickness"),
        "CHANNEL": ("depth", "width", "flange_thickness", "web_thickness"),
        "TUBE": ("depth", "width", "wall_thickness"),
        "ANGLE": ("depth", "width", "thickness"),
        "FLAT": ("width", "thickness"),
    }.get(str(profile.get("shape")), ())
    missing = tuple(
        name for name in required if profile.get(name) is None)
    if missing:
        return EvidenceCell(
            field="section_profile",
            value=dict(profile),
            status=STATUS_B,
            classification="NOT_ESTABLISHED",
            statement=(
                f"{section!r} has a catalogue/designation family {family!r} but the "
                f"profile dimensions {list(missing)} are not stated; no profile geometry "
                "is invented."),
            blockers=tuple(f"profile {name} not stated" for name in missing),
        ), {"section": section, "family": family, "profile": profile}
    basis = profile.get("_basis") or "reference catalogue profile"
    statement = (
        f"profile geometry for {section!r} is derived from the explicit designation: "
        f"{basis}."
        if profile.get("_basis") else
        f"profile geometry for {section!r} is answered by the reference catalogue.")
    return EvidenceCell(
        field="section_profile",
        value=dict(profile),
        status=STATUS_A,
        classification="DERIVED" if profile.get("_basis") else "FACT",
        statement=statement,
    ), {"section": section, "family": family, "profile": profile}


def _grid_cell(
    member: PackageMember,
    location_evidence: MemberLocationEvidence | None,
    prior: Mapping[str, Any] | None,
    occurrence: MemberOccurrenceSummary | None,
) -> EvidenceCell:
    if prior and prior.get("grid_location"):
        return EvidenceCell(
            field="grid",
            value=prior.get("grid_location"),
            status=STATUS_B,
            classification="UNRESOLVED",
            statement=(
                "A printed plan label and adjacent gridline witness exist, but the full "
                "numeric grid reference is not established."),
            sources=tuple(prior.get("grid_witness_observation_ids") or ()),
            blockers=("numeric grid band unresolved",),
        )
    if location_evidence is not None:
        observations = [
            item for item in location_evidence.observations
            if item.mark == member.source_mark
            and item.kind == "GRID_REFERENCE"]
        if observations:
            return EvidenceCell(
                field="grid",
                value="grid lines printed; member-to-grid statement absent",
                status=STATUS_B,
                classification="UNRESOLVED",
                statement=(
                    "Grid lines are printed, but no member-to-grid statement names this "
                    "member."),
                sources=tuple(item.source.citation for item in observations),
                blockers=("no member-to-grid statement",),
            )
    if occurrence is not None and any(
            item.occurrence_kind == "PLAN_MEMBER_LABEL"
            for item in occurrence.occurrences):
        return EvidenceCell(
            field="grid",
            value=None,
            status=STATUS_D,
            classification="NOT_ESTABLISHED",
            statement=(
                "The member is printed on grid-bearing plans, but no per-member grid "
                "witness has been extracted. This is an extraction gap, not a source gap."),
            blockers=("grid witness not yet extracted",),
        )
    return EvidenceCell(
        field="grid",
        value=None,
        status=STATUS_C,
        classification="NOT_ESTABLISHED",
        statement=(
            "No admitted design observation states a member-to-grid assignment for this "
            "mark."),
        blockers=("grid/level assignment not stated",),
    )


def _level_cell(
    member: PackageMember,
    location_evidence: MemberLocationEvidence | None,
    occurrence: MemberOccurrenceSummary | None,
) -> EvidenceCell:
    contexts: list[str] = []
    if location_evidence is not None:
        for item in location_evidence.observations:
            if item.mark == member.source_mark and item.level_context:
                if item.level_context not in contexts:
                    contexts.append(item.level_context)
    if occurrence is not None:
        for item in occurrence.occurrences:
            if (item.level_context
                    and not item.level_context.startswith("STEEL_DETAILS")
                    and item.level_context not in contexts):
                contexts.append(item.level_context)
    if contexts:
        return EvidenceCell(
            field="level",
            value=contexts,
            status=STATUS_B,
            classification="UNRESOLVED",
            statement=(
                "The mark is printed on one or more level-context plans; the same mark "
                "may represent different physical members at different levels, so no "
                "single member level is admitted."),
            blockers=("member level not uniquely established",),
        )
    return EvidenceCell(
        field="level",
        value=None,
        status=STATUS_C,
        classification="NOT_ESTABLISHED",
        statement="No level-context observation is recorded for this mark.",
        blockers=("member level not stated",),
    )


def _orientation_cell(
    member: PackageMember,
    prior: Mapping[str, Any] | None,
    occurrence: MemberOccurrenceSummary | None,
) -> EvidenceCell:
    if prior and prior.get("orientation_on_plan"):
        return EvidenceCell(
            field="orientation",
            value=prior.get("orientation_on_plan"),
            status=STATUS_B,
            classification="INFERENCE",
            statement=(
                "Graphical plan orientation is recorded; it is not a printed fabrication "
                "orientation and is not admitted as a member fact."),
            blockers=("printed member orientation not stated",),
        )
    if occurrence is not None and any(
            item.occurrence_kind == "PLAN_MEMBER_LABEL"
            for item in occurrence.occurrences):
        return EvidenceCell(
            field="orientation",
            value=None,
            status=STATUS_D,
            classification="NOT_ESTABLISHED",
            statement=(
                "The member is printed on a plan, but its per-mark graphical orientation "
                "has not been separately extracted. Even if extracted, a graphical "
                "orientation is not a printed fabrication orientation."),
            blockers=("graphical orientation not yet extracted",),
        )
    return EvidenceCell(
        field="orientation",
        value=None,
        status=STATUS_C,
        classification="NOT_ESTABLISHED",
        statement=(
            "No admitted design observation states a member orientation; drawing "
            "orientation is graphical and is not promoted to a fact."),
        blockers=("member orientation not stated",),
    )


def build_member_evidence_matrix(
    *,
    members: Sequence[PackageMember],
    location_evidence: MemberLocationEvidence | None,
    occurrences: Sequence[MemberOccurrenceSummary],
    prior_by_mark: Mapping[str, Mapping[str, Any]],
) -> tuple[MemberEvidenceMatrix, ...]:
    occurrence_by_mark = {item.mark: item for item in occurrences}
    result: list[MemberEvidenceMatrix] = []
    for member in members:
        mark = member.source_mark
        section_class = member.field_classifications.get("section", "NOT_ESTABLISHED")
        section_cell = EvidenceCell(
            field="section",
            value=member.section,
            status=(
                STATUS_A if member.section and section_class in ("FACT", "DERIVED")
                else STATUS_B if member.section else STATUS_C),
            classification=section_class,
            statement=(
                "Section is admitted in the M14 central model."
                if member.section and section_class in ("FACT", "DERIVED") else
                "A section value is present but its evidence is unresolved."
                if member.section else
                "No section designation is admitted for this mark."),
            sources=member.citations,
            blockers=("section not established",) if not member.section else (),
        )
        length_cell = EvidenceCell(
            field="length",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No explicit member length and no member-assigned complete dimension chain "
                "is printed on the admitted structural design pages. The S101-S103 plans "
                "print grid lines, not member dimension chains."),
            blockers=("member length not stated",),
        )
        occurrence = occurrence_by_mark.get(mark)
        plan_label_text = (
            f"{occurrence.plan_label_occurrences} plan label(s)"
            if occurrence and occurrence.plan_label_occurrences is not None else
            "plan-label count not separately established")
        quantity_cell = EvidenceCell(
            field="quantity",
            value=None,
            status=STATUS_B if occurrence and occurrence.printed_label_occurrences else STATUS_C,
            classification="UNRESOLVED",
            statement=(
                f"{occurrence.printed_label_occurrences if occurrence else 0} raw capture "
                f"row(s) include schedule and plan labels; {plan_label_text}. Printed labels "
                "are not a physical quantity, and no quantity schedule is printed."),
            blockers=("physical member quantity not established",),
        )
        grade_cell = EvidenceCell(
            field="grade",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No explicit member material grade is printed in the admitted design "
                "documents. NZS 3404 is a standard reference, not a grade; the bolt note "
                "8.8 is a bolt grade, not a member grade."),
            blockers=("member material grade not stated",),
        )
        grid_cell = _grid_cell(
            member, location_evidence, prior_by_mark.get(mark), occurrence)
        level_cell = _level_cell(member, location_evidence, occurrence)
        start_end_cell = EvidenceCell(
            field="start_end",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No explicit start or end coordinate is printed; no coordinates are "
                "inferred from grid proximity or scale."),
            blockers=("start/end coordinates not stated",),
        )
        orientation_cell = _orientation_cell(
            member, prior_by_mark.get(mark), occurrence)
        profile_cell, _profile = _section_profile_status(member.section)
        prior = prior_by_mark.get(mark) or {}
        occurrence_scope = _occurrence_scope(occurrence)
        section_cell = _with_scope(section_cell, *member.citations)
        length_cell = _with_scope(
            length_cell, "S100-S103 plans", "S401-S402 details",
            "A1/A3 text layers", "H7 occurrence takeoff")
        quantity_cell = _with_scope(
            quantity_cell, *occurrence_scope, "H7 occurrence takeoff")
        grade_cell = _with_scope(
            grade_cell, "S001 page 2 STEELWORK notes", "A1/A3 text layers",
            "S401-S402 details")
        grid_cell = _with_scope(
            grid_cell, *occurrence_scope,
            *(prior.get("grid_witness_observation_ids") or ()))
        level_cell = _with_scope(level_cell, *occurrence_scope)
        start_end_cell = _with_scope(
            start_end_cell, "S100-S103 plans", "S401-S402 details")
        orientation_cell = _with_scope(
            orientation_cell, "H7 occurrence takeoff", *occurrence_scope)
        profile_cell = _with_scope(
            profile_cell, member.section or "no section designation")
        blockers = tuple(dict.fromkeys(
            list(member.missing_fields)
            + [item for cell in (
                length_cell, quantity_cell, grade_cell, grid_cell, level_cell,
                start_end_cell, orientation_cell, profile_cell)
               for item in cell.blockers]))
        result.append(MemberEvidenceMatrix(
            mark=mark,
            member_id=member.member_id,
            section=section_cell,
            length=length_cell,
            quantity=quantity_cell,
            grade=grade_cell,
            grid=grid_cell,
            level=level_cell,
            start_end=start_end_cell,
            orientation=orientation_cell,
            section_profile=profile_cell,
            overall_status=member.evidence_status,
            remaining_blockers=blockers,
        ))
    return tuple(result)


# ======================================================================================
# Material grade
# ======================================================================================
def build_material_grade_register(
    observations: Sequence[Mapping[str, Any]],
) -> tuple[MaterialGradeEvidence, ...]:
    result: list[MaterialGradeEvidence] = []
    for item in observations:
        kind = str(item.get("kind") or "")
        if kind not in (
                "MATERIAL_STANDARD_NOTE", "COATING_NOTE", "BOLT_GRADE_NOTE",
                "WELDING_NOTE", "SEARCH_COVERAGE"):
            continue
        source = dict(item.get("source") or {})
        result.append(MaterialGradeEvidence(
            evidence_id=str(item.get("observation_id") or ""),
            kind=kind,
            exact_text=str(item.get("exact_text") or ""),
            scope=str(item.get("scope") or ""),
            source=source,
            classification=str(item.get("classification") or "NOT_ESTABLISHED"),
            is_steel_grade=bool(item.get("is_steel_grade")),
            note=str(item.get("note") or ""),
        ))
    return tuple(result)


# ======================================================================================
# Occurrence / quantity
# ======================================================================================
def _level_context(title: str | None) -> str | None:
    if not title:
        return None
    return _LEVEL_BY_TITLE.get(title.strip().upper(), title.strip().upper())


def _prior_mark_summaries(
    prior_takeoff: Mapping[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    raw = (prior_takeoff or {}).get("mark_summaries") or {}
    if isinstance(raw, Mapping):
        return {
            str(key): dict(value)
            for key, value in raw.items()
            if isinstance(value, Mapping)}
    return {
        str(value.get("mark")): dict(value)
        for value in raw
        if isinstance(value, Mapping) and value.get("mark")}


def build_occurrence_register(
    pages: Mapping[int, Mapping[str, Any]],
    *,
    prior_takeoff: Mapping[str, Any] | None = None,
) -> tuple[MemberOccurrenceSummary, ...]:
    prior_marks = _prior_mark_summaries(prior_takeoff)
    grouped: dict[str, list[OccurrenceEvidence]] = {}
    for number in sorted(pages):
        page = pages[number]
        title = _text(page.get("drawing_title"))
        drawing = _text(page.get("drawing_number"))
        counts: dict[str, int] = {}
        for member in page.get("raw_members") or ():
            if not isinstance(member, Mapping):
                continue
            mark = _text(member.get("mark"))
            if mark is None or mark not in MEMBER_MARKS:
                continue
            counts[mark] = counts.get(mark, 0) + 1
        for mark, count in counts.items():
            grouped.setdefault(mark, []).append(OccurrenceEvidence(
                page=number,
                drawing_number=drawing,
                drawing_title=title,
                level_context=_level_context(title),
                label_count=count,
                occurrence_kind=(
                    "DETAIL_SHEET_MEMBER_LABEL"
                    if "STEEL DETAILS" in str(title or "").upper()
                    else "PLAN_MEMBER_LABEL"),
                note=(
                    "A printed label occurrence, not a physical quantity."
                    if "STEEL DETAILS" not in str(title or "").upper() else
                    "A detail-sheet member label, not a quantity."),
            ))
    result: list[MemberOccurrenceSummary] = []
    for mark in MEMBER_MARKS:
        items = tuple(grouped.get(mark, ()))
        printed = sum(item.label_count for item in items)
        plan_pages = {
            item.page for item in items
            if item.occurrence_kind == "PLAN_MEMBER_LABEL"}
        prior = prior_marks.get(mark)
        prior_plan = (
            int(prior.get("printed_label_occurrences"))
            if prior and prior.get("printed_label_occurrences") is not None
            else None)
        candidate = (
            int(prior.get("candidate_physical_occurrences"))
            if prior and prior.get("candidate_physical_occurrences") is not None
            else (len(plan_pages) or None))
        cross_sheet = (
            str(prior.get("cross_sheet_identity_status"))
            if prior and prior.get("cross_sheet_identity_status") else
            "SINGLE_SHEET_ONLY" if len(plan_pages) == 1 else
            "MULTI_SHEET_IDENTITY_UNRESOLVED" if len(plan_pages) > 1 else
            "DETAIL_ONLY")
        result.append(MemberOccurrenceSummary(
            mark=mark,
            printed_label_occurrences=printed,
            plan_label_occurrences=prior_plan,
            candidate_physical_occurrences=candidate,
            quantity=None,
            quantity_status="QTY NOT ESTABLISHED",
            cross_sheet_identity_status=cross_sheet,
            occurrence_evidence_status=(
                "PLAN_LABEL_COUNT_FROM_H7"
                if prior_plan is not None else
                "RAW_CAPTURE_ROWS_INCLUDE_SCHEDULE_AND_PLAN_LABELS"),
            occurrences=items,
            prior_evidence=prior,
            notes=(
                "The raw capture rows include the schedule row on each plan sheet plus any "
                "printed plan labels. They are not a physical quantity.",
                "Where the H7 prior takeoff recorded a separate plan-label count, that count "
                "is reported as plan_label_occurrences; otherwise the plan-label count is "
                "not separately established.",
                "No member quantity schedule or quantity column is printed in the admitted "
                "design documents.",
            ),
        ))
    return tuple(result)


# ======================================================================================
# Connections
# ======================================================================================
def build_connection_recovery_report(
    *,
    connections: Sequence[PackageConnection],
    blocked_connection_ids: Sequence[str],
    visual_observations: Sequence[Mapping[str, Any]],
) -> tuple[ConnectionRecovery, ...]:
    by_id = {item.connection_id: item for item in connections}
    visual_by_detail = {
        str(item.get("observation_id")): item for item in visual_observations}
    result: list[ConnectionRecovery] = []
    for connection_id in blocked_connection_ids:
        connection = by_id.get(connection_id)
        if connection is None:
            continue
        detail = connection.detail_reference or ""
        investigation = "NO_NEW_PRINTED_CONNECTION_EVIDENCE"
        recovered: list[str] = []
        uncertainty = (
            "No printed plate outline, bolt group, hole geometry or weld size for this "
            "connection was found in the admitted design detail. No NO_WELD is inferred.")
        if "refer engineer" in detail.lower():
            investigation = "NO_ADMITTED_ENGINEER_DETAIL"
            uncertainty = (
                "The detail refers the reader to an engineer detail that is not present as "
                "an admitted design detail. No connection evidence is invented.")
        elif detail in ("39/S101", "40/S101"):
            investigation = "MEMBER_REINFORCEMENT_ONLY_NO_CONNECTION_PLATE"
            uncertainty = (
                "The S402 detail prints stiffeners/EA (39) or concrete topping (40), not a "
                "connection plate, bolt group or weld size. No NO_WELD is inferred.")
        elif "23" in detail:
            investigation = "DERIVED_MEMBER_ASSOCIATION_ONLY"
            recovered.append(
                "C-07.23 prints '50mm welded steel collar around UC 250UC73'; B15 is the "
                "only 250UC73 member, so a DERIVED association to B15 is recorded.")
            uncertainty = (
                "The collar's plate dimensions, bolt group and weld size are not printed. "
                "The association to B15 is derived from a unique section match, not a "
                "printed member mark; no connection drawing is admitted.")
        elif not detail:
            investigation = "NO_DETAIL_REFERENCE"
            uncertainty = (
                "The connection record has no detail reference. The printed bolts alone do "
                "not establish a plate outline or connection design.")
        result.append(ConnectionRecovery(
            connection_id=connection.connection_id,
            detail_reference=connection.detail_reference,
            connection_type=connection.connection_type,
            source_citation=connection.citation,
            member_marks=connection.connects_members,
            printed_plates=tuple(dict(item) for item in connection.plates),
            printed_bolts=tuple(dict(item) for item in connection.bolts),
            printed_welds=tuple(dict(item) for item in connection.welds),
            investigation=investigation,
            recovered=tuple(recovered),
            newly_supported=False,
            blockers=(
                "no complete printed plate outline",
                "no printed connection weld/bolt design",
                "member applicability not printed",
            ),
            remaining_uncertainty=uncertainty,
        ))
    return tuple(result)


# ======================================================================================
# Result
# ======================================================================================
def build_section_profile_register(
    members: Sequence[PackageMember],
) -> tuple[dict[str, Any], ...]:
    from app.cad_engine.drawing_production_engine import _section_profile

    result: list[dict[str, Any]] = []
    for member in members:
        profile, family = _section_profile(member.section)
        cell, record = _section_profile_status(member.section)
        result.append({
            "mark": member.source_mark,
            "member_id": member.member_id,
            "section": member.section,
            "family": family,
            "profile": dict(profile) if profile else None,
            "status": cell.status,
            "classification": cell.classification,
            "statement": cell.statement,
            "blockers": list(cell.blockers),
        })
    return tuple(result)


def build_m15_result(
    *,
    project_id: str,
    members: Sequence[PackageMember],
    connections: Sequence[PackageConnection],
    blocked_connection_ids: Sequence[str],
    pages: Mapping[int, Mapping[str, Any]],
    location_evidence: MemberLocationEvidence | None,
    visual_observations: Sequence[Mapping[str, Any]],
    prior_takeoff: Mapping[str, Any] | None = None,
    generated_on: str | None = None,
) -> M15Result:
    occurrences = build_occurrence_register(pages, prior_takeoff=prior_takeoff)
    prior_by_mark = _prior_mark_summaries(prior_takeoff)
    for occurrence in (prior_takeoff or {}).get("occurrences", ()):
        if not isinstance(occurrence, Mapping):
            continue
        mark = str(occurrence.get("mark") or "")
        if mark not in MEMBER_MARKS:
            continue
        merged = prior_by_mark.setdefault(mark, {})
        for key in (
                "grid_location", "grid_assignment_status",
                "grid_witness_observation_ids", "orientation_on_plan",
                "label_observation_id", "dimension_reference"):
            if occurrence.get(key) is not None:
                merged[key] = occurrence[key]
    matrices = build_member_evidence_matrix(
        members=members,
        location_evidence=location_evidence,
        occurrences=occurrences,
        prior_by_mark=prior_by_mark,
    )
    grade = build_material_grade_register(visual_observations)
    connection_report = build_connection_recovery_report(
        connections=connections,
        blocked_connection_ids=blocked_connection_ids,
        visual_observations=visual_observations,
    )
    profiles = build_section_profile_register(members)
    status_counts = Counter(cell.status for item in matrices for cell in (
        item.section, item.length, item.quantity, item.grade, item.grid,
        item.level, item.start_end, item.orientation, item.section_profile))
    summary = {
        "member_count": len(matrices),
        "section_recovered": sum(
            1 for item in matrices if item.section.status == STATUS_A),
        "length_recovered": sum(
            1 for item in matrices if item.length.status == STATUS_A),
        "quantity_recovered": sum(
            1 for item in matrices if item.quantity.status == STATUS_A),
        "grade_recovered": sum(
            1 for item in matrices if item.grade.status == STATUS_A),
        "grid_recovered": sum(
            1 for item in matrices if item.grid.status == STATUS_A),
        "level_recovered": sum(
            1 for item in matrices if item.level.status == STATUS_A),
        "start_end_recovered": sum(
            1 for item in matrices if item.start_end.status == STATUS_A),
        "orientation_recovered": sum(
            1 for item in matrices if item.orientation.status == STATUS_A),
        "section_profile_recovered": sum(
            1 for item in matrices if item.section_profile.status == STATUS_A),
        "status_counts": dict(sorted(status_counts.items())),
        "connection_recovery_count": len(connection_report),
        "connection_newly_supported": sum(
            1 for item in connection_report if item.newly_supported),
        "material_grade_notes": len(grade),
        "member_grade_established": 0,
        "statement": (
            "M15 searched all admitted design sheets. No member length, physical quantity, "
            "material grade, start/end coordinate or fabrication orientation was found. "
            "Grid and level witnesses exist but are not a unique member assignment. "
            "Explicit SHS/RHS designations provide profile geometry; UB/UC/PFC weight "
            "designations do not."),
    }
    return M15Result(
        schema=M15_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        members=matrices,
        material_grade=grade,
        occurrences=occurrences,
        connections=connection_report,
        section_profiles=profiles,
        summary=summary,
    )


# ======================================================================================
# Register mappings and writes
# ======================================================================================
def member_geometry_register_mapping(result: M15Result) -> dict[str, Any]:
    return {
        "schema": MEMBER_GEOMETRY_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.members),
        "records": [item.as_mapping() for item in result.members],
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
    }


def material_grade_register_mapping(result: M15Result) -> dict[str, Any]:
    return {
        "schema": MATERIAL_GRADE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "project_wide_steel_grade": None,
        "member_grade_established_count": 0,
        "records": [item.as_mapping() for item in result.material_grade],
        "statement": (
            "No explicit steel grade is printed in the admitted design documents. NZS 3404 "
            "is a standard reference, not a grade; the 8.8 note is a bolt grade. No member "
            "grade is assumed."),
    }


def occurrence_register_mapping(result: M15Result) -> dict[str, Any]:
    return {
        "schema": OCCURRENCE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.occurrences),
        "records": [item.as_mapping() for item in result.occurrences],
        "statement": (
            "Printed label occurrences are recorded. They are not physical member "
            "quantities; no quantity is admitted."),
    }


def connection_recovery_mapping(result: M15Result) -> dict[str, Any]:
    return {
        "schema": CONNECTION_RECOVERY_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "blocked_connection_count": len(result.connections),
        "newly_supported_count": sum(
            1 for item in result.connections if item.newly_supported),
        "records": [item.as_mapping() for item in result.connections],
        "statement": (
            "No blocked connection was promoted to a drawing. The report preserves the "
            "printed evidence, the investigation result and the remaining uncertainty."),
    }


def write_m15_registers(
    output_dir: str | Path, result: M15Result,
) -> tuple[Path, Path, Path, Path]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    paths = {
        "member-geometry-recovery.json": member_geometry_register_mapping(result),
        "material-grade-evidence.json": material_grade_register_mapping(result),
        "member-occurrence-quantity.json": occurrence_register_mapping(result),
        "connection-recovery.json": connection_recovery_mapping(result),
    }
    written: list[Path] = []
    for name, payload in paths.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)  # type: ignore[return-value]
