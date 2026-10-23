"""THE SHAPE OF A HOLE PATTERN — one total classification, shared by every consumer.

WHY THIS EXISTS
===============
The drawing generator, the dispatch expectations and the verifier each decided independently
whether a set of hole centres formed a "pattern", and they decided it differently: dispatch
keyed on the distinct X/Y coordinate counts, so a diagonal two-hole pair looked like a 2×2
grid; the generator also required the hole COUNT to match the shape, so it emitted no PATTERN
line for the same layout; the verifier then demanded a PATTERN line the generator could never
print. A valid, explicitly reviewed layout could therefore produce an artifact that failed
verification.

This module classifies a centre set ONCE, totally and closed:

    SINGLE        1 hole
    VERTICAL_2    2 holes sharing one X, on two Ys
    HORIZONTAL_2  2 holes sharing one Y, on two Xs
    GRID_2x2      4 distinct holes filling a 2×2 rectangle
    UNSUPPORTED   anything else (diagonal pair, L/T shape, 3 holes, non-grid 4, ...)

`UNSUPPORTED` is a REFUSAL, not "no pattern": a caller must never treat its absence as success.
The classification is pure arithmetic over reviewed centres. It does NOT measure geometry and
it does NOT prove the centres were read correctly from the drawing — that remains the source
binding's job. It imports only the standard library.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence

__all__ = [
    "SINGLE_HOLE",
    "VERTICAL_2",
    "HORIZONTAL_2",
    "GRID_2X2",
    "UNSUPPORTED_LAYOUT",
    "HOLE_LAYOUT_KINDS",
    "SUPPORTED_LAYOUT_KINDS",
    "HoleLayout",
    "classify_centres",
    "chain_values",
]

SINGLE_HOLE = "SINGLE"
VERTICAL_2 = "VERTICAL_2"
HORIZONTAL_2 = "HORIZONTAL_2"
GRID_2X2 = "GRID_2x2"
UNSUPPORTED_LAYOUT = "UNSUPPORTED_LAYOUT"

HOLE_LAYOUT_KINDS = (SINGLE_HOLE, VERTICAL_2, HORIZONTAL_2, GRID_2X2, UNSUPPORTED_LAYOUT)
SUPPORTED_LAYOUT_KINDS = (SINGLE_HOLE, VERTICAL_2, HORIZONTAL_2, GRID_2X2)

_TOLERANCE = 1e-6


def _rounded(value: float) -> float:
    return round(float(value), 6)


@dataclasses.dataclass(frozen=True)
class HoleLayout:
    """One centre set's classified shape. `kind` is always one of `HOLE_LAYOUT_KINDS`."""
    kind: str
    centres: tuple[tuple[float, float], ...]
    x_positions: tuple[float, ...]
    y_positions: tuple[float, ...]

    @property
    def supported(self) -> bool:
        """True exactly when the drawing grammar can state this layout as a pattern."""
        return self.kind in SUPPORTED_LAYOUT_KINDS

    def spacing_x(self) -> float | None:
        """The single X spacing, or None when the layout has none (or is unsupported)."""
        if self.kind in (HORIZONTAL_2, GRID_2X2) and len(self.x_positions) == 2:
            return self.x_positions[1] - self.x_positions[0]
        return None

    def spacing_y(self) -> float | None:
        if self.kind in (VERTICAL_2, GRID_2X2) and len(self.y_positions) == 2:
            return self.y_positions[1] - self.y_positions[0]
        return None

    def single_centre(self) -> tuple[float, float] | None:
        return self.centres[0] if self.kind == SINGLE_HOLE else None


def classify_centres(centres: Sequence[Sequence[float]]) -> HoleLayout:
    """Classify a centre set. Total: every input maps to exactly one kind.

    A pair is `(x, y)` in whatever frame the caller measured. Duplicate points are collapsed
    only for counting distinct positions; the returned `centres` preserves the input order.
    """
    pairs = tuple((float(pair[0]), float(pair[1])) for pair in centres)
    xs = tuple(sorted({_rounded(x) for x, _ in pairs}))
    ys = tuple(sorted({_rounded(y) for _, y in pairs}))
    distinct = {(_rounded(x), _rounded(y)) for x, y in pairs}

    if len(pairs) == 1:
        kind = SINGLE_HOLE
    elif len(pairs) == 2 and len(xs) == 1 and len(ys) == 2:
        kind = VERTICAL_2
    elif len(pairs) == 2 and len(xs) == 2 and len(ys) == 1:
        kind = HORIZONTAL_2
    elif len(pairs) == 4 and len(xs) == 2 and len(ys) == 2 and len(distinct) == 4:
        kind = GRID_2X2
    else:
        kind = UNSUPPORTED_LAYOUT
    return HoleLayout(kind=kind, centres=pairs, x_positions=xs, y_positions=ys)


def _axis_chain(positions: Sequence[float], extent: float) -> set[float]:
    """Edge offsets and adjacent spacings along one axis — the drawing's chain values."""
    if not positions:
        return set()
    if len(positions) == 1:
        # A single position on this axis is one measured offset, not an edge pair.
        return {_rounded(positions[0])}
    values = {_rounded(positions[0]), _rounded(float(extent) - float(positions[-1]))}
    values.update(_rounded(b - a) for a, b in zip(positions, positions[1:]))
    return values


def chain_values(layout: HoleLayout, *, extent_x: float, extent_y: float) -> tuple[float, ...]:
    """The dimension-chain values for a SUPPORTED layout, sorted; `()` for anything else.

    A single hole has a measured centre, not a chain, and an unsupported layout has no chain
    the drawing can state — both return `()`, and the caller must treat that as "no chain
    evidence", never as a valid empty pattern.
    """
    if layout.kind in (SINGLE_HOLE, UNSUPPORTED_LAYOUT):
        return ()
    values = _axis_chain(layout.x_positions, extent_x) \
        | _axis_chain(layout.y_positions, extent_y)
    return tuple(sorted(values))
