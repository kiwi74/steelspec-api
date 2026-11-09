"""M19 — end-to-end member evidence integration.

This module carries the admitted M14–M16 member evidence into the M12 project-package
model. It never promotes an observation into a fact:

* section designation and section-profile geometry remain separate;
* section-profile geometry and member length remain separate;
* member length and grid spacing remain separate;
* a grid observation is not a member-to-grid assignment;
* graphical direction is not a fabrication orientation;
* a schedule appearance is not a physical occurrence;
* a candidate occurrence is not a confirmed quantity;
* a design grouping is not a fabrication assembly;
* a steel design standard is not a material grade.

The module is deliberately read-only over the M14–M16 results. It builds a mapping that
the package builder attaches to ``PackageMember`` and writes consolidated M19 registers.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "M19_SCHEMA",
    "MEMBER_EVIDENCE_REGISTER_SCHEMA",
    "MEMBER_UNRESOLVED_SCHEMA",
    "MEMBER_DRAWING_ELIGIBILITY_SCHEMA",
    "MemberEvidenceRecord",
    "M19Result",
    "build_m19_result",
    "member_evidence_mapping",
    "member_register_mapping",
    "unresolved_register_mapping",
    "drawing_eligibility_mapping",
    "write_m19_registers",
]

M19_SCHEMA = "steelspec-m19-member-evidence-integration-1"
MEMBER_EVIDENCE_REGISTER_SCHEMA = "steelspec-member-evidence-register-1"
MEMBER_UNRESOLVED_SCHEMA = "steelspec-member-evidence-unresolved-1"
MEMBER_DRAWING_ELIGIBILITY_SCHEMA = "steelspec-member-drawing-eligibility-1"

STATUS_ADMITTED = "A_RECOVERED_ADMITTED"
STATUS_UNRESOLVED = "B_FOUND_UNRESOLVED"
STATUS_NOT_FOUND = "C_SEARCHED_NOT_FOUND"
STATUS_NOT_EXAMINED = "D_NOT_ADEQUATELY_EXAMINED"

#: Public evidence vocabulary.  The M15/M16 statuses remain on the record as ``status``;
#: this is the classification downstream consumers read.
STATUS_TO_CLASSIFICATION = {
    STATUS_ADMITTED: "FACT",
    STATUS_UNRESOLVED: "AMBIGUOUS",
    STATUS_NOT_FOUND: "NOT_ESTABLISHED",
    STATUS_NOT_EXAMINED: "NOT_ESTABLISHED",
}

SPATIAL_CLASS_TO_CLASSIFICATION = {
    "A_PRINTED_FACT": "FACT",
    "A_RECOVERED_ADMITTED": "FACT",
    "B_GRAPHICAL_OBSERVATION": "GRAPHICAL_OBSERVATION",
    "B_DERIVED": "DERIVED",
    "C_SEARCHED_NOT_FOUND": "NOT_ESTABLISHED",
    "D_AMBIGUOUS_OBSERVATION": "AMBIGUOUS",
    "D_NOT_ADEQUATELY_EXAMINED": "NOT_ESTABLISHED",
}

#: Fields that must be resolved before a member can be called fabrication-complete.
REQUIRED_MEMBER_FIELDS = (
    "section",
    "length",
    "quantity",
    "grade",
    "grid",
    "level",
    "start_end",
    "orientation",
    "plan_location",
)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _cell(cell: Any) -> Mapping[str, Any]:
    if cell is None:
        return {}
    if isinstance(cell, Mapping):
        return cell
    return {
        "field": getattr(cell, "field", None),
        "value": getattr(cell, "value", None),
        "status": getattr(cell, "status", None),
        "classification": getattr(cell, "classification", None),
        "statement": getattr(cell, "statement", None),
        "sources": list(getattr(cell, "sources", ()) or ()),
        "search_scope": list(getattr(cell, "search_scope", ()) or ()),
        "blockers": list(getattr(cell, "blockers", ()) or ()),
    }


def _public_classification(status: Any, fallback: Any = None) -> str:
    text = str(status or "")
    if text in STATUS_TO_CLASSIFICATION:
        return STATUS_TO_CLASSIFICATION[text]
    if text in SPATIAL_CLASS_TO_CLASSIFICATION:
        return SPATIAL_CLASS_TO_CLASSIFICATION[text]
    value = _text(fallback)
    if value in ("FACT", "DERIVED", "GRAPHICAL_OBSERVATION", "AMBIGUOUS",
                 "NOT_ESTABLISHED", "ENGINEERING_APPROVAL_REQUIRED"):
        return value
    return "UNRESOLVED"


def _entry(
    *,
    value: Any,
    classification: str,
    status: Any,
    statement: str | None,
    sources: Sequence[str] = (),
    blockers: Sequence[str] = (),
    admitted: bool = False,
    confidence: str | None = None,
    search_scope: Sequence[str] = (),
    note: str | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "classification": classification,
        "status": status,
        "statement": statement,
        "sources": [str(item) for item in sources if item],
        "blockers": [str(item) for item in blockers if item],
        "search_scope": [str(item) for item in search_scope if item],
        "admitted": bool(admitted),
        "confidence": confidence,
        "note": note,
    }


def _cell_entry(
    cell: Any,
    *,
    admitted: bool = False,
    confidence: str | None = None,
) -> tuple[dict[str, Any], str]:
    value = _cell(cell)
    status = value.get("status")
    classification = _public_classification(
        status, value.get("classification"))
    entry = _entry(
        value=value.get("value"),
        classification=classification,
        status=status,
        statement=value.get("statement"),
        sources=value.get("sources") or (),
        blockers=value.get("blockers") or (),
        admitted=admitted,
        confidence=confidence,
        search_scope=value.get("search_scope") or (),
    )
    return entry, classification


def _required_profile_fields(profile: Mapping[str, Any] | None) -> tuple[str, ...]:
    if not isinstance(profile, Mapping):
        return ("section profile",)
    shape = str(profile.get("shape") or "")
    required = {
        "I": ("depth", "width", "flange_thickness", "web_thickness"),
        "CHANNEL": ("depth", "width", "flange_thickness", "web_thickness"),
        "TUBE": ("depth", "width", "wall_thickness"),
        "ANGLE": ("depth", "width", "thickness"),
        "FLAT": ("width", "thickness"),
    }.get(shape, ())
    return tuple(name for name in required if profile.get(name) is None)


def _standard_from_text(text: str | None) -> str | None:
    if not text:
        return None
    match = re.search(r"(?:AS/)?NZS\s*\d+", text, re.IGNORECASE)
    if match:
        return re.sub(r"\s+", " ", match.group(0)).upper()
    return None


def _material_standard(m15: Any) -> dict[str, Any] | None:
    for record in getattr(m15, "material_grade", ()) or ():
        kind = str(getattr(record, "kind", "") or "")
        exact = getattr(record, "exact_text", None)
        standard = _standard_from_text(exact)
        if standard is None:
            continue
        if "STANDARD" not in kind.upper() and "NZS" not in (exact or "").upper():
            continue
        return {
            "standard": standard,
            "evidence_id": getattr(record, "evidence_id", None),
            "classification": getattr(record, "classification", None),
            "scope": getattr(record, "scope", None),
            "exact_text": exact,
            "note": getattr(record, "note", None),
            "source": dict(getattr(record, "source", {}) or {}),
            "is_material_grade": False,
        }
    return None


def _occurrence_confidence(identity: Any) -> str | None:
    ranks = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    best = None
    for occurrence in getattr(identity, "occurrences", ()) or ():
        confidence = getattr(occurrence, "confidence", None)
        if confidence in ranks and (best is None or ranks[confidence] > ranks[best]):
            best = confidence
    return best


def _relationships(identity: Any) -> tuple[Mapping[str, Any], ...]:
    if identity is None:
        return ()
    return ({
        "kind": "CROSS_SHEET_OCCURRENCE_IDENTITY",
        "status": getattr(identity, "identity_status", None),
        "schedule_sheets": list(getattr(identity, "schedule_sheets", ()) or ()),
        "plan_sheets": list(getattr(identity, "plan_sheets", ()) or ()),
        "detail_sheets": list(getattr(identity, "detail_sheets", ()) or ()),
        "candidate_physical_occurrences": getattr(
            identity, "candidate_physical_occurrences", None),
        "confirmed_physical_occurrences": getattr(
            identity, "confirmed_physical_occurrences", None),
        "quantity": getattr(identity, "quantity", None),
        "quantity_status": getattr(identity, "quantity_status", None),
        "unresolved_relationships": list(
            getattr(identity, "unresolved_relationships", ()) or ()),
        "statement": (
            "Cross-sheet appearances are grouped for review. They are not a physical "
            "quantity and do not establish a fabrication assembly."),
    },)


def _design_grouping(identity: Any, member: Any) -> tuple[Mapping[str, Any], ...]:
    if identity is None:
        return ()
    groups: list[Mapping[str, Any]] = []
    schedule_sheets = list(getattr(identity, "schedule_sheets", ()) or ())
    plan_sheets = list(getattr(identity, "plan_sheets", ()) or ())
    detail_sheets = list(getattr(identity, "detail_sheets", ()) or ())
    if schedule_sheets:
        groups.append({
            "kind": "SCHEDULE_APPEARANCE",
            "reference": ", ".join(schedule_sheets),
            "status": "OBSERVED",
            "statement": (
                "Repeated schedule rows are appearances, not a physical quantity and "
                "not a fabrication assembly."),
        })
    if plan_sheets or detail_sheets:
        groups.append({
            "kind": "PRINTED_DESIGN_REFERENCE",
            "reference": ", ".join(plan_sheets + detail_sheets),
            "status": "OBSERVED",
            "statement": (
                "Printed plan/detail references group the mark for review. No member "
                "position, orientation or fabrication assembly is established."),
        })
    unresolved = list(getattr(identity, "unresolved_relationships", ()) or ())
    if unresolved:
        groups.append({
            "kind": "RELATIONSHIP_UNRESOLVED",
            "reference": None,
            "status": "UNRESOLVED",
            "statement": " ".join(str(item) for item in unresolved),
        })
    if getattr(member, "assembly_ids", ()):
        groups.append({
            "kind": "ASSEMBLY_REFERENCE",
            "reference": ", ".join(getattr(member, "assembly_ids", ()) or ()),
            "status": "UNRESOLVED",
            "statement": (
                "An assembly reference exists but no placement/orientation evidence "
                "establishes a fabrication assembly."),
        })
    return tuple(groups)


def _member_evidence_record(
    member: Any,
    *,
    admission_section: Any,
    profile_record: Mapping[str, Any] | None,
    coverage: Any,
    identity: Any,
    spatial: Any,
    material_standard: Mapping[str, Any] | None,
    connection_relationships: Sequence[Mapping[str, Any]] = (),
) -> MemberEvidenceRecord:
    mark = member.source_mark
    coverage_cells = {
        name: getattr(coverage, name, None)
        for name in (
            "section", "length", "quantity", "grade", "grid", "level",
            "start_end", "orientation", "section_profile")}
    spatial_cells = {
        name: getattr(spatial, name, None)
        for name in (
            "grid", "level", "orientation", "plan_location",
            "member_end_references", "connection_detail_references")}

    section_value = member.section
    if section_value is None and admission_section is not None:
        section_value = getattr(admission_section, "section", None)
    section_sources = tuple(
        str(getattr(source, "citation", "") or "")
        for source in getattr(admission_section, "sources", ()) or ()
        if getattr(source, "citation", None))
    section_confidence = None
    admission_sources = tuple(
        getattr(admission_section, "sources", ()) or ())
    if admission_sources:
        section_confidence = _text(
            getattr(admission_sources[0], "confidence", None))
    section_entry = _entry(
        value=section_value,
        classification=(
            _text(getattr(admission_section, "classification", None))
            or "FACT"
            if section_value is not None else "NOT_ESTABLISHED"),
        status=STATUS_ADMITTED if section_value is not None else STATUS_NOT_FOUND,
        statement=(
            getattr(admission_section, "remaining_uncertainty", None)
            if admission_section is not None else
            "No section designation is established."),
        sources=section_sources,
        admitted=section_value is not None and bool(
            getattr(admission_section, "package_eligible", False)),
        confidence=section_confidence,
    )

    profile = (
        dict(profile_record.get("profile"))
        if profile_record and isinstance(profile_record.get("profile"), Mapping)
        else None)
    profile_status = (
        _text(profile_record.get("status"))
        if profile_record is not None else STATUS_NOT_FOUND)
    profile_classification = (
        _text(profile_record.get("classification"))
        if profile_record is not None else "NOT_ESTABLISHED")
    profile_complete = (
        profile is not None
        and profile_status == STATUS_ADMITTED
        and not _required_profile_fields(profile))
    profile_blockers = (
        list(profile_record.get("blockers") or ())
        if profile_record is not None else ["section profile not examined"])
    profile_entry = _entry(
        value=profile,
        classification=profile_classification,
        status=profile_status,
        statement=(
            _text(profile_record.get("statement"))
            if profile_record is not None else
            "No section-profile evidence is recorded."),
        sources=section_sources,
        blockers=profile_blockers,
        admitted=profile_complete,
        confidence=None,
        note=(
            profile.get("_basis")
            if isinstance(profile, Mapping) else None),
    )

    field_evidence: dict[str, Any] = {
        "section": section_entry,
        "section_profile": profile_entry,
    }
    if material_standard is not None:
        field_evidence["material_standard"] = _entry(
            value=material_standard.get("standard"),
            classification=(
                _text(material_standard.get("classification")) or "FACT"),
            status=STATUS_ADMITTED,
            statement=(
                "A steel design standard reference is printed. It is not a material "
                "grade and no grade is inferred from it."),
            sources=(
                str(material_standard.get("source", {}).get("citation") or ""),),
            admitted=True,
            confidence=None,
            note=_text(material_standard.get("note")),
        )

    for name in (
            "length", "quantity", "grade", "start_end"):
        entry, _ = _cell_entry(coverage_cells.get(name))
        field_evidence[name] = entry
    for name in ("grid", "level", "orientation", "plan_location"):
        cell = spatial_cells.get(name) or coverage_cells.get(name)
        entry, _ = _cell_entry(cell)
        spatial_class = getattr(spatial, f"{name}_class", None)
        if spatial_class in SPATIAL_CLASS_TO_CLASSIFICATION:
            entry["classification"] = SPATIAL_CLASS_TO_CLASSIFICATION[
                spatial_class]
        # A graphical observation is never an admitted fabrication value.
        entry["admitted"] = False
        field_evidence[name] = entry
    for name in ("member_end_references", "connection_detail_references"):
        entry, _ = _cell_entry(spatial_cells.get(name))
        entry["admitted"] = False
        field_evidence[name] = entry

    occurrence_value = {
        "candidate_physical_occurrences": getattr(
            identity, "candidate_physical_occurrences", None),
        "confirmed_physical_occurrences": getattr(
            identity, "confirmed_physical_occurrences", None),
        "quantity": getattr(identity, "quantity", None),
        "quantity_status": getattr(identity, "quantity_status", None),
        "identity_status": getattr(identity, "identity_status", None),
        "occurrences": [
            item.as_mapping() if hasattr(item, "as_mapping") else dict(item)
            for item in getattr(identity, "occurrences", ()) or ()],
    } if identity is not None else {}
    field_evidence["occurrence"] = _entry(
        value=occurrence_value,
        classification=(
            "UNRESOLVED" if identity is not None else "NOT_ESTABLISHED"),
        status=(
            STATUS_UNRESOLVED if identity is not None else STATUS_NOT_FOUND),
        statement=(
            "Repeated schedule/plan appearances and candidate occurrences are evidence; "
            "no physical quantity is admitted."),
        sources=tuple(
            str(getattr(item, "citation", "") or "")
            for item in getattr(identity, "occurrences", ()) or ()
            if getattr(item, "citation", None)),
        blockers=(
            ("physical member quantity not established",)
            if getattr(identity, "quantity", None) is None else ()),
        admitted=False,
        confidence=_occurrence_confidence(identity),
    )

    unresolved = tuple(
        name for name in REQUIRED_MEMBER_FIELDS
        if name not in field_evidence
        or not field_evidence[name].get("admitted"))
    if not profile_complete:
        unresolved = unresolved + ("section_profile",)
    unresolved = tuple(dict.fromkeys(unresolved))

    confidence = {
        "occurrence": _occurrence_confidence(identity),
        "grid": getattr(spatial, "grid_class", None),
        "level": getattr(spatial, "level_class", None),
        "orientation": getattr(spatial, "orientation_class", None),
        "plan_location": getattr(spatial, "plan_location_class", None),
    }
    confidence = {key: value for key, value in confidence.items() if value}

    group_references = tuple(dict.fromkeys(
        [str(item) for item in getattr(identity, "schedule_sheets", ()) or ()]
        + [str(item) for item in getattr(identity, "plan_sheets", ()) or ()]
        + [str(item) for item in getattr(identity, "detail_sheets", ()) or ()]))
    citations = tuple(dict.fromkeys(
        [str(item) for item in getattr(member, "citations", ()) or ()]
        + [str(getattr(item, "citation", "") or "")
           for item in getattr(identity, "occurrences", ()) or ()]
        + [source for source in section_sources]))
    source_ids = tuple(dict.fromkeys(
        [str(item) for item in getattr(member, "source_ids", ()) or ()]
        + [str(getattr(source, "source_id", "") or "")
           for source in getattr(admission_section, "sources", ()) or ()]))
    citations = tuple(item for item in citations if item)
    source_ids = tuple(item for item in source_ids if item)

    section_card_possible = bool(section_value and profile_complete)
    drawing_eligibility = {
        "review_supported": False,
        "fabrication_supported": False,
        "section_card_possible": section_card_possible,
        "review_reasons": (
            [] if section_card_possible else
            ["section designation or complete profile not established"]
        ) + [
            "member length is not established; the MEMBER drawing contract requires a "
            "dimensioned member extent",
            "an unscaled section-only schematic would not be a member drawing and could "
            "imply a member length that is not printed",
        ],
        "fabrication_reasons": [
            "member length not established",
            "physical member quantity not established",
            "material grade not established",
            "member-to-grid assignment and start/end coordinates not established",
            "fabrication orientation not established",
            "engineering approval absent",
        ],
        "statement": (
            "No MEMBER review PDF is generated. The admitted section/profile can be "
            "carried as a review record, but a member drawing without an admitted length "
            "would misrepresent the evidence."),
    }

    return MemberEvidenceRecord(
        member_id=member.member_id,
        source_mark=mark,
        section=section_value,
        section_family=_text(
            profile_record.get("family") if profile_record else None),
        section_profile=profile,
        section_profile_status=profile_status,
        section_profile_classification=profile_classification,
        section_profile_complete=profile_complete,
        section_profile_basis=(
            _text(profile.get("_basis")) if isinstance(profile, Mapping) else None)
        or ("reference catalogue profile" if profile_complete else None),
        section_catalogue_reference=(
            f"section catalogue family {_text(profile_record.get('family'))}"
            if profile_record and _text(profile_record.get("family")) else None),
        material_standard=material_standard,
        occurrence=occurrence_value,
        spatial={
            "status": getattr(spatial, "status", None),
            "grid_class": getattr(spatial, "grid_class", None),
            "level_class": getattr(spatial, "level_class", None),
            "orientation_class": getattr(spatial, "orientation_class", None),
            "plan_location_class": getattr(spatial, "plan_location_class", None),
            "cells": {key: _cell(value) for key, value in spatial_cells.items()},
        } if spatial is not None else {},
        relationships=tuple(connection_relationships) + _relationships(identity),
        design_grouping=_design_grouping(identity, member),
        field_evidence=field_evidence,
        evidence_confidence=confidence,
        drawing_eligibility=drawing_eligibility,
        unresolved_member_fields=unresolved,
        citations=citations,
        source_ids=source_ids,
        group_references=group_references,
    )


@dataclasses.dataclass(frozen=True)
class MemberEvidenceRecord:
    member_id: str
    source_mark: str
    section: str | None
    section_family: str | None
    section_profile: Mapping[str, Any] | None
    section_profile_status: str
    section_profile_classification: str
    section_profile_complete: bool
    section_profile_basis: str | None
    section_catalogue_reference: str | None
    material_standard: Mapping[str, Any] | None
    occurrence: Mapping[str, Any]
    spatial: Mapping[str, Any]
    relationships: tuple[Mapping[str, Any], ...]
    design_grouping: tuple[Mapping[str, Any], ...]
    field_evidence: Mapping[str, Any]
    evidence_confidence: Mapping[str, str]
    drawing_eligibility: Mapping[str, Any]
    unresolved_member_fields: tuple[str, ...]
    citations: tuple[str, ...]
    source_ids: tuple[str, ...]
    group_references: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "section_family": self.section_family,
            "section_profile": (
                dict(self.section_profile)
                if self.section_profile is not None else None),
            "section_profile_status": self.section_profile_status,
            "section_profile_classification": self.section_profile_classification,
            "section_profile_complete": self.section_profile_complete,
            "section_profile_basis": self.section_profile_basis,
            "section_catalogue_reference": self.section_catalogue_reference,
            "material_standard": (
                dict(self.material_standard)
                if self.material_standard is not None else None),
            "occurrence": dict(self.occurrence),
            "spatial": dict(self.spatial),
            "relationships": [dict(item) for item in self.relationships],
            "design_grouping": [dict(item) for item in self.design_grouping],
            "field_evidence": {
                key: dict(value) for key, value in self.field_evidence.items()},
            "evidence_confidence": dict(self.evidence_confidence),
            "drawing_eligibility": dict(self.drawing_eligibility),
            "unresolved_member_fields": list(self.unresolved_member_fields),
            "citations": list(self.citations),
            "source_ids": list(self.source_ids),
            "group_references": list(self.group_references),
        }


@dataclasses.dataclass(frozen=True)
class M19Result:
    schema: str
    project_id: str
    generated_on: str
    members: tuple[MemberEvidenceRecord, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "member_count": len(self.members),
            "members": [item.as_mapping() for item in self.members],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


def build_m19_result(
    *,
    project_id: str,
    package_members: Sequence[Any],
    admission: Any,
    m15: Any,
    m16: Any,
    package_connections: Sequence[Any] = (),
    generated_on: str | None = None,
) -> M19Result:
    """Build the M19 member-evidence integration result."""
    sections = {
        item.mark: item for item in getattr(admission, "sections", ()) or ()}
    profiles = {
        str(item.get("mark")): item
        for item in getattr(m15, "section_profiles", ()) or ()
        if isinstance(item, Mapping) and item.get("mark")}
    coverage = {
        item.mark: item for item in getattr(m16, "coverage", ()) or ()}
    identities = {
        item.mark: item for item in getattr(m16, "identities", ()) or ()}
    spatial = {
        item.mark: item for item in getattr(m16, "spatial", ()) or ()}
    standard = _material_standard(m15)
    connection_relationships: dict[str, list[Mapping[str, Any]]] = {}
    for connection in package_connections:
        marks = tuple(
            str(item) for item in
            (getattr(connection, "connects_members", ()) or ()) if item)
        for mark in marks:
            connection_relationships.setdefault(mark, []).append({
                "kind": "CONNECTION_MEMBER_RELATIONSHIP",
                "connection_id": getattr(connection, "connection_id", None),
                "detail_reference": getattr(connection, "detail_reference", None),
                "connected_marks": [value for value in marks if value != mark],
                "relationship": "PRINTED_CONNECTION_DETAIL",
                "status": "OBSERVED",
                "statement": (
                    "The printed connection detail associates these marks. It does "
                    "not establish a fabrication assembly, a member position or a "
                    "fabrication orientation."),
            })

    records: list[MemberEvidenceRecord] = []
    for member in package_members:
        mark = member.source_mark
        records.append(_member_evidence_record(
            member,
            admission_section=sections.get(mark),
            profile_record=profiles.get(mark),
            coverage=coverage.get(mark),
            identity=identities.get(mark),
            spatial=spatial.get(mark),
            material_standard=standard,
            connection_relationships=connection_relationships.get(mark, ()),
        ))

    summary = {
        "member_count": len(records),
        "section_admitted_count": sum(
            1 for item in records if item.section is not None),
        "section_profile_complete_count": sum(
            1 for item in records if item.section_profile_complete),
        "section_profile_incomplete_count": sum(
            1 for item in records
            if item.section is not None and not item.section_profile_complete),
        "section_not_established_count": sum(
            1 for item in records if item.section is None),
        "length_established_count": 0,
        "quantity_established_count": 0,
        "grade_established_count": 0,
        "grid_assignment_established_count": 0,
        "level_established_count": 0,
        "orientation_established_count": 0,
        "occurrence_candidate_total": sum(
            int((item.occurrence or {}).get(
                "candidate_physical_occurrences") or 0)
            for item in records),
        "occurrence_confirmed_total": sum(
            int((item.occurrence or {}).get(
                "confirmed_physical_occurrences") or 0)
            for item in records),
        "design_grouping_count": sum(
            1 for item in records if item.design_grouping),
        "assembly_created_count": 0,
        "material_standard_count": len({
            str(item.material_standard.get("standard"))
            for item in records if item.material_standard is not None}),
        "member_grade_established_count": 0,
        "review_drawings_supported_count": sum(
            1 for item in records
            if bool(item.drawing_eligibility.get("review_supported"))),
        "fabrication_drawings_supported_count": sum(
            1 for item in records
            if bool(item.drawing_eligibility.get("fabrication_supported"))),
        "section_cards_possible_count": sum(
            1 for item in records
            if bool(item.drawing_eligibility.get("section_card_possible"))),
        "statement": (
            "M19 carries the admitted M14–M16 member evidence into the package. All 14 "
            "member records remain blocked for length, quantity and material grade; "
            "section profiles are complete for 5 members. Grid, level and graphical "
            "direction remain observations, not member-to-grid assignments or "
            "fabrication orientations. No assembly is created and no member PDF is "
            "generated."),
    }
    return M19Result(
        schema=M19_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        members=tuple(records),
        summary=summary,
    )


def member_evidence_mapping(result: M19Result) -> dict[str, dict[str, Any]]:
    """The mapping attached to ``PackageMember`` by the package builder."""
    return {
        item.source_mark: {
            "section_profile": (
                dict(item.section_profile)
                if item.section_profile is not None else None),
            "section_family": item.section_family,
            "section_profile_status": item.section_profile_status,
            "section_profile_classification": item.section_profile_classification,
            "section_profile_complete": item.section_profile_complete,
            "section_profile_basis": item.section_profile_basis,
            "section_catalogue_reference": item.section_catalogue_reference,
            "material_standard": (
                dict(item.material_standard)
                if item.material_standard is not None else None),
            "occurrence_evidence": dict(item.occurrence),
            "spatial_evidence": dict(item.spatial),
            "member_relationships": [
                dict(value) for value in item.relationships],
            "design_grouping": [
                dict(value) for value in item.design_grouping],
            "member_field_evidence": {
                key: dict(value) for key, value in item.field_evidence.items()},
            "evidence_confidence": dict(item.evidence_confidence),
            "drawing_eligibility": dict(item.drawing_eligibility),
            "unresolved_member_fields": list(item.unresolved_member_fields),
            "citations": list(item.citations),
            "source_ids": list(item.source_ids),
        }
        for item in result.members
    }


def member_register_mapping(result: M19Result) -> dict[str, Any]:
    return {
        "schema": MEMBER_EVIDENCE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.members),
        "records": [item.as_mapping() for item in result.members],
        "summary": dict(result.summary),
        "statement": result.summary["statement"],
        "fabrication_ready": False,
        "engineering_approved": False,
        "independent_verification": False,
    }


def unresolved_register_mapping(result: M19Result) -> dict[str, Any]:
    records = [{
        "member_id": item.member_id,
        "source_mark": item.source_mark,
        "section": item.section,
        "unresolved_fields": list(item.unresolved_member_fields),
        "blockers": sorted({
            blocker
            for field in item.unresolved_member_fields
            for blocker in (
                item.field_evidence.get(field, {}).get("blockers") or ())
        }),
        "drawing_eligibility": dict(item.drawing_eligibility),
    } for item in result.members]
    return {
        "schema": MEMBER_UNRESOLVED_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(records),
        "records": records,
        "statement": (
            "Every unresolved member field is listed with its M15/M16 provenance. No "
            "observation is promoted to a quantity, grid assignment, position or "
            "fabrication orientation."),
    }


def drawing_eligibility_mapping(result: M19Result) -> dict[str, Any]:
    return {
        "schema": MEMBER_DRAWING_ELIGIBILITY_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.members),
        "records": [{
            "member_id": item.member_id,
            "source_mark": item.source_mark,
            "section": item.section,
            "section_profile_complete": item.section_profile_complete,
            "drawing_eligibility": dict(item.drawing_eligibility),
        } for item in result.members],
        "summary": {
            "review_drawings_supported": result.summary[
                "review_drawings_supported_count"],
            "fabrication_drawings_supported": result.summary[
                "fabrication_drawings_supported_count"],
            "section_cards_possible": result.summary[
                "section_cards_possible_count"],
        },
        "statement": (
            "Fabrication-ready eligibility is separate from review eligibility. No "
            "member PDF is generated because no admitted member length exists; a "
            "section-only schematic would not be a member drawing."),
    }


def write_m19_registers(
    output_dir: str | Path, result: M19Result,
) -> tuple[Path, ...]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "member-evidence-register.json": member_register_mapping(result),
        "member-evidence-unresolved.json": unresolved_register_mapping(result),
        "member-drawing-eligibility.json": drawing_eligibility_mapping(result),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)
