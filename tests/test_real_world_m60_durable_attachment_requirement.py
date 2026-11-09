"""M60 — DURABLE ATTACHMENT-PLACEMENT REQUIREMENT.

WHAT THIS PROVES
================
The requirement is carried by the EXISTING append-only J22 task list, not by a
transient caller flag:

  * a required connection always carries a SELECT_ATTACHMENT_PLACEMENT task —
    OPEN while the placement is missing, RESOLVED once it is recorded;
  * the task survives snapshot serialization and a fresh reconstruction;
  * a caller who omits the original flag cannot silently downgrade the
    requirement, because reconstruction recovers it from the recorded tasks;
  * a resolved placement is revalidated against the current members, frame,
    location and built geometry on every rerun;
  * optional placement paths with no requirement remain unchanged.

All data is synthetic. No live review ledger is written, no real CL004 decision
is created, and no migration is applied.
"""
from __future__ import annotations

import dataclasses
import types

import pytest

from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    ATTACHMENT_PLACEMENT_ERROR_CODE,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_review_snapshot import (
    ReviewSnapshot,
    ReviewSnapshotItem,
    build_review_snapshot,
    snapshot_item_from_row,
)
from app.cad_engine.exception_resolution import (
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    STATUS_OPEN,
    STATUS_RESOLVED,
    TASK_SELECT_ATTACHMENT_PLACEMENT,
    HumanResolution,
    build_resolved_supplement,
)
from app.cad_engine.project_extraction_intake import (
    INTAKE_SCOPE_STATEMENT,
    ProjectExtractionIntake,
    intake_page_extractions,
)
from app.cad_engine.project_workflow import resolve_project_connection, start_project_workflow
from app.cad_engine.reviewed_connection_attachment import reviewed_connection_detail_to_attachments
from app.production_review import project_workflow_resumption as resumption
from app.production_review.project_workflow_resumption import (
    RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
    ResumptionRefused,
    attachment_placement_required_package_ids,
)
from tests.test_automation_gate import KNOWN_MARKS, _reviewed_package
from tests.test_project_automation import (
    PROJECT_ID,
    _collection,
    _member_placements,
    _member_rows,
)
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_real_world_m59_attachment_placement import (
    _placement_answer_for,
    _required_package,
)
from tests.test_reviewed_connection_assembly import _build_primary_assembly

EVIDENCE_ROWS = {"steel_members": [], "connections": []}


@pytest.fixture(scope="module")
def assembly():
    return _build_primary_assembly()[0]


def _intake(collection) -> ProjectExtractionIntake:
    return ProjectExtractionIntake(
        collection=collection,
        pages_received=1,
        parse_failed_pages=(),
        unusable_connection_entries=(),
        drawing_set_page_count=1,
        pages_not_analysed=0,
        scope_statement=INTAKE_SCOPE_STATEMENT,
        analysed_page_numbers=(1,),
    )


def _workflow(package):
    collection = _collection(package)
    return start_project_workflow(
        collection,
        intake=_intake(collection),
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )


def _placement_task(workflow):
    return next(
        task for task in workflow._exception_package.connection_tasks[0].tasks
        if task.task_type == TASK_SELECT_ATTACHMENT_PLACEMENT
    )


def _snapshot(workflow, *, previous_revision=None, prior_items=None):
    return build_review_snapshot(
        workflow,
        project_id=PROJECT_ID,
        evidence_rows=EVIDENCE_ROWS,
        previous_revision=previous_revision,
        prior_items=prior_items,
    )


# ======================================================================================
# 1. The requirement survives snapshot serialization and fresh derivation.
# ======================================================================================
def test_the_open_requirement_survives_snapshot_serialization():
    workflow = _workflow(_required_package())
    task = _placement_task(workflow)
    assert task.status == STATUS_OPEN
    assert task.blocker_codes == (AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,)
    assert task.answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE

    snapshot = _snapshot(workflow)
    assert attachment_placement_required_package_ids((snapshot,)) == ("RP-0001",)

    # The row round trip — the persisted JSON is the source, not the in-memory object.
    _header, rows = snapshot.to_rows()
    decoded = snapshot_item_from_row(rows[0])
    round_tripped = ReviewSnapshot(
        project_id=snapshot.project_id,
        review_revision=snapshot.review_revision,
        project_status=snapshot.project_status,
        evidence_identity=snapshot.evidence_identity,
        evidence_run_ids=snapshot.evidence_run_ids,
        items=(decoded,),
    )
    assert attachment_placement_required_package_ids((round_tripped,)) == ("RP-0001",)
    assert any(
        task["task_type"] == TASK_SELECT_ATTACHMENT_PLACEMENT
        for task in decoded.tasks
    )


# ======================================================================================
# 2. A missing caller flag cannot downgrade the requirement.
# ======================================================================================
def test_a_fresh_reconstruction_recovers_the_requirement_from_the_snapshot():
    snapshot = _snapshot(_workflow(_required_package()))
    recovered = attachment_placement_required_package_ids((snapshot,))

    # A fresh intake is built with NO caller flag of its own; the ids come only from the
    # recorded tasks. It must still mark the package required.
    page = {
        "page_number": 1,
        "drawing_number": "005",
        "revision": "A",
        "raw_connections": [{
            "detail_reference": "D15",
            "grid_reference": "A-B/2",
            "connects_members": ["REAL-UB-CAD-001", "L2"],
            "connection_type": "bolted",
            "bolts": [{"quantity": None, "size": "M20", "grade": "8.8"}],
            "plates": [{"type": "end_plate", "thickness_mm": 12,
                        "width_mm": 180, "depth_mm": 250}],
            "welds": [],
            "confidence": 72,
        }],
    }
    intake = intake_page_extractions(
        [page],
        project_id=PROJECT_ID,
        source_drawing_id="DRAWING-M60",
        known_member_marks=KNOWN_MARKS,
        attachment_placement_required_package_ids=recovered,
    )
    package = intake.collection.candidates[0].package
    assert package.attachment_placement_required is True

    reconstructed = start_project_workflow(
        intake.collection,
        intake=intake,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    task = _placement_task(reconstructed)
    assert task.status == STATUS_OPEN
    assert AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT in task.blocker_codes
    assert reconstructed.connections[0].decision == AUTOMATION_DECISION_REVIEW


def test_resume_reconstructs_with_the_snapshot_derived_requirement(monkeypatch):
    """The resumption path reconstructs AGAIN with the recovered ids — the caller's own
    transient flag is never consulted."""
    workflow = _workflow(_required_package())
    snapshot = _snapshot(workflow)
    calls: list[dict] = []

    def fake_reconstruct(project_id, **kwargs):
        calls.append(kwargs)
        return types.SimpleNamespace(
            workflow=workflow,
            capture_run_ids=(),
            source_disagreements_by_package_id={},
        )

    from app.production_review import project_workflow_reconstruction as reconstruction_module
    monkeypatch.setattr(
        reconstruction_module, "reconstruct_project_workflow", fake_reconstruct)

    result = resumption.resume_project_workflow(
        PROJECT_ID,
        section_matcher=make_multi_member_matcher(),
        repository=object(),
        history=(snapshot,),
        expected_revision=0,
    )
    assert len(calls) == 2
    assert calls[0].get("attachment_placement_required_package_ids", ()) == ()
    assert calls[1]["attachment_placement_required_package_ids"] == ("RP-0001",)
    assert result.head_revision == 0


# ======================================================================================
# 3. The requirement persists after the placement task is answered.
# ======================================================================================
def test_the_requirement_persists_after_the_placement_is_answered(tmp_path, assembly):
    workflow = _workflow(_required_package())
    task = _placement_task(workflow)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _placement_answer_for(assembly), "SYNTHETIC M60 placement evidence",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )

    # The resolved task is still in the exception contract and still in the snapshot.
    resolved_task = _placement_task(resolved)
    assert resolved_task.status == STATUS_RESOLVED
    assert resolved_task.resolution is not None
    revision_one = _snapshot(resolved, previous_revision=0)

    assert attachment_placement_required_package_ids((revision_one,)) == ("RP-0001",)
    item = revision_one.items[0]
    placement_rows = [
        row for row in item.tasks
        if row["task_type"] == TASK_SELECT_ATTACHMENT_PLACEMENT
    ]
    assert len(placement_rows) == 1
    assert placement_rows[0]["status"] == STATUS_RESOLVED
    assert placement_rows[0]["resolution"]["answer"]

    # A valid reviewed placement still passes the existing geometry checks.
    rerun_package = resolved.connection_records[0].rerun_outcome.rebuilt_package
    pipeline = evaluate_reviewed_connection_for_automation(
        rerun_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert pipeline.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert pipeline.validation_passed is True
    assert pipeline.attachment_placements


# ======================================================================================
# 4. Unresolved / contradictory recorded state fails closed.
# ======================================================================================
def test_an_answered_task_with_no_answer_is_contradictory():
    snapshot = _snapshot(_workflow(_required_package()))
    item = snapshot.items[0]
    tasks = tuple(
        dict(task) for task in item.tasks
    )
    for task in tasks:
        if task["task_type"] == TASK_SELECT_ATTACHMENT_PLACEMENT:
            task["resolution"] = {
                "task_id": task["task_id"],
                "task_type": task["task_type"],
                "answer_type": task["answer_type"],
                "answer": [],
                "evidence": "synthetic",
            }
    broken = ReviewSnapshot(
        project_id=snapshot.project_id,
        review_revision=snapshot.review_revision,
        project_status=snapshot.project_status,
        evidence_identity=snapshot.evidence_identity,
        evidence_run_ids=snapshot.evidence_run_ids,
        items=(dataclasses.replace(item, tasks=tuple(tasks)),),
    )
    with pytest.raises(ResumptionRefused) as refused:
        attachment_placement_required_package_ids((broken,))
    assert refused.value.code == RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY


def test_a_task_with_a_wrong_answer_shape_is_contradictory():
    snapshot = _snapshot(_workflow(_required_package()))
    item = snapshot.items[0]
    tasks = tuple(
        dict(task, answer_type="SOMETHING_ELSE")
        if task["task_type"] == TASK_SELECT_ATTACHMENT_PLACEMENT else dict(task)
        for task in item.tasks
    )
    broken = ReviewSnapshot(
        project_id=snapshot.project_id,
        review_revision=snapshot.review_revision,
        project_status=snapshot.project_status,
        evidence_identity=snapshot.evidence_identity,
        evidence_run_ids=snapshot.evidence_run_ids,
        items=(dataclasses.replace(item, tasks=tuple(tasks)),),
    )
    with pytest.raises(ResumptionRefused) as refused:
        attachment_placement_required_package_ids((broken,))
    assert refused.value.code == RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY


def test_an_unresolved_requirement_blocks_before_geometry():
    workflow = _workflow(_required_package())
    assert workflow.connections[0].decision == AUTOMATION_DECISION_REVIEW
    package = workflow._collection.candidates[0].package
    result = evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert result.validation_passed is False
    assert result.reviewed_assembly is None
    assert result.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE


# ======================================================================================
# 5. A stale resolved placement is revalidated, not trusted because it exists.
# ======================================================================================
def test_a_stale_resolved_placement_is_revalidated_against_current_geometry(
        tmp_path, assembly):
    workflow = _workflow(_required_package())
    task = _placement_task(workflow)
    answer = _placement_answer_for(assembly)
    answer[0]["offset_mm"] = [value + 25.0 for value in answer[0]["offset_mm"]]
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        answer, "SYNTHETIC M60 stale placement evidence",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )
    # The recorded answer exists on the task, but the rebuilt pipeline must NOT accept it
    # merely because an attachment record is present.
    rerun_package = resolved.connection_records[0].rerun_outcome.rebuilt_package
    pipeline = evaluate_reviewed_connection_for_automation(
        rerun_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert pipeline.validation_passed is False
    assert pipeline.validation_failure.error_code == ATTACHMENT_PLACEMENT_ERROR_CODE
    assert "offset_mm" in pipeline.validation_failure.message


# ======================================================================================
# 6. Rerun and paired re-obtain consume equivalent reconstructed requirements.
# ======================================================================================
def test_reconstructed_requirement_matches_the_rerun_and_paired_decision(
        tmp_path, assembly):
    workflow = _workflow(_required_package())
    snapshot = _snapshot(workflow)
    recovered = attachment_placement_required_package_ids((snapshot,))
    assert recovered == ("RP-0001",)

    task = _placement_task(workflow)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _placement_answer_for(assembly), "SYNTHETIC M60 equivalence evidence",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )
    rerun = resolved.connection_records[0].rerun_outcome
    paired = evaluate_reviewed_connection_for_automation(
        rerun.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert rerun.rebuilt_package.attachment_placement_required is True
    assert rerun.decision == paired.automation_gate_result.decision
    assert rerun.rebuilt_package.supplement.attachment_placements


# ======================================================================================
# 7. Optional placement paths are unchanged.
# ======================================================================================
def test_an_optional_connection_has_no_placement_task_or_requirement():
    package = _reviewed_package()
    assert package.attachment_placement_required is False

    # With the full member context the optional path still reaches AUTO (M59's own path).
    from tests.test_project_automation import _evaluate
    result = _evaluate(_collection(package))
    assert result.connection_results[0].decision == AUTOMATION_DECISION_AUTO

    workflow = _workflow(package)
    assert not any(
        task.task_type == TASK_SELECT_ATTACHMENT_PLACEMENT
        for group in workflow._exception_package.connection_tasks
        for task in group.tasks
    )
    snapshot = _snapshot(workflow)
    assert attachment_placement_required_package_ids((snapshot,)) == ()


# ======================================================================================
# 8. No real CL004 decision is created by any of this.
# ======================================================================================
def test_no_real_attachment_decision_is_recorded(tmp_path, assembly):
    workflow = _workflow(_required_package())
    task = _placement_task(workflow)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        _placement_answer_for(assembly), "SYNTHETIC M60 citation only",
    )
    resolved = resolve_project_connection(
        workflow,
        package_id="RP-0001",
        resolutions=[resolution],
        output_dir=str(tmp_path),
    )
    assert _placement_task(resolved).resolution is not None
    # The fixtures are synthetic; no live ledger, CL004 row or engineering decision exists.
    assert "SYNTHETIC" in _placement_task(resolved).resolution.answer[0]["source_citation"]
