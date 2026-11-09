"""M1.25 — independent verifier for the reviewed structural model.

It does not import the review module.  It re-reads the M1.24 machine model, the
ledger and the reviewed model and checks:

  * source and M1.24 identity;
  * the original machine observations are preserved byte-for-byte in meaning;
  * every decision event is complete and belongs to a real target;
  * every review record keeps its full decision history;
  * reviewer corrections live beside, never inside, the original geometry;
  * detail references parse and resolve to a known detail sheet;
  * multi-sheet relationship references are intact;
  * no connection or relationship is confirmed without explicit evidence;
  * no physical dimension is asserted;
  * prior milestone artifacts are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "EXPECTED_SOURCE_SHA256",
    "EXPECTED_M1_24_FINGERPRINT",
    "EXPECTED_M1_24_SHA256",
    "EXPECTED_M1_22_REGISTER_FINGERPRINT",
    "EXPECTED_M1_23_SCHEDULE_FINGERPRINT",
    "verify_reviewed_model",
    "verify_prior_artifacts",
]

EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
EXPECTED_M1_24_FINGERPRINT = (
    "ef23b3c34fa8dbf2296b18406b3300346f1b878633e02f38922d94d4db638da5")
EXPECTED_M1_24_SHA256 = (
    "43238d720dd4767fb8dbacffb360c7d15a9b940630cc48df7d8e443dec59bf8e")
EXPECTED_M1_22_REGISTER_FINGERPRINT = (
    "24837a5c27f1b30b13e8008aa797847a1e58e8738c66bbde141de53b29f43a40")
EXPECTED_M1_23_SCHEDULE_FINGERPRINT = (
    "7bd96df4e73987663e0d0116ba1fcdcacd1898833e63793803b70e9cb6f0e6e8")
EXPECTED_M1_20_FINGERPRINT = (
    "743c86cc5e05f8031abe0b771c1cdd827457e6fa8743123e0d41fb51edd17742")
EXPECTED_M1_21_FINGERPRINT = (
    "1de50cb15ca4d8d68e924151502ed53b22ba9ce27c4852b9f3ccc46f20ebeee6")
EXPECTED_M1_20_SHA256 = (
    "ab466b61347d5e184686b599d2550efa3f8a4536730e30539035628b02cfa20b")
EXPECTED_M1_21_SHA256 = (
    "f46225e67b2260b4451c13369bffe242aaa7192425264d12dd1006b18ee40e52")
SCHEMA = "steelspec-structural-reviewed-model-1"
VERSION = "1.0.0"
DECISION_SCHEMA = "steelspec-structural-review-decisions-1"
DECISION_TYPES = {
    "MEMBER_GEOMETRY", "MULTI_SHEET_RELATIONSHIP",
    "DETAIL_CALLOUT_BINDING", "CONNECTION_INTERFACE"}
DECISION_VALUES = {"CONFIRM", "CORRECT", "REJECT", "UNRESOLVED", "DEFER"}
REVIEW_STATUSES = {
    "PENDING_REVIEW", "CONFIRMED", "CORRECTED", "REJECTED",
    "UNRESOLVED", "DEFERRED"}
EXPLICIT_CONNECTION_EVIDENCE = {
    "EXPLICIT_MEMBER_TO_MEMBER_RELATIONSHIP", "BOLT_OR_WELD_SYMBOL",
    "PLATE_OR_CLEAT_AT_INTERFACE", "SECTION_OR_ENLARGED_VIEW_AT_INTERFACE",
    "CONNECTION_DETAIL_REFERENCE_TARGETED"}
EXPLICIT_BINDING_EVIDENCE = {
    "EXPLICIT_CALLOUT_TARGET_TEXT", "LEADER_LINE_TO_MEMBER",
    "TARGETED_DETAIL_REFERENCE"}
EXPLICIT_RELATIONSHIP_EVIDENCE = {"EXPLICIT_GRID_AND_MARK_EVIDENCE"}
DETAIL_SHEETS = {"S301", "S302", "S303", "S401", "S402"}
MACHINE_KEYS = (
    "source", "m1_23_schedule", "coordinate_system", "pages",
    "member_occurrences", "grid_lines", "grid_intersections",
    "detail_callouts", "level_references", "connection_text_observations",
    "unresolved_plan_marks", "member_intersections",
    "connection_interfaces", "multi_sheet_reconciliation",
    "priority_members", "priority_member_coverage", "accounting",
    "unresolved_register", "limitations", "engineering_approval",
    "fabrication_ready", "fingerprint",
)


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _fingerprint(payload: Mapping[str, Any]) -> str:
    body = {key: value for key, value in payload.items()
            if key != "fingerprint"}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _check(report: dict, name: str, passed: bool, detail: Any = None) -> None:
    report["checks"][name] = {"passed": bool(passed), "detail": detail}
    if not passed:
        report["passed"] = False


def _timestamp_ok(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        from datetime import datetime
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _geometry_ok(value: Any) -> bool:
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


def _decision_kinds(event: Mapping[str, Any]) -> set[str]:
    return {
        str(item.get("evidence_kind") if isinstance(item, Mapping) else item)
        for item in event.get("source_evidence", [])}


def verify_reviewed_model(
    reviewed: Mapping[str, Any],
    machine_model: Mapping[str, Any],
    ledger: Mapping[str, Any],
    *,
    source_path: str | Path | None = None,
    machine_model_path: str | Path | None = None,
) -> dict[str, Any]:
    report = {
        "schema": "steelspec-structural-reviewed-model-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    _check(report, "schema", reviewed.get("schema") == SCHEMA,
           reviewed.get("schema"))
    _check(report, "version", reviewed.get("version") == VERSION,
           reviewed.get("version"))
    _check(report, "fingerprint",
           reviewed.get("fingerprint") == _fingerprint(reviewed),
           reviewed.get("fingerprint"))
    source = reviewed.get("source", {})
    _check(report, "source_sha256",
           source.get("sha256") == EXPECTED_SOURCE_SHA256, source.get("sha256"))
    if source_path is not None:
        _check(report, "source_file_unchanged",
               _sha(source_path) == EXPECTED_SOURCE_SHA256, None)

    expected_machine = {
        key: machine_model[key] for key in MACHINE_KEYS if key in machine_model}
    _check(report, "m1_24_fingerprint",
           machine_model.get("fingerprint") == EXPECTED_M1_24_FINGERPRINT,
           machine_model.get("fingerprint"))
    _check(report, "m1_24_input_fingerprint",
           reviewed.get("input_machine_model", {}).get("fingerprint")
           == machine_model.get("fingerprint"), None)
    if machine_model_path is not None:
        _check(report, "m1_24_file_unchanged",
               _sha(machine_model_path) == EXPECTED_M1_24_SHA256, None)
    original = reviewed.get("original_machine_observations", {})
    _check(report, "original_machine_observations_preserved",
           _canonical(original) == _canonical(expected_machine),
           None)
    _check(report, "original_machine_hash",
           reviewed.get("input_machine_model", {}).get(
               "machine_sections_hash")
           == hashlib.sha256(
               _canonical(expected_machine).encode("utf-8")).hexdigest(),
           None)

    # Ledger integrity.
    _check(report, "ledger_schema",
           ledger.get("schema") == DECISION_SCHEMA, ledger.get("schema"))
    ledger_fp = hashlib.sha256(
        _canonical({key: value for key, value in ledger.items()
                    if key != "fingerprint"}).encode("utf-8")).hexdigest()
    _check(report, "ledger_fingerprint",
           ledger.get("fingerprint") == ledger_fp, ledger.get("fingerprint"))
    decisions = list(ledger.get("decisions", []))
    ids = [item.get("decision_id") for item in decisions]
    _check(report, "decision_ids_unique",
           len(ids) == len(set(ids)),
           len(ids) - len(set(ids)))
    targets = {
        "MEMBER_GEOMETRY": {
            item["member_occurrence_id"]
            for item in machine_model.get("member_occurrences", [])},
        "MULTI_SHEET_RELATIONSHIP": {
            item["mark"]
            for item in machine_model.get("multi_sheet_reconciliation", [])}
        | {item["observed_text"]
           for item in machine_model.get("unresolved_plan_marks", [])}
        | set(machine_model.get("priority_member_coverage", {})),
        "DETAIL_CALLOUT_BINDING": {
            item["detail_callout_id"]
            for item in machine_model.get("detail_callouts", [])},
        "CONNECTION_INTERFACE": {
            item["interface_id"]
            for item in machine_model.get("connection_interfaces", [])},
    }
    decision_problems = []
    events_by_target = defaultdict(list)
    for event in decisions:
        label = event.get("decision_id")
        ttype = event.get("target_type")
        target = event.get("target_id")
        if ttype not in DECISION_TYPES:
            decision_problems.append(
                {"decision": label, "problem": "unknown target_type"})
            continue
        if target not in targets[ttype]:
            decision_problems.append(
                {"decision": label, "problem": "unknown target"})
        if event.get("decision") not in DECISION_VALUES:
            decision_problems.append(
                {"decision": label, "problem": "unknown decision"})
        if not event.get("reviewer"):
            decision_problems.append(
                {"decision": label, "problem": "missing reviewer"})
        if not _timestamp_ok(event.get("reviewed_at_utc")):
            decision_problems.append(
                {"decision": label, "problem": "missing reviewed_at_utc"})
        if not str(event.get("reason") or "").strip():
            decision_problems.append(
                {"decision": label, "problem": "missing reason"})
        if "previous_value" not in event:
            decision_problems.append(
                {"decision": label, "problem": "missing previous_value"})
        approved = event.get("approved_value")
        if event.get("decision") in ("CONFIRM", "CORRECT"):
            if approved is None:
                decision_problems.append(
                    {"decision": label,
                     "problem": "CONFIRM/CORRECT without approved_value"})
            if ttype == "MEMBER_GEOMETRY":
                geometry = approved.get("geometry") if isinstance(
                    approved, Mapping) else None
                if not _geometry_ok(geometry):
                    decision_problems.append(
                        {"decision": label,
                         "problem": "invalid approved geometry"})
        elif approved is not None:
            decision_problems.append(
                {"decision": label,
                 "problem": "non-confirming decision carries approved value"})
        kinds = _decision_kinds(event)
        if ttype == "CONNECTION_INTERFACE" \
                and event.get("decision") in ("CONFIRM", "CORRECT") \
                and not kinds.intersection(EXPLICIT_CONNECTION_EVIDENCE):
            decision_problems.append(
                {"decision": label,
                 "problem": "connection confirmed without explicit evidence"})
        if ttype == "DETAIL_CALLOUT_BINDING" \
                and event.get("decision") in ("CONFIRM", "CORRECT") \
                and not kinds.intersection(EXPLICIT_BINDING_EVIDENCE):
            decision_problems.append(
                {"decision": label,
                 "problem": "binding confirmed without explicit evidence"})
        if ttype == "MULTI_SHEET_RELATIONSHIP" \
                and event.get("decision") in ("CONFIRM", "CORRECT") \
                and not kinds.intersection(EXPLICIT_RELATIONSHIP_EVIDENCE):
            decision_problems.append(
                {"decision": label,
                 "problem": "relationship confirmed without explicit evidence"})
        events_by_target[(str(ttype), str(target))].append(event)
    _check(report, "decision_events_complete",
           not decision_problems, decision_problems[:10])

    # Review records: history and original preservation.
    record_problems = []
    all_records = []
    for key in ("member_geometry_reviews",
                "multi_sheet_reconciliation_reviews",
                "detail_callout_binding_reviews",
                "connection_interface_reviews"):
        all_records.extend(reviewed.get(key, []))
    seen_targets = set()
    for record in all_records:
        key = (record.get("target_type"), record.get("target_id"))
        if key in seen_targets:
            record_problems.append(
                {"target": key, "problem": "duplicate review record"})
        seen_targets.add(key)
        if record.get("review_status") not in REVIEW_STATUSES:
            record_problems.append(
                {"target": key, "problem": "unknown review status"})
        history = record.get("review_history", [])
        expected = events_by_target.get(key, [])
        if [item.get("decision_id") for item in history] != [
                item.get("decision_id") for item in expected]:
            record_problems.append(
                {"target": key, "problem": "incomplete decision history"})
        if history:
            expected_status = {
                "CONFIRM": "CONFIRMED", "CORRECT": "CORRECTED",
                "REJECT": "REJECTED", "UNRESOLVED": "UNRESOLVED",
                "DEFER": "DEFERRED"}[history[-1]["decision"]]
            if record.get("review_status") != expected_status:
                record_problems.append(
                    {"target": key, "problem": "latest decision not applied"})
        if record.get("target_type") == "MEMBER_GEOMETRY":
            machine_geometry = None
            for occurrence in machine_model.get("member_occurrences", []):
                if occurrence["member_occurrence_id"] == record["target_id"]:
                    machine_geometry = occurrence["geometry"].get("selected")
                    break
            if record.get("machine_geometry") != machine_geometry:
                record_problems.append(
                    {"target": key, "problem": "machine geometry overwritten"})
            reviewed_geometry = record.get("reviewed_geometry")
            if reviewed_geometry is not None \
                    and not _geometry_ok(reviewed_geometry):
                record_problems.append(
                    {"target": key, "problem": "reviewed geometry invalid"})
        if record.get("target_type") == "CONNECTION_INTERFACE" \
                and record.get("confirmed_connection"):
            decision = record.get("review_decision") or {}
            if not _decision_kinds(decision).intersection(
                    EXPLICIT_CONNECTION_EVIDENCE):
                record_problems.append(
                    {"target": key,
                     "problem": "confirmed connection lacks explicit evidence"})
    _check(report, "review_records_and_history",
           not record_problems, record_problems[:10])

    # Detail references resolve.
    detail_problems = []
    for callout in machine_model.get("detail_callouts", []):
        match = re.fullmatch(r"(\d{1,2})\s*[/\\]\s*(S\d{3})",
                             str(callout.get("reference", "")).upper())
        if not match:
            detail_problems.append(
                {"callout": callout.get("detail_callout_id"),
                 "problem": "reference does not parse"})
            continue
        if match.group(2) not in DETAIL_SHEETS:
            detail_problems.append(
                {"callout": callout.get("detail_callout_id"),
                 "problem": f"detail sheet {match.group(2)} is not on the "
                            "structural detail set"})
    _check(report, "detail_references_resolve",
           not detail_problems, detail_problems[:10])

    # Multi-sheet integrity.
    occurrence_ids = {
        item["member_occurrence_id"]
        for item in machine_model.get("member_occurrences", [])}
    relation_problems = []
    for record in reviewed.get("multi_sheet_reconciliation_reviews", []):
        proposal = record.get("machine_proposal", {})
        for occurrence in proposal.get("occurrences", []):
            if occurrence.get("member_occurrence_id") not in occurrence_ids:
                relation_problems.append(
                    {"target": record.get("target_id"),
                     "problem": "unknown occurrence reference"})
    _check(report, "multi_sheet_relationship_integrity",
           not relation_problems, relation_problems[:10])

    # No physical dimensions.
    physical = []
    for key in ("length_mm", "elevation_m", "quantity"):
        if key in reviewed:
            physical.append(key)
    _check(report, "no_physical_dimension_fields", not physical, physical)

    # No automatic promotion.
    accounting = reviewed.get("accounting", {})
    _check(report, "no_automatic_promotions",
           accounting.get("automatic_promotions") == 0,
           accounting.get("automatic_promotions"))
    if not decisions:
        _check(report, "empty_ledger_means_pending",
               reviewed.get("review_status")
               == "NO_HUMAN_DECISIONS_RECORDED"
               and accounting.get("confirmed_relationships") == 0
               and accounting.get("connections_confirmed") == 0
               and accounting.get("geometry_confirmed") == 0
               and accounting.get("geometry_corrected") == 0,
               {"review_status": reviewed.get("review_status"),
                "accounting": accounting})
        _check(report, "all_reviews_pending",
               all(item.get("review_status") == "PENDING_REVIEW"
                   for item in all_records), None)

    report["counts"] = {
        "decision_count": len(decisions),
        "member_geometry_reviews": len(
            reviewed.get("member_geometry_reviews", [])),
        "reconciliation_reviews": len(
            reviewed.get("multi_sheet_reconciliation_reviews", [])),
        "detail_callout_reviews": len(
            reviewed.get("detail_callout_binding_reviews", [])),
        "connection_interface_reviews": len(
            reviewed.get("connection_interface_reviews", [])),
        "confirmed_relationships": len(
            reviewed.get("confirmed_relationships", [])),
        "unresolved_relationships": len(
            reviewed.get("unresolved_relationships", [])),
        "review_status_counts": dict(Counter(
            item.get("review_status") for item in all_records)),
        "connections_confirmed": accounting.get("connections_confirmed", 0),
    }
    return report


def verify_prior_artifacts(
    *,
    m1_20_path: str | Path,
    m1_21_path: str | Path,
    m1_22_register_path: str | Path,
    m1_23_schedule_path: str | Path,
    m1_24_model_path: str | Path,
    structural_source_path: str | Path | None = None,
) -> dict[str, Any]:
    report = {
        "schema": "steelspec-m1-25-prior-artifact-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    m1_20 = json.loads(Path(m1_20_path).read_text(encoding="utf-8"))
    m1_21 = json.loads(Path(m1_21_path).read_text(encoding="utf-8"))
    register = json.loads(
        Path(m1_22_register_path).read_text(encoding="utf-8"))
    m1_23 = json.loads(Path(m1_23_schedule_path).read_text(encoding="utf-8"))
    m1_24 = json.loads(Path(m1_24_model_path).read_text(encoding="utf-8"))
    _check(report, "m1_20_fingerprint",
           m1_20.get("fingerprint") == EXPECTED_M1_20_FINGERPRINT,
           m1_20.get("fingerprint"))
    _check(report, "m1_20_file_sha256",
           _sha(m1_20_path) == EXPECTED_M1_20_SHA256, None)
    _check(report, "m1_21_fingerprint",
           m1_21.get("fingerprint") == EXPECTED_M1_21_FINGERPRINT,
           m1_21.get("fingerprint"))
    _check(report, "m1_21_file_sha256",
           _sha(m1_21_path) == EXPECTED_M1_21_SHA256, None)
    _check(report, "m1_22_register_fingerprint",
           register.get("fingerprint") == EXPECTED_M1_22_REGISTER_FINGERPRINT,
           register.get("fingerprint"))
    _check(report, "m1_23_schedule_fingerprint",
           m1_23.get("fingerprint") == EXPECTED_M1_23_SCHEDULE_FINGERPRINT,
           m1_23.get("fingerprint"))
    _check(report, "m1_24_model_fingerprint",
           m1_24.get("fingerprint") == EXPECTED_M1_24_FINGERPRINT,
           m1_24.get("fingerprint"))
    _check(report, "m1_24_model_file_sha256",
           _sha(m1_24_model_path) == EXPECTED_M1_24_SHA256, None)
    if structural_source_path is not None:
        _check(report, "structural_source_file_unchanged",
               _sha(structural_source_path) == EXPECTED_SOURCE_SHA256, None)
    report["counts"] = {
        "m1_20_fingerprint": m1_20.get("fingerprint"),
        "m1_21_fingerprint": m1_21.get("fingerprint"),
        "m1_22_register_fingerprint": register.get("fingerprint"),
        "m1_23_schedule_fingerprint": m1_23.get("fingerprint"),
        "m1_24_model_fingerprint": m1_24.get("fingerprint"),
    }
    return report
