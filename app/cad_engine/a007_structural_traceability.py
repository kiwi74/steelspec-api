"""M1.22 — A007-to-structural-design evidence traceability verifier.

This milestone is a READ-ONLY evidence investigation.  The structural drawing file
is a 13-page raster set with no text layer; observations are made from rendered pages
and a macOS Vision OCR finding aid.  This module defines the evidence vocabulary,
loads the OCR corpus, and independently verifies the traceability register produced
under /tmp/m1_22/.  It does not generate fabrication geometry and does not modify any
prior milestone.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "SCHEMA",
    "VERSION",
    "SOURCE_SHA256",
    "M1_20_FINGERPRINT",
    "M1_21_FINGERPRINT",
    "EVIDENCE_CATEGORIES",
    "EVIDENCE_CLASSES",
    "ASSOCIATION_STATUSES",
    "CONFIDENCE_LEVELS",
    "load_ocr_corpus",
    "search_ocr",
    "register_fingerprint",
    "verify_traceability_register",
]

SCHEMA = "steelspec-a007-structural-traceability-1"
VERSION = "1.0.0"
SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
M1_20_FINGERPRINT = (
    "743c86cc5e05f8031abe0b771c1cdd827457e6fa8743123e0d41fb51edd17742")
M1_21_FINGERPRINT = (
    "1de50cb15ca4d8d68e924151502ed53b22ba9ce27c4852b9f3ccc46f20ebeee6")
EXPECTED_PAGE_COUNT = 13
EXPECTED_SHEETS = {
    "S001": "05.16", "S100": "F", "S101": "F", "S102": "F", "S103": "F",
    "S104": "F", "S105": "F", "S301": "F", "S302": "E", "S303": "D",
    "S401": "E", "S402": "B",
}
EVIDENCE_CATEGORIES = (
    "STRUCTURAL_DESIGN_EVIDENCE",
    "FABRICATION_REPRODUCTION_EVIDENCE",
    "CROSS_DOCUMENT_ASSOCIATION",
    "UNRESOLVED",
)
EVIDENCE_CLASSES = (
    "DIRECT_OBSERVATION",
    "ABSENCE_OBSERVATION",
    "SECTION_FAMILY_COMPARISON",
    "TEXT_PHRASE_SIMILARITY",
    "PRIOR_REVIEW_EVIDENCE",
    "OCR_LIMITATION",
    "UNRESOLVED_EVIDENCE",
)
ASSOCIATION_STATUSES = (
    "NO_ASSOCIATION_ESTABLISHED",
    "SECTION_FAMILY_ONLY",
    "ANNOTATION_TEXT_SIMILARITY_ONLY",
    "UNRESOLVED",
)
CONFIDENCE_LEVELS = ("HIGH", "MODERATE", "LOW", "UNRESOLVED")
A007_MARK_PATTERNS = {
    "006X": r"[0O]{2}6\s*[Xx]",
    "032X": r"0\s*3\s*2\s*[Xx]",
    "035X": r"0\s*3\s*5\s*[Xx]",
    "PL013": r"P\s*L\s*0?13\b",
    "PL022": r"P\s*L\s*0?22\b",
    "PL026": r"P\s*L\s*0?26\b",
    "PL027": r"P\s*L\s*0?27\b",
    "PL038": r"P\s*L\s*0?38\b",
    "7821": r"7\s*8\s*2\s*1",
    "7645": r"7\s*6\s*4\s*5",
    "2772": r"2\s*7\s*7\s*2",
    "2777": r"2\s*7\s*7\s*7",
    "105": r"(?<![A-Za-z0-9])105(?![A-Za-z0-9])",
    "88": r"(?<![A-Za-z0-9])88(?![A-Za-z0-9])",
    "200X75PFC": r"200\s*[Xx]\s*75\s*PFC",
}


def load_ocr_corpus(directory: str | Path) -> dict[str, Any]:
    """Load Vision OCR JSON files and return page text plus observation boxes."""
    corpus: dict[str, Any] = {}
    for path in sorted(Path(directory).glob("page-*.png.ocr.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        page = path.name.split(".")[0]
        corpus[page] = {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "width": data.get("width"),
            "height": data.get("height"),
            "observations": data.get("observations", []),
            "texts": [item.get("text", "")
                      for item in data.get("observations", [])],
        }
    return corpus


def search_ocr(corpus: Mapping[str, Any],
               patterns: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    results: dict[str, list[dict[str, Any]]] = {}
    for name, pattern in patterns.items():
        regex = re.compile(pattern)
        hits = []
        for page, data in corpus.items():
            for observation in data.get("observations", []):
                text = observation.get("text", "")
                if regex.search(text):
                    hits.append({"page": page, "text": text,
                                 "bbox_normalized": {
                                     "x": observation.get("x"),
                                     "y": observation.get("y"),
                                     "w": observation.get("w"),
                                     "h": observation.get("h")}})
        results[name] = hits
    return results


def register_fingerprint(register: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in register.items()
               if key != "fingerprint"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _check(report: dict[str, Any], name: str, passed: bool,
           detail: Any = None) -> None:
    report["checks"][name] = {"passed": bool(passed), "detail": detail}
    if not passed:
        report["passed"] = False


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_traceability_register(
        register: Mapping[str, Any],
        source_manifest: Mapping[str, Any],
        m1_21: Mapping[str, Any],
        ocr_corpus: Mapping[str, Any],
        *,
        source_path: str | Path | None = None,
        m1_20_path: str | Path | None = None,
        m1_21_path: str | Path | None = None,
        page_dir: str | Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "steelspec-a007-structural-traceability-verification-1",
        "passed": True,
        "checks": {},
        "counts": {},
        "ocr": {},
        "notes": [],
    }

    # Structural source identity.
    _check(report, "source_sha256",
           source_manifest.get("sha256") == SOURCE_SHA256,
           source_manifest.get("sha256"))
    _check(report, "page_count",
           source_manifest.get("page_count") == EXPECTED_PAGE_COUNT,
           source_manifest.get("page_count"))
    if source_path is not None:
        _check(report, "source_file_unchanged",
               _sha(source_path) == SOURCE_SHA256, None)
    pages = source_manifest.get("pages", [])
    _check(report, "page_manifest_count", len(pages) == EXPECTED_PAGE_COUNT,
           len(pages))
    sheet_map = {page.get("sheet"): page.get("revision") for page in pages
                 if page.get("sheet")}
    _check(report, "sheet_identities_and_revisions",
           sheet_map == EXPECTED_SHEETS, sheet_map)
    if page_dir is not None:
        page_errors = []
        for page in pages:
            image = page.get("page_image")
            if not image:
                continue
            path = Path(page_dir) / Path(image).name
            if not path.exists() or _sha(path) != page.get("page_image_sha256"):
                page_errors.append(page.get("page"))
        _check(report, "page_image_hashes", not page_errors, page_errors)

    # M1.21 target model.
    _check(report, "m1_21_fingerprint",
           m1_21.get("fingerprint") == M1_21_FINGERPRINT,
           m1_21.get("fingerprint"))
    if m1_21_path is not None:
        _check(report, "m1_21_file_unchanged",
               _sha(m1_21_path) == register["target_model"]["m1_21_file_sha256"],
               None)
    if m1_20_path is not None:
        _check(report, "m1_20_unchanged",
               _sha(m1_20_path) == register["target_model"]["m1_20_file_sha256"],
               None)
    component_ids = {item["component_id"]
                     for item in m1_21.get("components", [])}
    interface_ids = {item["interface_id"]
                     for item in m1_21.get("connection_interfaces", [])}
    plate_marks = {item["mark"]
                   for item in m1_21.get("unassigned_schedule_rows", [])}
    target_errors = []
    for association in register.get("associations", []):
        for target in association.get("target_ids", []):
            target_type = association.get("target_type")
            if target_type == "COMPONENT" and target not in component_ids:
                target_errors.append(target)
            elif target_type == "CONNECTION_INTERFACE" and target not in interface_ids:
                target_errors.append(target)
            elif target_type == "PLATE_SCHEDULE_MARK" and target not in plate_marks:
                target_errors.append(target)
    _check(report, "a007_target_ids_resolve", not target_errors,
           target_errors[:10])

    # Observations and references.
    observation_ids = {item["observation_id"]
                       for item in register.get("structural_observations", [])}
    observation_errors = []
    for association in register.get("associations", []):
        for observation_id in association.get("structural_observation_ids", []):
            if observation_id not in observation_ids:
                observation_errors.append(observation_id)
    _check(report, "structural_observation_refs", not observation_errors,
           observation_errors[:10])
    sheet_numbers = {page.get("sheet") for page in pages}
    sheet_errors = []
    for association in register.get("associations", []):
        for sheet in association.get("structural_sheets", []):
            if sheet.get("sheet") not in sheet_numbers:
                sheet_errors.append(sheet)
    _check(report, "structural_sheet_refs", not sheet_errors, sheet_errors[:10])

    # Association discipline.
    association_errors = []
    for association in register.get("associations", []):
        if association.get("category") not in EVIDENCE_CATEGORIES:
            association_errors.append({"id": association.get("association_id"),
                                       "reason": "category"})
        if association.get("status") not in ASSOCIATION_STATUSES:
            association_errors.append({"id": association.get("association_id"),
                                       "reason": "status"})
        if association.get("confidence") not in CONFIDENCE_LEVELS:
            association_errors.append({"id": association.get("association_id"),
                                       "reason": "confidence"})
        if not association.get("evidence_for") or not association.get("evidence_against"):
            association_errors.append({"id": association.get("association_id"),
                                       "reason": "missing evidence"})
        if association.get("status") in ("NO_ASSOCIATION_ESTABLISHED",
                                         "UNRESOLVED"):
            if not association.get("unresolved_questions"):
                association_errors.append({"id": association.get("association_id"),
                                           "reason": "missing unresolved questions"})
        if association.get("status") not in (
                "NO_ASSOCIATION_ESTABLISHED", "SECTION_FAMILY_ONLY",
                "ANNOTATION_TEXT_SIMILARITY_ONLY", "UNRESOLVED"):
            association_errors.append({"id": association.get("association_id"),
                                       "reason": "unsupported status"})
    _check(report, "association_discipline", not association_errors,
           association_errors[:10])
    _check(report, "no_component_association_promoted",
           all(item.get("status") in ASSOCIATION_STATUSES
               and item.get("status") != "ASSOCIATION_ESTABLISHED"
               for item in register.get("associations", [])), None)

    # OCR absence and section-family presence.
    ocr_results = search_ocr(ocr_corpus, A007_MARK_PATTERNS)
    a007_hits = {name: hits for name, hits in ocr_results.items() if hits}
    _check(report, "ocr_no_a007_marks_or_dimensions", not a007_hits,
           {name: len(hits) for name, hits in a007_hits.items()})
    family_hits = search_ocr(ocr_corpus, {
        "200PFC": r"200\s*PFC", "250PFC": r"250\s*PFC"})
    _check(report, "ocr_section_family_present",
           bool(family_hits["200PFC"]) and bool(family_hits["250PFC"]),
           {name: len(hits) for name, hits in family_hits.items()})
    phrase_hits = search_ocr(ocr_corpus, {"TO_FLGS": r"TO\s*FLGS|FLGS"})
    _check(report, "ocr_to_flgs_phrase_present",
           bool(phrase_hits["TO_FLGS"]),
           len(phrase_hits["TO_FLGS"]))
    report["ocr"] = {
        "a007_hits": {name: len(hits) for name, hits in a007_hits.items()},
        "family_hits": {name: len(hits) for name, hits in family_hits.items()},
        "to_flgs_hits": len(phrase_hits["TO_FLGS"]),
    }

    # Register completeness.
    _check(report, "fabrication_only_details_present",
           bool(register.get("fabrication_only_details")),
           len(register.get("fabrication_only_details", [])))
    _check(report, "unresolved_register_present",
           bool(register.get("unresolved_register")),
           len(register.get("unresolved_register", [])))
    _check(report, "no_engineering_approval",
           register.get("engineering_approval") is False
           and register.get("fabrication_ready") is False, None)
    _check(report, "register_fingerprint",
           register.get("fingerprint") == register_fingerprint(register),
           register.get("fingerprint"))

    report["counts"] = {
        "structural_pages": len(pages),
        "structural_sheets": len(sheet_map),
        "observations": len(observation_ids),
        "associations": len(register.get("associations", [])),
        "fabrication_only_details": len(register.get("fabrication_only_details", [])),
        "unresolved": len(register.get("unresolved_register", [])),
    }
    return report
