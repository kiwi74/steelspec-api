"""M63 — REVIEWED ATTACHMENT PLACEMENT IN THE CONNECTION DRAWING.

WHAT THIS PROVES
================
The generated connection drawing now carries the reviewed per-member attachment
placement — surface, plate face, offset, rotation and coordinate frame — and the
PDF verifier checks both the exact annotation text and that those values re-derive
the assembly's actual plate transform from the placed member faces. Matching text
alone is not accepted: an altered annotation or a contradictory transform fails.

All values are synthetic. No real CL004 value is used, no fabrication package is
released, and no live database or migration is touched.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.attachment_placement import ATTACHMENT_PLACEMENT_TOLERANCE_MM
from app.cad_engine.attachment_placement_geometry import (
    derive_connection_transform_from_placements,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED, DrawingDispatchResult
from app.cad_engine.drawing_output_verification import (
    CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE,
    CHECK_FAILED,
    CHECK_PASSED,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_VERIFIED,
    verify_drawing_artifact,
)
from app.cad_engine.reviewed_connection_drawing_gate import (
    generate_fabrication_drawing_from_reviewed_assembly,
)
from tests.test_real_world_m59_attachment_placement import _placement_answer_for
from tests.test_reviewed_connection_assembly import _build_primary_assembly


@pytest.fixture(scope="module")
def assembly():
    return _build_primary_assembly()[0]


def _placements(assembly, answer=None):
    from app.cad_engine.attachment_placement import attachment_placements_from_answer
    return attachment_placements_from_answer(
        _placement_answer_for(assembly) if answer is None else answer)


def _assembly_with_placements(assembly, *, answer=None, derived=None):
    placements = _placements(assembly, answer)
    if derived is None:
        derived = derive_connection_transform_from_placements(
            placements,
            placed_members=(assembly.member_a, assembly.member_b),
            attachments=(assembly.attachment_a, assembly.attachment_b),
        )
    return dataclasses.replace(
        assembly,
        attachment_placements=placements,
        derived_connection_transform=derived,
    )


def _dispatch(path: Path, assembly) -> DrawingDispatchResult:
    return DrawingDispatchResult(
        connection_id=assembly.connection.connection_id,
        decision="AUTO",
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=("PDF",),
        generated_files=(path,),
        generation_error=None,
    )


def _checks(result):
    return {check.code: check for check in result.checks}


def _text(path: Path) -> str:
    """The artifact text with whitespace normalized, the same way verification compares it."""
    raw = " ".join(
        (page.extract_text() or "") for page in PdfReader(path).pages)
    return " ".join(raw.split())


def _draw(assembly, path: Path) -> Path:
    # The verifier checks the recorded filename against the manifest identity; use the
    # genuine dispatch filename so the identity check is not the thing under test here.
    path = Path(path).parent / f"{assembly.connection.connection_id}-fabrication.pdf"
    return generate_fabrication_drawing_from_reviewed_assembly(assembly, path)


# ======================================================================================
# 1. Non-zero reviewed offsets are printed and verified against the geometry.
# ======================================================================================
def test_non_zero_placement_is_printed_and_verified(assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection.pdf")
    text = _text(path)

    for placement in placed.attachment_placements:
        assert f"ATTACH PLACEMENT — {placement.member_mark}" in text
        assert (
            f"FROM {placement.surface_reference} FACE CENTROID TO CONNECTION ORIGIN"
            in text)
        assert (
            f"OFFSET X {placement.offset_mm[0]:g} "
            f"Y {placement.offset_mm[1]:g} "
            f"Z {placement.offset_mm[2]:g} mm" in text)
        assert f"FRAME {placement.frame_id}" in text

    result = verify_drawing_artifact(_dispatch(path, placed), assembly=placed)
    check = _checks(result)[CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE]
    assert check.status == CHECK_PASSED, check.detail
    assert result.verification_status == VERIFICATION_STATUS_VERIFIED


def test_placement_derived_transform_is_the_drawn_location(assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection-derived.pdf")
    text = _text(path)
    derived = placed.derived_connection_transform
    assert derived.established
    assert (
        f"CONNECTION LOCATION X {derived.translation_mm[0]:g}, "
        f"Y {derived.translation_mm[1]:g}, Z {derived.translation_mm[2]:g} mm"
        in text)
    result = verify_drawing_artifact(_dispatch(path, placed), assembly=placed)
    assert result.verification_status == VERIFICATION_STATUS_VERIFIED


def test_a_non_zero_permitted_orientation_is_printed_and_verified(
        assembly, tmp_path):
    # A small Z rotation is within the existing 7Q validation scope. The plate is rebuilt at
    # that orientation, the placements state it, and the drawing/verifier must agree.
    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    for entry in answer:
        entry["rotation_deg"] = [0.0, 0.0, 5.0]
    from app.cad_engine.reviewed_connection_assembly import (
        build_reviewed_two_member_connection_assembly,
    )
    location = dataclasses.replace(assembly.location, rotation_z=5.0)
    rotated = build_reviewed_two_member_connection_assembly(
        assembly.member_a, assembly.member_b, assembly.connection, location,
        assembly.attachment_a, assembly.attachment_b)
    placed = _assembly_with_placements(rotated, answer=answer)

    path = _draw(placed, tmp_path / "connection-rotated.pdf")
    text = _text(path)
    assert "ROT 0/0/5°" in text
    assert "RZ 5°" in text
    result = verify_drawing_artifact(_dispatch(path, placed), assembly=placed)
    assert result.verification_status == VERIFICATION_STATUS_VERIFIED


def test_multiple_members_share_one_placement_annotation(assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection-multi.pdf")
    text = _text(path)
    marks = {placement.member_mark for placement in placed.attachment_placements}
    assert marks == {"REAL-UB-CAD-001", "L2"}
    assert all(f"ATTACH PLACEMENT — {mark}" in text for mark in marks)
    result = verify_drawing_artifact(_dispatch(path, placed), assembly=placed)
    assert result.verification_status == VERIFICATION_STATUS_VERIFIED


# ======================================================================================
# 2. Missing / altered / contradictory annotations fail verification.
# ======================================================================================
def test_missing_annotation_fails_when_the_reviewed_assembly_requires_it(
        assembly, tmp_path):
    bare = assembly                         # no explicit placement records
    path = _draw(bare, tmp_path / "connection-bare.pdf")
    assert "ATTACH PLACEMENT —" not in _text(path)

    required = _assembly_with_placements(assembly)
    result = verify_drawing_artifact(_dispatch(path, required), assembly=required)
    check = _checks(result)[CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE]
    assert check.status == CHECK_FAILED
    assert "annotation" in check.detail.lower()
    assert result.verification_status == VERIFICATION_STATUS_FAILED


def test_altered_annotation_value_fails_verification(assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection-altered.pdf")

    answer = [dict(entry) for entry in _placement_answer_for(assembly)]
    answer[0]["offset_mm"] = [
        value + 10.0 for value in answer[0]["offset_mm"]]
    altered = _assembly_with_placements(assembly, answer=answer)
    result = verify_drawing_artifact(_dispatch(path, altered), assembly=altered)
    check = _checks(result)[CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE]
    assert check.status == CHECK_FAILED
    assert result.verification_status == VERIFICATION_STATUS_FAILED


def test_matching_text_alone_is_not_accepted_with_a_contradictory_transform(
        assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection-contradictory.pdf")

    real = placed.derived_connection_transform
    wrong = dataclasses.replace(
        real,
        translation_mm=(
            real.translation_mm[0] + 10.0,
            real.translation_mm[1],
            real.translation_mm[2],
        ),
    )
    contradictory = dataclasses.replace(
        placed, derived_connection_transform=wrong)
    result = verify_drawing_artifact(
        _dispatch(path, contradictory), assembly=contradictory)
    check = _checks(result)[CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE]
    assert check.status == CHECK_FAILED
    assert "matching text is not accepted" in check.detail
    assert result.verification_status == VERIFICATION_STATUS_FAILED


def test_an_unplaced_assembly_still_verifies_without_a_placement_annotation(
        assembly, tmp_path):
    path = _draw(assembly, tmp_path / "connection-pre-m63.pdf")
    assert "ATTACH PLACEMENT —" not in _text(path)
    result = verify_drawing_artifact(_dispatch(path, assembly), assembly=assembly)
    check = _checks(result)[CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE]
    assert check.status == CHECK_PASSED
    assert "no explicit attachment placement" in check.detail
    assert result.verification_status == VERIFICATION_STATUS_VERIFIED


# ======================================================================================
# 3. The annotation's datum/frame wording is explicit.
# ======================================================================================
def test_the_annotation_states_its_datum_and_frame(assembly, tmp_path):
    placed = _assembly_with_placements(assembly)
    path = _draw(placed, tmp_path / "connection-datum.pdf")
    text = _text(path)
    assert "FACE CENTROID TO CONNECTION ORIGIN" in text
    for placement in placed.attachment_placements:
        assert f"{placement.surface_reference}" in text
        assert f"{placement.plate_face_reference}" in text
        assert f"FRAME {placement.frame_id}" in text
    assert "NOT A PLATE DIMENSION" not in text  # no invented wording
