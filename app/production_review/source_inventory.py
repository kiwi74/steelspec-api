"""
M1.40 — THE PROJECT'S SOURCE INVENTORY: EVERY DOCUMENT, EVERY READING, EVERY
CONNECTION CANDIDATE, SIDE BY SIDE AND NEVER MERGED.

WHAT THIS IS
============
One read-only composition for a REAL structural drawing package, which is
normally SEVERAL source PDFs (a GA set, a FABs set, an ASSY set, …). The
existing review surfaces are deliberately per-document: `POST /open` will not
choose between a project's documents, and the J24A reconstruction refuses a
project whose readings belong to more than one document
(`RECONSTRUCTION_AMBIGUOUS_DOCUMENT`). That refusal is correct — choosing is a
human lifecycle decision — but it left a real package with NO single place that
states what the project actually holds.

This module is that place. For each source document it reports:

  * the document's own recorded identity (file name, role, revision, byte size,
    page count, content SHA-256, supersedes pointer) — read verbatim;
  * the extraction lineage the document's readings came from, and how that
    lineage was selected (the document's own recorded selection, or the only
    drawing there is; never a guess);
  * the pages that have a persisted authoritative reading, the pages whose AI
    response never parsed, and the pages not analysed;
  * every connection candidate the reading produced, in the review queue's own
    deterministic order, with its source page/sheet identity, the AI's own
    extracted references, the review report's own missing/confirmation fields
    and issues, and the reason the candidate is not ready;
  * the possible-duplicate pairs the existing summary already reports.

It also lists drawings that name NO document (a lineage written before J61, or
by the DXF path) under `unattributed`, because hiding them would make their
readings invisible; it never assigns them to a document.

WHAT IT REFUSES
===============
    SOURCE_INVENTORY_STORE_UNAVAILABLE    a table this read needs is absent
    SOURCE_INVENTORY_CAPTURE_UNREADABLE   a persisted reading is not readable

A document with more than one drawing and NO recorded selection is not
resolved: it is reported `LINEAGE_AMBIGUOUS` with the drawing ids it holds and
NO candidates. A document with no drawing is `NO_LINEAGE`; a drawing with no
captured reading is `NO_CAPTURES`. Every one of those is a stated state, not an
empty result.

WHAT IT NEVER DOES
==================
No write of any kind: no SQL insert/update/delete, no bucket, no table, no
migration, no AI call, no geometry, no drawing. It reads through repository
functions that already exist and hands their rows to the EXISTING 7Y intake and
7X summary unchanged. It never merges two documents' candidates, never asserts
that two candidates from different documents are the same connection, never
selects a governing document, and never promotes an AI reading to a reviewed
value. `fabrication_ready` and `engineering_approval` are hard `False`, because
nothing in this module can grant either.

WHY IT DOES NOT READ RECORDED DECISIONS
=======================================
This inventory states what the SOURCE READING contains before review. Applying
recorded human decisions would require the J22/J24A reconstruction, which is
per-document by design and refuses the multi-document case this inventory
exists for. Mixing the two would make a candidate look reviewed on one document
and raw on another with no way to tell which. The scope statement in every
response says so.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.project_connection_review import (
    REVIEW_STATE_READY_FOR_PIPELINE,
    STATE_BLOCKED,
    build_project_review_summary,
)
from app.cad_engine.project_extraction_intake import (
    intake_page_extractions,
    known_member_marks_from_validated_members,
)

__all__ = [
    "SCHEMA",
    "SOURCE_INVENTORY_SCOPE_STATEMENT",
    "SOURCE_INVENTORY_STORE_UNAVAILABLE",
    "SOURCE_INVENTORY_CAPTURE_UNREADABLE",
    "SOURCE_INVENTORY_REFUSALS",
    "LINEAGE_CAPTURES_PRESENT",
    "LINEAGE_NO_CAPTURES",
    "LINEAGE_NO_LINEAGE",
    "LINEAGE_AMBIGUOUS",
    "LINEAGE_INCONSISTENT",
    "SourceInventoryRefused",
    "CandidateInventory",
    "LineageInventory",
    "SourceInventory",
    "LineageSelection",
    "SELECTION_SELECTED",
    "SELECTION_ONLY",
    "select_document_lineage",
    "build_source_inventory",
]

SCHEMA = "steelspec-source-inventory-1"

SOURCE_INVENTORY_STORE_UNAVAILABLE = "SOURCE_INVENTORY_STORE_UNAVAILABLE"
SOURCE_INVENTORY_CAPTURE_UNREADABLE = "SOURCE_INVENTORY_CAPTURE_UNREADABLE"
SOURCE_INVENTORY_REFUSALS = (
    SOURCE_INVENTORY_STORE_UNAVAILABLE,
    SOURCE_INVENTORY_CAPTURE_UNREADABLE,
)

LINEAGE_CAPTURES_PRESENT = "CAPTURES_PRESENT"
LINEAGE_NO_CAPTURES = "NO_CAPTURES"
LINEAGE_NO_LINEAGE = "NO_LINEAGE"
LINEAGE_AMBIGUOUS = "LINEAGE_AMBIGUOUS"
LINEAGE_INCONSISTENT = "LINEAGE_INCONSISTENT"

SOURCE_INVENTORY_SCOPE_STATEMENT = (
    "This inventory is built only from each document's persisted page-extraction "
    "captures. Candidates are reported PER SOURCE DOCUMENT and are never merged or "
    "matched across documents; no document is treated as governing and no two "
    "candidates are asserted to be the same connection. A candidate is an AI reading "
    "awaiting human review, not a reviewed connection, an engineering approval or a "
    "fabrication instruction. Recorded human review decisions are not applied here."
)

_CANDIDATE_STATEMENT = (
    "The extracted values below are the AI reading, preserved; an absent value is "
    "reported absent and never defaulted. The candidate can only proceed through the "
    "existing per-document review workflow."
)


class SourceInventoryRefused(ValueError):
    """A named refusal. Carries the code and a caller-safe statement."""

    def __init__(self, code: str, statement: str) -> None:
        if code not in SOURCE_INVENTORY_REFUSALS:
            raise ValueError(f"unknown source-inventory refusal code {code!r}")
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


@dataclasses.dataclass(frozen=True)
class CandidateInventory:
    """One AI connection candidate, exactly as the existing review summary states it.

    Every field is copied from `CandidateReview` / `ConnectionReviewReport` (or the
    page capture's own identity fields). Nothing is derived beyond the blocked-reason
    lists, which are the report's own field and issue names.
    """

    package_id: str
    submission_index: int
    document_id: str | None
    drawing_id: str | None
    page: int | None
    drawing_number: str | None
    drawing_title: str | None
    source_revision: str | None
    detail_reference: str | None
    grid_reference: str | None
    member_references: tuple[str, ...]
    generic_connection_type: str | None
    confidence: int | None
    member_references_unchecked: bool
    state: str
    ready_for_pipeline: bool
    has_reviewable_content: bool
    missing_fields: tuple[str, ...]
    needs_confirmation: tuple[str, ...]
    needs_supplementation: tuple[str, ...]
    issues: tuple[Mapping[str, Any], ...]
    blocking_issues: tuple[Mapping[str, Any], ...]
    blocking_fields: tuple[str, ...]
    completeness_error: str | None
    source_gaps: tuple[str, ...]
    possible_duplicate_of: tuple[str, ...]
    #: The reading this candidate came from — the capture attempt's own identity. None
    #: when the caller supplied a candidate without its reading (never in production).
    analysis_run_id: str | None = None
    model: str | None = None
    captured_at: Any = None
    parse_failed: bool | None = None
    #: The review report's own per-field entries, verbatim (category, provenance,
    #: AI value, current value, note). This is the same report the review wire prints.
    fields: tuple[Mapping[str, Any], ...] = ()
    #: The AI's own child readings, preserved exactly as the schema reported them.
    bolt_readings: tuple[Mapping[str, Any], ...] = ()
    plate_readings: tuple[Mapping[str, Any], ...] = ()
    weld_readings: tuple[Mapping[str, Any], ...] = ()
    material: Any = None
    malformed_fields: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    unrecognised_fields: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def to_response(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "submission_index": self.submission_index,
            "source": {
                "document_id": self.document_id,
                "drawing_id": self.drawing_id,
                "page": self.page,
                "drawing_number": self.drawing_number,
                "drawing_title": self.drawing_title,
                "revision": self.source_revision,
                "detail_reference": self.detail_reference,
                "grid_reference": self.grid_reference,
                "capture": {
                    "analysis_run_id": self.analysis_run_id,
                    "model": self.model,
                    "captured_at": self.captured_at,
                    "parse_failed": self.parse_failed,
                },
            },
            "extracted": {
                "member_references": list(self.member_references),
                "member_references_unchecked": self.member_references_unchecked,
                "generic_connection_type": self.generic_connection_type,
                "confidence": self.confidence,
                "material": self.material,
                "bolt_readings": [dict(b) for b in self.bolt_readings],
                "plate_readings": [dict(p) for p in self.plate_readings],
                "weld_readings": [dict(w) for w in self.weld_readings],
                "malformed_fields": dict(self.malformed_fields),
                "unrecognised_fields": dict(self.unrecognised_fields),
                "source_gaps": list(self.source_gaps),
            },
            "review": {
                "state": self.state,
                "ready_for_pipeline": self.ready_for_pipeline,
                "has_reviewable_content": self.has_reviewable_content,
                "missing_fields": list(self.missing_fields),
                "needs_confirmation": list(self.needs_confirmation),
                "needs_supplementation": list(self.needs_supplementation),
                "issues": [dict(issue) for issue in self.issues],
                "blocking_issues": [dict(issue) for issue in self.blocking_issues],
                "blocking_fields": list(self.blocking_fields),
                "completeness_error": self.completeness_error,
                "possible_duplicate_of": list(self.possible_duplicate_of),
                "fields": [dict(field) for field in self.fields],
            },
            "fabrication": {
                "candidate_ready": False,
                "reason": _CANDIDATE_STATEMENT,
                "engineering_approval": False,
                "fabrication_ready": False,
            },
        }


@dataclasses.dataclass(frozen=True)
class LineageInventory:
    """One source document (or one unattributed drawing) and what its readings hold."""

    document_id: str | None
    document: Mapping[str, Any] | None
    drawing_set: Mapping[str, Any] | None
    drawing_id: str | None
    drawing: Mapping[str, Any] | None
    selected: bool
    state: str
    ambiguous_drawing_ids: tuple[str, ...]
    run_status: str | None
    pages_read: tuple[int, ...]
    parse_failed_pages: tuple[int, ...]
    pages_not_analysed: int | None
    candidates: tuple[CandidateInventory, ...]
    duplicate_pairs: tuple[Mapping[str, Any], ...]
    statement: str
    #: The 7X collection this lineage produced. INTERNAL — used by the M1.41 evidence
    #: layer to build the genuine 7AC task set; never serialised.
    collection: Any = None
    #: The 7Y intake (page-scope facts). INTERNAL; never serialised.
    intake: Any = None
    #: Each page reading's own capture identity. INTERNAL; the candidate source block
    #: carries the same facts for the page it came from.
    page_readings: tuple[Mapping[str, Any], ...] = ()

    def to_response(self) -> dict[str, Any]:
        return {
            "document": None if self.document is None else dict(self.document),
            "drawing_set": None if self.drawing_set is None else dict(self.drawing_set),
            "drawing": None if self.drawing is None else dict(self.drawing),
            "selected": self.selected,
            "state": self.state,
            "ambiguous_drawing_ids": list(self.ambiguous_drawing_ids),
            "run_status": self.run_status,
            "coverage": {
                "pages_read": list(self.pages_read),
                "parse_failed_pages": list(self.parse_failed_pages),
                "pages_not_analysed": self.pages_not_analysed,
            },
            "candidates": [c.to_response() for c in self.candidates],
            "possible_duplicates": [dict(pair) for pair in self.duplicate_pairs],
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class SourceInventory:
    project_id: str
    documents: tuple[LineageInventory, ...]
    unattributed: tuple[LineageInventory, ...]
    counts: Mapping[str, Any]
    statements: tuple[str, ...]
    #: The project's validated members keyed by mark (7AC's own member-choice shape).
    #: INTERNAL — read ONCE here so the evidence layer does not read it again; never
    #: serialised.
    member_rows: Mapping[str, Mapping[str, Any]] | None = None

    def to_response(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "project_id": self.project_id,
            "documents": [d.to_response() for d in self.documents],
            "unattributed": [d.to_response() for d in self.unattributed],
            "counts": dict(self.counts),
            "statements": list(self.statements),
            "engineering_approval": False,
            "fabrication_ready": False,
        }


# --------------------------------------------------------------------------------------
# The injectable seams. Imported on use, like every other production composition, so a
# module import never builds a Supabase client and a test can supply its own reader.
# --------------------------------------------------------------------------------------
def _repository():
    from app.engineering_data import repository

    return repository


def _capture_reader():
    from app.engineering_data import page_extraction_capture

    return page_extraction_capture


def _store_is_absent(error: BaseException) -> bool:
    """A table this read needs is not present in the deployment."""
    code = getattr(error, "code", None)
    if code == "PGRST205":
        return True
    text = str(error)
    return "PGRST205" in text or "Could not find the table" in text


def _value(row: Mapping[str, Any], name: str) -> Any:
    return row.get(name) if isinstance(row, Mapping) else None


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _page_number(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _document_wire(row: Mapping[str, Any]) -> dict[str, Any]:
    """The document's own recorded identity, without its storage path."""
    return {
        "document_id": _value(row, "id"),
        "file_name": _value(row, "file_name"),
        "source_format": _value(row, "source_format"),
        "byte_size": _value(row, "byte_size"),
        "page_count": _value(row, "page_count"),
        "content_sha256": _value(row, "content_sha256"),
        "role": _value(row, "role"),
        "revision_label": _value(row, "revision_label"),
        "supersedes_document_id": _value(row, "supersedes_document_id"),
    }


def _drawing_wire(row: Mapping[str, Any]) -> dict[str, Any]:
    """The drawing's own recorded identity, without its storage path."""
    return {
        "drawing_id": _value(row, "id"),
        "drawing_set_id": _value(row, "drawing_set_id"),
        "document_id": _value(row, "document_id"),
        "file_name": _value(row, "file_name"),
        "page_count": _value(row, "page_count"),
    }


def _drawing_set_wire(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(row, Mapping):
        return None
    return {
        "drawing_set_id": _value(row, "id"),
        "name": _value(row, "name"),
        "status": _value(row, "status"),
        "total_pages": _value(row, "total_pages"),
        "pages_analysed": _value(row, "pages_analysed"),
    }


def _page_identity(pages: Sequence[Any]) -> dict[int, tuple[Any, Any, Any]]:
    """Each page's OWN sheet identity, as the reading recorded it.

    A page that states none stays absent from this map; nothing is carried over from
    another page or from the drawing row.
    """
    identity: dict[int, tuple[Any, Any, Any]] = {}
    for page in pages:
        get = page.get if isinstance(page, Mapping) else lambda name, p=page: getattr(p, name, None)
        number = _page_number(get("page_number"))
        if number is None:
            continue
        identity[number] = (get("drawing_number"), get("drawing_title"), get("revision"))
    return identity


def _issue_wire(issue: Any) -> dict[str, Any]:
    return {
        "code": getattr(issue, "code", None),
        "field": getattr(issue, "field", None),
        "message": getattr(issue, "message", None),
    }


def _json_value(value: Any) -> Any:
    """A report value as plain JSON. Values are copied, never normalised or coerced.

    Tuples become lists (JSON has no tuple), mappings and sequences are copied
    recursively, and a timestamp is its own ISO form. Nothing is stringified to make
    an unrepresentable value fit: the report holds primitives, and a future value that
    is not one should fail loudly rather than become a second representation of itself.
    """
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_json_value(item) for item in sorted(value, key=repr)]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _reading_wire(row: Mapping[str, Any]) -> dict[str, Any]:
    """One authoritative capture row's own identity — never its payload."""
    captured = row.get("captured_at")
    return {
        "page_number": _page_number(row.get("page_number")),
        "analysis_run_id": row.get("analysis_run_id"),
        "model": row.get("model"),
        "captured_at": captured.isoformat() if hasattr(captured, "isoformat") else captured,
        "parse_failed": bool(row.get("parse_failed")),
    }


def _field_wire(entry: Any) -> dict[str, Any]:
    """One review-report field entry, verbatim. The report is the authority."""
    return {
        "field": getattr(entry, "field", None),
        "extraction_status": getattr(entry, "extraction_status", None),
        "ai_value": _json_value(getattr(entry, "ai_value", None)),
        "current_value": _json_value(getattr(entry, "current_value", None)),
        "provenance": getattr(entry, "provenance", None),
        "category": getattr(entry, "category", None),
        "needs_supplementation": bool(getattr(entry, "needs_supplementation", False)),
        "note": getattr(entry, "note", None),
    }


def _bolt_wire(bolt: Any) -> dict[str, Any]:
    return {
        "quantity": _json_value(getattr(bolt, "quantity", None)),
        "size": _json_value(getattr(bolt, "size", None)),
        "grade": _json_value(getattr(bolt, "grade", None)),
        "extra": _json_value(getattr(bolt, "extra", {})),
    }


def _plate_wire(plate: Any) -> dict[str, Any]:
    return {
        "type": _json_value(getattr(plate, "type", None)),
        "thickness_mm": _json_value(getattr(plate, "thickness_mm", None)),
        "width_mm": _json_value(getattr(plate, "width_mm", None)),
        "depth_mm": _json_value(getattr(plate, "depth_mm", None)),
        "extra": _json_value(getattr(plate, "extra", {})),
    }


def _weld_wire(weld: Any) -> dict[str, Any]:
    return {
        "type": _json_value(getattr(weld, "type", None)),
        "size_mm": _json_value(getattr(weld, "size_mm", None)),
        "extra": _json_value(getattr(weld, "extra", {})),
    }


def _candidate_inventory(
    row: Any,
    identity: Mapping[int, tuple[Any, Any, Any]],
    *,
    document_id: str | None,
    drawing_id: str | None,
    reading: Mapping[str, Any] | None = None,
    extraction: Any | None = None,
) -> CandidateInventory:
    report = row.report
    page = row.source_page
    drawing_number, drawing_title, revision = identity.get(page, (None, None, None))
    issues = tuple(_issue_wire(issue) for issue in report.issues)
    blocking = tuple(_issue_wire(issue) for issue in getattr(row, "blocking_issues", ()))
    reading = reading or {}
    return CandidateInventory(
        package_id=row.review_package_id,
        submission_index=row.submission_index,
        document_id=document_id,
        drawing_id=drawing_id,
        page=page,
        drawing_number=drawing_number,
        drawing_title=drawing_title,
        source_revision=revision,
        detail_reference=row.detail_reference,
        grid_reference=row.grid_reference,
        member_references=tuple(row.extracted_member_references),
        generic_connection_type=row.generic_connection_type,
        confidence=row.confidence,
        member_references_unchecked="member_references" in report.advisories,
        state=row.state,
        # The summary's own state is the ONE authority on readiness. 7V's subset is
        # exactly the candidates in this state; nothing here re-derives it.
        ready_for_pipeline=(row.state == REVIEW_STATE_READY_FOR_PIPELINE),
        has_reviewable_content=row.has_reviewable_content,
        missing_fields=tuple(report.missing),
        needs_confirmation=tuple(report.needs_confirmation),
        needs_supplementation=tuple(report.needs_supplementation),
        issues=issues,
        blocking_issues=blocking,
        blocking_fields=tuple(dict.fromkeys(
            issue["field"] for issue in blocking if issue.get("field")
        )),
        completeness_error=getattr(report.completeness, "error", None),
        source_gaps=tuple(row.source_gaps),
        possible_duplicate_of=tuple(row.possible_duplicate_of),
        analysis_run_id=reading.get("analysis_run_id"),
        model=reading.get("model"),
        captured_at=reading.get("captured_at"),
        parse_failed=reading.get("parse_failed"),
        fields=tuple(_field_wire(entry) for entry in report.entries),
        bolt_readings=tuple(
            _bolt_wire(b) for b in getattr(extraction, "bolts", ()) or ()
        ),
        plate_readings=tuple(
            _plate_wire(p) for p in getattr(extraction, "plates", ()) or ()
        ),
        weld_readings=tuple(
            _weld_wire(w) for w in getattr(extraction, "welds", ()) or ()
        ),
        material=_json_value(getattr(extraction, "material", None)),
        malformed_fields=_json_value(getattr(extraction, "malformed_fields", {}) or {}),
        unrecognised_fields=_json_value(
            getattr(extraction, "unrecognised_fields", {}) or {}
        ),
    )


def _duplicate_wire(pair: Any) -> dict[str, Any]:
    return {
        "first_package_id": pair.first_review_package_id,
        "second_package_id": pair.second_review_package_id,
        "signals": list(pair.signals),
    }


def _empty_lineage(
    *, document_row: Mapping[str, Any] | None, drawing_set_row: Mapping[str, Any] | None,
    drawing_row: Mapping[str, Any] | None, state: str, run_status: str | None,
    selected: bool = False, ambiguous: Sequence[str] = (),
    statement: str,
) -> LineageInventory:
    return LineageInventory(
        document_id=None if document_row is None else _value(document_row, "id"),
        document=None if document_row is None else _document_wire(document_row),
        drawing_set=_drawing_set_wire(drawing_set_row),
        drawing_id=None if drawing_row is None else _value(drawing_row, "id"),
        drawing=None if drawing_row is None else _drawing_wire(drawing_row),
        selected=selected,
        state=state,
        ambiguous_drawing_ids=tuple(ambiguous),
        run_status=run_status,
        pages_read=(),
        parse_failed_pages=(),
        pages_not_analysed=None,
        candidates=(),
        duplicate_pairs=(),
        statement=statement,
    )


def _lineage_with_drawing(
    *,
    document_row: Mapping[str, Any] | None,
    drawing_set_row: Mapping[str, Any] | None,
    drawing_row: Mapping[str, Any],
    selected: bool,
    run_status: str | None,
    repository: Any,
    captures: Any,
    known_marks: Sequence[str] | None,
    project_id: str,
) -> LineageInventory:
    drawing_id = _value(drawing_row, "id")
    rows = repository.page_extraction_captures_for_drawing(drawing_id)
    try:
        pages = captures.accumulated_page_mappings(rows)
        # The SAME standing rule, called once more on the same rows, gives each page's
        # own attempt identity (run, model, time). It is the capture reader's rule, not
        # a second selection: both calls return the row a page's reading came from.
        readings = {
            _page_number(_reading.get("page_number")): _reading_wire(_reading)
            for _reading in captures.authoritative_captures(rows)
            if _page_number(_reading.get("page_number")) is not None
        }
    except Exception as error:  # noqa: BLE001 - a recorded reading that cannot be read
        raise SourceInventoryRefused(
            SOURCE_INVENTORY_CAPTURE_UNREADABLE,
            f"the persisted readings of drawing {drawing_id!r} could not be read "
            f"({type(error).__name__}); no candidate is reported from a reading this "
            "inventory cannot state.",
        ) from error

    if not pages:
        return _empty_lineage(
            document_row=document_row, drawing_set_row=drawing_set_row,
            drawing_row=drawing_row, state=LINEAGE_NO_CAPTURES, run_status=run_status,
            selected=selected,
            statement=(
                "This drawing exists but has no persisted page-extraction capture, so "
                "it was never read into a candidate. That is not a page that was read "
                "and held nothing."
            ),
        )

    page_count = _positive_int(_value(drawing_row, "page_count"))
    if page_count is None and document_row is not None:
        page_count = _positive_int(_value(document_row, "page_count"))

    intake = intake_page_extractions(
        pages,
        project_id=project_id,
        source_drawing_id=drawing_id,
        known_member_marks=known_marks,
        drawing_set_page_count=page_count,
    )
    summary = build_project_review_summary(intake.collection)
    identity = _page_identity(pages)
    document_id = None if document_row is None else _value(document_row, "id")
    # Every summary row was built from one of this collection's candidates; the map is
    # the AI reading each candidate preserved, used only to display what the model said.
    extractions = {
        candidate.review_package_id: candidate.extraction
        for candidate in intake.collection.candidates
    }
    candidates = tuple(
        _candidate_inventory(
            row, identity, document_id=document_id, drawing_id=drawing_id,
            reading=readings.get(row.source_page),
            extraction=extractions.get(row.review_package_id),
        )
        for row in summary.rows
    )
    read_pages = tuple(
        sorted(
            number for number in (
                _page_number(page.get("page_number") if isinstance(page, Mapping)
                             else getattr(page, "page_number", None))
                for page in pages
            ) if number is not None
        )
    )
    return LineageInventory(
        document_id=None if document_row is None else _value(document_row, "id"),
        document=None if document_row is None else _document_wire(document_row),
        drawing_set=_drawing_set_wire(drawing_set_row),
        drawing_id=drawing_id,
        drawing=_drawing_wire(drawing_row),
        selected=selected,
        state=LINEAGE_CAPTURES_PRESENT,
        ambiguous_drawing_ids=(),
        run_status=run_status,
        pages_read=read_pages,
        parse_failed_pages=tuple(intake.parse_failed_pages),
        pages_not_analysed=intake.pages_not_analysed,
        candidates=candidates,
        duplicate_pairs=tuple(_duplicate_wire(pair) for pair in summary.duplicates),
        statement=(
            f"{len(candidates)} candidate(s) from this document's readings. They are "
            "this document's alone and are not compared with another document's."
        ),
        collection=intake.collection,
        intake=intake,
        page_readings=tuple(readings[page] for page in sorted(readings)),
    )


SELECTION_SELECTED = "SELECTED_DRAWING"
SELECTION_ONLY = "ONLY_DRAWING"


@dataclasses.dataclass(frozen=True)
class LineageSelection:
    """Which drawing is one document's review lineage, by the ONE M1.40 rule.

    `state` is the document-level state the inventory reports (`SELECTED_DRAWING`,
    `ONLY_DRAWING`, `LINEAGE_NO_LINEAGE`, `LINEAGE_AMBIGUOUS`,
    `LINEAGE_INCONSISTENT`). `drawing` is the chosen drawing only for the two
    usable states. Nothing here reads captures; selection is a property of the
    document/drawing rows and the recorded L19 selection.
    """

    state: str
    drawing: Mapping[str, Any] | None
    owned_drawing_ids: tuple[str, ...]
    ambiguous_drawing_ids: tuple[str, ...]


def select_document_lineage(
    document_row: Mapping[str, Any],
    drawings: Sequence[Mapping[str, Any]],
    selected_drawing_id: str | None,
) -> LineageSelection:
    """The document's lineage selection. Pure; no I/O; never guesses."""
    document_id = _value(document_row, "id")
    owned = [d for d in drawings if _value(d, "document_id") == document_id]
    owned_ids = tuple(_value(d, "id") for d in owned)

    if selected_drawing_id:
        chosen = next((d for d in owned if _value(d, "id") == selected_drawing_id), None)
        if chosen is None:
            return LineageSelection(
                state=LINEAGE_INCONSISTENT, drawing=None,
                owned_drawing_ids=owned_ids, ambiguous_drawing_ids=(),
            )
        return LineageSelection(
            state=SELECTION_SELECTED, drawing=chosen,
            owned_drawing_ids=owned_ids, ambiguous_drawing_ids=(),
        )

    if not owned:
        return LineageSelection(
            state=LINEAGE_NO_LINEAGE, drawing=None,
            owned_drawing_ids=(), ambiguous_drawing_ids=(),
        )

    if len(owned) > 1:
        return LineageSelection(
            state=LINEAGE_AMBIGUOUS, drawing=None,
            owned_drawing_ids=owned_ids, ambiguous_drawing_ids=owned_ids,
        )

    return LineageSelection(
        state=SELECTION_ONLY, drawing=owned[0],
        owned_drawing_ids=owned_ids, ambiguous_drawing_ids=(),
    )


def _lineage_for_document(
    document_row: Mapping[str, Any],
    *,
    drawings: Sequence[Mapping[str, Any]],
    set_by_id: Mapping[str, Mapping[str, Any]],
    selected_drawing_id: str | None,
    run_status: str | None,
    repository: Any,
    captures: Any,
    known_marks: Sequence[str] | None,
    project_id: str,
) -> LineageInventory:
    selection = select_document_lineage(document_row, drawings, selected_drawing_id)
    if selection.state == LINEAGE_INCONSISTENT:
        return _empty_lineage(
            document_row=document_row, drawing_set_row=None, drawing_row=None,
            state=LINEAGE_INCONSISTENT, run_status=run_status, selected=True,
            statement=(
                "The document records a selected drawing that is not one of its own "
                "drawings; nothing is reported from an inconsistent lineage."
            ),
        )
    if selection.state == LINEAGE_NO_LINEAGE:
        return _empty_lineage(
            document_row=document_row, drawing_set_row=None, drawing_row=None,
            state=LINEAGE_NO_LINEAGE, run_status=run_status,
            statement=(
                "This source document has no drawing recording a reading of it, so no "
                "candidate is reported. It has not been read into the review queue."
            ),
        )
    if selection.state == LINEAGE_AMBIGUOUS:
        return _empty_lineage(
            document_row=document_row, drawing_set_row=None, drawing_row=None,
            state=LINEAGE_AMBIGUOUS, run_status=run_status,
            ambiguous=selection.ambiguous_drawing_ids,
            statement=(
                "This document has more than one drawing and no recorded selection. Which "
                "reading is the document's review lineage is a human decision; the "
                "inventory does not choose one, so no candidate is reported."
            ),
        )
    chosen = selection.drawing
    return _lineage_with_drawing(
        document_row=document_row,
        drawing_set_row=set_by_id.get(_value(chosen, "drawing_set_id")),
        drawing_row=chosen, selected=(selection.state == SELECTION_SELECTED),
        run_status=run_status,
        repository=repository, captures=captures,
        known_marks=known_marks, project_id=project_id,
    )


def _counts(
    documents: Sequence[LineageInventory], unattributed: Sequence[LineageInventory],
) -> dict[str, Any]:
    lineages = list(documents) + list(unattributed)
    candidates = [c for lineage in lineages for c in lineage.candidates]
    return {
        "document_count": len(documents),
        "lineages_with_captures": sum(1 for l in lineages if l.state == LINEAGE_CAPTURES_PRESENT),
        "lineages_without_captures": sum(1 for l in lineages if l.state == LINEAGE_NO_CAPTURES),
        "documents_without_lineage": sum(1 for l in documents if l.state == LINEAGE_NO_LINEAGE),
        "ambiguous_documents": sum(1 for l in documents if l.state == LINEAGE_AMBIGUOUS),
        "inconsistent_documents": sum(1 for l in documents if l.state == LINEAGE_INCONSISTENT),
        "unattributed_lineage_count": len(unattributed),
        "total_candidates": len(candidates),
        "ready_for_pipeline": sum(1 for c in candidates if c.ready_for_pipeline),
        # `BLOCKED` is the review summary's OWN state, not a synonym for "not ready":
        # a candidate awaiting review is not evidence of a defect.
        "blocked": sum(1 for c in candidates if c.state == STATE_BLOCKED),
        "not_ready": sum(1 for c in candidates if not c.ready_for_pipeline),
        "missing_information": sum(1 for c in candidates if c.missing_fields),
        "needs_confirmation": sum(1 for c in candidates if c.needs_confirmation),
        "parse_failed_pages": sum(len(l.parse_failed_pages) for l in lineages),
        "pages_not_analysed": (
            None if any(l.pages_not_analysed is None for l in lineages
                        if l.state == LINEAGE_CAPTURES_PRESENT)
            else sum(l.pages_not_analysed or 0 for l in lineages)
        ),
        "possible_duplicate_pairs": sum(len(l.duplicate_pairs) for l in lineages),
        "candidates_with_unchecked_member_references": sum(
            1 for c in candidates if c.member_references_unchecked
        ),
    }


def build_source_inventory(
    project_id: str,
    *,
    repository: Any | None = None,
    captures: Any | None = None,
) -> SourceInventory:
    """The project's whole READ-ONLY source inventory.

    `repository` and `captures` are the two seams a test replaces. In production both
    default to the existing modules that own those reads. Selection of a document's
    lineage uses the document's own recorded selection (L19) first, then the only
    drawing it has; anything else is a stated refusal, never a choice.
    """
    repo = repository if repository is not None else _repository()
    capture_reader = captures if captures is not None else _capture_reader()

    try:
        documents = repo.project_documents_for_project(project_id)
        states = {
            row.get("document_id"): row.get("run_status")
            for row in repo.document_extraction_states(project_id)
        }
        set_by_id: dict[Any, Mapping[str, Any]] = {}
        drawings: list[Mapping[str, Any]] = []
        for drawing_set in repo.drawing_sets_for_project(project_id):
            set_by_id[drawing_set.get("id")] = drawing_set
            drawings.extend(repo.drawings_for_drawing_set(drawing_set.get("id")))
        members = repo.member_rows_for_project(project_id)
    except Exception as error:  # noqa: BLE001 - map a missing store to its named refusal
        if _store_is_absent(error):
            raise SourceInventoryRefused(
                SOURCE_INVENTORY_STORE_UNAVAILABLE,
                "a table this inventory reads is not present in this deployment, so the "
                "project's source documents and readings could not be stated.",
            ) from error
        raise

    known_marks = known_member_marks_from_validated_members(members)
    # 7AC's own member-choice shape: first row per mark wins, a row without a mark is
    # skipped. Built here once so the M1.41 evidence layer reuses this read instead of
    # reading the same table again.
    member_rows: dict[str, Mapping[str, Any]] = {}
    for member in members:
        if isinstance(member, Mapping) and member.get("mark"):
            member_rows.setdefault(member["mark"], member)

    document_inventories: list[LineageInventory] = []
    for document_row in documents:
        document_id = _value(document_row, "id")
        try:
            selected = (
                repo.selected_drawing_id_for_document(document_id)
                if document_id else None
            )
            document_inventories.append(_lineage_for_document(
                document_row,
                drawings=drawings,
                set_by_id=set_by_id,
                selected_drawing_id=selected,
                run_status=states.get(document_id),
                repository=repo,
                captures=capture_reader,
                known_marks=known_marks,
                project_id=project_id,
            ))
        except SourceInventoryRefused:
            raise
        except Exception as error:  # noqa: BLE001 - a selection read this deployment cannot serve
            if _store_is_absent(error):
                raise SourceInventoryRefused(
                    SOURCE_INVENTORY_STORE_UNAVAILABLE,
                    "the recorded review lineage of a source document is not present in "
                    "this deployment, so that document's inventory could not be stated.",
                ) from error
            raise

    document_ids = {_value(row, "id") for row in documents}
    # A drawing's readings are placed under its document only when that document is one
    # this project actually holds. A drawing that names none — or names an id this
    # project does not have — is listed here with its own drawing identity, never
    # assigned to a document and never hidden.
    try:
        unattributed = tuple(
            _lineage_with_drawing(
                document_row=None,
                drawing_set_row=set_by_id.get(_value(d, "drawing_set_id")),
                drawing_row=d,
                selected=False,
                run_status=None,
                repository=repo,
                captures=capture_reader,
                known_marks=known_marks,
                project_id=project_id,
            )
            for d in drawings if _value(d, "document_id") not in document_ids
        )
    except SourceInventoryRefused:
        raise
    except Exception as error:  # noqa: BLE001 - a store this deployment cannot serve
        if _store_is_absent(error):
            raise SourceInventoryRefused(
                SOURCE_INVENTORY_STORE_UNAVAILABLE,
                "a table this inventory reads is not present in this deployment, so the "
                "unattributed drawings' readings could not be stated.",
            ) from error
        raise

    return SourceInventory(
        project_id=project_id,
        documents=tuple(document_inventories),
        unattributed=unattributed,
        counts=_counts(document_inventories, unattributed),
        statements=(
            SOURCE_INVENTORY_SCOPE_STATEMENT,
            "A document with no captured reading, no drawing, an ambiguous lineage or an "
            "inconsistent selection is reported as that state and contributes no "
            "candidate; it is never treated as a document that was read and held nothing.",
            "Drawings that name no source document this project holds are listed under "
            "`unattributed` with their own drawing identity; they are never assigned to "
            "a document.",
        ),
        member_rows=member_rows,
    )
