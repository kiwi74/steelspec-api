"""Independent verifier for the M1.26 structural connection model.

The verifier is deliberately independent of the build path: it re-reads the
model from disk, recomputes hashes and the content fingerprint, and refuses to
accept any promotion that lacks explicit evidence.

Result codes:
    PASS  the check holds
    FAIL  the check is violated
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.cad_engine import structural_connection_interpretation as sci

EXPECTED_PRIOR_SHA256 = {
    "m1_20": "ab466b61347d5e184686b599d2550efa3f8a4536730e30539035628b02cfa20b",
    "m1_21": "f46225e67b2260b4451c13369bffe242aaa7192425264d12dd1006b18ee40e52",
    "m1_22_register": "2c5fa1db0f7c0fc91e9f79597c4d021db9553db7527b60a9dc555af4e55299a4",
    "m1_23_schedule": "b494066d9ef5f8f422c52b987fdb9c7c5aaab7eabf5b09c2de6056e3281b7946",
    "m1_24_model": "43238d720dd4767fb8dbacffb360c7d15a9b940630cc48df7d8e443dec59bf8e",
    "m1_24_source_references":
        "10867000093df739d8aaa6218665ec47c1165d94662d9c1156a4bd709d868ca6",
    "m1_25_reviewed_model":
        "5d993d89b0894255a0b8a5612d9ce33bc7d041d99b4f9a5847fde810f43f2bbc",
    "m1_25_review_decisions":
        "34e991721022704bae9ab38e0d845b571f44742071ff7f6459bdfc614fa79319",
}
PRIOR_PATHS = {
    "m1_20": "/tmp/m1_20/a007_interpretation.json",
    "m1_21": "/tmp/m1_21/a007_component_model.json",
    "m1_22_register": "/tmp/m1_22/structural_evidence_register.json",
    "m1_23_schedule": "/tmp/m1_23/sarsfield_member_schedule.json",
    "m1_24_model": "/tmp/m1_24/structural_spatial_model.json",
    "m1_24_source_references": "/tmp/m1_24/source_coordinate_references.json",
    "m1_25_reviewed_model": "/tmp/m1_25/reviewed_structural_model.json",
    "m1_25_review_decisions": "/tmp/m1_25/review_decisions.json",
}
PHYSICAL_FIELD_NAMES = {
    "length_mm", "width_mm", "height_mm", "thickness_mm", "scale_factor",
    "physical_length", "physical_width", "physical_height",
}
GROUP_NAMES = (
    "members", "marks", "sections", "plates", "cleats", "end_plates",
    "gussets", "stiffeners", "bolts", "holes", "welds", "anchors", "screws",
    "studs", "bars", "straps", "washers", "dimensions", "notes",
)


def _sha(path: str | Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _check(checks: list[dict], name: str, condition: bool, value: Any = None):
    checks.append({"check": name, "result": "PASS" if condition else "FAIL",
                   "value": value})
    return condition


def _iter_fields(detail: Mapping[str, Any]):
    for group in GROUP_NAMES:
        for item in detail.get("engineering_fields", {}).get(group, []):
            yield f"engineering_fields.{group}", item
    for name in ("material_grade", "hole_diameter", "connection_type",
                 "structural_role", "view_relationship"):
        item = detail.get(name)
        if isinstance(item, Mapping):
            yield name, item


def verify(model_path: str | Path, crop_dir: str | Path | None = None,
           prior_paths: Mapping[str, str] | None = None) -> dict:
    model = json.loads(Path(model_path).read_text(encoding="utf-8"))
    checks: list[dict] = []
    _check(checks, "schema", model.get("schema") == sci.SCHEMA,
           model.get("schema"))
    _check(checks, "version", model.get("version") == sci.VERSION,
           model.get("version"))
    _check(checks, "milestone", model.get("milestone") == "M1.26",
           model.get("milestone"))

    # --- source and inputs -------------------------------------------------
    source = model.get("source", {})
    _check(checks, "source_sha256",
           source.get("sha256") == sci.EXPECTED_SOURCE_SHA256,
           source.get("sha256"))
    _check(checks, "source_identity_verified",
           source.get("identity_verified") is True)
    _check(checks, "source_size_bytes",
           source.get("size_bytes") == sci.EXPECTED_SOURCE_SIZE,
           source.get("size_bytes"))
    _check(checks, "source_page_count",
           source.get("page_count") == sci.EXPECTED_PAGE_COUNT,
           source.get("page_count"))
    inputs = model.get("input_milestones", {})
    _check(checks, "m1_24_fingerprint",
           inputs.get("m1_24", {}).get("fingerprint")
           == sci.EXPECTED_M1_24_FINGERPRINT,
           inputs.get("m1_24", {}).get("fingerprint"))
    _check(checks, "m1_25_fingerprint",
           inputs.get("m1_25", {}).get("fingerprint")
           == sci.EXPECTED_M1_25_FINGERPRINT,
           inputs.get("m1_25", {}).get("fingerprint"))
    _check(checks, "m1_25_zero_decisions",
           inputs.get("m1_25", {}).get("decision_count") == 0,
           inputs.get("m1_25", {}).get("decision_count"))

    # --- prior artifacts unchanged ----------------------------------------
    prior = prior_paths or PRIOR_PATHS
    for name, path in prior.items():
        actual = _sha(path)
        _check(checks, f"prior_{name}_unchanged",
               actual == EXPECTED_PRIOR_SHA256[name], actual)

    # --- fingerprint -------------------------------------------------------
    _check(checks, "fingerprint",
           model.get("fingerprint") == sci.model_fingerprint(model),
           model.get("fingerprint"))

    # --- detail register ---------------------------------------------------
    details = model.get("detail_register", [])
    ids = [d.get("detail_id") for d in details]
    _check(checks, "detail_count", len(details) == 21, len(details))
    _check(checks, "detail_ids_unique", len(ids) == len(set(ids)))
    expected_sheets = {
        "S401": {"page": 12, "revision": "E"},
        "S402": {"page": 13, "revision": "B"},
    }
    sheet_ok = True
    region_ok = True
    status_ok = True
    evidence_ok = True
    observed_value_ok = True
    absent_value_ok = True
    field_counts = 0
    for detail in details:
        info = expected_sheets.get(detail.get("drawing_sheet"))
        if not info or detail.get("page") != info["page"] \
                or detail.get("drawing_revision") != info["revision"]:
            sheet_ok = False
        region = detail.get(
            "source_region_normalized_top_origin") or {}
        try:
            x, y, w, h = (region["x"], region["y"], region["w"], region["h"])
            if not (0 <= x <= 1 and 0 <= y <= 1 and 0 <= w <= 1
                    and 0 <= h <= 1 and x + w <= 1.000001
                    and y + h <= 1.000001):
                region_ok = False
        except (KeyError, TypeError):
            region_ok = False
        for group, item in _iter_fields(detail):
            field_counts += 1
            status = item.get("status")
            if status not in sci.STATUSES:
                status_ok = False
            if not item.get("evidence"):
                evidence_ok = False
            if status == "OBSERVED" and item.get("value") in (None, "", []):
                observed_value_ok = False
            if status in ("NOT_OBSERVED", "NOT_EXTRACTED") \
                    and item.get("value") not in (None, [], ""):
                absent_value_ok = False
    _check(checks, "detail_sheet_revision_page", sheet_ok)
    _check(checks, "detail_regions_valid", region_ok)
    _check(checks, "all_field_statuses_valid", status_ok, field_counts)
    _check(checks, "all_fields_have_evidence", evidence_ok)
    _check(checks, "observed_fields_have_values", observed_value_ok)
    _check(checks, "absent_fields_have_null_values", absent_value_ok)

    # --- no invented engineering properties -------------------------------
    grades = [d.get("material_grade", {}).get("status") for d in details]
    _check(checks, "no_material_grade_observed",
           all(g != "OBSERVED" for g in grades),
           sorted(set(grades)))
    holes = [d.get("hole_diameter", {}).get("value") for d in details]
    _check(checks, "no_hole_diameter_values",
           all(v is None for v in holes), holes)
    physical = []

    def walk(node, path=""):
        if isinstance(node, Mapping):
            for key, value in node.items():
                if key in PHYSICAL_FIELD_NAMES:
                    physical.append(f"{path}.{key}")
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    walk(model)
    _check(checks, "no_scale_derived_physical_fields", not physical, physical)
    _check(checks, "physical_units_null",
           (model.get("coordinate_system") or {}).get("physical_units") is None)
    _check(checks, "dimension_unit_not_assumed",
           (model.get("dimension_unit_policy") or {}).get("assumed_unit")
           is None)

    # --- crops -------------------------------------------------------------
    if crop_dir is not None:
        crop_ok = True
        missing = []
        for detail in details:
            path = Path(crop_dir) / detail["crop_file"]
            if not path.exists():
                crop_ok = False
                missing.append(str(path))
                continue
            if detail.get("crop_sha256") and _sha(path) != detail[
                    "crop_sha256"]:
                crop_ok = False
                missing.append(f"hash:{path}")
        _check(checks, "detail_crops_present_and_hashed", crop_ok, missing[:5])

    # --- plan callouts -----------------------------------------------------
    callouts = model.get("plan_callout_verification", [])
    m24 = [c for c in callouts if c.get("m1_24_callout_id")]
    additional = [c for c in callouts if not c.get("m1_24_callout_id")]
    _check(checks, "callout_verification_count", len(m24) == 24, len(m24))
    _check(checks, "additional_callout_count", len(additional) == 2,
           len(additional))
    disagreement_ok = True
    for c in m24:
        if c.get("agreement") in ("NUMBER_DISAGREES", "SHEET_DISAGREES",
                                  "BOTH_DISAGREE"):
            reread = c.get("m1_26_reread", {})
            if reread.get("reference") == c.get("m1_24_reference"):
                disagreement_ok = False
            if c.get("promotion", {}).get("promoted_from_m1_24"):
                disagreement_ok = False
    _check(checks, "callout_disagreements_preserved", disagreement_ok)
    missing_refs = {m.get("reference"): m for m in model.get(
        "missing_detail_references", [])}
    _check(checks, "invalid_reference_15_S401_recorded",
           "15/S401" in missing_refs
           and missing_refs["15/S401"].get("status") == "CONFLICTED")
    _check(checks, "invalid_reference_3_S402_recorded",
           "3/S402" in missing_refs
           and missing_refs["3/S402"].get("status") == "CONFLICTED")
    _check(checks, "invalid_reference_3_S401_recorded",
           "3/S401" in missing_refs
           and missing_refs["3/S401"].get("status") == "CONFLICTED")
    _check(checks, "detail_27_recorded_as_not_observed",
           "detail 27" in missing_refs
           and missing_refs["detail 27"].get("status") == "NOT_OBSERVED")

    # --- associations and no automatic promotion ---------------------------
    associations = model.get("detail_to_member_associations", [])
    proximity_bad = [
        a for a in associations
        if a.get("basis") == "INTERFACE_PROXIMITY_ONLY"
        and a.get("status") != "PROXIMITY_ONLY_NO_BINDING"]
    _check(checks, "proximity_never_promoted", not proximity_bad,
           len(proximity_bad))
    confirmed = [a for a in associations if a.get("confirmed")]
    ledger = model.get("review_ledger", {})
    if not ledger.get("decisions"):
        _check(checks, "no_association_confirmed_without_ledger",
               not confirmed, len(confirmed))
    mark_level = [a for a in associations
                  if a.get("status") == "MARK_LEVEL_SUPPORTED"]
    mark_evidence_ok = all(
        any(e.get("evidence_kind") == "EXPLICIT_MARK_IN_DETAIL"
            for e in a.get("evidence_for", []))
        for a in mark_level)
    _check(checks, "mark_level_rows_have_explicit_mark", mark_evidence_ok,
           len(mark_level))
    occurrence_confirmed = sum(
        1 for a in associations
        if a.get("occurrence_binding_status") == "REVIEWER_CONFIRMED")
    if not ledger.get("decisions"):
        _check(checks, "no_occurrence_binding_confirmed",
               occurrence_confirmed == 0, occurrence_confirmed)
    _check(checks, "accounting_occurrence_bindings",
           model.get("accounting", {}).get("occurrence_bindings_confirmed", 0)
           == occurrence_confirmed)

    # --- connections and gaps ---------------------------------------------
    connections = model.get("connections", [])
    _check(checks, "connection_count", len(connections) == 21,
           len(connections))
    _check(checks, "no_connection_confirmed",
           all(not c.get("confirmed") for c in connections))
    _check(checks, "all_bindings_unresolved",
           all(c.get("binding_status") == "UNRESOLVED"
               for c in connections))
    gaps = model.get("fabrication_information_gap_register", [])
    _check(checks, "gap_count", len(gaps) == len(details), len(gaps))
    gap_ok = all(
        set(g.get("categories", {})) == set(sci._GAP_CATEGORIES)
        and g.get("fabrication_drawing_possible") is False
        for g in gaps)
    _check(checks, "gap_categories_complete", gap_ok)

    # --- ledger ------------------------------------------------------------
    _check(checks, "ledger_schema",
           ledger.get("schema") == sci.DECISION_SCHEMA,
           ledger.get("schema"))
    _check(checks, "ledger_fingerprint",
           ledger.get("fingerprint") == sci.ledger_fingerprint(ledger))
    problems = sci.validate_decision_ledger(ledger, model)
    _check(checks, "ledger_valid", not problems, problems[:5])
    if not ledger.get("decisions"):
        _check(checks, "empty_ledger_all_pending",
               all(d.get("review_status") == "PENDING_REVIEW"
                   for d in details)
               and all(a.get("review_status") == "PENDING_REVIEW"
                       for a in associations)
               and all(c.get("review_status") == "PENDING_REVIEW"
                       for c in callouts),
               model.get("review_status"))

    # --- accounting and flags ---------------------------------------------
    accounting = model.get("accounting", {})
    _check(checks, "accounting_details",
           accounting.get("detail_count") == len(details))
    _check(checks, "accounting_associations",
           accounting.get("associations") == len(associations))
    _check(checks, "accounting_calls",
           accounting.get("plan_callout_verifications") == len(callouts))
    _check(checks, "no_automatic_promotions",
           accounting.get("automatic_promotions") == 0)
    _check(checks, "engineering_approval_false",
           model.get("engineering_approval") is False)
    _check(checks, "fabrication_ready_false",
           model.get("fabrication_ready") is False)

    failed = [c for c in checks if c["result"] == "FAIL"]
    return {
        "schema": "steelspec-structural-connection-verification-1",
        "version": "1.0.0",
        "milestone": "M1.26",
        "model_fingerprint": model.get("fingerprint"),
        "result": "PASS" if not failed else "FAIL",
        "checks": checks,
        "check_count": len(checks),
        "failed_count": len(failed),
    }
