"""M1.3 — JOINT/MEMBER ASSOCIATION: SYNTHETIC PROOFS.

WHAT THIS PROVES
================
A callout's leader is read as a terminal at a DRAWN JOINT LOOP, not at whatever plan label
happens to be nearest. Member axes are inferred from parallel edge pairs, member labels
attach only through geometric gates, and the section comparison is a separate textual layer.
Every ambiguity is retained: multiple axes, multiple labels, multiple joint loops and crossed
labels all have explicit states, and no proximity-only winner is ever chosen.

The PDFs here are hermetic. Every operator, edge, loop and label is written by this file, so
the expected coordinates and states are computed independently of the module. They are
evidence about the CODE, not about the A-12/A-16 drawings. The real-drawing validation lives
in `test_real_world_a12_a16_joint_validation.py`.
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import math
from pathlib import Path

import pytest

from app.drawing_reading import joint_association as module

PAGE_SIZE = (700.0, 500.0)


# ======================================================================================
# Hermetic PDF construction
# ======================================================================================
def build_pdf(pages) -> bytes:
    """Build a PDF whose pages carry exactly the text, rectangles, lines and loops given.

    Operations are:
      ("text", x, y, string)
      ("text_rot", x, y, angle_degrees, string)
      ("rect", x0, y0, x1, y1)
      ("line", x0, y0, x1, y1)
      ("poly", [(x, y), ...], closed=True)
    All coordinates are PDF device coordinates (origin bottom-left).
    """
    from reportlab.pdfgen import canvas as _canvas

    buffer = io.BytesIO()
    sheet = _canvas.Canvas(buffer, pagesize=PAGE_SIZE, pageCompression=0)
    for operations in pages:
        state = {"text": None}

        def flush():
            if state["text"] is not None:
                sheet.drawText(state["text"])
                state["text"] = None

        for operation in operations:
            kind = operation[0]
            if kind == "text":
                _, x, y, text = operation
                if state["text"] is None:
                    state["text"] = sheet.beginText(x, y)
                else:
                    state["text"].setTextOrigin(x, y)
                state["text"].setFont("Helvetica", 8)
                state["text"].textOut(text)
            elif kind == "text_rot":
                flush()
                _, x, y, angle, string = operation
                sheet.saveState()
                sheet.translate(x, y)
                sheet.rotate(angle)
                sheet.setFont("Helvetica", 8)
                sheet.drawString(0, 0, string)
                sheet.restoreState()
            elif kind == "rect":
                flush()
                _, x0, y0, x1, y1 = operation
                sheet.setLineWidth(0.5)
                sheet.rect(x0, y0, x1 - x0, y1 - y0, stroke=1, fill=0)
            elif kind == "poly":
                flush()
                points = list(operation[1])
                closed = operation[2] if len(operation) > 2 else True
                edges = list(zip(points, points[1:] + ([points[0]] if closed else [])))
                sheet.setLineWidth(0.5)
                for (x0, y0), (x1, y1) in edges:
                    sheet.line(x0, y0, x1, y1)
            elif kind == "line":
                flush()
                _, x0, y0, x1, y1 = operation
                sheet.setLineWidth(0.5)
                sheet.line(x0, y0, x1, y1)
            else:  # pragma: no cover - a typo in a test, not a product state
                raise AssertionError(f"unknown operation {kind!r}")
        flush()
        sheet.showPage()
    sheet.save()
    return buffer.getvalue()


def circle_points(cx: float, cy: float, radius: float = 8.5,
                  count: int = 14) -> tuple[tuple[float, float], ...]:
    return tuple(
        (round(cx + radius * math.cos(2.0 * math.pi * index / count), 2),
         round(cy + radius * math.sin(2.0 * math.pi * index / count), 2))
        for index in range(count))


def joint_loop(cx: float, cy: float, radius: float = 8.5,
               count: int = 14):
    return ("poly", circle_points(cx, cy, radius, count))


def horizontal_member(y: float, *, x0: float = 150.0, x1: float = 350.0,
                      half: float = 4.0):
    return [("line", x0, y - half, x1, y - half),
            ("line", x0, y + half, x1, y + half)]


def vertical_member(x: float, *, y0: float = 150.0, y1: float = 400.0,
                    half: float = 4.0):
    return [("line", x - half, y0, x - half, y1),
            ("line", x + half, y0, x + half, y1)]


def label(text: str, x: float, y: float, angle: float = 0.0):
    if angle:
        return ("text_rot", x, y, angle, text)
    return ("text", x, y, text)


def callout(*, identifier: str = "E-01 A-12", text_at=(60.0, 340.0),
            box=(55.0, 335.0, 120.0, 355.0), leader_to=(250.0, 300.0),
            leader_from=None):
    """A callout tag inside a drawn rectangle, with one leader leaving the box."""
    operations = [("text", text_at[0], text_at[1], identifier),
                  ("rect", box[0], box[1], box[2], box[3])]
    start = (box[2], (box[1] + box[3]) / 2.0) if leader_from is None else leader_from
    operations.append(("line", start[0], start[1], leader_to[0], leader_to[1]))
    return operations


def detail_page(*, detail: str = "E-01",
                title: str = "310UC97 to 310UC158 (3)",
                tag=(450.0, 120.0), title_at=(480.0, 120.0)):
    return [("text", tag[0], tag[1], detail),
            ("text", title_at[0], title_at[1], title)]


def identity(sheet: str, revision: str, *, document_id: str = "doc-1"):
    return {
        "drawing_id": document_id,
        "drawing_number": sheet,
        "revision": revision,
    }


IDENTITY = {1: identity("A-12", "04"), 2: identity("A-12", "04")}
IDENTITY_REVISED = {1: identity("A-12", "04"), 2: identity("A-12", "05")}


def extract(pdf: bytes, identities=None):
    return module.extract_joint_evidence(pdf, page_identity=identities or IDENTITY)


def resolve(pdf: bytes, identities=None):
    evidence = extract(pdf, identities)
    return evidence, module.resolve_joint_associations(evidence, pdf=pdf)


def row_for(resolution, identifier="E-01", page=1):
    rows = [row for row in resolution.rows
            if row.termination.callout.callout_identifier == identifier
            and row.termination.callout.source_address.page_number == page]
    assert len(rows) == 1, [(row.termination.callout.callout_identifier,
                            row.termination.callout.source_address.page_number,
                            row.termination.callout.annotation_x) for row in rows]
    return rows[0]


def attached_marks(row) -> set[str]:
    return {attachment.label.mark
            for member in row.members for attachment in member.labels}


def axis_by_orientation(row, orientation: str):
    matches = [member for member in row.members
               if member.axis.orientation == orientation]
    assert len(matches) == 1, [(member.axis.orientation, member.axis.midline)
                               for member in row.members]
    return matches[0]


# ======================================================================================
# 1. Positive geometry, but one label cannot complete a two-occurrence detail.
# ======================================================================================
def test_a_single_label_cannot_complete_a_two_occurrence_detail():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC97")])
    evidence, resolution = resolve(pdf)
    assert len(evidence.joint_markers) == 1
    marker = evidence.joint_markers[0]
    assert marker.centre == (250.0, 300.0)
    assert marker.drawn_segment_count == 14
    assert marker.snapped_vertex_count == 14
    assert marker.text_runs_inside == ()
    assert marker.bounding_box[2] - marker.bounding_box[0] == pytest.approx(17.0, abs=0.1)
    assert 180.0 <= marker.area_pt2 <= 330.0

    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is marker
    assert row.axis_state == module.AXIS_CLEAR_PAIR
    assert len(row.members) == 1
    member = row.members[0]
    assert member.axis.orientation == "H"
    assert member.axis.midline == pytest.approx(300.0, abs=0.01)
    assert member.axis.separation_pt == pytest.approx(8.0, abs=0.01)
    assert member.axis.overlap_pt == pytest.approx(200.0, abs=0.01)
    attachment, = member.labels
    assert attachment.label.mark == "B26"
    assert attachment.label.printed_section == "310UC97"
    assert attachment.state == module.ATTACHMENT_ALONG_AXIS
    assert attachment.perpendicular_pt == pytest.approx(13.0, abs=0.2)
    assert attachment.along_pt == pytest.approx(66.4, abs=0.3)
    assert attachment.orientation_delta_degrees == 0.0

    # The detail states TWO 310UC97 sections; one observed label cannot account for both.
    # The deduplicated sets would agree, and that is exactly the false completeness M1.6
    # refuses: the occurrence multiplicities differ, so the row is INCOMPLETE_EVIDENCE.
    assert row.detail_section_occurrences == ("310UC97", "310UC97")
    assert row.member_section_occurrences == ("310UC97",)
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert row.matched_member_sections == ("310UC97",)
    assert row.unmatched_detail_sections == ()
    assert "after deduplication" in (row.review_reason or "")
    assert "complete section match is explicitly NOT claimed" in (row.review_reason or "")
    assert row.revision_state == module.REVISION_SAME
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None


def test_provenance_is_carried_from_the_pdf_and_the_recovered_and_legacy_text():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC97")])
    evidence, resolution = resolve(pdf)
    assert evidence.source_pdf_sha256 == hashlib.sha256(pdf).hexdigest()
    marker = evidence.joint_markers[0]
    assert marker.source_address.document_sha256 == evidence.source_pdf_sha256
    assert marker.source_address.page_number == 1
    assert marker.source_address.drawing_number == "A-12"
    assert marker.source_address.revision == "04"
    assert marker.evidence_id.startswith("joint:1:")

    row = row_for(resolution)
    attachment = row.members[0].labels[0]
    plan = attachment.label
    assert plan.recovered_text_run == "B26: 310UC97"
    assert plan.legacy_text_run is not None  # J28's own reading is retained beside it
    assert plan.text_matrix is not None
    assert plan.ctm is not None
    assert plan.font_resource is not None
    assert plan.effective_font_size is not None
    assert plan.orientation_degrees == 0.0
    assert plan.evidence_id.startswith("plan:1:B26:")
    assert row.members[0].axis.evidence_id.startswith("axis:1:H:")
    assert row.members[0].axis.edge_a.evidence_id.startswith("edge:1:H:")
    mapping = row.as_mapping()
    assert mapping["human_confirmation"] is None
    assert mapping["connection_geometry"] is None
    assert mapping["termination"]["joint"]["evidence_id"] == marker.evidence_id


# ======================================================================================
# 2. Multiple members at one joint: every axis and label retained.
# ======================================================================================
def test_a_t_joint_retains_both_axes_and_both_labels():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0),
               label("B27: 310UC158", 256.0, 340.0, 90.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC158 (3)")])
    evidence, resolution = resolve(pdf)
    assert len(evidence.joint_markers) == 1
    row = row_for(resolution)
    assert row.axis_state == module.AXIS_CLEAR_PAIR
    assert len(row.members) == 2
    horizontal = axis_by_orientation(row, "H")
    vertical = axis_by_orientation(row, "V")
    assert [(item.label.mark, item.label.printed_section)
            for item in horizontal.labels] == [("B26", "310UC97")]
    assert [(item.label.mark, item.label.printed_section)
            for item in vertical.labels] == [("B27", "310UC158")]
    assert attached_marks(row) == {"B26", "B27"}
    assert row.section_support == module.SECTION_EXACT_SET
    assert set(row.matched_member_sections) == {"310UC97", "310UC158"}
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None
    # M1.8: the printed parenthetical is preserved verbatim and UNINTERPRETED. EXACT_SET
    # compares section occurrences only and does not satisfy or validate it.
    assert row.target_detail.printed_title == "310UC97 to 310UC158 (3)"
    assert row.target_detail.parenthetical_tokens == ("(3)",)
    assert row.detail_parenthetical_tokens == ("(3)",)
    assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
    assert "neither satisfies nor validates" in (row.review_reason or "")
    assert "parenthetical token(s) ['(3)']" in (row.review_reason or "")
    assert any("preserved verbatim and uninterpreted" in note for note in row.notes)


# ======================================================================================
# 3. Section support: partial, absent and unsupported.
# ======================================================================================
def test_a_partial_section_set_is_partial_and_every_gap_is_named():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B21: 310UC118", 290.0, 310.0),
               label("B20: 200UC46", 256.0, 340.0, 90.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="200UC60 to 310UC118 (1)")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.section_support == module.SECTION_PARTIAL
    assert row.matched_member_sections == ("310UC118",)
    assert row.unsupported_member_sections == ("200UC46",)
    assert row.unmatched_detail_sections == ("200UC60",)
    assert "partly match" in (row.review_reason or "")
    assert row.review_required is True


def test_a_detail_with_no_section_is_no_section_evidence():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="UC to Block Seating")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.target_detail is not None
    assert row.target_detail.sections == ()
    assert row.section_support == module.SECTION_NO_SECTION_EVIDENCE
    assert row.matched_member_sections == ()
    assert row.unmatched_detail_sections == ()
    assert "no section designation" in (row.review_reason or "")
    assert row.review_required is True


def test_a_joint_with_no_attachable_label_is_unsupported_not_guessed():
    page = (callout(leader_to=(250.0, 300.0))
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC97")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.members[0].labels == ()
    assert row.section_support == module.SECTION_UNSUPPORTED
    assert "no plan label is attached" in (row.review_reason or "")
    assert any("no plan label satisfies" in item
               for item in row.members[0].uncertainties)


# ======================================================================================
# 4. Revision mismatch overrides a matching section set.
# ======================================================================================
def test_a_revision_mismatch_is_recorded_even_when_the_sections_match():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC97")])
    _, resolution = resolve(pdf, {1: identity("A-12", "04"),
                                  2: identity("A-12", "05")})
    row = row_for(resolution)
    # The section evidence is also incomplete on multiplicity; the revision mismatch is
    # still recorded independently.
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert row.revision_state == module.REVISION_MISMATCH
    assert row.revisions == ("04", "05")
    assert "different revisions" in (row.review_reason or "")
    assert row.review_required is True


# ======================================================================================
# 5. Crossing labels: recorded separately, never the terminal.
# ======================================================================================
def test_a_crossed_label_is_recorded_and_the_joint_loop_is_still_the_terminal():
    """The E-04 failure mode: a leader crosses a member label and ends at the joint."""
    page = (callout(identifier="E-04 A-12", text_at=(450.0, 340.0),
                    box=(445.0, 335.0, 510.0, 355.0),
                    leader_to=(300.0, 300.0), leader_from=(445.0, 345.0))
            + [label("B23: 310UC97", 340.0, 294.0),
               label("B24: 310UC137", 310.0, 260.0, 90.0)]
            + horizontal_member(300.0, x1=400.0)
            + vertical_member(300.0, y1=400.0)
            + [joint_loop(300.0, 300.0)])
    pdf = build_pdf([page, detail_page(detail="E-04",
                                       title="310UC97 to 310UC137")])
    _, resolution = resolve(pdf)
    row = row_for(resolution, identifier="E-04")
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is not None
    assert [item.mark for item in row.termination.crossed_labels] == ["B24"]
    # The crossed label is not the terminal: the terminal is the joint loop, and B24 is
    # used only as a member label attached to the vertical axis.
    assert row.termination.joint.centre == (300.0, 300.0)
    vertical = axis_by_orientation(row, "V")
    assert [item.label.mark for item in vertical.labels] == ["B24"]
    assert attached_marks(row) == {"B23", "B24"}
    assert row.section_support == module.SECTION_EXACT_SET
    # B24 is also "passed near" the endpoint; both facts are retained separately.
    assert "B24" in [item.mark for item in row.termination.passed_near_labels]


def test_a_label_crossed_without_a_joint_is_a_crossing_termination_only():
    page = (callout(leader_to=(260.0, 300.0))
            + [label("B24: 310UC137", 200.0, 280.0, 90.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_LABEL_CROSSED
    assert row.termination.joint is None
    assert [item.mark for item in row.termination.crossed_labels] == ["B24"]
    assert row.members == ()
    # M1.8: no joint association, so section support was NOT evaluated. This is not an
    # evaluated "unsupported" result.
    assert row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (row.review_reason or "")
    assert "not an evaluated 'unsupported' result" in (row.review_reason or "")
    assert row.review_required is True


# ======================================================================================
# 6. Nearest-label trap: a near label that fails the gates never wins.
# ======================================================================================
def test_a_near_label_that_fails_the_axis_gates_never_binds():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B99: 999UC999", 250.0, 310.0, 90.0),
               label("B26: 310UC97", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC97")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert attached_marks(row) == {"B26"}
    horizontal = axis_by_orientation(row, "H")
    assert [item.label.mark for item in horizontal.labels] == ["B26"]
    # B99 is retained as adjacent evidence (it is near), never as an attached member.
    assert "B99" not in attached_marks(row)
    # One attached label against a two-occurrence detail: incomplete, not complete.
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert row.matched_member_sections == ("310UC97",)


# ======================================================================================
# 7. Overlapping labels on one axis: all retained, explicit ambiguity.
# ======================================================================================
def test_two_labels_passing_the_gates_on_one_axis_are_both_ambiguous():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0),
               label("B27: 310UC158", 290.0, 288.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC158 (3)")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert len(row.members) == 1
    attachments = row.members[0].labels
    assert {item.label.mark for item in attachments} == {"B26", "B27"}
    assert all(item.state == module.ATTACHMENT_AMBIGUOUS for item in attachments)
    # Two labels on ONE axis: the occurrences match the detail, but the association between
    # label and member is ambiguous, so a complete match is explicitly refused.
    assert row.member_section_occurrences == ("310UC97", "310UC158")
    assert row.detail_section_occurrences == ("310UC97", "310UC158")
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert "does not account for every relevant member candidate" in (
        row.review_reason or "")
    assert any("ambiguous" in item for item in row.uncertainties)
    assert "ambiguous" in (row.review_reason or "")
    assert row.human_confirmation is None


# ======================================================================================
# 8. Ambiguous and malformed joint loops.
# ======================================================================================
def test_two_joint_loops_near_the_endpoint_are_ambiguous_and_both_are_retained():
    page = (callout(leader_to=(253.0, 300.0))
            + horizontal_member(300.0)
            + [joint_loop(245.0, 300.0), joint_loop(261.0, 300.0)])
    pdf = build_pdf([page])
    evidence, resolution = resolve(pdf)
    assert len(evidence.joint_markers) == 2
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_AMBIGUOUS
    assert row.termination.joint is None
    assert len(row.termination.joint_candidates) == 2
    assert {marker.centre for marker in row.termination.joint_candidates} == {
        (245.0, 300.0), (261.0, 300.0)}
    assert row.members == ()
    assert row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (row.review_reason or "")
    assert row.review_required is True


def test_an_open_malformed_loop_is_not_a_joint():
    points = circle_points(250.0, 300.0)
    open_loop = ("poly", points[:-1], False)  # one side missing
    page = callout(leader_to=(250.0, 300.0)) + [open_loop]
    pdf = build_pdf([page])
    evidence, resolution = resolve(pdf)
    assert all(marker.centre != (250.0, 300.0)
               for marker in evidence.joint_markers)
    row = row_for(resolution)
    assert row.termination.kind != module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is None
    assert row.members == ()


def test_a_joint_sized_loop_containing_text_is_rejected_not_accepted():
    """A 17 pt closed loop with a text origin inside fails the no-text gate."""
    page = (callout(leader_to=(250.0, 300.0))
            + [("text", 247.0, 297.0, "410"),
               joint_loop(250.0, 300.0)])
    pdf = build_pdf([page])
    evidence, resolution = resolve(pdf)
    assert all(marker.centre != (250.0, 300.0)
               for marker in evidence.joint_markers)
    rejected = [item for item in evidence.rejected_candidates
                if item.centre == (250.0, 300.0)]
    assert len(rejected) == 1
    assert rejected[0].reason == "TEXT_INSIDE"
    assert "410" in rejected[0].text_runs_inside
    row = row_for(resolution)
    assert row.termination.kind != module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is None


def test_a_multi_line_profile_is_one_ambiguous_group_not_several_members():
    """Four parallel lines produce several pairs that may be ONE multi-line member profile.

    The pair combinations share drawn lines, so reporting them as four distinct members
    would claim a member count the geometry does not establish. They are one explicit
    AMBIGUOUS_PROFILE group with every supporting edge retained.
    """
    page = (callout(leader_to=(250.0, 300.0))
            + [("line", 150.0, 294.0, 350.0, 294.0),
               ("line", 150.0, 298.0, 350.0, 298.0),
               ("line", 150.0, 300.0, 350.0, 300.0),
               ("line", 150.0, 304.0, 350.0, 304.0),
               joint_loop(250.0, 300.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert len(row.members) == 1
    axis = row.members[0].axis
    assert axis.orientation == "H"
    assert axis.state == module.AXIS_AMBIGUOUS_PROFILE
    assert axis.profile_ambiguous is True
    assert axis.profile_line_count == 4
    assert len(axis.supporting_edges) == 4
    assert len(axis.pair_combinations) > 1
    assert row.axis_state == module.AXIS_AMBIGUOUS_PROFILE
    # The candidate-axis count is explicitly NOT a verified member count.
    assert row.member_count_verified is False
    assert any("multi-line member profile" in item for item in row.uncertainties)
    assert "ambiguous multi-line profile" in (row.review_reason or "")
    assert row.review_required is True


def test_two_genuinely_distinct_members_with_similar_parallel_edges_are_retained():
    """Disjoint spans leave no accepted cross-pair, so two profile groups survive.

    Unlike the multi-line case, no pair connects the left member's lines to the right
    member's lines: the along-axis spans do not overlap. Two candidates are retained, and
    neither is chosen.
    """
    page = (callout(leader_to=(250.0, 300.0))
            + [("line", 150.0, 292.0, 240.0, 292.0),
               ("line", 150.0, 296.0, 240.0, 296.0),
               ("line", 260.0, 300.0, 350.0, 300.0),
               ("line", 260.0, 304.0, 350.0, 304.0),
               joint_loop(250.0, 300.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert len(row.members) == 2
    assert row.axis_state == module.AXIS_MULTIPLE_PAIRS
    assert all(member.axis.orientation == "H" for member in row.members)
    assert all(member.axis.state == module.AXIS_MULTIPLE_PAIRS
               for member in row.members)
    assert all(member.axis.profile_ambiguous is False for member in row.members)
    assert {member.axis.midline for member in row.members} == {294.0, 302.0}
    assert row.member_count_verified is False
    assert any("distinct profile groups" in item for item in row.uncertainties)
    assert "more than one distinct profile group" in (row.review_reason or "")
    assert row.review_required is True


def test_a_leader_track_is_excluded_from_the_member_edge_pool_by_provenance():
    """The leader's final stroke is parallel to real member edges and close to the joint.

    Without provenance exclusion it would pair with either real edge and manufacture a
    second "axis". The M1.2 trace records the exact strokes it walked, so the edge pool keeps
    only the drawn member edges.
    """
    page = ([("text", 60.0, 340.0, "E-01 A-12"),
             ("rect", 55.0, 335.0, 120.0, 355.0),
             ("line", 120.0, 345.0, 150.0, 300.0),
             ("line", 150.0, 300.0, 200.0, 300.0),   # final leader stroke, y == 300
             ("line", 100.0, 296.0, 300.0, 296.0),
             ("line", 100.0, 304.0, 300.0, 304.0),
             joint_loop(200.0, 300.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    track = row.termination.leader_geometry.track_segments
    assert (150.0, 300.0, 200.0, 300.0) in track
    # Only the two real member edges remain: one axis, not two.
    assert len(row.members) == 1
    axis = row.members[0].axis
    assert axis.state == module.AXIS_CLEAR_PAIR
    assert axis.midline == pytest.approx(300.0, abs=0.01)
    assert axis.separation_pt == pytest.approx(8.0, abs=0.01)
    assert {edge.constant for edge in axis.supporting_edges} == {296.0, 304.0}
    assert any("excluded from the member-axis edge pool by recorded provenance" in item
               for item in row.uncertainties)
    assert row.member_count_verified is False


def test_a_leader_member_pair_cannot_create_an_axis():
    """One real member edge plus the leader's stroke would look like a pair; it is not one."""
    page = ([("text", 60.0, 340.0, "E-01 A-12"),
             ("rect", 55.0, 335.0, 120.0, 355.0),
             ("line", 120.0, 345.0, 150.0, 300.0),
             ("line", 150.0, 300.0, 200.0, 300.0),   # final leader stroke, y == 300
             ("line", 100.0, 308.0, 300.0, 308.0),   # one real member edge
             joint_loop(200.0, 300.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.members == ()
    assert row.axis_state == module.AXIS_NO_PAIR
    assert any("excluded from the member-axis edge pool by recorded provenance" in item
               for item in row.uncertainties)
    # The PDF has a joint but no detail sheet: the target detail cannot be resolved, so the
    # comparison never runs. That is not an evaluated "unsupported" result.
    assert row.target_detail is None
    assert row.section_support == module.SECTION_NO_TARGET_DETAIL
    assert "NOT PERFORMED" in (row.review_reason or "")
    assert "not an evaluated 'unsupported' result" in (row.review_reason or "")
    assert row.review_required is True


def test_two_identical_section_labels_match_a_two_occurrence_detail():
    """Multiplicity is retained: two printed labels are two member observations."""
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0),
               label("B21: 200UC46", 256.0, 340.0, 90.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="200UC46 to 200UC46")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.detail_section_occurrences == ("200UC46", "200UC46")
    assert row.member_section_occurrences == ("200UC46", "200UC46")
    assert row.connection_scope == module.CONNECTION_STEEL_TO_STEEL
    assert row.section_support == module.SECTION_EXACT_SET
    assert row.member_count_verified is False
    assert row.review_required is True


def test_a_one_sided_block_connection_is_never_an_exact_steel_match():
    """The detail names one steel side and a block; the other side is not identified."""
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="200UC46 to Block Connection")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.connection_scope == module.CONNECTION_STEEL_TO_INTERFACE
    assert row.detail_section_occurrences == ("200UC46",)
    assert row.member_section_occurrences == ("200UC46",)
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert "one-sided block/interface connection" in (row.review_reason or "")
    assert "NOT claimed" in (row.review_reason or "")
    assert row.review_required is True


def test_an_unlabelled_axis_prevents_a_complete_section_status():
    """The H axis is labelled; the V axis is not. The set agrees, completeness does not."""
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="200UC46 Butt Welded")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert len(row.members) == 2
    assert row.detail_section_occurrences == ("200UC46",)
    assert row.member_section_occurrences == ("200UC46",)
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert "carries no section-bearing label" in (row.review_reason or "")
    # The unlabelled candidate is still visible, not discarded.
    assert any(not member.labels for member in row.members)
    assert row.member_count_verified is False


def test_a_parenthetical_token_never_changes_the_section_result():
    """The printed count is evidence about the TEXT, not a quantity this comparison meets.

    `(1)` and `(3)` produce the same section occurrences and the same state; only the
    preserved tokens differ. Nothing is upgraded because a count is printed.
    """
    def resolve_title(title):
        page = (callout(leader_to=(250.0, 300.0))
                + [label("B20: 200UC46", 290.0, 310.0),
                   label("B21: 200UC46", 256.0, 340.0, 90.0)]
                + horizontal_member(300.0)
                + vertical_member(250.0)
                + [joint_loop(250.0, 300.0)])
        pdf = build_pdf([page, detail_page(title=title)])
        _, resolution = resolve(pdf)
        return row_for(resolution)

    one = resolve_title("200UC46 to 200UC46 (1)")
    three = resolve_title("200UC46 to 200UC46 (3)")
    assert one.detail_parenthetical_tokens == ("(1)",)
    assert three.detail_parenthetical_tokens == ("(3)",)
    assert one.detail_section_occurrences == three.detail_section_occurrences == (
        "200UC46", "200UC46")
    assert one.member_section_occurrences == three.member_section_occurrences == (
        "200UC46", "200UC46")
    assert one.section_support == three.section_support == module.SECTION_EXACT_SET
    for row in (one, three):
        assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
        assert "neither satisfies nor validates" in (row.review_reason or "")
        assert any("uninterpreted" in note for note in row.notes)
        assert row.review_required is True
        assert row.human_confirmation is None
        assert row.connection_geometry is None


def test_not_evaluated_is_distinct_from_evaluated_unsupported():
    """No joint association -> NOT_EVALUATED. An evaluated joint with no label -> UNSUPPORTED."""
    # No joint terminal at all (leader has no tag loop): evaluation is not performed.
    non_joint_pdf = build_pdf([[("text", 60.0, 340.0, "E-01 A-12")],
                               detail_page(title="310UC97 to 310UC97")])
    _, non_joint = resolve(non_joint_pdf)
    no_joint_row = row_for(non_joint)
    assert no_joint_row.termination.joint is None
    assert no_joint_row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (no_joint_row.review_reason or "")
    assert "not an evaluated 'unsupported' result" in (no_joint_row.review_reason or "")

    # A joint exists and the comparison runs, but no attached label supports the detail.
    joint_pdf = build_pdf([callout(leader_to=(250.0, 300.0))
                           + horizontal_member(300.0)
                           + [joint_loop(250.0, 300.0)],
                           detail_page(title="310UC97 to 310UC97")])
    _, joint = resolve(joint_pdf)
    joint_row = row_for(joint)
    assert joint_row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert joint_row.section_support == module.SECTION_UNSUPPORTED
    assert "no plan label is attached" in (joint_row.review_reason or "")
    assert "NOT EVALUATED" not in (joint_row.review_reason or "")


def test_no_target_detail_is_distinct_from_both_unevaluated_and_unsupported():
    """A joint exists but its target detail cannot be resolved: no comparison is performed."""
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0)]
            + horizontal_member(300.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page])  # no detail sheet at all
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.joint is not None
    assert row.target_detail is None
    assert row.member_section_occurrences == ("200UC46",)
    assert row.detail_section_occurrences == ()
    assert row.section_support == module.SECTION_NO_TARGET_DETAIL
    reason = row.review_reason or ""
    # The target-resolution failure is preserved verbatim, and the status is not a negative.
    assert "no detail 'E-01' was found on 'A-12'" in reason
    assert "NOT PERFORMED" in reason
    assert "not an evaluated 'unsupported' result" in reason
    assert "NOT EVALUATED" not in reason
    # No target was resolved, so no section-match claim of any kind is made.
    assert row.matched_member_sections == ()
    assert row.unsupported_member_sections == ()
    assert row.unmatched_detail_sections == ()
    assert row.detail_parenthetical_tokens == ()
    assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None
    assert row.member_count_verified is False
    # The new state is closed vocabulary with its own rule-set meaning.
    assert module.SECTION_NO_TARGET_DETAIL in module.SECTION_SUPPORT
    rules = dict(resolution.rule_set)
    assert rules["section_support"].split(",").count("NO_TARGET_DETAIL") == 1
    assert rules["section_no_target_detail_meaning"] == "TARGET_DETAIL_UNRESOLVED"
    assert rules["section_not_evaluated_meaning"] == "NO_JOINT_ASSOCIATION"


def test_incomplete_reason_lists_every_detected_concurrent_cause():
    """Multiplicity, an unlabelled candidate and a one-sided detail are all named."""
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B20: 200UC46", 290.0, 310.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(
        title="200UC46 to 200UC46 Block Connection (1)")])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    reason = row.review_reason or ""
    assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert row.detail_parenthetical_tokens == ("(1)",)
    # All three independent causes are recorded, not just the first one detected.
    assert "after deduplication" in reason
    assert "does not account for every relevant member candidate" in reason
    assert "carries no section-bearing label" in reason
    assert "one-sided block/interface connection" in reason
    assert reason.count("a complete section match is explicitly NOT claimed") == 1


def test_a_callout_tag_bubble_is_never_classified_as_a_joint_loop():
    page = (callout(leader_to=(250.0, 300.0))
            + [("text", 245.0, 295.0, "E-99 A-12"),
               ("poly", circle_points(250.0, 300.0, radius=12.75, count=12))])
    pdf = build_pdf([page])
    evidence, resolution = resolve(pdf)
    assert all(marker.centre != (250.0, 300.0)
               for marker in evidence.joint_markers)
    bubbles = [item for item in evidence.rejected_candidates
               if item.reason == "CALLOUT_TAG_BUBBLE"]
    assert len(bubbles) == 1
    assert bubbles[0].centre == (250.0, 300.0)
    assert "E-99 A-12" in bubbles[0].text_runs_inside
    row = row_for(resolution)
    assert row.termination.kind != module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is None


# ======================================================================================
# 9. Non-joint terminals: passed-near labels, member edges and leader refusals.
# ======================================================================================
def test_an_endpoint_outside_a_nearby_label_is_passed_near_not_a_joint():
    page = (callout(leader_to=(250.0, 291.0))
            + [label("B26: 310UC97", 250.0, 300.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_LABEL_PASSED_NEAR
    assert row.termination.joint is None
    assert [item.mark for item in row.termination.passed_near_labels] == ["B26"]
    assert row.termination.crossed_labels == ()
    assert row.members == ()
    assert row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (row.review_reason or "")


def test_an_endpoint_on_a_member_edge_is_not_a_joint():
    page = (callout(leader_to=(250.0, 250.0))
            + [("line", 150.0, 250.0, 350.0, 250.0)])
    pdf = build_pdf([page])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_MEMBER_EDGE_TERMINAL
    assert row.termination.joint is None
    edge = row.termination.member_edge
    assert edge is not None
    # The found edge is the drawn member, not the leader stroke that drew the endpoint.
    assert edge.length_pt == pytest.approx(200.0, abs=0.1)
    assert edge.constant == pytest.approx(250.0, abs=0.01)
    assert row.members == ()
    assert row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (row.review_reason or "")


@pytest.mark.parametrize("operations", [
    # forked leader
    [("text", 60.0, 340.0, "E-01 A-12"),
     ("rect", 55.0, 335.0, 120.0, 355.0),
     ("line", 120.0, 345.0, 200.0, 345.0),
     ("line", 200.0, 345.0, 280.0, 345.0),
     ("line", 200.0, 345.0, 280.0, 400.0),
     ("poly", circle_points(200.0, 345.0))],
    # two external exits
    [("text", 60.0, 340.0, "E-01 A-12"),
     ("rect", 55.0, 335.0, 120.0, 355.0),
     ("line", 120.0, 345.0, 245.0, 345.0),
     ("line", 87.5, 355.0, 87.5, 450.0),
     ("poly", circle_points(120.0, 345.0))],
    # truncated leader
    [("text", 60.0, 340.0, "E-01 A-12"),
     ("rect", 55.0, 335.0, 120.0, 355.0),
     ("line", 120.0, 345.0, 300.0, 345.0),
     ("line", 300.0, 345.0, 500.0, 345.0),
     ("poly", circle_points(500.0, 345.0))],
    # no tag loop at all
    [("text", 60.0, 340.0, "E-01 A-12")],
])
def test_a_refused_leader_has_no_terminal(operations):
    pdf = build_pdf([operations])
    _, resolution = resolve(pdf)
    row = row_for(resolution)
    assert row.termination.kind == module.TERMINATION_NO_TERMINAL
    assert row.termination.endpoint is None
    assert row.termination.joint is None
    assert row.members == ()
    assert row.section_support == module.SECTION_NOT_EVALUATED
    assert "NOT EVALUATED" in (row.review_reason or "")
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None


# ======================================================================================
# 10. Determinism, row invariants, constants and the offline boundary.
# ======================================================================================
def test_repeated_reads_are_byte_identical():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B26: 310UC97", 290.0, 310.0),
               label("B27: 310UC158", 256.0, 340.0, 90.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="310UC97 to 310UC158 (3)")])
    first_evidence = extract(pdf)
    second_evidence = extract(pdf)
    assert json.dumps(first_evidence.as_mapping(), sort_keys=True) == json.dumps(
        second_evidence.as_mapping(), sort_keys=True)
    first = module.resolve_joint_associations(first_evidence, pdf=pdf)
    second = module.resolve_joint_associations(second_evidence, pdf=pdf)
    assert json.dumps(first.as_mapping(), sort_keys=True) == json.dumps(
        second.as_mapping(), sort_keys=True)


def test_every_row_and_state_comes_from_the_closed_vocabularies():
    page = (callout(leader_to=(250.0, 300.0))
            + [label("B21: 310UC118", 290.0, 310.0),
               label("B20: 200UC46", 256.0, 340.0, 90.0)]
            + horizontal_member(300.0)
            + vertical_member(250.0)
            + [joint_loop(250.0, 300.0)])
    pdf = build_pdf([page, detail_page(title="200UC60 to 310UC118 (1)")])
    _, resolution = resolve(pdf)
    for row in resolution.rows:
        assert row.termination.kind in module.TERMINATION_KINDS
        assert row.axis_state in module.AXIS_STATES
        assert row.section_support in module.SECTION_SUPPORT
        assert row.revision_state in module.REVISION_STATES
        for member in row.members:
            assert member.axis.state in module.AXIS_STATES
            for attachment in member.labels + member.adjacent_labels:
                assert attachment.state in module.ATTACHMENT_STATES
        assert row.review_required is True
        assert row.human_confirmation is None
        assert row.connection_geometry is None


def test_the_documented_gates_are_the_pinned_values():
    assert module.JOINT_MIN_DIM_PT == 13.0
    assert module.JOINT_MAX_DIM_PT == 21.0
    assert module.JOINT_MIN_AREA_PT2 == 180.0
    assert module.JOINT_MAX_AREA_PT2 == 330.0
    assert module.JOINT_ENDPOINT_BOUNDARY_TOL_PT == 1.5
    assert module.JOINT_CENTRE_RUNNER_UP_MARGIN_PT == 5.0
    assert module.AXIS_MIN_SEPARATION_PT == 3.0
    assert module.AXIS_MAX_SEPARATION_PT == 12.0
    assert module.AXIS_MIN_OVERLAP_PT == 10.0
    assert module.LABEL_AXIS_MAX_PERPENDICULAR_PT == 16.0
    assert module.LABEL_AXIS_MAX_ALONG_PT == 120.0
    assert module.LABEL_AXIS_MAX_ORIENTATION_DELTA_DEGREES == 12.0
    assert module.PASSED_NEAR_MAX_DISTANCE_PT == 10.0


def test_the_module_has_no_database_pipeline_or_a006_imports():
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    roots = {name.split(".")[0] for name in imported}
    for forbidden in ("subprocess", "sqlite3", "psycopg", "psycopg2", "asyncpg",
                      "sqlalchemy", "requests", "httpx", "PIL", "pytesseract",
                      "easyocr", "ocrmypdf", "pdfplumber", "fitz", "pdfminer"):
        assert forbidden not in roots, forbidden
    forbidden_modules = (
        "app.pipeline", "app.main", "app.production", "app.cad_engine.a006",
        "app.cad_engine.a007", "app.cad_engine.fabrication_package",
        "app.cad_engine.project_workflow",
    )
    for name in imported:
        assert not any(name == prefix or name.startswith(prefix + ".")
                       for prefix in forbidden_modules), name
    allowed_app = {
        "app.cad_engine.source_address",
        "app.drawing_reading.callout_resolution",
    }
    assert {name for name in imported if name.startswith("app.")} <= allowed_app
