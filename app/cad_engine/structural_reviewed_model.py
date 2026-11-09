"""M1.25 — reviewer-confirmed structural geometry and detail binding.

WHAT THIS MODULE IS
-------------------
The reviewed layer over M1.24.  M1.24 produced machine observations and
machine-proposed interpretations.  This module keeps those observations
verbatim, applies a versioned HUMAN review ledger on top, and separates:

  1. original machine observations;
  2. machine-proposed interpretations;
  3. human-reviewed corrections;
  4. confirmed relationships;
  5. unresolved relationships.

The distinction is deliberate.  A machine candidate is never promoted because
it looks plausible.  A relationship or connection is CONFIRMED only when the
review ledger contains a reviewer decision with explicit supporting evidence.
An empty ledger means every item remains PENDING_REVIEW; it does not mean every
item was approved.

DECISION LEDGER
---------------
Schema ``steelspec-structural-review-decisions-1``.  Each decision is an event:

    decision_id, target_type, target_id, decision, reviewer, reviewed_at_utc,
    reason, source_evidence, previous_value, approved_value, review_event_id

Decision values: CONFIRM, CORRECT, REJECT, UNRESOLVED, DEFER.

The ledger is the permanent record.  Browser local storage is only a draft.

ORIGINAL OBSERVATIONS ARE NEVER OVERWRITTEN
-------------------------------------------
A reviewed geometry is stored beside the machine geometry, never in place of
it.  The reviewed model retains ``original_machine_observations`` as a deep,
independently hashable copy of the M1.24 sections.

No physical dimension is produced.  Geometry is normalised page coordinates
and pixels; there is no millimetre conversion.

The module imports only the standard library.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "SCHEMA",
    "VERSION",
    "DECISION_SCHEMA",
    "DECISION_VERSION",
    "DECISION_TYPES",
    "DECISION_VALUES",
    "REVIEW_STATUSES",
    "EXPLICIT_CONNECTION_EVIDENCE",
    "EXPLICIT_BINDING_EVIDENCE",
    "empty_review_ledger",
    "normalize_review_ledger",
    "validate_review_ledger",
    "apply_review_ledger",
    "parse_detail_reference",
    "machine_sections",
    "machine_sections_hash",
    "reviewed_model_fingerprint",
    "validate_reviewed_model",
]

SCHEMA = "steelspec-structural-reviewed-model-1"
VERSION = "1.0.0"
DECISION_SCHEMA = "steelspec-structural-review-decisions-1"
DECISION_VERSION = "1.0.0"
DECISION_TYPES = (
    "MEMBER_GEOMETRY",
    "MULTI_SHEET_RELATIONSHIP",
    "DETAIL_CALLOUT_BINDING",
    "CONNECTION_INTERFACE",
)
DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "UNRESOLVED", "DEFER")
REVIEW_STATUSES = (
    "PENDING_REVIEW",
    "CONFIRMED",
    "CORRECTED",
    "REJECTED",
    "UNRESOLVED",
    "DEFERRED",
)
EXPLICIT_CONNECTION_EVIDENCE = (
    "EXPLICIT_MEMBER_TO_MEMBER_RELATIONSHIP",
    "BOLT_OR_WELD_SYMBOL",
    "PLATE_OR_CLEAT_AT_INTERFACE",
    "SECTION_OR_ENLARGED_VIEW_AT_INTERFACE",
    "CONNECTION_DETAIL_REFERENCE_TARGETED",
)
EXPLICIT_BINDING_EVIDENCE = (
    "EXPLICIT_CALLOUT_TARGET_TEXT",
    "LEADER_LINE_TO_MEMBER",
    "TARGETED_DETAIL_REFERENCE",
)

_TARGET_PREFIX = {
    "MEMBER_GEOMETRY": "occurrence",
    "MULTI_SHEET_RELATIONSHIP": "mark",
    "DETAIL_CALLOUT_BINDING": "callout",
    "CONNECTION_INTERFACE": "interface",
}


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _sha_payload(payload: Any) -> str:
    return hashlib.sha256(_canonical(payload)).hexdigest()


def empty_review_ledger(*, session_id: str = "M1.25-UNREVIEWED") -> dict:
    """An explicit no-human-decisions ledger.

    It is deterministic: no build timestamp and no invented reviewer.  This is
    what makes an unreviewed package reproducible.
    """
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "review_session_id": session_id,
        "created_at_utc": None,
        "reviewer": None,
        "status": "NO_HUMAN_DECISIONS_RECORDED",
        "decisions": [],
        "note": (
            "No human reviewer decision has been recorded. Every machine "
            "proposal remains PENDING_REVIEW; no relationship or connection "
            "is confirmed."),
    }
    ledger["fingerprint"] = _ledger_fingerprint(ledger)
    return ledger


def _ledger_fingerprint(ledger: Mapping[str, Any]) -> str:
    body = {key: value for key, value in ledger.items()
            if key != "fingerprint"}
    return _sha_payload(body)


def normalize_review_ledger(ledger: Mapping[str, Any]) -> dict[str, Any]:
    """Return a ledger with a correct content fingerprint.

    A reviewer export may omit the fingerprint; the build adds it. An existing
    fingerprint that does not match the payload is refused.
    """
    normalized = dict(ledger)
    expected = _ledger_fingerprint(normalized)
    current = normalized.get("fingerprint")
    if current is not None and current != expected:
        raise ValueError(
            "review ledger fingerprint does not match its payload")
    normalized["fingerprint"] = expected
    return normalized


def _parse_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _geometry_payload_valid(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    for key in ("p0_normalized", "p1_normalized"):
        points = value.get(key)
        if not isinstance(points, (list, tuple)) or len(points) != 2:
            return False
        for coordinate in points:
            if not isinstance(coordinate, (int, float)):
                return False
            if not 0.0 <= float(coordinate) <= 1.0:
                return False
    return True


def validate_review_ledger(
    ledger: Mapping[str, Any],
    machine_model: Mapping[str, Any],
) -> list[str]:
    """Validate the decision ledger against the machine model."""
    problems: list[str] = []
    if ledger.get("schema") != DECISION_SCHEMA:
        problems.append(f"ledger schema is {ledger.get('schema')!r}")
    if ledger.get("version") != DECISION_VERSION:
        problems.append(f"ledger version is {ledger.get('version')!r}")
    if ledger.get("fingerprint") != _ledger_fingerprint(ledger):
        problems.append("ledger fingerprint does not match the payload")

    occurrences = {
        item.get("member_occurrence_id")
        for item in machine_model.get("member_occurrences", [])}
    marks = {
        item.get("mark")
        for item in machine_model.get("multi_sheet_reconciliation", [])}
    marks.update(item.get("observed_text") for item in machine_model.get(
        "unresolved_plan_marks", []))
    marks.update(machine_model.get("priority_member_coverage", {}).keys())
    callouts = {
        item.get("detail_callout_id")
        for item in machine_model.get("detail_callouts", [])}
    interfaces = {
        item.get("interface_id")
        for item in machine_model.get("connection_interfaces", [])}
    valid_targets = {
        "MEMBER_GEOMETRY": occurrences,
        "MULTI_SHEET_RELATIONSHIP": marks,
        "DETAIL_CALLOUT_BINDING": callouts,
        "CONNECTION_INTERFACE": interfaces,
    }

    decision_ids = set()
    events_by_target: dict[tuple[str, str], list[Mapping[str, Any]]] = (
        defaultdict(list))
    for index, event in enumerate(ledger.get("decisions", [])):
        label = f"decision[{index}]"
        decision_id = event.get("decision_id")
        if not decision_id:
            problems.append(f"{label}: missing decision_id")
        elif decision_id in decision_ids:
            problems.append(f"{label}: duplicate decision_id {decision_id}")
        decision_ids.add(decision_id)
        target_type = event.get("target_type")
        target_id = event.get("target_id")
        if target_type not in DECISION_TYPES:
            problems.append(f"{label}: unknown target_type {target_type!r}")
            continue
        if target_id not in valid_targets[target_type]:
            problems.append(
                f"{label}: target {target_id!r} is not a "
                f"{target_type} in the machine model")
        decision = event.get("decision")
        if decision not in DECISION_VALUES:
            problems.append(f"{label}: unknown decision {decision!r}")
        if not event.get("reviewer"):
            problems.append(f"{label}: missing reviewer")
        if not _parse_timestamp(event.get("reviewed_at_utc")):
            problems.append(f"{label}: missing/invalid reviewed_at_utc")
        if not str(event.get("reason") or "").strip():
            problems.append(f"{label}: missing reason")
        if "previous_value" not in event:
            problems.append(f"{label}: missing previous_value")
        evidence = event.get("source_evidence")
        if not isinstance(evidence, list) or not evidence:
            problems.append(f"{label}: missing source_evidence")
            evidence = []
        approved = event.get("approved_value")
        if decision in ("CONFIRM", "CORRECT"):
            if approved is None:
                problems.append(
                    f"{label}: {decision} requires approved_value")
            if target_type == "MEMBER_GEOMETRY":
                geometry = approved.get("geometry") if isinstance(
                    approved, Mapping) else None
                if not _geometry_payload_valid(geometry):
                    problems.append(
                        f"{label}: approved geometry is not a valid "
                        "normalised segment")
            if decision == "CORRECT" and approved == event.get(
                    "previous_value"):
                problems.append(
                    f"{label}: CORRECT approved_value equals previous_value")
        else:
            if approved is not None:
                problems.append(
                    f"{label}: {decision} must carry a null approved_value")
        kinds = {
            str(item.get("evidence_kind") if isinstance(item, Mapping)
                else item)
            for item in evidence}
        if target_type == "CONNECTION_INTERFACE" \
                and decision in ("CONFIRM", "CORRECT"):
            if not kinds.intersection(EXPLICIT_CONNECTION_EVIDENCE):
                problems.append(
                    f"{label}: connection confirmed without explicit "
                    "connection evidence")
        if target_type == "DETAIL_CALLOUT_BINDING" \
                and decision in ("CONFIRM", "CORRECT"):
            if not kinds.intersection(EXPLICIT_BINDING_EVIDENCE):
                problems.append(
                    f"{label}: callout binding confirmed without explicit "
                    "binding evidence")
        if target_type == "MULTI_SHEET_RELATIONSHIP" \
                and decision in ("CONFIRM", "CORRECT"):
            if "EXPLICIT_GRID_AND_MARK_EVIDENCE" not in kinds:
                problems.append(
                    f"{label}: relationship confirmed without explicit "
                    "grid-and-mark evidence")
        events_by_target[(target_type, target_id)].append(event)

    # Every event for a target must keep the previous event's approved value
    # as its previous_value, so the history is a chain, not a set of
    # independent claims.
    for (target_type, target_id), events in events_by_target.items():
        previous = None
        for event in events:
            if previous is not None:
                if event.get("previous_value") != previous.get(
                        "approved_value"):
                    problems.append(
                        f"{target_type}/{target_id}: previous_value does not "
                        "continue the review chain")
            previous = event
    return problems


def parse_detail_reference(reference: Any) -> dict[str, Any]:
    text = str(reference or "").strip().upper()
    match = re.fullmatch(r"(\d{1,2})\s*[/\\]\s*(S\d{3})", text)
    if not match:
        return {"number": None, "sheet": None, "valid": False,
                "raw": reference}
    return {
        "number": int(match.group(1)),
        "sheet": match.group(2),
        "valid": True,
        "raw": reference,
    }


def machine_sections(machine_model: Mapping[str, Any]) -> dict[str, Any]:
    """The M1.24 sections that the reviewed model must preserve verbatim."""
    keys = (
        "source",
        "m1_23_schedule",
        "coordinate_system",
        "pages",
        "member_occurrences",
        "grid_lines",
        "grid_intersections",
        "detail_callouts",
        "level_references",
        "connection_text_observations",
        "unresolved_plan_marks",
        "member_intersections",
        "connection_interfaces",
        "multi_sheet_reconciliation",
        "priority_members",
        "priority_member_coverage",
        "accounting",
        "unresolved_register",
        "limitations",
        "engineering_approval",
        "fabrication_ready",
        "fingerprint",
    )
    return {key: copy.deepcopy(machine_model[key])
            for key in keys if key in machine_model}


def machine_sections_hash(machine_model: Mapping[str, Any]) -> str:
    return _sha_payload(machine_sections(machine_model))


def _latest_events(
    ledger: Mapping[str, Any],
) -> dict[tuple[str, str], dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for event in ledger.get("decisions", []):
        grouped[(str(event.get("target_type")),
                 str(event.get("target_id")))].append(dict(event))
    result = {}
    for key, events in grouped.items():
        result[key] = {
            "latest": events[-1],
            "history": events,
        }
    return result


def _status_from_decision(decision: str | None) -> str:
    if decision is None:
        return "PENDING_REVIEW"
    return {
        "CONFIRM": "CONFIRMED",
        "CORRECT": "CORRECTED",
        "REJECT": "REJECTED",
        "UNRESOLVED": "UNRESOLVED",
        "DEFER": "DEFERRED",
    }[decision]


def _decision_summary(event: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if event is None:
        return None
    return {
        "decision_id": event.get("decision_id"),
        "decision": event.get("decision"),
        "reviewer": event.get("reviewer"),
        "reviewed_at_utc": event.get("reviewed_at_utc"),
        "reason": event.get("reason"),
        "source_evidence": event.get("source_evidence", []),
        "previous_value": event.get("previous_value"),
        "approved_value": event.get("approved_value"),
        "review_event_id": event.get("review_event_id"),
    }


def _nearby_occurrences(
    machine_model: Mapping[str, Any],
    point: Sequence[float],
    *,
    page: int | None = None,
    radius: float = 0.05,
) -> list[dict[str, Any]]:
    nearby = []
    for occurrence in machine_model.get("member_occurrences", []):
        if page is not None and int(occurrence.get("page")) != int(page):
            continue
        box = occurrence["label"]["bbox_normalized_top_origin"]
        cx = box["x"] + box["w"] / 2
        cy = box["y"] + box["h"] / 2
        distance = math.hypot(cx - point[0], cy - point[1])
        if distance <= radius:
            nearby.append({
                "member_occurrence_id": occurrence["member_occurrence_id"],
                "mark": occurrence["mark"],
                "distance_normalized": round(distance, 6),
                "association_basis": "PROXIMITY_ONLY",
                "explicit_mark_in_callout": False,
            })
    nearby.sort(key=lambda item: item["distance_normalized"])
    return nearby


def _nearest_grid_intersection(
    machine_model: Mapping[str, Any],
    page: int,
    point: Sequence[float],
) -> dict[str, Any] | None:
    candidates = [
        item for item in machine_model.get("grid_intersections", [])
        if int(item.get("page")) == int(page)]
    if not candidates:
        return None
    nearest = min(
        candidates,
        key=lambda item: math.hypot(
            item["point_normalized"][0] - point[0],
            item["point_normalized"][1] - point[1]))
    distance = math.hypot(
        nearest["point_normalized"][0] - point[0],
        nearest["point_normalized"][1] - point[1])
    return {
        "grid_intersection_id": nearest["grid_intersection_id"],
        "point_normalized": nearest["point_normalized"],
        "vertical_label": nearest.get("vertical_label"),
        "horizontal_label": nearest.get("horizontal_label"),
        "distance_normalized": round(distance, 6),
        "association_basis": "NEAREST_GRID_INTERSECTION",
    }


def _review_record(
    target_type: str,
    target_id: str,
    machine_proposal: Mapping[str, Any],
    review: Mapping[str, Any] | None,
    *,
    approved_value: Any = None,
) -> dict[str, Any]:
    latest = review["latest"] if review else None
    decision = latest.get("decision") if latest else None
    status = _status_from_decision(decision)
    return {
        "target_type": target_type,
        "target_id": target_id,
        "machine_proposal": copy.deepcopy(dict(machine_proposal)),
        "review_status": status,
        "review_decision": _decision_summary(latest),
        "review_history": [
            _decision_summary(event) for event in
            (review.get("history", []) if review else [])],
        "reviewed_value": (
            copy.deepcopy(approved_value)
            if decision in ("CONFIRM", "CORRECT") else None),
        "confirmed": status in ("CONFIRMED", "CORRECTED"),
        "original_machine_preserved": True,
    }


def apply_review_ledger(
    machine_model: Mapping[str, Any],
    ledger: Mapping[str, Any],
) -> dict[str, Any]:
    """Apply the human ledger to the M1.24 machine model."""
    problems = validate_review_ledger(ledger, machine_model)
    if problems:
        raise ValueError("invalid review ledger: " + "; ".join(problems))
    reviews = _latest_events(ledger)

    occurrences = []
    for occurrence in machine_model.get("member_occurrences", []):
        target_id = occurrence["member_occurrence_id"]
        review = reviews.get(("MEMBER_GEOMETRY", target_id))
        latest = review["latest"] if review else None
        label_box = occurrence["label"]["bbox_normalized_top_origin"]
        label_point = [
            label_box["x"] + label_box["w"] / 2,
            label_box["y"] + label_box["h"] / 2]
        nearby_details = []
        for callout in machine_model.get("detail_callouts", []):
            if int(callout.get("page")) != int(occurrence["page"]):
                continue
            box = callout["bbox_normalized_top_origin"]
            distance = math.hypot(
                box["x"] + box["w"] / 2 - label_point[0],
                box["y"] + box["h"] / 2 - label_point[1])
            if distance <= 0.06:
                nearby_details.append({
                    "detail_callout_id": callout["detail_callout_id"],
                    "reference": callout.get("reference"),
                    "distance_normalized": round(distance, 6),
                    "association_basis": "PROXIMITY_ONLY",
                })
        nearby_levels = []
        for level in machine_model.get("level_references", []):
            if int(level.get("page")) != int(occurrence["page"]):
                continue
            box = level["bbox_normalized_top_origin"]
            distance = math.hypot(
                box["x"] + box["w"] / 2 - label_point[0],
                box["y"] + box["h"] / 2 - label_point[1])
            if distance <= 0.08:
                nearby_levels.append({
                    "level_reference_id": level["level_reference_id"],
                    "text": level.get("text"),
                    "value_text": level.get("value_text"),
                    "distance_normalized": round(distance, 6),
                    "association_basis": "PROXIMITY_ONLY",
                    "physical_interpretation": "REFERENCE_ONLY",
                })
        proposal = {
            "mark": occurrence["mark"],
            "section": occurrence.get("section"),
            "sheet": occurrence["sheet"],
            "page": occurrence["page"],
            "machine_geometry_status": occurrence["geometry"]["status"],
            "machine_geometry": occurrence["geometry"].get("selected"),
            "machine_alternatives": occurrence["geometry"].get(
                "alternatives", []),
            "grid_reference": occurrence["grid_reference"],
            "confidence": occurrence["confidence"],
            "source_coordinates": {
                "label_bbox_normalized_top_origin": label_box,
                "page": occurrence["page"],
                "sheet": occurrence["sheet"],
                "source_image": occurrence.get("source_image"),
            },
            "review_flags": occurrence["review_flags"],
            "unresolved": occurrence["unresolved"],
            "nearby_detail_callouts": nearby_details,
            "nearby_level_references": nearby_levels,
            "dimension_evidence": {
                "status": "NOT_EXTRACTED_IN_M1_24",
                "nearby_dimensions": [],
                "note": (
                    "No member dimension annotation was part of the M1.24 "
                    "spatial model. No dimension is inferred or transferred."),
            },
        }
        approved_geometry = None
        if latest and latest["decision"] in ("CONFIRM", "CORRECT"):
            approved_geometry = (latest.get("approved_value") or {}).get(
                "geometry")
            if latest["decision"] == "CONFIRM" and approved_geometry is None:
                approved_geometry = occurrence["geometry"].get("selected")
        record = _review_record(
            "MEMBER_GEOMETRY", target_id, proposal, review,
            approved_value=({"geometry": approved_geometry}
                            if approved_geometry else None))
        record["machine_geometry"] = occurrence["geometry"].get("selected")
        record["reviewed_geometry"] = approved_geometry
        record["geometry_changed"] = bool(
            approved_geometry is not None
            and occurrence["geometry"].get("selected") is not None
            and approved_geometry != occurrence["geometry"].get("selected"))
        occurrences.append(record)

    reconciliation = []
    for item in machine_model.get("multi_sheet_reconciliation", []):
        target_id = item["mark"]
        review = reviews.get(("MULTI_SHEET_RELATIONSHIP", target_id))
        possible = [
            "SAME_PHYSICAL_MEMBER_MULTIPLE_VIEWS",
            "SEPARATE_MEMBERS_SHARING_MARK",
            "REPEATED_PLAN_REPRESENTATIONS",
            "UNRESOLVED",
        ]
        proposal = {
            "mark": target_id,
            "occurrence_count": item["occurrence_count"],
            "sheets": item["sheets"],
            "machine_status": item["status"],
            "machine_identity_established": item["identity_established"],
            "possible_relationships": possible,
            "proposed_relationship": "UNRESOLVED",
            "occurrences": item["occurrences"],
            "supporting_evidence": [
                {"kind": "MARK_REPEATED",
                 "sheets": item["sheets"],
                 "occurrence_count": item["occurrence_count"]},
                {"kind": "MACHINE_GRID_COLUMNS",
                 "occurrences": item["occurrences"]},
            ],
            "evidence_against_or_limiting": [
                "A repeated mark does not establish physical identity.",
                "No explicit multi-view link or engineer mapping was read.",
                "The occurrences may be separate members sharing a mark or "
                "repeated plan representations.",
            ],
        }
        approved = None
        if review and review["latest"]["decision"] in ("CONFIRM", "CORRECT"):
            approved = (review["latest"].get("approved_value") or {}).get(
                "relationship_category")
        record = _review_record(
            "MULTI_SHEET_RELATIONSHIP", target_id, proposal, review,
            approved_value=({"relationship_category": approved}
                            if approved else None))
        record["mark"] = target_id
        record["confirmed_relationship_category"] = approved
        record["identity_established"] = (
            record["confirmed"]
            and approved == "SAME_PHYSICAL_MEMBER_MULTIPLE_VIEWS")
        reconciliation.append(record)

    # C2 / C7 are explicit no-occurrence / not-in-M1.23 findings, not marks
    # with a reconciliation row.
    coverage = machine_model.get("priority_member_coverage", {})
    for mark in ("C2",):
        if mark not in {item["target_id"] for item in reconciliation}:
            proposal = {
                "mark": mark,
                "machine_status": coverage.get(mark, {}).get(
                    "status", "NO_PLAN_OCCURRENCE_READ"),
                "section_from_m1_23": coverage.get(mark, {}).get(
                    "section_from_m1_23"),
                "possible_relationships": ["NO_PLAN_OCCURRENCE_READ"],
                "proposed_relationship": "UNRESOLVED",
                "supporting_evidence": [
                    {"kind": "M1_23_SCHEDULE_ROW",
                     "section": coverage.get(mark, {}).get(
                         "section_from_m1_23")}],
                "evidence_against_or_limiting": [
                    "No plan label was read on S100–S105.",
                    "No plan location is asserted.",
                ],
            }
            c2_record = _review_record(
                "MULTI_SHEET_RELATIONSHIP", mark, proposal, None)
            c2_record["mark"] = mark
            reconciliation.append(c2_record)
    for item in machine_model.get("unresolved_plan_marks", []):
        mark = item["observed_text"]
        if mark in {entry["target_id"] for entry in reconciliation}:
            continue
        proposal = {
            "mark": mark,
            "machine_status": item["status"],
            "sheet": item["sheet"],
            "position_normalized": item["position_normalized"],
            "possible_relationships": ["MARK_NOT_IN_M1_23"],
            "proposed_relationship": "UNRESOLVED",
            "supporting_evidence": [
                {"kind": "TARGETED_C_SERIES_PROBE",
                 "observation_id": item.get("provenance", {}).get(
                     "observation_id"),
                 "position_normalized": item.get("position_normalized")}],
            "evidence_against_or_limiting": [
                "The mark is not in the M1.23 schedule vocabulary.",
                "No section or physical identity is assigned.",
            ],
        }
        c_record = _review_record(
            "MULTI_SHEET_RELATIONSHIP", mark, proposal, None)
        c_record["mark"] = mark
        reconciliation.append(c_record)

    detail_bindings = []
    revision_by_sheet = {
        page.get("sheet"): page.get("revision")
        for page in machine_model.get("pages", [])}
    for callout in machine_model.get("detail_callouts", []):
        target_id = callout["detail_callout_id"]
        review = reviews.get(("DETAIL_CALLOUT_BINDING", target_id))
        box = callout["bbox_normalized_top_origin"]
        point = [box["x"] + box["w"] / 2, box["y"] + box["h"] / 2]
        reference = parse_detail_reference(callout.get("reference"))
        explicit_marks = [
            occurrence["mark"]
            for occurrence in machine_model.get("member_occurrences", [])
            if re.search(
                rf"(?<![A-Z0-9]){re.escape(occurrence['mark'])}"
                rf"(?![A-Z0-9])",
                str(callout.get("text", "")).upper())]
        proposal = {
            "callout_reference": callout.get("reference"),
            "detail_number": reference.get("number"),
            "detail_sheet": reference.get("sheet"),
            "detail_reference_valid": reference.get("valid"),
            "source_sheet": callout.get("sheet"),
            "source_revision": revision_by_sheet.get(callout.get("sheet")),
            "source_page": callout.get("page"),
            "source_coordinates": {
                "bbox_normalized_top_origin": box,
                "center_normalized": point,
            },
            "nearest_grid_intersection": _nearest_grid_intersection(
                machine_model, callout.get("page"), point),
            "nearby_member_occurrences": _nearby_occurrences(
                machine_model, point, page=callout.get("page")),
            "candidate_member_marks_explicitly_supported": explicit_marks,
            "supporting_visual_evidence": [
                {"kind": "OCR_CALLOUT_TEXT", "text": callout.get("text"),
                 "provenance": callout.get("provenance")},
                {"kind": "CALLOUT_POSITION",
                 "bbox_normalized_top_origin": box},
            ],
            "evidence_against_or_limiting": [
                "No member mark appears in the callout text."
                if not explicit_marks else
                "The callout text contains a member mark.",
                "Nearby member labels are proximity evidence only; no leader "
                "line or explicit member-to-member statement was read.",
                "The referenced detail sheet's contents were not interpreted "
                "in this milestone.",
            ],
            "binding_target": None,
            "binding_status": "UNRESOLVED",
            "proposed_binding": None,
        }
        approved = None
        if review and review["latest"]["decision"] in ("CONFIRM", "CORRECT"):
            approved = review["latest"].get("approved_value")
        record = _review_record(
            "DETAIL_CALLOUT_BINDING", target_id, proposal, review,
            approved_value=approved)
        detail_bindings.append(record)

    connection_reviews = []
    for interface in machine_model.get("connection_interfaces", []):
        target_id = interface["interface_id"]
        review = reviews.get(("CONNECTION_INTERFACE", target_id))
        proposal = {
            "member_occurrence_ids": interface[
                "member_occurrence_ids"],
            "member_marks": interface["member_marks"],
            "sheet": interface["sheet"],
            "page": interface["page"],
            "location_normalized": interface["location_normalized"],
            "machine_status": interface["status"],
            "machine_connection_established": False,
            "nearby_detail_references": interface.get(
                "detail_references", []),
            "nearby_connection_text": interface.get(
                "explicit_connection_text", []),
            "visible_connection_symbols": interface.get(
                "visible_connection_symbols", []),
            "visible_geometry": "TWO_MEASURED_MEMBER_LINES_CROSS",
            "machine_confidence": interface.get("confidence"),
            "explicit_member_to_member_relationship": False,
            "explicit_connection_evidence": [],
            "evidence_against_or_limiting": [
                "The machine record is a geometric line crossing only.",
                "Nearby detail references are proximity evidence only.",
                "No explicit member-to-member connection statement, bolt/weld "
                "symbol, plate/cleat, or enlarged connection view was read at "
                "this interface.",
            ],
            "missing_information": interface.get(
                "missing_information", []),
            "connection_status": "UNRESOLVED",
            "confirmed_connection": False,
        }
        approved = None
        if review and review["latest"]["decision"] in ("CONFIRM", "CORRECT"):
            approved = review["latest"].get("approved_value")
        record = _review_record(
            "CONNECTION_INTERFACE", target_id, proposal, review,
            approved_value=approved)
        record["confirmed_connection"] = bool(
            record["confirmed"] and approved and approved.get(
                "connection_established"))
        connection_reviews.append(record)

    confirmed = [
        record for record in
        occurrences + reconciliation + detail_bindings + connection_reviews
        if record["confirmed"]]
    unresolved = [
        record for record in
        occurrences + reconciliation + detail_bindings + connection_reviews
        if not record["confirmed"]]

    decision_count = len(ledger.get("decisions", []))
    reviewers = sorted({
        str(event.get("reviewer")) for event in ledger.get("decisions", [])
        if event.get("reviewer")})
    timestamps = sorted(
        str(event.get("reviewed_at_utc"))
        for event in ledger.get("decisions", [])
        if event.get("reviewed_at_utc"))
    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "source": copy.deepcopy(machine_model.get("source", {})),
        "input_machine_model": {
            "schema": machine_model.get("schema"),
            "version": machine_model.get("version"),
            "fingerprint": machine_model.get("fingerprint"),
            "machine_sections_hash": machine_sections_hash(machine_model),
            "source_sha256": machine_model.get("source", {}).get("sha256"),
        },
        "review_ledger": {
            "schema": ledger.get("schema"),
            "version": ledger.get("version"),
            "review_session_id": ledger.get("review_session_id"),
            "status": ledger.get("status"),
            "decision_count": decision_count,
            "reviewers": reviewers,
            "first_reviewed_at_utc": timestamps[0] if timestamps else None,
            "last_reviewed_at_utc": timestamps[-1] if timestamps else None,
            "fingerprint": ledger.get("fingerprint"),
        },
        "original_machine_observations": machine_sections(machine_model),
        "machine_proposed_interpretations": {
            "member_geometry": [
                {
                    "member_occurrence_id": item["member_occurrence_id"],
                    "mark": item["mark"],
                    "sheet": item["sheet"],
                    "machine_geometry_status": item["geometry"]["status"],
                    "machine_geometry": item["geometry"].get("selected"),
                    "grid_reference": item["grid_reference"],
                    "confidence": item["confidence"],
                }
                for item in machine_model.get("member_occurrences", [])
            ],
            "multi_sheet_reconciliation": copy.deepcopy(
                machine_model.get("multi_sheet_reconciliation", [])),
            "detail_callouts": copy.deepcopy(
                machine_model.get("detail_callouts", [])),
            "connection_interfaces": copy.deepcopy(
                machine_model.get("connection_interfaces", [])),
        },
        "member_geometry_reviews": occurrences,
        "multi_sheet_reconciliation_reviews": reconciliation,
        "detail_callout_binding_reviews": detail_bindings,
        "connection_interface_reviews": connection_reviews,
        "human_reviewed_corrections": [
            event for event in ledger.get("decisions", [])
            if event.get("decision") in ("CORRECT", "CONFIRM")],
        "confirmed_relationships": copy.deepcopy(confirmed),
        "unresolved_relationships": copy.deepcopy(unresolved),
        "accounting": {
            "member_occurrence_count": len(occurrences),
            "geometry_confirmed": sum(
                1 for item in occurrences
                if item["review_status"] == "CONFIRMED"),
            "geometry_corrected": sum(
                1 for item in occurrences
                if item["review_status"] == "CORRECTED"),
            "geometry_rejected": sum(
                1 for item in occurrences
                if item["review_status"] == "REJECTED"),
            "geometry_pending": sum(
                1 for item in occurrences
                if item["review_status"] == "PENDING_REVIEW"),
            "reconciliation_reviews": len(reconciliation),
            "reconciliation_confirmed": sum(
                1 for item in reconciliation if item["confirmed"]),
            "detail_callout_reviews": len(detail_bindings),
            "detail_bindings_confirmed": sum(
                1 for item in detail_bindings if item["confirmed"]),
            "connection_interface_reviews": len(connection_reviews),
            "connections_confirmed": sum(
                1 for item in connection_reviews
                if item.get("confirmed_connection")),
            "confirmed_relationships": len(confirmed),
            "unresolved_relationships": len(unresolved),
            "decision_count": decision_count,
            "reviewers": reviewers,
            "automatic_promotions": 0,
        },
        "review_status": (
            "HUMAN_DECISIONS_RECORDED" if decision_count
            else "NO_HUMAN_DECISIONS_RECORDED"),
        "engineering_approval": False,
        "fabrication_ready": False,
        "limitations": [
            "The reviewed layer starts from the M1.24 machine model; it does "
            "not re-measure the drawing.",
            "An empty decision ledger means every proposal is PENDING_REVIEW, "
            "not approved.",
            "A reviewer correction is stored beside the original machine "
            "geometry; the original is never overwritten.",
            "No connection is confirmed without explicit connection evidence.",
            "No physical dimension, fabrication geometry, bolt size, hole "
            "size, weld size or plate thickness is produced.",
            "This is a reviewed structural interpretation, not an "
            "engineering-approved fabrication model.",
        ],
    }
    model["fingerprint"] = reviewed_model_fingerprint(model)
    return model


def reviewed_model_fingerprint(model: Mapping[str, Any]) -> str:
    body = {key: value for key, value in model.items()
            if key != "fingerprint"}
    return _sha_payload(body)


def validate_reviewed_model(
    model: Mapping[str, Any],
    machine_model: Mapping[str, Any],
) -> list[str]:
    problems: list[str] = []
    if model.get("schema") != SCHEMA:
        problems.append(f"schema is {model.get('schema')!r}")
    if model.get("version") != VERSION:
        problems.append(f"version is {model.get('version')!r}")
    if model.get("fingerprint") != reviewed_model_fingerprint(model):
        problems.append("fingerprint does not match the payload")
    expected_hash = machine_sections_hash(machine_model)
    actual_hash = model.get("input_machine_model", {}).get(
        "machine_sections_hash")
    if expected_hash != actual_hash:
        problems.append("input machine sections hash mismatch")
    original = model.get("original_machine_observations")
    if original != machine_sections(machine_model):
        problems.append(
            "original_machine_observations do not match the M1.24 model")

    for item in model.get("member_geometry_reviews", []):
        if item.get("machine_geometry") != (
                machine_model_member_geometry(machine_model,
                                              item["target_id"])):
            problems.append(
                f"{item['target_id']}: machine geometry was overwritten")
        if item.get("reviewed_geometry") is not None:
            if not _geometry_payload_valid(item["reviewed_geometry"]):
                problems.append(
                    f"{item['target_id']}: reviewed geometry invalid")
        if item.get("review_status") not in REVIEW_STATUSES:
            problems.append(
                f"{item['target_id']}: unknown review status")

    for item in model.get("connection_interface_reviews", []):
        if item.get("confirmed_connection"):
            evidence = item.get("review_decision") or {}
            kinds = {
                str(entry.get("evidence_kind")
                    if isinstance(entry, Mapping) else entry)
                for entry in evidence.get("source_evidence", [])}
            if not kinds.intersection(EXPLICIT_CONNECTION_EVIDENCE):
                problems.append(
                    f"{item['target_id']}: confirmed connection lacks "
                    "explicit evidence")
    if model.get("accounting", {}).get("automatic_promotions") != 0:
        problems.append("automatic_promotions is not zero")
    return problems


def machine_model_member_geometry(
    machine_model: Mapping[str, Any],
    occurrence_id: str,
) -> Any:
    for occurrence in machine_model.get("member_occurrences", []):
        if occurrence.get("member_occurrence_id") == occurrence_id:
            return occurrence.get("geometry", {}).get("selected")
    return None
