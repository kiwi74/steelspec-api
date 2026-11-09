"""M1.56G — OPERATIONAL SOURCE ADMISSION AND IMMUTABLE EVIDENCE PROVENANCE.

WHAT THIS MODULE IS
===================
One typed, versioned record of the evidence for ONE fabricated steel component, and four
SEPARATE, fail-closed gates over it:

    A. the evidence record is structurally valid, admitted and traceable;
    B. the component GEOMETRY is sufficiently specified for a solid;
    C. a REVIEW/detail drawing may be generated;
    D. a FABRICATION-READY drawing may be generated.

A, B and C never imply D.  D32/S102 is structurally valid (A), geometrically insufficient
(B), reviewable as an incomplete detail (C), and REFUSED for fabrication (D).

THE M1.56F AUDIT CORRECTIONS
============================
M1.56F found that the first foundation could be promoted by relabelling a synthetic record,
that a synthetic hash satisfied the only source check, that supported fields could have no
provenance, that approval was a self-declared string, that a fabrication mark was not
required, and that an empty weld tuple was accepted as a no-weld instruction.  This module
closes those bypasses:

  * OPERATIONAL ELIGIBILITY IS ADMISSION, NOT A LABEL.  A `ComponentEvidence` has no
    free `evidence_scope` field.  It carries either an `OperationalSourceAdmission` or a
    `SyntheticFixtureAdmission`; the scope is a property derived from that admission.
    Both admission objects are token-bound and can only be created by this module's
    admission functions.  A synthetic record can never be relabelled operational.

  * SOURCE ADMISSION IS THE EXISTING A006 REGISTRY.  `admit_component_source()` submits the
    component's source identity to `app.cad_engine.a006_source_registry`:
    the registered source id, the actual document SHA-256, the document page count and the
    DESIGN_GENERATION purpose must all pass, and the role must be DESIGN_STRUCTURAL.  A
    correctly formatted hash is not proof; only a registered hash is.  Comparison-only
    sources, architectural sources, unregistered sources and fabricated hashes are refused.

  * EVERY SUPPORTED FIELD CARRIES A STRUCTURED `FieldSource` naming the admitted document,
    drawing, page, revision, detail/location, the field it supports, and any interpretation
    or scope limitation.  A supported field with no provenance fails Gate A.

  * APPROVAL IS STRUCTURED EVIDENCE.  `ApprovalEvidence` carries the approver identity,
    role/authority, date, reference/document, scope and a traceable source address.  Gate D
    never accepts the legacy `approval_status` string as evidence.

  * FABRICATION IDENTITY IS REQUIRED.  Gate D requires either a sourced
    `source_fabrication_mark` or an explicitly approved SteelSpec component mark.  The
    internal `component_id` is never treated as a source fabrication mark.

  * WELD STATUS IS EXPLICIT.  `WeldEvidence` is either a sourced weld requirement or a
    sourced `NO_WELD_CONFIRMED` statement.  An absent weld call-out is not a no-weld
    instruction and Gate D refuses it.

  * INCOMPLETE REVIEWS LIST EVERY MISSING FACT.  `write_review_artifact()` includes the
    missing/unresolved list whenever Gate D refuses — including when Gate B passes — and
    the exact banner `NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE` is drawn as
    a prominent warning banner by the existing component renderer's new optional
    `warning_banner` parameter.

RESIDUAL LIMITATIONS
====================
The source registry carries document-level identity (source id, SHA-256, byte size, page
count, role).  It does not carry sheet-level text or a detail registry.  Admission therefore
verifies the document identity/role and that the stated page is within the registered page
count; it does not re-read the page to prove that a detail reference is printed there.  Every
supported field must name the same admitted document and a stated drawing/page/revision/
detail, so the record is traceable, but sheet-content re-verification remains a separate
capability.  Approval sources are structurally traceable but are not required to be in the
design-source registry; an approval-document registry is a later capability.

D32 IS NOT APPROVED
===================
`d32_evidence()` admits the registered structural source and records only the admitted D32
facts.  Steel grade, physical quantity, hole diameter, confirmed cleat hole coordinates,
weld evidence, approval evidence and a fabrication mark remain unknown.  D32 is not
engineering approval and must remain fabrication-refused.

STDLIB ONLY AT IMPORT
=====================
The contract and gates import only the standard library plus the stdlib-only source-address,
source-registry and source-document modules.  CadQuery, pypdf, pdf2image and the drawing
package are imported inside the render/verification functions.

M1.56H1 — THE SHARED PAGE-OBSERVATION FOUNDATION
=================================================
This module now also carries ONE page-level evidence contract for BOTH disciplines.  A
`PageObservation` is not a second component framework and it is not an architectural-only
framework: it extends the M1.56G vocabulary (FieldSource, EvidenceValue classifications,
source admission, synthetic isolation, structured review and fingerprint binding) to the
observation of ONE field on ONE admitted page.

The rules that matter here:

  * A bare `FieldSource` address is NOT a field value.  Verification needs the admitted PDF
    bytes; the source SHA-256, the page image and the crop are re-derived from those bytes.
  * The page image and the crop are deterministic renders.  Their hashes are checked against
    a re-render using the recorded renderer identity/version and DPI; a renderer mismatch
    fails closed rather than comparing pixels from a different rasteriser.
  * EXACT text-layer observations are verified against the document's own extracted text.
    Visual observations require a HUMAN_CONFIRMED reviewer record; AI extraction awaiting
    review never becomes human-confirmed evidence.
  * A conflict or ambiguity stays unresolved.  It never satisfies an authority gate.
  * Authority is a FIELD-FAMILY and INTENDED-USE policy, not "structural drawings always
    win".  An architectural observation can never satisfy structural fabrication authority,
    and a structural observation can never silently override an architectural requirement.

The contract is deliberately narrow: H1 establishes the shared foundation and its adversarial
tests.  Full architectural extraction, cross-discipline comparison and production-package
integration remain H2/H3 work.  Real verification is demonstrated only where the actual
registered source PDF is available; a fixture can exercise mechanics but is never reported as
real-world evidence verification.
"""
from __future__ import annotations

import dataclasses
import datetime
import functools
import hashlib
import io
import json
import math
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_source_registry import (
    A1_ARCHITECTURAL_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    PURPOSE_DESIGN_GENERATION,
    SOURCE_ROLE_DESIGN_ARCHITECTURAL,
    SOURCE_ROLE_DESIGN_STRUCTURAL,
    SOURCE_ROLES,
    ObservedSource,
    classify_source,
)
from app.cad_engine.source_address import SourceAddress
from app.drawing_reading.source_document import source_document_sha256_of_bytes

__all__ = [
    "COMPONENT_EVIDENCE_SCHEMA",
    "COMPONENT_EVIDENCE_VERSION",
    "COMPONENT_REVIEW_SCHEMA",
    "EVIDENCE_SCOPES",
    "EVIDENCE_SCOPE_OPERATIONAL",
    "EVIDENCE_SCOPE_SYNTHETIC_FIXTURE",
    "EVIDENCE_SCOPE_UNADMITTED",
    "EVIDENCE_CLASSIFICATIONS",
    "CLASS_EXPLICITLY_SUPPORTED",
    "CLASS_SUPPORTED_WITH_SCOPE_LIMITATION",
    "CLASS_AMBIGUOUS_OR_CONFLICTED",
    "CLASS_NOT_STATED",
    "CLASS_REQUIRES_ENGINEER_CONFIRMATION",
    "STATED_CLASSIFICATIONS",
    "COMPONENT_KINDS",
    "APPROVAL_STATUSES",
    "APPROVAL_NOT_APPROVED",
    "APPROVAL_REVIEW_REQUIRED",
    "APPROVAL_APPROVED_FOR_FABRICATION",
    "WELD_STATUS_REQUIRED",
    "WELD_STATUS_NO_WELD_CONFIRMED",
    "WELD_STATUSES",
    "GATE_A_VALID",
    "GATE_A_INVALID",
    "GATE_B_SUFFICIENT",
    "GATE_B_INSUFFICIENT",
    "GATE_C_REVIEW_ALLOWED",
    "GATE_C_REVIEW_ALLOWED_INCOMPLETE",
    "GATE_C_REVIEW_REFUSED",
    "GATE_D_FABRICATION_READY",
    "GATE_D_FABRICATION_READY_SYNTHETIC_FIXTURE",
    "GATE_D_FABRICATION_REFUSED",
    "COMPONENT_REFUSED_SOURCE_NOT_ADMITTED",
    "COMPONENT_REFUSED_SOURCE_UNREGISTERED",
    "COMPONENT_REFUSED_SOURCE_HASH_INVALID",
    "COMPONENT_REFUSED_SOURCE_HASH_MISMATCH",
    "COMPONENT_REFUSED_SOURCE_PAGE_COUNT",
    "COMPONENT_REFUSED_SOURCE_ROLE",
    "COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING",
    "COMPONENT_REFUSED_SCHEMA_INVALID",
    "COMPONENT_REFUSED_IDENTITY_INVALID",
    "COMPONENT_REFUSED_ADMISSION_INVALID",
    "COMPONENT_REFUSED_RECORD_CHANGED",
    "COMPONENT_REFUSED_ALREADY_ADMITTED",
    "COMPONENT_REFUSED_CLASSIFICATION_INVALID",
    "COMPONENT_REFUSED_PROVENANCE_MISSING",
    "COMPONENT_REFUSED_PROVENANCE_MISMATCH",
    "COMPONENT_REFUSED_SCOPE_LIMITATION",
    "COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED",
    "COMPONENT_REFUSED_OUTLINE_MISSING",
    "COMPONENT_REFUSED_OUTLINE_INVALID",
    "COMPONENT_REFUSED_HOLE_COUNT_MISSING",
    "COMPONENT_REFUSED_HOLE_DIAMETER_MISSING",
    "COMPONENT_REFUSED_HOLE_CENTRES_MISSING",
    "COMPONENT_REFUSED_HOLE_COUNT_MISMATCH",
    "COMPONENT_REFUSED_HOLE_OUTSIDE_PLATE",
    "COMPONENT_REFUSED_HOLE_OVERLAP",
    "COMPONENT_REFUSED_MATERIAL_GRADE_MISSING",
    "COMPONENT_REFUSED_QUANTITY_MISSING",
    "COMPONENT_REFUSED_BOLT_SPEC_INVALID",
    "COMPONENT_REFUSED_WELD_EVIDENCE_MISSING",
    "COMPONENT_REFUSED_WELD_PROVENANCE_MISSING",
    "COMPONENT_REFUSED_APPROVAL_MISSING",
    "COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING",
    "COMPONENT_REFUSED_FABRICATION_MARK_MISSING",
    "COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE",
    "COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL",
    "COMPONENT_REFUSED_FABRICATION_NOT_READY",
    "COMPONENT_REFUSED_REVIEW_NOT_ALLOWED",
    "COMPONENT_REVIEW_STATEMENT",
    "ComponentEvidenceRefused",
    "FieldSource",
    "EvidenceValue",
    "ComponentIdentity",
    "ComponentSource",
    "ApprovalEvidence",
    "WeldEvidence",
    "OperationalSourceAdmission",
    "SyntheticFixtureAdmission",
    "SourceAdmissionResult",
    "MissingEvidence",
    "GateResult",
    "ComponentEvidence",
    "d32_evidence",
    "admit_component_source",
    "admit_operational_record",
    "as_synthetic_fixture",
    "record_fingerprint",
    "missing_evidence",
    "validate_evidence",
    "assess_geometry",
    "assess_review_drawing",
    "assess_fabrication_ready",
    "require_operational_fabrication_ready",
    "component_evidence_dict",
    "review_record",
    "write_review_record",
    "write_review_artifact",
    # M1.56H1 — shared page observation foundation.
    "PAGE_OBSERVATION_SCHEMA",
    "PAGE_OBSERVATION_VERSION",
    "PAGE_OBSERVATION_VALID",
    "PAGE_OBSERVATION_INVALID",
    "DISCIPLINE_STRUCTURAL",
    "DISCIPLINE_ARCHITECTURAL",
    "DISCIPLINES",
    "OBSERVATION_KIND_TEXT",
    "OBSERVATION_KIND_VISUAL",
    "OBSERVATION_KINDS",
    "EXTRACTION_TEXT_LAYER",
    "EXTRACTION_VISION_MODEL",
    "EXTRACTION_HUMAN_VISUAL",
    "EXTRACTION_DIMENSION_DERIVED",
    "EXTRACTION_RECORDED_SOURCE",
    "EXTRACTION_METHODS",
    "FIELD_FAMILY_MEMBER_SECTION",
    "FIELD_FAMILY_STEEL_GRADE",
    "FIELD_FAMILY_STRUCTURAL_CONNECTION",
    "FIELD_FAMILY_BOLT",
    "FIELD_FAMILY_WELD",
    "FIELD_FAMILY_PLATE",
    "FIELD_FAMILY_CONNECTION_GEOMETRY",
    "FIELD_FAMILY_MEMBER_IDENTITY",
    "FIELD_FAMILY_STRUCTURAL_LEVEL",
    "FIELD_FAMILY_SHEET_IDENTITY",
    "FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE",
    "FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT",
    "FIELD_FAMILY_FINISHED_FLOOR_LEVEL",
    "FIELD_FAMILY_ARCHITECTURAL_DIMENSION",
    "FIELD_FAMILY_OPENING",
    "FIELD_FAMILY_PENETRATION",
    "FIELD_FAMILY_CLEARANCE",
    "FIELD_FAMILY_FACADE_CLADDING_INTERFACE",
    "FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE",
    "FIELD_FAMILIES",
    "STRUCTURAL_FIELD_FAMILIES",
    "ARCHITECTURAL_FIELD_FAMILIES",
    "INTENDED_USE_STRUCTURAL_DESIGN",
    "INTENDED_USE_STRUCTURAL_FABRICATION",
    "INTENDED_USE_ARCHITECTURAL_COORDINATION",
    "INTENDED_USE_CROSS_DISCIPLINE_COORDINATION",
    "INTENDED_USES",
    "CROSS_DISCIPLINE_TOPICS",
    "REVIEW_NOT_REQUIRED",
    "REVIEW_REQUIRED",
    "REVIEW_AI_AWAITING_REVIEW",
    "REVIEW_HUMAN_CONFIRMED",
    "REVIEW_HUMAN_REJECTED",
    "REVIEW_STATUSES",
    "CONFIRMATION_HUMAN_REVIEW",
    "CONFIRMATION_METHODS",
    "COMPARISON_NOT_COMPARED",
    "COMPARISON_AGREES",
    "COMPARISON_CONFLICTS",
    "COMPARISON_UNRESOLVED",
    "COMPARISON_STATUSES",
    "CONFLICT_NONE",
    "CONFLICT_PRESENT",
    "CONFLICT_UNRESOLVED",
    "CONFLICT_STATUSES",
    "IMAGE_ROLE_PAGE",
    "IMAGE_ROLE_CROP",
    "IMAGE_ROLES",
    "VALUE_STRING",
    "VALUE_NUMBER",
    "VALUE_LENGTH_MM",
    "VALUE_LEVEL_M",
    "VALUE_INTEGER",
    "VALUE_BOOLEAN",
    "VALUE_ABSENT",
    "VALUE_TYPES",
    "AUTHORITY_GRANTED",
    "AUTHORITY_COORDINATION_ONLY",
    "AUTHORITY_REFUSED",
    "AUTHORITY_UNVERIFIED",
    "AUTHORITY_POLICY_REVIEW_REQUIRED",
    "AUTHORITY_STATUSES",
    "AUTHORITY_SCOPE_STRUCTURAL_DESIGN",
    "AUTHORITY_SCOPE_STRUCTURAL_FABRICATION",
    "AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION",
    "AUTHORITY_SCOPE_COORDINATION_ONLY",
    "AUTHORITY_SCOPES",
    "PAGE_VERIFICATION_VERIFIED",
    "PAGE_VERIFICATION_SYNTHETIC_VERIFIED",
    "PAGE_VERIFICATION_AWAITING_REVIEW",
    "PAGE_VERIFICATION_UNRESOLVED",
    "PAGE_VERIFICATION_REFUSED",
    "PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID",
    "PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID",
    "PAGE_OBSERVATION_REFUSED_RECORD_CHANGED",
    "PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED",
    "PAGE_OBSERVATION_REFUSED_SOURCE_ROLE",
    "PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_FIELD_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_CLASSIFICATION_INVALID",
    "PAGE_OBSERVATION_REFUSED_VALUE_INVALID",
    "PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING",
    "PAGE_OBSERVATION_REFUSED_REVIEW_STATUS",
    "PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION",
    "PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN",
    "PAGE_OBSERVATION_REFUSED_CONFLICT",
    "PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_RENDER_SPEC",
    "PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH",
    "PAGE_OBSERVATION_REFUSED_TEXT_LAYER_UNAVAILABLE",
    "PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE",
    "PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE",
    "PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION",
    "PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW",
    "PAGE_OBSERVATION_REFUSED_UNRESOLVED",
    "PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL",
    "PAGE_OBSERVATION_REFUSED_PAGE_ROTATION",
    "PAGE_OBSERVATION_REFUSED_RENDER_FAILED",
    "PAGE_OBSERVATION_REFUSED_NOT_VERIFIED",
    "PAGE_REVIEW_SCHEMA",
    "PageObservationRefused",
    "TypedObservationValue",
    "DimensionLink",
    "DimensionChain",
    "RenderSpec",
    "ImageEvidence",
    "ObservationSource",
    "ReviewerConfirmation",
    "PageObservationAdmission",
    "PageObservation",
    "PageObservationVerification",
    "FieldAuthorityPolicy",
    "FieldAuthority",
    "FIELD_FAMILY_AUTHORITY",
    "field_authority_policy",
    "observation_fingerprint",
    "admit_page_observation",
    "as_synthetic_page_observation",
    "validate_page_observation",
    "verify_page_observation",
    "require_operational_page_observation",
    "assess_observation_authority",
    "page_image_evidence",
    "crop_image_evidence",
    "page_and_crop_image_evidence",
    "page_and_crop_image_evidence_with_bytes",
    "current_render_spec",
    "page_observation_dict",
    "page_observation_record",
    "sarsfield_structural_d32_observation",
    "sarsfield_structural_d32_admitted",
    "sarsfield_architectural_a1_ffl_observation",
    "sarsfield_architectural_a1_ffl_admitted",
]

COMPONENT_EVIDENCE_SCHEMA = "steelspec-component-evidence-2"
COMPONENT_EVIDENCE_VERSION = "2.0.0"
COMPONENT_REVIEW_SCHEMA = "steelspec-component-evidence-review-2"

EVIDENCE_SCOPE_OPERATIONAL = "OPERATIONAL"
EVIDENCE_SCOPE_SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
EVIDENCE_SCOPE_UNADMITTED = "UNADMITTED"
EVIDENCE_SCOPES = (
    EVIDENCE_SCOPE_OPERATIONAL,
    EVIDENCE_SCOPE_SYNTHETIC_FIXTURE,
    EVIDENCE_SCOPE_UNADMITTED,
)

CLASS_EXPLICITLY_SUPPORTED = "EXPLICITLY_SUPPORTED"
CLASS_SUPPORTED_WITH_SCOPE_LIMITATION = "SUPPORTED_WITH_SCOPE_LIMITATION"
CLASS_AMBIGUOUS_OR_CONFLICTED = "AMBIGUOUS_OR_CONFLICTED"
CLASS_NOT_STATED = "NOT_STATED"
CLASS_REQUIRES_ENGINEER_CONFIRMATION = "REQUIRES_ENGINEER_CONFIRMATION"
EVIDENCE_CLASSIFICATIONS = (
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
    CLASS_AMBIGUOUS_OR_CONFLICTED,
    CLASS_NOT_STATED,
    CLASS_REQUIRES_ENGINEER_CONFIRMATION,
)
STATED_CLASSIFICATIONS = (
    CLASS_EXPLICITLY_SUPPORTED,
    CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
)

COMPONENT_KINDS = (
    "CLEAT", "PLATE", "STIFFENER", "END_PLATE", "BASE_PLATE", "FLAT_BAR", "OTHER",
)

APPROVAL_NOT_APPROVED = "NOT_APPROVED"
APPROVAL_REVIEW_REQUIRED = "REVIEW_REQUIRED"
APPROVAL_APPROVED_FOR_FABRICATION = "APPROVED_FOR_FABRICATION"
APPROVAL_STATUSES = (
    APPROVAL_NOT_APPROVED,
    APPROVAL_REVIEW_REQUIRED,
    APPROVAL_APPROVED_FOR_FABRICATION,
)

WELD_STATUS_REQUIRED = "REQUIRED"
WELD_STATUS_NO_WELD_CONFIRMED = "NO_WELD_CONFIRMED"
WELD_STATUSES = (WELD_STATUS_REQUIRED, WELD_STATUS_NO_WELD_CONFIRMED)

GATE_A_VALID = "EVIDENCE_VALID"
GATE_A_INVALID = "EVIDENCE_INVALID"
GATE_B_SUFFICIENT = "GEOMETRY_SUFFICIENT"
GATE_B_INSUFFICIENT = "GEOMETRY_INSUFFICIENT"
GATE_C_REVIEW_ALLOWED = "REVIEW_ALLOWED"
GATE_C_REVIEW_ALLOWED_INCOMPLETE = "REVIEW_ALLOWED_INCOMPLETE"
GATE_C_REVIEW_REFUSED = "REVIEW_REFUSED"
GATE_D_FABRICATION_READY = "FABRICATION_READY"
GATE_D_FABRICATION_READY_SYNTHETIC_FIXTURE = "FABRICATION_READY_SYNTHETIC_FIXTURE"
GATE_D_FABRICATION_REFUSED = "FABRICATION_REFUSED"

COMPONENT_REFUSED_SOURCE_NOT_ADMITTED = "COMPONENT_REFUSED_SOURCE_NOT_ADMITTED"
COMPONENT_REFUSED_SOURCE_UNREGISTERED = "COMPONENT_REFUSED_SOURCE_UNREGISTERED"
COMPONENT_REFUSED_SOURCE_HASH_INVALID = "COMPONENT_REFUSED_SOURCE_HASH_INVALID"
COMPONENT_REFUSED_SOURCE_HASH_MISMATCH = "COMPONENT_REFUSED_SOURCE_HASH_MISMATCH"
COMPONENT_REFUSED_SOURCE_PAGE_COUNT = "COMPONENT_REFUSED_SOURCE_PAGE_COUNT"
COMPONENT_REFUSED_SOURCE_ROLE = "COMPONENT_REFUSED_SOURCE_ROLE"
COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING = "COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING"
COMPONENT_REFUSED_SCHEMA_INVALID = "COMPONENT_REFUSED_SCHEMA_INVALID"
COMPONENT_REFUSED_IDENTITY_INVALID = "COMPONENT_REFUSED_IDENTITY_INVALID"
COMPONENT_REFUSED_ADMISSION_INVALID = "COMPONENT_REFUSED_ADMISSION_INVALID"
COMPONENT_REFUSED_RECORD_CHANGED = "COMPONENT_REFUSED_RECORD_CHANGED"
COMPONENT_REFUSED_ALREADY_ADMITTED = "COMPONENT_REFUSED_ALREADY_ADMITTED"
COMPONENT_REFUSED_CLASSIFICATION_INVALID = "COMPONENT_REFUSED_CLASSIFICATION_INVALID"
COMPONENT_REFUSED_PROVENANCE_MISSING = "COMPONENT_REFUSED_PROVENANCE_MISSING"
COMPONENT_REFUSED_PROVENANCE_MISMATCH = "COMPONENT_REFUSED_PROVENANCE_MISMATCH"
COMPONENT_REFUSED_SCOPE_LIMITATION = "COMPONENT_REFUSED_SCOPE_LIMITATION"
COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED = "COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED"
COMPONENT_REFUSED_OUTLINE_MISSING = "COMPONENT_REFUSED_OUTLINE_MISSING"
COMPONENT_REFUSED_OUTLINE_INVALID = "COMPONENT_REFUSED_OUTLINE_INVALID"
COMPONENT_REFUSED_HOLE_COUNT_MISSING = "COMPONENT_REFUSED_HOLE_COUNT_MISSING"
COMPONENT_REFUSED_HOLE_DIAMETER_MISSING = "COMPONENT_REFUSED_HOLE_DIAMETER_MISSING"
COMPONENT_REFUSED_HOLE_CENTRES_MISSING = "COMPONENT_REFUSED_HOLE_CENTRES_MISSING"
COMPONENT_REFUSED_HOLE_COUNT_MISMATCH = "COMPONENT_REFUSED_HOLE_COUNT_MISMATCH"
COMPONENT_REFUSED_HOLE_OUTSIDE_PLATE = "COMPONENT_REFUSED_HOLE_OUTSIDE_PLATE"
COMPONENT_REFUSED_HOLE_OVERLAP = "COMPONENT_REFUSED_HOLE_OVERLAP"
COMPONENT_REFUSED_MATERIAL_GRADE_MISSING = "COMPONENT_REFUSED_MATERIAL_GRADE_MISSING"
COMPONENT_REFUSED_QUANTITY_MISSING = "COMPONENT_REFUSED_QUANTITY_MISSING"
COMPONENT_REFUSED_BOLT_SPEC_INVALID = "COMPONENT_REFUSED_BOLT_SPEC_INVALID"
COMPONENT_REFUSED_WELD_EVIDENCE_MISSING = "COMPONENT_REFUSED_WELD_EVIDENCE_MISSING"
COMPONENT_REFUSED_WELD_PROVENANCE_MISSING = "COMPONENT_REFUSED_WELD_PROVENANCE_MISSING"
COMPONENT_REFUSED_APPROVAL_MISSING = "COMPONENT_REFUSED_APPROVAL_MISSING"
COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING = "COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING"
COMPONENT_REFUSED_FABRICATION_MARK_MISSING = "COMPONENT_REFUSED_FABRICATION_MARK_MISSING"
COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE = \
    "COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE"
COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL = "COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL"
COMPONENT_REFUSED_FABRICATION_NOT_READY = "COMPONENT_REFUSED_FABRICATION_NOT_READY"
COMPONENT_REFUSED_REVIEW_NOT_ALLOWED = "COMPONENT_REFUSED_REVIEW_NOT_ALLOWED"

COMPONENT_REVIEW_STATEMENT = "NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE"

_SHA256 = re.compile(r"[0-9a-f]{64}")
_BOLT_SIZE = re.compile(r"M\d{1,2}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_OPERATIONAL_ADMISSION_TOKEN = object()
_SYNTHETIC_ADMISSION_TOKEN = object()

# Mandatory fabrication fields, in a stable order. Approval, weld evidence and the
# fabrication mark are separate structured fields, not EvidenceValues in this tuple.
_MANDATORY_EVIDENCE_FIELDS = (
    "outline_length_mm",
    "outline_width_mm",
    "outline_thickness_mm",
    "hole_count",
    "hole_diameter_mm",
    "hole_centres_mm",
    "bolt_quantity",
    "bolt_size",
    "bolt_grade",
    "material_grade",
    "quantity",
)


class ComponentEvidenceRefused(ValueError):
    """A component evidence operation was refused; `code` names the reason."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _is_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _is_positive_number(value: Any) -> bool:
    return _is_number(value) and float(value) > 0


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _valid_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _valid_date(value: Any) -> bool:
    return isinstance(value, str) and bool(_DATE.fullmatch(value))


# --------------------------------------------------------------------------------------
# Field-level provenance
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class FieldSource:
    """The exact source location one field is supported from.

    The document identity is the SHA-256, not the filename.  `field` names the record field
    this source supports.  At least one of `detail_reference` / `location` must be stated.
    `interpretation` records a reading that is not a literal printed value;
    `scope_limitation` records what the source does not establish.
    """

    source_id: str
    document_sha256: str
    drawing_number: str
    page_number: int
    revision: str
    field: str
    detail_reference: str | None = None
    location: str | None = None
    interpretation: str | None = None
    scope_limitation: str | None = None

    def __post_init__(self) -> None:
        for name in ("source_id", "drawing_number", "revision", "field"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"FieldSource.{name} must be a non-empty string.")
        if not _valid_sha(self.document_sha256):
            raise ValueError("FieldSource.document_sha256 must be a lowercase 64-character SHA-256.")
        if isinstance(self.page_number, bool) or not isinstance(self.page_number, int) \
                or self.page_number < 1:
            raise ValueError("FieldSource.page_number must be a positive whole number.")
        if _text(self.detail_reference) is None and _text(self.location) is None:
            raise ValueError(
                "FieldSource requires a detail_reference or a location; a field source that "
                "names no location is not traceable.")
        for name in ("detail_reference", "location", "interpretation", "scope_limitation"):
            value = getattr(self, name)
            if value is not None and _text(value) is None:
                raise ValueError(f"FieldSource.{name} must be a non-empty string or None.")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class EvidenceValue:
    """One field's admitted value, evidence classification, and structured provenance."""

    value: Any = None
    classification: str = CLASS_NOT_STATED
    source: FieldSource | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if self.classification not in EVIDENCE_CLASSIFICATIONS:
            raise ValueError(
                f"classification must be one of {list(EVIDENCE_CLASSIFICATIONS)} "
                f"(got {self.classification!r}).")
        if self.classification == CLASS_NOT_STATED and self.value is not None:
            raise ValueError("a NOT_STATED field cannot carry a value.")
        if self.classification in STATED_CLASSIFICATIONS and self.value is None:
            raise ValueError(
                f"a {self.classification} field must carry a value, never an implied default.")
        if self.source is not None and not isinstance(self.source, FieldSource):
            raise ValueError("source must be a FieldSource or None.")
        if self.note is not None and _text(self.note) is None:
            raise ValueError("note must be a non-empty string or None.")

    @property
    def stated(self) -> bool:
        return self.classification in STATED_CLASSIFICATIONS and self.value is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "classification": self.classification,
            "source": self.source.as_dict() if self.source is not None else None,
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class ApprovalEvidence:
    """Structured fabrication or component-mark approval evidence.

    The legacy `approval_status` string is never accepted as this evidence.  `source` is
    optional at construction so a caller can represent an approval record with no
    traceable provenance; Gate D refuses it.
    """

    approver_identity: str
    approver_role: str
    approval_date: str
    approval_reference: str
    approval_scope: str
    source: FieldSource | None = None

    def __post_init__(self) -> None:
        for name in (
                "approver_identity", "approver_role", "approval_reference",
                "approval_scope"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"ApprovalEvidence.{name} must be a non-empty string.")
        if not _valid_date(self.approval_date):
            raise ValueError(
                "ApprovalEvidence.approval_date must be an ISO date (YYYY-MM-DD).")
        if self.source is not None and not isinstance(self.source, FieldSource):
            raise ValueError("ApprovalEvidence.source must be a FieldSource or None.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "approver_identity": self.approver_identity,
            "approver_role": self.approver_role,
            "approval_date": self.approval_date,
            "approval_reference": self.approval_reference,
            "approval_scope": self.approval_scope,
            "source": self.source.as_dict() if self.source is not None else None,
        }


@dataclasses.dataclass(frozen=True)
class WeldEvidence:
    """A sourced weld requirement, or a sourced explicit NO_WELD_CONFIRMED statement."""

    status: str
    requirement: str | None = None
    source: FieldSource | None = None

    def __post_init__(self) -> None:
        if self.status not in WELD_STATUSES:
            raise ValueError(f"status must be one of {list(WELD_STATUSES)} (got {self.status!r}).")
        if self.status == WELD_STATUS_REQUIRED:
            if _text(self.requirement) is None:
                raise ValueError("a REQUIRED weld needs a non-empty requirement.")
        elif self.requirement is not None:
            raise ValueError("a NO_WELD_CONFIRMED statement cannot carry a weld requirement.")
        if self.source is not None and not isinstance(self.source, FieldSource):
            raise ValueError("WeldEvidence.source must be a FieldSource or None.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "requirement": self.requirement,
            "source": self.source.as_dict() if self.source is not None else None,
        }


# --------------------------------------------------------------------------------------
# Admission objects — token-bound; only this module's factories construct them.
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class OperationalSourceAdmission:
    """Proof that the record's document passed the A006 source registry and was DESIGN_STRUCTURAL.

    `record_digest` binds the admission to the complete evidence record, so a later
    `dataclasses.replace` of any field fails Gate A until the record is re-admitted.
    `_token` is private; constructing this object outside `admit_operational_record()` fails.
    """

    source_id: str
    document_sha256: str
    page_count: int
    role: str
    record_digest: str
    _token: object = dataclasses.field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._token is not _OPERATIONAL_ADMISSION_TOKEN:
            raise ValueError(
                "OperationalSourceAdmission must be produced by admit_operational_record(); "
                "it cannot be constructed directly.")
        if _text(self.source_id) is None:
            raise ValueError("source_id must be a non-empty string.")
        if not _valid_sha(self.document_sha256):
            raise ValueError("document_sha256 must be a lowercase 64-character SHA-256.")
        if not _is_positive_int(self.page_count):
            raise ValueError("page_count must be a positive whole number.")
        if self.role != SOURCE_ROLE_DESIGN_STRUCTURAL:
            raise ValueError(f"role must be {SOURCE_ROLE_DESIGN_STRUCTURAL!r}.")
        if not _valid_sha(self.record_digest):
            raise ValueError("record_digest must be a lowercase 64-character SHA-256.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "OPERATIONAL_SOURCE_ADMISSION",
            "source_id": self.source_id,
            "document_sha256": self.document_sha256,
            "page_count": self.page_count,
            "role": self.role,
            "record_digest": self.record_digest,
        }


@dataclasses.dataclass(frozen=True)
class SyntheticFixtureAdmission:
    """Proof that this record is an isolated SYNTHETIC test fixture, never operational."""

    fixture_id: str
    record_digest: str
    _token: object = dataclasses.field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._token is not _SYNTHETIC_ADMISSION_TOKEN:
            raise ValueError(
                "SyntheticFixtureAdmission must be produced by as_synthetic_fixture(); "
                "it cannot be constructed directly.")
        if _text(self.fixture_id) is None:
            raise ValueError("fixture_id must be a non-empty string.")
        if not _valid_sha(self.record_digest):
            raise ValueError("record_digest must be a lowercase 64-character SHA-256.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "SYNTHETIC_FIXTURE_ADMISSION",
            "fixture_id": self.fixture_id,
            "record_digest": self.record_digest,
        }


@dataclasses.dataclass(frozen=True)
class SourceAdmissionResult:
    """The registry's admission decision for one component source."""

    admitted: bool
    source_id: str | None
    document_sha256: str | None
    page_count: int | None
    role: str | None
    reasons: tuple[str, ...] = ()
    missing: tuple["MissingEvidence", ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "admitted": self.admitted,
            "source_id": self.source_id,
            "document_sha256": self.document_sha256,
            "page_count": self.page_count,
            "role": self.role,
            "reasons": list(self.reasons),
            "missing": [item.as_dict() for item in self.missing],
        }


@dataclasses.dataclass(frozen=True)
class MissingEvidence:
    """One absent or insufficient property, with a stable code and a human detail."""

    field: str
    code: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"field": self.field, "code": self.code, "detail": self.detail}


@dataclasses.dataclass(frozen=True)
class GateResult:
    """One gate's independent outcome. `operational` is true only for an operational D pass."""

    gate: str
    status: str
    allowed: bool
    operational: bool
    reasons: tuple[str, ...] = ()
    missing: tuple[MissingEvidence, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "gate": self.gate,
            "status": self.status,
            "allowed": self.allowed,
            "operational": self.operational,
            "reasons": list(self.reasons),
            "missing": [item.as_dict() for item in self.missing],
        }


@dataclasses.dataclass(frozen=True)
class ComponentIdentity:
    """The SteelSpec component identity and the source's own fabrication mark, kept apart."""

    component_id: str
    description: str
    kind: str
    source_fabrication_mark: EvidenceValue

    def __post_init__(self) -> None:
        for name in ("component_id", "description"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"{name} must be a non-empty string.")
        if self.kind not in COMPONENT_KINDS:
            raise ValueError(f"kind must be one of {list(COMPONENT_KINDS)} (got {self.kind!r}).")
        if not isinstance(self.source_fabrication_mark, EvidenceValue):
            raise ValueError("source_fabrication_mark must be an EvidenceValue.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "description": self.description,
            "kind": self.kind,
            "source_fabrication_mark": self.source_fabrication_mark.as_dict(),
        }


@dataclasses.dataclass(frozen=True)
class ComponentSource:
    """The document identity and the exact source address. The hash is content identity."""

    document_name: str
    document_sha256: str
    page_count: int | None
    address: SourceAddress

    def __post_init__(self) -> None:
        if _text(self.document_name) is None:
            raise ValueError("document_name must be a non-empty string.")
        if not isinstance(self.document_sha256, str):
            raise ValueError("document_sha256 must be a string.")
        if self.page_count is not None and not _is_positive_int(self.page_count):
            raise ValueError("page_count must be a positive whole number or None.")
        if not isinstance(self.address, SourceAddress):
            raise ValueError("address must be a SourceAddress.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_name": self.document_name,
            "document_sha256": self.document_sha256,
            "page_count": self.page_count,
            "address": self.address.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class ComponentEvidence:
    """One component's evidence record. Admission is an object, never a free scope label."""

    schema: str
    version: str
    admission: OperationalSourceAdmission | SyntheticFixtureAdmission | None
    identity: ComponentIdentity
    source: ComponentSource
    outline_length_mm: EvidenceValue
    outline_width_mm: EvidenceValue
    outline_thickness_mm: EvidenceValue
    hole_count: EvidenceValue
    hole_diameter_mm: EvidenceValue
    hole_centres_mm: EvidenceValue
    bolt_quantity: EvidenceValue
    bolt_size: EvidenceValue
    bolt_grade: EvidenceValue
    associated_members: EvidenceValue
    material_grade: EvidenceValue
    quantity: EvidenceValue
    weld_evidence: WeldEvidence | None
    approval_status: str  # legacy display field; Gate D NEVER uses it as evidence
    approval_evidence: ApprovalEvidence | None
    component_mark_approval: ApprovalEvidence | None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.admission is not None and not isinstance(
                self.admission, (OperationalSourceAdmission, SyntheticFixtureAdmission)):
            raise ValueError(
                "admission must be an OperationalSourceAdmission, a "
                "SyntheticFixtureAdmission, or None.")
        if not isinstance(self.identity, ComponentIdentity):
            raise ValueError("identity must be a ComponentIdentity.")
        if not isinstance(self.source, ComponentSource):
            raise ValueError("source must be a ComponentSource.")
        for name in _all_evidence_field_names():
            if not isinstance(getattr(self, name), EvidenceValue):
                raise ValueError(f"{name} must be an EvidenceValue.")
        if self.weld_evidence is not None and not isinstance(self.weld_evidence, WeldEvidence):
            raise ValueError("weld_evidence must be a WeldEvidence or None.")
        if self.approval_status not in APPROVAL_STATUSES:
            raise ValueError(
                f"approval_status must be one of {list(APPROVAL_STATUSES)} "
                f"(got {self.approval_status!r}).")
        if self.approval_evidence is not None and not isinstance(
                self.approval_evidence, ApprovalEvidence):
            raise ValueError("approval_evidence must be an ApprovalEvidence or None.")
        if self.component_mark_approval is not None and not isinstance(
                self.component_mark_approval, ApprovalEvidence):
            raise ValueError("component_mark_approval must be an ApprovalEvidence or None.")
        if not isinstance(self.notes, tuple) or not all(
                isinstance(note, str) and note.strip() for note in self.notes):
            raise ValueError("notes must be a tuple of non-empty strings.")

    @property
    def evidence_scope(self) -> str:
        if isinstance(self.admission, OperationalSourceAdmission):
            return EVIDENCE_SCOPE_OPERATIONAL
        if isinstance(self.admission, SyntheticFixtureAdmission):
            return EVIDENCE_SCOPE_SYNTHETIC_FIXTURE
        return EVIDENCE_SCOPE_UNADMITTED

    def as_dict(self) -> dict[str, Any]:
        payload = _record_payload(self)
        payload["admission"] = (
            self.admission.as_dict() if self.admission is not None else None)
        payload["evidence_scope"] = self.evidence_scope
        return payload


def _all_evidence_field_names() -> tuple[str, ...]:
    return (
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
        "hole_count", "hole_diameter_mm", "hole_centres_mm",
        "bolt_quantity", "bolt_size", "bolt_grade", "associated_members",
        "material_grade", "quantity",
    )


def _evidence_items(record: ComponentEvidence) -> tuple[tuple[str, EvidenceValue], ...]:
    return tuple((name, getattr(record, name)) for name in _all_evidence_field_names())


def _record_payload(record: ComponentEvidence) -> dict[str, Any]:
    """The record content that admission binds. Admission itself is excluded."""
    return {
        "schema": record.schema,
        "version": record.version,
        "identity": record.identity.as_dict(),
        "source": record.source.as_dict(),
        "evidence": {name: evidence.as_dict() for name, evidence in _evidence_items(record)},
        "weld_evidence": (
            record.weld_evidence.as_dict() if record.weld_evidence is not None else None),
        "approval_status": record.approval_status,
        "approval_evidence": (
            record.approval_evidence.as_dict()
            if record.approval_evidence is not None else None),
        "component_mark_approval": (
            record.component_mark_approval.as_dict()
            if record.component_mark_approval is not None else None),
        "notes": list(record.notes),
    }


def record_fingerprint(record: ComponentEvidence) -> str:
    """A deterministic content fingerprint over everything admission binds."""
    canonical = json.dumps(
        _record_payload(record), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------
# Source admission — the existing A006 registry is the authority
# --------------------------------------------------------------------------------------
def admit_component_source(record: ComponentEvidence) -> SourceAdmissionResult:
    """Submit the component source to the registered A006 source registry.

    Document identity is the registered source id + content SHA-256 + page count + role.
    A correctly formatted hash that is not registered is refused.  A design source of any
    role other than DESIGN_STRUCTURAL is refused.  The stated drawing/page/revision/detail
    are required and the page must lie within the registered document.
    """
    reasons: list[str] = []
    missing: list[MissingEvidence] = []
    if not isinstance(record, ComponentEvidence):
        return SourceAdmissionResult(
            admitted=False, source_id=None, document_sha256=None, page_count=None, role=None,
            reasons=(f"{COMPONENT_REFUSED_SCHEMA_INVALID}: expected ComponentEvidence, got "
                     f"{type(record).__name__}.",))
    source = record.source
    address = source.address
    source_id = address.drawing_id
    if _text(source_id) is None:
        missing.append(MissingEvidence(
            "source_id", COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING,
            "The source address states no registered source id."))
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING}: source address drawing_id "
            "(the registered source id) is not stated.")
        registered = None
    else:
        registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
        if registered is None:
            missing.append(MissingEvidence(
                "source_id", COMPONENT_REFUSED_SOURCE_UNREGISTERED,
                f"Source id {source_id!r} is not registered."))
            reasons.append(
                f"{COMPONENT_REFUSED_SOURCE_UNREGISTERED}: source id {source_id!r} is not "
                "in the admitted A006 source registry.")
    if not _valid_sha(source.document_sha256):
        missing.append(MissingEvidence(
            "document_sha256", COMPONENT_REFUSED_SOURCE_HASH_INVALID,
            "The document SHA-256 is not a lowercase 64-character digest."))
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_HASH_INVALID}: document_sha256 is not a lowercase "
            "64-character SHA-256.")
    if source.page_count is None:
        missing.append(MissingEvidence(
            "page_count", COMPONENT_REFUSED_SOURCE_PAGE_COUNT,
            "The document page count is not stated."))
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_PAGE_COUNT}: the document page count is required for "
            "source admission.")
    if registered is not None:
        if _valid_sha(source.document_sha256) \
                and source.document_sha256 != registered.content_sha256:
            reasons.append(
                f"{COMPONENT_REFUSED_SOURCE_HASH_MISMATCH}: the stated hash is not the "
                f"registered hash of {registered.source_id!r}.")
        if source.page_count is not None and source.page_count != registered.page_count:
            reasons.append(
                f"{COMPONENT_REFUSED_SOURCE_PAGE_COUNT}: the document states "
                f"{source.page_count!r} page(s); the registered source has "
                f"{registered.page_count}.")
        if _valid_sha(source.document_sha256) and source.page_count is not None:
            classification = classify_source(
                ObservedSource(
                    source_id=source_id,
                    content_sha256=source.document_sha256,
                    page_count=source.page_count,
                    file_name=source.document_name,
                ),
                purpose=PURPOSE_DESIGN_GENERATION,
            )
            if classification.refusal_code is not None:
                reasons.append(
                    f"{COMPONENT_REFUSED_SOURCE_NOT_ADMITTED}: "
                    f"{classification.refusal_code}: {classification.statement}")
            elif classification.role != SOURCE_ROLE_DESIGN_STRUCTURAL:
                reasons.append(
                    f"{COMPONENT_REFUSED_SOURCE_ROLE}: {classification.role!r} is not "
                    f"{SOURCE_ROLE_DESIGN_STRUCTURAL!r}; a component source must carry "
                    "DESIGN_STRUCTURAL authority.")
    for term, value in (
        ("drawing_number", address.drawing_number),
        ("revision", address.revision),
        ("detail_reference", address.detail_reference),
    ):
        if _text(value) is None:
            missing.append(MissingEvidence(
                term, COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING,
                f"Source address {term} is not stated."))
            reasons.append(
                f"{COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING}: source address {term} is not "
                "stated.")
    if not _is_positive_int(address.page_number):
        missing.append(MissingEvidence(
            "page_number", COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING,
            "Source address page number is not a positive whole number."))
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_ADDRESS_MISSING}: source address page_number is not a "
            "positive whole number.")
    elif registered is not None and address.page_number > registered.page_count:
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_PAGE_COUNT}: page {address.page_number} is outside the "
            f"registered document ({registered.page_count} pages).")
    if address.document_sha256 != source.document_sha256:
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_HASH_MISMATCH}: the source address hash and the "
            "document hash do not match.")
    admitted = not reasons
    return SourceAdmissionResult(
        admitted=admitted,
        source_id=source_id if admitted else (source_id if _text(source_id) else None),
        document_sha256=source.document_sha256,
        page_count=registered.page_count if registered is not None else source.page_count,
        role=registered.role if registered is not None else None,
        reasons=tuple(reasons),
        missing=tuple(missing),
    )


def _provenance_reasons(
    field: str,
    evidence: EvidenceValue,
    admitted: SourceAdmissionResult | None,
) -> list[str]:
    """Every reason a supported field's provenance is absent or does not match admission."""
    reasons: list[str] = []
    if evidence.classification not in STATED_CLASSIFICATIONS:
        if evidence.value is not None:
            reasons.append(
                f"{COMPONENT_REFUSED_CLASSIFICATION_INVALID}: {field} is "
                f"{evidence.classification!r} but carries a value; an unknown field must "
                "remain None.")
        return reasons
    source = evidence.source
    if source is None:
        reasons.append(
            f"{COMPONENT_REFUSED_PROVENANCE_MISSING}: {field} is "
            f"{evidence.classification!r} with no FieldSource provenance.")
        return reasons
    if source.field != field:
        reasons.append(
            f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {field} cites a FieldSource for "
            f"{source.field!r}.")
    if admitted is not None:
        if source.source_id != admitted.source_id:
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {field} cites source "
                f"{source.source_id!r}, not the admitted {admitted.source_id!r}.")
        if source.document_sha256 != admitted.document_sha256:
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {field} cites a different document "
                "SHA-256 from the admitted source.")
        if admitted.page_count is not None and source.page_number > admitted.page_count:
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {field} cites page "
                f"{source.page_number} outside the admitted document "
                f"({admitted.page_count} pages).")
    if evidence.classification == CLASS_SUPPORTED_WITH_SCOPE_LIMITATION:
        if _text(source.interpretation) is None and _text(source.scope_limitation) is None:
            reasons.append(
                f"{COMPONENT_REFUSED_SCOPE_LIMITATION_UNSTATED}: {field} is scope-limited "
                "but its FieldSource states neither an interpretation nor a scope limitation.")
    return reasons


def _structural_reasons(
    record: ComponentEvidence,
    admitted: SourceAdmissionResult | None,
) -> list[str]:
    """Shape, cross-field consistency and field-level provenance. Not completeness."""
    reasons: list[str] = []
    if record.schema != COMPONENT_EVIDENCE_SCHEMA or record.version != COMPONENT_EVIDENCE_VERSION:
        reasons.append(
            f"{COMPONENT_REFUSED_SCHEMA_INVALID}: expected {COMPONENT_EVIDENCE_SCHEMA!r} "
            f"version {COMPONENT_EVIDENCE_VERSION!r}, got {record.schema!r} version "
            f"{record.version!r}.")
    if record.admission is not None and not isinstance(
            record.admission, (OperationalSourceAdmission, SyntheticFixtureAdmission)):
        reasons.append(
            f"{COMPONENT_REFUSED_ADMISSION_INVALID}: admission is "
            f"{type(record.admission).__name__}.")
    if _text(record.identity.component_id) is None:
        reasons.append(f"{COMPONENT_REFUSED_IDENTITY_INVALID}: component_id is blank.")
    if _text(record.identity.description) is None:
        reasons.append(f"{COMPONENT_REFUSED_IDENTITY_INVALID}: component description is blank.")
    if record.identity.kind not in COMPONENT_KINDS:
        reasons.append(
            f"{COMPONENT_REFUSED_IDENTITY_INVALID}: kind {record.identity.kind!r} is not one "
            f"of {list(COMPONENT_KINDS)}.")
    if _text(record.source.document_name) is None:
        reasons.append(f"{COMPONENT_REFUSED_SOURCE_HASH_INVALID}: document_name is blank.")
    if not _valid_sha(record.source.document_sha256):
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_HASH_INVALID}: document_sha256 is not a lowercase "
            "64-character SHA-256.")
    if record.approval_status not in APPROVAL_STATUSES:
        reasons.append(
            f"{COMPONENT_REFUSED_SCHEMA_INVALID}: approval_status {record.approval_status!r} "
            f"is not one of {list(APPROVAL_STATUSES)}.")
    for field, evidence in _evidence_items(record):
        if evidence.classification not in EVIDENCE_CLASSIFICATIONS:
            reasons.append(
                f"{COMPONENT_REFUSED_CLASSIFICATION_INVALID}: {field} classification "
                f"{evidence.classification!r} is not supported.")
        reasons.extend(_provenance_reasons(field, evidence, admitted))
        value = evidence.value
        if value is None:
            continue
        if field in ("outline_length_mm", "outline_width_mm", "outline_thickness_mm",
                     "hole_diameter_mm"):
            if not _is_positive_number(value):
                reasons.append(
                    f"{COMPONENT_REFUSED_OUTLINE_INVALID}: {field} must be a positive, finite "
                    f"number (got {value!r}).")
        elif field in ("hole_count", "bolt_quantity", "quantity"):
            if not _is_positive_int(value):
                reasons.append(
                    f"{COMPONENT_REFUSED_SCHEMA_INVALID}: {field} must be a positive whole "
                    f"number (got {value!r}).")
        elif field == "bolt_size":
            if not isinstance(value, str) or not _BOLT_SIZE.fullmatch(value):
                reasons.append(
                    f"{COMPONENT_REFUSED_BOLT_SPEC_INVALID}: bolt_size must be a nominal "
                    f"M-designation such as 'M20' (got {value!r}).")
        elif field in ("bolt_grade", "material_grade", "associated_members"):
            if _text(value) is None:
                reasons.append(
                    f"{COMPONENT_REFUSED_SCHEMA_INVALID}: {field} must be a non-empty string "
                    f"(got {value!r}).")
        elif field == "hole_centres_mm":
            if not isinstance(value, (tuple, list)) or not value:
                reasons.append(
                    f"{COMPONENT_REFUSED_HOLE_CENTRES_MISSING}: hole_centres_mm must be a "
                    f"non-empty sequence of (x, y) pairs (got {value!r}).")
            else:
                for index, centre in enumerate(value, start=1):
                    if (not isinstance(centre, (tuple, list)) or len(centre) != 2
                            or not all(_is_number(item) for item in centre)):
                        reasons.append(
                            f"{COMPONENT_REFUSED_HOLE_CENTRES_MISSING}: hole centre {index} is "
                            f"not a finite (x, y) pair (got {centre!r}).")
    # Source fabrication mark is a supported EvidenceValue like any other.
    reasons.extend(_provenance_reasons(
        "source_fabrication_mark", record.identity.source_fabrication_mark, admitted))
    # Structured approvals / weld evidence, if present, must be traceable.
    for label, approval in (
        ("approval_evidence", record.approval_evidence),
        ("component_mark_approval", record.component_mark_approval),
    ):
        if approval is None:
            continue
        if approval.source is None:
            reasons.append(
                f"{COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING}: {label} has no traceable "
                "source address.")
        elif approval.source.field != label:
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {label} cites a FieldSource for "
                f"{approval.source.field!r}.")
    if record.weld_evidence is not None:
        if record.weld_evidence.source is None:
            reasons.append(
                f"{COMPONENT_REFUSED_WELD_PROVENANCE_MISSING}: weld_evidence has no traceable "
                "source address.")
        elif record.weld_evidence.source.field != "weld_evidence":
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: weld_evidence cites a FieldSource "
                f"for {record.weld_evidence.source.field!r}.")
    # Cross-field geometry consistency.
    length = record.outline_length_mm.value
    width = record.outline_width_mm.value
    count = record.hole_count.value
    diameter = record.hole_diameter_mm.value
    centres = record.hole_centres_mm.value
    if count is not None and centres is not None and isinstance(centres, (tuple, list)):
        if len(centres) != count:
            reasons.append(
                f"{COMPONENT_REFUSED_HOLE_COUNT_MISMATCH}: hole_count is {count} but "
                f"{len(centres)} centres are stated.")
    if (_is_positive_number(length) and _is_positive_number(width)
            and _is_positive_number(diameter)):
        if float(diameter) >= min(float(length), float(width)):
            reasons.append(
                f"{COMPONENT_REFUSED_HOLE_OUTSIDE_PLATE}: hole diameter {diameter!r} does not "
                "fit within the plate.")
    if (_is_positive_number(length) and _is_positive_number(width)
            and isinstance(centres, (tuple, list)) and _is_positive_number(diameter)):
        radius = float(diameter) / 2.0
        valid_centres: list[tuple[float, float]] = []
        for centre in centres:
            if not (isinstance(centre, (tuple, list)) and len(centre) == 2
                    and all(_is_number(item) for item in centre)):
                continue
            x, y = float(centre[0]), float(centre[1])
            if not (radius < x < float(length) - radius
                    and radius < y < float(width) - radius):
                reasons.append(
                    f"{COMPONENT_REFUSED_HOLE_OUTSIDE_PLATE}: hole centre ({x:g}, {y:g}) is not "
                    f"wholly inside the {length:g} x {width:g} plate.")
            valid_centres.append((x, y))
        for index, first in enumerate(valid_centres):
            for second in valid_centres[index + 1:]:
                if math.hypot(first[0] - second[0], first[1] - second[1]) <= 2 * radius:
                    reasons.append(
                        f"{COMPONENT_REFUSED_HOLE_OVERLAP}: holes at {first} and {second} "
                        "overlap.")
    return reasons


def admit_operational_record(record: ComponentEvidence) -> ComponentEvidence:
    """Verify the registered source and provenance, then bind an operational admission.

    This is the ONLY way to create an operational record.  It refuses an already-admitted
    record, an unregistered/comparison/non-structural source, and any supported field with
    missing or mismatched provenance.  The bound `record_digest` invalidates the admission if
    any field is later replaced.
    """
    if not isinstance(record, ComponentEvidence):
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_SCHEMA_INVALID,
            f"expected ComponentEvidence, got {type(record).__name__}.")
    if record.admission is not None:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_ALREADY_ADMITTED,
            f"record is already admitted as {record.evidence_scope!r}; admission runs once.")
    source = admit_component_source(record)
    if not source.admitted:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_SOURCE_NOT_ADMITTED,
            "; ".join(source.reasons) or "the component source is not admitted.")
    reasons = _structural_reasons(record, admitted=source)
    if reasons:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_PROVENANCE_MISSING,
            "; ".join(reasons))
    digest = record_fingerprint(record)
    admission = OperationalSourceAdmission(
        source_id=source.source_id or "",
        document_sha256=source.document_sha256 or "",
        page_count=source.page_count or 0,
        role=source.role or "",
        record_digest=digest,
        _token=_OPERATIONAL_ADMISSION_TOKEN,
    )
    return dataclasses.replace(record, admission=admission)


def as_synthetic_fixture(record: ComponentEvidence, fixture_id: str) -> ComponentEvidence:
    """Bind an isolated SYNTHETIC admission. It can never be operational.

    The synthetic path still enforces shape and field-level provenance, so fixtures exercise
    the same contract; it deliberately does not consult the source registry.  Synthetic
    evidence is useful for isolated testing only.
    """
    if not isinstance(record, ComponentEvidence):
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_SCHEMA_INVALID,
            f"expected ComponentEvidence, got {type(record).__name__}.")
    if record.admission is not None:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_ALREADY_ADMITTED,
            f"record is already admitted as {record.evidence_scope!r}; admission runs once.")
    reasons = _structural_reasons(record, admitted=None)
    if reasons:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_PROVENANCE_MISSING,
            "; ".join(reasons))
    digest = record_fingerprint(record)
    admission = SyntheticFixtureAdmission(
        fixture_id=fixture_id,
        record_digest=digest,
        _token=_SYNTHETIC_ADMISSION_TOKEN,
    )
    return dataclasses.replace(record, admission=admission)


# --------------------------------------------------------------------------------------
# D32/S102 — the first operational component record. Admitted structural facts only.
# --------------------------------------------------------------------------------------
D32_DOCUMENT_NAME = "38958_60 Sarsfield Structural drawings.pdf"
D32_DOCUMENT_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
D32_DOCUMENT_PAGE_COUNT = 13
D32_SOURCE_ID = "a006-design-structural-38958"
D32_DRAWING_NUMBER = "S401"
D32_PAGE_NUMBER = 12
D32_REVISION = "E"
D32_DETAIL_REFERENCE = "32/S102"
D32_COMPONENT_ID = "D32-S102-CLEAT"


def _d32_source(field: str, *, interpretation: str | None = None,
                scope_limitation: str | None = None) -> FieldSource:
    return FieldSource(
        source_id=D32_SOURCE_ID,
        document_sha256=D32_DOCUMENT_SHA256,
        drawing_number=D32_DRAWING_NUMBER,
        page_number=D32_PAGE_NUMBER,
        revision=D32_REVISION,
        field=field,
        detail_reference=D32_DETAIL_REFERENCE,
        interpretation=interpretation,
        scope_limitation=scope_limitation,
    )


def _d32_evidence() -> ComponentEvidence:
    address = SourceAddress(
        drawing_id=D32_SOURCE_ID,
        page_number=D32_PAGE_NUMBER,
        detail_reference=D32_DETAIL_REFERENCE,
        document_sha256=D32_DOCUMENT_SHA256,
        drawing_number=D32_DRAWING_NUMBER,
        revision=D32_REVISION,
    )
    return ComponentEvidence(
        schema=COMPONENT_EVIDENCE_SCHEMA,
        version=COMPONENT_EVIDENCE_VERSION,
        admission=None,
        identity=ComponentIdentity(
            component_id=D32_COMPONENT_ID,
            description="cleat",
            kind="CLEAT",
            source_fabrication_mark=EvidenceValue(
                value=None,
                classification=CLASS_NOT_STATED,
                note=("No source fabrication mark is printed for Detail 32/S102; the "
                      "component identity is a SteelSpec identity, not a source mark."),
            ),
        ),
        source=ComponentSource(
            document_name=D32_DOCUMENT_NAME,
            document_sha256=D32_DOCUMENT_SHA256,
            page_count=D32_DOCUMENT_PAGE_COUNT,
            address=address,
        ),
        outline_length_mm=EvidenceValue(
            value=150.0,
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source(
                "outline_length_mm",
                interpretation="Printed call-out: '150x80x6 CLEAT'."),
        ),
        outline_width_mm=EvidenceValue(
            value=80.0,
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source(
                "outline_width_mm",
                interpretation="Printed call-out: '150x80x6 CLEAT'."),
        ),
        outline_thickness_mm=EvidenceValue(
            value=6.0,
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source(
                "outline_thickness_mm",
                interpretation="Printed call-out: '150x80x6 CLEAT'."),
        ),
        hole_count=EvidenceValue(
            value=2,
            classification=CLASS_SUPPORTED_WITH_SCOPE_LIMITATION,
            source=_d32_source(
                "hole_count",
                interpretation=("Two bolt holes are shown and the call-out prints "
                                "'2 - M20 8.8/S BOLTS'."),
                scope_limitation="No separate printed hole count or hole schedule."),
        ),
        hole_diameter_mm=EvidenceValue(
            value=None,
            classification=CLASS_NOT_STATED,
            note=("M20 is the bolt designation, not a hole diameter. No hole diameter is "
                  "printed; the +4 mm human clarification is not a design value and is not "
                  "applied."),
        ),
        hole_centres_mm=EvidenceValue(
            value=None,
            classification=CLASS_REQUIRES_ENGINEER_CONFIRMATION,
            note=("The detail dimensions the connection pattern, but the cleat's own hole "
                  "coordinates are not independently confirmed and are never inferred from "
                  "the beam-side dimensions."),
        ),
        bolt_quantity=EvidenceValue(
            value=2,
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source("bolt_quantity"),
        ),
        bolt_size=EvidenceValue(
            value="M20",
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source("bolt_size"),
        ),
        bolt_grade=EvidenceValue(
            value="8.8/S",
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source("bolt_grade"),
        ),
        associated_members=EvidenceValue(
            value="200UB30 / 200PFC",
            classification=CLASS_EXPLICITLY_SUPPORTED,
            source=_d32_source("associated_members"),
        ),
        material_grade=EvidenceValue(
            value=None,
            classification=CLASS_NOT_STATED,
            note=("No structural steel grade is stated in S401, S402, S001 or the plans. "
                  "NZS 3404 is a standard reference, not a grade; GRADE 300E/500E is "
                  "reinforcement."),
        ),
        quantity=EvidenceValue(
            value=None,
            classification=CLASS_NOT_STATED,
            note=("No physical count is printed; the detail is a typical connection and "
                  "drawing appearance is not used to count members."),
        ),
        weld_evidence=None,
        approval_status=APPROVAL_NOT_APPROVED,
        approval_evidence=None,
        component_mark_approval=None,
        notes=(
            "Detail 32/S102 is a structural design connection detail, not a fabrication mark.",
            "Holes are withheld from the review artifact because diameter and confirmed "
            "coordinates are unknown.",
            "No weld call-out is printed; absence is not a NO_WELD_CONFIRMED instruction.",
            "This record is not engineering approval and is not fabrication-ready.",
        ),
    )


def d32_evidence() -> ComponentEvidence:
    """The operational D32/S102 cleat record, admitted against the A006 registry."""
    return admit_operational_record(_d32_evidence())


# --------------------------------------------------------------------------------------
# Missing evidence
# --------------------------------------------------------------------------------------
def _missing(field: str, evidence: EvidenceValue, code: str, detail: str) -> MissingEvidence | None:
    if evidence.classification in STATED_CLASSIFICATIONS and evidence.value is not None:
        return None
    return MissingEvidence(field=field, code=code, detail=detail)


def _provenance_missing(field: str, evidence: EvidenceValue) -> MissingEvidence | None:
    if evidence.classification not in STATED_CLASSIFICATIONS:
        return None
    if isinstance(evidence.source, FieldSource):
        return None
    return MissingEvidence(
        field=f"{field}.provenance", code=COMPONENT_REFUSED_PROVENANCE_MISSING,
        detail=f"{field} is {evidence.classification!r} but has no FieldSource provenance.")


def missing_evidence(record: ComponentEvidence) -> tuple[MissingEvidence, ...]:
    """Every missing/unresolved property, with stable refusal codes. Descriptive only."""
    items: list[MissingEvidence] = []
    for field, evidence, code, detail in (
        ("outline_length_mm", record.outline_length_mm, COMPONENT_REFUSED_OUTLINE_MISSING,
         "The plate length is not established."),
        ("outline_width_mm", record.outline_width_mm, COMPONENT_REFUSED_OUTLINE_MISSING,
         "The plate width is not established."),
        ("outline_thickness_mm", record.outline_thickness_mm, COMPONENT_REFUSED_OUTLINE_MISSING,
         "The plate thickness is not established."),
        ("hole_count", record.hole_count, COMPONENT_REFUSED_HOLE_COUNT_MISSING,
         "The hole count is not established."),
        ("hole_diameter_mm", record.hole_diameter_mm, COMPONENT_REFUSED_HOLE_DIAMETER_MISSING,
         "The hole diameter is not established."),
        ("hole_centres_mm", record.hole_centres_mm, COMPONENT_REFUSED_HOLE_CENTRES_MISSING,
         "The hole coordinates are not established."),
        ("bolt_quantity", record.bolt_quantity, COMPONENT_REFUSED_BOLT_SPEC_INVALID,
         "The bolt quantity is not established."),
        ("bolt_size", record.bolt_size, COMPONENT_REFUSED_BOLT_SPEC_INVALID,
         "The bolt size is not established."),
        ("bolt_grade", record.bolt_grade, COMPONENT_REFUSED_BOLT_SPEC_INVALID,
         "The bolt grade is not established."),
        ("material_grade", record.material_grade, COMPONENT_REFUSED_MATERIAL_GRADE_MISSING,
         "The structural steel grade is not established."),
        ("quantity", record.quantity, COMPONENT_REFUSED_QUANTITY_MISSING,
         "The physical quantity is not established."),
    ):
        item = _missing(field, evidence, code, detail)
        if item is not None:
            items.append(item)
        provenance = _provenance_missing(field, evidence)
        if provenance is not None:
            items.append(provenance)
    if record.admission is None:
        items.append(MissingEvidence(
            "admission", COMPONENT_REFUSED_SOURCE_NOT_ADMITTED,
            "The record has no operational or synthetic admission."))
    if record.weld_evidence is None:
        items.append(MissingEvidence(
            "weld_evidence", COMPONENT_REFUSED_WELD_EVIDENCE_MISSING,
            "No sourced weld requirement or NO_WELD_CONFIRMED evidence is stated."))
    elif record.weld_evidence.source is None:
        items.append(MissingEvidence(
            "weld_evidence.provenance", COMPONENT_REFUSED_WELD_PROVENANCE_MISSING,
            "The weld evidence has no traceable source address."))
    if record.approval_evidence is None:
        items.append(MissingEvidence(
            "approval_evidence", COMPONENT_REFUSED_APPROVAL_MISSING,
            "No structured approval evidence is recorded; the approval_status string is "
            "not evidence."))
    elif record.approval_evidence.source is None:
        items.append(MissingEvidence(
            "approval_evidence.provenance", COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING,
            "The approval evidence has no traceable source address."))
    fabrication_mark = record.identity.source_fabrication_mark
    mark_sourced = (fabrication_mark.classification in STATED_CLASSIFICATIONS
                    and isinstance(fabrication_mark.source, FieldSource))
    mark_approved = (record.component_mark_approval is not None
                     and record.component_mark_approval.source is not None)
    if not mark_sourced and not mark_approved:
        items.append(MissingEvidence(
            "fabrication_mark", COMPONENT_REFUSED_FABRICATION_MARK_MISSING,
            "Neither a sourced source fabrication mark nor an approved SteelSpec component "
            "mark is recorded."))
    provenance = _provenance_missing(
        "source_fabrication_mark", record.identity.source_fabrication_mark)
    if provenance is not None:
        items.append(provenance)
    return tuple(items)


def _reasons(items: Sequence[MissingEvidence]) -> tuple[str, ...]:
    return tuple(f"{item.code}: {item.detail}" for item in items)


def _geometry_missing(record: ComponentEvidence) -> tuple[MissingEvidence, ...]:
    geometry_fields = {
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
        "hole_count", "hole_diameter_mm", "hole_centres_mm",
    }
    return tuple(
        item for item in missing_evidence(record)
        if item.field in geometry_fields or item.field.endswith(".provenance")
        and item.field.split(".", 1)[0] in geometry_fields)


# --------------------------------------------------------------------------------------
# Gate A — structural validity, admission and provenance
# --------------------------------------------------------------------------------------
def validate_evidence(record: ComponentEvidence) -> GateResult:
    """A. Structurally valid, admitted and field-traceable.

    A valid record is not complete, not geometrically sufficient, not drawable and not
    fabrication-ready.  A record with no admission, a synthetic admission that was relabelled
    (impossible without a token), an unregistered source, a changed record or a supported
    field without provenance is INVALID.
    """
    if not isinstance(record, ComponentEvidence):
        return GateResult(
            gate="A", status=GATE_A_INVALID, allowed=False, operational=False,
            reasons=(f"{COMPONENT_REFUSED_SCHEMA_INVALID}: expected a ComponentEvidence "
                     f"record, got {type(record).__name__}.",))
    reasons: list[str] = []
    admitted: SourceAdmissionResult | None = None
    admission = record.admission
    if admission is None:
        reasons.append(
            f"{COMPONENT_REFUSED_SOURCE_NOT_ADMITTED}: the record has no admission; a free "
            "scope label is not operational eligibility.")
    elif isinstance(admission, OperationalSourceAdmission):
        admitted = admit_component_source(record)
        if not admitted.admitted:
            reasons.extend(admitted.reasons)
        else:
            expected = (
                admitted.source_id, admitted.document_sha256,
                admitted.page_count, admitted.role)
            actual = (
                admission.source_id, admission.document_sha256,
                admission.page_count, admission.role)
            if expected != actual:
                reasons.append(
                    f"{COMPONENT_REFUSED_ADMISSION_INVALID}: the admission record does not "
                    "match the currently admitted source.")
            if record_fingerprint(record) != admission.record_digest:
                reasons.append(
                    f"{COMPONENT_REFUSED_RECORD_CHANGED}: the record content no longer "
                    "matches its admission digest; a post-admission edit is refused.")
    elif isinstance(admission, SyntheticFixtureAdmission):
        if record_fingerprint(record) != admission.record_digest:
            reasons.append(
                f"{COMPONENT_REFUSED_RECORD_CHANGED}: the synthetic fixture content no longer "
                "matches its admission digest.")
    else:
        reasons.append(
            f"{COMPONENT_REFUSED_ADMISSION_INVALID}: admission is "
            f"{type(admission).__name__}.")
    reasons.extend(_structural_reasons(record, admitted=admitted))
    # De-duplicate while preserving order.
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        return GateResult(
            gate="A", status=GATE_A_INVALID, allowed=False, operational=False,
            reasons=tuple(reasons))
    return GateResult(gate="A", status=GATE_A_VALID, allowed=True, operational=False)


# --------------------------------------------------------------------------------------
# Gate B — geometry sufficiency
# --------------------------------------------------------------------------------------
def assess_geometry(record: ComponentEvidence) -> GateResult:
    """B. The component geometry is sufficient for a solid, holes included."""
    gate_a = validate_evidence(record)
    if not gate_a.allowed:
        return GateResult(
            gate="B", status=GATE_B_INSUFFICIENT, allowed=False, operational=False,
            reasons=gate_a.reasons, missing=gate_a.missing)
    missing = _geometry_missing(record)
    if missing:
        return GateResult(
            gate="B", status=GATE_B_INSUFFICIENT, allowed=False, operational=False,
            reasons=_reasons(missing), missing=missing)
    return GateResult(gate="B", status=GATE_B_SUFFICIENT, allowed=True, operational=False)


# --------------------------------------------------------------------------------------
# Gate C — review/detail drawing
# --------------------------------------------------------------------------------------
def assess_review_drawing(record: ComponentEvidence) -> GateResult:
    """C. A review/detail drawing may be generated from the known outline."""
    gate_a = validate_evidence(record)
    if not gate_a.allowed:
        return GateResult(
            gate="C", status=GATE_C_REVIEW_REFUSED, allowed=False, operational=False,
            reasons=gate_a.reasons, missing=gate_a.missing)
    outline_missing = tuple(
        item for item in missing_evidence(record)
        if item.field in ("outline_length_mm", "outline_width_mm", "outline_thickness_mm"))
    if outline_missing:
        return GateResult(
            gate="C", status=GATE_C_REVIEW_REFUSED, allowed=False, operational=False,
            reasons=_reasons(outline_missing), missing=outline_missing)
    gate_b = assess_geometry(record)
    if gate_b.allowed:
        return GateResult(
            gate="C", status=GATE_C_REVIEW_ALLOWED, allowed=True, operational=False)
    return GateResult(
        gate="C", status=GATE_C_REVIEW_ALLOWED_INCOMPLETE, allowed=True, operational=False,
        reasons=gate_b.reasons, missing=gate_b.missing)


# --------------------------------------------------------------------------------------
# Gate D — fabrication-ready drawing
# --------------------------------------------------------------------------------------
def _approval_ready(approval: ApprovalEvidence | None, field: str) -> list[str]:
    if approval is None:
        return [f"{COMPONENT_REFUSED_APPROVAL_MISSING}: {field} is not recorded."]
    reasons: list[str] = []
    if approval.source is None:
        reasons.append(
            f"{COMPONENT_REFUSED_APPROVAL_PROVENANCE_MISSING}: {field} has no traceable "
            "source address.")
    elif approval.source.field != field:
        reasons.append(
            f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: {field} cites a FieldSource for "
            f"{approval.source.field!r}.")
    return reasons


def assess_fabrication_ready(record: ComponentEvidence) -> GateResult:
    """D. A FABRICATION-READY drawing may be generated from OPERATIONAL evidence only.

    Requires A (admission + provenance), B (geometry), every mandatory field explicitly
    supported with provenance, a sourced weld requirement or NO_WELD_CONFIRMED, structured
    approval evidence, and a sourced fabrication mark or approved component mark.  A synthetic
    fixture may exercise D for tests but is marked operational=False and is never promotable.
    """
    gate_a = validate_evidence(record)
    if not gate_a.allowed:
        return GateResult(
            gate="D", status=GATE_D_FABRICATION_REFUSED, allowed=False, operational=False,
            reasons=gate_a.reasons, missing=gate_a.missing)
    gate_b = assess_geometry(record)
    reasons: list[str] = list(gate_b.reasons)
    missing: list[MissingEvidence] = list(gate_b.missing)
    all_missing = {item.field: item for item in missing_evidence(record)}
    for field, code in (
        ("bolt_quantity", COMPONENT_REFUSED_BOLT_SPEC_INVALID),
        ("bolt_size", COMPONENT_REFUSED_BOLT_SPEC_INVALID),
        ("bolt_grade", COMPONENT_REFUSED_BOLT_SPEC_INVALID),
        ("material_grade", COMPONENT_REFUSED_MATERIAL_GRADE_MISSING),
        ("quantity", COMPONENT_REFUSED_QUANTITY_MISSING),
    ):
        item = all_missing.get(field)
        if item is not None:
            missing.append(item)
            reasons.append(f"{code}: {item.detail}")
    for field in _MANDATORY_EVIDENCE_FIELDS:
        evidence = getattr(record, field)
        if evidence.classification != CLASS_EXPLICITLY_SUPPORTED:
            reasons.append(
                f"{COMPONENT_REFUSED_SCOPE_LIMITATION}: {field} is "
                f"{evidence.classification!r}, not {CLASS_EXPLICITLY_SUPPORTED!r}; a "
                "fabrication-ready drawing requires explicit support.")
        if not isinstance(evidence.source, FieldSource):
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISSING}: {field} has no FieldSource.")
    if record.weld_evidence is None:
        item = all_missing.get("weld_evidence")
        missing.append(item or MissingEvidence(
            "weld_evidence", COMPONENT_REFUSED_WELD_EVIDENCE_MISSING,
            "No sourced weld requirement or NO_WELD_CONFIRMED evidence is stated."))
        reasons.append(
            f"{COMPONENT_REFUSED_WELD_EVIDENCE_MISSING}: an absent weld call-out is not a "
            "no-weld instruction; a sourced weld requirement or NO_WELD_CONFIRMED evidence is "
            "required.")
    else:
        if record.weld_evidence.source is None:
            reasons.append(
                f"{COMPONENT_REFUSED_WELD_PROVENANCE_MISSING}: the weld evidence has no "
                "traceable source address.")
        if record.weld_evidence.source is not None \
                and record.weld_evidence.source.field != "weld_evidence":
            reasons.append(
                f"{COMPONENT_REFUSED_PROVENANCE_MISMATCH}: weld_evidence cites a FieldSource "
                f"for {record.weld_evidence.source.field!r}.")
    reasons.extend(_approval_ready(record.approval_evidence, "approval_evidence"))
    # Fabrication identity: a sourced source mark OR an approved component mark.
    mark = record.identity.source_fabrication_mark
    sourced_mark = (
        mark.classification == CLASS_EXPLICITLY_SUPPORTED
        and isinstance(mark.source, FieldSource)
        and mark.source.field == "source_fabrication_mark")
    approved_mark = (
        record.component_mark_approval is not None
        and record.component_mark_approval.source is not None
        and record.component_mark_approval.source.field == "component_mark_approval")
    if not sourced_mark and not approved_mark:
        item = all_missing.get("fabrication_mark")
        missing.append(item or MissingEvidence(
            "fabrication_mark", COMPONENT_REFUSED_FABRICATION_MARK_MISSING,
            "Neither a sourced source fabrication mark nor an approved SteelSpec component "
            "mark is recorded."))
        reasons.append(
            f"{COMPONENT_REFUSED_FABRICATION_MARK_MISSING}: a fabrication mark is required; "
            "the internal component_id is not a source fabrication mark.")
    if record.approval_status == APPROVAL_APPROVED_FOR_FABRICATION \
            and record.approval_evidence is None:
        reasons.append(
            f"{COMPONENT_REFUSED_APPROVAL_STATUS_STRING_NOT_EVIDENCE}: approval_status is "
            "'APPROVED_FOR_FABRICATION' but no structured approval evidence exists; the "
            "string is not evidence.")
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        return GateResult(
            gate="D", status=GATE_D_FABRICATION_REFUSED, allowed=False, operational=False,
            reasons=tuple(reasons), missing=tuple(missing))
    if isinstance(record.admission, SyntheticFixtureAdmission):
        return GateResult(
            gate="D", status=GATE_D_FABRICATION_READY_SYNTHETIC_FIXTURE,
            allowed=True, operational=False,
            reasons=("SYNTHETIC_FIXTURE — NOT OPERATIONAL EVIDENCE; the successful D path is "
                     "exercised only for this test record.",))
    return GateResult(
        gate="D", status=GATE_D_FABRICATION_READY, allowed=True, operational=True)


def require_operational_fabrication_ready(record: ComponentEvidence) -> ComponentEvidence:
    """Refuse synthetic/unadmitted evidence and any incomplete record; return an operational D pass."""
    if not isinstance(record, ComponentEvidence):
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_SCHEMA_INVALID,
            f"expected ComponentEvidence, got {type(record).__name__}.")
    if not isinstance(record.admission, OperationalSourceAdmission):
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_SYNTHETIC_NOT_OPERATIONAL,
            f"evidence_scope is {record.evidence_scope!r}; only an operational source "
            "admission can be promoted.")
    gate_d = assess_fabrication_ready(record)
    if not gate_d.allowed or not gate_d.operational:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_FABRICATION_NOT_READY,
            "; ".join(gate_d.reasons) or "the component is not fabrication-ready.")
    return record


# --------------------------------------------------------------------------------------
# Serialization / review record
# --------------------------------------------------------------------------------------
def component_evidence_dict(record: ComponentEvidence) -> dict[str, Any]:
    """The complete evidence record as a deterministic, JSON-ready mapping."""
    return record.as_dict()


def review_record(record: ComponentEvidence) -> dict[str, Any]:
    """The review record: evidence, all four gates, every missing fact, and the banner."""
    gates = {
        "A": validate_evidence(record).as_dict(),
        "B": assess_geometry(record).as_dict(),
        "C": assess_review_drawing(record).as_dict(),
        "D": assess_fabrication_ready(record).as_dict(),
    }
    fabrication = gates["D"]
    if fabrication["allowed"] and fabrication["operational"]:
        statement = "FABRICATION READY (OPERATIONAL EVIDENCE)"
    elif fabrication["allowed"]:
        statement = ("SYNTHETIC FIXTURE — FABRICATION RECIPE EXERCISED; "
                     "NOT OPERATIONAL EVIDENCE")
    else:
        statement = COMPONENT_REVIEW_STATEMENT
    return {
        "schema": COMPONENT_REVIEW_SCHEMA,
        "admission": record.admission.as_dict() if record.admission is not None else None,
        "evidence_scope": record.evidence_scope,
        "component": record.identity.as_dict(),
        "source": record.source.as_dict(),
        "approval_status": record.approval_status,
        "approval_evidence": (
            record.approval_evidence.as_dict()
            if record.approval_evidence is not None else None),
        "component_mark_approval": (
            record.component_mark_approval.as_dict()
            if record.component_mark_approval is not None else None),
        "weld_evidence": (
            record.weld_evidence.as_dict() if record.weld_evidence is not None else None),
        "fields": {field: evidence.as_dict() for field, evidence in _evidence_items(record)},
        "notes": list(record.notes),
        "gates": gates,
        "missing_evidence": [item.as_dict() for item in missing_evidence(record)],
        "fabrication_ready": bool(fabrication["allowed"] and fabrication["operational"]),
        "statement": statement,
    }


def write_review_record(record: ComponentEvidence, output_path: str | Path) -> Path:
    """Write the review record as deterministic JSON. The caller owns the path."""
    path = Path(output_path)
    path.write_text(
        json.dumps(review_record(record), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------
# Review artifact rendering — existing plate geometry and component PDF
# --------------------------------------------------------------------------------------
def _source_refs(record: ComponentEvidence) -> list[dict[str, Any]]:
    address = record.source.address
    return [{
        "drawing_id": address.drawing_id,
        "drawing_number": address.drawing_number,
        "revision": address.revision,
        "page": address.page_number,
        "document_sha256": record.source.document_sha256,
    }]


def _section_label(record: ComponentEvidence) -> str:
    return (f"{float(record.outline_length_mm.value):g}X"
            f"{float(record.outline_width_mm.value):g}X"
            f"{float(record.outline_thickness_mm.value):g}PL")


def _missing_note_lines(record: ComponentEvidence) -> tuple[str, ...]:
    """Every missing/unresolved property Gate D needs, one line each."""
    labels = {
        "outline_length_mm": "plate length",
        "outline_width_mm": "plate width",
        "outline_thickness_mm": "plate thickness",
        "hole_count": "hole count",
        "hole_diameter_mm": "hole diameter",
        "hole_centres_mm": "confirmed hole coordinates",
        "bolt_quantity": "bolt quantity",
        "bolt_size": "bolt size",
        "bolt_grade": "bolt grade",
        "material_grade": "steel grade",
        "quantity": "physical quantity",
        "weld_evidence": "weld requirement or NO_WELD_CONFIRMED evidence",
        "approval_evidence": "structured approval evidence",
        "fabrication_mark": "sourced fabrication mark or approved component mark",
        "admission": "operational source admission",
    }
    lines: list[str] = []
    seen: set[str] = set()
    for item in missing_evidence(record):
        key = item.field.split(".", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        if item.field.endswith(".provenance"):
            lines.append(f"MISSING: provenance for {labels.get(key, key)}.")
            continue
        label = labels.get(key, key.replace("_", " "))
        lines.append(f"MISSING: {label} — not established by the admitted structural evidence.")
    for field, evidence in _evidence_items(record):
        if evidence.classification != CLASS_SUPPORTED_WITH_SCOPE_LIMITATION:
            continue
        if evidence.source is None:
            continue
        limitation = evidence.source.scope_limitation or evidence.source.interpretation
        if limitation:
            label = labels.get(field, field.replace("_", " "))
            lines.append(f"SCOPE LIMITATION: {label} — {limitation}")
    return tuple(lines)


def _extra_info_lines(record: ComponentEvidence) -> tuple[str, ...]:
    lines: list[str] = [f"DETAIL: {record.source.address.detail_reference}"]
    if record.associated_members.stated:
        lines.append(f"ASSOCIATED MEMBERS: {record.associated_members.value}")
    if record.bolt_quantity.stated and record.bolt_size.stated and record.bolt_grade.stated:
        lines.append(
            f"BOLT CALL-OUT (SOURCE): {record.bolt_quantity.value} × "
            f"{record.bolt_size.value} {record.bolt_grade.value} — NOMINAL DESIGNATION ONLY; "
            "HOLE DIAMETER NOT STATED")
    return tuple(lines)


def write_review_artifact(
    record: ComponentEvidence,
    output_path: str | Path,
    *,
    date: Any = None,
) -> Path:
    """Render the review/detail sheet through the existing component PDF path.

    Whenever Gate D refuses, the sheet lists every missing/unresolved property — including
    when Gate B passes.  If B is insufficient the plate is built with NO HOLES; if B passes,
    the reviewed holes are placed exactly.  The exact NOT FOR FABRICATION banner is passed as
    the renderer's prominent `warning_banner`.
    """
    gate_c = assess_review_drawing(record)
    if not gate_c.allowed:
        raise ComponentEvidenceRefused(
            COMPONENT_REFUSED_REVIEW_NOT_ALLOWED,
            "; ".join(gate_c.reasons) or "the review drawing is not allowed.")
    gate_b = assess_geometry(record)
    gate_d = assess_fabrication_ready(record)

    from app.cad_engine.connections import (
        build_plate_with_hole_centres,
        build_plate_without_holes,
    )
    from app.drawing_generator.interface import generate_component_plate_detail_pdf

    length = float(record.outline_length_mm.value)
    width = float(record.outline_width_mm.value)
    thickness = float(record.outline_thickness_mm.value)
    mark = record.identity.component_id
    plate = {"width": length, "height": width, "thickness": thickness}
    description = record.identity.description.upper()

    if gate_b.allowed:
        holes = [
            {"x": float(centre[0]), "y": float(centre[1]),
             "diameter": float(record.hole_diameter_mm.value)}
            for centre in record.hole_centres_mm.value
        ]
        plate_solid = build_plate_with_hole_centres(plate, holes, mark)
        extra_info = _extra_info_lines(record)
        incomplete = None
        detail_title = f"{description} — COMPONENT DETAIL"
    else:
        plate_solid = build_plate_without_holes(plate, mark)
        extra_info = _extra_info_lines(record)
        incomplete = (
            "HOLES WITHHELD — hole diameter or confirmed hole coordinates are not "
            "established; every missing property is listed on this sheet.",)
        detail_title = f"{description} — INCOMPLETE REVIEW DETAIL"
    if not gate_d.allowed:
        extra_info = extra_info + _missing_note_lines(record)

    quantity = (record.quantity.value if record.quantity.stated
                and _is_positive_int(record.quantity.value) else 1)
    quantity_label = None if (record.quantity.stated
                              and _is_positive_int(record.quantity.value)) else "NOT STATED"
    material = (str(record.material_grade.value) if record.material_grade.stated else None)
    if not gate_d.allowed:
        warning_banner = COMPONENT_REVIEW_STATEMENT
        demonstrator_note = None
    elif isinstance(record.admission, SyntheticFixtureAdmission):
        warning_banner = None
        demonstrator_note = (
            "SYNTHETIC FIXTURE — COMPONENT DETAIL; NOT A REAL FABRICATION DRAWING")
    else:
        warning_banner = None
        demonstrator_note = "COMPONENT DETAIL — NOT A FABRICATION-READY PACKAGE"

    return generate_component_plate_detail_pdf(
        plate_solid,
        output_path,
        mark=mark,
        section=_section_label(record),
        length_mm=length,
        quantity=quantity,
        quantity_label=quantity_label,
        material=material,
        revision="A",
        date=date,
        drawing_number=f"COMP-{mark}",
        general_notes=None,
        incomplete_notes=incomplete,
        incomplete_source=(f"{record.source.document_name} "
                           f"{record.source.address.drawing_number} page "
                           f"{record.source.address.page_number} rev "
                           f"{record.source.address.revision} detail "
                           f"{record.source.address.detail_reference}"),
        detail_title=detail_title,
        extra_info_lines=extra_info,
        source_refs=_source_refs(record),
        demonstrator_note=demonstrator_note,
        warning_banner=warning_banner,
    )


# ======================================================================================
# M1.56H1 — SHARED PAGE-OBSERVATION CONTRACT
#
# One observation of ONE field on ONE admitted page.  The contract is shared by the
# structural and architectural disciplines; only the field-family authority policy differs.
# ======================================================================================
PAGE_OBSERVATION_SCHEMA = "steelspec-page-observation-1"
PAGE_OBSERVATION_VERSION = "1.0.0"

PAGE_OBSERVATION_VALID = "PAGE_OBSERVATION_VALID"
PAGE_OBSERVATION_INVALID = "PAGE_OBSERVATION_INVALID"

DISCIPLINE_STRUCTURAL = "STRUCTURAL"
DISCIPLINE_ARCHITECTURAL = "ARCHITECTURAL"
DISCIPLINES = (DISCIPLINE_STRUCTURAL, DISCIPLINE_ARCHITECTURAL)

OBSERVATION_KIND_TEXT = "TEXT"
OBSERVATION_KIND_VISUAL = "VISUAL"
OBSERVATION_KINDS = (OBSERVATION_KIND_TEXT, OBSERVATION_KIND_VISUAL)

EXTRACTION_TEXT_LAYER = "PDF_TEXT_LAYER"
EXTRACTION_VISION_MODEL = "VISION_MODEL"
EXTRACTION_HUMAN_VISUAL = "HUMAN_VISUAL"
EXTRACTION_DIMENSION_DERIVED = "DIMENSION_DERIVED"
EXTRACTION_RECORDED_SOURCE = "RECORDED_SOURCE"
EXTRACTION_METHODS = (
    EXTRACTION_TEXT_LAYER,
    EXTRACTION_VISION_MODEL,
    EXTRACTION_HUMAN_VISUAL,
    EXTRACTION_DIMENSION_DERIVED,
    EXTRACTION_RECORDED_SOURCE,
)

# Structural design authority.
FIELD_FAMILY_MEMBER_SECTION = "MEMBER_SECTION"
FIELD_FAMILY_STEEL_GRADE = "STEEL_GRADE"
FIELD_FAMILY_STRUCTURAL_CONNECTION = "STRUCTURAL_CONNECTION"
FIELD_FAMILY_BOLT = "BOLT"
FIELD_FAMILY_WELD = "WELD"
FIELD_FAMILY_PLATE = "PLATE"
FIELD_FAMILY_CONNECTION_GEOMETRY = "CONNECTION_GEOMETRY"
#: M1.56H4 — the printed member mark / role on a structural sheet (for example
#: ``B14 (STRINGER)``).  A member IDENTITY is deliberately distinct from a member
#: SECTION: a matching section size never establishes a matching member identity.
FIELD_FAMILY_MEMBER_IDENTITY = "MEMBER_IDENTITY"
#: M1.56H4 — a NUMERIC level printed on a structural sheet (for example ``FFL: 22.900``).
#: A drawing title or level name is not a numeric level and cannot be recorded here.
FIELD_FAMILY_STRUCTURAL_LEVEL = "STRUCTURAL_LEVEL"
#: M1.56H4 — the printed sheet identity (drawing number, revision, title) read from the
#: title block of a scanned structural sheet.  This is provenance, not design authority.
FIELD_FAMILY_SHEET_IDENTITY = "SHEET_IDENTITY"
#: M1.56H5 — a printed gridline reference on a structural sheet (for example a circled
#: numeric gridline ``5``).  Grid references are location evidence, not member design.
FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE = "STRUCTURAL_GRID_REFERENCE"
STRUCTURAL_FIELD_FAMILIES = (
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_STEEL_GRADE,
    FIELD_FAMILY_STRUCTURAL_CONNECTION,
    FIELD_FAMILY_BOLT,
    FIELD_FAMILY_WELD,
    FIELD_FAMILY_PLATE,
    FIELD_FAMILY_CONNECTION_GEOMETRY,
    FIELD_FAMILY_MEMBER_IDENTITY,
    FIELD_FAMILY_STRUCTURAL_LEVEL,
    FIELD_FAMILY_SHEET_IDENTITY,
    FIELD_FAMILY_STRUCTURAL_GRID_REFERENCE,
)

# Architectural coordination authority.
FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT = "ARCHITECTURAL_SETTING_OUT"
FIELD_FAMILY_FINISHED_FLOOR_LEVEL = "FINISHED_FLOOR_LEVEL"
FIELD_FAMILY_ARCHITECTURAL_DIMENSION = "ARCHITECTURAL_DIMENSION"
FIELD_FAMILY_OPENING = "OPENING"
FIELD_FAMILY_PENETRATION = "PENETRATION"
FIELD_FAMILY_CLEARANCE = "CLEARANCE"
FIELD_FAMILY_FACADE_CLADDING_INTERFACE = "FACADE_CLADDING_INTERFACE"
#: M1.56H3 — an architectural reference to steel that participates in the building
#: envelope, balustrades, handrails or other non-structural steel interfaces.  The
#: architectural drawing is authoritative for the interface/coordination requirement;
#: the structural design remains authoritative for the member's design.
FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE = "ARCHITECTURAL_STEEL_INTERFACE"
ARCHITECTURAL_FIELD_FAMILIES = (
    FIELD_FAMILY_ARCHITECTURAL_SETTING_OUT,
    FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
    FIELD_FAMILY_ARCHITECTURAL_DIMENSION,
    FIELD_FAMILY_OPENING,
    FIELD_FAMILY_PENETRATION,
    FIELD_FAMILY_CLEARANCE,
    FIELD_FAMILY_FACADE_CLADDING_INTERFACE,
    FIELD_FAMILY_ARCHITECTURAL_STEEL_INTERFACE,
)
FIELD_FAMILIES = STRUCTURAL_FIELD_FAMILIES + ARCHITECTURAL_FIELD_FAMILIES

INTENDED_USE_STRUCTURAL_DESIGN = "STRUCTURAL_DESIGN"
INTENDED_USE_STRUCTURAL_FABRICATION = "STRUCTURAL_FABRICATION"
INTENDED_USE_ARCHITECTURAL_COORDINATION = "ARCHITECTURAL_COORDINATION"
INTENDED_USE_CROSS_DISCIPLINE_COORDINATION = "CROSS_DISCIPLINE_COORDINATION"
INTENDED_USES = (
    INTENDED_USE_STRUCTURAL_DESIGN,
    INTENDED_USE_STRUCTURAL_FABRICATION,
    INTENDED_USE_ARCHITECTURAL_COORDINATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
)

#: The cross-discipline questions H3 will compare.  Naming them here keeps the authority
#: policy explicit without implementing the comparison in H1.
CROSS_DISCIPLINE_TOPICS = (
    "STEELWORK_POSITION_VS_SETTING_OUT",
    "STRUCTURAL_LEVELS_VS_FINISHED_FLOOR_LEVELS",
    "STEELWORK_VS_OPENINGS_AND_PENETRATIONS",
    "STRUCTURAL_GEOMETRY_VS_FACADE_AND_CLADDING",
)

REVIEW_NOT_REQUIRED = "NOT_REQUIRED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
REVIEW_AI_AWAITING_REVIEW = "AI_AWAITING_REVIEW"
REVIEW_HUMAN_CONFIRMED = "HUMAN_CONFIRMED"
REVIEW_HUMAN_REJECTED = "HUMAN_REJECTED"
REVIEW_STATUSES = (
    REVIEW_NOT_REQUIRED,
    REVIEW_REQUIRED,
    REVIEW_AI_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    REVIEW_HUMAN_REJECTED,
)

CONFIRMATION_HUMAN_REVIEW = "HUMAN_REVIEW"
CONFIRMATION_METHODS = (CONFIRMATION_HUMAN_REVIEW,)

COMPARISON_NOT_COMPARED = "NOT_COMPARED"
COMPARISON_AGREES = "AGREES"
COMPARISON_CONFLICTS = "CONFLICTS"
COMPARISON_UNRESOLVED = "UNRESOLVED"
COMPARISON_STATUSES = (
    COMPARISON_NOT_COMPARED,
    COMPARISON_AGREES,
    COMPARISON_CONFLICTS,
    COMPARISON_UNRESOLVED,
)

CONFLICT_NONE = "NONE"
CONFLICT_PRESENT = "PRESENT"
CONFLICT_UNRESOLVED = "UNRESOLVED"
CONFLICT_STATUSES = (CONFLICT_NONE, CONFLICT_PRESENT, CONFLICT_UNRESOLVED)

IMAGE_ROLE_PAGE = "PAGE_IMAGE"
IMAGE_ROLE_CROP = "CROP"
IMAGE_ROLES = (IMAGE_ROLE_PAGE, IMAGE_ROLE_CROP)

VALUE_STRING = "STRING"
VALUE_NUMBER = "NUMBER"
VALUE_LENGTH_MM = "LENGTH_MM"
VALUE_LEVEL_M = "LEVEL_M"
VALUE_INTEGER = "INTEGER"
VALUE_BOOLEAN = "BOOLEAN"
VALUE_ABSENT = "ABSENT"
VALUE_TYPES = (
    VALUE_STRING,
    VALUE_NUMBER,
    VALUE_LENGTH_MM,
    VALUE_LEVEL_M,
    VALUE_INTEGER,
    VALUE_BOOLEAN,
    VALUE_ABSENT,
)

AUTHORITY_GRANTED = "AUTHORITY_GRANTED"
AUTHORITY_COORDINATION_ONLY = "AUTHORITY_COORDINATION_ONLY"
AUTHORITY_REFUSED = "AUTHORITY_REFUSED"
AUTHORITY_UNVERIFIED = "AUTHORITY_UNVERIFIED"
AUTHORITY_POLICY_REVIEW_REQUIRED = "AUTHORITY_POLICY_REVIEW_REQUIRED"
AUTHORITY_STATUSES = (
    AUTHORITY_GRANTED,
    AUTHORITY_COORDINATION_ONLY,
    AUTHORITY_REFUSED,
    AUTHORITY_UNVERIFIED,
    AUTHORITY_POLICY_REVIEW_REQUIRED,
)

AUTHORITY_SCOPE_STRUCTURAL_DESIGN = "STRUCTURAL_DESIGN_AUTHORITY"
AUTHORITY_SCOPE_STRUCTURAL_FABRICATION = "STRUCTURAL_FABRICATION_AUTHORITY"
AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION = "ARCHITECTURAL_COORDINATION_AUTHORITY"
AUTHORITY_SCOPE_COORDINATION_ONLY = "CROSS_DISCIPLINE_COORDINATION_ONLY"
AUTHORITY_SCOPES = (
    AUTHORITY_SCOPE_STRUCTURAL_DESIGN,
    AUTHORITY_SCOPE_STRUCTURAL_FABRICATION,
    AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION,
    AUTHORITY_SCOPE_COORDINATION_ONLY,
)

PAGE_VERIFICATION_VERIFIED = "VERIFIED"
PAGE_VERIFICATION_SYNTHETIC_VERIFIED = "SYNTHETIC_FIXTURE_VERIFIED"
PAGE_VERIFICATION_AWAITING_REVIEW = "AWAITING_REVIEW"
PAGE_VERIFICATION_UNRESOLVED = "UNRESOLVED"
PAGE_VERIFICATION_REFUSED = "REFUSED"

PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID = "PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID"
PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID = "PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID"
PAGE_OBSERVATION_REFUSED_RECORD_CHANGED = "PAGE_OBSERVATION_REFUSED_RECORD_CHANGED"
PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED = \
    "PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED"
PAGE_OBSERVATION_REFUSED_SOURCE_ROLE = "PAGE_OBSERVATION_REFUSED_SOURCE_ROLE"
PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH = \
    "PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH"
PAGE_OBSERVATION_REFUSED_FIELD_MISMATCH = "PAGE_OBSERVATION_REFUSED_FIELD_MISMATCH"
PAGE_OBSERVATION_REFUSED_CLASSIFICATION_INVALID = \
    "PAGE_OBSERVATION_REFUSED_CLASSIFICATION_INVALID"
PAGE_OBSERVATION_REFUSED_VALUE_INVALID = "PAGE_OBSERVATION_REFUSED_VALUE_INVALID"
PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING = \
    "PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING"
PAGE_OBSERVATION_REFUSED_REVIEW_STATUS = "PAGE_OBSERVATION_REFUSED_REVIEW_STATUS"
PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION = \
    "PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION"
PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN = "PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN"
PAGE_OBSERVATION_REFUSED_CONFLICT = "PAGE_OBSERVATION_REFUSED_CONFLICT"
PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH = \
    "PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH"
PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH = \
    "PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH"
PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH = \
    "PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH"
PAGE_OBSERVATION_REFUSED_RENDER_SPEC = "PAGE_OBSERVATION_REFUSED_RENDER_SPEC"
PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH = "PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH"
PAGE_OBSERVATION_REFUSED_TEXT_LAYER_UNAVAILABLE = \
    "PAGE_OBSERVATION_REFUSED_TEXT_LAYER_UNAVAILABLE"
PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE = \
    "PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE"
PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE = \
    "PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE"
PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION = \
    "PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION"
PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW = \
    "PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW"
PAGE_OBSERVATION_REFUSED_UNRESOLVED = "PAGE_OBSERVATION_REFUSED_UNRESOLVED"
PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL = \
    "PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL"
PAGE_OBSERVATION_REFUSED_PAGE_ROTATION = "PAGE_OBSERVATION_REFUSED_PAGE_ROTATION"
PAGE_OBSERVATION_REFUSED_RENDER_FAILED = "PAGE_OBSERVATION_REFUSED_RENDER_FAILED"

PAGE_REVIEW_SCHEMA = "steelspec-page-observation-review-1"

#: The deterministic page renderer.  A verification re-render must use the SAME renderer
#: identity/version and DPI that the observation recorded; a different rasteriser is not
#: evidence about the same pixels.
PAGE_RENDERER = "pdf2image/poppler"
PAGE_RENDER_DPI = 72
PAGE_RENDER_FORMAT = "PNG"

_PAGE_OBSERVATION_ADMISSION_TOKEN = object()

_TOKEN_SPLIT = re.compile(r"[A-Za-z0-9.]+")


class PageObservationRefused(ValueError):
    """A page-observation operation was refused; `code` names the reason."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class TypedObservationValue:
    """A typed observed value.  `ABSENT` is the only type that carries no value."""

    value_type: str
    value: Any = None
    unit: str | None = None

    def __post_init__(self) -> None:
        if self.value_type not in VALUE_TYPES:
            raise ValueError(
                f"value_type must be one of {list(VALUE_TYPES)} (got {self.value_type!r}).")
        if self.value_type == VALUE_ABSENT:
            if self.value is not None:
                raise ValueError("an ABSENT typed value cannot carry a value.")
            if self.unit is not None:
                raise ValueError("an ABSENT typed value cannot carry a unit.")
            return
        if self.value is None:
            raise ValueError(f"a {self.value_type} typed value requires a value.")
        if self.value_type == VALUE_STRING:
            if _text(self.value) is None:
                raise ValueError("a STRING typed value must be a non-empty string.")
            if self.unit is not None:
                raise ValueError("a STRING typed value cannot carry a unit.")
        elif self.value_type == VALUE_NUMBER:
            if not _is_number(self.value):
                raise ValueError("a NUMBER typed value must be finite.")
            if self.unit is not None and _text(self.unit) is None:
                raise ValueError("a NUMBER unit must be a non-empty string or None.")
        elif self.value_type == VALUE_LENGTH_MM:
            if not _is_positive_number(self.value):
                raise ValueError("a LENGTH_MM typed value must be a positive, finite number.")
            if self.unit != "mm":
                raise ValueError("a LENGTH_MM typed value must state unit 'mm'.")
        elif self.value_type == VALUE_LEVEL_M:
            if not _is_number(self.value):
                raise ValueError("a LEVEL_M typed value must be finite.")
            if self.unit != "m":
                raise ValueError("a LEVEL_M typed value must state unit 'm'.")
        elif self.value_type == VALUE_INTEGER:
            if isinstance(self.value, bool) or not isinstance(self.value, int):
                raise ValueError("an INTEGER typed value must be a whole number.")
            if self.unit is not None:
                raise ValueError("an INTEGER typed value cannot carry a unit.")
        elif self.value_type == VALUE_BOOLEAN:
            if not isinstance(self.value, bool):
                raise ValueError("a BOOLEAN typed value must be True or False.")
            if self.unit is not None:
                raise ValueError("a BOOLEAN typed value cannot carry a unit.")

    def as_dict(self) -> dict[str, Any]:
        return {"value_type": self.value_type, "value": self.value, "unit": self.unit}


@dataclasses.dataclass(frozen=True)
class DimensionLink:
    """One preserved step in a dimension chain.  Arithmetic is not re-derived here."""

    from_reference: str
    to_reference: str
    operation: str
    value_mm: float
    source_observation_id: str
    notes: str | None = None

    def __post_init__(self) -> None:
        for name in ("from_reference", "to_reference", "operation", "source_observation_id"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"DimensionLink.{name} must be a non-empty string.")
        if self.operation not in ("DIRECT", "ADD", "SUBTRACT", "SCALE"):
            raise ValueError(
                "DimensionLink.operation must be one of DIRECT, ADD, SUBTRACT, SCALE "
                f"(got {self.operation!r}).")
        if not _is_number(self.value_mm):
            raise ValueError("DimensionLink.value_mm must be finite.")
        if self.notes is not None and _text(self.notes) is None:
            raise ValueError("DimensionLink.notes must be a non-empty string or None.")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class DimensionChain:
    """The preserved chain and scale assumption behind a measured/derived value."""

    links: tuple[DimensionLink, ...]
    scale_assumption: str
    unit: str = "mm"

    def __post_init__(self) -> None:
        if not isinstance(self.links, tuple) or not self.links:
            raise ValueError("DimensionChain.links must be a non-empty tuple.")
        if not all(isinstance(link, DimensionLink) for link in self.links):
            raise ValueError("every DimensionChain link must be a DimensionLink.")
        if _text(self.scale_assumption) is None:
            raise ValueError("DimensionChain.scale_assumption must be a non-empty string.")
        if self.unit != "mm":
            raise ValueError("DimensionChain.unit must be 'mm'.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "links": [link.as_dict() for link in self.links],
            "scale_assumption": self.scale_assumption,
            "unit": self.unit,
        }


@dataclasses.dataclass(frozen=True)
class RenderSpec:
    """The deterministic render identity a page/crop hash is only meaningful under."""

    renderer: str
    renderer_version: str
    dpi: int
    image_format: str = PAGE_RENDER_FORMAT

    def __post_init__(self) -> None:
        for name in ("renderer", "renderer_version"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"RenderSpec.{name} must be a non-empty string.")
        if isinstance(self.dpi, bool) or not isinstance(self.dpi, int) or not (1 <= self.dpi <= 600):
            raise ValueError("RenderSpec.dpi must be a whole number between 1 and 600.")
        if self.image_format != PAGE_RENDER_FORMAT:
            raise ValueError(
                f"RenderSpec.image_format must be {PAGE_RENDER_FORMAT!r} "
                f"(got {self.image_format!r}).")

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _pixel_rect_from_region(
    region: Sequence[float], width_px: int, height_px: int,
) -> tuple[int, int, int, int]:
    """The deterministic pixel rectangle of a normalised top-left region."""
    x0, y0, x1, y1 = region
    left = max(0, min(width_px, math.floor(float(x0) * width_px)))
    top = max(0, min(height_px, math.floor(float(y0) * height_px)))
    right = max(0, min(width_px, math.ceil(float(x1) * width_px)))
    bottom = max(0, min(height_px, math.ceil(float(y1) * height_px)))
    return (left, top, right, bottom)


@dataclasses.dataclass(frozen=True)
class ImageEvidence:
    """One rendered image identity: a reference, a hash, its pixels and render spec.

    `pixel_rect` for a CROP is relative to the full PAGE image, not to the crop.  `region`
    is (x0, y0, x1, y1) normalised to the rendered page with its origin at the TOP-LEFT
    and y increasing DOWN; the pixel rectangle is floor/ceil-derived from that region.
    The two must agree under `_pixel_rect_from_region`, so a caller cannot pair one
    region with a different rectangle.
    """

    role: str
    reference: str
    sha256: str
    width_px: int
    height_px: int
    render_spec: RenderSpec
    region: tuple[float, float, float, float] | None = None
    pixel_rect: tuple[int, int, int, int] | None = None
    page_width_px: int | None = None
    page_height_px: int | None = None

    def __post_init__(self) -> None:
        if self.role not in IMAGE_ROLES:
            raise ValueError(f"role must be one of {list(IMAGE_ROLES)} (got {self.role!r}).")
        if _text(self.reference) is None or "\n" in self.reference:
            raise ValueError("reference must be a non-empty single-line string.")
        if not _valid_sha(self.sha256):
            raise ValueError("sha256 must be a lowercase 64-character SHA-256.")
        for name in ("width_px", "height_px"):
            if not _is_positive_int(getattr(self, name)):
                raise ValueError(f"{name} must be a positive whole number.")
        if not isinstance(self.render_spec, RenderSpec):
            raise ValueError("render_spec must be a RenderSpec.")
        if self.role == IMAGE_ROLE_PAGE:
            if self.region is not None or self.pixel_rect is not None:
                raise ValueError("a PAGE_IMAGE cannot carry a crop region or pixel_rect.")
            if self.page_width_px is not None and self.page_width_px != self.width_px:
                raise ValueError("a PAGE_IMAGE page_width_px must equal width_px.")
            if self.page_height_px is not None and self.page_height_px != self.height_px:
                raise ValueError("a PAGE_IMAGE page_height_px must equal height_px.")
            return
        # CROP
        if self.region is None or not isinstance(self.region, (tuple, list)) \
                or len(self.region) != 4:
            raise ValueError("a CROP requires a (x0, y0, x1, y1) region.")
        try:
            region = tuple(float(item) for item in self.region)
        except (TypeError, ValueError) as error:
            raise ValueError("a CROP region must contain four real numbers.") from error
        x0, y0, x1, y1 = region
        if not (math.isfinite(x0) and math.isfinite(y0) and math.isfinite(x1)
                and math.isfinite(y1)):
            raise ValueError("a CROP region must be finite.")
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError("a CROP region must lie inside [0, 1] with x0 < x1 and y0 < y1.")
        if not _is_positive_int(self.page_width_px) or not _is_positive_int(self.page_height_px):
            raise ValueError("a CROP requires the full PAGE image dimensions.")
        if self.pixel_rect is None or not isinstance(self.pixel_rect, (tuple, list)) \
                or len(self.pixel_rect) != 4 \
                or not all(isinstance(item, int) and not isinstance(item, bool)
                           for item in self.pixel_rect):
            raise ValueError("a CROP requires a four-integer pixel_rect.")
        expected = _pixel_rect_from_region(region, self.page_width_px, self.page_height_px)
        if tuple(self.pixel_rect) != expected:
            raise ValueError(
                "the CROP pixel_rect does not equal the deterministic rectangle of its "
                f"region (expected {expected}, got {tuple(self.pixel_rect)}).")
        left, top, right, bottom = tuple(self.pixel_rect)
        if not (0 <= left < right <= self.page_width_px
                and 0 <= top < bottom <= self.page_height_px):
            raise ValueError("the CROP pixel_rect must lie inside the PAGE image.")
        if (self.width_px, self.height_px) != (right - left, bottom - top):
            raise ValueError(
                "the CROP width/height must equal its pixel_rect extent "
                f"({right - left}x{bottom - top}).")
        self_region = (x0, y0, x1, y1)
        object.__setattr__(self, "region", self_region)

    def as_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "reference": self.reference,
            "sha256": self.sha256,
            "width_px": self.width_px,
            "height_px": self.height_px,
            "region": list(self.region) if self.region is not None else None,
            "pixel_rect": list(self.pixel_rect) if self.pixel_rect is not None else None,
            "page_width_px": self.page_width_px,
            "page_height_px": self.page_height_px,
            "render_spec": self.render_spec.as_dict(),
        }


@dataclasses.dataclass(frozen=True)
class ObservationSource:
    """The page identity one observation is bound to, reusing M1.56G's `FieldSource`."""

    document_name: str
    page_count: int
    role: str
    field_source: FieldSource
    view_reference: str | None = None
    region_reference: str | None = None

    def __post_init__(self) -> None:
        if _text(self.document_name) is None:
            raise ValueError("document_name must be a non-empty string.")
        if not _is_positive_int(self.page_count):
            raise ValueError("page_count must be a positive whole number.")
        if self.role not in SOURCE_ROLES:
            raise ValueError(f"role must be one of {list(SOURCE_ROLES)} (got {self.role!r}).")
        if not isinstance(self.field_source, FieldSource):
            raise ValueError("field_source must be a FieldSource.")
        for name in ("view_reference", "region_reference"):
            value = getattr(self, name)
            if value is not None and _text(value) is None:
                raise ValueError(f"{name} must be a non-empty string or None.")

    @property
    def source_id(self) -> str:
        return self.field_source.source_id

    @property
    def document_sha256(self) -> str:
        return self.field_source.document_sha256

    @property
    def drawing_number(self) -> str:
        return self.field_source.drawing_number

    @property
    def revision(self) -> str:
        return self.field_source.revision

    @property
    def page_number(self) -> int:
        return self.field_source.page_number

    @property
    def detail_reference(self) -> str | None:
        return self.field_source.detail_reference

    @property
    def interpretation(self) -> str | None:
        return self.field_source.interpretation

    @property
    def scope_limitation(self) -> str | None:
        return self.field_source.scope_limitation

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_name": self.document_name,
            "page_count": self.page_count,
            "role": self.role,
            "field_source": self.field_source.as_dict(),
            "view_reference": self.view_reference,
            "region_reference": self.region_reference,
        }


@dataclasses.dataclass(frozen=True)
class ReviewerConfirmation:
    """A human confirmation carried in the SAME vocabulary as the review records.

    This is a structural carrier, not a second reviewer framework.  `reviewer_identity`
    is the authenticated reviewer id, `confirmed_at` the recorded timestamp, and
    `review_reference` the existing review/package/task reference.  Re-authenticating the
    reviewer remains the review store's boundary; this module never invents an identity.
    """

    reviewer_identity: str
    reviewer_role: str
    confirmed_at: str
    review_reference: str
    review_revision: int | None = None
    confirmation_method: str = CONFIRMATION_HUMAN_REVIEW
    notes: str | None = None

    def __post_init__(self) -> None:
        for name in ("reviewer_identity", "reviewer_role", "review_reference"):
            if _text(getattr(self, name)) is None:
                raise ValueError(f"ReviewerConfirmation.{name} must be a non-empty string.")
        if _text(self.confirmed_at) is None:
            raise ValueError("ReviewerConfirmation.confirmed_at must be a timestamp.")
        try:
            parsed = datetime.datetime.fromisoformat(self.confirmed_at)
        except ValueError as error:
            raise ValueError(
                "ReviewerConfirmation.confirmed_at must be an ISO-8601 timestamp.") from error
        if parsed.tzinfo is None:
            raise ValueError(
                "ReviewerConfirmation.confirmed_at must carry a timezone offset; a naive "
                "timestamp cannot identify when the confirmation was made.")
        if self.review_revision is not None and not _is_positive_int(self.review_revision):
            raise ValueError("review_revision must be a positive whole number or None.")
        if self.confirmation_method not in CONFIRMATION_METHODS:
            raise ValueError(
                f"confirmation_method must be one of {list(CONFIRMATION_METHODS)} "
                f"(got {self.confirmation_method!r}); an AI or self-declared confirmation "
                "is not a human confirmation.")
        if self.notes is not None and _text(self.notes) is None:
            raise ValueError("notes must be a non-empty string or None.")

    @classmethod
    def from_review_record(
        cls,
        record: Mapping[str, Any],
        *,
        reviewer_role: str,
        review_reference: str,
        confirmation_method: str = CONFIRMATION_HUMAN_REVIEW,
    ) -> "ReviewerConfirmation":
        """Adapt an existing review record's own fields, refusing missing human facts.

        The existing records name the reviewer `reviewer`, the timestamp `recorded_at`
        and the workflow revision `review_revision`.  Nothing is defaulted: an absent
        reviewer or timestamp is refused rather than replaced with a placeholder.
        """
        if not isinstance(record, Mapping):
            raise ValueError("record must be a mapping from an existing review record.")
        reviewer = record.get("reviewer")
        recorded_at = record.get("recorded_at")
        revision = record.get("review_revision")
        if _text(reviewer) is None:
            raise ValueError("the review record states no reviewer; none is invented here.")
        if _text(recorded_at) is None:
            raise ValueError("the review record states no recorded_at timestamp.")
        return cls(
            reviewer_identity=str(reviewer),
            reviewer_role=reviewer_role,
            confirmed_at=str(recorded_at),
            review_reference=review_reference,
            review_revision=revision if isinstance(revision, int)
            and not isinstance(revision, bool) else None,
            confirmation_method=confirmation_method,
        )

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class PageObservationAdmission:
    """Proof that a page observation's source passed the A006 registry for its discipline.

    `record_digest` binds the admission to the complete observation, so a later
    `dataclasses.replace` of any field fails validation until the record is re-admitted.
    `_token` is private; constructing this outside `admit_page_observation()` fails.
    """

    source_id: str
    document_sha256: str
    page_count: int
    role: str
    discipline: str
    record_digest: str
    _token: object = dataclasses.field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._token is not _PAGE_OBSERVATION_ADMISSION_TOKEN:
            raise ValueError(
                "PageObservationAdmission must be produced by admit_page_observation(); "
                "it cannot be constructed directly.")
        if _text(self.source_id) is None:
            raise ValueError("source_id must be a non-empty string.")
        if not _valid_sha(self.document_sha256):
            raise ValueError("document_sha256 must be a lowercase 64-character SHA-256.")
        if not _is_positive_int(self.page_count):
            raise ValueError("page_count must be a positive whole number.")
        if self.role not in SOURCE_ROLES:
            raise ValueError(f"role must be one of {list(SOURCE_ROLES)} (got {self.role!r}).")
        if self.discipline not in DISCIPLINES:
            raise ValueError(
                f"discipline must be one of {list(DISCIPLINES)} (got {self.discipline!r}).")
        if not _valid_sha(self.record_digest):
            raise ValueError("record_digest must be a lowercase 64-character SHA-256.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": "PAGE_OBSERVATION_SOURCE_ADMISSION",
            "source_id": self.source_id,
            "document_sha256": self.document_sha256,
            "page_count": self.page_count,
            "role": self.role,
            "discipline": self.discipline,
            "record_digest": self.record_digest,
        }


def _role_for_discipline(discipline: str) -> str | None:
    if discipline == DISCIPLINE_STRUCTURAL:
        return SOURCE_ROLE_DESIGN_STRUCTURAL
    if discipline == DISCIPLINE_ARCHITECTURAL:
        return SOURCE_ROLE_DESIGN_ARCHITECTURAL
    return None


@dataclasses.dataclass(frozen=True)
class PageObservation:
    """One field observed on ONE admitted page, in EITHER discipline.

    The record is immutable at the dataclass level and fingerprint-bound after admission.
    It carries the source identity, discipline, drawing/revision, page and detail/view/
    region references, a typed observed value, the exact text or visual observation, the
    deterministic page/crop image identities, extraction method/version, evidence
    classification, reviewer confirmation, comparison/conflict state, intended use,
    interpretation/scope limitation, and a deterministic observation fingerprint.
    """

    schema: str
    version: str
    admission: PageObservationAdmission | SyntheticFixtureAdmission | None
    observation_id: str
    discipline: str
    field_family: str
    intended_use: str
    field_name: str
    observed_value: TypedObservationValue
    observation_kind: str
    extraction_method: str
    extraction_version: str
    source: ObservationSource
    page_image: ImageEvidence
    crop_image: ImageEvidence
    evidence_classification: str
    review_status: str
    comparison_status: str
    conflict_status: str
    text_observation: str | None = None
    visual_observation: str | None = None
    revision_text_observation: str | None = None
    reviewer_confirmation: ReviewerConfirmation | None = None
    comparison_reference: str | None = None
    dimension_chain: DimensionChain | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.admission is not None and not isinstance(
                self.admission,
                (PageObservationAdmission, SyntheticFixtureAdmission)):
            raise ValueError(
                "admission must be a PageObservationAdmission, a "
                "SyntheticFixtureAdmission, or None.")
        if _text(self.observation_id) is None:
            raise ValueError("observation_id must be a non-empty string.")
        if self.discipline not in DISCIPLINES:
            raise ValueError(
                f"discipline must be one of {list(DISCIPLINES)} (got {self.discipline!r}).")
        if self.field_family not in FIELD_FAMILIES:
            raise ValueError(
                f"field_family must be one of {list(FIELD_FAMILIES)} "
                f"(got {self.field_family!r}).")
        if self.intended_use not in INTENDED_USES:
            raise ValueError(
                f"intended_use must be one of {list(INTENDED_USES)} "
                f"(got {self.intended_use!r}).")
        if _text(self.field_name) is None:
            raise ValueError("field_name must be a non-empty string.")
        if not isinstance(self.observed_value, TypedObservationValue):
            raise ValueError("observed_value must be a TypedObservationValue.")
        if self.observation_kind not in OBSERVATION_KINDS:
            raise ValueError(
                f"observation_kind must be one of {list(OBSERVATION_KINDS)} "
                f"(got {self.observation_kind!r}).")
        if self.extraction_method not in EXTRACTION_METHODS:
            raise ValueError(
                f"extraction_method must be one of {list(EXTRACTION_METHODS)} "
                f"(got {self.extraction_method!r}).")
        if _text(self.extraction_version) is None:
            raise ValueError("extraction_version must be a non-empty string.")
        if not isinstance(self.source, ObservationSource):
            raise ValueError("source must be an ObservationSource.")
        if not isinstance(self.page_image, ImageEvidence) \
                or self.page_image.role != IMAGE_ROLE_PAGE:
            raise ValueError("page_image must be a PAGE_IMAGE ImageEvidence.")
        if not isinstance(self.crop_image, ImageEvidence) \
                or self.crop_image.role != IMAGE_ROLE_CROP:
            raise ValueError("crop_image must be a CROP ImageEvidence.")
        if self.evidence_classification not in EVIDENCE_CLASSIFICATIONS:
            raise ValueError(
                f"evidence_classification must be one of {list(EVIDENCE_CLASSIFICATIONS)} "
                f"(got {self.evidence_classification!r}).")
        if self.review_status not in REVIEW_STATUSES:
            raise ValueError(
                f"review_status must be one of {list(REVIEW_STATUSES)} "
                f"(got {self.review_status!r}).")
        if self.comparison_status not in COMPARISON_STATUSES:
            raise ValueError(
                f"comparison_status must be one of {list(COMPARISON_STATUSES)} "
                f"(got {self.comparison_status!r}).")
        if self.conflict_status not in CONFLICT_STATUSES:
            raise ValueError(
                f"conflict_status must be one of {list(CONFLICT_STATUSES)} "
                f"(got {self.conflict_status!r}).")
        for name in ("text_observation", "visual_observation",
                     "revision_text_observation", "comparison_reference"):
            value = getattr(self, name)
            if value is not None and _text(value) is None:
                raise ValueError(f"{name} must be a non-empty string or None.")
        if self.reviewer_confirmation is not None and not isinstance(
                self.reviewer_confirmation, ReviewerConfirmation):
            raise ValueError("reviewer_confirmation must be a ReviewerConfirmation or None.")
        if self.dimension_chain is not None and not isinstance(
                self.dimension_chain, DimensionChain):
            raise ValueError("dimension_chain must be a DimensionChain or None.")
        if not isinstance(self.notes, tuple) or not all(
                isinstance(note, str) and note.strip() for note in self.notes):
            raise ValueError("notes must be a tuple of non-empty strings.")
        if isinstance(self.admission, PageObservationAdmission):
            expected_role = _role_for_discipline(self.discipline)
            if expected_role is None or self.admission.role != expected_role \
                    or self.admission.discipline != self.discipline:
                raise ValueError(
                    "a PageObservationAdmission must match the observation's discipline and "
                    "the design-source role that discipline requires.")

    @property
    def evidence_scope(self) -> str:
        if isinstance(self.admission, PageObservationAdmission):
            return EVIDENCE_SCOPE_OPERATIONAL
        if isinstance(self.admission, SyntheticFixtureAdmission):
            return EVIDENCE_SCOPE_SYNTHETIC_FIXTURE
        return EVIDENCE_SCOPE_UNADMITTED

    @property
    def interpretation(self) -> str | None:
        return self.source.interpretation

    @property
    def scope_limitation(self) -> str | None:
        return self.source.scope_limitation

    def as_dict(self) -> dict[str, Any]:
        payload = _page_observation_payload(self)
        payload["admission"] = (
            self.admission.as_dict() if self.admission is not None else None)
        payload["evidence_scope"] = self.evidence_scope
        payload["field_authority_policy"] = (
            field_authority_policy(self.field_family).as_dict()
            if field_authority_policy(self.field_family) is not None else None)
        return payload


def _page_observation_payload(record: PageObservation) -> dict[str, Any]:
    """Everything admission binds, excluding admission itself."""
    return {
        "schema": record.schema,
        "version": record.version,
        "observation_id": record.observation_id,
        "discipline": record.discipline,
        "field_family": record.field_family,
        "intended_use": record.intended_use,
        "field_name": record.field_name,
        "observed_value": record.observed_value.as_dict(),
        "observation_kind": record.observation_kind,
        "extraction_method": record.extraction_method,
        "extraction_version": record.extraction_version,
        "source": record.source.as_dict(),
        "page_image": record.page_image.as_dict(),
        "crop_image": record.crop_image.as_dict(),
        "evidence_classification": record.evidence_classification,
        "review_status": record.review_status,
        "comparison_status": record.comparison_status,
        "conflict_status": record.conflict_status,
        "text_observation": record.text_observation,
        "visual_observation": record.visual_observation,
        "revision_text_observation": record.revision_text_observation,
        "reviewer_confirmation": (
            record.reviewer_confirmation.as_dict()
            if record.reviewer_confirmation is not None else None),
        "comparison_reference": record.comparison_reference,
        "dimension_chain": (
            record.dimension_chain.as_dict()
            if record.dimension_chain is not None else None),
        "notes": list(record.notes),
    }


def observation_fingerprint(record: PageObservation) -> str:
    """A deterministic content fingerprint over everything page admission binds."""
    canonical = json.dumps(
        _page_observation_payload(record), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _page_source_admission(record: PageObservation) -> SourceAdmissionResult:
    """Submit the observation's page identity to the registered A006 source registry."""
    reasons: list[str] = []
    missing: list[MissingEvidence] = []
    if not isinstance(record, PageObservation):
        return SourceAdmissionResult(
            admitted=False, source_id=None, document_sha256=None, page_count=None, role=None,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID}: expected PageObservation, "
                     f"got {type(record).__name__}.",))
    source = record.source
    field_source = source.field_source
    source_id = field_source.source_id
    registered = DEFAULT_SOURCE_REGISTRY.by_id(source_id)
    if registered is None:
        missing.append(MissingEvidence(
            "source_id", PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED,
            f"Source id {source_id!r} is not registered."))
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: source id {source_id!r} is not "
            "in the admitted A006 source registry.")
    expected_role = _role_for_discipline(record.discipline)
    if expected_role is None:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH}: discipline "
            f"{record.discipline!r} has no design-source role.")
    classification = classify_source(
        ObservedSource(
            source_id=source_id,
            content_sha256=field_source.document_sha256,
            page_count=source.page_count,
            file_name=source.document_name,
        ),
        purpose=PURPOSE_DESIGN_GENERATION,
    )
    if classification.refusal_code is not None:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: "
            f"{classification.refusal_code}: {classification.statement}")
    elif expected_role is not None and classification.role != expected_role:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH}: the observation is "
            f"{record.discipline!r}, which requires a {expected_role!r} source; the "
            f"registered role is {classification.role!r}.")
    if registered is not None:
        if field_source.document_sha256 != registered.content_sha256:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH}: the field source hash is "
                f"not the registered hash of {registered.source_id!r}.")
        if source.page_count != registered.page_count:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: the document states "
                f"{source.page_count} page(s); the registered source has "
                f"{registered.page_count}.")
        if field_source.page_number > registered.page_count:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: page "
                f"{field_source.page_number} is outside the registered document "
                f"({registered.page_count} pages).")
    admitted = not reasons
    return SourceAdmissionResult(
        admitted=admitted,
        source_id=source_id,
        document_sha256=field_source.document_sha256,
        page_count=registered.page_count if registered is not None else source.page_count,
        role=registered.role if registered is not None else None,
        reasons=tuple(reasons),
        missing=tuple(missing),
    )


def _page_observation_reasons(
    record: PageObservation,
    admitted: SourceAdmissionResult | None,
    *,
    synthetic: bool = False,
) -> list[str]:
    """Shape, cross-field and provenance reasons.  Not a verification against bytes."""
    reasons: list[str] = []
    if record.schema != PAGE_OBSERVATION_SCHEMA \
            or record.version != PAGE_OBSERVATION_VERSION:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID}: expected "
            f"{PAGE_OBSERVATION_SCHEMA!r} version {PAGE_OBSERVATION_VERSION!r}, got "
            f"{record.schema!r} version {record.version!r}.")
    if record.admission is not None and not isinstance(
            record.admission, (PageObservationAdmission, SyntheticFixtureAdmission)):
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID}: admission is "
            f"{type(record.admission).__name__}.")
    if record.source.field_source.field != record.field_name:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_FIELD_MISMATCH}: the field source supports "
            f"{record.source.field_source.field!r}, not {record.field_name!r}.")
    if record.evidence_classification not in EVIDENCE_CLASSIFICATIONS:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_CLASSIFICATION_INVALID}: "
            f"{record.evidence_classification!r} is not supported.")
    value = record.observed_value
    if record.evidence_classification == CLASS_NOT_STATED:
        if value.value_type != VALUE_ABSENT:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_VALUE_INVALID}: a NOT_STATED observation must "
                f"carry an ABSENT typed value, not {value.value_type!r}.")
    elif record.evidence_classification in STATED_CLASSIFICATIONS:
        if value.value_type == VALUE_ABSENT:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_VALUE_INVALID}: a "
                f"{record.evidence_classification!r} observation must carry a typed value.")
    # The exact text or visual observation.
    if record.observation_kind == OBSERVATION_KIND_TEXT:
        if _text(record.text_observation) is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a TEXT observation needs "
                "the exact text that was observed.")
        if record.visual_observation is not None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a TEXT observation cannot "
                "also carry a visual observation.")
        if record.extraction_method not in (EXTRACTION_TEXT_LAYER, EXTRACTION_RECORDED_SOURCE):
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a TEXT observation must be "
                f"extracted from {EXTRACTION_TEXT_LAYER!r} or {EXTRACTION_RECORDED_SOURCE!r}.")
        if _text(record.revision_text_observation) is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE}: a TEXT observation must "
                "record the exact page text that establishes its revision; without it the "
                "revision is only an address, not evidence.")
        elif not _revision_on_page(
                record.revision_text_observation, record.source.revision):
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE}: the recorded revision "
                f"{record.source.revision!r} does not appear in the exact revision text "
                "the observation records.")
    else:
        if _text(record.visual_observation) is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a VISUAL observation needs "
                "the exact visual observation.")
        if record.extraction_method not in (
                EXTRACTION_VISION_MODEL, EXTRACTION_HUMAN_VISUAL,
                EXTRACTION_RECORDED_SOURCE, EXTRACTION_DIMENSION_DERIVED):
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a VISUAL observation must "
                f"be extracted by {EXTRACTION_VISION_MODEL!r}, "
                f"{EXTRACTION_HUMAN_VISUAL!r}, {EXTRACTION_RECORDED_SOURCE!r} or "
                f"{EXTRACTION_DIMENSION_DERIVED!r}.")
        if _text(record.source.view_reference) is None \
                and _text(record.source.region_reference) is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_OBSERVATION_MISSING}: a VISUAL observation must "
                "name the view or region it was read from.")
    # Review state and reviewer confirmation.
    if record.review_status == REVIEW_NOT_REQUIRED:
        if record.observation_kind == OBSERVATION_KIND_VISUAL:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVIEW_STATUS}: a VISUAL observation cannot be "
                "marked NOT_REQUIRED.")
    elif record.review_status == REVIEW_AI_AWAITING_REVIEW:
        if record.extraction_method != EXTRACTION_VISION_MODEL:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVIEW_STATUS}: AI_AWAITING_REVIEW is only a "
                f"{EXTRACTION_VISION_MODEL!r} state.")
    elif record.review_status in (REVIEW_HUMAN_CONFIRMED, REVIEW_HUMAN_REJECTED):
        if record.reviewer_confirmation is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION}: "
                f"{record.review_status!r} requires a ReviewerConfirmation with reviewer "
                "identity, timestamp and review reference.")
        elif record.reviewer_confirmation.confirmation_method \
                != CONFIRMATION_HUMAN_REVIEW:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION}: only a HUMAN_REVIEW "
                "confirmation can confirm an observation.")
    if record.reviewer_confirmation is not None \
            and record.review_status not in (REVIEW_HUMAN_CONFIRMED, REVIEW_HUMAN_REJECTED):
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_REVIEWER_CONFIRMATION}: a reviewer confirmation is "
            f"only valid in HUMAN_CONFIRMED or HUMAN_REJECTED, not "
            f"{record.review_status!r}.")
    # Comparison / conflict consistency.
    if record.comparison_status != COMPARISON_NOT_COMPARED \
            and _text(record.comparison_reference) is None:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_CONFLICT}: a compared observation must name the "
            "comparison reference.")
    if record.comparison_status == COMPARISON_AGREES \
            and record.conflict_status != CONFLICT_NONE:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_CONFLICT}: an AGREES comparison cannot carry a "
            "conflict.")
    if record.comparison_status == COMPARISON_CONFLICTS \
            and record.conflict_status == CONFLICT_NONE:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_CONFLICT}: a CONFLICTS comparison must carry a "
            "conflict status.")
    if record.conflict_status != CONFLICT_NONE \
            and record.comparison_status not in (
                COMPARISON_CONFLICTS, COMPARISON_UNRESOLVED):
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_CONFLICT}: a conflict must be the outcome of a "
            "CONFLICTS or UNRESOLVED comparison.")
    # Dimension chain.
    if record.extraction_method == EXTRACTION_DIMENSION_DERIVED \
            and record.dimension_chain is None:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN}: a DIMENSION_DERIVED observation "
            "must preserve its dimension chain and scale assumption.")
    # A scope-limited reading must state why.
    if record.evidence_classification == CLASS_SUPPORTED_WITH_SCOPE_LIMITATION:
        if _text(record.source.interpretation) is None \
                and _text(record.source.scope_limitation) is None:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_CLASSIFICATION_INVALID}: a scope-limited "
                "observation must state an interpretation or a scope limitation.")
    # Image evidence shape.
    if record.page_image.render_spec != record.crop_image.render_spec:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_RENDER_SPEC}: the page and crop must record the "
            "same renderer identity and DPI.")
    if record.crop_image.page_width_px != record.page_image.width_px \
            or record.crop_image.page_height_px != record.page_image.height_px:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_RENDER_SPEC}: the crop is not a crop of the recorded "
            "page image.")
    # Source admission.
    if admitted is not None:
        expected_role = _role_for_discipline(record.discipline)
        if expected_role is None or admitted.role != expected_role:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_DISCIPLINE_ROLE_MISMATCH}: the observation is "
                f"{record.discipline!r}; the admitted role is {admitted.role!r}.")
        if record.source.source_id != admitted.source_id:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: the observation cites "
                f"{record.source.source_id!r}, not the admitted {admitted.source_id!r}.")
        if record.source.document_sha256 != admitted.document_sha256:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH}: the observation cites a "
                "different document SHA-256 from the admitted source.")
        if admitted.page_count is not None \
                and record.source.page_number > admitted.page_count:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: page "
                f"{record.source.page_number} is outside the admitted document "
                f"({admitted.page_count} pages).")
    return list(dict.fromkeys(reasons))


def admit_page_observation(record: PageObservation) -> PageObservation:
    """Verify the registered source and shape, then bind an operational admission.

    This is the ONLY way to create an operational page observation.  It refuses an
    already-admitted record, a source whose role does not match the observation's
    discipline, an architectural source offered as structural (or vice versa), and any
    shape/provenance defect.  The bound digest invalidates the admission after any edit.
    """
    if not isinstance(record, PageObservation):
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID,
            f"expected PageObservation, got {type(record).__name__}.")
    if record.admission is not None:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID,
            f"record is already admitted as {record.evidence_scope!r}; admission runs once.")
    source = _page_source_admission(record)
    if not source.admitted:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED,
            "; ".join(source.reasons) or "the page source is not admitted.")
    reasons = _page_observation_reasons(record, admitted=source)
    if reasons:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID, "; ".join(reasons))
    admission = PageObservationAdmission(
        source_id=source.source_id or "",
        document_sha256=source.document_sha256 or "",
        page_count=source.page_count or 0,
        role=source.role or "",
        discipline=record.discipline,
        record_digest=observation_fingerprint(record),
        _token=_PAGE_OBSERVATION_ADMISSION_TOKEN,
    )
    return dataclasses.replace(record, admission=admission)


def as_synthetic_page_observation(
    record: PageObservation, fixture_id: str,
) -> PageObservation:
    """Bind an isolated SYNTHETIC admission.  It can never be operational.

    The synthetic path enforces the same shape and provenance contract but deliberately
    does not consult the registry.  It exists to exercise verification mechanics; it is
    never proof of real-world evidence verification.
    """
    if not isinstance(record, PageObservation):
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID,
            f"expected PageObservation, got {type(record).__name__}.")
    if record.admission is not None:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID,
            f"record is already admitted as {record.evidence_scope!r}; admission runs once.")
    reasons = _page_observation_reasons(record, admitted=None, synthetic=True)
    if reasons:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID, "; ".join(reasons))
    admission = SyntheticFixtureAdmission(
        fixture_id=fixture_id,
        record_digest=observation_fingerprint(record),
        _token=_SYNTHETIC_ADMISSION_TOKEN,
    )
    return dataclasses.replace(record, admission=admission)


def validate_page_observation(record: PageObservation) -> GateResult:
    """The page-observation admission gate.  A pass proves source identity, not bytes."""
    if not isinstance(record, PageObservation):
        return GateResult(
            gate="PAGE_OBSERVATION", status=PAGE_OBSERVATION_INVALID,
            allowed=False, operational=False,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID}: expected a "
                     f"PageObservation, got {type(record).__name__}.",))
    reasons: list[str] = []
    admitted: SourceAdmissionResult | None = None
    admission = record.admission
    if admission is None:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: the observation has no "
            "admission; a bare source address is not an admitted observation.")
    elif isinstance(admission, PageObservationAdmission):
        admitted = _page_source_admission(record)
        if not admitted.admitted:
            reasons.extend(admitted.reasons)
        else:
            expected = (
                admitted.source_id, admitted.document_sha256, admitted.page_count,
                admitted.role, record.discipline)
            actual = (
                admission.source_id, admission.document_sha256, admission.page_count,
                admission.role, admission.discipline)
            if expected != actual:
                reasons.append(
                    f"{PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID}: the admission does not "
                    "match the currently admitted source.")
            if observation_fingerprint(record) != admission.record_digest:
                reasons.append(
                    f"{PAGE_OBSERVATION_REFUSED_RECORD_CHANGED}: the observation no longer "
                    "matches its admission digest; a post-admission edit is refused.")
    elif isinstance(admission, SyntheticFixtureAdmission):
        if observation_fingerprint(record) != admission.record_digest:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_RECORD_CHANGED}: the synthetic observation no "
                "longer matches its admission digest.")
    else:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_ADMISSION_INVALID}: admission is "
            f"{type(admission).__name__}.")
    reasons.extend(_page_observation_reasons(record, admitted=admitted))
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        return GateResult(
            gate="PAGE_OBSERVATION", status=PAGE_OBSERVATION_INVALID,
            allowed=False, operational=False, reasons=tuple(reasons))
    return GateResult(
        gate="PAGE_OBSERVATION", status=PAGE_OBSERVATION_VALID,
        allowed=True, operational=False)


# --------------------------------------------------------------------------------------
# Deterministic page/crop rendering and page-text reading
# --------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def _poppler_version() -> str:
    try:
        result = subprocess.run(
            ["pdftoppm", "-v"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    text = f"{result.stderr or ''}\n{result.stdout or ''}"
    match = re.search(r"pdftoppm version ([^\s]+)", text)
    return match.group(1) if match else "unknown"


@functools.lru_cache(maxsize=8)
def _renderer_version() -> str:
    try:
        from importlib.metadata import version
        pdf2image_version = version("pdf2image")
    except Exception:  # noqa: BLE001 - a missing distribution is a version fact
        pdf2image_version = "unknown"
    try:
        from importlib.metadata import version
        pillow_version = version("Pillow")
    except Exception:  # noqa: BLE001
        pillow_version = "unknown"
    return (
        f"pdf2image={pdf2image_version};Pillow={pillow_version};"
        f"poppler={_poppler_version()}"
    )


def current_render_spec(dpi: int = PAGE_RENDER_DPI) -> RenderSpec:
    """The renderer identity a NEW observation must record on this machine."""
    return RenderSpec(
        renderer=PAGE_RENDERER,
        renderer_version=_renderer_version(),
        dpi=dpi,
        image_format=PAGE_RENDER_FORMAT,
    )


def _render_page_png(
    source_bytes: bytes | bytearray, page_number: int, dpi: int,
) -> tuple[bytes, tuple[int, int]]:
    from pdf2image import convert_from_bytes

    try:
        images = convert_from_bytes(
            bytes(source_bytes), dpi=dpi, fmt="png",
            first_page=page_number, last_page=page_number,
        )
    except Exception as error:  # noqa: BLE001 - the rasteriser's failure is a refusal
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_RENDER_FAILED,
            f"page {page_number} could not be rendered deterministically "
            f"({type(error).__name__}).",
        ) from error
    if len(images) != 1:
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_RENDER_FAILED,
            f"the renderer returned {len(images)} image(s) for one page.",
        )
    image = images[0]
    buffer = io.BytesIO()
    image.save(buffer, format=PAGE_RENDER_FORMAT)
    return buffer.getvalue(), (int(image.width), int(image.height))


def _crop_png(
    page_png: bytes, pixel_rect: tuple[int, int, int, int],
) -> tuple[bytes, tuple[int, int]]:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(page_png)) as page:
            crop = page.crop(tuple(pixel_rect))
            buffer = io.BytesIO()
            crop.save(buffer, format=PAGE_RENDER_FORMAT)
            return buffer.getvalue(), (int(crop.width), int(crop.height))
    except Exception as error:  # noqa: BLE001
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_RENDER_FAILED,
            f"the crop {pixel_rect!r} could not be produced ({type(error).__name__}).",
        ) from error


def page_image_evidence(
    source_bytes: bytes | bytearray,
    page_number: int,
    *,
    dpi: int = PAGE_RENDER_DPI,
    reference: str | None = None,
    source_id: str | None = None,
) -> ImageEvidence:
    """Render ONE page deterministically and return its image identity."""
    spec = current_render_spec(dpi)
    png, size = _render_page_png(source_bytes, page_number, dpi)
    digest = hashlib.sha256(png).hexdigest()
    ref = reference or (
        f"page:{(source_id or digest[:12])}:{page_number}:dpi={dpi}")
    return ImageEvidence(
        role=IMAGE_ROLE_PAGE,
        reference=ref,
        sha256=digest,
        width_px=size[0],
        height_px=size[1],
        render_spec=spec,
        page_width_px=size[0],
        page_height_px=size[1],
    )


def page_and_crop_image_evidence_with_bytes(
    source_bytes: bytes | bytearray,
    page_number: int,
    region: Sequence[float],
    *,
    dpi: int = PAGE_RENDER_DPI,
    reference_prefix: str | None = None,
    source_id: str | None = None,
) -> tuple[ImageEvidence, ImageEvidence, bytes, bytes]:
    """Render ONE page ONCE, derive its crop, and return both images and their identities."""
    spec = current_render_spec(dpi)
    page_png, size = _render_page_png(source_bytes, page_number, dpi)
    page_digest = hashlib.sha256(page_png).hexdigest()
    prefix = reference_prefix or f"{(source_id or page_digest[:12])}:{page_number}"
    page = ImageEvidence(
        role=IMAGE_ROLE_PAGE,
        reference=f"page:{prefix}:dpi={dpi}",
        sha256=page_digest,
        width_px=size[0],
        height_px=size[1],
        render_spec=spec,
        page_width_px=size[0],
        page_height_px=size[1],
    )
    region_tuple = (float(region[0]), float(region[1]), float(region[2]), float(region[3]))
    pixel_rect = _pixel_rect_from_region(region_tuple, size[0], size[1])
    crop_png, crop_size = _crop_png(page_png, pixel_rect)
    crop = ImageEvidence(
        role=IMAGE_ROLE_CROP,
        reference=f"crop:{prefix}:{region_tuple}",
        sha256=hashlib.sha256(crop_png).hexdigest(),
        width_px=crop_size[0],
        height_px=crop_size[1],
        render_spec=spec,
        region=region_tuple,
        pixel_rect=pixel_rect,
        page_width_px=size[0],
        page_height_px=size[1],
    )
    return page, crop, page_png, crop_png


def page_and_crop_image_evidence(
    source_bytes: bytes | bytearray,
    page_number: int,
    region: Sequence[float],
    *,
    dpi: int = PAGE_RENDER_DPI,
    reference_prefix: str | None = None,
    source_id: str | None = None,
) -> tuple[ImageEvidence, ImageEvidence]:
    """Render ONE page ONCE, then derive its deterministic crop identity."""
    page, crop, _, _ = page_and_crop_image_evidence_with_bytes(
        source_bytes, page_number, region, dpi=dpi,
        reference_prefix=reference_prefix, source_id=source_id)
    return page, crop


def crop_image_evidence(
    source_bytes: bytes | bytearray,
    page_number: int,
    region: Sequence[float],
    *,
    dpi: int = PAGE_RENDER_DPI,
    reference_prefix: str | None = None,
    source_id: str | None = None,
) -> ImageEvidence:
    """The crop identity only.  The page is rendered once inside this call."""
    _, crop = page_and_crop_image_evidence(
        source_bytes, page_number, region, dpi=dpi,
        reference_prefix=reference_prefix, source_id=source_id)
    return crop


def _page_facts_bytes(
    payload: bytes | bytearray, page_number: int,
) -> dict[str, Any]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(bytes(payload)))
    except Exception as error:  # noqa: BLE001
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_RENDER_FAILED,
            f"the source is not a readable PDF ({type(error).__name__}).",
        ) from error
    count = len(reader.pages)
    if not (1 <= page_number <= count):
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED,
            f"page {page_number} is not a page of the source ({count} page(s)).")
    page = reader.pages[page_number - 1]
    rotation = int(getattr(page, "rotation", 0) or 0) % 360
    box = page.mediabox
    return {
        "page_count": count,
        "rotation": rotation,
        "width_pt": float(box.width),
        "height_pt": float(box.height),
        "mediabox": [float(box.left), float(box.bottom),
                     float(box.right), float(box.top)],
    }


def _page_text_bytes(payload: bytes | bytearray, page_number: int) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(bytes(payload)))
        page = reader.pages[page_number - 1]
        return " ".join((page.extract_text() or "").split())
    except Exception as error:  # noqa: BLE001
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_TEXT_LAYER_UNAVAILABLE,
            f"page {page_number} has no readable text layer "
            f"({type(error).__name__}).",
        ) from error


def _normalised_text(value: Any) -> str:
    return " ".join(str(value).split())


def _revision_on_page(text: str, revision: str) -> bool:
    """Whether the stated revision is present in the page's own text.

    A short revision token is matched as a TOKEN, not as a substring, so \"B\" does not
    match the B in \"building\".  A longer revision label is matched as normalised text.
    """
    needle = _normalised_text(revision).casefold()
    if not needle:
        return False
    tokens = {token.casefold() for token in _TOKEN_SPLIT.findall(text)}
    if " " not in needle and needle in tokens:
        return True
    return needle in _normalised_text(text).casefold()


# --------------------------------------------------------------------------------------
# Verification against the admitted PDF bytes
# --------------------------------------------------------------------------------------
PAGE_OBSERVATION_REFUSED_NOT_VERIFIED = "PAGE_OBSERVATION_REFUSED_NOT_VERIFIED"


@dataclasses.dataclass(frozen=True)
class PageObservationVerification:
    """The result of re-deriving every page fact from the admitted PDF bytes.

    `operational_verified` is true ONLY for a real (non-synthetic) operational
    observation that passed every check.  A synthetic fixture may pass the mechanics but
    is never operational, and an observation awaiting human review is never verified.
    """

    status: str
    operational_verified: bool
    source_admitted: bool
    document_hash_matches: bool
    page_image_hash_matches: bool
    crop_image_hash_matches: bool
    text_observation_matches: bool | None
    drawing_number_on_page: bool | None
    revision_on_page: bool | None
    reviewer_confirmation_valid: bool
    dimension_chain_valid: bool
    classification_stated: bool
    reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "operational_verified": self.operational_verified,
            "source_admitted": self.source_admitted,
            "document_hash_matches": self.document_hash_matches,
            "page_image_hash_matches": self.page_image_hash_matches,
            "crop_image_hash_matches": self.crop_image_hash_matches,
            "text_observation_matches": self.text_observation_matches,
            "drawing_number_on_page": self.drawing_number_on_page,
            "revision_on_page": self.revision_on_page,
            "reviewer_confirmation_valid": self.reviewer_confirmation_valid,
            "dimension_chain_valid": self.dimension_chain_valid,
            "classification_stated": self.classification_stated,
            "reasons": list(self.reasons),
        }


def _verification(
    status: str,
    *,
    reasons: Sequence[str] = (),
    operational_verified: bool = False,
    source_admitted: bool = False,
    document_hash_matches: bool = False,
    page_image_hash_matches: bool = False,
    crop_image_hash_matches: bool = False,
    text_observation_matches: bool | None = None,
    drawing_number_on_page: bool | None = None,
    revision_on_page: bool | None = None,
    reviewer_confirmation_valid: bool = False,
    dimension_chain_valid: bool = False,
    classification_stated: bool = False,
) -> PageObservationVerification:
    return PageObservationVerification(
        status=status,
        operational_verified=operational_verified,
        source_admitted=source_admitted,
        document_hash_matches=document_hash_matches,
        page_image_hash_matches=page_image_hash_matches,
        crop_image_hash_matches=crop_image_hash_matches,
        text_observation_matches=text_observation_matches,
        drawing_number_on_page=drawing_number_on_page,
        revision_on_page=revision_on_page,
        reviewer_confirmation_valid=reviewer_confirmation_valid,
        dimension_chain_valid=dimension_chain_valid,
        classification_stated=classification_stated,
        reasons=tuple(dict.fromkeys(reasons)),
    )


def verify_page_observation(
    observation: PageObservation,
    source_bytes: bytes | bytearray,
    *,
    expected_source_sha256: str | None = None,
) -> PageObservationVerification:
    """Re-derive the source, page, crop and text facts from the admitted PDF bytes.

    A bare address is not proof.  The bytes must hash to the admitted document, the page
    image and crop must hash to deterministic re-renders under the recorded renderer
    identity/version/DPI, an exact text observation must appear in the page's own text,
    and the drawing number/revision must be present on that page.  A conflict stays
    unresolved; visual interpretation awaits a human confirmation.
    """
    if not isinstance(observation, PageObservation):
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_SCHEMA_INVALID}: expected a "
                     f"PageObservation, got {type(observation).__name__}.",))
    gate = validate_page_observation(observation)
    if not gate.allowed:
        return _verification(
            PAGE_VERIFICATION_REFUSED, reasons=gate.reasons)
    if not isinstance(source_bytes, (bytes, bytearray)):
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH}: the source must be "
                     "the admitted PDF bytes, not an address or a path.",))
    computed = source_document_sha256_of_bytes(source_bytes)
    reasons: list[str] = []
    if expected_source_sha256 is not None and computed != expected_source_sha256:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH}: the supplied source hashes "
            f"to {computed}, not the expected {expected_source_sha256}.")
    if computed != observation.source.document_sha256:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH}: the supplied source hashes "
            f"to {computed}, not the observed {observation.source.document_sha256}.")
    if reasons:
        return _verification(PAGE_VERIFICATION_REFUSED, reasons=reasons)
    document_hash_matches = True

    synthetic = isinstance(observation.admission, SyntheticFixtureAdmission)
    source_admitted = False
    if not synthetic:
        admitted = _page_source_admission(observation)
        if not admitted.admitted or admitted.document_sha256 != computed:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True,
                reasons=admitted.reasons or (
                    f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: the source is not "
                    "admitted.",))
        source_admitted = True

    stored_spec = observation.page_image.render_spec
    current_spec = current_render_spec(stored_spec.dpi)
    if stored_spec.renderer != current_spec.renderer \
            or stored_spec.renderer_version != current_spec.renderer_version:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=document_hash_matches,
            source_admitted=source_admitted,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_RENDER_SPEC}: the observation was rendered "
                     f"by {stored_spec.renderer!r} version "
                     f"{stored_spec.renderer_version!r}; this machine renders with "
                     f"{current_spec.renderer!r} version "
                     f"{current_spec.renderer_version!r}. A different rasteriser is not "
                     "evidence about the same pixels.",))
    try:
        facts = _page_facts_bytes(source_bytes, observation.source.page_number)
    except PageObservationRefused as error:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{error.code}: {error.detail}",))
    if facts["page_count"] != observation.source.page_count:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_SOURCE_NOT_ADMITTED}: the source has "
                     f"{facts['page_count']} page(s), but the observation records "
                     f"{observation.source.page_count}.",))
    if facts["rotation"] != 0:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_PAGE_ROTATION}: page "
                     f"{observation.source.page_number} declares /Rotate "
                     f"{facts['rotation']}; the recorded top-left crop coordinates cannot "
                     "be mapped without a rotation this contract will not guess.",))
    try:
        page_png, page_size = _render_page_png(
            source_bytes, observation.source.page_number, stored_spec.dpi)
    except PageObservationRefused as error:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{error.code}: {error.detail}",))
    if page_size != (observation.page_image.width_px, observation.page_image.height_px):
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH}: the re-render "
                     f"is {page_size[0]}x{page_size[1]} px, but the observation records "
                     f"{observation.page_image.width_px}x"
                     f"{observation.page_image.height_px}.",))
    page_hash = hashlib.sha256(page_png).hexdigest()
    if page_hash != observation.page_image.sha256:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH}: the page image "
                     f"re-renders to {page_hash}, not "
                     f"{observation.page_image.sha256}.",))
    page_image_hash_matches = True

    crop = observation.crop_image
    expected_rect = _pixel_rect_from_region(
        crop.region or (0.0, 0.0, 1.0, 1.0), page_size[0], page_size[1])
    if crop.page_width_px != page_size[0] or crop.page_height_px != page_size[1] \
            or tuple(crop.pixel_rect or ()) != expected_rect:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH}: the recorded "
                     "crop rectangle is not the deterministic rectangle of its region on "
                     "the re-rendered page.",))
    try:
        crop_png, crop_size = _crop_png(page_png, expected_rect)
    except PageObservationRefused as error:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True,
            reasons=(f"{error.code}: {error.detail}",))
    if crop_size != (crop.width_px, crop.height_px):
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH}: the crop "
                     f"re-renders to {crop_size[0]}x{crop_size[1]} px, but the observation "
                     f"records {crop.width_px}x{crop.height_px}.",))
    crop_hash = hashlib.sha256(crop_png).hexdigest()
    if crop_hash != crop.sha256:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH}: the crop "
                     f"re-renders to {crop_hash}, not {crop.sha256}.",))
    crop_image_hash_matches = True

    text_observation_matches: bool | None = None
    drawing_number_on_page: bool | None = None
    revision_on_page: bool | None = None
    if observation.observation_kind == OBSERVATION_KIND_TEXT:
        try:
            page_text = _page_text_bytes(source_bytes, observation.source.page_number)
        except PageObservationRefused as error:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                reasons=(f"{error.code}: {error.detail}",))
        if not page_text:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_TEXT_LAYER_UNAVAILABLE}: page "
                         f"{observation.source.page_number} has no text layer, so an exact "
                         "text observation cannot be verified.",))
        page_text_folded = _normalised_text(page_text).casefold()
        observed = _normalised_text(observation.text_observation).casefold()
        text_observation_matches = bool(observed) and observed in page_text_folded
        if not text_observation_matches:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                text_observation_matches=False,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_TEXT_MISMATCH}: the exact text "
                         f"{observation.text_observation!r} does not appear in the page's "
                         "own text layer.",))
        drawing = _normalised_text(observation.source.drawing_number).casefold()
        drawing_number_on_page = bool(drawing) and drawing in page_text_folded
        if not drawing_number_on_page:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                text_observation_matches=True, drawing_number_on_page=False,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_DRAWING_NUMBER_NOT_ON_PAGE}: drawing "
                         f"{observation.source.drawing_number!r} does not appear on the "
                         "page's own text layer.",))
        revision_text = observation.revision_text_observation
        revision_text_matches = (
            _text(revision_text) is not None
            and _normalised_text(revision_text).casefold() in page_text_folded)
        revision_on_page = bool(
            revision_text_matches
            and _revision_on_page(revision_text, observation.source.revision))
        if not revision_on_page:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                text_observation_matches=True, drawing_number_on_page=True,
                revision_on_page=False,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_REVISION_NOT_ON_PAGE}: revision "
                         f"{observation.source.revision!r} is not established by the "
                         "recorded revision text on the page's own text layer.",))

    dimension_chain_valid = (
        observation.dimension_chain is not None
        and bool(observation.dimension_chain.links)
        and _text(observation.dimension_chain.scale_assumption) is not None)
    if observation.extraction_method == EXTRACTION_DIMENSION_DERIVED \
            and not dimension_chain_valid:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True, crop_image_hash_matches=True,
            text_observation_matches=text_observation_matches,
            drawing_number_on_page=drawing_number_on_page,
            revision_on_page=revision_on_page,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_DIMENSION_CHAIN}: a DIMENSION_DERIVED "
                     "observation has no preserved dimension chain.",))

    classification_stated = (
        observation.evidence_classification in STATED_CLASSIFICATIONS)
    reviewer_confirmation_valid = False
    awaiting_review = False
    unresolved = False
    if observation.conflict_status != CONFLICT_NONE \
            or observation.comparison_status in (
                COMPARISON_CONFLICTS, COMPARISON_UNRESOLVED):
        unresolved = True
    if observation.evidence_classification == CLASS_AMBIGUOUS_OR_CONFLICTED:
        unresolved = True
    if observation.evidence_classification == CLASS_NOT_STATED:
        unresolved = True
    if observation.review_status == REVIEW_AI_AWAITING_REVIEW:
        awaiting_review = True
    elif observation.review_status == REVIEW_REQUIRED:
        awaiting_review = True
    elif observation.review_status == REVIEW_HUMAN_REJECTED:
        return _verification(
            PAGE_VERIFICATION_REFUSED,
            document_hash_matches=True, source_admitted=source_admitted,
            page_image_hash_matches=True, crop_image_hash_matches=True,
            text_observation_matches=text_observation_matches,
            drawing_number_on_page=drawing_number_on_page,
            revision_on_page=revision_on_page,
            reasons=(f"{PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION}: the observation was "
                     "rejected by its reviewer.",))
    elif observation.review_status == REVIEW_HUMAN_CONFIRMED:
        if observation.reviewer_confirmation is None:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                text_observation_matches=text_observation_matches,
                drawing_number_on_page=drawing_number_on_page,
                revision_on_page=revision_on_page,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION}: "
                         "HUMAN_CONFIRMED carries no reviewer identity, timestamp and "
                         "review reference.",))
        reviewer_confirmation_valid = True
    elif observation.review_status == REVIEW_NOT_REQUIRED:
        if observation.observation_kind == OBSERVATION_KIND_VISUAL:
            return _verification(
                PAGE_VERIFICATION_REFUSED,
                document_hash_matches=True, source_admitted=source_admitted,
                page_image_hash_matches=True, crop_image_hash_matches=True,
                text_observation_matches=text_observation_matches,
                drawing_number_on_page=drawing_number_on_page,
                revision_on_page=revision_on_page,
                reasons=(f"{PAGE_OBSERVATION_REFUSED_REVIEW_STATUS}: a visual observation "
                         "cannot be NOT_REQUIRED.",))
    if observation.observation_kind == OBSERVATION_KIND_VISUAL \
            and observation.review_status != REVIEW_HUMAN_CONFIRMED:
        awaiting_review = True
    if observation.evidence_classification == CLASS_REQUIRES_ENGINEER_CONFIRMATION \
            and not reviewer_confirmation_valid:
        awaiting_review = True

    reasons = []
    if unresolved:
        reasons.append(
            f"{PAGE_OBSERVATION_REFUSED_UNRESOLVED}: a conflicting or ambiguous "
            "observation is not admitted as stated evidence.")
    if awaiting_review:
        if observation.review_status == REVIEW_AI_AWAITING_REVIEW:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_AI_AWAITING_REVIEW}: the observation is AI "
                "extraction awaiting review; it is not human-confirmed evidence.")
        elif observation.observation_kind == OBSERVATION_KIND_VISUAL \
                and not reviewer_confirmation_valid:
            reasons.append(
                f"{PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION}: a visual observation "
                "requires a HUMAN_CONFIRMED reviewer record.")
    common = dict(
        document_hash_matches=True,
        source_admitted=source_admitted,
        page_image_hash_matches=True,
        crop_image_hash_matches=True,
        text_observation_matches=text_observation_matches,
        drawing_number_on_page=drawing_number_on_page,
        revision_on_page=revision_on_page,
        reviewer_confirmation_valid=reviewer_confirmation_valid,
        dimension_chain_valid=dimension_chain_valid,
        classification_stated=classification_stated,
    )
    if unresolved:
        return _verification(
            PAGE_VERIFICATION_UNRESOLVED, reasons=reasons, **common)
    if awaiting_review:
        return _verification(
            PAGE_VERIFICATION_AWAITING_REVIEW, reasons=reasons, **common)
    if synthetic:
        return _verification(
            PAGE_VERIFICATION_SYNTHETIC_VERIFIED,
            reasons=(
                "SYNTHETIC_FIXTURE — the verification mechanics passed, but this is not "
                "operational evidence and can never be promoted.",),
            **common)
    return _verification(
        PAGE_VERIFICATION_VERIFIED, operational_verified=True, **common)


def require_operational_page_observation(
    observation: PageObservation,
    source_bytes: bytes | bytearray,
    *,
    expected_source_sha256: str | None = None,
) -> PageObservationVerification:
    """Refuse synthetic/unadmitted/awaiting/unresolved evidence; return a verified pass."""
    verification = verify_page_observation(
        observation, source_bytes, expected_source_sha256=expected_source_sha256)
    if verification.operational_verified:
        return verification
    if isinstance(observation.admission, SyntheticFixtureAdmission):
        raise PageObservationRefused(
            PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL,
            f"evidence_scope is {observation.evidence_scope!r}; only an operational source "
            "admission can be promoted.")
    code = PAGE_OBSERVATION_REFUSED_NOT_VERIFIED
    if verification.status == PAGE_VERIFICATION_AWAITING_REVIEW:
        code = PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION
    elif verification.status == PAGE_VERIFICATION_UNRESOLVED:
        code = PAGE_OBSERVATION_REFUSED_UNRESOLVED
    raise PageObservationRefused(
        code, "; ".join(verification.reasons) or "the page observation is not verified.")


# --------------------------------------------------------------------------------------
# Discipline-aware field-family authority
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class FieldAuthorityPolicy:
    """The explicit policy for ONE field family: who governs it and what it may support."""

    field_family: str
    governing_discipline: str
    permitted_uses: tuple[str, ...]
    fabrication_authority_possible: bool

    def __post_init__(self) -> None:
        if self.field_family not in FIELD_FAMILIES:
            raise ValueError(
                f"field_family must be one of {list(FIELD_FAMILIES)} "
                f"(got {self.field_family!r}).")
        if self.governing_discipline not in DISCIPLINES:
            raise ValueError(
                f"governing_discipline must be one of {list(DISCIPLINES)} "
                f"(got {self.governing_discipline!r}).")
        if not isinstance(self.permitted_uses, tuple) or not self.permitted_uses \
                or any(use not in INTENDED_USES for use in self.permitted_uses):
            raise ValueError(
                f"permitted_uses must be a non-empty tuple drawn from {list(INTENDED_USES)}.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "field_family": self.field_family,
            "governing_discipline": self.governing_discipline,
            "permitted_uses": list(self.permitted_uses),
            "fabrication_authority_possible": self.fabrication_authority_possible,
        }


_STRUCTURAL_USES = (
    INTENDED_USE_STRUCTURAL_DESIGN,
    INTENDED_USE_STRUCTURAL_FABRICATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
)
_ARCHITECTURAL_USES = (
    INTENDED_USE_ARCHITECTURAL_COORDINATION,
    INTENDED_USE_CROSS_DISCIPLINE_COORDINATION,
)

FIELD_FAMILY_AUTHORITY: dict[str, FieldAuthorityPolicy] = {
    family: FieldAuthorityPolicy(
        field_family=family,
        governing_discipline=DISCIPLINE_STRUCTURAL,
        permitted_uses=_STRUCTURAL_USES,
        fabrication_authority_possible=True,
    )
    for family in STRUCTURAL_FIELD_FAMILIES
}
FIELD_FAMILY_AUTHORITY.update({
    family: FieldAuthorityPolicy(
        field_family=family,
        governing_discipline=DISCIPLINE_ARCHITECTURAL,
        permitted_uses=_ARCHITECTURAL_USES,
        fabrication_authority_possible=False,
    )
    for family in ARCHITECTURAL_FIELD_FAMILIES
})


def field_authority_policy(field_family: str) -> FieldAuthorityPolicy | None:
    """The policy for a field family, or None when the family is not classified."""
    return FIELD_FAMILY_AUTHORITY.get(field_family)


@dataclasses.dataclass(frozen=True)
class FieldAuthority:
    """The outcome of the field-family authority policy for ONE observation/use pair."""

    field_family: str
    intended_use: str
    observation_discipline: str | None
    governing_discipline: str | None
    authority_scope: str | None
    allowed: bool
    fabrication_authority: bool
    overrides_other_discipline: bool
    status: str
    reasons: tuple[str, ...] = ()
    policy_review_required: bool = False

    def __post_init__(self) -> None:
        if self.status not in AUTHORITY_STATUSES:
            raise ValueError(
                f"status must be one of {list(AUTHORITY_STATUSES)} (got {self.status!r}).")
        if self.authority_scope is not None and self.authority_scope not in AUTHORITY_SCOPES:
            raise ValueError(
                f"authority_scope must be one of {list(AUTHORITY_SCOPES)} or None "
                f"(got {self.authority_scope!r}).")

    def as_dict(self) -> dict[str, Any]:
        return {
            "field_family": self.field_family,
            "intended_use": self.intended_use,
            "observation_discipline": self.observation_discipline,
            "governing_discipline": self.governing_discipline,
            "authority_scope": self.authority_scope,
            "allowed": self.allowed,
            "fabrication_authority": self.fabrication_authority,
            "overrides_other_discipline": self.overrides_other_discipline,
            "status": self.status,
            "reasons": list(self.reasons),
            "policy_review_required": self.policy_review_required,
        }


def assess_observation_authority(
    observation: PageObservation,
    *,
    verification: PageObservationVerification | None = None,
    intended_use: str | None = None,
) -> FieldAuthority:
    """Decide authority by FIELD FAMILY and INTENDED USE, never by discipline alone.

    A structural drawing does not automatically win an architectural question, and an
    architectural drawing can never satisfy structural fabrication authority.  Cross-
    discipline uses are COORDINATION ONLY: they never grant fabrication authority and
    never let one discipline silently override the other.
    """
    if not isinstance(observation, PageObservation):
        return FieldAuthority(
            field_family="UNKNOWN", intended_use=intended_use or "UNKNOWN",
            observation_discipline=None, governing_discipline=None,
            authority_scope=None, allowed=False, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_REFUSED,
            reasons=("the authority input is not a PageObservation.",))
    use = intended_use if intended_use is not None else observation.intended_use
    policy = field_authority_policy(observation.field_family)
    if policy is None:
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=None, authority_scope=None,
            allowed=False, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_POLICY_REVIEW_REQUIRED,
            reasons=(f"field family {observation.field_family!r} has no authority policy; "
                     "the decision is reported for policy review rather than guessed.",),
            policy_review_required=True)
    if use not in INTENDED_USES:
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=None, allowed=False, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_POLICY_REVIEW_REQUIRED,
            reasons=(f"intended use {use!r} is not in the authority vocabulary; the "
                     "decision is reported for policy review rather than guessed.",),
            policy_review_required=True)
    if verification is None or not verification.operational_verified:
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=None, allowed=False, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_UNVERIFIED,
            reasons=("the observation is not operationally verified against its admitted "
                     "source bytes; authority is never granted from an address or a "
                     "synthetic fixture.",))
    if use not in policy.permitted_uses:
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=None, allowed=False, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_REFUSED,
            reasons=(f"{observation.field_family!r} is governed by "
                     f"{policy.governing_discipline!r} and may not support {use!r}.",))
    if use == INTENDED_USE_CROSS_DISCIPLINE_COORDINATION:
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=AUTHORITY_SCOPE_COORDINATION_ONLY,
            allowed=True, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_COORDINATION_ONLY,
            reasons=("cross-discipline use is coordination evidence only; it never grants "
                     "fabrication authority and never overrides the other discipline.",))
    if use in (INTENDED_USE_STRUCTURAL_DESIGN, INTENDED_USE_STRUCTURAL_FABRICATION):
        if policy.governing_discipline != DISCIPLINE_STRUCTURAL:
            return FieldAuthority(
                field_family=observation.field_family, intended_use=use,
                observation_discipline=observation.discipline,
                governing_discipline=policy.governing_discipline,
                authority_scope=None, allowed=False, fabrication_authority=False,
                overrides_other_discipline=False,
                status=AUTHORITY_REFUSED,
                reasons=(f"the field family is governed by "
                         f"{policy.governing_discipline!r}, not structural design.",))
        if observation.discipline != DISCIPLINE_STRUCTURAL \
                or observation.source.role != SOURCE_ROLE_DESIGN_STRUCTURAL:
            return FieldAuthority(
                field_family=observation.field_family, intended_use=use,
                observation_discipline=observation.discipline,
                governing_discipline=policy.governing_discipline,
                authority_scope=None, allowed=False, fabrication_authority=False,
                overrides_other_discipline=False,
                status=AUTHORITY_REFUSED,
                reasons=(f"architectural evidence ({observation.discipline!r}/"
                         f"{observation.source.role!r}) cannot satisfy structural "
                         f"{use!r} authority.",))
        fabrication = use == INTENDED_USE_STRUCTURAL_FABRICATION
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=(
                AUTHORITY_SCOPE_STRUCTURAL_FABRICATION if fabrication
                else AUTHORITY_SCOPE_STRUCTURAL_DESIGN),
            allowed=True, fabrication_authority=fabrication,
            overrides_other_discipline=False,
            status=AUTHORITY_GRANTED,
            reasons=("the field family, observation discipline, intended use and admitted "
                     "design-source role agree.",))
    if use == INTENDED_USE_ARCHITECTURAL_COORDINATION:
        if policy.governing_discipline != DISCIPLINE_ARCHITECTURAL:
            return FieldAuthority(
                field_family=observation.field_family, intended_use=use,
                observation_discipline=observation.discipline,
                governing_discipline=policy.governing_discipline,
                authority_scope=None, allowed=False, fabrication_authority=False,
                overrides_other_discipline=False,
                status=AUTHORITY_REFUSED,
                reasons=(f"the field family is governed by "
                         f"{policy.governing_discipline!r}, not architectural "
                         "coordination; structural evidence does not override an "
                         "architectural requirement.",))
        if observation.discipline != DISCIPLINE_ARCHITECTURAL \
                or observation.source.role != SOURCE_ROLE_DESIGN_ARCHITECTURAL:
            return FieldAuthority(
                field_family=observation.field_family, intended_use=use,
                observation_discipline=observation.discipline,
                governing_discipline=policy.governing_discipline,
                authority_scope=None, allowed=False, fabrication_authority=False,
                overrides_other_discipline=False,
                status=AUTHORITY_REFUSED,
                reasons=(f"structural evidence ({observation.discipline!r}/"
                         f"{observation.source.role!r}) cannot satisfy architectural "
                         "coordination authority.",))
        return FieldAuthority(
            field_family=observation.field_family, intended_use=use,
            observation_discipline=observation.discipline,
            governing_discipline=policy.governing_discipline,
            authority_scope=AUTHORITY_SCOPE_ARCHITECTURAL_COORDINATION,
            allowed=True, fabrication_authority=False,
            overrides_other_discipline=False,
            status=AUTHORITY_GRANTED,
            reasons=("the field family, observation discipline, intended use and admitted "
                     "architectural design-source role agree.",))
    return FieldAuthority(
        field_family=observation.field_family, intended_use=use,
        observation_discipline=observation.discipline,
        governing_discipline=policy.governing_discipline,
        authority_scope=None, allowed=False, fabrication_authority=False,
        overrides_other_discipline=False,
        status=AUTHORITY_POLICY_REVIEW_REQUIRED,
        reasons=(f"intended use {use!r} has no implemented authority branch; the decision "
                 "is reported for policy review rather than guessed.",),
        policy_review_required=True)


# --------------------------------------------------------------------------------------
# Serialization and the real Sarsfield examples
# --------------------------------------------------------------------------------------
def page_observation_dict(
    observation: PageObservation,
    *,
    verification: PageObservationVerification | None = None,
) -> dict[str, Any]:
    """The complete observation, its verification (if supplied) and its authority policy."""
    payload = observation.as_dict()
    payload["verification"] = (
        verification.as_dict() if verification is not None else None)
    payload["authority"] = assess_observation_authority(
        observation, verification=verification).as_dict()
    return payload


def page_observation_record(
    observation: PageObservation,
    *,
    verification: PageObservationVerification | None = None,
) -> dict[str, Any]:
    """A deterministic review record for one page observation."""
    payload = page_observation_dict(observation, verification=verification)
    return {
        "schema": PAGE_REVIEW_SCHEMA,
        "observation": payload,
        "verification": (
            verification.as_dict() if verification is not None else None),
        "authority": assess_observation_authority(
            observation, verification=verification).as_dict(),
        "statement": (
            "A page observation is evidence about ONE field on ONE admitted page. It is "
            "not engineering approval, not a fabrication instruction and not a substitute "
            "for the existing component gates."
        ),
    }


@functools.lru_cache(maxsize=1)
def _pypdf_version() -> str:
    try:
        from importlib.metadata import version
        return version("pypdf")
    except Exception:  # noqa: BLE001
        return "unknown"


#: The real registered Sarsfield architectural A1 source.  These values come from the
#: existing A006 registry; they are not re-typed hashes.
_A1_REGISTERED = DEFAULT_SOURCE_REGISTRY.by_id(A1_ARCHITECTURAL_SOURCE_ID)
assert _A1_REGISTERED is not None  # the registry is a closed, load-time constant
SARSFIELD_ARCHITECTURAL_A1_DOCUMENT_NAME = _A1_REGISTERED.file_name
SARSFIELD_ARCHITECTURAL_A1_DOCUMENT_SHA256 = _A1_REGISTERED.content_sha256
SARSFIELD_ARCHITECTURAL_A1_PAGE_COUNT = _A1_REGISTERED.page_count
SARSFIELD_ARCHITECTURAL_A1_DRAWING_NUMBER = "AC-00.01"
SARSFIELD_ARCHITECTURAL_A1_PAGE_NUMBER = 2
SARSFIELD_ARCHITECTURAL_A1_REVISION = "B"
SARSFIELD_ARCHITECTURAL_A1_DETAIL_REFERENCE = "AC-00.01"
SARSFIELD_ARCHITECTURAL_A1_REGION = (0.380545, 0.358815, 0.430318, 0.389013)
SARSFIELD_ARCHITECTURAL_A1_TEXT = "Upper FFL 25.900"
SARSFIELD_ARCHITECTURAL_A1_REVISION_TEXT = "B 16/03/2018 B construction16/03/18"
SARSFIELD_ARCHITECTURAL_A1_LEVEL_M = 25.900
SARSFIELD_ARCHITECTURAL_A1_FIELD_NAME = "upper_level_finished_floor_level"

SARSFIELD_STRUCTURAL_D32_REGION = (0.48, 0.55, 0.68, 0.72)
SARSFIELD_STRUCTURAL_D32_FIELD_NAME = "connection_plate_outline"
SARSFIELD_STRUCTURAL_D32_VISUAL = (
    "Detail 32/S102 prints '2 - M20 8.8/S BOLTS' and '150x80x6 CLEAT'.")
SARSFIELD_STRUCTURAL_D32_VALUE = "150x80x6 CLEAT"


def sarsfield_architectural_a1_ffl_observation(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> PageObservation:
    """A REAL architectural observation: the main-level FFL text on A1 sheet AC-00.01.

    The A1 architectural set has a text layer, so this observation is an EXACT text
    observation and is mechanically verifiable against the page's own text.  It carries
    ARCHITECTURAL/ARCHITECTURAL_COORDINATION authority and can never satisfy structural
    fabrication authority.
    """
    page_image, crop_image = page_and_crop_image_evidence(
        source_bytes,
        SARSFIELD_ARCHITECTURAL_A1_PAGE_NUMBER,
        SARSFIELD_ARCHITECTURAL_A1_REGION,
        dpi=dpi,
        reference_prefix=(
            f"{A1_ARCHITECTURAL_SOURCE_ID}:"
            f"{SARSFIELD_ARCHITECTURAL_A1_PAGE_NUMBER}"),
        source_id=A1_ARCHITECTURAL_SOURCE_ID,
    )
    field_source = FieldSource(
        source_id=A1_ARCHITECTURAL_SOURCE_ID,
        document_sha256=SARSFIELD_ARCHITECTURAL_A1_DOCUMENT_SHA256,
        drawing_number=SARSFIELD_ARCHITECTURAL_A1_DRAWING_NUMBER,
        page_number=SARSFIELD_ARCHITECTURAL_A1_PAGE_NUMBER,
        revision=SARSFIELD_ARCHITECTURAL_A1_REVISION,
        field=SARSFIELD_ARCHITECTURAL_A1_FIELD_NAME,
        detail_reference=SARSFIELD_ARCHITECTURAL_A1_DETAIL_REFERENCE,
        location="proposed site & location plan — upper level FFL annotation",
        interpretation=(
            "The page's own text layer prints 'Upper FFL 25.900' at the main-level "
            "finished-floor-level annotation."),
    )
    source = ObservationSource(
        document_name=SARSFIELD_ARCHITECTURAL_A1_DOCUMENT_NAME,
        page_count=SARSFIELD_ARCHITECTURAL_A1_PAGE_COUNT,
        role=SOURCE_ROLE_DESIGN_ARCHITECTURAL,
        field_source=field_source,
        view_reference="AC-00.01 proposed site & location plan",
        region_reference="Upper FFL 25.900 annotation",
    )
    return PageObservation(
        schema=PAGE_OBSERVATION_SCHEMA,
        version=PAGE_OBSERVATION_VERSION,
        admission=None,
        observation_id="SARSFIELD-A1-AC-00.01-UPPER-FFL-25.900",
        discipline=DISCIPLINE_ARCHITECTURAL,
        field_family=FIELD_FAMILY_FINISHED_FLOOR_LEVEL,
        intended_use=INTENDED_USE_ARCHITECTURAL_COORDINATION,
        field_name=SARSFIELD_ARCHITECTURAL_A1_FIELD_NAME,
        observed_value=TypedObservationValue(
            VALUE_LEVEL_M, SARSFIELD_ARCHITECTURAL_A1_LEVEL_M, "m"),
        observation_kind=OBSERVATION_KIND_TEXT,
        extraction_method=EXTRACTION_TEXT_LAYER,
        extraction_version=f"pypdf-{_pypdf_version()}",
        source=source,
        page_image=page_image,
        crop_image=crop_image,
        evidence_classification=CLASS_EXPLICITLY_SUPPORTED,
        review_status=REVIEW_NOT_REQUIRED,
        comparison_status=COMPARISON_NOT_COMPARED,
        conflict_status=CONFLICT_NONE,
        text_observation=SARSFIELD_ARCHITECTURAL_A1_TEXT,
        revision_text_observation=SARSFIELD_ARCHITECTURAL_A1_REVISION_TEXT,
        notes=(
            "Real registered architectural source; exact text-layer observation.",
            "A finished floor level is architectural coordination authority, not "
            "structural design or fabrication authority.",
        ),
    )


def sarsfield_architectural_a1_ffl_admitted(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> PageObservation:
    """The admitted A1 FFL observation."""
    return admit_page_observation(
        sarsfield_architectural_a1_ffl_observation(source_bytes, dpi=dpi))


def sarsfield_structural_d32_observation(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> PageObservation:
    """A REAL structural observation: the Detail 32/S102 cleat call-out on S401 p12.

    The structural design PDF is a scanned sheet with no text layer, so this is a VISUAL
    observation.  It is recorded exactly as the existing M1.56G operational record reads
    it, but it is NOT human-confirmed: verification can prove the page and crop pixels,
    while the visual reading remains awaiting a human reviewer.
    """
    page_image, crop_image = page_and_crop_image_evidence(
        source_bytes,
        D32_PAGE_NUMBER,
        SARSFIELD_STRUCTURAL_D32_REGION,
        dpi=dpi,
        reference_prefix=f"{D32_SOURCE_ID}:{D32_PAGE_NUMBER}",
        source_id=D32_SOURCE_ID,
    )
    field_source = FieldSource(
        source_id=D32_SOURCE_ID,
        document_sha256=D32_DOCUMENT_SHA256,
        drawing_number=D32_DRAWING_NUMBER,
        page_number=D32_PAGE_NUMBER,
        revision=D32_REVISION,
        field=SARSFIELD_STRUCTURAL_D32_FIELD_NAME,
        detail_reference=D32_DETAIL_REFERENCE,
        interpretation=(
            "The call-out at Detail 32/S102 reads '2 - M20 8.8/S BOLTS' and "
            "'150x80x6 CLEAT'."),
        scope_limitation=(
            "The structural source is a scanned sheet with no text layer; this visual "
            "reading is awaiting human confirmation and is not fabrication authority."),
    )
    source = ObservationSource(
        document_name=D32_DOCUMENT_NAME,
        page_count=D32_DOCUMENT_PAGE_COUNT,
        role=SOURCE_ROLE_DESIGN_STRUCTURAL,
        field_source=field_source,
        view_reference="DETAIL 32",
        region_reference="Detail 32/S102 call-out and label",
    )
    return PageObservation(
        schema=PAGE_OBSERVATION_SCHEMA,
        version=PAGE_OBSERVATION_VERSION,
        admission=None,
        observation_id="SARSFIELD-S401-DETAIL-32-S102-CLEAT-CALLOUT",
        discipline=DISCIPLINE_STRUCTURAL,
        field_family=FIELD_FAMILY_STRUCTURAL_CONNECTION,
        intended_use=INTENDED_USE_STRUCTURAL_FABRICATION,
        field_name=SARSFIELD_STRUCTURAL_D32_FIELD_NAME,
        observed_value=TypedObservationValue(
            VALUE_STRING, SARSFIELD_STRUCTURAL_D32_VALUE),
        observation_kind=OBSERVATION_KIND_VISUAL,
        extraction_method=EXTRACTION_RECORDED_SOURCE,
        extraction_version="M1.56G component_evidence.d32_evidence()",
        source=source,
        page_image=page_image,
        crop_image=crop_image,
        evidence_classification=CLASS_REQUIRES_ENGINEER_CONFIRMATION,
        review_status=REVIEW_REQUIRED,
        comparison_status=COMPARISON_NOT_COMPARED,
        conflict_status=CONFLICT_NONE,
        visual_observation=SARSFIELD_STRUCTURAL_D32_VISUAL,
        notes=(
            "Real registered structural source; the sheet is scanned and has no text "
            "layer.",
            "The page and crop pixels can be verified, but the visual reading is not "
            "human-confirmed and D32 remains fabrication-refused.",
        ),
    )


def sarsfield_structural_d32_admitted(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> PageObservation:
    """The admitted S401 Detail 32/S102 observation (visual, awaiting review)."""
    return admit_page_observation(
        sarsfield_structural_d32_observation(source_bytes, dpi=dpi))
