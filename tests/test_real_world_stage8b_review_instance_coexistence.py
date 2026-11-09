"""STAGE 8B — THE COEXISTENCE DECISION CORE, IN ISOLATION.

WHAT THIS FILE PROVES
=====================
Three things, and nothing else:

    the RULE      a recorded history yields a decision, or refuses because it is malformed
    the STORE     reading and writing go through the declared seams, and an absent store fails
                  closed rather than reading as "no decision"
    the MIGRATION the write path is one function whose first act is a transaction-scoped
                  advisory lock, the table is closed to direct INSERT, and no Python module
                  tries to hold that lock across separate PostgREST requests

The last of those is the one that matters most. This repository's application speaks PostgREST
over HTTP, where each request is its own transaction — so a lock acquired from Python would be
released at that request's own commit and serialise nothing. `test_no_application_module_…`
exists to keep that mistake out, permanently.

WHAT IS NOT HERE, DELIBERATELY
=============================
No resolver integration, no route, no read-surface wiring: this stage is the isolated core, and
the files that would carry it are already busy with other uncommitted work. No live call, no
database, no claim, and no engineering decision about any real project.

No environment is set here. A module that called `os.environ.setdefault` would fix the
configuration for every later module in the same pytest run.
"""
from __future__ import annotations

import ast
import pathlib
import re

import pytest

from app.cad_engine.review_instance_coexistence import (
    COEXISTENCE_AUTHORISES_CREATE,
    COEXISTENCE_NO_DECISION,
    COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION,
    COEXISTENCE_REFUSED_CYCLE,
    COEXISTENCE_REFUSED_DUPLICATE_ID,
    COEXISTENCE_REFUSED_FORK,
    COEXISTENCE_REFUSED_MISSING_PREDECESSOR,
    COEXISTENCE_REFUSED_MULTIPLE_HEADS,
    COEXISTENCE_REFUSES_CREATE,
    DECISION_RESOLVED_SAME,
    DECISION_RESOLVED_SEPARATE,
    CoexistenceDecision,
    CoexistenceRefused,
    decision_from_row,
    effective_decision,
)
from app.engineering_data import review_instance_coexistence_repository as store

REPO = pathlib.Path(__file__).resolve().parent.parent
MIGRATION = REPO / "supabase" / "migrations" / "20261018000000_8b_review_instance_coexistence.sql"

PROJECT = "7801b2e5-8991-4283-90cf-731fda82c57d"
OTHER_PROJECT = "11111111-1111-4111-8111-111111111111"
LEGACY = "ffff7c8d-d926-4da8-92c2-33c97adb30bd"
ASSY = "fcca41f6-6efc-4704-ae2a-42532d805eaf"
OTHER_DOC = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"


def _decision(decision_id, kind=DECISION_RESOLVED_SEPARATE, *, supersedes=None,
              project=PROJECT, instance=LEGACY, document=ASSY):
    return CoexistenceDecision(
        decision_id=decision_id, project_id=project, legacy_instance_id=instance,
        document_id=document, decision_kind=kind,
        rationale="the reviewer's own reason", reviewer="reviewer-1",
        recorded_at="2026-10-18T00:00:00+00:00", supersedes_id=supersedes,
    )


def _ask(decisions):
    return effective_decision(decisions, project_id=PROJECT,
                              legacy_instance_id=LEGACY, document_id=ASSY)


# ======================================================================================
# A. THE RULE — a decision, or a refusal; never a guess.
# ======================================================================================
class TestTheEffectiveDecision:
    def test_no_record_is_not_authority(self):
        outcome = _ask([])
        assert outcome.outcome == COEXISTENCE_NO_DECISION
        assert outcome.has_decision is False
        assert outcome.authorises_create is False, (
            "the absence of a decision is the absence of authority: the legacy refusal "
            "stands exactly as it did before this existed"
        )

    def test_a_separate_decision_authorises_creation_beside_the_legacy_chain(self):
        outcome = _ask([_decision("d1")])
        assert outcome.outcome == COEXISTENCE_AUTHORISES_CREATE
        assert outcome.authorises_create is True
        assert outcome.decision.decision_id == "d1"

    def test_a_same_decision_refuses_creation(self):
        outcome = _ask([_decision("d1", DECISION_RESOLVED_SAME)])
        assert outcome.outcome == COEXISTENCE_REFUSES_CREATE
        assert outcome.authorises_create is False

    def test_a_decision_about_another_document_is_not_read_as_this_ones(self):
        assert _ask([_decision("d1", document=OTHER_DOC)]).outcome == COEXISTENCE_NO_DECISION

    def test_a_decision_about_another_instance_is_not_read_as_this_ones(self):
        assert _ask([_decision("d1", instance="other-instance")]).outcome == (
            COEXISTENCE_NO_DECISION
        )

    def test_a_decision_about_another_project_is_not_read_as_this_ones(self):
        assert _ask([_decision("d1", project=OTHER_PROJECT)]).outcome == (
            COEXISTENCE_NO_DECISION
        )

    def test_the_head_is_the_row_nothing_supersedes_not_the_newest(self):
        """Ordering is not interpretation. A history whose rows arrive newest-first still
        resolves to the unsuperseded row, because that is the one in force."""
        history = [_decision("d2", DECISION_RESOLVED_SAME, supersedes="d1"), _decision("d1")]
        outcome = _ask(history)
        assert outcome.decision.decision_id == "d2"
        assert outcome.outcome == COEXISTENCE_REFUSES_CREATE


class TestCorrectionHistory:
    def test_a_multi_step_correction_resolves_to_its_last_head(self):
        outcome = _ask([
            _decision("d1", DECISION_RESOLVED_SEPARATE),
            _decision("d2", DECISION_RESOLVED_SAME, supersedes="d1"),
            _decision("d3", DECISION_RESOLVED_SEPARATE, supersedes="d2"),
        ])
        assert outcome.decision.decision_id == "d3"
        assert outcome.authorises_create is True

    def test_every_superseded_row_survives_in_the_record(self):
        history = [
            _decision("d1", DECISION_RESOLVED_SEPARATE),
            _decision("d2", DECISION_RESOLVED_SAME, supersedes="d1"),
        ]
        _ask(history)
        assert [d.decision_id for d in history] == ["d1", "d2"], "nothing was mutated"
        assert history[0].supersedes_id is None and history[0].rationale

    def test_a_superseded_row_is_never_read_as_the_decision(self):
        outcome = _ask([
            _decision("d1", DECISION_RESOLVED_SEPARATE),
            _decision("d2", DECISION_RESOLVED_SAME, supersedes="d1"),
        ])
        assert outcome.decision.decision_id == "d2", (
            "the superseded decision is history, not the decision in force"
        )


class TestMalformedHistoriesAreRefused:
    """Each of these must refuse. None may yield an authoritative decision."""

    def test_multiple_heads_are_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([_decision("d1"), _decision("d2")])
        assert refused.value.code == COEXISTENCE_REFUSED_MULTIPLE_HEADS

    def test_a_fork_is_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([
                _decision("d1"),
                _decision("d2", supersedes="d1"),
                _decision("d3", DECISION_RESOLVED_SAME, supersedes="d1"),
            ])
        assert refused.value.code == COEXISTENCE_REFUSED_FORK

    def test_a_cycle_is_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([_decision("d1", supersedes="d2"), _decision("d2", supersedes="d1")])
        assert refused.value.code == COEXISTENCE_REFUSED_CYCLE

    def test_duplicate_ids_are_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([_decision("d1"), _decision("d1", supersedes=None)])
        assert refused.value.code == COEXISTENCE_REFUSED_DUPLICATE_ID

    def test_a_missing_predecessor_is_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([_decision("d2", supersedes="d1")])
        assert refused.value.code == COEXISTENCE_REFUSED_MISSING_PREDECESSOR

    def test_a_supersession_crossing_to_another_pair_is_refused(self):
        with pytest.raises(CoexistenceRefused) as refused:
            _ask([
                _decision("d1", document=OTHER_DOC),
                _decision("d2", supersedes="d1"),
            ])
        assert refused.value.code == COEXISTENCE_REFUSED_CROSS_PAIR_SUPERSESSION

    def test_a_record_this_cannot_decode_is_a_type_error_not_a_choice(self):
        with pytest.raises(TypeError):
            _ask([{"id": "d1"}])


class TestTheRecord:
    def test_a_row_decodes_with_its_group_and_supersession(self):
        record = decision_from_row({
            "id": "d1", "project_id": PROJECT, "legacy_instance_id": LEGACY,
            "document_id": ASSY, "decision_kind": DECISION_RESOLVED_SEPARATE,
            "rationale": "why", "reviewer": "reviewer-1", "supersedes_id": None,
        })
        assert record.address == (PROJECT, LEGACY, ASSY)
        assert record.is_initial is True

    def test_a_row_this_cannot_decode_is_refused_rather_than_filled_in(self):
        for row in (
            {"project_id": PROJECT},
            {"id": "d1", "project_id": PROJECT, "legacy_instance_id": LEGACY,
             "document_id": ASSY, "decision_kind": "MAYBE", "rationale": "r", "reviewer": "v"},
            {"id": "d1", "project_id": PROJECT, "legacy_instance_id": LEGACY,
             "document_id": ASSY, "decision_kind": DECISION_RESOLVED_SEPARATE,
             "rationale": "", "reviewer": "v"},
            "not-a-row",
        ):
            with pytest.raises(ValueError):
                decision_from_row(row)


# ======================================================================================
# B. THE STORE — one RPC for the write, and a fail-closed read.
# ======================================================================================
class _Rpc:
    def __init__(self, *, result=None, raises=None):
        self.params: dict | None = None
        self.result, self.raises = result, raises

    def rpc(self, name, params):
        self.params = dict(params)
        return self

    def execute(self):
        if self.raises is not None:
            raise self.raises
        return self.result


class _AbsentTable(Exception):
    code = "PGRST205"


class _Query:
    def __init__(self, store, *, raises=None, rows=()):
        self.store, self.raises, self.rows, self.filters = store, raises, list(rows), []

    def select(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, *_a, **_k):
        return self

    def execute(self):
        if self.raises is not None:
            raise self.raises
        return type("R", (), {"data": self.rows})()


class _Table:
    def __init__(self, *, raises=None, rows=(), absent=False):
        self.raises, self.rows, self.absent = raises, rows, absent

    def table(self, _name):
        if self.absent:
            raise _AbsentTable("Could not find the table in the schema cache")
        return _Query(self, raises=self.raises, rows=self.rows)

    def rpc(self, name, params):
        return _Rpc(result=[{"id": "d1"}]).rpc(name, params)


class TestTheStore:
    def test_an_absent_store_fails_closed_and_does_not_read_as_no_decision(self):
        """The distinction the whole design rests on: 'cannot answer' is not 'no decision',
        because 'no decision' means the legacy refusal stands."""
        absent = _Table(absent=True)
        with pytest.raises(CoexistenceRefused) as refused:
            store.decisions_for_pair(PROJECT, LEGACY, ASSY, client=absent)
        assert refused.value.code == store.COEXISTENCE_REFUSED_STORE_UNAVAILABLE
        with pytest.raises(CoexistenceRefused) as refused:
            store.effective_decision_for_pair(PROJECT, LEGACY, ASSY, client=absent)
        assert refused.value.code == store.COEXISTENCE_REFUSED_STORE_UNAVAILABLE

    def test_an_empty_store_is_no_decision_not_authority(self):
        outcome = store.effective_decision_for_pair(
            PROJECT, LEGACY, ASSY, client=_Table(rows=[])
        )
        assert outcome.outcome == COEXISTENCE_NO_DECISION
        assert outcome.authorises_create is False

    def test_a_recorded_separate_decision_reads_through_as_authority(self):
        rows = [{"id": "d1", "project_id": PROJECT, "legacy_instance_id": LEGACY,
                 "document_id": ASSY, "decision_kind": DECISION_RESOLVED_SEPARATE,
                 "rationale": "why", "reviewer": "reviewer-1", "supersedes_id": None}]
        outcome = store.effective_decision_for_pair(
            PROJECT, LEGACY, ASSY, client=_Table(rows=rows)
        )
        assert outcome.outcome == COEXISTENCE_AUTHORISES_CREATE

    def test_the_write_is_one_rpc_and_sends_only_the_declared_parameters(self):
        client = _Rpc(result=[{"id": "d1"}])
        store.record_decision(
            PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
            decision_kind=DECISION_RESOLVED_SEPARATE, rationale="why",
            reviewer="reviewer-1", client=client,
        )
        assert set(client.params) == {
            "p_project_id", "p_legacy_instance_id", "p_document_id",
            "p_decision_kind", "p_rationale", "p_reviewer",
        }, "an initial decision names no predecessor, so the key is omitted"

    def test_a_correction_names_the_decision_it_supersedes(self):
        client = _Rpc(result=[{"id": "d2"}])
        store.record_decision(
            PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
            decision_kind=DECISION_RESOLVED_SAME, rationale="why",
            reviewer="reviewer-1", supersedes_id="d1", client=client,
        )
        assert client.params["p_supersedes_id"] == "d1"

    def test_a_kind_outside_the_vocabulary_is_refused_before_the_call(self):
        client = _Rpc(result=[{"id": "d1"}])
        with pytest.raises(ValueError):
            store.record_decision(
                PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
                decision_kind="MAYBE", rationale="why", reviewer="reviewer-1", client=client,
            )
        assert client.params is None, "nothing was sent"

    def test_the_databases_own_refusal_is_carried_back_by_code(self):
        refusal = Exception("boom")
        refusal.code = "P0001"
        refusal.message = "COEXISTENCE_REFUSED_DUPLICATE_INITIAL: a decision is recorded"
        client = _Rpc(result=[{"id": "d1"}])
        client.raises = refusal
        with pytest.raises(CoexistenceRefused) as caught:
            store.record_decision(
                PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
                decision_kind=DECISION_RESOLVED_SEPARATE, rationale="why",
                reviewer="reviewer-1", client=client,
            )
        assert caught.value.code == "COEXISTENCE_REFUSED_DUPLICATE_INITIAL"


# ======================================================================================
# C. THE MIGRATION — one function, one lock, closed to direct INSERT.
# ======================================================================================
def _statements(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("--"))


def _flat(text: str) -> str:
    return " ".join(" ".join(_statements(text).split(";")).split())


SQL = MIGRATION.read_text(encoding="utf-8")
FLAT = _flat(SQL)


class TestTheMigrationIsTheOneWritePath:
    def test_it_exists_and_declares_itself_unapplied(self):
        assert MIGRATION.exists()
        assert "AUTHORED, NOT APPLIED" in SQL

    def test_it_is_one_transaction(self):
        assert FLAT.startswith("begin ")
        assert FLAT.count("commit ") == 1
        assert FLAT.index("begin ") < FLAT.index("commit ")
        assert FLAT.index("commit ") < FLAT.index("notify pgrst")

    def test_the_write_path_is_one_function(self):
        assert "create function public.record_review_instance_coexistence_decision(" in FLAT
        assert FLAT.count("create function public.record_review_instance_coexistence_decision(") == 1

    def test_the_advisory_lock_is_the_first_act_of_that_function(self):
        """The lock must precede the head read: a lock taken after the read does not cover
        the read. This is asserted by POSITION, not merely by presence."""
        body = FLAT[FLAT.index("create function public.record_review_instance_coexistence_decision("):]
        body = body[:body.index("$$", body.index("$$") + 2)]
        lock = body.index("pg_advisory_xact_lock(")
        assert body.count("pg_advisory_xact_lock(") == 1
        assert lock < body.index("select d.id, d.decision_kind"), (
            "the lock is taken after the head read"
        )
        assert lock < body.index("insert into public.review_instance_coexistence_decisions")

    def test_the_lock_is_keyed_on_the_pair_and_is_transaction_scoped(self):
        assert "pg_advisory_xact_lock(" in FLAT
        assert "hashtextextended(p_legacy_instance_id::text || ':' || p_document_id::text, 0)" in FLAT
        assert "pg_advisory_lock(" not in FLAT.replace("pg_advisory_xact_lock(", ""), (
            "a session-scoped advisory lock is not released at commit and would leak"
        )

    def test_the_search_path_pin_is_the_safe_one_and_the_unsafe_one_is_absent(self):
        """`pg_catalog, pg_temp` and NOT `pg_catalog, public`. PostgreSQL searches the
        temporary schema first for relation names EVEN WHEN `pg_temp` is not listed, so a pin
        that omits it leaves that first position in place. This fails if the unsafe setting
        returns."""
        assert "set search_path = pg_catalog, pg_temp" in FLAT
        assert "set search_path = pg_catalog, public" not in FLAT, (
            "the unsafe search-path pin is back: it does not remove the implicit-first "
            "temporary schema"
        )

    def test_no_application_relation_in_the_function_body_is_unqualified(self):
        """The pin is only sound because every application object is named in full. An
        unqualified relation would resolve through the search path the pin exists to fix."""
        body = FLAT[FLAT.index("create function public.record_review_instance_coexistence_decision("):]
        body = body[:body.index("$$", body.index("$$") + 2)]
        for statement in ("insert into", "from", "delete from", "update"):
            for match in re.finditer(rf"{statement} +([A-Za-z_][A-Za-z0-9_.]*)", body):
                name = match.group(1)
                assert name.startswith(("public.", "v_", "pg_")), (statement, name)

    def test_the_function_is_a_definer_with_a_pinned_search_path(self):
        """The pin's VALUE is asserted by the regression test below; this asserts only that a
        definer function pins a path at all, because an inherited one is the classic
        escalation hole. It was corrected from `pg_catalog, public` to `pg_catalog, pg_temp`
        by the Stage 8B audit, and the regression test fails if the old value returns."""
        assert "security definer" in FLAT
        assert "set search_path = pg_catalog," in FLAT

    def test_the_table_is_closed_to_direct_insert(self):
        assert "revoke all on table public.review_instance_coexistence_decisions from service_role" in FLAT
        assert "grant select on table public.review_instance_coexistence_decisions to service_role" in FLAT
        assert "grant insert on table public.review_instance_coexistence_decisions" not in FLAT, (
            "the function must be the only route in, or the advisory lock is avoidable"
        )

    def test_no_browser_role_reaches_the_table_or_the_function(self):
        for grant in re.findall(r"grant [^;]*", SQL.lower()):
            assert "to public" not in grant and "anon" not in grant and "authenticated" not in grant, grant
        assert "revoke all on function public.record_review_instance_coexistence_decision(" in FLAT
        assert "grant execute on function public.record_review_instance_coexistence_decision(" in FLAT

    def test_ownership_is_enforced_by_the_database_on_both_sides(self):
        flat = FLAT
        assert "foreign key (legacy_instance_id, project_id)" in flat
        assert "references public.connection_review_instances (id, project_id)" in flat, (
            "the composite key K1A created and left unused is what makes this possible"
        )
        assert "review_instance_coexistence_document_guard" in flat
        assert "COEXISTENCE_REFUSED_DOCUMENT_NOT_OF_PROJECT" in flat

    def test_the_history_is_append_only_and_the_head_is_validated_in_one_function(self):
        assert "before update or delete on public.review_instance_coexistence_decisions" in FLAT
        assert "COEXISTENCE_REFUSED_APPEND_ONLY" in FLAT
        for code in (
            "COEXISTENCE_REFUSED_DUPLICATE_INITIAL",
            "COEXISTENCE_REFUSED_NOT_CURRENT_HEAD",
            "COEXISTENCE_REFUSED_NO_HEAD_TO_SUPERSEDE",
        ):
            assert code in FLAT, code


class TestNoPythonModuleHoldsATransactionLock:
    """THE TEST THAT MATTERS. PostgREST executes each request in its own transaction, so an
    advisory lock acquired from Python is released at that request's commit and serialises
    nothing. Every lock in this repository lives inside a plpgsql body for that reason."""

    def test_no_application_module_issues_an_advisory_lock(self):
        offenders = [
            str(path.relative_to(REPO))
            for path in sorted((REPO / "app").rglob("*.py"))
            if "pg_advisory" in path.read_text(encoding="utf-8")
        ]
        assert offenders == [], (
            "an advisory lock issued from Python is released at that statement's own commit "
            f"and cannot serialise anything: {offenders}"
        )

    def test_the_repository_holds_no_transaction_machinery_at_all(self):
        source = (
            REPO / "app" / "engineering_data" / "review_instance_coexistence_repository.py"
        ).read_text(encoding="utf-8")
        for absent in ("pg_advisory", ".begin(", "commit(", "rollback(", ".insert("):
            assert absent not in source, absent
        assert source.count(".rpc(") == 1, (
            "the write is ONE rpc call; the lock, the read and the insert are the function's"
        )

    def test_the_write_path_never_reads_a_reviewer_from_request_data(self):
        tree = ast.parse(
            (REPO / "app" / "engineering_data" / "review_instance_coexistence_repository.py")
            .read_text(encoding="utf-8")
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "record_decision":
                names = {a.arg for a in node.args.args + node.args.kwonlyargs}
                assert "reviewer" in names, "reviewer is a parameter of the function"
                assert "body" not in names and "payload" not in names, (
                    "the write path takes no request body: a reviewer taken from caller data "
                    "would put an unauthenticated name into the record of who decided"
                )


# ======================================================================================
# D. BEHAVIOURAL ADDITIONS FROM THE AUDIT.
#
#    Sections A-C are a mix of executed behaviour and source-contract checks. Everything
#    below EXECUTES the module: it drives the rule and the repository and asserts on what
#    they answered, not on what their source says.
# ======================================================================================
class _CountingClient:
    """Records EVERY rpc call, so "exactly one" and "none at all" are assertable rather than
    described."""

    def __init__(self, *, result=None):
        self.calls: list[tuple[str, dict]] = []
        self.result = result if result is not None else [{"id": "d1"}]

    def rpc(self, name, params):
        self.calls.append((name, dict(params)))
        return self

    def execute(self):
        return self.result


class TestCorrectionsChangeTheOutcome:
    """Behaviour: the head is what acts, and a correction changes it."""

    def test_correcting_a_separate_decision_to_same_refuses_creation(self):
        outcome = _ask([
            _decision("d1", DECISION_RESOLVED_SEPARATE),
            _decision("d2", DECISION_RESOLVED_SAME, supersedes="d1"),
        ])
        assert outcome.outcome == COEXISTENCE_REFUSES_CREATE
        assert outcome.authorises_create is False

    def test_correcting_a_same_decision_to_separate_authorises_creation(self):
        outcome = _ask([
            _decision("d1", DECISION_RESOLVED_SAME),
            _decision("d2", DECISION_RESOLVED_SEPARATE, supersedes="d1"),
        ])
        assert outcome.outcome == COEXISTENCE_AUTHORISES_CREATE

    def test_two_documents_of_one_instance_are_independent(self):
        """The pair is the key. A decision about ASSY authorises nothing for another document
        of the same instance, and a decision about that other document authorises nothing for
        ASSY."""
        history = [_decision("d1", DECISION_RESOLVED_SEPARATE)]
        assert _ask(history).authorises_create is True
        other = effective_decision(history, project_id=PROJECT,
                                   legacy_instance_id=LEGACY, document_id=OTHER_DOC)
        assert other.outcome == COEXISTENCE_NO_DECISION
        assert other.authorises_create is False

        both = history + [_decision("d2", DECISION_RESOLVED_SAME, document=OTHER_DOC)]
        assert _ask(both).authorises_create is True
        assert effective_decision(
            both, project_id=PROJECT, legacy_instance_id=LEGACY, document_id=OTHER_DOC
        ).outcome == COEXISTENCE_REFUSES_CREATE


class TestTheWriteIsExactlyOneCallAndNeverMutatesHistory:
    def test_an_attempt_issues_exactly_one_rpc_call(self):
        client = _CountingClient()
        store.record_decision(
            PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
            decision_kind=DECISION_RESOLVED_SEPARATE, rationale="why",
            reviewer="reviewer-1", client=client,
        )
        assert len(client.calls) == 1, client.calls
        assert client.calls[0][0] == store.RECORD_FUNCTION, (
            "the lock, the head read and the insert are the function's one transaction; two "
            "requests would release the lock at the end of its own statement"
        )

    def test_a_correction_also_issues_exactly_one_call(self):
        client = _CountingClient()
        store.record_decision(
            PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
            decision_kind=DECISION_RESOLVED_SAME, rationale="why",
            reviewer="reviewer-1", supersedes_id="d1", client=client,
        )
        assert len(client.calls) == 1

    def test_an_invalid_kind_issues_no_call_at_all(self):
        client = _CountingClient()
        with pytest.raises(ValueError):
            store.record_decision(
                PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
                decision_kind="MAYBE", rationale="why", reviewer="reviewer-1", client=client,
            )
        assert client.calls == [], "a malformed request never reaches the database"

    def test_a_blank_reviewer_issues_no_call_at_all(self):
        client = _CountingClient()
        with pytest.raises(ValueError):
            store.record_decision(
                PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
                decision_kind=DECISION_RESOLVED_SEPARATE, rationale="why",
                reviewer="   ", client=client,
            )
        assert client.calls == []

    def test_the_write_fails_closed_when_the_store_is_unavailable(self):
        class _Absent:
            def rpc(self, name, params):
                raise _AbsentTable("Could not find the table in the schema cache")

        with pytest.raises(CoexistenceRefused) as refused:
            store.record_decision(
                PROJECT, legacy_instance_id=LEGACY, document_id=ASSY,
                decision_kind=DECISION_RESOLVED_SEPARATE, rationale="why",
                reviewer="reviewer-1", client=_Absent(),
            )
        assert refused.value.code == store.COEXISTENCE_REFUSED_STORE_UNAVAILABLE

    def test_reading_a_history_mutates_nothing_because_it_holds_no_write_path(self):
        """The isolated core has exactly ONE operation that can change anything, and it is the
        RPC. Reading is the other, and it carries no write: this asserts the repository's
        reader is built from a select and nothing else."""
        source = (
            REPO / "app" / "engineering_data" / "review_instance_coexistence_repository.py"
        ).read_text(encoding="utf-8")
        reader = source[source.index("def decisions_for_pair("):source.index(
            "def effective_decision_for_pair("
        )]
        assert ".select(" in reader
        for absent in (".insert(", ".update(", ".delete(", ".upsert(", ".rpc("):
            assert absent not in reader, absent
