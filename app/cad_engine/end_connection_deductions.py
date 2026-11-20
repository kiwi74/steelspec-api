"""End-connection deductions: grid-to-grid length to cut length, from a table the fabricator fills.

Blair's answer on R12 (9 Nov 2026): there is no single cut-length basis.  A member's length depends
on what each end connects to (column flange or web, a steel beam's web cleat, timber framing, a
block or concrete wall, a base plate, a hip or ridge, a stair stringer).  So the rule is a table:
one deduction per end type, filled in by the fabricator, applied to every member end.

This module is that table and nothing more:

* the table starts EMPTY.  An end type with no entry gives NOT_ESTABLISHED, never a guess;
* a cut length is only produced when both end types are identified AND both have a deduction;
* the result is never FACT.  It inherits the status of the grid length it started from, so a length
  scaled off the plans stays SCALED_UNCONFIRMED and prints in brackets with a tilde;
* every result carries the arithmetic and where each deduction came from, so a reader can
  challenge it;
* a deduction that would leave no positive length is a conflict, not a length.

It reads no drawings and decides nothing about which end is which type: that is supplied by the
caller (``EndTypes``), so a wrong or missing end type is visible and fixable in one place.
"""
from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "END_TYPES",
    "UNKNOWN_END",
    "DeductionEntry",
    "DeductionTable",
    "CutLength",
    "empty_table",
    "table_from_mapping",
    "load_table",
    "cut_length",
    "template_mapping",
    "DeductionError",
]

#: The ten end types on the last page of the review PDF Blair is filling in, plus one added after
#: reading the S401 details (end plate onto an SHS face, details 26 and 38/S101).
END_TYPES: Mapping[str, str] = {
    "COLUMN_FLANGE": "Against a column flange",
    "COLUMN_WEB": "Against a column web",
    "STEEL_BEAM_WEB_CLEAT": "Web cleat on another steel beam",
    "TIMBER_FRAMING": "Timber framing (hanger, bearing or flitch)",
    "BLOCK_WALL": "Block or masonry wall",
    "CONCRETE": "Concrete (cast-in or bearing)",
    "COLUMN_TO_BASE_PLATE": "Column or leg to base plate",
    "HIP_OR_RIDGE": "Hip or ridge junction",
    "STAIR_STRINGER": "Stair stringer end",
    "END_PLATE_TO_SHS_FACE": "End plate onto an SHS or column face (added 9 Nov 2026 from details 26 and 38/S101)",
    "OTHER": "Other (state which)",
}

#: A member end whose connection has not been identified.  Never deducted, never guessed.
UNKNOWN_END = "UNKNOWN"

STATUS_FACT = "FACT"
STATUS_SCALED = "SCALED_UNCONFIRMED"
STATUS_NOT_ESTABLISHED = "NOT_ESTABLISHED"
STATUS_CONFLICTED = "CONFLICTED"


class DeductionError(ValueError):
    """The table or an input is malformed."""


@dataclasses.dataclass(frozen=True)
class DeductionEntry:
    """What comes off the grid-to-grid length at ONE end of this type."""

    end_type: str
    deduction_mm: float
    source: str  # who gave it and when, for example "Blair, review checklist, 9 Nov 2026"
    note: str = ""
    #: M2.2: who confirmed this deduction and when.  A person's name and a date, nothing more: their
    #: authority is not verified (``PROJECT_ROLE_AUTHORITY_ESTABLISHED`` is False), so a confirmed
    #: deduction is "named, authority not verified", never FACT.
    confirmed_by: str = ""
    confirmed_on: str = ""
    rule_id: str = ""

    @property
    def confirmed(self) -> bool:
        """True only with both a named person and a date (a bare string is not a confirmation)."""
        return (isinstance(self.confirmed_by, str) and bool(self.confirmed_by.strip())
                and isinstance(self.confirmed_on, str) and bool(self.confirmed_on.strip()))


@dataclasses.dataclass(frozen=True)
class DeductionTable:
    entries: Mapping[str, DeductionEntry]

    def get(self, end_type: str) -> DeductionEntry | None:
        return self.entries.get(end_type)

    def missing(self) -> list[str]:
        return [t for t in END_TYPES if t not in self.entries]


@dataclasses.dataclass(frozen=True)
class CutLength:
    length_mm: float | None
    status: str
    grid_length_mm: float | None
    start_type: str
    end_type: str
    start_deduction_mm: float | None
    end_deduction_mm: float | None
    arithmetic: str
    reason: str = ""
    sources: tuple[str, ...] = ()

    def as_schedule_fields(self) -> dict[str, Any]:
        """The ``length_mm`` / ``length_status`` / ``remarks`` keys the member schedule reads."""
        return {
            "length_mm": self.length_mm,
            "length_status": self.status,
            "remarks": self.reason or self.arithmetic,
        }


def empty_table() -> DeductionTable:
    return DeductionTable({})


def _good_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def _clean_text(value: Any) -> str:
    """Optional text field: only a real string counts, anything else is treated as not given."""
    return value.strip() if isinstance(value, str) else ""


def table_from_mapping(raw: Mapping[str, Any]) -> DeductionTable:
    """Build a table from ``{"entries": {END_TYPE: {"deduction_mm": n, "source": s, "note": s}}}``.

    A null or missing ``deduction_mm`` means "not answered yet" and is left out of the table.  An
    unknown end type, a negative or non-numeric deduction, or a missing source is an error: the
    table is fabricator input and a typo must not silently become a length.
    """
    entries_raw = raw.get("entries") if isinstance(raw, Mapping) else None
    if not isinstance(entries_raw, Mapping):
        raise DeductionError("table must have an 'entries' mapping")
    out: dict[str, DeductionEntry] = {}
    for end_type, item in entries_raw.items():
        if end_type not in END_TYPES:
            raise DeductionError(f"unknown end type {end_type!r}")
        if not isinstance(item, Mapping):
            raise DeductionError(f"entry for {end_type} must be a mapping")
        value = item.get("deduction_mm")
        if value is None:
            continue
        if not _good_number(value):
            raise DeductionError(f"deduction for {end_type} must be a number >= 0, got {value!r}")
        source = item.get("source")
        if not isinstance(source, str) or not source.strip():
            raise DeductionError(f"deduction for {end_type} needs a source (who said so, when)")
        out[end_type] = DeductionEntry(
            end_type, float(value), source.strip(), str(item.get("note") or ""),
            _clean_text(item.get("confirmed_by")), _clean_text(item.get("confirmed_on")),
            _clean_text(item.get("rule_id")))
    return DeductionTable(out)


def load_table(path: str | Path) -> DeductionTable:
    return table_from_mapping(json.loads(Path(path).read_text()))


def template_mapping() -> dict[str, Any]:
    """The blank table, ready to be filled in from the fabricator's answers."""
    return {
        "basis": "Deduction in mm taken off the grid-to-grid length at ONE end of this type. "
                 "Leave deduction_mm null until answered. Give the source for every filled entry.",
        "entries": {t: {"label": label, "deduction_mm": None, "source": "", "note": ""}
                    for t, label in END_TYPES.items()},
    }


def _fmt(value: float) -> str:
    return f"{value:g}"


def cut_length(
    *, grid_length_mm: Any, grid_length_status: str, start_type: str, end_type: str,
    table: DeductionTable, require_confirmed: bool = False,
) -> CutLength:
    """Cut length = grid length minus the deduction at each end, or NOT_ESTABLISHED and why.

    With ``require_confirmed`` (M2.2, opt-in) a deduction that no named person has confirmed (name and
    date) is not used: the cut length stays NOT_ESTABLISHED and says which end type is waiting.  The
    default is unchanged so existing callers and outputs are not affected.
    """

    def none(reason: str, sd: float | None = None, ed: float | None = None) -> CutLength:
        return CutLength(None, STATUS_NOT_ESTABLISHED, grid_length_mm if _good_number(grid_length_mm) else None,
                         start_type, end_type, sd, ed, "", reason)

    if not _good_number(grid_length_mm) or grid_length_mm <= 0:
        return none("NO GRID LENGTH TO DEDUCT FROM")
    if grid_length_status not in (STATUS_FACT, STATUS_SCALED):
        return none(f"GRID LENGTH STATUS {grid_length_status or 'NOT STATED'} CANNOT BE DEDUCTED FROM")
    for label, t in (("START", start_type), ("END", end_type)):
        if t == UNKNOWN_END or t not in END_TYPES:
            return none(f"{label} CONNECTION NOT IDENTIFIED")
    start, end = table.get(start_type), table.get(end_type)
    waiting = [t for t, e in ((start_type, start), (end_type, end)) if e is None]
    if waiting:
        names = " AND ".join(dict.fromkeys(waiting))
        return none(f"NO DEDUCTION YET FOR {names}",
                    start.deduction_mm if start else None, end.deduction_mm if end else None)
    if require_confirmed:
        unconfirmed = [t for t, e in ((start_type, start), (end_type, end)) if not e.confirmed]
        if unconfirmed:
            names = " AND ".join(dict.fromkeys(unconfirmed))
            return none(f"DEDUCTION FOR {names} NOT CONFIRMED BY A NAMED PERSON",
                        start.deduction_mm, end.deduction_mm)
    total = start.deduction_mm + end.deduction_mm
    arithmetic = (f"{_fmt(grid_length_mm)} - {_fmt(start.deduction_mm)} ({start_type}) "
                  f"- {_fmt(end.deduction_mm)} ({end_type})")
    sources = tuple(dict.fromkeys((start.source, end.source)))
    if total >= grid_length_mm:
        return CutLength(None, STATUS_CONFLICTED, float(grid_length_mm), start_type, end_type,
                         start.deduction_mm, end.deduction_mm, arithmetic,
                         "DEDUCTIONS LEAVE NO POSITIVE LENGTH: CHECK THE END TYPES", sources)
    length = float(grid_length_mm) - total
    # never FACT: a cut length inherits the uncertainty of the length it started from, and a
    # FACT grid length still needs the connection details confirmed on the drawing.
    status = STATUS_SCALED
    return CutLength(length, status, float(grid_length_mm), start_type, end_type,
                     start.deduction_mm, end.deduction_mm, arithmetic, "", sources)


def schedule_rows(
    members: Sequence[Mapping[str, Any]], table: DeductionTable, *, require_confirmed: bool = False,
) -> list[dict[str, Any]]:
    """Member-schedule rows with the cut length applied.

    Each member mapping needs ``mark``, ``grid_length_mm``, ``grid_length_status``,
    ``start_type`` and ``end_type``; every other key is passed through untouched.  The grid
    length is kept in the remarks so the schedule always shows what the cut length came from.
    """
    rows: list[dict[str, Any]] = []
    for member in members:
        result = cut_length(
            grid_length_mm=member.get("grid_length_mm"),
            grid_length_status=str(member.get("grid_length_status") or ""),
            start_type=str(member.get("start_type") or UNKNOWN_END),
            end_type=str(member.get("end_type") or UNKNOWN_END), table=table,
            require_confirmed=require_confirmed)
        row = {k: v for k, v in member.items()
               if k not in ("grid_length_mm", "grid_length_status", "start_type", "end_type")}
        fields = result.as_schedule_fields()
        extra = str(member.get("remarks") or "")
        row.update(fields)
        row["remarks"] = "; ".join(x for x in (extra, f"CUT LENGTH: {fields['remarks']}") if x)
        rows.append(row)
    return rows


__all__.append("schedule_rows")


#: How an end type was established.  Only the first two are used to deduct; an inferred end type
#: is listed for the fabricator to confirm and is never deducted.
BASIS_PRINTED_DETAIL = "PRINTED_DETAIL"   # a detail bubble on the plan names this end's connection
BASIS_PLAN_FEATURE = "PLAN_FEATURE"       # visible on the plan itself (wall, column, member drawn)
BASIS_INFERRED = "INFERRED"               # same mark elsewhere, or a nearby detail: not used
BASIS_CONFIRMED_RULE = "CONFIRMED_RULE"   # a proposal whose rule a named person confirmed (needs confirmed_by and confirmed_on)
BASIS_FABRICATOR_ANSWER = "FABRICATOR_ANSWER"  # the fabricator named this end's connection (needs confirmed_by and confirmed_on)
USED_BASES = (BASIS_PRINTED_DETAIL, BASIS_PLAN_FEATURE, BASIS_CONFIRMED_RULE, BASIS_FABRICATOR_ANSWER)


def end_types_from_mapping(raw: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """``{instance: (start_type, end_type)}`` from a classification file, using only safe bases.

    Each ``ends`` entry is ``{"start": {"type", "basis", "evidence"}, "end": {...}}``.  A type whose
    basis is not printed-detail or plan-feature, an unknown type, or a missing end gives UNKNOWN.
    """
    entries = raw.get("ends") if isinstance(raw, Mapping) else None
    if not isinstance(entries, Mapping):
        raise DeductionError("classification needs an 'ends' mapping")
    out: dict[str, tuple[str, str]] = {}
    for instance, pair in entries.items():
        types = []
        for side in ("start", "end"):
            item = pair.get(side) if isinstance(pair, Mapping) else None
            end_type = item.get("type") if isinstance(item, Mapping) else None
            basis = item.get("basis") if isinstance(item, Mapping) else None
            ok = end_type in END_TYPES and basis in USED_BASES
            if ok and basis in (BASIS_CONFIRMED_RULE, BASIS_FABRICATOR_ANSWER):
                ok = bool(item.get("confirmed_by")) and bool(item.get("confirmed_on"))
            types.append(end_type if ok else UNKNOWN_END)
        out[str(instance)] = (types[0], types[1])
    return out


def members_from_register(
    register: Mapping[str, Any], end_types: Mapping[str, tuple[str, str]],
) -> list[dict[str, Any]]:
    """Member mappings for :func:`schedule_rows` from the position register's steel entries.

    Only entries that have a classification are included.  The grid length is the register's scaled
    length and keeps its SCALED_UNCONFIRMED status; entries with no scaled length are passed with
    no grid length so they stay NOT ESTABLISHED.
    """
    members = []
    for entry in register.get("entries", []):
        instance = entry.get("instance")
        if instance not in end_types or entry.get("excluded_by_fabricator"):
            continue
        start_type, end_type = end_types[instance]
        length = entry.get("scaled_length_mm")
        members.append({
            "mark": entry.get("mark"), "run": instance, "printed_section": entry.get("schedule_section"),
            "confidence": entry.get("confidence"), "quantity": None,
            "grid_length_mm": length, "grid_length_status": entry.get("status") if length else "NOT_ESTABLISHED",
            "start_type": start_type, "end_type": end_type,
        })
    return members


__all__ += ["BASIS_PRINTED_DETAIL", "BASIS_PLAN_FEATURE", "BASIS_INFERRED", "BASIS_CONFIRMED_RULE", "BASIS_FABRICATOR_ANSWER", "USED_BASES",
            "end_types_from_mapping", "members_from_register"]
