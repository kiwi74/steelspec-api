"""Package inputs rebuilt from the current register: arrangement-plan sheets and the issues list.

Both used to be built once by hand for the pilot package and went stale as the register changed.  These
functions rebuild them from the register every time the pipeline runs.

* ``arrangement_sheets_from_register`` groups the STEEL runs that have a usable start and end by plan sheet, in the
  shape ``render_arrangement_plan`` takes.  Timber runs are not drawn; runs with no usable start and end are
  returned in ``undrawn`` (so the sheet can say so) and are never given a guessed position.
* ``build_issues`` joins: the questions the register leaves open, hand-written observations (bolt grade, scope,
  rules) given as plain data (each may carry ``issue_id`` to keep an earlier question's id), one question per steel run whose end connections are not identified, and then
  carries over answers recorded earlier for the SAME issue id.  An answer is never created here and never turns an
  issue into an approval: only answers already on a prior issues file are copied, unchanged.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.end_type_proposer import section_family
from app.cad_engine.shop_issues_list import (
    Answer,
    Issue,
    issues_as_json,
    issues_from_observations,
    issues_from_register,
    new_issue,
)

__all__ = ["arrangement_sheets_from_register", "build_issues"]

_SHEET_TITLES = {"S101": "FIRST FLOOR AND STAIR FRAMING", "S102": "ROOF FRAMING", "S103": "CENTRAL ROOF FRAMING"}


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def arrangement_sheets_from_register(register: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """``(sheets, undrawn)`` for ``render_arrangement_plan``; ``undrawn`` lists instances left off and why."""
    by_sheet: dict[str, list[dict[str, Any]]] = {}
    undrawn: list[str] = []
    for entry in register.get("entries", []):
        instance = str(entry.get("instance"))
        family = section_family(entry.get("schedule_section"))
        if entry.get("excluded_by_fabricator") or not entry.get("schedule_section") or family in (None, "TIMBER"):
            continue
        start, end = entry.get("start_mm") or {}, entry.get("end_mm") or {}
        if not all(_num(p.get(k)) for p in (start, end) for k in ("x", "y")):
            undrawn.append(f"{instance}: no usable start and end position")
            continue
        length = entry.get("scaled_length_mm")
        plan_only = bool(entry.get("plan_only")) or instance.endswith("-plan")
        by_sheet.setdefault(str(entry.get("sheet")), []).append({
            "mark": str(entry.get("mark")), "start": {"x": start["x"], "y": start["y"]},
            "end": {"x": end["x"], "y": end["y"]}, "confidence": entry.get("confidence"),
            "length_mm": length, "length_status": entry.get("status") if _num(length) else "NOT_ESTABLISHED",
            "plan_only": plan_only, "plan_length_mm": length if plan_only else None,
        })
    sheets = [{"sheet": s, "title": _SHEET_TITLES.get(s, f"{s} MEMBER RUNS"), "runs": runs}
              for s, runs in sorted(by_sheet.items())]
    return sheets, undrawn


def _answer_from_mapping(raw: Mapping[str, Any]) -> Answer:
    names = {f.name for f in dataclasses.fields(Answer)}
    return Answer(**{k: v for k, v in raw.items() if k in names})


def build_issues(
    register: Mapping[str, Any], *, observations: Sequence[Mapping[str, Any]] = (),
    run_manifest: Mapping[str, Any] | None = None, prior_issues: Mapping[str, Any] | None = None,
    source: str = "position-register", observations_source: str = "package",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(issues_json, info)``: the issues-list JSON the package summary reads, and what was carried over."""
    issues: list[Issue] = list(issues_from_register(register, source=source))
    made = issues_from_observations(list(observations), source=observations_source)
    for obs, item in zip(observations, made):
        # an observation may keep the id an earlier question had, so its recorded answer still belongs to it
        pinned = obs.get("issue_id")
        issues.append(dataclasses.replace(item, issue_id=str(pinned)) if pinned else item)
    if run_manifest:
        for run in run_manifest.get("runs", []):
            open_sides = [s for s in ("start", "end") if run[s]["type"] in (None, "UNKNOWN")]
            if not open_sides:
                continue
            issues.append(new_issue(
                title=f"What does the {' and '.join(open_sides)} of {run['instance']} land on?",
                question=(f"Run {run['instance']} ({run['mark']} {run['section']}): the connection at its "
                          f"{' and '.join(open_sides)} is not identified, so there is no cut length. "
                          f"What does each of those ends connect to?"),
                entity=run["instance"], field="end_connection", kind=run["instance"], owner="FABRICATOR",
                why_blocking="A cut length needs both ends identified and a deduction for each end type.",
                affects=("member schedule", "member sheets"), source="member-run-sheets"))
    carried: list[str] = []
    prior = {i["issue_id"]: i for i in (prior_issues or {}).get("issues", [])}
    final: list[Issue] = []
    for issue in issues:
        old = prior.get(issue.issue_id)
        if old and old.get("answers"):
            answers = tuple(_answer_from_mapping(a) for a in old["answers"])
            issue = dataclasses.replace(issue, status=old.get("status", issue.status), answers=answers)
            carried.append(issue.issue_id)
        final.append(issue)
    ids = {i.issue_id for i in final}
    info = {
        "issues": len(final), "answers_carried_over": carried,
        "prior_issues_not_regenerated": sorted(i for i in prior if i not in ids),
    }
    return json.loads(issues_as_json(final)), info
