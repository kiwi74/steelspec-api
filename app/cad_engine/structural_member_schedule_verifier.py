"""M1.23 — INDEPENDENT verifier for the structural member schedule package.

This module does not import the extraction module.  It re-reads the produced
JSON, the OCR corpora and the frozen inputs, and checks the claims the
extraction makes:

  * no asserted mark is absent from the observation it cites;
  * no asserted section is absent from the description it cites;
  * no length, quantity, material grade or grid/location is asserted at all
    by this capability (the observed schedules have no such columns);
  * a consolidated mark is supported by a direct reading on a sheet it names;
  * an A007 target is never labelled ASSOCIATED without explicit evidence,
    and a section-family-only finding remains labelled as such;
  * the frozen A007 and structural evidence files are unchanged.

It writes nothing.  The caller owns the report.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "EXPECTED_SOURCE_SHA256",
    "EXPECTED_M1_20_FINGERPRINT",
    "EXPECTED_M1_21_FINGERPRINT",
    "EXPECTED_M1_22_REGISTER_FINGERPRINT",
    "EXPECTED_SHEETS",
    "verify_schedule",
    "verify_traceability",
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
EXPECTED_SCHEMA = "steelspec-structural-member-schedule-1"
EXPECTED_VERSION = "1.0.0"
EXPECTED_TRACEABILITY_SCHEMA = (
    "steelspec-a007-structural-member-traceability-1")
EXPECTED_SHEETS = {
    "S001": "05.16", "S100": "F", "S101": "F", "S102": "F", "S103": "F",
    "S104": "F", "S105": "F", "S301": "F", "S302": "E", "S303": "D",
    "S401": "E", "S402": "B",
}
FIELD_STATUSES = {
    "OBSERVED", "NOT_OBSERVED", "AMBIGUOUS", "CONFLICTED",
    "NOT_PRESENT_IN_SCHEDULE", "UNPARSED",
}
ROW_STATUSES = {"EXTRACTED", "PARTIAL", "AMBIGUOUS", "CONFLICTED"}
TRACEABILITY_STATUSES = {
    "ASSOCIATED", "SECTION_FAMILY_ONLY", "NO_ASSOCIATION_ESTABLISHED",
    "UNRESOLVED",
}
MARK_RE = re.compile(r"^[A-Z]{1,3}\d{1,3}$")


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _canonical(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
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


def _normalise(text: Any) -> str:
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.translate(str.maketrans({
        "×": "X", "✕": "X", "⨯": "X",
        "Х": "X", "х": "X",
        "М": "M", "м": "M",
        "О": "O", "о": "O",
        "Ø": "0", "ø": "0",
        "–": "-", "—": "-", "−": "-",
    }))
    value = value.upper()
    value = value.replace("°", "0")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def build_ocr_index(
    corpora: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[int, list[dict[str, Any]]]:
    """Index OCR observations by page.

    ``corpora`` maps a label (for example ``"100dpi"``) to a list of
    ``{"page": int, "payload": {...}}`` entries.  The verifier keeps the raw
    text, the normalised text and the observation index; it never trusts a
    citation it cannot find here.
    """
    index: dict[int, list[dict[str, Any]]] = {}
    for label, pages in corpora.items():
        for entry in pages:
            page = int(entry["page"])
            payload = entry["payload"]
            bucket = index.setdefault(page, [])
            for observation_index, item in enumerate(
                    payload.get("observations", [])):
                text = str(item.get("text", ""))
                bucket.append({
                    "scale": label,
                    "index": observation_index,
                    "text": text,
                    "normalized_text": _normalise(text),
                })
    return index


def _observation_ids_for_page(page: int, index: Mapping[int, Sequence]) -> set:
    return {
        f"p{page:02d}-{item['scale']}-{item['index']:04d}"
        for item in index.get(page, [])
    }


def verify_schedule(
    schedule: Mapping[str, Any],
    *,
    ocr_index: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
    source_path: str | Path | None = None,
    prior_page_dir: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-structural-member-schedule-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    _check(report, "schema", schedule.get("schema") == EXPECTED_SCHEMA,
           schedule.get("schema"))
    _check(report, "version", schedule.get("version") == EXPECTED_VERSION,
           schedule.get("version"))
    source = schedule.get("source", {})
    _check(report, "source_sha256_in_payload",
           source.get("sha256") == EXPECTED_SOURCE_SHA256,
           source.get("sha256"))
    if source_path is not None:
        _check(report, "source_file_unchanged",
               _sha(source_path) == EXPECTED_SOURCE_SHA256, None)

    pages = schedule.get("pages", [])
    _check(report, "page_count", len(pages) == 13, len(pages))
    sheet_map = {page.get("sheet"): page.get("revision")
                 for page in pages if page.get("sheet")}
    _check(report, "sheet_identities_and_revisions",
           sheet_map == EXPECTED_SHEETS, sheet_map)
    for page in pages:
        if page.get("identity_status") == "OBSERVED_CONFLICT":
            _check(report, f"page_{page.get('page')}_identity",
                   False, "observed sheet conflicts with the manifest")
    if prior_page_dir is not None:
        missing = []
        for page in pages:
            image = page.get("page_image")
            expected = page.get("page_image_sha256")
            if not image or not expected:
                continue
            path = Path(prior_page_dir) / Path(image).name
            if not path.exists() or _sha(path) != expected:
                missing.append(page.get("page"))
        _check(report, "prior_page_images_unchanged", not missing, missing)

    _check(report, "fingerprint",
           schedule.get("fingerprint") == _recompute(schedule),
           schedule.get("fingerprint"))

    rows = schedule.get("rows", [])
    consolidated = schedule.get("consolidated_rows", [])
    _check(report, "row_statuses",
           all(row.get("status") in ROW_STATUSES for row in rows),
           sorted({row.get("status") for row in rows}))
    _check(report, "field_statuses",
           all(field.get("status") in FIELD_STATUSES
               for row in rows
               for field in row.get("fields", {}).values()),
           None)

    row_ids = [row.get("row_id") for row in rows]
    _check(report, "unique_row_ids",
           len(row_ids) == len(set(row_ids)), len(row_ids) - len(set(row_ids)))
    _check(report, "row_evidence_present",
           all(row.get("observed_text") for row in rows),
           sum(1 for row in rows if not row.get("observed_text")))

    # No manufactured values: this capability does not evidence these fields.
    manufactured = []
    for row in rows:
        for name in ("length_mm", "quantity", "material_grade",
                     "grid_location"):
            if row.get("fields", {}).get(name, {}).get("value") is not None:
                manufactured.append({"row_id": row.get("row_id"),
                                     "field": name})
    _check(report, "no_manufactured_length_quantity_grade_grid",
           not manufactured, manufactured)

    # Every mark and section a row asserts must be traceable to its own text.
    untraceable_marks = []
    untraceable_sections = []
    missing_observations = []
    unresolved_problems = []
    for row in rows:
        page = row.get("page")
        if ocr_index is not None:
            known_ids = _observation_ids_for_page(page, ocr_index)
            for item in row.get("observed_text", []):
                if item.get("observation_id") not in known_ids:
                    missing_observations.append(item.get("observation_id"))
        for name in row.get("unresolved_fields", []):
            field = row.get("fields", {}).get(name, {})
            if field.get("value") is not None:
                unresolved_problems.append({
                    "row_id": row.get("row_id"), "field": name,
                    "problem": "unresolved marker on a populated field"})
        mark_field = row.get("fields", {}).get("member_mark", {})
        mark_value = mark_field.get("value")
        if mark_value is not None:
            observed_values = {
                item.get("value") for item in mark_field.get("observed", [])}
            if mark_value not in observed_values:
                untraceable_marks.append({
                    "row_id": row.get("row_id"), "value": mark_value})
        section = row.get("fields", {}).get("section", {})
        for component in section.get("components", []):
            designation = _normalise(component.get("designation"))
            haystack = " ".join(
                _normalise(item.get("text"))
                for item in row.get("observed_text", []))
            if designation and designation not in haystack:
                # Accept the compact form ("180X6PL" appears as "180x6 PL").
                compact = re.sub(r"[^A-Z0-9]", "", designation)
                compact_haystack = re.sub(
                    r"[^A-Z0-9]", "", haystack)
                if compact not in compact_haystack:
                    untraceable_sections.append({
                        "row_id": row.get("row_id"),
                        "designation": designation})
    _check(report, "row_observations_exist_in_corpus",
           not missing_observations,
           missing_observations[:10])
    _check(report, "asserted_marks_are_observed",
           not untraceable_marks, untraceable_marks[:10])
    _check(report, "asserted_sections_are_observed",
           not untraceable_sections, untraceable_sections[:10])
    _check(report, "unresolved_fields_are_null",
           not unresolved_problems, unresolved_problems[:10])

    # Consolidated rows must cite a real source row and, if they assert a
    # mark, that mark must appear in their evidence.
    source_row_ids = set(row_ids)
    consolidated_problems = []
    for row in consolidated:
        source_rows = row.get("source_rows", [])
        if not source_rows:
            consolidated_problems.append(
                {"row_id": row.get("consolidated_row_id"),
                 "problem": "no source rows"})
        for source_row in source_rows:
            if source_row not in source_row_ids:
                consolidated_problems.append({
                    "row_id": row.get("consolidated_row_id"),
                    "problem": f"unknown source row {source_row}"})
        mark_field = row.get("fields", {}).get("member_mark", {})
        value = mark_field.get("value")
        if value is not None:
            evidence_values = {
                item.get("value") for item in mark_field.get("evidence", [])}
            if value not in evidence_values:
                consolidated_problems.append({
                    "row_id": row.get("consolidated_row_id"),
                    "problem": f"asserted mark {value} absent from evidence"})
        if row.get("status") not in ROW_STATUSES:
            consolidated_problems.append({
                "row_id": row.get("consolidated_row_id"),
                "problem": "unknown status"})
        for name in ("length_mm", "quantity", "material_grade",
                     "grid_location"):
            if row.get("fields", {}).get(name, {}).get("value") is not None:
                consolidated_problems.append({
                    "row_id": row.get("consolidated_row_id"),
                    "problem": f"manufactured {name}"})
    _check(report, "consolidated_rows_supported",
           not consolidated_problems, consolidated_problems[:10])

    accounting = schedule.get("accounting", {})
    counts = {
        "rows": len(rows),
        "consolidated_rows": len(consolidated),
        "rows_with_mark": sum(
            1 for row in rows
            if row.get("fields", {}).get("member_mark", {}).get("value")),
        "rows_by_status": dict(Counter(row.get("status") for row in rows)),
        "consolidated_rows_with_mark": sum(
            1 for row in consolidated
            if row.get("fields", {}).get("member_mark", {}).get("value")),
    }
    _check(report, "accounting_row_count",
           accounting.get("row_count") == len(rows),
           {"accounting": accounting.get("row_count"), "actual": len(rows)})
    _check(report, "accounting_consolidated_count",
           accounting.get("consolidated_row_count") == len(consolidated),
           {"accounting": accounting.get("consolidated_row_count"),
            "actual": len(consolidated)})
    report["counts"] = counts
    return report


def verify_traceability(
    traceability: Mapping[str, Any],
    schedule: Mapping[str, Any],
    *,
    structural_search: Mapping[str, Any] | None = None,
    a007_component_model: Mapping[str, Any] | None = None,
    a007_interpretation: Mapping[str, Any] | None = None,
    a007_component_model_path: str | Path | None = None,
    a007_interpretation_path: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-a007-structural-member-traceability-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    _check(report, "schema",
           traceability.get("schema") == EXPECTED_TRACEABILITY_SCHEMA,
           traceability.get("schema"))
    _check(report, "fingerprint",
           traceability.get("fingerprint") == _recompute(traceability),
           traceability.get("fingerprint"))
    _check(report, "structural_schedule_fingerprint",
           traceability.get("structural_schedule", {}).get("fingerprint")
           == schedule.get("fingerprint"), None)
    _check(report, "engineering_approval_false",
           traceability.get("engineering_approval") is False
           and schedule.get("engineering_approval") is False, None)
    _check(report, "fabrication_ready_false",
           traceability.get("fabrication_ready") is False
           and schedule.get("fabrication_ready") is False, None)

    structural_marks = {
        row.get("fields", {}).get("member_mark", {}).get("value")
        for row in schedule.get("consolidated_rows", [])
    } - {None}
    consolidated_by_id = {
        row.get("consolidated_row_id"): row
        for row in schedule.get("consolidated_rows", [])}

    targets = traceability.get("targets", [])
    status_counts = Counter(target.get("status") for target in targets)
    _check(report, "target_statuses_known",
           all(target.get("status") in TRACEABILITY_STATUSES
               for target in targets),
           sorted(status_counts))

    association_problems = []
    for target in targets:
        status = target.get("status")
        evidence = target.get("explicit_evidence") or []
        candidates = target.get("structural_candidates") or []
        if status == "ASSOCIATED" and not evidence:
            association_problems.append({
                "target_id": target.get("target_id"),
                "problem": "ASSOCIATED without explicit evidence"})
        if status == "SECTION_FAMILY_ONLY" and not candidates:
            association_problems.append({
                "target_id": target.get("target_id"),
                "problem": "SECTION_FAMILY_ONLY without candidates"})
        if status == "SECTION_FAMILY_ONLY" and evidence:
            association_problems.append({
                "target_id": target.get("target_id"),
                "problem": "section-family-only target carries explicit evidence"})
        for candidate in candidates:
            source_row = consolidated_by_id.get(candidate.get("row_id"))
            if source_row is None:
                association_problems.append({
                    "target_id": target.get("target_id"),
                    "problem": (
                        f"candidate row {candidate.get('row_id')!r} does not "
                        "exist in the consolidated schedule")})
                continue
            source_mark = source_row.get("fields", {}).get(
                "member_mark", {}).get("value")
            source_section = source_row.get("fields", {}).get(
                "section", {}).get("value")
            if candidate.get("mark") != source_mark \
                    or candidate.get("designation") != source_section:
                association_problems.append({
                    "target_id": target.get("target_id"),
                    "problem": (
                        "candidate does not match its source row: "
                        f"{candidate.get('mark')}/{candidate.get('designation')}"
                        f" vs {source_mark}/{source_section}")})
        a007_mark = target.get("a007", {}).get("mark")
        if a007_mark in structural_marks:
            association_problems.append({
                "target_id": target.get("target_id"),
                "problem": f"A007 mark {a007_mark} appears as a structural mark"})
    _check(report, "associations_require_explicit_evidence",
           not association_problems, association_problems[:10])

    summary = traceability.get("summary", {})
    associated = status_counts.get("ASSOCIATED", 0)
    _check(report, "associated_count_consistent",
           summary.get("associated_count") == associated,
           {"summary": summary.get("associated_count"),
            "actual": associated})
    _check(report, "overall_status_consistent",
           (summary.get("overall_status")
            == ("COMPONENT_ASSOCIATION_ESTABLISHED" if associated
                else "NO_COMPONENT_ASSOCIATION_ESTABLISHED")),
           summary.get("overall_status"))

    # The A007 marks and dimensions must not be claimed present when the
    # independent corpus search found no hit.
    if structural_search is not None:
        hit_counts = structural_search.get("hit_counts", {})
        a007_keys = ("006X", "032X", "035X", "PL013", "PL022", "PL026",
                     "PL027", "PL038", "7821", "7645", "2772", "2777",
                     "200X75PFC")
        found = {key: hit_counts.get(key, 0) for key in a007_keys}
        _check(report, "a007_marks_and_dimensions_absent_from_corpus",
               all(count == 0 for count in found.values()), found)
        report["counts"]["a007_corpus_hits"] = found
        report["counts"]["structural_200PFC_hits"] = hit_counts.get(
            "200PFC", 0)

    if a007_component_model is not None:
        _check(report, "m1_21_fingerprint",
               a007_component_model.get("fingerprint")
               == EXPECTED_M1_21_FINGERPRINT,
               a007_component_model.get("fingerprint"))
    if a007_interpretation is not None:
        _check(report, "m1_20_fingerprint",
               a007_interpretation.get("fingerprint")
               == EXPECTED_M1_20_FINGERPRINT,
               a007_interpretation.get("fingerprint"))
    if a007_component_model_path is not None:
        _check(report, "m1_21_file_unchanged",
               _sha(a007_component_model_path) == EXPECTED_M1_21_SHA256, None)
    if a007_interpretation_path is not None:
        _check(report, "m1_20_file_unchanged",
               _sha(a007_interpretation_path) == EXPECTED_M1_20_SHA256, None)

    report["counts"].update({
        "target_count": len(targets),
        "target_statuses": dict(status_counts),
        "structural_mark_count": len(structural_marks),
    })
    return report


def verify_prior_artifacts(
    *,
    m1_21_path: str | Path,
    m1_20_path: str | Path,
    m1_22_register_path: str | Path,
    m1_22_source_manifest_path: str | Path | None = None,
    structural_source_path: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-m1-23-prior-artifact-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "notes": [],
    }
    m1_21 = json.loads(Path(m1_21_path).read_text(encoding="utf-8"))
    m1_20 = json.loads(Path(m1_20_path).read_text(encoding="utf-8"))
    register = json.loads(
        Path(m1_22_register_path).read_text(encoding="utf-8"))
    _check(report, "m1_21_payload_fingerprint",
           m1_21.get("fingerprint") == EXPECTED_M1_21_FINGERPRINT,
           m1_21.get("fingerprint"))
    _check(report, "m1_21_file_sha256",
           _sha(m1_21_path) == EXPECTED_M1_21_SHA256, None)
    _check(report, "m1_20_payload_fingerprint",
           m1_20.get("fingerprint") == EXPECTED_M1_20_FINGERPRINT,
           m1_20.get("fingerprint"))
    _check(report, "m1_20_file_sha256",
           _sha(m1_20_path) == EXPECTED_M1_20_SHA256, None)
    _check(report, "m1_22_register_fingerprint",
           register.get("fingerprint") == EXPECTED_M1_22_REGISTER_FINGERPRINT,
           register.get("fingerprint"))
    if m1_22_source_manifest_path is not None:
        manifest = json.loads(
            Path(m1_22_source_manifest_path).read_text(encoding="utf-8"))
        _check(report, "structural_source_manifest_sha256",
               manifest.get("sha256") == EXPECTED_SOURCE_SHA256,
               manifest.get("sha256"))
    if structural_source_path is not None:
        _check(report, "structural_source_file_unchanged",
               _sha(structural_source_path) == EXPECTED_SOURCE_SHA256, None)
    report["counts"] = {
        "m1_20_fingerprint": m1_20.get("fingerprint"),
        "m1_21_fingerprint": m1_21.get("fingerprint"),
        "m1_22_register_fingerprint": register.get("fingerprint"),
    }
    return report
