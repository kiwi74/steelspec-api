"""M2.4 (T4.1, T4.2): the assembly candidate register and the FITTED / NOT FITTED gate.

An *assembly* here is what the package already builds one fitting sheet for: a printed connection
detail, on one section, that one or more used member ends point at.  That is a membership statement
(the member end's own evidence opens with the detail number), not an assembly mark and not a
quantity.  This module records exactly that and nothing more:

* every assembly sheet becomes one row: its member ends, how many plates, bolts and welds the detail
  records, and a FIT STATUS;
* the mark is NOT ASSIGNED (no mark policy exists, Q17) and the quantity is NOT ESTABLISHED (how many
  times a detail occurs on the job is not printed); the count of member ends listed is shown beside
  them and is never called a quantity;
* every member end whose evidence names a detail but which is NOT in an assembly is listed with the
  reason; ends that name no detail are counted, not listed, with the reason that no statement exists;
* nothing is grouped by proximity, section, length or a similar mark.

The FIT STATUS is ``NOT FITTED`` unless EVERY member of the assembly has a placement (x, y, z, rotation,
each a finite number, and a named source drawing) and EVERY plate names the member it is associated
with and the source of its contact.  No job holds that evidence today, so every assembly is NOT FITTED
with its reasons listed; the gate exists so that a fitted view can only ever be drawn from evidence.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.bolt_list import detail_number

__all__ = [
    "FITTED", "NOT_FITTED", "NOT_ASSIGNED", "NOT_ESTABLISHED", "STATUS_CANDIDATE",
    "fit_status", "build_assembly_register",
]

FITTED = "FITTED"
NOT_FITTED = "NOT FITTED"
NOT_ASSIGNED = "NOT ASSIGNED"
NOT_ESTABLISHED = "NOT ESTABLISHED"
STATUS_CANDIDATE = "CANDIDATE: PRINTED DETAIL REFERENCE; NO MARK, NO QUANTITY"
_PLACEMENT_FIELDS = ("x_mm", "y_mm", "z_mm", "rotation_deg")


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _label(member: Mapping[str, Any]) -> str:
    return f"{member.get('run')} {member.get('side')}"


def fit_status(assembly: Mapping[str, Any]) -> tuple[str, list[str]]:
    """``(FITTED, [])`` only when every placement and association is established, else ``(NOT FITTED, reasons)``."""
    reasons: list[str] = []
    members = [m for m in assembly.get("members") or [] if isinstance(m, Mapping)]
    plates = [p for p in assembly.get("plates") or [] if isinstance(p, Mapping)]
    placements = [p for p in assembly.get("placements") or [] if isinstance(p, Mapping)]
    if not members:
        reasons.append("NO MEMBER END IS RECORDED FOR THIS ASSEMBLY")
    if not plates:
        reasons.append("NO PLATE IS RECORDED TO FIT")
    by_end = {(str(p.get("run")), str(p.get("side"))): p for p in placements}
    for member in members:
        placement = by_end.get((str(member.get("run")), str(member.get("side"))))
        if placement is None:
            reasons.append(f"NO PLACEMENT FOR MEMBER {_label(member)}")
            continue
        for field in _PLACEMENT_FIELDS:
            if not _number(placement.get(field)):
                reasons.append(f"PLACEMENT OF {_label(member)}: {field.upper()} NOT ESTABLISHED")
        if not _text(placement.get("source")):
            reasons.append(f"PLACEMENT OF {_label(member)}: NO SOURCE DRAWING NAMED")
    runs = {str(m.get("run")) for m in members}
    for index, plate in enumerate(plates, start=1):
        name = _text(plate.get("part_id")) or f"PLATE {index}"
        owner = _text(plate.get("member_run"))
        if not owner:
            reasons.append(f"{name}: NOT ASSOCIATED WITH ANY MEMBER")
        elif owner not in runs:
            reasons.append(f"{name}: ASSOCIATED WITH {owner}, WHICH IS NOT A MEMBER OF THIS ASSEMBLY")
        if not _text(plate.get("contact_source")):
            reasons.append(f"{name}: NO CONTACT EVIDENCE")
    return (NOT_FITTED, reasons) if reasons else (FITTED, [])


def _row(assembly: Mapping[str, Any]) -> dict[str, Any]:
    members = [m for m in assembly.get("members") or [] if isinstance(m, Mapping)]
    status, reasons = fit_status(assembly)
    return {
        "drawing_number": str(assembly.get("drawing_number") or ""),
        "detail": str(assembly.get("number") or ""),
        "section": str(assembly.get("section") or ""),
        "members": [_label(m) for m in members],
        "member_end_count": len(members),
        "mark": NOT_ASSIGNED,
        "quantity": NOT_ESTABLISHED,
        "plate_records": len(assembly.get("plates") or []),
        "bolt_records": len(assembly.get("bolts") or []),
        "weld_records": len(assembly.get("welds") or []),
        "membership_basis": "MEMBER END EVIDENCE NAMES THE DETAIL",
        "fit_status": status,
        "fit_reasons": reasons,
        "status": STATUS_CANDIDATE,
    }


def _not_assembled(runs: Sequence[Mapping[str, Any]], assemblies: Sequence[Mapping[str, Any]],
                   connection_rows: Mapping[str, Any] | None) -> tuple[list[dict[str, str]], int]:
    joined = {(str(m.get("run")), str(m.get("side")).upper())
              for a in assemblies for m in a.get("members") or [] if isinstance(m, Mapping)}
    recorded = {str(r.get("detail") or "").split("/")[0].strip()
                for key in ("bolt_rows", "plate_rows", "weld_rows")
                for r in (connection_rows or {}).get(key, []) or [] if isinstance(r, Mapping)}
    listed: list[dict[str, str]] = []
    without_reference = 0
    for run in runs:
        for side in ("start", "end"):
            info = run.get(side) or {}
            number = detail_number(str(info.get("evidence") or ""))
            if not number:
                without_reference += 1
                continue
            if (str(run.get("instance")), side.upper()) in joined:
                continue
            if info.get("type") in (None, "UNKNOWN") or not info.get("basis"):
                reason = "END TYPE OR BASIS NOT ESTABLISHED, SO THE REFERENCE IS NOT USED"
            elif number not in recorded:
                reason = f"NO CONNECTION RECORD HELD FOR DETAIL {number}"
            else:
                reason = f"DETAIL {number} IS RECORDED ONLY AWAY FROM A MEMBER END"
            listed.append({"run": str(run.get("instance")), "side": side.upper(), "detail": number,
                           "reason": reason})
    return listed, without_reference


def build_assembly_register(
    assemblies: Sequence[Mapping[str, Any]], runs: Sequence[Mapping[str, Any]] = (),
    connection_rows: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The rows for the assembly schedule, the candidates left out with reasons, and a summary.

    Deliberately has no total quantity: the summary counts rows and member ends, never assemblies on the job.
    """
    rows = [_row(a) for a in assemblies]
    left_out, without_reference = _not_assembled(runs, assemblies, connection_rows)
    return {
        "rows": rows,
        "not_assembled": left_out,
        "ends_without_detail_reference": without_reference,
        "summary": {
            "assembly_rows": len(rows),
            "member_ends_listed": sum(r["member_end_count"] for r in rows),
            "fitted": sum(1 for r in rows if r["fit_status"] == FITTED),
            "not_fitted": sum(1 for r in rows if r["fit_status"] == NOT_FITTED),
            "candidates_not_assembled": len(left_out),
            "ends_without_detail_reference": without_reference,
        },
    }
