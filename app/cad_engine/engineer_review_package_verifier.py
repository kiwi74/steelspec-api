"""Independent verifier for the M1.30 engineer review package.

The verifier re-reads the package and accepted inputs, checks the A–G review
questions, the decision validation rules, the empty-ledger refusal, and the
synthetic-only validation scenarios.  Synthetic decisions are never accepted
as project evidence.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import engineer_review_package as erp
from app.cad_engine import detail38_evidence_closure as dec

REQUIRED_DELIVERABLES = (
    "engineer_review_package.schema.json",
    "engineer_review_decisions.schema.json",
    "engineer_review_package.json",
    "engineer_evidence_report.md",
    "engineer_evidence_report.html",
    "outstanding_information_request.md",
    "outstanding_information_request.json",
    "field_review_register.json",
    "field_review_register.csv",
    "decision_validation_rules.md",
    "decision_validation_rules.json",
    "readiness_assessment_m1_30.json",
    "readiness_assessment_m1_30.md",
    "synthetic_validation_summary.json",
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
    checks.append({"check": name,
                   "result": "PASS" if condition else "FAIL",
                   "value": value})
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
           "/tmp/m1_30/engineer_review_package.json",
           out_dir: str | Path | None = None) -> dict:
    model_path = Path(model_path)
    model = _load(model_path)
    checks: list[dict] = []

    _check(checks, "schema", model.get("schema") == erp.SCHEMA)
    _check(checks, "version", model.get("version") == erp.VERSION)
    _check(checks, "milestone", model.get("milestone") == erp.MILESTONE)
    _check(checks, "fingerprint",
           model.get("fingerprint") == erp.model_fingerprint(model))

    # --- accepted inputs ---------------------------------------------------
    m29 = model.get("input_m1_29") or {}
    _check(checks, "m1_29_file_sha256",
           m29.get("sha256") == erp.EXPECTED_M1_29["sha256"])
    _check(checks, "m1_29_fingerprint",
           m29.get("fingerprint") == erp.EXPECTED_M1_29["fingerprint"])
    _check(checks, "m1_29_manifest_sha256",
           m29.get("manifest_sha256") ==
           erp.EXPECTED_M1_29["manifest_sha256"])
    _check(checks, "m1_29_model_sha_recomputed",
           _sha(erp.M1_29_MODEL_PATH) ==
           erp.EXPECTED_M1_29["sha256"])
    raw29 = _load(erp.M1_29_MODEL_PATH)
    _check(checks, "m1_29_fingerprint_recomputed",
           dec.model_fingerprint(raw29) ==
           erp.EXPECTED_M1_29["fingerprint"])
    m28 = model.get("input_m1_28") or {}
    _check(checks, "m1_28_fingerprint",
           m28.get("fingerprint") == erp.EXPECTED_M1_28["fingerprint"])
    _check(checks, "m1_28_pdf_sha256",
           m28.get("pdf_sha256") == erp.EXPECTED_M1_28["pdf_sha256"])
    m27 = model.get("input_m1_27") or {}
    _check(checks, "m1_27_fingerprint",
           m27.get("fingerprint") == erp.EXPECTED_M1_27["fingerprint"])
    _check(checks, "source_sha256",
           (model.get("source") or {}).get("sha256") ==
           erp.EXPECTED_SOURCE_SHA256)

    # --- M1.29 and prior artifacts ----------------------------------------
    manifest29 = _load(erp.M1_29_MANIFEST_PATH)
    stale = []
    for item in manifest29.get("outputs") or []:
        path = Path("/tmp/m1_29") / item["path"]
        if not path.exists() or _sha(path) != item["sha256"]:
            stale.append(item["path"])
    _check(checks, "m1_29_outputs_unchanged", not stale, stale[:5])
    repo_stale = []
    for item in manifest29.get("created_repository_files") or []:
        path = Path("/Users/chad/Downloads/steelspec-api") / item["path"]
        if not path.exists() or _sha(path) != item["sha256"]:
            repo_stale.append(item["path"])
    _check(checks, "m1_29_repository_files_unchanged", not repo_stale,
           repo_stale)
    manifest28 = _load(dec.M1_28_MANIFEST_PATH)
    prior28 = manifest28.get("prior_artifacts") or []
    _check(checks, "m1_20_m1_27_prior_unchanged",
           all(item.get("unchanged") is True for item in prior28))
    _check(checks, "m1_28_outputs_unchanged",
           all((Path("/tmp/m1_28") / item["path"]).exists()
               and _sha(Path("/tmp/m1_28") / item["path"]) ==
               item["sha256"]
               for item in manifest28.get("outputs") or []))
    _check(checks, "m1_28_repository_files_unchanged",
           all((Path("/Users/chad/Downloads/steelspec-api") /
                item["path"]).exists()
               and _sha(Path("/Users/chad/Downloads/steelspec-api") /
                        item["path"]) == item["sha256"]
               for item in manifest28.get("created_repository_files") or []))

    # --- questions A–G -----------------------------------------------------
    questions = model.get("review_questions") or []
    question_ids = [q.get("question_id") for q in questions]
    _check(checks, "question_count", len(questions) == 15, len(questions))
    _check(checks, "question_ids_unique",
           len(set(question_ids)) == len(question_ids))
    _check(checks, "categories_complete",
           {q.get("category") for q in questions} ==
           {"A", "B", "C", "D", "E", "F", "G"})
    _check(checks, "question_options_complete",
           all(set(q.get("options") or []) == set(erp.DECISION_VALUES)
               for q in questions))
    _check(checks, "question_target_types",
           all(q.get("decision_target_type") in erp.TARGET_TYPES
               for q in questions))
    _check(checks, "question_source_refs",
           all(q.get("source_refs") for q in questions))
    source_index = model.get("source_index") or []
    source_ids = {ref.get("ref_id") for ref in source_index}
    _check(checks, "source_index_complete",
           all(set(q.get("source_ref_ids") or []) <= source_ids
               for q in questions)
           and source_ids == {
               ref.get("ref_id") for q in questions
               for ref in q.get("source_refs") or []},
           sorted(source_ids))
    _check(checks, "question_field_links",
           all(all(fid in {field["field_id"] for field in raw29[
               "field_register"]} for fid in q.get("affects_field_ids") or [])
               for q in questions))
    _check(checks, "question_roles",
           all(set(q.get("reviewer_roles_allowed") or []) <=
               set(erp.REVIEWER_ROLES) for q in questions))
    _check(checks, "question_authoritative_targets",
           all(q.get("authoritative_source_required") is True
               for q in questions
               if q.get("decision_target_type") in
               erp.AUTHORITATIVE_TARGETS))
    _check(checks, "question_not_applicable_rules",
           all(isinstance(q.get("not_applicable_allowed"), bool)
               for q in questions))
    _check(checks, "all_questions_pending",
           all(q.get("review_status") == "PENDING_REVIEW"
               and q.get("confirmed") is False for q in questions))

    # --- field register ----------------------------------------------------
    register = model.get("field_review_register") or []
    _check(checks, "register_count", len(register) == 15, len(register))
    _check(checks, "register_fields_match_m1_29",
           {item["field_id"] for item in register} ==
           {item["field_id"] for item in raw29["field_register"]})
    _check(checks, "register_mandatory_coverage",
           {item["mandatory_input"] for item in register} ==
           set(dec.MANDATORY_FIELDS))
    _check(checks, "register_statuses_match_m1_29",
           all(item["m1_29_status"] ==
               next(field["status"] for field in raw29["field_register"]
                    if field["field_id"] == item["field_id"])
               for item in register))
    _check(checks, "register_questions_resolve",
           all(all(qid in question_ids
                   for qid in item.get("review_question_ids") or [])
               for item in register))
    _check(checks, "register_effective_status_empty_ledger",
           all(item.get("effective_status") == item.get("m1_29_status")
               for item in register))

    # --- outstanding request and policy -----------------------------------
    outstanding = model.get("outstanding_information_request") or {}
    _check(checks, "outstanding_categories",
           [item.get("category") for item in
            outstanding.get("categories") or []] ==
           [code for code, _ in erp.CATEGORIES])
    _check(checks, "outstanding_requests",
           outstanding.get("summary", {}).get("request_count", 0) >= 10,
           outstanding.get("summary"))
    policy = model.get("decision_policy") or {}
    _check(checks, "policy_decision_values",
           set(policy.get("decision_values") or []) ==
           set(erp.DECISION_VALUES))
    _check(checks, "policy_no_formal_approval",
           policy.get("formal_engineering_approval_allowed") is False
           and policy.get("fabrication_readiness_allowed") is False)
    _check(checks, "policy_rules",
           len(policy.get("rules") or []) >= 10)

    # --- empty real ledger and gate ---------------------------------------
    review = model.get("review") or {}
    ledger = review.get("m1_30_ledger") or {}
    _check(checks, "ledger_schema",
           ledger.get("schema") == erp.DECISION_SCHEMA)
    _check(checks, "ledger_fingerprint",
           ledger.get("fingerprint") == erp.ledger_fingerprint(ledger))
    problems = erp.validate_decision_ledger(ledger, model)
    _check(checks, "ledger_valid_empty", not problems, problems[:5])
    _check(checks, "ledger_empty",
           ledger.get("status") == "NO_HUMAN_DECISIONS_RECORDED"
           and ledger.get("decisions") == [])
    _check(checks, "zero_real_decisions",
           review.get("decision_count") == 0
           and review.get("reviewers") == [])
    _check(checks, "target_index_pending",
           all(target.get("review_status") == "PENDING_REVIEW"
               and target.get("confirmed") is False
               for target in review.get("target_index") or []),
           len(review.get("target_index") or []))
    gate = (model.get("readiness") or {}).get("gate") or {}
    _check(checks, "empty_gate_refused", gate.get("outcome") == "REFUSED",
           gate.get("outcome"))
    _check(checks, "empty_gate_missing_inputs",
           set(gate.get("missing_or_unresolved_inputs") or []) == {
               "material_grade",
               "member_lengths_and_connection_geometry",
               "quantity_and_fabrication_marks",
               "view_definition_and_engineering_scale",
               "reviewer_confirmation"},
           gate.get("missing_or_unresolved_inputs"))
    _check(checks, "empty_gate_review_required",
           set(gate.get("review_required_inputs") or []) >= {
               "component_outline_geometry", "bolt_component_association",
               "weld_locations_and_extents", "occurrence_binding"},
           gate.get("review_required_inputs"))
    _check(checks, "empty_gate_no_approval",
           gate.get("formal_engineering_approval") is False
           and gate.get("fabrication_ready") is False
           and gate.get("fabrication_drawing_allowed") is False
           and gate.get("eligible_for_engineering_review") is False)

    # --- authority separation ---------------------------------------------
    separation = review.get("status_separation") or {}
    _check(checks, "separation_levels",
           set(separation) == {
               "MACHINE_OBSERVATION", "MACHINE_PROPOSED_INTERPRETATION",
               "HUMAN_REVIEWER_DECISION",
               "ENGINEER_CONFIRMED_DESIGN_INFORMATION",
               "FORMAL_ENGINEERING_APPROVAL", "FABRICATION_READINESS"})
    _check(checks, "no_human_decision_yet",
           separation["HUMAN_REVIEWER_DECISION"]["count"] == 0)
    _check(checks, "no_engineer_confirmed_yet",
           separation["ENGINEER_CONFIRMED_DESIGN_INFORMATION"]["count"] == 0)
    _check(checks, "no_formal_approval",
           separation["FORMAL_ENGINEERING_APPROVAL"]["value"] is False
           and review.get("formal_engineering_approval") is False)
    _check(checks, "no_fabrication_readiness",
           separation["FABRICATION_READINESS"]["value"] is False
           and review.get("fabrication_ready") is False)
    _check(checks, "model_flags_false",
           model.get("engineering_approval") is False
           and model.get("fabrication_ready") is False)

    # --- synthetic-only validation ---------------------------------------
    synthetic = model.get("synthetic_validation_summary") or {}
    _check(checks, "synthetic_not_project_evidence",
           synthetic.get("project_evidence") is False)
    scenarios = synthetic.get("scenarios") or []
    _check(checks, "synthetic_scenario_count",
           len(scenarios) == 10, len(scenarios))
    _check(checks, "synthetic_all_passed",
           all(item.get("passed") is True for item in scenarios),
           [(item.get("scenario"), item.get("problems"))
            for item in scenarios if not item.get("passed")])
    _check(checks, "synthetic_no_project_evidence_events",
           all(item.get("project_evidence") is False for item in scenarios))
    _check(checks, "synthetic_summary_counts",
           synthetic.get("summary", {}).get("passed") == 10
           and synthetic.get("summary", {}).get("failed") == 0)
    try:
        rerun = erp.run_synthetic_validation(model)
        rerun_ok = rerun["summary"]["failed"] == 0 and \
            rerun["project_evidence"] is False
        rerun_error = None
    except Exception as exc:  # noqa: BLE001
        rerun_ok = False
        rerun_error = str(exc)
    _check(checks, "synthetic_rerun", rerun_ok, rerun_error)
    scenario_map = {item["scenario"]: item for item in scenarios}
    _check(checks, "synthetic_valid_full",
           scenario_map["S2_VALID_FULL_LEDGER"]["actual_valid"] is True
           and scenario_map["S2_VALID_FULL_LEDGER"]["actual_gate"] ==
           "ELIGIBLE_FOR_ENGINEERING_REVIEW")
    _check(checks, "synthetic_missing_evidence_rejected",
           scenario_map["S3_MISSING_SOURCE_EVIDENCE"]["actual_valid"] is False)
    _check(checks, "synthetic_standard_grade_rejected",
           scenario_map["S4_GRADE_STANDARD_ONLY"]["actual_valid"] is False)
    _check(checks, "synthetic_measured_dims_rejected",
           scenario_map["S5_MEASURED_DIMENSIONS"]["actual_valid"] is False)
    _check(checks, "synthetic_na_without_unbolted_rejected",
           scenario_map["S6_NA_HOLES_WITHOUT_UNBOLTED"][
               "actual_valid"] is False)
    _check(checks, "synthetic_ordinary_approval_rejected",
           scenario_map["S7_ORDINARY_REVIEWER_APPROVAL"][
               "actual_valid"] is False)
    _check(checks, "synthetic_unsupported_target_rejected",
           scenario_map["S8_UNSUPPORTED_TARGET"]["actual_valid"] is False)
    _check(checks, "synthetic_unknown_blocks",
           scenario_map["S9_UNKNOWN_REMAINS_BLOCKED"]["actual_valid"] is True
           and scenario_map["S9_UNKNOWN_REMAINS_BLOCKED"]["actual_gate"] ==
           "REFUSED")
    _check(checks, "synthetic_na_justified",
           scenario_map["S10_NOT_APPLICABLE_JUSTIFIED"][
               "actual_valid"] is True
           and scenario_map["S10_NOT_APPLICABLE_JUSTIFIED"]["actual_gate"] ==
           "ELIGIBLE_FOR_ENGINEERING_REVIEW")

    # --- no invented geometry ---------------------------------------------
    promoted = []
    for path, key, value in _walk(model.get("review_questions") or []):
        if key in ("hole_positions", "member_length", "weld_length_approved",
                   "plate_outline_confirmed") and value not in (
                None, False, [], {}):
            if key == "weld_length_approved" and value is True:
                promoted.append(path)
            elif key in ("hole_positions", "member_length",
                         "plate_outline_confirmed"):
                promoted.append(path)
    _check(checks, "no_invented_geometry_in_questions", not promoted,
           promoted[:5])
    _check(checks, "no_real_geometry_approvals",
           all(not (event.get("approved_value") or {}).get(
               "weld_length_approved", False)
               for event in ledger.get("decisions") or []))
    prohibited = []
    for path, key, value in _walk(model):
        if isinstance(value, str) and any(
                name in value.lower() for name in ("a007", "assy", "fabs")):
            if "not used" in value.lower():
                continue
            prohibited.append(path)
    _check(checks, "no_prohibited_sources", not prohibited, prohibited[:5])
    _check(checks, "input_chain_no_prohibited",
           (model.get("input_chain") or {}).get(
               "a007_assy_fabs_ga_used") is False)

    # --- determinism -------------------------------------------------------
    try:
        rebuilt = erp.build_model(generated_at_utc=model.get(
            "generated_at_utc"))
        deterministic = rebuilt.get("fingerprint") == model.get("fingerprint")
        deterministic_error = None
    except Exception as exc:  # noqa: BLE001
        deterministic = False
        deterministic_error = str(exc)
    _check(checks, "deterministic_model", deterministic, deterministic_error)

    # --- deliverables ------------------------------------------------------
    if out_dir is not None:
        out = Path(out_dir)
        missing = [name for name in REQUIRED_DELIVERABLES
                   if not (out / name).exists()]
        _check(checks, "deliverables_present", not missing, missing)
        visual = out / "visual_evidence"
        _check(checks, "visual_evidence_present",
               visual.exists() and any(visual.rglob("*")), str(visual))
        _check(checks, "review_interface_present",
               (out / "index.html").exists())
        source_missing = []
        for question in questions:
            for ref in question.get("source_refs") or []:
                crop = ref.get("crop")
                if crop and str(crop).startswith("visual_evidence/") and \
                        not (out / crop).exists():
                    source_missing.append(crop)
        _check(checks, "source_crops_present", not source_missing,
               sorted(set(source_missing))[:5])
    else:
        _check(checks, "deliverables_present", True, "not checked")

    failed = [check for check in checks if check["result"] == "FAIL"]
    return {
        "schema": "steelspec-engineer-review-verification-1",
        "version": "1.0.0",
        "milestone": erp.MILESTONE,
        "model_fingerprint": model.get("fingerprint"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }
