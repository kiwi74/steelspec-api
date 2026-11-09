"""Write the "Shop standards" questions for the fabricator review page, from the stored shop library.

Each question shows what the jobs already read printed (context only) and asks the fabricator to confirm the
shop's usual value.  Nothing observed becomes an answer: the options are fixed, and what each one means is
decided by ``review_answers_ingest`` (the ids and the choice keys below must match it).

    python scripts/standards_questions.py --library shop-library.json --out standards-questions.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

GROUP = {"id": "standards", "name": "Shop standards",
         "blurb": "Your shop's usual sizes and notes. Each answer is kept for the shop and used on later jobs."}

JOB_NAMES = {"cecil": "Cecil Road", "cheltenham": "Cheltenham", "sarsfield": "Sarsfield", "selby": "Selby",
             "victoria": "Victoria"}

_OPEN = ("PLATE", "UB", "UC", "PFC", "EA", "UA")
_HOLLOW = ("SHS", "RHS", "CHS")
_FAMILY_LABEL = {"PLATE": "Plates", "UB": "UB beams", "UC": "UC columns", "PFC": "PFC channels", "EA": "Equal angles",
                 "UA": "Unequal angles", "SHS": "SHS", "RHS": "RHS", "CHS": "CHS"}


def _job(name: str) -> str:
    return JOB_NAMES.get(name, name.replace("-", " ").title())


def _seen(library: Mapping[str, Any], kind: str, topic: str) -> dict[str, list[str]]:
    """value -> job display names, for one kind and topic."""
    found: dict[str, list[str]] = {}
    for entry in (library.get("observed") or {}).values():
        if entry.get("kind") == kind and entry.get("topic") == topic:
            found[str(entry["value"])] = sorted(_job(j) for j in (entry.get("jobs") or {}))
    return found


def _sort_key(value: str) -> tuple[float, str]:
    m = re.match(r"\d+(\.\d+)?", value)
    return (float(m.group()) if m else 1e9, value)


def _text(seen: Mapping[str, list[str]], unit: str = "") -> str:
    if not seen:
        return "Not read on any job yet"
    ordered = sorted(seen.items(), key=lambda kv: (-len(kv[1]), _sort_key(kv[0])))
    return "; ".join(f"{v}{unit}: {', '.join(jobs)}" for v, jobs in ordered)


def _grades(library: Mapping[str, Any], families: tuple[str, ...]) -> tuple[list[list[str]], list[str]]:
    rows, values = [], set()
    for fam in families:
        seen = _seen(library, "grade_by_family", fam)
        if seen:
            rows.append([_FAMILY_LABEL[fam], _text(seen)])
            values.update(seen)
    return rows, sorted(values, key=_sort_key)


def build_standards(library: Mapping[str, Any]) -> dict[str, Any]:
    """The group, its questions and its page settings.  Pure function of the library file."""
    weld = _seen(library, "weld_size_mm", "ALL")
    holes = _seen(library, "hole_diameter_mm", "ALL")
    open_rows, open_values = _grades(library, _OPEN)
    hollow_rows, hollow_values = _grades(library, _HOLLOW)
    notch = _seen(library, "notch_radius_mm_min", "ALL")
    marking = _seen(library, "marking_note", "ALL")
    inspection = _seen(library, "inspection_note", "ALL")

    def grade_options(values: list[str], scope: str) -> list[dict[str, str]]:
        opts = [{"key": v, "label": f"Grade {v}", "hint": scope} for v in values]
        return opts + [{"key": "DIFFERENT", "label": "A different grade", "hint": "Type it below"}]

    questions = [
        {"id": "lib-weld", "group": "standards", "mins": .3, "title": "Fillet weld size when none is printed",
         "ask": "When the engineer prints no weld size, SteelSpec shows a 6 mm fillet weld. Is 6 mm your shop's usual size?",
         "why": "It goes on every plate and member sheet as an assumed size. The engineer still confirms it at approval.",
         "updates": "Weld size note on part sheets. The engineer's printed sizes are never changed.",
         "observed": {"heading": "What the jobs already show", "rows": [["Weld size printed as the default", _text(weld, " mm")]]},
         "options": [{"key": "YES", "label": "Yes, 6 mm"},
                     {"key": "DIFFERENT", "label": "No, a different size", "hint": "Type the size below"}],
         "inputsFor": "DIFFERENT",
         "inputs": [{"key": "mm", "label": "Fillet weld size", "unit": "mm", "min": 1, "max": 25, "step": 1}]},
        {"id": "lib-hole-bolt", "group": "standards", "mins": .4, "title": "Hole size for each bolt size",
         "ask": "SteelSpec would drill M12 bolts at 14 mm, M16 at 18 mm and M20 at 22 mm. Is that your shop's usual hole size for each bolt?",
         "why": "Holes are only shown on a part when the bolt size is known and this table has a number for it. Until then the part is a blank.",
         "updates": "Holes on plate sheets and the CNC files, only where the bolt size is printed.",
         "observed": {"heading": "What the jobs already show",
                      "rows": [["Hole size in the job notes (one size for the whole job, not per bolt)", _text(holes, " mm")]]},
         "options": [{"key": "YES", "label": "Yes: M12 14 mm, M16 18 mm, M20 22 mm"},
                     {"key": "DIFFERENT", "label": "No, different sizes", "hint": "Type the ones that differ below"}],
         "inputsFor": "DIFFERENT",
         "inputs": [{"key": s, "label": f"{s} bolt hole", "unit": "mm", "min": 10, "max": 60, "step": 1} for s in ("M12", "M16", "M20")]},
        {"id": "lib-grade-open", "group": "standards", "mins": .4, "title": "Steel grade for plates and open sections",
         "ask": "What grade does your shop use for plates, UB, UC, PFC and angles when no grade is printed?",
         "why": "The jobs read so far disagree, so SteelSpec proposes nothing until you say.",
         "updates": "Grade note on plate and member sheets.",
         "observed": {"heading": "What the jobs already show", "rows": open_rows},
         "options": grade_options(open_values, "Plates, UB, UC, PFC and angles"),
         "inputsFor": "DIFFERENT",
         "inputs": [{"key": "grade", "label": "Grade", "type": "text", "maxlength": 8, "placeholder": "For example 350"}]},
        {"id": "lib-grade-hollow", "group": "standards", "mins": .4, "title": "Steel grade for hollow sections",
         "ask": "What grade does your shop use for SHS, RHS and CHS when no grade is printed?",
         "why": "Hollow sections are often made in a different grade from open sections, and the jobs read so far disagree.",
         "updates": "Grade note on member sheets.",
         "observed": {"heading": "What the jobs already show", "rows": hollow_rows},
         "options": grade_options(hollow_values, "SHS, RHS and CHS"),
         "inputsFor": "DIFFERENT",
         "inputs": [{"key": "grade", "label": "Grade", "type": "text", "maxlength": 8, "placeholder": "For example 350"}]},
        {"id": "lib-notes", "group": "standards", "mins": .4, "title": "Standard drawing notes",
         "ask": "Are these three notes your shop's standard, to appear on every sheet where the engineer prints none?",
         "why": "They are printed notes, not design values. A note you do not confirm is left off.",
         "updates": "Standing notes on the front sheet of the package.",
         "observed": {"heading": "What the jobs already show",
                      "rows": [["Smallest notch radius", _text(notch, " mm")], ["Marking", _text(marking)],
                               ["Inspection", _text(inspection)]]},
         "options": [{"key": "YES", "label": "Yes, all three are our standard",
                      "hint": "Notch radius 5 mm minimum; all members and assembly marks hard stamped; 10% of FPBW tested by an external inspector"},
                     {"key": "NO", "label": "No, not as written", "hint": "Say what is different in the note"}]},
    ]
    return {"group": GROUP, "questions": questions}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--library", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    built = build_standards(json.loads(args.library.read_text()))
    args.out.write_text(json.dumps(built, indent=1, ensure_ascii=False))
    print(f"wrote {len(built['questions'])} standards questions to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
