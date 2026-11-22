"""M2.6 (T6.1, T6.2): the design-versus-shop reconciliation for a job whose design set prints no lengths.

The Cecil Road design set prints member MARKS and SECTIONS but no lengths.  The shop contract (C1159)
prints lengths, quantities and assemblies.  This module records, side by side, what each says and where
they differ.  The rule it keeps is the project's own: the design drawings decide, and a shop value is only
ever an observation about the shop's drawings.  So:

* every shop value is labelled SHOP-OBSERVED and is never promoted to a design value;
* a design length is NOT PRINTED, never filled from a shop length;
* pairing is by section name only: it says two strings look alike, not that two members are the same
  member;
* a difference is listed with its status and what it needs; nothing is resolved here.  ``resolved`` is
  always 0 because only a named person can resolve one;
* the input is the recorded pairing file, treated as recorded evidence; the shop PDFs are not read here.

Nothing is read from a shop drawing, assumed or inferred.
"""
from __future__ import annotations

import datetime
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "REQUIRED_KEYS", "NOT_PRINTED", "SAME_DESIGNATION", "SAME_FAMILY", "DIFFERENT", "NO_COUNTERPART",
    "load_pairing", "compare_sections", "build_reconciliation", "render_reconciliation",
]

REQUIRED_KEYS = (
    "job", "design_set", "shop_contract", "design_schedule_as_printed", "design_prints_member_lengths",
    "shop_straight_members", "shop_curved_level1", "shop_assembly_members", "section_pairing_by_name_only",
    "design_marks_with_no_shop_section_found_in_provided_files", "discrepancies",
)
NOT_PRINTED = "NOT PRINTED ON THE DESIGN SHEETS"
SAME_DESIGNATION = "SAME DESIGNATION ONCE SPACES ARE IGNORED"
SAME_FAMILY = "SAME FAMILY AND FIRST DIMENSION; THE REST IS WRITTEN OR SIZED DIFFERENTLY"
DIFFERENT = "DIFFERENT DESIGNATIONS"
NO_COUNTERPART = "NO SHOP COUNTERPART IN THE FILES SUPPLIED"
_FAMILIES = ("UB", "UC", "PFC", "SHS", "RHS", "CHS", "EA")
_STATUS_WORDS = {
    "CONFLICTED": "OPEN CONFLICT", "CONFLICTED_OR_DETAILER_COMPLETION": "OPEN CONFLICT",
    "INFO": "INFORMATION", "NOT_ESTABLISHED": "NOT ESTABLISHED",
}


def load_pairing(path: str | Path) -> dict[str, Any]:
    """Read the recorded pairing file and refuse one that lacks any required part."""
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError("the pairing file must hold a JSON object")
    missing = [k for k in REQUIRED_KEYS if k not in data]
    if missing:
        raise ValueError(f"the pairing file lacks: {', '.join(missing)}")
    return data


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", str(text).upper())


def _family(text: str) -> str | None:
    """The one section family a string names (a family code with no letter either side), else None."""
    found = set(re.findall(r"(?<![A-Z])(" + "|".join(_FAMILIES) + r")(?![A-Z])", str(text).upper()))
    return found.pop() if len(found) == 1 else None


def compare_sections(design: str, shop: str) -> str:
    """How two section strings relate.  This compares text only and decides nothing about the members."""
    shop_text = re.sub(r"\(.*?\)", "", str(shop))
    d, s = _squash(design), _squash(shop_text)
    if d == s:
        return SAME_DESIGNATION
    fd, fs = _family(design), _family(shop_text)
    first_d, first_s = re.search(r"\d+(?:\.\d+)?", d), re.search(r"\d+(?:\.\d+)?", s)
    if fd and fd == fs and first_d and first_s and first_d.group() == first_s.group():
        return SAME_FAMILY
    return DIFFERENT


def build_reconciliation(pairing: Mapping[str, Any]) -> dict[str, Any]:
    """The reconciliation rows.  Never resolves anything and never copies a shop value into a design field."""
    design = pairing["design_schedule_as_printed"]
    paired = pairing["section_pairing_by_name_only"]
    absent = set(pairing["design_marks_with_no_shop_section_found_in_provided_files"])
    conflicts = [{"index": i, "item": str(c.get("item", "")), "status": _STATUS_WORDS.get(str(c.get("status")), "NOT CLASSIFIED"),
                  "recorded_status": str(c.get("status", "")), "needs": str(c.get("note", "")),
                  "owner": "NOT ASSIGNED", "resolved": False}
                 for i, c in enumerate(pairing["discrepancies"], start=1)]
    rows = []
    for mark, printed in design.items():
        shop = paired.get(mark)
        if shop is not None:
            relation = compare_sections(printed, shop)
        elif mark in absent:
            relation = NO_COUNTERPART
        else:
            relation = "NOT PAIRED AND NOT LISTED AS MISSING"
        linked = [c["index"] for c in conflicts if str(c["item"]).split(" ", 1)[0] == mark
                  or f" {mark} " in f" {c['item'].replace(',', ' ')} "]
        rows.append({"mark": mark, "design_section": str(printed), "design_length": NOT_PRINTED,
                     "shop_section": None if shop is None else str(shop), "relation": relation,
                     "conflicts": linked, "status": "UNRESOLVED: PAIRED BY SECTION NAME ONLY"})
    counts = {
        "design_marks": len(design),
        "design_marks_without_shop_counterpart": sum(1 for r in rows if r["relation"] == NO_COUNTERPART),
        "shop_straight_members": len(pairing["shop_straight_members"]),
        "shop_curved_members": len(pairing["shop_curved_level1"]),
        "shop_assembly_member_rows": len(pairing["shop_assembly_members"]),
        "design_prints_member_lengths": bool(pairing["design_prints_member_lengths"]),
        "conflicts": sum(1 for c in conflicts if c["status"] == "OPEN CONFLICT"),
        "resolved": 0,
    }
    return {"job": str(pairing["job"]), "design_set": str(pairing["design_set"]),
            "shop_contract": str(pairing["shop_contract"]), "rows": rows, "conflicts": conflicts,
            "counts": counts}


def render_reconciliation(
    path: str | Path, rec: Mapping[str, Any], *, package_id: str, issue_date: datetime.date,
    drawing_number: str = "SS-REC-001", revision: str = "A",
) -> Path:
    from app.cad_engine.shop_part_sheet import BANNER_INCOMPLETE, _Canvas, _table
    from app.drawing_generator.sheet_layout import SheetMetadata, draw_notes_area, draw_sheet_frame

    rows = list(rec["rows"])
    chunks = [rows[i:i + 18] for i in range(0, len(rows), 18)] or [[]]
    count = len(chunks)
    c = rec["counts"]
    cv = _Canvas(path)
    cv.c.setTitle("SteelSpec design versus shop reconciliation")
    for number, chunk in enumerate(chunks, start=1):
        metadata = SheetMetadata(
            project_name=rec["job"], package_id=package_id, drawing_number=drawing_number,
            drawing_title="DESIGN VERSUS SHOP RECONCILIATION", revision=revision, date=issue_date.isoformat(),
            scale="NTS", units="mm", status=BANNER_INCOMPLETE, drawn_by="STEELSPEC", checked_by="NOT CHECKED",
            approval="NOT APPROVED — ENGINEER APPROVAL REQUIRED", sheet_number=number, sheet_count=count,
            sheet_class="SCHEDULE", source="RECORDED PAIRING FILE")
        zones = draw_sheet_frame(cv, metadata, title="DESIGN VERSUS SHOP RECONCILIATION")
        bottom = max(zones.notes[3] + 4.0, zones.title_block[3] + 10.0)
        y = zones.tables[3]
        if number == 1:
            y = _table(cv, 14, y, (10, 150, 38, 62, 30, 90),
                       ("NO", "DIFFERENCE OR GAP", "STATUS", "WHAT IT NEEDS", "OWNER", "RESOLVED"),
                       [(str(k["index"]), k["item"], k["status"], k["needs"], k["owner"],
                         "NO: ONLY A NAMED PERSON CAN RESOLVE IT") for k in rec["conflicts"]],
                       title="DIFFERENCES AND GAPS THE RECORDED PAIRING FOUND", size=5.6, line_mm=2.6, bottom=bottom)
            y -= 4
        _table(cv, 14, y, (16, 52, 44, 62, 70, 36, 100),
               ("MARK", "DESIGN SECTION AS PRINTED", "DESIGN LENGTH", "SHOP SECTION (SHOP-OBSERVED)",
                "HOW THE TWO STRINGS RELATE", "CONFLICT NO", "STATUS"),
               [(r["mark"], r["design_section"], r["design_length"], r["shop_section"] or "—", r["relation"],
                 ", ".join(str(i) for i in r["conflicts"]) or "—", r["status"]) for r in chunk],
               title=f"DESIGN MARKS AGAINST THE SHOP'S SECTIONS ({number} OF {count})", size=5.6, line_mm=2.6,
               bottom=bottom)
        if number == count:
            draw_notes_area(cv, [
                f"{c['design_marks']} DESIGN MARKS; {c['design_marks_without_shop_counterpart']} HAVE NO SHOP "
                f"COUNTERPART IN THE FILES SUPPLIED; {c['conflicts']} OPEN CONFLICTS; {c['resolved']} RESOLVED.  "
                f"SHOP SIDE RECORDED: {c['shop_straight_members']} STRAIGHT MEMBERS, {c['shop_curved_members']} CURVED, "
                f"{c['shop_assembly_member_rows']} ASSEMBLY MEMBER ROWS.",
                "THE DESIGN SET PRINTS NO MEMBER LENGTHS.  EVERY LENGTH ON THE SHOP SIDE IS SHOP-OBSERVED, READ FROM "
                "THE SHOP'S OWN DRAWINGS, AND IS NEVER A DESIGN VALUE.  NO DESIGN LENGTH IS FILLED FROM IT.",
                "PAIRING IS BY SECTION NAME ONLY: IT SAYS TWO STRINGS LOOK ALIKE, NOT THAT TWO MEMBERS ARE THE SAME.",
                "NOTHING HERE IS RESOLVED.  A DIFFERENCE STAYS OPEN UNTIL A NAMED PERSON RESOLVES IT.  THIS SHEET "
                "DOES NOT SAY THE JOB IS READY FOR FABRICATION.",
                f"DESIGN SET: {rec['design_set']}.  SHOP CONTRACT: {rec['shop_contract']}.  PACKAGE {package_id}."],
                zones.notes)
        if number < count:
            cv.c.showPage()
    cv.save()
    return Path(path)
