"""M1.3 — A-12/A-16 JOINT/MEMBER ASSOCIATION VALIDATION.

The PDF is a different project. It is loaded from its external path and is never copied into
a Sarsfield artifact, registered as a source, or used to change a Sarsfield result.

WHAT THE REAL RUN FOUND
=======================
Before M1.5, M1.2 established the callout loops and leader endpoints but produced zero
confirmed textual matches, because this drawing family terminates a leader at a DRAWN JOINT
LOOP rather than at a plan-label region. (M1.5 later recovered the split plan labels; see the
note at the end.)
M1.3 reads that layer:

  * page 1 has 29 joint-shaped loops and page 2 has 36 (geometry-only census);
  * 3 loops per page contain readable text and are rejected, leaving 26 + 33 accepted joint
    markers, every one a 14-segment, 16.5-17.0 pt, 247.8-260.9 pt^2, text-free loop;
  * 46 callout tag bubbles (25.5 pt, area ~585, containing E-xx/A-xx text) are rejected as
    bubbles and never classified as joints;
  * the four observed joint centres are recovered within 0.2 pt:
        E-04 (1465.6, 1020.1)   E-06 (1153.7, 957.5)
        E-23 (1604.3, 851.2)    E-22 (1645.4, 1333.6)

The four named evidence cases behave as observed:

  * E-04 -> B23 310UC97 (H) and B24 310UC137 (V); the leader CROSSES the B24 label but the
    terminal is the joint loop; the section sets match exactly (candidate only).
  * E-06 -> B20 200UC46 (H); the vertical axis has no attached label; the detail
    "UC to Block Seating" states no section -> NO_SECTION_EVIDENCE.
  * E-23 -> B20 200UC46 (V) and B21 310UC118 (H); the nearest label (B20) is NOT the
    section-bearing member; the detail set is partially supported and the cited revisions
    differ (A-12 rev 04 vs A-16 rev 05) -> PARTIAL + MISMATCH.
  * E-22 -> B6 200UB22 (H) and B7 310UC137 (V); the section sets match exactly, and the
    association is still a CANDIDATE, never an engineering confirmation.

Every row keeps `review_required=True`, `human_confirmation=None` and
`connection_geometry=None`.

M1.5 NOTE (test-only expectation update)
========================================
M1.5 repaired M1.2's split plan-label recovery. Twelve visible labels that were previously
absent from `PlanMemberObservation` are now recovered, so the pinned counts below changed.
The M1.3 rules, thresholds and axis/label gates are unchanged.

  * Section support is now 21 EXACT_SET / 6 PARTIAL / 33 UNSUPPORTED / 9
    NO_SECTION_EVIDENCE (was 13 / 4 / 43 / 9).
  * Termination is now 43 JOINT_TERMINAL / 1 LABEL_PASSED_NEAR / 25 NO_TERMINAL
    (was 43 / 0 / 1 MEMBER_EDGE_TERMINAL / 25). The former member-edge row is now a
    passed-near label row because a recovered label is within the proximity cap.
  * E-25 is now PARTIAL, not EXACT_SET: its V axis receives the recovered B18: 310 UC 158
    and B2: 200UC46 labels, so the incomplete single-label match is no longer presented as
    complete.
  * E-26 rows gain EXACT_SET where a recovered B2: 200UC46 label attaches; E-07 remains
    PARTIAL because the recovered B20 label does not overlap its V-axis span and the
    `125x9 SHS` text is not a mark:section label.
  * The M1.2 resolution now yields 2 confirmed / 57 ambiguous / 10 missing-target rows
    (was 0 / 59 / 10). The two confirmed rows are textual matches only.

M1.6 NOTE (association-completeness safeguards)
===============================================
M1.6 changed three classifications on this real set, without changing any geometric gate:

  * Section support is now 10 EXACT_SET / 6 PARTIAL / 11 INCOMPLETE_EVIDENCE / 33
    UNSUPPORTED / 9 NO_SECTION_EVIDENCE (was 21 / 6 / - / 33 / 9).
  * The eight E-26 rows whose detail is `200UC46 to Block Connection (1)` are
    INCOMPLETE_EVIDENCE: that detail is a one-sided block/interface connection, so a steel
    section match identifies only the steel side.
  * E-17 at (1683.14, 224.23) is INCOMPLETE_EVIDENCE: its three parallel H edges are one
    ambiguous multi-line profile, so the three former "member axes" are not three members.
  * E-19 at (1368.36, 690.05) is INCOMPLETE_EVIDENCE: the detail states two 200UC46
    occurrences and one distinct label was observed; the sets agree only after deduplication.
  * No row is still MULTIPLE_PAIRS on this set: every former multi-cluster axis resolves to
    one AMBIGUOUS_PROFILE group (10 rows) or one clear group.
  * Every M1.2 row, including the two CONFIRMED_TEXTUAL_MATCH rows, is review-required.

M1.8 NOTE (section-status contract clarification)
================================================
  * Parenthetical detail tokens are preserved verbatim (`(1)`/`(3)`) and are NEVER
    interpreted. EXACT_SET compares printed section occurrences only and makes no claim
    about them; `parenthetical_tokens_interpreted` is always False.
  * Section support is now 10 EXACT / 6 PARTIAL / 11 INCOMPLETE / 7 UNSUPPORTED /
    9 NO_SECTION / 26 NOT_EVALUATED. The 26 non-joint rows are NOT_EVALUATED, not
    UNSUPPORTED; UNSUPPORTED now means the comparison ran and found no support.
  * Every INCOMPLETE_EVIDENCE reason lists every detected concurrent cause.

M1.10 NOTE (target-detail status semantics correction)
======================================================
  * A joint-terminal row whose target detail cannot be resolved is NO_TARGET_DETAIL, not
    UNSUPPORTED: the section comparison never ran, so it is not an evaluated negative.
  * Six rows are NO_TARGET_DETAIL (E-30, E-31, E-29 at two addresses, E-28, and E-06c,
    whose named detail is not on the sheet). The ONE remaining UNSUPPORTED row is E-08 on
    page 2, where the detail was resolved and the comparison actually ran.
  * No EXACT_SET, PARTIAL or INCOMPLETE_EVIDENCE classification changed.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

import pytest

from app.drawing_reading import callout_resolution as callout
from app.drawing_reading import joint_association as module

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

OBSERVED_JOINTS = {
    ("E-04", 1): (1465.6, 1020.1),
    ("E-06", 1): (1153.7, 957.5),
    ("E-23", 1): (1604.3, 851.2),
    ("E-22", 2): (1645.4, 1333.6),
}


@pytest.fixture(scope="module")
def evidence():
    return module.extract_joint_evidence(A12_A16, page_identity=IDENTITY)


@pytest.fixture(scope="module")
def resolution(evidence):
    return module.resolve_joint_associations(evidence, pdf=A12_A16)


def row_for(resolution, identifier, page, annotation_x):
    rows = [
        row for row in resolution.rows
        if row.termination.callout.callout_identifier == identifier
        and row.termination.callout.source_address.page_number == page
        and row.termination.callout.annotation_x == pytest.approx(annotation_x, abs=0.01)
    ]
    assert len(rows) == 1, [
        (row.termination.callout.callout_identifier,
         row.termination.callout.source_address.page_number,
         row.termination.callout.annotation_x)
        for row in resolution.rows
    ]
    return rows[0]


def attached(member) -> list[tuple[str, str]]:
    return [(item.label.mark, item.label.printed_section) for item in member.labels]


# ======================================================================================
# Hash, census and the four observed joint centres.
# ======================================================================================
@needs_pdf
def test_the_exact_pdf_is_the_one_validated():
    assert hashlib.sha256(A12_A16.read_bytes()).hexdigest() == A12_A16_SHA256


@needs_pdf
def test_the_joint_census_is_the_measured_one(evidence):
    # Geometry-only census: every closed 13-21 pt loop before the no-text gate.
    assert dict(evidence.joint_shaped_count_by_page) == {1: 29, 2: 36}
    # The no-text gate removes exactly three text-bearing loops per page.
    text_inside = [item for item in evidence.rejected_candidates
                   if item.reason == "TEXT_INSIDE"]
    assert len(text_inside) == 6
    assert {item.source_address.page_number for item in text_inside} == {1, 2}
    assert all(item.text_runs_inside for item in text_inside)
    # A text-bearing member marker is retained as a rejection, not silently dropped.
    assert any("B12*" in item.text_runs_inside for item in text_inside)
    # Accepted markers: 26 on page 1, 33 on page 2.
    assert len(evidence.joint_markers) == 59
    assert sum(1 for item in evidence.joint_markers
               if item.source_address.page_number == 1) == 26
    assert sum(1 for item in evidence.joint_markers
               if item.source_address.page_number == 2) == 33
    for marker in evidence.joint_markers:
        assert marker.drawn_segment_count == 14
        assert 13.0 <= marker.bounding_box[2] - marker.bounding_box[0] <= 21.0
        assert 13.0 <= marker.bounding_box[3] - marker.bounding_box[1] <= 21.0
        assert 180.0 <= marker.area_pt2 <= 330.0
        assert marker.text_runs_inside == ()
        assert marker.drawn_widths == (0.25,)
        assert marker.evidence_id.startswith(
            f"joint:{marker.source_address.page_number}:")


@needs_pdf
def test_all_four_observed_joint_centres_are_recovered_within_half_a_point(evidence):
    for (identifier, page), observed in OBSERVED_JOINTS.items():
        candidates = [marker for marker in evidence.joint_markers
                      if marker.source_address.page_number == page]
        nearest = min(
            candidates,
            key=lambda marker: (marker.centre[0] - observed[0]) ** 2
            + (marker.centre[1] - observed[1]) ** 2)
        distance = ((nearest.centre[0] - observed[0]) ** 2
                    + (nearest.centre[1] - observed[1]) ** 2) ** 0.5
        assert distance <= 0.5, (identifier, nearest.centre, observed, distance)
        assert nearest.drawn_segment_count == 14
        assert nearest.text_runs_inside == ()


@needs_pdf
def test_callout_tag_bubbles_are_never_classified_as_joint_loops(evidence):
    bubbles = [item for item in evidence.rejected_candidates
               if item.reason == "CALLOUT_TAG_BUBBLE"]
    assert len(bubbles) == 46
    token = re.compile(r"[A-Z]{1,3}-\d{2,3}")
    for bubble in bubbles:
        width = bubble.bounding_box[2] - bubble.bounding_box[0]
        height = bubble.bounding_box[3] - bubble.bounding_box[1]
        assert 23.0 <= width <= 28.0
        assert 23.0 <= height <= 28.0
        assert bubble.text_runs_inside
        assert any(token.fullmatch(value.strip())
                   for value in bubble.text_runs_inside), bubble.text_runs_inside
    for marker in evidence.joint_markers:
        width = marker.bounding_box[2] - marker.bounding_box[0]
        height = marker.bounding_box[3] - marker.bounding_box[1]
        assert width < 23.0 or height < 23.0
        assert marker.text_runs_inside == ()


# ======================================================================================
# E-04: a crossed label is recorded, but the joint loop is the terminal.
# ======================================================================================
@needs_pdf
def test_e04_crossed_b24_is_not_the_terminal_and_the_joint_is(resolution):
    row = row_for(resolution, "E-04", 1, 1497.17)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint is not None
    centre = row.termination.joint.centre
    assert centre[0] == pytest.approx(1465.6, abs=0.5)
    assert centre[1] == pytest.approx(1020.1, abs=0.5)
    assert row.termination.joint_boundary_distance_pt == pytest.approx(1.16, abs=0.05)
    # The final stroke crosses B24's oriented region; B24 is recorded and not the terminal.
    assert [item.mark for item in row.termination.crossed_labels] == ["B24"]
    assert "B24" in [item.mark for item in row.termination.passed_near_labels]
    assert row.termination.joint.text_runs_inside == ()
    # The association proceeds through the joint's axes and labels, not the crossed text.
    horizontal = [member for member in row.members
                  if member.axis.orientation == "H"][0]
    vertical = [member for member in row.members
                if member.axis.orientation == "V"][0]
    assert horizontal.axis.midline == pytest.approx(1020.95, abs=0.05)
    assert attached(horizontal) == [("B23", "310UC97")]
    assert vertical.axis.midline == pytest.approx(1468.13, abs=0.05)
    assert attached(vertical) == [("B24", "310UC137")]
    assert row.axis_state == module.AXIS_CLEAR_PAIR
    assert row.section_support == module.SECTION_EXACT_SET
    assert set(row.matched_member_sections) == {"310UC97", "310UC137"}
    assert row.unmatched_detail_sections == ()
    assert row.revision_state == module.REVISION_SAME
    # Candidate only.
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None
    assert "textual evidence only" in (row.review_reason or "")
    assert "not engineering confirmation" in (row.review_reason or "")
    assert "confirmed" not in row.as_mapping()
    # The crossed label is not bound as a second terminal or a single winner.
    assert row.termination.joint is row.joint


# ======================================================================================
# E-06: no section evidence; the vertical axis has no attached label.
# ======================================================================================
@needs_pdf
def test_e06_preserves_no_section_evidence(resolution):
    row = row_for(resolution, "E-06", 1, 1183.29)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint.centre[0] == pytest.approx(1153.7, abs=0.5)
    assert row.termination.joint.centre[1] == pytest.approx(957.5, abs=0.5)
    assert row.termination.joint_boundary_distance_pt == pytest.approx(0.98, abs=0.05)
    horizontal = [member for member in row.members
                  if member.axis.orientation == "H"][0]
    vertical = [member for member in row.members
                if member.axis.orientation == "V"][0]
    assert horizontal.axis.midline == pytest.approx(957.45, abs=0.05)
    assert attached(horizontal) == [("B20", "200UC46")]
    assert vertical.axis.midline == pytest.approx(1154.13, abs=0.05)
    assert vertical.labels == ()
    assert any("no plan label satisfies" in item
               for item in vertical.uncertainties)
    assert row.target_detail.sections == ()
    assert row.target_detail.printed_title == "UC to Block Seating"
    assert row.section_support == module.SECTION_NO_SECTION_EVIDENCE
    assert row.matched_member_sections == ()
    assert row.revision_state == module.REVISION_SAME
    assert "no section designation" in (row.review_reason or "")
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None


# ======================================================================================
# E-23: nearest-label trap, partial section support and revision mismatch.
# ======================================================================================
@needs_pdf
def test_e23_nearest_label_is_not_the_section_bearing_member(resolution):
    row = row_for(resolution, "E-23", 1, 1552.31)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint.centre[0] == pytest.approx(1604.3, abs=0.5)
    assert row.termination.joint.centre[1] == pytest.approx(851.2, abs=0.5)
    assert row.termination.joint_boundary_distance_pt == pytest.approx(0.91, abs=0.05)
    # B20 is the nearest label to the endpoint (and is passed near), but it is the
    # UNSUPPORTED section; B21 is attached to the other axis and carries the match.
    assert row.termination.passed_near_labels
    assert row.termination.passed_near_labels[0].mark == "B20"
    vertical = [member for member in row.members
                if member.axis.orientation == "V"][0]
    horizontal = [member for member in row.members
                  if member.axis.orientation == "H"][0]
    assert vertical.axis.midline == pytest.approx(1604.42, abs=0.05)
    assert attached(vertical) == [("B20", "200UC46")]
    assert horizontal.axis.midline == pytest.approx(850.03, abs=0.05)
    assert attached(horizontal) == [("B21", "310UC118")]
    assert row.target_detail.sections == ("200UC60", "310UC118")
    assert row.section_support == module.SECTION_PARTIAL
    assert row.matched_member_sections == ("310UC118",)
    assert row.unsupported_member_sections == ("200UC46",)
    assert row.unmatched_detail_sections == ("200UC60",)
    # A-12 rev 04 plan/callout versus the A-16 rev 05 detail.
    assert row.revision_state == module.REVISION_MISMATCH
    assert row.revisions == ("04", "05")
    assert "partly match" in (row.review_reason or "")
    assert "different revisions" in (row.review_reason or "")
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None


# ======================================================================================
# E-22: an exact set match is still a candidate association.
# ======================================================================================
@needs_pdf
def test_e22_exact_set_match_remains_a_candidate_association(resolution):
    row = row_for(resolution, "E-22", 2, 1664.03)
    assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
    assert row.termination.joint.centre[0] == pytest.approx(1645.4, abs=0.5)
    assert row.termination.joint.centre[1] == pytest.approx(1333.6, abs=0.5)
    assert row.termination.joint_boundary_distance_pt == pytest.approx(0.01, abs=0.02)
    horizontal = [member for member in row.members
                  if member.axis.orientation == "H"][0]
    vertical = [member for member in row.members
                if member.axis.orientation == "V"][0]
    # The near-coincident H pair is collapsed to its greater-overlap representative; the
    # discarded pair is retained in provenance.
    assert horizontal.axis.midline == pytest.approx(1331.11, abs=0.05)
    assert horizontal.axis.duplicate_pairs
    assert attached(horizontal) == [("B6", "200UB22")]
    assert vertical.axis.midline == pytest.approx(1646.46, abs=0.05)
    assert attached(vertical) == [("B7", "310UC137")]
    assert row.section_support == module.SECTION_EXACT_SET
    assert set(row.matched_member_sections) == {"200UB22", "310UC137"}
    assert row.revision_state == module.REVISION_SAME
    # Exactly matching sets are textual evidence and a candidate, never confirmation.
    assert row.review_required is True
    assert row.human_confirmation is None
    assert row.connection_geometry is None
    assert "candidate joint/member association" in (row.review_reason or "")
    assert "textual evidence only" in (row.review_reason or "")
    mapping = row.as_mapping()
    assert "confirmed" not in mapping
    assert mapping["human_confirmation"] is None
    assert mapping["connection_geometry"] is None


# ======================================================================================
# M1.5 — the recovered split labels change the measured classifications.
# ======================================================================================
@needs_pdf
def test_m15_recovered_labels_change_e25_e26_and_e07_as_measured(resolution, evidence):
    """Pin the three M1.5 rechecks without any callout-specific implementation branch.

    E-25: the recovered B18: 310 UC 158 and B2: 200UC46 labels attach to the V axis, so
    the row is PARTIAL and can no longer look complete on the single B9 label.
    E-26 at (1267.5, 1331.0): the recovered B2: 200UC46 label attaches and the row is
    EXACT_SET. E-07: the recovered B20: 200UC46 label is present in evidence but does not
    overlap the V-axis span, so it is not attached; the 125x9 SHS text has no Bxx mark and
    is outside the PlanMemberObservation grammar. The row remains PARTIAL.
    """
    def row_at(identifier, page, x, y):
        rows = [row for row in resolution.rows
                if row.termination.callout.callout_identifier == identifier
                and row.termination.callout.source_address.page_number == page
                and row.termination.callout.annotation_x == pytest.approx(x, abs=0.01)
                and row.termination.callout.annotation_y == pytest.approx(y, abs=0.01)]
        assert len(rows) == 1, (identifier, page, x, y, len(rows))
        return rows[0]

    e25 = row_at("E-25", 2, 1467.9, 556.53)
    labels = [(attachment.label.mark, attachment.label.printed_section)
              for member in e25.members for attachment in member.labels]
    assert ("B9", "310 UC 118") in labels
    assert ("B18", "310 UC 158") in labels
    assert ("B2", "200UC46") in labels
    assert e25.section_support == module.SECTION_PARTIAL
    assert set(e25.matched_member_sections) == {"310UC118"}
    assert set(e25.unsupported_member_sections) == {"200UC46", "310UC158"}

    e26 = row_at("E-26", 2, 1209.93, 365.86)
    e26_labels = [(attachment.label.mark, attachment.label.printed_section)
                  for member in e26.members for attachment in member.labels]
    assert ("B2", "200UC46") in e26_labels
    # M1.6: the detail is a one-sided block/interface connection and the H candidate is
    # unlabelled, so the identical section occurrence is NOT a complete steel match.
    assert e26.connection_scope == module.CONNECTION_STEEL_TO_INTERFACE
    assert e26.section_support == module.SECTION_INCOMPLETE_EVIDENCE

    e07 = row_at("E-07", 1, 1350.68, 633.84)
    assert e07.section_support == module.SECTION_PARTIAL
    assert e07.matched_member_sections == ("310UC97",)
    assert e07.unmatched_detail_sections == ("150SHS",)
    assert all(attachment.label.mark != "B20"
               for member in e07.members for attachment in member.labels)
    b20 = [item for item in evidence.callout_evidence.plan_members
           if item.mark == "B20" and item.annotation_x == pytest.approx(1308.74, abs=0.01)]
    assert len(b20) == 1
    assert b20[0].recovered_text_run == "B20: 200UC46"
    assert b20[0].label_region.source == "MERGED_TEXT"
    assert not any(item.printed_section == "125x9 SHS"
                   for item in evidence.callout_evidence.plan_members)


# ======================================================================================
# Every row, provenance, determinism and the M1.2 regression.
# ======================================================================================
@needs_pdf
def test_every_row_is_review_required_and_carries_no_confirmation(resolution):
    assert len(resolution.rows) == 69
    assert dict(resolution.termination_counts) == {
        module.TERMINATION_JOINT_TERMINAL: 43,
        module.TERMINATION_JOINT_AMBIGUOUS: 0,
        module.TERMINATION_LABEL_CROSSED: 0,
        module.TERMINATION_LABEL_PASSED_NEAR: 1,
        module.TERMINATION_MEMBER_EDGE_TERMINAL: 0,
        module.TERMINATION_NO_TERMINAL: 25,
    }
    assert dict(resolution.section_support_counts) == {
        module.SECTION_EXACT_SET: 10,
        module.SECTION_PARTIAL: 6,
        module.SECTION_INCOMPLETE_EVIDENCE: 11,
        module.SECTION_UNSUPPORTED: 1,
        module.SECTION_NO_TARGET_DETAIL: 6,
        module.SECTION_NO_SECTION_EVIDENCE: 9,
        module.SECTION_NOT_EVALUATED: 26,
    }
    for row in resolution.rows:
        assert row.termination.kind in module.TERMINATION_KINDS
        assert row.axis_state in module.AXIS_STATES
        assert row.section_support in module.SECTION_SUPPORT
        assert row.connection_scope in module.CONNECTION_SCOPES
        assert row.revision_state in module.REVISION_STATES
        assert row.review_required is True
        assert row.human_confirmation is None
        assert row.connection_geometry is None
        # The member list is a candidate list; the count is never a verified member count.
        assert row.member_count_verified is False
        assert isinstance(row.detail_section_occurrences, tuple)
        assert isinstance(row.member_section_occurrences, tuple)
        assert isinstance(row.detail_parenthetical_tokens, tuple)
        # M1.8: an unevaluated row is only a row with no joint association; an evaluated
        # UNSUPPORTED row always has a joint terminal.
        if row.section_support == module.SECTION_NOT_EVALUATED:
            assert row.termination.kind != module.TERMINATION_JOINT_TERMINAL
            assert row.joint is None
            assert "NOT EVALUATED" in (row.review_reason or "")
        if row.section_support == module.SECTION_UNSUPPORTED:
            assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
            # An evaluated negative always resolved a target and ran the comparison.
            assert row.target_detail is not None
        if row.section_support == module.SECTION_NO_TARGET_DETAIL:
            assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
            assert row.joint is not None
            assert row.target_detail is None
            assert "NOT PERFORMED" in (row.review_reason or "")
        for member in row.members:
            assert member.axis.state in module.AXIS_STATES
            if member.axis.state == module.AXIS_AMBIGUOUS_PROFILE:
                assert member.axis.profile_ambiguous is True
                assert len(member.axis.supporting_edges) > 2
                assert len(member.axis.pair_combinations) > 1
            for attachment in member.labels + member.adjacent_labels:
                assert attachment.state in module.ATTACHMENT_STATES


@needs_pdf
def test_m16_association_completeness_safeguards_on_the_real_set(resolution):
    """Pin the three M1.6 reclassifications and the ambiguity surfaces on real evidence."""
    # E-17: three parallel H edges are ONE ambiguous multi-line profile, not three members.
    e17 = row_for(resolution, "E-17", 2, 1683.14)
    horizontal = [member for member in e17.members
                  if member.axis.orientation == "H"]
    assert len(horizontal) == 1
    assert horizontal[0].axis.state == module.AXIS_AMBIGUOUS_PROFILE
    assert horizontal[0].axis.profile_line_count == 3
    assert len(horizontal[0].axis.supporting_edges) == 3
    assert len(horizontal[0].axis.pair_combinations) > 1
    assert e17.axis_state == module.AXIS_AMBIGUOUS_PROFILE
    assert e17.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert "ambiguous multi-line profile" in (e17.review_reason or "")
    assert e17.member_count_verified is False

    # E-19 at page 1: the detail states two identical sections; one label was observed.
    e19 = row_for(resolution, "E-19", 1, 1368.36)
    assert e19.detail_section_occurrences == ("200UC46", "200UC46")
    assert e19.member_section_occurrences == ("200UC46",)
    assert e19.section_support == module.SECTION_INCOMPLETE_EVIDENCE
    assert "after deduplication" in (e19.review_reason or "")

    # Two distinct identical-section labels meet the two-occurrence detail: genuinely exact.
    e19_two = row_for(resolution, "E-19", 2, 1607.38)
    assert e19_two.detail_section_occurrences == ("200UC46", "200UC46")
    assert e19_two.member_section_occurrences == ("200UC46", "200UC46")
    assert e19_two.section_support == module.SECTION_EXACT_SET

    # E-26: one-sided block-connection rows are never an exact steel match.
    for x in (1306.35, 1209.93, 1369.20, 1183.20, 1509.84, 1512.95, 1732.38):
        rows = [row for row in resolution.rows
                if row.termination.callout.callout_identifier == "E-26"
                and row.termination.callout.source_address.page_number == 2
                and row.termination.callout.annotation_x == pytest.approx(x, abs=0.01)]
        assert rows, x
        for row in rows:
            assert row.connection_scope == module.CONNECTION_STEEL_TO_INTERFACE
            assert row.section_support == module.SECTION_INCOMPLETE_EVIDENCE
            reason = row.review_reason or ""
            assert ("one-sided block/interface connection" in reason
                    or "does not account for every relevant member candidate" in reason)

    # On this set no row is reported as several distinct same-orientation groups.
    assert all(row.axis_state != module.AXIS_MULTIPLE_PAIRS
               for row in resolution.rows)


@needs_pdf
def test_m18_parenthetical_and_not_evaluated_contract_on_the_real_set(resolution, evidence):
    """M1.8: tokens are preserved uninterpreted; NOT_EVALUATED is not UNSUPPORTED."""
    by_id = {detail.detail_identifier: detail
             for detail in evidence.callout_evidence.detail_titles}
    assert by_id["E-01"].printed_title == "310UC97 to 310UC158 (3)"
    assert by_id["E-01"].parenthetical_tokens == ("(3)",)
    assert by_id["E-15"].parenthetical_tokens == ("(3)",)
    assert by_id["E-20"].parenthetical_tokens == ("(1)",)
    assert by_id["E-19"].parenthetical_tokens == ("(1)",)
    assert by_id["E-06"].parenthetical_tokens == ()

    # A real EXACT_SET row preserves its token and explicitly refuses any claim about it.
    e01 = row_for(resolution, "E-01", 1, 1018.60)
    assert e01.detail_parenthetical_tokens == ("(3)",)
    assert e01.section_support == module.SECTION_EXACT_SET
    assert e01.as_mapping()["parenthetical_tokens_interpreted"] is False
    assert "neither satisfies nor validates" in (e01.review_reason or "")
    assert "parenthetical token(s) ['(3)']" in (e01.review_reason or "")
    assert any("uninterpreted" in note for note in e01.notes)

    def row_xy(identifier, page, x, y):
        rows = [row for row in resolution.rows
                if row.termination.callout.callout_identifier == identifier
                and row.termination.callout.source_address.page_number == page
                and row.termination.callout.annotation_x == pytest.approx(x, abs=0.01)
                and row.termination.callout.annotation_y == pytest.approx(y, abs=0.01)]
        assert len(rows) == 1, (identifier, page, x, y, len(rows))
        return rows[0]

    # All concurrent causes, not just the first one detected.
    e19 = row_for(resolution, "E-19", 1, 1368.36)
    r19 = e19.review_reason or ""
    assert "after deduplication" in r19
    assert "carries no section-bearing label" in r19

    e26_unaccounted = row_xy("E-26", 2, 1209.93, 365.86)
    r_unaccounted = e26_unaccounted.review_reason or ""
    assert "carries no section-bearing label" in r_unaccounted
    assert "one-sided block/interface connection" in r_unaccounted

    e26_profile = row_xy("E-26", 2, 1369.20, 365.86)
    r_profile = e26_profile.review_reason or ""
    assert "carries no section-bearing label" in r_profile
    assert "ambiguous multi-line profile" in r_profile
    assert "one-sided block/interface connection" in r_profile
    assert r_profile.count("a complete section match is explicitly NOT claimed") == 1

    # NOT_EVALUATED is exactly the non-joint rows; UNSUPPORTED is an evaluated joint row.
    # A joint row with no resolvable target detail is NO_TARGET_DETAIL, never UNSUPPORTED.
    not_evaluated = [row for row in resolution.rows
                     if row.section_support == module.SECTION_NOT_EVALUATED]
    assert len(not_evaluated) == 26
    assert all(row.joint is None
               and row.termination.kind != module.TERMINATION_JOINT_TERMINAL
               for row in not_evaluated)
    unsupported = [row for row in resolution.rows
                   if row.section_support == module.SECTION_UNSUPPORTED]
    assert len(unsupported) == 1
    assert all(row.termination.kind == module.TERMINATION_JOINT_TERMINAL
               and row.target_detail is not None
               for row in unsupported)
    no_target_detail = [row for row in resolution.rows
                        if row.section_support == module.SECTION_NO_TARGET_DETAIL]
    assert len(no_target_detail) == 6
    assert all(row.termination.kind == module.TERMINATION_JOINT_TERMINAL
               and row.joint is not None
               and row.target_detail is None
               for row in no_target_detail)


@needs_pdf
def test_m110_unresolved_target_detail_is_not_an_evaluated_negative(resolution):
    """M1.10: the six joint rows with no resolvable target detail are NO_TARGET_DETAIL.

    The section comparison never ran for these rows: five callouts state no unique target
    sheet and detail (E-30, E-31, E-29 at two addresses, E-28), and E-06c names a detail
    that is not on the sheet. Calling them UNSUPPORTED would report an evaluated negative
    that no comparison produced.
    """
    expected = [
        ("E-30", 1, 1261.83, 506.36,
         "does not state a unique target sheet and detail"),
        ("E-31", 1, 1350.67, 560.22,
         "does not state a unique target sheet and detail"),
        ("E-29", 1, 1256.93, 560.95,
         "does not state a unique target sheet and detail"),
        ("E-28", 1, 1264.64, 589.10,
         "does not state a unique target sheet and detail"),
        ("E-29", 1, 1256.93, 653.82,
         "does not state a unique target sheet and detail"),
        ("E-06c", 1, 1225.41, 736.60,
         "no detail 'E-06c' was found on 'A-12'"),
    ]

    def row_xy(identifier, page, x, y):
        rows = [row for row in resolution.rows
                if row.termination.callout.callout_identifier == identifier
                and row.termination.callout.source_address.page_number == page
                and row.termination.callout.annotation_x == pytest.approx(x, abs=0.01)
                and row.termination.callout.annotation_y == pytest.approx(y, abs=0.01)]
        assert len(rows) == 1, (identifier, page, x, y, len(rows))
        return rows[0]

    for identifier, page, x, y, failure_note in expected:
        row = row_xy(identifier, page, x, y)
        assert row.termination.kind == module.TERMINATION_JOINT_TERMINAL
        assert row.joint is not None
        assert row.target_detail is None
        assert row.section_support == module.SECTION_NO_TARGET_DETAIL
        assert row.section_support != module.SECTION_UNSUPPORTED
        # No comparison ran, so no section-match evidence is claimed in either direction.
        assert row.detail_section_occurrences == ()
        assert row.detail_section_norms == ()
        assert row.matched_member_sections == ()
        assert row.unsupported_member_sections == ()
        assert row.unmatched_detail_sections == ()
        assert row.detail_parenthetical_tokens == ()
        # The target-resolution failure reason is preserved verbatim, and the status is
        # explicitly not an evaluated negative or a no-association NOT_EVALUATED.
        reason = row.review_reason or ""
        assert failure_note in reason
        assert "NOT PERFORMED" in reason
        assert "not an evaluated 'unsupported' result" in reason
        assert "NOT EVALUATED" not in reason
        # Every M1.8 safety invariant survives.
        assert row.as_mapping()["parenthetical_tokens_interpreted"] is False
        assert row.review_required is True
        assert row.human_confirmation is None
        assert row.connection_geometry is None
        assert row.member_count_verified is False

    # Exactly six such rows: the correction did not absorb any other classification.
    no_target_detail = [row for row in resolution.rows
                        if row.section_support == module.SECTION_NO_TARGET_DETAIL]
    assert len(no_target_detail) == 6
    assert {row.termination.callout.callout_identifier
            for row in no_target_detail} == {"E-30", "E-31", "E-29", "E-28",
                                             "E-06c"}
    assert all(row.target_detail is None and row.joint is not None
               for row in no_target_detail)

    # The ONE evaluated negative still resolved a target and actually ran the comparison.
    unsupported = [row for row in resolution.rows
                   if row.section_support == module.SECTION_UNSUPPORTED]
    assert len(unsupported) == 1
    evaluated = unsupported[0]
    assert evaluated.termination.callout.callout_identifier == "E-08"
    assert evaluated.termination.callout.source_address.page_number == 2
    assert evaluated.target_detail is not None
    assert evaluated.detail_section_occurrences == ("310UC158",)
    assert evaluated.member_section_occurrences == ("310UC118",)
    assert "none of the attached member sections appears in the detail" in (
        evaluated.review_reason or "")

    # No completed classification moved; the 26 no-joint rows are still NOT_EVALUATED.
    counts = dict(resolution.section_support_counts)
    assert counts[module.SECTION_EXACT_SET] == 10
    assert counts[module.SECTION_PARTIAL] == 6
    assert counts[module.SECTION_INCOMPLETE_EVIDENCE] == 11
    assert counts[module.SECTION_NO_SECTION_EVIDENCE] == 9
    assert counts[module.SECTION_NOT_EVALUATED] == 26
    not_evaluated = [row for row in resolution.rows
                     if row.section_support == module.SECTION_NOT_EVALUATED]
    assert len(not_evaluated) == 26
    assert all(row.joint is None for row in not_evaluated)

    # Parenthetical-token preservation is unchanged on rows whose detail did resolve.
    e01 = row_for(resolution, "E-01", 1, 1018.60)
    assert e01.detail_parenthetical_tokens == ("(3)",)
    assert e01.as_mapping()["parenthetical_tokens_interpreted"] is False


@needs_pdf
def test_the_m12_resolution_on_the_recovered_evidence(evidence):
    """M1.5 recovered the split labels; pin M1.2's outcome on that evidence.

    The two E-19 rows now reach CONFIRMED_TEXTUAL_MATCH because a recovered B2: 200UC46
    label is within the strict 10 pt region cap. This is a textual match, not engineering
    confirmation; every row still has human_confirmation=None and connection_geometry=None.
    """
    resolutions = callout.resolve_callouts(evidence.callout_evidence)
    assert len(resolutions.rows) == 69
    counts = dict(resolutions.state_counts)
    assert counts[callout.STATE_CONFIRMED_TEXTUAL_MATCH] == 2
    assert counts[callout.STATE_SECTION_MISMATCH] == 0
    assert counts[callout.STATE_AMBIGUOUS_LEADER] == 57
    assert counts[callout.STATE_MISSING_TARGET] == 10
    assert counts[callout.STATE_INSUFFICIENT_IMAGE_EVIDENCE] == 0
    # M1.6: the two textual matches are review-required like every other row.
    for row in resolutions.rows:
        assert row.review_required is True
        assert row.human_confirmation is None
        if row.state == callout.STATE_CONFIRMED_TEXTUAL_MATCH:
            assert "not engineering confirmation" in (row.review_reason or "")


@needs_pdf
def test_provenance_is_complete_for_the_named_attachments(resolution, evidence):
    expected = {
        ("E-04", 1, 1497.17, "B24"):
            ("B24: 310UC137", "BlntMmkiUCkmq", 1481.41, 668.63, 90.0),
        ("E-04", 1, 1497.17, "B23"):
            ("B23: 310UC97", "BlmtMmkiUCsq", 1361.79, 674.90, 0.0),
        ("E-06", 1, 1183.29, "B20"):
            ("B20: 200UC46", "BlitMliiUCnp", 1088.26, 722.02, 0.0),
        ("E-23", 1, 1552.31, "B21"):
            ("B21: 310UC118", "BlktMmkiUCkkr", 1524.85, 828.57, 0.0),
        ("E-23", 1, 1552.31, "B20"):
            ("B20: 200UC46", "BlitMliiUCnp", 1613.83, 821.06, 90.0),
        ("E-22", 2, 1664.03, "B6"):
            ("B6: 200UB22", "BptMliiUBll", 1581.68, 347.01, 0.0),
        ("E-22", 2, 1664.03, "B7"):
            ("B7: 310UC137", "BqtMmkiUCkmq", 1657.66, 297.08, 90.0),
    }
    for key, (recovered, legacy, x, y_top, orientation) in expected.items():
        identifier, page, annotation_x, mark = key
        row = row_for(resolution, identifier, page, annotation_x)
        labels = [attachment.label
                  for member in row.members for attachment in member.labels
                  if attachment.label.mark == mark]
        assert len(labels) == 1, (key, [item.mark for item in labels])
        label = labels[0]
        assert label.recovered_text_run == recovered
        assert label.legacy_text_run == legacy
        assert label.annotation_x == x
        assert label.annotation_y == y_top
        assert label.orientation_degrees == orientation
        assert label.font_resource == "/Ty4"
        assert label.font_size == 1.0
        assert label.effective_font_size == 9.0
        assert label.text_matrix is not None
        assert label.ctm is not None
        assert label.recovery_method == callout.TEXT_RECOVERY_METHOD
        assert label.recovery_confidence == callout.TEXT_RECOVERY_CONFIDENCE
        assert label.legacy_text_source == callout.LEGACY_TEXT_SOURCE
        assert label.source_address.document_sha256 == evidence.source_pdf_sha256
        assert label.source_address.page_number in (1, 2)
        assert label.source_address.drawing_number in ("A-12", "A-16")
        assert label.source_address.revision in ("04", "05")
        assert label.evidence_id.startswith("plan:")


@needs_pdf
def test_the_real_validation_is_deterministic():
    first = module.extract_joint_evidence(A12_A16, page_identity=IDENTITY)
    second = module.extract_joint_evidence(A12_A16, page_identity=IDENTITY)
    assert json.dumps(first.as_mapping(), sort_keys=True) == json.dumps(
        second.as_mapping(), sort_keys=True)
    first_resolution = module.resolve_joint_associations(first, pdf=A12_A16)
    second_resolution = module.resolve_joint_associations(second, pdf=A12_A16)
    assert json.dumps(first_resolution.as_mapping(), sort_keys=True) == json.dumps(
        second_resolution.as_mapping(), sort_keys=True)


@needs_pdf
def test_no_ocr_or_forbidden_import_is_used():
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
    for forbidden in ("subprocess", "sqlite3", "psycopg", "psycopg2", "asyncpg",
                      "sqlalchemy", "requests", "httpx", "PIL", "pytesseract",
                      "easyocr", "ocrmypdf", "pdfplumber", "fitz", "pdfminer"):
        assert forbidden not in roots, forbidden
    allowed_app = {
        "app.cad_engine.source_address",
        "app.drawing_reading.callout_resolution",
    }
    assert {name for name in imported if name.startswith("app.")} <= allowed_app
