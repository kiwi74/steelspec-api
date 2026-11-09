"""M1.21 — A007 multi-view candidate component reconciliation.

Proves the component model resolves every M1.20 object and M1.14 path, keeps
drawing content separate from components, records evidence for and against every
proposed relationship, never promotes a candidate identity, and leaves all earlier
milestone artifacts unchanged.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import a007_component_reconciliation as reconciliation
from app.cad_engine import a007_component_verifier as verifier

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
M1_14 = Path("/tmp/m1_14/a007_full_page_inventory.json")
M1_18 = Path("/tmp/m1_18/a007_text_position_inventory.json")
M1_19 = Path("/tmp/m1_19/a007_reconstructed_m1_19.pdf")
M1_20 = Path("/tmp/m1_20/a007_interpretation.json")
M1_14_SHA = "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51"
M1_18_SHA = "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758"
M1_19_SHA = "a179b2410e26f461163c4444a691ea83a3ceadb47218bea86f07c7ef87b25ef0"
M1_20_FP = "743c86cc5e05f8031abe0b771c1cdd827457e6fa8743123e0d41fb51edd17742"

pytestmark = pytest.mark.skipif(
    not all(path.exists() for path in (SOURCE, M1_14, M1_18, M1_19, M1_20)),
    reason="the A007 source and milestone artifacts are not present")


@pytest.fixture(scope="module")
def m1_20():
    return json.loads(M1_20.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def geometry():
    return json.loads(M1_14.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def text_inventory():
    return json.loads(M1_18.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model():
    return reconciliation.build_component_model(M1_14, M1_18, M1_19, M1_20)


@pytest.fixture(scope="module")
def second_model():
    return reconciliation.build_component_model(M1_14, M1_18, M1_19, M1_20)


@pytest.fixture(scope="module")
def verification(model, second_model, m1_20, geometry, text_inventory):
    return verifier.verify_component_model(
        model, m1_20, geometry, text_inventory, second_model=second_model,
        source_path=SOURCE, m1_14_path=M1_14, m1_18_path=M1_18,
        m1_19_path=M1_19, m1_20_path=M1_20)


def _component(model, component_id):
    return next(item for item in model["components"]
                if item["component_id"] == component_id)


def _relationship(model, relationship_id):
    return next(item for item in model["relationships"]
                if item["relationship_id"] == relationship_id)


# ======================================================================================
# 1. Identity, non-mutation and determinism.
# ======================================================================================
def test_schema_and_identity(model, m1_20):
    assert model["schema"] == reconciliation.SCHEMA
    assert model["version"] == reconciliation.VERSION
    assert model["source"]["sha256"] == reconciliation.SOURCE_SHA256
    assert model["inputs"]["m1_20"]["fingerprint"] == M1_20_FP
    assert model["read_only"] is True
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False
    assert model["fingerprint"] == (
        reconciliation.component_model_fingerprint(model))
    assert m1_20["fingerprint"] == M1_20_FP


def test_earlier_artifacts_unchanged(model):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        reconciliation.SOURCE_SHA256)
    assert hashlib.sha256(M1_14.read_bytes()).hexdigest() == M1_14_SHA
    assert hashlib.sha256(M1_18.read_bytes()).hexdigest() == M1_18_SHA
    assert hashlib.sha256(M1_19.read_bytes()).hexdigest() == M1_19_SHA
    assert hashlib.sha256(M1_20.read_bytes()).hexdigest() == (
        model["inputs"]["m1_20"]["file_sha256"])


def test_deterministic(model, second_model):
    assert model["fingerprint"] == second_model["fingerprint"]
    assert json.dumps(model, sort_keys=True) == json.dumps(second_model,
                                                           sort_keys=True)


# ======================================================================================
# 2. References and accounting.
# ======================================================================================
def test_all_referenced_objects_and_paths_resolve(model, m1_20, geometry,
                                                  text_inventory):
    objects = {item["object_id"]: item for item in m1_20["objects"]}
    paths = {path["path_id"] for path in geometry["paths"]}
    segments = {segment["segment_id"]
                for segment in text_inventory["byte_strings"]}
    for component in model["components"]:
        for representation in component["representations"]:
            object_id = representation["m1_20_object_id"]
            assert object_id in objects
            assert set(representation["source_path_ids"]) <= set(
                objects[object_id]["source_path_ids"])
            assert set(representation["source_text_segment_ids"]) <= set(
                objects[object_id]["source_text_segment_ids"])
            for path_id in representation["source_path_ids"]:
                assert path_id in paths
            for segment_id in representation["source_text_segment_ids"]:
                assert segment_id in segments
    for relationship in model["relationships"]:
        for object_id in relationship["source_object_ids"]:
            assert object_id in objects
        for path_id in relationship["source_path_ids"]:
            assert path_id in paths
        for segment_id in relationship["source_text_segment_ids"]:
            assert segment_id in segments


def test_no_geometry_duplicated_or_lost(model, m1_20):
    asserted = [item["m1_20_object_id"] for item in model["drawing_objects"]]
    assert sorted(asserted) == sorted(item["object_id"]
                                      for item in m1_20["objects"])
    assert len(asserted) == len(set(asserted))
    component_paths = [path_id for component in model["components"]
                       for rep in component["representations"]
                       for path_id in rep["source_path_ids"]]
    assert len(component_paths) == len(set(component_paths))
    assert model["accounting"]["duplicate_component_path_ids"] == []
    assert model["accounting"]["missing_path_ids"] == []
    assert model["accounting"]["missing_text_segment_ids"] == []
    assert model["accounting"]["missing_m1_20_object_ids"] == []
    assert model["accounting"]["duplicated_m1_20_object_ids"] == []


def test_drawing_content_is_not_forced_into_components(model, m1_20):
    by_id = {item["object_id"]: item for item in m1_20["objects"]}
    component_object_ids = {
        rep["m1_20_object_id"] for component in model["components"]
        for rep in component["representations"]}
    for item in model["drawing_objects"]:
        object_record = by_id[item["m1_20_object_id"]]
        candidate_type = object_record["candidate_type"]
        if candidate_type in ("DIMENSION_OR_EXTENSION_GROUP",
                              "DENSE_MARK_CLUSTER_CANDIDATE",
                              "FILLED_MARK_CLUSTER_CANDIDATE",
                              "LEADER_ANNOTATION_CANDIDATE",
                              "WELD_ANNOTATION_CANDIDATE",
                              "SECTION_INDICATOR_CANDIDATE",
                              "LABEL_BOX_CANDIDATE",
                              "UNRESOLVED_GEOMETRY_AGGREGATE"):
            assert item["m1_20_object_id"] not in component_object_ids
            assert item["disposition"] != "COMPONENT_REPRESENTATION"


# ======================================================================================
# 3. Components and the 006X investigation.
# ======================================================================================
def test_four_priority_components_exist(model):
    assert len(model["components"]) == 4
    assert {component["component_id"] for component in model["components"]} == {
        "CMP-0001", "CMP-0002", "CMP-0003", "CMP-0004"}
    for component in model["components"]:
        assert component["status"] == "CANDIDATE"
        assert component["reviewer_decision"]["status"] == "PENDING"
        assert component["evidence_for"]
        assert component["evidence_against"]
        assert component["unresolved_questions"]


def test_006x_two_view_candidate_evidence(model, m1_20):
    component = _component(model, "CMP-0001")
    representations = {rep["m1_20_object_id"]: rep
                       for rep in component["representations"]}
    assert set(representations) == {"A007-P7-OBJ-0001", "A007-P7-OBJ-0002"}
    upper = next(item for item in m1_20["objects"]
                 if item["object_id"] == "A007-P7-OBJ-0001")
    main = next(item for item in m1_20["objects"]
                if item["object_id"] == "A007-P7-OBJ-0002")
    upper_box = upper["geometry"]["bbox_display_pt"]
    main_box = main["geometry"]["bbox_display_pt"]
    assert upper_box[2] - upper_box[0] == pytest.approx(497.28, abs=1e-9)
    assert main_box[2] - main_box[0] == pytest.approx(497.28, abs=1e-9)
    ratio = (upper_box[3] - upper_box[1]) / (main_box[3] - main_box[1])
    assert ratio == pytest.approx(0.375, abs=1e-9)
    assert component["confidence"] == "MODERATE"
    relationship = _relationship(model, "REL-0001")
    assert relationship["relationship_type"] == (
        "MULTI_VIEW_SAME_COMPONENT_CANDIDATE")
    assert relationship["confidence"] == "MODERATE"
    assert relationship["evidence_for"] and relationship["evidence_against"]
    assert relationship["alternative_hypotheses"]
    assert relationship["reviewer_decision"]["status"] == "PENDING"
    assert any("separate" in hypothesis.lower()
               for hypothesis in relationship["alternative_hypotheses"])


def test_columns_are_distinct_candidates(model):
    left = _component(model, "CMP-0002")
    right = _component(model, "CMP-0003")
    assert left["schedule_mark_associations"][0]["mark"] == "032X"
    assert right["schedule_mark_associations"][0]["mark"] == "035X"
    relationship = _relationship(model, "REL-0006")
    assert relationship["relationship_type"] == "DISTINCT_COMPONENT_EVIDENCE"
    assert relationship["confidence"] == "HIGH"
    assert relationship["component_ids"] == ["CMP-0002", "CMP-0003"]


def test_plate_cross_view_and_section_absence(model):
    component = _component(model, "CMP-0004")
    reps = {rep["representation_id"]: rep
            for rep in component["representations"]}
    assert reps["REP-0005"]["view"] == "MAIN_ELEVATION"
    assert reps["REP-0006"]["view"] == "SECTION_B_B"
    assert reps["REP-0006"]["path_count"] == 13
    assert reps["REP-0007"]["view"] == "SECTION_A_A"
    assert reps["REP-0007"]["path_count"] == 0
    corroboration = _relationship(model, "REL-0004")
    absence = _relationship(model, "REL-0005")
    assert corroboration["relationship_type"] == (
        "SECTION_CORROBORATION_CANDIDATE")
    assert corroboration["confidence"] == "MODERATE"
    assert absence["relationship_type"] == "VIEW_ABSENCE_EVIDENCE"
    assert "A007-P7-PLATE-EVIDENCE-0001" in [
        source_id for evidence in corroboration["evidence_for"]
        for source_id in evidence.get("source_ids", ())]
    assert any("thickness" in question.lower()
               for question in component["unresolved_questions"])


def test_connection_interfaces_are_candidates(model):
    interfaces = {item["interface_id"]: item
                  for item in model["connection_interfaces"]}
    assert set(interfaces) == {"INT-0001", "INT-0002"}
    assert interfaces["INT-0001"]["confidence"] == "LOW"
    assert interfaces["INT-0002"]["confidence"] == "UNRESOLVED"
    for interface in interfaces.values():
        assert interface["status"] in ("CANDIDATE", "UNRESOLVED")
        assert interface["unresolved_questions"]
        assert interface["reviewer_decision"]["status"] == "PENDING"


# ======================================================================================
# 4. Relationships.
# ======================================================================================
def test_relationship_records_have_required_evidence(model):
    assert len(model["relationships"]) == 12
    component_ids = {component["component_id"]
                     for component in model["components"]}
    representation_ids = {rep["representation_id"]
                          for component in model["components"]
                          for rep in component["representations"]}
    for relationship in model["relationships"]:
        assert relationship["relationship_type"] in (
            reconciliation.RELATIONSHIP_TYPES)
        assert relationship["confidence"] in reconciliation.CONFIDENCE_LEVELS
        assert relationship["source_object_ids"]
        assert relationship["source_path_ids"]
        assert relationship["views"]
        assert relationship["evidence_for"]
        assert relationship["evidence_against"]
        assert relationship["reviewer_decision"]["status"] == "PENDING"
        for component_id in relationship["component_ids"]:
            assert component_id in component_ids
        for representation_id in relationship["representation_ids"]:
            assert representation_id in representation_ids


def test_no_shared_identity_is_promoted(model):
    for relationship in model["relationships"]:
        if relationship["relationship_type"] in (
                "MULTI_VIEW_SAME_COMPONENT_CANDIDATE",
                "SECTION_CORROBORATION_CANDIDATE"):
            assert relationship["confidence"] in ("MODERATE", "LOW",
                                                  "UNRESOLVED")
            assert relationship["evidence_against"]
            assert relationship["alternative_hypotheses"]
        assert relationship["reviewer_decision"]["status"] == "PENDING"
        assert relationship["confidence"] != "ACCEPTED"
    for component in model["components"]:
        assert component["status"] == "CANDIDATE"
        assert component["reviewer_decision"]["status"] == "PENDING"


# ======================================================================================
# 5. Schedule, unresolved and unsupported claims.
# ======================================================================================
def test_schedule_associations_and_unassigned_rows(model):
    marks = {association["mark"]
             for component in model["components"]
             for association in component["schedule_mark_associations"]}
    assert marks == {"006X", "032X", "035X"}
    unassigned = {item["mark"] for item in model["unassigned_schedule_rows"]}
    assert unassigned == {"PL013", "PL022", "PL026", "PL027", "PL038"}
    for item in model["unassigned_schedule_rows"]:
        assert "no drawing mark" in item["reason"]


def test_unresolved_register_subjects_exist(model):
    assert model["unresolved_register"]
    component_ids = {component["component_id"]
                     for component in model["components"]}
    relationship_ids = {relationship["relationship_id"]
                        for relationship in model["relationships"]}
    for entry in model["unresolved_register"]:
        assert entry["questions"]
        if entry["subject_type"] == "COMPONENT":
            assert entry["subject_id"] in component_ids
        elif entry["subject_type"] == "RELATIONSHIP":
            assert entry["subject_id"] in relationship_ids
        else:
            raise AssertionError(entry["subject_type"])


def test_no_unsupported_engineering_claims(model):
    prohibited = verifier.PROHIBITED_FIELDS
    def keys(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from keys(item)
        elif isinstance(value, list):
            for item in value:
                yield from keys(item)
    component_keys = set(keys(model["components"]))
    relationship_keys = set(keys(model["relationships"]))
    assert not (prohibited & component_keys)
    assert not (prohibited & relationship_keys)
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False


# ======================================================================================
# 6. Independent verifier and writers.
# ======================================================================================
def test_independent_verifier_passes(verification):
    assert verification["passed"] is True
    for name, check in verification["checks"].items():
        assert check["passed"], (name, check["detail"])
    assert verification["evidence"]["006x"]["ratio"] == pytest.approx(
        0.375, abs=1e-9)
    assert verification["evidence"]["plate"]["bb_subset_paths"] == 13
    assert verification["evidence"]["plate"]["aa_matching_paths"] == 0


def test_verifier_detects_a_wrong_path(model, m1_20, geometry, text_inventory):
    import copy
    altered = copy.deepcopy(model)
    altered["components"][0]["representations"][0]["source_path_ids"][0] = (
        "A007-P7-FULLPATH-999999")
    report = verifier.verify_component_model(
        altered, m1_20, geometry, text_inventory)
    assert report["passed"] is False
    assert report["checks"]["component_references"]["passed"] is False


def test_writers_emit_schema_model_and_html(model, tmp_path):
    schema_path = reconciliation.write_schema(tmp_path / "schema.json")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema"]["const"] == reconciliation.SCHEMA
    model_path = reconciliation.write_component_model(
        model, tmp_path / "model.json")
    loaded = json.loads(model_path.read_text(encoding="utf-8"))
    assert loaded["fingerprint"] == model["fingerprint"]
    image = tmp_path / "overlay.png"
    image.write_bytes(b"not-an-image")
    html_path = reconciliation.write_review_html(
        model, image,
        {"MAIN_ELEVATION": "view_main.png",
         "SECTION_B_B": "view_bb.png"},
        tmp_path / "index.html")
    html_text = html_path.read_text(encoding="utf-8")
    assert "not an approved fabrication model" in html_text.lower()
    assert "Export decisions JSON" in html_text
    assert "RELATIONSHIP_ACCEPTED" in html_text
    for component in model["components"]:
        assert component["component_id"] in html_text
