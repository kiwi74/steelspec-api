"""STAGE 8C.1 — THE COEXISTENCE REPOSITORY AGAINST A REAL REST SURFACE.

WHAT THIS FILE IS FOR
=====================
Stage 8C found that every existing test of `record_review_instance_coexistence_decision` runs
against a hand-written fake: the parameter names, the returned JSON and — most importantly — the
assumption that a plpgsql `raise exception … using errcode = 'P0001'` arrives at Python as an
exception whose `.code` is `"P0001"` and whose `.message` is the database's own text. A fake
cannot prove that; it can only repeat the assumption back.

This file drives the REAL `supabase`/`postgrest` client against REAL PostgREST, over HTTP, at a
database the Stage 8C.1 harness created and migrated. The repository is used exactly as it ships:
no RPC is stubbed and no exception is hand-built for any assertion here.

WHICH CLIENT, AND WHY IT IS AT THE ROOT
=======================================
The client is `postgrest.SyncPostgrestClient` — the very class `supabase.create_client()`
constructs internally for its `.rpc()` and `.table()` surface. It is built here at PostgREST's
ROOT rather than through `create_client`, for one reason:

    supabase.create_client(url, key)  ->  SyncPostgrestClient(f"{url}/rest/v1", ...)

That `/rest/v1` prefix belongs to Supabase's Kong gateway, which strips it before PostgREST ever
sees the request. A bare PostgREST server is served at `/`, so pointing the Supabase wrapper at
one produces `POST /rest/v1/rpc/...` — a path that does not exist — and a 404 that says nothing
about the function. Building the same client class at the root means the request PostgREST
receives is byte-for-byte the one it receives in production, with no proxy in between that could
distort the error mapping this file exists to measure.

Nothing is mocked: the RPC, the HTTP round trip and every exception come from the real client.

WHAT IT DELIBERATELY DOES NOT DO
================================
It never reads `.env` and never imports `app.supabase_client`. The client is built from two
environment variables, and the fixture REFUSES any non-loopback URL — so this suite cannot be
aimed at production, and skipping is always safer than guessing.

    STEELSPEC_8C1_REST_URL        the migrated REST surface      (loopback only)
    STEELSPEC_8C1_BARE_REST_URL   the UNMIGRATED REST surface     (loopback only)
    STEELSPEC_8C1_SERVICE_JWT     a synthetic bearer token for role `service_role`

Unconfigured  -> the suite SKIPS (nothing to test, nothing invented).
Misconfigured -> the suite FAILS: a non-loopback destination is refused, not skipped.

WHAT IT STILL DOES NOT ESTABLISH
================================
That the migration is applied to any real deployment, that the feature is reachable from an
application route (it is not — see Stage 8C), or anything about tenant isolation at a request
layer that does not exist yet.
"""
from __future__ import annotations

import os
import socket
from collections.abc import Mapping
from urllib.parse import urlparse

import httpx
import pytest
from postgrest import SyncPostgrestClient
from postgrest.exceptions import APIError

from app.cad_engine.review_instance_coexistence import (
    COEXISTENCE_AUTHORISES_CREATE,
    DECISION_RESOLVED_SAME,
    DECISION_RESOLVED_SEPARATE,
    CoexistenceDecision,
    CoexistenceRefused,
    decision_from_row,
)
from app.engineering_data import review_instance_coexistence_repository as store

#: The Stage 8B harness's own synthetic fixtures. The document belongs to the project and the
#: instance is that project's legacy instance, so the database's own guards are satisfied.
PROJECT = "00000000-0000-4000-8000-000000000001"
LEGACY = "00000000-0000-4000-8000-0000000000e1"
#: The SECOND document of that project, deliberately. A pair may receive exactly one INITIAL
#: decision, and the first document's pair was consumed by the Stage 8C.1 run; the database
#: that holds it cannot be recreated to free it, so this suite decides about the other document
#: the fixtures provide. `recorded` reports it plainly if this pair is taken too.
DOC = "00000000-0000-4000-8000-0000000000d2"
REVIEWER = "reviewer-8c1"

#: The four reasons a refusal can be raised, and the code each must carry when it is.
DUPLICATE_INITIAL = "COEXISTENCE_REFUSED_DUPLICATE_INITIAL"

#: The rationale the one initial decision is written with. It is asserted against BOTH the value
#: the RPC returned and the value the table holds, so a return that echoed the parameter rather
#: than the persisted row would be caught as surely as one that omitted the key.
INITIAL_RATIONALE = "Stage 8C.1 synthetic initial decision, through the real REST surface"

#: A relation that does not exist in either database, for the unrelated-42P01 assertion.
ABSENT_RELATION = "no_such_stage8c2_relation"

#: The JSON object the function returns. Asserted as a set so a shape change is noticed here
#: rather than as an AttributeError somewhere downstream. `rationale` is here because Stage 8C.2
#: added it: the decoder requires it, and before that migration the write path omitted it, so
#: `decision_from_row(record_decision(...))` raised on a correctly recorded decision.
RECORDED_KEYS = {
    "id",
    "project_id",
    "legacy_instance_id",
    "document_id",
    "decision_kind",
    "rationale",
    "reviewer",
    "recorded_at",
    "supersedes_id",
}

#: A port nothing listens on, for the transport assertion. The test proves it is closed before
#: relying on that.
CLOSED_PORT = 55439


def _loopback(url: str, name: str) -> str:
    """`url`, or a refusal — this suite may only ever point at the loopback interface."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise RuntimeError(f"{name} is {url!r}, which is not an http(s) URL.")
    host = parsed.hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise RuntimeError(
            f"{name} is {url!r}, whose host {host!r} is not loopback. This suite runs only "
            "against a disposable local REST surface, and it will not be pointed anywhere "
            "else — set the variable to a 127.0.0.1 address."
        )
    return url


@pytest.fixture(scope="module")
def config() -> dict[str, str]:
    url = os.environ.get("STEELSPEC_8C1_REST_URL", "").strip()
    bare = os.environ.get("STEELSPEC_8C1_BARE_REST_URL", "").strip()
    token = os.environ.get("STEELSPEC_8C1_SERVICE_JWT", "").strip()
    if not (url and bare and token):
        pytest.skip(
            "Stage 8C.1 is not configured. Source the harness environment first "
            "(`tests/integration/stage8c1_rest_harness/01_environment.sh` writes it): "
            "STEELSPEC_8C1_REST_URL, STEELSPEC_8C1_BARE_REST_URL and "
            "STEELSPEC_8C1_SERVICE_JWT must all be set. The token is never printed."
        )
    return {"url": _loopback(url, "STEELSPEC_8C1_REST_URL"),
            "bare": _loopback(bare, "STEELSPEC_8C1_BARE_REST_URL"),
            "token": token}


def _client(url: str, token: str) -> SyncPostgrestClient:
    """The real PostgREST client at PostgREST's root, with the headers `create_client` sets.

    `create_client` passes `apikey` + `Authorization` and pins the schema to `public`; the same
    two headers and the same schema are set here, so the only difference from the production
    wrapper is the Kong prefix described in the module docstring — which PostgREST never sees
    either way.
    """
    return SyncPostgrestClient(
        url,
        schema="public",
        headers={"apikey": token, "Authorization": f"Bearer {token}"},
    )


@pytest.fixture(scope="module")
def client(config):
    """The migrated surface's client — the real one, built here rather than imported."""
    return _client(config["url"], config["token"])


@pytest.fixture(scope="module")
def bare_client(config):
    """The UNMIGRATED surface's client: same server, a database with no migration applied."""
    return _client(config["bare"], config["token"])


@pytest.fixture(scope="module")
def recorded(client):
    """THE ONE INITIAL WRITE this environment supports.

    The pair may receive exactly one INITIAL decision, so it is written once here and shared:
    a duplicate is the subject of its own test. `client=` is always passed, so the production
    client is never constructed.
    """
    already = store.decisions_for_pair(PROJECT, LEGACY, DOC, client=client)
    if already:
        raise AssertionError(
            f"this database already holds {len(already)} decision(s) for the test pair "
            f"({PROJECT}, {LEGACY}, {DOC}), so its INITIAL decision cannot be written. The pair "
            "is single-use by design — one initial decision then corrections — so the suite "
            "needs a database whose pair is still undecided. Point STEELSPEC_8C1_REST_URL at a "
            "freshly built environment; do not weaken this to reuse a decided pair."
        )
    return store.record_decision(
        PROJECT,
        legacy_instance_id=LEGACY,
        document_id=DOC,
        decision_kind=DECISION_RESOLVED_SEPARATE,
        rationale=INITIAL_RATIONALE,
        reviewer=REVIEWER,
        client=client,
    )


# ======================================================================================
# 1. THE ROUND TRIP: parameters accepted, JSON decodable, readable back through the repository.
# ======================================================================================
def test_the_rpc_accepts_the_parameters_and_returns_a_decodable_decision(client, recorded):
    """The call in the `recorded` fixture succeeded against real PostgREST: that is the
    parameter-name evidence. What is asserted here is the SHAPE that came back."""
    assert isinstance(recorded, Mapping), (
        f"the RPC returned {type(recorded).__name__}, not a mapping — the response shape is "
        "not what the repository expects"
    )
    assert set(recorded) == RECORDED_KEYS, (
        f"the function returned {sorted(recorded)}; expected exactly {sorted(RECORDED_KEYS)}"
    )

    record = decision_from_row(recorded)
    assert isinstance(record, CoexistenceDecision)
    assert record.address == (PROJECT, LEGACY, DOC)
    assert record.decision_kind == DECISION_RESOLVED_SEPARATE
    assert record.reviewer == REVIEWER
    assert record.is_initial is True, "an initial decision names no predecessor"
    assert record.supersedes_id is None
    assert record.decision_id and record.recorded_at, (
        "the database assigns the identity and the timestamp; neither came back"
    )

    # Stage 8C.2: the rationale the write stored comes back with the row. Before the migration
    # the returned JSON omitted this key entirely, so `decision_from_row` above raised on a
    # decision that had in fact been recorded correctly.
    assert record.rationale == INITIAL_RATIONALE, (
        f"the RPC returned rationale {record.rationale!r}; the decision was written with "
        f"{INITIAL_RATIONALE!r}"
    )

    read_back = store.decisions_for_pair(PROJECT, LEGACY, DOC, client=client)
    assert [row.decision_id for row in read_back] == [record.decision_id], (
        "the decision written through the RPC is not the one the repository reads back"
    )
    # The persisted row carries the same rationale the return did. Asserted separately from the
    # decode above so a return that echoed the PARAMETER rather than the stored value is caught.
    assert read_back[0].rationale == record.rationale == INITIAL_RATIONALE, (
        "the rationale the write returned is not the rationale the table holds: "
        f"returned {record.rationale!r}, stored {read_back[0].rationale!r}"
    )

    outcome = store.effective_decision_for_pair(PROJECT, LEGACY, DOC, client=client)
    assert outcome.outcome == COEXISTENCE_AUTHORISES_CREATE
    assert outcome.decision is not None
    assert outcome.decision.decision_id == record.decision_id


# ======================================================================================
# 2. THE REFUSAL: the database's own code, carried back through the real client.
# ======================================================================================
def test_a_duplicate_initial_decision_is_refused_by_the_databases_own_code(client, recorded):
    before = store.decisions_for_pair(PROJECT, LEGACY, DOC, client=client)
    assert len(before) == 1

    with pytest.raises(CoexistenceRefused) as caught:
        store.record_decision(
            PROJECT,
            legacy_instance_id=LEGACY,
            document_id=DOC,
            decision_kind=DECISION_RESOLVED_SAME,
            rationale="a second INITIAL decision for a pair that already has one",
            reviewer=f"{REVIEWER}-duplicate",
            client=client,
        )

    refusal = caught.value
    assert refusal.code == DUPLICATE_INITIAL, (
        f"expected the database's own code {DUPLICATE_INITIAL!r}, got {refusal.code!r} — the "
        "refusal mapping did not carry the message through"
    )
    assert refusal.statement.startswith(f"{DUPLICATE_INITIAL}:"), (
        f"the statement is not the database's own message: {refusal.statement!r}"
    )
    assert "already recorded" in refusal.statement, (
        "the database's explanation was lost in transit; the code alone is not the refusal"
    )

    after = store.decisions_for_pair(PROJECT, LEGACY, DOC, client=client)
    assert len(after) == 1, (
        "a refused decision was recorded: the store changed despite the refusal"
    )

    # AND the same fact at the client's own level, with no repository code in between. This is
    # the assumption the whole refusal mapping rests on, and a fake cannot establish it.
    with pytest.raises(APIError) as raw:
        client.rpc(
            store.RECORD_FUNCTION,
            {
                "p_project_id": PROJECT,
                "p_legacy_instance_id": LEGACY,
                "p_document_id": DOC,
                "p_decision_kind": DECISION_RESOLVED_SAME,
                "p_rationale": "a second INITIAL decision, through the raw client",
                "p_reviewer": f"{REVIEWER}-raw",
            },
        ).execute()

    assert raw.value.code == "P0001", (
        f"PostgREST reported code {raw.value.code!r} for a plpgsql RAISE. The repository keys "
        "its refusal mapping on 'P0001'; if that is not what arrives, the mapping is wrong."
    )
    assert (raw.value.message or "").startswith(f"{DUPLICATE_INITIAL}:"), (
        f"the message did not survive: {raw.value.message!r}"
    )
    assert "already recorded" in (raw.value.message or "")


# ======================================================================================
# 3. TRANSPORT FAILURE IS NOT A DOMAIN REFUSAL.
# ======================================================================================
def test_a_transport_failure_is_not_misclassified_as_a_domain_refusal(recorded):
    """A server that cannot be reached must surface as itself. Reporting it as a
    `CoexistenceRefused` would invent a decision about the data out of a broken connection."""
    with socket.socket() as probe:
        probe.settimeout(1.0)
        try:
            probe.connect(("127.0.0.1", CLOSED_PORT))
        except OSError:
            pass
        else:
            pytest.fail(
                f"something is listening on 127.0.0.1:{CLOSED_PORT}; this assertion needs a "
                "closed port. Set CLOSED_PORT to one nothing is using."
            )

    unreachable = _client(f"http://127.0.0.1:{CLOSED_PORT}", "synthetic-token")
    with pytest.raises(Exception) as caught:  # noqa: BLE001 — the TYPE is the assertion
        store.record_decision(
            PROJECT,
            legacy_instance_id=LEGACY,
            document_id=DOC,
            decision_kind=DECISION_RESOLVED_SEPARATE,
            rationale="a write that can never reach a server",
            reviewer=f"{REVIEWER}-unreachable",
            client=unreachable,
        )

    raised = caught.value
    assert isinstance(raised, httpx.TransportError), (
        f"expected a transport error, got {type(raised).__name__}: {raised}"
    )
    assert not isinstance(raised, CoexistenceRefused), (
        "a connection failure was reported as a domain refusal about the decision"
    )
    assert getattr(raised, "code", None) is None, (
        f"a code was invented for a transport failure: {raised.code!r}"
    )


# ======================================================================================
# 4. THE UNMIGRATED SURFACE: the store's absence is its own state, not "no decision".
# ======================================================================================
def test_the_unmigrated_surface_reports_the_store_as_unavailable(client, bare_client, recorded):
    # The migrated surface CAN see the table, and the row this suite wrote. Without this, the
    # assertion below would prove only that the table is missing everywhere rather than on the
    # unmigrated surface. Filtered by document, so a decision another run left for a DIFFERENT
    # pair of the same project cannot make this pass or fail for the wrong reason.
    visible = (
        client.table(store.DECISION_TABLE).select("id").eq("document_id", DOC).execute()
    )
    assert [row["id"] for row in visible.data] == [recorded["id"]], (
        "the migrated surface cannot see the decision just written, so the comparison below "
        "would prove nothing"
    )

    with pytest.raises(APIError) as raw:
        bare_client.table(store.DECISION_TABLE).select("id").execute()
    # OBSERVED, not assumed: this PostgREST release answers an absent relation with
    # PostgreSQL's own `undefined_table` rather than its `PGRST205` schema-cache code, and names
    # the relation it could not find. That is exactly why the repository has to recognise it.
    assert raw.value.code == "42P01", (
        f"the unmigrated surface reported {raw.value.code!r} for an absent relation; this suite "
        "was written against the behaviour it actually produces (see the harness README)"
    )
    assert store.DECISION_TABLE in (raw.value.message or ""), (
        f"the error does not name the relation it could not find: {raw.value.message!r}"
    )

    with pytest.raises(CoexistenceRefused) as caught:
        store.decisions_for_pair(PROJECT, LEGACY, DOC, client=bare_client)
    assert caught.value.code == store.COEXISTENCE_REFUSED_STORE_UNAVAILABLE, (
        "an unmigrated deployment must report the store as ABSENT, never as 'no decision': "
        "'no decision' means the legacy refusal stands, and a reader that cannot answer must "
        "not be indistinguishable from one that answered"
    )

    # The unmigrated surface never touched the migrated database.
    still = store.decisions_for_pair(PROJECT, LEGACY, DOC, client=client)
    assert len(still) == 1, "the unmigrated surface changed the migrated database"


# ======================================================================================
# 5. A 42P01 FOR SOMEBODY ELSE'S RELATION IS NOT THIS STORE'S ABSENCE.
# ======================================================================================
def test_a_missing_relation_that_is_not_the_store_is_not_an_absent_store(client, bare_client):
    """`42P01` means "no such table" — for ANY table.

    Recognising the code alone would turn every missing relation in a deployment into "the
    coexistence store is not here", which is a statement about a different thing entirely. What
    decides it is the relation the error NAMES. Both errors below come from real PostgREST; only
    the second is this store's absence.
    """
    with pytest.raises(APIError) as other:
        client.table(ABSENT_RELATION).select("id").execute()
    assert other.value.code == "42P01", (
        f"expected the undefined_table code for an absent relation, got {other.value.code!r}"
    )
    assert ABSENT_RELATION in (other.value.message or ""), (
        f"the error does not name the relation it could not find: {other.value.message!r}"
    )
    assert store.DECISION_TABLE not in (other.value.message or ""), (
        "this assertion is only meaningful when the error names a DIFFERENT relation"
    )
    assert store._store_is_absent(other.value) is False, (
        "an unrelated missing relation was read as the coexistence store being absent. The "
        "store's absence must be decided by the relation the error names, not by the SQLSTATE "
        "alone, and this failure must reach the caller unchanged."
    )

    # The contrast, from the same code against the relation this module actually reads.
    with pytest.raises(APIError) as ours:
        bare_client.table(store.DECISION_TABLE).select("id").execute()
    assert ours.value.code == "42P01"
    assert store.DECISION_TABLE in (ours.value.message or "")
    assert store._store_is_absent(ours.value) is True, (
        "the absent coexistence store is no longer recognised at all: the 42P01 branch has "
        "been narrowed past the case it exists for"
    )
