"""M32 — member geometry and spatial association engine.

WHAT THIS IS
============
A reusable, pure engine that reconstructs every member property the admitted design evidence
supports, and explicitly isolates every property it does not.  It consumes:

    * the M30 grid-coordinate model (explicit dimension chain -> grid coordinates);
    * member location observations (labels, explicit grid references, detail callouts);
    * M16 spatial observations (printed member label + adjacent printed grid lines);
    * member detail associations;
    * the existing member schedule/register rows;
    * M31 canonical field statuses.

It produces, for each member, a field-by-field association with status, value, source,
calculation and limitation.

THE HARD RULES
==============
1. An explicit member-to-grid statement is required for a FACT grid assignment.  Adjacent
   printed grid lines and a printed member label are an INFERENCE, never a FACT or DERIVED
   assignment.
2. A plan-level grid dimension chain is NOT a member length.  A grid-band span is NOT a
   member length.  Only an explicit member length or a complete member-assigned dimension
   chain can establish a length.
3. Start/end coordinates require an established grid assignment AND an established length.
4. Grid elevation, floor level, member top level, member bottom level and member centreline
   elevation are different fields.  A plan-level FFL note is floor-level context only.
5. Graphical label direction is NOT fabrication orientation.
6. Repeated plan appearances are candidate occurrences, not a physical quantity.
7. Missing or conflicting evidence stays visible; it is never resolved by proximity, pixel
   scaling, section similarity or a neighbouring value.

The engine is stdlib-only and performs no I/O.  The caller supplies the admitted observations.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    validate_status,
)

__all__ = [
    "ASSOCIATION_SCHEMA",
    "FieldAssociation",
    "MemberSpatialAssociation",
    "build_member_spatial_association",
    "build_all_member_associations",
    "build_association_register",
    "build_association_schedule",
    "association_summary",
    "member_geometry_complete",
]

ASSOCIATION_SCHEMA = "steelspec-member-spatial-association-1"
_BAND_PAIR = re.compile(r"\b([A-Z])-([A-Z])\b")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _positive(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value > 0 else None


def _source(observation: Mapping[str, Any]) -> dict[str, Any] | None:
    source = observation.get("source")
    return dict(source) if isinstance(source, Mapping) else None


def _citation(observation: Mapping[str, Any]) -> str | None:
    source = _source(observation)
    return _text((source or {}).get("citation"))


def _status(value: str) -> str:
    return validate_status(value)


@dataclasses.dataclass(frozen=True)
class FieldAssociation:
    """One member field: status, value, provenance, calculation and limitation."""

    field: str
    status: str
    value: Any = None
    unit: str | None = None
    source: Mapping[str, Any] | None = None
    calculation: str | None = None
    limitation: str | None = None
    candidates: tuple[Mapping[str, Any], ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        validate_status(self.status)

    @property
    def established(self) -> bool:
        return self.status in (FACT, DERIVED)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "status": self.status,
            "established": self.established,
            "value": self.value,
            "unit": self.unit,
            "source": dict(self.source) if self.source else None,
            "calculation": self.calculation,
            "limitation": self.limitation,
            "candidates": [dict(item) for item in self.candidates],
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class MemberSpatialAssociation:
    member_id: str
    source_mark: str
    section: str | None
    member_type: str | None
    section_status: str
    member_type_status: str
    section_profile: FieldAssociation
    length: FieldAssociation
    grid_association: FieldAssociation
    start_position: FieldAssociation
    end_position: FieldAssociation
    grid_elevation: FieldAssociation
    floor_level_context: FieldAssociation
    member_top_level: FieldAssociation
    member_bottom_level: FieldAssociation
    member_centreline_elevation: FieldAssociation
    graphical_direction: FieldAssociation
    fabrication_orientation: FieldAssociation
    quantity: FieldAssociation
    detail_reference: FieldAssociation
    grade: FieldAssociation
    unresolved_fields: tuple[str, ...]
    evidence: tuple[Mapping[str, Any], ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": ASSOCIATION_SCHEMA,
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "section": self.section,
            "member_type": self.member_type,
            "section_status": self.section_status,
            "member_type_status": self.member_type_status,
            "section_profile": self.section_profile.as_mapping(),
            "length": self.length.as_mapping(),
            "grid_association": self.grid_association.as_mapping(),
            "start_position": self.start_position.as_mapping(),
            "end_position": self.end_position.as_mapping(),
            "grid_elevation": self.grid_elevation.as_mapping(),
            "floor_level_context": self.floor_level_context.as_mapping(),
            "member_top_level": self.member_top_level.as_mapping(),
            "member_bottom_level": self.member_bottom_level.as_mapping(),
            "member_centreline_elevation": (
                self.member_centreline_elevation.as_mapping()),
            "graphical_direction": self.graphical_direction.as_mapping(),
            "fabrication_orientation": (
                self.fabrication_orientation.as_mapping()),
            "quantity": self.quantity.as_mapping(),
            "detail_reference": self.detail_reference.as_mapping(),
            "grade": self.grade.as_mapping(),
            "unresolved_fields": list(self.unresolved_fields),
            "evidence": [dict(item) for item in self.evidence],
            "statement": self.statement,
        }


# ======================================================================================
# Grid model and band arithmetic
# ======================================================================================
def _grid_coordinates(grid_model: Mapping[str, Any] | None) -> dict[str, float]:
    if not isinstance(grid_model, Mapping):
        return {}
    axes = grid_model.get("axes")
    if not isinstance(axes, list) or not axes:
        return {}
    axis = axes[0]
    if not isinstance(axis, Mapping):
        return {}
    values: dict[str, float] = {}
    for item in axis.get("grid_coordinates") or ():
        if not isinstance(item, Mapping):
            continue
        grid = _text(item.get("grid"))
        coordinate = item.get("coordinate_mm")
        if grid and isinstance(coordinate, (int, float)) and not isinstance(
                coordinate, bool):
            values[grid] = float(coordinate)
    return values


def _band_spans(
    band: str | None, coordinates: Mapping[str, float],
) -> tuple[Mapping[str, Any], ...]:
    """Derive simple grid-band spans from the explicit grid coordinates.

    A grid-band span is a grid arithmetic result, NOT a member length.  Compound or
    non-adjacent bands are returned with no span.
    """
    text = _text(band)
    if not text:
        return ()
    pairs: list[tuple[str, str]] = []
    for match in _BAND_PAIR.finditer(text):
        pairs.append((match.group(1), match.group(2)))
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for left, right in pairs:
        key = (left, right)
        if key in seen:
            continue
        seen.add(key)
        if left in coordinates and right in coordinates:
            span = abs(coordinates[right] - coordinates[left])
            results.append({
                "from_grid": left,
                "to_grid": right,
                "span_mm": span,
                "calculation": (
                    f"{right} {coordinates[right]:g} - "
                    f"{left} {coordinates[left]:g} = {span:g} mm"),
                "statement": (
                    "Grid-band span from explicit grid coordinates. It is not a "
                    "member length."),
            })
        else:
            results.append({
                "from_grid": left,
                "to_grid": right,
                "span_mm": None,
                "calculation": None,
                "statement": (
                    f"Grid {left} and/or {right} is not on the admitted C-K "
                    "coordinate axis; no span is derived."),
            })
    return tuple(results)


# ======================================================================================
# Observation helpers
# ======================================================================================
def _for_mark(
    observations: Sequence[Mapping[str, Any]], mark: str,
) -> tuple[Mapping[str, Any], ...]:
    return tuple(
        item for item in observations
        if isinstance(item, Mapping) and item.get("mark") == mark)


def _location_observations(
    observations: Sequence[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    return tuple(item for item in observations if isinstance(item, Mapping))


def _explicit_grid_values(
    observations: Sequence[Mapping[str, Any]],
) -> tuple[str, ...]:
    values = {
        _text(item.get("grid_reference"))
        for item in observations
        if item.get("kind") == "GRID_REFERENCE"
        and _text(item.get("grid_reference"))}
    return tuple(sorted(value for value in values if value))


def _member_to_grid_items(
    observations: Sequence[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    return tuple(
        item for item in observations
        if item.get("kind") == "MEMBER_TO_GRID"
        and _text(item.get("start_grid")) and _text(item.get("end_grid")))


def _spatial_candidates(
    observations: Sequence[Mapping[str, Any]],
    coordinates: Mapping[str, float],
) -> tuple[Mapping[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for item in observations:
        if item.get("kind") != "PLAN_LABEL_GRAPHICAL":
            continue
        band = _text(item.get("grid_band"))
        rows.append({
            "grid_band": band,
            "adjacent_gridlines": list(item.get("adjacent_gridlines") or ()),
            "graphical_direction": _text(item.get("graphical_direction")),
            "confidence": _text(item.get("confidence")),
            "citation": _citation(item),
            "note": _text(item.get("note")),
            "band_spans": [dict(span) for span in _band_spans(
                band, coordinates)],
        })
    return tuple(rows)


def _grid_association(
    mark: str,
    location: Sequence[Mapping[str, Any]],
    spatial: Sequence[Mapping[str, Any]],
    coordinates: Mapping[str, float],
) -> FieldAssociation:
    member_to_grid = _member_to_grid_items(location)
    if member_to_grid:
        keys = {
            (_text(item.get("start_grid")), _text(item.get("end_grid")),
             _text(item.get("axis")))
            for item in member_to_grid}
        if len(keys) == 1:
            start_grid, end_grid, axis = next(iter(keys))
            explicit_reference = _explicit_grid_values(location)
            printed_band = _text(member_to_grid[0].get("grid_reference"))
            if explicit_reference and printed_band not in explicit_reference:
                return FieldAssociation(
                    field="grid_association", status=CONFLICTED, value=None,
                    candidates=tuple(
                        {"grid_reference": value}
                        for value in explicit_reference),
                    limitation=(
                        "The explicit member-to-grid statement and the printed "
                        "grid reference disagree; no assignment is chosen."))
            start_coordinate = coordinates.get(start_grid or "")
            end_coordinate = coordinates.get(end_grid or "")
            value = {
                "start_grid": start_grid,
                "end_grid": end_grid,
                "axis": axis,
                "start_coordinate_mm": start_coordinate,
                "end_coordinate_mm": end_coordinate,
                "grid_reference": printed_band,
            }
            return FieldAssociation(
                field="grid_association", status=FACT, value=value,
                source=_source(member_to_grid[0]),
                calculation=(
                    f"{start_grid} coordinate {start_coordinate:g} mm; "
                    f"{end_grid} coordinate {end_coordinate:g} mm"
                    if start_coordinate is not None
                    and end_coordinate is not None else None),
                limitation=(
                    None if start_coordinate is not None
                    and end_coordinate is not None else
                    "One or both stated grids are not on the admitted coordinate "
                    "axis; start/end coordinates cannot be derived."),
                note="Explicit printed member-to-grid statement.")
        return FieldAssociation(
            field="grid_association", status=CONFLICTED, value=None,
            candidates=tuple(
                {"start_grid": item.get("start_grid"),
                 "end_grid": item.get("end_grid"),
                 "axis": item.get("axis"),
                 "citation": _citation(item)}
                for item in member_to_grid),
            limitation=(
                "More than one explicit member-to-grid statement disagrees; no "
                "assignment is chosen."))
    explicit = _explicit_grid_values(location)
    if explicit:
        if len(explicit) == 1:
            item = next(
                item for item in location
                if item.get("kind") == "GRID_REFERENCE"
                and item.get("grid_reference") == explicit[0])
            return FieldAssociation(
                field="grid_association", status=FACT, value=explicit[0],
                source=_source(item),
                note="Explicit printed member-to-grid statement.")
        return FieldAssociation(
            field="grid_association", status=CONFLICTED, value=None,
            candidates=tuple({"grid_reference": value} for value in explicit),
            limitation=(
                "The admitted observations print more than one member-to-grid "
                "reference; no single reference is chosen."),
            note="Explicit member-to-grid observations disagree.")
    candidates = _spatial_candidates(spatial, coordinates)
    if candidates:
        bands = {item.get("grid_band") for item in candidates if item.get("grid_band")}
        status = INFERENCE if len(bands) <= 1 else CONFLICTED
        source = (
            _source(spatial[0]) if spatial else None)
        limitation = (
            "Graphical printed-label/grid-bubble reading only; no printed "
            "member-to-grid statement. Not used as a grid reference, length or "
            "position.")
        if status == CONFLICTED:
            limitation = (
                "The printed member label appears in more than one grid band; no "
                "single grid band is chosen. Graphical reading only, not a "
                "member-to-grid statement.")
        return FieldAssociation(
            field="grid_association", status=status, value=None,
            source=source, candidates=candidates, limitation=limitation,
            note="Candidate grid bands recorded with their printed sources.")
    # An explicit GRID_REFERENCE observation with a null value is an examined absence.
    if any(item.get("kind") == "GRID_REFERENCE" for item in location):
        source = next(
            (_source(item) for item in location
             if item.get("kind") == "GRID_REFERENCE"), None)
        return FieldAssociation(
            field="grid_association", status=NOT_ESTABLISHED, value=None,
            source=source,
            limitation=(
                "Grid lines are printed, but no member-to-grid statement names "
                "this member. No grid reference is inferred from proximity."))
    return FieldAssociation(
        field="grid_association", status=NOT_ESTABLISHED, value=None,
        limitation=(
            "No printed member-to-grid statement, grid-band observation or "
            "grid reference is available."))


def _profile_association(member: Mapping[str, Any]) -> FieldAssociation:
    status = _text(member.get("section_profile_status")) or NOT_ESTABLISHED
    profile = member.get("section_profile")
    if status in ("A_RECOVERED_ADMITTED", "COMPLETE"):
        mapped = (
            DERIVED if member.get("section_profile_classification") == DERIVED
            else FACT)
    elif status in ("B_FOUND_UNRESOLVED", "PARTIAL"):
        mapped = UNRESOLVED
    else:
        mapped = NOT_ESTABLISHED
    return FieldAssociation(
        field="section_profile", status=mapped, value=profile,
        source=None,
        limitation=(
            None if mapped in (FACT, DERIVED) else
            "The admitted evidence does not provide a complete section profile."),
        note=f"Existing section-profile status: {status}.")


def _length_association(
    member: Mapping[str, Any],
    register_row: Mapping[str, Any] | None,
    geometry_observations: Sequence[Mapping[str, Any]],
    grid_association: FieldAssociation,
) -> FieldAssociation:
    explicit = _positive(member.get("length_mm"))
    if explicit is None and register_row is not None:
        explicit = _positive(register_row.get("length_mm"))
    if explicit is not None:
        return FieldAssociation(
            field="length", status=FACT, value=explicit, unit="mm",
            source=None, note="Explicit member length.")
    mark = _text(member.get("source_mark"))
    for observation in geometry_observations:
        if observation.get("mark") != mark:
            continue
        if observation.get("kind") == "DIMENSION_CHAIN" and observation.get(
                "complete"):
            segments = observation.get("segments_mm") or ()
            total = sum(
                value for value in segments
                if isinstance(value, (int, float)) and not isinstance(value, bool))
            if total > 0:
                return FieldAssociation(
                    field="length", status=DERIVED, value=total, unit="mm",
                    source=_source(observation),
                    calculation=(
                        " + ".join(f"{value:g}" for value in segments)
                        + f" = {total:g} mm"),
                    note="Complete member-assigned dimension chain.")
    candidates = []
    for observation in geometry_observations:
        if observation.get("kind") == "DIMENSION_CHAIN":
            candidates.append({
                "observation_id": observation.get("observation_id"),
                "axis": observation.get("axis"),
                "segments_mm": list(observation.get("segments_mm") or ()),
                "complete": observation.get("complete"),
                "citation": _citation(observation),
                "note": _text(observation.get("note")),
            })
    band_candidates = [
        candidate for candidate in grid_association.candidates
        if candidate.get("band_spans")]
    return FieldAssociation(
        field="length", status=NOT_ESTABLISHED, value=None, unit="mm",
        candidates=tuple(candidates + band_candidates),
        limitation=(
            "No explicit member length or complete member-assigned dimension chain "
            "is printed. A plan-level grid chain and a grid-band span are grid "
            "arithmetic, not member lengths."),
        note="Length is not derived from a grid span or graphical band.")


def _position_association(
    field: str, grid_association: FieldAssociation, length: FieldAssociation,
    *, end: bool, coordinates: Mapping[str, float],
) -> FieldAssociation:
    if not grid_association.established or not length.established:
        return FieldAssociation(
            field=field, status=NOT_ESTABLISHED, value=None,
            limitation=(
                "Start/end position requires an established member-to-grid "
                "assignment and an established member length; one or both are "
                "not available."))
    value = grid_association.value
    if not isinstance(value, Mapping) or not value.get("start_grid") or not value.get(
            "end_grid"):
        return FieldAssociation(
            field=field, status=NOT_ESTABLISHED, value=None,
            limitation=(
                "A grid reference and length exist, but no explicit member "
                "start/end grid statement is present. Position is not inferred "
                "from drawing direction."))
    grid_name = str(value.get("end_grid") if end else value.get("start_grid"))
    coordinate = coordinates.get(grid_name)
    if coordinate is None:
        return FieldAssociation(
            field=field, status=NOT_ESTABLISHED, value=None,
            limitation=(
                f"Grid {grid_name} is not on the admitted coordinate axis; the "
                "position cannot be derived."))
    start_coordinate = coordinates.get(str(value.get("start_grid")))
    end_coordinate = coordinates.get(str(value.get("end_grid")))
    if start_coordinate is not None and end_coordinate is not None:
        span = abs(end_coordinate - start_coordinate)
        if abs(span - float(length.value)) > 1.0:
            return FieldAssociation(
                field=field, status=UNRESOLVED, value=None, unit="mm",
                source=grid_association.source,
                calculation=(
                    f"explicit grid span {span:g} mm vs stated member length "
                    f"{float(length.value):g} mm"),
                limitation=(
                    "The explicit grid span and the stated member length disagree; "
                    "no start/end coordinate is chosen."))
    return FieldAssociation(
        field=field, status=DERIVED,
        value={
            "axis": value.get("axis"),
            "grid": grid_name,
            "coordinate_mm": coordinate,
        },
        unit="mm",
        source=grid_association.source,
        calculation=f"{grid_name} coordinate = {coordinate:g} mm",
        note=(
            "Derived from an explicit member-to-grid statement and the admitted "
            "grid coordinate axis."))


def _ffl_context(
    member: Mapping[str, Any],
    geometry_observations: Sequence[Mapping[str, Any]],
) -> FieldAssociation:
    occurrences = (
        (member.get("occurrence_evidence") or {}).get("occurrences") or ())
    plan_pages = {
        (str(item.get("source_drawing")), item.get("page_number"))
        for item in occurrences
        if isinstance(item, Mapping)
        and item.get("kind") == "PLAN_LABEL_APPEARANCE"}
    for observation in geometry_observations:
        if observation.get("kind") != "LEVEL_REFERENCE":
            continue
        source = _source(observation) or {}
        key = (str(source.get("drawing_number")), source.get("page_number"))
        if key not in plan_pages:
            continue
        return FieldAssociation(
            field="floor_level_context", status=INFERENCE,
            value=_text(observation.get("value")),
            source=source,
            limitation=(
                "Plan-level finished-floor level printed on the same drawing as "
                "the member's plan label. It is floor-level context, not a member "
                "top, bottom or centreline elevation."),
            note="Plan FFL context; not assigned as a member elevation.")
    return FieldAssociation(
        field="floor_level_context", status=NOT_ESTABLISHED, value=None,
        limitation=(
            "No plan-level FFL note is printed on a drawing on which this member "
            "has a plan label."))


def _level_field(field: str, member: Mapping[str, Any]) -> FieldAssociation:
    explicit = member.get(field)
    if explicit is not None:
        return FieldAssociation(
            field=field, status=FACT, value=explicit,
            note="Explicit member level.")
    return FieldAssociation(
        field=field, status=NOT_ESTABLISHED, value=None,
        limitation=(
            "No explicit grid elevation/member top/member bottom/member "
            "centreline elevation is printed for this member."))


def _graphical_direction(
    spatial: Sequence[Mapping[str, Any]],
) -> FieldAssociation:
    directions = {
        _text(item.get("graphical_direction")) for item in spatial
        if _text(item.get("graphical_direction"))}
    if not directions:
        return FieldAssociation(
            field="graphical_direction", status=NOT_ESTABLISHED, value=None,
            limitation="No printed member label direction is available.")
    value = sorted(directions)
    source = _source(spatial[0]) if spatial else None
    return FieldAssociation(
        field="graphical_direction", status=INFERENCE,
        value=value[0] if len(value) == 1 else value, source=source,
        limitation=(
            "The printed label/member line direction is drawing presentation, "
            "not fabrication orientation."),
        note="Graphical direction only.")


def _fabrication_orientation() -> FieldAssociation:
    return FieldAssociation(
        field="fabrication_orientation", status=NOT_ESTABLISHED, value=None,
        limitation=(
            "Fabrication orientation is not established. Drawing presentation "
            "and visual proximity are not fabrication orientation."))


def _quantity_association(member: Mapping[str, Any]) -> FieldAssociation:
    explicit = _positive(member.get("quantity"))
    if explicit is not None:
        return FieldAssociation(
            field="quantity", status=FACT, value=explicit, unit="each",
            note="Explicit member quantity.")
    occurrence = member.get("occurrence_evidence") or {}
    confirmed = occurrence.get("confirmed_physical_occurrences")
    candidate = occurrence.get("candidate_physical_occurrences")
    if isinstance(confirmed, int) and not isinstance(confirmed, bool) and confirmed > 0:
        return FieldAssociation(
            field="quantity", status=DERIVED, value=confirmed, unit="each",
            calculation=f"confirmed physical occurrences = {confirmed}",
            note="Confirmed occurrence reconciliation.")
    return FieldAssociation(
        field="quantity", status=NOT_ESTABLISHED, value=None, unit="each",
        candidates=tuple([{
            "candidate_physical_occurrences": candidate,
            "confirmed_physical_occurrences": confirmed,
            "identity_status": occurrence.get("identity_status"),
            "statement": (
                "Repeated drawing appearances are candidate occurrences, not a "
                "proven physical quantity."),
        }]) if occurrence else (),
        limitation=(
            "No explicit quantity is printed. Repeated appearances are not "
            "counted as distinct physical members without a complete identity "
            "reconciliation."),
        note="Quantity remains not established.")


def _detail_association(
    mark: str,
    member: Mapping[str, Any],
    register_row: Mapping[str, Any] | None,
    detail_observations: Sequence[Mapping[str, Any]],
) -> FieldAssociation:
    explicit = _text(member.get("detail_reference")) or (
        _text(register_row.get("detail_reference"))
        if register_row is not None else None)
    if explicit:
        return FieldAssociation(
            field="detail_reference", status=FACT, value=explicit,
            note="Explicit member detail reference.")
    direct: list[Mapping[str, Any]] = []
    ambiguous: list[Mapping[str, Any]] = []
    for item in detail_observations:
        if item.get("mark") != mark:
            continue
        reference = _text(item.get("detail_reference"))
        if not reference:
            continue
        if item.get("status") == "OBSERVED" and item.get("directness") in (
                "DIRECT", "DRAWING_ESTABLISHED"):
            direct.append(item)
        elif item.get("status") in ("OBSERVED", "AMBIGUOUS"):
            ambiguous.append(item)
    if direct:
        references = sorted({
            _text(item.get("detail_reference")) for item in direct
            if _text(item.get("detail_reference"))})
        sources = tuple(
            dict(source) for source in (
                _source(item) for item in direct) if source)
        return FieldAssociation(
            field="detail_reference", status=FACT,
            value=references[0] if len(references) == 1 else references,
            source=sources[0] if sources else None,
            candidates=tuple({"detail_reference": reference} for reference in references),
            note="Printed detail association(s); not connection geometry.")
    if ambiguous:
        references = sorted({
            _text(item.get("detail_reference")) for item in ambiguous
            if _text(item.get("detail_reference"))})
        return FieldAssociation(
            field="detail_reference", status=INFERENCE,
            value=references[0] if len(references) == 1 else references,
            candidates=tuple({"detail_reference": reference} for reference in references),
            limitation=(
                "Detail callout(s) are ambiguous and are not promoted to a "
                "confirmed member detail."))
    return FieldAssociation(
        field="detail_reference", status=NOT_ESTABLISHED, value=None,
        limitation="No printed member detail reference is established.")


def _grade_association(member: Mapping[str, Any]) -> FieldAssociation:
    grade = _text(member.get("grade"))
    if grade:
        return FieldAssociation(
            field="grade", status=FACT, value=grade,
            note="Explicit member grade.")
    return FieldAssociation(
        field="grade", status=NOT_ESTABLISHED, value=None,
        limitation="No structural steel grade is printed for this member.")


# ======================================================================================
# Public builder
# ======================================================================================
def build_member_spatial_association(
    member: Mapping[str, Any],
    *,
    grid_model: Mapping[str, Any] | None = None,
    location_observations: Sequence[Mapping[str, Any]] = (),
    spatial_observations: Sequence[Mapping[str, Any]] = (),
    detail_observations: Sequence[Mapping[str, Any]] = (),
    geometry_observations: Sequence[Mapping[str, Any]] = (),
    register_row: Mapping[str, Any] | None = None,
) -> MemberSpatialAssociation:
    mark = _text(member.get("source_mark")) or _text(member.get("mark"))
    if not mark:
        raise ValueError("member must carry source_mark.")
    member_id = _text(member.get("member_id")) or f"MARK-{mark}"
    location = _for_mark(location_observations, mark)
    spatial = _for_mark(spatial_observations, mark)
    details = _for_mark(detail_observations, mark)
    coordinates = _grid_coordinates(grid_model)

    grid_association = _grid_association(
        mark, location, spatial, coordinates)
    profile = _profile_association(member)
    length = _length_association(
        member, register_row, geometry_observations, grid_association)
    start = _position_association(
        "start_position", grid_association, length, end=False,
        coordinates=coordinates)
    end = _position_association(
        "end_position", grid_association, length, end=True,
        coordinates=coordinates)
    ffl = _ffl_context(member, geometry_observations)
    grid_elevation = _level_field("grid_elevation", member)
    top = _level_field("member_top_level", member)
    bottom = _level_field("member_bottom_level", member)
    centreline = _level_field("member_centreline_elevation", member)
    graphical = _graphical_direction(spatial)
    fabrication = _fabrication_orientation()
    quantity = _quantity_association(member)
    detail = _detail_association(
        mark, member, register_row, detail_observations)
    grade = _grade_association(member)

    section = _text(member.get("section"))
    member_type = _text(member.get("member_type"))
    if member_type is None and register_row is not None:
        types = register_row.get("member_types") or ()
        member_type = _text(types[0]) if types else None
    section_status = FACT if section else NOT_ESTABLISHED
    member_type_status = FACT if member_type else NOT_ESTABLISHED

    fields = {
        "section": FieldAssociation(
            "section", section_status, section,
            note="Admitted schedule/detail section."),
        "member_type": FieldAssociation(
            "member_type", member_type_status, member_type,
            note="Admitted schedule/detail member type."),
        "section_profile": profile,
        "length": length,
        "grid_association": grid_association,
        "start_position": start,
        "end_position": end,
        "grid_elevation": grid_elevation,
        "floor_level_context": ffl,
        "member_top_level": top,
        "member_bottom_level": bottom,
        "member_centreline_elevation": centreline,
        "graphical_direction": graphical,
        "fabrication_orientation": fabrication,
        "quantity": quantity,
        "detail_reference": detail,
        "grade": grade,
    }
    unresolved = tuple(
        name for name, association in fields.items()
        if association.status not in (FACT, DERIVED))
    evidence: list[Mapping[str, Any]] = []
    for item in (*location, *spatial, *details):
        source = _source(item)
        if source and source not in evidence:
            evidence.append(source)
    statement = (
        f"{mark} ({member_id}): section {section or 'NOT ESTABLISHED'}; "
        f"length {length.status}; grid {grid_association.status}; "
        f"start {start.status}; end {end.status}; floor-level context {ffl.status}; "
        f"member levels {top.status}/{bottom.status}/{centreline.status}; "
        f"fabrication orientation {fabrication.status}; "
        f"quantity {quantity.status}. "
        f"{sum(1 for value in fields.values() if value.status in (FACT, DERIVED))}"
        f"/{len(fields)} association fields are established.")

    return MemberSpatialAssociation(
        member_id=member_id,
        source_mark=mark,
        section=section,
        member_type=member_type,
        section_status=section_status,
        member_type_status=member_type_status,
        section_profile=profile,
        length=length,
        grid_association=grid_association,
        start_position=start,
        end_position=end,
        grid_elevation=grid_elevation,
        floor_level_context=ffl,
        member_top_level=top,
        member_bottom_level=bottom,
        member_centreline_elevation=centreline,
        graphical_direction=graphical,
        fabrication_orientation=fabrication,
        quantity=quantity,
        detail_reference=detail,
        grade=grade,
        unresolved_fields=unresolved,
        evidence=tuple(evidence),
        statement=statement,
    )


def build_all_member_associations(
    members: Sequence[Mapping[str, Any]],
    *,
    grid_model: Mapping[str, Any] | None = None,
    location_observations: Sequence[Mapping[str, Any]] = (),
    spatial_observations: Sequence[Mapping[str, Any]] = (),
    detail_observations: Sequence[Mapping[str, Any]] = (),
    geometry_observations: Sequence[Mapping[str, Any]] = (),
    register_rows: Sequence[Mapping[str, Any]] = (),
) -> tuple[MemberSpatialAssociation, ...]:
    rows_by_mark = {
        _text(item.get("mark")): item for item in register_rows
        if _text(item.get("mark"))}
    return tuple(
        build_member_spatial_association(
            member,
            grid_model=grid_model,
            location_observations=location_observations,
            spatial_observations=spatial_observations,
            detail_observations=detail_observations,
            geometry_observations=geometry_observations,
            register_row=rows_by_mark.get(
                _text(member.get("source_mark"))))
        for member in members)


def association_summary(
    associations: Sequence[MemberSpatialAssociation],
) -> dict[str, Any]:
    field_names = (
        "section", "member_type", "section_profile", "length",
        "grid_association", "start_position", "end_position",
        "grid_elevation", "floor_level_context", "member_top_level",
        "member_bottom_level", "member_centreline_elevation",
        "graphical_direction", "fabrication_orientation", "quantity",
        "detail_reference", "grade")
    counts: dict[str, dict[str, int]] = {}
    for name in field_names:
        values = [
            getattr(item, name).status
            if name not in ("section", "member_type") else
            (item.section_status if name == "section" else item.member_type_status)
            for item in associations]
        counts[name] = {
            status: values.count(status)
            for status in (FACT, DERIVED, INFERENCE, UNRESOLVED,
                           NOT_ESTABLISHED, CONFLICTED,
                           ENGINEERING_APPROVAL_REQUIRED)}
    return {
        "member_count": len(associations),
        "field_status_counts": counts,
        "members_with_length": sum(
            1 for item in associations if item.length.established),
        "members_with_grid_assignment": sum(
            1 for item in associations if item.grid_association.established),
        "members_with_start_end": sum(
            1 for item in associations
            if item.start_position.established and item.end_position.established),
        "members_with_fabrication_orientation": sum(
            1 for item in associations
            if item.fabrication_orientation.established),
        "members_with_quantity": sum(
            1 for item in associations if item.quantity.established),
        "members_with_inference_grid": sum(
            1 for item in associations
            if item.grid_association.status == INFERENCE),
        "members_with_conflicted_grid": sum(
            1 for item in associations
            if item.grid_association.status == CONFLICTED),
        "members_grid_not_established": sum(
            1 for item in associations
            if item.grid_association.status == NOT_ESTABLISHED),
    }


def build_association_register(
    associations: Sequence[MemberSpatialAssociation], *,
    generated_on: str,
) -> dict[str, Any]:
    return {
        "schema": ASSOCIATION_SCHEMA,
        "generated_on": generated_on,
        "member_count": len(associations),
        "summary": association_summary(associations),
        "members": [item.as_mapping() for item in associations],
        "statement": (
            "M32 member geometry and spatial association. An explicit member length "
            "or complete member-assigned dimension chain is required for a length; "
            "a printed member-to-grid statement is required for a FACT grid "
            "assignment. Graphics, proximity, grid-band spans and section "
            "similarity never establish member geometry."),
    }


def build_association_schedule(
    associations: Sequence[MemberSpatialAssociation],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in associations:
        rows.append({
            "member_id": item.member_id,
            "source_mark": item.source_mark,
            "section": item.section,
            "member_type": item.member_type,
            "section_status": item.section_status,
            "member_type_status": item.member_type_status,
            "section_profile_status": item.section_profile.status,
            "length_status": item.length.status,
            "length_mm": item.length.value,
            "length_calculation": item.length.calculation,
            "grid_association_status": item.grid_association.status,
            "grid_reference": (
                item.grid_association.value
                if item.grid_association.established else None),
            "grid_candidates": [
                dict(candidate) for candidate in item.grid_association.candidates],
            "start_position_status": item.start_position.status,
            "end_position_status": item.end_position.status,
            "grid_elevation_status": item.grid_elevation.status,
            "floor_level_context_status": item.floor_level_context.status,
            "floor_level_context": item.floor_level_context.value,
            "member_top_level_status": item.member_top_level.status,
            "member_bottom_level_status": item.member_bottom_level.status,
            "member_centreline_elevation_status": (
                item.member_centreline_elevation.status),
            "graphical_direction_status": item.graphical_direction.status,
            "graphical_direction": item.graphical_direction.value,
            "fabrication_orientation_status": (
                item.fabrication_orientation.status),
            "fabrication_orientation": item.fabrication_orientation.value,
            "quantity_status": item.quantity.status,
            "quantity": item.quantity.value,
            "quantity_candidates": [
                dict(candidate) for candidate in item.quantity.candidates],
            "detail_reference_status": item.detail_reference.status,
            "detail_reference": item.detail_reference.value,
            "grade_status": item.grade.status,
            "unresolved_fields": list(item.unresolved_fields),
        })
    return rows


def member_geometry_complete(association: MemberSpatialAssociation) -> bool:
    """A member's fabrication geometry is complete only when every fabrication field is
    established.  This is deliberately stricter than 'some fields are known'."""
    return all((
        association.length.established,
        association.start_position.established,
        association.end_position.established,
        association.grid_association.established,
        association.member_top_level.established,
        association.member_bottom_level.established,
        association.fabrication_orientation.established,
        association.quantity.established,
    ))
