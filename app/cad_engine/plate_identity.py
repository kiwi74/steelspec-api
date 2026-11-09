"""Explicit reviewed connection-plate identity and hole-pattern ownership.

WHAT THIS IS
============
The smallest vocabulary for two facts a reviewed connection record may state
explicitly:

  * `plate_mark` — the connection plate's own piece mark; the named fabricated
    part the connection's plate IS on the source drawing.
  * `hole_pattern_owner_mark` — the piece mark of the part that RECEIVES the
    connection's hole pattern. It is often the connection plate itself, but it
    need not be: a detail may show a hole pattern that belongs to another
    fabricated part.

Both are STATEMENTS a human reviewer makes from source evidence. Nothing in
this module infers either value — not from plate dimensions, not from a
section size, not from proximity or geometry, and not from an existing
plate-joint decision. A caller that has no explicit reviewed value leaves the
field missing; missing is a fact, never a default.

WHY AN AUTHORITY, AND WHAT IT REFUSES
=====================================
A component-plate detail sheet is truthful only when the record says BOTH
which plate it is and whether the holes on it belong to that plate. This module
answers that question and nothing else:

  * identity missing  -> not authorised;
  * ownership missing -> not authorised;
  * ownership naming a different part -> not authorised for THIS plate's
    component sheet (the holes belong to the other part, and drawing them on
    this plate would be a false claim).

It does not validate plate dimensions, hole geometry or structural adequacy —
those remain the existing adapters' and drawing generators' own concerns.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = [
    "ComponentPlateDrawingAuthority",
    "explicit_piece_mark",
    "component_plate_drawing_authority",
]


def explicit_piece_mark(value: Any) -> str | None:
    """`value` verbatim when it is a non-blank string, else None.

    Never trims, case-folds, infers or substitutes. A blank string is not a
    piece mark; a non-string is not a piece mark. None is the honest absence.
    """
    if isinstance(value, str) and value.strip():
        return value
    return None


@dataclass(frozen=True)
class ComponentPlateDrawingAuthority:
    """Whether a reviewed record explicitly authorises a component-plate drawing.

    `authorised` is True exactly when both marks are explicit and the hole
    pattern is recorded as belonging to the named connection plate. `reasons`
    is empty in that case and states every withheld ground otherwise. The
    values are carried verbatim (or None) so an audit can see exactly what the
    record stated; nothing here repairs or completes them.
    """

    authorized: bool
    plate_mark: str | None
    hole_pattern_owner_mark: str | None
    reasons: tuple[str, ...]


def component_plate_drawing_authority(
    *,
    plate_mark: Any,
    hole_pattern_owner_mark: Any,
) -> ComponentPlateDrawingAuthority:
    """The component-plate drawing authority for one reviewed record.

    Reads ONLY the two explicit marks. It deliberately does not accept plate
    dimensions, sections, geometry or plate-joint decisions: matching
    dimensions alone never establish identity, and a plate-joint decision says
    how a plate is joined, not which part receives a hole pattern.
    """
    plate = explicit_piece_mark(plate_mark)
    owner = explicit_piece_mark(hole_pattern_owner_mark)
    reasons: list[str] = []

    if plate is None:
        reasons.append(
            "the connection plate's piece mark is not explicitly recorded, so the record does "
            "not identify the plate a component-plate drawing would be of."
        )
    if owner is None:
        reasons.append(
            "the hole pattern's owner mark is not explicitly recorded, so the record does not "
            "state whether the connection's holes belong to this plate."
        )
    elif plate is not None and owner != plate:
        reasons.append(
            f"the hole pattern is recorded as belonging to {owner!r}, not to the connection "
            f"plate {plate!r}; a component-plate drawing of {plate!r} must not carry holes "
            "owned by another part."
        )

    return ComponentPlateDrawingAuthority(
        authorized=not reasons,
        plate_mark=plate,
        hole_pattern_owner_mark=owner,
        reasons=tuple(reasons),
    )
