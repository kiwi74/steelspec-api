"""M1.26 — tests for the structural connection interpretation model.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_structural_connection_interpretation.py -q
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_connection_interpretation as sci
from app.cad_engine import structural_connection_interpretation_verifier as verifier

OUT = Path("/tmp/m1_26")
MODEL_PATH = OUT / "structural_connection_model.json"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.26 package first: "
        ".venv/bin/python /tmp/m1_26/build_m1_26.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _all_fields(detail):
    for group in (
            "members", "marks", "sections", "plates", "cleats", "end_plates",
            "gussets", "stiffeners", "bolts", "holes", "welds", "anchors",
            "screws", "studs", "bars", "straps", "washers", "dimensions",
            "notes"):
        for item in detail["engineering_fields"].get(group, []):
            yield f"engineering_fields.{group}", item
    for name in ("material_grade", "hole_diameter", "connection_type",
                 "structural_role"):
        yield name, detail[name]


def test_source_identity(model):
    assert model["source"]["sha256"] == sci.EXPECTED_SOURCE_SHA256
    assert model["source"]["identity_verified"] is True
    assert model["source"]["page_count"] == sci.EXPECTED_PAGE_COUNT
    assert model["source"]["size_bytes"] == sci.EXPECTED_SOURCE_SIZE


def test_input_milestones_unchanged(model):
    assert model["input_milestones"]["m1_24"]["fingerprint"] == \
        sci.EXPECTED_M1_24_FINGERPRINT
    assert model["input_milestones"]["m1_25"]["fingerprint"] == \
        sci.EXPECTED_M1_25_FINGERPRINT
    assert model["input_milestones"]["m1_25"]["decision_count"] == 0


def test_detail_register_complete(model):
    details = model["detail_register"]
    assert len(details) == 21
    ids = [d["detail_id"] for d in details]
    assert len(ids) == len(set(ids))
    assert {d["drawing_sheet"] for d in details} == {"S401", "S402"}
    for detail in details:
        assert detail["page"] in (12, 13)
        assert detail["drawing_revision"] in ("B", "E")
        region = detail["source_region_normalized_top_origin"]
        assert 0 <= region["x"] <= 1 and 0 <= region["y"] <= 1
        assert region["x"] + region["w"] <= 1.000001
        assert region["y"] + region["h"] <= 1.000001


def test_every_field_has_status_and_evidence(model):
    fields = 0
    for detail in model["detail_register"]:
        for path, item in _all_fields(detail):
            fields += 1
            assert item["status"] in sci.STATUSES, (detail["detail_id"], path)
            assert item["evidence"], (detail["detail_id"], path)
    assert fields > 250


def test_observed_and_absent_value_integrity(model):
    for detail in model["detail_register"]:
        for path, item in _all_fields(detail):
            if item["status"] == "OBSERVED":
                assert item["value"] not in (None, "", []), (
                    detail["detail_id"], path)
            if item["status"] in ("NOT_OBSERVED", "NOT_EXTRACTED"):
                assert item["value"] in (None, "", []), (
                    detail["detail_id"], path)


def test_no_invented_material_grade(model):
    for detail in model["detail_register"]:
        assert detail["material_grade"]["status"] == "NOT_OBSERVED"
        assert detail["material_grade"]["value"] is None


def test_no_invented_hole_diameter(model):
    for detail in model["detail_register"]:
        assert detail["hole_diameter"]["status"] == "NOT_OBSERVED"
        assert detail["hole_diameter"]["value"] is None


def test_no_scale_derived_physical_dimensions(model):
    forbidden = {"length_mm", "width_mm", "height_mm", "thickness_mm",
                 "scale_factor", "physical_length"}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in forbidden
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(model)
    assert model["coordinate_system"]["physical_units"] is None


def test_detail_crops_present_and_hashed(model):
    for detail in model["detail_register"]:
        path = OUT / detail["crop_file"]
        assert path.exists(), detail["crop_file"]
        assert _sha(path) == detail["crop_sha256"], detail["detail_id"]


def test_plan_callouts_reverified(model):
    callouts = model["plan_callout_verification"]
    assert len(callouts) == 26
    assert sum(1 for c in callouts if c["m1_24_callout_id"]) == 24
    assert sum(1 for c in callouts if not c["m1_24_callout_id"]) == 2
    for callout in callouts:
        assert callout["verified_target_detail_id"]
        assert callout["target_exists_on_named_sheet"] is True
        assert callout["promotion"]["promoted_from_m1_24"] is False


def test_callout_disagreements_preserved(model):
    disagreements = [
        c for c in model["plan_callout_verification"]
        if c["agreement"] == "NUMBER_DISAGREES"]
    assert len(disagreements) == 5
    for callout in disagreements:
        assert callout["m1_26_reread"]["reference"] != \
            callout["m1_24_reference"]


def test_invalid_references_are_not_promoted(model):
    refs = {r["reference"]: r for r in model["missing_detail_references"]}
    for name in ("15/S401", "3/S402", "3/S401"):
        assert refs[name]["status"] == "CONFLICTED"
        assert refs[name]["printed_on_named_sheet"] is False
    assert refs["detail 27"]["status"] == "NOT_OBSERVED"


def test_mark_level_associations_require_explicit_mark(model):
    rows = [a for a in model["detail_to_member_associations"]
            if a["status"] == "MARK_LEVEL_SUPPORTED"]
    assert rows
    for row in rows:
        kinds = {e["evidence_kind"] for e in row["evidence_for"]}
        assert "EXPLICIT_MARK_IN_DETAIL" in kinds
        assert row["occurrence_binding_status"] == "UNRESOLVED"


def test_proximity_never_binds(model):
    rows = [a for a in model["detail_to_member_associations"]
            if a["basis"] == "INTERFACE_PROXIMITY_ONLY"]
    assert rows
    assert all(r["status"] == "PROXIMITY_ONLY_NO_BINDING" for r in rows)
    assert all(r["confirmed"] is False for r in rows)


def test_no_occurrence_binding_confirmed(model):
    actual = sum(
        1 for a in model["detail_to_member_associations"]
        if a["occurrence_binding_status"] == "REVIEWER_CONFIRMED")
    assert model["accounting"]["occurrence_bindings_confirmed"] == actual
    if not model["review_ledger"].get("decisions"):
        assert actual == 0
        assert all(a["occurrence_binding_status"] == "UNRESOLVED"
                   for a in model["detail_to_member_associations"])


def test_no_connection_confirmed(model):
    assert model["accounting"]["connections_confirmed"] == 0
    assert all(c["confirmed"] is False for c in model["connections"])
    assert all(c["binding_status"] == "UNRESOLVED"
               for c in model["connections"])


def test_gap_register_covers_every_detail(model):
    gaps = model["fabrication_information_gap_register"]
    assert len(gaps) == len(model["detail_register"])
    expected = set(sci._GAP_CATEGORIES)
    for gap in gaps:
        assert set(gap["categories"]) == expected
        assert gap["fabrication_drawing_possible"] is False


def test_empty_ledger_means_pending(model):
    if model["review_ledger"].get("decisions"):
        assert model["review_status"] == "HUMAN_DECISIONS_RECORDED"
        return
    assert model["review_status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert model["review_ledger"]["decisions"] == []
    assert all(d["review_status"] == "PENDING_REVIEW"
               for d in model["detail_register"])
    assert all(a["review_status"] == "PENDING_REVIEW"
               for a in model["detail_to_member_associations"])


def test_decision_validation_rejects_proximity_confirmation(model):
    association = next(
        a for a in model["detail_to_member_associations"]
        if a["basis"] == "INTERFACE_PROXIMITY_ONLY")
    ledger = {
        "schema": sci.DECISION_SCHEMA,
        "version": sci.DECISION_VERSION,
        "decisions": [{
            "decision_id": "D-001",
            "review_event_id": "EV-001",
            "target_type": "DETAIL_TO_MEMBER_ASSOCIATION",
            "target_id": association["association_id"],
            "decision": "CONFIRM",
            "reviewer": "test",
            "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
            "reason": "proximity only",
            "source_evidence": [{"evidence_kind": "INTERFACE_PROXIMITY_ONLY"}],
            "previous_value": association,
            "approved_value": {"member_mark": "B15"},
        }],
    }
    ledger["fingerprint"] = sci.ledger_fingerprint(ledger)
    problems = sci.validate_decision_ledger(ledger, model)
    assert any("explicit binding evidence" in p for p in problems)


def test_decision_application_preserves_machine_observation(tmp_path, model):
    association = next(
        a for a in model["detail_to_member_associations"]
        if a["status"] == "MARK_LEVEL_SUPPORTED")
    machine_status = association["status"]
    ledger = {
        "schema": sci.DECISION_SCHEMA,
        "version": sci.DECISION_VERSION,
        "ledger_id": "TEST",
        "status": "HUMAN_DECISIONS_RECORDED",
        "decisions": [{
            "decision_id": "D-001",
            "review_event_id": "EV-001",
            "target_type": "DETAIL_TO_MEMBER_ASSOCIATION",
            "target_id": association["association_id"],
            "decision": "CONFIRM",
            "reviewer": "test",
            "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
            "reason": "Mark is printed in the detail.",
            "source_evidence": [{"evidence_kind": "EXPLICIT_MARK_IN_DETAIL",
                                 "text": "mark printed"}],
            "previous_value": association,
            "approved_value": {"member_mark": association[
                "proposed_member_mark"]},
        }],
    }
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps(ledger), encoding="utf-8")
    built = sci.build_model(decisions_path=path, render_dir=OUT)
    applied = next(
        a for a in built["detail_to_member_associations"]
        if a["association_id"] == association["association_id"])
    assert applied["status"] == machine_status
    assert applied["review_status"] == "CONFIRMED"
    assert applied["confirmed"] is True
    assert applied["proposed_member_mark"] == \
        association["proposed_member_mark"]
    assert applied["occurrence_binding_status"] == "UNRESOLVED"


def test_deterministic_content_fingerprint(model):
    crop_hashes = {d["detail_id"]: d["crop_sha256"]
                   for d in model["detail_register"]}
    ocr_counts = {d["detail_id"]:
                  d["provenance"].get("ocr_observation_count")
                  for d in model["detail_register"]}
    first = sci.build_model(crop_hashes=crop_hashes, render_dir=OUT,
                            ocr_counts=ocr_counts)
    second = sci.build_model(crop_hashes=crop_hashes, render_dir=OUT,
                             ocr_counts=ocr_counts)
    assert first["fingerprint"] == second["fingerprint"]
    if not model["review_ledger"].get("decisions"):
        assert first["fingerprint"] == model["fingerprint"]


def test_prior_artifacts_unchanged():
    for name, path in verifier.PRIOR_PATHS.items():
        assert _sha(Path(path)) == verifier.EXPECTED_PRIOR_SHA256[name], name


def test_independent_verifier_passes():
    report = verifier.verify(MODEL_PATH, crop_dir=OUT)
    assert report["result"] == "PASS", [
        c for c in report["checks"] if c["result"] == "FAIL"]
    assert report["failed_count"] == 0


def test_no_engineering_approval_or_fabrication_readiness(model):
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False
    assert model["accounting"]["automatic_promotions"] == 0
