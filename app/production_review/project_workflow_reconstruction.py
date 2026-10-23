"""
Milestone J24A — THE PRODUCTION REVISION-0 7AJ PRODUCER.

WHAT THIS IS
============
The smallest production read seam that reconstructs the initial 7AJ workflow
(revision 0) from the raw AI capture J23 persists, plus the project, drawing-set,
drawing and page identities that were already authoritative:

    page_extraction_captures              the AI readings           (J23)
      -> begin_incremental_analysis       7AZ's own accumulation    (unchanged)
      -> intake_for_accumulated           7AZ's own intake seam     (unchanged)
      -> start_project_workflow           7AJ revision 0            (unchanged)
      -> build_review_snapshot            J22's own writer          (unchanged)

Nothing between those steps is re-implemented here. This module chooses which
persisted reading to use, refuses when the persisted record cannot support the
choice, and hands the result to the existing builders. It writes nothing, calls
no AI, resolves nothing, dispatches nothing and generates nothing.

WHERE THE AI READINGS COME FROM — THE ONE RULE
==============================================
Every AI reading in the reconstructed workflow comes from a
`page_extraction_captures.payload`. There is no second path:

  * `connections`, `steel_members` and `review_items` are NOT read to recreate a
    reading. They are downstream projections of a reading and have already lost
    what the capture holds.
  * The readings are selected by J23's own `authoritative_captures` — the latest
    attempt that parsed, or the latest attempt when none ever parsed — so a page
    read twice contributes exactly one reading and a permanently unparseable page
    stays represented as unparseable.
  * The payloads are handed to 7AZ and 7Y unmodified. They are never normalised,
    merged, deduplicated, reinterpreted or repaired on the way in.

THE ONE THING THAT IS NOT A READING, AND WHY IT IS READ
======================================================
`steel_members` IS read — for the member CONTEXT 7AC requires, never for a
reading. `build_exception_resolution_package` takes the project's validated
members and uses their marks as the authoritative member choices
(`exception_resolution._member_choices` returns `tuple(member_rows)`, the keys).
That set is the validated, persisted member record; deriving it from the capture's
`raw_members` instead would substitute unvalidated AI output for the validated
record 7AC is designed to consume. The distinction is the whole point: this module
reads persisted member IDENTITY, and never persisted ENGINEERING INTERPRETATION.

`member_placements` is deliberately EMPTY. It has no persisted source anywhere
(recorded in the J23 report), and an empty placement mapping is the truth about
what is known — not a default standing in for a value. Its consequence at
revision 0 is nil and its consequence later is a refusal: `start_project_workflow`
evaluates every connection WITHOUT member context, so no raw candidate can become
AUTO, and a later `resolve_project_connection` fails closed with the pipeline's
own "No member placement was supplied for mark …" rather than inventing geometry.

WHY THE DOCUMENT IS RESOLVED HERE, AND WHY IT CAN REFUSE
=======================================================
A `page_extraction_captures` row names its drawing, and a workflow is per project.
So the producer resolves the project's SOURCE DOCUMENT, and it refuses rather than
chooses when the persisted record does not identify exactly one:

  * no document of the project carries a reading  -> RECONSTRUCTION_NO_CAPTURE
  * more than one document carries readings       -> RECONSTRUCTION_AMBIGUOUS_DOCUMENT

Picking one of several would be deciding WHICH document the project's reading is,
which is a lifecycle decision this layer is not entitled to make. A project with
no persisted reading is NOT reconstructed and NOT backfilled: it refuses, and the
refusal is the honest statement of the gap.

ABSENCE, AND THE ONE REFUSAL THIS MODULE DOES NOT INVENT
=======================================================
`None` means the PROJECT does not exist — the absence of a project, never a blank
one, the same convention `repository.get_project` and `project_read` document.
Every other unmet precondition is a refusal, because the project exists and its
record is insufficient.

Two failures are raised by the authorities that own them and are NOT re-wrapped:
J23's `CaptureRefused` (a recorded reading is missing a field it must be selected
on) and 7AZ's `ValueError` (a page outside the document, a page recorded twice, or
a parse failure carrying content). Neither is mapped to a code of this module's
invention: inventing a code for someone else's refusal would be inventing an
explanation for it.

WHAT THIS MODULE NEVER DOES
===========================
No SQL, no new repository read, no new table, no migration. It reads three
existing repository functions plus J23's own capture reader, and it constructs no
`SectionMatcher`: the matcher is the caller's, because constructing the production
matcher performs a live catalogue read (`section_matcher.SectionMatcher.__init__`
executes a table select) and a read seam must not perform I/O the caller did not
ask for.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Any

from app.cad_engine.incremental_continuation import (
    AccumulatedAnalysis,
    begin_incremental_analysis,
    intake_for_accumulated,
)
from app.cad_engine.member_positions import (
    decisions_from_rows as position_decisions_from_rows,
    project_member_positions,
)
from app.cad_engine.member_section_identities import (
    SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED,
    SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE,
    SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH,
    SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH,
    MemberSectionDecision,
    SectionIdentityRefused,
    catalogue_binding_matches,
    decisions_from_rows,
    governing_decisions,
    project_section_identities,
)
from app.cad_engine.project_workflow import ProjectWorkflowState, start_project_workflow
from app.validation.evidence_quality_context import (
    quality_for_reconstruction,
    source_disagreements_by_package,
)
from app.engineering_data.page_extraction_capture import (
    accumulated_page_mappings,
    authoritative_captures,
)

__all__ = [
    "RECONSTRUCTION_REFUSALS",
    "RECONSTRUCTION_AMBIGUOUS_DOCUMENT",
    "RECONSTRUCTION_MIXED_IDENTITY",
    "RECONSTRUCTION_NO_CAPTURE",
    "RECONSTRUCTION_PAGE_COUNT_UNKNOWN",
    "RECONSTRUCTION_PROJECT_UNKNOWN",
    "RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN",
    "RECONSTRUCTION_SECTION_IDENTITY_REFUSED",
    "ReconstructionRefused",
    "ReconstructedProjectWorkflow",
    "reconstruct_project_workflow",
]

RECONSTRUCTION_PROJECT_UNKNOWN = "RECONSTRUCTION_PROJECT_UNKNOWN"
RECONSTRUCTION_NO_CAPTURE = "RECONSTRUCTION_NO_CAPTURE"
RECONSTRUCTION_AMBIGUOUS_DOCUMENT = "RECONSTRUCTION_AMBIGUOUS_DOCUMENT"
RECONSTRUCTION_MIXED_IDENTITY = "RECONSTRUCTION_MIXED_IDENTITY"
RECONSTRUCTION_PAGE_COUNT_UNKNOWN = "RECONSTRUCTION_PAGE_COUNT_UNKNOWN"
#: M60 — a recorded task establishes an attachment-placement requirement for a package id
#: this reconstruction does not have. The requirement is never dropped or reassigned.
RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN = (
    "RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN")
RECONSTRUCTION_SECTION_IDENTITY_REFUSED = "RECONSTRUCTION_SECTION_IDENTITY_REFUSED"

RECONSTRUCTION_REFUSALS = (
    RECONSTRUCTION_PROJECT_UNKNOWN,
    RECONSTRUCTION_NO_CAPTURE,
    RECONSTRUCTION_AMBIGUOUS_DOCUMENT,
    RECONSTRUCTION_MIXED_IDENTITY,
    RECONSTRUCTION_PAGE_COUNT_UNKNOWN,
    RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN,
    RECONSTRUCTION_SECTION_IDENTITY_REFUSED,
)


class ReconstructionRefused(ValueError):
    """No workflow was reconstructed, for the stated reason.

    A refusal is fail-closed: a caller that receives one has no workflow, no
    partial one, and nothing to review.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class ReconstructedProjectWorkflow:
    """One project's revision-0 workflow, and the record it was built from.

    `workflow` is a genuine 7AJ `ProjectWorkflowState` — the same object the
    in-process chain produces and the only thing J22's `build_review_snapshot`
    accepts. The remaining fields are the provenance a caller needs to state what
    the reconstruction read, without re-reading anything:

      - `drawing_id` / `drawing_set_id` the document the readings belong to
      - `page_count`           the document's own page count (never guessed)
      - `captures_read`        how many readings stood for a page
      - `capture_run_ids`      the extraction runs those readings came from, in
                               page order — the provenance J22 records verbatim
                               as `evidence_run_ids`
      - `accumulated`          7AZ's own accumulated state, which names every
                               page the document has and did not have read

    `parse_failed_pages` and `not_analysed_pages` are read off that accumulated
    state rather than recomputed here: one accounting, stated once.
    """

    project_id: str
    drawing_id: str
    drawing_set_id: str
    page_count: int
    workflow: ProjectWorkflowState
    accumulated: AccumulatedAnalysis
    captures_read: int
    capture_run_ids: tuple[str, ...]
    #: The durable document this lineage read (Milestone J61), or None when the drawing
    #: names none — a lineage created before J61, or one whose source could not be
    #: identified. It is stated rather than derived a second time, so a caller that
    #: EXPLICITLY selected a document can see which one the reconstruction used.
    document_id: str | None = None
    #: The SOURCE-EVIDENCE disagreements this reconstruction found, keyed by review_package_id:
    #: `(field, DISAGREES)` pairs for values the recorded drawing CONTRADICTS — and nothing else.
    #: EMPTY for every project whose drawing nobody has recorded expectations for, which is every
    #: project today, so an empty mapping is the ordinary state and changes no decision. Carried so
    #: the RESUME path, which rebuilds from this reconstruction, need not reconstruct a second time
    #: to state what the drawing contradicts (the same reason J47 carried `capture_run_ids`).
    source_disagreements_by_package_id: Mapping[str, tuple[tuple[str, str], ...]] = (
        dataclasses.field(default_factory=dict))

    @property
    def parse_failed_pages(self) -> tuple[Any, ...]:
        return tuple(self.accumulated.parse_failed_page_numbers)

    @property
    def not_analysed_pages(self) -> tuple[Any, ...]:
        return tuple(self.accumulated.not_analysed_page_numbers)

    @property
    def analysed_pages(self) -> tuple[Any, ...]:
        return tuple(self.accumulated.analysed_page_numbers)


def _text(value) -> str | None:
    """The value when it is a non-empty string, else None. Never coerced."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def _rows(value) -> tuple[Mapping, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(row for row in value if isinstance(row, Mapping))
    return ()


def _positive_int(value) -> int | None:
    """The value when it is a positive whole number, else None. A bool is not one."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _drawings_of_project(store, project_id: str) -> tuple[tuple[str, Mapping], ...]:
    """Every (drawing_set_id, drawing_row) the project has, in read order.

    The two reads are the existing ones and are unchanged: the sets the project
    has, then the drawings of each. No new query, no join, no count.
    """
    pairs: list[tuple[str, Mapping]] = []
    for drawing_set in _rows(store.drawing_sets_for_project(project_id)):
        set_id = _text(drawing_set.get("id"))
        if set_id is None:
            continue
        for drawing in _rows(store.drawings_for_drawing_set(set_id)):
            pairs.append((set_id, drawing))
    return tuple(pairs)


def _verified_rows(
    rows, *, project_id: str, drawing_id: str, drawing_set_id: str,
) -> tuple[Mapping, ...]:
    """The drawing's capture rows, refused unless every row agrees about where it belongs.

    The reader already filters by `drawing_id`, so this is a check on the record
    rather than on the query: a row that names another project or another drawing
    set is a reading filed under two identities at once, and a reconstruction that
    accepted it would mix documents. It is refused, not repaired.
    """
    verified = _rows(rows)
    for row in verified:
        if (row.get("drawing_id") != drawing_id
                or row.get("drawing_set_id") != drawing_set_id
                or row.get("project_id") != project_id):
            raise ReconstructionRefused(
                RECONSTRUCTION_MIXED_IDENTITY,
                f"a recorded reading for drawing {drawing_id} names project "
                f"{row.get('project_id')!r} and drawing set {row.get('drawing_set_id')!r}; "
                "a reading filed under another identity is never combined with this document's",
            )
    return verified


def _source_document_sha256(store, drawing_id: str) -> str | None:
    """The J61 `content_sha256` of the source document this lineage read, or None.

    ONE narrow read through the store's own `document_for_drawing` — the hop J60 identified as
    already sufficient (`drawings.document_id` → `project_documents`). Every case that cannot
    establish the identity returns None rather than a guess: a store without that read, a drawing
    that names no document (a DXF project, or one created before J61), a NULL hash — which means
    IDENTITY NOT PROVEN and is never a wildcard — and a read that fails. A caller given None
    states NO source hash, so a document-scoped expectation simply does not match.

    NEVER a fallback to something that merely looks like an identity: not the file name, not the
    drawing number, not the revision label, and not the reading's own digest.
    """
    reader = getattr(store, "document_for_drawing", None)
    if not callable(reader):
        return None
    try:
        document = reader(drawing_id)
    except Exception:
        return None
    value = document.get("content_sha256") if isinstance(document, Mapping) else None
    return value if isinstance(value, str) and value else None


def _member_rows(store, project_id: str) -> dict[str, Mapping]:
    """The project's validated members, keyed by mark — 7AC's member choices.

    M66F prefers the decision-context reader, which carries each row's own `id`, raw token
    and source drawing in a STABLE order. The old J21 reader is the fallback for a store
    double that predates the new read. A member without a mark carries no identity and is
    skipped rather than given one; a duplicate mark consolidates on the first row in the
    reader's order.
    """
    read = getattr(store, "member_decision_context_rows_for_project", None)
    rows = read(project_id) if callable(read) else store.member_rows_for_project(project_id)
    keyed: dict[str, Mapping] = {}
    for row in _rows(rows):
        mark = row.get("mark")
        if mark and mark not in keyed:
            keyed[mark] = row
    return keyed


def _decision_was_recorded_by(
    decision: MemberSectionDecision, max_recorded_at: str | None,
) -> bool:
    """Whether a decision existed at the historical evidence's own recording time.

    A same-review-revision correction is ordered by `decision_sequence`, so the revision
    alone cannot answer this. When the historical record states its timestamp, a decision
    recorded later is excluded; when either timestamp is absent, the historical filter is
    the revision only (the existing M66 behaviour).
    """
    if max_recorded_at is None or decision.recorded_at is None:
        return True
    try:
        from datetime import datetime, timezone

        def _parse(value: str):
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

        return _parse(decision.recorded_at) <= _parse(max_recorded_at)
    except (TypeError, ValueError):
        # An unparseable timestamp is not evidence that the decision was in force. The
        # lexicographic fallback is deliberately conservative for ISO-8601 UTC values; a
        # value that does not look comparable will not satisfy `<=`.
        return str(decision.recorded_at) <= str(max_recorded_at)


def _binding_verifier(section_matcher):
    """A decision verifier that refuses changed catalogue data, or None for legacy rows.

    A scoped decision with no binding is refused: it cannot be shown to apply to the
    catalogue now. A legacy decision (no binding) is left to the existing identity path.
    """
    def verify(decision: MemberSectionDecision) -> None:
        if decision.catalogue_binding is None:
            if decision.scoped:
                raise SectionIdentityRefused(
                    SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE,
                    f"scoped decision {decision.decision_id!r} records no catalogue binding; "
                    "it cannot be applied against current catalogue data.")
            return
        if section_matcher is None or not callable(getattr(section_matcher, "resolve", None)):
            raise SectionIdentityRefused(
                SECTION_IDENTITY_REFUSED_CATALOGUE_UNAVAILABLE,
                f"decision {decision.decision_id!r} is bound to catalogue data, but no "
                "section matcher is available to re-read it.")
        from app.engineering_data.section_matcher import RESOLUTION_EXACT

        name = decision.resolved_section_name
        outcome = section_matcher.resolve(name)
        row = getattr(outcome, "catalogue_row", None)
        if getattr(outcome, "resolution", None) != RESOLUTION_EXACT \
                or not isinstance(row, Mapping) or row.get("name") != name:
            raise SectionIdentityRefused(
                SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED,
                f"catalogue section {name!r} no longer resolves exactly; decision "
                f"{decision.decision_id!r} cannot be applied.")
        if not catalogue_binding_matches(
            decision.catalogue_binding, row,
            catalogue_version=getattr(section_matcher, "catalogue_version", None),
        ):
            raise SectionIdentityRefused(
                SECTION_IDENTITY_REFUSED_CATALOGUE_CHANGED,
                f"catalogue section {name!r} has changed since decision "
                f"{decision.decision_id!r} was recorded; the recorded binding "
                f"{decision.binding_digest!r} no longer matches.")
    return verify


def _validate_decision_row(
    store, decision: MemberSectionDecision, row: Mapping,
) -> None:
    """Refuse a decision applied to a row it does not actually name."""
    if decision.scoped and row.get("id") != decision.member_id:
        raise SectionIdentityRefused(
            SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH,
            f"decision {decision.decision_id!r} names member {decision.member_id!r}, not "
            f"{row.get('id')!r}.")
    raw = row.get("section_name_raw")
    if isinstance(raw, str) and raw.strip() and decision.scoped \
            and raw.strip() != decision.drawing_token.strip():
        raise SectionIdentityRefused(
            SECTION_IDENTITY_REFUSED_TOKEN_MISMATCH,
            f"decision {decision.decision_id!r} names token {decision.drawing_token!r}, but "
            f"member {row.get('id')!r} records {raw!r}.")
    source_drawing = row.get("source_drawing_id")
    if decision.scoped and isinstance(source_drawing, str) and source_drawing.strip() \
            and decision.source_drawing_id != source_drawing:
        raise SectionIdentityRefused(
            SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH,
            f"decision {decision.decision_id!r} names drawing "
            f"{decision.source_drawing_id!r}, but member {row.get('id')!r} records "
            f"{source_drawing!r}.")
    # AVAILABLE DRAWING REVISION — when the store can re-read the drawing and the decision
    # recorded a revision label, a changed/missing label refuses. A store double predating
    # this read is left to the record-time validation (the same compatibility rule as the
    # decision read itself).
    read_drawing = getattr(store, "drawing_by_id", None)
    if decision.scoped and decision.source_drawing_revision is not None \
            and callable(read_drawing):
        drawing = read_drawing(decision.source_drawing_id)
        revision = (
            str(drawing.get("revision")).strip()
            if isinstance(drawing, Mapping) and drawing.get("revision") is not None
            else None
        )
        if revision != decision.source_drawing_revision:
            raise SectionIdentityRefused(
                SECTION_IDENTITY_REFUSED_DRAWING_MISMATCH,
                f"decision {decision.decision_id!r} records drawing revision "
                f"{decision.source_drawing_revision!r}, but drawing "
                f"{decision.source_drawing_id!r} now states {revision!r}.")


def _apply_section_identities(
    store, project_id: str, member_rows: dict[str, Mapping], *,
    max_review_revision: int | None = None,
    max_recorded_at: str | None = None,
    section_matcher=None,
):
    """The member rows with any RECORDED human section-identity decision applied IN MEMORY.

    M66F applies a SCOPED decision only to the member row whose own `id` it names. A legacy
    decision still applies by mark, exactly as J63E1 did. Only the governing decision per
    subject is considered: highest `decision_sequence`, then review revision. An
    `UNRESOLVED` or `REJECTED` governing decision resolves nothing.

    `max_review_revision` and `max_recorded_at` bound a HISTORICAL reconstruction: a decision
    recorded after the evidence's workshop revision/time is never applied to it.
    `section_matcher` re-reads and verifies a scoped decision's catalogue binding; a changed
    row refuses the projection rather than silently applying the decision to new geometry.
    """
    read = getattr(store, "member_section_decisions_for_project", None)
    if not callable(read):
        return member_rows
    decisions = [
        decision for decision in decisions_from_rows(read(project_id))
        if (max_review_revision is None
            or decision.review_revision <= max_review_revision)
        and _decision_was_recorded_by(decision, max_recorded_at)
    ]
    if not decisions:
        return member_rows
    by_member, by_mark = governing_decisions(decisions)
    for mark, row in member_rows.items():
        decision = None
        if isinstance(row.get("id"), str):
            decision = by_member.get(row["id"])
        if decision is None:
            decision = by_mark.get(mark)
        if decision is not None:
            _validate_decision_row(store, decision, row)
    verifier = _binding_verifier(section_matcher)
    projected, _applied = project_section_identities(
        member_rows, decisions, catalogue_binding_verifier=verifier)
    return projected


def _member_placements_from_store(
    store, project_id: str, member_rows: dict[str, Mapping], *,
    max_review_revision: int | None = None,
):
    """The `MemberPlacement`s a recorded decision supplies, keyed by mark — or none.

    Read through the caller's own store when it exposes the read (the production repository
    does; a double that predates J63E2 does not, and states no decision). The EXISTING
    `MemberPlacement` is imported on use and constructed from the recorded values, so no
    second geometry representation exists. A member with no decision, or with an `UNRESOLVED`
    one, is ABSENT from the mapping: absence stays absence, never a default origin, and 7AA
    refuses exactly as it did before. 7Q's orientation restriction is untouched — it stays the
    gate's rule, and a recorded nonzero rotation_x/rotation_y is refused there, not here.

    `max_review_revision` (M66) bounds the decisions to those in force at a HISTORICAL
    revision. It defaults to None (latest decision governs), leaving pre-M66 callers unchanged.
    """
    read = getattr(store, "member_position_decisions_for_project", None)
    if not callable(read):
        return {}
    # J63E8 — THE DECISIONS ARE READ FIRST, THE FRAME LAST, and that order is the consistency
    # guarantee. The two are separate queries, so a concurrent invalidation can commit between
    # them; but a frame's `current` flag is MONOTONIC (the guard trigger permits only
    # true -> false, and a replacement is a NEW row), so a frame current at the LATER read was
    # current at the earlier one too. A placement is therefore applied only if its frame is
    # still in force after the decisions were read, and a frame invalidated in between reads as
    # absent here — nothing is applied. Reading the frame FIRST would invert that and could
    # combine a stale frame with a placement made against it.
    decisions = tuple(
        decision for decision in position_decisions_from_rows(read(project_id))
        if max_review_revision is None
        or decision.review_revision <= max_review_revision
    )
    frame_read = getattr(store, "current_project_coordinate_frame", None)
    current = frame_read(project_id) if callable(frame_read) else None
    current_frame_id = current.get("id") if isinstance(current, Mapping) else None
    values, _applied = project_member_positions(
        member_rows.keys(), decisions, current_frame_id=current_frame_id,
    )
    if not values:
        return {}
    from app.cad_engine.placement import MemberPlacement

    return {mark: MemberPlacement(**kwargs) for mark, kwargs in values.items()}


def _plate_joint_reader_from_store(store, project_id: str):
    """The authoritative reader for THIS project's plate-joint decisions — or None (J63J3).

    Read through the caller's own store when it exposes the read (the production repository
    does). A store that does NOT expose it yields None, and the pipeline then FAILS CLOSED for a
    plate joint: a store that cannot state a decision is not a store that holds none.

    Two things this seam does that the projections beside it deliberately do not. The PROJECT ID
    IS BOUND HERE, so the gate is only ever handed decisions recorded for this project — never
    another project's, however the marks happen to compare. And a read that FAILS is reported as
    the store's own UNAVAILABLE state rather than propagated or flattened: a gate must state
    "these decisions could not be read" and refuse, not crash and not read it as an empty history.
    """
    from app.cad_engine.plate_joint_readiness import JointDecisionRead

    read = getattr(store, "read_plate_joint_decisions", None)
    if not callable(read):
        return None

    def reader(plate_mark):
        try:
            return read(project_id, plate_mark=plate_mark)
        except Exception:  # noqa: BLE001 — a read that FAILED is UNAVAILABLE, never empty
            return JointDecisionRead.unavailable()

    return reader


def reconstruct_project_workflow(
    project_id: str,
    *,
    section_matcher,
    repository=None,
    request_material_specification: bool = False,
    document_id: str | None = None,
    attachment_placement_required_package_ids: Sequence[str] = (),
    request_bolt_callout_package_ids: Sequence[str] = (),
    request_component_placement_package_ids: Sequence[str] = (),
    component_placement_assembly_reference: str | None = None,
    component_placement_assembly_references: Mapping[str, str] | None = None,
) -> ReconstructedProjectWorkflow | None:
    """Reconstructs one project's revision-0 workflow from its persisted reading.

    Returns the reconstruction, or `None` when the PROJECT does not exist. Refuses
    (`ReconstructionRefused`, see `RECONSTRUCTION_REFUSALS`) when the project exists
    but its persisted reading cannot support a reconstruction, and lets J23's
    `CaptureRefused` and 7AZ's `ValueError` propagate unchanged for the reasons the
    module docstring gives.

    `section_matcher` is required: the caller supplies the same matcher the
    extraction used, and this module constructs none (see the module docstring).

    `repository` is the existing repository module, or a double standing in for it;
    it defaults to the production repository, imported inside this function so that
    importing this module does not pull the database client into a process that
    never reads one.

    `document_id` (Milestone J61) names WHICH source document of the project this
    workflow is about, and it is `None` by default so that a caller which has never
    heard of it gets exactly the behaviour it got before:

      - `None`, one document with readings        -> that document, as before
      - `None`, no document with readings         -> RECONSTRUCTION_NO_CAPTURE
      - `None`, more than one with readings       -> RECONSTRUCTION_AMBIGUOUS_DOCUMENT
      - a document id, that document has readings -> THAT document, however many others
                                                     the project has

    A document is NEVER chosen here. Not by page count, not by how many readings a
    document has, not by recency, not by role, not by filename, and not by how many
    evidence rows it produced: a guess between two documents would record a review of
    one while the other's evidence sat beside it, indistinguishable afterwards. So
    when the caller names none and more than one is readable, the refusal stands.

    A NAMED document that has no reading of this project's is refused as
    `RECONSTRUCTION_NO_CAPTURE` — there is nothing to reconstruct — and the detail
    states the document, so the two no-reading cases are told apart by the statement
    rather than by a second refusal code. A named document with more than one reading
    lineage is still `RECONSTRUCTION_AMBIGUOUS_DOCUMENT`: which lineage's readings
    those are is exactly as unstated as it was before.

    `attachment_placement_required_package_ids` (M60) is the durable requirement
    RECOVERED from the recorded review tasks by the resumption layer. It is applied to
    the submission-derived package ids; an id this reconstruction does not have is
    refused as `RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN` rather than
    dropped, so a required placement can never quietly become optional.
    """
    if not (isinstance(project_id, str) and project_id.strip()):
        raise ValueError("project_id must be a non-empty str.")
    if document_id is not None and not (isinstance(document_id, str) and document_id.strip()):
        raise ValueError("document_id must be a non-empty str, or None.")

    if repository is None:
        from app.engineering_data import repository as project_store
    else:
        project_store = repository

    project_row = project_store.get_project(project_id)
    if project_row is None:
        return None
    if not isinstance(project_row, Mapping):
        raise ReconstructionRefused(
            RECONSTRUCTION_PROJECT_UNKNOWN,
            f"the project store returned {type(project_row).__name__} for {project_id!r} "
            "rather than a project row.",
        )

    documents: list[tuple[str, Mapping, tuple[Mapping, ...]]] = []
    for drawing_set_id, drawing in _drawings_of_project(project_store, project_id):
        drawing_id = _text(drawing.get("id"))
        if drawing_id is None:
            continue
        rows = _rows(project_store.page_extraction_captures_for_drawing(drawing_id))
        if rows:
            documents.append((drawing_set_id, drawing, rows))

    # Milestone J61 — the caller's own document, when it named one. This is a FILTER over
    # the project's own documents, never a lookup that could reach another project's, and
    # it removes a candidate only by the identity the caller stated.
    if document_id is not None:
        documents = [
            candidate for candidate in documents
            if _text(candidate[1].get("document_id")) == document_id
        ]

    # Milestone L19 — the lineage THIS DOCUMENT has been told to be reviewed from, when it
    # has been told. This is a FILTER on the caller's own statement, exactly as the document
    # filter above is: it removes a candidate only by an identity a human selected.
    #
    # It is not a choice, and it must never become one. Nothing here ranks, dates, counts or
    # scores the candidates; nothing compares two readings' completeness, recency, run
    # status or quality; and a selection that names a drawing this document does not have is
    # REFUSED rather than resolved by falling back to another lineage. The store that
    # supplies the selection is the production store; an injected one that does not carry
    # the read is exercising the behaviour that predates the column, which is why its
    # absence is read as "nothing has been selected" rather than as an error.
    #
    # K0 — THE READ IS MADE ONLY WHEN THERE IS A DOCUMENT TO READ IT FOR. The selection is
    # a column OF a document, so it is addressed by that document's id and there is nothing
    # to look up when the caller named none. Asking anyway is not a harmless empty answer:
    # the production store sends the id as a filter value, and `None` is not a uuid, so the
    # query fails as a malformed-input fault rather than returning "nothing has been
    # selected". That fault would surface in place of the refusal this path is supposed to
    # make — a project with more than one readable document is REFUSED as ambiguous below,
    # and the caller must be told that, not told that a query was malformed. `None`
    # therefore keeps the pre-L19 meaning it always had: no selection was consulted,
    # because no document was named.
    selected_drawing_id = None
    if document_id is not None:
        read_selection = getattr(project_store, "selected_drawing_id_for_document", None)
        if callable(read_selection):
            selected_drawing_id = _text(read_selection(document_id))
    if selected_drawing_id is not None:
        selected = [
            candidate for candidate in documents
            if _text(candidate[1].get("id")) == selected_drawing_id
        ]
        if not selected:
            raise ReconstructionRefused(
                RECONSTRUCTION_NO_CAPTURE,
                f"document {document_id!r} of project {project_id!r} names drawing "
                f"{selected_drawing_id!r} as the lineage it is reviewed from, and no drawing "
                "of that document with a persisted AI reading carries that id. The "
                "selection is authoritative and another lineage is not substituted for it",
            )
        documents = selected

    if not documents:
        if document_id is not None:
            raise ReconstructionRefused(
                RECONSTRUCTION_NO_CAPTURE,
                f"document {document_id!r} of project {project_id!r} has no persisted AI "
                "reading; a workflow is reconstructed from a reading and from nothing else",
            )
        raise ReconstructionRefused(
            RECONSTRUCTION_NO_CAPTURE,
            f"no document of project {project_id!r} has a persisted AI reading; the "
            "review workflow is not reconstructed from anything else and the project "
            "is not backfilled",
        )
    if len(documents) > 1:
        if document_id is not None:
            raise ReconstructionRefused(
                RECONSTRUCTION_AMBIGUOUS_DOCUMENT,
                f"document {document_id!r} of project {project_id!r} has "
                f"{len(documents)} drawings carrying persisted AI readings; which of them "
                "these pages belong to is exactly as unstated as it was before, and a "
                "reading lineage is not chosen here",
            )
        raise ReconstructionRefused(
            RECONSTRUCTION_AMBIGUOUS_DOCUMENT,
            f"{len(documents)} documents of project {project_id!r} carry persisted AI "
            "readings; a workflow is per project and the source document is not chosen "
            "here",
        )

    drawing_set_id, drawing, rows = documents[0]
    drawing_id = _text(drawing.get("id"))
    rows = _verified_rows(
        rows, project_id=project_id, drawing_id=drawing_id, drawing_set_id=drawing_set_id,
    )

    page_count = _positive_int(drawing.get("page_count"))
    if page_count is None:
        raise ReconstructionRefused(
            RECONSTRUCTION_PAGE_COUNT_UNKNOWN,
            f"the drawing {drawing_id} of project {project_id!r} does not state its page "
            "count; the pages beyond the reading are unknown rather than absent, and a "
            "page count is never guessed",
        )

    # One reading per page, chosen by J23's own rule. A page read more than once
    # contributes exactly one reading; every attempt stays recorded where it was.
    #
    # Both calls are J23's, and both are pure and deterministic over the same rows, so
    # they agree by construction: `authoritative_captures` yields the ROWS (this module
    # needs each one's run id, and validates the column it selects on), and
    # `accumulated_page_mappings` yields the PAYLOADS through J23's own `_required`, so a
    # reading that came back without its payload is refused by the layer that owns the
    # rule rather than by a bare lookup here.
    chosen = authoritative_captures(rows)
    payloads = accumulated_page_mappings(rows)
    run_ids = tuple(dict.fromkeys(str(row["analysis_run_id"]) for row in chosen))
    # J72 — WHICH run read each page. `chosen` is the reading that stands for each page
    # (J23's own rule), so its `analysis_run_id` is the attempt that produced the
    # candidates this page contributes — the run a candidate's origin names. It is taken
    # from the row that was actually selected, never from the run that merely stands for
    # the document today.
    page_run_ids = {row["page_number"]: str(row["analysis_run_id"]) for row in chosen}

    # 7AZ's own accumulation, from the document's own page count. It validates the
    # reading (no page outside the document, no page twice, no parse failure
    # carrying content) and accounts for every page of the document — so a page
    # nobody read is stated as not analysed rather than silently absent.
    accumulated = begin_incremental_analysis(
        payloads,
        drawing_set_page_count=page_count,
        drawing_set_first_page=1,
    )

    member_rows = _member_rows(project_store, project_id)
    # J63E1 — a recorded human section-identity decision is projected IN MEMORY here: the
    # member row the pipeline persisted keeps its own token (`section_name_raw`), and only
    # the field the adapter consumes (`section_name`) is replaced, and only for the members a
    # RESOLVED decision names. Nothing is written back. A store that cannot supply the read
    # (every double predating this milestone) states no decision, which is the pre-J63E1
    # behaviour exactly.
    try:
        member_rows = _apply_section_identities(
            project_store, project_id, member_rows, section_matcher=section_matcher)
    except SectionIdentityRefused as refused:
        raise ReconstructionRefused(
            RECONSTRUCTION_SECTION_IDENTITY_REFUSED,
            f"a recorded section-identity decision cannot be applied to the current member "
            f"rows ({refused.code}: {refused.detail})",
        ) from refused
    # J63E2 — a recorded human placement decision becomes a genuine `MemberPlacement` here,
    # in memory, and nothing else changes: a member with no decision (or an unresolved one)
    # stays unplaced and 7AA still refuses it.
    member_placements = _member_placements_from_store(project_store, project_id, member_rows)
    try:
        intake = intake_for_accumulated(
            accumulated,
            project_id=project_id,
            source_drawing_id=drawing_id,
            # The SOURCE DOCUMENT's own recorded identity, carried onto the collection so the
            # resolver can bind a supplied source-issue/material-list hash to it. None means
            # the store cannot establish the identity; the route then refuses supplied
            # source evidence rather than printing a client's hash as a server fact.
            source_document_sha256=_source_document_sha256(project_store, drawing_id),
            known_member_marks=tuple(member_rows),
            page_analysis_run_ids=page_run_ids,
            # M60 — the requirement recovered from the recorded review tasks. A package id
            # the reconstruction does not have is refused below, never dropped.
            attachment_placement_required_package_ids=(
                tuple(attachment_placement_required_package_ids)),
        )
    except ValueError as refused:
        # Only the ids this call supplied are re-labelled; an unrelated intake refusal keeps
        # its own message and type rather than being disguised as a requirement problem.
        if "attachment_placement_required_package_ids" not in str(refused):
            raise
        raise ReconstructionRefused(
            RECONSTRUCTION_ATTACHMENT_PLACEMENT_REQUIREMENT_UNKNOWN,
            "a recorded attachment-placement requirement names a package this "
            f"reconstruction does not have: {refused}",
        ) from refused

    # The collection is the intake's OWN collection object, not an equal copy:
    # 7AB refuses an intake whose collection is not the object being evaluated.
    # SOURCE-EVIDENCE disagreements, computed HERE because this is where the accumulated pages are
    # in hand. `quality_for_reconstruction` compares the reading's own content identity against the
    # expectations a human recorded for it; `source_disagreements_by_package` reduces that to the
    # `(field, DISAGREES)` pairs of each connection, keyed by its review_package_id and scoped to
    # its OWN extraction address. Plain data, so 7AB/7AA (which import no validation layer) receive
    # data and never a type. Packages with no disagreement are OMITTED, so a project whose drawing
    # nobody has recorded expectations for yields an EMPTY mapping and every decision is unchanged.
    evidence = quality_for_reconstruction(
        SimpleNamespace(drawing_id=drawing_id, project_id=project_id, accumulated=accumulated),
        project_id=project_id,
        # STAGE 5B — the SOURCE DOCUMENT's own identity, when the store can state one. A store
        # that cannot, a drawing that names no document, and a NULL hash all yield None: the
        # caller then states no source hash, and a document-scoped expectation does not match.
        # Nothing here is inferred from a filename, a drawing number or the reading's digest.
        document_sha256=_source_document_sha256(project_store, drawing_id),
    )
    source_disagreements = source_disagreements_by_package(intake.collection.candidates, evidence)

    workflow = start_project_workflow(
        intake.collection,
        intake=intake,
        member_rows=member_rows,
        member_placements=member_placements,
        section_matcher=section_matcher,
        request_material_specification=request_material_specification,
        # M5A — the connections whose recorded/requested reviewed bolt call-out task must
        # be re-emitted. Empty keeps every existing reconstruction byte-identical.
        request_bolt_callout_package_ids=request_bolt_callout_package_ids,
        request_component_placement_package_ids=(
            request_component_placement_package_ids),
        component_placement_assembly_reference=component_placement_assembly_reference,
        component_placement_assembly_references=component_placement_assembly_references,
        source_disagreements_by_package_id=source_disagreements,
        # J63J3 — the plate-joint decision reader, bound to THIS project. Its decisions are
        # evaluated by the REVISION ORDERING, not by this reconstruction's baseline: the baseline
        # is revision 0, but a human records a decision against the revision the review was at,
        # and the LATEST decision governs whatever revision that is. With the plate-joint
        # migration UNAPPLIED this read reports the store UNAVAILABLE, and every plate joint
        # fails closed — which is the true state, stated rather than disguised.
        plate_joint_reader=_plate_joint_reader_from_store(project_store, project_id),
    )

    return ReconstructedProjectWorkflow(
        project_id=project_id,
        drawing_id=drawing_id,
        drawing_set_id=drawing_set_id,
        page_count=page_count,
        workflow=workflow,
        accumulated=accumulated,
        captures_read=len(chosen),
        capture_run_ids=run_ids,
        document_id=_text(drawing.get("document_id")),
        source_disagreements_by_package_id=source_disagreements,
    )
