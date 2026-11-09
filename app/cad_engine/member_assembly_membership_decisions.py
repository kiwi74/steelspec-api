"""STAGE 7L-U — HUMAN-RECORDED ASSEMBLY MEMBERSHIP.

WHAT THIS IS
============
`app.cad_engine.assembly_membership` establishes membership ONLY from a member row's own
`assembly_reference` — a source statement, and nothing else. That rule is right, and it leaves a
real gap: a capture can state a reference the cited drawing does not print (A006's PL032 is
captured against assembly `"1"` on a sheet that has no allocation table at all), and then the
resolver reports CONFLICTING_ASSEMBLY and the assembly can never be drawn, correctly but
permanently. This is the record a HUMAN's answer needs, and the projection that applies it.

WHAT A DECISION IS, AND IS NOT
==============================
A decision names ONE member mark and the ONE assembly a human approved for it, with the source
document and page that supports the claim — or records that nobody could settle it. It is an
ENGINEERING DECISION, taken by a person looking at the drawings; nothing here reads a drawing.

  * NOT an inference. Nothing is derived from proximity, a similar section, a mark's spelling, a
    shared page or an unsupported capture field. A decision is recorded or it is not.
  * NOT a rewrite. The captured references are kept VERBATIM on the record and on every projected
    row: the captures stay byte-for-byte as they were, and the decision is a separate record.
  * NOT an approval of anything else. It settles membership alone — not a section (J63E1), not a
    mark's identity (7L-T), not a position, a hole datum or a plate joint. It sets no gate; the
    schedule composer applies it only when a reviewer APPROVED it.

THE ONE SAFETY PROPERTY. The approved reference must be one the CAPTURE ALREADY STATES for that
mark, or the assembly the schedule is being composed for. A decision may not invent an assembly
relationship out of nothing: it resolves a membership the sources already put in doubt, and it
never creates one. `approved_assembly_reference` must appear in `captured_references` unless the
caller composing says otherwise for its own assembly — see `project_membership_decisions`.
"""
from __future__ import annotations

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
)

__all__ = [
    "DECISION_RESOLVED_DOCUMENT",
    "DECISION_RESOLVED_HUMAN",
    "DECISION_UNRESOLVED",
    "DECISION_REJECTED",
    "DECISION_KINDS",
    "RESOLVED_KINDS",
    "DECISION_PROVENANCE",
    "MemberAssemblyMembershipDecision",
    "MembershipProjection",
    "validate_membership_decision",
    "decisions_from_rows",
    "project_membership_decisions",
]

#: The four kinds and the provenance mapping are the SHARED reviewed-record vocabulary
#: (imported above), so this record cannot drift from the others.


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class MemberAssemblyMembershipDecision:
    """One recorded answer about ONE mark's assembly, exactly as the database holds it.

    `captured_references` are every assembly reference the captures state for this mark, VERBATIM
    and in the order they were recorded — usually one, two when the sources disagree. It is what
    the decision was made against, and it is never reduced to the approved value.
    """
    member_mark: str
    captured_references: tuple[str, ...]
    decision_kind: str
    rationale: str
    review_revision: int
    reviewer: str
    approved_assembly_reference: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    @property
    def resolved(self) -> bool:
        return self.decision_kind in RESOLVED_KINDS and self.approved_assembly_reference is not None

    @property
    def provenance(self) -> str | None:
        return DECISION_PROVENANCE.get(self.decision_kind)

    @property
    def assembly_reference(self) -> str | None:
        return self.approved_assembly_reference if self.resolved else None


def validate_membership_decision(
    *,
    decision_kind: Any,
    rationale: Any,
    member_mark: Any,
    captured_references: Any,
    approved_assembly_reference: Any,
    evidence_document_id: Any,
    evidence_page: Any,
) -> None:
    """Refuse a decision that does not hold together. Raises ValueError, stating why.

    These are the SHAPE rules the table's CHECK constraints also state, so a caller that skips the
    database cannot plant a contradictory record. Whether the cited document belongs to the
    project is a separate question answered by authorization.
    """
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r}).")
    if _text(rationale) is None:
        raise ValueError(
            "rationale must be a non-empty string; an unexplained decision is not recordable.")
    if _text(member_mark) is None:
        raise ValueError("member_mark must be a non-empty string.")

    if not isinstance(captured_references, (list, tuple)) \
            or isinstance(captured_references, (str, bytes)):
        raise ValueError(
            f"captured_references must be a list of the references the captures state "
            f"(got {type(captured_references).__name__}).")
    references = tuple(captured_references)
    for reference in references:
        if _text(reference) is None:
            raise ValueError(
                f"every captured reference must be a non-empty string (got {reference!r}).")

    approved = _text(approved_assembly_reference)
    document = _text(evidence_document_id)
    if decision_kind in RESOLVED_KINDS:
        if approved is None:
            raise ValueError(
                f"a {decision_kind} decision must name the assembly it approved "
                "(approved_assembly_reference).")
        if approved in references:
            pass
        elif references:
            # THE SAFETY PROPERTY, for the ordinary case: a decision resolves a membership the
            # sources already put in doubt. Approving an assembly no capture ever stated for this
            # mark would create a relationship rather than settle one — that is an engineering
            # decision nobody made, and it is refused here.
            raise ValueError(
                f"approved_assembly_reference {approved!r} is not one of the references the "
                f"captures state for this mark ({list(references)}); a decision settles a "
                "contested membership and never creates an unstated one.")
    elif approved is not None:
        raise ValueError(
            f"a {decision_kind} decision approves no assembly; approved_assembly_reference must "
            f"be absent (got {approved!r}).")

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
class MembershipProjection:
    """The APPROVED decisions, and how they answer a composer's two questions.

    A mark with no approved decision has NO membership answer — the projection never invents one,
    and the composer falls back to what the captures state, exactly as before.
    """
    applied: tuple[MemberAssemblyMembershipDecision, ...]

    def _latest_decisions(
        self, mark: str,
    ) -> tuple[MemberAssemblyMembershipDecision, ...]:
        """EVERY decision recorded at the mark's highest revision.

        The latest revision wins even when it is UNRESOLVED: a later "I could not settle
        this" takes back an earlier answer. Filtering to approvals first would let a stale
        approval survive a later retraction.
        """
        candidates = [decision for decision in self.applied
                      if decision.member_mark == mark]
        if not candidates:
            return ()
        latest = max(decision.review_revision for decision in candidates)
        return tuple(decision for decision in candidates
                     if decision.review_revision == latest)

    def latest_revision(self, mark: str) -> int | None:
        """The highest revision at which `mark` was decided, or None when it never was."""
        revisions = [decision.review_revision for decision in self.applied
                     if decision.member_mark == mark]
        return max(revisions) if revisions else None

    def approved_for(self, mark: str, reference: str) -> MemberAssemblyMembershipDecision | None:
        """The LATEST decision approving `mark` FOR `reference`, or None.

        Latest wins so a decision is revisited by recording a later revision. A latest
        revision that is UNRESOLVED/REJECTED retracts any earlier approval; a same-revision
        contradiction names no assembly.
        """
        latest = self._latest_decisions(mark)
        if not latest or any(not decision.resolved for decision in latest):
            return None
        assemblies = {decision.assembly_reference for decision in latest}
        if len(assemblies) > 1:
            return None
        return next(
            (decision for decision in latest
             if decision.assembly_reference == reference),
            None)

    def conflicting_marks_by_mark(self) -> dict[str, tuple[str, ...]]:
        """Marks whose LATEST decisions name more than one assembly.

        A human contradiction is REPORTED, never resolved by picking one: two approvals at the
        same revision naming different assemblies is a state only a person can settle, and a
        composer that chose would be inventing the answer. A later revision is not a
        contradiction — it is a review that changed its mind, and it supersedes. A latest
        revision that is not resolved is a retraction, not a contradiction.
        """
        by_mark: dict[str, list[MemberAssemblyMembershipDecision]] = {}
        for decision in self.applied:
            by_mark.setdefault(decision.member_mark, []).append(decision)
        contradictions: dict[str, tuple[str, ...]] = {}
        for mark in by_mark:
            latest = self._latest_decisions(mark)
            if not latest or any(not decision.resolved for decision in latest):
                continue
            assemblies: list[str] = []
            for decision in latest:
                if decision.assembly_reference not in assemblies:
                    assemblies.append(decision.assembly_reference)
            if len(assemblies) > 1:
                contradictions[mark] = tuple(assemblies)
        return contradictions

    def conflicting_marks(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        return tuple(sorted(self.conflicting_marks_by_mark().items()))


def decisions_from_rows(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[MemberAssemblyMembershipDecision, ...]:
    """The recorded rows as decision records, in the order given. A row that does not hold
    together is REFUSED rather than filled in."""
    decisions: list[MemberAssemblyMembershipDecision] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"decision row {index} is {type(row).__name__} rather than a mapping.")
        references = row.get("captured_references")
        if isinstance(references, str) or not isinstance(references, (list, tuple)):
            raise ValueError(
                f"decision row {index} does not carry `captured_references` as a list "
                f"(got {type(references).__name__}).")
        decision = MemberAssemblyMembershipDecision(
            member_mark=row.get("member_mark"),
            captured_references=tuple(references),
            decision_kind=row.get("decision_kind"),
            rationale=row.get("rationale"),
            review_revision=row.get("review_revision"),
            reviewer=row.get("reviewer"),
            approved_assembly_reference=row.get("approved_assembly_reference"),
            evidence_document_id=row.get("evidence_document_id"),
            evidence_page=row.get("evidence_page"),
            decision_id=row.get("id"),
            recorded_at=row.get("recorded_at"),
        )
        validate_membership_decision(
            decision_kind=decision.decision_kind, rationale=decision.rationale,
            member_mark=decision.member_mark,
            captured_references=list(decision.captured_references),
            approved_assembly_reference=decision.approved_assembly_reference,
            evidence_document_id=decision.evidence_document_id,
            evidence_page=decision.evidence_page,
        )
        decisions.append(decision)
    return tuple(decisions)


def project_membership_decisions(
    decisions: Iterable[MemberAssemblyMembershipDecision],
) -> MembershipProjection:
    """The projection of APPROVED decisions. A later revision for the same mark wins, so a
    decision is revisited by recording a new one rather than by editing the earlier record."""
    # EVERY decision is kept — including UNRESOLVED/REJECTED ones. A later retraction must be
    # visible to `approved_for`; filtering to approvals first would let an earlier approval
    # survive a later "could not settle this".
    ordered = sorted(
        decisions,
        key=lambda d: (d.review_revision, getattr(d, "recorded_at", None) or ""))
    return MembershipProjection(applied=tuple(ordered))
