"""H11A — read-only project clarifications dashboard tests.

WHAT IS REAL HERE
=================
The source readings are the committed REAL Sarsfield captures in `tests/data/`:
`sarsfield_ga_page_extractions.json` and `sarsfield_fabs_page_extractions.json`.
They are stored through the genuine capture reader, and `build_source_inventory`
does the composition. The database is an in-memory read-only double.

The tests prove:
  * the dashboard is derived from the existing inventory, not a clarification store;
  * every item is marked derived/read-only and no authority is invented;
  * source document revision/SHA/page/drawing identity reaches the response;
  * no storage path and no AI value is exposed as a fact;
  * ambiguous document scope is a blocked document item, not invented candidates;
  * the route requires authentication and owner authorization and takes no selector;
  * no writer, migration, storage or AI path is involved.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.production_review.source_inventory as inventory_module
from app.engineering_data import page_extraction_capture as capture_module
from app.production_clarifications import (
    ITEM_DOCUMENT_SCOPE,
    SCHEMA,
    STATE_BLOCKED,
    build_clarifications_dashboard,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"


def load_pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def capture_rows(pages, *, drawing_id: str) -> list[dict]:
    captured = "2026-01-01T00:00:00+00:00"
    return [
        {
            "drawing_id": drawing_id,
            "drawing_set_id": "SET",
            "project_id": "P",
            "page_number": page.get("page_number"),
            "analysis_run_id": f"RUN-{drawing_id}",
            "model": "vision-model",
            "parse_failed": bool(page.get("parse_failed")),
            "payload": page,
            "captured_at": captured,
        }
        for page in pages
    ]


class FakeRepository:
    """Only the reads the inventory may perform. A write-shaped call is an error."""

    def __init__(self, *, documents=(), drawings=(), drawing_sets=(), captures=None,
                 members=(), selected=None):
        self.documents = list(documents)
        self.drawings = list(drawings)
        self.drawing_sets = list(drawing_sets)
        self.captures = dict(captures or {})
        self.members = list(members)
        self.selected = dict(selected or {})
        self.calls: list[str] = []

    def project_documents_for_project(self, project_id):
        self.calls.append("project_documents_for_project")
        return self.documents

    def document_extraction_states(self, project_id):
        self.calls.append("document_extraction_states")
        return []

    def drawing_sets_for_project(self, project_id):
        self.calls.append("drawing_sets_for_project")
        return self.drawing_sets

    def drawings_for_drawing_set(self, drawing_set_id):
        self.calls.append("drawings_for_drawing_set")
        return [d for d in self.drawings if d.get("drawing_set_id") == drawing_set_id]

    def member_rows_for_project(self, project_id):
        self.calls.append("member_rows_for_project")
        return self.members

    def selected_drawing_id_for_document(self, document_id):
        self.calls.append("selected_drawing_id_for_document")
        return self.selected.get(document_id)

    def page_extraction_captures_for_drawing(self, drawing_id):
        self.calls.append("page_extraction_captures_for_drawing")
        return self.captures.get(drawing_id, [])

    def __getattr__(self, name):
        raise AssertionError(f"the dashboard invoked an undeclared repository method {name!r}")


def document(document_id: str, *, file_name: str, page_count: int | None,
             role="UNKNOWN", revision="A"):
    return {
        "id": document_id,
        "project_id": "P",
        "storage_path": f"secret/{file_name}",
        "file_name": file_name,
        "source_format": "PDF",
        "byte_size": 123,
        "page_count": page_count,
        "content_sha256": (document_id.lower().encode().hex() * 8)[:64],
        "role": role,
        "revision_label": revision,
        "supersedes_document_id": None,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def drawing(drawing_id: str, document_id: str | None, *, page_count: int | None,
            file_name="FABs.pdf"):
    return {
        "id": drawing_id,
        "drawing_set_id": "SET",
        "file_name": file_name,
        "storage_path": f"secret/{drawing_id}.pdf",
        "page_count": page_count,
        "document_id": document_id,
    }


DRAWING_SET = {"id": "SET", "name": "Sarsfield", "status": "completed",
               "total_pages": 62, "pages_analysed": 62}


def _multi_document_repository():
    ga = load_pages("sarsfield_ga_page_extractions.json")
    fabs = load_pages("sarsfield_fabs_page_extractions.json")
    return FakeRepository(
        documents=[
            document("DOC-GA", file_name="GA.pdf", page_count=11,
                     role="STRUCTURAL_GA", revision="C"),
            document("DOC-FABS", file_name="FABs.pdf", page_count=51,
                     role="FABRICATION", revision="B"),
        ],
        drawings=[
            drawing("DWG-GA", "DOC-GA", page_count=11, file_name="GA.pdf"),
            drawing("DWG-FABS", "DOC-FABS", page_count=51, file_name="FABs.pdf"),
        ],
        drawing_sets=[DRAWING_SET],
        captures={
            "DWG-GA": capture_rows(ga, drawing_id="DWG-GA"),
            "DWG-FABS": capture_rows(fabs, drawing_id="DWG-FABS"),
        },
        members=[{"mark": "001"}],
    )


def test_dashboard_is_derived_read_only_and_keeps_source_identity():
    repo = _multi_document_repository()
    dashboard = build_clarifications_dashboard(
        "P",
        project_row={"id": "P", "name": "Sarsfield", "engineer_reference": "38958"},
        repository=repo,
        captures=capture_module,
    )

    assert dashboard["schema"] == SCHEMA
    assert dashboard["read_only"] is True
    assert dashboard["source"] == "EXISTING_SOURCE_INVENTORY"
    assert dashboard["summary"]["documents"] == 2
    assert dashboard["summary"]["candidates"] == 14 + 52
    assert dashboard["summary"]["items"] > 0
    assert dashboard["summary"]["fabrication_ready"] == 0
    assert dashboard["summary"]["engineering_approval"] is False
    assert dashboard["engineering_approval"] is False
    assert dashboard["fabrication_ready"] is False
    assert dashboard["future_workflow"]["available"] is False

    # Every item says what it is and what it is not.
    for item in dashboard["items"]:
        assert item["record_state"] == "DERIVED_READ_ONLY_NOT_PERSISTED"
        assert item["source"] == "EXISTING_SOURCE_INVENTORY"
        assert item["authority"]["status"] == "NOT_RECORDED"
        assert item["authority"]["role"] is None
        assert item["engineering_approval"] is False
        assert item["fabrication_ready"] is False
        assert item["actions"] == []
        assert item["why"]

    # Source identity is preserved: revision, SHA, drawing and page.
    first = next(item for item in dashboard["items"]
                 if item["kind"] == "CONNECTION_CANDIDATE")
    evidence = first["evidence"]
    assert evidence["document"]["content_sha256"]
    assert evidence["document"]["revision"]
    assert evidence["drawing"]["drawing_id"]
    assert evidence["page"] is not None
    assert evidence["source_address"]

    # No storage path, and no AI value presented as the current fact.
    encoded = json.dumps(dashboard)
    assert "secret/" not in encoded
    assert "ai_value" not in encoded
    assert "current_value" not in encoded

    # Only the inventory's read methods were asked for.
    assert set(repo.calls) == {
        "project_documents_for_project", "document_extraction_states",
        "drawing_sets_for_project", "drawings_for_drawing_set",
        "member_rows_for_project", "selected_drawing_id_for_document",
        "page_extraction_captures_for_drawing",
    }


def test_ambiguous_document_is_a_blocked_scope_item_not_invented_candidates():
    repo = FakeRepository(
        documents=[document("DOC", file_name="FABs.pdf", page_count=10)],
        drawings=[
            drawing("DWG-A", "DOC", page_count=10),
            drawing("DWG-B", "DOC", page_count=10),
        ],
        drawing_sets=[DRAWING_SET],
        captures={
            "DWG-A": capture_rows(
                load_pages("selby_square_page_extractions.json"), drawing_id="DWG-A"),
            "DWG-B": [],
        },
    )
    dashboard = build_clarifications_dashboard(
        "P", project_row={"id": "P"}, repository=repo,
        captures=capture_module)

    scope = [item for item in dashboard["items"]
             if item["kind"] == ITEM_DOCUMENT_SCOPE]
    assert len(scope) == 1
    assert scope[0]["state"] == STATE_BLOCKED
    assert scope[0]["affected"]["document_id"] == "DOC"
    assert dashboard["summary"]["candidates"] == 0
    assert not [item for item in dashboard["items"]
                if item["kind"] == "CONNECTION_CANDIDATE"]


# =============================================================================
# Route boundary
# =============================================================================
def _route_client(monkeypatch, *, dashboard=None):
    import app.main as main

    monkeypatch.setattr(main, "_authorized_project", lambda project_id, reviewer: {
        "id": project_id, "name": "Sarsfield", "user_id": reviewer.user_id,
    })
    if dashboard is not None:
        monkeypatch.setattr(
            main, "build_clarifications_dashboard",
            lambda project_id, project_row=None: dashboard)
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(
        user_id="u-1")
    return client, main


def _empty_dashboard():
    return {
        "schema": SCHEMA, "project_id": "P", "project": {},
        "read_only": True, "source": "EXISTING_SOURCE_INVENTORY",
        "summary": {"items": 0}, "documents": [], "items": [],
        "statements": [], "future_workflow": {"available": False},
        "engineering_approval": False, "fabrication_ready": False,
    }


def test_route_requires_an_authenticated_reviewer(monkeypatch):
    import app.main as main

    client = TestClient(main.app)
    response = client.get("/production/clarifications/P")
    assert response.status_code == 401


def test_route_propagates_project_authorization_refusal(monkeypatch):
    import app.main as main
    from fastapi import HTTPException

    monkeypatch.setattr(
        main, "_authorized_project",
        lambda project_id, reviewer: (_ for _ in ()).throw(
            HTTPException(status_code=403, detail={"refusal": "ACCESS_PROJECT_UNKNOWN"})))
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(
        user_id="u-1")
    try:
        response = client.get("/production/clarifications/P")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 403
    assert response.json()["detail"]["refusal"] == "ACCESS_PROJECT_UNKNOWN"


def test_route_takes_no_selector(monkeypatch):
    client, main = _route_client(monkeypatch, dashboard=_empty_dashboard())
    try:
        response = client.get("/production/clarifications/P?document_id=DOC-1")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == "CLARIFICATIONS_INPUT_REFUSED"


def test_route_returns_read_only_dashboard_and_states_no_approval(monkeypatch):
    client, main = _route_client(monkeypatch, dashboard=_empty_dashboard())
    try:
        response = client.get("/production/clarifications/P")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["schema"] == SCHEMA
    assert body["read_only"] is True
    assert body["engineering_approval"] is False
    assert body["fabrication_ready"] is False


def test_route_answers_a_store_refusal_with_503(monkeypatch):
    client, main = _route_client(monkeypatch)

    def refuse(project_id, project_row=None):
        raise inventory_module.SourceInventoryRefused(
            inventory_module.SOURCE_INVENTORY_STORE_UNAVAILABLE,
            "a table this dashboard reads is absent",
        )

    monkeypatch.setattr(main, "build_clarifications_dashboard", refuse)
    try:
        response = client.get("/production/clarifications/P")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == \
        inventory_module.SOURCE_INVENTORY_STORE_UNAVAILABLE
