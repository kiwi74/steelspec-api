"""SARSFIELD SOURCE INTEGRATION — the capture fixtures against the REAL source PDFs.

WHAT THIS ADDS
==============
The per-page captures in `tests/data/sarsfield_*_page_extractions.json` are real vision
readings, but a capture carries NO source file name, hash or page count. This file pins
which PDF each capture belongs to (`app.accuracy.sarsfield_set.SOURCE_DOCUMENTS`) and, when
the local source directory is available, re-proves that binding against the actual bytes:

    capture page count   == the PDF's own page count
    capture drawing/page == the page the PDF text layer prints
    the A006 values       == what the PDF text layer prints

THREE EVIDENCE CATEGORIES — NEVER CONFLATED
===========================================
  * REAL SOURCE        the PDF bytes under `STEELSPEC_SARFIELD_SOURCE`
                       (default `/Users/chad/sarsfield-source`). Read only; hashed.
  * CAPTURED EVIDENCE  the committed `sarsfield_*_page_extractions.json` reading. It is
                       what the vision model recorded, not a re-derivation.
  * PINNED EXPECTATION `app.accuracy.sarsfield_set` — a human-read value, cited to a page.
                       It is compared against the capture by the scorecard; it is never
                       written into the capture.

The text-layer checks below are an INDEPENDENT extraction of the same pages (pypdf, no
model, no network). They are used to show where the capture AGREES and where it DISAGREES
— in particular PL032, whose capture is wrong on the ASSY sheet and on drawing 046.

WHEN THE LOCAL PDFS ARE ABSENT
==============================
The real-source class SKIPS with a reason. It never passes on the capture alone: a skip
means "the bytes were not available to check", which is a different fact from "checked".

NO NETWORK, NO DATABASE, NO WRITES.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://sarsfield-source-integration.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sarsfield-source-integration-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import (  # noqa: E402
    CAPTURE_FILES,
    SOURCE_DOCUMENTS,
)
from tests.source_paths import sarsfield_candidates, sarsfield_source_dir

pypdf = pytest.importorskip("pypdf", reason="pypdf is required to read the source PDFs")

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"
DEFAULT_SOURCE_DIR = sarsfield_source_dir() or sarsfield_candidates()[0]
SOURCE_DIR = Path(os.environ.get("STEELSPEC_SARFIELD_SOURCE", str(DEFAULT_SOURCE_DIR)))
HAVE_SOURCE_DIR = SOURCE_DIR.is_dir()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _capture(kind: str) -> list[dict]:
    return json.loads((DATA / CAPTURE_FILES[kind]).read_text())


def _page(kind: str, number: int) -> dict:
    return next(page for page in _capture(kind) if page.get("page_number") == number)


def _text(pdf: Path, page_number: int) -> str:
    """The INDEPENDENT text-layer extraction of one page, whitespace-normalised."""
    reader = pypdf.PdfReader(str(pdf))
    raw = reader.pages[page_number - 1].extract_text() or ""
    return re.sub(r"\s+", " ", raw)


def _marks(page: dict) -> dict[str, dict]:
    return {row.get("mark"): row for row in page.get("raw_members") or []}


# ======================================================================================
# 1. THE INVENTORY AND THE CAPTURE SHAPE — always checked.
# ======================================================================================
class TestTheSourceInventory:
    def test_every_capture_has_a_declared_source_document(self):
        assert set(SOURCE_DOCUMENTS) == set(CAPTURE_FILES)
        for kind, declared in SOURCE_DOCUMENTS.items():
            assert declared["file_name"].lower().endswith(".pdf")
            assert re.fullmatch(r"[0-9a-f]{64}", declared["sha256"])
            assert isinstance(declared["page_count"], int) and declared["page_count"] >= 1

    def test_each_capture_is_a_contiguous_page_sequence(self):
        for kind in CAPTURE_FILES:
            pages = _capture(kind)
            numbers = [page.get("page_number") for page in pages]
            assert numbers == list(range(1, len(pages) + 1)), kind

    def test_each_capture_covers_the_documents_declared_page_count(self):
        """The capture is a full reading, not a slice: its page count IS the PDF's count.

        A capture that covers fewer pages would still be usable, but the difference must be
        stated rather than inferred — so this test fails if the two ever drift.
        """
        for kind, declared in SOURCE_DOCUMENTS.items():
            assert len(_capture(kind)) == declared["page_count"], kind


# ======================================================================================
# 2. THE A006 EVIDENCE IN THE CAPTURE — captured evidence, never a re-extraction.
# ======================================================================================
class TestTheA006Capture:
    def test_assy_page_6_is_a006_revision_2(self):
        page = _page("assy", 6)
        assert page["drawing_number"] == "A006"
        assert page["revision"] == "2"
        assert page["parse_failed"] is False

    def test_assy_page_6_states_the_five_marks(self):
        rows = _marks(_page("assy", 6))
        assert set(rows) == {"054X", "055X", "CL006", "PL032", "PL052"}
        assert (rows["054X"]["section"], rows["054X"]["length_mm"],
                rows["054X"]["quantity"]) == ("250x90PFC", 8178, 1)
        assert (rows["055X"]["section"], rows["055X"]["length_mm"],
                rows["055X"]["quantity"]) == ("230x75PFC", 8314, 1)
        assert (rows["CL006"]["section"], rows["CL006"]["length_mm"],
                rows["CL006"]["quantity"]) == ("75x5.0SHS", 150, 2)
        assert (rows["PL032"]["length_mm"], rows["PL032"]["quantity"]) == (218, 2)
        assert (rows["PL052"]["section"], rows["PL052"]["length_mm"],
                rows["PL052"]["quantity"]) == ("180x10FL", 180, 1)

    def test_the_allocation_pages_place_054x_pl032_and_055x_cl006_pl052_in_a006(self):
        p44 = _marks(_page("fabs", 44))
        assert set(p44) == {"054x", "PL032"}
        assert p44["054x"]["assembly_reference"] == "A006"
        assert p44["PL032"]["assembly_reference"] == "A006"

        p45 = _marks(_page("fabs", 45))
        assert set(p45) == {"055X", "CL006", "PL052"}
        assert {row["assembly_reference"] for row in p45.values()} == {"A006"}

    def test_page_38s_pl032_row_belongs_to_046_not_a006(self):
        p38 = _page("fabs", 38)
        row = _marks(p38)["PL032"]
        assert row["assembly_reference"] == "1"
        assert p38["drawing_number"] == "046"

    def test_the_capture_records_the_known_pl032_disagreement(self):
        """The capture is evidence, not truth: ASSY page 6 recorded `82x10FL` while FABS
        page 44 recorded `82x10PL`. The tests below compare both to the text layer; neither
        value is rewritten here."""
        assert _marks(_page("assy", 6))["PL032"]["section"] == "82x10FL"
        assert _marks(_page("fabs", 44))["PL032"]["section"] == "82x10PL"


# ======================================================================================
# 3. THE REAL SOURCE BYTES — skipped, never passed, when the directory is absent.
# ======================================================================================
@pytest.mark.skipif(
    not HAVE_SOURCE_DIR,
    reason=(f"the local Sarsfield source directory is not present at {SOURCE_DIR}; "
            "the source bytes cannot be checked (this is a skip, not a pass)"),
)
class TestTheRealSourceBytes:
    def _pdf(self, kind: str) -> Path:
        return SOURCE_DIR / SOURCE_DOCUMENTS[kind]["file_name"]

    def test_every_declared_pdf_exists_and_matches_its_hash_and_page_count(self):
        for kind, declared in SOURCE_DOCUMENTS.items():
            pdf = self._pdf(kind)
            assert pdf.is_file(), pdf
            assert _sha256(pdf) == declared["sha256"], (kind, pdf)
            assert len(pypdf.PdfReader(str(pdf)).pages) == declared["page_count"], kind

    def test_each_capture_page_count_equals_the_real_pdfs_page_count(self):
        for kind, declared in SOURCE_DOCUMENTS.items():
            assert len(_capture(kind)) == declared["page_count"], kind

    def test_assy_page_6_text_layer_independently_states_the_five_marks(self):
        text = _text(self._pdf("assy"), 6).upper()
        assert "MARKED A006" in text
        for token in (
            "054X 250X90PFC 300+ 8178 1", "055X 230X75PFC 300+ 8314 1",
            "CL006 75X5.0SHS 300+ 150 2", "PL032 82X10PL 300+ 218 2",
            "PL052 180X10FL 300+ 180 1",
        ):
            assert token in text, token

    def test_the_text_layer_shows_the_capture_misread_pl032_on_assy_page_6(self):
        """INDEPENDENT extraction says 82X10PL; the capture says 82x10FL. The capture is
        kept as recorded, and the pinned expectation follows the drawing, not the capture."""
        text = _text(self._pdf("assy"), 6).upper()
        assert "PL032 82X10PL 300+ 218 2" in text
        assert _marks(_page("assy", 6))["PL032"]["section"] == "82x10FL"
        assert "82X10FL" not in text

    def test_fabs_page_44_text_layer_places_054x_and_pl032_in_a006(self):
        text = _text(self._pdf("fabs"), 44).upper()
        assert "054X 250X90PFC 300+ 8178 1" in text
        assert "PL032 82X10PL 300+ 218 2" in text
        assert "A006 1 1 1" in text

    def test_fabs_page_45_text_layer_places_055x_cl006_and_pl052_in_a006(self):
        text = _text(self._pdf("fabs"), 45).upper()
        assert "055X 230X75PFC 300+ 8314 1" in text
        assert "CL006 75X5.0SHS 300+ 150 2" in text
        assert "PL052 180X10FL 300+ 180 1" in text
        assert "A006 1 1 1" in text

    def test_fabs_page_38_text_layer_is_drawing_046_and_does_not_name_a006(self):
        text = _text(self._pdf("fabs"), 38).upper()
        assert "046 250X90PFC 300+ 6334 1" in text
        assert "PL032 82X10PL 300+ 218 3" in text
        assert "A006" not in text

    def test_the_text_layer_shows_the_capture_misread_pl032_on_drawing_046(self):
        """The capture recorded `81x10PL` qty 1; the drawing prints `82X10PL` qty 3."""
        text = _text(self._pdf("fabs"), 38).upper()
        row = _marks(_page("fabs", 38))["PL032"]
        assert (row["section"], row["quantity"]) == ("81x10PL", 1)
        assert "82X10PL" in text and "218 3" in text
