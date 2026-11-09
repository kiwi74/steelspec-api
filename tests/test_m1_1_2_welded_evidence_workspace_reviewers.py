"""M1.1.2 — ANY WORKSPACE MEMBER MAY RECORD WELDED EVIDENCE.

The approved product rule: an authenticated SteelSpec workspace user does not need to
own a project to review it. M1.1 made the backend workspace-wide and M1.1.1 made browser
project reads workspace-wide. The remaining database restriction was the welded-evidence
writer's predicate:

    reviewer_id = projects.user_id

This file proves that the prepared M1.1.2 migration removes that predicate while
preserving every identity, revision, package, instance, byte, hash, size, page, topology,
geometry, drawing and persisted-answer check; that the reviewer id is still recorded
verbatim; that the project creator is never rewritten; and that a second workspace member
can read evidence recorded by the first.

WHAT IS REAL AND WHAT IS DOUBLED
================================
The application contract, evidence builder, reconstruction verifier, repository
transport and SQL text are the real ones. The database is an in-memory double: the
migration is AUTHORED, NOT APPLIED, so no live PostgreSQL is contacted and no row is
written. A passing test here is NOT proof that the migration is applied or that the
live function has been replaced; that requires a separately authorised application and
readback.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine.welded_review_evidence import (
    WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
    WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH,
    WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WeldedReviewEvidenceRefused,
    build_welded_review_evidence,
    reconstruct_welded_review_evidence,
)
from app.engineering_data.welded_review_evidence_repository import (
    load_welded_review_evidence,
    persist_review_snapshot_with_welded_evidence,
    reconstruct_project_welded_evidence,
)
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT
from tests.test_real_world_m49_reviewed_welded_integration import _mapping
from tests.test_real_world_m50_production_welded_routing import INSTANCE_ID, PACKAGE_ID
from tests.test_real_world_m51a_welded_review_evidence import (
    _FakeClient,
    _read_row,
    _resolved,
    _snapshot,
)

REPO = Path(__file__).resolve().parent.parent
MIGRATIONS = REPO / "supabase" / "migrations"
M1_1_1 = MIGRATIONS / "20261105010000_m1_1_1_workspace_project_read_access.sql"
M1_1_2 = MIGRATIONS / "20261105020000_m1_1_2_welded_evidence_workspace_reviewers.sql"
M51A = MIGRATIONS / "20261020000000_m51a_welded_review_evidence.sql"
M52D = MIGRATIONS / "20261020010000_m52d_fix_welded_evidence_json_key.sql"
M65 = MIGRATIONS / "20261022000000_m65_welded_evidence_topology.sql"

#: The reviewer is a workspace colleague, never the project's recorded creator.
COLLEAGUE = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"
OTHER_PROJECT = "22222222-3333-4444-8555-666666666666"

#: The recorded hashes of the historical files this migration must not edit.
M51A_SHA256 = "5f212f81703846ede6184d81949bc9df9b3cc1434133296c09d43280f40fa517"
M52D_SHA256 = "55d95ff7508227408271443f16a87555e487ed7c9213ded3d803f70a33978c19"
M65_SHA256 = "3f520a03c4bba2b7139b792a854dbcc5ff9d42c6889c9239610ea343b234928d"


def _sql() -> str:
    return M1_1_2.read_text(encoding="utf-8")


def _executable() -> str:
    """The migration with `--` comment lines removed, lower-cased.

    The header deliberately NAMES the predicate it removes (`reviewer_id =
    projects.user_id`) and the historical file it is based on. Only executable SQL is
    inspected for the predicate.
    """
    lines = [
        line for line in _sql().splitlines()
        if not line.lstrip().startswith("--")
    ]
    return "\n".join(lines).lower()


def _function_body() -> str:
    text = _sql()
    start = text.index(
        "CREATE OR REPLACE FUNCTION "
        "public.record_connection_review_snapshot_with_welded_evidence")
    end = text.index("$function$;", start)
    return text[start:end]


def _function_sql() -> str:
    """The function body with its `--` comments removed."""
    return "\n".join(
        line for line in _function_body().splitlines()
        if not line.lstrip().startswith("--")
    )


def _evidence_for_colleague(tmp_path):
    """The genuine M50 welded record, recorded by a NON-owner workspace member."""
    _workflow, resolved, _state, record = _resolved(tmp_path)
    evidence = build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=resolved.revision,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=COLLEAGUE,
        dispatch=record.welded_dispatch,
    )
    return evidence, resolved


# --------------------------------------------------------------------------------------
# 1. The migration is later than M1.1.1 and leaves the applied files untouched.
# --------------------------------------------------------------------------------------
def test_the_migration_is_newer_than_m1_1_1_and_does_not_edit_history():
    assert M1_1_2.exists()
    assert M1_1_2.name > M1_1_1.name
    assert hashlib.sha256(M51A.read_bytes()).hexdigest() == M51A_SHA256
    assert hashlib.sha256(M52D.read_bytes()).hexdigest() == M52D_SHA256
    assert hashlib.sha256(M65.read_bytes()).hexdigest() == M65_SHA256


def test_the_migration_is_authored_not_applied():
    text = _sql()
    assert "AUTHORED, NOT APPLIED" in text
    assert text.lower().count("begin;") == 1
    assert text.lower().count("commit;") == 1
    assert "notify pgrst, 'reload schema';" in text.lower()


# --------------------------------------------------------------------------------------
# 2. The ownership predicate is gone from executable SQL.
# --------------------------------------------------------------------------------------
def test_the_owner_predicate_is_removed_from_the_writer():
    executable = _executable()
    body = _function_sql().lower()

    # The old lookup, variable and comparison do not occur in the function body.
    assert "v_owner" not in body
    assert "into v_owner" not in body
    assert "reviewer_id')::uuid <> v_owner" not in body
    assert "reviewer_id = projects.user_id" not in executable
    assert "reviewer_not_project_owner" not in executable


def test_the_project_must_still_exist():
    body = _function_sql().lower()
    assert "WELDED_EVIDENCE_REFUSED_PROJECT_UNKNOWN" in _function_sql()
    assert "from public.projects as project" in body
    assert "where project.id = p_project_id" in body
    # Existence is checked, but the project's creator is not an access predicate.
    assert "project.user_id" not in body


def test_the_reviewer_id_is_inserted_verbatim_and_never_relabelled():
    body = _function_sql()
    assert "(v_evidence->>'reviewer_id')::uuid" in body
    # No other source of the recorded reviewer exists in the body.
    assert body.count("reviewer_id") >= 1
    assert "v_owner" not in body
    assert "projects.user_id" not in body


# --------------------------------------------------------------------------------------
# 3. Every genuine integrity and authority safeguard remains.
# --------------------------------------------------------------------------------------
def test_every_pre_existing_integrity_check_is_preserved():
    body = _function_body()
    for marker in (
        "WELDED_EVIDENCE_REFUSED_WRITER_SIGNATURE",
        "WELDED_EVIDENCE_REFUSED_NO_REVIEW_INSTANCE",
        "WELDED_EVIDENCE_REFUSED_INSTANCE_NOT_OF_PROJECT",
        "WELDED_EVIDENCE_REFUSED_MISSING_PAYLOAD",
        "WELDED_EVIDENCE_REFUSED_MALFORMED_PAYLOAD",
        "WELDED_EVIDENCE_REFUSED_MISSING_FIELD",
        "WELDED_EVIDENCE_REFUSED_PROJECT_MISMATCH",
        "WELDED_EVIDENCE_REFUSED_INSTANCE_MISMATCH",
        "WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH",
        "WELDED_EVIDENCE_REFUSED_PACKAGE_NOT_IN_REVISION",
        "WELDED_EVIDENCE_REFUSED_HASH",
        "WELDED_EVIDENCE_REFUSED_SIZE",
        "WELDED_EVIDENCE_REFUSED_PAGE_COUNT",
        "WELDED_EVIDENCE_REFUSED_BYTES",
        "WELDED_EVIDENCE_REFUSED_BYTE_SIZE_MISMATCH",
        "WELDED_EVIDENCE_REFUSED_TOPOLOGY",
        "WELDED_EVIDENCE_REFUSED_VERSION",
        "WELDED_EVIDENCE_REFUSED_CHECKS",
        "WELDED_EVIDENCE_REFUSED_STRUCTURE",
        "WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY",
    ):
        assert marker in body, marker
    for expression in (
        "v_evidence::jsonb ? v_key",
        "decode(v_evidence->>'artifact_bytes_hex', 'hex')",
        "octet_length(v_bytes) <> v_size",
        "json_array_length(v_evidence->'verification_checks'->'drawing') = 0",
    ):
        assert expression in body, expression


def test_the_writer_still_delegates_to_the_existing_snapshot_writer():
    body = _function_body()
    assert "perform public.record_connection_review_snapshot(" in body
    assert body.index("perform public.record_connection_review_snapshot(") \
        < body.index("insert into public.welded_review_evidence")


def test_the_writer_still_dispatches_by_topology_and_versions():
    body = _function_body()
    assert "v_evidence->>'topology' <> 'T_JOINT_90'" in body
    assert "generator_version" in body
    assert "verifier_version" in body
    assert "json_typeof(v_evidence->'welded_specification') <> 'object'" in body
    assert "json_typeof(v_evidence->'geometry') <> 'object'" in body


def test_the_function_stays_service_role_only_and_security_invoker():
    executable = _executable()
    assert "security definer" not in executable
    assert "revoke all on function public.record_connection_review_snapshot_with_welded_evidence" \
        in executable
    assert "from public, anon, authenticated;" in executable
    assert "grant execute on function public.record_connection_review_snapshot_with_welded_evidence" \
        in executable
    assert "to service_role;" in executable
    assert "to anon" not in executable
    assert "to authenticated" not in executable


def test_no_unrelated_table_function_or_policy_is_touched():
    executable = _executable()
    for forbidden in (
        "alter table",
        "create table",
        "drop table",
        "drop function",
        "create policy",
        "drop policy",
        "alter policy",
        "insert into public.projects",
        "update public.projects",
        "delete from public.projects",
        "update public.",
        "delete from ",
        "truncate ",
        "storage.",
        "fab_drawings",
    ):
        assert forbidden not in executable, forbidden


def test_the_preflight_refuses_an_m65_or_unrecognised_writer():
    executable = _executable()
    assert "m1_1_2_refused_writer_signature" in executable
    assert "m1_1_2_refused_m65_present" in executable
    assert "m1_1_2_refused_unrecognised_writer" in executable
    assert "pg_get_functiondef" in executable
    assert "shs_pfc_tee" in executable


# --------------------------------------------------------------------------------------
# 4. User A records evidence on User B's project; the reviewer and creator differ.
# --------------------------------------------------------------------------------------
def test_a_non_owner_can_persist_welded_evidence_as_themselves(tmp_path):
    evidence, resolved = _evidence_for_colleague(tmp_path)
    snapshot = _snapshot(resolved)
    client = _FakeClient()

    returned = persist_review_snapshot_with_welded_evidence(
        snapshot, evidence, review_instance_id=INSTANCE_ID, client=client,
    )

    assert returned is snapshot
    assert [name for name, _ in client.rpc_calls] == [
        "record_connection_review_snapshot_with_welded_evidence"]
    assert len(client.writes) == 1
    _name, params = client.writes[0]
    assert params["p_project_id"] == PROJECT
    payload = params["p_welded_evidence"]
    decoded = json.loads(payload)
    assert decoded["project_id"] == PROJECT
    assert decoded["reviewer_id"] == COLLEAGUE
    assert decoded["reviewer_id"] != OWNER
    # The project's recorded creator is not read, rewritten or substituted.
    assert client.tables == {}


def test_the_recorded_reviewer_is_not_the_project_owner(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    assert evidence.reviewer_id == COLLEAGUE
    assert evidence.reviewer_id != OWNER


# --------------------------------------------------------------------------------------
# 5. User B reads the evidence recorded by User A.
# --------------------------------------------------------------------------------------
def test_another_workspace_member_reads_the_evidence_without_a_caller_binding(tmp_path):
    evidence, resolved = _evidence_for_colleague(tmp_path)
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

    stored = load_welded_review_evidence(PROJECT, 1, PACKAGE_ID, client=client)
    assert stored is not None
    assert stored.evidence.reviewer_id == COLLEAGUE
    assert stored.project_owner_id == OWNER

    reconstructed = reconstruct_project_welded_evidence(
        PROJECT, 1, PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        expected_reviewer_id=None,
        client=client,
    )
    assert reconstructed.evidence.reviewer_id == COLLEAGUE
    assert reconstructed.drawing_verification.verified is True
    assert reconstructed.drawing_checks == evidence.verification_checks["drawing"]


def test_the_stored_identity_cannot_be_reinterpreted_as_the_project_owner(tmp_path):
    evidence, resolved = _evidence_for_colleague(tmp_path)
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

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_project_welded_evidence(
            PROJECT, 1, PACKAGE_ID,
            review_instance_id=INSTANCE_ID,
            expected_reviewer_id=OWNER,
            client=client,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVIEWER_MISMATCH


# --------------------------------------------------------------------------------------
# 6. Every evidence-integrity check still refuses the same tampering.
# --------------------------------------------------------------------------------------
def test_changed_bytes_are_still_refused(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH


def test_a_changed_specification_is_still_refused(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(weld_size_mm=8),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


def test_a_stale_revision_is_still_refused(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=2,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH


def test_another_project_or_package_is_still_refused(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as wrong_project:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=OTHER_PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert wrong_project.value.code == WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as wrong_package:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id="RP-OTHER",
        )
    assert wrong_package.value.code == WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH


def test_a_changed_verifier_is_still_refused(tmp_path):
    evidence, _resolved_ = _evidence_for_colleague(tmp_path)
    tampered = dataclasses.replace(evidence, verifier_version="some-other-verifier")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED


def test_a_non_uuid_reviewer_is_still_refused_at_build_time(tmp_path):
    _workflow, resolved, _state, record = _resolved(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        build_welded_review_evidence(
            project_id=PROJECT,
            review_revision=resolved.revision,
            review_package_id=PACKAGE_ID,
            review_instance_id=INSTANCE_ID,
            reviewer_id="user-a",  # a name is not an authenticated identity
            dispatch=record.welded_dispatch,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY


# --------------------------------------------------------------------------------------
# 7. The M1.1.1 read/privacy/write safeguards are unchanged.
# --------------------------------------------------------------------------------------
def test_m1_1_1_still_grants_workspace_reads_to_authenticated_only():
    text = M1_1_1.read_text(encoding="utf-8")
    assert text.count("for select to authenticated using (true);") == 12
    assert text.count("on storage.objects for select to authenticated") == 4
    assert " to anon" not in text.lower()


def test_m1_1_1_still_preserves_profile_and_invoice_privacy():
    lines = [
        line for line in M1_1_1.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("--")
    ]
    executable = "\n".join(lines).lower()
    assert "public.profiles" not in executable
    assert "public.invoices" not in executable
    assert "public.steel_sections" not in executable
    assert "clarification" not in executable
    assert "storage.buckets" not in executable


def test_m1_1_1_still_leaves_direct_browser_writes_alone():
    lines = [
        line for line in M1_1_1.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("--")
    ]
    executable = "\n".join(lines).lower()
    assert "for insert" not in executable
    assert "for update" not in executable
    assert "for delete" not in executable
    assert "for all" not in executable
    assert "public = true" not in executable
    assert "fabrication-drawings" not in executable
