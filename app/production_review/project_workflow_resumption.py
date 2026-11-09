"""
Milestone J46 — PRODUCTION REVIEW RESUMPTION, REPLAY GUARD AND RESOLUTION SAFETY.

WHAT THIS IS
============
The state/resumption bridge between the components that already exist:

    project_workflow_reconstruction   revision 0 from persisted capture   (J24A)
    connection_review_repository      the persisted review chain           (J22)
    connection_review_snapshot        the replay codec and the projection  (J21/J22)
    project_workflow                  the state and its pure assembly      (7AJ)

It answers one question, and only one:

    what is this project's review workflow NOW, reconstructed from revision 0
    plus the revisions J22 persisted — without the Python process that
    produced them, and without regenerating any of their work?

Every connection state it returns comes out of a persisted row. Nothing is
re-run, re-gated, re-dispatched, re-verified, re-generated or uploaded: the
historical outcomes recorded in J22 are authoritative for replay, and this
module's whole job is to hand them back as a genuine 7AJ state.

WHY NOTHING IS RE-EXECUTED
==========================
The obvious implementation of "resume" is to replay each revision by calling
`resolve_project_connection` again. That would be wrong in three separate ways,
and the reasons are worth stating because each one is a real engineering fact,
not a preference:

  * It would generate a SECOND fabrication drawing for a connection that
    already has one. 7AJ processes a connection AT MOST ONCE for exactly this
    reason; re-resolving would duplicate production.
  * A historical generation FAILURE would be re-run and might succeed, or a
    historical verification FAILURE might pass. Either way the replay would
    silently rewrite what actually happened, which is the opposite of
    resumption.
  * It would touch the network, the filesystem and the artifact layer purely
    to answer a question about the past.

So replay is a STATE TRANSITION over recorded rows, never a re-execution.

WHAT A RESUMED WORKFLOW IS, AND WHAT IT HONESTLY IS NOT
=======================================================
The returned `ProjectWorkflowState` carries the persisted projection of every
connection — the nine fields J22 records — and the persisted project decision,
assembled by 7AJ's OWN pure bookkeeping (`_assemble_state` recomputes counts and
the summary from the connection states; it generates nothing).

It does NOT carry the genuine 7AA pipeline objects for connections that were
already resolved. Those objects were never persisted anywhere — J22 records
their PROJECTION, not the objects — so a resumed workflow cannot supply them.
The record for such a connection is therefore assembled EMPTY, which is the
truth about what is recoverable, rather than a rebuilt object standing in for
one that is gone. This matters to J47: the composite gate needs a live pipeline
per connection, so a resumed workflow alone cannot resolve the NEXT connection
without re-obtaining the historical ones. That gap is reported, not papered
over — see the J46 report.

THE TEN-KEY AGREEMENT GUARD
===========================
`ProjectConnectionState` is compared to a persisted item through an explicit
ten-key plain-data projection (`AGREEMENT_KEYS`), never by object equality:

    review_revision          the containing snapshot's header
    review_package_id        \
    connection_id             |
    decision                  |
    output_status             |
    verification_status       |  the persisted item
    generated_files           |
    blocker_codes             |
    warning_codes             |
    last_processed_revision  /

Two reasons it is a projection rather than `==`. The first is that the objects
being compared are of different types (a `ProjectConnectionState` and a
`ReviewSnapshotItem`) and a shared-key comparison is the only well-defined one.
The second is that these states are downstream of CAD work: an object may carry
an OCCT/CadQuery handle that differs by identity while every plain value agrees,
and object equality would report that as a disagreement. The guard compares
plain data and reports WHICH key diverged, so a disagreement names its cause
instead of printing two reprs.

WITHIN THIS MODULE the guard is a regression check on the adapter: the replayed
connection is decoded by J22's own `_state_from_item`, so an agreement failure
means this module's projection has drifted from the codec it decodes with. Its
DISCRIMINATING use is J47's: comparing a freshly computed result against
persisted history before recording it. The comparator itself is exercised
against a divergence in every one of the ten keys.

RESOLUTION TASK OWNERSHIP
=========================
7AJ already refuses, inline, a resolution whose task id is not a task of the
target package. That guard lives inside `resolve_project_connection`, which J46
must not modify, and it does not reject a DUPLICATED task id — a list naming the
same task twice passes it. J46 adds the reusable pre-validation seam instead:
`validate_resolution_task_ownership`, which a caller runs BEFORE the resolver so
that an invalid request is refused before any part of it is applied. It refuses
a duplicated task, a task of another connection in the same project, and a task
of no connection of this project — and it never consults another project, which
is why "unknown" and "another project's" are one predicate here: a task id that
belongs to no connection of this project is refused, and looking further would
itself be the cross-project read the guard exists to prevent.

WHAT THIS MODULE NEVER DOES
===========================
No writes of any kind: no insert, no snapshot, no claim, no artifact, no upload,
no download, no generation, no dispatch, no verification, no AI call, no
extraction, no retry. No route, no schema, no migration, no second revision
source, no second codec and no second decision rule. It reads persisted rows and
does arithmetic over what they say.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.connection_review_snapshot import (
    STAGE_EVIDENCE_KEY,
    TUPLE_TAG,
    ReviewSnapshot,
    ReviewSnapshotItem,
    _state_from_item,
    connection_contract_from_item,
)
from app.cad_engine.exception_resolution import (
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    ANSWER_BOLT_CALLOUT_VALUE,
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    TASK_PROVIDE_BOLT_CALLOUT,
    TASK_PROVIDE_COMPONENT_PLACEMENTS,
    TASK_SELECT_ATTACHMENT_PLACEMENT,
    HumanResolution,
    apply_human_resolution,
)
from app.cad_engine.project_workflow import (
    ProjectConnectionRecord,
    ProjectConnectionState,
    ProjectWorkflowState,
    _assemble_state,
)

__all__ = [
    "AGREEMENT_KEYS",
    "RESUMPTION_REFUSALS",
    "RESOLUTION_REFUSALS",
    "RESUMPTION_DISAGREES_WITH_HISTORY",
    "RESUMPTION_DUPLICATE_REVISION",
    "RESUMPTION_EXPECTED_REVISION_AHEAD",
    "RESUMPTION_EXPECTED_REVISION_INVALID",
    "RESUMPTION_EXPECTED_REVISION_STALE",
    "RESUMPTION_HISTORY_GAP",
    "RESUMPTION_INCOMPLETE_SNAPSHOT",
    "RESUMPTION_NOT_ONE_CONNECTION",
    "RESUMPTION_PACKAGE_UNKNOWN",
    "RESUMPTION_RESOLUTION_UNREADABLE",
    "RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY",
    "RESUMPTION_BOLT_CALLOUT_CONTRADICTORY",
    "RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY",
    "bolt_callout_requested_package_ids",
    "component_placement_requested_package_ids",
    "component_placement_recorded_assemblies",
    "attachment_placement_required_package_ids",
    "RESUMPTION_SNAPSHOT_NOT_OF_THIS_PROJECT",
    "RESOLUTION_TARGET_UNKNOWN",
    "RESOLUTION_TASK_DUPLICATED",
    "RESOLUTION_TASK_FOREIGN_CONNECTION",
    "RESOLUTION_TASK_NOT_OF_THIS_PROJECT",
    "AgreementReport",
    "ResolutionTaskRefused",
    "ResumedProjectWorkflow",
    "ResumptionRefused",
    "agreement_projection_from_item",
    "agreement_projection_from_state",
    "agreement_reports",
    "check_expected_revision",
    "compare_agreement",
    "replay_revision",
    "resolutions_from_item",
    "resume_project_workflow",
    "task_index_from_exception_package",
    "validate_history",
    "validate_resolution_task_ownership",
]

#: The ten keys the agreement guard compares, in the order a divergence is reported. The
#: order is fixed so that a state diverging in several keys reports the same one every
#: time — a guard whose answer depends on dict iteration order is not a deterministic one.
AGREEMENT_KEYS = (
    "review_revision",
    "review_package_id",
    "connection_id",
    "decision",
    "output_status",
    "verification_status",
    "generated_files",
    "blocker_codes",
    "warning_codes",
    "last_processed_revision",
)

# ---------------------------------------------------------------- resumption refusals
RESUMPTION_HISTORY_GAP = "RESUMPTION_HISTORY_GAP"
RESUMPTION_DUPLICATE_REVISION = "RESUMPTION_DUPLICATE_REVISION"
RESUMPTION_EXPECTED_REVISION_INVALID = "RESUMPTION_EXPECTED_REVISION_INVALID"
RESUMPTION_EXPECTED_REVISION_AHEAD = "RESUMPTION_EXPECTED_REVISION_AHEAD"
RESUMPTION_EXPECTED_REVISION_STALE = "RESUMPTION_EXPECTED_REVISION_STALE"
RESUMPTION_PACKAGE_UNKNOWN = "RESUMPTION_PACKAGE_UNKNOWN"
RESUMPTION_INCOMPLETE_SNAPSHOT = "RESUMPTION_INCOMPLETE_SNAPSHOT"
RESUMPTION_NOT_ONE_CONNECTION = "RESUMPTION_NOT_ONE_CONNECTION"
RESUMPTION_SNAPSHOT_NOT_OF_THIS_PROJECT = "RESUMPTION_SNAPSHOT_NOT_OF_THIS_PROJECT"
RESUMPTION_RESOLUTION_UNREADABLE = "RESUMPTION_RESOLUTION_UNREADABLE"
RESUMPTION_DISAGREES_WITH_HISTORY = "RESUMPTION_DISAGREES_WITH_HISTORY"
#: M60 — a recorded task claims to be the attachment-placement task but carries a different
#: answer shape, or a bare package id. The requirement is never guessed from it.
RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY = (
    "RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY")
#: M5A — a recorded bolt-call-out task whose own identity/shape cannot be trusted. The task is
#: optional, so it is re-emitted only when its record is unambiguous; it is never guessed.
RESUMPTION_BOLT_CALLOUT_CONTRADICTORY = "RESUMPTION_BOLT_CALLOUT_CONTRADICTORY"
#: M8B — a recorded component-placement task whose identity/shape cannot be trusted. The
#: task is optional, so it is re-emitted only when its record is unambiguous.
RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY = (
    "RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY")

RESUMPTION_REFUSALS = (
    RESUMPTION_HISTORY_GAP,
    RESUMPTION_DUPLICATE_REVISION,
    RESUMPTION_EXPECTED_REVISION_INVALID,
    RESUMPTION_EXPECTED_REVISION_AHEAD,
    RESUMPTION_EXPECTED_REVISION_STALE,
    RESUMPTION_PACKAGE_UNKNOWN,
    RESUMPTION_INCOMPLETE_SNAPSHOT,
    RESUMPTION_NOT_ONE_CONNECTION,
    RESUMPTION_SNAPSHOT_NOT_OF_THIS_PROJECT,
    RESUMPTION_RESOLUTION_UNREADABLE,
    RESUMPTION_DISAGREES_WITH_HISTORY,
    RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
    RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
    RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
)

# ------------------------------------------------------- resolution-ownership refusals
RESOLUTION_TARGET_UNKNOWN = "RESOLUTION_TARGET_UNKNOWN"
RESOLUTION_TASK_NOT_OF_THIS_PROJECT = "RESOLUTION_TASK_NOT_OF_THIS_PROJECT"
RESOLUTION_TASK_FOREIGN_CONNECTION = "RESOLUTION_TASK_FOREIGN_CONNECTION"
RESOLUTION_TASK_DUPLICATED = "RESOLUTION_TASK_DUPLICATED"

RESOLUTION_REFUSALS = (
    RESOLUTION_TARGET_UNKNOWN,
    RESOLUTION_TASK_NOT_OF_THIS_PROJECT,
    RESOLUTION_TASK_FOREIGN_CONNECTION,
    RESOLUTION_TASK_DUPLICATED,
)


class ResumptionRefused(ValueError):
    """No state was resumed, for the stated reason.

    A refusal is fail-closed: a caller that receives one has no resumed workflow, no
    partial one, and nothing it may act on.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class ResolutionTaskRefused(ValueError):
    """A resolution was not applied, because a task it names is not the target's.

    Raised by the pre-validation seam, BEFORE any part of the request is applied, so a
    caller can never end up with a half-recorded set of human answers.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclasses.dataclass(frozen=True)
class AgreementReport:
    """The result of comparing two ten-key projections.

    `agrees` is the whole answer; `diverged_key` names the first key that disagreed, in
    `AGREEMENT_KEYS` order, and is None when they agree. `detail` states the two values
    for that key — the comparison is never reported as a bare boolean, because "these
    disagree" without saying where is not something a reviewer can act on.
    """

    agrees: bool
    diverged_key: str | None = None
    detail: str = ""


@dataclasses.dataclass(frozen=True)
class ResumedProjectWorkflow:
    """One project's workflow, resumed from revision 0 plus its persisted revisions.

    `workflow` is a genuine 7AJ `ProjectWorkflowState` at `head_revision`. `revisions` is
    the RECORDED chain, ascending: revision 0 first when revision 0 is recorded, then every
    revision that was replayed. It is not the same as "the revisions that were replayed" —
    K0 separated the two — because revision 0 is a recorded row AND is never replayed (the
    reconstruction IS revision 0). `agreements` holds one report per REPLAYED revision, and
    so is empty whenever nothing was replayed, including for a chain of exactly (0,).

    `capture_run_ids` (added by J47) is the reconstruction's own provenance — the
    extraction runs the readings behind revision 0 came from, in page order, exactly as
    J24A states them. It is carried so that a caller recording the NEXT revision does not
    have to reconstruct the project a second time to state where its evidence came from.
    It is not a replay concern: it is not one of `AGREEMENT_KEYS`, nothing about the
    replay depends on it, and it is empty exactly when the reconstruction states none.
    """

    project_id: str
    workflow: ProjectWorkflowState
    head_revision: int
    revisions: tuple[int, ...]
    agreements: tuple[AgreementReport, ...]
    capture_run_ids: tuple[str, ...] = ()
    #: The reconstruction's own SOURCE-EVIDENCE disagreements, per review_package_id — carried
    #: verbatim for the same reason `capture_run_ids` is: a caller resolving the NEXT revision must
    #: not have to reconstruct the project a second time to state what the drawing contradicts. The
    #: mapping is a property of revision 0's READING, which no replay changes, so it stays valid
    #: across every replayed revision. EMPTY when nobody has recorded expectations for this
    #: project's drawing — the ordinary state, which changes nothing.
    source_disagreements_by_package_id: Mapping[str, tuple[tuple[str, str], ...]] = (
        dataclasses.field(default_factory=dict))


# --------------------------------------------------------------------------------------
# The ten-key projection and its comparison.
# --------------------------------------------------------------------------------------
def _plain(value: Any) -> Any:
    """The plain-data form of one projection value.

    A sequence becomes a tuple of plain values, so a stored list and a rebuilt tuple
    compare equal; everything else is returned as it is. This is the whole of the
    "objects may differ by identity" defence: the guard never compares two objects, it
    compares the plain values a caller can read off them.
    """
    if isinstance(value, (list, tuple)):
        return tuple(_plain(item) for item in value)
    return value


def agreement_projection_from_state(
    *, review_revision: int, connection: ProjectConnectionState
) -> dict[str, Any]:
    """The ten-key projection of one rebuilt 7AJ connection state."""
    return {
        "review_revision": review_revision,
        "review_package_id": connection.package_id,
        "connection_id": connection.connection_id,
        "decision": connection.decision,
        "output_status": connection.output_status,
        "verification_status": connection.verification_status,
        "generated_files": _plain(connection.generated_files),
        "blocker_codes": _plain(connection.blockers),
        "warning_codes": _plain(connection.warnings),
        "last_processed_revision": connection.last_processed_revision,
    }


def agreement_projection_from_item(
    snapshot: ReviewSnapshot, item: ReviewSnapshotItem
) -> dict[str, Any]:
    """The ten-key projection of one persisted item, with its header's revision.

    The revision is the SNAPSHOT's, never the item's: a J22 item carries no revision of
    its own, and reading one from anywhere else would be a second revision source.
    """
    return {
        "review_revision": snapshot.review_revision,
        "review_package_id": item.review_package_id,
        "connection_id": item.connection_id,
        "decision": item.decision,
        "output_status": item.output_status,
        "verification_status": item.verification_status,
        "generated_files": _plain(item.generated_files),
        "blocker_codes": _plain(item.blocker_codes),
        "warning_codes": _plain(item.warning_codes),
        "last_processed_revision": item.last_processed_revision,
    }


def compare_agreement(left: Mapping, right: Mapping) -> AgreementReport:
    """Compares two projections on the ten keys, naming the first that diverges.

    Deterministic and side-effect free: it reads both mappings, compares the ten keys in
    `AGREEMENT_KEYS` order, and returns. It never compares whole objects, so two states
    carrying different CAD handles but the same plain values agree.
    """
    for key in AGREEMENT_KEYS:
        left_value = _plain(left.get(key))
        right_value = _plain(right.get(key))
        if left_value != right_value:
            return AgreementReport(
                agrees=False,
                diverged_key=key,
                detail=(
                    f"{key} disagrees: replayed {left_value!r} vs persisted {right_value!r}"
                ),
            )
    return AgreementReport(agrees=True)


# --------------------------------------------------------------------------------------
# History validation and the expected-revision guard.
# --------------------------------------------------------------------------------------
def _real_int(value: Any) -> bool:
    """True when the value is a whole number — a bool is not one, here or anywhere."""
    return isinstance(value, int) and not isinstance(value, bool)


def validate_history(revisions: Sequence[int]) -> tuple[int, ...]:
    """The REPLAYED revision chain, refused unless it is contiguous from 1.

    The chain starts at 1 because revision 0 is the state the reconstruction has ALREADY
    produced, and so is never replayed — replaying it would be replaying revision 0 onto
    itself. It is not that revision 0 goes unrecorded: it IS recorded, by the opening
    route's baseline, which is why `_read_history` reads it and `resume_project_workflow`
    reports it in `revisions`. K0 separated the RECORDED chain from the REPLAYED one and
    this function owns the second, so what it accepts begins at the first resolve — the
    revision that advanced the workflow to 1.

    A gap cannot be replayed — the state between the two revisions was never persisted,
    so "what was the review state at revision N?" would have no answer — and renumbering
    a revision to close the gap would be a second revision system, which J21 forbids.
    A duplicate is refused for the same reason a second source would be: two rows
    claiming one revision are two answers to one question.
    """
    values = tuple(revisions)
    for revision in values:
        if not _real_int(revision) or revision < 1:
            raise ResumptionRefused(
                RESUMPTION_HISTORY_GAP,
                f"the persisted chain holds {revision!r}; a recorded review revision is a "
                "whole number of at least 1, because revision 0 is the reconstructed state "
                "and is never replayed onto it",
            )

    ordered = tuple(sorted(values))
    if len(set(ordered)) != len(ordered):
        duplicates = sorted({r for r in ordered if ordered.count(r) > 1})
        raise ResumptionRefused(
            RESUMPTION_DUPLICATE_REVISION,
            f"revision(s) {duplicates} were read more than once; two rows for one revision "
            "are two answers to one question, and neither is chosen here",
        )

    expected = tuple(range(1, len(ordered) + 1))
    if ordered != expected:
        missing = sorted(set(expected) - set(ordered))
        raise ResumptionRefused(
            RESUMPTION_HISTORY_GAP,
            f"the persisted chain is {list(ordered)} where a contiguous chain from 1 is "
            f"{list(expected)}; revision(s) {missing} were never recorded, and the state "
            "between two revisions cannot be replayed from the rows that exist",
        )
    return ordered


def check_expected_revision(expected_revision: Any, *, head_revision: int) -> None:
    """Refuses an expectation the persisted chain does not satisfy.

    `None` means the caller asserts nothing and is always satisfied. Otherwise the
    expectation must equal the persisted head exactly: an expectation AHEAD of the chain
    is a caller that believes in a review nobody recorded, and one BEHIND it is a caller
    holding a stale view. Both are refused rather than reconciled, because the only
    authority on which revision a project is at is J22's own rows.
    """
    if expected_revision is None:
        return
    if not _real_int(expected_revision) or expected_revision < 0:
        raise ResumptionRefused(
            RESUMPTION_EXPECTED_REVISION_INVALID,
            f"expected_revision was {expected_revision!r}; a review revision is a "
            "non-negative whole number",
        )
    if expected_revision > head_revision:
        raise ResumptionRefused(
            RESUMPTION_EXPECTED_REVISION_AHEAD,
            f"the caller expects revision {expected_revision} but the project's persisted "
            f"review chain ends at {head_revision}; a revision nobody recorded is not "
            "resumed",
        )
    if expected_revision < head_revision:
        raise ResumptionRefused(
            RESUMPTION_EXPECTED_REVISION_STALE,
            f"the caller expects revision {expected_revision} but the project has since "
            f"reached {head_revision}; a stale view of a review is never resumed as if it "
            "were current",
        )


# --------------------------------------------------------------------------------------
# Resolution task ownership — the reusable pre-validation seam.
# --------------------------------------------------------------------------------------
def task_index_from_exception_package(exception_package: Any) -> dict[str, tuple[str, ...]]:
    """The connection-task contract as plain data: review package id -> its task ids.

    The adapter the seam is called with. Reading the package's own grouping rather than
    flattening every task into one set is the entire point: which CONNECTION a task
    belongs to is exactly what is being validated.
    """
    index: dict[str, tuple[str, ...]] = {}
    for group in exception_package.connection_tasks:
        index[group.review_package_id] = tuple(task.task_id for task in group.tasks)
    return index


def validate_resolution_task_ownership(
    *,
    package_id: Any,
    task_index: Mapping[str, Sequence[str]],
    resolutions: Sequence[Any],
) -> None:
    """Refuses any resolution naming a task that is not the target connection's.

    Run BEFORE the resolver, so a refused request leaves nothing behind. Four refusals:

      * the target package is not a connection of this project;
      * the same task id is named twice — 7AJ's inline guard does not catch this, and a
        request that answers one question twice is ambiguous rather than merely wrong;
      * the task belongs to ANOTHER connection of this project;
      * the task belongs to no connection of this project, which is the same predicate
        whether the id was invented or belongs to another project: this seam consults one
        project's tasks and looking further would be the cross-project read it exists to
        prevent.
    """
    if not isinstance(package_id, str) or not package_id:
        raise ResolutionTaskRefused(
            RESOLUTION_TARGET_UNKNOWN,
            f"the target package was {package_id!r}; a resolution is validated against the "
            "connection it addresses",
        )
    if package_id not in task_index:
        raise ResolutionTaskRefused(
            RESOLUTION_TARGET_UNKNOWN,
            f"{package_id!r} is not a connection of this project (connections: "
            f"{sorted(task_index)}); nothing was validated and nothing was applied",
        )

    own = tuple(task_index[package_id])
    seen: list[str] = []
    for resolution in resolutions:
        task_id = getattr(resolution, "task_id", None)
        if not isinstance(task_id, str) or not task_id:
            raise ResolutionTaskRefused(
                RESOLUTION_TASK_NOT_OF_THIS_PROJECT,
                f"a resolution carries task id {task_id!r}; a task id is a non-empty str",
            )
        seen.append(task_id)

    duplicates = sorted({task_id for task_id in seen if seen.count(task_id) > 1})
    if duplicates:
        raise ResolutionTaskRefused(
            RESOLUTION_TASK_DUPLICATED,
            f"task id(s) {duplicates} were named more than once; a request that answers one "
            "question twice is refused rather than applied twice",
        )

    foreign = [task_id for task_id in seen if task_id not in own]
    if foreign:
        elsewhere = sorted(
            other for other, tasks in task_index.items()
            if other != package_id and any(task_id in tasks for task_id in foreign)
        )
        if elsewhere:
            raise ResolutionTaskRefused(
                RESOLUTION_TASK_FOREIGN_CONNECTION,
                f"resolution task id(s) {foreign} belong to {elsewhere}, not to "
                f"{package_id}; a resolution recorded for one connection is never applied "
                "to another",
            )
        raise ResolutionTaskRefused(
            RESOLUTION_TASK_NOT_OF_THIS_PROJECT,
            f"resolution task id(s) {foreign} address no task of {package_id} in this "
            f"project (its tasks are {list(own)}); a resolution is only ever applied to the "
            "connection whose task it answers",
        )


# --------------------------------------------------------------------------------------
# Reading the recorded answers back.
# --------------------------------------------------------------------------------------
def _resolution_from_payload(payload: Mapping, *, where: str) -> HumanResolution:
    """One persisted resolution payload as a `HumanResolution`, or a refusal.

    Every field is read and none is defaulted: a payload missing an answer is refused
    rather than replayed as a blank one, because a blank human answer and an unrecorded
    one would then look the same.
    """
    if not isinstance(payload, Mapping):
        raise ResumptionRefused(
            RESUMPTION_RESOLUTION_UNREADABLE,
            f"{where}: the recorded resolution is {type(payload).__name__} rather than a "
            "mapping",
        )
    missing = [
        name for name in ("task_id", "task_type", "answer_type", "answer")
        if name not in payload
    ]
    if missing:
        raise ResumptionRefused(
            RESUMPTION_RESOLUTION_UNREADABLE,
            f"{where}: the recorded resolution is missing {missing}; a replayed answer is "
            "never assembled from a partial payload",
        )
    return HumanResolution(
        task_id=payload["task_id"],
        task_type=payload["task_type"],
        answer_type=payload["answer_type"],
        answer=payload["answer"],
        evidence=payload.get("evidence", ""),
    )


def resolutions_from_item(item: ReviewSnapshotItem) -> tuple[HumanResolution, ...]:
    """The human answers one persisted item records, in task order.

    A task that is still OPEN records no resolution and contributes none. This reads the
    answers that were actually given; it never synthesises one for an unanswered task.
    """
    answers: list[HumanResolution] = []
    for index, task in enumerate(item.tasks):
        payload = task.get("resolution") if isinstance(task, Mapping) else None
        if payload is None:
            continue
        answers.append(
            _resolution_from_payload(
                payload, where=f"{item.review_package_id}#task[{index}]"
            )
        )
    return tuple(answers)


def attachment_placement_required_package_ids(
    snapshots: Sequence[ReviewSnapshot],
) -> tuple[str, ...]:
    """The package ids whose RECORDED review tasks establish an attachment-placement
    requirement (M60).

    The append-only J22 task list is the durable source: a required connection carries a
    `SELECT_ATTACHMENT_PLACEMENT` task in every revision, OPEN while the placement is
    missing and RESOLVED once it is recorded. The requirement is therefore recovered from
    the HISTORY, not from a caller's transient flag and not from the task's current
    presence alone (a resolved task remains present by design). A task that names a
    different answer shape, or an item with no usable package id, is REFUSED rather than
    guessed at; a package required in any recorded revision stays required.
    """
    required: set[str] = set()
    for snapshot in snapshots:
        if not isinstance(snapshot, ReviewSnapshot):
            raise TypeError(
                f"snapshots must contain ReviewSnapshot values (got "
                f"{type(snapshot).__name__}).")
        for item in snapshot.items:
            package_id = item.review_package_id
            for index, task in enumerate(item.tasks):
                if not isinstance(task, Mapping):
                    raise ResumptionRefused(
                        RESUMPTION_RESOLUTION_UNREADABLE,
                        f"{package_id!r} task[{index}] is not a mapping; a recorded task "
                        "is never interpreted from a malformed payload")
                if task.get("task_type") != TASK_SELECT_ATTACHMENT_PLACEMENT:
                    continue
                if not isinstance(package_id, str) or not package_id.strip():
                    raise ResumptionRefused(
                        RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
                        "an attachment-placement task is recorded on an item with no usable "
                        "review_package_id; the requirement cannot be attached to a "
                        "connection")
                if task.get("answer_type") != ANSWER_ATTACHMENT_PLACEMENT_VALUE:
                    raise ResumptionRefused(
                        RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
                        f"{package_id!r} records an attachment-placement task with answer "
                        f"type {task.get('answer_type')!r}, not "
                        f"{ANSWER_ATTACHMENT_PLACEMENT_VALUE!r}; the requirement is not "
                        "guessed from a contradictory task")
                resolution = task.get("resolution")
                if resolution is not None:
                    if not isinstance(resolution, Mapping):
                        raise ResumptionRefused(
                            RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records a malformed attachment-placement "
                            "resolution; the requirement is never guessed from it")
                    answer = resolution.get("answer")
                    # An in-memory snapshot still carries the payload's TUPLE_TAG
                    # encoding; a row read back has already been decoded. Both forms are
                    # the same recorded answer.
                    if isinstance(answer, Mapping) \
                            and isinstance(answer.get(TUPLE_TAG), (list, tuple)):
                        answer = answer[TUPLE_TAG]
                    if not isinstance(answer, (list, tuple)) or not answer:
                        raise ResumptionRefused(
                            RESUMPTION_ATTACHMENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records an attachment-placement resolution "
                            "with no placement answer; a resolved requirement with no "
                            "recorded placement is contradictory")
                required.add(package_id)
    return tuple(sorted(required))


def bolt_callout_requested_package_ids(
    snapshots: Sequence[ReviewSnapshot],
) -> tuple[str, ...]:
    """The package ids whose RECORDED review tasks include a bolt-call-out task (M5A).

    `PROVIDE_BOLT_CALLOUT` is OPTIONAL and non-blocking, so — unlike M60's placement
    requirement — its presence records only that the caller asked for it. It must still be
    RE-EMITTED on every later reconstruction: the recorded answer is replayed against the
    task's positional id, and a task that silently disappeared would make the recorded
    revision unreplayable. The append-only J22 task list is therefore the durable source,
    exactly as it is for the placement requirement.

    A task on an item with no usable package id, one whose `answer_type` is not
    `BOLT_CALLOUT_VALUE`, or a malformed resolution is REFUSED rather than guessed at. An
    unanswered task is still a requested task and is re-emitted.
    """
    requested: set[str] = set()
    for snapshot in snapshots:
        if not isinstance(snapshot, ReviewSnapshot):
            raise TypeError(
                f"snapshots must contain ReviewSnapshot values (got "
                f"{type(snapshot).__name__}).")
        for item in snapshot.items:
            package_id = item.review_package_id
            for index, task in enumerate(item.tasks):
                if not isinstance(task, Mapping):
                    raise ResumptionRefused(
                        RESUMPTION_RESOLUTION_UNREADABLE,
                        f"{package_id!r} task[{index}] is not a mapping; a recorded task "
                        "is never interpreted from a malformed payload")
                if task.get("task_type") != TASK_PROVIDE_BOLT_CALLOUT:
                    continue
                if not isinstance(package_id, str) or not package_id.strip():
                    raise ResumptionRefused(
                        RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
                        "a bolt-call-out task is recorded on an item with no usable "
                        "review_package_id; the request cannot be attached to a connection")
                if task.get("answer_type") != ANSWER_BOLT_CALLOUT_VALUE:
                    raise ResumptionRefused(
                        RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
                        f"{package_id!r} records a bolt-call-out task with answer type "
                        f"{task.get('answer_type')!r}, not {ANSWER_BOLT_CALLOUT_VALUE!r}; "
                        "the request is not guessed from a contradictory task")
                resolution = task.get("resolution")
                if resolution is not None:
                    if not isinstance(resolution, Mapping):
                        raise ResumptionRefused(
                            RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
                            f"{package_id!r} records a malformed bolt-call-out resolution; "
                            "the request is never guessed from it")
                    answer = resolution.get("answer")
                    if isinstance(answer, Mapping) \
                            and isinstance(answer.get(TUPLE_TAG), (list, tuple)):
                        answer = answer[TUPLE_TAG]
                    if not isinstance(answer, Mapping):
                        raise ResumptionRefused(
                            RESUMPTION_BOLT_CALLOUT_CONTRADICTORY,
                            f"{package_id!r} records a bolt-call-out resolution whose "
                            "answer is not a mapping; a resolved call-out is never guessed")
                requested.add(package_id)
    return tuple(sorted(requested))


def component_placement_requested_package_ids(
    snapshots: Sequence[ReviewSnapshot],
) -> tuple[str, ...]:
    """The package ids whose RECORDED review tasks include a component-placement task (M8B).

    Like the bolt call-out, `PROVIDE_COMPONENT_PLACEMENTS` is OPTIONAL and non-blocking.
    Its presence records that the caller asked for it, and it must be RE-EMITTED on every
    later reconstruction so the recorded answer can be replayed against its positional id.
    A task on an item with no usable package id, one whose `answer_type` is not
    `COMPONENT_PLACEMENTS_VALUE`, or a malformed resolution is REFUSED rather than guessed.
    An unanswered task is still a requested task and is re-emitted.
    """
    requested, _assemblies = _component_placement_history(snapshots)
    return requested


def _component_placement_history(
    snapshots: Sequence[ReviewSnapshot],
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Recorded placement task ids and, for ANSWERED tasks, their assembly reference.

    M8D — the assembly reference is part of the durable answer, so it is recovered from
    the recorded bytes, never from a later request and never from the task's prose. An
    answered task with no usable reference, a malformed answer, or two different assembly
    ids for one package is a refusal; the recovery never guesses.
    """
    requested: set[str] = set()
    assemblies: dict[str, str] = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, ReviewSnapshot):
            raise TypeError(
                f"snapshots must contain ReviewSnapshot values (got "
                f"{type(snapshot).__name__}).")
        for item in snapshot.items:
            package_id = item.review_package_id
            for index, task in enumerate(item.tasks):
                if not isinstance(task, Mapping):
                    raise ResumptionRefused(
                        RESUMPTION_RESOLUTION_UNREADABLE,
                        f"{package_id!r} task[{index}] is not a mapping; a recorded task "
                        "is never interpreted from a malformed payload")
                if task.get("task_type") != TASK_PROVIDE_COMPONENT_PLACEMENTS:
                    continue
                if not isinstance(package_id, str) or not package_id.strip():
                    raise ResumptionRefused(
                        RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                        "a component-placement task is recorded on an item with no usable "
                        "review_package_id; the request cannot be attached to a connection")
                if task.get("answer_type") != ANSWER_COMPONENT_PLACEMENTS_VALUE:
                    raise ResumptionRefused(
                        RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                        f"{package_id!r} records a component-placement task with answer "
                        f"type {task.get('answer_type')!r}, not "
                        f"{ANSWER_COMPONENT_PLACEMENTS_VALUE!r}; the request is not guessed "
                        "from a contradictory task")
                resolution = task.get("resolution")
                if resolution is not None:
                    if not isinstance(resolution, Mapping):
                        raise ResumptionRefused(
                            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records a malformed component-placement "
                            "resolution; the request is never guessed from it")
                    answer = resolution.get("answer")
                    if isinstance(answer, Mapping) \
                            and isinstance(answer.get(TUPLE_TAG), (list, tuple)):
                        answer = answer[TUPLE_TAG]
                    if not isinstance(answer, Mapping) \
                            or not isinstance(answer.get("components"), (list, tuple)):
                        raise ResumptionRefused(
                            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records a component-placement resolution "
                            "whose answer is not an assembly placement mapping; a resolved "
                            "placement is never guessed")
                    assembly = answer.get("assembly_id")
                    if not isinstance(assembly, str) or not assembly.strip():
                        raise ResumptionRefused(
                            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records a component-placement answer with no "
                            "usable assembly_id; the assembly is never inferred")
                    assembly = assembly.strip()
                    task_reference = task.get("assembly_reference")
                    if isinstance(task_reference, str) and task_reference.strip() \
                            and task_reference.strip() != assembly:
                        raise ResumptionRefused(
                            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                            f"{package_id!r} records a component-placement answer for "
                            f"assembly {assembly!r}, but its task was created for "
                            f"{task_reference.strip()!r}; the answer never silently "
                            "overrides the task's assembly")
                else:
                    # M8F — an OPEN placement task carries its assembly reference as a
                    # STRUCTURED task field, never parsed from the question prose. A task
                    # recorded before that field existed has no recoverable reference;
                    # the resume layer refuses it by name rather than guessing.
                    assembly = task.get("assembly_reference")
                    if not isinstance(assembly, str) or not assembly.strip():
                        requested.add(package_id)
                        continue
                    assembly = assembly.strip()
                existing = assemblies.get(package_id)
                if existing is not None and existing != assembly:
                    raise ResumptionRefused(
                        RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                        f"{package_id!r} records placements for two different "
                        f"assemblies ({existing!r} and {assembly!r}); the recorded "
                        "history is ambiguous and is never resolved by revision order")
                assemblies[package_id] = assembly
                requested.add(package_id)
    return tuple(sorted(requested)), assemblies


def component_placement_recorded_assemblies(
    snapshots: Sequence[ReviewSnapshot],
) -> dict[str, str]:
    """The assembly reference recorded with each ANSWERED component-placement task (M8D)."""
    _requested, assemblies = _component_placement_history(snapshots)
    return assemblies


# --------------------------------------------------------------------------------------
# The replay.
# --------------------------------------------------------------------------------------
def _advanced_item(snapshot: ReviewSnapshot) -> ReviewSnapshotItem:
    """The one connection this revision advanced.

    A J22 revision records the WHOLE project picture — one item per connection — so
    "which connection moved at revision N" is the item whose `last_processed_revision` IS
    N. Exactly one connection is advanced per recorded revision, because 7AJ processes one
    connection per resolve; a revision that moved none, or more than one, is not a state
    this module can replay and is refused rather than guessed at.
    """
    advanced = [
        item for item in snapshot.items
        if item.last_processed_revision == snapshot.review_revision
    ]
    if len(advanced) != 1:
        raise ResumptionRefused(
            RESUMPTION_NOT_ONE_CONNECTION,
            f"revision {snapshot.review_revision} advances {len(advanced)} connection(s) "
            f"({[item.review_package_id for item in advanced]}); exactly one connection is "
            "processed per recorded revision",
        )
    return advanced[0]


def replay_revision(
    workflow: ProjectWorkflowState, *, snapshot: ReviewSnapshot
) -> ProjectWorkflowState:
    """The next state, rebuilt from one persisted revision and nothing else.

    Every connection state comes from the snapshot's own items, decoded by J22's codec,
    and the project decision is the recorded one. The single connection this revision
    advanced also has its recorded answers re-applied to the exception contract, so the
    package a later revision's tasks are read from is the package history actually had.

    The advanced connection's stage record is assembled EMPTY. Its genuine 7AA pipeline,
    7AD rerun, 7AE gate, 7AF dispatch and 7AG verification objects were never persisted —
    J22 records their projection — so a resumed workflow has no honest way to supply them
    and does not invent any. Its PROJECTION, which is what a review is rendered from, is
    complete.
    """
    if not isinstance(workflow, ProjectWorkflowState):
        raise TypeError(
            f"workflow must be a ProjectWorkflowState (got {type(workflow).__name__})."
        )
    if not isinstance(snapshot, ReviewSnapshot):
        raise TypeError(
            f"snapshot must be a ReviewSnapshot (got {type(snapshot).__name__})."
        )
    if snapshot.project_id != workflow.project_id:
        raise ResumptionRefused(
            RESUMPTION_SNAPSHOT_NOT_OF_THIS_PROJECT,
            f"the snapshot belongs to {snapshot.project_id!r} while the workflow belongs to "
            f"{workflow.project_id!r}; a review state is never replayed onto another "
            "project",
        )
    if snapshot.review_revision != workflow.revision + 1:
        raise ResumptionRefused(
            RESUMPTION_HISTORY_GAP,
            f"revision {snapshot.review_revision} cannot follow the workflow's revision "
            f"{workflow.revision}; revisions are replayed in ascending order with no gap",
        )

    by_package: dict[str, ReviewSnapshotItem] = {}
    for item in snapshot.items:
        if item.review_package_id in by_package:
            raise ResumptionRefused(
                RESUMPTION_INCOMPLETE_SNAPSHOT,
                f"revision {snapshot.review_revision} records "
                f"{item.review_package_id!r} more than once; the persisted picture of a "
                "revision names each connection once",
            )
        by_package[item.review_package_id] = item

    known = [connection.package_id for connection in workflow.connections]
    unknown = sorted(set(by_package) - set(known))
    if unknown:
        raise ResumptionRefused(
            RESUMPTION_PACKAGE_UNKNOWN,
            f"revision {snapshot.review_revision} records connection(s) {unknown} that are "
            f"not connections of this project ({known}); a recorded revision is never "
            "replayed onto a project it does not describe",
        )
    missing = sorted(set(known) - set(by_package))
    if missing:
        raise ResumptionRefused(
            RESUMPTION_INCOMPLETE_SNAPSHOT,
            f"revision {snapshot.review_revision} records no state for connection(s) "
            f"{missing}; a partial revision is never replayed as a whole one",
        )

    advanced = _advanced_item(snapshot)

    if workflow._exception_package is None and resolutions_from_item(advanced):
        raise ResumptionRefused(
            RESUMPTION_RESOLUTION_UNREADABLE,
            f"revision {snapshot.review_revision} records human answers for "
            f"{advanced.review_package_id} but the workflow carries no exception "
            "contract to apply them to",
        )

    new_connections = tuple(
        _state_from_item(by_package[connection.package_id])
        for connection in workflow.connections
    )
    # Rehydrate the versioned production-stage record and the recorded 7AK contract for
    # EVERY connection whose item carries one. The advanced connection's live stage
    # objects were never persisted, so its record stays empty apart from the recorded
    # evidence; untouched connections keep their existing record plus the same evidence.
    stage_by_package: dict[str, dict] = {}
    contract_by_package: dict[str, object] = {}
    for item in snapshot.items:
        stage = item.evidence.get(STAGE_EVIDENCE_KEY)
        if stage is None:
            continue
        stage_by_package[item.review_package_id] = stage
        contract_by_package[item.review_package_id] = connection_contract_from_item(
            snapshot, item)
    new_records = tuple(
        ProjectConnectionRecord(
            pipeline=None,
            rerun_outcome=None,
            gate_result=None,
            dispatch_result=None,
            verification_result=None,
            recorded_stage_evidence=stage_by_package.get(connection.package_id),
            recorded_contract=contract_by_package.get(connection.package_id),
        )
        if connection.package_id == advanced.review_package_id
        else dataclasses.replace(
            record,
            recorded_stage_evidence=stage_by_package.get(connection.package_id),
            recorded_contract=contract_by_package.get(connection.package_id),
        )
        for connection, record in zip(workflow.connections, workflow.connection_records)
    )

    exception_package = workflow._exception_package
    answers = resolutions_from_item(advanced)
    if exception_package is not None:
        validate_resolution_task_ownership(
            package_id=advanced.review_package_id,
            task_index=task_index_from_exception_package(exception_package),
            resolutions=answers,
        )
        for answer in answers:
            exception_package = apply_human_resolution(exception_package, answer)

    replayed = _assemble_state(
        workflow.project_id,
        snapshot.review_revision,
        new_connections,
        new_records,
        snapshot.project_status,
        workflow._collection,
        workflow._initial,
        exception_package,
        workflow._member_rows,
        workflow._member_placements,
        workflow._section_matcher,
        # The reconstruction supplied the plate-joint reader for the CURRENT project
        # picture. A replay that dropped it would make a later resolve refuse a plate
        # joint whose decisions were already read; the reader is carried, never
        # re-created or guessed.
        plate_joint_reader=workflow._plate_joint_reader,
        extra_lines=(),
        intake=workflow._intake,
    )

    # The guard, over EVERY connection the revision records — not only the advanced one,
    # because a replay that silently lost a connection's recorded state would otherwise
    # pass by not being looked at.
    for report in agreement_reports(replayed, snapshot):
        if not report.agrees:
            raise ResumptionRefused(
                RESUMPTION_DISAGREES_WITH_HISTORY,
                f"revision {snapshot.review_revision}: {report.detail}. A replay that "
                "disagrees with the rows it was replayed from is refused rather than "
                "returned; the persisted record is what happened.",
            )
    return replayed


def agreement_reports(
    workflow: ProjectWorkflowState, snapshot: ReviewSnapshot
) -> tuple[AgreementReport, ...]:
    """One report per connection, comparing a rebuilt state against the revision it came from.

    The comparison is per connection rather than per revision so that a divergence names
    both the revision and the connection it is in: a project-level "these disagree" would
    leave a reviewer to find which of the project's connections moved.
    """
    by_package = {item.review_package_id: item for item in snapshot.items}
    reports: list[AgreementReport] = []
    for connection in workflow.connections:
        item = by_package.get(connection.package_id)
        if item is None:
            reports.append(
                AgreementReport(
                    agrees=False,
                    diverged_key="review_package_id",
                    detail=(
                        f"revision {snapshot.review_revision} records no state for "
                        f"connection {connection.package_id}"
                    ),
                )
            )
            continue
        report = compare_agreement(
            agreement_projection_from_state(
                review_revision=snapshot.review_revision, connection=connection
            ),
            agreement_projection_from_item(snapshot, item),
        )
        if not report.agrees:
            reports.append(
                AgreementReport(
                    agrees=False,
                    diverged_key=report.diverged_key,
                    detail=(
                        f"connection {connection.package_id}: {report.detail}"
                    ),
                )
            )
        else:
            reports.append(report)
    return tuple(reports)


# --------------------------------------------------------------------------------------
# Reading the persisted chain.
# --------------------------------------------------------------------------------------
def _read_history(
    project_id: str, *, review_instance_id: str | None = None
) -> tuple[ReviewSnapshot, ...]:
    """Every recorded revision of one project, ascending, revision 0 INCLUDED.

    The reads are the persistence layer's own (`latest_recorded_revision` for the head,
    then `load_review_snapshot` per revision); this module writes no query of its own and
    opens no client at import. A revision whose header exists but whose rows cannot be
    read back is a gap and is refused as one.

    REVISION 0 IS A RECORDED REVISION, and reading it is the correction K0 makes. It is
    easy to read `validate_history`'s rule ("the chain starts at 1") as saying revision 0
    is not recorded at all. It says something narrower: revision 0 is not REPLAYED, because
    the reconstruction `resume_project_workflow` has already performed IS revision 0. The
    ROW is real — the opening route writes the baseline through J22 at revision 0, and a
    resolution extends a chain that begins there — so a project whose chain is exactly
    (0,) has a recorded revision and is not a project with an empty history. Collapsing
    both into one empty tuple is what made the second case unreadable, and
    `latest_recorded_revision` answering None is the ONLY thing that means "nothing is
    recorded". Which revisions are replayed is decided by the caller, not here.

    STAGE 7W — `review_instance_id` narrows BOTH reads to ONE review instance, and it is the
    same narrowing the caller's write will use. It is passed to the head read and to every
    per-revision read, so the chain this function returns cannot be assembled from two
    pictures: without it, a project reviewing a second document would have that document's
    revisions replayed into the first document's workflow, and the revision number derived
    from the result would be a number in the wrong chain.

    It is OPTIONAL and absent by default, and an absent one leaves every read exactly where
    it was: the project-scoped chain, which is what an unnamed caller has always asked for.
    """
    from app.engineering_data import connection_review_repository as review_store


    head = review_store.latest_recorded_revision(
        project_id, review_instance_id=review_instance_id
    )
    if head is None:
        return ()
    snapshots: list[ReviewSnapshot] = []
    for revision in range(0, head + 1):
        snapshot = review_store.load_review_snapshot(
            project_id, revision, review_instance_id=review_instance_id
        )
        if snapshot is None:
            raise ResumptionRefused(
                RESUMPTION_HISTORY_GAP,
                f"the project's review chain reaches revision {head} but revision "
                f"{revision} could not be read back; a chain with an unreadable link is "
                "not resumed",
            )
        snapshots.append(snapshot)
    return tuple(snapshots)


def _head_revision(snapshots: Sequence[ReviewSnapshot]) -> int:
    """The highest recorded revision, or 0 when nothing is recorded.

    An empty history is revision 0: the reconstructed state is the project's review
    state, and no revision has been recorded on top of it.
    """
    return max((snapshot.review_revision for snapshot in snapshots), default=0)


def resume_project_workflow(
    project_id: str,
    *,
    section_matcher: Any,
    expected_revision: Any = None,
    repository: Any = None,
    history: Sequence[ReviewSnapshot] | None = None,
    document_id: str | None = None,
    review_instance_id: str | None = None,
    request_bolt_callout_package_ids: Sequence[str] = (),
    request_component_placement_package_ids: Sequence[str] = (),
    component_placement_assembly_reference: str | None = None,
    component_placement_assembly_references: Mapping[str, str] | None = None,
) -> ResumedProjectWorkflow | None:
    """One project's review workflow, resumed from revision 0 plus J22's revisions.

    Returns None when the PROJECT does not exist — the reconstruction seam's own
    convention. Refuses (`ResumptionRefused`, see `RESUMPTION_REFUSALS`) when the project
    exists but its persisted review chain cannot be replayed.

    An EMPTY history is not a refusal: the project simply has no recorded revision, the
    head is 0, and the revision-0 reconstruction is returned unchanged.

    A history of exactly (0,) is not an empty history. It is a project whose review was
    opened — the baseline row `POST /open` wrote — and whose chain has not advanced since;
    its head is 0 too, and its revision-0 row is reported in `revisions` while being
    deliberately NOT replayed, because revision 0 is the reconstruction itself. The two
    states are told apart by the persistence layer's own answer (`latest_recorded_revision`
    answering None), never inferred from the resulting numbers.

    `history` is the persisted chain, and `repository` the project store the
    reconstruction reads through. Both are injectable so that this seam can be exercised
    without a database; neither changes what is read in production, where `history` is
    read from the persistence layer and `repository` defaults to the production store.

    `document_id` (Milestone J61) is passed to the reconstruction unchanged and is `None`
    by default, so every existing caller resumes exactly the workflow it resumed before.
    This module neither chooses a document nor decides what one means: it is the
    reconstruction's own parameter, carried to it and not interpreted here.

    `review_instance_id` (Stage 7W) is which REVIEW INSTANCE's persisted chain this resume
    replays, and it is a different question from `document_id`: that one says which document
    to RECONSTRUCT from, this one says which recorded chain to REPLAY. A caller that names an
    instance names both — the reconstruction is of the same document, and the chain is that
    document's own — and `_read_history` is narrowed to it. It is `None` by default, which is
    the project-scoped chain every existing caller reads.

    `review_instance_id` is NOT resolved here and never chosen: this module does not read the
    instance registry, and a caller that has no instance to name passes none rather than
    having one picked for it.

    `request_bolt_callout_package_ids` (M5A) names the connections whose OPTIONAL
    `PROVIDE_BOLT_CALLOUT` task this request explicitly wants in the contract. It is unioned
    with the ids recovered from the recorded task history (`bolt_callout_requested_package_ids`),
    so a call-out recorded in an earlier revision stays replayable without the caller
    repeating the flag. It is never inferred from an AI `bolts[]` observation.
    """
    from app.production_review.project_workflow_reconstruction import (
        reconstruct_project_workflow,
    )

    requested_bolt_ids = tuple(request_bolt_callout_package_ids)
    requested_placement_ids = tuple(request_component_placement_package_ids)
    caller_references = dict(component_placement_assembly_references or {})
    if component_placement_assembly_reference is not None:
        for package_id in requested_placement_ids:
            caller_references.setdefault(
                package_id, component_placement_assembly_reference)
    if requested_placement_ids and any(
            package_id not in caller_references
            for package_id in requested_placement_ids):
        raise ResumptionRefused(
            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
            "a component-placement task was requested without the reviewer's assembly "
            "reference; a placement is never recorded against an inferred assembly")
    reconstruction = reconstruct_project_workflow(
        project_id, section_matcher=section_matcher, repository=repository,
        document_id=document_id,
        request_bolt_callout_package_ids=requested_bolt_ids,
        request_component_placement_package_ids=requested_placement_ids,
        component_placement_assembly_references=caller_references,
    )
    if reconstruction is None:
        return None

    snapshots = (
        tuple(history)
        if history is not None
        else _read_history(project_id, review_instance_id=review_instance_id)
    )

    # M60 — RECOVER THE DURABLE ATTACHMENT-PLACEMENT REQUIREMENT. The requirement lives in
    # the recorded task list, not in this process's caller flag. When the history establishes
    # one, the workflow is reconstructed AGAIN with those package ids, so the initial
    # exception contract contains the placement task and the replay can apply the recorded
    # placement (or leave it OPEN and blocked). A package the reconstruction does not have is
    # refused by the reconstruction, never dropped.
    required_ids = attachment_placement_required_package_ids(snapshots)
    # M5A — a recorded bolt-call-out task is re-emitted for the same reason: the recorded
    # answer is replayed against its positional task id. The caller's explicit request for
    # THIS resolve is unioned with what the history already recorded.
    recorded_bolt_ids = bolt_callout_requested_package_ids(snapshots)
    effective_bolt_ids = tuple(sorted(set(requested_bolt_ids) | set(recorded_bolt_ids)))
    # M8B — a recorded component-placement task is re-emitted for the same reason: its
    # recorded answer is replayed against the task's positional id.
    recorded_placement_ids, recorded_assemblies = _component_placement_history(snapshots)
    effective_placement_ids = tuple(
        sorted(set(requested_placement_ids) | set(recorded_placement_ids)))
    # M8D — the assembly reference is recovered from the RECORDED answer, per package. A
    # later request never has to resupply it, and a conflicting caller value is refused.
    effective_references = dict(recorded_assemblies)
    missing_references = sorted(
        package_id for package_id in effective_placement_ids
        if package_id not in effective_references
        and package_id not in caller_references)
    if missing_references:
        raise ResumptionRefused(
            RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
            "recorded component-placement tasks have no structured assembly reference "
            f"({missing_references}); the task is not re-emitted from prose or a default")
    for package_id, reference in caller_references.items():
        existing = effective_references.get(package_id)
        if existing is not None and existing != reference:
            raise ResumptionRefused(
                RESUMPTION_COMPONENT_PLACEMENT_CONTRADICTORY,
                f"package {package_id!r} records placements for assembly {existing!r}, but "
                f"this request names {reference!r}; a recorded placement is never moved to "
                "another assembly")
        effective_references[package_id] = reference
    if required_ids or effective_bolt_ids != requested_bolt_ids \
            or effective_placement_ids != requested_placement_ids:
        reconstruction = reconstruct_project_workflow(
            project_id, section_matcher=section_matcher, repository=repository,
            document_id=document_id,
            attachment_placement_required_package_ids=required_ids,
            request_bolt_callout_package_ids=effective_bolt_ids,
            request_component_placement_package_ids=effective_placement_ids,
            component_placement_assembly_references=effective_references,
        )
        if reconstruction is None:
            raise ResumptionRefused(
                RESUMPTION_PACKAGE_UNKNOWN,
                "the recorded review task history names packages but the project "
                "reconstruction is no longer available; nothing is downgraded to "
                "optional",
            )

    # K0 — the RECORDED chain and the REPLAYED chain are not the same chain, and revision 0
    # is the whole of the difference. Revision 0 is a real recorded row (`POST /open` writes
    # the baseline, and a resolution extends a chain that begins there), so it belongs in
    # the chain this call reports; it is never replayed, because revision 0 IS the
    # reconstruction this call has just produced — which is why `validate_history` requires
    # a chain contiguous from 1 and `replay_revision` requires
    # `snapshot.review_revision == workflow.revision + 1`. Splitting the two here is what
    # stops a chain of exactly (0,) from being reported as no chain at all.
    #
    # Exactly the integer revision 0 is held back, and nothing else. NOT `>= 1`: that would
    # filter a negative revision out of sight instead of handing it to the rule that owns
    # that vocabulary. And not `!= 0` either, which would swallow `False` — `False == 0` in
    # Python, and a bool is not a revision here or anywhere (`_real_int`). Everything held
    # back is held back because it IS revision 0; everything else reaches `validate_history`.
    replayed_snapshots = tuple(
        snapshot for snapshot in snapshots
        if not (_real_int(snapshot.review_revision) and snapshot.review_revision == 0)
    )
    ordered = validate_history([snapshot.review_revision for snapshot in replayed_snapshots])
    plan = {snapshot.review_revision: snapshot for snapshot in replayed_snapshots}
    recorded_revisions = (
        (0,) + ordered
        if any(_real_int(snapshot.review_revision) and snapshot.review_revision == 0
               for snapshot in snapshots)
        else ordered
    )
    head = _head_revision(snapshots)
    check_expected_revision(expected_revision, head_revision=head)

    workflow = reconstruction.workflow
    agreements: list[AgreementReport] = []
    for revision in ordered:
        snapshot = plan[revision]
        workflow = replay_revision(workflow, snapshot=snapshot)
        agreements.extend(agreement_reports(workflow, snapshot))

    return ResumedProjectWorkflow(
        project_id=project_id,
        workflow=workflow,
        head_revision=head,
        # Revision 0 first when it is recorded, then the replayed chain. Written as the
        # recorded chain rather than by re-sorting, so revision 0 is named exactly once by
        # construction and a chain without it reports exactly what it reported before K0.
        revisions=recorded_revisions,
        agreements=tuple(agreements),
        # The reconstruction's own provenance, carried through verbatim. It is read from
        # the reconstruction this call already performed, never re-queried: a second read
        # could only disagree with the one the workflow was built from.
        capture_run_ids=tuple(reconstruction.capture_run_ids),
        # The same reconstruction's own source-evidence disagreements, carried verbatim so the
        # resolution route re-applies them when it resolves the NEXT revision. The readings behind
        # revision 0 ARE the evidence; none of them is re-read here.
        source_disagreements_by_package_id=dict(
            reconstruction.source_disagreements_by_package_id),
    )
