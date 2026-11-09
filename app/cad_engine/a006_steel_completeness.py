"""A006 STEEL SCHEDULE COMPLETENESS — A READ-ONLY FIELD AUDIT.

WHAT THIS IS
============
A field-by-field audit of every row already admitted to the A006 steel-readiness
projection. It does not extract, infer or add engineering values. It asks, for each
field, whether the admitted design observations state it, agree on it, conflict, or say
nothing, and it preserves the citation that supports every populated value.

WHY IT IS SEPARATE FROM THE READINESS PROJECTION
================================================
`a006_steel_schedule_readiness` answers "which candidates are steel rows?". This module
audits "how complete is each admitted row, and on what evidence?". It consumes the
existing candidate and readiness structures; it does not build a second schedule,
register, candidate list or readiness projection.

RULES
=====
  * A value is EXPLICITLY_STATED when one admitted observation states it.
  * It is SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS when two or more distinct admitted
    observations state the same value.
  * It is CONFLICTING when the observations disagree or the existing projection already
    flags the field as conflicting/ambiguous.
  * It is NOT_STATED when no admitted observation states it.
  * NOT_APPLICABLE is available, but is not used here: every audited field applies to
    every steel-readiness row. A missing value is NOT_STATED, not inapplicable.

A dimension printed on a connection detail is NOT a member length. A detail/connection
reference is NOT connection geometry. Neither is promoted into a populated field.
Fabrication/comparison drawings are never read.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.a006_design_schedule_candidate import (
    DesignMemberScheduleCandidate,
    DesignMemberScheduleCandidates,
)
from app.cad_engine.a006_steel_schedule_readiness import (
    SteelScheduleReadiness,
    SteelScheduleReadinessRow,
)

__all__ = [
    "COMPLETENESS_SCHEMA",
    "FIELD_SECTION",
    "FIELD_MEMBER_TYPE",
    "FIELD_LENGTH",
    "FIELD_QUANTITY",
    "FIELD_GRADE",
    "FIELD_GRID_LOCATION",
    "FIELD_DETAIL_CONNECTION_REFERENCE",
    "FIELD_CONNECTION_GEOMETRY",
    "FIELD_ASSEMBLY_REFERENCE",
    "FIELD_A006_MEMBERSHIP",
    "COMPLETENESS_FIELDS",
    "STATE_EXPLICITLY_STATED",
    "STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS",
    "STATE_CONFLICTING",
    "STATE_NOT_STATED",
    "STATE_NOT_APPLICABLE",
    "COMPLETENESS_STATES",
    "FieldCompleteness",
    "SteelRowCompleteness",
    "SteelScheduleCompleteness",
    "build_steel_row_completeness",
    "build_steel_schedule_completeness",
]

COMPLETENESS_SCHEMA = "steelspec-a006-steel-schedule-completeness-1"

FIELD_SECTION = "section"
FIELD_MEMBER_TYPE = "member_type"
FIELD_LENGTH = "length_mm"
FIELD_QUANTITY = "quantity"
FIELD_GRADE = "grade"
FIELD_GRID_LOCATION = "grid_location"
FIELD_DETAIL_CONNECTION_REFERENCE = "detail_connection_reference"
FIELD_CONNECTION_GEOMETRY = "connection_geometry"
FIELD_ASSEMBLY_REFERENCE = "assembly_reference"
FIELD_A006_MEMBERSHIP = "a006_membership"

COMPLETENESS_FIELDS = (
    FIELD_SECTION,
    FIELD_MEMBER_TYPE,
    FIELD_LENGTH,
    FIELD_QUANTITY,
    FIELD_GRADE,
    FIELD_GRID_LOCATION,
    FIELD_DETAIL_CONNECTION_REFERENCE,
    FIELD_CONNECTION_GEOMETRY,
    FIELD_ASSEMBLY_REFERENCE,
    FIELD_A006_MEMBERSHIP,
)

STATE_EXPLICITLY_STATED = "EXPLICITLY_STATED"
STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS = (
    "SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS")
STATE_CONFLICTING = "CONFLICTING"
STATE_NOT_STATED = "NOT_STATED"
STATE_NOT_APPLICABLE = "NOT_APPLICABLE"

COMPLETENESS_STATES = (
    STATE_EXPLICITLY_STATED,
    STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS,
    STATE_CONFLICTING,
    STATE_NOT_STATED,
    STATE_NOT_APPLICABLE,
)


@dataclasses.dataclass(frozen=True)
class FieldCompleteness:
    """One field of one steel row, with its evidence and a single completeness state."""
    field: str
    state: str
    value: Any
    observations: tuple[dict[str, Any], ...]
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "state": self.state,
            "value": self.value,
            "observations": [dict(item) for item in self.observations],
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class SteelRowCompleteness:
    """The complete field audit of one already-admitted steel-readiness row."""
    mark: str
    section: str
    member_type: str | None
    readiness_state: str
    fields: tuple[FieldCompleteness, ...]

    def field(self, name: str) -> FieldCompleteness:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "member_type": self.member_type,
            "readiness_state": self.readiness_state,
            "fields": [item.as_mapping() for item in self.fields],
        }


@dataclasses.dataclass(frozen=True)
class SteelScheduleCompleteness:
    """The completeness matrix for the entire current steel-readiness projection."""
    project_id: str
    rows: tuple[SteelRowCompleteness, ...]
    generation_fingerprint: str | None
    notes: tuple[str, ...]

    def _state_counts(self) -> dict[str, dict[str, int]]:
        counts: dict[str, dict[str, int]] = {}
        for field in COMPLETENESS_FIELDS:
            counts[field] = {state: 0 for state in COMPLETENESS_STATES}
        for row in self.rows:
            for item in row.fields:
                counts[item.field][item.state] += 1
        return counts

    def _state_totals(self) -> dict[str, int]:
        totals = {state: 0 for state in COMPLETENESS_STATES}
        for row in self.rows:
            for item in row.fields:
                totals[item.state] += 1
        return totals

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": COMPLETENESS_SCHEMA,
            "project_id": self.project_id,
            "generation_fingerprint": self.generation_fingerprint,
            "design_generation_impact": "NONE",
            "fabrication_ready": False,
            "independent_verification": False,
            "engineering_approved": False,
            "row_count": len(self.rows),
            "field_names": list(COMPLETENESS_FIELDS),
            "state_counts": self._state_counts(),
            "state_totals": self._state_totals(),
            "rows": [row.as_mapping() for row in self.rows],
            "notes": list(self.notes),
        }


def _observation(
    *,
    citation: str | None,
    drawing_number: str | None,
    revision: str | None,
    page_number: int | None,
    value: Any,
    classification: str | None,
    note: str | None = None,
    reference_kind: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "citation": citation,
        "drawing_number": drawing_number,
        "revision": revision,
        "page_number": page_number,
        "value": value,
        "classification": classification,
        "note": note,
        "reference_kind": reference_kind,
    }
    if kind is not None:
        item["kind"] = kind
    return item


def _field_observations(
    candidate: DesignMemberScheduleCandidate,
    field: str,
    *,
    value: Any = None,
) -> tuple[dict[str, Any], ...]:
    items: list[dict[str, Any]] = []
    for observation in candidate.field_observations:
        if observation.get("field") != field or not observation.get("active", True):
            continue
        if value is not None and observation.get("value") != value:
            continue
        items.append(_observation(
            citation=observation.get("citation"),
            drawing_number=observation.get("drawing_number"),
            revision=observation.get("revision"),
            page_number=observation.get("page_number"),
            value=observation.get("value"),
            classification=observation.get("classification"),
            note=observation.get("note"),
            reference_kind=observation.get("reference_kind"),
        ))
    return tuple(items)


def _distinct(values: Sequence[Any]) -> tuple[Any, ...]:
    seen: list[Any] = []
    for value in values:
        if value is None:
            continue
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _distinct_citations(observations: Sequence[Mapping[str, Any]]) -> set[str]:
    return {
        str(item["citation"]) for item in observations
        if item.get("citation")
    }


def _stated_state(observations: Sequence[Mapping[str, Any]]) -> str:
    if len(_distinct_citations(observations)) >= 2:
        return STATE_SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS
    return STATE_EXPLICITLY_STATED


def _section_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = tuple(_observation(
        citation=source.citation,
        drawing_number=source.drawing_number,
        revision=source.revision,
        page_number=source.page_number,
        value=candidate.section,
        classification="MEMBER_SCHEDULE_READING",
        note="Section printed in the member schedule.",
    ) for source in candidate.sources)
    if not observations:
        return FieldCompleteness(
            field=FIELD_SECTION, state=STATE_NOT_STATED, value=None,
            observations=(), note="No admitted source observation states the section.")
    return FieldCompleteness(
        field=FIELD_SECTION,
        state=_stated_state(observations),
        value=candidate.section,
        observations=observations,
        note=(f"The section is stated by {len(_distinct_citations(observations))} "
              "distinct admitted source observation(s)."),
    )


def _member_type_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = _field_observations(candidate, FIELD_MEMBER_TYPE)
    values = _distinct([item["value"] for item in observations])
    if "member_type" in candidate.conflicting_evidence or len(values) > 1:
        return FieldCompleteness(
            field=FIELD_MEMBER_TYPE, state=STATE_CONFLICTING, value=None,
            observations=observations,
            note="The admitted observations disagree on the member type; no type is chosen.")
    if not values:
        return FieldCompleteness(
            field=FIELD_MEMBER_TYPE, state=STATE_NOT_STATED, value=None,
            observations=observations,
            note="No admitted source observation states the member type.")
    value = values[0]
    matching = tuple(item for item in observations if item["value"] == value)
    return FieldCompleteness(
        field=FIELD_MEMBER_TYPE, state=_stated_state(matching), value=value,
        observations=matching,
        note=f"The member type is stated by {len(_distinct_citations(matching))} "
             "distinct admitted source observation(s).",
    )


def _length_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = _field_observations(candidate, FIELD_LENGTH)
    dimensions = _field_observations(candidate, "stated_dimensions")
    if candidate.length_mm is None:
        dimension_note = ""
        if dimensions:
            dimension_note = (
                " The admitted detail dimension(s) "
                f"{[item['value'] for item in dimensions]!r} are dimensions, not a member "
                "length, and are not substituted.")
        dimension_observations = tuple(dict(item, kind="DIMENSION_NOT_MEMBER_LENGTH")
                                       for item in dimensions)
        return FieldCompleteness(
            field=FIELD_LENGTH, state=STATE_NOT_STATED, value=None,
            observations=observations + dimension_observations,
            note=("No member length is stated in the admitted schedule/detail "
                  "observations." + dimension_note))
    value = candidate.length_mm
    matching = tuple(item for item in observations if item["value"] == value)
    return FieldCompleteness(
        field=FIELD_LENGTH, state=_stated_state(matching), value=value,
        observations=matching,
        note="The member length is stated by the admitted source observation(s).",
    )


def _quantity_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = _field_observations(candidate, FIELD_QUANTITY)
    if candidate.quantity is None:
        return FieldCompleteness(
            field=FIELD_QUANTITY, state=STATE_NOT_STATED, value=None,
            observations=observations,
            note="No quantity is stated in the admitted member schedule.")
    value = candidate.quantity
    matching = tuple(item for item in observations if item["value"] == value)
    return FieldCompleteness(
        field=FIELD_QUANTITY, state=_stated_state(matching), value=value,
        observations=matching,
        note="The quantity is stated by the admitted source observation(s).",
    )


def _grade_field() -> FieldCompleteness:
    return FieldCompleteness(
        field=FIELD_GRADE, state=STATE_NOT_STATED, value=None, observations=(),
        note=("No steel grade/material specification is stated in the admitted "
              "schedule/detail observations. A timber SG8 token is not a steel grade."),
    )


def _location_observation(item: Mapping[str, Any]) -> dict[str, Any]:
    source = item.get("source") or {}
    return {
        "citation": source.get("citation"),
        "drawing_number": source.get("drawing_number"),
        "revision": source.get("revision"),
        "page_number": source.get("page_number"),
        "value": item.get("grid_reference"),
        "classification": item.get("status"),
        "kind": item.get("kind"),
        "relationship": item.get("relationship"),
        "level_context": item.get("level_context"),
        "detail_reference": item.get("detail_reference"),
        "note": item.get("note"),
    }


def _grid_location_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    location = tuple(_location_observation(item) for item in candidate.location_evidence)
    grid_items = tuple(item for item in location
                       if item.get("kind") == "GRID_REFERENCE")
    if (candidate.grid_reference_state in ("AMBIGUOUS", "CONFLICTING")
            or candidate.location_ambiguous):
        return FieldCompleteness(
            field=FIELD_GRID_LOCATION, state=STATE_CONFLICTING, value=None,
            observations=location,
            note=("Member labels/levels exist, but no member-to-grid statement names the "
                  "member; no grid reference is inferred."))
    if candidate.grid_reference is not None:
        matching = tuple(item for item in grid_items
                         if item.get("value") == candidate.grid_reference)
        return FieldCompleteness(
            field=FIELD_GRID_LOCATION, state=_stated_state(matching),
            value=candidate.grid_reference, observations=matching,
            note="A member-to-grid statement states the grid reference.")
    if location:
        return FieldCompleteness(
            field=FIELD_GRID_LOCATION, state=STATE_NOT_STATED, value=None,
            observations=location,
            note=("Member labels/levels exist, but no grid reference is stated for the "
                  "member."))
    return FieldCompleteness(
        field=FIELD_GRID_LOCATION, state=STATE_NOT_STATED, value=None,
        observations=(),
        note="No location or grid evidence is stated.")


def _detail_connection_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = _field_observations(candidate, "detail_reference")
    values = _distinct([item["value"] for item in observations])
    refs = list(candidate.connection_references)
    if "detail_reference" in candidate.conflicting_evidence or len(values) > 1:
        return FieldCompleteness(
            field=FIELD_DETAIL_CONNECTION_REFERENCE, state=STATE_CONFLICTING,
            value={"detail_reference": None, "connection_references": refs},
            observations=observations,
            note=("The admitted observations disagree on the detail reference; no reference "
                  "is chosen. A detail reference is not connection geometry."))
    if not values:
        return FieldCompleteness(
            field=FIELD_DETAIL_CONNECTION_REFERENCE, state=STATE_NOT_STATED,
            value=None, observations=observations,
            note="No detail or connection reference is stated.")
    value = values[0]
    matching = tuple(item for item in observations if item["value"] == value)
    return FieldCompleteness(
        field=FIELD_DETAIL_CONNECTION_REFERENCE, state=_stated_state(matching),
        value={"detail_reference": value, "connection_references": refs},
        observations=matching,
        note=("The detail/connection reference is stated. A detail reference is not "
              "connection geometry."))


def _connection_geometry_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    refs = list(candidate.connection_references)
    if candidate.detail_reference and candidate.detail_reference not in refs:
        refs.append(candidate.detail_reference)
    suffix = (f" The row carries reference(s) {refs!r}; a reference is not geometry."
              if refs else "")
    return FieldCompleteness(
        field=FIELD_CONNECTION_GEOMETRY, state=STATE_NOT_STATED, value=None,
        observations=(),
        note=("No connection geometry is stated. Dimensions shown on a connection detail "
              "are not a member length or a complete connection model." + suffix),
    )


def _assembly_reference_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    observations = _field_observations(candidate, "assembly_reference")
    values = _distinct([item["value"] for item in observations])
    if ("assembly_reference" in candidate.conflicting_evidence
            or len(values) > 1):
        return FieldCompleteness(
            field=FIELD_ASSEMBLY_REFERENCE, state=STATE_CONFLICTING, value=None,
            observations=observations,
            note="The admitted observations disagree on the assembly reference.")
    if not values:
        return FieldCompleteness(
            field=FIELD_ASSEMBLY_REFERENCE, state=STATE_NOT_STATED, value=None,
            observations=observations,
            note="No design source states an assembly reference.")
    value = values[0]
    matching = tuple(item for item in observations if item["value"] == value)
    return FieldCompleteness(
        field=FIELD_ASSEMBLY_REFERENCE, state=_stated_state(matching), value=value,
        observations=matching,
        note="An assembly reference is stated by the admitted source observation(s).")


def _a006_membership_field(
    candidate: DesignMemberScheduleCandidate,
) -> FieldCompleteness:
    status = candidate.a006_membership_status
    basis = candidate.a006_membership_basis
    observations = _field_observations(candidate, "assembly_reference")
    value = {"status": status, "basis": basis}
    if status == "ASSERTED_BY_SOURCE":
        matching = tuple(item for item in observations if item["value"] == "A006")
        return FieldCompleteness(
            field=FIELD_A006_MEMBERSHIP, state=_stated_state(matching),
            value=value, observations=matching,
            note="A design source explicitly states A006 as the assembly.")
    if basis == "CONFLICTING_SOURCE_STATEMENT":
        return FieldCompleteness(
            field=FIELD_A006_MEMBERSHIP, state=STATE_CONFLICTING, value=value,
            observations=observations,
            note="The admitted observations conflict on the assembly; A006 is not asserted.")
    return FieldCompleteness(
        field=FIELD_A006_MEMBERSHIP, state=STATE_NOT_STATED, value=value,
        observations=observations,
        note=("No admitted design source states A006 as the assembly; A006 membership is "
              "NOT_ASSERTED."))


def build_steel_row_completeness(
    candidate: DesignMemberScheduleCandidate,
    readiness_row: SteelScheduleReadinessRow,
) -> SteelRowCompleteness:
    """Audit one candidate against its already-built readiness row."""
    if not isinstance(candidate, DesignMemberScheduleCandidate):
        raise TypeError("candidate must be a DesignMemberScheduleCandidate.")
    if not isinstance(readiness_row, SteelScheduleReadinessRow):
        raise TypeError("readiness_row must be a SteelScheduleReadinessRow.")
    if candidate.mark != readiness_row.mark:
        raise ValueError("candidate and readiness row must name the same mark.")
    fields = (
        _section_field(candidate),
        _member_type_field(candidate),
        _length_field(candidate),
        _quantity_field(candidate),
        _grade_field(),
        _grid_location_field(candidate),
        _detail_connection_field(candidate),
        _connection_geometry_field(candidate),
        _assembly_reference_field(candidate),
        _a006_membership_field(candidate),
    )
    return SteelRowCompleteness(
        mark=candidate.mark,
        section=candidate.section,
        member_type=candidate.member_type,
        readiness_state=readiness_row.readiness_state,
        fields=fields,
    )


def build_steel_schedule_completeness(
    candidates: DesignMemberScheduleCandidates,
    readiness: SteelScheduleReadiness,
) -> SteelScheduleCompleteness:
    """Audit every already-admitted steel-readiness row; add no values and no rows."""
    if not isinstance(candidates, DesignMemberScheduleCandidates):
        raise TypeError("candidates must be a DesignMemberScheduleCandidates.")
    if not isinstance(readiness, SteelScheduleReadiness):
        raise TypeError("readiness must be a SteelScheduleReadiness.")
    by_mark = {row.mark: row for row in candidates.rows}
    missing = [row.mark for row in readiness.rows if row.mark not in by_mark]
    if missing:
        raise ValueError(
            f"readiness row(s) {missing!r} have no candidate row; the completeness audit "
            "only reflects the existing candidate projection.")
    rows = tuple(
        build_steel_row_completeness(by_mark[row.mark], row)
        for row in readiness.rows
    )
    return SteelScheduleCompleteness(
        project_id=readiness.project_id,
        rows=rows,
        generation_fingerprint=readiness.generation_fingerprint,
        notes=(
            "Read-only completeness audit of the existing steel-readiness rows. It adds no "
            "member, dimension, length, quantity, grade, grid, connection or assembly value.",
            "A field is SUPPORTED_BY_MULTIPLE_SOURCE_OBSERVATIONS only when two or more "
            "distinct admitted observations state the same value.",
            "A dimension printed on a connection detail is not a member length. A "
            "detail/connection reference is not connection geometry.",
            "NOT_APPLICABLE is not used: every audited field applies to every steel row. A "
            "missing value is NOT_STATED, not inapplicable.",
            "Design-source observations only. Fabrication/comparison drawings are never read.",
        ),
    )
