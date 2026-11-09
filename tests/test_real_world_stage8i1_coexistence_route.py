"""STAGE 8I.1 — THE REAL OPENING ROUTE, THROUGH THE COEXISTENCE ENFORCEMENT.

WHY THIS FILE EXISTS
====================
Stage 8I proved the outcome mapping by calling the handler directly. That is not the same claim
as "the route behaves this way": the mapping could be right and the route could still refuse
something else first, map a refusal to the wrong status, or shape the body differently. This file
drives `POST /production/review/{project_id}/open` through `fastapi.testclient.TestClient` — the
REAL route, the REAL application — and reads the status and body a caller would see.

THE GUARDS ARE ARMED BEFORE ANYTHING ELSE
=========================================
`deny_live_clients` points the shared service-role client at a refusal and `deny_live_io` refuses
every socket, and BOTH ARE INSTALLED FIRST. `monkeypatch` applies in call order, so the doubles
below win where they are installed — and anything they do NOT cover refuses by name instead of
reaching a server. That ordering is the whole reason this file is safe to run, and the last test
here asserts it from the source rather than trusting it.

OFFLINE
=======
Synthetic configuration is expected in the environment (a placeholder URL and JWT-shaped
non-secret), so `app.config` imports without touching `.env`. No test here opens a connection:
the only client in play is the double, and the socket guard is armed on top of it.
"""
from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.cad_engine.connection_review_snapshot import ReviewSnapshot
from app.cad_engine.review_instance_identity import ReviewInstance
from app.production_review_opening import BASELINE_REVISION
from tests import production_review_auth as auth
from tests.test_real_world_stage8i_coexistence_enforcement import (
    DECISION_TABLE,
    DOCUMENT,
    LEGACY,
    OTHER_DOCUMENT,
    OTHER_LEGACY,
    OTHER_PROJECT,
    PROJECT,
    _Client,
    _Rows,
    _decision_row,
    _legacy_row,
)

OWNER = "reviewer-1"
OTHER_OWNER = "reviewer-2"
ROUTE = f"/production/review/{PROJECT}/open"

#: Stage 8I.6 — the instance the registry double reports it created, and the document the
#: local fixture drawing names. Both are FIXTURE choices, not claims about any stored row.
INSTANCE_ID = "00000000-0000-4000-8000-0000000010a1"
FIXTURE_DOCUMENT = "document-selby-8i6"

# ======================================================================================
# THE DOUBLES THE ROUTE NEEDS, INSTALLED AFTER THE GUARDS.
# ======================================================================================
class _ProjectsQuery:
    """The HTTP layer's `projects` read: `select().eq().single().execute()` → the row."""

    def __init__(self, rows):
        self._rows, self._filters = rows, []

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def single(self):
        return self

    def execute(self):
        matching = [r for r in self._rows if all(r.get(c) == v for c, v in self._filters)]
        return _Rows(matching[0] if matching else None)


class _ProjectsClient:
    """Answers the project read and REFUSES every other table, so a read the fixture did not
    intend fails loudly rather than being answered from somewhere else."""

    def __init__(self, rows):
        self.rows, self.tables_read = list(rows), []

    def table(self, name):
        self.tables_read.append(name)
        assert name == "projects", f"the HTTP layer read {name!r}"
        return _ProjectsQuery(self.rows)


def _project_row(project_id=PROJECT, owner=OWNER):
    return {"id": project_id, "user_id": owner, "status": "review"}


def _install(monkeypatch, *, instances=(), decisions=(), absent=(), projects=None):
    """Arm the guards, then install the doubles. Order is load-bearing."""
    import app.engineering_data.repository as repository
    import app.supabase_client as source

    production = types.SimpleNamespace(main=main, repository=repository)

    # 1. THE GUARDS.
    auth.deny_live_clients(monkeypatch, production)
    auth.deny_live_io(monkeypatch)

    # 2. THE DOUBLES. Installed afterwards, so each one wins where it applies.
    tables = _Client(instances=instances, decisions=decisions, absent=absent)
    monkeypatch.setattr(source, "supabase", tables)
    # The repository's own import-time binding, which `deny_live_clients` pointed at the
    # refusal. Overriding it here means a repository read is ANSWERED by the double rather
    # than refused — and any table the double does not model answers "no rows", which is what
    # an empty project looks like.
    monkeypatch.setattr(repository, "supabase", tables)
    project_client = _ProjectsClient(projects or [_project_row()])
    monkeypatch.setattr(main, "supabase", project_client)

    tokens = auth.install(monkeypatch, production)
    return tables, tokens, project_client


def _open(monkeypatch, *, document_id=DOCUMENT, owner=OWNER, **install):
    tables, tokens, _ = _install(monkeypatch, **install)
    client = TestClient(main.app, headers=tokens.headers(owner))
    return client.post(ROUTE, json={"document_id": document_id}), tables


def _refusal(response):
    return response.json().get("detail", {}).get("refusal")


# ======================================================================================
# THE REFUSALS, AS A CLIENT SEES THEM.
# ======================================================================================
def test_no_decision_is_refused_by_the_route_with_the_identity_code(monkeypatch):
    """No decision is not authority, and the route says so with the identity rule's own code
    and the project-state status."""
    response, _ = _open(monkeypatch, instances=[_legacy_row()])
    assert response.status_code == 409, response.text
    assert _refusal(response) == "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"
    assert response.json()["detail"]["reason"]


def test_a_same_decision_is_refused_by_the_route_with_the_same_code(monkeypatch):
    """A human decided this document belongs to the legacy chain's identity: the refusal the
    route already gave is the refusal it still gives."""
    response, _ = _open(
        monkeypatch,
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SAME")],
    )
    assert response.status_code == 409, response.text
    assert _refusal(response) == "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"


def test_an_ambiguous_legacy_identity_is_refused_by_name(monkeypatch):
    """Two unstated rows: the route refuses without guessing which is the legacy chain, and it
    says which state it met."""
    response, _ = _open(
        monkeypatch,
        instances=[_legacy_row(LEGACY), _legacy_row(OTHER_LEGACY)],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE")],
    )
    assert response.status_code == 409, response.text
    assert _refusal(response) == "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY"


def test_an_absent_decision_store_fails_closed_with_the_deployment_status(monkeypatch):
    """The decision store is not in this deployment. That is the registry's own unavailable
    state — 503, never a 409 that would read as "the project holds no decision"."""
    response, _ = _open(
        monkeypatch, instances=[_legacy_row()], absent=[DECISION_TABLE],
    )
    assert response.status_code == 503, response.text
    assert _refusal(response) == "REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE"


def test_a_malformed_history_is_refused_by_name_and_not_left_to_raise(monkeypatch):
    """Two rows claiming one decision id: the history cannot be read, and the route answers
    with a stated refusal rather than letting a domain exception escape as an unhandled 500."""
    response, _ = _open(
        monkeypatch,
        instances=[_legacy_row()],
        decisions=[
            _decision_row(decision_id="dec-1", kind="RESOLVED_SEPARATE"),
            _decision_row(decision_id="dec-1", kind="RESOLVED_SAME"),
        ],
    )
    assert response.status_code == 500, response.text
    assert _refusal(response) == "OPENING_REFUSED_COEXISTENCE_UNREADABLE"
    assert "COEXISTENCE_REFUSED_" in response.json()["detail"]["reason"]


# ======================================================================================
# A DECISION GRANTS NOTHING OUTSIDE ITS OWN PAIR.
# ======================================================================================
@pytest.mark.parametrize(
    "override",
    [
        {"document_id": OTHER_DOCUMENT},
        {"legacy_instance_id": OTHER_LEGACY},
        {"project_id": OTHER_PROJECT},
    ],
    ids=["another document", "another legacy instance", "another project"],
)
def test_a_decision_for_another_pair_grants_nothing_here(monkeypatch, override):
    """The route is asked about THIS project and THIS document. A decision recorded for any
    other pair must not authorise it — otherwise one reviewer's decision would open another
    project's review."""
    response, _ = _open(
        monkeypatch,
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE", **override)],
    )
    assert response.status_code == 409, response.text
    assert _refusal(response) == "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"


# ======================================================================================
# THE ONE CASE THAT GETS PAST THE ENFORCEMENT.
# ======================================================================================
def test_a_separate_decision_carries_the_route_past_the_enforcement(monkeypatch):
    """`RESOLVED_SEPARATE` authorises a chain of the document's own, so the identity refusal is
    NOT what stops this request: the route continues into the existing opening path.

    It is stopped by this file's own socket guard instead. **That the guard fires IS the
    proof** — against these empty doubles the pipeline reaches for a real connection, and it
    could only have got that far because the enforcement let it through. Had the identity
    refusal stood, no attempt would have been made at all.

    The boundary of what this proves is stated rather than glossed: a fully SUCCESSFUL open is
    not reproduced offline. It needs the entire reconstruction and recording path doubled,
    which is what the production-fixture harness does and what this stage may not run.
    """
    with pytest.raises(auth.NetworkAccessAttempted):
        _open(
            monkeypatch,
            instances=[_legacy_row()],
            decisions=[_decision_row(kind="RESOLVED_SEPARATE")],
        )


# ======================================================================================
# THE ORDERING THAT MAKES THE ABOVE SAFE, ASSERTED RATHER THAN TRUSTED.
# ======================================================================================
def test_the_guards_are_armed_before_any_double_is_installed():
    import inspect as _inspect

    from tests import test_real_world_stage8i1_coexistence_route as this

    source = _inspect.getsource(this._install)
    assert source.index("deny_live_clients") < source.index('setattr(source, "supabase"'), (
        "a double is installed before the live-client guard is armed"
    )
    assert source.index("deny_live_io") < source.index('setattr(source, "supabase"')


# ======================================================================================
# STAGE 8I.6 — THE COMPLETE SUCCESSFUL OPENING, THROUGH THE REAL ROUTE.
#
# Real: authentication, the route, `open_project_review`, identity resolution, the coexistence
# enforcement, `resume_project_workflow` and the reconstruction. Doubled: the steel-sections
# CATALOGUE (J24A's own stub), the producer's reads (J24A's own Selby fixture over the closed
# `ALLOWED_READS` set), the registry's write and the review store's four calls.
#
# THE ONE FIXTURE REPAIR (Stage 8I.6.2's blueprint): the reconstruction associates a document
# with a drawing through `drawings.document_id` (repository.py:591, reconstruction:491). The
# Selby fixture's drawing row carries no such field, so the LOCAL instance's row gains one and
# `selected_drawing_id_for_document` (which the fixture returns from `_selected_drawing_id`,
# default None — j24a:265,273) is pointed at the fixture's own drawing.
# ======================================================================================
def _install_successful_open(monkeypatch, *, decisions):
    """Arm the guards, then double persistence and the catalogue. Order is load-bearing."""
    import app.engineering_data.connection_review_repository as reviews
    import app.engineering_data.repository as repository
    import app.engineering_data.review_instance_repository as registry
    import app.production_connection_review as workflow_review
    import app.production_review_opening as opening

    from tests import test_real_world_j24a_revision_zero_producer as j24a
    from tests import test_real_world_j25_connection_review_surface as j25

    # 1. THE GUARDS, THEN THE CLIENT DOUBLES (Stage 8I.1's own installer).
    tables, tokens, _ = _install(
        monkeypatch,
        instances=[_legacy_row(project_id=j25.SELBY_PROJECT)],
        decisions=decisions,
        projects=[_project_row(j25.SELBY_PROJECT, j25.SELBY_OWNER)],
    )

    log: list[tuple] = []

    # 2. THE SECTION CATALOGUE — the boundary Stage 8I.2 traced to section_matcher.py:350.
    matcher = j24a._StubMatcher()
    monkeypatch.setattr(opening, "section_matcher_for_review", lambda: matcher)
    monkeypatch.setattr(workflow_review, "section_matcher_for_review", lambda: matcher)

    # 3. THE GENUINE SELBY FIXTURE, with its local drawing row given the document it names.
    producer = j24a._selby_store()
    producer._drawings[0]["document_id"] = FIXTURE_DOCUMENT
    producer._selected_drawing_id = j24a.SELBY_DRAWING
    for name in j24a.ALLOWED_READS:
        monkeypatch.setattr(repository, name, getattr(producer, name))

    # 4. THE REGISTRY'S WRITE BOUNDARY. `resolve_for_document` is NOT doubled.
    created: list = []

    def ensure_instance_for_document(project_id, document_id, *, evidence_run_ids=(), client=None):
        log.append(("ensure_instance_for_document", project_id, document_id, tuple(evidence_run_ids)))
        instance = ReviewInstance(
            instance_id=INSTANCE_ID, project_id=project_id, selected_document_id=document_id,
            evidence_run_ids=tuple(evidence_run_ids),
        )
        created.append(instance)
        return instance

    monkeypatch.setattr(registry, "ensure_instance_for_document", ensure_instance_for_document)

    # 5. THE REVIEW STORE'S FOUR CALLS, against genuine ReviewSnapshot objects.
    recorded: list = []

    def latest_recorded_revision(project_id, *, review_instance_id=None, client=None):
        log.append(("latest_recorded_revision", project_id))
        return recorded[-1].review_revision if recorded else None

    def record_project_review(binding, workflow, *, evidence_rows, evidence_run_ids=(),
                              review_instance_id=None, durable_references=None,
                              client=None):
        log.append(("record_project_review", binding, workflow, tuple(evidence_run_ids),
                    review_instance_id))
        snapshot = ReviewSnapshot(
            project_id=j25.SELBY_PROJECT, review_revision=BASELINE_REVISION,
            project_status="REVIEW", evidence_identity={},
            evidence_run_ids=tuple(evidence_run_ids), items=(),
        )
        recorded.append(snapshot)
        return snapshot

    def project_evidence_rows(project_id, *, repository=None):
        log.append(("project_evidence_rows", project_id))
        return {}

    def load_review_snapshot(project_id, review_revision, *, review_instance_id=None, client=None):
        log.append(("load_review_snapshot", project_id, review_revision))
        for snapshot in recorded:
            if snapshot.review_revision == review_revision:
                return snapshot
        return None

    monkeypatch.setattr(reviews, "latest_recorded_revision", latest_recorded_revision)
    monkeypatch.setattr(reviews, "record_project_review", record_project_review)
    monkeypatch.setattr(reviews, "project_evidence_rows", project_evidence_rows)
    monkeypatch.setattr(reviews, "load_review_snapshot", load_review_snapshot)

    return tokens, log, created, recorded


def test_a_separate_decision_opens_the_review_through_the_real_route(monkeypatch):
    """A recorded `RESOLVED_SEPARATE` decision lets the real authenticated route open the
    project's review, and the revision really is recorded and read back."""
    from tests import test_real_world_j25_connection_review_surface as j25

    tokens, log, created, recorded = _install_successful_open(
        monkeypatch,
        decisions=[_decision_row(kind="RESOLVED_SEPARATE", project_id=j25.SELBY_PROJECT,
                                 document_id=FIXTURE_DOCUMENT)],
    )
    response = TestClient(main.app, headers=tokens.headers(j25.SELBY_OWNER)).post(
        f"/production/review/{j25.SELBY_PROJECT}/open", json={"document_id": FIXTURE_DOCUMENT},
    )

    # (1) and (2) — the HTTP contract, from `ProductionReviewOpening.to_response`.
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == j25.SELBY_PROJECT
    assert body["review_revision"] == BASELINE_REVISION
    assert body["recorded_now"] is True, body
    assert body["review_state"]

    names = [entry[0] for entry in log]

    # (4) — the registry's write boundary, with the document and the reconstruction's runs.
    ensure = [entry for entry in log if entry[0] == "ensure_instance_for_document"]
    assert len(ensure) == 1, names
    assert ensure[0][1] == j25.SELBY_PROJECT and ensure[0][2] == FIXTURE_DOCUMENT
    assert ensure[0][3], "the instance was created with no evidence-run ids from the workflow"
    assert created and created[0].selected_document_id == FIXTURE_DOCUMENT

    # (5) — the recording boundary: the binding, the GENUINE reconstructed workflow, the runs
    # and the instance this open just created.
    record = [entry for entry in log if entry[0] == "record_project_review"]
    assert len(record) == 1, names
    _, binding, workflow, run_ids, instance_id = record[0]
    assert binding.project_id == j25.SELBY_PROJECT
    assert type(workflow).__name__ == "ProjectWorkflowState", (
        "the recorded workflow is not the reconstruction's own state"
    )
    assert run_ids, "no evidence-run ids reached the recording"
    assert instance_id == INSTANCE_ID, "the revision was not recorded against the new instance"

    # (6) — the revision is recorded and read back as a genuine ReviewSnapshot.
    assert [entry for entry in log if entry[0] == "load_review_snapshot"], names
    assert recorded and recorded[0].review_revision == BASELINE_REVISION
    assert isinstance(recorded[0], ReviewSnapshot)

    # (7) and (8) — nothing else was asked of persistence.
    assert set(names) == {
        "latest_recorded_revision", "ensure_instance_for_document", "record_project_review",
        "project_evidence_rows", "load_review_snapshot",
    }, names
