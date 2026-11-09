"""STAGE 7J — EXPLICIT CONNECTION LOCATION IN PROJECT SPACE.

WHAT THIS PROVES
================
A connection's reviewed location is represented as ONE typed record that is explicitly bound to
its project, its connection (review package + connection id) and the project's ONE declared
coordinate frame — and read from the project's CURRENT recorded review revision:

  * a recorded, valid location under a declared frame reads RECORDED, carrying the exact numbers
    and the frame's OWN units/handedness/origin, with HUMAN_SUPPLEMENTED provenance;
  * a connection with no recorded location answer reads ABSENT and carries no coordinates;
  * a recorded answer that fails the EXISTING location contract (missing, non-numeric, boolean,
    non-finite, or not a mapping) reads UNAVAILABLE / INVALID_LOCATION, never a value;
  * an answer recorded while NO frame is in force reads UNAVAILABLE / NO_DECLARED_FRAME — the
    numbers are not project-space coordinates without a frame, so none is shown;
  * an unreadable review state, an unreconstructable snapshot, a mismatched project and a failed
    frame read all read UNAVAILABLE for the whole project;
  * the location is kept separate from any detail reference or member coordinate, and nothing
    claims geometric correctness.

Everything runs offline against the true dataclasses, with the project's own reads answered by
in-memory fakes. No drawing, external fixture, database, migration or write is touched. The real
`current_frame` (from `project_coordinate_frames`) is exercised unchanged.

READ-ONLY: nothing is persisted and nothing is written.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://stage7j-connection-location.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7j-placeholder")

import pytest  # noqa: E402

from app.cad_engine import connection_locations  # noqa: E402
from app.cad_engine.connection_review_snapshot import ReviewSnapshot, ReviewSnapshotItem  # noqa: E402
from app.cad_engine.exception_resolution import ANSWER_LOCATION_VALUE  # noqa: E402
from app.engineering_data.connection_review_repository import (  # noqa: E402
    NO_PERSISTED_CONNECTION_REVIEW_STATE,
    REVIEW_STATE_RECORDED,
    RecordedReviewState,
)

PROJECT = "P-LOC"
_NO_ANSWER = object()


# --------------------------------------------------------------------------------------
# Controlled review state and frame, built from the REAL dataclasses.
# --------------------------------------------------------------------------------------
def _location(x=1000.0, y=2000.0, z=3000.0, rx=0.0, ry=0.0, rz=90.0, frame_id="F1"):
    """One recorded location answer. Since STAGE 7J-B it names the frame it was measured in."""
    answer = {"x": x, "y": y, "z": z, "rotation_x": rx, "rotation_y": ry, "rotation_z": rz}
    if frame_id is not _NO_ANSWER:
        answer["frame_id"] = frame_id
    return answer


def _item(package_id, answer, *, connection_id="c1", revision=1):
    tasks = ()
    if answer is not _NO_ANSWER:
        tasks = ({
            "task_id": f"{package_id}-T01",
            "task_type": "LOCATION",
            "answer_type": ANSWER_LOCATION_VALUE,
            "resolution": {
                "task_id": f"{package_id}-T01",
                "task_type": "LOCATION",
                "answer_type": ANSWER_LOCATION_VALUE,
                "answer": answer,
                "evidence": "",
            },
        },)
    return ReviewSnapshotItem(
        review_package_id=package_id, connection_id=connection_id, decision="REVIEW",
        output_status=None, verification_status=None, last_processed_revision=revision,
        blocker_codes=(), warning_codes=(), ai_readings={}, evidence={}, provenance={},
        tasks=tasks, generated_files=(),
    )


def _item_multi(package_id, answers, *, connection_id="c1", revision=1):
    """One item carrying SEVERAL LOCATION resolutions — the ambiguous-answer case."""
    tasks = tuple(
        {
            "task_id": f"{package_id}-T{i:02d}",
            "task_type": "LOCATION",
            "answer_type": ANSWER_LOCATION_VALUE,
            "resolution": {
                "task_id": f"{package_id}-T{i:02d}",
                "task_type": "LOCATION",
                "answer_type": ANSWER_LOCATION_VALUE,
                "answer": answer,
                "evidence": "",
            },
        }
        for i, answer in enumerate(answers)
    )
    return ReviewSnapshotItem(
        review_package_id=package_id, connection_id=connection_id, decision="REVIEW",
        output_status=None, verification_status=None, last_processed_revision=revision,
        blocker_codes=(), warning_codes=(), ai_readings={}, evidence={}, provenance={},
        tasks=tasks, generated_files=(),
    )


def _state(items, *, revision=1, project=PROJECT, code=REVIEW_STATE_RECORDED):
    snapshot = None
    if items is not None:
        snapshot = ReviewSnapshot(
            project_id=project, review_revision=revision, project_status="INCOMPLETE",
            evidence_identity={}, evidence_run_ids=(), items=tuple(items),
        )
    return RecordedReviewState(project_id=PROJECT, code=code, snapshot=snapshot,
                              revisions=() if snapshot is None else (revision,))


def _frame_row(frame_id="F1", name="Site grid frame", *, current=True):
    return {"id": frame_id, "project_id": PROJECT, "frame_revision": 1, "name": name,
            "origin_description": "grid A/1 at finished floor level",
            "x_axis_description": "east along the grid", "y_axis_description": "north",
            "z_axis_description": "up", "units": "mm", "rotation_units": "degrees",
            "handedness": "RIGHT_HANDED", "rationale": "site datum", "declared_by": "reviewer",
            "current": current, "recorded_at": "2026-10-13"}


def _patch(monkeypatch, state, *, frame_rows=None, state_raises=None, latest=None,
           latest_raises=None, frame_raises=None):
    """Answer the connection-location reader's three project-scoped reads with controlled data.

    `frame_rows=None` (the default) means the ONE declared frame in force; an empty tuple means
    no frame is declared; two current rows exercise `current_frame`'s refusal to guess.
    """
    def _read(project_id, *, review_instance_id=None, client=None):
        if state_raises is not None:
            raise state_raises
        return state

    def _latest(project_id, *, review_instance_id=None, client=None):
        if latest_raises is not None:
            raise latest_raises
        return latest

    def _frames(project_id, *, client=None):
        if frame_raises is not None:
            raise frame_raises
        return (_frame_row(),) if frame_rows is None else tuple(frame_rows)

    monkeypatch.setattr(connection_locations, "read_connection_review_state", _read)
    monkeypatch.setattr(connection_locations, "latest_recorded_revision", _latest)
    monkeypatch.setattr(connection_locations, "current_frame_rows_for_project", _frames)


def _read(monkeypatch, state, **kwargs):
    _patch(monkeypatch, state, **kwargs)
    return connection_locations.connection_locations_for_project(PROJECT)


# ======================================================================================
# A recorded location is bound to project, connection and frame.
# ======================================================================================
class TestRecordedLocation:
    def test_a_recorded_location_is_bound_to_project_connection_and_frame(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())]))
        record = read.by_package["PKG-1"]
        assert read.available is True and read.review_revision == 1
        assert record.status == connection_locations.STATUS_RECORDED and record.is_recorded is True
        assert record.project_id == PROJECT
        assert record.review_package_id == "PKG-1" and record.connection_id == "c1"
        assert (record.location.x, record.location.y, record.location.z) == (1000.0, 2000.0, 3000.0)
        assert record.location.rotation_z == 90.0
        assert record.frame_id == "F1" and record.frame_name == "Site grid frame"
        assert record.frame_units == "mm" and record.frame_rotation_units == "degrees"
        assert record.frame_handedness == "RIGHT_HANDED"
        assert record.frame_origin_description == "grid A/1 at finished floor level"
        assert record.provenance == "HUMAN_SUPPLEMENTED" and record.reason is None

    def test_the_coordinates_are_exactly_as_recorded_never_re_derived(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(x=1234.5, z=-12.25))]))
        record = read.by_package["PKG-1"]
        assert record.location.x == 1234.5 and record.location.z == -12.25

    def test_the_units_are_the_declared_frames_own(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())]))
        record = read.by_package["PKG-1"]
        row = _frame_row()
        assert record.frame_units == row["units"]
        assert record.frame_rotation_units == row["rotation_units"]
        assert record.frame_handedness == row["handedness"]


# ======================================================================================
# Absent, invalid and unframed locations each say so, and carry NO coordinates.
# ======================================================================================
class TestAbsentInvalidAndUnframed:
    def test_a_connection_with_no_location_answer_is_absent(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _NO_ANSWER)]))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_ABSENT
        assert record.location is None and record.reason is None

    def test_a_missing_coordinate_is_unavailable_not_recorded(self, monkeypatch):
        answer = _location()
        del answer["z"]
        read = _read(monkeypatch, _state([_item("PKG-1", answer)]))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_INVALID_LOCATION
        assert record.location is None

    def test_a_non_finite_coordinate_is_unavailable(self, monkeypatch):
        for bad in (float("nan"), float("inf")):
            read = _read(monkeypatch, _state([_item("PKG-1", _location(x=bad))]))
            record = read.by_package["PKG-1"]
            assert record.status == connection_locations.STATUS_UNAVAILABLE
            assert record.reason == connection_locations.REASON_INVALID_LOCATION

    def test_a_boolean_coordinate_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(z=True))]))
        assert read.by_package["PKG-1"].reason == connection_locations.REASON_INVALID_LOCATION

    def test_a_non_mapping_answer_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", [1000.0, 2000.0, 3000.0])]))
        assert read.by_package["PKG-1"].reason == connection_locations.REASON_INVALID_LOCATION

    def test_a_recorded_answer_with_no_declared_frame_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())]), frame_rows=())
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_NO_DECLARED_FRAME
        assert record.location is None and record.frame_id is None

    def test_two_current_frames_are_refused_rather_than_guessed(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())]),
                     frame_rows=(_frame_row("F1"), _frame_row("F2")))
        assert read.by_package["PKG-1"].reason == connection_locations.REASON_NO_DECLARED_FRAME


# ======================================================================================
# STAGE 7J-B — the location is bound to the frame it named, compared with the frame in force.
# ======================================================================================
class TestFrameBinding:
    def test_a_bound_location_is_recorded_with_the_frame_it_named(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id="F1"))]))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_RECORDED
        assert record.frame_id == "F1" and record.location.x == 1000.0

    def test_invalidating_f1_and_declaring_f2_never_reinterprets_the_coordinates(self, monkeypatch):
        frames = (_frame_row("F1", current=False), _frame_row("F2", current=True))
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id="F1"))]), frame_rows=frames)
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_FRAME_NOT_CURRENT
        assert record.location is None and record.frame_id is None

    def test_a_same_named_replacement_frame_does_not_inherit_the_location(self, monkeypatch):
        frames = (_frame_row("F1", "Site grid frame", current=False),
                  _frame_row("F2", "Site grid frame", current=True))
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id="F1"))]), frame_rows=frames)
        assert read.by_package["PKG-1"].reason == connection_locations.REASON_FRAME_NOT_CURRENT

    def test_a_legacy_answer_with_no_frame_identity_is_never_bound_to_the_current_frame(self, monkeypatch):
        # The frame store is unreachable on purpose: a frameless answer is settled WITHOUT it.
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id=_NO_ANSWER))]),
                     frame_raises=RuntimeError("the frame store must not be read here"))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_FRAME_MISSING
        assert record.location is None and record.frame_id is None

    def test_a_non_string_frame_identity_is_unavailable(self, monkeypatch):
        for bad in (123, True, "", "   ", None):
            read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id=bad))]))
            assert read.by_package["PKG-1"].reason == connection_locations.REASON_FRAME_MISSING, bad

    def test_a_frame_identity_naming_no_frame_in_force_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id="F-OTHER"))]))
        record = read.by_package["PKG-1"]
        assert record.reason == connection_locations.REASON_FRAME_NOT_CURRENT
        assert record.location is None

    def test_the_binding_is_by_identity_not_by_recency(self, monkeypatch):
        # F2 exists but was invalidated; F1 — the frame the answer named — is the one in force.
        frames = (_frame_row("F2", current=False), _frame_row("F1", current=True))
        read = _read(monkeypatch, _state([_item("PKG-1", _location(frame_id="F1"))]), frame_rows=frames)
        assert read.by_package["PKG-1"].status == connection_locations.STATUS_RECORDED


# ======================================================================================
# STAGE 7J-B — no answer is ever selected silently.
# ======================================================================================
class TestAmbiguousAnswers:
    def test_two_location_answers_in_one_package_are_not_silently_selected(self, monkeypatch):
        read = _read(monkeypatch, _state([_item_multi("PKG-1", [_location(x=1.0), _location(x=9.0)])]))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_AMBIGUOUS_ANSWER
        assert record.location is None

    def test_a_repeated_package_id_item_is_not_silently_selected(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(x=1.0)),
                                          _item("PKG-1", _location(x=9.0))]))
        record = read.by_package["PKG-1"]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_AMBIGUOUS_ANSWER
        assert record.location is None

    def test_an_unusable_package_identity_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("", _location())]))
        record = read.by_package[""]
        assert record.status == connection_locations.STATUS_UNAVAILABLE
        assert record.reason == connection_locations.REASON_AMBIGUOUS_ANSWER
        assert record.location is None


# ======================================================================================
# Whole-project read failures fail closed; genuinely absent state does not.
# ======================================================================================
class TestReadFailures:
    def test_an_unreadable_review_state_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state(None),
                     state_raises=RuntimeError("the review store could not be read"))
        assert read.available is False and read.by_package == {}

    def test_a_recorded_revision_whose_snapshot_cannot_be_reconstructed_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state(None, code=NO_PERSISTED_CONNECTION_REVIEW_STATE), latest=4)
        assert read.available is False

    def test_a_genuinely_absent_review_state_has_no_recorded_locations(self, monkeypatch):
        read = _read(monkeypatch, _state(None, code=NO_PERSISTED_CONNECTION_REVIEW_STATE), latest=None)
        assert read.available is True and read.by_package == {} and read.review_revision is None

    def test_a_snapshot_of_another_project_is_refused(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())], project="P-OTHER"))
        assert read.available is False

    def test_a_frame_read_failure_is_unavailable(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location())]),
                     frame_raises=RuntimeError("the frame store could not be read"))
        assert read.available is False

    def test_the_frame_is_not_read_when_no_location_is_recorded(self, monkeypatch):
        # Every connection is ABSENT, so no frame is needed and a failing frame reader cannot leak.
        read = _read(monkeypatch, _state([_item("PKG-1", _NO_ANSWER)]),
                     frame_raises=RuntimeError("should never be read"))
        assert read.available is True
        assert read.by_package["PKG-1"].status == connection_locations.STATUS_ABSENT

    def test_the_read_is_scoped_to_the_project_it_was_asked_for(self, monkeypatch):
        seen = {}

        def _frames(project_id, *, client=None):
            seen["project_id"] = project_id
            return _frame_row()

        _patch(monkeypatch, _state([_item("PKG-1", _location())]))
        monkeypatch.setattr(connection_locations, "current_frame_rows_for_project", _frames)
        connection_locations.connection_locations_for_project(PROJECT)
        assert seen["project_id"] == PROJECT


# ======================================================================================
# Several connections together; separation from detail/member data; no correctness claim.
# ======================================================================================
class TestShapeAndClaims:
    def test_each_connection_is_reported_with_its_own_status(self, monkeypatch):
        read = _read(monkeypatch, _state([_item("PKG-1", _location(), connection_id="c1"),
                                          _item("PKG-2", _NO_ANSWER, connection_id="c2")]))
        assert set(read.by_package) == {"PKG-1", "PKG-2"}
        assert read.by_package["PKG-1"].status == connection_locations.STATUS_RECORDED
        assert read.by_package["PKG-2"].status == connection_locations.STATUS_ABSENT

    def test_the_record_carries_no_detail_reference_or_member_data(self):
        names = {field.name for field in dataclasses.fields(connection_locations.RecordedConnectionLocation)}
        for forbidden in ("detail_reference", "member_marks", "connected_member_marks",
                          "grid_reference", "source_page", "source_drawing_id", "member_length_mm"):
            assert forbidden not in names, forbidden

    def test_no_field_or_status_claims_correctness_or_readiness(self):
        names = {field.name for field in dataclasses.fields(connection_locations.RecordedConnectionLocation)}
        names |= {field.name for field in dataclasses.fields(connection_locations.ConnectionLocationReport)}
        for word in ("verified", "correct", "approved", "clash", "ready", "fabrication"):
            for token in names:
                assert word not in token, token
            for status in connection_locations.LOCATION_STATUSES:
                assert word not in status.lower(), status

    def test_the_module_does_not_infer_coordinates(self):
        with open(connection_locations.__file__, encoding="utf-8") as handle:
            text = handle.read().lower()
        for forbidden in ("import cadquery", "ezdxf", "pymupdf", "fitz", "steel_members"):
            assert forbidden not in text, forbidden


# ======================================================================================
# STAGE 7J-C — the AUTHORITATIVE frame binding at the resolution boundary, and the UI that
# carries the displayed frame identity back for validation.
# ======================================================================================
from app.cad_engine.review_view_model import TaskView  # noqa: E402
from app.review_ui import render as render_module  # noqa: E402
from app.review_ui import session as session_module  # noqa: E402


def _patch_frame_store(monkeypatch, frame_rows):
    monkeypatch.setattr(connection_locations, "current_frame_rows_for_project",
                        lambda project_id, *, review_instance_id=None, client=None:
                        tuple(frame_rows))


def _location_task(task_id="PKG-1-T08"):
    return TaskView(
        task_id=task_id, task_type="TASK_PROVIDE_LOCATION", title="Location",
        description="", field="location", required=True, resolved=False, current_value=None,
        allowed_options=(), evidence_requirement="", resolution_value=None,
        resolution_evidence=None, answer_type="LOCATION_VALUE",
    )


_COORDS = "x: 1000\ny: 2000\nz: 3000\nrotation_x: 0\nrotation_y: 0\nrotation_z: 90"


class TestAuthoritativeFrameBinding:
    def test_current_frame_identity_is_the_frames_own_id(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1")])
        assert connection_locations.current_frame_identity(PROJECT) == "F1"

    def test_no_unique_current_frame_is_unknown(self, monkeypatch):
        _patch_frame_store(monkeypatch, [])
        assert connection_locations.current_frame_identity(PROJECT) is None
        bound, refusal = connection_locations.bind_location_answer_to_current_frame(
            _location(frame_id="F1"), project_id=PROJECT)
        assert bound is None and refusal == connection_locations.LOCATION_FRAME_UNKNOWN

    def test_a_matching_frame_identity_binds_and_preserves_the_coordinates_verbatim(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1")])
        submitted = _location(x=1234.5, z=-12.25, frame_id="F1")
        bound, refusal = connection_locations.bind_location_answer_to_current_frame(
            submitted, project_id=PROJECT)
        assert refusal is None and bound["frame_id"] == "F1"
        assert (bound["x"], bound["z"]) == (1234.5, -12.25)   # never transformed or re-rounded

    def test_a_missing_or_forged_frame_identity_is_refused(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1")])
        for bad in (_location(frame_id=_NO_ANSWER), _location(frame_id="F-OTHER"),
                    _location(frame_id=123), _location(frame_id="  ")):
            bound, refusal = connection_locations.bind_location_answer_to_current_frame(
                bad, project_id=PROJECT)
            assert bound is None, bad
            assert refusal in (connection_locations.LOCATION_FRAME_MISSING,
                               connection_locations.LOCATION_FRAME_STALE), bad

    def test_a_stale_frame_identity_is_refused_not_repaired(self, monkeypatch):
        # F1 was displayed; F2 is now in force. The stale selection is refused, not rebound.
        _patch_frame_store(monkeypatch, [_frame_row("F1", current=False), _frame_row("F2", current=True)])
        bound, refusal = connection_locations.bind_location_answer_to_current_frame(
            _location(frame_id="F1"), project_id=PROJECT)
        assert bound is None and refusal == connection_locations.LOCATION_FRAME_STALE

    def test_an_unreadable_frame_store_is_refused(self, monkeypatch):
        def _boom(project_id, *, client=None):
            raise RuntimeError("the frame store could not be read")
        monkeypatch.setattr(connection_locations, "current_frame_rows_for_project", _boom)
        bound, refusal = connection_locations.bind_location_answer_to_current_frame(
            _location(frame_id="F1"), project_id=PROJECT)
        assert bound is None and refusal == connection_locations.LOCATION_FRAME_UNREADABLE


class TestTheUiCarriesTheDisplayedFrameIdentity:
    def test_the_location_task_shows_the_frame_and_submits_its_identity(self):
        task = _location_task()
        html = render_module._task_inputs(task, location_frame=("F1", "Site grid frame"))
        assert "Location frame" in html and "F1" in html and "Site grid frame" in html
        assert render_module.location_frame_input_name(task) in html   # carried back verbatim
        assert 'type="hidden"' in html

    def test_no_declared_frame_offers_no_location_input(self):
        html = render_module._task_inputs(_location_task(), location_frame=None)
        assert "No declared project coordinate frame" in html
        assert render_module.location_frame_input_name(_location_task()) not in html

    def test_a_bound_submission_records_the_exact_current_frame_id(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1")])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        task = _location_task()
        form = {render_module.task_input_names(task)[0]: _COORDS,
                render_module.location_frame_input_name(task): "F1"}
        answer = session_module.parse_task_answer(task, form)
        assert answer["frame_id"] == "F1"
        assert (answer["x"], answer["z"], answer["rotation_z"]) == (1000, 3000, 90)

    def test_a_frame_change_between_display_and_submission_is_refused(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1", current=False), _frame_row("F2", current=True)])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        task = _location_task()
        form = {render_module.task_input_names(task)[0]: _COORDS,
                render_module.location_frame_input_name(task): "F1"}   # the frame that was shown
        with pytest.raises(session_module.ResolutionInputError, match="frame changed"):
            session_module.parse_task_answer(task, form)

    def test_a_submission_without_a_frame_identity_is_refused(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1")])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        task = _location_task()
        form = {render_module.task_input_names(task)[0]: _COORDS}       # no frame field at all
        with pytest.raises(session_module.ResolutionInputError):
            session_module.parse_task_answer(task, form)

    def test_no_unique_current_frame_prevents_recording(self, monkeypatch):
        _patch_frame_store(monkeypatch, [])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        task = _location_task()
        form = {render_module.task_input_names(task)[0]: _COORDS,
                render_module.location_frame_input_name(task): "F1"}
        with pytest.raises(session_module.ResolutionInputError):
            session_module.parse_task_answer(task, form)

    def test_the_session_exposes_the_frame_identity_for_display(self, monkeypatch):
        _patch_frame_store(monkeypatch, [_frame_row("F1", name="Site grid frame")])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        assert session_module._location_frame_display() == ("F1", "Site grid frame")

    def test_the_session_exposes_no_frame_when_none_is_in_force(self, monkeypatch):
        _patch_frame_store(monkeypatch, [])
        monkeypatch.setattr(session_module, "current_workflow", lambda: _worf())
        assert session_module._location_frame_display() is None


class _worf:
    """The ONE thing `parse_task_answer` reads from the workflow: the project it belongs to."""
    project_id = PROJECT


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
