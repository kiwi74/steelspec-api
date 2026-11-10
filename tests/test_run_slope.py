"""Slope and apex: a plan length is withheld unless the pitch is printed or confirmed; apex runs become two pieces."""
from __future__ import annotations

import copy
import math
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.end_connection_deductions import empty_table, table_from_mapping, template_mapping  # noqa: E402
from app.cad_engine.member_run_sheets import build_run_sheets  # noqa: E402
from app.cad_engine.run_slope import SlopeRefused, apply_slopes, pitch_is_usable, true_length  # noqa: E402


def _entry(instance, length=6000):
    return {"instance": instance, "mark": "B2", "schedule_section": "200UB30", "sheet": "S102",
            "start_mm": {"x": 0, "y": 0}, "end_mm": {"x": length, "y": 0}, "scaled_length_mm": length,
            "status": "SCALED_UNCONFIRMED", "confidence": "HIGH", "tolerance_mm": 60}


REG = {"entries": [_entry("R1"), _entry("R2"), _entry("FLAT")]}
CLS = {"ends": {"R2": {"start": {"type": "TIMBER_FRAMING", "basis": "PRINTED_DETAIL", "evidence": "Detail 1/S1 x"},
                       "end": {"type": "STEEL_BEAM_WEB_CLEAT", "basis": "PRINTED_DETAIL", "evidence": "Detail 2/S1 x"}}}}
PRINTED = {"pitch_deg": 30, "basis": "PRINTED", "source": "S301 SECTION A"}


def test_true_length_is_plan_over_cos():
    assert true_length(3000, 60) == pytest.approx(6000)
    assert true_length(3000, 0) == 3000
    with pytest.raises(SlopeRefused):
        true_length(0, 30)


@pytest.mark.parametrize("slope,ok", [
    (PRINTED, True),
    ({"pitch_deg": 30, "basis": "FABRICATOR_ANSWER", "confirmed_by": "Blair Ashton", "confirmed_on": "2026-11-12"}, True),
    ({"pitch_deg": 30, "basis": "HYPOTHESIS"}, False),
    ({"pitch_deg": 30, "basis": "PRINTED"}, False),                       # no source
    ({"pitch_deg": 30, "basis": "ENGINEER_ANSWER"}, False),               # nobody named
    ({"pitch_deg": None, "basis": "PRINTED", "source": "S301"}, False),
    ({"pitch_deg": 85, "basis": "PRINTED", "source": "S301"}, False),
    ({"pitch_deg": True, "basis": "PRINTED", "source": "S301"}, False),
])
def test_only_a_printed_or_confirmed_pitch_is_usable(slope, ok):
    assert pitch_is_usable(slope)[0] is ok


def test_an_unconfirmed_pitch_withholds_the_plan_length_and_says_why():
    before = copy.deepcopy(REG)
    reg, _, summary = apply_slopes(REG, CLS, {"R1": {"kind": "RAKING", "pitch_deg": 35, "basis": "HYPOTHESIS"}})
    assert REG == before
    r1 = reg["entries"][0]
    assert r1["scaled_length_mm"] is None and r1["plan_length_mm"] == 6000 and r1["status"] == "NOT_ESTABLISHED"
    assert "RAKES" in r1["length_blocker"] and "NOT CONFIRMED" in r1["length_blocker"]
    assert "RECORDED BUT NOT USED" in r1["length_note"]
    assert reg["entries"][2] == REG["entries"][2] and summary[0]["used"] is False
    sheets, _ = build_run_sheets(reg, CLS, empty_table())
    assert sheets[0].cut.length_mm is None and sheets[0].cut.reason == r1["length_blocker"]
    assert any("IS NOT THE MEMBER LENGTH" in n for n in sheets[0].notes)


def test_a_raking_run_with_a_printed_pitch_gets_its_slope_length():
    reg, _, summary = apply_slopes(REG, CLS, {"R1": {"kind": "RAKING", **PRINTED}})
    r1 = reg["entries"][0]
    assert r1["scaled_length_mm"] == round(6000 / math.cos(math.radians(30))) == 6928
    assert r1["status"] == "SCALED_UNCONFIRMED" and "COS 30" in r1["length_note"] and summary[0]["pieces"] == [6928]


def test_an_apex_run_becomes_two_pieces_meeting_at_a_ridge_end():
    reg, cls, summary = apply_slopes(REG, CLS, {"R2": {"kind": "APEX", "apex_at": "MIDPOINT", **PRINTED}})
    names = [e["instance"] for e in reg["entries"]]
    assert names == ["R1", "R2/1", "R2/2", "FLAT"] and summary[0]["pieces"] == [3464, 3464]
    one, two = reg["entries"][1], reg["entries"][2]
    assert one["end_mm"] == two["start_mm"] == {"x": 3000.0, "y": 0.0} and one["parent_run"] == "R2"
    assert "R2" not in cls["ends"] and "R2" in CLS["ends"]
    assert cls["ends"]["R2/1"]["start"]["type"] == "TIMBER_FRAMING"
    assert cls["ends"]["R2/1"]["end"]["type"] == cls["ends"]["R2/2"]["start"]["type"] == "HIP_OR_RIDGE"
    assert cls["ends"]["R2/2"]["end"]["type"] == "STEEL_BEAM_WEB_CLEAT"
    raw = template_mapping()
    for key, mm in (("TIMBER_FRAMING", 10), ("HIP_OR_RIDGE", 5), ("STEEL_BEAM_WEB_CLEAT", 12)):
        raw["entries"][key]["deduction_mm"], raw["entries"][key]["source"] = mm, "test"
    sheets, _ = build_run_sheets(reg, cls, table_from_mapping(raw))
    by = {s.instance: s for s in sheets}
    assert by["R2/1"].cut.length_mm == 3464 - 10 - 5 and by["R2/2"].cut.length_mm == 3464 - 5 - 12
    assert by["R2/1"].drawing_number == "SS-MBR-R2-1"


def test_an_apex_with_no_position_is_not_split():
    reg, _, summary = apply_slopes(REG, CLS, {"R2": {"kind": "APEX", **PRINTED}})
    assert [e["instance"] for e in reg["entries"]] == ["R1", "R2", "FLAT"]
    assert reg["entries"][1]["scaled_length_mm"] is None and summary[0]["why"] == "APEX POSITION NOT ESTABLISHED"


def test_malformed_readings_are_refused():
    with pytest.raises(SlopeRefused):
        apply_slopes(REG, CLS, {"NOPE": {"kind": "RAKING", **PRINTED}})
    with pytest.raises(SlopeRefused):
        apply_slopes(REG, CLS, {"R1": {"kind": "CURVED", **PRINTED}})


def test_no_slopes_changes_nothing():
    reg, cls, summary = apply_slopes(REG, CLS, None)
    assert reg == REG and cls == CLS and summary == []
