"""
Milestone J25 — THE PRODUCTION CONNECTION-REVIEW SURFACE'S COMPOSITION.

WHAT THIS IS
============
The request-time seam behind exactly one route:

    GET /production/review/{project_id}/workflow

It joins five things that already exist and adds no sixth:

    the J24A revision-0 producer      -> the reconstructed 7AJ workflow
    the J22 store's own read          -> the persisted connection-review state
    7AK's two contract builders       -> the same contract for both bands
    7AM's view model                  -> the same view for both bands
    the J80 consumer boundary         -> each persisted task's own recorded address,
                                         read off the task's own item and the drawing's
                                         WHOLE reading history (J23's own read)

    build_workflow_review(project_id)  reads and composes;  pure afterwards
    render_workflow_review(review)     renders the composition; reads nothing

The route body is those two calls, in that order, behind the J19 boundary. Nothing
here is process-global: every value a request needs is built within the request and
returned to it, so two simultaneous requests for two projects cannot see each other.

THE FIFTH JOIN IS A READ, AND IT IS THE ONLY READ THE RECORDED BAND ADDS
========================================================================
J81 made this module the FIRST production caller of the J80 boundary. Everything the
recorded band needs for it is ALREADY IN THE ITEM the store returned: the address is
the persisted item's own `evidence`, the field is the persisted task's own statement,
and the drawing the history is loaded FOR is the drawing the item's own evidence names.
Nothing is reconstructed beside the item, so a superseded attempt cannot be answered
with the current one. The load path is J23's whole-history read, reached through the
`capture_history_for_drawing` seam below, and `authoritative_captures` — the rule that
decides which attempt STANDS for a page — is deliberately NOT the input: it would
replace the attempt the item cited with the attempt the selection kept. An item
recorded before J72 carries no origin keys and is left exactly that way: its candidate
half reads as R3's `RUN_ABSENT`, which is the true answer and not a gap to fill.

THE RECORDED BAND, AND WHY IT IS NOT REVISION ZERO
==================================================
A project's persisted review state is read through J22's own current-state rule
(`read_connection_review_state`: the HIGHEST revision recorded) and rendered through
7AK's own `project_contract_from_snapshot`, so the recorded band carries the
snapshot's OWN revision and status. The RECONSTRUCTION is revision 0 — that is what
J24A produces and what the identity band states. The two are printed separately and
neither is used to explain the other. Reading revision 0 specifically would be this
module inventing a second current-state rule, which J22 already owns.

WHAT THIS MODULE NEVER DOES
===========================
No SQL, no migration, no new table, no write of any kind. It never calls
`record_project_review`, `persist_review_snapshot`, `resolve_project_connection` or
`refresh_project_workflow`: rendering this page changes nothing, and a project with
no persisted review state is reported as `NO_PERSISTED_CONNECTION_REVIEW_STATE`
rather than given one. It adds no route that accepts a human decision, so no action
it lists can be performed by rendering it.

It also invents no identity: member identity comes from the persisted member record
through J24A, member placements are never inferred, and a revision >= 1 is never
resolved here. Where an action would need a member placement, the reason is the
pipeline's own (see `_limitation`), quoted rather than restated.

WHY THE REASONS LIVE HERE AND NOT IN THE RENDERER
=================================================
`app/review_ui/render.py` names no action of its own invention and carries no
engineering vocabulary — it escapes and prints what it is handed. An availability
reason is an engineering statement about the pipeline, so it is composed here and
crosses into the presentation layer as plain data.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

from app.cad_engine.automation_pipeline import (
    PIPELINE_GAP_ERROR_CODE,
    PIPELINE_STAGE_MEMBER_CONTEXT,
)
from app.cad_engine.connection_review_snapshot import project_contract_from_snapshot
from app.cad_engine.review_contract import build_project_review_contract
from app.cad_engine.reviewed_core import PLATE_CATALOGUE_FAMILIES
from app.cad_engine.review_view_model import (
    ACTION_REFRESH,
    ACTION_RESOLVE,
    ACTION_REVIEW,
    ProjectReviewView,
    render_project_view,
)
from app.engineering_data.connection_review_repository import (
    NO_PERSISTED_CONNECTION_REVIEW_STATE,
    latest_recorded_revision,
    read_connection_review_state,
)
# Re-exported so `app.main` — which may take nothing from `app.cad_engine` but the five
# workflow refusal TYPES — can still map this refinement to a status without a second
# cad_engine import. Stage 7X.
from app.cad_engine.review_instance_identity import ReviewInstanceRefused
from app.production_recorded_readings import (
    RecordedFieldReading,
    read_recorded_field_readings,
)
from app.production_review.project_workflow_reconstruction import (
    ReconstructionRefused,
    ReconstructedProjectWorkflow,
    reconstruct_project_workflow,
)
from app.review_ui import render
from app.validation import evidence_quality
from app.validation.evidence_quality_context import (
    quality_for_extraction,
    quality_for_reconstruction,
)

__all__ = [
    "ACTION_AVAILABLE",
    "ACTION_UNAVAILABLE",
    "PROJECT_NOT_FOUND",
    "WorkflowReview",
    "build_workflow_review",
    "capture_history_for_drawing",
    "ReviewInstanceRefused",
    "recorded_review_state",
    "review_instance_for_read",
    "render_workflow_review",
    "review_store_client",
    "section_matcher_for_review",
    "review_document_identity",
]

#: An action the view carries that this surface can honour, and one it cannot.
ACTION_AVAILABLE = "AVAILABLE"
ACTION_UNAVAILABLE = "UNAVAILABLE"

#: The project does not exist. This is J24A's own documented meaning for a `None`
#: reconstruction, named here rather than left implicit. The route never reaches it:
#: `_authorized_project` answers 404 for an unknown project before any read.
PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"


@dataclasses.dataclass(frozen=True)
class WorkflowReview:
    """One project's review, as this request composed it — and nothing else.

    `reconstructed` / `view` are the LIVE revision-0 band (J24A -> 7AK -> 7AM).
    `persisted_code` / `persisted_revisions` / `persisted_view` are the RECORDED band
    (J22's store -> 7AK's replay -> 7AM); the recorded band names its own revision.

    `refusal_code` and `refusal_detail` are empty when a reconstruction happened, and
    carry J24A's own code and detail verbatim when it refused. A refusal does not
    suppress the recorded band: what is stored stays readable whatever the
    reconstruction could or could not do.

    `recorded_field_readings` (J81) is the RECORDED band's evidence half: one entry per
    persisted task of every persisted item, each carrying the task's own field statement
    beside the candidate its own item's recorded address names. It is empty exactly when
    no snapshot is recorded, because there is then no persisted item to read an address
    off. It is a READ-ONLY representation added to this composition — no persisted
    contract changes with it, and the readings are computed from the store's own returned
    items rather than from the reconstruction beside them.
    """

    project_id: str
    identity: tuple[tuple[str, str], ...]
    coverage: tuple[tuple[str, str], ...]
    capture_runs: tuple[str, ...]
    reconstructed: ReconstructedProjectWorkflow | None
    view: ProjectReviewView | None
    refusal_code: str
    refusal_detail: str
    persisted_code: str
    persisted_revisions: tuple[int, ...]
    persisted_view: ProjectReviewView | None
    recorded_field_readings: tuple[RecordedFieldReading, ...]
    limitations: tuple[tuple[str, str, str], ...]
    #: N1 — the member context a section-identity decision needs, one entry per MEMBER MARK
    #: the review's own connections reference. Each entry is the row the reconstruction
    #: SELECTED for that mark (`_member_rows`' first-row-per-mark consolidation), never a
    #: sibling duplicate: the map is already the pipeline's own member context, so a
    #: decision addressed to these ids is the one the reconstruction applies. The persisted
    #: id is carried for the authenticated action; a client display must use the mark and
    #: section, never the id. Defaulted so every existing construction — including every
    #: test double that builds this object directly — keeps working unchanged.
    members: tuple[dict, ...] = ()

    #: The analysis runs the RECORDED band's evidence came from, read off the persisted
    #: snapshot — `()` when nothing is recorded. This is a DIFFERENT identity from
    #: `capture_runs` below, which names the runs the CURRENT reconstruction read: the two
    #: describe two bands, and after a lineage is selected they name different lineages.
    #: Exposed so a client can show which evidence the record holds without confusing it
    #: with the fresh projection the page is built from. Added in L29; nothing reads it
    #: for any decision, and it is carried from the snapshot already in hand.
    #: Defaulted so that every existing construction — including every test double that
    #: builds this object directly — keeps working unchanged. A composition that does not
    #: state the recorded runs states none, which is what an unrecorded project has.
    recorded_evidence_run_ids: tuple[str, ...] = ()
    #: STAGE 3 — the SOURCE-EVIDENCE QUALITY of every extracted value the CURRENT
    #: reconstruction carries, one row per (connection, field):
    #: `(review_package_id, field, status, qualification)` — plain strings, composed once here
    #: so the HTML page and the JSON wire cannot describe the same status two different ways.
    #: A READ-ONLY SIBLING of `recorded_field_readings` (the same precedent, the same rules): it
    #: adds no contract field, changes no snapshot, decides nothing and is read for nothing but
    #: display. EMPTY when the reconstruction refused, and every field of a connection whose
    #: reading nobody registered is `NOT_EVALUATED` — never agreement. Defaulted so every existing
    #: construction, including every test double that builds this object directly, is unchanged.
    evidence_quality: tuple[tuple[str, str, str, str], ...] = ()
    #: STAGE 4C — the MEMBER-addressed evidence quality, one row per (member mark, field):
    #: `(mark, field, status, qualification)`. A SEPARATE collection, not more rows in
    #: `evidence_quality`, because that tuple's first element is a CONNECTION's package id and a
    #: member mark is not one: mixing them would make "the address of this row" ambiguous, which
    #: is the very confusion the address kinds exist to end. Every row is scoped to the member's
    #: OWN mark and the page that member was READ FROM — never to a connection, a drawing's
    #: proximity or a shared mark — so nothing here invents a member-to-connection association.
    #: Defaulted so every existing construction, including every test double, is unchanged.
    member_evidence: tuple[tuple[str, str, str, str], ...] = ()
    #: M67H — the review instance the RECORDED head belongs to, when the store
    #: states one. None for a legacy/project-scoped chain. This is an ADDITIVE
    #: readback field; it is never derived from the project pointer (last-write,
    #: not instance attribution) and decides nothing.
    review_instance_id: str | None = None
    #: M67H — one entry per recorded item that carries a durable artifact reference,
    #: in the recorded item order. Each entry has the SAME shape as the M67G
    #: `artifact_reference` response: scope, review_instance_id, review_revision,
    #: review_package_id, connection_id, durable_path, sha256. An empty tuple means
    #: this revision recorded none; it never means "look at the project pointer".
    recorded_artifact_references: tuple[dict, ...] = ()


# ======================================================================================
# The injectable seams — each reads something this module must not read at import.
# ======================================================================================
def section_matcher_for_review():
    """The section matcher J24A requires its caller to supply.

    J24A constructs none, because the production matcher performs a live catalogue
    select when it is built. It is therefore built per request, and this function is
    the seam a caller (or a test) replaces.
    """
    from app.engineering_data.section_matcher import SectionMatcher

    return SectionMatcher()


def review_store_client():
    """The client the J22 read uses, imported on use.

    Importing it at module import would open a database client behind every import of
    this module — including the route module that imports it.
    """
    from app.supabase_client import supabase

    return supabase


def capture_history_for_drawing(drawing_id: str):
    """One drawing's WHOLE reading history, every attempt kept — imported on use.

    This is J23's own read (`page_extraction_captures_for_drawing`): all windows, all
    retries, an earlier attempt never overwritten by a later one. It decides nothing, which
    is exactly why it is the right input: the rule that decides which attempt STANDS for a
    page is `authoritative_captures`, and handing that SELECTION to the consumer would
    answer with whichever attempt it kept instead of the one the persisted item cited.

    The seam exists for the same reason `review_store_client` does — importing the
    repository at module import would open a database client behind every import of this
    module — and it is declared here rather than buried inside the consumer so that "which
    history is read" is a decision made at the production call site, in the open.
    """
    from app.engineering_data.repository import page_extraction_captures_for_drawing

    return page_extraction_captures_for_drawing(drawing_id)


def recorded_review_state(project_id: str, *, review_instance_id: str | None = None):
    """J22's own current-state read, through this module's client seam.

    Returning J22's own `RecordedReviewState` unchanged means the absence code and the
    revision list this surface prints are the store's, not a re-statement of them.

    Stage 7X — `review_instance_id` narrows the read to ONE review instance. It is named only
    by a caller that has already established which picture its request is about; the default
    is `None`, which is the PROJECT-scoped read this surface has always performed and is what
    every unnamed caller still gets. See `review_instance_for_read` for how a named document
    becomes an instance, and why an unresolvable one REFUSES rather than falling back here.
    """
    return read_connection_review_state(
        project_id, review_instance_id=review_instance_id, client=review_store_client()
    )


def _instance_store():
    """The review-instance registry, imported on use like every other collaborator here."""
    from app.engineering_data import review_instance_repository as instances

    return instances


def review_instance_for_read(
    project_id: str, *, document_id: str | None, review_client=None, registry=None
):
    """The review instance a READ is about, or `None` for the project-scoped legacy read.

    Stage 7X. This is the read surface's own scope resolution, and it states three things:

      * A caller that named NO document gets `None` — the project-scoped read, unchanged.
        That is not a fallback and it is not a guess: an unnamed request has never asked
        "which document", and the project's head is the answer it has always received.

      * A caller that named a document gets THAT document's instance, resolved by
        `app.cad_engine.review_instance_identity`'s rule against the project's own registry.
        The document has already been checked to be the project's by the route, so this
        function is not an ownership check and does not repeat one.

      * A named document whose picture the registry does NOT state is REFUSED, by the rule's
        own refusal propagating unchanged. It is deliberately NOT answered with the project
        head: a document-scoped request silently served the project's newest chain is exactly
        the leak this stage closes, and a caller that is told which state was met can act,
        while a caller served the wrong chain cannot.

    `may_create=False` is stated because a GET never brings an instance into existence.

    The registry is read only when a document IS named, so an unnamed read reaches no new
    collaborator and filters on no column that a deployment might not yet have.
    """
    if document_id is None:
        return None
    instances = _instance_store() if registry is None else registry
    head = latest_recorded_revision(project_id, client=review_client)
    resolution = instances.resolve_for_document(
        project_id,
        document_id=document_id,
        recorded_revisions=() if head is None else (head,),
        may_create=False,
        client=review_client,
    )
    return resolution.review_instance_id


# ======================================================================================
# Composition.
# ======================================================================================
def _page_numbers(pages) -> str:
    """Every page the accumulation named, as numbers, or the explicit absence."""
    listed = ", ".join(str(page) for page in pages)
    return listed or "(none)"


def _identity_rows(reconstructed: ReconstructedProjectWorkflow, revision) -> tuple:
    return (
        ("Project", reconstructed.project_id),
        ("Drawing", reconstructed.drawing_id),
        ("Drawing set", reconstructed.drawing_set_id),
        ("Document pages", str(reconstructed.page_count)),
        # L29 — the reconstruction's own revision is ALWAYS 0, because it is a FRESH
        # reconstruction and not a recorded revision. Printing "0" here invited it to be
        # read as the persisted revision, which is a different band built from different
        # evidence. The row names the band it belongs to instead of stating a number
        # that means nothing outside it.
        ("Current reconstruction", "from the selected document"),
    )


def _coverage_rows(reconstructed: ReconstructedProjectWorkflow) -> tuple:
    """The document's pages, accounted for by J24A's own accumulation.

    The page NUMBERS are printed, not only the counts: a count says how many pages are
    unread and only the numbers say which, which is what a reviewer acts on.
    """
    return (
        ("Pages in document", str(reconstructed.page_count)),
        ("Analysed", _page_numbers(reconstructed.analysed_pages)),
        ("Parse failed", _page_numbers(reconstructed.parse_failed_pages)),
        ("Not analysed", _page_numbers(reconstructed.not_analysed_pages)),
        ("Readings read", str(reconstructed.captures_read)),
    )


def _limitation(action) -> tuple[str, str, str]:
    """One of the view's own actions, with what this surface can truthfully do with it.

    The action set is the views' own — this function never adds an action a view did
    not carry, and never drops one it did. The labels are the view's labels.
    """
    if action.action == ACTION_REVIEW:
        return (
            action.label,
            ACTION_AVAILABLE,
            "Reviewing is reading, and this surface is where it happens: the connection's "
            "decision, blockers, warnings, drawing evidence, extracted values, tasks and "
            "provenance are printed in full below. This surface performs no decision.",
        )
    if action.action == ACTION_RESOLVE:
        # The pipeline's own code, stage and ruling sentence — imported, not retyped.
        # The gap fires per mark and only where a mark actually needs placing, so the
        # reason is conditional: it is never "resolution always fails".
        return (
            action.label,
            ACTION_UNAVAILABLE,
            f"{PIPELINE_GAP_ERROR_CODE} at {PIPELINE_STAGE_MEMBER_CONTEXT}: a member "
            "placement is never inferred from a connection or another member. Wherever a "
            "member placement would be required, the persisted record carries none to "
            "resolve with — and this surface adds no route that applies a resolution to "
            "any revision, so a resolution cannot be performed here at all.",
        )
    if action.action == ACTION_REFRESH:
        return (
            action.label,
            ACTION_UNAVAILABLE,
            "Refreshing re-projects the stored pipelines against the artifact directory on "
            "disk and reports which artifacts are present. This surface reads no files and "
            "adds no route that re-projects.",
        )
    return (
        action.label,
        ACTION_UNAVAILABLE,
        "This surface adds no route that performs this action.",
    )


def _action_views(view: ProjectReviewView | None) -> tuple:
    """Every action the views carry, project-level first, each one once."""
    if view is None:
        return ()
    seen: dict = {}
    for action in tuple(view.actions) + tuple(
        action for item in view.review_items for action in item.actions
    ) + tuple(action for item in view.completed_items for action in item.actions):
        seen.setdefault(action.action, action)
    return tuple(seen.values())


def _limitations(*views: ProjectReviewView | None) -> tuple:
    seen: dict = {}
    for view in views:
        for action in _action_views(view):
            seen.setdefault(action.action, action)
    return tuple(_limitation(action) for action in seen.values())


# ======================================================================================
# J81 — the recorded readings, as plain data for the presentation layer.
# ======================================================================================
def _field_statement(reading: RecordedFieldReading) -> str:
    """The task's own field statement, printed as it was stated and never re-derived.

    The value is the reading's, verbatim: a task that names one engineering field prints
    `FIELD_BOUND(name)`, and a task that names none prints `FIELD_NOT_SINGLE`. No third
    wording is invented for either, and neither is described in the other's terms.
    """
    if reading.field_name is None:
        return reading.field_state
    return f"{reading.field_state}({reading.field_name})"


def _evidence_statement(reading: RecordedFieldReading) -> str:
    """What the item's OWN recorded address established, in the resolver's own words.

    A resolution prints the rule that established it and the address terms the reading
    carries; a refusal prints R3's own code and R3's own detail sentence. Nothing is
    summarised, no candidate is quoted, and a refusal is never printed as an empty result:
    the reason is the whole answer, because "the evidence establishes no candidate" is a
    fact about the evidence rather than a failure of this surface.
    """
    outcome = reading.outcome
    reason_code = getattr(outcome, "reason_code", None)
    if reason_code is not None:
        return f"{reason_code}: {outcome.detail}"
    return (
        f"{outcome.matched_by} · run {outcome.analysis_run_id} · page "
        f"{outcome.page_number} · position {outcome.candidate_position}"
    )


def _evidence_quality_rows(reconstructed, project_id: str) -> tuple[tuple[str, str, str, str], ...]:
    """One row per (connection, field): `(review_package_id, field, status, qualification)`.

    Composed HERE — from the reconstruction's own accumulated pages, through the accepted
    evidence-quality context — so no renderer recomputes a reading identity and the HTML and the
    JSON cannot describe one status two ways. EVERY field of EVERY connection the review presents
    is emitted, the unevaluated ones included: a missing or ambiguous address is `NOT_EVALUATED`,
    which is a STATEMENT rather than an omission, so a surface cannot silently drop it and no
    connection can inherit another's status.

    A reconstruction that refused presents no connections, so there is nothing to state and the
    tuple is empty — the refusal is already stated in its own words elsewhere on the page.
    """
    if reconstructed is None:
        return ()
    collection = reconstructed.workflow.collection
    if collection is None:
        return ()
    qualities = quality_for_reconstruction(reconstructed, project_id=project_id)
    rows: list[tuple[str, str, str, str]] = []
    for candidate in collection.candidates:
        extraction = candidate.package.extraction
        quality = quality_for_extraction(qualities, extraction)
        page = getattr(extraction, "source_page", None)
        reference = getattr(extraction, "detail_reference", None)
        reference = reference if isinstance(reference, str) else None
        for field in evidence_quality.EVIDENCE_FIELDS:
            # A CONNECTION's address. A field stated at a MEMBER's mark fails closed here rather
            # than being qualified by a connection whose detail reference spells the same string;
            # its row states NOT_EVALUATED, which is the truth about this address.
            status = quality.status_for(evidence_quality.ADDRESS_CONNECTION_DETAIL,
                                        page, reference, field)
            rows.append((candidate.review_package_id, field, status,
                         evidence_quality.qualification_text(status),
                         # STAGE 4F — the diagnostic, SEPARATE from the status and its
                         # qualification: why a NOT_EVALUATED lookup failed, or "" for a
                         # compared value.
                         quality.reason_for(evidence_quality.ADDRESS_CONNECTION_DETAIL,
                                            page, reference, field)))
    return tuple(rows)


def _member_evidence_rows(reconstructed, project_id: str) -> tuple[tuple[str, str, str, str], ...]:
    """One row per (member mark, MEMBER-addressed field): `(mark, field, status, qualification)`.

    Read from the reading's OWN member rows — each page's `raw_members`, at that page's number —
    so a member's status is resolved against the member's own mark and the page it was read from,
    and never against a connection's address, a nearby detail reference or a shared mark. The
    member-keyed fields are exactly those DECLARED at `ADDRESS_MEMBER_MARK`; a connection-addressed
    field is not stated here, and a member field is not stated on a connection card.

    A member row with no mark carries no identity and is skipped rather than given one — the same
    rule the pipeline applies when it consolidates members. A reconstruction that refused presents
    no reading, so the tuple is empty.
    """
    if reconstructed is None:
        return ()
    member_fields = evidence_quality.fields_at(evidence_quality.ADDRESS_MEMBER_MARK)
    qualities = quality_for_reconstruction(reconstructed, project_id=project_id)
    # `.get` with the fail-closed default: a drawing the mapping does not cover states NO_EVIDENCE
    # rather than raising, so every member row reads NOT_EVALUATED.
    quality = qualities.get(getattr(reconstructed, "drawing_id", None), evidence_quality.NO_EVIDENCE)
    rows: list[tuple[str, str, str, str]] = []
    for page in reconstructed.accumulated.pages:
        number = page.get("page_number")
        for raw in page.get("raw_members") or ():
            mark = raw.get("mark") if isinstance(raw, dict) else None
            if not isinstance(mark, str) or not mark.strip():
                continue
            for field in member_fields:
                # The MEMBER's own address. A wrong mark or page resolves nothing rather than
                # borrowing a neighbour's status.
                status = quality.status_for(
                    evidence_quality.ADDRESS_MEMBER_MARK, number, mark, field)
                rows.append((mark, field, status, evidence_quality.qualification_text(status),
                             # STAGE 4F — the same diagnostic, derived the same way.
                             quality.reason_for(evidence_quality.ADDRESS_MEMBER_MARK,
                                                number, mark, field)))
    return tuple(rows)


def _recorded_reading_rows(readings: tuple[RecordedFieldReading, ...]) -> tuple:
    """Each reading as (task, field statement, evidence statement) — plain strings.

    Composed here rather than in the renderer, for the same reason the limitations are:
    what a field state or an R3 refusal MEANS is an engineering statement, and
    `app/review_ui/render.py` escapes and prints what it is handed while deciding nothing.
    """
    return tuple(
        (
            f"{reading.review_package_id} · {reading.task_id}",
            _field_statement(reading),
            _evidence_statement(reading),
        )
        for reading in readings
    )


def review_documents(project_id: str, *, repository=None) -> list[dict]:
    """The project's source documents, each with whether it carries persisted readings.

    E2E-002G. This exists so a caller can be TOLD which document a review is about instead
    of the reconstruction having to guess between them — and so the route can refuse a
    document that is not this project's before anything is reconstructed.

    `has_readings` is not a heuristic. It is the same criterion the reconstruction itself
    applies when it builds its candidate list: a document's drawing has at least one
    `page_extraction_captures` row. Nothing here infers eligibility from a filename, a page
    count, a role, a recency or how many evidence rows a document produced — a document with
    no captures is reported as having none, and never as eligible.

    A document with no drawing at all — nothing has read it yet — is returned with
    `has_readings` false rather than omitted, so a caller can tell "this project has two
    documents" from "this project has two documents and one of them has been read".

    Read-only, and scoped to the project it is given: every read below is filtered by
    `project_id`, so no identifier a caller states could reach another project's documents.
    """
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store

    readings_by_document: dict[str, bool] = {}
    for drawing_set in store.drawing_sets_for_project(project_id):
        for drawing in store.drawings_for_drawing_set(drawing_set.get("id")):
            document_id = drawing.get("document_id")
            if not document_id:
                continue
            rows = store.page_extraction_captures_for_drawing(drawing.get("id")) or []
            readings_by_document[document_id] = (
                readings_by_document.get(document_id, False) or bool(rows)
            )

    # No `role`. A document's role is a human ASSERTION with a deliberately narrow read
    # model — J64's guard pins how many modules may read one — and nothing here needs it:
    # a document is selected by its id and judged eligible by its captures. Widening a role
    # reader to label a button would be a poor trade for the invariant it costs.
    return [
        {
            "document_id": document.get("id"),
            "file_name": document.get("file_name"),
            "has_readings": readings_by_document.get(document.get("id"), False),
        }
        for document in store.project_documents_for_project(project_id)
    ]


def review_document_identity(project_id: str, document_id: str, *, repository=None):
    """The authoritative identity of ONE of this project's documents, or None.

    STAGE 51K6. The route already proves the document is this project's
    (`review_documents`); this read states the facts that proof is ABOUT:
    the row's own page count, recorded content SHA-256 and revision label, plus
    the drawings this project links to it. It is the value the reviewed workflow
    hands to `resolve_production_connection`, so the stage binding's document id
    can be checked against the document, drawing, project and source hash the
    decision used.

    The page count and hash are the DOCUMENT row's own values. A drawing's count is
    never substituted, and a missing or malformed value is carried as None rather
    than repaired. Nothing here writes, and no identifier can reach another
    project's documents because every read is filtered by `project_id`.
    """
    from app.production_reviewed_source_identity import (
        document_identity_from_documents,
    )

    if not isinstance(document_id, str) or not document_id.strip():
        return None
    store = repository
    if store is None:
        from app.engineering_data import repository as project_store

        store = project_store

    wanted = document_id.strip()
    drawing_ids = []
    for drawing_set in store.drawing_sets_for_project(project_id):
        for drawing in store.drawings_for_drawing_set(drawing_set.get("id")):
            if drawing.get("document_id") == wanted and drawing.get("id"):
                drawing_ids.append(drawing.get("id"))
    return document_identity_from_documents(
        store.project_documents_for_project(project_id),
        project_id=project_id,
        document_id=wanted,
        drawing_ids=drawing_ids,
    )


def _recorded_artifact_references(state) -> tuple[dict, ...]:
    """M67H — the durable references the recorded head actually carries.

    Read off `state.snapshot.items` and nothing else. An item with no durable
    path is OMITTED (it produced no stored artifact); it is never represented by
    the project pointer, by `generated_files` (which can hold local working
    paths), or by an invented digest. The shape mirrors the M67G response
    reference so a caller can compare what it was told with what was recorded.
    """
    if state.snapshot is None:
        return ()
    # `getattr` so a duck-typed test double written before M67H still composes.
    instance = getattr(state.snapshot, "review_instance_id", None)
    return tuple(
        {
            "scope": "REVIEW_INSTANCE" if instance is not None else "PROJECT",
            "review_instance_id": instance,
            "review_revision": state.snapshot.review_revision,
            "review_package_id": item.review_package_id,
            "connection_id": item.connection_id,
            "durable_path": item.durable_artifact_path,
            "sha256": item.durable_artifact_sha256,
        }
        for item in state.snapshot.items
        if getattr(item, "durable_artifact_path", None) is not None
    )


def _review_members(reconstructed, view, section_matcher=None) -> tuple[dict, ...]:
    """The member context one review already holds, stated for the section-identity action.

    N1. The rows are the reconstruction's OWN `_member_rows` — the first row per mark the
    pipeline consolidates on — so the id a client sends back is exactly the row a
    recorded decision is applied to. A duplicate mark is represented ONCE, as the selected
    row: the sibling is never offered, because a decision for it would be refused and
    offering it would invite a refusal.

    Only the marks the review's connections actually reference are returned. A document-
    scoped review must not dump every project member into its response, and a member its
    connections never name is not part of this review's decisions.

    `is_plate_family` is classified through the SAME matcher the pipeline uses when one
    is supplied, so a row extracted before a catalogue row existed is not mislabelled by
    its stale recorded family. The recorded `section_family` is carried separately and
    unchanged. Classification only: it neither admits geometry nor decides a gate.

    Read-only and pure over the composition it is handed. A reconstruction that refused
    (or a view it did not render) states no members rather than an empty verdict.
    """
    if reconstructed is None or view is None:
        return ()
    workflow = getattr(reconstructed, "workflow", None)
    member_rows = getattr(workflow, "_member_rows", None) or {}
    if not isinstance(member_rows, Mapping):
        return ()

    referenced = set()
    for item in (*view.review_items, *view.completed_items):
        extracted = getattr(item, "extracted", None)
        for mark in getattr(extracted, "member_references", ()) or ():
            if isinstance(mark, str) and mark.strip():
                referenced.add(mark)
    if not referenced:
        return ()

    match = getattr(section_matcher, "match", None) if section_matcher is not None else None
    members = []
    for mark, row in member_rows.items():
        if mark not in referenced or not isinstance(row, Mapping):
            continue
        recorded_family = row.get("section_family")
        family = recorded_family
        token = row.get("section_name") or row.get("section_name_raw")
        if callable(match) and isinstance(token, str) and token.strip():
            matched = match(token)
            if isinstance(matched, Mapping) and matched.get("family"):
                family = matched.get("family")
        members.append({
            # INTERNAL. The authenticated section-identity action addresses this row; a
            # client display uses the mark and section, never this id.
            "member_id": row.get("id"),
            "mark": mark,
            "section_name": row.get("section_name"),
            "section_name_raw": row.get("section_name_raw"),
            "section_family": recorded_family,
            "section_resolution": row.get("section_resolution"),
            "length_mm": row.get("length_mm"),
            "grade": row.get("grade"),
            "review_status": row.get("review_status"),
            "source_drawing_id": row.get("source_drawing_id"),
            "source_page": row.get("source_page"),
            # Classification only, through the pipeline's own matcher when one is supplied.
            "is_plate_family": family in PLATE_CATALOGUE_FAMILIES,
            # The map is already the first-row-per-mark consolidation, so every entry is
            # the row the reconstruction selects for its mark.
            "selected_for_mark": True,
        })
    return tuple(members)


def build_workflow_review(
    project_id: str,
    *,
    document_id: str | None = None,
    review_instance_id: str | None = None,
    section_matcher=None,
    repository=None,
    recorded_state=None,
) -> WorkflowReview:
    """One project's review: the recorded band, the reconstructed band, and the limits.

    The persisted state is read FIRST, so a project whose reading cannot be
    reconstructed still renders the review state that IS recorded against it. A
    refusal is a statement about the reconstruction, never a reason to hide the store.

    J23's `CaptureRefused` and 7AZ's `ValueError` are not caught here: J24A
    deliberately does not re-wrap another authority's refusal, and neither does this.
    The recorded readings (J81) are read under the same standing: they go through J80's
    boundary, which re-states none of R3's refusals and swallows none of them either, so
    a refusal arrives as R3's own outcome rather than as an absence.

    `repository` is J24A's own seam (the project store, or a double for it);
    `section_matcher`, `recorded_state` and `capture_history_for_drawing` are this
    module's (see the seams above). The capture seam is a module-level function rather
    than a parameter so that a test replaces the SAME seam a request uses, instead of a
    different route through the same read.
    """
    state = (
        recorded_review_state(project_id, review_instance_id=review_instance_id)
        if recorded_state is None
        else recorded_state
    )

    reconstructed: ReconstructedProjectWorkflow | None = None
    refusal_code = ""
    refusal_detail = ""
    matcher = (
        section_matcher if section_matcher is not None else section_matcher_for_review()
    )
    try:
        reconstructed = reconstruct_project_workflow(
            project_id,
            section_matcher=matcher,
            repository=repository,
            # E2E-002G — the document this review is ABOUT, when the caller named one.
            # `None` is the pre-existing request and behaves exactly as it always has: a
            # project whose readings belong to one document is reconstructed, and a project
            # with several refuses rather than choosing. Nothing here infers a document.
            document_id=document_id,
        )
    except ReconstructionRefused as refused:
        refusal_code = refused.code
        refusal_detail = refused.detail

    if reconstructed is None:
        # J24A's documented meaning for None: the PROJECT does not exist.
        refusal_code = refusal_code or PROJECT_NOT_FOUND
        refusal_detail = refusal_detail or (
            f"no project exists with id {project_id!r}; there is no persisted reading to "
            "reconstruct a review from and none is invented"
        )
        view = None
        identity: tuple = (("Project", project_id), ("Reconstruction revision", "—"))
        coverage: tuple = ()
        capture_runs: tuple = ()
    else:
        view = render_project_view(build_project_review_contract(reconstructed.workflow))
        identity = _identity_rows(reconstructed, view.revision)
        coverage = _coverage_rows(reconstructed)
        capture_runs = tuple(reconstructed.capture_run_ids)

    persisted_view = (
        render_project_view(project_contract_from_snapshot(state.snapshot))
        if state.snapshot is not None else None
    )

    # J81: the recorded band's evidence half, read off the PERSISTED items the store returned
    # and off nothing else. An item recorded before J72 recorded an origin carries none, and
    # its candidate half reads as R3's `RUN_ABSENT` — the true answer, left as it is.
    recorded_field_readings = (
        read_recorded_field_readings(
            state.snapshot, captures_for_drawing=capture_history_for_drawing,
        )
        if state.snapshot is not None else ()
    )

    return WorkflowReview(
        project_id=project_id,
        identity=identity,
        coverage=coverage,
        capture_runs=capture_runs,
        reconstructed=reconstructed,
        view=view,
        refusal_code=refusal_code,
        refusal_detail=refusal_detail,
        persisted_code=state.code,
        persisted_revisions=tuple(state.revisions),
        # The persisted band's own evidence, taken from the snapshot `recorded_review_state`
        # already returned above — no second read, and no derivation from the reconstruction.
        recorded_evidence_run_ids=(
            tuple(state.snapshot.evidence_run_ids) if state.snapshot is not None else ()
        ),
        persisted_view=persisted_view,
        recorded_field_readings=recorded_field_readings,
        limitations=_limitations(view, persisted_view),
        # STAGE 3: the CURRENT reading's own evidence quality, computed here from the
        # reconstruction's accumulated pages through the accepted context. A refusal presents no
        # connections, so it states nothing rather than an empty verdict.
        evidence_quality=_evidence_quality_rows(reconstructed, project_id),
        # STAGE 4C: the MEMBER-addressed evidence, scoped to each member's own mark and page.
        member_evidence=_member_evidence_rows(reconstructed, project_id),
        # M67H — the recorded head's own instance and durable artifact references,
        # carried from the snapshot the store already returned. No second read and
        # no derivation from the reconstruction or the project pointer.
        review_instance_id=(
            getattr(state.snapshot, "review_instance_id", None)
            if state.snapshot is not None else None),
        recorded_artifact_references=_recorded_artifact_references(state),
        # N1 — the member context this review's own connections reference, from the
        # reconstruction's selected rows. A refusal states none. The matcher is the SAME
        # one the reconstruction used, so the plate-family hint cannot disagree with the
        # pipeline's own classification.
        members=_review_members(reconstructed, view, matcher),
    )


def render_workflow_review(review: WorkflowReview) -> str:
    """The composed review as a page. Pure: it reads nothing and writes nothing.

    Kept separate from `build_workflow_review` so that "rendering changes no state" is
    a property of a function that has no way to change any, and so the same
    composition can be rendered twice and compared.
    """
    return render.render_workflow_review_page(
        review.view,
        identity=review.identity,
        coverage=review.coverage,
        capture_runs=review.capture_runs,
        persisted_code=review.persisted_code,
        persisted_revisions=review.persisted_revisions,
        persisted_view=review.persisted_view,
        recorded_readings=_recorded_reading_rows(review.recorded_field_readings),
        evidence_quality=review.evidence_quality,
        member_evidence=review.member_evidence,
        limitations=review.limitations,
        refusal_code=review.refusal_code,
        refusal_detail=review.refusal_detail,
        action_prefix=f"/production/review/{review.project_id}",
    )
