"""7AG MULTI-ARTIFACT VERIFICATION — every recorded artifact, independently.

WHAT THIS PROVES
================
- One recorded artifact keeps the existing primary fields and status exactly.
- Multiple artifacts are each verified on their own; the primary connection artifact
  remains the singular result's path/SHA/page count/checks.
- A single-part artifact is verified for integrity plus the caller-supplied IDENTITY
  fields only (piece mark, section, length, quantity as title-block text). No dimensional
  or engineering correctness is claimed.
- A corrupt/missing secondary artifact fails the overall result even when the primary
  passes; an additional artifact with no expectation is NOT_VERIFIABLE, never VERIFIED.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import os

os.environ.setdefault("SUPABASE_URL", "https://7ag-multi.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "7ag-multi-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.assembly import PlacedMember  # noqa: E402
from app.cad_engine.drawing_dispatch import dispatch_fabrication_drawing  # noqa: E402
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    ARTIFACT_KIND_CONNECTION,
    ARTIFACT_KIND_SINGLE_PART,
    ARTIFACT_KIND_UNKNOWN,
    CHECK_FILE_EXISTS,
    CHECK_FORMAT_READABLE,
    CHECK_IDENTITY_VERIFIABLE,
    SinglePartArtifactExpectation,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    VERIFICATION_STATUS_VERIFIED,
    verify_drawing_artifact,
)
from app.cad_engine.fabrication_output_gate import evaluate_fabrication_output_gate  # noqa: E402
from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_placed_member_fabrication_drawing_pdf,
)
from tests.test_fabrication_output_gate import _auto_pipeline  # noqa: E402
from tests.test_real_world_multi_member_connection import Page5SectionMatcher  # noqa: E402

FIXED_DATE = datetime.date(2026, 10, 17)
SECTION = Page5SectionMatcher.SECTIONS["310UB40"]


@pytest.fixture()
def connection_dispatch(tmp_path):
    pipeline = _auto_pipeline()
    gate = evaluate_fabrication_output_gate(pipeline)
    result = dispatch_fabrication_drawing(gate, pipeline, tmp_path / "out")
    assert result.generated_files, result.output_status
    return pipeline, result


def _part_pdf(tmp_path, *, mark="005", quantity=2):
    member = ValidatedSteelMember(
        mark=mark, section="310UB40", length_mm=5017, material="300",
        orientation=None, connection_refs=[],
        source_refs=[{"page": 5, "drawing_id": "SELBY-C1136"}],
        validation_status="extracted", section_properties=dict(SECTION),
    )
    placement = MemberPlacement(x=100.0, y=200.0, z=300.0, rotation_z=30.0)
    placed = PlacedMember(
        mark=mark, geometry=place_member_geometry(generate_geometry(member), placement),
        placement=placement, validated_member=member, quantity=quantity,
    )
    output = tmp_path / f"{mark}-part.pdf"
    generate_placed_member_fabrication_drawing_pdf(placed, output, date=FIXED_DATE)
    return output


def _expectation(path, **overrides):
    fields = dict(piece_mark="005", section="310UB40", length_mm=5017, quantity=2)
    fields.update(overrides)
    return SinglePartArtifactExpectation(path=path, **fields)


# ======================================================================================
# 1. One artifact — existing primary behaviour unchanged.
# ======================================================================================
def test_one_artifact_keeps_the_existing_primary_result(connection_dispatch):
    pipeline, result = connection_dispatch
    verified = verify_drawing_artifact(result, assembly=pipeline.reviewed_assembly)

    assert verified.verification_status == VERIFICATION_STATUS_VERIFIED
    assert len(verified.artifacts) == 1
    record = verified.artifacts[0]
    assert record.artifact_kind == ARTIFACT_KIND_CONNECTION
    assert record.artifact_path == verified.artifact_path == result.generated_files[0]
    assert record.sha256 == verified.sha256
    assert record.checks == verified.checks


# ======================================================================================
# 2. Multiple artifacts — each verified independently.
# ======================================================================================
def test_every_artifact_is_independently_verified(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    part = _part_pdf(tmp_path, quantity=2)
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], part))

    verified = verify_drawing_artifact(
        combined, assembly=pipeline.reviewed_assembly,
        single_part_expectations=(_expectation(part, quantity=2),),
    )

    assert verified.verification_status == VERIFICATION_STATUS_VERIFIED
    assert [record.artifact_kind for record in verified.artifacts] == [
        ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART]

    primary, secondary = verified.artifacts
    # Primary fields keep their existing meaning.
    assert verified.artifact_path == primary.artifact_path == result.generated_files[0]
    assert verified.sha256 == primary.sha256
    assert verified.checks == primary.checks
    # Secondary has its own independent record.
    assert secondary.verification_status == VERIFICATION_STATUS_VERIFIED
    assert secondary.sha256 == hashlib.sha256(part.read_bytes()).hexdigest()
    assert secondary.page_count == 1
    # Identity only — no engineering/dimensional claim.
    assert CHECK_IDENTITY_VERIFIABLE in {check.code for check in secondary.checks}
    assert "GEOMETRY_FIELDS_VERIFIABLE" not in {check.code for check in secondary.checks}
    assert "every recorded artifact" in "\n".join(verified.summary)


# ======================================================================================
# 3. Corrupt / missing secondary artifact fails the overall result.
# ======================================================================================
def test_a_missing_secondary_artifact_fails_the_overall_result(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    missing = tmp_path / "missing-part.pdf"
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], missing))

    verified = verify_drawing_artifact(
        combined, assembly=pipeline.reviewed_assembly,
        single_part_expectations=(SinglePartArtifactExpectation(missing, piece_mark="005"),),
    )

    assert verified.verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[0].verification_status == VERIFICATION_STATUS_VERIFIED
    assert verified.artifacts[1].verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[1].failures[0].code == CHECK_FILE_EXISTS


def test_a_corrupt_secondary_artifact_fails_the_overall_result(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    corrupt = tmp_path / "corrupt-part.pdf"
    corrupt.write_bytes(b"%PDF-1.4\nthis is not a real pdf " * 20)
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], corrupt))

    verified = verify_drawing_artifact(
        combined, assembly=pipeline.reviewed_assembly,
        single_part_expectations=(SinglePartArtifactExpectation(corrupt, piece_mark="005"),),
    )

    assert verified.verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[0].verification_status == VERIFICATION_STATUS_VERIFIED
    assert verified.artifacts[1].verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[1].failures[0].code == CHECK_FORMAT_READABLE


# ======================================================================================
# 4. No expectation → integrity only, identity NOT_VERIFIABLE.
# ======================================================================================
def test_an_additional_artifact_without_expectation_is_not_claimed_verified(
        connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    part = _part_pdf(tmp_path)
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], part))

    verified = verify_drawing_artifact(combined, assembly=pipeline.reviewed_assembly)

    assert verified.artifacts[0].verification_status == VERIFICATION_STATUS_VERIFIED
    secondary = verified.artifacts[1]
    assert secondary.artifact_kind == ARTIFACT_KIND_UNKNOWN
    assert secondary.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE
    identity = next(check for check in secondary.checks
                    if check.code == CHECK_IDENTITY_VERIFIABLE)
    assert identity.status == "NOT_VERIFIABLE_FROM_ARTIFACT"
    assert verified.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE


# ======================================================================================
# 5. Identity mismatch fails the part artifact.
# ======================================================================================
def test_a_single_part_identity_mismatch_fails(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    part = _part_pdf(tmp_path, mark="005", quantity=2)
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], part))

    verified = verify_drawing_artifact(
        combined, assembly=pipeline.reviewed_assembly,
        single_part_expectations=(_expectation(part, piece_mark="043"),),
    )

    assert verified.verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[1].verification_status == VERIFICATION_STATUS_FAILED
    assert verified.artifacts[1].failures[0].code == CHECK_IDENTITY_VERIFIABLE


# ======================================================================================
# 6. Deterministic ordering and primary compatibility.
# ======================================================================================
def test_order_is_dispatch_order_and_results_are_deterministic(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    part = _part_pdf(tmp_path)
    combined = dataclasses.replace(
        result, generated_files=(result.generated_files[0], part))

    first = verify_drawing_artifact(combined, assembly=pipeline.reviewed_assembly)
    second = verify_drawing_artifact(combined, assembly=pipeline.reviewed_assembly)

    assert first == second
    assert [record.artifact_path for record in first.artifacts] == \
        list(combined.generated_files)
    assert first.artifact_path == combined.generated_files[0]


# ======================================================================================
# 7. Expectations may not name the primary artifact or an unrecorded file.
# ======================================================================================
def test_expectations_must_name_additional_recorded_artifacts(connection_dispatch, tmp_path):
    pipeline, result = connection_dispatch
    primary = result.generated_files[0]

    with pytest.raises(ValueError, match="PRIMARY connection artifact"):
        verify_drawing_artifact(
            result, assembly=pipeline.reviewed_assembly,
            single_part_expectations=(SinglePartArtifactExpectation(primary, piece_mark="005"),),
        )

    part = _part_pdf(tmp_path)
    combined = dataclasses.replace(result, generated_files=(primary, part))
    with pytest.raises(ValueError, match="did not record"):
        verify_drawing_artifact(
            combined, assembly=pipeline.reviewed_assembly,
            single_part_expectations=(
                SinglePartArtifactExpectation(tmp_path / "not-recorded.pdf", piece_mark="005"),
            ),
        )
