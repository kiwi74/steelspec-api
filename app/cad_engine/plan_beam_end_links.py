"""Link each beam end on an MDS plan to the E-xx detail drawn at it (plans only).

WHAT IT READS
=============
On an MDS setout plan every beam end that has a connection detail carries a *detail bubble* (the
tag ``E-06`` over the sheet code ``A-12``).  A red leader line runs from the bubble to a small red
marker circle on the beam end.  This module follows that drawn leader (bubble circle -> leader
segments -> marker circle), then finds the beam footprint whose end the marker sits on, and then
reads the plan label printed beside that footprint (``B27: 310UC158``) as a candidate name.

Nothing here comes from a shop drawing (Blair, 19 Nov 2026: the plans decide).  Nothing is scaled:
distances are used only to decide which drawn thing is next to which, never as a dimension.

STATUS OF EACH PIECE (no FACT, no CONFIRMED is ever produced)
==============================================================
* bubble -> marker: ``LEADER_DRAWN_ON_PLAN``.  The leader is graphics on the plan; a bubble whose
  leader cannot be followed is reported, not guessed.
* marker -> beam end: a geometric match.  If the marker is near more than one beam end (a junction)
  every candidate is kept and the link is marked ``ambiguous``; the detail title says whose end it is
  and that is a question for a person (review page Q5).
* beam name: ``NAME_BY_TEXT_PROXIMITY`` - the nearest plan label, accepted only when it is close and
  no other name is nearly as close.  A candidate, not a decision.
* end position: copied from the detail reader (``NOT_ESTABLISHED`` for every bolted end, the printed
  seat for a seat detail).  Ends whose position the detail does not dimension are flagged.

SHARED NAMES (several beams printed with one name)
==================================================
A plan prints a repeated beam's name at every repeat (Victoria A-16 has five beams labelled B2).  The
name alone cannot say which one a schedule row is, and nothing here guesses.  Every footprint gets a
``ref``: the sheet, the name and the beam's centre on the sheet (``A-12:B22@1471,754``).  The centre is
a locator, not a dimension.  A row names its beam with ``plan_beam_ref`` and says who chose it with
``plan_beam_ref_by``; the choice is used only when both are present and the ref is a beam of that name
on the sheet, and it is labelled ``SELECTED_BY_PERSON`` (a named person's choice, authority not verified,
no CONFIRMED status).  A ref is an address, so a re-issued sheet that moves the beam makes the ref miss
and the row falls back to listing every candidate.  ``shared_name_choices`` lists the candidates so a
person can choose.

LIMITS
======
Tuned on one engineering office's plans (MDS) and one job (Victoria A-12 and A-16): the footprint
fill colour, the bubble and marker radii, the red of the leader and the tolerances below are
constants for that drafting standard.  A second job is needed before this is called general.  Beams
drawn without a marker (for example a beam whose callouts sit on welded stubs) report "no detail
bubble drawn", which is true of the plan and is not the same as "no connection".
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.cad_engine.plan_detail_reader import (
    STATUS_PRINTED, PageReading, PlanDetail, TextLine, lines_from_pymupdf, read_pdf,
)
from app.cad_engine.plan_naming import parse_plan_name

__all__ = [
    "LEADER_DRAWN", "NAME_BY_PROXIMITY", "BEAM_SELECTED", "shared_name_choices", "BeamEndLink", "FootprintEnd", "BeamFootprint",
    "PageBeamEnds", "BeamEndTable", "link_page_geometry", "read_pdf_beam_ends",
    "beam_end_table", "attach_end_details", "extract_page_geometry",
]

LEADER_DRAWN = "LEADER_DRAWN_ON_PLAN"
NAME_BY_PROXIMITY = "NAME_BY_TEXT_PROXIMITY (candidate, not confirmed)"
BEAM_SELECTED = "SELECTED_BY_PERSON (named, authority not verified)"

# --- drafting constants of the MDS plans (A1 sheet, PDF points) -----------------------------------
LEADER_RED = (1.0, 0.0, 0.0)
FOOTPRINT_FILL = (0.99, 0.51, 0.47)
BUBBLE_RADIUS = (11.5, 14.0)         # the bubble circle is about 12.8 pt in radius
MARKER_RADIUS = (7.0, 9.5)           # the end marker circle is about 8.4 pt in radius
ENDPOINT_TOL = 0.6                   # two leader segments meet when their ends are this close
BUBBLE_TEXT_TOL = 8.0                # bubble text centre to bubble circle centre
MARKER_MAX_DIST = 15.0               # a marker belongs to a beam end no further than this
AMBIGUOUS_BAND = 12.0                # another end this close behind the nearest (about one beam width) marks a junction
NAME_MAX_DIST = 10.0                 # a beam label must sit within this of the footprint
NAME_RIVAL_BAND = 15.0               # a different label this close behind the nearest makes it ambiguous
MIN_FOOTPRINT_SIDE = 1.0
_LABEL = re.compile(r"^(R?B\d+)\s*:\s*(.*)$")


# --- results --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class BeamEndLink:
    detail_id: str                      # as printed in the bubble (E-06B)
    target_sheet: str
    resolved: bool
    marker_distance_pt: float
    ambiguous: bool
    title: str | None = None
    end_kind: str | None = None         # seat | bolted_end | unknown
    end_status: str = "NOT_ESTABLISHED"
    end_mm: float | None = None
    flag_codes: tuple[str, ...] = ()
    status: str = LEADER_DRAWN

    def text(self) -> str:
        if not self.resolved:
            body = "DETAIL NOT FOUND"
        elif self.end_kind == "seat" and self.end_status == STATUS_PRINTED and self.end_mm is not None:
            body = f"SEAT {self.end_mm:g} PRINTED"
        elif self.end_kind == "seat":
            body = "SEAT NOT PRINTED"
        elif self.end_kind == "bolted_end":
            body = "BOLTED, SETBACK NOT DIMENSIONED"
        else:
            body = "NO END INFORMATION"
        return f"{self.detail_id} ({body}){' ?' if self.ambiguous else ''}"


@dataclass(frozen=True)
class FootprintEnd:
    side: str                           # TOP | BOTTOM | LEFT | RIGHT on the plan
    position: tuple[float, float]
    links: tuple[BeamEndLink, ...] = ()


@dataclass(frozen=True)
class BeamFootprint:
    page_index: int
    sheet: str | None
    bbox: tuple[float, float, float, float]
    plan_name: str | None
    name_basis: str | None
    name_notes: tuple[str, ...]
    ends: tuple[FootprintEnd, FootprintEnd]

    @property
    def ref(self) -> str:
        """The beam's address on the plan: ``<sheet>:<name>@<centre x>,<centre y>`` (whole points)."""
        x0, y0, x1, y1 = self.bbox
        where = self.sheet or f"p{self.page_index + 1}"
        return f"{where}:{self.plan_name or '?'}@{round((x0 + x1) / 2)},{round((y0 + y1) / 2)}"


@dataclass
class PageBeamEnds:
    page_index: int
    sheet: str | None
    footprints: list[BeamFootprint] = field(default_factory=list)
    bubbles_found: int = 0
    bubbles_linked: int = 0
    unlinked_bubbles: list[str] = field(default_factory=list)
    unattached_markers: list[str] = field(default_factory=list)


# --- geometry helpers -----------------------------------------------------------------------------
Point = tuple[float, float]


def _circles_from_curves(curves: Sequence[Sequence[Point]]) -> list[tuple[float, float, float, float]]:
    """Group quadrant curves that join end to end; each group's box gives (cx, cy, rx, ry)."""
    n = len(curves)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    buckets: dict[tuple[int, int], list[tuple[int, Point]]] = defaultdict(list)
    for i, c in enumerate(curves):
        for p in (c[0], c[-1]):
            buckets[(round(p[0]), round(p[1]))].append((i, p))
    for i, c in enumerate(curves):
        for p in (c[0], c[-1]):
            kx, ky = round(p[0]), round(p[1])
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j, q in buckets.get((kx + dx, ky + dy), ()):
                        if j != i and abs(p[0] - q[0]) < 0.7 and abs(p[1] - q[1]) < 0.7:
                            a, b = find(i), find(j)
                            if a != b:
                                parent[a] = b
    groups: dict[int, list[Sequence[Point]]] = defaultdict(list)
    for i, c in enumerate(curves):
        groups[find(i)].append(c)
    out = []
    for g in groups.values():
        xs = [p[0] for c in g for p in c]
        ys = [p[1] for c in g for p in c]
        out.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                    (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2))
    return out


def _in(v: float, lo_hi: tuple[float, float]) -> bool:
    return lo_hi[0] <= v <= lo_hi[1]


class _SegmentGraph:
    def __init__(self, segments: Sequence[tuple[float, float, float, float]]):
        self.segments = list(segments)
        self.buckets: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for i, (a, b, c, d) in enumerate(self.segments):
            self.buckets[(round(a), round(b))].append((i, 0))
            self.buckets[(round(c), round(d))].append((i, 1))

    def end(self, i: int, e: int) -> Point:
        a, b, c, d = self.segments[i]
        return (a, b) if e == 0 else (c, d)

    def touching(self, p: Point) -> list[tuple[int, int]]:
        out = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i, e in self.buckets.get((round(p[0]) + dx, round(p[1]) + dy), ()):
                    q = self.end(i, e)
                    if abs(q[0] - p[0]) <= ENDPOINT_TOL and abs(q[1] - p[1]) <= ENDPOINT_TOL:
                        out.append((i, e))
        return out


def _follow_leader(graph: _SegmentGraph, bubble: tuple[float, float, float],
                   markers: Sequence[tuple[float, float, float]]) -> int | None:
    """Index of the marker circle the leader from ``bubble`` reaches, or None."""
    bx, by, br = bubble
    stack: list[tuple[int, int]] = []
    seen: set[int] = set()
    for i in range(len(graph.segments)):
        for e in (0, 1):
            x, y = graph.end(i, e)
            if abs(math.hypot(x - bx, y - by) - br) < 2.0 and i not in seen:
                seen.add(i)
                stack.append((i, 1 - e))            # stand at the far end of a segment leaving the circle
    while stack:
        i, e = stack.pop()
        x, y = graph.end(i, e)
        for k, (mx, my, mr) in enumerate(markers):
            if math.hypot(x - mx, y - my) < mr + 2.5:
                return k
        for j, e2 in graph.touching((x, y)):
            if j not in seen:
                seen.add(j)
                stack.append((j, 1 - e2))           # we arrived at end e2 of j; continue from the other end
    return None


def _rect_gap(label: TextLine, box: tuple[float, float, float, float]) -> float:
    lx, ly = (label.x0 + label.x1) / 2, (label.y0 + label.y1) / 2
    dx = max(box[0] - lx, 0.0, lx - box[2])
    dy = max(box[1] - ly, 0.0, ly - box[3])
    return math.hypot(dx, dy)


def _footprint_ends(box: tuple[float, float, float, float]) -> tuple[tuple[str, Point], tuple[str, Point]]:
    x0, y0, x1, y1 = box
    if (y1 - y0) > (x1 - x0):
        return (("TOP", ((x0 + x1) / 2, y0)), ("BOTTOM", ((x0 + x1) / 2, y1)))
    return (("LEFT", (x0, (y0 + y1) / 2)), ("RIGHT", (x1, (y0 + y1) / 2)))


def _name_for(box: tuple[float, float, float, float], labels: Sequence[TextLine]
              ) -> tuple[str | None, str | None, tuple[str, ...]]:
    ranked = sorted(((_rect_gap(l, box), m.group(1).upper()) for l in labels
                     if (m := _LABEL.match(l.text))), key=lambda t: t[0])
    if not ranked or ranked[0][0] > NAME_MAX_DIST:
        return None, None, ("NO PLAN LABEL BESIDE THIS BEAM",)
    best_gap, best = ranked[0]
    rivals = sorted({n for g, n in ranked[1:] if n != best and g <= best_gap + NAME_RIVAL_BAND})
    if rivals:
        return None, None, (f"PLAN NAME AMBIGUOUS: {best} AND {', '.join(rivals)} ARE BOTH CLOSE",)
    return best, NAME_BY_PROXIMITY, ()


def _detail_index(readings: Iterable[PageReading]) -> dict[tuple[str, str | None], PlanDetail]:
    index: dict[tuple[str, str | None], PlanDetail] = {}
    for r in readings:
        for d in r.details:
            index.setdefault((d.detail_id, d.sheet), d)
    return index


def _link_for(bubble_id: str, target_sheet: str, distance: float, ambiguous: bool,
              details: Mapping[tuple[str, str | None], PlanDetail]) -> BeamEndLink:
    detail = details.get((bubble_id, target_sheet))     # exact printed tag: E-06B is not E-06
    if detail is None:
        return BeamEndLink(bubble_id, target_sheet, False, round(distance, 1), ambiguous)
    ep = detail.end_position or {}
    return BeamEndLink(
        bubble_id, target_sheet, True, round(distance, 1), ambiguous, title=detail.title,
        end_kind=ep.get("kind"), end_status=ep.get("status", "NOT_ESTABLISHED"),
        end_mm=(ep.get("mm") if isinstance(ep.get("mm"), (int, float)) else None),
        flag_codes=tuple(f.get("code", "") for f in detail.flags))


# --- the linking ----------------------------------------------------------------------------------
def link_page_geometry(
    *, page_index: int, sheet: str | None,
    segments: Sequence[tuple[float, float, float, float]],
    curves: Sequence[Sequence[Point]],
    footprints: Sequence[tuple[float, float, float, float]],
    labels: Sequence[TextLine],
    bubbles: Sequence[Any],                # plan_detail_reader.Bubble (bbox, detail_id, target_sheet)
    details: Mapping[tuple[str, str | None], PlanDetail],
) -> PageBeamEnds:
    """Pure core: plain geometry in, links out (testable without a PDF)."""
    circles = _circles_from_curves(curves)
    bubble_circles = [(cx, cy, (rx + ry) / 2) for cx, cy, rx, ry in circles
                      if _in(rx, BUBBLE_RADIUS) and _in(ry, BUBBLE_RADIUS)]
    marker_circles = [(cx, cy, (rx + ry) / 2) for cx, cy, rx, ry in circles
                      if _in(rx, MARKER_RADIUS) and _in(ry, MARKER_RADIUS)]
    graph = _SegmentGraph(segments)

    result = PageBeamEnds(page_index=page_index, sheet=sheet, bubbles_found=len(bubbles))

    # footprints: de-duplicate (each beam is drawn as overlapping triangles) and drop degenerate ones
    boxes: dict[tuple[float, ...], tuple[float, float, float, float]] = {}
    for b in footprints:
        if (b[2] - b[0]) >= MIN_FOOTPRINT_SIDE and (b[3] - b[1]) >= MIN_FOOTPRINT_SIDE:
            boxes[tuple(round(v, 1) for v in b)] = b
    ordered = sorted(boxes.values())
    ends = [_footprint_ends(b) for b in ordered]

    # marker -> bubble (via the bubble circle nearest to each bubble's printed text)
    attached: dict[int, list[BeamEndLink]] = defaultdict(list)     # (footprint*2 + end) -> links
    unattached: list[str] = []
    unlinked: list[str] = []
    linked = 0
    for bub in bubbles:
        bx, by = (bub.bbox[0] + bub.bbox[2]) / 2, (bub.bbox[1] + bub.bbox[3]) / 2
        circle_k = min(range(len(bubble_circles)), default=None,
                       key=lambda k: math.hypot(bubble_circles[k][0] - bx, bubble_circles[k][1] - by))
        if circle_k is None or math.hypot(bubble_circles[circle_k][0] - bx,
                                          bubble_circles[circle_k][1] - by) > BUBBLE_TEXT_TOL:
            unlinked.append(f"{bub.detail_id} (no bubble circle found under the text)")
            continue
        marker_k = _follow_leader(graph, bubble_circles[circle_k], marker_circles)
        if marker_k is None:
            unlinked.append(f"{bub.detail_id} (leader line not followed to a marker)")
            continue
        linked += 1
        mx, my, _ = marker_circles[marker_k]
        dist = sorted(((math.hypot(mx - p[0], my - p[1]), fi * 2 + ei)
                       for fi, pair in enumerate(ends) for ei, (_, p) in enumerate(pair)))
        if not dist or dist[0][0] > MARKER_MAX_DIST:
            unattached.append(f"{bub.detail_id} (marker not on any beam end)")
            continue
        near = [t for t in dist if t[0] <= MARKER_MAX_DIST and t[0] <= dist[0][0] + AMBIGUOUS_BAND]
        ambiguous = len(near) > 1
        for d, slot in near:
            attached[slot].append(_link_for(bub.detail_id, bub.target_sheet, d, ambiguous, details))

    for fi, box in enumerate(ordered):
        name, basis, notes = _name_for(box, labels)
        pair = tuple(
            FootprintEnd(side, pos, tuple(sorted(attached.get(fi * 2 + ei, ()), key=lambda l: l.detail_id)))
            for ei, (side, pos) in enumerate(ends[fi]))
        result.footprints.append(BeamFootprint(page_index, sheet, box, name, basis, notes, pair))  # type: ignore[arg-type]
    result.bubbles_linked = linked
    result.unlinked_bubbles = unlinked
    result.unattached_markers = unattached
    return result


# --- PDF input ------------------------------------------------------------------------------------
def extract_page_geometry(page: Any) -> dict[str, Any]:
    """Segments, curves and footprints from a PyMuPDF page of an MDS plan."""
    segments: list[tuple[float, float, float, float]] = []
    curves: list[list[Point]] = []
    footprints: list[tuple[float, float, float, float]] = []
    for d in page.get_drawings():
        colour = tuple(round(v, 2) for v in d["color"]) if d.get("color") else None
        fill = tuple(round(v, 2) for v in d["fill"]) if d.get("fill") else None
        if colour == LEADER_RED:
            for it in d["items"]:
                if it[0] == "l":
                    segments.append((it[1].x, it[1].y, it[2].x, it[2].y))
                elif it[0] == "c":
                    curves.append([(it[1].x, it[1].y), (it[2].x, it[2].y), (it[3].x, it[3].y), (it[4].x, it[4].y)])
        if fill == FOOTPRINT_FILL:
            r = d["rect"]
            footprints.append((r.x0, r.y0, r.x1, r.y1))
    return {"segments": segments, "curves": curves, "footprints": footprints,
            "labels": lines_from_pymupdf(page)}


def read_pdf_beam_ends(path: str, pages: Sequence[int] | None = None) -> list[PageBeamEnds]:
    """Read the beam-end links for plan pages of an MDS PDF (needs PyMuPDF)."""
    import pymupdf

    readings = read_pdf(path, pages)
    details = _detail_index(readings)
    doc = pymupdf.open(path)
    out = []
    for r in readings:
        geo = extract_page_geometry(doc[r.page_index])
        out.append(link_page_geometry(
            page_index=r.page_index, sheet=r.page_sheet, bubbles=r.bubbles, details=details, **geo))
    return out


# --- table for a plan name -------------------------------------------------------------------------
@dataclass(frozen=True)
class BeamEndTable:
    plan_name: str
    sheet: str | None
    beams: tuple[BeamFootprint, ...]
    issues: tuple[str, ...]
    cell: str
    complete: bool
    selection: Mapping[str, Any] | None = None     # the row's own choice of beam, when it was used

    def as_mapping(self) -> dict[str, Any]:
        return {"plan_name": self.plan_name, "sheet": self.sheet, "cell": self.cell,
                "complete": self.complete, "issues": list(self.issues),
                "basis": NAME_BY_PROXIMITY, "beam_count": len(self.beams),
                "selection": dict(self.selection) if self.selection else None}


def _end_text(end: FootprintEnd) -> str:
    return "NO DETAIL BUBBLE DRAWN" if not end.links else " + ".join(l.text() for l in end.links)


def beam_end_table(pages: Sequence[PageBeamEnds], plan_name: Any, sheet: str | None = None,
                   beam_ref: Any = None, selected_by: Any = None) -> BeamEndTable:
    parsed = parse_plan_name(plan_name)
    if parsed is None:
        return BeamEndTable(str(plan_name), sheet, (), (f"{plan_name!r} IS NOT A PLAN NAME",),
                            "NOT ESTABLISHED", False)
    name = parsed.display
    matches = [b for p in pages for b in p.footprints
               if b.plan_name == name and (sheet is None or p.sheet == sheet)]
    issues: list[str] = []
    if not matches:
        return BeamEndTable(name, sheet, (), (f"NO BEAM LABELLED {name} WAS FOUND ON THE PLAN"
                                              + (f" SHEET {sheet}" if sheet else ""),),
                            "NOT FOUND ON PLAN", False)
    selection: dict[str, Any] | None = None
    if beam_ref is not None and str(beam_ref).strip():
        ref = str(beam_ref).strip()
        who = selected_by.strip() if isinstance(selected_by, str) else ""
        hit = [b for b in matches if b.ref == ref]
        if not who:
            issues.append(f"{name}: THE ROW NAMES THE BEAM {ref} BUT NOT WHO CHOSE IT: CHOICE NOT USED")
        elif not hit:
            issues.append(f"{name}: NO BEAM LABELLED {name} IS AT {ref} ON THE PLAN: CHOICE NOT USED")
        else:
            matches = hit
            selection = {"ref": ref, "selected_by": who, "basis": BEAM_SELECTED}
    sheets = sorted({b.sheet for b in matches if b.sheet})
    if sheet is None and len(sheets) > 1:
        issues.append(f"{name} APPEARS ON SEVERAL SHEETS ({', '.join(sheets)}): SHEET NOT STATED")
    if len(matches) > 1:
        issues.append(f"THE NAME {name} IS SHARED BY {len(matches)} BEAMS ON THE PLAN: "
                      "WHICH ONE THIS ROW IS IS NOT ESTABLISHED")
    parts = []
    for b in matches:
        a, z = b.ends
        for end, tag in ((a, "A"), (z, "B")):
            if not end.links:
                issues.append(f"{name} END {tag}: NO DETAIL BUBBLE DRAWN ON THE PLAN")
            for l in end.links:
                if l.ambiguous:
                    issues.append(f"{name} END {tag}: {l.detail_id} SITS WHERE MORE THAN ONE BEAM MEETS; "
                                  "THE DETAIL TITLE SAYS WHOSE END IT IS (Q5)")
                if not l.resolved:
                    issues.append(f"{name} END {tag}: {l.detail_id} POINTS TO A DETAIL NOT FOUND")
                elif l.end_status != STATUS_PRINTED:
                    issues.append(f"{name} END {tag}: {l.detail_id} DOES NOT DIMENSION THE END POSITION "
                                  "(FLAGGED, NOT WORKED OUT)")
        parts.append(f"A {_end_text(a)} | B {_end_text(z)}")
    cell = (parts[0] if len(parts) == 1
            else f"{len(parts)} BEAMS: " + " ;; ".join(f"[{p}]" for p in parts))
    return BeamEndTable(name, sheet, tuple(matches), tuple(issues), cell, not issues, selection)


def shared_name_choices(pages: Sequence[PageBeamEnds], sheet: str | None = None) -> list[dict[str, Any]]:
    """Every plan name printed on more than one beam, with each candidate's ref, so a person can choose.

    Read-only: it lists, it never picks.  ``end_a`` and ``end_b`` are the end details drawn at each
    end (A is the left or top end on the plan, B the right or bottom end).
    """
    groups: dict[tuple[str | None, str], list[BeamFootprint]] = defaultdict(list)
    for page in pages:
        if sheet is not None and page.sheet != sheet:
            continue
        for b in page.footprints:
            if b.plan_name:
                groups[(page.sheet, b.plan_name)].append(b)
    out = []
    for (sh, name), beams in sorted(groups.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])):
        if len(beams) < 2:
            continue
        candidates = []
        for b in sorted(beams, key=lambda b: (b.bbox[1], b.bbox[0])):
            x0, y0, x1, y1 = b.bbox
            candidates.append({
                "ref": b.ref, "centre_pt": [round((x0 + x1) / 2), round((y0 + y1) / 2)],
                "runs": "horizontally" if (x1 - x0) >= (y1 - y0) else "vertically",
                "end_a": _end_text(b.ends[0]), "end_b": _end_text(b.ends[1])})
        out.append({"sheet": sh, "plan_name": name, "beams": len(beams), "candidates": candidates})
    return out


def attach_end_details(rows: Sequence[Mapping[str, Any]], pages: Sequence[PageBeamEnds]) -> list[dict[str, Any]]:
    """Copies of ``rows`` with an ``end_details`` mapping from each row's ``plan_name`` (and ``plan_sheet``)."""
    out = []
    for row in rows:
        table = beam_end_table(pages, row.get("plan_name"), row.get("plan_sheet"),
                               row.get("plan_beam_ref"), row.get("plan_beam_ref_by"))
        out.append({**row, "end_details": table.as_mapping()})
    # two rows must not claim one beam
    claimed: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(out):
        sel = row["end_details"].get("selection")
        if sel:
            claimed[sel["ref"]].append(i)
    for ref, idx in claimed.items():
        if len(idx) > 1:
            for i in idx:
                others = ", ".join(str(j) for j in idx if j != i)
                d = out[i]["end_details"]
                d["issues"] = [*d["issues"], f"{d['plan_name']}: ROW(S) {others} CHOSE THE SAME BEAM {ref}"]
                d["complete"] = False
    return out
