"""
Milestone 7AJ — PROJECT WORKFLOW & INCREMENTAL EXCEPTION PROOF.

The workflow layer that sits ABOVE the existing connection-level chain
and maintains the truthful project/job state a SteelSpec dashboard
would show. It decides NOTHING and reruns only what changed:

    7Y  intake (real extraction, never modified)
        -> 7AB evaluate_project_for_automation()      [no member context]
        -> 7AC build_exception_resolution_package()   [member context gives
                                                       authoritative choices]
        ->     human resolutions recorded ONE TASK AT A TIME through
               apply_human_resolution() — the existing contract
        -> 7AD rerun_connection_after_resolutions()   [the connection-level
                                                       rerun: ONLY the
                                                       resolved connection]
        ->     the genuine 7AA pipeline object is re-obtained from the
               7AD-rebuilt package with the SAME member context (7AD's
               decision stays the authority; the two MUST agree)
        -> 7AE evaluate_project_fabrication_output_gate() over the
               composite of every connection's CURRENT pipeline — so the
               project-level decision stays truthful (a mixed project is
               never globally AUTO)
        -> 7AF the genuine per-connection dispatch entry, fed the
               composite gate's genuine per-connection outcome for the
               connection that changed — nothing else is re-dispatched
        -> 7AG the genuine per-connection verification entry, fed the
               dispatch manifest and the genuine reviewed assembly

WHY THE PROJECT-LEVEL DISPATCH/VERIFICATION LOOPS ARE NOT USED: the
dispatch module documents that dispatching a connection again writes
the same path and REPLACES the earlier file. Incremental processing
requires generating only the newly eligible connection, so this module
executes the per-connection entries (which the project-level loops
themselves call) for the changed connection alone. Unaffected
connections keep their stored records — never regenerated, never
re-verified, never rebuilt.

THE REVISION MODEL: every workflow state carries a monotonically
increasing integer revision (never a timestamp). Starting a project is
revision 0; each processed resolution advances it by one. The revision
proves what changed: only the resolved connection's
`last_processed_revision` moves; every other connection keeps its
previous state object untouched. Optimistic concurrency: a caller that
holds an older revision (`expected_revision`) is REFUSED — a stale
human decision is never applied to a newer project state.

HARD RULES:

  - THE ENGINEERING TRUTH STAYS DOWNSTREAM. This module calls only the
    existing public entries (7AB/7AC/7AD/7AA/7AE/7AF/7AG) and stores
    their genuine frozen results. M50 adds ONE explicit exception: a
    reviewed WELDED connection runs M49's dedicated welded dispatcher
    instead of 7AF/7AG, and that genuine outcome is re-expressed in the
    existing manifest types — never fabricated. The generic
    7AA_CONNECTION_TYPE gate is never weakened and the connection's 7Z
    decision stays REVIEW. It never calls 7Z, never invents a decision
    vocabulary, and has no parameter by which a caller can inject a
    decision, a validation verdict, an output status or a verification
    result.
  - ONE CONNECTION AT A TIME, EACH AT MOST ONCE. A resolve addresses
    exactly one package; resolutions for any other package (or any
    other project) are REFUSED loudly; a connection already processed
    is REFUSED loudly — no duplicate production, no downgrade, no
    silent re-processing.
  - FAILURES ARE ATOMIC AND HONEST. Validation errors (stale revision,
    unknown package, foreign resolutions, payload shape) raise BEFORE
    anything runs: no state change, no files, no revision advance.
    Generation and verification failures flow through the genuine 7AF/
    7AG result semantics and are recorded as what they are — never as
    success, never hidden, and never repaired.
  - UNRESOLVED CONNECTIONS STAY EXACTLY AS THEY WERE. Their visible
    state objects are carried through untouched (same instance), their
    records are never replaced, and nothing downstream ever sees a
    rebuilt version of them.
  - DETERMINISTIC, READ-ONLY, FROZEN. Every state is an immutable
    frozen dataclass of plain recorded data; inputs are never mutated;
    two runs of the same inputs produce equal projections. No network,
    no AI model, no database, no environment variables, no UI.
"""

import datetime
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.cad_engine.automation_gate import (
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_CONFIRM,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    PIPELINE_STAGE_CONNECTION_TYPE,
    AutomationPipelineResult,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.drawing_dispatch import (
    DrawingDispatchResult,
    dispatch_fabrication_drawing,
)
from app.cad_engine.drawing_output_verification import (
    VERIFICATION_STATUS_VERIFIED,
    ArtifactVerificationResult,
    verify_drawing_artifact,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.hole_feature_binding import HoleFeatureBindingRefused
from app.cad_engine.bolt_specification import BoltCalloutBindingRefused
from app.cad_engine.plate_outline import PlateOutlineBindingRefused
from app.cad_engine.exception_resolution import (
    ANSWER_WELDED_JOINT_VALUE,
    ExceptionResolutionPackage,
    HumanResolution,
    TASK_PROVIDE_MEMBER_HOLES,
    apply_human_resolution,
    build_exception_resolution_package,
)
from app.cad_engine.member_hole_group import (
    PROVENANCE_HUMAN_SUPPLEMENTED,
    MemberHoleGroup,
    MemberHoleValidationError,
    member_hole_group_from_answer,
)
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.fabrication_output_gate import (
    FabricationOutputGateResult,
    evaluate_project_fabrication_output_gate,
)
from app.cad_engine.project_automation import (
    ProjectAutomationResult,
    evaluate_project_for_automation,
)
from app.cad_engine.project_connection_review import (
    ProjectConnectionReviewCollection,
    extraction_address,
    require_submission_identities,
)
from app.cad_engine.multi_member_connection import ReviewedMultiMemberConnectionAssembly
from app.cad_engine.reviewed_connection_assembly import ReviewedTwoMemberConnectionAssembly
from app.cad_engine.project_extraction_intake import ProjectExtractionIntake
from app.cad_engine.resolution_rerun import (
    ConnectionRerunOutcome,
    rerun_connection_after_resolutions,
)
from app.cad_engine.production_welded_dispatch import (
    ProductionWeldedDispatch,
    dispatch_supported_welded_connection,
)
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
    ReviewedConnectionSpecification,
)
from app.cad_engine.source_issue import SourceIssueIdentity
from app.cad_engine.weld_requirements import WeldRequirement
from app.drawing_generator.material_list import (
    SourceMaterialList,
    source_material_list_binding_reasons,
    validate_source_material_list,
)

__all__ = [
    "PROJECT_WORKFLOW_SCOPE_STATEMENT",
    "ProjectWorkflowError", "StaleProjectWorkflowError",
    "UnknownProjectPackageError", "CrossProjectResolutionError",
    "ConnectionAlreadyProcessedError", "WorkflowStageFailureError",
    "ProjectConnectionState", "ProjectConnectionRecord", "ProjectWorkflowState",
    "start_project_workflow", "resolve_project_connection", "refresh_project_workflow",
]

PROJECT_WORKFLOW_SCOPE_STATEMENT = (
    "This state is SteelSpec's project view: where each connection stands, what changed, what was "
    "generated, and what still needs human attention. It decides nothing — every decision, output "
    "and verification recorded here came from the existing automation, output-gate, dispatch and "
    "verification stages. Human review is exception clearing, not manual redrawing."
)


class ProjectWorkflowError(ValueError):
    """Workflow-orchestration error: raised before any processing or file output, so the
    prior immutable state stays exactly as it was."""


class StaleProjectWorkflowError(ProjectWorkflowError):
    """The caller holds an older revision than the workflow's current one."""


class UnknownProjectPackageError(ProjectWorkflowError):
    """The package id is not a connection of this project."""


class CrossProjectResolutionError(ProjectWorkflowError):
    """A resolution addresses tasks of another connection or another project."""


class ConnectionAlreadyProcessedError(ProjectWorkflowError):
    """The connection was already resolved/processed; a connection is processed at most once."""


class WorkflowStageFailureError(ProjectWorkflowError):
    """Two genuine stage results disagree; the workflow never proceeds on contradictory evidence."""


@dataclass(frozen=True)
class ProjectConnectionState:
    """
    The visible projection of one connection: the latest genuine
    decision (the initial 7AB/7Z decision, or the 7AD rerun's decision
    once processed), its output and verification statuses (None until
    the connection was actually dispatched/verified), the artifacts it
    produced, its latest blocker/warning codes, and the workflow
    revision at which it was processed (None = never processed — its
    state object has been carried through untouched since revision 0).
    """
    package_id: str
    connection_id: str | None
    decision: str
    output_status: str | None
    verification_status: str | None
    generated_files: tuple[str, ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    last_processed_revision: int | None


@dataclass(frozen=True)
class ProjectConnectionRecord:
    """
    The preserved genuine stage evidence behind one connection's
    projection: the current 7AA pipeline object (the initial one, or
    the one re-obtained from the 7AD-rebuilt package after a resolve),
    the 7AD rerun outcome, and — once the connection was processed —
    the 7AE gate result the dispatch consumed, the 7AF dispatch
    manifest and the 7AG verification manifest. Unaffected connections
    keep the SAME record objects across revisions: these are evidence,
    never recomputed. Excluded from state equality so the visible
    projection compares cleanly (records contain artifact paths).
    """
    pipeline: AutomationPipelineResult | None
    rerun_outcome: ConnectionRerunOutcome | None
    gate_result: FabricationOutputGateResult | None
    dispatch_result: DrawingDispatchResult | None
    verification_result: ArtifactVerificationResult | None
    #: M50 — present only for a WELDED connection that reached the dedicated welded path.
    #: It carries M49's genuine outcome (or its exact refusal); it is never a 7AF/7AG
    #: fabrication-output record and never changes the connection's 7Z decision.
    welded_dispatch: ProductionWeldedDispatch | None = None
    #: The versioned production-stage record this item persisted at its producing
    #: revision (inside `evidence.production_stages`). A replayed connection carries it
    #: verbatim; a live connection is `None` because its stage objects are in memory.
    recorded_stage_evidence: dict | None = None
    #: The 7AK contract rebuilt from the recorded item, when the replay has it. 7AQ uses
    #: this instead of re-deriving provenance from the pre-review reconstruction.
    recorded_contract: object | None = None


@dataclass(frozen=True)
class ProjectWorkflowState:
    """
    The immutable project workflow state at one revision. The counts
    are computed from `connections` (never asserted);
    `project_decision` is the composite fabrication-output gate's own
    package decision over every connection's CURRENT pipeline — the
    existing project semantics, never a new vocabulary;
    `generated_files` is the ordered union of the per-connection
    artifacts; `blocked_count` is the number of connections currently
    blocked from automatic fabrication output (REVIEW + CONFIRM).
    """
    project_id: str | None
    revision: int
    connections: tuple[ProjectConnectionState, ...]
    project_decision: str
    generated_files: tuple[str, ...]
    review_count: int
    confirm_count: int
    auto_count: int
    verified_count: int
    blocked_count: int
    summary: str
    connection_records: tuple[ProjectConnectionRecord, ...] = field(
        default=(), repr=False, compare=False,
    )
    _collection: ProjectConnectionReviewCollection | None = field(
        default=None, repr=False, compare=False,
    )
    _initial: ProjectAutomationResult | None = field(default=None, repr=False, compare=False)
    _exception_package: ExceptionResolutionPackage | None = field(
        default=None, repr=False, compare=False,
    )
    _member_rows: Mapping[str, Mapping[str, object]] | None = field(
        default=None, repr=False, compare=False,
    )
    _member_placements: Mapping[str, object] | None = field(default=None, repr=False, compare=False)
    _section_matcher: object = field(default=None, repr=False, compare=False)
    #: J63J3 — the authoritative reader for the plate-joint decision store, and the review revision
    #: its decisions must have been recorded against. Supplied by whoever starts the workflow; a
    #: plate-joint connection cannot reach geometry without it, and this chain never invents one.
    _plate_joint_reader: object = field(default=None, repr=False, compare=False)
   
    _intake: ProjectExtractionIntake | None = field(default=None, repr=False, compare=False)

    @property
    def collection(self) -> ProjectConnectionReviewCollection | None:
        """The existing 7X review collection this workflow runs on. Read-only access for
        presentation layers (7AK); the stored field itself stays private."""
        return self._collection

    @property
    def intake(self) -> ProjectExtractionIntake | None:
        """The 7Y intake this workflow was started from. Read-only access for coverage
        layers (7AX); the stored field itself stays private."""
        return self._intake

    @property
    def exception_package(self) -> ExceptionResolutionPackage | None:
        """The current exception-resolution contract, updated as human resolutions are
        recorded. Read-only access for presentation layers (7AK); the stored field itself
        stays private."""
        return self._exception_package


# --------------------------------------------------------------------------------------
# Projection helpers — pure functions over the recorded data, never new evidence.
# --------------------------------------------------------------------------------------
def _counts(connections: Sequence[ProjectConnectionState]) -> tuple[int, int, int, int]:
    review = sum(1 for c in connections if c.decision == AUTOMATION_DECISION_REVIEW)
    confirm = sum(1 for c in connections if c.decision == AUTOMATION_DECISION_CONFIRM)
    auto = sum(1 for c in connections if c.decision == AUTOMATION_DECISION_AUTO)
    verified = sum(1 for c in connections if c.verification_status == VERIFICATION_STATUS_VERIFIED)
    return review, confirm, auto, verified


def _summary_lines(
    project_id: str | None,
    revision: int,
    connections: Sequence[ProjectConnectionState],
    project_decision: str,
) -> list[str]:
    review, confirm, auto, verified = _counts(connections)
    blocked = review + confirm
    files = [path for c in connections for path in c.generated_files]
    lines = [
        f"revision = {revision}",
        f"project = {project_id or 'unknown'}; project decision = {project_decision}",
        f"AUTO = {auto}; CONFIRM = {confirm}; REVIEW = {review}; "
        f"VERIFIED = {verified}; blocked = {blocked}",
        f"generated files = {len(files)}",
    ]
    for connection in connections:
        parts = [f"decision={connection.decision}"]
        if connection.output_status is not None:
            parts.append(f"output={connection.output_status}")
        if connection.verification_status is not None:
            parts.append(f"verification={connection.verification_status}")
        if connection.generated_files:
            parts.append("files=" + ", ".join(Path(path).name for path in connection.generated_files))
        if connection.last_processed_revision is not None:
            parts.append(f"last_processed_revision={connection.last_processed_revision}")
        if connection.blockers:
            parts.append("blockers=" + ", ".join(connection.blockers))
        lines.append(f"{connection.package_id}: " + "; ".join(parts))
    lines.append(PROJECT_WORKFLOW_SCOPE_STATEMENT)
    return lines


def _initial_connection_state(candidate, outcome) -> ProjectConnectionState:
    """One connection's untouched revision-0 projection, straight from the genuine 7AB outcome."""
    return ProjectConnectionState(
        package_id=candidate.review_package_id,
        connection_id=candidate.package.supplement.connection_id,
        decision=outcome.decision,
        output_status=None,
        verification_status=None,
        generated_files=(),
        blockers=tuple(finding.code for finding in outcome.blockers),
        warnings=tuple(finding.code for finding in outcome.warnings),
        last_processed_revision=None,
    )


def _processed_connection_state(
    package_id: str,
    rerun_outcome: ConnectionRerunOutcome,
    dispatch_result: DrawingDispatchResult,
    verification_result: ArtifactVerificationResult,
    revision: int,
) -> ProjectConnectionState:
    """One connection's projection after it was genuinely processed at `revision`."""
    return ProjectConnectionState(
        package_id=package_id,
        connection_id=dispatch_result.connection_id,
        decision=rerun_outcome.decision,
        output_status=dispatch_result.output_status,
        verification_status=verification_result.verification_status,
        generated_files=tuple(str(path) for path in dispatch_result.generated_files),
        blockers=tuple(finding.code for finding in rerun_outcome.blockers),
        warnings=tuple(finding.code for finding in rerun_outcome.warnings),
        last_processed_revision=revision,
    )


def _composite_gate(initial, pipeline_by_package_id, recorded_gates_by_package_id=None):
    """The genuine project-level fabrication-output gate over every connection's CURRENT
    pipeline — the existing project semantics, one-to-one by package id (the gate enforces
    the alignment itself). A connection reconstructed from recorded production-stage
    evidence supplies its RECORDED gate result instead of re-running 7AE over a missing
    pipeline; the recorded decision is the genuine prior outcome. Read-only; nothing is
    dispatched."""
    return evaluate_project_fabrication_output_gate(
        initial, pipeline_by_package_id,
        recorded_gates_by_package_id=recorded_gates_by_package_id,
    )


def _drawing_material(specification: ReviewedConnectionSpecification | None) -> str | None:
    """
    The material value a drawing may carry, from the reviewed engineering specification:
    present AND owned by a human decision (HUMAN_REVIEWED or HUMAN_SUPPLEMENTED). A missing
    material, or one still labelled AI_EXTRACTED (no human decision behind it), forwards
    nothing — the existing generator then renders MATERIAL NOT SPECIFIED. The value is the
    specification's own verbatim string, never re-derived, converted or dressed up.
    """
    if specification is None or specification.material is None:
        return None
    if specification.provenance.get("material") not in (
        PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED,
    ):
        return None
    return specification.material


def _artifact_presence_notes(connections: Sequence[ProjectConnectionState]) -> list[str]:
    """Cheap existence checks on the RECORDED artifacts (no parsing, no hashing — that is
    verification's job). A missing or replaced artifact is reported, never repaired."""
    notes = []
    for connection in connections:
        for path_str in connection.generated_files:
            path = Path(path_str)
            if not path.exists():
                notes.append(f"{connection.package_id}: recorded artifact {path} is missing")
            elif not path.is_file():
                notes.append(f"{connection.package_id}: recorded artifact {path} is not a regular file")
    return notes


# --------------------------------------------------------------------------------------
# The three workflow operations.
# --------------------------------------------------------------------------------------
def start_project_workflow(
    collection,
    *,
    intake,
    member_rows,
    member_placements,
    section_matcher,
    request_material_specification: bool = False,
    request_member_hole_marks: Sequence[str] = (),
    request_bolt_callout_package_ids: Sequence[str] = (),
    request_component_placement_package_ids: Sequence[str] = (),
    component_placement_assembly_reference: str | None = None,
    component_placement_assembly_references: Mapping[str, str] | None = None,
    plate_joint_reader=None,
    source_disagreements_by_package_id=None,
) -> ProjectWorkflowState:
    """
    Starts the project workflow at revision 0 from an existing 7X
    review collection and its 7Y intake. Runs the genuine 7AB
    evaluation WITHOUT member context (raw candidates can never become
    AUTO), builds the genuine 7AC exception contract WITH the member
    context (its only source of authoritative member choices), and
    re-obtains — once, for storage — the genuine 7AA pipeline objects
    7AB consumed internally but does not expose (same inputs, so each
    is deterministically equal to the evaluation 7AB just performed;
    a disagreement is a loud internal failure). The initial project
    decision is the composite fabrication-output gate's own package
    decision over those pipelines. Nothing is resolved, dispatched,
    generated or verified here.

    `request_member_hole_marks` is the explicit caller scope for the separate
    member-face hole review: one PROVIDE_MEMBER_HOLES task per named EA member. It
    does not change any connection field or gate outcome.

    `request_material_specification` (default False) forwards 7AC's
    explicit reviewer-facing request: when true, non-AUTO candidates
    whose review report shows no material value receive one
    PROVIDE_MATERIAL_SPECIFICATION task. The workflow itself never
    decides material — it only carries the caller's review scope.

    `request_bolt_callout_package_ids` (M5A) forwards 7AC's explicit
    request for the optional PROVIDE_BOLT_CALLOUT task on the named
    connections. It never changes a decision or a blocker and is never
    inferred from the AI `bolts[]` observation.
    """
    if not isinstance(collection, ProjectConnectionReviewCollection):
        raise TypeError(
            f"collection must be a ProjectConnectionReviewCollection (got "
            f"{type(collection).__name__}); the workflow consumes the existing 7X review queue."
        )
    require_submission_identities(collection)
    if not isinstance(intake, ProjectExtractionIntake):
        raise TypeError(
            f"intake must be a ProjectExtractionIntake (got {type(intake).__name__}); the "
            "workflow consumes the existing 7Y intake."
        )
    if not isinstance(member_rows, Mapping) or not isinstance(member_placements, Mapping):
        raise TypeError("member_rows and member_placements must be mappings.")
    if not isinstance(request_material_specification, bool):
        raise TypeError(
            f"request_material_specification must be a bool (got "
            f"{type(request_material_specification).__name__})."
        )

    # SOURCE-EVIDENCE disagreements, keyed by review_package_id — EVIDENCE, not a decision, and
    # plain data supplied by the caller that holds the reconstruction's pages (this module's own
    # path has none, and it imports no validation layer). The SAME mapping reaches 7AB below
    # (site A) and the paired 7AA re-obtain (site B), so the two decide on identical inputs and
    # the equivalence check below cannot fire because of this input. A key that names no candidate
    # is refused by 7AB — a disagreement never lands on a connection it was not stated for.
    disagreement_items = source_disagreements_by_package_id or {}

    initial = evaluate_project_for_automation(
        collection, intake=intake, source_disagreements_by_package_id=disagreement_items,
    )

    records: list[ProjectConnectionRecord] = []
    initial_pipelines: list[AutomationPipelineResult] = []
    for candidate, outcome in zip(collection.candidates, initial.connection_results):
        pipeline = evaluate_reviewed_connection_for_automation(
            candidate.package,
            source_disagreements=disagreement_items.get(candidate.review_package_id, ()),
        )
        if pipeline.automation_gate_result.decision != outcome.decision:
            raise WorkflowStageFailureError(
                f"for {candidate.review_package_id}, the stored 7AA pipeline decided "
                f"{pipeline.automation_gate_result.decision!r} while 7AB's outcome decided "
                f"{outcome.decision!r}; the workflow never proceeds on disagreeing stage results."
            )
        initial_pipelines.append(pipeline)
        records.append(ProjectConnectionRecord(
            pipeline=pipeline, rerun_outcome=None, gate_result=None,
            dispatch_result=None, verification_result=None,
        ))

    exception_package = build_exception_resolution_package(
        initial, collection, member_rows=member_rows,
        request_material_specification=request_material_specification,
        request_member_hole_marks=request_member_hole_marks,
        request_bolt_callout_package_ids=request_bolt_callout_package_ids,
        request_component_placement_package_ids=(
            request_component_placement_package_ids),
        component_placement_assembly_reference=component_placement_assembly_reference,
        component_placement_assembly_references=(
            component_placement_assembly_references),
    )

    pipelines_by_id = {
        candidate.review_package_id: pipeline
        for candidate, pipeline in zip(collection.candidates, initial_pipelines)
    }
    project_gate = _composite_gate(initial, pipelines_by_id)

    connections = tuple(
        _initial_connection_state(candidate, outcome)
        for candidate, outcome in zip(collection.candidates, initial.connection_results)
    )
    return _assemble_state(
        initial.project_id, 0, connections, tuple(records),
        project_gate.package_decision, collection, initial, exception_package,
        member_rows, member_placements, section_matcher,
        plate_joint_reader,
        extra_lines=(), intake=intake,
    )


def _reviewed_member_hole_groups_for_rerun(
    resolutions, direct_groups, member_rows, section_matcher, connected_members,
):
    """Construct/bind MemberHoleGroups BEFORE the connection rerun.

    The groups are overlaid onto the member rows so `generate_geometry()` cuts the
    member's own local solid once, before placement/assembly. The dispatch later uses
    that same cut solid. No group is inferred; answers are complete-validated by the
    task contract and bound to the actual member row here.
    """
    groups: dict[str, MemberHoleGroup] = {}
    for mark, group in dict(direct_groups or {}).items():
        if not isinstance(group, MemberHoleGroup):
            raise WorkflowStageFailureError(
                f"direct reviewed member-hole group for {mark!r} must be a MemberHoleGroup "
                f"(got {type(group).__name__})")
        if mark != group.member_mark:
            raise WorkflowStageFailureError(
                f"direct reviewed member-hole group key {mark!r} does not match the "
                f"group's member_mark {group.member_mark!r}")
        groups[mark] = group
    for resolution in resolutions:
        if resolution.task_type != TASK_PROVIDE_MEMBER_HOLES:
            continue
        if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
            raise WorkflowStageFailureError(
                f"{TASK_PROVIDE_MEMBER_HOLES} for task {resolution.task_id!r} carries no "
                "reviewer source evidence; a reviewed member-hole group is never recorded "
                "unsupported.")
        try:
            group = member_hole_group_from_answer(
                resolution.answer,
                provenance=PROVENANCE_HUMAN_SUPPLEMENTED,
            )
        except MemberHoleValidationError as error:
            raise WorkflowStageFailureError(
                f"the reviewed member-hole answer for task {resolution.task_id!r} is not "
                f"complete: {error}") from error
        if group.member_mark in groups:
            raise WorkflowStageFailureError(
                f"more than one reviewed member-hole group names member "
                f"{group.member_mark!r}; no winner is chosen")
        groups[group.member_mark] = group

    rows = member_rows or {}
    for mark, group in groups.items():
        if mark not in connected_members:
            raise WorkflowStageFailureError(
                f"reviewed member-hole group names {mark!r}, which is not a member of "
                "this connection")
        row = rows.get(mark)
        if not isinstance(row, Mapping):
            raise WorkflowStageFailureError(
                f"reviewed member-hole group names {mark!r}, but no validated member row "
                "is available")
        base_row = dict(row)
        base_row.pop("member_hole_group", None)
        try:
            validated = real_member_to_validated_member(base_row, section_matcher)
            group.bind(validated, row.get("quantity"))
        except (GeometryValidationError, MemberHoleValidationError) as error:
            raise WorkflowStageFailureError(
                f"the reviewed member-hole group for {mark!r} does not bind to the "
                f"member row: {error}") from error
        existing = row.get("member_hole_group")
        if existing is not None and existing != group:
            raise WorkflowStageFailureError(
                f"member row {mark!r} already carries a different reviewed member-hole "
                "group; two groups for one member are never combined")
    return groups


def _rerun_with_hole_binding(group, package, *, server_document_sha256, **kwargs):
    """Run the 7AD rerun, reporting a located-hole binding refusal as a STAGE failure.

    The binding guard lives in the rerun itself so every caller is covered. This wrapper only
    gives its refusal the workflow's own failure type, which the production route already maps
    to a caller-claim refusal rather than an unhandled server error. Nothing is applied and no
    artifact exists when it raises.
    """
    try:
        return rerun_connection_after_resolutions(
            group, package,
            source_document_sha256=server_document_sha256, **kwargs)
    except (HoleFeatureBindingRefused, BoltCalloutBindingRefused,
            PlateOutlineBindingRefused) as refused:
        raise WorkflowStageFailureError(str(refused)) from refused


def resolve_project_connection(
    workflow,
    *,
    package_id,
    resolutions,
    output_dir,
    expected_revision=None,
    drawing_entry=None,
    source_disagreements_by_package_id=None,
    assembly_schedule=None,
    single_part_member_mark=None,
    single_part_member_marks=None,
    reviewed_member_hole_groups: Mapping[str, object] | None = None,
    reviewed_weld_requirement: WeldRequirement | None = None,
    source_material_list: SourceMaterialList | None = None,
    source_issue: SourceIssueIdentity | None = None,
    relationship_panel=None,
    envelope_label: str | None = None,
    envelope_note: str | None = None,
    general_notes=(),
    general_notes_source: str | None = None,
    drawing_date=None,
    project_name: str | None = None,
    reviewer: str | None = None,
) -> ProjectWorkflowState:
    """
    Resolves ONE connection: records the human resolutions through the
    existing 7AC contract, re-runs ONLY that connection through the
    existing connection-level rerun (7AD -> 7AA -> 7Z), re-obtains its
    genuine 7AA pipeline object from the rebuilt package (7AD's
    decision stays the authority), evaluates the composite
    fabrication-output gate over every connection's current pipeline,
    dispatches ONLY the changed connection through the existing
    per-connection dispatch entry (the composite gate's genuine
    outcome for it), verifies ONLY its artifact through the existing
    per-connection verification entry with its genuine reviewed
    assembly, and returns the next immutable state (revision + 1).

    Every other connection keeps its previous state object and record
    untouched — nothing is re-run, re-gated, re-dispatched,
    re-verified or rebuilt for it.

    `expected_revision`, when given, is the revision the caller holds;
    if it is not the workflow's current revision the operation is
    REFUSED (a stale human decision is never applied to a newer
    project state). A connection is processed AT MOST ONCE: a second
    resolve attempt is refused — no duplicate drawing, no duplicate
    artifact, no downgrade. `drawing_entry` is the existing dispatch
    test seam, forwarded unchanged (None = the dispatch's own default
    entry).

    `reviewed_member_hole_groups` are OPTIONAL explicit human-review inputs keyed by
    member mark; each is applied ONLY to that member's explicitly requested single-part
    sheet. They are separate from the connection plate/hole group, never change the
    connection geometry, and are validated/bound by the dispatch.

    `reviewed_weld_requirement` is an OPTIONAL explicit human-review input: a
    `WeldRequirement` read from a named source. It is validated and bound to THIS
    package's recorded source drawing/page before the rerun; a mismatch is
    refused. It is never taken from the AI extraction, which stays separate in
    the review contract. The drawing carries it as a source-attributed general
    requirement note and no weld geometry is inferred.

    `source_material_list` is an OPTIONAL source-stated sheet material list (the
    draughtsman's own `SHOP MATERIAL LIST`). It is validated and bound to THIS
    connection's recorded source drawing/page; a list from another sheet is
    refused. It reaches the multi-member drawing entry only, where it is printed
    BESIDE the catalogue comparison and never substituted for it. It does not
    change any gate or decision: the composite 7AE gate has already decided before
    the list is attached.

    `source_issue` (Milestone 15) is an OPTIONAL explicit source issue identity
    (exact document SHA-256, drawing number, revision, issue status/date when
    evidenced). When supplied, its revision and hash reach the title block; a
    conflicting extraction drawing/revision/hash is refused, and a missing
    revision is printed as NOT RECORDED rather than silently becoming A. When
    omitted, an extracted per-page revision is used if present; otherwise the
    legacy generator default is unchanged. The issue contract never asserts
    approval or applicability.

    `general_notes` / `general_notes_source` are the source's own notes, printed
    verbatim with their source. They are opt-in evidence, never an engineering
    decision; a note without a source is refused.

    `drawing_date` is an optional presentation date for the title block. When
    supplied it is forwarded unchanged; when None the existing generator default
    applies. It is not an engineering value and changes no gate or decision.

    `project_name` is the SOURCE-SUPPORTED project display name (e.g. "Selby
    Square"). It is separate from the workflow's `project_id`, which remains the
    internal identifier. It reaches the multi-member title block as its own
    PROJECT NAME cell beside PROJECT ID and SOURCE DRAWING. Supplying it for a
    non-multi-member sheet is refused rather than silently ignored.

    `reviewer` (M50) is the AUTHENTICATED reviewer identity the production route resolved
    from the request's own credential. It is forwarded to the dedicated welded dispatcher
    and recorded in its outcome; it is never inferred from a request body. When it is absent
    the welded path refuses (the review is still recorded), so a caller that never heard of
    this parameter keeps exactly its previous behaviour. The dedicated welded path runs only
    for a WELDED connection whose generic 7AA_CONNECTION_TYPE gate is still the blocker; it
    never routes WELDED to END_PLATE.

    Validation failures raise BEFORE anything runs: no state change,
    no files, no revision advance. A generation or verification
    failure flows through the genuine 7AF/7AG result semantics and is
    recorded as what it is.
    """
    if not isinstance(workflow, ProjectWorkflowState):
        raise TypeError(
            f"workflow must be a ProjectWorkflowState (got {type(workflow).__name__}); a "
            "connection is resolved against the existing project workflow state."
        )
    if not isinstance(package_id, str):
        raise TypeError("package_id must be a str.")
    if not isinstance(resolutions, (list, tuple)) or not all(
            isinstance(resolution, HumanResolution) for resolution in resolutions):
        raise TypeError("resolutions must be a sequence of HumanResolution.")
    if not isinstance(output_dir, (str, Path)):
        raise TypeError("output_dir must be a str or Path.")
    if expected_revision is not None and (
            not isinstance(expected_revision, int) or isinstance(expected_revision, bool)):
        raise TypeError("expected_revision must be an int or None.")
    if drawing_entry is not None and not callable(drawing_entry):
        raise TypeError("drawing_entry must be callable or None.")
    if source_material_list is not None:
        validate_source_material_list(source_material_list)
    notes = tuple(general_notes or ())
    if notes and (not isinstance(general_notes_source, str) or not general_notes_source.strip()):
        raise ValueError(
            "every general note must carry the source it came from; a note with no source is "
            "refused before any drawing is generated.")
    if not notes and general_notes_source is not None:
        raise ValueError(
            "a general-notes source was supplied without any notes to attribute; nothing is "
            "drawn for a source with no note.")
    if drawing_date is not None:
        if not isinstance(drawing_date, datetime.date) or \
                isinstance(drawing_date, datetime.datetime):
            raise TypeError(
                f"drawing_date must be a datetime.date or None (got {drawing_date!r}).")
    if project_name is not None and (
            not isinstance(project_name, str) or not project_name.strip()):
        raise ValueError(
            f"project_name must be a non-empty string or None (got {project_name!r}); a "
            "blank display name is not a project identity.")

    # ------------------------------------------------ optimistic concurrency
    if expected_revision is not None and expected_revision != workflow.revision:
        raise StaleProjectWorkflowError(
            f"the project workflow is at revision {workflow.revision} but the caller holds "
            f"revision {expected_revision}; a stale human decision is never applied to a newer "
            "project state."
        )

    # ------------------------------------------------- unknown package guard
    index = next(
        (i for i, connection in enumerate(workflow.connections)
         if connection.package_id == package_id),
        None,
    )
    if index is None:
        raise UnknownProjectPackageError(
            f"{package_id!r} is not a connection of this project (connections: "
            f"{[c.package_id for c in workflow.connections]}); nothing was processed."
        )

    # ----------------------------------------------------- one-shot semantics
    current = workflow.connections[index]
    if current.last_processed_revision is not None:
        raise ConnectionAlreadyProcessedError(
            f"{package_id} was already processed at revision "
            f"{current.last_processed_revision} (decision now {current.decision!r}, output "
            f"{current.output_status!r}); a connection is resolved at most once — re-resolving "
            "it could never improve a recorded result and must not duplicate production."
        )
    if not resolutions:
        raise ValueError(
            "resolutions must not be empty; a resolve that records no human answers processes "
            "nothing and is refused rather than silently consuming the connection's single "
            "resolution attempt."
        )

    # ------------------------------------- cross-package / cross-project guard
    group = next(
        group for group in workflow._exception_package.connection_tasks
        if group.review_package_id == package_id
    )
    own_task_ids = {task.task_id for task in group.tasks}
    foreign = [resolution.task_id for resolution in resolutions
               if resolution.task_id not in own_task_ids]
    if foreign:
        raise CrossProjectResolutionError(
            f"resolution task id(s) {foreign} do not address a task of {package_id} in this "
            "project; a resolution recorded for one connection (or one project) is never "
            "applied to another."
        )

    # ------------------------------- record the answers through the existing contract
    exception_package = workflow._exception_package
    for resolution in resolutions:
        exception_package = apply_human_resolution(exception_package, resolution)
    group = next(
        group for group in exception_package.connection_tasks
        if group.review_package_id == package_id
    )

    # -------------------------------- the genuine connection-level rerun — ONLY this one
    candidate = next(
        candidate for candidate in workflow._collection.candidates
        if candidate.review_package_id == package_id
    )
    if reviewed_member_hole_groups is not None \
            and not isinstance(reviewed_member_hole_groups, Mapping):
        raise TypeError(
            "reviewed_member_hole_groups must be a mapping of member mark to "
            "MemberHoleGroup or None")
    member_hole_groups = _reviewed_member_hole_groups_for_rerun(
        resolutions,
        reviewed_member_hole_groups,
        workflow._member_rows,
        workflow._section_matcher,
        set(candidate.package.extraction.connected_member_references or ()),
    )
    member_rows_for_rerun = dict(workflow._member_rows or {})
    for mark, member_group in member_hole_groups.items():
        row = dict(member_rows_for_rerun[mark])
        row["member_hole_group"] = member_group
        member_rows_for_rerun[mark] = row
    # SOURCE-EVIDENCE disagreements for THIS package — the same plain data as the start path, and
    # the SAME pairs reach the rerun (site C) and the paired re-obtain (site D), so the two decide
    # on identical inputs and the equivalence check below cannot fire because of this input. The
    # pairs were looked up by the caller against the ORIGINAL package's address; 7AD rebuilds from
    # the SAME extraction object, so that address is preserved — pinned by a test, so a future
    # rebuild that replaced the extraction cannot silently reuse them against a different address.
    source_disagreements = (source_disagreements_by_package_id or {}).get(package_id, ())

    rerun_outcome = _rerun_with_hole_binding(
        group,
        candidate.package,
        server_document_sha256=getattr(workflow.collection, "source_document_sha256", None),
        member_rows=member_rows_for_rerun,
        member_placements=workflow._member_placements,
        section_matcher=workflow._section_matcher,
        plate_joint_reader=workflow._plate_joint_reader,
        source_disagreements=source_disagreements,
        reviewed_weld_requirement=reviewed_weld_requirement,
        # M45 — the SAME reviewed assembly schedule reaches the rerun and the paired re-obtain
        # below, so the membership gate decides identically at both sites and the equivalence
        # check cannot fire because of this input.
        assembly_schedule=assembly_schedule,
    )

    # The SAME fail-closed rule 7AD applies to site C, applied here to site D: a rebuilt package
    # whose address is not the one the pairs were looked up against must not inherit them. Both
    # sites drop them together, so the equivalence check below still cannot fire.
    if extraction_address(rerun_outcome.rebuilt_package.extraction) \
            != extraction_address(candidate.package.extraction):
        source_disagreements = ()

    # ----------------------- re-obtain the genuine 7AA object 7AE/7AF require,
    # ----------------------- from the 7AD-rebuilt package, SAME member context
    pipeline = evaluate_reviewed_connection_for_automation(
        rerun_outcome.rebuilt_package,
        member_rows=member_rows_for_rerun,
        member_placements=workflow._member_placements,
        section_matcher=workflow._section_matcher,
        plate_joint_reader=workflow._plate_joint_reader,
        source_disagreements=source_disagreements,
        assembly_schedule=assembly_schedule,
    )
    if pipeline.automation_gate_result.decision != rerun_outcome.decision:
        raise WorkflowStageFailureError(
            f"the rerun decided {rerun_outcome.decision!r} for {package_id} but the re-obtained "
            f"7Z decision is {pipeline.automation_gate_result.decision!r}; the workflow never "
            "proceeds on disagreeing stage results."
        )

    # ------------------------------------------------- M50 contradiction guard.
    # A complete reviewed welded-joint mapping beside a reviewed type that is NOT WELDED is a
    # contradiction between two human answers. It is refused rather than resolved by choosing
    # one: the END_PLATE path must not run while an explicit welded specification is present,
    # and the welded path must not run for a type the reviewer did not record as WELDED.
    if (
        rerun_outcome.rebuilt_package.supplement.welded_joint is not None
        and pipeline.specification.connection_type != CONNECTION_TYPE_WELDED
    ):
        raise WorkflowStageFailureError(
            "a complete reviewed welded-joint specification is recorded for a connection "
            f"whose reviewed type is {pipeline.specification.connection_type!r}, not "
            f"{CONNECTION_TYPE_WELDED!r}; contradictory reviewed values are never resolved by "
            "choosing one, and no END_PLATE drawing is generated for it."
        )

    # ------------------- the source material list binds to THIS sheet, or is refused
    if source_material_list is not None:
        extraction = rerun_outcome.rebuilt_package.extraction
        binding_reasons = source_material_list_binding_reasons(
            source_material_list,
            source_drawing_id=extraction.source_drawing_id,
            source_page=extraction.source_page,
        )
        if binding_reasons:
            raise WorkflowStageFailureError(
                f"the source material list does not bind to {package_id}: "
                + " ".join(binding_reasons)
                + " A list read from another sheet is never printed on this one."
            )
        if not isinstance(pipeline.reviewed_assembly,
                          (ReviewedTwoMemberConnectionAssembly,
                           ReviewedMultiMemberConnectionAssembly)):
            # NEVER LET THE LIST-PLACEMENT MESSAGE MASK THE PIPELINE'S OWN FAILURE. A member
            # whose section is absent from the reference catalogue (or any other 7A/7O/7AV
            # failure) produces no assembly; reporting only "the list was not printed" hides
            # the actual blocker and the operator action it requires. Preserve the recorded
            # stage/error/message verbatim when one exists.
            failure = pipeline.validation_failure
            if failure is not None:
                raise WorkflowStageFailureError(
                    f"{package_id} produced no reviewed connection sheet: "
                    f"[{failure.stage}] {failure.error_code}: {failure.message} "
                    "The source material list was not printed.")
            raise WorkflowStageFailureError(
                "a source-stated sheet material list is supported on the reviewed connection "
                f"sheet paths only; {package_id} produced "
                f"{type(pipeline.reviewed_assembly).__name__}. The list was not printed "
                "anywhere."
            )

    # ----------------- the genuine composite project gate over CURRENT pipelines
    pipelines_by_id = {
        connection.package_id: (
            pipeline if connection.package_id == package_id else record.pipeline
        )
        for connection, record in zip(workflow.connections, workflow.connection_records)
        # A connection reconstructed from recorded stage evidence has no live pipeline;
        # its recorded gate result is supplied to the composite gate instead.
        if record.pipeline is not None or connection.package_id == package_id
    }
    recorded_gates_by_id = {}
    for connection, record in zip(workflow.connections, workflow.connection_records):
        if connection.package_id == package_id:
            continue
        stage = getattr(record, "recorded_stage_evidence", None)
        if record.pipeline is None and stage is not None:
            decision = stage.get("gate_decision")
            if decision != AUTOMATION_DECISION_AUTO:
                raise WorkflowStageFailureError(
                    f"{connection.package_id} recorded fabrication-output decision "
                    f"{decision!r}, not {AUTOMATION_DECISION_AUTO!r}; the composite job "
                    "cannot proceed")
            recorded_gates_by_id[connection.package_id] = FabricationOutputGateResult(
                decision=decision,
                connection_id=(stage.get("binding") or {}).get("connection_id"),
                blockers=(), reasons=(), warnings=(),
                evidence_summary=("recorded production-stage gate",),
            )
    project_gate = _composite_gate(
        workflow._initial, pipelines_by_id, recorded_gates_by_id or None)
    gate_result = next(
        outcome.gate_result for outcome in project_gate.connection_results
        if outcome.review_package_id == package_id
    )

    # ---------- dispatch ONLY the connection that changed, consuming the composite
    # ---------- gate's genuine per-connection outcome (see the module docstring)
    # Job identity (Milestone 7AR): the workflow's own project id and the rebuilt
    # package's recorded source drawing id are forwarded as presentation-only
    # title-block fields (7AF's documented pdf_kwargs channel) so every drawing
    # names the job it belongs to. Identifiers only — never engineering values,
    # and a missing identifier is omitted, never invented.
    # Material (Milestone 7AT): the reviewed specification's material is forwarded
    # through the same presentation-only channel ONLY when a human decision owns it
    # (HUMAN_REVIEWED / HUMAN_SUPPLEMENTED). A missing material, or one still
    # AI_EXTRACTED, forwards nothing — the existing generator renders MATERIAL NOT
    # SPECIFIED, and the fabricator acceptance layer reports exactly that.
    pdf_kwargs: dict[str, object] = {}
    if workflow.project_id is not None:
        pdf_kwargs["project_id"] = workflow.project_id
    extraction = rerun_outcome.rebuilt_package.extraction
    source_drawing_id = extraction.source_drawing_id
    if source_drawing_id is not None:
        pdf_kwargs["source_drawing_id"] = source_drawing_id

    # MILESTONE 15 — SOURCE ISSUE IDENTITY. The extraction's per-page revision and the
    # collection's exact document hash are used when explicitly present. A source-issue
    # driven resolve uses the issue's exact hash/revision; a conflicting extraction value
    # is refused rather than silently choosing one. A missing revision is preserved as
    # NOT RECORDED, never defaulted to A on this path. Legacy callers with no source issue
    # and no extracted revision keep the generator's established default.
    collection_hash = getattr(
        getattr(workflow, "collection", None), "source_document_sha256", None)
    extraction_revision = getattr(extraction, "source_revision", None)
    if source_issue is not None:
        if not isinstance(source_issue, SourceIssueIdentity):
            raise TypeError(
                "source_issue must be a SourceIssueIdentity or None (got "
                f"{type(source_issue).__name__}).")
        extraction_drawing = getattr(extraction, "drawing_number", None)
        if isinstance(extraction_drawing, str) and extraction_drawing.strip() \
                and extraction_drawing.strip() != source_issue.drawing_number:
            raise WorkflowStageFailureError(
                f"the extraction states drawing {extraction_drawing!r} but the supplied "
                f"source issue is drawing {source_issue.drawing_number!r}; the drawing is "
                "not generated from two drawing identities.")
        if isinstance(extraction_revision, str) and extraction_revision.strip():
            if source_issue.revision is None:
                raise WorkflowStageFailureError(
                    f"the extraction states source revision {extraction_revision!r} but the "
                    "supplied source issue states no revision; the ambiguity is not resolved "
                    "by choosing one.")
            if extraction_revision.strip() != source_issue.revision:
                raise WorkflowStageFailureError(
                    f"the extraction states source revision {extraction_revision!r} but the "
                    f"supplied source issue states {source_issue.revision!r}; the drawing is "
                    "not generated from two revisions.")
        if collection_hash is not None \
                and collection_hash.lower() != source_issue.document_sha256:
            raise WorkflowStageFailureError(
                "the collection's source document hash does not match the supplied source "
                "issue; two documents are never combined into one drawing.")
        if source_material_list is not None \
                and source_material_list.source_document_sha256 \
                != source_issue.document_sha256:
            raise WorkflowStageFailureError(
                "the source material list cites a different source document than the "
                "supplied source issue; the list is not printed from another issue.")
        pdf_kwargs["source_document_sha256"] = source_issue.document_sha256
        pdf_kwargs["revision"] = (
            source_issue.revision if source_issue.revision is not None else "NOT RECORDED")
    else:
        if isinstance(extraction_revision, str) and extraction_revision.strip():
            pdf_kwargs["revision"] = extraction_revision.strip()
        # STAGE 51K5 — the collection's source-document hash is printed whenever the
        # server recorded one, even when the extraction states no revision. The reviewed
        # drawing must carry the source identity it is bound to; a revision is not a
        # prerequisite for stating which document the sheet came from. A missing hash
        # stays missing (nothing is inferred).
        if collection_hash is not None:
            pdf_kwargs["source_document_sha256"] = collection_hash

    # SINGLE-PART SOURCE IDENTITY — a SEPARATE, presentation-only channel for part sheets.
    # It is deliberately not merged into `pdf_kwargs`: the connection generator's signature
    # does not accept these keys. Every field is one the existing chain states (and the
    # drawing number/revision/hash are already checked against the source issue above);
    # missing values are omitted, never defaulted.
    part_source_identity: dict[str, object] = {}
    if source_drawing_id is not None:
        part_source_identity["drawing_id"] = source_drawing_id
    extraction_drawing_number = getattr(extraction, "drawing_number", None)
    if isinstance(extraction_drawing_number, str) \
            and extraction_drawing_number.strip():
        part_source_identity["drawing_number"] = extraction_drawing_number.strip()
    part_revision = pdf_kwargs.get("revision")
    if isinstance(part_revision, str) and part_revision.strip() \
            and part_revision != "NOT RECORDED":
        part_source_identity["revision"] = part_revision.strip()
    extraction_source_page = getattr(extraction, "source_page", None)
    if extraction_source_page is not None:
        part_source_identity["page"] = extraction_source_page
    part_source_hash = pdf_kwargs.get("source_document_sha256")
    if isinstance(part_source_hash, str):
        part_source_identity["document_sha256"] = part_source_hash

    material = _drawing_material(pipeline.specification)
    if material is not None:
        pdf_kwargs["material"] = material
    # ASSEMBLY SCHEDULE (7L-P) — the source-stated schedule for the assembly this sheet draws,
    # supplied by the caller that holds the recorded pages. It has the same standing as
    # `source_disagreements_by_package_id`: EVIDENCE, not a decision, absent by default, and
    # unable to name an outcome — the gate above has already decided, and the drawing builder
    # REFUSES a schedule that is not settled rather than printing one. It reaches ONLY the
    # multi-member entry, because a single-member sheet takes no schedule at all; dispatch picks
    # the entry by assembly type, so passing it to the wrong one would be a TypeError rather
    # than a refusal, and the same test decides both.
    if assembly_schedule is not None and isinstance(
            pipeline.reviewed_assembly, ReviewedMultiMemberConnectionAssembly):
        pdf_kwargs["schedule"] = assembly_schedule
    # SOURCE-STATED SHEET MATERIAL LIST — the draughtsman's own rows, bound above to this
    # sheet's recorded address. It is EVIDENCE, not a decision: the gate above has already
    # decided, and the builder prints the source weights beside the catalogue comparison.
    if source_material_list is not None:
        pdf_kwargs["source_material_list"] = source_material_list
    # SOURCE-REFERENCE RELATIONSHIP PANEL — an optional drawing supplement supplied by the
    # caller that holds the source evidence. It is presentation/source evidence, not model
    # geometry; it reaches ONLY the multi-member entry (the sheet it was designed for).
    if relationship_panel is not None:
        if not isinstance(pipeline.reviewed_assembly, ReviewedMultiMemberConnectionAssembly):
            raise WorkflowStageFailureError(
                "a source-reference relationship panel is supported on the multi-member "
                f"sheet path only; {package_id} produced "
                f"{type(pipeline.reviewed_assembly).__name__}. The panel was not drawn.")
        pdf_kwargs["relationship_panel"] = relationship_panel
    # MILESTONE 13A — presentation-only envelope clarification for the two-member sheet.
    if envelope_label is not None or envelope_note is not None:
        if not isinstance(pipeline.reviewed_assembly, ReviewedTwoMemberConnectionAssembly):
            raise WorkflowStageFailureError(
                "an envelope label/note is supported on the two-member connection sheet "
                f"only; {package_id} produced "
                f"{type(pipeline.reviewed_assembly).__name__}. Nothing was printed.")
        if envelope_label is not None:
            pdf_kwargs["envelope_label"] = envelope_label
        if envelope_note is not None:
            pdf_kwargs["envelope_note"] = envelope_note
    if notes:
        pdf_kwargs["general_notes"] = notes
        pdf_kwargs["general_notes_source"] = general_notes_source
    if drawing_date is not None:
        pdf_kwargs["date"] = drawing_date
    if project_name is not None:
        if not isinstance(pipeline.reviewed_assembly, ReviewedMultiMemberConnectionAssembly):
            raise WorkflowStageFailureError(
                "a source-supported project display name is supported on the multi-member "
                f"sheet path only; {package_id} produced "
                f"{type(pipeline.reviewed_assembly).__name__}. The name was not printed.")
        pdf_kwargs["project_name"] = project_name
    dispatch_kwargs: dict[str, object] = {}
    if drawing_entry is not None:
        dispatch_kwargs["drawing_entry"] = drawing_entry
    if single_part_member_mark is not None:
        dispatch_kwargs["single_part_member_mark"] = single_part_member_mark
    if single_part_member_marks is not None:
        dispatch_kwargs["single_part_member_marks"] = single_part_member_marks
    if member_hole_groups:
        dispatch_kwargs["reviewed_member_hole_groups"] = member_hole_groups
    if part_source_identity:
        dispatch_kwargs["single_part_source_identity"] = part_source_identity
    if pdf_kwargs:
        dispatch_kwargs["pdf_kwargs"] = pdf_kwargs
    dispatch_result = dispatch_fabrication_drawing(
        gate_result, pipeline, output_dir, **dispatch_kwargs,
    )

    # ---------- verify ONLY the artifact just dispatched, against the genuine
    # ---------- reviewed assembly (None means integrity-only checks — 7AG's rule)
    # M66F — the bindings that govern the part expectations in THIS workflow. A part
    # produced under a binding is only current while that binding still governs; the
    # verifier refuses to call it current without this map.
    current_section_bindings = {
        (row.get("member_id") or row.get("id") or mark): row["section_decision_binding"]
        for mark, row in (workflow._member_rows or {}).items()
        if isinstance(row, Mapping)
        and isinstance(row.get("section_decision_binding"), Mapping)
    }
    verification_result = verify_drawing_artifact(
        dispatch_result, assembly=pipeline.reviewed_assembly,
        single_part_expectations=dispatch_result.single_part_expectations,
        current_section_bindings=current_section_bindings,
        # M4 — the reviewed GENERAL weld requirement, when one was recorded. 7AG parses
        # the printed note and compares it; the requirement never locates a weld.
        weld_requirement=getattr(pipeline.specification, "weld_requirement", None),
        # M5A — the reviewed BOLT CALL-OUTS the generator printed, read from the SAME
        # connection the generator saw. Evidence only; never hardware. A pipeline that
        # produced no assembly (an earlier layer failed) has no connection to read, and
        # the verifier then runs its integrity-only checks exactly as it did before.
        bolt_specifications=getattr(
            getattr(pipeline.reviewed_assembly, "connection", None),
            "reviewed_bolt_specifications", ()) or (),
    )

    # ------------------------------------------------------------- M50 — the dedicated
    # ------------------------------------------------------------- supported-WELDED path
    #
    # The generic 7AA_CONNECTION_TYPE gate has ALREADY blocked this connection (that is why
    # the 7AE gate above decided REVIEW and the 7AF dispatch above wrote nothing). For a
    # reviewed WELDED connection, the SAME resolve may now enter M49's dedicated dispatcher.
    # It is a SEPARATE path: the generic gate is neither weakened nor bypassed, and the
    # connection's 7Z decision stays REVIEW. A refusal leaves the blocked generic result in
    # place; a verified build replaces ONLY the dispatch/verification manifests with the
    # genuine welded outcome, re-expressed in the existing types.
    production_welded: ProductionWeldedDispatch | None = None
    if pipeline.specification.connection_type == CONNECTION_TYPE_WELDED:
        production_welded = dispatch_supported_welded_connection(
            rerun_outcome.rebuilt_package,
            package_id=package_id,
            specification=pipeline.specification,
            assembly_schedule=assembly_schedule,
            reviewer=reviewer,
            review_revision=workflow.revision + 1,
            # The reviewer's OWN evidence for the welded answer. It is never invented from
            # the capture: a welded answer with no stated source does not dispatch.
            evidence=next(
                (resolution.evidence for resolution in resolutions
                 if resolution.answer_type == ANSWER_WELDED_JOINT_VALUE),
                None,
            ),
            output_dir=output_dir,
            generic_failure_stage=(
                pipeline.validation_failure.stage
                if pipeline.validation_failure is not None else None
            ),
            # M64 — the SHS/PFC topology builds the ACTUAL section solids, so it needs the
            # same member rows/placements/matcher the END_PLATE path uses. The M48 plate
            # T-joint ignores these; passing them changes nothing for it.
            member_rows=workflow._member_rows,
            member_placements=workflow._member_placements,
            section_matcher=workflow._section_matcher,
        )
        if production_welded.dispatched:
            dispatch_result = production_welded.dispatch_result
            verification_result = production_welded.verification_result

    # ------------------------------------------------- the next immutable state
    new_revision = workflow.revision + 1
    new_connections: list[ProjectConnectionState] = []
    new_records: list[ProjectConnectionRecord] = []
    for connection, record in zip(workflow.connections, workflow.connection_records):
        if connection.package_id == package_id:
            new_connections.append(_processed_connection_state(
                package_id, rerun_outcome, dispatch_result, verification_result, new_revision,
            ))
            new_records.append(ProjectConnectionRecord(
                pipeline=pipeline, rerun_outcome=rerun_outcome, gate_result=gate_result,
                dispatch_result=dispatch_result, verification_result=verification_result,
                # M50 — the dedicated welded outcome/refusal, when this connection took that
                # path. None for every BOLTED / BOLTED_AND_WELDED connection.
                welded_dispatch=production_welded,
            ))
        else:
            new_connections.append(connection)  # the SAME object — never rebuilt
            new_records.append(record)

    return _assemble_state(
        workflow.project_id, new_revision, tuple(new_connections), tuple(new_records),
        project_gate.package_decision, workflow._collection, workflow._initial,
        exception_package, workflow._member_rows, workflow._member_placements,
        workflow._section_matcher, workflow._plate_joint_reader,
        extra_lines=(), intake=workflow._intake,
    )


def refresh_project_workflow(
    workflow,
    *,
    output_dir,
) -> ProjectWorkflowState:
    """
    Re-projects the project view WITHOUT processing anything: the
    composite fabrication-output gate is re-evaluated over the stored
    pipelines (read-only), the counts and summary are recomputed from
    the stored connection states, and the recorded artifacts are
    checked for presence (existence only — no parsing, no hashing, no
    re-verification). The revision does not change; nothing is
    re-run, re-dispatched, re-generated or re-verified.
    """
    if not isinstance(workflow, ProjectWorkflowState):
        raise TypeError(
            f"workflow must be a ProjectWorkflowState (got {type(workflow).__name__})."
        )
    if not isinstance(output_dir, (str, Path)):
        raise TypeError("output_dir must be a str or Path.")

    pipelines_by_id = {
        connection.package_id: record.pipeline
        for connection, record in zip(workflow.connections, workflow.connection_records)
    }
    project_gate = _composite_gate(workflow._initial, pipelines_by_id)

    notes = _artifact_presence_notes(workflow.connections)
    if notes:
        extra = [
            f"refresh: {len(notes)} recorded artifact(s) missing or not regular files; "
            "the workflow never repairs or regenerates them",
        ]
        extra.extend(f"refresh: {note}" for note in notes)
    else:
        extra = ["refresh: every recorded artifact is present"]
    return _assemble_state(
        workflow.project_id, workflow.revision, workflow.connections,
        workflow.connection_records, project_gate.package_decision, workflow._collection,
        workflow._initial, workflow._exception_package, workflow._member_rows,
        workflow._member_placements, workflow._section_matcher,
        workflow._plate_joint_reader,
        extra_lines=tuple(extra), intake=workflow._intake,
    )


# --------------------------------------------------------------------------------------
# State assembly — pure bookkeeping over recorded results.
# --------------------------------------------------------------------------------------
def _assemble_state(
    project_id,
    revision,
    connections,
    records,
    project_decision,
    collection,
    initial,
    exception_package,
    member_rows,
    member_placements,
    section_matcher,
    plate_joint_reader=None,
    *,
    extra_lines,
    intake=None,
) -> ProjectWorkflowState:
    review, confirm, auto, verified = _counts(connections)
    lines = _summary_lines(project_id, revision, connections, project_decision)
    lines.extend(extra_lines)
    return ProjectWorkflowState(
        project_id=project_id,
        revision=revision,
        connections=tuple(connections),
        project_decision=project_decision,
        generated_files=tuple(
            path for connection in connections for path in connection.generated_files
        ),
        review_count=review,
        confirm_count=confirm,
        auto_count=auto,
        verified_count=verified,
        blocked_count=review + confirm,
        summary="\n".join(lines),
        connection_records=tuple(records),
        _collection=collection,
        _initial=initial,
        _exception_package=exception_package,
        _member_rows=member_rows,
        _member_placements=member_placements,
        _section_matcher=section_matcher,
        _plate_joint_reader=plate_joint_reader,
        _intake=intake,
    )
