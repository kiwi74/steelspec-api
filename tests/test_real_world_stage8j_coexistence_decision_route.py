"""STAGE 8J — THE COEXISTENCE-DECISION ROUTE'S OFFLINE HARNESS.

Built one boundary at a time, and PROVED at each step, because the first attempt at this
harness (Stage 8J.2) failed in fourteen places at once and told nobody why.

THIS SUBSTAGE CONTAINS ONE SELF-TEST: the project lookup. It exists to prove the installer
installs something the real code can actually use, before any instance, document or recorder
double is added on top of it.

WHAT IT REUSES, AND WHY
=======================
`_ProjectsClient` / `_ProjectsQuery` are imported from the Stage 8I.1 module rather than
re-written. They are proven: the eleven passing tests in that file drive the real opening route
through them, and `_authorized_project`'s own call chain
(`table → select → eq → single → execute → .data`) is exactly what they answer. Stage 8J.2's
failure is best explained by having replaced them with a hand-rolled shim; that is not repeated.

The guards and the token come from the existing helpers, armed and minted in that order.
"""
from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException

import app.main as main
from app.cad_engine.review_instance_coexistence import CoexistenceRefused
from app.cad_engine.review_instance_identity import (
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    ReviewInstance,
    ReviewInstanceRefused,
)
from tests import production_review_auth as auth
from tests.test_real_world_stage8i1_coexistence_route import (
    _project_row,
    _ProjectsClient,
)

PROJECT = "00000000-0000-4000-8000-000000000001"
OTHER_PROJECT = "00000000-0000-4000-8000-000000000002"
OWNER = "reviewer-1"
OTHER_OWNER = "reviewer-2"


def _install(monkeypatch, *, projects):
    """Arm the guards, then install the project client and mint a token — in that order.

    `monkeypatch` applies in call order, so the client installed below wins where it applies,
    and anything it does not answer refuses by name instead of reaching a server.
    """
    import app.engineering_data.repository as repository

    production = types.SimpleNamespace(main=main, repository=repository)

    # 1. THE GUARDS, BEFORE ANY DOUBLE.
    auth.deny_live_clients(monkeypatch, production)
    auth.deny_live_io(monkeypatch)

    # 2. THE PROVEN PROJECT CLIENT, reused rather than re-implemented.
    client = _ProjectsClient(projects)
    monkeypatch.setattr(main, "supabase", client)

    # 3. THE VERIFIED-REVIEWER TOKEN, from the existing helper.
    tokens = auth.install(monkeypatch, production)
    return client, tokens


def test_the_authorized_project_lookup_returns_the_project_mapping(monkeypatch):
    """TEST A — the lookup answers, with a GENUINE reviewer identity.

    No identity is manufactured. `require_reviewer` is called directly: it is the real dependency
    the route uses, and it runs the real verification path
    (`reviewer_from_authorization ... verifier=identity_verifier()`, main.py:285-290) against the
    key set `auth.install` published. That is the narrowest existing helper that invokes
    `verify_access_token`, which `authorize_project`'s docstring says is the ONLY thing that
    produces a `ReviewerIdentity` (authorization.py:89-94).

    The full opening route is NOT used here — see the diagnostic note on the unknown-project test.
    """
    client, tokens = _install(monkeypatch, projects=[_project_row(PROJECT, OWNER)])

    reviewer = main.require_reviewer(
        authorization=tokens.headers(OWNER)["Authorization"]
    )

    project = main._authorized_project(PROJECT, reviewer)

    # (3) THE MAPPING, exactly as `_authorized_project` reads it.
    assert isinstance(project, dict), type(project).__name__
    assert project["id"] == PROJECT and project["user_id"] == OWNER

    # (4) and (5) — THE CALL CHAIN, and NOTHING ELSE READ. The double records the table it was
    # asked for and asserts it is `projects`, so an unrelated read would have failed rather than
    # passed unnoticed.
    assert client.tables_read == ["projects"], client.tables_read
    assert list(project) == ["id", "user_id", "status"], list(project)


def test_an_unknown_project_is_refused_through_the_authenticated_route(monkeypatch):
    """TEST B — the authenticated HTTP route refuses a project that is not there, with 404.

    DIAGNOSTIC NOTE, kept because it is the reason Test A is written at the boundary rather than
    through the route: an AUTHORIZED request through `POST /production/review/{project_id}/open`
    passes `_authorized_project` and then reaches `_bound_review` → `read_project_record` →
    `app/engineering_data/repository.py:502`, an un-doubled read outside this lookup contract.
    That is the opening pipeline's dependency, not the lookup's, and it is deliberately not
    doubled here. The refusal half needs no such dependency: the lookup refuses before anything
    else is read, which is what makes THIS test decidable through the real route.
    """
    from fastapi.testclient import TestClient

    client, tokens = _install(monkeypatch, projects=[_project_row(PROJECT, OWNER)])

    response = TestClient(main.app, headers=tokens.headers(OWNER)).post(
        f"/production/review/{OTHER_PROJECT}/open", json={},
    )

    assert response.status_code == 404, response.text
    assert client.tables_read and set(client.tables_read) == {"projects"}, client.tables_read


# ======================================================================================
# STAGE 8J.3B — THE THREE REPOSITORY DOUBLES, EACH VALIDATED ON ITS OWN FIRST.
#
# These double PERSISTENCE, and nothing else: the service's eligibility checks and the identity
# rule stay real, and the database's own decision-history rules are the DATABASE's — the
# recorder double carries a refusal back rather than deciding anything itself.
# ======================================================================================
DECISION_ID = "00000000-0000-4000-8000-0000000000f1"
LEGACY = "00000000-0000-4000-8000-0000000000e1"
DOCUMENT = "00000000-0000-4000-8000-0000000000d1"
RECORDED_FIELDS = (
    "id", "project_id", "legacy_instance_id", "document_id", "decision_kind",
    "rationale", "reviewer", "recorded_at", "supersedes_id",
)


class _InstancesDouble:
    """`instances_for_project`'s contract, in the three states the source defines (repo:123).

    A tuple of GENUINE `ReviewInstance` records — the production function decodes rows into that
    type, so a double that returned dicts would let the service pass over data it could not
    actually read. An empty tuple is a project with no instance, and an absent store RAISES,
    because a registry that cannot be read has not said the project holds nothing.
    """

    def __init__(self, instances=(), *, project_id=PROJECT, unavailable=False):
        self.instances = tuple(instances)
        self.project_id = project_id
        self.unavailable = unavailable
        self.asked: list = []

    def __call__(self, project_id, *, client=None):
        self.asked.append(project_id)
        if self.unavailable:
            raise ReviewInstanceRefused(
                REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE, "the registry is not present"
            )
        return self.instances


class _DocumentsDouble:
    """`project_documents_for_project`'s contract (repo:321): a plain `list[dict]`."""

    def __init__(self, documents=(), *, project_id=PROJECT):
        self.documents = [{"id": d} for d in documents]
        self.project_id = project_id
        self.asked: list = []

    def __call__(self, project_id):
        self.asked.append(project_id)
        return list(self.documents) if project_id == self.project_id else []


class _RecorderDouble:
    """`record_decision`'s contract (coexistence repo:244).

    It captures the call verbatim and returns the recorded row's nine fields. A refusal the
    DATABASE would raise is carried back with its code and statement intact — this double decides
    no history rule of its own.
    """

    def __init__(self, *, refusal=None):
        self.calls: list[tuple] = []
        self.refusal = refusal

    def __call__(self, project_id, **kwargs):
        self.calls.append((project_id, dict(kwargs)))
        if self.refusal is not None:
            raise self.refusal
        return dict(
            id=DECISION_ID, project_id=project_id,
            legacy_instance_id=kwargs.get("legacy_instance_id"),
            document_id=kwargs.get("document_id"),
            decision_kind=kwargs.get("decision_kind"),
            rationale=kwargs.get("rationale"),
            reviewer=kwargs.get("reviewer"),
            recorded_at="2026-01-01T00:00:00+00:00",
            supersedes_id=kwargs.get("supersedes_id"),
        )


def _install_repository_doubles(monkeypatch, *, instances=(), documents=(), recorder=None):
    """Install the three doubles on the modules the service will call them through."""
    import app.engineering_data.repository as project_repository
    import app.engineering_data.review_instance_coexistence_repository as coexistence
    import app.engineering_data.review_instance_repository as registry

    instances_double = _InstancesDouble(instances)
    documents_double = _DocumentsDouble(documents)
    recorder_double = recorder or _RecorderDouble()
    monkeypatch.setattr(registry, "instances_for_project", instances_double)
    monkeypatch.setattr(project_repository, "project_documents_for_project", documents_double)
    monkeypatch.setattr(coexistence, "record_decision", recorder_double)
    return instances_double, documents_double, recorder_double


# ---- B1 — the review-instance repository double --------------------------------------
def test_b1_the_instance_double_returns_genuine_review_instances_for_the_project(monkeypatch):
    legacy = ReviewInstance(instance_id=LEGACY, project_id=PROJECT, selected_document_id=None)
    instances, _, _ = _install_repository_doubles(monkeypatch, instances=[legacy])

    from app.engineering_data import review_instance_repository as registry

    held = registry.instances_for_project(PROJECT)
    assert isinstance(held, tuple) and len(held) == 1
    assert isinstance(held[0], ReviewInstance), type(held[0]).__name__
    assert held[0].instance_id == LEGACY and held[0].picture_is_stated is False
    assert instances.asked == [PROJECT], "the project asked about was not honoured"


def test_b1_an_empty_project_is_an_empty_tuple_and_an_absent_store_raises(monkeypatch):
    instances, _, _ = _install_repository_doubles(monkeypatch)

    from app.engineering_data import review_instance_repository as registry

    assert registry.instances_for_project(PROJECT) == ()

    _install_repository_doubles(monkeypatch, instances=(), documents=())
    monkeypatch.setattr(
        registry, "instances_for_project", _InstancesDouble(unavailable=True)
    )
    with pytest.raises(ReviewInstanceRefused) as refused:
        registry.instances_for_project(PROJECT)
    assert refused.value.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE


# ---- B2 — the project-documents repository double -------------------------------------
def test_b2_the_documents_double_returns_the_projects_own_document_rows(monkeypatch):
    _, documents, _ = _install_repository_doubles(monkeypatch, documents=[DOCUMENT])

    from app.engineering_data import repository as project_repository

    rows = project_repository.project_documents_for_project(PROJECT)
    assert isinstance(rows, list) and rows == [{"id": DOCUMENT}]
    assert project_repository.project_documents_for_project(OTHER_PROJECT) == []
    assert documents.asked == [PROJECT, OTHER_PROJECT]


def test_b2_a_project_with_no_documents_is_an_empty_list(monkeypatch):
    _install_repository_doubles(monkeypatch)

    from app.engineering_data import repository as project_repository

    assert project_repository.project_documents_for_project(PROJECT) == []


# ---- B3 — the decision-recorder double -------------------------------------------------
def test_b3_the_recorder_captures_every_argument_and_returns_the_nine_fields(monkeypatch):
    _, _, recorder = _install_repository_doubles(monkeypatch)

    from app.engineering_data import review_instance_coexistence_repository as coexistence

    row = coexistence.record_decision(
        PROJECT, legacy_instance_id=LEGACY, document_id=DOCUMENT,
        decision_kind="RESOLVED_SEPARATE", rationale="because", reviewer=OWNER,
        supersedes_id=None,
    )
    project_id, kwargs = recorder.calls[0]
    assert project_id == PROJECT
    assert kwargs["legacy_instance_id"] == LEGACY
    assert kwargs["document_id"] == DOCUMENT
    assert kwargs["decision_kind"] == "RESOLVED_SEPARATE"
    assert kwargs["rationale"] == "because"
    assert kwargs["reviewer"] == OWNER
    assert kwargs["supersedes_id"] is None
    assert set(row) == set(RECORDED_FIELDS), sorted(row)


def test_b3_a_database_refusal_comes_back_with_its_code_and_statement(monkeypatch):
    refusal = CoexistenceRefused(
        "COEXISTENCE_REFUSED_DUPLICATE_INITIAL", "a decision is already recorded"
    )
    _, _, _ = _install_repository_doubles(
        monkeypatch, recorder=_RecorderDouble(refusal=refusal)
    )

    from app.engineering_data import review_instance_coexistence_repository as coexistence

    with pytest.raises(CoexistenceRefused) as caught:
        coexistence.record_decision(
            PROJECT, legacy_instance_id=LEGACY, document_id=DOCUMENT,
            decision_kind="RESOLVED_SAME", rationale="because", reviewer=OWNER,
        )
    assert caught.value.code == "COEXISTENCE_REFUSED_DUPLICATE_INITIAL"
    assert caught.value.statement == "a decision is already recorded"


# ---- THE COMBINED HARNESS --------------------------------------------------------------
def test_the_combined_harness_composes_the_lookup_and_the_three_doubles(monkeypatch):
    """The four boundaries together, with the guards armed once, before all of them."""
    legacy = ReviewInstance(instance_id=LEGACY, project_id=PROJECT, selected_document_id=None)
    client, tokens = _install(monkeypatch, projects=[_project_row(PROJECT, OWNER)])
    instances, documents, recorder = _install_repository_doubles(
        monkeypatch, instances=[legacy], documents=[DOCUMENT]
    )

    reviewer = main.require_reviewer(authorization=tokens.headers(OWNER)["Authorization"])
    project = main._authorized_project(PROJECT, reviewer)
    assert project["id"] == PROJECT and client.tables_read == ["projects"]

    from app.engineering_data import repository as project_repository
    from app.engineering_data import review_instance_coexistence_repository as coexistence
    from app.engineering_data import review_instance_repository as registry

    held = registry.instances_for_project(PROJECT)
    assert isinstance(held[0], ReviewInstance)
    rows = project_repository.project_documents_for_project(PROJECT)
    assert DOCUMENT in {row["id"] for row in rows}
    row = coexistence.record_decision(
        PROJECT, legacy_instance_id=LEGACY, document_id=DOCUMENT,
        decision_kind="RESOLVED_SEPARATE", rationale="because", reviewer=reviewer.user_id,
    )
    assert set(row) == set(RECORDED_FIELDS)
    assert instances.asked == [PROJECT] and documents.asked == [PROJECT]
    assert recorder.calls[0][1]["reviewer"] == OWNER


# ======================================================================================
# STAGE 8J.4B — THE SERVICE, AGAINST THE BOUNDARIES PROVED IN 8J.3B.
# ======================================================================================
def _service(monkeypatch, *, instances=(), recorder=None):
    """The validated doubles, plus the two domain refusals this service may raise."""
    instances_double, _, recorder_double = _install_repository_doubles(
        monkeypatch, instances=instances, documents=[DOCUMENT], recorder=recorder
    )
    return instances_double, recorder_double


def _record(**overrides):
    from app.production_review_coexistence import record_reviewer_coexistence_decision

    kwargs = dict(
        legacy_instance_id=LEGACY, document_id=DOCUMENT, decision_kind="RESOLVED_SEPARATE",
        rationale="because", reviewer=OWNER,
    )
    kwargs.update(overrides)
    return record_reviewer_coexistence_decision(PROJECT, **kwargs)


def _legacy_instance():
    return ReviewInstance(instance_id=LEGACY, project_id=PROJECT, selected_document_id=None)


def test_the_service_records_a_valid_decision_and_returns_the_nine_fields(monkeypatch):
    _, recorder = _service(monkeypatch, instances=[_legacy_instance()])
    row = _record()
    assert set(row) == set(RECORDED_FIELDS), sorted(row)
    assert row["reviewer"] == OWNER and row["id"] == DECISION_ID


def test_every_argument_reaches_the_recorder_unchanged(monkeypatch):
    _, recorder = _service(monkeypatch, instances=[_legacy_instance()])
    _record(decision_kind="RESOLVED_SAME", supersedes_id="head-1")
    project_id, kwargs = recorder.calls[0]
    assert project_id == PROJECT
    assert kwargs["legacy_instance_id"] == LEGACY and kwargs["document_id"] == DOCUMENT
    assert kwargs["decision_kind"] == "RESOLVED_SAME" and kwargs["rationale"] == "because"
    assert kwargs["reviewer"] == OWNER and kwargs["supersedes_id"] == "head-1"


@pytest.mark.parametrize(
    "instances, code",
    [
        ([], "REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN"),
        ([_legacy_instance(), ReviewInstance(
            instance_id="other-e1", project_id=PROJECT, selected_document_id=None)],
         "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY"),
        ([_legacy_instance(), ReviewInstance(
            instance_id="own", project_id=PROJECT, selected_document_id=DOCUMENT)],
         "REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE"),
    ],
    ids=["no eligible instance", "two candidates", "document already has one"],
)
def test_an_ineligible_target_is_refused_without_recording(monkeypatch, instances, code):
    from app.cad_engine.review_instance_identity import REVIEW_INSTANCE_REFUSALS

    _, recorder = _service(monkeypatch, instances=instances)
    with pytest.raises(ReviewInstanceRefused) as refused:
        _record()
    assert refused.value.code == code
    assert code in REVIEW_INSTANCE_REFUSALS, "a refusal outside the closed vocabulary"
    assert not recorder.calls, "the recorder was called for a refused request"


def test_an_instance_id_that_is_not_the_legacy_chain_is_refused(monkeypatch):
    _, recorder = _service(monkeypatch, instances=[_legacy_instance()])
    with pytest.raises(ReviewInstanceRefused) as refused:
        _record(legacy_instance_id="some-other-instance")
    assert refused.value.code == "REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN"
    assert not recorder.calls


def test_an_unreadable_registry_is_refused_and_not_read_as_empty(monkeypatch):
    from app.engineering_data import review_instance_repository as registry

    _, recorder = _service(monkeypatch)
    monkeypatch.setattr(registry, "instances_for_project", _InstancesDouble(unavailable=True))
    with pytest.raises(ReviewInstanceRefused) as refused:
        _record()
    assert refused.value.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE
    assert not recorder.calls, "an unreadable registry must not become an empty one"


def test_a_recorder_refusal_keeps_its_code_and_statement(monkeypatch):
    from app.engineering_data import review_instance_coexistence_repository as coexistence

    refusal = CoexistenceRefused(
        "COEXISTENCE_REFUSED_DUPLICATE_INITIAL", "a decision is already recorded"
    )
    _service(monkeypatch, instances=[_legacy_instance()],
             recorder=_RecorderDouble(refusal=refusal))
    with pytest.raises(CoexistenceRefused) as caught:
        _record()
    assert caught.value.code == "COEXISTENCE_REFUSED_DUPLICATE_INITIAL"
    assert caught.value.statement == "a decision is already recorded"


def test_the_registry_is_read_exactly_once_per_invocation(monkeypatch):
    instances_double, _ = _service(monkeypatch, instances=[_legacy_instance()])
    _record()
    assert instances_double.asked == [PROJECT], instances_double.asked


# ======================================================================================
# STAGE 8J.5 — THE ROUTE, THROUGH THE REAL APPLICATION.
# ======================================================================================
ROUTE_PATH = f"/production/review/{PROJECT}/coexistence-decisions"
BODY = {
    "legacy_instance_id": LEGACY, "document_id": DOCUMENT,
    "decision_kind": "RESOLVED_SEPARATE", "rationale": "because",
}


def _route(monkeypatch, *, body=None, owner=OWNER, instances=None, recorder=None,
           projects=None, unavailable=False):
    """The proven installer, plus this substage's doubles. Guards are armed inside it, first."""
    from app.engineering_data import review_instance_repository as registry

    client, tokens = _install(monkeypatch, projects=projects or [_project_row(PROJECT, owner)])
    held = [_legacy_instance()] if instances is None else instances
    _, _, recorder_double = _install_repository_doubles(
        monkeypatch, instances=held, documents=[DOCUMENT], recorder=recorder
    )
    if unavailable:
        monkeypatch.setattr(registry, "instances_for_project", _InstancesDouble(unavailable=True))
    http = TestClient(main.app, headers=tokens.headers(owner))
    return http.post(ROUTE_PATH, json=BODY if body is None else body), recorder_double, client


def test_the_route_records_a_decision_and_returns_the_nine_fields(monkeypatch):
    response, recorder, client = _route(monkeypatch)
    assert response.status_code == 200, response.text
    assert set(response.json()) == set(RECORDED_FIELDS), response.json()
    assert response.json()["reviewer"] == OWNER
    assert client.tables_read == ["projects"], client.tables_read
    assert recorder.calls[0][1]["reviewer"] == OWNER


def _setup(monkeypatch, *, owner=OWNER, project_owner=OWNER, instances=None, recorder=None,
           unavailable=False):
    """The installer and a client, WITHOUT making a request.

    `_route` posts as it installs, so a test that asserts "nothing was recorded" must not use
    it: the recorder it hands back has already served that post. This returns the same pieces
    with the request left to the caller — which is the whole difference between the two helpers.
    """
    from app.engineering_data import review_instance_repository as registry

    client, tokens = _install(monkeypatch, projects=[_project_row(PROJECT, project_owner)])
    held = [_legacy_instance()] if instances is None else instances
    _, _, recorder_double = _install_repository_doubles(
        monkeypatch, instances=held, documents=[DOCUMENT], recorder=recorder
    )
    if unavailable:
        monkeypatch.setattr(registry, "instances_for_project", _InstancesDouble(unavailable=True))
    return TestClient(main.app, headers=tokens.headers(owner)), recorder_double, client


def test_no_credential_is_401_and_records_nothing(monkeypatch):
    """A request with NO credential is refused by the real dependency, and records nothing.

    The recorder this asserts against is the one installed for THIS request — `_setup` makes no
    request of its own, so "no calls" is a statement about the credential-less post and nothing
    else.
    """
    http, recorder, _ = _setup(monkeypatch)
    assert http.headers, "the configured client must carry a credential for the other tests"

    bare = TestClient(main.app).post(ROUTE_PATH, json=BODY)

    assert bare.status_code == 401, bare.text
    assert not recorder.calls, recorder.calls


def test_another_workspace_member_records_the_decision_as_themselves(monkeypatch):
    """M1.1.1 — the project's stored owner stays OWNER; the token belongs to
    OTHER_OWNER. The decision is admitted, and the REVIEWER recorded is the token's
    own subject — never the project owner and never a body field."""
    http, recorder, _ = _setup(monkeypatch, owner=OTHER_OWNER, project_owner=OWNER)

    response = http.post(ROUTE_PATH, json=BODY)

    assert response.status_code == 200, response.text
    assert response.json()["reviewer"] == OTHER_OWNER
    assert len(recorder.calls) == 1
    assert recorder.calls[0][1]["reviewer"] == OTHER_OWNER


def test_an_unknown_project_is_404(monkeypatch):
    response, recorder, _ = _route(monkeypatch, projects=[_project_row(OTHER_PROJECT, OWNER)])
    assert response.status_code == 404, response.text
    assert not recorder.calls


@pytest.mark.parametrize(
    "body",
    [{k: v for k, v in BODY.items() if k != "rationale"}, dict(BODY, decision_kind="RESOLVED_PERHAPS")],
    ids=["missing field", "invalid kind"],
)
def test_a_malformed_request_is_422_and_records_nothing(monkeypatch, body):
    response, recorder, _ = _route(monkeypatch, body=body)
    assert response.status_code == 422, response.text
    assert not recorder.calls


def test_a_body_supplied_reviewer_is_rejected_and_never_recorded(monkeypatch):
    response, recorder, _ = _route(monkeypatch, body=dict(BODY, reviewer="somebody-else"))
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["refusal"] == "COEXISTENCE_DECISION_INPUT_REFUSED"
    assert not recorder.calls, "a write was attempted for a refused request"


@pytest.mark.parametrize(
    "instances, code, status",
    [
        ([], "REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN", 409),
        ([_legacy_instance(), ReviewInstance(instance_id="e2", project_id=PROJECT,
                                            selected_document_id=None)],
         "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY", 409),
        ([_legacy_instance(), ReviewInstance(instance_id="own", project_id=PROJECT,
                                            selected_document_id=DOCUMENT)],
         "REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE", 409),
    ],
    ids=["no eligible instance", "two candidates", "document already has one"],
)
def test_an_eligibility_refusal_is_409_and_records_nothing(monkeypatch, instances, code, status):
    response, recorder, _ = _route(monkeypatch, instances=instances)
    assert response.status_code == status, response.text
    assert response.json()["detail"]["refusal"] == code
    assert not recorder.calls


def test_an_unreadable_registry_is_503_not_a_conflict(monkeypatch):
    response, recorder, _ = _route(monkeypatch, unavailable=True)
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["refusal"] == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE
    assert not recorder.calls


@pytest.mark.parametrize(
    "code, status",
    [
        ("COEXISTENCE_REFUSED_DOCUMENT_UNKNOWN", 404),
        ("COEXISTENCE_REFUSED_DOCUMENT_NOT_OF_PROJECT", 404),
        ("COEXISTENCE_REFUSED_DUPLICATE_INITIAL", 409),
        ("COEXISTENCE_REFUSED_NOT_CURRENT_HEAD", 409),
        ("COEXISTENCE_REFUSED_STORE_UNAVAILABLE", 503),
    ],
)
def test_a_database_refusal_is_mapped_by_its_own_code(monkeypatch, code, status):
    """The database is NOT exercised: the double raises its documented refusal contract."""
    response, _, _ = _route(
        monkeypatch, recorder=_RecorderDouble(refusal=CoexistenceRefused(code, "refused"))
    )
    assert response.status_code == status, f"{code} -> {response.status_code}"
    assert response.json()["detail"]["refusal"] == code


# ======================================================================================
# STAGE 8J.10 — TWO ROUTE-CONTRACT GAPS: AN OPTIONAL SUPERSESSION, AND AN UNKNOWN FIELD.
#
# Both drive the REAL route through `_route` above: guards armed first, the proven project
# client, the repository doubles, and a genuine verified-reviewer token. `_assert_offline`
# then states the offline claim for the request at hand rather than inheriting it from the
# harness's prose: the route's only client is the double, and the two live seams still refuse.
# ======================================================================================
SUPERSEDED_HEAD = "00000000-0000-4000-8000-0000000000b1"


def _assert_offline(client):
    """Confirm THIS request could not have reached a live client or an endpoint.

    `deny_live_io` replaced the socket chokepoints before any double was installed, and
    `deny_live_clients` left the repository's own client binding at a refusal. Touching both
    here proves the guards are armed for this test — the refusal fires before a socket exists,
    so no name is resolved and no packet leaves the machine.
    """
    import socket

    import app.engineering_data.repository as repository

    assert main.supabase is client, "the route is not reading through the project double"
    with pytest.raises(auth.NetworkAccessAttempted):
        repository.supabase.table("steel_members")
    with pytest.raises(auth.NetworkAccessAttempted):
        socket.create_connection(("example.invalid", 443))


def test_a_request_may_supersede_a_recorded_decision(monkeypatch):
    """TEST A — a non-null `supersedes_id` reaches the recorder and comes back unchanged.

    The kind is the SUPERSEDING kind, matching the service-level test above
    (`test_every_argument_reaches_the_recorder_unchanged`), so the body is one the route's own
    closed vocabulary accepts rather than one it merely tolerates.
    """
    body = dict(BODY, decision_kind="RESOLVED_SAME", supersedes_id=SUPERSEDED_HEAD)

    response, recorder, client = _route(monkeypatch, body=body)

    assert response.status_code == 200, response.text

    # (1) THE RECORDER SERVED THIS REQUEST EXACTLY ONCE, with the supersession as supplied.
    assert len(recorder.calls) == 1, recorder.calls
    recorded_project, recorded = recorder.calls[0]
    assert recorded_project == PROJECT
    assert recorded["supersedes_id"] == SUPERSEDED_HEAD

    # (2) THE RESPONSE — the nine established fields, and the supersession the call named.
    assert set(response.json()) == set(RECORDED_FIELDS), response.json()
    assert response.json()["supersedes_id"] == SUPERSEDED_HEAD
    assert response.json()["decision_kind"] == "RESOLVED_SAME"

    # (3) NO LIVE ACCESS — the double answered the one table read, in-process.
    assert client.tables_read == ["projects"], client.tables_read
    _assert_offline(client)


def test_an_unknown_request_field_is_422_and_records_nothing(monkeypatch):
    """TEST B — a field the contract does not define is refused, never dropped or honoured."""
    response, recorder, client = _route(monkeypatch, body=dict(BODY, unexpected=True))

    assert response.status_code == 422, response.text

    # NOTHING WAS WRITTEN: the refusal happens before the service can reach the recorder.
    assert not recorder.calls, recorder.calls

    # The authorization lookup still ran through the double, and nothing else was contacted.
    assert client.tables_read == ["projects"], client.tables_read
    _assert_offline(client)


# ======================================================================================
# STAGE 8J.11 — THE SUPERSEDES FIELD'S OWN INPUT CONTRACT.
#
# `supersedes_id` is OPTIONAL, but when present it must be a non-empty string. `_route`
# already covers the absent case (every other test omits it) and 8J.10 covers a valid
# value; the three values below are the field's remaining refusal branches
# (app/main.py:2087-2090), exercised through the real route.
# ======================================================================================
@pytest.mark.parametrize(
    "supersedes_id",
    ["", "   ", 123],
    ids=["empty string", "whitespace only", "non-string"],
)
def test_an_invalid_supersedes_id_is_422_and_records_nothing(monkeypatch, supersedes_id):
    """A present-but-invalid `supersedes_id` refuses the request before any service call."""
    body = dict(BODY, decision_kind="RESOLVED_SAME", supersedes_id=supersedes_id)

    response, recorder, client = _route(monkeypatch, body=body)

    assert response.status_code == 422, response.text
    assert not recorder.calls, recorder.calls

    # The authorization lookup ran through the established project double, and nothing else.
    assert client.tables_read == ["projects"], client.tables_read
    _assert_offline(client)


# ======================================================================================
# STAGE 8J.12 — EXPLICIT NULL IS THE ABSENT SPELLING.
#
# 8J.11 covered the three values the field REFUSES; 8J.10 covered a valid value. This is the
# fourth spelling: the field PRESENT and explicitly null. `_coexistence_request` treats it as
# absent (`body.get("supersedes_id") is not None`), so the request is valid and the recorder
# must observe `supersedes_id=None` — not a missing keyword, and not a dropped field.
# ======================================================================================
def test_an_explicit_null_supersedes_id_is_accepted_as_absent(monkeypatch):
    """A `supersedes_id` of JSON null is accepted, and reaches the recorder as None."""
    body = dict(BODY, decision_kind="RESOLVED_SAME", supersedes_id=None)

    response, recorder, client = _route(monkeypatch, body=body)

    assert response.status_code == 200, response.text

    # (1) EXACTLY ONE WRITE, WITH THE FIELD HONOURED AS NONE.
    assert len(recorder.calls) == 1, recorder.calls
    recorded_project, recorded = recorder.calls[0]
    assert recorded_project == PROJECT
    assert recorded["supersedes_id"] is None

    # (2) THE NINE ESTABLISHED FIELDS, with no supersession in the answer.
    assert set(response.json()) == set(RECORDED_FIELDS), response.json()
    assert response.json()["supersedes_id"] is None

    # (3) NO LIVE ACCESS — the double answered the one table read, in-process.
    assert client.tables_read == ["projects"], client.tables_read
    _assert_offline(client)


# ======================================================================================
# STAGE 8J.13 — THE BODY ITSELF: A NON-OBJECT, AND NO BODY AT ALL.
#
# Neither case reaches `_coexistence_request`. The route annotates the body as a REQUIRED
# `dict` (`body: dict = Body(...)`, app/main.py:2116), so FastAPI's request validation refuses
# these BEFORE the handler body runs. That is why both tests assert NO project lookup: the
# endpoint never got far enough to call `_authorized_project`. The recorder, and every live
# seam, are equally untouched.
# ======================================================================================
@pytest.mark.parametrize(
    "body",
    [["not", "an", "object"], "not an object"],
    ids=["array body", "string body"],
)
def test_a_non_object_body_is_422_and_records_nothing(monkeypatch, body):
    """A JSON array or string is not the required object, and is refused by validation."""
    response, recorder, client = _route(monkeypatch, body=body)

    assert response.status_code == 422, response.text
    assert not recorder.calls, recorder.calls

    # The handler never ran, so the project double was not even asked. Had any lookup
    # happened, `tables_read` would name the table and the assertion below would fail.
    assert client.tables_read == [], client.tables_read
    _assert_offline(client)


def test_an_absent_body_is_422_and_records_nothing(monkeypatch):
    """No request body at all — not JSON null.

    `_setup` makes no request of its own, so the body-less post below is the only request
    this recorder could have served.
    """
    http, recorder, client = _setup(monkeypatch)

    # Genuinely no body: no `json=` and no `content=` on this call.
    response = http.post(ROUTE_PATH)

    assert response.status_code == 422, response.text
    assert not recorder.calls, recorder.calls
    assert client.tables_read == [], client.tables_read
    _assert_offline(client)


# ======================================================================================
# STAGE 8J.14 — REQUIRED FIELDS THAT ARE PRESENT BUT NOT NON-EMPTY STRINGS.
#
# All four required fields share ONE branch (app/main.py:2082-2086); these are its two
# distinct refusals: a value of the wrong TYPE, and a string with no CONTENT. Unlike 8J.13,
# the body is a well-formed object, so FastAPI validation passes and the handler runs:
# `_authorized_project` (app/main.py:2127) reads `projects` through the double BEFORE
# `_coexistence_request` refuses. That lookup is the expected interaction, not a leak.
# ======================================================================================
@pytest.mark.parametrize(
    "body",
    [dict(BODY, document_id=123), dict(BODY, decision_kind="   ")],
    ids=["non-string document_id", "whitespace-only decision_kind"],
)
def test_an_invalid_required_field_is_422_and_records_nothing(monkeypatch, body):
    """A required field must be a non-empty string, or the request is refused."""
    response, recorder, client = _route(monkeypatch, body=body)

    assert response.status_code == 422, response.text
    assert not recorder.calls, recorder.calls

    # Authorization precedes request validation, so exactly the one permitted lookup ran.
    assert client.tables_read == ["projects"], client.tables_read
    _assert_offline(client)


# ======================================================================================
# STAGE 8J.15 — AUTHORIZATION PRECEDES BODY VALIDATION FOR EVERY WORKSPACE MEMBER.
#
# `_authorized_project` is called FIRST (app/main.py:2127). Under M1.1.1 it admits any
# authenticated workspace member, so the token belonging to OTHER_OWNER is no longer a
# refusal: an INVALID body is then refused 422 by `_coexistence_request`, and nothing is
# recorded. The project lookup is still the only table read before the refusal.
# ======================================================================================
@pytest.mark.parametrize(
    "body",
    [
        {k: v for k, v in BODY.items() if k != "rationale"},
        dict(BODY, decision_kind="RESOLVED_PERHAPS"),
    ],
    ids=["body missing a required field", "invalid decision_kind"],
)
def test_an_invalid_body_is_422_for_any_workspace_member(monkeypatch, body):
    """A workspace member reaches the request validation, which refuses the body."""
    http, recorder, client = _setup(monkeypatch, owner=OTHER_OWNER, project_owner=OWNER)

    response = http.post(ROUTE_PATH, json=body)

    assert response.status_code == 422, response.text

    # The authorization lookup is the only interaction: the registry and recorder were
    # never reached and no other table was read.
    assert client.tables_read == ["projects"], client.tables_read
    assert not recorder.calls, recorder.calls
    _assert_offline(client)
