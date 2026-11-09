"""
MEMBER READINESS PREFLIGHT — offline proof.

Every test here runs with no network, no database, no model and no file written: the
matcher is a double that answers exactly what the test states, built from the REAL
`SectionMatch` (so the vocabulary is the production vocabulary, not a likeness of it).

The three failure classes the preflight exists to distinguish are tested directly —
catalogue naming mismatch, absent catalogue reference data, and missing source evidence —
and each is asserted with the condition that produced it (`resolution`, `catalogue_name`,
`alternative_name`), not only with the remedy label.

The one test that reads the genuine Selby members against the LIVE catalogue is skipped
unless an operator asks for it, because normal tests must not depend on an external
service.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

# `app.config` reads these at IMPORT time, so they are set before anything under `app` is
# imported — the same placeholder pattern the other offline tests of these modules use.
os.environ.setdefault("SUPABASE_URL", "https://member-readiness.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "readiness-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    RESOLUTION_SUFFIX_FALLBACK,
    RESOLUTIONS,
    SectionMatch,
)
from app.validation import member_readiness as preflight  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SELBY_CAPTURE = REPO / "tests" / "data" / "selby_square_page_extractions.json"
SELBY_BB_PAGE = 5
SELBY_BB_MARKS = ("005", "PL018", "PL032", "PL025")
_OPT_IN = "STEELSPEC_SELBY_BB_PREFLIGHT"

#: A real-shaped FLAT catalogue row (the family the J1 projection admits to CAD) — the
#: double's rows carry the fields the adapter and the profile builder actually read.
FLAT_ROW = {"name": "250x12FL", "family": "FLAT", "width": 250.0, "thickness": 12.0,
            "depth": None, "flange_width": None, "flange_thickness": None,
            "web_thickness": None, "weight_per_metre": 23.6}
UB_SIBLING_ROW = {"name": "310UB40.4", "family": "UB", "depth": 304.0, "flange_width": 165.0,
                  "flange_thickness": 10.2, "web_thickness": 6.1, "weight_per_metre": 40.4}


class _StubMatcher:
    """Answers with the REAL `SectionMatch`, so the preflight sees the production vocabulary.

    A token whose row is named exactly as asked resolves EXACT; a token whose row is named
    differently resolves SUFFIX_FALLBACK (the one route by which the real matcher answers a
    different section); an unknown token resolves NONE.
    """

    def __init__(self, rows=()):
        self._rows = {row["name"].lower(): row for row in rows}
        self.calls: list[str] = []

    def resolve(self, token):
        asked = str(token).strip()
        self.calls.append(asked)
        row = self._rows.get(asked.lower())
        if row is not None:
            return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                                catalogue_row=row, resolution=RESOLUTION_EXACT)
        # The real matcher's ONE other route: a ".0"..".9" extension of the asked token
        # ("310UB40" is answered with the 310UB40.4 row). Modelled here so the double
        # produces the same SUFFIX_FALLBACK the production matcher produces.
        for digit in range(10):
            sibling = self._rows.get(f"{asked.lower()}.{digit}")
            if sibling is not None:
                return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                                    catalogue_row=sibling,
                                    resolution=RESOLUTION_SUFFIX_FALLBACK)
        return SectionMatch(drawing_token=asked, drawing_token_raw=asked,
                            catalogue_row=None, resolution=RESOLUTION_NONE)

    def match(self, token):
        return self.resolve(token).catalogue_row


def _capture_entries(page_number=SELBY_BB_PAGE, marks=SELBY_BB_MARKS):
    """The genuine members of that page, as the capture recorded them, with the page they
    came from attached — read from the existing fixture, nothing invented."""
    pages = json.loads(SELBY_CAPTURE.read_text())
    page = next(p for p in pages if p.get("page_number") == page_number)
    by_mark = {str(m.get("mark")): m for m in page.get("raw_members") or []}
    return [{**by_mark[mark], "source_page": page_number} for mark in marks]


# ======================================================================================
# The three failure classes
# ======================================================================================
class TestCatalogueNamingMismatch:
    """The catalogue answers the token with a DIFFERENTLY NAMED row. The repo's own
    authority rule refuses that as identity, so the decision needed is a naming review."""

    def test_a_suffix_fallback_member_is_a_naming_decision(self):
        matcher = _StubMatcher([UB_SIBLING_ROW])
        finding = preflight.preflight_member(
            {"mark": "005", "section": "310UB40", "length_mm": 5017},
            matcher, page_number=5)

        assert finding.remedy == preflight.REMEDY_NAMING_REVIEW_REQUIRED
        # the condition, not just the label
        assert finding.resolution == RESOLUTION_SUFFIX_FALLBACK
        assert finding.alternative_name == "310UB40.4"
        assert finding.catalogue_name is None          # an alternative is never identity
        assert finding.adapter_admitted is False
        assert finding.geometry_built is False
        # the adapter's own refusal is kept verbatim, and it is NOT the reason: the
        # adapter sees only "no section name was recorded", so the preflight is what
        # names the real condition.
        assert "no matched section name is recorded" in finding.adapter_refusal

    def test_the_token_is_never_rewritten_to_the_alternative(self):
        matcher = _StubMatcher([UB_SIBLING_ROW])
        finding = preflight.preflight_member(
            {"mark": "005", "section": "310UB40", "length_mm": 5017}, matcher)
        assert finding.section_token == "310UB40"      # verbatim, never the sibling


class TestAbsentCatalogueReferenceData:
    """The catalogue has no answer at all — no row, no alternative."""

    def test_an_unanswered_token_is_reported_as_reference_data_missing(self):
        matcher = _StubMatcher([FLAT_ROW])             # carries 250x12FL and nothing else
        finding = preflight.preflight_member(
            {"mark": "PL018", "section": "160x10PL", "length_mm": 298},
            matcher, page_number=5)

        assert finding.remedy == preflight.REMEDY_REFERENCE_DATA_MISSING
        assert finding.resolution == RESOLUTION_NONE
        assert finding.catalogue_name is None
        assert finding.alternative_name is None        # nothing was found, not even a sibling
        assert finding.adapter_admitted is False
        assert finding.geometry_built is False

    def test_the_note_states_the_condition_without_guessing_its_cause(self):
        """Absent reference data and a spelling held under another name are DIFFERENT
        causes of the same 'no answer'; the preflight must not choose between them."""
        finding = preflight.preflight_member(
            {"mark": "PL032", "section": "165x10PL", "length_mm": 304}, _StubMatcher())
        assert finding.remedy == preflight.REMEDY_REFERENCE_DATA_MISSING
        note = " ".join(finding.notes)
        assert "does not guess which" in note


class TestMissingSourceEvidence:
    """The source states no trustworthy length, so nothing can reach the adapter's
    admission — whatever the catalogue says."""

    @pytest.mark.parametrize("length", [None, 0, -1, "298", True])
    def test_a_missing_or_untrustworthy_length_is_reported_as_source_evidence_missing(self, length):
        matcher = _StubMatcher([FLAT_ROW])
        finding = preflight.preflight_member(
            {"mark": "PL018", "section": "250x12FL", "length_mm": length},
            matcher, page_number=5)
        assert finding.remedy == preflight.REMEDY_SOURCE_EVIDENCE_MISSING
        assert finding.geometry_built is False
        assert "never supplied or derived" in " ".join(finding.notes)

    def test_the_length_is_never_invented_to_make_the_member_ready(self):
        matcher = _StubMatcher([FLAT_ROW])
        entry = {"mark": "PL018", "section": "250x12FL", "length_mm": None}
        finding = preflight.preflight_member(entry, matcher)
        assert finding.length_mm is None
        assert finding.remedy != preflight.REMEDY_EXACT_MATCH_READY

    def test_a_member_with_no_section_token_is_reported_as_source_evidence_missing(self):
        finding = preflight.preflight_member(
            {"mark": "005", "section": None, "length_mm": 5017}, _StubMatcher())
        assert finding.remedy == preflight.REMEDY_SOURCE_EVIDENCE_MISSING


# ======================================================================================
# The ready case, and the two other remedies
# ======================================================================================
class TestTheExactMatchCase:
    def test_an_exact_identity_is_ready_and_actually_builds(self):
        matcher = _StubMatcher([FLAT_ROW])
        finding = preflight.preflight_member(
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155},
            matcher, page_number=5, source_drawing="selby_square_page_extractions.json")

        assert finding.remedy == preflight.REMEDY_EXACT_MATCH_READY
        assert finding.resolution == RESOLUTION_EXACT
        assert finding.catalogue_name == "250x12FL"
        assert finding.adapter_admitted is True
        assert finding.geometry_built is True
        assert finding.geometry_length_mm == 155.0     # the SOURCE length, exactly
        assert finding.source_page == 5
        assert finding.alternative_name is None

    def test_a_ready_member_still_carries_its_placement_blocker(self):
        """The remedy describes the member's DATA; the placement/connection decision is a
        different axis and is recorded as a blocker rather than mislabelling complete data."""
        finding = preflight.preflight_member(
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155}, _StubMatcher([FLAT_ROW]))
        assert finding.drawing_blockers == (
            preflight.REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)

    def test_placement_evidence_removes_the_blocker(self):
        finding = preflight.preflight_member(
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155},
            _StubMatcher([FLAT_ROW]), placement_evidence={"x": 0, "y": 0, "z": 0})
        assert finding.drawing_blockers == ()

    def test_an_exact_member_the_engine_cannot_build_is_not_reported_ready(self):
        """A FLAT row missing the width the profile builder needs: the adapter admits it
        (it does not check every geometry field) and the ENGINE refuses — and the preflight
        reports the engine's refusal rather than a promise."""
        thin_row = {**FLAT_ROW, "width": None}
        finding = preflight.preflight_member(
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155}, _StubMatcher([thin_row]))
        assert finding.adapter_admitted is True
        assert finding.geometry_built is False
        assert finding.remedy == preflight.REMEDY_MEMBER_REVIEW_REQUIRED
        assert finding.geometry_refusal


class TestMemberReviewRequired:
    def test_a_member_already_flagged_review_required_is_reported_as_such(self):
        matcher = _StubMatcher([FLAT_ROW])
        finding = preflight.preflight_member(
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155,
             "review_status": "review_required"},
            matcher)
        assert finding.remedy == preflight.REMEDY_MEMBER_REVIEW_REQUIRED
        assert finding.adapter_admitted is False
        assert "review_required" in finding.adapter_refusal


# ======================================================================================
# What the preflight must never do
# ======================================================================================
class TestItChangesNothing:
    def test_no_input_record_is_modified(self):
        entries = [
            {"mark": "005", "section": "310UB40", "length_mm": 5017, "source_page": 5},
            {"mark": "PL018", "section": "160x10PL", "length_mm": 298, "source_page": 5},
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155, "source_page": 5},
            {"mark": "PL018b", "section": "250x12FL", "length_mm": None, "source_page": 5},
        ]
        before = copy.deepcopy(entries)
        matcher = _StubMatcher([FLAT_ROW, UB_SIBLING_ROW])
        findings = preflight.preflight_members(entries, matcher)
        assert entries == before                       # byte-identical, including the keys
        assert len(findings) == len(entries)

    def test_the_matcher_receives_no_token_it_was_not_given(self):
        matcher = _StubMatcher([FLAT_ROW])
        preflight.preflight_members(
            [{"mark": "PL028", "section": "250x12FL", "length_mm": 155}], matcher)
        assert set(matcher.calls) <= {"250x12FL", "250x12FL"}

    def test_the_remedy_is_always_one_of_the_declared_six(self):
        matcher = _StubMatcher([FLAT_ROW, UB_SIBLING_ROW])
        entries = [
            {"mark": "005", "section": "310UB40", "length_mm": 5017},
            {"mark": "PL018", "section": "160x10PL", "length_mm": 298},
            {"mark": "PL028", "section": "250x12FL", "length_mm": 155},
            {"mark": "PL018b", "section": "250x12FL", "length_mm": None},
            {"mark": "PL028b", "section": "250x12FL", "length_mm": 155,
             "review_status": "review_required"},
        ]
        findings = preflight.preflight_members(entries, matcher)
        assert set(finding.remedy for finding in findings) <= set(preflight.REMEDIES)
        assert len(preflight.REMEDIES) == 6
        # and the resolution reported is the MATCHER's own vocabulary, not a parallel one
        for finding in findings:
            assert finding.resolution is None or finding.resolution in RESOLUTIONS

    def test_the_batch_keeps_the_callers_order_and_never_invents_a_page(self):
        matcher = _StubMatcher([FLAT_ROW])
        entries = [{"mark": "B", "section": "250x12FL", "length_mm": 10},
                   {"mark": "A", "section": "250x12FL", "length_mm": 20, "source_page": 5}]
        findings = preflight.preflight_members(entries, matcher)
        assert [f.mark for f in findings] == ["B", "A"]     # the caller's order, unsorted
        assert findings[0].source_page is None              # absent, not attributed
        assert findings[1].source_page == 5


# ======================================================================================
# Opt-in: the four genuine Selby B-B members, against the live catalogue
# ======================================================================================
@pytest.mark.skipif(not os.environ.get(_OPT_IN),
                    reason=f"opt in with {_OPT_IN}=1 (reads the live section catalogue)")
class TestTheRealSelbyMembersOptIn:
    def test_the_four_bb_members_are_where_the_fixture_says_they_are(self):
        entries = _capture_entries()
        assert [e["mark"] for e in entries] == list(SELBY_BB_MARKS)
        assert [e["section"] for e in entries] == \
            ["310UB40", "160x10PL", "165x10PL", "81x10PL"]
        assert all(e["length_mm"] for e in entries)      # every one carries a length

    def test_every_bb_member_is_explained_and_none_is_reported_ready(self):
        from app.engineering_data.section_matcher import SectionMatcher

        entries = _capture_entries()
        findings = preflight.preflight_members(
            entries, SectionMatcher(), source_drawing=SELBY_CAPTURE.name)
        assert [f.mark for f in findings] == list(SELBY_BB_MARKS)
        for finding in findings:
            assert finding.remedy != preflight.REMEDY_EXACT_MATCH_READY
            assert finding.remedy in preflight.REMEDIES
        # the beam is a naming case; the three plates have no catalogue answer at all
        assert findings[0].remedy == preflight.REMEDY_NAMING_REVIEW_REQUIRED
        assert all(f.remedy == preflight.REMEDY_REFERENCE_DATA_MISSING
                   for f in findings[1:])
