"""M8G — AUTHORITATIVE ASSEMBLY MEMBERSHIP FOR REVIEWED PLACEMENTS.

WHAT THIS PROVES
================
A placement answer's `assembly_id` is a CLAIM, not membership. Every placed component must be
a row the project's authoritative `AssemblySchedule` states (or a row an approved membership
decision places in that assembly), with an uncontested source quantity. Unknown assemblies,
marks the assembly does not state, unresolved membership, conflicted quantities, unexpected
occurrences and duplicate occurrences are refused.

The route-level refusals here use an EXPLICIT synthetic test schedule. The genuine Selby
page-5 capture is also exercised to show that, today, it states NO assembly membership — so a
genuine-source placement acceptance correctly refuses and remains blocked on human input.

No database, Storage, migration or Git mutation occurs.
"""
from __future__ import annotations

import pytest

import app.production_review_resolution as resolution
from app.cad_engine.assembly_schedule import assembly_schedule
from app.cad_engine.component_placements import (
    PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED,
    PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN,
    PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED,
    PLACEMENT_PROBLEM_UNEXPECTED,
    AssemblyComponentPlacement,
    bind_component_placements_to_assembly,
)
from app.cad_engine.member_assembly_membership_decisions import (
    DECISION_RESOLVED_DOCUMENT,
    DECISION_UNRESOLVED,
    MemberAssemblyMembershipDecision,
    project_membership_decisions,
)
from app.production_review_resolution import (
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP,
    ResolutionRouteRefused,
)
from app.cad_engine.assembly_schedule import AssemblyScheduleRow
from tests.m8g_synthetic_schedule import synthetic_schedule
from tests.test_real_world_m8d_placement_production_acceptance import (
    ASSEMBLY_ID,
    FRAME_ID,
    _drive,
)

REFERENCE = "ASSY-M8G"
CITATION = "SYNTHETIC M8G CONTRACT VALUE — not a reviewed drawing decision"


def _record(mark: str, *, kind="MEMBER", occurrence=1, assembly=REFERENCE,
            project="PROJ-M8G") -> AssemblyComponentPlacement:
    return AssemblyComponentPlacement(
        project_id=project, assembly_id=assembly,
        component_id=f"{kind}:{mark}", component_kind=kind, component_mark=mark,
        occurrence=occurrence, decision_state="SUPPLIED",
        rationale="SYNTHETIC M8G test", review_revision=1, reviewer="test-reviewer",
        frame_id=FRAME_ID, x_mm=0.0, y_mm=0.0, z_mm=0.0,
        rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
        placement_provenance="HUMAN_SUPPLEMENTED",
        geometry_provenance="HUMAN_REVIEWED", source_citation=CITATION,
    )


def _bind(records, marks, *, quantities=None, check_occurrences=True):
    return bind_component_placements_to_assembly(
        records,
        schedule=synthetic_schedule(REFERENCE, marks, quantities=quantities),
        known_components={record.component_id: record.component_kind
                          for record in records},
        check_occurrences=check_occurrences)


# ======================================================================================
# 1. Pure binding rules.
# ======================================================================================
class TestBinding:
    def test_a_stated_component_with_a_source_quantity_binds(self):
        records = (_record("M1"),)
        problems, expected = _bind(records, ("M1",), quantities={"M1": 2})
        assert problems == ()
        assert expected == {"MEMBER:M1": 2}

    def test_an_unknown_assembly_states_no_membership(self):
        problems = bind_component_placements_to_assembly(
            (_record("M1"),), schedule=None,
            known_components={"MEMBER:M1": "MEMBER"})[0]
        assert any(problem.startswith(PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED)
                   for problem in problems)

    def test_a_mark_the_assembly_does_not_state_is_refused(self):
        problems, _ = _bind((_record("M9"),), ("M1",))
        assert any(problem.startswith(PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED)
                   and "MARK_NOT_STATED" in problem for problem in problems)

    def test_mark_casing_is_source_exact(self):
        problems, _ = _bind((_record("m1"),), ("M1",))
        assert any("MARK_NOT_STATED" in problem for problem in problems)

    def test_unresolved_membership_is_refused(self):
        schedule = synthetic_schedule(REFERENCE, ("M1",))
        row = schedule.rows[0]
        import dataclasses
        schedule = dataclasses.replace(
            schedule, rows=(dataclasses.replace(
                row, membership_state="UNRESOLVED",
                membership_reason="CONFLICTING_ASSEMBLY",
                stated_assemblies=("A1", "A2")),))
        problems, _ = bind_component_placements_to_assembly(
            (_record("M1"),), schedule=schedule,
            known_components={"MEMBER:M1": "MEMBER"})
        assert any("CONFLICTING_ASSEMBLY" in problem for problem in problems)

    def test_a_conflicted_quantity_is_refused_not_defaulted(self):
        schedule = synthetic_schedule(REFERENCE, ("M1",))
        row = schedule.rows[0]
        import dataclasses
        schedule = dataclasses.replace(
            schedule, rows=(dataclasses.replace(
                row, unresolved_conflicts=("quantity: 2 vs 1",)),))
        problems, _ = bind_component_placements_to_assembly(
            (_record("M1"),), schedule=schedule,
            known_components={"MEMBER:M1": "MEMBER"})
        assert any(problem.startswith(PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN)
                   for problem in problems)

    def test_an_occurrence_above_the_source_quantity_is_refused(self):
        problems, _ = _bind((_record("M1", occurrence=2),), ("M1",))
        assert any(problem.startswith(PLACEMENT_PROBLEM_UNEXPECTED)
                   for problem in problems)

    def test_the_request_boundary_can_check_membership_without_occurrences(self):
        problems, _ = _bind(
            (_record("M1", occurrence=2),), ("M1",), check_occurrences=False)
        assert problems == ()


# ======================================================================================
# 2. Membership decisions: a later retraction supersedes an earlier approval.
# ======================================================================================
def _decision(*, revision, kind, approved):
    return MemberAssemblyMembershipDecision(
        member_mark="PL032", captured_references=("A006", "1"),
        decision_kind=kind, rationale="SYNTHETIC M8G decision",
        review_revision=revision, reviewer="test-reviewer",
        approved_assembly_reference=approved,
        evidence_document_id="doc-1" if kind == DECISION_RESOLVED_DOCUMENT else None,
        evidence_page=44 if kind == DECISION_RESOLVED_DOCUMENT else None,
    )


def test_a_later_unresolved_decision_retracts_an_earlier_approval():
    approval = _decision(
        revision=1, kind=DECISION_RESOLVED_DOCUMENT, approved="A006")
    retraction = _decision(revision=2, kind=DECISION_UNRESOLVED, approved=None)
    projection = project_membership_decisions((approval, retraction))
    assert projection.approved_for("PL032", "A006") is None
    assert projection.conflicting_marks() == ()
    assert projection.latest_revision("PL032") == 2


# ======================================================================================
# 3. Route-level refusals with an explicit synthetic schedule.
# ======================================================================================
def test_a_placement_naming_an_unstated_assembly_is_refused_before_recording(
        monkeypatch, tmp_path):
    with pytest.raises(ResolutionRouteRefused) as refused:
        _drive(monkeypatch, tmp_path, schedule_mapping={})
    assert refused.value.code == RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP
    assert "PLACEMENT_ASSEMBLY_NOT_STATED" in str(refused.value)


def test_a_component_the_test_assembly_does_not_state_is_refused(
        monkeypatch, tmp_path):
    with pytest.raises(ResolutionRouteRefused) as refused:
        _drive(
            monkeypatch, tmp_path,
            schedule_mapping={ASSEMBLY_ID: synthetic_schedule(
                ASSEMBLY_ID, ("M1",))})
    assert refused.value.code == RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP
    assert "PLACEMENT_MEMBERSHIP_UNRESOLVED" in str(refused.value)


# ======================================================================================
# 4. The genuine Selby page-5 capture states no assembly membership.
# ======================================================================================
def test_an_answered_task_cannot_override_its_structured_assembly():
    from app.cad_engine.connection_review_snapshot import (
        ReviewSnapshot,
        ReviewSnapshotItem,
    )
    from app.production_review.project_workflow_resumption import (
        RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
        ResumptionRefused,
        component_placement_recorded_assemblies,
    )

    item = ReviewSnapshotItem(
        review_package_id="RP-0001", connection_id="C-1", decision="AUTO",
        output_status="GENERATED", verification_status="VERIFIED",
        last_processed_revision=1, blocker_codes=(), warning_codes=(),
        ai_readings={}, evidence={}, provenance={},
        tasks=({
            "task_id": "RP-0001-T09",
            "task_type": "PROVIDE_COMPONENT_PLACEMENTS",
            "answer_type": "COMPONENT_PLACEMENTS_VALUE",
            "assembly_reference": "ASSY-TASK",
            "resolution": {
                "answer_type": "COMPONENT_PLACEMENTS_VALUE",
                "answer": {"assembly_id": "ASSY-ANSWER", "components": [
                    {"component_id": "MEMBER:M1", "component_kind": "MEMBER",
                     "component_mark": "M1", "occurrence": 1,
                     "decision_state": "UNRESOLVED",
                     "rationale": "SYNTHETIC M8G",
                     "unresolved_dofs": ["x", "y", "z"]}],
                },
                "evidence": "SYNTHETIC M8G evidence",
            },
        },),
        generated_files=())
    snapshot = ReviewSnapshot(
        project_id="PROJ-M8G", review_revision=1, project_status="READY",
        evidence_identity={}, evidence_run_ids=(), items=(item,))
    with pytest.raises(ResumptionRefused) as refused:
        component_placement_recorded_assemblies((snapshot,))
    assert refused.value.code == RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY


def test_a_recorded_artifact_without_an_answer_is_not_reused(
        monkeypatch, tmp_path):
    from tests.test_real_world_m8e_placement_package_artifact import _drive
    from tests.test_real_world_m8d_placement_production_acceptance import (
        OWNER, PROJECT,
    )
    from types import SimpleNamespace
    import hashlib

    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    entry = dict(store.recorded_kwargs[-1]["stage_evidence"][package_id][
        "placement_artifact"])
    entry.pop("answer", None)
    content = artifacts.storage_object.objects[entry["durable_path"]]
    local = tmp_path / "recorded.pdf"
    local.write_bytes(content)
    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, hashlib.sha256(content).hexdigest()))
    resolved = SimpleNamespace(connection_records=(
        SimpleNamespace(recorded_stage_evidence={
            "placement_artifact": entry}),))
    assert resolution._recorded_placement_view(
        resolved, index=0, project_id=PROJECT, package_id=package_id,
        user_id=OWNER, working_root=tmp_path, artifact_client=None) is None


def test_the_genuine_selby_page_5_capture_states_no_assembly_membership():
    from tests.test_real_world_selby_sheet_005_complete import _page5_capture

    schedule = assembly_schedule("005", (_page5_capture(),))
    assert schedule.rows == ()
    problems, expected = bind_component_placements_to_assembly(
        (_record("005", assembly="005"),), schedule=schedule,
        known_components={"MEMBER:005": "MEMBER"})
    assert expected == {}
    assert any(problem.startswith(PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED)
               for problem in problems)
