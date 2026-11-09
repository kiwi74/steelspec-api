"""MILESTONE 16 (Stage 2) — PROJECT DELIVERABLE INVENTORY.

WHAT THIS IS
============
A deterministic, read-only collection of explicitly scoped deliverable requirements for a
project. It composes existing single-document `PackageInventory` values and adds only the
requirements the supplied source evidence directly supports.

It does NOT decide project completeness, evaluate coverage, verify generated artifacts,
choose a source issue, or treat a discovered document as applicable. Those are separate
layers. `PROJECT_INVENTORY_PRESENT` means only "requirements were recorded"; it is never a
COMPLETE/VERIFIED claim.

REQUIREMENT SOURCES
===================
  1. An existing `PackageInventory` scope — each of its requirements is imported with the
     scope id, inventory id, source issue and exact source identity.
  2. Explicit assembly-schedule rows — an assembly-member relationship is REQUIRED only
     when the source says the membership is EXPLICIT and nothing unresolved remains;
     otherwise it is UNRESOLVED.
  3. Explicit material-list rows — a row is REQUIRED only when the caller separately
     establishes that the mark requires a component sheet. Without that evidence the row
     is UNRESOLVED; a material-list row never silently becomes a sheet requirement.
  4. Page-level drawing identities — a DRAWING_SHEET requirement is REQUIRED only for a
     parsed page with a present, unambiguous drawing number. Missing/ambiguous labels and
     parse failures are UNRESOLVED with their evidence.

No row, conflict, ambiguity or unresolved requirement is silently dropped. Requirement
ids are global to the project inventory and duplicates are refused.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.assembly_membership import ASSEMBLY_MEMBERSHIP_EXPLICIT
from app.cad_engine.package_coverage import (
    DISPOSITION_REQUIRED,
    DISPOSITION_UNRESOLVED,
    DISPOSITIONS,
    INVENTORY_COMPLETE,
    REQUIREMENT_CONNECTION_VIEW,
    REQUIREMENT_MATERIAL_LIST_ROW,
    REQUIREMENT_NOTES,
    REQUIREMENT_PART_SHEET,
    REQUIREMENT_SOURCE_REVISION,
    REQUIREMENT_SUPPLEMENTAL_VIEW,
    PackageInventory,
)
from app.cad_engine.project_source_set import (
    DRAWING_NUMBER_AMBIGUOUS,
    DRAWING_NUMBER_PRESENT,
    PAGE_PARSED,
    SourcePageIdentity,
)
from app.cad_engine.source_issue import (
    SOURCE_ISSUE_CURRENT,
    SourceIssueIdentity,
)

__all__ = [
    "KIND_DRAWING_SHEET", "KIND_CONNECTION_VIEW", "KIND_PART_SHEET",
    "KIND_MATERIAL_LIST_ROW", "KIND_ASSEMBLY_MEMBER", "KIND_ASSEMBLY_SCHEDULE",
    "KIND_SUPPLEMENTAL_VIEW", "KIND_NOTES", "KIND_SOURCE_REVISION",
    "PROJECT_REQUIREMENT_KINDS",
    "PROJECT_INVENTORY_EMPTY", "PROJECT_INVENTORY_PARTIAL", "PROJECT_INVENTORY_PRESENT",
    "PROJECT_INVENTORY_STATES",
    "SCOPE_LIMITATION_PACKAGE_INVENTORY", "SCOPE_LIMITATION_SCOPE",
    "SCOPE_LIMITATION_SOURCES",
    "ProjectDeliverableRequirement", "ScopedDeliverableInventory",
    "ScopeLimitation", "ProjectDeliverableInventory",
    "assembly_member_requirements_from_rows", "material_list_requirements_from_rows",
    "drawing_sheet_requirements_from_pages",
]

KIND_DRAWING_SHEET = "DRAWING_SHEET"
KIND_CONNECTION_VIEW = REQUIREMENT_CONNECTION_VIEW
KIND_PART_SHEET = REQUIREMENT_PART_SHEET
KIND_MATERIAL_LIST_ROW = REQUIREMENT_MATERIAL_LIST_ROW
KIND_ASSEMBLY_MEMBER = "ASSEMBLY_MEMBER"
KIND_ASSEMBLY_SCHEDULE = "ASSEMBLY_SCHEDULE"
KIND_SUPPLEMENTAL_VIEW = REQUIREMENT_SUPPLEMENTAL_VIEW
KIND_NOTES = REQUIREMENT_NOTES
KIND_SOURCE_REVISION = REQUIREMENT_SOURCE_REVISION

PROJECT_REQUIREMENT_KINDS = (
    KIND_DRAWING_SHEET, KIND_CONNECTION_VIEW, KIND_PART_SHEET,
    KIND_MATERIAL_LIST_ROW, KIND_ASSEMBLY_MEMBER, KIND_ASSEMBLY_SCHEDULE,
    KIND_SUPPLEMENTAL_VIEW, KIND_NOTES, KIND_SOURCE_REVISION,
)

PROJECT_INVENTORY_EMPTY = "EMPTY"
PROJECT_INVENTORY_PARTIAL = "PARTIAL"
PROJECT_INVENTORY_PRESENT = "PRESENT"
PROJECT_INVENTORY_STATES = (
    PROJECT_INVENTORY_EMPTY, PROJECT_INVENTORY_PARTIAL, PROJECT_INVENTORY_PRESENT,
)

#: A limitation recorded by the wrapped `PackageInventory` itself.
SCOPE_LIMITATION_PACKAGE_INVENTORY = "PACKAGE_INVENTORY"
#: A limitation recorded by the project scope that wraps the package inventory.
SCOPE_LIMITATION_SCOPE = "SCOPE"
SCOPE_LIMITATION_SOURCES = (
    SCOPE_LIMITATION_PACKAGE_INVENTORY, SCOPE_LIMITATION_SCOPE,
)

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


def _tuple_of_text(values: tuple[str, ...], name: str) -> tuple[str, ...]:
    if not isinstance(values, tuple):
        raise TypeError(f"{name} must be a tuple of strings.")
    return tuple(_text(value, name) for value in values)


def _optional_page(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive int or None.")
    return value


def _text_tuple(value: Any, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list or tuple of strings.")
    return tuple(_text(item, name) for item in value)


@dataclasses.dataclass(frozen=True)
class ProjectDeliverableRequirement:
    """One project-level deliverable requirement, with its source evidence.

    `imported_from_inventory` is set exactly when the requirement came from an existing
    single-document `PackageInventory`; it keeps that traceability. Additional
    evidence-derived requirements leave it None and carry their own `scope_id`.
    `disposition` is a requirement decision, not a coverage result; coverage is evaluated
    later and is deliberately absent here.
    """
    requirement_id: str
    kind: str
    identity: str
    citation: str
    disposition: str = DISPOSITION_REQUIRED
    disposition_reason: str | None = None
    source_document_sha256: str | None = None
    source_document_id: str | None = None
    source_issue: SourceIssueIdentity | None = None
    drawing_number: str | None = None
    revision: str | None = None
    source_page: int | None = None
    package_match: str | None = None
    parent_assembly: str | None = None
    text_evidence: tuple[str, ...] = ()
    scope_id: str | None = None
    imported_from_inventory: str | None = None
    unresolved_conflicts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        if self.kind not in PROJECT_REQUIREMENT_KINDS:
            raise ValueError(
                f"kind must be one of {list(PROJECT_REQUIREMENT_KINDS)} "
                f"(got {self.kind!r}).")
        object.__setattr__(self, "identity", _text(self.identity, "identity"))
        object.__setattr__(self, "citation", _text(self.citation, "citation"))
        if self.disposition not in DISPOSITIONS:
            raise ValueError(
                f"disposition must be one of {list(DISPOSITIONS)} "
                f"(got {self.disposition!r}).")
        object.__setattr__(
            self, "disposition_reason",
            _optional_text(self.disposition_reason, "disposition_reason"))
        if self.disposition != DISPOSITION_REQUIRED and self.disposition_reason is None:
            raise ValueError(
                "a non-REQUIRED disposition requires a stated disposition_reason.")
        object.__setattr__(
            self, "source_document_sha256",
            _optional_sha(self.source_document_sha256, "source_document_sha256"))
        object.__setattr__(
            self, "source_document_id",
            _optional_text(self.source_document_id, "source_document_id"))
        if self.source_issue is not None and not isinstance(
                self.source_issue, SourceIssueIdentity):
            raise TypeError("source_issue must be a SourceIssueIdentity or None.")
        object.__setattr__(
            self, "drawing_number", _optional_text(self.drawing_number, "drawing_number"))
        object.__setattr__(
            self, "revision", _optional_text(self.revision, "revision"))
        object.__setattr__(
            self, "source_page", _optional_page(self.source_page, "source_page"))
        object.__setattr__(
            self, "package_match", _optional_text(self.package_match, "package_match"))
        object.__setattr__(
            self, "parent_assembly",
            _optional_text(self.parent_assembly, "parent_assembly"))
        object.__setattr__(
            self, "text_evidence", _tuple_of_text(self.text_evidence, "text_evidence"))
        object.__setattr__(self, "scope_id", _optional_text(self.scope_id, "scope_id"))
        object.__setattr__(
            self, "imported_from_inventory",
            _optional_text(self.imported_from_inventory, "imported_from_inventory"))
        object.__setattr__(
            self, "unresolved_conflicts",
            _tuple_of_text(self.unresolved_conflicts, "unresolved_conflicts"))

        if self.source_issue is not None:
            if self.source_document_sha256 is not None \
                    and self.source_issue.document_sha256 != self.source_document_sha256:
                raise ValueError(
                    "the requirement and its source issue cite different source documents.")
            if self.drawing_number is not None \
                    and self.source_issue.drawing_number != self.drawing_number:
                raise ValueError(
                    "the requirement and its source issue cite different drawing numbers.")
            if self.revision is not None and self.source_issue.revision is not None \
                    and self.source_issue.revision != self.revision:
                raise ValueError(
                    "the requirement and its source issue cite different revisions.")

    @property
    def is_required(self) -> bool:
        return self.disposition == DISPOSITION_REQUIRED

    @property
    def is_unresolved(self) -> bool:
        return self.disposition == DISPOSITION_UNRESOLVED

    @property
    def is_out_of_scope(self) -> bool:
        return self.disposition == DISPOSITION_OUT_OF_SCOPE

    def as_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "kind": self.kind,
            "identity": self.identity,
            "citation": self.citation,
            "disposition": self.disposition,
            "disposition_reason": self.disposition_reason,
            "source_document_sha256": self.source_document_sha256,
            "source_document_id": self.source_document_id,
            "source_issue": (
                {
                    "document_sha256": self.source_issue.document_sha256,
                    "drawing_number": self.source_issue.drawing_number,
                    "revision": self.source_issue.revision,
                    "issue_status": self.source_issue.issue_status,
                    "citation": self.source_issue.citation,
                }
                if self.source_issue is not None else None),
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "source_page": self.source_page,
            "package_match": self.package_match,
            "parent_assembly": self.parent_assembly,
            "text_evidence": list(self.text_evidence),
            "scope_id": self.scope_id,
            "imported_from_inventory": self.imported_from_inventory,
            "unresolved_conflicts": list(self.unresolved_conflicts),
        }


@dataclasses.dataclass(frozen=True)
class ScopedDeliverableInventory:
    """One explicitly scoped existing `PackageInventory`, with its source document/conflicts.

    The inventory's own single-document validation is unchanged. This wrapper only adds the
    project-level scope id, source document id when known, and any unresolved conflicts
    that must survive composition.
    """
    scope_id: str
    inventory: PackageInventory
    source_document_id: str | None = None
    unresolved_conflicts: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "scope_id", _text(self.scope_id, "scope_id"))
        if not isinstance(self.inventory, PackageInventory):
            raise TypeError("inventory must be a PackageInventory.")
        object.__setattr__(
            self, "source_document_id",
            _optional_text(self.source_document_id, "source_document_id"))
        object.__setattr__(
            self, "unresolved_conflicts",
            _tuple_of_text(self.unresolved_conflicts, "unresolved_conflicts"))
        object.__setattr__(
            self, "limitations", _tuple_of_text(self.limitations, "limitations"))

    @property
    def requirements(self) -> tuple[ProjectDeliverableRequirement, ...]:
        """Every inventory requirement, imported with this scope's traceability."""
        return tuple(
            ProjectDeliverableRequirement(
                requirement_id=requirement.requirement_id,
                kind=requirement.kind,
                identity=requirement.identity,
                citation=requirement.citation,
                disposition=requirement.disposition,
                disposition_reason=requirement.disposition_reason,
                source_document_sha256=requirement.source_document_sha256,
                source_document_id=self.source_document_id,
                source_issue=self.inventory.source_issue,
                drawing_number=requirement.drawing_number,
                revision=requirement.revision,
                source_page=requirement.source_page,
                package_match=requirement.package_match,
                parent_assembly=requirement.parent_assembly,
                text_evidence=requirement.text_evidence,
                scope_id=self.scope_id,
                imported_from_inventory=self.inventory.inventory_id,
                unresolved_conflicts=self.unresolved_conflicts,
            )
            for requirement in self.inventory.requirements
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "scope_id": self.scope_id,
            "inventory_id": self.inventory.inventory_id,
            "source_document_id": self.source_document_id,
            "source_document_sha256": self.inventory.source_document_sha256,
            "drawing_number": self.inventory.drawing_number,
            "revision": self.inventory.revision,
            "inventory_state": self.inventory.state,
            "source_issue_status": self.inventory.resolved_source_issue_status,
            "source_identity_status": self.inventory.source_identity_status,
            "source_applicability_status": self.inventory.source_applicability_status,
            "requirement_ids": [requirement.requirement_id
                                for requirement in self.inventory.requirements],
            "unresolved_conflicts": list(self.unresolved_conflicts),
            "limitations": list(self.limitations),
            "inventory_limitations": list(self.inventory.limitations),
        }


@dataclasses.dataclass(frozen=True)
class ScopeLimitation:
    """One limitation recorded at a scoped package-inventory boundary.

    `producer` distinguishes the wrapped `PackageInventory`'s own limitation from a
    project-scope annotation. They are separate facts even when their text matches.
    `source_document_id` is the scope's asserted document id; the hash is the package
    inventory's exact source hash. Neither is inferred.
    """
    text: str
    producer: str
    scope_id: str
    inventory_id: str
    source_document_id: str | None = None
    source_document_sha256: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", _text(self.text, "text"))
        if self.producer not in SCOPE_LIMITATION_SOURCES:
            raise ValueError(
                f"producer must be one of {list(SCOPE_LIMITATION_SOURCES)} "
                f"(got {self.producer!r}).")
        object.__setattr__(self, "scope_id", _text(self.scope_id, "scope_id"))
        object.__setattr__(
            self, "inventory_id", _text(self.inventory_id, "inventory_id"))
        object.__setattr__(
            self, "source_document_id",
            _optional_text(self.source_document_id, "source_document_id"))
        object.__setattr__(
            self, "source_document_sha256",
            _optional_sha(self.source_document_sha256, "source_document_sha256"))
        if self.source_document_id is None and self.source_document_sha256 is None:
            raise ValueError(
                "a scope limitation must cite its source document identity.")

    @property
    def identity_key(self) -> tuple[str, str, str, str | None, str | None, str]:
        return (
            self.scope_id, self.producer, self.inventory_id,
            self.source_document_id, self.source_document_sha256, self.text,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "producer": self.producer,
            "scope_id": self.scope_id,
            "inventory_id": self.inventory_id,
            "source_document_id": self.source_document_id,
            "source_document_sha256": self.source_document_sha256,
        }


@dataclasses.dataclass(frozen=True)
class ProjectDeliverableInventory:
    """The project's composed deliverable requirements. Not a completeness decision.

    `inventory_state` is structural only: EMPTY, PARTIAL or PRESENT. PRESENT never means
    COMPLETE or VERIFIED; that belongs to the project coverage aggregator.
    """
    project_id: str | None
    scopes: tuple[ScopedDeliverableInventory, ...]
    additional_requirements: tuple[ProjectDeliverableRequirement, ...] = ()
    limitations: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "project_id", _optional_text(self.project_id, "project_id"))
        if not isinstance(self.scopes, tuple):
            raise TypeError("scopes must be a tuple.")
        if not all(isinstance(scope, ScopedDeliverableInventory) for scope in self.scopes):
            raise TypeError("scopes must contain ScopedDeliverableInventory values.")
        scope_ids = [scope.scope_id for scope in self.scopes]
        if len(set(scope_ids)) != len(scope_ids):
            raise ValueError("scope_id values must be unique within a project inventory.")
        if not isinstance(self.additional_requirements, tuple):
            raise TypeError("additional_requirements must be a tuple.")
        if not all(isinstance(requirement, ProjectDeliverableRequirement)
                   for requirement in self.additional_requirements):
            raise TypeError(
                "additional_requirements must contain ProjectDeliverableRequirement values.")
        object.__setattr__(
            self, "limitations", _tuple_of_text(self.limitations, "limitations"))
        object.__setattr__(
            self, "ambiguities", _tuple_of_text(self.ambiguities, "ambiguities"))
        object.__setattr__(
            self, "conflicts", _tuple_of_text(self.conflicts, "conflicts"))

        requirement_ids = [requirement.requirement_id for requirement in self.requirements]
        duplicates = sorted({
            requirement_id for requirement_id in requirement_ids
            if requirement_ids.count(requirement_id) > 1
        })
        if duplicates:
            raise ValueError(
                "duplicate requirement_id values across project scopes: "
                + ", ".join(duplicates))

    @property
    def requirements(self) -> tuple[ProjectDeliverableRequirement, ...]:
        imported = tuple(
            requirement for scope in self.scopes for requirement in scope.requirements)
        return imported + self.additional_requirements

    @property
    def requirements_by_id(self) -> dict[str, ProjectDeliverableRequirement]:
        return {requirement.requirement_id: requirement for requirement in self.requirements}

    def by_requirement(self, requirement_id: str) -> ProjectDeliverableRequirement | None:
        return self.requirements_by_id.get(requirement_id)

    def scope_for(self, requirement_id: str) -> ScopedDeliverableInventory | None:
        return next(
            (scope for scope in self.scopes
             if any(requirement.requirement_id == requirement_id
                    for requirement in scope.inventory.requirements)),
            None)

    @property
    def unresolved_requirements(self) -> tuple[ProjectDeliverableRequirement, ...]:
        return tuple(requirement for requirement in self.requirements
                     if requirement.disposition != DISPOSITION_REQUIRED)

    @property
    def material_list_rows(self) -> tuple[ProjectDeliverableRequirement, ...]:
        return tuple(requirement for requirement in self.requirements
                     if requirement.kind == KIND_MATERIAL_LIST_ROW)

    @property
    def assembly_members(self) -> tuple[ProjectDeliverableRequirement, ...]:
        return tuple(requirement for requirement in self.requirements
                     if requirement.kind == KIND_ASSEMBLY_MEMBER)

    @property
    def scope_limitations(self) -> tuple[ScopeLimitation, ...]:
        """Every limitation recorded at a scope/package-inventory boundary.

        Deduplication is exact and scoped: the same text from two scopes, or from the
        PackageInventory and the scope annotation, remains two separate limitations.
        """
        entries: list[ScopeLimitation] = []
        seen: set[tuple[str, str, str, str | None, str | None, str]] = set()
        for scope in self.scopes:
            for producer, texts in (
                (SCOPE_LIMITATION_PACKAGE_INVENTORY, scope.inventory.limitations),
                (SCOPE_LIMITATION_SCOPE, scope.limitations),
            ):
                for text in texts:
                    entry = ScopeLimitation(
                        text=text,
                        producer=producer,
                        scope_id=scope.scope_id,
                        inventory_id=scope.inventory.inventory_id,
                        source_document_id=scope.source_document_id,
                        source_document_sha256=scope.inventory.source_document_sha256,
                    )
                    if entry.identity_key in seen:
                        continue
                    seen.add(entry.identity_key)
                    entries.append(entry)
        return tuple(sorted(entries, key=lambda item: (
            item.scope_id, item.producer, item.inventory_id,
            item.source_document_id or "", item.source_document_sha256 or "",
            item.text)))

    @property
    def duplicate_requirement_ids(self) -> tuple[str, ...]:
        # Construction refuses duplicates; this remains as an explicit empty fact.
        return ()

    @property
    def inventory_state(self) -> str:
        if not self.scopes and not self.additional_requirements:
            return PROJECT_INVENTORY_EMPTY
        partial = (
            bool(self.ambiguities)
            or bool(self.conflicts)
            or any(requirement.disposition != DISPOSITION_REQUIRED
                   for requirement in self.requirements)
            or any(scope.inventory.state != INVENTORY_COMPLETE for scope in self.scopes)
            or any(scope.inventory.resolved_source_issue_status != SOURCE_ISSUE_CURRENT
                   for scope in self.scopes)
            or any(scope.unresolved_conflicts for scope in self.scopes)
        )
        return PROJECT_INVENTORY_PARTIAL if partial else PROJECT_INVENTORY_PRESENT

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "inventory_state": self.inventory_state,
            "inventory_state_meaning": (
                "EMPTY/PARTIAL/PRESENT are structural inventory states only; "
                "PRESENT is not COMPLETE or VERIFIED."),
            "scopes": [scope.as_dict() for scope in self.scopes],
            "requirements": [requirement.as_dict() for requirement in self.requirements],
            "unresolved_requirement_ids": [
                requirement.requirement_id for requirement in self.unresolved_requirements],
            "material_list_row_ids": [
                requirement.requirement_id for requirement in self.material_list_rows],
            "assembly_member_ids": [
                requirement.requirement_id for requirement in self.assembly_members],
            "scope_limitations": [
                entry.as_dict() for entry in self.scope_limitations],
            "limitations": list(self.limitations),
            "ambiguities": list(self.ambiguities),
            "conflicts": list(self.conflicts),
        }


# --------------------------------------------------------------------------------------
# Evidence-derived requirements — conservative, explicit-only helpers.
# --------------------------------------------------------------------------------------
def _source_page(row: Mapping[str, Any]) -> int | None:
    value = row.get("source_page")
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("source_page must be a positive int when present.")
    return value


def _row_citation(row: Mapping[str, Any], *, scope_id: str) -> str:
    reference = row.get("source_reference")
    if isinstance(reference, str) and reference.strip():
        return reference
    statements = row.get("statements")
    if isinstance(statements, (list, tuple)) and statements:
        first = statements[0]
        if isinstance(first, str) and first.strip():
            return first
    raise ValueError(
        f"row in scope {scope_id!r} carries no source_reference or statement; "
        "a requirement is never created without a citation.")


def assembly_member_requirements_from_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    scope_id: str,
    source_document_sha256: str | None = None,
    source_document_id: str | None = None,
    source_issue: SourceIssueIdentity | None = None,
) -> tuple[ProjectDeliverableRequirement, ...]:
    """Assembly-membership requirements from explicit schedule-row evidence.

    A row is REQUIRED only when its recorded membership state is EXPLICIT and it carries
    no unresolved conflicts. An UNRESOLVED membership, even with an approved membership
    decision, stays UNRESOLVED; the source disagreement is not erased.
    """
    scope_id = _text(scope_id, "scope_id")
    requirements: list[ProjectDeliverableRequirement] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise TypeError("assembly schedule rows must be mappings.")
        mark = _text(row.get("mark"), "mark")
        membership_state = _optional_text(row.get("membership_state"), "membership_state")
        membership_reason = _optional_text(row.get("membership_reason"), "membership_reason")
        unresolved = _text_tuple(
            row.get("unresolved_conflicts"), "unresolved_conflicts")
        approved = _optional_text(row.get("approved_membership"), "approved_membership")
        if membership_state == ASSEMBLY_MEMBERSHIP_EXPLICIT and not unresolved:
            disposition = DISPOSITION_REQUIRED
            reason = None
        else:
            disposition = DISPOSITION_UNRESOLVED
            reason = (
                f"assembly membership is {membership_state or 'not stated'} "
                f"({membership_reason or 'no reason recorded'})"
                + (f"; an approved membership {approved!r} exists but the source "
                   "membership disagreement remains" if approved else "")
                + (f"; unresolved conflicts: {'; '.join(unresolved)}" if unresolved else ""))
            unresolved = unresolved + (
                f"source membership remains {membership_state or 'unstated'}",)
        requirements.append(ProjectDeliverableRequirement(
            requirement_id=f"{scope_id}.assembly-member.{mark}",
            kind=KIND_ASSEMBLY_MEMBER,
            identity=mark,
            citation=_row_citation(row, scope_id=scope_id),
            disposition=disposition,
            disposition_reason=reason,
            source_document_sha256=source_document_sha256,
            source_document_id=source_document_id,
            source_issue=source_issue,
            drawing_number=_optional_text(row.get("source_drawing"), "source_drawing"),
            revision=_optional_text(row.get("source_revision"), "source_revision"),
            source_page=_source_page(row),
            scope_id=scope_id,
            unresolved_conflicts=unresolved,
        ))
    return tuple(requirements)


def material_list_requirements_from_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    scope_id: str,
    confirmed_component_marks: Sequence[str] = (),
    source_document_sha256: str | None = None,
    source_document_id: str | None = None,
    source_issue: SourceIssueIdentity | None = None,
) -> tuple[ProjectDeliverableRequirement, ...]:
    """One requirement per explicit material-list row.

    A row becomes REQUIRED only when its mark is explicitly in
    `confirmed_component_marks`. Otherwise it is UNRESOLVED: the material list alone does
    not establish that the mark needs a separate component sheet.
    """
    scope_id = _text(scope_id, "scope_id")
    if isinstance(confirmed_component_marks, (str, bytes)):
        raise TypeError("confirmed_component_marks must be a sequence of marks, not a string.")
    confirmed = {_text(mark, "confirmed component mark")
                 for mark in confirmed_component_marks}
    requirements: list[ProjectDeliverableRequirement] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise TypeError("material-list rows must be mappings.")
        mark = _text(row.get("mark"), "mark")
        if mark in confirmed:
            disposition = DISPOSITION_REQUIRED
            reason = None
        else:
            disposition = DISPOSITION_UNRESOLVED
            reason = (
                "the source material-list row does not establish that this mark requires "
                "a separate component sheet; no explicit component-sheet evidence was "
                "supplied")
        requirements.append(ProjectDeliverableRequirement(
            requirement_id=f"{scope_id}.material-row.{mark}",
            kind=KIND_MATERIAL_LIST_ROW,
            identity=mark,
            citation=_row_citation(row, scope_id=scope_id),
            disposition=disposition,
            disposition_reason=reason,
            source_document_sha256=source_document_sha256,
            source_document_id=source_document_id,
            source_issue=source_issue,
            drawing_number=_optional_text(row.get("source_drawing"), "source_drawing"),
            revision=_optional_text(row.get("source_revision"), "source_revision"),
            source_page=_source_page(row),
            scope_id=scope_id,
        ))
    return tuple(requirements)


def drawing_sheet_requirements_from_pages(
    pages: Sequence[SourcePageIdentity],
    *,
    scope_id: str,
    source_document_sha256: str | None = None,
    source_document_id: str | None = None,
    source_issue: SourceIssueIdentity | None = None,
    citation_prefix: str | None = None,
) -> tuple[ProjectDeliverableRequirement, ...]:
    """One DRAWING_SHEET requirement per supplied page, with its exact page identity.

    A page is REQUIRED only when it parsed and carries a present, unambiguous drawing
    number. Missing/ambiguous labels and parse failures are UNRESOLVED and keep their
    evidence; the raw label is never rewritten.
    """
    scope_id = _text(scope_id, "scope_id")
    prefix = _optional_text(citation_prefix, "citation_prefix") or (
        source_document_id or source_document_sha256 or "source")
    requirements: list[ProjectDeliverableRequirement] = []
    for page in pages:
        if not isinstance(page, SourcePageIdentity):
            raise TypeError("pages must contain SourcePageIdentity values.")
        if page.document_id is not None and source_document_id is not None \
                and page.document_id != source_document_id:
            raise ValueError("page document_id does not match the scope's source document.")
        if page.content_sha256 is not None and source_document_sha256 is not None \
                and page.content_sha256 != source_document_sha256:
            raise ValueError(
                "page content_sha256 does not match the scope's source document.")
        identity = page.drawing_number or f"page-{page.page_number}"
        reasons: list[str] = []
        if page.parse_state != PAGE_PARSED:
            reasons.append("the source page could not be parsed")
        if page.drawing_number is None:
            reasons.append("the source page states no drawing number")
        elif page.drawing_number_state == DRAWING_NUMBER_AMBIGUOUS:
            reasons.append(
                f"the source drawing number is ambiguous: {page.drawing_number!r}")
        if page.revision is None:
            reasons.append("the source page states no revision")
        disposition = DISPOSITION_REQUIRED if not reasons else DISPOSITION_UNRESOLVED
        requirements.append(ProjectDeliverableRequirement(
            requirement_id=f"{scope_id}.sheet.{page.page_number}",
            kind=KIND_DRAWING_SHEET,
            identity=identity,
            citation=f"{prefix} page {page.page_number}",
            disposition=disposition,
            disposition_reason="; ".join(reasons) if reasons else None,
            source_document_sha256=source_document_sha256 or page.content_sha256,
            source_document_id=source_document_id or page.document_id,
            source_issue=source_issue,
            drawing_number=page.drawing_number,
            revision=page.revision,
            source_page=page.page_number,
            scope_id=scope_id,
        ))
    return tuple(requirements)
