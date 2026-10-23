"""SELBY SHEET 005 — SOURCE-REFERENCE CONNECTION ASSEMBLY RELATIONSHIPS.

WHAT THESE PANELS ARE
=====================
Two compact panels that show, beside the connection detail, the components the source's
VIEW A-A and VIEW B-B details relate — with their source-stated outlines, holes, dimensions
and near/far grouping:

  * A-A: PL008 (180 x 340 x 20, 4 x 22 at 85|170|85 / 45|90|45) and the CL004
    (90 x 10EA x 165, 2 x 18 at 38|90|37) cleat.
  * B-B: the PL018 (160 x 10 x 298, NEA, 2 x 18 at 96|140|62 / 31|129), PL032
    (165 x 10 x 304, FAR) and PL025 (81 x 10 x 80, FAR) plate stack, with the source's
    82|83 width split.

WHAT THEY ARE NOT
=================
They are SOURCE-REFERENCE relationship panels, not verified 3D assembly projections.
The source does NOT dimension:
  * the CL004-to-PL008 attachment offset or orientation;
  * the through-thickness PL018/PL032/PL025 stack offsets or their relative placement
    within the FAR group.
Those features are therefore drawn EXPLODED for legibility and explicitly marked
UNVERIFIED. No offset, hidden bolt position or through-thickness dimension is invented.
The individual component sizes, hole diameters, hole positions and near/far labels are
source-stated and are drawn as stated; the panels never replace the verified part sheets,
the connection detail, the material list or the parity/uncertainty markers.
"""
from __future__ import annotations

import dataclasses
from typing import Callable

from reportlab.pdfbase.pdfmetrics import stringWidth

from app.drawing_generator import pdf_builder as pb

__all__ = [
    "A_A_RELATIONSHIP",
    "B_B_RELATIONSHIP",
    "panel_for_view",
    "draw_view_aa_relationship",
    "draw_view_bb_relationship",
]


@dataclasses.dataclass(frozen=True)
class RelationshipEvidence:
    """The source-stated facts and the explicitly unresolved relationships."""

    view: str
    title_lines: tuple[str, ...]
    source_citation: str
    components: tuple[str, ...]
    unresolved: tuple[str, ...]
    holes: tuple[str, ...]
    dimensions: tuple[str, ...]


A_A_RELATIONSHIP = RelationshipEvidence(
    view="VIEW A-A",
    title_lines=("A-A", "ASSEMBLY RELATIONSHIP", "SOURCE-REFERENCE"),
    source_citation="SELBY-C1136 sheet 005 rev A, page 5, VIEW A-A details",
    components=("PL008 — 180 x 340 x 20", "CL004 — 90 x 10EA x 165"),
    unresolved=(
        "CL004 TO PL008 ATTACHMENT OFFSET / ORIENTATION",
        "NOT DIMENSIONED IN SOURCE — UNVERIFIED",
    ),
    holes=("PL008: 4 x 22", "CL004: 2 x 18"),
    dimensions=("PL008: 85|170|85 / 340; 45|90|45 / 180",
                "CL004: 38|90|37 / 165; 90 x 10EA",
                "CL004 across-leg hole line as drawn (centre of the 90 leg)"),
)

B_B_RELATIONSHIP = RelationshipEvidence(
    view="VIEW B-B",
    title_lines=("B-B", "PLATE STACK", "SOURCE-REFERENCE"),
    source_citation="SELBY-C1136 sheet 005 rev A, page 5, VIEW B-B",
    components=("PL018 — 160 x 10 x 298 NEA", "PL032 — 165 x 10 x 304 FAR",
                "PL025 — 81 x 10 x 80 FAR"),
    unresolved=(
        "THROUGH-THICKNESS STACK OFFSETS",
        "NOT DIMENSIONED IN SOURCE — EXPLODED; UNVERIFIED",
    ),
    holes=("PL018: 2 x 18",),
    dimensions=("PL018: 96|140|62 / 298; 31|129 / 160",
                "Widths: 165 / 160 / 81; thickness 10",
                "82|83 width split"),
)


def _wrap(text: str, font, size: float, width_mm: float) -> list[str]:
    width_pt = width_mm * 72 / 25.4
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if stringWidth(trial, *font) <= width_pt:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _line(c, x_mm, y_mm, text, font=pb.FONT_INFO_LABEL, width_mm=None):
    """Draw one line, wrapping only when a width is supplied; returns lines used."""
    lines = _wrap(text, font, font[1], width_mm) if width_mm is not None else [text]
    for line in lines:
        c.setFont(*font)
        c.drawString(pb._pt(x_mm), pb._pt(y_mm), line)
        y_mm -= font[1] * 25.4 / 72 + 1.0
    return y_mm


def _box(c, x_mm, y_mm, width_mm, height_mm):
    c.setLineWidth(pb.LW_OBJECT)
    c.rect(pb._pt(x_mm), pb._pt(y_mm), pb._pt(width_mm), pb._pt(height_mm), stroke=1, fill=0)


def _centerline(c, x1, y1, x2, y2):
    c.setLineWidth(pb.LW_CENTERLINE)
    c.setDash(pb.CENTERLINE_DASH)
    c.line(pb._pt(x1), pb._pt(y1), pb._pt(x2), pb._pt(y2))
    c.setDash([])


def _hole(c, x_mm, y_mm, diameter_mm):
    c.setLineWidth(pb.LW_OBJECT)
    c.circle(pb._pt(x_mm), pb._pt(y_mm), pb._pt(diameter_mm / 2.0), stroke=1, fill=0)
    c.setLineWidth(pb.LW_CENTERLINE)
    half = diameter_mm / 2.0 + 1.5
    c.line(pb._pt(x_mm - half), pb._pt(y_mm), pb._pt(x_mm + half), pb._pt(y_mm))
    c.line(pb._pt(x_mm), pb._pt(y_mm - half), pb._pt(x_mm), pb._pt(y_mm + half))


def _frame_and_title(c, x_mm, top_mm, width_mm, evidence: RelationshipEvidence) -> float:
    """Draw the frame from the top down and return the cursor below the title."""
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(x_mm), pb._pt(top_mm - 4.0), pb._pt(width_mm), pb._pt(4.0),
           stroke=1, fill=0)
    cursor = top_mm - 10.0
    for line in evidence.title_lines:
        c.setFont(*pb.FONT_NOTES_HEADING)
        c.drawString(pb._pt(x_mm + 2), pb._pt(cursor), line)
        cursor -= pb.FONT_NOTES_HEADING[1] * 25.4 / 72 + 1.0
    return cursor


def draw_view_aa_relationship(c, origin_mm, max_width_mm, max_height_mm):
    """Draw the A-A source-reference relationship panel. Returns (width, height) used."""
    x, y = origin_mm
    width = max_width_mm
    top = y + max_height_mm
    cursor = _frame_and_title(c, x, top, width, A_A_RELATIONSHIP)

    # PL008 face: width 180 horizontal, depth 340 vertical; holes at 45/135 across the
    # width and 85/255 along the depth (the source's 45|90|45 and 85|170|85 chains).
    plate_scale = min(0.18, (width - 8.0) / 180.0, 56.0 / 340.0)
    plate_w, plate_h = 180 * plate_scale, 340 * plate_scale
    plate_x = x + (width - plate_w) / 2
    plate_y = cursor - plate_h
    _box(c, plate_x, plate_y, plate_w, plate_h)
    for hx, hy in ((45, 85), (135, 85), (45, 255), (135, 255)):
        _hole(c, plate_x + hx * plate_scale, plate_y + (340 - hy) * plate_scale,
              22 * plate_scale)
    c.setFont(*pb.FONT_TB_LABEL)
    c.drawString(pb._pt(plate_x), pb._pt(plate_y - 3.5), "PL008  180 x 340 x 20   4 x 22")
    cursor = plate_y - 8.0

    # CL004 face: 165 long x 90 wide; 2 x 18 at 38/128 along the 165 and the leg centreline.
    cleat_scale = min(plate_scale, (width - 8.0) / 165.0, 34.0 / 90.0)
    cleat_w, cleat_h = 165 * cleat_scale, 90 * cleat_scale
    cleat_x = x + (width - cleat_w) / 2
    cleat_y = cursor - cleat_h
    _box(c, cleat_x, cleat_y, cleat_w, cleat_h)
    for hx in (38, 128):
        _hole(c, cleat_x + hx * cleat_scale, cleat_y + 45 * cleat_scale, 18 * cleat_scale)
    c.setFont(*pb.FONT_TB_LABEL)
    c.drawString(pb._pt(cleat_x), pb._pt(cleat_y - 3.5),
                 "CL004  90 x 10EA x 165   2 x 18")
    # The angle's L-profile, source-stated 90 x 90 x 10, drawn beside the face. Try the
    # right side first, then the left; if neither has room the face and its holes still
    # carry the source geometry, and nothing is invented.
    leg = max(1.2, 10 * cleat_scale)
    arm = 90 * cleat_scale
    for lx in (cleat_x + cleat_w + 2.0, cleat_x - arm - 2.0):
        if x + 1.0 <= lx and lx + arm <= x + width - 1.0 and cleat_h >= arm:
            c.setLineWidth(pb.LW_OBJECT)
            c.rect(pb._pt(lx), pb._pt(cleat_y), pb._pt(leg), pb._pt(arm),
                   stroke=1, fill=0)
            c.rect(pb._pt(lx), pb._pt(cleat_y), pb._pt(arm), pb._pt(leg),
                   stroke=1, fill=0)
            c.setFont(*pb.FONT_TB_LABEL)
            c.drawString(pb._pt(lx), pb._pt(cleat_y - 2.8), "L 90x90x10")
            break
    cursor = cleat_y - 10.0

    c.setFont(*pb.FONT_TB_LABEL)
    c.drawString(pb._pt(x + 2), pb._pt(cursor), "PL008 85|170|85 / 45|90|45")
    cursor -= 6.0
    c.drawString(pb._pt(x + 2), pb._pt(cursor), "CL004 38|90|37 / 165; 2 x 18")
    cursor -= 6.0
    for text in A_A_RELATIONSHIP.unresolved:
        lines = _wrap(text, pb.FONT_TB_LABEL, pb.FONT_TB_LABEL[1], width - 4.0)
        for line in lines:
            c.setFont(*pb.FONT_TB_LABEL)
            c.drawString(pb._pt(x + 2), pb._pt(cursor), line)
            cursor -= 4.2
    lines = _wrap(f"SOURCE: {A_A_RELATIONSHIP.source_citation}",
                  pb.FONT_TB_LABEL, pb.FONT_TB_LABEL[1], width - 4.0)
    for line in lines:
        c.setFont(*pb.FONT_TB_LABEL)
        c.drawString(pb._pt(x + 2), pb._pt(cursor), line)
        cursor -= 3.4
    used_h = top - cursor + 4.0
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(x), pb._pt(top - used_h), pb._pt(width), pb._pt(used_h),
           stroke=1, fill=0)
    return width, used_h


def draw_view_bb_relationship(c, origin_mm, max_width_mm, max_height_mm):
    """Draw the B-B source-reference plate-stack panel. Returns (width, height) used."""
    x, y = origin_mm
    width = max_width_mm
    top = y + max_height_mm
    cursor = _frame_and_title(c, x, top, width, B_B_RELATIONSHIP)

    # Stack cross-sections: widths 165 / 160 / 81, thickness 10, exploded for clarity.
    stack_scale = min(0.18, (width - 10.0) / 165.0)
    for label, plate_width, gap in (
        ("PL032 FAR 165 x 10", 165, 7.0),
        ("PL018 NEA 160 x 10", 160, 7.0),
        ("PL025 FAR 81 x 10", 81, 0.0),
    ):
        bar_w = plate_width * stack_scale
        bar_h = max(1.5, 10 * stack_scale)
        bar_x = x + (width - bar_w) / 2
        bar_y = cursor - bar_h
        _box(c, bar_x, bar_y, bar_w, bar_h)
        c.setFont(*pb.FONT_TB_LABEL)
        c.drawString(pb._pt(x + 2), pb._pt(bar_y - 3.2), label)
        if plate_width == 165:
            split = bar_x + 82 * stack_scale
            _centerline(c, split, bar_y - 1.0, split, bar_y + bar_h + 1.0)
            c.drawString(pb._pt(split - 5.0), pb._pt(bar_y + bar_h + 1.5), "82|83")
        cursor = bar_y - 6.0 - gap

    # PL018 face inset: 160 x 298, 2 x 18 at 96/236 along 298 and 31 from the near edge.
    face_scale = min(0.10, (width - 10.0) / 160.0, 32.0 / 298.0)
    face_w, face_h = 160 * face_scale, 298 * face_scale
    face_x = x + (width - face_w) / 2
    face_y = cursor - face_h
    _box(c, face_x, face_y, face_w, face_h)
    # Reviewed centres are (along_length, along_width) = (96,31) and (236,31): along the
    # 298 length at 96/236, and 31 across the 160 width. The face is drawn 160 wide x 298
    # tall, so the across offset is X and the two length positions are Y.
    for hy in (96, 236):
        _hole(c, face_x + 31 * face_scale, face_y + (298 - hy) * face_scale,
              18 * face_scale)
    c.setFont(*pb.FONT_TB_LABEL)
    c.drawString(pb._pt(face_x), pb._pt(face_y - 3.5),
                 "PL018 2 x 18  96|140|62 / 298; 31|129 / 160")
    cursor = face_y - 8.0

    for text in B_B_RELATIONSHIP.unresolved:
        lines = _wrap(text, pb.FONT_TB_LABEL, pb.FONT_TB_LABEL[1], width - 4.0)
        for line in lines:
            c.setFont(*pb.FONT_TB_LABEL)
            c.drawString(pb._pt(x + 2), pb._pt(cursor), line)
            cursor -= 4.2
    lines = _wrap(f"SOURCE: {B_B_RELATIONSHIP.source_citation}",
                  pb.FONT_TB_LABEL, pb.FONT_TB_LABEL[1], width - 4.0)
    for line in lines:
        c.setFont(*pb.FONT_TB_LABEL)
        c.drawString(pb._pt(x + 2), pb._pt(cursor), line)
        cursor -= 3.4
    used_h = top - cursor + 4.0
    c.setLineWidth(pb.LW_TITLE_BLOCK)
    c.rect(pb._pt(x), pb._pt(top - used_h), pb._pt(width), pb._pt(used_h),
           stroke=1, fill=0)
    return width, used_h


_PANELS: dict[str, Callable] = {
    "VIEW A-A": draw_view_aa_relationship,
    "VIEW B-B": draw_view_bb_relationship,
}


def panel_for_view(view: str) -> Callable | None:
    """The relationship panel for one source view, or None for an unrelated view."""
    return _PANELS.get(view)
