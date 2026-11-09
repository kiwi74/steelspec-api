"""M1.20 — source-grounded A007 drawing-object interpretation.

Proves the interpretation layer:
  * references only real M1.14 paths and M1.18 text segments;
  * accounts for every path exactly once and every text segment once;
  * is deterministic and provenance-complete;
  * keeps ambiguity explicit and never promotes a candidate to an accepted
    component;
  * makes no unsupported bolt/hole/weld/plate-thickness/connection claims;
  * leaves the M1.14, M1.18 and M1.19 artifacts and the source unchanged.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import a007_object_interpretation as interpretation

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
M1_14 = Path("/tmp/m1_14/a007_full_page_inventory.json")
M1_18 = Path("/tmp/m1_18/a007_text_position_inventory.json")
M1_19 = Path("/tmp/m1_19/a007_reconstructed_m1_19.pdf")
M1_14_SHA = "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51"
M1_18_SHA = "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758"
M1_19_SHA = "a179b2410e26f461163c4444a691ea83a3ceadb47218bea86f07c7ef87b25ef0"

pytestmark = pytest.mark.skipif(
    not SOURCE.exists() or not M1_14.exists() or not M1_18.exists()
    or not M1_19.exists(),
    reason="the A007 source and milestone artifacts are not present")


@pytest.fixture(scope="module")
def data():
    return interpretation.build_object_interpretation(M1_14, M1_18, M1_19)


@pytest.fixture(scope="module")
def geometry():
    return json.loads(M1_14.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def text_inventory():
    return json.loads(M1_18.read_text(encoding="utf-8"))


def _objects_of(data, candidate_type):
    return [item for item in data["objects"]
            if item["candidate_type"] == candidate_type]


def _object(data, object_id):
    return next(item for item in data["objects"]
                if item["object_id"] == object_id)


# ======================================================================================
# 1. Identity, schema and non-mutation.
# ======================================================================================
def test_schema_and_identity(data):
    assert data["schema"] == interpretation.SCHEMA
    assert data["version"] == interpretation.VERSION
    assert data["source"]["sha256"] == interpretation.SOURCE_SHA256
    assert data["inputs"]["m1_14"]["fingerprint"] == (
        interpretation.M1_14_FINGERPRINT)
    assert data["inputs"]["m1_18"]["fingerprint"] == (
        interpretation.M1_18_FINGERPRINT)
    assert data["inputs"]["m1_19"]["pdf_sha256"] == M1_19_SHA
    assert data["read_only"] is True
    assert data["engineering_approval"] is False
    assert data["fabrication_ready"] is False
    assert data["fingerprint"] == interpretation.interpretation_fingerprint(data)


def test_inputs_are_unchanged(data):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        interpretation.SOURCE_SHA256)
    assert hashlib.sha256(M1_14.read_bytes()).hexdigest() == M1_14_SHA
    assert hashlib.sha256(M1_18.read_bytes()).hexdigest() == M1_18_SHA
    assert hashlib.sha256(M1_19.read_bytes()).hexdigest() == M1_19_SHA


def test_interpretation_is_deterministic(data):
    second = interpretation.build_object_interpretation(M1_14, M1_18, M1_19)
    assert second["fingerprint"] == data["fingerprint"]
    assert (json.dumps(second, sort_keys=True)
            == json.dumps(data, sort_keys=True))


# ======================================================================================
# 2. Geometry references and complete partition.
# ======================================================================================
def test_every_geometry_reference_resolves(data, geometry):
    path_ids = {path["path_id"] for path in geometry["paths"]}
    operation_ranges = {path["path_id"]: [path["operator_start"],
                                          path["operator_end"]]
                        for path in geometry["paths"]}
    seen = set()
    for object_record in data["objects"]:
        for path_id in object_record["source_path_ids"]:
            assert path_id in path_ids
            assert path_id not in seen, f"path {path_id} in two objects"
            seen.add(path_id)
            index = object_record["source_path_ids"].index(path_id)
            assert object_record["source_operator_ranges"][index] == (
                operation_ranges[path_id])
    assert len(seen) == 3657
    assert data["accounting"]["paths_assigned_to_objects"] == 3657
    assert data["accounting"]["missing_path_ids"] == []
    assert data["accounting"]["duplicated_path_ids"] == []


def test_path_roles_are_a_complete_partition(data, geometry):
    path_ids = {path["path_id"] for path in geometry["paths"]}
    roles = data["path_roles"]
    assert len(roles) == 3657
    assert {role["path_id"] for role in roles} == path_ids
    assert len({role["path_id"] for role in roles}) == len(roles)
    object_ids = {item["object_id"] for item in data["objects"]}
    for role in roles:
        assert role["role"]
        assert role["original_classification"]
        if role["object_id"] is not None:
            assert role["object_id"] in object_ids
            # The path-role object link agrees with the object's path list.
            linked = _object(data, role["object_id"])
            assert role["path_id"] in linked["source_path_ids"]


# ======================================================================================
# 3. Text references.
# ======================================================================================
def test_every_text_segment_is_accounted_for(data, text_inventory):
    segment_ids = {segment["segment_id"]
                   for segment in text_inventory["byte_strings"]}
    roles = data["text_roles"]
    assert len(roles) == 159
    assert {role["segment_id"] for role in roles} == segment_ids
    assert len({role["segment_id"] for role in roles}) == len(roles)
    object_ids = {item["object_id"] for item in data["objects"]}
    for role in roles:
        assert role["text_role"]
        assert role["object_id"] in object_ids
        assert role["provenance"]["segment_id"] == role["segment_id"]
    for object_record in data["objects"]:
        for segment_id in object_record["source_text_segment_ids"]:
            assert segment_id in segment_ids
            role = next(item for item in roles
                        if item["segment_id"] == segment_id)
            assert role["object_id"] is not None


# ======================================================================================
# 4. Object records, provenance and ambiguity.
# ======================================================================================
def test_every_object_is_provenance_complete(data):
    for object_record in data["objects"]:
        assert object_record["object_id"].startswith("A007-P7-OBJ-")
        assert object_record["candidate_type"] in interpretation.OBJECT_TYPES
        assert object_record["status"] in interpretation.STATUSES
        assert object_record["confidence"] in interpretation.CONFIDENCE_LEVELS
        assert object_record["evidence"]
        for evidence in object_record["evidence"]:
            assert evidence["evidence_class"] in (
                interpretation.EVIDENCE_CLASSES)
            assert evidence["basis"]
        assert object_record["provenance"]["source_sha256"] == (
            interpretation.SOURCE_SHA256)
        assert object_record["provenance"]["m1_14_fingerprint"] == (
            interpretation.M1_14_FINGERPRINT)
        assert object_record["provenance"]["m1_18_fingerprint"] == (
            interpretation.M1_18_FINGERPRINT)
        assert object_record["provenance"]["m1_19_pdf_sha256"] == M1_19_SHA
        assert object_record["reviewer_decision"] == {
            "status": "PENDING", "reviewer": None, "note": None,
            "decided_at": None}
        if object_record["confidence"] in ("LOW", "UNRESOLVED"):
            assert object_record["unresolved_questions"]
        if object_record["candidate_type"] not in (
                "DRAWING_CONTEXT", "WELD_ANNOTATION_CANDIDATE"):
            assert object_record["source_path_count"] > 0
        if object_record["candidate_type"] == "UNRESOLVED_GEOMETRY_AGGREGATE":
            assert object_record["status"] == "UNRESOLVED"


def test_no_object_is_silently_accepted(data):
    for object_record in data["objects"]:
        assert object_record["status"] != "ACCEPTED"
        assert object_record["status"] != "CONFIRMED"
        assert object_record["confidence"] != "ACCEPTED"
        assert object_record["reviewer_decision"]["status"] == "PENDING"
    assert data["reviewer_decisions"]["decisions"] == []
    assert data["reviewer_decisions"]["written_to_database"] is False


def test_ambiguity_is_exposed(data):
    unresolved = [item for item in data["objects"]
                  if item["confidence"] == "UNRESOLVED"]
    assert unresolved
    assert data["unresolved_register"]
    object_ids = {item["object_id"] for item in data["objects"]}
    for entry in data["unresolved_register"]:
        assert entry["object_id"] in object_ids
        assert entry["questions"]
        assert _object(data, entry["object_id"])["status"] != "CONTEXT"


# ======================================================================================
# 5. No unsupported engineering claims.
# ======================================================================================
def test_no_unsupported_engineering_claims(data):
    prohibited_fields = {
        "hole_diameter", "bolt_size", "weld_size", "plate_thickness",
        "connection_geometry", "section_type", "approved_component",
        "fabrication_model"}
    for object_record in data["objects"]:
        assert not (prohibited_fields & set(object_record))
        assert object_record["candidate_type"].endswith(
            ("_CANDIDATE", "_GROUP", "_AGGREGATE", "_CONTEXT")) or (
                object_record["candidate_type"] in (
                    "PFC_MEMBER_CANDIDATE", "LINEAR_MEMBER_CANDIDATE"))
        # A section type may only appear as a schedule-derived candidate.
        if "possible_section_type_from_schedule" in object_record:
            assert object_record["schedule_type_confidence"] == "LOW"
            assert object_record["schedule_mark_association"][
                "confidence"] != "HIGH"
    for object_record in _objects_of(data, "DENSE_MARK_CLUSTER_CANDIDATE") + (
            _objects_of(data, "FILLED_MARK_CLUSTER_CANDIDATE")):
        joined = " ".join(object_record["possible_interpretations"]).lower()
        assert "not established" in joined
        assert "bolt" not in joined.replace("bolt/hole mark candidate (not established)", "")
    for object_record in _objects_of(data, "DIMENSION_OR_EXTENSION_GROUP"):
        assert object_record["unit_status"] == "not independently established"


# ======================================================================================
# 6. Known main-elevation objects.
# ======================================================================================
def test_member_candidates_and_schedule_associations(data):
    members = _objects_of(data, "PFC_MEMBER_CANDIDATE")
    assert len(members) == 4
    marks = sorted(member["schedule_mark_association"]["mark"]
                   for member in members
                   if member["schedule_mark_association"])
    assert marks == ["006X", "006X", "032X", "035X"]
    for member in members:
        association = member["schedule_mark_association"]
        assert association is not None
        assert association["printed_schedule_values"]["DESCRIPTION"] == (
            "200X75PFC")
        assert member["possible_section_type_from_schedule"] == "200X75PFC"
        assert member["schedule_type_confidence"] == "LOW"
        assert any("not independently" in question
                   for question in member["unresolved_questions"])
        assert member["confidence"] == "MODERATE"


def test_plate_and_connection_candidates(data):
    plates = _objects_of(data, "PLATE_CANDIDATE")
    assert len(plates) == 1
    plate = plates[0]
    assert plate["prior_review_reference"] == (
        "a007_plate_interpretation/A007-P7-PLATE-EVIDENCE-0001")
    assert plate["confidence"] == "MODERATE"
    assert any("thickness" in question.lower()
               for question in plate["unresolved_questions"])
    connections = _objects_of(data, "CONNECTION_OR_PLATE_CANDIDATE")
    assert len(connections) == 1
    assert connections[0]["status"] == "UNRESOLVED"
    assert connections[0]["confidence"] == "UNRESOLVED"


def test_symbol_clusters_are_unresolved(data):
    dense = _objects_of(data, "DENSE_MARK_CLUSTER_CANDIDATE")
    filled = _objects_of(data, "FILLED_MARK_CLUSTER_CANDIDATE")
    assert len(dense) == 17
    assert len(filled) == 6
    for object_record in dense + filled:
        assert object_record["status"] == "UNRESOLVED"
        assert object_record["confidence"] == "UNRESOLVED"
        assert object_record["unresolved_questions"]


def test_dimensions_keep_printed_text_and_units_open(data):
    dimensions = _objects_of(data, "DIMENSION_OR_EXTENSION_GROUP")
    assert len(dimensions) == 4
    printed = sorted({
        value for object_record in dimensions
        for value in (object_record["printed_dimension_texts"] or [])})
    assert printed == ["100", "105", "2772", "2777", "7645", "7821", "88"]
    for object_record in dimensions:
        assert object_record["unit_status"] == "not independently established"
        assert object_record["text_associations"]


def test_leaders_section_indicators_and_weld_annotation(data):
    assert len(_objects_of(data, "LEADER_ANNOTATION_CANDIDATE")) == 7
    assert len(_objects_of(data, "SECTION_INDICATOR_CANDIDATE")) == 19
    weld = _objects_of(data, "WELD_ANNOTATION_CANDIDATE")
    assert len(weld) == 1
    assert weld[0]["text_associations"][0]["printed_text"] == (
        "WELDING TYP BOTH SIDES")
    assert weld[0]["weld_details"] == "not established"
    for object_record in _objects_of(data, "SECTION_INDICATOR_CANDIDATE"):
        assert any("section cut" in question.lower()
                   for question in object_record["unresolved_questions"])


def test_context_objects_cover_other_views(data):
    contexts = _objects_of(data, "DRAWING_CONTEXT")
    views = {context.get("view") for context in contexts}
    assert {"MATERIAL_SCHEDULE", "TITLE_BLOCK", "SHEET_BORDER",
            "SECTION_A_A", "SECTION_B_B", "ENLARGED_DETAIL"} <= views
    for context in contexts:
        assert context["status"] == "CONTEXT"
        assert context["confidence"] == "HIGH"


# ======================================================================================
# 7. Writers.
# ======================================================================================
def test_writers_emit_schema_interpretation_and_html(data, tmp_path):
    schema_path = interpretation.write_schema(tmp_path / "schema.json")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema"]["const"] == interpretation.SCHEMA
    json_path = interpretation.write_interpretation(
        data, tmp_path / "interpretation.json")
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["fingerprint"] == data["fingerprint"]
    image = tmp_path / "source_page.png"
    image.write_bytes(b"not-an-image")  # the writer only embeds the file name
    html_path = interpretation.write_review_html(
        data, image, tmp_path / "index.html")
    html_text = html_path.read_text(encoding="utf-8")
    assert "not an approved model" in html_text.lower()
    assert "Export decisions JSON" in html_text
    for object_record in data["objects"]:
        assert object_record["object_id"] in html_text
    assert "WELDING TYP BOTH SIDES" in html_text or "weld annotation" in html_text.lower()
