"""M1.38 — secure fabrication artifact access tests.

These tests drive the REAL route through FastAPI's TestClient with the REAL
ES256 token verifier and a project-authorisation double. The storage and review
rows are synthetic fixtures; no production database, bucket or network is
reached. A real authenticated live run is NOT claimed here — see the final
report and the live-verification section.
"""
from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient

import app.main as main
import app.supabase_client as source
from tests import production_review_auth as auth

OWNER = "11111111-1111-4111-8111-111111111111"
OTHER_OWNER = "22222222-2222-4222-8222-222222222222"
PROJECT = "33333333-3333-4333-8333-333333333333"
OTHER_PROJECT = "44444444-4444-4444-8444-444444444444"
INSTANCE = "55555555-5555-4555-8555-555555555555"
OTHER_INSTANCE = "66666666-6666-4666-8666-666666666666"
PACKAGE = "CONN-021"
ROUTE = f"/production/review/{PROJECT}/fabrication-artifact"


class _Resp:
    def __init__(self, data):
        self.data = data
        self.error = None


class _Query:
    def __init__(self, rows):
        self._rows = rows
        self._filters = []
        self._single = False

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def single(self):
        self._single = True
        return self

    def execute(self):
        matching = [
            row for row in self._rows
            if all(row.get(column) == value for column, value in self._filters)
        ]
        if self._single:
            return _Resp(matching[0] if matching else None)
        return _Resp(matching)


class _Bucket:
    def __init__(self, objects, signed_requests, fail=False):
        self._objects = objects
        self._signed_requests = signed_requests
        self._fail = fail

    def exists(self, path):
        if self._fail:
            raise RuntimeError("storage unavailable")
        return path in self._objects

    def create_signed_url(self, path, expires_in):
        if self._fail:
            raise RuntimeError("storage unavailable")
        self._signed_requests.append((path, expires_in))
        if path not in self._objects:
            return {"signedURL": None}
        return {"signedURL": f"https://storage.test/object/{path}?token=synthetic"}


class _Storage:
    def __init__(self, objects, signed_requests, fail=False):
        self.objects = objects
        self.signed_requests = signed_requests
        self.fail = fail

    def from_(self, bucket):
        assert bucket == "fabrication-drawings"
        return _Bucket(self.objects, self.signed_requests, fail=self.fail)


class _Client:
    def __init__(self, tables):
        self.tables = tables
        self.objects = {}
        self.signed_requests = []
        self.storage_fails = False
        self.storage = None

    def table(self, name):
        return _Query(self.tables.get(name, []))

    def build_storage(self):
        self.storage = _Storage(self.objects, self.signed_requests,
                                fail=self.storage_fails)
        return self.storage


def _project(project_id=PROJECT, owner=OWNER):
    return {"id": project_id, "user_id": owner, "status": "review"}


def _item(**overrides):
    row = {
        "project_id": PROJECT,
        "review_revision": 2,
        "review_package_id": PACKAGE,
        "review_instance_id": None,
        "connection_id": PACKAGE,
        "output_status": "GENERATED",
        "verification_status": "VERIFIED",
    }
    row.update(overrides)
    return row


def _snapshot(**overrides):
    row = {"project_id": PROJECT, "review_revision": 2, "review_instance_id": None}
    row.update(overrides)
    return row


def _legacy_path():
    return f"{OWNER}/{PROJECT}/{PACKAGE}/fabrication.pdf"


def _instance_path():
    segment = f"package-r2-i{INSTANCE}-{PACKAGE}"
    return f"{OWNER}/{PROJECT}/{segment}/fabrication.pdf"


def _install(monkeypatch, *, projects=None, items=None, snapshots=None,
             objects=None, storage_fails=False):
    tokens = auth.install(monkeypatch, types.SimpleNamespace(main=main))
    client = _Client({
        "projects": projects if projects is not None else [_project()],
        "connection_review_items": items if items is not None else [_item()],
        "connection_review_snapshots": snapshots if snapshots is not None else [_snapshot()],
    })
    client.objects = dict(objects if objects is not None else {_legacy_path(): b"%PDF-1.5\n"})
    client.storage_fails = storage_fails
    client.build_storage()
    monkeypatch.setattr(main, "supabase", client)
    monkeypatch.setattr(source, "supabase", client)
    return tokens, client


def _get(client, *, revision=2, package=PACKAGE, connection=None, project=PROJECT,
         headers=None):
    params = {"review_revision": revision, "review_package_id": package}
    if connection is not None:
        params["connection_id"] = connection
    return client.get(
        f"/production/review/{project}/fabrication-artifact",
        params=params,
        headers=headers or {},
    )


def test_authorised_owner_gets_a_short_lived_signed_url(monkeypatch):
    tokens, store = _install(monkeypatch)
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema"] == "steelspec-fabrication-artifact-access-1"
    assert body["project_id"] == PROJECT
    assert body["review_revision"] == 2
    assert body["review_package_id"] == PACKAGE
    assert body["connection_id"] == PACKAGE
    assert body["output_status"] == "GENERATED"
    assert body["verification_status"] == "VERIFIED"
    assert body["filename"] == "fabrication.pdf"
    assert body["content_type"] == "application/pdf"
    assert body["expires_in_seconds"] == 120
    assert 30 <= body["expires_in_seconds"] <= 300
    assert body["signed_url"].startswith("https://storage.test/object/")
    assert body["engineering_approval"] is False
    assert body["fabrication_ready"] is False
    assert body["reference_basis"] == "DERIVED_FROM_RECORDED_REVIEW_ITEM"
    assert "durable_path" not in body
    assert "storage.test/object/" in body["signed_url"]
    assert store.signed_requests == [(_legacy_path(), 120)]
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_instance_scoped_artifact_uses_the_instance_segment(monkeypatch):
    tokens, store = _install(
        monkeypatch,
        items=[_item(review_instance_id=INSTANCE)],
        snapshots=[_snapshot(review_instance_id=INSTANCE)],
        objects={_instance_path(): b"%PDF-1.5\n"},
    )
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review_instance_id"] == INSTANCE
    assert body["signed_url"]
    assert store.signed_requests == [(_instance_path(), 120)]


def test_unauthenticated_request_is_401(monkeypatch):
    _install(monkeypatch)
    response = _get(TestClient(main.app))
    assert response.status_code == 401


def test_another_workspace_member_may_read_the_artifact(monkeypatch):
    """M1.1.1 — the caller need not own the project. The recorded owner is still
    the one whose storage namespace the artifact path is derived from."""
    tokens, store = _install(monkeypatch)
    response = _get(TestClient(main.app), headers=tokens.headers(OTHER_OWNER))
    assert response.status_code == 200, response.text
    assert response.json()["signed_url"].startswith("https://storage.test/object/")
    assert store.signed_requests == [(_legacy_path(), 120)]


def test_cross_project_selector_never_reads_another_projects_artifact(monkeypatch):
    # Project B exists, but the row/object belong to project A. The project-B
    # selector finds no row for B, so no path and no signed URL are produced.
    tokens, store = _install(
        monkeypatch,
        projects=[_project(), _project(OTHER_PROJECT, OTHER_OWNER)],
    )
    response = _get(
        TestClient(main.app),
        project=OTHER_PROJECT,
        headers=tokens.headers(OTHER_OWNER),
    )
    assert response.status_code == 404, response.text
    assert response.json()["detail"]["refusal"] == "FABRICATION_ARTIFACT_NOT_FOUND"
    assert store.signed_requests == []


def test_unknown_revision_or_package_is_404(monkeypatch):
    tokens, store = _install(monkeypatch)
    client = TestClient(main.app)
    missing_revision = _get(client, revision=99, headers=tokens.headers(OWNER))
    missing_package = _get(client, package="NO-SUCH-PACKAGE", headers=tokens.headers(OWNER))
    assert missing_revision.status_code == 404
    assert missing_package.status_code == 404
    assert store.signed_requests == []


def test_blocked_output_is_409(monkeypatch):
    tokens, store = _install(
        monkeypatch,
        items=[_item(output_status="BLOCKED_CONFIRMATION", verification_status="NO_ARTIFACT")],
    )
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == "FABRICATION_ARTIFACT_NOT_GENERATED"
    assert store.signed_requests == []


def test_unverified_output_is_409(monkeypatch):
    tokens, store = _install(
        monkeypatch,
        items=[_item(verification_status="FAILED")],
    )
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == "FABRICATION_ARTIFACT_NOT_VERIFIED"
    assert store.signed_requests == []


def test_connection_mismatch_is_409(monkeypatch):
    tokens, store = _install(monkeypatch)
    response = _get(
        TestClient(main.app),
        connection="A-DIFFERENT-CONNECTION",
        headers=tokens.headers(OWNER),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == \
        "FABRICATION_ARTIFACT_CONNECTION_MISMATCH"
    assert store.signed_requests == []


def test_item_and_snapshot_instance_disagreement_is_409(monkeypatch):
    tokens, store = _install(
        monkeypatch,
        items=[_item(review_instance_id=INSTANCE)],
        snapshots=[_snapshot(review_instance_id=OTHER_INSTANCE)],
    )
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == \
        "FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT"
    assert store.signed_requests == []


def test_arbitrary_path_or_bucket_query_is_refused(monkeypatch):
    tokens, store = _install(monkeypatch)
    client = TestClient(main.app)
    for extra in (
        {"path": "../../other-project/fabrication.pdf"},
        {"bucket": "uploads"},
        {"key": "x"},
    ):
        response = client.get(
            ROUTE,
            params={"review_revision": 2, "review_package_id": PACKAGE, **extra},
            headers=tokens.headers(OWNER),
        )
        assert response.status_code == 422, extra
    assert store.signed_requests == []


def test_a_manipulated_recorded_package_is_refused_before_storage(monkeypatch):
    tokens, store = _install(
        monkeypatch,
        items=[_item(review_package_id="../escape")],
        snapshots=[_snapshot()],
    )
    response = _get(TestClient(main.app), package="../escape", headers=tokens.headers(OWNER))
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == \
        "FABRICATION_ARTIFACT_IDENTITY_REFUSED"
    assert store.signed_requests == []


def test_missing_object_is_404(monkeypatch):
    tokens, store = _install(monkeypatch, objects={})
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 404
    assert response.json()["detail"]["refusal"] == "FABRICATION_ARTIFACT_OBJECT_MISSING"
    assert store.signed_requests == []


def test_storage_failure_is_503(monkeypatch):
    tokens, store = _install(monkeypatch, storage_fails=True)
    response = _get(TestClient(main.app), headers=tokens.headers(OWNER))
    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == \
        "FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE"
    assert store.signed_requests == []


def test_a_long_lived_url_is_refused(monkeypatch):
    import app.production_fabrication_artifact_access as access

    tokens, store = _install(monkeypatch)
    with pytest.raises(access.FabricationArtifactRefused) as refused:
        access.resolve_and_sign(
            project_row=_project(),
            review_revision=2,
            review_package_id=PACKAGE,
            connection_id=None,
            client=store,
            expires_in=3600,
        )
    assert refused.value.code == "FABRICATION_ARTIFACT_INPUT_REFUSED"
    assert store.signed_requests == []


def test_route_has_no_write_path_and_returns_no_path(monkeypatch):
    import app.production_fabrication_artifact_access as access
    import inspect

    source_code = inspect.getsource(access)
    for forbidden in ("upload(", "remove(", "delete(", "create_bucket", ".update(",
                      ".insert(", "drop table", "create policy"):
        assert forbidden not in source_code, forbidden
    assert "create_signed_url" in source_code
    assert "exists(" in source_code

    tokens, _ = _install(monkeypatch)
    body = _get(TestClient(main.app), headers=tokens.headers(OWNER)).json()
    assert "durable_path" not in body
    assert "bucket" not in body
