"""One command: Blair's answers -> register and end types -> member run sheets -> numbered package PDF + report.

    python -m scripts.run_package_pipeline --register register.json --classification classification.json \\
        --out-dir out/ --project-id "38958 60 Sarsfield Street" --package-id SS-38958-DRAFT \\
        [--answers answers.json --fabricator "Blair Ashton" --fabricator Blair] \\
        [--deductions end-connection-deductions.json] [--observations observations.json] \\
        [--prior-issues issues-list.json] [--connection-rows rows.json] [--observations-source NAME] \\
        [--extra-sheet "SS-ARR-001|ARRANGEMENT PLANS|path/to.pdf"] ... \\
        [--shop "Urban Fabrication" --library-store shop-library.json] [--design-package module:function]

Stages (each writes into its own folder under --out-dir, and none changes an input file):
  1 ingest      only when --answers is given: applies the fabricator's answers (see scripts/ingest_review_answers.py)
  2 run sheets  one sheet per steel run plus a schedule of runs (see scripts/build_member_run_sheets.py)
  3 inputs      arrangement plan and issues list rebuilt from the register (answers on --prior-issues are carried
                over by issue id, never created); connection schedules rebuilt from --connection-rows when given
  3b parts      only when --design-package is given: a plate sheet (PDF, in the package) and a CNC DXF (in parts/) for
                every part with an established length, width and thickness; the others are listed with the reason.
                Uses the practice rules Blair agreed (R1 R2 R3 R4 R9), reading --shop's confirmed library values.
  4 package     front sheets + arrangement plan + connection schedules + --extra-sheet PDFs + run schedule + run
                sheets -> package.pdf
  5 report      pipeline-report.json: counts per stage, what every run is waiting on, questions by owner

Truthfulness: a run gets a cut length only from used end bases plus a filled deduction table; nothing here
assumes a deduction, approves anything, or marks a sheet ready.  Every sheet made here keeps NOT FOR FABRICATION,
so the package does too.  --extra-sheet PDFs are included as they are and are never marked ready.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
from collections import Counter
from pathlib import Path

from app.cad_engine.detailer_practice import RULES
from app.cad_engine.section_designation_practice import R11
from app.cad_engine.drawing_identity import (
    SCHEME_STATUS as IDENTITY_SCHEME_STATUS,
    IdentityRegister,
    class_for_legacy_number,
)
from app.cad_engine.drawing_production_engine import EVIDENCE_ONLY_RENDERERS
from app.cad_engine.package_cross_references import add_cross_references
from app.cad_engine.package_inputs import arrangement_sheets_from_register, build_issues
from app.cad_engine.bolt_list import BOLT_LIST_NUMBER, render_bolt_list
from app.cad_engine.connection_corrections import apply_corrections
from app.cad_engine.register_overlay import apply_register_overlay
from app.cad_engine.run_slope import apply_slopes
from app.cad_engine.shop_arrangement_plan import render_arrangement_plan
from app.cad_engine.assembly_register import build_assembly_register
from app.cad_engine.shop_release_status_sheet import (
    GENERAL_NOTES_NUMBER, RELEASE_STATUS_NUMBER, build_release_status, render_design_general_notes,
    render_release_status,
)
from app.cad_engine.shop_member_cutting_list import CUTTING_LIST_NUMBER, build_cutting_list, render_cutting_list
from app.cad_engine.shop_assembly_schedule import ASSEMBLY_SCHEDULE_NUMBER, render_assembly_schedule
from app.cad_engine.shop_assembly_sheet import assemblies_from_manifest, render_assembly_sheet
from app.cad_engine.shop_connection_schedules import render_connection_schedules
from app.cad_engine.detailer_practice import R1_R2_R3_R4_R9_PROFILE, with_shop_library
from app.cad_engine.part_outputs import write_part_outputs
from app.cad_engine.shop_library_store import drawing_notes, load_store, standing_notes
from app.cad_engine.shop_package_assembler import PackageSheet, assemble_package, issues_for_summary, package_status
from scripts.build_member_run_sheets import run as build_runs
from scripts.ingest_review_answers import run as ingest

SCHEDULE_NUMBER = "SS-SCH-M-002"

#: M2.1 (task M2-T1.1): the one documented production route.  The M2 plan recommends this route
#: and Chad has not yet confirmed it as a decision, so the status says so.  The drawing-production
#: renderers named below stay as evidence-only code; nothing is deleted, and this pipeline never
#: calls them (``tests/test_production_path.py`` checks that).
PRODUCTION_PATH = {
    # Chad's message of 23 Nov 2026 ("do these now ... finish M2.1") is read as his decision on the
    # route; his name and the date are recorded, his authority is not verified.
    "decision_status": "CONFIRMED_BY_CHAD_SUNDE_2026-11-23_IN_CHAT_AUTHORITY_NOT_VERIFIED",
    "route": "scripts/run_package_pipeline.py",
    "sheet_renderers": "the shop_* renderers, member_run_sheets and bolt_list",
    "evidence_only_renderers": EVIDENCE_ONLY_RENDERERS,
}


def _parse_extra(text: str) -> PackageSheet:
    parts = text.split("|")
    if len(parts) != 3 or not all(p.strip() for p in parts):
        raise SystemExit(f"--extra-sheet needs NUMBER|TITLE|PATH, got: {text!r}")
    number, title, path = (p.strip() for p in parts)
    return PackageSheet(number, title, Path(path), ready=False)


def _load_factory(spec: str):
    module, _, name = spec.partition(":")
    if not module or not name:
        raise SystemExit("--design-package needs MODULE:FUNCTION")
    import importlib
    return getattr(importlib.import_module(module), name)


def _with_canonical_ids(sheets: list[PackageSheet], path: Path) -> tuple[list[PackageSheet], dict]:
    """M2.1 (opt-in): give each sheet its canonical number and keep its own number as an alias.

    The scheme is PROPOSED and NOT APPROVED, so this runs only when ``--identity-register`` is
    given, and the number each sheet shows does not change.  The register file is read if it
    exists (numbers already assigned are kept) and written back.  A sheet whose number has no
    known class is listed as unassigned, never guessed.  No cross-references are created here:
    nothing in the pipeline's inputs says which sheet refers to which.
    """
    register = (IdentityRegister.from_mapping(json.loads(path.read_text()))
                if path.exists() else IdentityRegister())
    out: list[PackageSheet] = []
    unassigned: list[str] = []
    for sheet in sheets:
        class_code = class_for_legacy_number(sheet.drawing_number)
        if class_code is None:
            unassigned.append(sheet.drawing_number)
            out.append(sheet)
            continue
        identity = register.assign(class_code, sheet.drawing_number, [sheet.drawing_number])
        out.append(dataclasses.replace(
            sheet, canonical_id=identity.canonical_id,
            legacy_aliases=tuple(dict.fromkeys((sheet.drawing_number, *identity.legacy_aliases)))))
    path.write_text(json.dumps(register.to_mapping(), indent=1, ensure_ascii=False))
    return out, {"scheme_status": IDENTITY_SCHEME_STATUS, "register_file": str(path),
                 "assigned": len(sheets) - len(unassigned), "unassigned": unassigned}


def run_pipeline(
    register: dict, classification: dict, out_dir: Path, *, project_id: str, package_id: str,
    issue_date: datetime.date, answers: dict | list | None = None, fabricators: list[str] | None = None,
    deductions: dict | None = None, observations: list | None = None, prior_issues: dict | None = None,
    connection_rows: dict | None = None, observations_source: str = "package", extra_sheets: list[PackageSheet] | None = None,
    shop: str | None = None, library_store: Path | None = None,
    design_package: object | None = None, connection_corrections: list | None = None,
    slopes: dict | None = None, register_overlay: dict | None = None,
    identity_register: Path | None = None,
    member_information: bool = False, end_details: dict | None = None,
    assembly_schedule: bool = False, cutting_list: bool = False, cutting_list_records: dict | None = None,
    release_status: bool = False, approvals: list | None = None, revisions: list | None = None,
    design_notes: list | None = None, schedule_totals: bool = False,
    plan_readings_pdf: Path | None = None, plan_readings_pages: list[int] | None = None,
) -> dict:
    if end_details and not member_information:
        raise SystemExit("end details were given but --member-information is off: they would be ignored")
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"package_id": package_id, "project_id": project_id, "issue_date": issue_date.isoformat(),
                    "stages": {}}
    if connection_corrections:
        if not connection_rows:
            raise SystemExit("connection corrections were given but no connection rows to correct")
        connection_rows, applied = apply_corrections(connection_rows, connection_corrections)
        report["connection_corrections"] = applied

    # 1 ingest ---------------------------------------------------------------------------------------------
    if answers is not None:
        if not fabricators:
            raise SystemExit("answers were given but no --fabricator names: nobody's answers can be applied")
        ing_dir = out_dir / "ingest"
        summary = ingest(answers, register, classification, fabricators, ing_dir, shop=shop, library_store=library_store)
        register = json.loads((ing_dir / "register-after-answers.json").read_text())
        classification = json.loads((ing_dir / "classification-after-answers.json").read_text())
        table_file = ing_dir / "end-connection-deductions.json"
        if table_file.exists():
            deductions = json.loads(table_file.read_text())
        ignored = json.loads((ing_dir / "review-ingest-result.json").read_text()).get("ignored", [])
        report["stages"]["ingest"] = {"counts": summary["counts"], "clashes": summary["clashes"],
                                      "warnings": summary["warnings"], "ignored": ignored,
                                      "deduction_table_answered": table_file.exists(),
                                      "library": summary.get("library")}
    else:
        report["stages"]["ingest"] = "skipped: no answers file given"

    # rows that came from a model's reading of the details sheet say so on the sheets that use them --------------
    readers = sorted({(str(r.get("read_by")), str(r.get("read_on"))) for table in ("bolt_rows", "weld_rows", "plate_rows")
                      for r in (connection_rows or {}).get(table, []) if r.get("read_status")})
    reading_notes = tuple(
        f"CONNECTION ROWS WITH IDS STARTING SS-RD WERE READ FROM THE DETAILS SHEET BY {who} ON {when}, ONE DETAIL AT A "
        "TIME, AND HAVE NOT BEEN CONFIRMED BY A PERSON." for who, when in readers)
    if readers:
        report["connection_rows_read_by"] = [{"reader": who, "read_on": when} for who, when in readers]

    # shop standards printed in the general notes of every drawing (confirmed values only) ------------------
    note_lines = tuple(drawing_notes(load_store(library_store), shop)) if shop and library_store else ()
    part_notes = [(text, "SS-STD-001") for text in note_lines]

    # 2 run sheets -----------------------------------------------------------------------------------------
    runs_dir = out_dir / "run-sheets"
    run_register, run_classification = register, classification
    if register_overlay:
        # corrections apply everywhere; added entries (columns have no plan extent) go to the run sheets only
        run_register, applied_overlay = apply_register_overlay(register, register_overlay)
        register, _ = apply_register_overlay(register, {"set": register_overlay.get("set", [])})
        report["register_overlay"] = applied_overlay
    if slopes:
        # plan lengths of raking runs are not member lengths; the arrangement plan still uses the plan register
        run_register, run_classification, slope_summary = apply_slopes(run_register, classification, slopes)
        report["slopes"] = slope_summary
        observations = list(observations or []) + [
            {"title": f"Roof pitch for run {s['run']}",
             "question": (f"Run {s['run']} is read as a member that "
                          f"{'crosses an apex (two pieces)' if s['kind'] == 'APEX' else 'rakes'}, so its plan length "
                          f"(~{s['plan_length_mm']:g} mm) is not its length. What is the pitch"
                          f"{' and where is the apex' if s['kind'] == 'APEX' else ''}? ({s['why']}.)"),
             "entity": s["run"], "field": "slope", "why_blocking": "Without the pitch there is no member length.",
             "options": [], "evidence": [], "affects": ["member length", "cut length"], "blocking": True}
            for s in slope_summary if not s["used"] and s.get("plan_length_mm")]
    manifest = build_runs(run_register, run_classification, deductions, runs_dir, project_id=project_id,
                          package_id=package_id, issue_date=issue_date, notes=note_lines,
                          bolt_rows=tuple((connection_rows or {}).get("bolt_rows", [])),
                          member_information=member_information, end_details=end_details,
                          weld_rows=tuple((connection_rows or {}).get("weld_rows", [])))
    report["stages"]["run_sheets"] = manifest["counts"] | {"deductions_given": manifest["deductions_given"]}

    # 3 inputs rebuilt from the register -------------------------------------------------------------------
    inputs_dir = out_dir / "inputs"
    inputs_dir.mkdir(exist_ok=True)
    sheets: list[PackageSheet] = []
    plan_sheets, undrawn = arrangement_sheets_from_register(register)
    if plan_sheets:
        notes = [f"NOT DRAWN: {u}." for u in undrawn] + ["TIMBER MEMBERS ARE NOT DRAWN ON THESE PLANS."] + list(note_lines)
        plan = render_arrangement_plan(plan_sheets, register["grid_mm_from_A_and_1"], inputs_dir / "arrangement-plan.pdf",
                                       package_id=package_id, project_id=project_id, issue_date=issue_date, notes=notes)
        sheets.append(PackageSheet("SS-GA-001", "MEMBER ARRANGEMENT PLANS (DRAFT, SCALED)", plan,
                                   status_note="rebuilt from the register"))
    if connection_rows:
        conn = render_connection_schedules(
            inputs_dir / "connection-schedules.pdf", bolt_rows=connection_rows.get("bolt_rows", []),
            weld_rows=connection_rows.get("weld_rows", []), plate_rows=connection_rows.get("plate_rows", []),
            hole_rows=connection_rows.get("hole_rows", []),
            package_id=package_id, project_id=project_id, issue_date=issue_date, notes=tuple(reading_notes) + tuple(note_lines),
            totals=schedule_totals)
        sheets.append(PackageSheet("SS-SCH-C-001", "CONNECTION SCHEDULES: PLATES, BOLTS, WELDS (DRAFT)", conn,
                                   status_note="rebuilt from the connection rows given"))
        if connection_rows.get("bolt_rows"):
            end_rows = [dict(b, run=run["instance"]) for run in manifest["runs"] for b in run["end_bolts"]]
            ends_total = 2 * len(manifest["runs"])
            with_bolts = len({(b["run"], b["side"]) for b in end_rows})
            bolts = render_bolt_list(inputs_dir / "bolt-list.pdf", bolt_rows=connection_rows["bolt_rows"],
                                     end_rows=end_rows, ends_without_detail=ends_total - with_bolts,
                                     package_id=package_id, project_id=project_id, issue_date=issue_date)
            sheets.append(PackageSheet(BOLT_LIST_NUMBER, "BOLT LIST: BY SIZE AND GRADE, AND AT EACH MEMBER END (DRAFT)", bolts,
                                       status_note=f"{with_bolts} of {ends_total} member ends have a printed bolt detail"))
            report.setdefault("bolt_list", {"member_ends_with_bolts": with_bolts, "member_ends": ends_total})
    issues_json, issues_info = build_issues(register, observations=observations or [], run_manifest=manifest,
                                            prior_issues=prior_issues, observations_source=observations_source)
    (inputs_dir / "issues-list.json").write_text(json.dumps(issues_json, indent=1, ensure_ascii=False))
    report["stages"]["inputs"] = {
        "arrangement_sheets": len(plan_sheets), "runs_not_drawn": undrawn,
        "connection_schedules": bool(connection_rows), **issues_info}

    # 4 package --------------------------------------------------------------------------------------------
    sheets += list(extra_sheets or [])
    # 3b plate sheets and CNC files, only when a design package is given -----------------------------------
    parts_written: list[dict] = []
    if design_package is not None:
        practice = R1_R2_R3_R4_R9_PROFILE
        if shop and library_store:
            practice = with_shop_library(practice, load_store(library_store), shop)
        parts = write_part_outputs(design_package, out_dir / "parts", practice=practice, package_id=package_id,
                                   project_id=project_id, issue_date=issue_date, general_notes=part_notes)
        for item in parts["written"]:
            sheets.append(PackageSheet(item["drawing_number"], item["title"], out_dir / "parts" / item["pdf"],
                                       status_note=item["status"][:60]))
        parts_written = list(parts["written"])
        report["stages"]["parts"] = {"practice": practice.name, "sheets": len(parts["written"]),
                                     "dxf_files": len(parts["written"]), "skipped": parts["skipped"]}
    else:
        report["stages"]["parts"] = "skipped: no design package given (plate sheets and DXF need one)"
    assemblies = assemblies_from_manifest(manifest["runs"], connection_rows)
    asm_dir = out_dir / "assemblies"
    for asm in assemblies:
        asm_dir.mkdir(exist_ok=True)
        asm_path = render_assembly_sheet(asm, asm_dir / f"{asm['drawing_number']}.pdf", package_id=package_id,
                                         project_id=project_id, issue_date=issue_date,
                                         general_notes=[(t, "SS-SCH-C-001") for t in reading_notes] + part_notes)
        ends = ", ".join(f"{m['run']} {m['side']}" for m in asm["members"])[:70]
        sheets.append(PackageSheet(asm["drawing_number"], f"FITTING / ASSEMBLY: DETAIL {asm['number']} ({asm['section']})",
                                   asm_path, status_note=f"member ends: {ends}"))
    report["stages"]["assemblies"] = {"sheets": len(assemblies), "details": [a["number"] for a in assemblies]}
    if assembly_schedule:
        # opt-in (M2.4): the assembly candidate register as a schedule sheet; no mark, no quantity, no total
        register_rows = build_assembly_register(assemblies, manifest["runs"], connection_rows)
        if register_rows["rows"] or register_rows["not_assembled"]:
            asm_dir.mkdir(exist_ok=True)
            sched_path = render_assembly_schedule(
                asm_dir / f"{ASSEMBLY_SCHEDULE_NUMBER}.pdf", register=register_rows,
                package_id=package_id, project_id=project_id, issue_date=issue_date)
            sheets.append(PackageSheet(ASSEMBLY_SCHEDULE_NUMBER, "ASSEMBLY SCHEDULE (DRAFT)", sched_path,
                                       status_note=f"{register_rows['summary']['assembly_rows']} assembly sheets; "
                                                   "no mark or quantity"))
        report["stages"]["assembly_schedule"] = register_rows["summary"]
    sheets.append(PackageSheet(SCHEDULE_NUMBER, "MEMBER SCHEDULE OF RUNS (DRAFT)", runs_dir / manifest["schedule"],
                               status_note="cut length only where both ends and both deductions exist"))
    if cutting_list:
        # opt-in (M2.5): grade and quantity only from a record that names its source; a total only when complete
        records = cutting_list_records or {}
        listing = build_cutting_list(manifest["runs"], grades=records.get("grades"),
                                     quantities=records.get("quantities"))
        if listing["rows"]:
            cutting_path = render_cutting_list(
                runs_dir / f"{CUTTING_LIST_NUMBER}.pdf", cutting_list=listing, package_id=package_id,
                project_id=project_id, issue_date=issue_date)
            sheets.append(PackageSheet(CUTTING_LIST_NUMBER, "MEMBER CUTTING LIST (DRAFT)", cutting_path,
                                       status_note=f"{listing['summary']['with_cut_length']} of "
                                                   f"{listing['summary']['runs']} runs have a cut length"))
        report["stages"]["cutting_list"] = dict(listing["summary"],
                                                total_cut_length_mm=listing["total_cut_length_mm"])
    for item in manifest["runs"]:
        note = (f"CUT LENGTH ~{item['cut_length_mm']:g}" if item["cut_length_mm"]
                else "NO CUT LENGTH: " + "; ".join(item["waiting_on"])[:90])
        sheets.append(PackageSheet(item["drawing_number"], f"MEMBER {item['mark']} {item['section']} (RUN {item['instance']})",
                                   runs_dir / "sheets" / item["sheet"], status_note=note))
    rules = [dict(rule.as_mapping(), uses="—") for rule in RULES.values()]
    # R11 (section designation shorthand) is applied by the run sheets whenever a designation is read
    # under it, so it belongs in the summary with how many runs used it (M2.2, T2.2)
    r11_uses = sum(1 for run_item in manifest["runs"] if (run_item.get("end_view") or {}).get("rule") == R11.rule_id)
    if r11_uses:
        rules.append(dict(R11.as_mapping(), uses=str(r11_uses)))
    notes = (standing_notes(load_store(library_store), shop) if shop and library_store else [])
    questions = issues_for_summary(issues_json)
    if design_notes:
        # opt-in (M2.5): the engineer's general notes, each cited; a note without text or citation is refused
        notes_path, refused_notes = render_design_general_notes(
            out_dir / f"{GENERAL_NOTES_NUMBER}.pdf", notes=design_notes, package_id=package_id,
            project_id=project_id, issue_date=issue_date)
        sheets.append(PackageSheet(GENERAL_NOTES_NUMBER, "DESIGN GENERAL NOTES (CITED)", notes_path,
                                   status_note="the engineer's notes, not shop practice"))
        report["design_general_notes"] = {"printed": len(design_notes) - len(refused_notes), "refused": refused_notes}
    if plan_readings_pdf is not None:
        # opt-in: what the engineer's PRINTED plan details give (Blair's Q10, Q11, Q1/Q12).  Evidence only: it feeds
        # no cut length, hole, weld record, total or status, and the package status is unchanged by it.
        from app.cad_engine.plan_readings_sheet import (
            PLAN_READINGS_NUMBER, PLAN_READINGS_TITLE, read_plan_pdf, render_plan_readings,
        )
        plan_readings = read_plan_pdf(plan_readings_pdf, plan_readings_pages)
        readings_path = render_plan_readings(
            out_dir / f"{PLAN_READINGS_NUMBER}.pdf", readings=plan_readings, package_id=package_id,
            project_id=project_id, issue_date=issue_date, source_name=Path(plan_readings_pdf).name)
        sheets.append(PackageSheet(PLAN_READINGS_NUMBER, PLAN_READINGS_TITLE, readings_path,
                                   status_note="printed plan readings; evidence only"))
        report["plan_readings"] = plan_readings
    if release_status:
        # opt-in (M2.5): built from the sheets above (itself excluded); it never raises the package status
        status = build_release_status(sheets, issues_json, revision="A", issue_date=issue_date,
                                      revisions=revisions or (), approvals=approvals or ())
        status_path = render_release_status(out_dir / f"{RELEASE_STATUS_NUMBER}.pdf", status=status,
                                            package_id=package_id, project_id=project_id, issue_date=issue_date)
        sheets.append(PackageSheet(RELEASE_STATUS_NUMBER, "ISSUE, APPROVAL AND RELEASE STATUS", status_path,
                                   status_note=f"{status['summary']['blocking_waiting']} blocking issues waiting"))
        report["release_status"] = {"summary": status["summary"], "all_conditions_met": status["all_conditions_met"],
                                    "approvals_refused": status["approvals_refused"],
                                    "revision_problems": status["revision_problems"]}
    if identity_register is not None:
        # canonical numbers on: references are made only from recorded joins (see package_cross_references)
        sheets, report["cross_references"] = add_cross_references(
            sheets, runs=manifest["runs"], assemblies=assemblies, connection_rows=connection_rows,
            parts_written=parts_written, schedule_number=SCHEDULE_NUMBER,
            connection_schedule_number="SS-SCH-C-001", bolt_list_number=BOLT_LIST_NUMBER,
            assembly_schedule_number=ASSEMBLY_SCHEDULE_NUMBER,
            cutting_list_number=CUTTING_LIST_NUMBER if cutting_list else "")
        sheets, report["identities"] = _with_canonical_ids(sheets, Path(identity_register))
    package = assemble_package(sheets, out_dir / "package.pdf", package_id=package_id, project_id=project_id,
                               issue_date=issue_date, rules_used=rules, questions=questions,
                               standing_notes=notes, shop=shop or "")
    from pypdf import PdfReader
    pages = len(PdfReader(str(package)).pages)
    report["stages"]["package"] = {"file": package.name, "pages": pages, "drawings": len(sheets),
                                   "status": package_status(sheets), "standing_notes_sheet": bool(notes),
                                   "drawing_note_lines": len(note_lines)}

    # 5 report ---------------------------------------------------------------------------------------------
    waiting = Counter()
    for item in manifest["runs"]:
        for reason in item["waiting_on"]:
            waiting[reason] += 1
    owners = Counter(q.get("owner", "") or "UNASSIGNED" for q in questions)
    report["waiting_on_by_reason"] = dict(waiting.most_common())
    report["runs_without_cut_length"] = [r["instance"] for r in manifest["runs"] if not r["cut_length_mm"]]
    report["runs_with_cut_length"] = [r["instance"] for r in manifest["runs"] if r["cut_length_mm"]]
    report["skipped_entries"] = manifest["skipped"]
    report["questions_waiting_by_owner"] = dict(owners)
    (out_dir / "pipeline-report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--register", required=True)
    parser.add_argument("--classification", required=True)
    parser.add_argument("--answers")
    parser.add_argument("--fabricator", action="append", default=[])
    parser.add_argument("--deductions")
    parser.add_argument("--observations", help="JSON list of hand-written questions (title, question, entity, field, ...)")
    parser.add_argument("--observations-source", default="package",
                        help="source name the observations carry in issue ids; must match the prior issues file to carry answers")
    parser.add_argument("--prior-issues", help="an earlier issues-list JSON: its answers are carried over by issue id")
    parser.add_argument("--connection-rows", help='JSON {"bolt_rows", "weld_rows", "plate_rows"} for the connection schedules')
    parser.add_argument("--connection-corrections", help='JSON {"corrections": [...]}: re-readings of the printed details, '
                        "applied over --connection-rows and listed in the report (see app/cad_engine/connection_corrections.py)")
    parser.add_argument("--register-overlay", help='JSON {"set": [...], "add": [...]}: audited corrections and added '
                        "members for the register (see app/cad_engine/register_overlay.py)")
    parser.add_argument("--slopes", help='JSON {"slopes": {run: {...}}}: runs that rake or cross an apex '
                        "(see app/cad_engine/run_slope.py); a pitch is used only when printed or confirmed")
    parser.add_argument("--member-information", action="store_true",
                        help="M2.2, off by default: add the provenance table and mark line to each member sheet and "
                             "use only deductions a named person confirmed (confirmed_by and confirmed_on)")
    parser.add_argument("--end-details", help='M2.4, needs --member-information: JSON {"<run>": {"start": {"detail", '
                        '"holes": [...], "welds": [...]}, "end": {...}}}. An item is used only with its own printed detail, '
                        "a source and a named confirmation (see app/cad_engine/member_end_details.py)")
    parser.add_argument("--identity-register", help="JSON file of canonical drawing numbers (scheme SS-<CLASS>-<NNN>, "
                        "read if present, written back). Adds canonical-number and cross-reference columns to the "
                        "register; each sheet keeps the number it shows today as an alias "
                        "(see app/cad_engine/drawing_identity.py)")
    parser.add_argument("--canonical-ids", action="store_true",
                        help="the same, with the register file kept at <out-dir>/identity-register.json")
    parser.add_argument("--assembly-schedule", action="store_true",
                        help="M2.4, off by default: add the assembly schedule sheet (SS-SCH-A-001): one row per assembly "
                             "sheet with mark NOT ASSIGNED, quantity NOT ESTABLISHED, a fit status, and the member ends "
                             "that name a detail but are in no assembly")
    parser.add_argument("--cutting-list", action="store_true",
                        help="M2.5, off by default: add the member cutting list (SS-SCH-M-003); a total only when every row "
                             "has a cut length, a grade and a quantity")
    parser.add_argument("--cutting-list-records", help='JSON {"grades": {run: {"grade", "source"}}, "quantities": '
                        '{run: {"quantity", "source"}}}: used only where a source is named')
    parser.add_argument("--release-status", action="store_true",
                        help="M2.5, off by default: add SS-SUM-002, the issue, approval and release status sheet; it "
                             "never raises the package status")
    parser.add_argument("--approvals", help='JSON list of {"role": "CHECKED"|"APPROVED", "name", "date", "source"}; '
                        "a record missing any field is refused and listed; the name is printed as authority not verified")
    parser.add_argument("--revisions", help='JSON list of {"revision", "date", "description", "by"} added to the history')
    parser.add_argument("--design-notes", help='JSON list of {"text", "sheet", "note"}: the engineer\'s general notes, '
                        "adds SS-GEN-001; a note without text or citation is refused and listed")
    parser.add_argument("--schedule-totals", action="store_true",
                        help="M2.5, off by default: a plate list total on the connection schedules, only when every plate "
                             "row is complete; never a bolt or weld total")
    parser.add_argument("--plan-readings", help="opt-in: the engineer's plan PDF. Adds SS-SUM-003 (printed dimensions "
                        "resolved only by a named answer, scaled seats in orange, weld symbols drawn on the details). "
                        "Evidence only; feeds no cut length, hole, weld record, total or status")
    parser.add_argument("--plan-readings-pages", help="zero-based page indexes for --plan-readings, comma separated")
    parser.add_argument("--extra-sheet", action="append", default=[], help="NUMBER|TITLE|PATH, repeatable")
    parser.add_argument("--shop", help="shop whose practice the shop-practice answers describe")
    parser.add_argument("--library-store", help="stored shop library JSON updated with those answers")
    parser.add_argument("--design-package", help="MODULE:FUNCTION returning the job's design fabrication package "
                        "(has .parts); adds a plate sheet and a DXF for every part with an established size")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--project-id", default="UNSPECIFIED")
    parser.add_argument("--package-id", default="SS-PKG-DRAFT")
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    a = parser.parse_args()
    load = lambda p: json.loads(Path(p).read_text())
    report = run_pipeline(
        load(a.register), load(a.classification), Path(a.out_dir), project_id=a.project_id,
        package_id=a.package_id, issue_date=datetime.date.fromisoformat(a.date),
        answers=load(a.answers) if a.answers else None, fabricators=a.fabricator,
        deductions=load(a.deductions) if a.deductions else None,
        observations=load(a.observations) if a.observations else None,
        prior_issues=load(a.prior_issues) if a.prior_issues else None,
        connection_rows=load(a.connection_rows) if a.connection_rows else None,
        observations_source=a.observations_source,
        extra_sheets=[_parse_extra(t) for t in a.extra_sheet],
        shop=a.shop, library_store=Path(a.library_store) if a.library_store else None,
        design_package=_load_factory(a.design_package)() if a.design_package else None,
        connection_corrections=(load(a.connection_corrections)["corrections"] if a.connection_corrections else None),
        slopes=load(a.slopes)["slopes"] if a.slopes else None,
        register_overlay=load(a.register_overlay) if a.register_overlay else None,
        identity_register=(Path(a.identity_register) if a.identity_register
                           else (Path(a.out_dir) / "identity-register.json" if a.canonical_ids else None)),
        member_information=a.member_information, assembly_schedule=a.assembly_schedule, cutting_list=a.cutting_list, schedule_totals=a.schedule_totals,
        release_status=a.release_status, approvals=load(a.approvals) if a.approvals else None,
        revisions=load(a.revisions) if a.revisions else None,
        design_notes=load(a.design_notes) if a.design_notes else None,
        cutting_list_records=load(a.cutting_list_records) if a.cutting_list_records else None,
        end_details=load(a.end_details) if a.end_details else None,
        plan_readings_pdf=Path(a.plan_readings) if a.plan_readings else None,
        plan_readings_pages=([int(p) for p in a.plan_readings_pages.split(",")] if a.plan_readings_pages else None))
    s = report["stages"]
    if report.get("connection_corrections"):
        print(f"connection corrections applied: {len(report['connection_corrections'])}")
    print(f"run sheets: {s['run_sheets']['sheets']}  with cut length: {s['run_sheets']['with_cut_length']}  "
          f"skipped: {s['run_sheets']['skipped']}")
    if isinstance(s["parts"], dict):
        print(f"plate sheets: {s['parts']['sheets']}  DXF files: {s['parts']['dxf_files']}  "
              f"parts skipped: {len(s['parts']['skipped'])}")
    print(f"package: {s['package']['file']}  {s['package']['pages']} pages  {s['package']['status']}")
    for reason, n in list(report["waiting_on_by_reason"].items())[:6]:
        print(f"  {n:3d} runs waiting: {reason}")


if __name__ == "__main__":
    main()
