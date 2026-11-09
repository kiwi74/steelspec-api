"""Independent verifier for the M1.29 Detail 38 evidence closure.

It re-reads the written model and every evidence document, recomputes hashes,
re-checks the M1.28 package and its prior-artifact manifest, and refuses any
promotion of candidate evidence, measurement or reviewer authority.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import detail38_evidence_closure as dec

REQUIRED_DELIVERABLES = (
    "detail38_evidence_closure.schema.json",
    "detail38_evidence_decisions.schema.json",
    "evidence_closure_model.json",
    "field_evidence_register.json",
    "field_evidence_register.csv",
    "traceability_register_m1_29.json",
    "traceability_register_m1_29.csv",
    "fabrication_information_gap_report_m1_29.json",
    "fabrication_information_gap_report_m1_29.csv",
    "readiness_assessment_m1_29.json",
    "readiness_assessment_m1_29.md",
    "before_after_m1_28.json",
    "before_after_m1_28.md",
    "review_decisions.json",
    "review_session.json",
    "index.html",
    "limitations.md",
    "implementation_report.md",
    "README.txt",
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


def _walk(node: Any, path: str = ""):
    if isinstance(node, Mapping):
        for key, value in node.items():
            yield f"{path}.{key}", key, value
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield f"{path}[{index}]", None, value
            yield from _walk(value, f"{path}[{index}]")


def verify(model_path: str | Path =
           "/tmp/m1_29/evidence_closure_model.json",
           out_dir: str | Path | None = None) -> dict:
    model_path = Path(model_path)
    model = _load(model_path)
    checks: list[dict] = []

    _check(checks, "schema", model.get("schema") == dec.SCHEMA,
           model.get("schema"))
    _check(checks, "version", model.get("version") == dec.VERSION,
           model.get("version"))
    _check(checks, "milestone", model.get("milestone") == dec.MILESTONE,
           model.get("milestone"))
    _check(checks, "fingerprint",
           model.get("fingerprint") == dec.model_fingerprint(model),
           model.get("fingerprint"))

    # --- source and accepted inputs ---------------------------------------
    try:
        source = dec.source_identity()
    except Exception as exc:  # noqa: BLE001
        source = {}
        _check(checks, "source_identity", False, str(exc))
    model_source = model.get("source") or {}
    _check(checks, "source_identity_verified",
           model_source.get("identity_verified") is True)
    _check(checks, "source_sha256",
           model_source.get("sha256") == dec.EXPECTED_SOURCE_SHA256,
           model_source.get("sha256"))
    _check(checks, "source_size",
           model_source.get("size_bytes") == dec.EXPECTED_SOURCE_SIZE)
    _check(checks, "source_page_count",
           model_source.get("page_count") == dec.EXPECTED_PAGE_COUNT)
    _check(checks, "source_page_size_a1",
           abs((model_source.get("page_11_12_size_mm") or [0])[0] -
               841.0) < 1.0,
           model_source.get("page_11_12_size_mm"))

    m28 = model.get("input_m1_28") or {}
    _check(checks, "m1_28_file_sha256",
           m28.get("sha256") == dec.EXPECTED_M1_28["sha256"])
    _check(checks, "m1_28_fingerprint",
           m28.get("fingerprint") == dec.EXPECTED_M1_28["fingerprint"])
    _check(checks, "m1_28_pdf_sha256",
           m28.get("pdf_sha256") == dec.EXPECTED_M1_28["pdf_sha256"])
    _check(checks, "m1_28_pdf_exists",
           _sha(dec.M1_28_PDF_PATH) == dec.EXPECTED_M1_28["pdf_sha256"])
    _check(checks, "m1_28_model_sha256",
           _sha(dec.M1_28_MODEL_PATH) == dec.EXPECTED_M1_28["sha256"])
    raw28 = _load(dec.M1_28_MODEL_PATH)
    _check(checks, "m1_28_fingerprint_recomputed",
           dec.cfd.model_fingerprint(raw28) ==
           dec.EXPECTED_M1_28["fingerprint"])
    m27 = model.get("input_m1_27") or {}
    _check(checks, "m1_27_file_sha256",
           m27.get("sha256") == dec.EXPECTED_M1_27["sha256"])
    _check(checks, "m1_27_fingerprint",
           m27.get("fingerprint") == dec.EXPECTED_M1_27["fingerprint"])
    raw27 = _load(dec.M1_27_MODEL_PATH)
    _check(checks, "m1_27_fingerprint_recomputed",
           dec.m127.model_fingerprint(raw27) ==
           dec.EXPECTED_M1_27["fingerprint"])

    # --- M1.28 manifest and prior artifacts -------------------------------
    manifest28 = _load(dec.M1_28_MANIFEST_PATH)
    _check(checks, "m1_28_manifest_sha256",
           _sha(dec.M1_28_MANIFEST_PATH) ==
           dec.EXPECTED_M1_28["manifest_sha256"])
    stale = []
    for item in manifest28.get("outputs") or []:
        path = Path("/tmp/m1_28") / item["path"]
        if not path.exists() or _sha(path) != item["sha256"]:
            stale.append(item["path"])
    _check(checks, "m1_28_outputs_unchanged", not stale, stale[:5])
    repo_stale = []
    for item in manifest28.get("created_repository_files") or []:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        if not path.exists() or _sha(path) != item["sha256"]:
            repo_stale.append(item["path"])
    _check(checks, "m1_28_repository_files_unchanged", not repo_stale,
           repo_stale)
    prior = manifest28.get("prior_artifacts") or []
    _check(checks, "m1_20_m1_27_prior_manifest",
           all(item.get("unchanged") is True for item in prior),
           [item.get("id") for item in prior
            if item.get("unchanged") is not True])
    _check(checks, "m1_28_prior_artifacts_flag",
           manifest28.get("prior_artifacts_unchanged") is True)

    _check(checks, "prohibited_documents_not_used",
           (model.get("input_chain") or {}).get(
               "a007_assy_fabs_ga_used") is False)
    prohibited_hits = []
    for path, key, value in _walk(model):
        if not isinstance(value, str):
            continue
        lowered = value.lower()
        if any(name in lowered for name in ("a007", "assy", "fabs")):
            if "not used" in lowered or "never" in lowered:
                continue
            prohibited_hits.append(path)
    _check(checks, "no_prohibited_source_reference", not prohibited_hits,
           prohibited_hits[:5])

    # --- evidence documents ------------------------------------------------
    docs = model.get("evidence_documents") or {}
    expected_docs = {
        "source": dec.EXPECTED_SOURCE_SHA256,
        "s401": dec.EXPECTED_EVIDENCE_HASHES["s401_page"],
        "s001": dec.EXPECTED_EVIDENCE_HASHES["s001_page"],
        "s101": dec.EXPECTED_EVIDENCE_HASHES["s101_page"],
        "s102": dec.EXPECTED_EVIDENCE_HASHES["s102_page"],
        "d38_crop": dec.EXPECTED_EVIDENCE_HASHES["d38_crop"],
    }
    for key, expected in expected_docs.items():
        record = docs.get(key) or {}
        _check(checks, f"evidence_{key}_sha",
               record.get("sha256") == expected, record.get("sha256"))
    _check(checks, "evidence_documents_present",
           all((docs.get(key) or {}).get("sha256")
               for key in expected_docs))

    # --- field register ----------------------------------------------------
    fields = model.get("field_register") or []
    field_ids = [field.get("field_id") for field in fields]
    _check(checks, "field_count", len(fields) == 15, len(fields))
    _check(checks, "field_ids_unique",
           len(set(field_ids)) == len(field_ids))
    _check(checks, "field_mandatory_coverage",
           {field.get("mandatory_input") for field in fields} ==
           set(dec.MANDATORY_FIELDS))
    _check(checks, "field_statuses_valid",
           all(field.get("status") in dec.FIELD_STATUSES
               for field in fields))
    _check(checks, "field_source_refs",
           all(field.get("source_refs") for field in fields))
    _check(checks, "field_classifications_valid",
           all(field.get("classification") in dec.CLASSIFICATIONS
               for field in fields))
    _check(checks, "field_human_review_flags",
           all(field.get("human_confirmation_required") is True
               for field in fields
               if field.get("status") in (
                   "EVIDENCE_AVAILABLE_REVIEW_REQUIRED",
                   "NOT_APPLICABLE_CANDIDATE_REVIEW_REQUIRED")))
    _check(checks, "no_field_confirmed_without_reviewer",
           all(not field.get("confirmed") for field in fields))
    _check(checks, "no_missing_field_values",
           all(field.get("proposed_value") is None
               for field in fields
               if field.get("status") in ("MISSING", "UNRESOLVED")))
    _check(checks, "no_promoted_hole_positions",
           all(not ((field.get("proposed_value") or {}).get(
               "hole_positions") if isinstance(
                   field.get("proposed_value"), Mapping) else None)
               for field in fields))
    _check(checks, "no_promoted_weld_length",
           all(not ((field.get("proposed_value") or {}).get(
               "weld_length_approved") if isinstance(
                   field.get("proposed_value"), Mapping) else False)
               for field in fields))

    by_id = {field["field_id"]: field for field in fields}
    _check(checks, "member_identity_supported",
           by_id["FIELD-01"]["status"] == "SUPPORTED")
    _check(checks, "component_identity_supported",
           by_id["FIELD-02"]["status"] == "SUPPORTED")
    _check(checks, "material_grade_missing",
           by_id["FIELD-09"]["status"] == "MISSING")
    _check(checks, "member_lengths_missing",
           by_id["FIELD-10"]["status"] == "MISSING")
    _check(checks, "measurement_unresolved",
           by_id["FIELD-11"]["status"] == "UNRESOLVED")
    _check(checks, "scale_unresolved",
           by_id["FIELD-14"]["status"] == "UNRESOLVED")
    _check(checks, "reviewer_confirmation_missing",
           by_id["FIELD-15"]["status"] == "MISSING")

    occurrence = by_id["FIELD-12"].get("proposed_value") or {}
    occurrence_ids = occurrence.get("candidate_occurrence_ids") or []
    source_occurrences = {
        item["member_occurrence_id"]
        for item in raw27.get("member_occurrences") or []}
    _check(checks, "occurrence_candidates_resolve",
           set(occurrence_ids) <= source_occurrences, occurrence_ids)
    _check(checks, "occurrence_primary_resolves",
           occurrence.get("primary_occurrence_id") in source_occurrences)
    _check(checks, "occurrence_not_confirmed",
           occurrence.get("confirmed") is False)
    _check(checks, "occurrence_callout",
           occurrence.get("callout_id") == "S101-DET-02"
           and occurrence.get("callout_read") == "38/S401")
    excluded = occurrence.get("excluded_callout") or {}
    _check(checks, "s102_correction_recorded",
           excluded.get("callout_id") == "S102-DET-11"
           and excluded.get("m1_26_reread") == "30/S401"
           and excluded.get("corrected_detail") == "S401-D30"
           and excluded.get("excluded_from_d38") is True)
    _check(checks, "s102_not_used_for_d38",
           "S102-DET-11" not in (occurrence.get("candidate_occurrence_ids")
                                 or [])
           and occurrence.get("callout_id") == "S101-DET-02")

    bolt = by_id["FIELD-07"].get("proposed_value") or {}
    _check(checks, "bolt_allocation_candidate",
           "250x10" in str(bolt.get("allocation"))
           and bolt.get("end_plate_allocation") is False
           and bolt.get("confirmed") is False)
    weld = by_id["FIELD-08"].get("proposed_value") or {}
    _check(checks, "weld_fwar_definition",
           weld.get("weld_type") == "FILLET WELD ALL ROUND"
           and weld.get("weld_length_approved") is False)
    _check(checks, "weld_general_note_reference",
           any(ref.get("ref_id") == "REF-S001-ABBREV"
               for ref in by_id["FIELD-08"].get("source_refs") or []))

    # --- candidate findings ------------------------------------------------
    findings = model.get("candidate_findings") or []
    finding_ids = [finding.get("finding_id") for finding in findings]
    _check(checks, "finding_count", len(findings) == 9, len(findings))
    _check(checks, "finding_ids_unique",
           len(set(finding_ids)) == len(finding_ids))
    _check(checks, "no_finding_confirmed_without_reviewer",
           all(not finding.get("confirmed") for finding in findings))
    finding_by_id = {finding["finding_id"]: finding for finding in findings}
    _check(checks, "cf01_occurrence_candidate",
           finding_by_id["CF-01"]["status"] == "CANDIDATE_REVIEW_REQUIRED")
    _check(checks, "cf02_bolt_candidate",
           finding_by_id["CF-02"]["status"] == "CANDIDATE_REVIEW_REQUIRED")
    _check(checks, "cf03_weld_candidate",
           finding_by_id["CF-03"]["status"] == "CANDIDATE_REVIEW_REQUIRED")
    _check(checks, "cf04_callout_correction",
           finding_by_id["CF-04"]["status"] ==
           "CORRECTION_SUPPORTED_REVIEW_REQUIRED")
    _check(checks, "cf06_measurement_rejected",
           finding_by_id["CF-06"]["status"] == "REJECTED_NOT_AUTHORIZED")
    _check(checks, "cf08_grade_missing",
           finding_by_id["CF-08"]["status"] == "MISSING")
    _check(checks, "cf09_scale_unresolved",
           finding_by_id["CF-09"]["status"] == "UNRESOLVED")

    # --- measurement study -------------------------------------------------
    study = model.get("measurement_study") or {}
    _check(checks, "measurement_not_authorized",
           study.get("measurement_authorized") is False)
    _check(checks, "measurement_no_promoted_geometry",
           study.get("promoted_geometry") == [])
    _check(checks, "measurement_scale_fits",
           len(study.get("scale_fits") or []) == 2)
    _check(checks, "measurement_best_fit",
           (study.get("best_width_fit") or {}).get("scale") == "1:10",
           study.get("best_width_fit"))
    _check(checks, "measurement_width_error",
           abs(float((study.get("best_width_fit") or {}).get(
               "width_error_pct", 999))) < 1.0,
           (study.get("best_width_fit") or {}).get("width_error_pct"))
    _check(checks, "measurement_height_discrepancy",
           any(abs(float(item.get("height_error_pct", 0))) > 20
               for item in study.get("scale_fits") or []))
    _check(checks, "measurement_scale_conflicts",
           len(study.get("sheet_scale_statements") or []) >= 4)
    _check(checks, "measurement_do_not_scale",
           "DO NOT SCALE" in str(study.get("conclusion")))
    _check(checks, "measurement_page_size_conflict",
           "A1" in str(study.get("page_size_conflict")))
    _check(checks, "measurement_edges_detected",
           len((study.get("detected_edges_px") or {}).get(
               "vertical_runs") or []) == 2
           and len((study.get("detected_edges_px") or {}).get(
               "horizontal_runs") or []) == 2)

    # --- model validator ---------------------------------------------------
    model_problems = dec.validate_evidence_model(model)
    _check(checks, "evidence_model_valid", not model_problems,
           model_problems[:8])

    # --- gate --------------------------------------------------------------
    gate = (model.get("readiness") or {}).get("gate") or {}
    _check(checks, "gate_outcome", gate.get("outcome") == "REFUSED",
           gate.get("outcome"))
    _check(checks, "gate_missing_inputs",
           set(gate.get("missing_or_unresolved_inputs") or []) == {
               "material_grade",
               "member_lengths_and_connection_geometry",
               "quantity_and_fabrication_marks",
               "view_definition_and_engineering_scale",
               "reviewer_confirmation"},
           gate.get("missing_or_unresolved_inputs"))
    _check(checks, "gate_review_required_inputs",
           set(gate.get("review_required_inputs") or []) >= {
               "component_outline_geometry", "bolt_component_association",
               "weld_locations_and_extents", "occurrence_binding"},
           gate.get("review_required_inputs"))
    _check(checks, "gate_supported_inputs",
           set(gate.get("supported_inputs") or []) == {
               "member_identity", "component_identity"},
           gate.get("supported_inputs"))
    _check(checks, "gate_no_engineering_approval",
           gate.get("engineering_approval") is False)
    _check(checks, "gate_no_fabrication_ready",
           gate.get("fabrication_ready") is False)
    _check(checks, "gate_no_fabrication_drawing",
           gate.get("fabrication_drawing_allowed") is False)
    _check(checks, "gate_not_eligible",
           gate.get("eligible_for_engineering_review") is False)

    # --- review ------------------------------------------------------------
    review = model.get("review") or {}
    ledger = review.get("m1_29_ledger") or {}
    _check(checks, "ledger_schema",
           ledger.get("schema") == dec.DECISION_SCHEMA)
    _check(checks, "ledger_fingerprint",
           ledger.get("fingerprint") == dec.ledger_fingerprint(ledger))
    problems = dec.validate_decision_ledger(ledger, model)
    _check(checks, "ledger_valid", not problems, problems[:5])
    _check(checks, "zero_decisions",
           len(ledger.get("decisions") or []) == 0)
    _check(checks, "no_human_decisions",
           ledger.get("status") == "NO_HUMAN_DECISIONS_RECORDED")
    _check(checks, "no_reviewers", not review.get("reviewers"))
    _check(checks, "all_targets_pending",
           all(target.get("review_status") == "PENDING_REVIEW"
               and target.get("confirmed") is False
               for target in review.get("target_index") or []),
           len(review.get("target_index") or []))
    _check(checks, "no_confirmed_evidence",
           review.get("confirmed_evidence_count") == 0)
    _check(checks, "review_engineering_false",
           review.get("engineering_approval") is False
           and review.get("fabrication_ready") is False)
    _check(checks, "upstream_ledgers_zero",
           all((review.get("inputs") or {}).get(key, {}).get(
               "decision_count") == 0
               for key in ("m1_25", "m1_26", "m1_27", "m1_28")))

    # --- before/after ------------------------------------------------------
    before_after = model.get("before_after_m1_28") or {}
    _check(checks, "before_after_rows",
           len(before_after.get("rows") or []) ==
           len(dec.MANDATORY_FIELDS))
    _check(checks, "before_after_m1_28_gate",
           before_after.get("m1_28_gate") == "REFUSED")
    _check(checks, "before_after_m1_29_gate",
           before_after.get("m1_29_gate") == "REFUSED")
    _check(checks, "before_after_no_false_promotion",
           all(not (row.get("m1_28_status") == "MISSING"
                    and row.get("m1_29_status") == "SUPPORTED")
               for row in before_after.get("rows") or []))
    _check(checks, "before_after_candidate_fields",
           {row["mandatory_input"] for row in
            before_after.get("moved_to_candidate_review_required") or []} >= {
                "component_outline_geometry",
                "bolt_component_association",
                "weld_locations_and_extents",
                "occurrence_binding"},
           sorted({row["mandatory_input"] for row in
                   before_after.get(
                       "moved_to_candidate_review_required") or []}))
    _check(checks, "before_after_still_missing",
           {row["mandatory_input"] for row in
            before_after.get("still_missing_or_unresolved") or []} >= {
                "material_grade",
                "member_lengths_and_connection_geometry",
                "quantity_and_fabrication_marks",
                "view_definition_and_engineering_scale",
                "reviewer_confirmation"})

    # --- flags and safety --------------------------------------------------
    _check(checks, "engineering_approval_false",
           model.get("engineering_approval") is False)
    _check(checks, "fabrication_ready_false",
           model.get("fabrication_ready") is False)
    safety = model.get("safety") or {}
    for key in ("database_writes", "migrations", "deployment",
                "commit_or_push", "a007_assy_fabs_ga_used",
                "prior_artifacts_modified", "existing_work_modified"):
        _check(checks, f"safety_{key}", safety.get(key) is False)

    # --- determinism -------------------------------------------------------
    try:
        rebuilt = dec.build_model(generated_at_utc=model.get(
            "generated_at_utc"))
        dec.fill_crop_hashes(rebuilt, model_path.parent)
        deterministic = rebuilt.get("fingerprint") == model.get("fingerprint")
        deterministic_error = None
    except Exception as exc:  # noqa: BLE001
        deterministic = False
        deterministic_error = str(exc)
    _check(checks, "deterministic_model", deterministic,
           deterministic_error)
    try:
        study_again = json.loads(json.dumps(
            dec.measurement_study(), sort_keys=True))
        model_study = json.loads(json.dumps(
            model.get("measurement_study") or {}, sort_keys=True))
        deterministic_study = (
            study_again["measured_px"] == model_study.get("measured_px")
            and study_again["detected_edges_px"] ==
            model_study.get("detected_edges_px"))
    except Exception:  # noqa: BLE001
        deterministic_study = False
    _check(checks, "deterministic_measurement_study", deterministic_study)

    # --- deliverables and evidence crops ----------------------------------
    if out_dir is not None:
        out = Path(out_dir)
        missing = [name for name in REQUIRED_DELIVERABLES
                   if not (out / name).exists()]
        _check(checks, "deliverables_present", not missing, missing)
        for relative, expected in (
                ("visual_evidence/source/S401-D38.png",
                 dec.EXPECTED_EVIDENCE_HASHES["d38_crop"]),
                ("visual_evidence/source/S401_page-12.png",
                 dec.EXPECTED_EVIDENCE_HASHES["s401_page"]),
                ("visual_evidence/source/S001_steelwork_notes.png", None),
                ("visual_evidence/source/S001_abbrev_full.png", None),
                ("visual_evidence/annotated/S101_callout_annotated.png",
                 None),
                ("visual_evidence/annotated/S102_callout_correction.png",
                 None),
                ("visual_evidence/annotated/D38_bolt_endplate_annotated.png",
                 None),
                ("visual_evidence/annotated/measurement_plate_edges.png",
                 None),
                ("visual_evidence/readiness_before_after.svg", None),
                ("visual_evidence/evidence_graph.svg", None)):
            path = out / relative
            ok = path.exists() and (expected is None or
                                    _sha(path) == expected)
            _check(checks, f"visual_{relative.replace('/', '_')}", ok,
                   str(path))
        _check(checks, "review_interface_present",
               (out / "index.html").exists())
        # Every field source crop that names a package-relative path must
        # exist.
        crop_missing = []
        for field in model.get("field_register") or []:
            for ref in field.get("source_refs") or []:
                crop = ref.get("crop")
                if crop and not str(crop).startswith("visual_evidence/"):
                    continue
                if crop and not (out / crop).exists():
                    crop_missing.append(crop)
        _check(checks, "field_source_crops_present", not crop_missing,
               sorted(set(crop_missing))[:5])
        crop_hash_bad = []
        for field in model.get("field_register") or []:
            for ref in field.get("source_refs") or []:
                crop = ref.get("crop")
                expected = ref.get("crop_sha256")
                if crop and str(crop).startswith("visual_evidence/") and \
                        expected and (out / crop).exists():
                    if _sha(out / crop) != expected:
                        crop_hash_bad.append(crop)
        _check(checks, "field_source_crops_hashed", not crop_hash_bad,
               sorted(set(crop_hash_bad))[:5])
    else:
        _check(checks, "deliverables_present", True, "not checked")

    failed = [check for check in checks if check["result"] == "FAIL"]
    return {
        "schema": "steelspec-detail38-evidence-verification-1",
        "version": "1.0.0",
        "milestone": dec.MILESTONE,
        "model_fingerprint": model.get("fingerprint"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }
