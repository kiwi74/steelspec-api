"""
K1A — the connection-review INSTANCE registry, and the historical backfill.

WHAT THIS FILE IS

The proof for ONE new table and ONE backfill. It is deliberately not the proof of the
review-instance architecture: at K1A no existing review table gains a column, no key moves,
no trigger is dropped, no RPC is replaced, and nothing downstream of the review chain knows
the registry exists. Several tests below assert exactly those negatives, because "this
milestone did only this" is the milestone's whole safety argument and a negative that is
never checked is not an argument.

It is a REAL-WORLD file in this repository's sense. Two things in it are genuine rather
than described:

  * the migration at `supabase/migrations/20261007000000_k1a_review_instances.sql`, read
    from disk and parsed — not a copy of it;
  * the LIVE database, read through the service-role client in `TestF` below. Those tests
    assert the registry's RELATIONSHIP to the recorded review chain (one instance per
    recorded chain, carrying that chain's own evidence, naming no lineage) rather than a
    row count, because a count of four is a fact about today's data and a relationship is a
    fact about the design. The applied-state checks are read-only: nothing here writes.

WHAT THE MIGRATION IS, IN ONE LINE

`public.connection_review_instances` — one row per recorded review chain, derived from
`connection_review_snapshots`, with the lineage columns left NULL on purpose.

WHY THE LINEAGE COLUMNS ARE NULL, AND WHY THAT IS THE POINT

A chain is keyed `(project_id, review_revision)`, so two different evidence pictures of one
project both want `review_revision = 0`. L42 established against live data that the live
project is in exactly that position: its recorded revision 0 describes one lineage, and its
currently SELECTED lineage — the mutable `project_documents.selected_drawing_id` — is
another. A backfill that copied that column would stamp today's picture onto the historical
chain. `TestC` below is the test for that refusal, and it is the one test in this file that
would fail if someone "helpfully" filled the columns in.
"""
from __future__ import annotations

import re

import pytest

from app.engineering_data import connection_review_repository as review_store
from app.supabase_client import supabase

from tests import test_real_world_j13_project_status_truth as j13
from tests import test_real_world_j80_cited_candidate_resolution as j80

REPO = j13.REPO

MIGRATION = REPO / "supabase" / "migrations" / "20261007000000_k1a_review_instances.sql"
MIGRATION_NAME = MIGRATION.name
SQL = MIGRATION.read_text(encoding="utf-8")

INSTANCE_TABLE = "connection_review_instances"

#: The three tables of the review chain K1A must not touch. Spelled as the modules that own
#: them spell them, so a rename in the schema mirror fails here rather than passing over a
#: name that no longer exists.
SNAPSHOT_TABLE = review_store.SNAPSHOT_TABLE
ITEM_TABLE = review_store.ITEM_TABLE
CITATION_TABLE = "connection_review_item_citations"

#: The exact columns the design names, and nothing else may be created.
EXPECTED_COLUMNS = (
    "id",
    "project_id",
    "selected_document_id",
    "selected_drawing_id",
    "selected_drawing_set_id",
    "evidence_run_ids",
    "created_at",
)

#: The three the design declares NULLABLE — a lineage nobody has named.
NULLABLE_COLUMNS = (
    "selected_document_id",
    "selected_drawing_id",
    "selected_drawing_set_id",
)


# ======================================================================================
# Reading the migration. Comments are stripped for every statement-level assertion, so a
# table named in this file's prose is never mistaken for a table it uses.
# ======================================================================================
def _statements() -> str:
    """The file's SQL with every comment line removed."""
    return "\n".join(
        line for line in SQL.splitlines() if not line.strip().startswith("--")
    )


def _create_table_body(table: str) -> str:
    match = re.search(
        rf"create table if not exists public\.{re.escape(table)}\s*\((.*?)\n\);",
        _statements(), re.S,
    )
    assert match, f"public.{table} is not created by this migration"
    return match.group(1)


def _column_definitions(table: str) -> dict[str, str]:
    """Every column the create-table statement declares, as `name -> type and modifiers`.

    Anchored on the COLUMN shape — four-space indent, an identifier, a SQL type — rather
    than on what a constraint does not look like. A constraint's continuation lines (`on
    delete restrict,`) sit at eight spaces and carry no type, so they cannot be mistaken
    for columns, and the clause that names two real columns (`unique (id, project_id)`)
    declares none.
    """
    body = _create_table_body(table)
    definitions: dict[str, str] = {}
    for line in body.splitlines():
        match = re.match(
            r"^\s{4}([a-z_]+)\s+(uuid|jsonb?|timestamptz|text|integer|boolean)\b(.*)$",
            line,
        )
        if match:
            name, sql_type, rest = match.groups()
            definitions[name] = f"{sql_type}{rest}".strip()
    return definitions


# ======================================================================================
# A. THE TABLE.
# ======================================================================================
class TestATheRegistryTable:
    def test_a1_exactly_one_create_table_for_the_registry_and_no_other(self):
        created = re.findall(r"create table if not exists public\.([a-z_]+)", _statements())
        assert created == [INSTANCE_TABLE], created

    def test_a2_the_expected_columns_and_no_others(self):
        assert set(_column_definitions(INSTANCE_TABLE)) == set(EXPECTED_COLUMNS)

    def test_a3_id_is_a_uuid_primary_key_with_a_database_default(self):
        definition = _column_definitions(INSTANCE_TABLE)["id"]
        assert re.match(r"^uuid\b", definition), definition
        assert "not null" in definition, definition
        assert "default gen_random_uuid()" in definition, definition
        assert "primary key (id)" in _create_table_body(INSTANCE_TABLE)

    def test_a4_project_id_is_not_null(self):
        definition = _column_definitions(INSTANCE_TABLE)["project_id"]
        assert re.match(r"^uuid\b", definition), definition
        assert "not null" in definition, definition

    def test_a5_project_id_references_projects_and_restricts_deletion(self):
        body = _create_table_body(INSTANCE_TABLE)
        assert re.search(
            r"foreign key \(project_id\) references public\.projects \(id\)\s*\n?\s*on delete restrict",
            body,
        ), body

    def test_a6_the_three_lineage_columns_are_nullable_and_restrict_deletion(self):
        definitions = _column_definitions(INSTANCE_TABLE)
        body = _create_table_body(INSTANCE_TABLE)
        for column, target in (
            ("selected_document_id", "public.project_documents"),
            ("selected_drawing_id", "public.drawings"),
            ("selected_drawing_set_id", "public.drawing_sets"),
        ):
            definition = definitions[column]
            assert re.match(r"^uuid\b", definition), (column, definition)
            assert "not null" not in definition, (column, definition)
            assert "default" not in definition, (column, definition)
            assert re.search(
                rf"foreign key \({column}\) references {re.escape(target)} \(id\)\s*\n?\s*on delete restrict",
                body,
            ), (column, body)

    def test_a7_evidence_run_ids_is_json_and_is_not_an_array_of_uuids(self):
        """The column COPIED the snapshot header's own, in type and in content.

        `uuid[]` would be a different value in a different shape, and the J22 header records
        why the review tables keep text-preserving `json` rather than a normalising type.
        """
        definition = _column_definitions(INSTANCE_TABLE)["evidence_run_ids"]
        assert re.match(r"^json\b", definition), definition
        assert "not null" in definition, definition
        assert "jsonb" not in definition, definition
        assert "[]" not in definition, definition
        assert "uuid[]" not in _statements()
        assert not re.search(r"\[[0-9]*\]\s*(not null)?\s*,?\s*\n?\s*\)", SQL)

    def test_a8_created_at_exists_with_a_database_default(self):
        definition = _column_definitions(INSTANCE_TABLE)["created_at"]
        assert re.match(r"^timestamptz\b", definition), definition
        assert "not null" in definition, definition
        assert "default now()" in definition, definition

    def test_a9_the_composite_unique_key_exists_and_is_the_only_unique_constraint(self):
        body = _create_table_body(INSTANCE_TABLE)
        uniques = re.findall(r"unique \(([^)]*)\)", body)
        assert uniques == ["id, project_id"], uniques
        names = re.findall(r"constraint (\w+)", body)
        assert "connection_review_instances_id_project_key" in names, names


# ======================================================================================
# B. WHAT THE TABLE MUST NOT HAVE.
# ======================================================================================
class TestBWhatTheTableMustNotHave:
    def test_b1_no_lifecycle_or_status_column(self):
        columns = set(_column_definitions(INSTANCE_TABLE))
        for invented in ("status", "state", "lifecycle", "stage", "is_active",
                         "is_current", "is_latest", "superseded_by", "closed_at"):
            assert invented not in columns, invented

    def test_b2_evidence_run_ids_carries_no_uniqueness_of_any_kind(self):
        statements = _statements()
        assert "unique (evidence_run_ids)" not in statements
        assert "create unique index" not in statements.lower()
        assert not re.search(r"unique\s*\([^)]*evidence_run_ids", statements)

    def test_b3_no_foreign_key_from_evidence_run_ids_anywhere(self):
        statements = _statements()
        assert "analysis_runs" not in statements, (
            "the registry names the runs analysis table; provenance is not identity and "
            "the column is a list, so no key to it can be right"
        )

    def test_b4_no_index_is_created_at_all(self):
        """No query needs one yet. The PK and the composite unique key serve every lookup
        the design states, and an index no demonstrated query requires is a guess."""
        assert "create index" not in _statements().lower()

    def test_b5_no_column_names_a_lineage_that_was_never_selected(self):
        """No `latest`, no `head`, no default. A row states what was recorded, and for a
        historical chain nothing was."""
        body = _create_table_body(INSTANCE_TABLE)
        for invented in ("latest_instance", "head_instance", "is_head", "current_"):
            assert invented not in body, invented


# ======================================================================================
# C. THE BACKFILL — DERIVED, ONE PER CHAIN, AND SILENT ABOUT LINEAGE.
# ======================================================================================
class TestCTheHistoricalBackfill:
    def test_c1_the_backfill_reads_the_recorded_snapshots(self):
        statements = _statements()
        assert "insert into public.connection_review_instances" in statements
        insert = statements.split("insert into public.connection_review_instances", 1)[1]
        assert f"from public.{SNAPSHOT_TABLE}" in insert, insert

    def test_c2_the_insert_selects_one_row_per_recorded_chain(self):
        """Grouped by project, not by revision: a chain is a project's recorded revisions,
        and today every project records exactly one."""
        insert = _statements().split("insert into public.connection_review_instances", 1)[1]
        assert re.search(r"select\s+\w+\.project_id,\s*\w+\.evidence_run_ids", insert), insert

    def test_c3_the_selection_columns_are_absent_from_the_write_and_so_are_null(self):
        """THE TEST THAT MATTERS MOST. A backfill that named these columns — from
        `project_documents.selected_drawing_id`, which on the live project belongs to the
        OTHER evidence picture — would make the two instances indistinguishable."""
        insert = _statements().split("insert into public.connection_review_instances", 1)[1]
        statements = _statements()
        insert = statements.split("insert into public.connection_review_instances", 1)[1]
        column_list = insert.split("(", 1)[1].split(")", 1)[0]
        assert column_list.split(",") == ["project_id", " evidence_run_ids"], column_list

        # Neither the write nor the guard names a lineage column...
        guard = statements.split("do $$", 1)[1].split("$$;", 1)[0]
        for column in NULLABLE_COLUMNS:
            assert column not in column_list, column
            assert column not in insert, column
            assert column not in guard, column

        # ...and the only statement in the file that names the documents table is the
        # foreign key's own target. Nothing reads a mutable selection to fill these in.
        assert statements.count("public.project_documents") == 1, statements.count(
            "public.project_documents")
        assert (
            "foreign key (selected_document_id) references public.project_documents (id)"
            in statements
        )
        assert "project_documents" not in insert
        assert "project_documents" not in guard

    def test_c4_the_evidence_is_copied_verbatim_and_never_rebuilt(self):
        insert = _statements().split("insert into public.connection_review_instances", 1)[1]
        assert "json_build" not in insert and "jsonb_" not in insert
        assert "to_jsonb" not in insert and "array_agg" not in insert
        assert "distinct" not in insert.lower()

    def test_c5_a_chain_the_record_cannot_settle_is_refused_before_anything_is_written(self):
        """One instance per chain, derived — and REFUSED, not guessed, when a project
        records more than one revision, because then nothing states which revision's
        evidence a single instance carries."""
        statements = _statements()
        guard = statements.split("do $$", 1)[1].split("$$;", 1)[0]
        assert "having count(*) > 1" in guard, guard
        assert "raise exception" in guard, guard
        assert "K1A_REFUSED_AMBIGUOUS_CHAIN" in guard, guard
        # The guard is a statement that runs BEFORE the insert.
        assert statements.index("do $$") < statements.index(
            "insert into public.connection_review_instances")

    def test_c6_the_guard_never_aggregates_or_ranks_evidence(self):
        guard = _statements().split("do $$", 1)[1].split("$$;", 1)[0]
        for invented in ("array_agg", "json_agg", "union", "max(", "min(", "order by",
                         "distinct", "limit 1,", "row_number"):
            assert invented not in guard.lower(), invented

    def test_c7_no_production_identifier_is_hard_coded(self):
        """The backfill is derived from the record, so the file cannot be correct for one
        database and wrong for every other."""
        assert not re.search(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", SQL
        ), "the migration hard-codes a uuid"
        for leaked in ("2389c115", "2830d3bc", "e697dfee", "d273a342", "b407540b",
                       "7f2d9ae4", "e757c1b3", "6a44eb41", "d248ed5e", "41a0dc9d",
                       "9a06752a", "85d9ecc0"):
            assert leaked not in SQL.lower(), leaked

    def test_c8_the_expected_result_is_stated_as_an_expectation_not_an_input(self):
        """The header names four rows, and the statement cannot produce a number at all."""
        assert "four" in SQL
        insert = _statements().split("insert into public.connection_review_instances", 1)[1]
        assert "values" not in insert.lower(), insert


# ======================================================================================
# D. WHAT THE MIGRATION DOES NOT DO.
# ======================================================================================
class TestDNothingElseWasTouched:
    def test_d1_no_existing_review_table_is_altered(self):
        altered = re.findall(r"alter table\s+(?:public\.)?([a-z_]+)", _statements())
        assert altered == [INSTANCE_TABLE], altered
        for table in (SNAPSHOT_TABLE, ITEM_TABLE, CITATION_TABLE):
            assert f"alter table public.{table}" not in _statements()
            assert f"alter table {table}" not in _statements()

    def test_d2_no_review_trigger_is_dropped_or_created(self):
        statements = _statements().lower()
        assert "drop trigger" not in statements
        assert "create trigger" not in statements
        assert "append_only" not in statements
        assert "connection_review_append_only" not in SQL
        assert "connection_review_citation_append_only" not in SQL

    def test_d3_no_review_rpc_is_replaced(self):
        statements = _statements().lower()
        assert "create or replace function" not in statements
        assert "create function" not in statements
        assert "record_connection_review_snapshot" not in statements
        assert "record_connection_review_citations" not in statements
        assert "begin" in statements and "end;" in statements  # the DO block only

    def test_d4_no_review_primary_key_foreign_key_or_index_moves(self):
        statements = _statements().lower()
        assert "drop constraint" not in statements
        assert "add constraint" not in statements
        assert "drop index" not in statements
        assert "add primary key" not in statements
        assert "references public.connection_review_snapshots" not in statements
        assert "references public.connection_review_items" not in statements
        assert "references public.connection_review_item_citations" not in statements

    def test_d5_no_review_row_is_written(self):
        statements = _statements().lower()
        for table in (SNAPSHOT_TABLE, ITEM_TABLE, CITATION_TABLE):
            assert f"insert into public.{table}" not in statements
            assert f"update public.{table}" not in statements
            assert f"delete from public.{table}" not in statements

    def test_d6_the_other_two_review_tables_are_not_named_at_all(self):
        """Not in a statement and not in the prose: a table named in passing is
        indistinguishable, to every fence this repository keeps, from one that is used."""
        assert ITEM_TABLE not in SQL, "the migration names the review item table"
        assert CITATION_TABLE not in SQL, "the migration names the citation table"

    def test_d7_no_review_instance_identifier_was_added_anywhere(self):
        """K1A adds the registry and qualifies NOTHING. A `review_instance_id` appearing in
        the migration or in any module would mean the second half had started.

        STAGE 7V IS THE SECOND HALF, and it has started. This assertion is kept and made
        EXACT rather than relaxed: K1A's own migration still names no such column, and the
        modules that name one are the ones that implement the instance identity — the two a
        stage that qualifies the chain by instance must own, plus the three that carry it to
        the writers and the readers. Anything else appearing here is still refused."""
        assert "review_instance_id" not in SQL
        offenders = [
            str(path.relative_to(REPO))
            for path in sorted((REPO / "app").rglob("*.py"))
            if "review_instance_id" in path.read_text(encoding="utf-8")
        ]
        assert offenders == [
            # The identity itself, and the rule that resolves one.
            "app/cad_engine/review_instance_identity.py",
            # The review store, whose writers name the instance and whose readers narrow to
            # it. It carries the column and decides nothing about which one is meant.
            "app/engineering_data/connection_review_repository.py",
            # The store that records one and reads them back.
            "app/engineering_data/review_instance_repository.py",
            # The baseline-opening operation, which resolves the picture this open is about
            # before it records anything.
            "app/production_review_opening.py",
        ], offenders

    def test_d8_no_application_module_reads_the_registry_yet(self):
        """The table is created before anything depends on it. That is what makes applying
        it safe on its own.

        STAGE 7V IS the dependency, and it is exactly one module: the registry's own store.
        The table is still read through ONE seam, and a second module reaching it directly —
        rather than through that store — is refused here."""
        offenders = [
            str(path.relative_to(REPO))
            for path in sorted((REPO / "app").rglob("*.py"))
            if INSTANCE_TABLE in path.read_text(encoding="utf-8")
        ]
        assert offenders == [
            "app/engineering_data/review_instance_repository.py",
        ], offenders


# ======================================================================================
# E. TRANSACTION, PRIVILEGES, AND THE PINS THIS MILESTONE HAD TO MOVE.
# ======================================================================================
class TestEPrivilegesAndTheTransaction:
    def test_e1_one_transaction_around_the_whole_file(self):
        statements = _statements()
        assert statements.lstrip().startswith("begin;"), statements[:40]
        assert statements.lower().count("begin;") == 1
        assert statements.lower().count("commit;") == 1
        assert statements.index("begin;") < statements.index("commit;")
        assert statements.index("create table") > statements.index("begin;")
        assert statements.index("commit;") > statements.index(
            "insert into public.connection_review_instances")

    def test_e2_the_schema_reload_happens_after_the_commit(self):
        assert "notify pgrst, 'reload schema';" in SQL
        assert SQL.index("commit;") < SQL.index("notify pgrst")

    def test_e3_rls_is_enabled_on_the_new_table(self):
        assert (
            f"alter table public.{INSTANCE_TABLE} enable row level security"
            in _statements()
        )

    def test_e4_service_role_may_insert_and_select_and_the_browser_roles_may_not(self):
        statements = _statements()
        assert (
            f"revoke all on table public.{INSTANCE_TABLE} from public, anon, authenticated"
            in statements
        )
        assert (
            f"grant insert, select on table public.{INSTANCE_TABLE} to service_role"
            in statements
        )

    def test_e5_no_policy_is_created(self):
        assert "create policy" not in _statements().lower()

    def test_e6_the_pinned_migration_lists_were_extended_by_exactly_this_entry(self):
        """The fences this milestone had to move, asserted from here rather than assumed."""
        assert MIGRATION_NAME in j13.MIGRATIONS
        assert MIGRATION_NAME in j80.PINNED_MIGRATIONS
        from tests import test_real_world_j19_production_review_binding as j19

        assert MIGRATION_NAME in j19.EXISTING_MIGRATIONS

    def test_e7_the_filename_names_no_earlier_milestone(self):
        lowered = MIGRATION_NAME.lower()
        for other in ("j19", "j20", "j21", "j22", "j23", "j24", "j25", "j28", "j29",
                      "j36", "j44", "j47", "j61", "j63", "j64", "j66", "j72", "j77",
                      "j80", "j81", "l19", "l42"):
            assert other not in lowered, other
        assert lowered.startswith("20261007")


# ======================================================================================
# F. THE APPLIED STATE — read live, read only.
#
#    These assert the registry's RELATIONSHIP to the recorded review chain rather than a
#    row count: "one instance per recorded chain, carrying that chain's own evidence,
#    naming no lineage" is a fact about the design, whereas four is a fact about today.
# ======================================================================================
def _instances() -> list[dict]:
    return (
        supabase.table(INSTANCE_TABLE)
        .select("id,project_id,evidence_run_ids,selected_document_id,selected_drawing_id,"
                "selected_drawing_set_id,created_at")
        .execute()
        .data
    ) or []


def _headers() -> list[dict]:
    return (
        supabase.table(SNAPSHOT_TABLE)
        .select("project_id,review_revision,evidence_run_ids")
        .execute()
        .data
    ) or []


class TestFTheAppliedState:
    def test_f1_the_registry_table_exists_and_answers_a_read(self):
        assert isinstance(_instances(), list)

    def test_f2_exactly_one_instance_for_every_recorded_chain_and_no_other(self):
        headers = _headers()
        assert headers, "no review chain is recorded; this proof would be vacuous"
        chains = sorted({row["project_id"] for row in headers})
        instances = sorted(row["project_id"] for row in _instances())
        assert instances == chains, (instances, chains)
        assert len(instances) == len(set(instances)), "a chain has more than one instance"

    def test_f3_every_instance_carries_the_evidence_its_own_chain_recorded(self, ):
        by_project: dict[str, list] = {}
        for row in _headers():
            by_project.setdefault(row["project_id"], []).append(row["evidence_run_ids"])
        for instance in _instances():
            recorded = by_project[instance["project_id"]]
            assert recorded == [instance["evidence_run_ids"]], instance

    def test_f4_every_historical_instance_names_no_lineage(self):
        for instance in _instances():
            for column in NULLABLE_COLUMNS:
                assert instance[column] is None, (instance["project_id"], column)

    def test_f5_no_instance_was_created_for_a_project_with_no_recorded_chain(self):
        recorded = {row["project_id"] for row in _headers()}
        for instance in _instances():
            assert instance["project_id"] in recorded, instance

    def test_f6_the_recorded_chain_itself_is_untouched(self):
        """The registry is an addition. The rows it was derived from are unchanged — and
        the one revision-0 digest this repository has pinned since J66 still reads what it
        read before this milestone."""
        from tests.test_real_world_j66_field_evidence_citations import (
            ACCEPTANCE_PROJECT, REVISION_ZERO_DIGEST,
        )

        rows = (
            supabase.table(SNAPSHOT_TABLE)
            .select("project_id,review_revision,evidence_identity")
            .eq("project_id", ACCEPTANCE_PROJECT)
            .eq("review_revision", 0)
            .execute()
            .data
        ) or []
        assert len(rows) == 1, rows
        assert rows[0]["evidence_identity"]["evidence_digest"] == REVISION_ZERO_DIGEST
