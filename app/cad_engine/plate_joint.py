"""J63J1 — HUMAN-RECORDED PLATE JOINT: how a plate is joined to its carrier, as a STATEMENT.

WHAT THIS IS
============
One immutable record of a human's decision about how ONE plate is joined to ONE carrier: the
reviewer's OWN WORDS for the joint/face and the datum the plate is measured from, an optional
offset, the evidence it was read from, and why. Nothing here performs I/O, reads a database,
imports CadQuery, builds geometry or places anything: it is the vocabulary and the rules.

THE FOUR KINDS — the existing J63E1 vocabulary, reused rather than reinvented
================================================================================
    RESOLVED_DOCUMENT  a reviewer read the joint from an AUTHORITATIVE DOCUMENT, which is named
    RESOLVED_HUMAN     a reviewer determined the joint themselves, with no document
    UNRESOLVED         no valid joint could be established. Records the condition; names no face,
                       no datum and no offset.
    REJECTED           a joint was refused. Records the refusal; names no face, no datum and no
                       offset.

WHAT THIS RECORD IS NOT — SAID PLAINLY
======================================
  * It is NOT a placement and NOT a licence to draw. A SAVED RESOLVED DECISION AUTHORISES
    NOTHING: this module exposes no coordinate, no geometry, no surface and no projection, so no
    caller can build from it. Recording a joint and placing a plate are different acts, and this
    is only the first.
  * It is NOT a face taxonomy. The face and the datum are the reviewer's own sentences
    (`joint_face_statement`, `datum_statement`); nothing here interprets them geometrically, and
    there is deliberately NO enumeration of faces — the project has never established a
    per-section local-frame convention, so "which face is TOP for a PFC?" has no answer here.
  * It is NOT an `END`/`START` surface reference. Those name a member's axial end caps; a side
    or web weld is neither, and neither value may be used to mean one.
  * It is NOT a carrier-length decision. This module never picks between two stated lengths: it
    accepts a length the CALLER states as resolved, and `carrier_length_authority()` returns
    None the moment the stated lengths disagree (sheet 008 states 4540 mm in its material list
    and 4541 mm in its elevation call-out — the record must not choose).
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable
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
    "MAX_DATUM_OFFSET_MM",
    "PlateJointDecision",
    "validate_joint_decision",
    "carrier_length_authority",
]

#: The four kinds and the provenance mapping are the SHARED reviewed-record vocabulary
#: (imported above); a fifth kind still needs the migration's CHECK constraint.

#: A documented bound only: an offset outside it is nonsense (a multiplies-missing or unit-mixup
#: value), so it is refused. It is this record's own sanity bound, NOT an engineering tolerance.
MAX_DATUM_OFFSET_MM = 1_000_000_000.0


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
class PlateJointDecision:
    """One recorded joint decision, exactly as the database would hold it.

    `joint_face_statement` and `datum_statement` are the REVIEWER'S OWN WORDS — never a taxonomy
    value and never a coordinate. `datum_offset_mm` is optional. `reviewer`, `review_revision` and
    `recorded_at` are server-controlled; this type neither reads nor invents them.
    """
    project_id: str
    plate_mark: str
    carrier_mark: str
    decision_kind: str
    rationale: str
    joint_face_statement: str | None = None
    datum_statement: str | None = None
    datum_offset_mm: float | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    reviewer: str | None = None
    review_revision: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def resolved(self) -> bool:
        """True exactly when this decision states a joint — which authorises NOTHING."""
        return self.decision_kind in RESOLVED_KINDS

    @property
    def provenance(self) -> str | None:
        return DECISION_PROVENANCE.get(self.decision_kind)


def validate_joint_decision(
    *,
    project_id: Any,
    plate_mark: Any,
    carrier_mark: Any,
    decision_kind: Any,
    rationale: Any,
    joint_face_statement: Any,
    datum_statement: Any,
    datum_offset_mm: Any,
    evidence_document_id: Any,
    evidence_page: Any,
    known_member_marks: Iterable[str] | None = None,
    carrier_length_mm: Any = None,
) -> None:
    """Refuse a joint decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE, MEMBERSHIP and CONTAINMENT rules. What the joint MEANS geometrically —
    which faces a section actually has, how a free-text statement becomes a transform — is a
    question this module does not answer and cannot: a resolved decision records a human's
    statement and authorises no geometry.

    `known_member_marks`, when supplied, is the project's own member list: a plate or a carrier
    that is NOT a member of the project is refused. `carrier_length_mm`, when supplied, is a
    length the CALLER states as RESOLVED; an offset is then bounded against it, and this module
    never derives or chooses a length itself.
    """
    if _text(project_id) is None:
        raise ValueError("project_id must be a non-empty string.")
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r}).")
    plate = _text(plate_mark)
    carrier = _text(carrier_mark)
    if plate is None:
        raise ValueError("plate_mark must be a non-empty string.")
    if carrier is None:
        raise ValueError("carrier_mark must be a non-empty string.")
    if plate == carrier:
        raise ValueError(f"a plate cannot be its own carrier (both are {plate!r}).")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable.")

    if known_member_marks is not None:
        known = set(known_member_marks)
        for role, mark in (("plate", plate), ("carrier", carrier)):
            if mark not in known:
                raise ValueError(
                    f"the {role} {mark!r} is not a member of this project; a decision may name "
                    "only the project's own members.")

    face = _text(joint_face_statement)
    datum = _text(datum_statement)
    offset = datum_offset_mm

    if decision_kind in RESOLVED_KINDS:
        if face is None:
            raise ValueError(
                f"a {decision_kind} decision must state the joint/face (joint_face_statement).")
        if datum is None:
            raise ValueError(
                f"a {decision_kind} decision must state the datum (datum_statement).")
        if offset is not None:
            number = _number(offset, "datum_offset_mm")
            if number < 0:
                raise ValueError(f"datum_offset_mm must not be negative (got {offset!r}).")
            if abs(number) > MAX_DATUM_OFFSET_MM:
                raise ValueError(
                    f"datum_offset_mm {number} is outside the documented bound of "
                    f"±{MAX_DATUM_OFFSET_MM:g} mm.")
            if carrier_length_mm is not None:
                length = _number(carrier_length_mm, "carrier_length_mm")
                if length <= 0:
                    raise ValueError(
                        f"a supplied carrier length must be positive (got {carrier_length_mm!r}).")
                if number > length:
                    raise ValueError(
                        f"datum_offset_mm {number} is longer than the carrier "
                        f"({length:g} mm); an offset beyond the carrier is refused.")
    else:
        stated = {"joint_face_statement": face, "datum_statement": datum,
                  "datum_offset_mm": offset}
        present = sorted(name for name, value in stated.items() if value is not None)
        if present:
            raise ValueError(
                f"a {decision_kind} decision supplies no joint; {present} must be absent.")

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
        if document is not None or evidence_page is not None:
            raise ValueError(
                f"a {decision_kind} decision carries no document reference; evidence_document_id "
                "and evidence_page must be absent.")


def carrier_length_authority(stated_lengths: Iterable[Any]) -> float | None:
    """The ONE length a set of stated lengths agrees on, or None when they disagree.

    A joint record must never pick between two stated lengths. Sheet 008 states 4540 mm in its
    material list and 4541 mm in its elevation call-out; this returns None for that pair, so the
    caller supplies no length and no offset is bounded against a length nobody authorised. A
    single stated value is returned as-is; nothing is averaged, rounded or preferred.
    """
    values: set[float] = set()
    for value in stated_lengths:
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            continue
        values.add(number)
    return next(iter(values)) if len(values) == 1 else None
