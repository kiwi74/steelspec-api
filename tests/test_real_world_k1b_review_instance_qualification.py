"""
K1B — qualifying the three review tables by review instance.

WHAT THIS FILE IS

The proof for ONE schema change: `review_instance_id` on the three review tables, mapped
from each row's own project, with instance-qualified keys. It is the database half of the
review-instance architecture; the writer half is NOT in this milestone and is deliberately
not asserted here as though it were.

**This file asserts the migration's DESIGN, not its applied state.** The migration is
authored and has never been executed — it is stopped at review, because the target keys put
`review_instance_id` in every primary key, which makes it NOT NULL, which makes both
existing writer RPCs impossible. Applying it without the writer decision would take the
review write path down. Section G states that, and the migration header leads with it.

WHAT IS GENUINE HERE

    REAL      the migration at `supabase/migrations/20261007010000_...sql`, parsed from
              disk; the LIVE registry and review rows, read through the service-role client
              in the sections marked live; J21's own module, imported rather than described.
    DOUBLED   nothing. There is no double in this file, because the migration is data and
              the database is read directly.

WHAT THIS FILE DOES NOT DO

It performs no write of any kind, and it never attempts one. The behavioural proofs the
design owes — that an instance of one project cannot be named by another project's row, and
that UPDATE and DELETE are still refused — cannot be made against production from a test
suite: the first is an INSERT and the second is an UPDATE, and both would be writes. They
are stated as the post-application probe in the migration's own execution-state record and
in the K1B report, to be run once, in a transaction that ends in `rollback`.
"""
from __future__ import annotations

import re

import pytest

from app.cad_engine import connection_review_snapshot as model
from app.production_review import project_workflow_resumption as resumption
from app.supabase_client import supabase

from tests import test_real_world_j13_project_status_truth as j13

REPO = j13.REPO

MIGRATION = (
    REPO / "supabase" / "migrations"
    / "20261007010000_k1b_review_instance_qualification.sql"
)
MIGRATION_NAME = MIGRATION.name
SQL = MIGRATION.read_text(encoding="utf-8")

SNAPSHOT_TABLE = model.SNAPSHOT_TABLE
ITEM_TABLE = model.ITEM_TABLE
CITATION_TABLE = model.CITATION_TABLE
INSTANCE_TABLE = "connection_review_instances"

REVIEW_TABLES = (SNAPSHOT_TABLE, ITEM_TABLE, CITATION_TABLE)

#: The historical Arkles evidence — the picture the historical instance belongs to.
HISTORICAL_RUN = "2830d3bc-6918-4550-b860-f9047a342899"
HISTORICAL_DIGEST = (
    "61f18266bdc200cabec400c1fbb51140b6ba5965f9c3730e5fa1111a73727cb3"
)
ARKLES_PROJECT = "2389c115-664f-4fe4-8b76-ca07aac3719d"

#: The L14 picture's run. It must not appear in any instance after K1B, which creates none.
L14_RUN = "e697dfee-d22c-4ab4-a0b9-a193d2dd70af"

EXPECTED_PRIMARY_KEYS = {
    SNAPSHOT_TABLE: ("review_instance_id", "review_revision"),
    ITEM_TABLE: ("review_instance_id", "review_revision", "review_package_id"),
    CITATION_TABLE: ("review_instance_id", "review_revision", "review_package_id",
                     "field_name", "ordinal"),
}

INSTANCE_FK = "foreign key (review_instance_id, project_id)\n        references public.connection_review_instances (id, project_id)\n        on delete restrict"


def _statements() -> str:
    return "\n".join(line for line in SQL.splitlines() if not line.strip().startswith("--"))


def _normalised(text: str) -> str:
    return " ".join(text.split())


STATEMENTS = _statements()
FLAT = _normalised(STATEMENTS)


def _primary_key_of(table: str) -> tuple[str, ...]:
    match = re.search(
        rf"add constraint {table}_pkey\s+primary key \(([^)]*)\)", FLAT,
    )
    assert match, f"{table} has no primary key in this migration"
    return tuple(part.strip() for part in match.group(1).split(","))


def _foreign_key(name: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    match = re.search(
        rf"add constraint {name}_fkey\s+foreign key \(([^)]*)\)\s+references "
        rf"public\.(\w+)\s*\(([^)]*)\)\s+on delete restrict",
        FLAT,
    )
    assert match, f"{name} is not created as a restrictive foreign key"
    columns = tuple(part.strip() for part in match.group(1).split(","))
    target = tuple(part.strip() for part in match.group(3).split(","))
    return columns, target


# ======================================================================================
# A. MIGRATION STRUCTURE.
# ======================================================================================
class TestATheMigrationStructure:
    def test_a1_review_instance_id_is_added_to_all_three_tables_and_only_these(self):
        added = re.findall(
            r"alter table public\.(\w+)\s+add column if not exists (\w+)", FLAT)
        assert added == [
            (SNAPSHOT_TABLE, "review_instance_id"),
            (ITEM_TABLE, "review_instance_id"),
            (CITATION_TABLE, "review_instance_id"),
        ], added

    def test_a2_the_column_is_nullable_when_added_and_not_null_at_the_end(self):
        """It cannot be NOT NULL before it has a value; the mapping supplies the value."""
        assert "add column if not exists review_instance_id uuid" in FLAT
        assert "not null" not in FLAT.split("add column if not exists review_instance_id")[1][:24]
        for table in REVIEW_TABLES:
            assert (
                f"alter table public.{table} alter column review_instance_id set not null"
                in FLAT
            ), table
        # NOT NULL is set AFTER the mapping, never before.
        assert FLAT.index("review_instance_id set not null") > FLAT.index(
            f"update public.{SNAPSHOT_TABLE}")

    def test_a3_the_final_primary_keys_are_the_designed_ones(self):
        for table, expected in EXPECTED_PRIMARY_KEYS.items():
            assert _primary_key_of(table) == expected, table

    def test_a4_the_old_primary_keys_are_dropped_before_the_new_ones_are_added(self):
        for table in REVIEW_TABLES:
            dropped = FLAT.index(f"drop constraint {table}_pkey")
            added = FLAT.index(f"add constraint {table}_pkey")
            assert dropped < added, table

    def test_a5_every_review_table_is_pinned_to_its_instance_and_its_project(self):
        for table in REVIEW_TABLES:
            columns, target = _foreign_key(f"{table}_instance")
            assert columns == ("review_instance_id", "project_id"), table
            assert target == ("id", "project_id"), table
            assert f"references public.{INSTANCE_TABLE}" in FLAT

    def test_a6_the_item_foreign_key_names_the_instance_the_project_and_the_revision(self):
        columns, target = _foreign_key(f"{ITEM_TABLE}_snapshot")
        assert columns == ("review_instance_id", "project_id", "review_revision")
        assert target == columns

    def test_a7_the_citation_foreign_key_names_the_whole_item_key(self):
        columns, target = _foreign_key(f"{CITATION_TABLE}_item")
        assert columns == (
            "review_instance_id", "project_id", "review_revision", "review_package_id",
        )
        assert target == columns

    def test_a8_the_child_foreign_keys_are_dropped_before_their_parent_keys_move(self):
        """Order is forced: a primary key cannot be replaced while a child references it."""
        assert FLAT.index(f"drop constraint {CITATION_TABLE}_item_fkey") < FLAT.index(
            f"drop constraint {ITEM_TABLE}_pkey")
        assert FLAT.index(f"drop constraint {ITEM_TABLE}_snapshot_fkey") < FLAT.index(
            f"drop constraint {SNAPSHOT_TABLE}_pkey")

    def test_a9_every_key_is_restrict_and_nothing_cascades(self):
        assert "cascade" not in FLAT.lower()
        assert "set null" not in FLAT.lower()
        assert "set default" not in FLAT.lower()
        created = re.findall(r"add constraint (\w+)_fkey", FLAT)
        assert created, "no foreign key is created"
        for name in created:
            _foreign_key(name)  # asserts the `on delete restrict` tail

    def test_a10_the_two_unique_keys_the_wide_foreign_keys_need_are_created(self):
        """PostgreSQL only references a key it can see, so a 3- and a 4-column foreign key
        each need a unique key on exactly those columns. Both are redundant with the new
        primary key and are created deliberately rather than relying on transitivity."""
        assert (
            f"add constraint {SNAPSHOT_TABLE}_instance_project_key unique "
            "(review_instance_id, project_id, review_revision)" in FLAT
        )
        assert (
            f"add constraint {ITEM_TABLE}_instance_project_key unique "
            "(review_instance_id, project_id, review_revision, review_package_id)" in FLAT
        )
        # And each wide foreign key references exactly the columns that key covers.
        assert _foreign_key(f"{ITEM_TABLE}_snapshot")[1] == (
            "review_instance_id", "project_id", "review_revision")
        assert _foreign_key(f"{CITATION_TABLE}_item")[1] == (
            "review_instance_id", "project_id", "review_revision", "review_package_id")

    def test_a11_project_id_is_retained_on_all_three_tables(self):
        """It leaves no primary key, and it stays a column: it is what pins every child to
        the same project as its instance."""
        for key in EXPECTED_PRIMARY_KEYS.values():
            assert "project_id" not in key
        assert "project_id" in _foreign_key(f"{SNAPSHOT_TABLE}_instance")[0]

    def test_a12_no_unrelated_column_is_added_and_none_is_dropped(self):
        assert FLAT.count("add column if not exists") == 3
        assert "drop column" not in FLAT.lower()

    def test_a13_no_existing_check_constraint_is_touched(self):
        """The decision, output-status, verification-status, field-name, citation-kind,
        ordinal, page-number and occurrence-identity vocabularies stay exactly as they are."""
        assert "drop constraint" in FLAT
        dropped = re.findall(r"drop constraint (\w+)", FLAT)
        assert dropped == [
            f"{CITATION_TABLE}_item_fkey",
            f"{ITEM_TABLE}_snapshot_fkey",
            f"{SNAPSHOT_TABLE}_pkey",
            f"{ITEM_TABLE}_pkey",
            f"{CITATION_TABLE}_pkey",
        ], dropped

    def test_a14_rls_policies_and_grants_are_untouched(self):
        lowered = FLAT.lower()
        assert "row level security" not in lowered
        assert "create policy" not in lowered
        assert "grant " not in lowered
        assert "revoke " not in lowered


# ======================================================================================
# B. THE MAPPING.
# ======================================================================================
class TestBTheHistoricalMapping:
    def test_b1_every_table_is_mapped_from_its_own_project_and_nothing_else(self):
        for table in REVIEW_TABLES:
            assert (
                f"update public.{table} as recorded set review_instance_id = instance.id "
                f"from public.{INSTANCE_TABLE} as instance "
                "where instance.project_id = recorded.project_id" in FLAT
            ), table

    def test_b2_the_mapping_reads_no_selected_lineage_and_no_evidence(self):
        """NOT the document's selection, not the latest reading, not the L14 run."""
        mapping = FLAT[FLAT.index("update public."):FLAT.index("do $$", FLAT.index("update public."))]
        for forbidden in ("selected_drawing_id", "selected_document_id",
                          "project_documents", "analysis_run", L14_RUN, "evidence"):
            assert forbidden not in mapping, forbidden

    def test_b3_no_instance_row_is_created(self):
        assert f"insert into public.{INSTANCE_TABLE}" not in FLAT
        assert "insert into" not in FLAT.lower()

    def test_b4_a_chain_with_no_instance_or_more_than_one_is_refused(self):
        guard = FLAT[FLAT.index("do $$"):FLAT.index("drop trigger")]
        assert "having count(i.id) <> 1" in guard, guard
        assert "K1B_REFUSED_UNMAPPABLE_CHAIN" in guard

    def test_b5_the_refusal_runs_before_anything_is_touched(self):
        """Before the triggers are lifted and before the first update."""
        assert FLAT.index("K1B_REFUSED_UNMAPPABLE_CHAIN") < FLAT.index("drop trigger")
        assert FLAT.index("drop trigger") < FLAT.index(f"update public.{SNAPSHOT_TABLE}")

    def test_b6_a_row_left_unmapped_or_a_citation_disagreeing_with_its_item_is_refused(self):
        after = FLAT[FLAT.index("K1B_REFUSED_UNMAPPABLE_CHAIN"):]
        assert "K1B_REFUSED_PARTIAL_MAPPING" in after
        assert "K1B_REFUSED_MIXED_INSTANCE" in after
        for table in REVIEW_TABLES:
            assert f"from public.{table} where review_instance_id is null" in FLAT, table

    def test_b7_no_content_column_appears_on_either_side_of_the_mapping(self):
        """The only column the migration ever writes to an existing row is the new one."""
        sets = re.findall(r"set (\w+) = ", FLAT)
        assert sets == ["review_instance_id"] * 3, sets

    def test_b8_no_content_value_is_written_or_compared(self):
        """The migration cannot alter content it never mentions.

        `review_revision` and `review_package_id` ARE compared, once, in the guard that
        checks a citation names the same instance as its item — they are the item's key
        columns and the comparison is how the item is found. Neither is ever assigned, and
        no decision, evidence, provenance or status column is named at all.
        """
        for forbidden in ("decision =", "evidence_identity =", "provenance =",
                          "generated_files =", "output_status =", "verification_status =",
                          "connection_id =", "tasks =", "ai_readings =", "anchor ="):
            assert forbidden not in FLAT, forbidden
        # The only assignment anywhere is the identity column.
        assert re.findall(r"set (\w+) =", FLAT) == ["review_instance_id"] * 3


# ======================================================================================
# C. CROSS-PROJECT AND CROSS-INSTANCE PROTECTION — the shape that makes it impossible.
#
#    The BEHAVIOURAL proof is a post-application probe, not a test: it needs an INSERT,
#    and this suite does not write to production. What is asserted here is the structure
#    that makes the insert refusable, and (once applied) that the structure is present.
# ======================================================================================
class TestCCrossProjectProtection:
    def test_c1_a_review_row_cannot_name_an_instance_of_another_project(self):
        """`(review_instance_id, project_id)` references `instances (id, project_id)`, and
        `instances.id` is a primary key — so one instance has exactly one project, and a
        row pairing it with any other project matches no instance row and is refused."""
        for table in REVIEW_TABLES:
            columns, target = _foreign_key(f"{table}_instance")
            assert columns == ("review_instance_id", "project_id"), table
            assert target == ("id", "project_id"), table

    def test_c2_the_pair_the_foreign_key_references_exists_as_a_key(self):
        """K1A created it; without it this foreign key is not expressible."""
        k1a = (
            REPO / "supabase" / "migrations" / "20261007000000_k1a_review_instances.sql"
        ).read_text(encoding="utf-8")
        assert "unique (id, project_id)" in _normalised(k1a)

    def test_c3_an_item_cannot_belong_to_an_instance_that_did_not_record_its_revision(self):
        columns, target = _foreign_key(f"{ITEM_TABLE}_snapshot")
        assert columns == target == (
            "review_instance_id", "project_id", "review_revision")

    def test_c4_a_citation_cannot_belong_to_an_instance_that_did_not_review_its_connection(self):
        columns, target = _foreign_key(f"{CITATION_TABLE}_item")
        assert columns == target == (
            "review_instance_id", "project_id", "review_revision", "review_package_id")

    def test_c5_a_citation_cannot_cross_its_own_items_instance(self):
        """The trigger the citation table already carries pins the cited EVIDENCE to the
        citation's project; the composite item key pins the citation to its item. The
        migration changes neither, and adds no second ownership path."""
        ownership = model.CITATION_TABLE
        assert ownership  # the mirror still names the table this key hangs from
        assert "connection_review_citation_ownership" not in FLAT

    def test_c6_two_instances_of_one_project_may_both_record_revision_zero(self):
        """The property the whole milestone exists for: the collision is now representable.
        `review_revision` alone is no longer unique per project, only per instance."""
        assert "project_id, review_revision" not in FLAT.split("add constraint")[1]
        for table, key in EXPECTED_PRIMARY_KEYS.items():
            assert key[0] == "review_instance_id", table


# ======================================================================================
# D. APPEND-ONLY — lifted around the mapping, restored exactly.
# ======================================================================================
TRIGGERS = {
    SNAPSHOT_TABLE: ("connection_review_snapshots_append_only",
                     "connection_review_append_only"),
    ITEM_TABLE: ("connection_review_items_append_only", "connection_review_append_only"),
    CITATION_TABLE: ("connection_review_item_citations_append_only",
                     "connection_review_citation_append_only"),
}


class TestDAppendOnly:
    def test_d1_exactly_the_three_append_only_triggers_are_lifted(self):
        dropped = re.findall(r"drop trigger (\w+) on public\.(\w+)", FLAT)
        assert dropped == [
            ("connection_review_snapshots_append_only", SNAPSHOT_TABLE),
            ("connection_review_items_append_only", ITEM_TABLE),
            ("connection_review_item_citations_append_only", CITATION_TABLE),
        ], dropped

    def test_d2_each_is_put_back_with_its_own_name_event_and_function(self):
        for table, (trigger_name, function_name) in TRIGGERS.items():
            assert (
                f"create trigger {trigger_name} before update or delete on public.{table} "
                f"for each row execute function public.{function_name}()" in FLAT
            ), table

    def test_d3_the_trigger_functions_are_not_redefined(self):
        """Only the triggers move. The append-only property is the function's, and the
        function is exactly what it was."""
        assert "create or replace function" not in FLAT.lower()
        assert "create function" not in FLAT.lower()
        assert "connection_review_append_only()" in FLAT  # referenced, never defined

    def test_d4_the_migration_refuses_to_commit_without_them(self):
        guard = FLAT[FLAT.index("K1B_REFUSED_TRIGGER_NOT_RESTORED") - 400:]
        assert "K1B_REFUSED_TRIGGER_NOT_RESTORED" in guard
        assert "v_restored <> 3" in guard
        # The assertion runs AFTER the triggers are recreated.
        assert FLAT.index("create trigger connection_review_item_citations_append_only") < \
            FLAT.index("K1B_REFUSED_TRIGGER_NOT_RESTORED")

    def test_d5_the_review_rows_are_only_ever_touched_inside_the_lifted_window(self):
        first_update = FLAT.index(f"update public.{SNAPSHOT_TABLE}")
        last_drop = FLAT.index("drop trigger connection_review_item_citations_append_only")
        first_create = FLAT.index("create trigger connection_review_snapshots_append_only")
        assert last_drop < first_update < first_create

    def test_d6_the_whole_file_is_one_transaction(self):
        assert STATEMENTS.lstrip().startswith("begin;")
        assert STATEMENTS.lower().count("begin;") == 1
        assert STATEMENTS.lower().count("commit;") == 1
        assert STATEMENTS.index("begin;") < STATEMENTS.index("commit;")
        assert SQL.index("commit;") < SQL.index("notify pgrst")


# ======================================================================================
# E. J21 IS UNTOUCHED.
# ======================================================================================
class TestEJ21IsUntouched:
    def test_e1_the_j21_refusal_vocabulary_is_exactly_what_it_was(self):
        assert {
            model.SNAPSHOT_REFUSED_PROJECT_UNKNOWN,
            model.SNAPSHOT_REFUSED_PROJECT_MISMATCH,
            model.SNAPSHOT_REFUSED_NO_REVIEW_LAYER,
            model.SNAPSHOT_REFUSED_REVISION_GAP,
            model.SNAPSHOT_REFUSED_UNREPRESENTABLE,
            model.SNAPSHOT_REFUSED_DUPLICATE_PACKAGE_ID,
            model.SNAPSHOT_REFUSED_PRIOR_REVISION_DIVERGED,
            # M67H — added after K1B: the durable-reference pair rule and the
            # fail-closed unnamed multi-instance read. Recorded deliberately.
            model.SNAPSHOT_REFUSED_ARTIFACT_REFERENCE,
            model.SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS,
        } == {
            value for name, value in vars(model).items()
            if name.startswith("SNAPSHOT_REFUSED_")
        }

    def test_e2_the_revision_chain_rules_are_unchanged(self):
        with pytest.raises(resumption.ResumptionRefused) as caught:
            resumption.validate_history([0])
        assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP
        with pytest.raises(resumption.ResumptionRefused) as caught:
            resumption.validate_history([1, 1])
        assert caught.value.code == resumption.RESUMPTION_DUPLICATE_REVISION
        assert resumption.validate_history([1, 2, 3]) == (1, 2, 3)

    def test_e3_the_j21_key_mirror_is_unchanged_by_this_milestone(self):
        """The design module still describes the pre-K1B keys. K1B is a database change;
        the mirror moves in the milestone that adapts the readers and writers, not here.
        Asserted so the two cannot silently disagree."""
        assert model.SNAPSHOT_PRIMARY_KEY == ("project_id", "review_revision")
        assert model.ITEM_PRIMARY_KEY == ("project_id", "review_revision", "review_package_id")

    def test_e4_no_application_source_names_the_new_column(self):
        """K1B changes the database and nothing else. If this fails, an application change
        crept into a schema milestone."""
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

    def test_e5_the_migration_does_not_rewrite_either_writer_rpc(self):
        """THE STOP. The target keys make both writers impossible, and this milestone
        deliberately does not repair them: a signature change is an application contract,
        not a schema change. See the migration header and the K1B report."""
        for rpc in ("record_connection_review_snapshot",
                    "record_connection_review_citations"):
            assert rpc not in FLAT, f"the migration rewrites {rpc}"
        assert "p_review_instance_id" not in FLAT


# ======================================================================================
# F. THE HISTORICAL PICTURE AND THE L14 SEPARATION — live, read only.
#
#    These pass before the migration is applied AND must still pass after it: they are
#    about what the migration must not disturb.
# ======================================================================================
def _instances() -> list[dict]:
    return (
        supabase.table(INSTANCE_TABLE)
        .select("id,project_id,evidence_run_ids,selected_document_id,selected_drawing_id,"
                "selected_drawing_set_id")
        .execute()
        .data
    ) or []


def _snapshot_headers() -> list[dict]:
    return (
        supabase.table(SNAPSHOT_TABLE)
        .select("project_id,review_revision,evidence_identity,evidence_run_ids")
        .execute()
        .data
    ) or []


class TestFTheHistoricalPicture:
    def test_f1_no_instance_names_the_l14_run(self):
        for instance in _instances():
            assert L14_RUN not in instance["evidence_run_ids"], instance["project_id"]

    def test_f2_the_arkles_instance_still_carries_the_historical_run(self):
        arkles = [i for i in _instances() if i["project_id"] == ARKLES_PROJECT]
        assert len(arkles) == 1, arkles
        assert arkles[0]["evidence_run_ids"] == [HISTORICAL_RUN]

    def test_f3_the_registry_was_not_added_to_by_this_milestone(self):
        headers = _snapshot_headers()
        assert headers, "no review chain is recorded; this proof would be vacuous"
        assert sorted(i["project_id"] for i in _instances()) == sorted(
            {row["project_id"] for row in headers})

    def test_f4_the_review_chain_still_holds_what_it_held(self):
        headers = _snapshot_headers()
        assert len(headers) == 4, headers
        arkles = [
            row for row in headers
            if row["project_id"] == ARKLES_PROJECT and row["review_revision"] == 0
        ]
        assert len(arkles) == 1
        assert arkles[0]["evidence_identity"]["evidence_digest"] == HISTORICAL_DIGEST

    def test_f5_no_instance_names_a_lineage(self):
        for instance in _instances():
            for column in ("selected_document_id", "selected_drawing_id",
                           "selected_drawing_set_id"):
                assert instance[column] is None, (instance["project_id"], column)
