"""M1.29 — tests for the S401 Detail 38 evidence closure.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_detail38_evidence_closure.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import detail38_evidence_closure as dec
from app.cad_engine import detail38_evidence_closure_verifier as verifier

OUT = Path("/tmp/m1_29")
MODEL_PATH = OUT / "evidence_closure_model.json"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.29 package first: "
        ".venv/bin/python /tmp/m1_29/build_m1_29.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model27():
    return json.loads(dec.M1_27_MODEL_PATH.read_text(encoding="utf-8"))


def test_source_and_input_identity(model):
    assert model["source"]["sha256"] == dec.EXPECTED_SOURCE_SHA256
    assert model["source"]["identity_verified"] is True
    assert model["source"]["page_count"] == dec.EXPECTED_PAGE_COUNT
    assert abs(model["source"]["page_11_12_size_mm"][0] - 841.0) < 0.1
    assert model["input_m1_28"]["sha256"] == dec.EXPECTED_M1_28["sha256"]
    assert model["input_m1_28"]["fingerprint"] == \
        dec.EXPECTED_M1_28["fingerprint"]
    assert model["input_m1_28"]["pdf_sha256"] == \
        dec.EXPECTED_M1_28["pdf_sha256"]
    assert model["input_m1_27"]["sha256"] == dec.EXPECTED_M1_27["sha256"]
    assert model["input_chain"]["a007_assy_fabs_ga_used"] is False


def test_prior_artifacts_unchanged(model):
    manifest = json.loads(
        dec.M1_28_MANIFEST_PATH.read_text(encoding="utf-8"))
    for item in manifest["outputs"]:
        path = Path("/tmp/m1_28") / item["path"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == \
            item["sha256"], item["path"]
    for item in manifest["created_repository_files"]:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == \
            item["sha256"], item["path"]
    assert manifest["prior_artifacts_unchanged"] is True
    assert model["safety"]["prior_artifacts_modified"] is False


def test_field_register_complete(model):
    fields = model["field_register"]
    assert len(fields) == 15
    assert len({field["field_id"] for field in fields}) == 15
    assert {field["mandatory_input"] for field in fields} == \
        set(dec.MANDATORY_FIELDS)
    for field in fields:
        assert field["status"] in dec.FIELD_STATUSES
        assert field["source_refs"]
        assert field["review_status"] == "PENDING_REVIEW"
        assert field["confirmed"] is False


def test_field_statuses(model):
    by_id = {field["field_id"]: field for field in model["field_register"]}
    assert by_id["FIELD-01"]["status"] == "SUPPORTED"
    assert by_id["FIELD-02"]["status"] == "SUPPORTED"
    assert by_id["FIELD-09"]["status"] == "MISSING"
    assert by_id["FIELD-10"]["status"] == "MISSING"
    assert by_id["FIELD-11"]["status"] == "UNRESOLVED"
    assert by_id["FIELD-13"]["status"] == "MISSING"
    assert by_id["FIELD-14"]["status"] == "UNRESOLVED"
    assert by_id["FIELD-15"]["status"] == "MISSING"
    assert by_id["FIELD-05"]["status"] == \
        "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED"
    assert by_id["FIELD-06"]["status"] == \
        "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED"
    for field_id in ("FIELD-03", "FIELD-04", "FIELD-07", "FIELD-08",
                     "FIELD-12"):
        assert by_id[field_id]["status"] == \
            "EVIDENCE_AVAILABLE_REVIEW_REQUIRED"


def test_occurrence_candidate_and_callout_correction(model, model27):
    field = next(f for f in model["field_register"]
                 if f["field_id"] == "FIELD-12")
    proposed = field["proposed_value"]
    occurrence_ids = {
        item["member_occurrence_id"]
        for item in model27["member_occurrences"]}
    assert proposed["primary_occurrence_id"] == "S101-B15-01"
    assert set(proposed["candidate_occurrence_ids"]) <= occurrence_ids
    assert proposed["callout_id"] == "S101-DET-02"
    assert proposed["callout_read"] == "38/S401"
    assert proposed["leader_visible"] is True
    assert proposed["confirmed"] is False
    excluded = proposed["excluded_callout"]
    assert excluded["callout_id"] == "S102-DET-11"
    assert excluded["m1_24_read"] == "38/S401"
    assert excluded["m1_26_reread"] == "30/S401"
    assert excluded["corrected_detail"] == "S401-D30"
    assert excluded["excluded_from_d38"] is True


def test_bolt_allocation_and_weld(model):
    by_id = {field["field_id"]: field for field in model["field_register"]}
    bolt = by_id["FIELD-07"]["proposed_value"]
    assert "250x10" in bolt["allocation"]
    assert bolt["end_plate_allocation"] is False
    assert bolt["confirmed"] is False
    weld = by_id["FIELD-08"]["proposed_value"]
    assert weld["weld_type"] == "FILLET WELD ALL ROUND"
    assert weld["location"] == "END PLATE perimeter"
    assert weld["extent"] == "ALL ROUND"
    assert weld["weld_length_approved"] is False
    assert weld["derived_weld_length_units"] == 980


def test_measurement_rejected(model):
    study = model["measurement_study"]
    assert study["measurement_authorized"] is False
    assert study["promoted_geometry"] == []
    assert len(study["scale_fits"]) == 2
    assert study["best_width_fit"]["scale"] == "1:10"
    assert abs(study["best_width_fit"]["width_error_pct"]) < 1.0
    assert any(abs(item["height_error_pct"]) > 20
               for item in study["scale_fits"])
    assert "DO NOT SCALE" in study["conclusion"]
    assert "A1" in study["page_size_conflict"]
    assert len(study["detected_edges_px"]["vertical_runs"]) == 2
    assert len(study["detected_edges_px"]["horizontal_runs"]) == 2


def test_findings(model):
    findings = {finding["finding_id"]: finding
                for finding in model["candidate_findings"]}
    assert len(findings) == 9
    assert findings["CF-01"]["status"] == "CANDIDATE_REVIEW_REQUIRED"
    assert findings["CF-02"]["status"] == "CANDIDATE_REVIEW_REQUIRED"
    assert findings["CF-03"]["status"] == "CANDIDATE_REVIEW_REQUIRED"
    assert findings["CF-04"]["status"] == \
        "CORRECTION_SUPPORTED_REVIEW_REQUIRED"
    assert findings["CF-05"]["status"] == \
        "GENERAL_NOTE_REFERENCE_REVIEW_REQUIRED"
    assert findings["CF-06"]["status"] == "REJECTED_NOT_AUTHORIZED"
    assert findings["CF-08"]["status"] == "MISSING"
    assert findings["CF-09"]["status"] == "UNRESOLVED"
    assert all(not finding["confirmed"] for finding in findings.values())


def test_gate_still_refused(model):
    gate = model["readiness"]["gate"]
    assert gate["outcome"] == "REFUSED"
    assert set(gate["missing_or_unresolved_inputs"]) == {
        "material_grade",
        "member_lengths_and_connection_geometry",
        "quantity_and_fabrication_marks",
        "view_definition_and_engineering_scale",
        "reviewer_confirmation",
    }
    assert set(gate["supported_inputs"]) == {
        "member_identity", "component_identity"}
    assert "component_outline_geometry" in gate["review_required_inputs"]
    assert "bolt_component_association" in gate["review_required_inputs"]
    assert "weld_locations_and_extents" in gate["review_required_inputs"]
    assert "occurrence_binding" in gate["review_required_inputs"]
    assert gate["engineering_approval"] is False
    assert gate["fabrication_ready"] is False
    assert gate["fabrication_drawing_allowed"] is False
    assert gate["eligible_for_engineering_review"] is False
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False


def test_before_after(model):
    before = model["before_after_m1_28"]
    assert before["m1_28_gate"] == "REFUSED"
    assert before["m1_29_gate"] == "REFUSED"
    assert len(before["rows"]) == len(dec.MANDATORY_FIELDS)
    assert all(not (row["m1_28_status"] == "MISSING"
                    and row["m1_29_status"] == "SUPPORTED")
               for row in before["rows"])
    moved = {row["mandatory_input"] for row in
             before["moved_to_candidate_review_required"]}
    assert {"component_outline_geometry", "bolt_component_association",
            "weld_locations_and_extents", "occurrence_binding"} <= moved
    missing = {row["mandatory_input"] for row in
               before["still_missing_or_unresolved"]}
    assert {"material_grade",
            "member_lengths_and_connection_geometry",
            "quantity_and_fabrication_marks",
            "view_definition_and_engineering_scale",
            "reviewer_confirmation"} <= missing


def test_review_empty(model):
    review = model["review"]
    ledger = review["m1_29_ledger"]
    assert ledger["schema"] == dec.DECISION_SCHEMA
    assert ledger["status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert ledger["decisions"] == []
    assert review["decision_count"] == 0
    assert review["confirmed_evidence_count"] == 0
    assert review["reviewers"] == []
    assert all(target["review_status"] == "PENDING_REVIEW"
               and target["confirmed"] is False
               for target in review["target_index"])
    assert review["engineering_approval"] is False
    assert review["fabrication_ready"] is False


def test_determinism():
    first = dec.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    second = dec.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    assert first["measurement_study"]["measured_px"] == \
        second["measurement_study"]["measured_px"]
    assert first["measurement_study"]["detected_edges_px"] == \
        second["measurement_study"]["detected_edges_px"]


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
            "EXPORT", "ACCEPT", "CORRECT", "REJECT", "DEFER",
            "detail38_evidence_closure", "GATE REFUSED",
            "NOT ENGINEERING APPROVAL"):
        assert marker.lower() in html.lower(), marker
    visual = OUT / "visual_evidence"
    for relative in (
            "source/S401-D38.png", "source/S401_page-12.png",
            "source/S001_steelwork_notes.png",
            "source/S001_abbrev_full.png",
            "annotated/S101_callout_annotated.png",
            "annotated/D38_bolt_endplate_annotated.png",
            "annotated/S102_callout_correction.png",
            "annotated/measurement_plate_edges.png",
            "readiness_before_after.svg", "evidence_graph.svg"):
        assert (visual / relative).exists(), relative


def _synthetic_ledger(model):
    event = {
        "decision_id": "DEC-TEST-001",
        "review_event_id": "REV-TEST-001",
        "target_type": "EVIDENCE_FIELD",
        "target_id": "FIELD-12",
        "decision": "CONFIRM",
        "reviewer": "test-reviewer",
        "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
        "reason": "synthetic evidence review only",
        "previous_value": {"status": "EVIDENCE_AVAILABLE_REVIEW_REQUIRED"},
        "approved_value": {
            "status": "SUPPORTED",
            "primary_occurrence_id": "S101-B15-01"},
        "source_evidence": [{
            "kind": "ANNOTATED_CROP",
            "ref": "visual_evidence/annotated/S101_callout_annotated.png"}],
        "engineering_approval_required": False,
        "engineering_approval_granted": False,
    }
    ledger = {
        "schema": dec.DECISION_SCHEMA,
        "version": dec.DECISION_VERSION,
        "ledger_id": "M1.29-TEST",
        "status": "HUMAN_DECISIONS_RECORDED",
        "decisions": [event],
    }
    ledger["fingerprint"] = dec.ledger_fingerprint(ledger)
    return ledger


def test_decision_application_keeps_gate_refused(model):
    ledger = _synthetic_ledger(model)
    assert dec.validate_decision_ledger(ledger, model) == []
    updated = copy.deepcopy(model)
    dec.apply_decisions(updated, ledger)
    field = next(f for f in updated["field_register"]
                 if f["field_id"] == "FIELD-12")
    assert field["review_status"] == "CONFIRMED"
    assert field["confirmed"] is True
    assert field["reviewed_status"] == "SUPPORTED"
    assert updated["readiness"]["gate"]["by_mandatory_input"][
        "occurrence_binding"] == "SUPPORTED"
    assert updated["readiness"]["gate"]["outcome"] == "REFUSED"
    assert updated["engineering_approval"] is False
    assert updated["fabrication_ready"] is False


def test_ledger_rejects_engineering_approval_and_measurement(model):
    ledger = _synthetic_ledger(model)
    ledger["decisions"][0]["engineering_approval"] = True
    ledger["fingerprint"] = dec.ledger_fingerprint(ledger)
    problems = dec.validate_decision_ledger(ledger, model)
    assert any("engineering approval" in problem for problem in problems)

    ledger = _synthetic_ledger(model)
    ledger["decisions"][0]["target_type"] = "MEASUREMENT_METHOD"
    ledger["decisions"][0]["target_id"] = "MS-01"
    ledger["decisions"][0]["approved_value"] = {
        "measurement_authorized": True, "promoted_geometry": []}
    ledger["fingerprint"] = dec.ledger_fingerprint(ledger)
    problems = dec.validate_decision_ledger(ledger, model)
    assert any("measurement may not be authorized" in problem
               for problem in problems)


def test_evidence_validator_rejects_forged_promotions(model):
    forged = copy.deepcopy(model)
    forged["field_register"][4]["status"] = "SUPPORTED"
    forged["field_register"][4]["source_refs"] = []
    forged["field_register"][4]["proposed_value"] = {
        "hole_positions": [[10, 20], [30, 40]],
        "gauge": "70",
    }
    forged["field_register"][4]["classification"] = "MEASURED"
    problems = dec.validate_evidence_model(forged)
    assert any("no source references" in problem for problem in problems)
    assert any("hole positions were promoted" in problem
               for problem in problems)

    forged2 = copy.deepcopy(model)
    forged2["measurement_study"]["measurement_authorized"] = True
    forged2["measurement_study"]["promoted_geometry"] = ["hole-1"]
    problems = dec.validate_evidence_model(forged2)
    assert any("measurement study is authorized" in problem
               for problem in problems)
    assert any("promoted geometry" in problem for problem in problems)
