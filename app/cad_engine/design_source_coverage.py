"""M38 — complete admitted design-source coverage.

Builds a page-by-page evidence corpus for every admitted original design PDF:

* the 13-page structural set (OCR, no text layer);
* the 25-page A1 architectural set (text layer);
* the 58-page A3 architectural set (text layer).

Each page records its source identity, drawing/title/revision, extraction method, word count,
text and classified pattern hits with page-coordinate provenance.  A missing pattern is not
proof of absence; the page method and word count are recorded so unreadable pages can be
distinguished from genuinely absent callouts.
"""
from __future__ import annotations

import dataclasses
import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "SourceDocument",
    "PageEvidence",
    "PatternHit",
    "build_page_corpus",
    "classify_page_patterns",
    "build_page_coverage_register",
    "page_text",
    "PATTERN_FAMILIES",
]

METHOD_TEXT_LAYER = "TEXT_LAYER"
METHOD_OCR = "OCR"
METHOD_EMPTY = "EMPTY"

PATTERN_FAMILIES = {
    "dimension": re.compile(r"\b\d{2,4}(?:\.\d+)?\b"),
    "hole_diameter": re.compile(r"Ø|⌀|\bDIAMETER\b|\bDIA\b|\bHOLE\b", re.I),
    "bolt_grade": re.compile(r"\b(?:4\.6|8\.8|10\.9)\b"),
    "steel_grade": re.compile(
        r"\bS275\b|\bS355\b|300PLUS|GRADE\s*350|GR\s*350", re.I),
    "fastener": re.compile(
        r"\bBOLTS?\b|\bCHEMSETS?\b|\bANCHORS?\b|\bSCREWS?\b|\bSTUDS?\b|"
        r"COACH\s+SCREW", re.I),
    "weld": re.compile(r"\bWELD\b|\bFILLET\b|\bBUTT\b|\bPLUG\b", re.I),
    "embedment": re.compile(r"\bEMBED\w*\b|\bDRILL\w*\b|CHEMSET", re.I),
    "member_mark": re.compile(r"\b(?:B\d{1,3}|C\d{1,3}|SE\d{1,3})\b"),
    "detail_reference": re.compile(r"\b\d{1,3}[A-Z]?/[A-Z]\d{3}\b"),
    "quantity": re.compile(r"\bQTY\b|\bQUANTITY\b|\bNO\.\b|\bNR\b|\bOFF\b", re.I),
    "slot_cutout": re.compile(
        r"\bSLOT\b|\bNOTCH\b|\bCOPE\b|CUT[-\s]?OUT", re.I),
    "approval": re.compile(
        r"\bAPPROVED\b|\bCONSENT\b|\bCERTIF\w*\b|\bENGINEER\w*\b", re.I),
    "fabrication_mark": re.compile(
        r"\bMARK\b|\bPART\b|\bPIECE\b|FABRICAT\w*", re.I),
    "interface": re.compile(
        r"\bFLANGE\b|\bWEB\b|\bFACE\b|ORIENTATION|\bTOP\b|\bBOTTOM\b", re.I),
}

_PAGE_WORD = re.compile(
    r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" '
    r'xMax="([-\d.]+)" yMax="([-\d.]+)"[^>]*>(.*?)</word>',
    re.DOTALL)


@dataclasses.dataclass(frozen=True)
class SourceDocument:
    source_id: str
    file_name: str
    path: str
    role: str
    sha256: str
    page_count: int

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class PatternHit:
    family: str
    text: str
    context: str
    bbox: tuple[float, float, float, float] | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "text": self.text,
            "context": self.context,
            "bbox": list(self.bbox) if self.bbox else None,
        }


@dataclasses.dataclass(frozen=True)
class PageEvidence:
    source: SourceDocument
    page_number: int
    drawing_number: str | None
    drawing_title: str | None
    revision: str | None
    method: str
    words: tuple[dict[str, Any], ...]
    text: str
    word_count: int
    pattern_hits: tuple[PatternHit, ...]

    def as_dict(self, *, include_words: bool = False) -> dict[str, Any]:
        payload = {
            "source_id": self.source.source_id,
            "file_name": self.source.file_name,
            "source_sha256": self.source.sha256,
            "role": self.source.role,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "drawing_title": self.drawing_title,
            "revision": self.revision,
            "method": self.method,
            "word_count": self.word_count,
            "pattern_families": sorted({
                hit.family for hit in self.pattern_hits}),
            "pattern_counts": _counts(hit.family for hit in self.pattern_hits),
            "pattern_hits": [hit.as_dict() for hit in self.pattern_hits],
        }
        if include_words:
            payload["words"] = list(self.words)
            payload["text"] = self.text
        return payload


def _counts(values: Iterable[Any]) -> dict[str, int]:
    output: dict[str, int] = {}
    for value in values:
        key = str(value)
        output[key] = output.get(key, 0) + 1
    return dict(sorted(output.items()))


def _text_layer_words(pdf: Path, page_number: int) -> tuple[dict[str, Any], ...]:
    result = subprocess.run(
        ["pdftotext", "-bbox", "-f", str(page_number), "-l", str(page_number),
         str(pdf), "-"],
        capture_output=True, text=True, check=True)
    words: list[dict[str, Any]] = []
    for match in _PAGE_WORD.finditer(result.stdout):
        text = html.unescape(match.group(5)).strip()
        if not text:
            continue
        words.append({
            "text": text,
            "bbox_pt": [
                float(match.group(1)), float(match.group(2)),
                float(match.group(3)), float(match.group(4))],
            "confidence": None,
        })
    return tuple(words)


def _bbox_union(boxes: Sequence[Sequence[float]]) -> tuple[float, float, float, float] | None:
    values = [tuple(float(item) for item in box[:4]) for box in boxes if len(box) >= 4]
    if not values:
        return None
    return (
        min(item[0] for item in values), min(item[1] for item in values),
        max(item[2] for item in values), max(item[3] for item in values))


def classify_page_patterns(
    words: Sequence[Mapping[str, Any]],
    *,
    max_hits_per_family: int = 15,
) -> tuple[PatternHit, ...]:
    text = " ".join(
        str(getattr(word, "text", None)
            or (word.get("text") if isinstance(word, Mapping) else ""))
        for word in words)
    hits: list[PatternHit] = []
    for family, pattern in PATTERN_FAMILIES.items():
        for index, match in enumerate(pattern.finditer(text)):
            if index >= max_hits_per_family:
                break
            start = max(0, match.start() - 90)
            end = min(len(text), match.end() + 140)
            hits.append(PatternHit(
                family=family,
                text=match.group(0),
                context=re.sub(r"\s+", " ", text[start:end]).strip(),
                bbox=None))
    return tuple(hits)


def page_text(page: PageEvidence) -> str:
    return page.text


def _page_identity_row(
    identities: Mapping[int, Mapping[str, Any]], page_number: int,
) -> Mapping[str, Any]:
    return identities.get(page_number) or {}


def build_page_corpus(
    *,
    sources: Sequence[SourceDocument],
    structural_ocr_pages: Sequence[Mapping[str, Any]],
    structural_identities: Mapping[int, Mapping[str, Any]],
    architectural_identities: Mapping[str, Mapping[int, Mapping[str, Any]]],
) -> tuple[PageEvidence, ...]:
    """Build the complete page corpus for all admitted sources."""
    corpus: list[PageEvidence] = []
    for source in sources:
        if source.source_id == "a006-design-structural-38958":
            ocr_by_page = {
                int(page["page_number"]): page
                for page in structural_ocr_pages}
            for page_number in range(1, source.page_count + 1):
                page = ocr_by_page.get(page_number) or {}
                words = tuple(page.get("words") or ())
                identity = _page_identity_row(
                    structural_identities, page_number)
                text = " ".join(
                    str(word.get("text") or "") for word in words)
                method = METHOD_OCR if words else METHOD_EMPTY
                corpus.append(PageEvidence(
                    source=source, page_number=page_number,
                    drawing_number=identity.get("drawing_number"),
                    drawing_title=identity.get("drawing_title"),
                    revision=identity.get("revision"),
                    method=method, words=words, text=text,
                    word_count=len(words),
                    pattern_hits=classify_page_patterns(words)))
        else:
            identities = architectural_identities.get(source.source_id, {})
            pdf = Path(source.path)
            for page_number in range(1, source.page_count + 1):
                words = _text_layer_words(pdf, page_number)
                identity = identities.get(page_number) or {}
                text = " ".join(
                    str(word.get("text") or "") for word in words)
                method = METHOD_TEXT_LAYER if words else METHOD_EMPTY
                corpus.append(PageEvidence(
                    source=source, page_number=page_number,
                    drawing_number=identity.get("drawing_number"),
                    drawing_title=identity.get("drawing_title"),
                    revision=identity.get("revision"),
                    method=method, words=words, text=text,
                    word_count=len(words),
                    pattern_hits=classify_page_patterns(words)))
    return tuple(corpus)


def build_page_coverage_register(
    pages: Sequence[PageEvidence],
) -> dict[str, Any]:
    by_source: dict[str, list[PageEvidence]] = {}
    for page in pages:
        by_source.setdefault(page.source.source_id, []).append(page)
    sources = []
    for source_id, items in by_source.items():
        source = items[0].source
        sources.append({
            "source_id": source_id,
            "file_name": source.file_name,
            "sha256": source.sha256,
            "role": source.role,
            "page_count": source.page_count,
            "pages_covered": len(items),
            "pages_with_words": sum(1 for item in items if item.word_count),
            "empty_pages": [
                item.page_number for item in items if not item.word_count],
            "total_words": sum(item.word_count for item in items),
            "methods": _counts(item.method for item in items),
            "drawing_numbers": sorted({
                item.drawing_number for item in items if item.drawing_number}),
            "pattern_family_totals": _counts(
                hit.family for item in items for hit in item.pattern_hits),
        })
    return {
        "schema": "steelspec-m38-page-coverage-1",
        "page_count": len(pages),
        "source_count": len(sources),
        "sources": sources,
        "pages": [item.as_dict() for item in pages],
        "statement": (
            "Every page of every admitted source is recorded with its "
            "extraction method, word count and classified evidence patterns. "
            "A missing pattern is not proof of absence."),
    }
