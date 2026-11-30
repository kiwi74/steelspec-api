"""One opt-in package sheet that lists what the PRINTED plan details give, as Blair asked (30 Nov 2026).

WHAT IT BRINGS TOGETHER
=======================
Three readers that were built, tested and wired to nothing until now, run over the engineer's plan PDF:

* ``printed_dimension_answers`` (Q11): a run-together printed dimension such as E-21's ``3030`` is read as
  30 | 30 only because a named person said so, and a conflict is flagged orange.
* ``plan_seat_scaling`` (Q1, Q12): a block-wall seat the plan does not print is scaled off the drawn wall on
  the details a named answer allows, and shown as a suggestion, orange and unconfirmed.
* ``plan_weld_symbols`` (Q10): weld symbols drawn on the details (size, fillet, all round) are listed as
  "printed on the plan", never as a weld record.

THE SHEET IS EVIDENCE, NOT A DIMENSION SCHEDULE
===============================================
Nothing on this sheet feeds a cut length, a hole, a weld record, a schedule total or a package status.
Every reading carries the status the reader gave it; a scaled seat says it is a measurement of a drawing; a
number the plan does not make clear says NOT ESTABLISHED with the reason; a symbol that is not recognised is
reported as "no weld symbol recognised", never as "no weld".  The sheet is added only when the pipeline is
given ``--plan-readings``; with the flag off the package is the same as before.

The pure ``build_plan_readings`` takes already-read details so it can be tested without a PDF;
``read_plan_pdf`` is the thin PDF wrapper.
"""
from __future__ import annotations

import datetime
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.plan_seat_scaling import SeatScaling
from app.cad_engine.plan_weld_symbols import WeldSymbolRead
from app.cad_engine.printed_dimension_answers import (
    ANSWERS, DISPLAY_ORANGE, PrintedReadingAnswer, ResolvedDimension, resolve_dimensions,
)

__all__ = ["PLAN_READINGS_NUMBER", "PLAN_READINGS_TITLE", "build_plan_readings", "read_plan_pdf", "render_plan_readings"]

PLAN_READINGS_NUMBER = "SS-SUM-003"
PLAN_READINGS_TITLE = "PLAN READINGS (PRINTED, SCALED, WELD SYMBOLS)"
_MAX_ROWS = 22


def _dimension_row(r: ResolvedDimension) -> dict[str, str]:
    value = " | ".join(f"{p:g}" for p in r.parts) if r.parts else "NOT ESTABLISHED"
    note = r.reason or r.source
    if r.conflicts:
        note = f"{note}; CONFLICT: {'; '.join(r.conflicts)}" if note else f"CONFLICT: {'; '.join(r.conflicts)}"
    return {"detail": r.detail_id, "printed": r.printed_text, "reading": value, "status": r.status,
            "display": r.display, "note": note}


def _seat_row(s: SeatScaling) -> dict[str, str]:
    if s.suggested_mm is None:
        reading = "NOT ESTABLISHED"
        note = s.reason
    else:
        reading = f"ABOUT {s.suggested_mm:g} mm (RAW {s.seat_mm:g})"
        note = f"{s.method}; {s.limits}; ALLOWED BY {s.allowed_by}"
    return {"detail": s.detail_id, "reading": reading, "status": s.status, "display": s.display,
            "confirmation": "NONE", "note": note}


def _symbol_row(w: WeldSymbolRead) -> dict[str, str]:
    size = f"{w.size_mm:g}" if isinstance(w.size_mm, (int, float)) else "NOT ESTABLISHED"
    return {"detail": w.detail_id or "NOT LOCATED", "size": size, "kind": w.kind,
            "all_round": "YES" if w.all_round else "NOT SEEN", "flags": "; ".join(w.flags)}


def build_plan_readings(
    details: Iterable[Any], seat_scalings: Iterable[SeatScaling] = (),
    weld_symbols: Iterable[WeldSymbolRead] = (), *, answers: Iterable[PrintedReadingAnswer] = ANSWERS,
) -> dict[str, Any]:
    details = list(details)
    dimensions: list[ResolvedDimension] = []
    for d in details:
        # only the run-together tokens are interesting here: a plainly printed number needs no reading
        dimensions += [r for r in resolve_dimensions(d, answers) if r.status != "DESIGN_PRINTED"]
    seats = list(seat_scalings)
    symbols = list(weld_symbols)
    detail_ids_with_symbol = {w.detail_id for w in symbols if w.detail_id}
    return {
        "details_read": len(details),
        "dimensions": [_dimension_row(r) for r in dimensions],
        "seats": [_seat_row(s) for s in seats],
        "weld_symbols": [_symbol_row(w) for w in symbols],
        "details_with_no_weld_symbol_recognised": sorted(
            d.detail_id for d in details if d.detail_id not in detail_ids_with_symbol),
        "summary": {
            "dimensions_read_by_named_person": sum(1 for r in dimensions if r.parts),
            "dimensions_not_established": sum(1 for r in dimensions if not r.parts),
            "dimensions_flagged_orange": sum(1 for r in dimensions if r.display == DISPLAY_ORANGE),
            "seats_suggested": sum(1 for s in seats if s.suggested_mm is not None),
            "seats_not_established": sum(1 for s in seats if s.suggested_mm is None),
            "weld_symbols_printed": len(symbols),
        },
    }


def read_plan_pdf(path: str | Path, pages: Sequence[int] | None = None) -> dict[str, Any]:
    """Read the details, scale the seats the answers allow and find the weld symbols of one plan PDF."""
    from app.cad_engine import plan_detail_reader as R
    from app.cad_engine.plan_seat_scaling import read_pdf_seat_scalings
    from app.cad_engine.plan_weld_symbols import read_pdf_weld_symbols

    readings = R.read_pdf(str(path), pages)
    R.resolve_bubbles(readings)
    indexes = list(pages) if pages is not None else list(range(len(readings)))
    details = [d for r in readings for d in r.details]
    by_page = {i: [d for d in r.details] for i, r in zip(indexes, readings)}
    windows = {i: {d.detail_id: d.window for d in r.details} for i, r in zip(indexes, readings)}
    scalings = read_pdf_seat_scalings(str(path), by_page)
    found = read_pdf_weld_symbols(str(path), indexes, windows)
    symbols = [w for syms in found.values() for w in syms]
    return build_plan_readings(details, scalings, symbols)


def render_plan_readings(
    path: str | Path, *, readings: Mapping[str, Any], package_id: str, project_id: str,
    issue_date: datetime.date, source_name: str = "", revision: str = "A",
    drawing_number: str = PLAN_READINGS_NUMBER, notes: Sequence[str] = (),
) -> Path:
    from app.cad_engine.shop_part_sheet import _Canvas, _table
    from app.cad_engine.shop_release_status_sheet import _frame
    from app.drawing_generator.sheet_layout import draw_notes_area

    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec plan readings")
    zones = _frame(cv, drawing_number, PLAN_READINGS_TITLE, 1, 1, package_id=package_id, project_id=project_id,
                   issue_date=issue_date, revision=revision, sheet_class="SUMMARY",
                   source=source_name or "ENGINEER'S PLAN PDF")
    bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)

    def rows(items, keys, limit=_MAX_ROWS):
        return [tuple(i[k] for k in keys) for i in items[:limit]]

    def more(items, y):
        if len(items) > _MAX_ROWS:
            cv.text(14, y, f"+ {len(items) - _MAX_ROWS} MORE: SEE pipeline-report.json", size=6.5)
            y -= 4
        return y

    dims, seats, syms = readings["dimensions"], readings["seats"], readings["weld_symbols"]
    y = _table(cv, 14, zones.tables[3], (22, 26, 42, 92, 20, 178),
               ("DETAIL", "PRINTED", "READING", "STATUS", "DISPLAY", "NOTE"),
               rows(dims, ("detail", "printed", "reading", "status", "display", "note")) or
               [("-", "-", "NONE RUN TOGETHER ON THE DETAILS READ", "-", "-", "-")],
               title="PRINTED DIMENSIONS THE PLAN TEXT RUNS TOGETHER (ONLY A NAMED ANSWER RESOLVES ONE)",
               size=5.2, line_mm=2.5, bottom=bottom)
    y = more(dims, y) - 3
    y = _table(cv, 14, y, (22, 56, 60, 18, 22, 162),
               ("DETAIL", "SCALED SEAT", "STATUS", "DISPLAY", "CONFIRMATION", "NOTE"),
               rows(seats, ("detail", "reading", "status", "display", "confirmation", "note")) or
               [("-", "NONE REQUESTED", "-", "-", "-", "-")],
               title="SEATS SCALED OFF THE DRAWN WALL (SUGGESTIONS ONLY)", size=5.2, line_mm=2.5, bottom=bottom)
    y = more(seats, y) - 3
    y = _table(cv, 14, y, (28, 22, 24, 22, 284),
               ("DETAIL", "SIZE mm", "KIND", "ALL ROUND", "FLAGS"),
               rows(syms, ("detail", "size", "kind", "all_round", "flags")) or
               [("-", "NO WELD SYMBOL RECOGNISED", "-", "-", "-")],
               title="WELD SYMBOLS DRAWN ON THE DETAILS (EVIDENCE THAT A SIZE IS PRINTED; NOT A WELD RECORD)",
               size=5.2, line_mm=2.5, bottom=bottom)
    y = more(syms, y)
    s = readings["summary"]
    draw_notes_area(cv, [
        "THIS SHEET IS EVIDENCE.  NOTHING ON IT FEEDS A CUT LENGTH, A HOLE, A WELD RECORD, A TOTAL OR A STATUS.",
        "ORANGE MEANS CONFLICTING, SCALED OR NOT ESTABLISHED: FOLLOW THE PRINTED MEASUREMENT AND ASK THE ENGINEER.",
        "A READING MADE BY A NAMED PERSON IS THEIR ANSWER; THEIR AUTHORITY IS NOT VERIFIED HERE.",
        "A WELD SYMBOL THAT IS NOT RECOGNISED IS NOT 'NO WELD': ONLY 'NO WELD SYMBOL RECOGNISED'.",
        f"DETAILS READ {readings['details_read']}; DIMENSIONS READ BY A NAMED PERSON "
        f"{s['dimensions_read_by_named_person']}, NOT ESTABLISHED {s['dimensions_not_established']}; "
        f"SEATS SUGGESTED {s['seats_suggested']}, NOT ESTABLISHED {s['seats_not_established']}; "
        f"WELD SYMBOLS {s['weld_symbols_printed']}.",
        f"PACKAGE {package_id}.", *notes], zones.notes)
    cv.save()
    return Path(path)
