"""A letter-suffixed detail tag (E-06B) is its own detail, never a variant of E-06.

Found on 23 Nov while surveying the real Victoria details: the reader skipped the printed detail
E-06B (200UC butt welded to 310UC) and linked its bubble to E-06 by stripping the "B", so a
butt-welded beam end read "SEAT 200 PRINTED".  These tests pin the exact-tag rule.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.cad_engine import plan_beam_end_links as L
from app.cad_engine import plan_detail_reader as R
from app.cad_engine.plan_detail_reader import PlanDetail, PlanItem


def ln(text, x, y, size=11.0, w=60.0):
    return R.TextLine(x, y, x + w, y + size, text, size)


def _e06():
    """E-06 as printed on Victoria A-12: a number above the word Seating."""
    return [ln("E-06", 600, 1568, 15.4), ln("A-12", 603, 1584, 15.4),
            ln("UC to Block Seating", 881, 1568, 15.4, 200), ln("1:10", 987, 1584, 15.4),
            ln("200", 774, 1261), ln("Seating", 767, 1271), ln("2/M16 Hold Down Bolts", 891, 1386, w=110),
            ln("Blockwork", 891, 1443), ln("Specified UC", 891, 1308)]


def _e06b():
    """E-06B on the same sheet: 200UC butt welded to 310UC, no seat, no bolt."""
    return [ln("E-06B", 600, 1100, 15.4), ln("A-12", 603, 1116, 15.4),
            ln("310UC to 200 UC - Butt Welded", 881, 1100, 15.4, 260), ln("1:10", 987, 1116, 15.4),
            ln("200UC Butt welded to 310UC", 800, 1000, w=150), ln("310 UC 158", 700, 900)]


def _bubble(tag, x):
    return [ln(tag, x, 700, 7.8, 17), ln("A-12", x, 709, 7.8, 17)]


def _page_lines(with_e06b=True):
    return (_e06() + (_e06b() if with_e06b else []) + _bubble("E-06", 1500) + _bubble("E-06B", 1600))


def test_suffixed_title_tag_is_read_as_its_own_detail():
    page = R.read_page(_page_lines())
    assert sorted(d.detail_id for d in page.details) == ["E-06", "E-06B"]
    by = {d.detail_id: d for d in page.details}
    assert (by["E-06B"].sheet, by["E-06B"].scale) == ("A-12", "1:10")
    assert by["E-06B"].end_position["status"] == R.STATUS_NOT_ESTABLISHED
    assert by["E-06"].end_position["mm"] == 200


def test_a_bubble_resolves_only_to_the_exact_printed_tag():
    page = R.read_page(_page_lines())
    R.resolve_bubbles([page])
    by = {d.detail_id: d for d in page.details}
    assert [b.detail_id for b in by["E-06"].bubbles] == ["E-06"]
    assert [b.detail_id for b in by["E-06B"].bubbles] == ["E-06B"]
    assert not page.unresolved_bubbles


def test_a_suffixed_bubble_with_no_such_detail_is_unresolved_not_linked_to_the_base():
    page = R.read_page(_page_lines(with_e06b=False))
    R.resolve_bubbles([page])
    assert [d.detail_id for d in page.details] == ["E-06"]
    assert [b.detail_id for b in page.unresolved_bubbles] == ["E-06B"]
    assert [b.detail_id for b in page.details[0].bubbles] == ["E-06"]


def test_every_unsuffixed_tag_still_reads_as_before():
    page = R.read_page(_e06() + _bubble("E-06", 1500))
    R.resolve_bubbles([page])
    assert [d.detail_id for d in page.details] == ["E-06"] and not page.unresolved_bubbles
    assert len(page.details[0].bubbles) == 1


def test_a_small_suffixed_tag_is_a_bubble_not_a_title():
    page = R.read_page(_bubble("E-06B", 1600))
    assert page.details == [] and [b.detail_id for b in page.bubbles] == ["E-06B"]


def _detail(detail_id, kind, status, mm=None):
    return PlanDetail(detail_id, "A-12", "1:10", 1, "t", (), None, (0, 0, 1, 1),
                      [], {"kind": kind, "status": status, "mm": mm}, [])


def test_link_takes_the_end_of_the_exact_detail_only():
    details = {("E-06", "A-12"): _detail("E-06", "seat", R.STATUS_PRINTED, 200)}
    link = L._link_for("E-06B", "A-12", 3.0, False, details)
    assert link.detail_id == "E-06B" and link.resolved is False
    assert link.end_status != R.STATUS_PRINTED and link.end_mm is None


def test_link_resolves_the_suffixed_detail_when_it_exists():
    details = {("E-06", "A-12"): _detail("E-06", "seat", R.STATUS_PRINTED, 200),
               ("E-06B", "A-12"): _detail("E-06B", "unknown", R.STATUS_NOT_ESTABLISHED)}
    link = L._link_for("E-06B", "A-12", 3.0, False, details)
    assert link.resolved is True and link.end_mm is None
    assert link.end_status == R.STATUS_NOT_ESTABLISHED


def test_link_to_unsuffixed_tag_is_unchanged():
    details = {("E-06", "A-12"): _detail("E-06", "seat", R.STATUS_PRINTED, 200)}
    link = L._link_for("E-06", "A-12", 3.0, False, details)
    assert link.resolved and link.end_mm == 200 and link.end_status == R.STATUS_PRINTED


def _find_plans():
    env = os.environ.get("STEELSPEC_VICTORIA_PLANS")
    if env and Path(env).exists():
        return Path(env)
    for root in (Path.home() / "mnt", Path.home() / "Documents", Path("/mnt/user-data/uploads")):
        for p in root.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf") if root.exists() else []:
            return p
    return None


@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_real_victoria_e06b_is_read_and_is_not_a_seat():
    pytest.importorskip("pymupdf")
    a12, a16 = R.read_pdf(str(_find_plans()), [1, 2])
    by = {d.detail_id: d for d in a12.details}
    assert "E-06B" in by and len(a12.details) == 8 and len(a16.details) == 15
    assert by["E-06B"].end_position["status"] == R.STATUS_NOT_ESTABLISHED
    assert by["E-06B"].end_position.get("mm") is None
    assert len(by["E-06B"].bubbles) == 1
    assert any("butt welded" in i.text.lower() for i in by["E-06B"].items)
    assert not a12.unresolved_bubbles and not a16.unresolved_bubbles
    assert by["E-06"].end_position["mm"] == 200


@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_real_victoria_no_beam_end_reads_a_seat_from_e06b():
    pytest.importorskip("pymupdf")
    pages = L.read_pdf_beam_ends(str(_find_plans()), [1, 2])
    seen = [(l.detail_id, l.end_status, l.end_mm) for p in pages for b in p.footprints
            for e in b.ends for l in e.links if l.detail_id == "E-06B"]
    assert seen, "the E-06B bubble must still be linked to a beam end"
    assert all(status != R.STATUS_PRINTED and mm is None for _id, status, mm in seen)
