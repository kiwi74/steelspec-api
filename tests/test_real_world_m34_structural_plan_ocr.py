"""M34 — structural plan OCR and leader/witness engine tests.

Synthetic tests exercise the TSV parser, OCR classification, geometry extraction and
association logic on controlled data.  Real tests use the admitted structural PDF and the M34
package registers.  Synthetic tests are explicitly named ``test_synthetic_*`` and are never
treated as Sarsfield evidence.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.cad_engine import structural_plan_ocr as m34
from app.cad_engine.field_evidence_status import (
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
)

REPO = Path(__file__).resolve().parents[1]
M34 = REPO / "artifacts" / "a006-m34-production-package"
STRUCTURAL_PDF = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")


def _word(
    text: str, kind: str, x0: float, y0: float, x1: float, y1: float,
    *, confidence: float = 90.0, page: int = 4,
) -> m34.OCRWord:
    return m34.OCRWord(
        word_id=f"T-{text}", text=text, normalised=text, confidence=confidence,
        psm="4", page_number=page, drawing_number="S101", revision="F",
        source={"citation": "synthetic admitted structural page"},
        bbox_px=(0, 0, 1, 1), bbox_pt=(x0, y0, x1, y1),
        alternatives=(), classification=kind)


# ======================================================================================
# Synthetic parser and classifier
# ======================================================================================
def test_synthetic_tesseract_tsv_parser_converts_page_coordinates():
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
        "left\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t100\t200\t50\t20\t92.5\tB15\n"
        "5\t1\t1\t1\t1\t2\t200\t200\t80\t20\t88.0\t250UC73\n"
        "4\t1\t1\t1\t0\t0\t0\t0\t1000\t1000\t-1\t\n")
    words = m34.parse_tesseract_tsv(
        tsv, page_number=4, drawing_number="S101", revision="F",
        source={"citation": "synthetic"}, psm="4",
        image_size_px=(2000, 1000), page_size_pt=(2384.0, 1684.0),
        word_prefix="TEST")
    assert len(words) == 2
    assert words[0].text == "B15"
    assert words[0].bbox_pt == (119.2, 336.8, 178.8, 370.48)
    assert words[1].text == "250UC73"


def test_synthetic_ocr_classification_and_member_section_pair():
    words = (
        _word("B15", "OCR_TEXT", 100, 100, 125, 112),
        _word("250UC73", "OCR_TEXT", 130, 100, 200, 112),
        _word("C", "OCR_TEXT", 10, 100, 18, 112),
        _word("2400", "OCR_TEXT", 300, 100, 330, 112),
        _word("30/S401", "OCR_TEXT", 400, 100, 450, 112),
        _word("FFL: 22.900", "OCR_TEXT", 500, 100, 580, 112),
    )
    classified, annotations, pairs = m34.classify_ocr_words(
        words, member_marks={"B15"}, grid_labels={"C"})
    kinds = {item.classification for item in classified}
    assert "MEMBER_MARK" in kinds
    assert "SECTION" in kinds
    assert "GRID_LABEL" in kinds
    assert "DIMENSION" in kinds
    assert "DETAIL_REFERENCE" in kinds
    assert "LEVEL" in kinds
    assert len(pairs) == 1
    assert pairs[0]["member_mark"] == "B15"
    assert pairs[0]["section"] == "250UC73"
    annotation_kinds = {item.kind for item in annotations}
    # OCRWord classification retains 4-digit dimensions; the M33 annotation
    # adapter's dimension regex is narrower, so require only the shared kinds.
    assert {"MEMBER_MARK", "SECTION", "GRID_LABEL"} <= annotation_kinds


# ======================================================================================
# Synthetic geometry
# ======================================================================================
def _synthetic_svg(tmp_path: Path) -> Path:
    svg = tmp_path / "synthetic.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300pt" height="200pt" '
        'viewBox="0 0 300 200">'
        '<path fill="none" stroke="black" d="M 0 100 L 200 100 "/>'
        '<path fill="none" stroke="black" d="M 10 10 L 80 80 "/>'
        '<path fill="black" d="M 0 0 L 5 0 L 0 5 Z"/>'
        '</svg>', encoding="utf-8")
    return svg


def test_synthetic_svg_segment_extraction(tmp_path):
    svg = _synthetic_svg(tmp_path)
    segments = m34.extract_svg_segments(
        svg, page_number=4, source={"citation": "synthetic"})
    orientations = {item.orientation for item in segments}
    assert "H" in orientations
    assert "DIAGONAL" in orientations
    assert all(item.length >= 8 for item in segments)


def test_synthetic_dimension_candidate_and_grid_bubble(tmp_path):
    svg = _synthetic_svg(tmp_path)
    words = (
        _word("C", "GRID_LABEL", 92, 92, 100, 104),
        _word("T1", "MEMBER_MARK", 210, 92, 225, 104),
        _word("1000", "DIMENSION", 90, 96, 120, 108),
        _word("30/S401", "DETAIL_REFERENCE", 8, 8, 40, 20),
    )
    segments, bubbles, details = m34.extract_page_geometry(
        svg, page_number=4, words=words, source={"citation": "synthetic"},
        grid_bubble_positions=[
            {"grid": "C", "x_px": 96, "y_px": 98, "radius": 8}],
        grid_bubble_scale=(1.0, 1.0))
    assert any(item.kind == "DIMENSION_LINE_CANDIDATE" for item in segments)
    assert len(bubbles) == 1
    assert bubbles[0].status == FACT
    assert len(details) == 1
    assert details[0].text == "30/S401"


# ======================================================================================
# Synthetic member association and hard stop
# ======================================================================================
def _m33_mapping(mark: str = "T1") -> dict:
    return {
        "member_id": "SS-M-T1",
        "source_mark": mark,
        "section": "200UB30",
        "member_type": "beam",
        "m33": {
            "length_status": NOT_ESTABLISHED,
            "length_mm": None,
            "grid_association_status": NOT_ESTABLISHED,
            "grid_reference": None,
            "start_position_status": NOT_ESTABLISHED,
            "end_position_status": NOT_ESTABLISHED,
            "fabrication_orientation_status": NOT_ESTABLISHED,
            "quantity_status": NOT_ESTABLISHED,
            "detail_reference_status": NOT_ESTABLISHED,
            "detail_reference": None,
            "unresolved_fields": ["length", "grid_association"],
        },
    }


def test_synthetic_member_association_does_not_promote_geometry():
    words = (_word("T1", "MEMBER_MARK", 100, 100, 115, 112),)
    association = m34.associate_member_evidence(
        _m33_mapping(), words=words, annotations=(), segments=(),
        grid_bubbles=(), section_pairs=())
    assert association.explicit_m2g_count == 0
    assert association.member_chain_count == 0
    assert association.new_evidence["member_length"] is False
    assert association.new_evidence["member_assigned_dimension_chain"] is False
    assert association.retained_statuses["length_status"] == NOT_ESTABLISHED


def test_synthetic_hard_stop_triggered_without_member_geometry():
    words = (_word("T1", "MEMBER_MARK", 100, 100, 115, 112),)
    association = m34.associate_member_evidence(
        _m33_mapping(), words=words, annotations=(), segments=(),
        grid_bubbles=(), section_pairs=())
    determination = m34.hard_stop_determination((association,))
    assert determination["hard_stop_triggered"] is True
    assert determination["new_explicit_member_to_grid_statements"] == 0
    assert determination["new_member_lengths"] == 0


def test_synthetic_hard_stop_not_triggered_by_new_member_length():
    words = (_word("T1", "MEMBER_MARK", 100, 100, 115, 112),)
    association = m34.associate_member_evidence(
        _m33_mapping(), words=words, annotations=(), segments=(),
        grid_bubbles=(), section_pairs=())
    new_evidence = dict(association.new_evidence)
    new_evidence["member_length"] = True
    association = dataclasses.replace(
        association, new_evidence=new_evidence)
    determination = m34.hard_stop_determination((association,))
    assert determination["hard_stop_triggered"] is False
    assert determination["new_member_lengths"] == 1


# ======================================================================================
# Real OCR / package evidence
# ======================================================================================
def _require_m34() -> None:
    if not M34.is_dir():
        pytest.skip("the M34 package has not been built")


def test_real_ocr_register_counts_and_pages():
    _require_m34()
    register = json.loads(
        (M34 / "registers" / "structural-ocr-register.json").read_text())
    assert register["page_count"] == 13
    assert register["word_count"] == 12980
    assert register["average_confidence"] == 71.68
    pages = {item["page_number"]: item for item in register["pages"]}
    assert {"drawing_number": "S101", "revision": "F"}.items() <= pages[4].items()
    assert {"drawing_number": "S102", "revision": "F"}.items() <= pages[5].items()
    assert {"drawing_number": "S103", "revision": "F"}.items() <= pages[6].items()
    assert len(pages[4]["words"]) > 500


def test_real_geometry_register_has_candidates_and_unassociated_linework():
    _require_m34()
    register = json.loads(
        (M34 / "registers" / "structural-geometry-register.json").read_text())
    assert register["segment_count"] == 6206
    assert register["kind_counts"]["DIMENSION_LINE_CANDIDATE"] == 1383
    assert register["kind_counts"]["UNASSOCIATED_LINEWORK"] == 4823
    assert register["grid_bubble_count"] == 22
    assert register["detail_bubble_count"] == 8


def test_real_member_associations_retain_not_established_geometry():
    _require_m34()
    register = json.loads(
        (M34 / "registers" /
         "member-structural-ocr-association-register.json").read_text())
    assert register["member_count"] == 14
    marks = {item["source_mark"] for item in register["members"]}
    assert marks == {
        "B14", "B2", "B5", "B7", "B8", "C2", "B1", "B12",
        "B15", "B16", "B17", "B3", "B6", "C1"}
    for item in register["members"]:
        assert item["ocr_label_words"]
        assert item["explicit_m2g_count"] == 0
        assert item["member_chain_count"] == 0
        assert item["retained_statuses"]["length_status"] == NOT_ESTABLISHED
        assert item["retained_statuses"]["start_position_status"] == NOT_ESTABLISHED
        assert item["retained_statuses"]["end_position_status"] == NOT_ESTABLISHED
        assert item["retained_statuses"][
            "fabrication_orientation_status"] == NOT_ESTABLISHED
        assert item["retained_statuses"]["quantity_status"] == NOT_ESTABLISHED


def test_real_hard_stop_is_triggered():
    _require_m34()
    manifest = json.loads(
        (M34 / "package-manifest.json").read_text())
    hard_stop = manifest["m34_structural_ocr"]["hard_stop"]
    assert hard_stop["hard_stop_triggered"] is True
    for key in (
            "new_explicit_member_to_grid_statements",
            "new_member_assigned_dimension_chains",
            "new_member_lengths",
            "new_start_end_positions",
            "new_member_elevations",
            "new_quantities"):
        assert hard_stop[key] == 0


def test_real_ocr_single_page_end_to_end(tmp_path):
    if not STRUCTURAL_PDF.is_file():
        pytest.skip("the admitted structural PDF is unavailable")
    image = m34.render_page_png(STRUCTURAL_PDF, 4, 400, tmp_path)
    page = m34.ocr_page_image(
        image, page_number=4, drawing_number="S101", revision="F",
        source={"citation": "38958 structural S101 page 4 rev F"},
        page_size_pt=(2384.0, 1684.0), psm_modes=("4", "11"), dpi=400)
    assert len(page.words) > 500
    assert page.average_confidence > 50
    text = {word.text.upper() for word in page.words}
    assert "B15" in text or "B6" in text
