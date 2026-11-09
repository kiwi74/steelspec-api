"""THE ASSEMBLY SCHEDULE — one assembly's members, as the RECORDED SOURCES state them.

WHAT THIS IS
============
One pure, read-only compositor answering ONE question about ONE assembly:

    "what does the source say this assembly is made of?"

It is the piece the pipeline is missing between an assembly's evidence and a fabrication
schedule. SteelSpec records members and connections, but the assembly->member relationship
(`assembly_reference`) is carried only inside the raw page capture: `pipeline._member_rows`
does not persist it and no assembly table exists. So "the members of A006" is addressable
ONLY by re-reading captures, and nothing did that in the schedule's own shape — a fabrication
sheet's material list is drawn one member at a time (`app.drawing_generator.material_list`),
and the assembly drawing builders draw no list at all.

WHAT IT DOES, AND THE ONE RULE
==============================
A member is INCLUDED when a source statement places it in the assembly — a member row whose own
`assembly_reference` names that assembly, the same explicit-only rule
`app.cad_engine.assembly_membership` enforces — and its values are taken from the rows that made
that statement.

A MEMBER WHOSE STATEMENTS CONFLICT IS INCLUDED AND FLAGGED, never silently dropped and never
silently trusted. That distinction is the whole point of the module: it is what makes a schedule
answerable rather than merely plausible. Concretely, for A006 it reports that PL032 is placed in
the assembly by two source statements that disagree about its section (`82x10FL` on the A006
sheet, `82x10PL` on the 054x sheet), while a third sheet states a DIFFERENT assembly altogether —
so the schedule is CONFLICTED, and it names the member and the disagreement.

WHAT IT IS NOT
==============
  * NOT a membership decision. It never establishes that a mark belongs to an assembly and never
    infers one from co-location, a similar section, length, a nearby label or a shared page.
  * NOT a weight or grade source. A unit weight comes ONLY from the catalogue row the CALLER
    supplies (the same `section_properties` a `ValidatedSteelMember` carries) and a grade ONLY
    from what the source states — neither is invented, and a total is reported only when every
    row has one.
  * NOT a drawing, a database read, or a model call. It composes the rows a fabrication sheet
    would print; it draws nothing and writes nothing.

A MARK SPELLED DIFFERENTLY IS A DIFFERENT MARK. The mark match is the existing exact one, so
`054x` and `054X` are two marks and a corroborating statement spelled in another case is invisible
here. That is the existing resolver's rule, deliberately unchanged — this module does not get to
widen an identity to make a schedule look better.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.cad_engine.assembly_membership import (
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    assembly_membership_across_pages,
    stated_references,
)
# MILESTONE 7L-T — the two HUMAN records a schedule may carry, both typed elsewhere and both
# applied only when a reviewer approved them. The captured value is never replaced: the record
# is exposed BESIDE it, with its own provenance.
from app.cad_engine.member_assembly_membership_decisions import (
    MembershipProjection,
    project_membership_decisions,
)
from app.cad_engine.member_mark_identities import (
    MarkIdentityProjection,
    project_mark_identities,
)
from app.cad_engine.member_section_identities import MemberSectionDecision
from app.drawing_generator.material_list import material_list_row

__all__ = [
    "ASSEMBLY_SCHEDULE_COMPLETE",
    "ASSEMBLY_SCHEDULE_CONFLICTED",
    "ASSEMBLY_SCHEDULE_EMPTY",
    "ASSEMBLY_SCHEDULE_STATES",
    "AssemblyScheduleRow",
    "AssemblySchedule",
    "assembly_schedule",
]

#: The schedule's own three states. CONFLICTED is not a failure of this module — it is the honest
#: verdict on a schedule whose source evidence does not agree with itself.
ASSEMBLY_SCHEDULE_COMPLETE = "COMPLETE"
ASSEMBLY_SCHEDULE_CONFLICTED = "CONFLICTED"
ASSEMBLY_SCHEDULE_EMPTY = "EMPTY"
ASSEMBLY_SCHEDULE_STATES = (
    ASSEMBLY_SCHEDULE_COMPLETE, ASSEMBLY_SCHEDULE_CONFLICTED, ASSEMBLY_SCHEDULE_EMPTY,
)

#: The capture row's own field names — the schema the extraction writes and every reader reads.
MARK_KEY = "mark"
ASSEMBLY_REFERENCE_KEY = "assembly_reference"
SECTION_KEY = "section"
LENGTH_KEY = "length_mm"
QUANTITY_KEY = "quantity"


def _distinct_in_order(values) -> tuple[str, ...]:
    """The distinct values, in FIRST-APPEARANCE order — never sorted.

    The order of a row's stated assemblies is the sources' own page order, which is what a
    reader checks against the drawings; sorting it would be this module's order, not theirs.
    """
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _stating_rows(pages: Sequence[Any], assembly_reference: str) -> list[tuple[Any, Any]]:
    """`(page, row)` for every member row whose OWN `assembly_reference` names the assembly."""
    stating: list[tuple[Any, Any]] = []
    for page in pages:
        if not isinstance(page, Mapping):
            continue
        for row in page.get("raw_members") or ():
            if isinstance(row, Mapping) and row.get(ASSEMBLY_REFERENCE_KEY) == assembly_reference:
                stating.append((page, row))
    return stating


def _cite(page: Any, row: Any) -> str:
    """One statement, cited by the drawing and page it came from.

    Page numbers collide across documents, so the drawing number is what actually addresses
    the sheet. The VALUES in the citation are the CAPTURE's own, and it says so: a capture can
    misread a printed value (`82x10FL` for `82X10PL`, `81x10PL` for `82X10PL`), and a citation
    that presented the capture's value as the page's printed value would be a false record of
    what the drawing states. The page is the address; the capture is the reading.
    """
    return (f"drawing {page.get('drawing_number')!r} page {page.get('page_number')}: "
            f"the capture recorded assembly_reference {row.get(ASSEMBLY_REFERENCE_KEY)!r}, "
            f"section {row.get(SECTION_KEY)!r}, quantity {row.get(QUANTITY_KEY)!r}, "
            f"length {row.get(LENGTH_KEY)!r}")


def _contradicting_rows(
    pages: Sequence[Any], spellings: Sequence[str], assembly_reference: str,
) -> list[tuple[Any, Any]]:
    """`(page, row)` for every row naming this mark under a DIFFERENT assembly.

    These are NOT statements about the assembly being composed, so they never enter a row's
    `statements`. They are still evidence the schedule depends on: they are why the membership is
    CONFLICTING, and a reader must be able to check them against the sheet that printed them.
    `stated_assemblies` has always COUNTED them; this citation is what makes the count auditable.
    """
    names = set(spellings)
    contradicting: list[tuple[Any, Any]] = []
    for page in pages:
        if not isinstance(page, Mapping):
            continue
        for row in page.get("raw_members") or ():
            if not isinstance(row, Mapping) or row.get(MARK_KEY) not in names:
                continue
            stated = row.get(ASSEMBLY_REFERENCE_KEY)
            if isinstance(stated, str) and stated.strip() and stated != assembly_reference:
                contradicting.append((page, row))
    return contradicting


def _agreed(values: list[Any], label: str, mark: str, conflicts: list[str]) -> Any:
    """The value the statements agree on — or the first one, with the disagreement NAMED.

    The first statement in capture order wins so the row is deterministic; the conflict it loses
    is recorded, never hidden, and it is what makes the row untrustworthy.
    """
    distinct: list[Any] = []
    for value in values:
        if value not in distinct:
            distinct.append(value)
    if len(distinct) > 1:
        conflicts.append(f"the statements disagree on {label}: "
                         + ", ".join(repr(value) for value in distinct))
    return distinct[0] if distinct else None


@dataclasses.dataclass(frozen=True)
class AssemblyScheduleRow:
    """One scheduled member: what the source states for it, and how far that can be trusted.

    `membership_state`/`membership_reason` are `assembly_membership`'s own verdict, unchanged.
    `stated_assemblies` is EVERY assembly the sources name for this mark — so a row placed in
    this assembly by one sheet and in another by a second sheet shows both.
    """
    mark: str
    section: str | None
    length_mm: float | int | None
    quantity: int | None
    grade: str
    membership_state: str
    membership_reason: str
    stated_assemblies: tuple[str, ...]
    statements: tuple[str, ...]
    conflicts: tuple[str, ...]
    unit_weight_kg_per_m: float | None
    total_weight_kg: float | None
    #: MILESTONE 7L-T — every CAPTURED spelling this row stands for, verbatim. One entry unless a
    #: human approved an identity that merged several; the spellings are never replaced by it.
    drawing_tokens: tuple[str, ...] = ()
    identity_decision_kind: str | None = None
    identity_provenance: str | None = None
    #: The SECTION a human approved for this identity, and the decision that carries it — exposed
    #: BESIDE `section`, which stays exactly what the captures recorded.
    approved_section: str | None = None
    section_decision_kind: str | None = None
    section_provenance: str | None = None
    #: STAGE 7L-U — the assembly a HUMAN approved for this mark, and the decision that carries it,
    #: exposed BESIDE `stated_assemblies`/`membership_reason`, which stay what the captures said.
    approved_membership: str | None = None
    membership_decision_kind: str | None = None
    membership_provenance: str | None = None
    #: The conflicts an APPROVED decision did not settle. `conflicts` stays factual — the sources
    #: still disagree — and only these block, so a settled disagreement does not keep refusing
    #: the sheet while the record of it survives.
    unresolved_conflicts: tuple[str, ...] = ()
    #: Citations of the rows that name this mark under a DIFFERENT assembly. They are not
    #: statements about the assembly being composed, so they stay out of `statements`; they are
    #: cited here so the contradiction reported by `stated_assemblies`/`membership_reason` can be
    #: checked against the sheet that printed it. Empty when no readable page states another
    #: assembly for this mark.
    contradicting_statements: tuple[str, ...] = ()

    @property
    def scheduled(self) -> bool:
        """Whether the row carries everything a schedule row needs to be printed."""
        return (isinstance(self.section, str) and bool(self.section.strip())
                and isinstance(self.length_mm, (int, float))
                and not isinstance(self.length_mm, bool) and self.length_mm > 0
                and isinstance(self.quantity, int) and not isinstance(self.quantity, bool)
                and self.quantity >= 1)

    @property
    def placed(self) -> bool:
        """Whether this mark is placed in THIS assembly — by the sources, or by a human.

        The sources' answer is `membership_state`; a decision can only ADD placement where the
        sources left it unresolved, never remove placement they stated.
        """
        return (self.membership_state == ASSEMBLY_MEMBERSHIP_EXPLICIT
                or self.approved_membership is not None)

    @property
    def trustworthy(self) -> bool:
        """PLACED, complete, and left with nothing UNSETTLED.

        A conflict a human settled no longer blocks — but it is still reported in `conflicts`, and
        the captured membership statement stays in `membership_state`/`stated_assemblies`, because
        the sources really do disagree and the record of that must survive the decision.
        """
        return self.placed and not self.unresolved_conflicts and self.scheduled

    @property
    def weight_stated(self) -> bool:
        return self.total_weight_kg is not None


@dataclasses.dataclass(frozen=True)
class AssemblySchedule:
    """One assembly's schedule: its rows, and the verdict those rows add up to."""
    assembly_reference: str
    rows: tuple[AssemblyScheduleRow, ...]
    state: str

    def of(self, state: str) -> tuple[AssemblyScheduleRow, ...]:
        return tuple(row for row in self.rows if row.membership_state == state)

    @property
    def marks(self) -> tuple[str, ...]:
        return tuple(row.mark for row in self.rows)

    @property
    def untrustworthy(self) -> tuple[AssemblyScheduleRow, ...]:
        """Every row a fabrication schedule may not yet be issued from."""
        return tuple(row for row in self.rows if not row.trustworthy)

    @property
    def total_mass_kg(self) -> float | None:
        """The assembly's mass — ONLY when every row states a weight. A partial sum would be a
        number for something that is not the assembly, so it is not offered."""
        totals = [row.total_weight_kg for row in self.rows]
        if not totals or any(total is None for total in totals):
            return None
        return sum(totals)

    @property
    def spelling_variants(self) -> tuple[tuple[str, ...], ...]:
        """Groups of marks in THIS schedule whose spellings differ only by letter case.

        A SPELLING OBSERVATION, NOT AN IDENTITY CLAIM. The rows are not merged, not treated as one
        member and not re-addressed: the existing rule is that a mark spelled differently IS a
        different mark, and widening an identity to tidy a schedule is not this module's to do. It
        is reported because two rows for one member would double-count material, and only a human
        can say whether they are one.
        """
        groups: dict[str, list[str]] = {}
        for row in self.rows:
            groups.setdefault(row.mark.casefold(), []).append(row.mark)
        return tuple(tuple(marks) for marks in groups.values() if len(set(marks)) > 1)

    def summary(self) -> str:
        return (f"{self.assembly_reference} | {len(self.rows)} member(s) | {self.state} | "
                f"trustworthy {len(self.rows) - len(self.untrustworthy)} | "
                f"weights stated {sum(1 for r in self.rows if r.weight_stated)}")


def assembly_schedule(
    assembly_reference: str,
    captures: Sequence[Any] | None,
    *,
    section_properties_for: Callable[[str], Mapping[str, Any] | None] | None = None,
    grade: str | None = None,
    identities: Sequence[Any] | None = None,
    sections: Sequence[Any] | None = None,
    memberships: Sequence[Any] | None = None,
) -> AssemblySchedule:
    """The schedule of ONE assembly, composed from the recorded page captures.

    `section_properties_for` is the caller's catalogue lookup — the SAME seam the drawing path
    uses — so a unit weight is read from a matched catalogue row and from nowhere else; supplying
    none yields rows with no weight rather than a guessed one. `grade` is the grade the source
    states for the assembly, or None.

    `memberships` (7L-U) are recorded ASSEMBLY MEMBERSHIP decisions. A mark the captures left
    unplaced is placed ONLY by an approved decision naming THIS assembly — and a mark two approved
    decisions place in DIFFERENT assemblies stays unplaced, because a human contradiction is not
    resolved by picking one.

    `identities` (7L-T) are recorded MARK IDENTITY decisions, and `sections` are recorded SECTION
    decisions. Each is applied ONLY when a reviewer APPROVED it — an unresolved or rejected
    decision changes nothing, which is what keeps a collision and a disagreement blocking until
    someone settles them. Neither replaces the evidence: the captured spellings and the captured
    section stay on every row, and the approved values are exposed beside them with their own
    provenance.
    """
    if not isinstance(assembly_reference, str) or not assembly_reference.strip():
        raise ValueError(f"assembly_reference must be a non-empty string "
                         f"(got {assembly_reference!r}).")
    reference = assembly_reference.strip()
    pages = tuple(captures or ())
    projection = project_mark_identities(identities or ())
    membership_projection = project_membership_decisions(memberships or ())
    contradictory = {mark for mark, _ in membership_projection.conflicting_marks()}

    # First appearance wins, so the rows come out in the SOURCE's own schedule order. The key is
    # the row's IDENTITY: without an approved decision that is the captured spelling itself, and
    # with one it is the canonical spelling the human named — so two recorded spellings of one
    # mark land in ONE row rather than two.
    statements: dict[str, list[tuple[Any, Any]]] = {}
    captured: dict[str, list[str]] = {}
    for page, row in _stating_rows(pages, reference):
        raw = row.get(MARK_KEY)
        if not (isinstance(raw, str) and raw.strip()):
            continue
        identity, _ = projection.identity_of(raw)
        statements.setdefault(identity, []).append((page, row))
        captured.setdefault(identity, [])
        if raw not in captured[identity]:
            captured[identity].append(raw)

    # THE LATEST DECISION PER MARK GOVERNS, exactly as the reconstruction's own projection reads
    # them: a later decision supersedes an earlier one WHETHER OR NOT it resolves, so a reviewer
    # who later records "I could not settle this" takes back their own earlier answer. Selecting
    # only the resolved ones would let a superseded approval keep placing a value nobody stands
    # behind any more.
    latest_sections: dict[str, MemberSectionDecision] = {}
    for decision in sections or ():
        prior = latest_sections.get(decision.member_mark)
        if prior is None or decision.review_revision >= prior.review_revision:
            latest_sections[decision.member_mark] = decision

    rows: list[AssemblyScheduleRow] = []
    for mark, mark_statements in statements.items():
        spellings = tuple(captured[mark])

        # Membership is the WEAKEST of the spellings this row covers: one spelling nobody placed
        # in the assembly leaves the identity unplaced, exactly as it was before the merge.
        memberships = [assembly_membership_across_pages(spelling, pages,
                                                        requested_assembly=reference)
                       for spelling in spellings]
        unresolved = [m for m in memberships if m.state != ASSEMBLY_MEMBERSHIP_EXPLICIT]
        membership = unresolved[0] if unresolved else memberships[0]

        conflicts: list[str] = []
        section = _agreed([row.get(SECTION_KEY) for _, row in mark_statements],
                          "section", mark, conflicts)
        length = _agreed([row.get(LENGTH_KEY) for _, row in mark_statements],
                         "length_mm", mark, conflicts)
        quantity = _agreed([row.get(QUANTITY_KEY) for _, row in mark_statements],
                           "quantity", mark, conflicts)

        identity_decision = next((d for d in projection.applied if d.covers(spellings[0])), None)
        # An approved membership counts only for the assembly being composed AND only when the
        # human did not contradict themselves about this mark.
        membership_decision = (None if mark in contradictory
                               else membership_projection.approved_for(mark, reference))
        # Only a decision that RESOLVES supplies a value; a latest-but-unresolved one takes the
        # approval away and leaves the disagreement blocking, which is what it says.
        section_decision = latest_sections.get(mark)
        if section_decision is not None and not section_decision.resolved:
            section_decision = None
        # A decision settles the SECTION disagreement and nothing else: a length or a quantity the
        # sources disagree about is still unsettled, and a decision about the section does not
        # reach it.
        unresolved_conflicts = tuple(
            conflict for conflict in conflicts
            if not (section_decision is not None and "section" in conflict)
        )

        unit = total = None
        properties = None
        if (isinstance(section, str) and section.strip()
                and isinstance(length, (int, float)) and not isinstance(length, bool)
                and length > 0
                and isinstance(quantity, int) and not isinstance(quantity, bool) and quantity >= 1):
            if section_properties_for is not None:
                properties = section_properties_for(section)
            built = material_list_row(mark=mark, section=section, grade=grade, length_mm=length,
                                      quantity=quantity, section_properties=properties)
            unit, total = built.unit_weight_kg_per_m, built.total_weight_kg
            grade = built.grade

        rows.append(AssemblyScheduleRow(
            mark=mark, section=section, length_mm=length, quantity=quantity,
            grade=grade if isinstance(grade, str) and grade.strip() else "NOT SPECIFIED",
            membership_state=membership.state, membership_reason=membership.reason,
            # First appearance across the spellings this row covers, in the SOURCE's own page
            # order — the same order a single-spelling row already reported, so merging spellings
            # adds a statement without reordering the ones already there.
            stated_assemblies=_distinct_in_order(
                reference for spelling in spellings
                for reference in stated_references(spelling, pages)),
            statements=tuple(_cite(page, row) for page, row in mark_statements),
            # A page that names this mark under ANOTHER assembly is a contradiction, not a
            # statement about this assembly — cited separately, never merged into `statements`.
            contradicting_statements=tuple(
                _cite(page, row)
                for page, row in _contradicting_rows(pages, spellings, reference)),
            conflicts=tuple(conflicts),
            unit_weight_kg_per_m=unit, total_weight_kg=total,
            drawing_tokens=spellings,
            identity_decision_kind=identity_decision.decision_kind if identity_decision else None,
            identity_provenance=identity_decision.provenance if identity_decision else None,
            approved_section=(section_decision.resolved_section_name
                              if section_decision is not None else None),
            section_decision_kind=(section_decision.decision_kind
                                   if section_decision is not None else None),
            section_provenance=(section_decision.provenance
                                if section_decision is not None else None),
            unresolved_conflicts=unresolved_conflicts,
            approved_membership=(membership_decision.assembly_reference
                                 if membership_decision is not None else None),
            membership_decision_kind=(membership_decision.decision_kind
                                      if membership_decision is not None else None),
            membership_provenance=(membership_decision.provenance
                                   if membership_decision is not None else None),
        ))

    schedule_rows = tuple(rows)
    # A SPELLING COLLISION IS A VERDICT TOO. Two rows that differ only by letter case mean one
    # member would be printed twice, so `state` cannot call the schedule complete while it stands;
    # the drawing builder refuses it independently, and a caller reading only `state` must not be
    # told the opposite of what the builder will do.
    folds: dict[str, set[str]] = {}
    for row in schedule_rows:
        folds.setdefault(row.mark.casefold(), set()).add(row.mark)
    collided = any(len(marks) > 1 for marks in folds.values())
    if not schedule_rows:
        state = ASSEMBLY_SCHEDULE_EMPTY
    elif any(not row.trustworthy for row in schedule_rows) or collided:
        state = ASSEMBLY_SCHEDULE_CONFLICTED
    else:
        state = ASSEMBLY_SCHEDULE_COMPLETE
    return AssemblySchedule(assembly_reference=reference, rows=schedule_rows, state=state)
