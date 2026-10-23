"""J63G2 (Stage 3C) — THE PLATE-HOLE SOURCE EVIDENCE: what a specific drawing, page and plate
STATE about the holes, as a fact SEPARATE from any human decision.

WHAT THIS IS, AND WHY IT HAD TO EXIST
=====================================
A plate-hole datum DECISION (J63G2's `plate_hole_datum_decisions`) says which end a chain is
measured from and which of a source's competing dimensions governs. It is meaningless unless the
SOURCE it is about is a specific, known thing: this project's own document, this drawing and page,
this plate mark, this chain on this axis. Stage 3B established that nothing persisted that — the
only `PlateHoleDetail` in the codebase is the local demo's hard-coded constant, and no table held a
plate's dimension chain, its competing dimensions or its (unstated) datum end. This module is the
validated CONTRACT for that missing fact.

THREE DIFFERENT THINGS, KEPT APART
==================================
    SOURCE EVIDENCE   a transcription of what one drawing states (THIS record). It records the
                      chain, the competing dimensions and whether a datum end is STATED — it
                      never decides between them.
    A HUMAN DECISION  J63G2's own record: which end, which competing value governs, and why.
    ISSUE STATUS      the source's OWN title-block status (`issue_status`), recorded as a FACT.
                      `FOR_APPROVAL` is NOT an approved fabrication instruction, and this module
                      never treats it as one (`is_approved_instruction` is True only for APPROVED).

A record here therefore says NOTHING about a decision and NOTHING about approval it was not told;
it states, as faithfully as it can, what the drawing says — INCLUDING that the drawing says two
different things (the competing dimensions) and does not say which end the chain starts from.

WHAT IT DOES NOT DO. It reads no database, calls no model, builds no geometry and places no hole.
`project_id` and `document_id` are the EXISTING authoritative identities — a source document of the
project, reached through `project_documents` — and the binding below checks them; the plate mark is
a transcription from the drawing's own member row, and the binding refuses one the project does not
have. Nothing here is inferred from a file name, and a plate mark is never accepted as proof of
itself.

PL028 IS PRESERVED, NOT RESOLVED. The 30 | 125 chain, the 55 | 140 | 55 chain, the competing 30 mm
and 35 mm, the UNSTATED datum end and the `FOR_APPROVAL` status are all representable EXACTLY, with
the conflict intact. Nothing here selects a datum or invents a coordinate, and the demo constant is
not turned into a persisted record by this module.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.cad_engine.plate_hole_datum import CHAIN_AXES, DATUM_ENDS
from app.cad_engine.reviewed_core import StoreRead, revision_of

__all__ = [
    "ISSUE_FOR_APPROVAL",
    "ISSUE_FOR_CONSTRUCTION",
    "ISSUE_APPROVED",
    "ISSUE_UNKNOWN",
    "ISSUE_STATUSES",
    "SOURCE_BINDING_REASONS",
    "SOURCE_BINDING_PROJECT_MISMATCH",
    "SOURCE_BINDING_PLATE_MISMATCH",
    "SOURCE_BINDING_PLATE_UNKNOWN",
    "SOURCE_BINDING_AXIS_MISMATCH",
    "SOURCE_BINDING_DOCUMENT_MISMATCH",
    "SOURCE_BINDING_PAGE_MISMATCH",
    "SOURCE_EVIDENCE_STORE_UNAVAILABLE",
    "SOURCE_EVIDENCE_MISSING",
    "SOURCE_EVIDENCE_MALFORMED",
    "SOURCE_EVIDENCE_AMBIGUOUS",
    "SOURCE_EVIDENCE_PLATE_UNKNOWN",
    "SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED",
    "SOURCE_EVIDENCE_REASONS",
    "MAX_DIMENSION_MM",
    "PlateHoleSourceEvidence",
    "PlateHoleSourceEvidenceRead",
    "SourceEvidenceBinding",
    "validate_source_evidence",
    "validate_evidence",
    "source_binding_reasons",
    "bind_source_evidence",
    "is_approved_instruction",
]

#: The source's OWN title-block issue status, as a closed vocabulary. The Selby sheets carry at
#: least two ("For Approval" and "For Construction"); an unrecognised string fails here rather
#: than becoming a silent category, exactly as the project-document ROLE vocabulary does.
ISSUE_FOR_APPROVAL = "FOR_APPROVAL"
ISSUE_FOR_CONSTRUCTION = "FOR_CONSTRUCTION"
ISSUE_APPROVED = "APPROVED"
ISSUE_UNKNOWN = "UNKNOWN"
ISSUE_STATUSES = (ISSUE_FOR_APPROVAL, ISSUE_FOR_CONSTRUCTION, ISSUE_APPROVED, ISSUE_UNKNOWN)

SOURCE_BINDING_PROJECT_MISMATCH = "SOURCE_BINDING_PROJECT_MISMATCH"
SOURCE_BINDING_PLATE_MISMATCH = "SOURCE_BINDING_PLATE_MISMATCH"
SOURCE_BINDING_PLATE_UNKNOWN = "SOURCE_BINDING_PLATE_UNKNOWN"
SOURCE_BINDING_AXIS_MISMATCH = "SOURCE_BINDING_AXIS_MISMATCH"
SOURCE_BINDING_DOCUMENT_MISMATCH = "SOURCE_BINDING_DOCUMENT_MISMATCH"
SOURCE_BINDING_PAGE_MISMATCH = "SOURCE_BINDING_PAGE_MISMATCH"
SOURCE_BINDING_REASONS = (
    SOURCE_BINDING_PROJECT_MISMATCH,
    SOURCE_BINDING_PLATE_MISMATCH,
    SOURCE_BINDING_PLATE_UNKNOWN,
    SOURCE_BINDING_AXIS_MISMATCH,
    SOURCE_BINDING_DOCUMENT_MISMATCH,
    SOURCE_BINDING_PAGE_MISMATCH,
)

#: A documented bound only — a dimension outside it is nonsense (a missing multiply or a unit
#: mixup), so it is refused. This is this record's own sanity bound, NOT an engineering tolerance.
MAX_DIMENSION_MM = 1_000_000_000.0

_TOLERANCE_MM = 1e-6
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite, not NaN/infinite (got {value!r}).")
    return number


@dataclasses.dataclass(frozen=True)
class PlateHoleSourceEvidence:
    """One source's stated hole evidence for ONE plate, on ONE axis, from ONE drawing page.

    `chain_mm` is the ORDERED dimension chain the source prints, and `plate_dimension_mm` is the
    plate's own dimension along `chain_axis` — the chain closes on it. `competing_dimensions_mm`
    holds EVERY other dimension the source prints for the same offset (e.g. (30.0, 35.0)); they are
    RECORDED, never chosen between. `datum_end` is the end the source STATES, or None when it states
    none. `provenance` says how the values were captured or reviewed. `recorded_by`/`recorded_at`
    are server-controlled; this type neither reads nor invents them.
    """
    project_id: str
    plate_mark: str
    document_id: str
    page_number: int
    chain_axis: str
    plate_dimension_mm: float
    chain_mm: tuple[float, ...]
    provenance: str
    evidence_revision: int = 1
    issue_status: str = ISSUE_UNKNOWN
    competing_dimensions_mm: tuple[float, ...] = ()
    datum_end: str | None = None
    drawing_number: str | None = None
    revision_label: str | None = None
    content_sha256: str | None = None
    recorded_by: str | None = None
    evidence_id: str | None = None
    recorded_at: str | None = None

    @property
    def datum_is_stated(self) -> bool:
        """True exactly when the source itself states a datum end."""
        return self.datum_end in DATUM_ENDS

    @property
    def approved_instruction(self) -> bool:
        return self.issue_status == ISSUE_APPROVED


def _chain(value: Any, name: str) -> tuple[float, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"{name} must be a sequence of segment lengths (got {value!r}).")
    segments = tuple(_number(segment, f"{name} segment") for segment in value)
    if not segments:
        raise ValueError(f"{name} must hold at least one segment.")
    for segment in segments:
        if segment <= 0:
            raise ValueError(f"{name} segments must be positive (got {segment!r}).")
        if segment > MAX_DIMENSION_MM:
            raise ValueError(f"a {name} segment {segment} is outside the documented bound of "
                             f"{MAX_DIMENSION_MM:g} mm.")
    return segments


def validate_source_evidence(
    *,
    project_id: Any,
    plate_mark: Any,
    document_id: Any,
    page_number: Any,
    chain_axis: Any,
    plate_dimension_mm: Any,
    chain_mm: Any,
    provenance: Any,
    issue_status: Any,
    competing_dimensions_mm: Any,
    datum_end: Any,
    drawing_number: Any,
    revision_label: Any,
    content_sha256: Any,
    evidence_revision: Any = 1,
) -> None:
    """Refuse a source-evidence record that does not hold together. Raises ValueError, stating why.

    These are the SHAPE, IDENTITY and CONTAINMENT rules. Whether the document is the project's OWN
    is a separate question answered by the caller's authorization and the foreign key; whether the
    plate mark is one the project HAS is answered by the binding below. Nothing here decides a datum
    or reconciles the competing dimensions.
    """
    if _text(project_id) is None:
        raise ValueError("project_id must be a non-empty string.")
    if _text(plate_mark) is None:
        raise ValueError("plate_mark must be a non-empty string.")
    if _text(document_id) is None:
        raise ValueError(
            "document_id must be a non-empty string: a source-evidence record cites the project's "
            "own source document.")
    if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
        raise ValueError(f"page_number must be a positive whole number (got {page_number!r}).")
    if isinstance(evidence_revision, bool) or not isinstance(evidence_revision, int) \
            or evidence_revision < 1:
        raise ValueError(
            f"evidence_revision must be a positive whole number (got {evidence_revision!r}).")
    if chain_axis not in CHAIN_AXES:
        raise ValueError(f"chain_axis must be one of {list(CHAIN_AXES)} (got {chain_axis!r}).")
    dimension = _number(plate_dimension_mm, "plate_dimension_mm")
    if dimension <= 0:
        raise ValueError(f"plate_dimension_mm must be positive (got {plate_dimension_mm!r}).")
    if dimension > MAX_DIMENSION_MM:
        raise ValueError(f"plate_dimension_mm {dimension} is outside the documented bound of "
                         f"{MAX_DIMENSION_MM:g} mm.")

    segments = _chain(chain_mm, "chain_mm")
    if abs(sum(segments) - dimension) > _TOLERANCE_MM:
        raise ValueError(
            f"the chain {segments} does not close on the plate's own {dimension:g} mm {chain_axis} "
            f"dimension.")

    competing = tuple(_number(value, "competing_dimensions_mm value")
                      for value in (competing_dimensions_mm or ()))
    for value in competing:
        if value < 0:
            raise ValueError(f"a competing dimension must not be negative (got {value!r}).")
        if value > MAX_DIMENSION_MM:
            raise ValueError(f"a competing dimension {value} is outside the documented bound of "
                             f"{MAX_DIMENSION_MM:g} mm.")

    end = _text(datum_end)
    if end is not None and end not in DATUM_ENDS:
        raise ValueError(f"datum_end must be one of {list(DATUM_ENDS)} or absent (got {datum_end!r}).")

    if issue_status not in ISSUE_STATUSES:
        raise ValueError(f"issue_status must be one of {list(ISSUE_STATUSES)} (got {issue_status!r}).")
    if _text(provenance) is None:
        raise ValueError(
            "provenance must be a non-empty string; evidence that does not say how it was captured "
            "is not recordable.")
    if _text(content_sha256) is not None and not _SHA256.match(content_sha256):
        raise ValueError(f"content_sha256 must be a lower-case SHA-256 hex digest (got "
                         f"{content_sha256!r}).")


def source_binding_reasons(
    evidence: PlateHoleSourceEvidence,
    *,
    project_id: str,
    plate_mark: str,
    chain_axis: str,
    document_id: str | None = None,
    page_number: int | None = None,
    known_member_marks: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Why this evidence does NOT bind to the requested project/plate/drawing/page, or `()`.

    Fail-closed and total: every mismatch is named, and an evidence record that matches nothing
    still returns a reason. `known_member_marks`, when supplied, is the project's own member list —
    a plate mark the project does not have is refused (`SOURCE_BINDING_PLATE_UNKNOWN`) rather than
    accepted on the strength of the record's own claim.
    """
    reasons: list[str] = []
    if evidence.project_id != project_id:
        reasons.append(SOURCE_BINDING_PROJECT_MISMATCH)
    if evidence.plate_mark != plate_mark:
        reasons.append(SOURCE_BINDING_PLATE_MISMATCH)
    elif known_member_marks is not None and plate_mark not in {m for m in known_member_marks
                                                               if isinstance(m, str)}:
        reasons.append(SOURCE_BINDING_PLATE_UNKNOWN)
    if evidence.chain_axis != chain_axis:
        reasons.append(SOURCE_BINDING_AXIS_MISMATCH)
    if document_id is not None and evidence.document_id != document_id:
        reasons.append(SOURCE_BINDING_DOCUMENT_MISMATCH)
    if page_number is not None and evidence.page_number != page_number:
        reasons.append(SOURCE_BINDING_PAGE_MISMATCH)
    return tuple(reasons)


def is_approved_instruction(evidence: PlateHoleSourceEvidence) -> bool:
    """Whether this evidence is an APPROVED fabrication instruction — True ONLY for `APPROVED`.

    Deliberately conservative and total: `FOR_APPROVAL` and `FOR_CONSTRUCTION` are NOT approved by
    this rule, and nothing is inferred from the drawing beyond the status it STATES. A source that
    does not say it is approved is not treated as one.
    """
    return evidence.issue_status == ISSUE_APPROVED


# --------------------------------------------------------------------------------------
# The READ SERVICE: what a project-authorized read produced, and the ONE observation that governs
# at a source location. Pure — it reads no database; the repository supplies the rows.
# --------------------------------------------------------------------------------------
SOURCE_EVIDENCE_STORE_UNAVAILABLE = "SOURCE_EVIDENCE_STORE_UNAVAILABLE"
SOURCE_EVIDENCE_MISSING = "SOURCE_EVIDENCE_MISSING"
SOURCE_EVIDENCE_MALFORMED = "SOURCE_EVIDENCE_MALFORMED"
SOURCE_EVIDENCE_AMBIGUOUS = "SOURCE_EVIDENCE_AMBIGUOUS"
SOURCE_EVIDENCE_PLATE_UNKNOWN = "SOURCE_EVIDENCE_PLATE_UNKNOWN"
SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED = "SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED"
SOURCE_EVIDENCE_REASONS = (
    SOURCE_EVIDENCE_STORE_UNAVAILABLE, SOURCE_EVIDENCE_MISSING, SOURCE_EVIDENCE_MALFORMED,
    SOURCE_EVIDENCE_AMBIGUOUS, SOURCE_EVIDENCE_PLATE_UNKNOWN, SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,
)


@dataclasses.dataclass(frozen=True)
class PlateHoleSourceEvidenceRead(StoreRead):
    """What ONE read of the source-evidence store produced — the rows, AND whether it answered.

    A store that could NOT be read and a store with NO observations are DIFFERENT facts, and a
    reader that returned `()` for both would erase the difference at the boundary. `store_read=False`
    is the honest statement that the store did not answer, whichever way it failed.
    """
    evidence: tuple[Mapping[str, Any], ...]
    store_read: bool

    @classmethod
    def unavailable(cls) -> "PlateHoleSourceEvidenceRead":
        return cls(evidence=(), store_read=False)


@dataclasses.dataclass(frozen=True)
class SourceEvidenceBinding:
    """The ONE source observation that governs at a source location, or why none does.

    `evidence` is set and `reasons` empty exactly when a governing observation was found and read;
    otherwise `evidence` is None and `reasons` names the refusal.
    """
    evidence: PlateHoleSourceEvidence | None
    reasons: tuple[str, ...]

    @property
    def bound(self) -> bool:
        return self.evidence is not None and not self.reasons


def _evidence_from_row(row: Mapping[str, Any]) -> PlateHoleSourceEvidence | None:
    """The stored row as a record, or None when it cannot be read as one."""
    try:
        return PlateHoleSourceEvidence(
            project_id=row["project_id"], plate_mark=row["plate_mark"],
            document_id=row["document_id"], page_number=row["page_number"],
            chain_axis=row["chain_axis"], plate_dimension_mm=row["plate_dimension_mm"],
            chain_mm=row["chain_mm"], provenance=row["provenance"],
            evidence_revision=row.get("evidence_revision", 1),
            issue_status=row.get("issue_status", ISSUE_UNKNOWN),
            competing_dimensions_mm=row.get("competing_dimensions_mm") or (),
            datum_end=row.get("datum_end"), drawing_number=row.get("drawing_number"),
            revision_label=row.get("revision_label"), content_sha256=row.get("content_sha256"),
            recorded_by=row.get("recorded_by"), evidence_id=row.get("id"),
            recorded_at=row.get("recorded_at"))
    except (KeyError, TypeError):
        return None


def validate_evidence(evidence: PlateHoleSourceEvidence) -> None:
    """Apply the record's own rules to a constructed record. Raises ValueError, stating why."""
    validate_source_evidence(
        project_id=evidence.project_id, plate_mark=evidence.plate_mark,
        document_id=evidence.document_id, page_number=evidence.page_number,
        chain_axis=evidence.chain_axis, plate_dimension_mm=evidence.plate_dimension_mm,
        chain_mm=evidence.chain_mm, provenance=evidence.provenance,
        evidence_revision=evidence.evidence_revision, issue_status=evidence.issue_status,
        competing_dimensions_mm=evidence.competing_dimensions_mm, datum_end=evidence.datum_end,
        drawing_number=evidence.drawing_number, revision_label=evidence.revision_label,
        content_sha256=evidence.content_sha256)


def bind_source_evidence(
    read: PlateHoleSourceEvidenceRead, *,
    project_id: str, plate_mark: str, chain_axis: str,
    known_member_marks: Iterable[str] | None = None,
    known_document_ids: Iterable[str] | None = None,
    document_id: str | None = None, page_number: int | None = None,
) -> SourceEvidenceBinding:
    """The ONE source observation that governs for this project/plate/axis, or why none does.

    The caller has ALREADY authorized `project_id`; this checks the record's own identity and the
    project's own member list, and refuses — never guesses — when the store could not be read
    (UNAVAILABLE, distinct from empty), no observation matches (MISSING), a plate mark the project
    does not have is asked for (PLATE_UNKNOWN), a matching row cannot be read or does not hold
    together (MALFORMED), or two observations share the governing revision (AMBIGUOUS). The
    governing observation is the one at the HIGHEST `evidence_revision`; an earlier one never wins.
    A mark is never accepted as proof of itself: it must be one the project HAS.
    """
    if not read.store_read:
        return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_STORE_UNAVAILABLE,))
    if known_member_marks is not None and plate_mark not in {mark for mark in known_member_marks
                                                             if isinstance(mark, str)}:
        return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_PLATE_UNKNOWN,))

    matching: list[tuple[int, PlateHoleSourceEvidence]] = []
    for row in read.evidence:
        if not isinstance(row, Mapping):
            continue
        if (row.get("project_id") != project_id or row.get("plate_mark") != plate_mark
                or row.get("chain_axis") != chain_axis):
            continue
        if document_id is not None and row.get("document_id") != document_id:
            continue
        if page_number is not None and row.get("page_number") != page_number:
            continue
        revision = revision_of(row, "evidence_revision")
        evidence = _evidence_from_row(row)
        if revision is None or evidence is None:
            return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_MALFORMED,))
        try:
            validate_evidence(evidence)
        except ValueError:
            return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_MALFORMED,))
        matching.append((revision, evidence))

    if not matching:
        return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_MISSING,))
    highest = max(revision for revision, _ in matching)
    governing = [evidence for revision, evidence in matching if revision == highest]
    if len(governing) != 1:
        return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_AMBIGUOUS,))
    if known_document_ids is not None \
            and governing[0].document_id not in {d for d in known_document_ids
                                                 if isinstance(d, str)}:
        return SourceEvidenceBinding(None, (SOURCE_EVIDENCE_DOCUMENT_NOT_OWNED,))
    return SourceEvidenceBinding(governing[0], ())
