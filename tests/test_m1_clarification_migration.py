"""M1.0 migration review tests — static SQL inspection only.

The migration is authored and NOT applied. These tests read the file and check the security
and lifecycle requirements that must be reviewed before any operator applies it. They do not
connect to a database.
"""
from __future__ import annotations

import re
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "supabase"
    / "migrations"
    / "20261105000000_m1_clarification_foundation.sql"
)


def sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def lowered() -> str:
    return sql().lower()


def test_migration_is_authored_and_not_applied():
    text = sql()
    assert "AUTHORED, NOT APPLIED" in text
    assert "begin;" in lowered()
    assert "commit;" in lowered()
    assert "drop table" not in lowered()
    assert "\\copy" not in text


def test_six_tables_exist():
    text = lowered()
    for table in (
        "clarifications",
        "clarification_decisions",
        "clarification_evidence",
        "clarification_events",
        "clarification_reviews",
        "clarification_share_links",
    ):
        assert f"create table if not exists public.{table}" in text, table


def test_append_only_and_immutable_records():
    text = lowered()
    for trigger in (
        "clarification_decisions_append_only",
        "clarification_events_append_only",
        "clarification_reviews_append_only",
        "clarification_evidence_immutable",
    ):
        assert trigger in text, trigger
    assert "clarification_append_only" in text
    for table in (
        "clarification_decisions",
        "clarification_events",
        "clarification_reviews",
        "clarification_evidence",
    ):
        assert f"revoke update, delete, truncate on table public.{table} from service_role" in text
        assert f"grant select, insert on table public.{table} to service_role" in text


def test_controlled_updates_and_versioning():
    text = lowered()
    assert "clarifications_insert_draft" in text
    assert "clarifications_controlled_update" in text
    assert "clarification_share_links_controlled_update" in text
    assert "version must increase by exactly one" in text
    assert "immutable after draft" in text or "immutable after" in text
    assert "revocation is one-way" in text
    assert "one submission" in text
    assert "fabricator_reviewed" in text
    assert "superseded" in text


def test_rls_and_privileges_are_server_only():
    text = lowered()
    assert text.count("enable row level security") == 6
    assert "from public, anon, authenticated" in text
    assert "to service_role" in text
    assert not re.search(r"grant\s+[^;]*\s+to\s+(anon|authenticated)", sql(), re.I)
    assert "revoke delete, truncate on table public.clarifications from service_role" in text
    assert "revoke delete, truncate on table public.clarification_share_links from service_role" in text


def test_authority_identity_and_no_release_state():
    text = lowered()
    assert "external_respondent_unverified" in text
    assert "unverified_share_link_holder" in text
    assert "not_an_approval" in text
    assert "fabrication_authority" in text and "'none'" in text
    assert "fabrication_impact = 'not_released'" in text
    assert "clarification_decisions_identity_authority_check" in text
    assert "clarification_decisions_one_answer_per_clarification" in text
    assert "clarification_evidence_drawing_required" in text
    assert "review_decision_not_external" in text
    assert "formal_engineer_approval" not in text
    assert "approved_for_release" not in text
    assert "fabrication_ready" not in text


def test_atomic_rpcs_and_validation_triggers_exist():
    text = lowered()
    for name in (
        "send_clarification",
        "record_clarification_response",
        "record_clarification_review",
        "close_clarification",
        "revoke_clarification_link",
    ):
        assert f"create or replace function public.{name}" in text, name
        assert f"grant execute on function public.{name}" in text, name
    for trigger in (
        "clarification_decisions_validate",
        "clarification_reviews_validate",
        "clarification_share_links_validate",
        "clarification_evidence_validate",
        "clarifications_current_pointers_validate",
    ):
        assert f"function public.{trigger}" in text, trigger
        assert f"create trigger {trigger}" in text, trigger
    assert "for update" in text
    assert "jsonb_populate_record" in text
    assert "security definer" in text
    assert "clarification_response_status_mismatch" in text
    assert "clarification_response_event_mismatch" in text


def test_token_lifecycle_constraints():
    text = lowered()
    assert "token_hash" in text
    assert "char(64)" in text
    assert "unique" in text
    assert "[0-9a-f]{64}" in text
    assert "expires_at > created_at" in text
    assert "revoked_at" in text
    assert "used_at" in text
    assert "response_decision_id" in text
    assert "clarification_share_links_one_active_per_role" in text
    assert "where revoked_at is null" in text
    assert "recipient_name" in text and "recipient_email" in text


def test_evidence_source_identity_constraints():
    text = lowered()
    assert "references public.project_documents(id)" in text
    assert "references public.drawings(id)" in text
    assert "source_sha256" in text and "crop_sha256" in text
    assert "page_number >= 1" in text
    assert "jsonb_array_length(region) = 4" in text
    assert "drawing_number" in text and "revision" in text
    assert "provenance" in text


def test_review_and_decision_constraints():
    text = lowered()
    assert "sufficient_for_fabricator_purposes" in text
    assert "insufficient" in text
    assert "need_further_information" in text
    assert "chosen_option_label" in text
    assert "respondent_supplied_name" in text
    assert "link_role" in text
    assert "review_status" in text
    assert "notes" in text


def test_postgrest_reload_notice():
    assert "notify pgrst, 'reload schema'" in lowered()
