"""MILESTONE 7L-T — HUMAN-RECORDED FABRICATION MARK IDENTITY.

WHAT THIS IS
============
A mark captured more than once, under more than one spelling, is ONE fabrication mark or it is
not — and no rule in this product may decide that. `app.cad_engine.assembly_membership` matches a
mark EXACTLY, on purpose: a mark spelled differently is a different mark, so a case difference in
a capture makes one member arrive as two. This module is the record a HUMAN's answer needs, and
the projection that applies it.

WHERE IT SITS, AND WHY IT IS NOT A SECTION DECISION
===================================================
J63E1's `member_section_decisions` settles a member's SECTION — a VALUE of a mark that is already
identified. This settles WHICH MARK IT IS, which is the question that has to be answered first.
Folding one into the other would mean a member could be given a section before anyone agreed it
was that member, so the two are separate types with separate records. Nothing here touches a
section, a position, a hole datum or a plate joint.

WHAT IT IS NOT
==============
  * NOT an inference. It never folds case, never compares sections, never uses proximity, and
    never merges automatically. A collision is merged ONLY by a decision a human recorded.
  * NOT a rewrite. The captured spellings are kept VERBATIM on the record and on every projected
    row: the captures stay byte-for-byte as they were, and the decision is a separate record
    beside them.
  * NOT an approval of anything else. It settles identity, and it carries the existing 7V
    provenance vocabulary unchanged (`HUMAN_REVIEWED` for a value read from a document,
    `HUMAN_SUPPLEMENTED` for the reviewer's own determination). It sets no gate and decides no
    status; every downstream reader re-decides exactly as before.

THE ONE SAFETY PROPERTY. A canonical identity must BE one of the spellings that were captured.
A decision may not invent a mark, and it may not name a third spelling nobody recorded — an
identity is a choice among what the sources said, never a new string.
"""
from __future__ import annotations

import copy
import dataclasses
from collections.abc import Iterable, Mapping, Sequence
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
    DecisionEvidenceAddress,
)

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "DECISION_PROVENANCE",
    "MemberMarkIdentityDecision",
    "MarkIdentityProjection",
    "validate_identity_decision",
    "decisions_from_rows",
    "project_mark_identities",
]

#: The four kinds and the provenance mapping are the SHARED reviewed-record vocabulary
#: (imported above), so this record cannot drift from the others that answer the same
#: question about a different subject.


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class MemberMarkIdentityDecision:
    """One recorded answer, exactly as the database holds it.

    `candidate_marks` are the captured spellings VERBATIM, in the order they were recorded, with
    no case folding and no de-duplication by spelling alone. `canonical_mark` is the one identity
    the human approved and is set only for a resolved kind — where it must be one of the
    candidates. `reviewer` and `recorded_at` are server-controlled; this type neither reads nor
    invents them.
    """
    candidate_marks: tuple[str, ...]
    decision_kind: str
    rationale: str
    review_revision: int
    reviewer: str
    canonical_mark: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def resolved(self) -> bool:
        """True exactly when this decision names the identity the spellings resolve to."""
        return self.decision_kind in RESOLVED_KINDS and self.canonical_mark is not None

    @property
    def provenance(self) -> str | None:
        return DECISION_PROVENANCE.get(self.decision_kind)

    def covers(self, mark: str) -> bool:
        """Whether `mark`, as captured, is one of this decision's spellings."""
        return mark in self.candidate_marks

    @property
    def identity(self) -> str | None:
        return self.canonical_mark if self.resolved else None


def validate_identity_decision(
    *,
    decision_kind: Any,
    rationale: Any,
    candidate_marks: Any,
    canonical_mark: Any,
    evidence_document_id: Any,
    evidence_page: Any,
) -> None:
    """Refuse a decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE rules only — the same ones the table's CHECK constraints state — so a
    caller that skips the database still cannot plant a contradictory record. Whether the named
    document belongs to the project is a separate question answered by authorization.
    """
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r}).")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable.")

    if not isinstance(candidate_marks, (list, tuple)) or isinstance(candidate_marks, (str, bytes)):
        raise ValueError(
            f"candidate_marks must be a list of the captured spellings "
            f"(got {type(candidate_marks).__name__}).")
    spells = tuple(candidate_marks)
    for spelling in spells:
        if _text(spelling) is None:
            raise ValueError(f"every candidate mark must be a non-empty string (got {spelling!r}).")
    if len(set(spells)) < 2:
        raise ValueError(
            f"candidate_marks must hold at least two DISTINCT spellings (got {list(spells)}); "
            "an identity decision exists to settle which of several spellings is one mark, and "
            "one spelling is not a collision.")

    canonical = _text(canonical_mark)
    document = _text(evidence_document_id)
    if decision_kind in RESOLVED_KINDS:
        if canonical is None:
            raise ValueError(
                f"a {decision_kind} decision must name the identity the spellings resolve to "
                "(canonical_mark).")
        if canonical not in spells:
            # THE SAFETY PROPERTY: an identity is a choice among what the sources said. A
            # canonical spelling nobody captured would be a mark this module invented.
            raise ValueError(
                f"canonical_mark {canonical!r} is not one of the candidate spellings "
                f"{list(spells)}; an identity is one of the captured spellings, never a new one.")
    elif canonical is not None:
        raise ValueError(
            f"a {decision_kind} decision resolves no identity; canonical_mark must be absent "
            f"(got {canonical!r}).")

    if decision_kind == DECISION_RESOLVED_DOCUMENT:
        if document is None:
            raise ValueError(
                "a RESOLVED_DOCUMENT decision must name the source document it was read from.")
        if isinstance(evidence_page, bool) or not isinstance(evidence_page, int) \
                or evidence_page < 1:
            raise ValueError(
                f"a RESOLVED_DOCUMENT decision must name a positive page "
                f"(got evidence_page={evidence_page!r}).")
    else:
        if document is not None or evidence_page is not None:
            raise ValueError(
                f"a {decision_kind} decision carries no document reference; evidence_document_id "
                "and evidence_page must be absent.")


@dataclasses.dataclass(frozen=True)
class MarkIdentityProjection:
    """How the captured spellings resolve, and WHICH decision said so.

    `applied` is exactly the decisions that took effect, so a reader can state which identities a
    human supplied. A mark no decision covers resolves to ITSELF with no decision — the projection
    never invents an identity for a mark nobody decided about.
    """
    applied: tuple[MemberMarkIdentityDecision, ...]

    def identity_of(self, mark: str) -> tuple[str, MemberMarkIdentityDecision | None]:
        """`(identity, decision)` for one captured mark. Undecided marks are their own identity."""
        for decision in self.applied:
            if decision.covers(mark):
                return decision.identity or mark, decision
        return mark, None

    def source_evidence_of(self, mark: str) -> DecisionEvidenceAddress | None:
        """The governing decision's recorded evidence address for `mark`, or None.

        Built ONLY from the decision's own `evidence_document_id` / `evidence_page`. A partial
        or absent address stays absent: it is never completed from the mark, a section, a
        neighbouring page, or another decision. The address locates the DECISION that settled a
        spelling; it is NOT a globally unique part identity, and the same mark captured on
        several pages is deliberately not merged here.
        """
        _, decision = self.identity_of(mark)
        if decision is None:
            return None
        document = decision.evidence_document_id
        page = decision.evidence_page
        if not isinstance(document, str) or not document.strip():
            return None
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return None
        return DecisionEvidenceAddress(document_id=document, page=page)


def decisions_from_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[MemberMarkIdentityDecision, ...]:
    """The recorded rows as decision records, in the order given.

    A row missing a field the record requires is REFUSED rather than filled in — a stored row
    this module cannot describe is a fault to surface, not to paper over.
    """
    decisions: list[MemberMarkIdentityDecision] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"decision row {index} is {type(row).__name__} rather than a mapping.")
        spells = row.get("candidate_marks")
        if isinstance(spells, str) or not isinstance(spells, (list, tuple)):
            raise ValueError(
                f"decision row {index} does not carry `candidate_marks` as a list "
                f"(got {type(spells).__name__}).")
        decision = MemberMarkIdentityDecision(
            candidate_marks=tuple(spells),
            decision_kind=row.get("decision_kind"),
            rationale=row.get("rationale"),
            review_revision=row.get("review_revision"),
            reviewer=row.get("reviewer"),
            canonical_mark=row.get("canonical_mark"),
            evidence_document_id=row.get("evidence_document_id"),
            evidence_page=row.get("evidence_page"),
            decision_id=row.get("id"),
            recorded_at=row.get("recorded_at"),
        )
        validate_identity_decision(
            decision_kind=decision.decision_kind, rationale=decision.rationale,
            candidate_marks=list(decision.candidate_marks),
            canonical_mark=decision.canonical_mark,
            evidence_document_id=decision.evidence_document_id,
            evidence_page=decision.evidence_page,
        )
        decisions.append(decision)
    return tuple(decisions)


def project_mark_identities(
    decisions: Iterable[MemberMarkIdentityDecision],
) -> MarkIdentityProjection:
    """The projection of APPROVED decisions. An unresolved or rejected decision changes nothing.

    A LATER revision for the same spelling wins, so a decision can be revisited without editing
    the earlier record: the earliest revision is the record, the latest is the answer. Ordering is
    by `review_revision`, and ties keep the caller's order.
    """
    latest: dict[str, MemberMarkIdentityDecision] = {}
    for decision in sorted(decisions, key=lambda d: d.review_revision):
        if not decision.resolved:
            continue
        for spelling in decision.candidate_marks:
            latest[spelling] = decision

    applied: list[MemberMarkIdentityDecision] = []
    seen: set[int] = set()
    for decision in latest.values():
        if id(decision) not in seen:
            seen.add(id(decision))
            applied.append(decision)
    return MarkIdentityProjection(applied=tuple(applied))


def collapse_marks(rows: Sequence[Mapping[str, Any]], projection: MarkIdentityProjection,
                   *, key: str = "mark") -> tuple[Mapping[str, Any], ...]:
    """`rows` re-addressed by their APPROVED identity, with the captured spelling PRESERVED.

    Each returned row is a fresh mapping with `key` replaced by the identity and the captured
    spelling added under `captured_mark`. Rows are NOT merged here — merging is the composer's
    decision, because only the composer knows what its rows hold. Inputs are never mutated.
    """
    collapsed: list[Mapping[str, Any]] = []
    for row in rows:
        new_row = copy.deepcopy(dict(row))
        captured = row.get(key)
        identity, decision = projection.identity_of(captured)
        new_row["captured_mark"] = captured
        new_row[key] = identity
        new_row["identity_decision_kind"] = decision.decision_kind if decision else None
        collapsed.append(new_row)
    return tuple(collapsed)
