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

SOURCE-STATED SHEET MATERIAL LIST (Milestone 1)
===============================================
`SourceMaterialList` is a SEPARATE representation of what the DRAUGHTSMAN'S sheet states about
itself: the shop material list rows as the source prints them, including the source's own area
and line weight, the drawing/page they were read from, and the source document's SHA-256.

IT IS NOT THE CATALOGUE LIST. A catalogue-derived `MaterialListRow` computes a weight from the
section catalogue's kg/m. A `SourceMaterialListRow` carries the source's own weight verbatim.
The two are NEVER substituted for one another: the renderer prints them in separate columns with
separate provenance labels. A catalogue match is shown only where it exists; a missing match is
"NOT STATED", never a borrowed number. The source's own stated totals are preserved even when the
rounded row weights do not sum exactly to them — the difference is recorded, not smoothed away.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from typing import Any

from app.cad_engine.source_address import (
    ADDRESS_DRAWING_ID,
    ADDRESS_PAGE_NUMBER,
    MATCH_PLAIN,
    MATCH_STRIP,
    MISSING_RECORDED_SKIPS,
    AddressRule,
    address_reasons,
)

__all__ = [
    "UNIT_WEIGHT_KEY",
    "LIVE_UNIT_WEIGHT_KEY",
    "SOURCE_DOCUMENT_PROVENANCE",
    "CATALOGUE_PROVENANCE",
    "SOURCE_TOTAL_ROUNDING_TOLERANCE_KG",
    "SOURCE_TOTAL_ROUNDING_TOLERANCE_AREA_M2",
    "MaterialListRow",
    "CatalogueWeight",
    "SourceMaterialListRow",
    "SourceMaterialList",
    "unit_weight_kg_per_m",
    "total_weight_kg",
    "material_list_row",
    "build_source_material_list",
    "validate_source_material_list",
    "source_material_list_binding_reasons",
    "format_unit_weight",
    "format_total_weight",
    "format_area_m2",
    "format_source_weight",
    "format_catalogue_weight",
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


# ======================================================================================
# SOURCE-STATED SHEET MATERIAL LIST — the draughtsman's own rows.
# ======================================================================================

#: The provenance labels the renderer prints. They are deliberately different strings so a
#: reader can never confuse the source's weight with the catalogue's comparison value.
SOURCE_DOCUMENT_PROVENANCE = "SOURCE DRAWING"
CATALOGUE_PROVENANCE = "SECTION CATALOGUE"

#: The source's stated totals are printed to one decimal (area: two). Its rounded rows need not
#: sum to the stated total exactly; a difference inside these bounds is a ROUNDING note, never a
#: silent correction. A larger difference is a contradiction and is refused.
SOURCE_TOTAL_ROUNDING_TOLERANCE_KG = 0.1
SOURCE_TOTAL_ROUNDING_TOLERANCE_AREA_M2 = 0.005

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string (got {value!r}).")
    return value.strip()


def _positive_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or number <= 0:
        raise ValueError(f"{name} must be positive and finite (got {value!r}).")
    return number


def _whole_quantity(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1 (got {value!r}).")
    return value


@dataclasses.dataclass(frozen=True)
class CatalogueWeight:
    """The section catalogue's comparison value for one source row.

    This is a COMPARISON, never a substitute. `unit_weight_kg_per_m` is the catalogue row's own
    `weight_per_metre`; `total_weight_kg` is that unit weight × length × quantity. The renderer
    prints it in its own column and labels it as the catalogue's, beside the source's weight.
    """
    unit_weight_kg_per_m: float
    total_weight_kg: float
    section_resolution: str
    catalogue_version: str | None = None
    provenance: str = CATALOGUE_PROVENANCE

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "unit_weight_kg_per_m",
            _positive_number(self.unit_weight_kg_per_m, "catalogue unit_weight_kg_per_m"))
        object.__setattr__(
            self, "total_weight_kg",
            _positive_number(self.total_weight_kg, "catalogue total_weight_kg"))
        object.__setattr__(
            self, "section_resolution", _text(self.section_resolution, "section_resolution"))
        if self.catalogue_version is not None:
            object.__setattr__(
                self, "catalogue_version", _text(self.catalogue_version, "catalogue_version"))
        if self.provenance != CATALOGUE_PROVENANCE:
            raise ValueError(
                f"a catalogue comparison must carry provenance {CATALOGUE_PROVENANCE!r} "
                f"(got {self.provenance!r}); it is never presented as a source value.")


@dataclasses.dataclass(frozen=True)
class SourceMaterialListRow:
    """One row EXACTLY as the draughtsman's sheet states it, with its own citation.

    `source_weight_kg` is the sheet's own line weight. It is never replaced by a catalogue
    calculation. `catalogue` is an optional comparison value printed beside it.

    `area_m2` is `None` when the source sheet does NOT state a surface area (some material
    lists print only MARK/DESCRIPTION/GRADE/LENGTH/QTY/WEIGHT). `None` is the explicit absence,
    not zero and not an invitation to estimate; a present value must still be positive.
    """
    mark: str
    section: str
    grade: str
    length_mm: float
    quantity: int
    area_m2: float | None
    source_weight_kg: float
    source_citation: str
    source_document_sha256: str
    catalogue: CatalogueWeight | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mark", _text(self.mark, "mark"))
        object.__setattr__(self, "section", _text(self.section, "section"))
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        object.__setattr__(
            self, "length_mm", _positive_number(self.length_mm, "length_mm"))
        object.__setattr__(
            self, "quantity", _whole_quantity(self.quantity, "quantity"))
        if self.area_m2 is not None:
            object.__setattr__(self, "area_m2", _positive_number(self.area_m2, "area_m2"))
        object.__setattr__(
            self, "source_weight_kg",
            _positive_number(self.source_weight_kg, "source_weight_kg"))
        object.__setattr__(
            self, "source_citation", _text(self.source_citation, "source_citation"))
        digest = _text(self.source_document_sha256, "source_document_sha256").lower()
        if not _SHA256.match(digest):
            raise ValueError(
                "source_document_sha256 must be a 64-character lowercase SHA-256 hex digest "
                f"(got {self.source_document_sha256!r}); a source row without its document "
                "identity is not recordable.")
        object.__setattr__(self, "source_document_sha256", digest)
        if self.catalogue is not None and not isinstance(self.catalogue, CatalogueWeight):
            raise ValueError(
                f"catalogue must be a CatalogueWeight or None (got {type(self.catalogue).__name__}).")


@dataclasses.dataclass(frozen=True)
class SourceMaterialList:
    """The sheet's source-stated shop material list, with its own totals and identity.

    `rows` are the source's rows in the sheet's own order. `stated_total_*` are the sheet's
    printed totals, preserved verbatim; the `total_*` properties are the rounded row sums. When
    the two differ by a rounding amount, `rounding_note` states both — neither is changed.
    """
    rows: tuple[SourceMaterialListRow, ...]
    source_citation: str
    source_document_sha256: str
    source_drawing_id: str | None = None
    source_page: int | None = None
    stated_total_area_m2: float | None = None
    stated_total_weight_kg: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rows", tuple(self.rows))
        object.__setattr__(
            self, "source_citation", _text(self.source_citation, "source_citation"))
        digest = _text(self.source_document_sha256, "source_document_sha256").lower()
        if not _SHA256.match(digest):
            raise ValueError(
                "source_document_sha256 must be a 64-character lowercase SHA-256 hex digest "
                f"(got {self.source_document_sha256!r}).")
        object.__setattr__(self, "source_document_sha256", digest)
        if self.source_drawing_id is not None:
            object.__setattr__(
                self, "source_drawing_id",
                _text(self.source_drawing_id, "source_drawing_id"))
        if self.source_page is not None:
            object.__setattr__(
                self, "source_page", _whole_quantity(self.source_page, "source_page"))
        if self.stated_total_area_m2 is not None:
            object.__setattr__(
                self, "stated_total_area_m2",
                _positive_number(self.stated_total_area_m2, "stated_total_area_m2"))
        if self.stated_total_weight_kg is not None:
            object.__setattr__(
                self, "stated_total_weight_kg",
                _positive_number(self.stated_total_weight_kg, "stated_total_weight_kg"))
        validate_source_material_list(self)

    @property
    def total_area_m2(self) -> float | None:
        """The rounded row sum of the source areas (a DERIVED value, not the stated total).

        `None` when ANY row's source area is unstated: a partial sum would silently imply an
        area the sheet does not support. The individual rows still print their own NOT STATED.
        """
        areas = [row.area_m2 for row in self.rows]
        if any(area is None for area in areas):
            return None
        return round(sum(area for area in areas if area is not None), 2)

    @property
    def total_weight_kg(self) -> float:
        """The rounded row sum of the source weights (a DERIVED value, not the stated total)."""
        return round(sum(row.source_weight_kg for row in self.rows), 1)

    @property
    def total_area_rounding_difference_m2(self) -> float | None:
        total_area = self.total_area_m2
        if self.stated_total_area_m2 is None or total_area is None:
            return None
        return round(total_area - self.stated_total_area_m2, 2)

    @property
    def total_weight_rounding_difference_kg(self) -> float | None:
        if self.stated_total_weight_kg is None:
            return None
        return round(self.total_weight_kg - self.stated_total_weight_kg, 1)

    @property
    def rounding_note(self) -> str | None:
        """The documented difference between the rounded row sums and the source's totals."""
        parts: list[str] = []
        area_difference = self.total_area_rounding_difference_m2
        weight_difference = self.total_weight_rounding_difference_kg
        total_area = self.total_area_m2
        if area_difference not in (None, 0.0) and total_area is not None \
                and self.stated_total_area_m2 is not None:
            parts.append(
                f"round-sum area {total_area:.2f} m² vs source total "
                f"{self.stated_total_area_m2:.2f} m² ({area_difference:+.2f} m²)")
        if weight_difference not in (None, 0.0):
            parts.append(
                f"round-sum weight {self.total_weight_kg:.1f} kg vs source total "
                f"{self.stated_total_weight_kg:.1f} kg ({weight_difference:+.1f} kg)")
        if not parts:
            return None
        return ("ROUNDING NOTE: " + "; ".join(parts)
                + ". The source totals are printed verbatim; no row was changed.")


def validate_source_material_list(source_list: SourceMaterialList) -> None:
    """Refuse a source material list that does not hold together.

    Checked here, once, for every consumer:
      * at least one row;
      * every row carries the SAME source document digest as the list;
      * no mark appears twice (case-insensitively) — a duplicate, even an identical one, is a
        contradiction this layer cannot choose between;
      * every row is a `SourceMaterialListRow` (the source shape, not the catalogue shape);
      * stated totals agree with the rounded row sums within the documented rounding tolerance.
        An UNSTATED area (row or stated total) is not compared and is never invented; the
        weight total is still checked exactly as before.
    """
    if not isinstance(source_list, SourceMaterialList):
        raise TypeError(
            f"source_list must be a SourceMaterialList (got {type(source_list).__name__}).")
    if not source_list.rows:
        raise ValueError("a source material list must contain at least one row.")
    seen: dict[str, SourceMaterialListRow] = {}
    for row in source_list.rows:
        if not isinstance(row, SourceMaterialListRow):
            raise ValueError(
                "every row of a source material list must be a SourceMaterialListRow "
                f"(got {type(row).__name__}); catalogue rows are never source rows.")
        if row.source_document_sha256 != source_list.source_document_sha256:
            raise ValueError(
                f"row {row.mark!r} cites source {row.source_document_sha256}, but the list "
                f"cites {source_list.source_document_sha256}; a list cannot mix documents.")
        key = row.mark.strip().upper()
        if key in seen:
            raise ValueError(
                f"the source material list contains mark {row.mark!r} more than once "
                f"(also {seen[key].mark!r}); a duplicate row is a contradiction, never "
                "silently merged or chosen between.")
        seen[key] = row
    area_difference = source_list.total_area_rounding_difference_m2
    if area_difference is not None and \
            abs(area_difference) > SOURCE_TOTAL_ROUNDING_TOLERANCE_AREA_M2:
        raise ValueError(
            f"the source's stated area total ({source_list.stated_total_area_m2:.2f} m²) "
            f"differs from the rounded row sum ({source_list.total_area_m2:.2f} m²) by "
            f"{area_difference:+.2f} m², beyond the rounding tolerance "
            f"{SOURCE_TOTAL_ROUNDING_TOLERANCE_AREA_M2:.2f}; the list is refused.")
    weight_difference = source_list.total_weight_rounding_difference_kg
    if weight_difference is not None and \
            abs(weight_difference) > SOURCE_TOTAL_ROUNDING_TOLERANCE_KG:
        raise ValueError(
            f"the source's stated weight total ({source_list.stated_total_weight_kg:.1f} kg) "
            f"differs from the rounded row sum ({source_list.total_weight_kg:.1f} kg) by "
            f"{weight_difference:+.1f} kg, beyond the rounding tolerance "
            f"{SOURCE_TOTAL_ROUNDING_TOLERANCE_KG:.1f}; the list is refused.")


def build_source_material_list(
    rows,
    *,
    source_citation: str,
    source_document_sha256: str,
    source_drawing_id: str | None = None,
    source_page: int | None = None,
    stated_total_area_m2: float | None = None,
    stated_total_weight_kg: float | None = None,
) -> SourceMaterialList:
    """The validated source list. A refusal is a ValueError from the constructors/validator."""
    return SourceMaterialList(
        rows=tuple(rows), source_citation=source_citation,
        source_document_sha256=source_document_sha256,
        source_drawing_id=source_drawing_id, source_page=source_page,
        stated_total_area_m2=stated_total_area_m2,
        stated_total_weight_kg=stated_total_weight_kg,
    )


#: The shared fail-open address rule this list has always used (see the weld requirement).
_ADDRESS_RULES = (
    AddressRule(ADDRESS_PAGE_NUMBER, ADDRESS_PAGE_NUMBER, MATCH_PLAIN,
                MISSING_RECORDED_SKIPS),
    AddressRule(ADDRESS_DRAWING_ID, ADDRESS_DRAWING_ID, MATCH_STRIP,
                MISSING_RECORDED_SKIPS),
)


def source_material_list_binding_reasons(
    source_list: SourceMaterialList,
    *,
    source_drawing_id: str | None,
    source_page: int | None,
) -> tuple[str, ...]:
    """Why a source list does not bind to a connection's own recorded source address.

    A source list names the sheet it was read from. It is only relevant to a connection whose
    own recorded source address agrees: a list read from another drawing or page is a statement
    about a DIFFERENT sheet and is REFUSED rather than printed on this one. When the connection
    records no drawing id or page, there is nothing to compare and no mismatch is claimed — the
    list's own named source still stands.

    Binding only: it does not validate the list's shape (that is
    `validate_source_material_list`) and says nothing about the values.
    """
    validate_source_material_list(source_list)
    # The SAME fail-open address rule the reviewed weld requirement uses: compare a term only
    # when both sides state it. The list's rows and values are not checked here.
    mismatches = address_reasons(
        {
            ADDRESS_DRAWING_ID: source_list.source_drawing_id,
            ADDRESS_PAGE_NUMBER: source_list.source_page,
        },
        {
            ADDRESS_DRAWING_ID: source_drawing_id,
            ADDRESS_PAGE_NUMBER: source_page,
        },
        _ADDRESS_RULES,
    )
    reasons: list[str] = []
    if ADDRESS_PAGE_NUMBER in mismatches:
        reasons.append(
            f"the source material list cites page {source_list.source_page}, but this "
            f"connection's recorded source page is {source_page}.")
    if ADDRESS_DRAWING_ID in mismatches:
        reasons.append(
            f"the source material list cites drawing {source_list.source_drawing_id!r}, but "
            f"this connection's recorded source drawing is {source_drawing_id!r}.")
    return tuple(reasons)


def format_area_m2(area: float | None) -> str:
    """The source's area as printed: two decimals, or a stated absence."""
    return "NOT STATED" if area is None else f"{area:.2f}"


def format_source_weight(kg: float | None) -> str:
    """The source's own line weight: one decimal, or a stated absence."""
    return "NOT STATED" if kg is None else f"{kg:.1f}"


def format_catalogue_weight(kg: float | None) -> str:
    """The catalogue comparison weight: one decimal, or a stated absence."""
    return "NOT STATED" if kg is None else f"{kg:.1f}"


def format_unit_weight(kg_per_m: float | None) -> str:
    """The unit weight as printed: 1 decimal place, or a stated absence."""
    return "NOT STATED" if kg_per_m is None else f"{kg_per_m:.1f}"


def format_total_weight(kg: float | None) -> str:
    """The total as printed: 1 decimal place (the source's own convention), or a stated absence."""
    return "NOT STATED" if kg is None else f"{kg:.1f}"
