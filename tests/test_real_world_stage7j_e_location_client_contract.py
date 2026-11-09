"""STAGE 7J-E — THE LOCATION FRAME CLIENT CONTRACT.

WHAT THIS PROVES
================
The frame that a reviewed location must name is EXPOSED on the existing project-scoped
review-read response, the location answer's contract is DECLARED to clients (units + the frame
rule), and the resolution route REFUSES a location answer that does not name the current frame
with 409 / `RESOLUTION_REFUSED_LOCATION_FRAME` — before the workspace, the resolver, or any
persistence runs.

  * the review-read response carries `coordinate_frame` in ONE state vocabulary, and a project
    with no current frame, more than one, or an unreadable store states that rather than being
    given a frame;
  * `PAYLOAD_SHAPES[LOCATION_VALUE]` includes `frame_id`, and the served task payload carries the
    units and the frame rule;
  * a missing or stale `frame_id` is refused with 409 and the code, and NOTHING is reached: no
    workspace, no resolver, no store, no revision;
  * a valid `frame_id` passes the guard to the existing resolution path;
  * the guard runs AFTER the project/package identity checks, so a bad package is still refused
    as itself;
  * a frame change between display and submission is refused rather than rebound.

Everything runs offline with test doubles; no database, no live write, no external fixture.
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://stage7j-e-contract.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7j-e-placeholder")

import pytest  # noqa: E402

import app.main as main_module  # noqa: E402
import app.production_coordinate_frames as frame_surface  # noqa: E402
import app.production_review_resolution as route  # noqa: E402
from app.cad_engine import connection_locations  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_ACKNOWLEDGMENT,
    ANSWER_LOCATION_VALUE,
    HumanResolution,
)
from app.cad_engine.project_coordinate_frames import (  # noqa: E402
    FRAME_STATE_AMBIGUOUS,
    FRAME_STATE_CURRENT,
    FRAME_STATE_NONE_DECLARED,
    FRAME_STATE_NOT_READ,
    FRAME_STATE_UNREADABLE,
)
from app.production_review_wire import (  # noqa: E402
    ANSWER_PAYLOAD_NOTES,
    PAYLOAD_SHAPES,
    workflow_wire,
)

PROJECT = "P-LOC"
FRAME_ID = "F1"


def _frame_row(frame_id=FRAME_ID, *, current=True, name="Site grid frame"):
    return {"id": frame_id, "project_id": PROJECT, "frame_revision": 1, "name": name,
            "origin_description": "grid A/1", "x_axis_description": "east",
            "y_axis_description": "north", "z_axis_description": "up", "units": "mm",
            "rotation_units": "degrees", "handedness": "RIGHT_HANDED", "rationale": "datum",
            "declared_by": "reviewer", "current": current, "recorded_at": "2026-10-13"}


def _stub_frame_rows(monkeypatch, rows, *, raises=None):
    def _read(project_id, *, client=None):
        if raises is not None:
            raise raises
        return tuple(rows)
    monkeypatch.setattr(frame_surface, "current_frame_rows_for_project", _read)
    monkeypatch.setattr(connection_locations, "current_frame_rows_for_project", _read)


# ======================================================================================
# 1-3 — the review-read contract.
# ======================================================================================
class TestTheReviewReadExposesTheFrame:
    def test_the_current_frame_is_exposed_with_its_identity_and_conventions(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [_frame_row()])
        block = frame_surface.current_frame_wire(PROJECT)
        assert block == {"state": FRAME_STATE_CURRENT, "frame_id": FRAME_ID,
                         "name": "Site grid frame", "units": "mm",
                         "rotation_units": "degrees", "handedness": "RIGHT_HANDED"}

    def test_no_declared_frame_is_stated_not_invented(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [])
        block = frame_surface.current_frame_wire(PROJECT)
        assert block["state"] == FRAME_STATE_NONE_DECLARED and block["frame_id"] is None

    def test_two_current_frames_are_ambiguous_not_chosen(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [_frame_row("F1"), _frame_row("F2")])
        block = frame_surface.current_frame_wire(PROJECT)
        assert block["state"] == FRAME_STATE_AMBIGUOUS and block["frame_id"] is None

    def test_an_unreadable_frame_store_is_unreadable_not_absent(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [], raises=RuntimeError("the frame store could not be read"))
        block = frame_surface.current_frame_wire(PROJECT)
        assert block["state"] == FRAME_STATE_UNREADABLE

    def test_the_review_read_carries_the_frame_block(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [_frame_row()])
        wire = workflow_wire(_review(), coordinate_frame=frame_surface.current_frame_wire(PROJECT))
        assert wire["coordinate_frame"]["frame_id"] == FRAME_ID

    def test_a_caller_that_did_not_ask_reports_not_read(self):
        wire = workflow_wire(_review())
        assert wire["coordinate_frame"]["state"] == FRAME_STATE_NOT_READ
        assert wire["coordinate_frame"]["frame_id"] is None

    def test_the_read_route_passes_the_project_scoped_frame(self):
        source = Path(main_module.__file__).read_text()
        assert "coordinate_frame=current_frame_wire(project_id)" in source


class TestTheLocationAnswerContract:
    def test_the_shape_declares_frame_id(self):
        assert PAYLOAD_SHAPES[ANSWER_LOCATION_VALUE] == (
            "mapping",
            ("x", "y", "z", "rotation_x", "rotation_y", "rotation_z", "frame_id"),
        )

    def test_the_notes_state_the_units_and_the_frame_rule(self):
        notes = ANSWER_PAYLOAD_NOTES[ANSWER_LOCATION_VALUE]
        assert set(notes["units"].values()) == {"mm", "degrees"}
        assert "CURRENT" in notes["frame_id"] or "current" in notes["frame_id"]
        assert "RESOLUTION_REFUSED_LOCATION_FRAME" in notes["frame_id"]

    def test_the_served_task_payload_carries_the_notes(self):
        task = SimpleNamespace(
            task_id="RP-1-T08", task_type="TASK_PROVIDE_LOCATION", title="Location",
            description="", field="location", required=True, resolved=False, current_value=None,
            allowed_options=(), evidence_requirement="", resolution_value=None,
            resolution_evidence=None, answer_type=ANSWER_LOCATION_VALUE,
        )
        from app.production_review_wire import _task_wire
        payload = _task_wire(task)["answer_payload"]
        assert payload["kind"] == "mapping" and "frame_id" in payload["fields"]
        units = payload["notes"]["units"]
        assert units["x"] == "mm" and units["rotation_z"] == "degrees"
        # A type with no notes is unchanged.
        task.answer_type = "SOMETHING_NEW"
        assert _task_wire(task)["answer_payload"] == {"kind": "UNKNOWN", "fields": []}


# ======================================================================================
# 4 — the route: status, code, and the side effects a refusal must NOT have.
# ======================================================================================
class _Stop(Exception):
    """Raised by a spy to stop the route once the point under test has been reached."""


def _location_resolution(answer):
    return HumanResolution(task_id="RP-1-T08", task_type="TASK_PROVIDE_LOCATION",
                           answer_type=ANSWER_LOCATION_VALUE, answer=answer, evidence="")


_NO_FRAME = object()


def _answer(frame_id=_NO_FRAME):
    answer = {"x": 1000.0, "y": 2000.0, "z": 3000.0,
              "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0}
    if frame_id is not _NO_FRAME:
        answer["frame_id"] = frame_id
    return answer


def _run_route(monkeypatch, resolutions, *, frame_rows, package_id="RP-1"):
    """Call the route's `_resolve` with every later stage replaced by a spy that records itself."""
    calls: list[str] = []

    # The RESUMED workflow always carries RP-1; the REQUESTED package is the argument, so a
    # request for a package the workflow does not carry is refused by the identity check.
    monkeypatch.setattr(route, "resume_project_workflow", lambda *a, **k: _resumed("RP-1"))
    monkeypatch.setattr(route, "validate_resolution_task_ownership", lambda **k: None)
    monkeypatch.setattr(route, "task_index_from_exception_package", lambda package: {})

    def _workspace(*a, **k):
        calls.append("connection_workspace")
        raise _Stop()

    def _resolver(*a, **k):
        calls.append("resolve_project_connection")
        raise _Stop()

    monkeypatch.setattr(route, "connection_workspace", _workspace)
    monkeypatch.setattr(route, "resolve_project_connection", _resolver)
    monkeypatch.setattr(route, "_review_store", lambda: calls.append("store") or object())
    _stub_frame_rows(monkeypatch, frame_rows)

    request = route.ResolutionRequest(expected_revision=0, resolutions=tuple(resolutions))
    try:
        route._resolve(
            binding=SimpleNamespace(project_id=PROJECT), package_id=package_id, request=request,
            working_root=Path("/tmp"), artifact_client=None, review_client=None,
            pointer_client=None, section_matcher=None, repository=None, history=None,
        )
    except _Stop:
        return "REACHED", calls
    except route.ResolutionRouteRefused as refused:
        return refused.code, calls
    return "NO_RAISE", calls


def _resumed(package_id):
    return SimpleNamespace(
        workflow=SimpleNamespace(exception_package=object(),
                                 connections=(SimpleNamespace(package_id=package_id),)),
        head_revision=0,
    )


class TestTheRouteRefusal:
    def test_a_missing_frame_is_refused_before_any_side_effect(self, monkeypatch):
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer())],
                                 frame_rows=[_frame_row()])
        assert code == route.RESOLUTION_REFUSED_LOCATION_FRAME
        assert calls == []          # no workspace, no resolver, no store

    def test_a_stale_frame_is_refused_before_any_side_effect(self, monkeypatch):
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer("OLD"))],
                                 frame_rows=[_frame_row("F1")])
        assert code == route.RESOLUTION_REFUSED_LOCATION_FRAME and calls == []

    def test_no_current_frame_refuses_a_location_answer(self, monkeypatch):
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer("F1"))],
                                 frame_rows=[])
        assert code == route.RESOLUTION_REFUSED_LOCATION_FRAME and calls == []

    def test_a_valid_frame_reaches_the_existing_resolution_path(self, monkeypatch):
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer(FRAME_ID))],
                                 frame_rows=[_frame_row()])
        assert code == "REACHED" and calls == ["connection_workspace"]

    def test_a_non_location_answer_is_not_affected(self, monkeypatch):
        other = HumanResolution(task_id="RP-1-T01", task_type="TASK_REVIEW_VALIDATION",
                                answer_type=ANSWER_ACKNOWLEDGMENT, answer="ok", evidence="")
        code, calls = _run_route(monkeypatch, [other], frame_rows=[])
        assert code == "REACHED" and calls == ["connection_workspace"]

    def test_project_and_package_identity_checks_still_run_first(self, monkeypatch):
        # A package that is not a connection of the resumed workflow is refused AS ITSELF, even
        # though the location answer would also be refused.
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer())],
                                 frame_rows=[_frame_row()], package_id="RP-UNKNOWN")
        assert code == route.RESOLUTION_REFUSED_NO_SUCH_CONNECTION and calls == []

    def test_the_status_is_409_and_the_code_is_in_the_vocabulary(self):
        refused = route.ResolutionRouteRefused(route.RESOLUTION_REFUSED_LOCATION_FRAME, "stale")
        assert main_module._status_for_route_refusal(refused) == 409
        assert route.RESOLUTION_REFUSED_LOCATION_FRAME in route.RESOLUTION_REFUSALS

    def test_an_unclassified_fault_is_still_500_not_a_client_conflict(self):
        refused = route.ResolutionRouteRefused("SOMETHING_ELSE", "an internal fault")
        assert main_module._status_for_route_refusal(refused) == 500

    def test_a_refusal_body_carries_the_code_and_reason(self):
        detail = main_module._route_refusal_detail(route.RESOLUTION_REFUSED_LOCATION_FRAME, "stale")
        assert detail["refusal"] == route.RESOLUTION_REFUSED_LOCATION_FRAME
        assert detail["reason"] == "stale"

    def test_the_route_still_imports_no_cad_engine_vocabulary(self):
        import ast
        imported = set()
        for node in ast.walk(ast.parse(Path(main_module.__file__).read_text())):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.cad_engine"):
                imported.add(node.module)
        assert imported == {"app.cad_engine.project_workflow"}


# ======================================================================================
# The refreshed retry and the legacy answer.
# ======================================================================================
class TestRetryAndLegacy:
    def test_a_refreshed_submission_with_the_new_frame_succeeds(self, monkeypatch):
        # The reviewer refreshed: the page now shows F2, so the resubmission names F2 and passes.
        code, calls = _run_route(monkeypatch, [_location_resolution(_answer("F2"))],
                                 frame_rows=[_frame_row("F1", current=False), _frame_row("F2")])
        assert code == "REACHED" and "connection_workspace" in calls

    def test_a_legacy_unbound_answer_is_still_unavailable(self, monkeypatch):
        _stub_frame_rows(monkeypatch, [_frame_row()])
        from app.cad_engine.connection_review_snapshot import ReviewSnapshot, ReviewSnapshotItem
        from app.engineering_data.connection_review_repository import (
            REVIEW_STATE_RECORDED, RecordedReviewState,
        )
        item = ReviewSnapshotItem(
            review_package_id="RP-1", connection_id="c1", decision="REVIEW",
            output_status=None, verification_status=None, last_processed_revision=1,
            blocker_codes=(), warning_codes=(), ai_readings={}, evidence={}, provenance={},
            tasks=({"task_id": "RP-1-T08", "task_type": "TASK_PROVIDE_LOCATION",
                    "answer_type": ANSWER_LOCATION_VALUE,
                    "resolution": {"task_id": "RP-1-T08", "task_type": "TASK_PROVIDE_LOCATION",
                                   "answer_type": ANSWER_LOCATION_VALUE,
                                   "answer": _answer(), "evidence": ""}},),
            generated_files=(),
        )
        snapshot = ReviewSnapshot(project_id=PROJECT, review_revision=1, project_status="X",
                                  evidence_identity={}, evidence_run_ids=(), items=(item,))
        monkeypatch.setattr(connection_locations, "read_connection_review_state",
                            lambda project_id, *, client=None: RecordedReviewState(
                                project_id=PROJECT, code=REVIEW_STATE_RECORDED,
                                snapshot=snapshot, revisions=(1,)))
        read = connection_locations.connection_locations_for_project(PROJECT)
        record = read.by_package["RP-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_FRAME_MISSING and record.location is None


# ======================================================================================
# A minimal review double for the wire functions.
# ======================================================================================
def _review():
    return SimpleNamespace(
        project_id=PROJECT, view=None, persisted_view=None, persisted_revisions=(),
        recorded_evidence_run_ids=(), persisted_code="NO_PERSISTED_CONNECTION_REVIEW_STATE",
        refusal_code=None, refusal_detail=None, identity=(), coverage=(), capture_runs=(),
        evidence_quality=(), member_evidence=(), connections=(), limitations=(),
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
