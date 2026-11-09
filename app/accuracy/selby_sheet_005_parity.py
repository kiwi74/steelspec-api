"""SELBY C1136 SHEET 005 — GENERATED-DRAWING PARITY GATE.

WHAT THIS IS
============
A read-only, deterministic comparison between the pinned draughtsman source for Selby Square
C1136 sheet 005 rev A and the generated SteelSpec package. It answers:

    "does the generated output state what the source states?"

for the fields the source's TEXT LAYER fixes, and it reports the fields that need a visual or
engineering reviewer separately. It never treats successful generation, a READY 7AR package or
an ACCEPTED 7AS result as evidence of engineering correctness.

THE FIVE OUTCOMES
=================
    MATCH            the generated value equals the independent source reference
    MISMATCH         the generated value differs; both values are reported
    MISSING          the source states a value and the generated output does not carry it
    UNVERIFIED       the comparison cannot be made (source absent, or the field needs a
                     visual/engineering reviewer)
    NOT_APPLICABLE   the source does not state the value, so there is nothing to compare

A missing source value is never a match. An unverified value never silently passes. The
generated output is NEVER used to construct the expected reference — every expected value
comes from `app.accuracy.selby_sheet_005`.

THE TWO MATERIAL-LIST WEIGHTS
=============================
`material_list.<mark>.source_weight` compares the source's own line weight to the generated
SOURCE kg column. `material_list.<mark>.catalogue_weight` compares the catalogue comparison
column separately. A catalogue value substituted into the source column is a MISMATCH on the
source field even when it matches the catalogue field.

WHAT THIS GATE DOES NOT DO
==========================
It does not run 7AG/7AQ/7AR/7AS, does not generate or repair a drawing, does not infer
assembly membership or engineering values, and does not claim structural adequacy, code
compliance or fabrication readiness. Visual items (leader convergence, leader/geometry
crossing, clipping, source overall-view coverage) are reported as VISUAL_REVIEW/UNVERIFIED
unless a deterministic text criterion establishes a match.
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.accuracy.selby_sheet_005 import (
    GENERAL_NOTES,
    SOURCE_OVERALL,
    SOURCE_REQUIRED_VIEWS,
    SOURCE_SECTION_CC,
    SOURCE_CONNECTION_CHAINS,
    SOURCE_CONNECTION_CITATIONS,
    SOURCE_CONNECTION_HOLES,
    SOURCE_CONNECTION_MEMBERS,
    SOURCE_CONNECTION_PATTERNS,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_CONNECTION_PLATES,
    SOURCE_CONTRACT,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_ID,
    SOURCE_DRAWING_NUMBER,
    SOURCE_MATERIAL_LIST,
    SOURCE_MATERIAL_LIST_CITATION,
    SOURCE_MEMBERS,
    SOURCE_PAGE_COUNT,
    SOURCE_PAGE_NUMBER,
    SOURCE_PROJECT_NAME,
    SOURCE_REQUIRED_CONNECTIONS,
    SOURCE_REQUIRED_VIEWS,
    SOURCE_REVISION,
    SOURCE_UNITS,
    find_source_document,
    verify_source_document,
)
from app.cad_engine.fabrication_package import FabricationDrawingPackage
from app.cad_engine.multi_member_connection import MEMBER_LABEL_LETTERS

__all__ = [
    "MATCH", "MISMATCH", "MISSING", "UNVERIFIED", "NOT_APPLICABLE", "STATUSES",
    "TEXT_LAYER", "PACKAGE_STRUCTURE", "VISUAL_REVIEW", "ENGINEERING_REVIEW", "CATEGORIES",
    "ParityResult", "ParityReport", "evaluate_parity",
]

MATCH = "MATCH"
MISMATCH = "MISMATCH"
MISSING = "MISSING"
UNVERIFIED = "UNVERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"
STATUSES = (MATCH, MISMATCH, MISSING, UNVERIFIED, NOT_APPLICABLE)

TEXT_LAYER = "TEXT_LAYER"
PACKAGE_STRUCTURE = "PACKAGE_STRUCTURE"
VISUAL_REVIEW = "VISUAL_REVIEW"
ENGINEERING_REVIEW = "ENGINEERING_REVIEW"
CATEGORIES = (TEXT_LAYER, PACKAGE_STRUCTURE, VISUAL_REVIEW, ENGINEERING_REVIEW)

_BLOCKING_CATEGORIES = (TEXT_LAYER, PACKAGE_STRUCTURE)
_BLOCKING_STATUSES = (MISMATCH, MISSING, UNVERIFIED)
_ALLOWED = (MATCH, NOT_APPLICABLE)


@dataclasses.dataclass(frozen=True)
class ParityResult:
    """One comparison, with the independent source value and the generated value."""
    field: str
    category: str
    status: str
    source_value: Any = None
    generated_value: Any = None
    source_citation: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)} (got {self.status!r}).")
        if self.category not in CATEGORIES:
            raise ValueError(f"category must be one of {list(CATEGORIES)} "
                             f"(got {self.category!r}).")

    def as_dict(self) -> dict[str, Any]:
        return {
            "field": self.field, "category": self.category, "status": self.status,
            "source_value": self.source_value, "generated_value": self.generated_value,
            "source_citation": self.source_citation, "detail": self.detail,
        }


@dataclasses.dataclass(frozen=True)
class ParityReport:
    """The frozen parity result. `automated_text_passed` covers TEXT_LAYER and
    PACKAGE_STRUCTURE only; visual and engineering items are separate."""
    source_identity: tuple[tuple[str, Any], ...]
    results: tuple[ParityResult, ...]
    source_hash_verified: bool

    @property
    def counts(self) -> dict[str, int]:
        return {status: sum(1 for r in self.results if r.status == status)
                for status in STATUSES}

    @property
    def category_counts(self) -> dict[str, dict[str, int]]:
        return {
            category: {status: sum(1 for r in self.results
                                   if r.category == category and r.status == status)
                       for status in STATUSES}
            for category in CATEGORIES
        }

    @property
    def blocking_failures(self) -> tuple[ParityResult, ...]:
        return tuple(
            result for result in self.results
            if result.category in _BLOCKING_CATEGORIES
            and result.status in _BLOCKING_STATUSES
        )

    @property
    def automated_text_passed(self) -> bool:
        return self.source_hash_verified and not self.blocking_failures

    @property
    def visual_review_required(self) -> bool:
        return any(result.category == VISUAL_REVIEW and result.status not in _ALLOWED
                   for result in self.results)

    @property
    def engineering_review_required(self) -> bool:
        return any(result.category == ENGINEERING_REVIEW and result.status not in _ALLOWED
                   for result in self.results)

    def by_field(self, field: str) -> ParityResult | None:
        return next((r for r in self.results if r.field == field), None)

    def summary(self) -> str:
        counts = self.counts
        verdict = "PASS" if self.automated_text_passed else "FAIL"
        return (
            f"automated text parity: {verdict} | MATCH {counts[MATCH]} | "
            f"MISMATCH {counts[MISMATCH]} | MISSING {counts[MISSING]} | "
            f"UNVERIFIED {counts[UNVERIFIED]} | NOT_APPLICABLE {counts[NOT_APPLICABLE]}"
        )


# ======================================================================================
# Text parsing — generated PDFs only. The source expectations are pinned constants.
# ======================================================================================
_TITLE_LABELS = (
    "DRAWING NO.", "REV", "DATE", "PROJECT", "PROJECT NAME", "PROJECT ID",
    "SOURCE DRAWING", "SOURCE SHA-256", "SOURCE MATERIAL LIST", "MARK", "QTY",
    "SECTION", "LENGTH", "MATERIAL", "UNITS", "SCALE", "STATUS",
) + tuple(f"MEMBER {letter}" for letter in MEMBER_LABEL_LETTERS)
_SOURCE_BLOCK_TITLE = "SHOP MATERIAL LIST — SOURCE STATED"
_SOURCE_BLOCK_HEADERS = (
    "MARK", "SECTION", "GRADE", "LENGTH mm", "QTY", "AREA m²",
    "SOURCE kg", "CATALOGUE kg",
)


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _fold(value: Any) -> str:
    return " ".join(str(value).split()).upper() if value is not None else ""


def _number(value: Any) -> float | None:
    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def _title_region(lines: Sequence[str]) -> list[str]:
    """The lines before the first material-list block; the title block lives there."""
    for index, line in enumerate(lines):
        if "SHOP MATERIAL LIST" in line.upper():
            return list(lines[:index])
    return list(lines)


def _label_values(lines: Sequence[str]) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    for index, line in enumerate(lines):
        if line in _TITLE_LABELS:
            value = ""
            for candidate in lines[index + 1:]:
                if candidate:
                    value = candidate
                    break
            values.setdefault(line, []).append(value)
    return values


def _info_lines(lines: Sequence[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in lines:
        for label in ("PLATE", "HOLES", "PATTERN"):
            if line.startswith(f"{label}:"):
                found[label] = line[len(label) + 1:].strip()
    return found


def _member_rows(lines: Sequence[str]) -> list[dict[str, Any]]:
    labels = _label_values(_title_region(lines))
    marks = []
    for letter in MEMBER_LABEL_LETTERS:
        values = labels.get(f"MEMBER {letter}", [])
        if not values or not values[0]:
            break
        marks.append(values[0])
    sections = labels.get("SECTION", [])
    lengths = labels.get("LENGTH", [])
    rows = []
    for index, mark in enumerate(marks):
        rows.append({
            "mark": mark,
            "section": sections[index] if index < len(sections) else None,
            "length": lengths[index] if index < len(lengths) else None,
        })
    return rows


def _part_values(lines: Sequence[str]) -> dict[str, Any]:
    labels = _label_values(_title_region(lines))
    def first(label):
        values = labels.get(label, [])
        return values[0] if values and values[0] else None
    return {
        "mark": first("MARK"), "section": first("SECTION"), "length": first("LENGTH"),
        "quantity": first("QTY"), "material": first("MATERIAL"),
        "revision": first("REV"), "units": first("UNITS"),
    }


def _source_block(lines: Sequence[str]) -> dict[str, Any] | None:
    start = next((index for index, line in enumerate(lines)
                  if line.upper() == _SOURCE_BLOCK_TITLE.upper()), None)
    if start is None:
        return None
    headers = tuple(lines[start + 1:start + 1 + len(_SOURCE_BLOCK_HEADERS)])
    if headers != _SOURCE_BLOCK_HEADERS:
        return {"header_mismatch": (list(_SOURCE_BLOCK_HEADERS), list(headers))}
    position = start + 1 + len(_SOURCE_BLOCK_HEADERS)
    rows = []
    for _ in range(len(SOURCE_MATERIAL_LIST.rows)):
        raw = list(lines[position:position + len(_SOURCE_BLOCK_HEADERS)])
        if len(raw) != len(_SOURCE_BLOCK_HEADERS):
            return {"truncated": raw}
        rows.append(dict(zip(("mark", "section", "grade", "length", "qty", "area",
                              "source_kg", "catalogue_kg"), raw)))
        position += len(_SOURCE_BLOCK_HEADERS)
    totals = list(lines[position:position + 6])
    tail = lines[position:]
    return {"rows": rows, "totals": totals, "tail": tail}


def _detail_numbers(lines: Sequence[str]) -> set[float]:
    """The standalone numbers in the connection-detail dimension band."""
    try:
        start = next(index for index, line in enumerate(lines)
                     if line.startswith("PATTERN:")) + 1
    except StopIteration:
        return set()
    end = next((index for index, line in enumerate(lines) if line == "STEELSPEC"), len(lines))
    values: set[float] = set()
    for line in lines[start:end]:
        for match in re.findall(r"\d+(?:\.\d+)?", line):
            values.add(float(match))
    return values


def _item_text(item, texts: Mapping[str, str] | None, base: Path | None) -> str | None:
    if texts is not None:
        for key in (getattr(item, "filename", None), getattr(item, "source_filename", None)):
            if key and key in texts:
                return texts[key]
        return None
    if base is None or not item.packaged_path:
        return None
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(base / item.packaged_path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:  # noqa: BLE001 — a missing/unreadable artifact is a MISSING result
        return None


def _result(field, category, status, *, source=None, generated=None, source_citation="", detail=""):
    return ParityResult(field=field, category=category, status=status,
                        source_value=source, generated_value=generated,
                        source_citation=source_citation, detail=detail)


def _compare_number(field, source, generated, citation, *, tolerance=1e-6):
    if generated is None:
        return _result(field, TEXT_LAYER, MISSING, source=source, source_citation=citation,
                       detail="the generated drawing states no value for this source field.")
    return _result(field, TEXT_LAYER,
                   MATCH if abs(float(source) - float(generated)) <= tolerance else MISMATCH,
                   source=source, generated=generated, source_citation=citation,
                   detail="" if abs(float(source) - float(generated)) <= tolerance else
                   f"source {source!r} vs generated {generated!r}")


def _compare_fold(field, source, generated, citation):
    if generated in (None, ""):
        return _result(field, TEXT_LAYER, MISSING, source=source, source_citation=citation,
                       detail="the generated drawing states no value for this source field.")
    return _result(field, TEXT_LAYER, MATCH if _fold(source) == _fold(generated) else MISMATCH,
                   source=source, generated=generated, source_citation=citation,
                   detail="" if _fold(source) == _fold(generated) else
                   f"source {source!r} vs generated {generated!r}")


# ======================================================================================
# The comparison.
# ======================================================================================
def evaluate_parity(
    package: FabricationDrawingPackage,
    *,
    source_pdf_path: str | Path | None = None,
    document_texts: Mapping[str, str] | None = None,
) -> ParityReport:
    """Compare the generated package with the pinned source. Read-only.

    `document_texts` is a test/inspection seam: it maps a package item's `filename` or
    `source_filename` to its text. When omitted, each packaged PDF is read from the package.
    """
    if not isinstance(package, FabricationDrawingPackage):
        raise TypeError("package must be a FabricationDrawingPackage.")
    base = Path(package.manifest_path).parent if package.manifest_path else None
    texts: dict[str, str] = {}
    for item in package.items:
        text = _item_text(item, document_texts, base)
        if text is not None:
            texts[item.filename] = text
            texts[item.source_filename] = text

    connection_items: dict[str, Any] = {}
    part_items: dict[str, Any] = {}
    for item in package.items:
        if item.artifact_kind == "SINGLE_PART":
            if item.piece_mark:
                part_items[item.piece_mark.upper()] = item
        elif item.artifact_kind is None:
            identity = f"{item.connection_id or ''} {item.source_filename or ''}".upper()
            if "VIEW-AA" in identity:
                connection_items["VIEW A-A"] = item
            elif "VIEW-BB" in identity:
                connection_items["VIEW B-B"] = item

    results: list[ParityResult] = []

    def add(result: ParityResult) -> None:
        results.append(result)

    def connection_text(view: str) -> str | None:
        item = connection_items.get(view)
        return texts.get(item.filename) if item is not None else None

    first_connection_text = next(
        (texts.get(item.filename) for item in connection_items.values()
         if texts.get(item.filename)), None)

    # ---- source document identity ---------------------------------------------------
    chosen = Path(source_pdf_path) if source_pdf_path is not None \
        else find_source_document()
    source_hash_verified = False
    if chosen is None:
        add(_result("source.document_sha256", TEXT_LAYER, UNVERIFIED,
                    source=SOURCE_DOCUMENT_SHA256,
                    detail="the source PDF is not present on this machine; the pinned "
                           "reference cannot be checked against its bytes."))
        add(_result("source.page_count", TEXT_LAYER, UNVERIFIED, source=SOURCE_PAGE_COUNT))
    else:
        try:
            actual = verify_source_document(chosen)
        except Exception as error:  # noqa: BLE001 — a wrong/absent source is a refusal
            add(_result("source.document_sha256", TEXT_LAYER, MISMATCH,
                        source=SOURCE_DOCUMENT_SHA256, generated=str(error),
                        detail="the source file does not match the pinned document; no "
                               "comparison against its text is trusted."))
            add(_result("source.page_count", TEXT_LAYER, MISMATCH, source=SOURCE_PAGE_COUNT))
        else:
            source_hash_verified = True
            add(_result("source.document_sha256", TEXT_LAYER, MATCH,
                        source=SOURCE_DOCUMENT_SHA256, generated=actual,
                        source_citation=str(chosen),
                        detail="the source file is the pinned 32-page document and its page 5 "
                               "carries the six rows and totals."))
            add(_result("source.page_count", TEXT_LAYER, MATCH,
                        source=SOURCE_PAGE_COUNT, generated=SOURCE_PAGE_COUNT))

    # ---- generated provenance -------------------------------------------------------
    for view in SOURCE_REQUIRED_CONNECTIONS:
        item = connection_items.get(view)
        if item is None:
            add(_result(f"package.source_sha256.{view}", PACKAGE_STRUCTURE, MISSING,
                        source=SOURCE_DOCUMENT_SHA256,
                        detail="no generated connection drawing for this view."))
            continue
        observed = dict(item.observed)
        observed_hash = observed.get("source_document_sha256")
        add(_result(f"package.source_sha256.{view}", PACKAGE_STRUCTURE,
                    MATCH if _fold(observed_hash) == _fold(SOURCE_DOCUMENT_SHA256) else
                    (MISSING if not observed_hash else MISMATCH),
                    source=SOURCE_DOCUMENT_SHA256, generated=observed_hash,
                    detail="" if _fold(observed_hash) == _fold(SOURCE_DOCUMENT_SHA256) else
                    "the generated item's recorded source hash is not the pinned hash."))
        observed_citation = observed.get("source_material_list_citation_full")
        add(_result(f"package.source_citation.{view}", PACKAGE_STRUCTURE,
                    MATCH if _fold(observed_citation) == _fold(SOURCE_MATERIAL_LIST_CITATION)
                    else (MISSING if not observed_citation else MISMATCH),
                    source=SOURCE_MATERIAL_LIST_CITATION, generated=observed_citation))

    # ---- drawing identity -----------------------------------------------------------
    if first_connection_text is None:
        for field, source in (("source.drawing_number", SOURCE_DRAWING_NUMBER),
                              ("source.revision", SOURCE_REVISION),
                              ("source.contract", SOURCE_CONTRACT),
                              ("source.project_name", SOURCE_PROJECT_NAME),
                              ("source.units", SOURCE_UNITS)):
            add(_result(field, TEXT_LAYER, MISSING, source=source,
                        detail="no generated connection drawing could be read."))
    else:
        first_labels = _label_values(_title_region(_lines(first_connection_text)))
        first_lines = _lines(first_connection_text)
        citation_text = " ".join(first_lines)
        add(_result(
            "source.drawing_number", TEXT_LAYER,
            MATCH if f"sheet {SOURCE_DRAWING_NUMBER}" in citation_text else MISSING,
            source=SOURCE_DRAWING_NUMBER,
            generated=citation_text if f"sheet {SOURCE_DRAWING_NUMBER}" in citation_text else None,
            source_citation=SOURCE_CONNECTION_CITATIONS["VIEW A-A"],
            detail="the generated source citation names the source sheet."))
        revisions = []
        for text in (texts.get(item.filename) for item in package.items):
            if text:
                values = _label_values(_title_region(_lines(text))).get("REV", [])
                if values and values[0]:
                    revisions.append(values[0])
        revision_value = revisions[0] if revisions else None
        add(_result("source.revision", TEXT_LAYER,
                    MATCH if revision_value and all(_fold(v) == _fold(SOURCE_REVISION)
                                                    for v in revisions)
                    else (MISSING if not revision_value else MISMATCH),
                    source=SOURCE_REVISION, generated=revision_value))
        add(_result("source.contract", TEXT_LAYER,
                    MATCH if SOURCE_CONTRACT in citation_text else MISSING,
                    source=SOURCE_CONTRACT,
                    generated=SOURCE_CONTRACT if SOURCE_CONTRACT in citation_text else None,
                    detail="the source citation carries the contract code."))
        # The source states a DISPLAY NAME. The generated sheet may carry it as PROJECT NAME
        # beside the internal PROJECT ID; the legacy PROJECT cell (the internal ID) is a
        # fallback only, so an older sheet is still compared against the source name.
        project_name_value = (first_labels.get("PROJECT NAME") or [None])[0]
        legacy_project = (first_labels.get("PROJECT") or [None])[0]
        generated_project_name = project_name_value or legacy_project
        if generated_project_name in (None, ""):
            add(_result("source.project_name", TEXT_LAYER, MISSING,
                        source=SOURCE_PROJECT_NAME,
                        detail="the generated title block states no project display name."))
        else:
            add(_result(
                "source.project_name", TEXT_LAYER,
                MATCH if _fold(SOURCE_PROJECT_NAME) in _fold(generated_project_name) else MISMATCH,
                source=SOURCE_PROJECT_NAME, generated=generated_project_name,
                source_citation="SELBY-C1136 sheet 005 rev A title block: 'Selby Square'.",
                detail="" if _fold(SOURCE_PROJECT_NAME) in _fold(generated_project_name) else
                f"source project {SOURCE_PROJECT_NAME!r} vs generated "
                f"{generated_project_name!r}."))
        generated_project_id = (first_labels.get("PROJECT ID") or [None])[0]
        add(_result(
            "source.project_id", TEXT_LAYER,
            NOT_APPLICABLE if generated_project_id else MISSING,
            source=None, generated=generated_project_id,
            detail="the source states the project NAME, not an internal ID; the generated "
                   "PROJECT ID is preserved separately for traceability."
            if generated_project_id else
            "the generated title block carries no PROJECT ID; the internal project identity "
            "is not traceable."))
        units_value = (first_labels.get("UNITS") or [None])[0]
        add(_result("source.units", TEXT_LAYER,
                    MATCH if _fold(units_value) == _fold(SOURCE_UNITS) else
                    (MISSING if not units_value else MISMATCH),
                    source=SOURCE_UNITS, generated=units_value))

    # ---- member identity (per part sheet) ------------------------------------------
    for mark, source in SOURCE_MEMBERS.items():
        item = part_items.get(mark.upper())
        if item is None:
            for field, value in (("mark", mark), ("section", source["section"]),
                                 ("length_mm", source["length_mm"]),
                                 ("quantity", source["quantity"]),
                                 ("grade", source["grade"])):
                add(_result(f"member.{mark}.{field}", TEXT_LAYER, MISSING, source=value,
                            detail="the package carries no single-part sheet for this mark."))
            continue
        text = texts.get(item.filename)
        if text is None:
            for field, value in (("mark", mark), ("section", source["section"]),
                                 ("length_mm", source["length_mm"]),
                                 ("quantity", source["quantity"]),
                                 ("grade", source["grade"])):
                add(_result(f"member.{mark}.{field}", TEXT_LAYER, MISSING, source=value,
                            detail="the part sheet could not be read."))
            continue
        values = _part_values(_lines(text))
        add(_compare_fold(f"member.{mark}.mark", mark, values["mark"],
                          f"SELBY-C1136 p5 material list: {mark}"))
        add(_compare_fold(f"member.{mark}.section", source["section"], values["section"],
                          f"SELBY-C1136 p5 material list: {mark} {source['section']}"))
        add(_compare_number(f"member.{mark}.length_mm", source["length_mm"],
                            _number(values["length"]),
                            f"SELBY-C1136 p5 material list: {mark} {source['length_mm']} mm"))
        add(_compare_number(f"member.{mark}.quantity", source["quantity"],
                            _number(values["quantity"]),
                            f"SELBY-C1136 p5 material list: {mark} qty {source['quantity']}"))
        material = values["material"]
        if material is None:
            add(_result(f"member.{mark}.grade", TEXT_LAYER, MISSING,
                        source=source["grade"],
                        detail="the part sheet carries no MATERIAL value."))
        elif _fold(material) in ("NOT SPECIFIED", "NOT STATED"):
            add(_result(f"member.{mark}.grade", TEXT_LAYER, MISSING,
                        source=source["grade"], generated=material,
                        detail="the drawing states the grade but the part sheet does not."))
        else:
            add(_compare_fold(f"member.{mark}.grade", source["grade"], material,
                              f"SELBY-C1136 p5 material list: {mark} grade {source['grade']}"))

    # ---- material list --------------------------------------------------------------
    block_source_text = connection_text("VIEW A-A") or connection_text("VIEW B-B")
    block = _source_block(_lines(block_source_text)) if block_source_text else None
    if block is None:
        for mark in SOURCE_MEMBERS:
            add(_result(f"material_list.{mark}.row", TEXT_LAYER, MISSING,
                        source=SOURCE_MEMBERS[mark],
                        detail="the generated package carries no source-stated material list."))
    elif "header_mismatch" in block:
        add(_result("material_list.header", TEXT_LAYER, MISMATCH,
                    source=list(_SOURCE_BLOCK_HEADERS),
                    generated=block["header_mismatch"][1],
                    detail="the generated source material-list header changed."))
    elif "truncated" in block:
        add(_result("material_list.rows", TEXT_LAYER, MISSING,
                    source=list(SOURCE_MEMBERS), generated=block["truncated"],
                    detail="the generated source material list is truncated."))
    else:
        generated_rows = {}
        for row in block["rows"]:
            generated_rows[_fold(row["mark"])] = row
        source_by_mark = {row.mark.upper(): row for row in SOURCE_MATERIAL_LIST.rows}
        for mark, source in SOURCE_MEMBERS.items():
            row = generated_rows.get(_fold(mark))
            if row is None:
                add(_result(f"material_list.{mark}.row", TEXT_LAYER, MISSING, source=source,
                            detail="this source row is absent from the generated list."))
                continue
            differences = []
            for field, expected in (("section", source["section"]),
                                    ("grade", source["grade"])):
                if _fold(row[field]) != _fold(expected):
                    differences.append(f"{field}: source {expected!r} vs generated "
                                       f"{row[field]!r}")
            for field, expected in (("length", source["length_mm"]),
                                    ("qty", source["quantity"])):
                generated = _number(row[field])
                if generated is None or abs(generated - float(expected)) > 1e-6:
                    differences.append(f"{field}: source {expected!r} vs generated "
                                       f"{row[field]!r}")
            area = _number(row["area"])
            if area is None or abs(area - float(source["area_m2"])) > 0.005:
                differences.append(f"area: source {source['area_m2']!r} vs generated "
                                   f"{row['area']!r}")
            add(_result(f"material_list.{mark}.row", TEXT_LAYER,
                        MISMATCH if differences else MATCH,
                        source=source, generated=row,
                        detail="; ".join(differences) if differences else ""))
            # The SOURCE weight is compared ONLY with the source row's own weight.
            source_row = source_by_mark[mark.upper()]
            generated_weight = _number(row["source_kg"])
            add(_result(
                f"material_list.{mark}.source_weight", TEXT_LAYER,
                MATCH if generated_weight is not None
                and abs(generated_weight - source_row.source_weight_kg) <= 0.05
                else (MISSING if generated_weight is None else MISMATCH),
                source=source_row.source_weight_kg, generated=row["source_kg"],
                source_citation=source_row.source_citation,
                detail="" if generated_weight is not None
                and abs(generated_weight - source_row.source_weight_kg) <= 0.05 else
                f"source weight {source_row.source_weight_kg!r} vs generated "
                f"{row['source_kg']!r}; a catalogue value is not a source weight."))
            # The catalogue comparison is a SEPARATE field, with its own expected value.
            catalogue = source_row.catalogue
            if catalogue is None:
                add(_result(f"material_list.{mark}.catalogue_weight", TEXT_LAYER,
                            NOT_APPLICABLE, source=None, generated=row["catalogue_kg"],
                            detail="the source row has no catalogue comparison value."))
            else:
                generated_catalogue = _number(row["catalogue_kg"])
                add(_result(
                    f"material_list.{mark}.catalogue_weight", TEXT_LAYER,
                    MATCH if generated_catalogue is not None
                    and abs(generated_catalogue - catalogue.total_weight_kg) <= 0.05
                    else (MISSING if generated_catalogue is None else MISMATCH),
                    source=catalogue.total_weight_kg, generated=row["catalogue_kg"],
                    detail="catalogue comparison only; never the source weight."))

        totals = block.get("totals", [])
        if len(totals) >= 6 and totals[0] == "SOURCE TOTAL" and totals[3] == "ROUNDED ROW SUM":
            add(_compare_number("material_list.total_area", 6.73, _number(totals[1]),
                                SOURCE_MATERIAL_LIST_CITATION))
            add(_compare_number("material_list.total_weight", 222.0, _number(totals[2]),
                                SOURCE_MATERIAL_LIST_CITATION))
            add(_compare_number("material_list.rounded_area", 6.73, _number(totals[4]),
                                SOURCE_MATERIAL_LIST_CITATION))
            add(_compare_number("material_list.rounded_weight", 221.9, _number(totals[5]),
                                SOURCE_MATERIAL_LIST_CITATION))
        else:
            add(_result("material_list.totals", TEXT_LAYER, MISSING,
                        source=[6.73, 222.0, 221.9], generated=totals,
                        detail="the generated source totals are missing or malformed."))
        tail = " ".join(block.get("tail", []))
        add(_result("material_list.rounding_note", TEXT_LAYER,
                    MATCH if "ROUNDING NOTE" in tail and "221.9" in tail and "222.0" in tail
                    else MISSING, source="221.9 kg row sum vs 222.0 kg stated",
                    generated="ROUNDING NOTE" if "ROUNDING NOTE" in tail else None,
                    detail="the 0.1 kg rounding difference is recorded, not smoothed away."))

    # Both connection sheets carry the same source list; a difference is a mismatch.
    if len(connection_items) == 2:
        parsed = [_source_block(_lines(texts.get(item.filename) or ""))
                  for item in connection_items.values()]
        same = len(parsed) == 2 and parsed[0] is not None and parsed[1] is not None \
            and parsed[0].get("rows") == parsed[1].get("rows") \
            and parsed[0].get("totals") == parsed[1].get("totals")
        add(_result("material_list.repeated_on_both_connection_sheets", TEXT_LAYER,
                    MATCH if same else MISMATCH,
                    source="the same six source rows on both sheets",
                    generated="identical" if same else "different or missing"))

    # ---- connection views -----------------------------------------------------------
    for view in SOURCE_REQUIRED_CONNECTIONS:
        text = connection_text(view)
        line_list = _lines(text) if text else []
        citation = SOURCE_CONNECTION_CITATIONS[view]
        if text is None:
            for field, source in (("members", SOURCE_CONNECTION_MEMBERS[view]),
                                  ("plate", SOURCE_CONNECTION_PLATES[view]),
                                  ("hole_count", SOURCE_CONNECTION_HOLES[view][0]),
                                  ("hole_diameter", SOURCE_CONNECTION_HOLES[view][1]),
                                  ("pattern", SOURCE_CONNECTION_PATTERNS[view]),
                                  ("chain_dimensions", SOURCE_CONNECTION_CHAINS[view])):
                add(_result(f"connection.{view}.{field}", TEXT_LAYER, MISSING, source=source,
                            source_citation=citation,
                            detail="the package carries no generated drawing for this view."))
            continue
        rows = _member_rows(line_list)
        generated_marks = tuple(row["mark"] for row in rows)
        add(_result(f"connection.{view}.members", TEXT_LAYER,
                    MATCH if generated_marks == SOURCE_CONNECTION_MEMBERS[view] else MISMATCH,
                    source=SOURCE_CONNECTION_MEMBERS[view], generated=generated_marks,
                    source_citation=citation,
                    detail="" if generated_marks == SOURCE_CONNECTION_MEMBERS[view] else
                    "the participating member marks differ."))
        for row in rows:
            mark = row["mark"]
            source_member = SOURCE_MEMBERS.get(mark)
            if source_member is None:
                add(_result(f"connection.{view}.member.{mark}", TEXT_LAYER, MISMATCH,
                            source=None, generated=mark,
                            detail="the generated drawing names a member not in the source."))
                continue
            add(_compare_fold(f"connection.{view}.member.{mark}.section",
                              source_member["section"], row["section"], citation))
            add(_compare_number(f"connection.{view}.member.{mark}.length_mm",
                                source_member["length_mm"], _number(row["length"]), citation))
        info = _info_lines(line_list)
        plate_match = re.search(
            r"([\d.]+)\s*×\s*([\d.]+)\s*×\s*([\d.]+)\s*mm", info.get("PLATE", ""))
        plate = tuple(float(part) for part in plate_match.groups()) if plate_match else None
        add(_result(f"connection.{view}.plate", TEXT_LAYER,
                    MATCH if plate == SOURCE_CONNECTION_PLATES[view]
                    else (MISSING if plate is None else MISMATCH),
                    source=SOURCE_CONNECTION_PLATES[view], generated=plate,
                    source_citation=citation,
                    detail="" if plate == SOURCE_CONNECTION_PLATES[view] else
                    "the plate width/depth/thickness differs."))
        holes_match = re.search(r"(\d+)\s*×\s*Ø\s*([\d.]+)", info.get("HOLES", ""))
        count = int(holes_match.group(1)) if holes_match else None
        diameter = float(holes_match.group(2)) if holes_match else None
        add(_result(f"connection.{view}.hole_count", TEXT_LAYER,
                    MATCH if count == SOURCE_CONNECTION_HOLES[view][0]
                    else (MISSING if count is None else MISMATCH),
                    source=SOURCE_CONNECTION_HOLES[view][0], generated=count,
                    source_citation=citation))
        add(_result(f"connection.{view}.hole_diameter", TEXT_LAYER,
                    MATCH if diameter == SOURCE_CONNECTION_HOLES[view][1]
                    else (MISSING if diameter is None else MISMATCH),
                    source=SOURCE_CONNECTION_HOLES[view][1], generated=diameter,
                    source_citation=citation))
        pattern_line = info.get("PATTERN", "")
        for axis, source_value in SOURCE_CONNECTION_PATTERNS[view].items():
            match = re.search(rf"([\d.]+)\s*{axis}", pattern_line)
            generated_value = float(match.group(1)) if match else None
            add(_result(f"connection.{view}.pattern.{axis}", TEXT_LAYER,
                        MATCH if generated_value == source_value
                        else (MISSING if generated_value is None else MISMATCH),
                        source=source_value, generated=generated_value,
                        source_citation=citation,
                        detail="" if generated_value == source_value else
                        "the printed hole spacing differs."))
        detail_numbers = _detail_numbers(line_list)
        missing_chain = [value for value in SOURCE_CONNECTION_CHAINS[view]
                         if value not in detail_numbers]
        add(_result(f"connection.{view}.chain_dimensions", TEXT_LAYER,
                    MISSING if missing_chain else MATCH,
                    source=SOURCE_CONNECTION_CHAINS[view],
                    generated=sorted(detail_numbers),
                    source_citation=citation,
                    detail="" if not missing_chain else
                    f"missing source chain dimensions: {missing_chain}"))
        plate_labels = SOURCE_CONNECTION_PLATE_LABELS[view]
        missing_labels = [label for label in plate_labels if label not in text]
        add(_result(f"connection.{view}.source_label_text", TEXT_LAYER,
                    MATCH if not missing_labels else MISSING,
                    source=list(plate_labels),
                    generated=[label for label in plate_labels if label in text],
                    source_citation=citation,
                    detail="" if not missing_labels else
                    f"missing source compound plate label(s): {missing_labels}"))
        add(_result(f"connection.{view}.source_label", VISUAL_REVIEW, UNVERIFIED,
                    source=SOURCE_CONNECTION_CITATIONS[view], generated=None,
                    source_citation=citation,
                    detail="the source compound plate labels are printed as source-attributed "
                           "notes; the visual association of a label to its thin plate "
                           "(especially PL018/PL032 in VIEW B-B) still needs a visual "
                           "reviewer because the projection makes those two plates nearly "
                           "coincident."))

    # ---- notes ----------------------------------------------------------------------
    note_text = connection_text("VIEW A-A") or connection_text("VIEW B-B")
    if note_text is None:
        for field in ("weld", "total_weight", "steel_grade", "source_citation"):
            add(_result(f"notes.{field}", TEXT_LAYER, MISSING,
                        detail="no generated connection drawing could be read."))
    else:
        note_lines = _lines(note_text)
        def line_starting(prefix):
            return next((line for line in note_lines if line.startswith(prefix)), None)
        for field, prefix, expected in (
            ("weld", "ALL WELDS", GENERAL_NOTES[0]),
            ("total_weight", "TOTAL WEIGHT", GENERAL_NOTES[1]),
            ("steel_grade", "STEEL GRADE", GENERAL_NOTES[2]),
        ):
            generated = line_starting(prefix)
            add(_result(f"notes.{field}", TEXT_LAYER,
                        MATCH if generated is not None and _fold(generated) == _fold(expected)
                        else (MISSING if generated is None else MISMATCH),
                        source=expected, generated=generated,
                        source_citation="SELBY-C1136 sheet 005 rev A, page 5, notes block"))
        source_line = next((line for line in note_lines
                            if line.startswith("SOURCE:") and "notes block" in line), None)
        add(_result("notes.source_citation", TEXT_LAYER,
                    MATCH if source_line is not None else MISSING,
                    source="SELBY-C1136 sheet 005 rev A, page 5, notes block",
                    generated=source_line))

    # ---- presentation ---------------------------------------------------------------
    add(_result("presentation.connection_views", PACKAGE_STRUCTURE,
                MATCH if set(connection_items) == set(SOURCE_REQUIRED_CONNECTIONS) else MISSING,
                source=list(SOURCE_REQUIRED_CONNECTIONS), generated=sorted(connection_items),
                detail="both source connection views are required."))
    missing_parts = [mark for mark in SOURCE_MEMBERS if mark.upper() not in part_items]
    add(_result("presentation.part_sheets", PACKAGE_STRUCTURE,
                MATCH if not missing_parts else MISSING,
                source=list(SOURCE_MEMBERS), generated=sorted(part_items),
                detail="" if not missing_parts else f"missing part sheet(s): {missing_parts}"))
    label_problems = []
    for view in SOURCE_REQUIRED_CONNECTIONS:
        text = connection_text(view)
        if text is None:
            label_problems.append(f"{view}: no drawing")
            continue
        for mark in SOURCE_CONNECTION_MEMBERS[view]:
            if mark not in _lines(text):
                label_problems.append(f"{view}: label {mark} absent")
    for mark, item in part_items.items():
        text = texts.get(item.filename)
        if text is None or mark not in _lines(text):
            label_problems.append(f"part {mark}: label absent")
    add(_result("presentation.member_labels", TEXT_LAYER,
                MATCH if not label_problems else MISSING,
                source="every source member mark must be printed",
                generated=label_problems or "all member labels present"))
    add(_result("presentation.source_material_list_rows", TEXT_LAYER,
                MATCH if block is not None and "header_mismatch" not in block
                and "truncated" not in block else MISSING,
                source="six source rows", generated=None))
    add(_result("presentation.label_geometry", VISUAL_REVIEW, UNVERIFIED,
                detail="the deterministic label-layout tests prove the label boxes are "
                       "pairwise disjoint and outside member/plate geometry; the parity gate "
                       "reads text only, so the rendered-sheet inspection remains the visual "
                       "evidence."))
    add(_result("presentation.pl018_pl032_leader_convergence", VISUAL_REVIEW, UNVERIFIED,
                detail="the leaders now end at each member's own top-edge centre: PL025 is "
                       "distinct (x=264.85), while PL018 and PL032 remain nearly coincident "
                       "(x=259.4/259.25) because their elevation boxes share the same z extent "
                       "within 0.3 mm. The source plate labels are printed as a note; the "
                       "label-to-thin-plate association remains a visual-review item."))
    add(_result("presentation.aa_leader_crossing", VISUAL_REVIEW, UNVERIFIED,
                detail="the A-A PL008 and CL004 labels are now placed BELOW the 005 carrier, "
                       "with leaders ending on the plate bottoms; the PL008 leader no longer "
                       "crosses the carrier. The parity gate reads text only; the layout test "
                       "and rendered-sheet inspection provide the visual evidence."))
    add(_result("presentation.clipping_or_obscured_annotations", VISUAL_REVIEW, UNVERIFIED,
                detail="the final render places the source-material-list notes and SHA-256 "
                       "line inside the block with bottom clearance; no clipping or overlap "
                       "was observed. The gate cannot self-verify visual clipping; a visual "
                       "reviewer must confirm."))
    # The source-view coverage result is emitted after the supplemental views are checked.

    # ---- package completeness -------------------------------------------------------
    add(_result("package.connection_drawings", PACKAGE_STRUCTURE,
                MATCH if len(connection_items) == 2 else MISSING,
                source=2, generated=len(connection_items)))
    add(_result("package.single_part_sheets", PACKAGE_STRUCTURE,
                MATCH if len(part_items) == len(SOURCE_MEMBERS) else MISSING,
                source=len(SOURCE_MEMBERS), generated=len(part_items)))
    identity_problems = _package_identity_problems(package)
    add(_result("package.parent_child_linkage", PACKAGE_STRUCTURE,
                MATCH if not identity_problems else MISMATCH,
                source="one primary per connection; one part sheet per mark",
                generated=identity_problems or "coherent"))
    add(_result("package.source_provenance", PACKAGE_STRUCTURE,
                MATCH if all(
                    _fold(dict(item.observed).get("source_document_sha256")) ==
                    _fold(SOURCE_DOCUMENT_SHA256)
                    for item in connection_items.values())
                and len(connection_items) == 2 else MISMATCH,
                source=SOURCE_DOCUMENT_SHA256,
                generated={view: dict(item.observed).get("source_document_sha256")
                           for view, item in connection_items.items()}))

    # ---- overall elevation and SECTION C-C (supplemental package views) --------------
    views = {getattr(view, "source_view", None): view
             for view in getattr(package, "views", ()) or ()}
    overall = views.get("OVERALL ELEVATION")
    section = views.get("SECTION C-C")
    overall_text = _view_text(overall)
    section_text = _view_text(section)
    overall_ok = False
    section_ok = False

    if overall is None or overall_text is None:
        add(_result("assembly.overall.present", TEXT_LAYER, MISSING,
                    source="OVERALL ELEVATION",
                    detail="the package carries no readable overall-elevation view."))
    else:
        add(_result("assembly.overall.present", TEXT_LAYER, MATCH,
                    source="OVERALL ELEVATION",
                    generated=overall.drawing_number))
        add(_view_needles("assembly.overall.member_identity", overall_text,
                          ("005", "310UB40", "5017", "304.0 X 165.0"),
                          SOURCE_OVERALL["citation"]))
        add(_view_needles("assembly.overall.overall_dimension", overall_text,
                          ("5137", "OVERALL"), SOURCE_OVERALL["citation"]))
        add(_view_needles("assembly.overall.ns_fittings", overall_text,
                          ("4455", "562", "N/S FITTINGS"), SOURCE_OVERALL["citation"]))
        add(_view_needles("assembly.overall.fs_fittings", overall_text,
                          ("5017", "20", "F/S FITTINGS"), SOURCE_OVERALL["citation"]))
        add(_view_needles("assembly.overall.plate_labels", overall_text,
                          ("PL008-180X20FLX340LG FAR", "CL004-90X10EAX165LG",
                           "PL018-160X10PLX298LG NEA", "PL032-165X10PLX304LG FAR",
                           "PL025-81X10PLX80LG"), SOURCE_OVERALL["citation"]))
        add(_view_provenance("assembly.overall.source_provenance", overall))
        add(_view_provenance("assembly.overall.parent_assembly", overall,
                             expected_parent="SHEET-005"))
        overall_ok = all(
            result.status == MATCH for result in results
            if result.field.startswith("assembly.overall.")
            and result.field != "assembly.overall.present"
        ) and bool(overall.drawing_number) and bool(overall_text)
        add(_result("assembly.overall.component_placement", VISUAL_REVIEW, UNVERIFIED,
                    source=("N/S 4455/562; F/S 5017/20; 5137 overall; 100 A-A projection"),
                    generated="reviewed A-A Z=0, B-B Z=5017 (artifacts span 0..5017/5027)",
                    source_citation=SOURCE_OVERALL["citation"],
                    detail="the source view reproduces the source's fitting positions, but "
                           "the reviewed 3D A-A/B-B placements are not reconciled with them: "
                           "the source N/S fitting is at 4455 with 100 mm A-A and 20 mm F/S "
                           "projections, while the reviewed connection locations are Z=0 and "
                           "Z=5017 with plate extents to 5027. Component-placement parity is "
                           "UNVERIFIED."))

    if section is None or section_text is None:
        add(_result("section.cc.present", TEXT_LAYER, MISSING,
                    source="SECTION C-C",
                    detail="the package carries no readable SECTION C-C view."))
    else:
        add(_result("section.cc.present", TEXT_LAYER, MATCH,
                    source="SECTION C-C", generated=section.drawing_number))
        add(_view_needles("section.cc.plate_stack", section_text,
                          ("304", "165", "PL032", "81", "66", "15", "PL025"),
                          SOURCE_SECTION_CC["citation"]))
        add(_view_needles("section.cc.near_far_orientation", section_text,
                          ("PL018", "NEA", "FAR"), SOURCE_SECTION_CC["citation"]))
        add(_view_provenance("section.cc.source_provenance", section))
        add(_view_provenance("section.cc.parent_assembly", section,
                             expected_parent="SHEET-005"))
        section_ok = all(
            result.status == MATCH for result in results
            if result.field.startswith("section.cc.") and result.field != "section.cc.present"
        ) and bool(section.drawing_number) and bool(section_text)
        add(_result("section.cc.component_geometry", VISUAL_REVIEW, UNVERIFIED,
                    source="SECTION C-C at the 4455 N/S fitting",
                    generated="reviewed B-B connection at Z=5017; plates ~4713..5017",
                    source_citation=SOURCE_SECTION_CC["citation"],
                    detail="the section view reproduces the source's plate outlines and "
                           "near/far labels, but the reviewed 3D B-B placement is not "
                           "reconciled with the source section plane at 4455. "
                           "Component-geometry parity is UNVERIFIED."))
        # MILESTONE 6A — PL018's SECTION-C-C representation is not resolved by the source.
        # The section draws the plate EDGE-ON with bolt heads and an adjacent L-shaped
        # bracket, and dimensions NO hole spacing. The explicit 2 X 18 layout is stated only
        # in VIEW B-B (96|140|62 along 298; 31|129 across 160). The generated face view keeps
        # its single circle; a second hole is deliberately not placed, because which bolt
        # line the section crosses is an engineering decision, not a spacing inference.
        # Added AFTER `section_ok`, so an UNVERIFIED visual item cannot turn the text gate red.
        add(_result("section.cc.pl018_representation", VISUAL_REVIEW, UNVERIFIED,
                    source="SECTION C-C: PL018 edge-on; hole spacing not dimensioned here",
                    generated="face view; one 18 mm circle at the VIEW B-B 96/31 position",
                    source_citation=SOURCE_SECTION_CC["citation"],
                    detail="the source's SECTION C-C draws PL018 edge-on with undimensioned "
                           "bolt heads and an adjacent L-shaped bracket. Its 2 X 18 layout "
                           "(96|140|62 along 298; 31|129 across 160) is dimensioned only in "
                           "VIEW B-B. The section's own profile/orientation is therefore "
                           "UNVERIFIED. Resolution requires an engineering decision: either "
                           "fix how the SECTION C-C plane crosses PL018 (which bolt line, "
                           "and how the L-shaped bracket is represented), or approve a "
                           "face-on presentation using VIEW B-B's explicit 96/236 positions "
                           "with the 31 mm offset — not a fabricated second hole."))

    add(_result("presentation.source_overall_elevation_section_c_c",
                VISUAL_REVIEW, MATCH if overall_ok and section_ok else MISSING,
                source=list(SOURCE_REQUIRED_VIEWS),
                generated={"OVERALL ELEVATION": bool(overall_ok),
                           "SECTION C-C": bool(section_ok)},
                detail="" if overall_ok and section_ok else
                "one or more required source views are absent or fail their text checks."))

    # ---- engineering review ---------------------------------------------------------
    add(_result("engineering.adequacy", ENGINEERING_REVIEW, UNVERIFIED,
                detail="parity compares generated output with the source; it does not "
                       "establish structural adequacy, code compliance or fabrication "
                       "readiness. Independent engineering/fabricator review remains "
                       "required."))

    return ParityReport(
        source_identity=(
            ("drawing_id", SOURCE_DRAWING_ID),
            ("drawing_number", SOURCE_DRAWING_NUMBER),
            ("revision", SOURCE_REVISION),
            ("contract", SOURCE_CONTRACT),
            ("project_name", SOURCE_PROJECT_NAME),
            ("page", SOURCE_PAGE_NUMBER),
            ("page_count", SOURCE_PAGE_COUNT),
            ("sha256", SOURCE_DOCUMENT_SHA256),
        ),
        results=tuple(results),
        source_hash_verified=source_hash_verified,
    )


def _view_text(view) -> str | None:
    """The view's own PDF text, from its evaluated bytes (never a re-read of the source)."""
    if view is None:
        return None
    data = getattr(view, "source_bytes", None)
    if not data:
        return None
    try:
        from io import BytesIO
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)
    except Exception:  # noqa: BLE001 — an unreadable view is a MISSING result
        return None


def _view_needles(field: str, text: str, needles, citation: str) -> ParityResult:
    missing = [needle for needle in needles if needle not in text]
    return _result(
        field, TEXT_LAYER, MATCH if not missing else MISSING,
        source=list(needles), generated=[n for n in needles if n in text],
        source_citation=citation,
        detail="" if not missing else f"missing source view text: {missing}")


def _view_provenance(field: str, view, *, expected_parent: str | None = None) -> ParityResult:
    if expected_parent is not None:
        value = getattr(view, "parent_assembly", None)
        return _result(
            field, PACKAGE_STRUCTURE,
            MATCH if value == expected_parent else MISMATCH,
            source=expected_parent, generated=value)
    observed_hash = getattr(view, "source_document_sha256", None)
    citation = getattr(view, "source_citation", None)
    status = getattr(view, "status", None)
    if observed_hash is None or not citation:
        return _result(field, PACKAGE_STRUCTURE, MISSING,
                       source=SOURCE_DOCUMENT_SHA256, generated=observed_hash,
                       detail="the view records no source hash or citation.")
    if _fold(observed_hash) != _fold(SOURCE_DOCUMENT_SHA256) or status != "VERIFIED":
        return _result(field, PACKAGE_STRUCTURE, MISMATCH,
                       source=SOURCE_DOCUMENT_SHA256, generated=observed_hash,
                       detail="the view's source hash or verification status disagrees.")
    return _result(field, PACKAGE_STRUCTURE, MATCH,
                   source=SOURCE_DOCUMENT_SHA256, generated=observed_hash,
                   source_citation=citation)


def _package_identity_problems(package: FabricationDrawingPackage) -> list[str]:
    """The package's parent-child coherence, stated as exact problems."""
    items = tuple(package.items)
    problems: list[str] = []
    if len({item.drawing_number for item in items}) != len(items):
        problems.append("duplicate drawing number")
    if len({item.source_filename for item in items}) != len(items):
        problems.append("duplicate source artifact")
    primaries = {item.connection_id: item for item in items if item.artifact_kind is None}
    parts = [item for item in items if item.artifact_kind == "SINGLE_PART"]
    seen_marks: set[str] = set()
    for part in parts:
        parent = primaries.get(part.connection_id)
        if parent is None:
            problems.append(f"{part.drawing_number}: no parent connection drawing")
            continue
        if part.package_id != parent.package_id:
            problems.append(f"{part.drawing_number}: contradictory parent package")
        if not part.piece_mark:
            problems.append(f"{part.drawing_number}: no piece mark")
        elif part.piece_mark.upper() in seen_marks:
            problems.append(f"duplicate piece mark {part.piece_mark}")
        else:
            seen_marks.add(part.piece_mark.upper())
    return problems
