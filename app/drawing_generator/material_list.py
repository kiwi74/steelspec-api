"""THE SHOP MATERIAL LIST: a readable summary of the members a fabrication sheet draws.

WHAT THIS IS
============
One row per member of a sheet — its mark, section, grade, length, quantity, the section
catalogue's UNIT WEIGHT and the TOTAL WEIGHT those imply. It is pure: it reads no database,
builds no geometry, draws nothing and calls no catalogue itself — the CALLER supplies the
already-matched catalogue row (the same `section_properties` a `ValidatedSteelMember` carries),
and the PDF builder renders the rows.

UNIT WEIGHT IS kg/m, FROM THE ROW'S OWN `weight_per_metre`, AND FROM NOWHERE ELSE.
`live_catalogue_weight_per_metre` is recorded EVIDENCE and is NEVER substituted, averaged or
borrowed. When the row carries no usable unit weight the total is `None` and the sheet prints
"NOT STATED" — a weight is not invented. A unit weight that is PRESENT but not a positive, finite
number is a MALFORMED row and is REFUSED, so a bad catalogue value can never reach a drawing as a
plausible-looking weight.

WHAT IT IS NOT. A material list SUMMARISES what the sheet already draws; it is NOT proof that the
underlying engineering design is correct, and it makes NO approval or issue-status claim.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

__all__ = [
    "UNIT_WEIGHT_KEY",
    "LIVE_UNIT_WEIGHT_KEY",
    "MaterialListRow",
    "unit_weight_kg_per_m",
    "total_weight_kg",
    "material_list_row",
    "format_unit_weight",
    "format_total_weight",
]

#: The section catalogue's own unit-weight column, in kilograms per metre.
UNIT_WEIGHT_KEY = "weight_per_metre"
#: Recorded EVIDENCE of a live catalogue weight. Read for nothing here — never a substitute.
LIVE_UNIT_WEIGHT_KEY = "live_catalogue_weight_per_metre"


@dataclasses.dataclass(frozen=True)
class MaterialListRow:
    """One member's row: what the sheet draws, and the weight the catalogue implies for it.

    `unit_weight_kg_per_m` and `total_weight_kg` are None together when no usable unit weight was
    available; the sheet then states NOT STATED rather than a number it could not source.
    """
    mark: str
    section: str
    grade: str
    length_mm: float
    quantity: int
    unit_weight_kg_per_m: float | None
    total_weight_kg: float | None


def unit_weight_kg_per_m(section_properties: Any) -> float | None:
    """The row's own `weight_per_metre` (kg/m) when it is a usable number, else None.

    None for no row, a missing key, or an explicit None. A value that is present but not a
    positive, finite real number is REFUSED — it is a malformed catalogue row, not an absence.
    """
    if section_properties is None:
        return None
    if not isinstance(section_properties, Mapping):
        raise ValueError(f"section_properties must be a mapping or None (got {type(section_properties).__name__}).")
    if UNIT_WEIGHT_KEY not in section_properties:
        return None
    value = section_properties[UNIT_WEIGHT_KEY]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"the catalogue's {UNIT_WEIGHT_KEY} is not a number ({value!r}); a unit weight that "
            "is not a number is refused, never rendered.")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or number <= 0:
        raise ValueError(
            f"the catalogue's {UNIT_WEIGHT_KEY} is not a positive finite number ({value!r}); a "
            "malformed unit weight is refused, never rendered as a plausible one.")
    return number


def total_weight_kg(unit_weight_kg_per_m: float, length_mm: float, quantity: int) -> float:
    """`unit weight (kg/m) × length (mm → m) × quantity` — the ONLY weight arithmetic used."""
    return unit_weight_kg_per_m * (float(length_mm) / 1000.0) * quantity


def material_list_row(
    *,
    mark: Any,
    section: Any,
    grade: Any,
    length_mm: Any,
    quantity: Any,
    section_properties: Any,
) -> MaterialListRow:
    """One material-list row, or a refusal. Weight is computed only from a usable unit weight."""
    if not isinstance(mark, str) or not mark.strip():
        raise ValueError(f"mark must be a non-empty string (got {mark!r}).")
    if not isinstance(section, str) or not section.strip():
        raise ValueError(f"section must be a non-empty string (got {section!r}).")
    if isinstance(length_mm, bool) or not isinstance(length_mm, (int, float)):
        raise ValueError(f"length_mm must be a number (got {length_mm!r}).")
    length = float(length_mm)
    if length != length or length in (float("inf"), float("-inf")) or length <= 0:
        raise ValueError(f"length_mm must be positive and finite (got {length_mm!r}).")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValueError(f"quantity must be a whole number of at least 1 (got {quantity!r}).")

    unit = unit_weight_kg_per_m(section_properties)
    total = total_weight_kg(unit, length, quantity) if unit is not None else None
    grade_text = grade if isinstance(grade, str) and grade.strip() else "NOT SPECIFIED"
    return MaterialListRow(mark=mark, section=section, grade=grade_text, length_mm=length,
                           quantity=quantity, unit_weight_kg_per_m=unit, total_weight_kg=total)


def format_unit_weight(kg_per_m: float | None) -> str:
    """The unit weight as printed: 1 decimal place, or a stated absence."""
    return "NOT STATED" if kg_per_m is None else f"{kg_per_m:.1f}"


def format_total_weight(kg: float | None) -> str:
    """The total as printed: 1 decimal place (the source's own convention), or a stated absence."""
    return "NOT STATED" if kg is None else f"{kg:.1f}"
