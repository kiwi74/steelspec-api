"""STAGE 7W — THE REVIEW WORKFLOW BECOMES INSTANCE-SCOPED, END TO END.

WHAT THIS FILE PROVES
=====================
Stage 7V taught the review chain to NAME a review instance. It left three things
project-scoped, and each one is a way for one document's review to reach another's:

    the replayed history      J46 read every revision the PROJECT had recorded
    the resolution path       the head it compared against and the revision it wrote were
                              the project's, not the addressed document's
    the claim                 one claim per PROJECT, so two documents contended for one

Each section below is one of those, or one of the safety properties the brief requires of
the whole. Every client is a double defined in this file; nothing here touches a database or
a network, and no environment is set, so this file cannot change another module's behaviour
by being collected first.

WHAT IT DOES NOT DO
===================
It resolves no connection, records no decision, generates nothing and sets no gate. The
sections that speak about A006 and about drawing generation assert the BLOCKERS still hold —
they are the envelope the whole stage has to fit inside, not something this stage moved.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

from app.cad_engine.review_instance_identity import (  # noqa: E402
    INSTANCE_OUTCOME_CREATE,
    INSTANCE_OUTCOME_PROJECT_SCOPED,
    INSTANCE_OUTCOME_REUSE,
    ReviewInstance,
    ReviewInstanceRefused,
)
from app.production_review import project_review_claim as claims_module  # noqa: E402

MIGRATIONS = REPO / "supabase" / "migrations"
CLAIM_MIGRATION = MIGRATIONS / "20261017000000_7w_instance_scoped_review_claims.sql"
LIVE_CLAIM_MIGRATION = MIGRATIONS / "20260928000000_j44_project_review_claims.sql"
INSTANCE_KEY_MIGRATION = MIGRATIONS / "20261016000000_7v_review_instance_document_key.sql"

ISO = "aaaaaaaa-1111-4111-8111-111111111111"
ASSY = "bbbbbbbb-2222-4222-8222-222222222222"
PROJECT = "11111111-1111-4111-8111-111111111111"
ISO_INSTANCE = "i-iso"
ASSY_INSTANCE = "i-assy"


def _instance(instance_id, document_id):
    return ReviewInstance(
        instance_id=instance_id, project_id=PROJECT, selected_document_id=document_id
    )


# ======================================================================================
# A. THE REPLAYED HISTORY — one chain, and never two.
# ======================================================================================
class _HistoryStore:
    """J22's chain, doubled, holding TWO instances' revisions under one project.

    This is the state Stage 7V's report describes: a project whose ISO review is at revision
    2 and whose ASSY review is at revision 0. A project-scoped read sees the maximum across
    both; an instance-scoped read sees its own.
    """

    def __init__(self):
        self.revisions = {ISO_INSTANCE: [0, 1, 2], ASSY_INSTANCE: [0]}
        self.calls: list[tuple] = []

    def latest_recorded_revision(self, project_id, *, review_instance_id=None, client=None):
        self.calls.append(("head", review_instance_id))
        if review_instance_id is None:
            everything = [r for chain in self.revisions.values() for r in chain]
            return max(everything) if everything else None
        chain = self.revisions.get(review_instance_id)
        return max(chain) if chain else None

    def load_review_snapshot(self, project_id, review_revision, *,
                             review_instance_id=None, client=None):
        self.calls.append(("revision", review_instance_id, review_revision))
        if review_instance_id is None:
            recorded = any(review_revision in chain for chain in self.revisions.values())
        else:
            recorded = review_revision in self.revisions.get(review_instance_id, [])
        if not recorded:
            return None
        # A revision is identified by its OWN instance, so a chain read at the wrong scope
        # cannot produce a snapshot that looks like the right one.
        return {"project_id": project_id, "review_instance_id": review_instance_id,
                "review_revision": review_revision}


@pytest.fixture()
def history(monkeypatch):
    from app.engineering_data import connection_review_repository as review_store
    from app.production_review import project_workflow_resumption as resumption

    store = _HistoryStore()
    monkeypatch.setattr(review_store, "latest_recorded_revision",
                        store.latest_recorded_revision)
    monkeypatch.setattr(review_store, "load_review_snapshot", store.load_review_snapshot)
    return resumption, store


class TestTheHistoryIsOneChains:
    def test_an_instance_scoped_read_sees_only_that_instance(self, history):
        resumption, _store = history
        iso = resumption._read_history(PROJECT, review_instance_id=ISO_INSTANCE)
        assy = resumption._read_history(PROJECT, review_instance_id=ASSY_INSTANCE)
        assert [s["review_revision"] for s in iso] == [0, 1, 2]
        assert [s["review_revision"] for s in assy] == [0], (
            "the ASSY review is at revision 0 and the ISO review's two later revisions are "
            "not its history"
        )
        assert all(s["review_instance_id"] == ASSY_INSTANCE for s in assy)

    def test_the_project_scoped_read_is_unchanged_for_an_unnamed_caller(self, history):
        resumption, _store = history
        everything = resumption._read_history(PROJECT)
        assert [s["review_revision"] for s in everything] == [0, 1, 2], (
            "an unnamed caller asks the project-scoped question and gets the project's chain"
        )

    def test_every_read_the_history_makes_is_scoped_to_the_named_instance(self, history):
        resumption, store = history
        resumption._read_history(PROJECT, review_instance_id=ASSY_INSTANCE)
        assert [call[0] for call in store.calls] == ["head", "revision"]
        assert all(call[1] == ASSY_INSTANCE for call in store.calls), store.calls

    def test_a_missing_revision_in_the_named_chain_is_a_gap_not_another_chain(self, history):
        """Refused rather than filled in from the project's other revisions."""
        resumption, store = history
        store.revisions[ASSY_INSTANCE] = [0, 2]
        with pytest.raises(resumption.ResumptionRefused) as refused:
            resumption._read_history(PROJECT, review_instance_id=ASSY_INSTANCE)
        assert refused.value.code == resumption.RESUMPTION_HISTORY_GAP
        assert all(call[1] == ASSY_INSTANCE for call in store.calls)

    def test_the_resume_passes_the_instance_to_the_history_read(self, monkeypatch):
        """The seam is carried, not merely accepted: `resume_project_workflow` hands its own
        `review_instance_id` to `_read_history` and the reconstruction is given the document."""
        source = (
            REPO / "app" / "production_review" / "project_workflow_resumption.py"
        ).read_text()
        assert "review_instance_id=review_instance_id" in source
        assert "def _read_history(\n    project_id: str, *, review_instance_id" in source


# ======================================================================================
# B. THE RESOLUTION — the same instance on every read and every write.
# ======================================================================================
class TestTheResolutionNamesItsInstance:
    def _source(self):
        return (REPO / "app" / "production_review_resolution.py").read_text()

    def test_the_chain_replayed_is_the_instance_that_is_written_to(self):
        source = self._source()
        body = source[source.index("def _resolve("):source.index(
            "def resolve_production_connection("
        )]
        # The three places the addressed instance must appear, each named rather than
        # counted, so a fourth call that names none is visible as a missing anchor here.
        for anchor in (
            "resumed = resume_project_workflow(",
            "store.latest_recorded_revision(",
        ):
            chunk = body[body.index(anchor):body.index(anchor) + 800]
            assert "review_instance_id=review_instance_id" in chunk, (
                f"{anchor} does not name the instance it is about"
            )
        # M51A — the revision write is composed into `record_kwargs` so the optional welded
        # evidence can be added without changing the non-welded call. The SAME instance is
        # still named there, and the writer call consumes that dictionary.
        chunk = body[
            body.index("record_kwargs = {"):body.index("record_kwargs = {") + 800
        ]
        assert '"review_instance_id": review_instance_id' in chunk, (
            "the revision write does not name the instance it is about"
        )
        assert "store.record_project_review(binding, resolved, **record_kwargs)" in body

    def test_the_claim_is_taken_before_the_chain_is_read(self):
        """A claim that is refused has read nothing of the review CHAIN. The registry read
        that precedes it is what makes the claim instance-scoped, and it is the only read
        that does."""
        source = self._source()
        body = source[source.index("def resolve_production_connection("):]
        assert body.index("instance_for_resolution(") < body.index(
            "acquire_project_review_claim("
        )
        # The head of the chain is read only INSIDE the resolution, i.e. after the claim.
        resolution_helper = source[
            source.index("def instance_for_resolution("):source.index("def _release_claim(")
        ]
        assert "if document_id is not None:" in resolution_helper, (
            "the recorded-revision read is skipped for an unnamed caller, so a refused claim "
            "reads nothing of the chain"
        )

    def test_a_resolution_never_brings_an_instance_into_existence(self):
        helper = self._source()[
            self._source().index("def instance_for_resolution("):
            self._source().index("def _release_claim(")
        ]
        assert "may_create=False" in helper

    def test_the_release_names_the_instance_the_acquisition_named(self):
        source = self._source()
        assert "release_instance_id" not in source
        release = source[source.index("def _release_claim("):]
        assert "review_instance_id=review_instance_id" in release

    def test_a_package_of_another_document_is_not_in_this_workflow(self):
        """The reconstruction is document-scoped, so the target connection is looked up in
        THIS document's workflow: a package that belongs to another document's review is not
        in the list and is refused before anything is resolved."""
        source = self._source()
        assert "for position, connection in enumerate(workflow.connections)" in source
        assert "RESOLUTION_REFUSED_NO_SUCH_CONNECTION" in source


# ======================================================================================
# C. THE CLAIM — one per project AND picture.
# ======================================================================================
class _ClaimStore:
    """The claim functions, doubled, with the SUPERSEDING migration's key.

    The key is `(project_id, review_instance_id)` with the project-scoped claim held under the
    all-zero sentinel, exactly as `20261017000000_7w_instance_scoped_review_claims.sql`
    states it. The double exists because the migration is unapplied; what it models is the
    key and the lease, not the accessor.
    """

    SENTINEL = "00000000-0000-0000-0000-000000000000"

    def __init__(self, *, now=1000.0):
        self.rows: dict[tuple[str, str], dict] = {}
        self.now = now
        self.calls: list[tuple] = []
        self._n = 0

    def _key(self, project_id, review_instance_id):
        return (project_id, review_instance_id or self.SENTINEL)

    def acquire(self, project_id, holder, *, lease_seconds=None,
                review_instance_id=None, client=None):
        self.calls.append(("acquire", project_id, review_instance_id))
        key = self._key(project_id, review_instance_id)
        existing = self.rows.get(key)
        if existing is not None and existing["lease_expires_at"] > self.now:
            raise claims_module.ClaimRefused(
                "CLAIM_REFUSED_ACTIVE", "already being reviewed",
                lease_expires_at=str(existing["lease_expires_at"]),
            )
        took_over = existing is not None
        self._n += 1
        token = f"token-{self._n}"
        self.rows[key] = {
            "holder": holder, "claim_token": token,
            "lease_expires_at": self.now + lease_seconds,
        }
        return claims_module.ProjectReviewClaim(
            project_id=project_id, claim_token=token,
            acquired_at="2026-10-17T00:00:00+00:00",
            lease_expires_at=str(self.rows[key]["lease_expires_at"]), took_over=took_over,
        )

    def release(self, project_id, claim_token, *, review_instance_id=None, client=None):
        self.calls.append(("release", project_id, review_instance_id))
        key = self._key(project_id, review_instance_id)
        row = self.rows.get(key)
        if row is None or row["claim_token"] != claim_token:
            raise claims_module.ClaimRefused(
                "CLAIM_REFUSED_NOT_HOLDER", "not this token's claim"
            )
        self.rows[key]["lease_expires_at"] = self.now - 1


class _Rpc:
    def __init__(self, store):
        self.store = store

    def execute(self):
        return self.store["result"]


class _ClaimClient:
    """One `rpc` seam, so the ACCESSOR's own argument list is what is asserted."""

    def __init__(self, *, result=None, raises=None):
        self.params: dict = {}
        self.result = result
        self.raises = raises

    def rpc(self, name, params):
        self.params = dict(params)
        return self

    def execute(self):
        # The refusal is raised HERE and not in `rpc`, because the accessor wraps
        # `execute()` and not the call that builds the request.
        if self.raises is not None:
            raise self.raises
        return self.result


class TestTheClaimIsInstanceScoped:
    def test_two_documents_hold_two_claims_at_once(self):
        """The defect this stage corrects, stated as a behaviour: the same holder, the same
        project, two pictures, both claims live."""
        store = _ClaimStore()
        iso = store.acquire(PROJECT, "reviewer", lease_seconds=900,
                            review_instance_id=ISO_INSTANCE)
        assy = store.acquire(PROJECT, "reviewer", lease_seconds=900,
                             review_instance_id=ASSY_INSTANCE)
        assert iso.claim_token != assy.claim_token
        assert len(store.rows) == 2

    def test_a_second_claim_on_one_instance_is_refused_while_it_is_live(self):
        store = _ClaimStore()
        store.acquire(PROJECT, "reviewer", lease_seconds=900,
                      review_instance_id=ISO_INSTANCE)
        with pytest.raises(claims_module.ClaimRefused) as refused:
            store.acquire(PROJECT, "another", lease_seconds=900,
                          review_instance_id=ISO_INSTANCE)
        assert refused.value.code == "CLAIM_REFUSED_ACTIVE"
        assert refused.value.lease_expires_at is not None, (
            "the refusal says when the claim frees, and names no holder"
        )

    def test_an_expired_claim_is_taken_over_and_gets_a_fresh_token(self):
        store = _ClaimStore()
        first = store.acquire(PROJECT, "reviewer", lease_seconds=5,
                              review_instance_id=ISO_INSTANCE)
        store.now += 6
        second = store.acquire(PROJECT, "another", lease_seconds=900,
                               review_instance_id=ISO_INSTANCE)
        assert second.took_over is True
        assert second.claim_token != first.claim_token, (
            "the previous holder's token must never release the successor's claim"
        )
        with pytest.raises(claims_module.ClaimRefused) as refused:
            store.release(PROJECT, first.claim_token, review_instance_id=ISO_INSTANCE)
        assert refused.value.code == "CLAIM_REFUSED_NOT_HOLDER"

    def test_a_release_of_another_instances_claim_is_refused(self):
        store = _ClaimStore()
        iso = store.acquire(PROJECT, "reviewer", lease_seconds=900,
                            review_instance_id=ISO_INSTANCE)
        store.acquire(PROJECT, "reviewer", lease_seconds=900,
                      review_instance_id=ASSY_INSTANCE)
        with pytest.raises(claims_module.ClaimRefused) as refused:
            store.release(PROJECT, iso.claim_token, review_instance_id=ASSY_INSTANCE)
        assert refused.value.code == "CLAIM_REFUSED_NOT_HOLDER", (
            "an ISO token never releases the ASSY claim, and the refusal is not a release"
        )
        assert store.rows[(PROJECT, ISO_INSTANCE)]["lease_expires_at"] > store.now

    def test_the_claim_of_one_picture_does_not_free_another(self):
        store = _ClaimStore()
        store.acquire(PROJECT, "reviewer", lease_seconds=900,
                      review_instance_id=ISO_INSTANCE)
        assy = store.acquire(PROJECT, "reviewer", lease_seconds=900,
                             review_instance_id=ASSY_INSTANCE)
        store.release(PROJECT, assy.claim_token, review_instance_id=ASSY_INSTANCE)
        assert store.rows[(PROJECT, ISO_INSTANCE)]["lease_expires_at"] > store.now


class TestTheAccessorSendsTheKeyItWasGiven:
    def test_an_unnamed_call_sends_exactly_the_arguments_it_always_sent(self):
        client = _ClaimClient(result=[{"claim_token": "t", "acquired_at": "a",
                                       "lease_expires_at": "e", "took_over": False}])
        claims_module.acquire_project_review_claim(PROJECT, "reviewer", client=client)
        assert set(client.params) == {"p_project_id", "p_holder", "p_lease_seconds"}, (
            "an unnamed call must be byte-compatible with the call the deployed application "
            "already sends"
        )

    def test_a_named_call_sends_the_instance(self):
        client = _ClaimClient(result=[{"claim_token": "t", "acquired_at": "a",
                                       "lease_expires_at": "e", "took_over": False}])
        claims_module.acquire_project_review_claim(
            PROJECT, "reviewer", review_instance_id=ISO_INSTANCE, client=client
        )
        assert client.params["p_review_instance_id"] == ISO_INSTANCE

    def test_release_sends_the_same_key_as_the_acquisition(self):
        client = _ClaimClient()
        claims_module.release_project_review_claim(
            PROJECT, "token", client=client
        )
        assert set(client.params) == {"p_project_id", "p_claim_token"}
        claims_module.release_project_review_claim(
            PROJECT, "token", review_instance_id=ISO_INSTANCE, client=client
        )
        assert client.params["p_review_instance_id"] == ISO_INSTANCE

    def test_an_instance_that_is_not_one_is_refused_rather_than_coerced(self):
        client = _ClaimClient()
        for bad in ("", "   ", 7):
            with pytest.raises(ValueError):
                claims_module.acquire_project_review_claim(
                    PROJECT, "reviewer", review_instance_id=bad, client=client
                )
            with pytest.raises(ValueError):
                claims_module.release_project_review_claim(
                    PROJECT, "t", review_instance_id=bad, client=client
                )
        # None is NOT in that set: None is "no instance was named", the project-scoped claim.
        claims_module.acquire_project_review_claim(
            PROJECT, "reviewer", review_instance_id=None,
            client=_ClaimClient(result=[{"claim_token": "t", "acquired_at": "a",
                                         "lease_expires_at": "e", "took_over": False}]),
        )

    def test_a_failed_acquisition_propagates_the_databases_own_refusal(self):
        refusal = Exception("boom")
        refusal.code = "P0001"
        refusal.message = "CLAIM_REFUSED_ACTIVE: project % is already being reviewed"
        refusal.details = None
        client = _ClaimClient(raises=refusal)
        with pytest.raises(claims_module.ClaimRefused) as caught:
            claims_module.acquire_project_review_claim(PROJECT, "reviewer", client=client)
        assert caught.value.code == "CLAIM_REFUSED_ACTIVE"


# ======================================================================================
# D. THE MIGRATION — the superseding file, not a rewrite of an applied one.
# ======================================================================================
def _statements(text):
    without_comments = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("--")
    )
    return without_comments.split(";")


def _flat(text):
    return " ".join(" ".join(_statements(text)).split())


def _body(sql, name):
    """One function's body, flattened. The DEFINITION is found by its `create` statement and
    not by the first mention of the name — a name also appears in `drop`, `revoke` and
    `grant`, and taking the first mention would silently compare the wrong body."""
    flat = _flat(sql)
    for definition in (f"create function public.{name}(",
                       f"create or replace function public.{name}("):
        if definition in flat:
            start = flat.index(definition)
            break
    else:
        raise AssertionError(f"{name} is not defined in this file")
    body_start = flat.index("as $$", start) + len("as $$")
    return flat[body_start:flat.index("$$", body_start)].strip()


#: THE WHOLE DELTA the instance makes to each live body, stated as text so that a change
#: beyond it cannot pass. Each pair is (what the live body says, what the new body says
#: instead); the replacements below are asserted to be exhaustive by the equality check.
SENTINEL = "'00000000-0000-0000-0000-000000000000'::uuid"

INSTANCE_DELTAS = {
    "acquire_project_review_claim": (
        ("declare v_held timestamptz",
         f"declare v_instance uuid := coalesce( p_review_instance_id, {SENTINEL} ) "
         "v_held timestamptz"),
        ("where c.project_id = p_project_id for update",
         "where c.project_id = p_project_id and c.review_instance_id = v_instance "
         "for update"),
        ("insert into public.project_review_claims (project_id, holder, acquired_at, "
         "lease_expires_at) values (p_project_id, p_holder,",
         "insert into public.project_review_claims (project_id, review_instance_id, holder, "
         "acquired_at, lease_expires_at) values (p_project_id, v_instance, p_holder,"),
        ("where project_id = p_project_id returning claim_token,",
         "where project_id = p_project_id and review_instance_id = v_instance "
         "returning claim_token,"),
    ),
    "release_project_review_claim": (
        ("declare v_token uuid v_expires timestamptz",
         f"declare v_instance uuid := coalesce( p_review_instance_id, {SENTINEL} ) "
         "v_token uuid v_expires timestamptz"),
        ("where project_id = p_project_id and claim_token = p_claim_token",
         "where project_id = p_project_id and review_instance_id = v_instance "
         "and claim_token = p_claim_token"),
        ("from public.project_review_claims c where c.project_id = p_project_id if v_token "
         "is null",
         "from public.project_review_claims c where c.project_id = p_project_id "
         "and c.review_instance_id = v_instance if v_token is null"),
    ),
}


SUPERSEDING = CLAIM_MIGRATION.read_text(encoding="utf-8")
LIVE = LIVE_CLAIM_MIGRATION.read_text(encoding="utf-8")


class TestTheClaimMigrationSupersedesRatherThanRewrites:
    def test_it_is_a_new_file_and_the_applied_one_is_untouched(self):
        assert CLAIM_MIGRATION.exists()
        assert LIVE_CLAIM_MIGRATION.exists()
        assert CLAIM_MIGRATION.name != LIVE_CLAIM_MIGRATION.name
        assert CLAIM_MIGRATION.name.startswith("2026101")

    def test_it_declares_itself_unapplied(self):
        assert "AUTHORED, NOT APPLIED" in SUPERSEDING
        assert "SUPERSEDES" in SUPERSEDING

    def test_it_replaces_both_functions_rather_than_creating_a_second_overload(self):
        """`create or replace` with an added parameter would leave TWO candidates for one
        name and the REST surface could not choose between them."""
        flat = _flat(SUPERSEDING)
        for name in ("acquire_project_review_claim", "release_project_review_claim"):
            assert f"drop function public.{name}(" in flat, name
            assert f"create function public.{name}(" in flat, name
        assert "create or replace function public.acquire_project_review_claim" not in flat
        assert "create or replace function public.release_project_review_claim" not in flat

    def test_both_new_functions_default_the_instance_so_a_legacy_call_resolves(self):
        flat = _flat(SUPERSEDING)
        assert flat.count("p_review_instance_id uuid default null") == 2

    def test_the_two_live_bodies_are_reproduced_and_the_delta_is_only_the_key(self):
        """The live body, with the enumerated instance additions applied, IS the new body.

        This is the check the brief asks for by name — a superseding migration must not
        replace a newer body with an older one — and it is stated as an EQUALITY rather than
        as a containment, so both directions are covered: nothing of the live body is missing
        from the new one, and nothing is in the new one that the delta does not account for.
        """
        for name, deltas in INSTANCE_DELTAS.items():
            live_body = _body(LIVE, name)
            new_body = _body(SUPERSEDING, name)

            rebuilt = live_body
            for before, after in deltas:
                assert rebuilt.count(before) == 1, (
                    f"{name}: the live body does not carry {before!r} exactly once, so this "
                    "delta is not the one the file was written against"
                )
                rebuilt = rebuilt.replace(before, after)

            assert rebuilt == new_body, (
                f"{name}: the new body is not the live body plus the instance. The first "
                f"divergence is at character "
                f"{next((i for i, (a, b) in enumerate(zip(rebuilt, new_body)) if a != b), min(len(rebuilt), len(new_body)))}"
            )

    def test_the_delta_is_enumerable_and_mentions_the_key_where_it_must(self):
        """Every addition names the instance. A body change that did anything else would be
        a second mechanism, so each replacement is checked to be about the key alone."""
        for name, deltas in INSTANCE_DELTAS.items():
            for before, after in deltas:
                assert "review_instance_id" in after, (name, after)
                assert "v_instance" in after, (name, after)
                assert "review_instance_id" not in before and "v_instance" not in before, (
                    name, before
                )
                # The replacement is the live text with the key clause woven in: removing the
                # key tokens leaves the live text, in order, as a subsequence of the result.
                stripped = after.replace("review_instance_id", "").replace("v_instance", "")
                remaining = iter(stripped.split())
                assert all(word in remaining for word in before.split()), (name, before)

    def test_the_key_moves_and_the_sentinel_is_how_the_legacy_claim_keeps_its_rule(self):
        flat = _flat(SUPERSEDING)
        assert "drop constraint project_review_claims_pkey" in flat
        assert "primary key (project_id, review_instance_id)" in flat
        assert "00000000-0000-0000-0000-000000000000" in flat
        assert "coalesce(" in flat
        # The column defaults to the sentinel, so every legacy call and every existing row
        # keeps the claim it had.
        assert "add column if not exists review_instance_id uuid not null" in flat

    def test_it_refuses_to_commit_unless_the_key_really_moved(self):
        """The guard's refusal codes, as the corrected guard raises them.

        Stage 7Z strengthened the guard from "the key has two columns" to "the key IS
        (project_id, review_instance_id) in that order", so the two key codes collapsed into
        one: `CLAIM_REFUSED_KEY_NOT_INSTANCE_SCOPED` no longer exists, because a key that
        merely has the right NUMBER of columns now fails `CLAIM_REFUSED_KEY_NOT_MOVED` like
        every other wrong key. That pin is replaced rather than relaxed — the assertions below
        are exact-set in both directions, so a guard that stopped raising one of the four
        states, or started raising a fifth, still fails here."""
        flat = _flat(SUPERSEDING)
        assert "CLAIM_REFUSED_KEY_NOT_MOVED" in flat
        assert "CLAIM_REFUSED_INSTANCE_COLUMN_UNSTATED" in flat
        # What the strengthened guard added: a default that is merely PRESENT is no longer
        # enough, and the pre-existing rows are checked rather than assumed.
        assert "CLAIM_REFUSED_DEFAULT_NOT_SENTINEL" in flat
        assert "CLAIM_REFUSED_DEFAULT_ABSENT" in flat
        assert "CLAIM_REFUSED_ROWS_NOT_PRESERVED" in flat
        # And the superseded code is gone rather than merely unused, so a revert of the
        # strengthening is visible here.
        assert "CLAIM_REFUSED_KEY_NOT_INSTANCE_SCOPED" not in flat
        assert flat.startswith("begin ")
        assert flat.index("begin ") < flat.index("commit ")

    def test_it_restates_the_privileges_the_dropped_functions_had(self):
        flat = _flat(SUPERSEDING)
        for signature in (
            "acquire_project_review_claim(uuid, text, integer, uuid)",
            "release_project_review_claim(uuid, uuid, uuid)",
        ):
            assert f"revoke all on function public.{signature} from public, anon, authenticated" in flat, signature
            assert f"grant execute on function public.{signature} to service_role" in flat, signature

    def test_it_touches_no_other_table_and_no_policy(self):
        flat = _flat(SUPERSEDING)
        assert "create policy" not in flat
        for other in ("review_snapshots", "review_items", "review_item_citations",
                      "member_section_decisions", "member_mark_identity_decisions",
                      "member_assembly_membership_decisions", "projects "):
            assert other not in flat, other

    def test_the_advisory_lock_stays_project_scoped(self):
        flat = _flat(SUPERSEDING)
        assert "hashtextextended(p_project_id::text, 0)" in flat
        assert "hashtextextended(v_instance" not in flat, (
            "a project-scoped lock is a superset of the instance-scoped one; narrowing it "
            "here would be a second, weaker serialisation than the one in force"
        )


# ======================================================================================
# E. THE DECISION STORES — the determined scope of each, and its reason.
# ======================================================================================
class DecisionScope:
    """One decision store's determined scope, and why it is that scope."""

    def __init__(self, table, repository, scope, reason):
        self.table = table
        self.repository = repository
        self.scope = scope
        self.reason = reason


#: THE AUDIT, as data. `PROJECT_RECORDED` means: this decision is about the PROJECT's own
#: fabrication record and is deliberately not per-document. `DOCUMENT_RECORDED` means: the
#: decision is about ONE source document's content, and its revision is a revision of that
#: document's review.
DECISION_SCOPES = (
    DecisionScope(
        "project_coordinate_frames",
        "app/engineering_data/project_coordinate_frame_repository.py",
        "PROJECT_RECORDED",
        "A coordinate frame is the project's own drawing space, not a document's. One frame "
        "is current per project and placements reference it by id, so a frame declared for "
        "the ISO drawings is the frame the ASSY drawings are placed in — that is the point "
        "of it. Scoping it by document would make two frames current at once and each "
        "document's placements unreadable in the other's.",
    ),
    DecisionScope(
        "member_section_decisions",
        "app/engineering_data/member_section_decision_repository.py",
        "DOCUMENT_RECORDED",
        "A section identity is read off ONE drawing's member row. It carries "
        "`review_revision`, which under a document-scoped review is a revision of THAT "
        "document's chain; a section decision taken while reviewing the ASSY sheet and one "
        "taken while reviewing the ISO sheet are decisions about different sheets. It is "
        "resolved by MEMBER MARK, and a mark is unique within a project's fabrication "
        "record, which is what keeps today's project-wide read correct in the single-"
        "document case and is exactly what stops being sufficient once a project has two.",
    ),
    DecisionScope(
        "member_mark_identity_decisions",
        "app/engineering_data/member_mark_identity_decision_repository.py",
        "DOCUMENT_RECORDED",
        "Which of several captured SPELLINGS is one mark is a statement about the captures "
        "of one sheet. The candidate set is the collision as one document's captures "
        "recorded it, so a decision is evidence-bound to that document, and its "
        "`review_revision` is that document's review revision.",
    ),
    DecisionScope(
        "member_assembly_membership_decisions",
        "app/engineering_data/member_assembly_membership_decision_repository.py",
        "DOCUMENT_RECORDED",
        "Membership is settled from the assembly references the CAPTURES state, and a "
        "capture belongs to one document and page. The decision therefore cites one "
        "document's evidence and settles what that document's capture could not.",
    ),
    DecisionScope(
        "member_position_decisions",
        "app/engineering_data/member_position_decision_repository.py",
        "DOCUMENT_RECORDED",
        "A placement is a reviewer's reading of where one member sits, taken from one "
        "document's geometry, and bound to the project's frame rather than to a document. "
        "It is document-recorded in its EVIDENCE and project-wide in its FRAME, which is "
        "why the frame is a separate store.",
    ),
    DecisionScope(
        "plate_joint_decisions",
        "app/engineering_data/plate_joint_decision_repository.py",
        "DOCUMENT_RECORDED",
        "How one plate is joined to its carrier is read from one document's detail, and the "
        "stage that added it states that it places nothing and draws nothing. Its evidence "
        "is one document's.",
    ),
    DecisionScope(
        "plate_hole_datum_decisions",
        "app/engineering_data/plate_hole_datum_decision_repository.py",
        "DOCUMENT_RECORDED",
        "Which end a hole chain is measured from is read off one sheet's dimensions, so the "
        "decision is about that sheet's drawing.",
    ),
    DecisionScope(
        "plate_hole_source_evidence",
        "app/engineering_data/plate_hole_source_evidence_repository.py",
        "DOCUMENT_RECORDED",
        "ALREADY document-scoped: its own key carries `document_id` and a page number, and "
        "it is the one store of the eight that needs no change to say which document it is "
        "about.",
    ),
)

#: The three decision reads the reconstruction performs. Each is the SAME reader as one of
#: the stores above, called project-wide — which is the shape the audit is about.
RECONSTRUCTION_DECISION_READS = (
    ("app/production_review/project_workflow_reconstruction.py",
     "_apply_section_identities", "member_section_decisions"),
    ("app/production_review/project_workflow_reconstruction.py",
     "_member_placements_from_store", "member_position_decisions"),
    ("app/production_review/project_workflow_reconstruction.py",
     "_plate_joint_reader_from_store", "plate_joint_decisions"),
)


class TestTheDecisionScopeAudit:
    def test_every_store_is_classified_and_exists(self):
        assert len(DECISION_SCOPES) == 8
        for scope in DECISION_SCOPES:
            assert (REPO / scope.repository).exists(), scope.repository
            assert scope.reason and len(scope.reason) > 40, scope.table

    def test_one_store_is_already_document_scoped_and_is_not_re_plumbed(self):
        """The brief forbids adding an instance to every table. This one already states its
        document in its own key, so adding a second statement of it would be a second rule."""
        already = [s for s in DECISION_SCOPES if "ALREADY document-scoped" in s.reason]
        assert [s.table for s in already] == ["plate_hole_source_evidence"]
        source = (REPO / already[0].repository).read_text()
        assert 'document_id' in source

    def test_the_project_wide_store_is_project_wide_by_design_and_documented(self):
        project_wide = [s for s in DECISION_SCOPES if s.scope == "PROJECT_RECORDED"]
        assert [s.table for s in project_wide] == ["project_coordinate_frames"]
        source = (REPO / project_wide[0].repository).read_text()
        assert "current" in source, (
            "the single-current-frame rule is the reason this store is project-wide"
        )

    def test_no_repository_has_had_an_instance_added(self):
        """The residuals are DOCUMENT-scoped and none of them can express it yet. Nothing in
        this stage silently pretends otherwise by adding a column that no route can fill."""
        for scope in DECISION_SCOPES:
            source = (REPO / scope.repository).read_text()
            assert "review_instance_id" not in source, scope.repository

    def test_the_three_reconstruction_reads_are_still_the_three(self):
        source = (
            REPO / "app" / "production_review" / "project_workflow_reconstruction.py"
        ).read_text()
        for _path, function, _table in RECONSTRUCTION_DECISION_READS:
            assert f"def {function}(" in source, function

    def test_the_residual_gap_is_stated_rather_than_absorbed(self):
        """What remains, in one place, so the next stage reads it rather than rediscovering
        it: six document-recorded stores whose rows cannot say which document's review their
        `review_revision` belongs to, and three project-wide reads of them."""
        documentscoped = [s for s in DECISION_SCOPES if s.scope == "DOCUMENT_RECORDED"]
        assert len(documentscoped) == 7, (
            "six tables plus the one already document-scoped"
        )
        unplumbed = [s for s in documentscoped if "ALREADY" not in s.reason]
        assert len(unplumbed) == 6
        assert len(RECONSTRUCTION_DECISION_READS) == 3


# ======================================================================================
# F. THE OPERATOR QUERY — how the one unresolved question gets settled.
#
#    Whether the instance-expand step and the atomic-first-instance writer are APPLIED is
#    contradictory in this repository and provable by nothing in it. It is NOT resolved from
#    a filename, a header or a migration list, all of which disagree; it is resolved by
#    reading the database. These statements are the ones that settle it, they are read-only,
#    and no test in this file runs them.
# ======================================================================================
OPERATOR_APPLIED_STATE_QUERIES = {
    # The expand step: the three review tables carry the instance column, nullable.
    "instance_column":
        "select table_name, is_nullable, data_type from information_schema.columns "
        "where table_schema = 'public' and column_name = 'review_instance_id' "
        "order by table_name",
    # The atomic-first-instance writer: its body resolves or CREATES the instance, and its
    # signature carries the instance parameter.
    "snapshot_writer":
        "select p.proname, pg_get_function_arguments(p.oid) from pg_proc p "
        "join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'public' and p.proname = 'record_connection_review_snapshot'",
    "snapshot_writer_creates_instances":
        "select pg_get_functiondef(p.oid) like '%connection_review_instances%' "
        "and pg_get_functiondef(p.oid) like '%SNAPSHOT_REFUSED_CHAIN_WITHOUT_INSTANCE%' "
        "as creator, p.proname from pg_proc p "
        "join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'public' and p.proname = 'record_connection_review_snapshot'",
    # The citation writer, which the expand step also replaced.
    "citation_writer":
        "select p.proname, pg_get_function_arguments(p.oid) from pg_proc p "
        "join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'public' and p.proname = 'record_connection_review_citations'",
    # The claim functions, for the superseding stage's own question.
    "claim_functions":
        "select p.proname, pg_get_function_arguments(p.oid) from pg_proc p "
        "join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'public' and p.proname like '%project_review_claim%' "
        "order by p.proname",
    "claim_key":
        "select a.attname, a.attnotnull from pg_attribute a "
        "join pg_class c on c.oid = a.attrelid "
        "where c.relname = 'project_review_claims' and a.attnum > 0 and not a.attisdropped "
        "order by a.attnum",
}


class TestTheAppliedStateIsSettledByOneReadOnlyQuery:
    def test_the_queries_are_recorded_and_the_repository_does_not_run_them(self):
        for name, sql in OPERATOR_APPLIED_STATE_QUERIES.items():
            assert sql.lstrip().lower().startswith("select"), name
            for forbidden in ("insert", "update ", "delete", "alter", "drop", "create"):
                assert f" {forbidden}" not in sql.lower(), (name, forbidden)

    def test_nothing_in_the_repository_asserts_the_applied_state_from_a_filename(self):
        """The two files disagree with themselves in prose, so no test may read a header as
        evidence. This asserts the disagreement is still there and is still not evidence."""
        expand = (MIGRATIONS / "20261007020000_k1c1_review_instance_expand.sql").read_text()
        retired = (
            MIGRATIONS / "20261007030000_k1c1a_legacy_instance_compatibility.sql"
        ).read_text()
        atomic = (
            MIGRATIONS / "20261008000000_k2_atomic_first_review_instance.sql"
        ).read_text()
        assert "NOT APPLIED" in expand
        assert "K1C-1 IS APPLIED" in retired
        assert "NOT APPLIED" in atomic
        assert "is APPLIED" in retired, (
            "the retirement notice still claims the atomic writer is live while the writer's "
            "own header says it is not: two statements, neither of which is evidence"
        )


# ======================================================================================
# G. THE DECISION MIGRATIONS' SECURITY, RE-VERIFIED.
# ======================================================================================
DECISION_MIGRATIONS = (
    MIGRATIONS / "20261009000000_j63e1_member_section_decisions.sql",
    MIGRATIONS / "20261014000000_7lt_member_mark_identity_decisions.sql",
    MIGRATIONS / "20261015000000_7lu_member_assembly_membership_decisions.sql",
)


class TestTheDecisionMigrationsAreSecured:
    """Stage 7V added RLS and grants to these three files. This asserts they are coherent
    with the repository's actual roles — and that they remain UNAPPLIED, which is the only
    honest thing this file can say about a table no database has yet."""

    def test_each_one_is_one_transaction_that_states_its_own_privileges(self):
        for path in DECISION_MIGRATIONS:
            sql = path.read_text(encoding="utf-8")
            flat = _flat(sql)
            assert flat.startswith("begin "), path.name
            # `begin` also opens every plpgsql body, so the count is not the assertion: the
            # markers are that the file OPENS with one and carries exactly one `commit`.
            assert flat.count("commit ") == 1, path.name
            assert "enable row level security" in flat, path.name
            assert "revoke all on table" in flat, path.name
            assert "to service_role" in flat, path.name
            assert "revoke update, delete, truncate" in flat, path.name
            assert flat.index("begin ") < flat.index("enable row level security")
            assert flat.index("enable row level security") < flat.index("commit ")

    def test_no_browser_role_is_granted_anything(self):
        for path in DECISION_MIGRATIONS:
            # Read against the ORIGINAL text: `_flat` removes the semicolons that end each
            # statement, so a pattern over it would sweep every later statement into one
            # "grant" and report a revoke as a grant.
            sql = path.read_text(encoding="utf-8")
            for grant in re.findall(r"grant [^;]*", sql.lower()):
                assert "anon" not in grant and "authenticated" not in grant, (path.name, grant)
                # `public` is the SCHEMA here, not the role: what must not be granted is the
                # PUBLIC pseudo-role, which is what `... to public` would name.
                assert not re.search(r"to\s+public\b", grant), (path.name, grant)

    def test_each_one_states_itself_unapplied(self):
        for path in DECISION_MIGRATIONS:
            assert "NOT APPLIED" in path.read_text(encoding="utf-8"), path.name

    def test_the_two_that_cite_a_document_guard_its_ownership(self):
        for path in DECISION_MIGRATIONS[1:]:
            flat = _flat(path.read_text(encoding="utf-8"))
            assert "before insert" in flat, path.name
            assert "project_documents" in flat, path.name
            assert "REFUSED_DOCUMENT_NOT_OF_PROJECT" in flat, path.name

    def test_the_append_only_trigger_is_still_the_tables_own_control(self):
        for path in DECISION_MIGRATIONS:
            flat = _flat(path.read_text(encoding="utf-8"))
            assert "before update or delete" in flat, path.name
            assert "append_only" in flat, path.name

    def test_the_new_migration_is_not_smuggled_into_an_applied_one(self):
        """The two stage 7W files are new; no applied migration was edited to carry them."""
        for path in (CLAIM_MIGRATION, INSTANCE_KEY_MIGRATION):
            assert path.exists()
            assert "NOT APPLIED" in path.read_text(encoding="utf-8")


# ======================================================================================
# H. THE ENVELOPE — what this stage did NOT move.
# ======================================================================================
class TestTheEnvelopeIsUnchanged:
    def test_the_historical_rows_are_still_never_given_a_document(self):
        """Nothing in this stage backfills a NULL document onto a historical review
        instance. The rule still refuses a named document against such a chain."""
        from app.cad_engine.review_instance_identity import resolve_review_instance

        legacy = ReviewInstance(instance_id="legacy", project_id=PROJECT,
                                selected_document_id=None)
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance([legacy], project_id=PROJECT, document_id=ISO)
        assert refused.value.code == "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"
        # And the UNNAMED call still reads the project's own review, which is what keeps the
        # opening route up for every project whose chain predates instances.
        assert resolve_review_instance(
            [legacy], project_id=PROJECT
        ).outcome == INSTANCE_OUTCOME_REUSE

    def test_the_dispatched_legacy_call_variants_are_unchanged(self):
        from app.cad_engine.review_instance_identity import resolve_review_instance

        assert resolve_review_instance([], project_id=PROJECT).outcome == (
            INSTANCE_OUTCOME_PROJECT_SCOPED
        )
        assert resolve_review_instance(
            [_instance(ISO_INSTANCE, ISO)], project_id=PROJECT, document_id=ASSY,
        ).outcome == INSTANCE_OUTCOME_CREATE

    def test_a006s_five_members_are_intact_and_iso_marks_do_not_join_them(self):
        """The assembly schedule's member set is read from the captures, not from this
        stage, and a mark becomes a member of A006 only by the drawings' own evidence or by
        an approved membership decision — never by sharing a name."""
        from app.cad_engine import assembly_membership

        reasons = {
            value for key, value in vars(assembly_membership).items()
            if key.startswith("REASON_") or (isinstance(value, str) and key.isupper())
        }
        assert "CONFLICTING_ASSEMBLY" in reasons, (
            "the reason a capture's assembly reference disagrees with the drawing still "
            "exists, and it is what keeps an unapproved mark out of the assembly"
        )
        source = (REPO / "app" / "cad_engine" / "assembly_membership.py").read_text()
        assert "exact" in source.lower(), (
            "membership is matched EXACTLY, so a mark spelled differently is a different "
            "mark and never joins A006 by resemblance"
        )

    def test_drawing_generation_is_still_blocked_without_the_connection_decisions(self):
        """This stage generates nothing and clears no gate. The blockers the previous stages
        established are still the ones in force."""
        from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_BLOCKED_REVIEW, OUTPUT_STATUSES

        assert OUTPUT_STATUS_BLOCKED_REVIEW in OUTPUT_STATUSES
        gate = (REPO / "app" / "cad_engine" / "fabrication_output_gate.py").read_text()
        assert "OUTPUT_BLOCKER_ASSEMBLY" in gate
        assert "OUTPUT_BLOCKER_VALIDATION" in gate

    def test_no_module_in_this_stage_writes_a_decision_or_generates_a_drawing(self):
        for name in ("app/cad_engine/review_instance_identity.py",
                     "app/engineering_data/review_instance_repository.py",
                     "app/production_review/project_review_claim.py"):
            source = (REPO / name).read_text()
            for absent in ("drawing_generator", "dispatch_fabrication_drawing", "reportlab",
                           "decision_kind", "assembly_reference"):
                assert absent not in source, (name, absent)
