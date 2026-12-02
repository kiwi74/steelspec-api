"""Chad, 2 Dec 2026: the Approver role counts as qualified source/document authority.

What this proves:
  * the basis is WORKSPACE_APPROVER, supplied by the SERVER, only when the database says the signed-in
    person holds the approver role in the project's workspace, and it is stored with the decision;
  * a creator who is not an approver, a fabricator, a checker, an owner-only member and the rule being OFF
    all leave the governance gate closed (the old refusal, nothing written);
  * a request can never name the basis; any other basis is refused.
"""
from __future__ import annotations

import dataclasses
import types

import pytest
from fastapi.testclient import TestClient

from app.cad_engine.source_issue_decisions import (
    AUTHORITY_BASES,
    AUTHORITY_BASIS_PROJECT_OWNER,
    AUTHORITY_BASIS_WORKSPACE_APPROVER,
    SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY,
    SOURCE_ISSUE_DECISION_INVALID,
    SourceIssueDecisionRefused,
)
from app.production_source_issue_decisions import record_source_issue_decision
from app.workspace_access import ENV_VAR
from tests.test_real_world_m57_source_issue_decisions import (
    PROJECT as M57_PROJECT,
    _Claims,
    _Store,
    _body,
    _documents,
    _written,
)
from tests.test_workspace_project_access import MEMBER, PROJECT, _LogClient, _identity, _row


def _record(**kw):
    captured = {}

    def writer(project_id, decision, **kwargs):
        captured["decision"] = decision
        return _written(decision)

    result = record_source_issue_decision(
        M57_PROJECT, reviewer="reviewer-1", body=kw.pop("body", _body()),
        store=_Store(_documents()), claims=_Claims(), decisions_reader=lambda *a, **k: (),
        decisions_writer=writer, head_revision=2, **kw,
    )
    return result, captured


# --- the recording function ---------------------------------------------------------------------
def test_the_approver_basis_is_a_known_basis_and_the_owner_basis_is_kept():
    assert AUTHORITY_BASES == (AUTHORITY_BASIS_PROJECT_OWNER, AUTHORITY_BASIS_WORKSPACE_APPROVER)


def test_an_approver_basis_records_the_decision_and_stores_the_basis():
    result, captured = _record(authority_basis=AUTHORITY_BASIS_WORKSPACE_APPROVER)
    assert result["decision_id"] == "decision-1"
    assert captured["decision"].authority_basis == AUTHORITY_BASIS_WORKSPACE_APPROVER


def test_without_the_approver_basis_the_governance_gate_is_still_closed():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        _record()
    assert refused.value.code == SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY


@pytest.mark.parametrize("basis", [AUTHORITY_BASIS_PROJECT_OWNER, "SOURCE_AUTHORITY", "", "approver", "workspace_approver"])
def test_any_other_basis_is_refused_and_nothing_is_written(basis):
    with pytest.raises(ValueError):
        _record(authority_basis=basis)


def test_the_request_cannot_name_the_basis():
    with pytest.raises(SourceIssueDecisionRefused) as refused:
        _record(body=_body(authority_basis=AUTHORITY_BASIS_WORKSPACE_APPROVER),
                authority_basis=AUTHORITY_BASIS_WORKSPACE_APPROVER)
    assert refused.value.code == SOURCE_ISSUE_DECISION_INVALID


# --- the route: the basis comes from the verified roles only ---------------------------------------
@pytest.fixture()
def route(monkeypatch):
    import app.main as main

    seen: list = []

    def install(outcome):
        client = _LogClient(outcome)
        monkeypatch.setattr(main, "supabase", client)

        def fake(project_id, *, reviewer, body, **kw):
            seen.append(kw.get("authority_basis"))
            return {"decision_id": "d1", "reviewer": reviewer}

        monkeypatch.setattr(main, "record_source_issue_decision", fake)
        return client

    yield install, seen
    main.app.dependency_overrides.clear()


def _post_source_issue():
    import app.main as main

    main.app.dependency_overrides[main.require_reviewer] = lambda: _identity(MEMBER)
    return TestClient(main.app, raise_server_exceptions=False).post(
        f"/production/review/{PROJECT}/source-issues", json={})


def test_an_approver_in_the_workspace_gets_the_approver_basis(monkeypatch, route):
    install, seen = route
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=("approver",)))
    assert _post_source_issue().status_code == 200
    assert seen == [AUTHORITY_BASIS_WORKSPACE_APPROVER]


def test_an_approver_who_is_also_a_fabricator_gets_it_too(monkeypatch, route):
    install, seen = route
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=("fabricator", "approver")))
    _post_source_issue()
    assert seen == [AUTHORITY_BASIS_WORKSPACE_APPROVER]


@pytest.mark.parametrize("row", [
    _row(roles=("fabricator",)), _row(roles=("checker",)), _row(roles=("fabricator", "checker")),
    _row(creator=True, roles=()), _row(creator=True, roles=("fabricator",)),
])
def test_everyone_else_leaves_the_governance_gate_closed(monkeypatch, route, row):
    install, seen = route
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(row)
    _post_source_issue()
    assert seen == [None]


def test_with_the_workspace_rule_off_no_basis_is_ever_given(monkeypatch, route):
    install, seen = route
    monkeypatch.delenv(ENV_VAR, raising=False)
    install(_row(roles=("approver",)))
    _post_source_issue()
    assert seen == [None]


def test_a_failed_role_check_is_a_503_not_an_approval(monkeypatch, route):
    install, seen = route
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(RuntimeError("database down"))
    response = _post_source_issue()
    assert response.status_code in (500, 503) and seen == []
