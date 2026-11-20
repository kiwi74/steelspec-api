"""Member information provenance (M2.2, tasks M2-T2.2 and M2-T2.3).

Says where each member value came from, in the plan's four words, and refuses to say more than the
evidence supports:

* ``DESIGN_PRINTED``  a person could point to it on the design drawings;
* ``OBSERVED_SCALED`` measured off a plan against the grid (never a printed dimension);
* ``DERIVED_CUT``     a cut length worked out as grid length less the deduction at each end, where BOTH
                      deductions were confirmed by a named person;
* ``ASSUMED_RULE``    taken from a cited practice rule that is flagged for approval;
* ``NOT_ESTABLISHED`` nothing supports a value (or the claim made for it did not hold up).

Rules this module keeps:

* a value that is missing is NOT_ESTABLISHED, whatever provenance someone claims for it;
* ``DESIGN_PRINTED`` needs a source, ``ASSUMED_RULE`` needs a rule id and a source: without them the
  value is NOT_ESTABLISHED and the row says why;
* a cut length is DERIVED_CUT only when both ends are identified on a used basis, both end types have a
  deduction, and both deductions carry a named confirmation.  Otherwise there is no cut length here;
* nothing here is FACT, and nothing is inferred from a nearby member;
* ``observed_end_rules`` is NOT used and must not be: the plans decide, and Blair has said those shop
  observations are not rules.

It reads no drawings and changes no existing output.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.end_connection_deductions import (
    STATUS_CONFLICTED,
    STATUS_FACT,
    STATUS_SCALED,
    CutLength,
    DeductionTable,
)

__all__ = [
    "PROV_NAMED_PERSON",
    "PROV_DESIGN_PRINTED",
    "PROV_OBSERVED_SCALED",
    "PROV_DERIVED_CUT",
    "PROV_ASSUMED_RULE",
    "PROV_NOT_ESTABLISHED",
    "PROVENANCES",
    "MEMBER_FIELDS",
    "LengthProvenance",
    "PropertyProvenance",
    "grid_provenance",
    "length_provenance",
    "property_provenance",
    "property_rows",
    "length_property",
    "section_property",
]

PROV_DESIGN_PRINTED = "DESIGN_PRINTED"
PROV_OBSERVED_SCALED = "OBSERVED_SCALED"
PROV_DERIVED_CUT = "DERIVED_CUT"
PROV_ASSUMED_RULE = "ASSUMED_RULE"
PROV_NOT_ESTABLISHED = "NOT_ESTABLISHED"
#: Used only on the MARK row: a mark a named person confirmed (authority not verified).  It is not read
#: from the design, so it is not one of ``PROVENANCES`` and ``property_provenance`` does not accept it.
PROV_NAMED_PERSON = "NAMED_PERSON"
PROVENANCES = (PROV_DESIGN_PRINTED, PROV_OBSERVED_SCALED, PROV_DERIVED_CUT, PROV_ASSUMED_RULE,
               PROV_NOT_ESTABLISHED)

#: The member properties the plan lists, in sheet order.
MEMBER_FIELDS = ("MARK", "SECTION", "GRADE", "QUANTITY", "ORIENTATION", "LENGTH")


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _present(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (int, float)):
        return value == value and value not in (float("inf"), float("-inf"))
    return bool(value)


def grid_provenance(status: Any) -> str:
    """How a grid length was obtained, from its status.  Anything unrecognised is NOT_ESTABLISHED."""
    if status == STATUS_FACT:
        return PROV_DESIGN_PRINTED
    if status == STATUS_SCALED:
        return PROV_OBSERVED_SCALED
    return PROV_NOT_ESTABLISHED


@dataclasses.dataclass(frozen=True)
class LengthProvenance:
    """The grid length, the cut length and where each came from."""

    grid_length_mm: float | None
    grid_provenance: str
    cut_length_mm: float | None
    cut_provenance: str
    arithmetic: str
    confirmed_by: tuple[str, ...]
    blockers: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def length_provenance(cut: CutLength, grid_status: Any, table: DeductionTable | None) -> LengthProvenance:
    """Provenance for a run's lengths.

    The cut length is reported only as DERIVED_CUT when ``table`` holds a named confirmation for the
    deduction at BOTH ends.  A cut length that was worked out from unconfirmed deductions is withheld
    here and the reason is stated, so a reader never sees a derived length that nobody has confirmed.
    """
    grid = cut.grid_length_mm if grid_provenance(grid_status) != PROV_NOT_ESTABLISHED else None
    grid_prov = grid_provenance(grid_status) if grid is not None else PROV_NOT_ESTABLISHED
    blockers: list[str] = []
    if cut.status == STATUS_CONFLICTED:
        return LengthProvenance(grid, grid_prov, None, PROV_NOT_ESTABLISHED, cut.arithmetic, (),
                                (cut.reason or "END DEDUCTIONS CONFLICT",))
    if cut.length_mm is None:
        blockers.append(cut.reason or "CUT LENGTH NOT ESTABLISHED")
        return LengthProvenance(grid, grid_prov, None, PROV_NOT_ESTABLISHED, "", (), tuple(blockers))
    entries = []
    for end_type in (cut.start_type, cut.end_type):
        entry = table.get(end_type) if table is not None else None
        entries.append(entry)
    waiting = [t for t, e in zip((cut.start_type, cut.end_type), entries) if e is None or not e.confirmed]
    if waiting:
        names = " AND ".join(dict.fromkeys(waiting))
        blockers.append(f"DEDUCTION FOR {names} NOT CONFIRMED BY A NAMED PERSON")
        return LengthProvenance(grid, grid_prov, None, PROV_NOT_ESTABLISHED, "", (), tuple(blockers))
    who = tuple(dict.fromkeys(f"{e.confirmed_by}, {e.confirmed_on}" for e in entries if e is not None))
    return LengthProvenance(grid, grid_prov, cut.length_mm, PROV_DERIVED_CUT, cut.arithmetic, who, ())


@dataclasses.dataclass(frozen=True)
class PropertyProvenance:
    """One member property with the provenance that survived checking."""

    field: str
    value: str
    provenance: str
    source: str
    flag: str = ""

    def as_row(self) -> tuple[str, str, str, str]:
        return (self.field, self.value, self.provenance, self.flag or self.source)


def property_provenance(
    field: str, value: Any, provenance: Any = None, *, source: Any = None, rule_id: Any = None,
) -> PropertyProvenance:
    """One property row.  A claim that does not hold up becomes NOT_ESTABLISHED with the reason."""
    if not _present(value):
        return PropertyProvenance(field, "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "", "")
    shown = f"{value:g}" if isinstance(value, float) else str(value)
    if provenance not in PROVENANCES or provenance == PROV_NOT_ESTABLISHED:
        reason = ("NO PROVENANCE GIVEN" if provenance in (None, PROV_NOT_ESTABLISHED)
                  else f"UNRECOGNISED PROVENANCE {provenance!r}")
        return PropertyProvenance(field, "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "",
                                  f"VALUE {shown} NOT USED: {reason}")
    src = _text(source)
    if provenance == PROV_ASSUMED_RULE:
        if not _text(rule_id) or not src:
            return PropertyProvenance(field, "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "",
                                      f"VALUE {shown} NOT USED: AN ASSUMPTION NEEDS A RULE AND A SOURCE")
        return PropertyProvenance(field, shown, PROV_ASSUMED_RULE, src,
                                  f"ASSUMED ({_text(rule_id)}): {src}; CONFIRM AT ENGINEER APPROVAL")
    if not src:
        return PropertyProvenance(field, "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "",
                                  f"VALUE {shown} NOT USED: NO SOURCE GIVEN")
    if provenance == PROV_DERIVED_CUT and field != "LENGTH":
        return PropertyProvenance(field, "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "",
                                  f"VALUE {shown} NOT USED: DERIVED_CUT APPLIES ONLY TO LENGTH")
    return PropertyProvenance(field, shown, provenance, src)


def section_property(printed: Any, resolution: Any = None, *, source: Any = None) -> PropertyProvenance:
    """The section row.  A designation read under R11 is an assumption, flagged; otherwise printed."""
    if resolution is not None and getattr(resolution, "is_assumption", False):
        value = f"{resolution.printed} read as {resolution.resolved}"
        return property_provenance("SECTION", value, PROV_ASSUMED_RULE,
                                   source=getattr(resolution, "source_citation", None),
                                   rule_id=getattr(resolution, "rule_id", None))
    return property_provenance("SECTION", printed, PROV_DESIGN_PRINTED if _present(printed) else None,
                               source=source)


def length_property(length: LengthProvenance) -> PropertyProvenance:
    """The length row: the cut length if derived on confirmed deductions, else the scaled grid length."""
    if length.cut_provenance == PROV_DERIVED_CUT and length.cut_length_mm is not None:
        return PropertyProvenance(
            "LENGTH", f"~{length.cut_length_mm:g} mm CUT", PROV_DERIVED_CUT,
            length.arithmetic, f"{length.arithmetic}; CONFIRMED: {'; '.join(length.confirmed_by)}")
    if length.grid_length_mm is not None and length.grid_provenance != PROV_NOT_ESTABLISHED:
        prefix = "~" if length.grid_provenance == PROV_OBSERVED_SCALED else ""
        note = "SCALED FROM THE PLAN, NOT PRINTED" if length.grid_provenance == PROV_OBSERVED_SCALED else "PRINTED"
        blockers = "; ".join(length.blockers)
        return PropertyProvenance(
            "LENGTH", f"{prefix}{length.grid_length_mm:g} mm GRID (NO CUT LENGTH)", length.grid_provenance,
            note, f"{note}. CUT LENGTH: {blockers or 'NOT ESTABLISHED'}")
    return PropertyProvenance("LENGTH", "NOT ESTABLISHED", PROV_NOT_ESTABLISHED, "",
                              "; ".join(length.blockers))


def property_rows(properties: Sequence[PropertyProvenance]) -> list[tuple[str, str, str, str]]:
    """Rows for a provenance table: PROPERTY, VALUE, PROVENANCE, SOURCE / FLAG."""
    order = {name: i for i, name in enumerate(MEMBER_FIELDS)}
    return [p.as_row() for p in sorted(properties, key=lambda p: order.get(p.field, len(order)))]


def run_properties(
    *, section: Any, resolution: Any, length: LengthProvenance, mark_status_text: str,
    grade: Any = None, quantity: Any = None, orientation: Any = None, source: Any = None,
    grade_provenance: Any = None, quantity_provenance: Any = None, orientation_provenance: Any = None,
    grade_source: Any = None, quantity_source: Any = None, orientation_source: Any = None,
) -> list[PropertyProvenance]:
    """The six property rows for one member.

    Grade, quantity and orientation are NOT_ESTABLISHED unless the caller supplies both a value and a
    provenance with a source.  Nothing is filled from a nearby member.
    """
    mark_row = _mark_row(mark_status_text)
    return [
        mark_row,
        section_property(section, resolution, source=source),
        property_provenance("GRADE", grade, grade_provenance, source=grade_source),
        property_provenance("QUANTITY", quantity, quantity_provenance, source=quantity_source),
        property_provenance("ORIENTATION", orientation, orientation_provenance, source=orientation_source),
        length_property(length),
    ]


def _mark_row(text: str) -> PropertyProvenance:
    """The mark row.  A confirmed mark is a named person's, so it is never shown as DESIGN_PRINTED."""
    if "NOT ASSIGNED" in text or not text.strip():
        return PropertyProvenance("MARK", "NOT ASSIGNED", PROV_NOT_ESTABLISHED, "", "")
    return PropertyProvenance("MARK", text.replace("FABRICATION MARK ", "", 1), PROV_NAMED_PERSON,
                              "", "CONFIRMED BY A NAMED PERSON (AUTHORITY NOT VERIFIED); NOT READ FROM THE DESIGN")


__all__.append("run_properties")
