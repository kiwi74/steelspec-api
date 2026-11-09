"""M1 — OFFLINE CALLOUT RESOLUTION: SYNTHETIC PROOFS.

WHAT THIS PROVES
================
A callout is read from a PDF's own text operators and stroked geometry. A leader endpoint
must reach a unique plan-label box; text proximity alone never binds. The resolver keeps
the five states distinct, preserves every candidate observation, keeps revision differences
visible, never invents a human confirmation, and never turns a detail reference into
connection geometry.

The PDFs built here are hermetic: every operator and every segment is written by this file,
so the expected coordinates and states are computed independently of the module. They are
evidence about the CODE, not about the A-12/A-16 drawings.
"""
from __future__ import annotations

import hashlib
import io
import json

import pytest

from app.drawing_reading import callout_resolution as module

PAGE_SIZE = (700.0, 500.0)


def build_pdf(pages) -> bytes:
    """Build a PDF whose pages carry exactly the text, rectangles and lines given.

    `pages` is a sequence of page operation sequences. A text operation is
    `("text", x, y, string)` in PDF bottom-left coordinates; a rotated text operation is
    `("text_rot", x, y, angle_degrees, string)`; a rectangle is
    `("rect", x0, y0, x1, y1)`; a line is `("line", x0, y0, x1, y1)`; a polygon is
    `("poly", [(x, y), ...], closed=True)`, drawn as explicit edges so the J28 geometry
    reader sees every straight span (it does not read the `h` close operator).

    `("text_runs", x, y, angle, [(dx, dy, string[, font]), ...])` draws each run in its own
    BT/ET object under one shared CTM (one translate/rotate), which is how the CAD-exported
    A-12/A-16 labels are written. `("text_runs_same_bt", ...)` places the same runs in one
    BT/ET object.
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
            elif kind == "text_runs":
                flush()
                _, x, y, angle, runs = operation
                sheet.saveState()
                sheet.translate(x, y)
                if angle:
                    sheet.rotate(angle)
                for run in runs:
                    dx, dy, string = run[:3]
                    font = run[3] if len(run) > 3 else "Helvetica"
                    text_object = sheet.beginText(dx, dy)
                    text_object.setFont(font, 8)
                    text_object.textOut(string)
                    sheet.drawText(text_object)
                sheet.restoreState()
            elif kind == "text_runs_same_bt":
                flush()
                _, x, y, angle, runs = operation
                sheet.saveState()
                sheet.translate(x, y)
                if angle:
                    sheet.rotate(angle)
                text_object = sheet.beginText(0, 0)
                for run in runs:
                    dx, dy, string = run[:3]
                    font = run[3] if len(run) > 3 else "Helvetica"
                    text_object.setTextOrigin(dx, dy)
                    text_object.setFont(font, 8)
                    text_object.textOut(string)
                sheet.drawText(text_object)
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


def identity(sheet, revision, *, document_id="doc-1"):
    return {
        "drawing_id": document_id,
        "drawing_number": sheet,
        "revision": revision,
    }


def callout_page(
    *,
    callout="E-01 A-12",
    sheet="A-12",
    revision="04",
    plan_label="B26: 310UC97",
    plan_box=(245.0, 335.0, 345.0, 355.0),
    leader_endpoint=(245.0, 345.0),
    extra=()):
    """One plan page: callout tag + tag box + plan label + leader."""
    operations = [
        ("text", 60.0, 340.0, callout),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, plan_label),
        ("rect", *plan_box),
        ("line", 120.0, 345.0, leader_endpoint[0], leader_endpoint[1]),
    ]
    operations.extend(extra)
    return operations


def detail_page(
    *,
    detail="E-01",
    title="310UC97 to 310UC158 (3)",
    sheet="A-12",
    revision="04",
    tag=(450.0, 120.0),
    title_position=(480.0, 120.0)):
    return [
        ("text", tag[0], tag[1], detail),
        ("text", title_position[0], title_position[1], title),
    ]


def extract(pdf, identity_map, *, pages=None):
    return module.extract_callout_evidence(
        pdf, page_identity=identity_map, pages=pages)


# ======================================================================================
# 1. Positive textual match.
# ======================================================================================
def test_a_unique_leader_binds_and_a_printed_section_matches():
    pdf = build_pdf([callout_page(), []])
    evidence = extract(pdf, {1: identity("A-12", "04")})
    assert len(evidence.callouts) == 1
    assert len(evidence.plan_members) == 1
    assert len(evidence.detail_titles) == 0  # detail is on page 2

    # Put the detail on page 2, same sheet/revision.
    pdf = build_pdf([callout_page(), detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    assert len(evidence.callouts) == 1
    assert len(evidence.plan_members) == 1
    assert len(evidence.detail_titles) == 1

    resolutions = module.resolve_callouts(evidence)
    assert len(resolutions.rows) == 1
    row = resolutions.rows[0]
    assert row.state == module.STATE_CONFIRMED_TEXTUAL_MATCH
    assert row.plan_member.mark == "B26"
    assert row.plan_member.printed_section == "310UC97"
    assert row.target_detail.printed_title == "310UC97 to 310UC158 (3)"
    # M1.8: the parenthetical is preserved verbatim and uninterpreted on the detail.
    assert row.target_detail.parenthetical_tokens == ("(3)",)
    assert row.target_detail.as_mapping()["parenthetical_tokens"] == ["(3)"]
    assert "makes no claim about them" in (row.review_reason or "")
    assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
    assert any("uninterpreted" in note for note in row.notes)
    assert row.matched_sections == ("310UC97",)
    # A textual match is NEVER a release from review (M1.6 contract).
    assert row.review_required is True
    assert "textual evidence only" in (row.review_reason or "")
    assert "not engineering confirmation" in (row.review_reason or "")
    assert row.human_confirmation is None
    mapping = row.as_mapping()
    assert mapping["state"] == module.STATE_CONFIRMED_TEXTUAL_MATCH
    assert mapping["review_required"] is True
    assert mapping["human_confirmation"] is None
    assert "engineering confirmation" in mapping["review_reason"]
    assert row.connection_geometry is None
    assert any("not connection geometry" in note for note in row.notes)
    assert resolutions.conflicting is False


def test_source_provenance_is_carried_from_the_pdf_and_page_identity():
    pdf = build_pdf([callout_page(), detail_page()])
    identities = {1: identity("A-12", "04"), 2: identity("A-12", "04")}
    evidence = extract(pdf, identities)
    assert evidence.source_pdf_sha256 == hashlib.sha256(pdf).hexdigest()
    callout = evidence.callouts[0]
    assert callout.source_address.drawing_number == "A-12"
    assert callout.source_address.revision == "04"
    assert callout.source_address.page_number == 1
    assert callout.source_address.document_sha256 == evidence.source_pdf_sha256
    assert callout.target_sheet == "A-12"
    assert callout.target_detail == "E-01"
    plan = evidence.plan_members[0]
    assert plan.source_address.page_number == 1
    assert plan.evidence_text == "B26: 310UC97"
    detail = evidence.detail_titles[0]
    assert detail.source_address.page_number == 2
    assert detail.target_sheet == "A-12"
    assert detail.sections == ("310UC97", "310UC158")


# ======================================================================================
# 2. Section mismatch.
# ======================================================================================
def test_a_printed_section_absent_from_the_detail_is_a_mismatch():
    pdf = build_pdf([callout_page(plan_label="B26: 200UC46"), detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_SECTION_MISMATCH
    assert row.plan_member.printed_section == "200UC46"
    assert row.target_detail.sections == ("310UC97", "310UC158")
    assert row.matched_sections == ()
    assert row.review_required is True
    assert row.human_confirmation is None


# ======================================================================================
# 3. Leader ambiguity, absence and truncation.
# ======================================================================================
def test_two_plan_labels_at_the_endpoint_are_ambiguous_and_both_are_retained():
    operations = callout_page(
        leader_endpoint=(245.0, 360.0),
        extra=[
            ("text", 250.0, 370.0, "B27: 310UC158"),
            ("rect", 245.0, 365.0, 345.0, 385.0),
        ],
    )
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert len(row.candidate_plan_members) == 2
    assert {member.mark for member in row.candidate_plan_members} == {"B26", "B27"}
    assert row.review_required is True


def test_an_absent_leader_cannot_bind_even_when_the_label_is_nearby():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.source == "TAG_BOX_NO_LEADER"
    assert callout.leader.endpoint is None
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert row.candidate_plan_members == ()
    assert row.review_required is True


def test_a_truncated_leader_has_no_endpoint_and_never_binds():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 345.0, 300.0, 345.0),
        ("line", 300.0, 345.0, 500.0, 345.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.truncated is True
    assert callout.leader.endpoint is None
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert row.review_required is True


def test_text_proximity_alone_does_not_bind():
    """The label is near the tag, but the leader points away from it."""
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 130.0, 340.0, "B26: 310UC97"),
        ("rect", 125.0, 335.0, 225.0, 355.0),
        ("line", 120.0, 345.0, 500.0, 450.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None


# ======================================================================================
# 4. Missing target, revision mismatch and insufficient section evidence.
# ======================================================================================
def test_a_callout_to_an_absent_detail_is_missing_target():
    pdf = build_pdf([callout_page(callout="E-99 A-12"), detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_MISSING_TARGET
    assert row.target_detail is None
    assert row.review_required is True
    assert row.human_confirmation is None


def test_a_revision_difference_is_insufficient_evidence_not_a_match():
    pdf = build_pdf([
        callout_page(sheet="A-12", revision="04"),
        detail_page(sheet="A-12", revision="05"),
    ])
    evidence = extract(pdf, {
        1: identity("A-12", "04"), 2: identity("A-12", "05")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_INSUFFICIENT_IMAGE_EVIDENCE
    assert "different revisions" in (row.review_reason or "")
    assert row.review_required is True


def test_a_detail_title_with_no_section_is_insufficient_evidence():
    pdf = build_pdf([
        callout_page(),
        [("text", 450.0, 120.0, "E-01"), ("text", 480.0, 120.0, "SEATING")],
    ])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    assert evidence.detail_titles[0].sections == ()
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_INSUFFICIENT_IMAGE_EVIDENCE
    assert "no section designation" in (row.review_reason or "")
    assert row.review_required is True


# ======================================================================================
# 5. Conflict preservation.
# ======================================================================================
def test_two_callouts_for_one_member_with_different_outcomes_are_both_retained():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 60.0, 280.0, "E-02 A-12"),
        ("rect", 55.0, 275.0, 120.0, 295.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 345.0, 245.0, 345.0),
        ("line", 120.0, 285.0, 245.0, 340.0),
        ("text", 450.0, 120.0, "E-01"),
        ("text", 480.0, 120.0, "310UC97 to 310UC158 (3)"),
        ("text", 450.0, 80.0, "E-02"),
        ("text", 480.0, 80.0, "200UC46 to 250UC73 (1)"),
    ]
    pdf = build_pdf([operations])
    evidence = extract(pdf, {1: identity("A-12", "04")})
    resolutions = module.resolve_callouts(evidence)
    assert len(resolutions.rows) == 2
    states = {row.state for row in resolutions.rows}
    assert states == {
        module.STATE_CONFIRMED_TEXTUAL_MATCH, module.STATE_SECTION_MISMATCH}
    assert all(row.plan_member is not None for row in resolutions.rows)
    assert {row.plan_member.mark for row in resolutions.rows} == {"B26"}
    assert resolutions.conflicting is True
    # Neither outcome replaced the other.
    assert len(resolutions.rows) == 2


# ======================================================================================
# 5b. M1.5 — split plan-label recovery.
# ======================================================================================
def plan_members(pdf):
    return module.extract_callout_evidence(pdf).plan_members


def test_a_rotated_split_label_is_one_observation_with_merged_evidence():
    """The A-12/A-16 shape: mark and section are separate text objects, one CTM."""
    page = [("text_runs", 250.0, 300.0, 90.0,
             [(0.0, 0.0, "B18:"), (-11.8, -8.6, "310 UC 158")])]
    members = [item for item in plan_members(build_pdf([page]))
               if item.mark == "B18"]
    assert len(members) == 1
    member = members[0]
    assert member.mark == "B18"  # the colon is part of the printed mark, not the mark
    assert member.printed_section == "310 UC 158"
    assert member.section_norm == "310UC158"
    assert member.recovered_text_run == "B18: 310 UC 158"
    assert member.evidence_text == "B18: 310 UC 158"
    assert member.orientation_degrees == 90.0
    assert member.label_region.source == "MERGED_TEXT"
    assert len(member.supporting_text_runs) == 1
    support = member.supporting_text_runs[0]
    assert support.text == "310 UC 158"
    assert support.ctm == member.ctm
    assert support.font_resource == member.font_resource
    assert support.text_op_index - member.text_op_index == 1
    assert support.text_object_index - member.text_object_index == 1
    assert member.label_region.contains(
        (member.annotation_x, PAGE_SIZE[1] - member.annotation_y))
    assert member.label_region.contains((support.x, support.y))
    assert member.legacy_text_run is not None
    assert "B18" in member.legacy_text_run
    assert "310 UC 158" in member.legacy_text_run


def test_a_below_left_split_label_is_recovered():
    """A two-line horizontal label: the section is below and left of the mark."""
    page = [("text_runs", 250.0, 300.0, 0.0,
             [(0.0, 0.0, "B20:"), (-7.7, -8.4, "200UC46")])]
    members = [item for item in plan_members(build_pdf([page]))
               if item.mark == "B20"]
    assert len(members) == 1
    member = members[0]
    assert member.recovered_text_run == "B20: 200UC46"
    assert member.label_region.source == "MERGED_TEXT"
    assert len(member.supporting_text_runs) == 1
    support = member.supporting_text_runs[0]
    assert member.label_region.contains((support.x, support.y))


def test_a_split_label_within_one_text_object_is_recovered():
    page = [("text_runs_same_bt", 250.0, 300.0, 0.0,
             [(0.0, 0.0, "B2:"), (15.0, 0.0, "200UC46")])]
    members = [item for item in plan_members(build_pdf([page]))
               if item.mark == "B2"]
    assert len(members) == 1
    member = members[0]
    assert member.recovered_text_run == "B2: 200UC46"
    assert member.supporting_text_runs[0].text_object_index \
        == member.text_object_index


def test_duplicate_split_labels_are_both_retained():
    page = [
        ("text_runs", 250.0, 300.0, 0.0,
         [(0.0, 0.0, "B2:"), (-7.7, -8.4, "200UC46")]),
        ("text_runs", 250.0, 340.0, 0.0,
         [(0.0, 0.0, "B2:"), (-7.7, -8.4, "200UC46")]),
    ]
    members = [item for item in plan_members(build_pdf([page]))
               if item.mark == "B2"]
    assert len(members) == 2
    assert len({item.annotation_y for item in members}) == 2
    assert len({item.evidence_id for item in members}) == 2
    assert all(item.label_region.source == "MERGED_TEXT" for item in members)


def test_a_split_label_with_different_ctms_is_not_merged():
    """Proximity with different insertion transforms is not one printed label."""
    page = [
        ("text_runs", 250.0, 300.0, 0.0, [(0.0, 0.0, "B20:")]),
        ("text_runs", 257.7, 291.6, 0.0, [(0.0, 0.0, "200UC46")]),
    ]
    assert [item for item in plan_members(build_pdf([page]))
            if item.mark == "B20"] == []


def test_a_split_label_with_different_fonts_is_not_merged():
    page = [("text_runs", 250.0, 300.0, 0.0,
             [(0.0, 0.0, "B2:", "Helvetica"),
              (15.0, 0.0, "200UC46", "Times-Roman")])]
    assert [item for item in plan_members(build_pdf([page]))
            if item.mark == "B2"] == []


def test_nearby_runs_that_are_not_one_label_are_not_merged():
    """Too far, no section token, or more than one section token: never a merge."""
    page = [
        ("text_runs", 250.0, 300.0, 0.0,
         [(0.0, 0.0, "B2:"), (40.0, 0.0, "200UC46")]),
        ("text_runs", 250.0, 350.0, 0.0,
         [(0.0, 0.0, "B3:"), (15.0, 0.0, "to suit")]),
        ("text_runs", 250.0, 400.0, 0.0,
         [(0.0, 0.0, "B4:"), (15.0, 0.0, "200UC46 310UC158")]),
    ]
    members = plan_members(build_pdf([page]))
    assert not members


def test_two_plausible_sections_leave_the_mark_unmerged():
    """Ambiguous ordering is not resolved by choosing the nearest section.

    One section text object precedes the mark and one follows it; both are adjacent
    text-showing runs and both pass the geometry gates, so neither may win.
    """
    page = [("text_runs", 250.0, 300.0, 0.0,
             [(-11.8, -8.6, "200UC46"),
              (0.0, 0.0, "B2:"),
              (-11.8, 8.6, "310UC158")])]
    assert [item for item in plan_members(build_pdf([page]))
            if item.mark == "B2"] == []


def test_a_full_label_is_still_direct_and_carries_no_supporting_run():
    page = [("text", 250.0, 300.0, "B6: 200UB22")]
    members = plan_members(build_pdf([page]))
    assert len(members) == 1
    assert members[0].mark == "B6"
    assert members[0].supporting_text_runs == ()
    assert members[0].label_region.source != "MERGED_TEXT"


# ======================================================================================
# 6. Grammar, determinism and the detail-reference boundary.
# ======================================================================================
def test_callout_tag_grammar_is_separate_and_hyphenated_ids_are_parsed():
    tag = module.parse_callout_tag("E-01 A-12")
    assert tag is not None
    assert tag.detail_identifier == "E-01"
    assert tag.target_sheet == "A-12"
    assert tag.ambiguous is False

    detail_only = module.parse_callout_tag("E-08")
    assert detail_only.detail_identifier == "E-08"
    assert detail_only.target_sheet is None

    sheet_only = module.parse_callout_tag("A-16")
    assert sheet_only.detail_identifier is None
    assert sheet_only.target_sheet == "A-16"

    ambiguous = module.parse_callout_tag("E-01 E-02 A-12")
    assert ambiguous.ambiguous is True


def test_detail_title_parser_keeps_sections_and_rejects_plan_labels():
    assert module.parse_detail_title("310UC97 to 310UC158 (3)") == (
        "310UC97 to 310UC158 (3)", ("310UC97", "310UC158"))
    assert module.parse_detail_title("310UC158 Seating") == (
        "310UC158 Seating", ("310UC158",))
    assert module.parse_detail_title("SEATING") == ("SEATING", ())
    assert module.parse_detail_title("B26: 310UC97") is None
    assert module.parse_detail_title("310UC97") is None


def test_output_is_deterministic_and_independent_of_repeated_reads():
    pdf = build_pdf([callout_page(), detail_page()])
    identities = {1: identity("A-12", "04"), 2: identity("A-12", "04")}
    first = extract(pdf, identities)
    second = extract(pdf, identities)
    assert json.dumps(first.as_mapping(), sort_keys=True) == json.dumps(
        second.as_mapping(), sort_keys=True)
    first_resolution = module.resolve_callouts(first)
    second_resolution = module.resolve_callouts(second)
    assert json.dumps(first_resolution.as_mapping(), sort_keys=True) == json.dumps(
        second_resolution.as_mapping(), sort_keys=True)


def test_a_detail_reference_never_becomes_connection_geometry():
    pdf = build_pdf([callout_page(), detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.connection_geometry is None
    assert row.as_mapping()["connection_geometry"] is None
    assert any("not connection geometry" in note for note in row.notes)


def test_every_uncertain_state_requires_review_and_no_confirmation():
    cases = [
        callout_page(plan_label="B26: 200UC46"),  # mismatch
        callout_page(callout="E-99 A-12"),        # missing target
        callout_page(leader_endpoint=(245.0, 360.0)),  # often ambiguous
    ]
    for operations in cases:
        pdf = build_pdf([operations, detail_page()])
        evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
        for row in module.resolve_callouts(evidence).rows:
            if row.state != module.STATE_CONFIRMED_TEXTUAL_MATCH:
                assert row.review_required is True
                assert row.human_confirmation is None


# ======================================================================================
# 7. M1.2 — polygon loops, unique exits, simple branches and label-region gates.
# ======================================================================================
def test_the_binding_gates_are_the_documented_strict_values():
    """The cap is 10 pt, the runner-up margin 5 pt and the direction limit 25 deg."""
    assert module.LABEL_REGION_MAX_DISTANCE_PT == 10.0
    assert module.LABEL_REGION_RUNNER_UP_MARGIN_PT == 5.0
    assert module.LABEL_REGION_RUNNER_UP_MARGIN_PT > 2.0
    assert module.LEADER_DIRECTION_MAX_DEGREES == 25.0
    assert module.BINDING_SNAP_PT != module.LABEL_REGION_MAX_DISTANCE_PT


def test_a_polygon_loop_with_one_exit_binds_through_the_plan_label_region():
    """A non-rectangular tag loop is detected; its single exit reaches B26."""
    operations = [
        ("text", 72.0, 322.0, "E-01 A-12"),
        ("poly", [(60.0, 330.0), (60.0, 315.0), (75.0, 305.0), (95.0, 305.0),
                  (110.0, 315.0), (110.0, 330.0), (95.0, 340.0), (82.0, 340.0)]),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 110.0, 315.0, 245.0, 345.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.loop_detected is True
    assert callout.leader.loop_source == "POLYGON_LOOP"
    assert len(callout.leader.loop_vertices) >= 8
    assert callout.leader.exit_count == 1
    assert callout.leader.branch_simple is True
    assert callout.leader.endpoint == (245.0, 345.0)
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_CONFIRMED_TEXTUAL_MATCH
    assert row.plan_member.mark == "B26"


def test_an_open_malformed_loop_is_not_a_loop_and_never_binds():
    """Three drawn sides are not a closed loop; no binding is attempted."""
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("poly", [(55.0, 335.0), (120.0, 335.0), (120.0, 355.0)], False),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 355.0, 245.0, 350.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.loop_detected is False
    assert callout.leader.source == "NO_LOOP"
    assert callout.leader.endpoint is None
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert "no unique callout loop" in (row.review_reason or "")


def test_two_external_exits_from_the_loop_are_ambiguous():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 345.0, 245.0, 345.0),
        ("line", 87.5, 355.0, 87.5, 450.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.loop_detected is True
    assert callout.leader.exit_count == 2
    assert callout.leader.ambiguous is True
    assert callout.leader.endpoint is None
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert "leader exit is not unique" in (row.review_reason or "")


def test_a_forking_leader_is_not_a_simple_bounded_branch():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 345.0, 200.0, 345.0),
        ("line", 200.0, 345.0, 280.0, 345.0),
        ("line", 200.0, 345.0, 280.0, 400.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.exit_count == 1
    assert callout.leader.branch_simple is False
    assert callout.leader.endpoint is None
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert "forks" in (row.review_reason or "")


def test_a_rotated_plan_label_uses_its_own_orientation_aware_region():
    """A 90-degree label is a vertical region; the endpoint is inside it, not text-near."""
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("line", 120.0, 345.0, 247.0, 380.0),
        ("text_rot", 250.0, 335.0, 90.0, "B26: 310UC97"),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    member = evidence.plan_members[0]
    assert member.orientation_degrees == 90.0
    assert member.label_region.orientation_degrees == 90.0
    assert member.label_region.source == "ORIENTED_TEXT"
    assert member.label_region.contains((247.0, 380.0)) is True
    assert member.label_region.distance((247.0, 380.0)) == 0.0
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_CONFIRMED_TEXTUAL_MATCH
    assert row.plan_member.mark == "B26"


def test_a_nearby_unrelated_label_inside_the_cap_blocks_a_unique_choice():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("text", 250.0, 361.0, "B27: 310UC158"),
        ("rect", 245.0, 356.0, 345.0, 376.0),
        ("line", 120.0, 345.0, 245.0, 353.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert len(row.candidate_plan_members) == 2
    assert {member.mark for member in row.candidate_plan_members} == {"B26", "B27"}
    assert "required margin" in (row.review_reason or "")


def test_duplicate_label_regions_are_ambiguous_and_both_are_retained():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("text", 252.0, 340.0, "B26: 310UC97"),
        ("line", 120.0, 345.0, 245.0, 345.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert len(row.candidate_plan_members) == 2
    assert {member.mark for member in row.candidate_plan_members} == {"B26"}
    assert row.human_confirmation is None


def test_an_endpoint_beyond_the_ten_point_cap_does_not_bind():
    """12 pt away is outside the strict cap; the former ~20 pt tolerance is not used."""
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("line", 120.0, 345.0, 233.0, 345.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert row.candidate_plan_members == ()
    assert "within 10.0 pt" in (row.review_reason or "")


def test_a_leader_that_points_away_from_the_label_is_refused():
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 205.0, 340.0, "B26: 310UC97"),
        ("rect", 200.0, 335.0, 300.0, 355.0),
        ("line", 120.0, 345.0, 230.0, 400.0),
        ("line", 230.0, 400.0, 200.0, 345.0),
    ]
    pdf = build_pdf([operations, detail_page()])
    evidence = extract(pdf, {1: identity("A-12", "04"), 2: identity("A-12", "04")})
    callout = evidence.callouts[0]
    assert callout.leader.endpoint == (200.0, 345.0)
    row = module.resolve_callouts(evidence).rows[0]
    assert row.state == module.STATE_AMBIGUOUS_LEADER
    assert row.plan_member is None
    assert "does not point" in (row.review_reason or "")


def test_the_distance_cap_cannot_be_widened_by_a_caller():
    """A 20 pt request is clamped: the 12 pt label is not admitted, the 0 pt one is."""
    operations = [
        ("text", 60.0, 340.0, "E-01 A-12"),
        ("rect", 55.0, 335.0, 120.0, 355.0),
        ("text", 250.0, 340.0, "B26: 310UC97"),
        ("rect", 245.0, 335.0, 345.0, 355.0),
        ("text", 230.0, 340.0, "B27: 310UC158"),
        ("rect", 225.0, 335.0, 325.0, 355.0),
        ("line", 120.0, 345.0, 233.0, 345.0),
    ]
    pdf = build_pdf([operations])
    evidence = extract(pdf, {1: identity("A-12", "04")})
    callout = evidence.callouts[0]
    # 233 is inside B27's box and 12 pt from B26's left edge.
    assert [member.mark for member in module.bind_callout_to_plan_member(
        callout, evidence.plan_members)] == ["B27"]
    assert module.bind_callout_to_plan_member(
        callout, evidence.plan_members, max_distance_pt=20.0) == \
        module.bind_callout_to_plan_member(callout, evidence.plan_members)
    # A tighter cap is honoured: B27 is at distance 0, B26 is not admitted.
    assert [member.mark for member in module.bind_callout_to_plan_member(
        callout, evidence.plan_members, max_distance_pt=0.0)] == ["B27"]


def test_build_detail_index_keeps_every_target():
    detail = module.DetailTitleObservation(
        evidence_id="d1",
        source_address=module.SourceAddress(
            drawing_number="A-12", revision="04", page_number=1),
        target_sheet="A-12",
        detail_identifier="E-01",
        printed_title="310UC97 to 310UC158 (3)",
        sections=("310UC97", "310UC158"),
        annotation_x=480.0,
        annotation_y=380.0,
        evidence_text="310UC97 to 310UC158 (3)",
        parenthetical_tokens=("(3)",),
    )
    index = module.build_detail_index((detail,))
    assert index[("A-12", "E-01")] == (detail,)
    assert detail.parenthetical_tokens == ("(3)",)
