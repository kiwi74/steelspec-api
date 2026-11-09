"""M1.56H7 — SARSFIELD MEMBER OCCURRENCE MAPPING AND FABRICATION TAKEOFF.

WHAT THIS IS
============
A commercial-facing member occurrence schedule built from the real Sarsfield drawings.  It
turns the H6 member/connection register into:

  * one row per PRINTED PLAN OCCURRENCE (not per schedule row);
  * the sheet, revision, page, grid witness and source region;
  * the dimension status (none of the S101/S102 plans prints a member dimension chain);
  * the quantity status (QTY NOT ESTABLISHED where the drawing does not support a count);
  * the fabrication blockers.

It also records the exterior ST2 stair geometry that C-07.74 actually prints, and a clearly
labelled DERIVED geometric pitch estimate.  The derived estimate is never presented as a
printed or fabrication dimension.

WHAT THIS IS NOT
================
No fabrication drawings, no member cut lengths, no cut angles, no end preparations, no hole
positions, no connection designs, no steel grades, no quantities that the drawings do not
support, no human confirmation and no fabrication authority.

HONESTY RULES
=============
  * A schedule row is not a physical member instance.
  * Two labels on the same beam line are one candidate occurrence, not two.
  * The same mark on two sheets is not automatically two physical members, and not
    automatically one.
  * A printed gridline is location evidence; the numeric band is recorded only where a
    printed numeric bubble supports it.
  * A scaled or derived length is never labelled PRINTED or fabrication.
  * When the drawings do not support a quantity or length, the schedule says so.

NO PRODUCTION ACCESS
====================
No database, Supabase, migration, catalogue, deployment, CAD, drawing or fabrication output.
The registered PDFs are read locally and existing evidence is read-only.
"""
from __future__ import annotations

import csv
import dataclasses
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    A1_ARCHITECTURAL_SOURCE_ID,
    A3_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (
    ARCHITECTURAL_COORDINATION_SCHEMA,
    verify_architectural_observations,
)
from app.cad_engine.component_evidence import (
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    OBSERVATION_KIND_TEXT,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_NOT_REQUIRED,
    VALUE_STRING,
    FieldSource,
    ObservationSource,
    PageObservation,
    TypedObservationValue,
    admit_page_observation,
    page_and_crop_image_evidence_with_bytes,
    page_observation_dict,
)
from app.cad_engine.member_assembly_resolution import (
    ASSEMBLY_DIFFERENT_PHYSICAL_STAIRS,
    ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
    ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED,
    ASSEMBLY_UNRESOLVED,
    MEMBER_ASSEMBLY_SCHEMA,
    MEMBER_B5,
    MEMBER_B6,
    MEMBER_B14,
    MEMBER_IDENTITY_ARCHITECTURAL_ONLY,
    MEMBER_ST2_STRINGERS,
    build_member_assembly_report,
)
from app.cad_engine.stair_identity_reconciliation import (
    IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE,
    STAIR_RECONCILIATION_SCHEMA,
    TEXT_FACTS_BY_SHEET as H5_TEXT_FACTS_BY_SHEET,
    TEXT_SHEETS as H5_TEXT_SHEETS,
)
from app.cad_engine.structural_evidence_verification import (
    FACTS_BY_SHEET as H4_FACTS_BY_SHEET,
    SHEETS as H4_SHEETS,
    STRUCTURAL_VERIFICATION_SCHEMA,
    StructuralFact,
    verify_structural_observations,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

MEMBER_TAKEOFF_SCHEMA = "steelspec-member-occurrence-takeoff-1"
MEMBER_TAKEOFF_VERSION = "1.0.0"
H7_RENDER_DPI = 150
H7_EXTRACTION_VERSION = (
    "M1.56H7 text-layer / AI vision reading (Claude), 2026-11-04; "
    "registered architectural and structural PDFs rendered deterministically at 150 dpi")

A1_SOURCE_ID = A1_ARCHITECTURAL_SOURCE_ID
A3_SOURCE_ID = A3_ARCHITECTURAL_SOURCE_ID
STRUCTURAL_SOURCE_ID = STRUCTURAL_DESIGN_SOURCE_ID

#: Grid witness outcomes.
GRID_ESTABLISHED = "GRID_LOCATION_ESTABLISHED"
GRID_PARTIAL = "GRID_LOCATION_PARTIAL_ONE_AXIS_UNRESOLVED"
GRID_UNRESOLVED = "GRID_LOCATION_UNRESOLVED"

#: Occurrence outcomes.
OCCURRENCE_PRINTED_LABEL = "PRINTED_LABEL_OCCURRENCE"
OCCURRENCE_REPEATED_SAME_LINE = "REPEATED_MARK_SAME_SHEET_SAME_LINE"
OCCURRENCE_ARCHITECTURAL_ONLY = \
    "ARCHITECTURAL_OCCURRENCE_NO_STRUCTURAL_MARK"
OCCURRENCE_PHYSICAL_UNRESOLVED = "PHYSICAL_INSTANCE_UNRESOLVED"

#: Dimension outcomes.
LENGTH_NOT_ESTABLISHED = "NOT_ESTABLISHED"
LENGTH_PRINTED = "PRINTED"
LENGTH_DIMENSIONED_SUPPORT_ONLY = "DIMENSIONED_SUPPORT_SPACING_ONLY"
LENGTH_DERIVED = "DERIVED_GEOMETRIC_ESTIMATE"
DERIVED_STATUS = "DERIVED_GEOMETRIC_ESTIMATE_NOT_A_FABRICATION_DIMENSION"

#: Quantity outcomes.
QTY_NOT_ESTABLISHED = "QTY NOT ESTABLISHED"
QTY_PRINTED_ARCHITECTURAL_ONLY = "PRINTED_ARCHITECTURAL_QUANTITY_ONLY"

#: The H5 A3 p57 facts needed for the ST2 geometry record.
_ST2_GEOMETRY_FACT_IDS = (
    "A3-P57-RISERS",
    "A3-P57-TREADS",
    "A3-P57-GOING",
    "A3-P57-WIDTH",
    "A3-P57-STRINGERS",
)

_S101 = H4_SHEETS[0]
_S102 = H4_SHEETS[1]

H7_GRID_FACTS: tuple[StructuralFact, ...] = (
    StructuralFact(
        observation_id="S101-P4-GRID-K-B6-WITNESS",
        sheet_label=_S101.label,
        field_name="gridline_k_b6_witness",
        field_family=FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
        value_type=VALUE_STRING,
        value="K gridline printed; B6 label east of K",
        unit=None,
        region=(0.62, 0.09, 0.73, 0.23),
        region_reference="S101 plan — circled gridline K and the B6 beam label",
        detail_reference="upper-right framing; S401 detail 22 and S301 detail 9 nearby",
        visual_observation=(
            "The S101 plan prints the circled gridline K and a vertical gridline through "
            "it. The B6 beam label and the second B6 label on the same beam line lie east "
            "of the K gridline."),
        interpretation=(
            "The B6 plan label is located east of printed gridline K. The horizontal "
            "numeric grid band is not established by this crop."),
        mark="B6",
    ),
    StructuralFact(
        observation_id="S102-P5-GRID-C-D-B5-WITNESS",
        sheet_label=_S102.label,
        field_name="gridlines_c_d_b5_witness",
        field_family=FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
        value_type=VALUE_STRING,
        value="C and D gridlines printed; B5 between them",
        unit=None,
        region=(0.30, 0.09, 0.42, 0.34),
        region_reference="S102 plan — circled gridlines C and D around the B5 label",
        detail_reference="upper level plan; B7/B4/B8/B10/B9/B11/B3 adjacent",
        visual_observation=(
            "The S102 plan prints the circled gridlines C and D with their vertical "
            "gridlines. The B5 beam label lies between the C and D gridlines."),
        interpretation=(
            "The B5 plan label is located between printed gridlines C and D. The numeric "
            "grid band is not established by this crop."),
        mark="B5",
    ),
    StructuralFact(
        observation_id="S102-P5-GRID-E-H-B6-WITNESS",
        sheet_label=_S102.label,
        field_name="gridlines_e_h_b6_witness",
        field_family=FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
        value_type=VALUE_STRING,
        value="E/F/G/H gridlines printed; B6 at/near G",
        unit=None,
        region=(0.45, 0.09, 0.57, 0.41),
        region_reference="S102 plan — circled gridlines E, F, G and H around the B6 label",
        detail_reference="upper level plan; B8 labels adjacent; B3 nearby",
        visual_observation=(
            "The S102 plan prints the circled gridlines E, F, G and H with their vertical "
            "gridlines. The B6 beam label lies at/near the G gridline, between F and H."),
        interpretation=(
            "The B6 plan label is located at/near printed gridline G, between F and H. "
            "The numeric grid band is not established by this crop."),
        mark="B6",
    ),
)


# --------------------------------------------------------------------------------------
# Observation builders
# --------------------------------------------------------------------------------------
def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _obs(
    observations: Sequence[PageObservation], observation_id: str,
) -> PageObservation:
    for observation in observations:
        if observation.observation_id == observation_id:
            return observation
    raise ValueError(f"unknown observation {observation_id!r}.")


def _sheet(label: str) -> Any:
    for sheet in H4_SHEETS:
        if sheet.label == label:
            return sheet
    raise ValueError(f"unknown structural sheet {label!r}.")


def _source_bytes(
    source_bytes_by_source: Mapping[str, bytes | bytearray], source_id: str,
) -> bytes | bytearray:
    data = source_bytes_by_source.get(source_id)
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(
            f"no source bytes supplied for {source_id!r}; the actual admitted PDF is "
            "required, not an address.")
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    if registered is None:
        raise ValueError(f"{source_id!r} is not a registered source.")
    observed = source_document_sha256_of_bytes(data)
    if observed != registered.content_sha256:
        raise ValueError(
            f"{source_id!r} hashes to {observed}, not the registered "
            f"{registered.content_sha256}.")
    return data


def _build_structural_observation(
    sheet: Any, fact: StructuralFact, data: bytes | bytearray, *, dpi: int,
) -> PageObservation:
    page_image, crop_image, _, _ = page_and_crop_image_evidence_with_bytes(
        data, sheet.page_number, fact.region, dpi=dpi,
        reference_prefix=f"{sheet.source_id}:{sheet.page_number}:{fact.observation_id}",
        source_id=sheet.source_id)
    field_source = FieldSource(
        source_id=sheet.source_id,
        document_sha256=sheet.document_sha256,
        drawing_number=sheet.drawing_number,
        page_number=sheet.page_number,
        revision=sheet.revision,
        field=fact.field_name,
        detail_reference=fact.detail_reference,
        location=fact.region_reference,
        interpretation=fact.interpretation,
        scope_limitation=fact.scope_limitation,
    )
    return PageObservation(
        schema=PAGE_OBSERVATION_SCHEMA,
        version=PAGE_OBSERVATION_VERSION,
        admission=None,
        observation_id=fact.observation_id,
        discipline=DISCIPLINE_STRUCTURAL,
        field_family=fact.field_family,
        intended_use=INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
        field_name=fact.field_name,
        observed_value=TypedObservationValue(
            fact.value_type, fact.value, fact.unit),
        observation_kind=OBSERVATION_KIND_VISUAL,
        extraction_method=EXTRACTION_VISION_MODEL,
        extraction_version=f"H7 vision; {H7_EXTRACTION_VERSION}",
        source=ObservationSource(
            document_name=sheet.document_name,
            page_count=sheet.page_count,
            role=SOURCE_ROLE_DESIGN_STRUCTURAL,
            field_source=field_source,
            view_reference=(
                f"{sheet.drawing_number} rev {sheet.revision} — "
                f"{sheet.drawing_title}"),
            region_reference=fact.region_reference,
        ),
        page_image=page_image,
        crop_image=crop_image,
        evidence_classification=fact.evidence_classification,
        review_status=REVIEW_AI_AWAITING_REVIEW,
        comparison_status=COMPARISON_NOT_COMPARED,
        conflict_status=CONFLICT_NONE,
        visual_observation=fact.visual_observation,
        revision_text_observation=None,
        notes=(
            "Real registered structural source; the sheet is scanned and has no text "
            "layer.",
            "This is an AI VISION_MODEL reading awaiting human review; it is not a human "
            "confirmation and never grants fabrication authority.",
            "The gridline is location evidence; it is not a member dimension.",
        ),
    )


def _build_text_observation(
    sheet: Any, fact: Any, data: bytes | bytearray, *, dpi: int,
) -> PageObservation:
    page_image, crop_image, _, _ = page_and_crop_image_evidence_with_bytes(
        data, sheet.page_number, fact.region, dpi=dpi,
        reference_prefix=f"{sheet.source_id}:{sheet.page_number}:{fact.observation_id}",
        source_id=sheet.source_id)
    field_source = FieldSource(
        source_id=sheet.source_id,
        document_sha256=sheet.document_sha256,
        drawing_number=sheet.drawing_number,
        page_number=sheet.page_number,
        revision=sheet.revision,
        field=fact.field_name,
        detail_reference=fact.detail_reference,
        location=fact.region_reference,
        interpretation=fact.interpretation,
        scope_limitation=fact.scope_limitation,
    )
    return PageObservation(
        schema=PAGE_OBSERVATION_SCHEMA,
        version=PAGE_OBSERVATION_VERSION,
        admission=None,
        observation_id=fact.observation_id,
        discipline=DISCIPLINE_ARCHITECTURAL,
        field_family=fact.field_family,
        intended_use=fact.intended_use,
        field_name=fact.field_name,
        observed_value=TypedObservationValue(
            fact.value_type, fact.value, fact.unit),
        observation_kind=OBSERVATION_KIND_TEXT,
        extraction_method=EXTRACTION_TEXT_LAYER,
        extraction_version=f"H7 text-layer; {H7_EXTRACTION_VERSION}",
        source=ObservationSource(
            document_name=sheet.document_name,
            page_count=sheet.page_count,
            role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
            field_source=field_source,
            view_reference=(
                f"{sheet.drawing_number} rev {sheet.revision} — "
                f"{sheet.drawing_title}"),
            region_reference=fact.region_reference,
        ),
        page_image=page_image,
        crop_image=crop_image,
        evidence_classification=fact.evidence_classification,
        review_status=REVIEW_NOT_REQUIRED,
        comparison_status=COMPARISON_NOT_COMPARED,
        conflict_status=CONFLICT_NONE,
        text_observation=fact.text_observation,
        revision_text_observation=sheet.revision_text,
        notes=(
            "Exact text-layer observation from the real registered architectural PDF; "
            "mechanically verified against the page text, drawing number, revision and "
            "deterministic page/crop hashes.",
            "This is not an AI interpretation and not a human confirmation.",
        ),
    )


def build_takeoff_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H7_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Build the H7 grid witnesses and the A3 p57 ST2 geometry facts."""
    structural_data = _source_bytes(
        source_bytes_by_source, STRUCTURAL_SOURCE_ID)
    structural = [
        _build_structural_observation(
            _sheet(fact.sheet_label), fact, structural_data, dpi=dpi)
        for fact in H7_GRID_FACTS
    ]
    a3p57 = next(
        sheet for sheet in H5_TEXT_SHEETS
        if sheet.label == "a3_p57_c_07_74")
    a3_data = _source_bytes(source_bytes_by_source, a3p57.source_id)
    architectural = [
        _build_text_observation(a3p57, fact, a3_data, dpi=dpi)
        for fact in H5_TEXT_FACTS_BY_SHEET[a3p57.label]
        if fact.observation_id in _ST2_GEOMETRY_FACT_IDS
    ]
    return tuple(architectural + structural)


def build_member_takeoff_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H7_RENDER_DPI,
) -> "MemberTakeoffReport":
    h6 = build_member_assembly_report(source_bytes_by_source, dpi=dpi)
    new_observations = tuple(
        admit_page_observation(observation)
        for observation in build_takeoff_observations(
            source_bytes_by_source, dpi=dpi))
    architectural = tuple(
        observation for observation in new_observations
        if observation.discipline == DISCIPLINE_ARCHITECTURAL)
    structural = tuple(
        observation for observation in new_observations
        if observation.discipline == DISCIPLINE_STRUCTURAL)
    new_verifications = (
        verify_architectural_observations(
            architectural, source_bytes_by_source)
        + verify_structural_observations(
            structural, source_bytes_by_source, sheets=H4_SHEETS)
    )
    observations = h6.observations + new_observations
    verifications = h6.verifications + new_verifications
    occurrences = build_occurrences(h6, observations)
    mark_summaries = build_mark_summaries(h6, occurrences)
    derived_geometry = build_st2_derived_geometry(observations)
    return MemberTakeoffReport(
        observations=observations,
        verifications=verifications,
        occurrences=occurrences,
        mark_summaries=mark_summaries,
        derived_geometry=derived_geometry,
        fabrication_blockers=_fabrication_blockers(),
        unresolved_facts=_unresolved_facts(),
    )


# --------------------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MemberOccurrence:
    """One printed plan occurrence.  It is not a quantity and not a fabrication line."""

    occurrence_id: str
    mark: str
    section: str
    sheet: str
    revision: str
    page: int
    grid_location: str
    grid_assignment_status: str
    adjacent_gridlines: tuple[str, ...]
    grid_witness_observation_ids: tuple[str, ...]
    plan_region: tuple[float, float, float, float]
    label_observation_id: str
    printed_label_count: int
    occurrence_status: str
    adjacent_printed_marks: tuple[str, ...]
    printed_dimensions: tuple[str, ...]
    dimension_reference: str | None
    length_status: str
    member_length_mm: float | None
    support_to_support_status: str
    support_to_support_mm: float | None
    orientation_on_plan: str
    quantity_status: str
    quantity: int | None
    review_status: str
    source_observation_ids: tuple[str, ...]
    fabrication_blockers: tuple[str, ...]
    notes: tuple[str, ...]
    fabrication_authority: bool = False
    fabrication_ready: bool = False

    def __post_init__(self) -> None:
        for name in ("occurrence_id", "mark", "section", "sheet", "revision",
                     "grid_location", "grid_assignment_status", "occurrence_status",
                     "length_status", "support_to_support_status",
                     "orientation_on_plan", "quantity_status", "review_status"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"MemberOccurrence.{name} must be a non-empty string.")
        if not (isinstance(self.page, int) and self.page > 0):
            raise ValueError("page must be a positive whole number.")
        if self.fabrication_authority:
            raise ValueError("a member occurrence cannot authorise fabrication.")
        if self.fabrication_ready:
            raise ValueError("H7 does not establish a fabrication-ready occurrence.")
        if self.member_length_mm is not None:
            raise ValueError(
                "H7 has no printed member length; a member length cannot be attached "
                "to an occurrence without a printed dimension reference.")
        if self.length_status in (LENGTH_PRINTED, LENGTH_DERIVED):
            raise ValueError(
                "H7 occurrences carry no printed or derived member length; the ST2 "
                "derived estimate is recorded separately and is not a takeoff dimension.")
        if self.support_to_support_mm is not None:
            raise ValueError(
                "H7 has no printed support-to-support dimension; the plans carry "
                "gridlines, not member dimension chains.")
        if self.quantity is not None:
            raise ValueError(
                "H7 does not establish a per-occurrence quantity; a printed label "
                "occurrence is not a physical instance count.")
        if self.quantity_status != QTY_NOT_ESTABLISHED:
            raise ValueError(
                f"an occurrence quantity status must be {QTY_NOT_ESTABLISHED!r}.")
        if self.grid_assignment_status in (GRID_ESTABLISHED, GRID_PARTIAL) \
                and not self.grid_witness_observation_ids:
            raise ValueError(
                "a grid assignment needs the printed gridline witness observation ids.")
        if self.printed_label_count < 1:
            raise ValueError("printed_label_count must be at least 1.")

    def as_dict(self) -> dict[str, Any]:
        payload = dataclasses.asdict(self)
        payload["adjacent_gridlines"] = list(self.adjacent_gridlines)
        payload["grid_witness_observation_ids"] = list(
            self.grid_witness_observation_ids)
        payload["plan_region"] = list(self.plan_region)
        payload["adjacent_printed_marks"] = list(self.adjacent_printed_marks)
        payload["printed_dimensions"] = list(self.printed_dimensions)
        payload["source_observation_ids"] = list(self.source_observation_ids)
        payload["fabrication_blockers"] = list(self.fabrication_blockers)
        payload["notes"] = list(self.notes)
        payload["derived_geometry"] = None
        return payload


@dataclasses.dataclass(frozen=True)
class MarkTakeoffSummary:
    """One mark across its printed occurrences; never a fabricated quantity."""

    mark: str
    section: str
    printed_label_occurrences: int
    candidate_physical_occurrences: int
    occurrence_status: str
    cross_sheet_identity_status: str
    quantity_status: str
    quantity: int | None
    architectural_quantity: int | None
    architectural_quantity_basis: str | None
    length_status: str
    review_status: str
    fabrication_blockers: tuple[str, ...]
    fabrication_authority: bool = False
    fabrication_ready: bool = False

    def __post_init__(self) -> None:
        for name in ("mark", "section", "occurrence_status",
                     "cross_sheet_identity_status", "quantity_status",
                     "length_status", "review_status"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"MarkTakeoffSummary.{name} must be non-empty.")
        if self.fabrication_authority:
            raise ValueError("a mark summary cannot authorise fabrication.")
        if self.fabrication_ready:
            raise ValueError("H7 does not establish a fabrication-ready mark.")
        if self.quantity is not None:
            raise ValueError(
                "H7 does not establish a member quantity; printed label count is not "
                "a physical quantity.")
        if self.quantity_status != QTY_NOT_ESTABLISHED:
            raise ValueError(
                f"a mark quantity status must be {QTY_NOT_ESTABLISHED!r}.")
        if self.architectural_quantity is not None:
            if self.architectural_quantity_basis is None:
                raise ValueError(
                    "an architectural quantity needs its printed basis.")
            if self.quantity is not None:
                raise ValueError(
                    "an architectural quantity is not a structural member quantity.")
        if self.length_status in (LENGTH_PRINTED, LENGTH_DERIVED):
            raise ValueError("H7 marks carry no printed or derived member length.")
        if self.printed_label_occurrences < 1:
            raise ValueError("printed_label_occurrences must be at least 1.")
        if self.candidate_physical_occurrences < 1:
            raise ValueError("candidate_physical_occurrences must be at least 1.")

    def as_dict(self) -> dict[str, Any]:
        payload = dataclasses.asdict(self)
        payload["fabrication_blockers"] = list(self.fabrication_blockers)
        return payload


@dataclasses.dataclass(frozen=True)
class DerivedGeometry:
    """A clearly labelled geometric estimate; never a fabrication dimension."""

    reference_id: str
    basis_observation_ids: tuple[str, ...]
    risers: int
    riser_mm: float
    treads: int
    tread_mm: float
    going_mm: float
    width_mm: float
    total_rise_mm: float
    total_going_mm: float
    pitch_length_mm: float
    pitch_angle_deg: float
    status: str = DERIVED_STATUS
    statement: str = (
        "Derived from the printed equal risers, equal treads and going. It assumes no "
        "landing or end allowance and does not establish a stringer cut length, cut "
        "angle, end preparation or connection. It is not a fabrication dimension.")

    def __post_init__(self) -> None:
        if self.status != DERIVED_STATUS:
            raise ValueError(
                "a derived geometry record must carry the derived-estimate status.")
        if self.fabrication_dimension:
            raise ValueError("derived geometry is not a fabrication dimension.")

    @property
    def fabrication_dimension(self) -> bool:
        return False

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "basis_observation_ids": list(self.basis_observation_ids),
            "risers": self.risers,
            "riser_mm": self.riser_mm,
            "treads": self.treads,
            "tread_mm": self.tread_mm,
            "going_mm": self.going_mm,
            "width_mm": self.width_mm,
            "total_rise_mm": self.total_rise_mm,
            "total_going_mm": self.total_going_mm,
            "pitch_length_mm": self.pitch_length_mm,
            "pitch_angle_deg": self.pitch_angle_deg,
            "status": self.status,
            "statement": self.statement,
            "fabrication_dimension": False,
            "stringer_section": "250PFC (architectural only)",
            "structural_design_status": (
                "NO_STRUCTURAL_MEMBER_MARK_OR_SECTION_LOCATED"),
            "stringer_cut_length_status": LENGTH_NOT_ESTABLISHED,
            "end_preparation_status": LENGTH_NOT_ESTABLISHED,
        }


# --------------------------------------------------------------------------------------
# Builders
# --------------------------------------------------------------------------------------
def build_occurrences(
    h6_report: Any,
    observations: Sequence[PageObservation],
) -> tuple[MemberOccurrence, ...]:
    b5_plan = _obs(observations, "S102-P5-B5-PLAN-LABEL")
    b6_s101_plan = _obs(observations, "S101-P4-B6-PLAN-LABEL")
    b6_s102_plan = _obs(observations, "S102-P5-B6-PLAN-LABEL")
    b14_plan = _obs(observations, "S101-P4-B14-STRINGER")
    st2_label = _obs(observations, "A1-P8-ST2")

    b5 = h6_report.members[MEMBER_B5]
    b6 = h6_report.members[MEMBER_B6]
    b14 = h6_report.members[MEMBER_B14]
    st2 = h6_report.members[MEMBER_ST2_STRINGERS]

    common_notes = (
        "A printed plan label is a location occurrence, not a quantity and not a "
        "member cut length.",
        "No member dimension chain is printed on S101/S102.",
    )
    common_blockers = (
        "member length and support-to-support distance are not printed",
        "quantity and unique physical instance are not established",
        "the structural reading is AI_AWAITING_REVIEW",
    )
    return (
        MemberOccurrence(
            occurrence_id="B5-S102-LABEL-1",
            mark=MEMBER_B5,
            section=b5.section,
            sheet="S102",
            revision="F",
            page=5,
            grid_location=(
                "Between printed gridlines C and D; numeric grid band unresolved"),
            grid_assignment_status=GRID_PARTIAL,
            adjacent_gridlines=("C", "D"),
            grid_witness_observation_ids=(
                "S102-P5-GRID-C-D-B5-WITNESS",),
            plan_region=tuple(b5_plan.crop_image.region or (0.0, 0.0, 0.0, 0.0)),
            label_observation_id=b5_plan.observation_id,
            printed_label_count=1,
            occurrence_status=OCCURRENCE_PRINTED_LABEL,
            adjacent_printed_marks=(
                "B7", "B4", "B8", "B10", "B9", "B11", "B3"),
            printed_dimensions=(),
            dimension_reference=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            member_length_mm=None,
            support_to_support_status=LENGTH_NOT_ESTABLISHED,
            support_to_support_mm=None,
            orientation_on_plan="horizontal beam line on the plan",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            source_observation_ids=(
                b5.section_observation_ids + (b5_plan.observation_id,)),
            fabrication_blockers=(
                "no S401 detail prints B5 or 250UB31",
                *common_blockers,
            ),
            notes=common_notes,
        ),
        MemberOccurrence(
            occurrence_id="B6-S101-LINE-1",
            mark=MEMBER_B6,
            section=b6.section,
            sheet="S101",
            revision="F",
            page=4,
            grid_location=(
                "East of printed gridline K; numeric grid band unresolved"),
            grid_assignment_status=GRID_PARTIAL,
            adjacent_gridlines=("K",),
            grid_witness_observation_ids=(
                "S101-P4-GRID-K-B6-WITNESS",),
            plan_region=tuple(b6_s101_plan.crop_image.region or (0.0, 0.0, 0.0, 0.0)),
            label_observation_id=b6_s101_plan.observation_id,
            printed_label_count=2,
            occurrence_status=OCCURRENCE_REPEATED_SAME_LINE,
            adjacent_printed_marks=("B3", "F3"),
            printed_dimensions=(),
            dimension_reference=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            member_length_mm=None,
            support_to_support_status=LENGTH_NOT_ESTABLISHED,
            support_to_support_mm=None,
            orientation_on_plan="horizontal beam line on the plan",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            source_observation_ids=(
                b6.section_observation_ids + (b6_s101_plan.observation_id,)),
            fabrication_blockers=(
                "no S401 detail prints B6; the 250PFC details 21/30 print no B6 mark",
                "the two S101 labels are on the same beam line and are counted once",
                *common_blockers,
            ),
            notes=(
                "Two B6 labels are printed on the same S101 beam line; they are recorded "
                "as one candidate occurrence, not two.",
                *common_notes,
            ),
        ),
        MemberOccurrence(
            occurrence_id="B6-S102-LINE-1",
            mark=MEMBER_B6,
            section=b6.section,
            sheet="S102",
            revision="F",
            page=5,
            grid_location=(
                "At/near printed gridline G, between F and H; numeric grid band "
                "unresolved"),
            grid_assignment_status=GRID_PARTIAL,
            adjacent_gridlines=("F", "G", "H"),
            grid_witness_observation_ids=(
                "S102-P5-GRID-E-H-B6-WITNESS",),
            plan_region=tuple(b6_s102_plan.crop_image.region or (0.0, 0.0, 0.0, 0.0)),
            label_observation_id=b6_s102_plan.observation_id,
            printed_label_count=1,
            occurrence_status=OCCURRENCE_PRINTED_LABEL,
            adjacent_printed_marks=("B8", "B3"),
            printed_dimensions=(),
            dimension_reference=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            member_length_mm=None,
            support_to_support_status=LENGTH_NOT_ESTABLISHED,
            support_to_support_mm=None,
            orientation_on_plan="horizontal beam line on the plan",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            source_observation_ids=(
                b6.section_observation_ids + (b6_s102_plan.observation_id,)),
            fabrication_blockers=(
                "no S401 detail prints B6; the 250PFC detail 30 prints no B6 mark",
                "the S101 and S102 B6 occurrences are not proven to be the same or "
                "different physical members",
                *common_blockers,
            ),
            notes=common_notes,
        ),
        MemberOccurrence(
            occurrence_id="B14-S101-LABEL-1",
            mark=MEMBER_B14,
            section=b14.section,
            sheet="S101",
            revision="F",
            page=4,
            grid_location="Printed numeric gridlines 5 and 6",
            grid_assignment_status=GRID_ESTABLISHED,
            adjacent_gridlines=("5", "6"),
            grid_witness_observation_ids=(
                "S101-P4-GRID-5", "S101-P4-GRID-6",
                "S101-P4-B14-STAIR-LOCATION"),
            plan_region=tuple(b14_plan.crop_image.region or (0.0, 0.0, 0.0, 0.0)),
            label_observation_id=b14_plan.observation_id,
            printed_label_count=1,
            occurrence_status=OCCURRENCE_PRINTED_LABEL,
            adjacent_printed_marks=(),
            printed_dimensions=(),
            dimension_reference=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            member_length_mm=None,
            support_to_support_status=LENGTH_NOT_ESTABLISHED,
            support_to_support_mm=None,
            orientation_on_plan=(
                "stair line on the plan; the stringer pitch is not a printed B14 "
                "dimension"),
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            source_observation_ids=(
                b14.section_observation_ids
                + (b14_plan.observation_id, "S101-P4-GRID-5", "S101-P4-GRID-6")),
            fabrication_blockers=(
                "no printed cross-reference assigns B14 to detail 70 or detail 73",
                "no S401 detail prints B14; detail 31 prints no stringer mark",
                *common_blockers,
            ),
            notes=(
                "One printed B14(STRINGER) label; a stair can have more than one "
                "stringer, but the drawing does not print a quantity.",
                *common_notes,
            ),
        ),
        MemberOccurrence(
            occurrence_id="ST2-A1-P8-LABEL-1",
            mark=MEMBER_ST2_STRINGERS,
            section=st2.section,
            sheet="A1",
            revision="C",
            page=8,
            grid_location="Printed gridline K / numeric gridlines 1 and 2",
            grid_assignment_status=GRID_ESTABLISHED,
            adjacent_gridlines=("K", "1", "2"),
            grid_witness_observation_ids=(
                "A1-P8-ST2", "A1-P8-GRID-K", "A1-P8-GRID-1", "A1-P8-GRID-2"),
            plan_region=tuple(st2_label.crop_image.region or (0.0, 0.0, 0.0, 0.0)),
            label_observation_id=st2_label.observation_id,
            printed_label_count=1,
            occurrence_status=OCCURRENCE_ARCHITECTURAL_ONLY,
            adjacent_printed_marks=(),
            printed_dimensions=(
                "15 risers @ 181 mm",
                "14 treads @ 305 mm",
                "going 280 mm",
                "stair width 1,000 mm",
                "250PFC stringers each side (architectural only)",
            ),
            dimension_reference=(
                "A3 C-07.74 page 57 rev B — detail 74 stair notes and width dimension"),
            length_status=LENGTH_NOT_ESTABLISHED,
            member_length_mm=None,
            support_to_support_status=LENGTH_NOT_ESTABLISHED,
            support_to_support_mm=None,
            orientation_on_plan=(
                "exterior stair at gridline K; the plan orientation is recorded, the "
                "stringer pitch is not a structural B14/ST2 member dimension"),
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            source_observation_ids=(
                "A1-P8-ST2", "A1-P8-GRID-K", "A1-P8-GRID-1", "A1-P8-GRID-2",
                "A3-P57-RISERS", "A3-P57-TREADS", "A3-P57-GOING",
                "A3-P57-WIDTH", "A3-P57-STRINGERS"),
            fabrication_blockers=(
                "no structural member mark or section for the ST2 stringers",
                "no stringer support, connection, cut length or end preparation",
                "the architectural 250PFC is not an approved structural design",
                "the structural reading is AI_AWAITING_REVIEW",
            ),
            notes=(
                "The architectural text prints '250PFC stringers each side'; that is an "
                "architectural quantity basis, not a structural member quantity.",
                "The printed stair geometry is recorded; the derived pitch estimate is "
                "reported separately and is not a fabrication dimension.",
            ),
        ),
    )


def build_mark_summaries(
    h6_report: Any,
    occurrences: Sequence[MemberOccurrence],
) -> dict[str, MarkTakeoffSummary]:
    def rows(mark: str) -> tuple[MemberOccurrence, ...]:
        return tuple(
            occurrence for occurrence in occurrences if occurrence.mark == mark)

    def blockers(mark: str) -> tuple[str, ...]:
        seen: list[str] = []
        for occurrence in rows(mark):
            for blocker in occurrence.fabrication_blockers:
                if blocker not in seen:
                    seen.append(blocker)
        return tuple(seen)

    b5 = rows(MEMBER_B5)
    b6 = rows(MEMBER_B6)
    b14 = rows(MEMBER_B14)
    st2 = rows(MEMBER_ST2_STRINGERS)
    return {
        MEMBER_B5: MarkTakeoffSummary(
            mark=MEMBER_B5,
            section=h6_report.members[MEMBER_B5].section,
            printed_label_occurrences=sum(o.printed_label_count for o in b5),
            candidate_physical_occurrences=len(b5),
            occurrence_status=OCCURRENCE_PHYSICAL_UNRESOLVED,
            cross_sheet_identity_status="SINGLE_SHEET_ONLY",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            architectural_quantity=None,
            architectural_quantity_basis=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            fabrication_blockers=blockers(MEMBER_B5),
        ),
        MEMBER_B6: MarkTakeoffSummary(
            mark=MEMBER_B6,
            section=h6_report.members[MEMBER_B6].section,
            printed_label_occurrences=sum(o.printed_label_count for o in b6),
            candidate_physical_occurrences=len(b6),
            occurrence_status=OCCURRENCE_PHYSICAL_UNRESOLVED,
            cross_sheet_identity_status=(
                "UNRESOLVED — S101 and S102 occurrences are not proven same or different"),
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            architectural_quantity=None,
            architectural_quantity_basis=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            fabrication_blockers=blockers(MEMBER_B6),
        ),
        MEMBER_B14: MarkTakeoffSummary(
            mark=MEMBER_B14,
            section=h6_report.members[MEMBER_B14].section,
            printed_label_occurrences=sum(o.printed_label_count for o in b14),
            candidate_physical_occurrences=len(b14),
            occurrence_status=OCCURRENCE_PHYSICAL_UNRESOLVED,
            cross_sheet_identity_status="SINGLE_SHEET_ONLY",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            architectural_quantity=None,
            architectural_quantity_basis=None,
            length_status=LENGTH_NOT_ESTABLISHED,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            fabrication_blockers=blockers(MEMBER_B14),
        ),
        MEMBER_ST2_STRINGERS: MarkTakeoffSummary(
            mark=MEMBER_ST2_STRINGERS,
            section=h6_report.members[MEMBER_ST2_STRINGERS].section,
            printed_label_occurrences=sum(o.printed_label_count for o in st2),
            candidate_physical_occurrences=len(st2),
            occurrence_status=OCCURRENCE_ARCHITECTURAL_ONLY,
            cross_sheet_identity_status="ARCHITECTURAL_LABEL_ONLY",
            quantity_status=QTY_NOT_ESTABLISHED,
            quantity=None,
            architectural_quantity=2,
            architectural_quantity_basis=(
                "A3 C-07.74 page 57 rev B prints '250PFC stringers each side' for one "
                "exterior stair; this is an architectural quantity basis, not a "
                "structural member quantity."),
            length_status=LENGTH_NOT_ESTABLISHED,
            review_status=REVIEW_AI_AWAITING_REVIEW,
            fabrication_blockers=blockers(MEMBER_ST2_STRINGERS),
        ),
    }


def build_st2_derived_geometry(
    observations: Sequence[PageObservation],
) -> DerivedGeometry:
    risers = _obs(observations, "A3-P57-RISERS")
    treads = _obs(observations, "A3-P57-TREADS")
    going = _obs(observations, "A3-P57-GOING")
    width = _obs(observations, "A3-P57-WIDTH")
    riser_match = re.search(
        r"(\d+)\s+equal\s*@\s*(\d+)", risers.text_observation or "")
    tread_match = re.search(
        r"(\d+)\s+equal\s*@\s*(\d+)", treads.text_observation or "")
    if riser_match is None or tread_match is None:
        raise ValueError(
            "the printed equal-riser/equal-tread counts are not in the observations.")
    riser_count = int(riser_match.group(1))
    riser_mm = float(riser_match.group(2))
    tread_count = int(tread_match.group(1))
    tread_mm = float(tread_match.group(2))
    going_mm = float(going.observed_value.value)
    width_mm = float(width.observed_value.value)
    total_rise = riser_count * riser_mm
    total_going = tread_count * going_mm
    pitch_length = math.hypot(total_rise, total_going)
    pitch_angle = math.degrees(math.atan2(total_rise, total_going))
    return DerivedGeometry(
        reference_id="ST2-ARCHITECTURAL-STAIR-GEOMETRY",
        basis_observation_ids=(
            risers.observation_id, treads.observation_id, going.observation_id,
            width.observation_id, "A3-P57-STRINGERS"),
        risers=riser_count,
        riser_mm=riser_mm,
        treads=tread_count,
        tread_mm=tread_mm,
        going_mm=going_mm,
        width_mm=width_mm,
        total_rise_mm=round(total_rise, 3),
        total_going_mm=round(total_going, 3),
        pitch_length_mm=round(pitch_length, 3),
        pitch_angle_deg=round(pitch_angle, 3),
    )


def _fabrication_blockers() -> tuple[str, ...]:
    return (
        "B5, B6 and B14 have no printed member length, support-to-support dimension or "
        "dimension chain on S101/S102/S103/S401.",
        "B5, B6 and B14 have no printed quantity or unique physical instance; a mark is "
        "a type designation and the same mark on two sheets is not a count.",
        "No inspected S401 detail prints B5, B6 or B14; section-compatible details and "
        "nearby call-outs are not member identity.",
        "The exterior ST2 stringers have no structural member mark, section, support, "
        "connection, cut length or end preparation; the architectural 250PFC is not an "
        "approved structural design.",
        "B14 has no printed cross-reference to the internal detail 70 or detail 73 stair.",
        "The B6 A006 raw 200PFC capture on S102/S103 remains preserved against the "
        "printed 250PFC; the printed page supports the recorded correction, not a human "
        "confirmation.",
        "All structural readings and derived relationships are AI_AWAITING_REVIEW; no "
        "genuine human confirmation exists in H7.",
        "No steel grade, hole position, cut angle, end preparation or connection design "
        "is printed for any H7 member occurrence.",
    )


def _unresolved_facts() -> tuple[str, ...]:
    return (
        "Printed label counts are not physical member quantities. B5 has one S102 label; "
        "B6 has two labels on one S101 line plus one S102 label; B14 has one S101 label; "
        "ST2 has one A1 stair label.",
        "The S101 and S102 B6 occurrences are not proven to be the same physical member "
        "or different physical members.",
        "The B5 and B6 numeric grid bands are not established by the captured gridline "
        "witnesses; only the letter bands C-D and K / F-H are recorded.",
        "No member length, support-to-support distance, cut angle, end preparation, hole "
        "position or connection design is printed for B5, B6, B14 or the ST2 stringers.",
        "The ST2 derived pitch length is a geometric estimate from printed risers, "
        "treads and going; it is not a stringer cut length or a fabrication dimension.",
        "The architectural ST2 quantity basis is two stringers per stair ('each side'); "
        "it is not a structural member quantity.",
        "All structural readings and the derived occurrence relationships require "
        "genuine human review.",
    )


# --------------------------------------------------------------------------------------
# Report and commercial output
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MemberTakeoffReport:
    observations: tuple[PageObservation, ...]
    verifications: tuple[Any, ...]
    occurrences: tuple[MemberOccurrence, ...]
    mark_summaries: Mapping[str, MarkTakeoffSummary]
    derived_geometry: DerivedGeometry
    fabrication_blockers: tuple[str, ...]
    unresolved_facts: tuple[str, ...]
    human_confirmation_obtained: bool = False
    artifacts: Mapping[str, str] | None = None

    def __post_init__(self) -> None:
        if self.human_confirmation_obtained:
            raise ValueError(
                "H7 obtained no genuine human confirmation; the report cannot claim one.")
        if not self.occurrences:
            raise ValueError("the takeoff report needs at least one occurrence.")
        if set(self.mark_summaries) != {
                MEMBER_B5, MEMBER_B6, MEMBER_B14, MEMBER_ST2_STRINGERS}:
            raise ValueError("the H7 mark set is fixed: B5, B6, B14, ST2-STRINGERS.")
        if any(occurrence.fabrication_ready for occurrence in self.occurrences):
            raise ValueError("no H7 occurrence may be fabrication-ready.")
        if any(summary.fabrication_ready for summary in self.mark_summaries.values()):
            raise ValueError("no H7 mark may be fabrication-ready.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": MEMBER_TAKEOFF_SCHEMA,
            "version": MEMBER_TAKEOFF_VERSION,
            "statement": (
                "A preliminary member occurrence schedule from the real Sarsfield "
                "drawings. It records printed plan label occurrences, gridline "
                "witnesses and printed architectural stair geometry. It does not "
                "establish member lengths, support spacing, quantities, cut lengths, "
                "end preparations, hole positions or connection designs, and it is not "
                "fabrication-ready."),
            "source_documents": [
                _source_document(A1_SOURCE_ID, SOURCE_ROLE_DESIGN_ARCHITECTURAL),
                _source_document(A3_SOURCE_ID, SOURCE_ROLE_DESIGN_ARCHITECTURAL),
                _source_document(STRUCTURAL_SOURCE_ID, SOURCE_ROLE_DESIGN_STRUCTURAL),
            ],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(
                    self.observations, self.verifications)
            ],
            "occurrences": [
                occurrence.as_dict() for occurrence in self.occurrences],
            "mark_summaries": {
                mark: summary.as_dict()
                for mark, summary in self.mark_summaries.items()
            },
            "derived_geometry": self.derived_geometry.as_dict(),
            "fabrication_blockers": list(self.fabrication_blockers),
            "unresolved_facts": list(self.unresolved_facts),
            "prior_evidence": {
                "M1.56H3": ARCHITECTURAL_COORDINATION_SCHEMA,
                "M1.56H4": STRUCTURAL_VERIFICATION_SCHEMA,
                "M1.56H5": STAIR_RECONCILIATION_SCHEMA,
                "M1.56H6": MEMBER_ASSEMBLY_SCHEMA,
            },
            "human_confirmation": {
                "obtained": False,
                "note": (
                    "No genuine human confirmation was obtained in M1.56H7. The "
                    "pre-existing M1.36 B14 human evidence is not extended to ST2, B5, "
                    "B6 or any connection."),
            },
            "fabrication_authority": False,
            "fabrication_ready": False,
            "artifacts": dict(self.artifacts) if self.artifacts else None,
        }


def _source_document(source_id: str, role: str) -> dict[str, Any]:
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    assert registered is not None
    return {
        "source_id": source_id,
        "document_name": registered.file_name,
        "document_sha256": registered.content_sha256,
        "page_count": registered.page_count,
        "role": role,
    }


def _csv_rows(report: MemberTakeoffReport) -> list[dict[str, str]]:
    rows = []
    for occurrence in report.occurrences:
        rows.append({
            "mark": occurrence.mark,
            "section": occurrence.section,
            "occurrence_id": occurrence.occurrence_id,
            "sheet": occurrence.sheet,
            "revision": occurrence.revision,
            "page": str(occurrence.page),
            "grid_location": occurrence.grid_location,
            "grid_status": occurrence.grid_assignment_status,
            "adjacent_gridlines": " / ".join(occurrence.adjacent_gridlines),
            "occurrence_status": occurrence.occurrence_status,
            "printed_label_count": str(occurrence.printed_label_count),
            "printed_dimensions": " | ".join(occurrence.printed_dimensions),
            "length_status": occurrence.length_status,
            "length_mm": "",
            "support_to_support_status": occurrence.support_to_support_status,
            "orientation_on_plan": occurrence.orientation_on_plan,
            "quantity_status": occurrence.quantity_status,
            "quantity": QTY_NOT_ESTABLISHED,
            "architectural_quantity": (
                "2 per stair (architectural only)"
                if occurrence.mark == MEMBER_ST2_STRINGERS else ""),
            "review_status": occurrence.review_status,
            "source_observation_ids": " | ".join(occurrence.source_observation_ids),
            "fabrication_blockers": " | ".join(occurrence.fabrication_blockers),
        })
    return rows


def _csv_text(report: MemberTakeoffReport) -> str:
    rows = _csv_rows(report)
    fieldnames = list(rows[0])
    import io
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _markdown_summary(report: MemberTakeoffReport) -> str:
    lines = [
        "# Sarsfield preliminary member occurrence schedule",
        "",
        "This is a source-traceable **coordination takeoff**, not a fabrication release.",
        "Printed plan labels are occurrence evidence, not quantities. No member length, "
        "support-to-support distance, quantity, cut angle, end preparation or connection "
        "design is established.",
        "",
        "## Printed occurrences",
        "",
        "| Mark | Section | Occurrence | Sheet | Grid | Printed labels | Length | Qty |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for occurrence in report.occurrences:
        lines.append(
            f"| {occurrence.mark} | {occurrence.section} | "
            f"{occurrence.occurrence_id} | {occurrence.sheet} p{occurrence.page} "
            f"rev {occurrence.revision} | {occurrence.grid_location} | "
            f"{occurrence.printed_label_count} | NOT ESTABLISHED | "
            f"{QTY_NOT_ESTABLISHED} |")
    lines.extend([
        "",
        "## Mark summary",
        "",
        "| Mark | Printed labels | Candidate occurrences | Cross-sheet identity | "
        "Structural qty | Architectural qty |",
        "|---|---|---|---|---|---|",
    ])
    for mark, summary in report.mark_summaries.items():
        architectural = (
            f"{summary.architectural_quantity} per stair (architectural only)"
            if summary.architectural_quantity is not None else "—")
        lines.append(
            f"| {mark} | {summary.printed_label_occurrences} | "
            f"{summary.candidate_physical_occurrences} | "
            f"{summary.cross_sheet_identity_status} | {QTY_NOT_ESTABLISHED} | "
            f"{architectural} |")
    geometry = report.derived_geometry
    lines.extend([
        "",
        "## ST2 exterior stair (architectural geometry)",
        "",
        f"C-07.74 prints {geometry.risers} risers @ {geometry.riser_mm:g} mm, "
        f"{geometry.treads} treads @ {geometry.tread_mm:g} mm, going "
        f"{geometry.going_mm:g} mm, stair width {geometry.width_mm:g} mm, and 250PFC "
        "stringers each side.",
        f"Derived pitch estimate: {geometry.pitch_length_mm:.1f} mm at "
        f"{geometry.pitch_angle_deg:.1f}° — **{DERIVED_STATUS}**. It is not a stringer "
        "cut length or a fabrication dimension.",
        "",
        "## Fabrication blockers",
        "",
    ])
    for blocker in report.fabrication_blockers:
        lines.append(f"- {blocker}")
    lines.extend([
        "",
        "## Status",
        "",
        "No human confirmation was obtained. No fabrication authority is granted. "
        "No fabrication drawings were generated.",
        "",
    ])
    return "\n".join(lines)


def write_member_takeoff_report(
    report: MemberTakeoffReport,
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    output_dir: str | Path,
    *,
    dpi: int = H7_RENDER_DPI,
) -> dict[str, Path]:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    for observation in report.observations:
        data = _source_bytes(
            source_bytes_by_source, observation.source.source_id)
        _, _, _, crop_png = page_and_crop_image_evidence_with_bytes(
            data,
            observation.source.page_number,
            observation.crop_image.region,
            dpi=dpi,
            reference_prefix=(
                f"{observation.source.source_id}:{observation.source.page_number}:"
                f"{observation.observation_id}"),
            source_id=observation.source.source_id)
        path = directory / f"{observation.observation_id}.png"
        path.write_bytes(crop_png)
        files[observation.observation_id] = path
    payload = report.as_dict()
    payload["artifacts"] = {key: path.name for key, path in files.items()}
    json_path = directory / "member_occurrence_takeoff.json"
    json_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    csv_path = directory / "member_occurrence_schedule.csv"
    csv_path.write_text(_csv_text(report), encoding="utf-8")
    md_path = directory / "member_occurrence_schedule.md"
    md_path.write_text(_markdown_summary(report), encoding="utf-8")
    files["json"] = json_path
    files["csv"] = csv_path
    files["markdown"] = md_path
    return files
