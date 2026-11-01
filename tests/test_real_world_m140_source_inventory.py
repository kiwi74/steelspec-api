"""
M1.40 — tests for the project SOURCE INVENTORY
(`app.production_review.source_inventory` and its route).

WHAT IS REAL HERE
=================
Every page reading is a committed REAL capture from `tests/data/`:

  * `selby_square_page_extractions.json` — Sheet 005's real AI capture (5 pages);
  * `sarsfield_ga_page_extractions.json` + `sarsfield_fabs_page_extractions.json`
    — two REAL Sarsfield documents, which is the multi-document package this
    inventory exists for;
  * `arkles_strand_page_extractions.json` — the real Arkles capture, including
    its parse-failed pages.

The readings are stored through the GENUINE
`app.engineering_data.page_extraction_capture.accumulated_page_mappings` rule, so
which attempt stands for a page is decided by the production code, not by this
test.

WHAT IS A DOUBLE
================
The database is a small in-memory repository that returns the rows those real
captures would have produced. It records every method it is asked for and raises
on a write-shaped method, so "this inventory writes nothing" is a checked fact.
No test reaches the network, a live database, the AI provider or the storage
service.

A passing inventory is NOT engineering approval and NOT fabrication readiness:
the response itself states both as False.
"""
from __future__ import annotations

import ast
import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.production_review.source_inventory as inventory_module
from app.engineering_data import page_extraction_capture as capture_module
from app.production_review.source_inventory import (
    LINEAGE_AMBIGUOUS,
    LINEAGE_CAPTURES_PRESENT,
    LINEAGE_INCONSISTENT,
    LINEAGE_NO_CAPTURES,
    LINEAGE_NO_LINEAGE,
    SOURCE_INVENTORY_CAPTURE_UNREADABLE,
    SOURCE_INVENTORY_STORE_UNAVAILABLE,
    SourceInventoryRefused,
    build_source_inventory,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"


def load_pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def capture_rows(pages, *, drawing_id: str, drawing_set_id: str = "SET") -> list[dict]:
    """The rows the genuine writer would have stored for these page readings."""
    captured = "2026-01-01T00:00:00+00:00"
    return [
        {
            "drawing_id": drawing_id,
            "drawing_set_id": drawing_set_id,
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
                 members=(), selected=None, run_status=None, store_error=None):
        self.documents = list(documents)
        self.drawings = list(drawings)
        self.drawing_sets = list(drawing_sets)
        self.captures = dict(captures or {})
        self.members = list(members)
        self.selected = dict(selected or {})
        self.run_status = dict(run_status or {})
        self.store_error = store_error
        self.calls: list[str] = []

    def _guard(self):
        if self.store_error is not None:
            raise self.store_error

    def project_documents_for_project(self, project_id):
        self.calls.append("project_documents_for_project")
        self._guard()
        return self.documents

    def document_extraction_states(self, project_id):
        self.calls.append("document_extraction_states")
        self._guard()
        return [
            {"document_id": key, "run_status": value}
            for key, value in self.run_status.items()
        ]

    def drawing_sets_for_project(self, project_id):
        self.calls.append("drawing_sets_for_project")
        self._guard()
        return self.drawing_sets

    def drawings_for_drawing_set(self, drawing_set_id):
        self.calls.append("drawings_for_drawing_set")
        self._guard()
        return [d for d in self.drawings if d.get("drawing_set_id") == drawing_set_id]

    def member_rows_for_project(self, project_id):
        self.calls.append("member_rows_for_project")
        self._guard()
        return self.members

    def selected_drawing_id_for_document(self, document_id):
        self.calls.append("selected_drawing_id_for_document")
        self._guard()
        return self.selected.get(document_id)

    def page_extraction_captures_for_drawing(self, drawing_id):
        self.calls.append("page_extraction_captures_for_drawing")
        self._guard()
        return self.captures.get(drawing_id, [])

    def __getattr__(self, name):
        # Any method this fake did not declare is a call the inventory should not make.
        raise AssertionError(f"the inventory invoked an undeclared repository method {name!r}")


def document(document_id: str, *, file_name: str, page_count: int | None, role="UNKNOWN",
             revision="A", sha=None):
    return {
        "id": document_id,
        "project_id": "P",
        "storage_path": f"secret/{file_name}",
        "file_name": file_name,
        "source_format": "PDF",
        "byte_size": 123,
        "page_count": page_count,
        "content_sha256": sha or (document_id.lower().encode().hex() * 8)[:64],
        "role": role,
        "revision_label": revision,
        "supersedes_document_id": None,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def drawing(drawing_id: str, document_id: str | None, *, page_count: int | None,
            drawing_set_id="SET", file_name="FABs.pdf"):
    return {
        "id": drawing_id,
        "drawing_set_id": drawing_set_id,
        "file_name": file_name,
        "storage_path": f"secret/{drawing_id}.pdf",
        "page_count": page_count,
        "document_id": document_id,
    }


DRAWING_SET = {"id": "SET", "name": "FABs", "status": "completed",
               "total_pages": 32, "pages_analysed": 5}


# =============================================================================
# REAL DATA — one document
# =============================================================================
def test_real_selby_capture_is_inventoried_per_candidate_with_its_sheet_identity():
    pages = load_pages("selby_square_page_extractions.json")
    repo = FakeRepository(
        documents=[document("DOC-SELBY", file_name="FABs.pdf", page_count=32,
                            role="FABRICATION")],
        drawings=[drawing("DWG-SELBY", "DOC-SELBY", page_count=32)],
        drawing_sets=[DRAWING_SET],
        captures={"DWG-SELBY": capture_rows(pages, drawing_id="DWG-SELBY")},
        members=[{"mark": "001"}, {"mark": "PL028"}],
        run_status={"DOC-SELBY": "completed"},
    )

    inventory = build_source_inventory("P", repository=repo, captures=capture_module)
    response = inventory.to_response()

    assert response["schema"] == "steelspec-source-inventory-1"
    assert response["engineering_approval"] is False
    assert response["fabrication_ready"] is False
    assert response["counts"]["document_count"] == 1
    assert response["counts"]["total_candidates"] == 9
    assert response["counts"]["ready_for_pipeline"] == 0
    assert response["counts"]["not_ready"] == 9
    # The release baseline excludes `connection_type` from the review contract's
    # `_AI_CAPABLE_FIELDS`, so RP-0001 is correctly AI_EXTRACTED, not BLOCKED.
    # Derive the aggregate from the states the response itself reports rather than
    # hard-coding a total that depends on a later review-contract behaviour.
    candidate_states = {
        candidate["package_id"]: candidate["review"]["state"]
        for candidate in response["documents"][0]["candidates"]
    }
    assert candidate_states["RP-0001"] == "AI_EXTRACTED"
    assert {
        package_id for package_id, state in candidate_states.items()
        if state != "BLOCKED"
    } == {"RP-0001"}
    expected_blocked = sum(
        1 for state in candidate_states.values() if state == "BLOCKED"
    )
    assert response["counts"]["blocked"] == expected_blocked
    assert response["counts"]["pages_not_analysed"] == 27   # 32-page set, 5 pages read

    lineage = response["documents"][0]
    assert lineage["state"] == LINEAGE_CAPTURES_PRESENT
    assert lineage["selected"] is False
    assert lineage["document"]["document_id"] == "DOC-SELBY"
    assert lineage["document"]["role"] == "FABRICATION"
    assert lineage["drawing"]["drawing_id"] == "DWG-SELBY"
    assert lineage["coverage"]["pages_read"] == [1, 2, 3, 4, 5]
    assert len(lineage["candidates"]) == 9

    first = lineage["candidates"][0]
    assert first["package_id"] == "RP-0001"
    assert first["source"]["document_id"] == "DOC-SELBY"
    assert first["source"]["drawing_id"] == "DWG-SELBY"
    assert first["source"]["page"] == 1
    assert first["source"]["drawing_number"] == "001"
    assert first["source"]["revision"] == "A"
    assert first["extracted"]["member_references"] == ["001", "PL028"]
    assert first["extracted"]["generic_connection_type"] == "welded"
    # The release baseline does not treat `connection_type` as an AI-capable review
    # field; the captured generic type is still preserved and asserted above. The
    # remaining engineering fields are the ones the reviewer must supply.
    assert first["review"]["missing_fields"] == [
        "position", "plate", "holes", "location", "attachments",
    ]
    assert first["review"]["state"] == "AI_EXTRACTED"
    assert first["review"]["ready_for_pipeline"] is False
    assert first["fabrication"]["candidate_ready"] is False
    assert first["fabrication"]["fabrication_ready"] is False

    # The document's own storage path never reaches the wire.
    assert "secret/" not in json.dumps(response)
    # Only reads were performed; no write-shaped call exists on the double.
    assert set(repo.calls) == {
        "project_documents_for_project", "document_extraction_states",
        "drawing_sets_for_project", "drawings_for_drawing_set",
        "member_rows_for_project", "selected_drawing_id_for_document",
        "page_extraction_captures_for_drawing",
    }


# =============================================================================
# REAL DATA — a multi-document package (the case per-document review refuses)
# =============================================================================
def test_real_multi_document_package_lists_each_document_separately_and_never_merges():
    ga = load_pages("sarsfield_ga_page_extractions.json")
    fabs = load_pages("sarsfield_fabs_page_extractions.json")
    repo = FakeRepository(
        documents=[
            document("DOC-GA", file_name="GA.pdf", page_count=11, role="STRUCTURAL_GA"),
            document("DOC-FABS", file_name="FABs.pdf", page_count=51, role="FABRICATION"),
        ],
        drawings=[
            drawing("DWG-GA", "DOC-GA", page_count=11, file_name="GA.pdf"),
            drawing("DWG-FABS", "DOC-FABS", page_count=51),
        ],
        drawing_sets=[{"id": "SET", "name": "Sarsfield", "status": "completed",
                       "total_pages": 62, "pages_analysed": 62}],
        captures={
            "DWG-GA": capture_rows(ga, drawing_id="DWG-GA"),
            "DWG-FABS": capture_rows(fabs, drawing_id="DWG-FABS"),
        },
        members=[{"mark": "001"}],
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()

    assert response["counts"]["document_count"] == 2
    assert response["counts"]["lineages_with_captures"] == 2
    assert response["counts"]["total_candidates"] == 14 + 52

    ga_lineage, fabs_lineage = response["documents"]
    assert ga_lineage["document"]["document_id"] == "DOC-GA"
    assert fabs_lineage["document"]["document_id"] == "DOC-FABS"
    assert len(ga_lineage["candidates"]) == 14
    assert len(fabs_lineage["candidates"]) == 52

    # The two documents each have their own candidate ids; nesting keeps them distinct.
    # No candidate from one document appears in the other's list.
    ga_pages = {c["source"]["page"] for c in ga_lineage["candidates"]}
    fabs_pages = {c["source"]["page"] for c in fabs_lineage["candidates"]}
    assert ga_pages and fabs_pages
    assert max(ga_pages) <= 11 and max(fabs_pages) <= 51
    assert [c["package_id"] for c in ga_lineage["candidates"]][0] == "RP-0001"
    assert [c["package_id"] for c in fabs_lineage["candidates"]][0] == "RP-0001"
    assert any(
        "never merged" in statement for statement in response["statements"]
    )


# =============================================================================
# REAL DATA — coverage is stated, never guessed
# =============================================================================
def test_real_arkles_capture_states_parse_failed_and_unread_pages():
    pages = load_pages("arkles_strand_page_extractions.json")
    failed = tuple(sorted(p["page_number"] for p in pages if p.get("parse_failed")))
    assert failed, "the real Arkles capture must contain parse-failed pages for this test"

    repo = FakeRepository(
        documents=[document("DOC-ARKLES", file_name="Arkles.pdf", page_count=41)],
        drawings=[drawing("DWG-ARKLES", "DOC-ARKLES", page_count=41)],
        drawing_sets=[DRAWING_SET],
        captures={"DWG-ARKLES": capture_rows(pages, drawing_id="DWG-ARKLES")},
        members=[],
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()
    lineage = response["documents"][0]

    assert tuple(lineage["coverage"]["parse_failed_pages"]) == failed
    assert lineage["coverage"]["pages_not_analysed"] == 41 - len(pages)
    assert response["counts"]["parse_failed_pages"] == len(failed)
    assert any(
        "never treated as a document that was read and held nothing" in s
        for s in response["statements"]
    )


# =============================================================================
# Lineage states
# =============================================================================
def test_two_drawings_without_a_recorded_selection_is_ambiguous_and_reports_nothing():
    repo = FakeRepository(
        documents=[document("DOC", file_name="FABs.pdf", page_count=10)],
        drawings=[
            drawing("DWG-A", "DOC", page_count=10),
            drawing("DWG-B", "DOC", page_count=10),
        ],
        drawing_sets=[DRAWING_SET],
        captures={
            "DWG-A": capture_rows(load_pages("selby_square_page_extractions.json"),
                                  drawing_id="DWG-A"),
            "DWG-B": [],
        },
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()
    lineage = response["documents"][0]

    assert lineage["state"] == LINEAGE_AMBIGUOUS
    assert lineage["candidates"] == []
    assert lineage["ambiguous_drawing_ids"] == ["DWG-A", "DWG-B"]
    assert response["counts"]["ambiguous_documents"] == 1
    assert response["counts"]["total_candidates"] == 0


def test_a_recorded_selection_is_the_only_way_a_multi_drawing_document_is_read():
    pages = load_pages("selby_square_page_extractions.json")
    repo = FakeRepository(
        documents=[document("DOC", file_name="FABs.pdf", page_count=32)],
        drawings=[
            drawing("DWG-OLD", "DOC", page_count=32),
            drawing("DWG-SELECTED", "DOC", page_count=32),
        ],
        drawing_sets=[DRAWING_SET],
        captures={
            "DWG-OLD": [],
            "DWG-SELECTED": capture_rows(pages, drawing_id="DWG-SELECTED"),
        },
        selected={"DOC": "DWG-SELECTED"},
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()
    lineage = response["documents"][0]

    assert lineage["state"] == LINEAGE_CAPTURES_PRESENT
    assert lineage["selected"] is True
    assert lineage["drawing"]["drawing_id"] == "DWG-SELECTED"
    assert len(lineage["candidates"]) == 9


def test_a_selection_naming_another_documents_drawing_is_inconsistent_and_reads_nothing():
    repo = FakeRepository(
        documents=[document("DOC", file_name="FABs.pdf", page_count=10)],
        drawings=[drawing("DWG-MINE", "DOC", page_count=10)],
        drawing_sets=[DRAWING_SET],
        captures={"DWG-MINE": capture_rows(load_pages("selby_square_page_extractions.json"),
                                           drawing_id="DWG-MINE")},
        selected={"DOC": "DWG-SOMEONE-ELSE"},
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()
    lineage = response["documents"][0]

    assert lineage["state"] == LINEAGE_INCONSISTENT
    assert lineage["candidates"] == []
    assert response["counts"]["inconsistent_documents"] == 1


def test_a_document_with_no_drawing_and_a_drawing_with_no_capture_are_different_states():
    repo = FakeRepository(
        documents=[
            document("DOC-NO-DRAWING", file_name="GA.pdf", page_count=11),
            document("DOC-NO-CAPTURE", file_name="FABs.pdf", page_count=51),
        ],
        drawings=[drawing("DWG-EMPTY", "DOC-NO-CAPTURE", page_count=51)],
        drawing_sets=[DRAWING_SET],
        captures={},
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()
    no_drawing, no_capture = response["documents"]

    assert no_drawing["state"] == LINEAGE_NO_LINEAGE
    assert no_capture["state"] == LINEAGE_NO_CAPTURES
    assert no_drawing["candidates"] == [] and no_capture["candidates"] == []
    assert response["counts"]["documents_without_lineage"] == 1
    assert response["counts"]["lineages_without_captures"] == 1
    assert response["counts"]["total_candidates"] == 0


def test_a_drawing_that_names_no_project_document_is_listed_unattributed():
    pages = load_pages("selby_square_page_extractions.json")
    repo = FakeRepository(
        documents=[],   # a lineage written before J61
        drawings=[drawing("DWG-LEGACY", None, page_count=32)],
        drawing_sets=[DRAWING_SET],
        captures={"DWG-LEGACY": capture_rows(pages, drawing_id="DWG-LEGACY")},
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()

    assert response["documents"] == []
    assert len(response["unattributed"]) == 1
    legacy = response["unattributed"][0]
    assert legacy["document"] is None
    assert legacy["drawing"]["drawing_id"] == "DWG-LEGACY"
    assert len(legacy["candidates"]) == 9
    assert response["counts"]["unattributed_lineage_count"] == 1


def test_a_drawing_naming_a_document_the_project_does_not_hold_is_also_unattributed():
    repo = FakeRepository(
        documents=[document("DOC", file_name="GA.pdf", page_count=11)],
        drawings=[drawing("DWG-FOREIGN", "DOC-NOT-LISTED", page_count=11)],
        drawing_sets=[DRAWING_SET],
        captures={},
    )

    response = build_source_inventory("P", repository=repo, captures=capture_module).to_response()

    assert response["documents"][0]["state"] == LINEAGE_NO_LINEAGE
    assert len(response["unattributed"]) == 1
    assert response["unattributed"][0]["drawing"]["document_id"] == "DOC-NOT-LISTED"


# =============================================================================
# Named refusals
# =============================================================================
def test_an_absent_table_is_a_named_store_refusal_not_an_empty_inventory():
    error = RuntimeError("PGRST205: Could not find the table 'public.project_documents'")
    repo = FakeRepository(store_error=error)

    with pytest.raises(SourceInventoryRefused) as refused:
        build_source_inventory("P", repository=repo, captures=capture_module)

    assert refused.value.code == SOURCE_INVENTORY_STORE_UNAVAILABLE


def test_an_unreadable_capture_is_a_named_refusal_not_a_silent_empty_page():
    class Unreadable:
        def accumulated_page_mappings(self, rows):
            raise ValueError("captured_at is not a timestamp")

    repo = FakeRepository(
        documents=[document("DOC", file_name="FABs.pdf", page_count=10)],
        drawings=[drawing("DWG", "DOC", page_count=10)],
        drawing_sets=[DRAWING_SET],
        captures={"DWG": [{"payload": {}}]},
    )

    with pytest.raises(SourceInventoryRefused) as refused:
        build_source_inventory("P", repository=repo, captures=Unreadable())

    assert refused.value.code == SOURCE_INVENTORY_CAPTURE_UNREADABLE


# =============================================================================
# The route boundary
# =============================================================================
def _route_client(monkeypatch, *, inventory=None):
    import app.main as main

    monkeypatch.setattr(main, "_authorized_project", lambda project_id, reviewer: {
        "id": project_id, "user_id": reviewer.user_id,
    })
    if inventory is not None:
        monkeypatch.setattr(main, "build_source_inventory", lambda project_id: inventory)
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(user_id="u-1")
    return client, main


def _empty_inventory():
    return inventory_module.SourceInventory(
        project_id="P",
        documents=(),
        unattributed=(),
        counts={"total_candidates": 0},
        statements=("scope",),
    )


def test_the_route_requires_an_authenticated_reviewer(monkeypatch):
    import app.main as main

    client = TestClient(main.app)
    response = client.get("/production/review/P/source-inventory")
    assert response.status_code == 401


def test_the_route_takes_no_selector(monkeypatch):
    client, main = _route_client(monkeypatch, inventory=_empty_inventory())
    try:
        response = client.get("/production/review/P/source-inventory?document_id=DOC-1")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == "SOURCE_INVENTORY_INPUT_REFUSED"


def test_the_route_returns_the_inventory_and_states_no_approval(monkeypatch):
    client, main = _route_client(monkeypatch, inventory=_empty_inventory())
    try:
        response = client.get("/production/review/P/source-inventory")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["schema"] == "steelspec-source-inventory-1"
    assert body["engineering_approval"] is False
    assert body["fabrication_ready"] is False


def test_the_route_answers_a_store_refusal_with_503(monkeypatch):
    client, main = _route_client(monkeypatch)

    def refuse(project_id):
        raise SourceInventoryRefused(
            SOURCE_INVENTORY_STORE_UNAVAILABLE, "a table this inventory reads is absent"
        )

    monkeypatch.setattr(main, "build_source_inventory", refuse)
    try:
        response = client.get("/production/review/P/source-inventory")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"]["refusal"] == SOURCE_INVENTORY_STORE_UNAVAILABLE


# =============================================================================
# Purity
# =============================================================================
def test_the_inventory_module_imports_no_ai_database_cad_or_generator():
    tree = ast.parse((REPO / "app/production_review/source_inventory.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    forbidden = ("anthropic", "openai", "supabase", "cadquery", "drawing_generator",
                 "drawing_dispatch", "app.pipeline", "app.main")
    assert not [name for name in imported if any(word in name for word in forbidden)]
    assert not (REPO / "app/production_review/source_inventory.py").read_text().count(
        "insert_"
    )
    assert not (REPO / "app/production_review/source_inventory.py").read_text().count(
        "update_project_summary"
    )
