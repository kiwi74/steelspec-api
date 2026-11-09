"""M1.1.3 — M65 / WORKSPACE REVIEWER RECONCILIATION.

The final writer must combine:

  * M65's `T_JOINT_90` and `SHS_PFC_TEE` topology support;
  * M1.1.2's removal of the `reviewer_id = projects.user_id` predicate;
  * the authenticated caller's reviewer id recorded verbatim;
  * every M52D/M65 evidence-integrity refusal;
  * SECURITY INVOKER and `service_role`-only execution.

The SQL is authored, not applied. The static tests inspect the real migration
text. The application tests use the real evidence builders/reconstructors and
in-memory database doubles. The disposable PostgreSQL harness (run separately,
not from this file) proves the SQL state machine at runtime.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

from app.cad_engine.connection_review_snapshot import (
    ReviewSnapshot,
    ReviewSnapshotItem,
)
from app.cad_engine.welded_review_evidence import (
    SUPPORTED_EVIDENCE_TOPOLOGIES,
    WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED,
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
    WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT,
    WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
    WeldedReviewEvidenceRefused,
    build_welded_review_evidence,
    reconstruct_welded_review_evidence,
)
from app.engineering_data.welded_review_evidence_repository import (
    persist_review_snapshot_with_welded_evidence,
)
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT
from tests.test_real_world_m49_reviewed_welded_integration import _mapping
from tests.test_real_world_m50_production_welded_routing import INSTANCE_ID, PACKAGE_ID
from tests.test_real_world_m51a_welded_review_evidence import (
    _FakeClient,
    _resolved,
    _snapshot,
)
from tests.test_real_world_m64_welded_shs_pfc import MATCHER, PFC_ROW, SHS_ROW
from tests.test_real_world_m65_topology_aware_welded_evidence import (
    S_INSTANCE,
    S_PROJECT,
    S_REVIEWER,
    _build,
    _reconstruct_shs,
    _shs_dispatch,
    _shs_evidence,
    _shs_mapping,
)

REPO = Path(__file__).resolve().parent.parent
MIGRATIONS = REPO / "supabase" / "migrations"
M51A = MIGRATIONS / "20261020000000_m51a_welded_review_evidence.sql"
M52D = MIGRATIONS / "20261020010000_m52d_fix_welded_evidence_json_key.sql"
M65 = MIGRATIONS / "20261022000000_m65_welded_evidence_topology.sql"
M1_1_2 = MIGRATIONS / "20261105020000_m1_1_2_welded_evidence_workspace_reviewers.sql"
M1_1_3 = MIGRATIONS / (
    "20261105030000_m1_1_3_m65_workspace_reviewer_reconciliation.sql")

M51A_SHA256 = "5f212f81703846ede6184d81949bc9df9b3cc1434133296c09d43280f40fa517"
M52D_SHA256 = "55d95ff7508227408271443f16a87555e487ed7c9213ded3d803f70a33978c19"
M1_1_2_SHA256 = "3f7dae87b430c21c22a989c5b91b87cad0f485e30a1ec9e97911f2024aed926a"
M65_OLD_SHA256 = "836b5e878c4b60353e40de0d83bb94345512e9c5cbf05b57b262bc4cc5e1f728"
M65_NEW_SHA256 = "3f520a03c4bba2b7139b792a854dbcc5ff9d42c6889c9239610ea343b234928d"
M1_1_3_SHA256 = "434f3578e1f24d31bb41256bce27fb700b341646e6fc291ff9968e498b0922e0"

NON_OWNER = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"


def _sql() -> str:
    return M1_1_3.read_text(encoding="utf-8")


def _executable() -> str:
    return "\n".join(
        line for line in _sql().splitlines()
        if not line.lstrip().startswith("--")
    ).lower()


def _body() -> str:
    text = _sql()
    start = text.index(
        "CREATE OR REPLACE FUNCTION "
        "public.record_connection_review_snapshot_with_welded_evidence")
    end = text.index("$function$;", start)
    return text[start:end]


def _body_sql() -> str:
    return "\n".join(
        line for line in _body().splitlines()
        if not line.lstrip().startswith("--")
    )


def _m65_sql() -> str:
    return M65.read_text(encoding="utf-8")


def _m65_executable() -> str:
    return "\n".join(
        line for line in _m65_sql().splitlines()
        if not line.lstrip().startswith("--")
    ).lower()


def _shs_snapshot() -> ReviewSnapshot:
    item = ReviewSnapshotItem(
        review_package_id="RP-0001", connection_id=None, decision="REVIEW",
        output_status="GENERATED", verification_status="VERIFIED",
        last_processed_revision=1, blocker_codes=(), warning_codes=(),
        ai_readings={}, evidence={}, provenance={}, tasks=(), generated_files=(),
    )
    return ReviewSnapshot(
        project_id=S_PROJECT, review_revision=1, project_status="REVIEW",
        evidence_identity={}, evidence_run_ids=(), items=(item,),
    )


# ======================================================================================
# 1. Hashes and historical migration preservation.
# ======================================================================================
def test_historical_hashes_are_preserved_and_only_m65_changes():
    assert hashlib.sha256(M51A.read_bytes()).hexdigest() == M51A_SHA256
    assert hashlib.sha256(M52D.read_bytes()).hexdigest() == M52D_SHA256
    assert hashlib.sha256(M1_1_2.read_bytes()).hexdigest() == M1_1_2_SHA256
    assert hashlib.sha256(M65.read_bytes()).hexdigest() == M65_NEW_SHA256
    assert hashlib.sha256(M65.read_bytes()).hexdigest() != M65_OLD_SHA256
    assert hashlib.sha256(M1_1_3.read_bytes()).hexdigest() == M1_1_3_SHA256


def test_m113_sorts_after_m112_and_is_authored_not_applied():
    assert M1_1_3.name > M1_1_2.name
    text = _sql()
    assert "AUTHORED, NOT APPLIED" in text
    assert text.lower().count("begin;") == 1
    assert text.lower().count("commit;") == 1
    assert "notify pgrst, 'reload schema';" in text.lower()


# ======================================================================================
# 2. Four-state preflight and fail-closed refusals.
# ======================================================================================
def test_preflight_tracks_four_independent_state_markers():
    text = _sql()
    for marker in (
        "v_has_jsonb", "v_has_owner", "v_has_shs", "v_has_identity",
        "'v_evidence::jsonb ? v_key'",
        "'select project.user_id'",
        "'SHS_PFC_TEE'",
        "WELDED_EVIDENCE_REFUSED_REVIEWER_IDENTITY",
    ):
        assert marker in text, marker
    for state_comment in ("-- M52D", "-- M65", "-- M1.1.2", "-- M1.1.3"):
        assert state_comment in text, state_comment


def test_preflight_refuses_missing_signatures_writers_tables_roles_and_unknown_states():
    text = _sql()
    for code in (
        "M1_1_3_REFUSED_WRITER_SIGNATURE",
        "M1_1_3_REFUSED_DELEGATED_WRITER",
        "M1_1_3_REFUSED_EVIDENCE_TABLE",
        "M1_1_3_REFUSED_ROLES",
        "M1_1_3_REFUSED_M51A_ONLY",
        "M1_1_3_REFUSED_UNRECOGNISED_WRITER",
        "M1_1_3_REFUSED_UNEXPECTED_TOPOLOGY",
    ):
        assert code in text, code
    assert "to_regprocedure(" in text.lower()
    assert "to_regclass(" in text.lower()
    assert "to_regrole(" in text.lower()


def test_preflight_recognises_already_installed_m113_for_idempotency():
    text = _sql()
    assert "-- M1.1.3: already installed, safe reapplication" in text
    assert "not v_has_owner and v_has_shs and v_has_identity" in text


# ======================================================================================
# 3. Final function body: both topologies, no owner predicate, reviewer verbatim.
# ======================================================================================
def test_body_has_both_topologies_and_no_owner_predicate():
    body = _body_sql().lower()
    assert "(v_evidence->>'topology') not in ('t_joint_90', 'shs_pfc_tee')" in body
    assert "v_owner" not in body
    assert "select project.user_id" not in body
    assert "reviewer_not_project_owner" not in body
    assert "welded_evidence_refused_reviewer_identity" in body
    assert "from public.projects as project" in body
    assert "where project.id = p_project_id" in body
    assert "(v_evidence->>'reviewer_id')::uuid" in body


def test_body_preserves_every_integrity_refusal():
    body = _body()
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
        "perform public.record_connection_review_snapshot(",
        "insert into public.welded_review_evidence",
        "decode(v_evidence->>'artifact_bytes_hex', 'hex')",
        "octet_length(v_bytes) <> v_size",
    ):
        assert marker in body, marker


def test_body_keeps_delegated_write_before_insert_and_no_project_write():
    body = _body_sql()
    assert body.index("perform public.record_connection_review_snapshot(") \
        < body.index("insert into public.welded_review_evidence")
    for forbidden in (
        "insert into public.projects",
        "update public.projects",
        "delete from public.projects",
        "alter table public.projects",
    ):
        assert forbidden not in body.lower()


# ======================================================================================
# 4. Table CHECK and postflight.
# ======================================================================================
def test_table_check_is_widened_and_unexpected_values_are_refused():
    executable = _executable()
    assert "drop constraint if exists welded_review_evidence_topology_check" in executable
    assert "add constraint welded_review_evidence_topology_check" in executable
    assert "check (topology in ('t_joint_90', 'shs_pfc_tee'))" in executable
    assert "m1_1_3_refused_unexpected_topology" in executable
    assert "topology is null" in executable


def test_constraint_postflight_checks_table_kind_validation_and_vocabulary():
    text = _sql()
    assert "conrelid = 'public.welded_review_evidence'::regclass" in text
    assert "conname = 'welded_review_evidence_topology_check'" in text
    assert "contype = 'c'" in text
    assert "convalidated" in text
    assert "regexp_matches(" in text
    assert "array_length(v_values, 1) <> 2" in text
    assert "v_values @> array['T_JOINT_90', 'SHS_PFC_TEE']" in text


def test_acl_postflight_checks_service_role_public_anon_and_authenticated():
    text = _sql()
    assert "revoke all on function public.record_connection_review_snapshot_with_welded_evidence" \
        in text
    assert "from public, anon, authenticated;" in text
    assert "to service_role;" in text
    assert "has_function_privilege(" in text
    assert "'service_role'" in text
    assert "'anon'" in text
    assert "'authenticated'" in text
    assert "aclexplode(proc.proacl)" in text
    assert "acl.grantee = 0" in text
    assert "acl.privilege_type = 'EXECUTE'" in text
    assert "proacl" in text


def test_postflight_failure_raises_so_the_transaction_rolls_back():
    text = _sql()
    assert "M1_1_3_POSTFLIGHT_FAILED" in text
    assert text.index("M1_1_3_POSTFLIGHT_FAILED") < text.index("commit;")


# ======================================================================================
# 5. M65 guard.
# ======================================================================================
def test_m65_guard_refuses_an_owner_free_writer_and_unknown_basis():
    text = _m65_sql()
    for code in (
        "M65_REFUSED_WRITER_SIGNATURE",
        "M65_REFUSED_DELEGATED_WRITER",
        "M65_REFUSED_OWNER_FREE_WRITER_PRESENT",
        "M65_REFUSED_UNRECOGNISED_BASIS",
    ):
        assert code in text, code
    executable = _m65_executable()
    assert "v_has_identity" in executable
    assert "v_has_owner" in executable
    # The guard runs before the table CHECK and the function replacement.
    assert executable.index("m65_refused_owner_free_writer_present") \
        < executable.index("alter table public.welded_review_evidence")
    assert executable.index("m65_refused_owner_free_writer_present") \
        < executable.index(
            "create or replace function "
            "public.record_connection_review_snapshot_with_welded_evidence")


def test_m65_still_widens_only_the_topology_vocabulary():
    text = _m65_sql()
    assert "PREPARED FOR REVIEW ONLY" in text
    assert "check (topology in ('T_JOINT_90', 'SHS_PFC_TEE'))" in text
    assert "(v_evidence->>'topology') not in ('T_JOINT_90', 'SHS_PFC_TEE')" in text
    assert "security definer" not in text.lower()
    assert "disable trigger" not in text.lower()
    assert "drop table" not in text.lower()


# ======================================================================================
# 6. No unrelated object changes.
# ======================================================================================
def test_m113_touches_no_unrelated_table_policy_trigger_or_function():
    executable = _executable()
    for forbidden in (
        "create table",
        "drop table",
        "drop function",
        "create policy",
        "drop policy",
        "alter policy",
        "alter table public.projects",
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
    # The only ALTER TABLE is the evidence table's topology CHECK.
    assert executable.count("alter table public.welded_review_evidence") == 2


# ======================================================================================
# 7. Registry pins.
# ======================================================================================
def test_m113_is_registered_in_every_required_list():
    for name in (
        "tests/test_real_world_j13_project_status_truth.py",
        "tests/test_real_world_j16_pdf_continuation.py",
        "tests/test_real_world_j17_parse_failure_retry.py",
        "tests/test_real_world_j18_page_exception_surface.py",
        "tests/test_real_world_j19_production_review_binding.py",
        "tests/test_real_world_j20_connection_review_persistence_gap.py",
        "tests/test_real_world_j21_connection_review_data_model_design.py",
        "tests/test_real_world_j29_annotation_evidence_surface.py",
        "tests/test_real_world_j66_field_evidence_citations.py",
        "tests/test_real_world_j80_cited_candidate_resolution.py",
    ):
        source = (REPO / name).read_text(encoding="utf-8")
        assert M1_1_3.name in source, name


# ======================================================================================
# 8. Application-level: non-owner writes both topologies, actual reviewer retained.
# ======================================================================================
def test_non_owner_persists_t_joint_evidence_as_themselves(tmp_path):
    _workflow, resolved, _state, record = _resolved(tmp_path)
    evidence = build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=resolved.revision,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=NON_OWNER,
        dispatch=record.welded_dispatch,
    )
    snapshot = _snapshot(resolved)
    client = _FakeClient()

    persist_review_snapshot_with_welded_evidence(
        snapshot, evidence, review_instance_id=INSTANCE_ID, client=client,
    )

    _name, params = client.writes[0]
    payload = json.loads(params["p_welded_evidence"])
    assert payload["project_id"] == PROJECT
    assert payload["reviewer_id"] == NON_OWNER
    assert payload["reviewer_id"] != OWNER
    assert payload["topology"] == "T_JOINT_90"
    # The project's recorded creator is not read or written by this path.
    assert client.tables == {}


def test_non_owner_persists_shs_pfc_evidence_as_themselves(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    assert evidence.topology == "SHS_PFC_TEE"
    assert evidence.reviewer_id == S_REVIEWER
    client = _FakeClient()

    persist_review_snapshot_with_welded_evidence(
        _shs_snapshot(), evidence, review_instance_id=S_INSTANCE, client=client,
    )

    _name, params = client.writes[0]
    payload = json.loads(params["p_welded_evidence"])
    assert payload["project_id"] == S_PROJECT
    assert payload["reviewer_id"] == S_REVIEWER
    assert payload["topology"] == "SHS_PFC_TEE"
    assert client.tables == {}


def test_both_topologies_are_supported_and_unknown_is_refused(tmp_path):
    _workflow, _resolved_state, _state, record = _resolved(tmp_path)
    t_evidence = build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=1,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=OWNER,
        dispatch=record.welded_dispatch,
    )
    shs_evidence, _dispatch = _shs_evidence(tmp_path)
    assert set(SUPPORTED_EVIDENCE_TOPOLOGIES) == {"T_JOINT_90", "SHS_PFC_TEE"}
    assert t_evidence.topology == "T_JOINT_90"
    assert shs_evidence.topology == "SHS_PFC_TEE"

    shs = _shs_dispatch(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _build(dataclasses.replace(shs, topology="SOME_OTHER_TEE"))
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY


def test_recorded_reviewer_is_returned_verbatim_for_both_topologies(tmp_path):
    _workflow, _resolved_state, _state, record = _resolved(tmp_path)
    t_evidence = build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=1,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=NON_OWNER,
        dispatch=record.welded_dispatch,
    )
    t_reconstructed = reconstruct_welded_review_evidence(
        t_evidence,
        persisted_answer=_mapping(),
        expected_project_id=PROJECT,
        expected_review_revision=1,
        expected_review_package_id=PACKAGE_ID,
        expected_review_instance_id=INSTANCE_ID,
        expected_reviewer_id=None,
    )
    assert t_reconstructed.evidence.reviewer_id == NON_OWNER
    assert t_reconstructed.evidence.reviewer_id != OWNER

    shs_evidence, _dispatch = _shs_evidence(tmp_path)
    shs_reconstructed = _reconstruct_shs(shs_evidence, expected_reviewer_id=None)
    assert shs_reconstructed.evidence.reviewer_id == S_REVIEWER


# ======================================================================================
# 9. Existing integrity refusals remain.
# ======================================================================================
def test_t_joint_integrity_refusals_remain(tmp_path):
    _workflow, _resolved_state, _state, record = _resolved(tmp_path)
    evidence = build_welded_review_evidence(
        project_id=PROJECT,
        review_revision=1,
        review_package_id=PACKAGE_ID,
        review_instance_id=INSTANCE_ID,
        reviewer_id=NON_OWNER,
        dispatch=record.welded_dispatch,
    )
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            tampered, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(weld_size_mm=8),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=2,
            expected_review_package_id=PACKAGE_ID,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        reconstruct_welded_review_evidence(
            evidence, persisted_answer=_mapping(),
            expected_project_id=PROJECT, expected_review_revision=1,
            expected_review_package_id="RP-OTHER",
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_CONNECTION_MISMATCH


def test_shs_pfc_integrity_refusals_remain(tmp_path):
    evidence, _dispatch = _shs_evidence(tmp_path)
    tampered = dataclasses.replace(
        evidence, artifact_bytes=evidence.artifact_bytes[:-1] + b"X")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(tampered)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(evidence, expected_review_revision=2)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_REVISION_MISMATCH

    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(evidence, member_rows=None)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_MEMBER_CONTEXT

    broken = dataclasses.replace(evidence, verifier_version="other-verifier")
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        _reconstruct_shs(broken)
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_DRAWING_VERIFICATION_FAILED


def test_non_uuid_reviewer_is_refused_at_build_time(tmp_path):
    _workflow, resolved, _state, record = _resolved(tmp_path)
    with pytest.raises(WeldedReviewEvidenceRefused) as refused:
        build_welded_review_evidence(
            project_id=PROJECT,
            review_revision=resolved.revision,
            review_package_id=PACKAGE_ID,
            review_instance_id=INSTANCE_ID,
            reviewer_id="not-a-uuid",
            dispatch=record.welded_dispatch,
        )
    assert refused.value.code == WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY
