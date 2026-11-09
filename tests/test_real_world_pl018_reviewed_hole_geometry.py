"""PL018 — REVIEWED HOLE GEOMETRY from Selby Square C1136, sheet 005, VIEW B-B.

WHAT THIS RECORDS
=================
The plate detail on the captured page-5 image is labelled
`PL018-160X10PLX298LG` / `160X10PL X 298 / 1 X PL018` and shows `2 X 18`
holes. Its dimension chains are:

    along the 298 mm plate length:   96 | 140 | 62   (holes at 96 and 236 mm
                                                       from the drawing's left end)
    across the 160 mm plate width:   31 | 129        (the single hole row is
                                                       31 mm from the top edge)

The `81 | 64 | 15` dimensions locate the plate's step/notch, not the holes.
The previous fixture value `vertical_spacing_mm: 100.0` is NOT on the drawing;
it is removed, and this file proves the reviewed centres are authoritative and
a contradictory spacing is refused.

CONVENTIONS
===========
`PlateHoleDetail`/`resolve_hole_placement` return centres as
`(along_length_mm, along_width_mm)`. The plate builder's local frame is
`[0, width] x [0, height]` with `width` across the bar and `height` along its
length, so the local CAD centre is `(along_width, along_length)` — the same
mapping the local demo uses.

No PDF is generated here. No live service or database is touched.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.connections import build_connection_plate, _compute_hole_centers
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.plate_hole_datum import (
    CHAIN_AXIS_LENGTH,
    CHAIN_AXIS_WIDTH,
    DATUM_END,
    DATUM_START,
    DECISION_RESOLVED_DOCUMENT,
    INTERPRETATION_DISTINCT,
    PlateHoleDatumDecisionRead,
)
from app.cad_engine.plate_hole_datum_readiness import (
    PLATE_HOLE_DATUM_REVIEW_REQUIRED,
    PLATE_HOLE_DATUM_SOURCE_MISSING,
    PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
    hole_datum_readiness_from_source_facts,
    project_hole_datum_detail_for_axes,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement
from app.cad_engine.plate_hole_source_evidence import (
    ISSUE_FOR_APPROVAL,
    PlateHoleSourceEvidence,
    source_binding_reasons,
    validate_evidence,
)
from app.cad_engine.real_connection_adapter import real_connection_to_validated_connection
from app.cad_engine.connection_review_package import (
    attempt_7v_completeness,
    create_review_package,
)
from app.cad_engine.exception_resolution import (
    ANSWER_HOLES_VALUE,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_PLATE,
    HumanResolution,
    build_resolved_supplement,
)
from tests.test_automation_gate import _reviewed_package
from tests.test_exception_resolution import _build
from tests.test_project_automation import _collection
from tests.test_real_connection_adapter import make_7e_connection_record
from tests.test_real_world_multi_member_connection import (
    JOURNEY_ANSWERS_BY_TASK_TYPE,
    TASK_PROVIDE_HOLE_DIAMETER as JOURNEY_HOLE_TASK,
    TASK_PROVIDE_PLATE as JOURNEY_PLATE_TASK,
)

PROJECT = "PROJ-7AV-SELBY"
PLATE = "PL018"
DOCUMENT = "SELBY-C1136"
PAGE = 5
PLATE_LENGTH_MM = 298.0
PLATE_WIDTH_MM = 160.0
PLATE_THICKNESS_MM = 10.0
HOLE_DIAMETER_MM = 18.0
LENGTH_CHAIN = (96.0, 140.0, 62.0)
WIDTH_CHAIN = (31.0, 129.0)
REVIEWED_CENTRES = ((96.0, 31.0), (236.0, 31.0))
REVIEWED_LOCAL_XY = ((31.0, 96.0), (31.0, 236.0))

PLATE_SOURCE_EVIDENCE = (
    "SELBY-C1136 sheet 005, VIEW B-B, page 5: plate labelled "
    "PL018-160X10PLX298LG; '2 X 18' holes, chain 96|140|62 along the 298 mm "
    "plate and 31|129 across its 160 mm width."
)


def _evidence(axis, *, chain=LENGTH_CHAIN, dimension=PLATE_LENGTH_MM):
    record = PlateHoleSourceEvidence(
        project_id=PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=PAGE,
        chain_axis=axis, plate_dimension_mm=dimension, chain_mm=chain,
        provenance="HUMAN_REVIEWED", issue_status=ISSUE_FOR_APPROVAL,
        drawing_number="005", revision_label="A",
    )
    validate_evidence(record)
    return record


def _decision_row(axis, **overrides):
    chain = LENGTH_CHAIN if axis == CHAIN_AXIS_LENGTH else WIDTH_CHAIN
    row = {
        "project_id": PROJECT, "plate_mark": PLATE, "chain_axis": axis,
        "decision_kind": DECISION_RESOLVED_DOCUMENT,
        "rationale": (
            "The sheet-005 VIEW B-B chain starts at the labelled plate edge; the other "
            "dimensions are distinct features, not competing values for this hole offset."
        ),
        "datum_end": DATUM_START,
        "datum_end_statement": (
            "the left end of the 298 mm plate as drawn in VIEW B-B, sheet 005"
            if axis == CHAIN_AXIS_LENGTH else
            "the top edge of the 160 mm plate as drawn in VIEW B-B, sheet 005"
        ),
        "dimension_interpretation": INTERPRETATION_DISTINCT,
        "governing_offset_mm": None,
        "governing_chain_mm": chain,
        "evidence_document_id": DOCUMENT, "evidence_page": PAGE,
        "review_revision": 1,
    }
    row.update(overrides)
    return row


def _readiness(axis, rows=(), *, source_present=True):
    chain = LENGTH_CHAIN if axis == CHAIN_AXIS_LENGTH else WIDTH_CHAIN
    return hole_datum_readiness_from_source_facts(
        PLATE, axis,
        PlateHoleDatumDecisionRead(decisions=tuple(rows), store_read=True),
        project_id=PROJECT, source_present=source_present,
        source_chain=chain, source_competing=(), source_datum_end=None,
    )


def _source_detail(*, datum_origin=None, length_chain=LENGTH_CHAIN, width_chain=WIDTH_CHAIN):
    return PlateHoleDetail(
        quantity=2, diameter_mm=HOLE_DIAMETER_MM,
        chain_along_length_mm=length_chain, chain_along_width_mm=width_chain,
        source_drawing="Selby Square C1136", source_page=PAGE,
        source_note="sheet 005, VIEW B-B", datum_origin=datum_origin,
        competing_dimensions_mm=(),
    )


def _projected_detail():
    detail = _source_detail()
    length_ready = _readiness(CHAIN_AXIS_LENGTH, (_decision_row(CHAIN_AXIS_LENGTH),))
    width_ready = _readiness(CHAIN_AXIS_WIDTH, (_decision_row(CHAIN_AXIS_WIDTH),))
    assert length_ready.ready, length_ready.note
    assert width_ready.ready, width_ready.note
    projected, reasons = project_hole_datum_detail_for_axes(detail, length_ready, width_ready)
    assert reasons == ()
    return projected


# ======================================================================================
# 1. The source chains and the exact centres.
# ======================================================================================
def test_the_source_evidence_binds_to_pl018_sheet_005_view_b_b():
    for axis, evidence in (
        (CHAIN_AXIS_LENGTH, _evidence(CHAIN_AXIS_LENGTH)),
        (CHAIN_AXIS_WIDTH, _evidence(
            CHAIN_AXIS_WIDTH, chain=WIDTH_CHAIN, dimension=PLATE_WIDTH_MM)),
    ):
        validate_evidence(evidence)
        assert source_binding_reasons(
            evidence, project_id=PROJECT, plate_mark=PLATE, chain_axis=axis,
            document_id=DOCUMENT, page_number=PAGE, known_member_marks=(PLATE,),
        ) == ()


def test_the_source_chains_close_and_record_the_two_holes():
    validate_evidence(_evidence(CHAIN_AXIS_LENGTH))
    validate_evidence(_evidence(CHAIN_AXIS_WIDTH, chain=WIDTH_CHAIN, dimension=PLATE_WIDTH_MM))

    placement = resolve_hole_placement(
        _projected_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM, plate_along_width_mm=PLATE_WIDTH_MM,
    )

    assert placement.resolved, placement.reasons
    assert placement.centres == REVIEWED_CENTRES
    # The source's middle segment is what separates the two holes: 140 mm,
    # not the removed 100 mm value.
    assert abs(REVIEWED_CENTRES[1][0] - REVIEWED_CENTRES[0][0]) == 140.0
    assert abs(REVIEWED_CENTRES[1][0] - REVIEWED_CENTRES[0][0]) != 100.0


def test_the_drawing_axes_map_to_the_plate_builder_frame_by_swapping_length_and_width():
    placement = resolve_hole_placement(
        _projected_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM, plate_along_width_mm=PLATE_WIDTH_MM,
    )
    local = tuple((along_width, along_length) for along_length, along_width in placement.centres)

    assert local == REVIEWED_LOCAL_XY


def test_the_holes_are_31_mm_from_the_top_edge_not_on_the_midline():
    placement = resolve_hole_placement(
        _projected_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM, plate_along_width_mm=PLATE_WIDTH_MM,
    )
    assert {along_width for _along_length, along_width in placement.centres} == {31.0}
    assert 31.0 != PLATE_WIDTH_MM / 2


def test_the_length_chain_is_asymmetric_and_not_centred():
    placement = resolve_hole_placement(
        _projected_detail(),
        plate_along_length_mm=PLATE_LENGTH_MM, plate_along_width_mm=PLATE_WIDTH_MM,
    )
    assert {along_length for along_length, _along_width in placement.centres} == {96.0, 236.0}
    assert 96.0 != PLATE_LENGTH_MM / 2 and 236.0 != PLATE_LENGTH_MM / 2


# ======================================================================================
# 2. The obsolete 100 mm spacing is not source evidence and cannot override.
# ======================================================================================
def test_the_old_100_mm_spacing_builds_a_different_symmetric_pattern():
    symmetric = set(_compute_hole_centers(
        PLATE_WIDTH_MM, PLATE_LENGTH_MM,
        {"quantity": 2, "vertical_spacing": 100.0}, PLATE,
    ))
    assert symmetric == {(80.0, 99.0), (80.0, 199.0)}
    assert symmetric != set(REVIEWED_LOCAL_XY)


def test_the_plate_builder_places_explicit_centres_and_ignores_a_stale_spacing():
    solid, canonical = build_connection_plate(
        {"width": PLATE_WIDTH_MM, "height": PLATE_LENGTH_MM, "thickness": PLATE_THICKNESS_MM},
        {"quantity": 2, "diameter": HOLE_DIAMETER_MM, "vertical_spacing": 100.0},
        REVIEWED_CENTRES, PLATE,
    )
    face = next(face for face in solid.Faces() if abs(face.normalAt().z - 1.0) < 1e-9)
    measured = sorted((round(wire.Center().x, 3), round(wire.Center().y, 3))
                      for wire in face.innerWires())

    assert measured == list(REVIEWED_LOCAL_XY)
    assert canonical == list(REVIEWED_LOCAL_XY)


def test_the_adapter_refuses_a_spacing_that_contradicts_the_reviewed_centres():
    record = make_7e_connection_record(
        plates=[{"type": "end_plate", "thickness_mm": PLATE_THICKNESS_MM,
                 "width_mm": PLATE_WIDTH_MM, "depth_mm": PLATE_LENGTH_MM}],
        bolts=[{"quantity": 2, "diameter_mm": HOLE_DIAMETER_MM,
                "vertical_spacing_mm": 100.0}],
        plate_hole_centres=[list(pair) for pair in REVIEWED_CENTRES],
    )
    with pytest.raises(GeometryValidationError, match="disagrees with the bolt group's stated spacing"):
        real_connection_to_validated_connection(record)


def test_the_adapter_accepts_the_reviewed_centres_without_a_spacing():
    record = make_7e_connection_record(
        plates=[{"type": "end_plate", "thickness_mm": PLATE_THICKNESS_MM,
                 "width_mm": PLATE_WIDTH_MM, "depth_mm": PLATE_LENGTH_MM}],
        bolts=[{"quantity": 2, "diameter_mm": HOLE_DIAMETER_MM}],
        plate_hole_centres=[list(pair) for pair in REVIEWED_CENTRES],
    )
    validated = real_connection_to_validated_connection(record)

    assert validated.plate_hole_centres == REVIEWED_CENTRES


def test_the_page5_fixture_no_longer_carries_the_unsupported_spacing():
    plate_answer = JOURNEY_ANSWERS_BY_TASK_TYPE[JOURNEY_PLATE_TASK]
    hole_answer = JOURNEY_ANSWERS_BY_TASK_TYPE[JOURNEY_HOLE_TASK]

    assert plate_answer["plate_mark"] == PLATE
    assert plate_answer["hole_pattern_owner_mark"] == PLATE
    assert "vertical_spacing_mm" not in hole_answer
    assert hole_answer["centres"] == [list(pair) for pair in REVIEWED_CENTRES]


# ======================================================================================
# 3. The review answer carries both identity and the explicit centres.
# ======================================================================================
def _review_tasks():
    package = _reviewed_package(plate=None, holes=None)
    # The AI's illustrative plate is removed so 7Z's PLATE blocker — and its
    # PROVIDE_PLATE task — genuinely fires. This changes no reviewed value:
    # the plate is supplied by the answer below.
    extraction = dataclasses.replace(package.extraction, plates=())
    package = create_review_package(
        extraction, package.supplement, package.known_member_marks)
    collection = _collection(package)
    _, built = _build(collection)
    tasks = {task.task_type: task for task in built.connection_tasks[0].tasks}
    return collection, tasks[TASK_PROVIDE_PLATE], tasks[TASK_PROVIDE_HOLE_DIAMETER]


def test_the_review_tasks_collect_identity_and_centres_with_evidence():
    _collection_obj, plate_task, hole_task = _review_tasks()

    assert "plate_mark" in plate_task.evidence_requirement
    assert "hole_pattern_owner_mark" in plate_task.evidence_requirement
    assert "centres" in hole_task.evidence_requirement
    assert "source evidence" in hole_task.evidence_requirement


def test_reviewed_identity_and_centres_survive_to_the_validated_connection():
    collection, plate_task, hole_task = _review_tasks()
    candidate_package = collection.candidates[0].package
    plate_answer = {
        "type": "end_plate", "thickness_mm": PLATE_THICKNESS_MM,
        "width_mm": PLATE_WIDTH_MM, "depth_mm": PLATE_LENGTH_MM,
        "plate_mark": PLATE, "hole_pattern_owner_mark": PLATE,
    }
    hole_answer = {
        "quantity": 2, "diameter_mm": HOLE_DIAMETER_MM,
        "centres": [list(pair) for pair in REVIEWED_CENTRES],
    }
    resolutions = [
        HumanResolution(plate_task.task_id, plate_task.task_type, plate_task.answer_type,
                        plate_answer, evidence=PLATE_SOURCE_EVIDENCE),
        HumanResolution(hole_task.task_id, hole_task.task_type, hole_task.answer_type,
                        hole_answer, evidence=PLATE_SOURCE_EVIDENCE),
    ]

    supplement = build_resolved_supplement(candidate_package, resolutions)
    assert supplement.plate_mark == PLATE
    assert supplement.hole_pattern_owner_mark == PLATE
    assert supplement.plate_hole_centres == REVIEWED_CENTRES
    assert "centres" not in supplement.holes

    reviewed = create_review_package(
        candidate_package.extraction, supplement, candidate_package.known_member_marks,
    )
    result = attempt_7v_completeness(reviewed)

    assert result.is_complete, result.error
    validated = result.validated_connection
    assert validated.plate_mark == PLATE
    assert validated.hole_pattern_owner_mark == PLATE
    assert validated.plate_hole_centres == REVIEWED_CENTRES


def test_centres_without_source_evidence_are_refused():
    collection, _plate_task, hole_task = _review_tasks()
    resolution = HumanResolution(
        hole_task.task_id, hole_task.task_type, hole_task.answer_type,
        {"quantity": 2, "diameter_mm": HOLE_DIAMETER_MM,
         "centres": [list(pair) for pair in REVIEWED_CENTRES]},
        evidence="",
    )
    with pytest.raises(ValueError, match="source evidence"):
        build_resolved_supplement(collection.candidates[0].package, [resolution])


# ======================================================================================
# 4. Missing / contradictory / incomplete evidence refuses geometry.
# ======================================================================================
def test_no_decision_leaves_the_holes_unplaced():
    assert _readiness(CHAIN_AXIS_LENGTH).blockers == (PLATE_HOLE_DATUM_REVIEW_REQUIRED,)
    placement = resolve_hole_placement(
        _source_detail(), plate_along_length_mm=PLATE_LENGTH_MM,
        plate_along_width_mm=PLATE_WIDTH_MM,
    )
    assert placement.resolved is False
    assert "which end" in " ".join(placement.reasons)


def test_a_missing_source_refuses_the_decision():
    ready = _readiness(CHAIN_AXIS_LENGTH, (_decision_row(CHAIN_AXIS_LENGTH),),
                       source_present=False)
    assert ready.blockers == (PLATE_HOLE_DATUM_SOURCE_MISSING,)


def test_a_governing_chain_that_does_not_match_the_source_is_refused():
    row = _decision_row(CHAIN_AXIS_WIDTH, governing_chain_mm=(31.0, 120.0))
    ready = _readiness(CHAIN_AXIS_WIDTH, (row,))
    assert ready.blockers == (PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,)
    assert "does not close" in ready.note


def test_two_decisions_at_one_revision_are_ambiguous():
    row = _decision_row(CHAIN_AXIS_LENGTH)
    ready = _readiness(CHAIN_AXIS_LENGTH, (row, dict(row)))
    assert ready.blockers == (PLATE_HOLE_DATUM_REVIEW_REQUIRED,)
    assert "cannot be told" in ready.note


def test_axis_decisions_with_different_datum_ends_are_refused_together():
    length_ready = _readiness(CHAIN_AXIS_LENGTH, (_decision_row(CHAIN_AXIS_LENGTH),))
    width_ready = _readiness(
        CHAIN_AXIS_WIDTH,
        (_decision_row(CHAIN_AXIS_WIDTH, datum_end=DATUM_END),),
    )
    assert width_ready.ready
    detail = _source_detail()
    projected, reasons = project_hole_datum_detail_for_axes(
        detail, length_ready, width_ready)

    assert projected is detail
    assert "different datum ends" in " ".join(reasons)


def test_a_chain_that_does_not_close_places_no_holes():
    placement = resolve_hole_placement(
        _source_detail(datum_origin=DATUM_START,
                       length_chain=(96.0, 140.0, 60.0)),
        plate_along_length_mm=PLATE_LENGTH_MM, plate_along_width_mm=PLATE_WIDTH_MM,
    )
    assert placement.resolved is False
    assert "does not close" in " ".join(placement.reasons)
