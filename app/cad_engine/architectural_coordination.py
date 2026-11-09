"""M1.56H3 — REAL ARCHITECTURAL EXTRACTION AND CROSS-DISCIPLINE COORDINATION.

WHAT THIS MODULE IS
===================
A bounded, real-world extension of the M1.56G/H1/H2 evidence architecture.  It reads FOUR
actual Sarsfield architectural sheets (A1 page 8 `AC-02.03` rev C, A1 page 10 `AC-03.01`
rev B, A3 page 8 `C-07.04` rev B, A3 page 57 `C-07.74` rev B), records exact text-layer
`PageObservation`s for the useful coordination facts, and compares the member-section facts
against the EXISTING A006 structural capture/evidence artifacts.

It is not a new evidence framework.  It reuses:

  * the A006 source registry for architectural source identity;
  * `PageObservation`, `FieldSource`, `ObservationSource`, evidence classifications and
    verification from `app.cad_engine.component_evidence`;
  * the existing structural capture/register artifacts under
    `artifacts/a006-design-source-captures/`;
  * the H1 field-family authority policy.

WHAT IS MECHANICALLY VERIFIED, WHAT IS AI, AND WHAT IS HUMAN
============================================================
Architectural observations are EXACT text-layer observations.  They are verified against
the page's own extracted text, the drawing number, the revision text, the page count and
deterministic page/crop hashes.  They are neither AI interpretations nor human
confirmations; their review status is `NOT_REQUIRED` because exact text-layer extraction is
mechanically checkable.

Structural evidence comes from the existing A006 CAPTURE_READING artifacts.  It is
`AI_AWAITING_REVIEW`: no human has confirmed those readings in this milestone.  A
cross-discipline comparison involving such evidence is therefore PENDING/BLOCKED and never
grants fabrication authority.

THE REAL SHEET IDENTITIES (verified against the PDFs)
====================================================
The brief's leads `C-02.03` and `C-03.01` are the architectural sheet numbers WITHOUT the
`A` prefix.  The actual A1 title blocks print `AC-02.03` and `AC-03.01`; this module uses
the actual printed identities.  A3 prints `C-07.04` and `C-07.74`.  All four pages print
revision B except A1 page 8, which prints revision C.

CROSS-DISCIPLINE AUTHORITY
==========================
Architectural drawings are authoritative for architectural intent, setting out, finished
levels, openings, clearances, façade/cladding and architectural steel interfaces.  They are
NOT authoritative for structural member design.  A member section written on an
architectural detail is an architectural REFERENCE, not a structural design requirement.
Structural drawings remain authoritative for structural design.  A cross-discipline
agreement is coordination evidence only; it never independently authorises fabrication.

NO PRODUCTION ACCESS
====================
No database, Supabase, migration, catalogue, deployment, CAD, drawing or fabrication output.
The four source PDFs are read locally and the existing A006 artifacts are read-only.
"""
from __future__ import annotations

import dataclasses
import functools
import io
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
)
from app.cad_engine.component_evidence import (
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    DISCIPLINE_ARCHITECTURAL,
    EXTRACTION_TEXT_LAYER,
    FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
    FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
    FIELD_FAMILY_CLEARANCE,
    FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
    FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_OPENING,
    INTENDED_USE_ARCHITECTURAL_COORDINATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
    OBSERVATION_KIND_TEXT,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    PAGE_RENDER_DPI,
    REVIEW_NOT_REQUIRED,
    VALUE_LENGTH_MM,
    VALUE_LEVEL_M,
    VALUE_STRING,
    FieldSource,
    ObservationSource,
    PageObservation,
    PageObservationVerification,
    TypedObservationValue,
    admit_page_observation,
    assess_observation_authority,
    page_and_crop_image_evidence_with_bytes,
    page_observation_dict,
    verify_page_observation,
)
from app.drawing_reading.source_document import source_document_sha256_of_bytes

__all__ = [
    "ARCHITECTURAL_COORDINATION_SCHEMA",
    "ARCHITECTURAL_COORDINATION_VERSION",
    "A1_SOURCE_ID",
    "A3_SOURCE_ID",
    "A1_DOCUMENT_NAME",
    "A1_DOCUMENT_SHA256",
    "A1_PAGE_COUNT",
    "A3_DOCUMENT_NAME",
    "A3_DOCUMENT_SHA256",
    "A3_PAGE_COUNT",
    "REQUESTED_PROJECT_ID",
    "STRUCTURAL_CAPTURE_PATH",
    "STRUCTURAL_REGISTER_PATH",
    "CROSS_STATUS_AGREES_PENDING_REVIEW",
    "CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT",
    "CROSS_STATUS_CONFLICT",
    "CROSS_STATUS_UNRESOLVED",
    "CROSS_STATUS_NO_COUNTERPART",
    "CROSS_STATUSES",
    "STRUCTURAL_SECTION_CONSISTENT",
    "STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION",
    "STRUCTURAL_SECTION_CAPTURE_CONFLICT",
    "ArchitecturalSheet",
    "ArchitecturalFact",
    "SHEETS",
    "FACTS_BY_SHEET",
    "STRUCTURAL_READING",
    "STRUCTURAL_CORRECTION",
    "StructuralReading",
    "StructuralCorrection",
    "StructuralSectionEvidence",
    "CrossDisciplineComparison",
    "ArchitecturalCoordinationReport",
    "build_architectural_observations",
    "admit_architectural_observations",
    "verify_architectural_observations",
    "load_structural_readings",
    "load_structural_corrections",
    "structural_section_evidence",
    "build_cross_discipline_comparisons",
    "build_architectural_coordination_report",
    "write_architectural_coordination_report",
]

ARCHITECTURAL_COORDINATION_SCHEMA = "steelspec-architectural-coordination-1"
ARCHITECTURAL_COORDINATION_VERSION = "1.0.0"

A1_SOURCE_ID = A1_ARCHITECTURAL_SOURCE_ID
A3_SOURCE_ID = A3_ARCHITECTURAL_SOURCE_ID
_A1 = DEFAULT_SOURCE_REGISTRY.by_id(A1_SOURCE_ID)
_A3 = DEFAULT_SOURCE_REGISTRY.by_id(A3_SOURCE_ID)
assert _A1 is not None and _A3 is not None
A1_DOCUMENT_NAME = _A1.file_name
A1_DOCUMENT_SHA256 = _A1.content_sha256
A1_PAGE_COUNT = _A1.page_count
A3_DOCUMENT_NAME = _A3.file_name
A3_DOCUMENT_SHA256 = _A3.content_sha256
A3_PAGE_COUNT = _A3.page_count

#: The requested production project.  This module never opens a production database; the
#: local structural artifacts carry their own recorded project id, reported separately.
REQUESTED_PROJECT_ID = "7801b2e5-8991-4283-90cf-731fda82c57d"

STRUCTURAL_CAPTURE_PATH = Path(
    "artifacts/a006-design-source-captures/38958_structural_page_extractions.json")
STRUCTURAL_REGISTER_PATH = Path(
    "artifacts/a006-design-source-captures/a006-design-member-register.json")
SOURCE_PDF_NAME = "38958_60 Sarsfield Structural drawings.pdf"

CROSS_STATUS_AGREES_PENDING_REVIEW = "AGREES_PENDING_STRUCTURAL_REVIEW"
CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT = "SECTION_PRESENT_WITH_CAPTURE_CONFLICT"
CROSS_STATUS_CONFLICT = "CONFLICT"
CROSS_STATUS_UNRESOLVED = "UNRESOLVED"
CROSS_STATUS_NO_COUNTERPART = "NO_COUNTERPART"
CROSS_STATUSES = (
    CROSS_STATUS_AGREES_PENDING_REVIEW,
    CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT,
    CROSS_STATUS_CONFLICT,
    CROSS_STATUS_UNRESOLVED,
    CROSS_STATUS_NO_COUNTERPART,
)

STRUCTURAL_SECTION_CONSISTENT = "CONSISTENT"
STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION = \
    "CAPTURE_CONFLICT_WITH_RECORDED_CORRECTION"
STRUCTURAL_SECTION_CAPTURE_CONFLICT = "CAPTURE_CONFLICT"

ARCHITECTURAL_EXTRACTION_VERSION = "text-layer"


@functools.lru_cache(maxsize=1)
def _pypdf_version() -> str:
    try:
        from importlib.metadata import version
        return version("pypdf")
    except Exception:  # noqa: BLE001
        return "unknown"


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _comparable(value: Any) -> str:
    return "".join(ch for ch in str(value).upper() if ch.isalnum())


@dataclasses.dataclass(frozen=True)
class ArchitecturalSheet:
    """One actual architectural sheet identity and its reviewed evidence region."""

    label: str
    source_id: str
    document_name: str
    document_sha256: str
    page_count: int
    drawing_number: str
    revision: str
    page_number: int
    revision_text: str
    region: tuple[float, float, float, float]
    region_reference: str

    def __post_init__(self) -> None:
        for name in ("label", "source_id", "document_name", "drawing_number",
                     "revision", "revision_text", "region_reference"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if not (isinstance(self.page_number, int) and not isinstance(self.page_number, bool)
                and 1 <= self.page_number <= self.page_count):
            raise ValueError("page_number must be a page of the document.")
        if not isinstance(self.region, tuple) or len(self.region) != 4:
            raise ValueError("region must be (x0, y0, x1, y1).")
        x0, y0, x1, y1 = self.region
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError("region must lie inside the unit square.")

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
            "revision_text": self.revision_text,
            "region": list(self.region),
            "region_reference": self.region_reference,
        }


SHEETS: tuple[ArchitecturalSheet, ...] = (
    ArchitecturalSheet(
        label="a1_p8_ac_02_03",
        source_id=A1_SOURCE_ID,
        document_name=A1_DOCUMENT_NAME,
        document_sha256=A1_DOCUMENT_SHA256,
        page_count=A1_PAGE_COUNT,
        drawing_number="AC-02.03",
        revision="C",
        page_number=8,
        revision_text="C construction16/03/18",
        region=(0.30, 0.18, 0.82, 0.82),
        region_reference=(
            "A1 AC-02.03 rev C — lower level plan, proposed: garage/entry levels, "
            "opening setting-out, SE1 steel post and W08 wall/cladding labels."),
    ),
    ArchitecturalSheet(
        label="a1_p10_ac_03_01",
        source_id=A1_SOURCE_ID,
        document_name=A1_DOCUMENT_NAME,
        document_sha256=A1_DOCUMENT_SHA256,
        page_count=A1_PAGE_COUNT,
        drawing_number="AC-03.01",
        revision="B",
        page_number=10,
        revision_text="B 16/03/2018 B construction16/03/18",
        region=(0.03, 0.03, 0.85, 0.85),
        region_reference=(
            "A1 AC-03.01 rev B — north elevation, proposed: entry FFL, opening "
            "alignment note, B01 steel balustrade and W14 panel cladding."),
    ),
    ArchitecturalSheet(
        label="a3_p8_c_07_04",
        source_id=A3_SOURCE_ID,
        document_name=A3_DOCUMENT_NAME,
        document_sha256=A3_DOCUMENT_SHA256,
        page_count=A3_PAGE_COUNT,
        drawing_number="C-07.04",
        revision="B",
        page_number=8,
        revision_text="B 16/03/2018 B construction16/03/18",
        region=(0.25, 0.20, 0.82, 0.68),
        region_reference=(
            "A3 C-07.04 rev B — detail 4: +25,900 FFL, 250UB31, 250PFC lintel "
            "and weatherboard cladding."),
    ),
    ArchitecturalSheet(
        label="a3_p57_c_07_74",
        source_id=A3_SOURCE_ID,
        document_name=A3_DOCUMENT_NAME,
        document_sha256=A3_DOCUMENT_SHA256,
        page_count=A3_PAGE_COUNT,
        drawing_number="C-07.74",
        revision="B",
        page_number=57,
        revision_text="B 16/03/2018 B construction16/03/18",
        region=(0.30, 0.06, 0.85, 0.80),
        region_reference=(
            "A3 C-07.74 rev B — stair section detail 74: 250PFC stringers, "
            "steel flat-bar handrail, 100mm upright spacing and 280mm going."),
    ),
)


@dataclasses.dataclass(frozen=True)
class ArchitecturalFact:
    """One actual visible architectural fact to observe, with its exact source text."""

    observation_id: str
    sheet_label: str
    field_name: str
    field_family: str
    intended_use: str
    value_type: str
    value: Any
    unit: str | None
    text_observation: str
    interpretation: str
    scope_limitation: str | None = None
    evidence_classification: str = CLASS_EXPLICITLY_SUPPORTED

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "sheet_label": self.sheet_label,
            "field_name": self.field_name,
            "field_family": self.field_family,
            "intended_use": self.intended_use,
            "value_type": self.value_type,
            "value": self.value,
            "unit": self.unit,
            "text_observation": self.text_observation,
            "interpretation": self.interpretation,
            "scope_limitation": self.scope_limitation,
            "evidence_classification": self.evidence_classification,
        }


A1_P8_FACTS: tuple[ArchitecturalFact, ...] = (
    ArchitecturalFact(
        "A1-P8-FFL-20.200", "a1_p8_ac_02_03", "lower_level_ffl",
        FIELD_FAMILY_FINISHED_FLOOR_LEVEL, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LEVEL_M, 20.200, "m", "FFL 20.200",
        "The lower-level plan's garage/EXTERIOR annotation prints 'FFL 20.200'.",
    ),
    ArchitecturalFact(
        "A1-P8-FFL-20.560", "a1_p8_ac_02_03", "subfloor_ffl",
        FIELD_FAMILY_FINISHED_FLOOR_LEVEL, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LEVEL_M, 20.560, "m", "FFL 20.560",
        "The lower-level plan's entry/subfloor annotation prints 'FFL 20.560'.",
    ),
    ArchitecturalFact(
        "A1-P8-OPENING-5340", "a1_p8_ac_02_03", "opening_setting_out_dimension",
        FIELD_FAMILY_OPENING, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LENGTH_MM, 5340, "mm", "5,340 opening",
        "The plan's dimension line reads '5,340 opening' beside the lower-level opening.",
        "The dimension is read from the dimension line associated with the 'opening' "
        "label; no separate structural opening schedule is present in the selected sheet.",
        CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    ),
    ArchitecturalFact(
        "A1-P8-SE1", "a1_p8_ac_02_03", "steel_post_reference",
        FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "SE1 - STEEL POST", None, "SE1 - STEEL POST",
        "The plan labels 'SE1 - STEEL POST'.",
        "The label does not state a section, a structural mark or a connection; no "
        "structural member is inferred.",
    ),
    ArchitecturalFact(
        "A1-P8-W08", "a1_p8_ac_02_03", "wall_cladding_interface",
        FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "W08 - CONCRETE BLOCK WALL - CLAD OVER", None,
        "W08 - CONCRETE BLOCK WALL - CLAD OVER",
        "The plan labels the wall as 'W08 - CONCRETE BLOCK WALL - CLAD OVER'.",
        "The label does not state a structural wall mark; no structural wall is inferred.",
    ),
)

A1_P10_FACTS: tuple[ArchitecturalFact, ...] = (
    ArchitecturalFact(
        "A1-P10-FFL-ENTRY-20.560", "a1_p10_ac_03_01", "entry_ffl",
        FIELD_FAMILY_FINISHED_FLOOR_LEVEL, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LEVEL_M, 20.560, "m", "+20,560 FFL ENTRY",
        "The north elevation prints '+20,560 FFL ENTRY'.",
    ),
    ArchitecturalFact(
        "A1-P10-OPENING-ALIGNMENT", "a1_p10_ac_03_01",
        "opening_alignment_requirement",
        FIELD_FAMILY_OPENING, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "Align all window and door openings with full fascia do not trim.",
        None, "Align all window and door openings with full fascia do not trim.",
        "The sheet note requires window and door openings to align with the full fascia "
        "without trimming.",
    ),
    ArchitecturalFact(
        "A1-P10-B01", "a1_p10_ac_03_01", "steel_balustrade_reference",
        FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "B01 - STEEL FLAT BAR BALUSTRADE", None,
        "B01 - STEEL FLAT BAR BALUSTRADE",
        "The north elevation labels 'B01 - STEEL FLAT BAR BALUSTRADE'.",
        "The label states a steel flat-bar balustrade but no structural design or fixing; "
        "none is inferred.",
    ),
    ArchitecturalFact(
        "A1-P10-W14", "a1_p10_ac_03_01", "panel_cladding_interface",
        FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "W14 - PANEL CLADDING", None, "W14 - PANEL CLADDING",
        "The north elevation labels 'W14 - PANEL CLADDING'.",
    ),
)

A3_P8_FACTS: tuple[ArchitecturalFact, ...] = (
    ArchitecturalFact(
        "A3-P8-FFL-25.900", "a3_p8_c_07_04", "master_bedroom_ffl",
        FIELD_FAMILY_FINISHED_FLOOR_LEVEL, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LEVEL_M, 25.900, "m", "+25,900 FFL",
        "Detail 4 prints '+25,900 FFL' at the master bedroom level.",
    ),
    ArchitecturalFact(
        "A3-P8-250UB31", "a3_p8_c_07_04", "living_2_floor_beam_reference",
        FIELD_FAMILY_MEMBER_SECTION,
        INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
        VALUE_STRING, "250UB31", None, "250UB31 shown dashed",
        "Detail 4 notes '250UB31 shown dashed' at the Living 2 floor line; this is an "
        "architectural reference to a structural member, not a structural design.",
        "The architectural detail does not state the member mark, extent or connection; "
        "no structural member identity is inferred.",
    ),
    ArchitecturalFact(
        "A3-P8-250PFC-LINTEL", "a3_p8_c_07_04", "living_2_lintel_reference",
        FIELD_FAMILY_MEMBER_SECTION,
        INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
        VALUE_STRING, "250PFC", None, "250PFC lintel to engineer specification",
        "Detail 4 notes '250PFC lintel to engineer specification'; the architect defers "
        "the lintel design to the engineer.",
        "The architectural detail names a section and defers design to the engineer; it "
        "is not a structural design requirement.",
    ),
    ArchitecturalFact(
        "A3-P8-WEATHERBOARD", "a3_p8_c_07_04", "weatherboard_cladding",
        FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING, "190x18.5mm", None, "weatherboards - 190x18.5mm",
        "Detail 4 labels 'H3.1 pine bevel back weatherboards - 190x18.5mm 158 cover'.",
        "The observation preserves the printed cladding size; it does not establish a "
        "steel interface dimension.",
    ),
)

A3_P57_FACTS: tuple[ArchitecturalFact, ...] = (
    ArchitecturalFact(
        "A3-P57-250PFC-STRINGERS", "a3_p57_c_07_74", "stair_stringer_reference",
        FIELD_FAMILY_MEMBER_SECTION,
        INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
        VALUE_STRING, "250PFC", None, "250PFC stringers",
        "Detail 74 notes '250PFC stringers each side. Toes out. Galv and painted finish.'",
        "The architectural detail names the stringer section but not a structural member "
        "mark or connection; the structural role is not inferred.",
    ),
    ArchitecturalFact(
        "A3-P57-HANDRAIL", "a3_p57_c_07_74", "stair_handrail",
        FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_STRING,
        "60mm x 6mm black powder coated stainless steel flat bar handrail",
        None, "60mm x 6mm black",
        "Detail 74 labels a '60mm x 6mm black powder coated stainless steel flat bar "
        "handrail - 1000mm above stair pitch'.",
        "The handrail is an architectural steel interface; its fixing and structural "
        "support are not stated here.",
    ),
    ArchitecturalFact(
        "A3-P57-SPACING", "a3_p57_c_07_74", "handrail_upright_max_spacing",
        FIELD_FAMILY_CLEARANCE, INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LENGTH_MM, 100, "mm", "spacing 100mm",
        "The handrail note states 'Max spacing 100mm between uprights'.",
    ),
    ArchitecturalFact(
        "A3-P57-GOING", "a3_p57_c_07_74", "stair_going",
        FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
        INTENDED_USE_ARCHITECTURAL_COORDINATION,
        VALUE_LENGTH_MM, 280, "mm", "Going : 280mm",
        "The stair note states 'Going : 280mm'.",
    ),
)

FACTS_BY_SHEET: dict[str, tuple[ArchitecturalFact, ...]] = {
    "a1_p8_ac_02_03": A1_P8_FACTS,
    "a1_p10_ac_03_01": A1_P10_FACTS,
    "a3_p8_c_07_04": A3_P8_FACTS,
    "a3_p57_c_07_74": A3_P57_FACTS,
}


def _sheet(label: str) -> ArchitecturalSheet:
    for sheet in SHEETS:
        if sheet.label == label:
            return sheet
    raise ValueError(f"unknown architectural sheet {label!r}.")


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


def build_architectural_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Build the exact text-layer observations from the four real sheets.

    The page and crop are rendered once per sheet and shared by that sheet's facts.  The
    observations are NOT admitted here; `admit_architectural_observations()` binds them
    to the registered architectural sources.
    """
    observations: list[PageObservation] = []
    for sheet in SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        page_image, crop_image, _, _ = page_and_crop_image_evidence_with_bytes(
            data,
            sheet.page_number,
            sheet.region,
            dpi=dpi,
            reference_prefix=f"{sheet.source_id}:{sheet.page_number}:{sheet.label}",
            source_id=sheet.source_id,
        )
        for fact in FACTS_BY_SHEET[sheet.label]:
            field_source = FieldSource(
                source_id=sheet.source_id,
                document_sha256=sheet.document_sha256,
                drawing_number=sheet.drawing_number,
                page_number=sheet.page_number,
                revision=sheet.revision,
                field=fact.field_name,
                detail_reference=sheet.drawing_number,
                location=sheet.region_reference,
                interpretation=fact.interpretation,
                scope_limitation=fact.scope_limitation,
            )
            observations.append(PageObservation(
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
                extraction_version=f"pypdf-{_pypdf_version()}",
                source=ObservationSource(
                    document_name=sheet.document_name,
                    page_count=sheet.page_count,
                    role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
                    field_source=field_source,
                    view_reference=(
                        f"{sheet.drawing_number} rev {sheet.revision}"),
                    region_reference=sheet.region_reference,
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
                    "Exact text-layer observation from the real registered architectural "
                    "PDF; mechanically verified against the page text, drawing number, "
                    "revision text and deterministic page/crop hashes.",
                    "This is not an AI interpretation and not a human confirmation.",
                    "Architectural authority is field-family-specific; a member section "
                    "written on an architectural detail is a reference, not a structural "
                    "design requirement.",
                ),
            ))
    return tuple(observations)


def admit_architectural_observations(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """Admit every architectural observation against its registered source."""
    return tuple(
        admit_page_observation(observation)
        for observation in build_architectural_observations(
            source_bytes_by_source, dpi=dpi)
    )


def _page_text(
    data: bytes | bytearray, page_number: int,
) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(bytes(data)))
    return " ".join(
        (reader.pages[page_number - 1].extract_text() or "").split())


def _drawing_number_token_on_page(text: str, drawing_number: str) -> bool:
    """Whether the FULL printed drawing number appears as a token.

    This is deliberately stricter than H1's substring check: `C-02.03` is a substring of
    `AC-02.03`, but it is not the sheet's printed identity.  The H3 leads are corrected by
    requiring the exact token.
    """
    tokens = {
        match.group(0).casefold()
        for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9.\-]*", text)
    }
    return drawing_number.casefold() in tokens


def verify_architectural_observations(
    observations: Sequence[PageObservation],
    source_bytes_by_source: Mapping[str, bytes | bytearray],
) -> tuple[PageObservationVerification, ...]:
    """Re-verify each observation against the actual admitted PDF bytes."""
    verifications: list[PageObservationVerification] = []
    for observation in observations:
        data = _source_bytes(
            source_bytes_by_source, observation.source.source_id)
        verification = verify_page_observation(observation, data)
        if verification.status != "VERIFIED":
            raise ValueError(
                f"{observation.observation_id!r} did not verify: {verification.status}: "
                f"{'; '.join(verification.reasons) or 'no reason stated'}")
        text = _page_text(data, observation.source.page_number)
        if not _drawing_number_token_on_page(
                text, observation.source.drawing_number):
            raise ValueError(
                f"{observation.observation_id!r} did not verify: "
                "PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE: the full printed "
                f"drawing number {observation.source.drawing_number!r} does not appear "
                "as a token on the page.")
        verifications.append(verification)
    return tuple(verifications)


# --------------------------------------------------------------------------------------
# Structural evidence — the EXISTING A006 CAPTURE_READING artifacts
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class StructuralReading:
    """One raw AI capture reading for a member section on one structural sheet."""

    mark: str
    section: str
    drawing_number: str
    revision: str
    page_number: int
    citation: str
    confidence: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class StructuralCorrection:
    """One recorded A006 capture correction (not a human review of the page)."""

    mark: str
    drawing_number: str
    revision: str
    page_number: int
    previous_reading: str
    corrected_reading: str
    classification: str
    schedule: str | None

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class StructuralSectionEvidence:
    """What the EXISTING A006 artifacts say about one section, conflicts preserved."""

    section: str
    marks: tuple[str, ...]
    readings: tuple[StructuralReading, ...]
    corrections: tuple[StructuralCorrection, ...]
    status: str
    fabrication_authority: bool = False
    review_status: str = "AI_AWAITING_REVIEW"

    def as_dict(self) -> dict[str, Any]:
        return {
            "section": self.section,
            "marks": list(self.marks),
            "readings": [reading.as_dict() for reading in self.readings],
            "corrections": [
                correction.as_dict() for correction in self.corrections],
            "status": self.status,
            "fabrication_authority": self.fabrication_authority,
            "review_status": self.review_status,
        }


def load_structural_readings(
    path: str | Path = STRUCTURAL_CAPTURE_PATH,
) -> tuple[StructuralReading, ...]:
    """Read the existing structural capture artifact; writes nothing."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"the structural capture artifact is absent: {source}")
    pages = json.loads(source.read_text(encoding="utf-8"))
    readings: list[StructuralReading] = []
    for page in pages:
        drawing = page.get("drawing_number")
        revision = page.get("revision")
        page_number = page.get("page_number")
        if drawing not in ("S101", "S102", "S103", "S401"):
            continue
        for member in page.get("raw_members") or ():
            mark = member.get("mark")
            section = member.get("section")
            if _text(mark) is None or _text(section) is None:
                continue
            readings.append(StructuralReading(
                mark=str(mark),
                section=str(section),
                drawing_number=str(drawing),
                revision=str(revision),
                page_number=int(page_number),
                citation=(
                    f"{SOURCE_PDF_NAME} {drawing} page {page_number} rev {revision}"),
                confidence=(
                    int(member["confidence"])
                    if isinstance(member.get("confidence"), int)
                    and not isinstance(member.get("confidence"), bool) else None),
            ))
    return tuple(readings)


def load_structural_corrections(
    path: str | Path = STRUCTURAL_REGISTER_PATH,
) -> tuple[StructuralCorrection, ...]:
    """Read the existing A006 capture-correction records; writes nothing."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"the structural register artifact is absent: {source}")
    payload = json.loads(source.read_text(encoding="utf-8"))
    corrections: list[StructuralCorrection] = []
    for item in payload.get("capture_corrections") or ():
        corrections.append(StructuralCorrection(
            mark=str(item.get("mark")),
            drawing_number=str(item.get("drawing_number")),
            revision=str(item.get("revision")),
            page_number=int(item.get("page_number")),
            previous_reading=str(item.get("previous_reading")),
            corrected_reading=str(item.get("corrected_reading")),
            classification=str(item.get("classification")),
            schedule=(str(item["schedule"]) if item.get("schedule") else None),
        ))
    return tuple(corrections)


def structural_section_evidence(
    section: str,
    *,
    readings: Sequence[StructuralReading] | None = None,
    corrections: Sequence[StructuralCorrection] | None = None,
) -> StructuralSectionEvidence:
    """Assemble the existing evidence for ONE section, preserving every conflict.

    A mark with a recorded correction to this section is included even when its raw
    reading differs, because the raw reading is the conflict that must remain visible.
    """
    all_readings = tuple(readings) if readings is not None else load_structural_readings()
    all_corrections = (
        tuple(corrections) if corrections is not None else load_structural_corrections())
    target = _comparable(section)
    corrected_marks = {
        correction.mark for correction in all_corrections
        if _comparable(correction.corrected_reading) == target
    }
    relevant_marks = {
        reading.mark for reading in all_readings
        if _comparable(reading.section) == target
    } | corrected_marks
    relevant_readings = tuple(
        reading for reading in all_readings if reading.mark in relevant_marks)
    relevant_corrections = tuple(
        correction for correction in all_corrections
        if correction.mark in relevant_marks
        and (_comparable(correction.previous_reading) == target
             or _comparable(correction.corrected_reading) == target))
    conflicting = [
        reading for reading in relevant_readings
        if _comparable(reading.section) != target
    ]
    if conflicting and relevant_corrections:
        status = STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION
    elif conflicting:
        status = STRUCTURAL_SECTION_CAPTURE_CONFLICT
    else:
        status = STRUCTURAL_SECTION_CONSISTENT
    return StructuralSectionEvidence(
        section=section,
        marks=tuple(sorted(relevant_marks)),
        readings=relevant_readings,
        corrections=relevant_corrections,
        status=status,
    )


# --------------------------------------------------------------------------------------
# Cross-discipline comparisons
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class CrossDisciplineComparison:
    """One architectural observation compared with the existing structural evidence.

    Every result preserves both sides.  No result grants fabrication authority: a
    cross-discipline agreement is coordination evidence only, and an AI-pending
    structural reading keeps the comparison blocked.
    """

    comparison_id: str
    field_name: str
    field_family: str
    architectural_observation_id: str
    architectural_value: str
    architectural_citation: str
    architectural_verification_status: str
    structural_evidence: Mapping[str, Any] | None
    structural_value: str | None
    status: str
    blocked: bool
    fabrication_authority: bool
    reasons: tuple[str, ...]
    scope_limitation: str

    def __post_init__(self) -> None:
        if self.status not in CROSS_STATUSES:
            raise ValueError(f"unknown cross-discipline status {self.status!r}.")
        if self.fabrication_authority:
            raise ValueError(
                "cross-discipline evidence is coordination only and cannot authorise "
                "fabrication.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "comparison_id": self.comparison_id,
            "field_name": self.field_name,
            "field_family": self.field_family,
            "architectural_observation_id": self.architectural_observation_id,
            "architectural_value": self.architectural_value,
            "architectural_citation": self.architectural_citation,
            "architectural_verification_status":
                self.architectural_verification_status,
            "structural_evidence": (
                dict(self.structural_evidence)
                if self.structural_evidence is not None else None),
            "structural_value": self.structural_value,
            "status": self.status,
            "blocked": self.blocked,
            "fabrication_authority": self.fabrication_authority,
            "reasons": list(self.reasons),
            "scope_limitation": self.scope_limitation,
        }


def _architectural_citation(observation: PageObservation) -> str:
    source = observation.source
    return (
        f"{source.document_name} {source.drawing_number} page {source.page_number} "
        f"rev {source.revision} detail/location {source.detail_reference or source.region_reference}")


def _section_comparison(
    observation: PageObservation,
    verification: PageObservationVerification,
    evidence: StructuralSectionEvidence,
) -> CrossDisciplineComparison:
    architectural_value = str(observation.observed_value.value)
    target = _comparable(architectural_value)
    raw_conflicts = [
        reading for reading in evidence.readings
        if _comparable(reading.section) != target
    ]
    if _comparable(evidence.section) != target:
        status = CROSS_STATUS_CONFLICT
        blocked = True
        reasons = (
            f"the architectural detail states {architectural_value!r}; the structural "
            f"evidence is for section {evidence.section!r}. Both are preserved; no winner "
            "is selected.",)
    elif evidence.status == STRUCTURAL_SECTION_CONSISTENT:
        status = CROSS_STATUS_AGREES_PENDING_REVIEW
        blocked = True
        reasons = (
            f"the architectural detail references {architectural_value!r} and the "
            "structural capture readings for the same section agree; the structural "
            "readings are AI CAPTURE_READING values awaiting human review, so the "
            "agreement is coordination evidence only.",)
    elif evidence.status == \
            STRUCTURAL_SECTION_CAPTURE_CONFLICT_WITH_CORRECTION:
        status = CROSS_STATUS_SECTION_PRESENT_WITH_CAPTURE_CONFLICT
        blocked = True
        conflicts = "; ".join(
            f"{reading.mark} {reading.drawing_number} p{reading.page_number} reads "
            f"{reading.section!r}" for reading in raw_conflicts)
        corrections = "; ".join(
            f"{correction.mark} {correction.drawing_number} p{correction.page_number}: "
            f"{correction.previous_reading!r} -> {correction.corrected_reading!r} "
            f"({correction.classification})" for correction in evidence.corrections)
        reasons = (
            f"the architectural detail references {architectural_value!r}; the structural "
            f"section is present, but raw capture readings conflict: {conflicts or 'none'}. "
            f"Recorded corrections: {corrections or 'none'}. The corrections are not a "
            "human review of the structural page; both sides remain preserved and the "
            "coordination is blocked.",)
    else:
        status = CROSS_STATUS_UNRESOLVED
        blocked = True
        reasons = (
            f"the architectural detail references {architectural_value!r}; the existing "
            "structural capture readings conflict and no recorded correction resolves "
            "them. The comparison remains unresolved.",)
    return CrossDisciplineComparison(
        comparison_id=f"CROSS-{observation.observation_id}",
        field_name=observation.field_name,
        field_family=observation.field_family,
        architectural_observation_id=observation.observation_id,
        architectural_value=architectural_value,
        architectural_citation=_architectural_citation(observation),
        architectural_verification_status=verification.status,
        structural_evidence=evidence.as_dict(),
        structural_value=evidence.section,
        status=status,
        blocked=blocked,
        fabrication_authority=False,
        reasons=reasons,
        scope_limitation=(
            observation.scope_limitation
            or "The architectural detail may reference a structural section, but it does "
            "not establish member identity, extent or connection."),
    )


def _level_comparison(
    observation: PageObservation,
    verification: PageObservationVerification,
    *,
    structural_drawing: str,
    structural_context: str,
) -> CrossDisciplineComparison:
    return CrossDisciplineComparison(
        comparison_id=f"CROSS-{observation.observation_id}",
        field_name=observation.field_name,
        field_family=observation.field_family,
        architectural_observation_id=observation.observation_id,
        architectural_value=str(observation.observed_value.value),
        architectural_citation=_architectural_citation(observation),
        architectural_verification_status=verification.status,
        structural_evidence={
            "drawing_number": structural_drawing,
            "level_context": structural_context,
            "review_status": "AI_AWAITING_REVIEW",
            "numeric_level": None,
        },
        structural_value=None,
        status=CROSS_STATUS_UNRESOLVED,
        blocked=True,
        fabrication_authority=False,
        reasons=(
            f"{structural_drawing} names the level context {structural_context!r}, but "
            "the existing structural evidence states no numeric finished-floor level; a "
            "numeric comparison is not possible without reading/reviewing the structural "
            "sheet.",),
        scope_limitation=(
            "The architectural FFL is exact text-layer evidence. The structural drawing "
            "provides a plan context only; no numeric structural level is asserted."),
    )


def _no_counterpart(
    observation: PageObservation,
    verification: PageObservationVerification,
) -> CrossDisciplineComparison:
    return CrossDisciplineComparison(
        comparison_id=f"CROSS-{observation.observation_id}",
        field_name=observation.field_name,
        field_family=observation.field_family,
        architectural_observation_id=observation.observation_id,
        architectural_value=str(observation.observed_value.value),
        architectural_citation=_architectural_citation(observation),
        architectural_verification_status=verification.status,
        structural_evidence=None,
        structural_value=None,
        status=CROSS_STATUS_NO_COUNTERPART,
        blocked=True,
        fabrication_authority=False,
        reasons=(
            "no comparable structural evidence for this architectural field was found in "
            "the existing S101/S102/S103/S401 artifacts; it is not inferred.",),
        scope_limitation=(
            observation.scope_limitation
            or "An absent structural counterpart is not evidence that the architectural "
            "field is wrong; it is an unresolved coordination item."),
    )


def build_cross_discipline_comparisons(
    observations: Sequence[PageObservation],
    verifications: Sequence[PageObservationVerification],
    *,
    structural_sections: Mapping[str, StructuralSectionEvidence] | None = None,
) -> tuple[CrossDisciplineComparison, ...]:
    """Compare each architectural observation with the existing structural evidence."""
    by_id = {verification.status for verification in verifications}
    if len(by_id) != 1:
        raise ValueError("all architectural observations must share a verification set.")
    verification_by_id = {
        observation.observation_id: verification
        for observation, verification in zip(observations, verifications)
    }
    sections = (
        dict(structural_sections) if structural_sections is not None
        else {
            value: structural_section_evidence(value)
            for value in ("250UB31", "250PFC")
        })
    comparisons: list[CrossDisciplineComparison] = []
    for observation in observations:
        verification = verification_by_id[observation.observation_id]
        if observation.field_family == FIELD_FAMILY_MEMBER_SECTION:
            evidence = sections.get(str(observation.observed_value.value))
            if evidence is not None:
                comparisons.append(
                    _section_comparison(observation, verification, evidence))
                continue
        if observation.field_family == FIELD_FAMILY_FINISHED_FLOOR_LEVEL \
                and _comparable(observation.observed_value.value) == _comparable(25.900):
            comparisons.append(_level_comparison(
                observation, verification,
                structural_drawing="S102",
                structural_context="UPPER LEVEL FLOOR & LOW ROOF PLAN",
            ))
            continue
        comparisons.append(_no_counterpart(observation, verification))
    return tuple(comparisons)


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class ArchitecturalCoordinationReport:
    """The local H3 report: sources, observations, structural evidence and comparisons."""

    observations: tuple[PageObservation, ...]
    verifications: tuple[PageObservationVerification, ...]
    comparisons: tuple[CrossDisciplineComparison, ...]
    structural_sections: Mapping[str, StructuralSectionEvidence]
    structural_artifact_project_id: str | None = None
    artifacts: Mapping[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": ARCHITECTURAL_COORDINATION_SCHEMA,
            "version": ARCHITECTURAL_COORDINATION_VERSION,
            "requested_project_id": REQUESTED_PROJECT_ID,
            "structural_artifact_project_id": self.structural_artifact_project_id,
            "statement": (
                "Real architectural text-layer observations from A1/A3. Structural "
                "evidence is the existing A006 CAPTURE_READING artifact, which is "
                "AI_AWAITING_REVIEW. No human confirmation exists. Cross-discipline "
                "comparisons are coordination only and never authorise fabrication."
            ),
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
            ],
            "sheets": [
                {
                    **sheet.as_dict(),
                    "page_image": next(
                        observation.page_image.as_dict()
                        for observation in self.observations
                        if observation.source.source_id == sheet.source_id
                        and observation.source.page_number == sheet.page_number),
                    "crop_image": next(
                        observation.crop_image.as_dict()
                        for observation in self.observations
                        if observation.source.source_id == sheet.source_id
                        and observation.source.page_number == sheet.page_number),
                }
                for sheet in SHEETS
                if any(
                    observation.source.source_id == sheet.source_id
                    and observation.source.page_number == sheet.page_number
                    for observation in self.observations)
            ],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(
                    self.observations, self.verifications)
            ],
            "structural_sections": {
                section: evidence.as_dict()
                for section, evidence in self.structural_sections.items()
            },
            "comparisons": [comparison.as_dict() for comparison in self.comparisons],
            "blocked_comparisons": [
                comparison.comparison_id
                for comparison in self.comparisons if comparison.blocked
            ],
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


def build_architectural_coordination_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    *,
    dpi: int = PAGE_RENDER_DPI,
    structural_capture_path: str | Path = STRUCTURAL_CAPTURE_PATH,
    structural_register_path: str | Path = STRUCTURAL_REGISTER_PATH,
) -> ArchitecturalCoordinationReport:
    """Build the real H3 report.  No writes; the caller may serialize it."""
    observations = admit_architectural_observations(
        source_bytes_by_source, dpi=dpi)
    verifications = verify_architectural_observations(
        observations, source_bytes_by_source)
    readings = load_structural_readings(structural_capture_path)
    corrections = load_structural_corrections(structural_register_path)
    sections = {
        value: structural_section_evidence(
            value, readings=readings, corrections=corrections)
        for value in ("250UB31", "250PFC")
    }
    comparisons = build_cross_discipline_comparisons(
        observations, verifications, structural_sections=sections)
    return ArchitecturalCoordinationReport(
        observations=observations,
        verifications=verifications,
        comparisons=comparisons,
        structural_sections=sections,
        structural_artifact_project_id=_structural_artifact_project_id(
            structural_register_path),
    )


def write_architectural_coordination_report(
    source_bytes_by_source: Mapping[str, bytes | bytearray],
    output_dir: str | Path,
    *,
    dpi: int = PAGE_RENDER_DPI,
    structural_capture_path: str | Path = STRUCTURAL_CAPTURE_PATH,
    structural_register_path: str | Path = STRUCTURAL_REGISTER_PATH,
) -> dict[str, Path]:
    """Write the H3 report JSON and the four real review crops into `output_dir`."""
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    observations = admit_architectural_observations(
        source_bytes_by_source, dpi=dpi)
    verifications = verify_architectural_observations(
        observations, source_bytes_by_source)
    readings = load_structural_readings(structural_capture_path)
    corrections = load_structural_corrections(structural_register_path)
    sections = {
        value: structural_section_evidence(
            value, readings=readings, corrections=corrections)
        for value in ("250UB31", "250PFC")
    }
    comparisons = build_cross_discipline_comparisons(
        observations, verifications, structural_sections=sections)
    files: dict[str, Path] = {}
    for sheet in SHEETS:
        data = _source_bytes(source_bytes_by_source, sheet.source_id)
        _, crop, _, crop_png = page_and_crop_image_evidence_with_bytes(
            data, sheet.page_number, sheet.region, dpi=dpi,
            reference_prefix=f"{sheet.source_id}:{sheet.page_number}:{sheet.label}",
            source_id=sheet.source_id)
        path = directory / f"{sheet.label}.png"
        path.write_bytes(crop_png)
        files[sheet.label] = path
    report = ArchitecturalCoordinationReport(
        observations=observations,
        verifications=verifications,
        comparisons=comparisons,
        structural_sections=sections,
        structural_artifact_project_id=_structural_artifact_project_id(
            structural_register_path),
        artifacts={sheet.label: path.name for sheet, path in zip(SHEETS, files.values())},
    )
    json_path = directory / "architectural_coordination_report.json"
    json_path.write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    files["report"] = json_path
    return files
