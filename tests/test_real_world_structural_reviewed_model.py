"""M1.25 — reviewed structural model tests.

Synthetic review-ledger tests plus live package checks.  They never create a
human decision; the synthetic decisions are test fixtures with explicit
reviewer/evidence fields, and the live package starts empty.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_reviewed_model as review
from app.cad_engine import structural_reviewed_model_verifier as verifier

LIVE = Path("/tmp/m1_25")
LIVE_MODEL = LIVE / "reviewed_structural_model.json"
LIVE_LEDGER = LIVE / "review_decisions.json"
LIVE_READY = LIVE_MODEL.exists() and LIVE_LEDGER.exists()

MACHINE_FP = "0" * 64


def _geometry(p0=(0.4, 0.5), p1=(0.6, 0.5)):
    return {
        "p0_normalized": list(p0),
        "p1_normalized": list(p1),
        "orientation_deg": 0.0,
        "length_px": 100.0,
        "length_normalized": 0.01,
        "score": 0.8,
        "physical_interpretation": "NONE",
        "not_physical_member_end": True,
    }


def _machine_model():
    occurrence = {
        "member_occurrence_id": "S101-B7-01",
        "mark": "B7",
        "mark_status": "EXACT_M1_23_MARK",
        "section": {"value": "200PFC", "family": "PFC",
                    "nominal_depth_mm": 200, "status": "OBSERVED"},
        "sheet": "S101",
        "revision": "F",
        "page": 4,
        "label": {
            "observed_text": "B7",
            "bbox_normalized_top_origin": {
                "x": 0.45, "y": 0.45, "w": 0.01, "h": 0.01},
            "rotation_deg": 0,
            "ocr_observation_id": "p04-test-0001",
            "ocr_source_file": "test.ocr.json",
            "ocr_source_sha256": "0" * 64,
        },
        "geometry": {
            "status": "CANDIDATE",
            "selected": _geometry(),
            "alternatives": [],
            "minimum_score": 0.4,
            "note": "test",
        },
        "grid_reference": {
            "vertical": {"span": ["H", "J"], "nearest": "H",
                         "complete": True, "basis": "TEST"},
            "horizontal": {"span": None, "nearest": "1",
                           "complete": False, "basis": "TEST"},
            "complete": False,
            "basis": "PARTIAL_GRID_REFERENCE",
        },
        "detail_references": [],
        "connected_or_intersecting_candidate_members": [],
        "confidence": "MODERATE",
        "unresolved": ["complete_grid_reference"],
        "review_flags": ["GEOMETRY_CANDIDATE_ONLY"],
        "source_image": {"file": "page-04.png", "sha256": "0" * 64,
                         "width_px": 1000, "height_px": 1000},
        "provenance": {"label_observation_id": "p04-test-0001"},
        "physical_dimensions": False,
        "engineering_approval": False,
    }
    callout = {
        "detail_callout_id": "S101-DET-01",
        "page": 4,
        "sheet": "S101",
        "number": 20,
        "sheet_reference": "S401",
        "reference": "20/S401",
        "text": "20 S401",
        "bbox_normalized_top_origin": {
            "x": 0.5, "y": 0.5, "w": 0.02, "h": 0.01},
        "association_basis": "OCR_PROXIMITY_PAIRING",
        "status": "REFERENCE_READ_ONLY",
        "provenance": {"observation_id": "p04-test-0002"},
    }
    interface = {
        "interface_id": "INT-P04-GI-001",
        "page": 4,
        "sheet": "S101",
        "location_normalized": [0.5, 0.5],
        "member_occurrence_ids": ["S101-B7-01"],
        "member_marks": ["B7"],
        "detail_references": [
            {"reference": "20/S401", "association_basis": "PROXIMITY_ONLY"}],
        "explicit_connection_text": [],
        "visible_connection_symbols": [],
        "connection_established": False,
        "status": "CANDIDATE_GEOMETRIC_INTERSECTION_ONLY",
        "basis": "line crossing only",
        "missing_information": ["explicit connection detail"],
        "confidence": "LOW",
        "review_flags": ["GEOMETRIC_INTERSECTION_ONLY"],
    }
    reconciliation = {
        "mark": "B7",
        "section_from_m1_23": {"value": "200PFC"},
        "occurrence_count": 1,
        "sheet_count": 1,
        "sheets": ["S101"],
        "occurrences": [{
            "member_occurrence_id": "S101-B7-01",
            "sheet": "S101",
            "page": 4,
            "vertical_span": ["H", "J"],
            "nearest_vertical": "H",
            "geometry_status": "CANDIDATE",
            "confidence": "MODERATE",
        }],
        "status": "SINGLE_OCCURRENCE",
        "identity_established": False,
        "inference": "CANDIDATE_ONLY",
        "note": "test",
        "unresolved": [],
    }
    model = {
        "schema": "steelspec-structural-spatial-model-1",
        "version": "1.0.0",
        "source": {"file": "synthetic.pdf",
                   "sha256": verifier.EXPECTED_SOURCE_SHA256},
        "m1_23_schedule": {"fingerprint": verifier.EXPECTED_M1_23_SCHEDULE_FINGERPRINT},
        "coordinate_system": {"kind": "NORMALIZED_PAGE_TOP_ORIGIN"},
        "pages": [{"page": 4, "sheet": "S101", "revision": "F"}],
        "member_occurrences": [occurrence],
        "grid_lines": [],
        "grid_intersections": [{
            "grid_intersection_id": "S101-GI-001",
            "page": 4,
            "sheet": "S101",
            "point_normalized": [0.5, 0.5],
            "vertical_label": "H",
            "horizontal_label": "1",
        }],
        "detail_callouts": [callout],
        "level_references": [],
        "connection_text_observations": [],
        "unresolved_plan_marks": [{
            "page": 4, "sheet": "S101", "observed_text": "C7",
            "position_normalized": [0.4, 0.3],
            "status": "C_SERIES_MARK_NOT_IN_M1_23"}],
        "member_intersections": [],
        "connection_interfaces": [interface],
        "multi_sheet_reconciliation": [reconciliation],
        "priority_members": [],
        "priority_member_coverage": {
            "B7": {"status": "OBSERVED_IN_PLAN", "occurrence_count": 1},
            "C2": {"status": "NO_PLAN_OCCURRENCE_READ",
                   "occurrence_count": 0},
        },
        "accounting": {"member_occurrence_count": 1},
        "unresolved_register": [],
        "limitations": [],
        "engineering_approval": False,
        "fabrication_ready": False,
        "fingerprint": MACHINE_FP,
    }
    return model


def _event(decision, target_type="MEMBER_GEOMETRY",
           target_id="S101-B7-01", approved=None, evidence=None,
           previous=None, decision_id="D1", reason="Reviewed drawing."):
    return {
        "decision_id": decision_id,
        "review_event_id": f"EV-{decision_id}",
        "target_type": target_type,
        "target_id": target_id,
        "decision": decision,
        "reviewer": "test-reviewer",
        "reviewed_at_utc": "2026-10-31T12:00:00+00:00",
        "reason": reason,
        "source_evidence": evidence or [
            {"evidence_kind": "VISUAL_REVIEW",
             "description": "reviewer inspected the plan crop"}],
        "previous_value": previous,
        "approved_value": approved,
    }


def _ledger(events):
    ledger = review.empty_review_ledger()
    ledger["decisions"] = events
    ledger["status"] = "HUMAN_DECISIONS_RECORDED"
    ledger["reviewer"] = "test-reviewer"
    ledger["created_at_utc"] = "2026-10-31T12:00:00+00:00"
    body = {key: value for key, value in ledger.items()
            if key != "fingerprint"}
    ledger["fingerprint"] = review._sha_payload(body)
    return ledger


def test_empty_ledger_leaves_everything_pending():
    machine = _machine_model()
    reviewed = review.apply_review_ledger(
        machine, review.empty_review_ledger())
    assert reviewed["review_status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert all(item["review_status"] == "PENDING_REVIEW"
               for item in reviewed["member_geometry_reviews"])
    assert all(item["review_status"] == "PENDING_REVIEW"
               for item in reviewed["connection_interface_reviews"])
    assert reviewed["accounting"]["confirmed_relationships"] == 0
    assert reviewed["accounting"]["connections_confirmed"] == 0
    assert reviewed["accounting"]["automatic_promotions"] == 0


def test_empty_ledger_application_is_deterministic():
    machine = _machine_model()
    first = review.apply_review_ledger(machine, review.empty_review_ledger())
    second = review.apply_review_ledger(machine, review.empty_review_ledger())
    assert first["fingerprint"] == second["fingerprint"]
    assert first == second


def test_member_review_states_nearby_evidence_and_no_dimensions():
    machine = _machine_model()
    reviewed = review.apply_review_ledger(
        machine, review.empty_review_ledger())
    proposal = reviewed["member_geometry_reviews"][0]["machine_proposal"]
    assert "nearby_detail_callouts" in proposal
    assert "nearby_level_references" in proposal
    assert proposal["dimension_evidence"]["status"] == (
        "NOT_EXTRACTED_IN_M1_24")
    assert proposal["dimension_evidence"]["nearby_dimensions"] == []


def test_confirm_geometry_keeps_original_separately():
    machine = _machine_model()
    approved = {"geometry": _geometry()}
    ledger = _ledger([_event(
        "CONFIRM", approved=approved,
        previous={"geometry": _geometry()})])
    reviewed = review.apply_review_ledger(machine, ledger)
    record = reviewed["member_geometry_reviews"][0]
    assert record["review_status"] == "CONFIRMED"
    assert record["reviewed_geometry"] == _geometry()
    assert record["machine_geometry"] == _geometry()
    assert record["geometry_changed"] is False
    assert reviewed["original_machine_observations"][
        "member_occurrences"][0]["geometry"]["selected"] == _geometry()


def test_correction_is_stored_beside_original():
    machine = _machine_model()
    corrected = _geometry((0.41, 0.51), (0.61, 0.51))
    ledger = _ledger([_event(
        "CORRECT", approved={"geometry": corrected},
        previous={"geometry": _geometry()},
        evidence=[{"evidence_kind": "VISUAL_REVIEW",
                   "description": "endpoint corrected to the drawn line"}])])
    reviewed = review.apply_review_ledger(machine, ledger)
    record = reviewed["member_geometry_reviews"][0]
    assert record["review_status"] == "CORRECTED"
    assert record["reviewed_geometry"] == corrected
    assert record["machine_geometry"] == _geometry()
    assert record["geometry_changed"] is True
    assert reviewed["original_machine_observations"][
        "member_occurrences"][0]["geometry"]["selected"] == _geometry()


def test_reject_unresolved_and_defer_are_distinct():
    machine = _machine_model()
    for decision, status in (("REJECT", "REJECTED"),
                             ("UNRESOLVED", "UNRESOLVED"),
                             ("DEFER", "DEFERRED")):
        ledger = _ledger([_event(
            decision, approved=None, previous={"geometry": _geometry()})])
        reviewed = review.apply_review_ledger(machine, ledger)
        assert reviewed["member_geometry_reviews"][0]["review_status"] == status
        assert reviewed["member_geometry_reviews"][0][
            "reviewed_geometry"] is None


def test_latest_decision_wins_and_history_is_kept():
    machine = _machine_model()
    first = _event("DEFER", previous={"geometry": _geometry()},
                   decision_id="D1")
    second = _event("CONFIRM", approved={"geometry": _geometry()},
                    previous=None, decision_id="D2")
    second["previous_value"] = None
    ledger = _ledger([first, second])
    reviewed = review.apply_review_ledger(machine, ledger)
    record = reviewed["member_geometry_reviews"][0]
    assert record["review_status"] == "CONFIRMED"
    assert len(record["review_history"]) == 2
    assert [item["decision_id"] for item in record["review_history"]] == [
        "D1", "D2"]


def test_connection_confirm_requires_explicit_evidence():
    machine = _machine_model()
    bad = _ledger([_event(
        "CONFIRM", target_type="CONNECTION_INTERFACE",
        target_id="INT-P04-GI-001",
        approved={"connection_established": True},
        previous={"connection_established": False},
        evidence=[{"evidence_kind": "PROXIMITY_ONLY",
                   "description": "detail nearby"}])])
    assert review.validate_review_ledger(bad, machine)
    good = _ledger([_event(
        "CONFIRM", target_type="CONNECTION_INTERFACE",
        target_id="INT-P04-GI-001",
        approved={"connection_established": True},
        previous={"connection_established": False},
        evidence=[{"evidence_kind":
                   "EXPLICIT_MEMBER_TO_MEMBER_RELATIONSHIP",
                   "description": "detail 20/S401 names both members"}])])
    assert not review.validate_review_ledger(good, machine)
    reviewed = review.apply_review_ledger(machine, good)
    assert reviewed["connection_interface_reviews"][0][
        "confirmed_connection"] is True
    assert reviewed["accounting"]["connections_confirmed"] == 1


def test_detail_binding_confirm_requires_explicit_evidence():
    machine = _machine_model()
    bad = _ledger([_event(
        "CONFIRM", target_type="DETAIL_CALLOUT_BINDING",
        target_id="S101-DET-01",
        approved={"binding_target": "B7"},
        previous={"binding_target": None},
        evidence=[{"evidence_kind": "PROXIMITY_ONLY",
                   "description": "callout near B7 label"}])])
    assert review.validate_review_ledger(bad, machine)
    good = _ledger([_event(
        "CONFIRM", target_type="DETAIL_CALLOUT_BINDING",
        target_id="S101-DET-01",
        approved={"binding_target": "B7"},
        previous={"binding_target": None},
        evidence=[{"evidence_kind": "LEADER_LINE_TO_MEMBER",
                   "description": "leader points to B7"}])])
    assert not review.validate_review_ledger(good, machine)


def test_verifier_rejects_modified_original_observations():
    machine = _machine_model()
    ledger = review.empty_review_ledger()
    reviewed = review.apply_review_ledger(machine, ledger)
    reviewed["original_machine_observations"]["member_occurrences"][0][
        "geometry"]["selected"]["p0_normalized"] = [0.0, 0.0]
    reviewed["fingerprint"] = review.reviewed_model_fingerprint(reviewed)
    report = verifier.verify_reviewed_model(reviewed, machine, ledger)
    assert report["checks"][
        "original_machine_observations_preserved"]["passed"] is False


def test_apply_rejects_missing_reviewer_or_reason():
    machine = _machine_model()
    event = _event("CONFIRM", approved={"geometry": _geometry()},
                   previous={"geometry": _geometry()})
    event["reviewer"] = ""
    ledger = _ledger([event])
    with pytest.raises(ValueError):
        review.apply_review_ledger(machine, ledger)
    event["reviewer"] = "test-reviewer"
    event["reason"] = ""
    ledger = _ledger([event])
    with pytest.raises(ValueError):
        review.apply_review_ledger(machine, ledger)


def test_detail_reference_parser():
    assert review.parse_detail_reference("20/S401")["valid"] is True
    assert review.parse_detail_reference("20/S401")["sheet"] == "S401"
    assert review.parse_detail_reference("20/XX01")["valid"] is False


@pytest.mark.skipif(not LIVE_READY, reason="M1.25 package is not present")
def test_live_package_has_no_invented_reviewer_decisions():
    reviewed = json.loads(LIVE_MODEL.read_text(encoding="utf-8"))
    ledger = json.loads(LIVE_LEDGER.read_text(encoding="utf-8"))
    assert ledger["decisions"] == []
    assert reviewed["review_status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert reviewed["accounting"]["confirmed_relationships"] == 0
    assert reviewed["accounting"]["connections_confirmed"] == 0
    assert all(item["review_status"] == "PENDING_REVIEW"
               for item in reviewed["member_geometry_reviews"])
    assert all(item["review_status"] == "PENDING_REVIEW"
               for item in reviewed["connection_interface_reviews"])
    assert any(item["mark"] == "C2" for item in
               reviewed["multi_sheet_reconciliation_reviews"])


@pytest.mark.skipif(not LIVE_MODEL.exists(), reason="M1.25 model absent")
def test_live_package_passes_independent_verifier():
    reviewed = json.loads(LIVE_MODEL.read_text(encoding="utf-8"))
    ledger = json.loads(LIVE_LEDGER.read_text(encoding="utf-8"))
    machine = json.loads(Path(
        "/tmp/m1_24/structural_spatial_model.json").read_text(
            encoding="utf-8"))
    report = verifier.verify_reviewed_model(
        reviewed, machine, ledger,
        source_path="/Users/chad/sarsfield-source/"
                    "38958_60 Sarsfield Structural drawings.pdf",
        machine_model_path="/tmp/m1_24/structural_spatial_model.json")
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]


@pytest.mark.skipif(
    not all(Path(path).exists() for path in (
        "/tmp/m1_20/a007_interpretation.json",
        "/tmp/m1_21/a007_component_model.json",
        "/tmp/m1_22/structural_evidence_register.json",
        "/tmp/m1_23/sarsfield_member_schedule.json",
        "/tmp/m1_24/structural_spatial_model.json")),
    reason="prior milestones are not available")
def test_prior_milestone_artifacts_unchanged():
    report = verifier.verify_prior_artifacts(
        m1_20_path="/tmp/m1_20/a007_interpretation.json",
        m1_21_path="/tmp/m1_21/a007_component_model.json",
        m1_22_register_path="/tmp/m1_22/structural_evidence_register.json",
        m1_23_schedule_path="/tmp/m1_23/sarsfield_member_schedule.json",
        m1_24_model_path="/tmp/m1_24/structural_spatial_model.json",
        structural_source_path="/Users/chad/sarsfield-source/"
                               "38958_60 Sarsfield Structural drawings.pdf",
    )
    assert report["passed"], [
        name for name, check in report["checks"].items()
        if not check["passed"]]
