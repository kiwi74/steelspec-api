"""MILESTONE 16 (Stage 1) — PROJECT SOURCE-SET MODEL.

WHAT THIS IS
============
A small, typed, read-only record of the SOURCE DOCUMENTS a project knows about and the
per-page drawing identities those documents carry.

It answers only:

    what source documents are known, what exact bytes do they claim, what pages do they
    carry, what drawing number/revision does each page state, and what is unconfirmed?

It does NOT decide which document is authoritative, which issue is current, which
revision governs, which role a document has, or whether a document is approved. Those are
separate facts supplied by an explicit role assertion, an explicit source issue, or an
authorised human decision. Discovery is not applicability; applicability is not approval.

BOUNDARIES
==========
  * A page number is scoped to its EXACT document identity. The same page number in two
    documents is two pages, never one merged page.
  * Exact-byte duplicate documents are recognised only when their content SHA-256 values
    match. A filename, page count, drawing number, revision, role or discovery order proves
    nothing about document identity.
  * Drawing numbers and revisions are preserved exactly as captured. `006x`, `007X` and
    `C1136 022X` are not normalised. A drawing number containing embedded whitespace is
    surfaced as AMBIGUOUS rather than repaired.
  * A missing drawing number or revision remains absent and is reported as a page
    ambiguity. Nothing is defaulted.
  * Mixed per-sheet revisions inside one document are preserved. A document-level
    `revision_label` is an assertion, not a substitute for page revisions.
  * An UNKNOWN role or UNCONFIRMED applicability never becomes current, authoritative or
    approved. A non-UNCONFIRMED applicability requires explicit evidence text.
  * Known `SourceIssueIdentity` values are carried only as evidence. Conflicts are
    reported through the existing `SourceIssueRegister`; no governing issue is chosen and
    no supersession is inferred from revision number, date, filename, page count or order.

No filesystem discovery, database access, migration, model call or file write occurs here.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.source_issue import (
    SourceIssueIdentity,
    SourceIssueRegister,
)
from app.cad_engine.source_issue_decisions import (
    SourceIssueDecision,
    SourceIssueDecisionResolution,
    resolve_with_decisions,
)

__all__ = [
    "DOCUMENT_ROLES", "DOCUMENT_ROLE_UNKNOWN",
    "DISCOVERY_DISCOVERED", "DISCOVERY_READ", "DISCOVERY_UNREADABLE",
    "DISCOVERY_STATES",
    "APPLICABILITY_UNCONFIRMED", "APPLICABILITY_CONFIRMED", "APPLICABILITY_OUT_OF_SCOPE",
    "APPLICABILITY_CONFLICT", "APPLICABILITY_STATES",
    "PAGE_PARSED", "PAGE_PARSE_FAILED", "PAGE_STATES",
    "DRAWING_NUMBER_PRESENT", "DRAWING_NUMBER_ABSENT", "DRAWING_NUMBER_AMBIGUOUS",
    "DRAWING_NUMBER_STATES",
    "REVISION_PRESENT", "REVISION_ABSENT", "REVISION_STATES",
    "PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT", "PAGE_AMBIGUITY_DRAWING_NUMBER_AMBIGUOUS",
    "PAGE_AMBIGUITY_REVISION_ABSENT", "PAGE_AMBIGUITY_PARSE_FAILED",
    "SourcePageIdentity", "PageAmbiguity", "DocumentLimitation",
    "DiscoveredSourceDocument", "SourceIssueConflict", "ProjectSourceSet",
]

#: The document-role vocabulary the project schema already enforces. Kept local here so
#: this pure model does not import the database client; a test pins it to the repository.
DOCUMENT_ROLES = (
    "TRANSMITTAL", "STRUCTURAL_GA", "ASSEMBLY", "FABRICATION", "ISOMETRIC",
    "DETAIL", "SCHEDULE", "SPECIFICATION", "ARCHITECTURAL", "UNKNOWN",
)
DOCUMENT_ROLE_UNKNOWN = "UNKNOWN"

DISCOVERY_DISCOVERED = "DISCOVERED"
DISCOVERY_READ = "READ"
DISCOVERY_UNREADABLE = "UNREADABLE"
DISCOVERY_STATES = (DISCOVERY_DISCOVERED, DISCOVERY_READ, DISCOVERY_UNREADABLE)

APPLICABILITY_UNCONFIRMED = "UNCONFIRMED"
APPLICABILITY_CONFIRMED = "CONFIRMED_APPLICABLE"
APPLICABILITY_OUT_OF_SCOPE = "OUT_OF_SCOPE"
APPLICABILITY_CONFLICT = "CONFLICT"
APPLICABILITY_STATES = (
    APPLICABILITY_UNCONFIRMED, APPLICABILITY_CONFIRMED,
    APPLICABILITY_OUT_OF_SCOPE, APPLICABILITY_CONFLICT,
)

PAGE_PARSED = "PARSED"
PAGE_PARSE_FAILED = "PARSE_FAILED"
PAGE_STATES = (PAGE_PARSED, PAGE_PARSE_FAILED)

DRAWING_NUMBER_PRESENT = "PRESENT"
DRAWING_NUMBER_ABSENT = "ABSENT"
DRAWING_NUMBER_AMBIGUOUS = "AMBIGUOUS"
DRAWING_NUMBER_STATES = (
    DRAWING_NUMBER_PRESENT, DRAWING_NUMBER_ABSENT, DRAWING_NUMBER_AMBIGUOUS,
)

REVISION_PRESENT = "PRESENT"
REVISION_ABSENT = "ABSENT"
REVISION_STATES = (REVISION_PRESENT, REVISION_ABSENT)

PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT = "DRAWING_NUMBER_ABSENT"
PAGE_AMBIGUITY_DRAWING_NUMBER_AMBIGUOUS = "DRAWING_NUMBER_AMBIGUOUS"
PAGE_AMBIGUITY_REVISION_ABSENT = "REVISION_ABSENT"
PAGE_AMBIGUITY_PARSE_FAILED = "PARSE_FAILED"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _sha(value: Any, name: str) -> str:
    value = _text(value, name).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest.")
    return value


def _tuple_of_text(values: tuple[str, ...], name: str) -> tuple[str, ...]:
    if not isinstance(values, tuple):
        raise TypeError(f"{name} must be a tuple of strings.")
    return tuple(_text(value, name) for value in values)


@dataclasses.dataclass(frozen=True)
class SourcePageIdentity:
    """One page, scoped to its exact source document identity.

    `document_id` and/or `content_sha256` identify the document. At least one is required;
    a page with neither has no source boundary and is refused. `drawing_number` and
    `revision` are preserved verbatim; None means the page stated none.
    """
    document_id: str | None
    content_sha256: str | None
    page_number: int
    drawing_number: str | None = None
    revision: str | None = None
    parse_state: str = PAGE_PARSED

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "document_id", _optional_text(self.document_id, "document_id"))
        object.__setattr__(
            self, "content_sha256",
            None if self.content_sha256 is None else _sha(
                self.content_sha256, "content_sha256"))
        if self.document_id is None and self.content_sha256 is None:
            raise ValueError(
                "a page must name its source document by document_id or content_sha256; "
                "an unscoped page has no source boundary.")
        if not isinstance(self.page_number, int) or isinstance(self.page_number, bool) \
                or self.page_number < 1:
            raise ValueError("page_number must be a positive int.")
        object.__setattr__(
            self, "drawing_number", _optional_text(self.drawing_number, "drawing_number"))
        object.__setattr__(
            self, "revision", _optional_text(self.revision, "revision"))
        if self.parse_state not in PAGE_STATES:
            raise ValueError(
                f"parse_state must be one of {list(PAGE_STATES)} (got {self.parse_state!r}).")

    @property
    def document_key(self) -> tuple[str | None, str | None]:
        return (self.document_id, self.content_sha256)

    @property
    def drawing_number_state(self) -> str:
        if self.drawing_number is None:
            return DRAWING_NUMBER_ABSENT
        # A sheet number with embedded whitespace is not a single sheet label. It is
        # surfaced as ambiguous; the captured text is left exactly as it was.
        if any(character.isspace() for character in self.drawing_number.strip()):
            return DRAWING_NUMBER_AMBIGUOUS
        return DRAWING_NUMBER_PRESENT

    @property
    def revision_state(self) -> str:
        return REVISION_ABSENT if self.revision is None else REVISION_PRESENT

    @property
    def is_parsed(self) -> bool:
        return self.parse_state == PAGE_PARSED

    @property
    def ambiguity_reasons(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.drawing_number_state == DRAWING_NUMBER_ABSENT:
            reasons.append(PAGE_AMBIGUITY_DRAWING_NUMBER_ABSENT)
        elif self.drawing_number_state == DRAWING_NUMBER_AMBIGUOUS:
            reasons.append(PAGE_AMBIGUITY_DRAWING_NUMBER_AMBIGUOUS)
        if self.revision is None:
            reasons.append(PAGE_AMBIGUITY_REVISION_ABSENT)
        if self.parse_state == PAGE_PARSE_FAILED:
            reasons.append(PAGE_AMBIGUITY_PARSE_FAILED)
        return tuple(reasons)

    @classmethod
    def from_capture(
        cls,
        capture: Mapping[str, Any],
        *,
        document_id: str | None,
        content_sha256: str | None,
    ) -> "SourcePageIdentity":
        """Map one existing page capture to this model. No field is invented or repaired."""
        if not isinstance(capture, Mapping):
            raise TypeError("capture must be a mapping.")
        page_number = capture.get("page_number")
        parse_failed = capture.get("parse_failed", False)
        if not isinstance(parse_failed, bool):
            raise ValueError("capture parse_failed must be a bool when present.")
        return cls(
            document_id=document_id,
            content_sha256=content_sha256,
            page_number=page_number,
            drawing_number=capture.get("drawing_number"),
            revision=capture.get("revision"),
            parse_state=PAGE_PARSE_FAILED if parse_failed else PAGE_PARSED,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "content_sha256": self.content_sha256,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "drawing_number_state": self.drawing_number_state,
            "revision": self.revision,
            "revision_state": self.revision_state,
            "parse_state": self.parse_state,
            "ambiguity_reasons": list(self.ambiguity_reasons),
        }


@dataclasses.dataclass(frozen=True)
class PageAmbiguity:
    """One page-level absence or ambiguity, tied to its document and page."""
    document_id: str | None
    content_sha256: str | None
    page_number: int
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "content_sha256": self.content_sha256,
            "page_number": self.page_number,
            "reason": self.reason,
        }


@dataclasses.dataclass(frozen=True)
class DocumentLimitation:
    """One limitation recorded on one source document, with its exact identity.

    The text is preserved verbatim. The identity is the document's own id and/or hash; a
    limitation is never re-parented to another document. Identical text within the same
    document identity is one limitation; identical text on two documents is two.
    """
    text: str
    document_id: str | None
    content_sha256: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", _text(self.text, "text"))
        object.__setattr__(
            self, "document_id", _optional_text(self.document_id, "document_id"))
        object.__setattr__(
            self, "content_sha256",
            None if self.content_sha256 is None else _sha(
                self.content_sha256, "content_sha256"))
        if self.document_id is None and self.content_sha256 is None:
            raise ValueError(
                "a document limitation must cite its source document identity.")

    @property
    def identity_key(self) -> tuple[str | None, str | None, str]:
        return (self.document_id, self.content_sha256, self.text)

    @property
    def document_label(self) -> str:
        return self.document_id or self.content_sha256 or "unidentified"

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "document_id": self.document_id,
            "content_sha256": self.content_sha256,
            "document_label": self.document_label,
        }


@dataclasses.dataclass(frozen=True)
class DiscoveredSourceDocument:
    """One known source document, its asserted role/applicability, and its pages.

    `discovery_state` says what was read; `applicability_state` says whether a human or
    explicit evidence confirmed that this document belongs to the package. They are
    separate. A non-UNCONFIRMED applicability requires `applicability_evidence`; no
    document becomes CONFIRMED merely because it was discovered.
    """
    document_id: str | None = None
    content_sha256: str | None = None
    source_format: str | None = None
    file_name: str | None = None
    page_count: int | None = None
    role: str = DOCUMENT_ROLE_UNKNOWN
    discovery_state: str = DISCOVERY_DISCOVERED
    applicability_state: str = APPLICABILITY_UNCONFIRMED
    applicability_evidence: str | None = None
    revision_label: str | None = None
    supersedes_document_id: str | None = None
    pages: tuple[SourcePageIdentity, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "document_id", _optional_text(self.document_id, "document_id"))
        object.__setattr__(
            self, "content_sha256",
            None if self.content_sha256 is None else _sha(
                self.content_sha256, "content_sha256"))
        if self.document_id is None and self.content_sha256 is None:
            raise ValueError(
                "a source document must carry a document_id or a content_sha256; "
                "a document with neither has no identity.")
        object.__setattr__(
            self, "source_format", _optional_text(self.source_format, "source_format"))
        object.__setattr__(
            self, "file_name", _optional_text(self.file_name, "file_name"))
        if self.page_count is not None:
            if not isinstance(self.page_count, int) or isinstance(self.page_count, bool) \
                    or self.page_count < 1:
                raise ValueError("page_count must be a positive int or None.")
        if self.role not in DOCUMENT_ROLES:
            raise ValueError(
                f"role must be one of {list(DOCUMENT_ROLES)} (got {self.role!r}).")
        if self.discovery_state not in DISCOVERY_STATES:
            raise ValueError(
                f"discovery_state must be one of {list(DISCOVERY_STATES)} "
                f"(got {self.discovery_state!r}).")
        if self.applicability_state not in APPLICABILITY_STATES:
            raise ValueError(
                f"applicability_state must be one of {list(APPLICABILITY_STATES)} "
                f"(got {self.applicability_state!r}).")
        object.__setattr__(
            self, "applicability_evidence",
            _optional_text(self.applicability_evidence, "applicability_evidence"))
        if self.applicability_state != APPLICABILITY_UNCONFIRMED \
                and self.applicability_evidence is None:
            raise ValueError(
                "a non-UNCONFIRMED applicability requires explicit applicability_evidence; "
                "being discovered or read is not applicability.")
        object.__setattr__(
            self, "revision_label", _optional_text(self.revision_label, "revision_label"))
        object.__setattr__(
            self, "supersedes_document_id",
            _optional_text(self.supersedes_document_id, "supersedes_document_id"))
        if self.supersedes_document_id is not None \
                and self.supersedes_document_id == self.document_id:
            raise ValueError("a document cannot supersede itself.")
        if not isinstance(self.pages, tuple):
            raise TypeError("pages must be a tuple.")
        if not all(isinstance(page, SourcePageIdentity) for page in self.pages):
            raise TypeError("pages must contain SourcePageIdentity values.")
        for page in self.pages:
            if page.document_key != self.identity_key:
                raise ValueError(
                    "a page's document identity does not match the document it is on; "
                    "pages are never re-parented.")
        page_numbers = [page.page_number for page in self.pages]
        if len(set(page_numbers)) != len(page_numbers):
            raise ValueError("a document may not record the same page number twice.")
        object.__setattr__(
            self, "pages", tuple(sorted(self.pages, key=lambda page: page.page_number)))
        parsed = tuple(page for page in self.pages if page.is_parsed)
        if self.discovery_state == DISCOVERY_READ and not parsed:
            raise ValueError("READ requires at least one parsed page.")
        if self.discovery_state == DISCOVERY_UNREADABLE and parsed:
            raise ValueError("UNREADABLE cannot carry a parsed page.")
        if self.discovery_state == DISCOVERY_DISCOVERED and self.pages:
            raise ValueError(
                "DISCOVERED means no reading has been recorded; pages make it READ or "
                "UNREADABLE.")
        object.__setattr__(
            self, "limitations", _tuple_of_text(self.limitations, "limitations"))

    @property
    def identity_key(self) -> tuple[str | None, str | None]:
        return (self.document_id, self.content_sha256)

    @property
    def identity_label(self) -> str:
        return self.document_id or self.content_sha256 or "unidentified"

    @property
    def has_exact_identity(self) -> bool:
        return self.content_sha256 is not None

    @property
    def is_confirmed_applicable(self) -> bool:
        return self.applicability_state == APPLICABILITY_CONFIRMED

    @property
    def is_out_of_scope(self) -> bool:
        return self.applicability_state == APPLICABILITY_OUT_OF_SCOPE

    @property
    def is_conflict(self) -> bool:
        return self.applicability_state == APPLICABILITY_CONFLICT

    @property
    def page_ambiguities(self) -> tuple[PageAmbiguity, ...]:
        return tuple(
            PageAmbiguity(
                document_id=self.document_id,
                content_sha256=self.content_sha256,
                page_number=page.page_number,
                reason=reason,
            )
            for page in self.pages
            for reason in page.ambiguity_reasons
        )

    @classmethod
    def from_captures(
        cls,
        *,
        document_id: str | None,
        content_sha256: str | None,
        captures: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
        source_format: str | None = None,
        file_name: str | None = None,
        page_count: int | None = None,
        role: str = DOCUMENT_ROLE_UNKNOWN,
        discovery_state: str | None = None,
        applicability_state: str = APPLICABILITY_UNCONFIRMED,
        applicability_evidence: str | None = None,
        revision_label: str | None = None,
        supersedes_document_id: str | None = None,
        limitations: tuple[str, ...] = (),
    ) -> "DiscoveredSourceDocument":
        """Build from existing capture mappings. No page or field is invented.

        When `discovery_state` is omitted it is derived ONLY from the captures themselves:
        no pages -> DISCOVERED; at least one parsed page -> READ; captures but no parsed
        page -> UNREADABLE. `page_count` is never inferred from the number of captures.
        """
        if not isinstance(captures, (list, tuple)):
            raise TypeError("captures must be a list or tuple of mappings.")
        pages = tuple(
            SourcePageIdentity.from_capture(
                capture, document_id=document_id, content_sha256=content_sha256)
            for capture in captures
        )
        if discovery_state is None:
            if not pages:
                discovery_state = DISCOVERY_DISCOVERED
            elif any(page.is_parsed for page in pages):
                discovery_state = DISCOVERY_READ
            else:
                discovery_state = DISCOVERY_UNREADABLE
        return cls(
            document_id=document_id,
            content_sha256=content_sha256,
            source_format=source_format,
            file_name=file_name,
            page_count=page_count,
            role=role,
            discovery_state=discovery_state,
            applicability_state=applicability_state,
            applicability_evidence=applicability_evidence,
            revision_label=revision_label,
            supersedes_document_id=supersedes_document_id,
            pages=pages,
            limitations=limitations,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "content_sha256": self.content_sha256,
            "source_format": self.source_format,
            "file_name": self.file_name,
            "page_count": self.page_count,
            "role": self.role,
            "discovery_state": self.discovery_state,
            "applicability_state": self.applicability_state,
            "applicability_evidence": self.applicability_evidence,
            "revision_label": self.revision_label,
            "supersedes_document_id": self.supersedes_document_id,
            "limitations": list(self.limitations),
            "pages": [page.as_dict() for page in self.pages],
        }


@dataclasses.dataclass(frozen=True)
class SourceIssueConflict:
    """The issues the explicit register cannot resolve to one current issue."""
    drawing_number: str
    issues: tuple[SourceIssueIdentity, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "drawing_number": self.drawing_number,
            "issues": [
                {
                    "document_sha256": issue.document_sha256,
                    "drawing_number": issue.drawing_number,
                    "revision": issue.revision,
                    "issue_status": issue.issue_status,
                    "issue_date": (
                        issue.issue_date.isoformat()
                        if isinstance(issue.issue_date, datetime.date) else None),
                    "document_id": issue.document_id,
                    "project_id": issue.project_id,
                    "citation": issue.citation,
                    "approved": issue.is_approved,
                }
                for issue in self.issues
            ],
        }


@dataclasses.dataclass(frozen=True)
class ProjectSourceSet:
    """The known source documents and page identities of one project.

    Documents are kept in the caller's recorded order; pages are sorted by page number
    within each document. No document is selected, no issue is chosen and no role or
    applicability is inferred.
    """
    project_id: str | None
    documents: tuple[DiscoveredSourceDocument, ...]
    source_issues: tuple[SourceIssueIdentity, ...] = ()
    limitations: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "project_id", _optional_text(self.project_id, "project_id"))
        if not isinstance(self.documents, tuple):
            raise TypeError("documents must be a tuple.")
        if not all(isinstance(document, DiscoveredSourceDocument)
                   for document in self.documents):
            raise TypeError("documents must contain DiscoveredSourceDocument values.")
        document_ids = [document.document_id for document in self.documents
                        if document.document_id is not None]
        if len(set(document_ids)) != len(document_ids):
            raise ValueError("document_id values must be unique within a source set.")
        if not isinstance(self.source_issues, tuple):
            raise TypeError("source_issues must be a tuple.")
        if not all(isinstance(issue, SourceIssueIdentity) for issue in self.source_issues):
            raise TypeError("source_issues must contain SourceIssueIdentity values.")
        # This validates exact-key uniqueness; it does not choose an issue.
        SourceIssueRegister(self.source_issues)
        object.__setattr__(
            self, "limitations", _tuple_of_text(self.limitations, "limitations"))
        object.__setattr__(
            self, "ambiguities", _tuple_of_text(self.ambiguities, "ambiguities"))
        object.__setattr__(
            self, "conflicts", _tuple_of_text(self.conflicts, "conflicts"))

    @property
    def page_identities(self) -> tuple[SourcePageIdentity, ...]:
        return tuple(page for document in self.documents for page in document.pages)

    @property
    def page_ambiguities(self) -> tuple[PageAmbiguity, ...]:
        return tuple(
            ambiguity for document in self.documents
            for ambiguity in document.page_ambiguities
        )

    @property
    def document_limitations(self) -> tuple[DocumentLimitation, ...]:
        """Every limitation recorded on a source document, with its document identity.

        Deduplication is per exact document identity and text. The same text recorded on
        two documents is two limitations and is never merged.
        """
        entries: list[DocumentLimitation] = []
        seen: set[tuple[str | None, str | None, str]] = set()
        for document in self.documents:
            for text in document.limitations:
                entry = DocumentLimitation(
                    text=text,
                    document_id=document.document_id,
                    content_sha256=document.content_sha256,
                )
                if entry.identity_key in seen:
                    continue
                seen.add(entry.identity_key)
                entries.append(entry)
        return tuple(sorted(entries, key=lambda item: (
            item.document_id or "", item.content_sha256 or "", item.text)))

    def documents_with_page(self, page_number: int) -> tuple[DiscoveredSourceDocument, ...]:
        """Every document that has a page with this number; they remain separate."""
        if not isinstance(page_number, int) or isinstance(page_number, bool) \
                or page_number < 1:
            raise ValueError("page_number must be a positive int.")
        return tuple(
            document for document in self.documents
            if any(page.page_number == page_number for page in document.pages)
        )

    @property
    def exact_duplicate_groups(self) -> tuple[tuple[DiscoveredSourceDocument, ...], ...]:
        """Documents whose content hashes match exactly; nothing else is a duplicate."""
        by_hash: dict[str, list[DiscoveredSourceDocument]] = {}
        for document in self.documents:
            if document.content_sha256 is not None:
                by_hash.setdefault(document.content_sha256, []).append(document)
        return tuple(
            tuple(group) for group in by_hash.values() if len(group) > 1
        )

    @property
    def issue_register(self) -> SourceIssueRegister:
        return SourceIssueRegister(self.source_issues)

    @property
    def issue_conflicts(self) -> tuple[SourceIssueConflict, ...]:
        register = self.issue_register
        drawing_numbers = sorted({issue.drawing_number for issue in self.source_issues})
        return tuple(
            SourceIssueConflict(drawing_number=drawing_number,
                                issues=register.conflicts_for(drawing_number))
            for drawing_number in drawing_numbers
            if register.conflicts_for(drawing_number)
        )

    def resolve_issue_with_decisions(
        self,
        *,
        drawing_number: str,
        decisions: Sequence[SourceIssueDecision],
        source_set_revision: int | None,
        pinned_issue: SourceIssueIdentity | None = None,
    ) -> SourceIssueDecisionResolution:
        """Apply recorded source-issue decisions to THIS source set's exact issues.

        The decision is only used when its project, drawing and revision match and its
        issue identities exactly equal the issues this source set holds for the drawing. An
        empty decision list reproduces the existing register behaviour exactly.
        """
        issues = tuple(
            issue for issue in self.source_issues
            if issue.drawing_number == drawing_number
        )
        return resolve_with_decisions(
            self.issue_register,
            project_id=self.project_id,
            drawing_number=drawing_number,
            pinned_issue=pinned_issue,
            issues=issues,
            decisions=decisions,
            source_set_revision=source_set_revision,
        )

    def unresolved_issue_drawings_with_decisions(
        self,
        decisions: Sequence[SourceIssueDecision],
        *,
        source_set_revision: int | None,
    ) -> tuple[str, ...]:
        """Drawings whose source issue is not CURRENT after applying the decisions."""
        drawings = sorted({issue.drawing_number for issue in self.source_issues})
        return tuple(
            drawing for drawing in drawings
            if not self.resolve_issue_with_decisions(
                drawing_number=drawing, decisions=decisions,
                source_set_revision=source_set_revision,
            ).resolved
        )

    @property
    def confirmed_applicable_documents(self) -> tuple[DiscoveredSourceDocument, ...]:
        return tuple(document for document in self.documents
                     if document.is_confirmed_applicable)

    @property
    def unconfirmed_documents(self) -> tuple[DiscoveredSourceDocument, ...]:
        return tuple(document for document in self.documents
                     if document.applicability_state == APPLICABILITY_UNCONFIRMED)

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "documents": [document.as_dict() for document in self.documents],
            "source_issues": [
                {
                    "document_sha256": issue.document_sha256,
                    "drawing_number": issue.drawing_number,
                    "revision": issue.revision,
                    "issue_status": issue.issue_status,
                    "issue_date": (
                        issue.issue_date.isoformat()
                        if isinstance(issue.issue_date, datetime.date) else None),
                    "document_id": issue.document_id,
                    "project_id": issue.project_id,
                    "supersedes": (
                        {
                            "document_sha256": issue.supersedes.document_sha256,
                            "drawing_number": issue.supersedes.drawing_number,
                            "revision": issue.supersedes.revision,
                        }
                        if issue.supersedes is not None else None),
                    "citation": issue.citation,
                    "approved": issue.is_approved,
                }
                for issue in self.source_issues
            ],
            "exact_duplicate_groups": [
                [document.identity_label for document in group]
                for group in self.exact_duplicate_groups
            ],
            "page_ambiguities": [ambiguity.as_dict() for ambiguity in self.page_ambiguities],
            "document_limitations": [
                entry.as_dict() for entry in self.document_limitations],
            "issue_conflicts": [conflict.as_dict() for conflict in self.issue_conflicts],
            "limitations": list(self.limitations),
            "ambiguities": list(self.ambiguities),
            "conflicts": list(self.conflicts),
        }
