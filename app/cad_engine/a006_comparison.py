"""A006 ONE-WAY COMPARISON HARNESS.

WHAT THIS IS
============
A report that compares a FROZEN design-source generation result against the shop drawings it
is meant to be checked by (ASSY and FABS), plus the GA and PFC reference material. It is
deliberately one-way:

    design generation  ───────────────▶  comparison
    (a. DesignSourceGeneration)          (facts, matches, mismatches, missing evidence)

Nothing flows back. The harness accepts no schedules, captures or facts as generation input,
has no write path, and cannot return a value that `a006_design_generation` consumes. The
module imports the generation types only to read a finished result; the generation module
does not import this one (a pinning test asserts both directions).

WHAT IT REPORTS
===============
Every mark in the generation and every mark in the comparison evidence, as MATCH, MISMATCH,
MISSING_EVIDENCE (the comparison sources state a member the design generation has no
evidence for), NOT_IN_COMPARISON (the design generation has a member the comparison sources
do not state) or SOURCE_CONFLICTED (the comparison sources disagree with each other, so no
comparison is made). The report says, explicitly, that it is NOT verification and that
fabrication readiness is NOT_READY.

COMPARISON NEVER REPLACES GENERATION
====================================
A mark that is missing from generation is reported as missing. The harness never copies the
comparison value into the generation, never labels it approved, and never produces a
schedule. The generation fingerprint is computed before and after the comparison and
reported, so a caller can see the result it compared against was unchanged.

WHO MAY BE COMPARISON EVIDENCE
==============================
Only registered ASSEMBLY_COMPARISON, FABRICATION_COMPARISON, GA_REFERENCE and
AMENDMENT_REFERENCE sources whose content SHA-256 and page count match the registry. A
design source offered as comparison evidence is refused, and an unregistered document is
refused, because neither is a comparison corpus.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from app.cad_engine.a006_design_generation import (
    FABRICATION_READINESS_NOT_READY,
    DesignSourceGeneration,
    generation_fingerprint,
)
from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    PURPOSE_COMPARISON,
    ObservedSource,
    RegisteredSource,
    SourceRegistry,
    SourceRoleRefused,
    classify_source,
    require_source,
)
from app.production_assembly_schedule import RecordedDocument, recorded_documents_for_project

__all__ = [
    "COMPARISON_MATCH",
    "COMPARISON_MISMATCH",
    "COMPARISON_MISSING_EVIDENCE",
    "COMPARISON_NOT_IN_COMPARISON",
    "COMPARISON_SOURCE_CONFLICTED",
    "COMPARISON_OUTCOMES",
    "COMPARISON_STATUS_MATCH",
    "COMPARISON_STATUS_MISMATCH",
    "COMPARISON_STATUS_INCOMPLETE",
    "COMPARISON_STATUS_NO_EVIDENCE",
    "COMPARISON_STATUS_MUTATED",
    "COMPARISON_STATUSES",
    "COMPARISON_IS_VERIFICATION",
    "ComparisonFact",
    "ComparisonSource",
    "IgnoredComparisonDocument",
    "ComparisonEvidence",
    "ComparisonOutcome",
    "ComparisonReport",
    "comparison_evidence_for_project",
    "compare_a006_generation",
    "run_a006_comparison",
]

COMPARISON_MATCH = "MATCH"
COMPARISON_MISMATCH = "MISMATCH"
COMPARISON_MISSING_EVIDENCE = "MISSING_EVIDENCE"
COMPARISON_NOT_IN_COMPARISON = "NOT_IN_COMPARISON"
COMPARISON_SOURCE_CONFLICTED = "SOURCE_CONFLICTED"
COMPARISON_OUTCOMES = (
    COMPARISON_MATCH,
    COMPARISON_MISMATCH,
    COMPARISON_MISSING_EVIDENCE,
    COMPARISON_NOT_IN_COMPARISON,
    COMPARISON_SOURCE_CONFLICTED,
)

COMPARISON_STATUS_MATCH = "COMPARISON_MATCH"
COMPARISON_STATUS_MISMATCH = "COMPARISON_MISMATCH"
COMPARISON_STATUS_INCOMPLETE = "COMPARISON_INCOMPLETE"
COMPARISON_STATUS_NO_EVIDENCE = "COMPARISON_NO_EVIDENCE"
COMPARISON_STATUS_MUTATED = "GENERATION_MUTATED"
COMPARISON_STATUSES = (
    COMPARISON_STATUS_MATCH,
    COMPARISON_STATUS_MISMATCH,
    COMPARISON_STATUS_INCOMPLETE,
    COMPARISON_STATUS_NO_EVIDENCE,
    COMPARISON_STATUS_MUTATED,
)

#: There is no code path in this module that verifies engineering or dimensional correctness.
COMPARISON_IS_VERIFICATION = False

_FACT_FIELDS = ("section", "length_mm", "quantity")


@dataclasses.dataclass(frozen=True)
class ComparisonFact:
    """One member fact stated by a comparison source, with its own page citation."""
    mark: str
    section: str | None
    length_mm: float | int | None
    quantity: int | None
    assembly_reference: str | None
    citation: str

    def value(self, field: str) -> Any:
        return getattr(self, field)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "assembly_reference": self.assembly_reference,
            "citation": self.citation,
        }


@dataclasses.dataclass(frozen=True)
class ComparisonSource:
    """A registered comparison-only document and the facts it states for the assembly."""
    source_id: str
    file_name: str
    role: str
    content_sha256: str
    page_count: int
    facts: tuple[ComparisonFact, ...]
    pages: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "content_sha256": self.content_sha256,
            "page_count": self.page_count,
            "facts": [fact.as_mapping() for fact in self.facts],
            "pages": list(self.pages),
        }


@dataclasses.dataclass(frozen=True)
class IgnoredComparisonDocument:
    """A document the comparison read saw but did not use, and why."""
    document_id: str | None
    drawing_id: str | None
    source_id: str | None
    content_sha256: str | None
    role: str | None
    code: str
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "drawing_id": self.drawing_id,
            "source_id": self.source_id,
            "content_sha256": self.content_sha256,
            "role": self.role,
            "code": self.code,
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class ComparisonEvidence:
    """The comparison corpus, as registered sources plus the documents it refused."""
    sources: tuple[ComparisonSource, ...]
    ignored: tuple[IgnoredComparisonDocument, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "sources": [source.as_mapping() for source in self.sources],
            "ignored": [document.as_mapping() for document in self.ignored],
        }


@dataclasses.dataclass(frozen=True)
class ComparisonOutcome:
    """One compared mark/field, or one missing/extra mark when `field` is None."""
    status: str
    mark: str
    field: str | None
    generation_value: Any
    comparison_values: tuple[Any, ...]
    sources: tuple[str, ...]
    statement: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "mark": self.mark,
            "field": self.field,
            "generation_value": self.generation_value,
            "comparison_values": list(self.comparison_values),
            "sources": list(self.sources),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class ComparisonReport:
    """The one-way comparison. It is a report, never an input to generation."""
    assembly_reference: str
    generation_authority: str
    generation_fingerprint: str
    generation_unchanged: bool
    status: str
    outcomes: tuple[ComparisonOutcome, ...]
    evidence: ComparisonEvidence
    comparison_is_verification: bool = COMPARISON_IS_VERIFICATION
    fabrication_readiness: str = FABRICATION_READINESS_NOT_READY

    def of(self, status: str) -> tuple[ComparisonOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.status == status)

    @property
    def matches(self) -> tuple[ComparisonOutcome, ...]:
        return self.of(COMPARISON_MATCH)

    @property
    def mismatches(self) -> tuple[ComparisonOutcome, ...]:
        return self.of(COMPARISON_MISMATCH)

    @property
    def missing_evidence(self) -> tuple[ComparisonOutcome, ...]:
        return self.of(COMPARISON_MISSING_EVIDENCE)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "assembly_reference": self.assembly_reference,
            "generation_authority": self.generation_authority,
            "generation_fingerprint": self.generation_fingerprint,
            "generation_unchanged": self.generation_unchanged,
            "comparison_is_verification": self.comparison_is_verification,
            "fabrication_readiness": self.fabrication_readiness,
            "status": self.status,
            "counts": {
                "matches": len(self.matches),
                "mismatches": len(self.mismatches),
                "missing_evidence": len(self.missing_evidence),
                "not_in_comparison": len(
                    self.of(COMPARISON_NOT_IN_COMPARISON)),
                "source_conflicted": len(
                    self.of(COMPARISON_SOURCE_CONFLICTED)),
            },
            "outcomes": [outcome.as_mapping() for outcome in self.outcomes],
            "evidence": self.evidence.as_mapping(),
        }


def _value_text(value: Any) -> str:
    return "None" if value is None else str(value)


def _citation(page: Mapping[str, Any]) -> str:
    drawing = page.get("drawing_number")
    number = page.get("page_number")
    return f"{drawing if drawing else 'UNSTATED DRAWING'} page {number}"


def _facts_for_document(
    document: RecordedDocument, assembly_reference: str,
) -> tuple[ComparisonFact, ...]:
    """The facts a comparison document states for the assembly, verbatim from its pages.

    This reads the capture's `raw_members` directly and applies the same explicit-only rule
    every reader uses: a row counts only when its OWN `assembly_reference` names the
    assembly. No value is normalised, merged or repaired.
    """
    facts: list[ComparisonFact] = []
    for page in document.pages:
        if not isinstance(page, Mapping):
            continue
        for row in page.get("raw_members") or ():
            if not isinstance(row, Mapping):
                continue
            if row.get("assembly_reference") != assembly_reference:
                continue
            mark = row.get("mark")
            if not isinstance(mark, str) or not mark.strip():
                continue
            facts.append(ComparisonFact(
                mark=mark,
                section=row.get("section")
                if isinstance(row.get("section"), str) else None,
                length_mm=_number(row.get("length_mm")),
                quantity=_integer(row.get("quantity")),
                assembly_reference=assembly_reference,
                citation=_citation(page),
            ))
    return tuple(facts)


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, (int, float)) else None


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _page_labels(document: RecordedDocument) -> tuple[str, ...]:
    labels: list[str] = []
    for page in document.pages:
        if isinstance(page, Mapping):
            labels.append(_citation(page))
    return tuple(labels)


def _source_from_document(
    registered: RegisteredSource, document: RecordedDocument,
    assembly_reference: str,
) -> ComparisonSource:
    return ComparisonSource(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
        facts=_facts_for_document(document, assembly_reference),
        pages=_page_labels(document),
    )


def comparison_evidence_for_project(
    project_id: str,
    assembly_reference: str,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
) -> ComparisonEvidence:
    """The registered comparison-only sources of a project and their A006 facts.

    Every recorded document is considered. A document admitted as comparison evidence is
    read; a design document, an unregistered document, an identity mismatch and a reference
    document that cannot be used are all listed in `ignored` with their refusal. A document
    is never used merely because its filename looks like ASSY or FABS.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    if not (isinstance(assembly_reference, str) and assembly_reference.strip()):
        raise ValueError("assembly_reference must be a non-empty str.")
    reg = registry if registry is not None else DEFAULT_SOURCE_REGISTRY
    documents = recorded_documents_for_project(
        project_id, repository=repository, with_document_identity=True)

    sources: list[ComparisonSource] = []
    ignored: list[IgnoredComparisonDocument] = []
    for document in documents:
        observed = ObservedSource(
            content_sha256=document.content_sha256,
            page_count=document.page_count,
            document_id=document.document_id,
            byte_size=document.byte_size,
        )
        classification = classify_source(
            observed, registry=reg, purpose=PURPOSE_COMPARISON)
        if not classification.comparison_permitted or classification.source is None:
            ignored.append(IgnoredComparisonDocument(
                document_id=document.document_id,
                drawing_id=document.drawing_id,
                source_id=(classification.source.source_id
                           if classification.source is not None else None),
                content_sha256=document.content_sha256,
                role=classification.role,
                code=classification.refusal_code or "A006_COMPARISON_NOT_ADMITTED",
                statement=classification.statement,
            ))
            continue
        sources.append(_source_from_document(
            classification.source, document, assembly_reference))
    return ComparisonEvidence(sources=tuple(sources), ignored=tuple(ignored))


def _validated_sources(
    evidence: ComparisonEvidence, *, registry: SourceRegistry | None,
) -> None:
    """Re-check every comparison source against the registry before comparing.

    `ComparisonEvidence` is a caller-supplied object. Re-validating it here means a
    hand-built source cannot smuggle a design role, an unregistered document or a mismatched
    identity into the comparison.
    """
    if not isinstance(evidence, ComparisonEvidence):
        raise TypeError("evidence must be a ComparisonEvidence.")
    for source in evidence.sources:
        if not isinstance(source, ComparisonSource):
            raise TypeError("every comparison source must be a ComparisonSource.")
        try:
            require_source(
                ObservedSource(
                    content_sha256=source.content_sha256,
                    page_count=source.page_count,
                    source_id=source.source_id,
                ),
                registry=registry,
                purpose=PURPOSE_COMPARISON,
            )
        except SourceRoleRefused as refused:
            raise SourceRoleRefused(
                refused.code,
                f"comparison source {source.source_id!r} is not admissible: "
                f"{refused.statement}",
            ) from None


def compare_a006_generation(
    generation: DesignSourceGeneration,
    evidence: ComparisonEvidence,
    *,
    registry: SourceRegistry | None = None,
) -> ComparisonReport:
    """Compare a FROZEN generation result against comparison-only evidence.

    Refuses anything that is not a `DesignSourceGeneration`, so comparison cannot run before
    generation has produced one. The generation is never modified: its fingerprint is taken
    before and after and reported, and the result object is immutable.
    """
    if not isinstance(generation, DesignSourceGeneration):
        raise TypeError(
            "comparison consumes a frozen DesignSourceGeneration; a schedule, capture or "
            "un-gated row set is not generation and is not compared."
        )
    _validated_sources(evidence, registry=registry)

    fingerprint_before = generation_fingerprint(generation)

    generation_values: dict[str, dict[str, Any]] = {
        row.mark: {field: getattr(row, field) for field in _FACT_FIELDS}
        for row in generation.schedule.rows
    }
    comparison_values: dict[str, dict[str, set[str]]] = {}
    comparison_sources_for: dict[str, dict[str, set[str]]] = {}
    for source in evidence.sources:
        for fact in source.facts:
            fields = comparison_values.setdefault(
                fact.mark, {field: set() for field in _FACT_FIELDS})
            source_ids = comparison_sources_for.setdefault(
                fact.mark, {field: set() for field in _FACT_FIELDS})
            for field in _FACT_FIELDS:
                fields[field].add(_value_text(fact.value(field)))
                source_ids[field].add(source.source_id)

    outcomes: list[ComparisonOutcome] = []
    for mark in sorted(generation_values):
        generated = generation_values[mark]
        if mark not in comparison_values:
            outcomes.append(ComparisonOutcome(
                status=COMPARISON_NOT_IN_COMPARISON,
                mark=mark,
                field=None,
                generation_value=generated,
                comparison_values=(),
                sources=(),
                statement=(
                    f"{mark} is present in the design-source generation but no admitted "
                    "comparison source states it for this assembly."
                ),
            ))
            continue
        for field in _FACT_FIELDS:
            values = comparison_values[mark][field]
            sources = tuple(sorted(comparison_sources_for[mark][field]))
            generated_value = generated[field]
            if not values:
                continue
            if len(values) > 1:
                outcomes.append(ComparisonOutcome(
                    status=COMPARISON_SOURCE_CONFLICTED,
                    mark=mark,
                    field=field,
                    generation_value=generated_value,
                    comparison_values=tuple(sorted(values)),
                    sources=sources,
                    statement=(
                        f"{mark} {field}: the comparison sources disagree with each other "
                        f"({', '.join(sorted(values))}); no comparison is made and no "
                        "comparison value is preferred."
                    ),
                ))
            elif values == {_value_text(generated_value)}:
                outcomes.append(ComparisonOutcome(
                    status=COMPARISON_MATCH,
                    mark=mark,
                    field=field,
                    generation_value=generated_value,
                    comparison_values=tuple(sorted(values)),
                    sources=sources,
                    statement=(
                        f"{mark} {field}: the design-source value matches the comparison "
                        "source(s) for this field. This is a comparison, not verification."
                    ),
                ))
            else:
                outcomes.append(ComparisonOutcome(
                    status=COMPARISON_MISMATCH,
                    mark=mark,
                    field=field,
                    generation_value=generated_value,
                    comparison_values=tuple(sorted(values)),
                    sources=sources,
                    statement=(
                        f"{mark} {field}: the design-source value "
                        f"{generated_value!r} differs from the comparison value(s) "
                        f"{sorted(values)}. Neither value is replaced or approved."
                    ),
                ))

    for mark in sorted(set(comparison_values) - set(generation_values)):
        fields = comparison_values[mark]
        # A comparison source's OWN disagreement is reported even when the mark is missing
        # from generation: "missing" and "the shop drawings contradict each other" are two
        # different findings, and collapsing them would hide the contradiction.
        for field in _FACT_FIELDS:
            values = fields[field]
            if len(values) <= 1:
                continue
            outcomes.append(ComparisonOutcome(
                status=COMPARISON_SOURCE_CONFLICTED,
                mark=mark,
                field=field,
                generation_value=None,
                comparison_values=tuple(sorted(values)),
                sources=tuple(sorted(comparison_sources_for[mark][field])),
                statement=(
                    f"{mark} {field}: the comparison sources disagree with each other "
                    f"({', '.join(sorted(values))}); no comparison value is preferred."
                ),
            ))
        outcomes.append(ComparisonOutcome(
            status=COMPARISON_MISSING_EVIDENCE,
            mark=mark,
            field=None,
            generation_value=None,
            comparison_values=tuple(sorted({
                value for field_values in fields.values() for value in field_values
            })),
            sources=tuple(sorted({
                source for field_sources in comparison_sources_for[mark].values()
                for source in field_sources
            })),
            statement=(
                f"{mark} is stated by the comparison sources but has NO admitted "
                "design-source evidence. The comparison fact is NOT promoted into "
                "generation; the gap is reported as missing evidence."
            ),
        ))

    fingerprint_after = generation_fingerprint(generation)
    unchanged = fingerprint_before == fingerprint_after
    statuses = {outcome.status for outcome in outcomes}
    if not unchanged:
        status = COMPARISON_STATUS_MUTATED
    elif not outcomes:
        # Nothing was compared: no generation row and no comparison fact. That is not a
        # match, and calling it one would report "the shop drawings agree" about two blanks.
        status = COMPARISON_STATUS_NO_EVIDENCE
    elif COMPARISON_MISMATCH in statuses:
        status = COMPARISON_STATUS_MISMATCH
    elif (COMPARISON_MISSING_EVIDENCE in statuses
          or COMPARISON_NOT_IN_COMPARISON in statuses
          or COMPARISON_SOURCE_CONFLICTED in statuses):
        status = COMPARISON_STATUS_INCOMPLETE
    else:
        status = COMPARISON_STATUS_MATCH

    return ComparisonReport(
        assembly_reference=generation.assembly_reference,
        generation_authority=generation.authority,
        generation_fingerprint=fingerprint_before,
        generation_unchanged=unchanged,
        status=status,
        outcomes=tuple(outcomes),
        evidence=evidence,
    )


def run_a006_comparison(
    project_id: str,
    assembly_reference: str,
    generation: DesignSourceGeneration,
    *,
    repository: Any = None,
    registry: SourceRegistry | None = None,
) -> ComparisonReport:
    """Read the project's comparison evidence and compare the frozen generation to it.

    A convenience over `comparison_evidence_for_project` + `compare_a006_generation`; it
    adds no direction. The generation is still the input and the report is still the output.
    """
    evidence = comparison_evidence_for_project(
        project_id, assembly_reference, repository=repository, registry=registry)
    return compare_a006_generation(generation, evidence, registry=registry)
