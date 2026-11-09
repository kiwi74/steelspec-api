"""M1.30 — tests for the S401 Detail 38 engineer review package.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_engineer_review_package.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import detail38_evidence_closure as dec
from app.cad_engine import engineer_review_package as erp
from app.cad_engine import engineer_review_package_verifier as verifier

OUT = Path("/tmp/m1_30")
MODEL_PATH = OUT / "engineer_review_package.json"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.30 package first: "
        ".venv/bin/python /tmp/m1_30/build_m1_30.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model29():
    return json.loads(erp.M1_29_MODEL_PATH.read_text(encoding="utf-8"))


def test_input_and_prior_identity(model):
    assert model["source"]["sha256"] == erp.EXPECTED_SOURCE_SHA256
    assert model["input_m1_29"]["sha256"] == \
        erp.EXPECTED_M1_29["sha256"]
    assert model["input_m1_29"]["fingerprint"] == \
        erp.EXPECTED_M1_29["fingerprint"]
    assert model["input_m1_28"]["fingerprint"] == \
        erp.EXPECTED_M1_28["fingerprint"]
    assert model["input_m1_27"]["fingerprint"] == \
        erp.EXPECTED_M1_27["fingerprint"]
    manifest29 = json.loads(
        erp.M1_29_MANIFEST_PATH.read_text(encoding="utf-8"))
    for item in manifest29["outputs"]:
        path = Path("/tmp/m1_29") / item["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == \
            item["sha256"], item["path"]
    for item in manifest29["created_repository_files"]:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == \
            item["sha256"], item["path"]
    assert manifest29["prior_artifacts_unchanged"] is True


def test_questions_a_to_g(model):
    questions = model["review_questions"]
    assert len(questions) == 15
    assert len({q["question_id"] for q in questions}) == 15
    assert {q["category"] for q in questions} == {
        "A", "B", "C", "D", "E", "F", "G"}
    for question in questions:
        assert set(question["options"]) == set(erp.DECISION_VALUES)
        assert question["decision_target_type"] in erp.TARGET_TYPES
        assert question["source_refs"]
        assert question["review_status"] == "PENDING_REVIEW"
        assert question["confirmed"] is False
    by_id = {q["question_id"]: q for q in questions}
    assert by_id["Q-A1"]["category"] == "A"
    assert by_id["Q-B1"]["category"] == "B"
    assert by_id["Q-C1"]["category"] == "C"
    assert by_id["Q-D1"]["category"] == "D"
    assert by_id["Q-E1"]["category"] == "E"
    assert by_id["Q-F1"]["category"] == "F"
    assert by_id["Q-G1"]["category"] == "G"
    assert by_id["Q-E1"]["authoritative_source_required"] is True
    assert by_id["Q-F1"]["authoritative_source_required"] is True
    assert by_id["Q-C4"]["authoritative_source_required"] is True
    assert by_id["Q-C2"]["not_applicable_allowed"] is True
    assert by_id["Q-A1"]["not_applicable_allowed"] is False


def test_field_register(model, model29):
    register = model["field_review_register"]
    assert len(register) == 15
    assert {item["field_id"] for item in register} == {
        field["field_id"] for field in model29["field_register"]}
    assert {item["mandatory_input"] for item in register} == \
        set(dec.MANDATORY_FIELDS)
    for item in register:
        assert item["effective_status"] == item["m1_29_status"]
        assert all(qid in {q["question_id"]
                           for q in model["review_questions"]}
                   for qid in item["review_question_ids"])


def test_outstanding_request_and_policy(model):
    outstanding = model["outstanding_information_request"]
    assert [c["category"] for c in outstanding["categories"]] == [
        "A", "B", "C", "D", "E", "F", "G"]
    assert outstanding["summary"]["request_count"] >= 10
    policy = model["decision_policy"]
    assert set(policy["decision_values"]) == set(erp.DECISION_VALUES)
    assert policy["formal_engineering_approval_allowed"] is False
    assert policy["fabrication_readiness_allowed"] is False
    assert len(policy["rules"]) >= 10


def test_empty_real_ledger_gate_refused(model):
    review = model["review"]
    ledger = review["m1_30_ledger"]
    assert ledger["schema"] == erp.DECISION_SCHEMA
    assert ledger["status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert ledger["decisions"] == []
    assert review["decision_count"] == 0
    assert review["reviewers"] == []
    assert review["formal_engineering_approval"] is False
    assert review["fabrication_ready"] is False
    gate = model["readiness"]["gate"]
    assert gate["outcome"] == "REFUSED"
    assert set(gate["missing_or_unresolved_inputs"]) == {
        "material_grade",
        "member_lengths_and_connection_geometry",
        "quantity_and_fabrication_marks",
        "view_definition_and_engineering_scale",
        "reviewer_confirmation",
    }
    assert gate["formal_engineering_approval"] is False
    assert gate["fabrication_ready"] is False
    assert gate["fabrication_drawing_allowed"] is False
    assert gate["eligible_for_engineering_review"] is False


def test_synthetic_validation_summary(model):
    summary = model["synthetic_validation_summary"]
    assert summary["project_evidence"] is False
    assert summary["summary"]["scenario_count"] == 10
    assert summary["summary"]["passed"] == 10
    assert summary["summary"]["failed"] == 0
    scenarios = {item["scenario"]: item for item in summary["scenarios"]}
    assert scenarios["S1_EMPTY_LEDGER"]["actual_gate"] == "REFUSED"
    assert scenarios["S2_VALID_FULL_LEDGER"]["actual_gate"] == \
        "ELIGIBLE_FOR_ENGINEERING_REVIEW"
    assert scenarios["S2_VALID_FULL_LEDGER"]["formal_engineering_approval"] \
        is False
    assert scenarios["S2_VALID_FULL_LEDGER"]["fabrication_ready"] is False
    assert scenarios["S3_MISSING_SOURCE_EVIDENCE"]["actual_valid"] is False
    assert scenarios["S4_GRADE_STANDARD_ONLY"]["actual_valid"] is False
    assert scenarios["S5_MEASURED_DIMENSIONS"]["actual_valid"] is False
    assert scenarios["S6_NA_HOLES_WITHOUT_UNBOLTED"]["actual_valid"] is False
    assert scenarios["S7_ORDINARY_REVIEWER_APPROVAL"]["actual_valid"] is False
    assert scenarios["S8_UNSUPPORTED_TARGET"]["actual_valid"] is False
    assert scenarios["S9_UNKNOWN_REMAINS_BLOCKED"]["actual_gate"] == "REFUSED"
    assert scenarios["S10_NOT_APPLICABLE_JUSTIFIED"]["actual_gate"] == \
        "ELIGIBLE_FOR_ENGINEERING_REVIEW"
    for item in summary["scenarios"]:
        assert item["project_evidence"] is False


def test_valid_full_ledger_resolves_without_approval(model):
    ledger = erp._full_synthetic_ledger(model)
    assert erp.validate_decision_ledger(ledger, model) == []
    trial = copy.deepcopy(model)
    erp.apply_decisions(trial, ledger)
    gate = trial["readiness"]["gate"]
    assert gate["outcome"] == "ELIGIBLE_FOR_ENGINEERING_REVIEW"
    assert gate["formal_engineering_approval"] is False
    assert gate["fabrication_ready"] is False
    assert trial["review"]["formal_engineering_approval"] is False
    assert trial["review"]["fabrication_ready"] is False
    assert trial["review"]["decision_count"] == 15
    # Applying synthetic decisions to a copy does not change the real ledger.
    assert model["review"]["m1_30_ledger"]["decisions"] == []


def test_decision_rejections(model):
    full = erp._full_synthetic_ledger(model)

    missing_source = copy.deepcopy(full)
    missing_source["decisions"][0]["source_evidence"] = []
    missing_source["fingerprint"] = erp.ledger_fingerprint(missing_source)
    assert erp.validate_decision_ledger(missing_source, model)

    standard_grade = copy.deepcopy(full)
    for event in standard_grade["decisions"]:
        if event["target_id"] == "Q-E1":
            event["approved_value"] = {"grade": "NZS 3404"}
            event["authoritative_source"] = {
                "document": "NZS 3404", "section": "Steelwork"}
    standard_grade["fingerprint"] = erp.ledger_fingerprint(standard_grade)
    assert erp.validate_decision_ledger(standard_grade, model)

    measured = copy.deepcopy(full)
    for event in measured["decisions"]:
        if event["target_id"] == "Q-F1":
            event["approved_value"] = {
                "dimensions": [{"item": "B15", "value": 6000,
                                "unit": "mm", "source_type": "MEASURED"}]}
    measured["fingerprint"] = erp.ledger_fingerprint(measured)
    assert erp.validate_decision_ledger(measured, model)

    no_unbolted = copy.deepcopy(full)
    no_unbolted["decisions"] = [
        event for event in no_unbolted["decisions"]
        if event["target_id"] not in ("Q-C3", "Q-B1")]
    no_unbolted["fingerprint"] = erp.ledger_fingerprint(no_unbolted)
    assert erp.validate_decision_ledger(no_unbolted, model)

    approval = copy.deepcopy(full)
    approval["decisions"][0]["reviewer_role"] = "REVIEWER"
    approval["decisions"][0]["engineering_approval_granted"] = True
    approval["fingerprint"] = erp.ledger_fingerprint(approval)
    assert erp.validate_decision_ledger(approval, model)

    unsupported = copy.deepcopy(full)
    unsupported["decisions"][0]["target_id"] = "Q-NOT-A-QUESTION"
    unsupported["fingerprint"] = erp.ledger_fingerprint(unsupported)
    assert erp.validate_decision_ledger(unsupported, model)


def test_unknown_keeps_gate_refused(model):
    full = erp._full_synthetic_ledger(model)
    for event in full["decisions"]:
        if event["target_id"] == "Q-E1":
            event["decision"] = "UNKNOWN"
            event["approved_value"] = None
    full["fingerprint"] = erp.ledger_fingerprint(full)
    assert erp.validate_decision_ledger(full, model) == []
    trial = copy.deepcopy(model)
    erp.apply_decisions(trial, full)
    assert trial["readiness"]["gate"]["outcome"] == "REFUSED"
    assert "material_grade" in trial["readiness"]["gate"][
        "missing_or_unresolved_inputs"]
    assert trial["review"]["formal_engineering_approval"] is False
    assert trial["review"]["fabrication_ready"] is False


def test_determinism():
    first = erp.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    second = erp.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    assert first["synthetic_validation_summary"]["summary"] == \
        second["synthetic_validation_summary"]["summary"]


def test_verifier_passes():
    report = verifier.verify(MODEL_PATH, out_dir=OUT)
    failed = [check for check in report["checks"]
              if check["result"] == "FAIL"]
    assert report["result"] == "PASS", failed[:10]


def test_package_deliverables_and_interface():
    for name in verifier.REQUIRED_DELIVERABLES:
        assert (OUT / name).exists(), name
    html = (OUT / "index.html").read_text(encoding="utf-8")
    for marker in (
            "EXPORT", "CONFIRM", "CORRECT", "REJECT", "NOT_APPLICABLE",
            "UNKNOWN", "DEFER", "engineer_review_package",
            "GATE REFUSED", "NOT ENGINEERING APPROVAL"):
        assert marker.lower() in html.lower(), marker
    visual = OUT / "visual_evidence"
    for relative in (
            "annotated/S101_callout_annotated.png",
            "annotated/D38_bolt_endplate_annotated.png",
            "annotated/measurement_plate_edges.png",
            "annotated/S102_callout_correction.png",
            "source/S001_steelwork_notes.png",
            "source/S001_abbrev_full.png",
            "question_evidence_matrix.svg",
            "authority_separation.svg",
            "synthetic_validation_matrix.svg"):
        assert (visual / relative).exists(), relative


def test_no_invented_geometry_or_prohibited_sources(model):
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False
    assert model["input_chain"]["a007_assy_fabs_ga_used"] is False
    for question in model["review_questions"]:
        proposed = question["proposed_interpretation"]
        if isinstance(proposed, dict):
            assert proposed.get("hole_positions") in (None, [], {})
            assert proposed.get("member_length") in (None, "", [])
            assert proposed.get("weld_length_approved") is not True
    assert model["review"]["m1_30_ledger"]["decisions"] == []
    assert model["review"]["decision_count"] == 0
