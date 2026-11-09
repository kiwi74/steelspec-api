"""Propose what each member end lands on, from the plan geometry already in the position register.

The register holds each steel run's start and end in millimetres from grid A and grid 1.  This module asks,
for every end that has no printed detail, what else is drawn at that point:

* another steel run that the end meets side-on (a T junction)  -> web cleat, or end plate onto an SHS face;
* the same junction as an end that already has a printed detail -> the same end type (a "twin");
* two runs meeting at their ends, a run continuing a run, or a host whose type does not settle the
  connection (a UC may be hit on flange or web)                  -> ask;
* nothing in the register at that point (a wall, column or run that has not been read) -> ask.

Nothing here is a fact.  A proposal is not used for a cut length.  It becomes usable only when a fabricator
confirms the RULE behind it (who and when are recorded), after which the end carries the basis
CONFIRMED_RULE.  Ends with a printed detail are passed through unchanged.

The geometry is scaled from the drawing (SCALED_UNCONFIRMED) and the register has no wall or column
linework, so many ends can only be asked.  The count of ends that could be proposed on a job is a direct
measure of how much of the plan the register covers.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from app.cad_engine.end_connection_deductions import (
    BASIS_PLAN_FEATURE,
    BASIS_PRINTED_DETAIL,
    END_TYPES,
    UNKNOWN_END,
)

__all__ = [
    "END_RULES", "Run", "EndProposal", "BASIS_PROPOSED", "BASIS_CONFIRMED_RULE", "section_family",
    "runs_from_register", "propose_end_types", "apply_confirmed_rules", "summarise",
]

BASIS_PROPOSED = "PROPOSED"                 # a rule suggests a type; not used until the rule is confirmed
BASIS_CONFIRMED_RULE = "CONFIRMED_RULE"     # the rule behind it was confirmed by a named person

TOLERANCE_MM = 300.0        # scaled readings are about +/-60 per end; drawn plates and lines are wider
PERPENDICULAR_DEG = 60.0
COLLINEAR_DEG = 15.0

# Rules are labels for fabricator confirmation.  reviewed stays False until a person confirms them.
END_RULES: Mapping[str, Mapping[str, Any]] = {
    "E0": {"text": "An end in the same situation as an end of the same mark that has a printed detail takes that "
                   "detail's end type (same section, same host member or same free grid line).",
           "reviewed": False},
    "E1": {"text": "A UB, UC or PFC ending side-on against the web of a UB or PFC is a web cleat.",
           "reviewed": False},
    "E2": {"text": "A steel member ending side-on against an SHS or RHS face is an end plate onto the face.",
           "reviewed": False},
}

_FAMILY_PATTERNS = (
    ("TIMBER", re.compile(r"\bSG\d|timber|\d+\s*x\s*\d+\s*SG", re.I)),
    ("PFC", re.compile(r"PFC", re.I)),
    ("UB", re.compile(r"\d\s*UB", re.I)),
    ("UC", re.compile(r"\d\s*UC", re.I)),
    ("SHS", re.compile(r"SHS", re.I)),
    ("RHS", re.compile(r"RHS|RHJ", re.I)),
)


def section_family(section: str | None) -> str | None:
    """UB, UC, PFC, SHS, RHS or TIMBER from a schedule section string; None when it says nothing."""
    text = section or ""
    for family, pattern in _FAMILY_PATTERNS:
        if pattern.search(text):
            return family
    return None


@dataclass(frozen=True)
class Run:
    instance: str
    mark: str
    section: str | None
    family: str | None
    sheet: str
    start: tuple[float, float | None]
    end: tuple[float, float | None]
    confidence: str | None

    @property
    def is_steel(self) -> bool:
        return self.family in ("UB", "UC", "PFC", "SHS", "RHS")


@dataclass(frozen=True)
class EndProposal:
    instance: str
    side: str                      # "start" or "end"
    status: str                    # PLACED, PROPOSED, ASK
    end_type: str | None
    basis: str                     # PRINTED_DETAIL / PLAN_FEATURE (passed through), PROPOSED, or UNKNOWN
    confidence: str | None         # HIGH / MEDIUM / LOW for a proposal
    rule: str | None
    host: str | None
    evidence: str

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "type": self.end_type, "basis": self.basis,
                "confidence": self.confidence, "rule": self.rule, "host": self.host,
                "evidence": self.evidence}


def runs_from_register(register: Mapping[str, Any]) -> list[Run]:
    runs = []
    for entry in register.get("entries", []):
        start, end = entry.get("start_mm") or {}, entry.get("end_mm") or {}
        if start.get("x") is None or end.get("x") is None:
            continue
        section = entry.get("schedule_section")
        runs.append(Run(
            instance=str(entry["instance"]), mark=str(entry.get("mark")), section=section,
            family=section_family(section), sheet=str(entry.get("sheet")),
            start=(float(start["x"]), None if start.get("y") is None else float(start["y"])),
            end=(float(end["x"]), None if end.get("y") is None else float(end["y"])),
            confidence=entry.get("confidence"),
        ))
    return runs


# ---------------------------------------------------------------------------------------------- geometry

def _point(run: Run, side: str) -> tuple[float, float] | None:
    x, y = run.start if side == "start" else run.end
    return None if y is None else (x, y)


def _direction(run: Run) -> tuple[float, float] | None:
    """Unit vector start -> end.  A run whose end y is unknown is taken as running along y when x is level."""
    sx, sy = run.start
    ex, ey = run.end
    if sy is None:
        return None
    if ey is None:
        return (0.0, 1.0) if abs(ex - sx) <= TOLERANCE_MM else None
    dx, dy = ex - sx, ey - sy
    norm = math.hypot(dx, dy)
    return None if norm < 1 else (dx / norm, dy / norm)


def _angle_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    dot = abs(a[0] * b[0] + a[1] * b[1])
    return math.degrees(math.acos(min(1.0, dot)))


def _contact(point: tuple[float, float], host: Run) -> dict[str, Any] | None:
    """Where ``point`` lies on ``host``'s centreline: distance, position along it, and whether its extent is known."""
    direction = _direction(host)
    start = _point(host, "start")
    if direction is None or start is None:
        return None
    extent_known = host.end[1] is not None
    length = math.hypot(host.end[0] - start[0], host.end[1] - start[1]) if extent_known else math.inf
    vx, vy = point[0] - start[0], point[1] - start[1]
    along = vx * direction[0] + vy * direction[1]
    across = abs(-vx * direction[1] + vy * direction[0])
    if across > TOLERANCE_MM or along < -TOLERANCE_MM or along > length + TOLERANCE_MM:
        return None
    return {"across": across, "along": along, "length": length, "extent_known": extent_known,
            "near_start": along <= TOLERANCE_MM, "near_end": extent_known and along >= length - TOLERANCE_MM}


def _grid_name(point: tuple[float, float], grid: Mapping[str, Mapping[str, float]] | None) -> str | None:
    if not grid:
        return None
    names = []
    for axis, key in (("x", 0), ("y", 1)):
        for name, value in grid.get(axis, {}).items():
            if abs(point[key] - value) <= TOLERANCE_MM:
                names.append(name)
    return " and ".join(names) if names else None


def _situation(run: Run, side: str, runs: Sequence[Run]) -> dict[str, Any]:
    """What this end meets among the other runs on the same sheet."""
    point = _point(run, side)
    result: dict[str, Any] = {"point": point, "kind": "NONE", "host": None, "extent_known": True}
    if point is None:
        result["kind"] = "NO_POINT"
        return result
    own = _direction(run)
    best = None
    for other in runs:
        if other.instance == run.instance or other.sheet != run.sheet:
            continue
        contact = _contact(point, other)
        if contact is None:
            continue
        if best is None or contact["across"] < best[1]["across"]:
            best = (other, contact)
    if best is None:
        return result
    host, contact = best
    host_dir = _direction(host)
    angle = _angle_deg(own, host_dir) if own and host_dir else None
    result.update({"host": host, "contact": contact, "angle": angle, "extent_known": contact["extent_known"]})
    if angle is None:
        result["kind"] = "AMBIGUOUS_ANGLE"
    elif angle < COLLINEAR_DEG:
        result["kind"] = "CONTINUATION"
    elif angle < PERPENDICULAR_DEG:
        result["kind"] = "AMBIGUOUS_ANGLE"
    elif contact["near_start"] or contact["near_end"]:
        result["kind"] = "CORNER"
    else:
        result["kind"] = "T_JUNCTION"
    return result


# ---------------------------------------------------------------------------------------------- proposing

def _ask(run: Run, side: str, why: str, host: str | None = None) -> EndProposal:
    return EndProposal(run.instance, side, "ASK", None, "UNKNOWN", None, None, host, why)


def propose_end_types(
    runs: Sequence[Run],
    classification: Mapping[str, Any] | None = None,
    *,
    grid: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, dict[str, EndProposal]]:
    """``{instance: {"start": EndProposal, "end": EndProposal}}`` for every steel run.

    ``classification`` is the existing end-classification mapping (``{"ends": {instance: {"start": {...}}}}``);
    ends whose basis is PRINTED_DETAIL or PLAN_FEATURE come back PLACED and unchanged.
    """
    existing = (classification or {}).get("ends", {}) if isinstance(classification, Mapping) else {}
    steel = [run for run in runs if run.is_steel]
    out: dict[str, dict[str, EndProposal]] = {}
    situations = {(run.instance, side): _situation(run, side, runs) for run in steel for side in ("start", "end")}

    def printed(run: Run, side: str) -> Mapping[str, Any] | None:
        item = (existing.get(run.instance) or {}).get(side)
        if isinstance(item, Mapping) and item.get("type") in END_TYPES and \
                item.get("basis") in (BASIS_PRINTED_DETAIL, BASIS_PLAN_FEATURE):
            return item
        return None

    for run in steel:
        out[run.instance] = {}
        for side in ("start", "end"):
            item = printed(run, side)
            if item is not None:
                out[run.instance][side] = EndProposal(
                    run.instance, side, "PLACED", item["type"], item["basis"], None, None, None,
                    str(item.get("evidence", "")))
                continue
            out[run.instance][side] = _propose_one(run, side, situations, steel, printed, grid)
    return out


def _host_key(situation: Mapping[str, Any]) -> tuple[str | None, str | None]:
    host = situation.get("host")
    return (host.mark, host.family) if host else (None, None)


def _propose_one(run, side, situations, steel, printed, grid) -> EndProposal:
    sit = situations[(run.instance, side)]
    point = sit["point"]
    if run.confidence == "LOW" or run.confidence is None:
        return _ask(run, side, "The run's own position or identity is LOW in the register, so its ends are not read.")
    if point is None:
        return _ask(run, side, "This end's position is not established in the register.")

    kind, host = sit["kind"], sit.get("host")
    where = _grid_name(point, grid)
    where_text = f" on grid {where}" if where else ""

    # E0: an end of the same mark and section, in the same situation, that already has a printed detail.
    for twin in steel:
        if twin.instance == run.instance or twin.mark != run.mark or twin.section != run.section:
            continue
        for twin_side in ("start", "end"):
            item = printed(twin, twin_side)
            if item is None:
                continue
            twin_sit = situations[(twin.instance, twin_side)]
            if _host_key(twin_sit) != _host_key(sit) or twin_sit["kind"] != kind:
                continue
            if kind == "NONE":   # free ends: only the same grid line on the same sheet counts as the same situation
                axis = 0 if abs((_direction(run) or (1, 0))[0]) > 0.7 else 1
                if twin.sheet != run.sheet or twin_side != side or \
                        abs(twin_sit["point"][axis] - point[axis]) > TOLERANCE_MM:
                    continue
            host_text = f" against {host.mark} ({host.section})" if host else " with no steel member drawn there"
            return EndProposal(
                run.instance, side, "PROPOSED", item["type"], BASIS_PROPOSED, "HIGH", "E0",
                host.instance if host else None,
                f"Same situation as {twin.instance} {twin_side}{where_text}{host_text}, which has a printed detail "
                f"({item['type']}).")

    if kind == "NONE":
        return _ask(run, side, f"Nothing in the register at this end{where_text}: a wall, column or member that has "
                               "not been read is the likely host. Needs the fabricator or the engineer.")
    if kind == "CONTINUATION":
        return _ask(run, side, f"Runs on into {host.mark} ({host.instance}){where_text}: a splice or one continuous "
                               "member? Needs the fabricator.", host.instance)
    if kind == "CORNER":
        return _ask(run, side, f"Meets the end of {host.mark} ({host.instance}){where_text}: a corner or butt. "
                               "No detail is printed.", host.instance)
    if kind == "AMBIGUOUS_ANGLE":
        return _ask(run, side, f"Meets {host.mark} ({host.instance}) at an angle that is neither square nor in line.",
                    host.instance)

    # T junction: the end lands on the interior of the host.
    assert kind == "T_JUNCTION" and host is not None
    confidence = "MEDIUM" if sit["extent_known"] else "LOW"
    note = "" if sit["extent_known"] else " The host's far end is not established in the register, so this is LOW."
    if host.family in ("UB", "PFC") and run.family in ("UB", "UC", "PFC"):
        return EndProposal(run.instance, side, "PROPOSED", "STEEL_BEAM_WEB_CLEAT", BASIS_PROPOSED, confidence, "E1",
                           host.instance, f"Lands side-on on {host.mark} ({host.section}){where_text}; no detail "
                                          f"printed at this end.{note}")
    if host.family in ("SHS", "RHS"):
        return EndProposal(run.instance, side, "PROPOSED", "END_PLATE_TO_SHS_FACE", BASIS_PROPOSED, confidence, "E2",
                           host.instance, f"Lands side-on on {host.mark} ({host.section}){where_text}; no detail "
                                          f"printed at this end.{note}")
    reason = ("a UC can be met on its flange or its web" if host.family == "UC"
              else "its material does not settle the connection")
    return _ask(run, side, f"Lands side-on on {host.mark} ({host.section}){where_text}, but {reason}.", host.instance)


# ---------------------------------------------------------------------------------------------- confirming

def apply_confirmed_rules(
    proposals: Mapping[str, Mapping[str, EndProposal]],
    confirmations: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """A classification mapping (``{"ends": ...}``) in which proposals whose rule is confirmed carry CONFIRMED_RULE.

    ``confirmations`` is ``{rule_id: {"by": "Blair", "on": "2026-11-09"}}``.  A confirmation without a name and a
    date is ignored.  Proposals of a rule that is not confirmed, and every ASK end, come out UNKNOWN.
    """
    ends: dict[str, Any] = {}
    for instance, pair in proposals.items():
        ends[instance] = {}
        for side, proposal in pair.items():
            item: dict[str, Any] = {"type": None, "basis": "UNKNOWN", "evidence": proposal.evidence}
            if proposal.status == "PLACED":
                item.update(type=proposal.end_type, basis=proposal.basis)
            elif proposal.status == "PROPOSED":
                confirmation = confirmations.get(proposal.rule or "")
                if isinstance(confirmation, Mapping) and confirmation.get("by") and confirmation.get("on"):
                    item.update(type=proposal.end_type, basis=BASIS_CONFIRMED_RULE, rule=proposal.rule,
                                confirmed_by=confirmation["by"], confirmed_on=confirmation["on"])
            ends[instance][side] = item
    return {"ends": ends}


def summarise(proposals: Mapping[str, Mapping[str, EndProposal]]) -> dict[str, Any]:
    counts = {"PLACED": 0, "PROPOSED_HIGH": 0, "PROPOSED_MEDIUM": 0, "PROPOSED_LOW": 0, "ASK": 0}
    by_rule: dict[str, int] = {}
    for pair in proposals.values():
        for proposal in pair.values():
            if proposal.status == "PROPOSED":
                counts[f"PROPOSED_{proposal.confidence}"] += 1
                by_rule[proposal.rule or "?"] = by_rule.get(proposal.rule or "?", 0) + 1
            else:
                counts[proposal.status] += 1
    counts["total"] = sum(counts.values())
    return {"counts": counts, "proposals_by_rule": by_rule}
