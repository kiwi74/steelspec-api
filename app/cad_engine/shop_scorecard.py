"""Score SteelSpec's draft package against a real shop set for the same job.

The real shop set (a detailer's drawings) is the benchmark.  This module never changes SteelSpec's output and
never treats a match as proof: a run is matched to a real shop member only when the section is compatible and
the lengths are close enough to be credible (default 500 mm), and each match is reported with its length
difference.  A shop member can also be matched by two runs, or one run by two shop members (a long run split for
transport), and both are reported as such.

What is scored:

* coverage: how many real steel members have a SteelSpec run, and how many runs have a real member;
* section agreement on matched pairs (a design "230 PFC" and a shop "230X75PFC" agree: the detailer completes
  the flange width; a thickness that differs is reported);
* length difference between the scaled grid length and the real cut length;
* cut lengths SteelSpec produced, and whether they equal the real ones;
* which kinds of information the real sheets carry (plates, holes, welds, bolts ...) against ours.
"""
from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.cad_engine.shop_list_parser import FEATURES, ShopSheet, sheet_features

__all__ = ["Section", "parse_section", "sections_compatible", "score", "render_markdown"]

CREDIBLE_MM = 500
CLOSE_MM = 150


@dataclass(frozen=True)
class Section:
    family: str
    depths: tuple[int, ...] = ()
    mass: float | None = None
    flange: int | None = None
    size: int | None = None
    thickness: float | None = None
    raw: str = ""


_UBUC = re.compile(r"(\d{2,3})\s*(UB|UC)\s*(\d+(?:\.\d+)?)")
_PFC = re.compile(r"(\d{2,3})(?:\s*/\s*(\d{2,3}))?(?:\s*[xX]\s*(\d{2,3}))?\s*PFC")
_ANGLE = re.compile(r"(\d{2,3})\s*[xX]\s*(?:(\d{2,3})\s*[xX]\s*)?(\d+(?:\.\d+)?)\s*(EA|UA)\b")
_HOLLOW = re.compile(r"(\d{2,3})\s*[xX]\s*(?:(\d{2,3})\s*[xX]\s*)?(\d+(?:\.\d+)?)\s*(SHS|RHS|CHS)")


def parse_section(text: str | None) -> Section | None:
    """Read a section designation such as 200UB30, 230PFC, 230X75PFC, 250x250x8 SHS or 75X5.0SHS."""
    if not text:
        return None
    t = text.upper().replace("_", " ")
    m = _UBUC.search(t)
    if m:
        return Section(m.group(2), (int(m.group(1)),), mass=float(m.group(3)), raw=text)
    m = _PFC.search(t)
    if m:
        depths = tuple(int(x) for x in (m.group(1), m.group(2)) if x)
        return Section("PFC", depths, flange=int(m.group(3)) if m.group(3) else None, raw=text)
    m = _HOLLOW.search(t)
    if m:
        return Section(m.group(4), size=int(m.group(1)), thickness=float(m.group(3)), raw=text)
    m = _ANGLE.search(t)
    if m:
        return Section(m.group(4), size=int(m.group(1)), thickness=float(m.group(3)), raw=text)
    return None


def sections_compatible(design: Section, shop: Section) -> tuple[bool, str]:
    """(compatible, note).  Compatible means the same member could be meant; note says what differs."""
    if design.family != shop.family:
        return False, ""
    if design.family in ("UB", "UC"):
        ok = design.depths == shop.depths and design.mass == shop.mass
        return ok, ""
    if design.family == "PFC":
        if not set(design.depths) & set(shop.depths):
            return False, ""
        if design.flange and shop.flange and design.flange != shop.flange:
            return False, ""
        return True, ("flange width added by the detailer" if shop.flange and not design.flange else "")
    if design.size != shop.size:
        return False, ""
    if design.thickness != shop.thickness:
        return True, f"thickness differs: design {design.thickness:g} vs shop {shop.thickness:g}"
    return True, ""


def _runs(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for r in manifest.get("runs", []):
        sec = parse_section(r.get("section"))
        out.append({
            "instance": r.get("instance"), "mark": r.get("mark"), "section_text": r.get("section"),
            "section": sec, "grid_mm": r.get("grid_length_mm"), "cut_mm": r.get("cut_length_mm"),
            "start": (r.get("start") or {}).get("type"), "end": (r.get("end") or {}).get("type"),
        })
    return out


def _shop_members(sheets: Sequence[ShopSheet]) -> list[dict[str, Any]]:
    out = []
    for sh in sheets:
        for row in sh.rows:
            if row.kind != "member":
                continue
            sec = parse_section(row.description)
            if sec is None:
                continue
            plates = [r for r in sh.rows if r.kind == "plate"]
            cleats = [r for r in sh.rows if r.kind == "cleat"]
            out.append({
                "mark": row.mark, "description": row.description, "section": sec, "cut_mm": row.length_mm,
                "instances": max(1, row.qty * sh.required), "page": sh.page,
                "plate_rows": len(plates), "cleat_rows": len(cleats),
            })
    return out


def score(manifest: Mapping[str, Any], shop_sheets: Sequence[ShopSheet],
          our_sheet_texts: Mapping[str, str] | None = None, *, credible_mm: int = CREDIBLE_MM,
          close_mm: int = CLOSE_MM) -> dict[str, Any]:
    runs = _runs(manifest)
    shop = _shop_members(shop_sheets)
    remaining = {i: m["instances"] for i, m in enumerate(shop)}

    cands = []
    for ri, r in enumerate(runs):
        if not r["section"] or not r["grid_mm"]:
            continue
        for si, m in enumerate(shop):
            ok, note = sections_compatible(r["section"], m["section"])
            if ok:
                cands.append((abs(r["grid_mm"] - m["cut_mm"]), ri, si, note))
    cands.sort()

    matches: list[dict[str, Any]] = []
    assigned: set[int] = set()
    for diff, ri, si, note in cands:
        if ri in assigned or remaining[si] <= 0 or diff > credible_mm:
            continue
        assigned.add(ri)
        remaining[si] -= 1
        r, m = runs[ri], shop[si]
        matches.append({"run": r["instance"], "design_section": r["section_text"], "shop_mark": m["mark"],
                        "shop_section": m["description"], "grid_mm": r["grid_mm"], "shop_cut_mm": m["cut_mm"],
                        "delta_mm": r["grid_mm"] - m["cut_mm"], "section_note": note, "kind": "single"})

    # a long run that the detailer split into two shop members
    for ri, r in enumerate(runs):
        if ri in assigned or not r["section"] or not r["grid_mm"]:
            continue
        pool = [i for i, m in enumerate(shop) if remaining[i] > 0 and sections_compatible(r["section"], m["section"])[0]]
        best = None
        for a in range(len(pool)):
            for b in range(a + 1, len(pool)):
                if shop[pool[a]]["description"] != shop[pool[b]]["description"]:
                    continue
                total = shop[pool[a]]["cut_mm"] + shop[pool[b]]["cut_mm"]
                d = abs(r["grid_mm"] - total)
                if d <= close_mm and (best is None or d < best[0]):
                    best = (d, pool[a], pool[b], total)
        if best:
            d, a, b, total = best
            assigned.add(ri)
            remaining[a] -= 1
            remaining[b] -= 1
            matches.append({"run": r["instance"], "design_section": r["section_text"],
                            "shop_mark": f'{shop[a]["mark"]}+{shop[b]["mark"]}',
                            "shop_section": shop[a]["description"], "grid_mm": r["grid_mm"],
                            "shop_cut_mm": total, "delta_mm": r["grid_mm"] - total, "section_note": "",
                            "kind": "split"})

    unmatched = []
    for ri, r in enumerate(runs):
        if ri in assigned:
            continue
        if not r["section"]:
            why = "section not readable as a standard designation"
        elif not r["grid_mm"]:
            why = "no length read from the plan"
        else:
            near = [(abs(r["grid_mm"] - m["cut_mm"]), m, sections_compatible(r["section"], m["section"])[1])
                    for m in shop if sections_compatible(r["section"], m["section"])[0]]
            if near:
                d, m, note = min(near, key=lambda x: x[0])
                why = f'nearest same-section shop member {m["mark"]} {m["cut_mm"]} mm is {d} mm away (not credible)'
                if note.startswith("thickness"):
                    why += f"; {note}"
            else:
                why = "no shop member with this section"
        unmatched.append({"run": r["instance"], "section": r["section_text"], "grid_mm": r["grid_mm"], "why": why})

    matched_shop_marks = {i for i, m in enumerate(shop) if remaining[i] < m["instances"]}
    shop_unmatched = [{"mark": m["mark"], "section": m["description"], "cut_mm": m["cut_mm"],
                       "instances": m["instances"], "page": m["page"]}
                      for i, m in enumerate(shop) if i not in matched_shop_marks]

    deltas = [abs(m["delta_mm"]) for m in matches if m["kind"] == "single"]
    sec_notes = [m for m in matches if m["section_note"].startswith("thickness")]
    cut_made = [r for r in runs if r["cut_mm"]]
    cut_right = 0
    for m in matches:
        r = next(x for x in runs if x["instance"] == m["run"])
        if r["cut_mm"] and r["cut_mm"] == m["shop_cut_mm"]:
            cut_right += 1

    plate_rows = sum(m["plate_rows"] for m in shop)
    cleat_rows = sum(m["cleat_rows"] for m in shop)
    real_feat = {f: sum(1 for s in shop_sheets if s.features.get(f)) for f in FEATURES}
    ours = {}
    texts = our_sheet_texts or {}
    for f in FEATURES:
        ours[f] = sum(1 for t in texts.values() if sheet_features(t).get(f))
    summary = {
        "runs": len(runs), "runs_with_length": sum(1 for r in runs if r["grid_mm"]),
        "runs_matched": len(matches), "runs_unmatched": len(unmatched),
        "shop_member_marks": len(shop), "shop_member_instances": sum(m["instances"] for m in shop),
        "shop_marks_matched": len(matched_shop_marks),
        "shop_instances_matched": sum(m["instances"] - remaining[i] for i, m in enumerate(shop)),
        "section_agree": len(matches) - len(sec_notes), "section_thickness_differs": len(sec_notes),
        "length_within_close": sum(1 for d in deltas if d <= close_mm),
        "length_within_credible": len(deltas),
        "median_abs_delta_mm": statistics.median(deltas) if deltas else None,
        "cut_lengths_produced": len(cut_made), "cut_lengths_equal_to_shop": cut_right,
        "shop_plate_rows": plate_rows, "shop_cleat_rows": cleat_rows,
        "plate_rows_we_produce": 0, "cleat_rows_we_produce": 0,
        "real_sheets": len(shop_sheets), "our_sheets": len(texts),
    }
    return {"summary": summary, "matches": matches, "runs_unmatched": unmatched,
            "shop_members_unmatched": shop_unmatched,
            "features": {"real_sheets_with": real_feat, "our_sheets_with": ours,
                         "real_sheet_count": len(shop_sheets), "our_sheet_count": len(texts)},
            "method": {"credible_mm": credible_mm, "close_mm": close_mm,
                       "note": "Matching is by compatible section and length proximity, not by position on the plan; "
                               "a match is a candidate, not proof."}}


def render_markdown(result: Mapping[str, Any], *, title: str = "SteelSpec scorecard") -> str:
    s = result["summary"]
    L = [f"# {title}", ""]
    L.append("Benchmark: the real shop set. Matches are candidates by section and length, not proof.")
    L.append("")
    L.append("| Measure | Result |")
    L.append("|---|---|")
    L.append(f"| Runs SteelSpec drafted | {s['runs']} (with a scaled length: {s['runs_with_length']}) |")
    L.append(f"| Runs with a credible real counterpart | {s['runs_matched']} of {s['runs']} |")
    L.append(f"| Real steel member marks | {s['shop_member_marks']} ({s['shop_member_instances']} pieces) |")
    L.append(f"| Real pieces that SteelSpec has a run for | {s['shop_instances_matched']} of {s['shop_member_instances']} |")
    L.append(f"| Section agrees on matched runs | {s['section_agree']} of {s['runs_matched']} (thickness differs: {s['section_thickness_differs']}) |")
    L.append(f"| Scaled length within {result['method']['close_mm']} mm of the real cut | {s['length_within_close']} of {s['length_within_credible']} single matches |")
    L.append(f"| Median length difference | {s['median_abs_delta_mm']} mm |")
    L.append(f"| Cut lengths SteelSpec produced | {s['cut_lengths_produced']} of {s['runs']} (equal to real: {s['cut_lengths_equal_to_shop']}) |")
    L.append(f"| Real plate and cleat rows | {s['shop_plate_rows']} plates, {s['shop_cleat_rows']} cleats; SteelSpec produces {s['plate_rows_we_produce']} |")
    L.append("")
    L.append("## What the real sheets carry, against ours")
    L.append("")
    L.append("| Information | Real sheets | Our sheets |")
    L.append("|---|---|---|")
    f = result["features"]
    for k in FEATURES:
        L.append(f"| {k.replace('_', ' ')} | {f['real_sheets_with'][k]} of {f['real_sheet_count']} | {f['our_sheets_with'][k]} of {f['our_sheet_count']} |")
    L.append("")
    L.append("## Matched runs")
    L.append("")
    L.append("| Run | Design section | Real mark | Real section | Scaled grid | Real cut | Difference | Note |")
    L.append("|---|---|---|---|---|---|---|---|")
    for m in result["matches"]:
        note = ("split member; " if m["kind"] == "split" else "") + m["section_note"]
        L.append(f"| {m['run']} | {m['design_section']} | {m['shop_mark']} | {m['shop_section']} | {m['grid_mm']} | {m['shop_cut_mm']} | {m['delta_mm']:+d} | {note} |")
    L.append("")
    L.append("## Runs with no credible counterpart")
    L.append("")
    for u in result["runs_unmatched"]:
        L.append(f"- {u['run']} ({u['section']}, {u['grid_mm']}): {u['why']}")
    L.append("")
    L.append("## Real shop members SteelSpec has no run for")
    L.append("")
    by = {}
    for u in result["shop_members_unmatched"]:
        by.setdefault(u["section"], []).append(f"{u['mark']} ({u['cut_mm']} mm x{u['instances']})")
    for sec, items in sorted(by.items()):
        L.append(f"- {sec}: " + ", ".join(items))
    return "\n".join(L) + "\n"
