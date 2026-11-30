"""Weld symbols printed as graphics on the MDS plan details (``plan_weld_symbols``)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.cad_engine import plan_weld_symbols as W

BLUE = (0.3, 0.6, 1.0)
TEXT_BLUE = 0x40A5FF


def _circle(cx, cy, r=2.85, colour=BLUE):
    pts = [(cx + r, cy), (cx, cy + r), (cx - r, cy), (cx, cy - r)]
    items = [("c", pts[i], pts[i], pts[i], pts[(i + 1) % 4]) for i in range(4)]
    return {"color": colour, "rect": (cx - r, cy - r, cx + r, cy + r), "items": items}


def _line(p, q, colour=BLUE):
    return {"color": colour, "rect": (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])),
            "items": [("l", p, q)]}


def _symbol(cx=100.0, cy=200.0, size="6", triangle=True, circle=True, leader=True):
    """A symbol like the E-07 one: leader up-left to an arrow tip, circle at the elbow, a triangle and
    the size number to the right of the circle."""
    d, t = [], []
    if circle:
        d.append(_circle(cx, cy))
    if leader:
        d.append(_line((cx - 20, cy - 22), (cx, cy)))
    d.append(_line((cx, cy), (cx + 30, cy)))                       # reference line
    if triangle:
        d += [_line((cx + 12, cy - 5.6), (cx + 17.6, cy)), _line((cx + 6, cy), (cx + 12, cy - 5.6)),
              _line((cx + 6, cy), (cx + 17.6, cy))]
    t.append({"text": size, "bbox": (cx + 20, cy - 8, cx + 25, cy), "color": TEXT_BLUE})
    return t, d


def test_reads_size_fillet_all_round_and_tip():
    texts, drawings = _symbol()
    (s,) = W.read_weld_symbols(texts, drawings, {"E-07": (0, 0, 500, 500)})
    assert (s.detail_id, s.size_mm, s.kind, s.all_round) == ("E-07", 6.0, "fillet", True)
    assert s.arrow_tip == (80.0, 178.0)
    assert s.status == W.STATUS_SYMBOL_PRINTED == "WELD_SYMBOL_PRINTED_ON_PLAN"
    assert s.flags == ()


def test_side_joint_and_length_are_never_read():
    texts, drawings = _symbol()
    (s,) = W.read_weld_symbols(texts, drawings)
    assert (s.side, s.joins, s.length) == (W.NOT_ESTABLISHED,) * 3
    assert "SIDE, JOINT AND LENGTH NOT ESTABLISHED" in s.text()
    assert s.text().startswith("6 mm FILLET ALL ROUND, SYMBOL PRINTED")


def test_no_triangle_means_type_not_established_not_fillet():
    texts, drawings = _symbol(triangle=False)
    (s,) = W.read_weld_symbols(texts, drawings)
    assert s.kind == W.NOT_ESTABLISHED
    assert "NO FILLET TRIANGLE FOUND BESIDE THE NUMBER" in s.flags


def test_no_circle_means_not_all_round_and_flagged():
    texts, drawings = _symbol(circle=False)
    (s,) = W.read_weld_symbols(texts, drawings)
    assert s.all_round is False and s.arrow_tip is None
    assert "NO ALL-ROUND CIRCLE FOUND" in s.flags


def test_missing_leader_is_flagged_and_has_no_tip():
    texts, drawings = _symbol(leader=False)
    (s,) = W.read_weld_symbols(texts, drawings)
    assert s.all_round is True and s.arrow_tip is None
    assert "NO LEADER FOUND AT THE CIRCLE" in s.flags


@pytest.mark.parametrize("text", ["6mm", "x", "", "0", "-6", "6 6"])
def test_only_a_positive_lone_number_is_a_size(text):
    texts, drawings = _symbol(size=text)
    assert W.read_weld_symbols(texts, drawings) == []


def test_black_number_is_not_a_weld_size():
    texts, drawings = _symbol()
    texts[0]["color"] = 0
    assert W.read_weld_symbols(texts, drawings) == []


def test_other_colour_strokes_are_ignored():
    texts, _ = _symbol()
    _, drawings = _symbol()
    for d in drawings:
        d["color"] = (1.0, 0.0, 0.0)
    (s,) = W.read_weld_symbols(texts, drawings)
    assert s.kind == W.NOT_ESTABLISHED and s.all_round is False


def test_far_away_symbol_parts_do_not_belong_to_the_number():
    texts, drawings = _symbol()
    texts[0]["bbox"] = (900, 900, 905, 908)
    (s,) = W.read_weld_symbols(texts, drawings)
    assert s.all_round is False and s.kind == W.NOT_ESTABLISHED


def test_detail_id_is_none_when_no_window_or_two_windows_hold_the_number():
    texts, drawings = _symbol()
    assert W.read_weld_symbols(texts, drawings, {"E-01": (0, 0, 10, 10)})[0].detail_id is None
    two = {"E-01": (0, 0, 500, 500), "E-02": (50, 50, 400, 400)}
    assert W.read_weld_symbols(texts, drawings, two)[0].detail_id is None


def test_two_symbols_are_both_read_in_page_order():
    t1, d1 = _symbol(100, 200)
    t2, d2 = _symbol(300, 600, size="8")
    sym = W.read_weld_symbols(t2 + t1, d2 + d1)
    assert [s.size_mm for s in sym] == [6.0, 8.0]
    assert [s.all_round for s in sym] == [True, True]


@pytest.mark.parametrize("colour,expected", [
    ((0.3, 0.6, 1.0), True), (0x40A5FF, True), ((0, 0, 0), False), ((1, 0, 0), False), (0, False),
    (True, False), ("blue", False), (None, False), ((0.3, 0.6), False), ((0.9, 0.9, 1.0), False),
    ((0.8, 0.6, 1.0), False), ((0.3, 0.2, 1.0), False), ((0.3, 0.9, 1.0), False), ((0.3, 0.6, 0.8), False)])
def test_symbol_blue(colour, expected):
    assert W.is_symbol_blue(colour) is expected


def test_shop_data_is_not_an_input():
    src = Path(W.__file__).read_text().lower()
    assert "shop_set" not in src and "fabrication solutions" not in src


# --- the real plans ---------------------------------------------------------------------------------
def _find(pattern_root, name):
    for root in (Path(os.environ.get("STEELSPEC_BLAIR_DOCS", "/nonexistent")), Path.home() / "mnt" / "Blair docs",
                 Path.home() / "Documents" / "Blair docs", Path("/mnt/user-data/uploads")):
        if root.exists():
            for p in root.glob(f"**/{name}"):
                return p
    return None


PLAN_2020 = _find(None, "A-12 & A-16 22_1_20.pdf")
PLAN_2019 = _find(None, "Revised Sheets 7:8:19.pdf")


def _symbols(pdf, pages):
    pytest.importorskip("pymupdf")
    from app.cad_engine.plan_detail_reader import read_pdf
    readings = read_pdf(str(pdf), pages)
    windows = {p: {d.detail_id: d.window for d in r.details} for p, r in zip(pages, readings)}
    return W.read_pdf_weld_symbols(str(pdf), pages, windows)


@pytest.mark.skipif(PLAN_2020 is None, reason="Victoria A-12 and A-16 (22 Jan 2020 issue) not available")
def test_victoria_2020_issue_prints_five_six_mm_fillet_symbols():
    found = _symbols(PLAN_2020, [0, 1])
    flat = [(p, s.detail_id, s.size_mm, s.kind, s.all_round) for p, syms in found.items() for s in syms]
    assert flat == [(0, "E-07", 6.0, "fillet", True), (0, "E-07", 6.0, "fillet", True),
                    (1, "E-09", 6.0, "fillet", True), (1, "E-09", 6.0, "fillet", True),
                    (1, "E-21", 6.0, "fillet", True)]
    assert all(s.arrow_tip is not None and not s.flags for syms in found.values() for s in syms)


@pytest.mark.skipif(PLAN_2019 is None, reason="Victoria revised sheets 7/8/19 not available")
def test_victoria_2019_issue_prints_four_symbols_and_none_on_e21():
    found = _symbols(PLAN_2019, [1, 2])
    ids = [s.detail_id for syms in found.values() for s in syms]
    assert ids == ["E-07", "E-07", "E-09", "E-09"]
