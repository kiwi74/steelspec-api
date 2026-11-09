"""M1.12B review UI — static and browser-level proofs.

Two independent drawing views (main + right-joint 100 reference), each fitted, centred,
zoomable and pannable. Overlays are off by default. No text is ever drawn on the drawing
canvas: the selected entity is identified by a thin screen-space outline and by the
information panel. Visibility switches independently control extracted overlay layers.
Decisions apply only to the selected entity and are exported with all 583 entities and a
summary.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import subprocess
from pathlib import Path

import pytest

from app.cad_engine import a007_source_geometry as geometry

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
BRAVE = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
EXISTING_PACKAGE = Path("/tmp/m1_12b/review")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def register() -> geometry.GeometryRegister:
    return geometry.extract_left_joint_geometry(SOURCE)


@pytest.fixture(scope="module")
def package(tmp_path_factory, register):
    output = tmp_path_factory.mktemp("review") / "review"
    geometry.write_review_package(register, output, source_pdf=SOURCE)
    return output


def _html(package: Path) -> str:
    return (package / "index.html").read_text(encoding="utf-8")


def _embedded_entities(html_text: str) -> list[dict]:
    match = re.search(r"const ENTITIES = (\[.*?\]);\nconst INITIAL", html_text, re.S)
    assert match, "the embedded ENTITIES payload was not found"
    return json.loads(match.group(1))


def _embedded_initial(html_text: str) -> dict[str, str]:
    match = re.search(r"const INITIAL = (\{.*?\});\nconst BY_ID", html_text, re.S)
    assert match, "the embedded INITIAL payload was not found"
    return json.loads(match.group(1))


# ======================================================================================
# Static interface contract.
# ======================================================================================
def test_both_views_are_clean_by_default(package):
    html_text = _html(package)
    body = html_text.split("<script>")[0]
    for view in ("main", "right"):
        assert 'id="' + view + 'OverlayToggle"' in html_text
        assert re.search(
            r'<input type="checkbox" id="' + view + 'OverlayToggle">', html_text), view
        assert '<div class="overlay-layer" id="' + view + 'Overlays"></div>' in html_text
        assert 'id="' + view + 'Viewport"' in html_text
        assert 'id="' + view + 'Stage"' in html_text
        assert 'id="' + view + 'Image"' in html_text
    # No static overlay boxes or labels: overlays are created only after selection/opt-in.
    assert 'class="box' not in body
    assert 'class="tag' not in body


def test_the_crops_are_the_corrected_boxes(package):
    html_text = _html(package)
    assert "const LEFT_CROP = [20.0, 200.0, 520.0, 550.0]" in html_text
    assert "const RIGHT_CROP = [520.0, 190.0, 645.0, 480.0]" in html_text
    assert 'id="mainCropLabel"' in html_text and 'id="rightCropLabel"' in html_text
    assert 'id="mainCoord"' in html_text and 'id="rightCoord"' in html_text


def test_all_583_entities_are_embedded_with_their_classifications(package, register):
    entities = _embedded_entities(_html(package))
    assert len(entities) == len(register.entities) == 583
    assert [entity["entity_id"] for entity in entities] == [
        entity.entity_id for entity in register.entities]
    assert [entity["classification"] for entity in entities] == [
        entity.classification for entity in register.entities]
    initial = _embedded_initial(_html(package))
    assert len(initial) == 583
    assert set(initial.values()) == {geometry.REVIEW_PENDING}


def test_required_category_filters_are_present(package):
    html_text = _html(package)
    required = (
        "Horizontal & vertical member outlines",
        "Flange / web line candidates",
        "Plate outlines",
        "Hole / bolt-mark candidates",
        "Weld leaders",
        "Section lines & arrows",
        "Dimension lines",
        "Detail circles",
        "Small filled marks",
        "Unclassified paths",
        "Inferred associations",
        "Human-review issues",
    )
    for label in required:
        assert label in html_text, label
    for key in ("member_outline", "flange_web", "plate", "hole", "weld", "section",
                "dimension", "detail_circle", "small_mark", "unclassified",
                "association", "human"):
        assert 'key:"' + key + '"' in html_text, key


def test_independent_overlay_visibility_controls_are_present(package):
    html_text = _html(package)
    required = (
        "Member outlines",
        "Plate outlines",
        "Centre / hidden lines",
        "Dimensions",
        "Leaders & annotations",
        "Text observations",
        "Candidate geometry",
    )
    for label in required:
        assert label in html_text, label
    for key in ("member", "plate", "hidden_centre", "dimension", "leaders", "text",
                "candidate"):
        assert 'key:"' + key + '"' in html_text, key
    assert "overlayEligible" in html_text
    assert "hasDash" in html_text
    assert 'data-vis=' in html_text


def test_zoom_pan_fit_reset_and_selection_controls_are_wired(package):
    html_text = _html(package)
    for view in ("main", "right"):
        for control in ("ZoomIn", "ZoomOut", "Fit", "Reset", "OverlayToggle"):
            assert 'id="' + view + control + '"' in html_text, view + control
    assert "function fitView(" in html_text
    assert "function zoomView(" in html_text
    assert "function updateCoord(" in html_text
    assert '"wheel"' in html_text and '"pointerdown"' in html_text
    assert "s.tx" in html_text and "s.ty" in html_text
    assert "function selectEntity(" in html_text
    assert "function setDecision(" in html_text
    assert "if (!state.selected) return;" in html_text
    assert "d[state.selected] = value" in html_text
    for decision in ("ACCEPT", "REJECT", "UNCERTAIN", "PENDING"):
        assert 'data-decision="' + decision + '"' in html_text
    assert "MAX_OVERLAYS" in html_text
    body = html_text.split("<script>")[0]
    assert 'class="tag"' not in body
    assert 'box.className = "box" + (selected ? " selected" : "")' in html_text


def test_export_contract_includes_every_entity_and_a_summary(package):
    html_text = _html(package)
    assert "function buildDecisionsPayload()" in html_text
    assert "function downloadDecisions()" in html_text
    assert "a007-left-joint-review-decisions-v3" in html_text
    for key in ("total", "reviewed", "pending", "accepted", "rejected", "uncertain"):
        assert key + ":" in html_text or '"' + key + '"' in html_text
    assert "for (const e of ENTITIES) out.decisions[e.entity_id] = statusOf(e.entity_id);" \
        in html_text
    assert "No entity was accepted automatically" in html_text
    assert 'a.download = "decisions.json"' in html_text


def test_the_package_json_files_are_not_rewritten_by_write_review_html(package, register):
    before = {
        name: (package / name).read_bytes()
        for name in ("geometry_register.json", "decisions.template.json")
    }
    geometry.write_review_html(register, package, write_readme=False)
    after = {
        name: (package / name).read_bytes()
        for name in ("geometry_register.json", "decisions.template.json")
    }
    assert before == after
    decisions = json.loads((package / "decisions.template.json").read_text())
    assert len(decisions["decisions"]) == 583
    assert set(decisions["decisions"].values()) == {geometry.REVIEW_PENDING}


@pytest.mark.skipif(not EXISTING_PACKAGE.exists(),
                    reason="the delivered /tmp/m1_12b/review package is absent")
def test_the_delivered_package_keeps_its_register_and_template(register):
    register_json = EXISTING_PACKAGE / "geometry_register.json"
    template_json = EXISTING_PACKAGE / "decisions.template.json"
    assert json.loads(register_json.read_text()) == register.as_mapping()
    template = json.loads(template_json.read_text())
    assert len(template["decisions"]) == 583
    assert set(template["decisions"].values()) == {geometry.REVIEW_PENDING}
    assert not any(path.suffix.lower() == ".pdf" for path in EXISTING_PACKAGE.iterdir())


# ======================================================================================
# Browser-level interaction (headless Brave, optional when the binary is absent).
# ======================================================================================
@pytest.mark.skipif(not BRAVE.exists(), reason="headless Brave is not available")
def test_headless_browser_both_views_filters_decisions_and_visibility(tmp_path, package):
    wrapper = tmp_path / "browser_test.html"
    iframe_src = (package / "index.html").as_uri()
    wrapper.write_text("""<!doctype html><html><head><meta charset="utf-8"></head><body>
<iframe id="f" src="__IFRAME__" width="1500" height="950"></iframe>
<pre id="out">PENDING</pre>
<script>
const f=document.getElementById('f');
function run(){
  const r={};
  try{
    const w=f.contentWindow; const ev=s=>w.eval(s);
    const mk=ev("ENTITIES.find(e=>e.label==='TEXT_MK').entity_id");
    const hundred=ev("ENTITIES.find(e=>e.label==='TEXT_100_RIGHT_JOINT').entity_id");
    r.mk=mk;
    ev("try{localStorage.removeItem(STORE);}catch(e){}; MEMORY={}; render();");
    r.entityCount=ev("ENTITIES.length");
    r.initialCounts=ev("counts()");
    r.initialMainOverlays=ev("document.querySelectorAll('#mainOverlays .box').length");
    r.initialRightOverlays=ev("document.querySelectorAll('#rightOverlays .box').length");
    r.initialDecision=ev("statusOf('"+mk+"')");
    ev("selectEntity('"+mk+"')");
    r.selected=ev("state.selected");
    r.mainSelected=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    r.mainTags=ev("document.querySelectorAll('#mainOverlays .tag').length");
    r.mainOther=ev("document.querySelectorAll('#mainOverlays .box:not(.selected)').length");
    r.rightSelectedForMK=ev("document.querySelectorAll('#rightOverlays .box.selected').length");
    ev("selectEntity('"+hundred+"')");
    r.rightSelected=ev("document.querySelectorAll('#rightOverlays .box.selected').length");
    r.rightTags=ev("document.querySelectorAll('#rightOverlays .tag').length");
    r.mainSelectedFor100=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    ev("selectEntity('"+mk+"')");
    ev("setDecision('ACCEPT')"); r.afterAccept=ev("statusOf('"+mk+"')");
    r.otherPending=ev("statusOf('A007-P7-PATH-0013')");
    ev("selectEntity('A007-P7-PATH-0013')"); r.otherBefore=ev("statusOf('A007-P7-PATH-0013')");
    ev("selectEntity('"+mk+"')"); r.afterNav=ev("statusOf('"+mk+"')");
    ev("setDecision('UNCERTAIN')"); r.afterUncertain=ev("statusOf('"+mk+"')");
    ev("setDecision('REJECT')"); r.afterReject=ev("statusOf('"+mk+"')");
    ev("state.filters=new Set(['hole']); render();");
    r.holeRows=ev("document.querySelectorAll('#list .row').length");
    r.holeCategories=ev("Array.from(document.querySelectorAll('#list .row')).every(x=>x.textContent.includes('HOLE_OR_BOLT'))");
    ev("state.filters=new Set(CATEGORIES.map(c=>c.key)); render();");
    ev("fitView(VIEWS.main)"); const m0=ev("VIEWS.main.state.scale"); ev("zoomView(VIEWS.main,1.25)");
    r.mainZoom=ev("VIEWS.main.state.scale")>m0;
    ev("fitView(VIEWS.right)"); const r0=ev("VIEWS.right.state.scale"); ev("zoomView(VIEWS.right,1.25)");
    r.rightZoom=ev("VIEWS.right.state.scale")>r0;
    ev("fitView(VIEWS.main)");
    const mtx=ev("VIEWS.main.state.tx"), mty=ev("VIEWS.main.state.ty");
    ev("const vp=document.getElementById('mainViewport'); vp.setPointerCapture=()=>{}; vp.releasePointerCapture=()=>{}; vp.dispatchEvent(new PointerEvent('pointerdown',{clientX:200,clientY:150,pointerId:7,bubbles:true})); vp.dispatchEvent(new PointerEvent('pointermove',{clientX:240,clientY:170,pointerId:7,bubbles:true})); vp.dispatchEvent(new PointerEvent('pointerup',{clientX:240,clientY:170,pointerId:7,bubbles:true}));");
    r.mainPan=ev("VIEWS.main.state.tx")===(mtx+40) && ev("VIEWS.main.state.ty")===(mty+20);
    ev("fitView(VIEWS.right)");
    const rtx=ev("VIEWS.right.state.tx"), rty=ev("VIEWS.right.state.ty");
    ev("const vp=document.getElementById('rightViewport'); vp.setPointerCapture=()=>{}; vp.releasePointerCapture=()=>{}; vp.dispatchEvent(new PointerEvent('pointerdown',{clientX:120,clientY:100,pointerId:8,bubbles:true})); vp.dispatchEvent(new PointerEvent('pointermove',{clientX:160,clientY:120,pointerId:8,bubbles:true})); vp.dispatchEvent(new PointerEvent('pointerup',{clientX:160,clientY:120,pointerId:8,bubbles:true}));");
    r.rightPan=ev("VIEWS.right.state.tx")===(rtx+40) && ev("VIEWS.right.state.ty")===(rty+20);
    ev("clearSelection(); VIEWS.main.state.overlays=true; state.visibility=new Set(VISIBILITY.map(v=>v.key)); renderOverlays();");
    r.candidateBoxesOn=ev("document.querySelectorAll('#mainOverlays .box[data-classification=CANDIDATE_GEOMETRY]').length");
    ev("state.visibility.delete('candidate'); renderOverlays();");
    r.candidateBoxesOff=ev("document.querySelectorAll('#mainOverlays .box[data-classification=CANDIDATE_GEOMETRY]').length");
    ev("state.visibility=new Set(VISIBILITY.map(v=>v.key)); VIEWS.main.state.overlays=false; renderOverlays();");
    const payload=ev("buildDecisionsPayload()");
    r.payloadDecisions=Object.keys(payload.decisions).length;
    r.payloadSummary=payload.summary;
    r.payloadDecision=payload.decisions[mk];
    r.autoAccepted=Object.entries(payload.decisions).filter(([k,v])=>v==='ACCEPT'&&k!==mk).length;
  }catch(e){r.error=String(e)+' '+(e.stack||'');}
  document.getElementById('out').textContent=JSON.stringify(r,null,2);
}
f.onload=()=>setTimeout(run,400);
setTimeout(()=>{ if(document.getElementById('out').textContent==='PENDING'){ try{run()}catch(e){} } },1800);
</script></body></html>
""".replace("__IFRAME__", iframe_src), encoding="utf-8")
    result = subprocess.run(
        [str(BRAVE), "--headless", "--disable-gpu", "--no-sandbox",
         "--allow-file-access-from-files", "--virtual-time-budget=6000",
         "--dump-dom", wrapper.as_uri()],
        capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.S)
    assert match, result.stdout[:500]
    results = json.loads(html_lib.unescape(match.group(1)))
    assert "error" not in results, results["error"]
    assert results["entityCount"] == 583
    assert results["initialCounts"] == {
        "total": 583, "pending": 583, "accepted": 0, "rejected": 0,
        "uncertain": 0, "reviewed": 0}
    assert results["initialMainOverlays"] == 0
    assert results["initialRightOverlays"] == 0
    assert results["initialDecision"] == "PENDING"
    assert results["selected"] == results["mk"]
    assert results["mainSelected"] == 1
    # The canvas never carries an entity label; the information panel identifies it.
    assert results["mainTags"] == 0
    assert results["mainOther"] == 0
    assert results["rightSelectedForMK"] == 0
    assert results["rightSelected"] == 1
    assert results["rightTags"] == 0
    assert results["mainSelectedFor100"] == 0
    assert results["afterAccept"] == "ACCEPT"
    assert results["otherPending"] == "PENDING"
    assert results["otherBefore"] == "PENDING"
    assert results["afterNav"] == "ACCEPT"
    assert results["afterUncertain"] == "UNCERTAIN"
    assert results["afterReject"] == "REJECT"
    assert results["holeRows"] == 15
    assert results["holeCategories"] is True
    assert results["mainZoom"] is True
    assert results["rightZoom"] is True
    assert results["mainPan"] is True
    assert results["rightPan"] is True
    assert results["candidateBoxesOn"] > 0
    assert results["candidateBoxesOff"] == 0
    assert results["payloadDecisions"] == 583
    assert results["payloadSummary"] == {
        "total": 583, "reviewed": 1, "pending": 582,
        "accepted": 0, "rejected": 1, "uncertain": 0}
    assert results["payloadDecision"] == "REJECT"
    assert results["autoAccepted"] == 0
