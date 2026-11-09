"""A006 DESIGN-SOURCE-ONLY GENERATION.

WHAT THIS IS
============
The first generation path that derives an A006 schedule from DESIGN sources only. It reads a
project's recorded document readings, asks `a006_source_registry` which documents are
permitted to contribute, and composes an `AssemblySchedule` from the admitted documents'
pages ALONE. ASSY, FABS, GA and the PFC detail are excluded before any page reaches the
compositor; there is no post-hoc filter over a schedule that was composed from them.

WHY A SEPARATE PATH, AND NOT A FLAG ON THE OLD ONE
==================================================
`app.production_assembly_schedule.assembly_schedule_for_project` composes from EVERY recorded
document, deliberately, because a document-scoped read can look complete while another
document contradicts it. That boundary is retained, unchanged, as diagnostic/comparison
evidence. It cannot carry design-source authority: `assert_authority_permitted` refuses the
claim at its door. This module is the only producer of a `DesignSourceGeneration`, and that
type is constructible only here (a private token is required), so a review, reconstruction or
output path cannot fabricate one.

A1 AND A3 ARE NEVER RESOLVED
============================
The two architectural sets are separate registered identities. This module composes each
admitted source SEPARATELY as well as together, keeps per-page provenance for each, and
reports every value disagreement between them as a review flag. It has no approved-value
field, no preference rule and no tie-break: a conflict stays a conflict.

WHAT THE RESULT DISTINGUISHES
=============================
  * `captured_completeness` — the schedule's own statement state (COMPLETE/CONFLICTED/EMPTY)
    means only that the CAPTURED statements are settled or not. It is NOT verification.
  * `independent_verification` — always `NOT_VERIFIED`: no independent engineering or
    dimensional verification is performed here.
  * `fabrication_readiness` — always `NOT_READY`. There is no vocabulary in this module for
    a readiness claim.
  * unsupported connections, missing positions and unresolved facts are REVIEW FLAGS on the
    result, never silently absent.

WHAT IT DOES NOT DO
===================
It reads no PDF bytes, extracts no fact, applies no human decision record (section, mark
identity and membership decisions are deliberately not read: this path derives from source
content, not from a review that may itself have been derived from shop drawings), resolves no
A1/A3 conflict, invents no position, and writes nothing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import posixpath
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    GENERATION_AUTHORITY_DESIGN_SOURCE,
    PURPOSE_DESIGN_GENERATION,
    ObservedSource,
    SourceClassification,
    SourceRegistry,
    assert_registry_does_not_reclassify_known_sources,
    classify_source,
)
from app.cad_engine.assembly_schedule import AssemblySchedule, assembly_schedule
from app.production_assembly_schedule import (
    RecordedDocument,
    recorded_documents_for_project,
)

__all__ = [
    "GENERATION_AUTHORITY_DESIGN_SOURCE",
    "DESIGN_GENERATION_STATUS_EMPTY",
    "DESIGN_GENERATION_STATUS_REVIEW_REQUIRED",
    "DESIGN_GENERATION_STATUS_CAPTURED_ONLY",
    "DESIGN_GENERATION_STATUSES",
    "INDEPENDENT_VERIFICATION_NOT_VERIFIED",
    "FABRICATION_READINESS_NOT_READY",
    "SOURCE_BYTE_IDENTITY_VERIFIED",
    "SOURCE_BYTE_IDENTITY_NOT_PERFORMED",
    "SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE",
    "SOURCE_BYTE_IDENTITY_STATES",
    "A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH",
    "A006_SOURCE_REFUSED_BYTE_UNAVAILABLE",
    "A006_REVIEW_DESIGN_CONFLICT",
    "A006_REVIEW_REVISION_CONFLICT",
    "A006_REVIEW_APPLICABILITY_CONFLICT",
    "A006_REVIEW_PROVENANCE_AMBIGUOUS",
    "A006_REVIEW_PAGE_IDENTITY_UNSTATED",
    "A006_REVIEW_PAGE_PARSE_FAILED",
    "A006_REVIEW_DESIGN_EVIDENCE_ABSENT",
    "A006_REVIEW_DESIGN_SOURCE_NOT_READ",
    "A006_REVIEW_CONNECTION_TOPOLOGY_UNSUPPORTED",
    "A006_REVIEW_POSITIONS_NOT_DERIVED",
    "A006_REVIEW_MEMBER_UNRESOLVED",
    "A006_REVIEW_GRADE_NOT_STATED",
    "A006_REVIEW_INDEPENDENT_VERIFICATION_NOT_PERFORMED",
    "A006_REVIEW_FABRICATION_READINESS_NOT_CLAIMED",
    "PageCitation",
    "AdmittedDesignSource",
    "ExcludedSource",
    "SourceSchedule",
    "DesignConflict",
    "ReviewFlag",
    "DesignSourceGeneration",
    "design_source_schedule_for_project",
    "generation_fingerprint",
]

DESIGN_GENERATION_STATUS_EMPTY = "EMPTY"
DESIGN_GENERATION_STATUS_REVIEW_REQUIRED = "REVIEW_REQUIRED"
DESIGN_GENERATION_STATUS_CAPTURED_ONLY = "CAPTURED_ONLY"
DESIGN_GENERATION_STATUSES = (
    DESIGN_GENERATION_STATUS_EMPTY,
    DESIGN_GENERATION_STATUS_REVIEW_REQUIRED,
    DESIGN_GENERATION_STATUS_CAPTURED_ONLY,
)

#: The one verification verdict this module can state. There is no VERIFIED member.
INDEPENDENT_VERIFICATION_NOT_VERIFIED = "NOT_VERIFIED"
#: The one readiness verdict this module can state. There is no READY member.
FABRICATION_READINESS_NOT_READY = "NOT_READY"

#: Whether the ADMITTED sources' bytes were read and matched, separately from the document
#: row's recorded identity. A caller that supplies no `source_reader` gets NOT_PERFORMED and
#: the result states it; the registry match is a recorded-identity match, not a byte read.
SOURCE_BYTE_IDENTITY_VERIFIED = "VERIFIED"
SOURCE_BYTE_IDENTITY_NOT_PERFORMED = "NOT_PERFORMED"
SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE = "NO_ADMITTED_SOURCE"
SOURCE_BYTE_IDENTITY_STATES = (
    SOURCE_BYTE_IDENTITY_VERIFIED,
    SOURCE_BYTE_IDENTITY_NOT_PERFORMED,
    SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE,
)

A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH = (
    "A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH"
)
A006_SOURCE_REFUSED_BYTE_UNAVAILABLE = "A006_SOURCE_REFUSED_BYTE_UNAVAILABLE"

A006_REVIEW_DESIGN_CONFLICT = "A006_REVIEW_DESIGN_CONFLICT"
A006_REVIEW_REVISION_CONFLICT = "A006_REVIEW_REVISION_CONFLICT"
A006_REVIEW_APPLICABILITY_CONFLICT = "A006_REVIEW_APPLICABILITY_CONFLICT"
A006_REVIEW_PROVENANCE_AMBIGUOUS = "A006_REVIEW_PROVENANCE_AMBIGUOUS"
A006_REVIEW_PAGE_IDENTITY_UNSTATED = "A006_REVIEW_PAGE_IDENTITY_UNSTATED"
A006_REVIEW_PAGE_PARSE_FAILED = "A006_REVIEW_PAGE_PARSE_FAILED"
A006_REVIEW_DESIGN_EVIDENCE_ABSENT = "A006_REVIEW_DESIGN_EVIDENCE_ABSENT"
A006_REVIEW_DESIGN_SOURCE_NOT_READ = "A006_REVIEW_DESIGN_SOURCE_NOT_READ"
A006_REVIEW_CONNECTION_TOPOLOGY_UNSUPPORTED = (
    "A006_REVIEW_CONNECTION_TOPOLOGY_UNSUPPORTED"
)
A006_REVIEW_POSITIONS_NOT_DERIVED = "A006_REVIEW_POSITIONS_NOT_DERIVED"
A006_REVIEW_MEMBER_UNRESOLVED = "A006_REVIEW_MEMBER_UNRESOLVED"
A006_REVIEW_GRADE_NOT_STATED = "A006_REVIEW_GRADE_NOT_STATED"
A006_REVIEW_INDEPENDENT_VERIFICATION_NOT_PERFORMED = (
    "A006_REVIEW_INDEPENDENT_VERIFICATION_NOT_PERFORMED"
)
A006_REVIEW_FABRICATION_READINESS_NOT_CLAIMED = (
    "A006_REVIEW_FABRICATION_READINESS_NOT_CLAIMED"
)

#: The private capability. A `DesignSourceGeneration` cannot be built without it, so only
#: this module can mint the design-source authority object that the output builders require.
_GATE_TOKEN = object()

_FACT_FIELDS = ("section", "length_mm", "quantity")


@dataclasses.dataclass(frozen=True)
class PageCitation:
    """One admitted page, by the page's OWN recorded identity plus its document identity."""
    document_id: str
    drawing_id: str
    page_number: int
    drawing_number: str | None
    revision: str | None
    parse_failed: bool

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "page_number": self.page_number,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "parse_failed": self.parse_failed,
        }


@dataclasses.dataclass(frozen=True)
class AdmittedDesignSource:
    """ONE design document that passed the gate, with the pages it contributes."""
    document_id: str
    drawing_id: str
    drawing_set_id: str
    source_id: str
    file_name: str
    role: str
    content_sha256: str
    page_count: int
    pages: tuple[PageCitation, ...]
    drawing_number: str | None
    revision_label: str | None
    #: The registry's own issue/revision statement. It is NEVER promoted to a page reading;
    #: it is compared across peer sources only to detect an applicability disagreement.
    registry_revision_label: str | None = None
    peer_set: str | None = None

    @property
    def page_numbers(self) -> tuple[int, ...]:
        return tuple(page.page_number for page in self.pages)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "drawing_set_id": self.drawing_set_id,
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "content_sha256": self.content_sha256,
            "page_count": self.page_count,
            "drawing_number": self.drawing_number,
            "revision_label": self.revision_label,
            "registry_revision_label": self.registry_revision_label,
            "peer_set": self.peer_set,
            "pages": [page.as_mapping() for page in self.pages],
        }


@dataclasses.dataclass(frozen=True)
class ExcludedSource:
    """ONE document the gate refused, with the refusal code and the facts."""
    document_id: str | None
    drawing_id: str | None
    source_id: str | None
    content_sha256: str | None
    page_count: int | None
    role: str | None
    code: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "source_id": self.source_id,
            "content_sha256": self.content_sha256,
            "page_count": self.page_count,
            "role": self.role,
            "code": self.code,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class SourceSchedule:
    """ONE admitted document's own schedule, composed from that document's pages alone.

    This is the per-source view that keeps A1 and A3 distinct even when their page numbers
    and drawing numbers collide. The combined schedule is separate and is never a substitute.
    """
    source: AdmittedDesignSource
    schedule: AssemblySchedule


@dataclasses.dataclass(frozen=True)
class DesignConflict:
    """A disagreement between admitted design sources. It is never resolved here."""
    code: str
    mark: str | None
    field: str | None
    values: tuple[str, ...]
    sources: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "mark": self.mark,
            "field": self.field,
            "values": list(self.values),
            "sources": list(self.sources),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class ReviewFlag:
    """A fact the caller must review before relying on the generation."""
    code: str
    statement: str
    mark: str | None = None
    sources: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "statement": self.statement,
            "mark": self.mark,
            "sources": list(self.sources),
        }


def _schedule_mapping(schedule: AssemblySchedule) -> dict[str, Any]:
    return {
        "state": schedule.state,
        "rows": [
            {
                "mark": row.mark,
                "section": row.section,
                "approved_section": row.approved_section,
                "length_mm": row.length_mm,
                "quantity": row.quantity,
                "grade": row.grade,
                "membership_state": row.membership_state,
                "stated_assemblies": list(row.stated_assemblies),
                "statements": list(row.statements),
                "conflicts": list(row.conflicts),
                "unresolved_conflicts": list(row.unresolved_conflicts),
            }
            for row in schedule.rows
        ],
    }


@dataclasses.dataclass(frozen=True)
class DesignSourceGeneration:
    """A frozen design-source-only generation result.

    Constructible only inside this module (the private token is required). Every field is
    immutable; `generation_fingerprint` can be recomputed from the object at any time.
    """
    assembly_reference: str
    admitted_sources: tuple[AdmittedDesignSource, ...]
    excluded_sources: tuple[ExcludedSource, ...]
    per_source_schedules: tuple[SourceSchedule, ...]
    schedule: AssemblySchedule
    conflicts: tuple[DesignConflict, ...]
    review_flags: tuple[ReviewFlag, ...]
    generation_status: str
    captured_completeness: str
    independent_verification: str
    fabrication_readiness: str
    source_byte_identity: str
    _gate_token: object = dataclasses.field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._gate_token is not _GATE_TOKEN:
            raise TypeError(
                "a DesignSourceGeneration is produced by "
                "design_source_schedule_for_project; it is never constructed by a caller."
            )
        if self.generation_status not in DESIGN_GENERATION_STATUSES:
            raise ValueError(
                f"generation_status must be one of {list(DESIGN_GENERATION_STATUSES)}.")
        if self.independent_verification != INDEPENDENT_VERIFICATION_NOT_VERIFIED:
            raise ValueError(
                "this path performs no independent verification; the verdict is always "
                f"{INDEPENDENT_VERIFICATION_NOT_VERIFIED!r}.")
        if self.fabrication_readiness != FABRICATION_READINESS_NOT_READY:
            raise ValueError(
                "this path claims no fabrication readiness; the verdict is always "
                f"{FABRICATION_READINESS_NOT_READY!r}.")
        if not isinstance(self.schedule, AssemblySchedule):
            raise TypeError("schedule must be an AssemblySchedule.")
        if self.source_byte_identity not in SOURCE_BYTE_IDENTITY_STATES:
            raise ValueError(
                f"source_byte_identity must be one of "
                f"{list(SOURCE_BYTE_IDENTITY_STATES)}.")

    @property
    def authority(self) -> str:
        return GENERATION_AUTHORITY_DESIGN_SOURCE

    @property
    def admitted_source_ids(self) -> tuple[str, ...]:
        return tuple(source.source_id for source in self.admitted_sources)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "authority": self.authority,
            "assembly_reference": self.assembly_reference,
            "generation_status": self.generation_status,
            "captured_completeness": self.captured_completeness,
            "captured_completeness_is_verification": False,
            "independent_verification": self.independent_verification,
            "fabrication_readiness": self.fabrication_readiness,
            "source_byte_identity": self.source_byte_identity,
            "admitted_sources": [
                source.as_mapping() for source in self.admitted_sources],
            "excluded_sources": [
                source.as_mapping() for source in self.excluded_sources],
            "schedule": _schedule_mapping(self.schedule),
            "per_source_schedules": [
                {
                    "source_id": entry.source.source_id,
                    "document_id": entry.source.document_id,
                    "drawing_id": entry.source.drawing_id,
                    "schedule": _schedule_mapping(entry.schedule),
                }
                for entry in self.per_source_schedules
            ],
            "conflicts": [conflict.as_mapping() for conflict in self.conflicts],
            "review_flags": [flag.as_mapping() for flag in self.review_flags],
        }


def _bytes_match(source: Any, data: Any) -> bool:
    """Whether `data` is exactly the registered bytes, checked against the SAME registry entry.

    The module-level `verify_registered_source_bytes` checks the default registry; a gate
    invoked with another registry must compare against that registry's entry, not the default.
    """
    if not isinstance(data, (bytes, bytearray)):
        return False
    payload = bytes(data)
    return (
        len(payload) == source.byte_size
        and hashlib.sha256(payload).hexdigest() == source.content_sha256
    )


def _observed(document: RecordedDocument) -> ObservedSource:
    file_name = (
        posixpath.basename(document.storage_path)
        if isinstance(document.storage_path, str) and document.storage_path.strip()
        else None
    )
    return ObservedSource(
        content_sha256=document.content_sha256,
        page_count=document.page_count,
        document_id=document.document_id,
        file_name=file_name,
        byte_size=document.byte_size,
    )


def _page_citations(document: RecordedDocument) -> tuple[PageCitation, ...]:
    citations: list[PageCitation] = []
    for page in document.pages:
        number = page.get("page_number")
        if isinstance(number, bool) or not isinstance(number, int):
            continue
        citations.append(PageCitation(
            document_id=document.document_id or "",
            drawing_id=document.drawing_id,
            page_number=number,
            drawing_number=page.get("drawing_number")
            if isinstance(page.get("drawing_number"), str) else None,
            revision=page.get("revision")
            if isinstance(page.get("revision"), str) else None,
            parse_failed=bool(page.get("parse_failed")),
        ))
    citations.sort(key=lambda citation: citation.page_number)
    return tuple(citations)


def _admitted_source(
    document: RecordedDocument, classification: SourceClassification,
) -> AdmittedDesignSource:
    registered = classification.source
    assert registered is not None
    pages = _page_citations(document)
    drawing_number = next(
        (page.drawing_number for page in pages if page.drawing_number), None)
    return AdmittedDesignSource(
        document_id=document.document_id or "",
        drawing_id=document.drawing_id,
        drawing_set_id=document.drawing_set_id,
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
        pages=pages,
        drawing_number=drawing_number,
        revision_label=document.document_revision_label,
        registry_revision_label=registered.revision_label,
        peer_set=registered.peer_set,
    )


def _excluded_source(
    document: RecordedDocument, classification: SourceClassification,
) -> ExcludedSource:
    registered = classification.source
    return ExcludedSource(
        document_id=document.document_id,
        drawing_id=document.drawing_id,
        source_id=registered.source_id if registered is not None else None,
        content_sha256=document.content_sha256,
        page_count=document.page_count,
        role=classification.role,
        code=classification.refusal_code or "A006_SOURCE_REFUSED_NOT_ADMITTED",
        statement=classification.statement,
    )


def _value_text(value: Any) -> str:
    return "None" if value is None else str(value)


def _value_conflicts(
    per_source: Sequence[SourceSchedule],
) -> tuple[DesignConflict, ...]:
    """Every field on which two admitted sources state different values for one mark."""
    marks = sorted({
        row.mark for source in per_source for row in source.schedule.rows
    })
    conflicts: list[DesignConflict] = []
    for mark in marks:
        rows = [
            (source, row)
            for source in per_source
            for row in source.schedule.rows
            if row.mark == mark
        ]
        if len({source.source.source_id for source, _ in rows}) < 2:
            continue
        for field in _FACT_FIELDS:
            values = {
                _value_text(getattr(row, field))
                for _, row in rows
            }
            if len(values) < 2:
                continue
            sources = tuple(sorted({
                source.source.source_id for source, row in rows
                if _value_text(getattr(row, field)) in values
            }))
            conflicts.append(DesignConflict(
                code=A006_REVIEW_DESIGN_CONFLICT,
                mark=mark,
                field=field,
                values=tuple(sorted(values)),
                sources=sources,
                statement=(
                    f"{mark} {field}: the admitted design sources disagree "
                    f"({', '.join(sorted(values))}); the value is NOT resolved, and no "
                    "source is preferred."
                ),
            ))
    return tuple(conflicts)


def _revision_conflicts(
    admitted: Sequence[AdmittedDesignSource],
) -> tuple[DesignConflict, ...]:
    """The same page drawing number carrying different recorded revisions across sources."""
    revisions: dict[str, dict[str, set[str]]] = {}
    for source in admitted:
        for page in source.pages:
            if not page.drawing_number or not page.revision:
                continue
            revisions.setdefault(page.drawing_number, {}).setdefault(
                page.revision, set()).add(source.source_id)
    conflicts: list[DesignConflict] = []
    for drawing_number in sorted(revisions):
        by_revision = revisions[drawing_number]
        if len(by_revision) < 2:
            continue
        sources = tuple(sorted({
            source_id for ids in by_revision.values() for source_id in ids
        }))
        conflicts.append(DesignConflict(
            code=A006_REVIEW_REVISION_CONFLICT,
            mark=None,
            field="revision",
            values=tuple(sorted(by_revision)),
            sources=sources,
            statement=(
                f"drawing {drawing_number} is recorded at revisions "
                f"{sorted(by_revision)} by different admitted design sources; applicability "
                "is NOT resolved, and no revision is preferred."
            ),
        ))
    return tuple(conflicts)


def _applicability_conflicts(
    admitted: Sequence[AdmittedDesignSource],
) -> tuple[DesignConflict, ...]:
    """Peer sources that do not agree on the issue/revision they claim to be.

    This is an APPLICABILITY observation, not a page reading: the registry's own revision
    statement and the document row's recorded revision label are compared across sources in
    the same peer set. A disagreement is flagged and never resolved; an absent label is not a
    disagreement.
    """
    groups: dict[str, list[AdmittedDesignSource]] = {}
    for source in admitted:
        if source.peer_set:
            groups.setdefault(source.peer_set, []).append(source)
    conflicts: list[DesignConflict] = []
    for peer_set in sorted(groups):
        sources = groups[peer_set]
        if len(sources) < 2:
            continue
        registry_labels = {
            source.registry_revision_label for source in sources
            if source.registry_revision_label
        }
        document_labels = {
            source.revision_label for source in sources if source.revision_label
        }
        if len(registry_labels) < 2 and len(document_labels) < 2:
            continue
        values = tuple(sorted(registry_labels | document_labels))
        conflicts.append(DesignConflict(
            code=A006_REVIEW_APPLICABILITY_CONFLICT,
            mark=None,
            field="applicability",
            values=values,
            sources=tuple(sorted(source.source_id for source in sources)),
            statement=(
                f"the peer design sources {sorted(source.file_name for source in sources)} "
                f"state different issue/revision applicability ({list(values)}); which issue "
                "governs is NOT resolved, and neither source is preferred."
            ),
        ))
    return tuple(conflicts)


def _provenance_flags(
    admitted: Sequence[AdmittedDesignSource],
) -> tuple[ReviewFlag, ...]:
    """Flag page citations that cannot identify their document from the citation alone."""
    seen: dict[tuple[str, int], set[str]] = {}
    for source in admitted:
        for page in source.pages:
            if not page.drawing_number:
                continue
            seen.setdefault((page.drawing_number, page.page_number), set()).add(
                source.source_id)
    collisions = sorted(
        key for key, sources in seen.items() if len(sources) > 1)
    if not collisions:
        return ()
    sample = ", ".join(
        f"drawing {drawing} page {page}" for drawing, page in collisions[:10])
    more = "" if len(collisions) <= 10 else f" (+{len(collisions) - 10} more)"
    return (ReviewFlag(
        code=A006_REVIEW_PROVENANCE_AMBIGUOUS,
        statement=(
            f"{len(collisions)} page citation(s) occur in more than one admitted design "
            f"source with the same drawing number and page: {sample}{more}. The per-source "
            "schedules preserve each document separately; a citation that names only the "
            "drawing and page does not identify which document it came from."
        ),
        sources=tuple(sorted({
            source_id for key in collisions for source_id in seen[key]
        })),
    ),)


def _page_identity_flags(
    admitted: Sequence[AdmittedDesignSource],
) -> tuple[ReviewFlag, ...]:
    """Pages whose own drawing number or revision is unstated.

    A page without those fields cannot carry verifiable page provenance, so it is reported
    rather than silently cited by page number alone. The page is still read: its content is
    the source's content; it is the CITATION identity that is incomplete.
    """
    unstated: list[tuple[str, int]] = []
    for source in admitted:
        for page in source.pages:
            if not page.drawing_number or not page.revision:
                unstated.append((source.source_id, page.page_number))
    if not unstated:
        return ()
    sample = ", ".join(
        f"{source_id} page {number}" for source_id, number in unstated[:10])
    more = "" if len(unstated) <= 10 else f" (+{len(unstated) - 10} more)"
    return (ReviewFlag(
        code=A006_REVIEW_PAGE_IDENTITY_UNSTATED,
        statement=(
            f"{len(unstated)} admitted design page(s) state no drawing number and/or "
            f"revision: {sample}{more}. Their content is read, but their page provenance "
            "cannot be verified from the page's own identity."
        ),
        sources=tuple(sorted({source_id for source_id, _ in unstated})),
    ),)


def _parse_failure_flags(
    admitted: Sequence[AdmittedDesignSource],
) -> tuple[ReviewFlag, ...]:
    """Admitted pages whose response could not be parsed.

    A parse-failed page is represented as a page that could not be read — not as a page
    that was read and held nothing. It contributes no members, and the gap is stated.
    """
    failed: list[tuple[str, int]] = []
    for source in admitted:
        for page in source.pages:
            if page.parse_failed:
                failed.append((source.source_id, page.page_number))
    if not failed:
        return ()
    sample = ", ".join(
        f"{source_id} page {number}" for source_id, number in failed[:10])
    more = "" if len(failed) <= 10 else f" (+{len(failed) - 10} more)"
    return (ReviewFlag(
        code=A006_REVIEW_PAGE_PARSE_FAILED,
        statement=(
            f"{len(failed)} admitted design page(s) could not be parsed and contribute no "
            f"reading: {sample}{more}. They are not treated as empty successes."
        ),
        sources=tuple(sorted({source_id for source_id, _ in failed})),
    ),)


def _flag_member_rows(schedule: AssemblySchedule) -> tuple[ReviewFlag, ...]:
    flags: list[ReviewFlag] = []
    for row in schedule.rows:
        if not row.trustworthy:
            reasons = row.unresolved_conflicts or row.conflicts
            detail = "; ".join(reasons) if reasons else row.membership_reason
            flags.append(ReviewFlag(
                code=A006_REVIEW_MEMBER_UNRESOLVED,
                statement=(
                    f"{row.mark} is not settled from the admitted design sources: {detail}"
                ),
                mark=row.mark,
            ))
        if not (isinstance(row.grade, str) and row.grade.strip()
                and row.grade.strip().upper() != "NOT SPECIFIED"):
            flags.append(ReviewFlag(
                code=A006_REVIEW_GRADE_NOT_STATED,
                statement=(
                    f"{row.mark}: the admitted design sources state no grade, and this "
                    "path invents none. The grade is unresolved."
                ),
                mark=row.mark,
            ))
    return tuple(flags)


def design_source_schedule_for_project(
    project_id: str,
    assembly_reference: str,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
    section_properties_for: Callable[[str], Mapping[str, Any] | None] | None = None,
    source_reader: Callable[[RecordedDocument], bytes] | None = None,
) -> DesignSourceGeneration:
    """Compose A006 from admitted DESIGN sources only, or state that there are none.

    A document contributes only after `classify_source(..., PURPOSE_DESIGN_GENERATION)`
    admits it. Comparison/reference documents and unregistered/unverified documents are
    listed in `excluded_sources` and their pages never reach `assembly_schedule`.

    IDENTITY HAS TWO LAYERS, AND THE RESULT SAYS WHICH WERE APPLIED. The registry match is
    against the document row's RECORDED content SHA-256 and page count. When a
    `source_reader(document) -> bytes` is supplied, each admitted document's ACTUAL bytes are
    read and hashed too; a mismatch or unreadable object excludes the document and
    `source_byte_identity` is `VERIFIED` only when every admitted document passed. With no
    reader, the result says `NOT_PERFORMED` — a recorded identity match is never presented as
    a byte read.

    A project with no admitted design source returns an EMPTY schedule with an explicit
    `A006_REVIEW_DESIGN_EVIDENCE_ABSENT` flag. That is a statement about the DESIGN evidence,
    not a fabrication fact, and it is never replaced by facts from a comparison source.

    There is deliberately NO `grade` argument. A grade supplied by a caller could have been
    read from a shop drawing, and this path cannot tell where it came from; so every row's
    grade is left as the sources state it (normally nothing) and an unresolved grade is
    flagged rather than filled in.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    if not (isinstance(assembly_reference, str) and assembly_reference.strip()):
        raise ValueError("assembly_reference must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    # A caller-supplied registry is a TEST seam for synthetic sources, not a way to
    # reclassify a registered comparison/reference document as a design source.
    assert_registry_does_not_reclassify_known_sources(reg)

    documents = recorded_documents_for_project(
        project_id, repository=repository, with_document_identity=True)

    admitted: list[AdmittedDesignSource] = []
    excluded: list[ExcludedSource] = []
    for document in documents:
        classification = classify_source(
            _observed(document), registry=reg, purpose=PURPOSE_DESIGN_GENERATION)
        if not classification.generation_permitted:
            excluded.append(_excluded_source(document, classification))
            continue
        if source_reader is not None:
            try:
                data = source_reader(document)
            except Exception as error:  # noqa: BLE001 - an unreadable source is a refusal
                excluded.append(ExcludedSource(
                    document_id=document.document_id,
                    drawing_id=document.drawing_id,
                    source_id=classification.source.source_id
                    if classification.source is not None else None,
                    content_sha256=document.content_sha256,
                    page_count=document.page_count,
                    role=classification.role,
                    code=A006_SOURCE_REFUSED_BYTE_UNAVAILABLE,
                    statement=(
                        "the document's bytes could not be read for identity verification "
                        f"({type(error).__name__}: {error}); an unreadable source is "
                        "excluded, never verified by its recorded row alone."
                    ),
                ))
                continue
            if classification.source is None or not _bytes_match(
                    classification.source, data):
                excluded.append(ExcludedSource(
                    document_id=document.document_id,
                    drawing_id=document.drawing_id,
                    source_id=(classification.source.source_id
                               if classification.source is not None else None),
                    content_sha256=document.content_sha256,
                    page_count=document.page_count,
                    role=classification.role,
                    code=A006_SOURCE_REFUSED_BYTE_IDENTITY_MISMATCH,
                    statement=(
                        "the document's actual bytes do not hash/size to its registered "
                        "identity; a recorded hash that the bytes do not support is not "
                        "evidence, and the document is excluded."
                    ),
                ))
                continue
        if not document.lineage_consistent:
            excluded.append(ExcludedSource(
                document_id=document.document_id,
                drawing_id=document.drawing_id,
                source_id=classification.source.source_id
                if classification.source is not None else None,
                content_sha256=document.content_sha256,
                page_count=document.page_count,
                role=classification.role,
                code="A006_SOURCE_REFUSED_LINEAGE_INCONSISTENT",
                statement=(
                    "the capture rows read for this document do not all name its own "
                    "drawing and drawing set; a capture filed under another lineage is not "
                    "evidence for a design source and is excluded."
                ),
            ))
            continue
        citations = _page_citations(document)
        if document.page_count is not None:
            beyond = [page.page_number for page in citations
                      if page.page_number > document.page_count]
            if beyond:
                excluded.append(ExcludedSource(
                    document_id=document.document_id,
                    drawing_id=document.drawing_id,
                    source_id=classification.source.source_id
                    if classification.source is not None else None,
                    content_sha256=document.content_sha256,
                    page_count=document.page_count,
                    role=classification.role,
                    code="A006_SOURCE_REFUSED_PAGE_OUT_OF_RANGE",
                    statement=(
                        f"page(s) {beyond} are beyond the document's own "
                        f"{document.page_count}-page count; a page outside the verified "
                        "source is never composed."
                    ),
                ))
                continue
        admitted.append(_admitted_source(document, classification))

    admitted_tuple = tuple(admitted)
    per_source: list[SourceSchedule] = []
    for source in admitted_tuple:
        document = next(
            row for row in documents
            if row.document_id == source.document_id
            and row.drawing_id == source.drawing_id
        )
        per_source.append(SourceSchedule(
            source=source,
            schedule=assembly_schedule(
                assembly_reference,
                document.pages,
                section_properties_for=section_properties_for,
            ),
        ))

    pages = tuple(
        page
        for source in admitted_tuple
        for document in documents
        if document.document_id == source.document_id
        and document.drawing_id == source.drawing_id
        for page in document.pages
    )
    combined = assembly_schedule(
        assembly_reference,
        pages,
        section_properties_for=section_properties_for,
    )

    conflicts: tuple[DesignConflict, ...] = ()
    if len(per_source) > 1:
        conflicts = (
            _value_conflicts(per_source)
            + _revision_conflicts(admitted_tuple)
            + _applicability_conflicts(admitted_tuple)
        )

    flags: list[ReviewFlag] = []
    if not admitted_tuple:
        flags.append(ReviewFlag(
            code=A006_REVIEW_DESIGN_EVIDENCE_ABSENT,
            statement=(
                "no registered, identity-verified DESIGN_STRUCTURAL or "
                "DESIGN_ARCHITECTURAL document with a recorded reading contributes to this "
                "project's A006 schedule. No schedule is borrowed from assembly, "
                "fabrication, GA or amendment sources."
            ),
        ))
    else:
        flags.extend(_provenance_flags(admitted_tuple))
        flags.extend(_page_identity_flags(admitted_tuple))
        flags.extend(_parse_failure_flags(admitted_tuple))
    for conflict in conflicts:
        flags.append(ReviewFlag(
            code=conflict.code,
            statement=conflict.statement,
            mark=conflict.mark,
            sources=conflict.sources,
        ))
    flags.extend(_flag_member_rows(combined))

    admitted_ids = {source.source_id for source in admitted_tuple}
    for registered in reg.design_sources:
        if registered.source_id in admitted_ids:
            continue
        flags.append(ReviewFlag(
            code=A006_REVIEW_DESIGN_SOURCE_NOT_READ,
            statement=(
                f"registered design source {registered.file_name!r} "
                f"({registered.role}) has no recorded reading admitted to this project: it "
                "is not present, not ingested, or its recorded identity did not match. It "
                "contributes nothing rather than being replaced by another document."
            ),
            sources=(registered.source_id,),
        ))

    flags.extend((
        ReviewFlag(
            code=A006_REVIEW_CONNECTION_TOPOLOGY_UNSUPPORTED,
            statement=(
                "A006's source connections are welded sub-connections joining all five "
                "members; the current CAD/drawing path supports only a reviewed END_PLATE "
                "connection (and the separately-reviewed welded topologies). No A006 "
                "connection geometry is derived here, and no connection drawing is made."
            ),
        ),
        ReviewFlag(
            code=A006_REVIEW_POSITIONS_NOT_DERIVED,
            statement=(
                "no member positions, levels or attachment locations are derived from the "
                "design sources; the schedule carries no positions and none are invented."
            ),
        ),
        ReviewFlag(
            code=A006_REVIEW_INDEPENDENT_VERIFICATION_NOT_PERFORMED,
            statement=(
                "captured completeness is not independent verification. No engineering or "
                "dimensional verification was performed by this path."
            ),
        ),
        ReviewFlag(
            code=A006_REVIEW_FABRICATION_READINESS_NOT_CLAIMED,
            statement=(
                "no fabrication readiness is claimed. Unsupported connections, missing "
                "positions and unresolved design facts remain flagged."
            ),
        ),
    ))

    if not admitted_tuple or combined.state == "EMPTY":
        status = DESIGN_GENERATION_STATUS_EMPTY
    elif conflicts or any(not row.trustworthy for row in combined.rows):
        status = DESIGN_GENERATION_STATUS_REVIEW_REQUIRED
    else:
        status = DESIGN_GENERATION_STATUS_CAPTURED_ONLY

    if source_reader is None:
        byte_identity = SOURCE_BYTE_IDENTITY_NOT_PERFORMED
    elif not admitted_tuple:
        byte_identity = SOURCE_BYTE_IDENTITY_NO_ADMITTED_SOURCE
    else:
        byte_identity = SOURCE_BYTE_IDENTITY_VERIFIED

    return DesignSourceGeneration(
        assembly_reference=assembly_reference,
        admitted_sources=admitted_tuple,
        excluded_sources=tuple(excluded),
        per_source_schedules=tuple(per_source),
        schedule=combined,
        conflicts=conflicts,
        review_flags=tuple(flags),
        generation_status=status,
        captured_completeness=combined.state,
        independent_verification=INDEPENDENT_VERIFICATION_NOT_VERIFIED,
        fabrication_readiness=FABRICATION_READINESS_NOT_READY,
        source_byte_identity=byte_identity,
        _gate_token=_GATE_TOKEN,
    )


def generation_fingerprint(generation: DesignSourceGeneration) -> str:
    """The canonical SHA-256 of a generation result, for before/after equality checks.

    The projection is built from immutable fields only. The comparison harness recomputes it
    and reports the value it saw, so a consumer can prove the result it compared against was
    not changed by comparing.
    """
    if not isinstance(generation, DesignSourceGeneration):
        raise TypeError("a generation fingerprint requires a DesignSourceGeneration.")
    canonical = json.dumps(
        generation.as_mapping(), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
