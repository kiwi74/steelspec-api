"""
M1.42 — tests for the coordinate-anchored evidence viewer
(`app.production_review.evidence_viewer` and its route).

REAL
====
  * The pinned Selby `FABs.pdf` and the real Sarsfield `FABS.pdf` are read with
    the genuine J28 extractor when present. Those tests SKIP when the file is
    absent; they never substitute a fixture and call it real.
  * Candidate/annotation addresses in those tests are the extractor's own
    recorded values.

SYNTHETIC
=========
  * The database is an in-memory repository double.
  * Synthetic one-page ReportLab PDFs and synthetic occurrence rows exercise the
    coordinate refusals, citation selector, SHA conflicts, rendering failures and
    rotated/offset MediaBox cases.
  * Synthetic `ReviewFieldCitation` objects exercise the human-recorded selector.

No test reaches a live database, storage, network or AI provider. A passing
crop is NOT an engineering interpretation, approval or fabrication instruction.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.production_review.evidence_viewer as viewer_module
from app.cad_engine.connection_review_snapshot import ReviewFieldCitation
from app.engineering_data import page_extraction_capture as capture_module
from app.engineering_data import pdf_annotation_evidence as annotation_module
from app.production_review.evidence_viewer import (
    ASSOCIATION_UNVERIFIED,
    ASSOCIATION_VERIFIED,
    CROP_MARGIN_PT,
    EVIDENCE_FIELD_CITATION,
    EVIDENCE_SOURCE_TEXT,
    MAX_CROP_MARGIN_PT,
    MAX_RENDERED_BYTES,
    PROVENANCE_HUMAN_RECORDED,
    PROVENANCE_SOURCE_TEXT,
    EvidenceViewerRefused,
    resolve_evidence_view as _resolve_evidence_view,
)


def resolve_evidence_view(project_id, **kwargs):
    """Every test addresses the authorized owner; the production route passes it."""
    kwargs.setdefault("owner_id", "owner-1")
    return _resolve_evidence_view(project_id, **kwargs)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

DOCUMENT = "DOC-1"
DRAWING = "DWG-1"
RUN = "RUN-1"

SELBY_FABS = (
    Path.home() / "Downloads" / "SteelSpec" / "FABs.pdf"
)
SARSFIELD_FABS = Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield" / "FABS.pdf"


# =============================================================================
# Synthetic PDFs
# =============================================================================
def make_pdf(*, width=400, height=300, rotation=0, mediabox=None) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, NumberObject
    from reportlab.pdfgen import canvas as _canvas

    buffer = io.BytesIO()
    canvas = _canvas.Canvas(buffer, pagesize=(width, height), pageCompression=0)
    canvas.setFont("Helvetica", 10)
    canvas.drawString(50, 200, "PL028")
    canvas.showPage()
    canvas.save()
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(buffer.getvalue()))
    writer = PdfWriter()
    page = writer.add_page(reader.pages[0])
    if rotation:
        # Set /Rotate directly so a NON-right-angle value can also be exercised.
        page[NameObject("/Rotate")] = NumberObject(rotation)
    if mediabox is not None:
        from pypdf.generic import RectangleObject

        page.mediabox = RectangleObject(mediabox)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# =============================================================================
# Real capture helpers
# =============================================================================
def load_pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def capture_rows(pages, *, drawing_id=DRAWING, run_id=RUN) -> list[dict]:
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
            "captured_at": "2026-01-01T00:00:00+00:00",
        }
        for page in pages
    ]


def annotation_row(*, drawing_id=DRAWING, page=1, x=50.0, y=100.0,
                   text="PL028", mark="PL028", sha=None, run=RUN,
                   extracted_at="2026-01-02T00:00:00+00:00") -> dict:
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
        "mark_readable": True,
        "operator_count": 1,
        "duplicate_operator_count": 0,
        "schedule_row_candidate": True,
        "tag_box_present": True,
        "leader_present": False,
        "source_pdf_sha256": sha,
        "rule_set": [["mark", "test"]],
        "evidence": {"raw_text_run": text, "text_op_index": 1,
                     "nearby_text_runs": []},
        "extracted_at": extracted_at,
    }


def document_row(*, sha=None, project_id="P", page_count=1,
                 storage_path="owner-1/P/source.pdf", document_id=DOCUMENT):
    return {
        "id": document_id,
        "project_id": project_id,
        "storage_path": storage_path,
        "file_name": "FABs.pdf",
        "source_format": "PDF",
        "byte_size": 1,
        "page_count": page_count,
        "content_sha256": sha,
        "role": "FABRICATION",
        "revision_label": "A",
        "supersedes_document_id": None,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def drawing_row(*, drawing_id=DRAWING, document_id=DOCUMENT, page_count=1,
                drawing_set_id="SET-1"):
    return {
        "id": drawing_id,
        "drawing_set_id": drawing_set_id,
        "file_name": "FABs.pdf",
        "storage_path": "secret/drawing.pdf",
        "page_count": page_count,
        "document_id": document_id,
    }


class FakeRepository:
    def __init__(self, *, documents=(), drawings=(), drawing_sets=(), captures=None,
                 members=(), selected=None, annotations=(), citations=(),
                 revision=None, store_error=None):
        self.documents = list(documents)
        self.drawings = list(drawings)
        self.drawing_sets = list(drawing_sets)
        self.captures = dict(captures or {})
        self.members = list(members)
        self.selected = dict(selected or {})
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
        return []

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

    def document_for_drawing(self, drawing_id):
        self.calls.append(("document_for_drawing", (drawing_id,)))
        self._guard()
        for drawing in self.drawings:
            if drawing.get("id") == drawing_id:
                document_id = drawing.get("document_id")
                return next(
                    (d for d in self.documents if d.get("id") == document_id), None
                )
        return None

    def latest_recorded_revision(self, project_id):
        self.calls.append(("latest_recorded_revision", (project_id,)))
        self._guard()
        return self.revision

    def load_review_citations(self, project_id, review_revision):
        self.calls.append(("load_review_citations", (project_id, review_revision)))
        self._guard()
        return self.citations

    def __getattr__(self, name):
        raise AssertionError(f"the viewer invoked an undeclared repository method {name!r}")


DRAWING_SET = {"id": "SET-1", "name": "FABs", "status": "completed",
               "total_pages": 1, "pages_analysed": 1}


def synthetic_repo(payload: bytes, *, annotations=None, citations=(), revision=None,
                   documents=None, drawings=None, selected=None, captures=None,
                   page_count=1) -> FakeRepository:
    sha = hashlib.sha256(payload).hexdigest()
    return FakeRepository(
        documents=documents or [document_row(sha=sha, page_count=page_count)],
        drawings=drawings or [drawing_row(page_count=page_count)],
        drawing_sets=[DRAWING_SET],
        captures=captures if captures is not None else {},
        annotations=annotations or [],
        citations=citations,
        revision=revision,
        selected=selected,
    )


def bytes_reader(payload: bytes):
    calls = []

    def read(path):
        calls.append(path)
        return payload

    read.calls = calls
    return read


# =============================================================================
# The coordinate conversion, stated and pinned
# =============================================================================
def test_the_top_left_point_rectangle_is_exactly_the_source_convention():
    rect, region = viewer_module._crop(1000.0, 500.0, 100.0, 200.0, 140.0)
    assert rect == (0.0, 60.0, 240.0, 340.0)
    assert region == (0.0, 0.12, 0.24, 0.68)
    # The point itself is inside the crop and was not moved.
    x0, y0, x1, y1 = rect
    assert x0 <= 100.0 <= x1 and y0 <= 200.0 <= y1


def test_the_margin_is_clipped_to_the_page_never_moved_to_fit():
    rect, region = viewer_module._crop(400.0, 300.0, 10.0, 10.0, 140.0)
    assert rect == (0.0, 0.0, 150.0, 150.0)
    assert region == (0.0, 0.0, 0.375, 0.5)
    with pytest.raises(EvidenceViewerRefused) as refused:
        viewer_module._crop(400.0, 300.0, 410.0, 10.0, 140.0)
    assert refused.value.code == "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE"


# =============================================================================
# REAL PDFs
# =============================================================================
def _selby_real():
    from app.accuracy import selby_sheet_005

    path = selby_sheet_005.find_source_document()
    if path is None:
        return None
    return path, selby_sheet_005.SOURCE_DOCUMENT_SHA256


@pytest.mark.skipif(_selby_real() is None,
                    reason="the pinned Selby FABs.pdf is not present on this machine")
def test_real_selby_annotation_renders_the_exact_recorded_region():
    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    path, sha = _selby_real()
    payload = path.read_bytes()
    evidence = extract_annotations(path, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"
    occurrence = next(row for row in rows if row.get("mark_candidate") == "PL028")
    page = capture_rows(load_pages("selby_square_page_extractions.json"))
    repo = FakeRepository(
        documents=[document_row(sha=sha, page_count=32)],
        drawings=[drawing_row(page_count=32)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: page},
        annotations=rows,
    )
    read = bytes_reader(payload)
    view = resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=occurrence["annotation_x"],
        annotation_y=occurrence["annotation_y"],
        repository=repo, capture_reader=capture_module, source_reader=read,
    )
    response = view.to_response()

    assert read.calls == ["owner-1/P/source.pdf"]
    assert response["evidence"]["kind"] == "SOURCE_TEXT"
    assert response["evidence"]["provenance"] == "SOURCE_TEXT"
    assert response["evidence"]["annotation_x"] == occurrence["annotation_x"]
    assert response["evidence"]["annotation_y"] == occurrence["annotation_y"]
    assert response["evidence"]["raw_text_run"] == occurrence["evidence"]["raw_text_run"]
    assert response["association"]["state"] == ASSOCIATION_VERIFIED
    assert response["document"]["content_sha256"] == sha
    assert response["page"]["drawing_number"] == "001"
    assert response["page"]["width_pt"] > 0 and response["page"]["height_pt"] > 0
    x0, y0, x1, y1 = response["crop"]["rect_pt"]
    assert x0 <= occurrence["annotation_x"] <= x1
    assert y0 <= occurrence["annotation_y"] <= y1
    assert 0 <= response["crop"]["region_normalised"][0] < \
        response["crop"]["region_normalised"][2] <= 1
    assert 0 <= response["crop"]["region_normalised"][1] < \
        response["crop"]["region_normalised"][3] <= 1
    png = base64.b64decode(response["render"]["base64"])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) <= MAX_RENDERED_BYTES
    assert abs(response["crop"]["width_px"] - response["crop"]["planned_width_px"]) <= 1
    assert abs(response["crop"]["height_px"] - response["crop"]["planned_height_px"]) <= 1
    assert response["engineering_approval"] is False
    assert response["fabrication_ready"] is False

    # THE REAL CROP CONTAINS THE EVIDENCE. Rebuild the same rectangle from the
    # response and read the cropped page's own text: the recorded mark is inside it.
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import RectangleObject

    source = PdfReader(str(path))
    page = source.pages[0]
    height = float(page.mediabox.height)
    x0, y0, x1, y1 = response["crop"]["rect_pt"]
    writer = PdfWriter()
    writer.add_page(page)
    writer.pages[0].cropbox = RectangleObject(
        [x0, height - y1, x1, height - y0]
    )
    buffer = io.BytesIO()
    writer.write(buffer)
    cropped = " ".join(
        (PdfReader(io.BytesIO(buffer.getvalue())).pages[0].extract_text() or "").split()
    )
    assert occurrence["mark_candidate"] in cropped


@pytest.mark.skipif(not SARSFIELD_FABS.is_file(),
                    reason="the real Sarsfield FABS.pdf is not present on this machine")
def test_real_sarsfield_annotation_renders():
    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    payload = SARSFIELD_FABS.read_bytes()
    sha = hashlib.sha256(payload).hexdigest()
    evidence = extract_annotations(SARSFIELD_FABS, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"
    occurrence = next(row for row in rows if row.get("mark_candidate") == "PL003")
    repo = FakeRepository(
        documents=[document_row(sha=sha, page_count=51)],
        drawings=[drawing_row(page_count=51)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(
            load_pages("sarsfield_fabs_page_extractions.json"))},
        annotations=rows,
    )
    view = resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=occurrence["annotation_x"],
        annotation_y=occurrence["annotation_y"],
        repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    response = view.to_response()
    assert response["association"]["state"] == ASSOCIATION_VERIFIED
    assert response["evidence"]["mark_candidate"] == "PL003"
    assert response["page"]["drawing_number"] is not None
    assert base64.b64decode(response["render"]["base64"]).startswith(b"\x89PNG")

    # The real crop's own text layer carries the recorded mark.
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import RectangleObject

    page = PdfReader(str(SARSFIELD_FABS)).pages[0]
    height = float(page.mediabox.height)
    x0, y0, x1, y1 = response["crop"]["rect_pt"]
    writer = PdfWriter()
    writer.add_page(page)
    writer.pages[0].cropbox = RectangleObject([x0, height - y1, x1, height - y0])
    buffer = io.BytesIO()
    writer.write(buffer)
    cropped = " ".join(
        (PdfReader(io.BytesIO(buffer.getvalue())).pages[0].extract_text() or "").split()
    )
    assert "PL003" in cropped


# =============================================================================
# Synthetic PDFs — refusals and selectors
# =============================================================================
def test_a_synthetic_valid_address_renders():
    payload = make_pdf(width=400, height=300)
    sha = hashlib.sha256(payload).hexdigest()
    rows = [annotation_row(x=50.0, y=100.0, sha=sha)]
    repo = synthetic_repo(payload, annotations=rows)
    view = resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=50.0, annotation_y=100.0,
        repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    response = view.to_response()
    assert response["association"]["state"] == ASSOCIATION_VERIFIED
    assert response["crop"]["rect_pt"] == [0.0, 0.0, 190.0, 240.0]
    assert response["crop"]["region_normalised"] == [0.0, 0.0, 0.475, 0.8]


def test_a_coordinate_that_is_not_recorded_is_not_found():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(x=50.0, y=100.0, sha=sha)])
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=51.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND"


def test_a_recorded_coordinate_off_the_page_is_refused_before_rendering():
    payload = make_pdf(width=400, height=300)
    sha = hashlib.sha256(payload).hexdigest()
    rows = [annotation_row(x=410.0, y=100.0, sha=sha)]
    repo = synthetic_repo(payload, annotations=rows)
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=410.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE"


def test_an_occurrence_with_conflicting_source_bytes_is_refused_and_not_downloaded():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [annotation_row(sha="f" * 64)]          # occurrence says another document
    repo = synthetic_repo(payload, annotations=rows)
    read = bytes_reader(payload)
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module, source_reader=read,
        )
    assert refused.value.code == "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH"
    assert read.calls == []


def test_downloaded_bytes_that_do_not_hash_to_the_document_are_refused():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [annotation_row(sha=sha)]
    repo = synthetic_repo(payload, annotations=rows)
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload + b"tampered"),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH"


def test_a_document_of_another_project_is_refused():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(
        payload, annotations=[annotation_row(sha=sha)],
        documents=[document_row(sha=sha, project_id="OTHER")],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_MISMATCH"


def test_a_storage_path_outside_the_authorized_prefix_is_refused_before_reading():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(
        payload, annotations=[annotation_row(sha=sha)],
        documents=[document_row(sha=sha, storage_path="other-owner/P/source.pdf")],
    )
    read = bytes_reader(payload)
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module, source_reader=read,
        )
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_MISMATCH"
    assert read.calls == []


def test_a_drawing_of_another_project_is_not_found():
    payload = make_pdf()
    repo = synthetic_repo(
        payload, annotations=[],
        drawings=[drawing_row(drawing_id="DWG-OTHER")],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND"


def test_a_drawing_with_no_document_is_refused():
    payload = make_pdf()
    repo = synthetic_repo(
        payload, annotations=[],
        drawings=[drawing_row(document_id=None)],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED"


def test_an_ambiguous_lineage_is_refused():
    payload = make_pdf()
    repo = synthetic_repo(
        payload, annotations=[],
        drawings=[drawing_row(drawing_id="DWG-A"), drawing_row(drawing_id="DWG-B")],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id="DWG-A", page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS"


def test_a_drawing_that_is_not_the_selected_lineage_is_refused():
    payload = make_pdf()
    repo = synthetic_repo(
        payload, annotations=[],
        drawings=[drawing_row(drawing_id="DWG-A"), drawing_row(drawing_id="DWG-B")],
        selected={DOCUMENT: "DWG-A"},
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id="DWG-B", page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED"


def test_a_missing_source_object_is_a_source_unavailable_refusal():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])

    def missing(path):
        raise FileNotFoundError("no such object")

    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module, source_reader=missing,
        )
    assert refused.value.code == "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE"


def test_non_pdf_bytes_are_a_render_failure():
    payload = b"this is not a PDF"
    rows = [annotation_row(sha=None)]
    repo = synthetic_repo(payload, annotations=rows)
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_RENDER_FAILED"


def test_a_right_angle_page_rotation_is_rendered_and_stated():
    payload = make_pdf(rotation=90)
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    view = resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=50.0, annotation_y=100.0,
        repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    response = view.to_response()
    assert response["page"]["rotation"] == 90
    assert response["crop"]["page_rotation"] == 90
    assert response["crop"]["display_axes_swapped"] is True
    # The unrotated crop rectangle is unchanged; the DISPLAYED axes are swapped.
    assert response["crop"]["rect_pt"] == [0.0, 0.0, 190.0, 240.0]
    assert response["crop"]["width_px"] == response["crop"]["planned_width_px"]
    assert response["crop"]["height_px"] == response["crop"]["planned_height_px"]
    assert response["crop"]["width_px"] > response["crop"]["height_px"]


def test_a_non_right_angle_rotation_is_refused_without_guessing():
    payload = make_pdf(rotation=45)
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_PAGE_ROTATED_UNSUPPORTED"


def test_a_non_zero_media_box_origin_is_refused_without_translation():
    payload = make_pdf(mediabox=[10, 20, 410, 320])
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_COORDINATE_FRAME_UNSUPPORTED"


def test_an_oversized_margin_is_refused():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            margin_pt=MAX_CROP_MARGIN_PT + 1,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_INPUT_REFUSED"


def test_an_unverified_association_is_stated_not_claimed_verified():
    payload = make_pdf()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=None)])
    view = resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=50.0, annotation_y=100.0,
        repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    assert view.to_response()["association"]["state"] == ASSOCIATION_UNVERIFIED


# =============================================================================
# The FIELD_CITATION selector
# =============================================================================
def citation(*, document_id=DOCUMENT, package_id="RP-0001", field="plate",
             ordinal=1, x=50.0, y=100.0, revision=3):
    return ReviewFieldCitation(
        project_id="P", review_revision=revision,
        review_package_id=package_id, field_name=field, ordinal=ordinal,
        citation_kind="SOURCE", document_id=document_id,
        drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=x, annotation_y=y, extractor_version="test-extractor-1",
        anchor={"note": "address only"},
    )


def test_a_matching_citation_is_labelled_human_recorded_and_rendered():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(
        payload, annotations=[annotation_row(sha=sha)],
        citations=[citation()], revision=3,
    )
    view = resolve_evidence_view(
        "P", evidence_kind=EVIDENCE_FIELD_CITATION,
        drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=50.0, annotation_y=100.0,
        review_revision=3, review_package_id="RP-0001", field_name="plate",
        ordinal=1, repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    response = view.to_response()
    assert response["evidence"]["provenance"] == PROVENANCE_HUMAN_RECORDED
    assert response["evidence"]["citation"]["field_name"] == "plate"
    assert response["evidence"]["citation"]["citation_kind"] == "SOURCE"
    assert base64.b64decode(response["render"]["base64"]).startswith(b"\x89PNG")


def test_a_citation_naming_another_document_is_refused():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(
        payload, annotations=[annotation_row(sha=sha)],
        citations=[citation(document_id="DOC-OTHER")], revision=3,
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", evidence_kind=EVIDENCE_FIELD_CITATION,
            drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            review_revision=3, review_package_id="RP-0001", field_name="plate",
            ordinal=1, repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_MISMATCH"


def test_a_citation_selector_is_required_for_the_citation_kind():
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_view(
            "P", evidence_kind=EVIDENCE_FIELD_CITATION,
            drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
        )
    assert refused.value.code == "EVIDENCE_VIEWER_INPUT_REFUSED"


# =============================================================================
# Read-only and resource behaviour
# =============================================================================
def test_the_temporary_file_is_removed_and_nothing_is_written_to_storage():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    created = []
    real_mkstemp = tempfile.mkstemp

    def tracked(*args, **kwargs):
        fd, path = real_mkstemp(*args, **kwargs)
        created.append(path)
        return fd, path

    original = viewer_module.tempfile.mkstemp
    viewer_module.tempfile.mkstemp = tracked
    try:
        resolve_evidence_view(
            "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
            annotation_x=50.0, annotation_y=100.0,
            repository=repo, capture_reader=capture_module,
            source_reader=bytes_reader(payload),
        )
    finally:
        viewer_module.tempfile.mkstemp = original
    assert created and not any(Path(path).exists() for path in created)


def test_only_project_scoped_reads_are_performed():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = synthetic_repo(payload, annotations=[annotation_row(sha=sha)])
    resolve_evidence_view(
        "P", drawing_id=DRAWING, page_number=1, analysis_run_id=RUN,
        annotation_x=50.0, annotation_y=100.0,
        repository=repo, capture_reader=capture_module,
        source_reader=bytes_reader(payload),
    )
    project_scoped = {
        "project_documents_for_project", "drawing_sets_for_project",
        "member_rows_for_project", "pdf_annotation_occurrences_for_project",
    }
    for name, args in repo.calls:
        if name in project_scoped:
            assert args and args[0] == "P", (name, args)


# =============================================================================
# The route boundary
# =============================================================================
def _route_client(monkeypatch, *, view=None):
    import app.main as main

    monkeypatch.setattr(main, "_authorized_project", lambda project_id, reviewer: {
        "id": project_id, "user_id": reviewer.user_id,
    })
    if view is not None:
        monkeypatch.setattr(main, "resolve_evidence_view", lambda *a, **k: view)
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(user_id="u-1")
    return client, main


class _EmptyView:
    def to_response(self):
        return {
            "schema": "steelspec-evidence-viewer-1",
            "engineering_approval": False, "fabrication_ready": False,
            "render": {"rendered": True},
        }


VALID_QUERY = ("?drawing_id=DWG-1&page_number=1&analysis_run_id=RUN-1"
               "&annotation_x=50.0&annotation_y=100.0")


def test_the_crop_route_requires_authentication():
    import app.main as main

    main.app.dependency_overrides.clear()
    response = TestClient(main.app).get(
        "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
    )
    assert response.status_code == 401


def test_the_crop_route_refuses_unknown_and_duplicate_fields(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyView())
    try:
        unknown = client.get(
            "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
            + "&path=secret"
        )
        duplicate = client.get(
            "/production/review/P/source-inventory/evidence/crop"
            "?drawing_id=DWG-1&drawing_id=DWG-2&page_number=1"
            "&analysis_run_id=RUN-1&annotation_x=1&annotation_y=1"
        )
        huge_margin = client.get(
            "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
            + "&margin_pt=100000"
        )
    finally:
        main.app.dependency_overrides.clear()
    assert unknown.status_code == 422
    assert duplicate.status_code == 422
    assert huge_margin.status_code == 422


def test_a_source_text_view_cannot_carry_a_citation_selector(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyView())
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
            + "&review_revision=3"
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == "EVIDENCE_VIEWER_INPUT_REFUSED"


def test_the_crop_route_refuses_a_missing_coordinate(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyView())
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/crop"
            "?drawing_id=DWG-1&page_number=1&analysis_run_id=RUN-1"
            "&annotation_x=50.0"
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 422


def test_the_crop_route_returns_the_view(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyView())
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["engineering_approval"] is False


def test_the_crop_route_maps_named_refusals(monkeypatch):
    client, main = _route_client(monkeypatch)

    def refuse(*args, **kwargs):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH", "bytes disagree"
        )

    monkeypatch.setattr(main, "resolve_evidence_view", refuse)
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/crop" + VALID_QUERY
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == \
        "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH"


# =============================================================================
# Purity
# =============================================================================
def test_the_viewer_module_names_no_upload_ai_or_path_parameter():
    source = (REPO / "app/production_review/evidence_viewer.py").read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    for forbidden in ("anthropic", "openai", "supabase"):
        assert not [name for name in imported if forbidden in name]
    for write in ("upload_page_image", "storage.from_", "insert_", "upsert", "delete("):
        assert write not in source, write
