"""M1.27 — tests for the integrated structural assembly model.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_structural_assembly_model.py -q
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_assembly_model as sam
from app.cad_engine import structural_assembly_model_verifier as verifier

OUT = Path("/tmp/m1_27")
MODEL_PATH = OUT / "structural_assembly_model.json"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.27 package first: "
        ".venv/bin/python /tmp/m1_27/build_m1_27.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def m24():
    return json.loads(sam.M1_24_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def m25():
    return json.loads(sam.M1_25_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def m26():
    return json.loads(sam.M1_26_PATH.read_text(encoding="utf-8"))


def test_source_and_input_identity(model):
    assert model["source"]["sha256"] == sam.EXPECTED_SOURCE_SHA256
    assert model["source"]["identity_verified"] is True
    assert model["source"]["size_bytes"] == sam.EXPECTED_SOURCE_SIZE
    assert model["source"]["page_count"] == sam.EXPECTED_PAGE_COUNT
    for key, expected in sam.EXPECTED_INPUTS.items():
        record = model["input_milestones"][key]
        assert record["sha256"] == expected["sha256"]
        assert record["fingerprint"] == expected["fingerprint"]
    assert model["input_milestones"]["m1_25"]["review_ledger"][
        "decision_count"] == 0
    assert model["input_milestones"]["m1_26"]["review_ledger"][
        "decision_count"] == 0


def test_schema_version_and_fingerprint(model):
    assert model["schema"] == sam.SCHEMA
    assert model["version"] == sam.VERSION
    assert model["milestone"] == "M1.27"
    assert model["fingerprint"] == sam.model_fingerprint(model)


def test_member_schedule_and_records(model, m24):
    schedule = model["member_schedule"]
    assert len(schedule["consolidated_rows"]) == 23
    assert len(schedule["row_index"]) == 71
    records = model["member_records"]
    assert len(records) == 23
    assert len({r["member_record_id"] for r in records}) == 23
    assert {r["consolidated_row_id"] for r in records} == {
        r["consolidated_row_id"] for r in schedule["consolidated_rows"]}
    occurrences = {
        o["member_occurrence_id"]: o for o in m24["member_occurrences"]}
    for record in records:
        for oid in record["occurrence_ids"]:
            assert oid in occurrences
            assert occurrences[oid]["mark"] == record["mark"]["value"]
    assert sum(len(r["occurrence_ids"]) for r in records) == 58
    assert all(r["engineering_approval"] is False for r in records)


def test_occurrences_preserve_geometry(model, m24):
    assert len(model["member_occurrences"]) == 58
    source = {
        o["member_occurrence_id"]: o for o in m24["member_occurrences"]}
    for occurrence in model["member_occurrences"]:
        oid = occurrence["member_occurrence_id"]
        preserved = {
            k: v for k, v in occurrence.items() if k != "integration"}
        assert preserved == source[oid]
        assert occurrence["integration"]["m1_25_review_reference"][
            "review_status"] == "PENDING_REVIEW"
        assert occurrence["integration"]["physical_dimensions"] is False


def test_spatial_evidence_preserved(model, m24):
    spatial = model["spatial_evidence"]
    assert len(spatial["grid_lines"]) == 114
    assert len(spatial["grid_intersections"]) == 540
    assert len(spatial["detail_callouts"]) == 46
    assert len(spatial["member_intersections"]) == 24
    assert spatial["grid_lines"] == m24["grid_lines"]
    assert spatial["member_intersections"][0]["integration"][
        "connection_promoted"] is False
    assert spatial["member_intersections"][0]["integration"][
        "assembly_promoted"] is False
    assert spatial["unresolved_plan_marks"] == m24[
        "unresolved_plan_marks"]


def test_details_and_source_registers_preserved(model, m26):
    assert len(model["structural_details"]) == 21
    source = {d["detail_id"]: d for d in m26["detail_register"]}
    for detail in model["structural_details"]:
        preserved = {
            k: v for k, v in detail.items() if k != "integration"}
        assert preserved == source[detail["detail_id"]]
    assert model["detail_to_member_associations"] == m26[
        "detail_to_member_associations"]
    assert model["plan_callout_verification"] == m26[
        "plan_callout_verification"]
    assert model["missing_detail_references"] == m26[
        "missing_detail_references"]
    gaps = model["fabrication_information_gap_register"]
    assert gaps["source_detail_gaps"] == m26[
        "fabrication_information_gap_register"]


def test_reconciliation_never_promotes(model):
    report = model["member_and_assembly_reconciliation"]
    relationships = report["relationships"]
    assert report["summary"]["same_physical_member_established"] == 0
    assert report["summary"][
        "separate_members_same_mark_established"] == 0
    assert report["summary"]["same_assembly_established"] == 0
    assert report["summary"]["confirmed"] == 0
    assert report["summary"]["proximity_promotions"] == 0
    for relationship in relationships:
        assert relationship["confirmed"] is False
        assert relationship["same_physical_member_established"] is False
        assert relationship["separate_members_established"] is False
        assert relationship["same_assembly_established"] is False
        if relationship["relationship_class"] == "SAME_ASSEMBLY":
            assert len(relationship["member_marks"]) >= 2
            assert any(
                e["kind"] == "EXPLICIT_MULTIPLE_MARKS_IN_DETAIL"
                for e in relationship["evidence_for"])
        if relationship["relationship_class"] == \
                "GEOMETRIC_INTERSECTION_ONLY":
            assert relationship["connection_established"] is False
            assert relationship["connection_promoted"] is False
            assert relationship["assembly_promoted"] is False


def test_candidate_assemblies(model):
    assemblies = model["candidate_assemblies"]
    assert len(assemblies) == 5
    explicit = [
        a for a in assemblies
        if a["assembly_kind"] == "CONNECTION_DETAIL_MARK_GROUP"]
    unresolved = [
        a for a in assemblies
        if a["assembly_kind"] == "CONNECTION_DETAIL_SECTION_GROUP"]
    assert len(explicit) == 2
    assert len(unresolved) == 3
    for assembly in assemblies:
        assert assembly["confirmed"] is False
        assert assembly["assembly_established"] is False
        assert assembly["occurrence_binding_status"] == "UNRESOLVED"
    for assembly in explicit:
        assert assembly["assembly_status"] == "MACHINE_PROPOSAL"
        assert len(assembly["member_marks"]) >= 2
    for assembly in unresolved:
        assert assembly["assembly_status"] == "UNRESOLVED"
    assert {a["detail_id"] for a in explicit} == {"S401-D29", "S401-D38"}


def test_connection_integration(model, m26):
    connections = model["connection_integration_register"]
    assert len(connections) == 21
    assert {c["connection_id"] for c in connections} == {
        c["connection_id"] for c in m26["connections"]}
    for connection in connections:
        assert connection["connection_confirmed"] is False
        assert connection["confirmed"] is False
        assert connection["structural_location"]["assigned"] is False
        assert connection["unresolved_questions"]
        assert connection["association_evidence"]["proximity_promoted"] is False
        for candidate in connection["participating_member_occurrences"]:
            assert candidate["binding_status"] == "UNRESOLVED"
    explicit_marks = [
        c for c in connections
        if c["participating_member_marks"]]
    assert len(explicit_marks) == 7
    assert {c["detail_id"] for c in explicit_marks} == {
        "S401-D20", "S401-D24", "S401-D26", "S401-D29", "S401-D30",
        "S401-D33", "S401-D38"}
    assert all(
        c["connection_status"] == "DETAIL_LEVEL_OBSERVED_UNASSIGNED"
        for c in connections)


def test_connection_interfaces(model):
    interfaces = model["connection_interfaces"]
    assert len(interfaces) == 24
    for interface in interfaces:
        assert interface["connection_established"] is False
        integration = interface["integration"]
        assert integration["connection_promoted"] is False
        assert integration["assembly_promoted"] is False
        assert integration["m1_25_review_reference"]["review_status"] == \
            "PENDING_REVIEW"


def test_components_do_not_invent_properties(model):
    components = model["candidate_fabrication_component_register"]
    assert len(components) == 70
    member_components = [
        c for c in components if c["component_scope"] == "SCHEDULE_RECORD"]
    detail_components = [
        c for c in components if c["component_scope"] == "DETAIL_COMPONENT"]
    assert len(member_components) == 23
    assert len(detail_components) == 47
    assert {
        c["component_class"] for c in detail_components} == {
        "PLATE", "CLEAT", "STIFFENER", "END_PLATE",
        "OTHER_CONNECTION_COMPONENT"}
    for component in components:
        assert component["source_evidence"]
        assert component["missing_properties"]
        assert component["fabrication_ready"] is False
        assert component["engineering_approval"] is False
        for name in ("quantity", "length_mm", "cut_length_mm",
                     "material_grade", "mass_kg", "hole_locations",
                     "weld_requirements", "surface_treatment",
                     "primary_secondary_role", "connection_assignment"):
            prop = component["properties"].get(name)
            if prop is not None:
                assert prop["value"] is None, (component["component_id"],
                                               name)
    assert all(c["occurrence_count_is_quantity"] is False
               for c in member_components)
    thickness = [
        c for c in detail_components
        if c["properties"]["explicit_thickness"]["value"] is not None]
    assert thickness
    for component in thickness:
        assert component["properties"]["explicit_thickness"]["value"].endswith(
            "mm")


def test_every_missing_property_has_a_gap(model):
    gaps = model["fabrication_information_gap_register"]
    by_subject = {}
    for gap in gaps["assembly_model_gaps"]:
        by_subject.setdefault(gap["subject_id"], set()).add(
            gap["property"])
        assert gap["required_information"]
        assert gap["evidence_of_absence"]
        assert gap["status"] == "OPEN"
    for component in model["candidate_fabrication_component_register"]:
        for name in component["missing_properties"]:
            assert name in by_subject[component["component_id"]]
    assert gaps["summary"]["source_m1_26_gap_count"] == 21
    assert gaps["summary"]["assembly_model_gap_count"] > 400


def test_review_and_approval_separation(model):
    review = model["review_and_approval"]
    separation = review["status_separation"]
    assert separation["REVIEWER_DECISION"]["count"] == 0
    assert separation["CONFIRMED_STRUCTURAL_INFORMATION"]["count"] == 0
    assert separation["ENGINEERING_APPROVAL"]["value"] is False
    assert review["engineering_approval"] is False
    assert review["fabrication_ready"] is False
    assert review["m1_27_ledger"]["status"] == \
        "NO_HUMAN_DECISIONS_RECORDED"
    assert all(t["review_status"] == "PENDING_REVIEW"
               and t["confirmed"] is False
               for t in review["target_index"])
    assert set(review["status_vocabulary"]) == set(sam.STATUS_VOCABULARY)
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False


def test_deterministic_build():
    first = sam.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    second = sam.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    assert first["accounting"] == second["accounting"]


def test_verifier_passes():
    report = verifier.verify(MODEL_PATH, out_dir=OUT)
    failed = [c for c in report["checks"] if c["result"] == "FAIL"]
    assert report["result"] == "PASS", failed[:10]


def test_prior_artifacts_unchanged():
    for name, path in sam.PRIOR_PATHS.items():
        expected = sam.EXPECTED_PRIOR_SHA256[name]
        actual = sam.sha256_file(path)
        assert actual == expected, (name, actual)


def test_package_deliverables_and_interface():
    for name in verifier.REQUIRED_DELIVERABLES:
        assert (OUT / name).exists(), name
    html = (OUT / "index.html").read_text(encoding="utf-8")
    for marker in (
            "EXPORT", "ACCEPT", "CORRECT", "REJECT", "DEFER",
            "structural_assembly_model", "source image",
            "NOT ENGINEERING APPROVAL", "NOT FABRICATION READY"):
        assert marker.lower() in html.lower(), marker
    visual = OUT / "visual_evidence"
    assert (visual / "overlays").exists()
    assert any((visual / "overlays").glob("*.png"))
    assert (visual / "assembly_graph.svg").exists()


def _synthetic_ledger(model):
    relationship = next(
        r for r in model["member_and_assembly_reconciliation"]["relationships"]
        if r["relationship_class"] == "SAME_ASSEMBLY")
    event = {
        "decision_id": "DEC-TEST-001",
        "review_event_id": "REV-TEST-001",
        "target_type": "MEMBER_ASSEMBLY_RELATIONSHIP",
        "target_id": relationship["relation_id"],
        "decision": "CONFIRM",
        "reviewer": "test-reviewer",
        "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
        "reason": "test only",
        "previous_value": {
            "relationship_class": relationship["relationship_class"]},
        "approved_value": {
            "relationship_class": relationship["relationship_class"]},
        "source_evidence": [
            {"kind": "TEST", "ref": "synthetic"}],
    }
    ledger = {
        "schema": sam.DECISION_SCHEMA,
        "version": sam.DECISION_VERSION,
        "ledger_id": "M1.27-TEST",
        "status": "HUMAN_DECISIONS_RECORDED",
        "decisions": [event],
    }
    ledger["fingerprint"] = sam.ledger_fingerprint(ledger)
    return ledger


def test_decision_validation_and_application(model):
    ledger = copy.deepcopy(_synthetic_ledger(model))
    assert sam.validate_decision_ledger(ledger, model) == []
    updated = copy.deepcopy(model)
    sam.apply_decisions(updated, ledger)
    target = next(
        r for r in updated["member_and_assembly_reconciliation"]
        ["relationships"]
        if r["relation_id"] == ledger["decisions"][0]["target_id"])
    assert target["review_status"] == "CONFIRMED"
    assert target["confirmed"] is True
    assert target["relationship_class"] == "SAME_ASSEMBLY"
    assert target["same_assembly_established"] is False
    assert updated["engineering_approval"] is False
    assert updated["fabrication_ready"] is False
    assert updated["accounting"]["connections_confirmed"] == 0
    assert updated["accounting"]["occurrence_bindings_confirmed"] == 0
    assert updated["review_and_approval"]["status_separation"][
        "CONFIRMED_STRUCTURAL_INFORMATION"]["count"] == 1


def test_ledger_rejects_missing_evidence_and_engineering_approval(model):
    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["source_evidence"] = []
    ledger["fingerprint"] = sam.ledger_fingerprint(ledger)
    problems = sam.validate_decision_ledger(ledger, model)
    assert any("source_evidence" in p for p in problems)

    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["engineering_approval"] = True
    ledger["fingerprint"] = sam.ledger_fingerprint(ledger)
    problems = sam.validate_decision_ledger(ledger, model)
    assert any("engineering approval" in p for p in problems)

    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["target_id"] = "REL-NOT-A-TARGET"
    ledger["fingerprint"] = sam.ledger_fingerprint(ledger)
    problems = sam.validate_decision_ledger(ledger, model)
    assert any("is not a" in p for p in problems)
