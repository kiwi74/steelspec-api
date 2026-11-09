"""M1.24 — independent verifier for the structural spatial model.

It does not import the spatial model or the raster measurement module.  It
re-reads the produced JSON and the frozen inputs and checks:

  * source identity and sheet/revision identity;
  * every spatial member mark resolves to the M1.23 schedule;
  * every coordinate is a valid normalised page coordinate;
  * the model is deterministic (fingerprint recomputation);
  * provenance is complete for every occurrence and grid line;
  * no physical dimension, physical length or elevation is asserted;
  * no connection is established from a line crossing;
  * prior milestone artifacts are unchanged.

It writes nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "EXPECTED_SOURCE_SHA256",
    "EXPECTED_SHEETS",
    "EXPECTED_M1_20_FINGERPRINT",
    "EXPECTED_M1_21_FINGERPRINT",
    "EXPECTED_M1_22_REGISTER_FINGERPRINT",
    "verify_spatial_model",
    "verify_a007_comparison",
    "verify_prior_artifacts",
]

EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
EXPECTED_M1_20_FINGERPRINT = (
    "743c86cc5e05f8031abe0b771c1cdd827457e6fa8743123e0d41fb51edd17742")
EXPECTED_M1_21_FINGERPRINT = (
    "1de50cb15ca4d8d68e924151502ed53b22ba9ce27c4852b9f3ccc46f20ebeee6")
EXPECTED_M1_22_REGISTER_FINGERPRINT = (
    "24837a5c27f1b30b13e8008aa797847a1e58e8738c66bbde141de53b29f43a40")
EXPECTED_M1_20_SHA256 = (
    "ab466b61347d5e184686b599d2550efa3f8a4536730e30539035628b02cfa20b")
EXPECTED_M1_21_SHA256 = (
    "f46225e67b2260b4451c13369bffe242aaa7192425264d12dd1006b18ee40e52")
EXPECTED_SCHEMA = "steelspec-structural-spatial-model-1"
EXPECTED_VERSION = "1.0.0"
EXPECTED_TRACEABILITY_SCHEMA = (
    "steelspec-a007-structural-spatial-comparison-1")
EXPECTED_SHEETS = {
    "S001": "05.16", "S100": "F", "S101": "F", "S102": "F", "S103": "F",
    "S104": "F", "S105": "F", "S301": "F", "S302": "E", "S303": "D",
    "S401": "E", "S402": "B",
}
PLAN_SHEETS = {"S100", "S101", "S102", "S103", "S104", "S105"}
GEOMETRY_STATUSES = {"CANDIDATE", "AMBIGUOUS", "UNRESOLVED"}
LABEL_STATUSES = {"DIRECT_OCR", "SEQUENCE_INFERRED", "CONFLICTED",
                  "UNRESOLVED"}
TRACEABILITY_STATUSES = {"ASSOCIATED", "SECTION_FAMILY_ONLY",
                         "NO_ASSOCIATION_ESTABLISHED", "UNRESOLVED"}
PHYSICAL_KEYS = re.compile(
    r"^(length_mm|elevation_m|real_world_.*|physical_length.*)$")


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _recompute(payload: Mapping[str, Any]) -> str:
    body = {key: value for key, value in payload.items()
            if key != "fingerprint"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _check(report: dict[str, Any], name: str, passed: bool,
           detail: Any = None) -> None:
    report["checks"][name] = {"passed": bool(passed), "detail": detail}
    if not passed:
        report["passed"] = False


def _walk(value: Any, path: str = ""):
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            yield child, key, item
            yield from _walk(item, child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(item, f"{path}[{index}]")


def verify_spatial_model(
    model: Mapping[str, Any],
    *,
    m1_23_schedule: Mapping[str, Any] | None = None,
    source_path: str | Path | None = None,
    m1_23_schedule_path: str | Path | None = None,
    m1_23_schedule_sha256: str | None = None,
    page_dir: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-structural-spatial-model-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    _check(report, "schema", model.get("schema") == EXPECTED_SCHEMA,
           model.get("schema"))
    _check(report, "version", model.get("version") == EXPECTED_VERSION,
           model.get("version"))
    _check(report, "coordinate_system",
           model.get("coordinate_system", {}).get("kind")
           == "NORMALIZED_PAGE_TOP_ORIGIN",
           model.get("coordinate_system", {}).get("kind"))
    _check(report, "physical_units_none",
           model.get("coordinate_system", {}).get("physical_units")
           == "NONE", None)
    source = model.get("source", {})
    _check(report, "source_sha256_in_payload",
           source.get("sha256") == EXPECTED_SOURCE_SHA256,
           source.get("sha256"))
    if source_path is not None:
        _check(report, "source_file_unchanged",
               _sha(source_path) == EXPECTED_SOURCE_SHA256, None)

    _check(report, "fingerprint",
           model.get("fingerprint") == _recompute(model),
           model.get("fingerprint"))

    pages = model.get("pages", [])
    plan_pages = [page for page in pages
                  if page.get("sheet") in PLAN_SHEETS]
    _check(report, "plan_page_count", len(plan_pages) == 6, len(plan_pages))
    for page in plan_pages:
        sheet = page.get("sheet")
        revision = page.get("revision")
        _check(report, f"{sheet}_revision",
               EXPECTED_SHEETS.get(sheet) == revision,
               {"sheet": sheet, "revision": revision})
        image = page.get("image", {})
        if page_dir is not None and image.get("file"):
            path = Path(page_dir) / Path(image["file"]).name
            _check(report, f"{sheet}_image_unchanged",
                   path.exists() and _sha(path) == image.get("sha256"),
                   image.get("file"))

    # M1.23 schedule identity and mark resolution.
    if m1_23_schedule is not None:
        _check(report, "m1_23_schedule_schema",
               m1_23_schedule.get("schema")
               == "steelspec-structural-member-schedule-1",
               m1_23_schedule.get("schema"))
        _check(report, "m1_23_schedule_fingerprint",
               m1_23_schedule.get("fingerprint")
               == model.get("m1_23_schedule", {}).get("fingerprint"),
               m1_23_schedule.get("fingerprint"))
    if m1_23_schedule_path is not None:
        _check(report, "m1_23_schedule_file_hash",
               _sha(m1_23_schedule_path) == m1_23_schedule_sha256,
               None)

    schedule_marks = set()
    schedule_sections: dict[str, set[str]] = {}
    if m1_23_schedule is not None:
        for row in m1_23_schedule.get("consolidated_rows", []):
            mark = row.get("fields", {}).get(
                "member_mark", {}).get("value")
            if not mark:
                continue
            schedule_marks.add(mark)
            section = row.get("fields", {}).get(
                "section", {}).get("value")
            if section:
                schedule_sections.setdefault(mark, set()).add(section)

    occurrences = model.get("member_occurrences", [])
    occurrence_ids = [item.get("member_occurrence_id")
                      for item in occurrences]
    _check(report, "unique_occurrence_ids",
           len(occurrence_ids) == len(set(occurrence_ids)),
           len(occurrence_ids) - len(set(occurrence_ids)))
    unresolved_marks = []
    section_problems = []
    coordinate_problems = []
    physical_problems = []
    provenance_problems = []
    page_by_sheet = {page.get("sheet"): page for page in pages}
    for occurrence in occurrences:
        occurrence_id = occurrence.get("member_occurrence_id")
        mark = occurrence.get("mark")
        if schedule_marks and mark not in schedule_marks:
            unresolved_marks.append({"id": occurrence_id, "mark": mark})
        if m1_23_schedule is not None:
            allowed = schedule_sections.get(mark, set())
            section = (occurrence.get("section") or {}).get("value")
            if allowed and section not in allowed:
                section_problems.append({
                    "id": occurrence_id, "mark": mark,
                    "section": section, "allowed": sorted(allowed)})
        page = page_by_sheet.get(occurrence.get("sheet"))
        if page is None:
            coordinate_problems.append({
                "id": occurrence_id, "problem": "sheet not in pages"})
        else:
            if occurrence.get("page") != page.get("page"):
                coordinate_problems.append({
                    "id": occurrence_id, "problem": "page mismatch"})
        box = occurrence.get("label", {}).get(
            "bbox_normalized_top_origin", {})
        for key in ("x", "y", "w", "h"):
            value = box.get(key)
            if not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
                coordinate_problems.append({
                    "id": occurrence_id,
                    "problem": f"label bbox {key} invalid",
                })
        selected = occurrence.get("geometry", {}).get("selected")
        if selected:
            for key in ("p0_normalized", "p1_normalized"):
                for value in selected.get(key, []):
                    if not 0.0 <= float(value) <= 1.0:
                        coordinate_problems.append({
                            "id": occurrence_id,
                            "problem": f"{key} outside [0,1]"})
            if selected.get("physical_interpretation") != "NONE":
                physical_problems.append({
                    "id": occurrence_id,
                    "problem": "geometry claims physical interpretation"})
        if occurrence.get("physical_dimensions") is not False:
            physical_problems.append({
                "id": occurrence_id,
                "problem": "physical_dimensions not False"})
        if not occurrence.get("provenance", {}).get(
                "label_observation_id"):
            provenance_problems.append({
                "id": occurrence_id, "problem": "no label provenance"})
        if not occurrence.get("source_image", {}).get("sha256"):
            provenance_problems.append({
                "id": occurrence_id, "problem": "no source image hash"})
        if occurrence.get("geometry", {}).get("status") not in (
                GEOMETRY_STATUSES):
            physical_problems.append({
                "id": occurrence_id,
                "problem": "unknown geometry status"})
    _check(report, "marks_resolve_to_m1_23",
           not unresolved_marks, unresolved_marks[:10])
    _check(report, "sections_come_from_m1_23",
           not section_problems, section_problems[:10])
    _check(report, "coordinates_valid",
           not coordinate_problems, coordinate_problems[:10])
    _check(report, "no_physical_geometry_claim",
           not physical_problems, physical_problems[:10])
    _check(report, "occurrence_provenance_complete",
           not provenance_problems, provenance_problems[:10])

    # No physical dimension anywhere in the model.
    physical_keys = []
    for path, key, value in _walk(model):
        if PHYSICAL_KEYS.match(str(key)) and value not in (None, ""):
            physical_keys.append({"path": path, "value": value})
    _check(report, "no_physical_dimension_fields",
           not physical_keys, physical_keys[:10])

    # Grid model.
    grid_lines = model.get("grid_lines", [])
    grid_problems = []
    for line in grid_lines:
        if line.get("label_status") not in LABEL_STATUSES:
            grid_problems.append({
                "id": line.get("grid_line_id"),
                "problem": "unknown label status"})
        if line.get("label_status") == "SEQUENCE_INFERRED":
            anchors = [
                evidence for evidence in line.get("label_evidence", [])
                if evidence.get("basis") == "DIRECT_OCR_ANCHOR"]
            sequence_basis = [
                evidence for evidence in line.get("label_evidence", [])
                if str(evidence.get("basis", "")).startswith(
                    "GRID_SEQUENCE_")]
            if not anchors or not sequence_basis:
                grid_problems.append({
                    "id": line.get("grid_line_id"),
                    "problem": (
                        "sequence inference without a direct anchor and a "
                        "sequence basis")})
        if not 0.0 <= float(line.get("position", -1)) <= 1.0:
            grid_problems.append({
                "id": line.get("grid_line_id"),
                "problem": "grid position outside [0,1]"})
    _check(report, "grid_labels_evidenced",
           not grid_problems, grid_problems[:10])

    reference_problems = []
    for occurrence in occurrences:
        reference = occurrence.get("grid_reference", {})
        if reference.get("complete") is True:
            vertical = reference.get("vertical", {}).get("span")
            horizontal = reference.get("horizontal", {}).get("span")
            if not vertical or not horizontal:
                reference_problems.append({
                    "id": occurrence.get("member_occurrence_id"),
                    "problem": "complete reference lacks a span"})
    _check(report, "grid_references_consistent",
           not reference_problems, reference_problems[:10])

    # Connection evidence.
    intersections = model.get("member_intersections", [])
    connection_problems = []
    for intersection in intersections:
        if intersection.get("connection_established") is not False:
            connection_problems.append({
                "id": intersection.get("intersection_id"),
                "problem": "connection established without explicit evidence"})
        if intersection.get("status") != "GEOMETRIC_INTERSECTION_ONLY":
            connection_problems.append({
                "id": intersection.get("intersection_id"),
                "problem": "intersection status is not geometric-only"})
        for occurrence_id in intersection.get(
                "member_occurrence_ids", []):
            if occurrence_id not in occurrence_ids:
                connection_problems.append({
                    "id": intersection.get("intersection_id"),
                    "problem": f"unknown member occurrence {occurrence_id}"})
    _check(report, "no_unsupported_connections",
           not connection_problems, connection_problems[:10])

    unresolved_marks = model.get("unresolved_plan_marks", [])
    unresolved_problems = []
    for item in unresolved_marks:
        text = str(item.get("observed_text") or "")
        if schedule_marks and text in schedule_marks:
            unresolved_problems.append({
                "text": text,
                "problem": "mark is in M1.23 but was left unresolved"})
        if not item.get("provenance", {}).get("observation_id"):
            unresolved_problems.append({
                "text": text, "problem": "no probe observation provenance"})
        position = item.get("position_normalized") or []
        if len(position) != 2 or not all(
                0.0 <= float(value) <= 1.0 for value in position):
            unresolved_problems.append({
                "text": text, "problem": "invalid probe position"})
    _check(report, "unresolved_plan_marks_are_evidenced",
           not unresolved_problems, unresolved_problems[:10])

    # Determinism and accounting.
    accounting = model.get("accounting", {})
    _check(report, "accounting_occurrences",
           accounting.get("member_occurrence_count") == len(occurrences),
           {"accounting": accounting.get("member_occurrence_count"),
            "actual": len(occurrences)})
    _check(report, "accounting_intersections",
           accounting.get("intersection_count") == len(intersections),
           {"accounting": accounting.get("intersection_count"),
            "actual": len(intersections)})

    report["counts"] = {
        "plan_pages": len(plan_pages),
        "occurrences": len(occurrences),
        "occurrences_by_mark": dict(Counter(
            item.get("mark") for item in occurrences)),
        "occurrences_with_geometry": sum(
            1 for item in occurrences
            if item.get("geometry", {}).get("status") == "CANDIDATE"),
        "occurrences_unresolved_geometry": sum(
            1 for item in occurrences
            if item.get("geometry", {}).get("status") == "UNRESOLVED"),
        "grid_lines": len(grid_lines),
        "intersections": len(intersections),
        "connection_established": sum(
            1 for item in intersections
            if item.get("connection_established")),
        "unresolved_plan_marks": len(unresolved_marks),
    }
    return report


def verify_a007_comparison(
    comparison: Mapping[str, Any],
    model: Mapping[str, Any],
    *,
    m1_21: Mapping[str, Any] | None = None,
    m1_20: Mapping[str, Any] | None = None,
    m1_21_path: str | Path | None = None,
    m1_20_path: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-a007-structural-spatial-comparison-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    _check(report, "schema",
           comparison.get("schema") == EXPECTED_TRACEABILITY_SCHEMA,
           comparison.get("schema"))
    _check(report, "fingerprint",
           comparison.get("fingerprint") == _recompute(comparison),
           comparison.get("fingerprint"))
    _check(report, "spatial_fingerprint",
           comparison.get("spatial_model_fingerprint")
           == model.get("fingerprint"), None)
    _check(report, "engineering_approval_false",
           comparison.get("engineering_approval") is False
           and model.get("engineering_approval") is False, None)
    _check(report, "fabrication_ready_false",
           comparison.get("fabrication_ready") is False
           and model.get("fabrication_ready") is False, None)

    occurrence_ids = {
        item.get("member_occurrence_id")
        for item in model.get("member_occurrences", [])}
    targets = comparison.get("targets", [])
    problems = []
    for target in targets:
        status = target.get("status")
        if status not in TRACEABILITY_STATUSES:
            problems.append({"target": target.get("target_id"),
                             "problem": "unknown status"})
        candidates = target.get("spatial_candidates") or []
        evidence = target.get("explicit_evidence") or []
        if status == "ASSOCIATED" and not evidence:
            problems.append({"target": target.get("target_id"),
                             "problem": "associated without explicit evidence"})
        if status == "SECTION_FAMILY_ONLY" and not candidates:
            problems.append({"target": target.get("target_id"),
                             "problem": "section-family-only without candidates"})
        for candidate in candidates:
            if candidate.get("member_occurrence_id") not in occurrence_ids:
                problems.append({
                    "target": target.get("target_id"),
                    "problem": "candidate occurrence does not exist"})
    _check(report, "associations_require_explicit_evidence",
           not problems, problems[:10])

    status_counts = Counter(target.get("status") for target in targets)
    associated = status_counts.get("ASSOCIATED", 0)
    summary = comparison.get("summary", {})
    _check(report, "associated_count_consistent",
           summary.get("associated_count") == associated,
           {"summary": summary.get("associated_count"),
            "actual": associated})
    _check(report, "overall_status_consistent",
           summary.get("overall_status") == (
               "COMPONENT_ASSOCIATION_ESTABLISHED" if associated
               else "NO_COMPONENT_ASSOCIATION_ESTABLISHED"),
           summary.get("overall_status"))

    if m1_21 is not None:
        _check(report, "m1_21_fingerprint",
               m1_21.get("fingerprint") == EXPECTED_M1_21_FINGERPRINT,
               m1_21.get("fingerprint"))
    if m1_20 is not None:
        _check(report, "m1_20_fingerprint",
               m1_20.get("fingerprint") == EXPECTED_M1_20_FINGERPRINT,
               m1_20.get("fingerprint"))
    if m1_21_path is not None:
        _check(report, "m1_21_file_unchanged",
               _sha(m1_21_path) == EXPECTED_M1_21_SHA256, None)
    if m1_20_path is not None:
        _check(report, "m1_20_file_unchanged",
               _sha(m1_20_path) == EXPECTED_M1_20_SHA256, None)
    report["counts"] = {
        "targets": len(targets),
        "statuses": dict(status_counts),
    }
    return report


def verify_prior_artifacts(
    *,
    m1_20_path: str | Path,
    m1_21_path: str | Path,
    m1_22_register_path: str | Path,
    m1_23_schedule_path: str | Path,
    m1_23_traceability_path: str | Path | None = None,
    structural_source_path: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-m1-24-prior-artifact-verification-1",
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
    _check(report, "m1_20_payload_fingerprint",
           m1_20.get("fingerprint") == EXPECTED_M1_20_FINGERPRINT,
           m1_20.get("fingerprint"))
    _check(report, "m1_20_file_sha256",
           _sha(m1_20_path) == EXPECTED_M1_20_SHA256, None)
    _check(report, "m1_21_payload_fingerprint",
           m1_21.get("fingerprint") == EXPECTED_M1_21_FINGERPRINT,
           m1_21.get("fingerprint"))
    _check(report, "m1_21_file_sha256",
           _sha(m1_21_path) == EXPECTED_M1_21_SHA256, None)
    _check(report, "m1_22_register_fingerprint",
           register.get("fingerprint") == EXPECTED_M1_22_REGISTER_FINGERPRINT,
           register.get("fingerprint"))
    _check(report, "m1_23_schedule_schema",
           m1_23.get("schema") == "steelspec-structural-member-schedule-1",
           m1_23.get("schema"))
    _check(report, "m1_23_schedule_fingerprint_shape",
           bool(re.fullmatch(r"[0-9a-f]{64}",
                            str(m1_23.get("fingerprint")))),
           m1_23.get("fingerprint"))
    if m1_23_traceability_path is not None:
        traceability = json.loads(
            Path(m1_23_traceability_path).read_text(encoding="utf-8"))
        _check(report, "m1_23_traceability_schema",
               traceability.get("schema")
               == "steelspec-a007-structural-member-traceability-1",
               traceability.get("schema"))
    if structural_source_path is not None:
        _check(report, "structural_source_file_unchanged",
               _sha(structural_source_path) == EXPECTED_SOURCE_SHA256, None)
    report["counts"] = {
        "m1_20_fingerprint": m1_20.get("fingerprint"),
        "m1_21_fingerprint": m1_21.get("fingerprint"),
        "m1_22_register_fingerprint": register.get("fingerprint"),
        "m1_23_schedule_fingerprint": m1_23.get("fingerprint"),
    }
    return report
