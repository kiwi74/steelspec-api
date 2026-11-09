"""M40 — synthetic response intake and controlled re-admission tests.

Fixtures are marked synthetic and are never written to the production M39 or M40 registers.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.cad_engine.engineer_response_intake import (
    DecisionMapping,
    FieldMapping,
    ResponseDocument,
    ResponseSubmission,
    SYNTHETIC_FIXTURE_TAG,
    critical_dashboard,
    critical_operational_register,
    intake_specification,
    register_document,
    submit_response,
)
from app.cad_engine.engineering_clarification import (
    build_questions,
)

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures" / "m40_synthetic_responses.json"
M39 = REPO / "artifacts" / "a006-m39-production-package"


def _fixtures() -> dict:
    return json.loads(FIXTURES.read_text(encoding="utf-8"))


def _decisions() -> dict[str, dict]:
    register = json.loads(
        (M39 / "registers" / "m39-decision-review-register.json").read_text())
    return {
        item["decision_id"]: {
            "decision_id": item["decision_id"],
            "affects": [
                {
                    "entity_type": (
                        "CONNECTION" if connection_id.startswith("SS-CX-")
                        else "PART"),
                    "entity_id": connection_id,
                    "field": field,
                }
                for connection_id in (
                    item["affected_connections"] + item["affected_components"])
                for field in item["affected_fields"]
            ],
        }
        for item in register["decisions"]
    }


def _submission(fixture: dict) -> ResponseSubmission:
    payload = fixture["submission"]
    document_payload = payload["document"]
    document = ResponseDocument(
        document_id=document_payload["document_id"],
        file_name=document_payload["file_name"],
        revision=document_payload.get("revision", ""),
        sha256=document_payload.get("sha256", ""),
        document_type=document_payload["document_type"],
        admitted_source_id=document_payload.get("admitted_source_id"),
    )
    mappings = []
    for mapping in payload["mappings"]:
        mappings.append(DecisionMapping(
            decision_id=mapping["decision_id"],
            fields=tuple(
                FieldMapping(
                    entity_type=field["entity_type"],
                    entity_id=field["entity_id"],
                    field=field["field"],
                    claimed_value=field.get("claimed_value"))
                for field in mapping["fields"]),
            outcome=mapping["outcome"],
            resolves_decision=bool(mapping.get("resolves_decision")),
            remaining_fields=tuple(
                FieldMapping(
                    entity_type=field["entity_type"],
                    entity_id=field["entity_id"],
                    field=field["field"])
                for field in mapping.get("remaining_fields") or ()),
            additional_clarification_required=bool(
                mapping.get("additional_clarification_required"))))
    return ResponseSubmission(
        submission_id=payload["submission_id"],
        engineer_name=payload["engineer_name"],
        professional_role=payload["professional_role"],
        response_date=payload["response_date"],
        response_text=payload["response_text"],
        supporting_document=document,
        evidence_location=payload.get("evidence_location", ""),
        approval_status=payload["approval_status"],
        mappings=tuple(mappings),
        intake_timestamp="2026-11-07T00:00:00+00:00",
        provenance="SYNTHETIC TEST FIXTURE — NOT PRODUCTION EVIDENCE",
        synthetic=True)


def _submit(fixture_id: str, **overrides):
    fixtures = _fixtures()
    fixture = next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == fixture_id)
    submission = _submission(fixture)
    if overrides:
        submission = dataclasses.replace(submission, **overrides)
    return submit_response(
        submission,
        decisions=_decisions(),
        known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"],
        recorded_values={"SS-CX-0004": {"weld_size": 6}})


def test_fixtures_are_marked_not_for_production():
    fixtures = _fixtures()
    assert fixtures["synthetic"] is True
    assert fixtures["not_for_production"] is True
    assert len(fixtures["fixtures"]) == 12
    for fixture in fixtures["fixtures"]:
        assert fixture["fixture_id"].startswith("SYN-")
    assert SYNTHETIC_FIXTURE_TAG == "SYNTHETIC_TEST_FIXTURE"


def test_valid_signed_response_admitted_and_plan_created():
    result = _submit("SYN-VALID")
    assert result.accepted is True
    assert result.duplicate is False
    assert result.errors == ()
    assert len(result.mapping_results) == 1
    mapping = result.mapping_results[0]
    assert mapping.admitted is True
    assert mapping.decision_status == "ADMITTED_AWAITING_REVERIFICATION"
    assert mapping.reverification_required is True
    assert mapping.fabrication_ready is False
    assert mapping.engineering_approved is False
    plan = result.reverification_plan
    assert plan is not None
    assert plan.status == "REQUIRED"
    assert "M38-DEC-037" in plan.decisions
    assert all(value is False for value in plan.release_gates.values())


def test_informal_comment_is_not_admitted():
    result = _submit("SYN-INFORMAL")
    assert result.accepted is True
    mapping = result.mapping_results[0]
    assert mapping.admitted is False
    assert mapping.decision_status == "NOT_ADMITTED_INFORMAL_COMMENT"
    assert result.reverification_plan is None


def test_unverified_document_is_rejected_before_admission():
    result = _submit("SYN-UNVERIFIED")
    assert result.accepted is False
    assert any("not verified" in error for error in result.errors)


def test_unknown_role_and_invalid_date_are_rejected():
    fixtures = _fixtures()
    valid = _submission(next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == "SYN-VALID"))
    bad_role = dataclasses.replace(valid, professional_role="SITE FOREMAN")
    result = submit_response(
        bad_role, decisions=_decisions(), known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"])
    assert result.accepted is False
    assert any("professional role" in error for error in result.errors)

    bad_date = dataclasses.replace(valid, response_date="07/11/2026")
    result = submit_response(
        bad_date, decisions=_decisions(), known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"])
    assert result.accepted is False
    assert any("ISO date" in error for error in result.errors)


def test_missing_revision_sha_or_evidence_location_is_rejected():
    fixtures = _fixtures()
    valid = _submission(next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == "SYN-VALID"))
    for document, location in (
            (dataclasses.replace(valid.supporting_document, revision=""), valid.evidence_location),
            (dataclasses.replace(valid.supporting_document, sha256="bad"), valid.evidence_location),
            (valid.supporting_document, "")):
        submission = dataclasses.replace(
            valid, supporting_document=document, evidence_location=location)
        result = submit_response(
            submission, decisions=_decisions(),
            known_sources=fixtures["known_sources"],
            known_documents=fixtures["known_documents"])
        assert result.accepted is False


def test_unknown_decision_wrong_entity_and_wrong_field_are_rejected():
    for fixture_id in ("SYN-UNKNOWN-DECISION", "SYN-WRONG-ENTITY", "SYN-WRONG-FIELD"):
        result = _submit(fixture_id)
        assert result.accepted is False, fixture_id


def test_partial_resolution_retains_remaining_fields():
    result = _submit("SYN-PARTIAL")
    assert result.accepted is True
    mapping = result.mapping_results[0]
    assert mapping.admission_status == "PARTIALLY_ADMITTED"
    assert mapping.decision_status == (
        "PARTIALLY_ADMITTED_AWAITING_REVERIFICATION")
    assert any(
        field.field == "weld_extent" for field in mapping.remaining_fields)
    assert result.reverification_plan is not None


def test_one_document_can_address_multiple_decisions():
    result = _submit("SYN-MULTI")
    assert result.accepted is True
    assert len(result.mapping_results) == 2
    assert {item.decision_id for item in result.mapping_results} == {
        "M38-DEC-037", "M38-DEC-060"}
    assert result.reverification_plan is not None
    assert len(result.reverification_plan.decisions) == 2


def test_conflicting_response_preserves_existing_evidence():
    result = _submit("SYN-CONFLICT")
    assert result.accepted is True
    mapping = result.mapping_results[0]
    assert mapping.admitted is True
    assert mapping.decision_status == (
        "ADMITTED_CONFLICT_REQUIRES_RECONCILIATION")
    assert mapping.conflicts
    conflict = mapping.conflicts[0]
    assert conflict["claimed_value"] == 8
    assert conflict["existing_value"] == 6
    assert conflict["replacement_value_proposed"] is False
    assert result.reverification_plan is not None


def test_rejected_and_superseded_responses_do_not_admit():
    rejected = _submit("SYN-REJECTED").mapping_results[0]
    assert rejected.admitted is False
    assert rejected.decision_status == "REJECTED"
    superseded = _submit("SYN-SUPERSEDED").mapping_results[0]
    assert superseded.admitted is False
    assert superseded.decision_status == "SUPERSEDED"


def test_further_clarification_does_not_admit():
    result = _submit("SYN-FURTHER")
    mapping = result.mapping_results[0]
    assert mapping.admitted is False
    assert mapping.decision_status == "NOT_ADMITTED_INFORMAL_COMMENT"
    assert result.reverification_plan is None


def test_duplicate_submission_is_detected_and_history_preserved():
    fixtures = _fixtures()
    first = _submission(next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == "SYN-VALID"))
    second = dataclasses.replace(first, submission_id="SYN-SUB-DUP")
    result = submit_response(
        second, decisions=_decisions(),
        known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"],
        existing_submissions=(first,))
    assert result.duplicate is True
    assert result.accepted is False
    assert result.mapping_results == ()
    assert first.as_dict()["fingerprint"] == second.fingerprint


def test_repeated_admission_requires_a_superseding_revision():
    fixtures = _fixtures()
    submission = _submission(next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == "SYN-VALID"))
    result = submit_response(
        submission, decisions=_decisions(),
        known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"],
        existing_admitted_decisions=("M38-DEC-037",))
    mapping = result.mapping_results[0]
    assert mapping.admitted is False
    assert mapping.decision_status == "ALREADY_ADMITTED"


def test_register_document_requires_registered_identity():
    fixtures = _fixtures()
    document = ResponseDocument(
        document_id="SYN-INS-1", file_name="ENG-INSTRUCTION-001.pdf",
        revision="A",
        sha256="cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        document_type="SIGNED_ENGINEERING_INSTRUCTION",
        admitted_source_id=None)
    verified = register_document(
        document, known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"])
    assert verified.verified is True
    unverified = register_document(
        dataclasses.replace(document, sha256="e" * 64),
        known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"])
    assert unverified.verified is False


def test_critical_operational_register_and_dashboard_with_no_responses():
    questions = build_questions(
        decisions=json.loads(
            (M39 / "registers" / "m39-decision-review-register.json").read_text()
        )["decisions"],
        query_rows=[],
        coverage_register={"entities": []},
        feature_register={"details": []},
        source_register={"sources": []},
        cross_checks=(),
        connection_rows={},
        recorded={})
    operational = critical_operational_register(questions, ())
    assert operational["counts"]["critical_decisions"] == 28
    assert operational["counts"]["responses_received"] == 0
    assert operational["counts"]["decisions_still_blocking"] == 28
    dashboard = critical_dashboard(operational)
    assert dashboard["counts"] == operational["counts"]
    assert len(dashboard["rows"]) == 28


def test_intake_specification_keeps_gates_false():
    spec = intake_specification()
    assert spec["fabrication_ready"] is False
    assert spec["engineering_approved"] is False
    assert all(value is False for value in spec["release_gates"].values())
    assert "Synthetic fixtures are tagged" in " ".join(spec["rules"])
