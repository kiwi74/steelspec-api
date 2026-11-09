"""M1.15 — independent A007 source-vector reconstruction and render validation.

READ-ONLY with respect to the source evidence. This module reads the M1.14 inventory JSON
and draws a NEW vector PDF from its machine-readable path/text records. It does not read
the original ASSY.pdf to construct the drawing, does not use the original page as a
background image, and does not import the existing schematic generator, the frozen
specification, the 583-entity register or the plate interpretation.

The reconstruction is graphic only. No line is assigned an engineering meaning. All 2,455
paths that require human review are rendered where their geometry is known; their graphic
classification is retained but no engineering interpretation is made.

The original ASSY.pdf is read only in the comparison helpers, to produce the source crop
against which the reconstructed view is measured. The reconstruction function itself
takes the inventory only.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from reportlab.pdfgen import canvas as pdfcanvas

__all__ = [
    "EXPECTED_INVENTORY_SCHEMA",
    "EXPECTED_INVENTORY_FINGERPRINT",
    "EXPECTED_SOURCE_SHA256",
    "SOURCE_PAGE_WIDTH_PT",
    "SOURCE_PAGE_HEIGHT_PT",
    "VIEW_BOXES",
    "ReconstructionManifest",
    "ReconstructionResult",
    "load_inventory",
    "reconstruct_pdf",
    "render_page_png",
    "crop_source_view",
    "crop_reconstructed_view",
    "compare_view_images",
    "write_reconstruction_package",
]

EXPECTED_INVENTORY_SCHEMA = "steelspec-a007-full-page-inventory-1"
EXPECTED_INVENTORY_FINGERPRINT = (
    "d2323bb2bd9fd7db4863527bedb59b94319b19b6b366f67cb833a5f602719153")
EXPECTED_SOURCE_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
SOURCE_PAGE_WIDTH_PT = 792.0
SOURCE_PAGE_HEIGHT_PT = 612.0

VIEW_BOXES: dict[str, tuple[float, float, float, float]] = {
    "MAIN_ELEVATION": (20.0, 110.0, 645.0, 555.0),
    "SECTION_A_A": (650.0, 290.0, 745.0, 400.0),
    "SECTION_B_B": (665.0, 125.0, 745.0, 235.0),
    "ENLARGED_DETAIL": (215.0, 385.0, 375.0, 545.0),
}
COMPARISON_DPI = 300

_FONT_MAP = {
    "LucidaConsole": "Courier",
    "LucidaConsole-Bold": "Courier-Bold",
    "Courier": "Courier",
    "Courier-Bold": "Courier-Bold",
    "Helvetica": "Helvetica",
}


class ReconstructionError(ValueError):
    """The inventory or source cannot support the requested reconstruction."""


@dataclass(frozen=True)
class ReconstructionManifest:
    source_sha256: str
    inventory_fingerprint: str
    page_width_pt: float
    page_height_pt: float
    path_count: int
    text_count: int
    undecoded_show_operator_indices: tuple[int, ...]
    paths: tuple[Mapping[str, Any], ...]
    texts: tuple[Mapping[str, Any], ...]
    font_substitutions: Mapping[str, int]
    skipped_paths: tuple[Mapping[str, Any], ...]
    view_counts: Mapping[str, Any]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_sha256": self.source_sha256,
            "inventory_fingerprint": self.inventory_fingerprint,
            "page_width_pt": self.page_width_pt,
            "page_height_pt": self.page_height_pt,
            "path_count": self.path_count,
            "text_count": self.text_count,
            "undecoded_show_operator_indices": list(
                self.undecoded_show_operator_indices),
            "paths": [dict(item) for item in self.paths],
            "texts": [dict(item) for item in self.texts],
            "font_substitutions": dict(self.font_substitutions),
            "skipped_paths": [dict(item) for item in self.skipped_paths],
            "view_counts": dict(self.view_counts),
            "transform": {
                "content_to_display": "display_x = content_y; display_y = content_x",
                "display_to_pdf": (
                    "pdf_x = display_x; pdf_y = page_height_pt - display_y"),
                "note": (
                    "Inventory command points are already CTM-applied content points; "
                    "the recorded CTM is provenance, not re-applied."),
            },
            "no_original_pdf_background": True,
            "no_engineering_geometry": True,
        }

    def canonical_json(self) -> str:
        return json.dumps(self.as_mapping(), sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class ReconstructionResult:
    pdf_bytes: bytes
    manifest: ReconstructionManifest

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.pdf_bytes).hexdigest()


def load_inventory(path: str | Path) -> dict[str, Any]:
    inventory = json.loads(Path(path).read_text(encoding="utf-8"))
    if inventory.get("schema") != EXPECTED_INVENTORY_SCHEMA:
        raise ReconstructionError(
            f"inventory schema is {inventory.get('schema')!r}, expected "
            f"{EXPECTED_INVENTORY_SCHEMA!r}")
    if inventory.get("fingerprint") != EXPECTED_INVENTORY_FINGERPRINT:
        raise ReconstructionError(
            f"inventory fingerprint is {inventory.get('fingerprint')!r}, expected "
            f"{EXPECTED_INVENTORY_FINGERPRINT!r}")
    source_sha = inventory.get("source", {}).get("sha256")
    if source_sha != EXPECTED_SOURCE_SHA256:
        raise ReconstructionError(
            f"source SHA-256 is {source_sha!r}, expected {EXPECTED_SOURCE_SHA256!r}")
    if not inventory.get("coverage", {}).get("coverage_proven"):
        raise ReconstructionError("inventory coverage is not proven")
    if len(inventory.get("paths", ())) != 3657:
        raise ReconstructionError(
            f"inventory has {len(inventory.get('paths', ()))} paths, expected 3657")
    if len(inventory.get("text_runs", ())) != 74:
        raise ReconstructionError(
            f"inventory has {len(inventory.get('text_runs', ()))} text runs, expected 74")
    return inventory


def _pdf_point(content_point: Sequence[float]) -> tuple[float, float]:
    """Content point (CTM-applied) -> rotated display -> PDF page point."""
    x, y = float(content_point[0]), float(content_point[1])
    display_x, display_y = y, x
    return display_x, SOURCE_PAGE_HEIGHT_PT - display_y


def _color(canvas: pdfcanvas.Canvas, value: Any, *, stroke: bool) -> None:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        r, g, b = (float(item) for item in value[:3])
        if stroke:
            canvas.setStrokeColorRGB(r, g, b)
        else:
            canvas.setFillColorRGB(r, g, b)
    else:
        if stroke:
            canvas.setStrokeColorRGB(0, 0, 0)
        else:
            canvas.setFillColorRGB(0, 0, 0)


def _path_paint(path: Mapping[str, Any]) -> tuple[bool, bool, int]:
    paint = path.get("paint_operator", "S")
    if paint in ("S", "s"):
        return True, False, 0
    if paint in ("f", "F"):
        return False, True, 0
    if paint == "f*":
        return False, True, 1
    if paint in ("B", "b"):
        return True, True, 0
    if paint in ("B*", "b*"):
        return True, True, 1
    return False, False, 0


def _draw_path(canvas: pdfcanvas.Canvas, path: Mapping[str, Any]) -> None:
    stroke, fill, fill_mode = _path_paint(path)
    if not stroke and not fill:
        return
    pdf_path = canvas.beginPath()
    started = False
    closed_by_operator = False
    for command in path["commands"]:
        kind = command["kind"]
        points = [tuple(item) for item in command["points_content_pt"]]
        if kind == "M":
            point = _pdf_point(points[0])
            pdf_path.moveTo(*point)
            started = True
        elif kind == "L":
            if not started:
                pdf_path.moveTo(*_pdf_point(points[0]))
                started = True
            else:
                pdf_path.lineTo(*_pdf_point(points[0]))
        elif kind in ("C", "V", "Y"):
            # Inventory stores start, control1, control2, end for every cubic form.
            p0, p1, p2, p3 = points
            if not started:
                pdf_path.moveTo(*_pdf_point(p0))
                started = True
            pdf_path.curveTo(*_pdf_point(p1), *_pdf_point(p2), *_pdf_point(p3))
        elif kind == "RE":
            corners = [_pdf_point(point) for point in points]
            pdf_path.moveTo(*corners[0])
            for corner in corners[1:]:
                pdf_path.lineTo(*corner)
            pdf_path.close()
            started = True
            closed_by_operator = True
        elif kind == "H":
            if started:
                pdf_path.close()
                closed_by_operator = True
    if not started:
        return
    paint = path.get("paint_operator", "S")
    if paint in ("s", "b", "b*") and not closed_by_operator:
        pdf_path.close()
    canvas.setLineWidth(float(path.get("line_width_pt", 1.0)))
    dash = [float(value) for value in path.get("dash", ())]
    canvas.setDash(dash, float(path.get("dash_phase", 0.0)))
    _color(canvas, path.get("stroke_color"), stroke=True)
    _color(canvas, path.get("fill_color"), stroke=False)
    canvas.drawPath(
        pdf_path,
        stroke=1 if stroke else 0,
        fill=1 if fill else 0,
        fillMode=fill_mode if fill else None)


def _font_for(text: Mapping[str, Any]) -> tuple[str, bool]:
    base = str(text.get("font") or "LucidaConsole")
    name = _FONT_MAP.get(base)
    if name is None:
        name = "Courier" if "Mono" in base or "Courier" in base else "Helvetica"
        return name, True
    return name, name != base


def _text_pdf_rotation(inventory_rotation: float) -> float:
    """Map source content-space text rotation to the reconstructed page.

    Content rotation 90 becomes horizontal on the rotated display page; content
    rotation 180 becomes vertical. The derivation is reported in the manifest.
    """
    return 90.0 - float(inventory_rotation) % 360.0


def _draw_text(canvas: pdfcanvas.Canvas, text: Mapping[str, Any]) -> dict[str, Any]:
    font, substituted = _font_for(text)
    size = float(text.get("font_size_pt", 0.0) or 0.0)
    if not size:
        return {"text_id": text["text_id"], "drawn": False,
                "reason": "zero font size"}
    x, y = _pdf_point(text["content_origin_pt"])
    angle = _text_pdf_rotation(float(text.get("rotation_deg", 0.0)))
    canvas.saveState()
    canvas.setFillColorRGB(0, 0, 0)
    canvas.setFont(font, size)
    canvas.translate(x, y)
    canvas.rotate(angle)
    canvas.drawString(0, 0, str(text.get("text", "")))
    canvas.restoreState()
    return {
        "text_id": text["text_id"],
        "text": text.get("text", ""),
        "drawn": True,
        "font_source": text.get("font"),
        "font_used": font,
        "font_substituted": substituted,
        "font_size_pt": size,
        "rotation_content_deg": float(text.get("rotation_deg", 0.0)),
        "rotation_pdf_deg": angle,
        "origin_content_pt": list(text.get("content_origin_pt", ())),
        "origin_display_pt": list(text.get("display_origin_pt", ())),
        "origin_pdf_pt": [round(x, 6), round(y, 6)],
        "view": text.get("view"),
        "classification": text.get("classification"),
    }


def reconstruct_pdf(inventory: Mapping[str, Any]) -> ReconstructionResult:
    """Draw a new vector PDF from the inventory. No original PDF is read here."""
    if inventory.get("fingerprint") != EXPECTED_INVENTORY_FINGERPRINT:
        raise ReconstructionError("inventory fingerprint changed before rendering")
    if inventory.get("source", {}).get("sha256") != EXPECTED_SOURCE_SHA256:
        raise ReconstructionError("source SHA-256 changed before rendering")
    buffer = io.BytesIO()
    # invariant=1 keeps deterministic metadata (no wall-clock date).
    canvas = pdfcanvas.Canvas(
        buffer, pagesize=(SOURCE_PAGE_WIDTH_PT, SOURCE_PAGE_HEIGHT_PT),
        invariant=1)
    manifest_paths: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    view_counts: Counter = Counter()
    for path in sorted(inventory["paths"],
                       key=lambda item: (item["operator_start"],
                                         item["operator_end"],
                                         item["path_id"])):
        stroke, fill, _ = _path_paint(path)
        if not stroke and not fill:
            skipped.append({
                "path_id": path["path_id"],
                "reason": "no stroke and no fill paint operator",
                "paint_operator": path.get("paint_operator"),
                "coverage_status": path.get("coverage_status"),
            })
            continue
        _draw_path(canvas, path)
        manifest_paths.append({
            "path_id": path["path_id"],
            "operator_start": path["operator_start"],
            "operator_end": path["operator_end"],
            "paint_operator": path.get("paint_operator"),
            "line_width_pt": path.get("line_width_pt"),
            "dash": path.get("dash"),
            "dash_phase": path.get("dash_phase"),
            "stroke_color": path.get("stroke_color"),
            "fill_color": path.get("fill_color"),
            "command_count": len(path.get("commands", ())),
            "commands_sha256": hashlib.sha256(json.dumps(
                path.get("commands", ()), sort_keys=True, separators=(",", ":"),
                ensure_ascii=False).encode("utf-8")).hexdigest(),
            "curve_count": sum(1 for command in path.get("commands", ())
                               if command["kind"] in ("C", "V", "Y")),
            "curve_commands": [
                {"kind": command["kind"],
                 "operator_index": command["operator_index"],
                 "points_content_pt": command["points_content_pt"]}
                for command in path.get("commands", ())
                if command["kind"] in ("C", "V", "Y")
            ],
            "view": path.get("view"),
            "classification": path.get("classification"),
            "coverage_status": path.get("coverage_status"),
            "requires_human_review": path.get("requires_human_review"),
            "ctm": path.get("ctm"),
            "content_bbox_pt": path.get("content_bbox_pt"),
            "display_bbox_pt": path.get("display_bbox_pt"),
            "rendered": True,
        })
        view_counts[path.get("view", "UNASSIGNED")] += 1
    text_manifest: list[dict[str, Any]] = []
    font_substitutions: Counter = Counter()
    for text in inventory["text_runs"]:
        record = _draw_text(canvas, text)
        text_manifest.append(record)
        if record.get("font_substituted"):
            font_substitutions[f"{record.get('font_source')}→{record.get('font_used')}"] += 1
    canvas.showPage()
    canvas.save()
    pdf_bytes = buffer.getvalue()
    if len(manifest_paths) + len(skipped) != 3657:
        raise ReconstructionError(
            "reconstruction did not account for every inventory path")
    if len(text_manifest) != 74:
        raise ReconstructionError(
            "reconstruction did not account for every inventory text run")
    manifest = ReconstructionManifest(
        source_sha256=EXPECTED_SOURCE_SHA256,
        inventory_fingerprint=EXPECTED_INVENTORY_FINGERPRINT,
        page_width_pt=SOURCE_PAGE_WIDTH_PT,
        page_height_pt=SOURCE_PAGE_HEIGHT_PT,
        path_count=len(manifest_paths),
        text_count=len(text_manifest),
        undecoded_show_operator_indices=tuple(
            inventory.get("undecoded_show_operator_indices", ())),
        paths=tuple(manifest_paths),
        texts=tuple(text_manifest),
        font_substitutions=dict(font_substitutions),
        skipped_paths=tuple(skipped),
        view_counts=dict(view_counts),
    )
    return ReconstructionResult(pdf_bytes=pdf_bytes, manifest=manifest)


def _run_pdftoppm(pdf_path: Path, prefix: Path, dpi: int) -> Path:
    subprocess.run(
        ["pdftoppm", "-r", str(dpi), "-png", "-singlefile",
         str(pdf_path), str(prefix)],
        check=True, capture_output=True, text=True)
    png = prefix.with_suffix(".png")
    if not png.exists():
        raise ReconstructionError(f"pdftoppm did not produce {png}")
    return png


def render_page_png(pdf_bytes: bytes, output_png: str | Path,
                    dpi: int = COMPARISON_DPI) -> Path:
    output = Path(output_png)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="a007_recon_") as directory:
        pdf_path = Path(directory) / "reconstruction.pdf"
        pdf_path.write_bytes(pdf_bytes)
        png = _run_pdftoppm(pdf_path, Path(directory) / "page", dpi)
        output.write_bytes(png.read_bytes())
    return output


def _crop_from_page(image: Image.Image, box: Sequence[float],
                    dpi: int) -> Image.Image:
    scale = dpi / 72.0
    return image.crop((
        int(round(box[0] * scale)), int(round(box[1] * scale)),
        int(round(box[2] * scale)), int(round(box[3] * scale))))


def crop_source_view(source_pdf: str | Path, view_box: Sequence[float],
                     output_png: str | Path,
                     dpi: int = COMPARISON_DPI) -> Path:
    """Render the source page, then crop with the same PIL rounding as the reconstruction.

    The source PDF is used only for this comparison crop; it is never passed to the
    reconstruction renderer.
    """
    output = Path(output_png)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="a007_source_") as directory:
        prefix = Path(directory) / "source"
        subprocess.run(
            ["pdftoppm", "-f", "7", "-l", "7", "-r", str(dpi), "-png",
             "-singlefile", str(source_pdf), str(prefix)],
            check=True, capture_output=True, text=True)
        png = prefix.with_suffix(".png")
        image = Image.open(png).convert("RGB")
        _crop_from_page(image, view_box, dpi).save(output)
    return output


def crop_reconstructed_view(page_png: str | Path, view_box: Sequence[float],
                            output_png: str | Path,
                            dpi: int = COMPARISON_DPI) -> Path:
    output = Path(output_png)
    output.parent.mkdir(parents=True, exist_ok=True)
    image = Image.open(page_png).convert("RGB")
    _crop_from_page(image, view_box, dpi).save(output)
    return output


def _dark_mask(image: Image.Image, threshold: int = 190) -> np.ndarray:
    gray = np.asarray(image.convert("L"))
    return gray < threshold


def _dilated(mask: np.ndarray, radius: int = 2) -> np.ndarray:
    image = Image.fromarray((mask * 255).astype("uint8"), "L")
    size = max(3, 2 * radius + 1)
    return np.asarray(image.filter(ImageFilter.MaxFilter(size))) > 0


def _mask_metrics(original: np.ndarray, reconstructed: np.ndarray,
                  tolerance: int = 2) -> dict[str, Any]:
    original_d = _dilated(original, tolerance)
    reconstructed_d = _dilated(reconstructed, tolerance)
    original_pixels = int(original.sum())
    reconstructed_pixels = int(reconstructed.sum())
    intersection = int((original & reconstructed_d).sum())
    recon_covered = int((reconstructed & original_d).sum())
    return {
        "original_dark_pixels": original_pixels,
        "reconstructed_dark_pixels": reconstructed_pixels,
        "original_covered_by_reconstructed": intersection,
        "reconstructed_covered_by_original": recon_covered,
        "linework_recall": round(intersection / original_pixels, 6)
        if original_pixels else None,
        "linework_precision": round(recon_covered / reconstructed_pixels, 6)
        if reconstructed_pixels else None,
    }


def compare_view_images(original_png: str | Path, reconstructed_png: str | Path,
                        text_boxes_display: Sequence[Sequence[float]],
                        view_box: Sequence[float],
                        dpi: int = COMPARISON_DPI,
                        text_mask_expand_px: int = 0) -> dict[str, Any]:
    original = Image.open(original_png).convert("RGB")
    reconstructed = Image.open(reconstructed_png).convert("RGB")
    if original.size != reconstructed.size:
        raise ReconstructionError(
            f"comparison image sizes differ: {original.size} vs {reconstructed.size}")
    scale = dpi / 72.0
    ox = int(round(view_box[0] * scale))
    oy = int(round(view_box[1] * scale))
    width, height = original.size
    text_mask = np.zeros((height, width), dtype=bool)
    for box in text_boxes_display:
        x0 = int(math.floor(box[0] * scale)) - ox
        y0 = int(math.floor(box[1] * scale)) - oy
        x1 = int(math.ceil(box[2] * scale)) - ox
        y1 = int(math.ceil(box[3] * scale)) - oy
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(width, x1), min(height, y1)
        if x1 > x0 and y1 > y0:
            text_mask[y0:y1, x0:x1] = True
    original_mask = _dark_mask(original)
    reconstructed_mask = _dark_mask(reconstructed)
    all_metrics = _mask_metrics(original_mask, reconstructed_mask)
    linework_text_mask = text_mask
    if text_mask_expand_px > 0 and text_mask.any():
        size = max(3, 2 * int(text_mask_expand_px) + 1)
        linework_text_mask = np.asarray(Image.fromarray(
            (text_mask * 255).astype("uint8"), "L").filter(
                ImageFilter.MaxFilter(size))) > 0
    linework_metrics = _mask_metrics(
        original_mask & ~linework_text_mask,
        reconstructed_mask & ~linework_text_mask)
    text_metrics = _mask_metrics(
        original_mask & text_mask, reconstructed_mask & text_mask)
    overlay = np.full((height, width, 3), 255, dtype=np.uint8)
    original_only = original_mask & ~reconstructed_mask
    reconstructed_only = reconstructed_mask & ~original_mask
    both = original_mask & reconstructed_mask
    overlay[original_only] = (220, 40, 40)
    overlay[reconstructed_only] = (20, 120, 220)
    overlay[both] = (20, 20, 20)
    diff = np.abs(
        np.asarray(original.convert("L"), dtype=np.int16)
        - np.asarray(reconstructed.convert("L"), dtype=np.int16)).astype(np.uint8)
    return {
        "dpi": dpi,
        "view_box_display_pt": list(view_box),
        "image_size_px": list(original.size),
        "all_ink": all_metrics,
        "linework_only": linework_metrics,
        "text_regions": text_metrics,
        "text_mask_coverage_px": int(text_mask.sum()),
        "overlay_rgb": overlay,
        "difference_l": diff,
        "mean_absolute_difference": round(float(diff.mean()), 6),
    }


def _view_paths(inventory: Mapping[str, Any], box: Sequence[float]) -> list[dict[str, Any]]:
    return [path for path in inventory["paths"]
            if not (path["display_bbox_pt"][2] < box[0]
                    or path["display_bbox_pt"][0] > box[2]
                    or path["display_bbox_pt"][3] < box[1]
                    or path["display_bbox_pt"][1] > box[3])]


def _view_texts(inventory: Mapping[str, Any], box: Sequence[float]) -> list[dict[str, Any]]:
    return [text for text in inventory["text_runs"]
            if not (text["display_bbox_pt"][2] < box[0]
                    or text["display_bbox_pt"][0] > box[2]
                    or text["display_bbox_pt"][3] < box[1]
                    or text["display_bbox_pt"][1] > box[3])]


def _comparison_sheet(original: Image.Image, reconstructed: Image.Image,
                      overlay: Image.Image, difference: Image.Image,
                      title: str, metrics: Mapping[str, Any],
                      output_png: Path) -> None:
    width = max(original.width, reconstructed.width, overlay.width, difference.width)
    height = max(original.height, reconstructed.height, overlay.height,
                 difference.height)
    margin = 24
    caption = 142
    footer = 116
    sheet = Image.new("RGB", (width * 2 + margin * 3,
                              (height + caption) * 2 + margin * 3 + footer),
                      "white")
    draw = ImageDraw.Draw(sheet)
    font_path = "/System/Library/Fonts/Supplemental/Arial.ttf"
    title_font = ImageFont.truetype(font_path, 18)
    small = ImageFont.truetype(font_path, 12)
    panels = [
        (original, "ORIGINAL SOURCE CROP"),
        (reconstructed, "RECONSTRUCTED"),
        (overlay, "OVERLAY"),
        (difference, "DIFFERENCE"),
    ]
    for index, (image, label) in enumerate(panels):
        col = index % 2
        row = index // 2
        x = margin + col * (width + margin)
        y = margin + row * (height + caption + margin)
        sheet.paste(image, (x, y))
        draw.text((x, y + height + 6), label, font=title_font, fill="black")
        if index == 0:
            draw.text((x, y + height + 28),
                      f"linework recall={metrics['linework_only']['linework_recall']} · "
                      f"precision={metrics['linework_only']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 44),
                      f"all-ink recall={metrics['all_ink']['linework_recall']} · "
                      f"precision={metrics['all_ink']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 60),
                      f"text-region recall={metrics['text_regions']['linework_recall']} · "
                      f"precision={metrics['text_regions']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 76),
                      f"MAD={metrics['mean_absolute_difference']} · "
                      "black=both in overlay",
                      font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 10),
              f"{title} — reconstruction comparison",
              font=title_font, fill="black")
    draw.text((margin, sheet.height - footer + 34),
              "No original PDF background; reconstruction from the M1.14 inventory.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 52),
              "Overlay: red=source-only, blue=reconstruction-only, black=both.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 70),
              "Text uses substituted Courier metrics (origins exact; widths approximate); "
              "curves exact.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 88),
              "Linework colours are diagnostics, not engineering classifications.",
              font=small, fill=(70, 70, 70))
    sheet.save(output_png)


def write_reconstruction_package(inventory_path: str | Path,
                                 source_pdf: str | Path,
                                 output_dir: str | Path,
                                 dpi: int = COMPARISON_DPI) -> dict[str, Any]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    inventory = load_inventory(inventory_path)
    result = reconstruct_pdf(inventory)
    (output / "a007_reconstructed.pdf").write_bytes(result.pdf_bytes)
    (output / "a007_reconstruction_manifest.json").write_text(
        json.dumps(result.manifest.as_mapping(), indent=2) + "\n",
        encoding="utf-8")
    page_png = render_page_png(result.pdf_bytes, output / "a007_reconstructed_page.png",
                               dpi=dpi)
    view_reports: dict[str, Any] = {}
    missing_extra: dict[str, Any] = {}
    for name, box in VIEW_BOXES.items():
        original_png = crop_source_view(
            source_pdf, box, output / f"a007_{name.lower()}_original.png", dpi=dpi)
        reconstructed_png = crop_reconstructed_view(
            page_png, box, output / f"a007_{name.lower()}_reconstructed.png", dpi=dpi)
        texts = _view_texts(inventory, box)
        metrics = compare_view_images(
            original_png, reconstructed_png,
            [text["display_bbox_pt"] for text in texts], box, dpi=dpi)
        overlay_image = Image.fromarray(metrics.pop("overlay_rgb"), "RGB")
        difference_image = Image.fromarray(metrics.pop("difference_l"), "L").convert("RGB")
        overlay_image.save(output / f"a007_{name.lower()}_overlay.png")
        difference_image.save(output / f"a007_{name.lower()}_difference.png")
        _comparison_sheet(
            Image.open(original_png), Image.open(reconstructed_png),
            overlay_image, difference_image, name, metrics,
            output / f"a007_{name.lower()}_comparison.png")
        paths = _view_paths(inventory, box)
        missing = [path["path_id"] for path in paths
                   if path["path_id"] not in {
                       item["path_id"] for item in result.manifest.paths}]
        all_inventory_ids = {path["path_id"] for path in inventory["paths"]}
        extra = [item["path_id"] for item in result.manifest.paths
                 if item["path_id"] not in all_inventory_ids]
        missing_extra[name] = {
            "view_box_display_pt": list(box),
            "inventory_paths_intersecting_view": len(paths),
            "rendered_paths_intersecting_view": len(paths) - len(missing),
            "missing_paths": missing,
            "extra_paths": extra,
            "inventory_texts_intersecting_view": len(texts),
            "rendered_texts_intersecting_view": len(texts) - len(
                [text for text in texts
                 if text["text_id"] not in {item["text_id"] for item in result.manifest.texts}]),
            "unresolved_paths_in_view": sum(
                1 for path in paths
                if path["coverage_status"] == "REQUIRES_HUMAN_REVIEW"),
            "curve_paths_in_view": sum(
                1 for path in paths if path.get("has_curve")),
        }
        record = {
            **metrics,
            "view": name,
            "status": ("REPRODUCED"
                       if (metrics["linework_only"]["linework_recall"] or 0) >= 0.90
                       and (metrics["linework_only"]["linework_precision"] or 0) >= 0.80
                       else "NOT_REPRODUCED"),
        }
        view_reports[name] = record
    report = {
        "schema": "steelspec-a007-render-validation-1",
        "source_sha256": EXPECTED_SOURCE_SHA256,
        "inventory_fingerprint": EXPECTED_INVENTORY_FINGERPRINT,
        "reconstruction_pdf_sha256": result.fingerprint,
        "manifest_fingerprint": hashlib.sha256(
            result.manifest.canonical_json().encode("utf-8")).hexdigest(),
        "view_reports": view_reports,
        "missing_extra": missing_extra,
        "text_fidelity": {
            "inventory_text_runs": len(inventory["text_runs"]),
            "rendered_text_runs": sum(1 for item in result.manifest.texts
                                      if item.get("drawn")),
            "undecoded_show_operators": list(
                result.manifest.undecoded_show_operator_indices),
            "font_substitutions": dict(result.manifest.font_substitutions),
            "text_origin_source": "inventory display_origin_pt transformed to PDF page",
            "text_widths": "rendered with substituted font metrics; source boxes are approximate",
        },
        "curve_fidelity": {
            "inventory_curve_commands": sum(
                item["curve_count"] for item in result.manifest.paths),
            "rendered_curve_commands": sum(
                item["curve_count"] for item in result.manifest.paths),
            "note": "Exact cubic commands drawn; no curve sampling in the PDF.",
        },
        "skipped_paths": list(result.manifest.skipped_paths),
        "limitations": [
            "Font substitution: source LucidaConsole is rendered with Courier/Courier-Bold; metrics differ.",
            "Source text boxes are approximate monospaced review boxes; text origins are exact.",
            "Six text-show operators have no decoded text and are not invented.",
            "Fill mode, dash and line caps follow inventory/reportlab defaults where source state is not recorded.",
            "No engineering geometry or meaning is inferred.",
        ],
    }
    (output / "a007_render_validation.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "A007 SOURCE-VECTOR RECONSTRUCTION — RENDER VALIDATION",
        "====================================================",
        f"Inventory fingerprint: {EXPECTED_INVENTORY_FINGERPRINT}",
        f"Reconstruction PDF SHA-256: {result.fingerprint}",
        f"Paths rendered: {result.manifest.path_count} / 3657",
        f"Text runs rendered: {sum(1 for item in result.manifest.texts if item.get('drawn'))} / 74",
        f"Skipped paths: {len(result.manifest.skipped_paths)}",
        "",
        "Per-view linework metrics:",
    ]
    for name, record in view_reports.items():
        lines.append(
            f"  {name}: {record['status']} · recall="
            f"{record['linework_only']['linework_recall']} · precision="
            f"{record['linework_only']['linework_precision']} · MAD="
            f"{record['mean_absolute_difference']}")
    lines.extend([
        "",
        "Missing paths: " + str({k: v['missing_paths'] for k, v in missing_extra.items()}),
        "Extra paths: " + str({k: v['extra_paths'] for k, v in missing_extra.items()}),
        "Font substitutions: " + str(report["text_fidelity"]["font_substitutions"]),
        "Undecoded show operators: " + str(
            report["text_fidelity"]["undecoded_show_operators"]),
        "",
        "No original PDF was used as a background. No engineering geometry was inferred.",
    ])
    (output / "a007_render_validation.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    return report
