"""Read the SHOP MATERIAL LIST block that a detailer prints on each real shop sheet.

This is the benchmark side of the scorecard: it turns a real shop set (text layer of the PDF) into rows
(mark, description, grade, length, quantity, weight) plus a list of which kinds of information the sheet
carries (welds, holes, bolts, plates ...).  It never invents a value: a row that does not parse is left out
and the sheet's ``unparsed_pages`` count says so.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

__all__ = ["ShopRow", "ShopSheet", "parse_sheet_text", "parse_pdf", "sheet_features", "FEATURES"]

# one material-list row: MARK DESCRIPTION GRADE LENGTH QTY [SURFACE] WEIGHT
_ROW = re.compile(
    r"(?:^|\s)(?:MK\s+)?([A-Za-z]{0,4}\d{1,4}[A-Za-z]?)\s+(\S+)\s+(\d{3}\+?)\s+(\d{1,5})\s+(\d+)"
    r"\s+(?:(\d+\.\d+)\s+)?(\d+\.\d+)\s*$"
)
# a row whose mark and description are on one line and grade/length/qty/weight on the next
_ROW_HEAD = re.compile(r"^\s*(?:MK\s+)?([A-Za-z]{0,4}\d{1,4}[A-Za-z]?)\s+(\d{2,3}[Xx][\w.Xx]+)\s*$")
_ROW_TAIL = re.compile(r"^\s*(\d{3}\+?)\s+(\d{1,5})\s+(\d+)\s+(?:(\d+\.\d+)\s+)?(\d+\.\d+)\s*$")
_REQ = re.compile(r"(\d+)\s+REQ'D AS DRN MARKED\s+(\S+)")
_TITLE_LEN = re.compile(r"(\d{2,3}[\w.]+)\s+x\s+(\d{2,5})\s+LENGTH")
_MEMBER_DESC = re.compile(r"(UB|UC|PFC|SHS|RHS|CHS|EA)\b|(UB|UC|PFC|SHS|RHS|CHS)\d*$")

FEATURES = (
    "section_designation", "cut_length_value", "grade", "quantity_and_mark", "total_weight",
    "plate_rows", "cleat_rows", "hole_data", "weld_note", "bolt_list", "section_view", "allocation_table",
)


@dataclass(frozen=True)
class ShopRow:
    mark: str
    description: str
    grade: str
    length_mm: int
    qty: int
    surface_m2: float | None
    weight_kg: float
    kind: str  # member | plate | cleat | other


@dataclass(frozen=True)
class ShopSheet:
    page: int
    drawing_mark: str | None
    required: int
    rows: tuple[ShopRow, ...]
    features: dict[str, bool]
    general_notes: tuple[tuple[str, str], ...] = ()  # (kind, text) printed in the title block


def _kind(mark: str, desc: str) -> str:
    """member | plate | cleat | fixing | other.

    Detailers number parts differently (Strucad: 001 / PL001 / CL001; another house: M001 / P018 / C019), so the
    kind comes from the description first and the mark prefix second.
    """
    m = mark.upper()
    d = desc.upper()
    if re.search(r"STUD|STARTER|ROD|BOLT|ANCHOR", d):
        return "fixing"
    if re.search(r"(PL|FL)$", d):
        return "plate"
    if m.startswith("CL") or re.match(r"C\d", m):
        return "cleat"
    if m.startswith("PL") or re.match(r"P\d", m):
        return "plate"
    if (re.match(r"\d", m) or re.match(r"M\d", m) or re.match(r"CRV\d", m)) and _MEMBER_DESC.search(d):
        return "member"
    return "other"


def _rows(text: str) -> list[ShopRow]:
    out: list[ShopRow] = []
    pending: tuple[str, str] | None = None
    for line in text.splitlines():
        m = _ROW.search(line)
        if m:
            mark, desc, grade, length, qty, surface, weight = m.groups()
            out.append(ShopRow(mark, desc, grade, int(length), int(qty),
                               float(surface) if surface else None, float(weight), _kind(mark, desc)))
            pending = None
            continue
        h = _ROW_HEAD.match(line)
        if h:
            pending = (h.group(1), h.group(2))
            continue
        t = _ROW_TAIL.match(line)
        if t and pending:
            grade, length, qty, surface, weight = t.groups()
            out.append(ShopRow(pending[0], pending[1], grade, int(length), int(qty),
                               float(surface) if surface else None, float(weight), _kind(*pending)))
            pending = None
    return out


def sheet_features(text: str, rows: list[ShopRow] | None = None) -> dict[str, bool]:
    """Which kinds of information a sheet carries.  The same detectors run on real and generated sheets.

    A value counts only when a number or a real entry is present: "GRADE NOT ESTABLISHED" is not a grade.
    """
    up = text.upper()
    rows = rows if rows is not None else _rows(text)
    return {
        "section_designation": any(r.kind == "member" for r in rows)
        or bool(re.search(r"\d\s*(?:UB|UC)\s*\d+|\d\s*(?:PFC|SHS|RHS|CHS)\b", up)),
        "cut_length_value": bool(rows) and any(r.kind == "member" for r in rows)
        or bool(re.search(r"CUT LENGTH\s+(?:\(?~?\)?)\d{3,5}", up)),
        "grade": bool(re.search(r"\bGRADE\s+\d{3}\+?\b|STEEL GRADE\s+\d{3}", up)) or any(r.grade for r in rows),
        "quantity_and_mark": bool(_REQ.search(up)) or bool(re.search(r"\bQTY\s+\d", up)),
        "total_weight": bool(re.search(r"\bTOTAL(?:\s+WEIGHT|\s+WT)?\s+[\d.]+(?:\s*KG)?", up)),
        "plate_rows": any(r.kind == "plate" for r in rows) or bool(re.search(r"\bPL\d{2,4}\b", up)),
        "cleat_rows": any(r.kind == "cleat" for r in rows),
        "hole_data": bool(re.search(r"\bHLS\b|\bHOLES?\s+\d", up)),
        "weld_note": "ALL WELDS" in up,
        "bolt_list": "BOLT LIST" in up,
        "section_view": bool(re.search(r"(?:SECTION|VIEW)\s+[A-Z]\s*-\s*[A-Z]", up)),
        "allocation_table": "ALLOCATION TO" in up,
    }


_NOTE_PATTERNS = (
    ("weld", re.compile(r"ALL WELDS[^\n]*?(?:UNO|U\.N\.O\.)(?: IN ACCORDANCE WITH NZS ?\d+)?")),
    ("hole", re.compile(r"ALL HOLES [^\n]*?\d+ ?MM[^\n]*?(?:UNO|U\.N\.O\.)")),
    ("notch", re.compile(r"ALL NOTCHES TO HAVE \d+ ?MM RADIUS \(MIN\) AT INTERNAL CORNERS")),
    ("marking", re.compile(r"ALL MEMBERS AND ASSEMBLY MARKS TO BE HARD STAMPED")),
    ("material", re.compile(r"ALL MATERIAL GRADES TO BE IN ACCORDANCE WITH NZS ?\d+")),
    ("inspection", re.compile(r"\d+% OF FPBW TO BE TESTED BY EXTERNAL INSPECTOR")),
    ("grade", re.compile(r"STEEL GRADE \d{3}\+?")),
)


def general_notes(text: str) -> tuple[tuple[str, str], ...]:
    """The standing notes a detailer prints on every sheet (weld size, hole size, notch radius, grade ...)."""
    found = []
    up = text.upper().replace("Ø", "")
    for kind, pat in _NOTE_PATTERNS:
        for m in pat.finditer(up):
            found.append((kind, re.sub(r"\s+", " ", m.group(0)).strip()))
    return tuple(dict.fromkeys(found))


def parse_sheet_text(text: str, page: int = 0) -> ShopSheet:
    rows = _rows(text)
    req = _REQ.search(text)
    if req and not any(r.mark == req.group(2) for r in rows):
        # the list row did not parse (unusual layout): fall back to the "SECTION x LENGTH" line the detailer
        # prints under the drawing.  The weight and grade are left empty rather than guessed.
        t = _TITLE_LEN.search(text)
        if t and _kind(req.group(2), t.group(1)) == "member":
            rows.append(ShopRow(req.group(2), t.group(1), "", int(t.group(2)), 1, None, 0.0, "member"))
    return ShopSheet(page=page, drawing_mark=req.group(2) if req else None,
                     required=int(req.group(1)) if req else 1, rows=tuple(rows),
                     features=sheet_features(text, rows), general_notes=general_notes(text))


def parse_pdf(path: str | Path) -> list[ShopSheet]:
    """Parse every page of a shop PDF with ``pdftotext -layout`` (poppler must be installed)."""
    info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, check=True).stdout
    pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    sheets = []
    for p in range(1, pages + 1):
        txt = subprocess.run(["pdftotext", "-layout", "-f", str(p), "-l", str(p), str(path), "-"],
                             capture_output=True, text=True, check=True).stdout
        sheets.append(parse_sheet_text(txt, p))
    return sheets
