"""Plan names, plate codes and individual numbering (Blair's 16 Nov 2026 answers).

Three rules, all answered by Blair Ashton (relayed by Chad Sunde, 16 Nov 2026) on the Victoria
(C1152, 49 Victoria Ave) review:

* NAMING.  Every member is referred to by the name printed on the engineer's or architect's
  plan (B24, RB2), never by a shop mark (M040), a drawing number (GA3000) or a plate mark (P018).
* R7 PLATE CODES.  A plate is coded for the beam it belongs to: ``p001rb15`` is plate 1 for roof
  beam 15.
* R8 REPEATS.  Repeated members are numbered individually.  There is no "4 off" line: each
  member has its own plan name and its own row.

WHAT THIS MODULE DOES NOT DO
============================
* It does not infer a plan name.  A name is accepted only if it is exactly a recognised prefix
  followed by a number.  Anything else (a shop mark, a drawing number, an unknown prefix) comes
  back as not-a-plan-name and is reported, never repaired.
* It does not decide which beam a plate belongs to.  The caller states the owning beam.
* It is wired into the draft member schedule only (``name_schedule_rows``, used by
  ``shop_member_schedule.render_member_schedule`` when a row carries ``plan_name`` or ``plate_keys``).
  It is not wired into the package builder, the run-sheet builder or any other renderer.

CONFIRMED AND STILL OPEN
========================
* Plate numbers count per beam, starting at 001 (p001rb15, p002rb15, p001rb16 ...), in the
  order the caller supplies the plates.  Blair confirmed "per beam" on 17 Nov 2026.
* Still open: where a plate sits on a connection between two beams, whether the code carries the
  supported beam's name or the supporting beam's.  The caller states the owning beam until Blair
  says.
* Only the prefixes B and RB have been seen (Victoria A-12 and A-16).  Other prefixes (columns,
  lintels, and so on) must be added deliberately through ``extra_prefixes`` once a plan shows one.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "PLAN_PREFIXES", "PLATE_NUMBERING_ASSUMPTION", "RULE_SOURCE",
    "PlanName", "parse_plan_name", "plate_code", "parse_plate_code", "assign_plate_codes",
    "IndividualMembers", "number_individually", "ScheduleNaming", "name_schedule_rows",
    "NO_PLAN_NAME", "OWNER_OPEN",
]

NO_PLAN_NAME = "NOT ESTABLISHED"
OWNER_OPEN = "OWNER OPEN (Q3)"

#: Prefixes seen on Victoria's engineer setouts.  Anything else is not accepted until added.
PLAN_PREFIXES: frozenset[str] = frozenset({"B", "RB"})

RULE_SOURCE = ("Blair Ashton, SteelSpec checklist Part F replies relayed by Chad Sunde, "
               "16 Nov 2026 (project doc steelspec-blair-answers-victoria-2026-11-16)")

PLATE_NUMBERING_ASSUMPTION = (
    "Plate numbers count per beam from 001 in the order supplied (p001rb15, p002rb15, p001rb16). "
    "CONFIRMED by Blair Ashton, 17 Nov 2026 (relayed by Chad Sunde). Which beam owns a plate on a "
    "two-beam connection is NOT yet answered."
)

_NAME = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,3})$")
_CODE = re.compile(r"^p([0-9]{3})([a-z]{1,3})([1-9][0-9]{0,3})$")


@dataclass(frozen=True)
class PlanName:
    """A member's name as printed on the plan.  ``display`` is upper case (RB15)."""

    prefix: str
    number: int

    @property
    def display(self) -> str:
        return f"{self.prefix}{self.number}"

    @property
    def code(self) -> str:
        """Lower-case form used inside plate codes (rb15)."""
        return f"{self.prefix.lower()}{self.number}"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.display


def parse_plan_name(text: Any, *, extra_prefixes: Iterable[str] = ()) -> PlanName | None:
    """The plan name in ``text``, or None.

    Accepts only a whole string that is a recognised prefix then a number with no leading
    zero, case-insensitively and ignoring surrounding spaces.  A shop mark (M040), a drawing
    number (GA3000), a plate mark (P018) or an unknown prefix returns None: those are never
    plan names, and no attempt is made to turn them into one.
    """
    if not isinstance(text, str):
        return None
    match = _NAME.match(text.strip())
    if not match:
        return None
    prefix = match.group(1).upper()
    allowed = PLAN_PREFIXES | {p.upper() for p in extra_prefixes}
    if prefix not in allowed:
        return None
    return PlanName(prefix=prefix, number=int(match.group(2)))


def _as_plan_name(beam: Any, extra_prefixes: Iterable[str]) -> PlanName:
    if isinstance(beam, PlanName):
        return beam
    parsed = parse_plan_name(beam, extra_prefixes=extra_prefixes)
    if parsed is None:
        raise ValueError(
            f"{beam!r} is not a plan name (recognised prefixes {sorted(PLAN_PREFIXES)}); "
            "plates are coded for a beam's plan name, never a shop mark.")
    return parsed


def plate_code(plate_number: int, beam: Any, *, extra_prefixes: Iterable[str] = ()) -> str:
    """``p001rb15`` for plate 1 of RB15.  Raises ValueError rather than guessing."""
    if isinstance(plate_number, bool) or not isinstance(plate_number, int):
        raise ValueError(f"plate number must be an int, got {plate_number!r}")
    if not 1 <= plate_number <= 999:
        raise ValueError(f"plate number must be 1 to 999, got {plate_number}")
    name = _as_plan_name(beam, extra_prefixes)
    return f"p{plate_number:03d}{name.code}"


def parse_plate_code(code: Any, *, extra_prefixes: Iterable[str] = ()) -> tuple[int, PlanName] | None:
    """(plate number, beam) from ``p001rb15``, or None when it is not a plate code."""
    if not isinstance(code, str):
        return None
    match = _CODE.match(code)
    if not match or int(match.group(1)) == 0:
        return None
    beam = parse_plan_name(f"{match.group(2)}{match.group(3)}", extra_prefixes=extra_prefixes)
    if beam is None:
        return None
    return int(match.group(1)), beam


def assign_plate_codes(
    plates: Sequence[tuple[Any, str]], *, extra_prefixes: Iterable[str] = ()
) -> dict[str, str]:
    """Code each plate for its owning beam.

    ``plates`` is a sequence of ``(owning_beam, plate_key)``.  ``plate_key`` is whatever the
    caller uses to identify the plate (its drawn outline id, for instance).  The same
    ``plate_key`` always gets the same code, so a plate seen twice is not renumbered; the same
    key attached to two different beams is an error, because a plate has one owner.
    """
    counters: dict[str, int] = {}
    owner: dict[str, str] = {}
    codes: dict[str, str] = {}
    for beam, key in plates:
        name = _as_plan_name(beam, extra_prefixes)
        if key in codes:
            if owner[key] != name.display:
                raise ValueError(
                    f"plate {key!r} is attached to both {owner[key]} and {name.display}; "
                    "a plate has one owning beam, so the caller must settle which.")
            continue
        counters[name.display] = counters.get(name.display, 0) + 1
        owner[key] = name.display
        codes[key] = plate_code(counters[name.display], name, extra_prefixes=extra_prefixes)
    return codes


@dataclass(frozen=True)
class IndividualMembers:
    """Rows accepted as individual members, and everything that was refused and why."""

    members: tuple[Mapping[str, Any], ...]
    issues: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.issues


def number_individually(
    rows: Sequence[Mapping[str, Any]], *, extra_prefixes: Iterable[str] = ()
) -> IndividualMembers:
    """Apply "number them all individually" to member rows.

    Each row needs a ``plan_name`` and a ``quantity`` of 1 (or absent).  Rows are never merged
    or expanded by invention:

    * a quantity above 1 is refused: a "4 off" row has no individual names, and inventing
      B7a, B7b ... would be a guess, so the issue asks for the plan names;
    * a missing or unrecognised plan name is refused with the text that was there;
    * the same plan name twice is refused, because two rows for one name is either one beam
      captured twice or two beams sharing a name, and only a person can say which.

    Refused rows are reported, not dropped silently and not repaired.
    """
    members: list[Mapping[str, Any]] = []
    issues: list[str] = []
    seen: dict[str, int] = {}
    for index, row in enumerate(rows):
        raw = row.get("plan_name")
        name = parse_plan_name(raw, extra_prefixes=extra_prefixes)
        if name is None:
            issues.append(f"row {index}: {raw!r} is not a plan name; needs the name printed on the plan.")
            continue
        quantity = row.get("quantity")
        if quantity not in (None, 1):
            issues.append(
                f"row {index}: {name.display} has quantity {quantity!r}; repeats are numbered "
                "individually, so list each member by its own plan name.")
            continue
        if name.display in seen:
            issues.append(
                f"row {index}: {name.display} already appears at row {seen[name.display]}; "
                "one name on two rows needs a person to say whether it is one beam or two.")
            continue
        seen[name.display] = index
        members.append({**row, "plan_name": name.display})
    return IndividualMembers(members=tuple(members), issues=tuple(issues))


@dataclass(frozen=True)
class ScheduleNaming:
    """Per-row display cells for the member schedule, plus every issue found (never repaired)."""

    plan_name_cells: tuple[str, ...]
    plate_cells: tuple[str, ...]
    issues: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.issues


def name_schedule_rows(rows: Sequence[Mapping[str, Any]], *, extra_prefixes: Iterable[str] = ()) -> ScheduleNaming:
    """Plan names and plate codes for the member schedule's rows.

    * ``plan_name`` must be a recognised plan name exactly as printed on the plan.  It is never
      taken from ``mark``: a missing name shows NOT ESTABLISHED and an unrecognised one shows
      NOT A PLAN NAME with the text found.  Nothing is repaired.
    * ``plate_keys`` lists the plates (any stable key) that belong to the row's beam.  Codes count
      per beam from 001 across all rows, in row order (p001rb15, p002rb15, p001rb16).  The same key
      on the same beam keeps its code.
    * A plate key listed under two different beams is not coded: the owner of a plate on a two-beam
      connection is an open question for Blair (review page Q3), so the cell says OWNER OPEN (Q3)
      and the issue names both beams.
    * Plates on a row with no valid plan name get no code.
    """
    names: list[PlanName | None] = []
    cells: list[str] = []
    issues: list[str] = []
    for index, row in enumerate(rows):
        raw = row.get("plan_name")
        parsed = parse_plan_name(raw, extra_prefixes=extra_prefixes)
        names.append(parsed)
        if parsed is not None:
            cells.append(parsed.display)
        elif raw is None or str(raw).strip() == "":
            cells.append(NO_PLAN_NAME)
            issues.append(f"row {index}: no plan name; it needs the name printed on the plan, not the shop mark.")
        else:
            cells.append(f"NOT A PLAN NAME: {raw}")
            issues.append(f"row {index}: {raw!r} is not a plan name; needs the name printed on the plan.")
    owners: dict[str, set[str]] = {}
    for name, row in zip(names, rows):
        if name is None:
            continue
        for key in row.get("plate_keys") or ():
            owners.setdefault(str(key), set()).add(name.display)
    open_keys = {key for key, beams in owners.items() if len(beams) > 1}
    for key in sorted(open_keys):
        issues.append(f"plate {key!r} is listed under {' and '.join(sorted(owners[key]))}; "
                      "which beam's name it carries is open (review page Q3), so it has no code.")
    sequence = [(name, str(key)) for name, row in zip(names, rows) if name is not None
                for key in row.get("plate_keys") or () if str(key) not in open_keys]
    codes = assign_plate_codes(sequence, extra_prefixes=extra_prefixes)
    plates: list[str] = []
    for index, (name, row) in enumerate(zip(names, rows)):
        keys = [str(k) for k in row.get("plate_keys") or ()]
        if not keys:
            plates.append("")
        elif name is None:
            plates.append("NO CODE: NO PLAN NAME")
            issues.append(f"row {index}: {len(keys)} plate(s) cannot be coded without the beam's plan name.")
        else:
            parts = [OWNER_OPEN if k in open_keys else codes[k] for k in keys]
            plates.append(", ".join(parts))
    return ScheduleNaming(tuple(cells), tuple(plates), tuple(issues))
