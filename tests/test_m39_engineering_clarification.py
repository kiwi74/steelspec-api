"""M39 — synthetic tests for clarification build and controlled admission."""
from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from app.cad_engine.engineering_clarification import (
    ADMITTED,
    CONFIRMED_EXISTING_DESIGN,
    NOT_ADMITTED_INFORMAL,
    NOT_ADMITTED_UNVERIFIED,
    PARTIALLY_ADMITTED,
    REJECTED,
    REJECTED_ADMISSION,
    REQUIRES_FURTHER_CLARIFICATION,
    RESOLVED_BY_APPROVED_DESIGN_REVISION,
    RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
    SUPERSEDED,
    SUPERSEDED_ADMISSION,
    EngineerResponse,
    admission_specification,
    build_dashboard,
    build_questions,
    build_response_register,
    build_special_issues,
    build_traceability,
    evaluate_admission,
    readmission_plan,
    response_template,
    validate_response,
)

SHA = "a" * 64


def _decision() -> dict:
    return {
        "decision_id": "M38-DEC-T1",
        "priority": "CRITICAL",
        "field_family": "weld",
        "status": "CONFLICTED",
        "title": "Confirm weld type, size and extent",
        "required_decision": "Confirm the weld requirement.",
        "affects": [{
            "entity_type": "CONNECTION", "entity_id": "SS-CX-T1",
            "field": "weld_size", "outcome": "CONFLICTED",
            "status": "CONFLICTED"}],
        "source_references": ["S401 page 12 detail 35/S102"],
    }


def _coverage() -> dict:
    return {
        "entities": [{
            "entity_type": "CONNECTION", "entity_id": "SS-CX-T1",
            "detail_reference": "35/S102", "bubble_page": 12,
            "coverage_status": "FEATURE_BOUND"}],
    }


def _features() -> dict:
    return {
        "details": [{
            "detail_reference": "35/S102",
            "bubble": {"page_number": 12, "drawing_number": "S401",
                       "revision": "E"},
            "callouts": [{
                "callout_id": "C1", "kind": "WELD",
                "text": "6mm FILLET WELD ALL ROUND",
                "parsed": {"size_mm": 6, "weld_type": "fillet",
                           "extent": "all round"},
                "bbox": [0, 0, 10, 10]}],
        }],
    }


def _source() -> dict:
    return {
        "sources": [{
            "source_id": "a006-design-structural-38958",
            "file_name": "STRUCTURAL.pdf",
            "actual_sha256": SHA,
            "actual_page_count": 13,
            "role": "DESIGN_STRUCTURAL",
        }],
    }


def _query_row() -> dict:
    return {
        "entity_id": "SS-CX-T1", "field": "weld_size",
        "outcome": "CONFLICTED", "conflict_id": "C-1",
        "note": "competing weld callouts",
        "evidence_pages": ["page 12"], "detail_reference": "35/S102",
    }


def _questions():
    return build_questions(
        decisions=(_decision(),), query_rows=(_query_row(),),
        coverage_register=_coverage(), feature_register=_features(),
        source_register=_source(), cross_checks=(),
        connection_rows={"SS-CX-T1": {
            "connection_id": "SS-CX-T1", "connects_members": ["B14"]}},
        recorded={"SS-CX-T1": {"weld_size": 6}})


def _response(**overrides) -> EngineerResponse:
    data = dict(
        decision_id="M38-DEC-T1", engineer_name="Engineer A",
        professional_role="CHARTERED STRUCTURAL ENGINEER",
        response_date=datetime.date(2026, 11, 7).isoformat(),
        response_text="Provide the weld as detailed.",
        supporting_document="S401 rev F",
        document_revision="F", document_sha256=SHA,
        evidence_location="S401 page 12 detail 35/S102",
        approval_status="SIGNED",
        outcome=RESOLVED_BY_SIGNED_ENGINEERING_INSTRUCTION,
        resolves_decision=True, document_admitted=True)
    data.update(overrides)
    return EngineerResponse(**data)


# ======================================================================================
# Question construction
# ======================================================================================
def test_question_retains_entities_fields_and_evidence():
    questions = _questions()
    assert len(questions) == 1
    question = questions[0]
    assert question.decision_id == "M38-DEC-T1"
    assert question.priority == "CRITICAL"
    assert question.affected_connections == ("SS-CX-T1",)
    assert question.affected_components == ()
    assert question.affected_fields == ("weld_size",)
    assert question.member_references == ("B14",)
    assert question.detail_references == ("35/S102",)
    assert question.evidence
    assert any(
        evidence.evidence_type == "PRINTED_CALLOUT"
        for evidence in question.evidence)
    assert question.conflicts[0]["conflict_id"] == "C-1"
    assert question.established_values[0]["value"] == 6


def test_traceability_retains_both_directions():
    traceability = build_traceability(_questions())
    assert traceability["decision_count"] == 1
    assert traceability["entity_count"] == 1
    assert traceability["by_entity"]["SS-CX-T1"][0]["decision_id"] == (
        "M38-DEC-T1")
    assert traceability["by_decision"]["M38-DEC-T1"]["connections"] == [
        "SS-CX-T1"]


def test_special_issues_mark_verified_and_out_of_scope_cases():
    issues = build_special_issues(_questions())
    assert len(issues) == 16
    by_title = {item["title"]: item for item in issues}
    assert by_title[
        "Correctly attributed 6 mm fillet weld all round on 35/S102"][
        "status"] == "ALREADY_VERIFIED"
    assert by_title[
        "Architectural references outside structural authority"][
        "status"] == "OUTSIDE_STRUCTURAL_AUTHORITY"
    assert by_title[
        "Weld types, sizes and extents"]["status"] == "COVERED"


def test_response_register_and_dashboard():
    questions = _questions()
    register = build_response_register(questions)
    assert len(register) == 1
    assert register[0]["status"] == "AWAITING_RESPONSE"
    assert register[0]["admission_status"] == "NOT_ADMITTED"
    dashboard = build_dashboard(questions, register)
    assert dashboard["decision_count"] == 1
    assert dashboard["rows"][0]["response_status"] == "AWAITING_RESPONSE"


def test_admission_specification_forbids_informal_comment():
    spec = admission_specification()
    assert spec["reverification_required"] is True
    assert spec["fabrication_ready"] is False
    assert any("informal" in rule.lower() for rule in spec["rules"])
    template = response_template()
    assert RESOLVED_BY_APPROVED_DESIGN_REVISION in template["allowed_outcomes"]


# ======================================================================================
# Response validation and admission
# ======================================================================================
def test_valid_signed_response_is_admitted_as_evidence():
    response = _response()
    valid, reason = validate_response(response)
    assert valid, reason
    result = evaluate_admission(response)
    assert result.admitted is True
    assert result.admission_status == ADMITTED
    assert result.evidence_status == "FACT"
    assert result.reverification_required is True
    assert result.fabrication_ready is False


def test_approved_design_revision_is_admitted_as_derived():
    result = evaluate_admission(_response(
        outcome=RESOLVED_BY_APPROVED_DESIGN_REVISION))
    assert result.admitted is True
    assert result.evidence_status == "DERIVED"


def test_informal_comment_is_not_admitted():
    result = evaluate_admission(_response(approval_status="PENDING"))
    assert result.admitted is False
    assert result.admission_status == NOT_ADMITTED_INFORMAL
    assert result.evidence_status is None


def test_unverified_document_is_not_admitted():
    result = evaluate_admission(_response(document_admitted=False))
    assert result.admitted is False
    assert result.admission_status == NOT_ADMITTED_UNVERIFIED


def test_requires_further_clarification_is_not_admitted():
    result = evaluate_admission(_response(
        outcome=REQUIRES_FURTHER_CLARIFICATION))
    assert result.admitted is False
    assert result.reverification_required is True


def test_partial_resolution_is_only_partially_admitted():
    result = evaluate_admission(_response(outcome="PARTIALLY_RESOLVED"))
    assert result.admitted is False
    assert result.admission_status == PARTIALLY_ADMITTED


def test_rejected_and_superseded_do_not_change_evidence():
    rejected = evaluate_admission(_response(outcome=REJECTED))
    assert rejected.admission_status == REJECTED_ADMISSION
    superseded = evaluate_admission(_response(outcome=SUPERSEDED))
    assert superseded.admission_status == SUPERSEDED_ADMISSION


def test_validation_refuses_unknown_role_unsigned_and_bad_sha():
    assert not validate_response(_response(
        professional_role="SITE FOREMAN"))[0]
    assert not validate_response(_response(approval_status="UNSIGNED"))[0]
    assert not validate_response(_response(document_sha256="not-a-sha"))[0]
    assert not validate_response(_response(response_text=""))[0]


def test_readmission_plan_tracks_admitted_and_remaining_decisions():
    decisions = (_decision(), {
        "decision_id": "M38-DEC-T2", "priority": "HIGH",
        "field_family": "quantity", "status": "OPEN_UNRESOLVED",
        "title": "Confirm quantities", "required_decision": "Confirm.",
        "affects": [], "source_references": []})
    plan = readmission_plan(decisions, (_response(),))
    assert plan["decision_count"] == 2
    assert plan["admitted_count"] == 1
    assert plan["remaining_decision_ids"] == ["M38-DEC-T2"]
    assert plan["reverification_required"] is True
    assert plan["fabrication_ready"] is False


def test_confirm_existing_design_is_admitted_as_fact():
    result = evaluate_admission(_response(outcome=CONFIRMED_EXISTING_DESIGN))
    assert result.admitted is True
    assert result.evidence_status == "FACT"
