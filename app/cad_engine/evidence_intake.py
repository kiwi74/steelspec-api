"""STAGE 51K6 — THE EVIDENCE-INTAKE CONTRACT FOR A006'S MISSING EVIDENCE.

WHAT THIS IS
============
ONE contract, two kinds of evidence, so Blair's evidence can enter the product
through the workflows that already exist instead of an ad hoc development cycle:

  * SECTION PROPERTIES — an authoritative section-property record for a roller
    section (currently `230X75PFC` from 055X). It is validated by
    `app.engineering_data.section_property_intake` and, when accepted, becomes a
    row the EXISTING `CatalogueMatcher` / CAD path resolves.

  * WELDED JOINT — a genuine reviewed welded-joint definition plus the
    attachment/location evidence that places it. Its shape is validated by the
    EXISTING `ANSWER_WELDED_JOINT_VALUE` contract
    (`validate_reviewed_welded_joint`); topology and geometry remain the existing
    welded dispatcher's and evidence validators' decisions.

The contract states, for each kind:

  * which fields are mandatory;
  * what provenance must accompany each value;
  * which checks are automated;
  * which decisions need a GENUINE engineering reviewer;
  * where an accepted record flows;
  * how rejected / incomplete / superseded records are recorded without
    overwriting valid evidence.

WHAT IT WILL NOT DO
===================
  * It never infers a missing property, weld, placement or attachment fact.
  * It never treats a technically complete welded record as APPROVED. Approval is
    a reviewer's decision, carried separately, and its absence is
    `REVIEWER_REQUIRED`, not acceptance.
  * It never routes an unsupported topology (for example A006's five-member
    welded sub-connection) around the existing dispatcher. A topology the
    implementation does not support stays BLOCKED.
  * It records synthetic test fixtures as synthetic. A fixture can never be
    presented as a real engineering decision.

THE LEDGER
==========
`EvidenceIntakeLedger` is an append-only in-process record of intake decisions.
It holds no I/O: a caller that wants durable storage writes the decisions through
its own store. A later accepted record SUPERSEDES an earlier one by pointer; the
earlier record is never rewritten, deleted or hidden from history, and the
accepted-value accessors return only the LATEST accepted record per subject.

A rejected or incomplete record leaves every accepted value exactly as it was.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.exception_resolution import (
    WELDED_JOINT_REQUIRED_FIELDS,
    validate_reviewed_welded_joint,
)
from app.engineering_data.section_property_intake import (
    SECTION_INTAKE_STATUS_ACCEPTED,
    SECTION_INTAKE_STATUS_INCOMPLETE,
    SECTION_INTAKE_STATUS_REJECTED,
    SECTION_INTAKE_STATUS_REVIEWER_REQUIRED,
    SectionPropertyAdmission,
    admit_section_properties,
    merge_section_rows,
)

__all__ = [
    "KIND_SECTION_PROPERTIES",
    "KIND_WELDED_JOINT",
    "INTAKE_STATUS_ACCEPTED",
    "INTAKE_STATUS_INCOMPLETE",
    "INTAKE_STATUS_REJECTED",
    "INTAKE_STATUS_REVIEWER_REQUIRED",
    "INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY",
    "INTAKE_STATUSES",
    "WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS",
    "WELDED_REVIEW_DECISIONS",
    "SUPPORTED_WELDED_TOPOLOGIES",
    "WeldedReviewDecision",
    "IntakeRecord",
    "EvidenceIntakeLedger",
    "admit_welded_joint",
    "catalogue_matcher_with_accepted_sections",
    "EvidenceIntakeRefused",
    "INTAKE_SCOPE_STATEMENT",
]

KIND_SECTION_PROPERTIES = "SECTION_PROPERTIES"
KIND_WELDED_JOINT = "WELDED_JOINT"

INTAKE_STATUS_ACCEPTED = "ACCEPTED"
INTAKE_STATUS_INCOMPLETE = "INCOMPLETE"
INTAKE_STATUS_REJECTED = "REJECTED"
INTAKE_STATUS_REVIEWER_REQUIRED = "REVIEWER_REQUIRED"
INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY = "BLOCKED_UNSUPPORTED_TOPOLOGY"
INTAKE_STATUSES = (
    INTAKE_STATUS_ACCEPTED,
    INTAKE_STATUS_INCOMPLETE,
    INTAKE_STATUS_REJECTED,
    INTAKE_STATUS_REVIEWER_REQUIRED,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
)

#: The facts a welded joint needs BESIDES its reviewed definition: where the members
#: sit, in which frame, on which physical surfaces, at which attachment location, and
#: on which source pages. The reviewed definition itself cannot supply these.
WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS = (
    "member_placements",
    "frame_reference",
    "mating_surfaces",
    "attachment_location",
    "source_pages",
)
WELDED_SUPPORTING_EVIDENCE_OPTIONAL_FIELDS = (
    "source_document_id",
    "source_revision",
    "document_page_count",
)

#: The topologies the EXISTING dispatched implementation supports. A reviewed joint
#: of any other topology is technically recordable in shape but cannot be accepted as
#: evidence this implementation can produce: it stays blocked.
SUPPORTED_WELDED_TOPOLOGIES = ("T_JOINT_90", "SHS_PFC_TEE")

WELDED_DECISION_APPROVED = "APPROVED"
WELDED_DECISION_REJECTED = "REJECTED"
WELDED_DECISION_PENDING = "PENDING"
WELDED_REVIEW_DECISIONS = (
    WELDED_DECISION_APPROVED,
    WELDED_DECISION_REJECTED,
    WELDED_DECISION_PENDING,
)

#: A member count above this is not a topology this implementation supports. The
#: count is of DISTINCT member marks the evidence itself names — a fact, not an
#: inferred engineering relationship.
MAX_SUPPORTED_WELDED_MEMBERS = 2

INTAKE_SCOPE_STATEMENT = (
    "No value in this contract was inferred from a designation, a similar section, a "
    "catalogue convention or another project. Missing evidence is reported as missing; "
    "a technically complete record is not an approved one; and a synthetic test fixture "
    "is labelled synthetic."
)

def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _page(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


@dataclasses.dataclass(frozen=True)
class WeldedReviewDecision:
    """The HUMAN decision about one technically complete welded joint record.

    It is separate from the record on purpose. A complete record states WHAT the
    joint is; this states WHO approved it, WHEN, and on WHAT evidence. A record
    with no decision is not approved, and a decision without a reviewer, a date or
    evidence is not a decision this contract will accept.
    """

    decision: str
    reviewer: str | None = None
    reviewed_at: str | None = None
    evidence: str | None = None
    source_pages: tuple[int, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        if self.decision not in WELDED_REVIEW_DECISIONS:
            raise ValueError(
                f"decision must be one of {list(WELDED_REVIEW_DECISIONS)} "
                f"(got {self.decision!r}).")
        object.__setattr__(self, "source_pages", tuple(self.source_pages or ()))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "reviewer": self.reviewer,
            "reviewed_at": self.reviewed_at,
            "evidence": self.evidence,
            "source_pages": list(self.source_pages),
            "note": self.note,
        }

    def approval_failure(self) -> str | None:
        """Why this decision cannot approve the record, or None."""
        if self.decision != WELDED_DECISION_APPROVED:
            return f"the review decision is {self.decision!r}, not APPROVED"
        for name in ("reviewer", "reviewed_at", "evidence"):
            if _text(getattr(self, name)) is None:
                return f"an APPROVED decision must state {name}"
        return None


@dataclasses.dataclass(frozen=True)
class IntakeRecord:
    """ONE intake decision, accepted or not, kept verbatim and append-only.

    `sequence` is the ledger's own monotonically increasing identity. `supersedes`
    names an earlier sequence; the earlier record keeps its own status and payload
    — superseding is a new record, never a rewrite.
    """

    sequence: int
    kind: str
    subject: str
    status: str
    accepted_payload: Mapping[str, Any] | None
    missing: tuple[str, ...]
    contradictions: tuple[str, ...]
    automated_checks: tuple[str, ...]
    reviewer_required: tuple[str, ...]
    detail: str
    supersedes: int | None = None
    synthetic: bool = False
    review_decision: Mapping[str, Any] | None = None
    section_admission: SectionPropertyAdmission | None = None
    #: STAGE 51K7 — the evidence AS SUPPLIED, so it can be exported to a portable
    #: bundle and re-validated on reload. It is the caller's original mapping, not a
    #: derived value; `accepted_payload` above remains the ADMITTED row/definition.
    raw_evidence: Mapping[str, Any] | None = None
    supporting_evidence: Mapping[str, Any] | None = None

    @property
    def accepted(self) -> bool:
        return self.status == INTAKE_STATUS_ACCEPTED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "sequence": self.sequence,
            "kind": self.kind,
            "subject": self.subject,
            "status": self.status,
            "accepted_payload": (
                None if self.accepted_payload is None
                else dict(self.accepted_payload)),
            "missing": list(self.missing),
            "contradictions": list(self.contradictions),
            "automated_checks": list(self.automated_checks),
            "reviewer_required": list(self.reviewer_required),
            "detail": self.detail,
            "supersedes": self.supersedes,
            "synthetic": self.synthetic,
            "review_decision": (
                None if self.review_decision is None else dict(self.review_decision)),
        }


def admit_welded_joint(
    record: Any,
    *,
    supporting_evidence: Any = None,
    review_decision: WeldedReviewDecision | None = None,
    synthetic: bool = False,
    subject: str | None = None,
) -> IntakeRecord:
    """Admit one reviewed welded-joint definition plus its supporting evidence.

    The statuses:

      ACCEPTED                       shape valid, supporting evidence complete and
                                     in range, topology supported, and a genuine
                                     APPROVED review decision present;
      INCOMPLETE                     a required joint field or supporting fact is
                                     absent;
      REJECTED                       a supplied value is malformed, conflicting,
                                     or the reviewer rejected it;
      REVIEWER_REQUIRED              everything technical is present but no
                                     approved review decision has been recorded;
      BLOCKED_UNSUPPORTED_TOPOLOGY   the evidence describes a topology the
                                     dispatched implementation does not support
                                     (including a five-member connection).
    """
    checks: list[str] = []
    missing: list[str] = []
    contradictions: list[str] = []
    reviewer_required: list[str] = []
    #: A topology the IMPLEMENTATION does not support. It is not a contradiction in
    #: the evidence: it is a capability boundary, reported as such.
    unsupported: list[str] = []

    def record_out(status: str, *, payload=None, detail: str) -> IntakeRecord:
        return IntakeRecord(
            sequence=0,
            kind=KIND_WELDED_JOINT,
            subject=subject or _welded_subject(record, supporting_evidence),
            status=status,
            accepted_payload=payload,
            missing=tuple(dict.fromkeys(missing)),
            contradictions=tuple(contradictions),
            automated_checks=tuple(checks),
            reviewer_required=tuple(dict.fromkeys(reviewer_required)),
            detail=detail,
            synthetic=synthetic,
            review_decision=(
                None if review_decision is None else review_decision.as_mapping()),
            raw_evidence=(
                dict(record) if isinstance(record, Mapping) else None),
            supporting_evidence=(
                dict(supporting_evidence)
                if isinstance(supporting_evidence, Mapping) else None),
        )

    if not isinstance(record, Mapping):
        contradictions.append(
            f"the joint record must be a mapping (got {type(record).__name__})")
        return record_out(
            INTAKE_STATUS_REJECTED,
            detail="the joint record is not a mapping, so no field was read.")

    # ---- 1. THE EXISTING SHAPE CONTRACT. Not restated here. ------------------
    try:
        validated = validate_reviewed_welded_joint(dict(record))
    except ValueError as refused:
        contradictions.append(str(refused))
        return record_out(
            INTAKE_STATUS_REJECTED,
            detail=(
                "the joint definition failed the existing reviewed welded-joint shape "
                "contract; nothing was accepted."))
    checks.append(
        "shape: the definition passed the existing ANSWER_WELDED_JOINT_VALUE validator")
    # The plate T-joint's field set is the M49 contract's. The SHS/PFC tee's field
    # set is its own and was validated above; it is never charged for the plate
    # contract's fields.
    if validated.get("joint_type") != "SHS_PFC_TEE":
        for name in WELDED_JOINT_REQUIRED_FIELDS:
            if validated.get(name) is None:
                missing.append(name)

    # ---- 2. THE SUPPORTING EVIDENCE -----------------------------------------
    if not isinstance(supporting_evidence, Mapping):
        missing.append("supporting_evidence")
    else:
        unknown = sorted(
            set(supporting_evidence) - set(WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS)
            - set(WELDED_SUPPORTING_EVIDENCE_OPTIONAL_FIELDS))
        if unknown:
            contradictions.append(
                f"supporting evidence carries unknown field(s) {unknown}")
        for name in WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS:
            if supporting_evidence.get(name) is None:
                missing.append(f"supporting_evidence.{name}")

        placements = supporting_evidence.get("member_placements")
        if placements is not None:
            if not isinstance(placements, Mapping) or not placements:
                contradictions.append(
                    "supporting_evidence.member_placements must be a non-empty mapping "
                    "of member mark to placement")
            else:
                marks = [mark for mark in placements if _text(mark) is not None]
                bad_values = [
                    mark for mark, placement in placements.items()
                    if not isinstance(placement, Mapping) or not placement]
                if bad_values:
                    contradictions.append(
                        f"member_placements for {sorted(bad_values)} must be non-empty "
                        "mappings; a placement is never defaulted")
                if len(marks) > MAX_SUPPORTED_WELDED_MEMBERS:
                    unsupported.append(
                        f"the evidence names {len(marks)} members ({sorted(marks)}); this "
                        f"implementation supports at most {MAX_SUPPORTED_WELDED_MEMBERS} "
                        "for a screened welded joint")
                elif len(marks) < MAX_SUPPORTED_WELDED_MEMBERS:
                    missing.append("supporting_evidence.member_placements (a member is unplaced)")

        frame = _text(supporting_evidence.get("frame_reference"))
        if supporting_evidence.get("frame_reference") is not None and frame is None:
            contradictions.append(
                "supporting_evidence.frame_reference must be a non-empty string")

        surfaces = supporting_evidence.get("mating_surfaces")
        if surfaces is not None:
            if not isinstance(surfaces, Mapping):
                contradictions.append(
                    "supporting_evidence.mating_surfaces must be a mapping")
            else:
                absent = [
                    side for side in ("base", "web")
                    if _text(surfaces.get(side)) is None]
                if absent:
                    missing.extend(
                        f"supporting_evidence.mating_surfaces.{side}" for side in absent)

        location = supporting_evidence.get("attachment_location")
        if location is not None and not (
                _text(location) is not None
                or (isinstance(location, Mapping) and location)):
            contradictions.append(
                "supporting_evidence.attachment_location must be a non-empty string or "
                "mapping")

        pages = supporting_evidence.get("source_pages")
        if pages is not None:
            if isinstance(pages, (str, bytes)) or not isinstance(pages, Sequence) or not pages:
                contradictions.append(
                    "supporting_evidence.source_pages must be a non-empty sequence of "
                    "page numbers")
            else:
                bad_pages = [page for page in pages if _page(page) is None]
                if bad_pages:
                    contradictions.append(
                        f"supporting_evidence.source_pages carries non-page value(s) "
                        f"{bad_pages!r}")
                page_count = supporting_evidence.get("document_page_count")
                if page_count is None:
                    missing.append(
                        "supporting_evidence.document_page_count (the authoritative page "
                        "count is required to bound the cited pages)")
                elif _page(page_count) is None:
                    contradictions.append(
                        "supporting_evidence.document_page_count must be a positive whole "
                        "number")
                else:
                    out_of_range = [
                        page for page in pages
                        if _page(page) is not None and page > page_count]
                    if out_of_range:
                        contradictions.append(
                            f"source page(s) {out_of_range} are outside the authoritative "
                            f"document's {page_count} page(s)")

    # ---- 3. TOPOLOGY. A supported implementation is a precondition. ----------
    topology = validated.get("joint_type")
    if topology not in SUPPORTED_WELDED_TOPOLOGIES:
        contradictions.append(
            f"joint_type {topology!r} is not one of "
            f"{list(SUPPORTED_WELDED_TOPOLOGIES)}; the existing welded dispatcher "
            "cannot produce it")
        return record_out(
            INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
            detail=(
                "the joint definition is well formed, but its topology is outside what "
                "the existing welded dispatcher and evidence validators support. No "
                "connection geometry, weld placement or attachment was inferred."))
    checks.append("topology: the joint type is one the existing dispatcher supports")

    # ---- 4. THE HUMAN DECISION. Completeness is not approval. ----------------
    if review_decision is None:
        reviewer_required.append(
            "no review decision is recorded; a genuine engineering reviewer must "
            "approve the joint definition and its attachment/location evidence")
    elif review_decision.decision == WELDED_DECISION_REJECTED:
        contradictions.append("the reviewer rejected the joint definition")
    elif review_decision.decision == WELDED_DECISION_PENDING:
        reviewer_required.append(
            "the review decision is PENDING; acceptance is never claimed for it")
    else:
        failure = review_decision.approval_failure()
        if failure is not None:
            contradictions.append(failure)
        else:
            for page in review_decision.source_pages:
                if _page(page) is None:
                    contradictions.append(
                        f"the review decision cites non-page value {page!r}")
            checks.append(
                "review: an APPROVED decision names its reviewer, date and evidence")

    if contradictions:
        return record_out(
            INTAKE_STATUS_REJECTED,
            detail=(
                "the joint evidence cannot be accepted as stated; nothing was inferred "
                "and no previous accepted evidence was changed."))
    if missing:
        return record_out(
            INTAKE_STATUS_INCOMPLETE,
            detail=(
                "the joint definition or its supporting attachment/location evidence is "
                "incomplete; nothing was inferred."))
    if unsupported:
        # Reported in the record's contradictions list so a reader sees WHY it is
        # blocked; the status, however, is the capability boundary, not a claim that
        # the reviewer's evidence contradicts itself.
        contradictions.extend(unsupported)
        return record_out(
            INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
            detail=(
                "the evidence is complete, but it describes a topology this "
                "implementation does not support; no connection geometry, weld placement "
                "or attachment was inferred."))
    if reviewer_required:
        return record_out(
            INTAKE_STATUS_REVIEWER_REQUIRED,
            detail=(
                "the record is technically complete, but it is NOT approved: a genuine "
                "engineering review must still occur."))

    return record_out(
        INTAKE_STATUS_ACCEPTED,
        payload=dict(validated),
        detail=(
            "the reviewed joint definition and its attachment/location evidence are "
            "complete, in range and approved; the definition flows to the existing "
            "welded recording path (ANSWER_WELDED_JOINT_VALUE)."))


def _welded_subject(record: Any, supporting_evidence: Any) -> str:
    if isinstance(record, Mapping):
        joint_type = _text(record.get("joint_type")) or "UNSTATED_JOINT_TYPE"
    else:
        joint_type = "UNIDENTIFIED_WELDED_JOINT"
    frame = None
    if isinstance(supporting_evidence, Mapping):
        frame = _text(supporting_evidence.get("frame_reference"))
    return f"WELDED:{joint_type}" + (f":{frame}" if frame else "")


class EvidenceIntakeLedger:
    """An append-only, in-process record of evidence-intake decisions.

    It stores decisions only. It never stores a source document, never contacts a
    store and never mutates the catalogue. `accepted_section_rows` and
    `catalogue_matcher` read the LATEST accepted decision per designation; the
    history that got there — including every rejection and supersession — stays
    intact and readable.
    """

    def __init__(self, records: Sequence[IntakeRecord] = ()):
        self._records: list[IntakeRecord] = list(records)

    # ---- appending ----------------------------------------------------------
    def _next_sequence(self) -> int:
        return (self._records[-1].sequence + 1) if self._records else 1

    def _validate_supersedes(self, supersedes: int | None, *, kind: str, subject: str) -> None:
        if supersedes is None:
            return
        if isinstance(supersedes, bool) or not isinstance(supersedes, int):
            raise EvidenceIntakeRefused(
                "supersedes must be a ledger sequence number or None")
        prior = next(
            (record for record in self._records if record.sequence == supersedes), None)
        if prior is None:
            raise EvidenceIntakeRefused(
                f"supersedes names sequence {supersedes}, which this ledger does not hold")
        if prior.kind != kind or prior.subject != subject:
            raise EvidenceIntakeRefused(
                f"sequence {supersedes} is a {prior.kind} record for {prior.subject!r}; a "
                f"{kind} record for {subject!r} cannot supersede it")

    def _append(self, record: IntakeRecord) -> IntakeRecord:
        appended = dataclasses.replace(record, sequence=self._next_sequence())
        self._records.append(appended)
        return appended

    def record_section_properties(
        self,
        record: Any,
        *,
        synthetic: bool = False,
        supersedes: int | None = None,
        subject: str | None = None,
    ) -> IntakeRecord:
        """Admit one section-property record and append its decision."""
        admission = admit_section_properties(record, synthetic=synthetic)
        designation = admission.designation or subject or "UNIDENTIFIED_SECTION"
        self._validate_supersedes(
            supersedes, kind=KIND_SECTION_PROPERTIES, subject=designation)
        status = _SECTION_STATUS_TO_INTAKE[admission.status]
        return self._append(IntakeRecord(
            sequence=0,
            kind=KIND_SECTION_PROPERTIES,
            subject=designation,
            status=status,
            accepted_payload=(
                None if admission.catalogue_row is None
                else dict(admission.catalogue_row)),
            missing=admission.missing,
            contradictions=admission.contradictions,
            automated_checks=admission.automated_checks,
            reviewer_required=admission.reviewer_required,
            detail=admission.detail,
            supersedes=supersedes,
            synthetic=synthetic,
            section_admission=admission,
            raw_evidence=(
                dict(record) if isinstance(record, Mapping) else None),
        ))

    def record_welded_joint(
        self,
        record: Any,
        *,
        supporting_evidence: Any = None,
        review_decision: WeldedReviewDecision | None = None,
        synthetic: bool = False,
        supersedes: int | None = None,
        subject: str | None = None,
    ) -> IntakeRecord:
        """Admit one welded joint and append its decision."""
        decision = admit_welded_joint(
            record, supporting_evidence=supporting_evidence,
            review_decision=review_decision, synthetic=synthetic, subject=subject)
        self._validate_supersedes(
            supersedes, kind=decision.kind, subject=decision.subject)
        return self._append(dataclasses.replace(decision, supersedes=supersedes))

    # ---- reading ------------------------------------------------------------
    def all_records(self) -> tuple[IntakeRecord, ...]:
        return tuple(self._records)

    def records_for(self, subject: str) -> tuple[IntakeRecord, ...]:
        return tuple(record for record in self._records if record.subject == subject)

    def latest_for(self, subject: str) -> IntakeRecord | None:
        return next(
            (record for record in reversed(self._records)
             if record.subject == subject), None)

    def superseded_sequences(self) -> frozenset[int]:
        return frozenset(
            record.supersedes for record in self._records
            if record.supersedes is not None)

    def latest_records(self) -> tuple[IntakeRecord, ...]:
        """The newest record for every subject, in first-seen order."""
        seen: list[str] = []
        for record in self._records:
            if record.subject not in seen:
                seen.append(record.subject)
        newest = []
        for subject in seen:
            latest = self.latest_for(subject)
            if latest is not None:
                newest.append(latest)
        return tuple(newest)

    def accepted_section_rows(self) -> dict[str, Mapping[str, Any]]:
        """The latest ACCEPTED section row per designation; nothing superseded."""
        rows: dict[str, Mapping[str, Any]] = {}
        for record in self.latest_records():
            if record.kind != KIND_SECTION_PROPERTIES or not record.accepted:
                continue
            if record.accepted_payload is not None:
                rows[record.subject] = dict(record.accepted_payload)
        return rows

    def latest_welded_decisions(self) -> tuple[IntakeRecord, ...]:
        """The newest record for every welded subject this ledger knows."""
        return tuple(
            record for record in self.latest_records()
            if record.kind == KIND_WELDED_JOINT)

    def accepted_welded_payloads(self) -> dict[str, Mapping[str, Any]]:
        """The latest ACCEPTED joint definition per subject.

        Each payload is the EXISTING `ANSWER_WELDED_JOINT_VALUE` mapping, ready for
        the existing recording path; the review decision that approved it is carried
        on the corresponding `IntakeRecord`.
        """
        return {
            record.subject: dict(record.accepted_payload)
            for record in self.latest_welded_decisions()
            if record.accepted and record.accepted_payload is not None
        }


class EvidenceIntakeRefused(ValueError):
    """The ledger was asked to do something its append-only contract forbids."""


_SECTION_STATUS_TO_INTAKE = {
    SECTION_INTAKE_STATUS_ACCEPTED: INTAKE_STATUS_ACCEPTED,
    SECTION_INTAKE_STATUS_INCOMPLETE: INTAKE_STATUS_INCOMPLETE,
    SECTION_INTAKE_STATUS_REJECTED: INTAKE_STATUS_REJECTED,
    SECTION_INTAKE_STATUS_REVIEWER_REQUIRED: INTAKE_STATUS_REVIEWER_REQUIRED,
}


def catalogue_matcher_with_accepted_sections(
    ledger: EvidenceIntakeLedger,
    *,
    base: Mapping[str, Mapping[str, Any]] | None = None,
):
    """The EXISTING matcher, over the base catalogue plus accepted intake rows.

    This is the whole of the "accepted evidence becomes available" path: no
    hard-coded A006 exception, no second matcher, no parallel catalogue. A
    conflicting accepted row is refused by `merge_section_rows` rather than
    overwriting the catalogue.
    """
    from app.engineering_data.section_catalogue import CatalogueMatcher

    merged = merge_section_rows(ledger.accepted_section_rows(), base=base)
    return CatalogueMatcher(catalogue=merged)
