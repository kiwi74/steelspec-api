"""Engineer links: copy-link, one answer, 14 days, no account, unverified, reviewed before use.

The real routes and the real clarification workflow run against the in-memory repository; the
database is doubled at the seams the routes use (`supabase.table(...)` for the project row and the
sign-off log, `supabase.rpc("project_access", ...)` for who may act).
"""
from __future__ import annotations

import datetime
import types

import pytest
from fastapi.testclient import TestClient

from app import engineer_links
from app.production_clarification_workflow.repository import InMemoryClarificationRepository
from app.production_clarification_workflow.service import (
    DEFAULT_LINK_TTL_DAYS,
    ClarificationWorkflowService,
)
from app.production_review.identity import ReviewerIdentity
from app.workspace_access import ENV_VAR

PROJECT = "project-1"
OTHER_PROJECT = "project-2"
CREATOR = "user-creator"
FAB = "user-fabricator"
OUTSIDER = "user-outsider"
START = datetime.datetime(2026, 12, 4, 9, 0, tzinfo=datetime.timezone.utc)


class _Result:
    def __init__(self, data):
        self.data = data


class _Table:
    def __init__(self, client, name):
        self.client, self.name, self.filters, self.pending = client, name, {}, None

    def select(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def single(self):
        return self

    def insert(self, row):
        self.pending = row
        return self

    def execute(self):
        if self.name == "production_signoff_log":
            self.client.signoffs.append(self.pending)
            return _Result([self.pending])
        assert self.name == "projects", self.name
        rows = [{"id": PROJECT, "user_id": CREATOR, "name": "P", "status": "review"},
                {"id": OTHER_PROJECT, "user_id": CREATOR, "name": "Q", "status": "review"}]
        match = [r for r in rows if all(r.get(c) == v for c, v in self.filters.items())]
        return _Result(match[0] if match else None)


class _Client:
    ACCESS = {
        CREATOR: {"allowed": True, "is_creator": True, "workspace_id": "ws-1", "roles": ["owner"]},
        FAB: {"allowed": True, "is_creator": False, "workspace_id": "ws-1", "roles": ["fabricator"]},
        "user-owner-only": {"allowed": True, "is_creator": False, "workspace_id": "ws-1", "roles": ["owner"]},
        OUTSIDER: {"allowed": False, "is_creator": False, "workspace_id": None, "roles": []},
    }

    def __init__(self):
        self.signoffs = []

    def table(self, name):
        return _Table(self, name)

    def rpc(self, name, params):
        assert name == "project_access"
        row = self.ACCESS.get(params["who"], {"allowed": False, "is_creator": False, "workspace_id": None, "roles": []})
        return types.SimpleNamespace(execute=lambda: _Result([row]))


class _Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


def _identity(user_id):
    return ReviewerIdentity(user_id=user_id, role="authenticated",
                            issuer="https://tests.invalid/auth/v1", expires_at=4102444800)


@pytest.fixture()
def world(monkeypatch):
    import app.main as main

    monkeypatch.setenv(ENV_VAR, "workspace")
    client = _Client()
    repository = InMemoryClarificationRepository()
    clock = _Clock()
    tokens = iter(f"token-{i}" for i in range(100))
    service = ClarificationWorkflowService(
        repository, enabled=True, clock=clock, token_factory=lambda: next(tokens))
    monkeypatch.setattr(main, "supabase", client)
    monkeypatch.setattr(main, "_engineer_service", lambda: service)
    monkeypatch.setattr(main, "_engineer_link_limiter", engineer_links.RateLimiter(limit=1000))
    http = TestClient(main.app)

    def as_user(user_id):
        main.app.dependency_overrides[main.require_reviewer] = lambda: _identity(user_id)
        return http

    yield types.SimpleNamespace(main=main, client=client, repository=repository, clock=clock,
                                service=service, http=http, as_user=as_user)
    main.app.dependency_overrides.clear()


QUESTION = {
    "subject_key": "seat-e08",
    "title": "E-08 seat length",
    "question": "On E-08, is the seat 75 mm measured from the inside edge of the wall to the hole centre?",
    "why": "The seat decides the cut length of the beam that lands on the wall.",
    "recipient_name": "A. Engineer",
    "recipient_email": "engineer@example.test",
    "options": [
        {"option_id": "yes", "label": "Yes, 75 mm to the hole centre"},
        {"option_id": "other", "label": "No, different", "requires_free_text": True},
    ],
}


def _create(world, user=FAB, project=PROJECT, body=None):
    return world.as_user(user).post(f"/production/engineer-links/{project}", json=body or QUESTION)


def test_expiry_default_is_fourteen_days():
    assert DEFAULT_LINK_TTL_DAYS == 14


def test_creating_a_link_returns_a_copyable_path_once_and_sends_nothing(world):
    response = _create(world)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["path"] == f"/c/{body['token']}" and body["delivery"] == "COPY_ONLY_NOT_SENT"
    assert body["expires_at"].startswith("2026-12-18T09:00")
    assert response.headers["cache-control"] == "private, no-store"
    # Only the hash is stored; the token is nowhere in what the project can list.
    listing = world.as_user(FAB).get(f"/production/engineer-links/{PROJECT}")
    assert body["token"] not in listing.text
    assert "token_hash" not in listing.text
    # The sign-off log recorded the verified person and roles before the step ran.
    assert world.client.signoffs[-1]["user_id"] == FAB
    assert world.client.signoffs[-1]["roles"] == ["fabricator"]


def test_the_not_sure_choice_is_added_by_steelspec(world):
    token = _create(world).json()["token"]
    options = world.http.get(f"/engineer-links/{token}").json()["options"]
    assert [o["option_id"] for o in options] == ["yes", "other", "not-sure"]


def test_the_engineer_needs_no_account_and_sees_only_the_question(world):
    token = _create(world).json()["token"]
    world.main.app.dependency_overrides.clear()  # no sign-in at all
    response = world.http.get(f"/engineer-links/{token}")
    assert response.status_code == 200
    seen = response.text
    for secret in (PROJECT, CREATOR, FAB, "engineer@example.test", "token_hash", "source_id"):
        assert secret not in seen
    assert response.json()["answered"] is False


def test_the_answer_is_recorded_unverified_and_the_link_is_then_spent(world):
    token = _create(world).json()["token"]
    world.main.app.dependency_overrides.clear()
    answered = world.http.post(f"/engineer-links/{token}/answer",
                               json={"respondent_name": "Sam Engineer", "option_id": "yes"})
    assert answered.status_code == 200 and answered.json()["recorded"] is True
    decision = world.repository.list_decisions(world.repository.list_clarifications(PROJECT)[0].clarification_id)[0]
    assert decision.respondent_identity == "Sam Engineer"
    assert decision.authority_state == "EXTERNAL_RESPONDENT_UNVERIFIED"
    assert decision.identity_status == "UNVERIFIED_SHARE_LINK_HOLDER"
    assert decision.approval_status == "NOT_AN_APPROVAL"
    again = world.http.post(f"/engineer-links/{token}/answer",
                            json={"respondent_name": "Sam Engineer", "option_id": "yes"})
    assert again.status_code == 409
    view = world.http.get(f"/engineer-links/{token}").json()
    assert view["answered"] is True and view["options"] == []


def test_an_answer_that_needs_words_is_refused_without_them(world):
    token = _create(world).json()["token"]
    refused = world.http.post(f"/engineer-links/{token}/answer",
                              json={"respondent_name": "Sam", "option_id": "other"})
    assert refused.status_code == 422
    ok = world.http.post(f"/engineer-links/{token}/answer",
                         json={"respondent_name": "Sam", "option_id": "other", "free_text": "Seat is 90."})
    assert ok.status_code == 200


def test_a_name_and_a_known_choice_are_required(world):
    token = _create(world).json()["token"]
    assert world.http.post(f"/engineer-links/{token}/answer", json={"option_id": "yes"}).status_code == 422
    assert world.http.post(f"/engineer-links/{token}/answer",
                           json={"respondent_name": "   ", "option_id": "yes"}).status_code == 422
    assert world.http.post(f"/engineer-links/{token}/answer",
                           json={"respondent_name": "Sam", "option_id": "approve"}).status_code == 422


def test_a_link_expires_after_fourteen_days_and_not_before(world):
    token = _create(world).json()["token"]
    world.clock.now = START + datetime.timedelta(days=13, hours=23)
    assert world.http.get(f"/engineer-links/{token}").status_code == 200
    world.clock.now = START + datetime.timedelta(days=14, minutes=1)
    assert world.http.get(f"/engineer-links/{token}").status_code == 410
    assert world.http.post(f"/engineer-links/{token}/answer",
                           json={"respondent_name": "Sam", "option_id": "yes"}).status_code == 410


def test_an_unknown_link_is_404_and_says_nothing_else(world):
    response = world.http.get("/engineer-links/not-a-real-token")
    assert response.status_code == 404
    assert "project" not in response.text.lower()


def test_revoking_withdraws_the_link(world):
    created = _create(world).json()
    revoked = world.as_user(FAB).post(
        f"/production/engineer-links/{PROJECT}/{created['clarification_id']}/revoke")
    assert revoked.status_code == 200 and revoked.json()["revoked"] == [created["token_id"]]
    world.main.app.dependency_overrides.clear()
    assert world.http.get(f"/engineer-links/{created['token']}").status_code == 410


def test_only_a_creator_or_signoff_role_may_create(world):
    assert _create(world, user=CREATOR).status_code == 200
    assert _create(world, user="user-owner-only").status_code == 403  # workspace owner alone does not sign off
    assert _create(world, user=OUTSIDER).status_code == 403


def test_creating_needs_the_workspace_rule_on(world, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    response = _create(world)
    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == "WORKSPACE_RULE_REQUIRED"


def test_a_bad_question_is_refused_before_anything_is_stored(world):
    for bad in (
        {**QUESTION, "options": [QUESTION["options"][0]]},
        {**QUESTION, "options": [QUESTION["options"][0], {"option_id": "not-sure", "label": "x"}]},
        {**QUESTION, "options": [QUESTION["options"][0], QUESTION["options"][0]]},
        {**QUESTION, "question": "  "},
        {**QUESTION, "recipient_name": ""},
    ):
        assert _create(world, body=bad).status_code == 422
    assert world.repository.list_clarifications(PROJECT) == ()


def test_review_is_signed_in_only_and_labels_nothing_as_approval(world):
    created = _create(world).json()
    world.main.app.dependency_overrides.clear()
    world.http.post(f"/engineer-links/{created['token']}/answer",
                    json={"respondent_name": "Sam", "option_id": "yes"})
    path = f"/production/engineer-links/{PROJECT}/{created['clarification_id']}/review"
    assert world.as_user(OUTSIDER).post(path, json={"outcome": "SUFFICIENT_FOR_FABRICATOR_PURPOSES"}).status_code == 403
    bad = world.as_user(FAB).post(path, json={"outcome": "APPROVED"})
    assert bad.status_code == 422
    ok = world.as_user(FAB).post(path, json={"outcome": "SUFFICIENT_FOR_FABRICATOR_PURPOSES", "note": "ok"})
    assert ok.status_code == 200 and ok.json()["engineering_approval"] is False
    listing = world.as_user(FAB).get(f"/production/engineer-links/{PROJECT}").json()["items"][0]
    assert listing["engineering_approval"] is False
    assert listing["answers"][0]["identity_status"] == "UNVERIFIED_SHARE_LINK_HOLDER"
    assert listing["reviews"][0]["reviewed_by"] == FAB


def test_a_question_cannot_be_reviewed_or_revoked_through_another_project(world):
    created = _create(world).json()
    for action, payload in (("review", {"outcome": "INSUFFICIENT"}), ("revoke", None)):
        response = world.as_user(CREATOR).post(
            f"/production/engineer-links/{OTHER_PROJECT}/{created['clarification_id']}/{action}", json=payload)
        assert response.status_code == 404


def test_the_two_public_routes_are_rate_limited(world, monkeypatch):
    monkeypatch.setattr(world.main, "_engineer_link_limiter", engineer_links.RateLimiter(limit=3, window=60))
    statuses = [world.http.get("/engineer-links/nope").status_code for _ in range(5)]
    assert statuses == [404, 404, 404, 429, 429]


def test_the_workflow_off_flag_is_a_503_not_a_leak(world, monkeypatch):
    off = ClarificationWorkflowService(world.repository, enabled=False)
    monkeypatch.setattr(world.main, "_engineer_service", lambda: off)
    assert _create(world).status_code == 503
    assert world.http.get("/engineer-links/anything").status_code == 503
