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
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.cad_engine.assembly_schedule import AssemblySchedule, assembly_schedule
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
]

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
    #: The `project_documents.id` this drawing row names, when the caller asked the read to
    #: carry document identity. It is None on the ordinary project-wide read, which reads no
    #: document row and must not pretend it did.
    document_id: str | None = None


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
            documents.append(RecordedDocument(
                drawing_id=drawing_id, drawing_set_id=set_id,
                drawing_number=drawing_number, pages=pages,
                document_id=(
                    _text(drawing.get("document_id"))
                    if with_document_identity else None),
            ))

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


def page_identities_for_document(
    project_id: str, document_id: str, *, repository: Any = None,
) -> dict[str, Any]:
    """The RECORDED per-page drawing identity of ONE document, for read-only display.

    The source is the SAME `recorded_documents_for_project` mapping the source-scope resolver
    reads: each page's own capture `drawing_number`, `revision` and `parse_failed`. It never
    borrows the drawing row's first-page number, never invents a page and never repairs an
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
    """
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
