"""One member sheet per steel run, built from the position register, the end classification and the deduction table.

This joins three things that already exist: where each run sits (the position register), what each end lands
on (the end classification, after Blair's answers), and what comes off the grid length at each end (the
deduction table).  It makes one draft shop sheet per steel run through ``render_shop_member_sheet``.

Truthfulness rules:

* a run gets a drawn cut length only when ``end_connection_deductions.cut_length`` gives one: both ends
  identified on a used basis AND a deduction for both end types.  Otherwise the sheet shows the length as
  NOT ESTABLISHED and says which of those is missing, with the grid length written in the notes only;
* a cut length is never FACT: the sheet shows it bracketed and scaled, and every sheet keeps the
  NOT FOR FABRICATION banner (grade, quantity, bolts and welds are never read yet);
* timber runs and runs with no section are not steel and get no sheet; each is listed in ``skipped``;
* nothing here approves, assumes a deduction or fills a table cell.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.drawing_production_engine import DrawingQA, MemberDrawingModel, _section_profile
from app.cad_engine.end_connection_deductions import (
    END_TYPES,
    STATUS_CONFLICTED,
    STATUS_NOT_ESTABLISHED,
    UNKNOWN_END,
    USED_BASES,
    CutLength,
    DeductionTable,
    cut_length,
)
from app.cad_engine.end_type_proposer import section_family
from app.cad_engine.fabrication_marks import mark_text, resolve_mark
from app.cad_engine.member_end_details import EndDetails, build_end_details
from app.cad_engine.member_information import length_provenance, property_rows, run_properties
from app.cad_engine.section_designation_practice import resolve_section_designation
from app.cad_engine.shop_member_sheet import profile_is_complete, render_shop_member_sheet

from app.cad_engine.bolt_list import bolts_at_ends  # noqa: E402

__all__ = ["RunSheet", "build_run_sheets", "render_run_sheets", "resolve_run_profile", "safe_name"]

_DEFAULT_TOLERANCE_MM = 60.0


@dataclasses.dataclass(frozen=True)
class RunSheet:
    instance: str
    mark: str
    section: str
    sheet: str
    drawing_number: str
    model: MemberDrawingModel
    cut: CutLength
    scaled_length: Mapping[str, Any] | None
    ends: Mapping[str, Mapping[str, Any]]
    notes: tuple[str, ...]
    waiting_on: tuple[str, ...]
    end_bolts: tuple[Mapping[str, str], ...] = ()
    #: the end-view profile used (None = not resolved) and how the designation was read
    profile: Mapping[str, Any] | None = None
    resolution: Any = None
    #: M2.2 (opt-in): rows for the provenance table, the mark line and the length provenance
    provenance_rows: tuple[tuple[str, str, str, str], ...] = ()
    mark_text: str = ""
    length_provenance: Any = None
    #: M2.4 (opt-in): the established holes and welds, the rejected ones and the Table G rows
    end_details: EndDetails | None = None


def resolve_run_profile(
    section: str, *, catalogue: Mapping[str, Any] | None = None, practice: Any = None,
) -> tuple[Mapping[str, Any] | None, Any]:
    """``(profile, resolution)`` for a printed section.

    With R11 enabled the printed designation is read against the checked series first and the
    admitted published row is used; otherwise (or when that does not give complete geometry) the
    plain catalogue / explicit-designation route applies, exactly as before.
    """
    resolution = resolve_section_designation(section, practice)
    if resolution is not None and resolution.resolved:
        profile = _section_profile(resolution.catalogue_key, catalogue)[0]
        if profile_is_complete(profile):
            return profile, resolution
    return _section_profile(section, catalogue)[0], (
        resolution if resolution is not None and resolution.resolved else None)


def safe_name(instance: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", instance).strip("-")


def _tolerance(entry: Mapping[str, Any]) -> float:
    raw = entry.get("tolerance_mm")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
        return float(raw)
    match = re.search(r"(\d+(?:\.\d+)?)", str(raw or ""))
    return float(match.group(1)) if match else _DEFAULT_TOLERANCE_MM


def _end_info(classification: Mapping[str, Any], instance: str, side: str) -> dict[str, Any]:
    pair = (classification.get("ends") or {}).get(instance) or {}
    item = pair.get(side) if isinstance(pair, Mapping) else None
    item = item if isinstance(item, Mapping) else {}
    end_type, basis = item.get("type"), item.get("basis")
    used = end_type in END_TYPES and basis in USED_BASES
    if used and basis in ("CONFIRMED_RULE", "FABRICATOR_ANSWER"):
        used = bool(item.get("confirmed_by")) and bool(item.get("confirmed_on"))
    return {
        "type": end_type if used else UNKNOWN_END,
        "proposed_type": None if used else (end_type if end_type in END_TYPES else None),
        "basis": basis if used else None,
        "evidence": str(item.get("evidence") or ""),
        "confirmed_by": item.get("confirmed_by"),
    }


def build_run_sheets(
    register: Mapping[str, Any], classification: Mapping[str, Any], table: DeductionTable,
    *, drawing_prefix: str = "SS-MBR", revision: str = "A", bolt_rows: Sequence[Mapping[str, Any]] = (),
    catalogue: Mapping[str, Any] | None = None, practice: Any = None,
    require_confirmed_deductions: bool = False, member_information: bool = False,
    mark_policy: Any = None, supplied_marks: Mapping[str, Any] | None = None,
    end_details: Mapping[str, Any] | None = None, weld_rows: Sequence[Mapping[str, Any]] = (),
) -> tuple[list[RunSheet], list[dict[str, str]]]:
    """``(sheets, skipped)``: one RunSheet per steel run, and why each other entry got none.

    M2.2 options, all off by default so existing output is unchanged:

    * ``require_confirmed_deductions``: a deduction no named person has confirmed (name and date) is not
      used, so the run has no cut length and the sheet says which end type is waiting;
    * ``member_information``: implies the above, and adds the provenance table (TABLE F) and the mark
      line to each sheet.  ``mark_policy`` and ``supplied_marks`` feed ``fabrication_marks``; with none
      given every mark is NOT ASSIGNED.
    * M2.4 (only with ``member_information``): TABLE G, the end details, holes and welds.  ``end_details`` is
      ``{run: {"start": {"detail", "holes", "welds"}, "end": {...}}}``; an item is used only with its own printed
      detail, a source, its numbers and a named confirmation (see ``member_end_details``), and ``weld_rows`` are
      only ever shown as recorded for the detail, not placed.  With none supplied the table says what is missing.
    """
    if end_details and not member_information:
        raise ValueError("end details were given but member_information is off: they would be ignored")
    confirmed_only = require_confirmed_deductions or member_information
    sheets: list[RunSheet] = []
    skipped: list[dict[str, str]] = []
    for entry in register.get("entries", []):
        instance = str(entry.get("instance"))
        mark = str(entry.get("mark") or "")
        section = entry.get("schedule_section")
        family = section_family(section)
        if entry.get("excluded_by_fabricator"):
            skipped.append({"instance": instance, "why": "taken out by the fabricator"})
            continue
        if not section or family in (None, "TIMBER"):
            skipped.append({"instance": instance, "why": "timber or no steel section on the schedule"})
            continue
        if not isinstance(entry.get("start_mm"), Mapping) or entry["start_mm"].get("x") is None:
            skipped.append({"instance": instance, "why": "no position read on the plan"})
            continue
        start = _end_info(classification, instance, "start")
        end = _end_info(classification, instance, "end")
        length, length_status = entry.get("scaled_length_mm"), (
            entry.get("status") if entry.get("scaled_length_mm") else STATUS_NOT_ESTABLISHED)
        cut = cut_length(grid_length_mm=length, grid_length_status=str(length_status or ""),
                         start_type=start["type"], end_type=end["type"], table=table,
                         require_confirmed=confirmed_only)
        if entry.get("length_blocker") and not cut.length_mm:
            # a slope reading withheld the plan length (see run_slope): say that, not "no grid length"
            cut = dataclasses.replace(cut, reason=str(entry["length_blocker"]))
        scaled = None
        if cut.length_mm:
            scaled = {
                "length_mm": cut.length_mm, "tolerance_mm": _tolerance(entry),
                "confidence": entry.get("confidence"),
                "source": f"THE DESIGN PLAN GRID LENGTH LESS END DEDUCTIONS ({cut.arithmetic})",
            }
        number = f"{drawing_prefix}-{safe_name(instance)}"
        waiting: list[str] = []
        qa: list[DrawingQA] = []

        def block(code: str, field: str, statement: str, action: str, cls: str = "UNRESOLVED") -> None:
            qa.append(DrawingQA(code, "BLOCKING", number, instance, field, statement, action,
                                entry.get("source"), cls))

        if not cut.length_mm:
            if cut.status == STATUS_CONFLICTED:
                block("RUN_LENGTH", "length", cut.reason, "Check the end types with the fabricator.",
                      "CONFLICTED")
            else:
                block("RUN_LENGTH", "length", f"Cut length not established: {cut.reason.lower()}.",
                      "Fabricator to identify the ends and give the end deductions.", "NOT_ESTABLISHED")
            waiting.append(cut.reason)
        for label, info in (("start", start), ("end", end)):
            if info["type"] == UNKNOWN_END:
                hint = (f" Rule proposes {info['proposed_type']}; not used until a rule is confirmed."
                        if info["proposed_type"] else "")
                block(f"RUN_{label.upper()}_END", f"{label} end",
                      f"The {label} end connection is not identified.{hint}",
                      "Fabricator to name what this end lands on.")
        block("RUN_GRADE_QTY", "grade / quantity",
              "Grade, quantity and fabrication mark are not read for this run.",
              "Take from the schedule notes or the fabricator.", "NOT_ESTABLISHED")
        end_bolts = tuple(bolts_at_ends({"start": start, "end": end}, bolt_rows, unknown=UNKNOWN_END))
        details = (build_end_details({"start": start, "end": end}, (end_details or {}).get(instance),
                                     bolt_rows, weld_rows, length_mm=cut.length_mm, unknown=UNKNOWN_END)
                   if member_information else None)
        if details is not None and details.geometry_established:
            statement = ("Only the holes and welds listed as established in TABLE G are read for this run; every other "
                         "hole position and weld at the ends is not established.")
        else:
            statement = ("Welds at the ends are not read for this run; a bolt group is shown only for an end whose printed "
                         "detail is known (TABLE E)." if end_bolts else
                         "Bolt groups, holes and welds at the ends are not read for this run.")
        block("RUN_BOLTS_WELDS", "bolts and welds", statement,
              "Read from the connection details once the end types are named.", "NOT_ESTABLISHED")
        profile, resolution = resolve_run_profile(str(section), catalogue=catalogue, practice=practice)
        grid_note = str(entry.get("length_note") or "").rstrip(".") or (
            f"GRID LENGTH ~{length:g} (SCALED FROM {entry.get('sheet')}, NOT PRINTED)"
            if length else "NO GRID LENGTH READ FOR THIS RUN")
        model = MemberDrawingModel(
            drawing_id=number, drawing_number=number, drawing_class="MEMBER", member_id=instance,
            source_mark=mark, section=str(section), member_type=None, length_mm=None, grade=None,
            quantity=None, orientation=None, detail_reference=None, revision=revision,
            status="DRAFT", can_render=True, review_banner=True, dimensions=(), callouts=(),
            views=(), source_ids=(instance,),
            citations=(f"38958_60 Sarsfield Structural drawings.pdf, {entry.get('sheet')}",),
            evidence_status="SCALED_UNCONFIRMED", notes=(grid_note,), blockers=tuple(waiting),
            qa=tuple(qa))
        notes = [grid_note + "."]
        for label, info in (("START", start), ("END", end)):
            basis = info["basis"] or "NOT IDENTIFIED"
            who = f" ({info['confirmed_by']})" if info["confirmed_by"] else ""
            notes.append(f"{label} END: {info['type']} — BASIS {basis}{who}. {info['evidence']}".strip())
        if entry.get("open_question"):
            notes.append(f"OPEN QUESTION ON THE POSITION: {entry['open_question']}")
        info: dict[str, Any] = {}
        if member_information:
            mark_result = resolve_mark(instance, (supplied_marks or {}).get(instance), policy=mark_policy)
            lengths = length_provenance(cut, str(length_status or ""), table)
            props = run_properties(
                section=section, resolution=resolution, length=lengths,
                mark_status_text=mark_text(mark_result), source=model.citations[0] if model.citations else None)
            info = {"provenance_rows": tuple(property_rows(props)), "mark_text": mark_text(mark_result),
                    "length_provenance": lengths, "end_details": details}
        sheets.append(RunSheet(
            instance=instance, mark=mark, section=str(section), sheet=str(entry.get("sheet")),
            drawing_number=number, model=model, cut=cut, scaled_length=scaled,
            ends={"start": start, "end": end}, notes=tuple(notes), waiting_on=tuple(waiting),
            end_bolts=end_bolts, profile=profile if profile_is_complete(profile) else None,
            resolution=resolution, **info))
    return sheets, skipped


def render_run_sheets(
    sheets: Sequence[RunSheet], out_dir: str | Path, *, package_id: str, project_id: str,
    issue_date: datetime.date, general_notes: Sequence[tuple[str, str]] = (),
) -> list[Path]:
    """Render each run to ``out_dir/<drawing number>.pdf`` and return the paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for run in sheets:
        notes = list(general_notes) + [(text, run.sheet) for text in run.notes]
        resolution = run.resolution
        profile = run.profile if run.profile is not None else _section_profile(run.section)[0]
        ends = {
            "start": {"type": run.ends["start"]["type"] if run.ends["start"]["type"] != UNKNOWN_END else None,
                      "basis": run.ends["start"]["basis"], "deduction_mm": run.cut.start_deduction_mm},
            "end": {"type": run.ends["end"]["type"] if run.ends["end"]["type"] != UNKNOWN_END else None,
                    "basis": run.ends["end"]["basis"], "deduction_mm": run.cut.end_deduction_mm},
            "grid_length_mm": run.cut.grid_length_mm, "cut_length_mm": run.cut.length_mm,
            "arithmetic": run.cut.arithmetic, "reason": run.cut.reason,
        }
        paths.append(render_shop_member_sheet(
            run.model, out / f"{run.drawing_number}.pdf", package_id=package_id,
            project_id=project_id, issue_date=issue_date, general_notes=notes, profile=profile,
            scaled_length=run.scaled_length, section_resolution=resolution, ends=ends, end_bolts=run.end_bolts,
            provenance_rows=run.provenance_rows, mark_text=run.mark_text,
            end_detail_rows=run.end_details.rows if run.end_details is not None else (),
            end_holes=run.end_details.holes if run.end_details is not None else (),
            end_welds=run.end_details.welds if run.end_details is not None else ()))
    return paths
