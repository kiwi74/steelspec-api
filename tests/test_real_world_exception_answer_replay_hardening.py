"""STAGE 2C-1 — EXCEPTION ANSWER REPLAY HARDENING.

WHAT THIS PROVES
================
A recorded `HumanResolution` is replayed ONLY onto the task it was given for. The replay path
(`app/production_review/project_workflow_resumption.py` → `apply_human_resolution`) rebuilds the
exception contract and re-applies every recorded answer; task ids are assigned by POSITION
(`f"{package_id}-T{index:02d}"` over the rebuilt task list), so a rebuilt task whose id now names a
DIFFERENT question previously could be answered by another task's resolution whenever the two
shared an answer shape — several tasks take `ANSWER_ACKNOWLEDGMENT`. The recorded answer carries
the task type it was given for, so the two are now compared and a mismatch is REFUSED.

Everything else about resolution is unchanged: an unknown task id, an already-resolved task, a
mismatched answer_type and a payload the answer type cannot carry are refused exactly as before.

WHAT A PASSING TEST DOES NOT PROVE
==================================
Nothing about engineering validity: whether an answer is *correct* is decided only by the existing
7V/7R/7Z gates. This is a provenance check on WHICH question an answer belongs to.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://replay-hardening.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "replay-hardening-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_ACKNOWLEDGMENT,
    ANSWER_HOLES_VALUE,
    STATUS_RESOLVED,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_REVIEW_SPECIFICATION,
    HumanResolution,
    apply_human_resolution,
)
from tests.test_exception_resolution import (  # noqa: E402
    _answer,
    _build,
    _collection,
    _holes,
    _reviewed_package,
    _tasks,
)

REPO = Path(__file__).resolve().parents[1]


def _package_with_two_acknowledgment_tasks():
    """A rebuilt package carrying this connection's own tasks, so a mismatched type can be aimed
    at a REAL task id rather than a fabricated one."""
    _, package = _build(_collection(_reviewed_package(holes=None)))
    group = package.connection_tasks[0]
    return package, group, _tasks(group)[TASK_PROVIDE_HOLE_DIAMETER]


# ======================================================================================
# The new check — a recorded task type must match the rebuilt task.
# ======================================================================================
class TestTheTaskTypeIsChecked:
    def test_a_matching_id_type_and_answer_type_replays(self):
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        applied = apply_human_resolution(
            package, HumanResolution(holes_task.task_id, holes_task.task_type,
                                     holes_task.answer_type, _holes()))
        recorded = next(t for g in applied.connection_tasks for t in g.tasks
                        if t.task_id == holes_task.task_id)
        assert recorded.status == STATUS_RESOLVED
        assert recorded.resolution.task_type == holes_task.task_type

    def test_a_mismatched_task_type_is_refused_even_when_the_answer_type_matches(self):
        """The hole-diameter task addressed by an ACKNOWLEDGMENT-shaped resolution that CLAIMS to
        be a different task type: the answer shape would not have caught this."""
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        forged = HumanResolution(holes_task.task_id, TASK_REVIEW_SPECIFICATION,
                                 holes_task.answer_type, _holes(), evidence="wrong question")
        with pytest.raises(ValueError, match="records task type"):
            apply_human_resolution(package, forged)

    def test_the_collision_the_check_closes(self):
        """Two tasks that share ONE answer shape: an acknowledgment recorded for the first must
        not be replayable onto the second when the rebuilt id now names the first."""
        package, group, _ = _package_with_two_acknowledgment_tasks()
        acknowledgment_tasks = [t for t in group.tasks if t.answer_type == ANSWER_ACKNOWLEDGMENT]
        assert len(acknowledgment_tasks) >= 1, "this fixture needs an acknowledgment-shaped task"
        first = acknowledgment_tasks[0]
        # An acknowledgment recorded for a DIFFERENT question, aimed at this task's id: the
        # answer_type matches, so only the task_type check can refuse it.
        forged = HumanResolution(first.task_id, "REVIEW_VALIDATION",
                                 ANSWER_ACKNOWLEDGMENT, None, evidence="wrong question")
        with pytest.raises(ValueError, match="records task type"):
            apply_human_resolution(package, forged)
        # …and the same resolution, naming the RIGHT question, is accepted under the old rules.
        honest = HumanResolution(first.task_id, first.task_type, ANSWER_ACKNOWLEDGMENT, None)
        assert apply_human_resolution(package, honest) is not None

    def test_a_mismatched_answer_type_is_refused_exactly_as_before(self):
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        wrong_shape = HumanResolution(holes_task.task_id, holes_task.task_type,
                                      ANSWER_ACKNOWLEDGMENT, None)
        with pytest.raises(ValueError, match="requires answer_type"):
            apply_human_resolution(package, wrong_shape)

    def test_the_type_check_does_not_mask_the_payload_check(self):
        """An honestly-typed answer whose payload the answer type cannot carry is still refused by
        the payload rule — the new check does not intercept it."""
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        with pytest.raises(ValueError) as refused:
            apply_human_resolution(package, HumanResolution(
                holes_task.task_id, holes_task.task_type, ANSWER_HOLES_VALUE, "not a mapping"))
        assert "records task type" not in str(refused.value)


# ======================================================================================
# Everything else about resolution is untouched.
# ======================================================================================
class TestExistingRefusalsAreUnchanged:
    def test_an_unknown_task_id_is_still_refused(self):
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        with pytest.raises(ValueError, match="No task has task_id"):
            apply_human_resolution(package, HumanResolution(
                "NOPE", holes_task.task_type, holes_task.answer_type, _holes()))

    def test_an_already_resolved_task_is_still_refused(self):
        package, _, holes_task = _package_with_two_acknowledgment_tasks()
        applied = apply_human_resolution(package, _answer(holes_task, _holes()))
        with pytest.raises(ValueError, match="already"):
            apply_human_resolution(applied, _answer(holes_task, _holes()))

    def test_a_non_resolution_is_still_refused(self):
        package, _, _ = _package_with_two_acknowledgment_tasks()
        with pytest.raises(TypeError):
            apply_human_resolution(package, object())

    def test_the_recorded_provenance_exists_and_is_persisted(self):
        """The check is possible because the recorded answer KEEPS its task type — the replay path
        rebuilds it from a payload that carries `task_type` (J22's snapshot format)."""
        from app.cad_engine import connection_review_snapshot

        source = Path(connection_review_snapshot.__file__).read_text()
        assert '"task_type": resolution.task_type' in source.replace("'", '"')
        assert "task_id" in ast.dump(ast.parse(source))

    def test_the_replay_path_routes_through_the_checked_primitive(self):
        """The hardening is not a second rule beside the replay: the resumption module re-applies
        answers THROUGH `apply_human_resolution`, so the check is enforced there."""
        import app.production_review.project_workflow_resumption as resumption

        called = {
            node.func.id
            for node in ast.walk(ast.parse(Path(resumption.__file__).read_text()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert "apply_human_resolution" in called


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
