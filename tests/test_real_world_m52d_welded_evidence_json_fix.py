"""M52D — STATIC CHECK FOR THE WELDED-EVIDENCE JSON-OPERATOR CORRECTION.

This is a STATIC migration check, not proof of live PostgreSQL execution. It proves that the
new corrective migration is later than the applied M51A migration, replaces only the welded
writer, uses a valid json/jsonb key-presence expression, and preserves the writer's
signature and essential validation/delegation logic. The live runtime is verified separately.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MIGRATIONS = REPO / "supabase" / "migrations"
M51A = MIGRATIONS / "20261020000000_m51a_welded_review_evidence.sql"
M52D = MIGRATIONS / "20261020010000_m52d_fix_welded_evidence_json_key.sql"

#: The exact file applied in M52B. If this changes, the historical migration was edited.
M51A_APPLIED_SHA256 = "5f212f81703846ede6184d81949bc9df9b3cc1434133296c09d43280f40fa517"


def test_the_corrective_migration_is_newer_and_does_not_edit_m51a():
    assert M51A.exists() and M52D.exists()
    assert M52D.name > M51A.name, "the corrective migration must sort after M51A"
    assert hashlib.sha256(M51A.read_bytes()).hexdigest() == M51A_APPLIED_SHA256, (
        "the already-applied M51A migration was modified"
    )


def test_the_invalid_json_operator_is_gone_and_the_jsonb_check_is_used():
    source = M52D.read_text()
    assert "v_evidence::jsonb ? v_key" in source
    # The invalid expression is not a substring of the corrected one (::jsonb is between).
    assert "v_evidence ? v_key" not in source
    # Comments explain the old SECURITY DEFINER discussion; the executable SQL must not
    # declare one.
    code_lines = [
        line for line in source.splitlines() if not line.lstrip().startswith("--")
    ]
    assert all("security definer" not in line.lower() for line in code_lines)


def test_the_writer_signature_and_essential_logic_are_preserved():
    source = M52D.read_text()
    assert source.lower().count("create or replace function") == 1
    # The live pg_get_functiondef text does not include a terminator; the migration must.
    assert "$function$;" in source
    for fragment in (
        "record_connection_review_snapshot_with_welded_evidence(p_project_id uuid",
        "p_review_instance_id uuid DEFAULT NULL::uuid",
        "WELDED_EVIDENCE_REFUSED_MISSING_FIELD",
        "WELDED_EVIDENCE_REFUSED_WRITER_SIGNATURE",
        "WELDED_EVIDENCE_REFUSED_REVIEWER_NOT_PROJECT_OWNER",
        "WELDED_EVIDENCE_REFUSED_HASH",
        "WELDED_EVIDENCE_REFUSED_SIZE",
        "WELDED_EVIDENCE_REFUSED_PAGE_COUNT",
        "WELDED_EVIDENCE_REFUSED_TOPOLOGY",
        "WELDED_EVIDENCE_REFUSED_CHECKS",
        "perform public.record_connection_review_snapshot(",
        "insert into public.welded_review_evidence",
        "artifact_bytes_hex",
        "octet_length(v_bytes)",
    ):
        assert fragment in source, fragment


def test_the_correction_only_replaces_the_writer_and_its_privileges():
    source = M52D.read_text()
    for forbidden in (
        "drop function",
        "alter table",
        "insert into public.projects",
        "delete from",
        "truncate ",
        "fab_drawings",
        "update public.",
    ):
        assert forbidden not in source.lower(), forbidden
    assert source.lower().count("begin;") == 1
    assert source.lower().count("commit;") == 1
    assert "revoke all on function public.record_connection_review_snapshot_with_welded_evidence" in source
    assert "grant execute on function public.record_connection_review_snapshot_with_welded_evidence" in source
