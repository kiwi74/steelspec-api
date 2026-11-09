"""M1.31 — tests for autonomous structural evidence investigation.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_structural_evidence_investigation.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_evidence_investigation as inv
from app.cad_engine import structural_evidence_investigation_verifier as verifier
from app.drawing_generator import controlled_geometry_draft as cgd

OUT = Path("/tmp/m1_31")
MODEL_PATH = OUT / "evidence_investigation_model.json"
PDF_PATH = OUT / "d41_partial_draft.pdf"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.31 package first: "
        ".venv/bin/python /tmp/m1_31/build_m1_31.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def test_input_and_prior_identity(model):
    assert model["source"]["sha256"] == inv.EXPECTED_SOURCE_SHA256
    assert model["input_m1_30"]["sha256"] == inv.EXPECTED_M1_30["sha256"]
    assert model["input_m1_30"]["fingerprint"] == \
        inv.EXPECTED_M1_30["fingerprint"]
    assert model["input_m1_29"]["fingerprint"] == \
        inv.EXPECTED_M1_29["fingerprint"]
    assert model["input_m1_28"]["fingerprint"] == \
        inv.EXPECTED_M1_28["fingerprint"]
    assert model["input_m1_27"]["fingerprint"] == \
        inv.EXPECTED_M1_27["fingerprint"]
    m30 = json.loads(inv.M1_30_MANIFEST_PATH.read_text(encoding="utf-8"))
    for item in m30["outputs"]:
        path = Path("/tmp/m1_30") / item["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == \
            item["sha256"], item["path"]
    assert m30["prior_artifacts_unchanged"] is True


def test_page_inventory(model):
    pages = model["page_inventory"]
    assert len(pages) == 13
    assert [p["page"] for p in pages] == list(range(1, 14))
    assert [p["sheet"] for p in pages] == [
        "COVER", "S001", "S100", "S101", "S102", "S103", "S104", "S105",
        "S301", "S302", "S303", "S401", "S402"]
    assert [p["revision"] for p in pages[1:]] == [
        "05/16", "F", "F", "F", "F", "F", "F", "F", "E", "D", "E", "B"]


def test_inventory(model):
    inventory = model["structural_inventory"]
    assert inventory["schedule_row_count"] == 23
    assert inventory["member_occurrence_count"] == 58
    assert inventory["member_occurrences_with_geometry"] == 29
    assert inventory["detail_count"] == 21
    assert inventory["connection_count"] == 21
    assert inventory["component_count"] == 70
    assert inventory["association_count"] == 43
    assert inventory["material_grade_observed_anywhere"] is False
    assert "no steel grade" in inventory["general_notes"][
        "s001_steelwork"]["text"]


def test_cross_reference_graph(model):
    graph = model["cross_reference_graph"]
    edges = graph["edges"]
    assert graph["summary"]["node_count"] > 200
    assert graph["summary"]["edge_count"] > 300
    assert not any(
        ("SECTION_MATCH" in edge["relationship_type"].upper()
         or "PROXIMITY" in edge["relationship_type"].upper())
        and edge["status"] == "ESTABLISHED"
        for edge in edges)
    assert any(edge["status"] == "CONFLICTED" for edge in edges)
    assert any(edge["edge_id"] == "E-S102-D38-CONFLICT"
               for edge in edges)
    assert sum(1 for edge in edges
               if edge["relationship_type"] ==
               "VISIBLE_LEADER_CROSS_REFERENCE") == 3
    assert any(edge["edge_id"] == "E-D41-GEOM"
               and edge["status"] == "CALCULATED" for edge in edges)


def test_question_resolution(model):
    resolution = model["question_resolution"]
    summary = resolution["summary"]
    assert summary["question_count"] == 15
    assert summary["auto_resolved"] == 5
    assert summary["candidate_source_grounded"] == 3
    assert summary["source_document_required"] == 5
    assert summary["expert_decision_required"] == 2
    auto = {item["question_id"] for item in resolution["records"]
            if item["auto_resolved"]}
    assert auto == {"Q-A1", "Q-C1", "Q-D1", "Q-D2", "Q-F3"}
    for item in resolution["records"]:
        if item["auto_resolved"]:
            assert item["source_refs"]
            assert item["project_evidence"] is True


def test_updated_evidence_register(model):
    summary = model["updated_evidence_register"]["summary"]
    assert summary["d38_field_count"] == 15
    assert summary["d38_auto_resolved"] == 4
    assert summary["d38_candidate"] == 3
    assert summary["d38_source_required"] == 4
    assert summary["d38_expert_required"] == 2
    assert summary["d41_field_count"] == 10
    assert summary["d41_calculated_or_direct"] == 3


def test_gaps_and_candidate(model):
    gaps = model["component_connection_gap_register"]
    ids = {item["gap_id"] for item in gaps["m1_31_d41_gaps"]}
    assert "GAP-D41-HOLE-DIAMETER" in ids
    assert "GAP-D41-MATERIAL-GRADE" in ids
    assessment = model["candidate_assessment"]
    selected = assessment["selected_candidate"]
    assert selected["component_id"] == "FC-S402-D41-PLATES-02"
    assert selected["detail_id"] == "S402-D41"
    assert selected["explicit_dimension_chain"] is True
    assert selected["explicit_hole_positions"] is True
    assert assessment["full_fabrication_supported"] is False
    assert all(not item["full_fabrication_supported"]
               for item in assessment["assessments"])


def test_d41_geometry(model):
    geometry = model["d41_geometry"]
    assert geometry["width"]["value"] == 350
    assert geometry["height"]["value"] == 250
    assert geometry["thickness"]["value"] == "10mm"
    assert geometry["hole_diameter"] is None
    assert len(geometry["hole_centres"]) == 4
    assert [(h["x"], h["y"]) for h in geometry["hole_centres"]] == [
        (170, 40), (320, 40), (170, 210), (320, 210)]
    assert geometry["cleat"]["drawn"] is False
    assert geometry["weld"]["drawn"] is False
    validation = geometry["validation"]
    assert validation["width_sum"] == 350
    assert validation["height_sum"] == 250
    assert validation["holes_inside"] is True
    assert validation["unique_centres"] is True
    assert validation["raster_measurement_used"] is False


def test_drawing_model_and_pdf(model):
    drawing = model["d41_drawing_model"]
    assert drawing["drawing_status"] == \
        "PARTIAL_CONTROLLED_GEOMETRY_DRAFT"
    assert drawing["fabrication_drawing_generated"] is False
    assert drawing["partial_draft_generated"] is True
    assert drawing["engineering_approval"] is False
    assert drawing["fabrication_ready"] is False
    assert drawing["pdf"]["sha256"] == hashlib.sha256(
        PDF_PATH.read_bytes()).hexdigest()
    from pypdf import PdfReader
    reader = PdfReader(str(PDF_PATH))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 1190.551) < 2
    assert abs(float(box.height) - 841.890) < 2
    text = reader.pages[0].extract_text() or ""
    for marker in cgd.pdf_required_text():
        assert marker in text, marker
    for forbidden in ("FABRICATION READY: YES",
                      "ENGINEERING APPROVAL: TRUE",
                      "APPROVED FOR FABRICATION"):
        assert forbidden not in text


def test_determinism():
    first = inv.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    second = inv.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    pdf_a = cgd.render_pdf(first["d41_drawing_model"],
                           str(inv.D41_CROP_PATH))
    pdf_b = cgd.render_pdf(second["d41_drawing_model"],
                           str(inv.D41_CROP_PATH))
    assert pdf_a == pdf_b


def test_verifier_passes():
    report = verifier.verify(MODEL_PATH, PDF_PATH, out_dir=OUT)
    failed = [check for check in report["checks"]
              if check["result"] == "FAIL"]
    assert report["result"] == "PASS", failed[:10]


def test_dashboard_and_visual_evidence():
    html = (OUT / "index.html").read_text(encoding="utf-8")
    for marker in ("AUTO-RESOLVED", "350", "250", "D41", "GATE REFUSED",
                   "NOT A FABRICATION DRAWING", "NOT ENGINEERING APPROVAL",
                   "structural_evidence_investigation"):
        assert marker.lower() in html.lower(), marker
    visual = OUT / "visual_evidence"
    for relative in (
            "source/S402-D41.png", "source/S402_page-13.png",
            "annotated/D41_dimensions_annotated.png",
            "generated/d41_drawing_preview.png",
            "cross_reference_matrix.svg",
            "question_resolution_matrix.svg",
            "candidate_assessment.svg",
            "authority_separation.svg"):
        assert (visual / relative).exists(), relative
    assert len(list((visual / "pages").glob("page-*.png"))) == 13


def test_no_approval_or_invented_geometry(model):
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False
    assert model["d38_readiness"]["outcome"] == "REFUSED"
    assert model["d41_readiness"]["outcome"] == "REFUSED"
    assert model["d41_readiness"]["partial_controlled_draft_allowed"] is True
    assert model["input_chain"]["a007_assy_fabs_ga_used"] is False


def test_forged_promotions_are_rejected(model):
    forged = copy.deepcopy(model)
    for edge in forged["cross_reference_graph"]["edges"]:
        if "SECTION_MATCH" in edge["relationship_type"].upper():
            edge["status"] = "ESTABLISHED"
            break
    assert any("section/proximity promoted" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    for edge in forged["cross_reference_graph"]["edges"]:
        if "PROXIMITY" in edge["relationship_type"].upper():
            edge["status"] = "ESTABLISHED"
            break
    assert any("section/proximity promoted" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["d41_geometry"]["hole_diameter"] = 18
    assert any("hole diameter" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["d41_geometry"]["cleat"]["drawn"] = True
    assert any("cleat geometry" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["d41_geometry"]["weld"]["drawn"] = True
    assert any("weld geometry" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["d41_readiness"]["outcome"] = "PASS"
    assert any("d41_readiness is not REFUSED" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["engineering_approval"] = True
    assert any("model claims approval" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    for item in forged["question_resolution"]["records"]:
        if item["auto_resolved"]:
            item["source_refs"] = []
            break
    assert any("auto-resolved without source" in problem
               for problem in inv.validate_evidence_model(forged))

    forged = copy.deepcopy(model)
    forged["d41_geometry"]["validation"]["width_sum"] = 340
    assert any("geometry validation" in problem
               for problem in inv.validate_evidence_model(forged))
