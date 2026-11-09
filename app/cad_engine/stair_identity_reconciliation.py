"""M1.56H5 — SARSFIELD STAIR IDENTITY AND GEOMETRY RECONCILIATION.

THE QUESTION
============
M1.56H3 and H4 left one real coordination uncertainty:

  * architectural C-07.74 detail 74 (A3 page 57 rev B) specifies 250PFC stair stringers;
  * structural S101 (page 4 rev F) labels B14 (STRINGER) and the beam schedule assigns it
    150UB18.

Do those references describe the SAME physical stair?  This module answers that from the
PRINTED drawings, not by matching the word STRINGER or the section size.

WHAT THE PRINTED DRAWINGS SAY
=============================
C-07.74 detail 74 is an OPEN RISER STAIR — "(secondary private stairway)": 15 equal risers
@ 181 mm, 14 equal treads @ 305 mm, going 280 mm, 25 mm nosing, stair width 1,000 mm,
250PFC stringers each side, 60x6 flat-bar handrail 1,000 mm above pitch with max 100 mm
between uprights, 100 max open-riser gap, H5 posts and weatherboards (external).  The
section is referenced to gridline K.

Architectural A1 C-02.03 (page 8 rev C) labels ST2 — EXTERIOR STAIR at gridline K, between
numeric gridlines 1 and 2, east of gridline K.  A1 C-02.01 (page 6 rev C) labels ST1 —
TIMBER STAIR between numeric gridlines 5 and 6.  The structural S101 plan labels
B14 (STRINGER) between numeric gridlines 5 and 6.  The structural low-level plan S100
(page 3 rev F) shows an UNLABELLED stair footprint at gridline K / grid 1-2; it prints no
member mark or section for that exterior stair.

THEREFORE
=========
C-07.74 detail 74 and B14 (STRINGER) are DIFFERENT PHYSICAL STAIRS by location and type:
detail 74 is the exterior ST2 stair at grid K / grid 1-2; B14 is at gridlines 5-6 in the
internal ST1 stair zone.  The 250PFC / 150UB18 difference is NOT a same-member design
discrepancy.  Both printed values are preserved.  The exterior ST2 stringers have no
structural member mark/section located; that remains an unresolved structural design
coordination item.  B14's exact internal stair assignment (main or secondary private stair)
has no printed cross-reference and remains unresolved.

A matching STRINGER word and a matching section size are explicitly NOT identity.

EVIDENCE AND AUTHORITY
======================
Architectural facts are exact text-layer `PageObservation`s (mechanically verified, review
status NOT_REQUIRED).  Structural facts are scanned VISUAL observations (AI vision reading,
review status AI_AWAITING_REVIEW).  The identity conclusion is a DERIVED assessment over
those observations; it is not a human confirmation and never grants fabrication authority.
The pre-existing M1.36 B14 human confirmation (HC-08/HC-09) is referenced only for what it
says (B14 = 150UB18, B14 STRINGER) and is not extended to the exterior stair.

NO PRODUCTION ACCESS
====================
No database, Supabase, migration, deployment, CAD, drawing or fabrication output.  The
registered PDFs are read locally; existing evidence is read-only.
"""
from __future__ import annotations

import dataclasses
import json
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
from app.cad_engine.component_evidence import (
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    DISCIPLINE_ARCHITECTURAL,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
    FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
    FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
    FIELD_FAMILY_CLEARANCE,
    FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
    FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
    FIELD_FAMILY_MEMBER_IDENTITY,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_SHEET_IDENTITY,
    FIELD_FAMILY_STRUCTURAL_CONNECTION,
    FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
    INTENDED_USE_ARCHITECTURAL_COORDINATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    OBSERVATION_KIND_TEXT,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_NOT_REQUIRED,
    VALUE_INTEGER,
    VALUE_LENGTH_MM,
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
from app.cad_engine.structural_evidence_verification import (
    FACTS_BY_SHEET as H4_FACTS_BY_SHEET,
    H4_EXTRACTION_VERSION,
    H4_RENDER_DPI,
    SHEETS as H4_SHEETS,
    STRUCTURAL_DOCUMENT_NAME,
    STRUCTURAL_DOCUMENT_SHA256,
    STRUCTURAL_PAGE_COUNT,
    STRUCTURAL_SOURCE_ID,
    StructuralFact,
    StructuralSheet,
    verify_structural_observations,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

__all__ = [
    "STAIR_RECONCILIATION_SCHEMA",
    "STAIR_RECONCILIATION_VERSION",
    "H5_RENDER_DPI",
    "H5_EXTRACTION_VERSION",
    "A1_SOURCE_ID",
    "A3_SOURCE_ID",
    "STRUCTURAL_SOURCE_ID",
    "TEXT_SHEETS",
    "TEXT_FACTS_BY_SHEET",
    "H5_STRUCTURAL_SHEETS",
    "H5_STRUCTURAL_FACTS",
    "OUTCOME_A_SAME_STAIR_GENUINE_DESIGN_DISCREPANCY",
    "OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS",
    "OUTCOME_C_IDENTITY_UNRESOLVED",
    "IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE",
    "IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT",
    "IDENTITY_UNRESOLVED",
    "IDENTITY_SECTION_MATCH_ONLY",
    "TextSheet",
    "TextFact",
    "StairLocation",
    "StairIdentityAssessment",
    "SectionReconciliation",
    "StairGeometry",
    "GeometryComparison",
    "StructuralStairSearch",
    "StairIdentityReconciliationReport",
    "build_stair_observations",
    "admit_stair_observations",
    "verify_stair_observations",
    "assess_detail74_vs_b14",
    "assess_b14_vs_st1",
    "assess_section_size_only",
    "build_section_reconciliation",
    "build_geometry_comparisons",
    "build_structural_stair_search",
    "build_stair_identity_reconciliation_report",
    "write_stair_identity_reconciliation_report",
]

STAIR_RECONCILIATION_SCHEMA = "steelspec-stair-identity-reconciliation-1"
STAIR_RECONCILIATION_VERSION = "1.0.0"

H5_RENDER_DPI = 150
H5_EXTRACTION_VERSION = (
    "M1.56H5 text-layer / AI vision reading (Claude), 2026-11-03; "
    "registered architectural and structural PDFs rendered deterministically at 150 dpi")

A1_SOURCE_ID = A1_ARCHITECTURAL_SOURCE_ID
A3_SOURCE_ID = A3_ARCHITECTURAL_SOURCE_ID
_A1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_SOURCE_ID)
_A3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_SOURCE_ID)
_STRUCTURAL = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_SOURCE_ID)
assert _A1 is not None and _A3 is not None and _STRUCTURAL is not None
A1_DOCUMENT_NAME = _A1.file_name
A1_DOCUMENT_SHA256 = _A1.content_sha256
A1_PAGE_COUNT = _A1.page_count
A3_DOCUMENT_NAME = _A3.file_name
A3_DOCUMENT_SHA256 = _A3.content_sha256
A3_PAGE_COUNT = _A3.page_count

_TITLE_BLOCK_REGION = (0.855, 0.675, 0.999, 0.982)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*")

#: Identity / section outcomes.
OUTCOME_A_SAME_STAIR_GENUINE_DESIGN_DISCREPANCY = \
    "SAME_PHYSICAL_STAIR_GENUINE_DESIGN_DISCREPANCY"
OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS = "DIFFERENT_PHYSICAL_STAIRS"
OUTCOME_C_IDENTITY_UNRESOLVED = "IDENTITY_UNRESOLVED"

IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE = \
    "DIFFERENT_PHYSICAL_STAIRS_BY_LOCATION_AND_TYPE"
IDENTITY_DIFFERENT_BY_LOCATION = "DIFFERENT_PHYSICAL_STAIRS_BY_LOCATION"
IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT = \
    "LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT"
IDENTITY_UNRESOLVED = "IDENTITY_UNRESOLVED"
IDENTITY_SECTION_MATCH_ONLY = "SECTION_MATCH_ONLY_IDENTITY_UNESTABLISHED"
IDENTITY_SAME_STAIR_CONFIRMED = "SAME_PHYSICAL_STAIR_CONFIRMED_BY_CROSS_REFERENCE"


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _tokens(value: str) -> set[str]:
    return {match.group(0).casefold() for match in _TOKEN.finditer(value)}


def _center_y(region: Sequence[float]) -> float:
    return (float(region[1]) + float(region[3])) / 2.0


def _center_x(region: Sequence[float]) -> float:
    return (float(region[0]) + float(region[2])) / 2.0


def _between_y(value: Sequence[float], a: Sequence[float], b: Sequence[float]) -> bool:
    low, high = sorted((_center_y(a), _center_y(b)))
    return low <= _center_y(value) <= high


def _right_of(value: Sequence[float], reference: Sequence[float]) -> bool:
    return _center_x(value) > _center_x(reference)


# --------------------------------------------------------------------------------------
# Architectural text sheets and facts
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class TextSheet:
    """One real architectural sheet whose facts are exact text-layer evidence."""

    label: str
    source_id: str
    document_name: str
    document_sha256: str
    page_count: int
    drawing_number: str
    revision: str
    page_number: int
    drawing_title: str
    revision_text: str

    def __post_init__(self) -> None:
        for name in ("label", "source_id", "document_name", "drawing_number", "revision",
                     "drawing_title", "revision_text"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if not (isinstance(self.page_number, int) and not isinstance(self.page_number, bool)
                and 1 <= self.page_number <= self.page_count):
            raise ValueError("page_number must be a page of the document.")
        if self.revision.casefold() not in _tokens(self.revision_text):
            raise ValueError(
                f"{self.label}: the revision is not established by the recorded revision "
                "text; the revision would be an address, not evidence.")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


TEXT_SHEETS: tuple[TextSheet, ...] = (
    TextSheet(
        label="a3_p53_c_07_70",
        source_id=A3_SOURCE_ID,
        document_name=A3_DOCUMENT_NAME,
        document_sha256=A3_DOCUMENT_SHA256,
        page_count=A3_PAGE_COUNT,
        drawing_number="C-07.70",
        revision="B",
        page_number=53,
        drawing_title="stair plan detail 70",
        revision_text="B construction16/03/18",
    ),
    TextSheet(
        label="a3_p56_c_07_73",
        source_id=A3_SOURCE_ID,
        document_name=A3_DOCUMENT_NAME,
        document_sha256=A3_DOCUMENT_SHA256,
        page_count=A3_PAGE_COUNT,
        drawing_number="C-07.73",
        revision="B",
        page_number=56,
        drawing_title="stair section detail 73",
        revision_text="B construction16/03/18",
    ),
    TextSheet(
        label="a3_p57_c_07_74",
        source_id=A3_SOURCE_ID,
        document_name=A3_DOCUMENT_NAME,
        document_sha256=A3_DOCUMENT_SHA256,
        page_count=A3_PAGE_COUNT,
        drawing_number="C-07.74",
        revision="B",
        page_number=57,
        drawing_title="stair section detail 74",
        revision_text="B construction16/03/18",
    ),
    TextSheet(
        label="a1_p6_ac_02_01",
        source_id=A1_SOURCE_ID,
        document_name=A1_DOCUMENT_NAME,
        document_sha256=A1_DOCUMENT_SHA256,
        page_count=A1_PAGE_COUNT,
        drawing_number="AC-02.01",
        revision="C",
        page_number=6,
        drawing_title="main level plan - proposed",
        revision_text="C construction16/03/18",
    ),
    TextSheet(
        label="a1_p8_ac_02_03",
        source_id=A1_SOURCE_ID,
        document_name=A1_DOCUMENT_NAME,
        document_sha256=A1_DOCUMENT_SHA256,
        page_count=A1_PAGE_COUNT,
        drawing_number="AC-02.03",
        revision="C",
        page_number=8,
        drawing_title="lower level plan - proposed",
        revision_text="C construction16/03/18",
    ),
)


@dataclasses.dataclass(frozen=True)
class TextFact:
    """One exact printed architectural fact with its region and reading."""

    observation_id: str
    sheet_label: str
    field_name: str
    field_family: str
    intended_use: str
    value_type: str
    value: Any
    unit: str | None
    region: tuple[float, float, float, float]
    region_reference: str
    detail_reference: str
    text_observation: str
    interpretation: str
    scope_limitation: str | None = None
    evidence_classification: str = CLASS_EXPLICITLY_SUPPORTED

    def __post_init__(self) -> None:
        for name in ("observation_id", "sheet_label", "field_name", "field_family",
                     "intended_use", "value_type", "region_reference", "detail_reference",
                     "text_observation", "interpretation"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if not isinstance(self.region, tuple) or len(self.region) != 4:
            raise ValueError("region must be (x0, y0, x1, y1).")
        x0, y0, x1, y1 = self.region
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError("region must lie inside the unit square.")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


TEXT_FACTS_BY_SHEET: dict[str, tuple[TextFact, ...]] = {
    "a3_p57_c_07_74": (
        TextFact(
            "A3-P57-STAIR-TYPE", "a3_p57_c_07_74", "stair_type",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "Open Riser Stair - (secondary private stairway)", None,
            (0.385, 0.668, 0.480, 0.690),
            "C-07.74 detail 74 — stair type note",
            "stair section detail 74",
            "Open Riser Stair - (secondary private stairway)",
            "The detail identifies an open-riser stair as a secondary private stairway."),
        TextFact(
            "A3-P57-RISERS", "a3_p57_c_07_74", "riser_height",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 181, "mm",
            (0.385, 0.695, 0.480, 0.713),
            "C-07.74 detail 74 — riser note",
            "stair section detail 74",
            "Risers : 15 equal @ 181mm",
            "The stair has 15 equal risers at 181 mm."),
        TextFact(
            "A3-P57-TREADS", "a3_p57_c_07_74", "tread_depth",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 305, "mm",
            (0.385, 0.710, 0.480, 0.727),
            "C-07.74 detail 74 — tread note",
            "stair section detail 74",
            "Treads : 14 equal @ 305mm",
            "The stair has 14 equal treads at 305 mm."),
        TextFact(
            "A3-P57-GOING", "a3_p57_c_07_74", "going",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 280, "mm",
            (0.385, 0.723, 0.480, 0.741),
            "C-07.74 detail 74 — going note",
            "stair section detail 74",
            "Going : 280mm",
            "The printed going is 280 mm."),
        TextFact(
            "A3-P57-BOTTOM-TREAD-DIMENSION", "a3_p57_c_07_74",
            "bottom_tread_dimension", FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING, "280 25", None,
            (0.122, 0.735, 0.170, 0.765),
            "C-07.74 detail 74 — bottom tread dimension chain",
            "stair section detail 74",
            "280 25",
            "The bottom tread dimension prints 280 and 25. The 25 mm is the nosing "
            "projection beyond the 280 mm going; together they give the 305 mm tread. "
            "The dimension chain is recorded as printed; no 305 dimension is printed there.",
            "The 280 and 25 values are a dimension chain, not two independent printed "
            "member dimensions.",
            CLASS_SUPPORTED_WITH_SCOPE_LIMITATION),
        TextFact(
            "A3-P57-OPEN-RISER-GAP", "a3_p57_c_07_74",
            "open_riser_gap_max", FIELD_FAMILY_CLEARANCE,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 100, "mm",
            (0.135, 0.808, 0.168, 0.892),
            "C-07.74 detail 74 — open-riser gap dimension at the bottom tread",
            "stair section detail 74",
            "100 max gap",
            "The 100 max gap dimension at the bottom tread is the maximum open-riser gap; "
            "it is not the handrail upright spacing, the going or the tread spacing.",
            "The 100 mm is an open-riser gap limit. It is a different geometric property "
            "from the handrail upright spacing and from the 280 mm going."),
        TextFact(
            "A3-P57-HANDRAIL", "a3_p57_c_07_74", "handrail",
            FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "60mm x 6mm black powder coated stainless steel flat bar handrail - "
            "1000mm above stair pitch", None,
            (0.648, 0.095, 0.805, 0.270),
            "C-07.74 detail 74 — handrail note",
            "stair section detail 74",
            "60mm x 6mm black powder coated stainless steel flat bar handrail",
            "The handrail is a 60x6 flat bar, 1,000 mm above stair pitch, with a 60x10 "
            "flat bar cap piece."),
        TextFact(
            "A3-P57-HANDRAIL-SPACING", "a3_p57_c_07_74",
            "handrail_upright_max_spacing", FIELD_FAMILY_CLEARANCE,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 100, "mm",
            (0.700, 0.158, 0.785, 0.202),
            "C-07.74 detail 74 — handrail upright spacing note",
            "stair section detail 74",
            "Max spacing 100mm between uprights",
            "The 100 mm value is the maximum spacing between handrail uprights.",
            "This is handrail upright spacing. It is distinct from the 100 max open-riser "
            "gap and from the 280 mm going."),
        TextFact(
            "A3-P57-STRINGERS", "a3_p57_c_07_74", "stair_stringer_section",
            FIELD_FAMILY_MEMBER_SECTION,
            INTENDED_USE_CROSS_DISCIPLINE_COORDINATION, VALUE_STRING, "250PFC", None,
            (0.665, 0.288, 0.755, 0.350),
            "C-07.74 detail 74 — stringer note",
            "stair section detail 74",
            "250PFC stringers each side. Toes out. Galv and painted finish",
            "The architectural detail specifies 250PFC stringers each side for this "
            "exterior stair; it prints no structural member mark.",
            "The architectural section is not a structural member mark or a structural "
            "design confirmation; no structural member mark for this stair was located."),
        TextFact(
            "A3-P57-WIDTH", "a3_p57_c_07_74", "stair_width",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 1000, "mm",
            (0.618, 0.295, 0.640, 0.335),
            "C-07.74 detail 74 — 1,000 stair width dimension",
            "stair section detail 74",
            "1,000",
            "The 1,000 mm dimension at the top landing is the stair width between the "
            "stringers/handrails.",
            "The drawing does not print a separate width schedule; the dimension is read "
            "at the top landing.",
            CLASS_SUPPORTED_WITH_SCOPE_LIMITATION),
        TextFact(
            "A3-P57-GRID-K", "a3_p57_c_07_74", "stair_grid_reference",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING, "K", None,
            (0.554, 0.108, 0.584, 0.147),
            "C-07.74 detail 74 — gridline K bubble",
            "stair section detail 74",
            "K",
            "The grid bubble at the top of the stair section prints K; the stair section is "
            "referenced to gridline K."),
        TextFact(
            "A3-P57-EXTERNAL-CONSTRUCTION", "a3_p57_c_07_74",
            "external_construction", FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "H5 posts concreted into ground; H3.2 framing; H3.1 pine bevel back "
            "weatherboards", None,
            (0.665, 0.495, 0.795, 0.620),
            "C-07.74 detail 74 — external construction notes",
            "stair section detail 74",
            "H5 posts concreted into ground",
            "The stair is externally constructed with H5 posts, H3.2 framing and "
            "weatherboards; it is not an internal stair."),
    ),
    "a3_p53_c_07_70": (
        TextFact(
            "A3-P53-STAIR-TYPE", "a3_p53_c_07_70", "internal_stair_type",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "Closed Riser Stair - Secondary Private", None,
            (0.328, 0.255, 0.375, 0.345),
            "C-07.70 stair plan detail 70 — stair type note",
            "stair plan detail 70",
            "Closed Riser Stair",
            "The internal secondary stair is a closed-riser stair."),
        TextFact(
            "A3-P53-RISERS", "a3_p53_c_07_70", "internal_riser_height",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 188, "mm",
            (0.328, 0.285, 0.375, 0.305),
            "C-07.70 detail 70 — riser note",
            "stair plan detail 70",
            "Risers : 16 equal @ 188mm",
            "The internal secondary stair has 16 equal risers at 188 mm."),
        TextFact(
            "A3-P53-TREADS", "a3_p53_c_07_70", "internal_tread_depth",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 275, "mm",
            (0.328, 0.300, 0.375, 0.318),
            "C-07.70 detail 70 — tread note",
            "stair plan detail 70",
            "Treads : 14 equal @ 275mm",
            "The internal secondary stair has 14 equal treads at 275 mm."),
        TextFact(
            "A3-P53-GOING", "a3_p53_c_07_70", "internal_going",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 250, "mm",
            (0.328, 0.315, 0.375, 0.335),
            "C-07.70 detail 70 — going note",
            "stair plan detail 70",
            "Going : 250mm",
            "The internal secondary stair going is 250 mm."),
        TextFact(
            "A3-P53-GRID-D", "a3_p53_c_07_70", "internal_stair_grid",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING, "D", None,
            (0.648, 0.592, 0.725, 0.618),
            "C-07.70 detail 70 — wall at Gridline D note",
            "stair plan detail 70",
            "wall at Gridline D",
            "The internal secondary stair is at the wall at gridline D."),
    ),
    "a3_p56_c_07_73": (
        TextFact(
            "A3-P56-STAIR-TYPE", "a3_p56_c_07_73", "internal_main_stair_type",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "Closed Riser Stair - Main Private", None,
            (0.295, 0.618, 0.370, 0.690),
            "C-07.73 stair section detail 73 — stair type note",
            "stair section detail 73",
            "Closed Riser Stair",
            "The internal main stair is a closed-riser stair."),
        TextFact(
            "A3-P56-RISERS", "a3_p56_c_07_73", "internal_main_riser_height",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 180, "mm",
            (0.295, 0.645, 0.370, 0.665),
            "C-07.73 detail 73 — riser note",
            "stair section detail 73",
            "Risers : 13 equal @ 180mm",
            "The internal main stair has 13 equal risers at 180 mm."),
        TextFact(
            "A3-P56-TREADS", "a3_p56_c_07_73", "internal_main_tread_depth",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 280, "mm",
            (0.295, 0.660, 0.370, 0.678),
            "C-07.73 detail 73 — tread note",
            "stair section detail 73",
            "Treads : 12 equal @ 280mm",
            "The internal main stair has 12 equal treads at 280 mm."),
        TextFact(
            "A3-P56-GOING", "a3_p56_c_07_73", "internal_main_going",
            FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LENGTH_MM, 255, "mm",
            (0.295, 0.673, 0.370, 0.692),
            "C-07.73 detail 73 — going note",
            "stair section detail 73",
            "Going : 255mm",
            "The internal main stair going is 255 mm."),
        TextFact(
            "A3-P56-LEVEL-22.900", "a3_p56_c_07_73", "internal_main_top_level",
            FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LEVEL_M, 22.900, "m",
            (0.178, 0.294, 0.220, 0.320),
            "C-07.73 detail 73 — +22,900 FFL at the top of the main stair",
            "stair section detail 73",
            "+22,900",
            "The main private stair arrives at the +22,900 finished floor level."),
        TextFact(
            "A3-P56-LEVEL-20.560", "a3_p56_c_07_73", "internal_main_entry_level",
            FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_LEVEL_M, 20.560, "m",
            (0.656, 0.688, 0.698, 0.714),
            "C-07.73 detail 73 — +20,560 entry level at the bottom of the main stair",
            "stair section detail 73",
            "+20,560",
            "The main private stair starts at the +20,560 entry level."),
    ),
    "a1_p8_ac_02_03": (
        TextFact(
            "A1-P8-ST2", "a1_p8_ac_02_03", "exterior_stair_label",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "ST2 - EXTERIOR STAIR", None,
            (0.715, 0.255, 0.875, 0.288),
            "AC-02.03 lower level plan — ST2 exterior stair label",
            "lower level plan",
            "ST2 - EXTERIOR STAIR",
            "The lower level plan labels the exterior stair ST2; the label is adjacent to "
            "the stair footprint at gridline K between numeric gridlines 1 and 2."),
        TextFact(
            "A1-P8-GRID-K", "a1_p8_ac_02_03", "grid_letter_k",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING, "K", None,
            (0.642, 0.138, 0.662, 0.160),
            "AC-02.03 lower level plan — gridline K bubble",
            "lower level plan",
            "K",
            "Gridline K is at the east edge of the plan; the ST2 stair is east of it."),
        TextFact(
            "A1-P8-GRID-1", "a1_p8_ac_02_03", "grid_number_1",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_INTEGER, 1, None,
            (0.660, 0.192, 0.676, 0.212),
            "AC-02.03 lower level plan — numeric gridline 1",
            "lower level plan",
            "1",
            "Numeric gridline 1 on the lower level plan."),
        TextFact(
            "A1-P8-GRID-2", "a1_p8_ac_02_03", "grid_number_2",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_INTEGER, 2, None,
            (0.660, 0.278, 0.676, 0.298),
            "AC-02.03 lower level plan — numeric gridline 2",
            "lower level plan",
            "2",
            "Numeric gridline 2; the ST2 label lies between gridlines 1 and 2."),
    ),
    "a1_p6_ac_02_01": (
        TextFact(
            "A1-P6-ST1-EAST", "a1_p6_ac_02_01", "internal_stair_label_east",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "ST1 - TIMBER STAIR", None,
            (0.718, 0.566, 0.812, 0.594),
            "AC-02.01 main level plan — east ST1 timber stair label",
            "main level plan",
            "ST1 - TIMBER STAIR",
            "The main level plan labels an internal timber stair ST1 near gridline H/J, "
            "between numeric gridlines 5 and 6."),
        TextFact(
            "A1-P6-ST1-WEST", "a1_p6_ac_02_01", "internal_stair_label_west",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_STRING,
            "ST1 - TIMBER STAIR", None,
            (0.455, 0.565, 0.545, 0.590),
            "AC-02.01 main level plan — west ST1 timber stair label",
            "main level plan",
            "ST1 - TIMBER STAIR",
            "A second ST1 label appears near gridline D, also between numeric gridlines 5 "
            "and 6; the internal stair at gridline D is the secondary private stair "
            "(detail 70)."),
        TextFact(
            "A1-P6-GRID-5", "a1_p6_ac_02_01", "grid_number_5",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_INTEGER, 5, None,
            (0.965, 0.534, 0.982, 0.552),
            "AC-02.01 main level plan — numeric gridline 5",
            "main level plan",
            "5",
            "Numeric gridline 5 on the main level plan."),
        TextFact(
            "A1-P6-GRID-6", "a1_p6_ac_02_01", "grid_number_6",
            FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
            INTENDED_USE_ARCHITECTURAL_COORDINATION, VALUE_INTEGER, 6, None,
            (0.965, 0.612, 0.982, 0.630),
            "AC-02.01 main level plan — numeric gridline 6",
            "main level plan",
            "6",
            "Numeric gridline 6; the ST1 labels lie between gridlines 5 and 6."),
    ),
}


# --------------------------------------------------------------------------------------
# Structural sheets and facts required for the identity check
# --------------------------------------------------------------------------------------
S100_SHEET = StructuralSheet(
    label="s100_p3_low_level",
    source_id=STRUCTURAL_SOURCE_ID,
    document_name=STRUCTURAL_DOCUMENT_NAME,
    document_sha256=STRUCTURAL_DOCUMENT_SHA256,
    page_count=STRUCTURAL_PAGE_COUNT,
    drawing_number="S100",
    revision="F",
    page_number=3,
    drawing_title="LOW LEVEL FLOOR & FOUNDATION PLAN",
    title_block_region=_TITLE_BLOCK_REGION,
    title_block_visual=(
        "Title block prints JOB No. 38958, DWG No. S100 and REVISION F; the drawing "
        "title reads LOW LEVEL FLOOR & FOUNDATION PLAN."),
    title_block_reference="S100 title block — drawing number, revision and title",
)

S401_SHEET = StructuralSheet(
    label="s401_p12_steel_details",
    source_id=STRUCTURAL_SOURCE_ID,
    document_name=STRUCTURAL_DOCUMENT_NAME,
    document_sha256=STRUCTURAL_DOCUMENT_SHA256,
    page_count=STRUCTURAL_PAGE_COUNT,
    drawing_number="S401",
    revision="E",
    page_number=12,
    drawing_title="STEEL DETAILS SHEET",
    title_block_region=_TITLE_BLOCK_REGION,
    title_block_visual=(
        "Title block prints JOB No. 38958, DWG No. S401 and REVISION E; the drawing "
        "title reads STEEL DETAILS SHEET."),
    title_block_reference="S401 title block — drawing number, revision and title",
)

H5_STRUCTURAL_SHEETS: tuple[StructuralSheet, ...] = (S100_SHEET, S401_SHEET)
_ALL_STRUCTURAL_SHEETS: tuple[StructuralSheet, ...] = H4_SHEETS + H5_STRUCTURAL_SHEETS

H5_STRUCTURAL_FACTS: tuple[StructuralFact, ...] = (
    StructuralFact(
        observation_id="S100-P3-ST2-FOOTPRINT",
        sheet_label=S100_SHEET.label,
        field_name="exterior_stair_footprint",
        field_family=FIELD_FAMILY_MEMBER_IDENTITY,
        value_type=VALUE_STRING,
        value="UNLABELLED STAIR FOOTPRINT (GRID K / GRID 1-2)",
        unit=None,
        region=(0.655, 0.190, 0.800, 0.265),
        region_reference="S100 low level plan — stair footprint east of gridline K",
        detail_reference="low level plan — gridline K / numeric grid 1-2",
        visual_observation=(
            "The S100 low level floor plan shows a stair footprint east of gridline K "
            "between numeric gridlines 1 and 2. No member mark or section is printed on "
            "the footprint."),
        interpretation=(
            "The structural low level plan acknowledges a stair at the location of the "
            "architectural ST2 exterior stair, but prints no member mark or section for "
            "it."),
        mark=None,
    ),
    StructuralFact(
        observation_id="S100-P3-SHEET-IDENTITY",
        sheet_label=S100_SHEET.label,
        field_name="sheet_identity",
        field_family=FIELD_FAMILY_SHEET_IDENTITY,
        value_type=VALUE_STRING,
        value="S100 rev F — LOW LEVEL FLOOR & FOUNDATION PLAN",
        unit=None,
        region=S100_SHEET.title_block_region,
        region_reference=S100_SHEET.title_block_reference,
        detail_reference="TITLE BLOCK",
        visual_observation=S100_SHEET.title_block_visual,
        interpretation=(
            "The printed title block identifies the sheet; the drawing number and "
            "revision are read visually because the scanned sheet has no text layer."),
    ),
    StructuralFact(
        observation_id="S101-P4-GRID-5",
        sheet_label=H4_SHEETS[0].label,
        field_name="grid_number_5",
        field_family=FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
        value_type=VALUE_INTEGER,
        value=5,
        unit=None,
        region=(0.135, 0.350, 0.170, 0.373),
        region_reference="S101 main level plan — left margin gridline 5",
        detail_reference="left margin gridline bubble",
        visual_observation="The left-hand gridline bubble prints the number 5 on S101.",
        interpretation="Numeric gridline 5 on the S101 main level plan.",
    ),
    StructuralFact(
        observation_id="S101-P4-GRID-6",
        sheet_label=H4_SHEETS[0].label,
        field_name="grid_number_6",
        field_family=FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
        value_type=VALUE_INTEGER,
        value=6,
        unit=None,
        region=(0.135, 0.376, 0.170, 0.399),
        region_reference="S101 main level plan — left margin gridline 6",
        detail_reference="left margin gridline bubble",
        visual_observation="The left-hand gridline bubble prints the number 6 on S101.",
        interpretation="Numeric gridline 6 on the S101 main level plan.",
    ),
    StructuralFact(
        observation_id="S101-P4-B14-STAIR-LOCATION",
        sheet_label=H4_SHEETS[0].label,
        field_name="b14_stringer_stair_location",
        field_family=FIELD_FAMILY_MEMBER_IDENTITY,
        value_type=VALUE_STRING,
        value="BETWEEN NUMERIC GRIDLINES 5 AND 6",
        unit=None,
        region=(0.540, 0.360, 0.640, 0.430),
        region_reference="S101 main level plan — B14(STRINGER) stair line",
        detail_reference="plan callout 41/S402 — stair line",
        visual_observation=(
            "The S101 plan prints the line label B14(STRINGER) on a stair line between "
            "numeric gridlines 5 and 6; the label is printed at gridline 5 and the stair "
            "treads continue toward gridline 6."),
        interpretation=(
            "B14(STRINGER) is in the internal stair zone between numeric gridlines 5 "
            "and 6; the structural label is not at gridline K / grid 1-2."),
        mark="B14",
    ),
    StructuralFact(
        observation_id="S401-P12-STAIR-BALUSTRADE",
        sheet_label=S401_SHEET.label,
        field_name="stair_balustrade_detail",
        field_family=FIELD_FAMILY_STRUCTURAL_CONNECTION,
        value_type=VALUE_STRING,
        value=(
            "STAIR BALUSTRADE DETAIL 31 — 60x6 flat bar at 100 CRS, 60x10 cap, "
            "90x10 plate, M12 bolts, 6KN strap at 600 CRS"),
        unit=None,
        region=(0.365, 0.440, 0.530, 0.700),
        region_reference="S401 detail 31 — STAIR BALUSTRADE (keyed S102)",
        detail_reference="DETAIL 31 STAIR BALUSTRADE",
        visual_observation=(
            "DETAIL 31 STAIR BALUSTRADE (S102) prints a 60x10 cap, 60x6 flat bar at "
            "100 CRS, a 90x10 plate with M12 bolts and a 6KN strap at 600 CRS. It prints "
            "no stringer section or member mark."),
        interpretation=(
            "The structural stair balustrade detail specifies handrail/balustrade "
            "members at 100 CRS, but it does not identify the external stair stringers "
            "or B14."),
    ),
    StructuralFact(
        observation_id="S401-P12-SHEET-IDENTITY",
        sheet_label=S401_SHEET.label,
        field_name="sheet_identity",
        field_family=FIELD_FAMILY_SHEET_IDENTITY,
        value_type=VALUE_STRING,
        value="S401 rev E — STEEL DETAILS SHEET",
        unit=None,
        region=S401_SHEET.title_block_region,
        region_reference=S401_SHEET.title_block_reference,
        detail_reference="TITLE BLOCK",
        visual_observation=S401_SHEET.title_block_visual,
        interpretation=(
            "The printed title block identifies the sheet; the drawing number and "
            "revision are read visually because the scanned sheet has no text layer."),
    ),
)


def _b14_structural_facts() -> tuple[StructuralFact, ...]:
    facts = H4_FACTS_BY_SHEET[H4_SHEETS[0].label]
    return tuple(
        fact for fact in facts
        if fact.observation_id in ("S101-P4-B14-SECTION", "S101-P4-B14-STRINGER")
    )


def _sheet(label: str) -> TextSheet:
    for sheet in TEXT_SHEETS:
        if sheet.label == label:
            return sheet
    raise ValueError(f"unknown architectural text sheet {label!r}.")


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


def _build_text_observation(
    sheet: TextSheet, fact: TextFact, data: bytes | bytearray, *,
    dpi: int,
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
        observed_value=TypedObservationValue(fact.value_type, fact.value, fact.unit),
        observation_kind=OBSERVATION_KIND_TEXT,
        extraction_method=EXTRACTION_TEXT_LAYER,
        extraction_version=f"H5 text-layer; {H5_EXTRACTION_VERSION}",
        source=ObservationSource(
            document_name=sheet.document_name,
            page_count=sheet.page_count,
            role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
            field_source=field_source,
            view_reference=f"{sheet.drawing_number} rev {sheet.revision} — "
                            f"{sheet.drawing_title}",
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
    sheet: StructuralSheet, fact: StructuralFact, data: bytes | bytearray, *,
    dpi: int,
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
        observed_value=TypedObservationValue(fact.value_type, fact.value, fact.unit),
        observation_kind=OBSERVATION_KIND_VISUAL,
        extraction_method=EXTRACTION_VISION_MODEL,
        extraction_version=f"H5 vision; {H5_EXTRACTION_VERSION}",
        source=ObservationSource(
            document_name=sheet.document_name,
            page_count=sheet.page_count,
            role=SOURCE_ROLE_DESIGN_STRUCTURAL,
            field_source=field_source,
            view_reference=f"{sheet.drawing_number} rev {sheet.revision} — "
                            f"{sheet.drawing_title}",
            region_reference=fact.region_reference,
        ),
        page_image=page_image,
        crop_image=crop_image,
        evidence_classification=CLASS_EXPLICITLY_SUPPORTED,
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
            "A drawing title, a matching STRINGER word or a matching section size is not "
            "member identity.",
        ),
    )


def build_stair_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H5_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Record the architectural text facts and the structural visual facts."""
    observations: list[PageObservation] = []
    for sheet in TEXT_SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        for fact in TEXT_FACTS_BY_SHEET[sheet.label]:
            observations.append(_build_text_observation(sheet, fact, data, dpi=dpi))
    structural_data = _source_bytes(source_bytes_by_source, STRUCTURAL_SOURCE_ID)
    for sheet, fact in (
        (H4_SHEETS[0], fact) for fact in _b14_structural_facts()
    ):
        observations.append(
            _build_structural_observation(sheet, fact, structural_data, dpi=dpi))
    for fact in H5_STRUCTURAL_FACTS:
        sheet = next(
            sheet for sheet in _ALL_STRUCTURAL_SHEETS
            if sheet.label == fact.sheet_label)
        observations.append(
            _build_structural_observation(sheet, fact, structural_data, dpi=dpi))
    return tuple(observations)


def admit_stair_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H5_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    return tuple(
        admit_page_observation(observation)
        for observation in build_stair_observations(
            source_bytes_by_source, dpi=dpi))


def _page_text(data: bytes | bytearray, page_number: int) -> str:
    from pypdf import PdfReader
    import io
    reader = PdfReader(io.BytesIO(bytes(data)))
    return " ".join((reader.pages[page_number - 1].extract_text() or "").split())


def _drawing_number_token_on_page(text: str, drawing_number: str) -> bool:
    return drawing_number.casefold() in _tokens(text)


def verify_stair_observations(
    observations: Sequence[PageObservation],
    source_bytes_by_source: Mapping[str, bytes | bytearray],
) -> tuple[PageObservationVerification, ...]:
    """Verify architectural text and structural pixels; keep every structural reading AI."""
    verifications: list[PageObservationVerification] = []
    for observation in observations:
        data = _source_bytes(source_bytes_by_source, observation.source.source_id)
        if observation.discipline == DISCIPLINE_ARCHITECTURAL:
            verification = verify_page_observation(observation, data)
            if not verification.operational_verified:
                raise PageObservationRefused(
                    "H5_REFUSED_ARCHITECTURAL_TEXT_NOT_VERIFIED",
                    f"{observation.observation_id!r} verified as "
                    f"{verification.status!r}: "
                    f"{'; '.join(verification.reasons) or 'no reason stated'}.")
            text = _page_text(data, observation.source.page_number)
            if not _drawing_number_token_on_page(
                    text, observation.source.drawing_number):
                raise PageObservationRefused(
                    "H5_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE",
                    f"{observation.observation_id!r}: the full printed drawing number "
                    f"{observation.source.drawing_number!r} is not an exact token on the "
                    "page.")
            verifications.append(verification)
        else:
            verification = verify_structural_observations(
                (observation,), source_bytes_by_source,
                sheets=_ALL_STRUCTURAL_SHEETS)[0]
            if verification.status != PAGE_VERIFICATION_AWAITING_REVIEW:
                raise PageObservationRefused(
                    "H5_REFUSED_STRUCTURAL_NOT_AWAITING_REVIEW",
                    f"{observation.observation_id!r} verified as "
                    f"{verification.status!r}; a structural AI reading must remain "
                    "AWAITING_REVIEW.")
            verifications.append(verification)
    return tuple(verifications)


def _by_id(observations: Sequence[PageObservation], observation_id: str) -> PageObservation:
    for observation in observations:
        if observation.observation_id == observation_id:
            return observation
    raise ValueError(f"unknown observation {observation_id!r}.")


# --------------------------------------------------------------------------------------
# Locations
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StairLocation:
    """A stair's printed location evidence, reduced to grid bands and relative position."""

    stair_id: str
    label: str
    label_observation_id: str | None
    grid_letter: str | None
    grid_numbers: tuple[int, ...]
    between_grid_numbers: bool | None
    outside_grid_letter: bool | None
    source_observation_ids: tuple[str, ...]
    evidence: tuple[str, ...]
    location_evidence_available: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "stair_id": self.stair_id,
            "label": self.label,
            "label_observation_id": self.label_observation_id,
            "grid_letter": self.grid_letter,
            "grid_numbers": list(self.grid_numbers),
            "between_grid_numbers": self.between_grid_numbers,
            "outside_grid_letter": self.outside_grid_letter,
            "source_observation_ids": list(self.source_observation_ids),
            "evidence": list(self.evidence),
            "location_evidence_available": self.location_evidence_available,
        }


def _location_from_observations(
    observations: Sequence[PageObservation],
    *,
    stair_id: str,
    label: str,
    label_id: str,
    grid_letter_id: str | None,
    grid_number_ids: tuple[str, str],
) -> StairLocation:
    try:
        label_observation = _by_id(observations, label_id)
        low_observation = _by_id(observations, grid_number_ids[0])
        high_observation = _by_id(observations, grid_number_ids[1])
    except ValueError:
        return StairLocation(
            stair_id=stair_id, label=label, label_observation_id=None,
            grid_letter=None, grid_numbers=(), between_grid_numbers=None,
            outside_grid_letter=None, source_observation_ids=(),
            evidence=("grid or label observations are absent",),
            location_evidence_available=False)
    low = int(low_observation.observed_value.value)
    high = int(high_observation.observed_value.value)
    between = _between_y(
        label_observation.crop_image.region or (0, 0, 0, 0),
        low_observation.crop_image.region or (0, 0, 0, 0),
        high_observation.crop_image.region or (0, 0, 0, 0))
    letter = None
    outside = None
    ids = [label_id, grid_number_ids[0], grid_number_ids[1]]
    if grid_letter_id is not None:
        try:
            letter_observation = _by_id(observations, grid_letter_id)
        except ValueError:
            letter_observation = None
        if letter_observation is not None:
            letter = str(letter_observation.observed_value.value)
            outside = _right_of(
                label_observation.crop_image.region or (0, 0, 0, 0),
                letter_observation.crop_image.region or (0, 0, 0, 0))
            ids.append(grid_letter_id)
    return StairLocation(
        stair_id=stair_id,
        label=label,
        label_observation_id=label_id,
        grid_letter=letter,
        grid_numbers=tuple(sorted((low, high))),
        between_grid_numbers=between,
        outside_grid_letter=outside,
        source_observation_ids=tuple(ids),
        evidence=(
            f"label {label!r} recorded at its printed position "
            f"(region centre y={_center_y(label_observation.crop_image.region or (0,0,0,0)):.4f})",
            f"numeric gridlines {low} and {high} recorded at their printed positions",
            (f"the label lies between numeric gridlines {low} and {high}"
             if between else
             f"the label does not lie between numeric gridlines {low} and {high}"),
            (f"the label is east of gridline {letter}" if outside else
             f"the label is not east of gridline {letter}") if letter else
            "no grid letter comparison was made",
        ),
        location_evidence_available=True,
    )


def build_stair_locations(
    observations: Sequence[PageObservation],
) -> dict[str, StairLocation]:
    return {
        "ST2": _location_from_observations(
            observations, stair_id="ST2",
            label="ST2 - EXTERIOR STAIR",
            label_id="A1-P8-ST2",
            grid_letter_id="A1-P8-GRID-K",
            grid_number_ids=("A1-P8-GRID-1", "A1-P8-GRID-2")),
        "B14": _location_from_observations(
            observations, stair_id="B14",
            label="B14(STRINGER)",
            label_id="S101-P4-B14-STRINGER",
            grid_letter_id=None,
            grid_number_ids=("S101-P4-GRID-5", "S101-P4-GRID-6")),
        "ST1": _location_from_observations(
            observations, stair_id="ST1",
            label="ST1 - TIMBER STAIR",
            label_id="A1-P6-ST1-EAST",
            grid_letter_id=None,
            grid_number_ids=("A1-P6-GRID-5", "A1-P6-GRID-6")),
    }


# --------------------------------------------------------------------------------------
# Identity
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StairIdentityAssessment:
    reference_id: str
    architectural_subject: str
    architectural_detail: str
    architectural_location: str
    structural_subject: str
    structural_location: str
    same_physical_stair: bool | None
    identity_established: bool
    status: str
    evidence_observation_ids: tuple[str, ...]
    human_confirmed: bool
    review_status: str
    fabrication_authority: bool
    reasons: tuple[str, ...]
    residual_uncertainty: str
    printed_cross_reference: str | None = None

    def __post_init__(self) -> None:
        if self.fabrication_authority:
            raise ValueError("stair identity evidence cannot authorise fabrication.")
        if self.same_physical_stair is True and self.printed_cross_reference is None:
            raise ValueError(
                "a same-physical-stair conclusion requires a printed cross-reference; "
                "a matching STRINGER word or matching section size is not enough.")
        if self.identity_established and self.status != IDENTITY_SAME_STAIR_CONFIRMED:
            raise ValueError(
                "identity_established is only available with a printed cross-reference.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "architectural_subject": self.architectural_subject,
            "architectural_detail": self.architectural_detail,
            "architectural_location": self.architectural_location,
            "structural_subject": self.structural_subject,
            "structural_location": self.structural_location,
            "same_physical_stair": self.same_physical_stair,
            "identity_established": self.identity_established,
            "status": self.status,
            "evidence_observation_ids": list(self.evidence_observation_ids),
            "human_confirmed": self.human_confirmed,
            "review_status": self.review_status,
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
            "residual_uncertainty": self.residual_uncertainty,
            "printed_cross_reference": self.printed_cross_reference,
        }


def _bands_disjoint(a: StairLocation, b: StairLocation) -> bool | None:
    if not a.grid_numbers or not b.grid_numbers:
        return None
    a_low, a_high = min(a.grid_numbers), max(a.grid_numbers)
    b_low, b_high = min(b.grid_numbers), max(b.grid_numbers)
    return a_high < b_low or b_high < a_low


def assess_detail74_vs_b14(
    st2: StairLocation,
    b14: StairLocation,
    *,
    location_evidence_available: bool = True,
    printed_cross_reference: str | None = None,
    detail74_type: str = "Open Riser Stair - (secondary private stairway)",
    b14_zone_type: str = "internal ST1 stair zone at gridlines 5-6",
) -> StairIdentityAssessment:
    """Decide whether C-07.74 detail 74 and B14(STRINGER) are the same physical stair."""
    if not location_evidence_available \
            or not st2.location_evidence_available \
            or not b14.location_evidence_available:
        return StairIdentityAssessment(
            reference_id="DETAIL-74-VS-B14",
            architectural_subject="C-07.74 detail 74 stair stringers",
            architectural_detail="C-07.74 rev B — stair section detail 74",
            architectural_location="location evidence missing",
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location="location evidence missing",
            same_physical_stair=None,
            identity_established=False,
            status=IDENTITY_UNRESOLVED,
            evidence_observation_ids=(),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=(
                "The grid or location evidence required to compare the two stairs is "
                "missing; the relationship is not inferred.",),
            residual_uncertainty=(
                "Missing grid/location evidence; the decision remains blocked."),
        )
    if printed_cross_reference is not None:
        return StairIdentityAssessment(
            reference_id="DETAIL-74-VS-B14",
            architectural_subject="C-07.74 detail 74 stair stringers",
            architectural_detail="C-07.74 rev B — stair section detail 74",
            architectural_location=(
                f"grid {st2.grid_letter} / numeric grid {st2.grid_numbers}"),
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location=f"numeric grid {b14.grid_numbers}",
            same_physical_stair=True,
            identity_established=True,
            status=IDENTITY_SAME_STAIR_CONFIRMED,
            evidence_observation_ids=(
                st2.source_observation_ids + b14.source_observation_ids),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=(f"A printed cross-reference {printed_cross_reference!r} links the "
                     "two references.",),
            residual_uncertainty="The cross-reference must still be human-reviewed.",
            printed_cross_reference=printed_cross_reference,
        )
    disjoint = _bands_disjoint(st2, b14)
    if disjoint is True:
        status = IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE
        reasons = (
            f"ST2 / detail 74 is located at grid {st2.grid_letter} / numeric grid "
            f"{st2.grid_numbers} and is the exterior open-riser secondary private stair.",
            f"B14(STRINGER) is located at numeric grid {b14.grid_numbers} in the "
            f"{b14_zone_type}.",
            "The two locations are disjoint and the stair types differ (external open "
            "riser vs internal closed-riser stair zone). A matching STRINGER word and a "
            "matching section size do not establish identity.",
        )
        return StairIdentityAssessment(
            reference_id="DETAIL-74-VS-B14",
            architectural_subject="C-07.74 detail 74 stair stringers",
            architectural_detail="C-07.74 rev B — stair section detail 74",
            architectural_location=(
                f"grid {st2.grid_letter} / numeric grid {st2.grid_numbers}"),
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location=f"numeric grid {b14.grid_numbers}",
            same_physical_stair=False,
            identity_established=False,
            status=status,
            evidence_observation_ids=(
                st2.source_observation_ids + b14.source_observation_ids),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=reasons,
            residual_uncertainty=(
                "B14's exact internal stair assignment (main or secondary private stair) "
                "has no printed cross-reference; the exterior ST2 is distinct by location "
                "and type. The structural design of the exterior ST2 stringers is not "
                "located."),
        )
    if disjoint is False:
        return StairIdentityAssessment(
            reference_id="DETAIL-74-VS-B14",
            architectural_subject="C-07.74 detail 74 stair stringers",
            architectural_detail="C-07.74 rev B — stair section detail 74",
            architectural_location=(
                f"grid {st2.grid_letter} / numeric grid {st2.grid_numbers}"),
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location=f"numeric grid {b14.grid_numbers}",
            same_physical_stair=None,
            identity_established=False,
            status=IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
            evidence_observation_ids=(
                st2.source_observation_ids + b14.source_observation_ids),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=(
                "The printed locations overlap, but no printed cross-reference links "
                "detail 74 to B14; identity is not inferred from a matching location or "
                "the word STRINGER.",),
            residual_uncertainty=(
                "No printed cross-reference; the relationship remains unresolved."),
        )
    return StairIdentityAssessment(
        reference_id="DETAIL-74-VS-B14",
        architectural_subject="C-07.74 detail 74 stair stringers",
        architectural_detail="C-07.74 rev B — stair section detail 74",
        architectural_location="grid evidence incomplete",
        structural_subject="B14(STRINGER) = 150UB18",
        structural_location="grid evidence incomplete",
        same_physical_stair=None,
        identity_established=False,
        status=IDENTITY_UNRESOLVED,
        evidence_observation_ids=(),
        human_confirmed=False,
        review_status="DERIVED_PENDING_HUMAN_REVIEW",
        fabrication_authority=False,
        reasons=(
            "The grid bands could not be compared; the relationship is not inferred.",),
        residual_uncertainty="Grid evidence incomplete; the decision remains blocked.",
    )


def assess_b14_vs_st1(
    b14: StairLocation,
    st1: StairLocation,
    *,
    printed_cross_reference: str | None = None,
) -> StairIdentityAssessment:
    """The location-consistent but cross-reference-absent B14/st1 relationship."""
    if printed_cross_reference is not None:
        return StairIdentityAssessment(
            reference_id="B14-VS-ST1",
            architectural_subject="ST1 - TIMBER STAIR (internal)",
            architectural_detail="AC-02.01 main level plan / internal stair details 70/73",
            architectural_location=f"numeric grid {st1.grid_numbers}",
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location=f"numeric grid {b14.grid_numbers}",
            same_physical_stair=True,
            identity_established=True,
            status=IDENTITY_SAME_STAIR_CONFIRMED,
            evidence_observation_ids=(
                st1.source_observation_ids + b14.source_observation_ids),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=(f"A printed cross-reference {printed_cross_reference!r} links the "
                     "two references.",),
            residual_uncertainty="The cross-reference must still be human-reviewed.",
            printed_cross_reference=printed_cross_reference,
        )
    if not b14.location_evidence_available or not st1.location_evidence_available:
        return StairIdentityAssessment(
            reference_id="B14-VS-ST1",
            architectural_subject="ST1 - TIMBER STAIR (internal)",
            architectural_detail="AC-02.01 main level plan / internal stair details 70/73",
            architectural_location="location evidence missing",
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location="location evidence missing",
            same_physical_stair=None,
            identity_established=False,
            status=IDENTITY_UNRESOLVED,
            evidence_observation_ids=(),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=("The grid or location evidence is missing; identity is not "
                     "inferred.",),
            residual_uncertainty="Missing grid/location evidence.",
        )
    disjoint = _bands_disjoint(b14, st1)
    if disjoint is True:
        return StairIdentityAssessment(
            reference_id="B14-VS-ST1",
            architectural_subject="ST1 - TIMBER STAIR (internal)",
            architectural_detail="AC-02.01 main level plan / internal stair details 70/73",
            architectural_location=f"numeric grid {st1.grid_numbers}",
            structural_subject="B14(STRINGER) = 150UB18",
            structural_location=f"numeric grid {b14.grid_numbers}",
            same_physical_stair=False,
            identity_established=False,
            status=IDENTITY_DIFFERENT_BY_LOCATION,
            evidence_observation_ids=(
                st1.source_observation_ids + b14.source_observation_ids),
            human_confirmed=False,
            review_status="DERIVED_PENDING_HUMAN_REVIEW",
            fabrication_authority=False,
            reasons=("The printed grid bands are disjoint; the references are not the "
                     "same physical stair.",),
            residual_uncertainty="No printed cross-reference.",
        )
    return StairIdentityAssessment(
        reference_id="B14-VS-ST1",
        architectural_subject="ST1 - TIMBER STAIR (internal)",
        architectural_detail="AC-02.01 main level plan / internal stair details 70/73",
        architectural_location=f"numeric grid {st1.grid_numbers}",
        structural_subject="B14(STRINGER) = 150UB18",
        structural_location=f"numeric grid {b14.grid_numbers}",
        same_physical_stair=None,
        identity_established=False,
        status=IDENTITY_LOCATION_CONSISTENT_CROSS_REFERENCE_ABSENT,
        evidence_observation_ids=(
            st1.source_observation_ids + b14.source_observation_ids),
        human_confirmed=False,
        review_status="DERIVED_PENDING_HUMAN_REVIEW",
        fabrication_authority=False,
        reasons=(
            "B14 and the internal ST1 labels are both in the numeric gridlines 5-6 "
            "band, so the location is consistent. No drawing prints a cross-reference "
            "from B14 to ST1; the word STRINGER is not enough. Identity is not "
            "established.",),
        residual_uncertainty=(
            "B14's exact internal stair assignment (main or secondary private stair) "
            "remains unresolved pending a printed cross-reference or human review."),
    )


def assess_section_size_only(
    *,
    section: str,
    architectural_observation_id: str,
    structural_observation_id: str,
    architectural_context: str,
    structural_context: str,
) -> StairIdentityAssessment:
    """A matching section size alone is not member identity."""
    return StairIdentityAssessment(
        reference_id=f"SECTION-MATCH-{section}",
        architectural_subject=f"{architectural_context} — {section}",
        architectural_detail=architectural_observation_id,
        architectural_location="not applicable — section-size comparison only",
        structural_subject=f"{structural_context} — {section}",
        structural_location="not applicable — section-size comparison only",
        same_physical_stair=None,
        identity_established=False,
        status=IDENTITY_SECTION_MATCH_ONLY,
        evidence_observation_ids=(
            architectural_observation_id, structural_observation_id),
        human_confirmed=False,
        review_status="DERIVED_PENDING_HUMAN_REVIEW",
        fabrication_authority=False,
        reasons=(
            f"Both references print {section}, but a matching section size is not "
            "member identity. No printed mark, location or cross-reference links them.",),
        residual_uncertainty="Identity is not inferred from a matching section size.",
    )


# --------------------------------------------------------------------------------------
# Section reconciliation
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class SectionReconciliation:
    architectural_section: str
    structural_section: str
    architectural_observation_id: str
    structural_observation_id: str
    identity_status: str
    outcome: str
    same_member: bool
    preserved_values: tuple[str, ...]
    external_stair_structural_mark_located: bool
    fabrication_authority: bool
    reasons: tuple[str, ...]
    printed_cross_reference: str | None = None

    def __post_init__(self) -> None:
        if self.fabrication_authority:
            raise ValueError("section reconciliation cannot authorise fabrication.")
        if self.same_member and self.printed_cross_reference is None:
            raise ValueError(
                "same_member requires a printed cross-reference; a matching section "
                "size is not enough.")
        if self.outcome not in (
                OUTCOME_A_SAME_STAIR_GENUINE_DESIGN_DISCREPANCY,
                OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS,
                OUTCOME_C_IDENTITY_UNRESOLVED):
            raise ValueError(f"unknown reconciliation outcome {self.outcome!r}.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "architectural_section": self.architectural_section,
            "structural_section": self.structural_section,
            "architectural_observation_id": self.architectural_observation_id,
            "structural_observation_id": self.structural_observation_id,
            "identity_status": self.identity_status,
            "outcome": self.outcome,
            "same_member": self.same_member,
            "preserved_values": list(self.preserved_values),
            "external_stair_structural_mark_located":
                self.external_stair_structural_mark_located,
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
            "printed_cross_reference": self.printed_cross_reference,
        }


def build_section_reconciliation(
    identity: StairIdentityAssessment,
    *,
    external_stair_structural_mark_located: bool = False,
) -> SectionReconciliation:
    if identity.status == IDENTITY_DIFFERENT_BY_LOCATION_AND_TYPE:
        outcome = OUTCOME_B_DIFFERENT_PHYSICAL_STAIRS
        reasons = (
            "C-07.74 detail 74 prints 250PFC stringers for the exterior ST2 stair at "
            "grid K / grid 1-2.",
            "S101 prints B14(STRINGER) = 150UB18 at numeric gridlines 5-6 in the internal "
            "ST1 stair zone.",
            "The two references are different physical stairs, so the 250PFC / 150UB18 "
            "difference is not a same-member design discrepancy. Both printed values are "
            "preserved.",
            ("No structural member mark or section for the exterior ST2 stringers was "
             "located; the architectural 250PFC specification stands alone pending "
             "structural design and human review."
             if not external_stair_structural_mark_located else
             "A structural mark for the exterior ST2 stringers was located; it must be "
             "compared separately."),
        )
    elif identity.status == IDENTITY_SAME_STAIR_CONFIRMED:
        outcome = OUTCOME_A_SAME_STAIR_GENUINE_DESIGN_DISCREPANCY
        reasons = (
            "A printed cross-reference links the 250PFC architectural stringers and "
            "B14(STRINGER) = 150UB18; the section difference is a genuine design "
            "discrepancy requiring authorised resolution.",)
    else:
        outcome = OUTCOME_C_IDENTITY_UNRESOLVED
        reasons = (
            "The physical stair identity is not established; the 250PFC / 150UB18 "
            "relationship is therefore unresolved. Both printed values are preserved.",)
    return SectionReconciliation(
        architectural_section="250PFC",
        structural_section="150UB18",
        architectural_observation_id="A3-P57-STRINGERS",
        structural_observation_id="S101-P4-B14-SECTION",
        identity_status=identity.status,
        outcome=outcome,
        same_member=False,
        preserved_values=("250PFC", "150UB18"),
        external_stair_structural_mark_located=external_stair_structural_mark_located,
        fabrication_authority=False,
        reasons=reasons,
    )


# --------------------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StairGeometry:
    stair_id: str
    detail: str
    stair_type: str
    risers: int
    riser_mm: float
    treads: int
    tread_mm: float
    going_mm: float
    nosing_mm: float
    width_mm: float | None
    handrail_height_mm: float | None
    handrail_upright_spacing_max_mm: float | None
    open_riser_gap_max_mm: float | None
    stringer_section: str
    levels_printed: tuple[str, ...]
    context_levels_printed: tuple[str, ...]
    location: str
    source_observation_ids: tuple[str, ...]
    scope_limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("stair_id", "detail", "stair_type", "stringer_section", "location"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        for name in ("risers", "treads"):
            if not (isinstance(getattr(self, name), int)
                    and not isinstance(getattr(self, name), bool)
                    and getattr(self, name) > 0):
                raise ValueError(f"{name} must be a positive whole number.")
        for name in ("riser_mm", "tread_mm", "going_mm"):
            if not isinstance(getattr(self, name), (int, float)) \
                    or isinstance(getattr(self, name), bool) \
                    or getattr(self, name) <= 0:
                raise ValueError(f"{name} must be a positive number.")
        if not isinstance(self.nosing_mm, (int, float)) or self.nosing_mm < 0:
            raise ValueError("nosing_mm must be a non-negative number.")
        if abs((self.going_mm + self.nosing_mm) - self.tread_mm) > 1e-9:
            raise ValueError(
                "the printed geometry is inconsistent: tread_mm must equal going_mm + "
                f"nosing_mm (got {self.tread_mm} != {self.going_mm} + {self.nosing_mm}). "
                "Check that 280 is the going, 25 the nosing and 305 the tread.")
        is_open = "open riser" in self.stair_type.casefold()
        if is_open and self.open_riser_gap_max_mm is None:
            raise ValueError("an open-riser stair must record its open-riser gap limit.")
        if not is_open and self.open_riser_gap_max_mm is not None:
            raise ValueError("a closed-riser stair cannot record an open-riser gap.")
        if isinstance(self.source_observation_ids, (str, bytes)) \
                or not self.source_observation_ids:
            raise ValueError("source_observation_ids must be a non-empty tuple.")

    @property
    def total_rise_mm(self) -> float:
        return self.risers * self.riser_mm

    @property
    def total_going_mm(self) -> float:
        return self.treads * self.going_mm

    @property
    def level_difference_mm(self) -> float | None:
        if len(self.levels_printed) != 2:
            return None
        values = []
        for text in self.levels_printed:
            match = re.search(r"(\d{1,3})[,.](\d{3})", text)
            if match:
                values.append(float(f"{match.group(1)}.{match.group(2)}"))
        if len(values) != 2:
            return None
        return abs(values[1] - values[0]) * 1000.0

    @property
    def level_matches_rise(self) -> bool | None:
        difference = self.level_difference_mm
        if difference is None:
            return None
        return abs(difference - self.total_rise_mm) <= 1e-6

    def as_dict(self) -> dict[str, Any]:
        return {
            "stair_id": self.stair_id,
            "detail": self.detail,
            "stair_type": self.stair_type,
            "risers": self.risers,
            "riser_mm": self.riser_mm,
            "treads": self.treads,
            "tread_mm": self.tread_mm,
            "going_mm": self.going_mm,
            "nosing_mm": self.nosing_mm,
            "width_mm": self.width_mm,
            "handrail_height_mm": self.handrail_height_mm,
            "handrail_upright_spacing_max_mm": self.handrail_upright_spacing_max_mm,
            "open_riser_gap_max_mm": self.open_riser_gap_max_mm,
            "stringer_section": self.stringer_section,
            "levels_printed": list(self.levels_printed),
            "context_levels_printed": list(self.context_levels_printed),
            "total_rise_mm_derived": self.total_rise_mm,
            "total_going_mm_derived": self.total_going_mm,
            "level_difference_mm_derived": self.level_difference_mm,
            "level_matches_rise_derived": self.level_matches_rise,
            "location": self.location,
            "source_observation_ids": list(self.source_observation_ids),
            "scope_limitations": list(self.scope_limitations),
        }


EXTERNAL_ST2_GEOMETRY = StairGeometry(
    stair_id="ST2",
    detail="C-07.74 stair section detail 74",
    stair_type="Open Riser Stair - (secondary private stairway)",
    risers=15, riser_mm=181, treads=14, tread_mm=305, going_mm=280, nosing_mm=25,
    width_mm=1000, handrail_height_mm=1000,
    handrail_upright_spacing_max_mm=100, open_riser_gap_max_mm=100,
    stringer_section="250PFC",
    levels_printed=(), context_levels_printed=(),
    location="grid K / numeric grid 1-2 (east of grid K, exterior)",
    source_observation_ids=(
        "A3-P57-STAIR-TYPE", "A3-P57-RISERS", "A3-P57-TREADS", "A3-P57-GOING",
        "A3-P57-BOTTOM-TREAD-DIMENSION", "A3-P57-OPEN-RISER-GAP",
        "A3-P57-HANDRAIL", "A3-P57-HANDRAIL-SPACING", "A3-P57-STRINGERS",
        "A3-P57-WIDTH", "A3-P57-GRID-K", "A3-P57-EXTERNAL-CONSTRUCTION",
        "A1-P8-ST2", "A1-P8-GRID-K", "A1-P8-GRID-1", "A1-P8-GRID-2"),
    scope_limitations=(
        "The external stair's top and bottom levels are not printed on C-07.74.",
        "The total rise and total going are DERIVED from the equal riser/tread counts; "
        "they are not printed dimensions.",
    ),
)

INTERNAL_MAIN_ST1_GEOMETRY = StairGeometry(
    stair_id="ST1 (main private)",
    detail="C-07.73 stair section detail 73",
    stair_type="Closed Riser Stair - Main Private",
    risers=13, riser_mm=180, treads=12, tread_mm=280, going_mm=255, nosing_mm=25,
    width_mm=None, handrail_height_mm=None,
    handrail_upright_spacing_max_mm=None, open_riser_gap_max_mm=None,
    stringer_section="NOT_PRINTED",
    levels_printed=("+20,560", "+22,900"), context_levels_printed=(),
    location="internal stair zone, numeric gridlines 5-6",
    source_observation_ids=(
        "A3-P56-STAIR-TYPE", "A3-P56-RISERS", "A3-P56-TREADS", "A3-P56-GOING",
        "A3-P56-LEVEL-20.560", "A3-P56-LEVEL-22.900",
        "A1-P6-ST1-EAST", "A1-P6-GRID-5", "A1-P6-GRID-6"),
    scope_limitations=(
        "The stair width and stringer section are not printed on C-07.73.",
        "The +20,560 and +22,900 levels are printed; the 2,340 mm difference is DERIVED "
        "and matches 13 x 180 mm.",
    ),
)

INTERNAL_SECONDARY_ST1_GEOMETRY = StairGeometry(
    stair_id="ST1 (secondary private)",
    detail="C-07.70 stair plan detail 70 / C-07.71 section detail 71",
    stair_type="Closed Riser Stair - Secondary Private",
    risers=16, riser_mm=188, treads=14, tread_mm=275, going_mm=250, nosing_mm=25,
    width_mm=None, handrail_height_mm=900,
    handrail_upright_spacing_max_mm=100, open_riser_gap_max_mm=None,
    stringer_section="NOT_PRINTED (install stringer in wall)",
    levels_printed=(),
    context_levels_printed=(
        "+25,900 FFL behind stair", "+25,500 FCL behind stair"),
    location="internal, wall at gridline D, numeric gridlines 6-7",
    source_observation_ids=(
        "A3-P53-STAIR-TYPE", "A3-P53-RISERS", "A3-P53-TREADS", "A3-P53-GOING",
        "A3-P53-GRID-D"),
    scope_limitations=(
        "The stair width and stringer section are not printed on C-07.70/71.",
        "The +25,900 FFL and +25,500 FCL are behind the stair, not the stair's own "
        "top/bottom levels; they are not used to derive the stair rise.",
    ),
)

MEMBER_B14_IDENTITY = {
    "mark": "B14",
    "section": "150UB18",
    "label": "B14(STRINGER)",
    "location": "numeric gridlines 5-6",
    "source_observation_ids": [
        "S101-P4-B14-SECTION", "S101-P4-B14-STRINGER",
        "S101-P4-B14-STAIR-LOCATION", "S101-P4-GRID-5", "S101-P4-GRID-6"],
    "scope_limitation": (
        "Only the section, mark, role label and grid location are printed. Member "
        "length, cut angles, end preparations, hole positions and connection design are "
        "not printed and are not inferred."),
}


@dataclasses.dataclass(frozen=True)
class GeometryComparison:
    reference_id: str
    external_geometry: Mapping[str, Any]
    internal_geometry: Mapping[str, Any] | None
    status: str
    differences: tuple[str, ...]
    fabrication_authority: bool
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "external_geometry": dict(self.external_geometry),
            "internal_geometry": (
                dict(self.internal_geometry)
                if self.internal_geometry is not None else None),
            "status": self.status,
            "differences": list(self.differences),
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
        }


def _geometry_differences(a: StairGeometry, b: StairGeometry) -> tuple[str, ...]:
    differences = []
    for label, x, y in (
        ("stair type", a.stair_type, b.stair_type),
        ("riser height", a.riser_mm, b.riser_mm),
        ("tread depth", a.tread_mm, b.tread_mm),
        ("going", a.going_mm, b.going_mm),
        ("open-riser gap", a.open_riser_gap_max_mm, b.open_riser_gap_max_mm),
        ("stringer section", a.stringer_section, b.stringer_section),
    ):
        if x != y:
            differences.append(f"{label}: {x!r} vs {y!r}")
    return tuple(differences)


def build_geometry_comparisons() -> tuple[GeometryComparison, ...]:
    return (
        GeometryComparison(
            reference_id="EXTERNAL-ST2-VS-INTERNAL-MAIN-ST1",
            external_geometry=EXTERNAL_ST2_GEOMETRY.as_dict(),
            internal_geometry=INTERNAL_MAIN_ST1_GEOMETRY.as_dict(),
            status="STAIR_GEOMETRY_DIFFERS",
            differences=_geometry_differences(
                EXTERNAL_ST2_GEOMETRY, INTERNAL_MAIN_ST1_GEOMETRY),
            fabrication_authority=False,
            reasons=(
                "The external detail 74 geometry and the internal main stair detail 73 "
                "geometry print different riser, tread, going and stair types. They are "
                "not the same stair geometry.",),
        ),
        GeometryComparison(
            reference_id="EXTERNAL-ST2-VS-INTERNAL-SECONDARY-ST1",
            external_geometry=EXTERNAL_ST2_GEOMETRY.as_dict(),
            internal_geometry=INTERNAL_SECONDARY_ST1_GEOMETRY.as_dict(),
            status="STAIR_GEOMETRY_DIFFERS",
            differences=_geometry_differences(
                EXTERNAL_ST2_GEOMETRY, INTERNAL_SECONDARY_ST1_GEOMETRY),
            fabrication_authority=False,
            reasons=(
                "The external detail 74 geometry and the internal secondary stair detail "
                "70/71 geometry print different riser, tread, going and stair types. They "
                "are not the same stair geometry.",),
        ),
        GeometryComparison(
            reference_id="EXTERNAL-ST2-VS-B14-MEMBER",
            external_geometry=EXTERNAL_ST2_GEOMETRY.as_dict(),
            internal_geometry=None,
            status="MEMBER_GEOMETRY_NOT_PRINTED",
            differences=(),
            fabrication_authority=False,
            reasons=(
                "B14(STRINGER) prints only its section (150UB18), mark/role and grid "
                "location. No member length, cut angle, end preparation, hole position or "
                "connection geometry is printed, so it cannot be geometrically compared "
                "with the external stair. Nothing is inferred.",),
        ),
    )


# --------------------------------------------------------------------------------------
# Structural search
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StructuralStairSearch:
    searched_sheets: tuple[str, ...]
    findings: tuple[str, ...]
    member_mark_for_external_stair_located: bool
    status: str
    search_method: str
    caveat: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "searched_sheets": list(self.searched_sheets),
            "findings": list(self.findings),
            "member_mark_for_external_stair_located":
                self.member_mark_for_external_stair_located,
            "status": self.status,
            "search_method": self.search_method,
            "caveat": self.caveat,
        }


def build_structural_stair_search() -> StructuralStairSearch:
    return StructuralStairSearch(
        searched_sheets=(
            "S100 page 3 rev F (LOW LEVEL FLOOR & FOUNDATION PLAN)",
            "S101 page 4 rev F (MAIN LEVEL FLOOR & FOUNDATION PLAN)",
            "S102 page 5 rev F (UPPER LEVEL FLOOR & LOW ROOF PLAN)",
            "S103 page 6 rev F (HIGH ROOF PLAN)",
            "S401 page 12 rev E (STEEL DETAILS SHEET)",
        ),
        findings=(
            "S100 p3 shows an unlabelled stair footprint east of gridline K between "
            "numeric gridlines 1-2; no member mark or section is printed on it.",
            "S101 p4 prints B14(STRINGER) = 150UB18 at numeric gridlines 5-6, in the "
            "internal ST1 stair zone.",
            "S102 p5 shows the upper-level stair opening and roof bracing; no external "
            "stair member mark or section was located.",
            "S103 p6 is the high roof plan; no external stair member mark or section was "
            "located.",
            "S401 p12 detail 31 STAIR BALUSTRADE (keyed S102) prints 60x6 flat bar at "
            "100 CRS, 60x10 cap and connections; it prints no stringer mark or section.",
        ),
        member_mark_for_external_stair_located=False,
        status="NO_STRUCTURAL_MEMBER_MARK_FOR_EXTERNAL_STAIR_LOCATED",
        search_method=(
            "The named structural pages were rendered at 150 dpi and inspected visually "
            "at high resolution; the rendered text/labels and member schedules were "
            "checked for ST2, EXTERIOR STAIR, 250PFC stringers and B14. This is a bounded "
            "search of the named pages."),
        caveat=(
            "This records that no member mark/section for the exterior ST2 stringers was "
            "LOCATED on the named pages. It is not a proof that no such mark exists "
            "anywhere in the set or in another document."),
    )


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StairIdentityReconciliationReport:
    observations: tuple[PageObservation, ...]
    verifications: tuple[PageObservationVerification, ...]
    locations: Mapping[str, StairLocation]
    identity_assessments: tuple[StairIdentityAssessment, ...]
    section_reconciliation: SectionReconciliation
    geometry_comparisons: tuple[GeometryComparison, ...]
    structural_search: StructuralStairSearch
    unresolved_facts: tuple[str, ...]
    human_confirmation_obtained: bool = False
    artifacts: Mapping[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": STAIR_RECONCILIATION_SCHEMA,
            "version": STAIR_RECONCILIATION_VERSION,
            "statement": (
                "Real printed stair evidence from architectural C-07.74/C-07.70/C-07.73 "
                "and A1 AC-02.01/AC-02.03, and structural S100/S101/S401. Detail 74 is "
                "the exterior ST2 stair at grid K / grid 1-2; B14(STRINGER) = 150UB18 is "
                "at numeric gridlines 5-6 in the internal ST1 stair zone. The printed "
                "evidence supports DIFFERENT physical stairs, so 250PFC vs 150UB18 is not "
                "a same-member design discrepancy. The exterior ST2 stringers have no "
                "structural member mark/section located; B14's exact internal stair "
                "assignment has no printed cross-reference. No human confirmation was "
                "obtained and no fabrication authority is granted."),
            "source_documents": [
                {
                    "source_id": A1_SOURCE_ID,
                    "document_name": A1_DOCUMENT_NAME,
                    "document_sha256": A1_DOCUMENT_SHA256,
                    "page_count": A1_PAGE_COUNT,
                    "role": SOURCE_ROLE_DESIGN_ARCHITECTURAL,
                },
                {
                    "source_id": A3_SOURCE_ID,
                    "document_name": A3_DOCUMENT_NAME,
                    "document_sha256": A3_DOCUMENT_SHA256,
                    "page_count": A3_PAGE_COUNT,
                    "role": SOURCE_ROLE_DESIGN_ARCHITECTURAL,
                },
                {
                    "source_id": STRUCTURAL_SOURCE_ID,
                    "document_name": STRUCTURAL_DOCUMENT_NAME,
                    "document_sha256": STRUCTURAL_DOCUMENT_SHA256,
                    "page_count": STRUCTURAL_PAGE_COUNT,
                    "role": SOURCE_ROLE_DESIGN_STRUCTURAL,
                },
            ],
            "sheets": [
                {**sheet.as_dict(), "kind": "ARCHITECTURAL_TEXT"}
                for sheet in TEXT_SHEETS
            ] + [
                {**sheet.as_dict(), "kind": "STRUCTURAL_VISUAL"}
                for sheet in _ALL_STRUCTURAL_SHEETS
            ],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(
                    self.observations, self.verifications)
            ],
            "locations": {
                key: location.as_dict() for key, location in self.locations.items()
            },
            "identity_assessments": [
                assessment.as_dict() for assessment in self.identity_assessments],
            "section_reconciliation": self.section_reconciliation.as_dict(),
            "geometry": {
                "external_st2": EXTERNAL_ST2_GEOMETRY.as_dict(),
                "internal_main_st1": INTERNAL_MAIN_ST1_GEOMETRY.as_dict(),
                "internal_secondary_st1": INTERNAL_SECONDARY_ST1_GEOMETRY.as_dict(),
                "member_b14": dict(MEMBER_B14_IDENTITY),
            },
            "geometry_comparisons": [
                comparison.as_dict() for comparison in self.geometry_comparisons],
            "structural_stair_search": self.structural_search.as_dict(),
            "unresolved_facts": list(self.unresolved_facts),
            "human_confirmation": {
                "obtained": self.human_confirmation_obtained,
                "note": (
                    "No genuine human confirmation was obtained in M1.56H5. The "
                    "pre-existing M1.36 B14 human evidence is referenced only for B14 = "
                    "150UB18 / B14 STRINGER; it is not extended to the exterior stair."),
            },
            "fabrication_authority": False,
            "artifacts": dict(self.artifacts) if self.artifacts else None,
        }


def _unresolved_facts() -> tuple[str, ...]:
    return (
        "B14's exact internal stair assignment (main private detail 73 or secondary "
        "private detail 70) has no printed cross-reference; the location is consistent "
        "with the internal ST1 stair zone but identity is not established.",
        "No structural member mark or section for the exterior ST2 stringers was located "
        "on S100/S101/S102/S103/S401; the architectural 250PFC specification stands alone "
        "pending structural design and human review.",
        "C-07.74 does not print the exterior stair's top and bottom levels; no direct "
        "ST2-to-deck level relationship is printed.",
        "No member length, cut angles, end preparations, hole positions or connection "
        "design is printed for either stair; nothing is inferred.",
        "The identity conclusion and all structural visual readings require human review; "
        "no reviewer confirmation exists in this milestone.",
    )


def build_stair_identity_reconciliation_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = H5_RENDER_DPI,
) -> StairIdentityReconciliationReport:
    observations = admit_stair_observations(source_bytes_by_source, dpi=dpi)
    verifications = verify_stair_observations(
        observations, source_bytes_by_source)
    locations = build_stair_locations(observations)
    identity = assess_detail74_vs_b14(locations["ST2"], locations["B14"])
    b14_vs_st1 = assess_b14_vs_st1(locations["B14"], locations["ST1"])
    section_size = assess_section_size_only(
        section="250PFC",
        architectural_observation_id="A3-P57-STRINGERS",
        structural_observation_id="S101-P4-B6-SECTION",
        architectural_context="C-07.74 detail 74 exterior stair stringers",
        structural_context="S101 beam schedule B6",
    )
    return StairIdentityReconciliationReport(
        observations=observations,
        verifications=verifications,
        locations=locations,
        identity_assessments=(identity, b14_vs_st1, section_size),
        section_reconciliation=build_section_reconciliation(identity),
        geometry_comparisons=build_geometry_comparisons(),
        structural_search=build_structural_stair_search(),
        unresolved_facts=_unresolved_facts(),
    )


def write_stair_identity_reconciliation_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    output_dir: str | Path,
    *,
    dpi: int = H5_RENDER_DPI,
) -> dict[str, Path]:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    observations = admit_stair_observations(source_bytes_by_source, dpi=dpi)
    verifications = verify_stair_observations(
        observations, source_bytes_by_source)
    locations = build_stair_locations(observations)
    identity = assess_detail74_vs_b14(locations["ST2"], locations["B14"])
    b14_vs_st1 = assess_b14_vs_st1(locations["B14"], locations["ST1"])
    section_size = assess_section_size_only(
        section="250PFC",
        architectural_observation_id="A3-P57-STRINGERS",
        structural_observation_id="S101-P4-B6-SECTION",
        architectural_context="C-07.74 detail 74 exterior stair stringers",
        structural_context="S101 beam schedule B6",
    )
    files: dict[str, Path] = {}
    for observation in observations:
        data = _source_bytes(source_bytes_by_source, observation.source.source_id)
        _, _, _, crop_png = page_and_crop_image_evidence_with_bytes(
            data,
            observation.source.page_number,
            observation.crop_image.region,
            dpi=dpi,
            reference_prefix=(
                f"{observation.source.source_id}:{observation.source.page_number}:"
                f"{observation.observation_id}"),
            source_id=observation.source.source_id,
        )
        path = directory / f"{observation.observation_id}.png"
        path.write_bytes(crop_png)
        files[observation.observation_id] = path
    report = StairIdentityReconciliationReport(
        observations=observations,
        verifications=verifications,
        locations=locations,
        identity_assessments=(identity, b14_vs_st1, section_size),
        section_reconciliation=build_section_reconciliation(identity),
        geometry_comparisons=build_geometry_comparisons(),
        structural_search=build_structural_stair_search(),
        unresolved_facts=_unresolved_facts(),
        artifacts={key: path.name for key, path in files.items()},
    )
    json_path = directory / "stair_identity_reconciliation_report.json"
    json_path.write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    files["report"] = json_path
    return files
