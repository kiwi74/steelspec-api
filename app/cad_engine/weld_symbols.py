"""M2.3 (T3.3) — weld facts, structured weld text and a weld symbol drawn only when sourced.

WHAT THIS IS
============
A light, dependency-free reading of one package weld record (``type``, ``size_mm`` and, when
the source prints them, ``length_mm``, ``location`` and ``side``), the structured text for it,
and a small fillet-weld symbol drawer.

RULES
=====
* A value is shown only when the record holds it.  Anything else is NOT ESTABLISHED.  A size
  or length must be a positive number (not a boolean, NaN, infinity or text).
* A printed reading (``verbatim`` or ``description``) is quoted as a reading and never
  promoted to a size, type, length or location.
* The R2 assumed size (``detailer_practice.assume_weld_size``) is never passed through here:
  an assumed weld is not a sourced weld, so no symbol is drawn for it.
* A symbol is drawn only for a FILLET weld whose record prints a positive size, the side of
  the reference line it applies to (ARROW, OTHER or BOTH) and a location.  The side decides
  which side of the reference line the triangle sits on; without it the symbol would claim
  something the source does not say.  The symbol is a key beside the detail, not placed on
  member geometry.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

__all__ = [
    "SIDES",
    "WELD_NOT_ESTABLISHED",
    "WeldFacts",
    "draw_weld_symbol",
    "symbol_refusals",
    "weld_facts",
    "weld_text",
]

WELD_NOT_ESTABLISHED = "NOT ESTABLISHED"
SIDES = ("ARROW", "OTHER", "BOTH")
_KNOWN = frozenset({"type", "size_mm", "length_mm", "location", "side",
                    "verbatim", "description"})


@dataclasses.dataclass(frozen=True)
class WeldFacts:
    weld_type: str | None
    size_mm: float | None
    length_mm: float | None
    location: str | None
    side: str | None
    reading: str | None
    extra: tuple[tuple[str, str], ...] = ()


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or number <= 0:
        return None
    return number


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _plain(value: Any) -> str:
    if value is None:
        return "NOT STATED"
    if isinstance(value, Mapping):
        return ", ".join(f"{str(k).upper()} {_plain(v)}" for k, v in value.items()) or "NOT STATED"
    if isinstance(value, (list, tuple, set, frozenset)):
        return ", ".join(_plain(v) for v in value) or "NOT STATED"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _g(value: float) -> str:
    return f"{value:g}"


def weld_facts(record: Any) -> WeldFacts:
    """Read one weld record; anything not held stays None."""
    if not isinstance(record, Mapping):
        return WeldFacts(None, None, None, None, None, None)
    side = _text(record.get("side"))
    if side is not None:
        side = side.upper().removesuffix(" SIDE").strip()
        side = side if side in SIDES else None
    reading = _text(record.get("verbatim")) or _text(record.get("description"))
    extra = tuple(
        (str(key), _plain(record[key]))
        for key in sorted(str(item) for item in record if item not in _KNOWN)
        if record.get(key) not in (None, "", (), []))
    weld_type = _text(record.get("type"))
    return WeldFacts(
        weld_type=weld_type.lower() if weld_type else None,
        size_mm=_positive(record.get("size_mm")),
        length_mm=_positive(record.get("length_mm")),
        location=_text(record.get("location")),
        side=side, reading=reading, extra=extra)


def weld_text(facts: WeldFacts) -> str:
    """Structured LABEL VALUE text for a weld; never a Python dict."""
    parts = [
        f"TYPE {facts.weld_type.upper() if facts.weld_type else WELD_NOT_ESTABLISHED}",
        f"SIZE (MM) {_g(facts.size_mm) if facts.size_mm else WELD_NOT_ESTABLISHED}",
        f"LENGTH (MM) {_g(facts.length_mm) if facts.length_mm else WELD_NOT_ESTABLISHED}",
        f"LOCATION {facts.location.upper() if facts.location else WELD_NOT_ESTABLISHED}",
        f"SIDE {facts.side or WELD_NOT_ESTABLISHED}",
    ]
    for key, value in facts.extra:
        parts.append(f"{key.upper()} {value}")
    if facts.reading:
        parts.append(f'PRINTED READING "{facts.reading}" (A READING, NOT A SIZE)')
    return "; ".join(parts)


def symbol_refusals(facts: WeldFacts) -> tuple[str, ...]:
    """Why no symbol can be drawn for this weld (empty when one can)."""
    reasons = []
    if facts.weld_type is None:
        reasons.append("WELD TYPE NOT ESTABLISHED")
    elif "fillet" not in facts.weld_type:
        reasons.append(f"ONLY FILLET SYMBOLS ARE DRAWN ({facts.weld_type.upper()} IS NOT)")
    if facts.size_mm is None:
        reasons.append("WELD SIZE NOT ESTABLISHED")
    if facts.side is None:
        reasons.append("WELD SIDE (ARROW, OTHER OR BOTH) NOT ESTABLISHED")
    if facts.location is None:
        reasons.append("WELD LOCATION NOT ESTABLISHED")
    return tuple(reasons)


def draw_weld_symbol(sheet: Any, x: float, y: float, facts: WeldFacts) -> bool:
    """Draw a fillet weld symbol key at (x, y) on ``sheet``; False when it may not be drawn.

    ``sheet`` needs ``line(x1, y1, x2, y2, width=...)`` and ``text(x, y, value, size=...)``.
    Units are the sheet's (millimetres).  Nothing is drawn when any refusal applies.
    """
    if symbol_refusals(facts):
        return False
    assert facts.size_mm is not None and facts.side is not None and facts.location is not None
    sheet.line(x, y, x + 34, y, width=0.5)                 # reference line
    sheet.line(x, y, x - 8, y + 6, width=0.5)              # arrow
    sheet.line(x - 8, y + 6, x - 5.5, y + 4.2, width=0.5)  # arrow head
    sheet.line(x - 8, y + 6, x - 6.2, y + 3.4, width=0.5)
    legs = {"ARROW": (-1,), "OTHER": (1,), "BOTH": (-1, 1)}[facts.side]
    for direction in legs:                                 # triangle below (arrow side) or above
        y1 = y + direction * 3.6
        sheet.line(x + 8, y, x + 8, y1, width=0.5)
        sheet.line(x + 8, y1, x + 12.2, y, width=0.5)
        sheet.text(x + 3.0, y + (direction * 2.6) - 0.9, _g(facts.size_mm), size=5.5)
    if facts.length_mm is not None:
        sheet.text(x + 14.5, y + 0.9, _g(facts.length_mm), size=5.5)
    sheet.text(x - 8, y - 9.5, f"FILLET {_g(facts.size_mm)} MM, {facts.side} SIDE", size=5.5)
    sheet.text(x - 8, y - 13.0, f"LOCATION: {facts.location.upper()}", size=5.5)
    return True
