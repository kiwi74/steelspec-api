"""J63G2 — HUMAN-RECORDED PLATE HOLE DATUM: the record and its rules.

WHAT THIS IS
============
One immutable record of a human's decision about WHERE a plate's hole chain is measured from,
and — when the source prints more than one dimension for the same offset — WHICH dimension
governs. Nothing here performs I/O, reads a database, imports CadQuery, builds geometry or
places anything: it is the vocabulary and the rules.

THE PROBLEM IT EXISTS FOR
=========================
Selby Square C1136 sheet 001, revision A, plate PL028 (`250X12FL`, cut length 155 mm, two Ø18
holes) states its hole chain `30 | 125` along the 155 mm dimension, a symmetric chain
`55 | 140 | 55` across the 250 mm flat width, and a separate `35 mm` dimension in VIEW A-A
whose reference the drawing does not establish. `app/cad_engine/plate_hole_detail.py` records
that EXACTLY as it stands — `datum_origin` unstated and `competing_dimensions_mm = (30, 35)` —
and refuses to place the holes. This is the record a human needs to answer it.

WHY A DATUM ALONE IS NOT ENOUGH
===============================
A datum decision must NOT be able to conceal the 30/35 mm conflict. A row that names only an end
(`START` or `END`) leaves the offset unresolved — the same chain still describes a pattern the
drawing does not fix. So EVERY resolved decision must also state, explicitly, how the reviewer
reads the `30` against the `35` (`dimension_interpretation`), and — where that reading says they
are the same offset — the `governing_offset_mm` the chain uses. A reviewer who knows the end but
NOT which dimension governs cannot record a resolved decision at all: the only honest record is
`UNRESOLVED`, and the plate stays blocked.

THE FOUR KINDS ARE J63E1's OWN — reused, never reinvented
========================================================
    RESOLVED_DOCUMENT  a reviewer read the datum and the interpretation from an AUTHORITATIVE
                       DOCUMENT, which is named (document + page). Provenance: HUMAN_REVIEWED.
    RESOLVED_HUMAN     a reviewer determined them themselves, with no document.
                       Provenance: HUMAN_SUPPLEMENTED. A HUMAN DECISION, displayed as one.
    UNRESOLVED         no valid datum could be established. Records the condition; names no end,
                       no interpretation and no offset.
    REJECTED           a datum was refused. Records the refusal; names none of them either.

WHAT THIS RECORD IS NOT — SAID PLAINLY
======================================
  * It is NOT a placement and NOT a licence to draw. A saved RESOLVED decision authorises
    NOTHING: this module exposes no coordinate, no geometry and no projection, so no caller can
    build from it. Recording a datum and placing a hole are different acts.
  * It is NOT an `END`/`START` member surface reference. Those name a member's axial end caps;
    here `datum_end` names the END OF THE HOLE CHAIN'S OWN AXIS, and `datum_end_statement` is
    the reviewer's own words for WHICH physical edge that is. Nothing infers the edge from the
    token.
  * It does NOT resolve anything itself. It states the SHAPE of a decision; whether a document
    belongs to the project, whether an offset sits inside a plate, and whether a chain closes on
    the plate's own dimension are separate questions answered by other authorities.
  * The SOURCE record — `PlateHoleDetail` — is left EXACTLY as it is. No reviewer identity and
    no review revision is ever written into it.

STAGE 1 SCOPE. This module is the record and its rules ONLY. There is no repository, no route,
no projection and no readiness gate: recording a decision here changes no gate outcome and no
drawing, and nothing reads this record yet.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from typing import Any

from app.cad_engine.reviewed_core import (
    DECISION_KINDS,
    DECISION_PROVENANCE,
    DECISION_REJECTED,
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    PROVENANCE_NONE,
    RESOLVED_KINDS,
    StoreRead,
)

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "DECISION_PROVENANCE",
    "PROVENANCE_NONE",
    "CHAIN_AXIS_LENGTH",
    "CHAIN_AXIS_WIDTH",
    "CHAIN_AXES",
    "DATUM_START",
    "DATUM_END",
    "DATUM_ENDS",
    "INTERPRETATION_SAME",
    "INTERPRETATION_DISTINCT",
    "DIMENSION_INTERPRETATIONS",
    "MAX_DATUM_OFFSET_MM",
    "MAX_CHAIN_SEGMENT_MM",
    "PlateHoleDatumDecision",
    "PlateHoleDatumDecisionRead",
    "validate_datum_decision",
]

#: The four kinds and the provenance mapping are the SHARED reviewed-record vocabulary
#: (imported above); a fifth kind still needs the migration's CHECK constraint.

#: Which of the plate's own two chains the decision addresses. The 30/35 mm question lives on the
#: LENGTH chain (the 155 mm dimension), and scoping the record to one axis means a datum on one
#: chain can never be read as authorising the other.
CHAIN_AXIS_LENGTH = "LENGTH"
CHAIN_AXIS_WIDTH = "WIDTH"
CHAIN_AXES = (CHAIN_AXIS_LENGTH, CHAIN_AXIS_WIDTH)

#: The two ends the chain's own axis may be measured from. This is NOT the member END/START
#: surface reference: it names an end of the hole chain, and `datum_end_statement` is what says
#: which physical edge that is.
DATUM_START = "START"
DATUM_END = "END"
DATUM_ENDS = (DATUM_START, DATUM_END)

#: How the reviewer reads the competing dimensions the source prints for one offset.
#:   SAME_DIMENSION      the competing value IS this offset, and one of them governs;
#:   DISTINCT_DIMENSION  the competing value is NOT this offset and does not bear on the chain.
INTERPRETATION_SAME = "SAME_DIMENSION"
INTERPRETATION_DISTINCT = "DISTINCT_DIMENSION"
DIMENSION_INTERPRETATIONS = (INTERPRETATION_SAME, INTERPRETATION_DISTINCT)

#: A documented bound only: an offset or a chain segment outside it is nonsense (a
#: multiplies-missing or unit-mixup value), so it is refused. These are this record's own sanity
#: bounds, NOT an engineering tolerance.
MAX_DATUM_OFFSET_MM = 1_000_000_000.0
MAX_CHAIN_SEGMENT_MM = 1_000_000_000.0

#: The closure tolerance, in millimetres. Deliberately the same as the source resolver's own, so
#: "closes" means one thing across the two modules.
_TOLERANCE_MM = 1e-6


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
class PlateHoleDatumDecision:
    """One recorded datum decision, exactly as the database would hold it.

    `datum_end_statement` and `dimension_interpretation` are what make a resolved decision
    resolved: an end token plus the reviewer's own words for the physical edge, plus the explicit
    reading of the competing dimensions. `reviewer`, `review_revision` and `recorded_at` are
    server-controlled; this type neither reads nor invents them.
    """
    project_id: str
    plate_mark: str
    chain_axis: str
    decision_kind: str
    rationale: str
    datum_end: str | None = None
    datum_end_statement: str | None = None
    dimension_interpretation: str | None = None
    governing_offset_mm: float | None = None
    governing_chain_mm: tuple[float, ...] | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    reviewer: str | None = None
    review_revision: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def resolved(self) -> bool:
        """True exactly when this decision states a datum — which authorises NOTHING."""
        return self.decision_kind in RESOLVED_KINDS

    @property
    def provenance(self) -> str | None:
        return DECISION_PROVENANCE.get(self.decision_kind)


@dataclasses.dataclass(frozen=True)
class PlateHoleDatumDecisionRead(StoreRead):
    """What ONE read of the decision store produced — the rows, AND whether it answered.

    This is the whole reason it is a type and not a bare sequence: a store that could NOT be read
    and a store with NO decisions are DIFFERENT facts, and a reader that returned `()` for both
    would erase the difference at the boundary. `store_read=False` is the honest statement that the
    store did not answer, whichever way it failed — an unapplied migration, or a read that failed.
    Nothing here reads or writes anything; the repository that produces this performs the I/O.
    """
    decisions: tuple[Mapping[str, Any], ...]
    store_read: bool

    @classmethod
    def unavailable(cls) -> "PlateHoleDatumDecisionRead":
        return cls(decisions=(), store_read=False)


def validate_datum_decision(
    *,
    project_id: Any,
    plate_mark: Any,
    chain_axis: Any,
    decision_kind: Any,
    rationale: Any,
    datum_end: Any,
    datum_end_statement: Any,
    dimension_interpretation: Any,
    governing_offset_mm: Any,
    governing_chain_mm: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    known_member_marks: Iterable[str] | None = None,
    plate_along_chain_mm: Any = None,
    competing_dimensions_mm: Iterable[Any] | None = None,
) -> None:
    """Refuse a datum decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE, MEMBERSHIP and CONTAINMENT rules — the same ones the table's CHECK
    constraints state, plus the cross-checks that need a value the row does not carry. Whether
    the named document exists and belongs to the project is a separate question answered by
    authorization and the foreign key.

    A RESOLVED decision is REFUSED unless it states, explicitly, the datum end, the physical edge
    it is (`datum_end_statement`), and how the competing dimensions are read
    (`dimension_interpretation`) — and, where that reading is `SAME_DIMENSION`, the offset the
    chain uses (`governing_offset_mm`). An end alone is never a resolved decision.

    `known_member_marks`, when supplied, is the project's own member list: a plate that is NOT a
    member of the project is refused. `competing_dimensions_mm`, when supplied, are the values
    the source prints for this offset: a `SAME_DIMENSION` decision's governing offset must be one
    of them, because a decision RESOLVES the conflict rather than inventing a third value.
    `plate_along_chain_mm`, when supplied, is the plate's own dimension along the chain axis: an
    optional governing chain is then required to close on it.
    """
    if _text(project_id) is None:
        raise ValueError("project_id must be a non-empty string.")
    if chain_axis not in CHAIN_AXES:
        raise ValueError(
            f"chain_axis must be one of {list(CHAIN_AXES)} (got {chain_axis!r}).")
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r}).")
    plate = _text(plate_mark)
    if plate is None:
        raise ValueError("plate_mark must be a non-empty string.")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable.")

    if known_member_marks is not None:
        try:
            known = {mark for mark in known_member_marks if isinstance(mark, str)}
        except TypeError as error:                 # not an iterable: a stated refusal, not a crash
            raise ValueError(
                "known_member_marks must be an iterable of member marks "
                f"(got {known_member_marks!r}).") from error
        if plate not in known:
            raise ValueError(
                f"the plate {plate!r} is not a member of this project; a datum decision may name "
                "only the project's own members.")

    end = _text(datum_end)
    statement = _text(datum_end_statement)
    interpretation = _text(dimension_interpretation)
    offset = governing_offset_mm
    chain = governing_chain_mm

    if decision_kind in RESOLVED_KINDS:
        if end is None or end not in DATUM_ENDS:
            raise ValueError(
                f"a {decision_kind} decision must name the datum end (datum_end), one of "
                f"{list(DATUM_ENDS)} (got {datum_end!r}).")
        if statement is None:
            raise ValueError(
                f"a {decision_kind} decision must state WHICH physical edge the datum is "
                "(datum_end_statement); an end token alone does not identify an edge.")
        if interpretation not in DIMENSION_INTERPRETATIONS:
            raise ValueError(
                f"a {decision_kind} decision must state how the competing dimensions are read "
                f"(dimension_interpretation), one of {list(DIMENSION_INTERPRETATIONS)} "
                f"(got {dimension_interpretation!r}); a datum end alone leaves the 30/35 mm "
                "conflict unresolved.")
        if interpretation == INTERPRETATION_SAME:
            if offset is None:
                raise ValueError(
                    "a SAME_DIMENSION decision must state the governing offset "
                    "(governing_offset_mm); which of the competing values the chain uses is "
                    "exactly the conflict being resolved.")
            number = _number(offset, "governing_offset_mm")
            if number < 0:
                raise ValueError(
                    f"governing_offset_mm must not be negative (got {offset!r}).")
            if number > MAX_DATUM_OFFSET_MM:
                raise ValueError(
                    f"governing_offset_mm {number} is outside the documented bound of "
                    f"{MAX_DATUM_OFFSET_MM:g} mm.")
            if competing_dimensions_mm is not None:
                try:
                    allowed = {
                        float(value) for value in competing_dimensions_mm
                        if isinstance(value, (int, float)) and not isinstance(value, bool)
                    }
                except TypeError as error:         # not an iterable: a stated refusal, not a crash
                    raise ValueError(
                        "competing_dimensions_mm must be an iterable of numbers "
                        f"(got {competing_dimensions_mm!r}).") from error
                if not any(abs(number - value) <= _TOLERANCE_MM for value in allowed):
                    raise ValueError(
                        f"governing_offset_mm {number} is not one of the dimensions the source "
                        f"prints for this offset ({sorted(allowed)}); a decision resolves the "
                        "conflict, it does not invent a third value.")
        else:  # DISTINCT_DIMENSION
            if offset is not None:
                raise ValueError(
                    "a DISTINCT_DIMENSION decision states that the competing dimension is not "
                    "this offset, so it carries no governing offset; governing_offset_mm must be "
                    "absent.")
    else:
        # PRESENCE IS TESTED ON THE RAW INPUT, NEVER ON A NORMALISED COPY. An unresolved or
        # rejected decision must state NONE of these fields, and the table requires the columns
        # to be NULL — so a whitespace-only or empty string is a value the caller supplied and
        # must be REFUSED here rather than normalised away into an absence the database would
        # still reject.
        stated = {
            "datum_end": datum_end, "datum_end_statement": datum_end_statement,
            "dimension_interpretation": dimension_interpretation,
            "governing_offset_mm": offset, "governing_chain_mm": chain,
        }
        present = sorted(name for name, value in stated.items() if value is not None)
        if present:
            raise ValueError(
                f"a {decision_kind} decision supplies no datum; {present} must be absent.")

    # The optional governing chain: a RESOLVED decision may state the chain it reconciled (the
    # drawing's own chain when the offset does not change, or the reviewer's reconciled chain
    # when it does). Its SHAPE is checked here always; its CLOSURE only when the plate's own
    # dimension is supplied, because that dimension is not a column of this record.
    if decision_kind in RESOLVED_KINDS and chain is not None:
        if isinstance(chain, (str, bytes)) or not isinstance(chain, (list, tuple)):
            raise ValueError(
                f"governing_chain_mm must be a sequence of segment lengths (got {chain!r}).")
        segments = [_number(segment, "governing_chain_mm segment") for segment in chain]
        if not segments:
            raise ValueError("governing_chain_mm must hold at least one segment.")
        for segment in segments:
            if segment <= 0:
                raise ValueError(
                    f"governing_chain_mm segments must be positive (got {segment!r}).")
            if segment > MAX_CHAIN_SEGMENT_MM:
                raise ValueError(
                    f"a governing_chain_mm segment {segment} is outside the documented bound of "
                    f"{MAX_CHAIN_SEGMENT_MM:g} mm.")
        if plate_along_chain_mm is not None:
            total = _number(plate_along_chain_mm, "plate_along_chain_mm")
            if total <= 0:
                raise ValueError(
                    f"a supplied plate dimension must be positive (got {plate_along_chain_mm!r}).")
            if abs(sum(segments) - total) > _TOLERANCE_MM:
                raise ValueError(
                    f"the governing chain {tuple(segments)} does not close on the plate's own "
                    f"{total:g} mm along the {chain_axis} axis.")

    document = _text(evidence_document_id)
    if decision_kind == DECISION_RESOLVED_DOCUMENT:
        if document is None:
            raise ValueError(
                "a RESOLVED_DOCUMENT decision must name the source document it was read from.")
        if isinstance(evidence_page, bool) or not isinstance(evidence_page, int) \
                or evidence_page < 1:
            raise ValueError(
                "a RESOLVED_DOCUMENT decision must name a positive page "
                f"(got evidence_page={evidence_page!r}).")
    else:
        if evidence_document_id is not None or evidence_page is not None:
            raise ValueError(
                f"a {decision_kind} decision carries no document reference; evidence_document_id "
                "and evidence_page must be absent.")
