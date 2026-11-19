"""Pilot plate: the 150x6 SHS base plate on Victoria details E-07 (A-12) and E-09 (A-16).

Built from the MDS plans only (Blair Ashton, relayed by Chad Sunde, 19 Nov 2026: the plans decide,
the shop drawings are never a source).  Nothing here reads a shop set.

WHAT IS TAKEN FROM THE PLANS
============================
* Thickness 6 mm: the note "6mm Base plate" (printed).
* Outline 240 x 240 mm: E-07 prints the plan-view chains 90 + 150 in both directions (the SHS post
  is 150 and sits in the plate's bottom-right corner).  This is arithmetic on printed values, so it is
  a DERIVED reference dimension, shown in brackets.  E-09 prints the same horizontal chain but only
  the 150 of the vertical one, so its width is checked against the plate it draws (the plan view's
  grey rectangle), not against a printed number.  The reader stops if the details disagree.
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

__all__ = ["PilotPlateError", "read_pilot_plate", "build_model", "render_pilot_plate", "PilotPartModel", "SOURCE_NOTE"]

_MM_PER_PT_AT_1_10 = 10 * 25.4 / 72.0     # the details are 1:10
SOURCE_NOTE = "MDS A-12 detail E-07 and A-16 detail E-09 (issue 7/08/19)"
CITE = {
    "R9": "Blair Ashton, relayed by Chad Sunde, 17 Nov 2026 (steelspec-blair-answers-victoria-2026-11-16); "
          "M20 Chemset printed on MDS A-12 E-07 and A-16 E-09",
    "R5": "Blair Ashton, relayed by Chad Sunde, 16 Nov 2026 (steelspec-blair-answers-victoria-2026-11-16)",
}
_PLATE_NOTE = "6mm Base plate with 2/M20 Chemset anchors (70mm min distance to slab edge) orientate to fit within wall"


# The part-sheet renderer reads only attributes of the model.  These small stand-ins carry exactly
# those attributes, so the pilot does not import the full drawing engine (which needs cadquery).
@dataclasses.dataclass(frozen=True)
class _Dim:
    label: str
    value_mm: float
    classification: str
    source_citation: str
    note: str


@dataclasses.dataclass(frozen=True)
class _View:
    name: str
    kind: str
    width_mm: float
    height_mm: float
    holes: tuple = ()
    note: str = ""
    holes_assumed: bool = False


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


def _drawing_number(package_id: str, subject_id: str, revision: str = "A") -> str:
    """Same scheme as the drawing engine: SS-DWG-P-<first 8 of sha256(package|PART|subject|rev)>."""
    digest = hashlib.sha256(f"{package_id}|PART|{subject_id}|{revision}".encode("utf-8")).hexdigest()[:8].upper()
    return f"SS-DWG-P-{digest}"


class PilotPlateError(ValueError):
    """The plans do not support the pilot plate (the two details disagree, or a note is missing)."""


def _plate_rect(page: Any, window: tuple[float, float, float, float]):
    """The grey, nearly square plate rectangle in a detail's plan view (largest one in the window)."""
    best = None
    for d in page.get_drawings():
        fill = d.get("fill")
        r = d["rect"]
        if not fill or not (abs(fill[0] - 0.8) < 0.02 and abs(fill[1] - 0.8) < 0.02 and abs(fill[2] - 0.8) < 0.02):
            continue
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        if not (window[0] <= cx <= window[2] and window[1] <= cy <= window[3]):
            continue
        if not (30 < r.width < 120 and 30 < r.height < 120 and abs(r.width - r.height) < 3):
            continue
        if best is None or r.width * r.height > best.width * best.height:
            best = r
    return best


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


def read_pilot_plate(pdf_path: str) -> dict[str, Any]:
    """Read E-07 and E-09 from the MDS plans and return the plate facts, or raise PilotPlateError."""
    import pymupdf

    readings = reader.read_pdf(pdf_path, [1, 2])
    doc = pymupdf.open(pdf_path)
    out: dict[str, Any] = {"details": {}}
    for page_reading in readings:
        for d in page_reading.details:
            if d.detail_id not in ("E-07", "E-09"):
                continue
            plate = _plate_rect(doc[d.page_index], d.window)
            if plate is None:
                raise PilotPlateError(f"{d.detail_id}: no base-plate rectangle found in the plan view")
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
                "plate_drawn_mm": (round(plate.width * _MM_PER_PT_AT_1_10, 1),
                                   round(plate.height * _MM_PER_PT_AT_1_10, 1)),
                "note": note,
                "tag_flags": [f["code"] for f in d.flags],
            }
    if set(out["details"]) != {"E-07", "E-09"}:
        raise PilotPlateError("both E-07 and E-09 must be found on the plans")
    a, b = out["details"]["E-07"], out["details"]["E-09"]
    # E-07 must print both plan-view chains.  E-09 prints the horizontal chain and only the 150 of the
    # vertical one (no vertical 90), so its width is checked against the plate it draws, not a number.
    if not (a["length_mm"] and a["width_mm"]):
        raise PilotPlateError(f"E-07 must print both plan-view chains, found {a['chain_horizontal']} and {a['chain_vertical']}")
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
    out["length_mm"], out["width_mm"] = a["length_mm"], a["width_mm"]
    out["thickness_mm"] = 6
    out["hole_count"], out["bolt"] = 2, "M20"
    return out


def build_model(facts: dict[str, Any]) -> PilotPartModel:
    pid = "VIC-BP-E07-E09"
    number = _drawing_number("SS-C1152-PILOT", pid, "A")
    drawing_id = number
    length, width, thick = float(facts["length_mm"]), float(facts["width_mm"]), float(facts["thickness_mm"])
    printed = SOURCE_NOTE
    dims = (
        _Dim("LENGTH", length, "DERIVED", printed,
                         f"plan-view chain {' + '.join(map(str, facts['details']['E-07']['chain_horizontal']))}; "
                         "arithmetic on printed values, agrees with E-09 and with the plate drawn on the PDF"),
        _Dim("WIDTH", width, "DERIVED", printed,
                         f"plan-view chain {' + '.join(map(str, facts['details']['E-07']['chain_vertical']))}; "
                         "arithmetic on printed values (E-07). E-09 prints only the 150 of this chain; the plate it "
                         "draws measures the same"),
        _Dim("THICKNESS", thick, "FACT", printed, "printed note: 6mm Base plate"),
    )
    assumptions = (
        AssumedValue("hole diameter", 24, "mm", "R9", "Chemset hole = bolt size + 4 mm, from the MDS plans",
                     CITE["R9"], "M20 chemset anchor printed; 20 + 4 = 24"),
        AssumedValue("steel grade", 300, "grade", "R5", "Grade 300 covers all plates unless the engineer's notes say otherwise",
                     CITE["R5"], "no grade printed on E-07 or E-09; no contrary note read on A-12 or A-16"),
    )

    def qa(code, field, statement, action, cls="NOT_ESTABLISHED"):
        return _QA(code, "BLOCKING", drawing_id, pid, field, statement, action, printed, cls)

    qas = (
        qa("PILOT_HOLE_POSITIONS", "hole positions",
           "2 chemset holes are printed (2/M20) but neither E-07 nor E-09 dimensions their positions. "
           "They are not scaled (scaling is allowed for seats only, Blair 19 Nov). Holes withheld.",
           "Engineer or Blair to give the anchor positions, or confirm a standard layout"),
        qa("PILOT_PLATE_NAME", "plate code",
           "The post has no B or RB plan name and which beam's name a plate on a two-beam connection carries "
           "is still open (review page Q3). No plate code assigned.",
           "Blair to answer Q3 and name the post"),
        qa("PILOT_QUANTITY", "quantity", "How many posts use this plate has not been counted from the plans.",
           "Count the SHS posts on the plans"),
        qa("PILOT_FINISH", "finish", "No finish is printed on E-07 or E-09.", "Engineer to state the finish"),
        qa("PILOT_ORIENT", "orientation",
           "The post sits flush in the plate's bottom-right corner in the plan view and the plate is to be "
           "orientated to fit within the wall; orientation to the structure is not established.",
           "Read from the structural plan once the post location is read"),
    )
    view = _View("plate", "PLATE", length, width, holes=(), note="plan view of the base plate",
                 holes_assumed=True)
    return PilotPartModel(
        drawing_id=drawing_id, drawing_number=number, part_id=pid,
        detail_reference="E-07 (A-12) and E-09 (A-16), MDS 7/08/19", revision="A", dimensions=dims,
        holes=(), material="300 (ASSUMED R5)", quantity=None, views=(view,), citations=(SOURCE_NOTE,),
        qa=qas, assumptions=assumptions)


def render_pilot_plate(pdf_path: str, out_pdf: str | Path, issue_date: datetime.date) -> dict[str, Any]:
    facts = read_pilot_plate(pdf_path)
    model = build_model(facts)
    cite = "MDS A-12 E-07 and A-16 E-09"
    general_notes = [(facts["details"]["E-07"]["note"], cite), ("20mm Drypack Mortar", cite),
                     ("M20 Bolts through base plates", cite)]
    render_shop_part_sheet(model, out_pdf, package_id="SS-C1152-PILOT", project_id="49 Victoria Ave (C1152)",
                           issue_date=issue_date, general_notes=general_notes)
    return facts
