"""N1.1A — unit tests for the pure evidence-promotion guard."""
from __future__ import annotations

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine.evidence_promotion import (
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_SOURCE_SUPPORTED,
    AuthoritySupport,
    EvidenceClaim,
    PromotionContext,
    SourceAddress,
    evaluate_claim,
)

SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


def _source(
    detail: str | None = "24/S101", page: int | None = 12,
    role: str = "DESIGN_STRUCTURAL", sha: str | None = SHA,
    bbox: tuple[float, float, float, float] | None = (10.0, 20.0, 30.0, 40.0),
) -> SourceAddress:
    return SourceAddress(
        source_id="a006-design-structural-38958",
        file_name="38958_60 Sarsfield Structural drawings.pdf",
        role=role, sha256=sha, page_number=page,
        drawing_number="S401", revision="E",
        detail_reference=detail, bbox=bbox)


def _context(**overrides) -> PromotionContext:
    base = dict(
        admitted_source_ids=frozenset({"a006-design-structural-38958"}),
        entity_details={
            "SS-CX-T1": frozenset({"24/S101"}),
            "SS-PT-T1": frozenset({"24/S101"}),
        },
        entity_part_ids={"SS-CX-T1": frozenset({"SS-PT-T1"})},
        part_details={"SS-PT-T1": frozenset({"24/S101"})},
    )
    base.update(overrides)
    return PromotionContext(**base)


def _claim(
    *, entity_type="CONNECTION", entity_id="SS-CX-T1", field="bolt_size",
    value="M12", status="A_PRINTED_FACT",
    authority=AUTHORITY_SOURCE_SUPPORTED, source=None, text=None,
    conflicts=(), method="OCR_CALLOUT", detail="24/S101",
    calculation=None, inputs=(), origin="TEST",
    authority_support=AuthoritySupport(),
) -> EvidenceClaim:
    return EvidenceClaim(
        entity_type=entity_type, entity_id=entity_id, field=field,
        value=value, source_status=status, authority=authority,
        source=source if source is not None else _source(),
        supporting_text=text, method=method, conflicts=tuple(conflicts),
        detail_scope=detail, calculation=calculation,
        input_claim_ids=tuple(inputs), origin=origin,
        authority_support=authority_support)


def test_authority_vocabulary_is_pinned():
    from app.visual_clarification import domain

    assert ep.AUTHORITY_SOURCE_SUPPORTED == domain.AUTHORITY_SOURCE_SUPPORTED
    assert ep.AUTHORITY_AI_EXTRACTED == domain.AUTHORITY_AI_EXTRACTED
    assert ep.AUTHORITY_AI_AWAITING_REVIEW == domain.AUTHORITY_AI_AWAITING_REVIEW
    assert ep.AUTHORITY_DERIVED == domain.AUTHORITY_DERIVED
    assert ep.AUTHORITY_FABRICATOR_INTERPRETATION == (
        domain.AUTHORITY_FABRICATOR_INTERPRETATION)
    assert ep.AUTHORITY_FABRICATOR_PREFERENCE == (
        domain.AUTHORITY_FABRICATOR_PREFERENCE)
    assert ep.AUTHORITY_ENGINEER_APPROVAL == (
        domain.AUTHORITY_ENGINEER_APPROVAL)


def test_promoted_fact_requires_source_and_support():
    result = evaluate_claim(
        _claim(entity_type="PART", entity_id="SS-PT-T1",
               field="outline_thickness_mm", value=8,
               text="180x70x8 CLEAT"),
        _context())
    assert result.status == ep.PROMOTED_FACT
    assert result.reasons == ("R7_PROMOTED_FACT",)


def test_derived_requires_calculation_and_inputs():
    claim = _claim(
        entity_type="PART", entity_id="SS-PT-T1",
        field="outline_length_mm", value=350, status="B_DERIVED",
        text="170 + 150 + 30", calculation="170 + 150 + 30",
        inputs=("C1", "C2"))
    result = evaluate_claim(
        claim, _context(promoted_claim_ids=frozenset({"C1", "C2"})))
    assert result.status == ep.PROMOTED_DERIVED
    missing = evaluate_claim(
        _claim(entity_type="PART", entity_id="SS-PT-T1",
               field="outline_length_mm", value=350, status="B_DERIVED",
               text="170 + 150 + 30"),
        _context())
    assert missing.status == ep.BLOCKED_METHOD
    assert "R9_NO_CALCULATION" in missing.reasons


def test_partial_status_is_candidate():
    result = evaluate_claim(
        _claim(status="PRINTED_PARTIAL", text="2-M12 BOLTS"), _context())
    assert result.status == ep.CANDIDATE


def test_approval_required():
    result = evaluate_claim(
        _claim(field="engineering_approval", value=True,
               status="ENGINEERING_APPROVAL_REQUIRED", text=""),
        _context())
    assert result.status == ep.REQUIRES_APPROVAL


def test_blocked_source_authority():
    result = evaluate_claim(
        _claim(source=_source(role="FABRICATION"), text="M12 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_SOURCE_AUTHORITY
    assert "R1_SOURCE_ROLE_NOT_ADMITTED" in result.reasons


def test_blocked_source_location_without_source():
    claim = _claim(source=_source(), text="M12 BOLTS")
    claim = EvidenceClaim(
        entity_type=claim.entity_type, entity_id=claim.entity_id,
        field=claim.field, value=claim.value, source_status=claim.source_status,
        authority=claim.authority, source=None, supporting_text=claim.supporting_text,
        method=claim.method, detail_scope=claim.detail_scope, origin=claim.origin)
    result = evaluate_claim(claim, _context())
    assert result.status == ep.BLOCKED_SOURCE_LOCATION
    assert "R2_NO_SOURCE" in result.reasons


def test_blocked_source_support():
    result = evaluate_claim(
        _claim(value="M12", text="45mm TIMBER PLATE"), _context())
    assert result.status == ep.BLOCKED_SOURCE_SUPPORT
    assert "R3_VALUE_NOT_IN_SOURCE" in result.reasons


def test_blocked_association_cross_detail():
    result = evaluate_claim(
        _claim(source=_source(detail="41/S101"), detail="41/S101",
               text="M12 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_ASSOCIATION
    assert "R4_CROSS_DETAIL" in result.reasons


def test_blocked_semantic_hd_is_not_a_grade():
    result = evaluate_claim(
        _claim(field="bolt_grade", value="HD", text="H.D. BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_HD_IS_HOLDING_DOWN" in result.reasons


def test_blocked_semantic_m45_plate_thickness():
    result = evaluate_claim(
        _claim(field="bolt_size", value="M45",
               text="2-M12 COACH SCREWS AT GAUGE | 45mm TIMBER PLATE"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_M45_PLATE_THICKNESS" in result.reasons


def test_blocked_conflict():
    result = evaluate_claim(
        _claim(conflicts=("M30B-CONFLICT",), text="M12 BOLTS"), _context())
    assert result.status == ep.BLOCKED_CONFLICT
    assert "R6_EXISTING_CONFLICT" in result.reasons


def test_fabricator_decision_without_engineer():
    result = evaluate_claim(
        _claim(field="fabrication_mark", value="PT-001",
               authority=AUTHORITY_FABRICATOR_INTERPRETATION,
               source=None, text=None),
        _context())
    assert result.status == ep.FABRICATOR_DECISION
    assert result.status != ep.PROMOTED_FACT


def test_fabricator_cannot_establish_design_fact():
    result = evaluate_claim(
        _claim(field="bolt_grade", value="8.8",
               authority=AUTHORITY_FABRICATOR_INTERPRETATION,
               source=None, text="8.8 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_AUTHORITY


def test_ai_extraction_is_candidate():
    result = evaluate_claim(
        _claim(authority=AUTHORITY_AI_EXTRACTED, text="M12 BOLTS"),
        _context())
    assert result.status == ep.CANDIDATE
    waiting = evaluate_claim(
        _claim(authority=AUTHORITY_AI_AWAITING_REVIEW, text="M12 BOLTS"),
        _context())
    assert waiting.status == ep.CANDIDATE


def test_engineer_authority_requires_signed_verified_document():
    claim = _claim(
        field="bolt_grade", value="4.6/S", text="M12 4.6/S BOLTS",
        authority=ep.AUTHORITY_ENGINEER_CONFIRMATION,
        authority_support=AuthoritySupport(signed=True, document_verified=True))
    assert evaluate_claim(claim, _context()).status == ep.PROMOTED_FACT
    unsigned = _claim(
        field="bolt_grade", value="4.6/S", text="M12 4.6/S BOLTS",
        authority=ep.AUTHORITY_ENGINEER_CONFIRMATION,
        authority_support=AuthoritySupport(signed=False, document_verified=True))
    assert evaluate_claim(unsigned, _context()).status == ep.BLOCKED_AUTHORITY


def test_canonical_aliases():
    assert ep.canonical_field("grade", "CONNECTION") == "bolt_grade"
    assert ep.canonical_field("nominal_size", "CONNECTION") == "bolt_size"
    assert ep.canonical_field("hole_diameters_mm", "PART") == "hole_diameter"
    assert ep.canonical_field("length_mm", "PART") == "outline_length_mm"
    assert ep.canonical_field("slot_geometry", "PART") == "slot_cutout"


def test_weld_size_and_extent_are_separate_claims():
    size = evaluate_claim(
        _claim(field="weld_size", value=6, text="6 FWAR",
               detail="38/S101", source=_source(detail="38/S101")),
        _context(entity_details={"SS-CX-T1": frozenset({"38/S101"})}))
    assert size.status == ep.PROMOTED_FACT
    extent = evaluate_claim(
        _claim(field="weld_extent", value="all round", text="6 FWAR",
               detail="38/S101", source=_source(detail="38/S101")),
        _context(entity_details={"SS-CX-T1": frozenset({"38/S101"})}))
    assert extent.status == ep.CANDIDATE
    assert "R5_EXTENT_POLICY_UNRESOLVED" in extent.reasons
    allowed = evaluate_claim(
        _claim(field="weld_extent", value="all round", text="6 FWAR",
               detail="38/S101", source=_source(detail="38/S101")),
        _context(entity_details={"SS-CX-T1": frozenset({"38/S101"})},
                 fwar_means_all_round=True))
    assert allowed.status == ep.PROMOTED_FACT


def test_source_verification_can_establish_an_omitted_value():
    claim = _claim(
        field="bolt_grade", value="8.8/S", text="8.8/S BOLTS",
        detail="38/S101", source=_source(detail="38/S101"),
        origin="SOURCE_VERIFICATION")
    result = evaluate_claim(
        claim, _context(entity_details={"SS-CX-T1": frozenset({"38/S101"})}))
    assert result.status == ep.PROMOTED_FACT


def test_claim_id_is_deterministic():
    claim = _claim(field="bolt_grade", value="4.6/S",
                   text="M12 4.6/S BOLTS")
    assert claim.resolved_claim_id == claim.resolved_claim_id
    other = _claim(field="bolt_grade", value="4.6/S",
                   text="M12 4.6/S BOLTS")
    assert claim.resolved_claim_id == other.resolved_claim_id


def test_grade_not_applicable_to_coach_screws():
    result = evaluate_claim(
        _claim(field="bolt_grade", value="4.6/S",
               text="2-M12 COACH SCREWS AT GAUGE"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_GRADE_NOT_APPLICABLE_TO_FASTENER_KIND" in result.reasons


def test_hole_diameter_is_not_bolt_size():
    result = evaluate_claim(
        _claim(field="hole_diameter", value=12, text="2-M12 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_HOLE_DIAMETER_IS_BOLT_SIZE" in result.reasons


def test_material_grade_standard_is_not_a_grade():
    result = evaluate_claim(
        _claim(entity_type="PART", entity_id="SS-PT-T1",
               field="material_grade", value="NZS 3404", text="NZS 3404"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_NOT_A_MEMBER_GRADE" in result.reasons
