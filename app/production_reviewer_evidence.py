"""J63B — THE READ-ONLY REVIEWER EVIDENCE SURFACE.

WHAT THIS IS
============
One read-only page that lets an authenticated SteelSpec workspace member see, for any
project, exactly what SteelSpec holds about each connection's members and each connection's
review requirements, and — just as plainly — what it does NOT hold. M1.1.1 removed the
owner-only project check; the page itself reads and derives nothing new. It is written for one real
connection (Selby Square page 5, VIEW B-B: `005`, `PL018`, `PL032`, `PL025`) and is general
over any project the same composition can reconstruct.

    GET /production/review/{project_id}/evidence

WHAT IT COMPOSES, AND WHAT IT INVENTS
=====================================
Nothing here is invented and nothing is derived for the first time. Every value is one an
existing authority already produced:

  * the members, their raw section tokens, their lengths and the page they were read from
    come from the project's own recorded extraction captures (7AZ's accumulated pages),
    read through J24A's reconstruction — never from `steel_members` (whose identity view is
    downstream of the very matching this page must show honestly);
  * the catalogue answer, the identity resolution and the readiness remedy come from
    `app.validation.member_readiness`, which calls the repository's own matching and
    identity rules — this page re-states their outcome, it never re-decides it;
  * the connection requirements, the captured AI values and the recorded human answers come
    from the existing 7AK/7AM contract the review page already renders — this page adds no
    task, no requirement and no choice;
  * the reference-data provenance comes from the matcher's own `ReferenceIdentity`.

READ-ONLY, BY CONSTRUCTION
==========================
This module writes nothing. The only transport it reaches is the existing read composition
(`build_workflow_review`), which itself only reads — no claim is taken, no revision is
recorded, no artifact is generated or stored, and no resolution is applied. It imports no
writer, calls no gate and holds no CAD object. It cannot generate a fabrication drawing,
because nothing on the path it calls generates one.

`member_readiness` STAYS DIAGNOSTIC-ONLY
========================================
The readiness remedy (`NAMING_REVIEW_REQUIRED`, `REFERENCE_DATA_MISSING`, ...) is shown as
the DIAGNOSTIC it is. This page does not promote it to a gate, does not consume it to
advance the workflow, and does not let it change any decision — it renders the finding
beside the evidence, so a human can see why a member is, or is not, ready for geometry.

WHAT IT REFUSES TO DO
=====================
  * It never manufactures a document id, a run id, a reference, a catalogue match or an
    engineering value. A field the record does not state is shown as absent.
  * It never turns a missing value into a default, and never converts a nominal bolt size
    into a hole diameter.
  * Where the data a row would need cannot be obtained from an existing interface, the row
    states the absence rather than filling it — see `LIMITATION_*` below.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.assembly_membership import (
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    assembly_membership_across_pages,
    stated_references,
)
from app.cad_engine.assembly_schedule import AssemblySchedule
from app.cad_engine.member_positions import (
    MemberPositionDecision,
    decisions_from_rows as position_decisions_from_rows,
)
from app.cad_engine.project_coordinate_frames import current_frame
from app.cad_engine.member_assembly_membership_decisions import (
    decisions_from_rows as membership_decisions_from_rows,
)
from app.cad_engine.member_mark_identities import (
    decisions_from_rows as identity_decisions_from_rows,
)
from app.cad_engine.member_section_identities import (
    MemberSectionDecision,
    decisions_from_rows,
    governing_decisions,
)
from app.production_assembly_schedule import (
    AssemblyEvidenceUnavailable,
    ProjectDecisions,
    assembly_schedule_for_project,
)
from app.production_connection_review import build_workflow_review, section_matcher_for_review
from app.review_ui import render
from app.validation.member_readiness import (
    REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,
    MemberReadinessFinding,
    preflight_members,
)

__all__ = [
    "REQUIREMENT_RECORDED",
    "REQUIREMENT_CAPTURED",
    "REQUIREMENT_MISSING",
    "REQUIREMENT_MEMBER_PLACEMENT",
    "REQUIREMENT_STATES",
    "BOUNDARY",
    "MemberEvidence",
    "RequirementEvidence",
    "ConnectionEvidence",
    "ProvenanceStatement",
    "AssemblyScheduleView",
    "ReviewerEvidence",
    "build_reviewer_evidence",
    "render_reviewer_evidence",
]

#: The three honest states a requirement can be in, and nothing in between. A requirement
#: is RECORDED when a human answer stands for it, CAPTURED when only the extraction's own
#: value is present (usable, unconfirmed), and MISSING when neither exists. The mapping
#: from the task's own `resolved` / `current_value` is the whole of the rule.
REQUIREMENT_RECORDED = "RECORDED"
REQUIREMENT_CAPTURED = "CAPTURED"
REQUIREMENT_MISSING = "MISSING"
REQUIREMENT_STATES = (REQUIREMENT_RECORDED, REQUIREMENT_CAPTURED, REQUIREMENT_MISSING)

#: Member placement is not a 7AC task — it is the readiness diagnostic's own drawing
#: blocker, because no source for a placement exists. It is named here so the page can
#: state it beside the connection requirements without pretending it is one of them.
REQUIREMENT_MEMBER_PLACEMENT = "MEMBER_PLACEMENT"

#: What this page is, stated once so the rendering and the tests share one sentence.
BOUNDARY = (
    "This page is a viewer. It reads the project's recorded extraction and the existing "
    "review contract and shows what they hold. It creates nothing, resolves nothing, "
    "generates no drawing and changes no state.",
    "The readiness findings are diagnostics. A remedy names the decision that must be "
    "made about a member's source data; it is not a gate and it decides nothing here.",
    "A field the record does not state is shown as absent. Nothing on this page is "
    "invented, defaulted, converted or inferred.",
)


@dataclasses.dataclass(frozen=True)
class ProvenanceStatement:
    """Which reference dataset the section answers were read from, as the matcher stated
    it. Every field is the matcher's own or None; nothing is reconstructed."""
    source_kind: str | None
    identity_status: str | None
    reference_data_digest: str | None
    statement: str
    missing: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class MemberEvidence:
    """One source-derived member, beside the catalogue's answer and the readiness finding.

    `section_token` is the drawing's own string, VERBATIM. `catalogue_name` is set only
    for an exact catalogue identity; `alternative_name` is what a matcher offered when it
    was not identity, and is never promoted to one."""
    mark: str | None
    section_token: str | None
    source_drawing: str | None
    source_page: int | None
    length_mm: float | None
    catalogue_name: str | None
    resolution: str | None
    alternative_name: str | None
    remedy: str
    placement_blocked: bool
    notes: tuple[str, ...]
    #: The assembly the SOURCE states this member belongs to, VERBATIM, or None when no page states
    #: one. A source fact only — it is never derived from a mark, a nearby label or a GA location.
    assembly_reference: str | None = None
    #: The all-pages membership classification (EXPLICIT / UNRESOLVED), its reason, and the pages
    #: that support it — computed over EVERY capture, never only the first occurrence.
    assembly_state: str = ASSEMBLY_MEMBERSHIP_UNRESOLVED
    assembly_reason: str | None = None
    assembly_provenance: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class RequirementEvidence:
    """One input a connection's review requires, and its honest state.

    `current_value` is the extraction's own value verbatim; `recorded_value` is the
    recorded human answer verbatim; each is None when it does not exist. `source` names
    where the requirement came from — the existing task contract, or the readiness
    diagnostic for member placement."""
    title: str
    field: str | None
    question: str
    state: str
    required: bool
    current_value: str | None
    recorded_value: str | None
    allowed_options: tuple[str, ...]
    answer_type: str
    source: str

    def __post_init__(self) -> None:
        if self.state not in REQUIREMENT_STATES:
            raise ValueError(f"state must be one of {list(REQUIREMENT_STATES)} (got {self.state!r}).")


@dataclasses.dataclass(frozen=True)
class ConnectionEvidence:
    """One connection's members and requirements, as the contract and captures state them."""
    package_id: str
    connection_id: str | None
    detail_reference: str | None
    source_drawing: str | None
    source_page: int | None
    decision: str
    member_marks: tuple[str, ...]
    members: tuple[MemberEvidence, ...]
    requirements: tuple[RequirementEvidence, ...]
    summary: str


@dataclasses.dataclass(frozen=True)
class AssemblyScheduleView:
    """The requested assembly's composed schedule, or the statement that it is UNAVAILABLE.

    Exactly one of `schedule` and the unavailable pair is set. `unavailable_code` is
    `AssemblyEvidenceUnavailable`'s own code — the project is unknown, or it carries no recorded
    reading — and is never rendered as an EMPTY schedule. An EMPTY schedule is a statement about
    the assembly; an unavailable one is a statement about the reader.
    """
    requested_assembly: str
    schedule: AssemblySchedule | None = None
    unavailable_code: str | None = None
    unavailable_detail: str | None = None

    @property
    def unavailable(self) -> bool:
        return self.unavailable_code is not None


@dataclasses.dataclass(frozen=True)
class ReviewerEvidence:
    """One project's reviewer evidence, as plain data. `connections` is the contract's own
    order; `members` are the members each connection references, resolved against the
    project's recorded captures."""
    project_id: str
    document_id: str | None
    refusal_code: str
    refusal_detail: str
    identity: tuple[tuple[str, str], ...]
    coverage: tuple[tuple[str, str], ...]
    provenance: ProvenanceStatement
    connections: tuple[ConnectionEvidence, ...]
    limitations: tuple[str, ...]
    #: J63E1 — the section-identity decisions recorded for this project, newest revision
    #: first. Empty when none is recorded (the ordinary state). A RESOLVED decision names a
    #: catalogue section; a RESOLVED_HUMAN one is a HUMAN decision and is shown as such.
    decisions: tuple[MemberSectionDecision, ...] = ()
    #: J63E2 — the placement decisions recorded for this project, newest revision first.
    #: A SUPPLIED one states a human's coordinates in a frame they declared; an UNRESOLVED
    #: one states that no placement could be established. Neither is a gate outcome.
    positions: tuple[MemberPositionDecision, ...] = ()
    #: J63E4 — which decisions are IN FORCE. A (mark, revision) pair is in force when it is
    #: the highest revision recorded for that mark; every other row is superseded history and
    #: is shown as such. This repeats NO rule: it is the same "highest revision per mark" the
    #: reconstruction applies, computed here only to label the page.
    active_decisions: frozenset = frozenset()
    active_positions: frozenset = frozenset()
    #: STAGE 7L-W — the MARK IDENTITY decisions recorded for this project, newest revision first.
    #: Empty when none is recorded (the ordinary state). A RESOLVED one names which of the
    #: captures' conflicting SPELLINGS is one member, and the document that supports it. It is
    #: shown as the human record it is: it sets no gate and its absence is not a finding.
    mark_identities: tuple = ()
    #: STAGE 7L-W — the ASSEMBLY MEMBERSHIP decisions recorded for this project, newest revision
    #: first. A RESOLVED one names the assembly a human approved for one mark, and the document
    #: and page that support the claim; the CAPTURED references are carried on the record beside
    #: it, so the page can show the disagreement the decision settled.
    memberships: tuple = ()
    #: J63E6 — the coordinate frame IN FORCE, or None when the project has declared none. A
    #: placement is in force only when it references this frame; the page shows the whole
    #: declaration so a reviewer can judge it, and states that it is a human declaration.
    frame: object = None
    #: J63E8 — the project's OWN document the frame cites, as that document's row states it
    #: (file name, role, revision label, page count), or None when none was cited or the id
    #: matches no document of the project. Never inferred, and its ROLE is shown as what the
    #: record says, never as proof that the frame is authoritative.
    frame_source_document: object = None
    boundary: tuple[str, ...] = BOUNDARY
    #: The REQUESTED-assembly membership view, present only when the caller asked about one
    #: assembly. It lists every captured mark classified against that assembly — a source
    #: statement, never an inference — and is None when no assembly was requested.
    assembly_membership: AssemblyMembershipEvidence | None = None
    #: STAGE 7L-X — the requested assembly's COMPOSED schedule, present only when the caller
    #: asked about one assembly. This is the same boundary the reviewed resolution route uses,
    #: composed from the project's recorded readings and its APPROVED decisions. The schedule is
    #: shown as what the evidence and decisions state — never as a drawing, an approval or a
    #: release. `schedule is None` with an unavailable code means the records could not be read;
    #: it is never an empty assembly.
    assembly_schedule: AssemblyScheduleView | None = None


# --------------------------------------------------------------------------------------
# Inputs — each read through an existing interface, never a second read.
# --------------------------------------------------------------------------------------
def _pages(reconstructed) -> tuple[Mapping[str, Any], ...]:
    """The project's recorded capture pages, including the accumulated continuation slice.

    Read off J24A's own reconstruction (`accumulated.pages`), which is the capture's own
    container form. This is the drawing's own reading; it is never the persisted
    `steel_members` identity, which is downstream of the matching this page must show."""
    if reconstructed is None:
        return ()
    accumulated = getattr(reconstructed, "accumulated", None)
    pages = getattr(accumulated, "pages", None) or ()
    return tuple(page for page in pages if isinstance(page, Mapping))


def _source_members(pages: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The members the drawing states, keyed by mark — the pipeline's own consolidation
    (`{row["mark"]: row}`) so the first occurrence of a mark stands, exactly as it does
    when members are persisted. A member with no mark carries no identity and is skipped
    rather than given one."""
    keyed: dict[str, dict[str, Any]] = {}
    for page in pages:
        page_number = page.get("page_number")
        drawing = page.get("drawing_number") or page.get("drawing_title")
        for raw in page.get("raw_members") or ():
            if not isinstance(raw, Mapping):
                continue
            mark = raw.get("mark")
            if not mark or mark in keyed:
                continue
            keyed[mark] = {
                "mark": mark,
                "section": raw.get("section"),
                "length_mm": raw.get("length_mm"),
                "source_page": page_number,
                "source_drawing": drawing,
                "assembly_reference": raw.get("assembly_reference"),
            }
    return keyed


def _recorded_decisions(project_id: str, repository) -> tuple[MemberSectionDecision, ...]:
    """The project's recorded section-identity decisions, or none.

    Read through the SAME store seam the reconstruction uses. A store that does not expose the
    read (every double predating J63E1) states no decision — the ordinary state — rather than
    an error; the store is never written to.
    """
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "member_section_decisions_for_project", None)
    if not callable(read):
        return ()
    return decisions_from_rows(read(project_id))


def _recorded_identity_decisions(project_id: str, repository) -> tuple:
    """The project's recorded MARK IDENTITY decisions, or none.

    Read through the SAME store seam `_recorded_decisions` uses, and read-only. A store that does
    not expose the read (every double predating 7L-T) states no decision — the ordinary state —
    rather than an error.
    """
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "member_mark_identity_decisions_for_project", None)
    if not callable(read):
        return ()
    return identity_decisions_from_rows(read(project_id))


def _recorded_membership_decisions(project_id: str, repository) -> tuple:
    """The project's recorded ASSEMBLY MEMBERSHIP decisions, or none. The same seam, read-only."""
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "member_assembly_membership_decisions_for_project", None)
    if not callable(read):
        return ()
    return membership_decisions_from_rows(read(project_id))


def _active_pairs(records) -> frozenset:
    """The decision identities IN FORCE among `records`.

    M66F: a scoped decision is ordered by `(member_id, decision_sequence)`; a legacy
    decision keeps the original `(member_mark, review_revision)` rule. This mirrors
    `governing_decisions`, so a same-review correction is labelled correctly: the later
    sequence is in force, the earlier row remains visible as superseded history.
    """
    by_member, by_mark = governing_decisions(records)
    superseded = {
        record.supersedes_decision_id for record in records
        if record.supersedes_decision_id is not None
    }
    # The governing row per subject is in force; a row explicitly named by a supersession is
    # history even when it was once that subject's highest. This is how a scoped correction
    # of a legacy mark-scoped decision is labelled correctly.
    active = [
        decision for decision in (*by_member.values(), *by_mark.values())
        if decision.decision_id not in superseded
    ]
    return frozenset(decision.active_key for decision in active)


def _current_frame(project_id: str, repository):
    """The project's frame in force, read through the same store seam, or None."""
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "current_project_coordinate_frame", None)
    rows = read(project_id) if callable(read) else None
    if rows is None:
        return None
    return current_frame([rows] if isinstance(rows, Mapping) else rows)


def _frame_source_document(project_id: str, repository, frame):
    """The project's own document the frame cites, or None when none is stated.

    Resolved from the project's DOCUMENT ROWS and nothing else: an id matching no document of
    this project yields None rather than a guessed name, role or revision.
    """
    if frame is None or not getattr(frame, "evidence_document_id", None):
        return None
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "project_documents_for_project", None)
    if not callable(read):
        return None
    for row in read(project_id) or ():
        if isinstance(row, Mapping) and row.get("id") == frame.evidence_document_id:
            return dict(row)
    return None


def _active_position_pairs(records, frame) -> frozenset:
    """The (mark, revision) pairs IN FORCE for placements: the highest revision per mark AND a
    SUPPLIED placement referencing the frame in force. With no frame in force, nothing is."""
    highest: dict[str, MemberPositionDecision] = {}
    for record in records:
        prior = highest.get(record.member_mark)
        if prior is None or record.review_revision > prior.review_revision:
            highest[record.member_mark] = record
    if frame is None:
        return frozenset()
    return frozenset(
        (record.member_mark, record.review_revision)
        for record in highest.values()
        if record.supplied and record.frame_id == frame.frame_id
    )


def _recorded_positions(project_id: str, repository) -> tuple[MemberPositionDecision, ...]:
    """The project's recorded placement decisions, or none. Read through the same store seam."""
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store
    read = getattr(store, "member_position_decisions_for_project", None)
    if not callable(read):
        return ()
    return position_decisions_from_rows(read(project_id))


def _provenance(section_matcher) -> ProvenanceStatement:
    """The matcher's own reference identity, verbatim. A matcher that does not state one
    states none — that absence is recorded, never filled in."""
    identity = getattr(section_matcher, "reference_identity", None)
    if identity is None:
        return ProvenanceStatement(
            source_kind=None, identity_status=None, reference_data_digest=None,
            statement=(
                "The reference dataset this reading consulted was not stated by the "
                "matcher. No source kind, version status or digest is invented here."
            ),
            missing=("source_kind", "identity_status", "reference_data_digest"),
        )
    source_kind = getattr(identity, "source_kind", None)
    identity_status = getattr(identity, "identity_status", None)
    digest = getattr(identity, "reference_data_digest", None)
    missing = tuple(
        name for name, value in (
            ("source_kind", source_kind),
            ("identity_status", identity_status),
            ("reference_data_digest", digest),
        ) if value is None
    )
    statement = (
        "Section matching in this view was performed against the live steel_sections "
        "catalogue (LIVE_SUPABASE), which is UNVERSIONED: it declares no catalogue "
        "version. The digest is a content fingerprint of the rows the matcher actually "
        "loaded, not an approved version."
    )
    return ProvenanceStatement(
        source_kind=source_kind, identity_status=identity_status,
        reference_data_digest=digest, statement=statement, missing=missing,
    )


# --------------------------------------------------------------------------------------
# Composition.
# --------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class AssemblyMemberEvidence:
    """One fabrication mark, classified against a REQUESTED assembly.

    `observed_references` is what the SOURCE states for this mark, across every readable page
    (verbatim, any assembly, or empty). `state`/`reason`/`provenance` answer the DIFFERENT question
    — is the mark in the requested assembly — with the resolver's own result.
    """
    mark: str
    observed_references: tuple[str, ...]
    state: str
    reason: str
    provenance: tuple[str, ...] = ()

    @property
    def explicit(self) -> bool:
        return self.state == ASSEMBLY_MEMBERSHIP_EXPLICIT


@dataclasses.dataclass(frozen=True)
class AssemblyMembershipEvidence:
    """A REQUESTED assembly, and every captured mark classified against it.

    `members` lists the marks the AVAILABLE captures record — not a claim that the project has no
    other members. `note` states the reading of the whole view, and never lets an assembly with no
    EXPLICIT mark read as a verified empty one.
    """
    requested_assembly: str
    members: tuple[AssemblyMemberEvidence, ...]
    note: str

    @property
    def explicit_marks(self) -> tuple[str, ...]:
        return tuple(member.mark for member in self.members if member.explicit)

    @property
    def unresolved_marks(self) -> tuple[str, ...]:
        return tuple(member.mark for member in self.members if not member.explicit)


def _assembly_membership_evidence(requested_assembly: str, pages: Sequence[Mapping[str, Any]],
                                  marks: Sequence[str]) -> AssemblyMembershipEvidence:
    """Every captured mark classified against ONE requested assembly, over ALL captures.

    The classification is the resolver's own — `assembly_membership_across_pages(mark, pages,
    requested_assembly=...)` — so a mark is EXPLICIT only when a source page explicitly places it
    in the requested assembly. `observed_references` is a SEPARATE reading (what the source states,
    any assembly), so the two are never conflated. `marks` is the set the captures actually
    record; the note says so, and refuses to let "no EXPLICIT mark" read as a verified empty
    assembly.
    """
    members: list[AssemblyMemberEvidence] = []
    for mark in marks:
        result = assembly_membership_across_pages(mark, pages,
                                                  requested_assembly=requested_assembly)
        members.append(AssemblyMemberEvidence(
            mark=mark, observed_references=stated_references(mark, pages),
            state=result.state, reason=result.reason, provenance=result.provenance))
    explicit = [member for member in members if member.explicit]
    if not members:
        note = ("No fabrication mark is recorded in the available captures for this project, so "
                f"nothing is classified against {requested_assembly}. This is NOT a verified empty "
                "assembly.")
    elif not explicit:
        note = (f"No available source page explicitly places a mark in {requested_assembly}. This "
                "is the state of the AVAILABLE capture set — it is NOT a verified empty assembly, "
                "and it is NOT proof that no member belongs to it.")
    else:
        note = (f"{len(explicit)} mark(s) are EXPLICITLY placed in {requested_assembly} by the "
                "source pages named below. The list is bounded by the marks the available captures "
                "record; it is not a claim that the project has no other members.")
    return AssemblyMembershipEvidence(requested_assembly=requested_assembly, members=tuple(members),
                                      note=note)


def _assembly_membership_from_schedule(
        schedule, requested_assembly: str) -> AssemblyMembershipEvidence:
    """The requested assembly's membership, derived from the SAME project-wide composition that
    produced the schedule.

    This is used only when the document-scoped reconstruction supplied no marks — a project
    whose readings span several documents is refused by that reconstruction — while the
    schedule boundary could still read every recorded document. Deriving the view from the
    schedule's own rows keeps the page from stating "no fabrication mark is recorded" directly
    above a schedule that lists them. It reads nothing, invents no mark and decides nothing;
    every field is copied from the row the schedule already composed.
    """
    members = tuple(
        AssemblyMemberEvidence(
            mark=row.mark,
            observed_references=row.stated_assemblies,
            state=row.membership_state,
            reason=row.membership_reason,
            # The row's own source statements, which name the drawing and page each was read
            # from. They are the evidence this derived view rests on.
            provenance=row.statements,
        )
        for row in schedule.rows
    )
    if members:
        note = (
            f"{len(members)} mark(s) are classified from the SAME project-wide composition as "
            "the assembly schedule below. The document-scoped view supplied no marks, so this "
            "view is derived from the schedule's own rows and names the source statements the "
            "schedule carries. It is not a verified empty assembly and it is not a claim that "
            "the project has no other members."
        )
    else:
        note = (
            f"The composed schedule states no member for {requested_assembly}. This is a "
            "statement about the schedule's own evidence, not a claim that no member belongs to "
            "the assembly."
        )
    return AssemblyMembershipEvidence(requested_assembly=requested_assembly, members=members,
                                      note=note)


def _member_evidence(finding: MemberReadinessFinding,
                     source: Mapping[str, Any] | None,
                     membership=None) -> MemberEvidence:
    """One readiness finding as evidence. The finding is the authority; `source` only
    supplies the drawing/page the member was read from, and `membership`, when supplied, is the
    ALL-PAGES assembly-membership result — its stated reference, classification and provenance."""
    source = source or {}
    return MemberEvidence(
        mark=finding.mark,
        section_token=finding.section_token,
        source_drawing=source.get("source_drawing"),
        source_page=finding.source_page,
        length_mm=finding.length_mm,
        catalogue_name=finding.catalogue_name,
        resolution=finding.resolution,
        alternative_name=finding.alternative_name,
        remedy=finding.remedy,
        placement_blocked=REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED
        in finding.drawing_blockers,
        notes=tuple(finding.notes),
        assembly_reference=membership.assembly_reference if membership is not None
        else source.get("assembly_reference"),
        assembly_state=membership.state if membership is not None
        else ASSEMBLY_MEMBERSHIP_UNRESOLVED,
        assembly_reason=membership.reason if membership is not None else None,
        assembly_provenance=membership.provenance if membership is not None else (),
    )


def _requirement_evidence(task) -> RequirementEvidence:
    """One existing task as a requirement. The state is derived from the task's own
    `resolved` flag and `current_value` — the whole of the rule, no third state."""
    if task.resolved:
        state = REQUIREMENT_RECORDED
    elif task.current_value is not None:
        state = REQUIREMENT_CAPTURED
    else:
        state = REQUIREMENT_MISSING
    return RequirementEvidence(
        title=task.title,
        field=task.field,
        question=task.description,
        state=state,
        required=task.required,
        current_value=task.current_value,
        recorded_value=task.resolution_value,
        allowed_options=tuple(task.allowed_options or ()),
        answer_type=task.answer_type,
        source="review task",
    )


def _placement_requirement(members: Sequence[MemberEvidence]) -> RequirementEvidence | None:
    """The member-placement requirement, stated as the readiness diagnostic states it —
    NOT as a 7AC task, because none exists for it. Present only when a referenced member
    carries the placement blocker."""
    if not any(member.placement_blocked for member in members):
        return None
    return RequirementEvidence(
        title="Member placement",
        field=None,
        question=(
            "Where each member sits in project coordinates, and how it is oriented. No "
            "source-established placement exists, so this is a human decision; nothing "
            "here infers one from the connection, the mark, the order, the page or the "
            "member's length."
        ),
        state=REQUIREMENT_MISSING,
        required=True,
        current_value=None,
        recorded_value=None,
        allowed_options=(),
        answer_type="",
        source="member readiness diagnostic",
    )


def _connection_evidence(item, members_by_mark: Mapping[str, MemberEvidence],
                         findings_by_mark: Mapping[str, MemberReadinessFinding]) -> ConnectionEvidence:
    """One connection contract item as evidence. Members are the item's own referenced
    marks, each resolved against the readiness findings; a referenced mark with no finding
    is stated as absent rather than dropped."""
    marks = tuple(item.extracted.member_references or ())
    members = tuple(members_by_mark.get(mark) for mark in marks if mark in members_by_mark)
    requirements = tuple(_requirement_evidence(task) for task in item.tasks)
    placement = _placement_requirement(members)
    if placement is not None:
        requirements = requirements + (placement,)
    return ConnectionEvidence(
        package_id=item.identity.package_id,
        connection_id=item.identity.display_reference,
        detail_reference=item.evidence.detail_reference,
        source_drawing=item.evidence.drawing_number or item.evidence.source_drawing_id,
        source_page=item.evidence.source_page,
        decision=item.decision,
        member_marks=marks,
        members=members,
        requirements=requirements,
        summary=item.summary,
    )


def build_reviewer_evidence(
    project_id: str,
    *,
    document_id: str | None = None,
    section_matcher=None,
    repository=None,
    recorded_state=None,
    requested_assembly: str | None = None,
) -> ReviewerEvidence:
    """One project's reviewer evidence, as plain read-only data.

    `section_matcher`, `repository` and `recorded_state` are J24A's / the review surface's
    own seams, passed through unchanged so a caller (or a test) can stand in for them
    without a live database. The SAME matcher is used to reconstruct the review and to run
    the readiness findings, so the two cannot disagree.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")

    matcher = section_matcher if section_matcher is not None else section_matcher_for_review()
    review = build_workflow_review(
        project_id,
        document_id=document_id,
        section_matcher=matcher,
        repository=repository,
        recorded_state=recorded_state,
    )

    pages = _pages(review.reconstructed)
    sources = _source_members(pages)
    entries = tuple(sources[mark] for mark in sorted(sources))
    findings = preflight_members(entries, matcher) if entries else ()
    findings_by_mark = {finding.mark: finding for finding in findings}
    members_by_mark = {
        finding.mark: _member_evidence(
            finding, sources.get(finding.mark),
            membership=assembly_membership_across_pages(finding.mark, pages))
        for finding in findings
    }

    view = review.view
    items = ()
    if view is not None:
        items = tuple(view.review_items) + tuple(view.completed_items)
    connections = tuple(
        _connection_evidence(item, members_by_mark, findings_by_mark) for item in items
    )

    limitations: list[str] = []
    if review.reconstructed is None:
        limitations.append(
            "The project's reading could not be reconstructed, so no member or requirement "
            "is shown. This is J24A's own outcome, stated rather than worked around."
        )
    else:
        referenced = {mark for connection in connections for mark in connection.member_marks}
        unresolved = sorted(mark for mark in referenced if mark not in members_by_mark)
        if unresolved:
            limitations.append(
                "These referenced members have no source member recorded in the project's "
                "captures, so they are shown as absent: " + ", ".join(unresolved) + "."
            )
    if not connections:
        limitations.append(
            "No connection contract is available for this project at the current revision."
        )

    recorded_decisions = _recorded_decisions(project_id, repository)
    recorded_positions = _recorded_positions(project_id, repository)
    identity_decisions = _recorded_identity_decisions(project_id, repository)
    membership_decisions = _recorded_membership_decisions(project_id, repository)
    frame = _current_frame(project_id, repository)

    # The REQUESTED-assembly view, only when one was asked for. It is read off the SAME captures
    # the rest of the page reads, over EVERY page, and decides nothing.
    assembly_membership = None
    if isinstance(requested_assembly, str) and requested_assembly.strip():
        assembly_membership = _assembly_membership_evidence(
            requested_assembly.strip(), pages, tuple(sorted(sources)))

    # STAGE 7L-X — the SAME requested assembly, composed through the schedule boundary the
    # reviewed resolution route uses. The decisions are the ones this page ALREADY read — the
    # same records, not a second read — so the schedule cannot disagree with the decision tables
    # beside it. Unavailable evidence is a stated state, never an empty schedule.
    assembly_schedule = None
    if isinstance(requested_assembly, str) and requested_assembly.strip():
        requested = requested_assembly.strip()
        try:
            composed = assembly_schedule_for_project(
                project_id, requested, repository=repository,
                decisions=ProjectDecisions(
                    sections=recorded_decisions,
                    identities=identity_decisions,
                    memberships=membership_decisions,
                ),
            )
        except AssemblyEvidenceUnavailable as unavailable:
            assembly_schedule = AssemblyScheduleView(
                requested_assembly=requested,
                unavailable_code=unavailable.code,
                unavailable_detail=unavailable.detail,
            )
        else:
            assembly_schedule = AssemblyScheduleView(
                requested_assembly=requested, schedule=composed,
            )

    # The document-scoped reconstruction and the project-wide schedule read different scopes.
    # When the reconstruction supplied no marks but the schedule composed rows, the membership
    # view must come from the SAME evidence as the schedule; otherwise the page would report
    # "no fabrication mark is recorded" beside a schedule that lists them. A view that already
    # has members is left exactly as it was.
    if (
        assembly_schedule is not None
        and assembly_schedule.schedule is not None
        and assembly_schedule.schedule.rows
        and (assembly_membership is None or not assembly_membership.members)
    ):
        assembly_membership = _assembly_membership_from_schedule(
            assembly_schedule.schedule, assembly_schedule.requested_assembly)

    return ReviewerEvidence(
        project_id=project_id,
        document_id=document_id,
        refusal_code=review.refusal_code,
        refusal_detail=review.refusal_detail,
        identity=tuple(review.identity),
        coverage=tuple(review.coverage),
        provenance=_provenance(matcher),
        connections=connections,
        limitations=tuple(limitations),
        decisions=recorded_decisions,
        mark_identities=identity_decisions,
        memberships=membership_decisions,
        positions=recorded_positions,
        active_decisions=_active_pairs(recorded_decisions),
        active_positions=_active_position_pairs(recorded_positions, frame),
        frame=frame,
        frame_source_document=_frame_source_document(project_id, repository, frame),
        assembly_membership=assembly_membership,
        assembly_schedule=assembly_schedule,
    )


def render_reviewer_evidence(evidence: ReviewerEvidence) -> str:
    """The evidence as a page. Pure: it reads nothing, writes nothing and holds nothing."""
    return render.render_reviewer_evidence_page(
        evidence, action_prefix=f"/production/review/{evidence.project_id}"
    )
