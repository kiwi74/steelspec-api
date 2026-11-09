"""M53 — AUTHENTICATED, READ-ONLY WELDED REVIEW EVIDENCE.

WHAT THIS PROVES
================
The production-style GET route is authorized by the SAME reviewer/project rule as the other
review routes, scopes the read to the authorized project + exact revision + package, runs the
REAL M51A repository and reconstruction against an isolated database double, and returns the
artifact identity, geometry, verification checks, topology and versions without returning the
stored bytes, a local path or any fabrication state.

The route writes nothing: no claim, no review revision, no writer RPC, no fabrication pointer
and no acceptance. The database doubles record any write attempt.

WHAT THIS DOES NOT PROVE
========================
No live database is contacted and no evidence row is inserted. Authentication is driven by
the test token/JWKS helper; the live M52D service-role round trip proved the SQL path, but
that is a separate claim. The route's behavior under real network/storage failure is not
exercised here.
"""
from __future__ import annotations

import dataclasses
import json
import types
from pathlib import Path

import pytest

import app.production_welded_evidence as evidence_route
from app.cad_engine.welded_review_evidence import (
    WELDED_EVIDENCE_REFUSED_HASH_MISMATCH,
    WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY,
    WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE,
    WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH,
    WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE,
    WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY,
)
from tests import production_review_auth as auth
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT
from tests.test_real_world_m49_reviewed_welded_integration import _mapping
from tests.test_real_world_m50_production_welded_routing import INSTANCE_ID, PACKAGE_ID
from tests.test_real_world_m51a_welded_review_evidence import (
    _FakeClient,
    _FakeResponse,
    _evidence,
    _read_row,
    _snapshot,
)

OTHER_PROJECT = "99999999-8888-4777-8666-555555555555"
SOMEONE_ELSE = "99999999-1111-4222-8333-444444444444"
SAME_OWNER_OTHER_PROJECT = "77777777-6666-4555-8444-333333333333"
ROUTE = (
    "/production/review/{project_id}/connections/{package_id}/welded-evidence"
)


def _url(project_id=PROJECT, package_id=PACKAGE_ID, revision=1):
    return (
        f"/production/review/{project_id}/connections/{package_id}/welded-evidence"
        f"?review_revision={revision}"
    )


class _Response:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


class _ProjectsQuery:
    def __init__(self, rows):
        self.rows = list(rows)
        self.filters = []
        self.single_row = False

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def single(self):
        self.single_row = True
        return self

    def execute(self):
        rows = [
            row for row in self.rows
            if all(row.get(column) == value for column, value in self.filters)
        ]
        if self.single_row:
            return _Response(rows[0] if rows else None)
        return _Response(rows)


class _ProjectsClient:
    """The projects table: SELECT only, and every attempted write is recorded and refused."""

    def __init__(self, rows):
        self.rows = rows
        self.writes = []
        self.reads = []

    def table(self, name):
        assert name == "projects", name
        self.reads.append(name)
        return _ProjectsQuery(self.rows["projects"])

    def rpc(self, *args, **kwargs):
        self.writes.append((args, kwargs))
        raise AssertionError("the evidence route attempted an RPC on the projects client")


class _FilteringEvidenceClient(_FakeClient):
    """The M51A read double, but the read RPC honours the exact project/revision/package."""

    def rpc(self, name, params):
        if name == "read_welded_review_evidence":
            self.rpc_calls.append((name, dict(params)))
            row = self.read_rows[0] if self.read_rows else None
            if row is None:
                return _FakeResponse([])
            if (
                row.get("project_id") != params.get("p_project_id")
                or row.get("review_revision") != params.get("p_review_revision")
                or row.get("review_package_id") != params.get("p_review_package_id")
            ):
                return _FakeResponse([])
            return _FakeResponse([row])
        return super().rpc(name, params)


REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def production():
    """The real application modules, imported ONCE and shared with the fixture builders.

    The app is imported under the repository's normal environment so the welded contract,
    geometry, drawing verifier and the M51A/M50 fixture helpers are the SAME module objects.
    Every live client is replaced with a refusal in each test, then the test's own in-memory
    doubles are installed; no credential is printed and no live call is made.
    """
    import dotenv

    dotenv.load_dotenv(REPO / ".env")
    import app.engineering_data.repository as repository
    import app.main as main

    return types.SimpleNamespace(main=main, repository=repository)


@pytest.fixture()
def surface(production, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    tokens = auth.install(monkeypatch, production)
    auth.deny_live_io(monkeypatch)
    auth.deny_live_clients(monkeypatch, production)

    projects = _ProjectsClient({
        "projects": [
            {"id": PROJECT, "user_id": OWNER, "name": "Synthetic", "status": "review"},
            {
                "id": OTHER_PROJECT, "user_id": SOMEONE_ELSE,
                "name": "Another owner", "status": "review",
            },
            {
                "id": SAME_OWNER_OTHER_PROJECT, "user_id": OWNER,
                "name": "Same owner, different project", "status": "review",
            },
        ]
    })
    monkeypatch.setattr(production.main, "supabase", projects)

    evidence, resolved, _record = _evidence(tmp_path)
    header, items = _snapshot(resolved).to_rows()
    header = dict(header, review_instance_id=INSTANCE_ID)
    items = [dict(item, review_instance_id=INSTANCE_ID) for item in items]
    database = _FilteringEvidenceClient(
        tables={
            "connection_review_snapshots": [header],
            "connection_review_items": items,
        },
        read_rows=[_read_row(evidence)],
    )
    import app.supabase_client as source
    monkeypatch.setattr(source, "supabase", database)

    return types.SimpleNamespace(
        production=production,
        evidence=evidence,
        snapshot_tables=database.tables,
        database=database,
        projects=projects,
        http=TestClient(production.main.app, headers=tokens.headers(OWNER)),
        bare=TestClient(production.main.app),
        other=TestClient(production.main.app, headers=tokens.headers(SOMEONE_ELSE)),
        foreign=TestClient(
            production.main.app,
            headers={"Authorization": f"Bearer {tokens.foreign_token(OWNER)}"},
        ),
        url=_url(),
        monkeypatch=monkeypatch,
        tokens=tokens,
    )


# ======================================================================================
# 1. Authorised retrieval and reconstruction.
# ======================================================================================
class TestAuthorisedRetrieval:
    def test_the_owner_reads_and_reconstructs_the_exact_evidence(self, surface):
        response = surface.http.get(surface.url)
        assert response.status_code == 200, response.text
        body = response.json()
        evidence = surface.evidence

        assert body["project_id"] == PROJECT
        assert body["review_revision"] == 1
        assert body["review_package_id"] == PACKAGE_ID
        assert body["review_instance_id"] == INSTANCE_ID
        assert body["reviewer_id"] == OWNER
        assert body["artifact"] == {
            "sha256": evidence.artifact_sha256,
            "size_bytes": evidence.artifact_size_bytes,
            "page_count": evidence.artifact_page_count,
            "format": "pdf",
            "media_type": "application/pdf",
        }
        assert body["topology"] == "T_JOINT_90"
        assert body["generator_version"] == "m48-welded-t-joint-v1"
        assert body["verifier_version"] == "m48-welded-drawing-verifier-v1"
        assert body["specification"]["connection_type"] == "WELDED"
        assert body["specification"]["review_status"] == "approved"
        assert body["geometry"]["weld_volume_mm3"] == pytest.approx(2880.0)
        assert body["verification"]["verified"] is True
        assert body["verification"]["geometry_checks"]
        assert body["verification"]["dispatch_checks"]
        assert body["verification"]["drawing_checks"]
        assert "NOT engineering approval" in body["statement"]
        assert "NOT fabrication readiness" in body["statement"]

        # Exact bytes were read and verified, but are not returned as a path or a blob.
        rendered = json.dumps(body)
        assert "artifact_bytes" not in body
        assert "artifact_bytes_hex" not in rendered
        assert "artifact_path" not in rendered
        assert str(surface.evidence.artifact_sha256) in rendered
        assert "tmp" not in rendered

    def test_the_reconstruction_keeps_the_recorded_reviewer_identity(self, surface):
        assert surface.http.get(surface.url).status_code == 200
        read_calls = [call for call in surface.database.rpc_calls
                      if call[0] == "read_welded_review_evidence"]
        assert read_calls, "the read RPC was not called"
        params = read_calls[0][1]
        assert params["p_project_id"] == PROJECT
        assert params["p_review_revision"] == 1
        assert params["p_review_package_id"] == PACKAGE_ID
        # M1.1.1 — the record's OWN reviewer is read verbatim and never re-labelled.
        assert surface.evidence.reviewer_id == OWNER
        assert surface.http.get(surface.url).json()["reviewer_id"] == OWNER


# ======================================================================================
# 2. Identity and project authorization.
# ======================================================================================
class TestAuthorization:
    def test_no_token_is_401(self, surface):
        assert surface.bare.get(surface.url).status_code == 401

    def test_a_foreign_token_is_401(self, surface):
        assert surface.foreign.get(surface.url).status_code == 401

    def test_another_workspace_member_reads_evidence_recorded_by_the_owner(self, surface):
        """M1.1.1 — evidence recorded by one workspace member is readable by another;
        the recorded reviewer id is still the owner's and is never re-labelled."""
        response = surface.other.get(surface.url)

        assert response.status_code == 200, response.text
        assert response.json()["reviewer_id"] == OWNER
        assert [call[0] for call in surface.database.rpc_calls] == [
            "read_welded_review_evidence"]

    def test_an_unknown_project_is_404(self, surface):
        response = surface.http.get(_url("22222222-3333-4444-8555-666666666666"))
        assert response.status_code == 404
        assert surface.database.rpc_calls == []

    def test_another_projects_evidence_cannot_be_reached(self, surface):
        # M1.1.1 — the caller may READ either project, but the evidence is scoped to the
        # project in the URL; a project with no recorded evidence at this revision is a
        # 404, and the read never falls back to the caller's own project.
        assert surface.http.get(_url(OTHER_PROJECT)).status_code == 404
        assert surface.http.get(_url(SAME_OWNER_OTHER_PROJECT)).status_code == 404


# ======================================================================================
# 3. Wrong revision/package and missing evidence fail closed.
# ======================================================================================
class TestAddressScope:
    def test_a_wrong_revision_is_404(self, surface):
        response = surface.http.get(_url(revision=2))
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE

    def test_a_wrong_package_is_404(self, surface):
        response = surface.http.get(_url(package_id="RP-OTHER"))
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE

    def test_missing_evidence_is_404(self, surface):
        surface.database.read_rows = []
        response = surface.http.get(surface.url)
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE


# ======================================================================================
# 4. Tampered artifacts and altered specifications fail closed.
# ======================================================================================
class TestTampering:
    def test_modified_bytes_are_409(self, surface):
        tampered = dataclasses.replace(
            surface.evidence,
            artifact_bytes=surface.evidence.artifact_bytes[:-1] + b"X",
        )
        surface.database.read_rows = [_read_row(tampered)]
        response = surface.http.get(surface.url)
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == WELDED_EVIDENCE_REFUSED_HASH_MISMATCH

    def test_an_altered_specification_is_409(self, surface):
        row = dict(surface.database.read_rows[0])
        spec = dict(row["welded_specification"])
        spec["joint_type"] = "T_JOINT_45"
        row["welded_specification"] = spec
        surface.database.read_rows = [row]
        response = surface.http.get(surface.url)
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH


# ======================================================================================
# 5. Refusal mapping (repository-level refusals) and unexpected store failure.
# ======================================================================================
@pytest.mark.parametrize("code,status", [
    (WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE, 404),
    (WELDED_EVIDENCE_REFUSED_HASH_MISMATCH, 409),
    (WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH, 409),
    (WELDED_EVIDENCE_REFUSED_UNSUPPORTED_TOPOLOGY, 409),
    (WELDED_EVIDENCE_REFUSED_INVALID_IDENTITY, 422),
    (WELDED_EVIDENCE_REFUSED_STORE_UNAVAILABLE, 503),
])
def test_repository_refusals_are_mapped_by_code(production, monkeypatch, code, status):
    from fastapi.testclient import TestClient

    tokens = auth.install(monkeypatch, production)
    auth.deny_live_io(monkeypatch)
    auth.deny_live_clients(monkeypatch, production)
    projects = _ProjectsClient({
        "projects": [
            {"id": PROJECT, "user_id": OWNER, "name": "Synthetic", "status": "review"},
        ]
    })
    monkeypatch.setattr(production.main, "supabase", projects)

    refusal_type = evidence_route.welded_evidence_contract.WeldedReviewEvidenceRefused

    def _refuse(*_args, **_kwargs):
        raise refusal_type(code, "synthetic refusal")

    monkeypatch.setattr(
        evidence_route.welded_evidence_store,
        "reconstruct_project_welded_evidence",
        _refuse,
    )
    response = TestClient(
        production.main.app, headers=tokens.headers(OWNER)
    ).get(_url())
    assert response.status_code == status
    assert response.json()["detail"]["refusal"] == code


def test_an_unexpected_store_failure_is_503_without_internal_detail(
        production, monkeypatch):
    from fastapi.testclient import TestClient

    tokens = auth.install(monkeypatch, production)
    auth.deny_live_io(monkeypatch)
    auth.deny_live_clients(monkeypatch, production)
    monkeypatch.setattr(production.main, "supabase", _ProjectsClient({
        "projects": [
            {"id": PROJECT, "user_id": OWNER, "name": "Synthetic", "status": "review"},
        ]
    }))

    def _explode(*_args, **_kwargs):
        raise RuntimeError("internal detail must not leak")

    monkeypatch.setattr(
        evidence_route.welded_evidence_store,
        "reconstruct_project_welded_evidence",
        _explode,
    )
    response = TestClient(
        production.main.app, headers=tokens.headers(OWNER)
    ).get(_url())
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["refusal"] == "WELDED_EVIDENCE_UNAVAILABLE"
    assert "internal detail" not in json.dumps(detail)


# ======================================================================================
# 6. The route is read-only.
# ======================================================================================
class TestReadOnly:
    def test_a_successful_read_performs_no_write(self, surface):
        assert surface.http.get(surface.url).status_code == 200
        assert surface.projects.writes == []
        assert surface.database.writes == []
        names = [name for name, _ in surface.database.rpc_calls]
        assert "record_connection_review_snapshot_with_welded_evidence" not in names
        assert "record_connection_review_snapshot" not in names
        assert "read_welded_review_evidence" in names

    def test_the_route_source_names_no_writer_claim_pointer_or_upload(self):
        source = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text()
        start = source.index("def production_welded_evidence_read")
        end = source.index("\n@app.", start)
        body = source[start:end]
        for forbidden in (
            "record_connection_review_snapshot_with_welded_evidence",
            "record_connection_review_snapshot(",
            "record_project_review",
            "acquire_project_review_claim",
            "record_fabrication_pointer",
            "upload_verified_artifact",
            "fab_drawings",
            "ARTIFACT_WORKING_DIR",
        ):
            assert forbidden not in body, forbidden
        assert (
            '@app.get("/production/review/{project_id}/connections/'
            '{package_id}/welded-evidence")'
        ) in source

    def test_the_route_rejects_a_non_integer_revision(self, surface):
        response = surface.http.get(
            f"/production/review/{PROJECT}/connections/{PACKAGE_ID}/welded-evidence"
            "?review_revision=not-an-int"
        )
        assert response.status_code == 422
