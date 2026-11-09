"""STAGE 8I — THE UNSTATED-PICTURE REFUSAL, ANSWERED BY A RECORDED HUMAN DECISION.

WHAT THIS FILE IS FOR
=====================
`resolve_review_instance` refuses a document named against a project holding an instance whose
own row does not say which picture it is, and it is right to: whether one of those chains IS this
document's picture is what its row does not say, and nothing in the record settles it. A human
decision does, and `review_instance_coexistence_decisions` is where one is written down.

`production_review_opening._resolution_with_a_stated_coexistence_decision` reads that decision at
exactly that refusal. This file pins every outcome it can produce — including the ones that must
NOT open a review — and the states in which it must refuse rather than guess.

REAL DOMAIN CODE, FAKE TRANSPORT
================================
Nothing here is monkeypatched. The decision is read by the REAL
`effective_decision_for_pair`, over the REAL `decisions_for_pair`, against a client double that
answers the postgrest calls those functions make and FILTERS by `.eq` exactly as the server
would. So "a decision for another document does not authorise" is proved against real filtering
rather than asserted about a stub.

OFFLINE, AND PROVEN SO
======================
The file imports the application modules and nothing that could open a connection, and no test in
it reaches the network or a database: the only client in play is the double below. It is safe to
run with no configuration at all.
"""
from __future__ import annotations

import inspect

import pytest

from app.cad_engine.review_instance_identity import (
    INSTANCE_OUTCOME_CREATE,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
    ReviewInstanceRefused,
)
from app.production_review_opening import (
    OPENING_REFUSED_COEXISTENCE_UNREADABLE,
    OpeningRefused,
    _resolution_with_a_stated_coexistence_decision,
)

PROJECT = "00000000-0000-4000-8000-000000000001"
OTHER_PROJECT = "00000000-0000-4000-8000-000000000002"
LEGACY = "00000000-0000-4000-8000-0000000000e1"
OTHER_LEGACY = "00000000-0000-4000-8000-0000000000e2"
DOCUMENT = "00000000-0000-4000-8000-0000000000d1"
OTHER_DOCUMENT = "00000000-0000-4000-8000-0000000000d2"

INSTANCE_TABLE = "connection_review_instances"
DECISION_TABLE = "review_instance_coexistence_decisions"


# ======================================================================================
# THE TRANSPORT DOUBLE. It filters, so the pair really is what selects a decision.
# ======================================================================================
class _Absent(Exception):
    """The client's own 'this table is not in the schema cache' shape."""

    code = "PGRST205"

    def __init__(self) -> None:
        super().__init__("Could not find the table in the schema cache")
        self.message = "Could not find the table in the schema cache"


class _Rows:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, rows, absent):
        self._rows, self._absent, self._filters = rows, absent, []

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def order(self, *args, **kwargs):
        return self

    def execute(self):
        if self._absent:
            raise _Absent()
        return _Rows([r for r in self._rows if all(r.get(c) == v for c, v in self._filters)])


class _Client:
    """A postgrest surface holding only the two tables this path reads."""

    def __init__(self, instances=(), decisions=(), absent=()):
        self._tables = {INSTANCE_TABLE: list(instances), DECISION_TABLE: list(decisions)}
        self._absent = set(absent)

    def table(self, name):
        return _Query(self._tables.get(name, []), name in self._absent)


def _legacy_row(instance_id=LEGACY, project_id=PROJECT):
    """One historical instance: its own row states no document."""
    return {
        "id": instance_id, "project_id": project_id,
        "selected_document_id": None, "evidence_run_ids": [],
    }


def _decision_row(
    decision_id="dec-1", kind="RESOLVED_SEPARATE", *, project_id=PROJECT,
    legacy_instance_id=LEGACY, document_id=DOCUMENT, supersedes_id=None,
):
    return {
        "id": decision_id, "project_id": project_id,
        "legacy_instance_id": legacy_instance_id, "document_id": document_id,
        "decision_kind": kind, "rationale": "because", "reviewer": "reviewer-1",
        "recorded_at": "2026-01-01T00:00:00+00:00", "supersedes_id": supersedes_id,
    }


def _refused(code=REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE, statement="the picture is not stated"):
    return ReviewInstanceRefused(code, statement)


def _resolve(client, *, project_id=PROJECT, document_id=DOCUMENT, refused=None):
    return _resolution_with_a_stated_coexistence_decision(
        refused or _refused(), project_id=project_id, document_id=document_id, client=client,
    )


# ======================================================================================
# THE OUTCOMES THAT MUST NOT OPEN A REVIEW.
# ======================================================================================
def test_no_decision_leaves_the_identity_refusal_exactly_as_it_was():
    """No decision is NOT authority. The refusal stands, byte for byte."""
    client = _Client(instances=[_legacy_row()])
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original, "the refusal was replaced rather than re-raised"


def test_a_same_decision_leaves_the_identity_refusal_exactly_as_it_was():
    """A human decided this document belongs to the legacy chain's identity, so it has no
    chain of its own: the refusal stands, unchanged."""
    client = _Client(
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SAME")],
    )
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original


def test_an_ambiguous_legacy_identity_refuses_without_consulting_a_pair():
    """TWO unstated instances: which is the legacy chain is not stated, so no pair exists to
    consult, and a decision recorded against either would be a guess at which was meant."""
    client = _Client(
        instances=[_legacy_row(LEGACY), _legacy_row(OTHER_LEGACY)],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE")],
    )
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client)
    assert caught.value.code == "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY"


def test_an_absent_registry_is_the_store_unavailable_state():
    """The registry cannot be read, so nothing was asked of the project — 503, never
    'the project holds no legacy chain'."""
    client = _Client(absent=[INSTANCE_TABLE])
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client)
    assert caught.value.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE


def test_an_absent_coexistence_store_is_also_the_store_unavailable_state():
    """The decision store is not in this deployment. Reading that as 'no decision is recorded'
    would silently fall back to the refusal a human had already overridden, so it is told with
    the unavailable code instead."""
    client = _Client(instances=[_legacy_row()], absent=[DECISION_TABLE])
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client)
    assert caught.value.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE


def test_a_malformed_history_fails_closed_and_is_named():
    """A damaged record is not permission, and it is not this module's to repair.

    Two rows claiming one decision id is the duplicate-id state: no decision is read out of the
    history, and the opening is refused explicitly rather than left to surface as an uncaught
    domain exception."""
    client = _Client(
        instances=[_legacy_row()],
        decisions=[
            _decision_row(decision_id="dec-1", kind="RESOLVED_SEPARATE"),
            _decision_row(decision_id="dec-1", kind="RESOLVED_SAME"),
        ],
    )
    with pytest.raises(OpeningRefused) as caught:
        _resolve(client)
    assert caught.value.code == OPENING_REFUSED_COEXISTENCE_UNREADABLE
    assert "COEXISTENCE_REFUSED_" in caught.value.statement, (
        "the refusal does not say which damaged state was met"
    )


# ======================================================================================
# THE ONE OUTCOME THAT OPENS A REVIEW.
# ======================================================================================
def test_a_separate_decision_authorises_the_create_outcome():
    """A human decided this document's review may exist BESIDE the legacy chain. That is the
    CREATE outcome the rule would have returned had the unstated instance not been there, and
    it names the project and the document this request was about."""
    client = _Client(
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE")],
    )
    resolution = _resolve(client)
    assert resolution.outcome == INSTANCE_OUTCOME_CREATE
    assert resolution.project_id == PROJECT
    assert resolution.document_id == DOCUMENT


# ======================================================================================
# THE PAIR IS THE WHOLE OF THE AUTHORITY.
# ======================================================================================
def test_a_decision_for_another_document_does_not_authorise_this_one():
    """The commonest way to get this wrong: reading the project's decisions and treating any of
    them as permission. The pair filters, so a decision about ANOTHER document authorises
    nothing here."""
    client = _Client(
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE", document_id=OTHER_DOCUMENT)],
    )
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original


def test_a_decision_for_another_legacy_instance_does_not_authorise_this_one():
    client = _Client(
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE", legacy_instance_id=OTHER_LEGACY)],
    )
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original


def test_a_decision_for_another_project_does_not_authorise_this_one():
    client = _Client(
        instances=[_legacy_row()],
        decisions=[_decision_row(kind="RESOLVED_SEPARATE", project_id=OTHER_PROJECT)],
    )
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original


# ======================================================================================
# NO-LEGACY AND OTHER REFUSALS: NOTHING MOVES.
# ======================================================================================
def test_another_refusal_code_is_untouched():
    """The handler answers ONE refusal. Every other state the rule refuses — including the
    ambiguous project — is re-raised without reading the decision store at all."""
    client = _Client(absent=[DECISION_TABLE], instances=[_legacy_row()])
    original = _refused(REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT, "which picture is not stated")
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, refused=original)
    assert caught.value is original


def test_a_refusal_naming_no_document_is_untouched():
    """No document means no pair, so there is nothing a decision could answer."""
    client = _Client(instances=[_legacy_row()])
    original = _refused()
    with pytest.raises(ReviewInstanceRefused) as caught:
        _resolve(client, document_id=None, refused=original)
    assert caught.value is original


def test_the_handler_reads_the_registry_only_for_the_one_refusal_it_answers():
    """Read out of the source: the first thing it does is re-raise anything that is not the
    unstated-picture refusal, so a project the rule does not refuse never reaches the store."""
    source = inspect.getsource(_resolution_with_a_stated_coexistence_decision)
    guard = source.index("REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE")
    store_read = source.index("instances_for_project")
    assert guard < store_read, (
        "the registry is read before the refusal is checked, so every refusal would consult it"
    )
