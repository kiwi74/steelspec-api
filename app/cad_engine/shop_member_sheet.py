"""Shop-style member sheet (A3 landscape) for a single beam or column.

Opt-in renderer for a :class:`~app.cad_engine.drawing_production_engine.MemberDrawingModel`.
It reuses the drawing helpers of :mod:`app.cad_engine.shop_part_sheet`.

Truthfulness rules (same as the part sheet):

* A length is drawn to scale and dimensioned only when the model carries an established
  length.  Otherwise the elevation is a symbolic, broken member marked LENGTH NOT
  ESTABLISHED — never a guessed length.
* The end view is drawn from catalogue section dimensions only when every dimension is
  present; otherwise a note says the profile is not resolved.
* Orientation, grade, quantity and fabrication mark are shown as NOT ESTABLISHED when they
  are, and listed in the OPEN ITEMS table.
* The review banner stays until nothing but the engineer's approval is open.
* A section designation that was read from shorthand under practice rule R11 (pass the
  ``DesignationResolution`` as ``section_resolution``) is listed in a TABLE A of assumptions
  and shown in Table C as "printed (read as resolved, R11)"; the printed text stays the FACT.
* A length that was only SCALED from a design plan (not printed, not confirmed) may be
  passed as ``scaled_length``.  It is drawn to scale but dimensioned in brackets with a
  "~", shown in Table C as SCALED_UNCONFIRMED and listed in Table B, and it keeps the
  NOT FOR FABRICATION banner on.  An established ``model.length_mm`` always wins.
"""
from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from reportlab.lib import colors

from app.cad_engine.shop_part_sheet import (
    BANNER_INCOMPLETE,
    STAMP_FOR_APPROVAL,
    _BLUE,
    _RED,
    _Canvas,
    _dim_h,
    _dim_v,
    _scale_label,
    _table,
    _wrap,
    open_items,
)

__all__ = ["member_issue_status", "render_shop_member_sheet", "profile_is_complete"]

_STANDARD_SCALES = (1, 2, 2.5, 4, 5, 10, 20, 50, 100)


def profile_is_complete(profile: Mapping[str, Any] | None) -> bool:
    if not profile:
        return False
    keys = ("depth", "width", "flange_thickness", "web_thickness")
    shape = str(profile.get("shape") or "")
    if shape == "TUBE":
        d, w, t = profile.get("depth"), profile.get("width"), profile.get("wall_thickness")
        return (all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (d, w, t))
                and 2 * t < min(d, w))
    if shape in ("I", "CHANNEL"):
        return all(isinstance(profile.get(k), (int, float)) and profile[k] > 0
                   for k in keys)
    return False


def _valid_scaled(scaled_length: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not scaled_length:
        return None
    value = scaled_length.get("length_mm")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise ValueError("scaled_length needs a positive numeric length_mm")
    return dict(scaled_length)


def member_issue_status(model: Any, scaled_length: Mapping[str, Any] | None = None) -> str:
    remaining = [row for row in open_items(model) if row[0] != "approval"]
    if remaining or (_valid_scaled(scaled_length) and not model.length_mm):
        return BANNER_INCOMPLETE
    return STAMP_FOR_APPROVAL


def _scale_for(extent_mm: float, limit_mm: float) -> float:
    for denominator in _STANDARD_SCALES:
        if extent_mm / denominator <= limit_mm:
            return float(denominator)
    return float(_STANDARD_SCALES[-1])


def _draw_end_view(cv: _Canvas, profile: Mapping[str, Any], cx: float, cy: float,
                   scale: float) -> None:
    depth, width = float(profile["depth"]), float(profile["width"])
    if profile["shape"] == "TUBE":
        wall = float(profile["wall_thickness"]) * scale
        d, w = depth * scale, width * scale
        left, bottom = cx - w / 2, cy - d / 2
        cv.rect(left, bottom, w, d, width=0.8)
        cv.rect(left + wall, bottom + wall, w - 2 * wall, d - 2 * wall, width=0.8)
        cv.line(cx - w / 2 - 6, cy, cx + w / 2 + 6, cy, width=0.2, dash=(4, 1, 1, 1))
        return
    tf, tw = float(profile["flange_thickness"]), float(profile["web_thickness"])
    d, w, f, t = depth * scale, width * scale, tf * scale, tw * scale
    left, bottom = cx - w / 2, cy - d / 2
    if profile["shape"] == "I":
        points = [
            (left, bottom), (left + w, bottom), (left + w, bottom + f),
            (cx + t / 2, bottom + f), (cx + t / 2, bottom + d - f),
            (left + w, bottom + d - f), (left + w, bottom + d), (left, bottom + d),
            (left, bottom + d - f), (cx - t / 2, bottom + d - f),
            (cx - t / 2, bottom + f), (left, bottom + f),
        ]
    else:  # channel: web on the left, flanges to the right
        points = [
            (left, bottom), (left + w, bottom), (left + w, bottom + f),
            (left + t, bottom + f), (left + t, bottom + d - f),
            (left + w, bottom + d - f), (left + w, bottom + d), (left, bottom + d),
        ]
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        cv.line(x1, y1, x2, y2, width=0.8)
    cv.line(cx - w / 2 - 6, cy, cx + w / 2 + 6, cy, width=0.2, dash=(4, 1, 1, 1))


def render_shop_member_sheet(
    model: Any, path: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date,
    general_notes: Sequence[tuple[str, str]] = (),
    profile: Mapping[str, Any] | None = None,
    scaled_length: Mapping[str, Any] | None = None,
    section_resolution: Any = None,
    ends: Mapping[str, Any] | None = None,
    end_bolts: Sequence[Mapping[str, str]] = (),
) -> Path:
    """Render ``model`` (a member drawing model) as a shop-style A3 sheet.

    ``ends`` (optional) adds TABLE D, the two ends and the cut-length arithmetic, and S / E tags on the
    elevation.  It is ``{"start": {...}, "end": {...}, "grid_length_mm", "cut_length_mm", "arithmetic",
    "reason"}`` where each end has ``type``, ``basis`` and ``deduction_mm`` (any may be None).  Nothing in it
    is used to compute anything here; it is only printed.
    """
    length = model.length_mm if model.length_mm else None
    scaled = None if length else _valid_scaled(scaled_length)
    draw_len = length or (scaled["length_mm"] if scaled else None)
    status = member_issue_status(model, scaled)
    cv = _Canvas(path)
    section = model.section or "SECTION NOT ESTABLISHED"
    resolution = section_resolution if getattr(section_resolution, "is_assumption", False) else None
    section_value = (f"{section} (read as {resolution.resolved}, {resolution.rule_id})"
                     if resolution else section)

    cv.rect(6, 6, 408, 285, width=1.2)
    cv.rect(9, 9, 402, 279, width=0.35)
    cv.text(14, 281, f"MEMBER {model.source_mark} — {section}", size=11, bold=True)
    cv.text(300, 281, f"DRAWING {model.drawing_number}", size=8, bold=True)
    cv.text(300, 276, f"REV {model.revision}   {issue_date.isoformat()}", size=7)
    cv.text(14, 274, status, size=10, bold=True,
            color=_RED if status == BANNER_INCOMPLETE else _BLUE)

    # ---------------------------------------------------------------- elevation
    ex, ey = 40.0, 205.0
    depth = float(profile["depth"]) if profile_is_complete(profile) else 200.0
    if draw_len:
        denominator = _scale_for(draw_len, 170.0)
        scale = 1.0 / denominator
        span = draw_len * scale
        cv.text(ex - 24, ey + 28, f"ELEVATION   SCALE {_scale_label(denominator)}",
                size=8.5, bold=True)
        bar_h = max(depth * scale, 2.0)
        cv.rect(ex, ey, span, bar_h, width=1.0)
        if scaled:
            _dim_h(cv, ex, ex + span, ey - 8, f"~{draw_len:g}", ref_y=ey, bracket=True)
            cv.text(ex, ey - 16,
                    "LENGTH SCALED FROM THE DESIGN PLAN — NOT PRINTED, NOT CONFIRMED",
                    size=6.5, bold=True, color=_RED)
            cv.text(ex, ey - 21, "(SEE TABLE C AND GENERAL NOTES)", size=6.0)
        else:
            _dim_h(cv, ex, ex + span, ey - 8, f"{length:g}", ref_y=ey)
            cv.text(ex, ey - 16, "LENGTH: AS ESTABLISHED (SEE TABLE C)", size=6.0)
    else:
        span, bar_h = 150.0, 14.0
        cv.text(ex - 24, ey + 28, "ELEVATION   NOT TO SCALE", size=8.5, bold=True)
        cv.rect(ex, ey, span, bar_h, width=1.0)
        for x in (ex + span * 0.45, ex + span * 0.55):  # break lines
            cv.line(x - 1.5, ey - 2, x + 1.5, ey + bar_h + 2, width=0.6, color=_RED)
        cv.text_c(ex + span / 2, ey - 8, "LENGTH NOT ESTABLISHED", size=8, bold=True,
                  color=_RED)
        cv.text_c(ex + span / 2, ey - 13,
                  "(no span or grid dimension has been read for this member)", size=6)
    cv.text(ex, ey + bar_h + 3, f"{section}", size=7.5, bold=True)
    if ends:
        cv.text(ex - 5, ey + bar_h / 2 - 1, "S", size=7, bold=True)
        cv.text(ex + span + 1.5, ey + bar_h / 2 - 1, "E", size=7, bold=True)

    # ----------------------------------------------------------------- end view
    vx, vy = 80.0, 140.0
    if profile_is_complete(profile):
        denominator = _scale_for(float(profile["depth"]), 70.0)
        cv.text(ex - 24, vy + 40, f"END VIEW   SCALE {_scale_label(denominator)}",
                size=8.5, bold=True)
        _draw_end_view(cv, profile, vx, vy, 1.0 / denominator)
        scale = 1.0 / denominator
        _dim_v(cv, vy - profile["depth"] * scale / 2, vy + profile["depth"] * scale / 2,
               vx - profile["width"] * scale / 2 - 10, f"{profile['depth']:g}",
               ref_x=vx - profile["width"] * scale / 2)
        _dim_h(cv, vx - profile["width"] * scale / 2, vx + profile["width"] * scale / 2,
               vy - profile["depth"] * scale / 2 - 8, f"{profile['width']:g}",
               ref_y=vy - profile["depth"] * scale / 2)
        lx = vx + float(profile["width"]) * scale / 2 + 6  # label column clear of the drawn section
        if profile["shape"] == "TUBE":
            cv.text(lx, vy + 10, f"WALL {profile['wall_thickness']:g}", size=6.5)
            cv.text(lx, vy + 5, "FROM THE PRINTED DESIGNATION;", size=5.5, color=_BLUE)
            cv.text(lx, vy + 1.5, "CORNER RADII NOT SHOWN", size=5.5, color=_BLUE)
        else:
            cv.text(lx, vy + 10,
                    f"tf {profile['flange_thickness']:g}   tw {profile['web_thickness']:g}",
                    size=6.5)
            cv.text(lx, vy + 5, "SECTION DIMENSIONS FROM CATALOGUE (SEE NOTES)",
                    size=5.5, color=_BLUE)
    else:
        cv.text(ex - 24, vy + 40, "END VIEW", size=8.5, bold=True)
        cv.text(ex, vy + 20, "SECTION PROFILE NOT RESOLVED — NOT DRAWN", size=8,
                bold=True, color=_RED)
        cv.text(ex, vy + 14, "(catalogue dimensions for this designation are incomplete)",
                size=6)

    # ------------------------------------------------------------ right tables
    tx = 232.0
    y = 262.0
    quantity = model.quantity if model.quantity is not None else "NOT ESTABLISHED"
    rows = [
        ("SECTION", section_value, "FACT" if model.section else "NOT_ESTABLISHED"),
        ("MEMBER TYPE", model.member_type or "NOT ESTABLISHED",
         "FACT" if model.member_type else "NOT_ESTABLISHED"),
        ("LENGTH",
         f"{length:g} mm" if length
         else (f"~{scaled['length_mm']:g} mm (scaled)" if scaled else "NOT ESTABLISHED"),
         "FACT" if length else ("SCALED_UNCONFIRMED" if scaled else "NOT_ESTABLISHED")),
        ("GRADE", model.grade or "NOT ESTABLISHED",
         "FACT" if model.grade else "NOT_ESTABLISHED"),
        ("QUANTITY", quantity, "FACT" if model.quantity is not None else "NOT_ESTABLISHED"),
        ("ORIENTATION", str(model.orientation) if model.orientation is not None
         else "NOT ESTABLISHED", "FACT" if model.orientation is not None
         else "NOT_ESTABLISHED"),
        ("CONNECTION DETAIL", model.detail_reference or "NOT STATED",
         "FACT" if model.detail_reference else "NOT_ESTABLISHED"),
    ]
    y = _table(cv, tx, y, (36, 80, 62), ("PROPERTY", "VALUE", "STATUS"), rows,
               title="TABLE C — MEMBER PROPERTIES (AS ESTABLISHED FROM THE DESIGN DRAWINGS)")
    y -= 5
    if resolution:
        y = _table(cv, tx, y, (28, 46, 104), ("FIELD", "RULE", "ASSUMPTION"),
                   [("section", f"{resolution.rule_id} ASSUMED",
                     f"{resolution.printed} read as {resolution.resolved}: "
                     f"{resolution.reason}. {resolution.review_requirement}.")],
                   title="TABLE A — ASSUMPTIONS (STANDARD PRACTICE, FLAGGED FOR APPROVAL)")
        y -= 5
    items = list(open_items(model))
    if scaled:
        tol = scaled.get("tolerance_mm")
        items = [row for row in items if row[0] not in ("length", "length_mm")]
        items.append((
            "length", "SCALED_UNCONFIRMED",
            "Length measured from the design plan against the grid"
            + (f", about +/-{tol:g} mm per end" if isinstance(tol, (int, float)) else "")
            + "; not a printed dimension. Confirm before fabrication."))
    if items:
        y = _table(cv, tx, y, (28, 46, 104), ("FIELD", "STATUS", "STATEMENT"), items,
                   title="TABLE B — OPEN ITEMS (NOT ESTABLISHED / CONFLICTED)")

    if ends:
        y -= 5
        rows_d = []
        for label, key in (("START (S)", "start"), ("END (E)", "end")):
            info = ends.get(key) or {}
            ded = info.get("deduction_mm")
            rows_d.append((label, str(info.get("type") or "NOT IDENTIFIED"),
                           str(info.get("basis") or "—"),
                           "NOT GIVEN YET" if ded is None else f"{ded:g} mm"))
        grid = ends.get("grid_length_mm")
        rows_d.append(("GRID LENGTH", f"~{grid:g} mm" if grid else "NOT READ", "SCALED_UNCONFIRMED" if grid else "—",
                       "scaled from the plan"))
        cut = ends.get("cut_length_mm")
        rows_d.append(("CUT LENGTH", f"~{cut:g} mm" if cut else "NOT ESTABLISHED",
                       "SCALED_UNCONFIRMED" if cut else "—",
                       str(ends.get("arithmetic") or ends.get("reason") or "")))
        y = _table(cv, tx, y, (28, 50, 36, 64), ("ITEM", "END TYPE / VALUE", "BASIS", "DEDUCTION / HOW"), rows_d,
                   title="TABLE D — ENDS AND CUT LENGTH (GRID LENGTH LESS THE DEDUCTION AT EACH END)")

    if end_bolts:
        y -= 5
        y = _table(cv, tx, y, (16, 38, 20, 62, 42), ("END", "END TYPE", "DETAIL", "BOLT GROUP AS PRINTED", "HOLE (MM)"),
                   [(b["side"], b["end_type"], b["detail"], b["group"], b["hole"]) for b in end_bolts],
                   title="TABLE E — BOLTS AT THE ENDS (FROM THE PRINTED DETAIL AT EACH END; LENGTH NOT ESTABLISHED)")

    # ------------------------------------------------------------------- notes
    notes = [
        "ALL DIMENSIONS IN MILLIMETRES.",
        f"SOURCE: {'; '.join(model.citations) if model.citations else 'NOT RECORDED'}.",
        f"DESIGN MARK {model.source_mark}; FABRICATION MARK NOT ASSIGNED.",
    ]
    if profile_is_complete(profile):
        if profile.get("shape") == "TUBE":
            notes.append("END VIEW DIMENSIONS ARE THE SIZE AND WALL PRINTED IN THE DESIGNATION; "
                         "CORNER RADII ARE NOT DRAWN AND THE WALL IS NOT CHECKED AGAINST A CATALOGUE.")
        else:
            notes.append("END VIEW DIMENSIONS ARE PUBLISHED CATALOGUE VALUES FOR THE DESIGNATION, "
                         "NOT READ FROM THE DESIGN DRAWINGS.")
        notes.append("END VIEW IS SCHEMATIC: THE SECTION'S ORIENTATION IN THE STRUCTURE IS "
                     "NOT ESTABLISHED" + (" (SEE TABLE C)." if model.orientation is None
                                          else "."))
    if resolution:
        notes.append(f"SECTION DESIGNATION: {resolution.note_text()}. SOURCE: "
                     f"{resolution.source_citation}.")
    if scaled:
        confidence = scaled.get("confidence")
        notes.append(
            "LENGTH ~" + f"{scaled['length_mm']:g}" + " MM IS SCALED FROM "
            + str(scaled.get("source") or "THE DESIGN PLAN") + ", NOT A PRINTED DIMENSION"
            + (f" (READING CONFIDENCE {confidence})" if confidence else "")
            + ". DESIGN SHEETS STATE DO NOT SCALE. A CUT LENGTH ALSO NEEDS END DETAILS, "
            "WHICH ARE NOT ESTABLISHED.")
    for text, citation in general_notes:
        notes.append(f"{text} [{citation}]")
    cv.text(14, 84, "GENERAL NOTES", size=7.5, bold=True)
    cv.line(14, 82.6, 226, 82.6, width=0.5)
    cursor = 79.0
    for index, note in enumerate(notes, start=1):
        for line in _wrap(f"{index}. {note}", "Helvetica", 6.0, 210):
            cv.text(14, cursor, line, size=6.0)
            cursor -= 2.9
        cursor -= 0.8
    rev_y = 24.0
    cv.text(14, rev_y + 8, "REVISIONS", size=7.5, bold=True)
    cv.rect(14, rev_y - 5, 150, 11, width=0.4)
    cv.line(14, rev_y + 1, 164, rev_y + 1, width=0.3)
    for label, x in (("REV", 16), ("DATE", 28), ("DESCRIPTION", 52), ("BY", 150)):
        cv.text(x, rev_y + 2.5, label, size=5.8, bold=True)
    cv.text(16, rev_y - 3.2, str(model.revision), size=6)
    cv.text(28, rev_y - 3.2, issue_date.isoformat(), size=6)
    cv.text(52, rev_y - 3.2, "GENERATED FIRST ISSUE — FOR REVIEW", size=6)
    cv.text(150, rev_y - 3.2, "STEELSPEC", size=6)

    # -------------------------------------------------------------- title block
    bx, by, bw, bh = 232.0, 10.0, 178.0, 52.0
    cv.rect(bx, by, bw, bh, width=0.7)
    finish = next((text for text, _ in general_notes if "galvanis" in text.lower()), None)
    block = [
        ("PROJECT", project_id), ("PACKAGE", package_id),
        ("MEMBER", f"{model.source_mark}   {section}"),
        ("FABRICATION MARK", "NOT ASSIGNED"),
        ("GRADE / QUANTITY", f"{model.grade or 'NOT ESTABLISHED'}  /  {quantity}"),
        ("FINISH", finish or "NOT ESTABLISHED"),
        ("STATUS", status),
    ]
    step = bh / (len(block) + 0.5)
    cursor = by + bh - step * 0.8
    for label, value in block:
        cv.text(bx + 2, cursor, label, size=5.8, bold=True)
        cv.text(bx + 40, cursor, _wrap(str(value), "Helvetica", 6.4, bw - 44)[0], size=6.4,
                color=_RED if label == "STATUS" and status == BANNER_INCOMPLETE
                else colors.black)
        cursor -= step
    cv.save()
    return Path(path)

