"""N1.1A — shadow-mode runner for the evidence promotion guard.

Reads the existing A006 package registers, reconstructs EvidenceClaims through
the new adapter, evaluates them with the pure guard, and writes a separate
shadow register/summary outside the repository.

It does NOT change M39, M40, M35/M36/M37, M23, package readiness, releases or
database state.  It does not regenerate any package.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.cad_engine.evidence_promotion import (  # noqa: E402
    CANDIDATE,
    PROMOTED_STATUSES,
    PromotionContext,
    canonical_field,
    evaluate_claim,
)
from app.cad_engine.m39_evidence_claim_adapter import (  # noqa: E402
    build_all_claims,
    build_source_index,
)

M40 = REPO / "artifacts" / "a006-m40-production-package" / "registers"
M38_RECOVERY = REPO / "artifacts" / "a006-m38-recovery"
M34_SCHEDULES = REPO / "artifacts" / "a006-m34-production-package" / "schedules"

DEFAULT_OUT = Path("/Users/chad/Documents/steelspec-reports/n11a-2026-11-07")


def _read(path: Path):
    return json.load(open(path))


def _value_key(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):g}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(sorted(_value_key(item) for item in value)) + "]"
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value).strip().lower()


def _add_conflict(
    conflicts: dict[tuple[str, str], list[str]],
    entity_id: str, field: str, conflict_id: str,
) -> None:
    key = (entity_id, canonical_field(
        field, "CONNECTION" if entity_id.startswith("SS-CX") else "PART"))
    if conflict_id and conflict_id not in conflicts.setdefault(key, []):
        conflicts[key].append(conflict_id)


def _build_conflicts(
    m23, m35_connections, m35_components, m36_connections,
    m36_components, m36_detail, m39,
) -> dict[tuple[str, str], tuple[str, ...]]:
    conflicts: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in (m23.get("recovered_fields") or ()) + (
            m23.get("remaining_fields") or ()):
        eid = str(row.get("entity_id") or "")
        field = str(row.get("field") or "")
        if str(row.get("status") or "").upper() == "CONFLICTED":
            _add_conflict(conflicts, eid, field, f"M23-STATUS-{eid}-{field}")
        if field == "bolt_group" and isinstance(row.get("value"), list):
            for group in row["value"]:
                if isinstance(group, dict) and str(
                        group.get("classification") or "").upper() == "CONFLICTED":
                    _add_conflict(conflicts, eid, "bolt_group",
                                  f"M23-BOLT-GROUP-{eid}")
    for connection in m35_connections.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        for field in connection.get("conflicted_fields") or ():
            _add_conflict(conflicts, cid, str(field), f"M35-{cid}-{field}")
        for group in connection.get("fastener_groups") or ():
            if str(group.get("grade_status") or "").upper() == "CONFLICTED":
                _add_conflict(conflicts, cid, "bolt_grade",
                              f"M35-{cid}-BOLT-GRADE")
            hd = group.get("hole_diameter_field") or {}
            if str(hd.get("status") or "").upper() == "CONFLICTED":
                _add_conflict(conflicts, cid, "hole_diameter",
                              f"M35-{cid}-HOLE-DIAMETER")
    for component in m35_components.get("components") or ():
        pid = str(component.get("component_id") or "")
        for field in component.get("conflicted_fields") or ():
            _add_conflict(conflicts, pid, str(field), f"M35-{pid}-{field}")
    for connection in m36_connections.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        for conflict in connection.get("conflicts") or ():
            _add_conflict(conflicts, cid, str(conflict.get("field") or ""),
                          str(conflict.get("conflict_id") or "M36-CONFLICT"))
    for component in m36_components.get("components") or ():
        pid = str(component.get("component_id") or "")
        for conflict in component.get("conflicts") or ():
            _add_conflict(conflicts, pid, str(conflict.get("field") or ""),
                          str(conflict.get("conflict_id") or "M36-CONFLICT"))
    for conflict in m36_detail.get("conflicts") or ():
        _add_conflict(conflicts, str(conflict.get("entity_id") or ""),
                      str(conflict.get("field") or ""),
                      str(conflict.get("conflict_id") or "M36-DETAIL-CONFLICT"))
    weld = m36_detail.get("weld_verification") or {}
    if weld.get("conflict_id"):
        _add_conflict(conflicts, "SS-PT-0013", "weld_evidence",
                      str(weld["conflict_id"]))
    for decision in m39.get("decisions") or ():
        for conflict in decision.get("conflicts") or ():
            cid = str(conflict.get("conflict_id") or "")
            if not cid:
                continue
            for affect in decision.get("affects") or ():
                _add_conflict(conflicts, str(affect.get("entity_id") or ""),
                              str(affect.get("field") or ""), cid)
    return {key: tuple(sorted(set(value)))
            for key, value in conflicts.items()}


def _build_context(
    m38_source, m35_connections, m34_plate, m34_connection,
    m37_features, m23, m35_components, m36_connections, m36_components,
    m36_detail, m39,
) -> PromotionContext:
    source_index = build_source_index(m38_source)
    entity_details: dict[str, set[str]] = defaultdict(set)
    part_details: dict[str, set[str]] = defaultdict(set)
    entity_parts: dict[str, set[str]] = defaultdict(set)

    for row in m34_plate:
        pid = str(row.get("part_id") or "")
        detail = row.get("detail_reference")
        if pid and detail:
            part_details[pid].add(str(detail))
            entity_details[pid].add(str(detail))
    for row in m34_connection:
        cid = str(row.get("connection_id") or "")
        detail = row.get("detail_reference")
        if cid and detail:
            entity_details[cid].add(str(detail))
    for connection in m35_connections.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        detail = (connection.get("detail_reference") or {}).get("value")
        if cid and detail:
            entity_details[cid].add(str(detail))
        for pid in connection.get("part_ids") or ():
            entity_parts[cid].add(str(pid))
    for connection in m36_connections.get("connections") or ():
        cid = str(connection.get("connection_id") or "")
        detail = connection.get("detail_reference")
        if cid and detail:
            entity_details[cid].add(str(detail))
        for pid in connection.get("part_ids") or ():
            entity_parts[cid].add(str(pid))
    for component in m36_components.get("components") or ():
        pid = str(component.get("component_id") or "")
        detail = component.get("detail_reference")
        if pid and detail:
            part_details[pid].add(str(detail))
            entity_details[pid].add(str(detail))
    for feature in m37_features.get("bound_features") or ():
        eid = str(feature.get("entity_id") or "")
        detail = feature.get("detail_reference")
        if eid and detail:
            entity_details[eid].add(str(detail))
    # A connection's allowed detail scope also includes its parts' details.
    for cid, pids in entity_parts.items():
        for pid in pids:
            entity_details[cid].update(part_details.get(pid, ()))

    conflicts = _build_conflicts(
        m23, m35_connections, m35_components, m36_connections,
        m36_components, m36_detail, m39)
    return PromotionContext(
        admitted_source_ids=frozenset(source_index),
        entity_details={k: frozenset(v) for k, v in entity_details.items()},
        entity_part_ids={k: frozenset(v) for k, v in entity_parts.items()},
        part_details={k: frozenset(v) for k, v in part_details.items()},
        existing_conflicts=conflicts,
        admitted_source_index=source_index,
        fwar_means_all_round=False,
    )


def _known_unsafe_issues():
    return [
        ("U1", "SS-PT-0007", "bolt_grade", "HD"),
        ("U2", "SS-CX-0010", "bolt_grade", "HD"),
        ("U3", "SS-PT-0011", "bolt_grade", "4.6/S"),
        ("U4", "SS-CX-0015", "bolt_grade", "4.6/S"),
        ("U5", "SS-CX-0017", "bolt_size", "M45"),
        ("U6", "SS-CX-0014", "bolt_size", "M12"),
        ("U7", "SS-PT-0009", "bolt_size", "M12"),
        ("U8", "SS-CX-0006", "bolt_size", "M12"),
        ("U9", "SS-CX-0014", "connection_type", "bolted"),
    ]


def run(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    m38_decisions = _read(M38_RECOVERY / "m38-engineering-decision-register.json")
    m38_queries = _read(M38_RECOVERY / "m38-query-reassessment-register.json")
    m38_source = _read(M40 / "m38-source-verification-register.json")
    m39 = _read(M40 / "m39-decision-review-register.json")
    m23 = _read(M40 / "evidence-closure-register.json")
    m35_connections = _read(M40 / "connection-geometry-register.json")
    m35_components = _read(M40 / "component-geometry-register.json")
    m36_connections = _read(M40 / "m36-connection-feature-binding-register.json")
    m36_components = _read(M40 / "m36-component-feature-binding-register.json")
    m36_detail = _read(M40 / "m36-detail-verification-register.json")
    m37_features = _read(M40 / "m37-multi-detail-feature-register.json")
    m37_unresolved = _read(M40 / "m37-unresolved-callout-register.json")
    m38_design = _read(M40 / "m38-design-evidence-register.json")
    m34_plate = _read(M34_SCHEDULES / "plate_schedule.json")
    m34_connection = _read(M34_SCHEDULES / "connection_schedule.json")

    context = _build_context(
        m38_source, m35_connections, m34_plate, m34_connection,
        m37_features, m23, m35_components, m36_connections,
        m36_components, m36_detail, m39)
    claims = build_all_claims(
        plate_schedule=m34_plate,
        connection_schedule=m34_connection,
        feature_register=m37_features,
        m38_records=m38_queries.get("records") or (),
        m23_recovered=m23.get("recovered_fields") or (),
        m39_decisions=m39.get("decisions") or (),
        source_register=m38_source,
        m35_connection_register=m35_connections,
        m35_component_register=m35_components,
        m36_connection_register=m36_connections,
        m36_component_register=m36_components,
        m37_unresolved_register=m37_unresolved,
        m38_design_register=m38_design)

    decisions = [evaluate_claim(claim, context) for claim in claims]

    # canonical value index, used to link M39 values to upstream claims
    upstream_by_key: dict[tuple[str, str, str], list] = defaultdict(list)
    for decision in decisions:
        if decision.claim.origin == "M39":
            continue
        key = (
            decision.claim.entity_id,
            decision.claim.canonical_field,
            _value_key(decision.claim.value))
        upstream_by_key[key].append(decision)

    rows = []
    for decision in decisions:
        claim = decision.claim
        key = (claim.entity_id, claim.canonical_field, _value_key(claim.value))
        upstream = upstream_by_key.get(key, [])
        if claim.origin == "M39":
            if any(item.status in PROMOTED_STATUSES for item in upstream):
                value_retention = "RETAINED_VIA_UPSTREAM"
            elif any(item.status == CANDIDATE for item in upstream):
                value_retention = "DOWNGRADED_TO_CANDIDATE"
            elif upstream:
                value_retention = "BLOCKED_UPSTREAM"
            else:
                value_retention = "BLOCKED_NO_UPSTREAM"
        else:
            value_retention = "SUPPORTS_M39_VALUE" if any(
                item.claim.origin == "M39" for item in decisions
                if (item.claim.entity_id, item.claim.canonical_field,
                    _value_key(item.claim.value)) == key) else "NOT_APPLICABLE"
        rows.append({
            "claim_id": claim.resolved_claim_id,
            "origin": claim.origin,
            "entity_type": claim.entity_type,
            "entity_id": claim.entity_id,
            "raw_field": claim.field,
            "canonical_field": claim.canonical_field,
            "field_class": claim.field_class,
            "value": claim.value,
            "source_status": claim.source_status,
            "authority": claim.authority,
            "unit": claim.unit,
            "source": claim.source.as_dict() if claim.source else None,
            "source_page": (
                claim.source.page_number if claim.source else None),
            "source_detail": (
                claim.source.detail_reference if claim.source else None),
            "source_bbox": (
                list(claim.source.bbox) if claim.source and claim.source.bbox
                else None),
            "source_sha256": (
                claim.source.sha256 if claim.source else None),
            "supporting_text": claim.supporting_text,
            "method": claim.method,
            "detail_scope": claim.detail_scope,
            "part_id": claim.part_id,
            "entity_association": claim.entity_association,
            "source_verification_status": claim.source_verification_status,
            "calculation": claim.calculation,
            "calculation_method": claim.calculation_method,
            "calculation_inputs": list(claim.calculation_inputs),
            "input_claim_ids": list(claim.input_claim_ids),
            "notes": claim.notes,
            "decision": decision.status,
            "reasons": list(decision.reasons),
            "conflict_ids": list(decision.conflict_ids),
            "m39_claim_retention": decision.m39_retention,
            "m39_value_match": claim.origin == "M39",
            "m39_value_retention": value_retention,
            "missing_supporting_text": claim.supporting_text is None
            and claim.authority != "FABRICATOR_INTERPRETATION",
            "missing_source_location": decision.status
            == "BLOCKED_SOURCE_LOCATION",
            "missing_sha": bool(
                claim.source is not None and not claim.source.sha256),
        })
    rows.sort(key=lambda row: (
        row["origin"], row["entity_id"], row["canonical_field"],
        _value_key(row["value"]), row["claim_id"]))

    register = {
        "schema": "steelspec-n11a-promotion-shadow-1",
        "milestone": "N1.1B",
        "generated_on": "2026-11-08",
        "mode": "SHADOW_ONLY_NOT_ENFORCED",
        "statement": (
            "Every reconstructed claim is evaluated by the pure promotion guard. "
            "M39's existing established_values output is unchanged."),
        "records": rows,
    }
    register_path = out_dir / "shadow-register.json"
    register_path.write_text(
        json.dumps(register, indent=1, sort_keys=True) + "\n")
    sha = hashlib.sha256(register_path.read_bytes()).hexdigest()

    decision_counts = Counter(row["decision"] for row in rows)
    origin_counts = Counter(row["origin"] for row in rows)
    verification_counts = Counter(
        row.get("source_verification_status") for row in rows
        if row.get("source_verification_status"))
    m37_coverage = Counter()
    for detail in m37_features.get("details") or ():
        for coverage in detail.get("coverage") or ():
            m37_coverage[str(coverage.get("binding_status"))] += 1
    canonical = {
        (row["entity_id"], row["canonical_field"], _value_key(row["value"]))
        for row in rows}
    aliases = Counter(
        f"{row['raw_field']}->{row['canonical_field']}" for row in rows
        if row["raw_field"] != row["canonical_field"])

    promoted_rows = [
        row for row in rows if row["decision"] in PROMOTED_STATUSES]
    promoted_groups = sorted({
        (row["entity_id"], row["canonical_field"], _value_key(row["value"]))
        for row in promoted_rows})
    promoted_design_groups = [
        group for group in promoted_groups if group[1] != "dimension_label"]
    promoted_without_support = [
        row for row in promoted_rows
        if not row.get("supporting_text") and not row.get("calculation")]
    promoted_by_origin = Counter(row["origin"] for row in promoted_rows)
    established_values = []
    for entity_id, field, value in promoted_groups:
        group_rows = [
            row for row in promoted_rows
            if (row["entity_id"], row["canonical_field"],
                _value_key(row["value"])) == (entity_id, field, value)]
        derived = any(
            row["decision"] == "PROMOTED_DERIVED" for row in group_rows)
        established_values.append({
            "entity_id": entity_id,
            "field": field,
            "value": value,
            "decision": (
                "PROMOTED_DERIVED" if derived else "PROMOTED_FACT"),
            "origins": sorted({row["origin"] for row in group_rows}),
            "supporting_text_present": any(
                row.get("supporting_text") for row in group_rows),
            "calculation_present": any(
                row.get("calculation") for row in group_rows),
        })
    m36_bbox = Counter()
    m36_by_status = Counter()
    for row in rows:
        if row["origin"] not in ("M36_COMPONENT", "M36_CONNECTION"):
            continue
        status = str(row.get("source_verification_status") or "")
        m36_by_status[status] += 1
        bbox = bool((row.get("source") or {}).get("bbox"))
        m36_bbox[f"{status}|bbox={'yes' if bbox else 'no'}"] += 1
    m37_coverage_claim_decisions = Counter(
        (row["source_status"], row["decision"])
        for row in rows if row["origin"] == "M37_COVERAGE")
    m37_unresolved = Counter(
        (row["source_status"], row["decision"])
        for row in rows if row["origin"] == "M37_ASSOCIATION")
    derivation_rows = [
        row for row in rows if row.get("calculation")]
    derivation_complete = [
        row for row in derivation_rows
        if row.get("calculation_inputs") and row.get("input_claim_ids")]
    composite_targets = (
        ("SS-CX-0024", "outline_length_mm", "350"),
        ("SS-CX-0024", "outline_width_mm", "250"),
        ("SS-PT-0014", "outline_length_mm", "350"),
        ("SS-PT-0014", "outline_width_mm", "250"),
        ("SS-PT-0002", "weld_evidence", None),
        ("SS-PT-0009", "weld_evidence", None),
        ("SS-PT-0016", "weld_evidence", None),
        ("SS-CX-0026", "member_association", "[b15]"),
        ("SS-CX-0026", "connected_members", "[b15]"),
    )
    composite_recovery = []
    for entity_id, field, value in composite_targets:
        matches = [
            row for row in rows
            if row["entity_id"] == entity_id
            and row["canonical_field"] == field
            and (value is None or _value_key(row["value"]) == value)]
        composite_recovery.append({
            "entity_id": entity_id,
            "field": field,
            "claims": len(matches),
            "decisions": sorted({row["decision"] for row in matches}),
            "promoted": any(
                row["decision"] in PROMOTED_STATUSES for row in matches),
            "origins": sorted({row["origin"] for row in matches}),
        })

    m39_rows = [row for row in rows if row["origin"] == "M39"]
    m39_retention = Counter(row["m39_value_retention"] for row in m39_rows)
    m39_claim_retention = Counter(row["m39_claim_retention"] for row in m39_rows)
    missing_overlap = 0
    m39_by_decision = {
        str(item.get("decision_id")): item for item in m39.get("decisions") or ()}
    for row in rows:
        if row["origin"] != "M39":
            continue
        decision_id = str(
            (row.get("source") or {}).get("decision_id") or "")
        # The M39 claim's note carries its decision id.
        note = row.get("notes")
        decision = m39_by_decision.get(str(note))
        if decision and f"{row['entity_id']}.{row['raw_field']}" in (
                decision.get("missing_information") or ()):
            missing_overlap += 1

    unsafe = []
    for issue_id, entity_id, field, value in _known_unsafe_issues():
        matches = [
            row for row in rows
            if row["entity_id"] == entity_id
            and row["canonical_field"] == canonical_field(
                field, "CONNECTION" if entity_id.startswith("SS-CX") else "PART")
            and _value_key(row["value"]) == _value_key(value)]
        unsafe.append({
            "issue_id": issue_id,
            "entity_id": entity_id,
            "field": field,
            "value": value,
            "claim_count": len(matches),
            "origins": sorted({row["origin"] for row in matches}),
            "decisions": sorted({row["decision"] for row in matches}),
            "all_nonestablished": bool(matches) and all(
                not row["decision"].startswith("PROMOTED_")
                for row in matches),
            "any_promoted": any(
                row["decision"].startswith("PROMOTED_") for row in matches),
        })

    summary = {
        "schema": "steelspec-n11a-promotion-shadow-summary-1",
        "milestone": "N1.1B",
        "generated_on": "2026-11-08",
        "mode": "SHADOW_ONLY_NOT_ENFORCED",
        "register_sha256": sha,
        "register_path": str(register_path),
        "m38_outcome_records": len(m38_queries.get("records") or ()),
        "m38_decisions": len(m38_decisions.get("decisions") or ()),
        "raw_claims": len(rows),
        "canonical_claims": len(canonical),
        "unique_entity_field_value": len(canonical),
        "alias_groups": dict(sorted(aliases.items())),
        "by_origin": dict(sorted(origin_counts.items())),
        "by_decision": dict(sorted(decision_counts.items())),
        "m36_claims": sum(
            value for key, value in origin_counts.items()
            if key in ("M36_COMPONENT", "M36_CONNECTION")),
        "m36_evidence_classes": dict(sorted(m36_by_status.items())),
        "m36_status_bbox": dict(sorted(m36_bbox.items())),
        "m37_association_claims": origin_counts.get("M37_ASSOCIATION", 0),
        "m37_unresolved_claim_decisions": {
            f"{status}|{decision}": count
            for (status, decision), count in sorted(m37_unresolved.items())},
        "m37_coverage_claims": origin_counts.get("M37_COVERAGE", 0),
        "m37_coverage_claim_decisions": {
            f"{status}|{decision}": count
            for (status, decision), count in sorted(
                m37_coverage_claim_decisions.items())},
        "m37_coverage": dict(sorted(m37_coverage.items())),
        "promoted_canonical_groups": len(promoted_groups),
        "promoted_canonical_groups_excluding_dimension_labels": len(
            promoted_design_groups),
        "promoted_canonical_group_list": [
            {"entity_id": entity_id, "field": field, "value": value}
            for entity_id, field, value in promoted_groups],
        "established_values": established_values,
        "shadow_established_values_count": len(established_values),
        "promoted_by_origin": dict(sorted(promoted_by_origin.items())),
        "promoted_without_text_or_calculation": len(promoted_without_support),
        "derivation_claims": len(derivation_rows),
        "derivation_complete": len(derivation_complete),
        "derivation_claims_without_inputs": len(
            derivation_rows) - len(derivation_complete),
        "composite_recovery": composite_recovery,
        "by_source_verification_status": dict(sorted(
            (str(key), value) for key, value in verification_counts.items())),
        "promoted": sum(decision_counts.get(item, 0) for item in PROMOTED_STATUSES),
        "candidate": decision_counts.get(CANDIDATE, 0),
        "blocked": sum(
            value for key, value in decision_counts.items()
            if key.startswith("BLOCKED_")),
        "conflicts": decision_counts.get("BLOCKED_CONFLICT", 0),
        "m39_established_values": len(m39_rows),
        "m39_established_missing_overlap": missing_overlap,
        "m39_claim_retention": dict(sorted(m39_claim_retention.items())),
        "m39_value_retention": dict(sorted(m39_retention.items())),
        "m39_values": [
            {
                "decision_id": row.get("notes"),
                "entity_id": row["entity_id"],
                "field": row["raw_field"],
                "canonical_field": row["canonical_field"],
                "value": row["value"],
                "claim_decision": row["decision"],
                "reasons": row["reasons"],
                "value_retention": row["m39_value_retention"],
            }
            for row in sorted(
                m39_rows, key=lambda item: (
                    str(item.get("notes")), item["entity_id"],
                    item["canonical_field"]))
        ],
        "known_unsafe_issues": unsafe,
        "missing_supporting_text": sum(
            1 for row in rows if row["missing_supporting_text"]),
        "missing_source_location": sum(
            1 for row in rows if row["missing_source_location"]),
        "missing_sha": sum(1 for row in rows if row["missing_sha"]),
        "statement": (
            "Shadow mode only. M39 established_values, M40, M35/M36/M37, M23, "
            "package readiness and all release gates are unchanged."),
    }
    summary_path = out_dir / "shadow-summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=1, sort_keys=True) + "\n")

    fields = [
        "claim_id", "origin", "entity_type", "entity_id", "raw_field",
        "canonical_field", "value", "source_status", "decision",
        "reasons", "conflict_ids", "m39_value_retention",
        "source_page", "source_detail", "source_bbox", "source_sha256",
        "supporting_text", "method", "detail_scope", "part_id",
        "entity_association", "source_verification_status", "unit",
        "calculation", "calculation_method", "calculation_inputs",
        "input_claim_ids"]
    with open(out_dir / "shadow-register.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (json.dumps(row[key]) if isinstance(row[key], (list, dict))
                      else row[key]) for key in fields})
    with open(out_dir / "shadow-downgrades-blocks.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            if row["decision"] in PROMOTED_STATUSES:
                continue
            writer.writerow({
                key: (json.dumps(row[key]) if isinstance(row[key], (list, dict))
                      else row[key]) for key in fields})
    with open(out_dir / "shadow-known-unsafe.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "issue_id", "entity_id", "field", "value", "claim_count",
            "origins", "decisions", "all_nonestablished", "any_promoted"])
        writer.writeheader()
        for item in unsafe:
            writer.writerow({
                key: (json.dumps(item[key])
                      if isinstance(item[key], (list, dict)) else item[key])
                for key in writer.fieldnames})
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    summary = run(args.out)
    print(json.dumps({
        "register_sha256": summary["register_sha256"],
        "raw_claims": summary["raw_claims"],
        "canonical_claims": summary["canonical_claims"],
        "by_decision": summary["by_decision"],
        "promoted_canonical_groups": summary[
            "promoted_canonical_groups"],
        "promoted_canonical_groups_excluding_dimension_labels": summary[
            "promoted_canonical_groups_excluding_dimension_labels"],
        "m36_evidence_classes": summary["m36_evidence_classes"],
        "m37_coverage_claims": summary["m37_coverage_claims"],
        "m37_coverage_claim_decisions": summary[
            "m37_coverage_claim_decisions"],
        "m39_established_values": summary["m39_established_values"],
        "m39_established_missing_overlap": summary[
            "m39_established_missing_overlap"],
        "m39_value_retention": summary["m39_value_retention"],
        "known_unsafe_all_nonestablished": all(
            item["all_nonestablished"] for item in summary["known_unsafe_issues"]),
        "missing_supporting_text": summary["missing_supporting_text"],
        "missing_source_location": summary["missing_source_location"],
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
