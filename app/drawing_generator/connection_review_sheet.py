"""A3 connection evidence review sheets.

These sheets are evidence displays, not fabrication drawings. Member applicability, part
associations, printed and derived plate geometry, bolt groups, hole geometry, weld evidence
and revision observations are shown only where supported, with their classifications and
source provenance.
"""
from __future__ import annotations

import dataclasses
import datetime
from collections.abc import Mapping, Sequence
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

__all__ = ["ConnectionReviewSheet", "render_connection_review_sheet"]


@dataclasses.dataclass(frozen=True)
class ConnectionReviewSheet:
    drawing_id: str
    drawing_number: str
    connection_id: str
    detail_reference: str | None
    path: str
    sha256: str
    byte_size: int
    citations: tuple[str, ...]
    member_association_status: str
    member_classification: str
    part_ids: tuple[str, ...]
    plate_geometry_status: str
    evidence_status: str
    unresolved_fields: tuple[str, ...]
    fabrication_blockers: tuple[str, ...]
    banner: str = BANNER
    extra: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "CONNECTION_REVIEW",
            "connection_id": self.connection_id,
            "detail_reference": self.detail_reference,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "citations": list(self.citations),
            "member_association_status": self.member_association_status,
            "member_classification": self.member_classification,
            "part_ids": list(self.part_ids),
            "plate_geometry_status": self.plate_geometry_status,
            "evidence_status": self.evidence_status,
            "unresolved_fields": list(self.unresolved_fields),
            "fabrication_blockers": list(self.fabrication_blockers),
            "banner": self.banner,
        }
        for key, value in self.extra.items():
            mapping.setdefault(key, value)
        return mapping


def _completeness(completeness: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return completeness if isinstance(completeness, Mapping) else {}


def _source(source: Any) -> str | None:
    if isinstance(source, str):
        return source
    if not isinstance(source, Mapping):
        return None
    citation = source.get("citation") or source.get("location")
    drawing = source.get("drawing_number")
    revision = source.get("revision")
    if drawing:
        return f"{drawing} rev {revision or '—'} — {citation or 'source address'}"
    return citation


def _plate_value(plate: Mapping[str, Any]) -> str:
    parts = []
    for label, name in (
            ("L", "length_mm"), ("W", "width_mm"),
            ("D", "depth_mm"), ("T", "thickness_mm")):
        value = plate.get(name)
        if value is not None:
            parts.append(f"{label} {value}")
    return " × ".join(parts) if parts else "NOT ESTABLISHED"


def _recovered_plate_blocks(
    completeness: Mapping[str, Any],
) -> list[tuple[int | None, Mapping[str, Any]]]:
    """Recovered plate blocks, M23 transfer first, then M22 per-plate evidence."""
    values = completeness.get("recovered_values") or {}
    blocks: list[tuple[int | None, Mapping[str, Any]]] = []
    m23 = values.get("plate_geometry")
    if isinstance(m23, Mapping):
        blocks.append((None, m23))
    for name, block in sorted(values.items()):
        if not name.startswith("plate_") or not name.endswith("_geometry"):
            continue
        if name == "plate_geometry" or not isinstance(block, Mapping):
            continue
        try:
            index: int | None = int(name.split("_")[1])
        except (IndexError, ValueError):
            index = None
        blocks.append((index, block))
    return blocks


def _complete_plate(
    connection: Any, completeness: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, str | None, Mapping[str, Any] | None]:
    plates = list(connection.plate_evidence or ())
    for index, recovered in _recovered_plate_blocks(completeness):
        value = dict(recovered.get("value") or {})
        # Merge printed width/thickness/depth from the matching plate record so a
        # component-completed length is shown with the admitted printed thickness.
        candidates = (
            [plates[index - 1]]
            if index is not None and 1 <= index <= len(plates)
            else plates)
        for plate in candidates:
            for name in ("length_mm", "width_mm", "depth_mm", "thickness_mm"):
                if value.get(name) is None and plate.get(name) is not None:
                    value[name] = plate.get(name)
        inplane = [value.get(name) for name in (
            "length_mm", "width_mm", "depth_mm")]
        if (len([item for item in inplane if item is not None]) >= 2
                and value.get("thickness_mm") is not None):
            return (
                value, recovered.get("classification") or "DERIVED",
                recovered)
    for plate in plates:
        values = [plate.get(name) for name in (
            "length_mm", "width_mm", "depth_mm")]
        inplane = [item for item in values if item is not None]
        if len(inplane) >= 2 and plate.get("thickness_mm") is not None:
            return dict(plate), "FACT", None
    return None, None, None


def _draw_plate(
    c: canvas.Canvas, x: float, y: float, connection: Any,
    completeness: Mapping[str, Any], width: float,
) -> tuple[float, dict[str, Any] | None, str | None, Mapping[str, Any] | None]:
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, "PLATE GEOMETRY")
    c.setStrokeColor(RULE)
    c.line(x, y - 3, x + width, y - 3)
    y -= 16
    plate, classification, recovered = _complete_plate(connection, completeness)
    if plate is None:
        c.setStrokeColor(RED)
        c.setDash(4, 3)
        c.rect(x, y - 100, width, 100, fill=0, stroke=1)
        c.setDash()
        c.setFillColor(RED)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 15, y - 30, "PLATE GEOMETRY NOT ESTABLISHED")
        status = completeness.get("plate_geometry_status") or "NO_PLATE_RECORD"
        _wrap(
            c, f"Completeness status: {status}. No approximate geometry is shown.",
            x + 15, y - 50, width - 30, size=7.5, color=MID)
        return y - 110, None, None, None

    box_x, box_y, box_w, box_h = x + 20, y - 105, width - 40, 95
    c.setFillColor(LIGHT)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    c.rect(box_x, box_y, box_w, box_h, fill=1, stroke=1)
    rw, rh = min(170.0, box_w - 70), min(60.0, box_h - 40)
    cx, cy = box_x + box_w / 2, box_y + box_h / 2 - 4
    c.rect(cx - rw / 2, cy - rh / 2, rw, rh, fill=0, stroke=1)
    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(box_x + 5, box_y + box_h - 10,
                 "SCHEMATIC PLATE — NOT TO SCALE")
    c.setFillColor(DARK)
    c.setFont("Helvetica", 8)
    if plate.get("length_mm") is not None:
        dimension_text = (
            f"L {plate.get('length_mm')} / W {plate.get('width_mm') or '—'} / "
            f"T {plate.get('thickness_mm') or '—'}")
    else:
        dimension_text = (
            f"D {plate.get('depth_mm') or '—'} / W {plate.get('width_mm') or '—'} / "
            f"T {plate.get('thickness_mm') or '—'}")
    _wrap(c, f"{dimension_text}  [{classification}]",
          box_x, box_y - 13, box_w, size=8)
    if classification == "DERIVED":
        _wrap(
            c, "DERIVED from component evidence — engineer confirmation remains "
            "required.", box_x, box_y - 25, box_w, size=7, color=RED)
        return box_y - 34, plate, classification, recovered
    return box_y - 20, plate, classification, recovered


def connection_review_blockers(
    connection: Any, completeness: Mapping[str, Any],
) -> list[str]:
    """Current blockers, without stale reasons contradicted by M22/M23 statuses.

    The same list is rendered on the sheet and written to the connection-review
    register, so a sheet and its register record never disagree about blockers.
    """
    reasons = list(
        (connection.drawing_eligibility or {}).get("fabrication_reasons")
        or connection.connection_blockers
        or (connection.drawing_eligibility or {}).get("review_blockers")
        or ())
    plate_status = completeness.get("plate_geometry_status")
    if plate_status in ("COMPLETE_PRINTED", "COMPLETE_FROM_COMPONENT"):
        reasons = [
            item for item in reasons
            if "plate outline" not in str(item).lower()
            and "plate geometry" not in str(item).lower()]
    weld_status = completeness.get("weld_evidence_status")
    if weld_status in ("PRINTED_REQUIREMENT", "COMPONENT_EVIDENCE_AVAILABLE"):
        reasons = [
            item for item in reasons
            if "weld requirement" not in str(item).lower()
            and "weld evidence" not in str(item).lower()]
    bolt_status = completeness.get("bolt_group_status")
    if bolt_status == "COMPLETE_PRINTED":
        reasons = [
            item for item in reasons
            if "bolt group" not in str(item).lower()]
    return reasons


def render_connection_review_sheet(
    connection: Any, path: str | Path, *, package: Any,
    issue_date: datetime.date, drawing_number: str,
    completeness: Mapping[str, Any] | None = None,
    relationships: Sequence[Mapping[str, Any]] = (),
) -> Path:
    completeness = _completeness(completeness)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(f"SteelSpec connection evidence review — {connection.connection_id}")
    c.setAuthor("SteelSpec")
    c.setSubject("Connection evidence review sheet — NOT FOR FABRICATION")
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
    c.setFont("Helvetica-Bold", 15)
    c.drawString(38, height - 86, "STEELSPEC CONNECTION EVIDENCE REVIEW SHEET")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(
        38, height - 106,
        f"CONNECTION {connection.connection_id}  /  "
        f"{connection.detail_reference or 'DETAIL NOT ESTABLISHED'}")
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
    citations = [connection.citation] if connection.citation else []
    for item in connection.cross_revision_observations or ():
        for citation in item.get("evidence") or ():
            if citation and citation not in citations:
                citations.append(citation)
    for item in relationships:
        citation = item.get("source_citation")
        if citation and citation not in citations:
            citations.append(citation)
    for citation in citations[:7]:
        y = _wrap(c, f"• {citation}", 42, y, width - 84, size=8, color=MID)
    if not citations:
        y = _wrap(c, "NO SOURCE CITATION", 42, y, width - 84, size=8, color=RED)

    left_x, col_w = 38, 600
    right_x, right_w = 660, width - 660 - 38
    y_left = y - 8
    y_right = y - 8

    # Identity and applicability
    y_left = _section(c, left_x, y_left, "IDENTITY, DETAIL AND APPLICABILITY", col_w)
    association = connection.member_association_evidence or {}
    approval = (connection.connection_field_evidence or {}).get("approval") or {}
    approval_value = approval.get("value") or "NOT_APPROVED"
    approval_class = (
        approval.get("classification") or "ENGINEERING_APPROVAL_REQUIRED")
    rows = [
        ("SteelSpec connection", connection.connection_id, "ADMITTED_IDENTITY"),
        ("Detail reference", connection.detail_reference or "NOT ESTABLISHED",
         "PRINTED" if connection.detail_reference else "NOT_ESTABLISHED"),
        ("Connection category", connection.connection_type or "NOT ESTABLISHED",
         "PRINTED" if connection.connection_type else "NOT_ESTABLISHED"),
        ("Source drawing / page / revision",
         f"{connection.drawing_number or '—'} p.{connection.page_number} "
         f"rev {connection.revision or '—'}",
         "PRINTED" if connection.drawing_number else "NOT_ESTABLISHED"),
        ("Assembly applicability", connection.assembly_applicability,
         connection.evidence_classification),
        ("Engineering approval", f"{approval_value} [{approval_class}]",
         approval.get("status") or "APPROVAL_ABSENT"),
    ]
    for label, value, status in rows:
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if value in ("NOT ESTABLISHED",) else DARK)

    y_left = _section(c, left_x, y_left - 4, "MEMBER ASSOCIATIONS", col_w)
    marks = ", ".join(association.get("member_marks") or ()) or "NOT ESTABLISHED"
    y_left = _kv(
        c, left_x, y_left, "Member marks", marks,
        association.get("status") or "NOT_ESTABLISHED", col_w,
        color=RED if marks == "NOT ESTABLISHED" else DARK)
    y_left = _kv(
        c, left_x, y_left, "Evidence classification",
        association.get("classification") or "UNRESOLVED",
        "ADMITTED" if association.get("admitted") else "NOT_ADMITTED",
        col_w, color=RED if not association.get("admitted") else DARK)
    y_left = _wrap(
        c, association.get("statement") or
        "A printed member mark or nearby detail is not applicability evidence.",
        left_x + 4, y_left, col_w - 8, size=7, color=MID)

    # Associated parts
    y_left = _section(c, left_x, y_left - 4, "ASSOCIATED PARTS (COMPONENT EVIDENCE)", col_w)
    parts_by_id = {part.part_id: part for part in package.parts}
    part_lines = 0
    for part_id in connection.part_ids or ():
        part = parts_by_id.get(part_id)
        if part is None:
            y_left = _wrap(
                c, f"• {part_id} — PART NOT FOUND", left_x + 4, y_left,
                col_w - 8, size=7.5, color=RED)
            continue
        dims = (
            f"L {part.outline_length_mm if part.outline_length_mm is not None else '—'} / "
            f"W {part.outline_width_mm if part.outline_width_mm is not None else '—'} / "
            f"T {part.outline_thickness_mm if part.outline_thickness_mm is not None else '—'}")
        y_left = _wrap(
            c, f"• {part.part_id} ({part.source_component_id}) — {dims} — "
            f"{part.component_role} — bolt qty "
            f"{part.bolt_quantity if part.bolt_quantity is not None else '—'} / "
            f"{part.bolt_size or '—'} / grade {part.bolt_grade or '—'} — "
            f"source {part.citation or 'NOT STATED'} — "
            "component association, not connection applicability.",
            left_x + 4, y_left, col_w - 8, size=7.5, color=MID)
        part_lines += 1
    if not part_lines:
        y_left = _wrap(
            c, "NO ASSOCIATED PART ESTABLISHED", left_x + 4, y_left,
            col_w - 8, size=8, color=RED)

    # Related structural relationships (M21), with the original classification.
    y_left = _section(
        c, left_x, y_left - 4, "RELATED STRUCTURAL RELATIONSHIPS", col_w)
    if relationships:
        for item in relationships[:6]:
            source_is_connection = (
                item.get("source_node_id") == connection.connection_id)
            other = (
                item.get("target_reference") or item.get("target_node_id")
                if source_is_connection else
                item.get("source_reference") or item.get("source_node_id"))
            condition = "; ".join(
                str(value) for value in item.get("unresolved_conditions") or ()
                if value)
            y_left = _wrap(
                c, f"• {item.get('relationship_type') or 'RELATIONSHIP'} → "
                f"{other or 'IDENTITY NOT STATED'} "
                f"[{item.get('classification') or 'UNRESOLVED'}]"
                + (f" — {condition}" if condition else ""),
                left_x + 4, y_left, col_w - 8, size=7,
                color=RED if item.get("classification") == "UNRESOLVED" else MID)
    else:
        y_left = _wrap(
            c, "NO STRUCTURAL RELATIONSHIP RECORDED", left_x + 4, y_left,
            col_w - 8, size=7.5, color=MID)

    # Plate geometry
    y_right, drawn_plate, plate_classification, recovered_plate = _draw_plate(
        c, right_x, y_right, connection, completeness, right_w)

    y_right = _section(c, right_x, y_right - 2, "PLATE RECORDS", right_w)
    plate_status = completeness.get("plate_geometry_status") or "NO_PLATE_RECORD"
    y_right = _kv(
        c, right_x, y_right, "Completeness status", plate_status,
        "M22/M23" if plate_status else None, right_w,
        color=RED if plate_status in ("NO_PLATE_RECORD", "INCOMPLETE") else DARK)
    for plate in connection.plate_evidence or ():
        y_right = _wrap(
            c, f"• {plate.get('type') or 'PLATE'}: {_plate_value(plate)} "
            f"[{plate.get('status') or 'NOT_ESTABLISHED'}]",
            right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    recovered = recovered_plate
    if isinstance(recovered, Mapping):
        y_right = _wrap(
            c, f"• RECOVERED plate geometry: {recovered.get('value')} "
            f"[{recovered.get('classification')}] via {recovered.get('method')} — "
            f"source {_source(recovered.get('source')) or 'see register'}. "
            "The complete displayed outline merges this recovered value with the "
            "printed plate record.",
            right_x + 4, y_right, right_w - 8, size=7.5, color=RED)

    # Bolts
    y_right = _section(c, right_x, y_right - 2, "BOLT GROUP", right_w)
    bolt_status = completeness.get("bolt_group_status") or "NOT_STATED"
    y_right = _kv(
        c, right_x, y_right, "Completeness status", bolt_status,
        "M22/M23", right_w,
        color=RED if bolt_status in ("CONFLICTED", "INCOMPLETE") else DARK)
    for bolt in connection.bolt_evidence or ():
        y_right = _wrap(
            c, f"• {bolt.get('type') or 'TYPE NOT STATED'} / "
            f"qty {bolt.get('quantity') if bolt.get('quantity') is not None else '—'} / "
            f"{bolt.get('nominal_size') or 'SIZE NOT STATED'} / "
            f"grade {bolt.get('grade') or '—'} / diameter "
            f"{bolt.get('diameter_mm') if bolt.get('diameter_mm') is not None else 'NOT ESTABLISHED'} "
            f"[{bolt.get('status')}]",
            right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    if not connection.bolt_evidence:
        y_right = _wrap(
            c, "NO BOLT GROUP RECORDED — NOT ZERO", right_x + 4, y_right,
            right_w - 8, size=8, color=RED)
    if bolt_status == "CONFLICTED":
        y_right = _wrap(
            c, "CONFLICT: connection and associated component bolt evidence differ. "
            "No value is chosen; engineer confirmation is required.",
            right_x + 4, y_right, right_w - 8, size=7, color=RED)

    # Holes
    y_right = _section(c, right_x, y_right - 2, "HOLE GEOMETRY", right_w)
    hole = {}
    if connection.hole_evidence:
        hole = connection.hole_evidence[0]
    y_right = _wrap(
        c, f"COUNT {hole.get('hole_count') or 'NOT ESTABLISHED'} / "
        f"DIAMETER {hole.get('hole_diameter_mm') or 'NOT ESTABLISHED'} / "
        f"CENTRES {hole.get('hole_centres_mm') or 'NOT ESTABLISHED'} / "
        f"SLOTS {hole.get('slot_geometry') or 'NOT ESTABLISHED'}",
        right_x + 4, y_right, right_w - 8, size=7.5, color=RED)
    y_right = _wrap(
        c, "A bolt designation is never a hole diameter. No hole geometry is inferred.",
        right_x + 4, y_right, right_w - 8, size=7, color=MID)

    # Welds
    y_right = _section(c, right_x, y_right - 2, "WELD EVIDENCE", right_w)
    for weld in connection.weld_evidence or ():
        y_right = _wrap(
            c, f"• {weld.get('type') or 'TYPE NOT STATED'} / "
            f"{weld.get('size') or 'SIZE NOT STATED'} / "
            f"{weld.get('extent') or 'EXTENT NOT STATED'} [{weld.get('status')}]",
            right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    recovered_weld = (completeness.get("recovered_values") or {}).get(
        "weld_requirement")
    if isinstance(recovered_weld, Mapping):
        y_right = _wrap(
            c, f"• COMPONENT WELD EVIDENCE: {recovered_weld.get('value')} "
            f"[{recovered_weld.get('classification')}] via "
            f"{recovered_weld.get('method')}",
            right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    if not connection.weld_evidence and not isinstance(recovered_weld, Mapping):
        y_right = _wrap(
            c, "NO WELD CALL-OUT RECORDED — NOT NO_WELD", right_x + 4,
            y_right, right_w - 8, size=8, color=RED)

    # Cross-revision / cross-sheet
    y_right = _section(c, right_x, y_right - 2, "CROSS-REVISION / CROSS-SHEET", right_w)
    for item in connection.cross_revision_observations or ():
        y_right = _wrap(
            c, f"• {item.get('detail_reference') or '—'} rev "
            f"{item.get('connection_revision') or '—'}: {item.get('decision')} / "
            f"{item.get('materiality')} — {item.get('remaining_uncertainty')}",
            right_x + 4, y_right, right_w - 8, size=7, color=MID)
    for item in connection.cross_sheet_observations or ():
        y_right = _wrap(
            c, f"• {item.get('member_mark')}: schedule "
            f"{', '.join(item.get('schedule_sheets') or ()) or '—'} / plan "
            f"{', '.join(item.get('plan_sheets') or ()) or '—'} [{item.get('status')}]",
            right_x + 4, y_right, right_w - 8, size=7, color=MID)
    if not connection.cross_revision_observations and not (
            connection.cross_sheet_observations):
        y_right = _wrap(
            c, "NO CROSS-REVISION OR CROSS-SHEET OBSERVATION RECORDED",
            right_x + 4, y_right, right_w - 8, size=7.5, color=MID)

    # Bottom blockers
    bottom_y = 172
    c.setStrokeColor(RULE)
    c.line(38, bottom_y + 8, width - 38, bottom_y + 8)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, bottom_y, "UNRESOLVED CONNECTION FIELDS")
    c.drawString(430, bottom_y, "WHY THIS IS NOT FABRICATION-READY")
    unresolved = list(
        completeness.get("remaining_fields")
        or connection.unresolved_fields or ())
    y1 = bottom_y - 14
    if unresolved:
        y1 = _wrap(c, "; ".join(unresolved), 42, y1, 360, size=7.5, color=RED)
    else:
        y1 = _wrap(c, "NONE", 42, y1, 360, size=8, color=MID)
    reasons = connection_review_blockers(connection, completeness)
    y2 = bottom_y - 14
    if reasons:
        y2 = _wrap(c, "; ".join(reasons), 434, y2, width - 472, size=7.5, color=RED)
    else:
        y2 = _wrap(c, "NO FABRICATION BLOCKER RECORDED — STILL REVIEW ONLY",
                   434, y2, width - 472, size=8, color=RED)

    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawString(
        38, 34,
        "Review sheet only. It is not a fabrication drawing and conveys no engineering "
        "approval. No member applicability, part association, plate dimension, bolt "
        "quantity, hole diameter, weld extent, revision intent or assembly membership is "
        "invented.")
    c.drawRightString(width - 38, 34, "PAGE 1 OF 1")
    c.showPage()
    c.save()
    return out
