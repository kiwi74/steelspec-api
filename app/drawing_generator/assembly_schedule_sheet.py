"""A STANDALONE ASSEMBLY-SCHEDULE SHEET — a pilot review artifact, not a fabrication drawing.

WHAT THIS IS
============
One A3 sheet that prints an already-composed `AssemblySchedule` — its rows, the approved
decisions beside the captured values, the schedule state, source references, a source weld
note and the package's explicit blocked items. It needs no connection assembly, no CAD solid
and no reviewed connection; it draws the schedule data the existing compositor already owns.

WHAT IT IS NOT
==============
  * NOT a fabrication drawing and NOT a READY deliverable. The sheet says so.
  * It invents no section, length, quantity, grade, weight, decision or source. A value the
    caller did not supply is printed as `NOT STATED` / `UNRESOLVED`, never filled in.
  * It draws no weld symbol, joint, length, side or coordinate: the weld block is the
    source's own sentence, labelled as a general requirement.
"""
from __future__ import annotations

import textwrap
from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any

from reportlab.pdfgen import canvas

from app.drawing_generator import pdf_builder as _pdf
from app.cad_engine.schedule_content_evidence import (
    SCHEDULE_CONTENT_CONTINUED,
    schedule_content_lines,
)

__all__ = ["build_assembly_schedule_pdf"]

_NOT_STATED = "NOT STATED"
_MAX_LINE_CHARS = 150
#: Content never descends below this, so a large schedule pages instead of clipping.
_BOTTOM_MARGIN_MM = 14.0
#: The content top after the masthead, matching the first page's existing layout.
_CONTENT_TOP_MM = 254.0
_PILOT_REVIEW_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"


def _text(value) -> str:
    if value is None:
        return _NOT_STATED
    text = str(value).strip()
    return text or _NOT_STATED


def _wrap_lines(lines: Sequence[str], width_chars: int = _MAX_LINE_CHARS) -> list[str]:
    wrapped: list[str] = []
    for line in lines:
        for part in textwrap.wrap(str(line), width=width_chars) or [""]:
            wrapped.append(part)
    return wrapped


def _draw_block(c, x: float, y: float, heading: str, lines: Sequence[str],
                *, font=("Helvetica", 7), line_h: float = 3.6,
                next_page=None) -> float:
    """One heading and its wrapped lines, paging rather than running off the sheet.

    `next_page` is the caller's continuation-page factory. It is optional so the pure
    helper keeps its old signature; when supplied, the heading never separates from its
    first line and no line is drawn below the bottom margin.
    """
    if next_page is not None and y < _BOTTOM_MARGIN_MM + line_h * 2 + 1.0:
        y = next_page()
    c.setFont(*_pdf.FONT_TB_VALUE)
    c.drawString(_pdf._pt(x), _pdf._pt(y), heading)
    y -= line_h + 1.0
    c.setFont(*font)
    for line in _wrap_lines(lines):
        if next_page is not None and y < _BOTTOM_MARGIN_MM + line_h:
            y = next_page()
            c.setFont(*font)
        c.drawString(_pdf._pt(x), _pdf._pt(y), line)
        y -= line_h
    return y


def build_assembly_schedule_pdf(
    schedule,
    *,
    assembly_reference: str,
    project_id: str | None = None,
    project_id_label: str | None = None,
    status: str = "PILOT",
    source_references: Sequence[str] = (),
    row_sources: Mapping[str, str] | None = None,
    decisions: Sequence[str] = (),
    source_weights_kg: Mapping[str, float] | None = None,
    weight_source: str | None = None,
    weld_note: str | None = None,
    weld_sources: Sequence[str] = (),
    missing_catalogue: Sequence[tuple[str, str]] = (),
    blocked_items: Sequence[str] = (),
    limitations: Sequence[str] = (),
    source_scope: Mapping[str, Any] | None = None,
    project_wide_schedule_state: str | None = None,
    content_evidence: Mapping[str, Any] | None = None,
) -> bytes:
    """The schedule sheet as PDF bytes. Pure: no I/O beyond returning the bytes.

    `source_scope` is set only for a SOURCE-SCOPED sheet. It carries the server-resolved
    document identity and page, and requires the project-wide schedule state so the sheet
    can never print an unqualified COMPLETE. With no scope, every line is as before.
    """
    if not isinstance(assembly_reference, str) or not assembly_reference.strip():
        raise ValueError("assembly_reference must be a non-empty string.")
    if schedule is None or not hasattr(schedule, "rows") or not hasattr(schedule, "state"):
        raise TypeError("schedule must be an AssemblySchedule.")
    if source_scope is not None and not (
            isinstance(project_wide_schedule_state, str)
            and project_wide_schedule_state.strip()):
        raise ValueError(
            "a source-scoped schedule sheet requires the project-wide schedule state; "
            "a scope-local COMPLETE must never be printed without it.")
    if source_scope is not None and content_evidence is None:
        raise ValueError(
            "a source-scoped schedule sheet requires its canonical content-evidence "
            "block; a scoped artifact is never rendered without one.")
    if source_scope is None and content_evidence is not None:
        raise ValueError(
            "the canonical content-evidence block is scoped-only; an unscoped sheet "
            "must stay byte-identical.")

    rows = tuple(schedule.rows)
    weights = dict(source_weights_kg or {})
    row_source_labels = dict(row_sources or {})
    scope = dict(source_scope) if source_scope is not None else None
    scope_page = None
    if scope is not None:
        scope_page = scope.get("page_number")
        scope_page_text = f"page {scope_page}"
        if isinstance(scope.get("page_count"), int):
            scope_page_text += f" of {scope['page_count']}"
    buffer = BytesIO()
    # invariant=1 gives the sheet a fixed metadata date, so repeated pilot builds are
    # byte-identical and the manifest hashes are deterministic.
    c = canvas.Canvas(buffer, pagesize=_pdf.PAGE_SIZE, invariant=1)
    _pdf._draw_border(c)

    # ---- masthead ---------------------------------------------------------------------
    x, y = 18.0, 278.0
    c.setFont(*_pdf.FONT_SHEET_TITLE)
    c.drawString(_pdf._pt(x), _pdf._pt(y), f"{assembly_reference} — ASSEMBLY SCHEDULE — PILOT REVIEW")
    y -= 7.0
    c.setFont(*_pdf.FONT_TB_SUBTITLE)
    c.drawString(
        _pdf._pt(x), _pdf._pt(y),
        _PILOT_REVIEW_MARKING
        + " — NOT A FABRICATION-READY DRAWING — NO ENGINEERING OR DIMENSIONAL "
        "VERIFICATION",
    )
    y -= 6.0
    c.setFont(*_pdf.FONT_TB_VALUE)
    project_text = project_id_label or project_id
    state_text = (
        f"   SCOPE SCHEDULE: {schedule.state} (SCOPE-LOCAL ONLY)"
        f"   PROJECT-WIDE EVIDENCE: {project_wide_schedule_state}"
        if scope is not None else
        f"   SCHEDULE STATE {schedule.state}"
    )
    c.drawString(
        _pdf._pt(x), _pdf._pt(y),
        f"ASSEMBLY {assembly_reference}"
        + (f"   PROJECT {project_text}" if project_text else "")
        + state_text
        + f"   PACKAGE STATUS {status}",
    )

    if scope is not None:
        scope_lines = [
            f"DOCUMENT: {scope.get('document_id') or _NOT_STATED}",
            f"CONTENT SHA-256: {scope.get('content_sha256') or _NOT_STATED}",
            f"SOURCE PAGE: {scope_page_text}; DRAWING "
            f"{scope.get('drawing_number') or _NOT_STATED}; REVISION "
            f"{scope.get('revision') or _NOT_STATED}",
            f"SCOPE SCHEDULE: {schedule.state} — COMPLETE ONLY WITHIN THIS DECLARED "
            "SOURCE SCOPE; this is NOT a project-wide completeness claim.",
            f"PROJECT-WIDE EVIDENCE: {project_wide_schedule_state} — NOT ACCEPTED "
            "PROJECT-WIDE.",
            "PROJECT-WIDE ACCEPTANCE: NOT GRANTED.",
        ]
        scope_lines.extend(str(line) for line in scope.get("lines") or ())
        y = _draw_block(
            c, 18.0, y - 4.0,
            "SOURCE SCOPE — DECLARED (SERVER-BOUND, NOT PROJECT-WIDE)",
            scope_lines, next_page=None,
        )

    # ---- pagination -------------------------------------------------------------------
    headers = (
        ("MARK", 18.0), ("SECTION (CAPTURED)", 45.0), ("APPROVED SECTION", 105.0),
        ("LENGTH mm", 165.0), ("QTY", 200.0), ("GRADE", 220.0),
        ("SOURCE LINE WEIGHT kg", 245.0), ("SOURCE", 315.0),
    )

    def _table_header(top: float) -> float:
        c.setFont(*_pdf.FONT_TB_VALUE)
        for label, xpos in headers:
            c.drawString(_pdf._pt(xpos), _pdf._pt(top), label)
        top -= 2.0
        c.setLineWidth(0.3)
        c.line(_pdf._pt(18.0), _pdf._pt(top), _pdf._pt(402.0), _pdf._pt(top))
        top -= 6.0
        c.setFont(*_pdf.FONT_INFO_LABEL)
        return top

    def _next_page() -> float:
        """A continuation sheet that states the same pilot marking and schedule identity."""
        c.showPage()
        _pdf._draw_border(c)
        c.setFont(*_pdf.FONT_SHEET_TITLE)
        c.drawString(
            _pdf._pt(x), _pdf._pt(278.0),
            f"{assembly_reference} — ASSEMBLY SCHEDULE — PILOT REVIEW — CONTINUED",
        )
        c.setFont(*_pdf.FONT_TB_SUBTITLE)
        c.drawString(
            _pdf._pt(x), _pdf._pt(271.0),
            _PILOT_REVIEW_MARKING
            + " — NOT A FABRICATION-READY DRAWING — NO ENGINEERING OR DIMENSIONAL "
            "VERIFICATION",
        )
        c.setFont(*_pdf.FONT_TB_VALUE)
        c.drawString(
            _pdf._pt(x), _pdf._pt(265.0),
            f"ASSEMBLY {assembly_reference}"
            + (f"   PROJECT {project_text}" if project_text else "")
            + state_text
            + f"   PACKAGE STATUS {status}",
        )
        if scope is not None:
            c.setFont(*_pdf.FONT_INFO_LABEL)
            c.drawString(
                _pdf._pt(x), _pdf._pt(259.0),
                f"SOURCE SCOPE: DRAWING {scope.get('drawing_number') or _NOT_STATED} "
                f"REVISION {scope.get('revision') or _NOT_STATED} {scope_page_text} — "
                f"DOCUMENT {scope.get('document_id') or _NOT_STATED} — "
                "(SCOPE-LOCAL ONLY)",
            )
            c.drawString(
                _pdf._pt(x), _pdf._pt(255.0),
                f"PROJECT-WIDE EVIDENCE: {project_wide_schedule_state} — "
                "PROJECT-WIDE ACCEPTANCE: NOT GRANTED",
            )
            return _CONTENT_TOP_MM - 9.0
        return _CONTENT_TOP_MM

    # ---- schedule table ---------------------------------------------------------------
    y -= 11.0
    y = _table_header(y)
    for row in rows:
        if y < _BOTTOM_MARGIN_MM + 6.0:
            y = _table_header(_next_page())
        weight = weights.get(row.mark)
        values = (
            (row.mark, 18.0),
            (_text(row.section), 45.0),
            (_text(row.approved_section), 105.0),
            (_text(row.length_mm), 165.0),
            (_text(row.quantity), 200.0),
            (_text(row.grade), 220.0),
            (f"{weight:g}" if isinstance(weight, (int, float)) else _NOT_STATED, 245.0),
            (row_source_labels.get(row.mark, ""), 315.0),
        )
        for value, xpos in values:
            c.drawString(_pdf._pt(xpos), _pdf._pt(y), str(value)[:70])
        y -= 6.0

    # ---- captured/approved conflicts ---------------------------------------------------
    conflict_lines: list[str] = []
    for row in rows:
        if row.approved_section is not None:
            conflict_lines.append(
                f"{row.mark}: captured section {row.section!r}; approved {row.approved_section!r} "
                f"({row.section_provenance or 'NO PROVENANCE'})."
            )
        if row.approved_membership is not None:
            conflict_lines.append(
                f"{row.mark}: captured assembly statements {list(row.stated_assemblies)}; "
                f"approved membership {row.approved_membership!r} "
                f"({row.membership_provenance or 'NO PROVENANCE'})."
            )
        if row.drawing_tokens and row.identity_provenance is not None:
            conflict_lines.append(
                f"{row.mark}: captured spelling(s) {list(row.drawing_tokens)}; "
                f"identity decision {row.identity_provenance}."
            )
        # The page that names this mark under ANOTHER assembly is cited here, where a reader
        # can check it. It is not one of the row's statements about this assembly, and it is
        # never printed as if it were.
        for citation in row.contradicting_statements:
            conflict_lines.append(
                f"{row.mark}: CONTRADICTING ASSEMBLY STATEMENT — {citation}; this page does "
                f"NOT place {row.mark} in {assembly_reference}."
            )
        # An unresolved value disagreement is NOT settled by the table above: the table
        # prints the first captured value so the row is deterministic, and the sheet says
        # here that no statement was chosen.
        for conflict in row.unresolved_conflicts:
            conflict_lines.append(
                f"{row.mark}: UNRESOLVED CONFLICT — {conflict}; the table prints the first "
                "captured value and this sheet does not settle it."
            )
    y = _draw_block(
        c, 18.0, y - 2.0, "CAPTURED VALUES AND APPROVED DECISIONS",
        conflict_lines or ["NONE RECORDED"], next_page=_next_page,
    )

    # ---- decisions --------------------------------------------------------------------
    y = _draw_block(
        c, 18.0, y - 1.0, "REQUIRED DECISIONS AND PROVENANCE",
        decisions or ["NONE RECORDED"], next_page=_next_page,
    )

    # ---- weld note --------------------------------------------------------------------
    y = _draw_block(
        c, 18.0, y - 1.0,
        "WELD NOTE — GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD",
        ([weld_note] if weld_note else [_NOT_STATED])
        + [f"SOURCE: {source}" for source in weld_sources],
        next_page=_next_page,
    )

    # ---- source references ------------------------------------------------------------
    y = _draw_block(
        c, 18.0, y - 1.0, "SOURCE REFERENCES",
        list(source_references) or ["NOT RECORDED"], next_page=_next_page,
    )
    if weight_source or source_weights_kg:
        y = _draw_block(
            c, 18.0, y - 1.0, "WEIGHT SOURCE",
            ([weight_source] if weight_source else [])
            + ["SOURCE LINE WEIGHT is the material-list line total for the stated quantity; it is "
               "not a catalogue unit weight."],
            next_page=_next_page,
        )

    # ---- catalogue / blocked / limitations --------------------------------------------
    catalogue_lines = [f"{section}: {consequence}" for section, consequence in missing_catalogue]
    y = _draw_block(c, 18.0, y - 1.0, "MISSING CATALOGUE SECTIONS",
                    catalogue_lines or ["NONE RECORDED"], next_page=_next_page)
    y = _draw_block(c, 18.0, y - 1.0, "BLOCKED ARTIFACTS / CAPABILITIES",
                    list(blocked_items) or ["NONE RECORDED"], next_page=_next_page)
    _draw_block(c, 18.0, y - 1.0, "RELEASE LIMITATIONS",
                list(limitations) or ["NONE RECORDED"], next_page=_next_page)

    # ---- canonical content-evidence appendix (SCOPED SHEETS ONLY) --------------------
    # Verbatim, unwrapped lines on a fresh page. The machine block is the verifier's
    # contract; a line that does not fit refuses the build rather than being wrapped,
    # clipped or truncated.
    if content_evidence is not None:
        block_font = ("Helvetica", 4.5)
        block_line_h = 3.2
        max_width = _pdf._pt(402.0 - 18.0)
        block_y = _next_page()
        for line in schedule_content_lines(content_evidence):
            if c.stringWidth(line, *block_font) > max_width:
                raise ValueError(
                    "a canonical schedule-content line does not fit the sheet; the build "
                    "is refused rather than wrapping or truncating it.")
            if block_y < _BOTTOM_MARGIN_MM + block_line_h:
                block_y = _next_page()
                c.setFont(*block_font)
                c.drawString(_pdf._pt(18.0), _pdf._pt(block_y),
                             SCHEDULE_CONTENT_CONTINUED)
                block_y -= block_line_h + 0.6
            c.setFont(*block_font)
            c.drawString(_pdf._pt(18.0), _pdf._pt(block_y), line)
            block_y -= block_line_h

    c.showPage()
    c.save()
    return buffer.getvalue()
