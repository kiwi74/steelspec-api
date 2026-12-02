"""Project access by workspace sharing (app/workspace_access.py).

M1.1.1 let any signed-in person open any project. Projects now belong to workspaces: a person may
open a project they created, or one shared with a workspace they belong to. The database answers
that (public.project_access); the engine asks it. The rule is OFF unless the operator sets
STEELSPEC_PROJECT_ACCESS=workspace, so until then nothing changes.

These tests use the real review route and the real authorization rule; the database is doubled at
the one seam the route uses (`supabase.rpc("project_access", ...)`).
"""
from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient

from app.production_review.authorization import (
    ACCESS_ALLOWED,
    ACCESS_NOT_SHARED,
    authorize_project,
)
from app.production_review.identity import ReviewerIdentity
from app.production_review.project_read import ProjectReviewRecord
from app.workspace_access import (
    ENV_VAR,
    AccessCheckUnavailable,
    WorkspaceAccess,
    read_workspace_access,
    workspace_access_enabled,
)

PROJECT = "project-1"
CREATOR = "user-creator"
MEMBER = "user-member"
STRANGER = "user-stranger"


class _Rpc:
    def __init__(self, owner):
        self.owner = owner

    def execute(self):
        outcome = self.owner.outcome
        if isinstance(outcome, Exception):
            raise outcome
        return types.SimpleNamespace(data=outcome)


class _Client:
    """`supabase` with the projects row the route loads and the access function."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.rpc_calls: list[tuple[str, dict]] = []

    def table(self, name):
        assert name == "projects", f"the route read {name!r}"
        rows = [{"id": PROJECT, "user_id": CREATOR, "name": "P", "status": "review"}]

        class _Q:
            def __init__(self):
                self.filters = {}

            def select(self, *_a, **_k):
                return self

            def eq(self, column, value):
                self.filters[column] = value
                return self

            def single(self):
                return self

            def execute(self):
                match = [r for r in rows if all(r.get(c) == v for c, v in self.filters.items())]
                return types.SimpleNamespace(data=(match[0] if match else None))

        return _Q()

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))
        return _Rpc(self)


def _identity(user_id):
    return ReviewerIdentity(user_id=user_id, role="authenticated",
                            issuer="https://tests.invalid/auth/v1", expires_at=4102444800)


def _record():
    return ProjectReviewRecord(project_id=PROJECT, project_status="review", source_format="PDF",
                               uploaded_file_path=None, warnings=(), coverage=None, failures=None,
                               drawing_sets=())


def _row(allowed=True, creator=False, roles=("fabricator",), workspace="ws-1"):
    return [{"allowed": allowed, "is_creator": creator, "workspace_id": workspace, "roles": list(roles)}]


@pytest.fixture()
def surface(monkeypatch):
    import app.main as main

    rendered: list = []

    def install(outcome):
        client = _Client(outcome)
        monkeypatch.setattr(main, "supabase", client)
        monkeypatch.setattr(main, "read_project_record", lambda project_id, project_row=None: _record())
        monkeypatch.setattr(main, "render_bound_review",
                            lambda binding, *, notice=None, action_prefix="": rendered.append(binding) or "ok")
        return client

    yield install, rendered
    main.app.dependency_overrides.clear()


def _get(user_id, query=""):
    import app.main as main

    main.app.dependency_overrides[main.require_reviewer] = lambda: _identity(user_id)
    return TestClient(main.app).get(f"/production/review/{PROJECT}{query}")


# --------------------------------------------------------------------------------------
# The switch
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["", "1", "true", "yes", "on", "all", "Workspaces"])
def test_only_the_exact_word_switches_the_rule_on(monkeypatch, value):
    monkeypatch.setenv(ENV_VAR, value)
    assert workspace_access_enabled() is False


@pytest.mark.parametrize("value", ["workspace", " Workspace "])
def test_the_exact_word_switches_it_on(monkeypatch, value):
    monkeypatch.setenv(ENV_VAR, value)
    assert workspace_access_enabled() is True


def test_it_is_off_when_the_variable_is_absent(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert workspace_access_enabled() is False


def test_with_the_rule_off_nothing_is_asked_and_behaviour_is_unchanged(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.delenv(ENV_VAR, raising=False)
    client = install(_row(allowed=False))   # would refuse if it were asked
    response = _get(STRANGER)
    assert response.status_code == 200, response.text
    assert client.rpc_calls == []
    assert len(rendered) == 1


# --------------------------------------------------------------------------------------
# The rule, switched on
# --------------------------------------------------------------------------------------
def test_the_creator_is_admitted(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    client = install(_row(creator=True, roles=("owner",)))
    assert _get(CREATOR).status_code == 200
    # The route authorizes and then binds, so it may ask more than once; every ask is the same one.
    assert client.rpc_calls
    assert set(map(repr, client.rpc_calls)) == {repr(("project_access", {"who": CREATOR, "pid": PROJECT}))}


def test_a_member_of_the_shared_workspace_is_admitted_as_themselves(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row())
    assert _get(MEMBER).status_code == 200
    assert rendered[0].identity.user_id == MEMBER
    assert rendered[0].storage_owner_id == CREATOR   # files stay in the creator's namespace


def test_a_stranger_is_refused_with_the_rules_own_code(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(allowed=False, roles=()))
    response = _get(STRANGER)
    assert response.status_code == 403
    assert response.json()["detail"]["refusal"] == ACCESS_NOT_SHARED
    assert rendered == []


def test_an_unknown_project_is_404(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install([])
    assert _get(MEMBER).status_code == 404
    assert rendered == []


@pytest.mark.parametrize("broken", [RuntimeError("db down"), ConnectionError("no route")])
def test_a_failure_to_ask_is_a_503_never_an_allow(monkeypatch, surface, broken):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(broken)
    response = _get(MEMBER)
    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == "ACCESS_CHECK_UNAVAILABLE"
    assert rendered == []


@pytest.mark.parametrize("answer", ["yes", 1, "true", None, "allowed"])
def test_anything_but_an_explicit_true_is_a_refusal(monkeypatch, surface, answer):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install([{"allowed": answer, "is_creator": False, "workspace_id": "ws-1", "roles": ["owner"]}])
    assert _get(MEMBER).status_code == 403
    assert rendered == []


def test_the_person_asked_about_is_the_verified_identity_never_a_request_field(monkeypatch, surface):
    install, _ = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    client = install(_row(allowed=False, roles=()))
    response = _get(STRANGER, query=f"?who={CREATOR}&user_id={CREATOR}&reviewer={CREATOR}")
    assert response.status_code == 403
    assert client.rpc_calls[0][1]["who"] == STRANGER


def test_no_token_is_still_a_401_with_the_rule_on(monkeypatch, surface):
    install, rendered = surface
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row())
    import app.main as main
    main.app.dependency_overrides.clear()
    response = TestClient(main.app).get(f"/production/review/{PROJECT}")
    assert response.status_code == 401
    assert rendered == []


# --------------------------------------------------------------------------------------
# The pure rule and the reader
# --------------------------------------------------------------------------------------
def test_authorize_project_keeps_its_old_behaviour_without_workspace_access():
    decision = authorize_project(_identity(STRANGER), {"id": PROJECT})
    assert decision.allowed and decision.code == ACCESS_ALLOWED


def test_authorize_project_refuses_when_the_database_said_no():
    no = WorkspaceAccess(allowed=False, is_creator=False, workspace_id=None, roles=())
    decision = authorize_project(_identity(STRANGER), {"id": PROJECT}, workspace_access=no)
    assert not decision.allowed and decision.code == ACCESS_NOT_SHARED and decision.project_id is None


def test_authorize_project_still_needs_an_identity_when_the_database_said_yes():
    yes = WorkspaceAccess(allowed=True, is_creator=True, workspace_id="w", roles=("owner",))
    assert not authorize_project(None, {"id": PROJECT}, workspace_access=yes).allowed
    assert not authorize_project(_identity(CREATOR), None, workspace_access=yes).allowed


def test_the_reader_keeps_only_known_roles_in_the_databases_order():
    client = _Client([{"allowed": True, "is_creator": False, "workspace_id": "w",
                       "roles": ["approver", "bogus", "owner", "owner", 7]}])
    access = read_workspace_access(client, MEMBER, PROJECT)
    assert access.roles == ("owner", "approver")
    assert access.holds_any("approver") and not access.holds_any("checker", "fabricator")


def test_the_reader_returns_none_for_an_unknown_project_and_refuses_bad_input():
    assert read_workspace_access(_Client([]), MEMBER, PROJECT) is None
    assert read_workspace_access(_Client(None), MEMBER, PROJECT) is None
    for user, project in [("", PROJECT), (MEMBER, ""), (None, PROJECT), (MEMBER, None)]:
        with pytest.raises(AccessCheckUnavailable):
            read_workspace_access(_Client(_row()), user, project)


def test_the_reader_refuses_an_answer_in_an_unexpected_shape():
    with pytest.raises(AccessCheckUnavailable):
        read_workspace_access(_Client(["allowed"]), MEMBER, PROJECT)


# --------------------------------------------------------------------------------------
# Sign-off: the right role, and a record of who
# --------------------------------------------------------------------------------------
class _LogClient(_Client):
    """Adds the sign-off log table to the doubled database."""

    def __init__(self, outcome, *, log_fails=False):
        super().__init__(outcome)
        self.log_rows: list[dict] = []
        self.log_fails = log_fails

    def table(self, name):
        if name == "production_signoff_log":
            owner = self

            class _Insert:
                def insert(self, row):
                    self.row = row
                    return self

                def execute(self):
                    if owner.log_fails:
                        raise RuntimeError("log down")
                    owner.log_rows.append(self.row)
                    return types.SimpleNamespace(data=[self.row])

            return _Insert()
        return super().table(name)


@pytest.fixture()
def signoff(monkeypatch):
    import app.main as main

    decided: list[str] = []

    def install(outcome, **kw):
        client = _LogClient(outcome, **kw)
        monkeypatch.setattr(main, "supabase", client)
        monkeypatch.setattr(
            main, "record_member_identity",
            lambda project_id, reviewer, body: decided.append(reviewer) or {
                "member_id": "m1", "member_mark": "B1", "reviewer": reviewer,
                "decision_kind": "UNRESOLVED", "review_revision": 0,
                "decision_sequence": 1},
        )
        return client

    yield install, decided
    main.app.dependency_overrides.clear()


def _post(user_id, path="section-identities"):
    import app.main as main

    main.app.dependency_overrides[main.require_reviewer] = lambda: _identity(user_id)
    # section-identities has a typed body (M66F); the other decision routes take any object.
    body = ({"expected_revision": 0, "member_id": "m1", "member_mark": "B1",
             "drawing_token": "d1", "decision_kind": "UNRESOLVED", "rationale": "test"}
            if path == "section-identities" else {})
    return TestClient(main.app).post(f"/production/review/{PROJECT}/{path}", json=body)


def test_a_fabricator_signs_off_and_is_recorded_with_their_roles(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    client = install(_row(roles=("fabricator",)))
    response = _post(MEMBER)
    assert response.status_code == 200, response.text
    assert decided == [MEMBER]
    assert client.log_rows == [{
        "project_id": PROJECT, "user_id": MEMBER, "workspace_id": "ws-1",
        "roles": ["fabricator"], "is_creator": False, "route": "section-identities"}]


def test_a_member_with_no_signoff_role_is_refused_and_nothing_runs(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    client = install(_row(roles=()))
    response = _post(MEMBER)
    assert response.status_code == 403
    assert response.json()["detail"]["refusal"] == "ROLE_REQUIRED"
    assert decided == [] and client.log_rows == []


def test_the_owner_role_alone_does_not_sign_off(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=("owner",)))
    assert _post(MEMBER).status_code == 403
    assert decided == []


def test_the_projects_creator_may_sign_off_without_a_role(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    client = install(_row(creator=True, roles=()))
    assert _post(CREATOR).status_code == 200
    assert client.log_rows[0]["is_creator"] is True and client.log_rows[0]["user_id"] == CREATOR


def test_if_the_signoff_cannot_be_recorded_it_does_not_run(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=("fabricator",)), log_fails=True)
    response = _post(MEMBER)
    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == "SIGNOFF_LOG_UNAVAILABLE"
    assert decided == []


def test_with_the_rule_off_signoff_is_unchanged_and_nothing_is_logged(monkeypatch, signoff):
    install, decided = signoff
    monkeypatch.delenv(ENV_VAR, raising=False)
    client = install(_row(roles=()))
    assert _post(MEMBER).status_code == 200
    assert decided == [MEMBER] and client.log_rows == [] and client.rpc_calls == []


@pytest.mark.parametrize("roles,refused", [
    ((), True), (("owner",), True),
    (("fabricator",), False), (("checker",), False), (("approver",), False),
])
def test_resolving_a_connection_needs_the_fabricator_checker_or_approver_role(monkeypatch, signoff, roles, refused):
    install, _ = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=roles))
    import app.main as main

    main.app.dependency_overrides[main.require_reviewer] = lambda: _identity(MEMBER)
    # Past the role gate the real handler runs on and fails on its own (no database here); that
    # failure is not a role refusal, which is all this test needs to tell apart.
    response = TestClient(main.app, raise_server_exceptions=False).post(
        f"/production/review/{PROJECT}/connections/pkg-1/resolve", json={})
    is_role_refusal = (
        response.status_code == 403
        and isinstance(response.json().get("detail"), dict)
        and response.json()["detail"].get("refusal") == "ROLE_REQUIRED")
    assert is_role_refusal is refused


def test_every_decision_route_is_role_gated(monkeypatch, signoff):
    """A sign-off route added later without the gate would let a role-less member through."""
    install, _ = signoff
    monkeypatch.setenv(ENV_VAR, "workspace")
    install(_row(roles=()))
    for path in ["section-identities", "source-issues", "mark-identities", "assembly-memberships",
                 "plate-joints", "plate-hole-data", "plate-hole-source-evidence", "positions",
                 "coordinate-frames", "coordinate-frame-invalidations",
                 "connections/pkg-1/resolve", "coexistence-decisions"]:
        response = _post(MEMBER, path=path)
        detail = response.json().get("detail")
        assert response.status_code == 403 and detail["refusal"] == "ROLE_REQUIRED", path
