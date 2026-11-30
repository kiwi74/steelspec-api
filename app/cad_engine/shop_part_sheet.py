"""Shop-style part drawing sheet (A3 landscape) for a flat plate part.

An opt-in renderer for a :class:`~app.cad_engine.drawing_production_engine.PartDrawingModel`.
It draws the sheet the way a detailer would lay it out: one scaled plate view with centre
lines, hole positions and edge distances dimensioned, a thickness elevation, a full title
block, an ASSUMPTIONS table, an OPEN ITEMS table and a revision table.

Truthfulness rules carried over from the engine:

* A dimension that is printed on the design drawing is shown plainly; one that is only
  arithmetic from printed values is shown in brackets (reference dimension) — never as if it
  were printed.
* An assumed value is flagged on the view and listed in the ASSUMPTIONS table with its rule
  id, source and the requirement to confirm it at engineer approval.
* Open and conflicted fields are listed, never filled; while any remain (other than the
  engineer's approval itself) the sheet keeps the NOT FOR FABRICATION banner.
* Mass is shown only as a DERIVED value with its calculation.

The module depends only on reportlab and on the attributes of the part drawing model.
"""
from __future__ import annotations

import datetime
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

__all__ = [
    "BANNER_INCOMPLETE",
    "STAMP_FOR_APPROVAL",
    "STEEL_DENSITY_KG_M3",
    "choose_scale",
    "issue_status",
    "open_items",
    "plate_mass_kg",
    "render_shop_part_sheet",
]

BANNER_INCOMPLETE = "NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE"
STAMP_FOR_APPROVAL = "FOR ENGINEER APPROVAL — ASSUMPTIONS LISTED"
STEEL_DENSITY_KG_M3 = 7850.0
_SCALES = (1, 2, 2.5, 4, 5, 10, 20)
_MM = 72.0 / 25.4
_RED = colors.HexColor("#B00020")
_BLUE = colors.HexColor("#0B3D91")
_GREY = colors.HexColor("#555555")
_ORANGE = colors.HexColor("#E8710A")      # scaled or assumed, unconfirmed (Blair, 30 Nov 2026)
_FLAGGED = ("OBSERVED_SCALED", "ASSUMED_STANDARD")   # classifications drawn orange and in brackets


def _pt(mm: float) -> float:
    return mm * _MM


def _dimension(model: Any, label: str) -> float | None:
    for item in model.dimensions:
        if item.label == label:
            return None if item.value_mm is None else float(item.value_mm)
    return None


def _open_dimension(model: Any, label: str) -> bool:
    """True when the model carries this dimension explicitly as NOT_ESTABLISHED with no value."""
    return any(item.label == label and item.value_mm is None
               and str(getattr(item, "classification", "")) == "NOT_ESTABLISHED"
               for item in model.dimensions)


def _derived(model: Any, label: str) -> bool:
    """True when the model says this overall dimension is arithmetic on printed values."""
    return any(item.label == label and str(getattr(item, "classification", "")) == "DERIVED"
               for item in model.dimensions)


def _flag_kind(model: Any, label: str) -> str | None:
    for item in model.dimensions:
        if item.label == label and str(getattr(item, "classification", "")) in _FLAGGED:
            return str(item.classification)
    return None


def _flagged(model: Any, label: str) -> bool:
    """True when the model says this overall dimension was scaled off the plan or taken from an assumed standard."""
    return any(item.label == label and str(getattr(item, "classification", "")) in _FLAGGED
               for item in model.dimensions)


def choose_scale(length_mm: float, width_mm: float, *,
                 max_w_mm: float = 176.0, max_h_mm: float = 126.0) -> float:
    """Largest standard scale denominator-set choice that fits the view area."""
    for denominator in _SCALES:
        if length_mm / denominator <= max_w_mm and width_mm / denominator <= max_h_mm:
            return float(denominator)
    return float(_SCALES[-1])


def plate_mass_kg(length_mm: float, width_mm: float, thickness_mm: float) -> float:
    return length_mm * width_mm * thickness_mm * 1e-9 * STEEL_DENSITY_KG_M3


def _scale_label(denominator: float) -> str:
    return f"1:{denominator:g}"


def open_items(model: Any) -> list[tuple[str, str, str]]:
    """(field, status, statement) for every unresolved item still blocking fabrication."""
    rows: list[tuple[str, str, str]] = []
    for record in model.qa:
        if record.severity not in ("CRITICAL", "BLOCKING"):
            continue
        if record.code == "QA_DRAWING_BLOCKED":
            continue
        rows.append((str(record.field or record.code), str(record.classification),
                     str(record.statement)))
    return rows


def issue_status(model: Any) -> str:
    """The sheet's issue status.

    ``STAMP_FOR_APPROVAL`` only when the sole thing still open is the engineer's approval
    itself (the output gate of shop drawings) and nothing is conflicted; otherwise the
    review banner stays.
    """
    if getattr(model, "conflicted_fields", ()):
        return BANNER_INCOMPLETE
    remaining = [row for row in open_items(model) if row[0] != "approval"]
    return BANNER_INCOMPLETE if remaining else STAMP_FOR_APPROVAL


def _wrap(value: str, font: str, size: float, max_mm: float) -> list[str]:
    words = str(value).split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if stringWidth(trial, font, size) <= _pt(max_mm) or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


class _Canvas:
    def __init__(self, path: str | Path) -> None:
        self.c = canvas.Canvas(str(path), pagesize=landscape(A3), pageCompression=0)
        self.c.setTitle("SteelSpec shop part sheet")
        self.c.setAuthor("SteelSpec")

    def text(self, x, y, value, *, size=7.0, bold=False, color=colors.black):
        self.c.setFillColor(color)
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawString(_pt(x), _pt(y), str(value))
        self.c.setFillColor(colors.black)

    def text_c(self, x, y, value, *, size=7.0, bold=False, color=colors.black):
        width = stringWidth(str(value), "Helvetica-Bold" if bold else "Helvetica", size)
        self.text(x - width / _MM / 2, y, value, size=size, bold=bold, color=color)

    def line(self, x1, y1, x2, y2, *, width=0.3, dash=None, color=colors.black):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        if dash:
            self.c.setDash(dash)
        self.c.line(_pt(x1), _pt(y1), _pt(x2), _pt(y2))
        if dash:
            self.c.setDash([])
        self.c.setStrokeColor(colors.black)

    def rect(self, x, y, w, h, *, width=0.6, color=colors.black):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.rect(_pt(x), _pt(y), _pt(w), _pt(h))
        self.c.setStrokeColor(colors.black)

    def circle(self, x, y, r, *, width=0.6, color=colors.black):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.circle(_pt(x), _pt(y), _pt(r))
        self.c.setStrokeColor(colors.black)

    def polygon(self, points, *, width=1.0, color=colors.black):
        path = self.c.beginPath()
        path.moveTo(_pt(points[0][0]), _pt(points[0][1]))
        for px, py in points[1:]:
            path.lineTo(_pt(px), _pt(py))
        path.close()
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.drawPath(path, stroke=1, fill=0)
        self.c.setStrokeColor(colors.black)

    def triangle(self, x, y, size, label):
        """Assumption flag: a small triangle with its id inside."""
        path = self.c.beginPath()
        path.moveTo(_pt(x), _pt(y + size))
        path.lineTo(_pt(x - size * 0.6), _pt(y))
        path.lineTo(_pt(x + size * 0.6), _pt(y))
        path.close()
        self.c.setStrokeColor(_BLUE)
        self.c.setLineWidth(0.5)
        self.c.drawPath(path, stroke=1, fill=0)
        self.c.setStrokeColor(colors.black)
        self.text_c(x, y + 0.6, label, size=4.6, bold=True, color=_BLUE)

    def save(self):
        self.c.showPage()
        self.c.save()


def _dim_h(cv: _Canvas, x1, x2, y, label, *, ref_y, bracket=False, color=colors.black):
    cv.line(x1, ref_y, x1, y - 1.5, width=0.2, color=color)
    cv.line(x2, ref_y, x2, y - 1.5, width=0.2, color=color)
    cv.line(x1, y, x2, y, width=0.3, color=color)
    for x in (x1, x2):
        cv.line(x - 0.9, y - 0.9, x + 0.9, y + 0.9, width=0.4, color=color)
    shown = f"({label})" if bracket else str(label)
    cv.text_c((x1 + x2) / 2, y + 1.2, shown, size=6.5, color=color)


def _dim_v(cv: _Canvas, y1, y2, x, label, *, ref_x, bracket=False, color=colors.black):
    cv.line(ref_x, y1, x - 1.5, y1, width=0.2, color=color)
    cv.line(ref_x, y2, x - 1.5, y2, width=0.2, color=color)
    cv.line(x, y1, x, y2, width=0.3, color=color)
    for y in (y1, y2):
        cv.line(x - 0.9, y - 0.9, x + 0.9, y + 0.9, width=0.4, color=color)
    shown = f"({label})" if bracket else str(label)
    cv.c.saveState()
    cv.c.setFillColor(color)
    cv.c.translate(_pt(x - 1.4), _pt((y1 + y2) / 2))
    cv.c.rotate(90)
    cv.c.setFont("Helvetica", 6.5)
    width = stringWidth(shown, "Helvetica", 6.5)
    cv.c.drawString(-width / 2, 0, shown)
    cv.c.restoreState()


def _chain(values: Sequence[float], extent: float) -> list[tuple[float, float, str, bool]]:
    """Dimension chain from the datum edge: (start, end, label, is_reference)."""
    points = sorted({round(float(v), 6) for v in values if 0 < v < extent})
    marks = [0.0] + points + [float(extent)]
    chain = []
    for index in range(len(marks) - 1):
        start, end = marks[index], marks[index + 1]
        label = f"{end - start:g}"
        # The first segment equals the printed hole-centre position; later segments are
        # arithmetic between printed values and are therefore reference dimensions.
        chain.append((start, end, label, index != 0))
    return chain


def _inner_chain(values: Sequence[float], extent: float) -> list[tuple[float, float, str, bool]]:
    """The chain to draw beside the overall dimension: empty when no hole splits the extent, so the
    overall figure is not printed twice."""
    chain = _chain(values, extent)
    return chain if len(chain) > 1 else []


def _table(cv: _Canvas, x, y, widths, headers, rows, *, title, size=6.0, line_mm=2.9,
           bottom: float | None = None):
    cv.text(x, y, title, size=7.5, bold=True)
    y -= 2.5
    cv.line(x, y, x + sum(widths), y, width=0.5)
    y -= 3.4
    cursor = x
    for header, width in zip(headers, widths):
        cv.text(cursor + 0.8, y, header, size=size, bold=True)
        cursor += width
    y -= 1.6
    cv.line(x, y, x + sum(widths), y, width=0.3)
    y -= 3.2
    for row in rows:
        wrapped = [_wrap(cell, "Helvetica", size, width - 1.6)
                   for cell, width in zip(row, widths)]
        height = max(len(lines) for lines in wrapped)
        if bottom is not None and y - height * line_mm - 1.2 < bottom:
            cv.text(x, y, "TABLE CONTINUED — SEE THE SOURCE DATA", size=size, bold=True,
                    color=_RED)
            return y
        cursor = x
        for lines, width in zip(wrapped, widths):
            for offset, text in enumerate(lines):
                cv.text(cursor + 0.8, y - offset * line_mm, text, size=size)
            cursor += width
        y -= height * line_mm + 1.2
        cv.line(x, y + line_mm + 0.1, x + sum(widths), y + line_mm + 0.1, width=0.15, color=_GREY)
    return y


def render_shop_part_sheet(
    model: Any, path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date,
    general_notes: Sequence[tuple[str, str]] = (),
) -> Path:
    """Render ``model`` (a flat-plate part drawing model) as a shop-style A3 sheet.

    ``general_notes`` are ``(text, citation)`` pairs taken from the admitted design set (for
    example the galvanising note on S001).  They are printed verbatim with their citation;
    nothing is added to them here.
    """
    length = _dimension(model, "LENGTH")
    width = _dimension(model, "WIDTH")
    thickness = _dimension(model, "THICKNESS")
    # A WIDTH carried as NOT_ESTABLISHED (no value) is drawn as an open-ended plate with a break
    # line and no overall width; nothing is scaled or invented.  Any other missing value is refused.
    open_width = width is None and _open_dimension(model, "WIDTH")
    if not (length and thickness and (width or open_width)):
        raise ValueError(
            "a shop part sheet needs an established LENGTH, WIDTH and THICKNESS")
    width_text = f"{width:g}" if width else "NOT ESTABLISHED"
    flagged_length, flagged_width = _flagged(model, "LENGTH"), _flagged(model, "WIDTH")
    if width and flagged_width:
        width_text += " (ASSUMED)" if _flag_kind(model, "WIDTH") == "ASSUMED_STANDARD" else " (SCALED)"
    holes = tuple(model.holes)
    holes_basis = getattr(model, "holes_basis", None)          # None | "SCALED" | "ASSUMED_STANDARD"
    hole_color = _ORANGE if holes_basis else colors.black
    outline = next((tuple(v.outline) for v in model.views if getattr(v, "outline", ())), ())
    notch = next((v.notch for v in model.views if getattr(v, "notch", None)), None)
    any_orange = bool(holes_basis or flagged_length or flagged_width or notch)
    assumed = any(view.holes_assumed for view in model.views)
    status = issue_status(model)
    draw_width = width if width else length * 0.5   # open width: a drawn stub only, not a dimension
    denominator = choose_scale(length, draw_width)
    scale = 1.0 / denominator
    area = getattr(model, "area_mm2", None)             # an outline that is not a full rectangle
    if width and area:
        mass = float(area) * thickness * 1e-9 * STEEL_DENSITY_KG_M3
    else:
        mass = plate_mass_kg(length, width, thickness) if width else None
    material = model.material or "NOT ESTABLISHED"
    quantity = model.quantity if model.quantity is not None else "NOT ESTABLISHED"
    finish = next((text for text, _ in general_notes if "galvanis" in text.lower()), None)
    metadata = SheetMetadata(
        project_name=project_id,
        package_id=package_id,
        drawing_number=str(model.drawing_number),
        drawing_title=f"PART {model.part_id} — {thickness:g} PL  {length:g} x {width_text}",
        revision=str(model.revision),
        date=issue_date.isoformat(),
        scale=_scale_label(denominator),
        units="mm",
        status=status,
        drawn_by="STEELSPEC",
        checked_by="NOT CHECKED",
        approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
        sheet_number=1,
        sheet_count=1,
        sheet_class="PART",
        source="; ".join(model.citations) if model.citations else "NOT RECORDED",
    )
    cv = _Canvas(path)
    zones = draw_sheet_frame(cv, metadata)
    if assumed:
        cv.text(14, min(269.5, zones.masthead_bottom - 2.0),
                "ASSUMPTIONS ARE FLAGGED A1... AND LISTED IN TABLE A — "
                "EACH TO BE CONFIRMED AT ENGINEER APPROVAL", size=6.5, color=_BLUE)

    if any_orange:
        cv.text(14, min(269.5, zones.masthead_bottom - 2.0) - (3.2 if assumed else 0.0),
                "ORANGE = SCALED OFF THE PLAN OR ASSUMED, UNCONFIRMED (BLAIR ASHTON, 30 NOV 2026: NAMED PERSON, "
                "AUTHORITY NOT VERIFIED)", size=6.5, color=_ORANGE)

    # ---------------------------------------------------------------------- plate view
    x0, _y0, x1, y1 = zones.drawing
    pw, ph = length * scale, draw_width * scale
    ox = x0 + (x1 - x0 - pw) / 2.0
    oy = y1 - ph - 6.0
    cv.text(x0, y1 - 2.0, f"PLATE VIEW   SCALE {_scale_label(denominator)}",
            size=8.5, bold=True)
    if width:
        if outline:
            cv.polygon([(ox + px * scale, oy + py * scale) for px, py in outline], width=1.0)
        else:
            cv.rect(ox, oy, pw, ph, width=1.0)
        cv.line(ox - 4, oy, ox + 3, oy, width=0.5, color=_BLUE)
        cv.line(ox, oy - 4, ox, oy + 3, width=0.5, color=_BLUE)
        cv.text(ox + 2, oy + 1.5, "DATUM (0,0) — DETAIL-LOCAL, AS PRINTED", size=4.8, color=_BLUE)
    else:
        # open-ended plate: two edges and a break line at each end, no overall width
        cv.line(ox, oy, ox, oy + ph, width=1.0)
        cv.line(ox + pw, oy, ox + pw, oy + ph, width=1.0)
        for by in (oy, oy + ph):
            step = pw / 12.0
            for k in range(12):
                cv.line(ox + k * step, by + (1.2 if k % 2 else -1.2),
                        ox + (k + 1) * step, by + (-1.2 if k % 2 else 1.2), width=0.6)
        cv.text_c(ox + pw / 2, oy + ph / 2 + 2.5, "DEPTH NOT ESTABLISHED", size=9.0, bold=True, color=_RED)
        cv.text_c(ox + pw / 2, oy + ph / 2 - 3.5, "NOT DRAWN TO SCALE — NOT PRINTED ON THE PLANS",
                  size=6.0, color=_RED)
    for view in model.views:
        for rx, ry, rw, rh, label in getattr(view, "overlays", ()):
            cv.c.saveState()
            cv.c.setDash([3, 2])
            cv.rect(ox + rx * scale, oy + ry * scale, rw * scale, rh * scale, width=0.5, color=_GREY)
            cv.c.setDash([])
            cv.c.restoreState()
            cv.text_c(ox + (rx + rw / 2) * scale, oy + (ry + rh / 2) * scale, label, size=6.0, color=_GREY)
    for hx, hy, diameter in holes:
        cx, cy = ox + hx * scale, oy + hy * scale
        cv.circle(cx, cy, max(diameter * scale / 2, 0.4), width=0.7, color=hole_color)
        cv.line(cx - 6, cy, cx + 6, cy, width=0.2, dash=(4, 1, 1, 1), color=hole_color)
        cv.line(cx, cy - 6, cx, cy + 6, width=0.2, dash=(4, 1, 1, 1), color=hole_color)
    if holes:
        diameters = sorted({d for _, _, d in holes})
        if len(diameters) == 1:
            callout = f"{len(holes)} HOLES Ø{diameters[0]:g}"
            callout_flag = {"SCALED": "SCALED, UNCONFIRMED", "ASSUMED_STANDARD": "ASSUMED STANDARD, UNCONFIRMED"}.get(
                holes_basis or "", "")
            hx, hy, _ = holes[-1]
            tip_x, tip_y = ox + hx * scale, oy + hy * scale
            text_w = stringWidth(callout, "Helvetica-Bold", 7.5) / _MM
            text_x = min(max(x0 + 2, ox + pw * 0.62), x1 - text_w - 2)
            text_y = oy + ph * 0.60
            cv.line(tip_x - 1.6, tip_y - 1.6, text_x + text_w + 1, text_y + 1.2, width=0.3, color=hole_color)
            cv.text(text_x, text_y, callout, size=7.5, bold=True, color=hole_color)
            if callout_flag:
                cv.text(text_x, text_y - 3.0, f"({callout_flag})", size=5.6, color=hole_color)
            if assumed:
                cv.triangle(text_x + text_w / 2, text_y - (9.5 if callout_flag else 6.5), 3.2, "A1")
    # dimension chains (bottom: x positions, left: y positions)
    xs = [h[0] for h in holes]
    ys = [h[1] for h in holes]
    x_flag = holes_basis == "SCALED"                       # an assumed-standard layout has printed x positions
    y_flag = bool(holes_basis)
    for start, end, label, reference in _inner_chain(xs, length):
        _dim_h(cv, ox + start * scale, ox + end * scale, oy - 8, label,
               ref_y=oy, bracket=reference or x_flag, color=_ORANGE if x_flag else colors.black)
    _dim_h(cv, ox, ox + pw, oy - 16, f"{length:g}", ref_y=oy,
           bracket=_derived(model, "LENGTH") or flagged_length, color=_ORANGE if flagged_length else colors.black)
    for start, end, label, reference in (_inner_chain(ys, width) if width else []):
        _dim_v(cv, oy + start * scale, oy + end * scale, ox - 8, label,
               ref_x=ox, bracket=reference or y_flag, color=_ORANGE if y_flag else colors.black)
    if width:
        _dim_v(cv, oy, oy + ph, ox - 16, f"{width:g}", ref_x=ox,
               bracket=_derived(model, "WIDTH") or flagged_width, color=_ORANGE if flagged_width else colors.black)
    if notch and width:
        corner, nw, nh = notch
        top, left = corner.startswith("top"), corner.endswith("left")
        hx0, hx1 = (0.0, nw) if left else (length - nw, length)
        vy0, vy1 = (width - nh, width) if top else (0.0, nh)
        _dim_h(cv, ox + hx0 * scale, ox + hx1 * scale, oy + ph + 6 if top else oy - 24,
               f"{nw:g}", ref_y=oy + (vy0 if top else vy1) * scale, bracket=True, color=_ORANGE)
        vx = ox - 24 if left else ox + pw + 8
        _dim_v(cv, oy + vy0 * scale, oy + vy1 * scale, vx, f"{nh:g}",
               ref_x=ox + (hx1 if left else hx0) * scale, bracket=True, color=_ORANGE)

    # ------------------------------------------------------------------ side elevation
    sx, sy = ox, oy - 18.0
    cv.text(x0, sy - 6.0, f"SIDE ELEVATION   SCALE {_scale_label(denominator)}",
            size=8.5, bold=True)
    cv.rect(sx, sy, pw, max(thickness * scale, 0.6), width=1.0)
    _dim_v(cv, sy, sy + max(thickness * scale, 0.6), sx + pw + 8, f"{thickness:g}",
           ref_x=sx + pw, bracket=_derived(model, "THICKNESS"))
    cv.text(sx + pw + 12, sy, f"{thickness:g} PL", size=7)

    # ------------------------------------------------------------ tables (right column)
    tx0, ty0, _tx1, ty1 = zones.tables
    table_bottom = ty0 + 2.0
    y = ty1
    data_rows = [
        ("PART ID", model.part_id),
        ("DESCRIPTION", f"{thickness:g} PL  {length:g} x {width_text}"),
        ("MATERIAL", material),
        ("QUANTITY", str(quantity)),
        ("MASS", (f"{mass:.1f} kg   (DERIVED: " + (f"area {float(area):g} mm2 x {thickness:g} mm x " if area
                                                   else f"{length:g} x {width:g} x {thickness:g} mm x ")
                  + f"{STEEL_DENSITY_KG_M3:g} kg/m3" + ("; FROM AN ASSUMED OR SCALED DIMENSION, UNCONFIRMED"
                                                        if (flagged_length or flagged_width or notch) else "") + ")")
                 if mass is not None else "NOT ESTABLISHED (depth not printed)"),
        ("FINISH", finish if finish else "NOT ESTABLISHED"),
        ("FABRICATION MARK", "NOT ASSIGNED"),
        ("DETAIL", model.detail_reference or "NOT STATED"),
    ]
    y = _table(cv, tx0, y, (34, 144), ("ITEM", "VALUE"), data_rows,
               title="TABLE C — PART DATA (AS ESTABLISHED FROM THE DESIGN DRAWINGS)",
               bottom=table_bottom)
    y -= 5
    if holes:
        basis = "ASSUMED R1" if assumed else "AS PRINTED"
        if holes_basis == "SCALED":
            basis = "SCALED (UNCONFIRMED)"
        elif holes_basis == "ASSUMED_STANDARD":
            basis = "X PRINTED, Y ASSUMED"
        hole_rows = [(str(index), f"{hx:g}", f"{hy:g}", f"{diameter:g}", basis)
                     for index, (hx, hy, diameter) in enumerate(holes, start=1)]
        y = _table(cv, tx0, y, (14, 40, 40, 40, 44), ("NO", "X", "Y", "Ø", "BASIS"),
                   hole_rows, title="TABLE D — HOLES (DETAIL-LOCAL FRAME)", bottom=table_bottom)
    else:
        y = _table(cv, tx0, y, (178,), ("HOLES",),
                   [("NO ESTABLISHED HOLES — WITHHELD (SEE TABLE B)",)],
                   title="TABLE D — HOLES", bottom=table_bottom)
    y -= 5
    if model.assumptions:
        rows = []
        for index, item in enumerate(model.assumptions, start=1):
            rows.append((f"A{index}", f"{item.field.title()} {item.value:g} {item.unit}",
                         f"{item.rule_id}: {item.rule_title}", item.source_citation))
        y = _table(cv, tx0, y, (9, 40, 52, 77),
                   ("ID", "ASSUMED VALUE", "RULE", "SOURCE (CONFIRM AT APPROVAL)"),
                   rows, title="TABLE A — ASSUMPTIONS (NOT PRINTED ON THE DESIGN DRAWING)",
                   bottom=table_bottom)
        y -= 5
    rows = [(field, status_text, statement)
            for field, status_text, statement in open_items(model)]
    if rows:
        compact = {"size": 5.4, "line_mm": 2.45} if any_orange else {}     # keeps every open item on the sheet
        y = _table(cv, tx0, y, (28, 40, 110) if any_orange else (28, 46, 104), ("FIELD", "STATUS", "STATEMENT"), rows,
                   title="TABLE B — OPEN ITEMS (NOT ESTABLISHED / CONFLICTED)",
                   bottom=table_bottom, **compact)

    # ------------------------------------------------------------------ notes / revision
    notes = [
        "ALL DIMENSIONS IN MILLIMETRES. DIMENSIONS IN BRACKETS ARE REFERENCE "
        "DIMENSIONS CALCULATED FROM PRINTED VALUES.",
        f"HOLE POSITIONS ARE IN THE DETAIL-LOCAL FRAME PRINTED ON DETAIL "
        f"{model.detail_reference or 'NOT STATED'}; ORIENTATION TO THE STRUCTURE IS NOT "
        "ESTABLISHED.",
        f"SOURCE: {'; '.join(model.citations) if model.citations else 'NOT RECORDED'}.",
    ]
    if any_orange:
        notes.append("ORANGE VALUES ARE SCALED OFF THE DESIGN DRAWING OR TAKEN FROM AN ASSUMED STANDARD, ARE NOT PRINTED "
                     "THERE, AND ARE UNCONFIRMED UNTIL THE ENGINEER APPROVES THEM.")
    for text, citation in general_notes:
        notes.append(f"{text} [{citation}]")
    draw_notes_area(cv, notes, zones.notes)
    cv.save()
    return Path(path)
