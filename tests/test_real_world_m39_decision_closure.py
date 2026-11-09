"""M39 — real decision-closure, clarification-document and admission tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfReader

REPO = Path(__file__).resolve().parents[1]
M39 = REPO / "artifacts" / "a006-m39-production-package"
REPORTS = Path("/Users/chad/Documents/steelspec-reports")
PDF = REPORTS / "STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.pdf"
MD = REPORTS / "STEELSPEC-A006-M39-ENGINEER-CLARIFICATION-PACKAGE.md"


def _require() -> None:
    if not M39.is_dir():
        pytest.skip("the M39 package has not been built")


def _read(relative: str):
    return json.loads((M39 / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registers():
    _require()
    return {
        "decisions": _read("registers/m39-decision-review-register.json"),
        "traceability": _read(
            "registers/m39-decision-entity-traceability.json"),
        "special": _read("registers/m39-special-issues-register.json"),
        "responses": _read("registers/m39-engineer-response-register.json"),
        "template": _read("registers/m39-engineer-response-template.json"),
        "admission": _read(
            "registers/m39-controlled-admission-specification.json"),
        "dashboard": _read(
            "registers/m39-outstanding-decision-dashboard.json"),
        "images": _read("registers/m39-clarification-image-register.json"),
        "readmission": _read("registers/m39-readmission-plan.json"),
        "documents": _read(
            "registers/m39-clarification-document-register.json"),
        "review": _read("registers/m39-review-register.json"),
    }


def test_all_71_decisions_are_present_exactly_once(registers):
    register = registers["decisions"]
    assert register["decision_count"] == 71
    ids = [item["decision_id"] for item in register["decisions"]]
    assert len(ids) == 71
    assert len(set(ids)) == 71
    assert "M38-DEC-001" in ids
    assert "M38-DEC-071" in ids


def test_priority_and_status_counts(registers):
    register = registers["decisions"]
    assert register["priority_counts"] == {
        "CRITICAL": 28, "HIGH": 39, "MEDIUM": 4}
    assert register["status_counts"] == {
        "CONFLICTED": 4,
        "ENGINEERING_APPROVAL_REQUIRED": 1,
        "OPEN_GENUINELY_ABSENT": 7,
        "OPEN_UNRESOLVED": 59,
    }


def test_every_decision_retains_entities_and_evidence(registers):
    for decision in registers["decisions"]["decisions"]:
        assert (
            decision["affected_components"]
            or decision["affected_connections"]), decision["decision_id"]
        assert decision["affected_fields"], decision["decision_id"]
        assert decision["evidence"], decision["decision_id"]
        assert any(
            item.get("sha256") for item in decision["evidence"]), (
            decision["decision_id"])
        assert decision["blocks_fabrication"] is True
        assert decision["required_response"]


def test_special_issues_are_explicit(registers):
    issues = registers["special"]["issues"]
    assert len(issues) == 16
    statuses = {item["status"] for item in issues}
    assert "NOT_COVERED" not in statuses
    by_title = {item["title"]: item for item in issues}
    assert by_title[
        "Correctly attributed 6 mm fillet weld all round on 35/S102"][
        "status"] == "ALREADY_VERIFIED"
    assert by_title[
        "Architectural references outside structural authority"][
        "status"] == "COVERED"


def test_specific_cross_detail_and_conflict_questions(registers):
    decisions = registers["decisions"]["decisions"]
    association = [
        item for item in decisions
        if item["family"] == "detail_association"
        and "SS-PT-0003" in item["affected_components"]]
    assert association
    target = association[0]
    assert "29/S101" in target["detail_references"]
    assert any(
        "250x90x10" in (item.get("callout_text") or "")
        for item in target["evidence"])
    assert any(
        item.get("conflict_id") == "M37-CROSS-DETAIL-29/S101"
        for item in target["conflicts"])

    anchor = [
        item for item in decisions
        if item["family"] == "bolt_grade"
        and "SS-PT-0014" in item["affected_components"]]
    assert anchor
    assert any(
        item.get("conflict_id") == "M30B-SS-PT-0014-ANCHOR-GRADE"
        for item in anchor[0]["conflicts"])

    weld = [
        item for item in decisions
        if item["family"] == "weld"
        and "SS-PT-0013" in item["affected_components"]]
    assert weld
    assert any(
        item.get("conflict_id") == "M36-SS-PT-0013-WELD-MISATTRIBUTION"
        for item in weld[0]["conflicts"])


def test_response_register_and_admission_specification(registers):
    register = registers["responses"]
    assert register["record_count"] == 71
    assert all(
        item["status"] == "AWAITING_RESPONSE"
        for item in register["records"])
    template = registers["template"]
    assert "RESOLVED_BY_APPROVED_DESIGN_REVISION" in template[
        "allowed_outcomes"]
    assert "SIGNED" in template["approval_statuses"]
    admission = registers["admission"]
    assert admission["reverification_required"] is True
    assert admission["fabrication_ready"] is False
    assert any("informal" in rule.lower() for rule in admission["rules"])


def test_traceability_and_dashboard(registers):
    traceability = registers["traceability"]
    assert traceability["decision_count"] == 71
    assert traceability["entity_count"] == 42
    assert "SS-PT-0014" in traceability["by_entity"]
    assert "SS-CX-0024" in traceability["by_entity"]
    dashboard = registers["dashboard"]
    assert dashboard["decision_count"] == 71
    assert len(dashboard["rows"]) == 71
    assert dashboard["response_counts"] == {"AWAITING_RESPONSE": 71}


def test_readmission_plan_with_no_responses(registers):
    plan = registers["readmission"]
    assert plan["decision_count"] == 71
    assert plan["response_count"] == 0
    assert plan["admitted_count"] == 0
    assert plan["unresolved_count"] == 71
    assert len(plan["remaining_decision_ids"]) == 71
    assert plan["reverification_required"] is False
    assert plan["fabrication_ready"] is False


def test_clarification_documents_exist_and_are_complete(registers):
    assert PDF.is_file()
    assert MD.is_file()
    document_register = registers["documents"]
    assert len(document_register["documents"]) == 2
    text = "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(PDF)).pages)
    assert len(PdfReader(str(PDF)).pages) >= 70
    assert "CRITICAL DECISIONS" in text
    assert "HIGH-PRIORITY DECISIONS" in text
    assert "MEDIUM-PRIORITY DECISIONS" in text
    assert "M38-DEC-001" in text
    assert "M38-DEC-071" in text
    markdown = MD.read_text(encoding="utf-8")
    assert markdown.count("### M38-DEC-") == 71
    assert "ENGINEERING CLARIFICATION" in markdown


def test_detail_crops_are_page_specific(registers):
    images = registers["images"]
    assert images["image_count"] == 20
    pairs = {
        (item["detail_reference"], item["source_page"])
        for item in images["images"]}
    assert ("20/S101", 12) in pairs
    assert ("24/S101", 11) in pairs
    assert ("24/S101", 12) in pairs
    assert ("29/S101", 12) in pairs
    assert ("41/S101", 13) in pairs
    for item in images["images"]:
        path = M39 / item["path"]
        assert path.is_file()
        assert item["source_file"] == (
            "38958_60 Sarsfield Structural drawings.pdf")


def test_no_fabrication_drawings_were_generated(registers):
    review = registers["review"]
    assert review["sheet_count"] == 0
    assert review["clarification_document_count"] == 2
    assert "no fabrication drawings" in review["statement"].lower()
