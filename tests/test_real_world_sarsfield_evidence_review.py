"""SARSFIELD EVIDENCE REVIEW — deterministic regression over the REAL capture set.

WHAT THIS IS
============
The five `tests/data/sarsfield_*_page_extractions.json` captures are the RECORDED reading of the
Sarsfield package (FABS marks 041/043/046 …, the ASSY schedule A006, the GA plans and the one-page
PFC markup). This module does NOT re-run extraction and does NOT restate the drawings: it pins what
the captured records SAY and what the EXISTING explicit-only resolver
(`app.cad_engine.assembly_membership`) concludes from exactly those records. It adds no resolver.

THE ONE RULE BEING PROTECTED. A fabrication mark belongs to an assembly ONLY when a source row's OWN
`assembly_reference` names that assembly. Co-location on a GA sheet, a matching section, a
near-equal length, a plausible connection detail or a nearby callout NEVER produces EXPLICIT
membership — those leave the relationship UNRESOLVED.

WHAT THE CAPTURE SAYS (verified against the page images during the read-only audit — see the module
`README`-style notes below, not re-derived here):

  * Mark 041 — FABS drawing 041, page 34, rev 2: `89x6.0SHS`, 2715 mm, plate relationships
    041↔PL006 (105x10PL, 280 mm) and 041↔PL031 (90x6FL, 90 mm). No `assembly_reference` is stated
    on the sheet and none is captured.
  * Mark 043 — FABS drawing 043, page 36, rev 2: `89x6.0SHS`, 2785 mm, plate relationships
    043↔PL030 (175x10PL, 175 mm) and 043↔PL031 (90x6FL, 90 mm). No `assembly_reference` stated.
  * Assembly A006 — ASSY drawing A006, page 6, rev 2: its captured schedule is 054X, 055X, CL006,
    PL032 and PL052, each stating `assembly_reference` "A006". Marks 041 and 043 do NOT appear in it.
  * PL032 — the ASSY A006 schedule and FABS drawing 054x both place PL032 in A006; FABS drawing 046
    states a different `assembly_reference` for the same mark. The resolver therefore refuses it.
  * Detail 30/S102 — structural drawing S401, page 12, rev E: a captured callout naming NO members
    (`connects_members` empty). It is a reference, never proof that 041 or 043 belongs to A006.
  * The one-page PFC markup is about member B6 / a 250 PFC and detail "D"; its filename date
    (30/5/18) is a markup date, not Detail 30. It carries no evidence about 041, 043 or A006.

IF THE FIXTURES CHANGE, THIS TEST IS MEANT TO FAIL LOUDLY.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://sarsfield-evidence.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sarsfield-evidence-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_CONFLICTING_ASSEMBLY,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
    assembly_membership,
    assembly_membership_across_pages,
    stated_references,
)
from app.accuracy.sarsfield_set import (  # noqa: E402
    FIELD_DETAIL_CONTENT,
    SARSFIELD_EXPECTATIONS,
    sarsfield_scorecards,
)
from app.accuracy.scorecard import AGREES, DISAGREES, agrees  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

#: The real captured reading of the Sarsfield package, in a fixed order. The order is load-bearing
#: only where a test pins `stated_references` (which is reported in page order).
CAPTURE_FILES = {
    "assy": DATA / "sarsfield_assy_page_extractions.json",
    "fabs": DATA / "sarsfield_fabs_page_extractions.json",
    "ga": DATA / "sarsfield_ga_page_extractions.json",
    "structure": DATA / "sarsfield_structural_page_extractions.json",
    "pfc": DATA / "sarsfield_pfc_connection_page_extractions.json",
}

MARK_041 = "041"
MARK_043 = "043"
MARK_PL032 = "PL032"
ASSEMBLY_A006 = "A006"
#: The STRUCTURAL column mark on the four plan sheets' own COLUMN SCHEDULE tables. It is a column
#: mark, not a fabrication mark: nothing here equates it with 041 or 043.
MARK_C1 = "C1"
#: The four plan sheets that each print their own column schedule, by capture page number.
SCHEDULE_PAGES = (("S100", 3), ("S101", 4), ("S102", 5), ("S103", 6))


def _load(kind: str) -> list[dict]:
    data = json.loads(CAPTURE_FILES[kind].read_text())
    assert isinstance(data, list) and data and all(isinstance(p, dict) for p in data)
    return data


def _page(kind: str, page_number: int) -> dict:
    for page in _load(kind):
        if page.get("page_number") == page_number:
            return page
    raise AssertionError(f"{kind} capture has no page {page_number}")


def _members(page: dict, mark: str) -> list[dict]:
    return [row for row in page.get("raw_members") or [] if row.get("mark") == mark]


def _refs_touching(page: dict, mark: str) -> list[list[str]]:
    """Every captured connection on `page` whose `connects_members` names `mark`."""
    return [list(c.get("connects_members") or []) for c in page.get("raw_connections") or []
            if mark in (c.get("connects_members") or [])]


def _all_pages() -> list[dict]:
    return [page for kind in CAPTURE_FILES for page in _load(kind)]


# ======================================================================================
# 0. The five real capture fixtures are present (and so are their page images).
# ======================================================================================
class TestTheFixturesArePresent:
    def test_all_five_captures_exist_and_hold_pages(self):
        assert set(CAPTURE_FILES) == {"assy", "fabs", "ga", "structure", "pfc"}
        for kind, path in CAPTURE_FILES.items():
            assert path.exists(), f"missing capture fixture: {path.name}"
            assert _load(kind), f"{kind} capture is empty"

    def test_the_page_images_sit_beside_each_capture(self):
        for path in CAPTURE_FILES.values():
            images = path.parent / (path.stem + "_page_images")
            assert images.is_dir() and any(images.glob("page-*.png")), images


# ======================================================================================
# 1. Mark 041 — identity and captured plate relationships.
# ======================================================================================
class TestMark041Identity:
    def test_the_sheet_is_fabs_drawing_041_page_34_rev_2(self):
        page = _page("fabs", 34)
        assert page["drawing_number"] == "041"
        assert page["revision"] == "2"
        assert page["parse_failed"] is False

    def test_the_member_is_89x6_0_shs_2715_mm(self):
        rows = _members(_page("fabs", 34), MARK_041)
        assert len(rows) == 1
        assert rows[0]["section"] == "89x6.0SHS"
        assert rows[0]["length_mm"] == 2715
        # The sheet states no grid reference, no detail reference and — decisively — no assembly.
        assert rows[0]["grid_reference"] is None
        assert rows[0]["detail_reference"] is None
        assert rows[0]["assembly_reference"] is None

    def test_the_captured_plates_and_their_relationships_are_041_to_pl006_and_pl031(self):
        page = _page("fabs", 34)
        plates = {row["mark"]: row for row in page["raw_members"] if row["mark"] != MARK_041}
        assert plates["PL006"]["section"] == "105x10PL" and plates["PL006"]["length_mm"] == 280
        assert plates["PL031"]["section"] == "90x6FL" and plates["PL031"]["length_mm"] == 90
        assert sorted(_refs_touching(page, MARK_041)) == [["041", "PL006"], ["041", "PL031"]]

    def test_membership_in_a006_is_unresolved_over_every_capture(self):
        result = assembly_membership(MARK_041, ASSEMBLY_A006, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE
        assert result.provenance == ()

    def test_the_across_pages_view_states_no_assembly_for_041(self):
        result = assembly_membership_across_pages(MARK_041, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.assembly_reference is None
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


# ======================================================================================
# 2. Mark 043 — identity and captured plate relationships.
# ======================================================================================
class TestMark043Identity:
    def test_the_sheet_is_fabs_drawing_043_page_36_rev_2(self):
        page = _page("fabs", 36)
        assert page["drawing_number"] == "043"
        assert page["revision"] == "2"

    def test_the_member_is_89x6_0_shs_2785_mm(self):
        rows = _members(_page("fabs", 36), MARK_043)
        assert len(rows) == 1
        assert rows[0]["section"] == "89x6.0SHS"
        assert rows[0]["length_mm"] == 2785
        assert rows[0]["assembly_reference"] is None

    def test_the_captured_plates_and_their_relationships_are_043_to_pl030_and_pl031(self):
        page = _page("fabs", 36)
        plates = {row["mark"]: row for row in page["raw_members"] if row["mark"] != MARK_043}
        assert plates["PL030"]["section"] == "175x10PL" and plates["PL030"]["length_mm"] == 175
        assert plates["PL031"]["section"] == "90x6FL" and plates["PL031"]["length_mm"] == 90
        assert sorted(_refs_touching(page, MARK_043)) == [["043", "PL030"], ["043", "PL031"]]

    def test_membership_in_a006_is_unresolved_over_every_capture(self):
        result = assembly_membership(MARK_043, ASSEMBLY_A006, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_the_across_pages_view_states_no_assembly_for_043(self):
        result = assembly_membership_across_pages(MARK_043, _all_pages())
        assert result.assembly_reference is None
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


# ======================================================================================
# 3. Assembly A006 — the captured schedule is preserved faithfully.
# ======================================================================================
A006_SCHEDULE = [
    ("054X", "250x90PFC", 8178, 1),
    ("055X", "230x75PFC", 8314, 1),
    ("CL006", "75x5.0SHS", 150, 2),
    ("PL032", "82x10FL", 218, 2),
    ("PL052", "180x10FL", 180, 1),
]


class TestAssemblyA006Schedule:
    def test_the_schedule_is_exactly_what_the_source_states(self):
        page = _page("assy", 6)
        assert page["drawing_number"] == ASSEMBLY_A006 and page["revision"] == "2"
        rows = [(r["mark"], r["section"], r["length_mm"], r["quantity"])
                for r in page["raw_members"]]
        assert rows == A006_SCHEDULE

    def test_every_row_states_a006(self):
        assert {r["assembly_reference"] for r in _page("assy", 6)["raw_members"]} == {ASSEMBLY_A006}

    def test_neither_041_nor_043_appears_in_the_a006_schedule(self):
        marks = {r["mark"] for r in _page("assy", 6)["raw_members"]}
        assert MARK_041 not in marks and MARK_043 not in marks

    def test_the_resolver_does_report_explicit_when_the_source_really_states_it(self):
        """Positive control: 054X's own sheet states A006, so EXPLICIT is reachable — the absence of
        041/043 is a property of the source, not a resolver that can only ever say UNRESOLVED."""
        result = assembly_membership("054X", ASSEMBLY_A006, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_EXPLICIT and result.explicit is True
        assert "drawing A006 page 6 revision 2" in result.provenance


# ======================================================================================
# 4. PL032 — the conflicting assembly references stay UNRESOLVED.
# ======================================================================================
class TestPL032Conflict:
    def test_the_same_mark_is_claimed_by_more_than_one_assembly(self):
        # AUDIT CAVEAT: the "1" below is what the capture RECORDED for FABS drawing 046; the page
        # image shows no allocation table, so it is not corroborated as a source statement (cf. the
        # capture-value mismatch pinned separately, which exists whether or not the drawing is
        # read correctly).
        assert stated_references(MARK_PL032, _all_pages()) == (ASSEMBLY_A006, "1")

    def test_the_across_pages_view_refuses_to_choose(self):
        result = assembly_membership_across_pages(MARK_PL032, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY
        assert result.assembly_reference is None

    def test_asking_for_a006_directly_also_refuses(self):
        result = assembly_membership(MARK_PL032, ASSEMBLY_A006, _all_pages())
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY

    def test_the_two_captures_also_disagree_on_the_plate_itself(self):
        """This pins the CAPTURE values, not the drawings: A006's capture says 82x10FL qty 2;
        FABS 046's capture says 81x10PL qty 1. The 2026-10-18 image review found both drawings
        print 82X10PL (qty 3 on 046, qty 2 on A006), so the captured section difference is an
        extraction defect — it is never a statement about what the sheets say."""
        a006 = _members(_page("assy", 6), MARK_PL032)[0]
        sheet_046 = _members(_page("fabs", 38), MARK_PL032)[0]
        assert (a006["section"], a006["quantity"]) == ("82x10FL", 2)
        assert (sheet_046["section"], sheet_046["quantity"]) == ("81x10PL", 1)
        assert a006["section"] != sheet_046["section"]
        assert a006["quantity"] != sheet_046["quantity"]


# ======================================================================================
# 5. Detail 30/S102 — a captured reference and callout, never proof of membership.
# ======================================================================================
class TestDetail30CalloutBoundary:
    def test_the_structural_sheet_is_s401_page_12_and_carries_the_callout(self):
        page = _page("structure", 12)
        assert page["drawing_number"] == "S401" and page["revision"] == "E"
        calls = [c for c in page["raw_connections"]
                 if c.get("detail_reference") == "30/S102"]
        assert len(calls) == 1

    def test_the_callout_names_no_members(self):
        page = _page("structure", 12)
        call = next(c for c in page["raw_connections"] if c.get("detail_reference") == "30/S102")
        assert list(call.get("connects_members") or []) == []

    def test_the_callout_is_not_proof_that_041_or_043_belongs_to_a006(self):
        for mark in (MARK_041, MARK_043):
            result = assembly_membership(mark, ASSEMBLY_A006, _all_pages())
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED

    def test_the_one_page_pfc_markup_carries_no_041_043_or_a006_evidence(self):
        """The filename date (30/5/18) is a markup date, not Detail 30: the captured page is a 250 PFC
        (B6) detail "D" and names none of the marks or the assembly under review."""
        page = _load("pfc")[0]
        marks = {m.get("mark") for m in page["raw_members"]}
        assert marks == {"B6"}
        assert page["raw_members"][0]["section"] == "250 PFC"
        assert page["raw_members"][0]["detail_reference"] == "D"
        assert MARK_041 not in marks and MARK_043 not in marks and ASSEMBLY_A006 not in marks


# ======================================================================================
# 6. Co-location, matching dimensions and plausible geometry never produce EXPLICIT.
# ======================================================================================
class TestCoLocationNeverExplainsMembership:
    def test_ga2002_states_041_043_and_a006_together(self):
        page = _page("ga", 4)
        assert page["drawing_number"] == "GA2002"
        marks = {r["mark"] for r in page["raw_members"]}
        assert {MARK_041, MARK_043, ASSEMBLY_A006} <= marks

    def test_the_ga_capture_alone_yields_no_membership(self):
        ga = _load("ga")
        for mark in (MARK_041, MARK_043):
            result = assembly_membership(mark, ASSEMBLY_A006, ga)
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_a_matching_section_and_a_near_equal_length_do_not_resolve_it(self):
        """041 and 043 share the section 89x6.0SHS and differ by only 70 mm of length; the resolver
        reads neither, so both stay UNRESOLVED."""
        s041 = _members(_page("fabs", 34), MARK_041)[0]
        s043 = _members(_page("fabs", 36), MARK_043)[0]
        assert s041["section"] == s043["section"] == "89x6.0SHS"
        assert abs(s041["length_mm"] - s043["length_mm"]) == 70
        assert assembly_membership_across_pages(MARK_041, _all_pages()).explicit is False
        assert assembly_membership_across_pages(MARK_043, _all_pages()).explicit is False

    def test_extra_geometry_on_a_row_cannot_create_membership(self):
        """A row that carries a grid reference, a connection detail and a plausible neighbour still
        states NO assembly, so membership stays UNRESOLVED — the resolver reads one field only."""
        page = {"page_number": 4, "drawing_number": "GA2002", "parse_failed": False,
                "raw_members": [
                    {"mark": MARK_041, "section": "89x6.0SHS", "length_mm": 2715,
                     "grid_reference": "D-H/5", "detail_reference": "30/S102",
                     "assembly_reference": None}]}
        result = assembly_membership(MARK_041, ASSEMBLY_A006, [page])
        assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


# ======================================================================================
# 7. THE COLUMN SCHEDULE'S C1 SECTION — the sheet prints 89x6 SHS, the capture recorded 89x5 SHS.
#
# The same failure mode as section 8 below, at a smaller scale: a dense, small region read from a
# whole-page image. The expectation is pinned from the DRAWING's own schedule cell, so it is the
# CAPTURE's value that disagrees — the drawing is never moved to meet the extraction.
# ======================================================================================
class TestTheColumnScheduleSectionIsMisread:
    def test_every_schedule_page_records_89x5_for_c1(self):
        for sheet, page_number in SCHEDULE_PAGES:
            rows = _members(_page("structure", page_number), MARK_C1)
            assert len(rows) == 1, f"{sheet}: expected exactly one C1 row"
            assert rows[0]["section"] == "89x5 SHS", f"{sheet} (page {page_number})"

    def test_the_expectation_is_the_drawing_s_89x6_never_the_capture_s_89x5(self):
        """Pinning '89x5' here would make the scorecard pass by moving the DRAWING to meet the
        extraction — the one source an expectation may never be taken from."""
        pinned = [e for e in SARSFIELD_EXPECTATIONS["structure"]
                  if e.mark == MARK_C1 and e.field == "section"]
        assert len(pinned) == len(SCHEDULE_PAGES)
        assert {e.expected for e in pinned} == {"89x6 SHS"}
        assert all("89x5" not in e.expected for e in pinned)

    def test_each_expectation_cites_that_sheet_s_own_schedule_table(self):
        pinned = {e.page: e for e in SARSFIELD_EXPECTATIONS["structure"]
                  if e.mark == MARK_C1 and e.field == "section"}
        assert set(pinned) == {page for _, page in SCHEDULE_PAGES}
        for sheet, page_number in SCHEDULE_PAGES:
            source = pinned[page_number].source
            assert sheet in source, source
            assert "COLUMN SCHEDULE" in source, source
            assert f"page-{page_number}.png" in source, source

    def test_every_schedule_page_scores_as_a_disagreement(self):
        card = sarsfield_scorecards()["structure"]
        for sheet, page_number in SCHEDULE_PAGES:
            assert card.status_of(page_number, MARK_C1, "section") == DISAGREES, sheet


# ======================================================================================
# 8. DETAIL 30 — the capture describes a NEIGHBOURING detail, not the one it names.
#
# The drawn Detail 30/S102 joins a 230PFC and a 250PFC with a 75x5 SHS and an 89x6 SHS (C1). The
# capture instead carries a 90x45 top plate and 2xM12 bolts — the annotations of the detail drawn
# beside it. The record is QUARANTINED as evidence for Detail 30; the capture is never rewritten.
# ======================================================================================
class TestDetail30DescribesANeighbouringDetail:
    def _captured(self) -> dict:
        rows = [c for c in _page("structure", 12)["raw_connections"]
                if c.get("detail_reference") == "30/S102"]
        assert len(rows) == 1, "expected exactly one captured 30/S102 connection"
        return rows[0]

    def test_the_captured_entry_is_the_one_the_sheet_numbers_30_s102(self):
        assert self._captured()["connection_type"] == "bolted top plate connection"

    def test_the_captured_content_is_not_the_drawn_detail_30(self):
        """Not one of the members the sheet DRAWS in Detail 30 appears in the captured entry."""
        described = json.dumps(self._captured()).lower()
        for drawn in ("230pfc", "250pfc", "75x5 shs", "89x6 shs", "stiffener", "cap pl"):
            assert drawn not in described, f"the capture claims {drawn!r}"

    def test_the_captured_plates_and_bolts_are_a_neighbouring_detail_s(self):
        connection = self._captured()
        assert [p.get("type") for p in connection["plates"]] == ["top plate"]
        assert [(p.get("width_mm"), p.get("depth_mm")) for p in connection["plates"]] == [(90, 45)]
        assert [(b.get("size"), b.get("quantity")) for b in connection["bolts"]] == [("M12", 2)]

    def test_the_record_states_its_own_doubt(self):
        assert self._captured()["confidence"] == 60

    def test_the_captured_entry_names_no_member(self):
        assert self._captured()["connects_members"] == []

    def test_the_scorecard_quarantines_it_as_a_disagreement(self):
        card = sarsfield_scorecards()["structure"]
        assert card.status_of(12, "30/S102", FIELD_DETAIL_CONTENT) == DISAGREES

    def test_a_correct_association_on_the_same_sheet_still_agrees(self):
        """Detail 38/S101 is pinned beside it, so the DISAGREES above is a finding about the
        capture — not a comparison that can only ever disagree."""
        card = sarsfield_scorecards()["structure"]
        assert card.status_of(12, "38/S101", FIELD_DETAIL_CONTENT) == AGREES


# ======================================================================================
# 9. READING THE SCHEDULE CORRECTLY RESOLVES NOTHING ABOUT 041 OR 043.
#
# The column schedule is a STRUCTURAL table: it states a SECTION for a COLUMN mark. It carries no
# fabrication mark, no assembly and no allocation. Correcting the misread therefore changes nothing
# about whether 041 or 043 is C1, or belongs to A006 — neither is established, so neither is
# assumed, and section 6's rule is preserved rather than loosened.
# ======================================================================================
class TestTheScheduleReadDoesNotResolveTheFabricationMarks:
    def test_the_schedule_states_a_section_and_nothing_else_about_c1(self):
        for sheet, page_number in SCHEDULE_PAGES:
            row = _members(_page("structure", page_number), MARK_C1)[0]
            assert row["mark"] == MARK_C1, sheet
            assert row["assembly_reference"] is None, sheet
            assert row["detail_reference"] is None, sheet

    def test_no_fabrication_mark_appears_on_any_schedule_page(self):
        for sheet, page_number in SCHEDULE_PAGES:
            blob = json.dumps(_page("structure", page_number))
            assert f'"{MARK_041}"' not in blob, sheet
            assert f'"{MARK_043}"' not in blob, sheet
            assert f'"{ASSEMBLY_A006}"' not in blob, sheet

    def test_no_source_row_names_both_a_fabrication_mark_and_c1(self):
        """A row naming both would BE the missing cross-reference. None exists in any capture."""
        for page in _all_pages():
            for row in page.get("raw_members") or []:
                values = {v for v in row.values() if isinstance(v, str)}
                if MARK_C1 in values:
                    assert MARK_041 not in values and MARK_043 not in values, row

    def test_041_and_043_still_state_no_assembly_of_their_own(self):
        for kind, page_number, mark in (("fabs", 34, MARK_041), ("fabs", 36, MARK_043)):
            row = _members(_page(kind, page_number), mark)[0]
            assert row["assembly_reference"] is None
            assert row["section"] == "89x6.0SHS"

    def test_neither_mark_is_explicit_anywhere_even_with_the_corrected_schedules(self):
        for mark in (MARK_041, MARK_043):
            assert assembly_membership_across_pages(mark, _all_pages()).explicit is False


# ======================================================================================
# 10. THE 89x6 SHS SECTION FAMILY IS A REAL MATCH, AND IT STILL ESTABLISHES NOTHING.
#
# 041 and 043 both carry `89x6.0SHS`; the four plan sheets' own schedules state `89x6 SHS` for
# column C1, and the drawn Detail 30 names that column as `89x6 SHS (C1)`. A section-family match
# therefore exists across 041, 043, C1 and the drawn detail. It is exactly the coincidence a
# careless implementation would promote to `041/043 = C1` or `041/043 in A006`.
#
# These tests pin BOTH halves: that the match is real, and that no existing comparison or resolver
# consumes it. They add no resolver and rewrite no capture.
# ======================================================================================
class TestThe89x6SectionFamilyEstablishesNoIdentity:
    def test_the_two_marks_share_the_captured_section_the_drawn_column_matches_its_size(self):
        s041 = _members(_page("fabs", 34), MARK_041)[0]
        s043 = _members(_page("fabs", 36), MARK_043)[0]
        assert s041["section"] == s043["section"] == "89x6.0SHS"

        drawn_c1 = {e.expected for e in SARSFIELD_EXPECTATIONS["structure"]
                    if e.mark == MARK_C1 and e.field == "section"}
        assert drawn_c1 == {"89x6 SHS"}, drawn_c1

        # The CAPTURE's own C1 value is the recorded misread (89x5), not evidence either way.
        for _, page_number in SCHEDULE_PAGES:
            assert _members(_page("structure", page_number), MARK_C1)[0]["section"] == "89x5 SHS"

    def test_the_scorecard_never_silently_equates_the_section_spellings(self):
        """The shared comparison rule folds case and whitespace; it is not a section
        canonicaliser. `89x6 SHS` and `89x6.0SHS` name the same nominal section to a reader, but
        the scorecard does NOT report them as one value — so no comparison path can silently join
        the fabrication marks to the schedule.

        If either assertion ever becomes True, that change must be reviewed for whether a section
        match can now reach an association; nothing in this test authorises it.
        """
        assert agrees("89x6 SHS", "89x6.0SHS", "section") is False
        assert agrees("89x6 SHS", "89x5 SHS", "section") is False

    def test_correcting_c1_to_the_drawn_section_still_creates_no_membership(self):
        """Correct the column schedule to the DRAWING's own value on every sheet — not to the
        capture's misread — and the fabrication marks are still unresolved. No source row names
        041/043 together with C1 or A006, and neither mark states an assembly."""
        documents = {kind: _load(kind) for kind in CAPTURE_FILES}
        for page in documents["structure"]:
            for row in page.get("raw_members") or []:
                if row.get("mark") == MARK_C1:
                    row["section"] = "89x6 SHS"
        corrected = [page for kind in CAPTURE_FILES for page in documents[kind]]

        # The correction is exactly the drawn value, one row per schedule sheet.
        for sheet, page_number in SCHEDULE_PAGES:
            page = next(p for p in documents["structure"]
                        if p.get("page_number") == page_number)
            rows = [r for r in page.get("raw_members") or [] if r.get("mark") == MARK_C1]
            assert len(rows) == 1 and rows[0]["section"] == "89x6 SHS", sheet

        # It creates no cross-reference, in either direction.
        for page in corrected:
            for row in page.get("raw_members") or []:
                values = {v for v in row.values() if isinstance(v, str)}
                if MARK_C1 in values:
                    assert MARK_041 not in values and MARK_043 not in values
                if row.get("mark") in (MARK_041, MARK_043):
                    assert MARK_C1 not in values and ASSEMBLY_A006 not in values

        for mark in (MARK_041, MARK_043):
            assert stated_references(mark, corrected) == ()
            result = assembly_membership_across_pages(mark, corrected)
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_detail_30_names_the_column_mark_not_a_fabrication_mark(self):
        """Detail 30 draws the 89x6 SHS and annotates it `(C1)` — the schedule's COLUMN mark.
        It never names 041 or 043; its captured connection names no members; no assembly is
        stated. The 89x6 family match is therefore not a link to either fabrication mark."""
        page = _page("structure", 12)
        connection = next(c for c in page["raw_connections"]
                          if c.get("detail_reference") == "30/S102")
        assert connection["connects_members"] == []
        blob = json.dumps(connection)
        for absent in (f'"{MARK_041}"', f'"{MARK_043}"', f'"{ASSEMBLY_A006}"'):
            assert absent not in blob

        pinned = [e for e in SARSFIELD_EXPECTATIONS["structure"]
                  if e.mark == "30/S102" and e.field == FIELD_DETAIL_CONTENT]
        assert len(pinned) == 1
        assert "89x6 SHS (C1)" in pinned[0].expected
        assert MARK_041 not in pinned[0].expected and MARK_043 not in pinned[0].expected


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
