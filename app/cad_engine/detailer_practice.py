"""Detailer Practice Layer — assume per cited standard practice, flag, never hide.

A draughtsperson fills fields the engineer's drawings do not state from codified standard
practice, writes the assumption on the drawing and issues the drawings for the engineer's
approval.  This module is that behaviour, and nothing more:

* every assumption is produced by a named rule with a source citation;
* every assumption carries the status ``ASSUMED_STANDARD_PRACTICE`` — never ``FACT`` and never
  ``DERIVED`` — and the requirement to confirm it at engineer approval;
* a printed value always wins over an assumption;
* a field that is CONFLICTED is never defaulted;
* nothing is applied unless the caller passes a :class:`PracticeProfile` that enables the
  rule, so the default behaviour of every existing engine is unchanged.

Rule list status
----------------
Rules are proposed by SteelSpec and are to be reviewed by an experienced fabricator (Blair)
before any output produced with them is used outside SteelSpec.  ``reviewed`` records that
review; it is ``False`` until the reviewer has signed the rule off.

Design-source discipline: no rule here reads, cites or depends on any fabrication-side
document.  A rule cites a published standard or a general note on the admitted design set.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Mapping

from app.cad_engine import shop_library_store as _shop_library

__all__ = [
    "STATUS_ASSUMED",
    "CONFIRM_TEXT",
    "AssumedValue",
    "PracticeRule",
    "PracticeProfile",
    "with_shop_library",
    "RULES",
    "PILOT_PROFILE",
    "R1_R4_PROFILE",
    "STANDARD_HOLE_DIAMETER_MM",
    "nominal_bolt_diameter_mm",
    "standard_hole_diameter_mm",
    "assume_hole_diameter",
    "assume_bolt_grade",
    "R4_ASSUMED_GRADE",
    "R9_ANCHOR_HOLE_OVERSIZE_MM",
    "R1_R4_R9_PROFILE",
    "assume_anchor_hole_diameter",
    "R2_ASSUMED_WELD_SIZE_MM",
    "R3_BOLT_DESCRIPTION",
    "R1_R2_R3_R4_R9_PROFILE",
    "assume_weld_size",
    "bolt_specification_note",
]

STATUS_ASSUMED = "ASSUMED_STANDARD_PRACTICE"
CONFIRM_TEXT = "CONFIRM AT ENGINEER APPROVAL"


@dataclasses.dataclass(frozen=True)
class PracticeRule:
    rule_id: str
    title: str
    citation: str
    #: True only after the named reviewer has signed the rule off.
    reviewed: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "citation": self.citation,
            "reviewed": self.reviewed,
        }


@dataclasses.dataclass(frozen=True)
class AssumedValue:
    """One assumption, with everything a reader needs to challenge it."""

    field: str
    value: float
    unit: str
    rule_id: str
    rule_title: str
    source_citation: str
    basis: str
    status: str = STATUS_ASSUMED
    review_requirement: str = CONFIRM_TEXT

    def drawing_text(self) -> str:
        return (f"{self.field} {self.value:g} {self.unit} ASSUMED ({self.rule_id}) — "
                f"{self.review_requirement}")

    def note_text(self) -> str:
        return (f"{self.field} {self.value:g} {self.unit} — {self.rule_title}; "
                f"{self.basis}; source: {self.source_citation}; "
                f"{self.review_requirement}")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "rule_id": self.rule_id,
            "rule_title": self.rule_title,
            "source_citation": self.source_citation,
            "basis": self.basis,
            "status": self.status,
            "review_requirement": self.review_requirement,
        }


@dataclasses.dataclass(frozen=True)
class PracticeProfile:
    """The set of rules a run is allowed to apply."""

    name: str
    enabled_rules: frozenset[str]
    #: Optional stored shop-practice library and the shop it is read for.  A value the shop's
    #: named fabricator confirmed there replaces the rule's built-in default; nothing else in
    #: the library (observed or conflicted) changes any value.
    shop_library: Any = dataclasses.field(default=None, compare=False, hash=False, repr=False)
    shop: str | None = dataclasses.field(default=None, compare=False)

    def allows(self, rule_id: str) -> bool:
        return rule_id in self.enabled_rules


def with_shop_library(profile: PracticeProfile, store: Any, shop: str) -> PracticeProfile:
    """The same rules, reading ``shop``'s confirmed values from ``store``."""
    return dataclasses.replace(profile, name=f"{profile.name}+{shop}",
                               shop_library=store, shop=shop)


def _shop_confirmed(profile: PracticeProfile, kind: str, topic: str) -> dict[str, Any] | None:
    """The shop's own confirmed value as a positive number, else ``None``."""
    if profile.shop_library is None or not profile.shop:
        return None
    got = _shop_library.lookup(profile.shop_library, profile.shop, kind, topic)
    if got["status"] != _shop_library.CONFIRMED:
        return None
    try:
        number = float(got["value"])
    except (TypeError, ValueError):
        return None
    return {**got, "number": number} if number > 0 else None


def _confirmed_note(got: Mapping[str, Any], shop: str | None) -> str:
    return (f"{shop or 'shop'} practice confirmed by {got['confirmed_by']} "
            f"on {got['confirmed_on']} (shop library)")


# --------------------------------------------------------------------------------------
# R1 — standard bolt hole diameter
# --------------------------------------------------------------------------------------
R1 = PracticeRule(
    rule_id="R1",
    title="Standard bolt hole diameter",
    citation=("AS 4100 / NZS 3404 standard bolt hole table "
              "(clause to be confirmed by the reviewer)"),
)

# --------------------------------------------------------------------------------------
# R4 — bolt grade where the detail prints none
# --------------------------------------------------------------------------------------
#: The grade assumed when a bolt group prints none: high-strength 8.8, snug-tight/structural
#: as printed elsewhere on the job ("8.8/S").  Blair's answer in the review checklist
#: (9 Nov 2026): unmarked bolts are treated as 8.8.
R4_ASSUMED_GRADE = "8.8/S"

R4 = PracticeRule(
    rule_id="R4",
    title="Bolt grade where the detail prints none",
    citation=("Sarsfield S001 steelwork note 4 (high-strength bolts generally); "
              "fabricator review answer (Blair), 9 Nov 2026: unmarked bolts are treated as 8.8"),
)

# --------------------------------------------------------------------------------------
# R9 — plate hole for a chemical anchor
# --------------------------------------------------------------------------------------
#: Plate holes for chemical anchors are drilled this much over the anchor's nominal diameter.
#: Fabricator review answer (Blair, 9 Nov 2026): "Yes, by 4 mm".  This replaces the R1 standard
#: bolt hole for anchors only: an M16 anchor gets 20 mm where an M16 bolt gets 18 mm.
R9_ANCHOR_HOLE_OVERSIZE_MM = 4

R9 = PracticeRule(
    rule_id="R9",
    title="Plate hole for a chemical anchor",
    citation=("fabricator review answer (Blair), 9 Nov 2026: anchor holes are oversize by 4 mm; "
              "anchor grade and embedment remain with the engineer"),
)

# --------------------------------------------------------------------------------------
# R2 — fillet weld size where the detail prints none
# --------------------------------------------------------------------------------------
#: Sarsfield S001 STEELWORK note 4 calls for 6 mm continuous fillet welds unless noted
#: otherwise.  Blair agreed the rule in the review checklist (9 Nov 2026).
R2_ASSUMED_WELD_SIZE_MM = 6

R2 = PracticeRule(
    rule_id="R2",
    title="Fillet weld size where the detail prints none",
    citation=("Sarsfield S001 STEELWORK note 4 (6 mm continuous fillet welds unless noted; "
              "FWAR = fillet weld all round); fabricator review answer (Blair), 9 Nov 2026"),
)

# --------------------------------------------------------------------------------------
# R3 — what a bolt marked 8.8 is
# --------------------------------------------------------------------------------------
R3_BOLT_DESCRIPTION = "HS BOLTS TO AS 1252, FULLY THREADED, GALVANISED"

R3 = PracticeRule(
    rule_id="R3",
    title="Bolts marked 8.8",
    citation=("Sarsfield S001 steelwork note 4 (high-strength bolts); "
              "fabricator review answer (Blair), 9 Nov 2026"),
)

RULES: Mapping[str, PracticeRule] = {
    R1.rule_id: R1, R2.rule_id: R2, R3.rule_id: R3, R4.rule_id: R4, R9.rule_id: R9}

#: Nominal bolt diameter (mm) -> standard hole diameter (mm).  Sizes outside this table are
#: not extrapolated: no assumption is made for them.
STANDARD_HOLE_DIAMETER_MM: Mapping[int, int] = {
    12: 14, 16: 18, 20: 22, 24: 26, 30: 33, 36: 39,
}

#: The pilot profile: only R1.
PILOT_PROFILE = PracticeProfile("pilot-r1", frozenset({"R1"}))
#: R1 and R4 (Blair answered both "yes / as 8.8" in the checklist, 9 Nov 2026).
R1_R4_PROFILE = PracticeProfile("r1-r4", frozenset({"R1", "R4"}))

#: R1, R4 and R9 (Blair answered all three in the checklist, 9 Nov 2026).
R1_R4_R9_PROFILE = PracticeProfile("r1-r4-r9", frozenset({"R1", "R4", "R9"}))

#: Every rule Blair agreed on 9 Nov 2026 that has code behind it.
R1_R2_R3_R4_R9_PROFILE = PracticeProfile(
    "r1-r2-r3-r4-r9", frozenset({"R1", "R2", "R3", "R4", "R9"}))

_NOMINAL_RE = re.compile(r"^\s*M\s*(\d{1,2})(?!\d)", re.IGNORECASE)


def nominal_bolt_diameter_mm(bolt_size: Any) -> int | None:
    """Return the nominal diameter of a printed ``Mxx`` designation, else ``None``."""
    if not isinstance(bolt_size, str):
        return None
    match = _NOMINAL_RE.match(bolt_size)
    return int(match.group(1)) if match else None


def standard_hole_diameter_mm(bolt_size: Any) -> int | None:
    nominal = nominal_bolt_diameter_mm(bolt_size)
    if nominal is None:
        return None
    return STANDARD_HOLE_DIAMETER_MM.get(nominal)


def _positive_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value > 0)


_HOLE_DIAMETER_FIELDS = ("hole_diameter_mm", "hole_diameters_mm")


def assume_hole_diameter(
    *,
    bolt_size: Any,
    printed_diameter_mm: Any,
    conflicted_fields: tuple[str, ...] | list[str] = (),
    profile: PracticeProfile | None,
) -> AssumedValue | None:
    """R1: assume the standard hole diameter for a printed bolt size.

    Returns ``None`` — meaning "no assumption; the field stays unresolved" — when no profile
    enables R1, when a hole diameter is printed, when the diameter is CONFLICTED, or when the
    bolt size is missing or not in the standard table.
    """
    if profile is None or not profile.allows(R1.rule_id):
        return None
    if _positive_number(printed_diameter_mm):
        return None
    if any(field in tuple(conflicted_fields) for field in _HOLE_DIAMETER_FIELDS):
        return None
    nominal = nominal_bolt_diameter_mm(bolt_size)
    shop_value = _shop_confirmed(profile, "hole_diameter_for_bolt_mm", f"M{nominal}") \
        if nominal is not None else None
    diameter = shop_value["number"] if shop_value else standard_hole_diameter_mm(bolt_size)
    if diameter is None:
        return None
    basis = (f"standard hole for printed M{nominal} fastener; for chemical anchors "
             "confirm the plate clearance with the engineer or anchor supplier")
    citation = R1.citation
    if shop_value:
        basis = (f"hole for printed M{nominal} fastener; "
                 f"{_confirmed_note(shop_value, profile.shop)}; for chemical anchors "
                 "confirm the plate clearance with the engineer or anchor supplier")
        citation = f"{R1.citation}; {_confirmed_note(shop_value, profile.shop)}"
    return AssumedValue(
        field="HOLE DIAMETER",
        value=float(diameter),
        unit="mm",
        rule_id=R1.rule_id,
        rule_title=R1.title,
        source_citation=citation,
        basis=basis,
    )


_GRADE_FIELDS = ("grade", "bolt_grade")


def assume_bolt_grade(
    *,
    printed_grade: Any,
    conflicted_fields: tuple[str, ...] | list[str] = (),
    profile: PracticeProfile | None,
) -> AssumedValue | None:
    """R4: assume grade 8.8/S for a bolt group whose grade is not printed.

    Returns ``None`` — no assumption, the field stays unresolved — when no profile enables R4,
    when a grade is printed (a printed value, even 4.6/S, always wins), or when the grade is
    CONFLICTED (conflicts are never defaulted).
    """
    if profile is None or not profile.allows(R4.rule_id):
        return None
    if isinstance(printed_grade, str) and printed_grade.strip():
        return None
    if printed_grade not in (None, ""):
        return None
    if any(field in tuple(conflicted_fields) for field in _GRADE_FIELDS):
        return None
    return AssumedValue(
        field="BOLT GRADE",
        value=8.8,
        unit="",
        rule_id=R4.rule_id,
        rule_title=R4.title,
        source_citation=R4.citation,
        basis=f"no grade printed for this bolt group; treated as {R4_ASSUMED_GRADE}",
    )


def assume_anchor_hole_diameter(
    *,
    anchor_size: Any,
    printed_diameter_mm: Any,
    conflicted_fields: tuple[str, ...] | list[str] = (),
    profile: PracticeProfile | None,
) -> AssumedValue | None:
    """R9: assume a chemical-anchor plate hole of nominal diameter + 4 mm.

    Returns ``None`` — no assumption — when no profile enables R9, when a hole diameter is
    printed, when it is CONFLICTED, or when the anchor size is missing or not an ``Mxx``
    designation.  Only the plate hole is assumed: nothing here sets the anchor's grade,
    embedment or capacity.
    """
    if profile is None or not profile.allows(R9.rule_id):
        return None
    if _positive_number(printed_diameter_mm):
        return None
    if any(field in tuple(conflicted_fields) for field in _HOLE_DIAMETER_FIELDS):
        return None
    nominal = nominal_bolt_diameter_mm(anchor_size)
    if nominal is None:
        return None
    return AssumedValue(
        field="ANCHOR HOLE DIAMETER",
        value=float(nominal + R9_ANCHOR_HOLE_OVERSIZE_MM),
        unit="mm",
        rule_id=R9.rule_id,
        rule_title=R9.title,
        source_citation=R9.citation,
        basis=(f"printed M{nominal} chemical anchor drilled {R9_ANCHOR_HOLE_OVERSIZE_MM} mm "
               "over nominal"),
    )


_WELD_SIZE_FIELDS = ("size_mm", "weld_size_mm", "weld_size")


def assume_weld_size(
    *,
    weld_type: Any,
    printed_size_mm: Any,
    conflicted_fields: tuple[str, ...] | list[str] = (),
    profile: PracticeProfile | None,
) -> AssumedValue | None:
    """R2: assume a 6 mm continuous fillet weld where a fillet weld prints no size.

    Returns ``None`` when no profile enables R2, when a size is printed, when the size is
    CONFLICTED, or when the weld is not a fillet weld (plug, butt and unnamed types are never
    defaulted: the S001 note covers fillet welds only).
    """
    if profile is None or not profile.allows(R2.rule_id):
        return None
    if _positive_number(printed_size_mm):
        return None
    if any(field in tuple(conflicted_fields) for field in _WELD_SIZE_FIELDS):
        return None
    if not isinstance(weld_type, str) or "fillet" not in weld_type.lower():
        return None
    shop_value = _shop_confirmed(profile, "weld_size_mm", "ALL")
    size = shop_value["number"] if shop_value else float(R2_ASSUMED_WELD_SIZE_MM)
    basis = f"no size printed for this fillet weld; {size:g} mm continuous fillet applied"
    citation = R2.citation
    if shop_value:
        basis += f"; {_confirmed_note(shop_value, profile.shop)}"
        citation = f"{R2.citation}; {_confirmed_note(shop_value, profile.shop)}"
    return AssumedValue(
        field="WELD SIZE",
        value=size,
        unit="mm",
        rule_id=R2.rule_id,
        rule_title=R2.title,
        source_citation=citation,
        basis=basis,
    )


def bolt_specification_note(
    *, grade: Any, profile: PracticeProfile | None,
) -> AssumedValue | None:
    """R3: describe a bolt whose grade reads 8.8 (printed or assumed) as high-strength.

    Returns ``None`` when no profile enables R3 or the grade is not 8.8, 8.8/S or 8.8S.
    Other grades (4.6/S, HD) are never described by this rule.  The value field carries 8.8 and
    the description is in ``basis``; nothing here changes the grade itself.
    """
    if profile is None or not profile.allows(R3.rule_id):
        return None
    if not isinstance(grade, str) or re.fullmatch(r"\s*8\.8\s*(/\s*S|S)?\s*", grade) is None:
        return None
    return AssumedValue(
        field="BOLT SPECIFICATION",
        value=8.8,
        unit="",
        rule_id=R3.rule_id,
        rule_title=R3.title,
        source_citation=R3.citation,
        basis=R3_BOLT_DESCRIPTION,
    )
