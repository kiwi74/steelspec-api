"""Build one draft member sheet per steel run, plus a member schedule, and say what each one is waiting on.

    python -m scripts.build_member_run_sheets --register register.json --classification classification.json \\
        [--deductions end-connection-deductions.json] --out-dir out/ [--project-id 38958] [--package-id SS-PKG-1]

Use the files from scripts/ingest_review_answers.py (register-after-answers.json, classification-after-answers.json,
end-connection-deductions.json) once Blair has answered.  With no --deductions the table is empty: every sheet is
built, none has a cut length, and each says what is missing.  Nothing here assumes a deduction.

Writes into --out-dir:
  sheets/SS-MBR-<run>.pdf        one sheet per steel run
  member-schedule-runs.pdf       the schedule of those runs (cut length where one exists)
  member-run-sheets-manifest.json  per run: sheet, cut length status, ends, what it is waiting on; plus the skipped entries
Every sheet and the schedule keep NOT FOR FABRICATION.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from app.cad_engine.end_connection_deductions import empty_table, schedule_rows, table_from_mapping
from app.cad_engine.member_run_sheets import build_run_sheets, render_run_sheets
from app.cad_engine.section_designation_practice import PRACTICE_PROFILE_R11
from app.cad_engine.shop_member_schedule import render_member_schedule
from app.engineering_data.published_section_rows import published_catalogue


def run(register: dict, classification: dict, deductions: dict | None, out_dir: Path, *,
        project_id: str, package_id: str, issue_date: datetime.date, notes: tuple[str, ...] = (),
        bolt_rows: tuple = (), section_catalogue=None, practice=PRACTICE_PROFILE_R11,
        member_information: bool = False, require_confirmed_deductions: bool = False,
        mark_policy=None, supplied_marks=None, end_details=None, weld_rows: tuple = ()) -> dict:
    """``section_catalogue`` defaults to the local catalogue plus the admitted published rows; ``practice``
    defaults to R11 (designation shorthand, flagged). Pass ``practice=None`` for the old behaviour.

    M2.2, off by default: ``require_confirmed_deductions`` ignores a deduction no named person confirmed
    (name and date); ``member_information`` implies it and adds the provenance table and mark line to
    each sheet (every mark stays NOT ASSIGNED unless ``mark_policy`` and ``supplied_marks`` say otherwise).
    M2.4, with ``member_information`` only: TABLE G lists the end details, holes and welds that ``end_details``
    establishes (own printed detail, source, named confirmation) and says what is missing for the rest."""
    confirmed_only = require_confirmed_deductions or member_information
    table = table_from_mapping(deductions) if deductions else empty_table()
    if section_catalogue is None:
        section_catalogue = published_catalogue()
    sheets, skipped = build_run_sheets(register, classification, table, bolt_rows=bolt_rows,
                                       catalogue=section_catalogue, practice=practice,
                                       require_confirmed_deductions=confirmed_only,
                                       member_information=member_information,
                                       mark_policy=mark_policy, supplied_marks=supplied_marks,
                                       end_details=end_details, weld_rows=weld_rows)
    if not sheets:
        raise SystemExit("no steel runs with a position in the register")
    paths = render_run_sheets(sheets, out_dir / "sheets", package_id=package_id, project_id=project_id,
                              issue_date=issue_date, general_notes=[(text, "SS-STD-001") for text in notes])
    members = []
    for sheet in sheets:
        members.append({
            "mark": sheet.mark, "run": sheet.instance, "printed_section": sheet.section,
            "confidence": next((e.get("confidence") for e in register["entries"]
                                if e["instance"] == sheet.instance), None),
            "quantity": None, "grid_length_mm": sheet.cut.grid_length_mm,
            "grid_length_status": "SCALED_UNCONFIRMED" if sheet.cut.grid_length_mm else "NOT_ESTABLISHED",
            "start_type": sheet.ends["start"]["type"], "end_type": sheet.ends["end"]["type"],
        })
    rows = schedule_rows(members, table, require_confirmed=confirmed_only)
    schedule = render_member_schedule(rows, out_dir / "member-schedule-runs.pdf", package_id=package_id,
                                      project_id=project_id, issue_date=issue_date,
                                      drawing_number="SS-SCH-M-002", notes=notes)
    manifest = {
        "issue_date": issue_date.isoformat(), "package_id": package_id, "project_id": project_id,
        "deductions_given": sorted(table.entries),
        "runs": [{
            "instance": s.instance, "mark": s.mark, "section": s.section, "drawing_number": s.drawing_number,
            "sheet": str(p.name), "cut_length_mm": s.cut.length_mm, "cut_status": s.cut.status,
            "grid_length_mm": s.cut.grid_length_mm, "arithmetic": s.cut.arithmetic,
            "waiting_on": list(s.waiting_on), "end_bolts": [dict(b) for b in s.end_bolts],
            **({"length_provenance": s.length_provenance.as_mapping(), "fabrication_mark": s.mark_text}
               if s.length_provenance is not None else {}),
            **({"end_details": s.end_details.as_mapping()} if s.end_details is not None else {}),
            "end_view": ({"drawn": True, "shape": s.profile.get("shape"),
                          "read_as": getattr(s.resolution, "resolved", None),
                          "rule": getattr(s.resolution, "rule_id", None),
                          "profile": {k: v for k, v in s.profile.items() if isinstance(v, (int, float, str))
                                      and not str(k).startswith("_")}}
                         if s.profile else {"drawn": False}),
            "start": {k: s.ends["start"][k] for k in ("type", "basis", "proposed_type", "evidence")},
            "end": {k: s.ends["end"][k] for k in ("type", "basis", "proposed_type", "evidence")},
        } for s, p in zip(sheets, paths)],
        "skipped": skipped,
        "counts": {
            "sheets": len(sheets), "with_cut_length": sum(1 for s in sheets if s.cut.length_mm),
            "conflicted": sum(1 for s in sheets if s.cut.status == "CONFLICTED"),
            "skipped": len(skipped),
            "end_views_drawn": sum(1 for s in sheets if s.profile),
        },
        "schedule": schedule.name,
    }
    (out_dir / "member-run-sheets-manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--register", required=True)
    parser.add_argument("--classification", required=True)
    parser.add_argument("--deductions")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--project-id", default="UNSPECIFIED")
    parser.add_argument("--package-id", default="SS-PKG-DRAFT")
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    args = parser.parse_args()
    manifest = run(json.load(open(args.register)), json.load(open(args.classification)),
                   json.load(open(args.deductions)) if args.deductions else None, Path(args.out_dir),
                   project_id=args.project_id, package_id=args.package_id,
                   issue_date=datetime.date.fromisoformat(args.date))
    print(json.dumps(manifest["counts"], indent=1))


if __name__ == "__main__":
    main()
