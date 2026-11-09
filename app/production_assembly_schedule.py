"""THE ASSEMBLY SCHEDULE READ BOUNDARY — one project's recorded schedule for ONE NAMED assembly.

WHAT THIS IS
============
The one place a caller asks "what does this project's RECORDED evidence say assembly A is made
of?" and gets back 7L-N's `AssemblySchedule`. It reads every source document the project has
recorded readings for and composes them with the existing explicit-only rules
(`app.cad_engine.assembly_schedule`).

WHY IT READS THE WHOLE PROJECT AND NOT ONE DOCUMENT
===================================================
Stage 7L-P composed through the per-project review composition, which reconstructs ONE document
and REFUSES a project holding several. That made a real assembly's schedule unknowable: A006's
membership is stated by its assembly sheet and CONTRADICTED by its fabrication sheets, so a
document-scoped read saw a settled schedule and a complete-looking one. A schedule composed from
one document can therefore be silently incomplete, which is worse than no schedule.

So the documents are enumerated from the store directly — the project's drawing sets, then each
set's drawings, then each drawing's OWN recorded reading — and composed TOGETHER. Every document
is read on its own, so two documents sharing page numbers stay distinct: nothing here keys,
dedupes or orders by page number across documents, and the capture store's own rule (one reading
per (drawing, page)) is what keeps them apart.

WHAT IT IS TYPED TO DISTINGUISH
===============================
  * a SCHEDULE — returned, carrying its own `state` (COMPLETE / CONFLICTED / EMPTY) and each
    row's own membership state and reason, so "the sources agree", "the sources disagree" and
    "the sources state nothing here" stay three different answers;
  * UNAVAILABLE EVIDENCE — raised, never returned as an empty schedule. A project that does not
    exist, or that has no recorded reading at all, is not an assembly with no members: a reader
    that confused the two would report a blind spot as a fact about the steel.

The assembly reference is an ARGUMENT and is never derived. `assembly_membership` establishes
membership only when a source statement says so, and the reverse question — "which assembly is
this connection's sheet?" — is answered by no source in any capture, no field of a review package
and no field of the resolution request.

It writes nothing, takes no claim and calls no model.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
    assert_authority_permitted,
)
from app.cad_engine.assembly_schedule import AssemblySchedule, assembly_schedule
from app.cad_engine.schedule_content_evidence import (
    scope_evidence_fingerprint as _scope_evidence_fingerprint,
)
# STAGE 7L-V — the three recorded decision kinds, each typed where it is defined. This boundary
# LOADS them; the composer applies them, and applies each only when it is approved.
from app.cad_engine.member_assembly_membership_decisions import (
    decisions_from_rows as membership_decisions_from_rows,
)
from app.cad_engine.member_mark_identities import (
    decisions_from_rows as identity_decisions_from_rows,
)
from app.cad_engine.member_section_identities import (
    decisions_from_rows as section_decisions_from_rows,
)
from app.engineering_data.member_assembly_membership_decision_repository import (
    member_assembly_membership_decisions_for_project,
)
from app.engineering_data.member_mark_identity_decision_repository import (
    member_mark_identity_decisions_for_project,
)
from app.engineering_data.member_section_decision_repository import (
    member_section_decisions_for_project,
)
from app.engineering_data.page_extraction_capture import accumulated_page_mappings

__all__ = [
    "AssemblyEvidenceUnavailable",
    "ProjectDecisions",
    "NO_DECISIONS",
    "approved_decisions_for_project",
    "EVIDENCE_PROJECT_UNKNOWN",
    "EVIDENCE_NO_RECORDED_READING",
    "RecordedDocument",
    "recorded_documents_for_project",
    "recorded_pages_for_project",
    "page_identities_for_document",
    "assembly_schedule_for_project",
    "SourceDocumentAddress",
    "SourceDocumentScope",
    "ScopedAssemblySchedule",
    "ScheduleScopeRefused",
    "resolve_source_document_scope",
    "assembly_schedule_for_scope",
    "assert_source_scope_current",
]

_SHA256 = re.compile(r"[0-9a-f]{64}")

#: The two ways this boundary cannot obtain evidence at all. Distinct from an EMPTY schedule,
#: which is a statement about the ASSEMBLY rather than about the reader.
EVIDENCE_PROJECT_UNKNOWN = "PROJECT_UNKNOWN"
EVIDENCE_NO_RECORDED_READING = "NO_RECORDED_READING"


class AssemblyEvidenceUnavailable(RuntimeError):
    """The project's recorded evidence could not be obtained, so there is NO schedule to state.

    Raised rather than answered with an empty schedule, for `assembly_membership`'s own reason:
    an unreadable or ambiguous SOURCE is not a negative finding about the assembly. An empty
    schedule says "the records state nothing about this assembly"; a refusal says "this project's
    records could not be read", and a caller that cannot tell the two apart would read a blind
    spot as a fact. The reason is one of this module's own codes.
    """

    def __init__(self, project_id: str, code: str, detail: str):
        super().__init__(
            f"no recorded evidence could be obtained for project {project_id!r} ({code}: {detail}). "
            "An unreadable or unknown source is not an empty assembly, so no schedule is stated "
            "from one."
        )
        self.project_id = project_id
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class ProjectDecisions:
    """The decisions ONE project has recorded, by kind — APPROVED AND UNAPPROVED alike.

    Unapproved decisions are NOT filtered out here, deliberately: the composer has to SEE a later
    "I could not settle this" to know it supersedes an earlier approval. Dropping them at the read
    would leave the earlier answer standing, which is the opposite of what the reviewer said.
    Applying only the approved ones is the composer's job, and it does it per mark.
    """
    sections: tuple[Any, ...] = ()
    identities: tuple[Any, ...] = ()
    memberships: tuple[Any, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.sections or self.identities or self.memberships)


#: The ordinary state of a project nobody has decided anything about. Passing this explicitly is
#: how a caller states "no decisions were read", which is different from "none were looked for".
NO_DECISIONS = ProjectDecisions()

#: The three readers, by kind. Each is `(project_id, *, client=None) -> rows`, and each SELECTS BY
#: PROJECT — which is what makes cross-project exclusion structural rather than a promise.
_DECISION_READERS = {
    "sections": member_section_decisions_for_project,
    "identities": member_mark_identity_decisions_for_project,
    "memberships": member_assembly_membership_decisions_for_project,
}

#: The three parsers, by kind. A stored row that does not hold together is REFUSED by these rather
#: than filled in, so a malformed record fails the composition instead of quietly not applying.
_DECISION_PARSERS = {
    "sections": section_decisions_from_rows,
    "identities": identity_decisions_from_rows,
    "memberships": membership_decisions_from_rows,
}


def approved_decisions_for_project(
    project_id: str, *, client: Any = None, readers: Mapping[str, Any] | None = None,
) -> ProjectDecisions:
    """Every decision this project has recorded, by kind.

    Read BY PROJECT, so another project's decisions cannot reach this one's schedule — the
    exclusion is the query's own `eq("project_id", …)`, not a filter applied afterwards.

    Every recorded decision is returned, approved or not, so the composer can let a later
    unapproved one supersede an earlier approval. A store that is not present reads as no
    decisions at all, which leaves every conflict standing: a project with an unapplied migration
    is a project nobody has settled anything about, never one whose decisions are assumed.

    Read the readers' own refusal: a read that FAILS for any other reason raises, and the whole
    composition fails with it. A schedule is never composed from decisions that could not be read.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError(f"project_id must be a non-empty str (got {project_id!r}).")
    source = dict(_DECISION_READERS if readers is None else readers)
    loaded: dict[str, tuple[Any, ...]] = {}
    for kind, parser in _DECISION_PARSERS.items():
        read = source.get(kind)
        rows = () if read is None else read(project_id, client=client)
        loaded[kind] = tuple(parser(tuple(rows or ())))
    return ProjectDecisions(sections=loaded["sections"], identities=loaded["identities"],
                            memberships=loaded["memberships"])


@dataclasses.dataclass(frozen=True)
class RecordedDocument:
    """ONE source document of a project, with the pages its OWN recorded reading stands for.

    `drawing_id`/`drawing_set_id` are the document's identity in the store; `drawing_number` is
    what the drawing prints and what a citation can show. Two documents are distinct however
    their page numbers fall — which is the point: these drawings share page numbers, and
    collapsing them by page number would silently drop one document's statements in favour of
    another's.
    """
    drawing_id: str
    drawing_set_id: str
    drawing_number: str | None
    pages: tuple[Mapping[str, Any], ...]
    #: J61 document identity and its server-recorded content hash. Both stay None on the
    #: ordinary project-wide read: that path reads no document row and must not pretend it
    #: did. `document_id` is the `project_documents.id` of the document this lineage read.
    document_id: str | None = None
    content_sha256: str | None = None
    #: The DOCUMENT ROW's own page count — never the drawing row's. The drawing row records
    #: an attempt; the document row records the source. Composition verifies a page number
    #: against the source's count, so substituting the attempt's count would verify the
    #: wrong fact. None means the document's count was never established.
    page_count: int | None = None
    #: The SERVER-RECORDED revision label from the document row, when one exists. It is
    #: deliberately separate from any page's model-read `revision`: a model's reading is
    #: never promoted to document revision identity, and an absent label stays absent.
    document_revision_label: str | None = None
    #: The document row's own Storage key and byte facts. `storage_path` is a RETRIEVAL
    #: ADDRESS for the source object, not part of the evidence fingerprint: moving the
    #: object without changing its bytes does not change document identity. It is still
    #: compared at composition/staleness time so a path change refuses before output.
    storage_path: str | None = None
    byte_size: int | None = None
    source_format: str | None = None
    #: Whether every capture row this document's pages came from names THIS drawing and
    #: drawing set. A store that returned another lineage's capture would otherwise be
    #: indistinguishable from a genuine reading; composition refuses on False.
    lineage_consistent: bool = True


def _rows(value: Any) -> list[Mapping[str, Any]]:
    """The store's rows, or an empty list — a read that returned nothing is an absence here."""
    if not value:
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def recorded_documents_for_project(
    project_id: str, *, repository: Any = None,
    with_document_identity: bool = False,
) -> tuple[RecordedDocument, ...]:
    """Every source document of this project that carries a recorded reading, with its pages.

    The enumeration is the store's own existing reads — the project's drawing sets, each set's
    drawings, each drawing's capture rows — so no new query, join or count is introduced. Each
    drawing's pages come from J23's own `accumulated_page_mappings`, the same rule the review
    composition reads, so a page read more than once contributes exactly one reading and a
    parse-failed page is still represented as a page that could not be read.

    A project that does not exist, or that carries no reading in any document, raises
    `AssemblyEvidenceUnavailable` — see the module docstring for why that is not an empty
    schedule.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError(f"project_id must be a non-empty str (got {project_id!r}).")
    if repository is None:
        from app.engineering_data import repository as project_store
    else:
        project_store = repository

    if project_store.get_project(project_id) is None:
        raise AssemblyEvidenceUnavailable(
            project_id, EVIDENCE_PROJECT_UNKNOWN,
            "no project exists with this id, so there is no recorded evidence to compose from",
        )

    documents: list[RecordedDocument] = []
    for drawing_set in _rows(project_store.drawing_sets_for_project(project_id)):
        set_id = _text(drawing_set.get("id"))
        if set_id is None:
            continue
        for drawing in _rows(project_store.drawings_for_drawing_set(set_id)):
            drawing_id = _text(drawing.get("id"))
            if drawing_id is None:
                continue
            rows = _rows(project_store.page_extraction_captures_for_drawing(drawing_id))
            pages = tuple(page for page in accumulated_page_mappings(rows)
                          if isinstance(page, Mapping))
            if not pages:
                continue
            drawing_number = next(
                (_text(page.get("drawing_number")) for page in pages
                 if _text(page.get("drawing_number"))), None)
            # The capture rows each state the drawing and set they were filed under. A row
            # naming another lineage is not evidence for this document; it is a store
            # inconsistency, recorded here rather than silently filtered away.
            lineage_consistent = all(
                (not _text(row.get("drawing_id"))
                 or _text(row.get("drawing_id")) == drawing_id)
                and (not _text(row.get("drawing_set_id"))
                     or _text(row.get("drawing_set_id")) == set_id)
                for row in rows
            )
            documents.append(RecordedDocument(
                drawing_id=drawing_id, drawing_set_id=set_id,
                drawing_number=drawing_number, pages=pages,
                document_id=(_text(drawing.get("document_id"))
                             if with_document_identity else None),
                lineage_consistent=lineage_consistent,
            ))

    if with_document_identity:
        # ONE project-scoped read, never one lookup per drawing. The document row is the
        # only place a server-recorded content hash exists; a missing reader or a project
        # with no document rows leaves the hash None, which every scope resolver refuses
        # rather than treating as a wildcard.
        reader = getattr(project_store, "project_documents_for_project", None)
        document_rows = _rows(reader(project_id)) if reader is not None else []
        documents_by_id = {
            _text(row.get("id")): row for row in document_rows if _text(row.get("id"))
        }
        def _document_row(document: RecordedDocument) -> Mapping[str, Any]:
            return documents_by_id.get(document.document_id) or {}

        def _page_count(document: RecordedDocument) -> int | None:
            # The DOCUMENT row's count, never the drawing row's. A count of 0, a bool or a
            # non-integer is an absence, not a count.
            value = _document_row(document).get("page_count")
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                return value
            return None

        documents = [
            dataclasses.replace(
                document,
                content_sha256=_text(_document_row(document).get("content_sha256")),
                page_count=_page_count(document),
                document_revision_label=_text(
                    _document_row(document).get("revision_label")),
                storage_path=_text(_document_row(document).get("storage_path")),
                byte_size=(
                    _document_row(document).get("byte_size")
                    if isinstance(_document_row(document).get("byte_size"), int)
                    and not isinstance(_document_row(document).get("byte_size"), bool)
                    else None),
                source_format=_text(_document_row(document).get("source_format")),
            )
            for document in documents
        ]

    if not documents:
        raise AssemblyEvidenceUnavailable(
            project_id, EVIDENCE_NO_RECORDED_READING,
            "the project exists but no source document of it carries a recorded AI reading; "
            "there is no evidence to reconstruct an assembly from, and none is invented",
        )
    return tuple(documents)


def recorded_pages_for_project(
    project_id: str, *, repository: Any = None,
) -> tuple[Mapping[str, Any], ...]:
    """Every recorded page of every document, in document order.

    The documents are read SEPARATELY and concatenated; nothing is keyed by page number, so two
    documents carrying the same page number both contribute. A caller that needs to know which
    document a page came from uses `recorded_documents_for_project`, which keeps that identity.
    """
    return tuple(page for document in recorded_documents_for_project(project_id,
                                                                    repository=repository)
                 for page in document.pages)


def page_identities_for_document(
    project_id: str, document_id: str, *, repository: Any = None,
) -> dict[str, Any]:
    """The RECORDED per-page drawing identity of ONE document, for read-only display.

    The source is the SAME `recorded_documents_for_project` mapping the source-scope resolver
    reads: each page's own capture `drawing_number`, `revision` and `parse_failed`. It never
    borrows the drawing row's first-page number, never invents a page, and never repairs an
    absent field — an unrecorded value is returned as `None`.

    A document with several recorded lineages and no lineage selection (or a selection naming
    another drawing) is reported as AMBIGUOUS with no pages, rather than choosing one. A
    document with no recorded reading returns an empty page list. This function reads only; it
    writes nothing and takes no authority decision.
    """
    empty = {
        "document_id": document_id,
        "drawing_id": None,
        "ambiguous": False,
        "pages": [],
    }
    if not isinstance(document_id, str) or not document_id.strip():
        return empty

    store = _project_store_for(repository)
    try:
        documents = recorded_documents_for_project(
            project_id, repository=store, with_document_identity=True)
    except AssemblyEvidenceUnavailable:
        return empty

    matching = [document for document in documents
                if document.document_id == document_id]
    if not matching:
        return empty

    selected = _selected_lineage(store, document_id)
    if len(matching) == 1:
        if selected is not None and selected != matching[0].drawing_id:
            return {**empty, "ambiguous": True}
        chosen = matching[0]
    else:
        selected_matching = [
            document for document in matching
            if selected is not None and document.drawing_id == selected
        ]
        if len(selected_matching) != 1:
            return {**empty, "ambiguous": True}
        chosen = selected_matching[0]

    pages: list[dict[str, Any]] = []
    for page in chosen.pages:
        number = page.get("page_number")
        parse_failed = page.get("parse_failed")
        pages.append({
            "page_number": (
                number if isinstance(number, int) and not isinstance(number, bool)
                else None),
            "drawing_number": _text(page.get("drawing_number")),
            "revision": _text(page.get("revision")),
            "parse_failed": (
                parse_failed if isinstance(parse_failed, bool) else None),
        })
    pages.sort(key=lambda item: (
        item["page_number"] is None, item["page_number"] or 0))
    return {
        "document_id": document_id,
        "drawing_id": chosen.drawing_id,
        "ambiguous": False,
        "pages": pages,
    }


def assembly_schedule_for_project(
    project_id: str,
    assembly_reference: str,
    *,
    repository: Any = None,
    section_properties_for: Callable[[str], Mapping[str, Any] | None] | None = None,
    grade: str | None = None,
    decisions: "ProjectDecisions | None" = None,
    decision_client: Any = None,
    decision_readers: Mapping[str, Any] | None = None,
    generation_authority: str = GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
) -> AssemblySchedule:
    """What this project's recorded evidence states `assembly_reference` is made of.

    The project's APPROVED decisions are loaded here and handed to the composer, so every caller
    of this boundary — the reviewed resolution route included — composes from the same evidence
    AND the same decisions. `decisions` overrides the read for a caller that already holds them
    (`NO_DECISIONS` states "none were read", which is not the same as "none were looked for").

    Composed over EVERY document the project has recorded, so a membership one document states
    and another contradicts is reported as the conflict it is rather than as the settled reading
    of whichever document was read.

    `section_properties_for` is the caller's authorised catalogue lookup, forwarded unchanged to
    `assembly_schedule`: supplying none yields rows with NO weight, which is the honest answer for
    a caller that holds no catalogue authority. `grade` is the grade the sources state, or None.

    `generation_authority` exists so the OLD boundary cannot be used to claim DESIGN-SOURCE
    authority. This function composes from EVERY recorded document — comparison-only shop
    drawings included — so it is diagnostic/replay evidence. A caller that names
    `DESIGN_SOURCE_GENERATION` is refused before any read; that authority is produced only by
    `app.cad_engine.a006_design_generation`, after the source-role gate has admitted registered,
    identity-verified design documents.
    """
    assert_authority_permitted(
        generation_authority, boundary="assembly_schedule_for_project")
    resolved_decisions = (
        approved_decisions_for_project(project_id, client=decision_client,
                                       readers=decision_readers)
        if decisions is None else decisions
    )
    return assembly_schedule(
        assembly_reference,
        recorded_pages_for_project(project_id, repository=repository),
        section_properties_for=section_properties_for,
        grade=grade,
        sections=resolved_decisions.sections,
        identities=resolved_decisions.identities,
        memberships=resolved_decisions.memberships,
    )


# ======================================================================================
# A DECLARED SOURCE SCOPE — ONE recorded document's page(s), composed ALONE.
#
# This is deliberately a SECOND boundary, not a filter on `assembly_schedule_for_project`.
# The project-wide boundary exists because a document-scoped read can look complete while
# another document contradicts it; changing its default would reintroduce that defect.
# A caller may name an ADDRESS (a document and page numbers). The server resolves and
# validates every identity field — the document row's content hash, the lineage, the
# page's own drawing number and revision — and refuses anything it cannot prove.
# ======================================================================================
SOURCE_SCOPE_DOCUMENT_REQUIRED = "SOURCE_SCOPE_DOCUMENT_REQUIRED"
SOURCE_SCOPE_DOCUMENT_NOT_RECORDED = "SOURCE_SCOPE_DOCUMENT_NOT_RECORDED"
SOURCE_SCOPE_CONTENT_UNPROVEN = "SOURCE_SCOPE_CONTENT_UNPROVEN"
SOURCE_SCOPE_CONTENT_MISMATCH = "SOURCE_SCOPE_CONTENT_MISMATCH"
SOURCE_SCOPE_LINEAGE_AMBIGUOUS = "SOURCE_SCOPE_LINEAGE_AMBIGUOUS"
SOURCE_SCOPE_LINEAGE_FOREIGN = "SOURCE_SCOPE_LINEAGE_FOREIGN"
SOURCE_SCOPE_PAGES_REQUIRED = "SOURCE_SCOPE_PAGES_REQUIRED"
SOURCE_SCOPE_PAGE_INVALID = "SOURCE_SCOPE_PAGE_INVALID"
SOURCE_SCOPE_PAGE_NOT_RECORDED = "SOURCE_SCOPE_PAGE_NOT_RECORDED"
SOURCE_SCOPE_PAGE_NOT_READABLE = "SOURCE_SCOPE_PAGE_NOT_READABLE"
SOURCE_SCOPE_DRAWING_NUMBER_UNSTATED = "SOURCE_SCOPE_DRAWING_NUMBER_UNSTATED"
SOURCE_SCOPE_DRAWING_NUMBER_AMBIGUOUS = "SOURCE_SCOPE_DRAWING_NUMBER_AMBIGUOUS"
SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH = "SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH"
SOURCE_SCOPE_REVISION_UNSTATED = "SOURCE_SCOPE_REVISION_UNSTATED"
SOURCE_SCOPE_REVISION_AMBIGUOUS = "SOURCE_SCOPE_REVISION_AMBIGUOUS"
SOURCE_SCOPE_REVISION_MISMATCH = "SOURCE_SCOPE_REVISION_MISMATCH"
SOURCE_SCOPE_REVISION_CONFLICT = "SOURCE_SCOPE_REVISION_CONFLICT"
SOURCE_SCOPE_PAGE_COUNT_UNPROVEN = "SOURCE_SCOPE_PAGE_COUNT_UNPROVEN"
SOURCE_SCOPE_PAGE_OUT_OF_RANGE = "SOURCE_SCOPE_PAGE_OUT_OF_RANGE"
SOURCE_SCOPE_LINEAGE_INCONSISTENT = "SOURCE_SCOPE_LINEAGE_INCONSISTENT"
SOURCE_SCOPE_ROW_ASSEMBLY_NOT_STATED = "SOURCE_SCOPE_ROW_ASSEMBLY_NOT_STATED"
SOURCE_SCOPE_STALE = "SOURCE_SCOPE_STALE"


class ScheduleScopeRefused(ValueError):
    """A source scope the recorded evidence cannot prove, named by its own code."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(statement)
        self.code = code
        self.statement = statement


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


@dataclasses.dataclass(frozen=True)
class SourceDocumentAddress:
    """What a caller may ASK FOR: a document and page number(s), nothing more.

    `drawing_number`, `revision` and `content_sha256` are ASSERTIONS: when supplied they
    must match what the server resolves, but they never select anything. Identity is
    always read from the project's own document and capture rows.
    """
    document_id: str
    page_numbers: tuple[int, ...] = ()
    drawing_number: str | None = None
    revision: str | None = None
    content_sha256: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.document_id, str) or not self.document_id.strip():
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_DOCUMENT_REQUIRED,
                "a source scope must name the project document it is scoped to; the "
                "document is never inferred from a page number or an assembly.",
            )
        pages = self.page_numbers
        if isinstance(pages, (str, bytes)) or not isinstance(pages, Sequence) or not pages:
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_PAGES_REQUIRED,
                "a source scope must name at least one recorded page; there is no "
                "wildcard and no 'all pages' scope.",
            )
        normalised: list[int] = []
        for page in pages:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise ScheduleScopeRefused(
                    SOURCE_SCOPE_PAGE_INVALID,
                    f"every scoped page must be a positive integer (got {page!r}).",
                )
            if page in normalised:
                raise ScheduleScopeRefused(
                    SOURCE_SCOPE_PAGE_INVALID,
                    f"page {page} is named more than once; a page is scoped once.",
                )
            normalised.append(page)
        object.__setattr__(self, "page_numbers", tuple(normalised))
        for field in ("drawing_number", "revision"):
            value = getattr(self, field)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ScheduleScopeRefused(
                    SOURCE_SCOPE_PAGE_INVALID,
                    f"{field} must be a non-blank string when supplied (got {value!r}).",
                )
        if self.content_sha256 is not None:
            if not _valid_sha256(self.content_sha256):
                raise ScheduleScopeRefused(
                    SOURCE_SCOPE_CONTENT_MISMATCH,
                    "a caller-supplied content hash must be a lowercase 64-character "
                    "SHA-256; it is an assertion, never a selector.",
                )


@dataclasses.dataclass(frozen=True)
class SourceDocumentScope:
    """The SERVER-RESOLVED scope: identity every field of which was read from the store."""
    project_id: str
    document_id: str
    content_sha256: str
    drawing_id: str
    drawing_set_id: str
    page_numbers: tuple[int, ...]
    drawing_number: str
    revision: str
    evidence_fingerprint: str
    page_count: int | None = None
    selected_drawing_id: str | None = None
    storage_path: str | None = None
    byte_size: int | None = None
    source_format: str | None = None
    #: The document row's SERVER-RECORDED revision label (may be None). Never the page's
    #: model-read revision, which is `revision` above and stays a recorded reading.
    document_revision_label: str | None = None

    def __post_init__(self) -> None:
        if not _valid_sha256(self.content_sha256):
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_CONTENT_UNPROVEN,
                "a resolved source scope requires the document's server-recorded "
                "lowercase 64-character content SHA-256; it is never defaulted.",
            )
        if not self.page_numbers:
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_PAGES_REQUIRED,
                "a resolved source scope requires at least one page.",
            )
        if not _valid_sha256(self.evidence_fingerprint):
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_STALE,
                "a resolved source scope requires its evidence fingerprint; composition "
                "never proceeds without one.",
            )

    @property
    def page_number(self) -> int:
        return self.page_numbers[0]


@dataclasses.dataclass(frozen=True)
class ScopedAssemblySchedule:
    """A schedule composed from ONE resolved source scope, with the identity it came from."""
    scope: SourceDocumentScope
    document: RecordedDocument
    schedule: AssemblySchedule


def _project_store_for(repository: Any):
    if repository is not None:
        return repository
    from app.engineering_data import repository as project_store

    return project_store


def _selected_lineage(store: Any, document_id: str) -> str | None:
    """The store's recorded lineage selection for one document, or None.

    Read, never chosen. A store without the reader has no selection.
    """
    selector = getattr(store, "selected_drawing_id_for_document", None)
    if not callable(selector):
        return None
    value = selector(document_id)
    return value if isinstance(value, str) and value.strip() else None


def resolve_source_document_scope(
    project_id: str,
    address: SourceDocumentAddress,
    *,
    assembly_reference: str | None = None,
    repository: Any = None,
) -> SourceDocumentScope:
    """Resolve a caller's address against the project's own recorded identity, or refuse.

    The caller cannot widen the scope: only `document_id` and `page_numbers` select. Every
    other field is read from the project's document row and the selected page's capture.
    """
    if not isinstance(address, SourceDocumentAddress):
        raise TypeError(
            "address must be a SourceDocumentAddress; a caller-built scope object is not "
            "an identity proof.")
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty str.")
    store = _project_store_for(repository)
    documents = recorded_documents_for_project(
        project_id, repository=store, with_document_identity=True)
    candidates = [document for document in documents
                  if document.document_id == address.document_id]
    if not candidates:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_DOCUMENT_NOT_RECORDED,
            f"document {address.document_id!r} is not one of this project's recorded "
            "documents; a scope is never resolved from a caller-supplied id alone.",
        )
    selected = _selected_lineage(store, address.document_id)
    if len(candidates) > 1:
        if selected is None:
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_LINEAGE_AMBIGUOUS,
                f"document {address.document_id!r} has {len(candidates)} recorded "
                "lineages and none has been selected; choosing one here would be an "
                "identity decision this boundary does not make.",
            )
        selected_candidates = [document for document in candidates
                               if document.drawing_id == selected]
        if not selected_candidates:
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_LINEAGE_FOREIGN,
                f"the selected lineage {selected!r} is not one of document "
                f"{address.document_id!r}'s recorded lineages.",
            )
        document = selected_candidates[0]
    else:
        document = candidates[0]
        if selected is not None and selected != document.drawing_id:
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_LINEAGE_FOREIGN,
                f"the recorded lineage selection {selected!r} does not name this "
                f"document's only recorded lineage ({document.drawing_id!r}).",
            )

    if not document.lineage_consistent:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_LINEAGE_INCONSISTENT,
            f"the capture rows read for document {address.document_id!r} do not all name "
            "this document's drawing and drawing set; a capture filed under another "
            "lineage is not evidence for this document.",
        )
    if not _valid_sha256(document.content_sha256):
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_CONTENT_UNPROVEN,
            f"document {address.document_id!r} carries no valid server-recorded content "
            "SHA-256; its identity is not proven and no source-scoped artifact may claim it.",
        )
    if document.page_count is None:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_PAGE_COUNT_UNPROVEN,
            f"document {address.document_id!r} carries no established page count on its "
            "own document row; a page number cannot be verified against a count the "
            "source never recorded, and the drawing row's count is not a substitute.",
        )
    out_of_range = sorted({
        page.get("page_number") for page in document.pages
        if isinstance(page.get("page_number"), int)
        and not isinstance(page.get("page_number"), bool)
        and page.get("page_number") > document.page_count
    })
    if out_of_range:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_PAGE_OUT_OF_RANGE,
            f"document {address.document_id!r} records page(s) {out_of_range} beyond its "
            f"own {document.page_count}-page count; a page outside the verified source is "
            "never composed.",
        )
    if (address.content_sha256 is not None
            and address.content_sha256 != document.content_sha256):
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_CONTENT_MISMATCH,
            f"the asserted content SHA-256 does not match the document's recorded "
            f"content SHA-256 ({document.content_sha256}); a caller cannot substitute "
            "the source identity.",
        )

    requested = tuple(address.page_numbers)
    page_numbers = {page.get("page_number") for page in document.pages}
    missing = [page for page in requested if page not in page_numbers]
    if missing:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_PAGE_NOT_RECORDED,
            f"page(s) {missing} are not recorded in document {address.document_id!r}; "
            "page numbers are never resolved across documents.",
        )
    scoped_pages = tuple(page for page in document.pages
                         if page.get("page_number") in requested)
    if {page.get("page_number") for page in scoped_pages} != set(requested):
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_PAGE_NOT_RECORDED,
            f"the recorded document does not carry exactly the requested page set "
            f"{list(requested)}; duplicate or missing pages are never resolved by count.",
        )
    for page in scoped_pages:
        if page.get("parse_failed"):
            raise ScheduleScopeRefused(
                SOURCE_SCOPE_PAGE_NOT_READABLE,
                f"page {page.get('page_number')!r} is recorded as parse-failed; a page "
                "that could not be read cannot state a source scope.",
            )
    drawing_numbers = {
        _text(page.get("drawing_number")) for page in scoped_pages}
    revisions = {_text(page.get("revision")) for page in scoped_pages}
    if None in drawing_numbers or not drawing_numbers:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_DRAWING_NUMBER_UNSTATED,
            "the scoped page(s) state no drawing number; identity is never borrowed from "
            "the document's first page.",
        )
    if None in revisions or not revisions:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_REVISION_UNSTATED,
            "the scoped page(s) state no revision; a source scope cannot bind a revision "
            "the reading does not carry.",
        )
    if len(drawing_numbers) > 1:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_DRAWING_NUMBER_AMBIGUOUS,
            f"the scoped pages state different drawing numbers: {sorted(drawing_numbers)}.",
        )
    if len(revisions) > 1:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_REVISION_AMBIGUOUS,
            f"the scoped pages state different revisions: {sorted(revisions)}.",
        )
    drawing_number = next(iter(drawing_numbers))
    revision = next(iter(revisions))
    # The page's revision is a RECORDED READING of the model. The document row may also
    # carry a server-recorded revision label. Neither is promoted to the other: when both
    # exist and disagree, the scope refuses rather than choosing which one describes the
    # source. An absent document label is not a disagreement.
    if (document.document_revision_label is not None
            and _text(document.document_revision_label) != _text(revision)):
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_REVISION_CONFLICT,
            f"the document's recorded revision label "
            f"({document.document_revision_label!r}) disagrees with the scoped page's own "
            f"recorded reading ({revision!r}); a model-read revision is never promoted to "
            "document revision identity, and the disagreement is not resolved here.",
        )
    if (address.drawing_number is not None
            and address.drawing_number != drawing_number):
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_DRAWING_NUMBER_MISMATCH,
            f"the asserted drawing number does not match the page's own drawing number "
            f"({drawing_number!r}).",
        )
    if address.revision is not None and address.revision != revision:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_REVISION_MISMATCH,
            f"the asserted revision does not match the page's own revision ({revision!r}).",
        )

    if assembly_reference is not None:
        for page in scoped_pages:
            for member in page.get("raw_members") or ():
                if not isinstance(member, Mapping):
                    continue
                if member.get("assembly_reference") != assembly_reference:
                    raise ScheduleScopeRefused(
                        SOURCE_SCOPE_ROW_ASSEMBLY_NOT_STATED,
                        f"page {page.get('page_number')!r} carries a member row that does "
                        f"not state assembly {assembly_reference!r} "
                        f"(got {member.get('assembly_reference')!r}); a scoped schedule "
                        "never silently excludes rows from the page it names.",
                    )

    fingerprint = _scope_evidence_fingerprint(
        project_id=project_id,
        document=document,
        pages=scoped_pages,
        selected_drawing_id=selected,
    )
    return SourceDocumentScope(
        project_id=project_id,
        document_id=document.document_id,
        content_sha256=document.content_sha256,
        drawing_id=document.drawing_id,
        drawing_set_id=document.drawing_set_id,
        page_numbers=tuple(sorted(requested)),
        drawing_number=drawing_number,
        revision=revision,
        evidence_fingerprint=fingerprint,
        page_count=document.page_count,
        selected_drawing_id=selected,
        storage_path=document.storage_path,
        byte_size=document.byte_size,
        source_format=document.source_format,
        document_revision_label=document.document_revision_label,
    )


def assembly_schedule_for_scope(
    project_id: str,
    assembly_reference: str,
    scope: SourceDocumentScope,
    *,
    repository: Any = None,
    section_properties_for: Callable[[str], Mapping[str, Any] | None] | None = None,
    grade: str | None = None,
    decisions: "ProjectDecisions | None" = None,
    generation_authority: str = GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
) -> ScopedAssemblySchedule:
    """Compose ONE assembly from exactly the page(s) a resolved source scope names.

    The scope is re-resolved against the store's CURRENT records before composing. A
    hand-built scope, or one whose document/lineage/hash/pages have moved, is refused;
    nothing is composed from an identity the store does not still state.

    A caller cannot turn this boundary into a design-source derivation: naming
    `DESIGN_SOURCE_GENERATION` is refused before the scope is re-resolved, because a scoped
    read proves identity but does not prove a DESIGN role. That authority comes only from
    `app.cad_engine.a006_design_generation`.
    """
    assert_authority_permitted(
        generation_authority, boundary="assembly_schedule_for_scope")
    if not isinstance(scope, SourceDocumentScope):
        raise TypeError("scope must be a resolved SourceDocumentScope.")
    store = _project_store_for(repository)
    documents = recorded_documents_for_project(
        project_id, repository=store, with_document_identity=True)
    matches = [
        document for document in documents
        if document.document_id == scope.document_id
        and document.drawing_id == scope.drawing_id
        and document.content_sha256 == scope.content_sha256
        and document.storage_path == scope.storage_path
        and document.byte_size == scope.byte_size
        and document.source_format == scope.source_format
        and document.page_count == scope.page_count
        and document.document_revision_label == scope.document_revision_label
    ]
    if not matches:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the resolved source scope no longer matches the project's recorded "
            "documents; the evidence, lineage or source address changed after it was "
            "resolved.",
        )
    document = matches[0]
    page_numbers = set(scope.page_numbers)
    pages = tuple(page for page in document.pages
                  if page.get("page_number") in page_numbers)
    if {page.get("page_number") for page in pages} != page_numbers:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the resolved source scope names a page the selected document no longer "
            "records.",
        )
    selected = _selected_lineage(store, scope.document_id)
    fingerprint = _scope_evidence_fingerprint(
        project_id=project_id,
        document=document,
        pages=pages,
        selected_drawing_id=selected,
    )
    if fingerprint != scope.evidence_fingerprint:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the scoped evidence changed after the source scope was resolved; the "
            "page identity, revision, page count or contributing rows no longer match "
            "the resolved snapshot.",
        )
    resolved_decisions = NO_DECISIONS if decisions is None else decisions
    scoped_document = dataclasses.replace(document, pages=pages)
    schedule = assembly_schedule(
        assembly_reference,
        pages,
        section_properties_for=section_properties_for,
        grade=grade,
        sections=resolved_decisions.sections,
        identities=resolved_decisions.identities,
        memberships=resolved_decisions.memberships,
    )
    return ScopedAssemblySchedule(scope=scope, document=scoped_document, schedule=schedule)


def assert_source_scope_current(
    project_id: str,
    scope: SourceDocumentScope,
    *,
    repository: Any = None,
) -> None:
    """Refuse when the store's evidence no longer matches the resolved scope snapshot.

    This is the pre-write gate. It re-reads the SAME document and scoped pages, rebuilds
    the canonical fingerprint and compares it to the one resolution recorded. Identity,
    page drawing number/revision, page count, lineage selection and the ordered
    schedule-contributing rows must all still match. Unrelated documents and pages are
    deliberately not part of the fingerprint, so they cannot falsely stale the scope.
    """
    if not isinstance(scope, SourceDocumentScope):
        raise TypeError("scope must be a resolved SourceDocumentScope.")
    store = _project_store_for(repository)
    documents = recorded_documents_for_project(
        project_id, repository=store, with_document_identity=True)
    matches = [
        document for document in documents
        if document.document_id == scope.document_id
        and document.drawing_id == scope.drawing_id
        and document.content_sha256 == scope.content_sha256
        and document.storage_path == scope.storage_path
        and document.byte_size == scope.byte_size
        and document.source_format == scope.source_format
        and document.page_count == scope.page_count
        and document.document_revision_label == scope.document_revision_label
    ]
    if not matches:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the resolved source scope no longer matches the project's recorded "
            "documents; the evidence, lineage or source address changed after it was "
            "resolved.",
        )
    document = matches[0]
    page_numbers = set(scope.page_numbers)
    pages = tuple(page for page in document.pages
                  if page.get("page_number") in page_numbers)
    if {page.get("page_number") for page in pages} != page_numbers:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the resolved source scope names a page the selected document no longer "
            "records.",
        )
    selected = _selected_lineage(store, scope.document_id)
    fingerprint = _scope_evidence_fingerprint(
        project_id=project_id,
        document=document,
        pages=pages,
        selected_drawing_id=selected,
    )
    if fingerprint != scope.evidence_fingerprint:
        raise ScheduleScopeRefused(
            SOURCE_SCOPE_STALE,
            "the scoped evidence no longer matches the resolved snapshot immediately "
            "before package composition; the source scope changed.",
        )
