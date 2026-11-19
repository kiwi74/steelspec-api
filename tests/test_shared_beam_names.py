"""A row picks one beam when a plan name is shared only by a named person's choice (20 Nov 2026).

The plan prints a repeated beam's name at every repeat.  Nothing here guesses which one a schedule
row is: every beam has an address (``ref``), the candidates are listed for a person, and a choice is
used only when it says who made it and points at a beam of that name on that sheet.
"""
from __future__ import annotations

import json

import pytest

from app.cad_engine import plan_beam_end_links as L
from app.cad_engine import shop_member_schedule as sched
from tests.test_plan_beam_end_links import (
    KW, _detail, _find_plans, _geometry, _label, _link, _pages, _row,
)

FIRST = "A-12:B27@140,214"      # the beam with the E-06 bubble at its top end
SECOND = "A-12:B27@304,214"     # the repeat of the same name, no bubble drawn


def _refs(pages):
    return [b.ref for p in pages for b in p.footprints]


def test_every_footprint_has_an_address_made_of_sheet_name_and_centre():
    assert _refs(_pages()) == [FIRST]
    assert _refs(_pages(second_beam=True)) == [FIRST, SECOND]


def test_an_unnamed_beam_and_a_sheetless_page_still_get_an_address():
    page = _link(_geometry(), [])                       # no label beside the beam
    assert [b.ref for b in page.footprints] == ["A-12:?@140,214"]
    page.footprints[0].__class__  # frozen dataclass: the address is derived, never stored
    bare = L.link_page_geometry(page_index=4, sheet=None, labels=[], bubbles=[], details={},
                                **_geometry(with_leader=False))
    assert bare.footprints[0].ref == "p5:?@140,214"


def test_the_same_name_on_two_sheets_has_two_different_addresses():
    a12 = _link(_geometry(), [_label("B27: 310UC158", 147, 200)])
    a16 = L.link_page_geometry(page_index=2, sheet="A-16", labels=[_label("B27: 310UC158", 147, 200)],
                               bubbles=[], details={}, **_geometry(with_leader=False))
    assert a12.footprints[0].ref != a16.footprints[0].ref
    assert a16.footprints[0].ref.startswith("A-16:B27@")


# ------------------------------------------------------------------------------ the choices
def test_shared_name_choices_lists_every_candidate_and_picks_none():
    choices = L.shared_name_choices(_pages(second_beam=True))
    assert len(choices) == 1
    only = choices[0]
    assert (only["sheet"], only["plan_name"], only["beams"]) == ("A-12", "B27", 2)
    assert [c["ref"] for c in only["candidates"]] == [FIRST, SECOND]
    assert only["candidates"][0]["end_a"].startswith("E-06") and only["candidates"][1]["end_a"] == "NO DETAIL BUBBLE DRAWN"
    assert only["candidates"][0]["runs"] == "vertically"
    assert "selected" not in json.dumps(only).lower()


def test_a_name_on_one_beam_is_not_a_shared_name_and_the_sheet_filter_applies():
    assert L.shared_name_choices(_pages()) == []
    assert L.shared_name_choices(_pages(second_beam=True), sheet="A-16") == []
    assert L.shared_name_choices(_pages(second_beam=True), sheet="A-12")


# ------------------------------------------------------------------------------ a choice is used
def test_a_named_choice_narrows_the_table_to_that_beam():
    pages = _pages(second_beam=True)
    shared = L.beam_end_table(pages, "B27")
    assert len(shared.beams) == 2 and any("SHARED BY 2 BEAMS" in i for i in shared.issues)
    chosen = L.beam_end_table(pages, "B27", beam_ref=SECOND, selected_by="Blair Ashton")
    assert [b.ref for b in chosen.beams] == [SECOND]
    assert not any("SHARED" in i for i in chosen.issues)
    assert chosen.cell == "A NO DETAIL BUBBLE DRAWN | B NO DETAIL BUBBLE DRAWN"
    assert chosen.selection == {"ref": SECOND, "selected_by": "Blair Ashton", "basis": L.BEAM_SELECTED}
    first = L.beam_end_table(pages, "B27", beam_ref=FIRST, selected_by="Blair Ashton")
    assert first.cell.startswith("A E-06")


def test_a_choice_is_a_label_not_a_confirmation():
    pages = _pages(second_beam=True)
    table = L.beam_end_table(pages, "B27", beam_ref=FIRST, selected_by="Blair Ashton")
    dumped = json.dumps(table.as_mapping())
    for word in ("CONFIRMED", "FACT", "VERIFIED"):
        assert word not in dumped
    assert "authority not verified" in dumped


def test_a_choice_on_a_name_with_one_beam_is_used_when_it_agrees():
    table = L.beam_end_table(_pages(), "B27", beam_ref=FIRST, selected_by="Chad Sunde")
    assert table.selection and [b.ref for b in table.beams] == [FIRST]


# ------------------------------------------------------------------------------ a choice is refused
@pytest.mark.parametrize("who", [None, "", "   ", 7, ["Blair"]])
def test_a_choice_with_no_named_person_is_not_used(who):
    pages = _pages(second_beam=True)
    table = L.beam_end_table(pages, "B27", beam_ref=FIRST, selected_by=who)
    assert table.selection is None and len(table.beams) == 2
    assert any("NOT WHO CHOSE IT" in i for i in table.issues)
    assert any("SHARED BY 2 BEAMS" in i for i in table.issues)


@pytest.mark.parametrize("ref", [
    "A-12:B27@141,214",           # a beam moved by a point (re-issued sheet): the address misses
    "A-16:B27@140,214",           # right place, wrong sheet
    "A-12:B28@140,214",           # right place, wrong name
    "B27", "garbage", "A-12:B27@", "a-12:b27@140,214",
])
def test_a_ref_that_is_not_a_beam_of_that_name_on_that_sheet_is_not_used(ref):
    table = L.beam_end_table(_pages(second_beam=True), "B27", beam_ref=ref, selected_by="Blair Ashton")
    assert table.selection is None and len(table.beams) == 2
    assert any("CHOICE NOT USED" in i for i in table.issues)


def test_a_ref_for_another_beam_name_is_not_used_on_this_row():
    geo = _geometry(extra_footprints=[(300.0, 128.0, 309.0, 300.0)])
    labels = [_label("B27: 310UC158", 147, 200), _label("B28: 310UC158", 311, 200)]
    pages = [_link(geo, labels)]
    other = pages[0].footprints[1].ref
    assert other.startswith("A-12:B28@")
    table = L.beam_end_table(pages, "B27", beam_ref=other, selected_by="Blair Ashton")
    assert table.selection is None and [b.plan_name for b in table.beams] == ["B27"]
    assert any("CHOICE NOT USED" in i for i in table.issues)


def test_a_blank_ref_is_treated_as_no_choice():
    table = L.beam_end_table(_pages(second_beam=True), "B27", beam_ref="  ", selected_by="Blair Ashton")
    assert table.selection is None and not any("CHOICE NOT USED" in i for i in table.issues)


# ------------------------------------------------------------------------------ rows
def test_attach_end_details_uses_the_row_keys_and_leaves_the_input_alone():
    rows = [{"mark": "M1", "plan_name": "B27", "plan_beam_ref": SECOND, "plan_beam_ref_by": "Blair Ashton"},
            {"mark": "M2", "plan_name": "B27", "plan_beam_ref": FIRST, "plan_beam_ref_by": "Blair Ashton"}]
    out = L.attach_end_details(rows, _pages(second_beam=True))
    assert "end_details" not in rows[0]
    assert [r["end_details"]["selection"]["ref"] for r in out] == [SECOND, FIRST]
    assert out[0]["end_details"]["cell"] != out[1]["end_details"]["cell"]


def test_two_rows_cannot_claim_one_beam():
    rows = [{"mark": "M1", "plan_name": "B27", "plan_beam_ref": FIRST, "plan_beam_ref_by": "Blair Ashton"},
            {"mark": "M2", "plan_name": "B27", "plan_beam_ref": FIRST, "plan_beam_ref_by": "Blair Ashton"},
            {"mark": "M3", "plan_name": "B27", "plan_beam_ref": SECOND, "plan_beam_ref_by": "Blair Ashton"}]
    out = L.attach_end_details(rows, _pages(second_beam=True))
    for i in (0, 1):
        details = out[i]["end_details"]
        assert details["complete"] is False
        assert any("CHOSE THE SAME BEAM" in x for x in details["issues"])
    assert not any("CHOSE THE SAME BEAM" in x for x in out[2]["end_details"]["issues"])


def _seated_pages():
    """Two beams printed B9 with a printed seat at both ends of each (so each is complete alone)."""
    def beam(x):
        link = L.BeamEndLink("E-06", "A-12", True, 1.0, False, "seat", "seat",
                             L.STATUS_PRINTED, 200.0)
        ends = (L.FootprintEnd("TOP", (x, 0.0), (link,)), L.FootprintEnd("BOTTOM", (x, 90.0), (link,)))
        return L.BeamFootprint(1, "A-12", (x - 3, 0.0, x + 3, 90.0), "B9", L.NAME_BY_PROXIMITY, (), ends)
    page = L.PageBeamEnds(page_index=1, sheet="A-12")
    page.footprints = [beam(100.0), beam(200.0)]
    return [page]


def test_a_chosen_beam_with_a_printed_seat_at_both_ends_is_complete():
    pages = _seated_pages()
    ref = pages[0].footprints[0].ref
    shared = L.beam_end_table(pages, "B9")
    assert shared.complete is False and any("SHARED BY 2 BEAMS" in i for i in shared.issues)
    chosen = L.beam_end_table(pages, "B9", beam_ref=ref, selected_by="Blair Ashton")
    assert chosen.complete is True and chosen.issues == ()


def test_two_rows_claiming_one_complete_beam_are_both_made_incomplete():
    pages = _seated_pages()
    ref = pages[0].footprints[0].ref
    other = pages[0].footprints[1].ref
    rows = [{"mark": "M1", "plan_name": "B9", "plan_beam_ref": ref, "plan_beam_ref_by": "Blair Ashton"},
            {"mark": "M2", "plan_name": "B9", "plan_beam_ref": ref, "plan_beam_ref_by": "Blair Ashton"},
            {"mark": "M3", "plan_name": "B9", "plan_beam_ref": other, "plan_beam_ref_by": "Blair Ashton"}]
    out = L.attach_end_details(rows, pages)
    assert [r["end_details"]["complete"] for r in out] == [False, False, True]


# ------------------------------------------------------------------------------ the schedule
def test_the_schedule_names_the_chosen_beam_and_keeps_the_banner(tmp_path):
    base = [_row(plan_name="B27", plate_keys=[], plan_beam_ref=SECOND, plan_beam_ref_by="Blair Ashton")]
    rows = L.attach_end_details(base, _pages(second_beam=True))
    assert sched.schedule_status(rows) == sched.BANNER_INCOMPLETE
    notes = sched._end_detail_notes(rows)
    assert any("A NAMED PERSON CHOSE" in n and "NOT CONFIRMED" in n for n in notes)
    assert any(f"IS {SECOND}, CHOSEN BY Blair Ashton" in n for n in notes)
    out = tmp_path / "s.pdf"
    sched.render_member_schedule(rows, out, **KW)
    assert out.stat().st_size > 1000


def test_the_schedule_shows_no_choice_note_when_no_row_made_one():
    rows = L.attach_end_details([_row(plan_name="B27", plate_keys=[])], _pages())
    assert not any("CHOSEN" in n for n in sched._end_detail_notes(rows))


def test_many_chosen_beams_are_summarised_not_truncated():
    rows = L.attach_end_details(
        [_row(mark=f"M{i}", plan_name="B27", plan_beam_ref=FIRST, plan_beam_ref_by="Blair Ashton")
         for i in range(5)], _pages())
    notes = [n for n in sched._end_detail_notes(rows) if n.startswith("BEAM")]
    assert len([n for n in notes if n.startswith("BEAM CHOSEN")]) == 3
    assert any(n.startswith("BEAMS CHOSEN: 5 IN ALL") for n in notes)


# ------------------------------------------------------------------------------ real plans
@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_victoria_shared_names_and_a_choice():
    pytest.importorskip("pymupdf")
    pages = L.read_pdf_beam_ends(str(_find_plans()), [1, 2])
    counts = {(c["sheet"], c["plan_name"]): c["beams"] for c in L.shared_name_choices(pages)}
    assert counts == {("A-12", "B20"): 2, ("A-12", "B22"): 2, ("A-16", "B15"): 2,
                      ("A-16", "B2"): 5, ("A-16", "B4"): 2}
    every = _refs(pages)
    assert len(every) == len(set(every))                         # an address names one beam
    b22 = next(c for c in L.shared_name_choices(pages) if c["plan_name"] == "B22")
    seats = next(c for c in b22["candidates"] if c["end_a"].startswith("E-06"))
    table = L.beam_end_table(pages, "B22", sheet="A-12", beam_ref=seats["ref"], selected_by="Blair Ashton")
    assert table.complete is True and len(table.beams) == 1
    assert table.cell == "A E-06 (SEAT 200 PRINTED) | B E-06 (SEAT 200 PRINTED)"
    other = next(c for c in b22["candidates"] if c is not seats)
    blank = L.beam_end_table(pages, "B22", sheet="A-12", beam_ref=other["ref"], selected_by="Blair Ashton")
    assert not blank.complete and any("NO DETAIL BUBBLE DRAWN" in i for i in blank.issues)
