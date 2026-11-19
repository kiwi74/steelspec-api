"""N1.1A — evidence promotion guard (pure, deterministic).

This module is the first, shadow-mode stage of the N1.1 promotion guard.  It
decides whether one evidence claim may be treated as an established design fact,
a derived value, a candidate, an approval-required item or a blocked claim.

It is deliberately pure: no I/O, no PDF, no database, no M39/M40 import.  It
reuses the repository's evidence-status vocabulary (``field_evidence_status``)
and mirrors the existing authority vocabulary (``visual_clarification.domain``);
a test pins the authority names so the two cannot drift.

The module does NOT enforce anything in M39.  M39 continues to emit its current
``established_values``.  The shadow runner passes the same inputs through this
guard and records what it would decide.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    validate_status,
)
from app.cad_engine.evidence_vocabulary import (
    ConfirmationRecord,
    EvidenceDisposition,
    promotion_to_user_facing,
)

# ---------------------------------------------------------------------------
# Authority vocabulary — mirror of app.visual_clarification.domain
# ---------------------------------------------------------------------------
# A focused test (test_authority_vocabulary_is_pinned) asserts these strings
# equal the visual-clarification constants.  Mirroring avoids importing the
# visual-clarification package (and its service/store wiring) into a pure
# cad-engine module.
AUTHORITY_SOURCE_SUPPORTED = "SOURCE_SUPPORTED"
AUTHORITY_AI_EXTRACTED = "AI_EXTRACTED_AWAITING_REVIEW"
AUTHORITY_AI_AWAITING_REVIEW = "AI_AWAITING_REVIEW"
AUTHORITY_DERIVED = "DERIVED_BY_STEELSPEC"
AUTHORITY_FABRICATOR_INTERPRETATION = "FABRICATOR_INTERPRETATION"
AUTHORITY_FABRICATOR_PREFERENCE = "FABRICATOR_MANUFACTURING_PREFERENCE"
AUTHORITY_DESIGNER_CLARIFICATION = "DESIGNER_CLARIFICATION"
AUTHORITY_ENGINEER_CONFIRMATION = "ENGINEER_CONFIRMATION"
AUTHORITY_ENGINEER_APPROVAL = "FORMAL_ENGINEER_APPROVAL"
AUTHORITY_MISSING = "MISSING"
AUTHORITY_CONFLICTED = "CONFLICTED"
AUTHORITY_SUPERSEDED = "SUPERSEDED_BY_REVISION"
AUTHORITY_REFERRAL = "REFERRAL_ONLY"

AUTHORITY_STATES = (
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_DERIVED,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_MISSING,
    AUTHORITY_CONFLICTED,
    AUTHORITY_SUPERSEDED,
    AUTHORITY_REFERRAL,
)

# ---------------------------------------------------------------------------
# Decision vocabulary
# ---------------------------------------------------------------------------
PROMOTED_FACT = "PROMOTED_FACT"
PROMOTED_DERIVED = "PROMOTED_DERIVED"
CANDIDATE = "CANDIDATE"
REQUIRES_APPROVAL = "REQUIRES_APPROVAL"
BLOCKED_SOURCE_AUTHORITY = "BLOCKED_SOURCE_AUTHORITY"
BLOCKED_SOURCE_LOCATION = "BLOCKED_SOURCE_LOCATION"
BLOCKED_SOURCE_SUPPORT = "BLOCKED_SOURCE_SUPPORT"
BLOCKED_ASSOCIATION = "BLOCKED_ASSOCIATION"
BLOCKED_SEMANTIC = "BLOCKED_SEMANTIC"
BLOCKED_CONFLICT = "BLOCKED_CONFLICT"
BLOCKED_METHOD = "BLOCKED_METHOD"
BLOCKED_AUTHORITY = "BLOCKED_AUTHORITY"
FABRICATOR_DECISION = "FABRICATOR_DECISION"

DECISION_STATUSES = (
    PROMOTED_FACT,
    PROMOTED_DERIVED,
    CANDIDATE,
    REQUIRES_APPROVAL,
    BLOCKED_SOURCE_AUTHORITY,
    BLOCKED_SOURCE_LOCATION,
    BLOCKED_SOURCE_SUPPORT,
    BLOCKED_ASSOCIATION,
    BLOCKED_SEMANTIC,
    BLOCKED_CONFLICT,
    BLOCKED_METHOD,
    BLOCKED_AUTHORITY,
    FABRICATOR_DECISION,
)

PROMOTED_STATUSES = frozenset({PROMOTED_FACT, PROMOTED_DERIVED})
BLOCKED_STATUSES = frozenset({
    BLOCKED_SOURCE_AUTHORITY, BLOCKED_SOURCE_LOCATION, BLOCKED_SOURCE_SUPPORT,
    BLOCKED_ASSOCIATION, BLOCKED_SEMANTIC, BLOCKED_CONFLICT, BLOCKED_METHOD,
    BLOCKED_AUTHORITY,
})

# ---------------------------------------------------------------------------
# Field vocabulary and field classes
# ---------------------------------------------------------------------------
DESIGN_FACT = "DESIGN_FACT"
MANUFACTURING_PREFERENCE = "MANUFACTURING_PREFERENCE"
APPROVAL = "APPROVAL"
QUANTITY = "QUANTITY"
IDENTITY = "IDENTITY"

CONNECTION_FIELDS = frozenset({
    "connection_type", "detail_reference", "member_association",
    "connected_members", "associated_components", "engineering_approval",
    "bolt_grade", "bolt_size", "bolt_quantity", "bolt_type", "fastener_kind",
    "hole_diameter", "hole_pattern", "hole_count", "hole_centres_mm",
    "interface_face", "interface_orientation", "weld_type", "weld_size",
    "weld_extent", "weld_evidence", "anchor_embedment_mm",
    "anchor_installation_requirement", "quantity", "fabrication_mark",
    "orientation", "source_component_identity", "associated_component",
    "coordinate_frame", "governing_detail_revision", "drawing_eligibility",
    "applicable_connections", "plate_geometry", "plate_1_geometry",
    "plate_1_partial_geometry", "plate_2_geometry", "weld_requirement",
    "weld_requirement_detail", "identity",
    "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
    # Printed dimension-chain labels/tick evidence may support a connection
    # derivation as well as a part derivation.
    "dimension_label",
})

PART_FIELDS = frozenset({
    "outline_length_mm", "outline_width_mm", "outline_thickness_mm",
    "bolt_grade", "bolt_size", "bolt_quantity", "bolt_type", "fastener_kind",
    "hole_diameter", "hole_pattern", "hole_count", "hole_centres_mm",
    "slot_cutout", "orientation", "material_grade", "quantity",
    "fabrication_mark", "weld_evidence", "associated_members",
    "detail_association", "source_component_identity",
    "anchor_embedment_mm", "anchor_installation_requirement",
    "coordinate_frame", "drawing_eligibility", "complete_outline",
    "identity", "associated_connections", "applicable_connections",
    "plate_geometry", "plate_1_geometry", "plate_1_partial_geometry",
    "plate_2_geometry", "weld_requirement", "weld_requirement_detail",
    "weld_type", "weld_size", "weld_extent", "dimension_label",
})

MEMBER_FIELDS = frozenset({
    "section", "section_profile", "length", "grid", "level", "orientation",
    "quantity", "grade", "start_end", "connected_members", "detail_reference",
    "applicable_connections", "design_grouping", "candidate_membership",
})

ASSEMBLY_FIELDS = frozenset({
    "candidate_membership", "design_grouping", "drawing_eligibility",
    "assembly_geometry", "confirmed_membership", "member_orientations",
    "member_positions",
})

CALLOUT_FIELDS = frozenset({"association"})

FIELD_VOCABULARY = {
    "CONNECTION": CONNECTION_FIELDS,
    "PART": PART_FIELDS,
    "MEMBER": MEMBER_FIELDS,
    "ASSEMBLY": ASSEMBLY_FIELDS,
    "CALLOUT": CALLOUT_FIELDS,
}

MANUFACTURING_FIELDS = frozenset({
    "fabrication_mark", "orientation", "slot_cutout",
})
QUANTITY_FIELDS = frozenset({"quantity"})
APPROVAL_FIELDS = frozenset({"engineering_approval"})
IDENTITY_FIELDS = frozenset({"source_component_identity", "identity"})


def field_class(field: str) -> str:
    if field in MANUFACTURING_FIELDS:
        return MANUFACTURING_PREFERENCE
    if field in QUANTITY_FIELDS:
        return QUANTITY
    if field in APPROVAL_FIELDS:
        return APPROVAL
    if field in IDENTITY_FIELDS:
        return IDENTITY
    return DESIGN_FACT


# ---------------------------------------------------------------------------
# Canonicalisation / aliases
# ---------------------------------------------------------------------------
def canonical_field(field: str, entity_type: str) -> str:
    """Canonical field name used for cross-register matching."""
    f = str(field or "")
    et = str(entity_type or "")
    if f == "grade" and et == "CONNECTION":
        return "bolt_grade"
    if f == "nominal_size":
        return "bolt_size"
    if f in ("hole_diameter_mm", "hole_diameters_mm") or re.fullmatch(
            r"hole_\d+_diameter_mm", f):
        return "hole_diameter"
    if re.fullmatch(r"hole_\d+_centre_mm", f):
        return "hole_centres_mm"
    if f == "associated_component":
        return "associated_components"
    if f in ("weld_requirement", "weld_requirement_detail"):
        return "weld_evidence"
    if f == "applicable_members":
        return "member_association"
    if et == "PART" and f == "length_mm":
        return "outline_length_mm"
    if et == "PART" and f == "width_mm":
        return "outline_width_mm"
    if et == "PART" and f == "thickness_mm":
        return "outline_thickness_mm"
    if f in ("cutout_geometry", "notch_geometry", "slot_geometry"):
        return "slot_cutout"
    return f


ALIAS_GROUPS = (
    ("grade", "bolt_grade"),
    ("nominal_size", "bolt_size"),
    ("hole_diameter_mm", "hole_diameters_mm", "hole_diameter"),
    ("length_mm", "outline_length_mm"),
    ("width_mm", "outline_width_mm"),
    ("thickness_mm", "outline_thickness_mm"),
    ("cutout_geometry", "notch_geometry", "slot_geometry", "slot_cutout"),
)


def alias_group(field: str) -> str | None:
    for group in ALIAS_GROUPS:
        if field in group:
            return "|".join(group)
    return None


# ---------------------------------------------------------------------------
# Claim model
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class SourceAddress:
    source_id: str
    file_name: str
    role: str
    sha256: str | None = None
    page_number: int | None = None
    drawing_number: str | None = None
    revision: str | None = None
    detail_reference: str | None = None
    annotation_reference: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    bbox_coordinate_system: str | None = None

    @property
    def has_identity(self) -> bool:
        return bool(self.source_id and self.file_name and self.role)

    @property
    def has_location(self) -> bool:
        return bool(
            self.page_number is not None
            or self.detail_reference
            or self.annotation_reference
            or self.bbox)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "sha256": self.sha256,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "detail_reference": self.detail_reference,
            "annotation_reference": self.annotation_reference,
            "bbox": list(self.bbox) if self.bbox else None,
            "bbox_coordinate_system": self.bbox_coordinate_system,
        }


@dataclasses.dataclass(frozen=True)
class AuthoritySupport:
    """Human-authority support: signed/approved and document-verified."""
    signed: bool = False
    document_verified: bool = False
    document_id: str | None = None

    @property
    def valid(self) -> bool:
        return bool(self.signed and self.document_verified)


@dataclasses.dataclass(frozen=True)
class EvidenceClaim:
    entity_type: str
    entity_id: str
    field: str
    value: Any
    source_status: str
    authority: str = AUTHORITY_SOURCE_SUPPORTED
    unit: str | None = None
    source: SourceAddress | None = None
    supporting_text: str | None = None
    method: str = "UNKNOWN"
    input_claim_ids: tuple[str, ...] = ()
    calculation: str | None = None
    calculation_method: str | None = None
    calculation_inputs: tuple[Any, ...] = ()
    part_id: str | None = None
    entity_association: str | None = None
    source_verification_status: str | None = None
    conflicts: tuple[str, ...] = ()
    detail_scope: str | None = None
    notes: str | None = None
    origin: str = "UNKNOWN"
    claim_id: str = ""
    authority_support: AuthoritySupport = AuthoritySupport()
    #: M2.0 — optional named-person confirmation.  A promoted source-supported
    #: fact without one is OBSERVED, never CONFIRMED.
    confirmation: ConfirmationRecord | None = None

    @property
    def canonical_field(self) -> str:
        return canonical_field(self.field, self.entity_type)

    @property
    def field_class(self) -> str:
        return field_class(self.canonical_field)

    @property
    def resolved_claim_id(self) -> str:
        if self.claim_id:
            return self.claim_id
        payload = json.dumps({
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.canonical_field,
            "value": self.value,
            "origin": self.origin,
            "source_id": self.source.source_id if self.source else None,
            "detail": self.detail_scope,
        }, sort_keys=True, default=str)
        return "N11A-" + hashlib.sha256(payload.encode()).hexdigest()[:16].upper()

    def as_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.resolved_claim_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "canonical_field": self.canonical_field,
            "field_class": self.field_class,
            "value": self.value,
            "unit": self.unit,
            "source_status": self.source_status,
            "authority": self.authority,
            "source": self.source.as_dict() if self.source else None,
            "supporting_text": self.supporting_text,
            "method": self.method,
            "input_claim_ids": list(self.input_claim_ids),
            "calculation": self.calculation,
            "calculation_method": self.calculation_method,
            "calculation_inputs": list(self.calculation_inputs),
            "part_id": self.part_id,
            "entity_association": self.entity_association,
            "source_verification_status": self.source_verification_status,
            "conflicts": list(self.conflicts),
            "detail_scope": self.detail_scope,
            "notes": self.notes,
            "origin": self.origin,
            "confirmation": (
                self.confirmation.as_mapping()
                if self.confirmation is not None else None),
        }


@dataclasses.dataclass(frozen=True)
class PromotionContext:
    admitted_source_ids: frozenset[str] = frozenset()
    admitted_roles: frozenset[str] = frozenset({
        "DESIGN_STRUCTURAL", "DESIGN_ARCHITECTURAL"})
    entity_details: Mapping[str, frozenset[str]] = dataclasses.field(
        default_factory=dict)
    entity_part_ids: Mapping[str, frozenset[str]] = dataclasses.field(
        default_factory=dict)
    part_details: Mapping[str, frozenset[str]] = dataclasses.field(
        default_factory=dict)
    existing_conflicts: Mapping[tuple[str, str], tuple[str, ...]] = (
        dataclasses.field(default_factory=dict))
    promoted_claim_ids: frozenset[str] = frozenset()
    admitted_source_index: Mapping[str, Mapping[str, Any]] = (
        dataclasses.field(default_factory=dict))
    fwar_means_all_round: bool = False
    allow_source_verification: bool = True


@dataclasses.dataclass(frozen=True)
class PromotionDecision:
    claim: EvidenceClaim
    status: str
    reasons: tuple[str, ...]
    conflict_ids: tuple[str, ...] = ()
    required_authority: str | None = None
    m39_retention: str = "NOT_APPLICABLE"

    @property
    def promoted(self) -> bool:
        return self.status in PROMOTED_STATUSES

    @property
    def blocked(self) -> bool:
        return self.status in BLOCKED_STATUSES

    @property
    def user_facing_status(self) -> str:
        """OBSERVED/DERIVED/ASSUMED/UNRESOLVED/CONFIRMED for this decision.

        A promoted source-supported fact is OBSERVED; only a valid
        ``ConfirmationRecord`` on the claim makes it CONFIRMED.
        """
        return self.user_facing_disposition.status

    @property
    def user_facing_disposition(self) -> EvidenceDisposition:
        return promotion_to_user_facing(self)

    def as_dict(self) -> dict[str, Any]:
        return {
            "claim": self.claim.as_dict(),
            "decision": self.status,
            "reasons": list(self.reasons),
            "conflict_ids": list(self.conflict_ids),
            "required_authority": self.required_authority,
            "m39_retention": self.m39_retention,
            "user_facing_status": self.user_facing_status,
            "user_facing_disposition": self.user_facing_disposition.as_mapping(),
        }


# ---------------------------------------------------------------------------
# Text/value support
# ---------------------------------------------------------------------------
def _norm_text(text: str | None) -> str:
    if not text:
        return ""
    s = str(text).lower()
    for a, b in (("×", "x"), ("–", "-"), ("—", "-"), ("⌀", "dia"),
                 ("ø", "dia")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9./+\-\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_value(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return f"{float(value):g}"
    return _norm_text(str(value))


def _contains_token(text: str, token: str) -> bool:
    """Token presence with light word/number boundaries."""
    if not text or not token:
        return False
    t = re.escape(token)
    if re.fullmatch(r"[0-9.]+", token):
        pattern = r"(?<![0-9.])" + t + r"(?![0-9.])"
    elif re.fullmatch(r"m[0-9]+", token):
        pattern = r"(?<![a-z0-9])" + t + r"(?![0-9])"
    else:
        pattern = r"(?<![a-z0-9.])" + t + r"(?![a-z0-9.])"
    return re.search(pattern, text) is not None


def _grade_tokens(value: Any) -> tuple[str, ...]:
    s = str(value).strip().lower()
    if not s:
        return ()
    # 8.8/S should be supported by 8.8 or 8.8/S; 4.6 by 4.6 or 4.6/S.
    if "/" in s:
        head, tail = s.split("/", 1)
        return (s, head, f"{head}/{tail}")
    return (s,)


def _value_tokens(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            out.extend(_value_tokens(item))
        return tuple(dict.fromkeys(out))
    return (_norm_value(value),)


def supports_value(claim: EvidenceClaim, context: PromotionContext) -> tuple[bool, str]:
    """R3 — does the supporting text/derivation actually support the value?"""
    text = _norm_text(claim.supporting_text)
    field = claim.canonical_field
    value = claim.value

    if claim.calculation and value is not None:
        return True, "R3_CALCULATION"

    if field == "weld_type":
        aliases = {
            "fillet": ("fillet", "fwar"),
            "plug": ("plug", "plug weld"),
            "butt": ("butt",),
        }
        norm = str(value).strip().lower()
        return (any(_contains_token(text, a) for a in aliases.get(norm, (norm,))),
                "R3_WELD_TYPE" if any(
                    _contains_token(text, a)
                    for a in aliases.get(norm, (norm,))) else
                "R3_WELD_TYPE_NOT_IN_SOURCE")

    if field == "weld_extent":
        norm = str(value).strip().lower()
        if norm in ("all round", "fwar"):
            supported = _contains_token(text, "all round") or _contains_token(
                text, "fwar")
            return supported, "R3_WELD_EXTENT" if supported else (
                "R3_WELD_EXTENT_NOT_IN_SOURCE")
        return _contains_token(text, norm), "R3_WELD_EXTENT"

    if field in ("member_association", "connected_members",
                 "associated_components"):
        tokens = _value_tokens(value)
        if not tokens:
            return False, "R3_NO_VALUE_TOKENS"
        supported = all(_contains_token(text, t) for t in tokens)
        return supported, "R3_MEMBER_MARK" if supported else (
            "R3_MEMBER_MARK_NOT_IN_SOURCE")

    if field in ("bolt_grade", "material_grade"):
        tokens = _grade_tokens(value) if field == "bolt_grade" else (
            _norm_value(value),)
        return (any(_contains_token(text, t) for t in tokens),
                "R3_GRADE" if any(_contains_token(text, t) for t in tokens)
                else "R3_GRADE_NOT_IN_SOURCE")

    if field == "connection_type":
        norm = str(value).strip().lower()
        bolt = bool(re.search(r"bolt|screw|m[0-9]", text))
        weld = bool(re.search(r"weld|fwar|fillet|plug", text))
        if norm == "bolted":
            return bolt, "R3_BOLTED" if bolt else "R3_BOLTED_NOT_IN_SOURCE"
        if norm == "welded":
            return weld, "R3_WELDED" if weld else "R3_WELDED_NOT_IN_SOURCE"
        if norm == "bolted_and_welded":
            return bolt and weld, "R3_BOLTED_AND_WELDED"
        return False, "R3_UNKNOWN_CONNECTION_TYPE"

    if field == "quantity":
        if claim.calculation:
            return True, "R3_QUANTITY_CALCULATION"
        tokens = _value_tokens(value)
        return (any(_contains_token(text, t) for t in tokens),
                "R3_QUANTITY" if any(_contains_token(text, t) for t in tokens)
                else "R3_QUANTITY_NOT_IN_SOURCE")

    if isinstance(value, (list, tuple)):
        tokens = _value_tokens(value)
        return (bool(tokens) and all(_contains_token(text, t) for t in tokens),
                "R3_LIST")

    tokens = _value_tokens(value)
    supported = any(_contains_token(text, t) for t in tokens if t)
    return supported, "R3_VALUE" if supported else "R3_VALUE_NOT_IN_SOURCE"


# ---------------------------------------------------------------------------
# Field semantics
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class FieldVerdict:
    status: str | None = None
    reasons: tuple[str, ...] = ()


def _v(status: str | None, *reasons: str) -> FieldVerdict:
    return FieldVerdict(status=status, reasons=tuple(reasons))


def validate_field(claim: EvidenceClaim, context: PromotionContext) -> FieldVerdict:
    """R5 — factual/normalisation semantics.  Not a code-compliance check."""
    field = claim.canonical_field
    text = _norm_text(claim.supporting_text)
    value = claim.value

    if field in ("bolt_grade", "grade"):
        s = str(value).strip()
        if s.upper() in ("HD", "H.D.", "H.D", "HOLDING DOWN"):
            return _v(BLOCKED_SEMANTIC, "R5_HD_IS_HOLDING_DOWN")
        if not re.fullmatch(r"\d+(\.\d+)?(?:/S)?", s, re.IGNORECASE):
            return _v(BLOCKED_SEMANTIC, "R5_GRADE_GRAMMAR")
        if re.search(r"coach screw|screw|anchor|chemset", text) and not re.search(
                r"\bbolt", text):
            return _v(BLOCKED_SEMANTIC,
                      "R5_GRADE_NOT_APPLICABLE_TO_FASTENER_KIND")
        tokens = _grade_tokens(value)
        if text and not any(_contains_token(text, t) for t in tokens):
            return _v(BLOCKED_SOURCE_SUPPORT, "R3_GRADE_NOT_IN_SOURCE")
        return _v(None)

    if field == "bolt_size":
        s = str(value).strip()
        if not re.fullmatch(r"M\d+", s, re.IGNORECASE):
            return _v(BLOCKED_SEMANTIC, "R5_BOLT_SIZE_GRAMMAR")
        if s.upper() == "M45" and re.search(r"45\s*mm|45mm", text) and not re.search(
                r"m45", text):
            return _v(BLOCKED_SEMANTIC, "R5_M45_PLATE_THICKNESS")
        if re.search(r"fwar|fillet weld", text) and not re.search(
                r"bolt|screw|m[0-9]", text):
            return _v(BLOCKED_SEMANTIC, "R5_BOLT_SIZE_ON_WELDED_DETAIL")
        return _v(None)

    if field == "connection_type":
        norm = str(value).strip().lower()
        bolt = bool(re.search(r"bolt|screw|m[0-9]", text))
        weld = bool(re.search(r"weld|fwar|fillet|plug", text))
        if norm == "bolted" and not bolt:
            return _v(BLOCKED_SEMANTIC, "R5_CONNECTION_TYPE_NOT_BOLTED")
        if norm == "welded" and not weld:
            return _v(BLOCKED_SEMANTIC, "R5_CONNECTION_TYPE_NOT_WELDED")
        if norm == "bolted_and_welded" and not (bolt and weld):
            return _v(BLOCKED_SEMANTIC,
                      "R5_BOLTED_AND_WELDED_NOT_SUPPORTED")
        return _v(None)

    if field == "weld_extent":
        norm = str(value).strip().lower()
        if norm in ("all round", "fwar") and not context.fwar_means_all_round:
            return _v(CANDIDATE, "R5_EXTENT_POLICY_UNRESOLVED")
        return _v(None)

    if field == "hole_diameter":
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = None
        if number is not None and re.search(r"\bm[0-9]+\b", text) and not re.search(
                r"dia|diameter|hole|ø", text):
            return _v(BLOCKED_SEMANTIC, "R5_HOLE_DIAMETER_IS_BOLT_SIZE")
        return _v(None)

    if field == "material_grade":
        s = str(value).strip().upper()
        if s in ("NZS 3404", "GRADE 300E", "GRADE 500E", "300E", "500E"):
            return _v(BLOCKED_SEMANTIC, "R5_NOT_A_MEMBER_GRADE")
        return _v(None)

    return _v(None)


# ---------------------------------------------------------------------------
# Source / association
# ---------------------------------------------------------------------------
def _source_reason(claim: EvidenceClaim, context: PromotionContext) -> str | None:
    source = claim.source
    if source is None:
        return "R2_NO_SOURCE"
    if not source.has_identity:
        return "R2_SOURCE_IDENTITY_INCOMPLETE"
    if source.role not in context.admitted_roles:
        return "R1_SOURCE_ROLE_NOT_ADMITTED"
    if context.admitted_source_ids and source.source_id not in (
            context.admitted_source_ids):
        return "R1_SOURCE_ID_NOT_ADMITTED"
    if not source.sha256:
        return "R2_SHA256_MISSING"
    admitted = context.admitted_source_index.get(source.source_id) or {}
    if admitted:
        admitted_sha = admitted.get("sha256")
        if admitted_sha and str(source.sha256).lower() != str(
                admitted_sha).lower():
            return "R2_SHA256_MISMATCH"
        admitted_role = admitted.get("role")
        if admitted_role and str(source.role) != str(admitted_role):
            return "R1_SOURCE_ROLE_MISMATCH"
        admitted_file = admitted.get("file_name")
        if admitted_file and str(source.file_name) != str(admitted_file):
            return "R2_SOURCE_FILE_MISMATCH"
    if not source.has_location:
        return "R2_SOURCE_LOCATION_MISSING"
    return None


def _association_reason(claim: EvidenceClaim, context: PromotionContext) -> str | None:
    if claim.field_class == MANUFACTURING_PREFERENCE:
        # A fabricator decision is scoped by its own record, not by a drawing
        # detail.  A source-supported printed mark/orientation still needs a
        # detail below.
        if claim.authority in (AUTHORITY_FABRICATOR_INTERPRETATION,
                               AUTHORITY_FABRICATOR_PREFERENCE):
            return None
    detail = claim.detail_scope
    if not detail and claim.source:
        detail = claim.source.detail_reference
    if detail:
        allowed = set(context.entity_details.get(claim.entity_id, ()))
        if claim.entity_type == "CONNECTION":
            for part_id in context.entity_part_ids.get(claim.entity_id, ()):
                allowed.update(context.part_details.get(part_id, ()))
        if not allowed:
            return "R4_ENTITY_DETAIL_UNRESOLVED"
        if detail not in allowed:
            return "R4_CROSS_DETAIL"
        return None
    if context.entity_details.get(claim.entity_id):
        return "R4_NO_DETAIL_ON_CLAIM"
    return "R4_NO_ENTITY_DETAIL"


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------
def _decision(
    claim: EvidenceClaim, status: str, *reasons: str,
    conflict_ids: Iterable[str] = (), required_authority: str | None = None,
    m39_retention: str | None = None,
) -> PromotionDecision:
    retention = m39_retention or _retention(claim, status)
    return PromotionDecision(
        claim=claim, status=status, reasons=tuple(reasons),
        conflict_ids=tuple(conflict_ids),
        required_authority=required_authority,
        m39_retention=retention)


def _retention(claim: EvidenceClaim, status: str) -> str:
    if claim.origin != "M39":
        return "NOT_APPLICABLE"
    if status in PROMOTED_STATUSES:
        return "RETAINED"
    if status == FABRICATOR_DECISION:
        return "NOT_APPLICABLE"
    if status == CANDIDATE or status == REQUIRES_APPROVAL:
        return "DOWNGRADED"
    if status in BLOCKED_STATUSES:
        return "BLOCKED"
    return "DOWNGRADED"


_DECIDED_SOURCE_STATUSES = frozenset({
    "A_PRINTED_FACT", "B_DERIVED", "PRINTED_COMPLETE", "COMPLETE_PRINTED",
    "COMPLETE_FROM_COMPONENT", "M36_PAGE_VERIFIED", "ESTABLISHED",
    "ESTABLISHED_PRINTED", "PRINTED", "FACT", "DERIVED",
    "FACT_OR_DERIVED_FROM_ADMITTED_EVIDENCE",
    "PRINTED_AND_ASSERTED_BY_MEMBER", "DERIVED_MEMBER_ASSOCIATION",
    "COMPLETE", "RESOLVED_BY_EXISTING_FACT_EVIDENCE",
    "RESOLVED_BY_DETAIL_EVIDENCE",
})
_CANDIDATE_SOURCE_STATUSES = frozenset({
    "PRINTED_PARTIAL", "INCOMPLETE", "D_AMBIGUOUS_OBSERVATION", "AMBIGUOUS",
    "COMPONENT_EVIDENCE_AVAILABLE", "PRINTED_REQUIREMENT", "INFERENCE",
    "UNRESOLVED", "NOT_ESTABLISHED", "PARTIAL_COMPONENT_EVIDENCE",
    "UNRESOLVED_UNREADABLE", "GLOBAL_PATTERN_PRESENT_NOT_ENTITY_BOUND",
    "AMBIGUOUS_AT_DETAIL_LEVEL", "INFERENCE_ONLY", "OBSERVED", "PARTIAL",
    "REVIEW_SUPPORTED",
})


def evaluate_claim(
    claim: EvidenceClaim, context: PromotionContext | None = None,
) -> PromotionDecision:
    """Evaluate one claim against R0–R10.  Deterministic and fail-closed."""
    ctx = context or PromotionContext()

    # R0 — entity and field identity
    if not claim.entity_id:
        return _decision(claim, BLOCKED_ASSOCIATION, "R0_ENTITY_ID_MISSING")
    if claim.entity_type not in FIELD_VOCABULARY:
        return _decision(claim, BLOCKED_ASSOCIATION, "R0_ENTITY_TYPE_UNKNOWN")
    if claim.canonical_field not in FIELD_VOCABULARY[claim.entity_type]:
        return _decision(claim, BLOCKED_ASSOCIATION,
                         "R0_FIELD_NOT_IN_VOCABULARY")

    # R1/R8 — authority
    if claim.authority == AUTHORITY_CONFLICTED:
        return _decision(claim, BLOCKED_CONFLICT, "R1_AUTHORITY_CONFLICTED",
                         conflict_ids=claim.conflicts)
    if claim.authority == AUTHORITY_MISSING:
        return _decision(claim, CANDIDATE, "R1_AUTHORITY_MISSING")
    if claim.authority in (AUTHORITY_FABRICATOR_INTERPRETATION,
                           AUTHORITY_FABRICATOR_PREFERENCE):
        if claim.field_class == MANUFACTURING_PREFERENCE:
            return _decision(claim, FABRICATOR_DECISION,
                             "R8_FABRICATOR_MANUFACTURING_DECISION")
        return _decision(claim, BLOCKED_AUTHORITY,
                         "R8_FABRICATOR_CANNOT_ESTABLISH_DESIGN_FACT")
    if claim.authority in (AUTHORITY_AI_EXTRACTED, AUTHORITY_AI_AWAITING_REVIEW):
        if claim.source is None:
            return _decision(claim, BLOCKED_SOURCE_LOCATION,
                             "R1_AI_WITHOUT_SOURCE")
        return _decision(claim, CANDIDATE, "R8_AI_REQUIRES_REVIEW")
    if claim.authority in (AUTHORITY_ENGINEER_CONFIRMATION,
                           AUTHORITY_DESIGNER_CLARIFICATION,
                           AUTHORITY_ENGINEER_APPROVAL):
        if not claim.authority_support.valid:
            return _decision(claim, BLOCKED_AUTHORITY,
                             "R8_HUMAN_AUTHORITY_UNVERIFIED")
        if claim.authority == AUTHORITY_ENGINEER_APPROVAL and (
                claim.field_class != APPROVAL):
            return _decision(claim, BLOCKED_AUTHORITY,
                             "R8_APPROVAL_ONLY_FOR_APPROVAL_FIELD")

    status = str(claim.source_status or "").upper()

    # R7/R6 — status, approval and conflicts
    if status == CONFLICTED:
        return _decision(claim, BLOCKED_CONFLICT, "R6_STATUS_CONFLICTED",
                         conflict_ids=claim.conflicts)
    if status == ENGINEERING_APPROVAL_REQUIRED:
        return _decision(claim, REQUIRES_APPROVAL, "R7_APPROVAL_REQUIRED",
                         required_authority=AUTHORITY_ENGINEER_APPROVAL)
    if status == NOT_ESTABLISHED:
        return _decision(claim, CANDIDATE, "R7_NOT_ESTABLISHED")
    if claim.entity_type == "CALLOUT":
        if status == "UNBOUND":
            return _decision(claim, BLOCKED_ASSOCIATION, "R4_M37_UNBOUND")
        if status == "AMBIGUOUS":
            return _decision(claim, CANDIDATE, "R4_M37_AMBIGUOUS")
    if status in _CANDIDATE_SOURCE_STATUSES:
        return _decision(claim, CANDIDATE, "R7_STATUS_" + status)
    if status not in _DECIDED_SOURCE_STATUSES:
        return _decision(claim, CANDIDATE, "R7_STATUS_UNRECOGNISED")

    conflict_ids = tuple(dict.fromkeys(
        tuple(claim.conflicts)
        + tuple(ctx.existing_conflicts.get(
            (claim.entity_id, claim.canonical_field), ()))))
    if conflict_ids:
        return _decision(claim, BLOCKED_CONFLICT, "R6_EXISTING_CONFLICT",
                         conflict_ids=conflict_ids)

    # R4/R5 — M36 evidence class.  A label location or a bbox is not content
    # verification.  Only PAGE_VERIFIED may continue, and even then it still
    # needs text/derivation under R3.
    verification = str(claim.source_verification_status or "").upper()
    if verification:
        if verification == "DETAIL_LABEL_LOCATED":
            return _decision(claim, CANDIDATE, "R4_DETAIL_LABEL_ONLY")
        if verification == "DETAIL_LABEL_NOT_LOCATED":
            return _decision(claim, BLOCKED_ASSOCIATION,
                             "R4_DETAIL_LABEL_NOT_LOCATED")
        if verification == "NO_DETAIL_REFERENCE":
            return _decision(claim, BLOCKED_ASSOCIATION,
                             "R4_NO_DETAIL_REFERENCE")
        if verification == "OUTSIDE_M36_PAGE_SCOPE":
            return _decision(claim, BLOCKED_ASSOCIATION,
                             "R4_OUTSIDE_M36_PAGE_SCOPE")
        if verification != "PAGE_VERIFIED":
            return _decision(claim, CANDIDATE,
                             "R4_UNRECOGNISED_M36_STATUS")

    # R5 — architectural member observations are not structural applicability.
    if claim.canonical_field in (
            "member_association", "connected_members",
            "associated_components") and claim.source is not None and (
            str(claim.source.role) == "DESIGN_ARCHITECTURAL"):
        return _decision(
            claim, CANDIDATE,
            "R5_ARCHITECTURAL_MEMBER_NOT_STRUCTURAL_AUTHORITY")

    # R5 — field semantics (before source/support so HD/M45 are named clearly)
    semantic = validate_field(claim, ctx)
    if semantic.status == BLOCKED_SEMANTIC:
        return _decision(claim, BLOCKED_SEMANTIC, *semantic.reasons)
    if semantic.status == CANDIDATE:
        return _decision(claim, CANDIDATE, *semantic.reasons)
    if semantic.status == BLOCKED_SOURCE_SUPPORT:
        return _decision(claim, BLOCKED_SOURCE_SUPPORT, *semantic.reasons)
    if semantic.status == REQUIRES_APPROVAL:
        return _decision(claim, REQUIRES_APPROVAL, *semantic.reasons)

    # R2 — source identity/location (for source/derived authorities)
    if claim.authority in (AUTHORITY_SOURCE_SUPPORTED, AUTHORITY_DERIVED,
                           AUTHORITY_ENGINEER_CONFIRMATION,
                           AUTHORITY_DESIGNER_CLARIFICATION,
                           AUTHORITY_ENGINEER_APPROVAL):
        source_reason = _source_reason(claim, ctx)
        if source_reason:
            if source_reason.startswith("R1_") or source_reason in (
                    "R2_SHA256_MISMATCH", "R2_SOURCE_FILE_MISMATCH"):
                return _decision(claim, BLOCKED_SOURCE_AUTHORITY, source_reason)
            return _decision(claim, BLOCKED_SOURCE_LOCATION, source_reason)

    # R9 — derivation prerequisites (checked before value support so a missing
    # calculation is named precisely)
    if status in (DERIVED, "B_DERIVED") or claim.authority == AUTHORITY_DERIVED:
        if not claim.calculation:
            return _decision(claim, BLOCKED_METHOD, "R9_NO_CALCULATION")
        if not claim.input_claim_ids:
            return _decision(claim, BLOCKED_METHOD, "R9_NO_INPUT_CLAIMS")
        if ctx.promoted_claim_ids and any(
                item not in ctx.promoted_claim_ids
                for item in claim.input_claim_ids):
            return _decision(claim, BLOCKED_METHOD, "R9_INPUT_NOT_PROMOTED")

    # R3 — source support
    supported, support_reason = supports_value(claim, ctx)
    if not supported:
        return _decision(claim, BLOCKED_SOURCE_SUPPORT, support_reason)

    # R4 — association
    association = _association_reason(claim, ctx)
    if association:
        return _decision(claim, BLOCKED_ASSOCIATION, association)

    # R9 — derivation
    if status in (DERIVED, "B_DERIVED") or claim.authority == AUTHORITY_DERIVED:
        if not claim.calculation:
            return _decision(claim, BLOCKED_METHOD, "R9_NO_CALCULATION")
        if not claim.input_claim_ids:
            return _decision(claim, BLOCKED_METHOD, "R9_NO_INPUT_CLAIMS")
        if ctx.promoted_claim_ids and any(
                item not in ctx.promoted_claim_ids
                for item in claim.input_claim_ids):
            return _decision(claim, BLOCKED_METHOD, "R9_INPUT_NOT_PROMOTED")
        return _decision(claim, PROMOTED_DERIVED, "R9_PROMOTED_DERIVED")

    return _decision(claim, PROMOTED_FACT, "R7_PROMOTED_FACT")


def evaluate_claims(
    claims: Sequence[EvidenceClaim], context: PromotionContext | None = None,
) -> tuple[PromotionDecision, ...]:
    return tuple(evaluate_claim(item, context) for item in claims)


def promotion_summary(
    decisions: Sequence[PromotionDecision],
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in decisions:
        counts[item.status] = counts.get(item.status, 0) + 1
    return dict(sorted(counts.items()))


__all__ = [
    "AUTHORITY_STATES",
    "AUTHORITY_SOURCE_SUPPORTED",
    "AUTHORITY_AI_EXTRACTED",
    "AUTHORITY_AI_AWAITING_REVIEW",
    "AUTHORITY_DERIVED",
    "AUTHORITY_FABRICATOR_INTERPRETATION",
    "AUTHORITY_FABRICATOR_PREFERENCE",
    "AUTHORITY_DESIGNER_CLARIFICATION",
    "AUTHORITY_ENGINEER_CONFIRMATION",
    "AUTHORITY_ENGINEER_APPROVAL",
    "AUTHORITY_MISSING",
    "AUTHORITY_CONFLICTED",
    "AUTHORITY_SUPERSEDED",
    "AUTHORITY_REFERRAL",
    "PROMOTED_FACT",
    "PROMOTED_DERIVED",
    "CANDIDATE",
    "REQUIRES_APPROVAL",
    "BLOCKED_SOURCE_AUTHORITY",
    "BLOCKED_SOURCE_LOCATION",
    "BLOCKED_SOURCE_SUPPORT",
    "BLOCKED_ASSOCIATION",
    "BLOCKED_SEMANTIC",
    "BLOCKED_CONFLICT",
    "BLOCKED_METHOD",
    "BLOCKED_AUTHORITY",
    "FABRICATOR_DECISION",
    "DECISION_STATUSES",
    "PROMOTED_STATUSES",
    "BLOCKED_STATUSES",
    "SourceAddress",
    "AuthoritySupport",
    "EvidenceClaim",
    "PromotionContext",
    "PromotionDecision",
    "ConfirmationRecord",
    "EvidenceDisposition",
    "promotion_to_user_facing",
    "canonical_field",
    "alias_group",
    "ALIAS_GROUPS",
    "field_class",
    "supports_value",
    "validate_field",
    "evaluate_claim",
    "evaluate_claims",
    "promotion_summary",
]
