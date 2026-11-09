"""A3 component and connection geometry reconstruction sheets.

These sheets render only admitted geometry.  They distinguish, visually and in
text, established (FACT), derived (DERIVED), inferred (INFERENCE), missing
(NOT_ESTABLISHED / UNRESOLVED) and conflicted (CONFLICTED) information.

No sheet is a fabrication drawing.  Every sheet carries the NOT FOR FABRICATION
banner, and a geometrically renderable plate is never described as manufacturing-
ready.  A hole whose diameter is not printed is drawn as a centre cross only; no
diameter circle is invented.
"""
from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.drawing_generator.member_spatial_association_sheet import (
    BANNER,
    DARK,
    LIGHT,
    MID,
    RED,
    RULE,
)

__all__ = [
    "BANNER",
    "ComponentGeometrySheet",
    "ConnectionGeometrySheet",
    "render_component_geometry_sheet",
    "render_connection_geometry_sheet",
]

GREEN = colors.HexColor("#1E6B3A")
AMBER = colors.HexColor("#8A5A00")
PALE_RED = colors.HexColor("#FBE9E9")


def _text(value: Any) -> str:
    if value is None:
        return "NOT ESTABLISHED"
    if isinstance(value, (list, tuple)):
        if not value:
            return "NOT ESTABLISHED"
        if len(value) == 2 and all(
                isinstance(item, (int, float)) for item in value):
            return f"({value[0]:g}, {value[1]:g})"
        return ", ".join(str(item) for item in value)
    return str(value)


def _value(field: Any) -> str:
    return _text(getattr(field, "value", None))


def _status_colour(status: str) -> Any:
    if status in ("FACT", "DERIVED"):
        return GREEN
    if status == "INFERENCE":
        return AMBER
    if status == "CONFLICTED":
        return RED
    return RED


def _wrap(
    c: canvas.Canvas, text: str, x: float, y: float, max_width: float,
    *, leading: float = 9.5, font: str = "Helvetica", size: float = 7,
    color: Any = DARK,
) -> float:
    c.setFillColor(color)
    c.setFont(font, size)
    line = ""
    for word in str(text).split():
        candidate = f"{line} {word}".strip()
        if c.stringWidth(candidate, font, size) <= max_width:
            line = candidate
        else:
            if line:
                c.drawString(x, y, line)
                y -= leading
            line = word
    if line:
        c.drawString(x, y, line)
        y -= leading
    return y


def _section(c: canvas.Canvas, x: float, y: float, title: str, width: float) -> float:
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(x, y, title.upper())
    c.setStrokeColor(RULE)
    c.setLineWidth(0.6)
    c.line(x, y - 3, x + width, y - 3)
    return y - 13


def _kv(
    c: canvas.Canvas, x: float, y: float, label: str, value: str,
    width: float, *, status: str | None = None, colour: Any = DARK,
) -> float:
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 6.8)
    c.drawString(x, y, label.upper())
    c.setFillColor(colour)
    c.setFont("Helvetica", 7.2)
    text = value if not status else f"{value}  [{status}]"
    c.drawString(x + 128, y, text[:118])
    return y - 10


def _page(c: canvas.Canvas, width: float, height: float, title: str) -> None:
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    c.rect(18, 18, width - 36, height - 36, fill=0, stroke=1)
    c.setFillColor(RED)
    c.rect(18, height - 62, width - 36, 44, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(width / 2, height - 48, BANNER)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 15.5)
    c.drawString(38, height - 86, title)


@dataclasses.dataclass(frozen=True)
class ComponentGeometrySheet:
    drawing_id: str
    drawing_number: str
    component_id: str
    path: str
    sha256: str
    byte_size: int
    geometry_status: str
    outline_complete: bool
    hole_count: int
    missing_fields: tuple[str, ...]
    conflicted_fields: tuple[str, ...]
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "COMPONENT_GEOMETRY_RECONSTRUCTION",
            "component_id": self.component_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "geometry_status": self.geometry_status,
            "outline_complete": self.outline_complete,
            "hole_count": self.hole_count,
            "missing_fields": list(self.missing_fields),
            "conflicted_fields": list(self.conflicted_fields),
            "banner": self.banner,
            "not_for_fabrication": True,
        }


@dataclasses.dataclass(frozen=True)
class ConnectionGeometrySheet:
    drawing_id: str
    drawing_number: str
    connection_id: str
    path: str
    sha256: str
    byte_size: int
    geometry_status: str
    part_ids: tuple[str, ...]
    fastener_group_count: int
    missing_fields: tuple[str, ...]
    conflicted_fields: tuple[str, ...]
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "CONNECTION_GEOMETRY_RECONSTRUCTION",
            "connection_id": self.connection_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "geometry_status": self.geometry_status,
            "part_ids": list(self.part_ids),
            "fastener_group_count": self.fastener_group_count,
            "missing_fields": list(self.missing_fields),
            "conflicted_fields": list(self.conflicted_fields),
            "banner": self.banner,
            "not_for_fabrication": True,
        }


# ======================================================================================
# Component sheet
# ======================================================================================
def _draw_plate_view(
    c: canvas.Canvas, component: Any, x0: float, y0: float,
    box_w: float, box_h: float,
) -> None:
    outline = component.outline
    c.setFillColor(LIGHT)
    c.rect(x0, y0, box_w, box_h, fill=1, stroke=0)
    c.setStrokeColor(RULE)
    c.rect(x0, y0, box_w, box_h, fill=0, stroke=1)
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(x0 + 6, y0 + box_h - 12, "PLAN VIEW — DRAWING-LOCAL mm")

    if not outline.complete:
        c.setStrokeColor(RED)
        c.setLineWidth(1.0)
        c.setDash(4, 3)
        inset = 26
        c.rect(
            x0 + inset, y0 + inset, box_w - inset * 2, box_h - inset * 2,
            fill=0, stroke=1)
        c.setDash()
        missing = ", ".join(field.field for field in (
            outline.length, outline.width, outline.thickness)
            if not field.established)
        c.setFillColor(RED)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(
            x0 + box_w / 2, y0 + box_h / 2 + 6,
            "OUTLINE NOT COMPLETE")
        c.setFont("Helvetica", 8)
        c.drawCentredString(
            x0 + box_w / 2, y0 + box_h / 2 - 10,
            f"Missing: {missing}")
        c.setFont("Helvetica", 7)
        c.drawCentredString(
            x0 + box_w / 2, y0 + box_h / 2 - 24,
            "No dimension is inferred to complete the outline.")
        return

    length = float(outline.length.value)
    width = float(outline.width.value)
    margin = 54
    scale = min((box_w - margin * 2) / length, (box_h - margin * 2) / width)
    draw_w, draw_h = length * scale, width * scale
    ox = x0 + (box_w - draw_w) / 2
    oy = y0 + (box_h - draw_h) / 2

    c.setStrokeColor(GREEN)
    c.setLineWidth(1.6)
    c.setFillColor(colors.white)
    c.rect(ox, oy, draw_w, draw_h, fill=1, stroke=1)
    c.setFillColor(GREEN)
    c.setFont("Helvetica", 7)
    c.drawCentredString(ox + draw_w / 2, oy - 16, f"LENGTH {length:g} mm")
    c.saveState()
    c.translate(ox - 18, oy + draw_h / 2)
    c.rotate(90)
    c.drawCentredString(0, 0, f"{width:g} mm")
    c.restoreState()
    c.setFont("Helvetica", 6.5)
    c.setFillColor(MID)
    c.drawString(ox, oy - 28, f"THK {outline.thickness.value:g} mm")

    for index, hole in enumerate(component.holes, start=1):
        if not hole.centre.established:
            continue
        hx, hy = hole.centre.value
        px = ox + float(hx) * scale
        py = oy + float(hy) * scale
        c.setStrokeColor(GREEN)
        c.setLineWidth(0.8)
        c.line(px - 5, py, px + 5, py)
        c.line(px, py - 5, px, py + 5)
        c.setFillColor(GREEN)
        c.setFont("Helvetica", 6.5)
        label = f"{hole.hole_id} {hole.kind.replace('_', ' ')}"
        c.drawString(px + 7, py + 3, label)
        if hole.sized:
            c.drawCircle(px, py, float(hole.diameter.value) * scale / 2, stroke=1)
        else:
            c.setFillColor(RED)
            c.setFont("Helvetica", 6)
            c.drawString(px + 7, py - 6, "Ø NOT ESTABLISHED")


def render_component_geometry_sheet(
    component: Any, connection_ids: Sequence[str], path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec component geometry — {component.component_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Component geometry reconstruction — NOT FOR FABRICATION")
    _page(c, width, height, "STEELSPEC COMPONENT GEOMETRY RECONSTRUCTION")

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"COMPONENT {component.component_id}  /  "
        f"SOURCE {component.source_component_id or 'NOT ESTABLISHED'}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(width - 38, height - 100, f"PACKAGE {package_id}")

    view_x, view_y = 38, 250
    view_w, view_h = 560, 360
    _draw_plate_view(c, component, view_x, view_y, view_w, view_h)

    # Legend
    legend_y = view_y - 22
    c.setFont("Helvetica-Bold", 7)
    c.setFillColor(DARK)
    c.drawString(view_x, legend_y, "LEGEND")
    items = (
        ("FACT / DERIVED", GREEN),
        ("INFERENCE", AMBER),
        ("MISSING / CONFLICTED", RED))
    lx = view_x + 70
    for label, colour in items:
        c.setStrokeColor(colour)
        c.setLineWidth(1.2)
        c.line(lx, legend_y + 2, lx + 18, legend_y + 2)
        c.setFillColor(colour)
        c.setFont("Helvetica", 6.5)
        c.drawString(lx + 22, legend_y, label)
        lx += 140

    right_x = 620
    right_w = width - right_x - 38
    y = height - 122
    y = _section(c, right_x, y, "Geometry status", right_w)
    for label, value, status in (
            ("Geometry status", component.geometry_status, None),
            ("Outline complete", "YES" if component.outline_complete else "NO",
             None),
            ("Hole pattern", "ESTABLISHED" if component.hole_pattern_established
             else "NOT ESTABLISHED", None),
            ("Hole diameters",
             "ESTABLISHED" if component.hole_diameters_established
             else "NOT ESTABLISHED", None),
            ("Cuts / slots / notches",
             "DETERMINED" if component.cuts_determined else "NOT ESTABLISHED",
             None),
            ("Orientation", _text(component.orientation.value),
             component.orientation.status),
            ("Coordinate frame", _text(component.coordinate_frame.value),
             component.coordinate_frame.status),
            ("Quantity", _text(component.grouping.value),
             component.grouping.status),
            ("Connections", ", ".join(connection_ids) or "NONE", None)):
        y = _kv(
            c, right_x, y, label, _text(value), right_w,
            status=status,
            colour=RED if str(value).startswith("NOT") else DARK)

    y = _section(c, right_x, y - 4, "Established geometry", right_w)
    established = list(component.established_fields)
    if not established:
        y = _wrap(
            c, "No geometry field is established from admitted evidence.",
            right_x + 2, y, right_w - 4, size=7, color=RED)
    for field in established[:18]:
        source = field.source.citation if field.source else "NO SOURCE"
        y = _kv(
            c, right_x, y, field.field,
            f"{_value(field)}{' ' + field.unit if field.unit and field.value is not None else ''}",
            right_w, status=field.status,
            colour=_status_colour(field.status))
        y = _wrap(
            c, f"   source: {source}", right_x + 2, y - 1, right_w - 4,
            size=6.2, color=MID)
        if field.calculation:
            y = _wrap(
                c, f"   calc: {field.calculation}", right_x + 2, y - 1,
                right_w - 4, size=6.2, color=MID)

    y = _section(c, right_x, y - 4, "Missing manufacturing information", right_w)
    missing = [field.field for field in component.missing_fields]
    missing.extend(
        item for item in component.manufacturing_missing
        if item not in missing)
    y = _wrap(
        c, ", ".join(missing) or "NONE", right_x + 2, y, right_w - 4,
        size=7, color=RED)

    y = _section(c, right_x, y - 4, "Conflicted information", right_w)
    conflicts = [field.field for field in component.conflicted_fields]
    conflicts.extend(
        field.field for field in component.fastener_conflicted_fields)
    y = _wrap(
        c, ", ".join(conflicts) or "NONE", right_x + 2, y, right_w - 4,
        size=7, color=RED if conflicts else DARK)

    y = _section(c, right_x, y - 4, "Engineering approval", right_w)
    y = _wrap(
        c,
        "ENGINEERING_APPROVAL_REQUIRED — no structured engineering approval "
        "exists for this component. A reconstructed design geometry is not an "
        "approved fabrication geometry.",
        right_x + 2, y, right_w - 4, size=7, color=RED)

    y = min(y, view_y - 46)
    y = _section(c, 38, y - 6, "Qualification", width - 76)
    _wrap(
        c,
        "Geometry is reconstructed only from admitted architectural and "
        "structural design evidence. ESTABLISHED fields are printed or derived "
        "from printed dimensions; DERIVED fields record their calculation. "
        "Missing dimensions, hole diameters, grades, weld requirements and "
        "quantities are NOT inferred. This sheet is NOT FOR FABRICATION and "
        "confers no engineering approval or release authority.",
        40, y, width - 80, size=7.2)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out


# ======================================================================================
# Connection sheet
# ======================================================================================
def _draw_associated_outlines(
    c: canvas.Canvas, plates: Sequence[Any], x0: float, y0: float,
    box_w: float, box_h: float,
) -> None:
    c.setStrokeColor(RULE)
    c.rect(x0, y0, box_w, box_h, fill=0, stroke=1)
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(x0 + 6, y0 + box_h - 12, "ASSOCIATED COMPONENT OUTLINES")
    if not plates:
        c.setFillColor(RED)
        c.setFont("Helvetica", 8)
        c.drawString(x0 + 10, y0 + box_h / 2, "NO ADMITTED COMPONENT GEOMETRY")
        return
    cell_w = box_w / max(1, len(plates))
    for index, plate in enumerate(plates):
        cx = x0 + index * cell_w
        c.setStrokeColor(RULE)
        c.line(cx, y0 + 16, cx, y0 + box_h - 22)
        c.setFillColor(DARK)
        c.setFont("Helvetica-Bold", 6.8)
        c.drawString(cx + 6, y0 + box_h - 26, plate.component_id)
        c.setFont("Helvetica", 6.2)
        c.setFillColor(
            GREEN if plate.outline_complete else RED)
        c.drawString(cx + 6, y0 + box_h - 36, plate.geometry_status)
        if not plate.outline_complete:
            c.setFont("Helvetica", 6.2)
            c.setFillColor(RED)
            c.drawString(cx + 6, y0 + box_h - 46, "OUTLINE NOT COMPLETE")
            continue
        length = float(plate.outline.length.value)
        width = float(plate.outline.width.value)
        avail_w = cell_w - 24
        avail_h = box_h - 76
        scale = min(avail_w / length, avail_h / width)
        draw_w, draw_h = length * scale, width * scale
        ox = cx + (cell_w - draw_w) / 2
        oy = y0 + 24
        c.setStrokeColor(GREEN)
        c.setFillColor(colors.white)
        c.rect(ox, oy, draw_w, draw_h, fill=1, stroke=1)
        for hole in plate.holes:
            if not hole.centre.established:
                continue
            hx, hy = hole.centre.value
            px, py = ox + float(hx) * scale, oy + float(hy) * scale
            c.setStrokeColor(GREEN)
            c.line(px - 3, py, px + 3, py)
            c.line(px, py - 3, px, py + 3)
        c.setFillColor(MID)
        c.setFont("Helvetica", 5.8)
        c.drawString(
            cx + 6, y0 + 8,
            f"{length:g} x {width:g} x {plate.outline.thickness.value:g} mm")


def render_connection_geometry_sheet(
    connection: Any, path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec connection geometry — {connection.connection_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Connection geometry reconstruction — NOT FOR FABRICATION")
    _page(c, width, height, "STEELSPEC CONNECTION GEOMETRY RECONSTRUCTION")

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"CONNECTION {connection.connection_id}  /  "
        f"DETAIL {_text(connection.detail_reference.value)}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(width - 38, height - 100, f"PACKAGE {package_id}")

    left_x, left_w = 38, 560
    right_x, right_w = 620, width - 620 - 38
    y_left = height - 122
    y_right = height - 122

    y_left = _section(c, left_x, y_left, "Connection status", left_w)
    for label, value, status in (
            ("Connection id", connection.connection_id, None),
            ("Geometry status", connection.geometry_status, None),
            ("Connection type", _text(connection.connection_type.value),
             connection.connection_type.status),
            ("Detail reference", _text(connection.detail_reference.value),
             connection.detail_reference.status),
            ("Member association", _text(connection.member_association.value),
             connection.member_association.status),
            ("Interfaces", f"{len(connection.interfaces)}; established="
             f"{connection.interfaces_established}", None),
            ("Source", connection.source.citation, None)):
        y_left = _kv(
            c, left_x, y_left, label, _text(value), left_w, status=status,
            colour=RED if str(value).startswith("NOT") else DARK)

    y_left = _section(c, left_x, y_left - 4, "Component interfaces", left_w)
    headers = ("INTERFACE", "MEMBER SIDE", "COMPONENT SIDE", "FACE / ORIENTATION")
    c.setFont("Helvetica-Bold", 6.5)
    c.setFillColor(MID)
    for x_off, label in zip((0, 130, 230, 360), headers):
        c.drawString(left_x + x_off, y_left, label)
    y_left -= 10
    for interface in connection.interfaces[:8]:
        c.setFillColor(DARK)
        c.setFont("Helvetica", 6.5)
        c.drawString(left_x, y_left, interface.interface_id[:28])
        c.setFillColor(RED)
        c.drawString(
            left_x + 130, y_left,
            f"{_text(interface.member_side.value)} [{interface.member_side.status}]"[:48])
        c.setFillColor(GREEN if interface.component_side.established else RED)
        c.drawString(
            left_x + 230, y_left,
            f"{_text(interface.component_side.value)} [{interface.component_side.status}]"[:52])
        c.setFillColor(RED)
        c.drawString(
            left_x + 360, y_left,
            f"{interface.face.status} / {interface.orientation.status}"[:40])
        y_left -= 10

    y_right = _section(c, right_x, y_right, "Fastener groups", right_w)
    if not connection.fastener_groups:
        y_right = _wrap(
            c,
            "No fastener group is printed. Absence of a bolt callout is not a "
            "no-bolt instruction.",
            right_x + 2, y_right, right_w - 4, size=7, color=RED)
    for group in connection.fastener_groups:
        y_right = _wrap(
            c,
            f"{group.group_id} — {group.fastener_kind}",
            right_x + 2, y_right, right_w - 4, size=7.2,
            font="Helvetica-Bold", color=DARK)
        for label, value, status in (
                ("Nominal size", _text(group.nominal_size.value),
                 group.nominal_size.status),
                ("Quantity", _text(group.quantity.value), group.quantity.status),
                ("Grade", _text(group.grade.value), group.grade.status),
                ("Hole diameter", _text(group.hole_diameter.value),
                 group.hole_diameter.status),
                ("Positions", str(len(group.hole_centres)),
                 "ESTABLISHED" if group.positions_established
                 else "NOT ESTABLISHED")):
            y_right = _kv(
                c, right_x, y_right, label, value, right_w, status=status,
                colour=RED if str(value).startswith("NOT") else _status_colour(status))
        y_right -= 3

    y_right = _section(c, right_x, y_right - 2, "Weld call-outs", right_w)
    if not connection.welds:
        y_right = _wrap(
            c,
            "No weld call-out is printed. Absence of a weld callout is NOT a "
            "no-weld instruction and does not establish a welded or unwelded "
            "condition.",
            right_x + 2, y_right, right_w - 4, size=7, color=RED)
    for weld in connection.welds:
        y_right = _wrap(
            c,
            f"{weld.weld_id} — {weld.association}"
            + (f" ({weld.part_id})" if weld.part_id else ""),
            right_x + 2, y_right, right_w - 4, size=7,
            font="Helvetica-Bold", color=DARK)
        for label, field in (
                ("Type", weld.weld_type), ("Size", weld.weld_size),
                ("Extent", weld.weld_extent)):
            y_right = _kv(
                c, right_x, y_right, label,
                _text(field.value) + (f" {field.unit}" if field.unit and field.value is not None else ""),
                right_w, status=field.status,
                colour=_status_colour(field.status))

    y_left = _section(c, left_x, y_left - 4, "Associated component geometry", left_w)
    for plate in connection.plate_geometries:
        y_left = _kv(
            c, left_x, y_left, plate.component_id,
            f"{plate.geometry_status}; outline complete="
            f"{'YES' if plate.outline_complete else 'NO'}",
            left_w, colour=GREEN if plate.outline_complete else RED)

    y_left = _section(c, left_x, y_left - 4, "Why this connection is not fabrication-ready", left_w)
    reasons = []
    if not connection.interfaces_established:
        reasons.append("member-side identity, interface face or orientation not established")
    if not connection.fasteners_complete:
        reasons.append("fastener hole diameter and/or positions not established")
    if not connection.welds_determined:
        reasons.append("weld requirement or extent not established")
    if not connection.plates_complete:
        reasons.append("associated plate outline not complete")
    if connection.conflicted_fields:
        reasons.append("conflicted field(s): " + ", ".join(
            field.field for field in connection.conflicted_fields))
    y_left = _wrap(
        c, "; ".join(reasons) or "unknown",
        left_x + 2, y_left, left_w - 4, size=7, color=RED)

    _draw_associated_outlines(
        c, connection.plate_geometries, 38, 46, 560, 170)

    y = _section(c, right_x, 220, "Qualification", right_w)
    _wrap(
        c,
        "Connection geometry records only explicitly established relationships. "
        "A detail reference, visual proximity, member schedule adjacency or a "
        "fastener designation never completes a connection. This sheet is NOT "
        "FOR FABRICATION and confers no engineering approval.",
        right_x + 2, y, right_w - 4, size=7.2)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out
