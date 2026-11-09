"""THE SOURCE-SCOPED SHOP-DRAWING ROUTE — the real HTTP contract.

WHAT THIS PROVES
================
`GET /production/review/{project_id}/shop-drawings` accepts an OPTIONAL two-field lookup
selector (`document_id` + `page`). The server resolves the document's recorded content
SHA-256, lineage, drawing number, revision and page from the project's own records; the
caller can supply none of them. With no selector the route is the pre-existing
project-wide package. With a selector it returns the source-scoped A007 schedule and
still carries the project-wide CONFLICTED state, `project_wide_acceptance=false`, and
`INCOMPLETE` status.

Auth and ownership run before any selector is read. The response is the existing ZIP;
no member sheets, placement, READY, 7AG VERIFIED or source-byte-authenticity claim is
made.

WHAT THIS DOES NOT PROVE
========================
No engineering/dimensional verification, no 3D placement, no fabrication readiness.
Source bytes are not re-read by the route; the manifest carries the server-recorded hash.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from tests import production_review_auth as auth
from tests.test_real_world_production_shop_drawing_package import (
    OTHER,
    OWNER,
    PROJECT_ROW,
    _client,
)
from tests.test_real_world_schedule_scope_package import (  # noqa: E402
    ASSY_DOCUMENT_ID,
    ASSY_PAGE,
    ASSY_PDF,
    FABS_PDF,
    A007_ROWS,
    TOTAL_OCCURRENCES,
    _MutatingStore,
    _NoCatalogue,
    _change_member,
    _change_page,
    _expected_pages,
    _expected_scope,
    _SOURCE_PDF,
    _SOURCE_SHA,
    _source_store,
    _store,
    _unavailable_reader,
)
from app.production_assembly_schedule import NO_DECISIONS  # noqa: E402

PROJECT = PROJECT_ROW["id"]
ASSEMBLY = "A007"
ROUTE = f"/production/review/{PROJECT}/shop-drawings"


def _pinned_reader(storage_path):
    """The real pinned Sarsfield bytes the fixture store's document rows record."""
    if storage_path.endswith("ASSY.pdf"):
        return ASSY_PDF.read_bytes()
    if storage_path.endswith("FABS.pdf"):
        return FABS_PDF.read_bytes()
    raise OSError(f"no pinned source at {storage_path!r}")


@pytest.fixture()
def scope_route(monkeypatch):
    """The real application under synthetic auth, with the project-wide store doubled."""
    if not (ASSY_PDF.is_file() and FABS_PDF.is_file()):
        pytest.skip(
            "the pinned Sarsfield sources are required for the verified route; "
            f"missing under {ASSY_PDF.parent}")
    with auth.synthetic_production() as namespace:
        import app.production_shop_drawing_package as package_module

        tokens = auth.install(monkeypatch, namespace)
        store = _store()
        monkeypatch.setattr(package_module, "default_repository", lambda: store)
        monkeypatch.setattr(
            package_module, "default_section_matcher", lambda: _NoCatalogue())
        monkeypatch.setattr(
            package_module, "default_decisions_for_project",
            lambda project_id: NO_DECISIONS)
        monkeypatch.setattr(
            package_module, "default_source_reader", _pinned_reader)
        yield SimpleNamespace(
            main=namespace.main,
            package=package_module,
            tokens=tokens,
            store=store,
            client=lambda row=PROJECT_ROW, user=OWNER: _client(
                namespace.main, tokens, row, user),
        )


def _scoped_params(**overrides):
    params = {
        "assembly": ASSEMBLY,
        "document_id": ASSY_DOCUMENT_ID,
        "page": str(ASSY_PAGE),
    }
    params.update(overrides)
    return {key: value for key, value in params.items() if value is not None}


def _archive(response):
    return zipfile.ZipFile(io.BytesIO(response.content))


def _manifest(response):
    return json.loads(_archive(response).read("pilot-manifest.json"))


def _pdf_text(response):
    from pypdf import PdfReader

    archive = _archive(response)
    pdf = archive.read("A007-schedule.pdf")
    return " ".join(" ".join((page.extract_text() or "").split())
                    for page in PdfReader(io.BytesIO(pdf)).pages)


def _refusal(response):
    return response.json()["detail"]["refusal"]


# ======================================================================================
# 1. THE SCOPED ROUTE RETURNS THE A007 SCHEDULE.
# ======================================================================================
class TestTheScopedRoute:
    def test_a_valid_scope_returns_the_a007_zip(self, scope_route):
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert "A007-pilot-package.zip" in response.headers["content-disposition"]
        assert response.headers["cache-control"] == "private, no-store"

        assert _archive(response).namelist() == [
            "A007-schedule.pdf", "pilot-manifest.json"]
        manifest = _manifest(response)
        assert manifest["schema"] == "steelspec-production-shop-drawing-package-4"
        assert manifest["status"] == "INCOMPLETE"
        assert manifest["scoped_schedule_state"] == "COMPLETE"
        assert manifest["project_wide_schedule_state"] == "CONFLICTED"
        assert manifest["project_wide_acceptance"] is False
        assert manifest["assembly"]["schedule_state_qualifier"] == "SCOPE_LOCAL_ONLY"
        assert manifest["assembly"]["schedule_state"] == "COMPLETE"

        source = manifest["schedule_scope"]["source"]
        assert source["document_id"] == ASSY_DOCUMENT_ID
        assert source["drawing_number"] == "A007"
        assert source["revision"] == "2"
        assert source["page_number"] == ASSY_PAGE
        assert len(source["content_sha256"]) == 64

        rows = manifest["schedule_rows"]
        assert {row["mark"]: (row["section"], row["length_mm"], row["quantity"])
                for row in rows} == A007_ROWS
        assert sum(row["quantity"] for row in rows) == TOTAL_OCCURRENCES
        project = manifest["schedule_scope"]["project_wide"]
        assert project["schedule_state"] == "CONFLICTED"
        assert project["row_count"] == 11
        assert project["spelling_variants"] == [
            ["006x", "006X"], ["032x", "032X"], ["035x", "035X"]]
        pl038 = next(item for item in project["conflicts"] if item["mark"] == "PL038")
        assert pl038["quantity"] == 2 and len(pl038["statements"]) == 3
        codes = {item["code"] for item in manifest["blocked_items"]}
        assert "PROJECT_WIDE_SCHEDULE_CONFLICTED" in codes
        assert "MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE" in codes

    def test_the_pdf_carries_both_states_and_no_unqualified_complete(self, scope_route):
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        text = _pdf_text(response)
        assert "SCOPE SCHEDULE: COMPLETE (SCOPE-LOCAL ONLY)" in text
        assert "PROJECT-WIDE EVIDENCE: CONFLICTED" in text
        assert "PROJECT-WIDE ACCEPTANCE: NOT GRANTED" in text
        assert "COMPLETE ONLY WITHIN THIS DECLARED SOURCE SCOPE" in text
        assert "PL038" in text and "NOT SETTLED" in text
        assert "SCHEDULE STATE COMPLETE" not in text
        assert "PACKAGE STATUS READY" not in text
        assert "VERIFIED" not in text
        for mark in A007_ROWS:
            assert mark in text

    def test_repeated_scoped_requests_are_byte_identical(self, scope_route):
        first = scope_route.client().get(ROUTE, params=_scoped_params())
        second = scope_route.client().get(ROUTE, params=_scoped_params())
        assert first.status_code == second.status_code == 200
        assert first.content == second.content

    def test_the_route_performs_only_the_authorization_select(self, scope_route):
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 200
        assert [query.events[0] for query in scope_route.main.supabase.queries] == [
            "select"]

    def test_the_zip_pdf_and_manifest_digest_chain_agrees(self, scope_route):
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        archive = _archive(response)
        manifest_bytes = archive.read("pilot-manifest.json")
        manifest = json.loads(manifest_bytes)
        entry = next(item for item in manifest["artifacts"]
                     if item["artifact_kind"] == "ASSEMBLY_SCHEDULE")
        pdf = archive.read(entry["filename"])
        assert hashlib.sha256(pdf).hexdigest() == entry["sha256"]
        assert manifest_bytes == (json.dumps(manifest, indent=2, sort_keys=True)
                                  + "\n").encode("utf-8")


# ======================================================================================
# 2. NO SELECTOR KEEPS THE PROJECT-WIDE ROUTE.
# ======================================================================================
class TestNoSelector:
    def test_the_unscoped_route_remains_project_wide(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params={"assembly": ASSEMBLY})
        assert response.status_code == 200
        manifest = _manifest(response)
        assert manifest["schema"] == "steelspec-production-shop-drawing-package-1"
        assert "schedule_scope" not in manifest
        assert manifest["status"] == "INCOMPLETE"
        assert manifest["assembly"]["schedule_state"] == "CONFLICTED"
        text = _pdf_text(response)
        assert "SCHEDULE STATE CONFLICTED" in text
        assert "(SCOPE-LOCAL ONLY)" not in text
        assert "SOURCE SCOPE — DECLARED" not in text


# ======================================================================================
# 3. PARTIAL / INVALID SELECTORS FAIL CLOSED.
# ======================================================================================
class TestSelectorRefusals:
    def test_a_document_without_a_page_is_refused(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params={"assembly": ASSEMBLY, "document_id": ASSY_DOCUMENT_ID})
        assert response.status_code == 422
        assert _refusal(response) == "SOURCE_SCOPE_PAGES_REQUIRED"

    def test_a_page_without_a_document_is_refused(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params={"assembly": ASSEMBLY, "page": str(ASSY_PAGE)})
        assert response.status_code == 422
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_REQUIRED"

    def test_a_blank_document_is_refused_not_treated_as_absent(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params={"assembly": ASSEMBLY, "document_id": "",
                           "page": str(ASSY_PAGE)})
        assert response.status_code == 422
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_REQUIRED"

    @pytest.mark.parametrize("page", ["0", "-1", "abc", ""])
    def test_an_invalid_page_is_refused(self, scope_route, page):
        response = scope_route.client().get(
            ROUTE, params={"assembly": ASSEMBLY, "document_id": ASSY_DOCUMENT_ID,
                           "page": page})
        assert response.status_code == 422
        assert _refusal(response) == "SOURCE_SCOPE_PAGE_INVALID"

    def test_a_duplicated_page_parameter_is_refused(self, scope_route):
        response = scope_route.client().get(
            f"{ROUTE}?assembly={ASSEMBLY}&document_id={ASSY_DOCUMENT_ID}"
            f"&page={ASSY_PAGE}&page={ASSY_PAGE}")
        assert response.status_code == 422
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED"

    @pytest.mark.parametrize("key,value", [
        ("content_sha256", "0" * 64),
        ("revision", "1"),
        ("drawing_number", "A007"),
        ("drawing_id", "drawing-assy"),
        ("analysis_run_id", "run-assy"),
        ("pages", "7"),
        ("page_number", "7"),
        ("path", "/tmp/x"),
    ])
    def test_server_owned_or_alias_fields_are_refused(self, scope_route, key, value):
        response = scope_route.client().get(
            ROUTE, params={**_scoped_params(), key: value})
        assert response.status_code == 422
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED"

    def test_a_request_body_is_refused(self, scope_route):
        response = scope_route.client().request(
            "GET", ROUTE, params=_scoped_params(), content=b"{}")
        assert response.status_code == 422
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED"

    def test_an_unknown_document_is_a_lookup_refusal(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params=_scoped_params(document_id="document-unknown"))
        assert response.status_code == 404
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_NOT_RECORDED"

    def test_a_foreign_document_has_the_same_shape_as_unknown(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params=_scoped_params(document_id="document-other-project"))
        assert response.status_code == 404
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_NOT_RECORDED"

    def test_an_unrecorded_page_is_a_lookup_refusal(self, scope_route):
        response = scope_route.client().get(
            ROUTE, params=_scoped_params(page="99"))
        assert response.status_code == 404
        assert _refusal(response) == "SOURCE_SCOPE_PAGE_NOT_RECORDED"


# ======================================================================================
# 4. SERVER-STATE REFUSALS ARE NOT CALLER-CLAIM ERRORS.
# ======================================================================================
class TestServerStateRefusals:
    def test_a_null_content_hash_is_a_409(self, scope_route, monkeypatch):
        monkeypatch.setattr(
            scope_route.package, "default_repository", lambda: _store(assy_sha=None))
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 409
        assert _refusal(response) == "SOURCE_SCOPE_CONTENT_UNPROVEN"

    def test_an_ambiguous_lineage_is_a_409(self, scope_route, monkeypatch):
        monkeypatch.setattr(
            scope_route.package, "default_repository",
            lambda: _store(two_assy_lineages=True))
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 409
        assert _refusal(response) == "SOURCE_SCOPE_LINEAGE_AMBIGUOUS"

    def test_a_legacy_drawing_without_document_id_is_a_lookup_refusal(
            self, scope_route, monkeypatch):
        monkeypatch.setattr(
            scope_route.package, "default_repository",
            lambda: _store(link_assy_document=False))
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 404
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_NOT_RECORDED"


# ======================================================================================
# 5. AUTHORIZATION AND OWNERSHIP STILL RUN FIRST.
# ======================================================================================
class TestAuthorization:
    def test_authentication_is_required_with_a_selector(self, scope_route):
        from fastapi.testclient import TestClient

        with TestClient(scope_route.main.app) as bare:
            response = bare.get(ROUTE, params=_scoped_params())
        assert response.status_code == 401

    def test_another_workspace_member_may_read_with_a_selector(self, scope_route):
        """M1.1.1 — the caller need not own the project; a selector still names only
        a document and page of the addressed project."""
        response = scope_route.client(PROJECT_ROW, OTHER).get(
            ROUTE, params=_scoped_params())
        assert response.status_code == 200, response.text

    def test_an_unknown_project_is_refused_with_a_selector(self, scope_route):
        response = scope_route.client(None, OWNER).get(
            ROUTE, params=_scoped_params())
        assert response.status_code == 404


# ======================================================================================
# 6. THE DELIVERED ARTIFACT VERIFIES AS INTEGRITY ONLY.
# ======================================================================================
class TestDeliveredArtifactVerification:
    def test_the_route_artifact_verifies_against_the_server_scope(self, scope_route):
        from app.cad_engine.drawing_output_verification import (
            SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED,
            SCHEDULE_SEVEN_AG_NOT_APPLIED,
            SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED,
            verify_assembly_schedule_artifact,
        )

        response = scope_route.client().get(ROUTE, params=_scoped_params())
        archive = _archive(response)
        manifest_bytes = archive.read("pilot-manifest.json")
        manifest = json.loads(manifest_bytes)
        entry = next(item for item in manifest["artifacts"]
                     if item["artifact_kind"] == "ASSEMBLY_SCHEDULE")
        delivered = {name: archive.read(name) for name in archive.namelist()}
        result = verify_assembly_schedule_artifact(
            schedule_pdf_bytes=delivered[entry["filename"]],
            manifest=manifest,
            manifest_bytes=manifest_bytes,
            expected_assembly_reference=ASSEMBLY,
            expected_scope=_expected_scope(),
            expected_pages=_expected_pages(),
            # STAGE 51K4 — the route now delivers only a MATCH, so verifying that claim
            # requires the actual pinned bytes the builder read.
            source_document_bytes=ASSY_PDF.read_bytes(),
            delivered_artifact_bytes=delivered,
        )
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED
        assert result.failures == ()
        assert result.source_authenticity == SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED
        assert result.seven_ag_status == SCHEDULE_SEVEN_AG_NOT_APPLIED

    def test_tampered_route_bytes_are_refused(self, scope_route):
        from app.cad_engine.drawing_output_verification import (
            SCHEDULE_ARTIFACT_STATUS_FAILED,
            verify_assembly_schedule_artifact,
        )

        response = scope_route.client().get(ROUTE, params=_scoped_params())
        archive = _archive(response)
        manifest_bytes = archive.read("pilot-manifest.json")
        manifest = json.loads(manifest_bytes)
        entry = next(item for item in manifest["artifacts"]
                     if item["artifact_kind"] == "ASSEMBLY_SCHEDULE")
        pdf = bytearray(archive.read(entry["filename"]))
        pdf[10] ^= 0x01
        result = verify_assembly_schedule_artifact(
            schedule_pdf_bytes=bytes(pdf),
            manifest=manifest,
            manifest_bytes=manifest_bytes,
            expected_assembly_reference=ASSEMBLY,
            expected_scope=_expected_scope(),
            expected_pages=_expected_pages(),
        )
        assert result.verification_status == SCHEDULE_ARTIFACT_STATUS_FAILED
        assert any(check.code == "SCHEDULE_ARTIFACT_HASH"
                   for check in result.failures)


# ======================================================================================
# 7. STALE EVIDENCE IS REFUSED AT THE ROUTE.
# ======================================================================================
class TestStaleScope:
    def test_a_change_during_composition_is_a_409(self, scope_route, monkeypatch):
        store = _store(
            store_class=_MutatingStore,
            assy_mutate=lambda rows: _change_page(rows, revision="3"),
            assy_mutate_after=3,
        )
        monkeypatch.setattr(
            scope_route.package, "default_repository", lambda: store)
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 409
        assert _refusal(response) == "SOURCE_SCOPE_STALE"
        assert "zip" not in response.headers["content-type"]

    def test_a_change_before_the_pre_write_check_is_a_409(
            self, scope_route, monkeypatch):
        store = _store(
            store_class=_MutatingStore,
            assy_mutate=lambda rows: _change_member(rows, 7, quantity=3),
            assy_mutate_after=4,
        )
        monkeypatch.setattr(
            scope_route.package, "default_repository", lambda: store)
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 409
        assert _refusal(response) == "SOURCE_SCOPE_STALE"
        assert "zip" not in response.headers["content-type"]


class TestServerContentVerificationFailure:
    def test_a_failed_content_gate_is_a_500(self, scope_route, monkeypatch):
        import app.cad_engine.drawing_output_verification as verification
        from types import SimpleNamespace

        monkeypatch.setattr(
            verification,
            "verify_assembly_schedule_artifact",
            lambda **kwargs: SimpleNamespace(
                verification_status="FAILED", failures=()),
        )
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 500
        assert _refusal(response) == (
            "SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED")


# ======================================================================================
# 8. SOURCE-BYTE IDENTITY OVER THE REAL ROUTE.
# ======================================================================================
class TestSourceByteIdentityRoute:
    def test_matching_source_bytes_are_reported(self, scope_route, monkeypatch):
        monkeypatch.setattr(
            scope_route.package, "default_repository", lambda: _source_store())
        monkeypatch.setattr(
            scope_route.package, "default_source_reader",
            lambda path: _SOURCE_PDF)
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 200
        block = _manifest(response)["source_byte_identity"]
        assert block["status"] == "MATCH"
        assert block["computed"]["content_sha256"] == _SOURCE_SHA
        assert block["source_authenticity"] == "SOURCE_AUTHENTICITY_NOT_VERIFIED"

    def test_altered_source_bytes_are_a_409_with_no_zip(
            self, scope_route, monkeypatch):
        altered = bytearray(_SOURCE_PDF)
        altered[10] ^= 0x01
        monkeypatch.setattr(
            scope_route.package, "default_repository", lambda: _source_store())
        monkeypatch.setattr(
            scope_route.package, "default_source_reader",
            lambda path: bytes(altered))
        response = scope_route.client().get(ROUTE, params=_scoped_params())
        assert response.status_code == 409
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH"
        assert "zip" not in response.headers["content-type"]
