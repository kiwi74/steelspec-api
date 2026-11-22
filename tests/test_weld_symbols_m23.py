"""M2.3 (T3.3) — weld facts, structured weld text, sourced-only symbols, weld schedule columns.

Light harness: hand-built records and duck-typed packages; no database, Storage or network.
"""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-welds.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-welds-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import shop_connection_schedules as sc  # noqa: E402
from app.cad_engine import weld_symbols as ws  # noqa: E402
from app.cad_engine.design_fabrication_package import PackageConnection  # noqa: E402
from app.cad_engine.detailer_practice import STATUS_ASSUMED, PracticeProfile  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    build_connection_drawing_model,
    render_connection_drawing,
)

KW = dict(package_id="PKG", project_id="PRJ", issue_date=datetime.date(2026, 11, 23))
R2_PROFILE = PracticeProfile("r2-only", frozenset({"R2"}))

SOURCED = {"type": "fillet", "size_mm": 8, "side": "arrow", "location": "web to flange",
           "length_mm": 150}


class Recorder:
    def __init__(self):
        self.lines, self.texts = [], []

    def line(self, x1, y1, x2, y2, width=0.35, **_):
        self.lines.append((x1, y1, x2, y2))

    def text(self, x, y, value, *args, **kwargs):
        self.texts.append(value)


def _text(path):
    joined = "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)
    return " ".join(joined.split())


# ---- weld_facts ---------------------------------------------------------------------------

def test_facts_read_only_what_the_record_holds():
    facts = ws.weld_facts(SOURCED)
    assert (facts.weld_type, facts.size_mm, facts.length_mm) == ("fillet", 8.0, 150.0)
    assert facts.location == "web to flange" and facts.side == "ARROW"


def test_empty_and_non_mapping_records_hold_nothing():
    for record in ({}, None, "fillet 6", 7, ["fillet"]):
        facts = ws.weld_facts(record)
        assert (facts.weld_type, facts.size_mm, facts.length_mm, facts.location,
                facts.side, facts.reading) == (None,) * 6


@pytest.mark.parametrize("bad", [0, -6, "6", True, False, None, float("nan"), float("inf")])
def test_unusable_size_and_length_are_not_held(bad):
    facts = ws.weld_facts({"type": "fillet", "size_mm": bad, "length_mm": bad})
    assert facts.size_mm is None and facts.length_mm is None


@pytest.mark.parametrize("raw,expected", [
    ("arrow", "ARROW"), ("Arrow Side", "ARROW"), ("OTHER", "OTHER"), (" other side ", "OTHER"),
    ("both", "BOTH"), ("left", None), ("", None), (None, None), (3, None)])
def test_side_is_normalised_or_not_held(raw, expected):
    assert ws.weld_facts({"side": raw}).side == expected


def test_blank_location_and_type_are_not_held():
    facts = ws.weld_facts({"type": "  ", "location": "   "})
    assert facts.weld_type is None and facts.location is None


def test_reading_is_the_verbatim_then_the_description():
    assert ws.weld_facts({"verbatim": "6 FWAR", "description": "x"}).reading == "6 FWAR"
    assert ws.weld_facts({"description": "site weld"}).reading == "site weld"


def test_a_reading_is_never_promoted_to_a_size():
    facts = ws.weld_facts({"verbatim": "6 FWAR"})
    assert facts.size_mm is None and facts.weld_type is None


@pytest.mark.parametrize("field", ["verbatim", "description"])
def test_a_numeric_reading_is_still_not_a_size(field):
    facts = ws.weld_facts({field: 6})
    assert facts.size_mm is None and facts.length_mm is None


def test_extra_keys_are_kept_sorted_and_empty_ones_dropped():
    facts = ws.weld_facts({"z_key": "b", "a_key": {"n": [1, 2]}, "blank": "", "none": None})
    assert [key for key, _ in facts.extra] == ["a_key", "z_key"]
    assert dict(facts.extra)["a_key"] == "N 1, 2"


# ---- weld_text ----------------------------------------------------------------------------

def test_text_is_labelled_and_has_no_python_containers():
    text = ws.weld_text(ws.weld_facts(SOURCED))
    assert text == ("TYPE FILLET; SIZE (MM) 8; LENGTH (MM) 150; LOCATION WEB TO FLANGE; "
                    "SIDE ARROW")
    for char in "{}[]'":
        assert char not in text


def test_missing_values_are_stated_not_filled():
    text = ws.weld_text(ws.weld_facts({"type": "fillet"}))
    assert text == ("TYPE FILLET; SIZE (MM) NOT ESTABLISHED; LENGTH (MM) NOT ESTABLISHED; "
                    "LOCATION NOT ESTABLISHED; SIDE NOT ESTABLISHED")


def test_reading_and_extras_are_appended():
    text = ws.weld_text(ws.weld_facts({"verbatim": "6 FWAR", "grade": "E48"}))
    assert 'PRINTED READING "6 FWAR" (A READING, NOT A SIZE)' in text
    assert "GRADE E48" in text
    assert "SIZE (MM) NOT ESTABLISHED" in text


# ---- symbol_refusals ----------------------------------------------------------------------

def test_a_complete_fillet_record_has_no_refusals():
    assert ws.symbol_refusals(ws.weld_facts(SOURCED)) == ()
    assert ws.symbol_refusals(ws.weld_facts({**SOURCED, "type": "Fillet Weld"})) == ()


@pytest.mark.parametrize("drop,reason", [
    ("type", "WELD TYPE NOT ESTABLISHED"), ("size_mm", "WELD SIZE NOT ESTABLISHED"),
    ("side", "WELD SIDE (ARROW, OTHER OR BOTH) NOT ESTABLISHED"),
    ("location", "WELD LOCATION NOT ESTABLISHED")])
def test_each_missing_item_is_named(drop, reason):
    record = {key: value for key, value in SOURCED.items() if key != drop}
    assert reason in ws.symbol_refusals(ws.weld_facts(record))


def test_only_fillet_symbols_are_drawn():
    reasons = ws.symbol_refusals(ws.weld_facts({**SOURCED, "type": "butt"}))
    assert reasons == ("ONLY FILLET SYMBOLS ARE DRAWN (BUTT IS NOT)",)


def test_length_is_not_needed_for_a_symbol():
    record = {key: value for key, value in SOURCED.items() if key != "length_mm"}
    assert ws.symbol_refusals(ws.weld_facts(record)) == ()


# ---- draw_weld_symbol ---------------------------------------------------------------------

@pytest.mark.parametrize("drop", ["type", "size_mm", "side", "location"])
def test_nothing_is_drawn_when_the_record_is_incomplete(drop):
    sheet = Recorder()
    record = {key: value for key, value in SOURCED.items() if key != drop}
    assert ws.draw_weld_symbol(sheet, 50, 50, ws.weld_facts(record)) is False
    assert sheet.lines == [] and sheet.texts == []


def test_a_sourced_fillet_is_drawn_with_size_side_and_location():
    sheet = Recorder()
    assert ws.draw_weld_symbol(sheet, 50, 50, ws.weld_facts(SOURCED)) is True
    assert "8" in sheet.texts and "150" in sheet.texts
    assert "FILLET 8 MM, ARROW SIDE" in sheet.texts
    assert "LOCATION: WEB TO FLANGE" in sheet.texts


def test_length_text_only_when_a_length_is_printed():
    sheet = Recorder()
    record = {key: value for key, value in SOURCED.items() if key != "length_mm"}
    ws.draw_weld_symbol(sheet, 50, 50, ws.weld_facts(record))
    assert "150" not in sheet.texts


def _triangle_ys(sheet, y):
    return {round(line[3], 3) for line in sheet.lines if line[0] == line[2] and line[1] == y}


@pytest.mark.parametrize("side,below,above", [
    ("arrow", True, False), ("other", False, True), ("both", True, True)])
def test_the_triangle_sits_on_the_printed_side(side, below, above):
    sheet = Recorder()
    ws.draw_weld_symbol(sheet, 50, 50, ws.weld_facts({**SOURCED, "side": side}))
    ends = _triangle_ys(sheet, 50)
    assert (any(y < 50 for y in ends), any(y > 50 for y in ends)) == (below, above)


def test_both_sides_draw_two_triangles_and_two_size_labels():
    sheet = Recorder()
    ws.draw_weld_symbol(sheet, 50, 50, ws.weld_facts({**SOURCED, "side": "both"}))
    assert sheet.texts.count("8") == 2


# ---- weld schedule rows -------------------------------------------------------------------

def _package(*connections):
    return SimpleNamespace(connections=tuple(connections))


def _connection(connection_id="SS-CX-1", welds=()):
    return SimpleNamespace(
        connection_id=connection_id, detail_reference="25/S101", connection_type="welded",
        bolts=(), welds=tuple(welds), part_ids=(), unresolved_fields=())


def test_sourced_weld_row_shows_printed_length_location_and_side():
    row = sc.build_weld_rows(_package(_connection(welds=[SOURCED])))[0]
    assert (row["type"], row["size"], row["length"]) == ("fillet", "8", "150")
    assert (row["location"], row["side"], row["symbol"]) == (
        "web to flange", "ARROW", "SYMBOL POSSIBLE")
    assert row["remarks"] == ""


def test_unprinted_values_stay_not_established():
    row = sc.build_weld_rows(_package(_connection(welds=[{"type": "fillet", "size_mm": 6}])))[0]
    assert row["length"] == sc.NOT_ESTABLISHED
    assert row["location"] == sc.NOT_ESTABLISHED and row["side"] == sc.NOT_ESTABLISHED
    assert row["symbol"].startswith("SYMBOL NOT DRAWN: ")
    assert "WELD SIDE (ARROW, OTHER OR BOTH) NOT ESTABLISHED" in row["remarks"]


def test_r2_assumed_size_is_flagged_and_gets_no_symbol():
    row = sc.build_weld_rows(
        _package(_connection(welds=[{"type": "fillet"}])), R2_PROFILE)[0]
    assert row["size"].endswith("(ASSUMED R2)") and row["size_status"] == STATUS_ASSUMED
    assert "S001 STEELWORK NOTE 4" in row["remarks"]
    assert "WELD SIZE NOT ESTABLISHED" in row["symbol"]


def test_r2_never_changes_a_printed_size_or_a_non_fillet_weld():
    printed = sc.build_weld_rows(
        _package(_connection(welds=[{"type": "fillet", "size_mm": 8}])), R2_PROFILE)[0]
    assert printed["size"] == "8" and printed["size_status"] == "FACT"
    butt = sc.build_weld_rows(
        _package(_connection(welds=[{"type": "butt"}])), R2_PROFILE)[0]
    assert butt["size"] == sc.NOT_ESTABLISHED


def test_default_rows_have_no_no_weld_record_row():
    rows = sc.build_weld_rows(_package(_connection(welds=[]), _connection("SS-CX-2", [SOURCED])))
    assert [r["connection_id"] for r in rows] == ["SS-CX-2"]


def test_include_missing_adds_one_row_only_for_connections_without_welds():
    rows = sc.build_weld_rows(
        _package(_connection(welds=[]), _connection("SS-CX-2", [SOURCED, SOURCED])),
        include_missing=True)
    assert [(r["connection_id"], r["type"]) for r in rows] == [
        ("SS-CX-1", sc.NO_WELD_RECORD), ("SS-CX-2", "fillet"), ("SS-CX-2", "fillet")]
    missing = rows[0]
    assert missing["size"] == sc.NOT_ESTABLISHED and missing["length"] == sc.NOT_ESTABLISHED
    assert "DOES NOT STATE THAT NO WELD IS REQUIRED" in missing["remarks"]


def test_weld_cells_have_a_location_and_side_column_and_old_rows_still_render():
    cells = sc._weld_cells(sc.build_weld_rows(_package(_connection(welds=[SOURCED])))[0])
    assert len(cells) == len(sc._WELD_H) == len(sc._WELD_W) == 7
    assert cells[5] == "web to flange / ARROW"
    old = {"connection_id": "C", "detail": "D", "type": "fillet", "size": "6", "length":
           sc.NOT_ESTABLISHED, "remarks": ""}
    assert sc._weld_cells(old)[5] == "NOT ESTABLISHED / NOT ESTABLISHED"


def test_schedule_sheet_shows_the_new_column_and_no_weld_record(tmp_path):
    rows = sc.build_weld_rows(_package(_connection(welds=[]), _connection("SS-CX-2", [SOURCED])),
                              include_missing=True)
    out = tmp_path / "s.pdf"
    sc.render_connection_schedules(out, bolt_rows=[], weld_rows=rows, plate_rows=[], **KW)
    text = _text(out)
    assert "LOCATION / SIDE" in text and "NO WELD RECORD" in text
    assert "web to flange / ARROW" in text
    assert "{" not in text


# ---- connection sheet ---------------------------------------------------------------------

def _model(welds, *, plates=({"type": "end plate", "thickness_mm": 12, "width_mm": 150,
                              "depth_mm": 300},)):
    connection = PackageConnection(
        connection_id="SS-CX-TEST", detail_reference="25/S101", connection_type="welded",
        connects_members=(), cited_by_marks=(), bolts=(), plates=tuple(plates),
        welds=tuple(welds), source_id="design", citation="S101 rev F p12",
        drawing_number="S101", revision="F", page_number=12,
        assembly_applicability="UNRESOLVED", evidence_classification="FACT",
        package_status="REVIEW_POSSIBLE", part_ids=())
    package = SimpleNamespace(
        identity=SimpleNamespace(package_id="PKG-M23", project_id="PRJ-M23"),
        members=(), parts=(), schedules=(), part_candidates=(), connections=(),
        assemblies=(), fabrication_ready=False)
    return package, build_connection_drawing_model(package, connection, structured_text=True)


def _render(welds, tmp_path, *, symbols, plates=None):
    package, model = _model(welds) if plates is None else _model(welds, plates=plates)
    path = tmp_path / "c.pdf"
    render_connection_drawing(model, path, package=package,
                              issue_date=datetime.date(2026, 11, 23), weld_symbols=symbols)
    return _text(path)


def test_weld_callout_is_structured_text():
    _, model = _model([{"type": "fillet", "size_mm": 8}])
    texts = [c.text for c in model.callouts if c.kind == "WELD"]
    assert texts == ["TYPE FILLET; SIZE (MM) 8; LENGTH (MM) NOT ESTABLISHED; "
                     "LOCATION NOT ESTABLISHED; SIDE NOT ESTABLISHED"]


def test_an_empty_weld_record_makes_no_callout():
    _, model = _model([{"type": None, "size_mm": None}])
    assert [c for c in model.callouts if c.kind == "WELD"] == []


def test_printed_reading_in_a_callout_is_quoted_not_promoted():
    _, model = _model([{"verbatim": "6 FWAR"}])
    text = [c.text for c in model.callouts if c.kind == "WELD"][0]
    assert 'PRINTED READING "6 FWAR"' in text and "SIZE (MM) NOT ESTABLISHED" in text


def test_default_sheet_draws_no_weld_symbols(tmp_path):
    text = _render([SOURCED], tmp_path, symbols=False)
    assert "FILLET 8 MM" not in text and "SYMBOL NOT DRAWN" not in text


def test_opt_in_sheet_draws_a_sourced_symbol_and_lists_nothing_skipped(tmp_path):
    text = _render([SOURCED], tmp_path, symbols=True)
    assert "FILLET 8 MM, ARROW SIDE" in text and "LOCATION: WEB TO FLANGE" in text
    assert "SYMBOL NOT DRAWN" not in text


def test_opt_in_sheet_refuses_an_unsourced_weld_and_says_why(tmp_path):
    text = _render([{"type": "fillet", "size_mm": 8}], tmp_path, symbols=True)
    assert "FILLET 8 MM" not in text
    assert "WELD 1: SYMBOL NOT DRAWN" in text
    assert "WELD SIDE (ARROW, OTHER OR BOTH) NOT ESTABLISHED" in text


def test_a_sheet_with_no_welds_is_unchanged_by_the_option(tmp_path):
    assert _render([], tmp_path, symbols=True) == _render([], tmp_path, symbols=False)


def test_only_three_symbols_fit_and_the_rest_are_listed(tmp_path):
    text = _render([SOURCED] * 5, tmp_path, symbols=True)
    assert text.count("FILLET 8 MM, ARROW SIDE") == 3
    assert "WELD 4: SYMBOL NOT DRAWN — NO ROOM ON THIS SHEET" in text
    assert "WELD 5: SYMBOL NOT DRAWN — NO ROOM ON THIS SHEET" in text


def test_many_skipped_welds_are_summarised(tmp_path):
    text = _render([{"type": "fillet"}] * 6, tmp_path, symbols=True)
    assert "AND 4 MORE WELD SYMBOLS NOT DRAWN" in text


def test_symbols_also_work_on_an_evidence_only_sheet(tmp_path):
    text = _render([SOURCED], tmp_path, symbols=True,
                   plates=({"type": "end plate", "thickness_mm": 12},))
    assert "DETAIL EVIDENCE" in text and "FILLET 8 MM, ARROW SIDE" in text
    assert "PLATE OUTLINE NOT ESTABLISHED" in text


def test_no_python_dict_text_on_the_weld_sheet(tmp_path):
    text = _render([SOURCED], tmp_path, symbols=True,
                   plates=({"type": "end plate", "thickness_mm": 12},))
    assert "{" not in text and "}" not in text
