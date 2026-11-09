"""M1.28 — tests for the controlled fabrication drawing prototype.

Run:
    .venv/bin/python -m pytest \
        tests/test_real_world_controlled_fabrication_drawing.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine import controlled_fabrication_drawing as cfd
from app.cad_engine import controlled_fabrication_drawing_verifier as verifier
from app.drawing_generator import controlled_drawing_pdf as cdp

OUT = Path("/tmp/m1_28")
MODEL_PATH = OUT / "drawing_model.json"
PDF_PATH = OUT / "controlled_partial_draft_S401-D38.pdf"


@pytest.fixture(scope="module")
def model():
    assert MODEL_PATH.exists(), (
        "Build the M1.28 package first: "
        ".venv/bin/python /tmp/m1_28/build_m1_28.py")
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def readiness(model):
    assert (OUT / "readiness_assessment.json").exists()
    return json.loads(
        (OUT / "readiness_assessment.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model27():
    return json.loads(cfd.M1_27_PATH.read_text(encoding="utf-8"))


def test_source_and_input_identity(model):
    assert model["source"]["sha256"] == cfd.EXPECTED_SOURCE_SHA256
    assert model["source"]["identity_verified"] is True
    assert model["source"]["size_bytes"] == cfd.EXPECTED_SOURCE_SIZE
    assert model["source"]["page_count"] == cfd.EXPECTED_PAGE_COUNT
    assert model["input_m1_27"]["sha256"] == cfd.EXPECTED_M1_27["sha256"]
    assert model["input_m1_27"]["fingerprint"] == \
        cfd.EXPECTED_M1_27["fingerprint"]
    assert model["input_chain"]["a007_used_as_generation_input"] is False


def test_prior_artifacts_unchanged():
    for name, path in cfd.PRIOR_PATHS.items():
        assert cfd.sha256_file(path) == \
            cfd.EXPECTED_PRIOR_SHA256[name], name


def test_readiness_gate(readiness):
    assert readiness["connection_count"] == 21
    assert readiness["component_count"] == 70
    assert readiness["fabrication_drawing_supported_connections"] == 0
    assert readiness["fabrication_drawing_supported_components"] == 0
    assert readiness["partial_presentation_outline_component_count"] >= 5
    assert readiness["gate"]["fabrication_drawing_allowed"] is False
    assert readiness["gate"]["partial_presentation_draft_allowed"] is True
    assert readiness["gate"]["decision"] == cfd.GATE_REFUSED
    assert len(readiness["gate"]["mandatory_inputs"]) == 12
    selected = readiness["selected_subject"]
    assert selected["component_id"] == cfd.SUBJECT_COMPONENT_ID
    assert selected["fabrication_drawing_supported"] is False
    assert selected["partial_presentation_draft_permitted"] is True


def test_every_connection_is_missing_mandatory_inputs(readiness):
    for connection in readiness["connection_assessments"]:
        assert connection["fabrication_drawing_supported"] is False
        assert connection["missing"]
        assert connection["verdict"] == \
            "REFUSED_INSUFFICIENT_EVIDENCE_FOR_FABRICATION_DRAWING"


def test_selected_subject_and_plate_designation(model):
    subject = model["subject"]
    assert subject["component_id"] == cfd.SUBJECT_COMPONENT_ID
    assert subject["detail_id"] == "S401-D38"
    assert subject["connection_id"] == "CONN-018"
    assert subject["member_marks"] == ["B15", "B16", "B17"]
    assert subject["occurrence_binding_status"] == "UNRESOLVED"
    assert subject["structural_location_assigned"] is False
    assert subject["assembly_established"] is False
    assert "250x240x10" in subject["source_text"]
    parsed = cfd.parse_three_dimension_plate(
        subject["designation_text"], "PLATE")
    assert parsed["dimension_1_text"] == "250"
    assert parsed["dimension_2_text"] == "240"
    assert parsed["dimension_3_text"] == "10"
    assert parsed["unit"] is None
    assert parsed["orientation_asserted"] is False
    assert parsed["thickness_asserted"] is False
    assert parsed["fabrication_authority"] is False


def test_drawing_status_refused(model):
    assert model["drawing_status"] == cfd.DRAWING_STATUS_REFUSED
    assert model["draft_status"] == cfd.DRAFT_STATUS_PARTIAL
    assert model["fabrication_drawing_generated"] is False
    assert model["partial_presentation_draft_generated"] is True
    assert model["engineering_approval"] is False
    assert model["fabrication_ready"] is False


def test_one_supported_view_and_dimensions(model):
    views = model["drawing"]["views"]
    assert len(views) == 1
    view = views[0]
    assert view["view_type"] == "PLATE_ELEVATION"
    assert view["status"] == "SUPPORTED_PARTIAL_PRESENTATION"
    assert view["source_dimensions"]["unit"] is None
    assert view["presentation"]["engineering_scale"] is False
    dimensions = view["dimensions"]
    assert [d["value_text"] for d in dimensions] == ["250", "240"]
    assert all(d["unit"] is None for d in dimensions)
    assert all(d["source_type"] == "SOURCE_EXPLICIT_TEXT"
               for d in dimensions)
    assert all(d["fabrication_authority"] is False for d in dimensions)


def test_no_invented_fabrication_geometry(model):
    drawing = model["drawing"]
    kinds = {
        primitive["kind"]
        for view in drawing["views"]
        for primitive in view["primitives"]}
    assert kinds == {"RECT"}
    assert model["accounting"]["holes_drawn"] == 0
    assert model["accounting"]["bolt_symbols_drawn"] == 0
    assert model["accounting"]["weld_symbols_drawn"] == 0
    assert model["accounting"]["material_schedule_rows"] == 0
    refused = {feature["feature"] for feature in drawing["refused_features"]}
    assert {"HOLE_CIRCLES", "BOLT_SYMBOLS", "WELD_SYMBOLS",
            "MEMBER_GEOMETRY", "MATERIAL_SCHEDULE",
            "FABRICATION_MARKS"} <= refused


def test_gaps_cover_missing_inputs(model):
    gaps = model["fabrication_information_gap_register"]["drawing_gaps"]
    assert len(gaps) == 16
    assert all(gap["blocking_fabrication"] is True for gap in gaps)
    assert all(gap["status"] == "OPEN" for gap in gaps)
    assert all(gap["source_m1_27_gap_ids"] for gap in gaps)
    missing = [item["key"] for item in model["evidence"]["missing"]]
    assert len(missing) >= 9
    gap_ids = {gap["gap_id"] for gap in gaps}
    required = {
        "DRW-GAP-D38-001", "DRW-GAP-D38-002", "DRW-GAP-D38-003",
        "DRW-GAP-D38-004", "DRW-GAP-D38-005", "DRW-GAP-D38-006",
        "DRW-GAP-D38-007", "DRW-GAP-D38-008", "DRW-GAP-D38-009",
        "DRW-GAP-D38-010", "DRW-GAP-D38-011", "DRW-GAP-D38-012",
        "DRW-GAP-D38-013", "DRW-GAP-D38-014", "DRW-GAP-D38-015",
        "DRW-GAP-D38-016"}
    assert gap_ids == required


def test_traceability_complete(model):
    traceability = model["traceability"]
    assert len(traceability) == 29
    elements = {entry["drawing_element_id"] for entry in traceability}
    assert "VIEW-001" in elements
    assert "P-VIEW-RECT-001" in elements
    assert "DIM-001" in elements and "DIM-002" in elements
    assert "ANN-001" in elements and "ANN-004" in elements
    assert "TITLE-BLOCK" in elements
    assert all(entry["source_chain"] for entry in traceability)
    assert all(entry["fabrication_authority"] is False
               for entry in traceability)
    for entry in traceability:
        chain = entry["source_chain"]
        assert chain[0]["milestone"] == "M1.27"
        assert chain[0]["fingerprint"] == cfd.EXPECTED_M1_27["fingerprint"]
        assert any(item["milestone"] == "M1.26"
                   and item["record"] == "S401-D38" for item in chain)
        assert any(item["milestone"] == "SOURCE"
                   and item["page"] == 12 for item in chain)


def test_review_is_empty_and_unapproved(model):
    review = model["review"]
    ledger = review["m1_28_ledger"]
    assert ledger["schema"] == cfd.DECISION_SCHEMA
    assert ledger["status"] == "NO_HUMAN_DECISIONS_RECORDED"
    assert ledger["decisions"] == []
    assert review["decision_count"] == 0
    assert review["confirmed_information_count"] == 0
    assert review["engineering_approval"] is False
    assert review["fabrication_ready"] is False
    assert all(target["review_status"] == "PENDING_REVIEW"
               and target["confirmed"] is False
               for target in review["target_index"])


def test_pdf_exists_and_is_refused(model):
    assert PDF_PATH.exists()
    assert model["pdf"]["sha256"] == hashlib.sha256(
        PDF_PATH.read_bytes()).hexdigest()
    assert model["pdf"]["fabrication_drawing"] is False
    from pypdf import PdfReader
    reader = PdfReader(str(PDF_PATH))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 1190.551) < 2
    assert abs(float(box.height) - 841.890) < 2
    text = reader.pages[0].extract_text() or ""
    for marker in cdp.pdf_required_text():
        assert marker in text, marker
    for forbidden in (
            "FABRICATION READY: YES", "ENGINEERING APPROVAL: TRUE",
            "APPROVED FOR FABRICATION", "ISSUED FOR CONSTRUCTION"):
        assert forbidden not in text


def test_determinism():
    first = cfd.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    second = cfd.build_model(generated_at_utc="2026-10-31T00:00:00+00:00")
    assert first["fingerprint"] == second["fingerprint"]
    image = OUT / "visual_evidence" / "source" / "S401-D38.png"
    pdf_a = cdp.render_pdf(first, str(image))
    pdf_b = cdp.render_pdf(second, str(image))
    assert pdf_a == pdf_b


def test_renderer_refuses_invented_hole_geometry(model):
    forged = copy.deepcopy(model)
    forged["drawing"]["views"][0]["primitives"].append({
        "primitive_id": "P-FORGED-HOLE",
        "kind": "CIRCLE",
        "geometry": {"x_mm": 90, "y_mm": 190, "r_mm": 4},
    })
    forged["fingerprint"] = cfd.model_fingerprint(forged)
    image = OUT / "visual_evidence" / "source" / "S401-D38.png"
    with pytest.raises(cfd.DrawingRefusedError):
        cdp.render_pdf(forged, str(image))
    with pytest.raises(cfd.DrawingRefusedError):
        cdp.validate_drawing_model(forged)


def test_renderer_refuses_approval_claim(model):
    forged = copy.deepcopy(model)
    forged["engineering_approval"] = True
    forged["fingerprint"] = cfd.model_fingerprint(forged)
    image = OUT / "visual_evidence" / "source" / "S401-D38.png"
    with pytest.raises(cfd.DrawingRefusedError):
        cdp.render_pdf(forged, str(image))


def test_renderer_refuses_unsupported_view(model):
    forged = copy.deepcopy(model)
    forged["drawing"]["views"][0]["view_type"] = "MEMBER_ELEVATION"
    forged["fingerprint"] = cfd.model_fingerprint(forged)
    image = OUT / "visual_evidence" / "source" / "S401-D38.png"
    with pytest.raises(cfd.DrawingRefusedError):
        cdp.render_pdf(forged, str(image))


def test_verifier_passes():
    report = verifier.verify(MODEL_PATH, PDF_PATH, out_dir=OUT)
    failed = [check for check in report["checks"]
              if check["result"] == "FAIL"]
    assert report["result"] == "PASS", failed[:10]


def test_package_deliverables_and_interface():
    for name in verifier.REQUIRED_DELIVERABLES:
        assert (OUT / name).exists(), name
    html = (OUT / "index.html").read_text(encoding="utf-8")
    for marker in (
            "EXPORT", "ACCEPT", "CORRECT", "REJECT", "DEFER",
            "controlled_fabrication_drawing", "source image",
            "NOT A FABRICATION DRAWING", "NOT ENGINEERING APPROVAL"):
        assert marker.lower() in html.lower(), marker
    visual = OUT / "visual_evidence"
    assert (visual / "source" / "S401-D38.png").exists()
    assert (visual / "generated" / "drawing_preview_page-1.png").exists()
    assert (visual / "generated" / "source_vs_generated.png").exists()
    assert (visual / "readiness_matrix.svg").exists()
    assert (visual / "traceability_graph.svg").exists()


def _synthetic_ledger(model):
    event = {
        "decision_id": "DEC-TEST-001",
        "review_event_id": "REV-TEST-001",
        "target_type": "DRAWING_DIMENSION",
        "target_id": "DIM-001",
        "decision": "CONFIRM",
        "reviewer": "test-reviewer",
        "reviewed_at_utc": "2026-10-31T00:00:00+00:00",
        "reason": "synthetic presentation review only",
        "previous_value": {"value_text": "250"},
        "approved_value": {
            "value_text": "250", "presentation_status": "ACCEPTED"},
        "source_evidence": [{"kind": "TEST", "ref": "synthetic"}],
    }
    ledger = {
        "schema": cfd.DECISION_SCHEMA,
        "version": cfd.DECISION_VERSION,
        "ledger_id": "M1.28-TEST",
        "status": "HUMAN_DECISIONS_RECORDED",
        "decisions": [event],
    }
    ledger["fingerprint"] = cfd.ledger_fingerprint(ledger)
    return ledger


def test_decision_application_preserves_refusal(model):
    ledger = copy.deepcopy(_synthetic_ledger(model))
    assert cfd.validate_decision_ledger(ledger, model) == []
    updated = copy.deepcopy(model)
    cfd.apply_decisions(updated, ledger)
    dimension = updated["drawing"]["views"][0]["dimensions"][0]
    assert dimension["review_status"] == "CONFIRMED"
    assert dimension["confirmed"] is True
    assert dimension["value_text"] == "250"
    assert updated["engineering_approval"] is False
    assert updated["fabrication_ready"] is False
    assert updated["drawing_status"] == cfd.DRAWING_STATUS_REFUSED
    assert updated["review"]["confirmed_information_count"] == 1
    assert updated["review"]["engineering_approval"] is False
    assert updated["review"]["fabrication_ready"] is False


def test_ledger_rejects_value_change_and_approval(model):
    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["approved_value"]["value_text"] = "999"
    ledger["fingerprint"] = cfd.ledger_fingerprint(ledger)
    problems = cfd.validate_decision_ledger(ledger, model)
    assert any("source dimension value" in problem for problem in problems)

    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["engineering_approval"] = True
    ledger["fingerprint"] = cfd.ledger_fingerprint(ledger)
    problems = cfd.validate_decision_ledger(ledger, model)
    assert any("engineering approval" in problem for problem in problems)

    ledger = copy.deepcopy(_synthetic_ledger(model))
    ledger["decisions"][0]["target_id"] = "DIM-NOT-A-TARGET"
    ledger["fingerprint"] = cfd.ledger_fingerprint(ledger)
    problems = cfd.validate_decision_ledger(ledger, model)
    assert any("is not a" in problem for problem in problems)
