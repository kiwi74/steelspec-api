"""The LOCAL DEMO app, driven offline end to end from a real capture fixture.

WHAT THIS PROVES
================
`app.local_demo.app` — the laptop-only upload-to-drawing page — walks a real extraction through
to a downloaded drawing PDF, calling the SAME production functions the service calls:

    upload (validated) -> capture fixture (a genuine Selby page-8 extraction)
        -> PURELY OFFLINE local catalogue + generate_geometry + generate_fabrication_drawing_pdf
        -> a member drawing PDF, downloadable

The vision call is DOUBLED (a fixture stands in for the model) so the test is offline and
deterministic; every OTHER step — upload validation, the local catalogue, geometry, the drawing
generator, and the HTTP surface — is the real code.

WHAT IT DOES NOT CLAIM: the demo app is not the product dashboard, and the drawing it makes is a
member shop drawing, not an approved fabrication drawing. The `310UB40` carrier identity stays
OPEN here: the demo must refuse to draw it, and a test asserts that refusal.
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import re
import tempfile
from pathlib import Path

import pytest

# The demo computes its working root from the environment AT IMPORT, and its imports read Supabase
# env at import; set both BEFORE importing the app so nothing touches the real working directory.
os.environ.setdefault("SUPABASE_URL", "https://local-demo-test.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-test-signature",
)
os.environ["STEELSPEC_DEMO_DIR"] = tempfile.mkdtemp(prefix="steelspec-demo-test-")

from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.ai_analysis.pdf_vision_analyzer import PageExtraction  # noqa: E402
from app.local_demo import api as demo_api  # noqa: E402
from app.local_demo import app as demo  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "data" / "selby_square_pages_6_10_extractions.json"
PAGE_NUMBER = 8
#: The page-1 capture carries the PL028 plate (250X12FL, 155 mm) — the source-aware plate test.
PLATE_FIXTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"
PLATE_PAGE_NUMBER = 1
PDF_BYTES = b"%PDF-1.4\n% local demo test file\n%%EOF\n"


def _fixture_page(number: int = PAGE_NUMBER) -> dict:
    source = PLATE_FIXTURE if number == PLATE_PAGE_NUMBER else FIXTURE
    return next(p for p in json.loads(source.read_text()) if p["page_number"] == number)


def _as_extraction(page: dict) -> PageExtraction:
    return PageExtraction(
        page_number=page["page_number"], drawing_number=page["drawing_number"],
        drawing_title=page["drawing_title"], revision=page["revision"],
        raw_members=page["raw_members"], raw_connections=page["raw_connections"],
        parse_failed=page["parse_failed"])


@pytest.fixture(autouse=True)
def _doubled_analyzer(monkeypatch):
    """The REAL path, with only the vision model doubled — by the page-8 capture fixture."""
    page = _fixture_page()

    def fake_analyze(filepath, user_id, project_id, drawing_id, max_pages, *,
                     first_page=1, store_page_image=True):
        return [_as_extraction(page)]

    monkeypatch.setattr(demo.pdf_vision_analyzer, "analyze_pdf_pages", fake_analyze)
    return fake_analyze


def _client() -> TestClient:
    return TestClient(demo.app)


def _analyse(client, **overrides):
    data = {"project_name": "Selby Square", "drawing_ref": "C1136", "max_pages": "1"}
    data.update(overrides.pop("data", {}))
    files = overrides.pop("files", {"file": ("drawing.pdf", PDF_BYTES, "application/pdf")})
    return client.post("/analyse", data=data, files=files)


def _run_id(response) -> str:
    return re.search(r"run <code>([0-9a-f]{16})</code>", response.text).group(1)


# ======================================================================================
# 1. The happy path: upload -> results -> generate -> download.
# ======================================================================================
class TestTheHappyPath:
    def test_home_shows_the_upload_form(self):
        response = _client().get("/")
        assert response.status_code == 200
        assert 'action=/analyse' in response.text

    def test_upload_produces_results_from_the_capture(self):
        response = _analyse(_client())
        assert response.status_code == 200
        assert "Page 8" in response.text
        assert "PL008" in response.text and "180x20FL" in response.text

    def test_an_exact_identity_member_is_offered_for_drawing(self):
        response = _analyse(_client())
        # PL008 (180x20FL) is an EXACT catalogue identity with a length -> offered.
        assert response.text.count("Generate drawing") >= 1
        assert "PL008" in response.text

    def test_generate_then_download_a_real_pdf(self):
        client = _client()
        run_id = _run_id(_analyse(client))
        drawn = client.post("/draw", data={"run_id": run_id, "member_mark": "PL008"})
        assert drawn.status_code == 200 and "/download/" in drawn.text
        link = re.search(r"/download/[0-9a-f]{16}/[A-Za-z0-9._-]+", drawn.text).group(0)
        download = client.get(link)
        assert download.status_code == 200
        assert download.headers["content-type"] == "application/pdf"
        assert download.content[:4] == b"%PDF"
        text = " ".join((PdfReader(io.BytesIO(download.content)).pages[0]
                         .extract_text() or "").split())
        for expected in ("PL008", "180X20FL", "340 mm"):
            assert expected in text, expected


# ======================================================================================
# 2. The refusals — the demo never guesses.
# ======================================================================================
class TestTheRefusals:
    def test_a_non_pdf_upload_is_refused(self):
        response = _analyse(_client(), files={"file": ("notes.txt", b"hello", "text/plain")})
        assert "not a PDF" in response.text

    def test_an_empty_upload_is_refused(self):
        response = _analyse(_client(), files={"file": ("drawing.pdf", b"", "application/pdf")})
        assert "empty" in response.text

    def test_the_open_carrier_identity_is_never_drawn(self):
        client = _client()
        run_id = _run_id(_analyse(client))
        response = client.post("/draw", data={"run_id": run_id, "member_mark": "008"})
        assert "OPEN catalogue identity" in response.text

    def test_an_unknown_run_id_is_refused(self):
        response = _client().post("/draw", data={"run_id": "deadbeefdeadbeef",
                                                "member_mark": "PL008"})
        assert "unknown run" in response.text.lower()

    def test_a_download_path_outside_the_run_is_refused(self):
        client = _client()
        run_id = _run_id(_analyse(client))
        response = client.get(f"/download/{run_id}/..%2F..%2Fetc%2Fpasswd")
        # A traversal is never served: either the router rejects it outright, or the app's own
        # guard refuses it. Either way it is not a file.
        assert not (response.status_code == 200 and response.content[:4] == b"%PDF")
        assert (response.status_code == 404
                or "No such file" in response.text or "Bad file name" in response.text)


# ======================================================================================
# 3. Nothing is written into the repository.
# ======================================================================================
class TestTheWorkingDirectoryIsOutsideTheRepo:
    def test_run_files_land_outside_the_repository(self):
        client = _client()
        response = _analyse(client)
        run_id = _run_id(response)
        client.post("/draw", data={"run_id": run_id, "member_mark": "PL008"})
        run_dir = Path(os.environ["STEELSPEC_DEMO_DIR"]) / run_id
        assert run_dir.is_dir()
        assert REPO.resolve() not in run_dir.resolve().parents
        assert {"source.pdf", "capture.json", "PL008-member.pdf"} <= {
            p.name for p in run_dir.iterdir()}


# ======================================================================================
# 4. The plate is source-aware: PL028 is drawn as an INCOMPLETE plate detail, not a plain box.
# ======================================================================================
class TestThePlateDetailIsSourceAware:
    def test_pl028_is_drawn_as_an_incomplete_plate_detail(self, monkeypatch):
        """The plate's own 250 x 155 x 12 outline IS drawn; its two O18 holes are NOT — the
        source does not locate them without a guess, and the sheet says exactly why."""
        plate_page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(plate_page)])
        client = _client()
        run_id = _run_id(_analyse(client))

        drawn = client.post("/draw", data={"run_id": run_id, "member_mark": "PL028"})
        assert drawn.status_code == 200
        assert "INCOMPLETE" in drawn.text
        link = re.search(r"/download/[0-9a-f]{16}/[A-Za-z0-9._-]+", drawn.text).group(0)
        assert link.endswith("/PL028-plate.pdf")           # a plate detail, not a member drawing
        pdf = client.get(link)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        text = " ".join((PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text() or "").split())
        assert "PLATE: 250 × 155 × 12 mm" in text          # the supported outline is drawn
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "which end" in text and "30 mm and 35 mm" in text
        assert "HOLES:" not in text and "PATTERN:" not in text   # no hole is drawn or claimed


# ======================================================================================
# 4b. The plate path draws the holes when — and ONLY when — a decision resolves them.
#
# The demo consumed no hole centres it did not resolve: a PLATE with no recorded decision renders
# INCOMPLETE (as PL028 does today), and a decision that resolves the centres is DRAWN. Nothing
# here invents a coordinate; the centres are the resolver's own output.
# ======================================================================================
def _resolved_pl028_detail(**overrides):
    detail = demo.PlateHoleDetail(
        quantity=2, diameter_mm=18.0, chain_along_length_mm=(30.0, 125.0),
        chain_along_width_mm=(55.0, 140.0, 55.0), source_drawing="Selby Square C1136",
        source_page=1, source_note="Selby Square C1136 sheet 001, PL028 plate detail",
        datum_origin="START", competing_dimensions_mm=())
    return dataclasses.replace(detail, **overrides) if overrides else detail


class TestAnAuthorisedDecisionIsDrawn:
    def _draw_pl028(self, monkeypatch, detail, tmp_name):
        """Drive the real flow — analyse page 1, then draw PL028 — with the given decision."""
        page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(page)])
        monkeypatch.setitem(demo._PLATE_HOLE_EVIDENCE, "PL028", detail)
        client = _client()
        run_id = _run_id(_analyse(client))
        drawn = client.post("/draw", data={"run_id": run_id, "member_mark": "PL028"})
        name = re.search(r"/download/[0-9a-f]{16}/([A-Za-z0-9._-]+)", drawn.text).group(1)
        pdf = client.get(f"/download/{run_id}/{name}")
        text = " ".join((PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text() or "").split())
        return text, drawn.text

    def test_a_resolved_decision_places_the_holes_on_the_sheet(self, monkeypatch):
        text, _page = self._draw_pl028(monkeypatch, _resolved_pl028_detail(), "resolved")
        assert "HOLES: 2 × Ø18" in text
        assert "PATTERN: 140 H" in text                 # measured from the drawn solid
        assert "55 140 55" in text and "30" in text
        assert "INCOMPLETE" not in text
        assert "PLACED FROM THE RECORDED DECISION" in text      # the provenance IS stated
        assert "NOT AN APPROVED FABRICATION DRAWING" in text    # ...and it is still a demonstrator

    def test_the_decision_is_still_what_places_them(self, monkeypatch):
        """Flipping the authorised datum moves the row's offset while the symmetric spacing stays
        put: the sheet follows the DECISION, not a fixed layout."""
        flipped = dataclasses.replace(_resolved_pl028_detail(), datum_origin="END")
        text, _ = self._draw_pl028(monkeypatch, flipped, "flipped")
        assert "PATTERN: 140 H" in text                 # the symmetric width chain is unchanged
        assert "125 55 140 55" in text                  # ...and the offset along the length mirrors

    def test_an_unresolved_decision_still_draws_no_holes(self, monkeypatch):
        unresolved = _resolved_pl028_detail(datum_origin=None, competing_dimensions_mm=(30.0, 35.0))
        text, page = self._draw_pl028(monkeypatch, unresolved, "unresolved")
        assert "INCOMPLETE" in text and "HOLES:" not in text and "PATTERN" not in text
        assert "INCOMPLETE" in page                     # and the page says so

    def test_a_competing_dimension_alone_still_blocks(self, monkeypatch):
        competing = _resolved_pl028_detail(competing_dimensions_mm=(30.0, 35.0))
        text, _ = self._draw_pl028(monkeypatch, competing, "competing")
        assert "HOLES:" not in text and "INCOMPLETE" in text

    def test_the_shipped_pl028_decision_is_still_incomplete(self):
        """The record actually in the tree carries no datum — so its output is unchanged."""
        detail = demo._PLATE_HOLE_EVIDENCE["PL028"]
        assert detail.datum_origin is None and detail.competing_dimensions_mm == (30.0, 35.0)


# ======================================================================================
# 5. Preview and download are SEPARATE actions with SEPARATE response modes.
# ======================================================================================
class TestPreviewAndDownloadAreSeparate:
    def _drawn(self, client):
        run_id = _run_id(_analyse(client))
        drawn = client.post("/draw", data={"run_id": run_id, "member_mark": "PL008"})
        name = re.search(r"/download/[0-9a-f]{16}/([A-Za-z0-9._-]+)", drawn.text).group(1)
        return run_id, name, drawn

    def test_the_result_page_offers_view_in_a_new_tab_and_download(self):
        run_id, name, drawn = self._drawn(_client())
        assert f"href='/preview/{run_id}/{name}' target='_blank'" in drawn.text   # opens a new tab
        assert f"href='/download/{run_id}/{name}'" in drawn.text                   # a separate action
        assert "View PDF" in drawn.text and "Download PDF" in drawn.text

    def test_preview_is_served_inline(self):
        client = _client()
        run_id, name, _ = self._drawn(client)
        response = client.get(f"/preview/{run_id}/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].startswith("inline")
        assert response.content[:4] == b"%PDF"

    def test_download_is_served_as_an_attachment(self):
        client = _client()
        run_id, name, _ = self._drawn(client)
        response = client.get(f"/download/{run_id}/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].startswith("attachment")
        assert response.content[:4] == b"%PDF"

    def test_both_endpoints_enforce_the_same_path_validation(self):
        client = _client()
        run_id, name, _ = self._drawn(client)
        for route in ("preview", "download"):
            assert "unknown run" in client.get(f"/{route}/deadbeefdeadbeef/{name}").text.lower()
            traversal = client.get(f"/{route}/{run_id}/..%2F..%2Fx")
            assert (traversal.status_code == 404
                    or "Bad file name" in traversal.text or "No such file" in traversal.text)

    def test_the_incomplete_pl028_sheet_is_still_labelled_incomplete_when_previewed(self,
                                                                                   monkeypatch):
        plate_page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(plate_page)])
        client = _client()
        run_id = _run_id(_analyse(client))
        drawn = client.post("/draw", data={"run_id": run_id, "member_mark": "PL028"})
        name = re.search(r"/download/[0-9a-f]{16}/([A-Za-z0-9._-]+)", drawn.text).group(1)
        response = client.get(f"/preview/{run_id}/{name}")
        assert response.headers["content-disposition"].startswith("inline")
        text = " ".join((PdfReader(io.BytesIO(response.content)).pages[0].extract_text() or "").split())
        assert "PLATE — HOLES NOT DRAWN" in text and "INCOMPLETE" in text
        assert "HOLES:" not in text


# ======================================================================================
# 6. The JSON API (the surface a dashboard calls) separates preview from download too.
# ======================================================================================
class TestTheJsonApiSeparatesPreviewFromDownload:
    def _api(self):
        return TestClient(demo_api.app)

    def _drawn(self, client, member):
        run_id = _analyse(client).json()["run_id"]
        return run_id, client.post("/draw", json={"run_id": run_id, "member_mark": member}).json()

    def test_the_draw_payload_offers_a_preview_url_beside_the_download_url(self):
        run_id, body = self._drawn(self._api(), "PL008")
        assert body["preview_url"] == f"/preview/{run_id}/PL008-member.pdf"
        assert body["download_url"] == f"/download/{run_id}/PL008-member.pdf"

    def test_the_preview_url_is_served_inline(self):
        client = self._api()
        _run_id_, body = self._drawn(client, "PL008")
        response = client.get(body["preview_url"])
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].startswith("inline")
        assert response.content[:4] == b"%PDF"

    def test_the_download_url_is_still_an_attachment(self):
        client = self._api()
        _run_id_, body = self._drawn(client, "PL008")
        response = client.get(body["download_url"])
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].startswith("attachment")
        assert response.content[:4] == b"%PDF"

    def test_the_incomplete_pl028_plate_is_incomplete_when_previewed(self, monkeypatch):
        plate_page = _fixture_page(PLATE_PAGE_NUMBER)
        monkeypatch.setattr(demo.pdf_vision_analyzer, "analyze_pdf_pages",
                            lambda *a, **k: [_as_extraction(plate_page)])
        client = self._api()
        _run_id_, body = self._drawn(client, "PL028")
        assert body["kind"] == "plate_detail" and body["complete"] is False
        assert body["status_label"] == "incomplete"
        response = client.get(body["preview_url"])
        assert response.headers["content-disposition"].startswith("inline")
        text = " ".join((PdfReader(io.BytesIO(response.content)).pages[0].extract_text() or "").split())
        assert "PLATE — HOLES NOT DRAWN" in text and "INCOMPLETE" in text
        assert "HOLES:" not in text

    def test_both_api_endpoints_share_the_same_path_validation(self):
        client = self._api()
        for route in ("preview", "download"):
            assert client.get(f"/{route}/deadbeefdeadbeef/nope.pdf").status_code == 404
