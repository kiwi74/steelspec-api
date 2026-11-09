"""
M1.41 — THE EVIDENCE-CITED REVIEWER TASK PACK.

WHAT THIS IS
============
One READ-ONLY layer over the M1.40 source inventory. For every AI connection
candidate it states, field by field:

  * WHAT SteelSpec believes it has (the review report's own AI value and category);
  * WHAT is missing or uncertain (the report's own missing / needs-confirmation
    fields, verbatim);
  * WHERE the available source evidence is (the exact J28 annotation occurrences
    on the candidate's page, with their own drawing, page, run, extractor version,
    coordinates and source-PDF SHA-256);
  * WHICH page and drawing sheet are involved (the capture's own page identity);
  * WHAT the reviewer must decide (the genuine 7AC task set, built by the
    existing `evaluate_project_for_automation` + `build_exception_resolution_package`,
    including each task's own field_name, answer type and question).

EVIDENCE IS AN ADDRESS, NOT A VALUE
===================================
Nothing here copies a value out of an annotation into an engineering field. An
annotation item is `SOURCE_TEXT`: the PDF's own text run at its own coordinates.
A J66 citation is `HUMAN_RECORDED`: an address a reviewer already recorded for a
field of a reviewed revision — it carries no value either. The candidate's AI
reading remains labelled `AI_EXTRACTED`. The four labels are never merged.

WHAT IT REFUSES TO CLAIM
========================
  * An annotation is linked to a candidate only when its own `drawing_id` AND
    `page_number` equal the candidate's, and its recorded source-PDF SHA-256
    equals the document's recorded content SHA-256 (or one of the two is absent,
    which is reported as UNVERIFIED rather than as a match).
  * A SHA mismatch is a CONFLICT: the occurrence is excluded, never cited.
  * A J66 citation is attached only when its own `document_id` equals the
    candidate's document. A NULL document id is UNVERIFIED; a different one is
    a CONFLICT. Neither is attached.
  * A citation is attached only when its package id identifies exactly ONE
    candidate across the whole inventory. A package id that repeats in another
    document/lineage is AMBIGUOUS and its citations are attached to none.
  * A field with no evidence says NO_EVIDENCE. It is never given page text that
    merely happens to be nearby.
  * Exact text matching is EXACT (the whole run equals the value, or a member
    reference equals the occurrence's mark candidate). A numeric AI value is
    never matched against page text.

TASK GROUPING
=============
Tasks are grouped for PRESENTATION only when they address the same field, have
the same stated task type, AND cite at least one DIRECT source-text evidence
item whose full address (document, drawing, page, run, extractor version,
source SHA, x, y) is identical. A group never spans documents. Every member
keeps its own candidate identity, its own task id and its own decision: nothing
here reuses one connection's answer for another.

WHAT IT NEVER DOES
==================
No write, no SQL, no migration, no storage, no AI call, no CAD, no drawing. It
reads existing repository functions, the existing capture/annotation standing
rules, and the existing pure 7A/7C builders. It applies no recorded decision to
a candidate and changes no engineering boundary; `engineering_approval` and
`fabrication_ready` remain hard False.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.connection_review_package import (
    CATEGORY_MISSING,
    CATEGORY_NEEDS_CONFIRMATION,
)
from app.cad_engine.exception_resolution import (
    ANSWER_MEMBER_POSITION_ATTACHMENTS,
    build_exception_resolution_package,
)
from app.cad_engine.project_automation import evaluate_project_for_automation
from app.cad_engine.reviewed_connection_specification import PROVENANCE_AI_EXTRACTED
from app.cad_engine.reviewer_workload_reduction import CATEGORIES, classify_task
from app.production_review.source_inventory import (
    SourceInventory,
    build_source_inventory,
)

__all__ = [
    "SCHEMA",
    "EVIDENCE_TASK_PACK_SCOPE_STATEMENT",
    "PROVENANCE_SOURCE_TEXT",
    "PROVENANCE_HUMAN_RECORDED",
    "PROVENANCE_AI_INTERPRETATION",
    "PROVENANCE_NOT_AVAILABLE",
    "EVIDENCE_DIRECT_SOURCE_TEXT",
    "EVIDENCE_HUMAN_RECORDED_CITATION",
    "EVIDENCE_AI_INTERPRETATION_ONLY",
    "EVIDENCE_NO_EVIDENCE",
    "ANNOTATIONS_LOADED",
    "ANNOTATIONS_NOT_RECORDED",
    "ANNOTATIONS_STORE_UNAVAILABLE",
    "ANNOTATIONS_UNREADABLE",
    "CITATIONS_LOADED",
    "CITATIONS_NO_RECORDED_REVISION",
    "CITATIONS_INSTANCE_AMBIGUOUS",
    "CITATIONS_STORE_UNAVAILABLE",
    "CITATIONS_UNREADABLE",
    "SOURCE_BYTES_VERIFIED",
    "SOURCE_BYTES_UNVERIFIED",
    "SOURCE_BYTES_MISMATCH",
    "CONFLICT_ANNOTATION_SOURCE_BYTES_MISMATCH",
    "CONFLICT_CITATION_DOCUMENT_MISMATCH",
    "CONFLICT_CITATION_DOCUMENT_UNVERIFIED",
    "CONFLICT_CITATION_PACKAGE_AMBIGUOUS",
    "EvidenceItem",
    "FieldEvidence",
    "CandidateEvidencePack",
    "TaskGroup",
    "EvidenceTaskPack",
    "build_evidence_task_pack",
]

SCHEMA = "steelspec-evidence-task-pack-1"

EVIDENCE_TASK_PACK_SCOPE_STATEMENT = (
    "This pack states evidence ADDRESSES, never evidence values. A SOURCE_TEXT item is "
    "the PDF's own text run at its own recorded coordinates; a HUMAN_RECORDED item is a "
    "citation a reviewer already recorded; an AI item is the vision model's reading. No "
    "annotation or citation has been converted into an engineering answer. Only evidence "
    "from the SAME document, drawing and page is attached, and only when the recorded "
    "source bytes agree. Tasks are the existing 7AC task set; grouping is presentation "
    "only and merges no decision."
)

PROVENANCE_SOURCE_TEXT = "SOURCE_TEXT"
PROVENANCE_HUMAN_RECORDED = "HUMAN_RECORDED"
PROVENANCE_AI_INTERPRETATION = PROVENANCE_AI_EXTRACTED       # "AI_EXTRACTED"
PROVENANCE_NOT_AVAILABLE = "NOT_AVAILABLE"

EVIDENCE_DIRECT_SOURCE_TEXT = "DIRECT_SOURCE_TEXT"
EVIDENCE_HUMAN_RECORDED_CITATION = "HUMAN_RECORDED_CITATION"
EVIDENCE_AI_INTERPRETATION_ONLY = "AI_INTERPRETATION_ONLY"
EVIDENCE_NO_EVIDENCE = "NO_EVIDENCE"

ANNOTATIONS_LOADED = "ANNOTATIONS_LOADED"
ANNOTATIONS_NOT_RECORDED = "ANNOTATIONS_NOT_RECORDED"
ANNOTATIONS_STORE_UNAVAILABLE = "ANNOTATIONS_STORE_UNAVAILABLE"
ANNOTATIONS_UNREADABLE = "ANNOTATIONS_UNREADABLE"

CITATIONS_LOADED = "CITATIONS_LOADED"
CITATIONS_NO_RECORDED_REVISION = "CITATIONS_NO_RECORDED_REVISION"
CITATIONS_INSTANCE_AMBIGUOUS = "CITATIONS_INSTANCE_AMBIGUOUS"
CITATIONS_STORE_UNAVAILABLE = "CITATIONS_STORE_UNAVAILABLE"
CITATIONS_UNREADABLE = "CITATIONS_UNREADABLE"

SOURCE_BYTES_VERIFIED = "VERIFIED"
SOURCE_BYTES_UNVERIFIED = "UNVERIFIED"
SOURCE_BYTES_MISMATCH = "MISMATCH"

CONFLICT_ANNOTATION_SOURCE_BYTES_MISMATCH = "ANNOTATION_SOURCE_BYTES_MISMATCH"
CONFLICT_CITATION_DOCUMENT_MISMATCH = "CITATION_DOCUMENT_MISMATCH"
CONFLICT_CITATION_DOCUMENT_UNVERIFIED = "CITATION_DOCUMENT_UNVERIFIED"
CONFLICT_CITATION_PACKAGE_AMBIGUOUS = "CITATION_PACKAGE_AMBIGUOUS"

#: A grouped task's answer type names the fields it supplies. This is the ONLY
#: field association derived from an answer type, and it is exactly the three
#: fields the answer's own payload shape carries (marks, position, attachments).
_GROUPED_ANSWER_FIELDS = {
    ANSWER_MEMBER_POSITION_ATTACHMENTS: (
        "connected_member_marks", "position", "attachments",
    ),
}


# --------------------------------------------------------------------------------------
# Seams. Imported on use so importing this module builds no Supabase client and a
# test can supply its own store.
# --------------------------------------------------------------------------------------
def _repository():
    from app.engineering_data import repository

    return repository


def _annotations():
    from app.engineering_data import pdf_annotation_evidence

    return pdf_annotation_evidence


def _citation_store():
    """The module that owns the J66 citation reads. It is NOT the general repository."""
    from app.engineering_data import connection_review_repository

    return connection_review_repository


def _citation_store_for(repository: Any) -> Any:
    """The citation reader: the injected repository when it implements one, else J66's."""
    if callable(getattr(repository, "load_review_citations", None)) \
            and callable(getattr(repository, "latest_recorded_revision", None)):
        return repository
    return _citation_store()


def _store_is_absent(error: BaseException) -> bool:
    code = getattr(error, "code", None)
    if code == "PGRST205":
        return True
    text = str(error)
    return "PGRST205" in text or "Could not find the table" in text


def _json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_json_value(item) for item in sorted(value, key=repr)]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


# --------------------------------------------------------------------------------------
# Wire models.
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class EvidenceItem:
    """One evidence ADDRESS. `provenance` says what kind of address it is."""

    kind: str
    provenance: str
    address: Mapping[str, Any]
    text: str | None = None
    mark_candidate: Any = None
    mark_readable: Any = None
    schedule_row_candidate: Any = None
    tag_box_present: Any = None
    leader_present: Any = None
    nearby_text: tuple[Mapping[str, Any], ...] = ()
    match: str | None = None
    citation_kind: str | None = None
    ordinal: int | None = None
    anchor: Any = None
    value: Any = None
    source_bytes: str | None = None

    def fingerprint(self) -> tuple:
        """The exact address a grouped item must share, including its position."""
        address = self.address
        return (
            self.kind,
            self.provenance,
            address.get("document_id"),
            address.get("drawing_id"),
            address.get("page_number"),
            address.get("analysis_run_id"),
            address.get("extractor_version"),
            address.get("source_pdf_sha256"),
            address.get("annotation_x"),
            address.get("annotation_y"),
        )

    def to_response(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "provenance": self.provenance,
            "address": dict(self.address),
            "match": self.match,
            "text": self.text,
            "mark_candidate": self.mark_candidate,
            "mark_readable": self.mark_readable,
            "schedule_row_candidate": self.schedule_row_candidate,
            "tag_box_present": self.tag_box_present,
            "leader_present": self.leader_present,
            "nearby_text": [dict(item) for item in self.nearby_text],
            "citation_kind": self.citation_kind,
            "ordinal": self.ordinal,
            "anchor": _json_value(self.anchor),
            "value": _json_value(self.value),
            "source_bytes": self.source_bytes,
        }


@dataclasses.dataclass(frozen=True)
class FieldEvidence:
    field: str
    category: str | None
    provenance: str | None
    ai_value: Any
    current_value: Any
    note: str | None
    decision_required: bool
    evidence_status: str
    evidence: tuple[EvidenceItem, ...]
    task_ids: tuple[str, ...]
    conflicts: tuple[Mapping[str, Any], ...]

    def to_response(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "category": self.category,
            "provenance": self.provenance,
            "ai_value": _json_value(self.ai_value),
            "current_value": _json_value(self.current_value),
            "note": self.note,
            "decision_required": self.decision_required,
            "evidence_status": self.evidence_status,
            "evidence": [item.to_response() for item in self.evidence],
            "task_ids": list(self.task_ids),
            "conflicts": [dict(conflict) for conflict in self.conflicts],
        }

    @property
    def direct_evidence(self) -> tuple[EvidenceItem, ...]:
        return tuple(
            item for item in self.evidence
            if item.provenance == PROVENANCE_SOURCE_TEXT
        )


@dataclasses.dataclass(frozen=True)
class CandidateEvidencePack:
    document_id: str | None
    drawing_id: str | None
    package_id: str
    page: int | None
    source: Mapping[str, Any]
    fields: tuple[FieldEvidence, ...]
    page_evidence: tuple[EvidenceItem, ...]
    conflicts: tuple[Mapping[str, Any], ...]
    citations: Mapping[str, Any]
    tasks: tuple[Mapping[str, Any], ...]
    tasks_by_field: Mapping[str, tuple[str, ...]]
    statement: str = EVIDENCE_TASK_PACK_SCOPE_STATEMENT

    def to_response(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "page": self.page,
            "source": dict(self.source),
            "statement": self.statement,
            "fields": [field.to_response() for field in self.fields],
            "page_evidence": [item.to_response() for item in self.page_evidence],
            "conflicts": [dict(conflict) for conflict in self.conflicts],
            "citations": dict(self.citations),
            "tasks": [dict(task) for task in self.tasks],
            "tasks_by_field": {
                field: list(ids) for field, ids in self.tasks_by_field.items()
            },
        }


@dataclasses.dataclass(frozen=True)
class TaskGroup:
    field: str
    task_type: str
    evidence_fingerprint: tuple
    members: tuple[Mapping[str, Any], ...]

    def to_response(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "task_type": self.task_type,
            "evidence_address": {
                "kind": self.evidence_fingerprint[0],
                "document_id": self.evidence_fingerprint[2],
                "drawing_id": self.evidence_fingerprint[3],
                "page_number": self.evidence_fingerprint[4],
                "analysis_run_id": self.evidence_fingerprint[5],
                "extractor_version": self.evidence_fingerprint[6],
                "source_pdf_sha256": self.evidence_fingerprint[7],
                "annotation_x": self.evidence_fingerprint[8],
                "annotation_y": self.evidence_fingerprint[9],
            },
            "member_count": len(self.members),
            "members": [dict(member) for member in self.members],
            "statement": (
                "Presentation grouping only. Every member keeps its own candidate "
                "identity, task id and decision; no answer is reused across members."
            ),
        }


@dataclasses.dataclass(frozen=True)
class EvidenceTaskPack:
    project_id: str
    inventory: SourceInventory
    candidates: tuple[CandidateEvidencePack, ...]
    task_groups: tuple[TaskGroup, ...]
    annotations_state: Mapping[str, Any]
    citations_state: Mapping[str, Any]
    conflicts: tuple[Mapping[str, Any], ...]
    counts: Mapping[str, Any]
    statements: tuple[str, ...]

    def to_response(self) -> dict[str, Any]:
        """The M1.40 inventory shape, with one `evidence` block per candidate."""
        base = self.inventory.to_response()
        by_lineage = _group_candidates(self.candidates)
        for section in ("documents", "unattributed"):
            for index, lineage in enumerate(base[section]):
                key = (
                    (lineage.get("document") or {}).get("document_id"),
                    (lineage.get("drawing") or {}).get("drawing_id"),
                )
                packs = {pack.package_id: pack for pack in by_lineage.get(key, ())}
                for candidate in lineage.get("candidates", []):
                    pack = packs.get(candidate.get("package_id"))
                    candidate["evidence"] = (
                        None if pack is None else pack.to_response()
                    )
        base["schema"] = SCHEMA
        base["source_inventory_schema"] = "steelspec-source-inventory-1"
        base["task_groups"] = [group.to_response() for group in self.task_groups]
        base["annotations_state"] = dict(self.annotations_state)
        base["citations_state"] = dict(self.citations_state)
        base["conflicts"] = [dict(conflict) for conflict in self.conflicts]
        base["counts"] = {**dict(base.get("counts") or {}), **dict(self.counts)}
        base["statements"] = list(base.get("statements") or ()) + list(self.statements)
        base["engineering_approval"] = False
        base["fabrication_ready"] = False
        return base


def _group_candidates(
    candidates: Sequence[CandidateEvidencePack],
) -> dict[tuple[Any, Any], list[CandidateEvidencePack]]:
    grouped: dict[tuple[Any, Any], list[CandidateEvidencePack]] = {}
    for pack in candidates:
        grouped.setdefault((pack.document_id, pack.drawing_id), []).append(pack)
    return grouped


# --------------------------------------------------------------------------------------
# Reading the two evidence stores — both optional to the pack, both reported as a
# state rather than silently missing.
# --------------------------------------------------------------------------------------
def _annotation_index(
    repo: Any, annotations: Any, project_id: str,
) -> tuple[dict[tuple[Any, int], list[Mapping[str, Any]]], dict[str, Any]]:
    try:
        rows = repo.pdf_annotation_occurrences_for_project(project_id)
    except Exception as error:  # noqa: BLE001 - a store this deployment cannot serve
        state = (
            ANNOTATIONS_STORE_UNAVAILABLE
            if _store_is_absent(error) else ANNOTATIONS_UNREADABLE
        )
        return {}, {
            "state": state,
            "detail": type(error).__name__,
            "occurrence_count": 0,
        }
    try:
        standing = annotations.authoritative_occurrences(rows)
    except Exception as error:  # noqa: BLE001 - a recorded reading the rule cannot read
        return {}, {
            "state": ANNOTATIONS_UNREADABLE,
            "detail": type(error).__name__,
            "occurrence_count": 0,
        }
    index: dict[tuple[Any, int], list[Mapping[str, Any]]] = {}
    for row in standing:
        drawing_id = row.get("drawing_id")
        page = row.get("page_number")
        if isinstance(page, bool) or not isinstance(page, int):
            continue
        index.setdefault((drawing_id, page), []).append(row)
    return index, {
        "state": ANNOTATIONS_LOADED if standing else ANNOTATIONS_NOT_RECORDED,
        "detail": None,
        "occurrence_count": len(standing),
    }


def _citation_state(
    repo: Any, project_id: str,
) -> tuple[tuple[Any, ...], dict[str, Any]]:
    try:
        revision = repo.latest_recorded_revision(project_id)
    except Exception as error:  # noqa: BLE001
        state = (
            CITATIONS_STORE_UNAVAILABLE
            if _store_is_absent(error) else CITATIONS_UNREADABLE
        )
        return (), {
            "state": state,
            "detail": type(error).__name__,
            "review_revision": None,
            "citation_count": 0,
        }
    if revision is None:
        return (), {
            "state": CITATIONS_NO_RECORDED_REVISION,
            "detail": None,
            "review_revision": None,
            "citation_count": 0,
        }
    try:
        citations = repo.load_review_citations(project_id, revision)
    except Exception as error:  # noqa: BLE001
        code = getattr(error, "code", None)
        if code == "SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS" \
                or "review instance" in str(error).lower():
            state = CITATIONS_INSTANCE_AMBIGUOUS
        elif _store_is_absent(error):
            state = CITATIONS_STORE_UNAVAILABLE
        else:
            state = CITATIONS_UNREADABLE
        return (), {
            "state": state,
            "detail": type(error).__name__,
            "review_revision": revision,
            "citation_count": 0,
        }
    return tuple(citations), {
        "state": CITATIONS_LOADED if citations else CITATIONS_NO_RECORDED_REVISION,
        "detail": None,
        "review_revision": revision,
        "citation_count": len(citations),
    }


# --------------------------------------------------------------------------------------
# Annotation items.
# --------------------------------------------------------------------------------------
def _occurrence_text(row: Mapping[str, Any]) -> str | None:
    evidence = row.get("evidence")
    if isinstance(evidence, Mapping):
        return _text(evidence.get("raw_text_run"))
    return None


def _occurrence_nearby(row: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    evidence = row.get("evidence")
    if not isinstance(evidence, Mapping):
        return ()
    nearby = evidence.get("nearby_text_runs")
    if not isinstance(nearby, (list, tuple)):
        return ()
    return tuple(
        {
            "text": item.get("text"),
            "x": item.get("x"),
            "y": item.get("y"),
            "distance_pt": item.get("distance_pt"),
        }
        for item in nearby
        if isinstance(item, Mapping)
    )


def _annotation_address(
    row: Mapping[str, Any], *, document_id: str | None,
) -> dict[str, Any]:
    return {
        "document_id": document_id,
        "drawing_id": row.get("drawing_id"),
        "page_number": row.get("page_number"),
        "analysis_run_id": row.get("analysis_run_id"),
        "extractor_version": row.get("extractor_version"),
        "source_pdf_sha256": row.get("source_pdf_sha256"),
        "annotation_x": _number(row.get("annotation_x")),
        "annotation_y": _number(row.get("annotation_y")),
        "text_op_index": (
            row.get("evidence", {}).get("text_op_index")
            if isinstance(row.get("evidence"), Mapping) else None
        ),
    }


def _annotation_item(
    row: Mapping[str, Any], *, document_id: str | None, source_bytes: str,
    match: str | None,
) -> EvidenceItem:
    return EvidenceItem(
        kind="SOURCE_TEXT",
        provenance=PROVENANCE_SOURCE_TEXT,
        address=_annotation_address(row, document_id=document_id),
        text=_occurrence_text(row),
        mark_candidate=row.get("mark_candidate"),
        mark_readable=row.get("mark_readable"),
        schedule_row_candidate=row.get("schedule_row_candidate"),
        tag_box_present=row.get("tag_box_present"),
        leader_present=row.get("leader_present"),
        nearby_text=_occurrence_nearby(row),
        match=match,
        source_bytes=source_bytes,
    )


def _source_bytes_state(
    row: Mapping[str, Any], document_sha: str | None,
) -> tuple[str, Mapping[str, Any] | None]:
    """Whether an occurrence's own bytes agree with the document's recorded bytes.

    Both absent/one absent is UNVERIFIED, never VERIFIED. Two different digests
    are a CONFLICT and the occurrence must not be cited.
    """
    occurrence_sha = _text(row.get("source_pdf_sha256"))
    if occurrence_sha is None or document_sha is None:
        return SOURCE_BYTES_UNVERIFIED, None
    if occurrence_sha == document_sha:
        return SOURCE_BYTES_VERIFIED, None
    return SOURCE_BYTES_MISMATCH, {
        "code": CONFLICT_ANNOTATION_SOURCE_BYTES_MISMATCH,
        "message": (
            "the annotation occurrence's recorded source bytes are not the document's "
            "recorded bytes; the occurrence is not cited."
        ),
        "address": _annotation_address(row, document_id=None),
        "occurrence_source_pdf_sha256": occurrence_sha,
        "document_content_sha256": document_sha,
    }


# --------------------------------------------------------------------------------------
# Field association — exact only.
# --------------------------------------------------------------------------------------
def _values_for(field: str, entry: Mapping[str, Any] | None,
                member_references: Sequence[str]) -> tuple[str, ...]:
    if field == "connected_member_marks":
        return tuple(_text(value) for value in member_references if _text(value))
    if entry is None:
        return ()
    ai_value = entry.get("ai_value")
    if isinstance(ai_value, str) and ai_value.strip():
        return (ai_value,)
    if isinstance(ai_value, (list, tuple)):
        return tuple(value for value in ai_value if isinstance(value, str) and value.strip())
    # Structured/numeric values are never matched against page text.
    return ()


def _annotation_matches(
    field: str, entry: Mapping[str, Any] | None,
    member_references: Sequence[str], occurrences: Sequence[Mapping[str, Any]],
    *, document_id: str | None, document_sha: str | None,
) -> tuple[list[EvidenceItem], list[Mapping[str, Any]]]:
    values = _values_for(field, entry, member_references)
    if not values:
        return [], []
    items: list[EvidenceItem] = []
    for row in occurrences:
        mark = row.get("mark_candidate")
        text = _occurrence_text(row)
        match = None
        if isinstance(mark, str) and mark in values:
            match = "EXACT_MARK"
        elif isinstance(text, str) and text in values:
            match = "EXACT_TEXT"
        if match is None:
            continue
        state, conflict = _source_bytes_state(row, document_sha)
        if conflict is not None:
            continue
        items.append(_annotation_item(
            row, document_id=document_id, source_bytes=state, match=match,
        ))
    return items, []


def _citation_items(
    citations: Sequence[Any], *, field: str, candidate_document_id: str | None,
    package_ambiguous: bool,
) -> tuple[list[EvidenceItem], list[Mapping[str, Any]]]:
    items: list[EvidenceItem] = []
    conflicts: list[Mapping[str, Any]] = []
    for citation in citations:
        if getattr(citation, "field_name", None) != field:
            continue
        if package_ambiguous:
            conflicts.append({
                "code": CONFLICT_CITATION_PACKAGE_AMBIGUOUS,
                "message": (
                    "the package id names more than one candidate in this inventory, so "
                    "the citation is attached to none of them."
                ),
            })
            continue
        cited_document = getattr(citation, "document_id", None)
        if cited_document is None:
            conflicts.append({
                "code": CONFLICT_CITATION_DOCUMENT_UNVERIFIED,
                "message": (
                    "the citation carries no document id; the document it cites cannot be "
                    "proved, so it is not attached."
                ),
                "review_package_id": getattr(citation, "review_package_id", None),
                "field_name": field,
            })
            continue
        if cited_document != candidate_document_id:
            conflicts.append({
                "code": CONFLICT_CITATION_DOCUMENT_MISMATCH,
                "message": (
                    "the citation names a different document from the candidate's; it is "
                    "not attached."
                ),
                "cited_document_id": cited_document,
                "candidate_document_id": candidate_document_id,
                "field_name": field,
            })
            continue
        items.append(EvidenceItem(
            kind="FIELD_CITATION",
            provenance=PROVENANCE_HUMAN_RECORDED,
            address={
                "document_id": cited_document,
                "drawing_id": getattr(citation, "drawing_id", None),
                "page_number": getattr(citation, "page_number", None),
                "analysis_run_id": getattr(citation, "analysis_run_id", None),
                "extractor_version": getattr(citation, "extractor_version", None),
                "annotation_x": getattr(citation, "annotation_x", None),
                "annotation_y": getattr(citation, "annotation_y", None),
            },
            citation_kind=getattr(citation, "citation_kind", None),
            ordinal=getattr(citation, "ordinal", None),
            anchor=getattr(citation, "anchor", None),
            source_bytes=SOURCE_BYTES_VERIFIED,
        ))
    return items, conflicts


def _ai_observations(
    field: str, entry: Mapping[str, Any] | None,
    *, document_id: str | None, drawing_id: str | None, page: int | None,
    run_id: str | None, plate_readings: Sequence[Mapping[str, Any]],
    bolt_readings: Sequence[Mapping[str, Any]], material: Any,
) -> list[EvidenceItem]:
    address = {
        "document_id": document_id,
        "drawing_id": drawing_id,
        "page_number": page,
        "analysis_run_id": run_id,
    }
    values: list[Any] = []
    if field == "plate" and plate_readings:
        values = [dict(reading) for reading in plate_readings]
    elif field == "holes" and bolt_readings:
        values = [dict(reading) for reading in bolt_readings]
    elif field == "material":
        values = [material if material is not None else (entry or {}).get("ai_value")]
    elif entry is not None and entry.get("ai_value") is not None:
        values = [entry.get("ai_value")]
    return [
        EvidenceItem(
            kind="AI_OBSERVATION",
            provenance=PROVENANCE_AI_INTERPRETATION,
            address=address,
            value=value,
        )
        for value in values if value is not None
    ]


def _field_evidence(
    entry: Mapping[str, Any] | None,
    *, field: str, candidate: Any, occurrences: Sequence[Mapping[str, Any]],
    citations: Sequence[Any], package_ambiguous: bool,
    task_ids: Sequence[str], document_sha: str | None,
) -> FieldEvidence:
    entry = entry or {}
    document_id = candidate.document_id
    direct, direct_conflicts = _annotation_matches(
        field, entry, candidate.member_references, occurrences,
        document_id=document_id, document_sha=document_sha,
    )
    cited, citation_conflicts = _citation_items(
        citations, field=field, candidate_document_id=document_id,
        package_ambiguous=package_ambiguous,
    )
    ai = _ai_observations(
        field, entry,
        document_id=document_id, drawing_id=candidate.drawing_id,
        page=candidate.page, run_id=candidate.analysis_run_id,
        plate_readings=candidate.plate_readings,
        bolt_readings=candidate.bolt_readings,
        material=candidate.material,
    )
    # Strongest first: a recorded human citation, then direct source text, then the
    # AI's own reading. The order is the EVIDENCE's nature, never a quality ranking.
    if cited:
        status = EVIDENCE_HUMAN_RECORDED_CITATION
    elif direct:
        status = EVIDENCE_DIRECT_SOURCE_TEXT
    elif ai:
        status = EVIDENCE_AI_INTERPRETATION_ONLY
    else:
        status = EVIDENCE_NO_EVIDENCE
    decision_required = (
        entry.get("category") in (CATEGORY_MISSING, CATEGORY_NEEDS_CONFIRMATION)
        or bool(entry.get("needs_supplementation"))
    )
    return FieldEvidence(
        field=field,
        category=entry.get("category"),
        provenance=entry.get("provenance"),
        ai_value=entry.get("ai_value"),
        current_value=entry.get("current_value"),
        note=entry.get("note"),
        decision_required=decision_required,
        evidence_status=status,
        evidence=tuple(cited) + tuple(direct) + tuple(ai),
        task_ids=tuple(task_ids),
        conflicts=tuple(direct_conflicts) + tuple(citation_conflicts),
    )


# --------------------------------------------------------------------------------------
# The pack.
# --------------------------------------------------------------------------------------
def _task_wire(task: Any) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "field_name": task.field_name,
        "answer_type": task.answer_type,
        "question": task.question,
        "current_ai_value": _json_value(task.current_ai_value),
        "allowed_choices": list(task.allowed_choices),
        "evidence_requirement": task.evidence_requirement,
        "blocker_codes": list(task.blocker_codes),
        "status": task.status,
        "assembly_reference": task.assembly_reference,
        # 7B5's OWN classification, reused rather than restated. It describes the
        # kind of work the task is; it is not an automation decision and grants nothing.
        # The classifier uses the value only to tell "an observation exists" from
        # "none does", so the task's own value is passed unchanged.
        "workload_category": classify_task(task.task_type, task.current_ai_value),
    }


def _tasks_for_lineage(lineage: Any, member_rows: Mapping | None) -> dict[str, tuple[Any, ...]]:
    if lineage.collection is None:
        return {}
    result = evaluate_project_for_automation(lineage.collection)
    package = build_exception_resolution_package(
        result, lineage.collection, member_rows=member_rows or {},
    )
    return {
        connection.review_package_id: tuple(connection.tasks)
        for connection in package.connection_tasks
    }


def _tasks_by_field(tasks: Sequence[Any]) -> dict[str, tuple[str, ...]]:
    mapping: dict[str, list[str]] = {}
    for task in tasks:
        field = task.field_name
        if field:
            mapping.setdefault(field, []).append(task.task_id)
        grouped = _GROUPED_ANSWER_FIELDS.get(task.answer_type)
        if grouped:
            for name in grouped:
                mapping.setdefault(name, []).append(task.task_id)
    return {field: tuple(ids) for field, ids in mapping.items()}


def _candidate_pack(
    candidate: Any, *, lineage: Any, occurrences: Sequence[Mapping[str, Any]],
    citations: Sequence[Any], package_ambiguous: bool, tasks: Sequence[Any],
    review_revision: int | None,
) -> CandidateEvidencePack:
    document_sha = (
        None if lineage.document is None else lineage.document.get("content_sha256")
    )
    # Every occurrence on the candidate's own page, after the byte check. A mismatch
    # is excluded from page evidence too, and recorded once at candidate level.
    page_items: list[EvidenceItem] = []
    conflicts: list[Mapping[str, Any]] = []
    for row in occurrences:
        state, conflict = _source_bytes_state(row, document_sha)
        if conflict is not None:
            conflicts.append(conflict)
            continue
        page_items.append(_annotation_item(
            row, document_id=candidate.document_id, source_bytes=state, match=None,
        ))

    # A citation whose package id repeats across lineages is attached to none.
    attached_citations = () if package_ambiguous else tuple(citations)
    if package_ambiguous and citations:
        conflicts.append({
            "code": CONFLICT_CITATION_PACKAGE_AMBIGUOUS,
            "message": (
                "package id repeats in more than one inventory lineage; citations for it "
                "are attached to no candidate."
            ),
            "package_id": candidate.package_id,
        })

    task_map = _tasks_by_field(tasks)
    entries = {entry.get("field"): entry for entry in candidate.fields}
    fields: list[FieldEvidence] = []
    seen: set[str] = set()
    for entry in candidate.fields:
        field = entry.get("field")
        if not isinstance(field, str) or field in seen:
            continue
        seen.add(field)
        fields.append(_field_evidence(
            entry, field=field, candidate=candidate, occurrences=occurrences,
            citations=attached_citations, package_ambiguous=False,
            task_ids=task_map.get(field, ()), document_sha=document_sha,
        ))
    # A recorded citation may name a field the report does not carry (for example a
    # field a reviewer added). It is shown as its own field, with no AI value.
    for citation in attached_citations:
        field = getattr(citation, "field_name", None)
        if not isinstance(field, str) or field in seen:
            continue
        seen.add(field)
        fields.append(_field_evidence(
            None, field=field, candidate=candidate, occurrences=occurrences,
            citations=attached_citations, package_ambiguous=False,
            task_ids=task_map.get(field, ()), document_sha=document_sha,
        ))

    return CandidateEvidencePack(
        document_id=candidate.document_id,
        drawing_id=candidate.drawing_id,
        package_id=candidate.package_id,
        page=candidate.page,
        source={
            "document": None if lineage.document is None else dict(lineage.document),
            "drawing": None if lineage.drawing is None else dict(lineage.drawing),
            "page": candidate.page,
            "drawing_number": candidate.drawing_number,
            "drawing_title": candidate.drawing_title,
            "revision": candidate.source_revision,
            "capture": {
                "analysis_run_id": candidate.analysis_run_id,
                "model": candidate.model,
                "captured_at": candidate.captured_at,
                "parse_failed": candidate.parse_failed,
            },
            "content_sha256": document_sha,
        },
        fields=tuple(fields),
        page_evidence=tuple(page_items),
        conflicts=tuple(conflicts),
        citations={
            "review_revision": review_revision,
            "attached": len(attached_citations),
            "package_id_ambiguous": package_ambiguous,
        },
        tasks=tuple(_task_wire(task) for task in tasks),
        tasks_by_field=task_map,
    )


def _task_groups(
    packs: Sequence[CandidateEvidencePack],
) -> tuple[TaskGroup, ...]:
    """Group by field + stated task type + ONE identical direct evidence address.

    A field appears in a group only when exactly the same single evidence address
    supports it on every member and each member's task set states the same task
    type for that field. No group spans a document or a drawing, by construction
    of the fingerprint. A field with no direct evidence never groups.
    """
    buckets: dict[tuple[str, str, tuple], list[tuple[CandidateEvidencePack, tuple[str, ...]]]] = {}
    for pack in packs:
        for field in pack.fields:
            direct = field.direct_evidence
            if not direct:
                continue
            fingerprints = {item.fingerprint() for item in direct}
            if len(fingerprints) != 1:
                continue
            task_id = next(iter(field.task_ids), None)
            if task_id is None:
                continue
            task = next((t for t in pack.tasks if t["task_id"] == task_id), None)
            if task is None:
                continue
            key = (field.field, task["task_type"], next(iter(fingerprints)))
            buckets.setdefault(key, []).append((pack, field.task_ids))

    groups: list[TaskGroup] = []
    for (field, task_type, fingerprint), members in buckets.items():
        if len(members) < 2:
            continue
        groups.append(TaskGroup(
            field=field,
            task_type=task_type,
            evidence_fingerprint=fingerprint,
            members=tuple(
                {
                    "document_id": pack.document_id,
                    "drawing_id": pack.drawing_id,
                    "package_id": pack.package_id,
                    "page": pack.page,
                    "task_ids": list(task_ids),
                }
                for pack, task_ids in members
            ),
        ))
    return tuple(groups)


def _counts(packs: Sequence[CandidateEvidencePack]) -> dict[str, Any]:
    fields = [field for pack in packs for field in pack.fields]
    tasks = [task for pack in packs for task in pack.tasks]
    return {
        "evidence_candidates": len(packs),
        "evidence_fields": len(fields),
        "task_workload_categories": {
            category: sum(
                1 for task in tasks if task.get("workload_category") == category
            )
            for category in CATEGORIES
        },
        "fields_with_direct_source_text": sum(
            1 for field in fields if field.evidence_status == EVIDENCE_DIRECT_SOURCE_TEXT
        ),
        "fields_with_human_recorded_citation": sum(
            1 for field in fields
            if field.evidence_status == EVIDENCE_HUMAN_RECORDED_CITATION
        ),
        "fields_with_ai_interpretation_only": sum(
            1 for field in fields
            if field.evidence_status == EVIDENCE_AI_INTERPRETATION_ONLY
        ),
        "fields_with_no_evidence": sum(
            1 for field in fields if field.evidence_status == EVIDENCE_NO_EVIDENCE
        ),
        "fields_requiring_decision": sum(
            1 for field in fields if field.decision_required
        ),
        "evidence_conflicts": sum(len(pack.conflicts) for pack in packs)
        + sum(len(field.conflicts) for field in fields),
        "candidates_with_page_evidence": sum(
            1 for pack in packs if pack.page_evidence
        ),
        "task_count": sum(len(pack.tasks) for pack in packs),
    }


def build_evidence_task_pack(
    project_id: str,
    *,
    inventory: SourceInventory | None = None,
    repository: Any | None = None,
    citation_store: Any | None = None,
    annotations: Any | None = None,
    capture_reader: Any | None = None,
) -> EvidenceTaskPack:
    """The project's evidence-cited reviewer task pack, read-only.

    `inventory` may be supplied by a caller that already read it (the same read); when
    omitted it is built here through the M1.40 builder. `repository`/`citation_store`/
    `annotations`/`capture_reader` are the seams a test replaces.

    `citation_store` defaults to J66's own repository module. It is deliberately a
    separate seam from `repository`: the citation reads live in the review store, and
    the general repository does not implement them.
    """
    repo = repository if repository is not None else _repository()
    annotation_reader = annotations if annotations is not None else _annotations()
    citation_reader = (
        citation_store if citation_store is not None else _citation_store_for(repo)
    )
    source_inventory = inventory if inventory is not None else build_source_inventory(
        project_id, repository=repo, captures=capture_reader,
    )

    annotation_index, annotation_state = _annotation_index(
        repo, annotation_reader, project_id,
    )
    citations, citation_state = _citation_state(citation_reader, project_id)

    lineages = tuple(source_inventory.documents) + tuple(source_inventory.unattributed)
    package_ids: dict[str, int] = {}
    for lineage in lineages:
        for candidate in lineage.candidates:
            package_ids[candidate.package_id] = package_ids.get(candidate.package_id, 0) + 1
    citations_by_package: dict[str, list[Any]] = {}
    for citation in citations:
        package_id = getattr(citation, "review_package_id", None)
        if isinstance(package_id, str):
            citations_by_package.setdefault(package_id, []).append(citation)

    packs: list[CandidateEvidencePack] = []
    for lineage in lineages:
        if not lineage.candidates:
            continue
        tasks_by_package = _tasks_for_lineage(lineage, source_inventory.member_rows)
        for candidate in lineage.candidates:
            occurrences = annotation_index.get(
                (candidate.drawing_id, candidate.page), (),
            )
            packs.append(_candidate_pack(
                candidate,
                lineage=lineage,
                occurrences=occurrences,
                citations=tuple(citations_by_package.get(candidate.package_id, ())),
                package_ambiguous=package_ids.get(candidate.package_id, 0) > 1,
                tasks=tasks_by_package.get(candidate.package_id, ()),
                review_revision=citation_state.get("review_revision"),
            ))

    groups = _task_groups(tuple(packs))
    return EvidenceTaskPack(
        project_id=project_id,
        inventory=source_inventory,
        candidates=tuple(packs),
        task_groups=groups,
        annotations_state=annotation_state,
        citations_state=citation_state,
        conflicts=tuple(
            conflict for pack in packs for conflict in pack.conflicts
        ),
        counts=_counts(tuple(packs)),
        statements=(
            EVIDENCE_TASK_PACK_SCOPE_STATEMENT,
            "A field with no evidence says NO_EVIDENCE. Page text is attached to a "
            "field only by an EXACT whole-run or exact mark match; nearby text is "
            "context, never field evidence.",
            "A task's field association is the task's own `field_name`. The one "
            "exception is the grouped members/position/attachments answer, whose "
            "declared payload carries exactly those three fields.",
            "Task grouping is presentation only, within one document and one drawing, "
            "and only over an identical full evidence address. Every member keeps its "
            "own task id and its own decision.",
            "Each task's `workload_category` is the existing 7B5 classification of the "
            "7AC task vocabulary. It describes the kind of work, makes no engineering "
            "decision and grants no automation.",
        ),
    )
