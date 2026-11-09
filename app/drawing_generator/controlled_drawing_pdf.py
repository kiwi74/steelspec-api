"""M1.28 — renderer for the controlled partial fabrication drawing draft.

The renderer draws only what the drawing model contains.  It has no geometry
of its own and never reads an input specification, a CAD model or the A007
fabrication drawing.  Every dimension and annotation is read from the model's
traceable element records.

It reuses the project's shared drafting style (fonts, line weights, dimension
tokens) and the same ReportLab low-level Canvas approach as
``app/drawing_generator/pdf_builder.py``.  It deliberately does not reuse the
fabrication CAD builders: those consume generated CadQuery solids, which do
not exist for this evidence-only case.

Hard refusals
-------------
The renderer raises ``DrawingRefusedError`` if the model contains:

* a fabrication drawing claimed as generated;
* engineering approval or fabrication readiness;
* a view type other than ``PLATE_ELEVATION``;
* a hole, bolt or weld geometry primitive;
* a dimension value that does not match the model's source designation.

A rendered PDF is evidence that the renderer ran.  It is not evidence of
engineering correctness.
"""
from __future__ import annotations

import io
from typing import Any, Mapping

from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.cad_engine.controlled_fabrication_drawing import (
    DrawingRefusedError,
)
from app.drawing_generator.drafting_style import DEFAULT_STYLE

PAGE_SIZE = landscape(A3)  # 420 x 297 mm
PAGE_WIDTH_MM = 420.0
PAGE_HEIGHT_MM = 297.0
MARGIN_MM = 10.0

STYLE = DEFAULT_STYLE
LW_OBJECT = STYLE.lines.object
LW_BORDER = STYLE.lines.border_outer
LW_RULE = STYLE.lines.table_rule
LW_DIM = STYLE.lines.dimension
LW_EXT = STYLE.lines.extension
LW_HARDWARE = STYLE.lines.hardware
FONT_TITLE = STYLE.type.sheet_title
FONT_VIEW = STYLE.type.view_title
FONT_MARK = STYLE.type.mark_label
FONT_DIM = STYLE.type.dimension
FONT_INFO = STYLE.type.info
FONT_LABEL = STYLE.type.table_label
FONT_VALUE = STYLE.type.table_value
FONT_SUBTITLE = STYLE.type.subtitle
FONT_NOTES = STYLE.type.notes_heading

SUPPORTED_VIEW_TYPES = ("PLATE_ELEVATION",)
SUPPORTED_PRIMITIVES = {
    "RECT", "DIMENSION_HORIZONTAL", "DIMENSION_VERTICAL", "LEADER_NOTE",
    "NOTE", "TEXT", "TABLE", "SOURCE_IMAGE",
}
FORBIDDEN_PRIMITIVES = {
    "HOLE", "CIRCLE", "BOLT_SYMBOL", "WELD_SYMBOL", "SECTION", "HATCH",
    "MEMBER_LINE", "PLAN_LINE",
}
REQUIRED_PDF_TEXT = (
    "250", "240", "10 PL", "B15", "B16", "B17", "S401-D38",
    "NOT A FABRICATION DRAWING", "REFUSED", "MISSING INFORMATION",
    "6 FWAR", "4 - M20 8.8/S BOLTS", "NOT ENGINEERING APPROVAL",
)


def _pt(value_mm: float) -> float:
    return value_mm * mm


def _text(c: canvas.Canvas, x_mm: float, y_mm: float, text: str,
          font: tuple[str, float] = FONT_INFO, color=(0, 0, 0),
          align: str = "left") -> None:
    c.setFont(*font)
    c.setFillColorRGB(*color)
    if align == "center":
        c.drawCentredString(_pt(x_mm), _pt(y_mm), text)
    elif align == "right":
        c.drawRightString(_pt(x_mm), _pt(y_mm), text)
    else:
        c.drawString(_pt(x_mm), _pt(y_mm), text)


def _wrap(text: str, font: tuple[str, float], width_mm: float) -> list[str]:
    words = str(text).split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if stringWidth(candidate, font[0], font[1]) <= width_mm * mm:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _block(c: canvas.Canvas, x_mm: float, y_mm: float, lines: list[str],
           font: tuple[str, float] = FONT_INFO, leading_mm: float = 3.0,
           color=(0, 0, 0)) -> float:
    y = y_mm
    for line in lines:
        _text(c, x_mm, y, line, font, color)
        y -= leading_mm
    return y


def _draw_border(c: canvas.Canvas) -> None:
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(LW_BORDER)
    c.rect(_pt(MARGIN_MM), _pt(MARGIN_MM),
           _pt(PAGE_WIDTH_MM - 2 * MARGIN_MM),
           _pt(PAGE_HEIGHT_MM - 2 * MARGIN_MM),
           stroke=1, fill=0)
    c.setLineWidth(0.35)
    c.rect(_pt(MARGIN_MM + 1.5), _pt(MARGIN_MM + 1.5),
           _pt(PAGE_WIDTH_MM - 2 * (MARGIN_MM + 1.5)),
           _pt(PAGE_HEIGHT_MM - 2 * (MARGIN_MM + 1.5)),
           stroke=1, fill=0)


def _draw_banner(c: canvas.Canvas, model: Mapping[str, Any]) -> None:
    x, y, w, h = 14.0, 263.0, 392.0, 11.5
    c.setFillColorRGB(0.72, 0.09, 0.09)
    c.setStrokeColorRGB(0.5, 0.03, 0.03)
    c.rect(_pt(x), _pt(y), _pt(w), _pt(h), stroke=1, fill=1)
    _text(c, x + 4, y + 3.8,
          "REFUSED — NOT A FABRICATION DRAWING · EVIDENCE INCOMPLETE",
          (FONT_VIEW[0], 10.0), (1, 1, 1))
    _text(c, x + 4, y + 0.9,
          "This sheet is a controlled presentation exhibit, not a "
          "fabrication deliverable.",
          (FONT_INFO[0], 6.0), (1, 0.9, 0.9))


def _draw_masthead(c: canvas.Canvas, model: Mapping[str, Any]) -> None:
    _text(c, 14, 289,
          "STEELSPEC · CONTROLLED DRAWING GENERATION PROTOTYPE",
          (FONT_TITLE[0], 13.0))
    _text(c, 14, 284,
          "M1.28 · source-evidence-gated partial presentation draft · "
          "not an A007 reproduction",
          (FONT_INFO[0], 7.2), (0.25, 0.25, 0.25))
    _text(c, 14, 279,
          f"DRAWING {model.get('drawing_number')} · REV "
          f"{model.get('revision')} · STATUS {model.get('drawing_status')}",
          (FONT_VALUE[0], 7.0), (0.1, 0.1, 0.1))


def _draw_dimension_h(c: canvas.Canvas, dim: Mapping[str, Any]) -> None:
    geo = dim.get("geometry") or {}
    x1 = float(geo.get("x1_mm"))
    x2 = float(geo.get("x2_mm"))
    y = float(geo.get("y_mm"))
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(LW_EXT)
    for x, ext_y in ((x1, geo.get("ext1_y_mm")),
                     (x2, geo.get("ext2_y_mm"))):
        if ext_y is not None:
            c.line(_pt(x), _pt(float(ext_y)), _pt(x), _pt(y + 2.0))
    c.setLineWidth(LW_DIM)
    c.line(_pt(x1), _pt(y), _pt(x2), _pt(y))
    # simple perpendicular end ticks
    for x in (x1, x2):
        c.line(_pt(x), _pt(y - 1.4), _pt(x), _pt(y + 1.4))
    _text(c, (x1 + x2) / 2, y + 2.2, str(dim.get("value_text")),
          (FONT_DIM[0], 7.0), align="center")


def _draw_dimension_v(c: canvas.Canvas, dim: Mapping[str, Any]) -> None:
    geo = dim.get("geometry") or {}
    y1 = float(geo.get("y1_mm"))
    y2 = float(geo.get("y2_mm"))
    x = float(geo.get("x_mm"))
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(LW_EXT)
    for y, ext_x in ((y1, geo.get("ext1_x_mm")),
                     (y2, geo.get("ext2_x_mm"))):
        if ext_x is not None:
            c.line(_pt(float(ext_x)), _pt(y), _pt(x - 2.0), _pt(y))
    c.setLineWidth(LW_DIM)
    c.line(_pt(x), _pt(y1), _pt(x), _pt(y2))
    for y in (y1, y2):
        c.line(_pt(x - 1.4), _pt(y), _pt(x + 1.4), _pt(y))
    c.saveState()
    c.translate(_pt(x - 3.0), _pt((y1 + y2) / 2))
    c.rotate(90)
    _text(c, 0, 0, str(dim.get("value_text")),
          (FONT_DIM[0], 7.0), align="center")
    c.restoreState()


def _draw_leader(c: canvas.Canvas, start: list[float], end: list[float],
                 text: str, text_at: list[float],
                 font: tuple[str, float] = FONT_INFO) -> None:
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(LW_DIM)
    c.line(_pt(start[0]), _pt(start[1]), _pt(end[0]), _pt(end[1]))
    c.line(_pt(end[0] - 2.0), _pt(end[1] - 1.2),
           _pt(end[0]), _pt(end[1]))
    c.line(_pt(end[0] - 2.0), _pt(end[1] + 1.2),
           _pt(end[0]), _pt(end[1]))
    _block(c, text_at[0], text_at[1], _wrap(text, font, 95.0), font, 3.0)


def _draw_plate_view(c: canvas.Canvas, view: Mapping[str, Any]) -> None:
    c.setFillColorRGB(0.97, 0.97, 0.97)
    c.setStrokeColorRGB(0.05, 0.05, 0.05)
    c.setLineWidth(LW_OBJECT)
    for primitive in view.get("primitives") or []:
        if primitive.get("kind") != "RECT":
            raise DrawingRefusedError(
                f"unsupported primitive {primitive.get('kind')!r}")
        geo = primitive.get("geometry") or {}
        x = float(geo["x_mm"])
        y = float(geo["y_mm"])
        w = float(geo["width_mm"])
        h = float(geo["height_mm"])
        c.rect(_pt(x), _pt(y), _pt(w), _pt(h), stroke=1, fill=1)
        _text(c, x + w / 2, y + h / 2 + 2,
              "END PLATE", (FONT_MARK[0], 9.0), (0.1, 0.1, 0.1),
              align="center")
        _text(c, x + w / 2, y + h / 2 - 3,
              "PRESENTATION OUTLINE", (FONT_INFO[0], 6.0),
              (0.3, 0.3, 0.3), align="center")
        _text(c, x + w / 2, y + h / 2 - 7,
              "NOT A FABRICATION OUTLINE", (FONT_INFO[0], 5.6),
              (0.6, 0.1, 0.1), align="center")
    for dimension in view.get("dimensions") or []:
        kind = dimension.get("kind")
        if kind == "HORIZONTAL_DIMENSION":
            _draw_dimension_h(c, dimension)
        elif kind == "VERTICAL_DIMENSION":
            _draw_dimension_v(c, dimension)
        else:
            raise DrawingRefusedError(
                f"unsupported dimension {kind!r}")
    for annotation in view.get("annotations") or []:
        geo = annotation.get("geometry") or {}
        text = annotation.get("text") or ""
        if annotation.get("kind") == "LEADER_NOTE":
            _draw_leader(
                c, geo["leader_from_mm"], geo["leader_to_mm"], text,
                geo["text_at_mm"])
        else:
            _block(c, geo["text_at_mm"][0], geo["text_at_mm"][1],
                   _wrap(text, FONT_INFO, 96.0), FONT_INFO, 2.8,
                   (0.45, 0.08, 0.08)
                   if annotation.get("status") == "REFUSED"
                   else (0.1, 0.1, 0.1))
    _text(c, 80, 148, "VIEW 1 · END PLATE ELEVATION · NTS",
          (FONT_VIEW[0], 8.0))


def _draw_source_panel(c: canvas.Canvas, panel: Mapping[str, Any],
                       image_path: str) -> None:
    x, y, w, h = 215.0, 150.0, 195.0, 108.0
    c.setStrokeColorRGB(0.25, 0.25, 0.25)
    c.setLineWidth(0.35)
    c.rect(_pt(x), _pt(y), _pt(w), _pt(h), stroke=1, fill=0)
    _text(c, x + 2, y + h - 5, panel.get("title", "SOURCE EVIDENCE"),
          (FONT_NOTES[0], 7.0))
    try:
        reader = ImageReader(image_path)
        iw, ih = reader.getSize()
    except Exception as exc:  # noqa: BLE001
        raise DrawingRefusedError(
            f"source evidence image cannot be read: {image_path}") from exc
    max_w = w - 6
    max_h = h - 18
    ratio = min(max_w / iw, max_h / ih)
    dw = iw * ratio
    dh = ih * ratio
    dx = x + (w - dw) / 2
    dy = y + 3
    c.drawImage(reader, _pt(dx), _pt(dy), _pt(dw), _pt(dh),
                preserveAspectRatio=True, mask="auto")
    _text(c, x + 2, y + 1.5,
          f"{panel.get('source_detail_id')} · crop SHA "
          f"{str(panel.get('image_sha256'))[:16]}…",
          (FONT_INFO[0], 5.2), (0.35, 0.35, 0.35))


def _draw_table(c: canvas.Canvas, x: float, y_top: float, w: float,
                title: str, rows: list[Mapping[str, Any]],
                max_rows: int | None = None) -> None:
    _text(c, x, y_top, title, (FONT_NOTES[0], 7.0))
    y = y_top - 5.0
    c.setStrokeColorRGB(0.45, 0.45, 0.45)
    c.setLineWidth(LW_RULE)
    c.line(_pt(x), _pt(y), _pt(x + w), _pt(y))
    y -= 3.2
    shown = rows if max_rows is None else rows[:max_rows]
    for row in shown:
        label = str(row.get("label", ""))
        value = str(row.get("value", ""))
        status = str(row.get("status", ""))
        label_lines = _wrap(label, (FONT_LABEL[0], 4.8), w * 0.25)
        value_lines = _wrap(value, (FONT_INFO[0], 5.2), w * 0.38)
        status_lines = _wrap(status, (FONT_INFO[0], 5.0), w * 0.34)
        line_count = max(len(label_lines), len(value_lines),
                         len(status_lines))
        _block(c, x, y, label_lines, (FONT_LABEL[0], 4.8), 2.5)
        _block(c, x + w * 0.26, y, value_lines, (FONT_INFO[0], 5.2),
               2.5)
        _block(c, x + w * 0.65, y, status_lines, (FONT_INFO[0], 5.0),
               2.5, (0.45, 0.08, 0.08)
               if "NOT" in status.upper() or "MISSING" in status.upper()
               else (0.15, 0.15, 0.15))
        y -= max(4.0, line_count * 2.5 + 1.2)
    c.setLineWidth(LW_RULE)
    c.line(_pt(x), _pt(y), _pt(x + w), _pt(y))


def _draw_missing_panel(c: canvas.Canvas,
                        gaps: list[Mapping[str, Any]]) -> None:
    x, y, w, h = 14.0, 12.0, 196.0, 76.0
    c.setStrokeColorRGB(0.55, 0.12, 0.12)
    c.setLineWidth(0.5)
    c.rect(_pt(x), _pt(y), _pt(w), _pt(h), stroke=1, fill=0)
    _text(c, x + 2, y + h - 5,
          "MISSING INFORMATION — DRAWING REFUSED",
          (FONT_NOTES[0], 7.2), (0.55, 0.08, 0.08))
    columns = (gaps[:8], gaps[8:16])
    for col_index, column in enumerate(columns):
        cx = x + 2 + col_index * (w / 2)
        cy = y + h - 11
        for gap in column:
            lines = _wrap(
                f"{gap.get('gap_id')}: {gap.get('required_information')}",
                (FONT_INFO[0], 4.9), w / 2 - 5)
            _block(c, cx, cy, lines, (FONT_INFO[0], 4.9), 2.2,
                   (0.25, 0.08, 0.08))
            cy -= max(3.2, len(lines) * 2.2 + 1.5)


def _draw_connection_panel(c: canvas.Canvas,
                           panel: Mapping[str, Any]) -> None:
    _draw_table(c, 215.0, 145.0, 195.0, panel.get("title", ""),
                panel.get("rows") or [])


def _draw_title_block(c: canvas.Canvas, model: Mapping[str, Any]) -> None:
    x, y, w, h = 240.0, 12.0, 166.0, 44.0
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(0.6)
    c.rect(_pt(x), _pt(y), _pt(w), _pt(h), stroke=1, fill=0)
    _text(c, x + 2, y + h - 5, "STEELSPEC CONTROLLED DRAWING DRAFT",
          (FONT_NOTES[0], 7.0))
    rows = [
        ("DRAWING", model.get("drawing_number")),
        ("REVISION", model.get("revision")),
        ("DATE", model.get("drawing_date")),
        ("COMPONENT", model.get("subject", {}).get("component_id")),
        ("DETAIL", model.get("subject", {}).get("detail_id")),
        ("CONNECTION", model.get("subject", {}).get("connection_id")),
        ("SCALE", "NTS (PRESENTATION FIT)"),
        ("UNITS", "AS WRITTEN — NOT ASSUMED"),
        ("SHEET", "1 OF 1"),
        ("MATERIAL", "NOT OBSERVED"),
        ("STATUS", "REFUSED — NOT A FABRICATION DRAWING"),
        ("MODEL", str(model.get("fingerprint"))[:40] + "…"),
        ("SOURCE", str(model.get("source", {}).get("sha256"))[:32] + "…"),
    ]
    cy = y + h - 10
    for label, value in rows:
        _text(c, x + 2, cy, label, (FONT_LABEL[0], 4.6),
              (0.3, 0.3, 0.3))
        _text(c, x + 27, cy, str(value), (FONT_INFO[0], 5.4),
              (0.5, 0.05, 0.05)
              if label == "STATUS" else (0.05, 0.05, 0.05))
        cy -= 2.7


def _draw_footer(c: canvas.Canvas) -> None:
    _text(c, 14, 7.0,
          "Machine observations ≠ derived presentation geometry ≠ reviewer "
          "decisions ≠ engineering approval.  NOT ENGINEERING APPROVAL · "
          "NOT FABRICATION READY.",
          (FONT_INFO[0], 5.2), (0.35, 0.35, 0.35))


def validate_drawing_model(model: Mapping[str, Any]) -> None:
    if model.get("schema") != "steelspec-controlled-fabrication-drawing-1":
        raise DrawingRefusedError("unexpected drawing schema")
    if model.get("fabrication_drawing_generated") is not False:
        raise DrawingRefusedError(
            "the model claims a fabrication drawing was generated")
    if model.get("engineering_approval") is not False:
        raise DrawingRefusedError("engineering approval is set")
    if model.get("fabrication_ready") is not False:
        raise DrawingRefusedError("fabrication readiness is set")
    if model.get("drawing_status") != (
            "REFUSED_INSUFFICIENT_EVIDENCE_FOR_FABRICATION_DRAWING"):
        raise DrawingRefusedError(
            "the renderer only accepts a refused fabrication drawing")
    drawing = model.get("drawing") or {}
    for view in drawing.get("views") or []:
        if view.get("view_type") not in SUPPORTED_VIEW_TYPES:
            raise DrawingRefusedError(
                f"unsupported view type {view.get('view_type')!r}")
        for primitive in view.get("primitives") or []:
            kind = primitive.get("kind")
            if kind in FORBIDDEN_PRIMITIVES:
                raise DrawingRefusedError(
                    f"forbidden fabrication primitive {kind!r}")
            if kind not in SUPPORTED_PRIMITIVES:
                raise DrawingRefusedError(
                    f"unsupported primitive {kind!r}")
        source_dimensions = view.get("source_dimensions") or {}
        expected = (
            source_dimensions.get("dimension_1_text"),
            source_dimensions.get("dimension_2_text"))
        actual = tuple(
            dimension.get("value_text")
            for dimension in view.get("dimensions") or [])
        if tuple(actual) != expected:
            raise DrawingRefusedError(
                f"dimension values {actual!r} do not match the source "
                f"designation {expected!r}")


def render_pdf(model: Mapping[str, Any], source_image_path: str,
               output_path: str | None = None) -> bytes:
    validate_drawing_model(model)
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    c.setTitle(f"{model.get('drawing_number')} — controlled partial draft")
    c.setAuthor("SteelSpec")
    c.setSubject("Refused fabrication drawing; partial presentation exhibit")
    c.setCreator("SteelSpec M1.28 controlled drawing engine")
    c.setKeywords(
        "controlled drawing, refused, evidence-gated, not fabrication ready")
    _draw_border(c)
    _draw_masthead(c, model)
    _draw_banner(c, model)
    _draw_plate_view(c, (model.get("drawing") or {}).get("views", [])[0])
    panels = {
        panel.get("panel_id"): panel
        for panel in (model.get("drawing") or {}).get("panels") or []}
    _draw_source_panel(c, panels["PANEL-SOURCE"], source_image_path)
    _draw_connection_panel(c, panels["PANEL-CONNECTION"])
    _draw_missing_panel(
        c,
        (model.get("fabrication_information_gap_register") or {}).get(
            "drawing_gaps") or [])
    _draw_title_block(c, model)
    _draw_footer(c)
    c.showPage()
    c.save()
    pdf = buffer.getvalue()
    if output_path:
        with open(output_path, "wb") as handle:
            handle.write(pdf)
    return pdf


def pdf_required_text() -> tuple[str, ...]:
    return REQUIRED_PDF_TEXT
