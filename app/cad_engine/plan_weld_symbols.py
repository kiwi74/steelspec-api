"""Read the weld symbols PRINTED on an MDS plan detail (plans only, no shop drawing).

WHY THIS EXISTS
===============
The 23 Nov survey of the Victoria details (``detail_survey``) looked for the words "fillet", "CFW" and so on
in the detail's text notes and concluded that no detail prints a weld size.  That was wrong.  The MDS
details print weld symbols as DRAWN GRAPHICS: a blue leader with an arrowhead, a small circle where the
leader meets the reference line (the "weld all round" mark), a small triangle (the fillet mark) and a size
written as a lone number, which the note reader never sees.  Blair (30 Nov, review page Q10) said as much:
the details show a 6 mm fillet weld all round.  On the two Victoria PDFs this finds a "6" on E-07 (two
symbols), E-09 (two) and, in the 22 Jan 2020 issue only, E-21 (one).

WHAT IS READ AND WHAT IS NOT
============================
Read, from the drawing itself:

* ``size_mm``: the lone number written beside the symbol, in the symbol colour.
* ``kind``: ``fillet`` when a triangle (two short strokes meeting at a point) is drawn beside the number;
  otherwise ``NOT ESTABLISHED``.
* ``all_round``: a circle is drawn at the leader's elbow.
* ``arrow_tip``: where the leader ends, in sheet points.  A locator, not a dimension.

NOT read, and printed as such: which side of the joint the weld is on, which two parts it joins, and the
weld length.  The arrow tip says where the leader points; it does not say which plate that is.  A symbol is
therefore evidence that a size is printed, not a weld record.  Nothing here supplies a weld to a drawing,
nothing is ``FACT``, and no value is assumed.  The status is ``WELD_SYMBOL_PRINTED_ON_PLAN``.

LIMITS
======
Tuned on one engineering office's plans (the blue weld symbols of MDS, A1 sheet, PDF points) and two PDFs of
one job.  A symbol whose colour, circle or triangle differs from that drawing style is not recognised, and a
symbol that is not recognised is NOT reported as "no weld": the caller must say "no weld symbol recognised".
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "STATUS_SYMBOL_PRINTED", "NOT_ESTABLISHED", "WeldSymbolRead", "read_weld_symbols",
    "read_pdf_weld_symbols", "is_symbol_blue",
]

STATUS_SYMBOL_PRINTED = "WELD_SYMBOL_PRINTED_ON_PLAN"
NOT_ESTABLISHED = "NOT ESTABLISHED"

# --- drafting constants of the MDS weld symbols (PDF points) --------------------------------------
TEXT_SEARCH_RADIUS = 45.0        # a circle or triangle belongs to a size when it is this close to the number
TRIANGLE_RADIUS = 14.0           # the fillet triangle sits right beside the number
CIRCLE_DIAMETER = (3.0, 9.0)     # the all-round circle is about 5.7 pt across
TRIANGLE_SIDE = (2.0, 9.0)       # the triangle's strokes are about 5 to 8 pt long
_SIZE = re.compile(r"^\d+(?:\.\d+)?$")


def is_symbol_blue(colour: Any) -> bool:
    """True for the light blue of the MDS weld symbols, as an (r, g, b) fraction tuple or a 24-bit integer."""
    if isinstance(colour, bool):
        return False
    if isinstance(colour, int):
        r, g, b = ((colour >> 16) & 255) / 255, ((colour >> 8) & 255) / 255, (colour & 255) / 255
    elif isinstance(colour, Sequence) and not isinstance(colour, str) and len(colour) == 3:
        r, g, b = (float(v) for v in colour)
    else:
        return False
    return b >= 0.9 and r <= 0.45 and 0.45 <= g <= 0.8


@dataclass(frozen=True)
class WeldSymbolRead:
    detail_id: str | None
    size_mm: float
    kind: str                           # "fillet" or NOT ESTABLISHED
    all_round: bool
    arrow_tip: tuple[float, float] | None
    text_at: tuple[float, float]
    side: str = NOT_ESTABLISHED
    joins: str = NOT_ESTABLISHED
    length: str = NOT_ESTABLISHED
    status: str = STATUS_SYMBOL_PRINTED
    flags: tuple[str, ...] = ()

    def text(self) -> str:
        what = "FILLET" if self.kind == "fillet" else "WELD (TYPE NOT ESTABLISHED)"
        around = " ALL ROUND" if self.all_round else ""
        return f"{self.size_mm:g} mm {what}{around}, SYMBOL PRINTED; SIDE, JOINT AND LENGTH NOT ESTABLISHED"


def _centre(rect: Sequence[float]) -> tuple[float, float]:
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _is_circle(drawing: Mapping[str, Any]) -> bool:
    items = drawing.get("items") or ()
    rect = drawing.get("rect") or (0, 0, 0, 0)
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    lo, hi = CIRCLE_DIAMETER
    return (len(items) == 4 and all(it[0] == "c" for it in items)
            and lo <= w <= hi and lo <= h <= hi and abs(w - h) < 1.0)


def _segments(drawing: Mapping[str, Any]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    out = []
    for it in drawing.get("items") or ():
        if it[0] == "l":
            out.append(((float(it[1][0]), float(it[1][1])), (float(it[2][0]), float(it[2][1]))))
    return out


def _find_triangle(segs: Sequence[tuple[tuple[float, float], tuple[float, float]]],
                   near: tuple[float, float]) -> bool:
    """Two short strokes of a fillet triangle that share an end point, close to the size number."""
    lo, hi = TRIANGLE_SIDE
    short = [s for s in segs
             if lo <= _dist(*s) <= hi and min(_dist(s[0], near), _dist(s[1], near)) <= TRIANGLE_RADIUS]
    for i, a in enumerate(short):
        for b in short[i + 1:]:
            if any(_dist(p, q) < 0.4 for p in a for q in b):
                return True
    return False


def _window_of(point: tuple[float, float], windows: Mapping[str, Sequence[float]]) -> str | None:
    hits = [k for k, w in windows.items() if w[0] <= point[0] <= w[2] and w[1] <= point[1] <= w[3]]
    return hits[0] if len(hits) == 1 else None


def read_weld_symbols(texts: Iterable[Mapping[str, Any]], drawings: Iterable[Mapping[str, Any]],
                      windows: Mapping[str, Sequence[float]] | None = None) -> list[WeldSymbolRead]:
    """Weld symbols on ONE page, from its text spans and its vector drawings.

    ``texts``: mappings with ``text``, ``bbox`` and ``color``.  ``drawings``: mappings shaped like PyMuPDF's
    ``get_drawings()``: ``color`` (stroke), ``rect`` and ``items`` (``("l", p1, p2)`` or ``("c", ...)``).
    ``windows``: detail id -> (x0, y0, x1, y1); a symbol is given the id of the one window that holds its
    number, and ``None`` when no window or more than one does.
    """
    windows = windows or {}
    blue = [d for d in drawings if is_symbol_blue(d.get("color"))]
    circles = [(_centre(d["rect"]), d) for d in blue if _is_circle(d)]
    segs = [s for d in blue for s in _segments(d)]
    out: list[WeldSymbolRead] = []
    for t in texts:
        text = str(t.get("text", "")).strip()
        if not _SIZE.match(text) or not is_symbol_blue(t.get("color")):
            continue
        size = float(text)
        if not size > 0:
            continue
        here = _centre(t["bbox"])
        flags: list[str] = []
        near_circles = sorted((c for c in circles if _dist(c[0], here) <= TEXT_SEARCH_RADIUS),
                              key=lambda c: _dist(c[0], here))
        circle = near_circles[0][0] if near_circles else None
        tip = None
        if circle is not None:
            leaders = [s for s in segs if _dist(s[0], circle) < 1.0 or _dist(s[1], circle) < 1.0]
            # the reference line runs level through the circle; the leader is the long stroke that does not
            long_leaders = [s for s in leaders if _dist(*s) > 8.0 and abs(s[0][1] - s[1][1]) > 0.5]
            if long_leaders:
                s = max(long_leaders, key=lambda s: _dist(*s))
                tip = s[1] if _dist(s[0], circle) < _dist(s[1], circle) else s[0]
            else:
                flags.append("NO LEADER FOUND AT THE CIRCLE")
        else:
            flags.append("NO ALL-ROUND CIRCLE FOUND")
        fillet = _find_triangle(segs, here)
        if not fillet:
            flags.append("NO FILLET TRIANGLE FOUND BESIDE THE NUMBER")
        out.append(WeldSymbolRead(
            detail_id=_window_of(here, windows), size_mm=size, kind="fillet" if fillet else NOT_ESTABLISHED,
            all_round=circle is not None, arrow_tip=tip, text_at=here, flags=tuple(flags)))
    out.sort(key=lambda w: (w.detail_id or "", w.text_at[1], w.text_at[0]))
    return out


def read_pdf_weld_symbols(path: str, pages: Sequence[int] | None = None,
                          windows_by_page: Mapping[int, Mapping[str, Sequence[float]]] | None = None
                          ) -> dict[int, list[WeldSymbolRead]]:
    """Weld symbols per 0-based page of a PDF.  ``windows_by_page`` maps a page to its detail windows
    (for example from ``plan_detail_reader.read_pdf``); without it ``detail_id`` is ``None``."""
    import pymupdf  # imported here so the pure functions work without it
    doc = pymupdf.open(path)
    result: dict[int, list[WeldSymbolRead]] = {}
    for index in (range(len(doc)) if pages is None else pages):
        page = doc[index]
        texts = [{"text": s["text"], "bbox": s["bbox"], "color": s["color"]}
                 for b in page.get_text("dict")["blocks"] for line in b.get("lines", ())
                 for s in line["spans"]]
        result[index] = read_weld_symbols(texts, page.get_drawings(), (windows_by_page or {}).get(index))
    return result
