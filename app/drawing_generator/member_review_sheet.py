"""A3 member evidence review sheets.

These sheets are review aids, never fabrication drawings. They expose every known field,
every missing field and every blocker for one member. No length, quantity, grade, position,
orientation, connection association or approval is invented.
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


@dataclasses.dataclass(frozen=True)
class MemberReviewSheet:
    drawing_id: str
    drawing_number: str
    member_id: str
    source_mark: str
    path: str
    sha256: str
    byte_size: int
    citations: tuple[str, ...]
    profile_status: str
    unresolved_fields: tuple[str, ...]
    fabrication_blockers: tuple[str, ...]
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "MEMBER_REVIEW",
            "member_id": self.member_id,
            "source_mark": self.source_mark,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "citations": list(self.citations),
            "profile_status": self.profile_status,
            "unresolved_fields": list(self.unresolved_fields),
            "fabrication_blockers": list(self.fabrication_blockers),
            "banner": self.banner,
        }


def _text(value: Any) -> str:
    if value is None:
        return "NOT ESTABLISHED"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) if value else "NOT ESTABLISHED"
    return str(value)


def _wrap(
    c: canvas.Canvas, text: str, x: float, y: float, max_width: float,
    *, leading: float = 11, font: str = "Helvetica", size: float = 8,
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
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, title.upper())
    c.setStrokeColor(RULE)
    c.setLineWidth(0.6)
    c.line(x, y - 3, x + width, y - 3)
    return y - 15


def _kv(
    c: canvas.Canvas, x: float, y: float, label: str, value: str,
    status: str | None, width: float, *, color: Any = DARK,
) -> float:
    c.setFillColor(MID)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(x, y, label.upper())
    c.setFillColor(color)
    c.setFont("Helvetica", 8)
    value_text = value
    if status:
        value_text = f"{value}  [{status}]"
    c.drawString(x + 135, y, value_text[:100])
    return y - 12


def _profile(
    c: canvas.Canvas, x: float, y: float, member: Any, width: float,
) -> float:
    profile = member.section_profile
    complete = bool(member.section_profile_complete) and bool(profile)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, "SECTION PROFILE")
    c.setStrokeColor(RULE)
    c.line(x, y - 3, x + width, y - 3)
    y -= 16
    if not complete:
        c.setStrokeColor(RED)
        c.setDash(4, 3)
        c.rect(x, y - 105, width, 105, fill=0, stroke=1)
        c.setDash()
        c.setFillColor(RED)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 15, y - 30, "PROFILE GEOMETRY NOT ESTABLISHED")
        c.setFillColor(MID)
        c.setFont("Helvetica", 8)
        evidence = (member.member_field_evidence or {}).get(
            "section_profile") or {}
        blockers = evidence.get("blockers") or ()
        yy = y - 48
        if blockers:
            yy = _wrap(
                c, "Missing: " + "; ".join(str(item) for item in blockers),
                x + 15, yy, width - 30, size=7.5, color=MID)
        else:
            yy = _wrap(
                c, "No complete profile is printed or derivable from the admitted "
                "design evidence. No catalogue assumption is substituted.",
                x + 15, yy, width - 30, size=7.5, color=MID)
        return y - 115

    shape = str(profile.get("shape") or "").upper()
    c.setFillColor(LIGHT)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    box_x, box_y, box_w, box_h = x + 20, y - 115, width - 40, 100
    c.rect(box_x, box_y, box_w, box_h, fill=1, stroke=1)
    cx, cy = box_x + box_w / 2, box_y + box_h / 2
    if shape == "TUBE":
        depth = 80
        width_px = 70
        wall = 10
        c.rect(cx - width_px / 2, cy - depth / 2, width_px, depth, fill=0)
        c.rect(cx - width_px / 2 + wall, cy - depth / 2 + wall,
               width_px - 2 * wall, depth - 2 * wall, fill=0)
    elif shape == "CHANNEL":
        c.line(cx - 35, cy - 40, cx - 35, cy + 40)
        c.line(cx - 35, cy + 40, cx + 35, cy + 40)
        c.line(cx - 35, cy - 40, cx + 35, cy - 40)
        c.line(cx + 35, cy + 40, cx + 35, cy + 25)
        c.line(cx + 35, cy - 40, cx + 35, cy - 25)
        c.line(cx - 35, cy, cx + 35, cy)
    elif shape == "I":
        c.line(cx - 35, cy + 40, cx + 35, cy + 40)
        c.line(cx - 35, cy - 40, cx + 35, cy - 40)
        c.line(cx, cy - 40, cx, cy + 40)
        c.line(cx - 35, cy + 40, cx - 35, cy + 28)
        c.line(cx + 35, cy + 40, cx + 35, cy + 28)
        c.line(cx - 35, cy - 40, cx - 35, cy - 28)
        c.line(cx + 35, cy - 40, cx + 35, cy - 28)
    elif shape == "ANGLE":
        c.line(cx - 35, cy - 40, cx - 35, cy + 40)
        c.line(cx - 35, cy - 40, cx + 35, cy - 40)
        c.line(cx - 35, cy + 40, cx - 20, cy + 40)
        c.line(cx + 35, cy - 40, cx + 35, cy - 25)
    else:
        c.rect(cx - 40, cy - 30, 80, 60, fill=0)
    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(box_x + 5, box_y + 4, "SCHEMATIC SECTION — NOT TO SCALE")
    c.setFillColor(DARK)
    c.setFont("Helvetica", 8)
    parts = []
    for key, label in (
            ("depth", "DEPTH"), ("width", "WIDTH"),
            ("flange_thickness", "FLANGE"), ("web_thickness", "WEB"),
            ("wall_thickness", "WALL"), ("thickness", "THICK")):
        if profile.get(key) is not None:
            parts.append(f"{label} {profile[key]:g} mm")
    y = _wrap(c, " / ".join(parts), x, box_y - 14, width, size=8)
    basis = profile.get("_basis")
    if basis:
        y = _wrap(c, str(basis), x, y, width, size=7, color=MID)
    return y - 4


def _evidence_rows(member: Any, package: Any) -> list[tuple[str, str, str | None]]:
    evidence = member.member_field_evidence or {}
    rows: list[tuple[str, str, str | None]] = [
        ("SteelSpec identity", member.member_id, "ADMITTED_IDENTITY"),
        ("Design mark", member.source_mark, "PRINTED"),
        ("Section designation", _text(member.section),
         (evidence.get("section") or {}).get("status")),
        ("Section profile",
         "COMPLETE" if member.section_profile_complete else
         "PARTIAL" if member.section_profile else "NOT ESTABLISHED",
         (evidence.get("section_profile") or {}).get("status")),
        ("Member length", _text(member.length_mm),
         (evidence.get("length") or {}).get("status")),
        ("Physical quantity", _text(member.quantity),
         (evidence.get("quantity") or {}).get("status")),
        ("Material grade", _text(member.grade),
         (evidence.get("grade") or {}).get("status")),
        ("Grid assignment", _text(member.grid_reference),
         (evidence.get("grid") or {}).get("status")),
        ("Level assignment", _text(member.level),
         (evidence.get("level") or {}).get("status")),
        ("Start / end position", "NOT ESTABLISHED",
         (evidence.get("start_end") or {}).get("status")),
        ("Fabrication orientation", _text(member.orientation),
         (evidence.get("orientation") or {}).get("status")),
    ]
    applicable = [
        connection.connection_id for connection in package.connections
        if member.source_mark in connection.connects_members]
    rows.append((
        "Applicable connections",
        ", ".join(applicable) if applicable else "NOT ESTABLISHED",
        "OBSERVED" if applicable else "NOT_ESTABLISHED"))
    rows.append((
        "Engineering approval", "ENGINEERING APPROVAL REQUIRED",
        "ENGINEERING_APPROVAL_REQUIRED"))
    return rows


def _observations(member: Any) -> list[str]:
    lines: list[str] = []
    cells = (member.spatial_evidence or {}).get("cells") or {}
    for key, label in (
            ("grid", "GRID OBSERVATION"),
            ("level", "LEVEL OBSERVATION"),
            ("orientation", "GRAPHICAL DIRECTION"),
            ("plan_location", "PLAN LOCATION")):
        cell = cells.get(key) or {}
        value = cell.get("value")
        if value is None:
            continue
        lines.append(
            f"{label}: {_text(value)} [{cell.get('status')}] — OBSERVATION ONLY, "
            "NOT A MEMBER ASSIGNMENT")
    return lines


def _appearances(member: Any) -> list[str]:
    lines: list[str] = []
    for item in (member.occurrence_evidence or {}).get("occurrences") or ():
        lines.append(
            f"{item.get('kind')}: {item.get('source_drawing') or item.get('drawing_number')}"
            f" p.{item.get('page_number')} — {item.get('level_context') or 'LEVEL NOT STATED'}")
    return lines


def _connection_lines(member: Any, package: Any) -> list[str]:
    lines: list[str] = []
    for connection in package.connections:
        if member.source_mark not in connection.connects_members:
            continue
        association = connection.member_association_evidence or {}
        lines.append(
            f"{connection.connection_id} / {connection.detail_reference or '—'} / "
            f"{connection.connection_type or 'TYPE NOT STATED'} — "
            f"{association.get('status') or 'NOT_ESTABLISHED'} "
            f"({association.get('classification') or 'UNRESOLVED'})")
    return lines


def _grouping_lines(member: Any) -> list[str]:
    lines: list[str] = []
    for item in member.design_grouping or ():
        lines.append(
            f"{item.get('kind')}: {item.get('reference') or '—'} — "
            f"{item.get('status') or 'UNRESOLVED'}")
    return lines


def render_member_review_sheet(
    member: Any, path: str | Path, *, package: Any,
    issue_date: datetime.date, drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec member evidence review — {member.member_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Member evidence review sheet — NOT FOR FABRICATION")
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    c.rect(18, 18, width - 36, height - 36, fill=0, stroke=1)

    # Banner
    c.setFillColor(RED)
    c.rect(18, height - 62, width - 36, 44, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(width / 2, height - 48, BANNER)

    # Header
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(38, height - 86, "STEELSPEC MEMBER EVIDENCE REVIEW SHEET")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(38, height - 106, f"MEMBER {member.source_mark}  /  {member.member_id}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(
        width - 38, height - 100,
        f"PACKAGE {getattr(package.identity, 'package_id', '')}")

    # Identity / citations
    y = height - 130
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, y, "SOURCE CITATIONS")
    c.setStrokeColor(RULE)
    c.line(38, y - 3, width - 38, y - 3)
    y -= 15
    for citation in list(member.citations)[:6]:
        y = _wrap(c, f"• {citation}", 42, y, width - 84, size=8, color=MID)
    if not member.citations:
        y = _wrap(c, "NO SOURCE CITATION", 42, y, width - 84, size=8, color=RED)

    # Left column: evidence
    left_x, col_w = 38, 600
    y_left = y - 8
    y_left = _section(c, left_x, y_left, "MEMBER EVIDENCE", col_w)
    for label, value, status in _evidence_rows(member, package):
        color = RED if value in ("NOT ESTABLISHED",) or status in (
            "NOT_ESTABLISHED", "NOT_STATED", "ENGINEERING_APPROVAL_REQUIRED") else DARK
        y_left = _kv(c, left_x, y_left, label, value, status, col_w, color=color)

    y_left = _section(c, left_x, y_left - 6, "SCHEDULE / PLAN / DETAIL APPEARANCES", col_w)
    appearances = _appearances(member)
    if appearances:
        for line in appearances[:9]:
            y_left = _wrap(c, f"• {line}", left_x + 4, y_left, col_w - 8, size=7.5, color=MID)
    else:
        y_left = _wrap(c, "NO OCCURRENCE EVIDENCE", left_x + 4, y_left, col_w - 8, size=8, color=RED)

    y_left = _section(c, left_x, y_left - 6, "CONNECTIONS (ASSOCIATION EVIDENCE)", col_w)
    connections = _connection_lines(member, package)
    if connections:
        for line in connections:
            y_left = _wrap(c, f"• {line}", left_x + 4, y_left, col_w - 8, size=7.5, color=MID)
    else:
        y_left = _wrap(c, "NO APPLICABLE CONNECTION ESTABLISHED", left_x + 4, y_left, col_w - 8, size=8, color=RED)

    # Right column
    right_x, right_w = 660, width - 660 - 38
    y_right = y - 8
    y_right = _profile(c, right_x, y_right, member, right_w)

    y_right = _section(c, right_x, y_right - 4, "OCCURRENCE / GRAPHICAL OBSERVATIONS", right_w)
    observations = _observations(member)
    if observations:
        for line in observations:
            y_right = _wrap(c, f"• {line}", right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    else:
        y_right = _wrap(c, "NO GRAPHICAL OBSERVATION RECORDED", right_x + 4, y_right, right_w - 8, size=8, color=MID)

    y_right = _section(c, right_x, y_right - 4, "KNOWN DESIGN GROUPING", right_w)
    grouping = _grouping_lines(member)
    if grouping:
        for line in grouping:
            y_right = _wrap(c, f"• {line}", right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    else:
        y_right = _wrap(c, "NO DESIGN GROUPING RECORDED", right_x + 4, y_right, right_w - 8, size=8, color=MID)

    # Bottom: unresolved fields and blockers
    bottom_y = 172
    c.setStrokeColor(RULE)
    c.line(38, bottom_y + 8, width - 38, bottom_y + 8)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, bottom_y, "UNRESOLVED MEMBER FIELDS")
    c.drawString(430, bottom_y, "WHY THIS IS NOT FABRICATION-READY")
    unresolved = list(member.unresolved_member_fields or member.missing_fields or ())
    y1 = bottom_y - 14
    if unresolved:
        y1 = _wrap(c, "; ".join(str(item) for item in unresolved), 42, y1, 360, size=8, color=RED)
    else:
        y1 = _wrap(c, "NONE", 42, y1, 360, size=8, color=MID)
    reasons = list((member.drawing_eligibility or {}).get("fabrication_reasons") or ())
    if not reasons:
        reasons = [f"missing {item}" for item in (member.missing_fields or ())]
    y2 = bottom_y - 14
    if reasons:
        y2 = _wrap(c, "; ".join(str(item) for item in reasons), 434, y2, width - 472, size=8, color=RED)
    else:
        y2 = _wrap(c, "NO FABRICATION BLOCKER RECORDED — STILL REVIEW ONLY", 434, y2, width - 472, size=8, color=RED)

    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawString(
        38, 34,
        "Review sheet only. It is not a fabrication drawing and conveys no engineering "
        "approval. No member length, quantity, grade, position, orientation, connection "
        "association, assembly membership or hole/bolt/weld detail is inferred.")
    c.drawRightString(width - 38, 34, "PAGE 1 OF 1")
    c.showPage()
    c.save()
    return out
