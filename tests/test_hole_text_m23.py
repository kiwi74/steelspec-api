"""M2.3 (T3.4, second part) — hole text on the connection sheet, from hole-schedule rows.

Light harness: hand-built parts, rows and a duck-typed package; no database or network.
"""
from __future__ import annotations

import dataclasses
import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-holetext.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-holetext-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import hole_schedule as hs  # noqa: E402
from app.cad_engine.design_fabrication_package import PackageConnection  # noqa: E402
from app.cad_engine.detailer_practice import PILOT_PROFILE  # noqa: E402
from app.cad_engine import drawing_production_engine as engine  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    HOLES_BLOCK_POINTER,
    HOLES_BLOCK_TITLE,
    HOLES_WITHHELD_LINE,
    build_connection_drawing_model,
    render_connection_drawing,
)
from app.cad_engine.plate_hole_detail import PlateHoleDetail  # noqa: E402

PART = "SS-PT-9001"


def _part(part_id=PART, *, length=340, width=180, count=None, diameter=None):
    return SimpleNamespace(
        part_id=part_id, detail_reference="25/S101", outline_length_mm=length,
        outline_width_mm=width, hole_count=count, hole_diameter_mm=diameter,
        hole_centres_mm=None, bolt_size=None, bolt_quantity=None, conflicted_fields=())


def _detail(**over):
    base = dict(quantity=4, diameter_mm=22.0, chain_along_length_mm=(85.0, 170.0, 85.0),
                chain_along_width_mm=(45.0, 90.0, 45.0), source_drawing="S101",
                source_page=12, datum_origin=None, competing_dimensions_mm=())
    base.update(over)
    return PlateHoleDetail(**base)


def _row(part=None, detail=None, *, by=None, on=None, practice=None):
    part = part or _part()
    supplied = None if detail is None else {part.part_id: hs.SuppliedHoleDetail(detail, by, on)}
    return hs.build_hole_rows(SimpleNamespace(parts=(part,)), supplied, practice)[0]


def _text(path):
    joined = "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)
    return " ".join(joined.split())


# ---- hole_text ----------------------------------------------------------------------------

def test_placed_row_text_carries_every_printed_number_and_the_source():
    text = hs.hole_text(_row(detail=_detail()))
    assert text.startswith(f"HOLES — PART {PART} (DETAIL 25/S101): PLACED FROM PRINTED CHAINS;")
    assert "COUNT 4; DIAMETER 22;" in text
    assert "(85, 45)" in text and "(255, 135)" in text
    assert "EDGE DISTANCES ALONG LENGTH 85 | 85; ALONG WIDTH 45 | 45" in text
    assert "SOURCE S101 P12" in text
    assert "NOT CONFIRMED BY A NAMED PERSON" in text
    assert text.endswith("LISTED IN TEXT, NOT DRAWN ON THE VIEWS")


def test_a_named_confirmation_is_stated_with_its_limit_and_never_called_fact():
    text = hs.hole_text(_row(detail=_detail(), by="Blair Ashton", on="2026-11-23"))
    assert "CONFIRMED BY Blair Ashton 2026-11-23 (NAMED, AUTHORITY NOT VERIFIED)" in text
    assert "FACT" not in text


def test_not_placed_row_text_states_count_diameter_and_every_reason():
    row = _row(_part(count=4, diameter=22))
    text = hs.hole_text(row)
    assert "NOT PLACED; COUNT 4; DIAMETER 22;" in text
    assert "THE PACKAGE RECORDS HOLE COUNT, DIAMETER BUT NO SOURCE DETAIL" in text
    assert "PLACED FROM PRINTED CHAINS" not in text and "CENTRES" not in text


def test_a_refused_detail_lists_its_reasons_and_places_nothing():
    row = _row(_part(length=298, width=200),
               _detail(chain_along_length_mm=(96.0, 140.0, 62.0)))
    text = hs.hole_text(row)
    assert "NOT PLACED" in text and "DOES NOT STATE WHICH END" in text
    assert "PLACED FROM PRINTED CHAINS" not in text


def test_row_with_nothing_at_all_says_no_source_detail():
    text = hs.hole_text(_row(_part()))
    assert text.endswith(hs.NO_DETAIL) and "COUNT NOT ESTABLISHED; DIAMETER NOT ESTABLISHED" in text


def test_an_assumed_diameter_is_flagged_once_and_does_not_place_holes():
    part = _part()
    part.bolt_size = "M20"
    text = hs.hole_text(_row(part, None, practice=PILOT_PROFILE))
    assert "DIAMETER 22 (ASSUMED R1);" in text and text.count("ASSUMED") == 1
    assert "NOT PLACED" in text and "PLACED FROM PRINTED CHAINS" not in text


def test_a_row_whose_basis_says_assumed_but_whose_diameter_does_not_is_flagged():
    row = dict(_row(_part()), diameter="22", diameter_basis="ASSUMED_STANDARD_PRACTICE")
    assert "DIAMETER 22 (ASSUMED_STANDARD_PRACTICE);" in hs.hole_text(row)


def test_a_printed_diameter_is_not_flagged_assumed():
    part = _part(diameter=24)
    part.bolt_size = "M20"
    text = hs.hole_text(_row(part, None, practice=PILOT_PROFILE))
    assert "DIAMETER 24;" in text and "ASSUMED" not in text


def test_a_row_claiming_placement_without_centres_is_not_called_placed():
    row = dict(_row(detail=_detail()), centres=())
    text = hs.hole_text(row)
    assert "NOT PLACED" in text and "THE ROW CLAIMS PLACEMENT BUT HOLDS NO CENTRES" in text
    assert "PLACED FROM PRINTED CHAINS" not in text


def test_a_row_with_a_placed_word_in_the_wrong_field_is_not_placed():
    row = dict(_row(detail=_detail()), status="PLACED")
    assert "NOT PLACED" in hs.hole_text(row)


def test_text_is_brace_free_even_for_an_empty_row():
    for row in ({}, _row(_part()), _row(detail=_detail())):
        text = hs.hole_text(row)
        assert not any(char in text for char in "{}[]'")


def test_hole_text_reads_the_row_only():
    row = dict(_row(detail=_detail()), edge_length="7 | 8", centres_text="(1, 2)")
    text = hs.hole_text(row)
    assert "ALONG LENGTH 7 | 8" in text and "(1, 2)" in text and "(85, 45)" not in text


# ---- connection sheet ---------------------------------------------------------------------

def _model(part_ids=(PART,), *, plates=({"type": "end plate", "thickness_mm": 12,
                                         "width_mm": 150, "depth_mm": 300},)):
    connection = PackageConnection(
        connection_id="SS-CX-TEST", detail_reference="25/S101", connection_type="welded",
        connects_members=(), cited_by_marks=(), bolts=(), plates=tuple(plates), welds=(),
        source_id="design", citation="S101 rev F p12", drawing_number="S101", revision="F",
        page_number=12, assembly_applicability="UNRESOLVED", evidence_classification="FACT",
        package_status="REVIEW_POSSIBLE", part_ids=())
    package = SimpleNamespace(
        identity=SimpleNamespace(package_id="PKG-M23", project_id="PRJ-M23"),
        members=(), parts=(), schedules=(), part_candidates=(), connections=(),
        assemblies=(), fabrication_ready=False)
    model = build_connection_drawing_model(package, connection, structured_text=True)
    return package, dataclasses.replace(model, part_ids=tuple(part_ids))


def _render(tmp_path, hole_rows="unset", *, part_ids=(PART,), plates=None):
    package, model = _model(part_ids) if plates is None else _model(part_ids, plates=plates)
    path = tmp_path / "c.pdf"
    kwargs = {} if hole_rows == "unset" else {"hole_rows": hole_rows}
    render_connection_drawing(model, path, package=package,
                              issue_date=datetime.date(2026, 11, 23), **kwargs)
    return _text(path)


def test_default_sheet_is_unchanged_and_keeps_the_withheld_line(tmp_path):
    text = _render(tmp_path)
    assert HOLES_WITHHELD_LINE in text
    assert text == _render(tmp_path, None)


def test_passing_rows_replaces_the_withheld_line_with_a_pointer_and_a_block(tmp_path):
    text = _render(tmp_path, [_row(detail=_detail())])
    assert HOLES_WITHHELD_LINE not in text
    assert HOLES_BLOCK_POINTER in text and HOLES_BLOCK_TITLE in text
    assert f"HOLES — PART {PART}" in text and "PLACED FROM PRINTED CHAINS" in text
    assert "EDGE DISTANCES ALONG LENGTH 85 | 85" in text


def test_a_not_placed_part_is_listed_with_its_reasons(tmp_path):
    text = _render(tmp_path, [_row(_part(count=4, diameter=22))])
    assert "NOT PLACED; COUNT 4; DIAMETER 22" in text
    assert "NO SOURCE DETAIL WITH CHAINS WAS SUPPLIED" in text
    assert "PLACED FROM PRINTED CHAINS" not in text


def test_rows_for_other_connections_parts_are_ignored(tmp_path):
    other = _row(_part("SS-PT-OTHER"), _detail())
    text = _render(tmp_path, [other])
    assert "SS-PT-OTHER" not in text
    assert "NO PART OF THIS CONNECTION HAS A HOLE-SCHEDULE ROW" in text


def test_empty_row_list_says_no_part_has_a_row_rather_than_no_evidence(tmp_path):
    text = _render(tmp_path, [])
    assert "NO PART OF THIS CONNECTION HAS A HOLE-SCHEDULE ROW" in text
    assert "NO EXPLICIT HOLE EVIDENCE" not in text


def test_a_connection_with_no_parts_gets_the_no_row_line(tmp_path):
    text = _render(tmp_path, [_row(detail=_detail())], part_ids=())
    assert "NO PART OF THIS CONNECTION HAS A HOLE-SCHEDULE ROW" in text
    assert "PLACED FROM PRINTED CHAINS" not in text


def test_at_most_three_parts_are_written_and_the_rest_counted(tmp_path):
    ids = tuple(f"SS-PT-{n}" for n in range(1, 6))
    rows = [_row(_part(part_id), _detail()) for part_id in ids]
    text = _render(tmp_path, rows, part_ids=ids)
    assert text.count("PLACED FROM PRINTED CHAINS") == 3
    assert "AND 2 MORE PARTS: SEE THE PLATE HOLE SCHEDULE" in text
    assert "PART SS-PT-3 " in text and "PART SS-PT-4 " not in text


def test_three_parts_fit_without_a_more_line(tmp_path):
    ids = tuple(f"SS-PT-{n}" for n in range(1, 4))
    rows = [_row(_part(part_id), _detail()) for part_id in ids]
    text = _render(tmp_path, rows, part_ids=ids)
    assert text.count("PLACED FROM PRINTED CHAINS") == 3 and "MORE PARTS" not in text


def test_non_mapping_rows_are_ignored(tmp_path):
    text = _render(tmp_path, [None, "x", 7, _row(detail=_detail())])
    assert "PLACED FROM PRINTED CHAINS" in text


def test_hole_text_also_shows_on_an_evidence_only_sheet(tmp_path):
    text = _render(tmp_path, [_row(detail=_detail())],
                   plates=({"type": "end plate", "thickness_mm": 12},))
    assert "DETAIL EVIDENCE" in text and "PLACED FROM PRINTED CHAINS" in text


def test_no_python_container_text_on_the_hole_sheet(tmp_path):
    text = _render(tmp_path, [_row(detail=_detail()), _row(_part("SS-PT-2"))],
                   part_ids=(PART, "SS-PT-2"))
    assert "{" not in text and "}" not in text and "[" not in text


def test_the_option_leaves_weld_options_alone(tmp_path):
    package, model = _model()
    path = tmp_path / "w.pdf"
    render_connection_drawing(model, path, package=package,
                              issue_date=datetime.date(2026, 11, 23),
                              weld_symbols=True, hole_rows=[_row(detail=_detail())])
    text = _text(path)
    assert "PLACED FROM PRINTED CHAINS" in text


@pytest.mark.parametrize("rows", [None, []])
def test_no_rows_never_draws_holes_on_the_views(tmp_path, rows):
    text = _render(tmp_path, rows)
    assert "HOLES WITHHELD — EVIDENCE NOT ESTABLISHED" in text


def test_default_sheet_has_no_holes_block_or_pointer(tmp_path):
    text = _render(tmp_path)
    assert HOLES_BLOCK_TITLE not in text and HOLES_BLOCK_POINTER not in text


class _Recorder:
    def __init__(self):
        self.texts, self.lines = [], []

    def text(self, x, y, value, *args, **kwargs):
        self.texts.append((x, y, value))

    def line(self, *args, **kwargs):
        self.lines.append(args)


def test_the_hole_block_never_writes_below_its_bottom_edge():
    sheet = _Recorder()
    engine._draw_hole_block(sheet, ["WORD " * 60] * 30)
    assert min(y for _, y, _ in sheet.texts) >= 70.0


def test_an_overfull_hole_block_says_so_instead_of_cutting_silently():
    sheet = _Recorder()
    engine._draw_hole_block(sheet, ["WORD " * 60] * 30)
    assert sheet.texts[-1][2] == "CONTINUED — SEE THE PLATE HOLE SCHEDULE"


def test_a_block_that_fits_has_no_continued_line():
    sheet = _Recorder()
    engine._draw_hole_block(sheet, ["ONE SHORT LINE"])
    assert all("CONTINUED" not in value for _, _, value in sheet.texts)
    assert (engine._HOLE_BLOCK_X, engine._HOLE_BLOCK_Y, HOLES_BLOCK_TITLE) in sheet.texts


def test_three_full_placed_rows_fit_in_the_block():
    sheet = _Recorder()
    rows = [_row(_part(f"SS-PT-{n}"), _detail()) for n in range(3)]
    lines = [hs.hole_text(row) for row in rows]
    engine._draw_hole_block(sheet, lines)
    assert all("CONTINUED" not in value for _, _, value in sheet.texts)
    assert sum("PLACED FROM PRINTED CHAINS" in value for _, _, value in sheet.texts) == 3


def test_block_lines_for_rows_without_any_input_are_empty():
    _, model = _model()
    assert engine._hole_block_lines(model, None) == []
