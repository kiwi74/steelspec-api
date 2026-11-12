"""Draft general arrangement plan (A3 landscape): where each member run sits against the grid.

A draughtsperson's package opens with an arrangement plan.  This draws one from plain data built
by the caller (grid positions and member end positions in millimetres), so it depends on no
engine, and reuses the shop-sheet drawing helpers.

Truthfulness rules (same as the other sheets):

* every position is a reading from the design plan, so the sheet always carries the
  NOT FOR FABRICATION banner and says so; no run is drawn as if it were set out by a printed
  dimension;
* a run whose confidence is LOW is drawn dashed in red and labelled as not usable until its open
  question is answered;
* a sloped member (hip, stringer) is labelled "plan" and shows only its plan length;
* a length is shown, in brackets with a "~", only when the caller gives a scaled length; nothing
  is totalled;
* the plan is fitted to the sheet; it is not at a fixed scale and must not be scaled.
"""
from __future__ import annotations

import datetime
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _GREY, _RED, _Canvas, _wrap
from app.drawing_generator.sheet_layout import SheetMetadata, draw_sheet_frame

__all__ = ["render_arrangement_plan"]

_X0, _X1 = 22.0, 398.0      # drawing area on the sheet, mm
#: The plan is fitted into the full-width band above the title block.  The shared frame's
#: title block occupies y = 10..130 on the right, so the drawing floor is kept above it.
_Y0, _Y1 = 140.0, 250.0


def _point(value: Any, what: str) -> tuple[float, float]:
    try:
        x, y = value["x"], value["y"]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{what} needs x and y in millimetres") from exc
    for number in (x, y):
        if isinstance(number, bool) or not isinstance(number, (int, float)) \
                or not math.isfinite(number):
            raise ValueError(f"{what} needs finite numbers")
    return float(x), float(y)


def _run_label(run: Mapping[str, Any]) -> str:
    mark = str(run.get("mark", ""))
    length = run.get("length_mm")
    if run.get("plan_only"):
        plan = run.get("plan_length_mm")
        return f"{mark} (PLAN{f' ~{plan:g}' if isinstance(plan, (int, float)) else ''})"
    if run.get("length_status") == "SCALED_UNCONFIRMED" and isinstance(length, (int, float)) \
            and not isinstance(length, bool):
        return f"{mark} (~{length:g})"
    return f"{mark} (LENGTH NOT ESTABLISHED)"


def _is_low(run: Mapping[str, Any]) -> bool:
    return str(run.get("confidence", "")).upper() == "LOW"


def render_arrangement_plan(
    sheets: Sequence[Mapping[str, Any]], grid: Mapping[str, Mapping[str, float]],
    path: str | Path, *, package_id: str, project_id: str, issue_date: datetime.date,
    drawing_number: str = "SS-GA-001", revision: str = "A",
    notes: Sequence[str] = (),
) -> Path:
    """Render one plan per entry of ``sheets``.

    Each sheet is ``{"sheet": "S102", "title": "ROOF FRAMING", "runs": [...]}``; each run is
    ``{"mark", "start": {"x", "y"}, "end": {"x", "y"}, "confidence", "length_mm",
    "length_status", "plan_only", "plan_length_mm"}``.  ``grid`` is
    ``{"x": {letter: mm}, "y": {number: mm}}`` measured from the same origin as the runs.
    """
    if not sheets:
        raise ValueError("an arrangement plan needs at least one sheet")
    gx = {str(k): float(v) for k, v in dict(grid.get("x", {})).items()}
    gy = {str(k): float(v) for k, v in dict(grid.get("y", {})).items()}
    if not gx or not gy:
        raise ValueError("an arrangement plan needs grid lines in both directions")
    prepared = []
    for sheet in sheets:
        runs = list(sheet.get("runs") or [])
        if not runs:
            raise ValueError(f"sheet {sheet.get('sheet')} has no member runs")
        drawn = [(run, _point(run.get("start"), f"run {run.get('mark')} start"),
                  _point(run.get("end"), f"run {run.get('mark')} end")) for run in runs]
        prepared.append((sheet, drawn))
    xs = list(gx.values()) + [p[0] for _, d in prepared for _, a, b in d for p in (a, b)]
    ys = list(gy.values()) + [p[1] for _, d in prepared for _, a, b in d for p in (a, b)]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    scale = min((_X1 - _X0) / max(max_x - min_x, 1.0), (_Y1 - _Y0) / max(max_y - min_y, 1.0))

    def sx(x: float) -> float:
        return _X0 + (x - min_x) * scale

    def sy(y: float) -> float:            # plan y grows downward (grid 1 at the top)
        return _Y1 - (y - min_y) * scale

    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft arrangement plan")
    for page_no, (sheet, drawn) in enumerate(prepared, start=1):
        metadata = SheetMetadata(
            project_name=project_id,
            package_id=package_id,
            drawing_number=str(drawing_number),
            drawing_title=f"ARRANGEMENT PLAN — {sheet.get('title', '')} [{sheet.get('sheet', '')}]",
            revision=str(revision),
            date=issue_date.isoformat(),
            scale="NTS (FITTED)",
            units="mm",
            status=BANNER_INCOMPLETE,
            drawn_by="STEELSPEC",
            checked_by="NOT CHECKED",
            approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED",
            sheet_number=page_no,
            sheet_count=len(prepared),
            sheet_class="PLAN",
            source="GRID AND RUNS SCALED FROM THE DESIGN PLAN",
        )
        zones = draw_sheet_frame(cv, metadata, title="ARRANGEMENT PLAN (DRAFT)")
        cv.text(14, min(269.0, zones.masthead_bottom - 2.0),
                "POSITIONS ARE SCALED FROM THE DESIGN PLAN AGAINST THE GRID — NOT PRINTED, "
                "NOT CONFIRMED.  PLAN FITTED TO THE SHEET: DO NOT SCALE.",
                size=6.8, bold=True, color=_RED)
        for letter, x in sorted(gx.items(), key=lambda kv: kv[1]):
            cv.line(sx(x), sy(max_y) - 4, sx(x), sy(min_y) + 4, width=0.15, dash=[3, 2],
                    color=_GREY)
            cv.circle(sx(x), sy(min_y) + 7, 2.6, width=0.4)
            cv.text_c(sx(x), sy(min_y) + 6.2, letter, size=6, bold=True)
        last_bubble_y = None
        for number, y in sorted(gy.items(), key=lambda kv: kv[1]):
            cv.line(sx(min_x) - 4, sy(y), sx(max_x) + 4, sy(y), width=0.15, dash=[3, 2],
                    color=_GREY)
            # a grid line that sits close to the previous one gets its bubble on the right end
            right = last_bubble_y is not None and abs(sy(y) - last_bubble_y) < 6.0
            last_bubble_y = sy(y)
            bx = sx(max_x) + 7 if right else sx(min_x) - 7
            cv.circle(bx, sy(y), 2.6, width=0.4)
            cv.text_c(bx, sy(y) - 0.8, number, size=6, bold=True)
        for run, a, b in drawn:
            low = _is_low(run)
            tone = _RED if low else colors.black
            cv.line(sx(a[0]), sy(a[1]), sx(b[0]), sy(b[1]), width=0.9,
                    dash=[2.5, 1.5] if low else None, color=tone)
            label = _run_label(run)
            width_mm = stringWidth(label, "Helvetica", 5.4) / 2.8346
            dx, dy = abs(sx(b[0]) - sx(a[0])), abs(sy(b[1]) - sy(a[1]))
            if dy > 3 * dx:                                   # vertical run: label beside it
                x, y = sx(a[0]), (sy(a[1]) + sy(b[1])) / 2
                crowded = any(
                    0 < sx(o_a[0]) - x < 18.0 and abs(sx(o_a[0]) - sx(o_b[0])) < 1.0
                    for o, o_a, o_b in drawn if o is not run and abs(sy(o_a[1]) - sy(o_b[1])) > 3)
                cv.text((x - 1.6 - width_mm) if crowded else (x + 1.6), y, label, size=5.4,
                        color=tone)
            elif dx > 3 * dy:                                 # horizontal run: label near the start
                x = sx(a[0]) + 0.25 * (sx(b[0]) - sx(a[0]))
                cv.text_c(x, sy(a[1]) + 1.4, label, size=5.4, color=tone)
            else:                                             # diagonal run: label near the outer end
                x, y = sx(a[0]) + 0.3 * (sx(b[0]) - sx(a[0])), sy(a[1]) + 0.3 * (sy(b[1]) - sy(a[1]))
                if sx(b[0]) > sx(a[0]):
                    cv.text(x - 1.8 - width_mm, y, label, size=5.4, color=tone)
                else:
                    cv.text(x + 1.8, y, label, size=5.4, color=tone)
        legend_y = 90.0
        cv.text(14, legend_y, "KEY", size=7, bold=True)
        cv.line(14, legend_y - 4, 30, legend_y - 4, width=0.9)
        cursor = legend_y - 7.0
        for line in _wrap("MEMBER RUN, SCALED, CLEARLY READ (HIGH OR MEDIUM).  THE BRACKETED "
                          "\"~\" LENGTH IS SCALED, NOT CONFIRMED.", "Helvetica", 6.2, 190):
            cv.text(33, cursor, line, size=6.2)
            cursor -= 3.2
        cursor -= 1.0
        cv.line(14, cursor, 30, cursor, width=0.9, dash=[2.5, 1.5], color=_RED)
        for line in _wrap("LOW CONFIDENCE: NOT USABLE UNTIL ITS OPEN QUESTION IS ANSWERED.",
                          "Helvetica", 6.2, 190):
            cv.text(33, cursor - 0.8, line, size=6.2, color=_RED)
            cursor -= 3.2
        cursor -= 1.5
        for line in _wrap("PLAN = SLOPED MEMBER: ONLY ITS PLAN LENGTH IS KNOWN; THE TRUE "
                          "LENGTH NEEDS THE ROOF PITCH OR STAIR RISE.", "Helvetica", 6.2, 200):
            cv.text(14, cursor, line, size=6.2)
            cursor -= 3.2
        cursor -= 1.5
        low_count = sum(1 for r, _, _ in drawn if _is_low(r))
        for line in _wrap(
                f"THIS SHEET: {len(drawn)} RUNS DRAWN, {low_count} LOW CONFIDENCE.  POSITIONS "
                f"ARE CENTRELINE AS DRAWN; THE END BASIS FOR CUT LENGTH (GRID CENTRELINE, "
                f"COLUMN FACE OR CONNECTION POINT) IS NOT SETTLED.", "Helvetica", 6.2, 200):
            cv.text(14, cursor, line, size=6.2)
            cursor -= 3.2
        note_y = cursor - 2.5
        truncated = False
        for index, note in enumerate((
                f"PACKAGE {package_id}, {project_id}.  NOT ALL MEMBERS HAVE BEEN READ; A MEMBER "
                f"NOT DRAWN HERE IS NOT YET READ, NOT ABSENT.",) + tuple(notes)):
            for line in _wrap(f"{index + 1}. {note}", "Helvetica", 6.2, 200):
                if note_y < 38.0:
                    cv.text(14, 37.0, "NOTES TRUNCATED — SEE SOURCE DATA", size=6.0, bold=True,
                            color=_RED)
                    truncated = True
                    break
                cv.text(14, note_y, line, size=6.2)
                note_y -= 3.2
            if truncated:
                break
        if page_no < len(prepared):
            cv.c.showPage()
    cv.save()
    return Path(path)
