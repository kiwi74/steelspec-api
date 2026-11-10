"""Reading test scorer: exact, mechanical, and it catches the wrong-detail and timber-as-steel mistakes."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.accuracy.reading_eval import KeyError_, load_key, render_markdown, rows_to_reading, score_detail, score_reading

KEY_FILE = Path(__file__).resolve().parents[1] / "app" / "accuracy" / "answer_keys" / "sarsfield_s401.json"
DETAIL = {"facts": [{"kind": "plate", "dims_mm": [250, 240, 10]}, {"kind": "fastener", "size": "M20", "qty": 4, "grade": "8.8/S"},
                    {"kind": "weld", "size_mm": 6}, {"kind": "section", "designation": "250UC73"}],
          "forbidden": [{"kind": "fastener", "size": "M45"}, {"kind": "plate", "dims_mm": [190, 45]}]}


def test_a_perfect_reading_finds_everything_in_any_order_or_spelling():
    items = [{"kind": "plate", "dims_mm": [10, 250, 240]}, {"kind": "bolt", "size": "m20", "qty": 4, "grade": "8.8 / S"},
             {"kind": "weld", "size_mm": 6.0, "type": "fillet all round"}, {"kind": "section", "designation": "250 UC 73"}]
    result = score_detail(items, DETAIL)
    assert result["found"] == result["facts"] == 4 and not result["missed"] and not result["forbidden_hits"]


@pytest.mark.parametrize("item", [
    {"kind": "plate", "dims_mm": [250, 10]},                             # a dimension missing
    {"kind": "fastener", "size": "M20", "qty": 2, "grade": "8.8/S"},     # wrong quantity
    {"kind": "fastener", "size": "M20", "qty": 4, "grade": None},        # grade not read
    {"kind": "weld", "size_mm": 8}, {"kind": "section", "designation": "250UC89"},
    {"kind": "timber", "dims_mm": [250, 240, 10]}, "not an item",
])
def test_near_misses_do_not_count(item):
    assert score_detail([item], DETAIL)["found"] == 0


def test_forbidden_items_are_caught_and_timber_is_never_steel():
    result = score_detail([{"kind": "fastener", "size": "M45"}, {"kind": "plate", "dims_mm": [45, 190]},
                           {"kind": "timber", "text": "190x45 SG8"}, {"kind": "plate", "dims_mm": [60, 8]}], DETAIL)
    assert result["forbidden_hits"] == ["fastener M45", "plate 190 x 45"] and result["unkeyed"] == 1


def test_the_sarsfield_key_loads_and_scores_itself_perfectly():
    key = load_key(KEY_FILE)
    assert len(key["details"]) == 18 and all(len(d["box_px"]) == 4 for d in key["details"].values())
    perfect = {n: d["facts"] for n, d in key["details"].items()}
    summary = score_reading(perfect, key)["summary"]
    assert summary["recall"] == 1.0 and summary["forbidden_hits"] == 0 and summary["details_fully_right"] == 18
    empty = score_reading({}, key)["summary"]
    assert empty["found"] == 0 and empty["details_with_nothing_read"] == 18
    assert "Recall" in render_markdown({"perfect": score_reading(perfect, key)}, title="t")


def test_connection_rows_become_a_reading_with_only_printed_values():
    rows = {"plate_rows": [{"detail": "38/S101", "type": "end plate", "thickness": "10", "width": "250", "length": "NOT ESTABLISHED"},
                           {"detail": "35/S102", "type": "top plate: TIMBER WALL PLATE, NOT A STEEL PART", "thickness": "12", "width": "90"},
                           {"detail": "24/S101", "type": "cleat (to timber joist J2)", "thickness": "8", "width": "70", "length": "180"}],
            "bolt_rows": [{"detail": "38/S101", "size": "M20", "grade": "8.8/S", "grade_status": "FACT", "qty_per_detail": 4},
                          {"detail": "24/S101", "size": "M12", "grade": "8.8/S (ASSUMED R4)", "grade_status": "ASSUMED_STANDARD_PRACTICE"},
                          {"detail": "NOT STATED", "size": "M12"}, {"detail": "22/S101", "size": "NOT ESTABLISHED"}],
            "weld_rows": [{"detail": "38/S101", "type": "fillet all round", "size": "6"}]}
    reading = rows_to_reading(rows)
    assert reading["38"] == [{"kind": "plate", "dims_mm": [10.0, 250.0]},
                             {"kind": "fastener", "size": "M20", "qty": 4, "grade": "8.8/S"},
                             {"kind": "weld", "size_mm": 6.0, "type": "fillet all round"}]
    assert reading["24"][0] == {"kind": "plate", "dims_mm": [8.0, 70.0, 180.0]} and reading["24"][1]["grade"] is None
    assert "35" not in reading and "22" not in reading


def test_a_malformed_key_is_refused(tmp_path):
    bad = tmp_path / "k.json"
    bad.write_text('{"details": {"1": {"facts": [{"kind": "rivet"}]}}}')
    with pytest.raises(KeyError_):
        load_key(bad)


def test_the_parser_takes_the_last_complete_answer_and_tolerates_fences_notes_and_line_breaks():
    from scripts.eval_detail_reading import PROMPT, _parse_answer, _parse_items
    two = ('```json\n{"items": [{"kind": "weld", "size_mm": 20}]}\n```\n\n> Note: correcting.\n\n'
           '```json\n{"detail": "28", "items": [{"kind": "plate", "dims_mm": [10], "text": "10mm BASE\nPLATE"}]}\n```')
    assert _parse_items(two) == [{"kind": "plate", "dims_mm": [10], "text": "10mm BASE\nPLATE"}]
    assert _parse_answer(two)["detail"] == "28"
    assert _parse_items('Here you go: {"items": []} thanks {not json}') == []
    assert _parse_items("no json at all") == [] and _parse_items('{"other": 1}') == []
    assert _parse_items('{"items": [{"kind": "plate", "dims_mm": [1, 2]') == []      # cut off: nothing usable
    assert "spacing_mm" in PROMPT and "ONE JSON object" in PROMPT
