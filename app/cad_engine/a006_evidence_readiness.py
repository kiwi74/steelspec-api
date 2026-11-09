"""STAGE 51K6 — THE A006 EVIDENCE-READINESS REPORT.

WHAT THIS TELLS A REVIEWER, IN PLAIN LANGUAGE
=============================================
  * which A006 marks are supported, and by what;
  * which evidence is missing for 055X / `230X75PFC`;
  * which welded-joint fields and attachment/location facts are missing;
  * which source and revision/applicability facts remain unresolved;
  * which items the product can check automatically;
  * which items require a genuine engineering review or approval;
  * what evidence must be supplied next.

WHAT IT DELIBERATELY DOES NOT SAY
=================================
  * It never reports A006 as fabrication-ready. Its status is always
    `PILOT_BLOCKED`, and `fabrication_ready` is always False.
  * It never merges "missing evidence" with "failed validation". They are
    separate categories, because one needs more evidence and the other needs
    corrected evidence.
  * It never presents a synthetic test fixture as a real approved decision.
    An item derived from a synthetic intake record carries `synthetic=True`, and
    the report states its evidence basis.

The report is composed from records the caller already holds: the A006 pilot
package (a diagnostic artifact), the evidence-intake ledger, and the contract's
own required-field lists. It performs no reads, no evaluation and no inference.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.evidence_intake import (
    INTAKE_STATUS_ACCEPTED,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
    INTAKE_STATUS_INCOMPLETE,
    INTAKE_STATUS_REJECTED,
    INTAKE_STATUS_REVIEWER_REQUIRED,
    KIND_SECTION_PROPERTIES,
    SUPPORTED_WELDED_TOPOLOGIES,
    WELDED_JOINT_REQUIRED_FIELDS,
    WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS,
    EvidenceIntakeLedger,
    IntakeRecord,
)
from app.engineering_data.section_property_intake import (
    SECTION_PROPERTY_FIELDS,
    SECTION_PROPERTY_REQUIRED_FIELDS,
    SECTION_PROVENANCE_REQUIRED_FIELDS,
)

__all__ = [
    "READINESS_STATUS_PILOT_BLOCKED",
    "ITEM_VERIFIED",
    "ITEM_MISSING_EVIDENCE",
    "ITEM_REJECTED",
    "ITEM_REVIEWER_REQUIRED",
    "ITEM_AUTOMATED_CHECK",
    "ITEM_UNRESOLVED_SOURCE",
    "ITEM_BLOCKED",
    "ITEM_CATEGORIES",
    "ReadinessItem",
    "A006EvidenceReadiness",
    "build_a006_evidence_readiness",
    "A006_AUTOMATED_CHECKS",
    "A006_REVIEWER_DECISIONS",
]

READINESS_STATUS_PILOT_BLOCKED = "PILOT_BLOCKED"

ITEM_VERIFIED = "VERIFIED"
ITEM_MISSING_EVIDENCE = "MISSING_EVIDENCE"
ITEM_REJECTED = "REJECTED"
ITEM_REVIEWER_REQUIRED = "REVIEWER_REQUIRED"
ITEM_AUTOMATED_CHECK = "AUTOMATED_CHECK"
ITEM_UNRESOLVED_SOURCE = "UNRESOLVED_SOURCE"
ITEM_BLOCKED = "BLOCKED"
ITEM_CATEGORIES = (
    ITEM_VERIFIED,
    ITEM_MISSING_EVIDENCE,
    ITEM_REJECTED,
    ITEM_REVIEWER_REQUIRED,
    ITEM_AUTOMATED_CHECK,
    ITEM_UNRESOLVED_SOURCE,
    ITEM_BLOCKED,
)

#: The checks the product performs WITHOUT a human. Stated once here so the report
#: can name them rather than describing a capability in prose each time.
A006_AUTOMATED_CHECKS = (
    "section: the designation, family, units and property ranges are self-consistent",
    "section: every supplied property names where its value came from",
    "section: a contradiction or a missing property is refused without mutating the catalogue",
    "welded: the joint definition passes the existing reviewed welded-joint shape contract",
    "welded: required joint fields, plate shapes and placements are present",
    "welded: the topology is one the existing dispatcher supports",
    "source: cited pages are whole pages of the authoritative document's page count",
    "source: the reviewed document id, project, drawing and recorded hash agree",
)

#: The decisions no automated rule can make.
A006_REVIEWER_DECISIONS = (
    "approve the 230X75PFC section-property record unless its source is an "
    "authoritative catalogue",
    "approve the welded joint definition and its attachment/location evidence",
    "confirm the source revision/applicability that governs each accepted value",
)


@dataclasses.dataclass(frozen=True)
class ReadinessItem:
    """One plain-language fact about A006's evidence state."""

    category: str
    subject: str
    statement: str
    evidence_needed: str | None = None
    synthetic: bool = False

    def as_mapping(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "subject": self.subject,
            "statement": self.statement,
            "evidence_needed": self.evidence_needed,
            "synthetic": self.synthetic,
        }


@dataclasses.dataclass(frozen=True)
class A006EvidenceReadiness:
    """The report. Immutable, printable and JSON-serialisable.

    `status` is always PILOT_BLOCKED and `fabrication_ready` is always False: this
    object has no vocabulary for a readiness claim.
    """

    status: str
    assembly_reference: str
    evidence_basis: str
    items: tuple[ReadinessItem, ...]
    supported_marks: tuple[str, ...]
    automated_checks: tuple[str, ...]
    reviewer_required: tuple[str, ...]
    next_evidence: tuple[str, ...]
    section_subject: str
    fabrication_ready: bool = False

    def items_in(self, category: str) -> tuple[ReadinessItem, ...]:
        return tuple(item for item in self.items if item.category == category)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "fabrication_ready": self.fabrication_ready,
            "assembly_reference": self.assembly_reference,
            "evidence_basis": self.evidence_basis,
            "section_subject": self.section_subject,
            "supported_marks": list(self.supported_marks),
            "items": [item.as_mapping() for item in self.items],
            "automated_checks": list(self.automated_checks),
            "reviewer_required": list(self.reviewer_required),
            "next_evidence": list(self.next_evidence),
        }

    def as_text(self) -> str:
        checks = [f"  - {check}" for check in self.automated_checks] or [
            "  None recorded."]
        review = [f"  - {item}" for item in self.reviewer_required] or [
            "  None recorded."]
        next_evidence = (
            [f"  {index}. {value}"
             for index, value in enumerate(self.next_evidence, 1)]
            if self.next_evidence else ["  None recorded."])
        lines = [
            f"{self.assembly_reference} EVIDENCE READINESS — {self.status}",
            "=" * 72,
            "NOT fabrication-ready. This report approves nothing and performs no "
            "engineering verification.",
            f"Evidence basis: {self.evidence_basis}",
            "",
            "SUPPORTED MARKS",
            *self._block(ITEM_VERIFIED),
            "",
            "MISSING EVIDENCE (more evidence is needed)",
            *self._block(ITEM_MISSING_EVIDENCE),
            "",
            "REJECTED EVIDENCE (the supplied evidence failed validation)",
            *self._block(ITEM_REJECTED),
            "",
            "BLOCKED BY IMPLEMENTATION",
            *self._block(ITEM_BLOCKED),
            "",
            "AUTOMATED CHECKS (already performed by the product)",
            *checks,
            "",
            "REQUIRES A GENUINE ENGINEERING REVIEWER",
            *review,
            "",
            "SOURCE AND REVISION FACTS STILL UNRESOLVED",
            *self._block(ITEM_UNRESOLVED_SOURCE),
            "",
            "WHAT TO SUPPLY NEXT",
            *next_evidence,
        ]
        return "\n".join(lines)

    def _block(self, category: str) -> list[str]:
        items = self.items_in(category)
        if not items:
            return ["  None recorded."]
        if category == ITEM_REVIEWER_REQUIRED:
            return [
                f"  - [{item.subject}] {item.statement}"
                + (" [SYNTHETIC FIXTURE]" if item.synthetic else "")
                for item in items
            ]
        return [
            f"  - [{item.subject}] {item.statement}"
            + ("." if item.evidence_needed
               and not item.statement.endswith((".", "!", "?")) else "")
            + (" [SYNTHETIC FIXTURE]" if item.synthetic else "")
            + (f" Evidence needed: {item.evidence_needed}."
               if item.evidence_needed else "")
            for item in items
        ]


def _decision_items(record: IntakeRecord) -> list[ReadinessItem]:
    """The items one intake decision contributes, by its own status."""
    label = record.subject
    if record.status == INTAKE_STATUS_ACCEPTED:
        return [ReadinessItem(
            category=ITEM_VERIFIED, subject=label,
            statement=(
                "evidence was accepted by the intake contract"
                + (" (SYNTHETIC TEST FIXTURE — not a real approved decision)"
                   if record.synthetic else "")),
            synthetic=record.synthetic)]
    if record.status == INTAKE_STATUS_INCOMPLETE:
        return [ReadinessItem(
            category=ITEM_MISSING_EVIDENCE, subject=label,
            statement="the supplied record is incomplete",
            evidence_needed=", ".join(record.missing) or "the missing fields",
            synthetic=record.synthetic)]
    if record.status == INTAKE_STATUS_REJECTED:
        return [ReadinessItem(
            category=ITEM_REJECTED, subject=label,
            statement=(
                "the supplied evidence failed validation: "
                + "; ".join(record.contradictions)),
            evidence_needed="corrected evidence that resolves the stated contradiction",
            synthetic=record.synthetic)]
    if record.status == INTAKE_STATUS_REVIEWER_REQUIRED:
        return [ReadinessItem(
            category=ITEM_REVIEWER_REQUIRED, subject=label,
            statement=(
                "the record is technically complete but NOT approved; a genuine "
                "engineering reviewer must decide it"),
            evidence_needed="; ".join(record.reviewer_required) or "a review decision",
            synthetic=record.synthetic)]
    if record.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY:
        return [ReadinessItem(
            category=ITEM_BLOCKED, subject=label,
            statement=(
                "the topology is outside what the existing welded dispatcher and evidence "
                "validators support; no geometry, weld or attachment was inferred"),
            evidence_needed=(
                "an implementation that genuinely supports this topology, with its own "
                "evidence and review path"),
            synthetic=record.synthetic)]
    return [ReadinessItem(
        category=ITEM_UNRESOLVED_SOURCE, subject=label,
        statement=f"the intake record is {record.status!r}, which this report cannot read",
        synthetic=record.synthetic)]


def _section_missing_items(
    ledger: EvidenceIntakeLedger, section_subject: str, pilot_package,
) -> list[ReadinessItem]:
    """What is missing for the section, from the ledger or the pilot's own register."""
    subject_records = [
        record for record in ledger.all_records()
        if record.kind == KIND_SECTION_PROPERTIES and record.subject == section_subject
    ]
    if subject_records:
        latest = ledger.latest_for(section_subject)
        return [] if latest is None else _decision_items(latest)
    items = []
    if pilot_package is not None:
        for section, consequence in getattr(pilot_package, "missing_catalogue_sections", ()):
            if section == section_subject:
                items.append(ReadinessItem(
                    category=ITEM_MISSING_EVIDENCE,
                    subject=section_subject,
                    statement=(
                        "no authoritative section-property record has been accepted; "
                        f"the pilot register states: {consequence}"),
                    evidence_needed=(
                        "an authoritative record stating designation, family, "
                        + ", ".join(SECTION_PROPERTY_FIELDS)
                        + ", and provenance ("
                        + ", ".join(SECTION_PROVENANCE_REQUIRED_FIELDS) + ")")))
    if not items:
        items.append(ReadinessItem(
            category=ITEM_MISSING_EVIDENCE,
            subject=section_subject,
            statement=(
                "no authoritative section-property record has been supplied to the "
                "intake contract"),
            evidence_needed=(
                "a record stating " + ", ".join(SECTION_PROPERTY_REQUIRED_FIELDS)
                + " and the per-value provenance the contract requires")))
    return items


def _welded_missing_items(
    ledger: EvidenceIntakeLedger, welded_records: Sequence[IntakeRecord],
) -> list[ReadinessItem]:
    if welded_records:
        items: list[ReadinessItem] = []
        for record in welded_records:
            items.extend(_decision_items(record))
        return items
    return [ReadinessItem(
        category=ITEM_MISSING_EVIDENCE,
        subject="A006 welded connection",
        statement=(
            "no reviewed welded-joint definition has been supplied; the product has not "
            "inferred a joint type, weld size, weld run or attachment"),
        evidence_needed=(
            "the reviewed fields " + ", ".join(WELDED_JOINT_REQUIRED_FIELDS)
            + "; and the supporting facts "
            + ", ".join(WELDED_SUPPORTING_EVIDENCE_REQUIRED_FIELDS)))]


def _source_revision_items(
    ledger: EvidenceIntakeLedger,
    pilot_package,
    section_subject: str,
) -> list[ReadinessItem]:
    items: list[ReadinessItem] = []
    section_records = [
        record for record in ledger.all_records()
        if record.kind == KIND_SECTION_PROPERTIES and record.subject == section_subject
    ]
    revision_stated = any(
        isinstance((record.accepted_payload or {}).get("intake_provenance"), Mapping)
        and (record.accepted_payload or {})["intake_provenance"].get("revision")
        for record in section_records
        if record.accepted
    )
    if not revision_stated:
        items.append(ReadinessItem(
            category=ITEM_UNRESOLVED_SOURCE,
            subject=section_subject,
            statement=(
                "the applicable revision or issue of the authoritative section-property "
                "record is not established")))
    for record in ledger.latest_welded_decisions():
        decision = record.review_decision or {}
        if not decision.get("reviewed_at"):
            items.append(ReadinessItem(
                category=ITEM_UNRESOLVED_SOURCE,
                subject=record.subject,
                statement=(
                    "the review decision states no review date, so its applicability to "
                    "this source revision is unresolved"),
                synthetic=record.synthetic))
    if pilot_package is not None:
        for source in getattr(pilot_package, "source_references", ()):
            if not getattr(source, "revision", None):
                items.append(ReadinessItem(
                    category=ITEM_UNRESOLVED_SOURCE,
                    subject=str(getattr(source, "drawing_id", "source")),
                    statement=(
                        f"page {getattr(source, 'page', None)} is cited without a stated "
                        "revision")))
    return items


def build_a006_evidence_readiness(
    *,
    pilot_package: Any = None,
    ledger: EvidenceIntakeLedger | None = None,
    section_subject: str = "230X75PFC",
    assembly_reference: str | None = None,
    evidence_basis: str | None = None,
) -> A006EvidenceReadiness:
    """Compose the report from the pilot package and the intake ledger.

    `pilot_package` is the diagnostic A006 pilot (or None when it was not built);
    `ledger` is the evidence-intake ledger (or None when no evidence has been
    offered). Neither is required: a report built from neither still states what
    the contract requires and what remains unresolved.
    """
    ledger = ledger if ledger is not None else EvidenceIntakeLedger()
    assembly = assembly_reference or getattr(
        pilot_package, "assembly_reference", None) or "A006"

    items: list[ReadinessItem] = []

    # ---- supported marks, from the pilot's own artifacts/decisions -----------
    supported_marks: list[str] = []
    if pilot_package is not None:
        for artifact in getattr(pilot_package, "artifacts", ()):
            mark = getattr(artifact, "mark", None)
            if mark and mark not in supported_marks:
                supported_marks.append(mark)
                items.append(ReadinessItem(
                    category=ITEM_VERIFIED, subject=mark,
                    statement=(
                        "a member sheet was generated in the PILOT package; it is not "
                        "engineering-verified and not fabrication-ready")))
        for decision in getattr(pilot_package, "decisions", ()):
            field = str(getattr(decision, "field", ""))
            mark = field.split(" ", 1)[0] if " " in field else field
            items.append(ReadinessItem(
                category=ITEM_VERIFIED, subject=mark or field,
                statement=(
                    f"recorded decision {field!r}: {getattr(decision, 'approved', None)!r} "
                    f"(provenance {getattr(decision, 'provenance', None)!r}; source "
                    f"{getattr(decision, 'source', None)!r})")))

    # ---- the 055X section gap ------------------------------------------------
    items.extend(_section_missing_items(ledger, section_subject, pilot_package))

    # ---- the welded connection ----------------------------------------------
    welded_records = ledger.latest_welded_decisions()
    items.extend(_welded_missing_items(ledger, welded_records))

    # ---- source / revision facts --------------------------------------------
    source_items = _source_revision_items(ledger, pilot_package, section_subject)
    items.extend(source_items)

    # ---- automated checks and reviewer decisions ----------------------------
    automated = list(A006_AUTOMATED_CHECKS)
    for record in ledger.all_records():
        for check in record.automated_checks:
            if check not in automated:
                automated.append(check)

    reviewer = list(A006_REVIEWER_DECISIONS)
    for record in ledger.all_records():
        for decision in record.reviewer_required:
            if decision not in reviewer:
                reviewer.append(decision)

    # ---- what to supply next -------------------------------------------------
    next_evidence: list[str] = []
    for item in items:
        if item.category in (ITEM_MISSING_EVIDENCE, ITEM_REJECTED, ITEM_BLOCKED) \
                and item.evidence_needed:
            if item.evidence_needed not in next_evidence:
                next_evidence.append(item.evidence_needed)
    for decision in reviewer:
        if decision not in next_evidence:
            next_evidence.append(decision)
    for record in ledger.latest_welded_decisions():
        if record.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY:
            statement = (
                "A006's five-member welded topology is not supported by the current "
                "dispatcher; it must remain blocked until the implementation and the "
                "evidence genuinely support it")
            if statement not in next_evidence:
                next_evidence.append(statement)
    if not any(record.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY
               for record in welded_records):
        next_evidence.append(
            "confirm whether the A006 welded connection's topology is one of "
            f"{list(SUPPORTED_WELDED_TOPOLOGIES)} before any welded evidence is offered")

    # ---- evidence basis ------------------------------------------------------
    synthetic_records = [record for record in ledger.all_records() if record.synthetic]
    if evidence_basis is None:
        if synthetic_records:
            evidence_basis = (
                "SYNTHETIC TEST FIXTURES ONLY — no real engineering evidence has been "
                "accepted; no item here is an approved decision")
        elif ledger.all_records():
            evidence_basis = "records supplied to the evidence-intake contract"
        else:
            evidence_basis = (
                "the diagnostic A006 pilot and the intake contract's own requirements; "
                "no intake record has been supplied")

    return A006EvidenceReadiness(
        status=READINESS_STATUS_PILOT_BLOCKED,
        assembly_reference=assembly,
        evidence_basis=evidence_basis,
        items=tuple(items),
        supported_marks=tuple(supported_marks),
        automated_checks=tuple(automated),
        reviewer_required=tuple(reviewer),
        next_evidence=tuple(next_evidence),
        section_subject=section_subject,
    )
