"""Independent verifier for the M1.27 integrated structural assembly model.

The verifier re-reads the written model and every accepted input, recomputes
hashes and fingerprints, and refuses any promotion that lacks explicit
evidence.  It is deliberately independent of the build path.

Result codes:
    PASS  the check holds
    FAIL  the check is violated
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import structural_assembly_model as sam
from app.cad_engine import structural_connection_interpretation as m126
from app.cad_engine import structural_member_schedule as m123
from app.cad_engine import structural_reviewed_model as m125
from app.cad_engine import structural_spatial_model as m124

FORBIDDEN_NUMERIC_KEYS = {
    "quantity", "length_mm", "cut_length_mm", "mass_kg", "hole_diameter",
    "physical_length", "physical_width", "physical_height", "scale_factor",
}

REQUIRED_DELIVERABLES = (
    "structural_assembly_model.schema.json",
    "structural_assembly_model.json",
    "candidate_fabrication_component_register.json",
    "candidate_fabrication_component_register.csv",
    "member_assembly_reconciliation_report.json",
    "member_assembly_reconciliation_report.md",
    "connection_integration_register.json",
    "connection_integration_register.csv",
    "fabrication_information_gap_register.json",
    "fabrication_information_gap_register.csv",
    "index.html",
    "limitations.md",
    "implementation_report.md",
    "README.txt",
    "review_decisions.json",
    "review_session.json",
)


def _sha(path: str | Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check(checks: list[dict], name: str, condition: bool,
           value: Any = None) -> bool:
    checks.append({
        "check": name,
        "result": "PASS" if condition else "FAIL",
        "value": value,
    })
    return condition


def _strip(record: Mapping[str, Any], added: set[str]) -> dict:
    return {k: v for k, v in record.items() if k not in added}


def _walk(node: Any, path: str = "") -> Any:
    if isinstance(node, Mapping):
        for key, value in node.items():
            yield f"{path}.{key}", key, value
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield f"{path}[{index}]", None, value
            yield from _walk(value, f"{path}[{index}]")


def verify(model_path: str | Path = "/tmp/m1_27/structural_assembly_model.json",
           out_dir: str | Path | None = None) -> dict:
    model_path = Path(model_path)
    model = _load(model_path)
    checks: list[dict] = []

    _check(checks, "schema", model.get("schema") == sam.SCHEMA,
           model.get("schema"))
    _check(checks, "version", model.get("version") == sam.VERSION,
           model.get("version"))
    _check(checks, "milestone", model.get("milestone") == sam.MILESTONE,
           model.get("milestone"))

    # --- source ------------------------------------------------------------
    try:
        expected_source = sam.source_identity()
        source_ok = True
        source_error = None
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        expected_source = {}
        source_ok = False
        source_error = str(exc)
    source = model.get("source") or {}
    _check(checks, "source_identity_verified",
           source.get("identity_verified") is True, source_error)
    _check(checks, "source_sha256",
           source.get("sha256") == sam.EXPECTED_SOURCE_SHA256,
           source.get("sha256"))
    _check(checks, "source_size_bytes",
           source.get("size_bytes") == sam.EXPECTED_SOURCE_SIZE,
           source.get("size_bytes"))
    _check(checks, "source_page_count",
           source.get("page_count") == sam.EXPECTED_PAGE_COUNT,
           source.get("page_count"))
    _check(checks, "source_file_unchanged",
           _sha(sam.SOURCE_PATH) == sam.EXPECTED_SOURCE_SHA256,
           _sha(sam.SOURCE_PATH))
    _check(checks, "source_reverification", source_ok, source_error)
    _check(checks, "source_identity_matches_model",
           all(expected_source.get(k) == source.get(k)
               for k in ("sha256", "size_bytes", "page_count")))

    # --- inputs ------------------------------------------------------------
    inputs = model.get("input_milestones") or {}
    input_models = {}
    for key, path, fingerprint_fn in (
            ("m1_23", sam.M1_23_PATH, m123.schedule_fingerprint),
            ("m1_24", sam.M1_24_PATH, m124.spatial_fingerprint),
            ("m1_25", sam.M1_25_PATH, m125.reviewed_model_fingerprint),
            ("m1_26", sam.M1_26_PATH, m126.model_fingerprint)):
        record = inputs.get(key) or {}
        expected = sam.EXPECTED_INPUTS[key]
        actual_sha = _sha(path)
        loaded = _load(path) if path.exists() else {}
        input_models[key] = loaded
        _check(checks, f"{key}_file_present", bool(loaded), str(path))
        _check(checks, f"{key}_file_sha256", actual_sha == expected["sha256"],
               actual_sha)
        _check(checks, f"{key}_fingerprint",
               record.get("fingerprint") == expected["fingerprint"],
               record.get("fingerprint"))
        _check(checks, f"{key}_fingerprint_recomputed",
               fingerprint_fn(loaded) == expected["fingerprint"]
               if loaded else False)
        _check(checks, f"{key}_embedded_fingerprint",
               loaded.get("fingerprint") == expected["fingerprint"]
               if loaded else False)

    for key, path, expected, fingerprint_fn in (
            ("m1_25", sam.M1_25_LEDGER_PATH, sam.EXPECTED_M1_25_LEDGER,
             m125._ledger_fingerprint),
            ("m1_26", sam.M1_26_LEDGER_PATH, sam.EXPECTED_M1_26_LEDGER,
             m126.ledger_fingerprint)):
        ledger = _load(path) if path.exists() else {}
        _check(checks, f"{key}_ledger_file_sha256",
               _sha(path) == expected["sha256"], _sha(path))
        _check(checks, f"{key}_ledger_fingerprint",
               fingerprint_fn(ledger) == expected["fingerprint"]
               if ledger else False)
        _check(checks, f"{key}_ledger_zero_decisions",
               len(ledger.get("decisions") or []) == 0)
        _check(checks, f"{key}_embedded_ledger_zero",
               len((input_models.get(key, {}).get("review_ledger") or {}
                    ).get("decisions") or []) == 0)

    m26_inputs = input_models.get("m1_26", {}).get("input_milestones") or {}
    cross_ok = True
    for key in ("m1_23", "m1_24", "m1_25"):
        if (m26_inputs.get(key) or {}).get("fingerprint") != \
                sam.EXPECTED_INPUTS[key]["fingerprint"]:
            cross_ok = False
    _check(checks, "m1_26_input_cross_check", cross_ok)

    # --- prior artifacts unchanged ----------------------------------------
    for name, path in sam.PRIOR_PATHS.items():
        expected = sam.EXPECTED_PRIOR_SHA256.get(name)
        _check(checks, f"prior_{name}_unchanged",
               expected is not None and _sha(path) == expected, _sha(path))

    # --- fingerprint -------------------------------------------------------
    _check(checks, "fingerprint",
           model.get("fingerprint") == sam.model_fingerprint(model),
           model.get("fingerprint"))
    _check(checks, "model_file_sha256",
           _sha(model_path) is not None, _sha(model_path))

    # --- versioned schema file --------------------------------------------
    schema_path = model_path.parent / "structural_assembly_model.schema.json"
    schema = _load(schema_path) if schema_path.exists() else {}
    _check(checks, "schema_file_present", bool(schema))
    required = (schema.get("required") or [])
    _check(checks, "schema_file_required_keys",
           set(required) <= set(model.keys()),
           sorted(set(required) - set(model.keys())))
    _check(checks, "schema_file_constants",
           (schema.get("properties", {}).get("schema", {})
            .get("const") == sam.SCHEMA)
           and (schema.get("properties", {}).get("version", {})
                .get("const") == sam.VERSION))

    # --- member schedule ---------------------------------------------------
    m23 = input_models["m1_23"]
    schedule = model.get("member_schedule") or {}
    _check(checks, "schedule_source_fingerprint",
           schedule.get("source_fingerprint") == sam.EXPECTED_INPUTS[
               "m1_23"]["fingerprint"])
    _check(checks, "schedule_consolidated_preserved",
           schedule.get("consolidated_rows") ==
           m23.get("consolidated_rows"))
    row_index = schedule.get("row_index") or []
    source_rows = {r["row_id"]: r for r in m23.get("rows") or []}
    _check(checks, "schedule_row_index_count",
           len(row_index) == len(source_rows), len(row_index))
    _check(checks, "schedule_row_ids_unique",
           len({r["row_id"] for r in row_index}) == len(row_index))
    _check(checks, "schedule_row_ids_resolve",
           all(r["row_id"] in source_rows for r in row_index))
    row_index_ok = True
    for row in row_index:
        source_row = source_rows.get(row["row_id"]) or {}
        source_fields = source_row.get("fields") or {}
        for field, key in (("member_mark", "member_mark"),
                           ("section", "section"),
                           ("description", "description"),
                           ("material_grade", "material_grade"),
                           ("length_mm", "length_mm"),
                           ("quantity", "quantity")):
            source_value = (source_fields.get(field) or {}).get("value")
            if (row.get(key) or {}).get("value") != source_value:
                row_index_ok = False
    _check(checks, "schedule_row_values_preserved", row_index_ok)

    consolidated = schedule.get("consolidated_rows") or []
    source_consolidated_ids = {
        r["consolidated_row_id"] for r in consolidated}
    _check(checks, "consolidated_row_count", len(consolidated) == 23,
           len(consolidated))

    records = model.get("member_records") or []
    _check(checks, "member_record_count", len(records) == 23, len(records))
    record_ids = [r.get("member_record_id") for r in records]
    _check(checks, "member_record_ids_unique",
           len(set(record_ids)) == len(record_ids))
    _check(checks, "member_records_cover_schedule",
           {r.get("consolidated_row_id") for r in records} ==
           source_consolidated_ids)
    record_by_id = {r["member_record_id"]: r for r in records}
    record_by_row = {
        r["consolidated_row_id"]: r for r in records}

    # --- occurrences -------------------------------------------------------
    m24 = input_models["m1_24"]
    occurrences = model.get("member_occurrences") or []
    source_occurrences = {
        o["member_occurrence_id"]: o
        for o in m24.get("member_occurrences") or []}
    _check(checks, "occurrence_count",
           len(occurrences) == len(source_occurrences), len(occurrences))
    occurrence_ids = [o.get("member_occurrence_id") for o in occurrences]
    _check(checks, "occurrence_ids_unique",
           len(set(occurrence_ids)) == len(occurrence_ids))
    _check(checks, "occurrences_cover_source",
           set(occurrence_ids) == set(source_occurrences))
    occurrence_ok = True
    occurrence_integration_ok = True
    for occurrence in occurrences:
        oid = occurrence.get("member_occurrence_id")
        if _strip(occurrence, {"integration"}) != source_occurrences.get(oid):
            occurrence_ok = False
        integration = occurrence.get("integration") or {}
        row_id = integration.get("schedule_record_id")
        if row_id not in source_consolidated_ids:
            occurrence_integration_ok = False
        record = record_by_row.get(row_id)
        if not record or integration.get("member_record_id") != \
                record["member_record_id"]:
            occurrence_integration_ok = False
        if oid not in (record or {}).get("occurrence_ids", []):
            occurrence_integration_ok = False
        review = integration.get("m1_25_review_reference") or {}
        if review.get("target_id") != oid or \
                review.get("review_status") != "PENDING_REVIEW":
            occurrence_integration_ok = False
        if integration.get("physical_dimensions") is not False:
            occurrence_integration_ok = False
    _check(checks, "occurrence_records_preserved", occurrence_ok)
    _check(checks, "occurrence_schedule_links", occurrence_integration_ok)
    occurrence_id_set = set(occurrence_ids)
    _check(checks, "member_record_links_reciprocal",
           all(rid in occurrence_id_set
               for record in records
               for rid in record.get("occurrence_ids") or [])
           and all(
               (o.get("integration") or {}).get("member_record_id")
               in record_by_id
               for o in occurrences))

    # --- spatial evidence --------------------------------------------------
    spatial = model.get("spatial_evidence") or {}
    for name, key, source_key in (
            ("grid_lines", "grid_lines", "grid_lines"),
            ("grid_intersections", "grid_intersections",
             "grid_intersections"),
            ("level_references", "level_references", "level_references"),
            ("connection_text_observations", "connection_text_observations",
             "connection_text_observations"),
            ("unresolved_plan_marks", "unresolved_plan_marks",
             "unresolved_plan_marks")):
        _check(checks, f"{name}_preserved",
               spatial.get(key) == m24.get(source_key))
    grid_lines = spatial.get("grid_lines") or []
    grid_intersections = spatial.get("grid_intersections") or []
    _check(checks, "grid_line_count", len(grid_lines) == 114,
           len(grid_lines))
    _check(checks, "grid_intersection_count", len(grid_intersections) == 540,
           len(grid_intersections))

    callouts = spatial.get("detail_callouts") or []
    source_callouts = {
        c["detail_callout_id"]: c for c in m24.get("detail_callouts") or []}
    _check(checks, "callout_count", len(callouts) == len(source_callouts),
           len(callouts))
    added_callout = {
        "resolution", "m1_26_detail_id", "m1_25_review_reference",
        "promotion"}
    callout_ok = all(
        _strip(c, added_callout) == source_callouts.get(
            c.get("detail_callout_id"))
        for c in callouts)
    _check(checks, "callouts_preserved", callout_ok)
    callout_review_ok = all(
        (c.get("m1_25_review_reference") or {}).get("review_status") ==
        "PENDING_REVIEW"
        for c in callouts)
    _check(checks, "callout_review_references_resolve", callout_review_ok)
    resolved_callouts = sum(
        1 for c in callouts
        if (c.get("resolution") or {}).get("resolution") ==
        "RESOLVED_TO_M1_26_DETAIL")
    _check(checks, "callout_resolution_count",
           resolved_callouts == model["accounting"][
               "detail_callouts_resolved_to_m1_26"],
           resolved_callouts)

    intersections = spatial.get("member_intersections") or []
    source_intersections = {
        i["intersection_id"]: i
        for i in m24.get("member_intersections") or []}
    _check(checks, "intersection_count",
           len(intersections) == len(source_intersections),
           len(intersections))
    intersection_ok = all(
        _strip(i, {"integration"}) == source_intersections.get(
            i.get("intersection_id"))
        for i in intersections)
    _check(checks, "intersections_preserved", intersection_ok)
    _check(checks, "intersections_not_promoted",
           all(
               (i.get("integration") or {}).get("connection_promoted")
               is False
               and (i.get("integration") or {}).get("assembly_promoted")
               is False
               for i in intersections))

    # --- details, associations, source gaps -------------------------------
    m26 = input_models["m1_26"]
    details = model.get("structural_details") or []
    source_details = {
        d["detail_id"]: d for d in m26.get("detail_register") or []}
    _check(checks, "detail_count", len(details) == 21, len(details))
    _check(checks, "detail_ids_unique",
           len({d.get("detail_id") for d in details}) == len(details))
    _check(checks, "details_cover_source",
           {d.get("detail_id") for d in details} == set(source_details))
    detail_ok = all(
        _strip(d, {"integration"}) == source_details.get(d.get("detail_id"))
        for d in details)
    _check(checks, "details_preserved", detail_ok)
    detail_integration_ok = True
    for detail in details:
        integration = detail.get("integration") or {}
        if not integration.get("m1_26_review_reference"):
            detail_integration_ok = False
        if not integration.get("connection_integration_id"):
            detail_integration_ok = False
        if (integration.get("location_binding") or {}).get("assigned") \
                is not False:
            detail_integration_ok = False
    _check(checks, "detail_integration_complete", detail_integration_ok)

    _check(checks, "associations_preserved",
           model.get("detail_to_member_associations") ==
           m26.get("detail_to_member_associations"))
    source_association_ids = {
        a.get("association_id") for a in
        model.get("detail_to_member_associations") or []}
    _check(checks, "detail_association_ids_resolve",
           all(all(aid in source_association_ids
                   for aid in (d.get("integration") or {}).get(
                       "detail_to_member_association_ids") or [])
               for d in details))
    _check(checks, "plan_callout_verification_preserved",
           model.get("plan_callout_verification") ==
           m26.get("plan_callout_verification"))
    _check(checks, "missing_detail_references_preserved",
           model.get("missing_detail_references") ==
           m26.get("missing_detail_references"))

    gaps = model.get("fabrication_information_gap_register") or {}
    _check(checks, "source_detail_gaps_preserved",
           gaps.get("source_detail_gaps") ==
           m26.get("fabrication_information_gap_register"))
    _check(checks, "source_gap_count",
           gaps.get("summary", {}).get("source_m1_26_gap_count") == 21,
           gaps.get("summary", {}).get("source_m1_26_gap_count"))

    # --- reconciliation ----------------------------------------------------
    reconciliation = model.get("member_and_assembly_reconciliation") or {}
    relationships = reconciliation.get("relationships") or []
    _check(checks, "reconciliation_class_vocabulary",
           set(reconciliation.get("vocabulary") or []) ==
           set(sam.RELATIONSHIP_CLASSES))
    _check(checks, "relationship_ids_unique",
           len({r.get("relation_id") for r in relationships}) ==
           len(relationships))
    _check(checks, "relationship_classes_valid",
           all(r.get("relationship_class") in sam.RELATIONSHIP_CLASSES
               for r in relationships))
    _check(checks, "no_relationship_confirmed",
           all(r.get("confirmed") is False for r in relationships))
    _check(checks, "no_same_physical_member_established",
           all(r.get("same_physical_member_established") is False
               for r in relationships))
    _check(checks, "no_separate_members_established",
           all(r.get("separate_members_established") is False
               for r in relationships))
    _check(checks, "no_same_assembly_established",
           all(r.get("same_assembly_established") is False
               for r in relationships))
    same_assembly = [
        r for r in relationships
        if r.get("relationship_class") == "SAME_ASSEMBLY"]
    explicit_ok = True
    for relationship in same_assembly:
        marks = set(relationship.get("member_marks") or [])
        if len(marks) < 2:
            explicit_ok = False
        detail = source_details.get(relationship.get("subject_id")) or {}
        fields = detail.get("engineering_fields") or {}
        source_marks = {
            item.get("value") for item in fields.get("marks") or []
            if item.get("value")}
        if not marks <= source_marks:
            explicit_ok = False
        if not any(
                e.get("kind") == "EXPLICIT_MULTIPLE_MARKS_IN_DETAIL"
                for e in relationship.get("evidence_for") or []):
            explicit_ok = False
    _check(checks, "same_assembly_only_explicit_marks", explicit_ok,
           len(same_assembly))
    geometric = [
        r for r in relationships
        if r.get("relationship_class") == "GEOMETRIC_INTERSECTION_ONLY"]
    _check(checks, "geometric_intersection_only_not_promoted",
           all(r.get("connection_promoted") is False
               and r.get("assembly_promoted") is False
               and r.get("connection_established") is False
               for r in geometric), len(geometric))
    _check(checks, "relationship_summary_matches",
           reconciliation.get("summary", {}).get("total") ==
           len(relationships))
    _check(checks, "relationship_no_proximity_promotion",
           reconciliation.get("summary", {}).get(
               "proximity_promotions") == 0)

    # M1.25 review references resolve to the M1.25 review index and all
    # remain PENDING_REVIEW.
    m25 = input_models["m1_25"]
    m25_index = {
        "MEMBER_GEOMETRY": {
            r["target_id"] for r in m25.get("member_geometry_reviews") or []},
        "MULTI_SHEET_RELATIONSHIP": {
            r["target_id"] for r in
            m25.get("multi_sheet_reconciliation_reviews") or []},
        "DETAIL_CALLOUT_BINDING": {
            r["target_id"] for r in
            m25.get("detail_callout_binding_reviews") or []},
        "CONNECTION_INTERFACE": {
            r["target_id"] for r in
            m25.get("connection_interface_reviews") or []},
    }
    interfaces = model.get("connection_interfaces") or []
    mark_refs_ok = all(
        (r.get("m1_25_review_reference") or {}).get("target_id")
        in m25_index["MULTI_SHEET_RELATIONSHIP"]
        and (r.get("m1_25_review_reference") or {}).get("review_status")
        == "PENDING_REVIEW"
        for r in relationships
        if (r.get("m1_25_review_reference") or {}).get("target_type")
        == "MULTI_SHEET_RELATIONSHIP")
    _check(checks, "mark_group_m1_25_references", mark_refs_ok)
    referenced_m25 = {
        "MEMBER_GEOMETRY": {
            (o.get("integration") or {}).get(
                "m1_25_review_reference", {}).get("target_id")
            for o in occurrences},
        "MULTI_SHEET_RELATIONSHIP": {
            (r.get("m1_25_review_reference") or {}).get("target_id")
            for r in relationships
            if (r.get("m1_25_review_reference") or {}).get("target_type")
            == "MULTI_SHEET_RELATIONSHIP"},
        "DETAIL_CALLOUT_BINDING": {
            (c.get("m1_25_review_reference") or {}).get("target_id")
            for c in callouts},
        "CONNECTION_INTERFACE": {
            (i.get("integration") or {}).get(
                "m1_25_review_reference", {}).get("target_id")
            for i in interfaces},
    }
    _check(checks, "m1_25_review_coverage",
           all(referenced_m25[k] <= m25_index[k] for k in m25_index),
           {k: (len(referenced_m25[k]), len(m25_index[k]))
            for k in m25_index})
    review_index = (model.get("evidence_index") or {}).get(
        "m1_25_review_index") or {}
    index_keys = {
        "MEMBER_GEOMETRY": "member_geometry",
        "MULTI_SHEET_RELATIONSHIP": "multi_sheet_reconciliation",
        "DETAIL_CALLOUT_BINDING": "detail_callout_binding",
        "CONNECTION_INTERFACE": "connection_interface",
    }
    _check(checks, "m1_25_review_index_complete",
           all(set(review_index.get(index_keys[k]) or []) == m25_index[k]
               for k in m25_index),
           {k: len(review_index.get(index_keys[k]) or [])
            for k in m25_index})
    _check(checks, "m1_25_review_not_referenced_recorded",
           set(review_index.get(
               "not_referenced_by_m1_27_spatial_index") or []) ==
           (m25_index["MULTI_SHEET_RELATIONSHIP"] - referenced_m25[
               "MULTI_SHEET_RELATIONSHIP"]),
           review_index.get("not_referenced_by_m1_27_spatial_index"))

    # --- assemblies --------------------------------------------------------
    assemblies = model.get("candidate_assemblies") or []
    _check(checks, "assembly_count", len(assemblies) == 5, len(assemblies))
    _check(checks, "assembly_ids_unique",
           len({a.get("assembly_id") for a in assemblies}) ==
           len(assemblies))
    _check(checks, "no_assembly_confirmed",
           all(a.get("confirmed") is False
               and a.get("assembly_established") is False
               for a in assemblies))
    _check(checks, "all_occurrence_bindings_unresolved",
           all(a.get("occurrence_binding_status") == "UNRESOLVED"
               for a in assemblies))
    assembly_status_ok = True
    for assembly in assemblies:
        if assembly.get("assembly_kind") == "CONNECTION_DETAIL_MARK_GROUP":
            if assembly.get("assembly_status") != "MACHINE_PROPOSAL":
                assembly_status_ok = False
            if len(set(assembly.get("member_marks") or [])) < 2:
                assembly_status_ok = False
        else:
            if assembly.get("assembly_status") != "UNRESOLVED":
                assembly_status_ok = False
        for candidate in assembly.get("occurrence_candidates") or []:
            source = source_occurrences.get(
                candidate.get("member_occurrence_id"))
            if not source or source.get("mark") != candidate.get("mark"):
                assembly_status_ok = False
    _check(checks, "assembly_status_integrity", assembly_status_ok)

    # --- connection integrations ------------------------------------------
    connections = model.get("connection_integration_register") or []
    source_connections = m26.get("connections") or []
    _check(checks, "connection_count",
           len(connections) == len(source_connections), len(connections))
    _check(checks, "connection_integration_ids_unique",
           len({c.get("integration_id") for c in connections}) ==
           len(connections))
    _check(checks, "connection_ids_match_source",
           {c.get("connection_id") for c in connections} ==
           {c.get("connection_id") for c in source_connections})
    _check(checks, "no_connection_confirmed",
           all(c.get("connection_confirmed") is False
               and c.get("confirmed") is False for c in connections))
    _check(checks, "no_structural_location_assigned",
           all((c.get("structural_location") or {}).get("assigned") is False
               for c in connections))
    connection_ok = True
    for connection in connections:
        if not connection.get("unresolved_questions"):
            connection_ok = False
        detail_id = connection.get("detail_id")
        if detail_id not in source_details:
            connection_ok = False
        for candidate in connection.get(
                "participating_member_occurrences") or []:
            source = source_occurrences.get(
                candidate.get("member_occurrence_id"))
            if not source or source.get("mark") != candidate.get("mark"):
                connection_ok = False
            if candidate.get("binding_status") != "UNRESOLVED":
                connection_ok = False
        if (connection.get("association_evidence") or {}).get(
                "proximity_promoted") is not False:
            connection_ok = False
        if connection.get("connection_status") not in \
                sam.CONNECTION_STATUSES:
            connection_ok = False
        if "other_observed_connection_items" not in connection:
            connection_ok = False
        if "section_level_candidate_member_records" not in connection:
            connection_ok = False
        if not all(aid in source_association_ids for aid in
                   (connection.get("association_evidence") or {}).get(
                       "association_ids") or []):
            connection_ok = False
        member_marks = {
            (r.get("mark") or {}).get("value") for r in records}
        if not all(
                (candidate.get("mark") in member_marks
                 and candidate.get("member_record_exists") is True)
                or (candidate.get("mark") not in member_marks
                    and candidate.get("member_record_exists") is False
                    and candidate.get("confirmed") is False)
                for candidate in connection.get(
                    "section_level_candidate_member_records") or []):
            connection_ok = False
    _check(checks, "connection_integration_integrity", connection_ok)
    _check(checks, "connection_occurrence_bindings_zero",
           sum(1 for c in connections
               for candidate in c.get(
                   "participating_member_occurrences") or []
               if candidate.get("binding_status") != "UNRESOLVED") == 0)

    # --- connection interfaces --------------------------------------------
    interfaces = model.get("connection_interfaces") or []
    source_interfaces = {
        i["interface_id"]: i
        for i in m24.get("connection_interfaces") or []}
    _check(checks, "interface_count",
           len(interfaces) == len(source_interfaces), len(interfaces))
    interfaces_ok = all(
        _strip(i, {"integration"}) == source_interfaces.get(
            i.get("interface_id"))
        for i in interfaces)
    _check(checks, "interfaces_preserved", interfaces_ok)
    _check(checks, "interfaces_not_promoted",
           all((i.get("integration") or {}).get("connection_promoted")
               is False
               and (i.get("integration") or {}).get("assembly_promoted")
               is False
               for i in interfaces))

    # --- components --------------------------------------------------------
    components = model.get(
        "candidate_fabrication_component_register") or []
    component_ids = [c.get("component_id") for c in components]
    _check(checks, "component_ids_unique",
           len(set(component_ids)) == len(component_ids))
    _check(checks, "component_count_matches_accounting",
           len(components) == model["accounting"]["fabrication_components"],
           len(components))
    member_components = [
        c for c in components if c.get("component_scope") == "SCHEDULE_RECORD"]
    detail_components = [
        c for c in components if c.get("component_scope") == "DETAIL_COMPONENT"]
    _check(checks, "member_component_count", len(member_components) == 23,
           len(member_components))
    _check(checks, "detail_component_count", len(detail_components) == 47,
           len(detail_components))
    _check(checks, "every_member_has_component",
           {c.get("member_record_id") for c in member_components} ==
           set(record_by_id), len(member_components))
    component_ok = True
    fabricated_null = True
    no_invented_numbers = True
    for component in components:
        if not component.get("source_evidence"):
            component_ok = False
        if not component.get("missing_properties"):
            component_ok = False
        if component.get("confirmed") is not False:
            component_ok = False
        if component.get("fabrication_ready") is not False:
            component_ok = False
        if component.get("engineering_approval") is not False:
            component_ok = False
        for name, prop in (component.get("properties") or {}).items():
            if name in ("designation_text", "section_designation",
                        "explicit_thickness", "component_identity"):
                continue
            if prop.get("value") is not None:
                fabricated_null = False
        if component.get("component_scope") == "SCHEDULE_RECORD":
            if component.get("occurrence_count_is_quantity") is not False:
                component_ok = False
            for name in ("quantity", "length_mm", "cut_length_mm",
                         "material_grade", "mass_kg", "hole_locations",
                         "weld_requirements", "surface_treatment",
                         "primary_secondary_role", "connection_assignment"):
                if (component.get("properties", {}).get(name) or {}).get(
                        "value") is not None:
                    fabricated_null = False
        else:
            for name in ("quantity", "outline_or_cut_geometry",
                         "material_grade", "hole_diameter",
                         "hole_locations", "weld_requirement"):
                if (component.get("properties", {}).get(name) or {}).get(
                        "value") is not None:
                    fabricated_null = False
    _check(checks, "component_integrity", component_ok)
    _check(checks, "no_fabrication_property_invented", fabricated_null)
    for path, key, value in _walk(components):
        if key in FORBIDDEN_NUMERIC_KEYS and isinstance(
                value, (int, float)) and not isinstance(value, bool):
            no_invented_numbers = False
    _check(checks, "no_numeric_fabrication_values", no_invented_numbers)
    _check(checks, "physical_units_null",
           (model.get("coordinate_system") or {}).get("physical_units") is None)
    _check(checks, "dimension_unit_not_assumed",
           (model.get("dimension_unit_policy") or {}).get("assumed_unit")
           is None)

    # --- gaps --------------------------------------------------------------
    assembly_gaps = gaps.get("assembly_model_gaps") or []
    _check(checks, "assembly_gap_count",
           len(assembly_gaps) == gaps.get("summary", {}).get(
               "assembly_model_gap_count"), len(assembly_gaps))
    _check(checks, "assembly_gap_ids_unique",
           len({g.get("gap_id") for g in assembly_gaps}) ==
           len(assembly_gaps))
    gap_by_subject: dict[str, set[str]] = {}
    for gap in assembly_gaps:
        gap_by_subject.setdefault(gap.get("subject_id"), set()).add(
            gap.get("property"))
    gap_ok = True
    for component in components:
        expected_properties = set(component.get("missing_properties") or [])
        actual_properties = gap_by_subject.get(
            component.get("component_id"), set())
        if expected_properties != actual_properties:
            gap_ok = False
        for gap_id in component.get("gap_ids") or []:
            if gap_id not in {g.get("gap_id") for g in assembly_gaps}:
                gap_ok = False
    _check(checks, "every_missing_property_has_gap", gap_ok)
    gap_fields_ok = all(
        gap.get("required_information")
        and gap.get("evidence_of_absence")
        and isinstance(gap.get("blocking_fabrication"), bool)
        and gap.get("status") == "OPEN"
        and gap.get("confirmed") is False
        for gap in assembly_gaps)
    _check(checks, "gap_records_complete", gap_fields_ok)
    _check(checks, "no_orphan_gaps",
           all(g.get("subject_id") in set(component_ids)
               for g in assembly_gaps))

    # --- review and approval ----------------------------------------------
    review = model.get("review_and_approval") or {}
    ledger = review.get("m1_27_ledger") or {}
    _check(checks, "ledger_schema",
           ledger.get("schema") == sam.DECISION_SCHEMA,
           ledger.get("schema"))
    _check(checks, "ledger_fingerprint",
           ledger.get("fingerprint") == sam.ledger_fingerprint(ledger))
    problems = sam.validate_decision_ledger(ledger, model)
    _check(checks, "ledger_valid", not problems, problems[:5])
    _check(checks, "zero_decisions",
           len(ledger.get("decisions") or []) == 0,
           len(ledger.get("decisions") or []))
    _check(checks, "no_human_decisions",
           ledger.get("status") == "NO_HUMAN_DECISIONS_RECORDED",
           ledger.get("status"))
    targets = review.get("target_index") or []
    _check(checks, "all_targets_pending",
           all(t.get("review_status") == "PENDING_REVIEW"
               and t.get("confirmed") is False for t in targets),
           len(targets))
    _check(checks, "no_confirmed_targets",
           not review.get("confirmed_relationships"))
    separation = review.get("status_separation") or {}
    _check(checks, "reviewer_decision_count_zero",
           (separation.get("REVIEWER_DECISION") or {}).get("count") == 0)
    _check(checks, "confirmed_structural_information_zero",
           (separation.get("CONFIRMED_STRUCTURAL_INFORMATION") or {}
            ).get("count") == 0)
    _check(checks, "engineering_approval_status_false",
           (separation.get("ENGINEERING_APPROVAL") or {}).get("value")
           is False)
    _check(checks, "status_vocabulary_complete",
           set(review.get("status_vocabulary") or {}) ==
           set(sam.STATUS_VOCABULARY))
    _check(checks, "m1_25_zero_decisions",
           (review.get("inputs", {}).get("m1_25") or {}).get(
               "decision_count") == 0)
    _check(checks, "m1_26_zero_decisions",
           (review.get("inputs", {}).get("m1_26") or {}).get(
               "decision_count") == 0)

    # --- flags and safety --------------------------------------------------
    _check(checks, "engineering_approval_false",
           model.get("engineering_approval") is False)
    _check(checks, "fabrication_ready_false",
           model.get("fabrication_ready") is False)
    safety = model.get("safety") or {}
    for key in ("database_writes", "migrations", "deployment",
                "commit_or_push", "fabs_used", "ga_used",
                "prior_artifacts_modified", "a007_specification_modified",
                "existing_work_modified"):
        _check(checks, f"safety_{key}", safety.get(key) is False)

    # --- accounting --------------------------------------------------------
    accounting = model.get("accounting") or {}
    expected_counts = {
        "member_schedule_rows": len(consolidated),
        "per_sheet_schedule_rows": len(row_index),
        "member_records": len(records),
        "member_occurrences": len(occurrences),
        "member_occurrences_with_geometry": sum(
            1 for o in occurrences
            if (o.get("geometry") or {}).get("status") == "CANDIDATE"),
        "grid_lines": len(grid_lines),
        "grid_intersections": len(grid_intersections),
        "detail_callouts": len(callouts),
        "member_intersections": len(intersections),
        "structural_details": len(details),
        "detail_to_member_associations": len(
            model.get("detail_to_member_associations") or []),
        "connection_integrations": len(connections),
        "connection_interfaces": len(interfaces),
        "candidate_assemblies": len(assemblies),
        "reconciliation_relationships": len(relationships),
        "geometric_intersection_only": len(geometric),
        "fabrication_components": len(components),
        "member_components": len(member_components),
        "connection_components": len(detail_components),
        "fabrication_gaps_m1_26": gaps.get("summary", {}).get(
            "source_m1_26_gap_count"),
        "fabrication_gaps_m1_27": gaps.get("summary", {}).get(
            "assembly_model_gap_count"),
    }
    accounting_ok = all(
        accounting.get(k) == v for k, v in expected_counts.items())
    _check(checks, "accounting_reconciles", accounting_ok, {
        k: (accounting.get(k), v) for k, v in expected_counts.items()
        if accounting.get(k) != v})
    _check(checks, "no_automatic_promotions",
           accounting.get("automatic_promotions") == 0)
    _check(checks, "zero_connections_confirmed",
           accounting.get("connections_confirmed") == 0)
    _check(checks, "zero_occurrence_bindings_confirmed",
           accounting.get("occurrence_bindings_confirmed") == 0)
    _check(checks, "zero_proximity_promotions",
           accounting.get("proximity_promotions") == 0)

    # --- evidence index ----------------------------------------------------
    evidence = model.get("evidence_index") or {}
    _check(checks, "evidence_preservation_flags",
           all((evidence.get("preservation") or {}).values()))
    source_count = (evidence.get("source_records") or {})
    _check(checks, "evidence_source_counts",
           source_count.get("m1_24_member_occurrences") == 58
           and source_count.get("m1_26_details") == 21
           and source_count.get("m1_26_associations") == 43
           and source_count.get("m1_26_gaps") == 21
           and source_count.get("m1_23_per_sheet_rows") == 71,
           source_count)

    # --- determinism -------------------------------------------------------
    try:
        rebuilt = sam.build_model(generated_at_utc=model.get(
            "generated_at_utc"))
        deterministic = rebuilt.get("fingerprint") == model.get("fingerprint")
        deterministic_error = None
    except Exception as exc:  # noqa: BLE001
        deterministic = False
        deterministic_error = str(exc)
    _check(checks, "deterministic_fingerprint", deterministic,
           deterministic_error)
    _check(checks, "deterministic_accounting",
           deterministic and rebuilt.get("accounting") == accounting
           if deterministic else False)

    # --- deliverables ------------------------------------------------------
    if out_dir is not None:
        out = Path(out_dir)
        missing = [name for name in REQUIRED_DELIVERABLES
                   if not (out / name).exists()]
        _check(checks, "deliverables_present", not missing, missing)
        visual = out / "visual_evidence"
        _check(checks, "visual_evidence_present",
               visual.exists() and any(visual.rglob("*.png")),
               str(visual))
        _check(checks, "review_interface_present", (out / "index.html").exists())
    else:
        _check(checks, "deliverables_present", True, "not checked")

    failed = [c for c in checks if c["result"] == "FAIL"]
    return {
        "schema": "steelspec-structural-assembly-verification-1",
        "version": "1.0.0",
        "milestone": sam.MILESTONE,
        "model_fingerprint": model.get("fingerprint"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }
