"""Beam-end to E-xx detail links read from the drawn leader lines on an MDS plan (plans only)."""
from __future__ import annotations

import datetime
import os
from pathlib import Path

import pytest

from app.cad_engine import plan_beam_end_links as L
from app.cad_engine import shop_member_schedule as sched
from app.cad_engine.plan_detail_reader import Bubble, PlanDetail, STATUS_PRINTED, TextLine


def _circle(cx, cy, r):
    c = (cx + r, cy + r), (cx - r, cy + r), (cx - r, cy - r), (cx + r, cy - r)
    return [[(cx + r, cy), c[0], c[0], (cx, cy + r)],
            [(cx, cy + r), c[1], c[1], (cx - r, cy)],
            [(cx - r, cy), c[2], c[2], (cx, cy - r)],
            [(cx, cy - r), c[3], c[3], (cx + r, cy)]]


def _bubble(detail_id="E-06", at=(100.0, 100.0)):
    return Bubble(detail_id, "A-12", (at[0] - 6, at[1] - 3, at[0] + 6, at[1] + 3), 1)


def _detail(detail_id="E-06", kind="seat", status=STATUS_PRINTED, mm=200):
    d = PlanDetail(detail_id, "A-12", "1:10", 1, f"{detail_id} title", (), None, (0, 0, 1, 1))
    d.end_position = {"status": status, "kind": kind, **({"mm": mm} if mm is not None else {})}
    return d


def _label(text, x, y):
    return TextLine(x, y, x + 6, y + 6, text, 6.0)


def _geometry(*, marker=(140.0, 128.0), extra_footprints=(), with_leader=True):
    curves = _circle(100, 100, 12.8) + _circle(*marker, 8.4)
    segments = [(87.2, 100, 112.8, 100)]                        # the bubble's own diameter line
    if with_leader:
        segments += [(112.8, 100, 130, 100), (130, 100, marker[0], marker[1] - 8.0)]
    return dict(segments=segments, curves=curves,
                footprints=[(136.0, 128.0, 145.0, 300.0), *extra_footprints])


def _link(geo, labels=(), bubbles=None, details=None):
    return L.link_page_geometry(
        page_index=1, sheet="A-12", labels=list(labels),
        bubbles=bubbles if bubbles is not None else [_bubble()],
        details=details if details is not None else {("E-06", "A-12"): _detail()}, **geo)


def test_leader_is_followed_from_bubble_to_marker_to_beam_end():
    page = _link(_geometry(), [_label("B27: 310UC158", 147, 200)])
    assert (page.bubbles_found, page.bubbles_linked, page.unlinked_bubbles) == (1, 1, [])
    (beam,) = page.footprints
    assert beam.plan_name == "B27" and beam.name_basis == L.NAME_BY_PROXIMITY
    top, bottom = beam.ends
    assert top.side == "TOP" and not bottom.links
    (link,) = top.links
    assert (link.detail_id, link.resolved, link.ambiguous, link.status) == ("E-06", True, False, L.LEADER_DRAWN)
    assert link.end_kind == "seat" and link.end_mm == 200 and "SEAT 200 PRINTED" in link.text()


def test_a_leader_that_cannot_be_followed_is_reported_not_guessed():
    page = _link(_geometry(with_leader=False))
    assert page.bubbles_linked == 0 and "E-06" in page.unlinked_bubbles[0]
    assert all(not e.links for b in page.footprints for e in b.ends)


def test_a_marker_far_from_every_beam_end_is_unattached():
    geo = _geometry(marker=(400.0, 400.0))
    geo["segments"] = [(87.2, 100, 112.8, 100), (112.8, 100, 400.0, 392.0)]
    page = _link(geo)
    assert page.bubbles_linked == 1 and len(page.unattached_markers) == 1
    assert all(not e.links for b in page.footprints for e in b.ends)


def test_a_junction_keeps_every_candidate_and_marks_the_link_ambiguous():
    rival = (146.0, 134.0, 200.0, 143.0)          # another beam whose left end is beside the marker
    page = _link(_geometry(extra_footprints=[rival]))
    links = [l for b in page.footprints for e in b.ends for l in e.links]
    assert len(links) == 2 and all(l.ambiguous for l in links) and all("?" in l.text() for l in links)


def test_beam_name_needs_a_close_label_and_no_close_rival():
    geo = _geometry()
    assert _link(geo, [_label("B27: 310UC158", 147, 200)]).footprints[0].plan_name == "B27"
    assert _link(geo, [_label("B27: 310UC158", 147, 200), _label("B26: 310UC97", 147, 210)]
                 ).footprints[0].plan_name is None                          # two names equally close
    far = _link(geo, [_label("B27: 310UC158", 147, 340)]).footprints[0]
    assert far.plan_name is None and far.name_notes
    same = _link(geo, [_label("B27: 310UC158", 147, 200), _label("B27:", 147, 215)]).footprints[0]
    assert same.plan_name == "B27"                                           # the same name twice is no rival


def test_unresolved_detail_is_flagged():
    page = _link(_geometry(), [_label("B27: 310UC158", 147, 200)], details={})
    (link,) = page.footprints[0].ends[0].links
    assert not link.resolved and "DETAIL NOT FOUND" in link.text()


def _pages(*, detail=None, second_beam=False):
    geo = _geometry(extra_footprints=[(300.0, 128.0, 309.0, 300.0)] if second_beam else [])
    labels = [_label("B27: 310UC158", 147, 200)]
    if second_beam:
        labels.append(_label("B27: 310UC158", 311, 200))
    return [_link(geo, labels, details={("E-06", "A-12"): detail or _detail()})]


def test_table_for_a_plan_name_flags_every_gap_and_is_never_complete_for_these_inputs():
    table = L.beam_end_table(_pages(), "B27")
    assert not table.complete and any("END B: NO DETAIL BUBBLE" in i for i in table.issues)
    assert table.cell.startswith("A E-06") and "B NO DETAIL BUBBLE DRAWN" in table.cell


def test_table_flags_a_bolted_end_whose_position_is_not_dimensioned():
    bolted = _detail(kind="bolted_end", status="NOT_ESTABLISHED", mm=None)
    table = L.beam_end_table(_pages(detail=bolted), "B27")
    assert any("DOES NOT DIMENSION THE END POSITION" in i for i in table.issues)
    assert "BOLTED, SETBACK NOT DIMENSIONED" in table.cell


def test_table_flags_a_shared_name_and_a_missing_name_and_a_non_plan_name():
    shared = L.beam_end_table(_pages(second_beam=True), "b27")
    assert any("SHARED BY 2 BEAMS" in i for i in shared.issues) and shared.cell.startswith("2 BEAMS")
    assert L.beam_end_table(_pages(), "B99").cell == "NOT FOUND ON PLAN"
    shop_mark = L.beam_end_table(_pages(), "M040")
    assert not shop_mark.complete and "NOT A PLAN NAME" in shop_mark.issues[0]


def test_table_respects_the_sheet_filter():
    assert L.beam_end_table(_pages(), "B27", sheet="A-16").cell == "NOT FOUND ON PLAN"
    assert L.beam_end_table(_pages(), "B27", sheet="A-12").beams


def test_attach_end_details_copies_rows_and_adds_the_mapping():
    rows = [{"mark": "M1", "plan_name": "B27"}]
    out = L.attach_end_details(rows, _pages())
    assert "end_details" not in rows[0] and out[0]["end_details"]["plan_name"] == "B27"
    assert out[0]["end_details"]["basis"] == L.NAME_BY_PROXIMITY and out[0]["end_details"]["complete"] is False


# ----------------------------------------------------------------------------- the schedule
def _row(**over):
    base = {"mark": "B27", "run": "a", "printed_section": "310UC158", "resolved_section": "310UC158",
            "section_status": "FACT", "length_mm": 6269.0, "length_status": "FACT",
            "confidence": "HIGH", "quantity": None, "remarks": ""}
    base.update(over)
    return base


KW = dict(package_id="PKG", project_id="PRJ", issue_date=datetime.date(2026, 11, 20))


def test_schedule_without_end_details_is_unchanged():
    rows = [_row()]
    assert sched.schedule_status(rows) == "FOR ENGINEER APPROVAL — SCHEDULE COMPLETE"
    assert sched._layout(False, False) == (sched._WIDTHS, sched._HEADERS)
    assert sched._layout(True, False) == (sched._NAMED_WIDTHS, sched._NAMED_HEADERS)


def test_schedule_with_end_details_keeps_the_banner_and_shows_the_cell(tmp_path):
    rows = L.attach_end_details([_row(plan_name="B27", plate_keys=[])], _pages())
    assert sched.schedule_status(rows) == sched.BANNER_INCOMPLETE
    widths, headers = sched._layout(True, True)
    assert sum(widths) == sum(sched._NAMED_WIDTHS) and headers[-2] == "PLAN END DETAILS (A | B)"
    out = tmp_path / "s.pdf"
    sched.render_member_schedule(rows, out, **KW)
    data = out.read_bytes()
    assert b"NOT FOR FABRICATION" in data or b"FABRICATION" in data
    assert b"PLAN END DETAILS" in data


def test_a_complete_end_detail_row_alone_cannot_clear_the_banner_if_another_row_is_incomplete():
    ok = _row(end_details={"cell": "x", "complete": True, "issues": []})
    bad = _row(mark="B28", end_details={"cell": "y", "complete": False, "issues": ["z"]})
    assert sched.schedule_status([ok]) == "FOR ENGINEER APPROVAL — SCHEDULE COMPLETE"
    assert sched.schedule_status([ok, bad]) == sched.BANNER_INCOMPLETE


# ----------------------------------------------------------------------------- real plans
def _find_plans():
    env = os.environ.get("STEELSPEC_VICTORIA_PLANS")
    if env and Path(env).exists():
        return Path(env)
    for root in (Path.home() / "mnt", Path.home() / "Documents", Path("/mnt/user-data/uploads")):
        for p in root.glob("**/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7*8*19.pdf") if root.exists() else []:
            return p
    return None


@pytest.mark.skipif(_find_plans() is None, reason="Victoria MDS plans not available")
def test_victoria_a12_a16_real_links():
    pytest.importorskip("pymupdf")
    a12, a16 = L.read_pdf_beam_ends(str(_find_plans()), [1, 2])
    assert (a12.sheet, a12.bubbles_found, a12.bubbles_linked, a12.unlinked_bubbles) == ("A-12", 19, 19, [])
    assert (a16.sheet, a16.bubbles_found, a16.bubbles_linked, a16.unlinked_bubbles) == ("A-16", 39, 39, [])
    assert not a12.unattached_markers and len(a16.unattached_markers) == 3   # E-25 x2 and E-26 sit off any drawn beam end

    def ends(name, sheet="A-12"):
        pages = [a12, a16]
        return [[ [l.detail_id for l in e.links] for e in b.ends]
                for p in pages for b in p.footprints if b.plan_name == name and p.sheet == sheet]

    assert ends("B24") == [[["E-06"], ["E-06"]]]
    assert ends("B25") == [[["E-06"], ["E-02"]]]
    assert ends("B23") == [[["E-06"], ["E-04"]]]
    assert ends("B26") == [[["E-01"], ["E-06"]]]
    assert ends("B21") == [[["E-06"], ["E-06"]]]
    assert sorted(map(str, ends("B22"))) == sorted(map(str, [[[], []], [["E-06"], ["E-06"]]]))   # two beams, one without a marker
    table = L.beam_end_table([a12, a16], "B22", sheet="A-12")
    assert not table.complete and any("SHARED BY 2 BEAMS" in i for i in table.issues)
    assert any("NO DETAIL BUBBLE DRAWN" in i for i in table.issues)
    assert not L.beam_end_table([a12, a16], "B99").beams


def test_module_takes_no_shop_input():
    src = Path(L.__file__).read_text().lower()
    for word in ("fabrication solutions", "shop_set", "shop mark"):
        assert word not in src.replace("shop drawing", "")
