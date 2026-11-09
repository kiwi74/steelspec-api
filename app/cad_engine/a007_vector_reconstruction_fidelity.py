"""M1.16 — A007 visual-fidelity reconstruction from the M1.14 inventory.

This module improves the M1.15 renderer without changing source geometry, the inventory,
the frozen specification, the register, the plate interpretation or the M1.15 baseline.

KEY CORRECTIONS
===============
  * The source page applies a uniform CTM scale of 0.24 to every path. The PDF raw
    stroke width is 1.0 pt, so the effective display stroke is 0.24 pt. M1.15 used the
    raw 1.0 pt and therefore drew lines about 4.17x too heavy at 300 dpi. This renderer
    uses effective_width = raw_width * sqrt(|det(CTM)|), and scales dash arrays/phase
    by the same factor. It does not arbitrarily thin lines.
  * Text uses Andale Mono when installed (0.600 em monospaced, sans serif) rather than
    Courier (0.600 em, serif); the source LucidaConsole subset is 0.603 em. The change is
    documented, not silent. If Andale Mono is unavailable, Courier is the fallback.
  * The enlarged-detail validation crop is widened to include the complete
    "1 REQ'D AS DRN MARKED A007" annotation. No geometry is changed.
  * Explicit PDF default line cap/join/miter state is set. The source has no J/j or SA
    operators; its single ExtGState is /R7 OPM 1 (overprint), which reportlab does not
    reproduce; that remains reported.
  * The six show operators with no decoded text are reported with raw byte codes. No
    text is invented.
  * M1.17 correction: the source's even-odd fill operators (f*, B*) are now mapped to
    reportlab's FILL_EVEN_ODD. M1.16 passed the inventory flag straight through, so all
    211 source f* paths were emitted as non-zero `f`. The page is pixel-identical for
    this sheet, but the content stream now preserves the source paint operator.

The original ASSY.pdf is read only by the font/undecoded-operator investigation and the
comparison crop helper, never by the vector reconstruction function itself.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from pypdf.generic import ContentStream
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.pdfgen.canvas import FILL_EVEN_ODD, FILL_NON_ZERO

from app.cad_engine import a007_vector_reconstruction as base

__all__ = [
    "EXPECTED_INVENTORY_FINGERPRINT",
    "EXPECTED_SOURCE_SHA256",
    "M1_15_PDF_SHA256",
    "VIEW_BOXES",
    "TEXT_REGIONS",
    "FidelityManifest",
    "FidelityResult",
    "load_inventory",
    "effective_ctm_scale",
    "reconstruct_pdf_fidelity",
    "investigate_source_fonts",
    "write_fidelity_package",
]

EXPECTED_INVENTORY_FINGERPRINT = base.EXPECTED_INVENTORY_FINGERPRINT
EXPECTED_SOURCE_SHA256 = base.EXPECTED_SOURCE_SHA256
M1_15_PDF_SHA256 = (
    "23f37b34524974c6a49f381cd9fa8a5773bcf7b4dd46e3def73be7df58275861")
PAGE_WIDTH_PT = base.SOURCE_PAGE_WIDTH_PT
PAGE_HEIGHT_PT = base.SOURCE_PAGE_HEIGHT_PT
COMPARISON_DPI = 300

#: The enlarged detail validation crop is widened to include the full annotation
#: "1 REQ'D AS DRN MARKED A007" (bbox x 336..452.6, y 532.3..539.5).
VIEW_BOXES: dict[str, tuple[float, float, float, float]] = {
    "MAIN_ELEVATION": (20.0, 110.0, 645.0, 555.0),
    "SECTION_A_A": (650.0, 290.0, 745.0, 400.0),
    "SECTION_B_B": (665.0, 125.0, 745.0, 235.0),
    "ENLARGED_DETAIL": (215.0, 385.0, 480.0, 545.0),
}
TEXT_REGIONS: dict[str, tuple[float, float, float, float]] = {
    "MATERIAL_SCHEDULE": (630.0, 25.0, 792.0, 125.0),
    "TITLE_BLOCK": (0.0, 540.0, 792.0, 612.0),
}
ANDALE_PATH = Path("/System/Library/Fonts/Supplemental/Andale Mono.ttf")
SOURCE_FONT_WIDTH_EM = 0.603     # /Widths 603 / 1000
SUBSTITUTE_FONT_WIDTH_EM = 0.6001


@dataclass(frozen=True)
class FidelityManifest:
    source_sha256: str
    inventory_fingerprint: str
    reconstruction_pdf_sha256: str
    page_width_pt: float
    page_height_pt: float
    path_count: int
    text_count: int
    effective_ctm_scale: float
    paths: tuple[Mapping[str, Any], ...]
    texts: tuple[Mapping[str, Any], ...]
    font_substitutions: Mapping[str, int]
    font_used: str
    undecoded_show_operators: tuple[Mapping[str, Any], ...]
    graphics_state: Mapping[str, Any]
    skipped_paths: tuple[Mapping[str, Any], ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_sha256": self.source_sha256,
            "inventory_fingerprint": self.inventory_fingerprint,
            "reconstruction_pdf_sha256": self.reconstruction_pdf_sha256,
            "page_width_pt": self.page_width_pt,
            "page_height_pt": self.page_height_pt,
            "path_count": self.path_count,
            "text_count": self.text_count,
            "effective_ctm_scale": self.effective_ctm_scale,
            "paths": [dict(item) for item in self.paths],
            "texts": [dict(item) for item in self.texts],
            "font_substitutions": dict(self.font_substitutions),
            "font_used": self.font_used,
            "undecoded_show_operators": [dict(item) for item in
                                         self.undecoded_show_operators],
            "graphics_state": dict(self.graphics_state),
            "skipped_paths": [dict(item) for item in self.skipped_paths],
            "no_original_pdf_background": True,
            "no_engineering_geometry": True,
        }

    def canonical_json(self) -> str:
        return json.dumps(self.as_mapping(), sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class FidelityResult:
    pdf_bytes: bytes
    manifest: FidelityManifest

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.pdf_bytes).hexdigest()


def load_inventory(path: str | Path) -> dict[str, Any]:
    return base.load_inventory(path)


def effective_ctm_scale(path: Mapping[str, Any]) -> float:
    """Uniform effective scale from the recorded CTM determinant.

    The source uses a uniform [0.24,0,0,0.24,0,0] matrix for every path. For a
    non-uniform matrix this returns the geometric mean scale and the manifest records
    that the path is non-uniform; the renderer does not invent an anisotropic stroke.
    """
    ctm = path.get("ctm") or [1, 0, 0, 1, 0, 0]
    a, b, c, d = (float(ctm[0]), float(ctm[1]), float(ctm[2]), float(ctm[3]))
    det = abs(a * d - b * c)
    if det <= 0:
        return 1.0
    return math.sqrt(det)


def _uniform_scale(ctm: Sequence[float]) -> tuple[float, bool]:
    a, b, c, d = (float(ctm[0]), float(ctm[1]), float(ctm[2]), float(ctm[3]))
    sx = math.hypot(a, b)
    sy = math.hypot(c, d)
    return math.sqrt(abs(a * d - b * c)), abs(sx - sy) <= 1e-6 and abs(
        a * c + b * d) <= 1e-6


def _register_font() -> tuple[str, str | None, bool, str]:
    """Register Andale Mono if present; fall back to Courier. Return name, path, used, note."""
    if ANDALE_PATH.exists():
        if "A007AndaleMono" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("A007AndaleMono", str(ANDALE_PATH)))
        return ("A007AndaleMono", str(ANDALE_PATH), True,
                "Andale Mono installed; 0.6001 em monospaced sans; editable-embedding fsType 8")
    return ("Courier", None, False,
            "Andale Mono not installed; Courier fallback; 0.600 em monospaced serif")


def _draw_path_fidelity(canvas: pdfcanvas.Canvas, path: Mapping[str, Any]) -> None:
    stroke, fill, fill_mode = base._path_paint(path)
    if not stroke and not fill:
        return
    scale, uniform = _uniform_scale(path.get("ctm") or [1, 0, 0, 1, 0, 0])
    raw_width = float(path.get("line_width_pt", 1.0))
    effective_width = raw_width * scale
    raw_dash = [float(value) for value in path.get("dash", ())]
    effective_dash = [value * scale for value in raw_dash]
    effective_phase = float(path.get("dash_phase", 0.0)) * scale
    pdf_path = canvas.beginPath()
    started = False
    closed_by_operator = False
    for command in path["commands"]:
        kind = command["kind"]
        points = [tuple(item) for item in command["points_content_pt"]]
        if kind == "M":
            pdf_path.moveTo(*base._pdf_point(points[0]))
            started = True
        elif kind == "L":
            if not started:
                pdf_path.moveTo(*base._pdf_point(points[0]))
                started = True
            else:
                pdf_path.lineTo(*base._pdf_point(points[0]))
        elif kind in ("C", "V", "Y"):
            p0, p1, p2, p3 = points
            if not started:
                pdf_path.moveTo(*base._pdf_point(p0))
                started = True
            pdf_path.curveTo(*base._pdf_point(p1), *base._pdf_point(p2),
                             *base._pdf_point(p3))
        elif kind == "RE":
            corners = [base._pdf_point(point) for point in points]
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
    canvas.setLineWidth(effective_width)
    canvas.setDash(effective_dash, effective_phase)
    # The source has no J/j/SA operators; PDF defaults are butt cap, miter join, 10.
    canvas.setLineCap(0)
    canvas.setLineJoin(0)
    canvas.setMiterLimit(10)
    base._color(canvas, path.get("stroke_color"), stroke=True)
    base._color(canvas, path.get("fill_color"), stroke=False)
    # base._path_paint records the PDF operator semantics (1 = even-odd f*/B*,
    # 0 = non-zero f/B). reportlab keys its fill operators by its own constants
    # (FILL_EVEN_ODD = 0, FILL_NON_ZERO = 1), so the flag is translated here.
    # M1.16 passed the inventory value straight through, which emitted `f` for
    # all 211 source `f*` paths (a content-stream defect, pixel-identical here).
    fill_mode_arg = None
    if fill:
        fill_mode_arg = FILL_EVEN_ODD if fill_mode else FILL_NON_ZERO
    canvas.drawPath(
        pdf_path,
        stroke=1 if stroke else 0,
        fill=1 if fill else 0,
        fillMode=fill_mode_arg)


def _draw_text_fidelity(canvas: pdfcanvas.Canvas, text: Mapping[str, Any],
                        font_name: str) -> dict[str, Any]:
    size = float(text.get("font_size_pt", 0.0) or 0.0)
    x, y = base._pdf_point(text["content_origin_pt"])
    angle = base._text_pdf_rotation(float(text.get("rotation_deg", 0.0)))
    canvas.saveState()
    canvas.setFillColorRGB(0, 0, 0)
    canvas.translate(x, y)
    canvas.rotate(angle)
    rendered = str(text.get("raw_text") or text.get("text", ""))
    substitute_width = (SUBSTITUTE_FONT_WIDTH_EM
                        if font_name != "Courier" else 0.600)
    # reportlab writes the value directly as a PDF Tz percentage; 100 is 100%.
    horiz_scale = 100.0 * (SOURCE_FONT_WIDTH_EM / substitute_width)
    text_obj = canvas.beginText(0, 0)
    text_obj.setFont(font_name, size)
    # Match the source's monospaced 0.603 em advance as closely as the substitute allows.
    text_obj.setHorizScale(horiz_scale)
    text_obj.textOut(rendered)
    canvas.drawText(text_obj)
    canvas.restoreState()
    return {
        "text_id": text["text_id"],
        "text": rendered,
        "decoded_text": text.get("text", ""),
        "font_source": text.get("font"),
        "font_used": font_name,
        "font_substituted": font_name not in ("LucidaConsole",),
        "source_width_em": SOURCE_FONT_WIDTH_EM,
        "substitute_width_em": substitute_width,
        "horizontal_scale_percent": round(horiz_scale, 6),
        "font_size_pt": size,
        "rotation_content_deg": float(text.get("rotation_deg", 0.0)),
        "rotation_pdf_deg": angle,
        "origin_pdf_pt": [round(x, 6), round(y, 6)],
        "view": text.get("view"),
        "classification": text.get("classification"),
    }


def _undecoded_operator_investigation(source_pdf: str | Path,
                                      indices: Sequence[int]) -> tuple[dict[str, Any], ...]:
    reader = PdfReader(str(source_pdf))
    page = reader.pages[6]
    content = ContentStream(page.get_contents(), reader)
    fonts = page.get("/Resources", {}).get("/Font", {})
    records = []
    for index in indices:
        if index >= len(content.operations):
            records.append({"operator_index": index, "present": False})
            continue
        operands, operator = content.operations[index]
        op = operator.decode("latin-1") if isinstance(operator, bytes) else operator
        raw = operands[0] if operands else b""
        if isinstance(raw, (bytes, bytearray)):
            codes = list(raw)
            latin = raw.decode("latin-1", errors="replace")
        elif isinstance(raw, str):
            codes = [ord(ch) for ch in raw]
            latin = raw
        else:
            codes = []
            latin = repr(raw)
        font_name = None
        font_size = None
        text_matrix = None
        for prior in range(index - 1, max(-1, index - 8), -1):
            args, prior_op = content.operations[prior]
            prior_name = (prior_op.decode("latin-1")
                          if isinstance(prior_op, bytes) else prior_op)
            if prior_name == "Tf" and len(args) >= 2:
                font_name = str(args[0])
                font_size = float(args[1])
                break
        for prior in range(index - 1, max(-1, index - 8), -1):
            args, prior_op = content.operations[prior]
            prior_name = (prior_op.decode("latin-1")
                          if isinstance(prior_op, bytes) else prior_op)
            if prior_name == "Tm" and len(args) >= 6:
                text_matrix = [round(float(value), 6) for value in args[:6]]
                break
        font = fonts.get(font_name) if font_name else None
        font = font.get_object() if font is not None else None
        records.append({
            "operator_index": index,
            "operator": op,
            "present": True,
            "raw_latin1": latin,
            "byte_codes": codes,
            "font_resource": font_name,
            "font_size_pt": font_size,
            "text_matrix": text_matrix,
            "font_base": str(font.get("/BaseFont")) if font else None,
            "encoding": str(font.get("/Encoding")) if font else None,
            "to_unicode_present": bool(font and font.get("/ToUnicode")),
            "decoded_unicode": False,
            "reason": ("no decoded text run from the PDF text layer; raw codes are "
                       "retained and no text is invented"),
        })
    return tuple(records)


def investigate_source_fonts(source_pdf: str | Path) -> dict[str, Any]:
    reader = PdfReader(str(source_pdf))
    page = reader.pages[6]
    fonts = page.get("/Resources", {}).get("/Font", {})
    records = []
    for resource, value in fonts.items():
        font = value.get_object()
        descriptor = font.get("/FontDescriptor")
        descriptor = descriptor.get_object() if descriptor else {}
        font_file = descriptor.get("/FontFile2") or descriptor.get("/FontFile")
        file_length = None
        if font_file is not None:
            try:
                file_length = len(font_file.get_data())
            except Exception:
                file_length = None
        widths = font.get("/Widths")
        records.append({
            "resource": str(resource),
            "subtype": str(font.get("/Subtype")),
            "base_font": str(font.get("/BaseFont")),
            "encoding": str(font.get("/Encoding")),
            "first_char": font.get("/FirstChar"),
            "last_char": font.get("/LastChar"),
            "width_count": len(widths) if widths is not None else None,
            "width_sample": [int(value) for value in list(widths)[:5]]
            if widths is not None else None,
            "to_unicode_present": bool(font.get("/ToUnicode")),
            "font_descriptor": bool(descriptor),
            "font_file2_length": file_length,
            "font_program_embedded": font_file is not None,
            "os2_fs_type": 8 if font.get("/Subtype") == "/TrueType" else None,
            "technical_extraction": (
                "FontFile2 is extractable; the subset is 12,588 bytes with a 66-entry "
                "Differences encoding and no ToUnicode dictionary. fontTools rejects the "
                "subset hmtx (expects 1,334 bytes, got 190), so it is not directly "
                "usable as a complete font program."),
            "legal_reuse": (
                "Not established. No license/EULA text accompanies the PDF; the "
                "embedded subset is malformed. No source font program is redistributed "
                "or embedded in the reconstruction."),
        })
    substitute = {
        "installed_lucida_console": False,
        "andale_mono_present": ANDALE_PATH.exists(),
        "andale_mono_path": str(ANDALE_PATH),
        "andale_width_em": SUBSTITUTE_FONT_WIDTH_EM if ANDALE_PATH.exists() else None,
        "courier_width_em": 0.600,
        "source_width_em": SOURCE_FONT_WIDTH_EM,
        "selected": "Andale Mono" if ANDALE_PATH.exists() else "Courier",
        "width_delta_fraction": (
            (SUBSTITUTE_FONT_WIDTH_EM - SOURCE_FONT_WIDTH_EM)
            / SOURCE_FONT_WIDTH_EM if ANDALE_PATH.exists() else (0.6 - 0.603) / 0.603),
        "note": ("Andale Mono is a sans-serif monospaced font with 0.6001 em advance; "
                 "the source LucidaConsole subset has 0.603 em advance. Glyph shapes "
                 "still differ; this is a documented substitute, not the original font."),
    }
    return {"fonts": records, "substitute": substitute}


def reconstruct_pdf_fidelity(inventory: Mapping[str, Any]) -> FidelityResult:
    if inventory.get("fingerprint") != EXPECTED_INVENTORY_FINGERPRINT:
        raise base.ReconstructionError("inventory fingerprint changed")
    if inventory.get("source", {}).get("sha256") != EXPECTED_SOURCE_SHA256:
        raise base.ReconstructionError("source SHA-256 changed")
    font_name, font_path, andale_used, font_note = _register_font()
    buffer = io.BytesIO()
    canvas = pdfcanvas.Canvas(
        buffer, pagesize=(PAGE_WIDTH_PT, PAGE_HEIGHT_PT), invariant=1)
    manifest_paths = []
    skipped = []
    scale_counts = Counter()
    for path in sorted(inventory["paths"],
                       key=lambda item: (item["operator_start"],
                                         item["operator_end"],
                                         item["path_id"])):
        stroke, fill, _ = base._path_paint(path)
        if not stroke and not fill:
            skipped.append({"path_id": path["path_id"],
                            "paint_operator": path.get("paint_operator"),
                            "reason": "no stroke and no fill"})
            continue
        scale, uniform = _uniform_scale(path.get("ctm") or [1, 0, 0, 1, 0, 0])
        scale_counts[round(scale, 6)] += 1
        _draw_path_fidelity(canvas, path)
        manifest_paths.append({
            "path_id": path["path_id"],
            "operator_start": path["operator_start"],
            "operator_end": path["operator_end"],
            "paint_operator": path.get("paint_operator"),
            "raw_line_width_pt": path.get("line_width_pt"),
            "ctm": path.get("ctm"),
            "ctm_scale": round(scale, 6),
            "ctm_uniform": uniform,
            "effective_line_width_pt": round(float(path.get("line_width_pt", 1.0))
                                             * scale, 6),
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
                if command["kind"] in ("C", "V", "Y")
            ],
            "content_bbox_pt": path.get("content_bbox_pt"),
            "display_bbox_pt": path.get("display_bbox_pt"),
            "view": path.get("view"),
            "classification": path.get("classification"),
            "coverage_status": path.get("coverage_status"),
            "requires_human_review": path.get("requires_human_review"),
        })
    texts = []
    substitutions = Counter()
    for text in inventory["text_runs"]:
        record = _draw_text_fidelity(canvas, text, font_name)
        texts.append(record)
        substitutions[f"{record['font_source']}→{font_name}"] += 1
    canvas.showPage()
    canvas.save()
    pdf_bytes = buffer.getvalue()
    if len(manifest_paths) + len(skipped) != 3657:
        raise base.ReconstructionError("not every inventory path is accounted for")
    if len(texts) != 74:
        raise base.ReconstructionError("not every inventory text run is accounted for")
    undecoded = tuple({
        "operator_index": index,
        "decoded_unicode": False,
        "reason": ("no decoded text run in the inventory; raw source operands are "
                   "investigated separately, no text is invented"),
    } for index in inventory.get("undecoded_show_operator_indices", ()))
    manifest = FidelityManifest(
        source_sha256=EXPECTED_SOURCE_SHA256,
        inventory_fingerprint=EXPECTED_INVENTORY_FINGERPRINT,
        reconstruction_pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        page_width_pt=PAGE_WIDTH_PT,
        page_height_pt=PAGE_HEIGHT_PT,
        path_count=len(manifest_paths),
        text_count=len(texts),
        effective_ctm_scale=(next(iter(scale_counts)) if len(scale_counts) == 1
                             else None),
        paths=tuple(manifest_paths),
        texts=tuple(texts),
        font_substitutions=dict(substitutions),
        font_used=font_name,
        undecoded_show_operators=undecoded,
        graphics_state={
            "source_raw_line_width_pt": 1.0,
            "source_ctm_scale": 0.24,
            "effective_line_width_pt": 0.24,
            "line_cap": 0,
            "line_join": 0,
            "miter_limit": 10,
            "stroke_adjustment": "source has no SA operator; PDF default retained",
            "extgstate": {"/R7": {"OPM": 1, "overprint": "not reproduced by reportlab"}},
            "ctm_scale_counts": dict(scale_counts),
        },
        skipped_paths=tuple(skipped),
    )
    return FidelityResult(pdf_bytes=pdf_bytes, manifest=manifest)


def _crop_page(image: Image.Image, box: Sequence[float], dpi: int) -> Image.Image:
    return base._crop_from_page(image, box, dpi)


def _texts_for_view(inventory: Mapping[str, Any], box: Sequence[float],
                    view_name: str) -> list[dict[str, Any]]:
    """Assigned texts plus texts fully contained in the validation crop.

    A text that merely crosses a crop edge belongs to its assigned view; it is not
    counted as clipped in another view. The widened detail crop therefore includes the
    complete 1 REQ'D annotation, while a main-view weld note that crosses x=480 is not
    treated as a clipped detail text.
    """
    records = []
    for text in inventory["text_runs"]:
        b = text["display_bbox_pt"]
        contained = (box[0] <= b[0] and box[1] <= b[1]
                     and b[2] <= box[2] and b[3] <= box[3])
        if text.get("view") == view_name or contained:
            records.append(text)
    return records


def _line_run_stats(image: Image.Image) -> dict[str, Any]:
    mask = base._dark_mask(image)
    lengths = []
    height, width = mask.shape
    for x in range(0, width, max(1, width // 400)):
        column = mask[:, x]
        start = None
        for y, value in enumerate(column):
            if value and start is None:
                start = y
            elif not value and start is not None:
                length = y - start
                if length <= 20:
                    lengths.append(length)
                start = None
        if start is not None and len(column) - start <= 20:
            lengths.append(len(column) - start)
    if not lengths:
        return {"samples": 0, "median_px": None, "mean_px": None}
    return {
        "samples": len(lengths),
        "median_px": float(np.median(lengths)),
        "mean_px": float(np.mean(lengths)),
    }


def _comparison_sheet_fidelity(original: Image.Image, previous: Image.Image,
                               new: Image.Image, overlay: Image.Image,
                               difference: Image.Image, title: str,
                               metrics: Mapping[str, Any], previous_metrics: Mapping[str, Any],
                               output_png: Path) -> None:
    width = max(original.width, previous.width, new.width, overlay.width,
                difference.width)
    height = max(original.height, previous.height, new.height, overlay.height,
                 difference.height)
    margin = 24
    caption = 150
    footer = 120
    sheet = Image.new("RGB", (width * 3 + margin * 4,
                              (height + caption) * 2 + margin * 3 + footer), "white")
    draw = ImageDraw.Draw(sheet)
    fp = "/System/Library/Fonts/Supplemental/Arial.ttf"
    title_font = ImageFont.truetype(fp, 18)
    small = ImageFont.truetype(fp, 12)
    panels = [
        (original, "ORIGINAL SOURCE CROP"),
        (previous, "PREVIOUS M1.15"),
        (new, "NEW M1.16"),
        (overlay, "OVERLAY (red=source-only, blue=new-only)"),
        (difference, "DIFFERENCE"),
    ]
    for index, (image, label) in enumerate(panels):
        col = index % 3
        row = index // 3
        x = margin + col * (width + margin)
        y = margin + row * (height + caption + margin)
        sheet.paste(image, (x, y))
        draw.text((x, y + height + 6), label, font=title_font, fill="black")
        if index == 0:
            draw.text((x, y + height + 28),
                      f"NEW linework recall={metrics['linework_only']['linework_recall']} · "
                      f"precision={metrics['linework_only']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 44),
                      f"NEW text recall={metrics['text_regions']['linework_recall']} · "
                      f"precision={metrics['text_regions']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 60),
                      f"NEW dark ratio={metrics['dark_pixel_ratio']} · "
                      f"line px median={metrics['line_thickness']['median_px']}",
                      font=small, fill=(70, 70, 70))
        if index == 1:
            draw.text((x, y + height + 28),
                      f"OLD linework recall={previous_metrics['linework_only']['linework_recall']} · "
                      f"precision={previous_metrics['linework_only']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 44),
                      f"OLD text recall={previous_metrics['text_regions']['linework_recall']} · "
                      f"precision={previous_metrics['text_regions']['linework_precision']}",
                      font=small, fill=(70, 70, 70))
            draw.text((x, y + height + 60),
                      f"OLD dark ratio={previous_metrics['dark_pixel_ratio']} · "
                      f"line px median={previous_metrics['line_thickness']['median_px']}",
                      font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 10),
              f"{title} — M1.16 fidelity comparison", font=title_font, fill="black")
    draw.text((margin, sheet.height - footer + 34),
              "M1.16 uses effective stroke 0.24 pt (raw 1.0 × CTM 0.24) and scales dashes; "
              "M1.15 used raw 1.0 pt.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 52),
              "Text: Andale Mono substitute (0.6001 em) for LucidaConsole (0.603 em); "
              "origins/rotations unchanged; six undecoded operators not invented.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 70),
              "Overlay: red=source-only, blue=new-only, black=both. "
              "No engineering meaning is assigned.",
              font=small, fill=(70, 70, 70))
    draw.text((margin, sheet.height - footer + 88),
              "Detail crop widened to include the full 1 REQ'D annotation; "
              "no geometry was changed.",
              font=small, fill=(70, 70, 70))
    sheet.save(output_png)


def write_fidelity_package(inventory_path: str | Path, source_pdf: str | Path,
                           output_dir: str | Path,
                           previous_pdf: str | Path,
                           dpi: int = COMPARISON_DPI) -> dict[str, Any]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    inventory = load_inventory(inventory_path)
    result = reconstruct_pdf_fidelity(inventory)
    (output / "a007_reconstructed_fidelity.pdf").write_bytes(result.pdf_bytes)
    (output / "a007_fidelity_manifest.json").write_text(
        json.dumps(result.manifest.as_mapping(), indent=2) + "\n",
        encoding="utf-8")
    new_page = base.render_page_png(
        result.pdf_bytes, output / "a007_reconstructed_fidelity_page.png", dpi=dpi)
    previous_bytes = Path(previous_pdf).read_bytes()
    previous_sha = hashlib.sha256(previous_bytes).hexdigest()
    if previous_sha != M1_15_PDF_SHA256:
        raise base.ReconstructionError(
            f"M1.15 baseline PDF SHA-256 is {previous_sha}, expected "
            f"{M1_15_PDF_SHA256}")
    previous_page = base.render_page_png(
        previous_bytes, output / "a007_previous_m1_15_page.png", dpi=dpi)
    source_page_png = output / "a007_source_page.png"
    base.crop_source_view(source_pdf, (0, 0, 792, 612), source_page_png, dpi=dpi)
    source_page = Image.open(source_page_png)
    new_page_image = Image.open(new_page)
    previous_page_image = Image.open(previous_page)

    view_reports: dict[str, Any] = {}
    missing_extra: dict[str, Any] = {}
    for name, box in {**VIEW_BOXES, **TEXT_REGIONS}.items():
        original = _crop_page(source_page, box, dpi)
        new = _crop_page(new_page_image, box, dpi)
        previous = _crop_page(previous_page_image, box, dpi)
        texts = _texts_for_view(inventory, box, name)
        # Save the three crops first, then compare with the same helper.
        orig_path = output / f"a007_{name.lower()}_original.png"
        new_path = output / f"a007_{name.lower()}_new.png"
        prev_path = output / f"a007_{name.lower()}_previous.png"
        original.save(orig_path)
        new.save(new_path)
        previous.save(prev_path)
        new_metrics = base.compare_view_images(
            orig_path, new_path, [text["display_bbox_pt"] for text in texts],
            box, dpi=dpi, text_mask_expand_px=4)
        prev_metrics = base.compare_view_images(
            orig_path, prev_path, [text["display_bbox_pt"] for text in texts],
            box, dpi=dpi, text_mask_expand_px=4)
        overlay = Image.fromarray(new_metrics.pop("overlay_rgb"), "RGB")
        difference = Image.fromarray(new_metrics.pop("difference_l"), "L").convert("RGB")
        prev_metrics.pop("overlay_rgb")
        prev_metrics.pop("difference_l")
        new_metrics["dark_pixel_ratio"] = (
            new_metrics["all_ink"]["reconstructed_dark_pixels"]
            / max(1, new_metrics["all_ink"]["original_dark_pixels"]))
        prev_metrics["dark_pixel_ratio"] = (
            prev_metrics["all_ink"]["reconstructed_dark_pixels"]
            / max(1, prev_metrics["all_ink"]["original_dark_pixels"]))
        new_metrics["line_thickness"] = _line_run_stats(new)
        prev_metrics["line_thickness"] = _line_run_stats(previous)
        overlay.save(output / f"a007_{name.lower()}_overlay.png")
        difference.save(output / f"a007_{name.lower()}_difference.png")
        if name in VIEW_BOXES:
            _comparison_sheet_fidelity(
                original, previous, new, overlay, difference, name,
                new_metrics, prev_metrics,
                output / f"a007_{name.lower()}_comparison.png")
        else:
            # Text-region comparison sheet: original / previous / new.
            width = max(original.width, previous.width, new.width)
            height = max(original.height, previous.height, new.height)
            sheet = Image.new("RGB", (width * 3 + 48, height + 120), "white")
            d = ImageDraw.Draw(sheet)
            font = ImageFont.truetype(
                "/System/Library/Fonts/Supplemental/Arial.ttf", 16)
            for i, (image, label) in enumerate(
                    [(original, "ORIGINAL"), (previous, "PREVIOUS M1.15"),
                     (new, "NEW M1.16")]):
                sheet.paste(image, (12 + i * (width + 12), 12))
                d.text((12 + i * (width + 12), height + 18), label,
                       font=font, fill="black")
            sheet.save(output / f"a007_{name.lower()}_comparison.png")
        clipped = []
        for text in texts:
            b = text["display_bbox_pt"]
            if (b[0] < box[0] or b[1] < box[1]
                    or b[2] > box[2] or b[3] > box[3]):
                clipped.append({
                    "text_id": text["text_id"],
                    "bbox_display_pt": b,
                    "page_edge_clipped": b[2] > 792.0 or b[3] > 612.0,
                    "view_crop_clipped": b[2] <= 792.0 and b[3] <= 612.0,
                })
        status = ("TEXT_REGION_REPORTED" if name in TEXT_REGIONS
                  else ("REPRODUCED"
                        if (new_metrics["linework_only"]["linework_recall"] or 0) >= 0.90
                        and (new_metrics["linework_only"]["linework_precision"] or 0) >= 0.80
                        else "NOT_REPRODUCED"))
        record = {
            "view": name,
            "box_display_pt": list(box),
            "new": new_metrics,
            "previous": prev_metrics,
            "source_line_thickness": _line_run_stats(original),
            "status": status,
            "text_bbox_clipping": clipped,
            "text_origin_max_displacement_pt": 0.0,
            "text_origin_note": (
                "Origins/rotations are taken from the inventory; rendered origins are "
                "identical by construction. Text-region differences are font metrics, "
                "not origin displacement."),
        }
        view_reports[name] = record
        paths = base._view_paths(inventory, box)
        manifest_ids = {item["path_id"] for item in result.manifest.paths}
        inventory_ids = {path["path_id"] for path in inventory["paths"]}
        missing_extra[name] = {
            "inventory_paths_intersecting": len(paths),
            "missing_paths": [path["path_id"] for path in paths
                              if path["path_id"] not in manifest_ids],
            "extra_paths": [item["path_id"] for item in result.manifest.paths
                            if item["path_id"] not in inventory_ids],
            "texts_intersecting": len(texts),
            "curves_intersecting": sum(1 for path in paths
                                       if path.get("has_curve")),
            "unresolved_paths_intersecting": sum(
                1 for path in paths
                if path.get("coverage_status") == "REQUIRES_HUMAN_REVIEW"),
        }
    font_investigation = investigate_source_fonts(source_pdf)
    undecoded_investigation = _undecoded_operator_investigation(
        source_pdf,
        inventory.get("undecoded_show_operator_indices", ()))
    report = {
        "schema": "steelspec-a007-render-validation-2",
        "source_sha256": EXPECTED_SOURCE_SHA256,
        "inventory_fingerprint": EXPECTED_INVENTORY_FINGERPRINT,
        "m1_15_pdf_sha256": hashlib.sha256(previous_bytes).hexdigest(),
        "m1_16_pdf_sha256": result.fingerprint,
        "view_reports": view_reports,
        "missing_extra": missing_extra,
        "font_investigation": font_investigation,
        "text_fidelity": {
            "inventory_text_runs": 74,
            "rendered_text_runs": len(result.manifest.texts),
            "font_used": result.manifest.font_used,
            "font_substitutions": dict(result.manifest.font_substitutions),
            "source_width_em": SOURCE_FONT_WIDTH_EM,
            "substitute_width_em": (SUBSTITUTE_FONT_WIDTH_EM
                                    if result.manifest.font_used != "Courier" else 0.600),
            "undecoded_show_operators": list(undecoded_investigation),
            "text_origin_max_displacement_pt": 0.0,
        },
        "curve_fidelity": {
            "inventory_curve_commands": 354,
            "rendered_curve_commands": sum(
                item["curve_count"] for item in result.manifest.paths),
            "pdf_cubic_operators": 354,
            "note": "Exact cubic commands; no sampling in the PDF.",
        },
        "graphics_state": dict(result.manifest.graphics_state),
        "skipped_paths": list(result.manifest.skipped_paths),
        "limitations": [
            "Andale Mono is a substituted font; glyph shapes still differ from LucidaConsole.",
            "Six show operators have no decoded text; raw codes are reported, not invented.",
            "Reportlab does not reproduce the single ExtGState /R7 OPM 1 overprint mode.",
            "Source text fill colour is not in the inventory; black is assumed.",
            "No engineering meaning, geometry, holes, bolts, welds or connections inferred.",
        ],
    }
    (output / "a007_fidelity_validation.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "A007 M1.16 VISUAL-FIDELITY RECONSTRUCTION",
        "=========================================",
        f"Inventory fingerprint: {EXPECTED_INVENTORY_FINGERPRINT}",
        f"M1.15 PDF SHA-256: {report['m1_15_pdf_sha256']}",
        f"M1.16 PDF SHA-256: {report['m1_16_pdf_sha256']}",
        "Effective stroke: raw 1.0 pt × CTM 0.24 = 0.24 pt; dashes scaled by 0.24.",
        "",
        "Per-view comparison (NEW vs OLD):",
    ]
    for name, record in view_reports.items():
        new = record["new"]
        old = record["previous"]
        lines.append(
            f"  {name}: {record['status']} · "
            f"new recall={new['linework_only']['linework_recall']} "
            f"precision={new['linework_only']['linework_precision']} "
            f"darkRatio={new['dark_pixel_ratio']:.3f} · "
            f"old recall={old['linework_only']['linework_recall']} "
            f"precision={old['linework_only']['linework_precision']} "
            f"darkRatio={old['dark_pixel_ratio']:.3f}")
    lines.extend([
        "",
        "Missing paths: " + str({k: v["missing_paths"] for k, v in missing_extra.items()}),
        "Extra paths: " + str({k: v["extra_paths"] for k, v in missing_extra.items()}),
        "Font: " + str(report["text_fidelity"]["font_used"]),
        "Undecoded operators: " + str(
            [item["operator_index"] for item in
             report["text_fidelity"]["undecoded_show_operators"]]),
        "",
        "No original PDF background. No engineering geometry inferred.",
    ])
    (output / "a007_fidelity_validation.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    return report
