"""N1 — REVIEWED PLATE ORIENTATION (`plate_orientation="FACE"`).

WHAT THIS PINS
==============
`PROVIDE_PLATE` may carry one optional reviewed statement: the identified plate is
mounted perpendicular to the connection axis, its broad face against the member end.
It is human-supplied, requires the plate's own mark and the resolution's source
evidence, and is recorded with HUMAN_SUPPLEMENTED provenance. Absence is the existing
longitudinal flat-bar build, byte-for-byte.

The value is applied to the ONE member row the reviewer identified and nowhere else.
A mark the connection does not join, or a member whose catalogue family is not a
plate, fails closed before geometry.

These tests are focused; the genuine Sarsfield 002 package regression is run
unchanged beside them.
"""
from __future__ import annotations

import pytest

from app.cad_engine.automation_pipeline import (
    _plate_orientation_failure,
    _with_reviewed_member_values,
)
from app.cad_engine.connection_review_package import (
    build_reviewed_connection_specification,
    create_review_package,
)
from app.cad_engine.exception_resolution import (
    ANSWER_PLATE_VALUE,
    TASK_PROVIDE_PLATE,
    HumanResolution,
    _validate_payload,
    build_resolved_supplement,
)
from app.cad_engine.interface import generate_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_HUMAN_SUPPLEMENTED,
    ReviewedConnectionSpecification,
    reviewed_connection_specification_to_connection_record,
)
from tests.test_automation_gate import _reviewed_package

PLATE = {"type": "end_plate", "thickness_mm": 12.0, "width_mm": 180.0, "depth_mm": 250.0}


def _fixture_and_member():
    fixture = _reviewed_package(plate=None)
    members = tuple(fixture.supplement.connected_member_marks or ())
    assert members, "the fixture must name its connection members"
    return fixture, members[0]


def _resolution(answer, evidence="D15 VIEW A-A"):
    return HumanResolution(
        "T-PLATE", TASK_PROVIDE_PLATE, ANSWER_PLATE_VALUE, answer, evidence,
    )


def test_face_is_accepted_only_with_a_plate_mark():
    payload = {**PLATE, "plate_mark": "PL001", "plate_orientation": "FACE"}
    assert _validate_payload(ANSWER_PLATE_VALUE, payload)["plate_orientation"] == "FACE"


def test_face_without_a_plate_mark_is_refused():
    with pytest.raises(ValueError, match="requires plate_mark"):
        _validate_payload(ANSWER_PLATE_VALUE, {**PLATE, "plate_orientation": "FACE"})


def test_an_unknown_orientation_is_refused():
    with pytest.raises(ValueError, match="must be 'FACE'"):
        _validate_payload(
            ANSWER_PLATE_VALUE,
            {**PLATE, "plate_mark": "PL001", "plate_orientation": "EDGE"},
        )


def test_face_is_recorded_in_the_supplement_with_human_provenance():
    fixture, mark = _fixture_and_member()
    answer = {**PLATE, "plate_mark": mark, "plate_orientation": "FACE"}
    supplement = build_resolved_supplement(fixture, [_resolution(answer)])

    assert supplement.plate_orientation == "FACE"
    assert supplement.plate_mark == mark
    # The orientation and identity are not plate DIMENSIONS: the plate mapping keeps
    # exactly the shape the CAD adapter reshapes.
    assert supplement.plate == PLATE

    package = create_review_package(
        fixture.extraction, supplement, known_member_marks=fixture.known_member_marks)
    spec = build_reviewed_connection_specification(package)
    assert spec.plate_orientation == "FACE"
    assert spec.provenance["plate_orientation"] == PROVENANCE_HUMAN_SUPPLEMENTED
    assert reviewed_connection_specification_to_connection_record(spec)[
        "plate_orientation"] == "FACE"


def test_the_orientation_survives_replay():
    fixture, mark = _fixture_and_member()
    answer = {**PLATE, "plate_mark": mark, "plate_orientation": "FACE"}
    resolution = _resolution(answer)

    first = build_resolved_supplement(fixture, [resolution])
    second = build_resolved_supplement(fixture, [resolution])
    assert first.plate_orientation == second.plate_orientation == "FACE"
    assert first.plate_mark == second.plate_mark == mark


def test_face_without_source_evidence_is_refused():
    fixture, mark = _fixture_and_member()
    answer = {**PLATE, "plate_mark": mark, "plate_orientation": "FACE"}
    with pytest.raises(ValueError, match="no source evidence"):
        build_resolved_supplement(fixture, [_resolution(answer, evidence="")])


def test_face_for_a_mark_the_connection_does_not_join_is_refused():
    fixture, _mark = _fixture_and_member()
    answer = {**PLATE, "plate_mark": "NOT-A-CONNECTION-MEMBER",
              "plate_orientation": "FACE"}
    with pytest.raises(ValueError, match="not a member of this connection"):
        build_resolved_supplement(fixture, [_resolution(answer)])


class _Matcher:
    def match(self, raw_name):
        return {
            "89X6.0SHS": {"name": "89X6.0SHS", "family": "SHS"},
            "250X10FL": {"name": "250X10FL", "family": "FL"},
        }.get((raw_name or "").strip().upper())


def test_the_pipeline_gate_accepts_face_on_a_plate_member():
    marks = ["002", "PL001"]
    rows = {"002": {"section_name": "89X6.0SHS"}, "PL001": {"section_name": "250X10FL"}}
    spec = ReviewedConnectionSpecification(plate_mark="PL001", plate_orientation="FACE")
    assert _plate_orientation_failure(marks, rows, _Matcher(), spec) is None


def test_the_pipeline_gate_refuses_face_on_a_non_plate_member():
    marks = ["002", "PL001"]
    rows = {"002": {"section_name": "89X6.0SHS"}, "PL001": {"section_name": "250X10FL"}}
    spec = ReviewedConnectionSpecification(plate_mark="002", plate_orientation="FACE")
    failure = _plate_orientation_failure(marks, rows, _Matcher(), spec)
    assert failure is not None
    assert "not a plate family" in failure.message


def test_the_pipeline_gate_refuses_face_on_a_disconnected_mark():
    marks = ["002", "PL001"]
    rows = {"002": {"section_name": "89X6.0SHS"}, "PL001": {"section_name": "250X10FL"}}
    spec = ReviewedConnectionSpecification(plate_mark="PL999", plate_orientation="FACE")
    failure = _plate_orientation_failure(marks, rows, _Matcher(), spec)
    assert failure is not None
    assert "not a connected member" in failure.message


def test_the_pipeline_gate_is_silent_when_no_orientation_is_stated():
    marks = ["002", "PL001"]
    rows = {"002": {"section_name": "89X6.0SHS"}, "PL001": {"section_name": "250X10FL"}}
    spec = ReviewedConnectionSpecification(plate_mark="PL001")
    assert _plate_orientation_failure(marks, rows, _Matcher(), spec) is None


class _GeometryMatcher:
    def match(self, raw_name):
        return {
            "250X10FL": {"name": "250X10FL", "family": "FL", "width": 250.0,
                         "thickness": 10.0, "weight_per_metre": 19.5},
        }.get((raw_name or "").strip().upper())


def _plate_row():
    return {
        "mark": "PL001",
        "section_name": "250X10FL",
        "length_mm": 210.0,
        "grade": "300+",
        "review_status": "approved",
    }


def test_face_builds_the_250x210x10_plate_and_absence_keeps_the_bar():
    face_row = _with_reviewed_member_values(
        _plate_row(), "PL001",
        reviewed_statuses={}, reviewed_lengths={},
        reviewed_plate_orientation="FACE", plate_mark="PL001",
    )
    bounds = generate_geometry(
        real_member_to_validated_member(face_row, _GeometryMatcher())).solid.val().BoundingBox()
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        250.0, 210.0, 10.0)

    bar_row = _with_reviewed_member_values(
        _plate_row(), "PL001", reviewed_statuses={}, reviewed_lengths={})
    assert "plate_orientation" not in bar_row
    bounds = generate_geometry(
        real_member_to_validated_member(bar_row, _GeometryMatcher())).solid.val().BoundingBox()
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        250.0, 10.0, 210.0)


def test_the_overlay_touches_only_the_identified_mark():
    row = _plate_row()
    overlaid = _with_reviewed_member_values(
        row, "PL001", reviewed_statuses={}, reviewed_lengths={},
        reviewed_plate_orientation="FACE", plate_mark="PL001",
    )
    assert overlaid is not row
    assert row.get("plate_orientation") is None
    # The SAME statement applied to a row that is not the identified mark is ignored:
    # the seam itself cannot place the orientation on another member.
    untouched = _with_reviewed_member_values(
        row, "002", reviewed_statuses={}, reviewed_lengths={},
        reviewed_plate_orientation="FACE", plate_mark="PL001",
    )
    assert "plate_orientation" not in untouched


def test_the_review_answer_drives_face_through_the_genuine_sarsfield_pipeline(
        tmp_path, monkeypatch):
    """The end-to-end proof: PL001's row carries NO orientation. The only source of FACE
    is the reviewer's `PROVIDE_PLATE` answer, and the genuine pipeline still reaches
    AUTO / GENERATED / VERIFIED and a READY package."""
    import tests.test_real_world_sarsfield_002_package as sars

    monkeypatch.delitem(sars.MEMBER_ROWS["PL001"], "plate_orientation")
    monkeypatch.setitem(
        sars.ANSWERS,
        sars.TASK_PROVIDE_PLATE,
        {**sars.PLATE, "plate_mark": "PL001", "plate_orientation": "FACE"},
    )
    built = sars._build(tmp_path, source_issue=sars.SARSFIELD_002_REV_2_ISSUE)

    state = built.workflow.connections[0]
    assert (state.decision, state.output_status, state.verification_status) == (
        "AUTO", "GENERATED", "VERIFIED")
    assert built.acceptance.status == "ACCEPTED"
    assert built.package.status == "READY"
    assert built.package.items[0].piece_mark is None  # the connection sheet, not a part
