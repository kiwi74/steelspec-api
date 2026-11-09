"""
K1C-1A — the legacy compatibility amendment to the two expanded writer RPCs.

THE DEFECT, AND THE PROOF THAT IT IS REAL

K1C-1 made both writers refuse when a project did not have EXACTLY ONE instance. Four live
projects have persisted readings and no instance, so the call shape the deployed
application sends began refusing where it previously recorded revision 0.

That is not asserted here from a description. `TestB` compares the two MIGRATION FILES —
the body K1C-1 installed, and the body this milestone proposed — and shows the predicate
that changed. `TestC` used to probe the LIVE deployment for the post-amendment behaviour;
it is SKIPPED now, because the amendment is retired and the only way to make it green would
be to apply it over the live K2 writer. It is not an outstanding proof.

WHAT IS AUTHORED AND WHAT IS APPLIED

    APPLIED       K1C-1 — the column, the backfill, the two expanded writers
    RETIRED       K1C-1A (this milestone) — two function bodies, and nothing else.
                  Never applied, and must never be: superseded by K2, which is applied.

`TestA` and `TestB` are green, because the amendment is a file. `TestC` asserted the
post-amendment live behaviour and was RED until K1C-1A was applied; K1C-1A is retired, so
that target is gone and `TestC` is skipped rather than left as an invitation to apply it.
`TestR` pins the retirement. `TestD` is read-only.

NO TEST HERE CAN INSERT A ROW. Every probe passes revision 999 — a revision no chain can
be at — except the one against a project id that does not exist, where the write can only
fail on the `projects` foreign key. Both are the same shape as J22's and J66's existing
live writer probes.
"""
from __future__ import annotations

import json
import re
import uuid

import pytest

from app.engineering_data.connection_review_repository import WRITER_FUNCTION
from app.supabase_client import supabase

from tests import test_real_world_j13_project_status_truth as j13

REPO = j13.REPO

AMENDMENT = (
    REPO / "supabase" / "migrations"
    / "20261007030000_k1c1a_legacy_instance_compatibility.sql"
)
K1C1 = (
    REPO / "supabase" / "migrations" / "20261007020000_k1c1_review_instance_expand.sql"
)

SQL = AMENDMENT.read_text(encoding="utf-8")
LIVE_INSTALLED_SQL = K1C1.read_text(encoding="utf-8")

INSTANCE_TABLE = "connection_review_instances"
SNAPSHOT_TABLE = "connection_review_snapshots"
SNAPSHOT_RPC = WRITER_FUNCTION
CITATION_RPC = "record_connection_review_citations"

ARKLES_PROJECT = "2389c115-664f-4fe4-8b76-ca07aac3719d"
HISTORICAL_RUN = "2830d3bc-6918-4550-b860-f9047a342899"
L14_RUN = "e697dfee-d22c-4ab4-a0b9-a193d2dd70af"

#: A revision no chain can be at, so a probe that gets past every guard still cannot insert.
UNREACHABLE_REVISION = 999

#: The instance-resolution refusal, in both writers.
UNRESOLVED_CODES = (
    "SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED",
    "CITATION_REFUSED_INSTANCE_UNRESOLVED",
)


def _statements(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))


def _flat(text: str) -> str:
    return " ".join(_statements(text).split())


FLAT = _flat(SQL)
LIVE_INSTALLED_FLAT = _flat(LIVE_INSTALLED_SQL)


#: `create function` (K1C-1, which drops the old one first) and `create or replace
#: function` (K1C-1A, whose signature is unchanged) are both how a body arrives.
_DEFINITION = r"create (?:or replace )?function public\.{name}\("


def _body(text: str, name: str) -> str:
    """The `as $$ ... $$` body of one function in one migration."""
    flat = _flat(text)
    start = re.search(_DEFINITION.format(name=re.escape(name)), flat).start()
    body_start = flat.index("as $$", start) + len("as $$")
    body_end = flat.index("$$;", body_start)
    return flat[body_start:body_end].strip()


def _parameters(text: str, name: str) -> list[tuple[str, str]]:
    flat = _flat(text)
    match = re.search(
        _DEFINITION.format(name=re.escape(name)) + r"(.*?)\)\s*returns", flat,
    )
    assert match, name
    return [
        (clause.strip().split()[0], clause.strip().split()[1])
        for clause in match.group(1).split(",")
    ]


def _revision_chain(body: str) -> str:
    """The revision-chain lookup and nothing after it, delimited by the rule it feeds."""
    return body[
        body.index("select coalesce(max(snapshot.review_revision) + 1, 0)"):
        body.index("if p_review_revision <> v_expected then")
    ]


# ======================================================================================
# A. THE AMENDMENT'S RULES.
# ======================================================================================
class TestATheAmendedRules:
    def test_a1_the_file_replaces_two_function_bodies_and_changes_nothing_else(self):
        """Five top-level statements and not one more. The dollar-quoted bodies are
        removed first: they are full of semicolons, and splitting the raw text would
        shred them into pieces that look like statements of their own."""
        without_bodies = re.sub(r"\$\$.*?\$\$", "$$", _statements(SQL), flags=re.S)
        statements = [s.strip() for s in without_bodies.split(";") if s.strip()]
        assert len(statements) == 5, [s[:60] for s in statements]
        assert statements[0] == "begin"
        assert statements[1].startswith(
            "create or replace function public.record_connection_review_snapshot(")
        assert statements[2].startswith(
            "create or replace function public.record_connection_review_citations(")
        assert statements[3] == "commit"
        assert statements[4].startswith("notify pgrst")

    def test_a2_zero_instances_is_no_longer_a_refusal(self):
        """The whole amendment, in one assertion: the predicate is `> 1`, not `<> 1`."""
        assert FLAT.count("if v_candidates > 1 then") == 2
        assert "v_candidates <> 1" not in FLAT

    def test_a3_zero_instances_leaves_the_instance_null_and_writes_that(self):
        for name in (SNAPSHOT_RPC, CITATION_RPC):
            body = _body(SQL, name)
            resolution = body[body.index("if p_review_instance_id is null then"):
                             body.index("else", body.index("if p_review_instance_id is null then"))]
            # Nothing is created, nothing is inferred, no candidate is chosen.
            for forbidden in ("insert into", "selected_drawing_id", "order by", "limit 1",
                              "offset", "max(", "min(", "distinct"):
                assert forbidden not in resolution.lower(), (name, forbidden)
            # `select ... into` over an aggregate always assigns, so with no rows
            # v_instance is set to NULL rather than left unset.
            assert "select count(*), (array_agg(instance.id))[1]" in resolution

    def test_a4_one_instance_resolves_and_more_than_one_refuses(self):
        for code in UNRESOLVED_CODES:
            assert code in FLAT, code

    def test_a5_the_revision_chain_is_null_safe_and_project_scoped(self):
        """Both halves matter: `is not distinct from` so NULL matches NULL, and
        `project_id` so a NULL instance does not take the maximum across every project."""
        chain = _revision_chain(_body(SQL, SNAPSHOT_RPC))
        assert "where snapshot.project_id = p_project_id" in chain
        assert "and snapshot.review_instance_id is not distinct from v_instance" in chain

    def test_a6_k1c1s_chain_check_did_not_have_the_project_filter(self):
        """The comparison that proves the filter is new rather than restated."""
        chain = _revision_chain(_body(LIVE_INSTALLED_SQL, SNAPSHOT_RPC))
        assert "where snapshot.review_instance_id = v_instance" in chain
        assert "project_id = p_project_id" not in chain

    def test_a7_the_citation_item_check_is_null_safe_too(self):
        """Without this the zero-instance case would be fixed for snapshots and still
        broken for citations: `= NULL` matches nothing, so every legacy citation would be
        refused as 'not of this instance'."""
        body = _body(SQL, CITATION_RPC)
        assert "item.review_instance_id is not distinct from v_instance" in body
        assert "item.review_instance_id = v_instance" not in body

    def test_a8_the_signatures_are_byte_identical_to_the_applied_ones(self):
        """`create or replace` with an unchanged signature replaces in place: same
        function, same OID, same privileges. A changed signature would ADD an overload."""
        for name in (SNAPSHOT_RPC, CITATION_RPC):
            assert _parameters(SQL, name) == _parameters(LIVE_INSTALLED_SQL, name), name
            assert "create or replace function" in FLAT
            assert f"drop function public.{name}" not in FLAT, name

    def test_a9_no_privilege_can_change_because_none_is_stated(self):
        lowered = FLAT.lower()
        assert "grant " not in lowered
        assert "revoke " not in lowered

    def test_a10_no_schema_object_other_than_the_two_functions_is_touched(self):
        lowered = FLAT.lower()
        for forbidden in ("alter table", "create table", "drop table", "create trigger",
                          "drop trigger", "create index", "drop index", "row level security",
                          "create policy", "add column", "drop column"):
            assert forbidden not in lowered, forbidden

    def test_a11_no_instance_is_created_by_either_writer(self):
        assert f"insert into public.{INSTANCE_TABLE}" not in FLAT
        assert "update public.connection_review_instances" not in FLAT

    def test_a12_the_unchanged_rules_are_still_unchanged(self):
        assert "SNAPSHOT_REFUSED_REVISION_GAP" in FLAT
        assert "a recorded revision is never overwritten" in FLAT
        assert "pg_advisory_xact_lock(hashtextextended(p_project_id::text, 0))" in FLAT
        assert FLAT.count("pg_advisory_xact_lock") == 1
        assert "SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT" in FLAT
        assert "CITATION_REFUSED_ITEM_NOT_OF_THIS_INSTANCE" in FLAT
        assert FLAT.count("for v_item in select * from json_array_elements(p_items::json) loop") == 1


# ======================================================================================
# B. THE NON-VACUOUS BEFORE/AFTER — the predicate that changed, in the two files.
# ======================================================================================
class TestBThePredicateThatChanged:
    def test_b1_the_body_installed_by_k1c1_refuses_on_anything_but_exactly_one(self):
        """This is what is LIVE right now, read from the migration file that was applied."""
        assert LIVE_INSTALLED_FLAT.count("if v_candidates <> 1 then") == 2

    def test_b2_that_predicate_is_what_refuses_a_zero_instance_project(self):
        for name in (SNAPSHOT_RPC, CITATION_RPC):
            body = _body(LIVE_INSTALLED_SQL, name)
            start = body.index("if v_candidates <> 1 then")
            assert "raise exception" in body[start:start + 400], name
            # And `v_candidates` can be 0, so zero reaches that raise.
            assert "count(*)" in body[:start], name

    def test_b3_the_amendment_changes_exactly_that_predicate(self):
        """The diff between the two bodies is the cardinality rule and its consequences —
        not a rewrite."""
        for name in (SNAPSHOT_RPC, CITATION_RPC):
            installed = _body(LIVE_INSTALLED_SQL, name)
            amended = _body(SQL, name)
            assert "v_candidates <> 1" in installed and "v_candidates <> 1" not in amended
            assert "v_candidates > 1" in amended and "v_candidates > 1" not in installed
            # The advisory lock is untouched in whichever body carries one, and the
            # refusal that says the call named an instance of the wrong project is
            # restated word for word.
            for shared in ("pg_advisory_xact_lock", "NOT_OF_THIS_PROJECT"):
                assert (shared in installed) == (shared in amended), (name, shared)
                if shared in installed:
                    assert installed.count(shared) == amended.count(shared), (name, shared)
        # The revision-gap rule belongs to the snapshot writer alone, and is untouched.
        for shared in ("SNAPSHOT_REFUSED_REVISION_GAP", "a recorded revision is never "
                       "overwritten", "if p_review_revision <> v_expected then"):
            assert shared in _body(LIVE_INSTALLED_SQL, SNAPSHOT_RPC)
            assert shared in _body(SQL, SNAPSHOT_RPC)
        assert "SNAPSHOT_REFUSED_REVISION_GAP" not in _body(LIVE_INSTALLED_SQL, CITATION_RPC)


# ======================================================================================
# C. THE APPLIED-STATE PROOF — RETIRED with K1C-1A. Making it green would mean applying
#    K1C-1A over the live K2 writer, which must never happen.
# ======================================================================================
def _legacy_probe(project_id: str, revision: int = UNREACHABLE_REVISION):
    """The call shape the deployed application sends: six arguments, no instance."""
    return supabase.rpc(SNAPSHOT_RPC, {
        "p_project_id": project_id,
        "p_review_revision": revision,
        "p_evidence_identity": json.dumps(
            {"evidence_kind": "PROBE", "evidence_tables": [], "evidence_digest": "0" * 64}),
        "p_evidence_run_ids": json.dumps([]),
        "p_project_status": "REVIEW",
        "p_items": json.dumps([]),
    }).execute()


def _refusal_code(excinfo) -> str:
    text = str(excinfo.value)
    for code in ("SNAPSHOT_REFUSED_REVISION_GAP", "SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED",
                 "SNAPSHOT_REFUSED_INSTANCE_NOT_OF_THIS_PROJECT"):
        if code in text:
            return code
    return getattr(excinfo.value, "code", None) or text[:80]


def _projects_without_an_instance() -> list[str]:
    instances = supabase.table(INSTANCE_TABLE).select("project_id").execute().data or []
    known = {row["project_id"] for row in instances}
    captures = supabase.table("page_extraction_captures").select("project_id").execute().data or []
    return sorted({row["project_id"] for row in captures} - known)


@pytest.mark.skip(reason=(
    "K1C-1A is RETIRED, superseded by K2: this class asserted post-K1C-1A live behaviour, "
    "and the only way to make it green is to apply K1C-1A over the live K2 writer"))
class TestCTheAppliedBehaviour:
    def test_c1_a_project_with_one_instance_resolves_it_and_the_revision_rule_fires(self):
        """Green before AND after: the single-instance path is what K1C-1 already does."""
        with pytest.raises(Exception) as refused:
            _legacy_probe(ARKLES_PROJECT)
        assert _refusal_code(refused) == "SNAPSHOT_REFUSED_REVISION_GAP", refused.value

    def test_c2_a_project_with_zero_instances_reaches_the_revision_rule_not_the_resolution(self):
        """THE REGRESSION, ASSERTED. Today this is SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED —
        the zero-instance case being treated as ambiguity. Under K1C-1A the resolution
        yields a NULL instance, the chain is empty, and the REVISION rule answers."""
        candidates = _projects_without_an_instance()
        if not candidates:
            pytest.skip("no live project carries readings without an instance")
        with pytest.raises(Exception) as refused:
            _legacy_probe(candidates[0])
        assert _refusal_code(refused) == "SNAPSHOT_REFUSED_REVISION_GAP", (
            f"{candidates[0]} is still refused by the resolution: {refused.value}"
        )

    def test_c3_an_unknown_project_still_reaches_the_projects_foreign_key(self):
        """Not converted into INSTANCE_UNRESOLVED. Revision 0 so the call gets past the
        revision rule and fails where it always failed — on the project's foreign key.
        It cannot insert: the project does not exist."""
        with pytest.raises(Exception) as refused:
            _legacy_probe(str(uuid.uuid4()), revision=0)
        code = getattr(refused.value, "code", None)
        assert code == "23503", f"expected the projects FK refusal, got {code}: {refused.value}"


# ======================================================================================
# R. THE RETIREMENT — read from the files, so it holds whatever the live state.
# ======================================================================================
K2 = (
    REPO / "supabase" / "migrations" / "20261008000000_k2_atomic_first_review_instance.sql"
)


class TestRRetiredBySuperseding:
    def test_r1_the_file_opens_with_the_retirement_notice(self):
        """The notice is the first thing in the file, before the original design banner."""
        head = SQL.splitlines()[1]
        assert "RETIRED — SUPERSEDED BY K2. NEVER APPLY THIS FILE." in head
        assert SQL.index("RETIRED — SUPERSEDED BY K2") < SQL.index("DESIGN ONLY. NOT APPLIED")
        assert K2.name in SQL

    def test_r2_k1c1a_is_not_the_k2_snapshot_writer(self):
        """The body this file would install is not K2's: no atomic first-instance creation,
        no chain-without-instance refusal, and the NULL-instance chain K2 rejected."""
        retired = _body(SQL, SNAPSHOT_RPC)
        live = _body(K2.read_text(encoding="utf-8"), SNAPSHOT_RPC)
        assert retired != live
        assert f"insert into public.{INSTANCE_TABLE}" in live
        assert f"insert into public.{INSTANCE_TABLE}" not in retired
        assert "SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE" in live
        assert "SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE" not in retired
        assert "is not distinct from v_instance" in retired
        assert "is not distinct from v_instance" not in live


# ======================================================================================
# D. WHAT MUST NOT HAVE MOVED — live, read only, green in both states.
# ======================================================================================
class TestDNothingElseMoved:
    def test_d1_no_instance_was_created_by_any_probe(self):
        instances = (
            supabase.table(INSTANCE_TABLE).select("project_id").execute().data
        ) or []
        headers = supabase.table(SNAPSHOT_TABLE).select("project_id").execute().data or []
        assert sorted(row["project_id"] for row in instances) == sorted(
            {row["project_id"] for row in headers})

    def test_d2_no_review_row_was_written_by_any_probe(self):
        rows = (
            supabase.table(SNAPSHOT_TABLE).select("project_id,review_revision").execute().data
        ) or []
        assert len(rows) == 4, rows
        assert {row["review_revision"] for row in rows} == {0}

    def test_d3_the_arkles_evidence_digest_is_unchanged(self):
        rows = (
            supabase.table(SNAPSHOT_TABLE).select("evidence_identity")
            .eq("project_id", ARKLES_PROJECT).eq("review_revision", 0).execute().data
        ) or []
        assert len(rows) == 1
        assert rows[0]["evidence_identity"]["evidence_digest"] == (
            "61f18266bdc200cabec400c1fbb51140b6ba5965f9c3730e5fa1111a73727cb3")

    def test_d4_no_l14_instance_exists_and_arkles_is_still_historical(self):
        instances = (
            supabase.table(INSTANCE_TABLE)
            .select("project_id,evidence_run_ids,selected_document_id").execute().data
        ) or []
        for instance in instances:
            assert L14_RUN not in instance["evidence_run_ids"], instance["project_id"]
        arkles = [i for i in instances if i["project_id"] == ARKLES_PROJECT]
        assert len(arkles) == 1
        assert arkles[0]["evidence_run_ids"] == [HISTORICAL_RUN]
        assert arkles[0]["selected_document_id"] is None
