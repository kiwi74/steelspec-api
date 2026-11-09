"""M1.56H4 — REAL STRUCTURAL EVIDENCE VERIFICATION FOR SARSFIELD COORDINATION.

WHAT THIS MODULE IS
===================
M1.56H3 compared the real architectural A1/A3 text-layer observations with the EXISTING
A006 structural CAPTURE_READING artifacts.  It found three structural blockers:

  * B6 reads 250PFC on S101 but the raw capture reads 200PFC on S102 and S103; the existing
    A006 register records a CAPTURE_ERROR correction to 250PFC, which was not a human review;
  * the architectural FFL 25.900 has no numeric structural counterpart;
  * matching section sizes (250UB31 / 250PFC) were never member-identity evidence.

This module resolves what the PRINTED structural pages actually say, without inventing
anything.  It renders the real registered structural PDF (S101 page 4, S102 page 5, S103
page 6, all revision F) and records exact VISUAL `PageObservation`s through the existing
M1.56G/H1 evidence contract:

  * B6 section on each of the three sheets;
  * B5 section on each of the three sheets;
  * B14 section and the printed `B14 (STRINGER)` plan label on S101;
  * the only printed numeric structural level found: `WAFFLE FLOOR SLAB FFL: 22.900` on S101;
  * each sheet's printed title-block identity (drawing number, revision, title).

WHAT IS MECHANICALLY VERIFIED, WHAT IS AI, AND WHAT IS HUMAN
============================================================
The structural set is SCANNED and has no text layer.  Every H4 observation is therefore a
VISUAL observation extracted by an AI vision reading (`EXTRACTION_VISION_MODEL`) with review
status `AI_AWAITING_REVIEW`.  Verification re-renders the page and crop deterministically and
proves the source, page and crop pixels; it does NOT turn the visual reading into human
evidence and it never grants fabrication authority.

No human confirmation was obtained in this milestone.  The pre-existing M1.36 human
confirmation that B14 STRINGER is 150UB18 (HC-08/HC-09, Blair, 2026-11-01) is REFERENCED as
existing human evidence with its own provenance; it is not re-created, re-signed or extended
to any other member.

WHAT THE PRINTED PAGES ACTUALLY SAY
===================================
All three beam schedules print `B6  250PFC`.  The raw S102/S103 `200PFC` readings are
contradicted by the printed sheet; the recorded A006 correction to 250PFC is SUPPORTED by the
printed page.  The correction is still not a human confirmation.  All three schedules print
`B5  250UB31`.  S101 prints `B14  150UB18` in the beam schedule and `B14 (STRINGER)` in the
plan.  S101 prints `WAFFLE FLOOR SLAB  FFL: 22.900`; S102 and S103 print no numeric level.

A drawing title such as `UPPER LEVEL FLOOR & LOW ROOF PLAN` is NOT a numeric level and is
never recorded or compared as one.  Matching section sizes are NOT member identity.

AUTHORITY
=========
Every H4 observation is intended for CROSS_DISCIPLINE_COORDINATION.  Cross-discipline
evidence is coordination only: it never grants fabrication authority and never overrides the
other discipline.  A structural section printed on a structural sheet remains a structural
reading awaiting human review, not a fabrication release.

NO PRODUCTION ACCESS
====================
No database, Supabase, migration, catalogue, deployment, CAD, drawing or fabrication output.
The registered structural PDF is read locally; the existing A006 artifacts are read-only.
"""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.architectural_coordination import (
    CROSS_STATUS_NO_COUNTERPART,
    STRUCTURAL_CAPTURE_PATH,
    STRUCTURAL_REGISTER_PATH,
    load_structural_corrections,
    load_structural_readings,
)
from app.cad_engine.component_evidence import (
    CLASS_EXPLICITLY_SUPPORTED,
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
    FIELD_FAMILY_MEMBER_IDENTITY,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_SHEET_IDENTITY,
    FIELD_FAMILY_STRUCTURAL_LEVEL,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    REVIEW_AI_AWAITING_REVIEW,
    VALUE_LEVEL_M,
    VALUE_STRING,
    FieldSource,
    ObservationSource,
    PageObservation,
    PageObservationRefused,
    PageObservationVerification,
    TypedObservationValue,
    admit_page_observation,
    page_and_crop_image_evidence_with_bytes,
    page_observation_dict,
    verify_page_observation,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

__all__ = [
    "STRUCTURAL_VERIFICATION_SCHEMA",
    "STRUCTURAL_VERIFICATION_VERSION",
    "STRUCTURAL_SOURCE_ID",
    "STRUCTURAL_DOCUMENT_NAME",
    "STRUCTURAL_DOCUMENT_SHA256",
    "STRUCTURAL_PAGE_COUNT",
    "H4_RENDER_DPI",
    "H4_EXTRACTION_VERSION",
    "STRUCTURAL_LEVELS_FOUND",
    "ARCHITECTURAL_LEVELS_INVESTIGATED",
    "SECTION_STATUSES",
    "SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION",
    "SECTION_STATUS_RAW_AND_PRINTED_AGREE",
    "SECTION_STATUS_PRINTED_SHEETS_DISAGREE",
    "SECTION_STATUS_PRINTED_CONTRADICTS_EVIDENCE",
    "SECTION_STATUS_PRINTED_READING_MISSING",
    "SHEET_READING_STATUSES",
    "H4_OUTCOME_CAPTURE_CONFLICT_NARROWED",
    "H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW",
    "H4_OUTCOME_REMAINS_BLOCKED_NO_NUMERIC_COUNTERPART",
    "H4_OUTCOME_REMAINS_BLOCKED_IDENTITY_UNRESOLVED",
    "H4_OUTCOME_REMAINS_BLOCKED_NO_COUNTERPART",
    "MEMBER_IDENTITY_STATUSES",
    "H4_REFUSED_SHEET_ADDRESS_MISMATCH",
    "H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION",
    "H4_REFUSED_AI_OBSERVATION_CARRIES_CONFIRMATION",
    "H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW",
    "H4_REFUSED_VERIFICATION_NOT_AWAITING_REVIEW",
    "H4_REFUSED_PIXEL_EVIDENCE_INCOMPLETE",
    "StructuralSheet",
    "StructuralFact",
    "SHEETS",
    "FACTS_BY_SHEET",
    "PrintedSectionReading",
    "SheetReadingComparison",
    "SectionVerification",
    "LevelVerification",
    "LevelSearchSummary",
    "UnmatchedStructuralLevel",
    "MemberIdentityAssessment",
    "CoordinationBlocker",
    "StructuralEvidenceVerificationReport",
    "build_structural_observations",
    "admit_structural_observations",
    "verify_structural_observations",
    "build_section_verification",
    "build_level_verification",
    "build_member_identity_assessments",
    "build_coordination_blockers",
    "build_structural_evidence_verification_report",
    "write_structural_evidence_verification_report",
]

STRUCTURAL_VERIFICATION_SCHEMA = "steelspec-structural-evidence-verification-1"
STRUCTURAL_VERIFICATION_VERSION = "1.0.0"

STRUCTURAL_SOURCE_ID = STRUCTURAL_DESIGN_SOURCE_ID
_STRUCTURAL = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_SOURCE_ID)
assert _STRUCTURAL is not None
STRUCTURAL_DOCUMENT_NAME = _STRUCTURAL.file_name
STRUCTURAL_DOCUMENT_SHA256 = _STRUCTURAL.content_sha256
STRUCTURAL_PAGE_COUNT = _STRUCTURAL.page_count

#: The structural sheets are scanned; 150 dpi keeps the schedule rows and title blocks
#: legible while remaining a deterministic, hash-bound render identity.
H4_RENDER_DPI = 150
H4_EXTRACTION_VERSION = (
    "M1.56H4 AI vision reading (Claude), 2026-11-03; "
    "registered structural PDF rendered deterministically at 150 dpi")

STRUCTURAL_LEVELS_FOUND: tuple[float, ...] = (22.900,)
ARCHITECTURAL_LEVELS_INVESTIGATED: tuple[float, ...] = (20.200, 20.560, 25.900)

# --------------------------------------------------------------------------------------
# Section verification vocabulary
# --------------------------------------------------------------------------------------
SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION = \
    "PRINTED_SUPPORTS_RECORDED_CORRECTION_PENDING_HUMAN_REVIEW"
SECTION_STATUS_RAW_AND_PRINTED_AGREE = "RAW_AND_PRINTED_AGREE_PENDING_HUMAN_REVIEW"
SECTION_STATUS_PRINTED_SHEETS_DISAGREE = "PRINTED_SHEETS_DISAGREE"
SECTION_STATUS_PRINTED_CONTRADICTS_EVIDENCE = "PRINTED_CONTRADICTS_RECORDED_EVIDENCE"
SECTION_STATUSES = (
    SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION,
    SECTION_STATUS_RAW_AND_PRINTED_AGREE,
    SECTION_STATUS_PRINTED_SHEETS_DISAGREE,
    SECTION_STATUS_PRINTED_CONTRADICTS_EVIDENCE,
)

SHEET_READING_STATUS_RAW_AGREES_WITH_PRINTED = "RAW_AGREES_WITH_PRINTED"
SHEET_READING_STATUS_RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED = \
    "RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED"
SHEET_READING_STATUS_RAW_DISAGREES_WITH_PRINTED_UNEXPLAINED = \
    "RAW_DISAGREES_WITH_PRINTED_UNEXPLAINED"
SHEET_READING_STATUS_RAW_CAPTURE_ABSENT = "RAW_CAPTURE_ABSENT"
SHEET_READING_STATUSES = (
    SHEET_READING_STATUS_RAW_AGREES_WITH_PRINTED,
    SHEET_READING_STATUS_RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED,
    SHEET_READING_STATUS_RAW_DISAGREES_WITH_PRINTED_UNEXPLAINED,
    SHEET_READING_STATUS_RAW_CAPTURE_ABSENT,
)

# --------------------------------------------------------------------------------------
# H3 blocker outcomes
# --------------------------------------------------------------------------------------
H4_OUTCOME_CAPTURE_CONFLICT_NARROWED = \
    "CAPTURE_CONFLICT_NARROWED_PRINTED_PAGE_SUPPORTS_CORRECTION"
H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW = "REMAINS_PENDING_HUMAN_REVIEW"
H4_OUTCOME_REMAINS_BLOCKED_NO_NUMERIC_COUNTERPART = \
    "REMAINS_BLOCKED_NO_NUMERIC_STRUCTURAL_COUNTERPART"
H4_OUTCOME_REMAINS_BLOCKED_IDENTITY_UNRESOLVED = \
    "REMAINS_BLOCKED_MEMBER_IDENTITY_UNRESOLVED"
H4_OUTCOME_REMAINS_BLOCKED_NO_COUNTERPART = "REMAINS_BLOCKED_NO_COUNTERPART"

MEMBER_IDENTITY_SECTION_MATCH_ONLY = "SECTION_MATCH_ONLY_IDENTITY_UNESTABLISHED"
MEMBER_IDENTITY_ROLE_AND_SECTION_CONFLICT = \
    "ROLE_AND_SECTION_CONFLICT_IDENTITY_UNRESOLVED"
MEMBER_IDENTITY_STATUSES = (
    MEMBER_IDENTITY_SECTION_MATCH_ONLY,
    MEMBER_IDENTITY_ROLE_AND_SECTION_CONFLICT,
)

H4_REFUSED_SHEET_ADDRESS_MISMATCH = "H4_REFUSED_SHEET_ADDRESS_MISMATCH"
H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION = \
    "H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION"
H4_REFUSED_AI_OBSERVATION_CARRIES_CONFIRMATION = \
    "H4_REFUSED_AI_OBSERVATION_CARRIES_CONFIRMATION"
H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW = \
    "H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW"
H4_REFUSED_VERIFICATION_NOT_AWAITING_REVIEW = \
    "H4_REFUSED_VERIFICATION_NOT_AWAITING_REVIEW"
H4_REFUSED_PIXEL_EVIDENCE_INCOMPLETE = "H4_REFUSED_PIXEL_EVIDENCE_INCOMPLETE"

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*")


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _tokens(value: str) -> set[str]:
    return {match.group(0).casefold() for match in _TOKEN.finditer(value)}


# --------------------------------------------------------------------------------------
# The real structural sheets
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StructuralSheet:
    """One real scanned structural sheet and its printed title-block identity."""

    label: str
    source_id: str
    document_name: str
    document_sha256: str
    page_count: int
    drawing_number: str
    revision: str
    page_number: int
    drawing_title: str
    title_block_region: tuple[float, float, float, float]
    title_block_visual: str
    title_block_reference: str

    def __post_init__(self) -> None:
        for name in ("label", "source_id", "document_name", "drawing_number", "revision",
                     "drawing_title", "title_block_visual", "title_block_reference"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if not (isinstance(self.page_number, int) and not isinstance(self.page_number, bool)
                and 1 <= self.page_number <= self.page_count):
            raise ValueError("page_number must be a page of the document.")
        if not isinstance(self.title_block_region, tuple) \
                or len(self.title_block_region) != 4:
            raise ValueError("title_block_region must be (x0, y0, x1, y1).")
        x0, y0, x1, y1 = self.title_block_region
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError("title_block_region must lie inside the unit square.")
        # The printed identity must be present in the recorded visual observation.
        tokens = _tokens(self.title_block_visual)
        if self.drawing_number.casefold() not in tokens:
            raise ValueError(
                f"{self.label}: the drawing number is not in the recorded title-block "
                "visual observation; the identity is an address, not evidence.")
        if self.revision.casefold() not in tokens:
            raise ValueError(
                f"{self.label}: the revision is not in the recorded title-block visual "
                "observation; the identity is an address, not evidence.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "source_id": self.source_id,
            "document_name": self.document_name,
            "document_sha256": self.document_sha256,
            "page_count": self.page_count,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "drawing_title": self.drawing_title,
            "title_block_region": list(self.title_block_region),
            "title_block_visual": self.title_block_visual,
            "title_block_reference": self.title_block_reference,
        }


_TITLE_BLOCK_REGION = (0.855, 0.675, 0.999, 0.982)

SHEETS: tuple[StructuralSheet, ...] = (
    StructuralSheet(
        label="s101_p4_main_level",
        source_id=STRUCTURAL_SOURCE_ID,
        document_name=STRUCTURAL_DOCUMENT_NAME,
        document_sha256=STRUCTURAL_DOCUMENT_SHA256,
        page_count=STRUCTURAL_PAGE_COUNT,
        drawing_number="S101",
        revision="F",
        page_number=4,
        drawing_title="MAIN LEVEL FLOOR & FOUNDATION PLAN",
        title_block_region=_TITLE_BLOCK_REGION,
        title_block_visual=(
            "Title block prints JOB No. 38958, DWG No. S101 and REVISION F; the drawing "
            "title reads MAIN LEVEL FLOOR & FOUNDATION PLAN."),
        title_block_reference="S101 title block — drawing number, revision and title",
    ),
    StructuralSheet(
        label="s102_p5_upper_level_low_roof",
        source_id=STRUCTURAL_SOURCE_ID,
        document_name=STRUCTURAL_DOCUMENT_NAME,
        document_sha256=STRUCTURAL_DOCUMENT_SHA256,
        page_count=STRUCTURAL_PAGE_COUNT,
        drawing_number="S102",
        revision="F",
        page_number=5,
        drawing_title="UPPER LEVEL FLOOR & LOW ROOF PLAN",
        title_block_region=_TITLE_BLOCK_REGION,
        title_block_visual=(
            "Title block prints JOB No. 38958, DWG No. S102 and REVISION F; the drawing "
            "title reads UPPER LEVEL FLOOR & LOW ROOF PLAN."),
        title_block_reference="S102 title block — drawing number, revision and title",
    ),
    StructuralSheet(
        label="s103_p6_high_roof",
        source_id=STRUCTURAL_SOURCE_ID,
        document_name=STRUCTURAL_DOCUMENT_NAME,
        document_sha256=STRUCTURAL_DOCUMENT_SHA256,
        page_count=STRUCTURAL_PAGE_COUNT,
        drawing_number="S103",
        revision="F",
        page_number=6,
        drawing_title="HIGH ROOF PLAN",
        title_block_region=_TITLE_BLOCK_REGION,
        title_block_visual=(
            "Title block prints JOB No. 38958, DWG No. S103 and REVISION F; the drawing "
            "title reads HIGH ROOF PLAN."),
        title_block_reference="S103 title block — drawing number, revision and title",
    ),
)

#: The normalised evidence regions.  They were read from the real 150 dpi renders and are
#: the exact rectangles the visual observations were recorded from.
_B6_REGION = {
    "s101_p4_main_level": (0.47232, 0.67512, 0.60197, 0.69250),
    "s102_p5_upper_level_low_roof": (0.37548, 0.69307, 0.51138, 0.71103),
    "s103_p6_high_roof": (0.37548, 0.68624, 0.51138, 0.70390),
}
_B5_REGION = {
    "s101_p4_main_level": (0.47232, 0.65802, 0.60197, 0.67512),
    "s102_p5_upper_level_low_roof": (0.37548, 0.67569, 0.51138, 0.69307),
    "s103_p6_high_roof": (0.37548, 0.66885, 0.51138, 0.68624),
}
_B14_REGION = (0.47232, 0.81305, 0.60197, 0.83044)
_B14_STRINGER_REGION = (0.555, 0.360, 0.625, 0.395)
_FFL_22_900_REGION = (0.235, 0.265, 0.330, 0.315)


@dataclasses.dataclass(frozen=True)
class StructuralFact:
    """One printed structural fact to observe, with its exact region and reading."""

    observation_id: str
    sheet_label: str
    field_name: str
    field_family: str
    value_type: str
    value: Any
    unit: str | None
    region: tuple[float, float, float, float]
    region_reference: str
    detail_reference: str
    visual_observation: str
    interpretation: str
    mark: str | None = None
    scope_limitation: str | None = None
    evidence_classification: str = CLASS_EXPLICITLY_SUPPORTED

    def __post_init__(self) -> None:
        for name in ("observation_id", "sheet_label", "field_name", "field_family",
                     "value_type", "region_reference", "detail_reference",
                     "visual_observation", "interpretation"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if not isinstance(self.region, tuple) or len(self.region) != 4:
            raise ValueError("region must be (x0, y0, x1, y1).")
        x0, y0, x1, y1 = self.region
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError("region must lie inside the unit square.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "sheet_label": self.sheet_label,
            "field_name": self.field_name,
            "field_family": self.field_family,
            "value_type": self.value_type,
            "value": self.value,
            "unit": self.unit,
            "region": list(self.region),
            "region_reference": self.region_reference,
            "detail_reference": self.detail_reference,
            "visual_observation": self.visual_observation,
            "interpretation": self.interpretation,
            "mark": self.mark,
            "scope_limitation": self.scope_limitation,
            "evidence_classification": self.evidence_classification,
        }


def _section_fact(
    sheet: StructuralSheet,
    mark: str,
    section: str,
    region: tuple[float, float, float, float],
) -> StructuralFact:
    row_reference = f"{sheet.drawing_number} {sheet.drawing_title} — BEAM SCHEDULE row {mark}"
    return StructuralFact(
        observation_id=f"{sheet.drawing_number}-P{sheet.page_number}-{mark}-SECTION",
        sheet_label=sheet.label,
        field_name=f"beam_{mark.casefold()}_section",
        field_family=FIELD_FAMILY_MEMBER_SECTION,
        value_type=VALUE_STRING,
        value=section,
        unit=None,
        region=region,
        region_reference=row_reference,
        detail_reference=f"BEAM SCHEDULE row {mark}",
        visual_observation=(
            f"The printed BEAM SCHEDULE row {mark} reads '{section}' on "
            f"{sheet.drawing_number} page {sheet.page_number} revision {sheet.revision}."),
        interpretation=(
            f"The beam schedule assigns section {section} to mark {mark}; it does not "
            "establish the member's extent, connection, architectural counterpart or "
            "occurrence."),
        mark=mark,
    )


S101 = SHEETS[0]
S102 = SHEETS[1]
S103 = SHEETS[2]

FACTS_BY_SHEET: dict[str, tuple[StructuralFact, ...]] = {
    S101.label: (
        StructuralFact(
            observation_id="S101-P4-SHEET-IDENTITY",
            sheet_label=S101.label,
            field_name="sheet_identity",
            field_family=FIELD_FAMILY_SHEET_IDENTITY,
            value_type=VALUE_STRING,
            value="S101 rev F — MAIN LEVEL FLOOR & FOUNDATION PLAN",
            unit=None,
            region=S101.title_block_region,
            region_reference=S101.title_block_reference,
            detail_reference="TITLE BLOCK",
            visual_observation=S101.title_block_visual,
            interpretation=(
                "The printed title block identifies the sheet; the drawing number and "
                "revision are read visually because the scanned sheet has no text layer."),
        ),
        _section_fact(S101, "B5", "250UB31", _B5_REGION[S101.label]),
        _section_fact(S101, "B6", "250PFC", _B6_REGION[S101.label]),
        _section_fact(S101, "B14", "150UB18", _B14_REGION),
        StructuralFact(
            observation_id="S101-P4-B14-STRINGER",
            sheet_label=S101.label,
            field_name="stair_stringer_member_label",
            field_family=FIELD_FAMILY_MEMBER_IDENTITY,
            value_type=VALUE_STRING,
            value="B14(STRINGER)",
            unit=None,
            region=_B14_STRINGER_REGION,
            region_reference=(
                "S101 plan callout near 41/S402 — the printed line label B14(STRINGER)"),
            detail_reference="Plan callout 41/S402 — stair line",
            visual_observation=(
                "The S101 plan prints the line label 'B14(STRINGER)' beside the stair; the "
                "adjacent beam schedule row B14 reads '150UB18'."),
            interpretation=(
                "The structural plan identifies a stair line as member B14 and describes "
                "its role as STRINGER; the beam schedule assigns B14 the section 150UB18."),
            mark="B14",
        ),
        StructuralFact(
            observation_id="S101-P4-FFL-22.900",
            sheet_label=S101.label,
            field_name="waffle_floor_slab_ffl",
            field_family=FIELD_FAMILY_STRUCTURAL_LEVEL,
            value_type=VALUE_LEVEL_M,
            value=22.900,
            unit="m",
            region=_FFL_22_900_REGION,
            region_reference="S101 plan note — WAFFLE FLOOR SLAB / FFL: 22.900",
            detail_reference="WAFFLE FLOOR SLAB note",
            visual_observation=(
                "The S101 plan note prints 'WAFFLE FLOOR SLAB  FFL: 22.900' and describes "
                "110 SLAB ON 220 PODS + SE72 MESH."),
            interpretation=(
                "The structural sheet prints the numeric finished-floor level 22.900 for "
                "the waffle floor slab; no other numeric level is printed on S101."),
        ),
    ),
    S102.label: (
        StructuralFact(
            observation_id="S102-P5-SHEET-IDENTITY",
            sheet_label=S102.label,
            field_name="sheet_identity",
            field_family=FIELD_FAMILY_SHEET_IDENTITY,
            value_type=VALUE_STRING,
            value="S102 rev F — UPPER LEVEL FLOOR & LOW ROOF PLAN",
            unit=None,
            region=S102.title_block_region,
            region_reference=S102.title_block_reference,
            detail_reference="TITLE BLOCK",
            visual_observation=S102.title_block_visual,
            interpretation=(
                "The printed title block identifies the sheet and its plan title; the title "
                "is not a numeric level."),
        ),
        _section_fact(S102, "B5", "250UB31", _B5_REGION[S102.label]),
        _section_fact(S102, "B6", "250PFC", _B6_REGION[S102.label]),
    ),
    S103.label: (
        StructuralFact(
            observation_id="S103-P6-SHEET-IDENTITY",
            sheet_label=S103.label,
            field_name="sheet_identity",
            field_family=FIELD_FAMILY_SHEET_IDENTITY,
            value_type=VALUE_STRING,
            value="S103 rev F — HIGH ROOF PLAN",
            unit=None,
            region=S103.title_block_region,
            region_reference=S103.title_block_reference,
            detail_reference="TITLE BLOCK",
            visual_observation=S103.title_block_visual,
            interpretation=(
                "The printed title block identifies the sheet and its plan title; the title "
                "is not a numeric level."),
        ),
        _section_fact(S103, "B5", "250UB31", _B5_REGION[S103.label]),
        _section_fact(S103, "B6", "250PFC", _B6_REGION[S103.label]),
    ),
}


def _sheet(label: str) -> StructuralSheet:
    for sheet in SHEETS:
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


# --------------------------------------------------------------------------------------
# Observations
# --------------------------------------------------------------------------------------
def build_structural_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H4_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Record every H4 printed structural fact as a VISUAL, AI_AWAITING_REVIEW observation."""
    observations: list[PageObservation] = []
    for sheet in SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        for fact in FACTS_BY_SHEET[sheet.label]:
            page_image, crop_image, _, _ = page_and_crop_image_evidence_with_bytes(
                data,
                sheet.page_number,
                fact.region,
                dpi=dpi,
                reference_prefix=(
                    f"{sheet.source_id}:{sheet.page_number}:{fact.observation_id}"),
                source_id=sheet.source_id,
            )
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
            observations.append(PageObservation(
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
                extraction_version=H4_EXTRACTION_VERSION,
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
                    "Real registered structural source; the sheet is scanned and has no "
                    "text layer.",
                    "This is an AI VISION_MODEL reading awaiting human review; it is not a "
                    "human confirmation and never grants fabrication authority.",
                    "Page and crop pixels are hash-bound to the deterministic renderer and "
                    "dpi recorded on the observation.",
                    "A drawing title is not a numeric level; a matching section size is not "
                    "member identity.",
                ),
            ))
    return tuple(observations)


def admit_structural_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H4_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Admit every H4 structural observation against the registered structural source."""
    return tuple(
        admit_page_observation(observation)
        for observation in build_structural_observations(
            source_bytes_by_source, dpi=dpi)
    )


def _sheet_for_observation(
    observation: PageObservation,
    sheets: Sequence[StructuralSheet],
) -> StructuralSheet:
    for sheet in sheets:
        if sheet.source_id == observation.source.source_id \
                and sheet.page_number == observation.source.page_number:
            return sheet
    raise PageObservationRefused(
        H4_REFUSED_SHEET_ADDRESS_MISMATCH,
        f"{observation.observation_id!r} cites source "
        f"{observation.source.source_id!r} page {observation.source.page_number}; no H4 "
        "sheet has that address.")


def _require_printed_identity(observation: PageObservation) -> None:
    """A sheet-identity visual observation must name its own printed identity."""
    text = observation.visual_observation or ""
    tokens = _tokens(text)
    for label, value in (
            ("drawing number", observation.source.drawing_number),
            ("revision", observation.source.revision)):
        if value.casefold() not in tokens:
            raise PageObservationRefused(
                H4_REFUSED_SHEET_IDENTITY_NOT_IN_VISUAL_OBSERVATION,
                f"{observation.observation_id!r} records {label} {value!r}, but that "
                f"value is not an exact token in the visual observation {text!r}.")


def verify_structural_observations(
    observations: Sequence[PageObservation],
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    sheets: Sequence[StructuralSheet] = SHEETS,
) -> tuple[PageObservationVerification, ...]:
    """Verify every observation's pixels; refuse any attempt to treat AI as human.

    The structural sheets have no text layer, so this proves the source, page and crop
    pixels, not the printed reading.  A passing H4 observation is still
    ``AWAITING_REVIEW`` and never operational evidence.
    """
    verifications: list[PageObservationVerification] = []
    for observation in observations:
        sheet = _sheet_for_observation(observation, sheets)
        if observation.source.drawing_number != sheet.drawing_number \
                or observation.source.revision != sheet.revision:
            raise PageObservationRefused(
                H4_REFUSED_SHEET_ADDRESS_MISMATCH,
                f"{observation.observation_id!r} records "
                f"{observation.source.drawing_number!r} rev "
                f"{observation.source.revision!r}; the H4 sheet is "
                f"{sheet.drawing_number!r} rev {sheet.revision!r}.")
        if observation.review_status != REVIEW_AI_AWAITING_REVIEW:
            raise PageObservationRefused(
                H4_REFUSED_OBSERVATION_NOT_AI_AWAITING_REVIEW,
                f"{observation.observation_id!r} is {observation.review_status!r}; an H4 "
                "printed structural reading is AI_AWAITING_REVIEW until a genuine human "
                "reviewer confirms it.")
        if observation.reviewer_confirmation is not None:
            raise PageObservationRefused(
                H4_REFUSED_AI_OBSERVATION_CARRIES_CONFIRMATION,
                f"{observation.observation_id!r} carries a reviewer confirmation while it "
                "is AI_AWAITING_REVIEW; an AI reading cannot be promoted by attaching a "
                "confirmation.")
        data = _source_bytes(source_bytes_by_source, observation.source.source_id)
        verification = verify_page_observation(observation, data)
        if verification.status != PAGE_VERIFICATION_AWAITING_REVIEW:
            raise PageObservationRefused(
                H4_REFUSED_VERIFICATION_NOT_AWAITING_REVIEW,
                f"{observation.observation_id!r} verified as {verification.status!r}: "
                f"{'; '.join(verification.reasons) or 'no reason stated'}. A scanned AI "
                "reading must verify as AWAITING_REVIEW, never as operational evidence.")
        if verification.operational_verified:
            raise PageObservationRefused(
                H4_REFUSED_VERIFICATION_NOT_AWAITING_REVIEW,
                f"{observation.observation_id!r} reported operational_verified; an AI "
                "reading cannot be operational evidence.")
        if not (verification.source_admitted
                and verification.document_hash_matches
                and verification.page_image_hash_matches
                and verification.crop_image_hash_matches):
            raise PageObservationRefused(
                H4_REFUSED_PIXEL_EVIDENCE_INCOMPLETE,
                f"{observation.observation_id!r} did not prove its source, page and crop "
                f"pixels: {verification.as_dict()}.")
        if observation.field_family == FIELD_FAMILY_SHEET_IDENTITY:
            _require_printed_identity(observation)
        verifications.append(verification)
    return tuple(verifications)


def _observation_by_id(
    observations: Sequence[PageObservation], observation_id: str,
) -> PageObservation:
    for observation in observations:
        if observation.observation_id == observation_id:
            return observation
    raise ValueError(f"unknown observation {observation_id!r}.")


# --------------------------------------------------------------------------------------
# Section verification — printed page versus the existing A006 raw capture/corrections
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class PrintedSectionReading:
    """One H4 printed section reading for one mark on one sheet."""

    mark: str
    section: str
    drawing_number: str
    revision: str
    page_number: int
    observation_id: str
    review_status: str = REVIEW_AI_AWAITING_REVIEW
    fabrication_authority: bool = False

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class SheetReadingComparison:
    """The printed reading and the raw A006 capture/correction for one sheet/mark."""

    drawing_number: str
    page_number: int
    printed_section: str
    raw_section: str | None
    correction_previous: str | None
    correction_corrected: str | None
    status: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.status not in SHEET_READING_STATUSES:
            raise ValueError(f"unknown sheet reading status {self.status!r}.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "drawing_number": self.drawing_number,
            "page_number": self.page_number,
            "printed_section": self.printed_section,
            "raw_section": self.raw_section,
            "correction_previous": self.correction_previous,
            "correction_corrected": self.correction_corrected,
            "status": self.status,
            "reasons": list(self.reasons),
        }


@dataclasses.dataclass(frozen=True)
class SectionVerification:
    """What the PRINTED structural pages say about one mark, conflicts preserved."""

    mark: str
    section: str
    printed_readings: tuple[PrintedSectionReading, ...]
    sheet_comparisons: tuple[SheetReadingComparison, ...]
    overall_status: str
    human_confirmed: bool
    fabrication_authority: bool
    review_status: str
    existing_human_evidence: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.overall_status not in SECTION_STATUSES:
            raise ValueError(f"unknown section status {self.overall_status!r}.")
        if self.human_confirmed and self.review_status != "HUMAN_CONFIRMED":
            raise ValueError(
                "a section cannot be human_confirmed while its review_status is not "
                "HUMAN_CONFIRMED.")
        if self.fabrication_authority:
            raise ValueError(
                "H4 structural evidence is coordination evidence and cannot authorise "
                "fabrication.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "printed_readings": [
                reading.as_dict() for reading in self.printed_readings],
            "sheet_comparisons": [
                comparison.as_dict() for comparison in self.sheet_comparisons],
            "overall_status": self.overall_status,
            "human_confirmed": self.human_confirmed,
            "fabrication_authority": self.fabrication_authority,
            "review_status": self.review_status,
            "existing_human_evidence": list(self.existing_human_evidence),
            "reasons": list(self.reasons),
        }


def _raw_reading_for(
    readings: Sequence[Any], mark: str, drawing_number: str,
) -> Any | None:
    for reading in readings:
        if reading.mark == mark and reading.drawing_number == drawing_number:
            return reading
    return None


def _correction_for(
    corrections: Sequence[Any], mark: str, drawing_number: str,
) -> Any | None:
    for correction in corrections:
        if correction.mark == mark and correction.drawing_number == drawing_number:
            return correction
    return None


def build_section_verification(
    mark: str,
    section: str,
    observations: Sequence[PageObservation],
    *,
    readings: Sequence[Any] | None = None,
    corrections: Sequence[Any] | None = None,
    existing_human_evidence: Sequence[str] = (),
) -> SectionVerification:
    """Compare the printed section on every observed sheet with the raw A006 evidence.

    The printed page is the H4 AI reading.  A raw capture that disagrees is only
    ``SUPPORTED_BY_PRINTED`` when a recorded correction moves the raw value to the printed
    value; that correction is still NOT a human confirmation.
    """
    all_readings = tuple(readings) if readings is not None else load_structural_readings()
    all_corrections = (
        tuple(corrections) if corrections is not None
        else load_structural_corrections())
    printed = tuple(
        PrintedSectionReading(
            mark=mark,
            section=str(observation.observed_value.value),
            drawing_number=observation.source.drawing_number,
            revision=observation.source.revision,
            page_number=observation.source.page_number,
            observation_id=observation.observation_id,
        )
        for observation in observations
        if observation.field_family == FIELD_FAMILY_MEMBER_SECTION
        and observation.field_name == f"beam_{mark.casefold()}_section"
    )
    if not printed:
        raise ValueError(f"no printed section observation for mark {mark!r}.")
    comparisons: list[SheetReadingComparison] = []
    for reading in printed:
        raw = _raw_reading_for(all_readings, mark, reading.drawing_number)
        correction = _correction_for(all_corrections, mark, reading.drawing_number)
        raw_section = raw.section if raw is not None else None
        if raw_section is None:
            status = SHEET_READING_STATUS_RAW_CAPTURE_ABSENT
            reasons = (
                f"the existing A006 capture has no raw section reading for {mark} on "
                f"{reading.drawing_number}.",)
        elif raw_section == reading.section:
            status = SHEET_READING_STATUS_RAW_AGREES_WITH_PRINTED
            reasons = (
                f"the raw A006 capture for {mark} on {reading.drawing_number} reads "
                f"{raw_section!r}, which agrees with the printed {reading.section!r}.",)
        elif correction is not None \
                and correction.previous_reading == raw_section \
                and correction.corrected_reading == reading.section:
            status = SHEET_READING_STATUS_RAW_DISAGREES_CORRECTION_SUPPORTED_BY_PRINTED
            reasons = (
                f"the raw A006 capture for {mark} on {reading.drawing_number} reads "
                f"{raw_section!r}; the printed page reads {reading.section!r}; the existing "
                f"{correction.classification} correction moves {raw_section!r} to "
                f"{reading.section!r}. The printed page SUPPORTS the correction, but the "
                "correction is not a human confirmation.",)
        else:
            status = SHEET_READING_STATUS_RAW_DISAGREES_WITH_PRINTED_UNEXPLAINED
            reasons = (
                f"the raw A006 capture for {mark} on {reading.drawing_number} reads "
                f"{raw_section!r}, the printed page reads {reading.section!r}, and no "
                "recorded correction explains the difference. Both are preserved.",)
        comparisons.append(SheetReadingComparison(
            drawing_number=reading.drawing_number,
            page_number=reading.page_number,
            printed_section=reading.section,
            raw_section=raw_section,
            correction_previous=(
                correction.previous_reading if correction is not None else None),
            correction_corrected=(
                correction.corrected_reading if correction is not None else None),
            status=status,
            reasons=reasons,
        ))
    printed_values = {reading.section for reading in printed}
    statuses = {comparison.status for comparison in comparisons}
    if len(printed_values) > 1:
        overall = SECTION_STATUS_PRINTED_SHEETS_DISAGREE
    elif statuses <= {SHEET_READING_STATUS_RAW_AGREES_WITH_PRINTED,
                      SHEET_READING_STATUS_RAW_CAPTURE_ABSENT}:
        overall = SECTION_STATUS_RAW_AND_PRINTED_AGREE
    elif SHEET_READING_STATUS_RAW_DISAGREES_WITH_PRINTED_UNEXPLAINED in statuses:
        overall = SECTION_STATUS_PRINTED_CONTRADICTS_EVIDENCE
    else:
        overall = SECTION_STATUS_PRINTED_SUPPORTS_RECORDED_CORRECTION
    if existing_human_evidence:
        human_note = (
            f"Pre-existing human evidence {', '.join(existing_human_evidence)} is "
            "referenced with its own provenance; H4 did not obtain, re-sign or extend it.")
    else:
        human_note = "No human confirmation of this printed reading exists."
    reasons = (
        f"All H4 printed readings are AI VISION_MODEL readings awaiting review. "
        f"{human_note}",
    )
    return SectionVerification(
        mark=mark,
        section=section,
        printed_readings=printed,
        sheet_comparisons=tuple(comparisons),
        overall_status=overall,
        human_confirmed=False,
        fabrication_authority=False,
        review_status=REVIEW_AI_AWAITING_REVIEW,
        existing_human_evidence=tuple(existing_human_evidence),
        reasons=reasons,
    )


# --------------------------------------------------------------------------------------
# Levels — a printed numeric value, never a title
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class LevelVerification:
    """One architectural level checked for a PRINTED numeric structural counterpart."""

    level_m: float
    architectural_observation_ids: tuple[str, ...]
    architectural_citations: tuple[str, ...]
    structural_counterparts: tuple[float, ...]
    status: str
    blocked: bool
    fabrication_authority: bool
    reasons: tuple[str, ...]
    scope_limitation: str

    def __post_init__(self) -> None:
        if self.fabrication_authority:
            raise ValueError("level coordination evidence cannot authorise fabrication.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "level_m": self.level_m,
            "architectural_observation_ids": list(self.architectural_observation_ids),
            "architectural_citations": list(self.architectural_citations),
            "structural_counterparts": list(self.structural_counterparts),
            "status": self.status,
            "blocked": self.blocked,
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
            "scope_limitation": self.scope_limitation,
        }


@dataclasses.dataclass(frozen=True)
class LevelSearchSummary:
    """The method and the actual result of the numeric-level search on S101/S102/S103."""

    searched_sheets: tuple[dict[str, Any], ...]
    search_method: str
    levels_found: tuple[float, ...]
    requested_levels_not_found: tuple[float, ...]
    titles_are_not_levels: tuple[str, ...]
    statement: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "searched_sheets": [dict(sheet) for sheet in self.searched_sheets],
            "search_method": self.search_method,
            "levels_found": list(self.levels_found),
            "requested_levels_not_found": list(self.requested_levels_not_found),
            "titles_are_not_levels": list(self.titles_are_not_levels),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class UnmatchedStructuralLevel:
    """A printed structural numeric level with no architectural counterpart in the H3 set."""

    level_m: float
    observation_id: str
    citation: str
    status: str
    fabrication_authority: bool
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "level_m": self.level_m,
            "observation_id": self.observation_id,
            "citation": self.citation,
            "status": self.status,
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
        }


def build_level_verification(
    observations: Sequence[PageObservation],
    architectural_observations: Sequence[PageObservation] | None = None,
) -> tuple[LevelVerification, ...]:
    """Check the architectural levels against the PRINTED structural numeric levels."""
    structural_levels = tuple(
        observation for observation in observations
        if observation.field_family == FIELD_FAMILY_STRUCTURAL_LEVEL
    )
    structural_values = tuple(
        float(observation.observed_value.value)
        for observation in structural_levels
    )
    verifications: list[LevelVerification] = []
    for level in ARCHITECTURAL_LEVELS_INVESTIGATED:
        if architectural_observations is not None:
            arch = tuple(
                observation for observation in architectural_observations
                if observation.field_family == FIELD_FAMILY_FINISHED_FLOOR_LEVEL
                and float(observation.observed_value.value) == level
            )
            arch_ids = tuple(observation.observation_id for observation in arch)
            arch_citations = tuple(
                f"{observation.source.document_name} "
                f"{observation.source.drawing_number} page "
                f"{observation.source.page_number} rev {observation.source.revision}"
                for observation in arch
            )
        else:
            arch_ids = ()
            arch_citations = ()
        counterparts = tuple(value for value in structural_values if value == level)
        status = (
            "NUMERIC_COUNTERPART_AGREES_PENDING_HUMAN_REVIEW"
            if counterparts else "NO_NUMERIC_STRUCTURAL_COUNTERPART"
        )
        verifications.append(LevelVerification(
            level_m=level,
            architectural_observation_ids=arch_ids,
            architectural_citations=arch_citations,
            structural_counterparts=counterparts,
            status=status,
            blocked=True,
            fabrication_authority=False,
            reasons=(
                (f"S101, S102 and S103 were searched for a printed numeric level equal to "
                 f"{level:.3f}; none was printed. The plan titles 'MAIN LEVEL FLOOR & "
                 "FOUNDATION PLAN', 'UPPER LEVEL FLOOR & LOW ROOF PLAN' and 'HIGH ROOF "
                 "PLAN' are titles, not numeric levels, and are not inferred as levels.")
                if not counterparts else
                (f"A printed structural numeric level equal to {level:.3f} was found; the "
                 "reading is AI and awaits human review."),
            ),
            scope_limitation=(
                "The absence of a printed numeric counterpart is not evidence that the "
                "architectural level is wrong; it is an unresolved coordination item."),
        ))
    return tuple(verifications)


def build_level_search_summary() -> LevelSearchSummary:
    return LevelSearchSummary(
        searched_sheets=tuple(
            {
                "drawing_number": sheet.drawing_number,
                "revision": sheet.revision,
                "page_number": sheet.page_number,
                "drawing_title": sheet.drawing_title,
                "printed_numeric_levels_found": [
                    level for level in STRUCTURAL_LEVELS_FOUND
                    if sheet.drawing_number == "S101"
                ],
            }
            for sheet in SHEETS
        ),
        search_method=(
            "The registered structural PDF pages 4 (S101), 5 (S102) and 6 (S103) were "
            "rendered at 150 dpi; each full page was OCR-scanned with tesseract (psm 3, 6 "
            "and 11) for numeric level patterns and visually reviewed at high resolution. "
            "Only printed numeric callouts count as levels."),
        levels_found=STRUCTURAL_LEVELS_FOUND,
        requested_levels_not_found=tuple(
            level for level in ARCHITECTURAL_LEVELS_INVESTIGATED
            if level not in STRUCTURAL_LEVELS_FOUND
        ),
        titles_are_not_levels=tuple(sheet.drawing_title for sheet in SHEETS),
        statement=(
            "S101 prints 'WAFFLE FLOOR SLAB FFL: 22.900'. S102 and S103 print no numeric "
            "level. No printed numeric level equal to 20.200, 20.560 or 25.900 was found. "
            "A drawing title is not a level and no level is inferred from a title."),
    )


def build_unmatched_structural_levels(
    observations: Sequence[PageObservation],
) -> tuple[UnmatchedStructuralLevel, ...]:
    levels: list[UnmatchedStructuralLevel] = []
    for observation in observations:
        if observation.field_family != FIELD_FAMILY_STRUCTURAL_LEVEL:
            continue
        value = float(observation.observed_value.value)
        if value in ARCHITECTURAL_LEVELS_INVESTIGATED:
            continue
        levels.append(UnmatchedStructuralLevel(
            level_m=value,
            observation_id=observation.observation_id,
            citation=(
                f"{observation.source.document_name} "
                f"{observation.source.drawing_number} page "
                f"{observation.source.page_number} rev {observation.source.revision} "
                f"— {observation.source.region_reference}"),
            status="NO_ARCHITECTURAL_COUNTERPART_IN_H3_SET",
            fabrication_authority=False,
            reasons=(
                f"The structural sheet prints the numeric level {value:.3f}; the H3 "
                "architectural level observations are 20.200, 20.560 and 25.900. No "
                "relationship is inferred and no level is re-labelled.",),
        ))
    return tuple(levels)


# --------------------------------------------------------------------------------------
# Member identity — matching section sizes never establish identity
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class MemberIdentityAssessment:
    """One architectural member reference assessed against the structural evidence."""

    reference_id: str
    architectural_section: str
    architectural_observation_id: str
    architectural_citation: str
    architectural_context: str
    structural_section_candidates: tuple[str, ...]
    structural_role_candidates: tuple[str, ...]
    identity_established: bool
    section_match_only: bool
    status: str
    human_evidence_referenced: tuple[str, ...]
    fabrication_authority: bool
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.status not in MEMBER_IDENTITY_STATUSES:
            raise ValueError(f"unknown member identity status {self.status!r}.")
        if self.fabrication_authority:
            raise ValueError("member identity evidence cannot authorise fabrication.")
        if self.identity_established:
            raise ValueError(
                "this milestone has no source evidence that establishes member identity "
                "from a matching section or role alone.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "architectural_section": self.architectural_section,
            "architectural_observation_id": self.architectural_observation_id,
            "architectural_citation": self.architectural_citation,
            "architectural_context": self.architectural_context,
            "structural_section_candidates": list(self.structural_section_candidates),
            "structural_role_candidates": list(self.structural_role_candidates),
            "identity_established": self.identity_established,
            "section_match_only": self.section_match_only,
            "status": self.status,
            "human_evidence_referenced": list(self.human_evidence_referenced),
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
        }


def _existing_b14_human_evidence() -> tuple[str, ...]:
    """The M1.36 human confirmation ids about B14, if that module is importable."""
    try:
        from app.cad_engine.d41_human_evidence import HUMAN_CONFIRMATIONS
    except Exception:  # noqa: BLE001 - absence is reported, never invented
        return ()
    return tuple(
        str(entry.get("confirmation_id"))
        for entry in HUMAN_CONFIRMATIONS
        if entry.get("topic") in ("member_b14_designation", "member_b14_name")
    )


def build_member_identity_assessments(
    observations: Sequence[PageObservation],
    architectural_observations: Sequence[PageObservation] | None = None,
) -> tuple[MemberIdentityAssessment, ...]:
    """Assess the three H3 architectural member references against the printed sheets."""
    b5 = tuple(
        observation for observation in observations
        if observation.field_family == FIELD_FAMILY_MEMBER_SECTION
        and observation.field_name == "beam_b5_section"
    )
    b6 = tuple(
        observation for observation in observations
        if observation.field_family == FIELD_FAMILY_MEMBER_SECTION
        and observation.field_name == "beam_b6_section"
    )
    b14_label = next(
        (observation for observation in observations
         if observation.observation_id == "S101-P4-B14-STRINGER"), None)
    b14_section = next(
        (observation for observation in observations
         if observation.observation_id == "S101-P4-B14-SECTION"), None)
    arch_by_id = {
        observation.observation_id: observation
        for observation in (architectural_observations or ())
    }

    def _citation(observation_id: str, fallback: str) -> str:
        observation = arch_by_id.get(observation_id)
        if observation is None:
            return fallback
        return (
            f"{observation.source.document_name} {observation.source.drawing_number} "
            f"page {observation.source.page_number} rev {observation.source.revision} "
            f"— {observation.source.region_reference}")

    human_b14 = _existing_b14_human_evidence()
    b14_section_value = (
        str(b14_section.observed_value.value) if b14_section is not None else "150UB18")
    b14_label_value = (
        str(b14_label.observed_value.value) if b14_label is not None else "B14(STRINGER)")
    b5_values = tuple(dict.fromkeys(
        str(observation.observed_value.value) for observation in b5))
    b6_values = tuple(dict.fromkeys(
        str(observation.observed_value.value) for observation in b6))

    return (
        MemberIdentityAssessment(
            reference_id="ARCH-250UB31-A3P8",
            architectural_section="250UB31",
            architectural_observation_id="A3-P8-250UB31",
            architectural_citation=_citation(
                "A3-P8-250UB31", "A3 C-07.04 page 8 rev B — detail 4"),
            architectural_context=(
                "Detail 4 notes '250UB31 shown dashed' at the Living 2 floor line."),
            structural_section_candidates=tuple(
                f"B5 = {value}" for value in b5_values),
            structural_role_candidates=(),
            identity_established=False,
            section_match_only=True,
            status=MEMBER_IDENTITY_SECTION_MATCH_ONLY,
            human_evidence_referenced=(),
            fabrication_authority=False,
            reasons=(
                "The architectural detail prints 250UB31 and the structural beam schedule "
                "prints B5 = 250UB31, but the architectural detail states no structural "
                "member mark, extent or grid location. A matching section size does not "
                "establish that B5 is the Living 2 member.",),
        ),
        MemberIdentityAssessment(
            reference_id="ARCH-250PFC-LINTEL-A3P8",
            architectural_section="250PFC",
            architectural_observation_id="A3-P8-250PFC-LINTEL",
            architectural_citation=_citation(
                "A3-P8-250PFC-LINTEL", "A3 C-07.04 page 8 rev B — detail 4"),
            architectural_context=(
                "Detail 4 notes '250PFC lintel to engineer specification'."),
            structural_section_candidates=tuple(
                f"B6 = {value}" for value in b6_values),
            structural_role_candidates=(),
            identity_established=False,
            section_match_only=True,
            status=MEMBER_IDENTITY_SECTION_MATCH_ONLY,
            human_evidence_referenced=(),
            fabrication_authority=False,
            reasons=(
                "The architectural detail defers the lintel design to the engineer and "
                "prints 250PFC; the structural schedule prints B6 = 250PFC. The structural "
                "sheet does not state that B6 is the detail-4 lintel, and the architectural "
                "detail states no member mark. The matching section is coordination "
                "evidence only.",),
        ),
        MemberIdentityAssessment(
            reference_id="ARCH-250PFC-STRINGERS-A3P57",
            architectural_section="250PFC",
            architectural_observation_id="A3-P57-250PFC-STRINGERS",
            architectural_citation=_citation(
                "A3-P57-250PFC-STRINGERS", "A3 C-07.74 page 57 rev B — detail 74"),
            architectural_context=(
                "Detail 74 notes '250PFC stringers each side. Toes out. Galv and painted "
                "finish.'"),
            structural_section_candidates=tuple(
                f"B6 = {value}" for value in b6_values),
            structural_role_candidates=(
                f"{b14_label_value} = {b14_section_value}",),
            identity_established=False,
            section_match_only=False,
            status=MEMBER_IDENTITY_ROLE_AND_SECTION_CONFLICT,
            human_evidence_referenced=human_b14,
            fabrication_authority=False,
            reasons=(
                "The architectural detail prints 250PFC stair stringers. The structural "
                "plan prints a stair line labelled B14(STRINGER), and the structural beam "
                "schedule assigns B14 the section 150UB18. The sections conflict (250PFC vs "
                "150UB18) and the architectural detail is not source-linked to the S101 "
                "B14 line. A matching role ('stringer') also does not establish that they "
                "are the same stair. Both readings are preserved; the identity is "
                "unresolved.",),
        ),
    )


# --------------------------------------------------------------------------------------
# H3 blocker resolution
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class CoordinationBlocker:
    """One H3 cross-discipline comparison after the H4 printed-page verification."""

    comparison_id: str
    architectural_observation_id: str
    field_name: str
    h3_status: str
    h4_outcome: str
    blocked: bool
    fabrication_authority: bool
    remaining_blocker: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "comparison_id": self.comparison_id,
            "architectural_observation_id": self.architectural_observation_id,
            "field_name": self.field_name,
            "h3_status": self.h3_status,
            "h4_outcome": self.h4_outcome,
            "blocked": self.blocked,
            "fabrication_authority": self.fabrication_authority,
            "remaining_blocker": self.remaining_blocker,
        }


def build_coordination_blockers(
    comparisons: Sequence[Any],
) -> tuple[CoordinationBlocker, ...]:
    """Map every H3 comparison to its H4 outcome.

    NOTHING is reported as fully resolved to human-confirmed evidence.  The B6 capture
    conflict is NARROWED because the printed page supports the recorded correction; the
    human-review blocker and every identity/level blocker remain.
    """
    blockers: list[CoordinationBlocker] = []
    for comparison in comparisons:
        observation_id = comparison.architectural_observation_id
        if observation_id in ("A3-P8-250PFC-LINTEL", "A3-P57-250PFC-STRINGERS"):
            outcome = H4_OUTCOME_CAPTURE_CONFLICT_NARROWED
            remaining = (
                "The printed beam schedule reads B6 = 250PFC on S101, S102 and S103, which "
                "supports the recorded 200PFC -> 250PFC correction; the reading is still "
                "AI_AWAITING_REVIEW and member identity is not established.")
            if observation_id == "A3-P57-250PFC-STRINGERS":
                remaining += (
                    " The architectural 250PFC stringer reference also conflicts with the "
                    "structural B14(STRINGER) = 150UB18 reading; the stair identity is "
                    "unresolved.")
        elif comparison.field_family == FIELD_FAMILY_FINISHED_FLOOR_LEVEL:
            outcome = H4_OUTCOME_REMAINS_BLOCKED_NO_NUMERIC_COUNTERPART
            remaining = (
                "No printed numeric structural level equal to this architectural level was "
                "found on S101, S102 or S103; a plan title is not a level.")
        elif observation_id == "A3-P8-250UB31":
            outcome = H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW
            remaining = (
                "The printed B5 = 250UB31 agrees, but the structural reading is "
                "AI_AWAITING_REVIEW and the architectural detail is not member-linked to B5.")
        elif comparison.status == CROSS_STATUS_NO_COUNTERPART:
            outcome = H4_OUTCOME_REMAINS_BLOCKED_NO_COUNTERPART
            remaining = (
                "No printed structural counterpart was found; the item remains an "
                "unresolved coordination blocker.")
        else:
            outcome = H4_OUTCOME_REMAINS_PENDING_HUMAN_REVIEW
            remaining = (
                "The comparison remains blocked; the structural reading is AI and no human "
                "review exists.")
        blockers.append(CoordinationBlocker(
            comparison_id=comparison.comparison_id,
            architectural_observation_id=observation_id,
            field_name=comparison.field_name,
            h3_status=comparison.status,
            h4_outcome=outcome,
            blocked=True,
            fabrication_authority=False,
            remaining_blocker=remaining,
        ))
    return tuple(blockers)


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StructuralEvidenceVerificationReport:
    """The complete H4 report: printed readings, section/level/identity findings, blockers."""

    observations: tuple[PageObservation, ...]
    verifications: tuple[PageObservationVerification, ...]
    sections: Mapping[str, SectionVerification]
    level_verifications: tuple[LevelVerification, ...]
    level_search: LevelSearchSummary
    unmatched_structural_levels: tuple[UnmatchedStructuralLevel, ...]
    member_identities: tuple[MemberIdentityAssessment, ...]
    coordination_blockers: tuple[CoordinationBlocker, ...]
    structural_artifact_project_id: str | None = None
    human_confirmation_obtained: bool = False
    artifacts: Mapping[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": STRUCTURAL_VERIFICATION_SCHEMA,
            "version": STRUCTURAL_VERIFICATION_VERSION,
            "statement": (
                "Real printed structural readings from S101 page 4, S102 page 5 and S103 "
                "page 6 (all revision F), recorded as VISUAL AI_AWAITING_REVIEW "
                "PageObservations. The page and crop pixels are mechanically verified; "
                "the readings are not human-confirmed. All three beam schedules print "
                "B6 = 250PFC, which supports the recorded A006 200PFC -> 250PFC capture "
                "correction without promoting it to human confirmation. The only printed "
                "numeric structural level is S101 'FFL: 22.900'. Matching section sizes do "
                "not establish member identity. No fabrication authority is granted."),
            "source_documents": [{
                "source_id": STRUCTURAL_SOURCE_ID,
                "document_name": STRUCTURAL_DOCUMENT_NAME,
                "document_sha256": STRUCTURAL_DOCUMENT_SHA256,
                "page_count": STRUCTURAL_PAGE_COUNT,
                "role": SOURCE_ROLE_DESIGN_STRUCTURAL,
            }],
            "render": {
                "dpi": (
                    self.observations[0].page_image.render_spec.dpi
                    if self.observations else None),
                "renderer": (
                    self.observations[0].page_image.render_spec.renderer
                    if self.observations else None),
                "renderer_version": (
                    self.observations[0].page_image.render_spec.renderer_version
                    if self.observations else None),
            },
            "sheets": [
                {
                    **sheet.as_dict(),
                    "page_image": next(
                        observation.page_image.as_dict()
                        for observation in self.observations
                        if observation.source.page_number == sheet.page_number),
                    "crop_image": next(
                        observation.crop_image.as_dict()
                        for observation in self.observations
                        if observation.source.page_number == sheet.page_number
                        and observation.field_family == FIELD_FAMILY_SHEET_IDENTITY),
                }
                for sheet in SHEETS
            ],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(
                    self.observations, self.verifications)
            ],
            "section_verifications": {
                mark: verification.as_dict()
                for mark, verification in self.sections.items()
            },
            "level_search": self.level_search.as_dict(),
            "level_verifications": [
                verification.as_dict() for verification in self.level_verifications],
            "unmatched_structural_levels": [
                level.as_dict() for level in self.unmatched_structural_levels],
            "member_identities": [
                assessment.as_dict() for assessment in self.member_identities],
            "coordination_blockers": [
                blocker.as_dict() for blocker in self.coordination_blockers],
            "blockers_remaining": [
                blocker.comparison_id for blocker in self.coordination_blockers
                if blocker.blocked],
            "human_confirmation": {
                "obtained": self.human_confirmation_obtained,
                "note": (
                    "No genuine human confirmation was obtained in M1.56H4. The "
                    "pre-existing M1.36 B14 STRINGER human evidence is referenced with its "
                    "own provenance and is not extended to B6 or any level."),
            },
            "fabrication_authority": False,
            "structural_artifact_project_id": self.structural_artifact_project_id,
            "artifacts": dict(self.artifacts) if self.artifacts else None,
        }


def _structural_artifact_project_id(
    path: str | Path = STRUCTURAL_REGISTER_PATH,
) -> str | None:
    source = Path(path)
    if not source.is_file():
        return None
    payload = json.loads(source.read_text(encoding="utf-8"))
    register = payload.get("register") or {}
    value = register.get("project_id")
    return str(value) if value else None


def build_structural_evidence_verification_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H4_RENDER_DPI,
    structural_capture_path: str | Path = STRUCTURAL_CAPTURE_PATH,
    structural_register_path: str | Path = STRUCTURAL_REGISTER_PATH,
    architectural_observations: Sequence[PageObservation] | None = None,
    architectural_comparisons: Sequence[Any] | None = None,
) -> StructuralEvidenceVerificationReport:
    """Build the real H4 report.  No writes; the caller may serialize it."""
    observations = admit_structural_observations(source_bytes_by_source, dpi=dpi)
    verifications = verify_structural_observations(
        observations, source_bytes_by_source)
    readings = load_structural_readings(structural_capture_path)
    corrections = load_structural_corrections(structural_register_path)
    sections = {
        "B5": build_section_verification(
            "B5", "250UB31", observations,
            readings=readings, corrections=corrections),
        "B6": build_section_verification(
            "B6", "250PFC", observations,
            readings=readings, corrections=corrections),
        "B14": build_section_verification(
            "B14", "150UB18", observations,
            readings=readings, corrections=corrections,
            existing_human_evidence=_existing_b14_human_evidence()),
    }
    level_verifications = build_level_verification(
        observations, architectural_observations)
    unmatched = build_unmatched_structural_levels(observations)
    identities = build_member_identity_assessments(
        observations, architectural_observations)
    blockers = build_coordination_blockers(architectural_comparisons or ())
    return StructuralEvidenceVerificationReport(
        observations=observations,
        verifications=verifications,
        sections=sections,
        level_verifications=level_verifications,
        level_search=build_level_search_summary(),
        unmatched_structural_levels=unmatched,
        member_identities=identities,
        coordination_blockers=blockers,
        structural_artifact_project_id=_structural_artifact_project_id(
            structural_register_path),
    )


def write_structural_evidence_verification_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    output_dir: str | Path,
    *,
    dpi: int = H4_RENDER_DPI,
    structural_capture_path: str | Path = STRUCTURAL_CAPTURE_PATH,
    structural_register_path: str | Path = STRUCTURAL_REGISTER_PATH,
    architectural_observations: Sequence[PageObservation] | None = None,
    architectural_comparisons: Sequence[Any] | None = None,
) -> dict[str, Path]:
    """Write the H4 report JSON and the real review crops into `output_dir`."""
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    observations = admit_structural_observations(source_bytes_by_source, dpi=dpi)
    verifications = verify_structural_observations(
        observations, source_bytes_by_source)
    readings = load_structural_readings(structural_capture_path)
    corrections = load_structural_corrections(structural_register_path)
    sections = {
        "B5": build_section_verification(
            "B5", "250UB31", observations,
            readings=readings, corrections=corrections),
        "B6": build_section_verification(
            "B6", "250PFC", observations,
            readings=readings, corrections=corrections),
        "B14": build_section_verification(
            "B14", "150UB18", observations,
            readings=readings, corrections=corrections,
            existing_human_evidence=_existing_b14_human_evidence()),
    }
    files: dict[str, Path] = {}
    for sheet in SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        for fact in FACTS_BY_SHEET[sheet.label]:
            page_image, crop_image, _, crop_png = \
                page_and_crop_image_evidence_with_bytes(
                    data,
                    sheet.page_number,
                    fact.region,
                    dpi=dpi,
                    reference_prefix=(
                        f"{sheet.source_id}:{sheet.page_number}:{fact.observation_id}"),
                    source_id=sheet.source_id,
                )
            path = directory / f"{fact.observation_id}.png"
            path.write_bytes(crop_png)
            files[fact.observation_id] = path
    report = StructuralEvidenceVerificationReport(
        observations=observations,
        verifications=verifications,
        sections=sections,
        level_verifications=build_level_verification(
            observations, architectural_observations),
        level_search=build_level_search_summary(),
        unmatched_structural_levels=build_unmatched_structural_levels(observations),
        member_identities=build_member_identity_assessments(
            observations, architectural_observations),
        coordination_blockers=build_coordination_blockers(
            architectural_comparisons or ()),
        structural_artifact_project_id=_structural_artifact_project_id(
            structural_register_path),
        artifacts={key: path.name for key, path in files.items()},
    )
    json_path = directory / "structural_evidence_verification_report.json"
    json_path.write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    files["report"] = json_path
    return files
