"""
M1.41 — tests for the evidence-cited reviewer task pack
(`app.production_review.evidence_task_pack` and its route).

WHAT IS REAL
============
  * Every candidate comes from a committed REAL capture in `tests/data/`
    (Selby Square, Sarsfield GA + FABs, Arkles Strand).
  * The REAL Selby `FABs.pdf` is used, when present, to produce the annotation
    occurrences through the genuine J28 extractor. The test is SKIPPED when the
    pinned source file is absent; it never substitutes a fixture and calls it real.

WHAT IS SYNTHETIC
=================
  * The database is an in-memory repository double.
  * Synthetic annotation ROWS are built in this file (clearly labelled) for the
    hermetic cases: byte mismatch, wrong page/drawing, grouping, conflicts.
  * Synthetic citations are constructed with the genuine `ReviewFieldCitation`
    dataclass to exercise the attachment rules.

No test reaches a live database, storage, the AI provider or a network endpoint.
A passing pack is NOT engineering approval and NOT fabrication readiness.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.production_review.evidence_task_pack as pack_module
from app.cad_engine.connection_review_snapshot import ReviewFieldCitation
from app.engineering_data import page_extraction_capture as capture_module
from app.engineering_data import pdf_annotation_evidence as annotation_module
from app.production_review.evidence_task_pack import (
    ANNOTATIONS_LOADED,
    ANNOTATIONS_NOT_RECORDED,
    CITATIONS_LOADED,
    CITATIONS_NO_RECORDED_REVISION,
    CONFLICT_ANNOTATION_SOURCE_BYTES_MISMATCH,
    CONFLICT_CITATION_DOCUMENT_MISMATCH,
    CONFLICT_CITATION_DOCUMENT_UNVERIFIED,
    CONFLICT_CITATION_PACKAGE_AMBIGUOUS,
    EVIDENCE_AI_INTERPRETATION_ONLY,
    EVIDENCE_DIRECT_SOURCE_TEXT,
    EVIDENCE_HUMAN_RECORDED_CITATION,
    EVIDENCE_NO_EVIDENCE,
    PROVENANCE_AI_INTERPRETATION,
    PROVENANCE_HUMAN_RECORDED,
    PROVENANCE_SOURCE_TEXT,
    SOURCE_BYTES_VERIFIED,
    build_evidence_task_pack,
)
from app.production_review.source_inventory import (
    LINEAGE_AMBIGUOUS,
    SourceInventoryRefused,
    build_source_inventory,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

DOC_SHA = "a" * 64
OTHER_SHA = "b" * 64
RUN = "RUN-D1"
DRAWING = "DWG-D1"
DOCUMENT = "DOC-1"


# =============================================================================
# Real capture helpers
# =============================================================================
def load_pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def capture_rows(pages, *, drawing_id: str = DRAWING, run_id: str = RUN) -> list[dict]:
    captured = "2026-01-01T00:00:00+00:00"
    return [
        {
            "drawing_id": drawing_id,
            "drawing_set_id": "SET-1",
            "project_id": "P",
            "page_number": page.get("page_number"),
            "analysis_run_id": run_id,
            "model": "vision-model",
            "parse_failed": bool(page.get("parse_failed")),
            "payload": page,
            "captured_at": captured,
        }
        for page in pages
    ]


def document(document_id=DOCUMENT, *, sha=DOC_SHA, file_name="FABs.pdf",
             page_count=32, role="FABRICATION"):
    return {
        "id": document_id,
        "project_id": "P",
        "storage_path": f"secret/{file_name}",
        "file_name": file_name,
        "source_format": "PDF",
        "byte_size": 1,
        "page_count": page_count,
        "content_sha256": sha,
        "role": role,
        "revision_label": "A",
        "supersedes_document_id": None,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def drawing(drawing_id=DRAWING, document_id=DOCUMENT, *, page_count=32):
    return {
        "id": drawing_id,
        "drawing_set_id": "SET-1",
        "file_name": "FABs.pdf",
        "storage_path": "secret/drawing.pdf",
        "page_count": page_count,
        "document_id": document_id,
    }


DRAWING_SET = {"id": "SET-1", "name": "FABs", "status": "completed",
               "total_pages": 32, "pages_analysed": 5}


class FakeRepository:
    """Only the reads this pack may perform. A write-shaped call is an error."""

    def __init__(self, *, documents=(), drawings=(), drawing_sets=(), captures=None,
                 members=(), selected=None, run_status=None,
                 annotations=(), citations=(), revision=None, store_error=None):
        self.documents = list(documents)
        self.drawings = list(drawings)
        self.drawing_sets = list(drawing_sets)
        self.captures = dict(captures or {})
        self.members = list(members)
        self.selected = dict(selected or {})
        self.run_status = dict(run_status or {})
        self.annotations = list(annotations)
        self.citations = list(citations)
        self.revision = revision
        self.store_error = store_error
        self.calls: list[tuple[str, tuple]] = []

    def _guard(self):
        if self.store_error is not None:
            raise self.store_error

    def project_documents_for_project(self, project_id):
        self.calls.append(("project_documents_for_project", (project_id,)))
        self._guard()
        return self.documents

    def document_extraction_states(self, project_id):
        self.calls.append(("document_extraction_states", (project_id,)))
        self._guard()
        return [{"document_id": k, "run_status": v} for k, v in self.run_status.items()]

    def drawing_sets_for_project(self, project_id):
        self.calls.append(("drawing_sets_for_project", (project_id,)))
        self._guard()
        return self.drawing_sets

    def drawings_for_drawing_set(self, drawing_set_id):
        self.calls.append(("drawings_for_drawing_set", (drawing_set_id,)))
        self._guard()
        return [d for d in self.drawings if d.get("drawing_set_id") == drawing_set_id]

    def member_rows_for_project(self, project_id):
        self.calls.append(("member_rows_for_project", (project_id,)))
        self._guard()
        return self.members

    def selected_drawing_id_for_document(self, document_id):
        self.calls.append(("selected_drawing_id_for_document", (document_id,)))
        self._guard()
        return self.selected.get(document_id)

    def page_extraction_captures_for_drawing(self, drawing_id):
        self.calls.append(("page_extraction_captures_for_drawing", (drawing_id,)))
        self._guard()
        return self.captures.get(drawing_id, [])

    def pdf_annotation_occurrences_for_project(self, project_id):
        self.calls.append(("pdf_annotation_occurrences_for_project", (project_id,)))
        self._guard()
        return self.annotations

    def latest_recorded_revision(self, project_id):
        self.calls.append(("latest_recorded_revision", (project_id,)))
        self._guard()
        return self.revision

    def load_review_citations(self, project_id, review_revision):
        self.calls.append(("load_review_citations", (project_id, review_revision)))
        self._guard()
        return self.citations

    def __getattr__(self, name):
        raise AssertionError(f"the evidence pack invoked an undeclared repository method {name!r}")


def annotation_row(*, drawing_id=DRAWING, page=1, x=100.0, y=200.0, text="PL028",
                   mark="PL028", sha=DOC_SHA, run=RUN, readable=True,
                   extracted_at="2026-01-02T00:00:00+00:00"):
    """A SYNTHETIC occurrence row with the table's real column shape."""
    return {
        "drawing_id": drawing_id,
        "project_id": "P",
        "analysis_run_id": run,
        "page_number": page,
        "annotation_x": x,
        "annotation_y": y,
        "extractor_version": "test-extractor-1",
        "mark_candidate": mark,
        "mark_readable": readable,
        "operator_count": 1,
        "duplicate_operator_count": 0,
        "schedule_row_candidate": True,
        "tag_box_present": True,
        "leader_present": False,
        "source_pdf_sha256": sha,
        "rule_set": [["mark", "test"]],
        "evidence": {
            "raw_text_run": text,
            "text_op_index": 1,
            "nearby_text_runs": [
                {"text": "250X12FL", "x": x + 10, "y": y, "distance_pt": 10.0},
            ],
        },
        "extracted_at": extracted_at,
    }


def citation(*, package_id="RP-0001", field="connected_member_marks",
             document_id=DOCUMENT, drawing_id=DRAWING, page=1,
             kind="SOURCE", ordinal=1, x=100.0, y=200.0):
    return ReviewFieldCitation(
        project_id="P",
        review_revision=3,
        review_package_id=package_id,
        field_name=field,
        ordinal=ordinal,
        citation_kind=kind,
        document_id=document_id,
        drawing_id=drawing_id,
        page_number=page,
        analysis_run_id=RUN,
        annotation_x=x,
        annotation_y=y,
        extractor_version="test-extractor-1",
        anchor={"note": "recorded address only"},
    )


def _repo_for_selby(*, annotations=(), citations=(), revision=None, sha=DOC_SHA):
    return FakeRepository(
        documents=[document(sha=sha)],
        drawings=[drawing()],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(load_pages("selby_square_page_extractions.json"))},
        members=[{"id": "m1", "mark": "001"}, {"id": "m2", "mark": "PL028"}],
        run_status={DOCUMENT: "completed"},
        annotations=annotations,
        citations=citations,
        revision=revision,
    )


def build_pack(repo, *, annotations=annotation_module):
    inventory = build_source_inventory("P", repository=repo, captures=capture_module)
    return build_evidence_task_pack(
        "P", inventory=inventory, repository=repo, annotations=annotations,
        capture_reader=capture_module,
    )


# =============================================================================
# REAL CAPTURE — the pack is built from the genuine 7AC task set
# =============================================================================
def test_real_selby_capture_yields_exact_capture_addresses_and_genuine_tasks():
    repo = _repo_for_selby()
    pack = build_pack(repo).to_response()

    assert pack["schema"] == "steelspec-evidence-task-pack-1"
    assert pack["source_inventory_schema"] == "steelspec-source-inventory-1"
    assert pack["engineering_approval"] is False
    assert pack["fabrication_ready"] is False
    assert pack["counts"]["evidence_candidates"] == 9
    assert pack["annotations_state"]["state"] == ANNOTATIONS_NOT_RECORDED
    assert pack["citations_state"]["state"] == CITATIONS_NO_RECORDED_REVISION

    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]

    # The reading's EXACT address, not a display label.
    assert evidence["source"]["document"]["document_id"] == DOCUMENT
    assert evidence["source"]["document"]["content_sha256"] == DOC_SHA
    assert evidence["source"]["drawing"]["drawing_id"] == DRAWING
    assert evidence["source"]["page"] == 1
    assert evidence["source"]["drawing_number"] == "001"
    assert evidence["source"]["capture"]["analysis_run_id"] == RUN
    assert evidence["source"]["capture"]["model"] == "vision-model"

    # The tasks are the genuine 7AC set, with their own field associations.
    assert evidence["tasks"], "a REVIEW candidate must carry the existing task set"
    assert any(task["task_type"] == "SELECT_CONNECTION_TYPE" for task in evidence["tasks"])
    assert evidence["tasks_by_field"]["connection_type"]
    assert evidence["tasks_by_field"]["plate"]
    assert evidence["tasks_by_field"]["holes"]
    assert evidence["tasks_by_field"]["location"]

    # Each task carries the existing 7B5 workload classification.
    from app.cad_engine.reviewer_workload_reduction import CATEGORIES
    assert all(task["workload_category"] in CATEGORIES for task in evidence["tasks"])
    assert sum(pack["counts"]["task_workload_categories"].values()) == \
        pack["counts"]["task_count"]

    # Each field's association is the task's OWN `field_name`; with both member marks
    # known, 7AC offers the three separate tasks rather than the grouped one.
    by_id = {task["task_id"]: task for task in evidence["tasks"]}
    assert by_id[evidence["tasks_by_field"]["connected_member_marks"][0]]["task_type"] \
        == "SELECT_MEMBER"
    assert by_id[evidence["tasks_by_field"]["position"][0]]["task_type"] \
        == "SELECT_POSITION"
    assert by_id[evidence["tasks_by_field"]["attachments"][0]]["task_type"] \
        == "SELECT_ATTACHMENT"

    # AI values stay AI values; the candidate is still not fabrication-ready.
    assert candidate["fabrication"]["fabrication_ready"] is False
    assert candidate["review"]["state"] == "BLOCKED"


def test_the_task_set_is_the_existing_one_not_a_second_construction():
    from app.cad_engine.exception_resolution import build_exception_resolution_package
    from app.cad_engine.project_automation import evaluate_project_for_automation

    repo = _repo_for_selby()
    inventory = build_source_inventory("P", repository=repo, captures=capture_module)
    lineage = inventory.documents[0]
    direct = build_exception_resolution_package(
        evaluate_project_for_automation(lineage.collection),
        lineage.collection,
        member_rows=inventory.member_rows or {},
    )
    expected = {
        connection.review_package_id: [task.task_id for task in connection.tasks]
        for connection in direct.connection_tasks
    }
    pack = build_evidence_task_pack(
        "P", inventory=inventory, repository=repo,
        annotations=annotation_module, capture_reader=capture_module,
    ).to_response()

    for candidate in pack["documents"][0]["candidates"]:
        evidence = candidate["evidence"]
        assert [task["task_id"] for task in evidence["tasks"]] == \
            expected[candidate["package_id"]]


# =============================================================================
# REAL PDF — genuine J28 annotation occurrences
# =============================================================================
def _real_selby_pdf():
    from app.accuracy import selby_sheet_005

    return selby_sheet_005.find_source_document()


@pytest.mark.skipif(_real_selby_pdf() is None,
                    reason="the pinned Selby FABs.pdf is not present on this machine")
def test_real_selby_annotations_are_linked_only_by_exact_address():
    from app.accuracy import selby_sheet_005
    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    pdf = _real_selby_pdf()
    evidence = extract_annotations(pdf, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"

    repo = _repo_for_selby(
        annotations=rows, sha=selby_sheet_005.SOURCE_DOCUMENT_SHA256,
    )
    pack = build_pack(repo).to_response()

    assert pack["annotations_state"]["state"] == ANNOTATIONS_LOADED
    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]

    # Page 1 of the real PDF carries PL028; the capture's first candidate names it.
    mark_field = next(
        field for field in evidence["fields"]
        if field["field"] == "connected_member_marks"
    )
    assert mark_field["evidence_status"] == EVIDENCE_DIRECT_SOURCE_TEXT
    items = [item for item in mark_field["evidence"]
             if item["provenance"] == PROVENANCE_SOURCE_TEXT]
    assert items, "the real PDF page 1 must carry an exact PL028 occurrence"
    for item in items:
        assert item["match"] == "EXACT_MARK"
        assert item["address"]["document_id"] == DOCUMENT
        assert item["address"]["drawing_id"] == DRAWING
        assert item["address"]["page_number"] == 1
        assert item["address"]["analysis_run_id"] == RUN
        assert item["address"]["extractor_version"]
        assert item["address"]["source_pdf_sha256"] == selby_sheet_005.SOURCE_DOCUMENT_SHA256
        assert isinstance(item["address"]["annotation_x"], float)
        assert isinstance(item["address"]["annotation_y"], float)
        assert item["source_bytes"] == SOURCE_BYTES_VERIFIED
        assert isinstance(item["text"], str) and item["text"]

    # Every occurrence on the page is present as page context, and no occurrence
    # from another page/drawing is.
    assert evidence["page_evidence"]
    assert all(item["address"]["page_number"] == 1
               for item in evidence["page_evidence"])
    assert all(item["address"]["drawing_id"] == DRAWING
               for item in evidence["page_evidence"])


# =============================================================================
# REAL PDF — Sarsfield FABS, the multi-document case
# =============================================================================
SARSFIELD_FABS = (Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield" / "FABS.pdf")


@pytest.mark.skipif(not SARSFIELD_FABS.is_file(),
                    reason="the real Sarsfield FABS.pdf is not present on this machine")
def test_real_sarsfield_annotations_link_the_candidate_members():
    import hashlib

    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    sha = hashlib.sha256(SARSFIELD_FABS.read_bytes()).hexdigest()
    evidence = extract_annotations(SARSFIELD_FABS, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"

    repo = FakeRepository(
        documents=[document(sha=sha, file_name="FABs.pdf", page_count=51)],
        drawings=[drawing(page_count=51)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(
            load_pages("sarsfield_fabs_page_extractions.json"))},
        annotations=rows,
    )
    pack = build_pack(repo).to_response()
    page_one = [
        candidate for candidate in pack["documents"][0]["candidates"]
        if candidate["source"]["page"] == 1
    ]
    assert page_one
    field = next(
        f for f in page_one[0]["evidence"]["fields"]
        if f["field"] == "connected_member_marks"
    )
    assert field["ai_value"] == ["001", "CL003", "PL003"]
    assert field["evidence_status"] == EVIDENCE_DIRECT_SOURCE_TEXT
    matches = {
        item["mark_candidate"] for item in field["evidence"]
        if item["provenance"] == PROVENANCE_SOURCE_TEXT
    }
    assert {"CL003", "PL003"} <= matches
    for item in field["evidence"]:
        if item["provenance"] == PROVENANCE_SOURCE_TEXT:
            assert item["address"]["document_id"] == DOCUMENT
            assert item["address"]["drawing_id"] == DRAWING
            assert item["address"]["page_number"] == 1
            assert item["address"]["source_pdf_sha256"] == sha
            assert item["source_bytes"] == SOURCE_BYTES_VERIFIED


# =============================================================================
# Missing evidence is explicit
# =============================================================================
def test_fields_without_evidence_say_so_and_keep_the_report_note():
    pack = build_pack(_repo_for_selby()).to_response()
    fields = {
        field["field"]: field
        for field in pack["documents"][0]["candidates"][0]["evidence"]["fields"]
    }

    for name in ("position", "plate", "holes", "location", "attachments"):
        assert fields[name]["evidence_status"] == EVIDENCE_NO_EVIDENCE
        assert fields[name]["evidence"] == []
        assert fields[name]["decision_required"] is True
        assert fields[name]["note"]

    assert fields["connected_member_marks"]["evidence_status"] == \
        EVIDENCE_AI_INTERPRETATION_ONLY
    assert fields["connected_member_marks"]["provenance"] == PROVENANCE_AI_INTERPRETATION
    assert fields["connected_member_marks"]["ai_value"] == ["001", "PL028"]
    assert fields["material"]["evidence_status"] == EVIDENCE_AI_INTERPRETATION_ONLY
    assert fields["material"]["decision_required"] is True


# =============================================================================
# Conflicting / incorrect source references
# =============================================================================
def test_an_annotation_with_different_source_bytes_is_a_conflict_and_is_not_cited():
    repo = _repo_for_selby(annotations=[annotation_row(sha=OTHER_SHA)])
    pack = build_pack(repo).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]

    assert evidence["page_evidence"] == []
    codes = [conflict["code"] for conflict in evidence["conflicts"]]
    assert CONFLICT_ANNOTATION_SOURCE_BYTES_MISMATCH in codes
    assert pack["counts"]["evidence_conflicts"] >= 1
    mark_field = next(f for f in evidence["fields"]
                      if f["field"] == "connected_member_marks")
    assert mark_field["evidence_status"] == EVIDENCE_AI_INTERPRETATION_ONLY


def test_an_annotation_on_another_page_or_drawing_is_never_linked():
    repo = _repo_for_selby(annotations=[
        annotation_row(page=2),
        annotation_row(drawing_id="DWG-OTHER"),
    ])
    pack = build_pack(repo).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]

    assert evidence["page_evidence"] == []
    mark_field = next(f for f in evidence["fields"]
                      if f["field"] == "connected_member_marks")
    assert mark_field["evidence_status"] == EVIDENCE_AI_INTERPRETATION_ONLY


def test_a_citation_is_a_human_recorded_address_and_never_changes_the_ai_value():
    repo = _repo_for_selby(
        citations=[citation(kind="SOURCE")], revision=3,
    )
    pack = build_pack(repo).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]
    mark_field = next(f for f in evidence["fields"]
                      if f["field"] == "connected_member_marks")

    assert pack["citations_state"]["state"] == CITATIONS_LOADED
    assert mark_field["evidence_status"] == EVIDENCE_HUMAN_RECORDED_CITATION
    cited = [item for item in mark_field["evidence"]
             if item["provenance"] == PROVENANCE_HUMAN_RECORDED]
    assert len(cited) == 1
    assert cited[0]["citation_kind"] == "SOURCE"
    assert cited[0]["address"]["document_id"] == DOCUMENT
    assert cited[0]["address"]["page_number"] == 1
    assert cited[0]["address"]["annotation_x"] == 100.0
    # The citation carries no value, and the AI value/provenance are untouched.
    assert "value" not in cited[0] or cited[0]["value"] is None
    assert mark_field["ai_value"] == ["001", "PL028"]
    assert mark_field["provenance"] == PROVENANCE_AI_INTERPRETATION
    assert candidate["review"]["state"] == "BLOCKED"


def test_a_citation_naming_another_document_is_a_conflict_and_is_not_attached():
    repo = _repo_for_selby(
        citations=[citation(document_id="DOC-OTHER")], revision=3,
    )
    pack = build_pack(repo).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    mark_field = next(f for f in candidate["evidence"]["fields"]
                      if f["field"] == "connected_member_marks")

    assert mark_field["evidence_status"] != EVIDENCE_HUMAN_RECORDED_CITATION
    codes = [conflict["code"] for conflict in mark_field["conflicts"]]
    assert CONFLICT_CITATION_DOCUMENT_MISMATCH in codes


def test_a_citation_with_no_document_id_is_unverified_and_is_not_attached():
    repo = _repo_for_selby(
        citations=[citation(document_id=None)], revision=3,
    )
    pack = build_pack(repo).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    mark_field = next(f for f in candidate["evidence"]["fields"]
                      if f["field"] == "connected_member_marks")

    codes = [conflict["code"] for conflict in mark_field["conflicts"]]
    assert CONFLICT_CITATION_DOCUMENT_UNVERIFIED in codes
    assert mark_field["evidence_status"] != EVIDENCE_HUMAN_RECORDED_CITATION


# =============================================================================
# Multiple documents / package-id collision
# =============================================================================
def _two_document_repo(*, citations=()):
    ga = load_pages("sarsfield_ga_page_extractions.json")
    fabs = load_pages("sarsfield_fabs_page_extractions.json")
    return FakeRepository(
        documents=[
            document("DOC-GA", sha=DOC_SHA, file_name="GA.pdf", page_count=11,
                     role="STRUCTURAL_GA"),
            document("DOC-FABS", sha=OTHER_SHA, file_name="FABs.pdf", page_count=51),
        ],
        drawings=[
            drawing("DWG-GA", "DOC-GA", page_count=11),
            drawing("DWG-FABS", "DOC-FABS", page_count=51),
        ],
        drawing_sets=[{"id": "SET-1", "name": "Sarsfield", "status": "completed",
                       "total_pages": 62, "pages_analysed": 62}],
        captures={
            "DWG-GA": capture_rows(ga, drawing_id="DWG-GA", run_id="RUN-GA"),
            "DWG-FABS": capture_rows(fabs, drawing_id="DWG-FABS", run_id="RUN-FABS"),
        },
        members=[{"id": "m1", "mark": "001"}],
        citations=citations,
        revision=3 if citations else None,
    )


def test_two_real_documents_keep_their_evidence_addresses_separate():
    pack = build_pack(_two_document_repo()).to_response()
    assert len(pack["documents"]) == 2
    ga, fabs = pack["documents"]
    assert ga["document"]["document_id"] == "DOC-GA"
    assert fabs["document"]["document_id"] == "DOC-FABS"
    assert all(
        candidate["evidence"]["source"]["document"]["document_id"] == "DOC-GA"
        for candidate in ga["candidates"]
    )
    assert all(
        candidate["evidence"]["source"]["document"]["document_id"] == "DOC-FABS"
        for candidate in fabs["candidates"]
    )
    assert all(
        candidate["evidence"]["source"]["drawing"]["drawing_id"] == "DWG-GA"
        for candidate in ga["candidates"]
    )
    assert all(
        candidate["evidence"]["source"]["drawing"]["drawing_id"] == "DWG-FABS"
        for candidate in fabs["candidates"]
    )


def test_an_annotation_from_another_document_is_never_attached_across_a_shared_page():
    repo = _two_document_repo()
    # ONE SYNTHETIC occurrence, recorded against the GA drawing's page 1 only.
    repo.annotations = [annotation_row(drawing_id="DWG-GA", page=1, sha=DOC_SHA)]
    pack = build_pack(repo).to_response()

    ga, fabs = pack["documents"]
    ga_page_one = [
        candidate for candidate in ga["candidates"]
        if candidate["source"]["page"] == 1
    ]
    fabs_page_one = [
        candidate for candidate in fabs["candidates"]
        if candidate["source"]["page"] == 1
    ]
    assert ga_page_one and fabs_page_one
    assert ga_page_one[0]["evidence"]["page_evidence"]
    assert fabs_page_one[0]["evidence"]["page_evidence"] == []


def test_a_package_id_repeated_across_documents_attaches_no_citation():
    # Both real documents start at RP-0001, so the id alone is NOT an identity.
    pack = build_pack(_two_document_repo(
        citations=[citation(document_id="DOC-GA")],
    )).to_response()

    candidates = [
        candidate
        for lineage in pack["documents"]
        for candidate in lineage["candidates"]
        if candidate["package_id"] == "RP-0001"
    ]
    assert len(candidates) == 2
    for candidate in candidates:
        mark_field = next(
            field for field in candidate["evidence"]["fields"]
            if field["field"] == "connected_member_marks"
        )
        assert mark_field["evidence_status"] != EVIDENCE_HUMAN_RECORDED_CITATION
        assert candidate["evidence"]["citations"]["package_id_ambiguous"] is True
        assert CONFLICT_CITATION_PACKAGE_AMBIGUOUS in [
            conflict["code"] for conflict in candidate["evidence"]["conflicts"]
        ]


# =============================================================================
# Grouping — identical full address only
# =============================================================================
SYNTHETIC_PAGES = [
    {
        "page_number": 1,
        "drawing_number": "S101",
        "drawing_title": "SYNTHETIC",
        "revision": "A",
        "raw_members": [{"mark": "B1", "section": "100UC15", "length_mm": 1000}],
        "raw_connections": [
            {
                "detail_reference": None, "grid_reference": None,
                "connects_members": ["B1"], "connection_type": "bolted",
                "bolts": [], "plates": [], "welds": [], "confidence": 80,
            },
            {
                "detail_reference": None, "grid_reference": None,
                "connects_members": ["B1"], "connection_type": "bolted",
                "bolts": [], "plates": [], "welds": [], "confidence": 80,
            },
        ],
        "parse_failed": False,
    },
]


def _synthetic_repo(annotations, *, members=(("m1", "B1"),)):
    return FakeRepository(
        documents=[document(file_name="synthetic.pdf", page_count=1)],
        drawings=[drawing(page_count=1)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(SYNTHETIC_PAGES)},
        members=[{"id": member_id, "mark": mark} for member_id, mark in members],
        annotations=annotations,
        revision=None,
    )


def test_grouping_requires_one_identical_full_evidence_address():
    # Two SYNTHETIC candidates on the same page, each exactly naming B1, and one
    # SYNTHETIC occurrence that both match at the same address.
    pack = build_pack(_synthetic_repo([annotation_row(mark="B1", text="B1")])).to_response()
    groups = pack["task_groups"]
    assert len(groups) == 1
    group = groups[0]
    assert group["field"] == "connected_member_marks"
    assert group["member_count"] == 2
    assert {member["package_id"] for member in group["members"]} == {"RP-0001", "RP-0002"}
    assert group["evidence_address"]["page_number"] == 1
    assert group["evidence_address"]["annotation_x"] == 100.0
    assert "Presentation grouping only" in group["statement"]


def test_the_grouped_members_position_attachments_task_names_all_three_fields():
    # SYNTHETIC candidates whose member mark is NOT a validated project member: 7AC
    # offers the grouped task, whose declared payload carries marks, position and
    # attachments. The pack associates it with exactly those three fields.
    pack = build_pack(_synthetic_repo([], members=())).to_response()
    candidate = pack["documents"][0]["candidates"][0]
    evidence = candidate["evidence"]
    grouped = [
        task for task in evidence["tasks"]
        if task["answer_type"] == "MEMBER_POSITION_ATTACHMENTS"
    ]
    assert len(grouped) == 1
    assert grouped[0]["field_name"] is None
    for field in ("connected_member_marks", "position", "attachments"):
        assert evidence["tasks_by_field"][field] == [grouped[0]["task_id"]]


def test_a_different_coordinate_prevents_grouping():
    rows = [
        annotation_row(mark="B1", text="B1", x=100.0, y=200.0),
        annotation_row(mark="B1", text="B1", x=300.0, y=400.0),
    ]
    pack = build_pack(_synthetic_repo(rows)).to_response()
    assert pack["task_groups"] == []


# =============================================================================
# Ambiguous lineage / parse failures
# =============================================================================
def test_an_ambiguous_lineage_produces_no_candidates_and_no_evidence():
    repo = FakeRepository(
        documents=[document()],
        drawings=[drawing("DWG-A"), drawing("DWG-B")],
        drawing_sets=[DRAWING_SET],
        captures={},
    )
    pack = build_pack(repo).to_response()
    lineage = pack["documents"][0]
    assert lineage["state"] == LINEAGE_AMBIGUOUS
    assert lineage["candidates"] == []
    assert pack["counts"]["evidence_candidates"] == 0


def test_real_arkles_parse_failed_pages_remain_stated():
    pages = load_pages("arkles_strand_page_extractions.json")
    failed = tuple(sorted(p["page_number"] for p in pages if p.get("parse_failed")))
    repo = FakeRepository(
        documents=[document(file_name="Arkles.pdf", page_count=41)],
        drawings=[drawing(page_count=41)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(pages)},
    )
    pack = build_pack(repo).to_response()
    assert tuple(pack["documents"][0]["coverage"]["parse_failed_pages"]) == failed
    assert pack["counts"]["evidence_candidates"] == 3


# =============================================================================
# Cross-project isolation
# =============================================================================
def test_every_project_scoped_read_is_scoped_to_the_authorized_project():
    repo = _repo_for_selby()
    build_evidence_task_pack(
        "P", inventory=build_source_inventory("P", repository=repo, captures=capture_module),
        repository=repo, annotations=annotation_module, capture_reader=capture_module,
    )
    project_scoped = {
        "project_documents_for_project", "document_extraction_states",
        "drawing_sets_for_project", "member_rows_for_project",
        "pdf_annotation_occurrences_for_project", "latest_recorded_revision",
        "load_review_citations",
    }
    for name, args in repo.calls:
        if name in project_scoped:
            assert args and args[0] == "P", (name, args)


# =============================================================================
# The route boundary
# =============================================================================
def _route_client(monkeypatch, *, pack=None):
    import app.main as main

    monkeypatch.setattr(main, "_authorized_project", lambda project_id, reviewer: {
        "id": project_id, "user_id": reviewer.user_id,
    })
    if pack is not None:
        monkeypatch.setattr(main, "build_evidence_task_pack", lambda project_id: pack)
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(user_id="u-1")
    return client, main


class _EmptyPack:
    def to_response(self):
        return {
            "schema": "steelspec-evidence-task-pack-1",
            "documents": [], "unattributed": [],
            "counts": {"evidence_candidates": 0},
            "engineering_approval": False, "fabrication_ready": False,
        }


def test_the_route_requires_an_authenticated_reviewer():
    import app.main as main

    main.app.dependency_overrides.clear()
    response = TestClient(main.app).get(
        "/production/review/P/source-inventory/evidence"
    )
    assert response.status_code == 401


def test_the_route_takes_no_selector(monkeypatch):
    client, main = _route_client(monkeypatch, pack=_EmptyPack())
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence?document_id=DOC-1"
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == "EVIDENCE_TASK_PACK_INPUT_REFUSED"


def test_the_route_returns_the_pack_and_states_no_approval(monkeypatch):
    client, main = _route_client(monkeypatch, pack=_EmptyPack())
    try:
        response = client.get("/production/review/P/source-inventory/evidence")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["engineering_approval"] is False
    assert response.json()["fabrication_ready"] is False


def test_the_route_answers_an_inventory_refusal_with_503(monkeypatch):
    client, main = _route_client(monkeypatch)

    def refuse(project_id):
        raise SourceInventoryRefused(
            "SOURCE_INVENTORY_STORE_UNAVAILABLE", "a table this pack reads is absent"
        )

    monkeypatch.setattr(main, "build_evidence_task_pack", refuse)
    try:
        response = client.get("/production/review/P/source-inventory/evidence")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 503


# =============================================================================
# Purity
# =============================================================================
def test_citation_reads_default_to_the_review_store_not_the_general_repository():
    from app.engineering_data import connection_review_repository

    class GeneralRepositoryOnly:
        pass

    selected = pack_module._citation_store_for(GeneralRepositoryOnly())
    assert selected is connection_review_repository
    assert callable(connection_review_repository.latest_recorded_revision)
    assert callable(connection_review_repository.load_review_citations)

    class FakeStore:
        def latest_recorded_revision(self, project_id):
            return 1

        def load_review_citations(self, project_id, revision):
            return ()

    assert pack_module._citation_store_for(FakeStore()) is not None
    assert isinstance(pack_module._citation_store_for(FakeStore()), FakeStore)


def test_the_pack_module_contains_no_write_and_no_ai_or_database_import():
    source = (REPO / "app/production_review/evidence_task_pack.py").read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    for forbidden in ("anthropic", "openai", "supabase", "cadquery", "app.pipeline"):
        assert not [name for name in imported if forbidden in name]
    for write in ("insert_", "update_project", "upsert", "delete(", "storage.from_"):
        assert write not in source, write
