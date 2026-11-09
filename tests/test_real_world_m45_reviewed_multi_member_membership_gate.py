"""M45 — THE REVIEWED-ASSEMBLY MEMBERSHIP GATE ON THE CONNECTION PIPELINE.

WHAT THIS PROVES
================
A connection's members are explicit review answers, but the connection pipeline did not consult
the project's ASSEMBLY membership evidence. A member whose sources disagree about its assembly
(``A006`` versus ``1``) could therefore be confirmed as a connected member and pass every geometry
check without any membership decision being recorded.

The gate added here is OPT-IN: a caller that names no assembly is the pre-existing request and is
unchanged. When a caller supplies the project's composed ``AssemblySchedule``, every connected
member must be placed in THAT assembly by an explicit source statement or by a recorded membership
decision for the same assembly. Nothing is chosen, inferred, merged or repaired.

WHAT IT DOES NOT CLAIM
======================
A passing gate is automation readiness only. It is not engineering approval, structural adequacy,
code compliance or fabrication readiness. The valid fixture's AUTO decision means the genuine
7D/7J/7N -> 7A/7I -> 7O -> 7R path passed and 7Z decided AUTO; the scope statement still says so.
"""
from __future__ import annotations

import pytest

from app.cad_engine.assembly_schedule import (
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    AssemblySchedule,
    AssemblyScheduleRow,
)
from app.cad_engine.automation_gate import (
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_REVIEW,
    AUTOMATION_GATE_SCOPE_STATEMENT,
)
from app.cad_engine.automation_pipeline import (
    PIPELINE_STAGE_MEMBER_CONTEXT,
    evaluate_reviewed_connection_for_automation,
)
from tests.test_automation_gate import _reviewed_package
from tests.test_automation_pipeline import _member_placements, _member_rows
from tests.test_real_multi_member_cad import make_multi_member_matcher

ASSEMBLY = "A006"
DIMS = {"REAL-UB-CAD-001": ("310UB40", 4000), "L2": ("250PFC", 3000)}


def _row(
    mark,
    *,
    state="EXPLICIT",
    reason="EXPLICIT_SOURCE_STATEMENT",
    stated=(ASSEMBLY,),
    approved=None,
    section=None,
    length=None,
    quantity=1,
    drawing_tokens=(),
):
    """One schedule row, with the dimensions the fixture's members actually carry."""
    default_section, default_length = DIMS.get(mark, ("250PFC", 3000))
    return AssemblyScheduleRow(
        mark=mark,
        section=section or default_section,
        length_mm=default_length if length is None else length,
        quantity=quantity,
        grade="300",
        membership_state=state,
        membership_reason=reason,
        stated_assemblies=tuple(stated),
        statements=(f"source states {mark} in {', '.join(stated) or 'no assembly'}",),
        conflicts=(),
        unit_weight_kg_per_m=None,
        total_weight_kg=None,
        drawing_tokens=tuple(drawing_tokens) or (mark,),
        approved_membership=approved,
    )


def _schedule(*rows, assembly=ASSEMBLY, state=ASSEMBLY_SCHEDULE_COMPLETE):
    return AssemblySchedule(assembly_reference=assembly, rows=tuple(rows), state=state)


def _run(schedule=None):
    return evaluate_reviewed_connection_for_automation(
        _reviewed_package(),
        member_rows=_member_rows(),
        member_placements=_member_placements(),
        section_matcher=make_multi_member_matcher(),
        assembly_schedule=schedule,
    )


def _assert_membership_blocked(result, *needles):
    assert result.validation_passed is False
    assert result.validation_failure is not None
    assert result.validation_failure.stage == PIPELINE_STAGE_MEMBER_CONTEXT
    assert result.reviewed_assembly is None
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_REVIEW
    for needle in needles:
        assert needle in result.validation_failure.message, result.validation_failure.message


# ======================================================================================
# 1. A CONFLICTED MEMBERSHIP CANNOT PASS THE CONNECTION GATE.
# ======================================================================================
def test_conflicting_membership_cannot_pass_the_connection_gate():
    schedule = _schedule(
        _row("REAL-UB-CAD-001"),
        _row("L2", state="UNRESOLVED", reason="CONFLICTING_ASSEMBLY",
             stated=(ASSEMBLY, "1")),
        state=ASSEMBLY_SCHEDULE_CONFLICTED,
    )
    _assert_membership_blocked(_run(schedule), "L2", "CONFLICTING_ASSEMBLY", ASSEMBLY)


def test_unreviewed_membership_cannot_pass_the_connection_gate():
    schedule = _schedule(
        _row("REAL-UB-CAD-001"),
        _row("L2", state="UNRESOLVED", reason="NO_ASSEMBLY_REFERENCE", stated=()),
        state=ASSEMBLY_SCHEDULE_CONFLICTED,
    )
    _assert_membership_blocked(_run(schedule), "L2", "NO_ASSEMBLY_REFERENCE")


def test_a_connected_member_absent_from_the_assembly_schedule_is_refused():
    schedule = _schedule(_row("REAL-UB-CAD-001"))
    _assert_membership_blocked(_run(schedule), "L2", "not stated")


def test_an_approval_for_another_assembly_is_refused():
    schedule = _schedule(
        _row("REAL-UB-CAD-001"),
        _row("L2", state="UNRESOLVED", reason="CONFLICTING_ASSEMBLY",
             stated=(ASSEMBLY, "1"), approved="1"),
        state=ASSEMBLY_SCHEDULE_CONFLICTED,
    )
    _assert_membership_blocked(_run(schedule), "L2", "approved for assembly '1'")


def test_an_unresolved_spelling_collision_covering_a_connected_member_is_refused():
    schedule = _schedule(
        _row("REAL-UB-CAD-001"),
        _row("L2"),
        _row("l2", section="250PFC", length=3000),
        state=ASSEMBLY_SCHEDULE_CONFLICTED,
    )
    _assert_membership_blocked(_run(schedule), "spelling collision", "L2")


# ======================================================================================
# 2. A REVIEWED MEMBERSHIP DECISION AND A SETTLED SCHEDULE STILL REACH THE NEXT STAGE.
# ======================================================================================
def test_a_recorded_membership_decision_for_this_assembly_permits_the_connection():
    """The sources still disagree; the HUMAN decision for THIS assembly settles it. The gate
    consumes the existing record and does not rewrite the captured statements."""
    schedule = _schedule(
        _row("REAL-UB-CAD-001"),
        _row("L2", state="UNRESOLVED", reason="CONFLICTING_ASSEMBLY",
             stated=(ASSEMBLY, "1"), approved=ASSEMBLY),
    )
    result = _run(schedule)
    assert result.validation_passed is True
    assert result.validation_failure is None
    assert result.reviewed_assembly is not None
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO


def test_a_complete_explicit_schedule_does_not_change_the_valid_connection():
    result = _run(_schedule(_row("REAL-UB-CAD-001"), _row("L2")))
    assert result.validation_passed is True
    assert result.reviewed_assembly is not None
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO


def test_no_named_assembly_is_the_pre_existing_path():
    result = _run(None)
    assert result.validation_passed is True
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO


# ======================================================================================
# 3. THE GATE INFERS NO ENGINEERING APPROVAL OR FABRICATION READINESS.
# ======================================================================================
def test_the_gate_infers_no_engineering_approval_or_fabrication_readiness():
    result = _run(_schedule(_row("REAL-UB-CAD-001"), _row("L2")))
    assert result.automation_gate_result.decision == AUTOMATION_DECISION_AUTO
    assert "engineering approval" in AUTOMATION_GATE_SCOPE_STATEMENT.lower()
    assert "fabrication readiness" in AUTOMATION_GATE_SCOPE_STATEMENT.lower()
    assert not hasattr(result.automation_gate_result, "engineering_approved")
    assert not hasattr(result.automation_gate_result, "fabrication_ready")
