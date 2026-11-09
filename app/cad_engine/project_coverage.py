"""MILESTONE 16 (Stage 3) — PROJECT COVERAGE EVALUATOR.

WHAT THIS IS
============
A deterministic, read-only evaluator that composes:

  * `ProjectSourceSet` — what source documents/pages are known;
  * `ProjectDeliverableInventory` — what deliverables are explicitly required;
  * supplied `FabricationDrawingPackage` evidence and optional existing
    `CoverageResult` values;
  * explicit requirement-to-artifact links for requirements that are not
    imported from a single-scope `PackageInventory`.

It reports, per requirement, whether a generated artifact covers it, or why not.

WHAT IT NEVER DOES
==================
  * It does not discover files, query a database, call a network service or write anything.
  * It does not choose a source issue, revision, document or artifact by filename, page
    number, revision ordering, resemblance or recency.
  * It does not infer a material-list row is a component sheet.
  * It does not turn an uncovered/ambiguous/unverified/unresolved result into a project
    COMPLETE/VERIFIED state. There is deliberately no such status or property.

STATUS VOCABULARY
=================
  COVERED       required, explicit evidence, all known identity fields agree, the
                artifact is verified, and the source document/page/issue context is
                confirmed applicable and conflict-free.
  MISSING       required, but no qualifying evidence was supplied for it.
  UNVERIFIED    evidence/context was supplied but identity is missing, mismatched,
                duplicated, ambiguous, the artifact is not verified, or the source
                document/issue is not confirmed applicable.
  UNRESOLVED    the requirement itself is UNRESOLVED; it is never reported as covered.
  OUT_OF_SCOPE  the requirement itself is explicitly out of scope.

No fuzzy matching, no filename guessing, no page-number coincidence.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import (
    ARTIFACT_KIND_CONNECTION,
    ARTIFACT_KIND_SINGLE_PART,
    VERIFICATION_STATUS_VERIFIED,
)
from app.cad_engine.fabrication_package import FabricationDrawingPackage
from app.cad_engine.package_coverage import (
    COVERED as PACKAGE_COVERED,
    DISPOSITION_OUT_OF_SCOPE,
    DISPOSITION_UNRESOLVED,
    DUPLICATE as PACKAGE_DUPLICATE,
    INVENTORY_COMPLETE,
    MISSING as PACKAGE_MISSING,
    NOT_APPLICABLE as PACKAGE_NOT_APPLICABLE,
    UNVERIFIED as PACKAGE_UNVERIFIED,
    CoverageResult,
    InventorySourceIssueResolution,
    evaluate_package_coverage,
    resolve_inventory_source_issue,
)
from app.cad_engine.project_deliverable_inventory import (
    ProjectDeliverableInventory,
    ProjectDeliverableRequirement,
    ScopeLimitation,
    ScopedDeliverableInventory,
)
from app.cad_engine.project_source_set import (
    APPLICABILITY_CONFIRMED,
    DRAWING_NUMBER_AMBIGUOUS,
    DocumentLimitation,
    PAGE_PARSED,
    ProjectSourceSet,
)
from app.cad_engine.source_issue import (
    SOURCE_ISSUE_CURRENT,
    SourceIssueIdentity,
)
from app.cad_engine.source_issue_decisions import SourceIssueDecision

__all__ = [
    "COVERED", "MISSING", "UNVERIFIED", "UNRESOLVED", "OUT_OF_SCOPE",
    "COVERAGE_STATUSES",
    "ProjectPackageEvidence", "ArtifactEvidenceLink", "ProjectCoverageEvidence",
    "ProjectRequirementCoverage", "ScopeCoverageSummary", "ProjectCoverageResult",
    "evaluate_project_coverage",
]

COVERED = "COVERED"
MISSING = "MISSING"
UNVERIFIED = "UNVERIFIED"
UNRESOLVED = "UNRESOLVED"
OUT_OF_SCOPE = "OUT_OF_SCOPE"
COVERAGE_STATUSES = (COVERED, MISSING, UNVERIFIED, UNRESOLVED, OUT_OF_SCOPE)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _optional_sha(value: Any, name: str) -> str | None:
    if value is None:
        return None
    value = _text(value, name).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest.")
    return value


def _optional_page(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive int or None.")
    return value


@dataclasses.dataclass(frozen=True)
class ProjectPackageEvidence:
    """One explicitly linked generated package for one project inventory scope."""
    scope_id: str
    package: FabricationDrawingPackage
    coverage: CoverageResult | None = None
    source_issue: SourceIssueIdentity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scope_id", _text(self.scope_id, "scope_id"))
        if not isinstance(self.package, FabricationDrawingPackage):
            raise TypeError("package must be a FabricationDrawingPackage.")
        if self.coverage is not None and not isinstance(self.coverage, CoverageResult):
            raise TypeError("coverage must be a CoverageResult or None.")
        if self.source_issue is not None and not isinstance(
                self.source_issue, SourceIssueIdentity):
            raise TypeError("source_issue must be a SourceIssueIdentity or None.")


@dataclasses.dataclass(frozen=True)
class ArtifactEvidenceLink:
    """An explicit requirement -> package artifact link.

    The link names the artifact by its package drawing number and, where applicable, its
    exact piece mark/connection identity. It also carries the source identity the caller
    asserts for that artifact. The evaluator verifies the link against the actual package
    item and against the requirement; nothing is inferred from similarity.
    """
    requirement_id: str
    package_scope_id: str
    artifact_drawing_number: str
    citation: str
    artifact_kind: str | None = None
    piece_mark: str | None = None
    connection_id: str | None = None
    source_document_id: str | None = None
    source_document_sha256: str | None = None
    drawing_number: str | None = None
    revision: str | None = None
    source_page: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(
            self, "package_scope_id", _text(self.package_scope_id, "package_scope_id"))
        object.__setattr__(
            self, "artifact_drawing_number",
            _text(self.artifact_drawing_number, "artifact_drawing_number"))
        object.__setattr__(self, "citation", _text(self.citation, "citation"))
        if self.artifact_kind not in (
                None, ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART):
            raise ValueError(
                "artifact_kind must be None, 'CONNECTION' or 'SINGLE_PART' "
                f"(got {self.artifact_kind!r}).")
        object.__setattr__(
            self, "piece_mark", _optional_text(self.piece_mark, "piece_mark"))
        object.__setattr__(
            self, "connection_id", _optional_text(self.connection_id, "connection_id"))
        object.__setattr__(
            self, "source_document_id",
            _optional_text(self.source_document_id, "source_document_id"))
        object.__setattr__(
            self, "source_document_sha256",
            _optional_sha(self.source_document_sha256, "source_document_sha256"))
        object.__setattr__(
            self, "drawing_number", _optional_text(self.drawing_number, "drawing_number"))
        object.__setattr__(
            self, "revision", _optional_text(self.revision, "revision"))
        object.__setattr__(
            self, "source_page", _optional_page(self.source_page, "source_page"))


@dataclasses.dataclass(frozen=True)
class ProjectCoverageEvidence:
    """The explicitly supplied evidence set. No discovery is performed."""
    packages: tuple[ProjectPackageEvidence, ...] = ()
    links: tuple[ArtifactEvidenceLink, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.packages, tuple):
            raise TypeError("packages must be a tuple.")
        if not all(isinstance(item, ProjectPackageEvidence) for item in self.packages):
            raise TypeError("packages must contain ProjectPackageEvidence values.")
        scope_ids = [item.scope_id for item in self.packages]
        if len(set(scope_ids)) != len(scope_ids):
            raise ValueError("duplicate package evidence for one scope_id.")
        if not isinstance(self.links, tuple):
            raise TypeError("links must be a tuple.")
        if not all(isinstance(item, ArtifactEvidenceLink) for item in self.links):
            raise TypeError("links must contain ArtifactEvidenceLink values.")
        requirement_ids = [item.requirement_id for item in self.links]
        if len(set(requirement_ids)) != len(requirement_ids):
            raise ValueError("duplicate artifact evidence links for one requirement_id.")
        known_scopes = set(scope_ids)
        for link in self.links:
            if link.package_scope_id not in known_scopes:
                raise ValueError(
                    f"artifact link {link.requirement_id!r} names package scope "
                    f"{link.package_scope_id!r}, which was not supplied.")


@dataclasses.dataclass(frozen=True)
class ProjectRequirementCoverage:
    requirement_id: str
    kind: str
    identity: str
    disposition: str
    status: str
    source_document_id: str | None = None
    source_document_sha256: str | None = None
    drawing_number: str | None = None
    revision: str | None = None
    source_page: int | None = None
    source_issue_status: str | None = None
    scope_id: str | None = None
    matched_artifact_drawing_number: str | None = None
    matched_artifact_kind: str | None = None
    matched_piece_mark: str | None = None
    matched_connection_id: str | None = None
    matched_artifact_sha256: str | None = None
    detail: str = ""
    unresolved_conflicts: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in COVERAGE_STATUSES:
            raise ValueError(
                f"status must be one of {list(COVERAGE_STATUSES)} (got {self.status!r}).")

    def as_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "kind": self.kind,
            "identity": self.identity,
            "disposition": self.disposition,
            "status": self.status,
            "source_document_id": self.source_document_id,
            "source_document_sha256": self.source_document_sha256,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "source_page": self.source_page,
            "source_issue_status": self.source_issue_status,
            "scope_id": self.scope_id,
            "matched_artifact_drawing_number": self.matched_artifact_drawing_number,
            "matched_artifact_kind": self.matched_artifact_kind,
            "matched_piece_mark": self.matched_piece_mark,
            "matched_connection_id": self.matched_connection_id,
            "matched_artifact_sha256": self.matched_artifact_sha256,
            "detail": self.detail,
            "unresolved_conflicts": list(self.unresolved_conflicts),
            "limitations": list(self.limitations),
        }


@dataclasses.dataclass(frozen=True)
class ScopeCoverageSummary:
    scope_id: str
    inventory_id: str
    evidence_supplied: bool
    coverage_status: str | None
    source_issue_status: str
    requirement_count: int
    covered_count: int
    missing_count: int
    unverified_count: int
    unresolved_count: int
    out_of_scope_count: int
    #: True only when a valid recorded decision established this scope's source issue.
    source_issue_decision_applied: bool = False

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ProjectCoverageResult:
    project_id: str | None
    inventory_state: str
    results: tuple[ProjectRequirementCoverage, ...]
    scope_summaries: tuple[ScopeCoverageSummary, ...]
    source_document_count: int
    source_unconfirmed_documents: tuple[str, ...]
    source_page_ambiguities: tuple[dict[str, Any], ...]
    source_issue_conflicts: tuple[dict[str, Any], ...]
    #: Structured identities for the unconfirmed-document labels above. Preserved so a
    #: downstream typed view can cite the document id/hash when the source set knows it;
    #: the legacy label tuple is deliberately unchanged.
    source_unconfirmed_document_refs: tuple[dict[str, Any], ...] = ()
    #: Scopes whose source issue was established by a VALID exact-scope recorded decision.
    #: A decision never removes an independent limitation or a missing requirement.
    source_issue_decision_applied_scopes: tuple[str, ...] = ()
    #: The two limitation sources that are merged into `limitations`. Kept separately so
    #: provenance is not lost in the union; neither list changes the union or the gate.
    source_set_limitations: tuple[str, ...] = ()
    inventory_limitations: tuple[str, ...] = ()
    #: Limitations recorded by source documents and by scoped package inventories. These
    #: are separate from the free-text `limitations` channel above, so the original text
    #: and its supported identity survive without being collapsed into a text union.
    document_limitations: tuple[DocumentLimitation, ...] = ()
    scope_limitations: tuple[ScopeLimitation, ...] = ()
    limitations: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()

    @property
    def status_counts(self) -> dict[str, int]:
        return {status: sum(1 for result in self.results if result.status == status)
                for status in COVERAGE_STATUSES}

    @property
    def exact_problems(self) -> tuple[str, ...]:
        return tuple(
            f"{result.requirement_id}: {result.status} — {result.detail}"
            for result in self.results
            if result.status in (MISSING, UNVERIFIED, UNRESOLVED)
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "inventory_state": self.inventory_state,
            "status_counts": self.status_counts,
            "results": [result.as_dict() for result in self.results],
            "scope_summaries": [summary.as_dict() for summary in self.scope_summaries],
            "source_document_count": self.source_document_count,
            "source_unconfirmed_documents": list(self.source_unconfirmed_documents),
            "source_unconfirmed_document_refs": list(
                self.source_unconfirmed_document_refs),
            "source_issue_decision_applied_scopes": list(
                self.source_issue_decision_applied_scopes),
            "source_page_ambiguities": list(self.source_page_ambiguities),
            "source_issue_conflicts": list(self.source_issue_conflicts),
            "source_set_limitations": list(self.source_set_limitations),
            "inventory_limitations": list(self.inventory_limitations),
            "document_limitations": [
                entry.as_dict() for entry in self.document_limitations],
            "scope_limitations": [
                entry.as_dict() for entry in self.scope_limitations],
            "limitations": list(self.limitations),
            "ambiguities": list(self.ambiguities),
            "conflicts": list(self.conflicts),
            "exact_problems": list(self.exact_problems),
        }


# --------------------------------------------------------------------------------------
# Deterministic identity helpers.
# --------------------------------------------------------------------------------------
def _known_mismatch(
    requirement_value: Any, evidence_value: Any, label: str,
) -> str | None:
    """A mandatory agreement check when BOTH sides know a value."""
    if requirement_value is None:
        return None
    if evidence_value is None:
        return f"evidence does not state the requirement's {label}"
    if str(requirement_value) != str(evidence_value):
        return f"{label} mismatch: requirement {requirement_value!r}, evidence {evidence_value!r}"
    return None


def _source_issue_problem(
    drawing: str,
    source_set: ProjectSourceSet,
    *,
    decisions: Sequence[SourceIssueDecision],
    source_set_revision: int | None,
) -> str | None:
    """The source-issue condition for one drawing, after any recorded decisions.

    No decision -> the existing conflict behaviour, unchanged. A decision clears the
    condition ONLY when the ONE exact-scope resolver establishes this drawing's issue from
    the source set's exact issue identities. Stale, contradictory, UNRESOLVED, mismatched
    or out-of-scope decisions leave the condition in place.
    """
    if not any(conflict.drawing_number == drawing
               for conflict in source_set.issue_conflicts):
        return None
    conflict_message = (
        f"source issue conflict for drawing {drawing!r}; no governing issue is chosen")
    if not decisions:
        return conflict_message
    resolution = source_set.resolve_issue_with_decisions(
        drawing_number=drawing,
        decisions=decisions,
        source_set_revision=source_set_revision,
    )
    if resolution.resolved:
        return None
    return (
        f"source issue for drawing {drawing!r} is {resolution.status}: "
        f"{resolution.detail}")


def _source_set_problem(
    requirement: ProjectDeliverableRequirement,
    source_set: ProjectSourceSet,
    *,
    decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> str | None:
    """Return why the source set cannot support a COVERED result, or None."""
    drawings: list[str] = []
    if requirement.drawing_number is not None:
        drawings.append(requirement.drawing_number)
    if requirement.source_issue is not None \
            and requirement.source_issue.drawing_number not in drawings:
        drawings.append(requirement.source_issue.drawing_number)
    for drawing in drawings:
        problem = _source_issue_problem(
            drawing, source_set,
            decisions=decisions, source_set_revision=source_set_revision)
        if problem:
            return problem

    if requirement.source_document_sha256 is None \
            and requirement.source_document_id is None:
        return "the requirement carries no source document identity"
    candidates = tuple(
        document for document in source_set.documents
        if (requirement.source_document_sha256 is None
            or document.content_sha256 == requirement.source_document_sha256)
        and (requirement.source_document_id is None
             or document.document_id == requirement.source_document_id)
    )
    if not candidates:
        return "no source document matches the requirement's exact identity"
    if len(candidates) > 1:
        return (
            f"{len(candidates)} source documents match the requirement's identity; "
            "an ambiguous document is never chosen")
    document = candidates[0]
    if document.applicability_state != APPLICABILITY_CONFIRMED:
        return (
            f"source document {document.identity_label!r} is "
            f"{document.applicability_state}, not CONFIRMED_APPLICABLE")

    if requirement.source_page is not None or requirement.drawing_number is not None \
            or requirement.revision is not None:
        pages = tuple(
            page for page in document.pages
            if (requirement.source_page is None
                or page.page_number == requirement.source_page)
            and (requirement.drawing_number is None
                 or page.drawing_number == requirement.drawing_number)
            and (requirement.revision is None or page.revision == requirement.revision)
        )
        if not pages:
            return "no source page matches the requirement's drawing/revision/page"
        if all(page.parse_state != PAGE_PARSED for page in pages):
            return "the matching source page was not parsed"
        if any(page.drawing_number_state == DRAWING_NUMBER_AMBIGUOUS for page in pages):
            return "the matching source page drawing number is ambiguous"
    return None


def _item_by_drawing_number(package: FabricationDrawingPackage, number: str):
    return tuple(item for item in package.items if item.drawing_number == number)


def _artifact_problems(item, link: ArtifactEvidenceLink,
                       requirement: ProjectDeliverableRequirement) -> list[str]:
    problems: list[str] = []
    kind = getattr(item, "artifact_kind", None)
    if link.artifact_kind == ARTIFACT_KIND_SINGLE_PART:
        if kind != ARTIFACT_KIND_SINGLE_PART:
            problems.append(f"artifact kind is {kind!r}, not SINGLE_PART")
    elif link.artifact_kind == ARTIFACT_KIND_CONNECTION:
        if kind not in (None, ARTIFACT_KIND_CONNECTION):
            problems.append(f"artifact kind is {kind!r}, not CONNECTION")
    elif kind not in (None, ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART):
        problems.append(f"artifact kind is {kind!r}, not a recognized package kind")
    if link.piece_mark is not None \
            and getattr(item, "piece_mark", None) != link.piece_mark:
        problems.append(
            f"piece mark is {getattr(item, 'piece_mark', None)!r}, not "
            f"{link.piece_mark!r}")
    if link.connection_id is not None \
            and getattr(item, "connection_id", None) != link.connection_id:
        problems.append(
            f"connection id is {getattr(item, 'connection_id', None)!r}, not "
            f"{link.connection_id!r}")
    if getattr(item, "verification_status", None) != VERIFICATION_STATUS_VERIFIED:
        problems.append(
            f"artifact verification status is "
            f"{getattr(item, 'verification_status', None)!r}, not VERIFIED")
    if getattr(item, "dispatch_output_status", None) != OUTPUT_STATUS_GENERATED:
        problems.append(
            f"dispatch status is {getattr(item, 'dispatch_output_status', None)!r}, not "
            "GENERATED")
    if not getattr(item, "artifact_sha256", None):
        problems.append("artifact has no hash")

    observed = dict(getattr(item, "observed", ()) or ())
    recorded_hash = observed.get("source_document_sha256")
    if recorded_hash is not None and link.source_document_sha256 is not None \
            and str(recorded_hash).strip().lower() != link.source_document_sha256:
        problems.append("artifact source hash disagrees with the evidence link")
    recorded_revision = observed.get("revision")
    if recorded_revision is not None and link.revision is not None \
            and str(recorded_revision) != link.revision:
        problems.append("artifact revision disagrees with the evidence link")

    for requirement_value, link_value, label in (
            (requirement.source_document_sha256, link.source_document_sha256,
             "source document hash"),
            (requirement.source_document_id, link.source_document_id,
             "source document id"),
            (requirement.drawing_number, link.drawing_number, "drawing number"),
            (requirement.revision, link.revision, "revision"),
            (requirement.source_page, link.source_page, "source page")):
        mismatch = _known_mismatch(requirement_value, link_value, label)
        if mismatch:
            problems.append(mismatch)
    return problems


def _matched_item_details(item) -> dict[str, Any]:
    return {
        "matched_artifact_drawing_number": getattr(item, "drawing_number", None),
        "matched_artifact_kind": getattr(item, "artifact_kind", None),
        "matched_piece_mark": getattr(item, "piece_mark", None),
        "matched_connection_id": getattr(item, "connection_id", None),
        "matched_artifact_sha256": getattr(item, "artifact_sha256", None),
    }


def _base_result(
    requirement: ProjectDeliverableRequirement,
    status: str,
    detail: str,
    *,
    source_issue_status: str | None = None,
    matched: Mapping[str, Any] | None = None,
) -> ProjectRequirementCoverage:
    return ProjectRequirementCoverage(
        requirement_id=requirement.requirement_id,
        kind=requirement.kind,
        identity=requirement.identity,
        disposition=requirement.disposition,
        status=status,
        source_document_id=requirement.source_document_id,
        source_document_sha256=requirement.source_document_sha256,
        drawing_number=requirement.drawing_number,
        revision=requirement.revision,
        source_page=requirement.source_page,
        source_issue_status=source_issue_status,
        scope_id=requirement.scope_id,
        detail=detail,
        unresolved_conflicts=requirement.unresolved_conflicts,
        limitations=(),
        **(dict(matched or {})),
    )


def _result_for_imported(
    requirement: ProjectDeliverableRequirement,
    scope: ScopedDeliverableInventory,
    package_evidence: ProjectPackageEvidence | None,
    coverage: CoverageResult | None,
    source_set: ProjectSourceSet,
    source_issue: InventorySourceIssueResolution,
    *,
    decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> ProjectRequirementCoverage:
    if requirement.disposition == DISPOSITION_OUT_OF_SCOPE:
        return _base_result(
            requirement, OUT_OF_SCOPE, requirement.disposition_reason
            or "explicitly out of scope",
            source_issue_status=source_issue.status)
    if requirement.disposition == DISPOSITION_UNRESOLVED:
        return _base_result(
            requirement, UNRESOLVED, requirement.disposition_reason
            or "requirement is unresolved",
            source_issue_status=source_issue.status)
    if package_evidence is None:
        return _base_result(
            requirement, MISSING,
            "no generated package/coverage evidence was supplied for this scope",
            source_issue_status=source_issue.status)
    if coverage is None:
        return _base_result(
            requirement, UNVERIFIED,
            "scope evidence carries no package coverage result",
            source_issue_status=source_issue.status)
    package_result = coverage.by_requirement(requirement.requirement_id)
    if package_result is None:
        return _base_result(
            requirement, UNVERIFIED,
            "the supplied package coverage result has no entry for this requirement",
            source_issue_status=source_issue.status)
    mapped = {
        PACKAGE_MISSING: MISSING,
        PACKAGE_UNVERIFIED: UNVERIFIED,
        PACKAGE_DUPLICATE: UNVERIFIED,
        PACKAGE_NOT_APPLICABLE: OUT_OF_SCOPE,
        PACKAGE_COVERED: COVERED,
    }[package_result.status]
    if mapped != COVERED:
        return _base_result(
            requirement, mapped, package_result.detail
            or f"package coverage reported {package_result.status}",
            source_issue_status=source_issue.status)

    # A package-level COVERED is necessary but not sufficient at project level.
    problems: list[str] = []
    if scope.inventory.state != INVENTORY_COMPLETE:
        problems.append(
            f"scope inventory state is {scope.inventory.state}, not COMPLETE")
    if source_issue.status != SOURCE_ISSUE_CURRENT:
        problems.append(
            f"scope source issue is {source_issue.status}, not CURRENT")
    if source_issue.decision_applied:
        # A decision resolves the SOURCE ISSUE only. The same independent limitations and
        # unresolved items that keep package coverage UNVERIFIED keep the project result
        # UNVERIFIED; they are never erased by the decision.
        if source_issue.limitations:
            problems.append(
                "independent engineering limitations remain: "
                + "; ".join(source_issue.limitations))
        if scope.inventory.unresolved_items:
            problems.append(
                "unresolved engineering item(s) remain: "
                + ", ".join(item.item_id
                            for item in scope.inventory.unresolved_items))
    source_problem = _source_set_problem(
        requirement, source_set,
        decisions=decisions, source_set_revision=source_set_revision)
    if source_problem:
        problems.append(source_problem)
    if problems:
        return _base_result(
            requirement, UNVERIFIED, "; ".join(problems),
            source_issue_status=source_issue.status)

    matched: dict[str, Any] = {}
    identities = tuple(package_result.matched_identities)
    if len(identities) == 1:
        items = _item_by_drawing_number(
            package_evidence.package, identities[0])
        if len(items) == 1:
            matched = _matched_item_details(items[0])
    return _base_result(
        requirement, COVERED,
        "package coverage covered the requirement; source identity and issue context agree",
        source_issue_status=source_issue.status,
        matched=matched)


def _result_for_additional(
    requirement: ProjectDeliverableRequirement,
    link: ArtifactEvidenceLink | None,
    packages: Mapping[str, ProjectPackageEvidence],
    source_set: ProjectSourceSet,
    *,
    decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> ProjectRequirementCoverage:
    if requirement.disposition == DISPOSITION_OUT_OF_SCOPE:
        return _base_result(
            requirement, OUT_OF_SCOPE, requirement.disposition_reason
            or "explicitly out of scope")
    if requirement.disposition == DISPOSITION_UNRESOLVED:
        return _base_result(
            requirement, UNRESOLVED, requirement.disposition_reason
            or "requirement is unresolved")
    if link is None:
        return _base_result(
            requirement, MISSING,
            "no explicit artifact evidence link was supplied for this requirement")
    package_evidence = packages.get(link.package_scope_id)
    if package_evidence is None:
        return _base_result(
            requirement, UNVERIFIED,
            f"artifact link names unknown package scope {link.package_scope_id!r}")
    items = _item_by_drawing_number(
        package_evidence.package, link.artifact_drawing_number)
    if not items:
        return _base_result(
            requirement, UNVERIFIED,
            f"artifact {link.artifact_drawing_number!r} is not present in the linked package")
    if len(items) > 1:
        return _base_result(
            requirement, UNVERIFIED,
            f"{len(items)} package artifacts claim drawing number "
            f"{link.artifact_drawing_number!r}; no winner is chosen")
    item = items[0]
    problems = _artifact_problems(item, link, requirement)
    source_problem = _source_set_problem(
        requirement, source_set,
        decisions=decisions, source_set_revision=source_set_revision)
    if source_problem:
        problems.append(source_problem)
    if problems:
        return _base_result(
            requirement, UNVERIFIED, "; ".join(problems))
    return _base_result(
        requirement, COVERED,
        "explicit artifact link, artifact verification and source identity agree",
        matched=_matched_item_details(item))


def evaluate_project_coverage(
    source_set: ProjectSourceSet,
    inventory: ProjectDeliverableInventory,
    evidence: ProjectCoverageEvidence | None = None,
    *,
    source_issue_decisions: Sequence[SourceIssueDecision] = (),
    source_set_revision: int | None = None,
) -> ProjectCoverageResult:
    """Evaluate the project inventory against explicitly supplied package evidence.

    Read-only and deterministic. No source issue, document, revision or artifact is chosen.

    `source_issue_decisions` are RECORDED decisions, consumed by the SAME exact-scope
    resolver as package coverage. A valid decision resolves only the source-issue condition
    for its own project/drawing/revision/exact-issue set; independent limitations, unresolved
    items and missing package requirements still block. With no decisions the result is
    exactly what it was before.
    """
    if not isinstance(source_set, ProjectSourceSet):
        raise TypeError("source_set must be a ProjectSourceSet.")
    if not isinstance(inventory, ProjectDeliverableInventory):
        raise TypeError("inventory must be a ProjectDeliverableInventory.")
    evidence = evidence if evidence is not None else ProjectCoverageEvidence()
    if not isinstance(evidence, ProjectCoverageEvidence):
        raise TypeError("evidence must be a ProjectCoverageEvidence or None.")
    decisions = tuple(source_issue_decisions)
    if not all(isinstance(decision, SourceIssueDecision) for decision in decisions):
        raise TypeError(
            "source_issue_decisions must contain SourceIssueDecision values.")
    if source_set.project_id is not None and inventory.project_id is not None \
            and source_set.project_id != inventory.project_id:
        raise ValueError(
            "the source set and inventory name different projects; they are never "
            "combined into one coverage result.")

    scopes = {scope.scope_id: scope for scope in inventory.scopes}
    packages = {item.scope_id: item for item in evidence.packages}
    for package_evidence in evidence.packages:
        scope = scopes.get(package_evidence.scope_id)
        if scope is None:
            # A package may be supplied solely as the target of explicit artifact links;
            # it has no inventory scope to evaluate. It may not carry a coverage result,
            # because there is no inventory to hold that result to.
            if package_evidence.coverage is not None:
                raise ValueError(
                    f"package evidence scope {package_evidence.scope_id!r} carries a "
                    "coverage result but is not a scope of the supplied project inventory")
            continue
        if package_evidence.coverage is not None \
                and package_evidence.coverage.inventory_id != scope.inventory.inventory_id:
            raise ValueError(
                f"package evidence scope {package_evidence.scope_id!r} carries coverage "
                f"for inventory {package_evidence.coverage.inventory_id!r}, not "
                f"{scope.inventory.inventory_id!r}")

    # The SAME resolver package coverage uses, applied to each scope's own exact issues.
    scope_source_issue: dict[str, InventorySourceIssueResolution] = {
        scope.scope_id: resolve_inventory_source_issue(
            scope.inventory,
            source_issue_decisions=decisions,
            source_set_revision=source_set_revision,
        )
        for scope in inventory.scopes
    }
    scope_coverage: dict[str, tuple[ProjectPackageEvidence | None, CoverageResult | None]] = {}
    for scope in inventory.scopes:
        package_evidence = packages.get(scope.scope_id)
        if package_evidence is None:
            scope_coverage[scope.scope_id] = (None, None)
        elif package_evidence.coverage is not None:
            scope_coverage[scope.scope_id] = (package_evidence, package_evidence.coverage)
        else:
            scope_coverage[scope.scope_id] = (
                package_evidence,
                evaluate_package_coverage(
                    package_evidence.package, scope.inventory,
                    source_issue_decisions=decisions,
                    source_set_revision=source_set_revision,
                ),
            )

    links = {link.requirement_id: link for link in evidence.links}
    results: list[ProjectRequirementCoverage] = []
    ordered_requirements = sorted(
        inventory.requirements,
        key=lambda requirement: (requirement.scope_id or "", requirement.requirement_id),
    )
    for requirement in ordered_requirements:
        if requirement.imported_from_inventory is not None:
            scope = scopes.get(requirement.scope_id or "")
            if scope is None:
                results.append(_base_result(
                    requirement, UNVERIFIED,
                    "imported requirement names a scope that is not in the inventory"))
                continue
            package_evidence, coverage = scope_coverage[scope.scope_id]
            results.append(_result_for_imported(
                requirement, scope, package_evidence, coverage, source_set,
                scope_source_issue[scope.scope_id],
                decisions=decisions, source_set_revision=source_set_revision))
        else:
            results.append(_result_for_additional(
                requirement, links.get(requirement.requirement_id), packages, source_set,
                decisions=decisions, source_set_revision=source_set_revision))

    scope_summaries: list[ScopeCoverageSummary] = []
    for scope in sorted(inventory.scopes, key=lambda item: item.scope_id):
        package_evidence, coverage = scope_coverage[scope.scope_id]
        scope_results = tuple(
            result for result in results
            if result.requirement_id in {
                requirement.requirement_id for requirement in scope.inventory.requirements
            })
        scope_summaries.append(ScopeCoverageSummary(
            scope_id=scope.scope_id,
            inventory_id=scope.inventory.inventory_id,
            evidence_supplied=package_evidence is not None,
            coverage_status=None if coverage is None else coverage.status,
            source_issue_status=scope_source_issue[scope.scope_id].status,
            requirement_count=len(scope_results),
            covered_count=sum(result.status == COVERED for result in scope_results),
            missing_count=sum(result.status == MISSING for result in scope_results),
            unverified_count=sum(result.status == UNVERIFIED for result in scope_results),
            unresolved_count=sum(result.status == UNRESOLVED for result in scope_results),
            out_of_scope_count=sum(result.status == OUT_OF_SCOPE for result in scope_results),
            source_issue_decision_applied=(
                scope_source_issue[scope.scope_id].decision_applied),
        ))

    source_page_ambiguities = tuple(
        sorted(
            (ambiguity.as_dict() for ambiguity in source_set.page_ambiguities),
            key=lambda item: (
                item.get("document_id") or "",
                item.get("content_sha256") or "",
                item.get("page_number") or 0,
                item.get("reason") or "",
            ),
        )
    )
    source_issue_conflicts = tuple(
        sorted(
            (conflict.as_dict() for conflict in source_set.issue_conflicts),
            key=lambda item: item.get("drawing_number") or "",
        )
    )
    unconfirmed_refs = tuple(
        sorted(
            (
                {
                    "label": document.identity_label,
                    "document_id": document.document_id,
                    "content_sha256": document.content_sha256,
                    "file_name": document.file_name,
                    "role": document.role,
                    "applicability_state": document.applicability_state,
                }
                for document in source_set.unconfirmed_documents
            ),
            key=lambda item: (
                item["label"],
                item["document_id"] or "",
                item["content_sha256"] or "",
            ),
        )
    )
    return ProjectCoverageResult(
        project_id=inventory.project_id,
        inventory_state=inventory.inventory_state,
        results=tuple(results),
        scope_summaries=tuple(scope_summaries),
        source_document_count=len(source_set.documents),
        source_unconfirmed_documents=tuple(sorted(
            document.identity_label for document in source_set.unconfirmed_documents)),
        source_unconfirmed_document_refs=unconfirmed_refs,
        source_issue_decision_applied_scopes=tuple(
            scope.scope_id for scope in inventory.scopes
            if scope_source_issue[scope.scope_id].decision_applied),
        source_page_ambiguities=source_page_ambiguities,
        source_issue_conflicts=source_issue_conflicts,
        source_set_limitations=tuple(sorted(set(source_set.limitations))),
        inventory_limitations=tuple(sorted(set(inventory.limitations))),
        document_limitations=source_set.document_limitations,
        scope_limitations=inventory.scope_limitations,
        limitations=tuple(sorted(set(source_set.limitations) | set(inventory.limitations))),
        ambiguities=tuple(sorted(
            set(source_set.ambiguities) | set(inventory.ambiguities))),
        conflicts=tuple(sorted(set(source_set.conflicts) | set(inventory.conflicts))),
    )
