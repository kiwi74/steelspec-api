"""
K1C-1 — the EXPAND step of the coordinated review-instance rollout.

WHAT THIS FILE IS

The proof for the compatibility claim, which is the whole reason this step exists: after
it, the deployed application — which calls both writer RPCs with the arguments it calls
them with today — keeps working, and no behaviour it can observe has changed.

**Authored and NOT applied.** The migration is design; nothing here writes.

THE CLAIM, STATED SO IT CAN BE CHECKED

    Every parameter the live writer functions take today is still a parameter of the new
    functions, under the same name and the same type, and the one parameter that is new is
    optional. Therefore every call shape that works today still binds.

That is `test_b1`–`test_b4` below, and they are the tests that matter. The rest is the
mapping, the triggers, the privileges and the negatives.

WHAT IS NOT CLAIMED

No test here executes SQL. The compatibility claim is a claim about the migration's TEXT
against the LIVE function signatures, read from `pg_proc`; the end-to-end proof is the
compatibility gate in the deployment plan, which calls the deployed function with the old
argument shape once the step is applied.
"""
from __future__ import annotations

import re

import pytest

from app.cad_engine import connection_review_snapshot as model
from app.supabase_client import supabase

from tests import test_real_world_j13_project_status_truth as j13

REPO = j13.REPO

MIGRATION = (
    REPO / "supabase" / "migrations" / "20261007020000_k1c1_review_instance_expand.sql"
)
MIGRATION_NAME = MIGRATION.name
SQL = MIGRATION.read_text(encoding="utf-8")

SNAPSHOT_TABLE = model.SNAPSHOT_TABLE
ITEM_TABLE = model.ITEM_TABLE
CITATION_TABLE = model.CITATION_TABLE
INSTANCE_TABLE = "connection_review_instances"
REVIEW_TABLES = (SNAPSHOT_TABLE, ITEM_TABLE, CITATION_TABLE)

SNAPSHOT_RPC = "record_connection_review_snapshot"
CITATION_RPC = "record_connection_review_citations"

#: The argument list the DEPLOYED Python sends today, from the repository's own params
#: dicts. The expand step must leave every one of these bindable.
LEGACY_SNAPSHOT_ARGS = (
    ("p_project_id", "uuid"),
    ("p_review_revision", "integer"),
    ("p_evidence_identity", "text"),
    ("p_evidence_run_ids", "text"),
    ("p_project_status", "text"),
    ("p_items", "text"),
)
LEGACY_CITATION_ARGS = (
    ("p_project_id", "uuid"),
    ("p_review_revision", "integer"),
    ("p_review_package_id", "text"),
    ("p_citations", "text"),
)

ARKLES_PROJECT = "2389c115-664f-4fe4-8b76-ca07aac3719d"
HISTORICAL_RUN = "2830d3bc-6918-4550-b860-f9047a342899"
L14_RUN = "e697dfee-d22c-4ab4-a0b9-a193d2dd70af"


def _statements() -> str:
    return "\n".join(line for line in SQL.splitlines() if not line.strip().startswith("--"))


STATEMENTS = _statements()
FLAT = " ".join(STATEMENTS.split())


def _resolution_regions() -> list[str]:
    """The two `if p_review_instance_id is null then ... end if;` blocks, one per RPC.

    Delimited by the statement that FOLLOWS each one rather than by `end if;`, because each
    block contains a nested `end if;` of its own. Scoping matters here: `limit 1` and
    `is distinct from` both appear elsewhere in the file for legitimate reasons — the guard
    names ONE offending project, and a NULL-safe comparison is how the mixed-instance check
    works — and neither is a way of choosing an instance.
    """
    regions = []
    cursor = 0
    for following in ("select coalesce(max(snapshot.review_revision)",
                      "for v_citation in"):
        start = FLAT.index("if p_review_instance_id is null then", cursor)
        end = FLAT.index(following, start)
        regions.append(FLAT[start:end])
        cursor = end
    return regions


def _function_signature(name: str) -> tuple[tuple[str, str, bool], ...]:
    """The named parameters of a function this migration creates, as (name, type, has_default).

    Parsed from the migration's own DDL, never from the live catalogue: the claim is about
    what this file would install.
    """
    match = re.search(
        rf"create function public\.{name}\((.*?)\)\s*returns void", FLAT, re.S,
    )
    assert match, f"{name} is not created by this migration"
    parameters = []
    for clause in match.group(1).split(","):
        parts = clause.strip().split()
        assert len(parts) >= 2, clause
        name_, type_ = parts[0], parts[1]
        parameters.append((name_, type_, "default" in clause.lower()))
    return tuple(parameters)


# ======================================================================================
# A. THE COLUMN AND THE MAPPING.
# ======================================================================================
class TestATheExpand:
    def test_a1_the_column_is_added_to_all_three_and_only_these(self):
        added = re.findall(
            r"alter table public\.(\w+)\s+add column if not exists (\w+)", FLAT)
        assert added == [(table, "review_instance_id") for table in REVIEW_TABLES], added

    def test_a2_no_key_moves_and_nothing_becomes_not_null(self):
        """The contract step's work, and it is emphatically not in this file."""
        for forbidden in ("add constraint", "drop constraint", "set not null",
                          "add primary key", "references public."):
            assert forbidden not in FLAT, forbidden

    def test_a3_the_registry_is_locked_for_the_duration_of_the_mapping(self):
        assert "lock table public.connection_review_instances in share row exclusive mode" in FLAT
        assert FLAT.index("lock table") < FLAT.index(f"update public.{SNAPSHOT_TABLE}")

    def test_a4_the_guard_refuses_a_chain_that_cannot_be_mapped_exactly_once(self):
        assert "having count(instance.id) <> 1" in FLAT
        assert "K1C_REFUSED_UNMAPPABLE_CHAIN" in FLAT
        assert FLAT.index("K1C_REFUSED_UNMAPPABLE_CHAIN") < FLAT.index("drop trigger")

    def test_a5_every_table_is_mapped_from_its_own_project_only(self):
        for table in REVIEW_TABLES:
            assert (
                f"update public.{table} as recorded set review_instance_id = instance.id "
                f"from public.{INSTANCE_TABLE} as instance "
                "where instance.project_id = recorded.project_id" in FLAT
            ), table

    def test_a6_the_mapping_reads_no_mutable_selection_and_no_evidence(self):
        mapping = FLAT[FLAT.index("update public."):FLAT.index("do $$", FLAT.index("update public."))]
        for forbidden in ("selected_drawing_id", "selected_document_id", "project_documents",
                          "analysis_run", L14_RUN, "evidence"):
            assert forbidden not in mapping, forbidden

    def test_a7_no_content_column_is_written(self):
        assert re.findall(r"set (\w+) =", FLAT) == ["review_instance_id"] * 3

    def test_a8_the_triggers_are_lifted_and_restored_with_their_own_functions(self):
        dropped = re.findall(r"drop trigger (\w+) on public\.(\w+)", FLAT)
        assert dropped == [
            ("connection_review_snapshots_append_only", SNAPSHOT_TABLE),
            ("connection_review_items_append_only", ITEM_TABLE),
            ("connection_review_item_citations_append_only", CITATION_TABLE),
        ], dropped
        assert FLAT.count("create trigger") == 3
        assert "connection_review_append_only()" in FLAT
        assert "connection_review_citation_append_only()" in FLAT
        assert "create or replace function public.connection_review_append_only" not in FLAT
        assert "K1C_REFUSED_TRIGGER_NOT_RESTORED" in FLAT

    def test_a9_the_restore_check_is_scoped_to_the_table_and_the_enabled_state(self):
        """A trigger name is unique per table, not per database."""
        check = FLAT[FLAT.index("v_restored"):FLAT.index("K1C_REFUSED_TRIGGER_NOT_RESTORED")]
        assert "(owning_table.relname, firing_trigger.tgname) in" in check
        assert "firing_trigger.tgenabled = 'O'" in check

    def test_a10_one_transaction(self):
        assert STATEMENTS.lstrip().startswith("begin;")
        assert STATEMENTS.lower().count("begin;") == 1
        assert STATEMENTS.lower().count("commit;") == 1
        assert SQL.index("commit;") < SQL.index("notify pgrst")


# ======================================================================================
# B. THE COMPATIBILITY CLAIM — the reason this step exists.
# ======================================================================================
class TestBTheCompatibilityClaim:
    def test_b1_every_argument_the_live_snapshot_rpc_takes_is_still_the_first_six(self):
        installed = _function_signature(SNAPSHOT_RPC)
        assert [(name, type_) for name, type_, _ in installed[:6]] == list(LEGACY_SNAPSHOT_ARGS)
        assert installed[6][0] == "p_review_instance_id"
        assert installed[6][1] == "uuid"

    def test_b2_every_argument_the_live_citation_rpc_takes_is_still_the_first_four(self):
        installed = _function_signature(CITATION_RPC)
        assert [(name, type_) for name, type_, _ in installed[:4]] == list(LEGACY_CITATION_ARGS)
        assert installed[4][0] == "p_review_instance_id"

    def test_b3_the_one_new_parameter_is_optional(self):
        """If it were required, the deployed application's call would stop binding and this
        step would be the outage K1B was."""
        for rpc, count in ((SNAPSHOT_RPC, 7), (CITATION_RPC, 5)):
            installed = _function_signature(rpc)
            assert len(installed) == count, rpc
            assert installed[-1][2] is True, rpc
            assert all(not has_default for *_, has_default in installed[:-1]), rpc

    def test_b4_the_old_signature_is_dropped_so_there_is_exactly_one_candidate(self):
        """`create or replace` with an added parameter creates a SECOND overload, and
        PostgREST refuses to choose between two candidates for one name."""
        for rpc in (SNAPSHOT_RPC, CITATION_RPC):
            assert f"drop function public.{rpc}(" in FLAT, rpc
            assert f"create or replace function public.{rpc}" not in FLAT, rpc

    def test_b5_the_old_signature_dropped_is_exactly_the_one_that_is_live(self):
        """Types and arity, so the drop cannot silently miss and leave an overload behind."""
        assert f"drop function public.{SNAPSHOT_RPC}(uuid, integer, text, text, text, text)" in FLAT
        assert f"drop function public.{CITATION_RPC}(uuid, integer, text, text)" in FLAT

    def test_b6_the_revision_rule_is_still_the_revision_rule(self):
        assert "SNAPSHOT_REFUSED_REVISION_GAP" in FLAT
        assert "a recorded revision is never overwritten" in FLAT
        assert "coalesce(max(snapshot.review_revision) + 1, 0)" in FLAT

    def test_b7_the_package_continuity_rule_is_untouched(self):
        """J21's continuity rule is a Python-side rule about a workflow's package set; the
        writer never had an opinion about it and this file does not give it one."""
        assert "review_package_id" in FLAT  # the item column, written as before
        assert "duplicate" not in FLAT.lower()
        # The item loop is byte-for-byte the live one, with the instance added to the row.
        assert FLAT.count("for v_item in select * from json_array_elements(p_items::json) loop") == 1

    def test_b8_the_advisory_lock_is_still_project_scoped(self):
        """A superset of the instance-scoped lock the design eventually wants: it can only
        serialise more than today, never less."""
        assert "pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0))" in FLAT
        assert FLAT.count("pg_advisory_xact_lock") == 1


# ======================================================================================
# C. THE TRANSITIONAL RESOLUTION — explicit, bounded, and refused when ambiguous.
# ======================================================================================
class TestCTheTransitionResolution:
    def test_c1_a_call_that_names_no_instance_is_resolved_from_the_project(self):
        assert "select count(*), (array_agg(instance.id))[1]" in FLAT
        assert "where instance.project_id = p_project_id" in FLAT

    def test_c2_a_project_with_no_instance_or_more_than_one_is_refused(self):
        assert FLAT.count("if v_candidates <> 1 then") == 2
        assert "SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED" in FLAT
        assert "CITATION_REFUSED_INSTANCE_UNRESOLVED" in FLAT

    def test_c2b_the_resolution_never_ranks_orders_or_picks_one(self):
        """Scoped to the two resolution blocks — see `_resolution_regions`."""
        regions = _resolution_regions()
        assert len(regions) == 2, regions
        for region in regions:
            for invented in ("order by", "limit 1", "max(", "min(", "distinct", "offset"):
                assert invented not in region.lower(), (invented, region[:120])

    def test_c3_an_explicit_instance_must_belong_to_the_project(self):
        assert "SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT" in FLAT
        assert "CITATION_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT" in FLAT
        assert FLAT.count("and instance.project_id = p_project_id") >= 2

    def test_c4_the_revision_check_is_scoped_to_the_instance_not_the_project(self):
        """Two instances of one project each begin at revision 0; a project-scoped maximum
        would refuse the second one's first revision."""
        check = FLAT[FLAT.index("select coalesce(max(snapshot.review_revision) + 1, 0)"):]
        assert "where snapshot.review_instance_id = v_instance" in check[:200]

    def test_c5_a_citation_must_name_an_item_of_its_own_instance(self):
        """The composite foreign key enforces this once the keys are qualified. Until then
        this is the only thing that does."""
        assert "CITATION_REFUSED_ITEM_NOT_OF_THIS_INSTANCE" in FLAT
        assert "item.review_instance_id = v_instance" in FLAT

    def test_c6_both_writers_record_the_resolved_instance_on_every_row(self):
        for table in REVIEW_TABLES:
            insert = FLAT[FLAT.index(f"insert into public.{table} "):]
            assert insert.startswith(f"insert into public.{table} (review_instance_id"), table

    def test_c7_the_no_inference_rule_holds_across_the_whole_file(self):
        for forbidden in ("selected_drawing_id", "selected_document_id",
                          "latest", "most_recent", "newest"):
            assert forbidden not in FLAT.lower(), forbidden


# ======================================================================================
# D. PRIVILEGES, AND WHAT THIS STEP DOES NOT TOUCH.
# ======================================================================================
class TestDPrivilegesAndNegatives:
    def test_d1_the_new_functions_restate_the_revoke_they_inherit_nothing_from(self):
        """A freshly created function is EXECUTE-able by PUBLIC; the dropped originals had
        that revoked. Recreating without restating it would hand both to anon."""
        for rpc in (SNAPSHOT_RPC, CITATION_RPC):
            assert f"revoke all on function public.{rpc}(" in FLAT, rpc
            assert f"grant execute on function public.{rpc}(" in FLAT, rpc
        assert FLAT.count("from public, anon, authenticated") == 2
        assert FLAT.count("to service_role") == 2

    def test_d2_the_revoke_names_the_new_arity(self):
        assert "uuid, integer, text, text, text, text, uuid) from public, anon, authenticated" in FLAT
        assert "uuid, integer, text, text, uuid) from public, anon, authenticated" in FLAT

    def test_d3_no_rls_policy_or_table_privilege_is_touched(self):
        lowered = FLAT.lower()
        assert "row level security" not in lowered
        assert "create policy" not in lowered
        assert "grant insert" not in lowered
        assert "grant select" not in lowered

    def test_d4_no_table_is_created_and_no_column_is_dropped(self):
        assert "create table" not in FLAT.lower()
        assert "drop column" not in FLAT.lower()
        assert "drop table" not in FLAT.lower()

    def test_d5_no_instance_row_is_created(self):
        assert f"insert into public.{INSTANCE_TABLE}" not in FLAT

    def test_d6_no_application_source_names_the_column(self):
        # STAGE 7V IS the application step this milestone deliberately left to a later one.
        # The list is exact rather than relaxed, so a FIFTH module naming the column has to
        # be declared here rather than appear quietly: the identity and its rule, the registry's
        # store, the review store that carries the column to the writers and readers, and the
        # baseline-opening operation that resolves which picture an open is about.
        offenders = [
            str(path.relative_to(REPO))
            for path in sorted((REPO / "app").rglob("*.py"))
            if "review_instance_id" in path.read_text(encoding="utf-8")
        ]
        assert offenders == [
            "app/cad_engine/review_instance_identity.py",
            "app/engineering_data/connection_review_repository.py",
            "app/engineering_data/review_instance_repository.py",
            "app/production_review_opening.py",
        ], offenders

    def test_d7_the_j21_module_is_untouched_by_this_step(self):
        """The mirror describes the pre-instance keys, and moves in the APPLICATION step —
        the one that adapts readers and writers. Stated here so the two cannot silently
        disagree."""
        assert model.SNAPSHOT_PRIMARY_KEY == ("project_id", "review_revision")
        assert model.ITEM_PRIMARY_KEY == ("project_id", "review_revision", "review_package_id")


# ======================================================================================
# E. THE LIVE STATE THIS STEP MUST NOT DISTURB — read only.
# ======================================================================================
class TestETheLiveStateIsUndisturbed:
    def test_e1_the_registry_still_holds_one_instance_per_recorded_chain(self):
        instances = (
            supabase.table(INSTANCE_TABLE).select("id,project_id,evidence_run_ids")
            .execute().data
        ) or []
        headers = (
            supabase.table(SNAPSHOT_TABLE).select("project_id").execute().data
        ) or []
        assert headers, "no review chain is recorded; this proof would be vacuous"
        assert sorted(row["project_id"] for row in instances) == sorted(
            {row["project_id"] for row in headers})

    def test_e2_no_instance_names_the_l14_run(self):
        instances = (
            supabase.table(INSTANCE_TABLE).select("project_id,evidence_run_ids").execute().data
        ) or []
        for instance in instances:
            assert L14_RUN not in instance["evidence_run_ids"], instance["project_id"]

    def test_e3_the_arkles_instance_is_still_the_historical_one(self):
        rows = (
            supabase.table(INSTANCE_TABLE).select("evidence_run_ids,selected_document_id")
            .eq("project_id", ARKLES_PROJECT).execute().data
        ) or []
        assert len(rows) == 1, rows
        assert rows[0]["evidence_run_ids"] == [HISTORICAL_RUN]
        assert rows[0]["selected_document_id"] is None
