"""Detail-sheet reader: find every detail on a sheet, give a reader one detail at a time, keep what it read as
unconfirmed rows.

WHY
===
The earlier automatic read of the Sarsfield details sheet got 28% of the printed facts and attached eight labels to
the wrong detail or read timber as steel.  The cause was structural: the whole sheet was read at once, so nothing
tied a label to its own detail.  This module makes the detail the unit of reading.

THE STEPS (each one separate and testable)
==========================================
1. ``find_titles``: detail titles from OCR word boxes, found two ways -- a "DETAIL"/"SECTION" keyword with a
   numbered bubble (this office's own convention), or a whole caption line set apart by an underline rather than a
   keyword (a different office's convention; needs the page as an ink mask, see ``_ink_image`` in
   ``scripts/read_detail_sheet.py``).  Pure function over word boxes (and, for the underline check, the ink mask),
   so it does not care which OCR produced them.
2. ``windows_for_titles``: one deliberately GENEROUS window per title: sideways to beyond the midpoint to the next
   title in its row, upward to the row above.  Windows overlap their neighbours on purpose: a tight box that clips a
   wide detail loses facts silently, while an overlap is visible and the reader is told which detail is its target.
3. The reader (a vision model, or a recorded reading) is shown one window with the target title marked and returns
   ``{"detail": "35", "reference": "S102", "items": [...]}`` in the reading-test item format.
4. ``reading_to_rows``: the reading as SteelSpec connection rows.  Every row says who read it and when, carries
   CONFIRM in its remarks, and is never an engineer's approval.  A printed quantity or grade that was not read stays
   NOT ESTABLISHED; nothing is assumed here.  Each row also carries the item's ``association`` (member, member end,
   component, what it connects, the evidence and whether that association is explicit/derived/inferred/unresolved);
   an item the drawing does not place keeps NOT ESTABLISHED and UNRESOLVED rather than an invented location.

WHAT IT DOES NOT DO
===================
It does not decide that a reading is right.  ``app/accuracy/reading_eval`` measures a reader against an answer key,
and a person confirms rows through the corrections mechanism.  A title hidden by linework is not found (reported by
``coverage``), and plans (members, marks, bubbles) are a different problem this module does not touch.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["Title", "Window", "find_titles", "windows_for_titles", "coverage", "reading_to_rows", "assume_holes",
           "TITLE_WORDS", "READ_STATUS", "ASSOCIATION_STATUSES"]

TITLE_WORDS = ("DETAIL", "SECTION")
READ_STATUS = "MODEL_READING_UNCONFIRMED"
ASSOCIATION_STATUSES = ("EXPLICIT", "DERIVED", "INFERRED", "UNRESOLVED")
_NOT = "NOT ESTABLISHED"


@dataclasses.dataclass(frozen=True)
class Title:
    word: str
    left: float
    top: float
    width: float
    height: float
    #: "keyword" (an OCR word reading DETAIL or SECTION, with a bubble number to its right -- this box is just the
    #: word, not the title's full displayed width) or "line" (a whole caption line found by its underline, whose
    #: box already covers the title's full displayed width -- see ``find_titles``).  Only changes how far past this
    #: title's own box its displayed group reaches (``_group_left``/``_group_right``) and where its centre falls.
    kind: str = "keyword"

    @property
    def cx(self) -> float:
        if self.kind == "line":
            # the whole caption is the title; its own box is already the full displayed group
            return self.left + self.width / 2
        # the bubble with the number sits to the right of the word; the group's middle is about there
        return self.left + self.width * 1.1

    @property
    def cy(self) -> float:
        return self.top + self.height / 2


@dataclasses.dataclass(frozen=True)
class Window:
    title: Title
    box: tuple[int, int, int, int]            # x0, y0, x1, y1 on the page
    target_box: tuple[int, int, int, int]     # the title group, to be marked on the crop
    row: int
    #: True for a window placed in an unusually wide gap between two titles, where a title may be hidden by
    #: linework.  It has no title to mark; the reader is asked for the detail nearest the centre, if any.
    synthetic: bool = False


def find_titles(words: Sequence[Mapping[str, Any]], *, min_conf: float = 60.0, ink: Any = None) -> list[Title]:
    """Title words among OCR words (``text``, ``left``, ``top``, ``width``, ``height``, optional ``conf``).

    Two ways a title is found, kept side by side (neither replaces the other):
      - a **keyword** title: an OCR word reading DETAIL or SECTION, this office's own convention (a short word with
        a numbered bubble to its right).  Only the title-sized ones are kept: a title is set much larger than note
        text, so words shorter than 70% of the tallest matching word are dropped (this removes "DETAIL" inside a
        note or the sheet's own name).  When ``ink`` is given, a further check drops a keyword hit whose own OCR
        line is crowded by a real neighbouring line of prose (``_keyword_isolated``) -- "DETAIL" said in passing
        inside a wrapped note, "REFER TO ARCHITECTURAL DETAIL 42/A.1005 FOR JOINERY FIXING.", rather than used as a
        caption.  This tolerates the short scale note ("1:10") this office glues directly under every real bubble,
        which a plain isolation check would otherwise mistake for crowding and use to drop every real title.
      - a **line** title: a whole caption line, found from ``ink`` (the page as a 255/0 mask -- see
        ``_ink_image``) rather than from any particular word, because a different office's convention sets a title
        apart from body notes with a rule underneath it instead of a keyword (``_underlined_titles``; a plain
        caption like "CONCRETE WALL BASE PLATE" or "ENGINEERS REFERENCE: 1-SD10 BRACE TO REAR OF FIREPLACE"
        contains neither DETAIL nor SECTION).  Only checked when ``ink`` is given: a caller with OCR words alone --
        a hand-built test fixture, say -- gets keyword titles only, exactly as before.
    """
    hits = []
    for w in words:
        text = re.sub(r"[^A-Z]", "", str(w.get("text") or "").upper())
        try:
            conf = float(w.get("conf", 100))
            box = [float(w[k]) for k in ("left", "top", "width", "height")]
        except (KeyError, TypeError, ValueError):
            continue
        if text in TITLE_WORDS and conf >= min_conf and box[2] > 0 and box[3] > 0:
            hits.append(Title(text, *box))
    if hits:
        heights = sorted(t.height for t in hits)
        usual = heights[len(heights) // 2]
        # the usual title height; an OCR box swollen by touching linework is still a title
        hits = [t for t in hits if t.height >= 0.7 * usual]
    if ink is not None:
        lines = _lines(words)
        # a real keyword title is its own isolated line (the bubble number sits beside it, not more OCR text);
        # "DETAIL"/"SECTION" said in passing inside a multi-line note -- "REFER TO ARCHITECTURAL DETAIL 42/A.1005
        # FOR JOINERY FIXING." -- sits on a line packed against the note's other lines, and is dropped by the same
        # isolation test a line title has to pass (see ``_isolated``).  A fixture with OCR words but no tesseract
        # block/par/line numbering gets no lines back (see ``_lines``), so every keyword hit is kept unchanged.
        hits = [t for t in hits if _keyword_isolated(t, lines)]
        hits = hits + _underlined_titles(words, ink, exclude=hits, lines=lines)
    return sorted(hits, key=lambda t: (t.top, t.left))


def _lines(words: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """OCR words grouped into text lines using tesseract's own block/paragraph/line numbering (present in the TSV
    this reader actually runs on).  A caller whose words lack that numbering -- a hand-built test fixture, say --
    gets no lines back: a no-op, not an error, since the underline-based title check just finds nothing to add."""
    groups: dict[tuple[int, int, int], list[Mapping[str, Any]]] = {}
    for w in words:
        try:
            key = (int(w["block_num"]), int(w["par_num"]), int(w["line_num"]))
        except (KeyError, TypeError, ValueError):
            continue
        groups.setdefault(key, []).append(w)
    lines = []
    for ws in groups.values():
        boxes = []
        for w in ws:
            try:
                boxes.append([float(w[k]) for k in ("left", "top", "width", "height")])
            except (KeyError, TypeError, ValueError):
                continue
        if not boxes:
            continue
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[0] + b[2] for b in boxes)
        bottom = max(b[1] + b[3] for b in boxes)
        text = " ".join(str(w.get("text") or "").strip() for w in ws if str(w.get("text") or "").strip())
        if text:
            lines.append({"text": text, "left": left, "top": top, "width": right - left, "height": bottom - top})
    return lines


def _keyword_isolated(
    title: Title, lines: Sequence[Mapping[str, Any]], *, min_isolation: float = 1.1, ignore_max_chars: int = 12,
) -> bool:
    """Whether a keyword title's own OCR line is free of a crowding neighbour -- a different check from
    ``_isolated``, and not a reuse of it, because this office's own convention glues a short scale note ("1:10",
    "N.T.S.") directly under every DETAIL/SECTION bubble with no gap at all, which ``_isolated`` would read as
    "crowded" and wrongly drop every real keyword title on a Sarsfield-style sheet.  So a neighbouring line within
    ``ignore_max_chars`` characters -- the scale note, or a stray OCR read of nearby linework -- does not count as
    crowding; only a real line of surrounding prose does.  This is what tells a bubble caption with its scale note
    apart from a sentence that happens to contain the word DETAIL or SECTION -- "REFER TO ARCHITECTURAL DETAIL
    42/A.1005 FOR JOINERY FIXING." -- whose neighbouring lines are themselves full of other words.  ``True`` when
    the word's line cannot be found at all (no tesseract line numbering, or an odd case where boxes do not line
    up): this check only ever removes a hit, never requires one, so "can't tell" keeps the keyword-only behaviour.
    """
    cx, cy = title.left + title.width / 2, title.top + title.height / 2
    index = next((i for i, line in enumerate(lines)
                  if line["left"] <= cx <= line["left"] + line["width"]
                  and line["top"] <= cy <= line["top"] + line["height"]), None)
    if index is None:
        return True
    line = lines[index]
    l, t, w, h = line["left"], line["top"], line["width"], line["height"]
    if h <= 0:
        return True
    above = below = None
    for j, other in enumerate(lines):
        if j == index or other["left"] + other["width"] < l or other["left"] > l + w:
            continue
        if len(other["text"].strip()) <= ignore_max_chars:
            continue
        if other["top"] + other["height"] <= t:
            gap = t - (other["top"] + other["height"])
            above = gap if above is None else min(above, gap)
        elif other["top"] >= t + h:
            gap = other["top"] - (t + h)
            below = gap if below is None else min(below, gap)
    return (above is None or above >= min_isolation * h) and (below is None or below >= min_isolation * h)


def _underline_coverage(ink: Any, left: float, top: float, width: float, height: float) -> float:
    """The widest share of ``width`` covered by one continuous ink run just below a text line: an underline is a
    single solid rule, where ordinary text leaves gaps between words and letters.  0 when there is no ink there."""
    band_top = max(0, int(top + height * 0.85))
    band_bottom = min(ink.height, int(top + height * 1.6))
    x0, x1 = max(0, int(left)), min(ink.width, int(left + width))
    if band_bottom <= band_top or x1 <= x0:
        return 0.0
    strip = ink.crop((x0, band_top, x1, band_bottom))
    if strip.getbbox() is None:
        return 0.0
    best = run = 0
    for col in range(strip.width):
        inked = strip.crop((col, 0, col + 1, strip.height)).getbbox() is not None
        run = run + 1 if inked else 0
        best = max(best, run)
    return best / strip.width


def _isolated(lines: Sequence[Mapping[str, Any]], index: int, *, min_ratio: float = 1.1) -> bool:
    """Whether ``lines[index]`` has a real gap (at least ``min_ratio`` line-heights) to the nearest other line that
    shares any horizontal span, directly above it and directly below it.  A table row -- a revision-history entry,
    a firm's address block -- sits hard against its neighbours on both sides; a one-off caption does not.  This is
    what tells a title apart from the sheet's own title block, which can otherwise pass every other check here (it
    is short, underlined-looking and wide relative to its height, the same as a real caption)."""
    line = lines[index]
    l, t, w, h = line["left"], line["top"], line["width"], line["height"]
    if h <= 0:
        return False
    above = below = None
    for j, other in enumerate(lines):
        if j == index or other["left"] + other["width"] < l or other["left"] > l + w:
            continue
        if other["top"] + other["height"] <= t:
            gap = t - (other["top"] + other["height"])
            above = gap if above is None else min(above, gap)
        elif other["top"] >= t + h:
            gap = other["top"] - (t + h)
            below = gap if below is None else min(below, gap)
    return (above is None or above >= min_ratio * h) and (below is None or below >= min_ratio * h)


def _underlined_titles(
    words: Sequence[Mapping[str, Any]], ink: Any, *, exclude: Sequence[Title], lines: Sequence[Mapping[str, Any]] | None = None,
    min_run: float = 0.9, min_chars: int = 18, min_ratio: float = 15.0, min_isolation: float = 1.1,
) -> list[Title]:
    """Title lines found by their underline rather than by a DETAIL/SECTION keyword (see ``find_titles``).

    Four checks, each catching a different kind of look-alike, all needed together (checked against both Sarsfield
    S401/S402 and a details sheet from a different office, Rowe Baetens' Cheltenham job, 15 December 2026): the
    line must be reasonably long (``min_chars``) and wide for its height (``min_ratio`` -- this is what tells a
    caption from a short dimension figure sitting over a continuous dimension line, which is otherwise a perfect
    underline look-alike), mostly covered by one solid ink run just below it (``min_run``), and isolated from the
    nearest other text line above and below (``min_isolation`` -- this is what tells a caption from the sheet's own
    title block: a revision-history row or a firm's address passes every other check here, but sits hard against
    its neighbouring rows, where a one-off caption does not).
    """
    lines = _lines(words) if lines is None else lines
    out = []
    for index, line in enumerate(lines):
        if line["height"] <= 0 or len(line["text"]) < min_chars or line["width"] / line["height"] < min_ratio:
            continue
        if any(not (line["left"] + line["width"] < t.left or t.left + t.width < line["left"]
                    or line["top"] + line["height"] < t.top or t.top + t.height < line["top"]) for t in exclude):
            continue  # the same physical title, already found by its keyword
        if not _isolated(lines, index, min_ratio=min_isolation):
            continue
        if _underline_coverage(ink, line["left"], line["top"], line["width"], line["height"]) >= min_run:
            out.append(Title(line["text"], line["left"], line["top"], line["width"], line["height"], kind="line"))
    return out


def _rows(titles: Sequence[Title]) -> list[list[Title]]:
    rows: list[list[Title]] = []
    unit = sorted(t.height for t in titles)[len(titles) // 2]
    for title in sorted(titles, key=lambda t: t.cy):
        if rows and abs(title.cy - sum(t.cy for t in rows[-1]) / len(rows[-1])) <= 6 * unit:
            rows[-1].append(title)
        else:
            rows.append([title])
    return [sorted(r, key=lambda t: t.left) for r in rows]


def _group_left(title: Title, unit: float) -> float:
    """Left edge of a title's own displayed group: a small margin before its text, either kind."""
    return title.left - 0.3 * unit


def _group_right(title: Title, unit: float) -> float:
    """Right edge of a title's own displayed group.  A "keyword" title's box is just the word, with its bubble
    number further right still, so this reaches well past it; a "line" title's box is already the full caption, so
    only a small margin is added."""
    pad = 4.2 * unit if title.kind == "keyword" else 0.3 * unit
    return title.left + title.width + pad


def windows_for_titles(
    titles: Sequence[Title], page_width: int, page_height: int, *, overlap: float = 0.35,
    gap_factor: float = 1.6,
) -> list[Window]:
    """One generous window per title (see the module docstring).  ``overlap`` is how far past the midpoint to the
    neighbouring title a window reaches, as a fraction of the distance to that neighbour.

    A window starts at the page top unless a title in an **earlier row** has its full displayed title group
    (its own text, plus a trailing bubble number for a keyword title) inside the window's horizontal span: only a
    title that can actually appear in the crop constrains its top.  A row with a single title takes its missing
    side from the nearest title in another row, reaching to that title's displayed group rather than to the middle
    of the gap, so a wide lone detail is not clipped before the gutters can be measured.  Same-row neighbours keep
    the existing ``overlap``.
    """
    if not titles:
        return []
    rows = _rows(titles)
    unit = sorted(t.height for t in titles)[len(titles) // 2]
    out: list[Window] = []
    for r, row in enumerate(rows):
        gaps = [b.cx - a.cx for a, b in zip(row, row[1:])]
        usual_gap = sorted(gaps)[len(gaps) // 2] if gaps else page_width / 3
        single = len(row) == 1
        for i, title in enumerate(row):
            if single:
                left_other = next((t for t in sorted(titles, key=lambda t: t.cx, reverse=True)
                                   if t.cx < title.cx and t is not title), None)
                right_other = next((t for t in sorted(titles, key=lambda t: t.cx)
                                    if t.cx > title.cx and t is not title), None)
                x0 = _group_left(left_other, unit) if left_other is not None else title.cx - usual_gap
                x1 = (_group_right(right_other, unit)
                      if right_other is not None else title.cx + usual_gap * 1.3)
            else:
                left_gap = (title.cx - row[i - 1].cx) if i else None
                right_gap = (row[i + 1].cx - title.cx) if i + 1 < len(row) else None
                x0 = title.cx - (left_gap * (0.5 + overlap) if left_gap else usual_gap)
                x1 = title.cx + (right_gap * (0.5 + overlap) if right_gap else usual_gap * 1.3)
            # only an earlier-row title whose displayed group can fall inside this window may lower its top
            above = [t for prev in rows[:r] for t in prev
                     if _group_left(t, unit) < x1 and _group_right(t, unit) > x0]
            top = max((t.top + t.height + 1.5 * unit for t in above), default=0.0)
            bottom = max(t.top + t.height for t in row) + 4.0 * unit
            box = (max(0, int(x0)), max(0, int(top)), min(page_width, int(x1)), min(page_height, int(bottom)))
            target = (int(_group_left(title, unit)), int(title.top - 1.0 * unit),
                      int(_group_right(title, unit)), int(title.top + title.height + 1.6 * unit))
            out.append(Window(title, box, target, r))
    # a gap much wider than the sheet's usual spacing may hide a detail whose title OCR could not read
    all_gaps = sorted(b.cx - a.cx for row in rows for a, b in zip(row, row[1:]))
    if all_gaps:
        usual = all_gaps[len(all_gaps) // 2]
        for r, row in enumerate(rows):
            for a, b in zip(row, row[1:]):
                if b.cx - a.cx > gap_factor * usual:
                    mid = (a.cx + b.cx) / 2
                    ghost = Title("?", mid - a.width * 1.1, (a.top + b.top) / 2, a.width, a.height)
                    same = next(w for w in out if w.title is a)
                    half = usual * (0.5 + overlap)
                    box = (max(0, int(mid - half)), same.box[1], min(page_width, int(mid + half)), same.box[3])
                    out.append(Window(ghost, box, (0, 0, 0, 0), r, synthetic=True))
    return out


def coverage(windows: Sequence[Window], key_boxes: Mapping[str, Sequence[float]]) -> dict[str, Any]:
    """How well the windows cover an answer key's detail boxes: for each key detail, the window whose title lies in
    its box, and the share of the key box inside that window.  A key detail with no such window was not found."""
    per: dict[str, Any] = {}
    for number, (kx0, ky0, kx1, ky1) in key_boxes.items():
        match = next((w for w in windows if kx0 <= w.title.cx <= kx1 and ky0 <= w.title.cy <= ky1), None)
        if match is None:
            per[number] = {"found": False, "covered": 0.0}
            continue
        x0, y0, x1, y1 = match.box
        inter = max(0.0, min(kx1, x1) - max(kx0, x0)) * max(0.0, min(ky1, y1) - max(ky0, y0))
        area = (kx1 - kx0) * (ky1 - ky0)
        per[number] = {"found": True, "covered": round(inter / area, 3) if area else 0.0, "window": list(match.box)}
    found = [d for d in per.values() if d["found"]]
    return {"details": per, "key_details": len(per), "titles_found": len(found),
            "fully_covered": sum(1 for d in found if d["covered"] >= 0.98),
            "not_found": [n for n, d in per.items() if not d["found"]],
            "clipped": {n: d["covered"] for n, d in per.items() if d["found"] and d["covered"] < 0.98}}


def _dims(item: Mapping[str, Any]) -> list[float]:
    out = []
    for v in item.get("dims_mm") or []:
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            out.append(float(v))
    return sorted(out, reverse=True)


def _strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v).strip() for v in value if v is not None and str(v).strip()]


def _association(item: Mapping[str, Any]) -> dict[str, Any]:
    """What the drawing says the item belongs to, with every unstated part kept as NOT ESTABLISHED.

    The reader may return no association at all (an older reading, or a general note): then the row says
    UNRESOLVED rather than guessing.  A status outside the four accepted words is downgraded to UNRESOLVED, and an
    association with no member, position, component or connection is UNRESOLVED whatever it claims.
    """
    raw = item.get("association")
    raw = raw if isinstance(raw, Mapping) else {}
    member = str(raw.get("member") or "").strip()
    member_end = str(raw.get("member_end") or "").strip()
    component = str(raw.get("component") or "").strip()
    evidence = str(raw.get("evidence") or "").strip()
    status = str(raw.get("status") or "").strip().upper()
    if status not in ASSOCIATION_STATUSES:
        status = "UNRESOLVED"
    connects = _strings(raw.get("connects"))
    conflicts = _strings(raw.get("conflicts"))
    if not any((member, member_end, component, connects)):
        status = "UNRESOLVED"
    return {"member": member or _NOT, "member_end": member_end or _NOT,
            "component": component or _NOT, "connects": connects,
            "association_evidence": evidence or _NOT,
            "association_status": status, "association_conflicts": conflicts}


def reading_to_rows(
    reading: Mapping[str, Any], *, sheet: str, reader: str, read_on: str, id_prefix: str = "SS-RD",
) -> dict[str, list[dict[str, Any]]]:
    """Connection rows from ``{"<detail>": {"reference": "S102", "items": [...]}}`` (or a bare item list per detail).

    Plates: the printed figures are always kept in ``printed_dims``.  The smallest is taken as the thickness (a plate
    or flat is always called up with its thickness as the smallest figure); with three figures the other two are
    width and length, with two the larger is the width and the length stays NOT ESTABLISHED, with one only the
    thickness is known.  ``dims_basis`` says which case applied.
    """
    rows: dict[str, list[dict[str, Any]]] = {"bolt_rows": [], "weld_rows": [], "plate_rows": [], "section_rows": []}
    for number in sorted(reading, key=lambda n: (len(str(n)), str(n))):
        entry = reading[number]
        items = entry.get("items", []) if isinstance(entry, Mapping) else entry
        ref = (entry.get("reference") if isinstance(entry, Mapping) else None) or sheet
        detail = f"{number}/{ref}"
        counts = {"P": 0, "B": 0, "W": 0}
        remark = f"READ {read_on} BY {reader} FROM {sheet} DETAIL {number}; CONFIRM"

        def new_id(letter: str) -> str:
            counts[letter] += 1
            return f"{id_prefix}-{sheet}-D{number}-{letter}{counts[letter]}"

        for item in items if isinstance(items, list) else []:
            if not isinstance(item, Mapping):
                continue
            kind = str(item.get("kind") or "").lower()
            label = str(item.get("text") or "").strip()
            base = {"detail": detail, "read_status": READ_STATUS, "read_by": reader, "read_on": read_on,
                    "printed_text": label, "remarks": remark, **_association(item)}
            if kind in ("plate", "cleat", "flat", "stiffener"):
                dims = _dims(item)
                if not dims:
                    continue
                if len(dims) > 3:      # more than a size: not safe to say which figure is which
                    thickness = width = length = _NOT
                    basis = "MORE THAN THREE PRINTED FIGURES: NOT ASSIGNED"
                else:
                    thickness = f"{dims[-1]:g}"
                    width = f"{dims[-2]:g}" if len(dims) >= 2 else _NOT
                    length = f"{dims[0]:g}" if len(dims) == 3 else _NOT
                    basis = {1: "ONE PRINTED FIGURE: THE THICKNESS", 2: "TWO PRINTED FIGURES: SMALLER IS THE THICKNESS",
                             3: "THREE PRINTED FIGURES: SMALLEST IS THE THICKNESS"}[len(dims)]
                mass = (f"{dims[0] * dims[1] * dims[2] * 7850e-9:.2f}" if len(dims) == 3 else None)  # derived, steel
                rows["plate_rows"].append({
                    **base, "part_id": new_id("P"), "type": label or kind,
                    "thickness": thickness, "width": width, "length": length, "printed_dims": dims,
                    "dims_basis": basis,
                    "grade": _NOT, "quantity": None, "mass_kg": mass})
            elif kind in ("fastener", "bolt", "anchor", "screw"):
                size = str(item.get("size") or "").strip().upper()
                if not size:
                    continue
                grade = str(item.get("grade") or "").strip()
                qty = item.get("qty")
                rows["bolt_rows"].append({
                    **base, "connection_id": new_id("B"), "type": kind, "parts": "—", "size": size,
                    "grade": grade or _NOT, "grade_status": "FACT" if grade else "NOT_ESTABLISHED",
                    "qty_per_detail": qty if isinstance(qty, int) and not isinstance(qty, bool) else None,
                    "hole": _NOT, "hole_status": "NOT_ESTABLISHED"})
            elif kind == "weld":
                size = item.get("size_mm")
                ok = isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0
                rows["weld_rows"].append({
                    **base, "connection_id": new_id("W"), "type": str(item.get("type") or "weld"),
                    "size": f"{size:g}" if ok else _NOT, "size_status": "FACT" if ok else "NOT_ESTABLISHED",
                    "length": _NOT})
            elif kind == "section" and str(item.get("designation") or "").strip():
                rows["section_rows"].append({**base, "designation": str(item["designation"]).strip()})
    return rows


_NOT_A_BOLT = ("SCREW", "CHEMSET", "ANCHOR", "H.D", "HD BOLT", "NELSON", "STUD")


def assume_holes(rows: Mapping[str, list[dict[str, Any]]], practice: Any) -> int:
    """Fill each bolt row's hole from the practice profile's hole rule (R1), flagged ASSUMED, in place.

    Only for rows whose printed label reads as a bolt: screws, chemsets, anchors and cast-in bolts are left NOT
    ESTABLISHED.  Returns how many rows were filled.  With ``practice`` None nothing changes.
    """
    from app.cad_engine.detailer_practice import STATUS_ASSUMED, assume_hole_diameter

    filled = 0
    for row in rows.get("bolt_rows", []):
        label = str(row.get("printed_text") or "").upper()
        if any(word in label for word in _NOT_A_BOLT) or row.get("hole_status") != "NOT_ESTABLISHED":
            continue
        assumed = assume_hole_diameter(bolt_size=row.get("size"), printed_diameter_mm=None, conflicted_fields=(),
                                       profile=practice)
        if assumed is not None:
            row["hole"], row["hole_status"] = f"{assumed.value:g} (ASSUMED {assumed.rule_id})", STATUS_ASSUMED
            filled += 1
    return filled
