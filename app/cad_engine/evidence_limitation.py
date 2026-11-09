"""MILESTONE 17 — STRUCTURED EVIDENCE LIMITATIONS AND PROVENANCE.

WHAT THIS IS
============
A typed, auditable record for every project-level limitation, ambiguity, conflict,
unconfirmed document and page ambiguity carried by a `ProjectCoverageResult`.

The record keeps:

  * a stable limitation id;
  * a closed category and origin;
  * exact scope/document/drawing/revision/page/requirement identities when known;
  * the explanation and the legacy free-text message;
  * a closed relevance state (BLOCKING, INFORMATIONAL, UNKNOWN);
  * the evidence supporting an INFORMATIONAL classification.

RELEVANCE
=========
  BLOCKING      the limitation must prevent review eligibility.
  UNKNOWN       relevance cannot be established; treated as blocking.
  INFORMATIONAL the limitation is non-blocking ONLY when it carries an explicit link to a
                scope/document/drawing/requirement and explicit relevance evidence.

A caller cannot make a limitation INFORMATIONAL with a bare assertion: the record must
carry both a supporting link and relevance evidence. The adapter in this module does not
create INFORMATIONAL records for free-text limitations, unconfirmed-document labels or
source-issue conflicts. It only classifies a page ambiguity as INFORMATIONAL when every
REQUIRED requirement states a source page and none matches the ambiguity's known
document/page identity; if any required requirement lacks a page identity, the result is
UNKNOWN.

PROVENANCE
==========
When the coverage result preserves it, a free-text limitation's origin is reported as the
source set, the delivered inventory or the coverage union itself. Matching text from two
producers remains two records; text alone never proves two limitations are one fact.
Limitations recorded by a source document carry that document's exact id/hash. Limitations
recorded at a scoped package-inventory boundary carry the scope id, inventory id, producer
(PACKAGE_INVENTORY or SCOPE) and the supported source document identity; the same text
from two scopes, or from both producers, is never merged. Unconfirmed-document labels carry
the source document id/hash only when the coverage result exposes exactly one matching
structured identity. Requirement-level records carry the scope id. Malformed
page-ambiguity fields are treated as absent (UNKNOWN), never repaired.

NO INFERENCE
============
Missing document ids, hashes, drawing numbers, revisions, pages or requirement ids remain
None. Nothing is filled from a filename, label, text match or proximity.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any

from app.cad_engine.package_coverage import DISPOSITION_REQUIRED
from app.cad_engine.project_coverage import (
    ProjectCoverageResult,
    ProjectRequirementCoverage,
)
from app.cad_engine.project_deliverable_inventory import (
    SCOPE_LIMITATION_PACKAGE_INVENTORY,
    SCOPE_LIMITATION_SCOPE,
)

__all__ = [
    "CATEGORY_LIMITATION", "CATEGORY_AMBIGUITY", "CATEGORY_CONFLICT",
    "CATEGORY_UNCONFIRMED_DOCUMENT", "CATEGORY_PAGE_AMBIGUITY",
    "CATEGORIES",
    "ORIGIN_PROJECT_COVERAGE", "ORIGIN_PROJECT_SOURCE_SET",
    "ORIGIN_PROJECT_DELIVERABLE_INVENTORY", "ORIGIN_SCOPE_INVENTORY",
    "ORIGIN_REQUIREMENT", "ORIGIN_SOURCE_ISSUE", "ORIGIN_SOURCE_DOCUMENT",
    "ORIGIN_SOURCE_PAGE", "ORIGINS",
    "RELEVANCE_BLOCKING", "RELEVANCE_INFORMATIONAL", "RELEVANCE_UNKNOWN",
    "RELEVANCE_STATES",
    "LIMITATION_SOURCE_PACKAGE_INVENTORY", "LIMITATION_SOURCE_SCOPE",
    "LIMITATION_SOURCES",
    "EvidenceLimitation", "EvidenceLimitationSet",
    "evidence_limitations_for_project_coverage",
]

CATEGORY_LIMITATION = "LIMITATION"
CATEGORY_AMBIGUITY = "AMBIGUITY"
CATEGORY_CONFLICT = "CONFLICT"
CATEGORY_UNCONFIRMED_DOCUMENT = "UNCONFIRMED_DOCUMENT"
CATEGORY_PAGE_AMBIGUITY = "PAGE_AMBIGUITY"
CATEGORIES = (
    CATEGORY_LIMITATION, CATEGORY_AMBIGUITY, CATEGORY_CONFLICT,
    CATEGORY_UNCONFIRMED_DOCUMENT, CATEGORY_PAGE_AMBIGUITY,
)

ORIGIN_PROJECT_COVERAGE = "PROJECT_COVERAGE"
ORIGIN_PROJECT_SOURCE_SET = "PROJECT_SOURCE_SET"
ORIGIN_PROJECT_DELIVERABLE_INVENTORY = "PROJECT_DELIVERABLE_INVENTORY"
ORIGIN_SCOPE_INVENTORY = "SCOPE_INVENTORY"
ORIGIN_REQUIREMENT = "REQUIREMENT"
ORIGIN_SOURCE_ISSUE = "SOURCE_ISSUE"
ORIGIN_SOURCE_DOCUMENT = "SOURCE_DOCUMENT"
ORIGIN_SOURCE_PAGE = "SOURCE_PAGE"
ORIGINS = (
    ORIGIN_PROJECT_COVERAGE, ORIGIN_PROJECT_SOURCE_SET,
    ORIGIN_PROJECT_DELIVERABLE_INVENTORY, ORIGIN_SCOPE_INVENTORY,
    ORIGIN_REQUIREMENT, ORIGIN_SOURCE_ISSUE, ORIGIN_SOURCE_DOCUMENT,
    ORIGIN_SOURCE_PAGE,
)

RELEVANCE_BLOCKING = "BLOCKING"
RELEVANCE_INFORMATIONAL = "INFORMATIONAL"
RELEVANCE_UNKNOWN = "UNKNOWN"
RELEVANCE_STATES = (
    RELEVANCE_BLOCKING, RELEVANCE_INFORMATIONAL, RELEVANCE_UNKNOWN,
)

#: Which boundary recorded a scope limitation. Mirrors the project-inventory vocabulary.
LIMITATION_SOURCE_PACKAGE_INVENTORY = SCOPE_LIMITATION_PACKAGE_INVENTORY
LIMITATION_SOURCE_SCOPE = SCOPE_LIMITATION_SCOPE
LIMITATION_SOURCES = (
    LIMITATION_SOURCE_PACKAGE_INVENTORY, LIMITATION_SOURCE_SCOPE,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _optional_sha(value: Any, name: str) -> str | None:
    if value is None:
        return None
    value = _text(value, name).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest.")
    return value


def _optional_page(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive int or None.")
    return value


@dataclasses.dataclass(frozen=True)
class EvidenceLimitation:
    """One typed evidence limitation with provenance and relevance."""
    limitation_id: str
    category: str
    origin: str
    explanation: str
    relevance: str
    scope_id: str | None = None
    source_document_id: str | None = None
    source_document_sha256: str | None = None
    drawing_number: str | None = None
    revision: str | None = None
    source_page: int | None = None
    requirement_id: str | None = None
    inventory_id: str | None = None
    limitation_source: str | None = None
    relevance_evidence: str | None = None
    legacy_text: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "limitation_id", _text(self.limitation_id, "limitation_id"))
        if self.category not in CATEGORIES:
            raise ValueError(
                f"category must be one of {list(CATEGORIES)} (got {self.category!r}).")
        if self.origin not in ORIGINS:
            raise ValueError(
                f"origin must be one of {list(ORIGINS)} (got {self.origin!r}).")
        object.__setattr__(
            self, "explanation", _text(self.explanation, "explanation"))
        if self.relevance not in RELEVANCE_STATES:
            raise ValueError(
                f"relevance must be one of {list(RELEVANCE_STATES)} "
                f"(got {self.relevance!r}).")
        object.__setattr__(
            self, "scope_id", _optional_text(self.scope_id, "scope_id"))
        object.__setattr__(
            self, "source_document_id",
            _optional_text(self.source_document_id, "source_document_id"))
        object.__setattr__(
            self, "source_document_sha256",
            _optional_sha(self.source_document_sha256, "source_document_sha256"))
        object.__setattr__(
            self, "drawing_number", _optional_text(self.drawing_number, "drawing_number"))
        object.__setattr__(
            self, "revision", _optional_text(self.revision, "revision"))
        object.__setattr__(
            self, "source_page", _optional_page(self.source_page, "source_page"))
        object.__setattr__(
            self, "requirement_id", _optional_text(self.requirement_id, "requirement_id"))
        object.__setattr__(
            self, "inventory_id", _optional_text(self.inventory_id, "inventory_id"))
        if self.limitation_source is not None \
                and self.limitation_source not in LIMITATION_SOURCES:
            raise ValueError(
                f"limitation_source must be one of {list(LIMITATION_SOURCES)} or None "
                f"(got {self.limitation_source!r}).")
        object.__setattr__(
            self, "relevance_evidence",
            _optional_text(self.relevance_evidence, "relevance_evidence"))
        object.__setattr__(
            self, "legacy_text", _optional_text(self.legacy_text, "legacy_text"))

        if self.relevance == RELEVANCE_INFORMATIONAL:
            if self.relevance_evidence is None:
                raise ValueError(
                    "INFORMATIONAL relevance requires explicit relevance_evidence.")
            links = (
                self.scope_id, self.source_document_id, self.source_document_sha256,
                self.drawing_number, self.requirement_id,
            )
            if not any(value is not None for value in links):
                raise ValueError(
                    "INFORMATIONAL relevance requires an explicit scope/document/"
                    "drawing/requirement link; a caller assertion alone is not evidence.")

    @property
    def is_blocking(self) -> bool:
        """UNKNOWN is blocking: relevance was not established."""
        return self.relevance in (RELEVANCE_BLOCKING, RELEVANCE_UNKNOWN)

    @property
    def is_informational(self) -> bool:
        return self.relevance == RELEVANCE_INFORMATIONAL

    @property
    def is_unknown(self) -> bool:
        return self.relevance == RELEVANCE_UNKNOWN

    def as_dict(self) -> dict[str, Any]:
        return {
            "limitation_id": self.limitation_id,
            "category": self.category,
            "origin": self.origin,
            "scope_id": self.scope_id,
            "source_document_id": self.source_document_id,
            "source_document_sha256": self.source_document_sha256,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "source_page": self.source_page,
            "requirement_id": self.requirement_id,
            "inventory_id": self.inventory_id,
            "limitation_source": self.limitation_source,
            "explanation": self.explanation,
            "relevance": self.relevance,
            "relevance_evidence": self.relevance_evidence,
            "legacy_text": self.legacy_text,
        }


@dataclasses.dataclass(frozen=True)
class EvidenceLimitationSet:
    limitations: tuple[EvidenceLimitation, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.limitations, tuple):
            raise TypeError("limitations must be a tuple.")
        if not all(isinstance(item, EvidenceLimitation) for item in self.limitations):
            raise TypeError("limitations must contain EvidenceLimitation values.")
        ids = [item.limitation_id for item in self.limitations]
        if len(set(ids)) != len(ids):
            raise ValueError("limitation_id values must be unique.")
        object.__setattr__(
            self, "limitations",
            tuple(sorted(self.limitations,
                         key=lambda item: (item.origin, item.category,
                                           item.limitation_id))))

    @property
    def blocking(self) -> tuple[EvidenceLimitation, ...]:
        return tuple(item for item in self.limitations if item.is_blocking)

    @property
    def informational(self) -> tuple[EvidenceLimitation, ...]:
        return tuple(item for item in self.limitations if item.is_informational)

    @property
    def unknown(self) -> tuple[EvidenceLimitation, ...]:
        return tuple(item for item in self.limitations if item.is_unknown)

    def by_id(self, limitation_id: str) -> EvidenceLimitation | None:
        return next((item for item in self.limitations
                     if item.limitation_id == limitation_id), None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "blocking_count": len(self.blocking),
            "unknown_count": len(self.unknown),
            "informational_count": len(self.informational),
            "limitations": [item.as_dict() for item in self.limitations],
        }


def _page_ambiguity_relevance(
    page: int | None,
    document_id: str | None,
    content_sha256: str | None,
    required: tuple[ProjectRequirementCoverage, ...],
) -> tuple[str, str | None, str | None]:
    """Return (relevance, evidence, requirement_id).

    A single definite match is linked to its requirement. Two or more matches are
    ambiguous, so no requirement is chosen; the ambiguity still blocks.
    """
    if page is None:
        return RELEVANCE_UNKNOWN, (
            "the page ambiguity states no usable page number."), None
    if document_id is None and content_sha256 is None:
        return RELEVANCE_UNKNOWN, (
            "the page ambiguity states no document identity."), None
    if not required:
        return RELEVANCE_UNKNOWN, (
            "no REQUIRED requirement exists to establish relevance."), None
    if any(result.source_page is None for result in required):
        return RELEVANCE_UNKNOWN, (
            "one or more REQUIRED requirements state no source page; relevance cannot be "
            "excluded."), None
    matches: list[str] = []
    for result in required:
        if result.source_page != page:
            continue
        if document_id is not None and result.source_document_id is not None \
                and document_id != result.source_document_id:
            continue
        if content_sha256 is not None and result.source_document_sha256 is not None \
                and content_sha256 != result.source_document_sha256:
            continue
        if document_id is not None and result.source_document_id is None \
                and content_sha256 is not None and result.source_document_sha256 is None:
            return RELEVANCE_UNKNOWN, (
                "the matching required requirement has no document identity to "
                "compare."), None
        matches.append(result.requirement_id)
    if matches:
        unique = sorted(set(matches))
        if len(unique) == 1:
            return RELEVANCE_BLOCKING, (
                "the page ambiguity matches a REQUIRED requirement's source "
                "page/document."), unique[0]
        return RELEVANCE_BLOCKING, (
            f"the page ambiguity matches {len(unique)} REQUIRED requirements' source "
            "pages/documents; no single requirement is chosen."), None
    return RELEVANCE_INFORMATIONAL, (
        "every REQUIRED requirement states a source page, and none matches this page "
        "ambiguity's known document/page identity."), None


def evidence_limitations_for_project_coverage(
    coverage: ProjectCoverageResult,
) -> EvidenceLimitationSet:
    """Adapt a coverage result into typed, provenance-preserving limitations."""
    if not isinstance(coverage, ProjectCoverageResult):
        raise TypeError("coverage must be a ProjectCoverageResult.")
    limitations: list[EvidenceLimitation] = []
    source_limitations = tuple(dict.fromkeys(
        getattr(coverage, "source_set_limitations", ()) or ()))
    inventory_limitations = tuple(dict.fromkeys(
        getattr(coverage, "inventory_limitations", ()) or ()))

    # The two project-level producers are reported separately even when their text
    # matches: matching text is not proof that two limitations are the same fact.
    for index, text in enumerate(source_limitations, start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.limitation.source-set.{index}",
            category=CATEGORY_LIMITATION,
            origin=ORIGIN_PROJECT_SOURCE_SET,
            explanation=text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=text,
        ))
    for index, text in enumerate(inventory_limitations, start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.limitation.inventory.{index}",
            category=CATEGORY_LIMITATION,
            origin=ORIGIN_PROJECT_DELIVERABLE_INVENTORY,
            explanation=text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=text,
        ))
    attributed = set(source_limitations) | set(inventory_limitations)
    for index, text in enumerate(
            (text for text in coverage.limitations if text not in attributed),
            start=1):
        # Entries that cannot be attributed to one producer stay at the coverage
        # boundary; they remain UNKNOWN and blocking.
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.limitation.{index}",
            category=CATEGORY_LIMITATION,
            origin=ORIGIN_PROJECT_COVERAGE,
            explanation=text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=text,
        ))
    for index, text in enumerate(coverage.ambiguities, start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.ambiguity.{index}",
            category=CATEGORY_AMBIGUITY,
            origin=ORIGIN_PROJECT_COVERAGE,
            explanation=text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=text,
        ))
    for index, text in enumerate(coverage.conflicts, start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.conflict.{index}",
            category=CATEGORY_CONFLICT,
            origin=ORIGIN_PROJECT_COVERAGE,
            explanation=text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=text,
        ))
    for index, limitation in enumerate(
            getattr(coverage, "document_limitations", ()) or (), start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"document-limitation.{index}",
            category=CATEGORY_LIMITATION,
            origin=ORIGIN_SOURCE_DOCUMENT,
            source_document_id=limitation.document_id,
            source_document_sha256=limitation.content_sha256,
            explanation=limitation.text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=limitation.text,
        ))
    for index, limitation in enumerate(
            getattr(coverage, "scope_limitations", ()) or (), start=1):
        limitations.append(EvidenceLimitation(
            limitation_id=f"scope-limitation.{index}",
            category=CATEGORY_LIMITATION,
            origin=ORIGIN_SCOPE_INVENTORY,
            scope_id=limitation.scope_id,
            inventory_id=limitation.inventory_id,
            limitation_source=limitation.producer,
            source_document_id=limitation.source_document_id,
            source_document_sha256=limitation.source_document_sha256,
            explanation=limitation.text,
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=limitation.text,
        ))
    refs_by_label: dict[str, list[dict[str, Any]]] = {}
    for ref in getattr(coverage, "source_unconfirmed_document_refs", ()) or ():
        if isinstance(ref, dict) and isinstance(ref.get("label"), str):
            refs_by_label.setdefault(ref["label"], []).append(ref)
    for index, label in enumerate(coverage.source_unconfirmed_documents, start=1):
        refs = refs_by_label.get(label, ())
        # Only an unambiguous structured match may supply identity. A label that names
        # more than one document is left unlinked rather than repaired.
        ref = refs[0] if len(refs) == 1 else None
        document_id = ref.get("document_id") if ref is not None else None
        if not isinstance(document_id, str) or not document_id.strip():
            document_id = None
        content_sha256 = ref.get("content_sha256") if ref is not None else None
        if not isinstance(content_sha256, str) \
                or not _SHA256.fullmatch(content_sha256.lower()):
            content_sha256 = None
        else:
            content_sha256 = content_sha256.lower()
        identified = document_id is not None or content_sha256 is not None
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.unconfirmed-document.{index}",
            category=CATEGORY_UNCONFIRMED_DOCUMENT,
            origin=ORIGIN_SOURCE_DOCUMENT,
            source_document_id=document_id,
            source_document_sha256=content_sha256,
            explanation=(
                f"source document {label!r} is not confirmed applicable; "
                + ("the source set identifies this document, but applicability is still "
                   "unconfirmed."
                   if identified else
                   "the coverage result exposes no unambiguous document id or hash for a "
                   "relevance comparison.")),
            relevance=RELEVANCE_UNKNOWN,
            legacy_text=label,
        ))
    for index, conflict in enumerate(coverage.source_issue_conflicts, start=1):
        drawing = conflict.get("drawing_number") if isinstance(conflict, dict) else None
        if not isinstance(drawing, str) or not drawing.strip():
            drawing = None
        issues = conflict.get("issues") if isinstance(conflict, dict) else None
        issues = issues if isinstance(issues, (list, tuple)) else ()
        issue_dicts = [issue for issue in issues if isinstance(issue, dict)]
        revisions = sorted({
            issue["revision"] for issue in issue_dicts
            if isinstance(issue.get("revision"), str) and issue["revision"].strip()})
        statuses = sorted({
            issue["issue_status"] for issue in issue_dicts
            if isinstance(issue.get("issue_status"), str)
            and issue["issue_status"].strip()})
        # A singular identity is reported only when EVERY issue states the same value.
        # If any issue is silent, the conflict remains unlinked rather than half-linked.
        raw_sha_values = [issue.get("document_sha256") for issue in issue_dicts]
        if issue_dicts and all(
                isinstance(value, str) and _SHA256.fullmatch(value.lower())
                for value in raw_sha_values) \
                and len({value.lower() for value in raw_sha_values}) == 1:
            source_document_sha256 = raw_sha_values[0].lower()
        else:
            source_document_sha256 = None
        raw_document_ids = [issue.get("document_id") for issue in issue_dicts]
        if issue_dicts and all(
                isinstance(value, str) and value.strip()
                for value in raw_document_ids) \
                and len(set(raw_document_ids)) == 1:
            source_document_id = raw_document_ids[0]
        else:
            source_document_id = None
        raw_revisions = [issue.get("revision") for issue in issue_dicts]
        if issue_dicts and all(
                isinstance(value, str) and value.strip()
                for value in raw_revisions) \
                and len(set(raw_revisions)) == 1:
            revision = raw_revisions[0]
        else:
            revision = None
        detail = f"source issue conflict for drawing {drawing!r}"
        if revisions:
            detail += f" across revisions {revisions!r}"
        if statuses:
            detail += f" ({', '.join(statuses)})"
        detail += "; no governing issue is chosen."
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.source-issue-conflict.{index}",
            category=CATEGORY_CONFLICT,
            origin=ORIGIN_SOURCE_ISSUE,
            drawing_number=drawing,
            revision=revision,
            source_document_id=source_document_id,
            source_document_sha256=source_document_sha256,
            explanation=detail,
            relevance=RELEVANCE_BLOCKING,
            relevance_evidence=(
                "the issue register reports more than one current issue and no explicit "
                "supersession." if len(issues) > 1 else
                "the coverage result records an unresolved source issue conflict and no "
                "governing issue is chosen."),
        ))

    required = tuple(result for result in coverage.results
                     if result.disposition == DISPOSITION_REQUIRED)
    for index, ambiguity in enumerate(coverage.source_page_ambiguities, start=1):
        raw = ambiguity if isinstance(ambiguity, dict) else {"reason": str(ambiguity)}
        page = raw.get("page_number")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            # A malformed page number is absent, never repaired. Relevance stays UNKNOWN.
            page = None
        document_id = raw.get("document_id")
        if not isinstance(document_id, str) or not document_id.strip():
            document_id = None
        content_sha256 = raw.get("content_sha256")
        if not isinstance(content_sha256, str) \
                or not _SHA256.fullmatch(content_sha256.lower()):
            content_sha256 = None
        else:
            content_sha256 = content_sha256.lower()
        legacy = raw.get("reason")
        if not isinstance(legacy, str) or not legacy.strip():
            legacy = None
        relevance, evidence, requirement_id = _page_ambiguity_relevance(
            page, document_id, content_sha256, required)
        limitations.append(EvidenceLimitation(
            limitation_id=f"coverage.page-ambiguity.{index}",
            category=CATEGORY_PAGE_AMBIGUITY,
            origin=ORIGIN_SOURCE_PAGE,
            requirement_id=requirement_id,
            source_document_id=document_id,
            source_document_sha256=content_sha256,
            source_page=page,
            explanation=(
                "source page ambiguity: "
                f"{legacy or 'no reason recorded'} at page {page!r}."),
            relevance=relevance,
            relevance_evidence=evidence,
            legacy_text=legacy,
        ))

    for result_index, result in enumerate(coverage.results, start=1):
        for conflict_index, conflict in enumerate(result.unresolved_conflicts, start=1):
            limitations.append(EvidenceLimitation(
                limitation_id=(
                    f"requirement.{result_index}.conflict.{conflict_index}"),
                category=CATEGORY_CONFLICT,
                origin=ORIGIN_REQUIREMENT,
                source_document_id=result.source_document_id,
                source_document_sha256=result.source_document_sha256,
                drawing_number=result.drawing_number,
                revision=result.revision,
                source_page=result.source_page,
                requirement_id=result.requirement_id,
                scope_id=getattr(result, "scope_id", None),
                explanation=conflict,
                relevance=RELEVANCE_BLOCKING,
                relevance_evidence=(
                    "the requirement is unresolved and carries this conflict."),
                legacy_text=conflict,
            ))
        for limitation_index, limitation in enumerate(result.limitations, start=1):
            limitations.append(EvidenceLimitation(
                limitation_id=(
                    f"requirement.{result_index}.limitation.{limitation_index}"),
                category=CATEGORY_LIMITATION,
                origin=ORIGIN_REQUIREMENT,
                source_document_id=result.source_document_id,
                source_document_sha256=result.source_document_sha256,
                drawing_number=result.drawing_number,
                revision=result.revision,
                source_page=result.source_page,
                requirement_id=result.requirement_id,
                scope_id=getattr(result, "scope_id", None),
                explanation=limitation,
                relevance=RELEVANCE_UNKNOWN,
                legacy_text=limitation,
            ))
    return EvidenceLimitationSet(tuple(limitations))
