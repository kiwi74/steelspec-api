"""A3 member spatial-association review sheets.

These sheets display the M32 member geometry and spatial association evidence.  They are
review aids, never fabrication drawings.  Every field carries its M31 status, source and
limitation; no length, position, elevation, orientation or quantity is invented.
"""
from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

BANNER = "NOT FOR FABRICATION — ENGINEERING INFORMATION INCOMPLETE"
DARK = colors.HexColor("#1F2933")
MID = colors.HexColor("#52606D")
RED = colors.HexColor("#9B1C1C")
LIGHT = colors.HexColor("#F5F7FA")
RULE = colors.HexColor("#CBD2D9")

__all__ = [
    "BANNER",
    "MemberSpatialAssociationSheet",
    "render_member_spatial_association_sheet",
]


@dataclasses.dataclass(frozen=True)
class MemberSpatialAssociationSheet:
    drawing_id: str
    drawing_number: str
    member_id: str
    source_mark: str
    path: str
    sha256: str
    byte_size: int
    citations: tuple[str, ...]
    length_status: str
    grid_status: str
    start_status: str
    end_status: str
    fabrication_orientation_status: str
    quantity_status: str
    unresolved_fields: tuple[str, ...]
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "MEMBER_SPATIAL_ASSOCIATION_REVIEW",
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "citations": list(self.citations),
            "length_status": self.length_status,
            "grid_status": self.grid_status,
            "start_status": self.start_status,
            "end_status": self.end_status,
            "fabrication_orientation_status": self.fabrication_orientation_status,
            "quantity_status": self.quantity_status,
            "unresolved_fields": list(self.unresolved_fields),
            "banner": self.banner,
            "not_for_fabrication": True,
        }


def _text(value: Any) -> str:
    if value is None:
        return "NOT ESTABLISHED"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) if value else "NOT ESTABLISHED"
    return str(value)


def _wrap(
    c: canvas.Canvas, text: str, x: float, y: float, max_width: float,
    *, leading: float = 10, font: str = "Helvetica", size: float = 7.5,
    color: Any = DARK,
) -> float:
    c.setFillColor(color)
    c.setFont(font, size)
    words = str(text).split()
    line = ""
    for word in words:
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
    status: str | None, width: float, *, color: Any = DARK,
) -> float:
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(x, y, label.upper())
    c.setFillColor(color)
    c.setFont("Helvetica", 7.5)
    text = value if not status else f"{value}  [{status}]"
    c.drawString(x + 115, y, text[:105])
    return y - 10.5


def _field_rows(association: Any) -> list[tuple[str, str, str, Any]]:
    rows: list[tuple[str, str, str, Any]] = []
    for label, field in (
            ("Length", association.length),
            ("Grid association", association.grid_association),
            ("Start position", association.start_position),
            ("End position", association.end_position),
            ("Grid elevation", association.grid_elevation),
            ("Floor-level context", association.floor_level_context),
            ("Member top level", association.member_top_level),
            ("Member bottom level", association.member_bottom_level),
            ("Member centreline", association.member_centreline_elevation)):
        value = field.value
        if isinstance(value, dict):
            value = ", ".join(f"{k}={v}" for k, v in value.items() if v is not None)
        rows.append((label, _text(value), field.status, field))
    return rows


def render_member_spatial_association_sheet(
    association: Any, path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(
        f"SteelSpec member spatial association — {association.source_mark}")
    c.setAuthor("SteelSpec")
    c.setSubject("Member spatial-association review sheet — NOT FOR FABRICATION")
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
    c.setFont("Helvetica-Bold", 16)
    c.drawString(38, height - 86, "STEELSPEC MEMBER SPATIAL ASSOCIATION SHEET")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"MEMBER {association.source_mark}  /  {association.member_id}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(width - 38, height - 100, f"PACKAGE {package_id}")

    left_x, col_w = 38, 600
    right_x, right_w = 660, width - 660 - 38
    y_left = height - 128
    y_right = height - 128

    y_left = _section(c, left_x, y_left, "Member identity", col_w)
    for label, value, status in (
            ("SteelSpec member identity", association.member_id, "ADMITTED_IDENTITY"),
            ("Source mark", association.source_mark, "ADMITTED_IDENTITY"),
            ("Section", _text(association.section), association.section_status),
            ("Member type", _text(association.member_type),
             association.member_type_status),
            ("Section profile", _text(association.section_profile.status),
             association.section_profile.status),
            ("Detail reference", _text(association.detail_reference.value),
             association.detail_reference.status),
            ("Grade", _text(association.grade.value), association.grade.status)):
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if status in ("NOT_ESTABLISHED", "CONFLICTED") else DARK)

    y_left = _section(c, left_x, y_left - 4, "Geometry and position", col_w)
    for label, value, status, field in _field_rows(association):
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if status in ("NOT_ESTABLISHED", "CONFLICTED") else DARK)
        if getattr(field, "limitation", None):
            y_left = _wrap(
                c, field.limitation, left_x + 4, y_left, col_w - 8,
                size=6.5, color=MID)

    y_right = _section(c, right_x, y_right, "Grid association candidates", right_w)
    if association.grid_association.candidates:
        for index, candidate in enumerate(
                association.grid_association.candidates, start=1):
            y_right = _wrap(
                c,
                f"{index}. Band {candidate.get('grid_band') or 'NOT STATED'}; "
                f"adjacent {', '.join(candidate.get('adjacent_gridlines') or []) or '—'}; "
                f"direction {candidate.get('graphical_direction') or '—'}; "
                f"confidence {candidate.get('confidence') or '—'}.",
                right_x + 2, y_right, right_w - 4, size=7, color=DARK)
            for span in candidate.get("band_spans") or ():
                y_right = _wrap(
                    c,
                    f"   {span.get('from_grid')}-{span.get('to_grid')}: "
                    f"{span.get('statement')} "
                    f"{span.get('calculation') or 'no span derived'}",
                    right_x + 6, y_right, right_w - 8, size=6.5, color=MID)
            if candidate.get("note"):
                y_right = _wrap(
                    c, f"   {candidate['note']}", right_x + 6, y_right,
                    right_w - 8, size=6.5, color=MID)
    else:
        y_right = _wrap(
            c, "No grid-association candidate is recorded.",
            right_x + 2, y_right, right_w - 4, size=7, color=RED)
    if association.grid_association.limitation:
        y_right = _wrap(
            c, association.grid_association.limitation, right_x + 2, y_right,
            right_w - 4, size=6.5, color=MID)

    y_right = _section(
        c, right_x, y_right - 4, "Orientation and quantity", right_w)
    for label, field in (
            ("Graphical direction", association.graphical_direction),
            ("Fabrication orientation", association.fabrication_orientation),
            ("Quantity", association.quantity)):
        y_right = _kv(
            c, right_x, y_right, label, _text(field.value), field.status,
            right_w,
            color=RED if field.status in ("NOT_ESTABLISHED", "CONFLICTED") else DARK)
        if field.limitation:
            y_right = _wrap(
                c, field.limitation, right_x + 4, y_right, right_w - 8,
                size=6.5, color=MID)
    if association.quantity.candidates:
        for candidate in association.quantity.candidates:
            y_right = _wrap(
                c,
                f"Candidate occurrences: {candidate.get('candidate_physical_occurrences')} "
                f"(confirmed {candidate.get('confirmed_physical_occurrences')}); "
                f"{candidate.get('statement')}",
                right_x + 4, y_right, right_w - 8, size=6.5, color=MID)

    y = min(y_left, y_right) - 6
    y = _section(c, left_x, y, "Evidence citations", width - 76)
    citations = []
    for source in association.evidence:
        citation = source.get("citation") if isinstance(source, dict) else None
        if citation and citation not in citations:
            citations.append(citation)
    if not citations:
        citations.append("No source citation recorded.")
    for citation in citations[:12]:
        y = _wrap(c, f"• {citation}", left_x + 2, y, width - 80, size=7, color=MID)

    y = _section(c, left_x, y - 4, "Unresolved fields", width - 76)
    y = _wrap(
        c, ", ".join(association.unresolved_fields) or "NONE",
        left_x + 2, y, width - 80, size=7.5,
        color=RED if association.unresolved_fields else DARK)
    y = _section(c, left_x, y - 4, "Assessment", width - 76)
    y = _wrap(c, association.statement, left_x + 2, y, width - 80, size=7.5)
    y = _wrap(
        c,
        "Review sheet only. It is not a fabrication drawing and conveys no "
        "engineering approval. No length, position, elevation, orientation, "
        "quantity or member-to-grid assignment is inferred from drawing "
        "presentation or proximity.",
        left_x + 2, y - 2, width - 80, size=7, color=MID)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out
