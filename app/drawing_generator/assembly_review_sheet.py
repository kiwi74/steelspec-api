"""A3 assembly-candidate evidence review sheets.

These sheets display the evidence for a design grouping and explain why it is not a
confirmed fabrication assembly. They never draw member positions, dimensions, rotations or
connection geometry: length, quantity, grade, placement, orientation and fabrication
membership are shown only as unresolved fields.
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

__all__ = [
    "CANDIDATE_WARNING",
    "AssemblyReviewSheet",
    "assembly_review_blockers",
    "render_assembly_review_sheet",
]

CANDIDATE_WARNING = (
    "ASSEMBLY CANDIDATE — NOT A CONFIRMED FABRICATION ASSEMBLY")


@dataclasses.dataclass(frozen=True)
class AssemblyReviewSheet:
    drawing_id: str
    drawing_number: str
    candidate_id: str
    member_ids: tuple[str, ...]
    member_marks: tuple[str, ...]
    source_detail: str | None
    source_citation: str | None
    membership_classification: str
    geometry_status: str
    connection_applicability_status: str
    path: str
    sha256: str
    byte_size: int
    citations: tuple[str, ...]
    unresolved_fields: tuple[str, ...]
    fabrication_blockers: tuple[str, ...]
    banner: str = BANNER
    candidate_warning: str = CANDIDATE_WARNING
    extra: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        mapping = {
            "drawing_id": self.drawing_id,
            "drawing_number": self.drawing_number,
            "drawing_class": "ASSEMBLY_CANDIDATE_REVIEW",
            "candidate_id": self.candidate_id,
            "member_ids": list(self.member_ids),
            "member_marks": list(self.member_marks),
            "source_detail": self.source_detail,
            "source_citation": self.source_citation,
            "membership_classification": self.membership_classification,
            "geometry_status": self.geometry_status,
            "connection_applicability_status": (
                self.connection_applicability_status),
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "citations": list(self.citations),
            "unresolved_fields": list(self.unresolved_fields),
            "fabrication_blockers": list(self.fabrication_blockers),
            "banner": self.banner,
            "candidate_warning": self.candidate_warning,
        }
        for key, value in self.extra.items():
            mapping.setdefault(key, value)
        return mapping


def assembly_review_blockers(
    candidate: Mapping[str, Any],
) -> list[str]:
    """Candidate blockers plus the non-promotion statement, without duplication."""
    blockers: list[str] = []
    for item in candidate.get("blockers") or ():
        text = str(item)
        if text and text not in blockers:
            blockers.append(text)
    statement = (
        "a design grouping is not a confirmed fabrication assembly")
    if not any("design grouping is not" in item.lower() for item in blockers):
        blockers.append(statement)
    return blockers


def _member_line(member: Any) -> str:
    profile_status = member.section_profile_status or "NOT_ESTABLISHED"
    profile_class = member.section_profile_classification or "NOT_ESTABLISHED"
    return (
        f"• {member.source_mark} ({member.member_id}) — section "
        f"{member.section or 'NOT ESTABLISHED'} "
        f"[{(member.field_classifications or {}).get('section', 'FACT')}] — "
        f"profile {profile_status} [{profile_class}] — "
        f"length {member.length_mm if member.length_mm is not None else 'NOT ESTABLISHED'} / "
        f"qty {member.quantity if member.quantity is not None else 'NOT ESTABLISHED'} / "
        f"grade {member.grade or 'NOT ESTABLISHED'} / "
        f"placement and orientation NOT ESTABLISHED")


def _profile_basis(member: Any) -> str:
    basis = member.section_profile_basis
    if not basis and isinstance(member.section_profile, Mapping):
        basis = member.section_profile.get("_basis")
    return str(basis) if basis else "PROFILE BASIS NOT ESTABLISHED"


def _relationship_line(item: Mapping[str, Any], member_ids: set[str]) -> str:
    source = item.get("source_reference") or item.get("source_node_id")
    target = item.get("target_reference") or item.get("target_node_id")
    condition = "; ".join(
        str(value) for value in item.get("unresolved_conditions") or ()
        if value)
    return (
        f"• {item.get('relationship_type') or 'RELATIONSHIP'}: {source} → "
        f"{target} [{item.get('classification') or 'UNRESOLVED'}] — "
        f"{item.get('statement') or 'statement not recorded'}"
        + (f" — unresolved: {condition}" if condition else ""))


def render_assembly_review_sheet(
    candidate: Mapping[str, Any], path: str | Path, *, package: Any,
    members: Sequence[Any], connections: Sequence[Any],
    parts: Sequence[Any], relationships: Sequence[Mapping[str, Any]] = (),
    issue_date: datetime.date, drawing_number: str,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(A3)
    c = canvas.Canvas(str(out), pagesize=landscape(A3), invariant=1)
    c.setTitle(
        f"SteelSpec assembly candidate evidence review — "
        f"{candidate.get('candidate_id')}")
    c.setAuthor("SteelSpec")
    c.setSubject(
        "Assembly candidate evidence review sheet — NOT FOR FABRICATION")
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setStrokeColor(DARK)
    c.setLineWidth(1.2)
    c.rect(18, 18, width - 36, height - 36, fill=0, stroke=1)

    # Mandatory not-for-fabrication banner.
    c.setFillColor(RED)
    c.rect(18, height - 62, width - 36, 44, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(width / 2, height - 48, BANNER)

    # Candidate-status warning, visually distinct from the banner.
    c.setFillColor(colors.HexColor("#78350F"))
    c.rect(18, height - 92, width - 36, 27, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 12)
    c.drawCentredString(width / 2, height - 83, CANDIDATE_WARNING)

    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(38, height - 116, "STEELSPEC ASSEMBLY CANDIDATE EVIDENCE REVIEW SHEET")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(
        38, height - 136,
        f"CANDIDATE {candidate.get('candidate_id')}  /  "
        f"{candidate.get('source_detail') or 'DETAIL NOT ESTABLISHED'}")
    c.setFont("Helvetica", 8)
    c.setFillColor(MID)
    c.drawRightString(
        width - 38, height - 116,
        f"DRAWING {drawing_number}  |  REVISION A  |  {issue_date.isoformat()}")
    c.drawRightString(
        width - 38, height - 130,
        f"PACKAGE {getattr(package.identity, 'package_id', '')}")

    # Source citations.
    y = height - 158
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, y, "SOURCE CITATIONS")
    c.setStrokeColor(RULE)
    c.line(38, y - 3, width - 38, y - 3)
    y -= 15
    citations: list[str] = []
    for value in (
            candidate.get("source_citation"),
            *[getattr(item, "citation", None) for item in connections],
            *[item.get("source_citation") for item in relationships],
            *[citation for member in members
              for citation in (member.citations or ())]):
        if value and value not in citations:
            citations.append(str(value))
    for citation in citations[:9]:
        y = _wrap(c, f"• {citation}", 42, y, width - 84, size=8, color=MID)
    if not citations:
        y = _wrap(c, "NO SOURCE CITATION", 42, y, width - 84, size=8, color=RED)

    left_x, col_w = 38, 600
    right_x, right_w = 660, width - 660 - 38
    y_left = y - 8
    y_right = y - 8

    # Candidate identity.
    y_left = _section(c, left_x, y_left, "CANDIDATE IDENTITY", col_w)
    rows = [
        ("SteelSpec candidate", str(candidate.get("candidate_id")),
         "ADMITTED_CANDIDATE_IDENTITY"),
        ("Candidate type", candidate.get("candidate_type") or "NOT ESTABLISHED",
         "CLASSIFIED"),
        ("Candidate status", candidate.get("status") or "NOT ESTABLISHED",
         "CANDIDATE_STATUS"),
        ("Confirmed fabrication assembly", "NO", "NOT_CONFIRMED"),
        ("Design grouping", candidate.get("source_grouping_id") or "—",
         "DESIGN_GROUPING"),
        ("Source detail", candidate.get("source_detail") or "NOT ESTABLISHED",
         "PRINTED" if candidate.get("source_detail") else "NOT_ESTABLISHED"),
        ("Source citation", candidate.get("source_citation") or "NOT ESTABLISHED",
         "PRINTED" if candidate.get("source_citation") else "NOT_ESTABLISHED"),
        ("Membership classification",
         candidate.get("membership_classification") or "UNRESOLVED",
         "EVIDENCE_CLASSIFICATION"),
        ("Engineering approval", "ENGINEERING APPROVAL REQUIRED",
         "ENGINEERING_APPROVAL_REQUIRED"),
    ]
    for label, value, status in rows:
        y_left = _kv(
            c, left_x, y_left, label, value, status, col_w,
            color=RED if value in ("NOT ESTABLISHED", "NO") else DARK)

    # Member evidence.
    y_left = _section(c, left_x, y_left - 4, "MEMBERS AND ADMITTED SECTION EVIDENCE", col_w)
    if members:
        for member in members:
            y_left = _wrap(
                c, _member_line(member), left_x + 4, y_left, col_w - 8,
                size=7.5, color=MID)
            if member.section_profile_complete and member.section_profile:
                y_left = _wrap(
                    c, f"    profile basis: {_profile_basis(member)}",
                    left_x + 12, y_left, col_w - 16, size=7, color=MID)
    else:
        y_left = _wrap(
            c, "NO MEMBER EVIDENCE RESOLVED", left_x + 4, y_left,
            col_w - 8, size=8, color=RED)

    # Grouping evidence and the design/fabrication boundary.
    y_left = _section(c, left_x, y_left - 4, "GROUPING EVIDENCE", col_w)
    y_left = _wrap(
        c, candidate.get("statement") or "NO GROUPING STATEMENT RECORDED",
        left_x + 4, y_left, col_w - 8, size=7.5, color=MID)
    y_left = _wrap(
        c, "DESIGN GROUPING ≠ FABRICATION ASSEMBLY. Printed co-appearance in a detail "
        "group is evidence of a design relationship only. No physical membership, "
        "placement, orientation or fabrication assembly is confirmed.",
        left_x + 4, y_left, col_w - 8, size=7.5, color=RED)

    # Connections.
    y_left = _section(c, left_x, y_left - 4, "CONNECTIONS (DESIGN ASSOCIATION)", col_w)
    if connections:
        for connection in connections:
            association = connection.member_association_evidence or {}
            marks = ", ".join(
                mark for mark in connection.connects_members
                if mark in set(candidate.get("member_marks") or ()))
            y_left = _wrap(
                c, f"• {connection.connection_id} / "
                f"{connection.detail_reference or '—'} / "
                f"{connection.connection_type or 'TYPE NOT STATED'} — "
                f"members {marks or 'NOT ESTABLISHED'} — "
                f"{association.get('status') or 'NOT_ESTABLISHED'} "
                f"[{association.get('classification') or 'UNRESOLVED'}] — "
                "design applicability, not a fabrication assembly.",
                left_x + 4, y_left, col_w - 8, size=7.5, color=MID)
    else:
        y_left = _wrap(
            c, "NO CONNECTION ASSOCIATED WITH THE CANDIDATE MEMBERS",
            left_x + 4, y_left, col_w - 8, size=8, color=RED)

    # Relationships. Connection-to-member relationships are displayed in the
    # CONNECTIONS section above; this section shows member-to-member evidence.
    y_right = _section(
        c, right_x, y_right, "MEMBER-TO-MEMBER STRUCTURAL RELATIONSHIPS", right_w)
    member_pair_relationships = [
        item for item in relationships
        if item.get("source_node_id") in set(candidate.get("member_ids") or ())
        and item.get("target_node_id") in set(candidate.get("member_ids") or ())]
    if member_pair_relationships:
        for item in member_pair_relationships:
            y_right = _wrap(
                c, _relationship_line(item, set(candidate.get("member_ids") or ())),
                right_x + 4, y_right, right_w - 8, size=7,
                color=RED if item.get("classification") == "UNRESOLVED" else MID)
    else:
        y_right = _wrap(
            c, "NO MEMBER-TO-MEMBER RELATIONSHIP RECORDED", right_x + 4, y_right,
            right_w - 8, size=7.5, color=MID)

    # Parts.
    y_right = _section(c, right_x, y_right - 4, "ASSOCIATED PARTS (COMPONENT EVIDENCE)", right_w)
    if parts:
        for part in parts:
            y_right = _wrap(
                c, f"• {part.part_id} ({part.source_component_id}) — "
                f"{part.kind or 'KIND NOT STATED'} / {part.component_role or 'ROLE NOT STATED'} — "
                f"L {part.outline_length_mm if part.outline_length_mm is not None else '—'} / "
                f"W {part.outline_width_mm if part.outline_width_mm is not None else '—'} / "
                f"T {part.outline_thickness_mm if part.outline_thickness_mm is not None else '—'} — "
                f"source {part.citation or 'NOT STATED'} — component association, not "
                "assembly membership.",
                right_x + 4, y_right, right_w - 8, size=7, color=MID)
    else:
        y_right = _wrap(
            c, "NO ASSOCIATED PART ESTABLISHED", right_x + 4, y_right,
            right_w - 8, size=7.5, color=RED)

    # Geometry / placement.
    y_right = _section(c, right_x, y_right - 4, "GEOMETRY, PLACEMENT AND ORIENTATION", right_w)
    for label, value in (
            ("Geometry status", candidate.get("geometry_status") or "UNRESOLVED"),
            ("Member length", "NOT ESTABLISHED"),
            ("Physical quantity", "NOT ESTABLISHED"),
            ("Material grade", "NOT ESTABLISHED"),
            ("Member placement", "NOT ESTABLISHED"),
            ("Fabrication orientation", "NOT ESTABLISHED"),
            ("Physical membership", "NOT ESTABLISHED")):
        y_right = _kv(
            c, right_x, y_right, label, value, "NOT_ESTABLISHED", right_w,
            color=RED)
    y_right = _wrap(
        c, "NO GEOMETRIC OR PLACEMENT VIEW IS DRAWN. Member positions, dimensions, "
        "rotations and connection geometry are not established and are not inferred.",
        right_x + 4, y_right, right_w - 8, size=7.5, color=RED)

    # Connection applicability.
    y_right = _section(c, right_x, y_right - 4, "CONNECTION APPLICABILITY", right_w)
    y_right = _kv(
        c, right_x, y_right, "Fabrication applicability",
        "UNRESOLVED", "ENGINEERING_APPROVAL_REQUIRED", right_w, color=RED)
    y_right = _wrap(
        c, "A member-level design association does not establish that a connection is "
        "applicable to, or part of, a fabrication assembly.",
        right_x + 4, y_right, right_w - 8, size=7.5, color=MID)
    if connections:
        fields = "; ".join(
            f"{connection.connection_id}: "
            f"{', '.join(connection.unresolved_fields or ()) or 'NONE RECORDED'}"
            for connection in connections)
        y_right = _wrap(
            c, f"UNRESOLVED CONNECTION FIELDS — {fields}",
            right_x + 4, y_right, right_w - 8, size=7, color=RED)

    # Bottom blockers.
    bottom_y = 172
    c.setStrokeColor(RULE)
    c.line(38, bottom_y + 8, width - 38, bottom_y + 8)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(38, bottom_y, "UNRESOLVED ASSEMBLY FIELDS")
    c.drawString(430, bottom_y, "WHY THIS IS NOT A CONFIRMED FABRICATION ASSEMBLY")
    unresolved: list[str] = []
    for item in candidate.get("blockers") or ():
        text = str(item)
        if text and text not in unresolved:
            unresolved.append(text)
    for member in members:
        for field in member.unresolved_member_fields or member.missing_fields or ():
            text = f"{member.source_mark}:{field}"
            if text not in unresolved:
                unresolved.append(text)
    y1 = bottom_y - 14
    if unresolved:
        y1 = _wrap(c, "; ".join(unresolved), 42, y1, 360, size=7.5, color=RED)
    else:
        y1 = _wrap(c, "NONE", 42, y1, 360, size=8, color=MID)
    reasons = assembly_review_blockers(candidate)
    y2 = bottom_y - 14
    if reasons:
        y2 = _wrap(c, "; ".join(reasons), 434, y2, width - 472,
                   size=7.5, color=RED)
    else:
        y2 = _wrap(c, "NO BLOCKER RECORDED — STILL REVIEW ONLY", 434, y2,
                   width - 472, size=8, color=RED)

    c.setFillColor(MID)
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawString(
        38, 34,
        "Assembly candidate review only. It is not a fabrication assembly drawing and "
        "conveys no engineering approval. No member position, length, quantity, grade, "
        "orientation, rotation, connection geometry or fabrication assembly membership "
        "is drawn or inferred.")
    c.drawRightString(width - 38, 34, "PAGE 1 OF 1")
    c.showPage()
    c.save()
    return out
