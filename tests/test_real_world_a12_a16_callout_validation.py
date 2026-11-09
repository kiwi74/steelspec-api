"""M1.1 — A-12/A-16 VALIDATION, SEPARATE FROM SARSFIELD.

The PDF is a different project. It is loaded from its external path and is never copied
into a Sarsfield artifact, registered as a source, or used to change a Sarsfield result.

WHAT THE REAL RUN FOUND
=======================
The J28 `extract_text` reading is garbled for the embedded `MPELNG+Tekton-Bold` font, but
the PDF's own content-stream `Tj` strings are readable. M1.1 recovers:

  * 40 plan labels (13 page 1, 27 page 2): 28 single-run labels plus 12 M1.5-recovered
    split labels (3 x B20: 200UC46 on page 1; 7 x B2: 200UC46, 1 x B5: 200UC60 and
    1 x B18: 310 UC 158 on page 2). The 12 had always been printed; they were split across
    two text-showing runs that share one CTM, font, size and orientation.
  * 24 detail titles (8 page 1, 16 page 2)
  * the exact text, font, size, text matrix, CTM, orientation and coordinates
  * the original J28 garbled reading beside the recovered one

M1.2 adds callout-specific polygon-loop detection, unique external exit tracing, simple
branch tracing and orientation-aware plan-label regions with strict gates (10 pt cap, 5 pt
runner-up margin, 25 degree direction limit). With the M1.5 split labels recovered, the two
E-19 callouts at (1607.38, 683.49) and (1643.29, 683.49) now bind to a recovered B2:
200UC46 label and reach `CONFIRMED_TEXTUAL_MATCH`. That state is a textual match only; it
is not engineering confirmation. The other 67 callouts remain `AMBIGUOUS_LEADER` or
`MISSING_TARGET`. The three geometrically plausible candidates behave as follows, all
refused:

  * E-04 (page 1) -> B24: one loop, one exit, simple branch, endpoint 2.52 pt from B24's
    orientation-aware region, but the final stroke points 54.2 deg away from the region
    centre (limit 25). Refused on direction.
  * E-20 (page 2) -> B8: one loop, one exit, but the traced branch forks. Refused as not
    a simple bounded branch.
  * E-22 (page 2) -> B6: one loop, one exit, simple branch, endpoint 9.62 pt from B6's
    region, but the final stroke points 60.2 deg away. Refused on direction.

A geometrically plausible leader is evidence of a candidate, never an engineering-confirmed
connection. Every row keeps `human_confirmation=None` and `connection_geometry=None`.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import pytest

from app.drawing_reading import callout_resolution as module

A12_A16 = Path("/Users/chad/Downloads/A-12 & A-16 22_1_20.pdf")
A12_A16_SHA256 = "99db0862bebd48a544d757746cedce4dfecab6d08bdd1813c3fc2a3352f5ba95"

needs_pdf = pytest.mark.skipif(
    not A12_A16.is_file(),
    reason="the exact A-12/A-16 PDF is not present; no validation is claimed",
)

IDENTITY = {
    1: {"drawing_id": "doc-a12", "drawing_number": "A-12", "revision": "04"},
    2: {"drawing_id": "doc-a16", "drawing_number": "A-16", "revision": "05"},
}


@needs_pdf
def test_the_exact_pdf_is_the_one_validated():
    assert hashlib.sha256(A12_A16.read_bytes()).hexdigest() == A12_A16_SHA256


@needs_pdf
def test_callouts_and_recovered_details_are_extracted():
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    assert evidence.page_count == 2
    assert evidence.pages_extracted == (1, 2)
    assert evidence.source_pdf_sha256 == A12_A16_SHA256

    callout_ids = {item.callout_identifier for item in evidence.callouts}
    assert {"E-01", "E-04", "E-08", "E-20", "E-23", "E-24"} <= callout_ids
    assert len(evidence.callouts) == 69

    detail_ids = {item.detail_identifier for item in evidence.detail_titles}
    assert {"E-01", "E-04", "E-08", "E-17", "E-19", "E-20", "E-23", "E-24"} <= detail_ids
    assert len(evidence.detail_titles) == 24
    assert {item.source_address.page_number for item in evidence.detail_titles} == {1, 2}


@needs_pdf
def test_raw_content_stream_recovers_b26_b27_b24_exactly():
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    expected = {
        "B26": ("B26: 310UC97", "BlptMmkiUCsq", 1089.24, 690.64, 0.0),
        "B27": ("B27: 310UC158", "BlqtMmkiUCkor", 1065.16, 653.86, 90.0),
        "B24": ("B24: 310UC137", "BlntMmkiUCkmq", 1481.41, 668.63, 90.0),
    }
    for mark, (recovered, legacy, x, y_top, orientation) in expected.items():
        member = next(item for item in evidence.plan_members if item.mark == mark)
        assert member.recovered_text_run == recovered
        assert member.legacy_text_run == legacy
        assert member.annotation_x == x
        assert member.annotation_y == y_top
        assert member.orientation_degrees == orientation
        assert member.font_resource == "/Ty4"
        assert member.font_size == 1.0
        assert member.effective_font_size == 9.0
        assert member.text_matrix is not None
        assert member.ctm is not None
        assert member.recovery_method == module.TEXT_RECOVERY_METHOD
        assert member.recovery_confidence == module.TEXT_RECOVERY_CONFIDENCE
        assert member.legacy_text_source == module.LEGACY_TEXT_SOURCE
        mapping = member.as_mapping()
        assert mapping["legacy_text_run"] == legacy
        assert mapping["recovered_text_run"] == recovered
        assert mapping["text_matrix"] is not None
        assert mapping["ctm"] is not None


@needs_pdf
def test_page_one_detail_titles_are_recovered_and_notes_are_not():
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    page_one = {
        item.detail_identifier: item
        for item in evidence.detail_titles
        if item.source_address.page_number == 1
    }
    assert len(page_one) == 8
    assert page_one["E-01"].printed_title == "310UC97 to 310UC158 (3)"
    # M1.8: the parenthetical token is preserved verbatim and never interpreted.
    assert page_one["E-01"].parenthetical_tokens == ("(3)",)
    assert page_one["E-01"].legacy_text_run == "mkiUCsqMtoMmkiUCkorMamb"
    assert page_one["E-04"].printed_title == "310UC97 to 310UC137"
    assert page_one["E-04"].parenthetical_tokens == ()
    assert page_one["E-04"].legacy_text_run == "mkiUCsqMtoMmkiUCkmq"
    assert page_one["E-02"].printed_title == "310UC97 to 310UC97"
    assert page_one["E-02"].parenthetical_tokens == ()
    assert page_one["E-03"].printed_title == "200UC46 to 310UC97"
    assert page_one["E-06"].printed_title == "UC to Block Seating"
    assert page_one["E-06"].parenthetical_tokens == ()

    for note in (
            "The Contractor is to check all dimensions and levels and to locate all "
            "boundary pegs prior to construction.",
            "New Connection detail",
            "to suit",
            "gauge to suit beam",
            "flanges to suit"):
        assert module.parse_detail_title(note) is None, note

    # A real title without a section designation is still a title.
    assert module.parse_detail_title("SEATING") == ("SEATING", ())
    assert module.parse_detail_title("UC to Block Seating") == (
        "UC to Block Seating", ())


@needs_pdf
def test_row_aware_association_pairs_wide_x_gaps_and_known_details():
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    page_one = {item.detail_identifier: item for item in evidence.detail_titles
                if item.source_address.page_number == 1}
    # Page-1 tag/title x gaps are 212-240 pt; the row-aware rule still pairs them.
    assert page_one["E-04"].printed_title == "310UC97 to 310UC137"
    assert page_one["E-01"].printed_title == "310UC97 to 310UC158 (3)"

    page_two = {item.detail_identifier: item for item in evidence.detail_titles
                if item.source_address.page_number == 2}
    # E-08's tag/title x gap is ~634 pt; the same row rule pairs it.
    assert page_two["E-08"].printed_title == "310UC158 Seating"
    assert page_two["E-08"].parenthetical_tokens == ()
    assert page_two["E-20"].printed_title == "310UC118 to 310UC137 (1)"
    assert page_two["E-20"].parenthetical_tokens == ("(1)",)
    assert page_two["E-23"].printed_title == "200UC60 to 310UC118 (1)"
    assert page_two["E-23"].parenthetical_tokens == ("(1)",)
    assert page_two["E-24"].printed_title == "200UC46 to 310UC118 (1)"
    assert page_two["E-24"].parenthetical_tokens == ("(1)",)


@needs_pdf
def test_m11_and_m15_recover_all_plan_labels():
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    assert len(evidence.plan_members) == 40
    assert len([item for item in evidence.plan_members
                if item.source_address.page_number == 1]) == 13
    assert len([item for item in evidence.plan_members
                if item.source_address.page_number == 2]) == 27

    split = [item for item in evidence.plan_members if item.supporting_text_runs]
    assert len(split) == 12
    triples = [(item.source_address.page_number, item.mark, item.printed_section)
               for item in split]
    assert triples.count((1, "B20", "200UC46")) == 3
    assert triples.count((2, "B2", "200UC46")) == 7
    assert triples.count((2, "B5", "200UC60")) == 1
    assert triples.count((2, "B18", "310 UC 158")) == 1

    b18 = next(item for item in split if item.mark == "B18")
    assert b18.recovered_text_run == "B18: 310 UC 158"
    assert b18.section_norm == "310UC158"
    assert b18.label_region.source == "MERGED_TEXT"
    assert b18.orientation_degrees == 90.0
    assert len(b18.supporting_text_runs) == 1
    support = b18.supporting_text_runs[0]
    assert support.text == "310 UC 158"
    assert support.ctm == b18.ctm
    assert support.font_resource == b18.font_resource
    assert support.text_op_index - b18.text_op_index == 1
    assert support.text_object_index - b18.text_object_index == 1
    assert b18.label_region.contains((support.x, support.y))

    for item in split:
        # The printed mark keeps its colon; the section keeps the drawing's spelling.
        assert item.recovered_text_run == f"{item.mark}: {item.printed_section}"
        assert item.supporting_text_runs
        run = item.supporting_text_runs[0]
        assert run.text == item.printed_section
        assert run.ctm == item.ctm
        assert run.font_resource == item.font_resource
        assert run.font_size == item.font_size
        assert run.effective_font_size == item.effective_font_size
        assert run.orientation_degrees == item.orientation_degrees
        assert run.text_op_index - item.text_op_index == 1
        assert run.text_object_index - item.text_object_index == 1
        assert item.label_region.source == "MERGED_TEXT"
        assert item.label_region.contains((run.x, run.y))

    resolutions = module.resolve_callouts(evidence)
    assert len(resolutions.rows) == len(evidence.callouts) == 69
    counts = dict(resolutions.state_counts)
    assert counts[module.STATE_CONFIRMED_TEXTUAL_MATCH] == 2
    assert counts[module.STATE_SECTION_MISMATCH] == 0
    assert counts[module.STATE_AMBIGUOUS_LEADER] == 57
    assert counts[module.STATE_MISSING_TARGET] == 10
    confirmed = [row for row in resolutions.rows
                 if row.state == module.STATE_CONFIRMED_TEXTUAL_MATCH]
    assert {(row.callout.callout_identifier,
             row.callout.source_address.page_number,
             row.callout.annotation_x) for row in confirmed} == {
        ("E-19", 2, 1607.38), ("E-19", 2, 1643.29)}
    assert {row.plan_member.mark for row in confirmed} == {"B2"}
    assert {row.plan_member.printed_section for row in confirmed} == {"200UC46"}
    # The detail prints `(1)`; it is preserved and is not claimed as satisfied.
    assert all(row.target_detail.parenthetical_tokens == ("(1)",)
               for row in confirmed)
    for row in confirmed:
        assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
        assert "makes no claim about them" in (row.review_reason or "")
        assert any("uninterpreted" in note for note in row.notes)
    for row in resolutions.rows:
        assert row.state in module.CALLOUT_STATES
        # M1.6: every row requires review. A CONFIRMED_TEXTUAL_MATCH is textual evidence
        # only and is never presented as review-free or engineering-confirmed.
        assert row.review_required is True
        assert row.human_confirmation is None
        assert row.connection_geometry is None


@needs_pdf
def test_m12_establishes_loops_and_single_external_exits_for_the_real_callouts():
    """The M1.2 geometry is exercised on 68 of 69 real callouts, without a match."""
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    with_loop = [item for item in evidence.callouts if item.leader.loop_detected]
    assert len(with_loop) == 68
    # The one callout whose geometry has no closed loop is E-06c on page 1.
    [without_loop] = [item for item in evidence.callouts
                      if not item.leader.loop_detected]
    assert without_loop.callout_identifier == "E-06c"
    assert without_loop.source_address.page_number == 1
    assert without_loop.leader.source == "NO_LOOP"
    assert without_loop.leader.endpoint is None

    # Every detected loop records its vertices; no loop is invented.
    for item in with_loop:
        assert item.leader.loop_source == "POLYGON_LOOP"
        assert len(item.leader.loop_vertices) >= 3
        assert item.leader.exit_count is not None
    # A single-exit, simple-branch callout records its endpoint and terminal node.
    e04 = next(item for item in evidence.callouts
               if item.callout_identifier == "E-04"
               and item.source_address.page_number == 1)
    assert e04.leader.exit_count == 1
    assert e04.leader.branch_simple is True
    assert e04.leader.endpoint == (1469.89, 1027.34)
    assert e04.leader.terminal_from == (1481.83, 1047.92)


@needs_pdf
def test_m12_named_candidates_are_refused_for_their_observed_geometric_reasons():
    """E-04->B24, E-20->B8 and E-22->B6 are candidates, not forced matches."""
    evidence = module.extract_callout_evidence(
        A12_A16, page_identity=IDENTITY)
    resolutions = module.resolve_callouts(evidence)
    rows = {(row.callout.callout_identifier,
             row.callout.source_address.page_number): row
            for row in resolutions.rows}

    e04 = rows[("E-04", 1)]
    assert e04.state == module.STATE_AMBIGUOUS_LEADER
    assert e04.plan_member is None
    assert "does not point" in (e04.review_reason or "")
    assert "54.2" in (e04.review_reason or "")
    # B24 is retained as the near candidate and is not bound.
    assert [member.mark for member in e04.candidate_plan_members] == ["B24"]

    e20 = rows[("E-20", 2)]
    assert e20.state == module.STATE_AMBIGUOUS_LEADER
    assert e20.callout.leader.branch_simple is False
    assert "forks" in (e20.review_reason or "")
    assert e20.plan_member is None

    e22 = rows[("E-22", 2)]
    assert e22.state == module.STATE_AMBIGUOUS_LEADER
    assert e22.callout.leader.exit_count == 1
    assert e22.callout.leader.branch_simple is True
    assert "does not point" in (e22.review_reason or "")
    assert "60.2" in (e22.review_reason or "")
    assert [member.mark for member in e22.candidate_plan_members] == ["B6"]


@needs_pdf
def test_no_ocr_or_new_dependency_is_used():
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    roots = {name.split(".")[0] for name in imported}
    assert "pypdf" in roots
    for forbidden in ("subprocess", "PIL", "pytesseract", "easyocr", "ocrmypdf",
                      "pdfplumber", "fitz", "pdfminer"):
        assert forbidden not in roots, forbidden


@needs_pdf
def test_the_real_validation_is_deterministic():
    first = module.extract_callout_evidence(A12_A16, page_identity=IDENTITY)
    second = module.extract_callout_evidence(A12_A16, page_identity=IDENTITY)
    assert json.dumps(first.as_mapping(), sort_keys=True) == json.dumps(
        second.as_mapping(), sort_keys=True)
    first_resolution = module.resolve_callouts(first)
    second_resolution = module.resolve_callouts(second)
    assert json.dumps(first_resolution.as_mapping(), sort_keys=True) == json.dumps(
        second_resolution.as_mapping(), sort_keys=True)
