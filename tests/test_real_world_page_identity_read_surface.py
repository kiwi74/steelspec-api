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
The page-capture store is a small in-process double built from the capture module's own
`capture_rows` helper, with synthetic pages. The route tests use the existing review-read
test surface (real authorization, real wire, doubled composition and store). They do NOT
read a live project, DB or Storage, and this file does NOT establish the identity of the
live FITS page-37 capture.
"""
from __future__ import annotations

import os
import types

# Placeholders, because app.config reads its environment at import time. They are not
# credentials and grant access to nothing.
os.environ.setdefault("SUPABASE_URL", "https://page-identity.test.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "page-identity-placeholder-not-a-credential",
)

import pytest  # noqa: E402

from app.engineering_data.page_extraction_capture import capture_rows  # noqa: E402
from app.production_assembly_schedule import page_identities_for_document  # noqa: E402
from tests.test_real_world_e2e001a_review_read_contract import (  # noqa: E402,F401
    PROJECT as REVIEW_PROJECT,
    production,
    surface,
)

PROJECT_ID = "project-page-identity"
DOCUMENT = "document-page-identity"
DRAWING_A = "drawing-page-identity-a"
DRAWING_B = "drawing-page-identity-b"


# ======================================================================================
# A synthetic store shaped the way `recorded_documents_for_project` reads one.
# ======================================================================================
class _Store:
    def __init__(self, *, drawings=(), captures=None, selected=None, project=True):
        self.drawings = list(drawings)
        self.captures = dict(captures or {})
        self.selected = dict(selected or {})
        self.project = project

    def get_project(self, project_id):
        return {"id": project_id} if self.project else None

    def drawing_sets_for_project(self, project_id):
        return [{"id": "set-page-identity"}] if self.drawings else []

    def drawings_for_drawing_set(self, drawing_set_id):
        return list(self.drawings)

    def page_extraction_captures_for_drawing(self, drawing_id):
        return list(self.captures.get(drawing_id, []))

    def selected_drawing_id_for_document(self, document_id):
        return self.selected.get(document_id)


def _drawing(drawing_id, document_id=DOCUMENT):
    return {
        "id": drawing_id,
        "drawing_set_id": "set-page-identity",
        "file_name": f"{drawing_id}.pdf",
        "page_count": 2,
        "document_id": document_id,
    }


def _page(number, drawing_number, revision="2", parse_failed=False):
    return {
        "page_number": number,
        "drawing_number": drawing_number,
        "revision": revision,
        "parse_failed": parse_failed,
        "raw_members": [],
        "raw_connections": [],
    }


def _rows(drawing_id, pages):
    rows = capture_rows(
        pages,
        analysis_run_id=f"run-{drawing_id}",
        drawing_id=drawing_id,
        drawing_set_id="set-page-identity",
        project_id=PROJECT_ID,
        model="synthetic-page-identity-fixture",
    )
    # captured_at is the store's own column; the capture builder deliberately does not
    # invent it. These synthetic rows carry a fixed, distinguishable instant.
    for index, row in enumerate(rows, start=1):
        row["captured_at"] = f"2026-01-01T00:00:{index:02d}+00:00"
    return rows


def _single_lineage_store():
    return _Store(
        drawings=[_drawing(DRAWING_A)],
        captures={
            DRAWING_A: _rows(DRAWING_A, [
                _page(1, "CL002"),
                _page(7, "A007"),
            ]),
        },
    )


# ======================================================================================
# 1. THE RECORDED MAP — per page, never page 1's number.
# ======================================================================================
class TestPageIdentities:
    def test_each_page_carries_its_own_recorded_drawing_number(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_single_lineage_store())
        assert block["document_id"] == DOCUMENT
        assert block["drawing_id"] == DRAWING_A
        assert block["ambiguous"] is False
        by_page = {page["page_number"]: page for page in block["pages"]}
        assert by_page[1]["drawing_number"] == "CL002"
        assert by_page[7]["drawing_number"] == "A007"
        assert by_page[1]["revision"] == by_page[7]["revision"] == "2"
        assert by_page[1]["parse_failed"] is False
        assert by_page[7]["parse_failed"] is False

    def test_the_page_7_identity_is_not_the_page_1_identity(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_single_lineage_store())
        by_page = {page["page_number"]: page for page in block["pages"]}
        assert by_page[7]["drawing_number"] != by_page[1]["drawing_number"]
        assert by_page[1]["drawing_number"] == "CL002"

    def test_an_unrecorded_page_is_absent_not_invented(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_single_lineage_store())
        assert {page["page_number"] for page in block["pages"]} == {1, 7}

    def test_a_parse_failed_capture_keeps_its_own_absent_identity(self):
        store = _Store(
            drawings=[_drawing(DRAWING_A)],
            captures={
                DRAWING_A: _rows(DRAWING_A, [
                    _page(1, "CL002"),
                    _page(7, None, revision=None, parse_failed=True),
                ]),
            },
        )
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=store)
        by_page = {entry["page_number"]: entry for entry in block["pages"]}
        assert by_page[7]["parse_failed"] is True
        assert by_page[7]["drawing_number"] is None
        assert by_page[7]["revision"] is None

    def test_multiple_lineages_without_a_selection_are_ambiguous(self):
        store = _Store(
            drawings=[_drawing(DRAWING_A), _drawing(DRAWING_B)],
            captures={
                DRAWING_A: _rows(DRAWING_A, [_page(1, "A001")]),
                DRAWING_B: _rows(DRAWING_B, [_page(1, "B001")]),
            },
        )
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=store)
        assert block["ambiguous"] is True
        assert block["drawing_id"] is None
        assert block["pages"] == []

    def test_a_selected_lineage_is_the_one_reported(self):
        store = _Store(
            drawings=[_drawing(DRAWING_A), _drawing(DRAWING_B)],
            captures={
                DRAWING_A: _rows(DRAWING_A, [_page(1, "A001")]),
                DRAWING_B: _rows(DRAWING_B, [_page(1, "B001")]),
            },
            selected={DOCUMENT: DRAWING_B},
        )
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=store)
        assert block["ambiguous"] is False
        assert block["drawing_id"] == DRAWING_B
        assert block["pages"][0]["drawing_number"] == "B001"

    def test_a_selection_that_is_not_this_document_is_ambiguous(self):
        store = self._selected_foreign_store()
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=store)
        assert block["ambiguous"] is True
        assert block["drawing_id"] is None
        assert block["pages"] == []

    def _selected_foreign_store(self):
        return _Store(
            drawings=[_drawing(DRAWING_A)],
            captures={DRAWING_A: _rows(DRAWING_A, [_page(1, "A001")])},
            selected={DOCUMENT: "drawing-elsewhere"},
        )

    def test_a_document_with_no_recorded_reading_returns_no_pages(self):
        block = page_identities_for_document(
            PROJECT_ID, "document-not-recorded",
            repository=_single_lineage_store())
        assert block["document_id"] == "document-not-recorded"
        assert block["ambiguous"] is False
        assert block["drawing_id"] is None
        assert block["pages"] == []

    def test_the_read_surface_shape_is_the_frontend_contract(self):
        block = page_identities_for_document(
            PROJECT_ID, DOCUMENT, repository=_single_lineage_store())
        assert set(block) == {"document_id", "drawing_id", "ambiguous", "pages"}
        assert set(block["pages"][0]) == {
            "page_number", "drawing_number", "revision", "parse_failed",
        }
        # `drawing_id` is nullable by contract: an ambiguous block states no lineage.
        ambiguous = page_identities_for_document(
            PROJECT_ID, DOCUMENT,
            repository=_Store(
                drawings=[_drawing(DRAWING_A), _drawing(DRAWING_B)],
                captures={
                    DRAWING_A: _rows(DRAWING_A, [_page(1, "A001")]),
                    DRAWING_B: _rows(DRAWING_B, [_page(1, "B001")]),
                },
            ),
        )
        assert ambiguous["ambiguous"] is True
        assert ambiguous["drawing_id"] is None
        assert set(ambiguous) == {"document_id", "drawing_id", "ambiguous", "pages"}


# ======================================================================================
# 2. THE AUTHENTICATED READ ROUTE — scoped only, authorized first.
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


@pytest.fixture
def scoped_surface(surface, monkeypatch):
    calls: list = []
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
    return types.SimpleNamespace(surface=surface, calls=calls)


class TestAuthenticatedReadRoute:
    def test_a_scoped_read_carries_the_page_capture_identity(self, scoped_surface):
        response = scoped_surface.surface.http.get(ROUTE, params={"document_id": DOC})
        assert response.status_code == 200, response.text
        assert response.json()["page_captures"] == BLOCK
        assert scoped_surface.calls == [(REVIEW_PROJECT, DOC)]

    def test_an_unscoped_read_does_not_claim_any_page_identity(self, scoped_surface):
        response = scoped_surface.surface.http.get(ROUTE)
        assert response.status_code == 200, response.text
        assert "page_captures" not in response.json()
        assert scoped_surface.calls == []

    def test_authentication_and_ownership_run_before_the_page_identity_read(
            self, scoped_surface):
        surface = scoped_surface.surface
        assert surface.bare.get(ROUTE, params={"document_id": DOC}).status_code == 401
        assert surface.other.get(ROUTE, params={"document_id": DOC}).status_code == 403
        assert surface.foreign.get(ROUTE, params={"document_id": DOC}).status_code == 401
        assert scoped_surface.calls == []

    def test_a_document_outside_the_project_is_refused_before_the_read(
            self, scoped_surface):
        response = scoped_surface.surface.http.get(
            ROUTE, params={"document_id": "document-elsewhere"})
        assert response.status_code == 404
        assert scoped_surface.calls == []
