"""M40 — real critical-decision intake and dashboard tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine.engineer_response_intake import (
    DecisionMapping,
    FieldMapping,
    ResponseDocument,
    ResponseSubmission,
    critical_operational_register,
    intake_specification,
    submit_response,
)
from app.cad_engine.engineering_clarification import build_questions

REPO = Path(__file__).resolve().parents[1]
M39 = REPO / "artifacts" / "a006-m39-production-package"
M40 = REPO / "artifacts" / "a006-m40-production-package"
FIXTURES = REPO / "tests" / "fixtures" / "m40_synthetic_responses.json"
M39_MANIFEST_SHA = (
    "3a80fae7453bbd4042941e28331a482d158366dda737d09d299d2e29a303d4dc")


def _require() -> None:
    if not M40.is_dir():
        pytest.skip("the M40 package has not been built")


def _read(relative: str):
    return json.loads((M40 / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registers():
    _require()
    return {
        "critical": _read("registers/m40-critical-decision-register.json"),
        "dashboard": _read(
            "registers/m40-outstanding-critical-dashboard.json"),
        "intake": _read("registers/m40-response-intake-register.json"),
        "documents": _read(
            "registers/m40-response-document-register.json"),
        "plans": _read("registers/m40-reverification-plan-register.json"),
        "audit": _read("registers/m40-audit-provenance-register.json"),
        "spec": _read("registers/m40-controlled-intake-specification.json"),
        "fixtures": _read("registers/m40-synthetic-fixture-register.json"),
        "review": _read("registers/m40-review-register.json"),
    }


def _m39_critical_ids() -> set[str]:
    register = json.loads(
        (M39 / "registers" / "m39-decision-review-register.json").read_text())
    return {
        item["decision_id"] for item in register["decisions"]
        if item["priority"] == "CRITICAL"}


def _real_decisions() -> tuple[list, dict[str, dict]]:
    register = json.loads(
        (M39 / "registers" / "m39-decision-review-register.json").read_text())
    questions = build_questions(
        decisions=register["decisions"], query_rows=[],
        coverage_register={"entities": []},
        feature_register={"details": []},
        source_register={"sources": []}, cross_checks=(),
        connection_rows={}, recorded={})
    m38 = json.loads(
        (REPO / "artifacts" / "a006-m38-production-package" / "registers" /
         "m38-engineering-decision-register.json").read_text())
    decisions = {
        item["decision_id"]: item for item in m38["decisions"]}
    return questions, decisions


def test_m39_manifest_matches_recorded_identity():
    import hashlib

    actual = hashlib.sha256(
        (M39 / "package-manifest.json").read_bytes()).hexdigest()
    assert actual == M39_MANIFEST_SHA


def test_all_28_critical_decisions_represented_exactly_once(registers):
    register = registers["critical"]
    counts = register["counts"]
    assert counts["critical_decisions"] == 28
    ids = [item["decision_id"] for item in register["critical_decisions"]]
    assert len(ids) == 28
    assert len(set(ids)) == 28
    assert set(ids) == _m39_critical_ids()
    for row in register["critical_decisions"]:
        assert row["response_received"] is False
        assert row["admission_status"] == "NOT_ADMITTED"
        assert row["decision_status"] == "AWAITING_RESPONSE"
        assert row["reverification_status"] == "NOT_TRIGGERED"
        assert row["blocks_fabrication"] is True


def test_all_71_m39_decisions_remain_intact(registers):
    register = json.loads(
        (M39 / "registers" / "m39-decision-review-register.json").read_text())
    assert register["decision_count"] == 71
    assert len(register["decisions"]) == 71
    assert M40.joinpath("registers/m39-decision-review-register.json").is_file()


def test_no_actual_response_or_reverification_plan_exists(registers):
    assert registers["intake"]["received_count"] == 0
    assert registers["intake"]["records"] == []
    assert registers["documents"]["count"] == 0
    assert registers["plans"]["count"] == 0
    counts = registers["dashboard"]["counts"]
    assert counts["responses_received"] == 0
    assert counts["responses_admitted"] == 0
    assert counts["decisions_awaiting_reverification"] == 0
    assert counts["decisions_fully_reverified"] == 0
    assert counts["decisions_still_blocking"] == 28
    assert len(registers["dashboard"]["rows"]) == 28


def test_audit_register_is_append_only_and_complete(registers):
    audit = registers["audit"]
    assert audit["append_only"] is True
    assert audit["event_count"] == 29
    assert audit["events"][0]["event_type"] == "M40_INTAKE_INITIALISED"
    waiting = [
        event for event in audit["events"]
        if event["event_type"] == "AWAITING_RESPONSE"]
    assert len(waiting) == 28
    assert {event["decision_id"] for event in waiting} == _m39_critical_ids()


def test_synthetic_fixtures_are_not_in_production(registers):
    fixture_register = registers["fixtures"]
    assert fixture_register["synthetic"] is True
    assert fixture_register["not_for_production"] is True
    assert fixture_register["loaded_into_production"] is False
    assert fixture_register["fixture_count"] == 12
    assert fixture_register["fixture_file"] == (
        "tests/fixtures/m40_synthetic_responses.json")
    assert (REPO / fixture_register["fixture_file"]).is_file()


def test_intake_specification_preserves_m39_and_gates(registers):
    spec = registers["spec"]
    assert spec["fabrication_ready"] is False
    assert spec["engineering_approved"] is False
    assert all(value is False for value in spec["release_gates"].values())
    assert "engineering_clarification.validate_response" in spec[
        "reused_m39_interfaces"]
    assert "engineering_clarification.evaluate_admission" in spec[
        "reused_m39_interfaces"]
    assert any("Similar terminology" in rule for rule in spec["rules"])


def test_real_critical_decisions_accept_a_synthetic_valid_response():
    questions, decisions = _real_decisions()
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    fixture = next(
        item for item in fixtures["fixtures"]
        if item["fixture_id"] == "SYN-VALID")
    payload = fixture["submission"]
    document = ResponseDocument(
        document_id=payload["document"]["document_id"],
        file_name=payload["document"]["file_name"],
        revision=payload["document"]["revision"],
        sha256=payload["document"]["sha256"],
        document_type=payload["document"]["document_type"],
        admitted_source_id=None)
    mapping = payload["mappings"][0]
    submission = ResponseSubmission(
        submission_id="SYN-REAL-DECISION-TEST",
        engineer_name=payload["engineer_name"],
        professional_role=payload["professional_role"],
        response_date=payload["response_date"],
        response_text=payload["response_text"],
        supporting_document=document,
        evidence_location=payload["evidence_location"],
        approval_status=payload["approval_status"],
        mappings=(DecisionMapping(
            decision_id=mapping["decision_id"],
            fields=tuple(
                FieldMapping(
                    entity_type=field["entity_type"],
                    entity_id=field["entity_id"],
                    field=field["field"],
                    claimed_value=field.get("claimed_value"))
                for field in mapping["fields"]),
            outcome=mapping["outcome"],
            resolves_decision=True),),
        intake_timestamp="2026-11-07T00:00:00+00:00",
        provenance="SYNTHETIC TEST FIXTURE — NOT PRODUCTION EVIDENCE",
        synthetic=True)
    result = submit_response(
        submission, decisions=decisions,
        known_sources=fixtures["known_sources"],
        known_documents=fixtures["known_documents"],
        recorded_values={},
        m37_features={"details": []}, m38_queries=(), m38_conflicts=())
    assert result.synthetic is True
    assert result.accepted is True
    assert result.mapping_results[0].decision_id == "M38-DEC-037"
    assert result.mapping_results[0].admitted is True
    assert result.reverification_plan is not None
    # The pure intake function did not write to the production register.
    assert registers_intake_count() == 0
    operational = critical_operational_register(questions, ())
    assert operational["counts"]["responses_received"] == 0


def registers_intake_count() -> int:
    return json.loads(
        (M40 / "registers" / "m40-response-intake-register.json").read_text()
    )["received_count"]


def test_no_fabrication_drawings_were_generated(registers):
    review = registers["review"]
    assert review["sheet_count"] == 0
    assert review["critical_decision_count"] == 28
    assert "no drawings" in review["statement"].lower()
