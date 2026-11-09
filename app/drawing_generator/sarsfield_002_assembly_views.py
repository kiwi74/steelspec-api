"""SARSFIELD FABS DRAWING 002 REV 2 — OVERALL ELEVATION (source-reference view).

WHAT THIS IS
============
One deterministic source-reference sheet that reproduces the values the pinned source
prints in the overall elevation on FABS drawing 002 Rev 2, page 2:

  * overall `2306 O/ALL`;
  * member `89X6.0SHS x 2286 LENGTH`;
  * dimension chains `100 | 200 | 1986` and `0 | 100 | 300 | 2286`;
  * top-flange hole notation `T/FLG HLS`.

It is consumed through the existing `AssemblyViewArtifact` contract and the existing
`build_fabrication_package(views=..., required_views=("OVERALL ELEVATION",))` interface.
It adds no new package or coverage mechanism.

WHAT IT DOES NOT DO
===================
Every value is the source's own printed value. The view does NOT project the reviewed 3D
model, does NOT draw PL062, does NOT invent plate geometry, hole coordinates, plate
orientation or attachment details, and does NOT reconcile the source's `2306 O/ALL`
against the generated B-B envelope's `2296`. Those remain explicitly unresolved on the
sheet. The sheet therefore does not claim engineering approval, fabrication readiness or
project completeness.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from io import BytesIO

from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

from app.accuracy.sarsfield_002_inventory import (
    PROJECT_ID,
    SARSFIELD_002_REV_2_ISSUE,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_ID,
    SOURCE_DRAWING_NUMBER,
    SOURCE_PAGE_NUMBER,
    SOURCE_REVISION,
)
from app.drawing_generator import pdf_builder as pb
# The existing contract type is reused deliberately. No Selby value is imported or copied.
from app.drawing_generator.selby_005_assembly_views import AssemblyViewArtifact

__all__ = [
    "OVERALL_DRAWING_NUMBER",
    "PARENT_ASSEMBLY",
    "SOURCE_VIEW",
    "SARSFIELD_002_OVERALL_SOURCE",
    "Sarsfield002OverallElevationSource",
    "build_overall_elevation_view",
    "build_sarsfield_002_views",
]

OVERALL_DRAWING_NUMBER = "SARSFIELD-002-OVERALL"
PARENT_ASSEMBLY = "SARSFIELD-FABS-002"
SOURCE_VIEW = "OVERALL ELEVATION"
PROJECT_NAME = "60 Sarsfield Street"
UNITS = "mm"
SCALE_TEXT = "NTS"

#: Every remaining source conflict this view must keep visible. These lines are printed on
#: the sheet and are also validated so a caller cannot silently drop them.
_UNRESOLVED = (
    "2306 VS 2296 GENERATED B-B ENVELOPE — NOT RECONCILED.",
    "PL062 GEOMETRY NOT DRAWN; A-A/PL062 CONNECTION, PLATE, HOLES AND ATTACHMENT "
    "REMAIN UNRESOLVED.",
    "SOURCE REV 2 EVIDENCED; ISSUE APPLICABILITY NOT ESTABLISHED.",
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _pinned(value, expected, field: str):
    if value != expected:
        raise ValueError(
            f"{field} must be the pinned source value {expected!r} (got {value!r})")
    return value


def _pinned_int(value, expected: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer (got {value!r})")
    if value != expected:
        raise ValueError(
            f"{field} must be the pinned source value {expected!r} (got {value!r})")
    return value


def _chain(value, expected: tuple[int, ...], field: str) -> tuple[int, ...]:
    if not isinstance(value, tuple) or len(value) != len(expected):
        raise ValueError(
            f"{field} must be the pinned source chain {expected!r} (got {value!r})")
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError(
                f"{field} must contain only integers (got {value!r})")
    if value != expected:
        raise ValueError(
            f"{field} must be the pinned source chain {expected!r} (got {value!r})")
    return value


@dataclasses.dataclass(frozen=True)
class Sarsfield002OverallElevationSource:
    """The exact source values the overall-elevation view is allowed to print.

    The defaults are the pinned FABS 002 Rev 2 page 2 values. Every field is validated in
    `__post_init__`; a caller cannot construct a source that would print an unsupported
    overall, length, chain, identity or limitation.
    """
    drawing_number: str = SOURCE_DRAWING_NUMBER
    revision: str = SOURCE_REVISION
    page_number: int = SOURCE_PAGE_NUMBER
    source_document_sha256: str = SOURCE_DOCUMENT_SHA256
    source_drawing_id: str = SOURCE_DRAWING_ID
    project_id: str = PROJECT_ID
    project_name: str = PROJECT_NAME
    parent_assembly: str = PARENT_ASSEMBLY
    source_view: str = SOURCE_VIEW
    overall_mm: int = 2306
    member_length_mm: int = 2286
    member_section: str = "89X6.0SHS"
    upper_chain_mm: tuple[int, ...] = (100, 200, 1986)
    lower_chain_mm: tuple[int, ...] = (0, 100, 300, 2286)
    top_flange_note: str = "T/FLG HLS"
    issue_date: datetime.date = SARSFIELD_002_REV_2_ISSUE.issue_date
    source_citation: str = (
        "SARSFIELD FABS drawing 002 rev 2, page 2, overall elevation: '2306 O/ALL'; "
        "member '89X6.0SHS x 2286 LENGTH'; chains 100/200/1986 and 0/100/300/2286; "
        "'T/FLG HLS'."
    )
    unresolved: tuple[str, ...] = _UNRESOLVED

    def __post_init__(self) -> None:
        _pinned(self.drawing_number, SOURCE_DRAWING_NUMBER, "drawing_number")
        _pinned(self.revision, SOURCE_REVISION, "revision")
        _pinned_int(self.page_number, SOURCE_PAGE_NUMBER, "page_number")
        if not isinstance(self.source_document_sha256, str) \
                or not _SHA256.fullmatch(self.source_document_sha256):
            raise ValueError(
                "source_document_sha256 must be a lowercase 64-character SHA-256")
        _pinned(self.source_document_sha256, SOURCE_DOCUMENT_SHA256,
                "source_document_sha256")
        _pinned(self.source_drawing_id, SOURCE_DRAWING_ID, "source_drawing_id")
        _pinned(self.project_id, PROJECT_ID, "project_id")
        _text(self.project_name, "project_name")
        _pinned(self.parent_assembly, PARENT_ASSEMBLY, "parent_assembly")
        _pinned(self.source_view, SOURCE_VIEW, "source_view")
        _pinned_int(self.overall_mm, 2306, "overall_mm")
        _pinned_int(self.member_length_mm, 2286, "member_length_mm")
        _pinned(self.member_section, "89X6.0SHS", "member_section")
        _chain(self.upper_chain_mm, (100, 200, 1986), "upper_chain_mm")
        _chain(self.lower_chain_mm, (0, 100, 300, 2286), "lower_chain_mm")
        _pinned(self.top_flange_note, "T/FLG HLS", "top_flange_note")
        _pinned(self.issue_date, SARSFIELD_002_REV_2_ISSUE.issue_date, "issue_date")
        _text(self.source_citation, "source_citation")
        if not isinstance(self.unresolved, tuple) or not self.unresolved:
            raise ValueError("unresolved must be a non-empty tuple of limitation strings")
        for item in self.unresolved:
            _text(item, "unresolved")
        joined = " ".join(self.unresolved)
        for needle in ("2306", "2296", "NOT RECONCILED", "PL062", "NOT DRAWN",
                       "REV 2", "APPLICABILITY"):
            if needle not in joined:
                raise ValueError(
                    f"unresolved must keep the source limitation {needle!r} visible")


SARSFIELD_002_OVERALL_SOURCE = Sarsfield002OverallElevationSource()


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


def _title_block(c, source: Sarsfield002OverallElevationSource) -> None:
    """The established STEELSPEC title block, carrying this source's own identity."""
    ox, oy_bottom, width = 264.0, 16.0, 140.0
    title_h, subtitle_h, row_h = 9.0, 6.5, 4.2 + 6.3
    rows = 7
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
        ("DRAWING NO.", OVERALL_DRAWING_NUMBER),
        ("REV", source.revision),
        ("DATE", source.issue_date.strftime("%d/%m/%Y")),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("PROJECT", source.project_name),
        ("PROJECT ID", source.project_id),
        ("SOURCE DRAWING", source.source_drawing_id),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("SOURCE SHA-256", source.source_document_sha256),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("SOURCE VIEW", source.source_view),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("PARENT ASSEMBLY", source.parent_assembly),
    ])
    cursor = pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("SOURCE PAGE", str(source.page_number)),
        ("UNITS", UNITS),
        ("SCALE", SCALE_TEXT),
    ])
    pb._draw_tb_grid_row(c, ox, cursor, width, [
        ("PAGE", "1 OF 1"),
        ("STATUS", "SOURCE REFERENCE"),
    ])


def _draw_member_view(c, source: Sarsfield002OverallElevationSource) -> None:
    """Draw only the member's source-stated envelope and chains.

    The member length is drawn to a presentation scale; the source's overall 2306 is placed
    as a source-stated callout, never as a dimension line, because the source does not state
    where the 20 mm difference from 2286 sits. That keeps PL062/attachment geometry and the
    2306-versus-2296 conflict visibly unresolved.
    """
    scale = 1 / 12
    member_left = 24.0
    member_length_page = source.member_length_mm * scale
    member_right = member_left + member_length_page
    section_depth_page = 89.0 * scale
    bottom = 168.0
    top = bottom + section_depth_page

    pb._draw_view_title(c, 24.0, 248.0, source.source_view)

    # A compact, explicit source-values block. The same values appear in the notes below;
    # repeating them here keeps the source statement readable on the sheet itself.
    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(24), pb._pt(236), "SOURCE VALUES (FABS 002 REV 2, PAGE 2)")
    c.setFont(*pb.FONT_INFO_LABEL)
    for index, line in enumerate((
        "OVERALL: 2306 O/ALL (SOURCE STATED)",
        f"MEMBER: {source.member_section} x {source.member_length_mm} LENGTH",
        "CHAINS: 100 | 200 | 1986 AND 0 | 100 | 300 | 2286",
        f"TOP FLANGE: {source.top_flange_note}",
        "PL062 GEOMETRY NOT DRAWN; 2306 VS 2296 NOT RECONCILED.",
    )):
        c.drawString(pb._pt(24), pb._pt(229 - index * 4.5), line)

    # Member envelope: the section's own 89 mm depth at the same presentation scale.
    c.setLineWidth(pb.LW_OBJECT)
    c.rect(pb._pt(member_left), pb._pt(bottom),
           pb._pt(member_length_page), pb._pt(section_depth_page), stroke=1, fill=0)
    c.setLineWidth(pb.LW_EXTENSION)
    c.setDash(4, 2)
    c.line(pb._pt(member_left), pb._pt(bottom + section_depth_page / 2),
           pb._pt(member_right), pb._pt(bottom + section_depth_page / 2))
    c.setDash()

    # Upper source chain: 100 | 200 | 1986, which sums to the member's 2286 length.
    x0 = member_left
    x1 = x0 + source.upper_chain_mm[0] * scale
    x2 = x1 + source.upper_chain_mm[1] * scale
    x3 = x2 + source.upper_chain_mm[2] * scale

    c.setFont(*pb.FONT_TB_SUBTITLE)
    c.drawString(pb._pt(x2 + 8), pb._pt(top + 5),
                 f"{source.member_section} x {source.member_length_mm} LENGTH")
    for left, right, label in ((x0, x1, "100"), (x1, x2, "200"), (x2, x3, "1986")):
        pb._draw_horizontal_dim(c, left, right, 198.0, label, ext1_y=top, ext2_y=top)

    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(member_right - 30), pb._pt(top + 12), source.top_flange_note)

    # Overall 2306 is source-stated, not a scaled dimension line: its composition is not
    # stated on the sheet and is deliberately not inferred.
    c.setFont(*pb.FONT_TB_VALUE)
    c.drawString(pb._pt(member_left), pb._pt(152.0), "2306 O/ALL (SOURCE STATED)")
    pb._draw_leader(c, member_left + 45.0, 155.0,
                    member_left + member_length_page / 2, top)

    # The lower chain is printed as source text; its plane is not reinterpreted.
    c.setFont(*pb.FONT_INFO_LABEL)
    c.drawString(pb._pt(24), pb._pt(143),
                 "CHAIN A: 100 | 200 | 1986  (SUM 2286)")
    c.drawString(pb._pt(24), pb._pt(138),
                 "CHAIN B: 0 | 100 | 300 | 2286  (SOURCE TEXT; PLANE NOT REINTERPRETED)")


def build_overall_elevation_view(
        source: Sarsfield002OverallElevationSource | None = None,
) -> AssemblyViewArtifact:
    """Build the deterministic Sarsfield 002 overall-elevation source-reference view."""
    source = source or SARSFIELD_002_OVERALL_SOURCE
    if not isinstance(source, Sarsfield002OverallElevationSource):
        raise TypeError(
            "source must be a Sarsfield002OverallElevationSource; arbitrary mappings are "
            "never converted into source values.")

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=landscape(A3), invariant=1)
    pb._draw_border(c)
    _title(c, "SARSFIELD FABS 002 — OVERALL ELEVATION",
           "SOURCE: SARSFIELD FABS DRAWING 002 REV 2, PAGE 2 — OVERALL ELEVATION")
    _draw_member_view(c, source)
    _note(c, [
        "SOURCE VALUES: OVERALL 2306 O/ALL; MEMBER 89X6.0SHS x 2286 LENGTH;",
        "CHAINS 100 | 200 | 1986 AND 0 | 100 | 300 | 2286; TOP FLANGE T/FLG HLS.",
        source.source_citation,
        "",
        "SOURCE-REFERENCE VIEW — REPRODUCES THE SOURCE'S STATED OVERALL VALUES ONLY.",
        "NOT A PROJECTION OF THE REVIEWED 3D MODEL; PL062 GEOMETRY IS NOT DRAWN.",
        "UNRESOLVED: " + source.unresolved[0],
        "UNRESOLVED: " + source.unresolved[1],
        "UNRESOLVED: " + source.unresolved[2],
        "NOT FABRICATION READY; THE WHOLE-PROJECT GATE REMAINS BLOCKED.",
    ], x=24, y=126, line_height=4.5)
    _title_block(c, source)
    c.showPage()
    c.save()

    required_text = (
        "SARSFIELD FABS DRAWING 002 REV 2",
        "OVERALL ELEVATION",
        "2306 O/ALL",
        f"{source.member_section} x {source.member_length_mm} LENGTH",
        "100 | 200 | 1986",
        "0 | 100 | 300 | 2286",
        "T/FLG HLS",
        "PL062 GEOMETRY NOT DRAWN",
        "2306 VS 2296",
        "NOT RECONCILED",
        "NOT FABRICATION READY",
        source.source_document_sha256,
        source.parent_assembly,
    )
    return AssemblyViewArtifact(
        drawing_number=OVERALL_DRAWING_NUMBER,
        parent_assembly=source.parent_assembly,
        source_view=source.source_view,
        source_document_sha256=source.source_document_sha256,
        source_citation=source.source_citation,
        pdf_bytes=buffer.getvalue(),
        required_text=required_text,
    )


def build_sarsfield_002_views() -> tuple[AssemblyViewArtifact, ...]:
    """The supplemental views this source supports; currently the overall elevation only."""
    return (build_overall_elevation_view(),)
