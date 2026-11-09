"""Set-level package accounting — every captured connection and member occurrence.

The existing 7AB evaluator already runs the genuine per-connection automation chain over
every candidate in a 7X collection, and the 7Y intake already records which pages were read,
which failed to parse, and which were not supplied. Neither layer produces a single,
traceable LEDGER of the whole drawing set: how many member occurrences were captured, which
marks repeat, which connections exist, where each was read from, and what the existing
automation gate said about it. Without that ledger a reviewer can only see the scoped package
that happened to be built, and cannot tell an unprocessed connection from one that was never
captured.

This module is that ledger. It is deliberately a composition over existing functions:

    captured pages
      -> intake_page_extractions()          (page scope + 7X collection)
      -> evaluate_project_for_automation()  (existing 7AB chain per candidate)
      -> ProjectPackageLedger               (frozen accounting record)

It decides nothing, generates nothing, writes nothing, and calls no database, network, CAD or
file operation. It does not merge repeated marks, choose a duplicate-member winner, invent a
missing member or connection, or turn REVIEW into AUTO. A connection the automation gate
refused stays in the ledger with the gate's own blocker codes; a member occurrence with no
mark is counted and named rather than dropped.

BOUNDARY: a complete ledger means every SUPPLIED candidate and member occurrence is accounted
for. It is not a claim that the extraction found every connection in the drawing set, that a
repeated mark is one member, or that anything is engineering-approved or fabrication-ready.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.cad_engine.project_automation import (
    ProjectAutomationResult,
    evaluate_project_for_automation,
)
from app.cad_engine.project_extraction_intake import (
    ProjectExtractionIntake,
    intake_page_extractions,
)

__all__ = [
    "LEDGER_SCOPE_STATEMENT",
    "LedgerConnection",
    "ProjectPackageLedger",
    "build_project_package_ledger",
]

LEDGER_SCOPE_STATEMENT = (
    "This ledger accounts for every connection candidate and member occurrence in the supplied "
    "pages. It does not claim the extraction found every connection, that a repeated mark is one "
    "member, or that any result is engineering-approved or fabrication-ready."
)


@dataclass(frozen=True)
class LedgerConnection:
    """One supplied connection candidate, with its source address and existing gate outcome.

    `detail_reference`, `grid_reference`, `generic_connection_type` and `material` are the
    capture's own values, carried verbatim (they may be None, or a malformed raw value). They
    are never normalised or inferred. `blocker_codes`/`blocker_details` are 7Z's own findings.
    """

    submission_index: int
    review_package_id: str
    source_identity: str | None
    page_number: int | None
    drawing_number: str | None
    source_revision: str | None
    detail_reference: Any
    grid_reference: Any
    connected_member_references: tuple[str, ...]
    generic_connection_type: Any
    material: Any
    decision: str
    blocker_codes: tuple[str, ...]
    blocker_details: tuple[str, ...]
    validation_passed: bool
    assembly_built: bool


@dataclass(frozen=True)
class ProjectPackageLedger:
    """The whole-set accounting record for one supplied batch of captured pages.

    Counts are computed from the candidates and pages, never asserted. `duplicate_member_marks`
    lists every non-empty mark that occurs more than once across the supplied pages, with its
    occurrence count; it deliberately does NOT merge or choose between them. `members_without_mark`
    counts member occurrences the capture did not name. `unusable_connection_entries` preserves
    raw entries that were not objects; they are not candidates, but they are not hidden either.
    """

    project_id: str | None
    pages_received: int
    analysed_page_numbers: tuple[Any, ...]
    parse_failed_pages: tuple[Any, ...]
    pages_not_analysed: int | None
    drawing_set_page_count: int | None
    member_occurrences: int
    unique_member_marks: int
    members_without_mark: int
    duplicate_member_marks: tuple[tuple[str, int], ...]
    connections_total: int
    auto_count: int
    confirm_count: int
    review_count: int
    blockers_by_code: tuple[tuple[str, int], ...]
    unusable_connection_entries: tuple[tuple[Any, Any], ...]
    connections: tuple[LedgerConnection, ...]
    #: True only when the supplied set is FULLY accounted for: every candidate is present, no
    #: supplied page failed to parse, every raw connection entry was an object, and the stated
    #: drawing-set page count has no page outside the supplied pages. This is capture
    #: accounting, never engineering completeness or fabrication readiness.
    capture_accounting_complete: bool
    summary: tuple[str, ...]
    scope_statement: str = LEDGER_SCOPE_STATEMENT


def _page_members(pages: Iterable[Any]) -> tuple[Mapping[str, Any], ...]:
    members: list[Mapping[str, Any]] = []
    for page in pages:
        raw = page.get("raw_members") if isinstance(page, Mapping) else getattr(
            page, "raw_members", None)
        if isinstance(raw, (list, tuple)):
            members.extend(m for m in raw if isinstance(m, Mapping))
    return tuple(members)


def _member_accounting(pages: tuple[Any, ...]) -> tuple[int, int, int, tuple[tuple[str, int], ...]]:
    members = _page_members(pages)
    marks: list[str] = []
    without_mark = 0
    for member in members:
        mark = member.get("mark")
        if isinstance(mark, str) and mark.strip():
            marks.append(mark)
        else:
            without_mark += 1
    counts = Counter(marks)
    duplicates = tuple(
        (mark, count) for mark, count in sorted(counts.items()) if count > 1
    )
    return len(members), len(counts), without_mark, duplicates


def _connection_record(
    candidate: Any, outcome: Any,
) -> LedgerConnection:
    extraction = candidate.package.extraction
    blockers = tuple(outcome.blockers)
    return LedgerConnection(
        submission_index=candidate.submission_index,
        review_package_id=candidate.review_package_id,
        source_identity=candidate.source_identity,
        page_number=extraction.source_page,
        drawing_number=extraction.drawing_number,
        source_revision=extraction.source_revision,
        detail_reference=extraction.detail_reference,
        grid_reference=extraction.grid_reference,
        connected_member_references=tuple(extraction.connected_member_references),
        generic_connection_type=extraction.generic_connection_type,
        material=extraction.material,
        decision=outcome.decision,
        blocker_codes=tuple(blocker.code for blocker in blockers),
        blocker_details=tuple(blocker.message for blocker in blockers),
        validation_passed=outcome.validation_passed,
        assembly_built=outcome.assembly_built,
    )


def build_project_package_ledger(
    pages: Iterable[Any],
    *,
    project_id: str | None = None,
    source_drawing_id: str | None = None,
    known_member_marks: Iterable[str] | None = None,
    drawing_set_page_count: int | None = None,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    member_placements: Mapping[str, Any] | None = None,
    section_matcher: object = None,
) -> ProjectPackageLedger:
    """Build the whole-set ledger from captured pages using the existing intake/automation.

    `known_member_marks` defaults to every non-empty mark captured on the supplied pages; a
    caller may state the project's own known marks instead. `member_rows`, `member_placements`
    and `section_matcher` are passed to the existing evaluator unchanged; a caller that supplies
    none gets the evaluator's own MEMBER_CONTEXT gaps, never invented context.
    """
    pages = tuple(pages)
    page_members = _page_members(pages)
    if known_member_marks is None:
        derived = {
            member.get("mark") for member in page_members
            if isinstance(member.get("mark"), str) and member.get("mark").strip()
        }
        known_member_marks = tuple(sorted(derived))

    intake: ProjectExtractionIntake = intake_page_extractions(
        pages,
        project_id=project_id,
        source_drawing_id=source_drawing_id,
        known_member_marks=tuple(known_member_marks),
        drawing_set_page_count=drawing_set_page_count,
    )
    automation: ProjectAutomationResult = evaluate_project_for_automation(
        intake.collection,
        intake=intake,
        member_rows=member_rows,
        member_placements=member_placements,
        section_matcher=section_matcher,
    )

    candidates = {
        candidate.submission_index: candidate for candidate in intake.collection.candidates
    }
    outcomes = {
        outcome.submission_index: outcome for outcome in automation.connection_results
    }
    if set(candidates) != set(outcomes):
        raise ValueError(
            "the intake candidates and automation outcomes do not address the same submission "
            "indexes; a ledger cannot account for a connection it cannot pair.")
    if len(candidates) != automation.connections_total:
        raise ValueError(
            "automation.connections_total does not equal the supplied candidate count; the "
            "ledger refuses an inconsistent evaluation.")

    connections = tuple(
        _connection_record(candidates[index], outcomes[index])
        for index in sorted(candidates)
    )
    member_occurrences, unique_marks, without_mark, duplicates = _member_accounting(pages)

    capture_accounting_complete = (
        len(connections) == automation.connections_total
        and not intake.parse_failed_pages
        and not intake.unusable_connection_entries
        and intake.pages_not_analysed == 0
    )

    summary = [
        f"capture_accounting_complete = {str(capture_accounting_complete).lower()}",
        f"pages_received = {intake.pages_received}",
        f"drawing_set_page_count = {intake.drawing_set_page_count}",
        f"pages_not_analysed = {intake.pages_not_analysed}",
        f"parse_failed_pages = {len(intake.parse_failed_pages)}",
        f"member_occurrences = {member_occurrences}",
        f"unique_member_marks = {unique_marks}",
        f"members_without_mark = {without_mark}",
        f"duplicate_member_marks = {len(duplicates)}",
        f"connections_total = {automation.connections_total}",
        f"AUTO = {automation.auto_count}",
        f"CONFIRM = {automation.confirm_count}",
        f"REVIEW = {automation.review_count}",
    ]
    for mark, count in duplicates:
        summary.append(f"duplicate mark {mark!r} occurs {count} time(s)")
    for index, connection in enumerate(connections):
        summary.append(
            f"{connection.review_package_id} (page {connection.page_number}, "
            f"detail {connection.detail_reference!r}, marks "
            f"{list(connection.connected_member_references)}) = {connection.decision}"
            + (
                f"; blockers: {', '.join(connection.blocker_codes)}"
                if connection.blocker_codes else ""
            )
        )
    summary.append(
        f"connections accounted = {len(connections)} of {automation.connections_total} supplied"
    )
    summary.append(LEDGER_SCOPE_STATEMENT)

    return ProjectPackageLedger(
        project_id=project_id,
        pages_received=intake.pages_received,
        analysed_page_numbers=tuple(intake.analysed_page_numbers),
        parse_failed_pages=tuple(intake.parse_failed_pages),
        pages_not_analysed=intake.pages_not_analysed,
        drawing_set_page_count=intake.drawing_set_page_count,
        member_occurrences=member_occurrences,
        unique_member_marks=unique_marks,
        members_without_mark=without_mark,
        duplicate_member_marks=duplicates,
        connections_total=automation.connections_total,
        auto_count=automation.auto_count,
        confirm_count=automation.confirm_count,
        review_count=automation.review_count,
        blockers_by_code=automation.blockers_by_code,
        unusable_connection_entries=tuple(intake.unusable_connection_entries),
        connections=connections,
        capture_accounting_complete=capture_accounting_complete,
        summary=tuple(summary),
    )
