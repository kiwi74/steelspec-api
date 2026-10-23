"""J63G1 — THE PLATE'S SOURCE HOLE DETAIL: what the drawing states, and whether its holes can be placed.

WHAT THIS IS
============
One frozen record of a plate's hole call-out exactly as a source detail states it — how many
holes, their diameter, and the two dimension CHAINS that locate them — plus one resolver that
answers whether those chains place the holes WITHOUT a guess. Nothing here performs I/O, builds
geometry, or draws anything: it is the vocabulary and the arithmetic.

WHY A RESOLVER, AND WHAT "UNRESOLVED" MEANS
===========================================
A chain locates holes only relative to a DATUM — the end or edge it is measured from. If the
source does not say which, an ASYMMETRIC chain describes two different patterns, mirrored, and the
holes are UNRESOLVED. A SYMMETRIC chain is the exception, and it is arithmetic rather than a
decision: its mirror is the same set of positions, so there is no alternative to choose and the
placement resolves (with `HolePlacement.datum_independent` stating why). And if the source prints
two different dimensions for one offset, that offset is simply not known. Resolved patterns never
come from a guessed datum: this module returns the reasons and NO coordinates for every genuine
ambiguity, and every caller must show the plate as INCOMPLETE rather than draw a guessed pattern.
`2 x 18 mm` on Selby sheet 001's PL028 detail is the motivating case for the competing 30/35 mm
offset; Selby sheet 017's PL008 (`4 X 22`, `85|170|85`, `45|90|45`) is the symmetric case.

WHAT THIS IS NOT
================
  - It does NOT reconcile competing dimensions. 30 mm and 35 mm for the same offset is a question
    for a human, not an average or a "closest fit".
  - It does NOT decide a datum. An unstated end is never defaulted to START; a symmetric chain is
    computed from START only after proving the END gives the same centres.
  - It does NOT draw. It returns centres or reasons; a caller decides what to do with them.
"""
from __future__ import annotations

import dataclasses

__all__ = [
    "DATUM_START",
    "DATUM_END",
    "DATUM_ORIGINS",
    "PlateHoleDetail",
    "HolePlacement",
    "resolve_hole_placement",
]

#: The two ends a hole chain may be measured from — the same START/END vocabulary the rest of the
#: engine uses. A chain measured from the far end is the mirror of one measured from the near end.
DATUM_START = "START"
DATUM_END = "END"
DATUM_ORIGINS = (DATUM_START, DATUM_END)

_TOLERANCE_MM = 1e-6


@dataclasses.dataclass(frozen=True)
class PlateHoleDetail:
    """A plate hole call-out exactly as a source states it. A STATEMENT, not a placement.

    `chain_along_length_mm` runs along the plate's length (its member length), and
    `chain_along_width_mm` along its width (the flat bar's width); each chain's segments must sum
    to that dimension, and it holds one more segment than there are holes along that axis.

    `datum_origin` is which end the chains are measured from, or None when the source does not
    state it. `competing_dimensions_mm` holds every dimension the source prints for the SAME
    offset when more than one is printed (e.g. (30.0, 35.0)) — recorded, never chosen between.
    """
    quantity: int
    diameter_mm: float
    chain_along_length_mm: tuple[float, ...]
    chain_along_width_mm: tuple[float, ...]
    source_drawing: str
    source_page: int | None = None
    source_note: str | None = None
    datum_origin: str | None = None
    competing_dimensions_mm: tuple[float, ...] = ()


@dataclasses.dataclass(frozen=True)
class HolePlacement:
    """The resolver's answer: either centres, or the reasons the holes cannot be placed.

    Exactly one of the two carries content — `resolved` is True and `centres` is non-empty, or
    `resolved` is False and `reasons` is non-empty. A caller must never read `centres` unless
    `resolved` is True, and must never place a hole this record did not resolve.

    `datum_independent` is True only when the detail did NOT state a datum end but the chains
    prove the end cannot matter: every hole mirrors onto another hole, so measuring from either
    end yields the same centre set. It is False when a datum was stated, and when no datum was
    stated for an ASYMMETRIC chain (that placement is refused — see `resolve_hole_placement`).
    """
    resolved: bool
    centres: tuple[tuple[float, float], ...]
    reasons: tuple[str, ...]
    datum_independent: bool = False


def _closes(chain: tuple[float, ...], total: float) -> bool:
    return bool(chain) and abs(sum(chain) - total) <= _TOLERANCE_MM


def _datum_cannot_matter(chain: tuple[float, ...], total: float) -> bool:
    """True when the chain and its mirror place the SAME hole positions.

    Read it as arithmetic, never as a datum decision: the coordinates are computed from both
    ends and compared as sorted sets. A symmetric chain — `45|90|45`, or `30|125` — maps onto
    itself, so there is no mirrored alternative to choose between. An asymmetric chain such as
    `96|140|62` does not, and its unstated datum remains a genuine ambiguity.
    """
    start = sorted(_coordinates(chain, total, DATUM_START))
    end = sorted(_coordinates(chain, total, DATUM_END))
    return start == end


def _coordinates(chain: tuple[float, ...], total: float, datum_origin: str) -> tuple[float, ...]:
    """The hole coordinates along one axis, from the chain — measured from the stated end."""
    running = 0.0
    coords = []
    for segment in chain[:-1]:                 # one fewer coordinate than chain segments
        running += segment
        coords.append(running)
    if datum_origin == DATUM_END:              # measured from the far end: mirror about the axis
        coords = [total - c for c in coords]
    return tuple(coords)


def resolve_hole_placement(
    detail: PlateHoleDetail, *, plate_along_length_mm: float, plate_along_width_mm: float,
) -> HolePlacement:
    """The hole centres the detail places, or the reasons it places none. Never a guess.

    Returns a resolved placement ONLY when the call-out is complete, no competing dimension is
    printed for an offset, both chains close on the plate's own dimensions, and the chains place
    exactly the stated number of holes. A datum end must be stated UNLESS the chains are
    symmetric, in which case the two ends place the identical pattern and there is nothing to
    decide (`HolePlacement.datum_independent` says so). Any other state returns the reasons and
    NO coordinates.
    """
    reasons: list[str] = []
    datum_stated = detail.datum_origin in DATUM_ORIGINS
    datum_independent = False

    if not isinstance(detail.quantity, int) or isinstance(detail.quantity, bool) or detail.quantity < 1:
        reasons.append(f"the call-out states no usable hole count ({detail.quantity!r}).")
    if not isinstance(detail.diameter_mm, (int, float)) or isinstance(detail.diameter_mm, bool) \
            or detail.diameter_mm <= 0:
        reasons.append(f"the call-out states no usable hole diameter ({detail.diameter_mm!r}).")

    if not datum_stated:
        datum_independent = (
            _datum_cannot_matter(detail.chain_along_length_mm, plate_along_length_mm)
            and _datum_cannot_matter(detail.chain_along_width_mm, plate_along_width_mm)
        )
        if not datum_independent:
            reasons.append("the detail does not state which end the hole chain is measured from, "
                           "so the same chain describes two mirrored patterns.")
    if detail.competing_dimensions_mm:
        shown = " and ".join(f"{value:g} mm" for value in detail.competing_dimensions_mm)
        reasons.append(f"the detail prints more than one dimension ({shown}) for the same offset, "
                       "and they are not reconciled.")
    if not _closes(detail.chain_along_length_mm, plate_along_length_mm):
        reasons.append(f"the length chain {detail.chain_along_length_mm} does not close on the "
                       f"plate's {plate_along_length_mm:g} mm length.")
    if not _closes(detail.chain_along_width_mm, plate_along_width_mm):
        reasons.append(f"the width chain {detail.chain_along_width_mm} does not close on the "
                       f"plate's {plate_along_width_mm:g} mm width.")

    if reasons:
        return HolePlacement(resolved=False, centres=(), reasons=tuple(reasons))

    # A datum-independent pattern is computed from START only because that is one of the two
    # ends that provably give the same answer — not because START was chosen.
    origin = detail.datum_origin if datum_stated else DATUM_START
    xs = _coordinates(detail.chain_along_length_mm, plate_along_length_mm, origin)
    ys = _coordinates(detail.chain_along_width_mm, plate_along_width_mm, origin)
    centres = tuple(sorted((x, y) for x in xs for y in ys))   # a stable order, never list order
    if len(centres) != detail.quantity:
        return HolePlacement(
            resolved=False, centres=(),
            reasons=(f"the chains place {len(centres)} holes but the call-out states "
                     f"{detail.quantity}.",),
        )
    return HolePlacement(resolved=True, centres=centres, reasons=(),
                         datum_independent=datum_independent)
