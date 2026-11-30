"""Scale a block-wall seat off the plan's own vector geometry (E-27, E-26; Blair, Q1 and Q12, 30 Nov 2026).

THE RULE (Blair, 19 Nov, confirmed on the review page 30 Nov)
=============================================================
Where a seat on a block wall is not printed, SteelSpec may scale it off the wall drawn in the detail, show
the number in orange as a suggested, unconfirmed measurement, and flag it.  Seats only.

* Q1 (E-27): "Show the scaled suggestion (about 160) in orange, unconfirmed and flagged".
* Q12 (E-26): "Show the scaled suggestion (about 190, the full wall) in orange, unconfirmed and flagged".
* Q2 (E-08) picked "flag" but wrote "use the same scaled method": contradictory, held (review page Q20).
  So E-08 is refused here: scaling is allowed only on a detail named in ``APPROVED``.

HOW IT MEASURES (no shop drawing, nothing printed is overridden)
================================================================
In the detail's window the MDS plan draws a block wall as two grey shell rectangles (fill 0.67) either side
of a lighter core, and the steel beam in dark red (fill 0.66, 0.06, 0.01).  The wall's two outer faces are
the left edge of the left shells and the right edge of the right shells.  The beam end is the extreme of the
red shapes that lies inside the wall's width; the other extreme lies outside it (the beam body).  The seat is
the distance from the wall face the beam comes from to the beam end, in PDF points, times the detail scale
(1:10 -> 25.4 / 72 * 10 mm per point).  On Victoria: wall 53.8 pt = 189.8 mm; E-27 beam end 45.2 pt from the
near face = 159.4 mm; E-26 beam end at the far face = 189.8 mm.

LIMITS (printed with every result)
==================================
* It is a measurement of a drawing, not a dimension.  The same method on E-06, where the plan prints a 200
  seat, gives 189.8 mm: a scaled seat can run about 10 mm under the printed value.  ``suggested_mm`` is
  therefore rounded to the nearest 10 mm and the raw figure is kept beside it.
* A printed seat always wins: a detail whose reader status says the seat is printed is not scaled.
* Status ``OBSERVED_SCALED``, ``display == "ORANGE"``, ``confirmed == False``.  Never FACT, never printed,
  never CONFIRMED, and it carries no confirmation a cut length could use.
* If the wall, the beam, or which side the beam comes from is unclear the result is NOT ESTABLISHED, with the
  reason.  Nothing is guessed.
* Tuned on one office's drawing style (MDS block walls, A1 sheet) and one job.  No renderer or schedule
  reads it yet.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "STATUS_SCALED", "STATUS_NOT_ESTABLISHED", "STATUS_PRINTED", "DISPLAY_ORANGE", "APPROVED", "SeatScaling",
    "WallBeamMeasure", "measure_wall_and_beam", "scale_seat", "read_pdf_seat_scalings", "mm_per_point",
]

STATUS_SCALED = "OBSERVED_SCALED"
STATUS_NOT_ESTABLISHED = "NOT ESTABLISHED"
STATUS_PRINTED = "PRINTED_ON_PLAN"  # same string as plan_detail_reader.STATUS_PRINTED
DISPLAY_ORANGE = "ORANGE"

#: details where a named person's answer allows a scaled seat (review page, account id, answer time)
APPROVED: dict[str, str] = {
    "E-27": "Q1 (seat-e27) choice d, account u_9vsyqxH4_V8f1EcQwbvGXw, 1796009367580",
    "E-26": "Q12 (seat-e26) choice a, account u_9vsyqxH4_V8f1EcQwbvGXw, 1796010937443",
}

WALL_SHELL_FILL = 0.67
BEAM_FILL = (0.66, 0.06, 0.01)
FILL_TOL = 0.04
MIN_SHELL_HEIGHT = 20.0          # pt; a block shell is taller than any label box
SHELL_WIDTH = (4.0, 14.0)        # pt; a 30 mm shell at 1:10 is about 8.5 pt
POINT_MM = 25.4 / 72.0
ROUND_TO_MM = 10


def mm_per_point(scale: Any) -> float | None:
    """mm of real length per PDF point for a ``1:N`` scale text, else ``None``."""
    m = re.fullmatch(r"\s*1\s*:\s*(\d+(?:\.\d+)?)\s*", scale) if isinstance(scale, str) else None
    if not m or not float(m.group(1)) > 0:
        return None
    return POINT_MM * float(m.group(1))


@dataclass(frozen=True)
class WallBeamMeasure:
    wall_x0: float
    wall_x1: float
    beam_end_x: float
    beam_from: str                   # "left" | "right": the side of the wall the beam body is on
    seat_pt: float
    wall_pt: float


@dataclass(frozen=True)
class SeatScaling:
    detail_id: str
    status: str
    display: str
    seat_mm: float | None = None
    suggested_mm: int | None = None
    wall_mm: float | None = None
    method: str = ""
    allowed_by: str = ""
    confirmed: bool = False
    reason: str = ""
    limits: str = ""

    def text(self) -> str:
        if self.status != STATUS_SCALED:
            return f"SEAT NOT SCALED: {self.reason}"
        return (f"SEAT ABOUT {self.suggested_mm} mm (SCALED FROM THE PLAN, {self.seat_mm:.1f} mm MEASURED), "
                "SUGGESTED AND UNCONFIRMED")


def _close(a: float, b: float, tol: float = FILL_TOL) -> bool:
    return abs(a - b) <= tol


def _fill(d: Mapping[str, Any]) -> tuple[float, float, float] | None:
    f = d.get("fill")
    return tuple(float(v) for v in f) if isinstance(f, Sequence) and not isinstance(f, str) and len(f) == 3 else None


def _inside(rect: Sequence[float], window: Sequence[float]) -> bool:
    return rect[0] >= window[0] and rect[1] >= window[1] and rect[2] <= window[2] and rect[3] <= window[3]


def measure_wall_and_beam(drawings: Iterable[Mapping[str, Any]], window: Sequence[float]) -> WallBeamMeasure | str:
    """The wall faces, the beam end and the seat in points; or the reason it cannot be measured."""
    shells, beams = [], []
    for d in drawings:
        rect, fill = d.get("rect"), _fill(d)
        if rect is None or fill is None or not _inside(rect, window):
            continue
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if all(_close(c, WALL_SHELL_FILL) for c in fill) and h >= MIN_SHELL_HEIGHT and SHELL_WIDTH[0] <= w <= SHELL_WIDTH[1]:
            shells.append(rect)
        elif all(_close(a, b, 0.05) for a, b in zip(fill, BEAM_FILL)):
            beams.append(rect)
    if not shells:
        return "NO BLOCK WALL SHELLS FOUND IN THE DETAIL"
    wall_x0, wall_x1 = min(r[0] for r in shells), max(r[2] for r in shells)
    left = [r for r in shells if r[0] <= wall_x0 + 1.0]
    right = [r for r in shells if r[2] >= wall_x1 - 1.0]
    if not left or not right or wall_x1 - wall_x0 < 2 * SHELL_WIDTH[0]:
        return "THE WALL HAS NO TWO FACES"
    if not beams:
        return "NO STEEL BEAM FOUND IN THE DETAIL"
    xmin, xmax = min(r[0] for r in beams), max(r[2] for r in beams)
    slack = 1.0
    in_min = wall_x0 - slack <= xmin <= wall_x1 + slack
    in_max = wall_x0 - slack <= xmax <= wall_x1 + slack
    if in_min == in_max:
        return ("THE BEAM END CANNOT BE TOLD FROM THE BEAM BODY (BOTH EXTREMES INSIDE THE WALL OR NEITHER)")
    if in_max:
        end, side, near = xmax, "left", wall_x0
        seat = end - near
    else:
        end, side, near = xmin, "right", wall_x1
        seat = near - end
    wall = wall_x1 - wall_x0
    if not (0 < seat <= wall + slack):
        return "THE BEAM END IS NOT WITHIN THE WALL'S WIDTH"
    return WallBeamMeasure(wall_x0, wall_x1, end, side, min(seat, wall), wall)


def scale_seat(detail_id: str, scale: Any, window: Sequence[float], drawings: Iterable[Mapping[str, Any]],
               end_position: Mapping[str, Any] | None = None, approved: Mapping[str, str] | None = None) -> SeatScaling:
    approved = APPROVED if approved is None else approved
    limits = ("A SCALED SEAT CAN RUN ABOUT 10 mm UNDER A PRINTED ONE (E-06 SCALES TO 190, PRINTS 200); "
              "SEATS ONLY; NOT A DIMENSION")

    def refuse(reason: str) -> SeatScaling:
        return SeatScaling(detail_id, STATUS_NOT_ESTABLISHED, DISPLAY_ORANGE, reason=reason)

    if (end_position or {}).get("status") == STATUS_PRINTED:
        return refuse("THE PLAN PRINTS THE SEAT; A PRINTED VALUE ALWAYS WINS")
    if detail_id not in approved:
        return refuse("NO NAMED ANSWER ALLOWS A SCALED SEAT ON THIS DETAIL")
    k = mm_per_point(scale)
    if k is None:
        return refuse("THE DETAIL SCALE IS NOT READABLE AS 1:N")
    got = measure_wall_and_beam(drawings, window)
    if isinstance(got, str):
        return refuse(got)
    seat_mm = got.seat_pt * k
    return SeatScaling(
        detail_id, STATUS_SCALED, DISPLAY_ORANGE, seat_mm=round(seat_mm, 1),
        suggested_mm=int(round(seat_mm / ROUND_TO_MM)) * ROUND_TO_MM, wall_mm=round(got.wall_pt * k, 1),
        method=(f"wall faces and beam end measured off the plan vectors at {scale}; seat = beam end to the wall "
                f"face the beam comes from ({got.beam_from})"),
        allowed_by=approved[detail_id], confirmed=False, limits=limits)


def read_pdf_seat_scalings(path: str, details_by_page: Mapping[int, Iterable[Any]],
                           approved: Mapping[str, str] | None = None) -> list[SeatScaling]:
    """Scale the seat of every given ``PlanDetail`` (grouped by 0-based page) whose reader status is not printed
    and that is a seat detail; other details are not touched."""
    import pymupdf  # imported here so the pure functions work without it
    doc = pymupdf.open(path)
    out: list[SeatScaling] = []
    for index, details in details_by_page.items():
        drawings = doc[index].get_drawings()
        for d in details:
            ep = getattr(d, "end_position", None) or {}
            if ep.get("kind") != "seat":
                continue
            out.append(scale_seat(d.detail_id, getattr(d, "scale", None), d.window, drawings, ep, approved))
    return out
