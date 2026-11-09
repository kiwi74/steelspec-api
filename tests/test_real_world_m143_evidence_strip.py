"""
M1.43 — tests for the one-page evidence strip
(`app.production_review.evidence_strip` and its route).

REAL
====
  * The pinned Selby `FABs.pdf` and the real Sarsfield `FABS.pdf` are read with the
    genuine J28 extractor when present. Those tests SKIP when the file is absent.
  * The recorded occurrence addresses are the extractor's own values, and one real
    crop's text layer is checked for the recorded mark.

SYNTHETIC
=========
  * The database is an in-memory repository double.
  * Synthetic ReportLab PDFs and synthetic occurrence rows exercise mixed success,
    SHA conflicts, rotations, offsets, resource bounds and per-item refusals.
  * The strip runs offline: source bytes are injected, never downloaded from storage.

No test reaches a live database, storage, network or AI provider. A rendered strip
is NOT an engineering interpretation, approval or fabrication instruction.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.production_review.evidence_strip as strip_module
import app.production_review.evidence_viewer as viewer_module
from app.engineering_data import page_extraction_capture as capture_module
from app.engineering_data import pdf_annotation_evidence as annotation_module
from app.production_review.evidence_strip import (
    ASSOCIATION_CONFLICTING,
    STATUS_RENDERED,
    STATUS_REFUSED,
    resolve_evidence_strip,
)
from app.production_review.evidence_viewer import (
    ASSOCIATION_VERIFIED,
    EvidenceViewerRefused,
)
from tests.test_real_world_m142_evidence_viewer import (
    DOCUMENT,
    DRAWING,
    DRAWING_SET,
    RUN,
    SARSFIELD_FABS,
    FakeRepository,
    _selby_real,
    annotation_row,
    bytes_reader,
    capture_rows,
    document_row,
    drawing_row,
    load_pages,
    make_pdf,
)

REPO = Path(__file__).resolve().parents[1]
OWNER = "owner-1"


def strip(repo, payload, *, drawing_id=DRAWING, page_number=1, owner_id=OWNER):
    return resolve_evidence_strip(
        "P", owner_id=owner_id, drawing_id=drawing_id,
        page_number=page_number, repository=repo,
        capture_reader=capture_module, annotation_reader=annotation_module,
        source_reader=bytes_reader(payload),
    )


def strip_with_reader(repo, reader, *, drawing_id=DRAWING, page_number=1):
    return resolve_evidence_strip(
        "P", owner_id=OWNER, drawing_id=drawing_id,
        page_number=page_number, repository=repo,
        capture_reader=capture_module, annotation_reader=annotation_module,
        source_reader=reader,
    )


# =============================================================================
# REAL PDFs
# =============================================================================
@pytest.mark.skipif(_selby_real() is None,
                    reason="the pinned Selby FABs.pdf is not present on this machine")
def test_real_selby_page_one_returns_every_authoritative_occurrence():
    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    path, sha = _selby_real()
    payload = path.read_bytes()
    evidence = extract_annotations(path, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"
    repo = FakeRepository(
        documents=[document_row(sha=sha, page_count=32)],
        drawings=[drawing_row(page_count=32)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(load_pages("selby_square_page_extractions.json"))},
        annotations=rows,
    )
    view = strip(repo, payload)
    response = view.to_response()

    assert response["schema"] == "steelspec-evidence-strip-1"
    assert response["reading_selection"] == "AUTHORITATIVE"
    assert response["counts"]["occurrences"] == len(rows) > 1
    assert response["counts"]["rendered"] == len(rows)
    assert response["counts"]["refused"] == 0
    assert response["counts"]["rendered_and_verified"] == len(rows)
    assert response["page"]["drawing_number"] == "001"
    assert response["page"]["rotation"] == 90
    assert response["overview"]["rendered"] is True
    assert base64.b64decode(response["overview"]["base64"]).startswith(b"\x89PNG")
    assert response["engineering_approval"] is False
    assert response["fabrication_ready"] is False

    for item in response["items"]:
        assert item["status"] == STATUS_RENDERED
        assert item["evidence"]["provenance"] == "SOURCE_TEXT"
        assert item["evidence"]["drawing_id"] == DRAWING
        assert item["evidence"]["page_number"] == 1
        assert item["association"]["state"] == ASSOCIATION_VERIFIED
        assert item["association"]["downloaded_sha256"] == sha
        assert item["crop"]["page_rotation"] == 90
        assert item["crop"]["display_axes_swapped"] is True
        assert item["render"]["rendered"] is True
        assert base64.b64decode(item["render"]["base64"]).startswith(b"\x89PNG")
        assert item["refusal"] is None

    # The real crop for the PL028 occurrence contains the mark in its text layer.
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import RectangleObject

    pl028 = next(i for i in response["items"]
                 if i["evidence"]["mark_candidate"] == "PL028")
    page = PdfReader(str(path)).pages[0]
    height = float(page.mediabox.height)
    x0, y0, x1, y1 = pl028["crop"]["rect_pt"]
    writer = PdfWriter()
    writer.add_page(page)
    writer.pages[0].cropbox = RectangleObject([x0, height - y1, x1, height - y0])
    buffer = io.BytesIO()
    writer.write(buffer)
    cropped = " ".join(
        (PdfReader(io.BytesIO(buffer.getvalue())).pages[0].extract_text() or "").split()
    )
    assert "PL028" in cropped


@pytest.mark.skipif(not SARSFIELD_FABS.is_file(),
                    reason="the real Sarsfield FABS.pdf is not present on this machine")
def test_real_sarsfield_page_one_returns_every_authoritative_occurrence():
    from app.drawing_reading.pdf_annotation_extractor import extract_annotations

    payload = SARSFIELD_FABS.read_bytes()
    sha = hashlib.sha256(payload).hexdigest()
    evidence = extract_annotations(SARSFIELD_FABS, pages=[1], include_geometry=False)
    rows = annotation_module.occurrence_rows(
        evidence, drawing_id=DRAWING, project_id="P", analysis_run_id=RUN,
    )
    for row in rows:
        row["extracted_at"] = "2026-01-02T00:00:00+00:00"
    repo = FakeRepository(
        documents=[document_row(sha=sha, page_count=51)],
        drawings=[drawing_row(page_count=51)],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: capture_rows(
            load_pages("sarsfield_fabs_page_extractions.json"))},
        annotations=rows,
    )
    response = strip(repo, payload).to_response()
    assert response["counts"]["occurrences"] == len(rows) > 1
    assert response["counts"]["rendered"] == len(rows)
    assert response["overview"]["rendered"] is True
    assert {i["evidence"]["mark_candidate"] for i in response["items"]} >= {
        "CL003", "PL003",
    }


# =============================================================================
# Page selection: no occurrences, other page/drawing excluded
# =============================================================================
def test_a_page_with_no_occurrences_is_empty_not_an_error():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={DRAWING: [{
            "drawing_id": DRAWING, "drawing_set_id": "SET-1", "project_id": "P",
            "page_number": 1, "analysis_run_id": RUN, "model": "m",
            "parse_failed": False,
            "payload": {"page_number": 1, "drawing_number": "S1",
                        "drawing_title": "T", "revision": "A",
                        "raw_connections": [], "raw_members": []},
            "captured_at": "2026-01-01T00:00:00+00:00",
        }]},
        annotations=[],
    )
    response = strip(repo, payload).to_response()
    assert response["items"] == []
    assert response["counts"]["occurrences"] == 0
    assert response["counts"]["rendered"] == 0
    assert response["overview"]["rendered"] is True


def test_occurrences_on_another_page_or_drawing_are_excluded():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(page=1, x=50.0, y=100.0, sha=sha),
        annotation_row(page=2, x=50.0, y=100.0, sha=sha),
        annotation_row(drawing_id="DWG-OTHER", page=1, x=50.0, y=100.0, sha=sha),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={},
        annotations=rows,
    )
    response = strip(repo, payload).to_response()
    assert response["counts"]["occurrences"] == 1
    assert response["items"][0]["evidence"]["page_number"] == 1
    assert response["items"][0]["evidence"]["drawing_id"] == DRAWING


# =============================================================================
# Per-item refusals: mixed success, SHA conflict, render failure
# =============================================================================
def test_a_mixed_page_renders_one_item_and_refuses_the_other():
    payload = make_pdf(width=400, height=300)
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=410.0, y=100.0, sha=sha, text="OFFPAGE", mark="OFF1"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={}, annotations=rows,
    )
    response = strip(repo, payload).to_response()
    assert response["counts"]["occurrences"] == 2
    assert response["counts"]["rendered"] == 1
    assert response["counts"]["refused"] == 1
    assert response["counts"]["rendered_and_verified"] == 1
    assert response["counts"]["refused_by_code"] == {
        "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE": 1,
    }
    rendered = next(i for i in response["items"] if i["status"] == STATUS_RENDERED)
    refused = next(i for i in response["items"] if i["status"] == STATUS_REFUSED)
    assert rendered["render"] is not None
    assert refused["render"] is None and refused["crop"] is None
    assert refused["refusal"]["code"] == "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE"
    # A refused crop is never presented as a verified render.
    assert response["counts"]["rendered_and_verified"] == 1


def test_a_conflicting_occurrence_sha_refuses_only_that_item():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=150.0, y=150.0, sha="f" * 64, text="BAD", mark="BAD1"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={}, annotations=rows,
    )
    response = strip(repo, payload).to_response()
    assert response["counts"]["rendered"] == 1
    assert response["counts"]["refused"] == 1
    refused = next(i for i in response["items"] if i["status"] == STATUS_REFUSED)
    assert refused["association"]["state"] == ASSOCIATION_CONFLICTING
    assert refused["refusal"]["code"] == "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH"
    assert refused["render"] is None


def test_a_per_item_render_failure_does_not_fail_the_whole_strip(monkeypatch):
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=150.0, y=150.0, sha=sha, text="FAIL", mark="FAIL1"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={}, annotations=rows,
    )
    original = strip_module._render_region

    def selective(context, region, path):
        # The item at x=150 has x1 = 290/400 = 0.725; fail only that one.
        if region[2] > 0.6:
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_RENDER_FAILED", "synthetic render failure"
            )
        return original(context, region, path)

    monkeypatch.setattr(strip_module, "_render_region", selective)
    response = strip(repo, payload).to_response()
    assert response["counts"]["rendered"] == 1
    assert response["counts"]["refused"] == 1
    refused = next(i for i in response["items"] if i["status"] == STATUS_REFUSED)
    assert refused["refusal"]["code"] == "EVIDENCE_VIEWER_RENDER_FAILED"
    assert refused["render"] is None


def test_an_overview_render_failure_is_stated_without_hiding_the_items(monkeypatch):
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET],
        captures={}, annotations=[annotation_row(sha=sha)],
    )
    original = strip_module._render_region

    def overview_only(context, region, path):
        if tuple(region) == (0.0, 0.0, 1.0, 1.0):
            raise EvidenceViewerRefused(
                "EVIDENCE_VIEWER_RENDER_FAILED", "synthetic overview failure"
            )
        return original(context, region, path)

    monkeypatch.setattr(strip_module, "_render_region", overview_only)
    response = strip(repo, payload).to_response()
    assert response["overview"]["rendered"] is False
    assert response["overview"]["refusal"]["code"] == "EVIDENCE_VIEWER_RENDER_FAILED"
    assert response["counts"]["rendered"] == 1


# =============================================================================
# Lineage and project refusals
# =============================================================================
def test_an_ambiguous_lineage_is_refused():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row()],
        drawings=[drawing_row(drawing_id="DWG-A"), drawing_row(drawing_id="DWG-B")],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload, drawing_id="DWG-A")
    assert refused.value.code == "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS"


def test_an_unselected_drawing_is_refused():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row()],
        drawings=[drawing_row(drawing_id="DWG-A"),
                  drawing_row(drawing_id="DWG-B")],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
        selected={DOCUMENT: "DWG-A"},
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload, drawing_id="DWG-B")
    assert refused.value.code == "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED"


def test_a_document_of_another_project_is_refused():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row(project_id="OTHER")],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload)
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_MISMATCH"


def test_a_drawing_of_another_project_is_not_found():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row()],
        drawings=[drawing_row(drawing_id="DWG-OTHER")],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload, drawing_id=DRAWING)
    assert refused.value.code == "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND"


def test_a_storage_path_outside_the_owner_project_prefix_is_refused():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row(storage_path="other-owner/P/source.pdf")],
        drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    read = bytes_reader(payload)
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip_with_reader(repo, read)
    assert refused.value.code == "EVIDENCE_VIEWER_DOCUMENT_MISMATCH"
    assert read.calls == []


# =============================================================================
# Source failure / resource behaviour
# =============================================================================
def test_a_missing_source_object_is_a_source_unavailable_refusal():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row()], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )

    def missing(path):
        raise FileNotFoundError("no such object")

    with pytest.raises(EvidenceViewerRefused) as refused:
        strip_with_reader(repo, missing)
    assert refused.value.code == "EVIDENCE_VIEWER_SOURCE_UNAVAILABLE"


def test_downloaded_bytes_that_do_not_match_the_document_are_refused():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip_with_reader(repo, bytes_reader(payload + b"tampered"))
    assert refused.value.code == "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH"


def test_the_source_is_read_once_and_one_temporary_file_is_created_and_removed():
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=150.0, y=150.0, sha=sha, text="B2", mark="B2"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=rows,
    )
    read = bytes_reader(payload)
    created = []
    real_mkstemp = tempfile.mkstemp

    def tracked(*args, **kwargs):
        fd, path = real_mkstemp(*args, **kwargs)
        created.append(path)
        return fd, path

    original = strip_module.tempfile.mkstemp
    strip_module.tempfile.mkstemp = tracked
    try:
        strip_with_reader(repo, read)
    finally:
        strip_module.tempfile.mkstemp = original
    assert read.calls == ["owner-1/P/source.pdf"]
    # pdf2image may create its own renderer temp files; only the strip's one counts.
    strip_files = [path for path in created
                   if Path(path).name.startswith("steelspec-strip-")]
    assert len(strip_files) == 1
    assert not Path(strip_files[0]).exists()


def test_too_many_occurrences_is_a_named_strip_limit_not_a_partial_silent_strip(monkeypatch):
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=150.0, y=150.0, sha=sha, text="B2", mark="B2"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=rows,
    )
    monkeypatch.setattr(strip_module, "MAX_STRIP_ITEMS", 1)
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload)
    assert refused.value.code == "EVIDENCE_VIEWER_STRIP_LIMIT"


def test_the_item_image_budget_refuses_later_items_without_rendering_them(monkeypatch):
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    rows = [
        annotation_row(x=50.0, y=100.0, sha=sha),
        annotation_row(x=150.0, y=150.0, sha=sha, text="B2", mark="B2"),
    ]
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=rows,
    )
    monkeypatch.setattr(strip_module, "MAX_STRIP_RENDERED_BYTES", 1)
    response = strip(repo, payload).to_response()
    assert response["counts"]["rendered"] == 1
    assert response["counts"]["refused"] == 1
    refused = next(i for i in response["items"] if i["status"] == STATUS_REFUSED)
    assert refused["refusal"]["code"] == "EVIDENCE_VIEWER_RENDER_TOO_LARGE"
    assert refused["render"] is None


def test_an_oversized_margin_is_refused():
    payload = make_pdf()
    repo = FakeRepository(
        documents=[document_row()], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={}, annotations=[],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        resolve_evidence_strip(
            "P", owner_id=OWNER, drawing_id=DRAWING, page_number=1,
            margin_pt=10_000, repository=repo, capture_reader=capture_module,
            annotation_reader=annotation_module,
            source_reader=bytes_reader(payload),
        )
    assert refused.value.code == "EVIDENCE_VIEWER_INPUT_REFUSED"


# =============================================================================
# Rotation and page facts
# =============================================================================
def test_a_right_angle_rotation_is_rendered_and_the_axes_swap_is_stated():
    payload = make_pdf(rotation=90)
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={},
        annotations=[annotation_row(sha=sha)],
    )
    response = strip(repo, payload).to_response()
    assert response["page"]["rotation"] == 90
    item = response["items"][0]
    assert item["crop"]["page_rotation"] == 90
    assert item["crop"]["display_axes_swapped"] is True
    assert item["crop"]["width_px"] == item["crop"]["planned_width_px"]
    assert response["overview"]["crop"]["display_axes_swapped"] is True


def test_a_non_right_angle_rotation_is_refused():
    payload = make_pdf(rotation=45)
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={},
        annotations=[annotation_row(sha=sha)],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload)
    assert refused.value.code == "EVIDENCE_VIEWER_PAGE_ROTATED_UNSUPPORTED"


def test_a_non_zero_media_box_origin_is_refused():
    payload = make_pdf(mediabox=[10, 20, 410, 320])
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={},
        annotations=[annotation_row(sha=sha)],
    )
    with pytest.raises(EvidenceViewerRefused) as refused:
        strip(repo, payload)
    assert refused.value.code == "EVIDENCE_VIEWER_COORDINATE_FRAME_UNSUPPORTED"


# =============================================================================
# Lightweight lineage — no full inventory
# =============================================================================
def test_the_strip_does_not_build_the_full_source_inventory(monkeypatch):
    payload = make_pdf()
    sha = hashlib.sha256(payload).hexdigest()
    repo = FakeRepository(
        documents=[document_row(sha=sha)], drawings=[drawing_row()],
        drawing_sets=[DRAWING_SET], captures={},
        annotations=[annotation_row(sha=sha)],
    )

    def explode(*args, **kwargs):
        raise AssertionError("the strip must not build the full source inventory")

    monkeypatch.setattr(viewer_module, "build_source_inventory", explode)
    response = strip(repo, payload).to_response()
    assert response["counts"]["rendered"] == 1


# =============================================================================
# The route boundary
# =============================================================================
def _route_client(monkeypatch, *, view=None):
    import app.main as main

    monkeypatch.setattr(main, "_authorized_project", lambda project_id, reviewer: {
        "id": project_id, "user_id": reviewer.user_id,
    })
    if view is not None:
        monkeypatch.setattr(main, "resolve_evidence_strip", lambda *a, **k: view)
    client = TestClient(main.app)
    main.app.dependency_overrides[main.require_reviewer] = lambda: SimpleNamespace(user_id="u-1")
    return client, main


class _EmptyStrip:
    def to_response(self):
        return {
            "schema": "steelspec-evidence-strip-1",
            "items": [], "overview": {"rendered": True},
            "counts": {},
            "engineering_approval": False, "fabrication_ready": False,
        }


VALID = "?drawing_id=DWG-1&page_number=1"


def test_the_strip_route_requires_authentication():
    import app.main as main

    main.app.dependency_overrides.clear()
    response = TestClient(main.app).get(
        "/production/review/P/source-inventory/evidence/strip" + VALID
    )
    assert response.status_code == 401


def test_the_strip_route_refuses_unknown_duplicate_and_missing_fields(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyStrip())
    try:
        unknown = client.get(
            "/production/review/P/source-inventory/evidence/strip" + VALID
            + "&document_id=DOC"
        )
        duplicate = client.get(
            "/production/review/P/source-inventory/evidence/strip"
            "?drawing_id=A&drawing_id=B&page_number=1"
        )
        missing = client.get(
            "/production/review/P/source-inventory/evidence/strip?drawing_id=DWG-1"
        )
    finally:
        main.app.dependency_overrides.clear()
    assert unknown.status_code == 422
    assert duplicate.status_code == 422
    assert missing.status_code == 422


def test_the_strip_route_returns_the_strip(monkeypatch):
    client, main = _route_client(monkeypatch, view=_EmptyStrip())
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/strip" + VALID
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["engineering_approval"] is False


def test_the_strip_route_maps_named_refusals(monkeypatch):
    client, main = _route_client(monkeypatch)

    def refuse(*args, **kwargs):
        raise EvidenceViewerRefused(
            "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS", "ambiguous lineage"
        )

    monkeypatch.setattr(main, "resolve_evidence_strip", refuse)
    try:
        response = client.get(
            "/production/review/P/source-inventory/evidence/strip" + VALID
        )
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == \
        "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS"


# =============================================================================
# Purity
# =============================================================================
def test_the_strip_module_creates_no_extracted_value_or_engineering_decision():
    source = (REPO / "app/production_review/evidence_strip.py").read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    for forbidden in ("anthropic", "openai", "supabase", "cadquery", "tesseract"):
        assert not [name for name in imported if forbidden in name]
    for write in ("insert_", "upsert", "delete(", "upload_page_image", "storage.from_"):
        assert write not in source, write
    # No value extraction vocabulary in the module's own code path.
    for forbidden in ("extract_value", "interpret_", "infer_", "confidence_score"):
        assert forbidden not in source, forbidden
