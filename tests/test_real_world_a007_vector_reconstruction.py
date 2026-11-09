"""M1.15 — independent A007 source-vector reconstruction and render validation.

Proves that the M1.14 inventory alone can reconstruct the drawing's linework, cubics, fills,
text strings, origins and rotations into a new vector PDF, without using the source PDF as
a background. The comparison helpers read the source only to produce validation crops.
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
from app.cad_engine import a007_vector_reconstruction as reconstruction

SOURCE = Path("/Users/chad/sarsfield-source/ASSY.pdf")
EXPECTED_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")

pytestmark = pytest.mark.skipif(
    not SOURCE.exists(), reason="the A007 source PDF is not present")


@pytest.fixture(scope="module")
def inventory_path(tmp_path_factory) -> Path:
    inventory = inventory_module.build_full_page_inventory(SOURCE)
    assert inventory.fingerprint == EXPECTED_FINGERPRINT
    path = tmp_path_factory.mktemp("m1_15_inventory") / "inventory.json"
    inventory_module.write_inventory_json(inventory, path)
    return path


@pytest.fixture(scope="module")
def inventory(inventory_path):
    return reconstruction.load_inventory(inventory_path)


@pytest.fixture(scope="module")
def result(inventory):
    return reconstruction.reconstruct_pdf(inventory)


# ======================================================================================
# 1. Inventory gate and determinism.
# ======================================================================================
def test_load_inventory_rejects_a_changed_fingerprint(tmp_path, inventory_path):
    payload = json.loads(inventory_path.read_text())
    payload["fingerprint"] = "0" * 64
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(payload))
    with pytest.raises(reconstruction.ReconstructionError):
        reconstruction.load_inventory(bad)


def test_reconstruction_is_deterministic(result, inventory):
    second = reconstruction.reconstruct_pdf(inventory)
    assert second.pdf_bytes == result.pdf_bytes
    assert second.fingerprint == result.fingerprint
    assert second.manifest.canonical_json() == result.manifest.canonical_json()


def test_source_inventory_bytes_are_unchanged(inventory_path, inventory):
    before = hashlib.sha256(inventory_path.read_bytes()).hexdigest()
    reconstruction.reconstruct_pdf(inventory)
    after = hashlib.sha256(inventory_path.read_bytes()).hexdigest()
    assert before == after


# ======================================================================================
# 2. Complete path/text accounting and style provenance.
# ======================================================================================
def test_every_inventory_path_and_text_is_rendered(result, inventory):
    manifest = result.manifest
    assert manifest.path_count == 3657
    assert manifest.text_count == 74
    assert manifest.skipped_paths == ()
    assert [item["path_id"] for item in manifest.paths] == [
        path["path_id"] for path in inventory["paths"]]
    assert [item["text_id"] for item in manifest.texts] == [
        text["text_id"] for text in inventory["text_runs"]]
    assert [item["operator_start"] for item in manifest.paths] == sorted(
        item["operator_start"] for item in manifest.paths)
    for manifest_path, source_path in zip(manifest.paths, inventory["paths"]):
        assert manifest_path["operator_start"] == source_path["operator_start"]
        assert manifest_path["operator_end"] == source_path["operator_end"]
        assert manifest_path["ctm"] == source_path["ctm"]
        assert manifest_path["line_width_pt"] == source_path["line_width_pt"]
        assert manifest_path["dash"] == source_path["dash"]
        assert manifest_path["dash_phase"] == source_path["dash_phase"]
        assert manifest_path["stroke_color"] == source_path["stroke_color"]
        assert manifest_path["fill_color"] == source_path["fill_color"]
        assert manifest_path["commands_sha256"] == hashlib.sha256(
            json.dumps(source_path["commands"], sort_keys=True,
                       separators=(",", ":")).encode("utf-8")).hexdigest()


def test_all_cubic_control_points_are_preserved(result, inventory):
    curve_commands = [
        command
        for path in inventory["paths"]
        for command in path["commands"]
        if command["kind"] in ("C", "V", "Y")
    ]
    assert len(curve_commands) == 354
    manifest_curves = [
        command for path in result.manifest.paths
        for command in path["curve_commands"]
    ]
    assert len(manifest_curves) == 354
    assert manifest_curves == [
        {"kind": command["kind"],
         "operator_index": command["operator_index"],
         "points_content_pt": command["points_content_pt"]}
        for command in curve_commands
    ]
    assert all(len(command["points_content_pt"]) == 4
               for command in manifest_curves)


# ======================================================================================
# 3. PDF is a new vector drawing, not the source page.
# ======================================================================================
def test_reconstructed_pdf_is_a_new_vector_page(result):
    reader = PdfReader(BytesIO(result.pdf_bytes))
    page = reader.pages[0]
    assert list(page.mediabox) == [0, 0, 792, 612]
    assert reader.metadata is not None
    resources = page.get("/Resources") or {}
    assert not resources.get("/XObject")
    content = ContentStream(page.get_contents(), reader)
    counts = {}
    for _, operator in content.operations:
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        counts[op] = counts.get(op, 0) + 1
    assert counts.get("c") == 354
    assert counts.get("S") == 3446
    assert counts.get("f") == 211
    assert counts.get("m") == 3657
    assert counts.get("Tj") == 74


def test_reconstruction_function_does_not_read_the_source_or_drawing_generator():
    source = inspect.getsource(reconstruction.reconstruct_pdf)
    assert "PdfReader" not in source
    assert "ASSY.pdf" not in source
    assert "drawing_generator" not in source
    module_source = Path(reconstruction.__file__).read_text(encoding="utf-8")
    assert "FABS" not in module_source
    assert "GA.pdf" not in module_source
    assert "a007_assembly_elevation" not in module_source


# ======================================================================================
# 4. Transform, page rotation, text origin/rotation.
# ======================================================================================
def test_content_display_pdf_transform_and_text_rotation(result, inventory):
    # Content point -> rotated display -> PDF page point.
    assert reconstruction._pdf_point((100.0, 250.0)) == (250.0, 512.0)
    for manifest_text, source_text in zip(result.manifest.texts,
                                          inventory["text_runs"]):
        expected_x = float(source_text["content_origin_pt"][1])
        expected_y = 612.0 - float(source_text["content_origin_pt"][0])
        assert manifest_text["origin_pdf_pt"] == pytest.approx(
            [expected_x, expected_y], abs=1e-6)
        assert manifest_text["rotation_pdf_deg"] == pytest.approx(
            90.0 - float(source_text["rotation_deg"]), abs=1e-6)
        assert manifest_text["text"] == source_text["text"]


def test_text_fidelity_is_explicit(result, inventory):
    manifest = result.manifest
    assert sum(1 for item in manifest.texts if item.get("drawn")) == 74
    assert manifest.undecoded_show_operator_indices == (9180, 9223, 9248, 10615,
                                                        10678, 11812)
    assert manifest.font_substitutions == {"LucidaConsole→Courier": 74}
    assert all(item.get("font_substituted") for item in manifest.texts)
    assert {item["text_id"] for item in manifest.texts} == {
        item["text_id"] for item in inventory["text_runs"]}


# ======================================================================================
# 5. Comparison package and per-view metrics.
# ======================================================================================
def test_comparison_package_renders_four_views(tmp_path, inventory_path):
    output = tmp_path / "m1_15"
    report = reconstruction.write_reconstruction_package(
        inventory_path, SOURCE, output, dpi=150)
    assert report["reconstruction_pdf_sha256"]
    for name in reconstruction.VIEW_BOXES:
        record = report["view_reports"][name]
        assert record["status"] == "REPRODUCED", (name, record)
        assert record["linework_only"]["linework_recall"] >= 0.85
        assert record["linework_only"]["linework_precision"] >= 0.75
        assert report["missing_extra"][name]["missing_paths"] == []
        assert report["missing_extra"][name]["extra_paths"] == []
        for suffix in ("comparison.png", "original.png", "reconstructed.png",
                       "overlay.png", "difference.png"):
            assert (output / f"a007_{name.lower()}_{suffix}").exists()
    assert report["text_fidelity"]["rendered_text_runs"] == 74
    assert report["text_fidelity"]["font_substitutions"] == {
        "LucidaConsole→Courier": 74}
    assert report["curve_fidelity"]["inventory_curve_commands"] == 354
    assert report["curve_fidelity"]["rendered_curve_commands"] == 354
    assert report["skipped_paths"] == []
    assert (output / "a007_reconstructed.pdf").exists()
    assert (output / "a007_render_validation.json").exists()
    assert (output / "a007_render_validation.txt").exists()
    assert (output / "a007_reconstruction_manifest.json").exists()


def test_no_engineering_classification_is_created(result):
    for item in result.manifest.paths:
        classification = str(item.get("classification") or "")
        for forbidden in ("HOLE", "BOLT", "WELD", "PLATE"):
            assert forbidden not in classification
    for item in result.manifest.texts:
        classification = str(item.get("classification") or "")
        for forbidden in ("HOLE", "BOLT", "WELD", "PLATE"):
            assert forbidden not in classification
    assert result.manifest.as_mapping()["no_engineering_geometry"] is True
    assert result.manifest.as_mapping()["no_original_pdf_background"] is True
