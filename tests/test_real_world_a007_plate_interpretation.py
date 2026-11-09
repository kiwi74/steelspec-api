"""M1.12B — reviewed physical-plate evidence layer for the A007 left joint.

WHAT THIS PROVES
================
The original geometry register is untouched. A separate interpretation layer cites the
eight original plate entities (and only them), preserves their original
SECTION_LINE_CANDIDATE classifications, excludes the two actual B-B arrows, records the
main elevation and SECTION B-B as corroborating views, and records SECTION A-A as a
comparative control. The feature is a PHYSICAL_PLATE at HIGH confidence; gusset /
connection plate is PROBABLE but not confirmed; PL027 is a LOW-CONFIDENCE CONDITIONAL
material-list candidate only. No plate mark, thickness, dimension, weld specification or
mating member is assigned. No geometry is constructed or closed.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import subprocess
from pathlib import Path

import pytest

from app.cad_engine import a007_plate_interpretation as plate
from app.cad_engine import a007_source_geometry as geometry

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
BRAVE = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def register() -> geometry.GeometryRegister:
    return geometry.extract_left_joint_geometry(SOURCE)


@pytest.fixture(scope="module")
def interpretation(register):
    return plate.build_plate_interpretation(register, source_pdf=SOURCE)


@pytest.fixture(scope="module")
def package(tmp_path_factory, register):
    output = tmp_path_factory.mktemp("plate_interpretation") / "review"
    geometry.write_review_package(register, output, source_pdf=SOURCE)
    return output


def _mapping(interpretation) -> dict:
    return interpretation.as_mapping()


def _embedded_plate(html_text: str) -> dict:
    match = re.search(r"const PLATE = (\{.*?\});\nconst STORE", html_text, re.S)
    assert match, "the embedded PLATE payload was not found"
    return json.loads(match.group(1))


# ======================================================================================
# 1. Register preservation and exact entity membership.
# ======================================================================================
def test_register_is_byte_identical_before_and_after(register, interpretation):
    before = register.canonical_json()
    # Rebuild the separate layer against the same register; it must not mutate it.
    plate.build_plate_interpretation(register, source_pdf=SOURCE)
    after = register.canonical_json()
    assert before == after
    mapping = _mapping(interpretation)
    assert mapping["register_unchanged"] is True
    assert mapping["register_fingerprint"] == register.fingerprint
    assert mapping["source"]["register_fingerprint"] == register.fingerprint
    assert len(register.entities) == 583
    assert register.all_pending is True


def test_every_original_entity_id_is_retained(register, interpretation):
    ids = [entity.entity_id for entity in register.entities]
    assert len(ids) == len(set(ids)) == 583
    assert set(_mapping(interpretation)["plate_geometry"]["entity_ids"]) <= set(ids)
    # The interpretation only references existing entities; it adds none.
    referenced = set()
    geometry_part = _mapping(interpretation)["plate_geometry"]
    referenced.update(geometry_part["entity_ids"])
    referenced.update(geometry_part["associated_mark_entity_ids"])
    referenced.update(item["entity_id"]
                      for item in geometry_part["partially_contributing_entities"])
    referenced.update(_mapping(interpretation)["excluded_from_plate"][
        "section_arrow_entity_ids"])
    referenced.update(_mapping(interpretation)["excluded_from_plate"][
        "unrelated_entity_ids"])
    assert referenced <= set(ids)
    assert len(ids) == 583


def test_exact_plate_entities_and_original_classifications(register, interpretation):
    mapping = _mapping(interpretation)
    expected = (
        "A007-P7-PATH-0034", "A007-P7-PATH-0036", "A007-P7-PATH-0037",
        "A007-P7-PATH-0038", "A007-P7-PATH-0039", "A007-P7-PATH-0040",
        "A007-P7-PATH-0041", "A007-P7-PATH-0042",
    )
    assert tuple(mapping["plate_geometry"]["entity_ids"]) == expected
    by_id = {entity.entity_id: entity for entity in register.entities}
    for item in mapping["plate_geometry"]["entities"]:
        entity = by_id[item["entity_id"]]
        assert item["original_classification"] == entity.classification
        assert item["original_classification"] == "CANDIDATE_GEOMETRY"
        assert item["original_candidate_type"] == "SECTION_LINE_CANDIDATE"
        assert item["operator_ranges"]
        assert item["display_bbox_pt"] and item["content_bbox_pt"]
        # The register itself still carries the original label.
        assert entity.candidate_type == "SECTION_LINE_CANDIDATE"
    assert all(item["original_candidate_type"] == "SECTION_LINE_CANDIDATE"
               for item in mapping["plate_geometry"]["entities"])


def test_actual_section_arrows_are_excluded_not_absorbed(interpretation):
    mapping = _mapping(interpretation)
    plate_ids = set(mapping["plate_geometry"]["entity_ids"])
    arrow_ids = set(mapping["excluded_from_plate"]["section_arrow_entity_ids"])
    assert arrow_ids == {"A007-P7-PATH-0180", "A007-P7-PATH-0184"}
    assert plate_ids.isdisjoint(arrow_ids)
    assert set(mapping["plate_geometry"]["associated_mark_entity_ids"]).isdisjoint(
        plate_ids)
    for item in mapping["excluded_from_plate"]["section_arrow_entities"]:
        assert item["original_candidate_type"] == "SECTION_ARROW_CANDIDATE"
        assert "actual SECTION B-B arrowhead" in item["role"]
    partial_ids = {item["entity_id"]
                   for item in mapping["plate_geometry"]["partially_contributing_entities"]}
    assert partial_ids == {"A007-P7-PATH-0035", "A007-P7-PATH-0043"}
    assert partial_ids.isdisjoint(plate_ids)


def test_all_section_arrow_candidates_are_accounted_for(register, interpretation):
    mapping = _mapping(interpretation)
    plate_ids = set(mapping["plate_geometry"]["entity_ids"])
    all_ids = mapping["excluded_from_plate"]["all_section_arrow_candidate_entity_ids"]
    actual = mapping["excluded_from_plate"]["section_arrow_entity_ids"]
    others = mapping["excluded_from_plate"]["other_section_arrow_candidates"]
    assert len(all_ids) == 15
    assert len(actual) == 2
    assert len(others) == 13
    assert set(all_ids) == set(actual) | {item["entity_id"] for item in others}
    assert plate_ids.isdisjoint(set(all_ids))
    by_id = {entity.entity_id: entity for entity in register.entities}
    for item in others:
        assert by_id[item["entity_id"]].candidate_type == "SECTION_ARROW_CANDIDATE"
        assert item["original_candidate_type"] == "SECTION_ARROW_CANDIDATE"
    associated = set(mapping["plate_geometry"]["associated_mark_entity_ids"])
    assert associated <= {item["entity_id"] for item in others}


def test_partial_micro_clusters_never_claim_the_whole_entity(interpretation):
    mapping = _mapping(interpretation)
    partial = {item["entity_id"]: item for item in
               mapping["plate_geometry"]["partially_contributing_entities"]}
    assert partial["A007-P7-PATH-0035"]["contributing_operator_ranges"] == [
        [7177, 7179], [7183, 7185], [7189, 7191]]
    assert partial["A007-P7-PATH-0043"]["contributing_operator_ranges"] == [[7210, 7212]]
    for item in partial.values():
        assert "not wholly plate" in item["role"]
        entire = [tuple(pair) for pair in item["entire_entity_operator_ranges"]]
        for pair in item["contributing_operator_ranges"]:
            assert tuple(pair) in entire


# ======================================================================================
# 2. Views and provenance.
# ======================================================================================
def test_main_elevation_and_section_bb_are_corroborating_views(interpretation):
    mapping = _mapping(interpretation)
    views = {view["view"]: view for view in mapping["corroborating_views"]}
    assert set(views) == {"MAIN_ELEVATION", "SECTION_B_B"}
    main = views["MAIN_ELEVATION"]
    assert main["display_bbox_pt"] == [84.48, 268.32, 94.8, 285.36]
    assert main["content_bbox_pt"] == [268.32, 84.48, 285.36, 94.8]
    assert main["entity_ids"] == mapping["plate_geometry"]["entity_ids"]
    bb = views["SECTION_B_B"]
    assert bb["title_text"] == "SECTION B-B"
    assert bb["title_display_bbox_pt"] == [679.44, 221.76, 726.96, 228.96]
    assert bb["display_bbox_pt"] == [687.12, 144.48, 702.24, 169.2]
    assert [432, 434] in bb["operator_ranges"]
    assert bb["entity_ids"] == []
    assert bb["plate_present"] is True
    for view in views.values():
        assert view["source_pdf_sha256"] == plate.SOURCE_PDF_SHA256
        assert view["page_number"] == 7
        assert view["operator_ranges"]
        assert view["display_bbox_pt"] is not None


def test_section_aa_is_a_comparative_control(interpretation):
    control = _mapping(interpretation)["control_view"]
    assert control["view"] == "SECTION_A_A"
    assert control["title_text"] == "SECTION A-A"
    assert control["title_display_bbox_pt"] == [687.6, 379.44, 735.12, 386.64]
    assert control["plate_present"] is False
    assert control["entity_ids"] == []
    assert any("no angled plate" in note for note in control["notes"])


def test_source_evidence_is_reverified(interpretation):
    mapping = _mapping(interpretation)
    assert mapping["source_verified"] is True
    assert any("SHA-256" in check for check in mapping["source_checks"])
    assert any("SECTION B-B title bbox verified" in check
               for check in mapping["source_checks"])
    assert any("SECTION A-A title bbox verified" in check
               for check in mapping["source_checks"])
    assert any("B-B plate operator ranges verified" in check
               for check in mapping["source_checks"])
    assert any("no B-B plate operator range" in check
               for check in mapping["source_checks"])


def test_every_interpretation_item_is_traceable(interpretation):
    mapping = _mapping(interpretation)
    source = mapping["source"]
    assert source["source_pdf_sha256"] == plate.SOURCE_PDF_SHA256
    assert source["page_number"] == 7
    assert source["content_stream_sha256"]
    assert source["register_fingerprint"]
    assert "read-only vector inspection" in source["investigation"]
    for item in mapping["plate_geometry"]["entities"]:
        assert item["entity_id"].startswith("A007-P7-")
        assert item["operator_ranges"]
        assert item["display_bbox_pt"]
        assert item["content_bbox_pt"]
        assert item["original_classification"]
    for item in mapping["excluded_from_plate"]["section_arrow_entities"]:
        assert item["operator_ranges"] and item["display_bbox_pt"]
    assert mapping["no_geometry_constructed"] is True
    assert mapping["plate_geometry"]["no_geometry_constructed"] is True


# ======================================================================================
# 3. Classification, functional interpretation and unresolved properties.
# ======================================================================================
def test_classification_and_functional_interpretation(interpretation):
    mapping = _mapping(interpretation)
    physical = mapping["physical_classification"]
    assert physical["value"] == "PHYSICAL_PLATE"
    assert physical["confidence"] == "HIGH"
    assert physical["basis"]
    assert set(mapping["plate_geometry"]["entity_ids"]) <= set(
        physical["evidence_refs"])
    assert "MAIN_ELEVATION" in physical["evidence_refs"]
    assert "SECTION_B_B" in physical["evidence_refs"]
    assert "SECTION_A_A" in physical["evidence_refs"]
    functional = mapping["functional_interpretation"]
    assert functional["value"] == "PROBABLE_GUSSET_OR_CONNECTION_PLATE"
    assert functional["status"] == "PROBABLE_NOT_CONFIRMED"
    assert functional["evidence_refs"]
    assert "not a confirmed" in functional["note"] or "does not label" in functional["note"]
    candidate = mapping["material_list_candidate"]
    assert candidate["mark"] == "PL027"
    assert candidate["description"] == "180X6FL"
    assert candidate["qty"] == 1
    assert candidate["status"] == "LOW_CONFIDENCE_CONDITIONAL_ONLY"
    assert candidate["confirmed"] is False
    assert "MATERIAL_LIST_PL027" in candidate["evidence_refs"]


def test_plate_layer_has_no_drawing_or_readiness_dependency():
    source = Path(plate.__file__).read_text(encoding="utf-8")
    for forbidden in ("cadquery", "app.drawing_generator", "app.cad_engine.sections",
                      "app.cad_engine.plate_outline", "app.cad_engine.hole_layout"):
        assert forbidden not in source, forbidden
    assert "engineering_approved" not in source
    assert "fabrication_ready" not in source


def test_no_unsupported_plate_mark_thickness_or_dimensions(interpretation):
    mapping = _mapping(interpretation)
    unresolved = " ".join(mapping["unresolved"]).lower()
    for required in ("exact plate mark", "plate thickness", "plate dimensions",
                     "weld specification", "mating-member identity"):
        assert required in unresolved
    candidate = mapping["material_list_candidate"]
    assert candidate["confirmed"] is False
    assert "stock_length_mm" in candidate  # stock length, not a plate dimension claim
    assert "plate_thickness_mm" not in mapping
    assert "plate_dimensions_mm" not in mapping
    assert "plate_mark" not in mapping
    assert "weld_specification" not in mapping
    assert "mating_member" not in mapping
    assert mapping["plate_geometry"]["no_geometry_constructed"] is True
    assert "no plate edge is added" in mapping["plate_geometry"]["note"].lower()


# ======================================================================================
# 4. Package: register/template bytes, files and embedded payload.
# ======================================================================================
def test_register_and_template_bytes_are_not_rewritten(register, package):
    names = ("geometry_register.json", "decisions.template.json")
    before = {name: (package / name).read_bytes() for name in names}
    plate_int = plate.build_plate_interpretation(register, source_pdf=SOURCE)
    geometry.write_review_html(register, package, write_readme=False,
                               plate_interpretation=plate_int)
    after = {name: (package / name).read_bytes() for name in names}
    assert before == after
    assert json.loads(after["geometry_register.json"]) == register.as_mapping()
    template = json.loads(after["decisions.template.json"])
    assert len(template["decisions"]) == 583
    assert set(template["decisions"].values()) == {geometry.REVIEW_PENDING}


def test_package_has_plate_evidence_files_and_payload(register, package):
    assert (package / "plate_interpretation.json").exists()
    for name in ("plate_main.png", "section_bb.png", "section_aa.png"):
        assert (package / name).exists(), name
    payload = json.loads((package / "plate_interpretation.json").read_text())
    assert payload["feature_id"] == plate.FEATURE_ID
    assert payload["register_fingerprint"] == register.fingerprint
    assert payload["register_unchanged"] is True
    assert payload["source_verified"] is True
    assert not any(path.suffix.lower() == ".pdf" for path in package.iterdir())
    html_text = (package / "index.html").read_text(encoding="utf-8")
    embedded = _embedded_plate(html_text)
    assert embedded == payload
    for text in ("PLATE EVIDENCE", "PLATE EVIDENCE · 032X / 006X LEFT JOINT",
                 "PHYSICAL_PLATE", "PROBABLE_GUSSET_OR_CONNECTION_PLATE",
                 "PROBABLE_NOT_CONFIRMED", "PL027", "LOW_CONFIDENCE_CONDITIONAL_ONLY",
                 "Highlight plate source bounds",
                 "no geometry is invented or closed", "SECTION B-B", "SECTION A-A",
                 "PATH-0180", "PATH-0184", "exact plate mark", "plate thickness",
                 "No entity is accepted automatically"):
        assert text in html_text, text
    # Original classifications are still visible in the embedded register payload.
    assert "SECTION_LINE_CANDIDATE" in html_text
    assert "SECTION_ARROW_CANDIDATE" in html_text


def test_a_second_package_run_preserves_register_and_template_bytes(register, package, tmp_path):
    second = tmp_path / "second"
    geometry.write_review_package(register, second, source_pdf=SOURCE)
    for name in ("geometry_register.json", "decisions.template.json"):
        assert (package / name).read_bytes() == (second / name).read_bytes(), name
    assert (second / "plate_interpretation.json").exists()


# ======================================================================================
# 5. Browser: panel, images and plate-only highlighting.
# ======================================================================================
@pytest.mark.skipif(not BRAVE.exists(), reason="headless Brave is not available")
def test_headless_browser_plate_panel_and_highlight(tmp_path, package):
    wrapper = tmp_path / "plate_panel.html"
    iframe_src = (package / "index.html").as_uri()
    wrapper.write_text("""<!doctype html><html><head><meta charset="utf-8"></head><body>
<iframe id="f" src="__IFRAME__" width="1500" height="1100"></iframe>
<pre id="out">PENDING</pre>
<script>
const f=document.getElementById('f');
function run(){
  const r={};
  try{
    const w=f.contentWindow; const ev=s=>w.eval(s);
    ev("try{localStorage.removeItem(STORE);localStorage.removeItem(GROUP_STORE);}catch(e){}; MEMORY={}; GROUP_MEMORY={}; render();");
    r.featureId=ev("PLATE.feature_id");
    r.plateIds=ev("PLATE.plate_geometry.entity_ids");
    r.arrowIds=ev("PLATE.excluded_from_plate.section_arrow_entity_ids");
    r.noGeometry=ev("PLATE.no_geometry_constructed");
    r.panelExists=ev("!!document.getElementById('plateEvidence')");
    r.panelText=ev("document.getElementById('plateEvidence').textContent");
    r.badges=ev("document.getElementById('plateBadges').textContent");
    r.entityButtons=ev("document.querySelectorAll('[data-plate-entity]').length");
    r.imageOk=ev("Array.from(document.querySelectorAll('#plateEvidence img')).every(i=>i.complete&&i.naturalWidth>0)");
    r.imageCount=ev("document.querySelectorAll('#plateEvidence img').length");
    ev("clearSelection(); state.plateHighlight=true; renderOverlays();");
    r.highlightState=ev("state.plateHighlight");
    r.highlightBoxes=ev("document.querySelectorAll('#mainOverlays .box').length");
    r.highlightIds=ev("Array.from(document.querySelectorAll('#mainOverlays .box')).map(b=>b.dataset.id)");
    r.highlightText=ev("document.getElementById('mainOverlays').textContent");
    r.highlightHint=ev("document.getElementById('mainHint').textContent");
    r.noArrowBoxes=ev("Array.from(document.querySelectorAll('#mainOverlays .box')).every(b=>!PLATE.excluded_from_plate.section_arrow_entity_ids.includes(b.dataset.id))");
    ev("state.plateHighlight=false; renderOverlays();");
    r.clearedBoxes=ev("document.querySelectorAll('#mainOverlays .box').length");
    ev("selectEntity('A007-P7-PATH-0039')");
    r.selected=ev("state.selected");
    r.selectedPanel=ev("document.getElementById('selectedDetails').textContent");
    r.selectedBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    const payload=ev("buildDecisionsPayload()");
    r.payloadDecisions=Object.keys(payload.decisions).length;
    r.allPending=Object.values(payload.decisions).every(v=>v==='PENDING');
    r.counts=ev("counts()");
  }catch(e){r.error=String(e)+' '+(e.stack||'');}
  document.getElementById('out').textContent=JSON.stringify(r,null,2);
}
f.onload=()=>setTimeout(run,500);
setTimeout(()=>{ if(document.getElementById('out').textContent==='PENDING'){ try{run()}catch(e){} } },2400);
</script></body></html>
""".replace("__IFRAME__", iframe_src), encoding="utf-8")
    result = subprocess.run(
        [str(BRAVE), "--headless", "--disable-gpu", "--no-sandbox",
         "--allow-file-access-from-files", "--virtual-time-budget=7000",
         "--dump-dom", wrapper.as_uri()],
        capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.S)
    assert match, result.stdout[:600]
    results = json.loads(html_lib.unescape(match.group(1)))
    assert "error" not in results, results["error"]
    assert results["featureId"] == plate.FEATURE_ID
    assert results["plateIds"] == list(plate.PLATE_ENTITY_IDS)
    assert results["arrowIds"] == ["A007-P7-PATH-0180", "A007-P7-PATH-0184"]
    assert results["noGeometry"] is True
    assert results["panelExists"] is True
    for text in ("PHYSICAL_PLATE", "HIGH", "PROBABLE_GUSSET_OR_CONNECTION_PLATE",
                 "PROBABLE_NOT_CONFIRMED", "PL027", "LOW_CONFIDENCE_CONDITIONAL_ONLY",
                 "exact plate mark", "plate thickness", "SECTION B-B", "SECTION A-A"):
        assert text in results["panelText"], text
    assert results["entityButtons"] == 8
    assert results["imageOk"] is True
    assert results["imageCount"] == 3
    assert results["highlightState"] is True
    assert results["highlightBoxes"] == 8
    assert set(results["highlightIds"]) == set(results["plateIds"])
    assert results["noArrowBoxes"] is True
    assert results["highlightText"] == ""
    assert "plate source-entity bound" in results["highlightHint"]
    assert results["clearedBoxes"] == 0
    assert results["selected"] == "A007-P7-PATH-0039"
    assert "A007-P7-PATH-0039" in results["selectedPanel"]
    assert "SECTION_LINE_CANDIDATE" in results["selectedPanel"]
    assert results["selectedBoxes"] == 1
    assert results["payloadDecisions"] == 583
    assert results["allPending"] is True
    assert results["counts"] == {
        "total": 583, "pending": 583, "accepted": 0, "rejected": 0,
        "uncertain": 0, "reviewed": 0}
