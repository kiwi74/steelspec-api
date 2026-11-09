"""MILESTONE 32 — REVIEWED MEMBER-HOLE WORKFLOW INTEGRATION.

The member-hole answer here is SYNTHETIC. It proves the reviewed-answer route into the
existing workflow; it does not decide the real Selby CL004 face/leg, datum or
attachment offset, and it does not modify the Selby reviewed answers.
"""
from __future__ import annotations

import copy
import dataclasses
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-member-hole-workflow.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-member-hole-workflow-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.cad_engine.fabricator_acceptance as fa  # noqa: E402
import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    GENERAL_NOTES,
    GENERAL_NOTES_SOURCE,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_ISSUE_DATE,
    SOURCE_MATERIAL_LIST,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_MEMBER_HOLES,
    TASK_PROVIDE_PLATE,
    HumanResolution,
    apply_human_resolution,
    build_exception_resolution_package,
)
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.member_hole_group import (  # noqa: E402
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.project_connection_review import (  # noqa: E402
    create_project_connection_collection,
)
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine.project_workflow import WorkflowStageFailureError  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
    SELBY_PAGE_COUNT,
    _fabricator_answers,
    _page5_capture,
)
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _AA_ANSWERS,
    _AA_EVIDENCE,
    _MEMBER_PLACEMENTS,
    _MEMBER_ROWS,
    _Matcher,
    _plate_joint,
)

FIXTURE_CITATION = "SYNTHETIC REVIEWED MEMBER-HOLE FIXTURE"
UNRESOLVED_NOTE = "UNRESOLVED: CL004-to-PL008 attachment offset remains unestablished."
MEMBER_HOLE_ANSWER = {
    "member_mark": "CL004",
    "section_name": "90X10EA",
    "section_family": "EA",
    "length_mm": 165,
    "quantity": 1,
    "face": "OUTER_HORIZONTAL",
    "datum_end": "START",
    "hole_count": 2,
    "diameter_mm": 18.0,
    "centres": [[30.0, 45.0], [120.0, 45.0]],
    "source_citation": FIXTURE_CITATION,
    "unresolved_notes": [UNRESOLVED_NOTE],
}


@dataclasses.dataclass(frozen=True)
class _Prepared:
    page5: dict
    scoped: object
    intake: object
    initial: object
    exception: object
    workflow: object


def _prepare(*, request_marks=("CL004",)):
    page5 = _page5_capture()
    marks = tuple(member["mark"] for member in page5["raw_members"])
    aa = next(c for c in page5["raw_connections"]
              if c["detail_reference"] == "VIEW A-A")
    entry = {
        **aa, "page_num": 5,
        "source_drawing_number": page5.get("drawing_number"),
        "source_revision": page5.get("revision"),
    }
    full = intake_page_extractions(
        [page5], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        drawing_set_page_count=SELBY_PAGE_COUNT)
    scoped = create_project_connection_collection(
        [entry], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        source_document_sha256=SOURCE_DOCUMENT_SHA256)
    intake = dataclasses.replace(full, collection=scoped)
    initial = evaluate_project_for_automation(scoped, intake=intake)
    exception = build_exception_resolution_package(
        initial, scoped, member_rows=_MEMBER_ROWS,
        request_member_hole_marks=request_marks)
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=_MEMBER_ROWS,
        member_placements=_MEMBER_PLACEMENTS, section_matcher=_Matcher(),
        plate_joint_reader=_plate_joint,
        request_member_hole_marks=request_marks)
    return _Prepared(page5=page5, scoped=scoped, intake=intake,
                     initial=initial, exception=exception, workflow=workflow)


def _resolutions(group, *, member_answer=None, member_evidence=FIXTURE_CITATION):
    answer = MEMBER_HOLE_ANSWER if member_answer is None else member_answer
    result = []
    for task in group.tasks:
        if task.task_type == TASK_PROVIDE_MEMBER_HOLES:
            result.append(HumanResolution(
                task.task_id, task.task_type, task.answer_type,
                copy.deepcopy(answer), evidence=member_evidence))
            continue
        evidence = (
            _AA_EVIDENCE if task.task_type in (
                TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
            else "HUMAN-SUPPLIED TEST DATA (Selby page-5 VIEW A-A fixture)")
        result.append(HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            copy.deepcopy(_AA_ANSWERS[task.task_type]), evidence=evidence))
    return result


def _resolve(prepared: _Prepared, root: Path, resolutions):
    notes = (
        *GENERAL_NOTES,
        "SOURCE PLATE LABELS (SELBY-C1136 p5): "
        + "; ".join(SOURCE_CONNECTION_PLATE_LABELS["VIEW A-A"]),
    )
    workflow = workflow_module.resolve_project_connection(
        workflow=prepared.workflow,
        package_id=prepared.exception.connection_tasks[0].review_package_id,
        resolutions=resolutions, output_dir=root / "drawings",
        general_notes=notes, general_notes_source=GENERAL_NOTES_SOURCE,
        drawing_date=SOURCE_ISSUE_DATE,
        single_part_member_marks=("PL008", "CL004"),
        source_issue=SELBY_SHEET_005_REV_A_ISSUE,
        source_material_list=SOURCE_MATERIAL_LIST)
    acceptance = accept_production_job(workflow)
    package = build_fabrication_package(acceptance, output_dir=root / "package")
    return workflow, acceptance, package


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    prepared = _prepare()
    root = tmp_path_factory.mktemp("ea-member-hole-workflow")
    workflow, acceptance, package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    return prepared, workflow, acceptance, package, root


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


# ======================================================================================
# 1. Dedicated task generation and reviewed-answer contract.
# ======================================================================================
def test_the_member_hole_task_is_generated_only_on_request():
    with_request = _prepare(request_marks=("CL004",))
    without_request = _prepare(request_marks=())
    requested = [
        task.task_type
        for group in with_request.exception.connection_tasks
        for task in group.tasks]
    unrequested = [
        task.task_type
        for group in without_request.exception.connection_tasks
        for task in group.tasks]
    assert requested.count(TASK_PROVIDE_MEMBER_HOLES) == 1
    assert TASK_PROVIDE_MEMBER_HOLES not in unrequested
    task = next(
        task for group in with_request.exception.connection_tasks
        for task in group.tasks if task.task_type == TASK_PROVIDE_MEMBER_HOLES)
    assert task.answer_type == "MEMBER_HOLE_GROUP_VALUE"
    assert task.current_ai_value is None
    assert task.field_name is None
    assert task.status == "OPEN"   # unanswered: no angle detail is generated


def test_a_non_ea_or_unknown_member_request_is_refused():
    with pytest.raises(ValueError, match="EA members only"):
        _prepare(request_marks=("PL008",))
    with pytest.raises(ValueError, match="no connection candidate joins"):
        _prepare(request_marks=("NOT-A-MEMBER",))


def test_an_incomplete_answer_is_refused():
    prepared = _prepare()
    group = prepared.exception.connection_tasks[0]
    task = next(task for task in group.tasks
                if task.task_type == TASK_PROVIDE_MEMBER_HOLES)
    incomplete = {
        key: value for key, value in MEMBER_HOLE_ANSWER.items() if key != "face"}
    with pytest.raises(ValueError, match="missing"):
        apply_human_resolution(prepared.exception, HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            incomplete, evidence=FIXTURE_CITATION))


def test_a_caller_chosen_provenance_is_refused():
    prepared = _prepare()
    group = prepared.exception.connection_tasks[0]
    task = next(task for task in group.tasks
                if task.task_type == TASK_PROVIDE_MEMBER_HOLES)
    with_provenance = dict(MEMBER_HOLE_ANSWER, provenance="HUMAN_REVIEWED")
    with pytest.raises(ValueError, match="unknown key"):
        apply_human_resolution(prepared.exception, HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            with_provenance, evidence=FIXTURE_CITATION))


# ======================================================================================
# 2. Valid reviewed answer -> dispatch, 7AG and 7AS.
# ======================================================================================
def test_the_reviewed_answer_generates_and_verifies_the_angle_detail(built):
    prepared, workflow, acceptance, package, root = built
    assert acceptance.status == "ACCEPTED"
    assert package.status == "READY"
    connection = workflow.connections[0]
    assert connection.verification_status == "VERIFIED"
    assert connection.decision == "AUTO"

    dispatch = workflow.connection_records[0].dispatch_result
    expectation = next(
        exp for exp in dispatch.single_part_expectations
        if exp.piece_mark == "CL004")
    assert expectation.member_hole_detail_required is True
    assert expectation.member_hole_provenance == PROVENANCE_HUMAN_SUPPLEMENTED
    assert expectation.member_hole_centres_mm == (
        (45.0, 30.0), (45.0, 120.0))

    part = next(item for item in package.items if item.piece_mark == "CL004")
    text = _text(Path(package.manifest_path).parent / part.packaged_path)
    for needle in (
        "ANGLE LEG FACE — COMPONENT DETAIL",
        "FACE: 90 × 165 × 10 mm",
        "HOLES: 2 × Ø18",
        "CENTRES: (45, 30) | (45, 120)",
        "REVIEW PROVENANCE: HUMAN_SUPPLEMENTED",
        FIXTURE_CITATION,
    ):
        assert needle in text, needle

    connection_item = next(
        item for item in package.items if item.artifact_kind is None)
    decisions = {
        decision["task_type"]: decision
        for decision in dict(connection_item.audit).get("human_decisions", ())
    }
    decision = decisions[TASK_PROVIDE_MEMBER_HOLES]
    assert decision["answer"]["member_mark"] == "CL004"
    assert decision["answer"]["centres"] == [[30.0, 45.0], [120.0, 45.0]]
    assert decision["evidence"] == FIXTURE_CITATION

    result = fa.evaluate_fabricator_acceptance(
        package, acceptance_answers=_fabricator_answers(package))
    assert result.status == fa.ACCEPTANCE_STATUS_ACCEPTED
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False
    drawing = next(
        drawing for drawing in result.drawings
        if drawing.drawing_number == part.drawing_number)
    dimensions = next(
        item for item in drawing.results
        if item.checklist_item == fa.CHECKLIST_ITEM_PART_DIMENSIONS_IDENTIFIED)
    assert dimensions.evidence_status == fa.EVIDENCE_PRESENT
    assert any(
        finding.kind == fa.FINDING_NOTE
        and "reviewed member-face hole evidence" in finding.detail
        for finding in drawing.findings)


def test_an_answer_for_the_wrong_member_fails_closed(tmp_path):
    prepared = _prepare()
    wrong = dict(MEMBER_HOLE_ANSWER, member_mark="PL008")
    with pytest.raises(WorkflowStageFailureError, match="does not bind"):
        _resolve(
            prepared, tmp_path,
            _resolutions(prepared.exception.connection_tasks[0], member_answer=wrong))


def test_a_direct_group_cannot_compete_with_a_reviewed_answer(tmp_path):
    from tests.test_real_world_ea_member_face_holes import _group

    prepared = _prepare()
    with pytest.raises(
            WorkflowStageFailureError,
            match="more than one reviewed member-hole group names member"):
        workflow_module.resolve_project_connection(
            workflow=prepared.workflow,
            package_id=prepared.exception.connection_tasks[0].review_package_id,
            resolutions=_resolutions(prepared.exception.connection_tasks[0]),
            output_dir=tmp_path / "drawings",
            reviewed_member_hole_groups={"CL004": _group()})


def test_a_missing_source_evidence_answer_fails_closed():
    prepared = _prepare()
    group = prepared.exception.connection_tasks[0]
    task = next(task for task in group.tasks
                if task.task_type == TASK_PROVIDE_MEMBER_HOLES)
    with pytest.raises(ValueError, match="source evidence"):
        apply_human_resolution(prepared.exception, HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            MEMBER_HOLE_ANSWER, evidence=""))
