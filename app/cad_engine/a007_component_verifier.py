"""M1.21 — independent verifier for the A007 candidate component model.

The verifier does not trust the model's own accounting.  It reloads the M1.20
interpretation and the M1.14/M1.18 inventories, resolves every referenced object,
path and text segment, checks the drawing-content dispositions, the relationship
evidence requirements, the 006X two-view evidence, the plate cross-view evidence,
determinism and non-mutation.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.cad_engine import a007_component_reconciliation as reconciliation

__all__ = ["VERIFIER_SCHEMA", "verify_component_model"]

VERIFIER_SCHEMA = "steelspec-a007-component-verification-1"
PROHIBITED_FIELDS = {
    "hole_diameter", "bolt_size", "weld_size", "plate_thickness",
    "connection_geometry", "section_type", "approved_component",
    "fabrication_model", "engineering_relationship",
}
DRAWING_ONLY_TYPES = {
    "DIMENSION_OR_EXTENSION_GROUP": "DIMENSION_CONTENT",
    "DENSE_MARK_CLUSTER_CANDIDATE": "SYMBOL_CONTENT",
    "FILLED_MARK_CLUSTER_CANDIDATE": "SYMBOL_CONTENT",
    "LEADER_ANNOTATION_CANDIDATE": "ANNOTATION_CONTENT",
    "WELD_ANNOTATION_CANDIDATE": "WELD_ANNOTATION_CONTENT",
    "SECTION_INDICATOR_CANDIDATE": "SECTION_INDICATOR_CONTENT",
    "LABEL_BOX_CANDIDATE": "MARK_LABEL_CONTENT",
    "UNRESOLVED_GEOMETRY_AGGREGATE": "UNRESOLVED_GEOMETRY_CONTENT",
}


def _check(report: dict[str, Any], name: str, passed: bool,
           detail: Any = None) -> None:
    report["checks"][name] = {"passed": bool(passed), "detail": detail}
    if not passed:
        report["passed"] = False


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_component_model(
        model: Mapping[str, Any],
        m1_20: Mapping[str, Any],
        geometry: Mapping[str, Any],
        text_inventory: Mapping[str, Any],
        *,
        second_model: Mapping[str, Any] | None = None,
        source_path: str | Path | None = None,
        m1_14_path: str | Path | None = None,
        m1_18_path: str | Path | None = None,
        m1_19_path: str | Path | None = None,
        m1_20_path: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": VERIFIER_SCHEMA,
        "passed": True,
        "checks": {},
        "counts": {},
        "evidence": {},
        "notes": [],
    }
    path_by_id = {path["path_id"]: path for path in geometry["paths"]}
    segment_ids = {segment["segment_id"]
                   for segment in text_inventory["byte_strings"]}
    m20_by_id = {item["object_id"]: item for item in m1_20["objects"]}
    m20_paths = {object_id: set(item.get("source_path_ids", ()))
                 for object_id, item in m20_by_id.items()}
    m20_texts = {object_id: set(item.get("source_text_segment_ids", ()))
                 for object_id, item in m20_by_id.items()}

    # Identity and determinism.
    _check(report, "m1_20_fingerprint",
           m1_20.get("fingerprint") == reconciliation.M1_20_FINGERPRINT,
           m1_20.get("fingerprint"))
    _check(report, "m1_14_fingerprint",
           geometry.get("fingerprint") == reconciliation.M1_14_FINGERPRINT,
           geometry.get("fingerprint"))
    _check(report, "m1_18_fingerprint",
           text_inventory.get("fingerprint") == reconciliation.M1_18_FINGERPRINT,
           text_inventory.get("fingerprint"))
    _check(report, "m1_19_pdf",
           m1_19_path is not None
           and _sha(m1_19_path) == reconciliation.M1_19_PDF_SHA256,
           _sha(m1_19_path) if m1_19_path is not None else None)
    _check(report, "model_fingerprint",
           model.get("fingerprint") == reconciliation.component_model_fingerprint(
               model), model.get("fingerprint"))
    if second_model is not None:
        _check(report, "deterministic",
               model.get("fingerprint") == second_model.get("fingerprint"),
               {"first": model.get("fingerprint"),
                "second": second_model.get("fingerprint")})

    if source_path is not None:
        _check(report, "source_unchanged",
               _sha(source_path) == reconciliation.SOURCE_SHA256, None)
    if m1_14_path is not None:
        _check(report, "m1_14_file_unchanged",
               _sha(m1_14_path) == reconciliation.M1_14_FILE_SHA256, None)
    if m1_18_path is not None:
        _check(report, "m1_18_file_unchanged",
               _sha(m1_18_path) == reconciliation.M1_18_FILE_SHA256, None)
    if m1_20_path is not None:
        _check(report, "m1_20_file_unchanged",
               model["inputs"]["m1_20"]["file_sha256"] == _sha(m1_20_path),
               None)

    # Component references.
    component_ids = {component["component_id"]
                     for component in model["components"]}
    representation_ids = set()
    reference_errors = []
    for component in model["components"]:
        if component["component_id"] in component_ids:
            pass
        if component["candidate_type"] not in reconciliation.COMPONENT_TYPES:
            reference_errors.append({"component": component["component_id"],
                                     "reason": "candidate type"})
        if component["status"] != "CANDIDATE":
            reference_errors.append({"component": component["component_id"],
                                     "reason": "status"})
        if component["confidence"] not in reconciliation.CONFIDENCE_LEVELS:
            reference_errors.append({"component": component["component_id"],
                                     "reason": "confidence"})
        if component["reviewer_decision"]["status"] != "PENDING":
            reference_errors.append({"component": component["component_id"],
                                     "reason": "reviewer decision"})
        for representation in component["representations"]:
            representation_ids.add(representation["representation_id"])
            object_id = representation["m1_20_object_id"]
            if object_id not in m20_by_id:
                reference_errors.append({"representation":
                                         representation["representation_id"],
                                         "reason": "missing M1.20 object"})
                continue
            if not set(representation["source_path_ids"]) <= m20_paths[object_id]:
                reference_errors.append({"representation":
                                         representation["representation_id"],
                                         "reason": "path not in M1.20 object"})
            if not set(representation["source_text_segment_ids"]) <= (
                    m20_texts[object_id]):
                reference_errors.append({"representation":
                                         representation["representation_id"],
                                         "reason": "text not in M1.20 object"})
            missing_paths = [path_id for path_id in
                             representation["source_path_ids"]
                             if path_id not in path_by_id]
            missing_texts = [segment_id for segment_id in
                             representation["source_text_segment_ids"]
                             if segment_id not in segment_ids]
            if missing_paths or missing_texts:
                reference_errors.append({"representation":
                                         representation["representation_id"],
                                         "missing_paths": missing_paths,
                                         "missing_texts": missing_texts})
    _check(report, "component_references", not reference_errors,
           reference_errors[:10])

    # Component paths must be disjoint across components.
    component_path_sets = {}
    for component in model["components"]:
        component_path_sets[component["component_id"]] = {
            path_id for representation in component["representations"]
            for path_id in representation["source_path_ids"]}
    all_component_paths = [path_id for paths in
                           component_path_sets.values() for path_id in paths]
    duplicated = sorted(path_id for path_id, count in Counter(
        all_component_paths).items() if count > 1)
    _check(report, "component_paths_disjoint", not duplicated, duplicated[:10])

    # Drawing-object partition.
    dispositions = [item["m1_20_object_id"]
                    for item in model["drawing_objects"]]
    missing_objects = sorted(set(m20_by_id) - set(dispositions))
    duplicated_objects = sorted(object_id for object_id, count in Counter(
        dispositions).items() if count > 1)
    _check(report, "drawing_objects_complete",
           not missing_objects and not duplicated_objects,
           {"missing": missing_objects, "duplicated": duplicated_objects})
    disposition_errors = []
    for item in model["drawing_objects"]:
        object_id = item["m1_20_object_id"]
        object_record = m20_by_id.get(object_id)
        if object_record is None:
            disposition_errors.append({"object_id": object_id,
                                       "reason": "missing"})
            continue
        expected = DRAWING_ONLY_TYPES.get(object_record["candidate_type"])
        if expected and item["disposition"] != expected:
            disposition_errors.append({"object_id": object_id,
                                       "expected": expected,
                                       "actual": item["disposition"]})
        if item["disposition"] == "COMPONENT_REPRESENTATION":
            if object_id not in {rep["m1_20_object_id"]
                                 for component in model["components"]
                                 for rep in component["representations"]}:
                disposition_errors.append({"object_id": object_id,
                                           "reason": "not represented"})
    _check(report, "drawing_content_not_promoted", not disposition_errors,
           disposition_errors[:10])

    # Relationship references and evidence requirements.
    relationship_ids = {item["relationship_id"]
                        for item in model["relationships"]}
    relationship_errors = []
    for relationship in model["relationships"]:
        if relationship["relationship_type"] not in (
                reconciliation.RELATIONSHIP_TYPES):
            relationship_errors.append(
                {"relationship_id": relationship["relationship_id"],
                 "reason": "type"})
        if relationship["confidence"] not in reconciliation.CONFIDENCE_LEVELS:
            relationship_errors.append(
                {"relationship_id": relationship["relationship_id"],
                 "reason": "confidence"})
        if relationship["reviewer_decision"]["status"] != "PENDING":
            relationship_errors.append(
                {"relationship_id": relationship["relationship_id"],
                 "reason": "reviewer decision"})
        if not relationship["evidence_for"] or not relationship["evidence_against"]:
            relationship_errors.append(
                {"relationship_id": relationship["relationship_id"],
                 "reason": "missing evidence for/against"})
        for component_id in relationship["component_ids"]:
            if component_id not in component_ids:
                relationship_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": f"missing component {component_id}"})
        for representation_id in relationship["representation_ids"]:
            if representation_id not in representation_ids:
                relationship_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": f"missing representation {representation_id}"})
        for object_id in relationship["source_object_ids"]:
            if object_id not in m20_by_id:
                relationship_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": f"missing object {object_id}"})
        for path_id in relationship["source_path_ids"]:
            if path_id not in path_by_id:
                relationship_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": f"missing path {path_id}"})
        for segment_id in relationship["source_text_segment_ids"]:
            if segment_id not in segment_ids:
                relationship_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": f"missing text {segment_id}"})
    _check(report, "relationship_references", not relationship_errors,
           relationship_errors[:10])

    # No promoted identity and explicit ambiguity.
    promotion_errors = []
    for relationship in model["relationships"]:
        if relationship["relationship_type"] in (
                "MULTI_VIEW_SAME_COMPONENT_CANDIDATE",
                "SECTION_CORROBORATION_CANDIDATE"):
            if relationship["confidence"] == "HIGH":
                promotion_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": "HIGH confidence for an inferred shared identity"})
            if not relationship["evidence_against"]:
                promotion_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": "no limiting evidence"})
            if not relationship["alternative_hypotheses"]:
                promotion_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": "no alternatives"})
        if relationship["confidence"] in ("LOW", "UNRESOLVED"):
            if not relationship["unresolved_questions"]:
                promotion_errors.append(
                    {"relationship_id": relationship["relationship_id"],
                     "reason": "missing unresolved questions"})
    _check(report, "no_promoted_shared_identity", not promotion_errors,
           promotion_errors[:10])

    # Unsupported engineering fields.
    prohibited = []
    def scan(value: Any, path: str = "") -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                if str(key) in PROHIBITED_FIELDS:
                    prohibited.append(f"{path}/{key}")
                scan(item, f"{path}/{key}")
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                scan(item, f"{path}[{index}]")
    scan(model["components"])
    scan(model["relationships"])
    _check(report, "no_unsupported_engineering_fields", not prohibited,
           prohibited[:10])
    _check(report, "no_engineering_approval",
           model.get("engineering_approval") is False
           and model.get("fabrication_ready") is False, None)

    # 006X two-view evidence.
    component_1 = next(item for item in model["components"]
                       if item["component_id"] == "CMP-0001")
    reps = {rep["m1_20_object_id"]: rep for rep in
            component_1["representations"]}
    upper = m20_by_id["A007-P7-OBJ-0001"]
    main = m20_by_id["A007-P7-OBJ-0002"]
    upper_span = (upper["geometry"]["bbox_display_pt"][2]
                  - upper["geometry"]["bbox_display_pt"][0],
                  upper["geometry"]["bbox_display_pt"][3]
                  - upper["geometry"]["bbox_display_pt"][1])
    main_span = (main["geometry"]["bbox_display_pt"][2]
                 - main["geometry"]["bbox_display_pt"][0],
                 main["geometry"]["bbox_display_pt"][3]
                 - main["geometry"]["bbox_display_pt"][1])
    ratio = upper_span[1] / main_span[1] if main_span[1] else None
    relationship_1 = next(item for item in model["relationships"]
                          if item["relationship_id"] == "REL-0001")
    _check(report, "006x_multiview_evidence",
           abs(upper_span[0] - main_span[0]) <= 1e-6
           and abs((ratio or 0.0) - 0.375) <= 1e-6
           and relationship_1["confidence"] == "MODERATE"
           and bool(relationship_1["evidence_against"])
           and bool(relationship_1["alternative_hypotheses"]),
           {"upper_span": upper_span, "main_span": main_span,
            "ratio": ratio, "expected_ratio": 0.375,
            "confidence": relationship_1["confidence"]})

    # Plate cross-view evidence.
    component_4 = next(item for item in model["components"]
                       if item["component_id"] == "CMP-0004")
    reps_4 = {rep["representation_id"]: rep
              for rep in component_4["representations"]}
    bb_rep = reps_4.get("REP-0006")
    aa_rep = reps_4.get("REP-0007")
    _check(report, "plate_cross_view_evidence",
           bb_rep is not None and aa_rep is not None
           and bb_rep["path_count"] == 13 and aa_rep["path_count"] == 0
           and any(item["relationship_id"] == "REL-0004"
                   for item in model["relationships"])
           and any(item["relationship_id"] == "REL-0005"
                   for item in model["relationships"]),
           {"bb_paths": bb_rep["path_count"] if bb_rep else None,
            "aa_paths": aa_rep["path_count"] if aa_rep else None})

    # Accounting consistency.
    accounting = model["accounting"]
    _check(report, "accounting_consistent",
           accounting["missing_m1_20_object_ids"] == []
           and accounting["duplicated_m1_20_object_ids"] == []
           and accounting["duplicate_component_path_ids"] == []
           and accounting["missing_path_ids"] == []
           and accounting["missing_text_segment_ids"] == []
           and accounting["component_count"] == len(model["components"])
           and accounting["relationship_count"] == len(model["relationships"]),
           accounting)

    report["counts"] = {
        "m1_20_objects": len(m1_20["objects"]),
        "drawing_objects": len(model["drawing_objects"]),
        "components": len(model["components"]),
        "relationships": len(model["relationships"]),
        "interfaces": len(model["connection_interfaces"]),
        "component_path_references": len(all_component_paths),
        "unassigned_schedule_rows": len(model["unassigned_schedule_rows"]),
    }
    report["evidence"] = {
        "006x": {"upper_span": upper_span, "main_span": main_span,
                 "ratio": ratio, "expected_ratio": 0.375},
        "plate": {"bb_subset_paths": bb_rep["path_count"] if bb_rep else None,
                  "aa_matching_paths": aa_rep["path_count"] if aa_rep else None},
        "relationship_types": dict(Counter(
            item["relationship_type"] for item in model["relationships"])),
    }
    return report
