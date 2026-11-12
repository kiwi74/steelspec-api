"""Shared A3 sheet foundation for SteelSpec production shop sheets.

This is the Stage 1 foundation for the canonical shop package.  It provides the page
frame, masthead, status banner, structured title block, revision block and a bounded
notes area.  The title-block grid/status conventions are adapted from the proven
``app.drawing_generator.pdf_builder`` implementation; the typography and line weights
come from :mod:`app.drawing_generator.drafting_style`.  ``pdf_builder`` itself is not
modified here, so its existing PDFs keep their current behaviour.

The module is deliberately presentation-only.  It carries no engineering value, no
geometry and no project-specific rule.  Missing values are printed as given; approval
is never invented.

Long values are wrapped before they are shortened.  Each field is tried at the drafting
style's value size and stepped down only to a stated minimum; if a value still cannot be
fitted, the overflow is marked with an ellipsis so it is visible, never silently dropped.
Field labels and the grid boundaries around them are always drawn, so a shortened value
cannot be mistaken for a different field.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.drawing_generator.drafting_style import DEFAULT_STYLE

__all__ = [
    "PAGE_W_MM",
    "PAGE_H_MM",
    "FRAME_BOX",
    "INNER_BOX",
    "DRAWING_BOX",
    "TABLES_BOX",
    "NOTES_BOX",
    "TITLE_BLOCK_BOX",
    "REVISION_BOX",
    "SheetMetadata",
    "SheetZones",
    "draw_sheet_frame",
    "draw_title_block",
    "draw_sheet_status_row",
    "draw_revision_block",
    "draw_notes_area",
    "draw_tb_grid_row",
    "fit_text",
    "wrap_text",
]

PAGE_W_MM = landscape(A3)[0] / mm
PAGE_H_MM = landscape(A3)[1] / mm

#: A3 landscape page zones in millimetres, origin bottom-left.
FRAME_BOX = (6.0, 6.0, 408.0, 285.0)
INNER_BOX = (9.0, 9.0, 402.0, 279.0)
DRAWING_BOX = (14.0, 96.0, 224.0, 258.0)
TABLES_BOX = (232.0, 98.0, 410.0, 258.0)
NOTES_BOX = (14.0, 36.0, 224.0, 94.0)
TITLE_BLOCK_BOX = (232.0, 10.0, 410.0, 130.0)
REVISION_BOX = (14.0, 16.0, 164.0, 32.0)

#: Title-block fitting limits.  These are typographic sizes in points, not millimetres:
#: the row geometry below is in millimetres on the sheet.
TITLE_BLOCK_MAX_HEIGHT_MM = 120.0
TITLE_BLOCK_LABEL_PT = DEFAULT_STYLE.type.table_label[1]      # 5.2 pt
TITLE_BLOCK_MIN_VALUE_PT = 5.8
TITLE_BLOCK_MAX_VALUE_PT = DEFAULT_STYLE.type.table_value[1]  # 8.2 pt
TITLE_BLOCK_VALUE_STEP_PT = 0.4

#: Masthead fitting limits.  The left block carries the sheet title and status banner; the
#: right block carries the drawing number, revision/date and sheet count.  The two blocks
#: never share horizontal space, so a long title cannot run under the drawing number.
MASTHEAD_LEFT_X_MM = 14.0
MASTHEAD_RIGHT_X_MM = 300.0
MASTHEAD_RIGHT_LIMIT_MM = 406.0
MASTHEAD_GAP_MM = 8.0
MASTHEAD_TOP_Y_MM = 281.0
MASTHEAD_TITLE_MAX_PT = 11.0
MASTHEAD_TITLE_MIN_PT = 8.0
MASTHEAD_STATUS_MAX_PT = 10.0
MASTHEAD_STATUS_MIN_PT = 7.5
MASTHEAD_BLOCK_MAX_PT = 8.5
MASTHEAD_BLOCK_MIN_PT = 6.5

_LABEL_H_MM = 4.2
_VALUE_LINE_MM = 3.4
_ROW_PAD_MM = 1.0
_MM = 72.0 / 25.4

_RED = colors.HexColor("#B00020")
_BLUE = colors.HexColor("#0B3D91")
_GREY = colors.HexColor("#555555")


@dataclasses.dataclass(frozen=True)
class SheetMetadata:
    """Presentation metadata for one shop sheet.

    This is not an engineering record.  ``approval`` is a status string, never a person's
    name invented by the renderer.  A missing value must be passed as ``NOT ESTABLISHED``
    (or equivalent) by the caller.
    """

    project_name: str
    package_id: str
    drawing_number: str
    drawing_title: str
    revision: str
    date: str
    scale: str
    units: str = "mm"
    status: str = ""
    drawn_by: str = "STEELSPEC"
    checked_by: str = "NOT CHECKED"
    approval: str = "NOT APPROVED — ENGINEER APPROVAL REQUIRED"
    sheet_number: int = 1
    sheet_count: int = 1
    sheet_class: str = "PART"
    source: str = ""
    revision_description: str = "GENERATED FIRST ISSUE — FOR REVIEW"


@dataclasses.dataclass(frozen=True)
class SheetZones:
    """The reserved page areas, as ``(x0, y0, x1, y1)`` millimetre rectangles.

    ``masthead_bottom`` is the lowest baseline used by the masthead blocks.  Callers that
    draw an explanatory line immediately below the masthead can position it relative to
    this value instead of a hard-coded Y.
    """

    frame: tuple[float, float, float, float] = FRAME_BOX
    inner: tuple[float, float, float, float] = INNER_BOX
    drawing: tuple[float, float, float, float] = DRAWING_BOX
    tables: tuple[float, float, float, float] = TABLES_BOX
    notes: tuple[float, float, float, float] = NOTES_BOX
    title_block: tuple[float, float, float, float] = TITLE_BLOCK_BOX
    revision: tuple[float, float, float, float] = REVISION_BOX
    masthead_bottom: float = 260.0


def _blocked(status: str) -> bool:
    text = str(status or "").upper()
    return "NOT FOR FABRICATION" in text or "INCOMPLETE" in text


def _split_word(word: str, font: str, size: float, max_mm: float) -> list[str]:
    """Split one over-long token (drawing number, package id) without dropping characters."""
    pieces: list[str] = []
    current = ""
    for char in word:
        trial = current + char
        if not current or stringWidth(trial, font, size) <= max_mm * _MM:
            current = trial
        else:
            pieces.append(current)
            current = char
    if current:
        pieces.append(current)
    return pieces or [""]


def wrap_text(value: str, font: str, size: float, max_mm: float) -> list[str]:
    """Wrap ``value`` into lines that fit ``max_mm``.  No content is changed.

    Spaces are the preferred break points; an unbroken drawing number or package id is
    split at a character boundary rather than allowed to overflow its cell.
    """
    words = str(value).split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if stringWidth(trial, font, size) <= max_mm * _MM or not current:
            current = trial
        else:
            lines.append(current)
            current = word
        if stringWidth(current, font, size) > max_mm * _MM:
            pieces = _split_word(current, font, size, max_mm)
            lines.extend(pieces[:-1])
            current = pieces[-1]
    if current:
        lines.append(current)
    return lines or [""]


def _ellipsize(text: str, font: str, size: float, max_mm: float) -> str:
    """Shorten ``text`` to ``max_mm`` with a visible trailing ellipsis."""
    limit = max_mm * _MM
    mark = "…"
    if stringWidth(mark, font, size) > limit:
        return ""
    trimmed = str(text).rstrip()
    while trimmed and stringWidth(trimmed + mark, font, size) > limit:
        trimmed = trimmed[:-1].rstrip()
    return f"{trimmed}{mark}" if trimmed else mark


def fit_text(value: str, font: str, max_width_mm: float, max_lines: int, *,
              max_pt: float, min_pt: float,
              step_pt: float = TITLE_BLOCK_VALUE_STEP_PT) -> tuple[list[str], float]:
    """Fit a value by wrapping first and only then truncating visibly.

    The value is tried at ``max_pt`` and stepped down to ``min_pt``.  If it still needs more
    lines than allowed, the allowed lines are kept and the last gains an ellipsis.  The
    caller always keeps the field label and its grid boundary, so truncation is attributable.
    """
    text = str(value or "")
    if not text.strip():
        return [""], max_pt
    size = max_pt
    while size >= min_pt - 1e-9:
        lines = wrap_text(text, font, size, max_width_mm)
        if len(lines) <= max_lines:
            return lines, size
        size = round(size - step_pt, 2)
    lines = wrap_text(text, font, min_pt, max_width_mm)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(lines[-1], font, min_pt, max_width_mm)
    return lines, min_pt


def _leading_mm(size_pt: float) -> float:
    """Baseline-to-baseline spacing for masthead text (about 1.22x the cap height box)."""
    return max(size_pt * 0.3528 * 1.22, 3.2)


def _column_widths(width_mm: float, count: int,
                   weights: Sequence[float] | None = None) -> list[float]:
    if count <= 0:
        return []
    if weights is None:
        return [width_mm / count] * count
    total = sum(weights)
    if total <= 0:
        return [width_mm / count] * count
    return [width_mm * weight / total for weight in weights]


def _fit_row(cols: Sequence[tuple[str, str]], width_mm: float, max_lines: int,
             weights: Sequence[float] | None = None,
             ) -> tuple[list[tuple[str, list[str], float]], list[float], float]:
    widths = _column_widths(width_mm, len(cols), weights)
    cells: list[tuple[str, list[str], float]] = []
    line_count = 0
    for (label, value), col_w in zip(cols, widths):
        lines, size = fit_text(value, "Helvetica-Bold", max(col_w - 4.0, 4.0), max_lines,
                                max_pt=TITLE_BLOCK_MAX_VALUE_PT,
                                min_pt=TITLE_BLOCK_MIN_VALUE_PT)
        cells.append((str(label), lines, size))
        line_count = max(line_count, len(lines))
    return cells, widths, _LABEL_H_MM + line_count * _VALUE_LINE_MM + _ROW_PAD_MM


def _draw_row(cv: Any, ox: float, top_y: float, widths: Sequence[float],
              cells: Sequence[tuple[str, list[str], float]], row_h: float) -> float:
    bottom_y = top_y - row_h
    cursor_x = ox
    for index, ((label, lines, size), col_w) in enumerate(zip(cells, widths)):
        if index:
            cv.line(cursor_x, bottom_y, cursor_x, top_y,
                    width=DEFAULT_STYLE.lines.table_rule)
        cv.text(cursor_x + 2.0, top_y - 3.2, label, size=TITLE_BLOCK_LABEL_PT, bold=True)
        for line_index, line in enumerate(lines):
            cv.text(cursor_x + 2.0, top_y - 6.8 - line_index * _VALUE_LINE_MM,
                    line, size=size, bold=True)
        cursor_x += col_w
    cv.line(ox, bottom_y, ox + sum(widths), bottom_y,
            width=DEFAULT_STYLE.lines.table_rule)
    return bottom_y


def draw_tb_grid_row(cv: Any, ox: float, top_y: float, width_mm: float,
                     cols: Sequence[tuple[str, str]], *, max_lines: int = 2) -> float:
    """One title-block row with bounded wrapping and a minimum readable value size."""
    cells, widths, row_h = _fit_row(cols, width_mm, max_lines)
    return _draw_row(cv, ox, top_y, widths, cells, row_h)


def draw_sheet_status_row(cv: Any, ox: float, top_y: float, width_mm: float,
                          status: str) -> float:
    """The full-width status row; the status is printed verbatim, never inferred."""
    return draw_tb_grid_row(cv, ox, top_y, width_mm, (("STATUS", str(status)),), max_lines=3)


def _title_rows(
    metadata: SheetMetadata,
) -> list[tuple[tuple[tuple[str, str], ...], int, tuple[float, ...] | None]]:
    """Rows of the title block: columns, preferred line allowance and column weights.

    Weights give long identifiers more room than short revision/date fields without moving
    a field boundary or changing a label.
    """
    return [
        ((("PROJECT", metadata.project_name),), 3, None),
        ((("DRAWING NO.", metadata.drawing_number), ("REV", metadata.revision),
          ("DATE", metadata.date)), 2, (0.55, 0.18, 0.27)),
        ((("PACKAGE", metadata.package_id),), 3, None),
        ((("TITLE", metadata.drawing_title),), 3, None),
        ((("SCALE", metadata.scale), ("UNITS", metadata.units),
          ("SHEET", f"{metadata.sheet_number} OF {metadata.sheet_count}")), 2, (0.4, 0.3, 0.3)),
        ((("DRAWN", metadata.drawn_by), ("CHECKED", metadata.checked_by)), 2, None),
        ((("APPROVAL", metadata.approval),), 3, None),
        ((("STATUS", metadata.status),), 3, None),
    ]


def draw_title_block(cv: Any, metadata: SheetMetadata,
                     box: tuple[float, float, float, float] | None = None) -> float:
    """Draw a structured, height-fitting title block; return its top Y.

    Rows wrap at a minimum readable size.  If the natural height would exceed the available
    title-block height, the line allowance is reduced before any value is truncated; any
    remaining truncation is visible with an ellipsis.  The block grows upward from its
    bottom so it never silently overflows into the table area.
    """
    if box is None:
        x0, bottom_y, x1 = 232.0, 10.0, 410.0
        max_h = TITLE_BLOCK_MAX_HEIGHT_MM
    else:
        x0, bottom_y, x1, y1 = box
        max_h = y1 - bottom_y
    width = x1 - x0
    rows = _title_rows(metadata)
    header_h = 6.0
    layouts: list[tuple[list[tuple[str, list[str], float]], list[float], float]] = []
    total = 0.0
    for cap in (3, 2, 1):
        layouts = []
        total = header_h + _ROW_PAD_MM
        for cols, preferred, weights in rows:
            cells, widths, row_h = _fit_row(cols, width, min(preferred, cap), weights)
            layouts.append((cells, widths, row_h))
            total += row_h
        if total <= max_h:
            break
    top = bottom_y + total
    cv.rect(x0, bottom_y, width, total, width=DEFAULT_STYLE.lines.title_block)
    cv.text(x0 + 2, top - 4.2, f"STEELSPEC — {metadata.sheet_class.upper()} SHOP DRAWING",
            size=8.5, bold=True)
    cv.line(x0, top - 6.0, x1, top - 6.0, width=DEFAULT_STYLE.lines.heavy_rule)
    cursor = top - header_h
    for cells, widths, row_h in layouts:
        cursor = _draw_row(cv, x0, cursor, widths, cells, row_h)
    return top


def draw_revision_block(cv: Any, metadata: SheetMetadata,
                        box: tuple[float, float, float, float] = REVISION_BOX) -> None:
    """A compact revision table; first issue content comes from the caller's metadata."""
    x, y, x1, y1 = box
    w, h = x1 - x, y1 - y
    cv.text(x, y + h - 1.5, "REVISIONS", size=7.5, bold=True)
    top = y + h - 4.0
    cv.rect(x, y, w, h - 4.0, width=0.4)
    cv.line(x, top - 3.2, x + w, top - 3.2, width=DEFAULT_STYLE.lines.table_rule)
    headers = (("REV", x + 2), ("DATE", x + 16), ("DESCRIPTION", x + 40), ("BY", x + 132))
    for label, hx in headers:
        cv.text(hx, top - 2.2, label, size=5.8, bold=True)
    description = fit_text(metadata.revision_description, "Helvetica", 88.0, 1,
                            max_pt=6.0, min_pt=6.0)[0][0]
    drawn_by = fit_text(metadata.drawn_by, "Helvetica", 14.0, 1,
                         max_pt=6.0, min_pt=6.0)[0][0]
    cv.text(x + 2, y + 2.0, str(metadata.revision), size=6.0)
    cv.text(x + 16, y + 2.0, str(metadata.date), size=6.0)
    cv.text(x + 40, y + 2.0, description, size=6.0)
    cv.text(x + 132, y + 2.0, drawn_by, size=6.0)


def draw_notes_area(cv: Any, notes: Sequence[str],
                    box: tuple[float, float, float, float] = NOTES_BOX,
                    *, title: str = "GENERAL NOTES") -> None:
    """Draw numbered notes inside a reserved area; truncate visibly rather than overflow."""
    x0, y0, x1, y1 = box
    cv.text(x0, y1 - 1.5, title, size=7.5, bold=True)
    cv.line(x0, y1 - 3.0, x1, y1 - 3.0, width=DEFAULT_STYLE.lines.table_rule)
    cursor = y1 - 6.0
    width = (x1 - x0) - 2.0
    for index, note in enumerate(notes, start=1):
        for line in wrap_text(f"{index}. {note}", "Helvetica", 6.0, width):
            if cursor < y0 + 2.0:
                cv.text(x0, y0 + 1.0, "NOTES TRUNCATED — SEE SOURCE DATA", size=6.0,
                        bold=True, color=_RED)
                return
            cv.text(x0, cursor, line, size=6.0)
            cursor -= 2.9
        cursor -= 0.8


def _draw_masthead(cv: Any, metadata: SheetMetadata, title: str) -> float:
    """Draw the two bounded masthead blocks; return the lowest baseline used.

    The left block gets ``x = 14..292`` and the right block gets ``x = 300..406``.  Values
    wrap within their own block at a readable minimum size, so a long project title or a
    long identifier cannot run underneath the other block or off the sheet.
    """
    left_x = MASTHEAD_LEFT_X_MM
    left_w = MASTHEAD_RIGHT_X_MM - MASTHEAD_GAP_MM - left_x
    right_x = MASTHEAD_RIGHT_X_MM
    right_w = MASTHEAD_RIGHT_LIMIT_MM - right_x

    title_lines, title_pt = fit_text(
        title, "Helvetica-Bold", left_w, 2,
        max_pt=MASTHEAD_TITLE_MAX_PT, min_pt=MASTHEAD_TITLE_MIN_PT, step_pt=0.5)
    y = MASTHEAD_TOP_Y_MM
    for line in title_lines:
        cv.text(left_x, y, line, size=title_pt, bold=True)
        y -= _leading_mm(title_pt)

    y -= 0.6
    status_lines, status_pt = fit_text(
        metadata.status, "Helvetica-Bold", left_w, 2,
        max_pt=MASTHEAD_STATUS_MAX_PT, min_pt=MASTHEAD_STATUS_MIN_PT, step_pt=0.5)
    tone = _RED if _blocked(metadata.status) else _BLUE
    for line in status_lines:
        cv.text(left_x, y, line, size=status_pt, bold=True, color=tone)
        y -= _leading_mm(status_pt)
    left_bottom = y + _leading_mm(status_pt) - 1.0

    ry = MASTHEAD_TOP_Y_MM
    number_lines, number_pt = fit_text(
        f"DRAWING {metadata.drawing_number}", "Helvetica-Bold", right_w, 2,
        max_pt=MASTHEAD_BLOCK_MAX_PT, min_pt=MASTHEAD_BLOCK_MIN_PT, step_pt=0.5)
    for line in number_lines:
        cv.text(right_x, ry, line, size=number_pt, bold=True)
        ry -= _leading_mm(number_pt)
    ry -= 0.2
    revision_lines, revision_pt = fit_text(
        f"REV {metadata.revision}   {metadata.date}", "Helvetica", right_w, 1,
        max_pt=7.0, min_pt=6.0, step_pt=0.5)
    cv.text(right_x, ry, revision_lines[0], size=revision_pt)
    ry -= _leading_mm(revision_pt)
    sheet_lines, sheet_pt = fit_text(
        f"SHEET {metadata.sheet_number} OF {metadata.sheet_count}", "Helvetica", right_w, 1,
        max_pt=7.0, min_pt=6.0, step_pt=0.5)
    cv.text(right_x, ry, sheet_lines[0], size=sheet_pt)
    right_bottom = ry - 1.0
    return min(left_bottom, right_bottom)


def draw_sheet_frame(cv: Any, metadata: SheetMetadata, *,
                     title: str | None = None) -> SheetZones:
    """Draw the common A3 frame, masthead, status banner, title block and revision block."""
    cv.rect(*FRAME_BOX, width=DEFAULT_STYLE.lines.border_outer)
    cv.rect(*INNER_BOX, width=DEFAULT_STYLE.lines.border_inner)
    masthead_bottom = _draw_masthead(cv, metadata, title or metadata.drawing_title)
    tb_top = draw_title_block(cv, metadata)
    draw_revision_block(cv, metadata)
    tables_bottom = min(258.0, tb_top + 10.0)
    return SheetZones(
        frame=FRAME_BOX, inner=INNER_BOX, drawing=DRAWING_BOX,
        tables=(232.0, tables_bottom, 410.0, 258.0),
        notes=NOTES_BOX, title_block=(232.0, 10.0, 410.0, tb_top),
        revision=REVISION_BOX, masthead_bottom=masthead_bottom)
