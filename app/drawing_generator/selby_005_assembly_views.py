"""SELBY C1136 SHEET 005 — OVERALL ELEVATION AND SECTION C-C (source-reference views).

WHAT THESE ARE
==============
Two deterministic drawing sheets that reproduce the source's own overall elevation and
SECTION C-C information for the 005 assembly:

  * `SHEET005-OVERALL` — 005 / 310UB40 / 5017 LG, the 5137 overall envelope, the N/S
    fitting dimensions 4455 + 562, the F/S fitting dimensions 5017 + 20, the A-A and B-B
    connection groups and their source plate labels.
  * `SHEET005-SECTION-C-C` — the source's plate-stack section: PL032's 304 x 165 outline,
    PL025's section face with the 66/15 chain and the 45-degree cut at the bottom-left
    corner the chain fixes, and the PL018 NEA plate with its hole; near/far labels from the
    source. PL025's material-list length (80) is carried only by the plate identity text;
    the section's own chain states 66 + 15 = 81, and that is what the face is drawn to.

PL018 IN SECTION C-C — UNVERIFIED
=================================
The pinned source's SECTION C-C draws PL018 EDGE-ON (plate thickness, bolt heads crossed by
centre lines, an adjacent L-shaped bracket) and dimensions no hole spacing there. The
explicit `2 X 18` layout is dimensioned only in VIEW B-B: 96|140|62 along the 298 mm length
and 31|129 across the 160 mm width. This sheet therefore does not claim the source's section
profile: it keeps a single-circle face presentation and states, on the drawing itself, that
the PL018 section representation is UNVERIFIED and that the face/hole detail is VIEW B-B
evidence. A second hole is deliberately NOT drawn — applying VIEW B-B's layout to the
section's cut plane requires an engineering decision, not an inferred placement.

WHAT THEY ARE NOT
=================
They are NOT projections of the reviewed 3D connection placements. The source's fitting
positions (N/S at 4455, F/S 5017+20, 5137 overall) are not reconciled with the reviewed
A-A/B-B placements (A-A at Z 0..5017; B-B plates at Z ~4713..5017 plus a 10 mm plate to
5027), so these views reproduce the SOURCE's stated layout and are labelled as
source-reference views. The parity report records that component-placement inconsistency
separately as UNVERIFIED.

Every dimension and label here comes from the pinned `app.accuracy.selby_sheet_005`
reference. Nothing is inferred from the reviewed geometry that the source does not state,
and no plate thickness, offset, weld or orientation is invented.
"""
from __future__ import annotations

import dataclasses
from io import BytesIO

from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.accuracy.selby_sheet_005 import (
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_ID,
    SOURCE_ISSUE_DATE,
    SOURCE_OVERALL,
    SOURCE_PROJECT_NAME,
    SOURCE_REVISION,
    SOURCE_SECTION_CC,
    SOURCE_UNITS,
)
from app.drawing_generator import pdf_builder as pb

# Both sheets are canvassed with `invariant=1`: ReportLab then fixes its document metadata
# (creation date and ID), so repeated builds from the pinned reference are byte-identical.
# A per-run timestamp would make the artifact identity move with the clock.

__all__ = [
    "AssemblyViewArtifact",
    "OVERALL_DRAWING_NUMBER",
    "SECTION_CC_DRAWING_NUMBER",
    "build_overall_elevation_view",
    "build_section_c_c_view",
    "build_selby_005_views",
]

OVERALL_DRAWING_NUMBER = "SHEET005-OVERALL"
SECTION_CC_DRAWING_NUMBER = "SHEET005-SECTION-CC"
PARENT_ASSEMBLY = "SHEET-005"
PROJECT_ID = "PROJ-7AV-SELBY"

_SCALE_OVERALL = "1:16"
_SCALE_SECTION = "1:3"


@dataclasses.dataclass(frozen=True)
class AssemblyViewArtifact:
    """One generated source-reference view, with its identity and required text."""
    drawing_number: str
    parent_assembly: str
    source_view: str
    source_document_sha256: str
    source_citation: str
    pdf_bytes: bytes
    required_text: tuple[str, ...]


def _date_text() -> str:
    return SOURCE_ISSUE_DATE.strftime("%d/%m/%Y")


def _title(c, title: str, subtitle: str) -> None:
    c.setFont(*pb.FONT_SHEET_TITLE)
    c.drawString(pb._pt(16), pb._pt(281), title)
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(16), pb._pt(273), subtitle)


def _note(c, lines, x=16.0, y=100.0, line_height=4.2) -> None:
    c.setFont(*pb.FONT_INFO_LABEL)
    cursor = y
    for line in lines:
        c.drawString(pb._pt(x), pb._pt(cursor), line)
        cursor -= line_height


def _title_block(c, *, drawing_number: str, source_view: str, scale: str) -> None:
    ox, oy_bottom, width = 264.0, 16.0, 140.0
    title_h, subtitle_h, row_h = 9.0, 6.5, 4.2 + 6.3
    rows = 6  # admin, project, source SHA, source view, parent assembly, status
    total_h = title_h + subtitle_h + row_h * rows
    top = oy_bottom + total_h
    c.setLineWidth(pb.LW_BORDER_OUTER)
    c.rect(pb._pt(ox), pb._pt(oy_bottom), pb._pt(width), pb._pt(total_h), stroke=1, fill=0)
    cursor = top
    c.setFont(*pb.FONT_SHEET_TITLE)
    c.drawString(pb._pt(ox + 3), pb._pt(cursor - title_h + 2.5), "STEELSPEC")
    cursor -= title_h
    c.setLineWidth(pb.LW_BORDER_OUTER)
    c.line(pb._pt(ox), pb._pt(cursor), pb._pt(ox + width), pb._pt(cursor))
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(ox + 3), pb._pt(cursor - subtitle_h + 2), "FABRICATION DRAWING")
    cursor -= subtitle_h
    c.line(pb._pt(ox), pb._pt(cursor), pb._pt(ox + width), pb._pt(cursor))
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("DRAWING NO.", drawing_number), ("REV", SOURCE_REVISION), ("DATE", _date_text()),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("PROJECT NAME", SOURCE_PROJECT_NAME), ("PROJECT ID", PROJECT_ID),
        ("SOURCE DRAWING", SOURCE_DRAWING_ID),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("SOURCE SHA-256", SOURCE_DOCUMENT_SHA256),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("SOURCE VIEW", source_view),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("PARENT ASSEMBLY", PARENT_ASSEMBLY),
    ])
    pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("UNITS", SOURCE_UNITS), ("SCALE", scale), ("PAGE", "1 OF 1"),
    ])


def _plate(c, x, y, width, height, *, width_lw=pb.LW_OBJECT) -> None:
    c.setLineWidth(width_lw)
    c.rect(pb._pt(x), pb._pt(y), pb._pt(width), pb._pt(height), stroke=1, fill=0)


def _callout(c, text, x, y, target, *, anchor_x=None) -> None:
    """A source label and a thin leader to its plate feature."""
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(x), pb._pt(y), text)
    start_x = anchor_x if anchor_x is not None else x + 1.0
    # Shared drafting leader primitive: thin line, filled arrowhead at the feature. Positions
    # and label text are unchanged.
    pb._draw_leader(c, start_x, y - 1.0, target[0], target[1])


# ======================================================================================
# Sheet 1 — overall elevation
# ======================================================================================
def build_overall_elevation_view() -> AssemblyViewArtifact:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A3), invariant=1)
    pb._draw_border(c)
    _title(c, "SHEET 005 — OVERALL ELEVATION",
           "SOURCE: SELBY-C1136 sheet 005 rev A, page 5 — OVERALL ELEVATION")

    scale = 1 / 16
    member_left = 30.25
    member_length_page = SOURCE_OVERALL["length_mm"] * scale          # 313.56
    member_right = member_left + member_length_page                    # 343.81
    overall_left = member_left - SOURCE_OVERALL["aa_projection_mm"] * scale  # 24.0
    overall_right = member_right + SOURCE_OVERALL["fs_fittings_mm"][1] * scale  # 345.06
    ns_x = member_left + SOURCE_OVERALL["ns_fittings_mm"][0] * scale   # 308.69
    depth = SOURCE_OVERALL["depth_mm"] * scale                         # 19.0
    top = 170.0
    bottom = top - depth

    # Carrier: UB outline in elevation — outer depth plus the two flange faces.
    _plate(c, member_left, bottom, member_length_page, depth)
    flange = 11.8 * scale
    c.setLineWidth(pb.LW_EXTENSION)
    c.line(pb._pt(member_left), pb._pt(top - flange), pb._pt(member_right), pb._pt(top - flange))
    c.line(pb._pt(member_left), pb._pt(bottom + flange), pb._pt(member_right), pb._pt(bottom + flange))

    # A-A group at the left end. The 100 mm left projection is the source envelope residual
    # (5137 - 5017 - 20); the plate lengths/heights are the source's own labels.
    _plate(c, overall_left, 154.875, 340 * scale, 180 * scale)
    _plate(c, overall_left, 157.7, 165 * scale, 90 * scale)
    pl008_label = "PL008-180X20FLX340LG FAR"
    cl004_label = "CL004-90X10EAX165LG"
    # The leader leaves from the END of the label, not from a guessed x. An anchor inside the
    # text draws the leader through its own letters.
    _callout(c, pl008_label, 16, 176.0,
             (overall_left + 340 * scale / 2, 166.125),
             anchor_x=16 + c.stringWidth(pl008_label, *pb.FONT_INFO_LABEL) + 1)
    _callout(c, cl004_label, 16, 148.0,
             (overall_left + 165 * scale / 2, 163.325),
             anchor_x=16 + c.stringWidth(cl004_label, *pb.FONT_INFO_LABEL) + 1)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(16), pb._pt(128), "VIEW A-A")

    # B-B group at the N/S fitting. The source labels carry the near/far side.
    _plate(c, ns_x, 155.34, 304 * scale, 165 * scale)
    _plate(c, ns_x, 155.5, 298 * scale, 160 * scale)
    _plate(c, ns_x, 157.97, 80 * scale, 81 * scale)
    _callout(c, "PL018-160X10PLX298LG NEA", 350, 167.0,
             (ns_x + 298 * scale / 2, 165.5), anchor_x=350)
    _callout(c, "PL032-165X10PLX304LG FAR", 350, 161.0,
             (ns_x + 304 * scale / 2, 165.66), anchor_x=350)
    _callout(c, "PL025-81X10PLX80LG", 350, 155.0,
             (ns_x + 80 * scale / 2, 163.03), anchor_x=350)
    # F/S fitting at the member end, 20 mm beyond.
    _plate(c, member_right, 151.0,
           SOURCE_OVERALL["fs_fittings_mm"][1] * scale, 19.0)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(350), pb._pt(148), "VIEW B-B")

    # Member identity.
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(member_left + 5), pb._pt(top + 13),
                 "310UB40 - 5017 LG   ( 304.0 X 165.0 )")
    c.setFont(*pb.FONT_TB_VALUE)
    # Inside the carrier web, clear of the A-A plates and of the PL008 callout above.
    c.drawString(pb._pt(member_left + 20), pb._pt(top - 5), "005")

    # N/S fitting chain (4455 + 562) above the member.
    NS1, NS2 = SOURCE_OVERALL["ns_fittings_mm"]
    pb._draw_horizontal_dim(c, member_left, ns_x, 188, f"{NS1:g}", ext1_y=top, ext2_y=top)
    pb._draw_horizontal_dim(c, ns_x, member_right, 188, f"{NS2:g}", ext1_y=top, ext2_y=top)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(overall_right + 4), pb._pt(187), "N/S FITTINGS")

    # Overall and F/S chains below the member.
    pb._draw_horizontal_dim(c, overall_left, overall_right, 141,
                            f"{SOURCE_OVERALL['overall_mm']:g} OVERALL",
                            ext1_y=bottom, ext2_y=bottom)
    pb._draw_horizontal_dim(c, member_left, member_right, 133,
                            f"{SOURCE_OVERALL['fs_fittings_mm'][0]:g}",
                            ext1_y=bottom, ext2_y=bottom)
    pb._draw_horizontal_dim(c, member_right, overall_right, 133,
                            f"{SOURCE_OVERALL['fs_fittings_mm'][1]:g}",
                            ext1_y=bottom, ext2_y=bottom)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(overall_right + 4), pb._pt(132), "F/S FITTINGS")

    _note(c, [
        "SOURCE-REFERENCE VIEW — dimensions, fitting positions and plate labels are read from",
        "SELBY-C1136 sheet 005 rev A, page 5. The reviewed 3D connection placements are not",
        "reconciled with the source's N/S/F-S fitting positions; that consistency is UNVERIFIED.",
        "The 134 connection detail dimension is carried by VIEW B-B, not this overall view.",
    ], x=16, y=112)
    # The 1:16 scale is a presentation choice; all values are the source's own.
    _title_block(c, drawing_number=OVERALL_DRAWING_NUMBER,
                 source_view="OVERALL ELEVATION", scale=_SCALE_OVERALL)
    c.showPage()
    c.save()

    required = (
        "SHEET 005", "OVERALL ELEVATION", "005", "310UB40", "5017", "304.0 X 165.0",
        "4455", "562", "5137 OVERALL", "N/S FITTINGS", "F/S FITTINGS",
        "PL008-180X20FLX340LG FAR", "CL004-90X10EAX165LG",
        "PL018-160X10PLX298LG NEA", "PL032-165X10PLX304LG FAR", "PL025-81X10PLX80LG",
        SOURCE_DOCUMENT_SHA256, PARENT_ASSEMBLY,
    )
    return AssemblyViewArtifact(
        drawing_number=OVERALL_DRAWING_NUMBER, parent_assembly=PARENT_ASSEMBLY,
        source_view="OVERALL ELEVATION", source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_citation=SOURCE_OVERALL["citation"], pdf_bytes=buffer.getvalue(),
        required_text=required,
    )


# ======================================================================================
# Sheet 2 — SECTION C-C
# ======================================================================================
def build_section_c_c_view() -> AssemblyViewArtifact:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A3), invariant=1)
    pb._draw_border(c)
    _title(c, "SHEET 005 — SECTION C-C",
           "SOURCE: SELBY-C1136 sheet 005 rev A, page 5 — SECTION C-C")

    scale = 1 / 3
    # PL032 — 304 x 165 outline.
    pl032_x, pl032_y = 40.0, 150.0
    pl032_w, pl032_h = 304 * scale, 165 * scale
    _plate(c, pl032_x, pl032_y, pl032_w, pl032_h)
    pb._draw_horizontal_dim(c, pl032_x, pl032_x + pl032_w, pl032_y + pl032_h + 10,
                            "304", ext1_y=pl032_y + pl032_h, ext2_y=pl032_y + pl032_h)
    pb._draw_vertical_dim(c, pl032_y, pl032_y + pl032_h, pl032_x - 10,
                          "165", ext1_x=pl032_x, ext2_x=pl032_x)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(pl032_x), pb._pt(pl032_y - 8), "165X10PL X 304")
    c.drawString(pb._pt(pl032_x + 8), pb._pt(pl032_y - 13), "1 X PL032      FAR")

    # PL025 — the source's section face with a 15 x 15 45-degree cut at the BOTTOM-LEFT.
    # The source's own chain fixes the corner: 66 upper + 15 lower vertically and 15 left +
    # 66 right horizontally. The face is drawn at the chain's 81 mm (66 + 15), which is what
    # the section states; the material-list length 80 is carried by the identity text below.
    pl025_x, pl025_y = 170.0, 150.0
    chain_66, chain_15 = SOURCE_SECTION_CC["pl025"]["chain_mm"]
    b = chain_15 * scale                                # 5
    pl025_w = pl025_h = (chain_66 + chain_15) * scale   # 27 = 81 mm
    points = [(0, b), (b, 0), (pl025_w, 0),
              (pl025_w, pl025_h), (0, pl025_h)]
    path = c.beginPath()
    path.moveTo(pb._pt(pl025_x + points[0][0]), pb._pt(pl025_y + points[0][1]))
    for x, y in points[1:]:
        path.lineTo(pb._pt(pl025_x + x), pb._pt(pl025_y + y))
    path.close()
    c.setLineWidth(pb.LW_OBJECT)
    c.drawPath(path, stroke=1, fill=0)
    pb._draw_horizontal_dim(c, pl025_x, pl025_x + pl025_w, pl025_y + pl025_h + 10,
                            "81", ext1_y=pl025_y + pl025_h, ext2_y=pl025_y + pl025_h)
    pb._draw_vertical_dim(c, pl025_y, pl025_y + pl025_h, pl025_x - 10,
                          "81", ext1_x=pl025_x, ext2_x=pl025_x)
    pb._draw_vertical_dim(c, pl025_y + b, pl025_y + pl025_h, pl025_x - 4,
                          f"{chain_66:g}", ext1_x=pl025_x, ext2_x=pl025_x)
    pb._draw_vertical_dim(c, pl025_y, pl025_y + b, pl025_x - 4,
                          f"{chain_15:g}", ext1_x=pl025_x, ext2_x=pl025_x)
    pb._draw_horizontal_dim(c, pl025_x, pl025_x + b, pl025_y - 8,
                            f"{chain_15:g}", ext1_y=pl025_y, ext2_y=pl025_y)
    pb._draw_horizontal_dim(c, pl025_x + b, pl025_x + pl025_w, pl025_y - 8,
                            f"{chain_66:g}", ext1_y=pl025_y, ext2_y=pl025_y)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(pl025_x), pb._pt(pl025_y - 16), "81X10PL X 80")
    c.drawString(pb._pt(pl025_x + 8), pb._pt(pl025_y - 21), "1 X PL025      FAR")

    # PL018 — 298 x 160 near-side plate with its 2 x 18 hole detail.
    pl018_x, pl018_y = 175.0, 205.0
    pl018_w, pl018_h = 298 * scale, 160 * scale        # 99.3, 53.3
    _plate(c, pl018_x, pl018_y, pl018_w, pl018_h)
    hole_x = pl018_x + 96 * scale
    hole_y = pl018_y + pl018_h - 31 * scale
    c.setLineWidth(pb.LW_OBJECT)
    c.circle(pb._pt(hole_x), pb._pt(hole_y), pb._pt(9.0 * scale), stroke=1, fill=0)
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(pl018_x), pb._pt(pl018_y + pl018_h + 7),
                 "PL018-160X10PLX298LG  NEA")
    # MILESTONE 6A — the source's SECTION C-C shows PL018 edge-on and dimensions no hole
    # spacing. The two 18 mm holes and their 96|140|62 / 31|129 layout are stated only in
    # VIEW B-B. A second hole is deliberately not drawn: placing it in this section view
    # requires a decision about the section's cut plane, not a spacing inference.
    # The evidence boundary is printed to the right of PL025's dimensions, clear of both
    # the PL018 plate above and the PL025 dimension chain to the left.
    note_x = 205
    c.drawString(pb._pt(note_x), pb._pt(pl018_y - 6),
                 "2 X 18 HOLES (VIEW B-B): 96|140|62 / 298; 31|129 / 160")
    c.drawString(pb._pt(note_x), pb._pt(pl018_y - 11),
                 "PL018 SECTION REPRESENTATION: UNVERIFIED")
    c.drawString(pb._pt(note_x), pb._pt(pl018_y - 16),
                 "SOURCE SECTION C-C SHOWS PL018 EDGE-ON, BOLTS UNDIMENSIONED.")
    c.drawString(pb._pt(note_x), pb._pt(pl018_y - 21),
                 "FACE VIEW + HOLE DETAIL ARE VIEW B-B EVIDENCE, NOT SECTION C-C.")
    _callout(c, "NEAR SIDE", pl018_x + pl018_w + 5, pl018_y + pl018_h - 6,
             (pl018_x + pl018_w, pl018_y + pl018_h - 6), anchor_x=pl018_x + pl018_w + 5)

    # Section identity and near/far orientation.
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(40), pb._pt(250), "SECTION C - C")
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(40), pb._pt(244),
                 "Plate stack at the 005 N/S fitting — PL018 NEA; PL032 / PL025 FAR.")

    _note(c, [
        "SOURCE-REFERENCE SECTION — plate outlines, 66/15 chain, 45-degree cut and near/far",
        "labels are read from SELBY-C1136 sheet 005 rev A, page 5. The reviewed 3D connection",
        "placements are not reconciled with the source section plane at the 4455 N/S fitting;",
        "that consistency is UNVERIFIED. No weld, offset or orientation is invented here.",
    ], x=16, y=112)
    _title_block(c, drawing_number=SECTION_CC_DRAWING_NUMBER,
                 source_view="SECTION C-C", scale=_SCALE_SECTION)
    c.showPage()
    c.save()

    required = (
        "SHEET 005", "SECTION C-C", "304", "165", "81", "66", "15",
        "PL032", "PL025", "PL018", "NEA", "FAR",
        "165X10PL X 304", "81X10PL X 80", "PL018-160X10PLX298LG",
        # MILESTONE 6A — the PL018 evidence boundary is part of the artifact's own contract.
        "PL018 SECTION REPRESENTATION: UNVERIFIED", "96|140|62", "31|129",
        SOURCE_DOCUMENT_SHA256, PARENT_ASSEMBLY,
    )
    return AssemblyViewArtifact(
        drawing_number=SECTION_CC_DRAWING_NUMBER, parent_assembly=PARENT_ASSEMBLY,
        source_view="SECTION C-C", source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_citation=SOURCE_SECTION_CC["citation"], pdf_bytes=buffer.getvalue(),
        required_text=required,
    )


def build_selby_005_views() -> tuple[AssemblyViewArtifact, ...]:
    return (build_overall_elevation_view(), build_section_c_c_view())
