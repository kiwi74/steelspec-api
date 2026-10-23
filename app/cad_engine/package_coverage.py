"""MILESTONE 14A — SOURCE-DERIVED DELIVERABLE INVENTORY AND PACKAGE COVERAGE.

WHAT THIS IS
============
A pure, deterministic comparison between:

  * an EXPLICIT inventory of source-grounded deliverables, and
  * a generated ``FabricationDrawingPackage`` (its items and supplemental views).

It answers a narrower question than the 7AR package checks:

    "does this package contain the exact deliverables this inventory names?"

It never discovers requirements, never infers a missing mark, never generates or repairs a
drawing, and never writes to a file, database or external service. A caller supplies the
inventory; the evaluator only matches exact identities and reports what it observed.

WHAT THE STATUSES MEAN
======================
  COVERED         the required deliverable is present, uniquely identified and verified
  MISSING         no package artifact/row/view satisfies the requirement
  DUPLICATE       more than one package identity claims the requirement, or the package
                  itself carries duplicate drawing identities
  UNVERIFIED      a candidate is present but its identity/provenance/revision/evidence is
                  not established; also the result for an absent, incomplete or
                  source-superseded inventory, and for an explicitly unresolved item
  NOT_APPLICABLE  the inventory marks the requirement OUT_OF_SCOPE

An absent or incomplete inventory is never COVERED. A source issue that is SUPERSEDED or
UNVERIFIED makes the package result UNVERIFIED even when every artifact is present. A
blocking unresolved item prevents a complete claim. Supplemental source-reference views
are evaluated separately from fabrication artifacts and are never counted as connection
or part drawings.

ENGINEERING BOUNDARY
====================
COVERED is a deliverable-presence result only. It is not engineering approval, dimensional
correctness, fabrication readiness, or a resolution of any source conflict.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence
from io import BytesIO
from typing import Any

from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import (
    ARTIFACT_KIND_CONNECTION,
    ARTIFACT_KIND_SINGLE_PART,
    VERIFICATION_STATUS_VERIFIED,
)
from app.cad_engine.fabrication_package import (
    PACKAGE_VIEW_STATUS_VERIFIED,
    FabricationDrawingPackage,
)
from app.cad_engine.source_issue import (
    SOURCE_ISSUE_CURRENT,
    SOURCE_ISSUE_STATUSES,
    SOURCE_ISSUE_SUPERSEDED,
    SOURCE_ISSUE_UNVERIFIED,
    SourceIssueIdentity,
    SourceIssueRegister,
    SourceIssueResolution,
)
from app.cad_engine.source_issue_decisions import (
    SourceIssueDecision,
    resolve_with_decisions,
)

__all__ = [
    "COVERED", "MISSING", "DUPLICATE", "UNVERIFIED", "NOT_APPLICABLE",
    "COVERAGE_STATUSES",
    "REQUIREMENT_CONNECTION_VIEW", "REQUIREMENT_PART_SHEET",
    "REQUIREMENT_MATERIAL_LIST_ROW", "REQUIREMENT_SUPPLEMENTAL_VIEW",
    "REQUIREMENT_NOTES", "REQUIREMENT_SOURCE_REVISION", "REQUIREMENT_KINDS",
    "DISPOSITION_REQUIRED", "DISPOSITION_OUT_OF_SCOPE", "DISPOSITION_UNRESOLVED",
    "DISPOSITIONS",
    "INVENTORY_COMPLETE", "INVENTORY_INCOMPLETE", "INVENTORY_UNVERIFIED",
    "INVENTORY_STATES",
    "SOURCE_ISSUE_CURRENT", "SOURCE_ISSUE_SUPERSEDED", "SOURCE_ISSUE_UNVERIFIED",
    "SOURCE_ISSUE_STATUSES",
    "SourceDeliverableRequirement", "UnresolvedItem", "PackageInventory",
    "RequirementCoverage", "CoverageResult", "InventorySourceIssueResolution",
    "resolve_inventory_source_issue", "evaluate_package_coverage",
]

COVERED = "COVERED"
MISSING = "MISSING"
DUPLICATE = "DUPLICATE"
UNVERIFIED = "UNVERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"
COVERAGE_STATUSES = (COVERED, MISSING, DUPLICATE, UNVERIFIED, NOT_APPLICABLE)

REQUIREMENT_CONNECTION_VIEW = "CONNECTION_VIEW"
REQUIREMENT_PART_SHEET = "PART_SHEET"
REQUIREMENT_MATERIAL_LIST_ROW = "MATERIAL_LIST_ROW"
REQUIREMENT_SUPPLEMENTAL_VIEW = "SUPPLEMENTAL_VIEW"
REQUIREMENT_NOTES = "NOTES"
REQUIREMENT_SOURCE_REVISION = "SOURCE_REVISION"
REQUIREMENT_KINDS = (
    REQUIREMENT_CONNECTION_VIEW, REQUIREMENT_PART_SHEET,
    REQUIREMENT_MATERIAL_LIST_ROW, REQUIREMENT_SUPPLEMENTAL_VIEW,
    REQUIREMENT_NOTES, REQUIREMENT_SOURCE_REVISION,
)

DISPOSITION_REQUIRED = "REQUIRED"
DISPOSITION_OUT_OF_SCOPE = "OUT_OF_SCOPE"
DISPOSITION_UNRESOLVED = "UNRESOLVED"
DISPOSITIONS = (DISPOSITION_REQUIRED, DISPOSITION_OUT_OF_SCOPE, DISPOSITION_UNRESOLVED)

INVENTORY_COMPLETE = "COMPLETE"
INVENTORY_INCOMPLETE = "INCOMPLETE"
INVENTORY_UNVERIFIED = "UNVERIFIED"
INVENTORY_STATES = (INVENTORY_COMPLETE, INVENTORY_INCOMPLETE, INVENTORY_UNVERIFIED)

_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def _text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value.strip()


def _sha(value: str, name: str) -> str:
    value = _text(value, name).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest.")
    return value


def _tuple_of_text(values: tuple[str, ...], name: str) -> tuple[str, ...]:
    if not isinstance(values, tuple):
        raise TypeError(f"{name} must be a tuple of strings.")
    cleaned = tuple(_text(value, name) for value in values)
    return cleaned


@dataclasses.dataclass(frozen=True)
class SourceDeliverableRequirement:
    """One source-grounded deliverable or content requirement.

    ``identity`` is the SOURCE identity (for example ``VIEW A-A`` or a piece mark);
    ``package_match`` is the exact package identity the evaluator looks for (a connection
    marker, a piece mark, or a supplemental view's drawing number). It is required for the
    deliverable kinds so a caller cannot rely on fuzzy matching.
    """
    requirement_id: str
    kind: str
    identity: str
    source_document_sha256: str
    source_page: int
    drawing_number: str
    revision: str
    citation: str
    disposition: str = DISPOSITION_REQUIRED
    package_match: str | None = None
    parent_assembly: str | None = None
    text_evidence: tuple[str, ...] = ()
    disposition_reason: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        if self.kind not in REQUIREMENT_KINDS:
            raise ValueError(f"kind must be one of {list(REQUIREMENT_KINDS)} (got {self.kind!r}).")
        object.__setattr__(self, "identity", _text(self.identity, "identity"))
        object.__setattr__(
            self, "source_document_sha256",
            _sha(self.source_document_sha256, "source_document_sha256"))
        if not isinstance(self.source_page, int) or isinstance(self.source_page, bool) \
                or self.source_page < 1:
            raise ValueError("source_page must be a positive int.")
        object.__setattr__(self, "drawing_number", _text(self.drawing_number, "drawing_number"))
        object.__setattr__(self, "revision", _text(self.revision, "revision"))
        object.__setattr__(self, "citation", _text(self.citation, "citation"))
        if self.disposition not in DISPOSITIONS:
            raise ValueError(
                f"disposition must be one of {list(DISPOSITIONS)} (got {self.disposition!r}).")
        if self.disposition != DISPOSITION_REQUIRED:
            object.__setattr__(
                self, "disposition_reason",
                _text(self.disposition_reason or "", "disposition_reason"))
        elif self.disposition_reason is not None:
            object.__setattr__(
                self, "disposition_reason",
                _text(self.disposition_reason, "disposition_reason"))
        if self.package_match is not None:
            object.__setattr__(self, "package_match", _text(self.package_match, "package_match"))
        if self.parent_assembly is not None:
            object.__setattr__(
                self, "parent_assembly", _text(self.parent_assembly, "parent_assembly"))
        if self.kind == REQUIREMENT_CONNECTION_VIEW and not self.package_match:
            raise ValueError(
                f"{self.kind} requirement {self.requirement_id!r} needs an explicit "
                "package_match; the evaluator never infers it.")
        object.__setattr__(
            self, "text_evidence", _tuple_of_text(self.text_evidence, "text_evidence"))
        if self.kind == REQUIREMENT_NOTES and not self.text_evidence:
            raise ValueError("a NOTES requirement must carry at least one text evidence line.")
        if self.notes is not None:
            object.__setattr__(self, "notes", _text(self.notes, "notes"))

    @property
    def required(self) -> bool:
        return self.disposition == DISPOSITION_REQUIRED


@dataclasses.dataclass(frozen=True)
class UnresolvedItem:
    """A known source/engineering uncertainty recorded without resolving it."""
    item_id: str
    summary: str
    source_citation: str
    blocks_completeness: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "item_id", _text(self.item_id, "item_id"))
        object.__setattr__(self, "summary", _text(self.summary, "summary"))
        object.__setattr__(self, "source_citation", _text(self.source_citation, "source_citation"))
        if not isinstance(self.blocks_completeness, bool):
            raise ValueError("blocks_completeness must be a bool.")


@dataclasses.dataclass(frozen=True)
class PackageInventory:
    """An explicitly scoped, source-grounded inventory of required deliverables.

    ``state`` must be ``COMPLETE`` for the evaluator to be able to return COVERED.
    ``source_issue`` is the exact issue this inventory is for; ``source_issues`` is the
    explicit register of known issues (when the caller has one). ``source_issue_status``
    is the APPLICABILITY status: CURRENT only when a human/evidence decision establishes
    it. Identity status (exactly one current registered issue) is computed by the register;
    a conflict or incomplete identity is UNVERIFIED and never inferred from revision order
    or date.
    """
    inventory_id: str
    project_id: str | None
    source_document_sha256: str
    drawing_number: str
    revision: str
    source_citation: str
    requirements: tuple[SourceDeliverableRequirement, ...]
    state: str = INVENTORY_COMPLETE
    source_issue_status: str = SOURCE_ISSUE_CURRENT
    source_issue_note: str | None = None
    source_issue: SourceIssueIdentity | None = None
    source_issues: tuple[SourceIssueIdentity, ...] = ()
    unresolved_items: tuple[UnresolvedItem, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "inventory_id", _text(self.inventory_id, "inventory_id"))
        if self.project_id is not None:
            object.__setattr__(self, "project_id", _text(self.project_id, "project_id"))
        object.__setattr__(
            self, "source_document_sha256",
            _sha(self.source_document_sha256, "source_document_sha256"))
        object.__setattr__(self, "drawing_number", _text(self.drawing_number, "drawing_number"))
        object.__setattr__(self, "revision", _text(self.revision, "revision"))
        object.__setattr__(self, "source_citation", _text(self.source_citation, "source_citation"))
        if not isinstance(self.requirements, tuple):
            raise TypeError("requirements must be a tuple.")
        if not all(isinstance(item, SourceDeliverableRequirement)
                   for item in self.requirements):
            raise TypeError("requirements must contain SourceDeliverableRequirement values.")
        if not isinstance(self.unresolved_items, tuple):
            raise TypeError("unresolved_items must be a tuple.")
        if not all(isinstance(item, UnresolvedItem) for item in self.unresolved_items):
            raise TypeError("unresolved_items must contain UnresolvedItem values.")
        if self.state not in INVENTORY_STATES:
            raise ValueError(f"state must be one of {list(INVENTORY_STATES)} (got {self.state!r}).")
        if self.source_issue_status not in SOURCE_ISSUE_STATUSES:
            raise ValueError(
                f"source_issue_status must be one of {list(SOURCE_ISSUE_STATUSES)} "
                f"(got {self.source_issue_status!r}).")
        if self.state == INVENTORY_COMPLETE and not self.requirements:
            raise ValueError("a COMPLETE inventory must carry at least one requirement.")
        if self.state != INVENTORY_COMPLETE and not self.limitations:
            raise ValueError(
                "an INCOMPLETE/UNVERIFIED inventory must state at least one limitation.")
        if self.source_issue_status != SOURCE_ISSUE_CURRENT and not self.source_issue_note:
            raise ValueError(
                "a SUPERSEDED/UNVERIFIED source issue must carry a source_issue_note.")
        if self.source_issue is not None and not isinstance(
                self.source_issue, SourceIssueIdentity):
            raise TypeError("source_issue must be a SourceIssueIdentity or None.")
        if not isinstance(self.source_issues, tuple):
            raise TypeError("source_issues must be a tuple.")
        if not all(isinstance(issue, SourceIssueIdentity) for issue in self.source_issues):
            raise TypeError("source_issues must contain SourceIssueIdentity values.")
        if self.source_issue is not None:
            if self.source_issue.document_sha256 != self.source_document_sha256:
                raise ValueError(
                    "the inventory's source_issue cites a different source document.")
            if self.source_issue.drawing_number != self.drawing_number:
                raise ValueError(
                    "the inventory's source_issue cites a different drawing number.")
            if self.source_issues:
                register = SourceIssueRegister(self.source_issues)
                if register.exact(
                        self.source_issue.document_sha256,
                        self.source_issue.drawing_number,
                        self.source_issue.revision) is None:
                    raise ValueError(
                        "the inventory's source_issue is not present in its source_issues "
                        "register.")
        elif self.source_issues:
            raise ValueError("source_issues were supplied without the inventory's source_issue.")
        object.__setattr__(
            self, "limitations", _tuple_of_text(self.limitations, "limitations"))

        identifiers = [item.requirement_id for item in self.requirements]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("requirement_id values must be unique within an inventory.")
        kinds_and_identities = [
            (item.kind, _normalise_identity(item.identity)) for item in self.requirements
        ]
        if len(set(kinds_and_identities)) != len(kinds_and_identities):
            raise ValueError(
                "a requirement kind may not name the same source identity more than once.")

        for item in self.requirements:
            if item.source_document_sha256 != self.source_document_sha256:
                raise ValueError(
                    f"requirement {item.requirement_id!r} cites a different source document.")
            if item.drawing_number != self.drawing_number:
                raise ValueError(
                    f"requirement {item.requirement_id!r} cites a different drawing number.")
            if _normalise_identity(item.revision) != _normalise_identity(self.revision):
                raise ValueError(
                    f"requirement {item.requirement_id!r} cites a different source revision.")

        unresolved_ids = [item.item_id for item in self.unresolved_items]
        if len(set(unresolved_ids)) != len(unresolved_ids):
            raise ValueError("unresolved item_id values must be unique within an inventory.")

    @property
    def required_requirements(self) -> tuple[SourceDeliverableRequirement, ...]:
        return tuple(item for item in self.requirements if item.required)

    @property
    def out_of_scope_requirements(self) -> tuple[SourceDeliverableRequirement, ...]:
        return tuple(item for item in self.requirements
                     if item.disposition == DISPOSITION_OUT_OF_SCOPE)

    @property
    def unresolved_requirements(self) -> tuple[SourceDeliverableRequirement, ...]:
        return tuple(item for item in self.requirements
                     if item.disposition == DISPOSITION_UNRESOLVED)

    @property
    def material_rows(self) -> tuple[SourceDeliverableRequirement, ...]:
        return tuple(item for item in self.requirements
                     if item.kind == REQUIREMENT_MATERIAL_LIST_ROW)

    @property
    def part_sheets(self) -> tuple[SourceDeliverableRequirement, ...]:
        return tuple(item for item in self.requirements
                     if item.kind == REQUIREMENT_PART_SHEET)

    @property
    def source_issue_resolution(self) -> SourceIssueResolution | None:
        if self.source_issue is None:
            return None
        register = SourceIssueRegister(
            self.source_issues or (self.source_issue,))
        return register.resolve_for(self.source_issue)

    @property
    def source_identity_status(self) -> str:
        """Identity/conflict status from the explicit register, never from ordering."""
        if self.source_issue is None:
            return self.source_issue_status
        resolution = self.source_issue_resolution
        return resolution.status if resolution is not None else SOURCE_ISSUE_UNVERIFIED

    @property
    def source_applicability_status(self) -> str:
        """The explicit applicability/approval-adjacent status supplied by the caller."""
        return self.source_issue_status

    @property
    def resolved_source_issue_status(self) -> str:
        """CURRENT only when identity and applicability are both CURRENT."""
        identity = self.source_identity_status
        applicability = self.source_applicability_status
        if identity == SOURCE_ISSUE_SUPERSEDED or applicability == SOURCE_ISSUE_SUPERSEDED:
            return SOURCE_ISSUE_SUPERSEDED
        if identity != SOURCE_ISSUE_CURRENT or applicability != SOURCE_ISSUE_CURRENT:
            return SOURCE_ISSUE_UNVERIFIED
        return SOURCE_ISSUE_CURRENT


@dataclasses.dataclass(frozen=True)
class RequirementCoverage:
    """One requirement and what the package actually carried."""
    requirement: SourceDeliverableRequirement
    status: str
    matched_identities: tuple[str, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in COVERAGE_STATUSES:
            raise ValueError(
                f"status must be one of {list(COVERAGE_STATUSES)} (got {self.status!r}).")
        object.__setattr__(
            self, "matched_identities",
            _tuple_of_text(self.matched_identities, "matched_identities"))
        object.__setattr__(self, "detail", self.detail or "")

    def as_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement.requirement_id,
            "kind": self.requirement.kind,
            "identity": self.requirement.identity,
            "disposition": self.requirement.disposition,
            "status": self.status,
            "matched_identities": list(self.matched_identities),
            "citation": self.requirement.citation,
            "detail": self.detail,
        }


@dataclasses.dataclass(frozen=True)
class CoverageResult:
    """The frozen coverage result for one inventory against one package.

    ``status`` is the overall result. ``results`` is one row per inventory requirement.
    ``supplemental_views_evaluated`` says whether source-reference views were checked;
    they remain separate from ``fabrication_artifact_results``.
    """
    inventory_id: str | None
    project_id: str | None
    source_document_sha256: str | None
    drawing_number: str | None
    revision: str | None
    inventory_state: str
    source_issue_status: str
    evaluated: bool
    results: tuple[RequirementCoverage, ...]
    source_identity_status: str = SOURCE_ISSUE_UNVERIFIED
    source_applicability_status: str = SOURCE_ISSUE_UNVERIFIED
    source_issue_note: str | None = None
    unresolved_items: tuple[UnresolvedItem, ...] = ()
    package_identity_problems: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    #: True only when a VALID recorded source-issue decision established the governing
    #: issue for this evaluation. It never by itself makes coverage COVERED: the remaining
    #: completeness and independent engineering limitations are still enforced below.
    source_issue_decision_applied: bool = False

    @property
    def required_results(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.results if item.requirement.required)

    @property
    def fabrication_artifact_results(self) -> tuple[RequirementCoverage, ...]:
        """Connection and part-sheet requirements. Views never enter this set."""
        return tuple(
            item for item in self.required_results
            if item.requirement.kind in (REQUIREMENT_CONNECTION_VIEW, REQUIREMENT_PART_SHEET)
        )

    @property
    def supplemental_results(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.results
                     if item.requirement.kind == REQUIREMENT_SUPPLEMENTAL_VIEW)

    @property
    def supplemental_views_evaluated(self) -> bool:
        return any(item.requirement.kind == REQUIREMENT_SUPPLEMENTAL_VIEW
                   for item in self.results)

    @property
    def supplemental_views_covered(self) -> bool:
        results = tuple(item for item in self.supplemental_results if item.requirement.required)
        return bool(results) and all(item.status == COVERED for item in results)

    @property
    def missing(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.required_results if item.status == MISSING)

    @property
    def duplicates(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.required_results if item.status == DUPLICATE)

    @property
    def unverified(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.required_results if item.status == UNVERIFIED)

    @property
    def not_applicable(self) -> tuple[RequirementCoverage, ...]:
        return tuple(item for item in self.results if item.status == NOT_APPLICABLE)

    @property
    def unresolved_requirement_results(self) -> tuple[RequirementCoverage, ...]:
        return tuple(
            item for item in self.results
            if item.requirement.disposition == DISPOSITION_UNRESOLVED
        )

    @property
    def blocking_unresolved(self) -> tuple[UnresolvedItem, ...]:
        return tuple(item for item in self.unresolved_items if item.blocks_completeness)

    @property
    def status(self) -> str:
        if not self.evaluated or self.inventory_state != INVENTORY_COMPLETE:
            return UNVERIFIED
        if self.package_identity_problems or self.duplicates:
            return DUPLICATE
        if self.missing:
            return MISSING
        if self.source_issue_status != SOURCE_ISSUE_CURRENT:
            return UNVERIFIED
        # A recorded governing/supersession decision resolves the SOURCE ISSUE only. It never
        # resolves the remaining engineering limitations or unresolved items, so coverage
        # cannot become VERIFIED while independent limitations remain.
        if self.source_issue_decision_applied and (
                self.limitations or self.unresolved_items):
            return UNVERIFIED
        if self.unverified or self.unresolved_requirement_results \
                or self.blocking_unresolved:
            return UNVERIFIED
        if not self.required_results:
            return NOT_APPLICABLE
        return COVERED

    @property
    def fully_covered(self) -> bool:
        return self.status == COVERED

    def by_requirement(self, requirement_id: str) -> RequirementCoverage | None:
        return next((item for item in self.results
                     if item.requirement.requirement_id == requirement_id), None)

    def exact_problems(self) -> tuple[str, ...]:
        problems: list[str] = []
        if not self.evaluated:
            problems.append("source-derived package coverage was not evaluated.")
        if self.inventory_state != INVENTORY_COMPLETE:
            problems.append(f"the inventory state is {self.inventory_state}, not COMPLETE.")
        if self.source_identity_status != SOURCE_ISSUE_CURRENT:
            problems.append(
                f"the source identity is {self.source_identity_status}: "
                f"{self.source_issue_note or 'no note recorded'}.")
        if self.source_applicability_status != SOURCE_ISSUE_CURRENT:
            problems.append(
                f"the source applicability is {self.source_applicability_status}: "
                f"{self.source_issue_note or 'no note recorded'}.")
        if self.source_issue_decision_applied:
            if self.limitations:
                problems.append(
                    "independent engineering limitations remain: "
                    + "; ".join(self.limitations))
            if self.unresolved_items:
                problems.append(
                    "unresolved engineering item(s) remain: "
                    + ", ".join(item.item_id for item in self.unresolved_items))
        problems.extend(self.package_identity_problems)
        for item in self.required_results:
            if item.status != COVERED:
                problems.append(
                    f"{item.requirement.kind} {item.requirement.identity}: "
                    f"{item.status} — {item.detail} ({item.requirement.citation})")
        for item in self.unresolved_requirement_results:
            problems.append(
                f"UNRESOLVED REQUIREMENT {item.requirement.kind} "
                f"{item.requirement.identity}: {item.detail} "
                f"({item.requirement.citation})")
        for item in self.blocking_unresolved:
            problems.append(
                f"UNRESOLVED {item.item_id}: {item.summary} ({item.source_citation})")
        return tuple(problems)

    def as_dict(self) -> dict[str, Any]:
        return {
            "inventory_id": self.inventory_id,
            "project_id": self.project_id,
            "source_document_sha256": self.source_document_sha256,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "inventory_state": self.inventory_state,
            "source_issue_status": self.source_issue_status,
            "source_identity_status": self.source_identity_status,
            "source_applicability_status": self.source_applicability_status,
            "source_issue_note": self.source_issue_note,
            "source_issue_decision_applied": self.source_issue_decision_applied,
            "evaluated": self.evaluated,
            "status": self.status,
            "fully_covered": self.fully_covered,
            "supplemental_views_evaluated": self.supplemental_views_evaluated,
            "supplemental_views_covered": self.supplemental_views_covered,
            "results": [item.as_dict() for item in self.results],
            "unresolved_requirement_results": [
                item.as_dict() for item in self.unresolved_requirement_results],
            "package_identity_problems": list(self.package_identity_problems),
            "limitations": list(self.limitations),
            "exact_problems": list(self.exact_problems()),
        }


# --------------------------------------------------------------------------------------
# Deterministic matching helpers.
# --------------------------------------------------------------------------------------
def _normalise_identity(value: str | None) -> str:
    return (value or "").strip().upper()


def _contains_identity_token(value: str | None, token: str) -> bool:
    """Exact token presence: the marker must stand alone between non-alphanumerics."""
    if not isinstance(value, str) or not value or not token:
        return False
    pattern = r"(?<![A-Z0-9])" + re.escape(token.upper()) + r"(?![A-Z0-9])"
    return re.search(pattern, value.upper()) is not None


def _is_primary(item) -> bool:
    return getattr(item, "artifact_kind", None) in (None, ARTIFACT_KIND_CONNECTION)


def _is_single_part(item) -> bool:
    return getattr(item, "artifact_kind", None) == ARTIFACT_KIND_SINGLE_PART


def _observed(item) -> dict[str, Any]:
    return dict(getattr(item, "observed", ()) or ())


def _artifact_text(artifact) -> str | None:
    data = getattr(artifact, "source_bytes", None)
    if not isinstance(data, (bytes, bytearray)) or not data:
        return None
    try:
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or ""
                         for page in PdfReader(BytesIO(data)).pages)
    except Exception:  # noqa: BLE001 — unreadable evidence is UNVERIFIED, never guessed
        return None


def _text_cache(items, views) -> dict[int, str | None]:
    cache: dict[int, str | None] = {}
    for artifact in (*items, *views):
        cache[id(artifact)] = _artifact_text(artifact)
    return cache


def _item_problems(item) -> list[str]:
    problems: list[str] = []
    if getattr(item, "verification_status", None) != VERIFICATION_STATUS_VERIFIED:
        problems.append(
            f"verification status is {getattr(item, 'verification_status', None)!r}, "
            f"not {VERIFICATION_STATUS_VERIFIED!r}")
    if getattr(item, "dispatch_output_status", None) != OUTPUT_STATUS_GENERATED:
        problems.append(
            f"dispatch outcome is {getattr(item, 'dispatch_output_status', None)!r}, "
            f"not {OUTPUT_STATUS_GENERATED!r}")
    if not getattr(item, "connection_id", None):
        problems.append("no parent connection identity is recorded")
    if not getattr(item, "artifact_sha256", None):
        problems.append("no artifact hash is recorded")
    return problems


def _source_hash_problem(item, requirement: SourceDeliverableRequirement) -> str | None:
    """A recorded source hash, when the artifact carries one, must match exactly."""
    recorded = _observed(item).get("source_document_sha256")
    if recorded and str(recorded).strip().lower() != requirement.source_document_sha256:
        return f"recorded source hash {recorded!r} does not match the inventory source"
    return None


def _text_problems(requirement: SourceDeliverableRequirement, primary_items,
                   cache: dict[int, str | None]) -> tuple[list[str], list[str]]:
    """(missing_needles, unreadable_details) over every primary connection drawing."""
    missing: list[str] = []
    unreadable: list[str] = []
    needles = tuple(_normalise_identity(item) for item in requirement.text_evidence)
    for item in primary_items:
        text = cache.get(id(item))
        if text is None:
            unreadable.append(f"{getattr(item, 'drawing_number', '?')} has no readable text")
            continue
        normalised = " ".join(text.split()).upper()
        absent = [needle for needle in needles if needle not in normalised]
        if absent:
            missing.append(
                f"{getattr(item, 'drawing_number', '?')} does not print {absent}")
    if not primary_items:
        return (["the package carries no primary connection drawing"], [])
    return missing, unreadable


# --------------------------------------------------------------------------------------
# Package identity checks (duplicate/mixed identities).
# --------------------------------------------------------------------------------------
def _duplicates(values: list[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for value in values:
        if value in seen and value not in duplicates:
            duplicates.append(value)
        seen.add(value)
    return duplicates


def _package_identity_problems(items, views) -> tuple[str, ...]:
    problems: list[str] = []
    item_numbers = [getattr(item, "drawing_number", "") for item in items]
    item_files = [getattr(item, "source_filename", "") for item in items]
    view_numbers = [getattr(view, "drawing_number", "") for view in views]
    view_files = [getattr(view, "filename", "") for view in views]

    for label, values in (
            ("item drawing number", item_numbers),
            ("item source filename", item_files),
            ("supplemental view drawing number", view_numbers),
            ("supplemental view filename", view_files)):
        duplicates = _duplicates(values)
        if duplicates:
            problems.append(f"duplicate {label}(s): {duplicates}")

    part_marks = [
        _normalise_identity(getattr(item, "piece_mark", None))
        for item in items if _is_single_part(item)
    ]
    duplicate_marks = _duplicates([mark for mark in part_marks if mark])
    if duplicate_marks:
        problems.append(f"duplicate single-part mark(s): {duplicate_marks}")

    primary_connections = [
        getattr(item, "connection_id", "")
        for item in items if _is_primary(item)
    ]
    duplicate_connections = _duplicates(
        [value for value in primary_connections if value])
    if duplicate_connections:
        problems.append(f"duplicate primary connection identity(ies): {duplicate_connections}")

    overlap_numbers = sorted(set(item_numbers) & set(view_numbers))
    if overlap_numbers:
        problems.append(
            f"drawing identity claimed by both an item and a supplemental view: "
            f"{overlap_numbers}")
    overlap_files = sorted(set(item_files) & set(view_files))
    if overlap_files:
        problems.append(
            f"filename claimed by both an item and a supplemental view: {overlap_files}")
    return tuple(problems)


# --------------------------------------------------------------------------------------
# The evaluator.
# --------------------------------------------------------------------------------------
def _not_evaluated() -> CoverageResult:
    return CoverageResult(
        inventory_id=None, project_id=None, source_document_sha256=None,
        drawing_number=None, revision=None,
        inventory_state=INVENTORY_UNVERIFIED, source_issue_status=SOURCE_ISSUE_UNVERIFIED,
        evaluated=False, results=(),
        source_identity_status=SOURCE_ISSUE_UNVERIFIED,
        source_applicability_status=SOURCE_ISSUE_UNVERIFIED,
        source_issue_note="no source-derived inventory was supplied",
        limitations=("no source-derived inventory was supplied",),
    )


def _requirement_result(
    requirement: SourceDeliverableRequirement,
    items,
    views,
    cache: dict[int, str | None],
) -> RequirementCoverage:
    if requirement.disposition == DISPOSITION_OUT_OF_SCOPE:
        return RequirementCoverage(
            requirement, NOT_APPLICABLE,
            detail=requirement.disposition_reason or "explicitly out of scope")
    if requirement.disposition == DISPOSITION_UNRESOLVED:
        return RequirementCoverage(
            requirement, UNVERIFIED,
            detail=requirement.disposition_reason or "requirement status is unresolved")

    if requirement.kind == REQUIREMENT_CONNECTION_VIEW:
        marker = requirement.package_match or requirement.identity
        matches = tuple(
            item for item in items
            if _is_primary(item) and (
                _contains_identity_token(getattr(item, "connection_id", None), marker)
                or _contains_identity_token(getattr(item, "source_filename", None), marker))
        )
        if not matches:
            return RequirementCoverage(
                requirement, MISSING,
                detail=f"no primary connection drawing matches {marker!r}")
        if len(matches) > 1:
            return RequirementCoverage(
                requirement, DUPLICATE,
                matched_identities=tuple(
                    str(getattr(item, "drawing_number", "?")) for item in matches),
                detail=f"{len(matches)} primary drawings claim {marker!r}")
        item = matches[0]
        problems = _item_problems(item)
        source_problem = _source_hash_problem(item, requirement)
        if source_problem:
            problems.append(source_problem)
        return RequirementCoverage(
            requirement, UNVERIFIED if problems else COVERED,
            matched_identities=(str(getattr(item, "drawing_number", "?")),),
            detail="; ".join(problems))

    if requirement.kind in (REQUIREMENT_PART_SHEET, REQUIREMENT_MATERIAL_LIST_ROW):
        mark = _normalise_identity(requirement.identity)
        matches = tuple(
            item for item in items
            if _is_single_part(item)
            and _normalise_identity(getattr(item, "piece_mark", None)) == mark
        )
        label = ("source material-list row" if requirement.kind == REQUIREMENT_MATERIAL_LIST_ROW
                 else "single-part sheet")
        if not matches:
            return RequirementCoverage(
                requirement, MISSING,
                detail=f"no {label} exists for mark {requirement.identity!r}")
        if len(matches) > 1:
            return RequirementCoverage(
                requirement, DUPLICATE,
                matched_identities=tuple(
                    str(getattr(item, "drawing_number", "?")) for item in matches),
                detail=f"{len(matches)} single-part sheets claim mark {requirement.identity!r}")
        item = matches[0]
        problems = _item_problems(item)
        source_problem = _source_hash_problem(item, requirement)
        if source_problem:
            problems.append(source_problem)
        if requirement.text_evidence:
            missing, unreadable = _text_problems(
                requirement, tuple(i for i in items if _is_primary(i)), cache)
            if unreadable:
                problems.extend(unreadable)
            elif missing:
                problems.extend(missing)
        return RequirementCoverage(
            requirement, UNVERIFIED if problems else COVERED,
            matched_identities=(str(getattr(item, "drawing_number", "?")),),
            detail="; ".join(problems))

    if requirement.kind == REQUIREMENT_SUPPLEMENTAL_VIEW:
        matches = tuple(
            view for view in views
            if str(getattr(view, "source_view", "")) == requirement.identity
        )
        if not matches:
            return RequirementCoverage(
                requirement, MISSING,
                detail=f"no supplemental source-reference view matches "
                       f"{requirement.identity!r}")
        if len(matches) > 1:
            return RequirementCoverage(
                requirement, DUPLICATE,
                matched_identities=tuple(
                    str(getattr(view, "drawing_number", "?")) for view in matches),
                detail=f"{len(matches)} supplemental views claim "
                       f"{requirement.identity!r}")
        view = matches[0]
        problems: list[str] = []
        if requirement.package_match and \
                getattr(view, "drawing_number", None) != requirement.package_match:
            problems.append(
                f"drawing number is {getattr(view, 'drawing_number', None)!r}, not "
                f"{requirement.package_match!r}")
        if getattr(view, "source_document_sha256", None) != requirement.source_document_sha256:
            problems.append("the pinned source SHA-256 is not recorded")
        if not getattr(view, "source_citation", None):
            problems.append("no source citation is recorded")
        if requirement.parent_assembly and \
                getattr(view, "parent_assembly", None) != requirement.parent_assembly:
            problems.append(
                f"parent assembly is {getattr(view, 'parent_assembly', None)!r}, not "
                f"{requirement.parent_assembly!r}")
        if getattr(view, "status", None) != PACKAGE_VIEW_STATUS_VERIFIED:
            problems.append(
                f"view status is {getattr(view, 'status', None)!r}, not "
                f"{PACKAGE_VIEW_STATUS_VERIFIED!r}")
        if not getattr(view, "artifact_sha256", None):
            problems.append("no artifact hash is recorded")
        return RequirementCoverage(
            requirement, UNVERIFIED if problems else COVERED,
            matched_identities=(str(getattr(view, "drawing_number", "?")),),
            detail="; ".join(problems))

    if requirement.kind == REQUIREMENT_NOTES:
        missing, unreadable = _text_problems(
            requirement, tuple(i for i in items if _is_primary(i)), cache)
        problems = [*unreadable, *missing]
        return RequirementCoverage(
            requirement, UNVERIFIED if unreadable else (MISSING if missing else COVERED),
            detail="; ".join(problems))

    if requirement.kind == REQUIREMENT_SOURCE_REVISION:
        primary = tuple(item for item in items if _is_primary(item))
        if not primary:
            return RequirementCoverage(
                requirement, MISSING,
                detail="the package carries no primary connection drawing to state the "
                       "source identity")
        missing_hash: list[str] = []
        mismatched_hash: list[str] = []
        for item in primary:
            recorded = _observed(item).get("source_document_sha256")
            if not recorded:
                missing_hash.append(str(getattr(item, "drawing_number", "?")))
            elif str(recorded).strip().lower() != requirement.source_document_sha256:
                mismatched_hash.append(
                    f"{getattr(item, 'drawing_number', '?')}:{recorded}")
        if missing_hash:
            return RequirementCoverage(
                requirement, UNVERIFIED,
                detail=f"primary drawing(s) state no SOURCE SHA-256: {missing_hash}")
        if mismatched_hash:
            return RequirementCoverage(
                requirement, UNVERIFIED,
                matched_identities=tuple(mismatched_hash),
                detail=f"observed source hash does not match "
                       f"{requirement.source_document_sha256}")

        observed: list[tuple[str, str]] = []
        missing_revision: list[str] = []
        for item in items:
            revision = _observed(item).get("revision")
            if not revision:
                missing_revision.append(str(getattr(item, "drawing_number", "?")))
            else:
                observed.append((str(getattr(item, "drawing_number", "?")), str(revision)))
        if not items:
            return RequirementCoverage(
                requirement, MISSING,
                detail="the package carries no fabrication artifacts to state a revision")
        if missing_revision:
            return RequirementCoverage(
                requirement, UNVERIFIED,
                detail=f"artifact(s) state no REV: {missing_revision}")
        unique = sorted({_normalise_identity(value) for _, value in observed})
        if len(unique) != 1:
            return RequirementCoverage(
                requirement, UNVERIFIED,
                matched_identities=tuple(f"{number}:{value}" for number, value in observed),
                detail=f"conflicting generated revisions: {unique}")
        if unique[0] != _normalise_identity(requirement.revision):
            return RequirementCoverage(
                requirement, UNVERIFIED,
                matched_identities=tuple(f"{number}:{value}" for number, value in observed),
                detail=f"generated revision {unique[0]!r} does not match source revision "
                       f"{requirement.revision!r}")
        return RequirementCoverage(
            requirement, COVERED,
            matched_identities=tuple(f"{number}:{value}" for number, value in observed))

    raise ValueError(f"unhandled requirement kind {requirement.kind!r}")


@dataclasses.dataclass(frozen=True)
class InventorySourceIssueResolution:
    """The source-issue status an inventory's exact issues resolve to.

    With no recorded decisions this is the inventory's own declared status, unchanged. With
    decisions, the ONE exact-scope resolver decides; the coverage gate still treats any
    limitation or unresolved item that remains as independent of the decision. Both package
    and project coverage consume this, so the two levels use the same rule.
    """
    status: str
    identity_status: str
    applicability_status: str
    note: str | None
    decision_applied: bool
    limitations: tuple[str, ...]


def resolve_inventory_source_issue(
    inventory: PackageInventory,
    *,
    source_issue_decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> InventorySourceIssueResolution:
    """Apply recorded source-issue decisions to THIS inventory's exact issues.

    No decision -> the inventory's declared status. A decision applies only when its
    project/drawing/revision matches and its issue identities exactly equal the inventory's;
    a decision that applied removes ONLY the source-issue limitation string, never any other
    limitation or unresolved item.
    """
    if not isinstance(inventory, PackageInventory):
        raise TypeError("inventory must be a PackageInventory.")
    decisions = tuple(source_issue_decisions)
    if not all(isinstance(decision, SourceIssueDecision) for decision in decisions):
        raise TypeError(
            "source_issue_decisions must contain SourceIssueDecision values.")

    if not decisions:
        return InventorySourceIssueResolution(
            status=inventory.resolved_source_issue_status,
            identity_status=inventory.source_identity_status,
            applicability_status=inventory.source_applicability_status,
            note=inventory.source_issue_note,
            decision_applied=False,
            limitations=inventory.limitations,
        )

    issues = tuple(inventory.source_issues) or (
        (inventory.source_issue,) if inventory.source_issue is not None else ())
    resolution = resolve_with_decisions(
        SourceIssueRegister(issues),
        project_id=inventory.project_id,
        drawing_number=inventory.drawing_number or "",
        pinned_issue=inventory.source_issue,
        issues=issues,
        decisions=decisions,
        source_set_revision=source_set_revision,
    )
    decision_applied = (
        resolution.status == SOURCE_ISSUE_CURRENT and resolution.decision is not None)
    limitations = inventory.limitations
    if decision_applied:
        limitations = tuple(
            item for item in limitations if item != inventory.source_issue_note)
    return InventorySourceIssueResolution(
        status=resolution.status,
        identity_status=resolution.identity_status,
        applicability_status=resolution.applicability_status,
        note=resolution.detail,
        decision_applied=decision_applied,
        limitations=limitations,
    )


def evaluate_package_coverage(
    package,
    inventory: PackageInventory | None,
    *,
    source_issue_decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> CoverageResult:
    """Compare one package with one explicit inventory. Read-only and deterministic.

    An absent inventory returns an UNVERIFIED, not-evaluated result. An inventory whose
    state is not COMPLETE can never return COVERED. No requirement is inferred.

    `source_issue_decisions` are RECORDED decisions. When supplied, the governing issue is
    resolved only when a decision's project/drawing/revision and exact issue identities match
    this inventory. A decision resolves the SOURCE ISSUE only: independent limitations and
    unresolved items still keep coverage UNVERIFIED. With no decisions the existing behaviour
    is unchanged.
    """
    if inventory is None:
        return _not_evaluated()
    if not isinstance(inventory, PackageInventory):
        raise TypeError(
            "inventory must be a PackageInventory or None (got "
            f"{type(inventory).__name__}).")
    if not isinstance(package, FabricationDrawingPackage):
        raise TypeError(
            "package must be the genuine FabricationDrawingPackage (got "
            f"{type(package).__name__}).")
    decisions = tuple(source_issue_decisions)
    if not all(isinstance(decision, SourceIssueDecision) for decision in decisions):
        raise TypeError(
            "source_issue_decisions must contain SourceIssueDecision values.")

    issued = resolve_inventory_source_issue(
        inventory,
        source_issue_decisions=decisions,
        source_set_revision=source_set_revision,
    )
    source_issue_status = issued.status
    source_issue_note = issued.note
    source_identity_status = issued.identity_status
    source_applicability_status = issued.applicability_status
    # The source-issue conflict limitation is resolved by a decision; every OTHER limitation
    # remains. Those remaining strings are what keep coverage UNVERIFIED.
    limitations = issued.limitations
    decision_applied = issued.decision_applied

    items = tuple(getattr(package, "items", ()) or ())
    views = tuple(getattr(package, "views", ()) or ())
    cache = _text_cache(items, views)
    results = tuple(
        _requirement_result(requirement, items, views, cache)
        for requirement in inventory.requirements
    )
    return CoverageResult(
        inventory_id=inventory.inventory_id,
        project_id=inventory.project_id,
        source_document_sha256=inventory.source_document_sha256,
        drawing_number=inventory.drawing_number,
        revision=inventory.revision,
        inventory_state=inventory.state,
        source_issue_status=source_issue_status,
        evaluated=True,
        results=results,
        source_identity_status=source_identity_status,
        source_applicability_status=source_applicability_status,
        source_issue_note=source_issue_note,
        unresolved_items=inventory.unresolved_items,
        package_identity_problems=_package_identity_problems(items, views),
        limitations=limitations,
        source_issue_decision_applied=decision_applied,
    )
