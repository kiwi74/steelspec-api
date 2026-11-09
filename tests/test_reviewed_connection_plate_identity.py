"""Focused proof for EXPLICIT reviewed plate identity and hole-pattern ownership.

WHAT THIS PROVES
================
A reviewed connection record may state, explicitly:

  * the connection plate's own piece mark (`plate_mark`), and
  * the piece mark of the part that receives the connection's hole pattern
    (`hole_pattern_owner_mark`),

and those values survive the existing review-answer -> supplement ->
reviewed specification -> validated-connection path. The test fixtures are
SYNTHETIC: no value below is claimed to be Selby data. `PL028` is used only as
an example piece mark; this file does not assert that the Selby source proves
that mapping.

WHAT THIS ALSO PROVES
=====================
  * Matching plate dimensions alone populate NEITHER field.
  * Identity supplied without a human provenance label, or labelled
    AI_EXTRACTED, is incomplete.
  * Missing or contradictory identity/ownership yields no component-plate
    drawing authority.
  * Existing records without either field keep their current behaviour exactly.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.cad_engine.connection_review_package import (
    attempt_7v_completeness,
    build_reviewed_connection_specification,
    create_review_package,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.exception_resolution import (
    ANSWER_PLATE_VALUE,
    TASK_PROVIDE_PLATE,
    HumanResolution,
    build_resolved_supplement,
)
from app.cad_engine.plate_identity import component_plate_drawing_authority
from app.cad_engine.real_connection_adapter import real_connection_to_validated_connection
from app.cad_engine.reviewed_connection_specification import (
    PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    check_reviewed_connection_specification_completeness,
)
from tests.test_automation_gate import _plate, _reviewed_package
from tests.test_exception_resolution import _build
from tests.test_project_automation import _collection
from tests.test_real_connection_adapter import make_7e_connection_record
from tests.test_reviewed_connection_specification import make_synthetic_test_spec

PLATE = "PL028"
OTHER_PART = "PL999"


def _package_without_a_plate():
    """The reviewed package with the AI's illustrative plate REMOVED, so 7Z's
    existing PLATE blocker (and therefore its PROVIDE_PLATE task) fires."""
    package = _reviewed_package(plate=None)
    extraction = dataclasses.replace(package.extraction, plates=())
    return create_review_package(
        extraction, package.supplement, package.known_member_marks)


def _plate_task(collection):
    """The existing PROVIDE_PLATE task for the single synthetic candidate."""
    _, built = _build(collection)
    group = built.connection_tasks[0]
    return next(task for task in group.tasks if task.task_type == TASK_PROVIDE_PLATE)


# ======================================================================================
# 1. Explicit identity survives review -> specification -> validated connection.
# ======================================================================================
def test_explicit_identity_survives_the_specification_to_validated_connection_path():
    base = make_synthetic_test_spec()
    spec = make_synthetic_test_spec(
        plate_mark=PLATE,
        hole_pattern_owner_mark=PLATE,
        provenance={
            **base.provenance,
            "plate_mark": PROVENANCE_HUMAN_SUPPLEMENTED,
            "hole_pattern_owner_mark": PROVENANCE_HUMAN_SUPPLEMENTED,
        },
    )

    result = check_reviewed_connection_specification_completeness(spec)

    assert result.is_complete, result.error
    assert result.validated_connection.plate_mark == PLATE
    assert result.validated_connection.hole_pattern_owner_mark == PLATE


def test_reviewer_supplied_identity_survives_the_package_path():
    package = _reviewed_package(plate_mark=PLATE, hole_pattern_owner_mark=PLATE)

    spec = build_reviewed_connection_specification(package)
    assert spec.plate_mark == PLATE
    assert spec.hole_pattern_owner_mark == PLATE
    assert spec.provenance["plate_mark"] == PROVENANCE_HUMAN_SUPPLEMENTED
    assert spec.provenance["hole_pattern_owner_mark"] == PROVENANCE_HUMAN_SUPPLEMENTED

    result = attempt_7v_completeness(package)
    assert result.is_complete, result.error
    assert result.validated_connection.plate_mark == PLATE
    assert result.validated_connection.hole_pattern_owner_mark == PLATE


# ======================================================================================
# 2. The EXISTING review-task mechanism collects the answer, with source evidence.
# ======================================================================================
def test_the_plate_task_offers_identity_collection_backed_by_source_evidence():
    task = _plate_task(_collection(_package_without_a_plate()))

    assert "piece mark" in task.question
    assert "plate_mark" in task.evidence_requirement
    assert "hole_pattern_owner_mark" in task.evidence_requirement
    assert "source evidence" in task.evidence_requirement


def test_a_plate_identity_answer_reaches_the_validated_connection():
    collection = _collection(_package_without_a_plate())
    task = _plate_task(collection)
    candidate_package = collection.candidates[0].package
    answer = dict(_plate(), plate_mark=PLATE, hole_pattern_owner_mark=PLATE)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type, answer,
        evidence="SYNTHETIC TEST EVIDENCE: plate detail names piece mark PL028.",
    )

    supplement = build_resolved_supplement(candidate_package, [resolution])

    # The marks are their own reviewed fields; the plate dimensions are unchanged
    # and do NOT carry the marks inside them.
    assert supplement.plate_mark == PLATE
    assert supplement.hole_pattern_owner_mark == PLATE
    assert supplement.plate == _plate()

    reviewed = create_review_package(
        candidate_package.extraction, supplement, candidate_package.known_member_marks,
    )
    result = attempt_7v_completeness(reviewed)

    assert result.is_complete, result.error
    assert result.validated_connection.plate_mark == PLATE
    assert result.validated_connection.hole_pattern_owner_mark == PLATE


def test_identity_without_source_evidence_is_refused():
    collection = _collection(_package_without_a_plate())
    task = _plate_task(collection)
    resolution = HumanResolution(
        task.task_id, task.task_type, task.answer_type,
        dict(_plate(), plate_mark=PLATE, hole_pattern_owner_mark=PLATE),
        evidence="",
    )

    with pytest.raises(ValueError, match="source evidence"):
        build_resolved_supplement(collection.candidates[0].package, [resolution])


# ======================================================================================
# 3. Matching dimensions alone do NOT populate either identity field.
# ======================================================================================
def test_matching_dimensions_alone_populate_neither_field():
    package = _reviewed_package()  # the plate dimensions ARE supplied

    spec = build_reviewed_connection_specification(package)
    assert spec.plate  # dimensions present
    assert spec.plate_mark is None
    assert spec.hole_pattern_owner_mark is None
    assert "plate_mark" not in spec.provenance
    assert "hole_pattern_owner_mark" not in spec.provenance

    result = attempt_7v_completeness(package)
    assert result.is_complete, result.error
    assert result.validated_connection.plate_mark is None
    assert result.validated_connection.hole_pattern_owner_mark is None

    # A plate dict that happens to carry similar keys is not an identity source:
    # the supplement fields are the ONLY path, and they are absent here.
    assert "plate_mark" not in spec.plate


# ======================================================================================
# 4. Missing/contradictory identity or ownership cannot authorise a plate drawing.
# ======================================================================================
def test_missing_identity_or_ownership_does_not_authorise_a_component_plate_drawing():
    missing_plate = component_plate_drawing_authority(
        plate_mark=None, hole_pattern_owner_mark=PLATE)
    assert not missing_plate.authorized
    assert any("piece mark is not explicitly recorded" in reason for reason in missing_plate.reasons)

    missing_owner = component_plate_drawing_authority(
        plate_mark=PLATE, hole_pattern_owner_mark=None)
    assert not missing_owner.authorized
    assert any("owner mark is not explicitly recorded" in reason for reason in missing_owner.reasons)


def test_holes_owned_by_another_part_do_not_authorise_this_plate_drawing():
    authority = component_plate_drawing_authority(
        plate_mark=PLATE, hole_pattern_owner_mark=OTHER_PART)

    assert not authority.authorized
    assert authority.plate_mark == PLATE
    assert authority.hole_pattern_owner_mark == OTHER_PART
    assert any(OTHER_PART in reason and PLATE in reason for reason in authority.reasons)


def test_matching_explicit_marks_do_authorise_a_component_plate_drawing():
    authority = component_plate_drawing_authority(
        plate_mark=PLATE, hole_pattern_owner_mark=PLATE)

    assert authority.authorized
    assert authority.reasons == ()
    assert authority.plate_mark == PLATE
    assert authority.hole_pattern_owner_mark == PLATE


# ======================================================================================
# 5. Identity must be human-owned; it is never AI-extracted or unlabelled.
# ======================================================================================
def test_identity_without_a_provenance_label_is_incomplete():
    result = check_reviewed_connection_specification_completeness(
        make_synthetic_test_spec(plate_mark=PLATE))

    assert not result.is_complete
    assert "plate_mark" in result.error
    assert result.validated_connection is None


def test_ai_extracted_identity_label_is_refused():
    base = make_synthetic_test_spec()
    spec = make_synthetic_test_spec(
        plate_mark=PLATE,
        provenance={**base.provenance, "plate_mark": PROVENANCE_AI_EXTRACTED},
    )

    result = check_reviewed_connection_specification_completeness(spec)

    assert not result.is_complete
    assert "AI_EXTRACTED" in result.error


# ======================================================================================
# 6. Existing records without these fields remain fully compatible.
# ======================================================================================
def test_existing_records_without_identity_are_unchanged():
    validated = real_connection_to_validated_connection(make_7e_connection_record())

    assert validated.plate_mark is None
    assert validated.hole_pattern_owner_mark is None

    # The same legacy record still produces a complete reviewed specification.
    assert attempt_7v_completeness(_reviewed_package()).is_complete


def test_explicit_marks_on_a_connection_record_are_carried_verbatim():
    validated = real_connection_to_validated_connection(make_7e_connection_record(
        plate_mark=PLATE, hole_pattern_owner_mark=OTHER_PART))

    assert validated.plate_mark == PLATE
    assert validated.hole_pattern_owner_mark == OTHER_PART


def test_a_mark_inside_the_plate_dict_is_not_an_identity_source():
    """Mark-like keys on the plate DIMENSIONS are never read as reviewed identity."""
    record = make_7e_connection_record()
    record["plates"] = [{
        **record["plates"][0],
        "plate_mark": PLATE,
        "piece_mark": PLATE,
        "hole_pattern_owner_mark": PLATE,
    }]

    validated = real_connection_to_validated_connection(record)

    assert validated.plate_mark is None
    assert validated.hole_pattern_owner_mark is None


@pytest.mark.parametrize("value", ["", "   ", 7, ["PL028"]])
def test_malformed_marks_are_refused_not_defaulted(value):
    with pytest.raises(GeometryValidationError, match="non-empty piece-mark"):
        real_connection_to_validated_connection(
            make_7e_connection_record(plate_mark=value))
