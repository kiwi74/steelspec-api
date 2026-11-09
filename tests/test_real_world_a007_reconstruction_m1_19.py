"""M1.19 — integration of M1.14 geometry and M1.18 text positions.

Proves the new renderer draws every M1.14 path with the M1.17 corrected semantics
and every M1.18 text show at its source origin, preserves the M1.17 baseline path,
and passes the independent verifier that parses the generated PDF directly.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pytest

from app.cad_engine import a007_m1_19_verifier as verifier
from app.cad_engine import a007_reconstruction_text_positions as reconstruction
from app.cad_engine import a007_vector_reconstruction_fidelity as fidelity

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
M1_14 = Path("/tmp/m1_14/a007_full_page_inventory.json")
M1_18 = Path("/tmp/m1_18/a007_text_position_inventory.json")
M1_17_PDF = Path("/tmp/m1_17/package/a007_reconstructed_m1_17.pdf")
M1_14_SHA256 = "2ac00e25a3e4d739c6e7a9ec3821bb3237dce39faae060b0f5e29cd704431c51"
M1_18_SHA256 = "b19260c4a05b27543bdc17ed47260c61a3aa39db736ea0f03b0f0b45fdcb2758"
M1_17_SHA256 = "a17c00dd24738691cc096300479bb53358d55c62224ea8abe57497a2fcd56223"

pytestmark = pytest.mark.skipif(
    not SOURCE.exists() or not M1_14.exists() or not M1_18.exists(),
    reason="the A007 source and both inventories are not present")


@pytest.fixture(scope="module")
def geometry():
    return fidelity.load_inventory(M1_14)


@pytest.fixture(scope="module")
def text_inventory():
    return reconstruction.load_text_position_inventory(M1_18)


@pytest.fixture(scope="module")
def result(geometry, text_inventory):
    sha = hashlib.sha256(M1_18.read_bytes()).hexdigest()
    return reconstruction.reconstruct_pdf_text_positions(
        geometry, text_inventory, sha)


@pytest.fixture(scope="module")
def second_result(geometry, text_inventory):
    sha = hashlib.sha256(M1_18.read_bytes()).hexdigest()
    return reconstruction.reconstruct_pdf_text_positions(
        geometry, text_inventory, sha)


@pytest.fixture(scope="module")
def verification(result, second_result, geometry, text_inventory):
    return verifier.verify_reconstruction(
        result.pdf_bytes, geometry, text_inventory,
        second_pdf_bytes=second_result.pdf_bytes,
        m1_14_path=M1_14, m1_18_path=M1_18, m1_17_path=M1_17_PDF,
        source_path=SOURCE, rebuild_text_inventory=True)


# ======================================================================================
# 1. Identity, non-mutation and determinism.
# ======================================================================================
def test_inputs_are_unchanged(result):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        verifier.EXPECTED_SOURCE_SHA256)
    assert hashlib.sha256(M1_14.read_bytes()).hexdigest() == M1_14_SHA256
    assert hashlib.sha256(M1_18.read_bytes()).hexdigest() == M1_18_SHA256
    if M1_17_PDF.exists():
        assert hashlib.sha256(M1_17_PDF.read_bytes()).hexdigest() == M1_17_SHA256


def test_reconstruction_is_deterministic(result, second_result):
    assert result.pdf_bytes == second_result.pdf_bytes
    assert result.fingerprint == second_result.fingerprint
    assert result.manifest["pdf_sha256"] == result.fingerprint


def test_m1_17_baseline_path_is_preserved(geometry):
    baseline = fidelity.reconstruct_pdf_fidelity(geometry)
    assert baseline.fingerprint == M1_17_SHA256


# ======================================================================================
# 2. Geometry coverage.
# ======================================================================================
def test_geometry_counts_and_semantics(result):
    manifest = result.manifest
    assert manifest["path_count"] == 3657
    assert manifest["skipped_path_count"] == 0
    assert verifier.EXPECTED_PATH_COUNT == 3657
    assert verifier.EXPECTED_CUBIC_COUNT == 354
    # The verifier independently confirms paint operators, stroke width, cubics
    # and path commands against the M1.14 inventory.


def test_pdf_geometry_and_text_counts(verification):
    counts = verification["counts"]
    assert counts["paths"] == 3657
    assert counts["cubic_commands"] == 354
    assert counts["text_show_operators"] == 80
    assert counts["text_strings"] == 159
    assert counts["glyphs"] == 1041
    assert counts["m1_14_runs"] == 74
    assert counts["schedule_columns"] == 56


# ======================================================================================
# 3. Text positions.
# ======================================================================================
def test_all_text_strings_are_drawn_once_at_source_origins(result, text_inventory):
    records = result.manifest["texts"]
    assert len(records) == 159
    assert sum(len(record["text"]) for record in records) == 1041
    assert [record["text"] for record in records] == [
        segment["decoded_text"] for segment in text_inventory["byte_strings"]]
    assert all(record["rendered"] for record in records)
    for record, segment in zip(records, text_inventory["byte_strings"]):
        assert record["rendered_origin_pdf_pt"] == pytest.approx(
            segment["origin_reconstruction_pdf_pt"], abs=1e-6)
        assert record["rendered_rotation_deg"] == pytest.approx(
            90.0 - math.degrees(math.atan2(
                segment["text_matrix_before"][1],
                segment["text_matrix_before"][0])), abs=1e-6)
        assert record["font_size_pt"] == segment["text_state"]["font_size_pt"]
        assert record["horizontal_scale_percent"] == pytest.approx(100.4833,
                                                                   abs=1e-3)


def test_no_separately_positioned_segments_are_concatenated(verification):
    assert verification["checks"]["no_concatenated_multi_show_runs"]["passed"]


def test_schedule_columns_are_at_source_positions(result, text_inventory):
    area = text_inventory["known_areas"]["material_schedule_rows"]
    assert area["row_count"] == 8
    records = {record["segment_id"]: record
               for record in result.manifest["texts"]}
    for row in area["rows"]:
        assert len(row["columns"]) == 7
        for column in row["columns"]:
            record = records[column["segment_id"]]
            display = column["source_origin_display_pt"]
            assert record["text"] == column["decoded_text"]
            assert record["rendered_origin_pdf_pt"] == pytest.approx(
                [display[0], 612.0 - display[1]], abs=1e-6)


def test_total_row_visual_order_and_positions(result, text_inventory):
    total = text_inventory["known_areas"]["total_row"]
    records = {record["segment_id"]: record
               for record in result.manifest["texts"]}
    total_records = [records[item["segment_id"]] for item in total["shows"]]
    assert [record["text"] for record in total_records] == [
        "316.5", " 9.57", "TOTAL"]
    assert [record["rendered_origin_pdf_pt"][0]
            for record in total_records] == pytest.approx(
        [759.120607, 736.800589, 720.000576], abs=1e-5)
    visual = [record["text"] for record in sorted(
        total_records, key=lambda record: record["rendered_origin_pdf_pt"][0])]
    assert visual == ["TOTAL", " 9.57", "316.5"]
    assert "316.5 9.57TOTAL" not in {
        record["text"] for record in result.manifest["texts"]}
    assert total["source_within_page"] is True


def test_title_block_mixed_origins(result, text_inventory):
    records = {record["segment_id"]: record
               for record in result.manifest["texts"]}
    blocks = {block["bt_block_index"]: block
              for block in text_inventory["known_areas"][
                  "title_block_blocks"]["blocks"]}
    assert set(blocks) == {9, 11, 15}
    for block in blocks.values():
        assert block["mixed_origins"] is True
        for show in block["shows"]:
            record = records[show["segment_id"]]
            display = show["source_origin_display_pt"]
            assert record["text"] == show["decoded_text"]
            assert record["rendered_origin_pdf_pt"] == pytest.approx(
                [display[0], 612.0 - display[1]], abs=1e-6)


def test_leading_spaces_are_source_spaces_only(result, text_inventory):
    records = {record["segment_id"]: record
               for record in result.manifest["texts"]}
    edge = text_inventory["known_areas"]["leading_space_runs"]
    assert edge["count"] == 9
    assert edge["literal_source_space_count"] == 7
    assert edge["pypdf_inserted_count"] == 2
    for item in edge["runs"]:
        first = records[item["linked_segment_ids"][0]]
        assert first["text"] == item["first_segment_decoded_text"]
        if item["literal_leading_space"]:
            assert first["text"].startswith(" ")
        if item["pypdf_inserted_leading_space"]:
            assert not first["text"].startswith(" ")


# ======================================================================================
# 4. Independent verifier.
# ======================================================================================
def test_independent_verifier_passes(verification):
    assert verification["passed"] is True
    for name, check in verification["checks"].items():
        assert check["passed"], (name, check["detail"])
    assert verification["position_errors"]["schedule_max_origin_error_pt"] < 0.01


def test_verifier_catches_wrong_origin(geometry, text_inventory, result):
    # Perturb the expected inventory in memory; the verifier must not trust the
    # renderer manifest and must notice the mismatch.
    import copy
    altered = copy.deepcopy(text_inventory)
    # Move the source text matrix by 5 pt in content y (display x).
    altered["byte_strings"][0]["text_matrix_before"][5] += 5.0
    altered["fingerprint"] = text_inventory["fingerprint"]
    report = verifier.verify_reconstruction(
        result.pdf_bytes, geometry, altered)
    assert report["passed"] is False
    assert report["checks"]["text_origins_match_source"]["passed"] is False
