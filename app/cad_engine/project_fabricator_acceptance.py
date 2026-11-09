"""MILESTONE 16 (Stage 4) — PROJECT REVIEW-ELIGIBILITY GATE.

WHAT THIS IS
============
A separate, conservative adapter over an already-computed `ProjectCoverageResult`.

It answers only:

    may this project package proceed to HUMAN REVIEW?

It never answers whether the engineering is approved, the fabrication is ready or the
project is complete. No software-generated success state exists beyond REVIEW_REQUIRED,
and REVIEW_REQUIRED is explicitly a review-eligibility decision, not acceptance.

DECISION VOCABULARY
===================
  BLOCKED_EMPTY_INVENTORY          no project requirements are present.
  BLOCKED_MISSING_DELIVERABLES     at least one REQUIRED requirement is MISSING.
  BLOCKED_UNRESOLVED_REQUIREMENTS  at least one requirement is UNRESOLVED.
  BLOCKED_UNVERIFIED_EVIDENCE      required coverage/source authority cannot be established,
                                   including any UNVERIFIED required requirement, source-issue
                                   conflict, unconfirmed source document, ambiguous relevant
                                   page, or relevant project/inventory limitation/conflict.
  BLOCKED_PARTIAL_INVENTORY        the inventory is structurally PARTIAL and no higher-
                                   precedence blocker is present.
  REVIEW_REQUIRED                  every REQUIRED requirement is COVERED, the inventory is
                                   PRESENT, and no source/inventory blocker remains. Human
                                   review is still required.

PRECEDENCE (documented, deterministic)
======================================
  EMPTY > MISSING > UNRESOLVED > UNVERIFIED > PARTIAL > REVIEW_REQUIRED

All applicable blocker codes and exact reasons are retained; the precedence chooses only
the primary decision. Nothing is hidden.

HARD RULES
==========
  * Every REQUIRED requirement must be COVERED before REVIEW_REQUIRED.
  * MISSING, UNRESOLVED and UNVERIFIED required results always block.
  * OUT_OF_SCOPE requirements are counted as out of scope and are never treated as
    missing or covered.
  * An empty or partial inventory never passes.
  * Source-issue conflicts, unconfirmed documents, relevant page ambiguities and relevant
    inventory/source limitations block because the coverage result does not expose enough
    structure to prove they are irrelevant.
  * The gate mutates nothing and performs no I/O. Repeated evaluation is deterministic.
  * It does not create artifact links, select revisions, infer applicability or recalculate
    coverage.
"""
from __future__ import annotations

import dataclasses
from typing import Any

from app.cad_engine.evidence_limitation import (
    EvidenceLimitationSet,
    evidence_limitations_for_project_coverage,
)
from app.cad_engine.package_coverage import (
    DISPOSITION_OUT_OF_SCOPE,
    DISPOSITION_REQUIRED,
    DISPOSITION_UNRESOLVED,
)
from app.cad_engine.project_coverage import (
    COVERED,
    MISSING,
    OUT_OF_SCOPE,
    UNRESOLVED,
    UNVERIFIED,
    ProjectCoverageResult,
    ProjectRequirementCoverage,
)
from app.cad_engine.project_deliverable_inventory import (
    PROJECT_INVENTORY_EMPTY,
    PROJECT_INVENTORY_PARTIAL,
    PROJECT_INVENTORY_PRESENT,
)

__all__ = [
    "BLOCKED_EMPTY_INVENTORY", "BLOCKED_MISSING_DELIVERABLES",
    "BLOCKED_UNRESOLVED_REQUIREMENTS", "BLOCKED_UNVERIFIED_EVIDENCE",
    "BLOCKED_PARTIAL_INVENTORY", "REVIEW_REQUIRED", "DECISIONS", "DECISION_PRECEDENCE",
    "PROJECT_ACCEPTANCE_SCOPE_STATEMENT",
    "ProjectAcceptanceBlocker", "ProjectFabricatorAcceptance",
    "evaluate_project_fabricator_acceptance",
]

BLOCKED_EMPTY_INVENTORY = "BLOCKED_EMPTY_INVENTORY"
BLOCKED_MISSING_DELIVERABLES = "BLOCKED_MISSING_DELIVERABLES"
BLOCKED_UNRESOLVED_REQUIREMENTS = "BLOCKED_UNRESOLVED_REQUIREMENTS"
BLOCKED_UNVERIFIED_EVIDENCE = "BLOCKED_UNVERIFIED_EVIDENCE"
BLOCKED_PARTIAL_INVENTORY = "BLOCKED_PARTIAL_INVENTORY"
REVIEW_REQUIRED = "REVIEW_REQUIRED"

DECISIONS = (
    BLOCKED_EMPTY_INVENTORY, BLOCKED_MISSING_DELIVERABLES,
    BLOCKED_UNRESOLVED_REQUIREMENTS, BLOCKED_UNVERIFIED_EVIDENCE,
    BLOCKED_PARTIAL_INVENTORY, REVIEW_REQUIRED,
)
DECISION_PRECEDENCE = (
    BLOCKED_EMPTY_INVENTORY,
    BLOCKED_MISSING_DELIVERABLES,
    BLOCKED_UNRESOLVED_REQUIREMENTS,
    BLOCKED_UNVERIFIED_EVIDENCE,
    BLOCKED_PARTIAL_INVENTORY,
    REVIEW_REQUIRED,
)

PROJECT_ACCEPTANCE_SCOPE_STATEMENT = (
    "This is a project COVERAGE/REVIEW-ELIGIBILITY gate. REVIEW_REQUIRED means only that "
    "the supplied coverage evidence satisfies the gate's prerequisites and human review may "
    "proceed. It is not engineering approval, fabrication readiness or project completeness."
)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


@dataclasses.dataclass(frozen=True)
class ProjectAcceptanceBlocker:
    code: str
    detail: str
    requirement_id: str | None = None

    def __post_init__(self) -> None:
        if self.code not in DECISIONS or self.code == REVIEW_REQUIRED:
            raise ValueError(f"blocker code must be a blocked decision, got {self.code!r}.")
        object.__setattr__(self, "detail", _text(self.detail, "detail"))
        if self.requirement_id is not None:
            object.__setattr__(
                self, "requirement_id", _text(self.requirement_id, "requirement_id"))

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "requirement_id": self.requirement_id,
            "detail": self.detail,
        }


@dataclasses.dataclass(frozen=True)
class ProjectFabricatorAcceptance:
    project_id: str | None
    decision: str
    blockers: tuple[ProjectAcceptanceBlocker, ...]
    required_requirement_count: int
    covered_required_count: int
    missing_required_count: int
    unverified_required_count: int
    unresolved_requirement_count: int
    out_of_scope_count: int
    review_eligible: bool
    engineering_approved: bool = False
    fabrication_ready: bool = False
    evidence_limitations: EvidenceLimitationSet | None = None

    def __post_init__(self) -> None:
        if self.decision not in DECISIONS:
            raise ValueError(f"decision must be one of {list(DECISIONS)}.")
        if not isinstance(self.blockers, tuple):
            raise TypeError("blockers must be a tuple.")
        if not all(isinstance(item, ProjectAcceptanceBlocker) for item in self.blockers):
            raise TypeError("blockers must contain ProjectAcceptanceBlocker values.")
        if self.evidence_limitations is not None and not isinstance(
                self.evidence_limitations, EvidenceLimitationSet):
            raise TypeError(
                "evidence_limitations must be an EvidenceLimitationSet or None.")

    @property
    def blocker_codes(self) -> tuple[str, ...]:
        return tuple(sorted({blocker.code for blocker in self.blockers}))

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(
            f"{blocker.code}: {blocker.detail}" for blocker in self.blockers)

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "decision": self.decision,
            "review_eligible": self.review_eligible,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
            "scope_statement": PROJECT_ACCEPTANCE_SCOPE_STATEMENT,
            "counts": {
                "required": self.required_requirement_count,
                "covered_required": self.covered_required_count,
                "missing_required": self.missing_required_count,
                "unverified_required": self.unverified_required_count,
                "unresolved": self.unresolved_requirement_count,
                "out_of_scope": self.out_of_scope_count,
            },
            "blockers": [blocker.as_dict() for blocker in self.blockers],
            "reasons": list(self.reasons),
            "evidence_limitations": (
                None if self.evidence_limitations is None
                else self.evidence_limitations.as_dict()),
        }


def _required(result: ProjectRequirementCoverage) -> bool:
    return result.disposition == DISPOSITION_REQUIRED


def _relevant_page_ambiguities(
    coverage: ProjectCoverageResult,
    required_results: tuple[ProjectRequirementCoverage, ...],
) -> tuple[dict[str, Any], ...]:
    """Ambiguities that can affect a required requirement's own source page."""
    relevant: list[dict[str, Any]] = []
    for ambiguity in coverage.source_page_ambiguities:
        if not isinstance(ambiguity, dict):
            relevant.append({"detail": str(ambiguity)})
            continue
        for result in required_results:
            if result.source_page is None:
                # The requirement does not state a page; relevance cannot be excluded.
                relevant.append(ambiguity)
                break
            if ambiguity.get("page_number") != result.source_page:
                continue
            document_id = ambiguity.get("document_id")
            if document_id is not None and result.source_document_id is not None \
                    and document_id != result.source_document_id:
                continue
            content_sha256 = ambiguity.get("content_sha256")
            if content_sha256 is not None and result.source_document_sha256 is not None \
                    and content_sha256 != result.source_document_sha256:
                continue
            relevant.append(ambiguity)
            break
    return tuple(relevant)


def evaluate_project_fabricator_acceptance(
    coverage: ProjectCoverageResult,
) -> ProjectFabricatorAcceptance:
    """Assess review eligibility from an already-computed project coverage result."""
    if not isinstance(coverage, ProjectCoverageResult):
        raise TypeError(
            "coverage must be a ProjectCoverageResult; this gate never recomputes coverage.")
    if coverage.inventory_state not in (
            PROJECT_INVENTORY_EMPTY, PROJECT_INVENTORY_PARTIAL,
            PROJECT_INVENTORY_PRESENT):
        raise ValueError(
            f"unrecognized inventory state {coverage.inventory_state!r}.")

    results = tuple(coverage.results)
    required_results = tuple(result for result in results if _required(result))
    blockers: list[ProjectAcceptanceBlocker] = []

    # ---- inventory structure ---------------------------------------------------------
    if coverage.inventory_state == PROJECT_INVENTORY_EMPTY:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_EMPTY_INVENTORY,
            "the project inventory is EMPTY; no required deliverables are present."))
    elif coverage.inventory_state == PROJECT_INVENTORY_PARTIAL:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_PARTIAL_INVENTORY,
            "the project inventory is PARTIAL; a partial inventory cannot pass review "
            "eligibility."))
    if not required_results:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_PARTIAL_INVENTORY,
            "the project inventory carries no REQUIRED requirements."))

    # ---- per-requirement statuses ----------------------------------------------------
    for result in results:
        if result.disposition == DISPOSITION_OUT_OF_SCOPE:
            continue
        if result.disposition == DISPOSITION_UNRESOLVED \
                or result.status == UNRESOLVED:
            blockers.append(ProjectAcceptanceBlocker(
                BLOCKED_UNRESOLVED_REQUIREMENTS,
                result.detail or f"{result.kind} {result.identity} is unresolved.",
                result.requirement_id))
            continue
        if not _required(result):
            continue
        if result.status == MISSING:
            blockers.append(ProjectAcceptanceBlocker(
                BLOCKED_MISSING_DELIVERABLES,
                result.detail or f"{result.kind} {result.identity} is missing.",
                result.requirement_id))
        elif result.status == UNVERIFIED:
            blockers.append(ProjectAcceptanceBlocker(
                BLOCKED_UNVERIFIED_EVIDENCE,
                result.detail or f"{result.kind} {result.identity} is unverified.",
                result.requirement_id))
        elif result.status == OUT_OF_SCOPE:
            blockers.append(ProjectAcceptanceBlocker(
                BLOCKED_UNVERIFIED_EVIDENCE,
                "a REQUIRED requirement is reported OUT_OF_SCOPE; the status is "
                "inconsistent and coverage is not established.",
                result.requirement_id))
        elif result.status != COVERED:
            blockers.append(ProjectAcceptanceBlocker(
                BLOCKED_UNVERIFIED_EVIDENCE,
                f"unrecognized coverage status {result.status!r} for a REQUIRED "
                "requirement.",
                result.requirement_id))

    # ---- source/inventory authority --------------------------------------------------
    for document in coverage.source_unconfirmed_documents:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            f"source document {document!r} is not confirmed applicable."))
    for conflict in coverage.source_issue_conflicts:
        drawing = (conflict.get("drawing_number")
                   if isinstance(conflict, dict) else None)
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            f"source issue conflict for drawing {drawing!r}; no governing issue is "
            "chosen."))
    for ambiguity in _relevant_page_ambiguities(coverage, required_results):
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            "relevant source page ambiguity: " + repr(ambiguity)))
    for limitation in coverage.limitations:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            f"inventory/source limitation: {limitation}"))
    # Limitations recorded by an individual source document keep their document identity
    # and are surfaced as their own blockers; they are never folded into the text union.
    for limitation in getattr(coverage, "document_limitations", ()) or ():
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            f"source document limitation on {limitation.document_label!r}: "
            f"{limitation.text}"))
    # Likewise for limitations recorded at a scoped package-inventory boundary. Two
    # scopes with the same text remain two blockers.
    for limitation in getattr(coverage, "scope_limitations", ()) or ():
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE,
            f"scope inventory limitation ({limitation.producer}, scope "
            f"{limitation.scope_id!r}, inventory {limitation.inventory_id!r}): "
            f"{limitation.text}"))
    for ambiguity in coverage.ambiguities:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE, f"project ambiguity: {ambiguity}"))
    for conflict in coverage.conflicts:
        blockers.append(ProjectAcceptanceBlocker(
            BLOCKED_UNVERIFIED_EVIDENCE, f"project conflict: {conflict}"))

    # Deterministic ordering; duplicate identical blockers are collapsed.
    blockers = list(dict.fromkeys(
        sorted(blockers, key=lambda item: (
            item.code, item.requirement_id or "", item.detail))))
    codes = {blocker.code for blocker in blockers}
    decision = next(
        (candidate for candidate in DECISION_PRECEDENCE if candidate in codes),
        REVIEW_REQUIRED)

    required_count = len(required_results)
    covered_count = sum(result.status == COVERED for result in required_results)
    missing_count = sum(result.status == MISSING for result in required_results)
    unverified_count = sum(result.status == UNVERIFIED for result in required_results)
    unresolved_count = sum(
        result.disposition == DISPOSITION_UNRESOLVED or result.status == UNRESOLVED
        for result in results)
    out_of_scope_count = sum(
        result.disposition == DISPOSITION_OUT_OF_SCOPE or result.status == OUT_OF_SCOPE
        for result in results)

    return ProjectFabricatorAcceptance(
        project_id=coverage.project_id,
        decision=decision,
        blockers=tuple(blockers),
        evidence_limitations=evidence_limitations_for_project_coverage(coverage),
        required_requirement_count=required_count,
        covered_required_count=covered_count,
        missing_required_count=missing_count,
        unverified_required_count=unverified_count,
        unresolved_requirement_count=unresolved_count,
        out_of_scope_count=out_of_scope_count,
        review_eligible=(decision == REVIEW_REQUIRED),
        engineering_approved=False,
        fabrication_ready=False,
    )
