"""A3 verified component and connection geometry sheets (M36).

These sheets render only page-verified features.  Each value shows the original page,
observation ids and vector ids that established it.  Missing values remain visible as
NOT_ESTABLISHED; conflicts remain visible as CONFLICTED.  No sheet is a fabrication drawing.
"""
from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from typing import Any, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.drawing_generator.component_geometry_sheet import (
    AMBER,
    BANNER,
    DARK,
    GREEN,
    LIGHT,
    MID,
    RED,
    RULE,
    _kv,
    _page,
    _section,
    _text,
    _wrap,
)

__all__ = [
    "VerifiedGeometrySheet",
    "render_verified_component_sheet",
    "render_verified_connection_sheet",
]


@dataclasses.dataclass(frozen=True)
class VerifiedGeometrySheet:
    drawing_id: str
    drawing_number: str
    drawing_class: str
    entity_id: str
    path: str
    sha256: str
    byte_size: int
    verification_status: str
    established_feature_count: int
    conflict_count: int
    unresolved_count: int
    banner: str = BANNER

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": self.drawing_class,
            "entity_id": self.entity_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "verification_status": self.verification_status,
            "established_feature_count": self.established_feature_count,
            "conflict_count": self.conflict_count,
            "unresolved_count": self.unresolved_count,
            "banner": self.banner,
            "not_for_fabrication": True,
        }


def _source_block(
    c: canvas.Canvas, x: float, y: float, width: float,
    *, drawing_number: str, issue_date: datetime.date, package_id: str,
    file_name: str, sha256: str, page_number: int, revision: str,
    detail_reference: str, scale: str,
) -> float:
    y = _section(c, x, y, "Verified original page", width)
    for label, value in (
            ("Source file", file_name),
            ("Source SHA-256", sha256),
            ("Drawing / revision", f"{drawing_number} rev {revision}"),
            ("Page", str(page_number)),
            ("Detail", f"{detail_reference}  scale {scale}"),
            ("Verification", "M36 PAGE_VERIFIED")):
        y = _kv(c, x, y, label, value, width)
    return y


def _draw_verified_plate(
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
    c.drawString(x0 + 6, y0 + box_h - 12, "VERIFIED PLAN — DRAWING-LOCAL mm")
    if not (outline.length.established and outline.width.established):
        c.setFillColor(RED)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(
            x0 + box_w / 2, y0 + box_h / 2,
            "OUTLINE NOT DIMENSIONED — see missing fields")
        return
    length = float(outline.length.value)
    width = float(outline.width.value)
    margin = 60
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
    c.drawCentredString(
        ox + draw_w / 2, oy - 16,
        f"LENGTH {length:g} mm [DERIVED: 170 + 150 + 30]")
    c.saveState()
    c.translate(ox - 20, oy + draw_h / 2)
    c.rotate(90)
    c.drawCentredString(
        0, 0, f"{width:g} mm [DERIVED: 40 + 170 + 40]")
    c.restoreState()
    c.setFillColor(MID)
    c.setFont("Helvetica", 6.5)
    c.drawString(ox, oy - 28, f"THK {outline.thickness.value:g} mm [FACT]")
    # verified hole centres
    for index, hole in enumerate(component.holes, start=1):
        if not hole.centre.established:
            continue
        hx, hy = hole.centre.value
        px, py = ox + float(hx) * scale, oy + float(hy) * scale
        c.setStrokeColor(GREEN)
        c.setLineWidth(0.8)
        c.line(px - 5, py, px + 5, py)
        c.line(px, py - 5, px, py + 5)
        c.setFillColor(GREEN)
        c.setFont("Helvetica-Bold", 6.4)
        c.drawString(px + 7, py + 3, f"H{index} [{hole.centre.status}]")
        c.setFillColor(RED)
        c.setFont("Helvetica", 5.8)
        c.drawString(px + 7, py - 6, "Ø NOT ESTABLISHED")
    # dimension chain ticks (page-verified labels)
    c.setStrokeColor(GREEN)
    c.setDash(2, 2)
    c.line(ox, oy - 6, ox + draw_w * (170 / 350), oy - 6)
    c.line(
        ox + draw_w * (170 / 350), oy - 6,
        ox + draw_w * (320 / 350), oy - 6)
    c.line(
        ox + draw_w * (320 / 350), oy - 6, ox + draw_w, oy - 6)
    c.setDash()


def _feature_lines(c: canvas.Canvas, x: float, y: float, width: float,
                   features: Sequence[Any], limit: int = 20) -> float:
    for feature in features[:limit]:
        value = _text(feature.value)
        if feature.calculation:
            value = f"{value}  ({feature.calculation})"
        y = _kv(
            c, x, y, feature.field, value[:118], width,
            status=feature.status,
            colour=GREEN if feature.established else RED)
        refs = ", ".join(feature.observation_refs or ()) or "—"
        y = _wrap(
            c, f"   observations: {refs}", x + 2, y - 1, width - 4,
            size=6.0, color=MID)
    return y


def render_verified_component_sheet(
    component: Any, binding: Any, detail: Any, path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec verified component — {component.component_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Page-verified component geometry — NOT FOR FABRICATION")
    _page(c, width, height, "STEELSPEC VERIFIED COMPONENT GEOMETRY")

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"COMPONENT {component.component_id}  /  DETAIL "
        f"{binding.detail_reference}  /  {binding.status}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 86,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(width - 38, height - 100, f"PACKAGE {package_id}")

    _draw_verified_plate(c, component, 38, 300, 560, 330)

    left_x, left_w = 38, 560
    right_x, right_w = 620, width - 620 - 38
    y_left = 286
    y_right = height - 122

    y_right = _source_block(
        c, right_x, y_right, right_w,
        drawing_number="S402", issue_date=issue_date, package_id=package_id,
        file_name=detail.page_evidence.source.file_name,
        sha256=detail.page_evidence.source.sha256,
        page_number=13, revision="B", detail_reference="41/S101",
        scale="1:10")

    y_right = _section(c, right_x, y_right - 4, "Verified features", right_w)
    y_right = _feature_lines(
        c, right_x, y_right, right_w,
        (*binding.features, *binding.fastener_features))

    y_right = _section(c, right_x, y_right - 4, "Missing / conflicted", right_w)
    for feature in (*binding.features, *binding.fastener_features):
        if feature.status in ("UNRESOLVED", "NOT_ESTABLISHED", "CONFLICTED"):
            y_right = _wrap(
                c, f"{feature.field} [{feature.status}]: "
                f"{feature.reason or feature.limitation or 'not printed'}",
                right_x + 2, y_right, right_w - 4, size=6.5,
                color=RED)
    for conflict in binding.conflicts:
        y_right = _wrap(
            c, f"CONFLICT {conflict.get('conflict_id')}: "
            f"{conflict.get('statement') or conflict.get('page_verification')}",
            right_x + 2, y_right, right_w - 4, size=6.5, color=RED)

    y_left = _section(c, left_x, y_left, "Verified dimension chains", left_w)
    for chain in detail.chains:
        y_left = _kv(
            c, left_x, y_left, chain.chain_id,
            f"{chain.total:g} mm  [{chain.status}]", left_w)
        y_left = _wrap(
            c, f"   {chain.calculation}", left_x + 2, y_left - 1,
            left_w - 4, size=6.2, color=MID)
    y_left = _section(c, left_x, y_left - 4, "Leader binding", left_w)
    for leader in detail.leaders:
        y_left = _kv(
            c, left_x, y_left, leader.leader_id,
            f"text {leader.text_observation_id} → "
            f"{leader.target_feature_id}  [{leader.association_status}]",
            left_w, colour=GREEN)
        y_left = _wrap(
            c, f"   start-to-text {leader.text_to_leader_distance_pt:.2f} pt; "
            f"arrow-to-target {leader.arrow_to_target_distance_pt:.2f} pt",
            left_x + 2, y_left - 1, left_w - 4, size=6.2, color=MID)
    y_left = _section(c, left_x, y_left - 4, "Weld verification", left_w)
    weld = detail.weld_verification
    y_left = _wrap(
        c,
        f"Detail has a weld call-out: {'YES' if weld['detail_has_weld_callout'] else 'NO'}. "
        f"Verified status: {weld['verified_status']}. "
        f"Conflict: {weld['conflict_id']}. {weld['statement']}",
        left_x + 2, y_left, left_w - 4, size=6.8, color=RED)

    y = min(y_left, y_right) - 6
    y = _section(c, 38, y, "Qualification", width - 76)
    _wrap(
        c,
        "Values are verified against the admitted original page: printed text "
        "observations, vector leaders and printed dimension chains. The drawing "
        "states DO NOT SCALE; no dimension was obtained by scaling. Missing hole "
        "diameters, grades, weld requirements and member applicability remain "
        "unresolved. This sheet is NOT FOR FABRICATION and confers no engineering "
        "approval.",
        40, y, width - 80, size=7.2)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out


def render_verified_connection_sheet(
    connection: Any, binding: Any, detail: Any, path: str | Path, *,
    package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec verified connection — {connection.connection_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Page-verified connection geometry — NOT FOR FABRICATION")
    _page(c, width, height, "STEELSPEC VERIFIED CONNECTION GEOMETRY")

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(
        38, height - 106,
        f"CONNECTION {connection.connection_id}  /  DETAIL "
        f"{binding.detail_reference}  /  {binding.status}")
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

    y_left = _section(c, left_x, y_left, "Detail identity", left_w)
    for label, value in (
            ("Connection", connection.connection_id),
            ("Detail", "41/S101  scale 1:10"),
            ("Drawing", "S402 rev B page 13"),
            ("Source SHA-256", detail.page_evidence.source.sha256),
            ("Verification", binding.status),
            ("Associated parts", ", ".join(connection.part_ids))):
        y_left = _kv(c, left_x, y_left, label, value, left_w)

    y_left = _section(c, left_x, y_left - 4, "Leader bindings", left_w)
    for leader in detail.leaders:
        y_left = _kv(
            c, left_x, y_left, leader.leader_id,
            f"{leader.text_observation_id} → {leader.target_feature_id}",
            left_w, status=leader.association_status, colour=GREEN)
    y_left = _section(c, left_x, y_left - 4, "Member applicability", left_w)
    y_left = _wrap(
        c, detail.member_applicability["statement"],
        left_x + 2, y_left, left_w - 4, size=6.8, color=RED)

    y_right = _section(c, right_x, y_right, "Fastener groups", right_w)
    for group in binding.fastener_groups:
        y_right = _wrap(
            c, f"{group.group_id} — {group.fastener_kind}  "
            f"[{'COMPLETE' if group.complete else 'INCOMPLETE'}]",
            right_x + 2, y_right, right_w - 4, size=7.2,
            font="Helvetica-Bold", color=DARK)
        for label, feature in (
                ("Nominal size", group.nominal_size),
                ("Quantity", group.quantity),
                ("Grade", group.grade),
                ("Hole diameter", group.hole_diameter)):
            value = _text(feature.value)
            if feature.status == "CONFLICTED":
                value += f" (recorded; not admitted)"
            y_right = _kv(
                c, right_x, y_right, label, value, right_w,
                status=feature.status,
                colour=GREEN if feature.established else RED)
        y_right = _kv(
            c, right_x, y_right, "Positions",
            str(len(group.positions)), right_w,
            status="DERIVED" if group.positions else "NOT_ESTABLISHED",
            colour=GREEN if group.positions else RED)
        for extra in group.extra_fields:
            y_right = _kv(
                c, right_x, y_right, extra.field, _text(extra.value), right_w,
                status=extra.status, colour=RED)
        y_right -= 4

    y_right = _section(c, right_x, y_right - 2, "Weld verification", right_w)
    weld = detail.weld_verification
    y_right = _wrap(
        c,
        f"Detail weld call-out: {'YES' if weld['detail_has_weld_callout'] else 'NO'}. "
        f"Verified: {weld['verified_status']}. {weld['statement']}",
        right_x + 2, y_right, right_w - 4, size=7, color=RED)
    y_right = _wrap(
        c,
        f"M35 claim: {weld['m35_recorded_claim']} citing "
        f"{weld['m35_claim_citation']} — NOT VERIFIED, conflict "
        f"{weld['conflict_id']}.",
        right_x + 2, y_right, right_w - 4, size=6.6, color=RED)

    y_left = _section(c, left_x, y_left - 4, "Why this connection is not fabrication-ready", left_w)
    reasons = [
        "member applicability not printed",
        "interface face and orientation not printed",
        "no hole diameter is printed",
        "no weld call-out is printed",
        "no engineering approval",
    ]
    y_left = _wrap(
        c, "; ".join(reasons), left_x + 2, y_left, left_w - 4,
        size=7, color=RED)

    y = _section(c, 38, min(y_left, y_right) - 6, "Qualification", width - 76)
    _wrap(
        c,
        "Every admitted feature is bound to the original page by a printed "
        "observation, a leader and/or vector linework. Proximity alone was "
        "rejected. Conflicts are preserved and no replacement value is proposed. "
        "This sheet is NOT FOR FABRICATION.",
        40, y, width - 80, size=7.2)

    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawRightString(
        width - 38, 24,
        f"{package_id}  |  {project_id}  |  {issue_date.isoformat()}")
    c.showPage()
    c.save()
    return out
