"""7AQ MULTI-ARTIFACT ACCEPTANCE — every verified artifact is required.

WHAT THIS PROVES
================
- Existing single-artifact acceptance is unchanged; the new `artifacts` tuple simply records
  the primary artifact.
- When 7AG supplies multiple artifacts, ALL must be VERIFIED before the connection is
  accepted. A FAILED or NOT_VERIFIABLE secondary blocks acceptance even when the primary
  connection artifact passed.
- `verified_artifact` remains the primary artifact, byte-for-byte, for backward compatibility.
- An artifact 7AG names that the dispatch never produced is refused.
- Repeated evaluation is deterministic.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import os

os.environ.setdefault("SUPABASE_URL", "https://7aq-multi.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "7aq-multi-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.drawing_output_verification import (  # noqa: E402
    ARTIFACT_KIND_CONNECTION,
    ARTIFACT_KIND_SINGLE_PART,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    VERIFICATION_STATUS_VERIFIED,
    VerifiedArtifact,
)
from app.cad_engine.production_acceptance import (  # noqa: E402
    ACCEPTANCE_STATUS_ACCEPTED,
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    accept_production_job,
)
from app.drawing_generator.interface import (  # noqa: E402
    generate_placed_member_fabrication_drawing_pdf,
)
from tests.test_project_extraction_intake import needs_real_capture  # noqa: E402
from tests.test_project_workflow import (  # noqa: E402
    CANDIDATE_IDS,
    _full_sequence,
    _record,
    _state,
)
from tests.test_real_world_single_part_drawing import _placed_member  # noqa: E402

FIXED_DATE = datetime.date(2026, 10, 17)


def _part_pdf(tmp_path):
    output = tmp_path / "part.pdf"
    generate_placed_member_fabrication_drawing_pdf(
        _placed_member(quantity=3), output, date=FIXED_DATE,
    )
    return output


def _part_record(path, status):
    return VerifiedArtifact(
        artifact_path=path,
        artifact_kind=ARTIFACT_KIND_SINGLE_PART,
        verification_status=status,
        artifact_format="pdf",
        file_size_bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        page_count=1,
        checks=(),
        failures=(),
    )


def _overall(*statuses):
    if VERIFICATION_STATUS_FAILED in statuses:
        return VERIFICATION_STATUS_FAILED
    if VERIFICATION_STATUS_NOT_VERIFIABLE in statuses:
        return VERIFICATION_STATUS_NOT_VERIFIABLE
    return VERIFICATION_STATUS_VERIFIED


def _workflow_with_secondary(w3, package_id, *, tmp_path, secondary_status,
                             dispatch_has_part=True):
    """The genuine accepted workflow with one additional 7AG artifact record."""
    part = _part_pdf(tmp_path)
    index = next(i for i, c in enumerate(w3.connections) if c.package_id == package_id)
    state = w3.connections[index]
    record = w3.connection_records[index]
    verification = record.verification_result
    primary = verification.artifacts[0]
    primary_path = str(verification.artifact_path)
    secondary = _part_record(part, secondary_status)
    overall = _overall(primary.verification_status, secondary_status)

    dispatch_files = record.dispatch_result.generated_files
    if dispatch_has_part:
        dispatch_files = dispatch_files + (part,)
    new_dispatch = dataclasses.replace(record.dispatch_result, generated_files=dispatch_files)
    new_verification = dataclasses.replace(
        verification, artifacts=(primary, secondary), verification_status=overall)

    extra = (str(part),) if dispatch_has_part else ()
    connections = list(w3.connections)
    connections[index] = dataclasses.replace(
        state,
        generated_files=state.generated_files + extra,
        verification_status=overall,
    )
    records = list(w3.connection_records)
    records[index] = dataclasses.replace(
        record, dispatch_result=new_dispatch, verification_result=new_verification)

    workflow = dataclasses.replace(
        w3,
        connections=tuple(connections),
        connection_records=tuple(records),
        generated_files=w3.generated_files + extra,
    )
    return workflow, part, primary_path


# ======================================================================================
# 1. Existing single-artifact acceptance is unchanged.
# ======================================================================================
@needs_real_capture
def test_single_artifact_acceptance_still_accepts_and_records_one_artifact(tmp_path):
    w3 = _full_sequence(tmp_path)[-1]
    job = accept_production_job(w3)

    assert job.status == ACCEPTANCE_STATUS_ACCEPTED
    for package_id in CANDIDATE_IDS:
        acceptance = next(a for a in job.connections if a.package_id == package_id)
        assert acceptance.accepted is True
        assert len(acceptance.artifacts) == 1
        record = acceptance.artifacts[0]
        assert record.artifact_kind == ARTIFACT_KIND_CONNECTION
        assert record.path == acceptance.verified_artifact
        assert record.verification_status == VERIFICATION_STATUS_VERIFIED


# ======================================================================================
# 2. Every verified artifact allows acceptance.
# ======================================================================================
@needs_real_capture
def test_all_verified_artifacts_are_accepted_together(tmp_path):
    w3 = _full_sequence(tmp_path)[-1]
    workflow, part, primary_path = _workflow_with_secondary(
        w3, CANDIDATE_IDS[0], tmp_path=tmp_path,
        secondary_status=VERIFICATION_STATUS_VERIFIED)

    job = accept_production_job(workflow)

    assert job.status == ACCEPTANCE_STATUS_ACCEPTED
    acceptance = next(a for a in job.connections if a.package_id == CANDIDATE_IDS[0])
    assert acceptance.accepted is True
    assert [a.artifact_kind for a in acceptance.artifacts] == [
        ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART]
    assert acceptance.artifacts[1].path == str(part)
    assert acceptance.artifacts[1].verification_status == VERIFICATION_STATUS_VERIFIED
    # Backward-compatible primary artifact is unchanged.
    assert acceptance.verified_artifact == primary_path


# ======================================================================================
# 3-4. A failed or NOT_VERIFIABLE secondary blocks acceptance.
# ======================================================================================
@pytest.mark.parametrize("status", [
    VERIFICATION_STATUS_FAILED, VERIFICATION_STATUS_NOT_VERIFIABLE,
], ids=["failed", "not-verifiable"])
@needs_real_capture
def test_a_secondary_that_is_not_verified_blocks_acceptance(tmp_path, status):
    w3 = _full_sequence(tmp_path)[-1]
    workflow, part, primary_path = _workflow_with_secondary(
        w3, CANDIDATE_IDS[0], tmp_path=tmp_path, secondary_status=status)

    job = accept_production_job(workflow)

    assert job.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    acceptance = next(a for a in job.connections if a.package_id == CANDIDATE_IDS[0])
    assert acceptance.accepted is False
    assert acceptance.artifacts[1].verification_status == status
    assert any(str(part) in note and "SINGLE_PART" in note
               for note in acceptance.failure_notes), acceptance.failure_notes
    # The primary artifact field still names the connection artifact.
    assert acceptance.verified_artifact == primary_path


# ======================================================================================
# 5. An artifact 7AG names but the dispatch did not produce is refused.
# ======================================================================================
@needs_real_capture
def test_an_artifact_not_produced_by_dispatch_is_refused(tmp_path):
    w3 = _full_sequence(tmp_path)[-1]
    workflow, part, _ = _workflow_with_secondary(
        w3, CANDIDATE_IDS[0], tmp_path=tmp_path,
        secondary_status=VERIFICATION_STATUS_VERIFIED, dispatch_has_part=False)

    job = accept_production_job(workflow)

    assert job.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    acceptance = next(a for a in job.connections if a.package_id == CANDIDATE_IDS[0])
    assert acceptance.accepted is False
    notes = (acceptance.reason, *acceptance.failure_notes)
    assert any("not produced by the recorded drawing dispatch" in note
               for note in notes), notes


# ======================================================================================
# 6. Repeated evaluation is deterministic.
# ======================================================================================
@needs_real_capture
def test_repeated_acceptance_is_deterministic(tmp_path):
    w3 = _full_sequence(tmp_path)[-1]
    workflow, _, _ = _workflow_with_secondary(
        w3, CANDIDATE_IDS[0], tmp_path=tmp_path,
        secondary_status=VERIFICATION_STATUS_VERIFIED)

    first = accept_production_job(workflow)
    second = accept_production_job(workflow)

    assert first == second
