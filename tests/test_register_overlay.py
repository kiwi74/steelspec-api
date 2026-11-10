"""Register overlay: audited set / add; the register itself is never edited; anything inexact is refused."""
from __future__ import annotations

import copy

import pytest

from app.cad_engine.register_overlay import OverlayRefused, apply_register_overlay

WHO = {"reason": "S103 prints the mark", "source": "S103", "read_by": "tester", "read_on": "2026-11-11"}
REG = {"grid": 1, "entries": [{"instance": "R1", "schedule_section": "200UB30 (if same mark)", "scaled_length_mm": 5000}]}
COLUMN = {"instance": "C1-a", "mark": "C1", "schedule_section": "89x6 SHS", "start_mm": {"x": 1, "y": 2},
          "end_mm": {"x": 1, "y": 2}, "scaled_length_mm": None}


def test_set_and_add_change_a_copy_and_keep_an_audit_record():
    before = copy.deepcopy(REG)
    reg, applied = apply_register_overlay(REG, {
        "set": [{"instance": "R1", "fields": {"schedule_section": "200UB30"}, **WHO}],
        "add": [{"entry": COLUMN, **WHO}]})
    assert REG == before and reg["grid"] == 1
    r1, c1 = reg["entries"]
    assert r1["schedule_section"] == "200UB30" and r1["overlay"]["replaced"] == {"schedule_section": "200UB30 (if same mark)"}
    assert c1["instance"] == "C1-a" and c1["overlay"]["added"] is True and "overlay" not in COLUMN
    assert [a["action"] for a in applied] == ["set", "add"]
    assert apply_register_overlay(REG, None) == (REG, [])


@pytest.mark.parametrize("overlay", [
    {"set": [{"instance": "R1", "fields": {"schedule_section": "x"}, **{**WHO, "source": ""}}]},
    {"set": [{"instance": "NOPE", "fields": {"schedule_section": "x"}, **WHO}]},
    {"set": [{"instance": "R1", "fields": {"scaled_length_mm": 9999}, **WHO}]},     # lengths cannot be set
    {"set": [{"instance": "R1", "fields": {"start_mm": {"x": 0, "y": 0}}, **WHO}]},
    {"set": [{"instance": "R1", "fields": {}, **WHO}]},
    {"add": [{"entry": {"instance": "R1"}, **WHO}]},
    {"add": [{"entry": {"mark": "C1"}, **WHO}]},
    {"add": [{"entry": COLUMN}]},
])
def test_inexact_or_unaudited_items_are_refused(overlay):
    with pytest.raises(OverlayRefused):
        apply_register_overlay(REG, overlay)
