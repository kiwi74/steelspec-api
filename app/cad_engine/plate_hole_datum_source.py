"""J63G2 (Stage 3E) — BOUND SOURCE EVIDENCE → DATUM READINESS.

WHAT THIS IS
============
The smallest pure integration that answers the SAME question `plate_hole_datum_readiness` answers —
is this plate's hole datum decided enough that the ambiguity may be resolved? — but obtains the
SOURCE from a VALIDATED `SourceEvidenceBinding` (Stage 3D), never from an independently asserted
`source_mark` paired with an unrelated `PlateHoleDetail`. Stage 3B established that `source_mark` is
a caller's CLAIM, not proof of source identity; here the plate, the document, the page and the chain
axis come from the project's OWN persisted evidence, and the mark is checked against the project's
own member list and the cited document against the project's own documents.

NO `PlateHoleDetail` IS BUILT, AND WHY
======================================
A `PlateHoleDetail` requires the chain on BOTH axes, a hole count and a diameter. The source-evidence
record carries ONE axis's chain, its competing dimensions and the datum end the source states — which
is EXACTLY what the source checks need — and NOT the other axis's chain, a hole count or a diameter.
Converting would mean MANUFACTURING those fields, which the integration refuses to do (the record
states what it states). Instead the source checks receive the evidence's own facts directly, through
`hole_datum_readiness_from_source_facts`, whose decision-side rules are identical to readiness's.

WHAT IT IS NOT
==============
It places no hole, builds no geometry, draws nothing and calls no coordinate function. DATUM
READINESS IS NOT FABRICATION APPROVAL: the result carries the source's issue status, and a
`FOR_APPROVAL` source is never reported as an approved instruction (`fabrication_ready` is always
False). No mating member, welded face, weld extent, plate placement or carrier identity is resolved,
and the source's issue status is preserved verbatim — never inferred.
"""
from __future__ import annotations

import dataclasses

from app.cad_engine.plate_hole_datum import CHAIN_AXES
from app.cad_engine.plate_hole_datum_readiness import (
    HoleDatumReadiness,
    hole_datum_readiness_from_source_facts,
)
from app.cad_engine.plate_hole_source_evidence import (
    PlateHoleSourceEvidence,
    PlateHoleSourceEvidenceRead,
    SourceEvidenceBinding,
    bind_source_evidence,
    is_approved_instruction,
)

__all__ = ["DECISION_EVIDENCE_REVISION_LINKAGE", "BoundDatumReadiness", "bound_hole_datum_readiness"]

#: The DECISION ↔ SOURCE-EVIDENCE-REVISION relationship this integration can establish. A datum
#: decision cites a document and a page but NO source-evidence revision, and the evidence table has
#: no pointer to a decision, so the two are UNLINKED in the data model. `ready` therefore means "the
#: governing decision is consistent with the CURRENT governing source evidence" — NEVER "this
#: decision was recorded against that specific revision". The gap is stated, not guessed around.
DECISION_EVIDENCE_REVISION_LINKAGE = "UNLINKED"


@dataclasses.dataclass(frozen=True)
class BoundDatumReadiness:
    """A datum-readiness result whose SOURCE came from validated, project-owned evidence.

    `readiness` is the Stage 3A result — None when the evidence layer refused before readiness could
    run. `issues` names the evidence-layer refusals (a `SOURCE_EVIDENCE_*` code each); `evidence` is
    the governing observation when one was bound. `ready` is True ONLY when the evidence bound AND
    readiness succeeded. `fabrication_ready` is ALWAYS False: clearing a datum ambiguity is not
    approving a fabrication.
    """
    readiness: HoleDatumReadiness | None
    evidence: PlateHoleSourceEvidence | None
    issues: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return self.readiness is not None and self.readiness.ready

    @property
    def governing(self):
        return self.readiness.governing if self.readiness is not None else None

    @property
    def issue_status(self) -> str | None:
        """The source's OWN stated issue status, preserved verbatim — or None when none was bound."""
        return self.evidence.issue_status if self.evidence is not None else None

    @property
    def approved_instruction(self) -> bool:
        """True ONLY when a bound source's status is APPROVED. FOR_APPROVAL is never this."""
        return self.evidence is not None and is_approved_instruction(self.evidence)

    @property
    def fabrication_ready(self) -> bool:
        """Always False. Resolving a datum ambiguity is not approving a fabrication."""
        return False

    @property
    def blockers(self) -> tuple[str, ...]:
        """The evidence-layer issues, or the readiness blockers when readiness ran."""
        if self.readiness is not None:
            return self.readiness.blockers
        return self.issues

    @property
    def revision_linkage(self) -> str:
        """Always `UNLINKED`: the schema does not tie a decision to a source-evidence revision, so
        `ready` never claims the decision was recorded against the governing revision."""
        return DECISION_EVIDENCE_REVISION_LINKAGE


def bound_hole_datum_readiness(
    project_id: str,
    plate_mark: str,
    chain_axis: str,
    *,
    decision_read,
    evidence_read: PlateHoleSourceEvidenceRead,
    known_member_marks=None,
    known_document_ids=None,
) -> BoundDatumReadiness:
    """Whether this plate's hole datum may be resolved, from BOUND source evidence.

    `decision_read` is a `PlateHoleDatumDecisionRead` (the datum-decision store), `evidence_read` a
    `PlateHoleSourceEvidenceRead` (the source-evidence store). The evidence is bound FIRST — project,
    plate, axis, and the project's own member and document identities — and any refusal (an
    UNAVAILABLE store, a MISSING observation, a MALFORMED row, an AMBIGUOUS history, a plate the
    project does not have, a document it does not own) fails closed with NO readiness result. Only
    when a governing observation binds does readiness run, against the evidence's own facts, with the
    decision matched to the same project, plate and axis. Nothing here reads a database or a clock.
    """
    if not isinstance(plate_mark, str) or not plate_mark.strip():
        raise ValueError("plate_mark must be a non-empty str.")
    if chain_axis not in CHAIN_AXES:
        raise ValueError(f"chain_axis must be one of {list(CHAIN_AXES)} (got {chain_axis!r}).")

    binding: SourceEvidenceBinding = bind_source_evidence(
        evidence_read, project_id=project_id, plate_mark=plate_mark, chain_axis=chain_axis,
        known_member_marks=known_member_marks, known_document_ids=known_document_ids)
    if not binding.bound:
        return BoundDatumReadiness(None, None, binding.reasons)

    evidence = binding.evidence
    readiness = hole_datum_readiness_from_source_facts(
        plate_mark, chain_axis, decision_read, project_id=project_id, source_present=True,
        source_chain=tuple(evidence.chain_mm),
        source_competing=tuple(evidence.competing_dimensions_mm),
        source_datum_end=evidence.datum_end)
    return BoundDatumReadiness(readiness, evidence, ())
