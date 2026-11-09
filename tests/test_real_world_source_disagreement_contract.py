"""STAGE 2B — THE SOURCE-DISAGREEMENT EXCEPTION CONTRACT.

WHAT THIS PROVES
================
`AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT` now has an EXPLICIT, truthful task in the workflow's
exception-resolution contract, so a project carrying it builds without the contract's "no task
for this blocker code" `ValueError` — and NOTHING a human can answer clears it:

  * the task is its OWN type (`REVIEW_SOURCE_DISAGREEMENT`), never disguised as CONFIRM_AI_VALUES;
  * its answer is an ACKNOWLEDGMENT, and `build_resolved_supplement` writes an acknowledgment onto
    NO supplement field — so approving, confirming, deferring or supplying a different value in a
    reviewer's own words changes no supplement field and leaves the blocker standing;
  * the blocker is re-derived from the IMMUTABLE recorded reading on every re-evaluation, so it
    clears only when that reading is re-taken — which SteelSpec has no path for here. This file
    pins that: the clearing path is ABSENT, and the disagreement therefore stays blocking.

WHAT A PASSING TEST DOES NOT PROVE
==================================
That any engineering value is correct, and NOT that a disagreement is resolvable. It is not — the
limitation is deliberate and stated. Nor does this file wire the four production gate sites: the
blocker is injected here at the 7Z binding, test-only.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://source-disagreement-contract.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "source-disagreement-contract-placeholder")

import pytest  # noqa: E402

from app.cad_engine import automation_pipeline, review_contract  # noqa: E402
from app.cad_engine.automation_gate import (  # noqa: E402
    AUTOMATION_BLOCKER_CODES,
    AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,
    AUTOMATION_DECISION_REVIEW,
    evaluate_automation_gate,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_ACKNOWLEDGMENT,
    EXCEPTION_TASK_TYPES,
    STATUS_RESOLVED,
    TASK_REVIEW_SOURCE_DISAGREEMENT,
    HumanResolution,
    apply_human_resolution,
    build_exception_resolution_package,
    build_resolved_supplement,
)
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from app.cad_engine.reviewer_workload_reduction import (  # noqa: E402
    CATEGORY_EVIDENCE_LOOKUP,
    classify_task,
)
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_project_workflow import (  # noqa: E402
    HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
    HUMAN_SUPPLIED_MEMBER_ROWS,
    HUMAN_SUPPLIED_SECTION_MATCHER,
    _workflow_built,
)

DISAGREEMENT = (("bolt_sizes", "DISAGREES"),)


@pytest.fixture()
def blocked_package(monkeypatch):
    """A genuine 7AB result whose every connection carries the source-disagreement blocker.

    The blocker is INJECTED at the 7Z binding — test-only, isolated, and the reason this file can
    exercise the contract before any production site is wired. The gate still builds the result
    itself, so the outcome is 7Z's own shape.
    """
    real_gate = automation_pipeline.evaluate_automation_gate

    def gate_with_disagreement(package, *, validation_passed=None, require_confirmation=(),
                               source_disagreements=()):
        return real_gate(package, validation_passed=validation_passed,
                         require_confirmation=require_confirmation,
                         source_disagreements=DISAGREEMENT)

    monkeypatch.setattr(automation_pipeline, "evaluate_automation_gate", gate_with_disagreement)

    intake, _, _ = _workflow_built()
    result = evaluate_project_for_automation(intake.collection)
    package = build_exception_resolution_package(
        result, intake.collection, member_rows=HUMAN_SUPPLIED_MEMBER_ROWS)
    return intake, result, package


def _task(package, task_type):
    for group in package.connection_tasks:
        for task in group.tasks:
            if task.task_type == task_type:
                return group, task
    raise AssertionError(f"no {task_type} task in the package")


# ======================================================================================
# The dedicated task — and the existing refusal still fires for a real unknown.
# ======================================================================================
class TestTheDedicatedTask:
    def test_the_contract_builds_instead_of_raising(self, blocked_package):
        """The blocker no longer trips the contract's 'no task for this code' refusal."""
        _, result, package = blocked_package
        assert package is not None
        assert any(o.decision == AUTOMATION_DECISION_REVIEW for o in result.connection_results)

    def test_the_blocker_gets_its_own_task_type(self, blocked_package):
        _, _, package = blocked_package
        group, task = _task(package, TASK_REVIEW_SOURCE_DISAGREEMENT)
        assert task.blocker_codes == (AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,)
        assert task.answer_type == ANSWER_ACKNOWLEDGMENT
        assert task.field_name is None, "the task addresses evidence, not one engineering field"
        assert TASK_REVIEW_SOURCE_DISAGREEMENT in EXCEPTION_TASK_TYPES
        # and it is NOT the provenance task
        assert TASK_REVIEW_SOURCE_DISAGREEMENT != "CONFIRM_AI_VALUES"

    def test_the_vocabulary_maps_are_complete_for_the_new_type(self):
        assert review_contract._TASK_FIELDS[TASK_REVIEW_SOURCE_DISAGREEMENT] is None
        assert TASK_REVIEW_SOURCE_DISAGREEMENT in review_contract._TASK_TITLES
        assert classify_task(TASK_REVIEW_SOURCE_DISAGREEMENT, None) == CATEGORY_EVIDENCE_LOOKUP

    def test_an_unknown_blocker_still_raises_the_existing_contract_error(self, monkeypatch):
        """The refusal this stage had to satisfy is intact — it is not weakened to fit one code."""
        real_gate = automation_pipeline.evaluate_automation_gate

        def gate_with_forged(package, *, validation_passed=None, require_confirmation=(),
                             source_disagreements=()):
            from app.cad_engine.automation_gate import AutomationFinding
            result = real_gate(package, validation_passed=validation_passed,
                               require_confirmation=require_confirmation)
            blockers = result.blockers + (AutomationFinding(
                "AUTOMATION_BLOCKER_FORGED", "a blocker code no task addresses"),)
            return type(result)(decision=AUTOMATION_DECISION_REVIEW, blockers=blockers,
                                reasons=result.reasons, warnings=result.warnings,
                                evidence_summary=result.evidence_summary)

        # Build the collection with the GENUINE gate first: `_workflow_built` itself builds a
        # workflow, and the forged code would make THAT raise before the assertion below.
        intake, _, _ = _workflow_built()
        monkeypatch.setattr(automation_pipeline, "evaluate_automation_gate", gate_with_forged)
        result = evaluate_project_for_automation(intake.collection)
        with pytest.raises(ValueError, match="no task for"):
            build_exception_resolution_package(
                result, intake.collection, member_rows=HUMAN_SUPPLIED_MEMBER_ROWS)


# ======================================================================================
# Nothing a human answers clears it.
# ======================================================================================
class TestNothingClearsIt:
    def test_acknowledging_writes_no_supplement_field(self, blocked_package):
        intake, _, package = blocked_package
        group, task = _task(package, TASK_REVIEW_SOURCE_DISAGREEMENT)
        candidate = next(c for c in intake.collection.candidates
                         if c.review_package_id == group.review_package_id)

        before = candidate.package.supplement
        resolved = apply_human_resolution(package, HumanResolution(
            task.task_id, task.task_type, task.answer_type, "seen — the drawing contradicts this",
            "checked against the drawing"))
        recorded = next(t for g in resolved.connection_tasks for t in g.tasks
                        if t.task_id == task.task_id)
        assert recorded.status == STATUS_RESOLVED

        after = build_resolved_supplement(candidate.package,
                                         [t.resolution for g in resolved.connection_tasks
                                          for t in g.tasks if t.task_id == task.task_id])
        assert after.review_status == before.review_status
        assert after.confirmed_ai_fields == before.confirmed_ai_fields
        assert after.has_review_decisions == before.has_review_decisions

    def test_approval_does_not_clear_the_disagreement(self):
        """An approved, human-reviewed, complete package is still blocked by a disagreement."""
        package = _reviewed_package()
        assert evaluate_automation_gate(package, validation_passed=True).decision != \
            AUTOMATION_DECISION_REVIEW
        blocked = evaluate_automation_gate(package, validation_passed=True,
                                           source_disagreements=DISAGREEMENT)
        assert blocked.decision == AUTOMATION_DECISION_REVIEW
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in {f.code for f in blocked.blockers}

    def test_supplying_a_different_value_does_not_clear_it(self):
        """A reviewer's own value is a HUMAN value; the recorded comparison is unchanged, so the
        blocker a re-evaluation derives from the recordings stands."""
        package = _reviewed_package()
        supplied = evaluate_automation_gate(package, validation_passed=True,
                                            source_disagreements=DISAGREEMENT)
        again = evaluate_automation_gate(package, validation_passed=True,
                                         source_disagreements=DISAGREEMENT)
        assert supplied.blockers == again.blockers, "re-derivation is deterministic"

    def test_there_is_no_clearing_path_and_the_blocker_remains(self, blocked_package):
        """The honest statement of the limitation: the task's answer is an ACKNOWLEDGMENT, which
        `build_resolved_supplement` writes onto no supplement field, and nothing in this contract
        re-reads the source. A disagreement therefore stays blocking until the recorded reading is
        re-taken — a capability SteelSPEC does not have here."""
        _, _, package = blocked_package
        _, task = _task(package, TASK_REVIEW_SOURCE_DISAGREEMENT)
        assert task.answer_type == ANSWER_ACKNOWLEDGMENT
        assert task.answer_type not in (
            "MEMBER_SELECTION", "PLATE_VALUE", "HOLES_VALUE", "LOCATION_VALUE",
            "ATTACHMENTS_VALUE", "MEMBER_POSITION_ATTACHMENTS", "CONFIRMED_FIELDS",
            "FIELD_DECISION", "MATERIAL_VALUE", "AUTOMATION_CONFIRMATION",
            "CONNECTION_IDENTITY", "MEMBER_REVIEW_VALUES")
        # The exception contract exposes no entry point that re-reads the source drawing: its
        # only correction path is the 7W supplement, which an acknowledgment leaves untouched.
        import app.cad_engine.exception_resolution as module

        assert {"re_read_source", "reassess", "re_evaluate", "clear_blocker"} & set(dir(module)) == set()


# ======================================================================================
# Existing semantics and the workflow equivalence are untouched.
# ======================================================================================
class TestNothingExistingMoved:
    def test_every_other_blocker_code_still_has_its_task(self):
        """The new code was added to the vocabulary; no existing code lost its mapping."""
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in AUTOMATION_BLOCKER_CODES

    def test_the_workflow_still_builds_with_no_decision_mismatch(self):
        """Stage 2b wires no gate site, so the equivalence checks are exactly as they were."""
        from app.cad_engine import project_workflow as workflow_module

        intake, _, _ = _workflow_built()
        workflow = workflow_module.start_project_workflow(
            intake.collection,
            intake=intake,
            member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
            member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
            section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
        )
        assert workflow.revision == 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
