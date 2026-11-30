"""Tests for app/cad_engine/plan_seat_scaling.py (Q1 / Q12, 30 Nov 2026)."""
import os
import pytest
from app.cad_engine import plan_seat_scaling as S

K = 25.4 / 72.0 * 10
GREY = (0.67, 0.67, 0.67)
RED = (0.66, 0.06, 0.01)
WIN = (0.0, 0.0, 400.0, 300.0)
OK = {"E-27": "test answer", "E-26": "test answer"}


def rect(x0, y0, x1, y1, fill):
    return {"rect": (x0, y0, x1, y1), "fill": fill}


def wall(x0=100.0, w=53.8):
    t = 8.5
    return [rect(x0, 150, x0 + t, 204, GREY), rect(x0 + w - t, 150, x0 + w, 204, GREY),
            rect(x0 + t, 150, x0 + w - t, 204, (0.8, 0.8, 0.8))]


def beam_from_left(end_x):
    return [rect(10, 100, end_x, 105, RED), rect(10, 100, end_x, 105, RED)]


def beam_from_right(end_x):
    return [rect(end_x, 100, 390, 105, RED)]


def test_mm_per_point():
    assert S.mm_per_point("1:10") == pytest.approx(K)
    assert S.mm_per_point(" 1 : 20 ") == pytest.approx(K * 2)
    for bad in (None, "", "1:0", "10", "1:x", 5):
        assert S.mm_per_point(bad) is None


def test_beam_from_left_end_inside_wall():
    d = wall() + beam_from_left(100 + 45.2)
    r = S.scale_seat("E-27", "1:10", WIN, d, approved=OK)
    assert r.status == S.STATUS_SCALED and r.display == S.DISPLAY_ORANGE and r.confirmed is False
    assert r.seat_mm == pytest.approx(45.2 * K, abs=0.1)
    assert r.suggested_mm == 160 and r.wall_mm == pytest.approx(53.8 * K, abs=0.1)
    assert "UNCONFIRMED" in r.text() and "SCALED" in r.text()


def test_beam_from_right_mirror():
    d = wall() + beam_from_right(100 + 53.8 - 45.2)
    r = S.scale_seat("E-27", "1:10", WIN, d, approved=OK)
    assert r.status == S.STATUS_SCALED and r.suggested_mm == 160


def test_full_wall_seat():
    d = wall() + beam_from_left(100 + 53.8)
    r = S.scale_seat("E-26", "1:10", WIN, d, approved=OK)
    assert r.suggested_mm == 190


def test_rounding_to_ten():
    d = wall() + beam_from_left(100 + 20.0)       # 70.56 mm
    assert S.scale_seat("E-27", "1:10", WIN, d, approved=OK).suggested_mm == 70


def test_scale_changes_result():
    d = wall() + beam_from_left(100 + 45.2)
    assert S.scale_seat("E-27", "1:20", WIN, d, approved=OK).seat_mm == pytest.approx(45.2 * K * 2, abs=0.2)


def test_unapproved_detail_refused():
    d = wall() + beam_from_left(145)
    r = S.scale_seat("E-08", "1:10", WIN, d, approved=OK)
    assert r.status == S.STATUS_NOT_ESTABLISHED and "NO NAMED ANSWER" in r.reason and r.seat_mm is None


def test_default_approved_is_e27_e26_only():
    assert set(S.APPROVED) == {"E-27", "E-26"}
    assert "u_9vsyqxH4_V8f1EcQwbvGXw" in S.APPROVED["E-27"] and "u_9vsyqxH4_V8f1EcQwbvGXw" in S.APPROVED["E-26"]


def test_printed_seat_always_wins():
    d = wall() + beam_from_left(145)
    ep = {"status": "PRINTED_ON_PLAN", "kind": "seat", "mm": 200}
    r = S.scale_seat("E-27", "1:10", WIN, d, ep, approved=OK)
    assert r.status == S.STATUS_NOT_ESTABLISHED and "PRINTED" in r.reason


def test_not_established_end_position_is_scaled():
    d = wall() + beam_from_left(145)
    ep = {"status": "NOT_ESTABLISHED", "kind": "seat"}
    assert S.scale_seat("E-27", "1:10", WIN, d, ep, approved=OK).status == S.STATUS_SCALED


@pytest.mark.parametrize("drawings,frag", [
    ([], "NO BLOCK WALL"),
    (wall(), "NO STEEL BEAM"),
    (wall() + [rect(10, 100, 390, 105, RED)], "CANNOT BE TOLD"),            # neither extreme in the wall
    (wall() + [rect(110, 100, 140, 105, RED)], "CANNOT BE TOLD"),           # both inside
])
def test_unmeasurable_is_not_established(drawings, frag):
    r = S.scale_seat("E-27", "1:10", WIN, drawings, approved=OK)
    assert r.status == S.STATUS_NOT_ESTABLISHED and frag in r.reason and r.suggested_mm is None
    assert r.text().startswith("SEAT NOT SCALED")


def test_bad_scale_refused():
    d = wall() + beam_from_left(145)
    assert "SCALE" in S.scale_seat("E-27", "NTS", WIN, d, approved=OK).reason


def test_shapes_outside_window_ignored():
    d = wall() + beam_from_left(145) + [rect(500, 100, 600, 105, RED), rect(500, 150, 508, 204, GREY)]
    assert S.scale_seat("E-27", "1:10", WIN, d, approved=OK).suggested_mm == 160


def test_label_boxes_and_other_fills_ignored():
    d = wall() + beam_from_left(145) + [rect(100, 150, 110, 160, GREY),            # too short to be a shell
                                        rect(100, 150, 200, 204, (1, 1, 1))]       # white label box
    assert S.scale_seat("E-27", "1:10", WIN, d, approved=OK).suggested_mm == 160


def test_result_never_confirmed_or_fact():
    d = wall() + beam_from_left(145)
    r = S.scale_seat("E-27", "1:10", WIN, d, approved=OK)
    assert r.confirmed is False and r.status == "OBSERVED_SCALED" and "10 mm UNDER" in r.limits


def test_nothing_imports_it():
    root = os.path.join(os.path.dirname(__file__), "..", "app")
    hits = []
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(".py") and f != "plan_seat_scaling.py":
                if "plan_seat_scaling" in open(os.path.join(dp, f), encoding="utf-8").read():
                    hits.append(f)
    assert hits == []


PDF = os.path.expanduser("~/mnt/Blair docs/49 Victoria Ave/MDS CONSTRUCTION PLANS/Archive/Revised Sheets 7:8:19.pdf")


@pytest.mark.skipif(not os.path.exists(PDF), reason="Victoria plans not on this machine")
def test_real_victoria_plan():
    pytest.importorskip("pymupdf")
    from app.cad_engine.plan_detail_reader import read_pdf
    pages = read_pdf(PDF, [1, 2])
    got = S.read_pdf_seat_scalings(PDF, {1: pages[0].details, 2: pages[1].details})
    by = {g.detail_id: g for g in got}
    assert by["E-27"].suggested_mm == 160 and by["E-26"].suggested_mm == 190
    assert by["E-27"].wall_mm == pytest.approx(190, abs=1) == pytest.approx(by["E-26"].wall_mm, abs=1)
    assert by["E-08"].status == S.STATUS_NOT_ESTABLISHED and "NO NAMED ANSWER" in by["E-08"].reason
    assert by["E-06"].status == S.STATUS_NOT_ESTABLISHED          # printed 200 wins
    assert all(g.confirmed is False for g in got)
