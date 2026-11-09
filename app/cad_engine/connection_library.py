"""A library of what real detailers actually do, built from real shop sets.

Every entry is an OBSERVATION: "in job X, the detailer put these plates on a 250UC73".  Nothing here is a rule.
An entry becomes a SteelSpec default only when a named person (a fabricator) confirms it, and the library carries
no confirmation field it could fake: ``confirmed_by`` is always empty when it is built.

What it records:

* standing notes per job (weld size, hole size, notch radius, grade, inspection), so that a default is shown with
  the job and detailer it comes from and the places where jobs disagree;
* grades by section family per job;
* plate and flat-bar sizes: the thickness and width mix overall and by member section family;
* sheet signatures: the main member section plus the plates, cleats and fixings on its sheet, counted across
  sheets and jobs, with example marks;
* fixings (studs, starters, rods): size, and how many per metre of member.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.shop_list_parser import ShopSheet
from app.cad_engine.shop_scorecard import parse_section

__all__ = ["build_library", "render_markdown", "plate_size"]

_PLATE = re.compile(r"^(\d+(?:\.\d+)?)[Xx](\d+(?:\.\d+)?)(PL|FL)$")


def plate_size(desc: str) -> tuple[float, float, str] | None:
    """(width, thickness, form) from a plate or flat-bar description such as 122X10PL or 180X6FL."""
    m = _PLATE.match(desc.upper())
    return (float(m.group(1)), float(m.group(2)), m.group(3)) if m else None


def _family(desc: str) -> str:
    s = parse_section(desc)
    if s is None:
        return "OTHER"
    return s.family


def _section_key(desc: str) -> str:
    return desc.upper().replace(" ", "")


def _main(sheet: ShopSheet):
    members = [r for r in sheet.rows if r.kind == "member"]
    return members[0] if members else None


def build_library(jobs: Mapping[str, Sequence[ShopSheet]]) -> dict[str, Any]:
    notes: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    sheets_per_job: dict[str, int] = {}
    grades: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    thick_all: Counter = Counter()
    thick_by_family: dict[str, Counter] = defaultdict(Counter)
    plate_desc_by_section: dict[str, Counter] = defaultdict(Counter)
    plates_per_sheet: dict[str, list[int]] = defaultdict(list)
    sigs: dict[tuple, dict[str, Any]] = {}
    fix: dict[str, dict[str, Any]] = {}
    seen: set[tuple[str, str, int]] = set()

    for job, sheets in jobs.items():
        sheets_per_job[job] = len(sheets)
        for sh in sheets:
            for kind, text in sh.general_notes:
                notes[job][kind][text] += 1
            main = _main(sh)
            for r in sh.rows:
                fam = _family(r.description) if r.kind in ("member", "cleat") else "PLATE"
                if r.grade:
                    grades[job][fam][r.grade] += 1
            if main is None:
                continue
            # the same sheet can appear in two issues of a package: count a (job, mark, length) once
            key = (job, main.mark, main.length_mm)
            if key in seen:
                continue
            seen.add(key)
            fam = _family(main.description)
            sec = _section_key(main.description)
            plates = [r for r in sh.rows if r.kind == "plate"]
            cleats = [r for r in sh.rows if r.kind == "cleat"]
            fixings = [r for r in sh.rows if r.kind == "fixing"]
            plates_per_sheet[fam].append(sum(r.qty for r in plates))
            for r in plates:
                ps = plate_size(r.description)
                if ps:
                    thick_all[ps[1]] += r.qty
                    thick_by_family[fam][ps[1]] += r.qty
                plate_desc_by_section[sec][r.description] += r.qty
            sig = (sec,
                   tuple(sorted(f"{r.qty}x{r.description}" for r in plates)),
                   tuple(sorted(f"{r.qty}x{r.description}" for r in cleats)),
                   tuple(sorted({f"{r.description} L{r.length_mm}" for r in fixings})))  # quantity scales with length
            e = sigs.setdefault(sig, {"section": sec, "plates": list(sig[1]), "cleats": list(sig[2]),
                                      "fixings": list(sig[3]), "sheets": 0, "jobs": Counter(), "marks": []})
            e["sheets"] += 1
            e["jobs"][job] += 1
            if len(e["marks"]) < 5:
                e["marks"].append(f"{job}:{main.mark}")
            for r in fixings:
                f = fix.setdefault(r.description, {"description": r.description, "rows": 0, "lengths": Counter(),
                                                   "per_metre": [], "jobs": Counter()})
                f["rows"] += 1
                f["lengths"][r.length_mm] += 1
                f["jobs"][job] += 1
                if main.length_mm:
                    f["per_metre"].append(round(r.qty / (main.length_mm / 1000.0), 2))

    general = {}
    for job, kinds in notes.items():
        general[job] = {k: [{"text": t, "sheets": n, "of_sheets": sheets_per_job[job]}
                            for t, n in c.most_common()] for k, c in kinds.items()}
    disagree = {}
    for kind in ("weld", "hole", "notch", "material", "inspection", "marking", "grade"):
        vals = {job: [x["text"] for x in general.get(job, {}).get(kind, [])] for job in sheets_per_job}
        distinct = {t for v in vals.values() for t in v}
        if len(distinct) > 1:
            disagree[kind] = vals

    families = {}
    for fam, lst in plates_per_sheet.items():
        families[fam] = {
            "main_member_sheets": len(lst),
            "plates_per_sheet_median": statistics.median(lst),
            "plates_per_sheet_max": max(lst),
            "plate_thickness_mm": {str(k): v for k, v in sorted(thick_by_family[fam].items())},
        }
    signatures = sorted(sigs.values(), key=lambda e: (-e["sheets"], e["section"], e["plates"]))
    for e in signatures:
        e["jobs"] = dict(e["jobs"])
    fixings_out = []
    for f in sorted(fix.values(), key=lambda x: (-x["rows"], x["description"])):
        pm = f.pop("per_metre")
        f["per_metre_min"] = min(pm) if pm else None
        f["per_metre_max"] = max(pm) if pm else None
        f["lengths"] = {str(k): v for k, v in sorted(f["lengths"].items())}
        f["jobs"] = dict(f["jobs"])
        fixings_out.append(f)
    by_section = {sec: {"plate_pieces": sum(c.values()), "plates": dict(c.most_common(8))}
                  for sec, c in sorted(plate_desc_by_section.items())}
    return {
        "status": "OBSERVED_IN_SHOP_SET",
        "confirmed_by": [],
        "meaning": "Each entry is what a detailer did on a real job. It is not a rule until a named fabricator confirms it.",
        "jobs": {j: {"sheets": n} for j, n in sheets_per_job.items()},
        "standing_notes_by_job": general,
        "standing_notes_where_jobs_disagree": disagree,
        "grades_by_job_and_family": {j: {f: dict(c) for f, c in fams.items()} for j, fams in grades.items()},
        "plate_thickness_mm_overall": {str(k): v for k, v in sorted(thick_all.items())},
        "by_member_family": families,
        "plates_by_member_section": by_section,
        "sheet_signatures": signatures,
        "fixings": fixings_out,
    }


def render_markdown(lib: Mapping[str, Any], *, top: int = 15) -> str:
    L = ["# Connection library (observed in real shop sets)", "",
         "Every line is what a detailer did on a real job. None of it is a rule until a named fabricator confirms it.", ""]
    L.append("| Job | Sheets read |")
    L.append("|---|---|")
    for j, v in lib["jobs"].items():
        L.append(f"| {j} | {v['sheets']} |")
    L += ["", "## Standing notes where the jobs disagree", ""]
    for kind, vals in lib["standing_notes_where_jobs_disagree"].items():
        L.append(f"**{kind}**")
        for job, v in vals.items():
            L.append(f"- {job}: " + ("; ".join(v) if v else "(none printed)"))
        L.append("")
    L += ["## Plate thickness mix (pieces, all jobs)", ""]
    L.append(", ".join(f"{k} mm x{v}" for k, v in lib["plate_thickness_mm_overall"].items()))
    L += ["", "## By member family", "", "| Family | Main-member sheets | Median plates per sheet | Max | Thickness mix (mm) |", "|---|---|---|---|---|"]
    for fam, v in sorted(lib["by_member_family"].items()):
        mix = ", ".join(f"{k}x{n}" for k, n in v["plate_thickness_mm"].items())
        L.append(f"| {fam} | {v['main_member_sheets']} | {v['plates_per_sheet_median']} | {v['plates_per_sheet_max']} | {mix} |")
    plain = sum(e["sheets"] for e in lib["sheet_signatures"] if not (e["plates"] or e["cleats"] or e["fixings"]))
    total = sum(e["sheets"] for e in lib["sheet_signatures"])
    L += ["", "## Grades printed on the material list rows (most common per job and family)", "", "| Job | Family | Grades (rows) |", "|---|---|---|"]
    for job, fams in lib["grades_by_job_and_family"].items():
        for fam, c in sorted(fams.items()):
            L.append(f"| {job} | {fam} | " + ", ".join(f"{g} x{n}" for g, n in sorted(c.items(), key=lambda x: -x[1])) + " |")
    L += ["", f"## Most repeated sheet signatures with attachments (top {top})", "",
          f"{plain} of {total} main-member sheets have no plates, cleats or fixings at all.", "",
          "| Section | Plates | Cleats | Fixings | Sheets | Jobs |", "|---|---|---|---|---|---|"]
    shown = [e for e in lib["sheet_signatures"] if e["plates"] or e["cleats"] or e["fixings"]]
    for e in shown[:top]:
        L.append(f"| {e['section']} | {', '.join(e['plates']) or '-'} | {', '.join(e['cleats']) or '-'} | "
                 f"{', '.join(e['fixings']) or '-'} | {e['sheets']} | {', '.join(f'{k} {v}' for k, v in e['jobs'].items())} |")
    L += ["", "## Fixings", "", "| Fixing | Rows | Per metre of member | Jobs |", "|---|---|---|---|"]
    for f in lib["fixings"]:
        pm = f"{f['per_metre_min']} to {f['per_metre_max']}" if f["per_metre_min"] is not None else "-"
        L.append(f"| {f['description']} | {f['rows']} | {pm} | {', '.join(f'{k} {v}' for k, v in f['jobs'].items())} |")
    return "\n".join(L) + "\n"
