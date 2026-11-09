"""M1.31 — renderer for the D41 partial controlled geometry draft.

The renderer draws only the explicitly dimensioned D41 plate outline and hole
centres.  It refuses hole circles, cleat geometry, bolt symbols, weld symbols
and material schedules when their dimensions are missing.

A rendered PDF is not a fabrication drawing and is not engineering approval.
"""
from __future__ import annotations

import io
from typing import Any, Mapping

from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.drawing_generator.drafting_style import DEFAULT_STYLE

PAGE_SIZE = landscape(A3)
PAGE_W = 420.0
PAGE_H = 297.0
MARGIN = 10.0
STYLE = DEFAULT_STYLE


class DraftRefusedError(RuntimeError):
    """Raised when the model contains unsupported or invented geometry."""


def _pt(v: float) -> float:
    return v * mm


def _text(c, x, y, text, font=("Helvetica", 7), color=(0, 0, 0),
          align="left"):
    c.setFont(*font)
    c.setFillColorRGB(*color)
    if align == "center":
        c.drawCentredString(_pt(x), _pt(y), text)
    elif align == "right":
        c.drawRightString(_pt(x), _pt(y), text)
    else:
        c.drawString(_pt(x), _pt(y), text)


def _wrap(text: str, width_mm: float, font=("Helvetica", 6)) -> list[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    words = str(text).split()
    lines, current = [], ""
    for word in words:
        candidate = word if not current else current + " " + word
        if stringWidth(candidate, font[0], font[1]) <= width_mm * mm:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _block(c, x, y, lines, font=("Helvetica", 6), leading=2.6,
           color=(0, 0, 0)):
    for line in lines:
        _text(c, x, y, line, font, color)
        y -= leading
    return y


def validate_drawing_model(model: Mapping[str, Any]) -> None:
    if model.get("schema") != "steelspec-controlled-geometry-draft-1":
        raise DraftRefusedError("unexpected drawing schema")
    if model.get("fabrication_drawing_generated") is not False:
        raise DraftRefusedError("fabrication drawing claim is not allowed")
    if model.get("engineering_approval") is not False or model.get(
            "fabrication_ready") is not False:
        raise DraftRefusedError("approval/fabrication readiness claim")
    views = model.get("views") or []
    if len(views) != 1:
        raise DraftRefusedError("expected one partial plate view")
    view = views[0]
    if view.get("view_type") != "PLATE_ELEVATION":
        raise DraftRefusedError("unsupported view type")
    geometry = view.get("geometry") or {}
    if (geometry.get("width") or {}).get("value") != 350:
        raise DraftRefusedError("unexpected plate width")
    if (geometry.get("height") or {}).get("value") != 250:
        raise DraftRefusedError("unexpected plate height")
    holes = geometry.get("hole_centres") or []
    if len(holes) != 4:
        raise DraftRefusedError("expected four calculated hole centres")
    if geometry.get("hole_diameter") is not None:
        raise DraftRefusedError("hole diameter is not stated; refuse to draw")
    if (geometry.get("cleat") or {}).get("drawn") is not False:
        raise DraftRefusedError("cleat geometry is not supported")
    if (geometry.get("weld") or {}).get("drawn") is not False:
        raise DraftRefusedError("weld geometry is not supported")


def render_pdf(model: Mapping[str, Any], source_image: str,
               output_path: str | None = None) -> bytes:
    validate_drawing_model(model)
    view = model["views"][0]
    geometry = view["geometry"]
    width = geometry["width"]["value"]
    height = geometry["height"]["value"]
    scale = 0.45
    ox, oy = 62.0, 120.0
    w_mm, h_mm = width * scale, height * scale
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGE_SIZE, invariant=1)
    c.setTitle(f"{model.get('drawing_number')} — partial controlled geometry")
    c.setAuthor("SteelSpec")
    c.setSubject("Partial controlled geometry draft; not a fabrication drawing")
    c.setCreator("SteelSpec M1.31 controlled geometry engine")
    c.setKeywords("partial draft, calculated dimensions, not fabrication ready")

    # Border and masthead.
    c.setLineWidth(1.2)
    c.rect(_pt(MARGIN), _pt(MARGIN), _pt(PAGE_W - 2 * MARGIN),
           _pt(PAGE_H - 2 * MARGIN), stroke=1, fill=0)
    c.setLineWidth(0.35)
    c.rect(_pt(MARGIN + 1.5), _pt(MARGIN + 1.5),
           _pt(PAGE_W - 2 * (MARGIN + 1.5)),
           _pt(PAGE_H - 2 * (MARGIN + 1.5)), stroke=1, fill=0)
    _text(c, 14, 289, "STEELSPEC · CONTROLLED GEOMETRY DRAFT",
          ("Helvetica-Bold", 13))
    _text(c, 14, 283,
          "S402 DETAIL 41 · 10mm PLATE · CALCULATED FROM EXPLICIT DIMENSIONS",
          ("Helvetica", 7.5), (0.25, 0.25, 0.25))
    c.setFillColorRGB(0.72, 0.09, 0.09)
    c.rect(_pt(14), _pt(263), _pt(392), _pt(12), stroke=0, fill=1)
    _text(c, 18, 267,
          "PARTIAL CONTROLLED GEOMETRY DRAFT — NOT A FABRICATION DRAWING",
          ("Helvetica-Bold", 10), (1, 1, 1))
    _text(c, 18, 264,
          "Geometry is supported by explicit dimension chains; missing "
          "fabrication information is listed below.",
          ("Helvetica", 6), (1, 0.9, 0.9))

    # Plate outline.
    c.setFillColorRGB(0.97, 0.97, 0.97)
    c.setStrokeColorRGB(0.05, 0.05, 0.05)
    c.setLineWidth(0.75)
    c.rect(_pt(ox), _pt(oy), _pt(w_mm), _pt(h_mm), stroke=1, fill=1)
    _text(c, ox + w_mm / 2, oy + h_mm / 2 + 3,
          "10mm PLATE", ("Helvetica-Bold", 9), (0.1, 0.1, 0.1),
          align="center")
    _text(c, ox + w_mm / 2, oy + h_mm / 2 - 3,
          "PARTIAL CONTROLLED GEOMETRY", ("Helvetica", 6),
          (0.3, 0.3, 0.3), align="center")
    _text(c, ox + w_mm / 2, oy + h_mm / 2 - 7,
          "NOT A FABRICATION DRAWING", ("Helvetica", 5.6),
          (0.6, 0.1, 0.1), align="center")

    # Dimension chains (horizontal top, vertical left).
    def hdim(x1, x2, y, label):
        c.setLineWidth(0.3)
        c.line(_pt(x1), _pt(y), _pt(x2), _pt(y))
        for x in (x1, x2):
            c.line(_pt(x), _pt(y - 1.4), _pt(x), _pt(y + 1.4))
            c.line(_pt(x), _pt(oy + h_mm), _pt(x), _pt(y + 2.0))
        _text(c, (x1 + x2) / 2, y + 2.0, label,
              ("Helvetica", 6.5), align="center")

    def vdim(y1, y2, x, label):
        c.setLineWidth(0.3)
        c.line(_pt(x), _pt(y1), _pt(x), _pt(y2))
        for y in (y1, y2):
            c.line(_pt(x - 1.4), _pt(y), _pt(x + 1.4), _pt(y))
            c.line(_pt(ox), _pt(y), _pt(x - 2.0), _pt(y))
        c.saveState()
        c.translate(_pt(x - 3.0), _pt((y1 + y2) / 2))
        c.rotate(90)
        _text(c, 0, 0, label, ("Helvetica", 6.5), align="center")
        c.restoreState()

    top = oy + h_mm
    x_a = ox
    x_b = ox + 170 * scale
    x_c = ox + (170 + 150) * scale
    x_d = ox + w_mm
    hdim(x_a, x_b, top + 18, "170")
    hdim(x_b, x_c, top + 18, "150")
    hdim(x_c, x_d, top + 18, "30")
    y_bottom = oy
    y_1 = oy + 40 * scale
    y_2 = oy + (40 + 170) * scale
    y_top = oy + h_mm
    vdim(y_bottom, y_1, ox - 18, "40")
    vdim(y_1, y_2, ox - 18, "170")
    vdim(y_2, y_top, ox - 18, "40")

    # Hole centre crosshairs, not circles.
    for hole in geometry["hole_centres"]:
        hx = ox + hole["x"] * scale
        hy = oy + hole["y"] * scale
        c.setLineWidth(0.5)
        c.line(_pt(hx - 5), _pt(hy), _pt(hx + 5), _pt(hy))
        c.line(_pt(hx), _pt(hy - 5), _pt(hx), _pt(hy + 5))
        _text(c, hx + 6, hy + 2, hole["hole_id"],
              ("Helvetica", 5.5), (0.2, 0.2, 0.2))
    _text(c, ox + w_mm / 2, oy - 12,
          "4 - M16 CHEMSETS · HOLE CENTRES CALCULATED FROM DIMENSION CHAIN "
          "· DIAMETER NOT STATED",
          ("Helvetica-Bold", 6.2), (0.55, 0.08, 0.08), align="center")

    # Geometry notes.
    notes = [
        "PLATE WIDTH = 170 + 150 + 30 = 350 (AS WRITTEN)",
        "PLATE HEIGHT = 40 + 170 + 40 = 250 (AS WRITTEN)",
        "THICKNESS = 10mm PL (DIRECT)",
        "HOLE CENTRES = (170,40), (320,40), (170,210), (320,210) "
        "FROM BOTTOM-LEFT",
        "BARE DIMENSIONS HAVE NO ASSUMED UNIT.",
    ]
    _block(c, 14, 104, notes, ("Helvetica", 6.2), 2.8)

    # Source evidence panel.
    sx, sy, sw, sh = 246.0, 146.0, 164.0, 112.0
    c.setLineWidth(0.35)
    c.rect(_pt(sx), _pt(sy), _pt(sw), _pt(sh), stroke=1, fill=0)
    _text(c, sx + 2, sy + sh - 5,
          "SOURCE EVIDENCE — S402 DETAIL 41", ("Helvetica-Bold", 7))
    try:
        reader = ImageReader(source_image)
        iw, ih = reader.getSize()
        ratio = min((sw - 6) / iw, (sh - 18) / ih)
        dw, dh = iw * ratio, ih * ratio
        c.drawImage(reader, _pt(sx + (sw - dw) / 2), _pt(sy + 3),
                    _pt(dw), _pt(dh), preserveAspectRatio=True, mask="auto")
    except Exception as exc:  # noqa: BLE001
        raise DraftRefusedError(f"source image cannot be read: {exc}") from exc

    # Connection evidence table.
    _text(c, 246, 138, "CONNECTION EVIDENCE — NOT ALLOCATED", ("Helvetica-Bold", 7))
    rows = [
        ("10mm WEB CLEAT", "2 - M16 8.8/S BOLTS", "OUTLINE/NOT DRAWN"),
        ("10mm PL", "4 - M16 CHEMSETS", "4 CENTRES SHOWN"),
        ("WELD", "6", "LOCATION/EXTENT NOT STATED"),
        ("DETAIL", "41 / S402 page 13 rev B", "1:10 SOURCE TEXT"),
    ]
    y = 132
    for label, value, status in rows:
        _text(c, 246, y, label, ("Helvetica-Bold", 5.4))
        _text(c, 286, y, value, ("Helvetica", 5.4))
        _text(c, 356, y, status, ("Helvetica", 5.0), (0.55, 0.08, 0.08))
        y -= 7

    # Missing information panel.
    mx, my, mw, mh = 14.0, 12.0, 210.0, 76.0
    c.setLineWidth(0.5)
    c.setStrokeColorRGB(0.55, 0.12, 0.12)
    c.rect(_pt(mx), _pt(my), _pt(mw), _pt(mh), stroke=1, fill=0)
    _text(c, mx + 2, my + mh - 5, "MISSING INFORMATION — FULL FABRICATION BLOCKED",
          ("Helvetica-Bold", 7), (0.55, 0.08, 0.08))
    missing = model.get("missing_information") or []
    yy = my + mh - 12
    for item in missing[:10]:
        lines = _wrap("• " + item.get("text", ""), mw - 8, ("Helvetica", 5.2))
        yy = _block(c, mx + 3, yy, lines, ("Helvetica", 5.2), 2.4,
                    (0.25, 0.08, 0.08))
        yy -= 1.0

    # Title block.
    tx, ty, tw, th = 240.0, 14.0, 166.0, 44.0
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(0.6)
    c.rect(_pt(tx), _pt(ty), _pt(tw), _pt(th), stroke=1, fill=0)
    _text(c, tx + 2, ty + th - 5, "STEELSPEC CONTROLLED GEOMETRY DRAFT",
          ("Helvetica-Bold", 7))
    title_rows = [
        ("DRAWING", model.get("drawing_number")),
        ("REVISION", model.get("revision")),
        ("DATE", model.get("drawing_date")),
        ("COMPONENT", model.get("subject", {}).get("component_id")),
        ("DETAIL", model.get("subject", {}).get("detail_id")),
        ("SCALE", "NTS (PRESENTATION FIT)"),
        ("UNITS", "AS WRITTEN — NOT ASSUMED"),
        ("SHEET", "1 OF 1"),
        ("STATUS", "PARTIAL — NOT A FABRICATION DRAWING"),
        ("MODEL", str(model.get("fingerprint"))[:40] + "…"),
    ]
    y = ty + th - 10
    for label, value in title_rows:
        _text(c, tx + 2, y, label, ("Helvetica-Bold", 4.6), (0.3, 0.3, 0.3))
        _text(c, tx + 27, y, str(value), ("Helvetica", 5.2),
              (0.5, 0.05, 0.05) if label == "STATUS" else (0.05, 0.05, 0.05))
        y -= 2.7

    _text(c, 14, 7,
          "Calculated geometry from explicit dimensions ≠ engineering "
          "approval ≠ fabrication readiness.  NOT ENGINEERING APPROVAL · "
          "NOT FABRICATION READY.",
          ("Helvetica", 5.0), (0.35, 0.35, 0.35))
    c.showPage()
    c.save()
    pdf = buffer.getvalue()
    if output_path:
        with open(output_path, "wb") as handle:
            handle.write(pdf)
    return pdf


def pdf_required_text() -> tuple[str, ...]:
    return (
        "350", "250", "170", "150", "30", "40", "10mm PLATE",
        "4 - M16 CHEMSETS", "PARTIAL CONTROLLED GEOMETRY DRAFT",
        "NOT A FABRICATION DRAWING", "MISSING INFORMATION",
        "NOT ENGINEERING APPROVAL", "NOT FABRICATION READY",
    )
