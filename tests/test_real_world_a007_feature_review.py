"""M1.12B grouped review workflow — grouping, traceability, decisions and presentation.

WHAT THIS PROVES
================
The existing 583-entity register is partitioned into prioritised candidate features under
recorded rules only. Every feature keeps its member entity IDs; every entity belongs to
exactly one feature; the register, its fingerprint, the template, the classifications, the
source coordinates and the unresolved matters are unchanged.

Individual decisions and explicit group decisions are both exercised in a headless browser:
a group decision applies only to members still PENDING, never overwrites an individual
decision, records what it changed, and resets only those members. No entity is accepted
automatically by selection, rendering or export.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from app.cad_engine import a007_source_geometry as geometry

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
BRAVE = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def register() -> geometry.GeometryRegister:
    return geometry.extract_left_joint_geometry(SOURCE)


@pytest.fixture(scope="module")
def features(register) -> tuple[geometry.ReviewFeature, ...]:
    return geometry.build_review_features(register)


@pytest.fixture(scope="module")
def package(tmp_path_factory, register):
    output = tmp_path_factory.mktemp("feature_review") / "review"
    geometry.write_review_package(register, output, source_pdf=SOURCE)
    return output


def _html(package: Path) -> str:
    return (package / "index.html").read_text(encoding="utf-8")


def _embedded_features(html_text: str) -> list[dict]:
    match = re.search(r"const FEATURES = (\[.*?\]);\nconst FEATURE_BY_ID", html_text, re.S)
    assert match, "the embedded FEATURES payload was not found"
    return json.loads(match.group(1))


# ======================================================================================
# 1. Exact partition and traceability.
# ======================================================================================
def test_every_entity_belongs_to_exactly_one_feature(register, features):
    member_ids = [entity_id for feature in features for entity_id in feature.entity_ids]
    assert len(member_ids) == len(set(member_ids)) == len(register.entities) == 583
    assert set(member_ids) == {entity.entity_id for entity in register.entities}
    mapping = geometry.feature_groups_mapping(register)
    assert mapping["summary"]["unassigned_entities"] == 0
    assert mapping["entity_index"] == {
        entity_id: feature.feature_id
        for feature in features for entity_id in feature.entity_ids}
    assert len(mapping["entity_index"]) == 583


def test_every_feature_keeps_its_original_entity_ids(register, features):
    by_id = {entity.entity_id: entity for entity in register.entities}
    for feature in features:
        assert feature.entity_ids, feature.feature_id
        for entity_id in feature.entity_ids:
            assert entity_id in by_id
            assert entity_id.startswith("A007-P7-")
        for entity_id in feature.linked_entity_ids:
            assert entity_id in by_id
            assert entity_id not in feature.entity_ids
        # A linked entity is never silently absorbed: it still has its own feature.
        owner = {entity_id: item.feature_id
                 for item in features for entity_id in item.entity_ids}
        assert owner[feature.entity_ids[0]] == feature.feature_id


def test_feature_ids_and_titles_are_deterministic(register):
    first = geometry.build_review_features(register)
    second = geometry.build_review_features(register)
    assert [item.as_mapping() for item in first] == [item.as_mapping() for item in second]
    assert [item.feature_id for item in first] == [
        f"A007-P7-FEAT-{index:04d}" for index in range(1, len(first) + 1)]


# ======================================================================================
# 2. Priority order, the 11 human-review items and what needs review.
# ======================================================================================
def test_the_eleven_human_review_items_come_first(register, features):
    human = [feature for feature in features if feature.priority == 1]
    assert len(human) == 11
    assert {feature.feature_type for feature in human} == {
        geometry.FEATURE_HUMAN_ISSUE, geometry.FEATURE_HUMAN_ASSOCIATION}
    assert features[:11] == tuple(human)
    issues = [feature for feature in human
              if feature.feature_type == geometry.FEATURE_HUMAN_ISSUE]
    associations = [feature for feature in human
                    if feature.feature_type == geometry.FEATURE_HUMAN_ASSOCIATION]
    assert len(issues) == 6
    assert len(associations) == 5
    assert {feature.entity_ids[0] for feature in issues} == {
        entity.entity_id for entity in register.issues}
    assert {feature.entity_ids[0] for feature in associations} == {
        entity.entity_id for entity in register.entities
        if entity.classification == geometry.CLASSIFICATION_HUMAN
        and entity.entity_type.endswith("ASSOCIATION")}
    assert [feature.priority for feature in features] == sorted(
        feature.priority for feature in features)
    assert features[0].priority == 1


def test_only_meaningful_features_require_review(register, features):
    required = [feature for feature in features if feature.review_required]
    optional = [feature for feature in features if not feature.review_required]
    assert len(features) == 47
    assert len(required) == 34
    assert len(optional) == 13
    assert sum(len(feature.entity_ids) for feature in required) == 173
    assert sum(len(feature.entity_ids) for feature in optional) == 410
    assert all(feature.priority <= 9 for feature in required)
    assert all(feature.priority == 10 for feature in optional)
    assert all(feature.feature_type in (
        geometry.FEATURE_LOW_LEVEL, geometry.FEATURE_TEXT) for feature in optional)
    # The 349 low-level VECTOR_PATH observations never require individual review.
    by_id = {entity.entity_id: entity for entity in register.entities}
    vector_ids = {entity_id for feature in optional for entity_id in feature.entity_ids
                  if by_id[entity_id].entity_type in ("VECTOR_PATH",
                                                      "MICRO_STROKE_CLUSTER")}
    assert len(vector_ids) == 356
    required_entity_ids = {entity_id for feature in required
                           for entity_id in feature.entity_ids}
    assert vector_ids.isdisjoint(required_entity_ids)


def test_the_declared_priority_order_is_implemented(features):
    by_type = {feature.feature_type for feature in features}
    expected = {
        geometry.FEATURE_HUMAN_ISSUE: 1,
        geometry.FEATURE_HUMAN_ASSOCIATION: 1,
        geometry.FEATURE_MEMBER_OUTLINE: 2,
        geometry.FEATURE_PLATE_OUTLINE: 3,
        geometry.FEATURE_HOLE: 4,
        geometry.FEATURE_WELD: 5,
        geometry.FEATURE_SECTION: 6,
        geometry.FEATURE_DIMENSION: 7,
        geometry.FEATURE_DETAIL_CIRCLE: 8,
        geometry.FEATURE_MEMBER_TAG: 9,
        geometry.FEATURE_ANNOTATION: 9,
        geometry.FEATURE_LOW_LEVEL: 10,
        geometry.FEATURE_TEXT: 10,
    }
    for feature_type, priority in expected.items():
        assert feature_type in by_type
        assert geometry.FEATURE_PRIORITIES[feature_type] == priority
    assert geometry.FEATURE_REQUIRES_REVIEW[geometry.FEATURE_LOW_LEVEL] is False


# ======================================================================================
# 3. Grouping uses recorded evidence, never invented geometry.
# ======================================================================================
def test_grouped_candidates_share_their_recorded_type_and_region(register, features):
    by_id = {entity.entity_id: entity for entity in register.entities}
    grouped_types = {
        geometry.FEATURE_PLATE_OUTLINE: "PLATE_OUTLINE_CANDIDATE",
        geometry.FEATURE_HOLE: "HOLE_OR_BOLT_MARK_CANDIDATE",
        geometry.FEATURE_DIMENSION: "DIMENSION_LINE_CANDIDATE",
        geometry.FEATURE_DETAIL_CIRCLE: "DETAIL_CIRCLE_CANDIDATE",
        geometry.FEATURE_MEMBER_OUTLINE: None,
        geometry.FEATURE_SECTION: None,
        geometry.FEATURE_WELD: None,
    }
    for feature in features:
        if feature.feature_type not in grouped_types:
            continue
        assert feature.rule_id in (
            geometry.RULE_RECORDED_CANDIDATE,
            geometry.RULE_RECORDED_ASSOCIATION,
            geometry.RULE_UNRESOLVED_MATTER,
            geometry.RULE_LOW_LEVEL_AGGREGATION)
        expected = grouped_types[feature.feature_type]
        if feature.rule_id == geometry.RULE_RECORDED_CANDIDATE and expected:
            assert {by_id[entity_id].candidate_type for entity_id in feature.entity_ids} == {
                expected}
        if feature.rule_id == geometry.RULE_RECORDED_CANDIDATE and not expected:
            assert len({by_id[entity_id].candidate_type
                        for entity_id in feature.entity_ids}) == 1
    # The plate feature is 39 open observed outlines, nothing more.
    plate = [feature for feature in features
             if feature.feature_type == geometry.FEATURE_PLATE_OUTLINE]
    assert len(plate) == 1
    assert len(plate[0].entity_ids) == 39
    assert "open observed outlines" in plate[0].title
    assert "no thickness" in plate[0].evidence
    # Holes carry no diameter, and the issue is linked rather than decided.
    hole = [feature for feature in features
            if feature.feature_type == geometry.FEATURE_HOLE][0]
    assert len(hole.entity_ids) == 15
    assert "no hole diameter is assigned" in hole.evidence


def test_no_feature_adds_geometry_or_a_classification(register, features):
    before = register.as_mapping()
    geometry.build_review_features(register)
    after = register.as_mapping()
    assert before == after
    assert "features" not in after
    assert register.all_pending is True
    for feature in features:
        assert feature.display_bbox is None or len(feature.display_bbox) == 4
        assert feature.confidence in (
            geometry.CONFIDENCE_HIGH, geometry.CONFIDENCE_MODERATE,
            geometry.CONFIDENCE_LOW, geometry.CONFIDENCE_NONE)
        assert set(feature.entity_ids) <= {
            entity.entity_id for entity in register.entities}


def test_unresolved_matters_are_linked_not_resolved(features):
    by_label = {feature.title: feature for feature in features
                if feature.feature_type == geometry.FEATURE_HUMAN_ISSUE}
    hole_issue = by_label["Hole diameter: 22 mm vs 14 mm"]
    plate_issue = by_label["Plate profile completeness"]
    weld_issue = by_label["Weld interpretation"]
    section_issue = by_label["Section cut location"]
    detail_issue = by_label["Detail-circle reference"]
    dimension_issue = by_label["105 / 100 mm dimension association"]
    by_issue = {feature.feature_id: feature for feature in features}
    hole = [feature for feature in features
            if feature.feature_type == geometry.FEATURE_HOLE][0]
    plate = [feature for feature in features
             if feature.feature_type == geometry.FEATURE_PLATE_OUTLINE][0]
    assert hole_issue.feature_id in hole.unresolved_issue_ids
    assert plate_issue.feature_id in plate.unresolved_issue_ids
    weld_targets = [feature for feature in features
                    if feature.feature_type == geometry.FEATURE_WELD]
    assert all(weld_issue.feature_id in item.unresolved_issue_ids
               for item in weld_targets)
    section_targets = [feature for feature in features
                       if feature.feature_type == geometry.FEATURE_SECTION]
    assert all(section_issue.feature_id in item.unresolved_issue_ids
               for item in section_targets)
    detail_targets = [feature for feature in features
                      if feature.feature_type == geometry.FEATURE_DETAIL_CIRCLE]
    assert detail_targets and all(detail_issue.feature_id in item.unresolved_issue_ids
                                  for item in detail_targets)
    assert dimension_issue.related_feature_ids
    assert all(feature_id in by_issue for feature_id in dimension_issue.related_feature_ids)
    # Nothing is resolved by linking.
    for feature in features:
        assert all(by_issue[issue_id].feature_type == geometry.FEATURE_HUMAN_ISSUE
                   for issue_id in feature.unresolved_issue_ids)


# ======================================================================================
# 4. Package: the register and template are untouched; features are embedded.
# ======================================================================================
def test_the_register_and_template_are_not_rewritten(register, package):
    register_bytes = (package / "geometry_register.json").read_bytes()
    template_bytes = (package / "decisions.template.json").read_bytes()
    assert json.loads(register_bytes) == register.as_mapping()
    template = json.loads(template_bytes)
    assert len(template["decisions"]) == 583
    assert set(template["decisions"].values()) == {geometry.REVIEW_PENDING}
    geometry.write_review_html(register, package, write_readme=False)
    assert (package / "geometry_register.json").read_bytes() == register_bytes
    assert (package / "decisions.template.json").read_bytes() == template_bytes
    assert not any(path.suffix.lower() == ".pdf" for path in package.iterdir())


def test_all_features_are_embedded_with_their_members(package, features):
    html_text = _html(package)
    embedded = _embedded_features(html_text)
    assert len(embedded) == len(features) == 47
    assert [item["feature_id"] for item in embedded] == [
        feature.feature_id for feature in features]
    assert [item["entity_ids"] for item in embedded] == [
        list(feature.entity_ids) for feature in features]
    assert [item["linked_entity_ids"] for item in embedded] == [
        list(feature.linked_entity_ids) for feature in features]
    assert sum(len(item["entity_ids"]) for item in embedded) == 583
    assert "__FEATURES_JSON__" not in html_text
    assert "__FEATURE_COUNT__" not in html_text
    assert all("review_required" in item for item in embedded)
    assert all("rule_id" in item and "rule_text" in item for item in embedded)


def test_the_interface_exposes_the_grouped_workflow(package):
    html_text = _html(package)
    required = (
        'id="dashboard"', 'id="featureList"', 'id="featurePanel"',
        'id="featureDetails"', 'id="tabFeatures"', 'id="tabEntities"',
        'id="featureViewport"', 'id="featureImage"', 'id="featureOverlays"',
        'id="featureCropLabel"', 'id="downloadFeatures"',
        'data-group-decision="ACCEPT"', 'data-group-decision="REJECT"',
        'data-group-decision="UNCERTAIN"', 'id="resetGroup"',
        'data-member-decision="\' + value + \'"',
        'data-dash="\' + card[0] + \'"',
        'a007-left-joint-group-decisions-v1',
        "function selectFeature(", "function featureStatus(",
        "function featureCounts(", "function applyGroupDecision(",
        "function resetGroupDecision(", "function focusFeatureView(",
        "function focusBox(", "function buildFeatureGroupsPayload(",
    )
    for text in required:
        assert text in html_text, text
    assert "applies only to members still PENDING" in html_text
    assert "never overwrites an individual decision" in html_text
    assert "applyGroupDecision(value, true)" in html_text
    assert "statusOf(id) === \"PENDING\"" in html_text
    assert "record.applied_entity_ids" in html_text


def test_display_enhancement_is_display_only(package):
    html_text = _html(package)
    assert "body.enhance .view-stage img { filter:contrast" in html_text
    assert "Enhance display" in html_text
    assert "source PDF is unchanged" in html_text
    assert "not source lineweights" in html_text
    assert "600 dpi" in (package / "README.txt").read_text(encoding="utf-8")
    assert "FEATURE DETAIL" in html_text


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm is not available")
def test_crops_are_rendered_at_600_dpi(package):
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow is present in this environment
        pytest.skip("Pillow is not available")
    left = Image.open(package / "left_joint.png")
    right = Image.open(package / "right_reference.png")
    assert left.width == round(500 * 600 / 72)
    assert left.height == round(350 * 600 / 72)
    assert right.width == round(125 * 600 / 72)
    assert right.height == round(290 * 600 / 72)
    assert left.width > 4000


def test_existing_entity_review_is_preserved(package):
    html_text = _html(package)
    # The existing entity list, filters, selected panel and one-entity decisions remain.
    for text in ('id="list"', 'id="filters"', 'id="selectedPanel"',
                 'id="decisionRow"', 'data-decision="ACCEPT"',
                 'class="view-card"', 'id="mainViewport"', 'id="rightViewport"'):
        assert text in html_text, text
    assert "a007-left-joint-review-decisions-v3" in html_text
    assert "d[state.selected] = value" in html_text
    assert "for (const e of ENTITIES) out.decisions[e.entity_id] = statusOf(e.entity_id);" \
        in html_text


# ======================================================================================
# 5. Browser-level decisions: individual, group, reset and export.
# ======================================================================================
@pytest.mark.skipif(not BRAVE.exists(), reason="headless Brave is not available")
def test_headless_browser_individual_and_group_decisions(tmp_path, package):
    wrapper = tmp_path / "feature_review.html"
    iframe_src = (package / "index.html").as_uri()
    wrapper.write_text("""<!doctype html><html><head><meta charset="utf-8"></head><body>
<iframe id="f" src="__IFRAME__" width="1500" height="1000"></iframe>
<pre id="out">PENDING</pre>
<script>
const f=document.getElementById('f');
function run(){
  const r={};
  try{
    const w=f.contentWindow; const ev=s=>w.eval(s);
    ev("try{localStorage.removeItem(STORE);localStorage.removeItem(GROUP_STORE);}catch(e){}; MEMORY={}; GROUP_MEMORY={}; render();");
    r.entityCount=ev("ENTITIES.length");
    r.featureCount=ev("FEATURES.length");
    r.initialCounts=ev("counts()");
    r.initialFeatureCounts=ev("featureCounts()");
    r.initialStatuses=ev("Array.from(new Set(FEATURES.map(featureStatus)))");
    r.initialDashboard=ev("Object.fromEntries(Array.from(document.querySelectorAll('[data-dash]')).map(n=>[n.dataset.dash,Number(n.textContent)]))");
    r.featureRows=ev("document.querySelectorAll('#featureList .feature-row').length");
    r.firstPriority=ev("FEATURES.slice().sort((a,b)=>a.priority-b.priority)[0].priority");
    r.humanFirst=ev("FEATURES.filter(f=>f.priority===1).length");
    r.featureCardHidden=ev("document.getElementById('featureViewCard').classList.contains('hidden')");
    r.selectedPanelHidden=ev("document.getElementById('selectedPanel').classList.contains('hidden')");
    const fid=ev("(FEATURES.find(f=>f.feature_type==='MEMBER_OUTLINE_CANDIDATE'&&f.entity_ids.length===2)).feature_id");
    const ids=ev("(FEATURES.find(f=>f.feature_id==='"+fid+"')).entity_ids");
    r.fid=fid; r.memberIds=ids;
    ev("selectFeature('"+fid+"')");
    r.selectedFeature=ev("state.selectedFeature");
    r.featureCardShown=ev("!document.getElementById('featureViewCard').classList.contains('hidden')");
    r.selectedRows=ev("document.querySelectorAll('#featureList .feature-row.selected').length");
    r.memberRows=ev("document.querySelectorAll('#featurePanel .member-row').length");
    r.groupButtons=ev("document.querySelectorAll('#featurePanel [data-group-decision]').length");
    r.featureOverlays=ev("document.querySelectorAll('#featureOverlays .box').length");
    r.featureCrop=ev("VIEWS.feature.crop.join(',')");
    r.featureScale=ev("VIEWS.feature.state.scale");
    r.featureLabel=ev("document.getElementById('featureCropLabel').textContent");
    r.noneAuto=ev("Object.values(buildDecisionsPayload().decisions).every(v=>v==='PENDING')");
    // An individual decision never changes another entity.
    ev("setEntityDecision('"+ids[0]+"','REJECT')");
    r.individual=ev("statusOf('"+ids[0]+"')");
    r.selectedPanelShown=ev("!document.getElementById('selectedPanel').classList.contains('hidden')");
    r.otherPending=ev("statusOf('"+ids[1]+"')");
    r.afterIndividual=ev("featureStatus(FEATURE_BY_ID['"+fid+"'])");
    // A group decision that was not confirmed changes nothing.
    r.unconfirmed=ev("applyGroupDecision('ACCEPT', false)");
    r.afterUnconfirmed=ev("statusOf('"+ids[1]+"')");
    // An explicit group decision applies only to the PENDING member.
    r.groupRecord=ev("applyGroupDecision('ACCEPT', true)");
    r.afterGroupFirst=ev("statusOf('"+ids[0]+"')");
    r.afterGroupSecond=ev("statusOf('"+ids[1]+"')");
    r.afterGroup=ev("featureStatus(FEATURE_BY_ID['"+fid+"'])");
    r.groupNote=ev("document.getElementById('groupNote').textContent");
    const payload=ev("buildDecisionsPayload()");
    r.payloadDecisions=Object.keys(payload.decisions).length;
    r.payloadSummary=payload.summary;
    r.exportedFeature=payload.features.find(item=>item.feature_id===fid);
    r.groupSummary=payload.group_summary;
    r.otherAccepted=Object.entries(payload.decisions).filter(([k,v])=>v==='ACCEPT'&&k!==ids[1]).length;
    // Reset returns only the group-changed member to PENDING.
    r.resetRecord=ev("resetGroupDecision(true)");
    r.afterResetFirst=ev("statusOf('"+ids[0]+"')");
    r.afterResetSecond=ev("statusOf('"+ids[1]+"')");
    r.afterResetStatus=ev("featureStatus(FEATURE_BY_ID['"+fid+"'])");
    // A group decision then an individual override: reset must keep the override.
    ev("applyGroupDecision('UNCERTAIN', true)");
    r.afterSecondGroup=ev("statusOf('"+ids[1]+"')");
    ev("setEntityDecision('"+ids[1]+"','ACCEPT')");
    r.afterOverride=ev("statusOf('"+ids[1]+"')");
    ev("resetGroupDecision(true)");
    r.afterOverrideReset=ev("statusOf('"+ids[1]+"')");
    // A group decision never reaches another feature.
    r.unrelatedPending=ev("statusOf('A007-P7-PATH-0001')");
    const groups=ev("buildFeatureGroupsPayload()");
    r.groupExportFeatures=groups.features.length;
    r.groupExportSummary=groups.summary;
    r.groupExportMembers=groups.features.find(item=>item.feature_id===fid).entity_ids;
    r.groupDecisionsStore=ev("Object.keys(groupDecisions()).length");
  }catch(e){r.error=String(e)+' '+(e.stack||'');}
  document.getElementById('out').textContent=JSON.stringify(r,null,2);
}
f.onload=()=>setTimeout(run,500);
setTimeout(()=>{ if(document.getElementById('out').textContent==='PENDING'){ try{run()}catch(e){} } },2200);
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
    assert results["entityCount"] == 583
    assert results["featureCount"] == 47
    assert results["initialCounts"] == {
        "total": 583, "pending": 583, "accepted": 0, "rejected": 0,
        "uncertain": 0, "reviewed": 0}
    assert results["initialFeatureCounts"]["features"] == 47
    assert results["initialFeatureCounts"]["review_required"] == 34
    assert results["initialFeatureCounts"]["pending"] == 47
    assert results["initialFeatureCounts"]["partial"] == 0
    assert results["initialFeatureCounts"]["accepted"] == 0
    assert results["initialFeatureCounts"]["entities_pending"] == 583
    assert results["initialFeatureCounts"]["unresolved_issues"] == 6
    assert results["initialStatuses"] == ["PENDING"]
    assert results["initialDashboard"]["features"] == 47
    assert results["initialDashboard"]["review_required"] == 34
    assert results["initialDashboard"]["entities_pending"] == 583
    assert results["initialDashboard"]["unresolved_issues"] == 6
    assert results["featureRows"] == 47
    assert results["firstPriority"] == 1
    assert results["humanFirst"] == 11
    assert results["featureCardHidden"] is True
    assert results["selectedPanelHidden"] is True
    assert results["selectedFeature"] == results["fid"]
    assert results["featureCardShown"] is True
    assert results["selectedRows"] == 1
    assert results["memberRows"] == 2
    assert results["groupButtons"] == 3
    # The member lines have zero-height bboxes; they must still be drawn as overlays.
    assert results["featureOverlays"] == 2
    assert results["featureScale"] > 0
    assert results["fid"] in results["featureLabel"]
    assert results["noneAuto"] is True
    assert results["individual"] == "REJECT"
    assert results["selectedPanelShown"] is True
    assert results["otherPending"] == "PENDING"
    assert results["afterIndividual"] == "PARTIAL"
    assert results["unconfirmed"] is None
    assert results["afterUnconfirmed"] == "PENDING"
    assert results["groupRecord"]["applied_count"] == 1
    assert results["groupRecord"]["skipped_count"] == 1
    assert results["groupRecord"]["decision"] == "ACCEPT"
    assert results["afterGroupFirst"] == "REJECT"
    assert results["afterGroupSecond"] == "ACCEPT"
    assert results["afterGroup"] == "MIXED"
    assert "1 applied, 1 already decided" in results["groupNote"]
    assert results["payloadDecisions"] == 583
    assert results["payloadSummary"] == {
        "total": 583, "reviewed": 2, "pending": 581,
        "accepted": 1, "rejected": 1, "uncertain": 0}
    assert results["exportedFeature"]["entity_ids"] == results["memberIds"]
    assert results["exportedFeature"]["derived_status"] == "MIXED"
    assert len(results["exportedFeature"]["member_decisions"]) == 2
    assert results["exportedFeature"]["group_decision"]["decision"] == "ACCEPT"
    assert results["groupSummary"]["features"] == 47
    assert results["groupSummary"]["mixed"] >= 1
    assert results["groupSummary"]["reviewed"] >= 1
    assert results["otherAccepted"] == 0
    assert results["resetRecord"]["decision"] == "ACCEPT"
    assert results["afterResetFirst"] == "REJECT"
    assert results["afterResetSecond"] == "PENDING"
    assert results["afterResetStatus"] == "PARTIAL"
    assert results["afterSecondGroup"] == "UNCERTAIN"
    assert results["afterOverride"] == "ACCEPT"
    assert results["afterOverrideReset"] == "ACCEPT"
    assert results["unrelatedPending"] == "PENDING"
    assert results["groupExportFeatures"] == 47
    assert results["groupExportSummary"]["features"] == 47
    assert results["groupExportMembers"] == results["memberIds"]
    assert results["groupDecisionsStore"] in (0, 1)


# ======================================================================================
# 6. Selected-entity overlay obstruction correction.
# ======================================================================================
def test_no_entity_label_is_drawn_on_the_canvas(package):
    html_text = _html(package)
    assert 'class="tag' not in html_text
    assert 'className = "tag"' not in html_text
    assert "tag.textContent" not in html_text
    assert ".box .tag" not in html_text
    assert "function positionBoxes(" in html_text
    assert "positionBoxes(v);" in html_text
    # Overlay layers are siblings of the zoomed stage: outlines are screen-space and
    # therefore keep the same thin width at fit and at high zoom.
    assert re.search(
        r'<div class="view-stage" id="mainStage">.*?</div>\s*'
        r'<div class="overlay-layer" id="mainOverlays"></div>', html_text, re.S)
    assert re.search(
        r'<div class="view-stage" id="rightStage">.*?</div>\s*'
        r'<div class="overlay-layer" id="rightOverlays"></div>', html_text, re.S)
    assert re.search(
        r'<div class="view-stage" id="featureStage">.*?</div>\s*'
        r'<div class="overlay-layer" id="featureOverlays"></div>', html_text, re.S)
    assert ".box.selected { border:2px solid #f59e0b" in html_text
    assert "background:transparent" in html_text
    assert "pointer-events:none" in html_text and "pointer-events:auto" in html_text
    # Immediate way to remove the outline while keeping the selected entity in the panel.
    assert 'id="highlightToggle"' in html_text
    assert "state.highlight" in html_text
    assert "Selection highlighting is off" in html_text
    # The information panel carries identity, classification and evidence.
    assert "<dt>Classification</dt>" in html_text
    assert "<dt>Evidence</dt>" in html_text
    assert "Selected entity" in html_text


def test_register_and_decision_template_stay_byte_identical(register, package):
    names = ("geometry_register.json", "decisions.template.json")
    before = {name: (package / name).read_bytes() for name in names}
    geometry.write_review_html(register, package, write_readme=False)
    after = {name: (package / name).read_bytes() for name in names}
    assert before == after
    assert json.loads(after["geometry_register.json"]) == register.as_mapping()
    template = json.loads(after["decisions.template.json"])
    assert len(template["decisions"]) == 583
    assert set(template["decisions"].values()) == {geometry.REVIEW_PENDING}
    assert not any(path.suffix.lower() == ".pdf" for path in package.iterdir())


@pytest.mark.skipif(not BRAVE.exists(), reason="headless Brave is not available")
def test_headless_browser_selected_entity_overlay_does_not_obscure(tmp_path, package):
    wrapper = tmp_path / "overlay_correction.html"
    iframe_src = (package / "index.html").as_uri()
    wrapper.write_text("""<!doctype html><html><head><meta charset="utf-8"></head><body>
<iframe id="f" src="__IFRAME__" width="1500" height="1100"></iframe>
<pre id="out">PENDING</pre>
<script>
const f=document.getElementById('f');
function rectOf(sel){
  const b=document.querySelector(sel);
  if(!b) return null;
  const cs=getComputedStyle(b), r=b.getBoundingClientRect();
  return {border:cs.borderTopWidth, bg:cs.backgroundColor,
          width:r.width, height:r.height, left:r.left, top:r.top};
}
function run(){
  const r={};
  try{
    const w=f.contentWindow; const ev=s=>w.eval(s);
    ev("try{localStorage.removeItem(STORE);localStorage.removeItem(GROUP_STORE);}catch(e){}; MEMORY={}; GROUP_MEMORY={}; render();");
    r.entityCount=ev("ENTITIES.length");
    r.initialCounts=ev("counts()");
    ev("selectEntity('A007-P7-PATH-0039')");
    r.selected=ev("state.selected");
    r.selectedBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    r.tagCount=ev("document.querySelectorAll('#mainOverlays .tag').length");
    r.overlayText=ev("document.getElementById('mainOverlays').textContent");
    r.boxChildren=ev("Array.from(document.querySelectorAll('#mainOverlays .box')).map(b=>b.children.length)");
    ev("window.rectOf = sel => { const b=document.querySelector(sel); if(!b) return null; const cs=getComputedStyle(b), r=b.getBoundingClientRect(); return {border:cs.borderTopWidth,bg:cs.backgroundColor,width:r.width,height:r.height,left:r.left,top:r.top}; };");
    r.fit=ev("rectOf('#mainOverlays .box.selected')");
    r.panel=ev("document.getElementById('selectedDetails').textContent");
    ev("zoomView(VIEWS.main, 4)");
    r.zoom=ev("rectOf('#mainOverlays .box.selected')");
    r.zoomTags=ev("document.querySelectorAll('#mainOverlays .tag').length");
    r.zoomOverlayText=ev("document.getElementById('mainOverlays').textContent");
    // Highlighting can be switched off while the selection stays in the panel.
    ev("state.highlight=false; renderOverlays();");
    r.offBoxes=ev("document.querySelectorAll('#mainOverlays .box, #rightOverlays .box').length");
    r.offPanel=ev("document.getElementById('selectedDetails').textContent.includes('A007-P7-PATH-0039')");
    r.offHint=ev("document.getElementById('mainHint').textContent");
    ev("state.highlight=true; renderOverlays();");
    r.onBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    // Several other entity types: identity and classification remain in the panel.
    const textId=ev("ENTITIES.find(e=>e.entity_id==='A007-P7-TEXT-0005').entity_id");
    const plateId=ev("ENTITIES.find(e=>e.entity_type==='PLATE_OUTLINE_CANDIDATE').entity_id");
    const issueId=ev("ENTITIES.find(e=>e.entity_type.startsWith('UNRESOLVED_')).entity_id");
    ev("selectEntity('"+textId+"')");
    r.textPanel=ev("document.getElementById('selectedDetails').textContent");
    r.textBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    r.textTags=ev("document.querySelectorAll('#mainOverlays .tag').length");
    ev("selectEntity('"+plateId+"')");
    r.platePanel=ev("document.getElementById('selectedDetails').textContent");
    r.plateBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    r.plateTags=ev("document.querySelectorAll('#mainOverlays .tag').length");
    ev("selectEntity('"+issueId+"')");
    r.issuePanel=ev("document.getElementById('selectedDetails').textContent");
    r.issueBoxes=ev("document.querySelectorAll('#mainOverlays .box.selected').length");
    const payload=ev("buildDecisionsPayload()");
    r.payloadCount=Object.keys(payload.decisions).length;
    r.allPending=Object.values(payload.decisions).every(v=>v==='PENDING');
    r.finalCounts=ev("counts()");
  }catch(e){r.error=String(e)+' '+(e.stack||'');}
  document.getElementById('out').textContent=JSON.stringify(r,null,2);
}
f.onload=()=>setTimeout(run,500);
setTimeout(()=>{ if(document.getElementById('out').textContent==='PENDING'){ try{run()}catch(e){} } },2200);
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
    assert results["entityCount"] == 583
    assert results["initialCounts"] == {
        "total": 583, "pending": 583, "accepted": 0, "rejected": 0,
        "uncertain": 0, "reviewed": 0}
    assert results["selected"] == "A007-P7-PATH-0039"
    assert results["selectedBoxes"] == 1
    assert results["tagCount"] == 0
    assert results["overlayText"] == ""
    assert results["boxChildren"] == [0]
    assert results["fit"]["border"] == "2px"
    assert results["fit"]["bg"] in ("rgba(0, 0, 0, 0)", "transparent")
    assert "A007-P7-PATH-0039" in results["panel"]
    assert "CANDIDATE_GEOMETRY" in results["panel"]
    assert "line within 25 pt of a B-B label" in results["panel"]
    # Zooming keeps the outline thin and the canvas free of labels.
    assert results["zoom"]["border"] == "2px"
    assert results["zoom"]["bg"] in ("rgba(0, 0, 0, 0)", "transparent")
    assert results["zoom"]["width"] > results["fit"]["width"] * 2
    assert results["zoom"]["left"] != results["fit"]["left"]
    assert results["zoomTags"] == 0
    assert results["zoomOverlayText"] == ""
    # Highlight off/on keeps the information panel unchanged.
    assert results["offBoxes"] == 0
    assert results["offPanel"] is True
    assert "Selection highlighting is off" in results["offHint"]
    assert results["onBoxes"] == 1
    # Other entity types.
    assert "A007-P7-TEXT-0005" in results["textPanel"]
    assert "TEXT_OBSERVATION" in results["textPanel"]
    assert results["textBoxes"] == 1 and results["textTags"] == 0
    assert results["platePanel"].count("PLATE_OUTLINE_CANDIDATE") >= 1
    assert results["plateBoxes"] == 1 and results["plateTags"] == 0
    assert results["issuePanel"].count("UNRESOLVED_") >= 1
    assert results["issueBoxes"] == 0
    # Nothing was decided by selecting, zooming or toggling.
    assert results["payloadCount"] == 583
    assert results["allPending"] is True
    assert results["finalCounts"] == {
        "total": 583, "pending": 583, "accepted": 0, "rejected": 0,
        "uncertain": 0, "reviewed": 0}
