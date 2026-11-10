"""Bolt list: bolts by size and grade, and the bolt group at each member end that has a printed detail.

Built only from the connection rows the package already holds (bolts read from the design details, with their
statuses) and the end classification.  It adds no number the package does not hold:

* a bolt group is attached to a member end only when the end's type is on a used basis AND its evidence names the
  printed detail it came from (``Detail 32/S401 ...``); a guessed or inferred end gets no bolts;
* the quantity is the quantity printed on the detail ("per detail"); how many times each detail occurs is not
  established, so no job total is given;
* a hole size or grade filled from standard practice keeps its ASSUMED tag; bolt length needs the connected
  thicknesses and is always NOT ESTABLISHED here.
"""
from __future__ import annotations

import datetime
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _RED, _Canvas, _table, _wrap

__all__ = ["bolts_at_ends", "summarise_bolts", "render_bolt_list", "detail_number", "BOLT_LIST_NUMBER"]

BOLT_LIST_NUMBER = "SS-BLT-001"
_DETAIL = re.compile(r"^\s*Detail\s+(\d+)\s*/\s*(S\d+)", re.IGNORECASE)
_NOT = "NOT ESTABLISHED"


def detail_number(evidence: str) -> str | None:
    """The detail number an end's evidence opens with (``Detail 32/S401 bubble...`` -> ``32``), else None."""
    m = _DETAIL.match(str(evidence or ""))
    return m.group(1) if m else None


def _row_detail(row: Mapping[str, Any]) -> str:
    return str(row.get("detail") or "").split("/")[0].strip()


def _group_text(row: Mapping[str, Any]) -> str:
    qty = row.get("qty_per_detail")
    bolt = f"{row.get('size') or _NOT} {row.get('grade') or _NOT}"
    return f"{qty}-{bolt}" if qty is not None else f"{bolt}; QTY NOT ESTABLISHED"


def bolts_at_ends(ends: Mapping[str, Mapping[str, Any]], bolt_rows: Sequence[Mapping[str, Any]],
                  *, unknown: str = "UNKNOWN") -> list[dict[str, str]]:
    """Bolt groups for one run's two ends.  Only an end with a used type, a used basis and a named printed detail."""
    out: list[dict[str, str]] = []
    for side in ("start", "end"):
        info = ends.get(side) or {}
        if info.get("type") in (None, unknown) or not info.get("basis"):
            continue
        number = detail_number(str(info.get("evidence") or ""))
        if not number:
            continue
        for row in bolt_rows:
            if row.get("at_member_end") is False:
                continue  # the printed detail puts this bolt group somewhere other than the member end
            if _row_detail(row) == number:
                out.append({"side": side.upper(), "end_type": str(info["type"]), "detail": str(row.get("detail")),
                            "connection": str(row.get("connection_id")), "group": _group_text(row),
                            "hole": str(row.get("hole") or _NOT), "remarks": str(row.get("remarks") or "")})
    return out


def summarise_bolts(bolt_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per (size, grade, hole): how many connections, and the printed quantity on each detail."""
    groups: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for row in bolt_rows:
        key = (str(row.get("size") or _NOT), str(row.get("grade") or _NOT), str(row.get("hole") or _NOT))
        groups.setdefault(key, []).append(row)
    out = []
    for (size, grade, hole), rows in sorted(groups.items()):
        printed = [r for r in rows if r.get("qty_per_detail") is not None]
        out.append({"size": size, "grade": grade, "hole": hole, "connections": len(rows),
                    "with_printed_qty": len(printed),
                    "per_detail": "; ".join(f"{r.get('detail')}: {r['qty_per_detail']}" for r in printed) or "NONE PRINTED",
                    "details": ", ".join(sorted({str(r.get("detail")) for r in rows}))})
    return out


def render_bolt_list(path: str | Path, *, bolt_rows: Sequence[Mapping[str, Any]],
                     end_rows: Sequence[Mapping[str, str]], ends_without_detail: int,
                     package_id: str, project_id: str, issue_date: datetime.date,
                     drawing_number: str = BOLT_LIST_NUMBER, revision: str = "A") -> Path:
    """One A3 sheet: bolts by size/grade, then the bolt group at each member end with a printed detail."""
    if not bolt_rows:
        raise ValueError("no bolts to list")
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec draft bolt list")
    cv.rect(6, 6, 408, 285, width=1.2)
    cv.rect(9, 9, 402, 279, width=0.35)
    cv.text(14, 281, "BOLT LIST (DRAFT)", size=11, bold=True)
    cv.text(300, 281, f"DRAWING {drawing_number}", size=8, bold=True)
    cv.text(300, 276, f"REV {revision}   {issue_date.isoformat()}   SHEET 1 OF 1", size=7)
    cv.text(14, 274, BANNER_INCOMPLETE, size=10, bold=True, color=_RED)
    summary = summarise_bolts(bolt_rows)
    y = _table(cv, 14, 262, (32, 44, 36, 24, 30, 144, 78),
               ("SIZE", "GRADE", "HOLE (MM)", "CONNECTIONS", "WITH A PRINTED QTY", "PRINTED QUANTITY PER DETAIL", "DETAILS"),
               [(s["size"], s["grade"], s["hole"], str(s["connections"]), str(s["with_printed_qty"]), s["per_detail"][:150],
                 s["details"][:80]) for s in summary],
               title=f"A. BOLTS BY SIZE AND GRADE — {project_id}", size=6.2, line_mm=3.0)
    y -= 6
    y = _table(cv, 14, y, (20, 70, 28, 30, 110, 50, 40),
               ("RUN END", "END TYPE", "DETAIL", "CONNECTION", "BOLT GROUP AS PRINTED ON THE DETAIL", "HOLE (MM)", "BOLT LENGTH"),
               [(f"{r['run']} {r['side']}", r["end_type"], r["detail"], r["connection"], r["group"], r["hole"], _NOT)
                for r in end_rows] or [("NONE", "", "", "", "", "", "")],
               title="B. BOLT GROUP AT EACH MEMBER END THAT HAS A PRINTED DETAIL", size=6.2, line_mm=3.0)
    y -= 6
    for n, note in enumerate((
            "BOLT QUANTITIES ARE PER DETAIL AS PRINTED.  HOW MANY TIMES EACH DETAIL OCCURS ON THE JOB IS NOT ESTABLISHED, "
            "SO NO JOB TOTAL IS GIVEN.",
            f"{ends_without_detail} MEMBER ENDS HAVE NO PRINTED DETAIL OR NO IDENTIFIED TYPE: NO BOLTS ARE ASSIGNED TO THEM.",
            "BOLT LENGTH NEEDS THE THICKNESSES OF THE CONNECTED PARTS AND IS NOT ESTABLISHED FOR ANY BOLT.",
            "A HOLE MARKED ASSUMED R1 OR A GRADE MARKED ASSUMED R4 WAS FILLED FROM STATED STANDARD PRACTICE: CONFIRM AT "
            "ENGINEER APPROVAL.",
            f"PACKAGE {package_id}.  NOTHING ON THIS SHEET IS ENGINEER APPROVAL."), start=1):
        for line in _wrap(f"{n}. {note}", "Helvetica", 6.2, 385):
            cv.text(14, y, line, size=6.2)
            y -= 3.4
    cv.save()
    return Path(path)
