"""Fitting and assembly sheet: one member end as it meets its printed detail, with the parts attached to it.

WHAT IT IS
==========
A shop sheet for ONE printed connection detail at the end(s) of one or more member runs.  It pulls together what the
package already holds and puts it on one page:

* the section the detail lands on (end view, from the same cited profile the member sheet draws);
* each plate the connection record lists for that detail, drawn from its own established dimensions;
* the bolt group, any weld record, and which member ends the detail applies to, with the evidence quoted.

WHAT IT REFUSES TO DO
=====================
* A member end gets a sheet only when its end type is on a used basis AND the end's evidence opens with the printed
  detail number it came from (the same rule the bolt list uses).  An inferred or unidentified end gets none.
* A plate dimension that is not established is not drawn: the missing side is shown with break lines and
  NOT ESTABLISHED.  A plate with no established dimension is listed, not drawn.
* The plate is drawn BESIDE the section, never fitted to it: its position on the section, its orientation and the hole
  positions are not established, so none is drawn or implied.
* Welds are shown only from weld records.  A reading such as "6 FWAR" in the end evidence is quoted as a reading, never
  promoted to a weld size.
* Bolt length is NOT ESTABLISHED; hole sizes and grades keep their ASSUMED tags.
* Every sheet carries NOT FOR FABRICATION; nothing here is engineer approval.
"""
from __future__ import annotations

import datetime
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from reportlab.lib import colors

from app.cad_engine.bolt_list import _group_text, _row_detail, detail_number
from app.cad_engine.shop_member_sheet import _STANDARD_SCALES, _draw_end_view, profile_is_complete
from app.cad_engine.shop_part_sheet import (
    BANNER_INCOMPLETE,
    _BLUE,
    _RED,
    _Canvas,
    _dim_h,
    _dim_v,
    _scale_label,
    _table,
    _wrap,
)

__all__ = ["ASSEMBLY_PREFIX", "assemblies_from_manifest", "render_assembly_sheet"]

ASSEMBLY_PREFIX = "SS-ASM"
_NOT = "NOT ESTABLISHED"
_EVIDENCE_DETAIL = re.compile(r"^\s*Detail\s+(\d+\s*/\s*S\d+)", re.IGNORECASE)
_MAX_PLATES_DRAWN = 3
_MAX_ROWS = 6
_UNUSUAL_BOLT_MM = 36.0   # flag only; a bolt larger than M36 is rare in building steelwork


def _bolt_diameter(size: Any) -> float | None:
    m = re.match(r"^\s*M\s*(\d+(?:\.\d+)?)\s*$", str(size or ""), re.IGNORECASE)
    return float(m.group(1)) if m else None


def _num(value: Any) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _same_detail(row: Mapping[str, Any], number: str) -> bool:
    return _row_detail(row) == number


def assemblies_from_manifest(
    runs: Sequence[Mapping[str, Any]], connection_rows: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """One assembly per (printed detail number, section) that a used member end points at.

    ``runs`` is the member-run manifest's ``runs`` list: each has ``instance``, ``section``, ``start`` / ``end``
    (``type``, ``basis``, ``evidence``) and ``end_view`` (``drawn`` and, when drawn, ``profile``).  Returns [] when
    there are no connection rows: with nothing recorded for a detail there is nothing to assemble.
    """
    rows = connection_rows or {}
    bolts, plates, welds = rows.get("bolt_rows", []), rows.get("plate_rows", []), rows.get("weld_rows", [])
    if not (bolts or plates or welds):
        return []
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        for side in ("start", "end"):
            info = run.get(side) or {}
            if info.get("type") in (None, "UNKNOWN") or not info.get("basis"):
                continue
            number = detail_number(str(info.get("evidence") or ""))
            if not number:
                continue
            matched = [r for r in (*bolts, *plates, *welds) if _same_detail(r, number)]
            if not matched:
                continue
            key = (number, str(run.get("section")))
            group = groups.setdefault(key, {
                "number": number, "section": str(run.get("section")), "members": [], "profile": None,
                "read_as": None, "bolts": [], "plates": [], "welds": [],
            })
            group["members"].append({
                "run": str(run.get("instance")), "side": side.upper(), "end_type": str(info["type"]),
                "basis": str(info["basis"]), "evidence": str(info.get("evidence") or "")})
            view = run.get("end_view") or {}
            if group["profile"] is None and view.get("drawn") and view.get("profile"):
                group["profile"] = dict(view["profile"])
                group["read_as"] = view.get("read_as")
    out: list[dict[str, Any]] = []
    seen_numbers: dict[str, int] = {}
    for (number, _), group in sorted(groups.items(), key=lambda kv: (int(kv[0][0]), kv[0][1])):
        here = [dict(r) for r in (*bolts, *plates, *welds) if _same_detail(r, number)]
        group["elsewhere"] = [r for r in here if r.get("at_member_end") is False]
        group["bolts"] = [dict(r) for r in bolts if _same_detail(r, number) and r.get("at_member_end") is not False]
        group["plates"] = [dict(r) for r in plates if _same_detail(r, number) and r.get("at_member_end") is not False]
        group["welds"] = [dict(r) for r in welds if _same_detail(r, number) and r.get("at_member_end") is not False]
        seen_numbers[number] = seen_numbers.get(number, 0) + 1
        suffix = "" if seen_numbers[number] == 1 else f"-{seen_numbers[number]}"
        group["drawing_number"] = f"{ASSEMBLY_PREFIX}-D{number}{suffix}"
        out.append(group)
    return out


def _denominator(heights: Sequence[float], total_width: float, h_limit: float = 80.0, w_limit: float = 190.0) -> float:
    for d in _STANDARD_SCALES:
        if (not heights or max(heights) / d <= h_limit) and total_width / d <= w_limit:
            return float(d)
    return float(_STANDARD_SCALES[-1])


def _break_lines(cv: _Canvas, x: float, y: float, w: float, h: float, *, vertical: bool) -> None:
    """Two red break marks across a plate side whose size is not established."""
    for f in (0.45, 0.55):
        if vertical:
            cv.line(x + w * f - 1.5, y - 2, x + w * f + 1.5, y + h + 2, width=0.6, color=_RED)
        else:
            cv.line(x - 2, y + h * f - 1.5, x + w + 2, y + h * f + 1.5, width=0.6, color=_RED)


def render_assembly_sheet(
    assembly: Mapping[str, Any], path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, general_notes: Sequence[tuple[str, str]] = (), revision: str = "A",
) -> Path:
    """Render one assembly (from ``assemblies_from_manifest``) as an A3 sheet."""
    members = assembly["members"]
    profile = assembly.get("profile")
    drawn_profile = profile if profile_is_complete(profile) else None
    plates = assembly["plates"]
    cv = _Canvas(path)
    number = assembly["number"]
    label = _evidence_label(assembly) or f"{number}"
    cv.c.setTitle(f"SteelSpec draft assembly detail {label}")
    cv.rect(6, 6, 408, 285, width=1.2)
    cv.rect(9, 9, 402, 279, width=0.35)
    section = assembly["section"]
    cv.text(14, 281, f"FITTING / ASSEMBLY — DETAIL {label} — {section}", size=11, bold=True)
    cv.text(300, 281, f"DRAWING {assembly['drawing_number']}", size=8, bold=True)
    cv.text(300, 276, f"REV {revision}   {issue_date.isoformat()}", size=7)
    cv.text(14, 274, BANNER_INCOMPLETE, size=10, bold=True, color=_RED)

    # ------------------------------------------------------------------ views
    sized = [(_num(p.get("width")), _num(p.get("length"))) for p in plates[:_MAX_PLATES_DRAWN]]
    heights = [float(drawn_profile["depth"])] if drawn_profile else []
    heights += [v for pair in sized for v in pair if v]
    widths = ([float(drawn_profile["width"])] if drawn_profile else [])
    widths += [pair[0] or pair[1] or 60.0 for pair in sized if pair != (None, None)]
    gap_mm = 22.0
    total_w = sum(widths) + gap_mm * max(len(widths) - 1, 0) * 1.0
    denominator = _denominator(heights or [100.0], total_w)
    scale = 1.0 / denominator
    base_y = 205.0
    cursor_x = 40.0
    cv.text(14, 258, f"VIEWS   SCALE {_scale_label(denominator)}   (SECTION AND PLATE FACES SIDE BY SIDE, NOT FITTED)",
            size=8.5, bold=True)
    if drawn_profile:
        w, d = float(drawn_profile["width"]) * scale, float(drawn_profile["depth"]) * scale
        cx = cursor_x + w / 2
        _draw_end_view(cv, drawn_profile, cx, base_y, scale)
        _dim_v(cv, base_y - d / 2, base_y + d / 2, cx - w / 2 - 10, f"{drawn_profile['depth']:g}", ref_x=cx - w / 2)
        _dim_h(cv, cx - w / 2, cx + w / 2, base_y + d / 2 + 8, f"{drawn_profile['width']:g}", ref_y=base_y + d / 2)
        cv.text_c(cx, base_y - d / 2 - 9, f"SECTION {assembly.get('read_as') or section}", size=7, bold=True)
        cv.text_c(cx, base_y - d / 2 - 13.5, "END VIEW, SCHEMATIC", size=5.5)
        cursor_x += w + gap_mm
    else:
        cv.text(cursor_x, base_y, "SECTION PROFILE NOT RESOLVED — NOT DRAWN", size=8, bold=True, color=_RED)
        cursor_x += 70.0
    for plate, (pw, pl) in zip(plates[:_MAX_PLATES_DRAWN], sized):
        part = str(plate.get("part_id") or "PART")
        if pw is None and pl is None:
            cv.text(cursor_x, base_y, f"{part}: NO ESTABLISHED SIZE — NOT DRAWN", size=6.5, bold=True, color=_RED)
            cursor_x += 60.0
            continue
        ref_h = float(drawn_profile["depth"]) if drawn_profile else 100.0
        draw_w_mm = pw if pw else (pl if pl and not pw else 60.0)
        draw_h_mm = pl if pl else ref_h
        w, h = draw_w_mm * scale, draw_h_mm * scale
        x0, y0 = cursor_x, base_y - h / 2
        cv.rect(x0, y0, w, h, width=1.0)
        if pw is None:
            _break_lines(cv, x0, y0, w, h, vertical=True)
        if pl is None:
            _break_lines(cv, x0, y0, w, h, vertical=False)
        if pw is not None:
            _dim_h(cv, x0, x0 + w, y0 + h + 8, f"{pw:g}", ref_y=y0 + h)
        else:
            cv.text_c(x0 + w / 2, y0 + h + 8, "WIDTH NOT ESTABLISHED", size=5.5, bold=True, color=_RED)
        if pl is not None:
            _dim_v(cv, y0, y0 + h, x0 - 8, f"{pl:g}", ref_x=x0)
        else:
            cv.text_c(x0 + w / 2, y0 - 4.5, "LENGTH NOT ESTABLISHED", size=5.5, bold=True, color=_RED)
        thk = _num(plate.get("thickness"))
        cv.text_c(x0 + w / 2, y0 - 9.5, f"{part}  {plate.get('type') or ''}  " + (f"{thk:g} PL" if thk else f"THK {_NOT}"),
                  size=6.2, bold=True)
        cv.text_c(x0 + w / 2, y0 - 13.8, "FACE VIEW; HOLES AND POSITION NOT ESTABLISHED", size=5.0, color=_BLUE)
        cursor_x += w + gap_mm
    if len(plates) > _MAX_PLATES_DRAWN:
        cv.text(14, 163, f"{len(plates) - _MAX_PLATES_DRAWN} MORE PART(S) ARE LISTED IN TABLE A BUT NOT DRAWN.", size=6.5,
                bold=True, color=_RED)

    # --------------------------------------------- the register's reading of each end (quoted, not a part record)
    ry = 148.0
    cv.text(14, ry, "READING OF THE DETAIL AT EACH MEMBER END (QUOTED FROM THE REGISTER; NOT A PART RECORD)", size=7.5, bold=True)
    cv.line(14, ry - 1.4, 226, ry - 1.4, width=0.5)
    ry -= 5.0
    quoted: list[tuple[str, str]] = []
    for m in members:
        if (m["side"], m["evidence"]) not in quoted:
            quoted.append((m["side"], m["evidence"]))
    for side, evidence in quoted[:4]:
        who = ", ".join(f"{m['run']}" for m in members if m["side"] == side and m["evidence"] == evidence)
        for line in _wrap(f"{who} {side}: {evidence}", "Helvetica", 6.0, 210):
            cv.text(14, ry, line, size=6.0)
            ry -= 2.9
        ry -= 0.8

    # ----------------------------------------------------------------- right tables
    tx, y = 232.0, 262.0
    rows_a = [(str(p.get("part_id")), str(p.get("type") or ""), str(p.get("thickness")), str(p.get("width")),
               str(p.get("length")), str(p.get("grade"))) for p in plates[:_MAX_ROWS]] or [("NONE RECORDED", "", "", "", "", "")]
    y = _table(cv, tx, y, (28, 30, 22, 22, 22, 54), ("PART", "TYPE", "THK", "WIDTH", "LENGTH", "GRADE"), rows_a,
               title="TABLE A — PARTS AT THIS DETAIL (CONNECTION RECORD; SEE THEIR PLATE SHEETS)", size=5.8)
    y -= 4
    rows_b = [(str(b.get("connection_id")), _group_text(b), str(b.get("hole")), "BOLT LENGTH " + _NOT)
              for b in assembly["bolts"][:_MAX_ROWS]] or [("NONE RECORDED", "", "", "")]
    y = _table(cv, tx, y, (26, 58, 40, 54), ("CONNECTION", "BOLT GROUP AS PRINTED", "HOLE (MM)", "LENGTH"), rows_b,
               title="TABLE B — BOLTS", size=5.8)
    y -= 4
    rows_c = [(str(w.get("connection_id")), str(w.get("type")), str(w.get("size")), str(w.get("length")))
              for w in assembly["welds"][:_MAX_ROWS]] or [("NO WELD RECORD FOR THIS DETAIL", "", "", "")]
    y = _table(cv, tx, y, (50, 40, 44, 44), ("CONNECTION", "TYPE", "SIZE", "LENGTH"), rows_c,
               title="TABLE C — WELDS (FROM WELD RECORDS ONLY)", size=5.8)
    y -= 4
    rows_d = [(f"{m['run']} {m['side']}", m["end_type"], m["basis"]) for m in members[:_MAX_ROWS]]
    y = _table(cv, tx, y, (40, 78, 60), ("MEMBER END", "END TYPE", "BASIS"), rows_d,
               title="TABLE D — MEMBER ENDS THIS DETAIL APPLIES TO", size=5.8)
    if len(members) > _MAX_ROWS:
        cv.text(tx, y - 1.5, f"+ {len(members) - _MAX_ROWS} MORE MEMBER END(S) NOT LISTED", size=5.8, bold=True, color=_RED)

    # -------------------------------------------------------------------- notes
    notes = [
        "ALL DIMENSIONS IN MILLIMETRES.",
        "THE SECTION AND EACH PLATE FACE ARE DRAWN SIDE BY SIDE.  THE PLATE'S POSITION ON THE SECTION, ITS ORIENTATION AND "
        "ITS HOLE POSITIONS ARE NOT ESTABLISHED, SO NONE IS DRAWN OR IMPLIED.",
        "A PLATE SIDE SHOWN WITH RED BREAK MARKS HAS NO ESTABLISHED DIMENSION; THE DRAWN SIZE THERE IS ONLY A PLACEHOLDER.",
        "WELDS ARE SHOWN ONLY FROM WELD RECORDS.  A WELD MENTIONED IN THE QUOTED READING ABOVE IS A READING, NOT A WELD SIZE "
        "(TABLE C).",
        "BOLT LENGTH IS NOT ESTABLISHED.  A HOLE MARKED ASSUMED R1 OR A GRADE MARKED ASSUMED R4 WAS FILLED FROM STATED "
        "STANDARD PRACTICE: CONFIRM AT ENGINEER APPROVAL.",
    ]
    if drawn_profile:
        notes.append("SECTION DIMENSIONS ARE PUBLISHED CATALOGUE VALUES FOR THE DESIGNATION"
                     + (f" (READ AS {assembly['read_as']}, ASSUMED)" if assembly.get("read_as") else "")
                     + ", NOT READ FROM THE DESIGN DRAWINGS.")
    printed = _evidence_label(assembly)
    record_labels = sorted({str(r.get("detail")) for r in (*assembly["bolts"], *assembly["plates"], *assembly["welds"])})
    if printed and record_labels and printed.replace(" ", "") not in {x.replace(" ", "") for x in record_labels}:
        notes.append(f"THE END READING CITES THIS DETAIL AS {printed}; THE CONNECTION RECORD HOLDS IT AS "
                     f"{', '.join(record_labels)}.  SAME DETAIL NUMBER, DIFFERENT SHEET REFERENCE (ONE MAY BE THE SHEET THE "
                     "DETAIL IS DRAWN ON, THE OTHER THE SHEET IT IS CUT FROM).")
    for other in assembly.get("elsewhere", []):
        what = other.get("part_id") or (f"{other.get('connection_id')} weld {other.get('size')}" if "size_status" in other
                                        else f"{other.get('connection_id')} {_group_text(other)}")
        where = other.get("location") or other.get("type") or "ELSEWHERE ON THE DETAIL"
        notes.append(f"ALSO ON THIS DETAIL BUT NOT AT THIS MEMBER END: {what} — {where}.")
    for r in (*assembly["bolts"], *assembly["plates"], *assembly["welds"]):
        fix = r.get("corrected")
        if fix:
            notes.append(f"{r.get('part_id') or r.get('connection_id')}: RE-READ {fix.get('read_on')} FROM {fix.get('source')} "
                         f"BY {fix.get('read_by')} — {fix.get('reason')} CONFIRM.")
    for b in assembly["bolts"]:
        size = _bolt_diameter(b.get("size"))
        if size is not None and size > _UNUSUAL_BOLT_MM:
            notes.append(f"BOLT SIZE {b.get('size')} IN {b.get('connection_id')} IS UNUSUALLY LARGE FOR A STRUCTURAL "
                         "CONNECTION OF THIS KIND: CHECK THE PRINTED DETAIL BEFORE RELYING ON IT.  THE VALUE IS UNCHANGED.")
    for text, citation in general_notes:
        notes.append(f"{text} [{citation}]")
    notes.append(f"PACKAGE {package_id}.  NOTHING ON THIS SHEET IS ENGINEER APPROVAL AND FABRICATION MARKS ARE NOT ASSIGNED.")
    cv.text(14, 84, "GENERAL NOTES", size=7.5, bold=True)
    cv.line(14, 82.6, 226, 82.6, width=0.5)
    cursor = 79.0
    for index, note in enumerate(notes, start=1):
        for line in _wrap(f"{index}. {note}", "Helvetica", 6.0, 210):
            cv.text(14, cursor, line, size=6.0)
            cursor -= 2.9
        cursor -= 0.8

    # -------------------------------------------------------------- title block
    bx, by, bw, bh = 232.0, 10.0, 178.0, 52.0
    cv.rect(bx, by, bw, bh, width=0.7)
    block = [("PROJECT", project_id), ("PACKAGE", package_id), ("ASSEMBLY", f"DETAIL {label}   {section}"),
             ("MEMBER ENDS", ", ".join(f"{m['run']} {m['side']}" for m in members)[:70]),
             ("FABRICATION MARK", "NOT ASSIGNED"), ("STATUS", BANNER_INCOMPLETE)]
    step = bh / (len(block) + 0.5)
    cursor = by + bh - step * 0.8
    for name, value in block:
        cv.text(bx + 2, cursor, name, size=5.8, bold=True)
        cv.text(bx + 40, cursor, _wrap(str(value), "Helvetica", 6.4, bw - 44)[0], size=6.4,
                color=_RED if name == "STATUS" else colors.black)
        cursor -= step
    cv.save()
    return Path(path)


def _evidence_label(assembly: Mapping[str, Any]) -> str | None:
    """The detail as the register's evidence prints it (``38/S101``), when the members agree."""
    labels = {m.group(1).replace(" ", "") for member in assembly["members"]
              if (m := _EVIDENCE_DETAIL.match(member["evidence"]))}
    return labels.pop() if len(labels) == 1 else (" / ".join(sorted(labels)) or None)
