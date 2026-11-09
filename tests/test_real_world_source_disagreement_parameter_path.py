"""STAGE 2C-2 — THE SOURCE-DISAGREEMENT PARAMETER PATH ACROSS A/B AND C/D.

WHAT THIS PROVES
================
The four audited gate sites can be handed a package-keyed source-disagreement mapping as PLAIN
DATA, and each decision-equivalence pair receives IDENTICAL inputs:

  * A  `evaluate_project_for_automation` (7AB's own per-candidate pipeline call)
  * B  the paired `evaluate_reviewed_connection_for_automation` in `start_project_workflow`
  * C  `rerun_connection_after_resolutions` (the 7AD-rebuilt package)
  * D  the paired `evaluate_reviewed_connection_for_automation` in `resolve_project_connection`

Nothing here COMPUTES the mapping: no reconstruction, resumption or resolution route supplies it
(that is the next stage). This file proves the path and its safety properties — an omitted or empty
mapping changes nothing; a named disagreement reaches the named connection and BOTH members of each
pair; a mis-keyed mapping is refused rather than landing on an unrelated connection; and no
`WorkflowStageFailureError` arises from a pair receiving different inputs.

WHAT A PASSING TEST DOES NOT PROVE
==================================
Nothing about engineering correctness, and nothing about a production project: no production
document has recorded expectations, so the mapping is empty for every real project today.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://source-disagreement-params.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "source-disagreement-params-placeholder")

import pytest  # noqa: E402

from app.cad_engine import project_workflow as workflow_module  # noqa: E402
from app.cad_engine.automation_gate import (  # noqa: E402
    AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.project_automation import evaluate_project_for_automation  # noqa: E402
from tests.test_project_workflow import (  # noqa: E402
    CANDIDATE_IDS,
    HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
    HUMAN_SUPPLIED_MEMBER_ROWS,
    HUMAN_SUPPLIED_SECTION_MATCHER,
    _resolve,
    _workflow_built,
)

DISAGREEMENT = (("bolt_sizes", "DISAGREES"),)


def _started(**kwargs):
    """The genuine revision-0 workflow, started with the caller's own disagreements."""
    intake, _, _ = _workflow_built()
    workflow = workflow_module.start_project_workflow(
        intake.collection,
        intake=intake,
        member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
        member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
        section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
        **kwargs,
    )
    return intake, workflow


# ======================================================================================
# Omitted / empty — nothing changes.
# ======================================================================================
class TestAnAbsentMappingChangesNothing:
    def test_the_project_evaluation_is_identical(self):
        intake, _, _ = _workflow_built()
        assert evaluate_project_for_automation(intake.collection) == \
            evaluate_project_for_automation(intake.collection, source_disagreements_by_package_id={})

    def test_the_workflow_decides_exactly_as_before(self):
        _, plain = _started()
        _, with_empty = _started(source_disagreements_by_package_id={})
        assert {c.package_id: c.decision for c in plain.connections} == \
               {c.package_id: c.decision for c in with_empty.connections}


# ======================================================================================
# A / B — one input, both sites.
# ======================================================================================
class TestTheOriginalCandidatePath:
    def test_the_named_connection_reaches_A_and_B_and_the_pairs_agree(self):
        named = CANDIDATE_IDS[0]
        intake, _, _ = _workflow_built()

        # A — 7AB's own per-candidate evaluation carries the blocker for the named connection.
        result = evaluate_project_for_automation(
            intake.collection, source_disagreements_by_package_id={named: DISAGREEMENT})
        outcome = next(o for o in result.connection_results if o.review_package_id == named)
        assert outcome.decision == AUTOMATION_DECISION_REVIEW
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in {b.code for b in outcome.blockers}

        # B — the workflow starts with NO WorkflowStageFailureError, i.e. the paired re-obtain
        # decided as 7AB did, and the connection's state carries the same blocker.
        workflow = workflow_module.start_project_workflow(
            intake.collection,
            intake=intake,
            member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
            member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
            section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
            source_disagreements_by_package_id={named: DISAGREEMENT},
        )
        state = next(c for c in workflow.connections if c.package_id == named)
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in set(state.blockers)

    def test_a_different_connection_is_untouched(self):
        named = CANDIDATE_IDS[0]
        intake, _, _ = _workflow_built()
        baseline = {o.review_package_id: o.decision
                    for o in evaluate_project_for_automation(intake.collection).connection_results}
        after = {o.review_package_id: o.decision for o in evaluate_project_for_automation(
            intake.collection, source_disagreements_by_package_id={named: DISAGREEMENT}
        ).connection_results}
        for package_id in CANDIDATE_IDS[1:]:
            assert after[package_id] == baseline[package_id], package_id

    def test_a_mis_keyed_mapping_is_refused(self):
        intake, _, _ = _workflow_built()
        with pytest.raises(ValueError, match="unknown review_package_id"):
            evaluate_project_for_automation(
                intake.collection,
                source_disagreements_by_package_id={"NOT-A-CONNECTION": DISAGREEMENT})

    def test_a_mis_keyed_mapping_blocks_no_connection(self):
        """The refusal happens BEFORE any candidate is evaluated, so no connection is left
        carrying a disagreement that was never stated for it."""
        intake, _, _ = _workflow_built()
        with pytest.raises(ValueError):
            workflow_module.start_project_workflow(
                intake.collection,
                intake=intake,
                member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
                member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
                section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
                source_disagreements_by_package_id={"NOT-A-CONNECTION": DISAGREEMENT},
            )


# ======================================================================================
# C / D — the rebuilt package, and the two agreeing.
# ======================================================================================
class TestTheRebuiltPackagePath:
    def test_the_named_connection_reaches_C_and_D_and_the_pairs_agree(self, tmp_path):
        named = CANDIDATE_IDS[0]
        _, _, built, workflow = _start_sequence()
        baseline = _resolve(workflow, built, named, tmp_path)
        state = next(c for c in baseline.connections if c.package_id == named)

        _, _, built2, workflow2 = _start_sequence()
        with_disagreement = _resolve(
            workflow2, built2, named, tmp_path,
            source_disagreements_by_package_id={named: DISAGREEMENT})
        blocked = next(c for c in with_disagreement.connections if c.package_id == named)

        # The fixture must genuinely resolve this connection PAST REVIEW, or the flip below would
        # be vacuous.
        assert state.decision != AUTOMATION_DECISION_REVIEW, \
            "this fixture must resolve the named connection to a non-REVIEW decision"
        # No WorkflowStageFailureError at either resolution: C and D received the SAME input. The
        # decision flips to REVIEW because the blocker reached the rerun (C) and the re-obtain (D).
        assert blocked.decision == AUTOMATION_DECISION_REVIEW
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in set(blocked.blockers)
        assert blocked.decision != state.decision

    def test_a_mapping_naming_another_connection_does_not_block_this_one(self, tmp_path):
        named = CANDIDATE_IDS[0]
        other = CANDIDATE_IDS[1]
        _, _, built, workflow = _start_sequence()
        baseline = _resolve(workflow, built, named, tmp_path)

        _, _, built2, workflow2 = _start_sequence()
        other_named = _resolve(workflow2, built2, named, tmp_path,
                               source_disagreements_by_package_id={other: DISAGREEMENT})
        resolved = next(c for c in other_named.connections if c.package_id == named)

        assert resolved.decision == next(
            c for c in baseline.connections if c.package_id == named).decision
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT not in set(resolved.blockers)


def _start_sequence():
    """The genuine revision-0 workflow, ready to resolve a connection."""
    intake, _, built = _workflow_built()
    workflow = workflow_module.start_project_workflow(
        intake.collection,
        intake=intake,
        member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
        member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
        section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
    )
    return intake, workflow, built, workflow


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
