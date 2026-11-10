"""Slope and apex for member runs: a plan length is not the length of a member that rakes.

WHY
===
The register holds each run's position on a PLAN, so its scaled length is a plan (horizontal) length.  A rafter,
a raking roof beam or a pitched portal leg is longer than its plan length, and one plan run that crosses a ridge is
usually two pieces meeting at an apex.  Sarsfield showed it: four 200UB30 runs of about 5.9 m in plan against eight
real pieces of about 3.6 m.

WHAT THIS DOES
==============
A *slope reading* is kept per run in a separate file (``{"slopes": {"<instance>": {...}}}``), never typed into the
register.  ``apply_slopes`` returns a NEW register and classification for the run sheets:

* a run with no slope reading is passed through untouched;
* a run with a slope reading whose pitch is NOT on a used basis loses its plan length as a member length: its length
  becomes NOT ESTABLISHED with the reason, and the plan length is kept only as ``plan_length_mm``.  Refusing the plan
  length is the point: a wrong length that looks established is worse than none;
* a RAKING run with a usable pitch gets length = plan length / cos(pitch);
* an APEX run with a usable pitch and an established apex position becomes two pieces (``<instance>/1`` and
  ``/2``), each plan part / cos(pitch), meeting at a HIP_OR_RIDGE end.

A pitch is usable only on basis PRINTED (with its source), or FABRICATOR_ANSWER / ENGINEER_ANSWER (with who and
when).  HYPOTHESIS (for example a pitch implied by another job's shop drawings) is recorded and shown but never
used.  A length made here is never FACT: it stays SCALED_UNCONFIRMED and carries its arithmetic.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Any

from app.cad_engine.end_connection_deductions import BASIS_FABRICATOR_ANSWER, BASIS_PLAN_FEATURE

__all__ = ["KINDS", "USED_PITCH_BASES", "SlopeRefused", "pitch_is_usable", "true_length", "apply_slopes"]

KINDS = ("RAKING", "APEX")
USED_PITCH_BASES = ("PRINTED", "FABRICATOR_ANSWER", "ENGINEER_ANSWER")
_MAX_PITCH = 70.0


class SlopeRefused(ValueError):
    """A slope reading that is malformed (as opposed to merely not yet usable)."""


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def pitch_is_usable(slope: Mapping[str, Any]) -> tuple[bool, str]:
    """``(usable, why_not)`` for one slope reading."""
    pitch = _number(slope.get("pitch_deg"))
    basis = str(slope.get("basis") or "")
    if pitch is None:
        return False, "ROOF PITCH NOT ESTABLISHED"
    if not 0 < pitch <= _MAX_PITCH:
        return False, f"PITCH {pitch:g} DEG IS OUTSIDE 0 TO {_MAX_PITCH:g}"
    if basis not in USED_PITCH_BASES:
        return False, f"PITCH {pitch:g} DEG IS {basis or 'OF NO STATED BASIS'}, NOT CONFIRMED"
    if basis == "PRINTED" and not str(slope.get("source") or "").strip():
        return False, "PRINTED PITCH HAS NO SOURCE"
    if basis != "PRINTED" and not (slope.get("confirmed_by") and slope.get("confirmed_on")):
        return False, "PITCH ANSWER HAS NO NAME AND DATE"
    return True, ""


def true_length(plan_mm: float, pitch_deg: float) -> float:
    """Length along the slope for a plan length."""
    if not plan_mm > 0 or not 0 <= pitch_deg <= _MAX_PITCH:
        raise SlopeRefused(f"cannot take plan {plan_mm!r} at pitch {pitch_deg!r}")
    return plan_mm / math.cos(math.radians(pitch_deg))


def _apex_offset(slope: Mapping[str, Any], plan: float) -> float | None:
    if str(slope.get("apex_at") or "").upper() == "MIDPOINT":
        return plan / 2
    offset = _number(slope.get("apex_offset_mm"))
    return offset if offset is not None and 0 < offset < plan else None


def _point(entry: Mapping[str, Any], fraction: float) -> dict[str, float] | None:
    a, b = entry.get("start_mm"), entry.get("end_mm")
    if not (isinstance(a, Mapping) and isinstance(b, Mapping)):
        return None
    try:
        return {k: round(a[k] + (b[k] - a[k]) * fraction, 1) for k in ("x", "y")}
    except (KeyError, TypeError):
        return None


def apply_slopes(
    register: Mapping[str, Any], classification: Mapping[str, Any], slopes: Mapping[str, Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """``(register, classification, summary)`` with every slope reading applied; inputs are not changed."""
    reg = copy.deepcopy(dict(register))
    cls = copy.deepcopy(dict(classification))
    ends = cls.setdefault("ends", {})
    summary: list[dict[str, Any]] = []
    slopes = slopes or {}
    known = {str(e.get("instance")) for e in reg.get("entries", [])}
    for name in slopes:
        if name not in known:
            raise SlopeRefused(f"slope reading for {name!r}: no such run in the register")
    out: list[dict[str, Any]] = []
    for entry in reg.get("entries", []):
        instance = str(entry.get("instance"))
        slope = slopes.get(instance)
        if slope is None:
            out.append(entry)
            continue
        kind = str(slope.get("kind") or "")
        if kind not in KINDS:
            raise SlopeRefused(f"slope reading for {instance}: kind must be one of {KINDS}, got {kind!r}")
        plan = _number(entry.get("scaled_length_mm"))
        usable, why = pitch_is_usable(slope)
        what = "RAKES" if kind == "RAKING" else "CROSSES AN APEX (PROBABLY TWO PIECES)"
        offset = _apex_offset(slope, plan) if (plan and kind == "APEX") else None
        if usable and kind == "APEX" and plan and offset is None:
            usable, why = False, "APEX POSITION NOT ESTABLISHED"
        if not usable or not plan:
            blocker = f"MEMBER {what}: {why or 'NO PLAN LENGTH'}"
            note = (f"PLAN LENGTH ~{plan:g} IS NOT THE MEMBER LENGTH. {blocker}." if plan
                    else f"{blocker}. NO PLAN LENGTH READ.")
            hint = _number(slope.get("pitch_deg"))
            if hint is not None and why and "NOT CONFIRMED" in why:
                note += f" (UNCONFIRMED PITCH {hint:g} DEG IS RECORDED BUT NOT USED.)"
            out.append({**entry, "plan_length_mm": plan, "scaled_length_mm": None, "status": "NOT_ESTABLISHED",
                        "length_blocker": blocker, "length_note": note, "slope": dict(slope)})
            summary.append({"run": instance, "kind": kind, "used": False, "why": why or "NO PLAN LENGTH",
                            "plan_length_mm": plan})
            continue
        pitch = float(slope["pitch_deg"])
        basis_text = (f"PITCH {pitch:g} DEG {slope['basis']}"
                      + (f", {slope.get('source')}" if slope.get("source") else "")
                      + (f", {slope.get('confirmed_by')} {slope.get('confirmed_on')}" if slope.get("confirmed_by") else ""))
        if kind == "RAKING":
            length = round(true_length(plan, pitch))
            out.append({**entry, "plan_length_mm": plan, "scaled_length_mm": length, "slope": dict(slope),
                        "length_note": (f"LENGTH ON THE SLOPE ~{length:g} = PLAN ~{plan:g} / COS {pitch:g} "
                                        f"({basis_text}; PLAN LENGTH SCALED FROM {entry.get('sheet')}, NOT PRINTED)")})
            summary.append({"run": instance, "kind": kind, "used": True, "plan_length_mm": plan, "pieces": [length]})
            continue
        parts = ((f"{instance}/1", 0.0, offset / plan, offset), (f"{instance}/2", offset / plan, 1.0, plan - offset))
        pair = ends.pop(instance, {}) if isinstance(ends.get(instance), Mapping) else {}
        apex_end = {"type": "HIP_OR_RIDGE", "evidence": f"Apex of run {instance} from its slope reading ({basis_text})."}
        if slope["basis"] == "PRINTED":
            apex_end["basis"] = BASIS_PLAN_FEATURE
        else:
            apex_end.update(basis=BASIS_FABRICATOR_ANSWER, confirmed_by=slope.get("confirmed_by"),
                            confirmed_on=slope.get("confirmed_on"))
        lengths = []
        for index, (name, f0, f1, part_plan) in enumerate(parts):
            length = round(true_length(part_plan, pitch))
            lengths.append(length)
            piece = {**entry, "instance": name, "plan_length_mm": round(part_plan, 1), "scaled_length_mm": length,
                     "slope": dict(slope), "parent_run": instance,
                     "length_note": (f"PIECE {index + 1} OF 2 OF RUN {instance}: LENGTH ON THE SLOPE ~{length:g} = PLAN "
                                     f"~{part_plan:g} / COS {pitch:g} ({basis_text}; PLAN LENGTH SCALED FROM "
                                     f"{entry.get('sheet')}, NOT PRINTED)")}
            p0, p1 = _point(entry, f0), _point(entry, f1)
            if p0 and p1:
                piece["start_mm"], piece["end_mm"] = p0, p1
            out.append(piece)
            outer = pair.get("start" if index == 0 else "end")
            ends[name] = ({"start": outer, "end": dict(apex_end)} if index == 0
                          else {"start": dict(apex_end), "end": outer})
            ends[name] = {k: v for k, v in ends[name].items() if v is not None}
        summary.append({"run": instance, "kind": kind, "used": True, "plan_length_mm": plan, "pieces": lengths})
    reg["entries"] = out
    return reg, cls, summary
