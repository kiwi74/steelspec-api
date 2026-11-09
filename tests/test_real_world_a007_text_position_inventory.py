"""M1.18 — character-level A007 text-show extraction and position preservation.

Proves the new versioned extraction layer accounts for every text-show operator and
every byte string, preserves source bytes, decodes through the font's Differences
and WinAnsi base encoding, computes positions/advances deterministically, relates
all 74 M1.14 runs, resolves the six previously undecoded operators, and leaves the
M1.14 inventory, M1.17 PDF and source bytes untouched.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from pypdf import PdfReader
from pypdf.generic import ContentStream

from app.cad_engine import a007_text_position_inventory as text_position
from app.cad_engine.a007_text_position_inventory import (
    _compose, _translate, build_text_position_inventory)

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
M1_14 = Path("/tmp/m1_14/a007_full_page_inventory.json")
M1_17_PDF = Path("/tmp/m1_17/package/a007_reconstructed_m1_17.pdf")
M1_14_SHA256 = "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51"
M1_17_SHA256 = "a17c00dd24738691cc096300479bb53358d55c62224ea8abe57497a2fcd56223"
SIX = {
    9180: ("MK", "A007-P7-FULLTEXT-0069"),
    9223: ("A", "A007-P7-FULLTEXT-0070"),
    9248: ("A", "A007-P7-FULLTEXT-0071"),
    10615: ("FLANGES", "A007-P7-FULLTEXT-0072"),
    10678: ("WELDING TYP BOTH SIDES", "A007-P7-FULLTEXT-0073"),
    11812: ("TO FLGS", "A007-P7-FULLTEXT-0074"),
}

pytestmark = pytest.mark.skipif(
    not SOURCE.exists() or not M1_14.exists(),
    reason="the A007 source and M1.14 inventory are not present")


@pytest.fixture(scope="module")
def inventory():
    return build_text_position_inventory(SOURCE, M1_14)


def _stripped(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


# ======================================================================================
# 1. Identity and non-mutation.
# ======================================================================================
def test_source_and_m1_14_identity(inventory):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        text_position.SOURCE_SHA256)
    assert inventory.source["sha256"] == text_position.SOURCE_SHA256
    assert inventory.source["page_number"] == 7
    assert inventory.source["page_rotation_deg"] == 90
    assert inventory.source["content_stream_sha256"] == (
        text_position.EXPECTED_CONTENT_STREAM_SHA256)
    assert inventory.source["media_box_pt"] == [0, 0, 612, 792]
    assert inventory.page["display_size_pt"] == [792, 612]
    assert inventory.m1_14_relation["inventory"]["sha256"] == M1_14_SHA256
    assert inventory.m1_14_relation["inventory"]["fingerprint"] == (
        text_position.EXPECTED_M1_14_FINGERPRINT)


def test_m1_14_inventory_is_byte_for_byte_unchanged(inventory):
    assert hashlib.sha256(M1_14.read_bytes()).hexdigest() == M1_14_SHA256
    assert inventory.m1_14_relation["inventory"]["byte_for_byte_unmodified"]


@pytest.mark.skipif(not M1_17_PDF.exists(), reason="M1.17 PDF not present")
def test_m1_17_pdf_is_untouched(inventory):
    assert hashlib.sha256(M1_17_PDF.read_bytes()).hexdigest() == M1_17_SHA256


def test_inventory_declares_no_raster_input(inventory):
    mapping = inventory.as_mapping()
    assert mapping["read_only"] is True
    assert mapping["no_raster_input"] is True
    assert mapping["no_geometry_inferred"] is True


# ======================================================================================
# 2. Coverage and byte preservation.
# ======================================================================================
def test_every_show_operator_and_byte_string_is_accounted(inventory):
    accounting = inventory.accounting
    assert accounting["show_operator_count"] == 80
    assert accounting["show_operator_types"] == {
        "Tj": 52, "TJ": 20, "'": 8, '"': 0}
    assert accounting["byte_string_count"] == 159
    assert accounting["tj_adjustment_count"] == 85
    assert accounting["unique_show_operator_ids"] == 80
    assert accounting["unique_segment_ids"] == 159
    assert accounting["every_show_operator_accounted"] is True
    # Independent content-stream operand count.
    reader = PdfReader(SOURCE)
    operations = ContentStream(reader.pages[6].get_contents(), reader).operations
    show_indices = {
        index for index, (_, operator) in enumerate(operations)
        if (operator.decode("latin-1") if isinstance(operator, bytes) else operator)
        in ("Tj", "TJ", "'", '"')}
    assert {operator["operator_index"] for operator in inventory.operators} == (
        show_indices)
    segment_ids = [segment["segment_id"]
                   for segment in inventory.byte_strings]
    assert len(segment_ids) == len(set(segment_ids))
    embedded_ids = [segment["segment_id"]
                    for operator in inventory.operators
                    for segment in operator["segments"]]
    assert sorted(embedded_ids) == sorted(segment_ids)


def test_raw_byte_strings_are_preserved_exactly(inventory):
    for segment in inventory.byte_strings:
        raw = bytes.fromhex(segment["raw_bytes_hex"])
        assert raw == segment["raw_bytes_latin1"].encode("latin-1")
        assert list(raw) == segment["byte_codes"]
        assert len(raw) == segment["byte_count"]
        assert hashlib.sha256(raw).hexdigest() == segment["raw_bytes_sha256"]
        assert operator_segment_bytes(inventory, segment["segment_id"]) == raw


def operator_segment_bytes(inventory, segment_id):
    for operator in inventory.operators:
        for segment in operator["segments"]:
            if segment["segment_id"] == segment_id:
                return bytes.fromhex(segment["raw_bytes_hex"])
    raise AssertionError(segment_id)


def test_decoding_is_complete_and_traceable(inventory):
    accounting = inventory.accounting
    assert accounting["decoded_byte_string_count"] == 159
    assert accounting["partially_decoded_byte_string_count"] == 0
    assert accounting["undecoded_byte_string_count"] == 0
    assert accounting["total_glyph_count"] == 1041
    assert accounting["decoded_glyph_count"] == 1041
    assert accounting["unresolved_glyph_count"] == 0
    for segment in inventory.byte_strings:
        assert segment["decoding_status"] == "DECODED"
        for glyph in segment["glyphs"]:
            assert glyph["decoding_status"] == "DECODED"
            assert glyph["decoded_char"] is not None
            assert glyph["decoding_method"] in {
                "DIFFERENCES_AGL", "BASE_WINANSI"}
        assert segment["decoded_text"] == "".join(
            glyph["decoded_char"] for glyph in segment["glyphs"])


# ======================================================================================
# 3. The six previously undecoded operators.
# ======================================================================================
def test_six_previously_undecoded_operators_are_decoded(inventory):
    area = inventory.known_areas["previously_undecoded_operators"]
    assert area["count"] == 6
    assert area["unresolved_count"] == 0
    records = {item["operator_index"]: item for item in area["operators"]}
    assert set(records) == set(SIX)
    for index, (expected, run_id) in SIX.items():
        record = records[index]
        assert record["decoded_text"] == expected
        assert record["m1_14_status"] == "UNDECODED"
        assert record["m1_18_status"] == "DECODED"
        assert record["genuinely_decoded"] is True
        assert record["m1_14_text_run_ids"] == [run_id]
        assert record["matches_m1_14_run_text"] is True
        assert "DIFFERENCES_AGL" in record["decoding_methods"]
        operator = next(item for item in inventory.operators
                        if item["operator_index"] == index)
        assert operator["previously_undecoded_in_m1_14"] is True
        # Raw bytes remain available and the decoded glyphs map back to them.
        for segment in operator["segments"]:
            assert segment["raw_bytes_hex"]
            assert segment["decoding_status"] == "DECODED"


# ======================================================================================
# 4. Text-state, matrices and advances.
# ======================================================================================
def test_known_text_state_and_origins(inventory):
    operator = next(item for item in inventory.operators
                    if item["operator_index"] == 14)
    segment = operator["segments"][0]
    assert segment["decoded_text"] == "A1"
    assert segment["text_state"]["font_resource"] == "/R8"
    assert segment["text_state"]["font_size_pt"] == 10.8
    assert segment["text_state"]["horizontal_scale"] == 1.0
    assert segment["text_state"]["char_spacing_pt"] == 0.0
    assert segment["text_state"]["word_spacing_pt"] == 0.0
    assert segment["text_state"]["render_mode"] == 0
    assert segment["text_matrix_before"] == [0.0, 1.0, -1.0, 0.0, 41.28, 768.24]
    assert segment["origin_content_pt"] == pytest.approx(
        [41.28, 768.24], abs=1e-3)
    assert segment["origin_display_pt"] == pytest.approx(
        [768.240615, 41.280033], abs=1e-6)
    assert segment["advance_pt"] == pytest.approx(13.0248, abs=1e-9)
    assert segment["text_matrix_after"] == pytest.approx(
        [0.0, 1.0, -1.0, 0.0, 41.28, 781.2648], abs=1e-6)


def test_schedule_advances_use_source_font_metrics(inventory):
    row = inventory.known_areas["material_schedule_rows"]["rows"][0]
    for column in row["columns"]:
        segment = next(item for item in inventory.byte_strings
                       if item["segment_id"] == column["segment_id"])
        glyphs = segment["glyphs"]
        assert glyphs
        for glyph in glyphs:
            assert glyph["width_units"] == 603
            assert glyph["width_em"] == pytest.approx(0.603)
            assert glyph["advance_unscaled_pt"] == pytest.approx(
                0.603 * 4.32, abs=1e-9)
            assert glyph["advance_pt"] == pytest.approx(
                0.603 * 4.32, abs=1e-9)
        assert segment["advance_pt"] == pytest.approx(
            len(glyphs) * 0.603 * 4.32, abs=1e-6)


def test_tj_adjustments_move_the_text_matrix_correctly(inventory):
    adjustments = 0
    for operator in inventory.operators:
        if operator["operator"] != "TJ":
            continue
        array_items = operator["array_items"]
        assert [item["kind"] for item in array_items].count("number") == (
            len(operator["tj_adjustments"]))
        segment_items = [item for item in array_items
                         if item["kind"] == "string"]
        assert len(segment_items) == len(operator["segments"])
        for adjustment in operator["tj_adjustments"]:
            adjustments += 1
            size = operator["segments"][0]["text_state"]["font_size_pt"]
            scale = operator["segments"][0]["text_state"][
                "horizontal_scale"]
            expected_effect = -adjustment["value"] / 1000.0 * size * scale
            assert adjustment["effect_pt"] == pytest.approx(
                expected_effect, abs=1e-8)
            assert adjustment["text_matrix_after"] == pytest.approx(
                _compose(_translate(adjustment["effect_pt"], 0.0),
                         adjustment["text_matrix_before"]), abs=1e-6)
        # The operator's final matrix is the last adjustment's after-matrix
        # when an adjustment follows the final string; otherwise it is the
        # final segment's after-matrix.
        if operator["tj_adjustments"]:
            assert operator["text_matrix_after"] == pytest.approx(
                operator["tj_adjustments"][-1]["text_matrix_after"],
                abs=1e-6) or operator["text_matrix_after"] == pytest.approx(
                operator["segments"][-1]["text_matrix_after"], abs=1e-6)
    assert adjustments == 85


def test_tj_segment_origins_follow_previous_advance_and_adjustment(inventory):
    for operator in inventory.operators:
        if operator["operator"] != "TJ":
            continue
        segments = operator["segments"]
        adjustments = {item["array_index"]: item
                       for item in operator["tj_adjustments"]}
        for index in range(1, len(segments)):
            previous = segments[index - 1]
            current = segments[index]
            previous_array_index = previous["tj_array_index"]
            current_array_index = current["tj_array_index"]
            between = [
                item for item in operator["tj_adjustments"]
                if previous_array_index < item["array_index"]
                < current_array_index]
            expected = previous["text_matrix_after"]
            for item in between:
                expected = _compose(_translate(item["effect_pt"], 0.0),
                                    expected)
            assert current["text_matrix_before"] == pytest.approx(
                expected, abs=1e-6)


# ======================================================================================
# 5. Known problem areas.
# ======================================================================================
def test_material_schedule_rows_preserve_all_seven_columns(inventory):
    area = inventory.known_areas["material_schedule_rows"]
    assert area["row_count"] == 8
    expected_first_row = [
        ("MARK", "006X", 637.921),
        ("DESCRIPTION", "200X75PFC", 655.208),
        ("GRADE", "300+", 687.866),
        ("LENGTH", " 7821", 705.154),
        ("QTY", " 1", 724.844),
        ("SURFACE", " 5.39", 736.848),
        ("WEIGHT", "179.1", 759.178),
    ]
    row = area["rows"][0]
    assert row["text_run_id"] == "A007-P7-FULLTEXT-0030"
    assert len(row["columns"]) == 7
    for column, (role, text, x) in zip(row["columns"], expected_first_row):
        assert column["column"] == role
        assert column["decoded_text"] == text
        assert column["source_origin_display_pt"][0] == pytest.approx(
            x, abs=1e-3)
        assert column["source_origin_display_pt"][1] == pytest.approx(
            72.48, abs=1e-3)
    # The M1.14 single-origin model is shorter than the source row.
    assert row["m1_14_model_span_pt"] == pytest.approx(103.680083, abs=1e-4)
    assert row["source_row_span_pt"] == pytest.approx(134.282588, abs=1e-4)
    assert row["source_row_span_pt"] > row["m1_14_model_span_pt"] + 30


def test_total_row_is_right_to_left_in_content_order(inventory):
    total = inventory.known_areas["total_row"]
    assert total["content_order_texts"] == ["316.5", " 9.57", "TOTAL"]
    assert total["visual_left_to_right_texts"] == ["TOTAL", " 9.57", "316.5"]
    assert total["content_order_is_visual_order"] is False
    assert [item["source_origin_display_pt"][0]
            for item in total["shows"]] == pytest.approx(
        [759.120607, 736.800589, 720.000576], abs=1e-5)
    assert total["m1_14_run_origin_pt"][0] == pytest.approx(759.120607,
                                                           abs=1e-5)
    assert total["m1_14_raw_text"] == "316.5 9.57TOTAL"
    assert total["m1_14_bbox_extends_past_page"] is True
    assert total["source_within_page"] is True
    for item in total["shows"]:
        assert item["source_end_display_pt"][0] < 792.0


def test_title_block_blocks_9_11_15_have_mixed_origins(inventory):
    blocks = {block["bt_block_index"]: block
              for block in inventory.known_areas["title_block_blocks"]["blocks"]}
    assert set(blocks) == {9, 11, 15}
    for block in blocks.values():
        assert block["mixed_origins"] is True
        assert block["distinct_origin_count"] > 1
        assert block["segment_count"] == sum(
            len(operator["segments"]) for operator in inventory.operators
            if operator["bt_block_index"] == block["bt_block_index"])
    assert blocks[9]["segment_count"] == 9
    assert blocks[11]["segment_count"] == 12
    assert blocks[15]["segment_count"] == 15


def test_leading_space_runs_are_classified(inventory):
    area = inventory.known_areas["leading_space_runs"]
    assert area["count"] == 9
    assert area["literal_source_space_count"] == 7
    assert area["pypdf_inserted_count"] == 2
    runs = {run["text_id"]: run for run in area["runs"]}
    for text_id in (
            "A007-P7-FULLTEXT-0020", "A007-P7-FULLTEXT-0022",
            "A007-P7-FULLTEXT-0039", "A007-P7-FULLTEXT-0048",
            "A007-P7-FULLTEXT-0049", "A007-P7-FULLTEXT-0050",
            "A007-P7-FULLTEXT-0051"):
        assert runs[text_id]["literal_leading_space"] is True
        assert runs[text_id]["pypdf_inserted_leading_space"] is False
    for text_id in ("A007-P7-FULLTEXT-0024", "A007-P7-FULLTEXT-0069"):
        assert runs[text_id]["literal_leading_space"] is False
        assert runs[text_id]["pypdf_inserted_leading_space"] is True
        assert runs[text_id]["first_visible_glyph_display_pt"][0] == (
            pytest.approx(runs[text_id]["run_origin_display_pt"][0],
                          abs=1e-6))


# ======================================================================================
# 6. Relationship to the 74 M1.14 runs.
# ======================================================================================
def test_all_74_m1_14_runs_are_related(inventory):
    relation = inventory.m1_14_relation
    assert relation["m1_14_text_run_count"] == 74
    assert relation["linked_run_count"] == 74
    assert relation["contiguous_run_count"] == 74
    assert relation["unmatched_run_count"] == 0
    assert relation["one_segment_run_count"] == 51
    assert relation["multi_segment_run_count"] == 23
    assert relation["one_operator_run_count"] == 69
    assert relation["multi_operator_run_count"] == 5
    segments = {segment["segment_id"]: segment
                for segment in inventory.byte_strings}
    for run in relation["runs"]:
        assert run["status"] == "CONTIGUOUS"
        assert run["linked_segment_ids"]
        assert _stripped(run["linked_decoded_text"]) == _stripped(
            run["raw_text"])
        for segment_id in run["linked_segment_ids"]:
            assert segment_id in segments
        first = segments[run["linked_segment_ids"][0]]
        assert first["origin_display_pt"] == pytest.approx(
            run["display_origin_pt"], abs=1e-5)


def test_segment_to_run_map_is_consistent(inventory):
    relation = inventory.m1_14_relation
    segments = {segment["segment_id"]: segment
                for segment in inventory.byte_strings}
    for segment_id, run_ids in relation["segment_to_text_run_ids"].items():
        assert segment_id in segments
        assert run_ids
        assert sorted(set(run_ids)) == sorted(run_ids)
        assert segments[segment_id]["linked_m1_14_text_run_ids"] == run_ids
    for operator in inventory.operators:
        expected = sorted({run_id for segment in operator["segments"]
                           for run_id in segment["linked_m1_14_text_run_ids"]})
        assert operator["linked_m1_14_text_run_ids"] == expected


# ======================================================================================
# 7. Determinism.
# ======================================================================================
def test_extraction_is_deterministic(inventory):
    second = build_text_position_inventory(SOURCE, M1_14)
    assert second.fingerprint == inventory.fingerprint
    assert (second.canonical_json(include_fingerprint=False)
            == inventory.canonical_json(include_fingerprint=False))
    assert inventory.fingerprint == text_position.inventory_fingerprint(
        json.loads(inventory.canonical_json(include_fingerprint=False)))
