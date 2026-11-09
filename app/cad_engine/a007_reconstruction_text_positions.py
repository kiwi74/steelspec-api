"""M1.19 — integrate the M1.18 character-level text positions into A007.

The renderer draws:

  * every M1.14 source path with the M1.16/M1.17 corrected path semantics
    (effective 0.24 pt stroke, scaled dashes, explicit caps/joins, source even-odd
    fill); and
  * every M1.18 individual text-show segment at its own source-derived origin,
    with its source text state, instead of one M1.14 merged run per BT block.

The M1.16/M1.17 renderer path (`a007_vector_reconstruction_fidelity.py`) and the
M1.17 baseline PDF are not modified or regenerated.  This module is an additional
renderer; it imports the verified path helper and the M1.18 inventory.

TEXT RULES
==========
Each segment is drawn once.  Segments inside a TJ array are not concatenated: each
one is placed at the origin computed by the M1.18 extraction, which already
includes the preceding glyph advances and TJ adjustments.  Visual reading order is
therefore a property of coordinates, not of content-stream order.  The source
literal leading spaces are drawn; pypdf-inserted spaces are not present in the
M1.18 segments.  Character spacing, word spacing, rise, horizontal scaling and text
render mode are applied from the source text state.  Rise is applied with the text
object's ``Ts``; the translation origin is recomputed without rise to avoid double
counting.

The substitute font is Andale Mono (0.6001 em) with a horizontal scale of
100 * 0.603 * source_tz / substitute_width_em, matching the source 0.603 em
advance.  Courier (0.600 em) is the documented fallback.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from reportlab.pdfgen import canvas as pdfcanvas

from app.cad_engine import a007_text_position_inventory as text_position
from app.cad_engine import a007_vector_reconstruction as base
from app.cad_engine import a007_vector_reconstruction_fidelity as fidelity

__all__ = [
    "SCHEMA",
    "M1_18_FINGERPRINT",
    "M1_17_PDF_SHA256",
    "SOURCE_WIDTH_EM",
    "ReconstructionResult",
    "ReconstructionError",
    "load_text_position_inventory",
    "reconstruct_pdf_text_positions",
    "write_reconstruction_pdf",
    "reconstruction_fingerprint",
]

SCHEMA = "steelspec-a007-reconstruction-text-positions-1"
M1_18_FINGERPRINT = (
    "556667f0109b90282eb3a5fe4fbe0ad77f34452bdc4f9d1fb03385e4574a0c79")
M1_17_PDF_SHA256 = (
    "a17c00dd24738691cc096300479bb53358d55c62224ea8abe57497a2fcd56223")
M1_17_PDF_PATH = Path("/tmp/m1_17/package/a007_reconstructed_m1_17.pdf")
SOURCE_WIDTH_EM = 0.603
ANDALE_WIDTH_EM = 0.6001
COURIER_WIDTH_EM = 0.600
PAGE_WIDTH_PT = 792.0
PAGE_HEIGHT_PT = 612.0
EXPECTED_PATH_COUNT = 3657
EXPECTED_TEXT_SEGMENT_COUNT = 159
EXPECTED_GLYPH_COUNT = 1041
EXPECTED_TEXT_OPERATOR_COUNT = 80
EXPECTED_M1_14_RUNS = 74


class ReconstructionError(ValueError):
    """The inventories cannot support the requested reconstruction."""


@dataclass(frozen=True)
class ReconstructionResult:
    pdf_bytes: bytes
    manifest: Mapping[str, Any]

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.pdf_bytes).hexdigest()


# --------------------------------------------------------------------------------------
# Row-vector matrix helpers (same convention as the M1.18 extraction).
# --------------------------------------------------------------------------------------
def _compose(first: Sequence[float], second: Sequence[float]
             ) -> tuple[float, float, float, float, float, float]:
    a, b, c, d, e, f = (float(v) for v in first)
    na, nb, nc, nd, ne, nf = (float(v) for v in second)
    return (a * na + b * nc, a * nb + b * nd,
            c * na + d * nc, c * nb + d * nd,
            e * na + f * nc + ne, e * nb + f * nd + nf)


def _apply(matrix: Sequence[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = (float(v) for v in matrix)
    return (a * x + c * y + e, b * x + d * y + f)


def _base_origin_pdf(segment: Mapping[str, Any]) -> tuple[float, float]:
    """Origin without text rise, in the 792 x 612 reconstruction page."""
    ctm = segment["ctm_before"]
    tm = segment["text_matrix_before"]
    content = _apply(_compose(tm, ctm), 0.0, 0.0)
    display = (content[1], content[0])
    return (display[0], PAGE_HEIGHT_PT - display[1])


def _rotation_pdf(segment: Mapping[str, Any]) -> float:
    a, b = segment["text_matrix_before"][0], segment["text_matrix_before"][1]
    return 90.0 - math.degrees(math.atan2(b, a))


def _matrix_scale(segment: Mapping[str, Any]) -> float:
    a, b = segment["text_matrix_before"][0], segment["text_matrix_before"][1]
    return math.hypot(a, b)


def _matrix_uniform(segment: Mapping[str, Any]) -> bool:
    a, b, c, d = segment["text_matrix_before"][:4]
    return (abs(math.hypot(a, b) - math.hypot(c, d)) <= 1e-8
            and abs(a * c + b * d) <= 1e-8)


def _rgb(colour: Mapping[str, Any] | None) -> tuple[float, float, float]:
    if not colour:
        return (0.0, 0.0, 0.0)
    if colour.get("rgb"):
        values = [float(value) for value in colour["rgb"][:3]]
        return (values[0], values[1], values[2])
    space = colour.get("space")
    components = [float(value) for value in colour.get("components", ())]
    if space == "DeviceGray" and components:
        return (components[0], components[0], components[0])
    if space == "DeviceCMYK" and len(components) >= 4:
        c, m, y, k = components[:4]
        return (1.0 - min(1.0, c + k), 1.0 - min(1.0, m + k),
                1.0 - min(1.0, y + k))
    return (0.0, 0.0, 0.0)


def _substitute_width(font_name: str) -> float:
    return ANDALE_WIDTH_EM if font_name != "Courier" else COURIER_WIDTH_EM


# --------------------------------------------------------------------------------------
# Inventories.
# --------------------------------------------------------------------------------------
def load_text_position_inventory(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != text_position.SCHEMA:
        raise ReconstructionError(
            f"text-position schema is {data.get('schema')!r}, expected "
            f"{text_position.SCHEMA!r}")
    if data.get("source", {}).get("sha256") != text_position.SOURCE_SHA256:
        raise ReconstructionError("text-position source SHA-256 differs from A007")
    fingerprint = text_position.inventory_fingerprint(data)
    if fingerprint != M1_18_FINGERPRINT or data.get("fingerprint") != fingerprint:
        raise ReconstructionError(
            f"text-position fingerprint is {data.get('fingerprint')!r}/"
            f"{fingerprint!r}, expected {M1_18_FINGERPRINT!r}")
    accounting = data.get("accounting", {})
    if accounting.get("show_operator_count") != EXPECTED_TEXT_OPERATOR_COUNT:
        raise ReconstructionError("text-position inventory has the wrong show count")
    if accounting.get("byte_string_count") != EXPECTED_TEXT_SEGMENT_COUNT:
        raise ReconstructionError("text-position inventory has the wrong string count")
    return data


# --------------------------------------------------------------------------------------
# Rendering.
# --------------------------------------------------------------------------------------
def _draw_geometry(canvas: pdfcanvas.Canvas, geometry: Mapping[str, Any]
                   ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    manifest_paths = []
    skipped = []
    for path in sorted(geometry["paths"],
                       key=lambda item: (item["operator_start"],
                                         item["operator_end"],
                                         item["path_id"])):
        stroke, fill, _ = base._path_paint(path)
        if not stroke and not fill:
            skipped.append({"path_id": path["path_id"],
                            "paint_operator": path.get("paint_operator"),
                            "reason": "no stroke and no fill"})
            continue
        scale, uniform = fidelity._uniform_scale(
            path.get("ctm") or [1, 0, 0, 1, 0, 0])
        fidelity._draw_path_fidelity(canvas, path)
        manifest_paths.append({
            "path_id": path["path_id"],
            "operator_start": path["operator_start"],
            "operator_end": path["operator_end"],
            "paint_operator": path.get("paint_operator"),
            "raw_line_width_pt": path.get("line_width_pt"),
            "ctm": path.get("ctm"),
            "ctm_scale": round(scale, 6),
            "ctm_uniform": uniform,
            "effective_line_width_pt": round(
                float(path.get("line_width_pt", 1.0)) * scale, 6),
            "raw_dash": path.get("dash"),
            "effective_dash": [round(float(value) * scale, 6)
                               for value in path.get("dash", ())],
            "dash_phase": path.get("dash_phase"),
            "stroke_color": path.get("stroke_color"),
            "fill_color": path.get("fill_color"),
            "line_cap": 0,
            "line_join": 0,
            "miter_limit": 10,
            "command_count": len(path.get("commands", ())),
            "commands_sha256": hashlib.sha256(json.dumps(
                path.get("commands", ()), sort_keys=True,
                separators=(",", ":")).encode("utf-8")).hexdigest(),
            "curve_count": sum(1 for command in path.get("commands", ())
                               if command["kind"] in ("C", "V", "Y")),
            "curve_commands": [
                {"kind": command["kind"],
                 "operator_index": command["operator_index"],
                 "points_content_pt": command["points_content_pt"]}
                for command in path.get("commands", ())
                if command["kind"] in ("C", "V", "Y")],
            "content_bbox_pt": path.get("content_bbox_pt"),
            "display_bbox_pt": path.get("display_bbox_pt"),
            "view": path.get("view"),
            "classification": path.get("classification"),
            "coverage_status": path.get("coverage_status"),
            "requires_human_review": path.get("requires_human_review"),
        })
    return manifest_paths, skipped


def _draw_text_segment(canvas: pdfcanvas.Canvas, segment: Mapping[str, Any],
                       font_name: str, substitute_width: float
                       ) -> dict[str, Any]:
    text = segment["decoded_text"]
    state = segment["text_state"]
    size = float(state["font_size_pt"])
    source_tz = float(state["horizontal_scale"])
    horizontal_scale = 100.0 * (SOURCE_WIDTH_EM * source_tz / substitute_width)
    char_spacing = float(state["char_spacing_pt"])
    word_spacing = float(state["word_spacing_pt"])
    rise = float(state["rise_pt"])
    render_mode = int(state["render_mode"])
    rotation = _rotation_pdf(segment)
    matrix_scale = _matrix_scale(segment)
    uniform = _matrix_uniform(segment)
    origin = _base_origin_pdf(segment)
    fill_rgb = _rgb(state.get("fill_colour"))
    stroke_rgb = _rgb(state.get("stroke_colour"))
    rendered = segment["decoding_status"] == "DECODED" and bool(text)
    if rendered:
        canvas.saveState()
        canvas.translate(origin[0], origin[1])
        if rotation:
            canvas.rotate(rotation)
        if matrix_scale and abs(matrix_scale - 1.0) > 1e-9:
            canvas.scale(matrix_scale, matrix_scale)
        canvas.setFillColorRGB(*fill_rgb)
        canvas.setStrokeColorRGB(*stroke_rgb)
        # Only stroke text modes consume the line width; the source text is
        # fill-only, so this avoids an extra `w` per segment.
        if render_mode in (1, 2, 5, 6):
            canvas.setLineWidth(0.24)
        text_object = canvas.beginText(0.0, 0.0)
        text_object.setFont(font_name, size)
        text_object.setHorizScale(horizontal_scale)
        text_object.setCharSpace(char_spacing)
        text_object.setWordSpace(word_spacing)
        text_object.setRise(rise)
        text_object.setTextRenderMode(render_mode)
        text_object.textOut(text)
        canvas.drawText(text_object)
        canvas.restoreState()
    return {
        "segment_id": segment["segment_id"],
        "show_operator_id": segment["show_operator_id"],
        "operator_index": segment["operator_index"],
        "operator": segment["operator"],
        "tj_segment_index": segment["tj_segment_index"],
        "text": text,
        "decoding_status": segment["decoding_status"],
        "raw_bytes_sha256": segment["raw_bytes_sha256"],
        "source_origin_reconstruction_pdf_pt":
            segment["origin_reconstruction_pdf_pt"],
        "rendered_origin_pdf_pt": [round(origin[0], 9), round(origin[1], 9)],
        "text_matrix_before": segment["text_matrix_before"],
        "ctm_before": segment["ctm_before"],
        "rendered_rotation_deg": round(rotation, 9),
        "matrix_scale": round(matrix_scale, 9),
        "matrix_uniform": uniform,
        "font_size_pt": size,
        "horizontal_scale_percent": round(horizontal_scale, 9),
        "source_horizontal_scale": source_tz,
        "char_spacing_pt": char_spacing,
        "word_spacing_pt": word_spacing,
        "rise_pt": rise,
        "render_mode": render_mode,
        "fill_rgb": [round(value, 9) for value in fill_rgb],
        "stroke_rgb": [round(value, 9) for value in stroke_rgb],
        "font_used": font_name,
        "source_font_resource": state["font_resource"],
        "source_font_base_font": state["font_base_font"],
        "linked_m1_14_text_run_ids":
            list(segment.get("linked_m1_14_text_run_ids", ())),
        "area_tags": list(segment.get("area_tags", ())),
        "rendered": rendered,
        "draw_order": segment["segment_sequence"],
    }


def reconstruct_pdf_text_positions(
        geometry_inventory: Mapping[str, Any],
        text_inventory: Mapping[str, Any],
        text_inventory_sha256: str,
) -> ReconstructionResult:
    """Draw the full A007 page from M1.14 geometry and M1.18 text segments."""
    if geometry_inventory.get("fingerprint") != (
            fidelity.EXPECTED_INVENTORY_FINGERPRINT):
        raise ReconstructionError("M1.14 inventory fingerprint changed")
    if geometry_inventory.get("source", {}).get("sha256") != (
            fidelity.EXPECTED_SOURCE_SHA256):
        raise ReconstructionError("M1.14 source SHA-256 changed")
    if text_inventory.get("fingerprint") != M1_18_FINGERPRINT:
        raise ReconstructionError("M1.18 fingerprint changed")
    if text_inventory.get("source", {}).get("sha256") != (
            fidelity.EXPECTED_SOURCE_SHA256):
        raise ReconstructionError("M1.18 source SHA-256 changed")

    font_name, font_path, andale_used, font_note = fidelity._register_font()
    substitute_width = _substitute_width(font_name)
    buffer = io.BytesIO()
    canvas = pdfcanvas.Canvas(
        buffer, pagesize=(PAGE_WIDTH_PT, PAGE_HEIGHT_PT), invariant=1)

    manifest_paths, skipped = _draw_geometry(canvas, geometry_inventory)
    text_manifest = []
    for segment in sorted(text_inventory["byte_strings"],
                          key=lambda item: item["segment_sequence"]):
        text_manifest.append(_draw_text_segment(
            canvas, segment, font_name, substitute_width))
    canvas.showPage()
    canvas.save()
    pdf_bytes = buffer.getvalue()

    if len(manifest_paths) + len(skipped) != EXPECTED_PATH_COUNT:
        raise ReconstructionError(
            f"accounted for {len(manifest_paths) + len(skipped)} paths, "
            f"expected {EXPECTED_PATH_COUNT}")
    if len(text_manifest) != EXPECTED_TEXT_SEGMENT_COUNT:
        raise ReconstructionError(
            f"drew {len(text_manifest)} text segments, expected "
            f"{EXPECTED_TEXT_SEGMENT_COUNT}")
    glyph_count = sum(len(item["text"]) for item in text_manifest
                      if item["decoding_status"] == "DECODED")
    if glyph_count != EXPECTED_GLYPH_COUNT:
        raise ReconstructionError(
            f"drew {glyph_count} decoded glyphs, expected {EXPECTED_GLYPH_COUNT}")

    manifest = {
        "schema": SCHEMA,
        "source_sha256": fidelity.EXPECTED_SOURCE_SHA256,
        "m1_14": {
            "fingerprint": geometry_inventory.get("fingerprint"),
            "path_count": len(geometry_inventory["paths"]),
        },
        "m1_18": {
            "fingerprint": text_inventory.get("fingerprint"),
            "sha256": text_inventory_sha256,
            "show_operator_count": len(text_inventory["show_operators"]),
            "byte_string_count": len(text_inventory["byte_strings"]),
        },
        "pdf_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "page_width_pt": PAGE_WIDTH_PT,
        "page_height_pt": PAGE_HEIGHT_PT,
        "path_count": len(manifest_paths),
        "skipped_path_count": len(skipped),
        "text_segment_count": len(text_manifest),
        "glyph_count": glyph_count,
        "m1_14_run_related_count":
            text_inventory.get("accounting", {}).get(
                "m1_14_text_runs_related"),
        "paths": manifest_paths,
        "texts": text_manifest,
        "skipped_paths": skipped,
        "font": {
            "used": font_name,
            "andale_mono": andale_used,
            "substitute_width_em": substitute_width,
            "source_width_em": SOURCE_WIDTH_EM,
            "note": font_note,
        },
        "graphics_state": {
            "source_raw_line_width_pt": 1.0,
            "source_ctm_scale": 0.24,
            "effective_line_width_pt": 0.24,
            "line_cap": 0,
            "line_join": 0,
            "miter_limit": 10,
            "fill_rule": "source f* preserved as even-odd",
        },
        "drawing_order": (
            "M1.18 segment_sequence (source content order). Visual reading order "
            "is determined by coordinates; no separately positioned segments are "
            "concatenated."),
        "no_original_pdf_background": True,
        "no_engineering_geometry": True,
    }
    return ReconstructionResult(pdf_bytes=pdf_bytes, manifest=manifest)


def write_reconstruction_pdf(result: ReconstructionResult,
                             path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(result.pdf_bytes)
    return output


def reconstruction_fingerprint(pdf_bytes: bytes) -> str:
    return hashlib.sha256(pdf_bytes).hexdigest()
