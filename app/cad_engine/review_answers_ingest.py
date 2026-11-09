"""Turn the answers from Blair's review page into inputs the engines already accept.

The review page stores one answer document per question.  This module reads those documents (either the
page's "Copy answers" export or a plain list of answer documents) and produces:

* ``rule_confirmations``  -> ``end_type_proposer.apply_confirmed_rules`` (rule E0, E1, E2 confirmed by a named person);
* ``end_answers``         -> member ends set by the fabricator, basis FABRICATOR_ANSWER (needs a name and a date);
* ``deduction_table``     -> ``end_connection_deductions.table_from_mapping``;
* ``position_actions``    -> position confirmations, moves and exclusions applied to a copy of the register;
* ``practice_settings``   -> choices for rules not yet coded (R5, R7, R8, B1 scope), recorded with who and when;
* ``shop_standards``      -> end answers the fabricator asked to be remembered for the shop;
* ``library_confirmations`` -> shop-practice values (weld size, hole by bolt size, grade by family, standing notes)
                             for ``apply_library_confirmations`` (the stored shop library);
* ``referrals``           -> questions passed to the engineer;
* ``followups``           -> answers that need a person or an engine step that does not exist yet.

Safety rules, all enforced here:

* Only a person on the supplied fabricator role list is applied.  Any other name is listed and ignored.
* An answer is never an approval and never changes a printed design value.  A printed end detail beats a
  fabricator answer; the clash is reported, not resolved.
* A moved position keeps SCALED_UNCONFIRMED: dragging on a 1:100 plan is still a scaled reading.
* An ``OTHER`` or ``DIFFERENT`` answer is never turned into an end type.  It goes to the follow-up list.
* Withdrawn answers are dropped.  If a question appears twice the later one wins.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.end_connection_deductions import (
    BASIS_FABRICATOR_ANSWER,
    BASIS_PRINTED_DETAIL,
    BASIS_PLAN_FEATURE,
    END_TYPES,
    DeductionError,
    table_from_mapping,
)
from app.cad_engine.shop_issues_list import RoleList

__all__ = [
    "IngestResult", "answers_from_export", "ingest_answers", "apply_position_actions", "build_classification",
    "RULE_QUESTIONS", "END_QUESTIONS", "POSITION_QUESTIONS", "PRACTICE_QUESTIONS", "LIBRARY_QUESTIONS",
    "apply_library_confirmations",
]

#: Review-page question id -> proposer rule it confirms when answered YES.
RULE_QUESTIONS: Mapping[str, str] = {"rule-e0": "E0", "rule-e1": "E1", "rule-e2": "E2"}

#: Review-page end question id -> (register instance, side).
END_QUESTIONS: Mapping[str, tuple[str, str]] = {
    "end-b5a-end": ("B5-a", "end"),
    "end-b8a-start": ("B8-a", "start"),
    "end-b8a-end": ("B8-a", "end"),
    "end-b7j-start": ("B7-J", "start"),
    "end-b7j-end": ("B7-J", "end"),
    "end-b15top-start": ("B15-top", "start"),
    "end-b15bot-start": ("B15-bottom", "start"),
    "end-b15j-start": ("B15-J", "start"),
    "end-b15j-end": ("B15-J", "end"),
    "end-s103top-start": ("S103-B2-top", "start"),
    "end-s103top-end": ("S103-B2-top", "end"),
    "end-s103bot-start": ("S103-B2-bottom", "start"),
    "end-s103bot-end": ("S103-B2-bottom", "end"),
}

#: Question id -> register instance, for questions answered by confirming or dragging a position.
POSITION_QUESTIONS: Mapping[str, str] = {
    "pos-b2a": "B2-a", "pos-b5a": "B5-a", "pos-b8a": "B8-a", "pos-b7c": "B7-C", "pos-b17": "B17", "pos-b16": "B16",
}

#: Questions whose answer is a setting for a rule that is not coded yet.  Recorded, not consumed.
PRACTICE_QUESTIONS: Mapping[str, str] = {
    "rule-r5": "R5_steel_grade_scope", "rule-r7": "R7_plate_numbering",
    "rule-r8": "R8_repeated_item_quantity", "rule-b1": "B1_scope",
    "lib-plate-min": "L5_plate_thickness_default", "lib-studs": "L6_stud_starter_spacing",
}

#: Shop-practice questions whose answers go into the stored shop library (``shop_library_store``).
#: What each answer means is fixed here and must match the wording shown on the page:
#:   lib-weld        YES = 6 mm fillet where the engineer prints no size; DIFFERENT + values {"mm": n}
#:   lib-hole-bolt   YES = M12 14, M16 18, M20 22 mm; DIFFERENT + values {"M20": 20, ...} (sizes given only)
#:   lib-grade-open  choice "300" or "300+" for plates and open sections; DIFFERENT + values {"grade": g}
#:   lib-grade-hollow  choice "350" or "450" for hollow sections; DIFFERENT + values {"grade": g}
#:   lib-notes       YES = notch radius 5 mm min, hard-stamped marks, 10% FPBW external testing are
#:                   this shop's standard notes
LIBRARY_QUESTIONS = ("lib-weld", "lib-hole-bolt", "lib-grade-open", "lib-grade-hollow", "lib-notes")
_OPEN_FAMILIES = ("PLATE", "UB", "UC", "PFC", "EA", "UA")
_HOLLOW_FAMILIES = ("SHS", "RHS", "CHS")
_STANDARD_HOLES = {"M12": 14, "M16": 18, "M20": 22}
_STANDARD_NOTES = (
    ("notch_radius_mm_min", "ALL", "5"),
    ("marking_note", "ALL", "ALL MEMBERS AND ASSEMBLY MARKS TO BE HARD STAMPED"),
    ("inspection_note", "ALL", "10% OF FPBW TO BE TESTED BY EXTERNAL INSPECTOR"),
)

#: Questions that need a person or an engine step that does not exist yet.  The choice is kept verbatim.
FOLLOWUP_QUESTIONS: Mapping[str, str] = {
    "rule-j15": "B15 over the grid J column: splitting a run at a column is not built; the choice is recorded",
    "pos-b8b": "Which mark applies on the grid 5 line: the register has one uncertain entry for it",
    "pos-b14": "Stair stringer run (4,500 or about 3,900): sloped members have no cut-length engine yet",
    "pos-hjw": "Extra B1 line, west side of the H to J roof: timber member, no steel position to change",
    "pos-hje": "Extra B1 line, east side of the H to J roof: timber member, no steel position to change",
}

_NOT_END_TYPES = ("OTHER", "DIFFERENT")


@dataclass
class IngestResult:
    rule_confirmations: dict[str, dict[str, str]] = field(default_factory=dict)
    end_answers: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    deduction_table: dict[str, Any] | None = None
    position_actions: dict[str, dict[str, Any]] = field(default_factory=dict)
    practice_settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    shop_standards: list[dict[str, Any]] = field(default_factory=list)
    library_confirmations: list[dict[str, Any]] = field(default_factory=list)
    referrals: list[dict[str, Any]] = field(default_factory=list)
    followups: list[dict[str, Any]] = field(default_factory=list)
    ignored: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "rule_confirmations": self.rule_confirmations, "end_answers": self.end_answers,
            "deduction_table": self.deduction_table, "position_actions": self.position_actions,
            "practice_settings": self.practice_settings, "shop_standards": self.shop_standards,
            "library_confirmations": self.library_confirmations,
            "referrals": self.referrals, "followups": self.followups, "ignored": self.ignored,
            "warnings": self.warnings, "counts": self.counts,
            "note": "Answers are fabricator input. None of this is an approval and none of it changes a printed value.",
        }


# ---------------------------------------------------------------------------------------------- reading

def answers_from_export(raw: Any, roles: RoleList | None = None,
                        superseded: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Answer documents from the page's copy-export, a list of documents, or a ``{"docs": [...]}`` listing.

    Withdrawn answers are dropped.  Where a question appears twice the later ``at`` wins, except that
    when ``roles`` is given an answer from a person on the fabricator list always beats one from anyone
    else, so a later tap by somebody who is not a fabricator can never hide a fabricator's answer.
    Answers dropped for appearing twice are appended to ``superseded`` when that list is passed.
    """
    items: Sequence[Any]
    if isinstance(raw, Mapping):
        items = raw.get("answers") or raw.get("docs") or []
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        items = raw
    else:
        raise ValueError("answers must be an export object or a list of answer documents")

    def rank(doc: Mapping[str, Any]) -> tuple[int, str]:
        trusted = 1 if roles is None or roles.is_fabricator(str(doc.get("by") or "")) else 0
        return (trusted, str(doc.get("at") or ""))

    latest: dict[str, dict[str, Any]] = {}
    for item in items:
        doc = item.get("data") if isinstance(item, Mapping) and isinstance(item.get("data"), Mapping) else item
        if not isinstance(doc, Mapping):
            continue
        qid = doc.get("qid") or doc.get("id")
        if not qid or str(doc.get("status") or "ANSWERED") != "ANSWERED":
            continue
        doc = dict(doc)
        doc["qid"] = str(qid)
        if qid not in latest or rank(doc) >= rank(latest[qid]):
            loser = latest.get(qid)
            latest[qid] = doc
        else:
            loser = doc
        if loser is not None and superseded is not None:
            superseded.append({"qid": str(qid), "by": str(loser.get("by") or "").strip(),
                               "reason": "SUPERSEDED: ANOTHER ANSWER TO THIS QUESTION TAKES PRECEDENCE"})
    return list(latest.values())


def _date(doc: Mapping[str, Any]) -> str:
    return str(doc.get("at") or "")[:10]


def _stamp(doc: Mapping[str, Any]) -> dict[str, str]:
    return {"by": str(doc.get("by") or "").strip(), "on": _date(doc)}


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _point(value: Any) -> dict[str, float] | None:
    if isinstance(value, Mapping) and _finite(value.get("x")) and _finite(value.get("y")):
        return {"x": float(value["x"]), "y": float(value["y"])}
    return None


# ---------------------------------------------------------------------------------------------- ingest

def ingest_answers(answers: Iterable[Mapping[str, Any]], roles: RoleList, *, reviewer_label: str = "review page") -> IngestResult:
    """Sort the answers into the engines' inputs.  ``roles`` says who counts as a fabricator."""
    result = IngestResult()
    table_values: dict[str, Any] | None = None
    table_doc: Mapping[str, Any] | None = None
    docs = list(answers)
    applied = 0

    for doc in docs:
        qid = str(doc.get("qid"))
        who = str(doc.get("by") or "").strip()
        choice = str(doc.get("choice") or "")
        note = str(doc.get("note") or "")
        if not who or not _date(doc):
            result.ignored.append({"qid": qid, "by": who, "reason": "NO NAME OR DATE RECORDED"})
            continue
        if not roles.is_fabricator(who):
            result.ignored.append({"qid": qid, "by": who, "reason": "NOT ON THE FABRICATOR ROLE LIST"})
            continue
        stamp = _stamp(doc)

        if choice == "ASK_ENGINEER":
            result.referrals.append({"qid": qid, "title": doc.get("title"), "note": note, **stamp})
            applied += 1
            continue

        if qid in RULE_QUESTIONS:
            rule = RULE_QUESTIONS[qid]
            if choice == "YES":
                result.rule_confirmations[rule] = stamp
            else:
                result.followups.append({"qid": qid, "choice": choice, "note": note, **stamp,
                                         "what": f"Rule {rule} not confirmed ({doc.get('label')}); proposals stay unused"})
            applied += 1

        elif qid in END_QUESTIONS:
            instance, side = END_QUESTIONS[qid]
            if choice in END_TYPES and choice not in _NOT_END_TYPES:
                item = {"type": choice, "basis": BASIS_FABRICATOR_ANSWER, "confirmed_by": stamp["by"],
                        "confirmed_on": stamp["on"],
                        "evidence": f"Answered by {stamp['by']} on {stamp['on']} in the {reviewer_label}"
                                    + (f" (applied from {doc['from']})" if doc.get("via") == "apply-similar" else "")
                                    + (f": {note}" if note else "")}
                result.end_answers.setdefault(instance, {})[side] = item
                if doc.get("scope") == "SHOP" and doc.get("standardKey"):
                    result.shop_standards.append({"key": doc["standardKey"], "choice": choice, "from": qid, **stamp})
            else:
                result.followups.append({"qid": qid, "choice": choice, "note": note, **stamp,
                                         "what": "End answered as OTHER or not a known end type: left UNKNOWN until it is described"})
            applied += 1

        elif qid in POSITION_QUESTIONS:
            instance = POSITION_QUESTIONS[qid]
            values = doc.get("values") if isinstance(doc.get("values"), Mapping) else {}
            if choice == "RIGHT":
                result.position_actions[instance] = {"action": "CONFIRMED", "note": note, **stamp}
            elif choice == "MOVED":
                now = values.get("now") if isinstance(values.get("now"), Mapping) else {}
                start, end = _point(now.get("start")), _point(now.get("end"))
                if start and end and (start != end):
                    result.position_actions[instance] = {"action": "MOVED", "start": start, "end": end,
                                                         "note": note, **stamp}
                else:
                    result.warnings.append(f"{qid}: moved position had no usable start and end; not applied")
            elif choice == "NOT_A_MEMBER":
                result.position_actions[instance] = {"action": "EXCLUDED", "note": note, **stamp}
            else:
                result.followups.append({"qid": qid, "choice": choice, "note": note, **stamp,
                                         "what": "Position answer needs a person to act on it"})
            applied += 1

        elif qid in PRACTICE_QUESTIONS:
            result.practice_settings[PRACTICE_QUESTIONS[qid]] = {
                "choice": choice, "label": doc.get("label"), "note": note, **stamp,
                "wired_into_engines": False}
            applied += 1

        elif qid in LIBRARY_QUESTIONS:
            values = doc.get("values") if isinstance(doc.get("values"), Mapping) else {}
            items = _library_items(qid, choice, values)
            if items is None:
                result.followups.append({"qid": qid, "choice": choice, "note": note, **stamp,
                                         "what": "Shop-practice answer not applied to the library: choice or value not usable"})
            else:
                for kind, topic, value in items:
                    result.library_confirmations.append({"kind": kind, "topic": topic, "value": value,
                                                         "qid": qid, "note": note, **stamp})
            applied += 1

        elif qid == "ded-table":
            table_doc = doc
            table_values = doc.get("values") if isinstance(doc.get("values"), Mapping) else {}
            applied += 1

        elif qid in FOLLOWUP_QUESTIONS:
            result.followups.append({"qid": qid, "choice": choice, "label": doc.get("label"), "note": note, **stamp,
                                     "what": FOLLOWUP_QUESTIONS[qid]})
            applied += 1

        else:
            result.warnings.append(f"unknown question id {qid!r}: ignored")

    if table_doc is not None and table_values is not None:
        stamp = _stamp(table_doc)
        entries: dict[str, Any] = {}
        for end_type, item in table_values.items():
            if end_type not in END_TYPES:
                result.warnings.append(f"deduction table: unknown end type {end_type!r} ignored")
                continue
            item = item if isinstance(item, Mapping) else {}
            if item.get("varies"):
                entries[end_type] = {"deduction_mm": None, "source": "", "note": "Fabricator marked: varies member to member"}
            elif item.get("mm") is not None:
                entries[end_type] = {"deduction_mm": item.get("mm"),
                                     "source": f"{stamp['by']}, {reviewer_label}, {stamp['on']}",
                                     "note": str(table_doc.get("note") or "")}
        mapping = {"entries": entries}
        try:
            table_from_mapping(mapping)
            result.deduction_table = mapping
        except DeductionError as exc:
            result.warnings.append(f"deduction table refused: {exc}")

    result.counts = {"answers_read": len(docs), "applied": applied, "ignored": len(result.ignored),
                     "rules_confirmed": len(result.rule_confirmations),
                     "library_values": len(result.library_confirmations),
                     "ends_answered": sum(len(v) for v in result.end_answers.values()),
                     "referred_to_engineer": len(result.referrals), "followups": len(result.followups),
                     "deduction_rows": len((result.deduction_table or {}).get("entries", {}))}
    return result


# ---------------------------------------------------------------------------------------------- library

def _number(value: Any, limit: float) -> str | None:
    if not _finite(value) or not (0 < value <= limit):
        return None
    return f"{value:g}"


def _grade(value: Any) -> str | None:
    text = str(value or "").strip().upper()
    ok = text[:1].isdigit() and len(text) <= 8 and all(c.isalnum() or c in "+/." for c in text)
    return text if ok else None


def _library_items(qid: str, choice: str, values: Mapping[str, Any]) -> list[tuple[str, str, str]] | None:
    """(kind, topic, value) rows an answer confirms, or ``None`` when the answer is not usable."""
    if qid == "lib-weld":
        mm = "6" if choice == "YES" else _number(values.get("mm"), 25) if choice == "DIFFERENT" else None
        return [("weld_size_mm", "ALL", mm)] if mm else None
    if qid == "lib-hole-bolt":
        if choice == "YES":
            return [("hole_diameter_for_bolt_mm", size, str(mm)) for size, mm in _STANDARD_HOLES.items()]
        if choice == "DIFFERENT":
            rows = []
            for size, raw in values.items():
                mm = _number(raw, 60)
                if len(str(size)) == 3 and str(size).startswith("M") and str(size)[1:].isdigit() and mm:
                    rows.append(("hole_diameter_for_bolt_mm", str(size), mm))
            return rows or None
    if qid in ("lib-grade-open", "lib-grade-hollow"):
        families = _OPEN_FAMILIES if qid == "lib-grade-open" else _HOLLOW_FAMILIES
        grade = _grade(values.get("grade")) if choice == "DIFFERENT" else _grade(choice)
        return [("grade_by_family", family, grade) for family in families] if grade else None
    if qid == "lib-notes" and choice == "YES":
        return list(_STANDARD_NOTES)
    return None


def apply_library_confirmations(store: dict[str, Any], shop: str, confirmations: Iterable[Mapping[str, Any]],
                                roles: RoleList) -> dict[str, int]:
    """Write confirmed shop-practice values into ``store`` for ``shop``.  Only role-list fabricators count."""
    from app.cad_engine import shop_library_store as library

    names = sorted(roles.fabricators)
    applied = refused = 0
    for item in confirmations:
        try:
            library.confirm(store, shop, item["kind"], item["topic"], item["value"], by=item["by"],
                            on=item["on"], fabricators=names, scope="shop",
                            note=item.get("note") or f"review page answer {item.get('qid')}")
            applied += 1
        except (PermissionError, ValueError):
            refused += 1
    return {"confirmed": applied, "refused": refused}


# ---------------------------------------------------------------------------------------------- applying

def apply_position_actions(register: Mapping[str, Any], actions: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """A copy of the register with confirmed, moved and excluded runs marked.

    A moved run keeps SCALED_UNCONFIRMED and records where it was and who moved it.  The register passed in is
    never changed.
    """
    out = copy.deepcopy(dict(register))
    seen = set()
    for entry in out.get("entries", []):
        action = actions.get(entry.get("instance"))
        if not action:
            continue
        seen.add(entry.get("instance"))
        kind = action.get("action")
        who = {"by": action.get("by"), "on": action.get("on")}
        if kind == "CONFIRMED":
            entry["position_confirmed_by"] = who
        elif kind == "EXCLUDED":
            entry["excluded_by_fabricator"] = who
        elif kind == "MOVED":
            entry["moved_from"] = {"start_mm": entry.get("start_mm"), "end_mm": entry.get("end_mm"),
                                   "scaled_length_mm": entry.get("scaled_length_mm")}
            entry["start_mm"] = {"x": round(action["start"]["x"]), "y": round(action["start"]["y"])}
            entry["end_mm"] = {"x": round(action["end"]["x"]), "y": round(action["end"]["y"])}
            entry["scaled_length_mm"] = round(math.hypot(entry["end_mm"]["x"] - entry["start_mm"]["x"],
                                                         entry["end_mm"]["y"] - entry["start_mm"]["y"]))
            entry["status"] = "SCALED_UNCONFIRMED"
            entry["position_set_by"] = who
            entry["notes"] = (str(entry.get("notes") or "") + f" Position set by {who['by']} on {who['on']} by dragging on the plan (still scaled).").strip()
    missing = sorted(set(actions) - seen)
    if missing:
        out.setdefault("ingest_warnings", []).append(f"position answers for runs not in the register: {missing}")
    return out


def build_classification(
    register: Mapping[str, Any], base_classification: Mapping[str, Any], ingest: IngestResult,
) -> dict[str, Any]:
    """The classification mapping to give ``end_types_from_mapping``, after the answers.

    Order of authority, highest first: a printed detail or plan feature, then a fabricator's own answer for that end,
    then a proposal whose rule the fabricator confirmed.  A fabricator answer that disagrees with a printed detail is
    kept out and reported.
    """
    from app.cad_engine.end_type_proposer import apply_confirmed_rules, propose_end_types, runs_from_register

    updated = apply_position_actions(register, ingest.position_actions)
    updated["entries"] = [e for e in updated.get("entries", []) if not e.get("excluded_by_fabricator")]
    runs = runs_from_register(updated)
    proposals = propose_end_types(runs, base_classification, grid=updated.get("grid_mm_from_A_and_1"))
    merged = apply_confirmed_rules(proposals, ingest.rule_confirmations)
    clashes: list[str] = []
    for instance, sides in ingest.end_answers.items():
        for side, item in sides.items():
            existing = merged["ends"].get(instance, {}).get(side)
            if existing is None:
                clashes.append(f"{instance} {side}: no such end in the register; answer not applied")
                continue
            if existing.get("basis") in (BASIS_PRINTED_DETAIL, BASIS_PLAN_FEATURE):
                if existing.get("type") != item["type"]:
                    clashes.append(f"{instance} {side}: printed detail says {existing.get('type')}, "
                                   f"{item['confirmed_by']} answered {item['type']}; printed detail kept")
                continue
            merged["ends"][instance][side] = dict(item)
    merged["clashes"] = clashes
    merged["basis"] = ("Printed details and plan features first, then fabricator answers, then proposals whose rule a named "
                       "person confirmed. Anything else is UNKNOWN and is never deducted.")
    return merged
