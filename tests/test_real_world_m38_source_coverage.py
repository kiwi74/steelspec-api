"""M38 — real source coverage, query reassessment and decision tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine.design_source_coverage import (
    METHOD_TEXT_LAYER,
    classify_page_patterns,
)
from app.cad_engine.design_annotation_extraction import extract_pdf_text_words

REPO = Path(__file__).resolve().parents[1]
M38 = REPO / "artifacts" / "a006-m38-production-package"
STRUCT = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/"
    "38958_60 Sarsfield Structural drawings.pdf")
A1 = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A1sheets_160318.pdf")
A3 = Path(
    "/Users/chad/Documents/Blair docs/60 Sarsfield/CONSTRUCTION PLANS/"
    "SAR16_construction_A3sheets_160318.pdf")


def _require() -> None:
    if not M38.is_dir():
        pytest.skip("the M38 package has not been built")


def _read(relative: str):
    return json.loads((M38 / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registers():
    _require()
    return {
        "sources": _read("registers/m38-source-verification-register.json"),
        "pages": _read("registers/m38-page-coverage-register.json"),
        "evidence": _read("registers/m38-design-evidence-register.json"),
        "queries": _read("registers/m38-query-reassessment-register.json"),
        "decisions": _read("registers/m38-engineering-decision-register.json"),
        "clarifications": _read(
            "registers/m38-engineer-clarification-register.json"),
        "cross": _read("registers/m38-cross-detail-check-register.json"),
        "gaps": _read("registers/m38-source-coverage-gaps.json"),
    }


def test_source_identity_and_page_counts(registers):
    sources = {
        item["source_id"]: item for item in registers["sources"]["sources"]}
    assert sources["a006-design-structural-38958"]["actual_sha256"] == (
        "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
    assert sources["a006-design-architectural-a1-160318"]["actual_sha256"] == (
        "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0")
    assert sources["a006-design-architectural-a3-160318"]["actual_sha256"] == (
        "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1")
    assert sources["a006-design-structural-38958"]["actual_page_count"] == 13
    assert sources["a006-design-architectural-a1-160318"]["actual_page_count"] == 25
    assert sources["a006-design-architectural-a3-160318"]["actual_page_count"] == 58
    assert all(item["verified"] for item in registers["sources"]["sources"])


def test_complete_page_coverage(registers):
    pages = registers["pages"]
    assert pages["page_count"] == 96
    assert pages["source_count"] == 3
    by_source = {item["source_id"]: item for item in pages["sources"]}
    assert by_source["a006-design-structural-38958"]["pages_covered"] == 13
    assert by_source["a006-design-architectural-a1-160318"]["pages_covered"] == 25
    assert by_source["a006-design-architectural-a3-160318"]["pages_covered"] == 58
    assert all(
        item["pages_with_words"] == item["pages_covered"]
        for item in pages["sources"])
    assert all(item["empty_pages"] == [] for item in pages["sources"])


def test_a1_a3_text_layers_are_readable_and_contain_no_steel_grade():
    for pdf, pages in ((A1, 25), (A3, 58)):
        words = extract_pdf_text_words(pdf, 1)
        assert len(words) > 100
        hits = classify_page_patterns(words)
        assert not any(hit.family == "steel_grade" for hit in hits)
    # A representative page from the architectural set.
    words = extract_pdf_text_words(A3, 15)
    assert len(words) > 100


def test_design_evidence_register_is_page_traced(registers):
    register = registers["evidence"]
    assert register["record_count"] > 0
    assert register["family_counts"]["dimension"] > 0
    assert register["family_counts"]["fastener"] > 0
    assert register["family_counts"]["weld"] > 0
    # No steel grade was found in the admitted architectural pages.
    assert register["family_counts"].get("steel_grade", 0) == 0
    for row in register["records"][:200]:
        assert row["source_id"]
        assert row["page_number"] >= 1
        assert row["family"]


def test_all_437_m37_queries_have_an_outcome(registers):
    register = registers["queries"]
    assert register["query_count"] == 451
    # 437 M37 queries + 14 supplemental anchor queries.
    assert sum(1 for item in register["records"]
               if item.get("source") != "M38_SUPPLEMENTAL") == 437
    categories = {
        item["outcome"] for item in register["records"]}
    assert "RESOLVED_BY_DETAIL_EVIDENCE" in categories
    assert "CONFLICTED" in categories
    assert "GENUINELY_ABSENT_FROM_INSPECTED_SOURCES" in categories
    assert "ENGINEERING_APPROVAL_REQUIRED" in categories


def test_anchor_embedment_values_are_discovered(registers):
    rows = {
        (item["entity_id"], item["field"]): item
        for item in registers["queries"]["records"]}
    assert rows[("SS-PT-0008", "anchor_embedment_mm")]["outcome"] == (
        "RESOLVED_BY_DETAIL_EVIDENCE")
    assert rows[("SS-PT-0008", "anchor_embedment_mm")]["value"] == 200
    assert rows[("SS-CX-0011", "anchor_embedment_mm")]["value"] == 200
    assert rows[("SS-CX-0010", "anchor_embedment_mm")]["value"] == 230
    assert rows[("SS-PT-0014", "anchor_embedment_mm")]["outcome"] in (
        "GLOBALLY_PRESENT_NOT_ENTITY_BOUND",
        "GLOBAL_PATTERN_PRESENT_NOT_ENTITY_BOUND",
        "INFERENCE_ONLY",
        "GENUINELY_ABSENT_FROM_INSPECTED_SOURCES")


def test_no_hole_diameter_is_resolved_or_invented(registers):
    rows = [
        item for item in registers["queries"]["records"]
        if item["field"] in (
            "hole_diameter_mm", "hole_diameters_mm", "bolt_diameter_mm")
        or "diameter" in item["field"]]
    assert rows
    for item in rows:
        assert item["outcome"] not in (
            "RESOLVED_BY_EXISTING_FACT_EVIDENCE",
            "RESOLVED_BY_DETAIL_EVIDENCE")
        assert item.get("value") in (None,)


def test_existing_conflicts_are_preserved(registers):
    records = registers["queries"]["records"]
    conflicts = [
        item for item in records if item["outcome"] == "CONFLICTED"]
    conflict_ids = {item.get("conflict_id") for item in conflicts}
    assert "M30B-SS-PT-0014-ANCHOR-GRADE" in conflict_ids
    assert "M36-SS-PT-0013-WELD-MISATTRIBUTION" in conflict_ids
    assert "M37-CROSS-DETAIL-29/S101" in conflict_ids


def test_cross_detail_checks_cover_the_required_questions(registers):
    checks = registers["cross"]["checks"]
    assert len(checks) == 5
    by_id = {item["check_id"]: item for item in checks}
    assert by_id["M38-XD-001"]["status"] == "CONFLICTED"
    assert by_id["M38-XD-002"]["status"] == "CONFLICTED"
    assert by_id["M38-XD-003"]["status"] == "VERIFIED"
    assert by_id["M38-XD-004"]["status"] == "OUTSIDE_STRUCTURAL_AUTHORITY"
    assert len(by_id["M38-XD-004"]["pages"]) == 2
    assert by_id["M38-XD-004"]["pages"][0]["page_number"] == 15
    assert "refer engineer detail" in by_id["M38-XD-004"]["pages"][0][
        "context"].lower()


def test_decisions_are_consolidated_and_traceable(registers):
    register = registers["decisions"]
    assert register["decision_count"] == 71
    assert register["status_counts"] == {
        "CONFLICTED": 4,
        "ENGINEERING_APPROVAL_REQUIRED": 1,
        "OPEN_GENUINELY_ABSENT": 7,
        "OPEN_UNRESOLVED": 59,
    }
    assert register["priority_counts"] == {
        "CRITICAL": 28, "HIGH": 39, "MEDIUM": 4}
    decisions = register["decisions"]
    assert sum(len(item["affects"]) for item in decisions) >= 451
    for decision in decisions:
        assert decision["blocks_fabrication"] is True
        assert decision["affected_entity_count"] == len(decision["affects"])
        assert decision["required_decision"]
    # Interface/face orientation is one consolidated decision.
    interface = [
        item for item in decisions if item["field_family"] == "interface"]
    assert len(interface) == 1
    assert interface[0]["affected_entity_count"] >= 50
    # Hole diameters are grouped by fastener family.
    holes = [
        item for item in decisions if item["field_family"] == "hole_diameter"]
    assert len(holes) == 5


def test_clarification_register_is_prioritised(registers):
    clarifications = registers["clarifications"]["clarifications"]
    assert len(clarifications) == 71
    assert [item["rank"] for item in clarifications] == list(
        range(1, 72))
    priorities = [item["priority"] for item in clarifications]
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    assert priorities == sorted(priorities, key=lambda value: order[value])
    assert all(item["blocks_fabrication"] is True for item in clarifications)


def test_source_coverage_gaps_are_explicit(registers):
    gaps = registers["gaps"]
    assert gaps["empty_pages"] == []
    assert "SS-PT-0003" in gaps["detail_not_located"]
    assert "SS-CX-0005" in gaps["detail_not_located"]
    assert "SS-CX-0006" in gaps["detail_not_located"]
    assert "SS-PT-0006" in gaps["no_detail_reference"]
    assert "SS-CX-0025" in gaps["outside_source_scope"]
