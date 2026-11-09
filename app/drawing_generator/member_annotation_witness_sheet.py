"""A3 member annotation and dimension-witness review sheets.

These sheets display the M33 extracted annotations, witness evidence, cross-drawing conflicts
and the retained M32 field statuses for one member.  They are review aids, never fabrication
drawings.  No member length, position, elevation, orientation or quantity is invented.
"""
from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.drawing_generator.member_spatial_association_sheet import (
    BANNER,
    DARK,
    MID,
    RED,
    RULE,
)

__all__ = [
    "BANNER",
    "MemberAnnotationWitnessSheet",
    "render_member_annotation_witness_sheet",
]


@dataclasses.dataclass(frozen=True)
class MemberAnnotationWitnessSheet:
    drawing_id: str
    drawing_number: str
    member_id: str
    source_mark: str
    path: str
    sha256: str
    byte_size: int
    annotation_count: int
    conflict_count: int
    explicit_grid_statement_count: int
    member_assigned_chain_count: int
    length_status: str
    grid_status: str
    fabrication_orientation_status: str
    quantity_status: str
    unresolved_fields: tuple[str, ...]
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "MEMBER_ANNOTATION_WITNESS_REVIEW",
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "annotation_count": self.annotation_count,
            "conflict_count": self.conflict_count,
            "explicit_grid_statement_count": self.explicit_grid_statement_count,
            "member_assigned_chain_count": self.member_assigned_chain_count,
            "length_status": self.length_status,
            "grid_status": self.grid_status,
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
    if isinstance(value, dict):
        return ", ".join(f"{key}={item}" for key, item in value.items())
    return str(value)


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
    status: str | None, width: float, *, color: Any = DARK,
) -> float:
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(x, y, label.upper())
    c.setFillColor(color)
    c.setFont("Helvetica", 7.5)
    c.drawString(x + 115, y, (value if not status else f"{value}  [{status}]")[:110])
    return y - 10


def render_member_annotation_witness_sheet(
    association: Any, annotations: list[Any], conflicts: list[Any],
    chain_summary: dict[str, Any], path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(
        f"SteelSpec member annotation/witness — "
        f"{association.get('source_mark')}")
    c.setAuthor("SteelSpec")
    c.setSubject("Member annotation and dimension-witness review — NOT FOR FABRICATION")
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
    c.drawString(38, height - 86, "STEELSPEC MEMBER ANNOTATION & WITNESS SHEET")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"MEMBER {association.get('source_mark')}  /  "
        f"{association.get('member_id')}")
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
            ("SteelSpec member", association.get("member_id"), "ADMITTED"),
            ("Source mark", association.get("source_mark"), "ADMITTED"),
            ("Section", association.get("section"), "FACT" if association.get("section") else "NOT_ESTABLISHED"),
            ("Member type", association.get("member_type"), "FACT" if association.get("member_type") else "NOT_ESTABLISHED")):
        y_left = _kv(c, left_x, y_left, label, _text(value), status, col_w)

    y_left = _section(c, left_x, y_left - 4, "Retained M32 geometry status", col_w)
    m32 = association.get("m33") or {}
    for label, status, value in (
            ("Length", m32.get("length_status"), m32.get("length_mm")),
            ("Grid association", m32.get("grid_association_status"),
             m32.get("grid_reference")),
            ("Start position", m32.get("start_position_status"), None),
            ("End position", m32.get("end_position_status"), None),
            ("Floor-level context", m32.get("floor_level_context_status"),
             m32.get("floor_level_context")),
            ("Member top level", m32.get("member_top_level_status"), None),
            ("Member bottom level", m32.get("member_bottom_level_status"), None),
            ("Member centreline", m32.get("member_centreline_elevation_status"), None),
            ("Fabrication orientation", m32.get("fabrication_orientation_status"), None),
            ("Quantity", m32.get("quantity_status"), None),
            ("Detail reference", m32.get("detail_reference_status"),
             m32.get("detail_reference"))):
        y_left = _kv(
            c, left_x, y_left, label, _text(value),
            str(status) if status else None, col_w,
            color=RED if status in ("NOT_ESTABLISHED", "CONFLICTED") else DARK)

    y_right = _section(c, right_x, y_right, "M33 extracted annotations", right_w)
    if annotations:
        for item in annotations[:24]:
            y_right = _wrap(
                c,
                f"[{item.get('kind')}] {item.get('text')} "
                f"({item.get('classification')}; {item.get('confidence')}) — "
                f"{(item.get('source') or {}).get('citation') or 'no citation'}",
                right_x + 2, y_right, right_w - 4, size=6.5,
                color=RED if item.get("classification") == "CONFLICTED" else DARK)
    else:
        y_right = _wrap(
            c, "No M33 annotation is associated with this member.",
            right_x + 2, y_right, right_w - 4, size=7, color=RED)

    y_right = _section(
        c, right_x, y_right - 4, "Member-to-grid and dimension witness", right_w)
    statements = m32.get("explicit_member_to_grid_statements") or []
    chains = m32.get("member_assigned_dimension_chains") or []
    y_right = _kv(
        c, right_x, y_right, "Explicit member-to-grid statements",
        str(len(statements)), "FACT" if statements else "NOT_ESTABLISHED", right_w,
        color=DARK if statements else RED)
    y_right = _kv(
        c, right_x, y_right, "Member-assigned dimension chains",
        str(len(chains)), "DERIVED" if chains else "NOT_ESTABLISHED", right_w,
        color=DARK if chains else RED)
    y_right = _kv(
        c, right_x, y_right, "Plan-level chain",
        f"{chain_summary.get('grid_count')} grids / "
        f"{chain_summary.get('segment_count')} segments / "
        f"{chain_summary.get('total_mm')} mm",
        "FACT" if chain_summary.get("complete") else "UNRESOLVED", right_w)
    y_right = _wrap(
        c,
        "The plan-level chain is grid arithmetic, not a member length. It is "
        "retained as context and is never assigned to this member.",
        right_x + 4, y_right, right_w - 8, size=6.5, color=MID)

    y_right = _section(c, right_x, y_right - 4, "Cross-drawing conflicts", right_w)
    if conflicts:
        for conflict in conflicts:
            y_right = _wrap(
                c,
                f"{conflict.get('field')}: {conflict.get('statement')}",
                right_x + 2, y_right, right_w - 4, size=6.5, color=RED)
            for value in conflict.get("values") or ():
                y_right = _wrap(
                    c, f"  value {value.get('value')}",
                    right_x + 6, y_right, right_w - 8, size=6.5, color=MID)
    else:
        y_right = _wrap(
            c, "No cross-drawing conflict is recorded for this member.",
            right_x + 2, y_right, right_w - 4, size=7, color=DARK)

    y = min(y_left, y_right) - 6
    y = _section(c, left_x, y, "Unresolved fields", width - 76)
    y = _wrap(
        c, ", ".join(association.get("m33", {}).get("unresolved_fields") or ())
        or "NONE", left_x + 2, y, width - 80, size=7.5,
        color=RED if association.get("m33", {}).get("unresolved_fields") else DARK)
    y = _section(c, left_x, y - 4, "Assessment", width - 76)
    y = _wrap(
        c,
        "Annotation and witness extraction only. No member length, start/end, "
        "member elevation, fabrication orientation or quantity is established by "
        "M33 unless an explicit member-to-grid statement or a complete "
        "member-assigned dimension chain is printed. This sheet is NOT FOR "
        "FABRICATION.",
        left_x + 2, y, width - 80, size=7.5)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out
