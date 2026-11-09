"""A3 member structural OCR and leader/witness review sheets.

These sheets display the M34 OCR words, geometry candidates and retained M31/M32/M33 field
statuses for one member.  They are review aids, never fabrication drawings.  OCR confidence is
not engineering certainty.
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
    "MemberStructuralOCRSheet",
    "render_member_structural_ocr_sheet",
]


@dataclasses.dataclass(frozen=True)
class MemberStructuralOCRSheet:
    drawing_id: str
    drawing_number: str
    member_id: str
    source_mark: str
    path: str
    sha256: str
    byte_size: int
    ocr_label_count: int
    section_pair_count: int
    detail_word_count: int
    level_word_count: int
    dimension_word_count: int
    leader_candidate_count: int
    explicit_m2g_count: int
    member_chain_count: int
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
            "drawing_class": "MEMBER_STRUCTURAL_OCR_REVIEW",
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "ocr_label_count": self.ocr_label_count,
            "section_pair_count": self.section_pair_count,
            "detail_word_count": self.detail_word_count,
            "level_word_count": self.level_word_count,
            "dimension_word_count": self.dimension_word_count,
            "leader_candidate_count": self.leader_candidate_count,
            "explicit_m2g_count": self.explicit_m2g_count,
            "member_chain_count": self.member_chain_count,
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
    c.drawString(x + 120, y, (value if not status else f"{value}  [{status}]")[:110])
    return y - 10


def render_member_structural_ocr_sheet(
    association: Any, geometry_summary: dict[str, Any],
    hard_stop: dict[str, Any], path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec member structural OCR — {association.get('source_mark')}")
    c.setAuthor("SteelSpec")
    c.setSubject("Member structural OCR/geometry review — NOT FOR FABRICATION")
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
    c.drawString(38, height - 86, "STEELSPEC MEMBER STRUCTURAL OCR & WITNESS SHEET")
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
            ("Section", association.get("section"),
             "FACT" if association.get("section") else "NOT_ESTABLISHED"),
            ("Member type", association.get("member_type"),
             "FACT" if association.get("member_type") else "NOT_ESTABLISHED")):
        y_left = _kv(c, left_x, y_left, label, _text(value), status, col_w)

    y_left = _section(c, left_x, y_left - 4, "Retained M31/M32/M33 status", col_w)
    retained = association.get("retained_statuses") or {}
    for label, key, value in (
            ("Length", "length_status", None),
            ("Grid association", "grid_association_status", None),
            ("Start position", "start_position_status", None),
            ("End position", "end_position_status", None),
            ("Fabrication orientation", "fabrication_orientation_status", None),
            ("Quantity", "quantity_status", None),
            ("Detail reference", "detail_reference_status", None)):
        status = retained.get(key, "NOT_ESTABLISHED")
        y_left = _kv(
            c, left_x, y_left, label, _text(value), status, col_w,
            color=RED if status in ("NOT_ESTABLISHED", "CONFLICTED") else DARK)

    y_right = _section(c, right_x, y_right, "OCR extraction", right_w)
    for label, value in (
            ("Member label words", len(association.get("ocr_label_words") or ())),
            ("Member/section pairs", len(association.get("section_pairs") or ())),
            ("Nearby detail words", len(association.get("detail_words") or ())),
            ("Nearby level words", len(association.get("level_words") or ())),
            ("Nearby dimension words", len(association.get("dimension_words") or ())),
            ("Nearby grid words", len(association.get("grid_words") or ()))):
        y_right = _kv(
            c, right_x, y_right, label, str(value), "OCR", right_w)
    for pair in (association.get("section_pairs") or ())[:5]:
        y_right = _wrap(
            c,
            f"PAIR {pair.get('member_mark')} {pair.get('section')} — "
            f"page {pair.get('page_number')} {pair.get('drawing_number')} "
            f"rev {pair.get('revision')}",
            right_x + 4, y_right, right_w - 8, size=6.5, color=MID)

    y_right = _section(c, right_x, y_right - 4, "Geometry association", right_w)
    for label, value in (
            ("Leader candidates", len(
                association.get("leader_candidates") or ())),
            ("Confirmed leaders", association.get("confirmed_leader_count")),
            ("Explicit member-to-grid", association.get("explicit_m2g_count")),
            ("Member dimension chains", association.get("member_chain_count")),
            ("Page segments", geometry_summary.get("segment_count")),
            ("Witness candidates", geometry_summary.get(
                "witness_candidate_count")),
            ("Unassociated linework", geometry_summary.get(
                "unassociated_count")),
            ("Grid bubbles", geometry_summary.get("grid_bubble_count")),
            ("Detail bubbles", geometry_summary.get("detail_bubble_count"))):
        y_right = _kv(
            c, right_x, y_right, label, _text(value), "GEOMETRY", right_w)

    y = min(y_left, y_right) - 6
    y = _section(c, left_x, y, "New member-specific evidence", width - 76)
    new_evidence = association.get("new_evidence") or {}
    for key, value in new_evidence.items():
        y = _wrap(
            c, f"{key.replace('_', ' ').title()}: {'YES' if value else 'NO'}",
            left_x + 2, y, width - 80, size=7,
            color=DARK if value else MID)
    y = _section(c, left_x, y - 4, "Hard-stop determination", width - 76)
    y = _wrap(
        c,
        ("HARD STOP: " if hard_stop.get("hard_stop_triggered") else "")
        + str(hard_stop.get("statement")),
        left_x + 2, y, width - 80, size=7.5,
        color=RED if hard_stop.get("hard_stop_triggered") else DARK)
    y = _section(c, left_x, y - 4, "Unresolved fields", width - 76)
    y = _wrap(
        c, ", ".join(association.get("unresolved_fields") or ()) or "NONE",
        left_x + 2, y, width - 80, size=7.5, color=RED)
    y = _section(c, left_x, y - 4, "Assessment", width - 76)
    y = _wrap(
        c,
        "OCR and geometry evidence only. OCR confidence is not engineering "
        "certainty. No member length, start/end, member elevation, fabrication "
        "orientation or quantity is established unless an explicit printed "
        "member-to-grid statement or a complete member-assigned dimension chain "
        "is found. This sheet is NOT FOR FABRICATION.",
        left_x + 2, y, width - 80, size=7.5)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out
