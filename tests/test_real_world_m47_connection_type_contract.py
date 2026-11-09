"""M47 — THE REVIEWED CONNECTION-TYPE CONTRACT AND GEOMETRY GATE.

WHAT THIS PROVES
================
The captured `connection_type` was a generic descriptor, and the 7D adapter hard-coded
END_PLATE without consulting it. A captured WELDED connection could therefore enter the
END_PLATE geometry path without any reviewed type decision.

The reviewed type is now a REQUIRED engineering field with its own closed vocabulary and a
dedicated SELECT_CONNECTION_TYPE task. The pipeline gates on it before any geometry:
- BOLTED enters END_PLATE;
- BOLTED_AND_WELDED enters END_PLATE for its bolted component, with any weld kept as a
  DISTINCT reviewed requirement (never inferred, never modelled);
- a pure WELDED joint has no compatible implementation and blocks by name;
- a missing/unreviewed type blocks.

The captured generic descriptor is preserved verbatim in the report and never promoted by
confirmation. Weld type/size/face/length/extent is never inferred.

WHAT THIS DOES NOT DO
=====================
It does not build a welded-connection geometry engine, and it records no real A006 decision.
"""
from __future__ import annotations

import pytest

from app.cad_engine.automation_gate import (
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    PIPELINE_STAGE_CONNECTION_TYPE,
    PIPELINE_STAGE_MEMBER_CONTEXT,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_review_package import (
    ai_connection_to_extraction,
    build_review_report,
    create_review_package,
)
from app.cad_engine.exception_resolution import (
    ANSWER_CONNECTION_TYPE_VALUE,
    TASK_CONFIRM_AI_VALUES,
    TASK_REVIEW_SPECIFICATION,
    TASK_REVIEW_VALIDATION,
    TASK_SELECT_CONNECTION_TYPE,
    _validate_payload,
    apply_human_resolution,
)
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_BOLTED,
    CONNECTION_TYPE_BOLTED_AND_WELDED,
    CONNECTION_TYPE_WELDED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    REVIEWED_CONNECTION_TYPES,
)
from app.cad_engine.weld_requirements import validate_weld_requirement
from tests.test_automation_gate import KNOWN_MARKS, _reviewed_supplement
from tests.test_automation_pipeline import _member_placements, _member_rows
from tests.test_real_multi_member_cad import make_multi_member_matcher
from tests.test_real_world_m45_reviewed_multi_member_membership_gate import _row, _schedule
from tests.test_resolution_rerun import _seven_ad_package, _tasks, _rerun


SYN_ASSEMBLY = "SYN-ASSEMBLY"


def _package(*, captured="bolted", reviewed=None):
    """A fully reviewed package whose ONLY variable is the connection type."""
    welds = [{"type": "fillet", "size_mm": 6}] if "weld" in captured else []
    extraction = ai_connection_to_extraction({
        "detail_reference": "D15", "grid_reference": "A-B/2",
        "connects_members": ["REAL-UB-CAD-001", "L2"],
        "connection_type": captured,
        "bolts": [{"quantity": None, "size": "M20", "grade": "8.8"}],
        "plates": [{"type": "end_plate", "thickness_mm": 12, "width_mm": 180, "depth_mm": 250}],
        "welds": welds, "confidence": 72,
    }, source_page=15)
    return create_review_package(
        extraction, _reviewed_supplement(connection_type=reviewed), known_member_marks=KNOWN_MARKS,
    )


def _run(package):
    return evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
    )


def _entry(package, field):
    return next(e for e in build_review_report(package).entries if e.field == field)


def _resolved_outcome(package):
    collection, built = _seven_ad_package(package)
    tasks = _tasks(built.connection_tasks[0])
    for task_type in (TASK_REVIEW_SPECIFICATION, TASK_REVIEW_VALIDATION):
        if task_type in tasks:
            built = apply_human_resolution(
                built,
                _human_resolution(tasks[task_type], None),
            )
    return _rerun(built, collection).outcomes[0]


def _human_resolution(task, answer, evidence=""):
    from app.cad_engine.exception_resolution import HumanResolution
    return HumanResolution(task.task_id, task.task_type, task.answer_type, answer,
                           evidence=evidence)


# ======================================================================================
# 1. VALID END_PLATE CONNECTIONS KEEP THEIR EXISTING PATH.
# ======================================================================================
def test_a_valid_reviewed_bolted_connection_reaches_the_end_plate_path():
    package = _package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED)
    result = _run(package)
    assert result.validation_passed is True
    assert result.validation_failure is None
    assert result.reviewed_assembly is not None
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert result.specification.connection_type == CONNECTION_TYPE_BOLTED
    assert _entry(package, "connection_type").ai_value == "bolted"
    assert _entry(package, "connection_type").provenance == PROVENANCE_HUMAN_SUPPLEMENTED


def test_bolted_and_welded_uses_end_plate_with_the_weld_kept_separate():
    package = _package(captured="welded and bolted",
                       reviewed=CONNECTION_TYPE_BOLTED_AND_WELDED)
    result = _run(package)
    assert result.validation_passed is True
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    # The weld is NOT inferred into a requirement or geometry.
    assert result.specification.weld_requirement is None
    report = build_review_report(package)
    assert "weld_requirement" not in report.provenance
    assert _entry(package, "connection_type").ai_value == "welded and bolted"


# ======================================================================================
# 2. AN UNRESOLVED TYPE REMAINS BLOCKED.
# ======================================================================================
def test_an_unresolved_connection_type_blocks_at_the_named_stage():
    result = _run(_package(captured="bolted", reviewed=None))
    assert result.validation_passed is False
    assert result.validation_failure is not None
    assert result.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    assert "has not been reviewed" in result.validation_failure.message
    assert result.reviewed_assembly is None
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW


# ======================================================================================
# 3. A WELDED TYPE CANNOT REACH END_PLATE WITHOUT A COMPATIBLE IMPLEMENTATION.
# ======================================================================================
def test_a_reviewed_welded_type_blocks_before_geometry():
    package = _package(captured="welded", reviewed=CONNECTION_TYPE_WELDED)
    result = _run(package)
    assert result.validation_passed is False
    assert result.validation_failure is not None
    assert result.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    assert "no compatible welded-connection geometry implementation" in \
        result.validation_failure.message
    assert CONNECTION_TYPE_WELDED in result.validation_failure.message
    assert result.reviewed_assembly is None
    # The captured descriptor and the reviewer's explicit type are both visible.
    assert _entry(package, "connection_type").ai_value == "welded"
    assert _entry(package, "connection_type").current_value == CONNECTION_TYPE_WELDED


def test_a_captured_welded_type_proceeds_only_through_an_explicit_reviewed_type():
    """A captured WELDED descriptor is not converted automatically. It proceeds only when a
    reviewer explicitly records a compatible reviewed type; the captured value is preserved."""
    package = _package(captured="welded", reviewed=CONNECTION_TYPE_BOLTED)
    result = _run(package)
    assert result.validation_passed is True
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert result.specification.connection_type == CONNECTION_TYPE_BOLTED
    entry = _entry(package, "connection_type")
    assert entry.ai_value == "welded"
    assert entry.current_value == CONNECTION_TYPE_BOLTED
    assert entry.provenance == PROVENANCE_HUMAN_SUPPLEMENTED


# ======================================================================================
# 4. THE TYPE TASK SHOWS THE CAPTURED VALUE AND OFFERS THE CLOSED VOCABULARY.
# ======================================================================================
def test_the_type_task_presents_the_captured_value_and_the_reviewed_choices():
    _collection, built = _seven_ad_package(_package(captured="welded", reviewed=None))
    tasks = _tasks(built.connection_tasks[0])
    task = tasks[TASK_SELECT_CONNECTION_TYPE]
    assert task.answer_type == ANSWER_CONNECTION_TYPE_VALUE
    assert task.current_ai_value == "welded"
    assert task.allowed_choices == REVIEWED_CONNECTION_TYPES
    assert task.field_name == "connection_type"
    assert "Captured source connection type: 'welded'" in task.evidence_requirement
    assert "page 15" in task.evidence_requirement
    assert "WELDED has no compatible geometry implementation" in task.evidence_requirement
    assert "never inferred" in task.evidence_requirement
    # The captured generic descriptor is never offered for confirmation.
    if TASK_CONFIRM_AI_VALUES in tasks:
        assert "connection_type" not in dict(tasks[TASK_CONFIRM_AI_VALUES].current_ai_value)


def test_an_unknown_or_captured_spelling_is_not_a_valid_reviewed_type():
    for value in ("welded", "END_PLATE", "", None):
        with pytest.raises(ValueError, match="requires one of"):
            _validate_payload(ANSWER_CONNECTION_TYPE_VALUE, value)


# ======================================================================================
# 5. WELD REQUIREMENTS STAY DISTINCT AND ARE NEVER FABRICATED.
# ======================================================================================
def test_a_missing_weld_requirement_is_not_fabricated():
    package = _package(captured="welded and bolted",
                       reviewed=CONNECTION_TYPE_BOLTED_AND_WELDED)
    result = _run(package)
    assert result.specification.weld_requirement is None
    assert "weld_requirement" not in build_review_report(package).provenance


def test_a_malformed_weld_requirement_is_refused():
    with pytest.raises(ValueError):
        validate_weld_requirement(
            weld_type="fillet", size_mm=0, all_round=False, default_scope=True,
            source_drawing="D15", source_page=15, source_notes_block=None)
    with pytest.raises(ValueError, match="must name its source"):
        validate_weld_requirement(
            weld_type="fillet", size_mm=6, all_round=False, default_scope=True,
            source_drawing=None, source_page=None, source_notes_block=None)


# ======================================================================================
# 6. MEMBER SELECTION AND THE INDEPENDENT MEMBERSHIP GATE STILL APPLY.
# ======================================================================================
def test_a_bolted_connection_still_blocks_on_unresolved_assembly_membership():
    package = _package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED)
    schedule = _schedule(
        _row("REAL-UB-CAD-001", stated=(SYN_ASSEMBLY,)),
        _row("L2", state="UNRESOLVED", reason="CONFLICTING_ASSEMBLY",
             stated=(SYN_ASSEMBLY, "1")),
        assembly=SYN_ASSEMBLY,
    )
    result = evaluate_reviewed_connection_for_automation(
        package,
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
        assembly_schedule=schedule,
    )
    assert result.validation_passed is False
    assert result.validation_failure.stage == PIPELINE_STAGE_MEMBER_CONTEXT
    assert "L2" in result.validation_failure.message


# ======================================================================================
# 7. RERUN AND THE PAIRED RE-OBTAIN DECIDE IDENTICALLY.
# ======================================================================================
def test_rerun_and_re_obtain_agree_for_a_valid_bolted_connection():
    outcome = _resolved_outcome(_package(captured="bolted", reviewed=CONNECTION_TYPE_BOLTED))
    assert outcome.decision == AUTOMATION_DECISION_AUTO
    reparsed = _run(outcome.rebuilt_package)
    assert reparsed.automation_gate_result.decision == outcome.decision
    assert reparsed.validation_passed == outcome.validation_passed


def test_rerun_and_re_obtain_agree_for_a_blocked_welded_connection():
    outcome = _resolved_outcome(_package(captured="welded", reviewed=CONNECTION_TYPE_WELDED))
    assert outcome.decision == AUTOMATION_DECISION_REVIEW
    assert outcome.validation_failure is not None
    assert outcome.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
    reparsed = _run(outcome.rebuilt_package)
    assert reparsed.automation_gate_result.decision == outcome.decision
    assert reparsed.validation_failure.stage == PIPELINE_STAGE_CONNECTION_TYPE
