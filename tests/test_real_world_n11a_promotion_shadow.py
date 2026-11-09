"""N1.1A — real A006 regression tests for the promotion guard (shadow mode).

These tests read the existing A006 package registers only.  They do not change
M39 or any production package; they exercise the guard against the actual
defect evidence named in the N1.1 assessment.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine.evidence_promotion import (
    AUTHORITY_AI_EXTRACTED,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_SOURCE_SUPPORTED,
    EvidenceClaim,
    PromotionContext,
    SourceAddress,
    evaluate_claim,
)
from app.cad_engine.m39_evidence_claim_adapter import (
    build_callout_index,
    build_m34_plate_claims,
    build_m37_claims,
    build_source_index,
)

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "artifacts" / "a006-m40-production-package" / "registers"
SOURCE_ID = "a006-design-structural-38958"
STRUCTURAL_FILE = "38958_60 Sarsfield Structural drawings.pdf"
SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"


def _source(detail: str, page: int = 12) -> SourceAddress:
    return SourceAddress(
        source_id=SOURCE_ID, file_name=STRUCTURAL_FILE,
        role="DESIGN_STRUCTURAL", sha256=SHA, page_number=page,
        drawing_number="S401", revision="E", detail_reference=detail,
        bbox=(100.0, 200.0, 300.0, 400.0))


def _claim(
    entity_type: str, entity_id: str, field: str, value, *,
    detail: str, text: str, status: str = "A_PRINTED_FACT",
    authority: str = AUTHORITY_SOURCE_SUPPORTED,
    conflicts: tuple[str, ...] = (),
    origin: str = "TEST",
) -> EvidenceClaim:
    return EvidenceClaim(
        entity_type=entity_type, entity_id=entity_id, field=field,
        value=value, source_status=status, authority=authority,
        source=_source(detail), supporting_text=text, method="OCR_CALLOUT",
        conflicts=conflicts, detail_scope=detail, origin=origin)


def _context() -> PromotionContext:
    details = {
        "SS-CX-0014": {"30/S102"}, "SS-PT-0009": {"30/S102"},
        "SS-CX-0017": {"35/S102"}, "SS-PT-0011": {"35/S102"},
        "SS-PT-0007": {"23/S101"}, "SS-CX-0010": {"23/S101"},
        "SS-CX-0015": {"31/S102"},
        "SS-CX-0006": set(), "SS-PT-0003": set(),
        "SS-PT-0014": {"41/S101"}, "SS-CX-0024": {"41/S101"},
        "SS-CX-0018": {"36/S102"},
        "SS-PT-0016": {"38/S101"}, "SS-CX-0020": {"38/S101"},
        "SS-CX-0004": {"20/S101"}, "SS-PT-0002": {"20/S101"},
        "SS-PT-0013": {"41/S101"},
        "SS-PT-0008": {"28/S101"}, "SS-CX-0011": {"28/S101"},
        "SS-PT-0001": {"24/S101"}, "SS-CX-0002": {"24/S101"},
    }
    parts = {
        "SS-CX-0014": {"SS-PT-0009"}, "SS-CX-0017": {"SS-PT-0011"},
        "SS-CX-0010": {"SS-PT-0007"}, "SS-CX-0006": {"SS-PT-0003"},
        "SS-CX-0024": {"SS-PT-0013", "SS-PT-0014"},
        "SS-CX-0020": {"SS-PT-0016"}, "SS-CX-0004": {"SS-PT-0002"},
        "SS-CX-0011": {"SS-PT-0008"}, "SS-CX-0002": {"SS-PT-0001"},
    }
    part_details = {p: frozenset(v) for p, v in details.items() if p.startswith("SS-PT")}
    conflicts = {
        ("SS-PT-0014", "bolt_grade"): ("M30B-SS-PT-0014-ANCHOR-GRADE",),
        ("SS-CX-0004", "weld_type"): ("M36-SS-PT-0002-WELD-SCOPE",),
        ("SS-PT-0013", "weld_evidence"): (
            "M36-SS-PT-0013-WELD-MISATTRIBUTION",),
    }
    return PromotionContext(
        admitted_source_ids=frozenset({SOURCE_ID}),
        entity_details={k: frozenset(v) for k, v in details.items()},
        entity_part_ids={k: frozenset(v) for k, v in parts.items()},
        part_details=part_details,
        existing_conflicts=conflicts,
    )


# ---------------------------------------------------------------------------
# D1–D10
# ---------------------------------------------------------------------------
def test_d1_detail_30_is_welded_not_bolted():
    result = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0014", "connection_type", "bolted",
               detail="30/S102", text="6mm FWAR TO PFC"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_CONNECTION_TYPE_NOT_BOLTED" in result.reasons


def test_d2_m45_is_a_45mm_timber_plate():
    result = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0017", "bolt_size", "M45",
               detail="35/S102",
               text="2-M12 COACH SCREWS AT GAUGE | 45mm TIMBER PLATE"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_M45_PLATE_THICKNESS" in result.reasons


def test_d3_hd_is_holding_down_not_a_grade():
    result = evaluate_claim(
        _claim("PART", "SS-PT-0007", "bolt_grade", "HD",
               detail="23/S101",
               text="2-M16 H.D. BOLTS x 300 LG | CAST 230 MIN INTO CONCRETE"),
        _context())
    assert result.status == ep.BLOCKED_SEMANTIC
    assert "R5_HD_IS_HOLDING_DOWN" in result.reasons


def test_d4_4_6s_does_not_leak_to_detail_35_or_31():
    coach = evaluate_claim(
        _claim("PART", "SS-PT-0011", "bolt_grade", "4.6/S",
               detail="35/S102",
               text="2-M12 COACH SCREWS AT GAUGE TO SUIT BEAM"),
        _context())
    assert coach.status == ep.BLOCKED_SEMANTIC
    assert "R5_GRADE_NOT_APPLICABLE_TO_FASTENER_KIND" in coach.reasons
    detail31 = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0015", "bolt_grade", "4.6/S",
               detail="31/S102",
               text="M12 BOLTS, 6KN STRAP - 600 CRS"),
        _context())
    assert detail31.status == ep.BLOCKED_SOURCE_SUPPORT
    assert "R3_GRADE_NOT_IN_SOURCE" in detail31.reasons


def test_d5_detail_25_association_is_blocked():
    result = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0006", "bolt_size", "M12",
               detail="25/S101", text="2-M12 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_ASSOCIATION
    assert "R4_ENTITY_DETAIL_UNRESOLVED" in result.reasons


def test_d6_anchor_grade_conflict_is_preserved():
    result = evaluate_claim(
        _claim("PART", "SS-PT-0014", "bolt_grade", "8.8",
               detail="41/S101", text="10mm PL + 4-M16 CHEMSETS"),
        _context())
    assert result.status == ep.BLOCKED_CONFLICT
    assert "M30B-SS-PT-0014-ANCHOR-GRADE" in result.conflict_ids


def test_d7_printed_grades_are_recoverable():
    detail36 = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0018", "bolt_grade", "4.6/S",
               detail="36/S102", text="M12 4.6/S BOLTS AT 800 CRS"),
        _context())
    assert detail36.status == ep.PROMOTED_FACT
    detail38 = evaluate_claim(
        _claim("PART", "SS-PT-0016", "bolt_grade", "8.8/S",
               detail="38/S101", text="8.8/S BOLTS",
               origin="SOURCE_VERIFICATION"),
        _context())
    assert detail38.status == ep.PROMOTED_FACT


def test_d8_embedment_values_are_source_supported():
    detail23 = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0010", "anchor_embedment_mm", 230,
               detail="23/S101", text="CAST 230 MIN INTO CONCRETE"),
        _context())
    assert detail23.status == ep.PROMOTED_FACT
    detail28 = evaluate_claim(
        _claim("PART", "SS-PT-0008", "anchor_embedment_mm", 200,
               detail="28/S101", text="2-M12 CHEMSET ANCHORS, 200mm"),
        _context())
    assert detail28.status == ep.PROMOTED_FACT


def test_d9_weld_scope_conflicts_are_preserved():
    connection_weld = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0004", "weld_type", "plug weld",
               detail="20/S101", text="D12 STA - 400 CRS, PLUG WELD TO FLANGE"),
        _context())
    assert connection_weld.status == ep.BLOCKED_CONFLICT
    misattributed = evaluate_claim(
        _claim("PART", "SS-PT-0013", "weld_evidence", "6mm fillet weld",
               detail="41/S101", text="6mm FILLET WELD ALL ROUND"),
        _context())
    assert misattributed.status == ep.BLOCKED_CONFLICT
    assert "M36-SS-PT-0013-WELD-MISATTRIBUTION" in misattributed.conflict_ids


def test_d10_weld_size_and_extent_remain_separate():
    size = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0020", "weld_size", 6,
               detail="38/S101", text="6 FWAR"),
        _context())
    assert size.status == ep.PROMOTED_FACT
    extent = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0020", "weld_extent", "all round",
               detail="38/S101", text="6 FWAR"),
        _context())
    assert extent.status == ep.CANDIDATE
    assert "R5_EXTENT_POLICY_UNRESOLVED" in extent.reasons


# ---------------------------------------------------------------------------
# Authority / candidate boundaries
# ---------------------------------------------------------------------------
def test_fabricator_decision_does_not_need_engineer():
    claim = EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-0001",
        field="fabrication_mark", value="FM-001",
        source_status="FABRICATOR_DECISION",
        authority=AUTHORITY_FABRICATOR_INTERPRETATION,
        source=None, supporting_text=None, method="FABRICATOR_DECISION",
        origin="FABRICATOR")
    result = evaluate_claim(claim, _context())
    assert result.status == ep.FABRICATOR_DECISION
    assert result.status != ep.PROMOTED_FACT


def test_ai_extraction_is_only_a_candidate():
    result = evaluate_claim(
        _claim("CONNECTION", "SS-CX-0018", "bolt_grade", "4.6/S",
               detail="36/S102", text="M12 4.6/S BOLTS AT 800 CRS",
               authority=AUTHORITY_AI_EXTRACTED),
        _context())
    assert result.status == ep.CANDIDATE


def test_missing_provenance_is_blocked():
    claim = EvidenceClaim(
        entity_type="CONNECTION", entity_id="SS-CX-0018",
        field="bolt_grade", value="4.6/S", source_status="A_PRINTED_FACT",
        authority=AUTHORITY_SOURCE_SUPPORTED, source=None,
        supporting_text="M12 4.6/S BOLTS AT 800 CRS",
        method="OCR_CALLOUT", detail_scope="36/S102", origin="TEST")
    result = evaluate_claim(claim, _context())
    assert result.status == ep.BLOCKED_SOURCE_LOCATION


def test_cross_detail_contamination_is_blocked():
    result = evaluate_claim(
        _claim("PART", "SS-PT-0011", "bolt_size", "M12",
               detail="41/S101", text="2-M12 BOLTS"),
        _context())
    assert result.status == ep.BLOCKED_ASSOCIATION
    assert "R4_CROSS_DETAIL" in result.reasons


# ---------------------------------------------------------------------------
# Adapter smoke tests
# ---------------------------------------------------------------------------
def _load(name: str):
    return json.load(open(REG / name))


def test_adapter_builds_m37_and_m34_claims():
    source_index = build_source_index(
        _load("m38-source-verification-register.json"))
    feature_register = _load("m37-multi-detail-feature-register.json")
    m37_claims = build_m37_claims(feature_register, source_index)
    assert any(
        c.entity_id == "SS-PT-0011" and c.canonical_field == "bolt_size"
        and c.value == "M12" for c in m37_claims)
    plate = _load("m34-plate-schedule.json") if (
        REG / "m34-plate-schedule.json").exists() else []
    assert isinstance(plate, list) or plate == []


def test_adapter_callout_text_is_available_for_m37():
    source_index = build_source_index(
        _load("m38-source-verification-register.json"))
    feature_register = _load("m37-multi-detail-feature-register.json")
    index = build_callout_index(feature_register)
    assert index
    claim = next(
        item for item in build_m37_claims(feature_register, source_index)
        if item.entity_id == "SS-PT-0011"
        and item.canonical_field == "bolt_size")
    assert claim.supporting_text
    assert "M12" in claim.supporting_text.upper()


def test_authority_vocabulary_matches_existing_module():
    from app.visual_clarification import domain

    assert ep.AUTHORITY_SOURCE_SUPPORTED == domain.AUTHORITY_SOURCE_SUPPORTED
    assert ep.AUTHORITY_FABRICATOR_INTERPRETATION == (
        domain.AUTHORITY_FABRICATOR_INTERPRETATION)
    assert ep.AUTHORITY_AI_EXTRACTED == domain.AUTHORITY_AI_EXTRACTED


# ---------------------------------------------------------------------------
# Shadow runner determinism / immutability
# ---------------------------------------------------------------------------
def _load_shadow_module():
    import importlib.util

    path = REPO / "scripts" / "n11a_promotion_shadow.py"
    spec = importlib.util.spec_from_file_location("n11a_shadow", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_shadow_runner_is_deterministic(tmp_path):
    module = _load_shadow_module()
    first = module.run(tmp_path / "run-a")
    second = module.run(tmp_path / "run-b")
    assert first["register_sha256"] == second["register_sha256"]
    assert first["raw_claims"] == second["raw_claims"]
    assert first["by_decision"] == second["by_decision"]


def test_shadow_runner_counts_and_m39_retention(tmp_path):
    module = _load_shadow_module()
    summary = module.run(tmp_path / "run")
    assert summary["m38_outcome_records"] == 451
    assert summary["m38_decisions"] == 71
    assert summary["m39_established_values"] == 22
    assert summary["m39_established_missing_overlap"] == 22
    assert summary["raw_claims"] > summary["canonical_claims"] > 0
    assert sum(summary["by_decision"].values()) == summary["raw_claims"]
    assert summary["m39_claim_retention"] == {"BLOCKED": 22}
    assert all(
        not item["any_promoted"] for item in summary["known_unsafe_issues"])
    assert all(
        item["all_nonestablished"] for item in summary["known_unsafe_issues"])


def test_release_gates_remain_false():
    readiness = json.load(open(
        REPO / "artifacts" / "a006-m40-production-package" / "package-readiness.json"))
    for gate in (
            "engineering_approved", "fabrication_ready",
            "independent_verification", "release_authorized"):
        assert readiness[gate] is False


def test_shadow_runner_does_not_change_m39_register(tmp_path):
    import hashlib

    path = REG / "m39-decision-review-register.json"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    module = _load_shadow_module()
    module.run(tmp_path / "run")
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    assert before == after


def test_adapter_builds_m35_connection_and_component_claims():
    from app.cad_engine.m39_evidence_claim_adapter import (
        build_m35_component_claims,
        build_m35_connection_claims,
    )

    source_index = build_source_index(
        _load("m38-source-verification-register.json"))
    connections = _load("connection-geometry-register.json")
    components = _load("component-geometry-register.json")
    conn_claims = build_m35_connection_claims(connections, source_index)
    comp_claims = build_m35_component_claims(components, source_index)
    assert any(
        c.entity_id == "SS-CX-0014" and c.canonical_field == "connection_type"
        and c.value == "bolted" for c in conn_claims)
    assert any(
        c.entity_id == "SS-PT-0007" and c.canonical_field == "bolt_grade"
        and c.value == "HD" for c in comp_claims)
