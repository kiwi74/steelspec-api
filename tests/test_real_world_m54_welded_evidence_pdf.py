"""M54 — AUTHENTICATED WELDED-EVIDENCE PDF RETRIEVAL.

WHAT THIS PROVES
================
The M53 metadata route is unchanged; a separate authenticated GET returns the EXACT verified
PDF bytes for one authorized project/revision/package, after the same M51A reconstruction and
integrity checks. The download route writes nothing, returns no hex or path, and uses a safe,
deterministic filename.

WHAT THIS DOES NOT PROVE
========================
No live database or live authenticated deployment is contacted. All database reads are
in-memory doubles; the artifact/evidence fixture is synthetic. The live SQL path was verified
separately in M52D, and the authenticated route remains a mocked/isolated proof here.
"""
from __future__ import annotations

import dataclasses
import json
import re
import types
from pathlib import Path

import pytest

from app.production_welded_evidence import welded_evidence_filename
from tests import production_review_auth as auth
from tests.test_real_world_j47_production_review_route import OWNER, PROJECT
from tests.test_real_world_m50_production_welded_routing import INSTANCE_ID, PACKAGE_ID
from tests.test_real_world_m51a_welded_review_evidence import (
    _evidence,
    _read_row,
    _snapshot,
)
from tests.test_real_world_m53_authenticated_welded_evidence import (
    OTHER_PROJECT,
    SAME_OWNER_OTHER_PROJECT,
    SOMEONE_ELSE,
    _FilteringEvidenceClient,
    _ProjectsClient,
    _url as _metadata_url,
)

REPO = Path(__file__).resolve().parent.parent


def _artifact_url(project_id=PROJECT, package_id=PACKAGE_ID, revision=1):
    return (
        f"/production/review/{project_id}/connections/{package_id}"
        f"/welded-evidence/artifact?review_revision={revision}"
    )


@pytest.fixture(scope="module")
def production():
    """The real application modules, imported once; live clients are denied per test."""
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
        evidence=evidence,
        database=database,
        projects=projects,
        http=TestClient(production.main.app, headers=tokens.headers(OWNER)),
        bare=TestClient(production.main.app),
        other=TestClient(production.main.app, headers=tokens.headers(SOMEONE_ELSE)),
        foreign=TestClient(
            production.main.app,
            headers={"Authorization": f"Bearer {tokens.foreign_token(OWNER)}"},
        ),
        url=_artifact_url(),
        metadata_url=_metadata_url(),
        monkeypatch=monkeypatch,
        tokens=tokens,
    )


# ======================================================================================
# 1. Authorised download returns the exact verified bytes and safe headers.
# ======================================================================================
class TestDownload:
    def test_the_owner_downloads_the_exact_verified_pdf(self, surface):
        response = surface.http.get(surface.url)
        assert response.status_code == 200, response.text
        assert response.content == surface.evidence.artifact_bytes
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-length"] == str(len(surface.evidence.artifact_bytes))
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "private, no-store"
        disposition = response.headers["content-disposition"]
        assert disposition == (
            f'attachment; filename="welded-review-evidence-{PACKAGE_ID}-rev1.pdf"'
        )
        # No internal bytes/paths leak through headers or a JSON body.
        headers = json.dumps(dict(response.headers))
        assert "artifact_bytes" not in headers
        assert "artifact_path" not in headers
        assert "/tmp" not in headers

    def test_the_metadata_route_still_returns_the_same_identity(self, surface):
        metadata = surface.http.get(surface.metadata_url)
        assert metadata.status_code == 200
        body = metadata.json()
        assert body["artifact"]["sha256"] == surface.evidence.artifact_sha256
        assert body["artifact"]["size_bytes"] == len(surface.evidence.artifact_bytes)
        assert body["review_revision"] == 1
        assert body["reviewer_id"] == OWNER

    def test_the_download_and_metadata_agree(self, surface):
        metadata = surface.http.get(surface.metadata_url).json()
        artifact = surface.http.get(surface.url)
        assert metadata["artifact"]["sha256"] == surface.evidence.artifact_sha256
        assert artifact.content == surface.evidence.artifact_bytes


# ======================================================================================
# 2. Authentication and cross-project scoping.
# ======================================================================================
class TestAuthorization:
    def test_no_token_is_401(self, surface):
        assert surface.bare.get(surface.url).status_code == 401

    def test_a_foreign_token_is_401(self, surface):
        assert surface.foreign.get(surface.url).status_code == 401

    def test_another_workspace_member_reads_the_exact_verified_bytes(self, surface):
        """M1.1.1 — a workspace member may download evidence another member recorded;
        the bytes returned are the recorded artifact's exact verified bytes."""
        response = surface.other.get(surface.url)

        assert response.status_code == 200, response.text
        assert response.content == surface.evidence.artifact_bytes
        assert [call[0] for call in surface.database.rpc_calls] == [
            "read_welded_review_evidence"]

    def test_an_unknown_project_is_404(self, surface):
        response = surface.http.get(
            _artifact_url("22222222-3333-4444-8555-666666666666"))
        assert response.status_code == 404
        assert surface.database.rpc_calls == []

    def test_another_projects_evidence_is_refused(self, surface):
        # M1.1.1 — the project is readable, but the evidence is scoped to the project in
        # the URL; a project with no recorded evidence at this revision is a 404.
        assert surface.http.get(_artifact_url(OTHER_PROJECT)).status_code == 404
        assert surface.http.get(
            _artifact_url(SAME_OWNER_OTHER_PROJECT)).status_code == 404


# ======================================================================================
# 3. Wrong revision/package and missing evidence.
# ======================================================================================
class TestAddressScope:
    def test_a_wrong_revision_is_404(self, surface):
        response = surface.http.get(_artifact_url(revision=2))
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE"

    def test_a_wrong_package_is_404(self, surface):
        response = surface.http.get(_artifact_url(package_id="RP-OTHER"))
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE"

    def test_missing_evidence_is_404(self, surface):
        surface.database.read_rows = []
        response = surface.http.get(surface.url)
        assert response.status_code == 404
        assert response.json()["detail"]["refusal"] == "WELDED_EVIDENCE_REFUSED_MISSING_EVIDENCE"


# ======================================================================================
# 4. Tampering fails closed and returns no PDF bytes.
# ======================================================================================
class TestTampering:
    def test_modified_bytes_are_409_and_no_pdf_is_returned(self, surface):
        tampered = dataclasses.replace(
            surface.evidence,
            artifact_bytes=surface.evidence.artifact_bytes[:-1] + b"X",
        )
        surface.database.read_rows = [_read_row(tampered)]
        response = surface.http.get(surface.url)
        assert response.status_code == 409
        assert response.headers["content-type"].startswith("application/json")
        assert response.content != tampered.artifact_bytes
        assert b"%PDF" not in response.content
        assert response.json()["detail"]["refusal"] == "WELDED_EVIDENCE_REFUSED_HASH_MISMATCH"

    def test_an_altered_specification_is_409(self, surface):
        row = dict(surface.database.read_rows[0])
        spec = dict(row["welded_specification"])
        spec["joint_type"] = "T_JOINT_45"
        row["welded_specification"] = spec
        surface.database.read_rows = [row]
        response = surface.http.get(surface.url)
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == "WELDED_EVIDENCE_REFUSED_SPEC_MISMATCH"
        assert b"%PDF" not in response.content


# ======================================================================================
# 5. Filename safety is deterministic.
# ======================================================================================
class TestFilename:
    def test_the_normal_filename_is_deterministic(self):
        assert welded_evidence_filename(PACKAGE_ID, 1) == (
            f"welded-review-evidence-{PACKAGE_ID}-rev1.pdf")

    def test_unsafe_characters_cannot_escape_the_header(self):
        name = welded_evidence_filename('../../etc/passwd"\\\n', 2)
        assert re.fullmatch(r"welded-review-evidence-[A-Za-z0-9._-]+-rev2\.pdf", name)
        for bad in ("/", "\\", '"', "\n", ".."):
            assert bad not in name
        assert len(name) <= 120


# ======================================================================================
# 6. Both routes are read-only.
# ======================================================================================
class TestReadOnly:
    def test_download_and_metadata_perform_no_write(self, surface):
        assert surface.http.get(surface.url).status_code == 200
        assert surface.http.get(surface.metadata_url).status_code == 200
        assert surface.projects.writes == []
        assert surface.database.writes == []
        names = [name for name, _ in surface.database.rpc_calls]
        assert "record_connection_review_snapshot_with_welded_evidence" not in names
        assert "record_connection_review_snapshot" not in names

    def test_the_routes_name_no_writer_claim_pointer_or_upload(self):
        source = (REPO / "app" / "main.py").read_text()
        for function in (
            "production_welded_evidence_read",
            "production_welded_evidence_artifact",
        ):
            start = source.index(f"def {function}")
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
                assert forbidden not in body, (function, forbidden)
