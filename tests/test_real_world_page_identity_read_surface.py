"""THE PER-PAGE DRAWING-IDENTITY READ SURFACE — recorded capture identity for one page.

WHAT THIS PROVES
================
`page_identities_for_document` exposes the SAME recorded page mappings the source-scope
resolver reads: each page's own `drawing_number`, `revision` and `parse_failed`. It never
borrows the drawing row's first-page number, never invents a page and never repairs an
absent field.

The authenticated review read (`GET /production/review/{project_id}/review`) adds that
block as `page_captures` ONLY for a document-scoped request, after authorization and the
project's own document check. The existing unscoped response is unchanged.

WHAT IS SYNTHETIC HERE
======================
The store is the existing in-process Sarsfield fixture (ASSY pages 1-7, each with its own
drawing number), not the live FITS project. The route tests double the project store, the
composition and the page-identity reader at their existing seams; they do not read a live
project, DB or Storage. This file does NOT establish the identity of the live FITS page-37
capture.
"""
from __future__ import annotations

import pytest

from app.production_assembly_schedule import (
    SourceDocumentAddress,
    SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH,
    ScheduleScopeRefused,
    page_identities_for_document,
    resolve_source_document_scope,
)
from tests.test_real_world_assembly_schedule_source import PROJECT
from tests.test_real_world_schedule_scope_package import (
    ASSY_DOCUMENT_ID,
    _store,
    _stored_page,
)
from tests.test_real_world_e2e001a_review_read_contract import (  # noqa: F401 — fixtures
    PROJECT as REVIEW_PROJECT,
    production,
    surface,
)

PROJECT_ID = PROJECT
DOCUMENT = ASSY_DOCUMENT_ID


# ======================================================================================
# 1. THE RECORDED MAP — per page, never page 1's number.
# ======================================================================================
class TestPageIdentities:
    def test_each_page_carries_its_own_recorded_drawing_number(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_store())
        assert block["document_id"] == DOCUMENT
        assert block["drawing_id"] == "drawing-assy"
        assert block["ambiguous"] is False
        by_page = {page["page_number"]: page for page in block["pages"]}
        assert by_page[1]["drawing_number"] == "A001"
        assert by_page[7]["drawing_number"] == "A007"
        assert by_page[1]["revision"] == by_page[7]["revision"] == "2"
        assert by_page[1]["parse_failed"] is False
        assert by_page[7]["parse_failed"] is False

    def test_the_page_7_identity_is_not_the_page_1_identity(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_store())
        by_page = {page["page_number"]: page for page in block["pages"]}
        assert by_page[7]["drawing_number"] != by_page[1]["drawing_number"]
        # The drawing-row level number is page 1's; it is not used for page 7.
        from app.production_assembly_schedule import recorded_documents_for_project
        documents = recorded_documents_for_project(
            PROJECT_ID, repository=_store(), with_document_identity=True)
        assert documents[0].drawing_number == "A001"

    def test_an_unrecorded_page_is_absent_not_invented(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_store())
        assert {page["page_number"] for page in block["pages"]} == set(range(1, 8))
        assert all(page["page_number"] != 8 for page in block["pages"])

    def test_a_parse_failed_capture_keeps_its_own_absent_identity(self):
        store = _store()
        page = _stored_page(store, page_number=7)
        page["parse_failed"] = True
        page["drawing_number"] = None
        page["revision"] = None
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=store)
        by_page = {entry["page_number"]: entry for entry in block["pages"]}
        assert by_page[7]["parse_failed"] is True
        assert by_page[7]["drawing_number"] is None
        assert by_page[7]["revision"] is None

    def test_multiple_lineages_without_a_selection_are_ambiguous(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT,
            repository=_store(two_assy_lineages=True))
        assert block["ambiguous"] is True
        assert block["drawing_id"] is None
        assert block["pages"] == []

    def test_a_selected_lineage_is_the_one_reported(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT,
            repository=_store(
                two_assy_lineages=True,
                selected={DOCUMENT: "drawing-assy-b"},
            ))
        assert block["ambiguous"] is False
        assert block["drawing_id"] == "drawing-assy-b"
        assert {page["page_number"] for page in block["pages"]} == set(range(1, 8))

    def test_a_document_with_no_recorded_reading_returns_no_pages(self):
        block = page_identities_for_document(
            PROJECT_ID, "document-not-recorded", repository=_store())
        assert block["document_id"] == "document-not-recorded"
        assert block["ambiguous"] is False
        assert block["drawing_id"] is None
        assert block["pages"] == []


# ======================================================================================
# 2. THE RESOLVER STILL BINDS THE PAGE, NOT THE DRAWING ROW.
# ======================================================================================
class TestResolverStillPageBound:
    def test_page_7_resolves_a007_and_page_1_resolves_a001(self):
        store = _store()
        page_7 = resolve_source_document_scope(
            PROJECT_ID,
            SourceDocumentAddress(DOCUMENT, (7,)),
            repository=store,
        )
        page_1 = resolve_source_document_scope(
            PROJECT_ID,
            SourceDocumentAddress(DOCUMENT, (1,)),
            repository=store,
        )
        assert (page_7.drawing_number, page_7.revision) == ("A007", "2")
        assert (page_1.drawing_number, page_1.revision) == ("A001", "2")

    def test_a_page_1_assertion_of_a007_is_refused(self):
        with pytest.raises(ScheduleScopeRefused) as caught:
            resolve_source_document_scope(
                PROJECT_ID,
                SourceDocumentAddress(DOCUMENT, (1,), drawing_number="A007"),
                repository=_store(),
            )
        assert caught.value.code == SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH


# ======================================================================================
# 3. THE AUTHENTICATED READ ROUTE — scoped only, authorized first.
# ======================================================================================
ROUTE = f"/production/review/{REVIEW_PROJECT}/review"
DOC = "document-scoped"
BLOCK = {
    "document_id": DOC,
    "drawing_id": "drawing-scoped",
    "ambiguous": False,
    "pages": [
        {"page_number": 1, "drawing_number": "CL002", "revision": "2",
         "parse_failed": False},
        {"page_number": 37, "drawing_number": "PL036", "revision": "2",
         "parse_failed": False},
    ],
}


def _scoped_identity_surface(surface, monkeypatch, calls):
    monkeypatch.setattr(
        surface.production.main, "review_documents",
        lambda project_id: [{
            "document_id": DOC,
            "file_name": "FITS.pdf",
            "has_readings": True,
        }],
    )

    def identity(project_id, document_id):
        calls.append((project_id, document_id))
        return BLOCK

    monkeypatch.setattr(
        surface.production.main, "page_identities_for_document", identity)


class TestAuthenticatedReadRoute:
    def test_a_scoped_read_carries_the_page_capture_identity(self, surface, monkeypatch):
        calls: list = []
        _scoped_identity_surface(surface, monkeypatch, calls)
        response = surface.http.get(ROUTE, params={"document_id": DOC})
        assert response.status_code == 200, response.text
        assert response.json()["page_captures"] == BLOCK
        assert calls == [(REVIEW_PROJECT, DOC)]

    def test_an_unscoped_read_does_not_claim_any_page_identity(self, surface):
        response = surface.http.get(ROUTE)
        assert response.status_code == 200, response.text
        assert "page_captures" not in response.json()

    def test_authentication_runs_before_the_page_identity_read(
            self, surface, monkeypatch):
        """M1.1.1 — authentication still precedes every read. Project ownership is no
        longer a refusal, so an authenticated workspace member reaches the page identity
        read for the PATH's project and document."""
        calls: list = []
        _scoped_identity_surface(surface, monkeypatch, calls)
        assert surface.bare.get(ROUTE, params={"document_id": DOC}).status_code == 401
        assert calls == []
        assert surface.foreign.get(ROUTE, params={"document_id": DOC}).status_code == 401
        assert calls == []
        assert surface.other.get(ROUTE, params={"document_id": DOC}).status_code == 200
        assert calls == [(REVIEW_PROJECT, DOC)]

    def test_a_document_outside_the_project_is_refused_before_the_read(
            self, surface, monkeypatch):
        calls: list = []
        _scoped_identity_surface(surface, monkeypatch, calls)
        response = surface.http.get(
            ROUTE, params={"document_id": "document-elsewhere"})
        assert response.status_code == 404
        assert calls == []
