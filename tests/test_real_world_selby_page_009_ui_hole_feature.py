"""The NORMAL REVIEW UI's payload reaches the PRODUCTION ROUTE and the page-9 artifact.

WHAT THIS PROVES
================
A reviewer fills the connection page's hole task exactly as the UI renders it — reviewed values,
the literal source callout, and the declared source binding — and that form is parsed by the UI's
own `parse_task_answer`, turned into `HumanResolution`s, submitted as a production request, and
driven through the real route to a generated, verified, packaged artifact.

It proves:
  1. the existing four-hole feature and its labels still generate, and the source callout, source
     SHA, page and VIEW B-B reference are retained in the manifest;
  2. the manifest identifies the diameter/centres as the reviewer's interpretation, with
     `source_value_verified: false` — never as machine verification of the drawing;
  3. missing binding, wrong source/page/view/SHA, altered diameter or centres, and malformed input
     all fail closed;
  4. the AI `bolts[].size` reading alone cannot produce the located feature.

PROOF KIND: captured fixture. The extraction is `tests/data/selby_square_pages_6_10_extractions.json`
page 9; the route's claim/pointer/Storage/frame/review-store collaborators are doubled. No database,
Storage service or network is touched.

WHAT REMAINS A HUMAN INTERPRETATION
===================================
`4 X 22` is the reviewer's transcription of the drawing's callout. `diameter_mm = 22.0` and the four
centres are the reviewer's interpretation of it. The binding checks the declared ADDRESS against the
connection's recorded extraction and the server hash, and that the declared chains place the declared
centres on the reviewed plate. Nothing here reads the drawing or proves the values are the source's.
"""
from __future__ import annotations

import copy
import json

import pytest

from app.cad_engine.exception_resolution import (
    HumanResolution,
    TASK_PROVIDE_HOLE_DIAMETER,
)
from app.cad_engine.hole_feature_binding import (
    HOLE_BINDING_MISSING,
    HOLE_BINDING_CENTRES_MISMATCH,
    HOLE_BINDING_DETAIL_REFERENCE_MISMATCH,
    HOLE_BINDING_DIAMETER_MISMATCH,
    HOLE_BINDING_DRAWING_MISMATCH,
    HOLE_BINDING_PAGE_MISMATCH,
    HOLE_BINDING_SOURCE_CALLOUT_MISSING,
    HOLE_BINDING_SOURCE_SHA_MISMATCH,
    binding_from_answer,
    binding_reasons,
)
from app.cad_engine.review_contract import build_connection_review_contract
from app.production_review_resolution import (
    RESOLUTION_REFUSED_SOURCE_EVIDENCE,
    ResolutionRouteRefused,
)
from app.review_ui import render as render_module
from app.review_ui import session as ui_session
from app.review_ui.session import ResolutionInputError
from tests import test_real_world_selby_sheet_005_complete as selby
from tests import test_real_world_selby_sheet_005_page_009_three_request_production_route \
    as page9
from tests import test_real_world_selby_sheet_005_two_request_production_route as two

PAGE9_SHA = selby.SOURCE_DOCUMENT_SHA256
PAGE9_VIEW = (9, "VIEW B-B")


# --------------------------------------------------------------------------------------
# The form exactly as the review UI renders and parses it.
# --------------------------------------------------------------------------------------
def _encode_task(task, answer):
    """One task's answer -> the form fields the UI's own `task_input_names` defines."""
    names = render_module.task_input_names(task)
    if task.answer_type in ("APPROVE_REVIEW", "AUTOMATION_CONFIRMATION", "ACKNOWLEDGMENT"):
        return {names[0]: ""}
    if task.answer_type in ("MEMBER_SELECTION", "CONFIRMED_FIELDS"):
        return {names[0]: ", ".join(answer)}
    if task.answer_type == "ATTACHMENTS_VALUE":
        return {names[0]: "\n".join(
            f"{a['member_mark']}|{a['surface_reference']}" for a in answer)}
    if task.answer_type == "MEMBER_POSITION_ATTACHMENTS":
        marks, position, attachments = answer
        return {
            names[0]: ",".join(marks),
            names[1]: position,
            names[2]: "\n".join(
                f"{a['member_mark']}|{a['surface_reference']}" for a in attachments),
        }
    if task.answer_type == "LOCATION_VALUE":
        return {
            names[0]: "\n".join(f"{key}: {value}" for key, value in answer.items()),
            render_module.location_frame_input_name(task): two.FRAME_ID,
        }
    if task.answer_type in ("CONNECTION_IDENTITY", "CONNECTION_TYPE_VALUE",
                            "POSITION_VALUE", "MATERIAL_VALUE"):
        return {names[0]: str(answer)}
    if task.answer_type == "HOLES_VALUE":
        values = copy.deepcopy(dict(answer))
        binding = values.pop("source_binding", None)
        if binding is None:
            return {names[0]: "\n".join(
                f"{key}: {json.dumps(value)}" for key, value in values.items())}
        callout = binding.get("source_callout", "")
        return {
            names[0]: "\n".join(f"{key}: {json.dumps(value)}" for key, value in values.items()),
            names[1]: callout,
            names[2]: json.dumps(binding),
        }
    return {names[0]: "\n".join(
        f"{key}: {json.dumps(value) if isinstance(value, (dict, list)) else value}"
        for key, value in dict(answer).items())}


def _form_for_page9(workflow, package_id, *, answers=None):
    contract = build_connection_review_contract(workflow, package_id)
    source = answers if answers is not None else page9._C_ANSWERS
    form = {
        ui_session.REVISION_FIELD: str(workflow.revision),
        ui_session.EVIDENCE_FIELD: page9._C_EVIDENCE,
    }
    for task in contract.tasks:
        form.update(_encode_task(task, source[task.task_type]))
    return form


def _ui_resolutions(workflow, package_id, form):
    """The UI's own per-task parsing, using only public entry points."""
    contract = build_connection_review_contract(workflow, package_id)
    evidence = form.get(ui_session.EVIDENCE_FIELD, "")
    return [
        HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            ui_session.parse_task_answer(task, form), evidence=evidence)
        for task in contract.tasks
    ]


def _serve(monkeypatch, tmp_path, *, answers=None, form_mutator=None):
    """UI form -> production route for the page-9 VIEW B-B connection, at revision 0."""
    joint = page9._JointStore()
    joint.add("PL008", "009X", 0)
    workflow0, groups, addressed = page9._rev0_workflow_three(joint)
    c_id = addressed[PAGE9_VIEW]
    two._install.workflow0 = workflow0

    store = two._Store()
    store.seed(workflow0)
    pointer = two._Pointer()
    storage = page9._Storage()
    artifacts = page9._ArtifactClient(storage)
    claim = two._install(monkeypatch, store, pointer, artifacts)
    monkeypatch.setattr(ui_session, "current_workflow", lambda: workflow0)

    form = _form_for_page9(workflow0, c_id, answers=answers)
    if form_mutator is not None:
        form_mutator(form)
    root = tmp_path / "request-1"
    root.mkdir()
    resolutions = _ui_resolutions(workflow0, c_id, form)
    request = page9._request(
        expected_revision=int(form[ui_session.REVISION_FIELD]),
        resolutions=resolutions, single_parts=("009X",), scope=(c_id,), page_number=9)
    outcome = page9.resolution.resolve_production_connection(
        binding=two._binding(), package_id=c_id, request=request,
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=root)
    return dict(outcome=outcome, store=store, root=root, c_id=c_id, claim=claim,
                storage=storage)


def _serve_full(monkeypatch, tmp_path, *, answers=None):
    """The genuine three-request sequence, with request 3 built from the UI form.

    Requests 1 and 2 are the same captured page-5 resolutions the production route test uses;
    request 3's resolutions are produced by the review UI's own parser from the page-9 form.
    """
    joint = page9._JointStore()
    workflow0, groups, addressed = page9._rev0_workflow_three(joint)
    two._install.workflow0 = workflow0
    store = two._Store()
    store.seed(workflow0)
    pointer = two._Pointer()
    storage = page9._Storage()
    artifacts = page9._ArtifactClient(storage)
    two._install(monkeypatch, store, pointer, artifacts)
    a_id = addressed[(5, "VIEW A-A")]
    b_id = addressed[(5, "VIEW B-B")]
    c_id = addressed[PAGE9_VIEW]
    roots = {1: tmp_path / "request-1", 2: tmp_path / "request-2",
             3: tmp_path / "request-3"}
    for path in roots.values():
        path.mkdir()

    resolution = page9.resolution
    resolution.resolve_production_connection(
        binding=two._binding(), package_id=a_id,
        request=page9._request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,), page_number=5),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[1])
    joint.add("PL008", "009X", 1)
    resolution.resolve_production_connection(
        binding=two._binding(), package_id=b_id,
        request=page9._request(
            expected_revision=1,
            resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
            single_parts=("005", "PL018", "PL032", "PL025"),
            scope=(a_id, b_id), page_number=5),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[2])

    # THE UI PAYLOAD: parsed from the page the reviewer would have filled in.
    monkeypatch.setattr(ui_session, "current_workflow", lambda: workflow0)
    form = _form_for_page9(workflow0, c_id, answers=answers)
    third_resolutions = _ui_resolutions(workflow0, c_id, form)
    third = resolution.resolve_production_connection(
        binding=two._binding(), package_id=c_id,
        request=page9._request(
            expected_revision=2, resolutions=third_resolutions,
            single_parts=("009X",), scope=(a_id, b_id, c_id), page_number=9),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[3])
    return dict(outcome=third, store=store, root=roots[3], c_id=c_id,
                storage=storage, roots=roots)


def _connection_drawing(package, connection_id):
    return next(
        entry for entry in package["manifest"]["drawings"]
        if entry.get("connection_id") == connection_id and "artifact_kind" not in entry)


def _mutated_answers(mutator):
    answers = copy.deepcopy(page9._C_ANSWERS)
    mutator(answers[TASK_PROVIDE_HOLE_DIAMETER])
    return answers


# --------------------------------------------------------------------------------------
# 1. A valid UI submission generates the existing feature and retains its source.
# --------------------------------------------------------------------------------------
def test_the_ui_payload_generates_the_located_hole_feature(monkeypatch, tmp_path):
    served = _serve_full(monkeypatch, tmp_path)
    outcome = served["outcome"]
    assert outcome.decision == "AUTO"
    assert outcome.package["status"] == "READY"
    assert outcome.package["acceptance_status"] == "ACCEPTED"

    stage = page9._stage(served["store"], 3, served["c_id"])
    text = page9._artifact_text(stage)
    assert "HOLE FEATURE: 4 × Ø22 PLATE VOID — NOT BOLT HARDWARE" in text
    assert "NOT A DRILLING INSTRUCTION" in text
    assert "HOLE FEATURE CENTRES (L,W):" in text
    assert "(85,45) (255,45) (85,135) (255,135)" in text
    assert "HOLE FEATURE SOURCE: SELBY-C1136 PAGE 9" in text
    # Still a plate void: not bolt hardware, not a drilling instruction.
    assert "BOLTS:" not in text
    assert "M22" not in text
    assert "GRADE" not in text


def test_the_manifest_retains_the_callout_sha_page_and_view(monkeypatch, tmp_path):
    served = _serve_full(monkeypatch, tmp_path)
    outcome = served["outcome"]
    audit = _connection_drawing(outcome.package, page9._AN_C)["audit"]

    assert audit["drawing_evidence"]["source_drawing_id"] == "SELBY-C1136"
    assert audit["drawing_evidence"]["drawing_number"] == "009x"
    assert audit["drawing_evidence"]["source_page"] == 9
    assert audit["drawing_evidence"]["detail_reference"] == "VIEW B-B"

    binding_audit = audit["drawing_evidence"]["reviewed_source_binding"]
    assert binding_audit["status"] == "DECLARED_SOURCE_ADDRESS_MATCHED"
    assert binding_audit["source_value_verified"] is False
    assert "NOT independently verified against the drawing" in binding_audit["statement"]
    assert binding_audit["source_callout"] == "4 X 22"
    assert binding_audit["document_sha256"] == PAGE9_SHA
    assert binding_audit["page_number"] == 9
    assert binding_audit["detail_reference"] == "VIEW B-B"
    assert binding_audit["reviewed_interpretation"]["diameter_mm"] == 22.0
    assert [list(pair) for pair in binding_audit["reviewed_interpretation"]["centres"]] == [
        [85.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]]
    assert "diameter vs the drawing's callout" in binding_audit["not_checked"]
    assert "callout literal vs the drawing (a human transcription)" in binding_audit["not_checked"]

    # The reviewed values are labelled human-supplemented, never machine-verified.
    assert ["plate_hole_centres", "HUMAN_SUPPLEMENTED"] in audit["field_provenance"]
    # Readiness honesty is unchanged.
    assert outcome.package["manifest"]["readiness"]["engineering_approved"] is False
    assert outcome.package["manifest"]["readiness"]["fabrication_ready"] is False


def test_the_recorded_answer_survives_with_the_binding(monkeypatch, tmp_path):
    served = _serve_full(monkeypatch, tmp_path)
    row = next(item for item in served["store"].items
               if item["review_revision"] == 3 and item["review_package_id"] == served["c_id"])
    decision = next(
        d for d in row["evidence"][page9.STAGE_EVIDENCE_KEY]["acceptance"]["trace"]["human_decisions"]
        if d["task_type"] == TASK_PROVIDE_HOLE_DIAMETER)
    assert decision["applied"] is True
    assert decision["answer"]["source_binding"]["source_callout"] == "4 X 22"
    assert decision["answer"]["source_binding"]["page_number"] == 9
    assert decision["answer"]["source_binding"]["detail_reference"] == "VIEW B-B"
    # The UI's single evidence note reaches every decision.
    assert decision["evidence"] == page9._C_EVIDENCE


# --------------------------------------------------------------------------------------
# 2/3. Missing, wrong or altered input fails closed through the same UI payload.
# --------------------------------------------------------------------------------------
def _refused(served_call):
    with pytest.raises(ResolutionRouteRefused) as refused:
        served_call()
    return refused.value


def test_the_ui_payload_without_a_binding_is_refused(monkeypatch, tmp_path):
    refused = _refused(lambda: _serve(
        monkeypatch, tmp_path,
        answers=_mutated_answers(lambda holes: holes.pop("source_binding"))))
    assert refused.code == RESOLUTION_REFUSED_SOURCE_EVIDENCE
    assert HOLE_BINDING_MISSING in refused.statement


@pytest.mark.parametrize("field,value,expected", [
    ("drawing_id", "SELBY-C9999", HOLE_BINDING_DRAWING_MISMATCH),
    ("page_number", 5, HOLE_BINDING_PAGE_MISMATCH),
    ("detail_reference", "VIEW A-A", HOLE_BINDING_DETAIL_REFERENCE_MISMATCH),
    ("document_sha256", "b" * 64, HOLE_BINDING_SOURCE_SHA_MISMATCH),
])
def test_the_ui_payload_with_the_wrong_source_is_refused(
        monkeypatch, tmp_path, field, value, expected):
    refused = _refused(lambda: _serve(
        monkeypatch, tmp_path,
        answers=_mutated_answers(
            lambda holes: holes["source_binding"].__setitem__(field, value))))
    assert refused.code == RESOLUTION_REFUSED_SOURCE_EVIDENCE
    assert expected in refused.statement


def test_the_ui_payload_with_an_altered_diameter_is_refused(monkeypatch, tmp_path):
    refused = _refused(lambda: _serve(
        monkeypatch, tmp_path,
        answers=_mutated_answers(lambda holes: holes.__setitem__("diameter_mm", 18.0))))
    assert refused.code == RESOLUTION_REFUSED_SOURCE_EVIDENCE
    assert HOLE_BINDING_DIAMETER_MISMATCH in refused.statement


def test_the_ui_payload_with_an_altered_centre_is_refused(monkeypatch, tmp_path):
    def mutate(holes):
        holes["centres"][0] = [90.0, 45.0]
    refused = _refused(lambda: _serve(
        monkeypatch, tmp_path, answers=_mutated_answers(mutate)))
    assert refused.code == RESOLUTION_REFUSED_SOURCE_EVIDENCE
    assert HOLE_BINDING_CENTRES_MISMATCH in refused.statement


def test_malformed_binding_json_is_refused_at_the_ui_boundary(monkeypatch, tmp_path):
    def mutate(form):
        name = next(n for n in form if n.endswith("_source_binding"))
        form[name] = "{not json"

    with pytest.raises(ResolutionInputError, match="must be ONE line of JSON"):
        _serve(monkeypatch, tmp_path, form_mutator=mutate)


def test_a_callout_without_a_binding_is_refused_at_the_ui_boundary(monkeypatch, tmp_path):
    def mutate(form):
        binding_name = next(n for n in form if n.endswith("_source_binding"))
        form[binding_name] = ""

    with pytest.raises(ResolutionInputError, match="requires its source binding"):
        _serve(monkeypatch, tmp_path, form_mutator=mutate)


def test_a_binding_without_centres_is_refused_at_the_ui_boundary(monkeypatch, tmp_path):
    def mutate(form):
        # Remove centres from the values field but keep the binding field.
        binding_name = next(n for n in form if n.endswith("_source_binding"))
        values_name = binding_name.removesuffix("_source_binding")
        form[values_name] = "\n".join(
            line for line in form[values_name].splitlines()
            if not line.startswith("centres:"))

    with pytest.raises(ResolutionInputError, match="requires explicit centres"):
        _serve(monkeypatch, tmp_path, form_mutator=mutate)


def test_a_missing_callout_is_refused_by_the_contract():
    """Non-UI callers are held by the contract's own named reason."""
    answer = copy.deepcopy(page9._C_ANSWERS[TASK_PROVIDE_HOLE_DIAMETER])
    answer["source_binding"].pop("source_callout")
    binding = binding_from_answer(answer)
    assert binding is not None
    reasons = binding_reasons(
        binding,
        feature_quantity=answer["quantity"],
        feature_diameter_mm=answer["diameter_mm"],
        feature_centres=answer["centres"],
        recorded_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        recorded_page=9,
        recorded_detail_reference="VIEW B-B",
        server_document_sha256=PAGE9_SHA,
        plate_along_length_mm=340.0,
        plate_along_width_mm=180.0,
    )
    assert reasons == (HOLE_BINDING_SOURCE_CALLOUT_MISSING,)


# --------------------------------------------------------------------------------------
# 4. The AI `bolts[].size` observation alone cannot generate the feature.
# --------------------------------------------------------------------------------------
def test_the_ai_bolt_size_alone_cannot_generate_the_feature(monkeypatch, tmp_path):
    # The capture records only a bolt-shaped observation: 4 x a nominal "22" designation.
    capture = page9._page9_capture()
    bb = next(c for c in capture["raw_connections"]
              if c["detail_reference"] == "VIEW B-B")
    assert bb["bolts"] == [{"quantity": 4, "size": "22", "grade": None}]

    # Transcribing the AI numbers without a located interpretation produces no located feature.
    def mutate(holes):
        holes.pop("source_binding")
        holes.pop("centres")
    served = _serve_full(monkeypatch, tmp_path, answers=_mutated_answers(mutate))
    assert served["outcome"].decision != "AUTO"
    assert not list(served["root"].glob("**/*.pdf"))
