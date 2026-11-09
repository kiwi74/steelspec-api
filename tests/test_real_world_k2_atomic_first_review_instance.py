"""
K2 — atomic first review-instance creation in the snapshot writer.

WHAT THIS FILE IS

The static contract for the K2 migration: a NEW project's first review (revision 0, no
instance named, no instance and no recorded revision yet) gets exactly one instance created
inside the snapshot writer, under the existing project advisory lock and in the same
transaction as the revision it is created for.

**Authored and NOT applied.** No test here executes SQL, opens a client, or reads the
environment: there is no local database to execute against, and the live one is not this
file's to touch. The proofs are about the migration's TEXT, compared against the K1C-1 body
that is live today — the same method the K1C-1 and K1C-1A files use.

WHAT IS NOT CLAIMED

That the function behaves this way at runtime. The control flow is pinned here; the
end-to-end proof is a post-apply probe against a real database, which is a later step.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MIGRATIONS = REPO / "supabase" / "migrations"

MIGRATION = MIGRATIONS / "20261008000000_k2_atomic_first_review_instance.sql"
K1C1 = MIGRATIONS / "20261007020000_k1c1_review_instance_expand.sql"
K1C1A = MIGRATIONS / "20261007030000_k1c1a_legacy_instance_compatibility.sql"
K1B = MIGRATIONS / "20261007010000_k1b_review_instance_qualification.sql"

SQL = MIGRATION.read_text(encoding="utf-8")
LIVE_INSTALLED_SQL = K1C1.read_text(encoding="utf-8")

SNAPSHOT_RPC = "record_connection_review_snapshot"
CITATION_RPC = "record_connection_review_citations"
INSTANCE_TABLE = "connection_review_instances"
SNAPSHOT_TABLE = "connection_review_snapshots"
CITATION_TABLE = "connection_review_item_citations"

LOCK = "perform pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0));"


def _statements(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))


def _flat(text: str) -> str:
    return " ".join(_statements(text).split())


FLAT = _flat(SQL)

_DEFINITION = r"create (?:or replace )?function public\.{name}\("


def _body(text: str, name: str) -> str:
    flat = _flat(text)
    start = re.search(_DEFINITION.format(name=re.escape(name)), flat).start()
    body_start = flat.index("as $$", start) + len("as $$")
    body_end = flat.index("$$;", body_start)
    return flat[body_start:body_end].strip()


def _parameters(text: str, name: str) -> list[str]:
    match = re.search(
        _DEFINITION.format(name=re.escape(name)) + r"(.*?)\)\s*returns", _flat(text),
    )
    assert match, name
    return [" ".join(clause.split()) for clause in match.group(1).split(",")]


BODY = _body(SQL, SNAPSHOT_RPC)
LIVE_BODY = _body(LIVE_INSTALLED_SQL, SNAPSHOT_RPC)

#: Where the instance resolution begins and where the revision rule begins, in both bodies.
RESOLUTION_START = "if p_review_instance_id is null then"
CHAIN_START = "select coalesce(max(snapshot.review_revision) + 1, 0)"
EXPLICIT_START = "else select instance.id into v_instance"


def _zero_branch() -> str:
    start = BODY.index("if v_candidates = 0 then")
    return BODY[start:BODY.index("elsif v_candidates > 1 then", start)]


# ======================================================================================
# A. THE FILE: one function body replaced, nothing else.
# ======================================================================================
class TestATheFile:
    def test_a1_one_transaction_one_function_and_a_schema_reload(self):
        without_bodies = re.sub(r"\$\$.*?\$\$", "$$", _statements(SQL), flags=re.S)
        statements = [s.strip() for s in without_bodies.split(";") if s.strip()]
        assert len(statements) == 4, [s[:60] for s in statements]
        assert statements[0] == "begin"
        assert statements[1].startswith(f"create or replace function public.{SNAPSHOT_RPC}(")
        assert statements[2] == "commit"
        assert statements[3].startswith("notify pgrst")

    def test_a2_the_signature_is_the_live_k1c1_signature_so_it_replaces_in_place(self):
        assert _parameters(SQL, SNAPSHOT_RPC) == _parameters(LIVE_INSTALLED_SQL, SNAPSHOT_RPC)
        assert f"drop function public.{SNAPSHOT_RPC}" not in FLAT

    def test_a3_no_privilege_can_change_because_none_is_stated(self):
        lowered = FLAT.lower()
        assert "grant " not in lowered
        assert "revoke " not in lowered
        assert "security definer" not in lowered

    def test_a4_the_citation_writer_is_not_redefined_and_its_table_is_not_named(self):
        assert CITATION_RPC not in SQL
        assert CITATION_TABLE not in SQL

    def test_a5_no_table_key_trigger_or_policy_is_touched(self):
        """Requirement 7: the project-scoped primary keys are not moved."""
        lowered = FLAT.lower()
        for forbidden in ("alter table", "create table", "drop table", "primary key",
                          "constraint", "foreign key", "create trigger", "drop trigger",
                          "create index", "drop index", "row level security",
                          "create policy", "add column", "drop column", "not null"):
            assert forbidden not in lowered, forbidden

    def test_a6_no_recorded_row_is_updated_or_deleted(self):
        lowered = FLAT.lower()
        assert "update public." not in lowered
        assert "delete from" not in lowered
        assert "truncate" not in lowered


# ======================================================================================
# B. THE NON-VACUOUS BEFORE/AFTER — only the zero-instance branch changed.
# ======================================================================================
class TestBOnlyTheZeroInstanceBranchChanged:
    def test_b1_k1c1_refuses_a_new_project_today(self):
        """What is live: zero instances reaches the same raise as two."""
        resolution = LIVE_BODY[LIVE_BODY.index(RESOLUTION_START):LIVE_BODY.index(EXPLICIT_START)]
        assert "if v_candidates <> 1 then" in resolution
        assert f"insert into public.{INSTANCE_TABLE}" not in LIVE_BODY

    def test_b2_everything_before_the_resolution_is_unchanged(self):
        assert BODY[:BODY.index(RESOLUTION_START)] == LIVE_BODY[:LIVE_BODY.index(RESOLUTION_START)]

    def test_b3_the_explicit_instance_branch_is_unchanged(self):
        """Requirement 5: K1C-1's explicit-instance validation, word for word."""
        def explicit(body: str) -> str:
            start = body.index(EXPLICIT_START)
            return body[start:body.index("end if; end if;", start)]
        assert explicit(BODY) == explicit(LIVE_BODY)
        assert "SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT" in explicit(BODY)
        assert "and instance.project_id = p_project_id" in explicit(BODY)
        assert "insert into" not in explicit(BODY)

    def test_b4_the_revision_rule_and_the_writes_are_unchanged(self):
        assert BODY[BODY.index(CHAIN_START):] == LIVE_BODY[LIVE_BODY.index(CHAIN_START):]

    def test_b5_the_resolution_query_is_unchanged(self):
        query = ("select count(*), (array_agg(instance.id))[1] into v_candidates, v_instance "
                 f"from public.{INSTANCE_TABLE} as instance "
                 "where instance.project_id = p_project_id;")
        assert query in BODY and query in LIVE_BODY
        assert BODY.count(query) == 1


# ======================================================================================
# C. THE NEW RULE.
# ======================================================================================
class TestCAtomicFirstInstance:
    def test_c1_a_new_project_creates_exactly_one_instance_and_uses_it(self):
        """Requirement 1: zero instances + zero revisions + revision 0 => created, used."""
        branch = _zero_branch()
        insert = (f"insert into public.{INSTANCE_TABLE} (project_id, evidence_run_ids) "
                  "values (p_project_id, p_evidence_run_ids::json) "
                  "returning id into v_instance;")
        assert insert in branch
        assert FLAT.count(f"insert into public.{INSTANCE_TABLE}") == 1
        # The created id is what the revision rule and both inserts use.
        assert "where snapshot.review_instance_id = v_instance;" in BODY
        assert "values (v_instance, p_project_id, p_review_revision," in BODY
        assert "values (v_instance, p_project_id, p_review_revision, v_item->>" in BODY

    def test_c2_creation_is_reachable_only_when_the_project_has_no_instance(self):
        """Requirement 2: one instance => the K1C-1 path; no second instance."""
        resolution = BODY[BODY.index(RESOLUTION_START):BODY.index(EXPLICIT_START)]
        create_at = resolution.index(f"insert into public.{INSTANCE_TABLE}")
        assert resolution.index("if v_candidates = 0 then") < create_at
        assert create_at < resolution.index("elsif v_candidates > 1 then")
        # No `else` arm for exactly one: it falls through with the resolved id.
        tail = resolution[resolution.index("elsif v_candidates > 1 then"):]
        assert " else " not in tail

    def test_c3_a_chain_recorded_without_an_instance_is_refused_before_creation(self):
        """Requirement 3: snapshots but zero instances => refused, nothing created."""
        branch = _zero_branch()
        check = (f"if exists ( select 1 from public.{SNAPSHOT_TABLE} as snapshot "
                 "where snapshot.project_id = p_project_id ) then raise exception "
                 "'SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE:")
        assert check in branch
        assert branch.index(check) < branch.index(f"insert into public.{INSTANCE_TABLE}")

    def test_c4_more_than_one_instance_is_refused_as_ambiguous(self):
        """Requirement 4."""
        resolution = BODY[BODY.index(RESOLUTION_START):BODY.index(EXPLICIT_START)]
        arm = resolution[resolution.index("elsif v_candidates > 1 then"):]
        assert arm.startswith("elsif v_candidates > 1 then raise exception "
                              "'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED:")
        for forbidden in ("order by", "limit", "offset", "max(", "min(", "distinct",
                          "created_at", "selected_"):
            assert forbidden not in resolution.lower(), forbidden

    def test_c5_only_revision_zero_begins_a_chain(self):
        """Requirement 6: refused before the instance is created, not rolled back after."""
        branch = _zero_branch()
        guard = "if p_review_revision <> 0 then raise exception 'SNAPSHOT_REFUSED_REVISION_GAP:"
        assert guard in branch
        assert branch.index(guard) < branch.index(f"insert into public.{INSTANCE_TABLE}")

    def test_c6_the_order_is_lock_then_checks_then_create_then_record(self):
        order = [
            LOCK,
            "select count(*), (array_agg(instance.id))[1]",
            f"select 1 from public.{SNAPSHOT_TABLE} as snapshot",
            "if p_review_revision <> 0 then",
            f"insert into public.{INSTANCE_TABLE}",
            CHAIN_START,
            f"insert into public.{SNAPSHOT_TABLE}",
            "insert into public.connection_review_items",
        ]
        positions = [BODY.index(marker) for marker in order]
        assert positions == sorted(positions), list(zip(order, positions))

    def test_c7_one_lock_the_existing_one(self):
        assert BODY.count("pg_advisory_xact_lock") == 1
        assert BODY.count(LOCK) == 1
        assert BODY.startswith("declare")
        assert BODY[BODY.index("begin"):].startswith(f"begin {LOCK}")
        for other in ("pg_advisory_lock(", "lock table", "for update", "for share"):
            assert other not in FLAT.lower(), other

    def test_c8_the_instance_names_no_lineage(self):
        branch = _zero_branch()
        for forbidden in ("selected_document_id", "selected_drawing_id",
                          "selected_drawing_set_id", "project_documents", "analysis_runs",
                          "drawings"):
            assert forbidden not in branch, forbidden
            assert forbidden not in FLAT, forbidden


# ======================================================================================
# D. NO NULL-INSTANCE WRITE, AND THE TWO UNAPPLIED FILES.
# ======================================================================================
class TestDNoNullInstanceAndNoDependency:
    def test_d1_a_revision_is_never_recorded_without_an_instance(self):
        """Requirement 10. Every branch leaves v_instance set or raises; the guard states it."""
        guard = ("if v_instance is null then raise exception "
                 "'SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED:")
        assert guard in BODY
        assert BODY.index(guard) > BODY.index("end if; end if;")
        assert BODY.index(guard) < BODY.index(CHAIN_START)
        assert "is not distinct from" not in FLAT
        assert "values (null" not in FLAT.lower()

    def test_d2_k1c1as_null_instance_rule_is_not_adopted(self):
        """K2's chain lookup is K1C-1's, not K1C-1A's NULL-safe one."""
        amended = _body(K1C1A.read_text(encoding="utf-8"), SNAPSHOT_RPC)
        assert "is not distinct from v_instance" in amended
        assert "is not distinct from v_instance" not in BODY
        assert BODY != amended

    def test_d3_k1b_and_k1c1a_are_still_authored_and_not_absorbed(self):
        """Requirements 8 and 9, as far as a file can state them: both still exist as
        separate files, K2 names neither as a prerequisite, and its header forbids the
        push that would apply them. Their live state is not readable here."""
        assert K1B.exists() and K1C1A.exists()
        assert "never `db push`" in SQL
        assert "K1C-1A and K1B are NOT applied" in SQL

    def test_d4_the_filename_sorts_after_every_k1_file(self):
        names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
        k1_files = [name for name in names if "_k1" in name]
        assert k1_files, "no K1 migration is present"
        # M51A and any later milestone may sort after K2; what this pin owns is that K2
        # comes after EVERY K1 file, so an operator applying by filename order cannot
        # reach K2 before the expand step.
        assert all(name < MIGRATION.name for name in k1_files)
        assert MIGRATION.name in names
