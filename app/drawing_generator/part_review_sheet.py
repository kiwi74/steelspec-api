"""A3 part evidence review sheets.

These sheets are evidence displays, not fabrication drawings. Known dimensions, holes,
bolts, welds, material and associations are shown only where admitted; every absent field
is shown as NOT ESTABLISHED and every fabrication blocker is listed.
"""
from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.drawing_generator.member_review_sheet import (
    BANNER,
    DARK,
    LIGHT,
    MID,
    RED,
    RULE,
    _kv,
    _section,
    _wrap,
)

__all__ = ["PartReviewSheet", "render_part_review_sheet"]


@dataclasses.dataclass(frozen=True)
class PartReviewSheet:
    drawing_id: str
    drawing_number: str
    part_id: str
    source_component_id: str
    path: str
    sha256: str
    byte_size: int
    citations: tuple[str, ...]
    geometry_status: str
    unresolved_fields: tuple[str, ...]
    fabrication_blockers: tuple[str, ...]
    conflicted_fields: tuple[str, ...] = ()
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "PART_REVIEW",
            "part_id": self.part_id,
            "source_component_id": self.source_component_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "citations": list(self.citations),
            "geometry_status": self.geometry_status,
            "unresolved_fields": list(self.unresolved_fields),
            "fabrication_blockers": list(self.fabrication_blockers),
            "banner": self.banner,
        }
        if self.conflicted_fields:
            mapping["conflicted_fields"] = list(self.conflicted_fields)
        return mapping


def _value(record: Any, name: str, fallback: Any = None) -> tuple[Any, str, Any]:
    evidence = getattr(record, name, None) if record is not None else None
    if evidence is not None and getattr(evidence, "stated", False):
        return evidence.value, evidence.classification, evidence.source
    return fallback, "NOT_ESTABLISHED", None


def _source_text(source: Any) -> str | None:
    if source is None:
        return None
    citation = getattr(source, "location", None) or getattr(
        source, "detail_reference", None)
    drawing = getattr(source, "drawing_number", None)
    revision = getattr(source, "revision", None)
    if drawing:
        return f"{drawing} rev {revision or '—'} — {citation or 'source address'}"
    return citation


def _geometry_status(part: Any) -> str:
    dims = (part.outline_length_mm, part.outline_width_mm,
            part.outline_thickness_mm)
    if all(value is not None for value in dims):
        return "COMPLETE"
    if any(value is not None for value in dims):
        return "PARTIAL"
    return "NOT_ESTABLISHED"


def _draw_outline(
    c: canvas.Canvas, x: float, y: float, part: Any, width: float,
) -> float:
    status = _geometry_status(part)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, "OUTLINE GEOMETRY")
    c.setStrokeColor(RULE)
    c.line(x, y - 3, x + width, y - 3)
    y -= 16
    if status != "COMPLETE":
        c.setStrokeColor(RED)
        c.setDash(4, 3)
        c.rect(x, y - 105, width, 105, fill=0, stroke=1)
        c.setDash()
        c.setFillColor(RED)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 15, y - 30, "OUTLINE GEOMETRY NOT ESTABLISHED")
        missing = []
        for label, value in (
                ("length", part.outline_length_mm),
                ("width", part.outline_width_mm),
                ("thickness", part.outline_thickness_mm)):
            if value is None:
                missing.append(label)
        _wrap(
            c, "Missing: " + ", ".join(missing) + ". No approximate or catalogue "
            "geometry is substituted.", x + 15, y - 50, width - 30, size=7.5,
            color=MID)
        return y - 115

    box_x, box_y, box_w, box_h = x + 20, y - 115, width - 40, 100
    c.setFillColor(LIGHT)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    c.rect(box_x, box_y, box_w, box_h, fill=1, stroke=1)
    # A simple rectangle schematic, never dimensionally scaled.
    rw = min(180.0, box_w - 80)
    rh = min(70.0, box_h - 45)
    cx, cy = box_x + box_w / 2, box_y + box_h / 2 - 5
    c.rect(cx - rw / 2, cy - rh / 2, rw, rh, fill=0, stroke=1)
    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(box_x + 5, box_y + box_h - 11,
                 "SCHEMATIC OUTLINE — NOT TO SCALE")
    c.setFillColor(DARK)
    c.setFont("Helvetica", 8)
    _wrap(
        c,
        f"LENGTH {part.outline_length_mm:g} mm / "
        f"WIDTH {part.outline_width_mm:g} mm / "
        f"THICKNESS {part.outline_thickness_mm:g} mm",
        box_x, box_y - 14, box_w, size=8)
    return box_y - 26


def _hole_rows(part: Any) -> list[tuple[str, str, str | None]]:
    record = getattr(part, "record", None)
    count, count_class, _ = _value(record, "hole_count", part.hole_count)
    diameter, diameter_class, _ = _value(
        record, "hole_diameter_mm", part.hole_diameter_mm)
    centres, centres_class, _ = _value(
        record, "hole_centres_mm", part.hole_centres_mm)
    return [
        ("Hole count", "NOT ESTABLISHED" if count is None else str(count),
         count_class),
        ("Hole diameter", "NOT ESTABLISHED" if diameter is None else str(diameter),
         diameter_class),
        ("Hole centres", "NOT ESTABLISHED" if centres is None else str(centres),
         centres_class),
        ("Slots", "NOT ESTABLISHED", "NOT_ESTABLISHED"),
    ]


def _bolt_rows(part: Any) -> list[tuple[str, str, str | None]]:
    record = getattr(part, "record", None)
    notes = " ".join(
        str(getattr(getattr(record, name, None), "note", "") or "")
        for name in ("bolt_quantity", "bolt_size", "bolt_grade")).upper()
    bolt_type = "coach screw" if "COACH SCREW" in notes else "NOT ESTABLISHED"
    rows = [
        ("Bolt type", bolt_type,
         "FACT" if bolt_type != "NOT ESTABLISHED" else "NOT_ESTABLISHED"),
        ("Bolt diameter", "NOT ESTABLISHED — M-designation is not a diameter",
         "NOT_ESTABLISHED"),
    ]
    conflicted = set(getattr(part, "conflicted_fields", ()) or ())
    for label, name, fallback in (
            ("Bolt quantity", "bolt_quantity", part.bolt_quantity),
            ("Bolt size", "bolt_size", part.bolt_size),
            ("Bolt grade", "bolt_grade", part.bolt_grade)):
        value, classification, _ = _value(record, name, fallback)
        if name in conflicted:
            rows.append((
                label,
                f"{value} — CONFLICTED: RECORDED, NOT SUPPORTED BY THE ORIGINAL DETAIL",
                "CONFLICTED"))
        else:
            rows.append((label, "NOT ESTABLISHED" if value is None else str(value),
                         classification))
    return rows


def _weld_rows(part: Any) -> list[tuple[str, str, str | None]]:
    weld = part.weld_evidence
    if not isinstance(weld, dict):
        return [("Weld requirement", "NO WELD CALL-OUT RECORDED — NOT NO_WELD",
                 "NOT_ESTABLISHED")]
    requirement = weld.get("requirement") or weld.get("verbatim") or ""
    status = weld.get("status") or "UNRESOLVED"
    return [("Weld requirement", requirement or "NOT ESTABLISHED", status)]


def _related_lines(part: Any, package: Any) -> tuple[list[str], list[str]]:
    connections: list[str] = []
    members: set[str] = set()
    for connection in package.connections:
        if part.part_id not in (connection.part_ids or ()):
            continue
        association = connection.member_association_evidence or {}
        marks = ", ".join(connection.connects_members or ()) or "NOT ESTABLISHED"
        connections.append(
            f"{connection.connection_id} / {connection.detail_reference or '—'} / "
            f"{connection.connection_type or 'TYPE NOT STATED'} — "
            f"members {marks} "
            f"[{association.get('status') or 'NOT_ESTABLISHED'}/"
            f"{association.get('classification') or 'UNRESOLVED'}]")
        members.update(connection.connects_members or ())
    return connections, sorted(members)


def render_part_review_sheet(
    part: Any, path: str | Path, *, package: Any,
    issue_date: datetime.date, drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec part evidence review — {part.part_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Part evidence review sheet — NOT FOR FABRICATION")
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

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(38, height - 86, "STEELSPEC PART EVIDENCE REVIEW SHEET")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"PART {part.source_component_id}  /  {part.part_id}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(
        width - 38, height - 100,
        f"PACKAGE {getattr(package.identity, 'package_id', '')}")

    # Citations
    y = height - 130
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, y, "SOURCE CITATIONS")
    c.setStrokeColor(RULE)
    c.line(38, y - 3, width - 38, y - 3)
    y -= 15
    citations = []
    if part.citation:
        citations.append(part.citation)
    for connection in package.connections:
        if part.part_id in (connection.part_ids or ()) and connection.citation:
            if connection.citation not in citations:
                citations.append(connection.citation)
    for citation in citations[:6]:
        y = _wrap(c, f"• {citation}", 42, y, width - 84, size=8, color=MID)
    if not citations:
        y = _wrap(c, "NO SOURCE CITATION", 42, y, width - 84, size=8, color=RED)

    left_x, col_w = 38, 600
    right_x, right_w = 660, width - 660 - 38
    y_left = y - 8
    y_right = y - 8

    # Identity and dimensions
    y_left = _section(c, left_x, y_left, "PART IDENTITY AND DIMENSIONS", col_w)
    identity_rows = [
        ("SteelSpec part identity", part.part_id, "ADMITTED_IDENTITY"),
        ("Component identity", part.source_component_id, "ADMITTED_IDENTITY"),
        ("Detail reference", part.detail_reference or "NOT ESTABLISHED",
         "PRINTED" if part.detail_reference else "NOT_ESTABLISHED"),
        ("Kind / plate type",
         f"{part.kind} / {part.plate_type or 'NOT ESTABLISHED'}", "FACT"),
    ]
    for label, value, status in identity_rows:
        y_left = _kv(c, left_x, y_left, label, value, status, col_w)
    record = getattr(part, "record", None)
    for label, name, fallback in (
            ("Length", "outline_length_mm", part.outline_length_mm),
            ("Width", "outline_width_mm", part.outline_width_mm),
            ("Thickness", "outline_thickness_mm", part.outline_thickness_mm)):
        value, classification, source = _value(record, name, fallback)
        y_left = _kv(
            c, left_x, y_left, label,
            "NOT ESTABLISHED" if value is None else f"{value} mm",
            classification, col_w,
            color=RED if value is None else DARK)
    if record is not None:
        for label, name in (
                ("length", "outline_length_mm"),
                ("width", "outline_width_mm"),
                ("thickness", "outline_thickness_mm")):
            evidence = getattr(record, name, None)
            if evidence is None or not getattr(evidence, "stated", False):
                continue
            source = getattr(evidence, "source", None)
            derivation = (
                getattr(source, "interpretation", None)
                if source is not None else None) or getattr(
                    evidence, "note", None)
            if not derivation:
                continue
            if evidence.classification != "DERIVED" and "=" not in derivation:
                continue
            y_left = _wrap(
                c, f"DERIVATION — {label}: {derivation}",
                left_x + 4, y_left, col_w - 8, size=7, color=MID)

    y_right = _draw_outline(c, right_x, y_right, part, right_w)

    # Holes and bolts
    y_left = _section(c, left_x, y_left - 4, "HOLES (SEPARATE FROM BOLTS)", col_w)
    for label, value, status in _hole_rows(part):
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if value == "NOT ESTABLISHED" else DARK)
    y_left = _wrap(
        c, "A bolt designation is never a hole diameter. No hole diameter, count or "
        "centre is inferred.", left_x + 4, y_left, col_w - 8, size=7, color=MID)

    y_left = _section(c, left_x, y_left - 4, "BOLTS / FASTENERS", col_w)
    for label, value, status in _bolt_rows(part):
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if value == "NOT ESTABLISHED" or status == "CONFLICTED"
            else DARK)

    if getattr(part, "conflicted_fields", ()):
        y_left = _section(
            c, left_x, y_left - 4,
            "CONFLICTS — RECORDED VALUES NOT ADMITTED", col_w)
        statements = getattr(part, "conflict_statements", {}) or {}
        for field in part.conflicted_fields:
            statement = statements.get(field) or (
                f"{field}: the recorded value is not supported by the original detail.")
            y_left = _wrap(
                c, f"{field}: {statement}", left_x + 4, y_left, col_w - 8,
                size=7.5, color=RED)

    y_left = _section(c, left_x, y_left - 4, "WELD EVIDENCE", col_w)
    for label, value, status in _weld_rows(part):
        y_left = _wrap(
            c, f"{label}: {value} [{status}]", left_x + 4, y_left,
            col_w - 8, size=7.5,
            color=RED if status == "NOT_ESTABLISHED" else MID)

    # Material / quantity
    y_right = _section(c, right_x, y_right - 4, "MATERIAL AND QUANTITY", right_w)
    material, material_class, _ = _value(
        record, "material_grade", part.material_grade)
    quantity, quantity_class, _ = _value(record, "quantity", part.quantity)
    y_right = _kv(
        c, right_x, y_right, "Material grade",
        "NOT ESTABLISHED" if material is None else str(material),
        material_class, right_w, color=RED if material is None else DARK)
    y_right = _kv(
        c, right_x, y_right, "Physical quantity",
        "NOT ESTABLISHED" if quantity is None else str(quantity),
        quantity_class, right_w, color=RED if quantity is None else DARK)
    y_right = _wrap(
        c, "A general steelwork standard is not a material grade. Repeated labels or "
        "appearances are not a physical quantity.", right_x + 4, y_right,
        right_w - 8, size=7, color=MID)

    # Related members / connections
    connections, members = _related_lines(part, package)
    y_right = _section(c, right_x, y_right - 4, "RELATED MEMBERS AND CONNECTIONS", right_w)
    if members:
        y_right = _wrap(
            c, "MEMBER MARKS: " + ", ".join(members), right_x + 4, y_right,
            right_w - 8, size=7.5, color=MID)
    else:
        y_right = _wrap(
            c, "MEMBER MARKS: NOT ESTABLISHED", right_x + 4, y_right,
            right_w - 8, size=7.5, color=RED)
    if connections:
        for line in connections:
            y_right = _wrap(
                c, f"• {line}", right_x + 4, y_right, right_w - 8,
                size=7.5, color=MID)
    else:
        y_right = _wrap(
            c, "CONNECTIONS: NONE ESTABLISHED", right_x + 4, y_right,
            right_w - 8, size=7.5, color=RED)

    y_right = _section(c, right_x, y_right - 4, "DRAWING STATUS", right_w)
    y_right = _wrap(
        c, f"Geometry: {_geometry_status(part)}. Review drawing: "
        f"{part.review_drawing_status}. Fabrication drawing: BLOCKED. "
        f"Approval: {part.approval_status}.",
        right_x + 4, y_right, right_w - 8, size=7.5, color=RED)

    # Bottom blockers
    bottom_y = 172
    c.setStrokeColor(RULE)
    c.line(38, bottom_y + 8, width - 38, bottom_y + 8)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, bottom_y, "UNRESOLVED PART FIELDS")
    c.drawString(430, bottom_y, "WHY THIS IS NOT FABRICATION-READY")
    unresolved = list(part.missing_fields or ())
    y1 = bottom_y - 14
    if unresolved:
        y1 = _wrap(c, "; ".join(unresolved), 42, y1, 360, size=8, color=RED)
    else:
        y1 = _wrap(c, "NONE", 42, y1, 360, size=8, color=MID)
    reasons = []
    if part.approval_status != "APPROVED_FOR_FABRICATION":
        reasons.append("engineering approval absent")
    for label, value in (
            ("length", part.outline_length_mm),
            ("width", part.outline_width_mm),
            ("thickness", part.outline_thickness_mm),
            ("hole count", part.hole_count),
            ("hole diameter", part.hole_diameter_mm),
            ("hole centres", part.hole_centres_mm),
            ("material grade", part.material_grade),
            ("quantity", part.quantity),
            ("weld evidence", part.weld_evidence)):
        if value is None:
            reasons.append(f"{label} not established")
    if part.review_drawing_status != "GENERATED":
        reasons.append("part review drawing blocked")
    y2 = bottom_y - 14
    if reasons:
        y2 = _wrap(c, "; ".join(reasons), 434, y2, width - 472, size=8, color=RED)
    else:
        y2 = _wrap(c, "NO FABRICATION BLOCKER RECORDED — STILL REVIEW ONLY",
                   434, y2, width - 472, size=8, color=RED)

    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawString(
        38, 34,
        "Review sheet only. It is not a fabrication drawing and conveys no engineering "
        "approval. No dimension, hole, bolt, weld, material, quantity, member association "
        "or connection applicability is invented.")
    c.drawRightString(width - 38, 34, "PAGE 1 OF 1")
    c.showPage()
    c.save()
    return out
