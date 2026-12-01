"""MDS plan detail reader: what the engineer's printed E-xx details say about a connection.

Blair Ashton's rule, relayed by Chad Sunde on 19 Nov 2026: always go by the architectural and
structural steel plans.  A measurement off the Fabrication Solutions (shop) drawings never
replaces or overrides the plans.  This module therefore reads MDS plan pages only.  It has no
input from any shop set and never will.

WHAT IT DOES
============
For each detail on an MDS plan page (a title tag ``E-xx`` at title size, with the title strip
``<sections> to <sections> (n)``, the sheet code and the scale next to it) it returns, with the
position of every item on the page:

* the title as printed, and the section names in it;
* bolt notes (``2/M24 bolts at gauge to suit beam``), section labels, other notes, and every
  printed dimension number, each marked ``PRINTED_ON_PLAN`` (a note longer than 60 characters is
  kept as ``general_note``, because it may be a sheet-wide note and not this detail's own);
* a seat length ONLY where a number sits directly above the word "Seating" (E-06 prints 200);
* what the end position of the beam is, which is either the printed seat or ``NOT_ESTABLISHED``;
* the detail bubbles on the plan (``E-23`` with ``A-16`` beneath, and the beam label beside it),
  resolved to the detail they point to, across sheets.

WHAT IT DOES NOT DO
===================
* It does not interpret dimension lines.  It lists the numbers a detail prints.  Which two
  features a number spans (flange tip to web tip, web tip to supporting web) is read from the
  drawing by a person.  This is why every bolted beam-to-beam end comes back ``NOT_ESTABLISHED``:
  on E-18 and E-25 the 40 | 40 chain ends at the web tip and no dimension reaches the supporting
  web (Blair, 19 Nov: flag it, do not work it out).
* It does not scale anything.  A scaled seat is a suggestion that lives on Blair's review page
  (orange, unconfirmed); it is not a plan value and is not produced here.
* It does not apply any rule, any default or any shop cut.  It carries no CONFIRMED status; the
  evidence-status namespace is still open (see the M2.0.3 report).
* It is not wired into the member schedule, the package builder or any renderer.

Where the text of a detail is ambiguous the reader says so (``AMBIGUOUS_DIGITS``: ``3030`` on
E-21 could be 30 | 30 with the gap lost, so it is kept raw and flagged).
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

__all__ = [
    "STATUS_PRINTED", "STATUS_UNLABELLED", "STATUS_NOT_ESTABLISHED", "RULE_SOURCE",
    "TextLine", "PlanItem", "Bubble", "PlanDetail", "PageReading",
    "read_page", "read_pdf", "lines_from_pymupdf",
]

STATUS_PRINTED = "PRINTED_ON_PLAN"
STATUS_UNLABELLED = "PRINTED_UNLABELLED"      # a number is printed but no label says what it is
STATUS_NOT_ESTABLISHED = "NOT_ESTABLISHED"

RULE_SOURCE = ("Blair Ashton, relayed by Chad Sunde, 19 Nov 2026: always go by the plans; the "
               "shop drawings are never a source (project doc "
               "steelspec-principle-plans-over-shop-2026-11-19)")

TITLE_SIZE = 14.0            # title tags and the title strip are set at about 15.4 pt
_TAG = re.compile(r"^E-\d\d$")
_TAG_ANY = re.compile(r"^E-\d\d[AB]?$")
_SHEET = re.compile(r"^A-\s?\d\d$")
_SCALE = re.compile(r"^1:\d+$")
_BOLT = re.compile(r"(\d+)\s*/\s*M(\d+)")
_SECTION = re.compile(r"^\d{2,3}\s?(UC|UB|PFC|TFC|SHS|RHS|CHS|EA|UA|WB|WC|TFB)\b", re.I)
_NUMERIC = re.compile(r"^\d+(?:\s\d+)*$")
_BEAM_LABEL = re.compile(r"^(R?B\d+)\s*:\s*(.+)$")
_SEAT_WORDS = re.compile(r"hold\s*down|seating|\bblock\b", re.I)
_TITLE_BLOCK_MARKS = ("scale:", "issued:", "project #:", "revision #:")


@dataclass(frozen=True)
class TextLine:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    size: float

    @property
    def h(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class PlanItem:
    kind: str                       # bolt | section_label | seat | dimension | note | level_note
    text: str
    status: str
    bbox: tuple[float, float, float, float]
    value: Any = None
    remark: str = ""


@dataclass(frozen=True)
class Bubble:
    detail_id: str
    target_sheet: str
    bbox: tuple[float, float, float, float]
    page_index: int
    nearby_labels: tuple[tuple[str, float], ...] = ()   # (label text, distance in pt), nearest first
    resolved: bool = False
    cross_sheet: bool = False


@dataclass
class PlanDetail:
    detail_id: str
    sheet: str | None
    scale: str | None
    page_index: int
    title: str | None
    title_sections: tuple[str, ...]
    title_suffix: str | None
    window: tuple[float, float, float, float]
    items: list[PlanItem] = field(default_factory=list)
    end_position: dict[str, Any] = field(default_factory=dict)
    flags: list[dict[str, str]] = field(default_factory=list)
    bubbles: list[Bubble] = field(default_factory=list)

    @property
    def title_quantity(self) -> int | None:
        """The number in brackets at the end of the title, read as a QUANTITY (Blair, Q4, 1 Dec 2026).

        "250UC73 to 200UC46 (1)" prints one of that connection; "(3)" prints three.  It is a count of places, not a
        variant or a revision, and not a member: it never creates "2 off" rows (every member is still numbered
        individually) and never changes ``title_sections``.  ``None`` where the title prints no bracketed number
        (A-12 E-02 to E-04), which is not the same as one.  A property, so ``to_dict`` and every reading are unchanged.
        """
        return int(self.title_suffix) if self.title_suffix and self.title_suffix.isdigit() else None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PageReading:
    page_index: int
    page_sheet: str | None
    details: list[PlanDetail]
    bubbles: list[Bubble]
    unresolved_bubbles: list[Bubble]
    source: str = RULE_SOURCE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------------------------
# input

def lines_from_pymupdf(page: Any) -> list[TextLine]:
    """Text lines of a PyMuPDF page (one TextLine per printed line, tallest span sets the size)."""
    out: list[TextLine] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                x0, y0, x1, y1 = line["bbox"]
                out.append(TextLine(x0, y0, x1, y1, text, max(s["size"] for s in line["spans"])))
    return out


# --------------------------------------------------------------------------------------------
# reading one page

def _is_title_tag(l: TextLine) -> bool:
    return bool(_TAG_ANY.fullmatch(l.text)) and l.size >= TITLE_SIZE


def _overlaps(l: TextLine, win: tuple[float, float, float, float]) -> bool:
    cx, cy = (l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2     # a line belongs to the window its centre is in
    return win[0] <= cx <= win[2] and win[1] <= cy <= win[3]


def _window(tag: TextLine, tags: Sequence[TextLine], lines: Sequence[TextLine]
            ) -> tuple[float, float, float, float]:
    row = [l for l in lines
           if abs(l.y0 - tag.y0) < 10 and tag.x0 + 5 < l.x0 < tag.x0 + 520
           and not _TAG_ANY.fullmatch(l.text)]
    right = max([l.x1 for l in row] or [tag.x0 + 400])
    block_left = min([l.x0 for l in lines if l.text.strip().lower() in _TITLE_BLOCK_MARKS and l.x0 > tag.x0] or [1e9])
    above = [t for t in tags if abs(t.x0 - tag.x0) < 60 and t.y0 < tag.y0 - 20]
    top = max([t.y0 + 42 for t in above] or [tag.y0 - 330])
    top = max(top, tag.y0 - 330)
    return (tag.x0 - 8, top, min(right + 30, block_left - 5), tag.y0 + 38)   # never into the title block


def _title(tag: TextLine, lines: Sequence[TextLine]) -> tuple[str | None, str | None, str | None]:
    """(title, sheet, scale) from the title strip next to a tag."""
    strip = [l for l in lines if l.size >= TITLE_SIZE and l is not tag and tag.x0 - 10 < l.x0 < tag.x0 + 520]
    same_row = sorted([l for l in strip if abs(l.y0 - tag.y0) < 10
                       and not _TAG_ANY.fullmatch(l.text) and not _SHEET.fullmatch(l.text)
                       and not _SCALE.fullmatch(l.text)], key=lambda l: l.x0)
    below = [l for l in strip if 8 <= l.y0 - tag.y0 <= 24]
    sheet = next((l.text.replace(" ", "") for l in below if _SHEET.fullmatch(l.text) and l.x0 < tag.x0 + 20), None)
    scale = next((l.text for l in below if _SCALE.fullmatch(l.text)), None)
    title = " ".join(l.text for l in same_row) or None
    return title, sheet, scale


def _split_title(title: str | None) -> tuple[tuple[str, ...], str | None]:
    if not title:
        return (), None
    m = re.search(r"\((\d+)\)\s*$", title)
    suffix = m.group(1) if m else None
    core = re.sub(r"\(\d+\)\s*$", "", title).strip()
    parts = tuple(p.strip() for p in re.split(r"\s+to\s+", core, flags=re.I) if p.strip())
    return parts, suffix


def _group_notes(lines: Sequence[TextLine]) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Join the consecutive lines of one note ("2/M24 bolts at" + "gauge to suit beam")."""
    groups: list[list[TextLine]] = []
    for l in sorted(lines, key=lambda l: (round(l.x0 / 4), l.y0)):
        if groups:
            g = groups[-1][-1]
            if (abs(g.x0 - l.x0) <= 4 and 0 <= l.y0 - g.y0 <= 14 and abs(g.size - l.size) < 0.3
                    and not _NUMERIC.fullmatch(l.text) and not _NUMERIC.fullmatch(g.text)):
                groups[-1].append(l)
                continue
        groups.append([l])
    out = []
    for g in groups:
        out.append((" ".join(x.text for x in g),
                    (min(x.x0 for x in g), min(x.y0 for x in g), max(x.x1 for x in g), max(x.y1 for x in g))))
    return out


def _classify(text: str, bbox: tuple[float, float, float, float], seat_lookup: dict[str, float]
              ) -> PlanItem:
    if len(text) > 60 and not _BOLT.search(text):     # sheet-wide notes, not this detail's own
        return PlanItem("general_note", text, STATUS_PRINTED, bbox,
                        remark="long note inside the detail window; may be a sheet-wide note")
    bolt = _BOLT.search(text)
    if bolt:
        return PlanItem("bolt", text, STATUS_PRINTED, bbox,
                        {"count": int(bolt.group(1)), "size": f"M{bolt.group(2)}"})
    if text in seat_lookup:
        return PlanItem("seat", text, STATUS_PRINTED, bbox, {"mm": int(text)},
                        "number printed directly above the word Seating")
    if re.search(r"seating\s+height", text, re.I):
        return PlanItem("level_note", text, STATUS_PRINTED, bbox)
    if _SECTION.match(text):
        return PlanItem("section_label", text, STATUS_PRINTED, bbox)
    if _NUMERIC.fullmatch(text):
        item = PlanItem("dimension", text, STATUS_PRINTED, bbox, [int(v) for v in text.split()])
        return item
    return PlanItem("note", text, STATUS_PRINTED, bbox)


def _read_detail(tag: TextLine, tags: Sequence[TextLine], lines: Sequence[TextLine],
                 page_index: int) -> PlanDetail:
    win = _window(tag, tags, lines)
    title, sheet, scale = _title(tag, lines)
    sections, suffix = _split_title(title)
    d = PlanDetail(tag.text, sheet, scale, page_index, title, sections, suffix, win)

    body = []
    for l in lines:
        if not _overlaps(l, win) or l.y1 >= tag.y0 + 30:
            continue
        if l.size >= TITLE_SIZE:                              # titles, tags, sheet codes, scales
            continue
        if l.size < 8.5:                                      # tiny print: bubbles, title blocks, references
            continue
        if any(b.text == l.text and abs(b.x0 - l.x0) < 1 and abs(b.y0 - l.y0) < 1 for b in body):
            continue                                          # the same text printed twice in one place
        body.append(l)

    # a seat is a number directly above the word "Seating"
    seat_lookup: dict[str, float] = {}
    seat_labels = [l for l in body if l.text.strip().lower() == "seating"]
    for lab in seat_labels:
        cands = [n for n in body if _NUMERIC.fullmatch(n.text) and " " not in n.text
                 and abs((n.x0 + n.x1) / 2 - (lab.x0 + lab.x1) / 2) < 30 and 0 < lab.y0 - n.y0 < 25]
        if cands:
            n = min(cands, key=lambda n: lab.y0 - n.y0)
            seat_lookup[n.text] = lab.y0 - n.y0
    consumed = {id(l) for l in seat_labels if any(
        _NUMERIC.fullmatch(n.text) and n.text in seat_lookup
        and abs((n.x0 + n.x1) / 2 - (l.x0 + l.x1) / 2) < 30 and 0 < l.y0 - n.y0 < 25 for n in body)}

    numeric = [l for l in body if _NUMERIC.fullmatch(l.text)]
    others = [l for l in body if not _NUMERIC.fullmatch(l.text) and id(l) not in consumed]
    for text, bbox in _group_notes(others):
        d.items.append(_classify(text, bbox, seat_lookup))
    for l in sorted(numeric, key=lambda l: (l.y0, l.x0)):
        d.items.append(_classify(l.text, (l.x0, l.y0, l.x1, l.y1), seat_lookup))

    _decide_end_position(d)
    return d


def _decide_end_position(d: PlanDetail) -> None:
    seats = [i for i in d.items if i.kind == "seat"]
    bolts = [i for i in d.items if i.kind == "bolt"]
    text_all = " ".join(i.text for i in d.items if i.kind in ("bolt", "level_note", "note")
                        ) + " " + (d.title or "")
    seat_like = bool(_SEAT_WORDS.search(text_all))

    if not d.title:
        d.flags.append({"code": "TITLE_NOT_FOUND",
                        "reason": "no title text was found next to the detail tag (it may be hidden or clipped "
                                  "on the plan); the sections joined by this detail are not read"})
    for i in d.items:
        if i.kind != "dimension":
            continue
        for tok in i.text.split():
            if len(tok) >= 4:
                half = len(tok) // 2
                guess = (f" ({tok[:half]} | {tok[half:]} if the gap was lost)"
                         if len(tok) % 2 == 0 and tok[:half] == tok[half:] else "")
                d.flags.append({"code": "AMBIGUOUS_DIGITS", "item": i.text,
                                "reason": f"{tok} may be a long dimension or numbers run together{guess}; "
                                          "read it from the drawing, nothing is assumed"})

    if seats:
        d.end_position = {"status": STATUS_PRINTED, "kind": "seat", "mm": seats[0].value["mm"],
                          "basis": "seat length printed on the plan detail"}
        return

    if seat_like:
        unlabelled = [i for i in d.items if i.kind == "dimension"]
        d.end_position = {"status": STATUS_NOT_ESTABLISHED, "kind": "seat",
                          "basis": "no number is printed above the word Seating"}
        d.flags.append({"code": "SEAT_NOT_PRINTED",
                        "reason": "this is a seat detail but no labelled seat length is printed"
                                  + (" (unlabelled numbers: " + ", ".join(i.text for i in unlabelled) + ")"
                                     if unlabelled else "")})
        for i in unlabelled:
            d.flags.append({"code": "UNLABELLED_NUMBER", "item": i.text,
                            "reason": f"{i.text} is printed but nothing says it is the seat; a person must say"})
        return

    if bolts:
        d.end_position = {"status": STATUS_NOT_ESTABLISHED, "kind": "bolted_end",
                          "basis": "the reader lists printed dimensions but does not interpret dimension lines"}
        d.flags.append({"code": "END_POSITION_NOT_ESTABLISHED",
                        "reason": "bolted end: the distance from the beam end to the supporting member is "
                                  "flagged, not worked out (Blair, 19 Nov); read the printed dimensions "
                                  "against the drawing"})
        return

    d.end_position = {"status": STATUS_NOT_ESTABLISHED, "kind": "unknown",
                      "basis": "no bolt note and no seat label found in the detail window"}
    d.flags.append({"code": "NO_END_INFORMATION", "reason": "nothing in the window says how the end is made"})


# --------------------------------------------------------------------------------------------
# bubbles

def _bubbles(lines: Sequence[TextLine], page_index: int) -> list[Bubble]:
    labels = [(l, m) for l in lines if (m := _BEAM_LABEL.match(l.text))]
    out = []
    for l in lines:
        if not _TAG_ANY.fullmatch(l.text) or l.size >= TITLE_SIZE or l.size > 9:
            continue
        sheet = next((s.text.replace(" ", "") for s in lines
                      if _SHEET.fullmatch(s.text) and s.size < 9 and abs(s.x0 - l.x0) < 8 and 0 < s.y0 - l.y0 < 15), None)
        if sheet is None:
            continue
        cx, cy = (l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2
        near = sorted(((m.group(1) + ": " + m.group(2).strip(),
                        round(((((x.x0 + x.x1) / 2) - cx) ** 2 + (((x.y0 + x.y1) / 2) - cy) ** 2) ** 0.5, 1))
                       for x, m in labels), key=lambda t: t[1])
        near = tuple(t for t in near if t[1] <= 45)
        out.append(Bubble(l.text, sheet, (l.x0, l.y0, l.x1, l.y1), page_index, near))
    return out


def read_page(lines: Iterable[TextLine], page_index: int = 0) -> PageReading:
    """Read every E-xx detail on one MDS plan page, and the bubbles that point to details."""
    L = list(lines)
    tags = [l for l in L if _is_title_tag(l)]
    details = [_read_detail(t, tags, L, page_index) for t in tags]
    bubbles = _bubbles(L, page_index)
    sheet_votes = Counter(d.sheet for d in details if d.sheet)
    page_sheet = sheet_votes.most_common(1)[0][0] if sheet_votes else None
    return PageReading(page_index, page_sheet, details, bubbles, [])


def read_pdf(path: str, pages: Sequence[int] | None = None) -> list[PageReading]:
    """Read MDS plan pages from a PDF (PyMuPDF), then resolve bubbles across sheets.

    ``pages`` are zero-based indexes; default is every page.  A bubble ``E-23`` over ``A-16``
    resolves to the detail tagged E-23 whose sheet code is A-16, on whichever page it is.
    """
    import pymupdf  # imported here so the pure functions work without it

    doc = pymupdf.open(path)
    idx = list(pages) if pages is not None else list(range(len(doc)))
    readings = [read_page(lines_from_pymupdf(doc[i]), i) for i in idx]
    resolve_bubbles(readings)
    return readings


def resolve_bubbles(readings: Sequence[PageReading]) -> None:
    by_key: dict[tuple[str, str | None], PlanDetail] = {}
    for r in readings:
        for d in r.details:
            by_key.setdefault((d.detail_id, d.sheet), d)
    for r in readings:
        resolved: list[Bubble] = []
        for b in r.bubbles:
            # the exact printed tag only: E-06B is its own detail, never a variant of E-06
            target = by_key.get((b.detail_id, b.target_sheet))
            nb = Bubble(b.detail_id, b.target_sheet, b.bbox, b.page_index, b.nearby_labels,
                        resolved=target is not None,
                        cross_sheet=bool(r.page_sheet and b.target_sheet != r.page_sheet))
            resolved.append(nb)
            if target is not None:
                target.bubbles.append(nb)
            else:
                r.unresolved_bubbles.append(nb)
        r.bubbles = resolved
