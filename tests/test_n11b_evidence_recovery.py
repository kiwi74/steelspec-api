"""N1.1B — evidence recovery and provenance backfill (shadow mode only).

These tests pin the recovery guarantees required by N1.1B: provenance survives
adaptation, composites rebind to the correct entity, derivations carry their
printed inputs, M36 evidence classes stay separated, M37 association cases are
never silently dropped, aliases preserve context, and fabricator decisions stay
distinct from design facts.  No production register is changed.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from app.cad_engine import evidence_promotion as ep
from app.cad_engine.evidence_promotion import (
    AUTHORITY_DERIVED,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_SOURCE_SUPPORTED,
    EvidenceClaim,
    PromotionContext,
    SourceAddress,
    canonical_field,
    evaluate_claim,
)
from app.cad_engine.m39_evidence_claim_adapter import (
    build_all_claims,
    build_m23_claims,
    build_m35_component_claims,
    build_m36_component_claims,
    build_m37_coverage_claims,
    build_source_index,
)

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "artifacts" / "a006-m40-production-package" / "registers"
SCHEDULES = REPO / "artifacts" / "a006-m34-production-package" / "schedules"
M38_RECOVERY = REPO / "artifacts" / "a006-m38-recovery"
SOURCE_ID = "a006-design-structural-38958"
STRUCTURAL_FILE = "38958_60 Sarsfield Structural drawings.pdf"
SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
PROMOTED = frozenset({ep.PROMOTED_FACT, ep.PROMOTED_DERIVED})


def _load(path: Path):
    return json.load(open(path))


def _shadow_module():
    path = REPO / "scripts" / "n11a_promotion_shadow.py"
    spec = importlib.util.spec_from_file_location("n11b_shadow", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def shadow():
    import tempfile

    module = _shadow_module()
    out = Path(tempfile.mkdtemp(prefix="n11b-shadow-"))
    summary = module.run(out)
    register = _load(out / "shadow-register.json")
    return summary, register["records"]


def _source(
    detail: str = "24/S101", page: int = 12,
    bbox: tuple[float, float, float, float] | None = (1.0, 2.0, 3.0, 4.0),
    sha: str | None = SHA,
) -> SourceAddress:
    return SourceAddress(
        source_id=SOURCE_ID, file_name=STRUCTURAL_FILE,
        role="DESIGN_STRUCTURAL", sha256=sha, page_number=page,
        drawing_number="S401", revision="E", detail_reference=detail,
        bbox=bbox, bbox_coordinate_system="PDF_POINTS" if bbox else None)


def _context(**overrides) -> PromotionContext:
    base = dict(
        admitted_source_ids=frozenset({SOURCE_ID}),
        admitted_source_index={
            SOURCE_ID: {
                "file_name": STRUCTURAL_FILE, "role": "DESIGN_STRUCTURAL",
                "sha256": SHA}},
        entity_details={
            "SS-PT-T1": frozenset({"24/S101"}),
            "SS-CX-T1": frozenset({"24/S101"})},
        entity_part_ids={"SS-CX-T1": frozenset({"SS-PT-T1"})},
        part_details={"SS-PT-T1": frozenset({"24/S101"})})
    base.update(overrides)
    return PromotionContext(**base)


def _claim(
    *, entity_type="PART", entity_id="SS-PT-T1", field="outline_thickness_mm",
    value=10, status="FACT", authority=AUTHORITY_SOURCE_SUPPORTED,
    source=None, text="10mm PL", detail="24/S101", calculation=None,
    inputs=(), input_ids=(), origin="TEST",
    verification=None,
) -> EvidenceClaim:
    return EvidenceClaim(
        entity_type=entity_type, entity_id=entity_id, field=field,
        value=value, source_status=status, authority=authority,
        source=source if source is not None else _source(),
        supporting_text=text, method="OCR_CALLOUT", detail_scope=detail,
        calculation=calculation, calculation_inputs=tuple(inputs),
        input_claim_ids=tuple(input_ids), origin=origin,
        source_verification_status=verification)


def _value_key(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):g}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(sorted(_value_key(item) for item in value)) + "]"
    return str(value).strip().lower()


def _rows(rows, entity_id, field):
    return [
        row for row in rows
        if row["entity_id"] == entity_id and row["canonical_field"] == field]


# ---------------------------------------------------------------------------
# 1. Provenance preservation through the adapter
# ---------------------------------------------------------------------------
def test_adapter_preserves_provenance_for_recovered_m38_claim():
    source_index = build_source_index(
        _load(REG / "m38-source-verification-register.json"))
    records = _load(M38_RECOVERY / "m38-query-reassessment-register.json")["records"]
    feature = _load(REG / "m37-multi-detail-feature-register.json")
    claims = build_all_claims(
        feature_register=feature, m38_records=records,
        source_register=_load(REG / "m38-source-verification-register.json"))
    claim = next(
        item for item in claims
        if item.entity_id == "SS-CX-0010"
        and item.canonical_field == "anchor_embedment_mm"
        and item.value == 230)
    assert claim.supporting_text
    assert "230" in claim.supporting_text
    assert claim.source is not None
    assert claim.source.sha256 == SHA
    assert claim.source.page_number == 12
    assert claim.source.detail_reference == "23/S101"
    assert claim.source.bbox is not None
    assert claim.entity_association == "M38_EVIDENCE_REFERENCE"
    assert source_index[SOURCE_ID]["sha256"] == SHA


# ---------------------------------------------------------------------------
# 2. Exact source SHA matching
# ---------------------------------------------------------------------------
def test_source_sha_must_match_the_admitted_index():
    good = _claim(text="10mm PL")
    assert evaluate_claim(good, _context()).status == ep.PROMOTED_FACT
    mismatched = _claim(source=_source(sha="0" * 64), text="10mm PL")
    blocked = evaluate_claim(mismatched, _context())
    assert blocked.status == ep.BLOCKED_SOURCE_AUTHORITY
    assert "R2_SHA256_MISMATCH" in blocked.reasons


# ---------------------------------------------------------------------------
# 3. Missing or incomplete supporting text
# ---------------------------------------------------------------------------
def test_page_verified_bbox_without_text_or_derivation_is_blocked():
    claim = _claim(
        text=None, verification="PAGE_VERIFIED", source=_source())
    result = evaluate_claim(claim, _context())
    assert result.status == ep.BLOCKED_SOURCE_SUPPORT
    assert "R3_VALUE_NOT_IN_SOURCE" in result.reasons


# ---------------------------------------------------------------------------
# 4. Correct part versus connection association
# ---------------------------------------------------------------------------
def test_connection_outline_is_rebound_to_the_part(shadow):
    _, rows = shadow
    assert not [
        row for row in rows
        if row["entity_id"] == "SS-CX-0024"
        and row["canonical_field"] in (
            "outline_length_mm", "outline_width_mm")]
    part = _rows(rows, "SS-PT-0014", "outline_length_mm")
    assert any(
        row["origin"] == "M23" and row["part_id"] == "SS-PT-0014"
        for row in part)
    assert any(row["decision"] == ep.PROMOTED_DERIVED for row in part)


# ---------------------------------------------------------------------------
# 5. The four composite recoveries
# ---------------------------------------------------------------------------
def test_four_composite_recoveries(shadow):
    _, rows = shadow
    for part, text in (
            ("SS-PT-0002", "PLUG WELD"),
            ("SS-PT-0009", "6mm FWAR TO PFC"),
            ("SS-PT-0016", "6 FWAR")):
        part_rows = _rows(rows, part, "weld_evidence")
        assert part_rows
        assert any(
            text in (row.get("supporting_text") or "")
            and row["entity_association"] == "CONNECTION_PART_ASSOCIATION"
            for row in part_rows)
        assert not any(row["decision"] in PROMOTED for row in part_rows)
    outline = _rows(rows, "SS-PT-0014", "outline_width_mm")
    assert any(row["decision"] == ep.PROMOTED_DERIVED for row in outline)


# ---------------------------------------------------------------------------
# 6. B15 remains candidate-only
# ---------------------------------------------------------------------------
def test_b15_remains_candidate_only(shadow):
    _, rows = shadow
    for field in ("member_association", "connected_members"):
        b15 = _rows(rows, "SS-CX-0026", field)
        assert b15
        assert all(row["decision"] == ep.CANDIDATE for row in b15)
        assert any(
            "R5_ARCHITECTURAL_MEMBER_NOT_STRUCTURAL_AUTHORITY"
            in row["reasons"] for row in b15)


# ---------------------------------------------------------------------------
# 7. Complete derivation inputs and calculations
# ---------------------------------------------------------------------------
def test_derivations_retain_printed_inputs_and_input_claims(shadow):
    _, rows = shadow
    expected = {
        ("SS-PT-0014", "outline_length_mm"): [170.0, 150.0, 30.0],
        ("SS-PT-0014", "outline_width_mm"): [40.0, 170.0, 40.0],
        ("SS-PT-0010", "outline_length_mm"): [35.0, 75.0, 35.0],
    }
    for (entity_id, field), inputs in expected.items():
        derived = [
            row for row in _rows(rows, entity_id, field)
            if row["decision"] == ep.PROMOTED_DERIVED]
        assert derived
        assert any(
            row["calculation"] and row["calculation_inputs"] == inputs
            and row["input_claim_ids"] for row in derived)
    centres = [
        row for row in _rows(rows, "SS-PT-0014", "hole_centres_mm")
        if row["decision"] == ep.PROMOTED_DERIVED]
    assert len(centres) == 4
    assert all(row["calculation"] and row["input_claim_ids"]
               for row in centres)
    count = [
        row for row in _rows(rows, "SS-PT-0014", "hole_count")
        if row["decision"] == ep.PROMOTED_DERIVED]
    assert count and all(row["calculation"] and row["input_claim_ids"]
                         for row in count)


# ---------------------------------------------------------------------------
# 8. R9 rejects incomplete derivations
# ---------------------------------------------------------------------------
def test_r9_rejects_incomplete_derivations():
    no_calculation = _claim(
        field="outline_length_mm", value=350, status="DERIVED",
        authority=AUTHORITY_DERIVED, text="170 + 150 + 30")
    result = evaluate_claim(no_calculation, _context())
    assert result.status == ep.BLOCKED_METHOD
    assert "R9_NO_CALCULATION" in result.reasons
    no_inputs = _claim(
        field="outline_length_mm", value=350, status="DERIVED",
        authority=AUTHORITY_DERIVED, text="170 + 150 + 30",
        calculation="170 + 150 + 30")
    result = evaluate_claim(no_inputs, _context())
    assert result.status == ep.BLOCKED_METHOD
    assert "R9_NO_INPUT_CLAIMS" in result.reasons
    complete = _claim(
        field="outline_length_mm", value=350, status="DERIVED",
        authority=AUTHORITY_DERIVED, text="170 + 150 + 30",
        calculation="170 + 150 + 30", inputs=(170, 150, 30),
        input_ids=("C1", "C2", "C3"))
    result = evaluate_claim(complete, _context())
    assert result.status == ep.PROMOTED_DERIVED


# ---------------------------------------------------------------------------
# 9. M36 status distinctions
# ---------------------------------------------------------------------------
def test_m36_evidence_classes_are_exact_and_separated(shadow):
    summary, rows = shadow
    assert summary["m36_claims"] == 296
    assert summary["m36_evidence_classes"] == {
        "PAGE_VERIFIED": 39,
        "DETAIL_LABEL_LOCATED": 144,
        "DETAIL_LABEL_NOT_LOCATED": 95,
        "NO_DETAIL_REFERENCE": 14,
        "OUTSIDE_M36_PAGE_SCOPE": 4,
    }
    m36 = [
        row for row in rows
        if row["origin"] in ("M36_COMPONENT", "M36_CONNECTION")]
    for status in ("DETAIL_LABEL_LOCATED", "DETAIL_LABEL_NOT_LOCATED",
                   "NO_DETAIL_REFERENCE", "OUTSIDE_M36_PAGE_SCOPE"):
        assert not [
            row for row in m36
            if row["source_verification_status"] == status
            and row["decision"] in PROMOTED]


# ---------------------------------------------------------------------------
# 10. Bbox-only and label-location-only rejection
# ---------------------------------------------------------------------------
def test_bbox_and_label_location_alone_do_not_promote():
    bbox_only = _claim(text=None, verification="PAGE_VERIFIED")
    assert evaluate_claim(
        bbox_only, _context()).status == ep.BLOCKED_SOURCE_SUPPORT
    label_only = _claim(
        text="10mm PL", verification="DETAIL_LABEL_LOCATED")
    result = evaluate_claim(label_only, _context())
    assert result.status == ep.CANDIDATE
    assert "R4_DETAIL_LABEL_ONLY" in result.reasons
    not_located = _claim(
        text="10mm PL", verification="DETAIL_LABEL_NOT_LOCATED")
    assert evaluate_claim(
        not_located, _context()).status == ep.BLOCKED_ASSOCIATION


# ---------------------------------------------------------------------------
# 11. All 18 UNBOUND and 6 AMBIGUOUS M37 cases
# ---------------------------------------------------------------------------
def test_all_m37_association_cases_are_represented(shadow):
    summary, rows = shadow
    coverage = [row for row in rows if row["origin"] == "M37_COVERAGE"]
    assert len(coverage) == 24
    assert summary["m37_coverage_claim_decisions"] == {
        "UNBOUND|BLOCKED_ASSOCIATION": 18,
        "AMBIGUOUS|CANDIDATE": 6,
    }
    assert all(row["decision"] not in PROMOTED for row in coverage)
    unresolved = [row for row in rows
                  if row["origin"] == "M37_ASSOCIATION"]
    assert len(unresolved) == 51
    assert all(row["decision"] not in PROMOTED for row in unresolved)


# ---------------------------------------------------------------------------
# 12. Alias canonicalisation and association preservation
# ---------------------------------------------------------------------------
def test_alias_canonicalisation_preserves_source_and_association():
    assert canonical_field("weld_requirement", "CONNECTION") == "weld_evidence"
    assert canonical_field("applicable_members", "CONNECTION") == (
        "member_association")
    assert canonical_field("hole_001_centre_mm", "PART") == "hole_centres_mm"
    assert canonical_field("length_mm", "PART") == "outline_length_mm"

    m23 = _load(REG / "evidence-closure-register.json")
    claims = build_all_claims(
        m23_recovered=m23["recovered_fields"],
        source_register=_load(REG / "m38-source-verification-register.json"),
        m35_connection_register=_load(
            REG / "connection-geometry-register.json"),
        m35_component_register=_load(
            REG / "component-geometry-register.json"))
    weld = [
        item for item in claims
        if item.entity_id == "SS-PT-0009" and item.origin == "M23"
        and item.canonical_field == "weld_evidence"]
    assert weld
    assert any(item.supporting_text == "6mm FWAR TO PFC" for item in weld)
    assert all(item.source and item.source.detail_reference for item in weld)
    plate = [
        item for item in claims
        if item.entity_id == "SS-PT-0014" and item.origin == "M23"
        and item.canonical_field in (
            "outline_length_mm", "outline_width_mm")
        and item.entity_association == "CONNECTION_PART_ASSOCIATION"]
    assert plate
    assert all(item.part_id == "SS-PT-0014" for item in plate)
    architectural = [
        item for item in claims
        if item.entity_id == "SS-CX-0026" and item.origin == "M23"
        and item.canonical_field in (
            "member_association", "connected_members")]
    assert architectural
    assert all(
        item.entity_association == "ARCHITECTURAL_APPLICABILITY"
        for item in architectural)


# ---------------------------------------------------------------------------
# 13. Fabricator decisions remain distinct from design FACT and approval
# ---------------------------------------------------------------------------
def test_fabricator_decision_is_not_a_design_fact_or_approval():
    manufacturing = _claim(
        field="fabrication_mark", value="FM-001", status="FABRICATOR_DECISION",
        authority=AUTHORITY_FABRICATOR_INTERPRETATION, source=None, text=None)
    result = evaluate_claim(manufacturing, _context())
    assert result.status == ep.FABRICATOR_DECISION
    assert result.status not in PROMOTED
    design = _claim(
        field="bolt_grade", value="8.8", status="FABRICATOR_DECISION",
        authority=AUTHORITY_FABRICATOR_INTERPRETATION, text="8.8 BOLTS")
    blocked = evaluate_claim(design, _context())
    assert blocked.status == ep.BLOCKED_AUTHORITY
    assert "R8_FABRICATOR_CANNOT_ESTABLISH_DESIGN_FACT" in blocked.reasons


# ---------------------------------------------------------------------------
# 14. No engineer signature prerequisite for a fabricator decision
# ---------------------------------------------------------------------------
def test_fabricator_decision_needs_no_engineer_signature():
    claim = EvidenceClaim(
        entity_type="PART", entity_id="SS-PT-T1", field="orientation",
        value="FLANGE_UP", source_status="FABRICATOR_DECISION",
        authority=AUTHORITY_FABRICATOR_INTERPRETATION, source=None,
        supporting_text=None, method="FABRICATOR_DECISION",
        origin="FABRICATOR")
    result = evaluate_claim(claim, _context())
    assert result.status == ep.FABRICATOR_DECISION
    assert result.required_authority is None


# ---------------------------------------------------------------------------
# 15. All nine known unsafe issues stay non-established
# ---------------------------------------------------------------------------
def test_all_nine_unsafe_issues_remain_non_established(shadow):
    summary, _ = shadow
    issues = summary["known_unsafe_issues"]
    assert len(issues) == 9
    assert all(item["all_nonestablished"] for item in issues)
    assert not any(item["any_promoted"] for item in issues)


# ---------------------------------------------------------------------------
# 16. No double-counting of canonical groups
# ---------------------------------------------------------------------------
def test_canonical_groups_are_not_double_counted(shadow):
    summary, rows = shadow
    groups = {
        (row["entity_id"], row["canonical_field"], _value_key(row["value"]))
        for row in rows if row["decision"] in PROMOTED}
    assert len(groups) == summary["promoted_canonical_groups"]
    assert all(
        row["decision"] not in PROMOTED
        for row in rows
        if row["entity_id"] == "SS-CX-0024"
        and row["canonical_field"] in (
            "outline_length_mm", "outline_width_mm"))
    assert not any(
        row["entity_id"] == "SS-CX-0026"
        and row["canonical_field"] in (
            "member_association", "connected_members")
        and row["decision"] in PROMOTED
        for row in rows)


# ---------------------------------------------------------------------------
# 17. Shadow output isolation from production registers
# ---------------------------------------------------------------------------
def test_shadow_output_does_not_change_production_registers():
    guarded = [
        REG / "m39-decision-review-register.json",
        REG / "m39-decision-entity-traceability.json",
        REG / "evidence-closure-register.json",
        REG / "connection-geometry-register.json",
        REG / "component-geometry-register.json",
        REG / "m36-connection-feature-binding-register.json",
        REG / "m36-component-feature-binding-register.json",
        REG / "m37-multi-detail-feature-register.json",
        REG / "m37-unresolved-callout-register.json",
    ]
    before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in guarded}
    import tempfile

    _shadow_module().run(Path(tempfile.mkdtemp(prefix="n11b-isolation-")))
    after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in guarded}
    assert before == after
    readiness = _load(
        REPO / "artifacts" / "a006-m40-production-package"
        / "package-readiness.json")
    for gate in ("engineering_approved", "fabrication_ready",
                 "independent_verification", "release_authorized"):
        assert readiness[gate] is False
