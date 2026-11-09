"""M1.16 — A007 visual-fidelity reconstruction: line width, font, text and graphics state.

Proves the M1.16 renderer reads the M1.14 inventory only, applies the source CTM scale to
stroke and dash (0.24), uses the documented Andale Mono substitute, preserves every path,
curve and text, and materially reduces line-weight mismatch without changing geometry.
M1.17 adds the source even-odd fill rule to the content-stream expectations.
"""
from __future__ import annotations

import hashlib
import inspect
import json
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader
from pypdf.generic import ContentStream

from app.cad_engine import a007_full_page_inventory as inventory_module
from app.cad_engine import a007_vector_reconstruction as baseline
from app.cad_engine import a007_vector_reconstruction_fidelity as fidelity

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
PREVIOUS = Path("/tmp/m1_15/a007_reconstructed.pdf")
EXPECTED_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def inventory_path(tmp_path_factory) -> Path:
    inventory = inventory_module.build_full_page_inventory(SOURCE)
    assert inventory.fingerprint == EXPECTED_FINGERPRINT
    path = tmp_path_factory.mktemp("m1_16_inventory") / "inventory.json"
    inventory_module.write_inventory_json(inventory, path)
    return path


@pytest.fixture(scope="module")
def inventory(inventory_path):
    return fidelity.load_inventory(inventory_path)


@pytest.fixture(scope="module")
def result(inventory):
    return fidelity.reconstruct_pdf_fidelity(inventory)


# ======================================================================================
# 1. Line-weight correction.
# ======================================================================================
def test_source_ctm_scale_is_applied_to_stroke_and_dash(result, inventory):
    assert result.manifest.effective_ctm_scale == 0.24
    for path, manifest_path in zip(inventory["paths"], result.manifest.paths):
        assert manifest_path["raw_line_width_pt"] == 1.0
        assert manifest_path["ctm_scale"] == pytest.approx(0.24, abs=1e-9)
        assert manifest_path["effective_line_width_pt"] == pytest.approx(
            0.24, abs=1e-9)
        assert manifest_path["effective_dash"] == pytest.approx(
            [float(value) * 0.24 for value in path.get("dash", ())], abs=1e-9)
        assert manifest_path["line_cap"] == 0
        assert manifest_path["line_join"] == 0
        assert manifest_path["miter_limit"] == 10
    assert result.manifest.graphics_state["effective_line_width_pt"] == 0.24
    assert result.manifest.graphics_state["ctm_scale_counts"] == {0.24: 3657}


def test_pdf_writes_effective_width_not_raw_width(result):
    reader = PdfReader(BytesIO(result.pdf_bytes))
    page = reader.pages[0]
    assert list(page.mediabox) == [0, 0, 792, 612]
    assert not page.get("/Resources", {}).get("/XObject")
    content = ContentStream(page.get_contents(), reader)
    widths = []
    counts = {}
    for operands, operator in content.operations:
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        counts[op] = counts.get(op, 0) + 1
        if op == "w":
            widths.append(round(float(operands[0]), 6))
    assert counts.get("w") == 3657
    assert counts.get("c") == 354
    assert counts.get("S") == 3446
    # M1.17: every source fill is f* (even-odd); M1.16 emitted non-zero `f`.
    assert counts.get("f*") == 211
    assert counts.get("f") is None
    assert counts.get("m") == 3657
    assert counts.get("Tj") == 74
    assert counts.get("Tz") == 74
    assert set(widths) == {0.24}


# ======================================================================================
# 2. Geometry, paths, curves, determinism.
# ======================================================================================
def test_all_paths_texts_and_curves_are_preserved(result, inventory):
    manifest = result.manifest
    assert manifest.path_count == 3657
    assert manifest.text_count == 74
    assert manifest.skipped_paths == ()
    assert [item["path_id"] for item in manifest.paths] == [
        item["path_id"] for item in inventory["paths"]]
    assert [item["text_id"] for item in manifest.texts] == [
        item["text_id"] for item in inventory["text_runs"]]
    assert sum(item["curve_count"] for item in manifest.paths) == 354
    manifest_curves = [command for item in manifest.paths
                       for command in item["curve_commands"]]
    assert len(manifest_curves) == 354
    assert all(len(command["points_content_pt"]) == 4
               for command in manifest_curves)
    for manifest_path, source_path in zip(manifest.paths, inventory["paths"]):
        assert manifest_path["ctm"] == source_path["ctm"]
        assert manifest_path["commands_sha256"] == hashlib.sha256(
            json.dumps(source_path["commands"], sort_keys=True,
                       separators=(",", ":")).encode("utf-8")).hexdigest()
        assert manifest_path["curve_commands"] == [
            {"kind": command["kind"],
             "operator_index": command["operator_index"],
             "points_content_pt": command["points_content_pt"]}
            for command in source_path["commands"]
            if command["kind"] in ("C", "V", "Y")
        ]


def test_reconstruction_is_deterministic(result, inventory):
    second = fidelity.reconstruct_pdf_fidelity(inventory)
    assert second.pdf_bytes == result.pdf_bytes
    assert second.fingerprint == result.fingerprint
    assert second.manifest.canonical_json() == result.manifest.canonical_json()


def test_renderer_does_not_read_source_or_existing_generator():
    source = inspect.getsource(fidelity.reconstruct_pdf_fidelity)
    assert "PdfReader" not in source
    assert "ASSY.pdf" not in source
    assert "drawing_generator" not in source
    module = Path(fidelity.__file__).read_text(encoding="utf-8")
    assert "FABS" not in module
    assert "GA.pdf" not in module
    assert "a007_assembly_elevation" not in module


# ======================================================================================
# 3. Font recovery/substitution and text fidelity.
# ======================================================================================
def test_font_investigation_records_embedded_source_font_and_substitute():
    investigation = fidelity.investigate_source_fonts(SOURCE)
    assert investigation["fonts"]
    font = investigation["fonts"][0]
    assert font["subtype"] == "/TrueType"
    assert font["base_font"].endswith("LucidaConsole")
    assert font["width_count"] == 66
    assert font["width_sample"] == [603, 603, 603, 603, 603]
    assert font["to_unicode_present"] is False
    assert font["font_program_embedded"] is True
    assert font["font_file2_length"] == 12588
    assert "hmtx" in font["technical_extraction"]
    assert "Not established" in font["legal_reuse"]
    substitute = investigation["substitute"]
    assert substitute["installed_lucida_console"] is False
    assert substitute["selected"] in ("Andale Mono", "Courier")
    assert abs(substitute["width_delta_fraction"]) < 0.01


def test_text_strings_origins_rotations_and_widths(result, inventory):
    assert result.manifest.font_used in ("A007AndaleMono", "Courier")
    assert result.manifest.font_substitutions
    for manifest_text, source_text in zip(result.manifest.texts,
                                          inventory["text_runs"]):
        assert manifest_text["text"] == (
            source_text.get("raw_text") or source_text.get("text"))
        assert manifest_text["decoded_text"] == source_text.get("text")
        assert manifest_text["origin_pdf_pt"] == pytest.approx([
            float(source_text["content_origin_pt"][1]),
            612.0 - float(source_text["content_origin_pt"][0])], abs=1e-6)
        assert manifest_text["rotation_pdf_deg"] == pytest.approx(
            90.0 - float(source_text["rotation_deg"]), abs=1e-6)
        assert manifest_text["source_width_em"] == 0.603
        if result.manifest.font_used == "A007AndaleMono":
            assert manifest_text["horizontal_scale_percent"] == pytest.approx(
                100.0 * 0.603 / 0.6001, abs=1e-6)
    raw = [item for item in inventory["text_runs"]
           if item["text"].startswith("006X 200X75PFC")]
    assert raw
    assert "  " in raw[0]["raw_text"]


def test_six_undecoded_operators_are_reported_not_invented():
    investigation = fidelity._undecoded_operator_investigation(
        SOURCE, (9180, 9223, 9248, 10615, 10678, 11812))
    assert [item["operator_index"] for item in investigation] == [
        9180, 9223, 9248, 10615, 10678, 11812]
    for item in investigation:
        assert item["present"] is True
        assert item["decoded_unicode"] is False
        assert item["byte_codes"]
        assert "no text is invented" in item["reason"]


# ======================================================================================
# 4. Comparison package and material improvement.
# ======================================================================================
@pytest.mark.skipif(not PREVIOUS.exists(), reason="the M1.15 baseline PDF is absent")
def test_comparison_package_materially_improves_line_weights(tmp_path, inventory_path):
    output = tmp_path / "m1_16"
    report = fidelity.write_fidelity_package(
        inventory_path, SOURCE, output, PREVIOUS, dpi=300)
    assert report["m1_15_pdf_sha256"] == fidelity.M1_15_PDF_SHA256
    for name in fidelity.VIEW_BOXES:
        record = report["view_reports"][name]
        assert record["status"] == "REPRODUCED", (name, record["status"])
        assert record["new"]["dark_pixel_ratio"] < 1.20, name
        assert record["new"]["dark_pixel_ratio"] < record["previous"]["dark_pixel_ratio"], name
        assert report["missing_extra"][name]["missing_paths"] == []
        assert report["missing_extra"][name]["extra_paths"] == []
        assert record["text_bbox_clipping"] == [], name
        for suffix in ("comparison.png", "original.png", "new.png",
                       "previous.png", "overlay.png", "difference.png"):
            assert (output / f"a007_{name.lower()}_{suffix}").exists()
    main = report["view_reports"]["MAIN_ELEVATION"]
    assert main["new"]["line_thickness"]["median_px"] <= 1.0
    assert main["previous"]["line_thickness"]["median_px"] >= 3.0
    detail = report["view_reports"]["ENLARGED_DETAIL"]
    assert detail["new"]["text_regions"]["linework_recall"] > detail[
        "previous"]["text_regions"]["linework_recall"] + 0.2
    assert report["text_fidelity"]["rendered_text_runs"] == 74
    assert report["curve_fidelity"]["rendered_curve_commands"] == 354
    assert report["skipped_paths"] == []
    assert report["font_investigation"]["substitute"]["selected"] in (
        "Andale Mono", "Courier")
    assert (output / "a007_reconstructed_fidelity.pdf").exists()
    assert (output / "a007_fidelity_validation.json").exists()
    assert (output / "a007_fidelity_validation.txt").exists()
    assert (output / "a007_fidelity_manifest.json").exists()


def test_source_and_inventory_are_unchanged(inventory_path, inventory, result):
    before_source = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    before_inventory = hashlib.sha256(inventory_path.read_bytes()).hexdigest()
    fidelity.reconstruct_pdf_fidelity(inventory)
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == before_source
    assert hashlib.sha256(inventory_path.read_bytes()).hexdigest() == before_inventory
    if PREVIOUS.exists():
        assert hashlib.sha256(PREVIOUS.read_bytes()).hexdigest() == (
            fidelity.M1_15_PDF_SHA256)


def test_no_engineering_classification_or_source_coordinates_change(result, inventory):
    source_by_id = {item["path_id"]: item for item in inventory["paths"]}
    for item in result.manifest.paths:
        classification = str(item.get("classification") or "")
        for forbidden in ("HOLE", "BOLT", "WELD", "PLATE"):
            assert forbidden not in classification
        assert item["ctm"] == source_by_id[item["path_id"]]["ctm"]
    assert result.manifest.as_mapping()["no_original_pdf_background"] is True
    assert result.manifest.as_mapping()["no_engineering_geometry"] is True
