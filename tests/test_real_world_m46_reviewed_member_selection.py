"""M46 — THE REVIEWED MEMBER-SELECTION WORKFLOW.

WHAT THIS PROVES
================
An AI-extracted member set is a candidate reading, not a human selection. The review contract
now offers the existing `SELECT_MEMBER` task for that field and removes it from
`CONFIRM_AI_VALUES`, so the reviewer explicitly selects the intended marks (or corrects the AI's
set) instead of confirming it. The answer is written to the SAME supplement field
(`connected_member_marks`) with HUMAN_SUPPLEMENTED provenance; no parallel decision mechanism is
introduced.

The selected set is still subject to the independent 7AA_MEMBER_CONTEXT membership gate. This file
proves that a selected member whose assembly membership is unresolved still blocks, and that the
rerun and the paired re-obtain consume the same rebuilt package.

WHAT THIS DOES NOT DO
=====================
It does not choose A006's members, resolve PL032's membership or section, or create any real A006
decision. The fixtures are the established synthetic 7W/7AA members and a synthetic assembly name.
"""
from __future__ import annotations

import pytest

from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_MEMBER_IDENTITY,
    AUTOMATION_BLOCKER_PROVENANCE,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    PIPELINE_STAGE_MEMBER_CONTEXT,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_review_package import (
    ai_connection_to_extraction,
    build_review_report,
    create_review_package,
)
from app.cad_engine.exception_resolution import (
    TASK_CONFIRM_AI_VALUES,
    TASK_REVIEW_SPECIFICATION,
    TASK_REVIEW_VALIDATION,
    TASK_SELECT_MEMBER,
)
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from tests.test_automation_gate import KNOWN_MARKS, _reviewed_supplement
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_real_world_m45_reviewed_multi_member_membership_gate import _row, _schedule
from tests.test_resolution_rerun import (
    _member_placements,
    _member_rows,
    _rerun,
    _resolve,
    _seven_ad_package,
    _tasks,
)

SYN_ASSEMBLY = "SYN-ASSEMBLY"


def _ai_member_package(ai_marks):
    """A fully reviewed package whose ONLY unreviewed engineering field is the member set."""
    extraction = ai_connection_to_extraction({
        "detail_reference": "D15", "grid_reference": "A-B/2",
        "connects_members": list(ai_marks), "connection_type": "bolted",
        "bolts": [{"quantity": None, "size": "M20", "grade": "8.8"}],
        "plates": [{"type": "end_plate", "thickness_mm": 12, "width_mm": 180, "depth_mm": 250}],
        "welds": [], "confidence": 72,
    }, source_page=15)
    return create_review_package(
        extraction,
        _reviewed_supplement(connected_member_marks=None),
        known_member_marks=KNOWN_MARKS,
    )


def _built(ai_marks=("REAL-UB-CAD-001", "L2")):
    return _seven_ad_package(_ai_member_package(ai_marks))


def _answer_acknowledgments(built, tasks):
    for task_type in (TASK_REVIEW_SPECIFICATION, TASK_REVIEW_VALIDATION):
        if task_type in tasks:
            built = _resolve(built, tasks[task_type], None)
    return built


def _selected_outcome(ai_marks, selection, *, evidence="selected from the source schedule"):
    collection, built = _built(ai_marks)
    tasks = _tasks(built.connection_tasks[0])
    built = _resolve(built, tasks[TASK_SELECT_MEMBER], selection, evidence=evidence)
    built = _answer_acknowledgments(built, tasks)
    return collection, built, _rerun(built, collection).outcomes[0]


# ======================================================================================
# 1. THE TASK SET OFFERS AN EXPLICIT SELECTION, NOT A CONFIRMATION.
# ======================================================================================
def test_ai_extracted_members_are_offered_through_select_member_not_confirm():
    _collection, built = _built()
    group = built.connection_tasks[0]
    tasks = _tasks(group)

    assert TASK_SELECT_MEMBER in tasks
    assert TASK_CONFIRM_AI_VALUES not in tasks, (
        "the member field must not also be offered as a confirmation of the AI value")
    task = tasks[TASK_SELECT_MEMBER]
    assert task.answer_type == "MEMBER_SELECTION"
    assert task.allowed_choices == KNOWN_MARKS
    assert task.current_ai_value == list(KNOWN_MARKS)
    assert AUTOMATION_BLOCKER_PROVENANCE in task.blocker_codes
    # The candidates and their own source references are presented; nothing is inferred.
    assert "candidate" in task.evidence_requirement.lower()
    assert "REAL-UB-CAD-001" in task.evidence_requirement
    assert "drawing REAL-CAD-TEST, page 1" in task.evidence_requirement
    assert "drawing ARKLES-STRAND, page 14" in task.evidence_requirement
    assert "HUMAN_SUPPLEMENTED" in task.evidence_requirement


def test_a_blocked_member_identity_still_offers_select_member_with_the_candidates():
    _collection, built = _built(("REAL-UB-CAD-001", "NOT-A-MARK"))
    task = _tasks(built.connection_tasks[0])[TASK_SELECT_MEMBER]
    assert task.allowed_choices == KNOWN_MARKS
    assert "NOT-A-MARK" in task.current_ai_value
    assert AUTOMATION_BLOCKER_MEMBER_IDENTITY in task.blocker_codes


# ======================================================================================
# 2. A VALID EXPLICIT SELECTION, AND A CORRECTION OF THE AI SET.
# ======================================================================================
def test_a_valid_explicit_selection_records_human_provenance_and_reaches_AUTO():
    _collection, _built_package, outcome = _selected_outcome(
        KNOWN_MARKS, KNOWN_MARKS, evidence="sheet D15 and ARKLES page 14")
    assert outcome.decision == "AUTO"
    assert outcome.resolutions_refused == ()
    assert outcome.rebuilt_package.supplement.connected_member_marks == list(KNOWN_MARKS)
    report = build_review_report(outcome.rebuilt_package)
    assert report.provenance["connected_member_marks"] == PROVENANCE_HUMAN_SUPPLEMENTED
    selected = next(t for t in outcome.rebuilt_package.supplement.attachments)
    assert selected["member_mark"] in KNOWN_MARKS


def test_the_reviewer_can_correct_an_ai_proposed_member_set():
    _collection, _built_package, outcome = _selected_outcome(
        ("REAL-UB-CAD-001", "NOT-A-MARK"), KNOWN_MARKS,
        evidence="the sheet names REAL-UB-CAD-001 and L2")
    assert outcome.decision == "AUTO"
    assert outcome.rebuilt_package.supplement.connected_member_marks == list(KNOWN_MARKS)
    assert build_review_report(outcome.rebuilt_package).provenance[
        "connected_member_marks"] == PROVENANCE_HUMAN_SUPPLEMENTED


# ======================================================================================
# 3. MISSING, DUPLICATE, INVALID AND INCOMPLETE SELECTIONS ARE REFUSED.
# ======================================================================================
def test_no_selection_leaves_the_member_field_unresolved():
    collection, built = _built()
    rerun = _rerun(built, collection)
    outcome = rerun.outcomes[0]
    assert outcome.decision == AUTOMATION_DECISION_REVIEW
    assert outcome.rebuilt_package.supplement.connected_member_marks is None
    assert TASK_SELECT_MEMBER in [t.task_type for t in built.connection_tasks[0].tasks]


def test_an_empty_selection_is_refused_at_the_answer_boundary():
    _collection, built = _built()
    task = _tasks(built.connection_tasks[0])[TASK_SELECT_MEMBER]
    with pytest.raises(ValueError, match="non-empty sequence"):
        _resolve(built, task, ())


@pytest.mark.parametrize("selection, expected", [
    (("REAL-UB-CAD-001",), "at least two"),
    (("REAL-UB-CAD-001", "REAL-UB-CAD-001"), "duplicate"),
    (("REAL-UB-CAD-001", "NOT-A-MARK"), "authoritative member choices"),
])
def test_incomplete_duplicate_and_invalid_selections_are_refused(selection, expected):
    collection, built = _built()
    task = _tasks(built.connection_tasks[0])[TASK_SELECT_MEMBER]
    built = _resolve(built, task, selection)
    outcome = _rerun(built, collection).outcomes[0]

    assert outcome.decision == AUTOMATION_DECISION_REVIEW
    assert len(outcome.resolutions_refused) == 1
    refused = outcome.resolutions_refused[0]
    assert refused.resolution.task_type == TASK_SELECT_MEMBER
    assert expected in refused.reason
    assert outcome.rebuilt_package.supplement.connected_member_marks is None
    assert task.task_id in outcome.remaining_task_ids


# ======================================================================================
# 4. THE SELECTED SET DOES NOT BYPASS THE INDEPENDENT MEMBERSHIP GATE.
# ======================================================================================
def test_a_selected_member_with_unresolved_assembly_membership_still_blocks():
    _collection, built_package, outcome = _selected_outcome(KNOWN_MARKS, KNOWN_MARKS)
    assert outcome.decision == "AUTO"  # fixture precondition: the connection itself is valid

    schedule = _schedule(
        _row("REAL-UB-CAD-001", stated=(SYN_ASSEMBLY,)),
        _row("L2", state="UNRESOLVED", reason="CONFLICTING_ASSEMBLY",
             stated=(SYN_ASSEMBLY, "1")),
        assembly=SYN_ASSEMBLY,
    )
    blocked = evaluate_reviewed_connection_for_automation(
        outcome.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
        assembly_schedule=schedule,
    )
    assert blocked.validation_passed is False
    assert blocked.validation_failure is not None
    assert blocked.validation_failure.stage == PIPELINE_STAGE_MEMBER_CONTEXT
    assert "L2" in blocked.validation_failure.message
    assert "CONFLICTING_ASSEMBLY" in blocked.validation_failure.message
    assert blocked.reviewed_assembly is None


def test_a_selection_excluding_the_conflicted_member_passes_the_membership_gate():
    """The reviewer may explicitly select only the members that are placed. The excluded mark
    is NOT automatically removed by the code; it is absent because the reviewer did not select
    it. The connection remains valid for the selected pair."""
    _collection, _built_package, outcome = _selected_outcome(KNOWN_MARKS, KNOWN_MARKS)
    schedule = _schedule(
        _row("REAL-UB-CAD-001", stated=(SYN_ASSEMBLY,)),
        _row("L2", stated=(SYN_ASSEMBLY,)),
        assembly=SYN_ASSEMBLY,
    )
    result = evaluate_reviewed_connection_for_automation(
        outcome.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
        assembly_schedule=schedule,
    )
    assert result.validation_passed is True


# ======================================================================================
# 5. RERUN AND PAIRED RE-OBTAIN CONSUME THE SAME REVIEWED INPUTS.
# ======================================================================================
def test_the_paired_re_obtain_uses_the_same_rebuilt_package_and_decides_identically():
    _collection, _built_package, outcome = _selected_outcome(
        ("REAL-UB-CAD-001", "NOT-A-MARK"), KNOWN_MARKS)
    reparsed = evaluate_reviewed_connection_for_automation(
        outcome.rebuilt_package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )
    assert reparsed.automation_gate_result.decision == outcome.decision
    assert reparsed.validation_passed == outcome.validation_passed
    assert reparsed.reviewed_assembly is not None
    assert outcome.rebuilt_package.supplement.connected_member_marks == list(KNOWN_MARKS)


def test_the_selection_records_the_answer_and_the_reviewers_evidence():
    """The submitted set and the reviewer's own evidence are recorded through the existing
    HumanResolution/task record; provenance is assigned by the existing package builder."""
    _collection, built = _built()
    task = _tasks(built.connection_tasks[0])[TASK_SELECT_MEMBER]
    built = _resolve(built, task, KNOWN_MARKS, evidence="sheet D15, page 15")
    resolved = _tasks(built.connection_tasks[0])[TASK_SELECT_MEMBER]
    assert resolved.resolution is not None
    assert tuple(resolved.resolution.answer) == KNOWN_MARKS
    assert resolved.resolution.evidence == "sheet D15, page 15"


# ======================================================================================
# 6. A CONFIRMATION CANNOT OVERWRITE THE EXPLICIT MEMBER SELECTION.
# ======================================================================================
def test_a_confirmation_of_a_field_the_task_did_not_offer_is_refused():
    """The member set is never a confirmation. A hand-crafted CONFIRMED_FIELDS answer that
    names it alongside a real AI field is refused, so it cannot clear the selection."""
    from app.cad_engine.exception_resolution import (
        ANSWER_CONFIRMED_FIELDS,
        TASK_CONFIRM_AI_VALUES,
        ExceptionResolutionTask,
        HumanResolution,
    )
    from app.cad_engine.resolution_rerun import _refusal_reason

    task = ExceptionResolutionTask(
        task_id="T-CONFIRM",
        task_type=TASK_CONFIRM_AI_VALUES,
        blocker_codes=(),
        question="Confirm the offered AI value.",
        current_ai_value=(("material", "300"),),
        answer_type=ANSWER_CONFIRMED_FIELDS,
        allowed_choices=(),
        evidence_requirement="",
    )
    refused = HumanResolution(
        "T-CONFIRM", TASK_CONFIRM_AI_VALUES, ANSWER_CONFIRMED_FIELDS,
        ("connected_member_marks",))
    reason = _refusal_reason(task, refused)
    assert reason is not None
    assert "not offered" in reason
    assert "connected_member_marks" in reason

    offered = HumanResolution(
        "T-CONFIRM", TASK_CONFIRM_AI_VALUES, ANSWER_CONFIRMED_FIELDS, ("material",))
    assert _refusal_reason(task, offered) is None
