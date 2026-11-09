"""M51A — DEDICATED WELDED REVIEW EVIDENCE: CONTRACT, ATOMIC WRITER, RECONSTRUCTION.

WHAT THIS PROVES
================
The M50 welded result can be turned into a typed record that binds the exact PDF bytes, SHA,
size, page count, reviewed welded specification, measured geometry, every verification check,
topology, reviewer, review instance/revision and recorded generator/verifier versions; that
the record is written by ONE RPC in the same transaction as its review revision; and that
reconstruction fails closed on changed bytes, a changed specification, a stale revision, a
different connection or a missing row.

WHAT THIS DOES NOT PROVE
========================
No live database is contacted. The writer/reader tests use in-memory doubles and the migration
checks are static text inspection. A passing test here is NOT proof that the prepared
migration is applied, that the deployed writer has the expected signature, or that production
storage is operational. Those require a separately authorised migration and a live readback.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine.connection_review_snapshot import (
    SnapshotRefused,
    build_review_snapshot,
)
from app.cad_engine.welded_review_evidence import (
    WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
    WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
    WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WeldedReviewEvidenceRefused,
    build_welded_review_evidence,
    reconstruct_welded_review_evidence,
)
from app.engineering_data.welded_review_evidence_repository import (
    WELDED_EVIDENCE_WRITER_FUNCTION,
    load_welded_review_evidence,
    persist_review_snapshot_with_welded_evidence,
    reconstruct_project_welded_evidence,
)
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT
from tests.test_real_world_m49_reviewed_welded_integration import _mapping
from tests.test_real_world_m50_production_welded_routing import (
    INSTANCE_ID,
    PACKAGE_ID,
    _record,
    _resolve,
    _synthetic_workflow,
)

REPO = Path(__file__).resolve().parent.parent
MIGRATION = REPO / "supabase" / "migrations" / "20261020000000_m51a_welded_review_evidence.sql"


# ======================================================================================
# Synthetic building blocks — all local and in-memory.
# ======================================================================================
def _resolved(tmp_path):
    (tmp_path / "workspace").mkdir()
    workflow = _synthetic_workflow()
    resolved = _resolve(workflow, tmp_path / "workspace", reviewer=OWNER)
    state, record = _record(resolved)
    return workflow, resolved, state, record


def _evidence(tmp_path):
    _workflow, resolved, _state, record = _resolved(tmp_path)
    return build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=resolved.revision,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=OWNER,
        dispatch=record.welded_dispatch,
    ), resolved, record


def _snapshot(resolved):
    return build_review_snapshot(
        resolved,
        project_id=PROJECT,
        evidence_rows={"steel_members": [], "connections": []},
        evidence_run_ids=(),
        previous_revision=0,
        prior_items=None,
    )


def _read_row(evidence):
    payload = evidence.to_rpc_payload()
    return {
        **payload,
        "recorded_at": "2026-10-20T00:00:00+00:00",
        "project_owner_id": OWNER,
    }


class _FakeResponse:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


class _FakeTable:
    def __init__(self, rows):
        self.rows = list(rows)
        self.filters = []

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def execute(self):
        rows = [
            row for row in self.rows
            if all(row.get(column) == value for column, value in self.filters)
        ]
        return _FakeResponse(rows)


class _FakeClient:
    """A ONE-CALL atomic writer double and a read-only table double.

    The writer double records the RPC only when it succeeds; a configured failure records
    NOTHING, modelling the database's all-or-nothing transaction. This is a mock-level
    guarantee and is never presented as proof of the live transaction.
    """

    def __init__(self, *, tables=None, read_rows=(), write_error=None):
        self.tables = {name: list(rows) for name, rows in (tables or {}).items()}
        self.read_rows = list(read_rows)
        self.write_error = write_error
        self.rpc_calls: list[tuple[str, dict]] = []
        self.writes: list[tuple[str, dict]] = []

    def table(self, name):
        return _FakeTable(self.tables.get(name, []))

    def rpc(self, name, params):
        self.rpc_calls.append((name, dict(params)))
        if name == WELDED_EVIDENCE_WRITER_FUNCTION:
            if self.write_error is not None:
                return _FailingResponse(self.write_error)
            self.writes.append((name, dict(params)))
            return _FakeResponse([])
        return _FakeResponse(self.read_rows)


class _FailingResponse:
    def __init__(self, error):
        self.error = error

    def execute(self):
        raise self.error


class _DbError(Exception):
    """The shape the repository's refusal translator reads from a PostgREST error."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ======================================================================================
# 1. Building the exact record from the genuine M50 result.
# ======================================================================================
def test_a_verified_welded_result_builds_the_exact_evidence_record(tmp_path):
    evidence, resolved, record = _evidence(tmp_path)
    assert evidence.project_id == PROJECT
    assert evidence.review_revision == resolved.revision == 1
    assert evidence.review_package_id == PACKAGE_ID
    assert evidence.review_instance_id == INSTANCE_ID
    assert evidence.reviewer_id == OWNER
    assert evidence.topology == "T_JOINT_90"
    assert evidence.generator_version == "m48-welded-t-joint-v1"
    assert evidence.verifier_version == "m48-welded-drawing-verifier-v1"
    assert evidence.artifact_size_bytes == len(evidence.artifact_bytes) == 5222
    assert evidence.artifact_page_count == 1
    assert hashlib.sha256(evidence.artifact_bytes).hexdigest() == evidence.artifact_sha256
    assert evidence.welded_specification["review_status"] == "approved"
    assert evidence.welded_specification["connection_type"] == "WELDED"
    assert evidence.geometry["weld_volume_mm3"] == pytest.approx(2880.0)
    assert evidence.verification_checks["drawing"]
    assert all(item.startswith("drawing:") for item in evidence.verification_checks["drawing"])
    # It is the exact bytes the M50 artifact reported, not a re-rendered approximation.
    assert evidence.artifact_sha256 == record.welded_dispatch.verification_result.sha256


# ======================================================================================
# 2-3. The RPC payload round-trips, and reconstruction preserves the detail.
# ======================================================================================
def test_the_rpc_payload_round_trips_through_the_read_shape(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    from app.cad_engine.welded_review_evidence import WeldedReviewEvidence

    payload = evidence.to_rpc_payload()
    assert payload["artifact_bytes_hex"] == evidence.artifact_bytes.hex()
    assert json.loads(json.dumps(payload))["artifact_sha256"] == evidence.artifact_sha256
    restored = WeldedReviewEvidence.from_read_row(_read_row(evidence))
    assert restored.artifact_bytes == evidence.artifact_bytes
    assert restored.artifact_sha256 == evidence.artifact_sha256
    assert restored.welded_specification == evidence.welded_specification
    assert restored.geometry == evidence.geometry
    assert restored.verification_checks == evidence.verification_checks


def test_reconstruction_preserves_the_detailed_geometry_and_checks(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    reconstructed = reconstruct_welded_review_evidence(
        evidence,
        persisted_answer=_mapping(),
        expected_project_id=PROJECT,
        expected_review_revision=1,
        expected_review_package_id=PACKAGE_ID,
        expected_review_instance_id=INSTANCE_ID,
        expected_reviewer_id=OWNER,
        project_owner_id=OWNER,
    )
    assert reconstructed.geometry.weld_volume_mm3 == pytest.approx(2880.0)
    assert reconstructed.geometry.weld_bounding_box_mm == (-80.0, 80.0, 5.0, 11.0, 12.0, 18.0)
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.drawing_checks == evidence.verification_checks["drawing"]
    assert reconstructed.geometry_checks == evidence.verification_checks["geometry"]
    assert reconstructed.dispatch_checks == evidence.verification_checks["dispatch"]


# ======================================================================================
# 4. Modified bytes, a wrong hash and a changed verifier fail closed.
# ======================================================================================
def test_modified_bytes_are_refused(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH


def test_a_mismatched_hash_is_refused(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    tampered = dataclasses.replace(evidence, artifact_sha256="0" * 64)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH


def test_a_changed_verifier_identifier_is_refused(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    tampered = dataclasses.replace(evidence, verifier_version="some-other-verifier")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED


def test_a_specification_that_disagrees_with_the_persisted_answer_is_refused(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(weld_size_mm=8),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


# ======================================================================================
# 5-6. Missing evidence, stale revisions and cross-connection attachment.
# ======================================================================================
def test_missing_evidence_fails_closed(tmp_path):
    client = _FakeClient(read_rows=())
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_project_welded_evidence(
            PROJECT, 1, PACKAGE_ID, review_instance_id=INSTANCE_ID, client=client,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE
    assert client.rpc_calls[0][0] == "read_welded_review_evidence"


def test_a_stale_revision_fails_closed(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=2,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH


def test_evidence_cannot_attach_to_another_project_or_connection(tmp_path):
    evidence, _resolved_, _record_ = _evidence(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as wrong_package:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id="RP-0002",
        )
    assert wrong_package.value.code == WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as wrong_project:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id="99999999-8888-4777-8666-555555555555",
            expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert wrong_project.value.code == WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH


# ======================================================================================
# 7. Invalid reviewer identity is refused at build time.
# ======================================================================================
def test_an_invalid_reviewer_identity_is_refused(tmp_path):
    _workflow, resolved, _state, record = _resolved(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        build_welded_review_evidence(
            project_id=PROJECT,
            review_revision=resolved.revision,
            review_package_id=PACKAGE_ID,
            review_instance_id=INSTANCE_ID,
            reviewer_id="reviewer-m50",  # not a UUID; never inferred from a claim
            dispatch=record.welded_dispatch,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY


# ======================================================================================
# 8. The atomic writer: one RPC, and a failure leaves no write behind (mock-level).
# ======================================================================================
def test_the_welded_writer_makes_one_atomic_revision_call(tmp_path):
    evidence, resolved, _record_ = _evidence(tmp_path)
    snapshot = _snapshot(resolved)
    client = _FakeClient()
    returned = persist_review_snapshot_with_welded_evidence(
        snapshot, evidence, review_instance_id=INSTANCE_ID, client=client,
    )
    assert returned is snapshot
    assert [name for name, _ in client.rpc_calls] == [WELDED_EVIDENCE_WRITER_FUNCTION]
    assert len(client.writes) == 1
    _name, params = client.writes[0]
    assert params["p_project_id"] == PROJECT
    assert params["p_review_revision"] == 1
    assert params["p_review_instance_id"] == INSTANCE_ID
    payload = json.loads(params["p_welded_evidence"])
    assert payload["artifact_sha256"] == evidence.artifact_sha256
    assert payload["artifact_bytes_hex"] == evidence.artifact_bytes.hex()
    assert payload["review_package_id"] == PACKAGE_ID
    assert payload["reviewer_id"] == OWNER
    # The snapshot payload is the ordinary review payload; the evidence is the added member.
    items = json.loads(params["p_items"])
    assert items[0]["review_package_id"] == PACKAGE_ID


def test_a_welded_evidence_write_failure_records_nothing(tmp_path):
    evidence, resolved, _record_ = _evidence(tmp_path)
    snapshot = _snapshot(resolved)
    client = _FakeClient(write_error=_DbError(
        "P0001",
        "WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER: reviewer is not the owner",
    ))
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        persist_review_snapshot_with_welded_evidence(
            snapshot, evidence, review_instance_id=INSTANCE_ID, client=client,
        )
    assert refused.value.code == "WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER"
    # ONE RPC, and the double records no committed write: mock-level atomicity only.
    assert len(client.rpc_calls) == 1
    assert client.writes == []


def test_a_snapshot_write_failure_never_yields_an_evidence_row(tmp_path):
    evidence, resolved, _record_ = _evidence(tmp_path)
    snapshot = _snapshot(resolved)
    client = _FakeClient(write_error=_DbError(
        "P0001",
        "SNAPSHOT_REFUSED_REVISION_GAP: instance records revision(s) up to 0",
    ))
    with pytest.raises(SnapshotRefused):
        persist_review_snapshot_with_welded_evidence(
            snapshot, evidence, review_instance_id=INSTANCE_ID, client=client,
        )
    assert client.writes == []
    assert len(client.rpc_calls) == 1


# ======================================================================================
# The repository reconstruction path, through the real snapshot reader and a fake store.
# ======================================================================================
def test_the_repository_reconstructs_the_record_and_its_revision(tmp_path):
    evidence, resolved, _record_ = _evidence(tmp_path)
    header, items = _snapshot(resolved).to_rows()
    header = dict(header, review_instance_id=INSTANCE_ID)
    items = [dict(item, review_instance_id=INSTANCE_ID) for item in items]
    client = _FakeClient(
        tables={
            "connection_review_snapshots": [header],
            "connection_review_items": items,
        },
        read_rows=[_read_row(evidence)],
    )
    reconstructed = reconstruct_project_welded_evidence(
        PROJECT, 1, PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        expected_reviewer_id=OWNER,
        client=client,
    )
    assert reconstructed.evidence.review_revision == 1
    assert reconstructed.geometry.weld_volume_mm3 == pytest.approx(2880.0)
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.drawing_checks == evidence.verification_checks["drawing"]


def test_the_reader_returns_absence_rather_than_an_empty_record(tmp_path):
    client = _FakeClient(read_rows=[])
    assert load_welded_review_evidence(PROJECT, 1, PACKAGE_ID, client=client) is None


# ======================================================================================
# Migration / RPC structural checks — STATIC INSPECTION ONLY.
# ======================================================================================
def test_the_m51a_migration_is_prepared_but_not_applied():
    source = MIGRATION.read_text()
    assert "AUTHORED, NOT APPLIED" in source
    assert "create table if not exists public.welded_review_evidence" in source
    for column in (
        "project_id", "review_revision", "review_package_id", "review_instance_id",
        "reviewer_id", "artifact_sha256", "artifact_size_bytes", "artifact_page_count",
        "artifact_bytes", "welded_specification", "geometry", "verification_checks",
        "topology", "generator_version", "verifier_version", "recorded_at",
    ):
        assert column in source
    assert "primary key (project_id, review_revision, review_package_id)" in source
    assert "references public.connection_review_items" in source
    assert "references public.connection_review_snapshots" in source
    assert "references public.connection_review_instances (id, project_id)" in source
    assert "welded_review_evidence_append_only" in source
    assert "execute function public.connection_review_append_only()" in source
    assert "enable row level security" in source
    assert "revoke update, delete, truncate" in source
    assert (
        "grant execute on function "
        "public.record_connection_review_snapshot_with_welded_evidence" in source)


def test_the_welded_writer_delegates_and_never_replaces_the_existing_writer():
    source = MIGRATION.read_text()
    # The existing writer and its tables are not altered by this file.
    assert "drop function public.record_connection_review_snapshot" not in source
    assert "create or replace function public.record_connection_review_snapshot(" not in source
    assert "alter table public.connection_review_snapshots" not in source
    assert "alter table public.connection_review_items" not in source
    # The new writer delegates to the existing instance-aware signature...
    assert "perform public.record_connection_review_snapshot(" in source
    assert (
        "to_regprocedure(\n"
        "        'public.record_connection_review_snapshot(uuid,integer,text,text,text,text,uuid)'"
        in source
    )
    # ...and inserts only after the review revision was written, in the same function.
    writer = source.split(
        "create function public.record_connection_review_snapshot_with_welded_evidence", 1)[1]
    assert writer.index("perform public.record_connection_review_snapshot(") \
        < writer.index("insert into public.welded_review_evidence")
    assert "WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER" in source
    assert "REVIEWER_NOT_PROJECT_OWNER" in source
    # The migration refuses to apply at all on a base without the delegated writer or the
    # instance columns its evidence is bound to.
    assert "M51A_REFUSED_WRITER_SIGNATURE" in source
    assert "M51A_REFUSED_INSTANCE_COLUMNS" in source
    assert "decode(v_evidence->>'artifact_bytes_hex', 'hex')" in source
    assert "octet_length(v_bytes) <> v_size" in source
