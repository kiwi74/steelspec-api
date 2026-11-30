"""Pilot plates on Victoria details E-07 (A-12) and E-09 (A-16): the 150x6 SHS base plate and the 306 end plate.

Built from the MDS plans only (Blair Ashton, relayed by Chad Sunde, 19 Nov 2026: the plans decide,
the shop drawings are never a source).  Nothing here reads a shop set.

WHAT IS TAKEN FROM THE PLANS
============================
* Thickness 6 mm: the note "6mm Base plate" (printed).
* Outline 240 x 240 mm (E-07, a full square): E-07 prints the plan-view chains 90 + 150 in both
  directions.  This is arithmetic on printed values, so it is a DERIVED reference dimension, shown in
  brackets.  E-09 prints the same horizontal chain but only the 150 of the vertical one, and DRAWS A
  DIFFERENT PLATE: the same 240 x 240 envelope with a 90 x 90 corner removed (top-left, beside the
  note "Baseplate seated within thresh rebate").  The base-plate sheet follows E-07 only; the E-09
  variant is recorded as an open item and a question for Blair, not drawn.
* Post outline: the 150x6 SHS post is drawn in the plan view as a reference outline.  Its position
  (90 from the left edge, flush with the bottom edge and the right edge) is the printed 90 | 150
  chains, and the reader checks it against the red post square drawn on the PDF (2 mm).
* End plate (second sheet): "6mm end plate with 4/M20 bolts" under the 310UC, 306 wide.  The chain
  39 | 39 | 150 | 39 | 39 is printed as 3939, 150, 3939 and is confirmed by the dimension-line ticks drawn
  on the PDF (six ticks, each segment within 1.5 mm).  The plate's depth is not printed (the detail
  shows it edge-on), so it is NOT_ESTABLISHED and the sheet draws an open-ended plate.
* Fixing: the note "6mm Base plate with 2/M20 Chemset anchors (70mm min distance to slab edge)
  orientate to fit within wall", printed verbatim in the general notes with its citation.

WHAT IS ASSUMED (listed in Table A on the sheet, each to be confirmed at engineer approval)
===========================================================================================
* Hole diameter 24 mm: Blair, 17 Nov 2026: chemset holes are the bolt size plus 4 mm, taken from the
  MDS plans (M20 gives 24).  The M20 size and the count of 2 are printed.
* Steel grade 300: Blair, 16 Nov 2026: 300 covers every section and plate unless the engineer's
  notes say otherwise.  No contrary note has been read on A-12 or A-16.

WHAT IS NOT ESTABLISHED (listed in Table B; the sheet keeps the NOT FOR FABRICATION banner)
===========================================================================================
* The hole positions.  Neither detail dimensions them.  They are NOT scaled: Blair's 19 Nov
  permission to scale applies to seats only.  The holes are withheld from the plate view.
* The plate's quantity, its plan name and plate code (the post has no B / RB plan name, and which
  beam's name a plate carries is still an open question for Blair), and the finish.

BLAIR'S 30 NOV 2026 ANSWERS (opt-in: ``blair_30nov=True``; the default output is unchanged)
===============================================================================================
Answered on the review page by one named account (authority not verified), orange = unconfirmed:
* Q13 (anchors-e07, c): scaling is fine for the anchor holes.  The plans draw the two anchor symbols
  (a green hex nut in a 24 mm circle) in the plan view of E-07 and of E-09; their centres are measured
  off the drawing at 1:10 and drawn orange, unconfirmed.  The measured circle (24.0 mm) agrees with the
  assumed R9 hole size but is not used as a printed value.
* Q14 (plate-shape-e09, a): two plates.  "E07 supports B23 and E09 supports B8".  E-07 stays the square
  base plate (VIC-BP-E07); E-09 is its own L-shaped plate (VIC-BP-E09, a corner removed, measured from
  the drawing, orange).  The beam names are Blair's statement, not read from the plans here.
* Q15 (endplate-depth, c): use a standard, "keep the same 39/39 border from the 150x6 SHS, flag in
  orange".  Read as the printed width chain 39 | 39 | 150 | 39 | 39 applied in the depth direction too:
  a 306 deep end plate with the four M20 bolts 39 in from each edge.  Blair gave no depth and no bolt
  rows; this reading is ours, drawn orange and put back to him as a confirmation (review page Q26).

This module renders through the existing part-sheet renderer.  It is not wired into the member
schedule or the package builder.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
from pathlib import Path
from typing import Any

from app.cad_engine import plan_detail_reader as reader
from app.cad_engine.detailer_practice import AssumedValue
from app.cad_engine.shop_part_sheet import render_shop_part_sheet

__all__ = ["PilotPlateError", "read_pilot_plate", "build_model", "build_end_plate_model",
           "build_e09_base_plate_model", "render_pilot_plate", "render_pilot_end_plate",
           "render_pilot_e09_base_plate", "PilotPartModel", "SOURCE_NOTE", "BLAIR_30NOV"]

_MM_PER_PT_AT_1_10 = 10 * 25.4 / 72.0     # the details are 1:10
SOURCE_NOTE = "MDS A-12 detail E-07 and A-16 detail E-09 (issue 7/08/19)"
BASE_SOURCE_NOTE = "MDS A-12 detail E-07 (issue 7/08/19); the E-09 variant of the plate is not drawn"
CITE = {
    "R9": "Blair Ashton, relayed by Chad Sunde, 17 Nov 2026 (steelspec-blair-answers-victoria-2026-11-16); "
          "M20 Chemset printed on MDS A-12 E-07 and A-16 E-09",
    "R5": "Blair Ashton, relayed by Chad Sunde, 16 Nov 2026 (steelspec-blair-answers-victoria-2026-11-16)",
    "R1": "Blair Ashton checklist answer R1 'Yes' (9 Nov 2026, steelspec-blair-answers-2026-11-09); M20 = 22 mm "
          "(steelspec-decisions-log 9 Nov); R1 (M24 = 26) 'yes' again 17 Nov",
}
BLAIR_30NOV = ("Blair Ashton's answers on the review page, 30 Nov 2026 (steelspec-blair-page-answers-2026-11-30): "
               "one named account, authority not verified")
_PLATE_NOTE = "6mm Base plate with 2/M20 Chemset anchors (70mm min distance to slab edge) orientate to fit within wall"


# The part-sheet renderer reads only attributes of the model.  These small stand-ins carry exactly
# those attributes, so the pilot does not import the full drawing engine (which needs cadquery).
@dataclasses.dataclass(frozen=True)
class _Dim:
    label: str
    value_mm: float | None
    classification: str
    source_citation: str
    note: str


@dataclasses.dataclass(frozen=True)
class _View:
    name: str
    kind: str
    width_mm: float | None
    height_mm: float | None
    holes: tuple = ()
    note: str = ""
    holes_assumed: bool = False
    overlays: tuple = ()          # (x_mm, y_mm, w_mm, h_mm, label): reference outlines, drawn dashed
    outline: tuple = ()           # plate outline vertices (x_mm, y_mm) when it is not a full rectangle
    notch: tuple | None = None    # (corner, w_mm, h_mm): the removed corner, dimensioned in orange


@dataclasses.dataclass(frozen=True)
class _QA:
    code: str
    severity: str
    drawing_id: str
    subject_id: str
    field: str
    statement: str
    required_action: str
    source_citation: str
    classification: str


@dataclasses.dataclass(frozen=True)
class PilotPartModel:
    drawing_id: str
    drawing_number: str
    part_id: str
    detail_reference: str
    revision: str
    dimensions: tuple
    holes: tuple
    material: str
    quantity: Any
    views: tuple
    citations: tuple
    qa: tuple
    assumptions: tuple
    conflicted_fields: tuple = ()
    holes_basis: str | None = None      # None | "SCALED" | "ASSUMED_STANDARD": drawn orange by the renderer
    area_mm2: float | None = None       # set when the outline is not a full rectangle


def _drawing_number(package_id: str, subject_id: str, revision: str = "A") -> str:
    """Same scheme as the drawing engine: SS-DWG-P-<first 8 of sha256(package|PART|subject|rev)>."""
    digest = hashlib.sha256(f"{package_id}|PART|{subject_id}|{revision}".encode("utf-8")).hexdigest()[:8].upper()
    return f"SS-DWG-P-{digest}"


class PilotPlateError(ValueError):
    """The plans do not support the pilot plate (the two details disagree, or a note is missing)."""


_GREY = 0.8
_POST_RED = (0.6588, 0.0588, 0.0078)
_END_CHAIN_EXPECTED = (39, 39, 150, 39, 39)     # 3939 | 150 | 3939, read as 39|39 and confirmed by ticks
_END_CHAIN_TOKENS = ("3939", "150", "3939")
_ANCHOR_GREEN = (0.01, 0.62, 0.13)           # the plans draw the anchor symbols in this stroke colour
_ANCHOR_DIAMETER_MM = (22.0, 26.0)           # the drawn hole circle (24 mm); other green circles are bolts in elevation


def _close(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _plate_shape(page: Any, window: tuple[float, float, float, float]):
    """The grey plate fill in a detail's plan view: (bbox, vertices) of the largest nearly square one."""
    best = None
    for d in page.get_drawings():
        fill = d.get("fill")
        r = d["rect"]
        if not fill or not _close(fill, (_GREY, _GREY, _GREY), 0.02):
            continue
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        if not (window[0] <= cx <= window[2] and window[1] <= cy <= window[3]):
            continue
        if not (30 < r.width < 120 and 30 < r.height < 120 and abs(r.width - r.height) < 3):
            continue
        if best is None or r.width * r.height > best[0].width * best[0].height:
            best = (r, d)
    if best is None:
        return None
    rect, d = best
    pts: list[tuple[float, float]] = []
    for item in d["items"]:
        if item[0] == "l":
            pts += [(item[1].x, item[1].y), (item[2].x, item[2].y)]
        elif item[0] == "re":
            r = item[1]
            pts += [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
        elif item[0] == "qu":
            q = item[1]
            pts += [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]
    verts: list[tuple[float, float]] = []
    for x, y in pts:
        if not any(abs(x - vx) < 0.2 and abs(y - vy) < 0.2 for vx, vy in verts):
            verts.append((x, y))
    return rect, verts


def _plate_rect(page: Any, window: tuple[float, float, float, float]):
    shape = _plate_shape(page, window)
    return shape[0] if shape else None


def _outline(rect: Any, verts: list[tuple[float, float]]) -> dict[str, Any]:
    """RECTANGLE (4 corners) or L_NOTCH (6 vertices: one corner of the envelope removed), in mm."""
    k = _MM_PER_PT_AT_1_10
    corners = [(rect.x0, rect.y0), (rect.x1, rect.y0), (rect.x1, rect.y1), (rect.x0, rect.y1)]

    def at(pt, c):
        return abs(pt[0] - c[0]) < 0.6 and abs(pt[1] - c[1]) < 0.6

    present = [c for c in corners if any(at(v, c) for v in verts)]
    if len(verts) == 4 and len(present) == 4:
        return {"shape": "RECTANGLE"}
    if len(verts) == 6 and len(present) == 3:
        missing = next(c for c in corners if c not in present)
        reflex = next((v for v in verts if not any(at(v, c) for c in corners)
                       and rect.x0 + 0.6 < v[0] < rect.x1 - 0.6 and rect.y0 + 0.6 < v[1] < rect.y1 - 0.6), None)
        if reflex is None:
            raise PilotPlateError("the plate outline has six vertices but no inner corner")
        horizontal = "left" if abs(missing[0] - rect.x0) < 0.6 else "right"
        vertical = "top" if abs(missing[1] - rect.y0) < 0.6 else "bottom"
        return {"shape": "L_NOTCH", "notch_corner": f"{vertical}-{horizontal}",
                "notch_mm": [round(abs(reflex[0] - missing[0]) * k, 1), round(abs(reflex[1] - missing[1]) * k, 1)]}
    raise PilotPlateError(f"unrecognised plate outline ({len(verts)} vertices, {len(present)} envelope corners)")


def _post_rect(page: Any, plate: Any):
    """The red-filled 150 SHS post square drawn inside the plate's plan view."""
    k = _MM_PER_PT_AT_1_10
    for d in page.get_drawings():
        fill = d.get("fill")
        r = d["rect"]
        if not fill or not _close(fill, _POST_RED, 0.03):
            continue
        if not (plate.x0 - 1 <= r.x0 and r.x1 <= plate.x1 + 1 and plate.y0 - 1 <= r.y0 and r.y1 <= plate.y1 + 1):
            continue
        if abs(r.width * k - 150) <= 3 and abs(r.height * k - 150) <= 3:
            return r
    return None


def _chain_sum(detail: reader.PlanDetail, plate: Any, vertical: bool) -> tuple[int, list[int]]:
    """Sum of the printed numbers on one plan-view dimension chain (left of the plate or below it)."""
    vals = []
    for i in detail.items:
        if i.kind != "dimension" or " " in i.text:
            continue
        x0, y0, x1, y1 = i.bbox
        if vertical and x1 < plate.x0 and plate.y0 - 5 <= y0 <= plate.y1 + 5:
            vals.append(int(i.text))
        if not vertical and y0 > plate.y1 and plate.x0 - 5 <= x0 <= plate.x1 + 5:
            vals.append(int(i.text))
    return sum(vals), vals


def _anchor_holes(page: Any, plate: Any) -> dict[str, Any]:
    """The anchor holes the plan view draws, scaled at 1:10.  OBSERVED_SCALED, never printed.

    Each anchor is a green hex nut inside a circle drawn four arcs round; the circle centre is the hole
    centre.  Positions are in the base-plate frame (x from the left edge, y up from the bottom edge) and
    rounded to the nearest mm, the raw measurement kept.  The count printed on the plans is 2 (2/M20): any
    other count is NOT ESTABLISHED and nothing is taken.
    """
    k = _MM_PER_PT_AT_1_10
    found = []
    for d in page.get_drawings():
        col, r = d.get("color"), d["rect"]
        if not col or not _close(col, _ANCHOR_GREEN, 0.03):
            continue
        if len(d["items"]) != 4 or any(it[0] != "c" for it in d["items"]) or abs(r.width - r.height) > 0.1:
            continue
        dia = r.width * k
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        if not (_ANCHOR_DIAMETER_MM[0] <= dia <= _ANCHOR_DIAMETER_MM[1]
                and plate.x0 <= cx <= plate.x1 and plate.y0 <= cy <= plate.y1):
            continue
        found.append({"x_mm": round((cx - plate.x0) * k), "y_mm": round((plate.y1 - cy) * k),
                      "raw_x_mm": round((cx - plate.x0) * k, 2), "raw_y_mm": round((plate.y1 - cy) * k, 2),
                      "drawn_diameter_mm": round(dia, 1)})
    found.sort(key=lambda h: (h["x_mm"], h["y_mm"]))
    if len(found) != 2:
        return {"status": "NOT_ESTABLISHED", "holes": [],
                "reason": f"the plan view draws {len(found)} anchor symbols inside the plate; the plans print 2/M20"}
    return {"status": "OBSERVED_SCALED", "holes": found,
            "method": "centres of the drawn anchor circles in the plan view, measured at 1:10 "
                      "(x from the plate's left edge, y up from its bottom edge), rounded to 1 mm"}


def _end_plate_chain(page: Any, detail: reader.PlanDetail, plate: Any) -> dict[str, Any]:
    """The 39|39|150|39|39 chain above the base plate: printed tokens, confirmed by the drawn ticks."""
    k = _MM_PER_PT_AT_1_10
    toks = sorted((i for i in detail.items if i.kind == "dimension" and i.text in ("3939", "150")
                   and i.bbox[3] < plate.y0 - 20), key=lambda i: i.bbox[0])
    if tuple(t.text for t in toks) != _END_CHAIN_TOKENS:
        raise PilotPlateError(f"{detail.detail_id}: the end-plate chain is not 3939 | 150 | 3939, "
                              f"found {[t.text for t in toks]}")
    row_y1 = max(t.bbox[3] for t in toks)
    lo, hi = toks[0].bbox[0] - 15, toks[-1].bbox[2] + 15
    xs: list[float] = []
    for d in page.get_drawings():
        col = d.get("color")
        if d.get("fill") or not col or tuple(col) != (0.0, 0.0, 0.0) or len(d["items"]) != 1:
            continue
        r = d["rect"]
        if r.width > 0.3 or not (7.5 <= r.height <= 10.0):
            continue
        if not (row_y1 - 4 <= (r.y0 + r.y1) / 2 <= row_y1 + 8 and lo <= r.x0 <= hi):
            continue
        if not any(abs(r.x0 - x) < 0.3 for x in xs):
            xs.append(r.x0)
    xs.sort()
    if len(xs) != 6:
        raise PilotPlateError(f"{detail.detail_id}: expected 6 dimension-line ticks on the end-plate chain, found {len(xs)}")
    segs = [round((b - a) * k, 1) for a, b in zip(xs, xs[1:])]
    if not _close(segs, _END_CHAIN_EXPECTED, 1.5):
        raise PilotPlateError(f"{detail.detail_id}: the drawn ticks give {segs} mm, not 39|39|150|39|39")
    bolts = next((i for i in detail.items if i.kind == "bolt" and i.text == "6mm end plate with 4/M20 bolts"), None)
    if bolts is None or bolts.value != {"count": 4, "size": "M20"}:
        raise PilotPlateError(f"{detail.detail_id}: the '6mm end plate with 4/M20 bolts' note was not found")
    return {"chain_printed": [3939, 150, 3939], "chain_read_mm": list(_END_CHAIN_EXPECTED),
            "ticks_measured_mm": segs, "width_mm": sum(_END_CHAIN_EXPECTED), "thickness_mm": 6,
            "bolt_count": 4, "bolt": "M20", "note": bolts.text, "title": detail.title}


def read_pilot_plate(pdf_path: str) -> dict[str, Any]:
    """Read E-07 and E-09 from the MDS plans and return the plate facts, or raise PilotPlateError."""
    import pymupdf

    k = _MM_PER_PT_AT_1_10
    readings = reader.read_pdf(pdf_path, [1, 2])
    doc = pymupdf.open(pdf_path)
    out: dict[str, Any] = {"details": {}}
    for page_reading in readings:
        for d in page_reading.details:
            if d.detail_id not in ("E-07", "E-09"):
                continue
            page = doc[d.page_index]
            shape = _plate_shape(page, d.window)
            if shape is None:
                raise PilotPlateError(f"{d.detail_id}: no base-plate shape found in the plan view")
            plate, verts = shape
            outline = _outline(plate, verts)
            post = _post_rect(page, plate)
            if post is None:
                raise PilotPlateError(f"{d.detail_id}: no 150 SHS post square found inside the plate")
            post_mm = {"x_mm": round((post.x0 - plate.x0) * k, 1), "y_mm": round((plate.y1 - post.y1) * k, 1),
                       "flush_right_mm": round((plate.x1 - post.x1) * k, 1),
                       "size_mm": [round(post.width * k, 1), round(post.height * k, 1)]}
            vsum, vvals = _chain_sum(d, plate, vertical=True)
            hsum, hvals = _chain_sum(d, plate, vertical=False)
            note = next((i.text for i in d.items if i.kind == "bolt" and _PLATE_NOTE in i.text), None)
            if note is None:
                raise PilotPlateError(f"{d.detail_id}: the base-plate note was not found")
            if not any(i.text == "6mm Base plate" for i in d.items):
                raise PilotPlateError(f"{d.detail_id}: the '6mm Base plate' note was not found")
            out["details"][d.detail_id] = {
                "sheet": d.sheet, "page_index": d.page_index,
                "chain_vertical": vvals, "chain_horizontal": hvals,
                "length_mm": hsum, "width_mm": vsum,
                "plate_drawn_mm": (round(plate.width * k, 1), round(plate.height * k, 1)),
                "outline": outline, "post": post_mm,
                "seated_in_rebate_note": any("thresh rebate" in i.text for i in d.items),
                "note": note,
                "end_plate": _end_plate_chain(page, d, plate),
                "anchors": _anchor_holes(page, plate),
                "tag_flags": [f["code"] for f in d.flags],
            }
    if set(out["details"]) != {"E-07", "E-09"}:
        raise PilotPlateError("both E-07 and E-09 must be found on the plans")
    a, b = out["details"]["E-07"], out["details"]["E-09"]
    # E-07 must print both plan-view chains.  E-09 prints the horizontal chain and only the 150 of the
    # vertical one (no vertical 90), so its width is checked against the plate it draws, not a number.
    if not (a["length_mm"] and a["width_mm"]):
        raise PilotPlateError(f"E-07 must print both plan-view chains, found {a['chain_horizontal']} and {a['chain_vertical']}")
    if a["outline"]["shape"] != "RECTANGLE":
        raise PilotPlateError("E-07 no longer draws a full rectangle: the base-plate sheet must be reconsidered")
    if b["length_mm"] != a["length_mm"]:
        raise PilotPlateError(f"E-07 and E-09 disagree on the length: {a['length_mm']} against {b['length_mm']}")
    if b["width_mm"] and b["width_mm"] != a["width_mm"]:
        raise PilotPlateError(f"E-07 and E-09 disagree on the width: {a['width_mm']} against {b['width_mm']}")
    b["width_printed"] = bool(b["width_mm"])
    b["width_mm"] = b["width_mm"] or a["width_mm"]
    for key, det in out["details"].items():
        for printed, drawn in ((det["length_mm"], det["plate_drawn_mm"][0]), (det["width_mm"], det["plate_drawn_mm"][1])):
            if abs(printed - drawn) > 2.0:
                raise PilotPlateError(f"{key}: {printed} mm against a drawn plate of {drawn} mm")
        p = det["post"]
        if not (_close(p["size_mm"], (150, 150), 2.0) and abs(p["x_mm"] - 90) <= 2.0
                and abs(p["y_mm"]) <= 2.0 and abs(p["flush_right_mm"]) <= 2.0):
            raise PilotPlateError(f"{key}: the post is not 150 x 150 flush in the bottom-right corner 90 from the left "
                                  f"edge as the printed chains say: {p}")
    if a["end_plate"]["width_mm"] != b["end_plate"]["width_mm"]:
        raise PilotPlateError("E-07 and E-09 disagree on the end-plate width")
    out["length_mm"], out["width_mm"] = a["length_mm"], a["width_mm"]
    out["thickness_mm"] = 6
    out["hole_count"], out["bolt"] = 2, "M20"
    out["post"] = {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]}
    out["variant_e09"] = b["outline"] if b["outline"] != a["outline"] else None
    out["anchors"] = a["anchors"]
    out["end_plate"] = {"width_mm": a["end_plate"]["width_mm"], "thickness_mm": 6, "bolt_count": 4, "bolt": "M20",
                        "details": ["E-07", "E-09"]}
    return out


def _qa_factory(drawing_id: str, pid: str, source: str):
    def qa(code, field, statement, action, cls="NOT_ESTABLISHED"):
        return _QA(code, "BLOCKING", drawing_id, pid, field, statement, action, source, cls)
    return qa


def _anchor_holes_for(facts: dict[str, Any], detail_id: str, diameter: float) -> tuple[tuple, dict[str, Any]]:
    """((x, y, d) tuples, the anchors record) for one detail; no tuples when the anchors are not established."""
    rec = facts["details"][detail_id].get("anchors") or {"status": "NOT_ESTABLISHED", "holes": [],
                                                          "reason": "the anchors were not read"}
    if rec["status"] != "OBSERVED_SCALED":
        return (), rec
    return tuple((float(h["x_mm"]), float(h["y_mm"]), float(diameter)) for h in rec["holes"]), rec


def _hole_qa(qa, detail_id: str, holes: tuple, rec: dict[str, Any]):
    pos = " and ".join(f"({x:g}, {y:g})" for x, y, _ in holes)
    drawn = sorted({h["drawn_diameter_mm"] for h in rec["holes"]})
    return qa("PILOT_HOLE_SCALED", "hole positions",
              f"The 2 anchor holes are not dimensioned on {detail_id}. Blair (Q13, 30 Nov; named account, authority not "
              f"verified) allowed scaling: centres measured off the drawn anchor symbols at 1:10, {pos} mm from the left "
              f"and bottom edges, to 1 mm. The drawn circle ({', '.join(f'{d:g}' for d in drawn)} mm) agrees with the "
              "assumed 24 (A1); not used as printed. Orange, unconfirmed.",
              "Engineer to confirm the anchor positions at approval", "OBSERVED_SCALED")


def build_model(facts: dict[str, Any], *, blair_30nov: bool = False) -> PilotPartModel:
    """The base plate, from E-07 (a full square).

    Default: the E-09 variant is an open item and the holes are withheld.  ``blair_30nov=True`` applies Blair's
    answers: Q13 (the two anchor holes scaled off the plan, orange, unconfirmed), Q14 (E-09 is its own plate,
    VIC-BP-E09; this one supports B23 on Blair's statement).
    """
    pid = "VIC-BP-E07"
    number = _drawing_number("SS-C1152-PILOT", pid, "A")
    drawing_id = number
    length, width, thick = float(facts["length_mm"]), float(facts["width_mm"]), float(facts["thickness_mm"])
    printed = (BASE_SOURCE_NOTE if not blair_30nov
               else "MDS A-12 detail E-07 (issue 7/08/19); E-09 is a separate plate (VIC-BP-E09)")
    e7 = facts["details"]["E-07"]
    post = facts.get("post", {"x_mm": 90.0, "y_mm": 0.0, "size_mm": [150.0, 150.0]})
    dims = (
        _Dim("LENGTH", length, "DERIVED", printed,
             f"E-07 plan-view chain {' + '.join(map(str, e7['chain_horizontal']))}; arithmetic on printed values"),
        _Dim("WIDTH", width, "DERIVED", printed,
             f"E-07 plan-view chain {' + '.join(map(str, e7['chain_vertical']))}; arithmetic on printed values"),
        _Dim("THICKNESS", thick, "FACT", printed, "printed note: 6mm Base plate"),
    )
    assumptions = (
        AssumedValue("hole diameter", 24, "mm", "R9", "Chemset hole = bolt size + 4 mm, from the MDS plans",
                     CITE["R9"], "M20 chemset anchor printed; 20 + 4 = 24"),
        AssumedValue("steel grade", 300, "grade", "R5", "Grade 300 covers all plates unless the engineer's notes say otherwise",
                     CITE["R5"], "no grade printed on E-07 or E-09; no contrary note read on A-12 or A-16"),
    )
    qa = _qa_factory(drawing_id, pid, printed)
    holes: tuple = ()
    basis = None
    qas = []
    if blair_30nov:
        holes, rec = _anchor_holes_for(facts, "E-07", 24)
    if holes:
        qas.append(_hole_qa(qa, "E-07", holes, rec))
        basis = "SCALED"
    else:
        why = (f" The anchors could not be scaled: {rec['reason']}." if blair_30nov else
               " They are not scaled (scaling is allowed for seats only, Blair 19 Nov). Holes withheld.")
        qas.append(qa("PILOT_HOLE_POSITIONS", "hole positions",
                      "2 chemset holes are printed (2/M20) but neither E-07 nor E-09 dimensions their positions." + why,
                      "Engineer or Blair to give the anchor positions, or confirm a standard layout"))
    v = facts.get("variant_e09")
    if v and not blair_30nov:
        w, h = v["notch_mm"]
        qas.append(qa("PILOT_E09_VARIANT", "plate shape",
                      f"E-09 draws this base plate with a {w:g} x {h:g} corner removed ({v['notch_corner']}, beside the note "
                      "'Baseplate seated within thresh rebate'); E-07 draws a full square. This sheet follows E-07. "
                      "The E-09 notch depth is not printed (measured from the drawing, not used).",
                      "Blair or the engineer to say which plate applies at which post (review page Q14)"))
    qas += [
        qa("PILOT_PLATE_NAME", "plate code",
           "The post has no B or RB plan name and which beam's name a plate on a two-beam connection carries "
           "is still open (review page Q3). No plate code assigned.", "Blair to answer Q3 and name the post"),
        qa("PILOT_QUANTITY", "quantity", "How many posts use this plate has not been counted from the plans.",
           "Count the SHS posts on the plans"),
        qa("PILOT_FINISH", "finish", "No finish is printed on E-07 or E-09.", "Engineer to state the finish"),
        qa("PILOT_ORIENT", "orientation",
           "The post outline is drawn as it sits in E-07's plan view and the plate is to be orientated to fit "
           "within the wall; orientation to the structure is not established.",
           "Read from the structural plan once the post location is read"),
    ]
    overlay = (float(post["x_mm"]), float(post["y_mm"]), float(post["size_mm"][0]), float(post["size_mm"][1]),
               "150x6 SHS POST (REF.)")
    view = _View("plate", "PLATE", length, width, holes=holes, note="plan view of the base plate",
                 holes_assumed=True, overlays=(overlay,))
    ref = "E-07 (A-12), MDS 7/08/19; post 150x6 SHS 90 from the left edge, flush bottom and right"
    if blair_30nov:
        ref += "; supports B23 (Blair, Q14: named account, authority not verified; not read from the plans here)"
    return PilotPartModel(
        drawing_id=drawing_id, drawing_number=number, part_id=pid, detail_reference=ref,
        revision="A", dimensions=dims,
        holes=holes, material="300 (ASSUMED R5)", quantity=None, views=(view,), citations=(printed,),
        qa=tuple(qas), assumptions=assumptions, holes_basis=basis)


def _notch_outline(length: float, width: float, corner: str, nw: float, nh: float) -> tuple:
    """Plate outline vertices (x from the left, y up from the bottom) with one corner of the envelope removed."""
    if corner == "top-left":
        pts = [(0, 0), (length, 0), (length, width), (nw, width), (nw, width - nh), (0, width - nh)]
    elif corner == "top-right":
        pts = [(0, 0), (length, 0), (length, width - nh), (length - nw, width - nh), (length - nw, width), (0, width)]
    elif corner == "bottom-left":
        pts = [(nw, 0), (length, 0), (length, width), (0, width), (0, nh), (nw, nh)]
    elif corner == "bottom-right":
        pts = [(0, 0), (length - nw, 0), (length - nw, nh), (length, nh), (length, width), (0, width)]
    else:
        raise PilotPlateError(f"unknown notch corner {corner!r}")
    return tuple((float(x), float(y)) for x, y in pts)


def build_e09_base_plate_model(facts: dict[str, Any], *, scaled_holes: bool = True) -> PilotPartModel:
    """The second base plate (Blair, Q14, 30 Nov 2026: two plates, E-09 supports B8): E-09's L-shaped plate.

    The 240 length is the printed 90 + 150 chain.  The 240 height is not printed on E-09 (only the 150 of the
    vertical chain is) and the corner removed is not dimensioned, so both are measured off the drawing: orange,
    unconfirmed.  The notch width (90) equals the printed 90 post offset, but is shown as measured.  The anchor
    holes follow Q13 as on the E-07 plate (``scaled_holes=False`` withholds them).
    """
    v = facts.get("variant_e09")
    if not v or v.get("shape") != "L_NOTCH":
        raise PilotPlateError("E-09 does not draw an L-shaped plate: there is no second plate to build")
    pid = "VIC-BP-E09"
    number = _drawing_number("SS-C1152-PILOT", pid, "A")
    drawing_id = number
    e9 = facts["details"]["E-09"]
    length, width, thick = float(facts["length_mm"]), float(facts["width_mm"]), float(facts["thickness_mm"])
    nw, nh = (float(n) for n in v["notch_mm"])
    printed = "MDS A-16 detail E-09 (issue 7/08/19)"
    dims = (
        _Dim("LENGTH", length, "DERIVED", printed,
             f"E-09 plan-view chain {' + '.join(map(str, e9['chain_horizontal']))}; arithmetic on printed values"),
        _Dim("WIDTH", width, "OBSERVED_SCALED", printed,
             f"E-09 prints only the {' + '.join(map(str, e9['chain_vertical'])) or 'none'} vertical chain items; the drawn "
             f"plate is {e9['plate_drawn_mm'][1]:g} mm high at 1:10 and E-07 prints 90 + 150; orange, unconfirmed"),
        _Dim("THICKNESS", thick, "FACT", printed, "printed note: 6mm Base plate"),
    )
    assumptions = (
        AssumedValue("hole diameter", 24, "mm", "R9", "Chemset hole = bolt size + 4 mm, from the MDS plans",
                     CITE["R9"], "M20 chemset anchor printed; 20 + 4 = 24"),
        AssumedValue("steel grade", 300, "grade", "R5", "Grade 300 covers all plates unless the engineer's notes say otherwise",
                     CITE["R5"], "no grade printed on E-07 or E-09; no contrary note read on A-12 or A-16"),
    )
    qa = _qa_factory(drawing_id, pid, printed)
    holes, rec = _anchor_holes_for(facts, "E-09", 24) if scaled_holes else ((), {"reason": "withheld on request"})
    qas = [qa("PILOT_E09_NOTCH", "plate shape",
              f"E-09 draws a {nw:g} x {nh:g} corner removed ({v['notch_corner']}). The notch and the 240 height are not "
              "printed on E-09: measured off the drawing at 1:10 (the 90 notch width equals the printed 90 post offset). "
              "Blair (Q14, 30 Nov; named account, authority not verified): E-09 is its own plate. Orange, unconfirmed.",
              "Engineer to confirm the plate outline and notch at approval", "OBSERVED_SCALED")]
    if holes:
        qas.append(_hole_qa(qa, "E-09", holes, rec))
    else:
        qas.append(qa("PILOT_HOLE_POSITIONS", "hole positions",
                      "2 chemset holes are printed (2/M20) but their positions are not dimensioned. "
                      f"Not taken: {rec['reason']}.", "Engineer or Blair to give the anchor positions"))
    qas += [
        qa("PILOT_PLATE_NAME", "plate code",
           "The post has no B or RB plan name and which beam's name a plate on a two-beam connection carries "
           "is still open (review page Q3). No plate code assigned.", "Blair to answer Q3 and name the post"),
        qa("PILOT_QUANTITY", "quantity", "How many posts use this plate has not been counted from the plans.",
           "Count the SHS posts on the plans"),
        qa("PILOT_FINISH", "finish", "No finish is printed on E-09.", "Engineer to state the finish"),
        qa("PILOT_ORIENT", "orientation",
           "The post outline is drawn as it sits in E-09's plan view and the plate is seated within the threshold "
           "rebate; orientation to the structure is not established.",
           "Read from the structural plan once the post location is read"),
    ]
    post = e9["post"]
    overlay = (float(post["x_mm"]), float(post["y_mm"]), float(post["size_mm"][0]), float(post["size_mm"][1]),
               "150x6 SHS POST (REF.)")
    view = _View("plate", "PLATE", length, width, holes=holes, note="plan view of the base plate",
                 holes_assumed=True, overlays=(overlay,),
                 outline=_notch_outline(length, width, v["notch_corner"], nw, nh),
                 notch=(v["notch_corner"], nw, nh))
    return PilotPartModel(
        drawing_id=drawing_id, drawing_number=number, part_id=pid,
        detail_reference=("E-09 (A-16), MDS 7/08/19; post 150x6 SHS 90 from the left edge, flush bottom and right; "
                          "supports B8 (Blair, Q14: named account, authority not verified; not read from the plans here)"),
        revision="A", dimensions=dims, holes=holes, material="300 (ASSUMED R5)", quantity=None, views=(view,),
        citations=(printed,), qa=tuple(qas), assumptions=assumptions,
        holes_basis="SCALED" if holes else None, area_mm2=length * width - nw * nh)


def build_end_plate_model(facts: dict[str, Any], *, blair_30nov: bool = False) -> PilotPartModel:
    """The 6 mm end plate under the 310UC (E-07 and E-09): 306 wide.

    Default: depth not printed, drawn open-ended.  ``blair_30nov=True`` applies Q15: "use a standard ... keep the
    same 39/39 border from the 150x6 SHS, flag in orange", read as the printed 39 | 39 | 150 | 39 | 39 chain applied
    in the depth direction too, so 306 deep with the four M20 bolts 39 in from each edge.  Blair gave neither a
    depth nor bolt rows; the reading is ours and every value that comes from it is orange and unconfirmed.
    """
    pid = "VIC-EP-E07-E09"
    number = _drawing_number("SS-C1152-PILOT", pid, "A")
    drawing_id = number
    e = facts["end_plate"]
    e7 = facts["details"]["E-07"]["end_plate"]
    printed = SOURCE_NOTE
    chain = e7.get("chain_read_mm") or [39, 39, 150, 39, 39]
    border = float(chain[0])
    depth = float(sum(chain)) if blair_30nov else None
    length_note = ("chain 39 + 39 + 150 + 39 + 39 (printed 3939, 150, 3939; the 3939 is two numbers, confirmed by the six "
                   f"dimension-line ticks, measured {e7['ticks_measured_mm']} mm); identical on E-07 and E-09")
    if blair_30nov:
        width_dim = _Dim("WIDTH", depth, "ASSUMED_STANDARD", BLAIR_30NOV,
                         "Blair Q15 c: use a standard, keep the same 39/39 border from the 150x6 SHS. Read as the printed "
                         "width chain applied in the depth direction (39 + 39 + 150 + 39 + 39); he gave no depth; orange, "
                         "unconfirmed")
    else:
        width_dim = _Dim("WIDTH", None, "NOT_ESTABLISHED", printed,
                         "the plate is drawn edge-on in E-07 and E-09 and no depth is printed; not scaled (scaling is for "
                         "seats only)")
    dims = (
        _Dim("LENGTH", float(e["width_mm"]), "DERIVED", printed, length_note),
        width_dim,
        _Dim("THICKNESS", float(e["thickness_mm"]), "FACT", printed, "printed note: 6mm end plate with 4/M20 bolts"),
    )
    assumptions = (
        AssumedValue("hole diameter", 22, "mm", "R1", "Standard bolt hole = M20 + 2 mm (M20 gives 22)",
                     CITE["R1"], "4/M20 bolts printed" + ("" if blair_30nov else "; the holes themselves are withheld "
                                                                                 "(positions not printed)")),
        AssumedValue("steel grade", 300, "grade", "R5", "Grade 300 covers all plates unless the engineer's notes say otherwise",
                     CITE["R5"], "no grade printed on E-07 or E-09; no contrary note read on A-12 or A-16"),
    )
    qa = _qa_factory(drawing_id, pid, printed)
    holes: tuple = ()
    if blair_30nov:
        far_x, far_y = float(e["width_mm"]) - border, depth - border
        holes = tuple((x, y, 22.0) for x in (border, far_x) for y in (border, far_y))
        first = qa("PILOT_EP_DEPTH", "plate depth",
                   f"Depth not printed (E-07, E-09 show the plate edge-on). Blair (Q15 c, 30 Nov; named account, authority "
                   f"not verified): use a standard, keep the same 39/39 border from the 150x6 SHS. Read as the width chain "
                   f"applied in the depth direction: {depth:g} deep, SHS centred. He gave no depth; this is our reading "
                   "(review page Q26). Orange, unconfirmed.",
                   "Blair or the engineer to confirm the depth (review page Q26)", "ASSUMED_STANDARD")
        second = qa("PILOT_EP_HOLES", "hole positions",
                    f"4/M20 bolts printed. Bolt lines across the width: the printed 39 ticks ({border:g}, {far_x:g}). "
                    f"Rows along the depth are not printed: placed {border:g} from each depth edge ({border:g}, {far_y:g}), "
                    "Ø22 (A1). Orange, unconfirmed.", "Blair or the engineer to confirm the bolt layout (review page Q26)",
                    "ASSUMED_STANDARD")
        post_overlay = ((float(e["width_mm"]) - 150.0) / 2, (depth - 150.0) / 2, 150.0, 150.0, "150x6 SHS POST (REF.)")
        view = _View("plate", "PLATE", float(e["width_mm"]), depth, holes=holes,
                     note="end plate on the 150x6 SHS; depth and bolt rows from the 39/39 border standard",
                     holes_assumed=True, overlays=(post_overlay,))
    else:
        first = qa("PILOT_EP_DEPTH", "plate depth",
                   "The end plate's depth along the beam is not printed: E-07 and E-09 show it edge-on. It is not scaled "
                   "(scaling is allowed for seats only, Blair 19 Nov). Sheet drawn open-ended.",
                   "Blair or the engineer to give the depth or say where on the plans it is printed (review page Q15)")
        second = qa("PILOT_EP_HOLES", "hole positions",
                    "4/M20 bolts are printed. The chain puts two bolt lines 39 from each plate edge (the 39 | 39 ticks), but "
                    "the positions along the plate's depth are not printed. Holes withheld.",
                    "Blair or the engineer to give the bolt layout (review page Q15)")
        view = _View("plate", "PLATE", float(e["width_mm"]), None, holes=(), note="open-ended plate: depth not printed",
                     holes_assumed=True)
    qas = (
        first, second,
        qa("PILOT_EP_BEAMS", "applicability",
           f"E-07 is 150 SHS to 310UC97 and E-09 is 310UC118 to 150 SHS. Both print the same chain and note, so one "
           f"plate is drawn; that the two flanges take the same plate is not established.",
           "Confirm the same end plate suits the 310UC97 and the 310UC118"),
        qa("PILOT_PLATE_NAME", "plate code",
           "No plan name is printed for the post and which beam's name an end plate carries is still open (Q3). "
           "No plate code assigned.", "Blair to answer Q3 and name the post"),
        qa("PILOT_QUANTITY", "quantity", "How many posts use this plate has not been counted from the plans.",
           "Count the SHS posts on the plans"),
        qa("PILOT_FINISH", "finish", "No finish is printed on E-07 or E-09.", "Engineer to state the finish"),
    )
    return PilotPartModel(
        drawing_id=drawing_id, drawing_number=number, part_id=pid,
        detail_reference="E-07 (A-12) and E-09 (A-16), MDS 7/08/19", revision="A", dimensions=dims,
        holes=holes, material="300 (ASSUMED R5)", quantity=None, views=(view,),
        citations=(SOURCE_NOTE,) + ((BLAIR_30NOV,) if blair_30nov else ()),
        qa=qas, assumptions=assumptions, holes_basis="ASSUMED_STANDARD" if holes else None)


def render_pilot_plate(pdf_path: str, out_pdf: str | Path, issue_date: datetime.date, *,
                       blair_30nov: bool = False) -> dict[str, Any]:
    facts = read_pilot_plate(pdf_path)
    model = build_model(facts, blair_30nov=blair_30nov)
    cite = "MDS A-12 E-07"
    general_notes = [(facts["details"]["E-07"]["note"], cite), ("20mm Drypack Mortar", cite),
                     ("M20 Bolts through base plates", cite)]
    render_shop_part_sheet(model, out_pdf, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=issue_date, general_notes=general_notes)
    return facts


def render_pilot_e09_base_plate(pdf_path: str, out_pdf: str | Path, issue_date: datetime.date,
                                facts: dict[str, Any] | None = None) -> dict[str, Any]:
    facts = facts or read_pilot_plate(pdf_path)
    model = build_e09_base_plate_model(facts)
    cite = "MDS A-16 E-09"
    general_notes = [(facts["details"]["E-09"]["note"], cite), ("20mm Drypack Mortar", cite),
                     ("M20 Bolts through base plates", cite), ("Baseplate seated within thresh rebate", cite)]
    render_shop_part_sheet(model, out_pdf, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=issue_date, general_notes=general_notes)
    return facts


def render_pilot_end_plate(pdf_path: str, out_pdf: str | Path, issue_date: datetime.date,
                           facts: dict[str, Any] | None = None, *, blair_30nov: bool = False) -> dict[str, Any]:
    facts = facts or read_pilot_plate(pdf_path)
    model = build_end_plate_model(facts, blair_30nov=blair_30nov)
    cite = "MDS A-12 E-07 and A-16 E-09"
    general_notes = [(facts["details"]["E-07"]["end_plate"]["note"], cite), ("10mm Stiffener both sides", cite)]
    render_shop_part_sheet(model, out_pdf, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=issue_date, general_notes=general_notes)
    return facts
