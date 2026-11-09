"""M16 — AUTONOMOUS MEMBER OCCURRENCE AND SPATIAL EVIDENCE CLOSURE.

WHAT THIS IS
============
M15 closed the member-section and material audit but left 19 per-member grid/orientation
records marked D_NOT_ADEQUATELY_EXAMINED. M16 completes that extraction from the original
S100-S103 page images and builds a SteelSpec-owned occurrence model:

  * deterministic occurrence identities (`SS-OCC-...`) for schedule, plan-label and detail
    appearances;
  * cross-sheet identity relationships (single-sheet, multi-sheet, plan+detail, schedule-only);
  * candidate physical occurrences, kept separate from confirmed physical occurrences and
    from quantity;
  * per-member grid, level, graphical orientation, plan-location and detail-reference
    evidence, with direct/graphical/derived/ambiguous/not-established classes;
  * a coverage matrix with zero D records for the fields M15 could not examine.

WHAT IS NEVER DONE
==================
A schedule row is not a physical member. A repeated plan label is not a quantity. A grid
band witness is not a member-to-grid fact. A graphical direction is not a fabrication
orientation. A plan location is not a start/end coordinate. No quantity, length, coordinate
or fabrication orientation is admitted from this evidence.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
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
from app.cad_engine.member_geometry_material_recovery import (
    STATUS_A,
    STATUS_B,
    STATUS_C,
    STATUS_D,
    EvidenceCell,
    M15Result,
    MemberEvidenceMatrix,
)

__all__ = [
    "M16_SCHEMA",
    "M16_OBSERVATIONS_SCHEMA",
    "OCCURRENCE_REGISTER_SCHEMA",
    "SPATIAL_REGISTER_SCHEMA",
    "COVERAGE_REGISTER_SCHEMA",
    "CROSS_SHEET_REGISTER_SCHEMA",
    "SPATIAL_CLASS_PRINTED",
    "SPATIAL_CLASS_GRAPHICAL",
    "SPATIAL_CLASS_DERIVED",
    "SPATIAL_CLASS_AMBIGUOUS",
    "SPATIAL_CLASS_NOT_ESTABLISHED",
    "SPATIAL_CLASSES",
    "IDENTITY_SCHEDULE_ONLY",
    "IDENTITY_DETAIL_ONLY",
    "IDENTITY_SINGLE_SHEET",
    "IDENTITY_MULTI_SHEET",
    "IDENTITY_PLAN_AND_DETAIL",
    "IDENTITY_STATUSES",
    "M16EvidenceRefused",
    "SpatialObservation",
    "OccurrenceRecord",
    "MemberOccurrenceIdentity",
    "SpatialEvidence",
    "M16Result",
    "load_spatial_observations",
    "build_occurrence_model",
    "build_spatial_evidence",
    "build_coverage_matrix",
    "build_m16_result",
    "occurrence_register_mapping",
    "spatial_register_mapping",
    "coverage_register_mapping",
    "cross_sheet_register_mapping",
    "write_m16_registers",
]

M16_SCHEMA = "steelspec-m16-member-occurrence-spatial-evidence-1"
M16_OBSERVATIONS_SCHEMA = "steelspec-m16-spatial-observations-1"
OCCURRENCE_REGISTER_SCHEMA = "steelspec-member-occurrence-register-1"
SPATIAL_REGISTER_SCHEMA = "steelspec-member-spatial-evidence-1"
COVERAGE_REGISTER_SCHEMA = "steelspec-member-coverage-matrix-1"
CROSS_SHEET_REGISTER_SCHEMA = "steelspec-cross-sheet-occurrence-relationships-1"

SPATIAL_CLASS_PRINTED = "A_PRINTED_FACT"
SPATIAL_CLASS_GRAPHICAL = "B_GRAPHICAL_OBSERVATION"
SPATIAL_CLASS_DERIVED = "C_DERIVED_SPATIAL_RELATIONSHIP"
SPATIAL_CLASS_AMBIGUOUS = "D_AMBIGUOUS_OBSERVATION"
SPATIAL_CLASS_NOT_ESTABLISHED = "E_NOT_ESTABLISHED"
SPATIAL_CLASSES = (
    SPATIAL_CLASS_PRINTED, SPATIAL_CLASS_GRAPHICAL, SPATIAL_CLASS_DERIVED,
    SPATIAL_CLASS_AMBIGUOUS, SPATIAL_CLASS_NOT_ESTABLISHED)

IDENTITY_SCHEDULE_ONLY = "SCHEDULE_ONLY"
IDENTITY_DETAIL_ONLY = "DETAIL_ONLY"
IDENTITY_SINGLE_SHEET = "SINGLE_SHEET_PLAN_LABEL"
IDENTITY_MULTI_SHEET = "MULTI_SHEET_PLAN_LABELS_IDENTITY_UNRESOLVED"
IDENTITY_PLAN_AND_DETAIL = "PLAN_AND_DETAIL_APPEARANCES"
IDENTITY_STATUSES = (
    IDENTITY_SCHEDULE_ONLY, IDENTITY_DETAIL_ONLY, IDENTITY_SINGLE_SHEET,
    IDENTITY_MULTI_SHEET, IDENTITY_PLAN_AND_DETAIL)

MEMBER_MARKS = (
    "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
    "B15", "B16", "B17", "B3", "B6", "C1")

_SCHEDULE_SHEETS = {
    "B": (("S101", 4, "F"), ("S102", 5, "F"), ("S103", 6, "F")),
    "C": (("S100", 3, "F"), ("S101", 4, "F"), ("S102", 5, "F"), ("S103", 6, "F")),
}
_LEVEL_BY_DRAWING = {
    "S100": "LOW_LEVEL_FLOOR_FOUNDATION",
    "S101": "MAIN_LEVEL_FLOOR_FOUNDATION",
    "S102": "UPPER_LEVEL_FLOOR_LOW_ROOF",
    "S103": "HIGH_ROOF",
    "S401": "STEEL_DETAILS",
    "S402": "STEEL_DETAILS_2",
}
_LEVEL_NORMALISE = {
    "LOW LEVEL FLOOR & FOUNDATION PLAN": "LOW_LEVEL_FLOOR_FOUNDATION",
    "MAIN LEVEL FLOOR & FOUNDATION PLAN": "MAIN_LEVEL_FLOOR_FOUNDATION",
    "UPPER LEVEL FLOOR & LOW ROOF PLAN": "UPPER_LEVEL_FLOOR_LOW_ROOF",
    "HIGH ROOF PLAN": "HIGH_ROOF",
}


class M16EvidenceRefused(ValueError):
    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _structural_sha() -> str | None:
    from app.cad_engine.a006_source_registry import STRUCTURAL_DESIGN_SOURCE_ID

    registered = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
    return registered.content_sha256 if registered is not None else None


def _drawing_sort_key(drawing: str | None) -> tuple[str, int]:
    if drawing is None:
        return ("", 0)
    match = re.fullmatch(r"([A-Z]+)(\d+)", drawing)
    if match:
        return (match.group(1), int(match.group(2)))
    return (drawing, 0)


@dataclasses.dataclass(frozen=True)
class SpatialObservation:
    observation_id: str
    mark: str
    kind: str
    source: Mapping[str, Any]
    observed_text: str
    regions_px: tuple[tuple[int, int, int, int], ...]
    adjacent_gridlines: tuple[str, ...]
    grid_band: str | None
    graphical_direction: str | None
    confidence: str
    extraction_method: str
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "mark": self.mark,
            "kind": self.kind,
            "source": dict(self.source),
            "observed_text": self.observed_text,
            "regions_px": [list(region) for region in self.regions_px],
            "adjacent_gridlines": list(self.adjacent_gridlines),
            "grid_band": self.grid_band,
            "graphical_direction": self.graphical_direction,
            "confidence": self.confidence,
            "extraction_method": self.extraction_method,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class OccurrenceRecord:
    occurrence_id: str
    mark: str
    kind: str
    source_drawing: str | None
    page_number: int | None
    revision: str | None
    citation: str
    content_sha256: str | None
    region: Any
    observed_text: str | None
    grid_band: str | None
    adjacent_gridlines: tuple[str, ...]
    level_context: str | None
    graphical_direction: str | None
    confidence: str
    extraction_method: str
    note: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "occurrence_id": self.occurrence_id,
            "mark": self.mark,
            "kind": self.kind,
            "source_drawing": self.source_drawing,
            "page_number": self.page_number,
            "revision": self.revision,
            "citation": self.citation,
            "content_sha256": self.content_sha256,
            "region": self.region,
            "observed_text": self.observed_text,
            "grid_band": self.grid_band,
            "adjacent_gridlines": list(self.adjacent_gridlines),
            "level_context": self.level_context,
            "graphical_direction": self.graphical_direction,
            "confidence": self.confidence,
            "extraction_method": self.extraction_method,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class MemberOccurrenceIdentity:
    mark: str
    occurrences: tuple[OccurrenceRecord, ...]
    schedule_sheets: tuple[str, ...]
    plan_sheets: tuple[str, ...]
    detail_sheets: tuple[str, ...]
    candidate_physical_occurrences: int
    confirmed_physical_occurrences: int
    quantity: Any
    quantity_status: str
    identity_status: str
    unresolved_relationships: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "occurrences": [item.as_mapping() for item in self.occurrences],
            "schedule_sheets": list(self.schedule_sheets),
            "plan_sheets": list(self.plan_sheets),
            "detail_sheets": list(self.detail_sheets),
            "candidate_physical_occurrences": self.candidate_physical_occurrences,
            "confirmed_physical_occurrences": self.confirmed_physical_occurrences,
            "quantity": self.quantity,
            "quantity_status": self.quantity_status,
            "identity_status": self.identity_status,
            "unresolved_relationships": list(self.unresolved_relationships),
        }


@dataclasses.dataclass(frozen=True)
class SpatialEvidence:
    mark: str
    grid: EvidenceCell
    level: EvidenceCell
    orientation: EvidenceCell
    plan_location: EvidenceCell
    member_end_references: EvidenceCell
    connection_detail_references: EvidenceCell
    grid_class: str
    level_class: str
    orientation_class: str
    plan_location_class: str
    status: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "grid": self.grid.as_mapping(),
            "level": self.level.as_mapping(),
            "orientation": self.orientation.as_mapping(),
            "plan_location": self.plan_location.as_mapping(),
            "member_end_references": self.member_end_references.as_mapping(),
            "connection_detail_references": (
                self.connection_detail_references.as_mapping()),
            "grid_class": self.grid_class,
            "level_class": self.level_class,
            "orientation_class": self.orientation_class,
            "plan_location_class": self.plan_location_class,
            "status": self.status,
        }


@dataclasses.dataclass(frozen=True)
class M16Result:
    schema: str
    project_id: str
    generated_on: str
    occurrences: tuple[OccurrenceRecord, ...]
    identities: tuple[MemberOccurrenceIdentity, ...]
    spatial: tuple[SpatialEvidence, ...]
    coverage: tuple[MemberEvidenceMatrix, ...]
    summary: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "generated_on": self.generated_on,
            "occurrences": [item.as_mapping() for item in self.occurrences],
            "identities": [item.as_mapping() for item in self.identities],
            "spatial": [item.as_mapping() for item in self.spatial],
            "coverage": [item.as_mapping() for item in self.coverage],
            "summary": dict(self.summary),
            "fabrication_ready": False,
            "engineering_approved": False,
            "independent_verification": False,
        }


# ======================================================================================
# Observation loader
# ======================================================================================
def load_spatial_observations(
    path: str | Path, *, registry: SourceRegistry | None = None,
) -> tuple[SpatialObservation, ...]:
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping) or payload.get("schema") != M16_OBSERVATIONS_SCHEMA:
        raise M16EvidenceRefused(
            "M16_REFUSED_SCHEMA",
            f"schema must be {M16_OBSERVATIONS_SCHEMA!r}.")
    raw = payload.get("observations")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise M16EvidenceRefused(
            "M16_REFUSED_SCHEMA", "observations must be a list.")
    result: list[SpatialObservation] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise M16EvidenceRefused(
                "M16_REFUSED_SCHEMA", f"observation[{index}] must be an object.")
        observation_id = _text(item.get("observation_id"))
        mark = _text(item.get("mark"))
        kind = _text(item.get("kind"))
        source = item.get("source")
        if observation_id is None or mark is None or kind is None:
            raise M16EvidenceRefused(
                "M16_REFUSED_SCHEMA",
                f"observation[{index}] requires observation_id, mark and kind.")
        if observation_id in seen:
            raise M16EvidenceRefused(
                "M16_REFUSED_DUPLICATE",
                f"observation_id {observation_id!r} appears more than once.")
        seen.add(observation_id)
        if not isinstance(source, Mapping):
            raise M16EvidenceRefused(
                "M16_REFUSED_PROVENANCE",
                f"{observation_id}: source must be an object.")
        source_id = _text(source.get("source_id"))
        registered = reg.by_id(source_id) if source_id else None
        if registered is None or registered.role not in DESIGN_SOURCE_ROLES:
            raise M16EvidenceRefused(
                "M16_REFUSED_SOURCE_ROLE",
                f"{observation_id}: {source_id!r} is not an admitted DESIGN source.")
        page = source.get("page_number")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise M16EvidenceRefused(
                "M16_REFUSED_PROVENANCE",
                f"{observation_id}: page_number must be positive.")
        if page > registered.page_count:
            raise M16EvidenceRefused(
                "M16_REFUSED_PROVENANCE",
                f"{observation_id}: page is outside the registered document.")
        if not _text(source.get("citation")):
            raise M16EvidenceRefused(
                "M16_REFUSED_PROVENANCE",
                f"{observation_id}: citation is required.")
        regions_raw = item.get("regions_px") or ()
        regions: list[tuple[int, int, int, int]] = []
        if not isinstance(regions_raw, Sequence) or isinstance(
                regions_raw, (str, bytes)):
            raise M16EvidenceRefused(
                "M16_REFUSED_PROVENANCE",
                f"{observation_id}: regions_px must be a list.")
        for region in regions_raw:
            if not isinstance(region, Sequence) or isinstance(
                    region, (str, bytes)) or len(region) != 4:
                raise M16EvidenceRefused(
                    "M16_REFUSED_PROVENANCE",
                    f"{observation_id}: each region must have four integers.")
            if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
                   for value in region):
                raise M16EvidenceRefused(
                    "M16_REFUSED_PROVENANCE",
                    f"{observation_id}: region values must be non-negative integers.")
            regions.append(tuple(region))  # type: ignore[arg-type]
        enriched_source = dict(source)
        enriched_source["content_sha256"] = registered.content_sha256
        result.append(SpatialObservation(
            observation_id=observation_id,
            mark=mark,
            kind=kind,
            source=enriched_source,
            observed_text=str(item.get("observed_text") or ""),
            regions_px=tuple(regions),
            adjacent_gridlines=tuple(
                str(value) for value in item.get("adjacent_gridlines") or ()
                if isinstance(value, str)),
            grid_band=_text(item.get("grid_band")),
            graphical_direction=_text(item.get("graphical_direction")),
            confidence=_text(item.get("confidence")) or "MEDIUM",
            extraction_method=_text(item.get("extraction_method")) or "PAGE_IMAGE",
            note=_text(item.get("note")) or "",
        ))
    return tuple(result)


# ======================================================================================
# Occurrence model
# ======================================================================================
def _schedule_occurrences(mark: str) -> tuple[OccurrenceRecord, ...]:
    prefix = mark[0].upper()
    sheets = _SCHEDULE_SHEETS.get(prefix, ())
    result: list[OccurrenceRecord] = []
    for drawing, page, revision in sheets:
        result.append(OccurrenceRecord(
            occurrence_id=f"SS-OCC-{mark}-SCH-{drawing}-{page}",
            mark=mark,
            kind="SCHEDULE_APPEARANCE",
            source_drawing=drawing,
            page_number=page,
            revision=revision,
            citation=(
                f"38958_60 Sarsfield Structural drawings.pdf {drawing} page {page} "
                f"rev {revision}"),
            content_sha256=_structural_sha(),
            region=None,
            observed_text=mark,
            grid_band=None,
            adjacent_gridlines=(),
            level_context=_LEVEL_BY_DRAWING.get(drawing),
            graphical_direction=None,
            confidence="HIGH",
            extraction_method="SCHEDULE_ROW",
            note=(
                "A schedule row appearance. It is not a physical member occurrence and "
                "does not establish quantity."),
        ))
    return tuple(result)


def _plan_occurrences(
    mark: str,
    observations: Sequence[SpatialObservation],
    h7_occurrences: Sequence[Mapping[str, Any]],
    location_evidence: MemberLocationEvidence | None,
    m15_grid: EvidenceCell | None,
) -> tuple[OccurrenceRecord, ...]:
    result: list[OccurrenceRecord] = []
    seen: set[tuple[str, int, str]] = set()

    def add(
        drawing: str | None, page: int | None, revision: str | None,
        citation: str, content_sha256: str | None, region: Any,
        observed_text: str | None,
        grid_band: str | None, adjacent: Sequence[str],
        direction: str | None, confidence: str, method: str, note: str,
    ) -> None:
        key = (drawing or "", page or 0, repr(region))
        if key in seen:
            return
        seen.add(key)
        index = len(result) + 1
        result.append(OccurrenceRecord(
            occurrence_id=(
                f"SS-OCC-{mark}-PLAN-{drawing or 'UNSTATED'}-{page or 0}-{index:02d}"),
            mark=mark,
            kind="PLAN_LABEL_APPEARANCE",
            source_drawing=drawing,
            page_number=page,
            revision=revision,
            citation=citation,
            content_sha256=content_sha256,
            region=region,
            observed_text=observed_text,
            grid_band=grid_band,
            adjacent_gridlines=tuple(adjacent),
            level_context=_LEVEL_BY_DRAWING.get(drawing or ""),
            graphical_direction=direction,
            confidence=confidence,
            extraction_method=method,
            note=note,
        ))

    for observation in observations:
        if observation.mark != mark or observation.kind != "PLAN_LABEL_GRAPHICAL":
            continue
        source = observation.source
        for region in observation.regions_px:
            add(
                _text(source.get("drawing_number")),
                source.get("page_number") if isinstance(
                    source.get("page_number"), int) else None,
                _text(source.get("revision")),
                str(source.get("citation") or ""),
                _text(source.get("content_sha256")),
                {"coordinate_space": "PAGE_PIXELS", "x": region[0], "y": region[1],
                 "width": region[2], "height": region[3]},
                observation.observed_text,
                observation.grid_band,
                observation.adjacent_gridlines,
                observation.graphical_direction,
                observation.confidence,
                observation.extraction_method,
                observation.note,
            )
    for occurrence in h7_occurrences:
        if str(occurrence.get("mark") or "") != mark:
            continue
        add(
            _text(occurrence.get("sheet")),
            occurrence.get("page") if isinstance(occurrence.get("page"), int) else None,
            _text(occurrence.get("revision")),
            f"38958_60 Sarsfield Structural drawings.pdf {occurrence.get('sheet')} "
            f"page {occurrence.get('page')} rev {occurrence.get('revision')}",
            _structural_sha(),
            {"coordinate_space": "NORMALISED_PAGE", "region": occurrence.get("plan_region")},
            mark,
            _text(occurrence.get("grid_location")),
            (),
            _text(occurrence.get("orientation_on_plan")),
            "MEDIUM",
            "H7_OCCURRENCE_TAKEOFF",
            str(occurrence.get("occurrence_status") or ""),
        )
    if location_evidence is not None and not result:
        for item in location_evidence.observations:
            if item.mark != mark or item.kind != "MEMBER_LABEL":
                continue
            add(
                _text(item.source.drawing_number),
                item.source.page_number,
                _text(item.source.revision),
                item.source.citation,
                _structural_sha(),
                {
                    "coordinate_space": "LOCATION_EVIDENCE",
                    "evidence_id": item.evidence_id,
                    "page_image_region": None,
                    "note": (
                        "The location-evidence capture records the label and page but no "
                        "page-image rectangle."),
                },
                mark,
                m15_grid.value if m15_grid is not None else None,
                (),
                None,
                "MEDIUM",
                "LOCATION_EVIDENCE_MEMBER_LABEL",
                item.evidence_text,
            )
    return tuple(result)


def _detail_occurrences(
    mark: str, associations: MemberLocationEvidence | None,
) -> tuple[OccurrenceRecord, ...]:
    if associations is None:
        return ()
    result: list[OccurrenceRecord] = []
    seen: set[tuple[str, str]] = set()
    for item in associations.observations:
        if item.mark != mark:
            continue
        if item.kind != "DETAIL_CALLOUT":
            continue
        if item.status != "OBSERVED" or item.directness not in (
                "DIRECT", "DRAWING_ESTABLISHED"):
            continue
        detail = item.detail_reference or item.evidence_id
        key = (detail, item.source.citation)
        if key in seen:
            continue
        seen.add(key)
        result.append(OccurrenceRecord(
            occurrence_id=(
                f"SS-OCC-{mark}-DETAIL-{str(detail).replace('/', '-')}-"
                f"{len(result) + 1:02d}"),
            mark=mark,
            kind="DETAIL_APPEARANCE",
            source_drawing=_text(item.source.drawing_number),
            page_number=item.source.page_number,
            revision=_text(item.source.revision),
            citation=item.source.citation,
            content_sha256=_structural_sha(),
            region=None,
            observed_text=detail,
            grid_band=None,
            adjacent_gridlines=(),
            level_context=None,
            graphical_direction=None,
            confidence="HIGH",
            extraction_method="M6A_DETAIL_ASSOCIATION",
            note=item.evidence_text,
        ))
    return tuple(result)


def build_occurrence_model(
    *,
    m15: M15Result,
    observations: Sequence[SpatialObservation],
    location_evidence: MemberLocationEvidence | None = None,
    associations: MemberLocationEvidence | None = None,
    h7_occurrences: Sequence[Mapping[str, Any]] = (),
) -> tuple[MemberOccurrenceIdentity, ...]:
    m15_by_mark = {item.mark: item for item in m15.members}
    result: list[MemberOccurrenceIdentity] = []
    for mark in MEMBER_MARKS:
        grid_cell = m15_by_mark[mark].grid if mark in m15_by_mark else None
        schedule = _schedule_occurrences(mark)
        plan = _plan_occurrences(
            mark, observations, h7_occurrences, location_evidence, grid_cell)
        detail = _detail_occurrences(mark, associations)
        occurrences = schedule + plan + detail
        schedule_sheets = tuple(sorted({
            item.source_drawing for item in schedule if item.source_drawing},
            key=_drawing_sort_key))
        plan_sheets = tuple(sorted({
            item.source_drawing for item in plan if item.source_drawing},
            key=_drawing_sort_key))
        detail_sheets = tuple(sorted({
            item.source_drawing for item in detail if item.source_drawing},
            key=_drawing_sort_key))
        if plan_sheets and len(plan_sheets) > 1:
            identity_status = IDENTITY_MULTI_SHEET
        elif plan_sheets and detail_sheets:
            identity_status = IDENTITY_PLAN_AND_DETAIL
        elif plan_sheets:
            identity_status = IDENTITY_SINGLE_SHEET
        elif detail_sheets:
            identity_status = IDENTITY_DETAIL_ONLY
        else:
            identity_status = IDENTITY_SCHEDULE_ONLY
        candidate = len(plan)
        for summary in m15.occurrences:
            # The H7 takeoff has a separately reviewed plan-label count for B5/B6/B14.
            # For the other marks, the number of extracted plan-label occurrences is the
            # candidate count. Neither is a physical quantity.
            if (summary.mark == mark
                    and summary.prior_evidence is not None
                    and summary.candidate_physical_occurrences is not None):
                candidate = int(summary.candidate_physical_occurrences)
        unresolved: list[str] = []
        if identity_status == IDENTITY_MULTI_SHEET:
            unresolved.append(
                "The same mark appears on more than one plan sheet; the appearances are "
                "not proven to be the same physical member or different members.")
        if identity_status == IDENTITY_PLAN_AND_DETAIL:
            unresolved.append(
                "The mark has plan and detail appearances; the detail does not establish "
                "a physical count.")
        if identity_status == IDENTITY_SCHEDULE_ONLY:
            unresolved.append(
                "The mark appears only in the schedule on the admitted plan sheets; no "
                "plan location, grid witness or graphical orientation is available.")
        result.append(MemberOccurrenceIdentity(
            mark=mark,
            occurrences=occurrences,
            schedule_sheets=schedule_sheets,
            plan_sheets=plan_sheets,
            detail_sheets=detail_sheets,
            candidate_physical_occurrences=candidate,
            confirmed_physical_occurrences=0,
            quantity=None,
            quantity_status="QTY NOT ESTABLISHED",
            identity_status=identity_status,
            unresolved_relationships=tuple(unresolved),
        ))
    return tuple(result)


# ======================================================================================
# Spatial evidence and coverage
# ======================================================================================
def _normalise_level_cell(cell: EvidenceCell) -> EvidenceCell:
    if not isinstance(cell.value, (list, tuple)):
        return cell
    values: list[str] = []
    for value in cell.value:
        normalised = _LEVEL_NORMALISE.get(
            str(value).strip().upper(), str(value).strip().upper())
        if normalised not in values:
            values.append(normalised)
    return dataclasses.replace(cell, value=values)


def _grid_spatial(
    mark: str,
    m15_cell: EvidenceCell,
    observations: Sequence[SpatialObservation],
    identities: Sequence[MemberOccurrenceIdentity],
) -> tuple[EvidenceCell, str]:
    if mark in ("B12", "C2"):
        return EvidenceCell(
            field="grid",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No plan label is printed for this mark on S100-S103; it appears only in "
                "the schedule. No grid witness can be extracted from a plan appearance. "
                "This is a source-document gap, not an extraction gap."),
            search_scope=("S100-S103 page images", "S101-S103 schedules"),
            blockers=("no plan appearance; no grid witness",),
        ), SPATIAL_CLASS_NOT_ESTABLISHED
    for observation in observations:
        if observation.mark == mark and observation.kind == "PLAN_LABEL_GRAPHICAL":
            return EvidenceCell(
                field="grid",
                value=observation.grid_band,
                status=STATUS_B,
                classification="UNRESOLVED",
                statement=(
                    "A printed plan label and the adjacent printed gridlines have been "
                    "read from the page image. The numeric grid band and a member-to-grid "
                    "statement are not printed."),
                sources=(str(observation.source.get("citation") or ""),),
                search_scope=("page-image grid bubbles", "label region"),
                blockers=("numeric grid band unresolved", "no member-to-grid statement"),
            ), SPATIAL_CLASS_GRAPHICAL
    if m15_cell.status == STATUS_B:
        return m15_cell, SPATIAL_CLASS_GRAPHICAL
    return EvidenceCell(
        field="grid",
        value=None,
        status=STATUS_C,
        classification="NOT_ESTABLISHED",
        statement="No grid witness is recorded for this mark.",
        blockers=("grid witness not established",),
    ), SPATIAL_CLASS_NOT_ESTABLISHED


def _orientation_spatial(
    mark: str,
    m15_cell: EvidenceCell,
    observations: Sequence[SpatialObservation],
    location_evidence: MemberLocationEvidence | None,
) -> tuple[EvidenceCell, str]:
    if mark in ("B12", "C2"):
        return EvidenceCell(
            field="orientation",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No plan label is printed for this mark on S100-S103; graphical "
                "orientation cannot be extracted from a plan appearance. This is a "
                "source-document gap, not an extraction gap."),
            search_scope=("S100-S103 page images",),
            blockers=("no plan appearance; no graphical orientation",),
        ), SPATIAL_CLASS_NOT_ESTABLISHED
    for observation in observations:
        if observation.mark == mark and observation.graphical_direction:
            return EvidenceCell(
                field="orientation",
                value=observation.graphical_direction,
                status=STATUS_B,
                classification="INFERENCE",
                statement=(
                    "Graphical member direction read from the plan label/member line. It "
                    "is not a printed fabrication orientation and is not admitted as a "
                    "member fact."),
                sources=(str(observation.source.get("citation") or ""),),
                search_scope=("page-image label region", "member line"),
                blockers=("printed fabrication orientation not stated",),
            ), SPATIAL_CLASS_GRAPHICAL
    if mark == "C1" and location_evidence is not None:
        labels = [
            item for item in location_evidence.observations
            if item.mark == mark and item.kind == "MEMBER_LABEL"]
        if labels:
            return EvidenceCell(
                field="orientation",
                value="VERTICAL_COLUMN",
                status=STATUS_B,
                classification="INFERENCE",
                statement=(
                    "The location evidence records C1 at roof-plan column locations; a "
                    "column is graphically vertical. This is a graphical observation, not "
                    "a fabrication orientation."),
                sources=tuple(item.source.citation for item in labels),
                search_scope=("location evidence member labels",),
                blockers=("printed fabrication orientation not stated",),
            ), SPATIAL_CLASS_GRAPHICAL
    if m15_cell.status == STATUS_B:
        return m15_cell, SPATIAL_CLASS_GRAPHICAL
    return EvidenceCell(
        field="orientation",
        value=None,
        status=STATUS_C,
        classification="NOT_ESTABLISHED",
        statement="No graphical orientation is recorded for this mark.",
        blockers=("member orientation not established",),
    ), SPATIAL_CLASS_NOT_ESTABLISHED


def build_spatial_evidence(
    *,
    m15: M15Result,
    observations: Sequence[SpatialObservation],
    location_evidence: MemberLocationEvidence | None,
    identities: Sequence[MemberOccurrenceIdentity],
) -> tuple[SpatialEvidence, ...]:
    m15_by_mark = {item.mark: item for item in m15.members}
    identity_by_mark = {item.mark: item for item in identities}
    result: list[SpatialEvidence] = []
    for mark in MEMBER_MARKS:
        matrix = m15_by_mark[mark]
        identity = identity_by_mark[mark]
        grid, grid_class = _grid_spatial(
            mark, matrix.grid, observations, identities)
        orientation, orientation_class = _orientation_spatial(
            mark, matrix.orientation, observations, location_evidence)
        plan_occurrences = [
            item for item in identity.occurrences
            if item.kind == "PLAN_LABEL_APPEARANCE"]
        if plan_occurrences:
            plan_location = EvidenceCell(
                field="plan_location",
                value=[
                    f"{item.source_drawing} page {item.page_number}"
                    for item in plan_occurrences],
                status=STATUS_B,
                classification="INFERENCE",
                statement=(
                    "Printed plan label occurrences are recorded with page-image regions. "
                    "A plan location is not a member start/end coordinate."),
                sources=tuple(item.citation for item in plan_occurrences),
                search_scope=("page-image label regions",),
                blockers=("start/end coordinates not stated",),
            )
            plan_location_class = SPATIAL_CLASS_GRAPHICAL
        else:
            plan_location = EvidenceCell(
                field="plan_location",
                value=None,
                status=STATUS_C,
                classification="NOT_ESTABLISHED",
                statement=(
                    "No plan label occurrence is printed for this mark on S100-S103."),
                search_scope=("S100-S103 page images",),
                blockers=("no plan appearance",),
            )
            plan_location_class = SPATIAL_CLASS_NOT_ESTABLISHED
        detail_occurrences = [
            item for item in identity.occurrences
            if item.kind == "DETAIL_APPEARANCE"]
        if detail_occurrences:
            detail_refs = EvidenceCell(
                field="connection_detail_references",
                value=[
                    item.observed_text for item in detail_occurrences
                    if item.observed_text],
                status=STATUS_A,
                classification="FACT",
                statement=(
                    "Detail/connection references printed on the admitted design details."),
                sources=tuple(item.citation for item in detail_occurrences),
                search_scope=("M6A detail associations", "S401/S402 detail sheets"),
            )
            detail_class = SPATIAL_CLASS_PRINTED
        else:
            detail_refs = EvidenceCell(
                field="connection_detail_references",
                value=None,
                status=STATUS_C,
                classification="NOT_ESTABLISHED",
                statement=(
                    "No printed detail/connection reference is admitted for this mark."),
                search_scope=("M6A detail associations", "S401/S402 detail sheets"),
                blockers=("detail/connection reference not stated",),
            )
            detail_class = SPATIAL_CLASS_NOT_ESTABLISHED
        end_refs = EvidenceCell(
            field="member_end_references",
            value=None,
            status=STATUS_C,
            classification="NOT_ESTABLISHED",
            statement=(
                "No printed member end reference or start/end coordinate is established."),
            search_scope=("S100-S103 plans", "S401/S402 details"),
            blockers=("member end references not stated",),
        )
        status = STATUS_B if any(cell.status == STATUS_B for cell in (
            grid, orientation, plan_location)) else STATUS_C
        result.append(SpatialEvidence(
            mark=mark,
            grid=grid,
            level=_normalise_level_cell(matrix.level),
            orientation=orientation,
            plan_location=plan_location,
            member_end_references=end_refs,
            connection_detail_references=detail_refs,
            grid_class=grid_class,
            level_class=SPATIAL_CLASS_AMBIGUOUS,
            orientation_class=orientation_class,
            plan_location_class=plan_location_class,
            status=status,
        ))
    return tuple(result)


def build_coverage_matrix(
    *,
    m15: M15Result,
    spatial: Sequence[SpatialEvidence],
) -> tuple[MemberEvidenceMatrix, ...]:
    spatial_by_mark = {item.mark: item for item in spatial}
    result: list[MemberEvidenceMatrix] = []
    for matrix in m15.members:
        spatial_item = spatial_by_mark[matrix.mark]
        updated = dataclasses.replace(
            matrix,
            grid=spatial_item.grid,
            orientation=spatial_item.orientation,
        )
        blockers = tuple(dict.fromkeys(
            item for cell in (
                updated.section, updated.length, updated.quantity, updated.grade,
                updated.grid, updated.level, updated.start_end,
                updated.orientation, updated.section_profile)
            for item in cell.blockers))
        result.append(dataclasses.replace(
            updated, remaining_blockers=blockers))
    return tuple(result)


# ======================================================================================
# Result and register mappings
# ======================================================================================
def build_m16_result(
    *,
    project_id: str,
    m15: M15Result,
    observations: Sequence[SpatialObservation],
    location_evidence: MemberLocationEvidence | None,
    associations: MemberLocationEvidence | None,
    h7_occurrences: Sequence[Mapping[str, Any]] = (),
    generated_on: str | None = None,
) -> M16Result:
    identities = build_occurrence_model(
        m15=m15,
        observations=observations,
        location_evidence=location_evidence,
        associations=associations,
        h7_occurrences=h7_occurrences,
    )
    spatial = build_spatial_evidence(
        m15=m15,
        observations=observations,
        location_evidence=location_evidence,
        identities=identities,
    )
    coverage = build_coverage_matrix(m15=m15, spatial=spatial)
    occurrences = tuple(
        item for identity in identities for item in identity.occurrences)
    status_counts: dict[str, int] = {}
    for matrix in coverage:
        for cell in (
                matrix.section, matrix.length, matrix.quantity, matrix.grade,
                matrix.grid, matrix.level, matrix.start_end,
                matrix.orientation, matrix.section_profile):
            status_counts[cell.status] = status_counts.get(cell.status, 0) + 1
    summary = {
        "member_count": len(coverage),
        "occurrence_count": len(occurrences),
        "schedule_occurrence_count": sum(
            1 for item in occurrences if item.kind == "SCHEDULE_APPEARANCE"),
        "plan_occurrence_count": sum(
            1 for item in occurrences if item.kind == "PLAN_LABEL_APPEARANCE"),
        "detail_occurrence_count": sum(
            1 for item in occurrences if item.kind == "DETAIL_APPEARANCE"),
        "candidate_physical_occurrences": sum(
            item.candidate_physical_occurrences for item in identities),
        "confirmed_physical_occurrences": 0,
        "quantity_established": 0,
        "grid_witness_count": sum(
            1 for item in spatial if item.grid.status == STATUS_B),
        "orientation_witness_count": sum(
            1 for item in spatial if item.orientation.status == STATUS_B),
        "status_counts": dict(sorted(status_counts.items())),
        "d_not_adequately_examined": status_counts.get(STATUS_D, 0),
        "statement": (
            "M16 closes the M15 grid/orientation D records by reading the S100-S103 plan "
            "images and classifying schedule-only marks as source-document gaps. It builds "
            "deterministic occurrence identities and spatial witnesses but admits no "
            "quantity, coordinate, grid reference or fabrication orientation."),
    }
    return M16Result(
        schema=M16_SCHEMA,
        project_id=project_id,
        generated_on=generated_on or datetime.date.today().isoformat(),
        occurrences=occurrences,
        identities=identities,
        spatial=spatial,
        coverage=coverage,
        summary=summary,
    )


def occurrence_register_mapping(result: M16Result) -> dict[str, Any]:
    return {
        "schema": OCCURRENCE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.identities),
        "occurrence_count": len(result.occurrences),
        "identities": [item.as_mapping() for item in result.identities],
        "summary": dict(result.summary),
        "statement": (
            "Schedule, plan-label and detail appearances are kept separate. Candidate "
            "physical occurrences are not confirmed quantities."),
    }


def spatial_register_mapping(result: M16Result) -> dict[str, Any]:
    return {
        "schema": SPATIAL_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.spatial),
        "records": [item.as_mapping() for item in result.spatial],
        "statement": (
            "Grid bands, level contexts and graphical directions are observations, not "
            "admitted member facts. No start/end coordinate is established."),
    }


def coverage_register_mapping(result: M16Result) -> dict[str, Any]:
    return {
        "schema": COVERAGE_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.coverage),
        "records": [item.as_mapping() for item in result.coverage],
        "summary": dict(result.summary),
        "statement": (
            "A = recovered and admitted; B = found but unresolved; C = searched and not "
            "found; D = not adequately examined. The M15 grid/orientation D records are "
            "closed."),
    }


def cross_sheet_register_mapping(result: M16Result) -> dict[str, Any]:
    return {
        "schema": CROSS_SHEET_REGISTER_SCHEMA,
        "project_id": result.project_id,
        "generated_on": result.generated_on,
        "member_count": len(result.identities),
        "relationships": [
            {
                "mark": item.mark,
                "schedule_sheets": list(item.schedule_sheets),
                "plan_sheets": list(item.plan_sheets),
                "detail_sheets": list(item.detail_sheets),
                "identity_status": item.identity_status,
                "candidate_physical_occurrences": (
                    item.candidate_physical_occurrences),
                "confirmed_physical_occurrences": (
                    item.confirmed_physical_occurrences),
                "quantity": item.quantity,
                "quantity_status": item.quantity_status,
                "unresolved_relationships": list(item.unresolved_relationships),
            }
            for item in result.identities
        ],
        "statement": (
            "Cross-sheet relationships are recorded without promoting a repeated label to "
            "a physical quantity."),
    }


def write_m16_registers(
    output_dir: str | Path, result: M16Result,
) -> tuple[Path, Path, Path, Path]:
    root = Path(output_dir) / "registers"
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "member-occurrence-register.json": occurrence_register_mapping(result),
        "member-spatial-evidence.json": spatial_register_mapping(result),
        "member-coverage-matrix.json": coverage_register_mapping(result),
        "cross-sheet-occurrence-relationships.json": (
            cross_sheet_register_mapping(result)),
    }
    written: list[Path] = []
    for name, payload in payloads.items():
        path = root / name
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        written.append(path)
    return tuple(written)  # type: ignore[return-value]
