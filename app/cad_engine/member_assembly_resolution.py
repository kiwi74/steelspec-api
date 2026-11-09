"""M1.56H6 — SARSFIELD MEMBER-TO-ASSEMBLY RESOLUTION.

WHAT THIS MILESTONE DOES
========================
Builds on M1.56G and H1–H5.  It records the printed structural member marks B5, B6 and
B14, the exterior stair ST2 and its architectural stringers, and the connection details
that are printed near them.  It then distinguishes, for each, what the drawings actually
establish:

  * the member mark, section designation and printed plan occurrence;
  * the physical location the plan prints;
  * the structural role the sheet prints (if any);
  * whether a connection detail prints the member mark;
  * what remains unresolved and fabrication-blocking.

It does NOT produce fabrication drawings, quantities, lengths, cut angles, hole positions or
connection designs.  It does not promote AI readings to human-confirmed and never grants
fabrication authority.

THE CENTRAL HONESTY RULE
========================
A member mark is a type designation.  The drawings do not print unique instance ids or
quantities, so "B6 appears on S101 and S102" is a printed plan occurrence, not proof of one
physical instance spanning both sheets.  A matching section size is never identity.  A
detail printed near a member is recorded as a plan-adjacent candidate, not as an established
connection, unless the detail itself prints the member mark.

SOURCE EVIDENCE
===============
Architectural: real A1/A3 text-layer observations (H3 and H5).  Structural: real scanned
S101/S102/S103/S401 visual readings (H4 and H5 facts, plus H6 plan-label and detail
observations).  Every structural reading stays AI_AWAITING_REVIEW.  The pre-existing M1.36
B14 human evidence (HC-08/HC-09) is referenced only for what it says about B14 and is not
extended to ST2 or any connection.

NO PRODUCTION ACCESS
====================
No database, Supabase, migration, catalogue, deployment, CAD, drawing or fabrication
output.  The registered PDFs are read locally and existing evidence is read-only.
"""
from __future__ import annotations

import dataclasses
import json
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
    build_architectural_observations,
    verify_architectural_observations,
)
from app.cad_engine.component_evidence import (
    CLASS_EXPLICITLY_SUPPORTED,
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILY_MEMBER_IDENTITY,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_STRUCTURAL_CONNECTION,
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
from app.cad_engine.stair_identity_reconciliation import (
    H5_STRUCTURAL_FACTS,
    H5_STRUCTURAL_SHEETS,
    IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE,
    IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
    STAIR_RECONCILIATION_SCHEMA,
    TEXT_FACTS_BY_SHEET as H5_TEXT_FACTS_BY_SHEET,
    TEXT_SHEETS as H5_TEXT_SHEETS,
)
from app.cad_engine.structural_evidence_verification import (
    FACTS_BY_SHEET as H4_FACTS_BY_SHEET,
    SHEETS as H4_SHEETS,
    STRUCTURAL_VERIFICATION_SCHEMA,
    StructuralFact,
    build_section_verification,
    verify_structural_observations,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

MEMBER_ASSEMBLY_SCHEMA = "steelspec-member-assembly-resolution-1"
MEMBER_ASSEMBLY_VERSION = "1.0.0"
H6_RENDER_DPI = 150
H6_EXTRACTION_VERSION = (
    "M1.56H6 text-layer / AI vision reading (Claude), 2026-11-04; "
    "registered architectural and structural PDFs rendered deterministically at 150 dpi")

A1_SOURCE_ID = A1_ARCHITECTURAL_SOURCE_ID
A3_SOURCE_ID = A3_ARCHITECTURAL_SOURCE_ID
STRUCTURAL_SOURCE_ID = STRUCTURAL_DESIGN_SOURCE_ID

MEMBER_B5 = "B5"
MEMBER_B6 = "B6"
MEMBER_B14 = "B14"
MEMBER_ST2_STRINGERS = "ST2-STRINGERS"

#: Member identity outcomes.
MEMBER_IDENTITY_ESTABLISHED = "MARK_SECTION_AND_PLAN_LOCATION_ESTABLISHED"
MEMBER_IDENTITY_SCHEDULE_ONLY = "SCHEDULE_ONLY_NO_PLAN_LOCATION"
MEMBER_IDENTITY_ARCHITECTURAL_ONLY = \
    "ARCHITECTURAL_SECTION_ONLY_NO_STRUCTURAL_MARK"

#: Assembly / connection outcomes.
ASSEMBLY_UNRESOLVED = "ASSEMBLY_UNRESOLVED"
ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT = \
    "LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT"
ASSEMBLY_DIFFERENT_PHYSICAL_STAIRS = "DIFFERENT_PHYSICAL_STAIRS"
ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED = \
    "MEMBER_IDENTITY_ESTABLISHED_CONNECTIONS_UNRESOLVED"

CONNECTION_PRINTED_MARK = "PRINTED_MARK_IN_DETAIL"
CONNECTION_PLAN_ADJACENT = "PLAN_ADJACENT_CALLOUT_NO_MARK"
CONNECTION_SECTION_ONLY = "SECTION_COMPATIBLE_ONLY"
CONNECTION_NO_MARK = "NO_MARK_OR_SECTION_LOCATED"
CONNECTION_DIFFERENT_MEMBER = "DIFFERENT_PHYSICAL_STAIRS"

CONNECTION_ESTABLISHED = "ESTABLISHED_BY_PRINTED_MARK"
CONNECTION_UNRESOLVED = "UNRESOLVED"
CONNECTION_NOT_SAME_MEMBER = "NOT_SAME_MEMBER"

#: The H3 architectural facts relevant to B5/B6/ST2.
_H3_FACT_IDS = (
    "A3-P8-250UB31",
    "A3-P8-250PFC-LINTEL",
    "A3-P57-250PFC-STRINGERS",
)

#: The H5 architectural facts relevant to B14/ST1 and ST2.
_H5_TEXT_FACT_IDS = (
    "A1-P6-ST1-EAST",
    "A1-P6-ST1-WEST",
    "A1-P6-GRID-5",
    "A1-P6-GRID-6",
    "A1-P8-ST2",
    "A1-P8-GRID-K",
    "A1-P8-GRID-1",
    "A1-P8-GRID-2",
)

#: The H4 structural facts relevant to the three member marks.
_H4_FACT_IDS = (
    "S101-P4-SHEET-IDENTITY",
    "S101-P4-B5-SECTION",
    "S101-P4-B6-SECTION",
    "S101-P4-B14-SECTION",
    "S101-P4-B14-STRINGER",
    "S102-P5-SHEET-IDENTITY",
    "S102-P5-B5-SECTION",
    "S102-P5-B6-SECTION",
    "S103-P6-SHEET-IDENTITY",
    "S103-P6-B5-SECTION",
    "S103-P6-B6-SECTION",
)

#: The H5 structural facts that locate B14 between numeric gridlines 5 and 6.
_H5_STRUCTURAL_FACT_IDS = (
    "S101-P4-GRID-5",
    "S101-P4-GRID-6",
    "S101-P4-B14-STAIR-LOCATION",
)

_S101 = H4_SHEETS[0]
_S102 = H4_SHEETS[1]
_S103 = H4_SHEETS[2]
_S401 = next(
    sheet for sheet in H5_STRUCTURAL_SHEETS
    if sheet.drawing_number == "S401")
_SHEETS = H4_SHEETS + (_S401,)


# --------------------------------------------------------------------------------------
# H6 observations: printed plan labels and connection details
# --------------------------------------------------------------------------------------
H6_STRUCTURAL_FACTS: tuple[StructuralFact, ...] = (
    StructuralFact(
        observation_id="S101-P4-B6-PLAN-LABEL",
        sheet_label=_S101.label,
        field_name="beam_b6_plan_label",
        field_family=FIELD_FAMILY_MEMBER_IDENTITY,
        value_type=VALUE_STRING,
        value="B6",
        unit=None,
        region=(0.648, 0.185, 0.686, 0.211),
        region_reference="S101 main level plan — upper-right beam line",
        detail_reference="upper-right framing; detail 21/S401 and F3 adjacent",
        visual_observation=(
            "The S101 main level plan prints the beam mark B6 on a beam line in the "
            "upper-right framing; a second B6 label is printed on the same line below, "
            "and the detail 21/S401 call-out and F3 are adjacent."),
        interpretation=(
            "The printed plan occurrence of mark B6 on S101 is recorded. The mark is a "
            "type designation; the drawing prints no unique instance id or quantity."),
        mark="B6",
    ),
    StructuralFact(
        observation_id="S102-P5-B5-PLAN-LABEL",
        sheet_label=_S102.label,
        field_name="beam_b5_plan_label",
        field_family=FIELD_FAMILY_MEMBER_IDENTITY,
        value_type=VALUE_STRING,
        value="B5",
        unit=None,
        region=(0.356, 0.291, 0.396, 0.320),
        region_reference="S102 upper level plan — beam line beside the stair void",
        detail_reference="upper level plan; B7/B4/B8/B10/B9/B11/B3 adjacent",
        visual_observation=(
            "The S102 upper level / low roof plan prints the beam mark B5 on a beam line "
            "beside the stair void. B7, B4, B8, B10, B9, B11 and B3 are adjacent printed "
            "marks, and the detail 37/S401 call-out is nearby."),
        interpretation=(
            "The printed plan occurrence of mark B5 on S102 is recorded. It is the only "
            "B5 plan label located; S101 and S103 print B5 only in the beam schedule."),
        mark="B5",
    ),
    StructuralFact(
        observation_id="S102-P5-B6-PLAN-LABEL",
        sheet_label=_S102.label,
        field_name="beam_b6_plan_label",
        field_family=FIELD_FAMILY_MEMBER_IDENTITY,
        value_type=VALUE_STRING,
        value="B6",
        unit=None,
        region=(0.488, 0.369, 0.526, 0.389),
        region_reference="S102 upper level plan — lower-left roof band",
        detail_reference="upper level plan; B8 labels on the adjacent line above",
        visual_observation=(
            "The S102 upper level / low roof plan prints the beam mark B6 on the "
            "lower-left roof band; B8 labels are printed on the adjacent line above and "
            "B3 is nearby."),
        interpretation=(
            "The printed plan occurrence of mark B6 on S102 is recorded. The mark is a "
            "type designation; the drawing prints no unique instance id or quantity."),
        mark="B6",
    ),
    StructuralFact(
        observation_id="S401-P12-D21-250PFC-NO-MARK",
        sheet_label=_S401.label,
        field_name="detail_21_member_section",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value="250PFC — no member mark printed",
        unit=None,
        region=(0.33, 0.05, 0.48, 0.23),
        region_reference="S401 detail 21 (keyed S101) — 250PFC end-plate connection",
        detail_reference="DETAIL 21 / S101",
        visual_observation=(
            "DETAIL 21 (S101) prints a 250PFC member with a 150x10 end plate and two "
            "M20 8.8/S bolts; no member mark (B5, B6 or B14) is printed in the detail."),
        interpretation=(
            "The detail is section-compatible with B6 (250PFC) and is keyed to S101, "
            "where the beam schedule assigns B6 = 250PFC. A matching section and a sheet "
            "key are not a printed member mark; the association is unresolved."),
    ),
    StructuralFact(
        observation_id="S401-P12-D30-250PFC-NO-MARK",
        sheet_label=_S401.label,
        field_name="detail_30_member_section",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value="250PFC — no member mark printed",
        unit=None,
        region=(0.55, 0.49, 0.73, 0.72),
        region_reference="S401 detail 30 (keyed S102) — 250PFC cleat connection",
        detail_reference="DETAIL 30 / S102",
        visual_observation=(
            "DETAIL 30 (S102) prints a 250PFC member with two M20 8.8/S bolts and a "
            "150x80x6 cleat; no member mark is printed in the detail."),
        interpretation=(
            "The detail is section-compatible with B6 (250PFC) and is keyed to S102, "
            "where B6 is also printed. The detail prints no B6 mark; the association is "
            "unresolved."),
    ),
    StructuralFact(
        observation_id="S401-P12-D31-STAIR-BALUSTRADE",
        sheet_label=_S401.label,
        field_name="detail_31_stair_balustrade",
        field_family=FIELD_FAMILY_STRUCTURAL_CONNECTION,
        value_type=VALUE_STRING,
        value=(
            "STAIR BALUSTRADE DETAIL 31 — 60x6 flat bar at 100 CRS, 60x10 cap, "
            "90x10 plate, M12 bolts, 6KN strap at 600 CRS"),
        unit=None,
        region=(0.365, 0.44, 0.53, 0.70),
        region_reference="S401 detail 31 — STAIR BALUSTRADE (keyed S102)",
        detail_reference="DETAIL 31 / S102",
        visual_observation=(
            "DETAIL 31 STAIR BALUSTRADE (S102) prints a 60x10 cap, 60x6 flat bar at "
            "100 CRS, a 90x10 plate with M12 bolts and a 6KN strap at 600 CRS. It prints "
            "no stringer section or member mark."),
        interpretation=(
            "The stair balustrade detail prints architectural/balustrade interfaces but "
            "does not identify the stair stringer, B14, or the exterior ST2 stringers."),
    ),
    StructuralFact(
        observation_id="S401-P12-D20-B15-CONTROL",
        sheet_label=_S401.label,
        field_name="detail_20_member_section",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value="250UC73 (B15) — printed member mark B15",
        unit=None,
        region=(0.05, 0.03, 0.28, 0.25),
        region_reference="S401 detail 20 (keyed S101) — 250UC73 B15 stiffener detail",
        detail_reference="DETAIL 20 / S101",
        visual_observation=(
            "DETAIL 20 (S101) prints 250UC73 (B15) with a 10 mm stiffener at 600 CRS and "
            "a 100x10 EA FNWR. The member mark B15 is printed in the detail."),
        interpretation=(
            "This control demonstrates that the S401 details do print member marks when "
            "they intend to identify a member. It is not a B5/B6/B14 connection."),
    ),
    StructuralFact(
        observation_id="S401-P12-D29-B1-B2-CONTROL",
        sheet_label=_S401.label,
        field_name="detail_29_member_section",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value="200UB30 (B2); 2/190x45 (B1) — printed member marks; no B5/250UB31",
        unit=None,
        region=(0.01, 0.47, 0.26, 0.76),
        region_reference="S401 detail 29 (keyed S102) — B1/B2 roof-brace connection",
        detail_reference="DETAIL 29 / S102",
        visual_observation=(
            "DETAIL 29 (S102) prints 200UB30 (B2), 2/190x45 (B1), full-depth 6 mm cleats "
            "and two M12 bolts at 60 CRS. No B5 or 250UB31 member is printed."),
        interpretation=(
            "This control demonstrates mark-specific detailing (B1/B2) and records that "
            "no B5 or 250UB31 connection detail was located in this detail."),
    ),
    StructuralFact(
        observation_id="S401-P12-D38-B15-B16-B17-CONTROL",
        sheet_label=_S401.label,
        field_name="detail_38_member_marks",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value="B15 = 250UC73; B16 = 75x5 SHS; B17 = 250 SHS — printed member marks",
        unit=None,
        region=(0.67, 0.72, 0.88, 0.92),
        region_reference="S401 detail 38 (keyed S101) — B15/B16/B17 framing connection",
        detail_reference="DETAIL 38 / S101",
        visual_observation=(
            "DETAIL 38 (S101) prints B15 = 250UC73, B16 = 75x5 SHS and B17 = 250 SHS "
            "with a 250x240x10 end plate and 75x5 SHS members."),
        interpretation=(
            "This control demonstrates that S401 details print member marks when they "
            "intend to identify members. It is not a B5/B6/B14 connection."),
    ),
)

H6_SHEETS = _SHEETS


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _center_y(region: Sequence[float]) -> float:
    return (float(region[1]) + float(region[3])) / 2.0


def _between_y(value: Sequence[float], a: Sequence[float], b: Sequence[float]) -> bool:
    low, high = sorted((_center_y(a), _center_y(b)))
    return low <= _center_y(value) <= high


def _observation(
    observations: Sequence[PageObservation], observation_id: str,
) -> PageObservation:
    for observation in observations:
        if observation.observation_id == observation_id:
            return observation
    raise ValueError(f"unknown observation {observation_id!r}.")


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


def _sheet(label: str) -> Any:
    for sheet in H6_SHEETS:
        if sheet.label == label:
            return sheet
    raise ValueError(f"unknown structural sheet {label!r}.")


# --------------------------------------------------------------------------------------
# Observation builders
# --------------------------------------------------------------------------------------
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
        extraction_version=f"H6 text-layer; {H6_EXTRACTION_VERSION}",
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
        extraction_version=f"H6 vision; {H6_EXTRACTION_VERSION}",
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
            "A member mark is a type designation; a matching section size and a nearby "
            "detail call-out are not member identity.",
        ),
    )


def build_member_assembly_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H6_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Record the H3/H4/H5 evidence H6 relies on plus the H6 plan/detail facts."""
    architectural: list[PageObservation] = [
        observation for observation in build_architectural_observations(
            source_bytes_by_source, dpi=dpi)
        if observation.observation_id in _H3_FACT_IDS
    ]
    for sheet in H5_TEXT_SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        for fact in H5_TEXT_FACTS_BY_SHEET[sheet.label]:
            if fact.observation_id in _H5_TEXT_FACT_IDS:
                architectural.append(
                    _build_text_observation(sheet, fact, data, dpi=dpi))

    structural: list[PageObservation] = []
    structural_data = _source_bytes(
        source_bytes_by_source, STRUCTURAL_SOURCE_ID)
    for sheet in H4_SHEETS:
        for fact in H4_FACTS_BY_SHEET[sheet.label]:
            if fact.observation_id in _H4_FACT_IDS:
                structural.append(_build_structural_observation(
                    sheet, fact, structural_data, dpi=dpi))
    for fact in H5_STRUCTURAL_FACTS:
        if fact.observation_id in _H5_STRUCTURAL_FACT_IDS:
            structural.append(_build_structural_observation(
                _sheet(fact.sheet_label), fact, structural_data, dpi=dpi))
    for fact in H6_STRUCTURAL_FACTS:
        structural.append(_build_structural_observation(
            _sheet(fact.sheet_label), fact, structural_data, dpi=dpi))
    return tuple(architectural + structural)


def admit_member_assembly_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H6_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    return tuple(
        admit_page_observation(observation)
        for observation in build_member_assembly_observations(
            source_bytes_by_source, dpi=dpi))


def verify_member_assembly_observations(
    observations: Sequence[PageObservation],
    source_bytes_by_source: Mapping[str, bytes | bytearray],
) -> tuple[Any, ...]:
    architectural = tuple(
        observation for observation in observations
        if observation.discipline == DISCIPLINE_ARCHITECTURAL)
    structural = tuple(
        observation for observation in observations
        if observation.discipline == DISCIPLINE_STRUCTURAL)
    if len(architectural) + len(structural) != len(observations):
        raise ValueError("an observation is neither architectural nor structural.")
    architectural_verifications = verify_architectural_observations(
        architectural, source_bytes_by_source)
    structural_verifications = verify_structural_observations(
        structural, source_bytes_by_source, sheets=H6_SHEETS)
    by_id = {
        observation.observation_id: verification
        for observation, verification in zip(
            architectural + structural,
            architectural_verifications + structural_verifications)
    }
    return tuple(by_id[observation.observation_id] for observation in observations)


# --------------------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MemberRecord:
    """One printed member mark, its evidence, and what remains unresolved."""

    mark: str
    section: str
    identity_status: str
    section_observation_ids: tuple[str, ...]
    plan_label_observation_ids: tuple[str, ...]
    plan_sheets: tuple[str, ...]
    schedule_only_sheets: tuple[str, ...]
    architectural_reference_observation_ids: tuple[str, ...]
    physical_location: str
    structural_role: str
    role_basis: str
    assembly_status: str
    assembly_detail: str
    conflict_status: str
    human_review_status: str
    human_evidence_referenced: tuple[str, ...]
    missing_information: tuple[str, ...]
    reasons: tuple[str, ...]
    fabrication_authority: bool = False

    def __post_init__(self) -> None:
        for name in ("mark", "section", "identity_status", "physical_location",
                     "structural_role", "role_basis", "assembly_status",
                     "assembly_detail", "conflict_status", "human_review_status"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"MemberRecord.{name} must be a non-empty string.")
        if self.fabrication_authority:
            raise ValueError("a member record cannot authorise fabrication.")
        if self.human_review_status not in (
                REVIEW_AI_AWAITING_REVIEW, REVIEW_NOT_REQUIRED):
            raise ValueError(
                "H6 member records stay AI_AWAITING_REVIEW or NOT_REQUIRED; a "
                "human-confirmed member record requires a separate human review, not an "
                "H6 construction.")
        if self.identity_status == MEMBER_IDENTITY_ESTABLISHED \
                and not self.plan_label_observation_ids:
            raise ValueError(
                "an established member identity requires a printed plan label.")

    def as_dict(self) -> dict[str, Any]:
        payload = dataclasses.asdict(self)
        payload["section_observation_ids"] = list(self.section_observation_ids)
        payload["plan_label_observation_ids"] = list(
            self.plan_label_observation_ids)
        payload["plan_sheets"] = list(self.plan_sheets)
        payload["schedule_only_sheets"] = list(self.schedule_only_sheets)
        payload["architectural_reference_observation_ids"] = list(
            self.architectural_reference_observation_ids)
        payload["human_evidence_referenced"] = list(
            self.human_evidence_referenced)
        payload["missing_information"] = list(self.missing_information)
        payload["reasons"] = list(self.reasons)
        payload["fabrication_ready"] = False
        return payload


@dataclasses.dataclass(frozen=True)
class ConnectionAssociation:
    """A printed detail considered against a member mark."""

    association_id: str
    member_marks: tuple[str, ...]
    detail_reference: str
    detail_observation_ids: tuple[str, ...]
    evidence_kind: str
    status: str
    established: bool
    printed_member_mark: str | None
    reasons: tuple[str, ...]
    fabrication_authority: bool = False

    def __post_init__(self) -> None:
        for name in ("association_id", "detail_reference", "evidence_kind", "status"):
            if _text(getattr(self, name)) is None:
                raise ValueError(
                    f"ConnectionAssociation.{name} must be a non-empty string.")
        if self.fabrication_authority:
            raise ValueError("a connection association cannot authorise fabrication.")
        if not self.member_marks:
            raise ValueError("a connection association must name at least one member.")
        if self.established:
            if self.evidence_kind != CONNECTION_PRINTED_MARK:
                raise ValueError(
                    "a connection is established only by a printed member mark in the "
                    "detail.")
            if self.printed_member_mark not in self.member_marks:
                raise ValueError(
                    "the printed member mark must be one of the associated members.")
        if self.status == CONNECTION_ESTABLISHED and not self.established:
            raise ValueError(
                "status ESTABLISHED requires established=True.")
        if self.status != CONNECTION_ESTABLISHED and self.established:
            raise ValueError(
                "an established association must carry status ESTABLISHED.")

    def as_dict(self) -> dict[str, Any]:
        payload = dataclasses.asdict(self)
        payload["member_marks"] = list(self.member_marks)
        payload["detail_observation_ids"] = list(self.detail_observation_ids)
        payload["reasons"] = list(self.reasons)
        payload["fabrication_ready"] = False
        return payload


@dataclasses.dataclass(frozen=True)
class AssemblyGroup:
    """One candidate assembly grouping, with its evidence and status."""

    reference_id: str
    members: tuple[str, ...]
    status: str
    evidence_observation_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    fabrication_authority: bool = False

    def __post_init__(self) -> None:
        for name in ("reference_id", "status"):
            if _text(getattr(self, name)) is None:
                raise ValueError(
                    f"AssemblyGroup.{name} must be a non-empty string.")
        if not self.members:
            raise ValueError("an assembly group must name at least one member.")
        if self.fabrication_authority:
            raise ValueError("an assembly group cannot authorise fabrication.")

    def as_dict(self) -> dict[str, Any]:
        payload = dataclasses.asdict(self)
        payload["members"] = list(self.members)
        payload["evidence_observation_ids"] = list(
            self.evidence_observation_ids)
        payload["reasons"] = list(self.reasons)
        payload["fabrication_ready"] = False
        return payload


# --------------------------------------------------------------------------------------
# Builders
# --------------------------------------------------------------------------------------
def _b14_human_evidence() -> tuple[str, ...]:
    try:
        from app.cad_engine.d41_human_evidence import HUMAN_CONFIRMATIONS
    except Exception:  # noqa: BLE001 - absence is reported, never invented
        return ()
    return tuple(
        str(entry.get("confirmation_id"))
        for entry in HUMAN_CONFIRMATIONS
        if entry.get("topic") in ("member_b14_designation", "member_b14_name")
    )


def _section_verifications(
    structural_observations: Sequence[PageObservation],
    human_evidence: Sequence[str],
) -> dict[str, Any]:
    return {
        "B5": build_section_verification(
            "B5", "250UB31", structural_observations),
        "B6": build_section_verification(
            "B6", "250PFC", structural_observations),
        "B14": build_section_verification(
            "B14", "150UB18", structural_observations,
            existing_human_evidence=tuple(human_evidence)),
    }


def build_member_records(
    observations: Sequence[PageObservation],
    section_verifications: Mapping[str, Any],
    human_evidence: Sequence[str],
) -> dict[str, MemberRecord]:
    """Build the B5/B6/B14/ST2 records from the admitted observations."""
    st1_east = _observation(observations, "A1-P6-ST1-EAST")
    st1_west = _observation(observations, "A1-P6-ST1-WEST")
    st1_grid5 = _observation(observations, "A1-P6-GRID-5")
    st1_grid6 = _observation(observations, "A1-P6-GRID-6")
    b14_label = _observation(observations, "S101-P4-B14-STRINGER")
    b14_grid5 = _observation(observations, "S101-P4-GRID-5")
    b14_grid6 = _observation(observations, "S101-P4-GRID-6")

    b14_between = _between_y(
        b14_label.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        b14_grid5.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        b14_grid6.crop_image.region or (0.0, 0.0, 0.0, 0.0))
    st1_east_between = _between_y(
        st1_east.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        st1_grid5.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        st1_grid6.crop_image.region or (0.0, 0.0, 0.0, 0.0))
    st1_west_between = _between_y(
        st1_west.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        st1_grid5.crop_image.region or (0.0, 0.0, 0.0, 0.0),
        st1_grid6.crop_image.region or (0.0, 0.0, 0.0, 0.0))
    st1_location_consistent = bool(
        b14_between and (st1_east_between or st1_west_between))

    common_missing = (
        "member length, cut angles, end preparations, hole positions and connection "
        "design are not printed; nothing is inferred.",
        "quantity and unique physical instance are not printed; the mark is a type "
        "designation.",
        "the structural reading (and any connection association) requires genuine human "
        "review.",
    )

    return {
        MEMBER_B5: MemberRecord(
            mark=MEMBER_B5,
            section="250UB31",
            identity_status=MEMBER_IDENTITY_ESTABLISHED,
            section_observation_ids=(
                "S101-P4-B5-SECTION", "S102-P5-B5-SECTION",
                "S103-P6-B5-SECTION"),
            plan_label_observation_ids=("S102-P5-B5-PLAN-LABEL",),
            plan_sheets=("S102",),
            schedule_only_sheets=("S101", "S103"),
            architectural_reference_observation_ids=("A3-P8-250UB31",),
            physical_location=(
                "S102 upper level / low roof plan — beam line beside the stair void; "
                "adjacent printed marks B7, B4, B8, B10, B9, B11 and B3; detail 37/S401 "
                "call-out nearby. No B5 plan label was located on S101 or S103."),
            structural_role=(
                "Beam schedule member (mark B5 in the BEAM SCHEDULE); the sheets print "
                "no role word such as STRINGER or LINTEL for B5."),
            role_basis=(
                "Printed BEAM SCHEDULE row B5 = 250UB31 on S101/S102/S103 and the printed "
                "S102 plan label B5."),
            assembly_status=ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED,
            assembly_detail=(
                "No S401 detail prints B5 or 250UB31; the 250UB31 architectural reference "
                "on A3 p8 detail 4 prints no structural mark. No connection, level, "
                "length, quantity or instance is established."),
            conflict_status=section_verifications["B5"].overall_status,
            human_review_status=REVIEW_AI_AWAITING_REVIEW,
            human_evidence_referenced=(),
            missing_information=(
                "no connection detail prints B5; no 250UB31 connection detail was located "
                "in the inspected S401 details.",
                *common_missing,
            ),
            reasons=(
                "The mark, section and one printed S102 plan occurrence agree. The "
                "matching 250UB31 architectural note on A3 p8 is a section reference "
                "without a member mark, so it is not member identity.",
                "A mark is a type designation; no quantity or unique instance is "
                "printed.",
            ),
        ),
        MEMBER_B6: MemberRecord(
            mark=MEMBER_B6,
            section="250PFC",
            identity_status=MEMBER_IDENTITY_ESTABLISHED,
            section_observation_ids=(
                "S101-P4-B6-SECTION", "S102-P5-B6-SECTION",
                "S103-P6-B6-SECTION"),
            plan_label_observation_ids=(
                "S101-P4-B6-PLAN-LABEL", "S102-P5-B6-PLAN-LABEL"),
            plan_sheets=("S101", "S102"),
            schedule_only_sheets=("S103",),
            architectural_reference_observation_ids=("A3-P8-250PFC-LINTEL",),
            physical_location=(
                "S101 main level plan — upper-right framing on a beam line with two "
                "printed B6 labels, beside detail 21/S401 and F3; and S102 upper level / "
                "low roof plan — lower-left roof band beside the B8 labels and B3. No B6 "
                "plan label was located on S103."),
            structural_role=(
                "Beam schedule member (mark B6 in the BEAM SCHEDULE); the sheets print "
                "no role word such as STRINGER or LINTEL for B6."),
            role_basis=(
                "Printed BEAM SCHEDULE row B6 = 250PFC on S101/S102/S103 and the printed "
                "S101/S102 plan labels B6."),
            assembly_status=ASSEMBLY_MEMBER_ESTABLISHED_CONNECTIONS_UNRESOLVED,
            assembly_detail=(
                "The S401 250PFC details 21 and 30 print no B6 mark, and the A3 p8 250PFC "
                "lintel reference prints no structural mark. No connection, level, "
                "length, quantity or instance is established."),
            conflict_status=section_verifications["B6"].overall_status,
            human_review_status=REVIEW_AI_AWAITING_REVIEW,
            human_evidence_referenced=(),
            missing_information=(
                "no S401 detail prints B6; the 250PFC details 21/30 print no member mark.",
                *common_missing,
            ),
            reasons=(
                "The mark, section and printed S101/S102 plan occurrences agree. The A3 "
                "p8 250PFC lintel is a section match only; the structural sheet does not "
                "state that B6 is the detail-4 lintel.",
                "The A006 raw capture 200PFC on S102/S103 is preserved against the "
                "printed 250PFC; H4 records the printed page as supporting the recorded "
                "correction, which is not a human confirmation.",
                "A mark is a type designation; no quantity or unique instance is "
                "printed.",
            ),
        ),
        MEMBER_B14: MemberRecord(
            mark=MEMBER_B14,
            section="150UB18",
            identity_status=MEMBER_IDENTITY_ESTABLISHED,
            section_observation_ids=("S101-P4-B14-SECTION",),
            plan_label_observation_ids=("S101-P4-B14-STRINGER",),
            plan_sheets=("S101",),
            schedule_only_sheets=(),
            architectural_reference_observation_ids=(),
            physical_location=(
                "S101 main level plan — stair line labelled B14(STRINGER) between numeric "
                "gridlines 5 and 6; the S101 left-margin grid bubbles print 5 and 6. The "
                "location is consistent with the internal ST1 stair zone."
                if b14_between else
                "S101 main level plan — stair line labelled B14(STRINGER); the numeric "
                "grid relationship is not established by the captured grid bubbles."),
            structural_role=(
                "STRINGER — the printed plan label B14(STRINGER) states the role."),
            role_basis=(
                "The S101 plan label B14(STRINGER) and the S101 BEAM SCHEDULE row "
                "B14 = 150UB18."),
            assembly_status=(
                ASSEMBLY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT
                if st1_location_consistent else ASSEMBLY_UNRESOLVED),
            assembly_detail=(
                "B14 and the ST1 labels are both printed in the numeric grid 5-6 band, "
                "but no drawing prints a cross-reference from B14 to ST1; the exact "
                "internal stair assignment (detail 70 secondary or detail 73 main) is "
                "unresolved. B14 is not the exterior ST2 stair: H5 established that "
                "detail 74/ST2 and B14 are different physical stairs by disjoint printed "
                "locations and type."),
            conflict_status=section_verifications["B14"].overall_status,
            human_review_status=REVIEW_AI_AWAITING_REVIEW,
            human_evidence_referenced=tuple(human_evidence),
            missing_information=(
                "no printed cross-reference assigns B14 to detail 70 or detail 73.",
                "no S401 detail prints B14; the stair balustrade detail 31 prints no "
                "stringer mark.",
                *common_missing,
            ),
            reasons=(
                "The mark, section, role word STRINGER and printed grid location are "
                "source-supported. The pre-existing M1.36 human evidence "
                f"{', '.join(human_evidence) if human_evidence else '(none available)'} "
                "is referenced only for B14 = 150UB18 / B14 STRINGER and is not extended "
                "to ST2 or any connection.",
                "A matching STRINGER word or section size is not identity; the interior "
                "stair assignment remains unresolved.",
            ),
        ),
        MEMBER_ST2_STRINGERS: MemberRecord(
            mark="(no structural member mark located)",
            section="250PFC (architectural only)",
            identity_status=MEMBER_IDENTITY_ARCHITECTURAL_ONLY,
            section_observation_ids=(),
            plan_label_observation_ids=(
                "A1-P8-ST2", "A1-P8-GRID-K", "A1-P8-GRID-1", "A1-P8-GRID-2"),
            plan_sheets=("A1",),
            schedule_only_sheets=(),
            architectural_reference_observation_ids=("A3-P57-250PFC-STRINGERS",),
            physical_location=(
                "A1 page 8 lower level plan — ST2 exterior stair east of gridline K "
                "between numeric gridlines 1 and 2; A3 page 57 detail 74 is the exterior "
                "stair section referenced to grid K."),
            structural_role=(
                "Stair stringer (architectural role); no structural member mark or "
                "section is located for it."),
            role_basis=(
                "A3 p57 detail 74 prints '250PFC stringers each side' and an external "
                "open-riser stair; A1 p8 prints ST2 - EXTERIOR STAIR."),
            assembly_status=ASSEMBLY_UNRESOLVED,
            assembly_detail=(
                "The exterior ST2 stringers have no structural member mark, section, "
                "connection detail or support design in the inspected structural set; "
                "detail 31 stair balustrade prints no stringer mark. The architectural "
                "250PFC specification stands alone."),
            conflict_status=(
                "NO_STRUCTURAL_COUNTERPART_LOCATED; architectural 250PFC preserved"),
            human_review_status=REVIEW_AI_AWAITING_REVIEW,
            human_evidence_referenced=(),
            missing_information=(
                "no structural member mark or section for the exterior ST2 stringers was "
                "located on S100/S101/S102/S103/S401.",
                "no stringer length, cut angle, end preparation, hole position or "
                "connection design is printed.",
                "the architectural 250PFC section requires structural design and genuine "
                "human review.",
                *common_missing,
            ),
            reasons=(
                "The architectural stringer section and exterior stair location are "
                "source-supported, but the structural set prints no matching member. A "
                "matching 250PFC section elsewhere (B6) is not identity; H5 established "
                "that detail 74/ST2 and B14 are different physical stairs.",
            ),
        ),
    }


def build_connection_associations(
    observations: Sequence[PageObservation],
) -> tuple[ConnectionAssociation, ...]:
    """The printed detail/member associations, each with honest evidence strength."""
    return (
        ConnectionAssociation(
            association_id="B6-D21",
            member_marks=(MEMBER_B6,),
            detail_reference="S401 detail 21 (keyed S101) — 250PFC end plate",
            detail_observation_ids=("S401-P12-D21-250PFC-NO-MARK",),
            evidence_kind=CONNECTION_PLAN_ADJACENT,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The detail 21/S401 call-out is printed at the S101 beam line carrying "
                "the B6 labels, and the detail prints 250PFC. The detail itself prints no "
                "B6 mark, so the association is a plan-adjacent candidate only.",),
        ),
        ConnectionAssociation(
            association_id="B6-D30",
            member_marks=(MEMBER_B6,),
            detail_reference="S401 detail 30 (keyed S102) — 250PFC cleat",
            detail_observation_ids=("S401-P12-D30-250PFC-NO-MARK",),
            evidence_kind=CONNECTION_SECTION_ONLY,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "Detail 30 prints 250PFC and is keyed to S102, where B6 = 250PFC, but the "
                "detail prints no B6 mark and no leader ties it to the B6 plan label. A "
                "matching section and sheet key are not identity.",),
        ),
        ConnectionAssociation(
            association_id="B5-D29",
            member_marks=(MEMBER_B5,),
            detail_reference="S401 detail 29 (keyed S102) — B1/B2 roof-brace connection",
            detail_observation_ids=("S401-P12-D29-B1-B2-CONTROL",),
            evidence_kind=CONNECTION_NO_MARK,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "Detail 29 prints 200UB30 (B2) and 2/190x45 (B1); it prints no B5 or "
                "250UB31. No 250UB31 connection detail was located in the inspected S401 "
                "details.",),
        ),
        ConnectionAssociation(
            association_id="B14-D31",
            member_marks=(MEMBER_B14,),
            detail_reference="S401 detail 31 (keyed S102) — stair balustrade",
            detail_observation_ids=("S401-P12-D31-STAIR-BALUSTRADE",),
            evidence_kind=CONNECTION_NO_MARK,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The stair balustrade detail 31 prints 60x6/60x10/90x10 balustrade "
                "members; it prints no B14, 150UB18 or stringer mark. It cannot be "
                "assigned to B14.",),
        ),
        ConnectionAssociation(
            association_id="B14-D34-D39",
            member_marks=(MEMBER_B14,),
            detail_reference=(
                "S101 plan call-outs 34/S401 and 39/S402 printed near the B14 line"),
            detail_observation_ids=("S101-P4-B14-STRINGER",),
            evidence_kind=CONNECTION_PLAN_ADJACENT,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The S101 plan prints detail call-outs near the B14 line, but neither "
                "the plan label nor the inspected details print a B14 connection mark; "
                "the call-outs are plan-adjacent candidates only.",),
        ),
        ConnectionAssociation(
            association_id="B6-A3P8-LINTEL",
            member_marks=(MEMBER_B6,),
            detail_reference="A3 C-07.04 detail 4 — 250PFC lintel",
            detail_observation_ids=("A3-P8-250PFC-LINTEL",),
            evidence_kind=CONNECTION_SECTION_ONLY,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The architectural detail prints 250PFC and defers the lintel design to "
                "the engineer; it prints no structural member mark. The structural B6 = "
                "250PFC schedule row does not state that B6 is the detail-4 lintel.",),
        ),
        ConnectionAssociation(
            association_id="B5-A3P8-250UB31",
            member_marks=(MEMBER_B5,),
            detail_reference="A3 C-07.04 detail 4 — 250UB31 shown dashed at Living 2",
            detail_observation_ids=("A3-P8-250UB31",),
            evidence_kind=CONNECTION_SECTION_ONLY,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The architectural detail prints 250UB31 shown dashed at the Living 2 "
                "floor line but states no structural mark, extent or grid location. The "
                "structural B5 = 250UB31 schedule row does not establish that B5 is the "
                "Living 2 member.",),
        ),
        ConnectionAssociation(
            association_id="B14-A3P57-STRINGERS",
            member_marks=(MEMBER_B14, MEMBER_ST2_STRINGERS),
            detail_reference="A3 C-07.74 detail 74 — 250PFC stair stringers",
            detail_observation_ids=("A3-P57-250PFC-STRINGERS",),
            evidence_kind=CONNECTION_DIFFERENT_MEMBER,
            status=CONNECTION_NOT_SAME_MEMBER,
            established=False,
            printed_member_mark=None,
            reasons=(
                "H5 established that detail 74/ST2 (grid K / numeric 1-2, exterior open "
                "riser) and B14 (numeric grid 5-6, internal ST1 zone) are different "
                "physical stairs by disjoint printed locations and type. The 250PFC vs "
                "150UB18 difference is not a same-member discrepancy, and the word "
                "STRINGER is not identity.",),
        ),
        ConnectionAssociation(
            association_id="ST2-D31",
            member_marks=(MEMBER_ST2_STRINGERS,),
            detail_reference="S401 detail 31 (keyed S102) — stair balustrade",
            detail_observation_ids=("S401-P12-D31-STAIR-BALUSTRADE",),
            evidence_kind=CONNECTION_NO_MARK,
            status=CONNECTION_UNRESOLVED,
            established=False,
            printed_member_mark=None,
            reasons=(
                "The stair balustrade detail prints no stringer section or mark; it does "
                "not identify the exterior ST2 stringers.",),
        ),
        ConnectionAssociation(
            association_id="B15-D20-CONTROL",
            member_marks=("B15",),
            detail_reference="S401 detail 20 (keyed S101) — 250UC73 B15",
            detail_observation_ids=("S401-P12-D20-B15-CONTROL",),
            evidence_kind=CONNECTION_PRINTED_MARK,
            status=CONNECTION_ESTABLISHED,
            established=True,
            printed_member_mark="B15",
            reasons=(
                "Detail 20 prints the member mark B15 with 250UC73. This control proves "
                "the inspection can recognise a mark-specific connection; it is not a "
                "B5/B6/B14 association and grants no fabrication authority.",),
        ),
        ConnectionAssociation(
            association_id="B15-B16-B17-D38-CONTROL",
            member_marks=("B15", "B16", "B17"),
            detail_reference="S401 detail 38 (keyed S101) — B15/B16/B17 framing",
            detail_observation_ids=("S401-P12-D38-B15-B16-B17-CONTROL",),
            evidence_kind=CONNECTION_PRINTED_MARK,
            status=CONNECTION_ESTABLISHED,
            established=True,
            printed_member_mark="B15",
            reasons=(
                "Detail 38 prints B15 = 250UC73, B16 = 75x5 SHS and B17 = 250 SHS. This "
                "control proves the inspection can recognise mark-specific details; it "
                "is not a B5/B6/B14 association and grants no fabrication authority.",),
        ),
    )


def build_assembly_groups(
    members: Mapping[str, MemberRecord],
    connections: Sequence[ConnectionAssociation],
) -> tuple[AssemblyGroup, ...]:
    b5 = members[MEMBER_B5]
    b6 = members[MEMBER_B6]
    b14 = members[MEMBER_B14]
    st2 = members[MEMBER_ST2_STRINGERS]
    return (
        AssemblyGroup(
            reference_id="ASSEMBLY-B5",
            members=(MEMBER_B5,),
            status=b5.assembly_status,
            evidence_observation_ids=(
                b5.section_observation_ids + b5.plan_label_observation_ids),
            reasons=(
                "B5 is a printed member mark with a section and one S102 plan "
                "occurrence. No inspected S401 detail prints B5 or 250UB31.",),
        ),
        AssemblyGroup(
            reference_id="ASSEMBLY-B6",
            members=(MEMBER_B6,),
            status=b6.assembly_status,
            evidence_observation_ids=(
                b6.section_observation_ids + b6.plan_label_observation_ids),
            reasons=(
                "B6 is a printed member mark with a section and S101/S102 plan "
                "occurrences. The 250PFC details 21/30 and the A3 p8 lintel print no B6 "
                "mark.",),
        ),
        AssemblyGroup(
            reference_id="ASSEMBLY-B14-INTERNAL-STAIR",
            members=(MEMBER_B14, "ST1"),
            status=b14.assembly_status,
            evidence_observation_ids=(
                b14.section_observation_ids + b14.plan_label_observation_ids
                + ("A1-P6-ST1-EAST", "A1-P6-ST1-WEST",
                   "A1-P6-GRID-5", "A1-P6-GRID-6")),
            reasons=(
                "B14(STRINGER) and the ST1 labels are both printed in the numeric grid "
                "5-6 band, but no printed cross-reference assigns B14 to the internal "
                "main or secondary stair.",),
        ),
        AssemblyGroup(
            reference_id="ASSEMBLY-ST2-EXTERIOR-STAIR",
            members=(MEMBER_ST2_STRINGERS,),
            status=st2.assembly_status,
            evidence_observation_ids=(
                st2.architectural_reference_observation_ids
                + st2.plan_label_observation_ids),
            reasons=(
                "ST2 is printed as an exterior stair at grid K / numeric grids 1-2, but "
                "no structural stringer mark, section, connection or support is located.",),
        ),
        AssemblyGroup(
            reference_id="B14-VS-ST2",
            members=(MEMBER_B14, MEMBER_ST2_STRINGERS),
            status=ASSEMBLY_DIFFERENT_PHYSICAL_STAIRS,
            evidence_observation_ids=(
                "S101-P4-B14-STRINGER", "S101-P4-GRID-5", "S101-P4-GRID-6",
                "A1-P8-ST2", "A1-P8-GRID-K", "A1-P8-GRID-1", "A1-P8-GRID-2",
                "A3-P57-250PFC-STRINGERS"),
            reasons=(
                "H5 established DIFFERENT_PHYSICAL_STAIRS_BY_LOCATION_AND_TYPE: detail "
                "74/ST2 is at grid K / numeric 1-2 and is an exterior open-riser stair; "
                "B14 is at numeric grids 5-6 in the internal ST1 zone. The 250PFC vs "
                "150UB18 difference is not a same-member design discrepancy.",),
        ),
    )


def _search_summary(observations: Sequence[PageObservation]) -> dict[str, Any]:
    return {
        "searched_sheets": (
            "S101 page 4 rev F (MAIN LEVEL FLOOR & FOUNDATION PLAN)",
            "S102 page 5 rev F (UPPER LEVEL FLOOR & LOW ROOF PLAN)",
            "S103 page 6 rev F (HIGH ROOF PLAN)",
            "S401 page 12 rev E (STEEL DETAILS SHEET)",
        ),
        "plan_labels_located": {
            "B5": ["S102"],
            "B6": ["S101", "S102"],
            "B14": ["S101"],
            "ST2": ["A1"],
        },
        "schedule_only": {
            "B5": ["S101", "S103"],
            "B6": ["S103"],
        },
        "s401_details_printing_b5": [],
        "s401_details_printing_b6": [],
        "s401_details_printing_b14": [],
        "s401_250pfc_details_without_a_mark": [
            "DETAIL 21 / S101",
            "DETAIL 30 / S102",
        ],
        "s401_mark_specific_controls": {
            "DETAIL 20 / S101": ["B15"],
            "DETAIL 29 / S102": ["B1", "B2"],
            "DETAIL 38 / S101": ["B15", "B16", "B17"],
        },
        "search_method": (
            "The named structural pages were rendered at 150 dpi and inspected visually; "
            "the printed plan labels and detail call-outs were recorded as observations. "
            "This is a bounded search of the named pages."),
        "caveat": (
            "The absence of a B5/B6/B14 mark in the inspected S401 details is a bounded "
            "negative finding, not proof that no such mark exists elsewhere in the set or "
            "in another document."),
    }


def _unresolved_facts() -> tuple[str, ...]:
    return (
        "No unique physical instance or quantity is printed for B5, B6 or B14; a member "
        "mark is a type designation, and the same mark printed on two sheets is not proof "
        "of one physical instance.",
        "No member length, cut angle, end preparation, hole position or connection design "
        "is printed for B5, B6, B14 or the exterior ST2 stringers.",
        "No inspected S401 detail prints B5, B6 or B14. The 250PFC details 21 and 30 print "
        "no B6 mark, and detail 29 prints B1/B2 but no B5/250UB31.",
        "No S401 detail prints B14 or a stair stringer; detail 31 prints the balustrade "
        "only. The B14 interior stair assignment (detail 70 secondary or detail 73 main) "
        "has no printed cross-reference.",
        "The exterior ST2 stringers have no structural member mark or section; the "
        "architectural 250PFC specification stands alone pending structural design and "
        "human review.",
        "The A006 raw capture 200PFC for B6 on S102/S103 is preserved against the printed "
        "250PFC; H4 records the printed page as supporting the recorded correction, which "
        "is not a human confirmation.",
        "Every structural reading and every derived relationship requires genuine human "
        "review; no reviewer confirmation exists in H6.",
    )


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MemberAssemblyResolutionReport:
    observations: tuple[PageObservation, ...]
    verifications: tuple[Any, ...]
    members: Mapping[str, MemberRecord]
    section_verifications: Mapping[str, Any]
    connections: tuple[ConnectionAssociation, ...]
    assembly_groups: tuple[AssemblyGroup, ...]
    search_summary: Mapping[str, Any]
    unresolved_facts: tuple[str, ...]
    human_confirmation_obtained: bool = False
    artifacts: Mapping[str, str] | None = None

    def __post_init__(self) -> None:
        if self.human_confirmation_obtained:
            raise ValueError(
                "H6 obtained no genuine human confirmation; the report cannot claim one.")
        if set(self.members) != {
                MEMBER_B5, MEMBER_B6, MEMBER_B14, MEMBER_ST2_STRINGERS}:
            raise ValueError("the H6 member set is fixed: B5, B6, B14, ST2-STRINGERS.")
        if any(member.fabrication_authority for member in self.members.values()):
            raise ValueError("no H6 member may authorise fabrication.")
        if any(connection.fabrication_authority for connection in self.connections):
            raise ValueError("no H6 connection may authorise fabrication.")
        if any(group.fabrication_authority for group in self.assembly_groups):
            raise ValueError("no H6 assembly group may authorise fabrication.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": MEMBER_ASSEMBLY_SCHEMA,
            "version": MEMBER_ASSEMBLY_VERSION,
            "statement": (
                "B5, B6 and B14 are printed structural member marks with printed "
                "sections; B5 and B6 also have printed plan occurrences, and B14 has a "
                "printed STRINGER role and grid location. ST2 is an architectural "
                "exterior stair whose stringers have no located structural mark, section "
                "or connection. No inspected S401 detail prints B5, B6 or B14. No "
                "connection, quantity, length or unique instance is established, no "
                "human confirmation was obtained, and no fabrication authority is "
                "granted."),
            "source_documents": [
                {
                    "source_id": A1_SOURCE_ID,
                    "document_name": _registered(A1_SOURCE_ID).file_name,
                    "document_sha256": _registered(A1_SOURCE_ID).content_sha256,
                    "page_count": _registered(A1_SOURCE_ID).page_count,
                    "role": SOURCE_ROLE_DESIGN_ARCHITECTURAL,
                },
                {
                    "source_id": A3_SOURCE_ID,
                    "document_name": _registered(A3_SOURCE_ID).file_name,
                    "document_sha256": _registered(A3_SOURCE_ID).content_sha256,
                    "page_count": _registered(A3_SOURCE_ID).page_count,
                    "role": SOURCE_ROLE_DESIGN_ARCHITECTURAL,
                },
                {
                    "source_id": STRUCTURAL_SOURCE_ID,
                    "document_name": _registered(STRUCTURAL_SOURCE_ID).file_name,
                    "document_sha256": _registered(STRUCTURAL_SOURCE_ID).content_sha256,
                    "page_count": _registered(STRUCTURAL_SOURCE_ID).page_count,
                    "role": SOURCE_ROLE_DESIGN_STRUCTURAL,
                },
            ],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(
                    self.observations, self.verifications)
            ],
            "members": {
                mark: member.as_dict()
                for mark, member in self.members.items()
            },
            "section_verifications": {
                mark: verification.as_dict()
                for mark, verification in self.section_verifications.items()
            },
            "connections": [
                connection.as_dict() for connection in self.connections],
            "assembly_groups": [
                group.as_dict() for group in self.assembly_groups],
            "search_summary": dict(self.search_summary),
            "prior_evidence": {
                "M1.56H3": ARCHITECTURAL_COORDINATION_SCHEMA,
                "M1.56H4": STRUCTURAL_VERIFICATION_SCHEMA,
                "M1.56H5": STAIR_RECONCILIATION_SCHEMA,
            },
            "unresolved_facts": list(self.unresolved_facts),
            "human_confirmation": {
                "obtained": False,
                "note": (
                    "No genuine human confirmation was obtained in M1.56H6. The "
                    "pre-existing M1.36 B14 human evidence is referenced only for "
                    "B14 = 150UB18 / B14 STRINGER; it is not extended to ST2 or any "
                    "connection."),
            },
            "fabrication_authority": False,
            "fabrication_ready": False,
            "artifacts": dict(self.artifacts) if self.artifacts else None,
        }


def _registered(source_id: str) -> Any:
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    assert registered is not None
    return registered


def build_member_assembly_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H6_RENDER_DPI,
) -> MemberAssemblyResolutionReport:
    observations = admit_member_assembly_observations(
        source_bytes_by_source, dpi=dpi)
    verifications = verify_member_assembly_observations(
        observations, source_bytes_by_source)
    structural_observations = tuple(
        observation for observation in observations
        if observation.discipline == DISCIPLINE_STRUCTURAL)
    human_evidence = _b14_human_evidence()
    section_verifications = _section_verifications(
        structural_observations, human_evidence)
    members = build_member_records(
        observations, section_verifications, human_evidence)
    connections = build_connection_associations(observations)
    groups = build_assembly_groups(members, connections)
    return MemberAssemblyResolutionReport(
        observations=observations,
        verifications=verifications,
        members=members,
        section_verifications=section_verifications,
        connections=connections,
        assembly_groups=groups,
        search_summary=_search_summary(observations),
        unresolved_facts=_unresolved_facts(),
    )


def write_member_assembly_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    output_dir: str | Path,
    *,
    dpi: int = H6_RENDER_DPI,
) -> dict[str, Path]:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    observations = admit_member_assembly_observations(
        source_bytes_by_source, dpi=dpi)
    verifications = verify_member_assembly_observations(
        observations, source_bytes_by_source)
    structural_observations = tuple(
        observation for observation in observations
        if observation.discipline == DISCIPLINE_STRUCTURAL)
    human_evidence = _b14_human_evidence()
    section_verifications = _section_verifications(
        structural_observations, human_evidence)
    members = build_member_records(
        observations, section_verifications, human_evidence)
    connections = build_connection_associations(observations)
    groups = build_assembly_groups(members, connections)
    files: dict[str, Path] = {}
    for observation in observations:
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
    report = MemberAssemblyResolutionReport(
        observations=observations,
        verifications=verifications,
        members=members,
        section_verifications=section_verifications,
        connections=connections,
        assembly_groups=groups,
        search_summary=_search_summary(observations),
        unresolved_facts=_unresolved_facts(),
        artifacts={key: path.name for key, path in files.items()},
    )
    json_path = directory / "member_assembly_resolution_report.json"
    json_path.write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    files["report"] = json_path
    return files
