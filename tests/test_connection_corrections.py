"""Connection corrections: an audited overlay; originals untouched; anything inexact is refused."""
from __future__ import annotations

import copy

import pytest

from app.cad_engine.bolt_list import bolts_at_ends
from app.cad_engine.connection_corrections import CorrectionRefused, apply_corrections
from app.cad_engine.shop_assembly_sheet import assemblies_from_manifest

WHO = {"reason": "detail prints 2-M12 coach screws", "source": "S401 DETAIL 35", "read_by": "tester", "read_on": "2026-11-11"}
ROWS = {
    "bolt_rows": [{"connection_id": "CX-1", "detail": "35/S102", "size": "M45", "grade": "8.8/S", "qty_per_detail": None,
                   "hole": "NOT ESTABLISHED", "remarks": "R3"},
                  {"connection_id": "CX-2", "detail": "38/S101", "size": "M20", "grade": "8.8/S", "qty_per_detail": 4,
                   "hole": "22"}],
    "plate_rows": [{"part_id": "PT-1", "detail": "38/S101", "type": "end plate", "thickness": "10", "width": "250",
                    "length": "NOT ESTABLISHED"}],
    "weld_rows": [],
}


def test_update_changes_a_copy_and_records_what_it_replaced():
    before = copy.deepcopy(ROWS)
    out, applied = apply_corrections(ROWS, [{"action": "update", "table": "bolt_rows", "id": "CX-1",
                                             "set": {"size": "M12", "qty_per_detail": 2}, **WHO}])
    assert ROWS == before
    row = out["bolt_rows"][0]
    assert row["size"] == "M12" and row["qty_per_detail"] == 2
    assert row["corrected"]["replaced"] == {"size": "M45", "qty_per_detail": None}
    assert "RE-READ 2026-11-11" in row["remarks"] and "WAS size M45" in row["remarks"] and "CONFIRM" in row["remarks"]
    assert row["remarks"].endswith("R3") and applied[0]["id"] == "CX-1"


def test_add_appends_a_flagged_row():
    out, applied = apply_corrections(ROWS, [{"action": "add", "table": "weld_rows", **WHO,
                                             "row": {"connection_id": "CX-9", "detail": "38/S101", "size": "6"}}])
    assert out["weld_rows"][0]["corrected"]["added"] is True and "ROW ADDED" in out["weld_rows"][0]["remarks"]
    assert applied == [{"action": "add", "table": "weld_rows", "id": "CX-9", **WHO}]


@pytest.mark.parametrize("bad", [
    {"action": "update", "table": "bolt_rows", "id": "CX-1", "set": {"size": "M12"}, **{**WHO, "reason": " "}},
    {"action": "update", "table": "bolt_rows", "id": "CX-404", "set": {"size": "M12"}, **WHO},
    {"action": "update", "table": "bolt_rows", "id": "CX-1", "set": {}, **WHO},
    {"action": "update", "table": "nuts", "id": "CX-1", "set": {"size": "M12"}, **WHO},
    {"action": "add", "table": "plate_rows", "row": {"part_id": "PT-1"}, **WHO},
    {"action": "add", "table": "plate_rows", "row": {"type": "plate"}, **WHO},
    {"action": "delete", "table": "plate_rows", "id": "PT-1", **WHO},
])
def test_inexact_or_unaudited_corrections_are_refused(bad):
    with pytest.raises(CorrectionRefused):
        apply_corrections(ROWS, [bad])


def test_a_bolt_group_marked_not_at_the_member_end_is_not_attached_to_the_end():
    out, _ = apply_corrections(ROWS, [{"action": "update", "table": "bolt_rows", "id": "CX-2",
                                       "set": {"at_member_end": False, "location": "ON THE POST"}, **WHO}])
    ends = {"start": {}, "end": {"type": "END_PLATE_TO_SHS_FACE", "basis": "PRINTED_DETAIL", "evidence": "Detail 38/S101 x"}}
    assert bolts_at_ends(ends, ROWS["bolt_rows"]) != [] and bolts_at_ends(ends, out["bolt_rows"]) == []
    run = {"instance": "B15", "section": "250UC73", "start": {}, "end": ends["end"], "end_view": {"drawn": False}}
    (asm,) = assemblies_from_manifest([run], out)
    assert asm["bolts"] == [] and [r["connection_id"] for r in asm["elsewhere"]] == ["CX-2"]
    assert [p["part_id"] for p in asm["plates"]] == ["PT-1"]
