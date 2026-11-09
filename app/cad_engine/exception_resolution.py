"""
Milestone 7AC — EXCEPTION RESOLUTION CONTRACT: the backend-only,
deterministic contract that converts an existing 7AB project automation
result into structured human-review tasks, and converts structured
human answers back into the EXISTING 7W review-supplement mechanism:

    7AB ProjectAutomationResult + 7X collection
            |
    build_exception_resolution_package()       --> ExceptionResolutionPackage
            |                                       (one task set per connection, in
            |                                        submission order; factual scope/warnings)
    future UI presents tasks, human answers
            |
    apply_human_resolution()                   --> the same package, task RESOLVED
            |
    build_resolved_supplement()                --> the EXISTING 7W ConnectionReviewSupplement
            |                                       (answers applied to its existing fields)
            |
    7X update_candidate_supplement() -> 7V -> 7AA -> 7R -> 7Z     (all unchanged, outside this module)

HARD RULES:

  - NO INVENTION. A task never fabricates dimensions, hole diameters,
    plate values, member identities, positions, locations, attachment
    surfaces, bolt quantities or grades. Where the existing data has
    no value, the task says so (current_ai_value is None) and the
    answer remains unresolved until a human supplies it.
  - AI DATA IS PRESERVED EXACTLY. "M12" stays "M12", "SQ4 12mm" stays
    "SQ4 12mm", and neither is ever converted into a hole diameter
    ("Ø" never appears anywhere). current_ai_value is lossless.
  - NO PARALLEL ENGINEERING SYSTEM. The only correction
    representation is the existing 7W ConnectionReviewSupplement:
    build_resolved_supplement() writes the human's answers onto its
    existing fields (position, plate, holes, location, attachments,
    connected_member_marks, confirmed_ai_fields, review_status,
    connection_id), with the exact semantics 7W already defines
    (supplied value -> HUMAN_SUPPLEMENTED; confirmed field ->
    HUMAN_REVIEWED; confirm+supply on one field -> the existing
    conflict rule).
  - CONNECTION IDENTITY IS REVIEWER-SUPPLIED, NEVER INVENTED. The AI
    never supplies a connection identity (7W: "assigned at
    persistence, or given by the reviewer"), and 7Z never blocks on
    one. A REVIEW candidate whose supplement carries no connection
    identity gets exactly one PROVIDE_CONNECTION_IDENTITY task,
    addressing no blocker code; its answer is recorded on the
    supplement with no provenance label, exactly as 7W documents. An
    identity is never derived from page data, member marks or list
    order.
  - NO BLOCKER IS HIDDEN. Every 7Z blocker of a REVIEW connection is
    carried verbatim on its connection group, and every blocker code
    appears in the blocker_codes of at least one task. Tasks may
    group blockers only when one human answer genuinely supplies the
    data for all of them (SELECT_MEMBER_POSITION_ATTACHMENT); the
    grouped task lists every code it addresses.
  - NO BYPASS. Resolving a task records only that the human supplied
    the requested information. It changes no gate outcome: the
    existing 7V/7R/7Z/7AA gates re-decide when the project is
    re-evaluated. A resolution can never force AUTO, and never makes
    an invalid answer valid.
  - THREE KINDS OF ATTENTION, kept distinct: REVIEW tasks (missing or
    unresolved engineering information), the CONFIRM_AUTOMATION task
    (complete information awaiting explicit human confirmation), and
    warnings (carried verbatim, never converted into tasks).
  - ALLOWED CHOICES COME ONLY FROM AUTHORITATIVE EXISTING CONTEXT.
    Member choices come from the supplied member_rows (validated
    members) or the collection's known_member_marks — never from AI
    strings; with no context the choices are (). Position and
    attachment-surface choices are the existing geometry vocabulary
    START/END (app.cad_engine.connections.SUPPORTED_CONNECTION_POSITIONS,
    which the 7N adapter also uses for surface references; kept as a
    reference copy here because that module imports CadQuery — a
    consistency test pins the copy to the source).
  - DETERMINISTIC, READ-ONLY, NO I/O. No network, no Claude, no
    database, no FastAPI, no CAD geometry, no drawing generation.
    Everything returned is frozen plain data (no CadQuery objects).
    Inputs are never mutated; repeated builds are equal.
  - NO ENGINEERING JUDGEMENT. 7AC asks only for the inputs the
    existing gates require; whether an answer is engineering-correct
    is decided by 7V/7R/7Z alone.

BOUNDARY: a RESOLVED task means only "the human supplied the requested
information for this task". It is not engineering approval, and this
package never claims the drawing set is complete, that every
connection was found, or that anything is fabrication-ready.
"""
import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.cad_engine.connection_identifier import validate_connection_identifier
from app.cad_engine.component_placements import (
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    component_placements_from_answer,
)
from app.cad_engine.automation_gate import (
    AUTOMATION_BLOCKER_ATTACHMENT,
    AUTOMATION_BLOCKER_CONFLICT,
    AUTOMATION_BLOCKER_HOLE_DIAMETER,
    AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT,
    AUTOMATION_BLOCKER_LOCATION,
    AUTOMATION_BLOCKER_MALFORMED_FIELDS,
    AUTOMATION_BLOCKER_MEMBER_IDENTITY,
    AUTOMATION_BLOCKER_PLATE,
    AUTOMATION_BLOCKER_POSITION,
    AUTOMATION_BLOCKER_PROVENANCE,
    AUTOMATION_BLOCKER_REVIEW_STATUS,
    AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,
    AUTOMATION_BLOCKER_SPECIFICATION,
    AUTOMATION_BLOCKER_VALIDATION,
    AUTOMATION_DECISION_CONFIRM,
    AUTOMATION_DECISION_REVIEW,
    AUTOMATION_REASON_CONFIRMATION_REQUESTED,
    AUTOMATION_REASON_VALIDATION_NOT_EVIDENCED,
    AutomationFinding,
)
from app.cad_engine.attachment_placement import (
    AttachmentPlacementError,
    attachment_placement_problems,
    attachment_placements_from_answer,
)
from app.cad_engine.welded_shs_pfc_spec import (
    JOINT_SHS_PFC_TEE,
    welded_shs_pfc_specification_from_mapping,
)
from app.cad_engine.automation_pipeline import AutomationValidationFailure
from app.cad_engine.bolt_specification import (
    BoltSpecification,
    parse_bolt_callout,
)
from app.cad_engine.hole_feature_binding import (
    BINDING_KEY,
    HOLE_BINDING_MALFORMED,
    HoleFeatureBindingRefused,
)
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.reviewed_core import (
    PLATE_ORIENTATION_FACE,
    PROVENANCE_HUMAN_REVIEWED,
)
from app.cad_engine.source_address import SourceAddress
from app.cad_engine.member_hole_group import (
    PROVENANCE_HUMAN_SUPPLEMENTED,
    member_hole_group_from_answer,
)
from app.cad_engine.connection_review_package import (
    ENGINEERING_FIELDS,
    ConnectionReviewPackage,
    ConnectionReviewSupplement,
    build_review_report,
)
from app.cad_engine.project_automation import ProjectAutomationResult, ProjectIntakeScope
from app.cad_engine.project_connection_review import ProjectConnectionReviewCollection
from app.cad_engine.reviewed_connection_specification import (
    CONNECTION_TYPE_WELDED,
    PROVENANCE_AI_EXTRACTED,
    REVIEW_STATUS_APPROVED,
    REVIEWED_CONNECTION_TYPES,
    SUPPORTED_PROVENANCE_LABELS,
)

__all__ = [
    # task types (stable, machine-readable, mapped to existing 7Z blockers)
    "TASK_COMPLETE_REVIEW", "TASK_SELECT_MEMBER", "TASK_SELECT_POSITION",
    "TASK_PROVIDE_PLATE", "TASK_PROVIDE_HOLE_DIAMETER", "TASK_PROVIDE_LOCATION",
    "TASK_SELECT_ATTACHMENT", "TASK_SELECT_ATTACHMENT_PLACEMENT",
    "TASK_SELECT_MEMBER_POSITION_ATTACHMENT",
    "TASK_CONFIRM_AI_VALUES", "TASK_REVIEW_MALFORMED_FIELDS", "TASK_RESOLVE_CONFLICT",
    "TASK_REVIEW_SPECIFICATION", "TASK_REVIEW_VALIDATION", "TASK_REVIEW_SOURCE_DISAGREEMENT",
    "TASK_CONFIRM_AUTOMATION",
    "TASK_PROVIDE_CONNECTION_IDENTITY",
    "TASK_PROVIDE_MEMBER_HOLES",
    "TASK_SELECT_CONNECTION_TYPE",
    "TASK_PROVIDE_WELDED_JOINT",
    "TASK_PROVIDE_BOLT_CALLOUT",
    "TASK_PROVIDE_COMPONENT_PLACEMENTS",
    "EXCEPTION_TASK_TYPES",
    # answer types (what a human resolution carries for each task type)
    "ANSWER_APPROVE_REVIEW", "ANSWER_MEMBER_SELECTION", "ANSWER_POSITION_VALUE",
    "ANSWER_PLATE_VALUE", "ANSWER_HOLES_VALUE", "ANSWER_LOCATION_VALUE",
    "ANSWER_ATTACHMENTS_VALUE", "ANSWER_ATTACHMENT_PLACEMENT_VALUE",
    "ANSWER_MEMBER_POSITION_ATTACHMENTS",
    "ANSWER_CONFIRMED_FIELDS", "ANSWER_FIELD_DECISION", "ANSWER_ACKNOWLEDGMENT",
    "ANSWER_AUTOMATION_CONFIRMATION", "ANSWER_CONNECTION_IDENTITY",
    "ANSWER_CONNECTION_TYPE_VALUE", "ANSWER_WELDED_JOINT_VALUE",
    "ANSWER_MEMBER_HOLE_GROUP_VALUE",
    "ANSWER_BOLT_CALLOUT_VALUE",
    "ANSWER_COMPONENT_PLACEMENTS_VALUE",
    # field-decision actions (the existing 7W conflict-resolution semantics)
    "FIELD_DECISION_CONFIRM_AI", "FIELD_DECISION_SUPPLY", "FIELD_DECISION_CLEAR",
    # status
    "STATUS_OPEN", "STATUS_RESOLVED",
    "CONNECTION_POSITION_CHOICES",
    "EXCEPTION_RESOLUTION_SCOPE_STATEMENT",
    "ExceptionResolutionTask", "ConnectionExceptionTasks", "ExceptionResolutionPackage",
    "HumanResolution",
    "build_exception_resolution_package", "apply_human_resolution", "build_resolved_supplement",
    "bolt_specification_from_answer",
    # STAGE 51K6 — the ONE public entry to the reviewed welded-joint SHAPE contract,
    # so the evidence-intake contract reuses this validator instead of restating it.
    "validate_reviewed_welded_joint",
]

# --------------------------------------------------------------------------------------
# Task types — one per kind of human input the existing gates require, mapped to the
# 7Z blocker codes they address (a task addresses at least one; grouping lists all).
# --------------------------------------------------------------------------------------
TASK_COMPLETE_REVIEW = "COMPLETE_REVIEW"                        # REVIEW_STATUS
TASK_SELECT_MEMBER = "SELECT_MEMBER"                            # MEMBER_IDENTITY
TASK_SELECT_POSITION = "SELECT_POSITION"                        # POSITION
TASK_PROVIDE_PLATE = "PROVIDE_PLATE"                            # PLATE
TASK_PROVIDE_HOLE_DIAMETER = "PROVIDE_HOLE_DIAMETER"            # HOLE_DIAMETER
TASK_PROVIDE_LOCATION = "PROVIDE_LOCATION"                      # LOCATION
TASK_SELECT_ATTACHMENT = "SELECT_ATTACHMENT"                    # ATTACHMENT
# M59 — the explicit attachment offset/orientation. It addresses the same attachment
# condition, but records the per-member placement rather than only the member/surface.
TASK_SELECT_ATTACHMENT_PLACEMENT = "SELECT_ATTACHMENT_PLACEMENT"  # ATTACHMENT_PLACEMENT
TASK_SELECT_MEMBER_POSITION_ATTACHMENT = "SELECT_MEMBER_POSITION_ATTACHMENT"  # the three above, grouped
TASK_CONFIRM_AI_VALUES = "CONFIRM_AI_VALUES"                    # PROVENANCE
TASK_REVIEW_MALFORMED_FIELDS = "REVIEW_MALFORMED_FIELDS"        # MALFORMED_FIELDS
TASK_RESOLVE_CONFLICT = "RESOLVE_CONFLICT"                      # CONFLICT
TASK_REVIEW_SPECIFICATION = "REVIEW_SPECIFICATION"              # SPECIFICATION
TASK_REVIEW_VALIDATION = "REVIEW_VALIDATION"                    # VALIDATION
# SOURCE_DISAGREEMENT — a value the RECORDED drawing contradicts. Unlike every other task
# above, its answer changes no supplement field at all (see `build_resolved_supplement`:
# ACKNOWLEDGMENT writes nothing), so approving, confirming or deferring cannot clear it.
TASK_REVIEW_SOURCE_DISAGREEMENT = "REVIEW_SOURCE_DISAGREEMENT"  # SOURCE_DISAGREEMENT
TASK_CONFIRM_AUTOMATION = "CONFIRM_AUTOMATION"                  # a 7Z CONFIRM decision (no blockers)
TASK_PROVIDE_CONNECTION_IDENTITY = "PROVIDE_CONNECTION_IDENTITY"  # not a blocker: identity is never AI output
TASK_PROVIDE_MATERIAL_SPECIFICATION = "PROVIDE_MATERIAL_SPECIFICATION"  # not a blocker: material is never required
TASK_REVIEW_MEMBER_VALUES = "REVIEW_MEMBER_VALUES"  # not a blocker: member-level review, never a 7Z code
# M47 — the reviewed connection/joint type. It is a required engineering field: the captured
# generic descriptor is an observation, never a reviewed type. A missing/unreviewed type
# leaves this task open and the SPECIFICATION gate blocking.
TASK_SELECT_CONNECTION_TYPE = "SELECT_CONNECTION_TYPE"  # SPECIFICATION (missing required field)
# M49 — the complete reviewed welded T-joint mapping. It is offered only for a reviewed
# WELDED connection with no welded specification recorded yet. The dedicated welded
# dispatcher validates its geometry; the review layer validates only its shape.
TASK_PROVIDE_WELDED_JOINT = "PROVIDE_WELDED_JOINT"       # SPECIFICATION (welded spec missing)
# A separate, explicitly requested part-detail review. It is not a connection blocker and
# never changes the connection's plate/hole group; it is requested for named EA members.
TASK_PROVIDE_MEMBER_HOLES = "PROVIDE_MEMBER_HOLES"
# M5A — the reviewed BOLT CALL-OUT. Not a blocker: a call-out is source evidence, not a
# required fabrication field. Offered only when the caller requests it, and appended LAST so
# the positional ids of every existing task do not move.
TASK_PROVIDE_BOLT_CALLOUT = "PROVIDE_BOLT_CALLOUT"
# M8B — the reviewed COMPONENT PLACEMENTS for one assembly. Like the bolt call-out it is
# explicit, non-blocking, offered only when the caller requests it, and appended LAST so
# every existing positional task id keeps its position.
TASK_PROVIDE_COMPONENT_PLACEMENTS = "PROVIDE_COMPONENT_PLACEMENTS"
EXCEPTION_TASK_TYPES = (
    TASK_COMPLETE_REVIEW, TASK_SELECT_MEMBER, TASK_SELECT_POSITION,
    TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER, TASK_PROVIDE_LOCATION,
    TASK_SELECT_ATTACHMENT, TASK_SELECT_ATTACHMENT_PLACEMENT,
    TASK_SELECT_MEMBER_POSITION_ATTACHMENT,
    TASK_CONFIRM_AI_VALUES, TASK_REVIEW_MALFORMED_FIELDS, TASK_RESOLVE_CONFLICT,
    TASK_REVIEW_SPECIFICATION, TASK_REVIEW_VALIDATION, TASK_REVIEW_SOURCE_DISAGREEMENT,
    TASK_CONFIRM_AUTOMATION,
    TASK_PROVIDE_CONNECTION_IDENTITY, TASK_PROVIDE_MATERIAL_SPECIFICATION,
    TASK_REVIEW_MEMBER_VALUES, TASK_PROVIDE_MEMBER_HOLES,
    TASK_SELECT_CONNECTION_TYPE, TASK_PROVIDE_WELDED_JOINT,
    TASK_PROVIDE_BOLT_CALLOUT,
    TASK_PROVIDE_COMPONENT_PLACEMENTS,
)

# --------------------------------------------------------------------------------------
# Answer types — the structured payload a HumanResolution carries for each task type.
# Payloads are validated for SHAPE only (types); engineering validity is 7V/7R/7Z's job.
# --------------------------------------------------------------------------------------
ANSWER_APPROVE_REVIEW = "APPROVE_REVIEW"                        # payload: None
ANSWER_MEMBER_SELECTION = "MEMBER_SELECTION"                    # tuple[str, ...] of marks
ANSWER_POSITION_VALUE = "POSITION_VALUE"                        # str (START/END vocabulary)
# PLATE_VALUE carries the dimensions a connection plate is built from. It may ALSO
# carry two OPTIONAL explicit identity keys, supplied only where the source states
# them and always backed by the resolution's own evidence text:
#     plate_mark                  the connection plate's own piece mark
#     hole_pattern_owner_mark     the piece mark of the part that receives the holes
# Omitting either leaves that fact missing — it is never inferred from the plate's
# dimensions. The dimensions are written to the existing `plate` supplement field;
# the two marks are written to their own fields (see build_resolved_supplement).
ANSWER_PLATE_VALUE = "PLATE_VALUE"                              # dict: type/thickness_mm/width_mm/depth_mm (+ optional marks)

# The optional explicit-identity keys a PLATE_VALUE answer may carry. They are NOT
# plate dimensions and never enter the `plate` supplement field.
_PLATE_IDENTITY_KEYS = ("plate_mark", "hole_pattern_owner_mark")
# HOLES_VALUE carries the hole count, the explicit void diameter and — for the
# existing symmetric patterns — spacings. It may ALSO carry an OPTIONAL
# `centres` key: the reviewed placement as a sequence of two-number
# [along_length_mm, along_width_mm] pairs in the plate's own drawing axes (the
# SAME convention `plate_hole_detail.resolve_hole_placement()` returns). A
# present centre set is authoritative; it requires the resolution's own source
# evidence, and a spacing that disagrees with it is refused by the adapter
# rather than silently overriding it. An absent key leaves the existing
# symmetric-pattern behaviour unchanged.
ANSWER_HOLES_VALUE = "HOLES_VALUE"                              # dict: quantity/diameter_mm/spacings (+ optional centres)
ANSWER_LOCATION_VALUE = "LOCATION_VALUE"                        # dict: x/y/z/rotation_x/y/z
ANSWER_ATTACHMENTS_VALUE = "ATTACHMENTS_VALUE"                  # tuple of {member_mark, surface_reference}
# M59 — the explicit per-member attachment placement. One mapping per connected member:
# member_mark, surface_reference, plate_face_reference (LO/HI), frame_id,
# offset_mm [x,y,z], rotation_deg [rx,ry,rz], source_citation (+ optional source_page/
# source_document_sha256). Units/rotation convention are in attachment_placement.py.
ANSWER_ATTACHMENT_PLACEMENT_VALUE = "ATTACHMENT_PLACEMENT_VALUE"
ANSWER_MEMBER_POSITION_ATTACHMENTS = "MEMBER_POSITION_ATTACHMENTS"  # (marks, position, attachments)
ANSWER_CONFIRMED_FIELDS = "CONFIRMED_FIELDS"                    # tuple[str, ...] of engineering fields
ANSWER_FIELD_DECISION = "FIELD_DECISION"                        # (field, action, value)
ANSWER_ACKNOWLEDGMENT = "ACKNOWLEDGMENT"                        # str | None (optional human note)
ANSWER_AUTOMATION_CONFIRMATION = "AUTOMATION_CONFIRMATION"      # payload: None
ANSWER_CONNECTION_IDENTITY = "CONNECTION_IDENTITY"              # str: the reviewer-given connection identifier
# The reviewed connection/joint type — ONE of REVIEWED_CONNECTION_TYPES (BOLTED, WELDED,
# BOLTED_AND_WELDED). The captured generic descriptor is never accepted here: this answer is
# an explicit human selection, not a confirmation, and an unknown value is never coerced.
ANSWER_CONNECTION_TYPE_VALUE = "CONNECTION_TYPE_VALUE"
# M49 — the complete reviewed welded T-joint mapping. Its keys are the M48 contract's own
# inputs. The review layer checks SHAPE only; the dedicated welded dispatcher validates the
# geometry, provenance and compatibility. Server-owned fields are refused.
ANSWER_WELDED_JOINT_VALUE = "WELDED_JOINT_VALUE"
WELDED_PLATE_FIELDS = ("mark", "length_x_mm", "width_y_mm", "thickness_z_mm", "placement")
WELDED_PLACEMENT_FIELDS = (
    "x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg", "rotation_z_deg",
)
WELDED_JOINT_REQUIRED_FIELDS = (
    "connection_type", "joint_type", "base_plate", "web_plate", "base_mating_surface",
    "web_mating_surface", "weld_side", "weld_type", "weld_size_mm", "size_basis",
    "fillet_angle_deg", "run_start_x_mm", "run_end_x_mm", "provenance",
)
WELDED_JOINT_OPTIONAL_FIELDS = (
    "captured_weld_descriptor", "captured_source_document_id", "captured_source_page",
)
WELDED_JOINT_ANSWER_FIELDS = WELDED_JOINT_REQUIRED_FIELDS + WELDED_JOINT_OPTIONAL_FIELDS
WELDED_JOINT_SERVER_OWNED_FIELDS = (
    "review_status", "reviewer", "review_revision", "recorded_at",
)
ANSWER_MATERIAL_VALUE = "MATERIAL_VALUE"                          # str: the material designation, verbatim
# ANSWER_MEMBER_HOLE_GROUP_VALUE — the complete reviewed member-face hole group for ONE
# named EA member, separate from the connection plate's HOLES_VALUE group. The mapping
# schema is MEMBER_HOLE_ANSWER_FIELDS (+ optional fields) in member_hole_group.py. The
# workflow assigns human provenance; the reviewer cannot choose it.
ANSWER_MEMBER_HOLE_GROUP_VALUE = "MEMBER_HOLE_GROUP_VALUE"
# MEMBER-LEVEL REVIEWED VALUES (MVP member review). A flat mapping keyed by MEMBER MARK:
#     {"L1": {"status": "confirmed", "length_mm": 4200}, "RB5": {...}}
# One answer carries both member-level decisions because one question — "review these
# members" — supplies both, exactly as ANSWER_MEMBER_POSITION_ATTACHMENTS carries three.
# It fills TWO supplement fields (`member_statuses`, `member_lengths`), both flat and
# both keyed by mark. `status` is a steel_members.review_status ENUM value and the only
# one this answer accepts is "confirmed" (extracted/confirmed/review_required/
# not_specified are the enum; "approved" is the CONNECTION review vocabulary, not a
# member status, and is refused here). `length_mm` is copied verbatim and is NEVER
# derived from a scale, a section depth, a page size, a quantity, a grid spacing, a
# catalogue weight or any other proxy.
ANSWER_MEMBER_REVIEW_VALUES = "MEMBER_REVIEW_VALUES"            # dict: {mark: {status, length_mm}}
# M5A — one reviewed BOLT CALL-OUT: source_callout, quantity, nominal_size,
# grade_token (verbatim, nullable) and a source_binding address. The literal is re-parsed
# and must agree with the structured fields; nothing is inferred from AI bolts[].
ANSWER_BOLT_CALLOUT_VALUE = "BOLT_CALLOUT_VALUE"
_BOLT_ANSWER_FIELDS = ("source_callout", "quantity", "nominal_size", "grade_token",
                       "source_binding")
_BOLT_BINDING_REQUIRED_FIELDS = ("drawing_id", "page_number", "detail_reference")
_BOLT_BINDING_OPTIONAL_FIELDS = ("drawing_number", "revision", "document_sha256")
# M8B — the reviewed COMPONENT PLACEMENTS answer for ONE assembly. Its shape and every
# refusal live in `component_placements.component_placements_from_answer`; this layer
# validates the payload by constructing the records and discarding them, exactly as the
# member-hole answer does. The answer changes no connection supplement field: the
# assembly workflow consumes the recorded records.
ANSWER_COMPONENT_PLACEMENTS_VALUE = "COMPONENT_PLACEMENTS_VALUE"

# The one member review_status this answer accepts: the steel_members enum value that
# means "a human confirmed this record". Named here rather than imported from
# app.validation.project_status, which reaches app.supabase_client -> app.config at
# import time (the same reason review_contract.py keeps its own copy of the vocabulary).
MEMBER_REVIEW_STATUS_CONFIRMED = "confirmed"

# FIELD_DECISION actions — exactly the existing 7W conflict semantics: a field may be
# confirmed as the AI value, supplied by the reviewer, or neither — never both.
FIELD_DECISION_CONFIRM_AI = "confirm_ai"   # keep the AI value, relabelled HUMAN_REVIEWED; drop a supplied value
FIELD_DECISION_SUPPLY = "supply"           # reviewer value, HUMAN_SUPPLEMENTED; drop the confirmation
FIELD_DECISION_CLEAR = "clear"             # drop both — the field falls back to its AI value, unconfirmed
FIELD_DECISION_ACTIONS = (FIELD_DECISION_CONFIRM_AI, FIELD_DECISION_SUPPLY, FIELD_DECISION_CLEAR)

STATUS_OPEN = "OPEN"
STATUS_RESOLVED = "RESOLVED"

# The existing connection-geometry vocabulary (app.cad_engine.connections.py
# SUPPORTED_CONNECTION_POSITIONS), which the 7N adapter also uses as the only accepted
# attachment surface references. Referenced rather than imported because that module
# imports CadQuery; a consistency test pins this copy to the source.
CONNECTION_POSITION_CHOICES = ("START", "END")

EXCEPTION_RESOLUTION_SCOPE_STATEMENT = (
    "This package describes only the human inputs the existing review and automation gates require "
    "for the candidates that were supplied. RESOLVED means only that the human supplied the requested "
    "information for a task — it is not engineering approval and it changes no gate outcome; the "
    "existing 7V/7R/7Z gates re-decide when the project is re-evaluated. Nothing here claims that the "
    "drawing set is complete, that every connection was found, or that anything is fabrication-ready."
)


@dataclass(frozen=True)
class ExceptionResolutionTask:
    """
    One structured question a human must answer before the existing
    system can continue, in a shape a future UI can render directly.

    `blocker_codes` lists EVERY 7Z blocker this task addresses (a
    grouped task lists all of them); `question` is the human question;
    `current_ai_value` is the relevant existing value, lossless (None
    means the existing data has nothing — the task is unresolved until
    a human supplies the value); `answer_type` is the payload shape a
    HumanResolution must carry; `allowed_choices` holds only
    authoritative existing choices (() when there are none — a UI
    must then accept a free answer, never a guessed list);
    `evidence_requirement` says what kind of evidence is required.
    `status` is OPEN or RESOLVED; `resolution` is set exactly when
    RESOLVED.

    `field_name` (J79) is the ONE engineering field this task addresses, or
    None. It is the review package's own vocabulary (`ENGINEERING_FIELDS`)
    and is STATED by the code that builds the task — never derived from
    `task_type`, `current_ai_value`, `answer_type`, blocker order or task
    order, and never guessed for a task that addresses several fields or
    none. None therefore means "this task does not address exactly one
    engineering field", which is a fact about the task and not a gap: a
    grouped task, a whole-connection task and a conflict task all state it
    truthfully. It defaults to None so that every task constructed before
    this field existed — including a payload recorded before it existed —
    reads back exactly as it was, and it is refused rather than coerced
    when it names something that is not an engineering field.
    """
    task_id: str
    task_type: str
    blocker_codes: tuple[str, ...]
    question: str
    current_ai_value: Any
    answer_type: str
    allowed_choices: tuple[str, ...]
    evidence_requirement: str
    field_name: str | None = None
    status: str = STATUS_OPEN
    resolution: "HumanResolution | None" = None
    #: M8F — the reviewer's assembly reference for a COMPONENT PLACEMENTS task, stored as
    #: a STRUCTURED field. It is the same statement the answer carries once answered; it
    #: exists separately so a REQUESTED but UNANSWERED task can be re-emitted on a later
    #: reconstruction without parsing the question prose. None for every other task type.
    assembly_reference: str | None = None

    def __post_init__(self) -> None:
        # Fail closed, and say so in the package's own vocabulary: a field name that is not
        # one of ENGINEERING_FIELDS is a caller's error and is never coerced, dropped or
        # reinterpreted as "no field". None is the stated absence and passes.
        if self.field_name is not None and self.field_name not in ENGINEERING_FIELDS:
            raise ValueError(
                f"field_name must be one of {list(ENGINEERING_FIELDS)} or None "
                f"(got {self.field_name!r}); a task states the field it addresses and a "
                "value outside the vocabulary is never coerced into one."
            )


@dataclass(frozen=True)
class ConnectionExceptionTasks:
    """
    One 7AB connection outcome turned into its task set, plus the
    connection's identity and its 7Z findings carried verbatim — so no
    blocker or warning is ever hidden, whatever the tasks group.
    """
    review_package_id: str
    submission_index: int
    source_identity: str | None
    connection_id: str | None
    source_page: Any
    detail_reference: Any
    decision: str
    validation_passed: bool
    validation_failure: AutomationValidationFailure | None
    blockers: tuple[AutomationFinding, ...]   # the complete 7Z blocker findings, verbatim
    warnings: tuple[AutomationFinding, ...]   # the 7Z per-outcome warnings, verbatim
    tasks: tuple[ExceptionResolutionTask, ...]


@dataclass(frozen=True)
class ExceptionResolutionPackage:
    """
    The whole project's exception-resolution contract. Counts and
    scope come from the 7AB result verbatim; `connection_tasks`
    carries every connection in submission order (AUTO connections
    have zero tasks — no pointless human work is invented);
    `open_task_count` is the number of OPEN tasks; `summary` restates
    the counts factually; `warnings` are the project-level warnings.
    """
    project_id: str | None
    connections_total: int
    auto_count: int
    confirm_count: int
    review_count: int
    intake_scope: ProjectIntakeScope
    connection_tasks: tuple[ConnectionExceptionTasks, ...]
    warnings: tuple[AutomationFinding, ...]
    open_task_count: int
    summary: tuple[str, ...]
    scope_statement: str = EXCEPTION_RESOLUTION_SCOPE_STATEMENT


@dataclass(frozen=True)
class HumanResolution:
    """
    What a human actually answered for one task — immutable, with the
    answer payload snapshot at creation (a later mutation of the
    caller's dicts cannot change it). `evidence` is the human's
    stated source for the answer (free text; may be empty). The
    answer payload's shape is validated against the task's
    answer_type by apply_human_resolution(); whether the answer is
    engineering-valid is decided only by the existing gates.
    """
    task_id: str
    task_type: str
    answer_type: str
    answer: Any
    evidence: str = ""

    def __post_init__(self):
        object.__setattr__(self, "answer", copy.deepcopy(self.answer))
        object.__setattr__(self, "evidence", copy.deepcopy(self.evidence))


# --------------------------------------------------------------------------------------
# Building the package from a 7AB result
# --------------------------------------------------------------------------------------
def _ai_field_value(report, field_name: str) -> Any:
    for entry in report.entries:
        if entry.field == field_name:
            return entry.ai_value
    return None


def _nominal_bolt_value(extraction) -> Any:
    """The AI's bolt readings, lossless: the preserved bolt records, or the raw malformed value."""
    if extraction.bolts:
        return tuple((b.quantity, b.size, b.grade, tuple(sorted(b.extra.items()))) for b in extraction.bolts)
    return copy.deepcopy(extraction.malformed_fields.get("bolts"))


def _member_choices(member_rows: Mapping[str, Mapping[str, object]] | None,
                    collection: ProjectConnectionReviewCollection) -> tuple[str, ...]:
    """Authoritative member choices only: validated member rows, else the collection's known marks, else ()."""
    if member_rows is not None:
        return tuple(member_rows)
    if collection.known_member_marks is not None:
        return tuple(collection.known_member_marks)
    return ()


def _conflict_current_values(package: ConnectionReviewPackage, field_name: str) -> tuple[str, Any, Any]:
    """(field, ai_value, reviewer-supplied value) for one conflicted field, lossless."""
    ai_value = _ai_field_value(build_review_report(package), field_name)
    supplied = getattr(package.supplement, field_name, None)
    return (field_name, ai_value, copy.deepcopy(supplied))


def _make_task(task_type: str, blocker_codes: Sequence[str], question: str, current_ai_value: Any,
               answer_type: str, allowed_choices: Sequence[str], evidence: str,
               package_id: str, index: int, *, field_name: str | None,
               assembly_reference: str | None = None) -> ExceptionResolutionTask:
    """One task, with the field it addresses STATED by its caller (J79).

    `field_name` is keyword-only and has NO default, deliberately: a call site that does not
    say which field its task addresses is a TypeError rather than a task that silently
    reads as "no field". That is the whole difference between a boundary and a convention,
    and it is what keeps the value from being inferred here — this function copies what it
    is told and derives nothing, so no ordering, no answer type and no AI value can leak
    into it.
    """
    return ExceptionResolutionTask(
        task_id=f"{package_id}-T{index:02d}",
        task_type=task_type,
        blocker_codes=tuple(blocker_codes),
        question=question,
        current_ai_value=current_ai_value,
        answer_type=answer_type,
        allowed_choices=tuple(allowed_choices),
        evidence_requirement=evidence,
        field_name=field_name,
        assembly_reference=assembly_reference,
    )


def _reviewable_member_marks(package: ConnectionReviewPackage) -> tuple[str, ...]:
    """The member marks THIS CONNECTION currently claims to join, in order.

    The reviewer's own marks when they have supplied any (7W's supplement), otherwise the
    AI's extracted references — the same two sources `_resolve` reads, so the member task
    asks about exactly the members this connection's specification is about.

    Deliberately NOT the project's known member marks: a member the connection does not
    claim to join is not this connection's to review, and offering it would let a reviewer
    answer about a member the connection never mentioned. The same function decides what
    `build_resolved_supplement` accepts, so the task and its validation cannot disagree.
    """
    supplied = package.supplement.connected_member_marks
    if supplied:
        return tuple(str(mark) for mark in supplied)
    return tuple(str(mark) for mark in (package.extraction.connected_member_references or ()))


def _member_needs_review(row: Any, mark: str) -> bool:
    """True when the CAD adapter's OWN admission would refuse this member as it stands.

    The two grounds are the adapter's two, and nothing else is considered: a member whose
    length is not a trustworthy positive number, and a member the extraction flagged
    `review_required`. (`bool` is excluded explicitly — `True` is an `int` in Python and
    would otherwise read as a length of 1, exactly as `real_member_adapter` itself excludes
    it.)

    A member that is missing from the member context, or a caller that supplied no context
    at all, is treated as NEEDING review: absence of evidence that a member is admissible
    is not evidence that it is, and the safer failure is to ask. `test_the_task_fires_for_
    exactly_the_members_the_adapter_refuses` pins this against the adapter, so the two rules
    cannot drift apart silently.
    """
    if not isinstance(row, Mapping):
        return True
    if row.get("review_status") == "review_required":
        return True
    length_mm = row.get("length_mm")
    if isinstance(length_mm, bool) or not isinstance(length_mm, (int, float)):
        return True
    return length_mm <= 0


def _member_selection_evidence(
    ai_marks, member_choices: tuple[str, ...],
    member_rows: Mapping[str, Mapping[str, object]] | None,
    extraction=None,
) -> str:
    """The candidate marks and the source evidence the reviewer is shown.

    The AI's `connects_members` are CANDIDATES, never a reviewed selection. Each candidate is
    printed with the source page/drawing its own member row records, falling back to the
    connection extraction's own source address when the member row does not carry one, or an
    explicit statement that no source is stated — nothing is inferred. The validated member
    choices are printed separately, because only those may be selected.
    """
    rows = member_rows or {}
    extraction_page = getattr(extraction, "source_page", None)
    extraction_drawing = getattr(extraction, "source_drawing_id", None)
    captured: list[str] = []
    for mark in ai_marks or ():
        row = rows.get(mark) if isinstance(mark, str) else None
        row = row if isinstance(row, Mapping) else {}
        source = []
        drawing = row.get("source_drawing_id") or extraction_drawing
        page = row.get("source_page")
        if page is None:
            page = extraction_page
        if isinstance(drawing, str) and drawing.strip():
            source.append(f"drawing {drawing}")
        if page is not None:
            source.append(f"page {page}")
        captured.append(
            f"{mark} ({', '.join(source) if source else 'source not stated in the member row'})")
    captured_text = "; ".join(captured) if captured else "none"
    choices_text = ", ".join(member_choices) if member_choices else "none were supplied"
    return (
        f"AI-extracted candidate mark(s): {captured_text}. These are candidates only; they are "
        "never treated as a reviewed selection. Select the intended marks explicitly from the "
        f"validated project members this task offers ({choices_text}). The submitted set is "
        "recorded as the reviewer's own (HUMAN_SUPPLEMENTED) value; it is not a confirmation of "
        "the AI reading. State the source drawing/page you selected from in the answer evidence."
    )


def _connection_type_evidence(extraction) -> str:
    """The captured type and its source, plus the reviewed-type decision the task asks for.

    The captured value is the AI's generic descriptor, preserved verbatim. It is NEVER a
    reviewed type and is never promoted by confirmation; the reviewer selects one of the
    closed reviewed types. The source drawing/page is the extraction's own address, or an
    explicit statement that it is not stated.
    """
    captured = getattr(extraction, "generic_connection_type", None)
    source = []
    drawing = getattr(extraction, "source_drawing_id", None)
    page = getattr(extraction, "source_page", None)
    if isinstance(drawing, str) and drawing.strip():
        source.append(f"drawing {drawing}")
    if page is not None:
        source.append(f"page {page}")
    captured_text = repr(captured) if captured is not None else "not stated"
    return (
        f"Captured source connection type: {captured_text} "
        f"({', '.join(source) if source else 'source not stated'}). This is the AI's generic "
        "descriptor, preserved for audit; it is not a reviewed type and cannot be confirmed. "
        "Select the reviewed connection/joint type explicitly: "
        f"{', '.join(REVIEWED_CONNECTION_TYPES)}. END_PLATE geometry is available for BOLTED "
        "and BOLTED_AND_WELDED (the bolted component; the weld remains a separate reviewed "
        "requirement). WELDED has no compatible geometry implementation and will block. Weld "
        "type, size, face, length and extent are never inferred from this selection."
    )


def _captured_weld_advisory(extraction) -> tuple[tuple[tuple[Any, ...], ...] | None, str]:
    """The captured weld readings and the evidence the welded-joint task shows.

    These readings are OBSERVATIONS, not a complete weld definition and never a substitute
    for a missing reviewed field. The source drawing/page is the extraction's own address.
    """
    welds = tuple(
        (getattr(weld, "type", None), getattr(weld, "size_mm", None))
        for weld in (getattr(extraction, "welds", ()) or ())
    )
    source = []
    drawing = getattr(extraction, "source_drawing_id", None)
    page = getattr(extraction, "source_page", None)
    if isinstance(drawing, str) and drawing.strip():
        source.append(f"drawing {drawing}")
    if page is not None:
        source.append(f"page {page}")
    evidence = (
        f"Captured weld reading(s): {welds or 'none'} "
        f"({', '.join(source) if source else 'source not stated'}). These are observations, "
        "not a complete weld definition; the captured descriptor is NEVER used to fill a "
        "missing reviewed value. Supply the complete reviewed T-joint mapping: "
        "connection_type WELDED; joint_type T_JOINT_90; base_plate/web_plate with mark, "
        "length_x_mm, width_y_mm, thickness_z_mm and a placement (x_mm, y_mm, z_mm, "
        "rotation_x_deg, rotation_y_deg, rotation_z_deg); base_mating_surface TOP; "
        "web_mating_surface BOTTOM; weld_side WEB_POSITIVE_Y or WEB_NEGATIVE_Y; weld_type "
        "FILLET; weld_size_mm; size_basis LEG or THROAT; fillet_angle_deg 45; "
        "run_start_x_mm and run_end_x_mm; and provenance labels for every required field. "
        "The dedicated welded dispatcher validates the geometry and never routes WELDED to "
        "END_PLATE. For an SHS-to-PFC tee, instead supply joint_type SHS_PFC_TEE, "
        "shs_member_mark, pfc_member_mark, weld_type FILLET, weld_size_mm, size_basis, "
        "fillet_angle_deg 45, weld_root_start_mm and weld_root_end_mm (project-frame points), "
        "shs_leg_direction and pfc_leg_direction (unit vectors from the root along each "
        "mating face), and provenance for every required field; the actual SHS/PFC section "
        "placements come from the project member context."
    )
    return (welds or None), evidence


_ATTACHMENT_PLACEMENT_QUESTION = (
    "Provide the explicit attachment placement and orientation for every connected "
    "member. The source may not dimension it; no offset or orientation is inferred."
)
_ATTACHMENT_PLACEMENT_EVIDENCE = (
    "Supply one object per connected member with member_mark, surface_reference "
    "(START/END), plate_face_reference (LO/HI), frame_id (the project's declared "
    "coordinate frame), offset_mm [x, y, z] from the member attachment face centroid "
    "to the connection plate's local origin, rotation_deg [rx, ry, rz] in the existing "
    "cq.Location convention, and source_citation. Units are millimetres and degrees. "
    "The resolution's own evidence is required; an offset is never defaulted to zero "
    "and an orientation is never assumed."
)


def _attachment_placement_task(candidate, *, index: int) -> ExceptionResolutionTask:
    """The ONE placement task a required connection always carries (M60).

    It is OPEN with the placement blocker when no complete placement is recorded, and
    RESOLVED (with the recorded placements as its answer) when one already is. Keeping
    the resolved task in the append-only J22 task list is what makes the requirement
    durable: it does not vanish when the blocker clears, so a fresh reconstruction can
    still tell that placement was mandatory.
    """
    package_id = candidate.review_package_id
    supplement = candidate.package.supplement
    placements = tuple(supplement.attachment_placements or ())
    connected = tuple(str(mark) for mark in (supplement.connected_member_marks or ()))
    if not connected:
        connected = tuple(
            str(mark) for mark in
            (candidate.package.extraction.connected_member_references or ()))
    problems = attachment_placement_problems(
        placements,
        connected_members=connected,
        location=supplement.location,
        require_complete=True,
    )
    # The placement task ALSO addresses the location blocker when no independent location
    # was supplied: M62 derives the location from these placements. That keeps the blocker
    # mapped to a task instead of being hidden by suppressing PROVIDE_LOCATION.
    placement_codes: list[str] = []
    if problems:
        placement_codes.append(AUTOMATION_BLOCKER_ATTACHMENT_PLACEMENT)
    if candidate.package.attachment_placement_required and supplement.location is None:
        placement_codes.append(AUTOMATION_BLOCKER_LOCATION)
    task = _make_task(
        TASK_SELECT_ATTACHMENT_PLACEMENT,
        tuple(placement_codes),
        _ATTACHMENT_PLACEMENT_QUESTION,
        None,
        ANSWER_ATTACHMENT_PLACEMENT_VALUE,
        (),
        _ATTACHMENT_PLACEMENT_EVIDENCE,
        package_id, index, field_name=None,
    )
    if problems:
        return task
    citations = tuple(
        str(entry.get("source_citation") or "").strip()
        for entry in placements if isinstance(entry, Mapping)
        and str(entry.get("source_citation") or "").strip()
    )
    resolution = HumanResolution(
        task_id=task.task_id,
        task_type=task.task_type,
        answer_type=task.answer_type,
        answer=tuple(dict(entry) for entry in placements),
        evidence="; ".join(citations) or "reviewer-supplied attachment placement",
    )
    return replace(task, status=STATUS_RESOLVED, resolution=resolution)


def _review_tasks(
    candidate, outcome, member_choices: tuple[str, ...], *,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    request_material_specification: bool = False,
) -> tuple[ExceptionResolutionTask, ...]:
    """The deterministic task set for one REVIEW outcome, in 7Z's own blocker order. Every blocker
    code of the outcome appears in at least one task; each task lists every code it addresses. A
    candidate whose supplement carries no connection identity additionally gets one
    PROVIDE_CONNECTION_IDENTITY task — appended after the blocker tasks so their order and ids
    are unchanged. When `request_material_specification` is true and the candidate's review
    report shows material missing, one PROVIDE_MATERIAL_SPECIFICATION task is appended last (after
    identity, so existing ids never move) — material supplementation is an explicit project
    request, never a standing demand, because missing material is deliberately not a 7Z blocker."""
    package = candidate.package
    report = build_review_report(package)
    extraction = package.extraction
    codes = {b.code for b in outcome.blockers}
    tasks: list[ExceptionResolutionTask] = []
    package_id = candidate.review_package_id

    def add(task_type, blocker_codes, question, current_ai_value, answer_type, choices, evidence,
            *, field_name):
        tasks.append(_make_task(
            task_type, blocker_codes, question, current_ai_value, answer_type, choices, evidence,
            package_id, len(tasks) + 1, field_name=field_name,
        ))

    # 1. Review workflow status — "approved" is the one status 7V accepts; approval alone does
    # not make missing engineering information appear.
    if AUTOMATION_BLOCKER_REVIEW_STATUS in codes:
        current_status = package.supplement.review_status or extraction.persisted_review_status
        add(
            TASK_COMPLETE_REVIEW, (AUTOMATION_BLOCKER_REVIEW_STATUS,),
            "Complete the human review workflow for this connection.",
            current_status,
            ANSWER_APPROVE_REVIEW, (),
            "The existing review contract requires review_status 'approved' and human-owned provenance "
            "on every required engineering field. Approval alone does not make missing engineering "
            "information appear, and the 7V/7Z gates re-check everything once the workflow is complete.",
            field_name=None,
        )

    # 2-4. Member identity, position and attachment surface. When all three are blocked, one
    # question ("where does this connection attach?") genuinely supplies all three, so they group;
    # otherwise each gets its own task. The AI's member references are shown exactly as extracted.
    member_blocked = AUTOMATION_BLOCKER_MEMBER_IDENTITY in codes
    position_blocked = AUTOMATION_BLOCKER_POSITION in codes
    attachment_blocked = AUTOMATION_BLOCKER_ATTACHMENT in codes
    ai_marks = _ai_field_value(report, "connected_member_marks")

    # M46 — AN EXPLICIT MEMBER SELECTION, NOT A CONFIRMATION. An AI-extracted member set is a
    # candidate reading; the reviewer must select the intended set explicitly. The field is
    # therefore offered through the existing SELECT_MEMBER task whenever it is still AI-owned
    # (or its identity is blocked), and it is REMOVED from the CONFIRM_AI_VALUES task below so
    # the two tasks can never both target it. The selection is written to the same supplement
    # field (HUMAN_SUPPLEMENTED), so no parallel decision representation is introduced.
    member_selection_needed = (
        member_blocked or "connected_member_marks" in report.needs_confirmation
    )
    member_codes = tuple(
        code for code, present in (
            (AUTOMATION_BLOCKER_MEMBER_IDENTITY, member_blocked),
            (AUTOMATION_BLOCKER_PROVENANCE,
             "connected_member_marks" in report.needs_confirmation),
        ) if present
    )
    if member_blocked and position_blocked and attachment_blocked:
        add(
            TASK_SELECT_MEMBER_POSITION_ATTACHMENT,
            member_codes + (AUTOMATION_BLOCKER_POSITION, AUTOMATION_BLOCKER_ATTACHMENT),
            "Where does this connection attach: which validated project member(s), at which position, "
            "on which attachment surface? Select the intended members explicitly; the AI-extracted "
            "references are candidates, not a reviewed selection.",
            ai_marks,
            ANSWER_MEMBER_POSITION_ATTACHMENTS, member_choices,
            _member_selection_evidence(ai_marks, member_choices, member_rows, extraction),
            field_name=None,
        )
    else:
        if member_selection_needed:
            add(
                TASK_SELECT_MEMBER, member_codes,
                "Which validated project member(s) does this connection attach to? Select the "
                "intended members explicitly; the AI-extracted references are candidates, not a "
                "reviewed selection.",
                ai_marks,
                ANSWER_MEMBER_SELECTION, member_choices,
                _member_selection_evidence(ai_marks, member_choices, member_rows, extraction),
                field_name="connected_member_marks",
            )
        if position_blocked:
            add(
                TASK_SELECT_POSITION, (AUTOMATION_BLOCKER_POSITION,),
                "Where on the member is this connection (position)?",
                None,
                ANSWER_POSITION_VALUE, CONNECTION_POSITION_CHOICES,
                "Provide the explicit connection position required by the reviewed connection contract. "
                "Position is never inferred from list order, page context or member geometry.",
                field_name="position",
            )
        if attachment_blocked:
            add(
                TASK_SELECT_ATTACHMENT, (AUTOMATION_BLOCKER_ATTACHMENT,),
                "Which attachment surface applies to each connected member?",
                None,
                ANSWER_ATTACHMENTS_VALUE, CONNECTION_POSITION_CHOICES,
                "Select the explicit attachment surface/reference for each identified member (the "
                "existing attachment contract accepts START/END). A surface reference is never "
                "defaulted to END or START.",
                field_name="attachments",
            )

    # 4b. THE REVIEWED CONNECTION/JOINT TYPE. The captured generic descriptor is shown
    # verbatim; it is NOT a confirmable reviewed type. A missing or unreviewed type keeps
    # this task open and the specification gate blocking.
    if "connection_type" in report.needs_supplementation:
        add(
            TASK_SELECT_CONNECTION_TYPE, (AUTOMATION_BLOCKER_SPECIFICATION,),
            "What is the reviewed connection/joint type? The captured source value is shown "
            "verbatim, but it is not a reviewed type and cannot be confirmed.",
            _ai_field_value(report, "connection_type"),
            ANSWER_CONNECTION_TYPE_VALUE, REVIEWED_CONNECTION_TYPES,
            _connection_type_evidence(extraction),
            field_name="connection_type",
        )

    # 4c. THE REVIEWED WELDED T-JOINT (M49). Offered only for a connection whose reviewed
    # type is WELDED and whose complete welded mapping is not yet recorded. The mapping is
    # shape-checked here and geometry-validated by the dedicated welded dispatcher.
    if package.supplement.connection_type == CONNECTION_TYPE_WELDED \
            and package.supplement.welded_joint is None:
        captured_welds, weld_evidence = _captured_weld_advisory(extraction)
        add(
            TASK_PROVIDE_WELDED_JOINT, (AUTOMATION_BLOCKER_SPECIFICATION,),
            "Provide the complete reviewed welded T-joint specification for this WELDED "
            "connection. The captured weld reading is shown, but it is not a complete weld "
            "definition.",
            captured_welds,
            ANSWER_WELDED_JOINT_VALUE, (),
            weld_evidence,
            field_name=None,
        )

    # 5. Provenance — AI values the reviewer has not explicitly confirmed or replaced. The
    # connected-member field is deliberately EXCLUDED here when it is offered through
    # SELECT_MEMBER: a member set is an explicit selection, never a confirmation of the AI's
    # candidates. The member task names the PROVENANCE blocker it resolves, so the code does
    # not disappear from the contract.
    if AUTOMATION_BLOCKER_PROVENANCE in codes:
        pending = tuple(
            (field, _ai_field_value(report, field)) for field in report.needs_confirmation
            if not (field == "connected_member_marks" and member_selection_needed)
        )
        if pending:
            add(
                TASK_CONFIRM_AI_VALUES, (AUTOMATION_BLOCKER_PROVENANCE,),
                "Confirm each AI-extracted value you accept — or replace it with your own value: "
                + ", ".join(f"'{field}'" for field, _ in pending),
                pending,
                ANSWER_CONFIRMED_FIELDS, (),
                "Each field still carrying an AI-extracted value must be explicitly confirmed "
                "(HUMAN_REVIEWED) or replaced by the reviewer (HUMAN_SUPPLEMENTED). Confirming and "
                "supplying the same field is ambiguous and is rejected by the existing review package.",
                field_name=None,
            )

    # 6. Plate — the AI's reading is shown, but a reviewed plate must be explicit.
    if AUTOMATION_BLOCKER_PLATE in codes:
        add(
            TASK_PROVIDE_PLATE, (AUTOMATION_BLOCKER_PLATE,),
            "Is this plate actually present? Provide the explicit plate. If the source drawing "
            "states them, also give the plate's piece mark and the piece mark of the part that "
            "receives the connection's hole pattern.",
            _ai_field_value(report, "plate"),
            ANSWER_PLATE_VALUE, (),
            "Provide the explicit plate the reviewed connection contract consumes: exactly one plate "
            "with type, thickness_mm, width_mm and depth_mm. AI-extracted plate readings are shown "
            "exactly as extracted; they are not reviewed values. Optionally state plate_mark (the "
            "connection plate's own piece mark) and hole_pattern_owner_mark (the part that receives "
            "the hole pattern) ONLY where the source drawing states them, with the source evidence "
            "in your answer; neither is ever inferred from the plate's dimensions, section sizes, "
            "proximity or geometry. Where the source shows the plate face-on to the member end — "
            "the broad face against it, thickness along the connection axis — also state "
            "plate_orientation='FACE' with the plate's own piece mark and the same source evidence. "
            "The longitudinal flat-bar build is the ABSENT value and is never inferred; a plate "
            "marked NO_HOLES has no hole_pattern_owner_mark.",
            field_name="plate",
        )

    # 7. Hole diameter — nominal bolt sizes are shown exactly as extracted and are never a diameter.
    if AUTOMATION_BLOCKER_HOLE_DIAMETER in codes:
        add(
            TASK_PROVIDE_HOLE_DIAMETER, (AUTOMATION_BLOCKER_HOLE_DIAMETER,),
            "What is the specified hole diameter? If the drawing's own dimension chain locates "
            "the holes, also provide their explicit centres and the source evidence.",
            _nominal_bolt_value(extraction),
            ANSWER_HOLES_VALUE, (),
            "Provide the specified hole diameter: an explicit numeric hole-void diameter "
            "(diameter_mm) with quantity. A 2- or 4-hole grid also requires spacing unless "
            "explicit `centres` are supplied. A single-hole pattern requires exactly one "
            "`centres` pair and no spacing. If the reviewed source explicitly establishes "
            "that the plate has NO holes, answer with {\"state\": \"NO_HOLES\"} and nothing "
            "else; an absent hole list, missing extraction or incomplete review is never "
            "NO_HOLES. State `centres` as [along_length_mm, along_width_mm] pairs ONLY where "
            "the drawing's own dimension chain locates them, with the source evidence in your "
            "answer; a reviewed centre set replaces the symmetric spacing and a contradictory "
            "spacing is refused. Nominal bolt sizes are shown exactly as extracted; a nominal "
            "bolt size is not a hole diameter and is never converted into one.",
            field_name="holes",
        )

    # 8. Location — the AI schema has no location field, so there is nothing to show.
    # M62 — when the connection explicitly requires attachment placement, the placement
    # task is the reviewed route and ALSO satisfies the location requirement by derivation.
    # Offering a separate PROVIDE_LOCATION task would ask for a redundant answer and leave a
    # stale OPEN task after the placement resolves. The placement task carries the location
    # blocker code (see `_attachment_placement_task`), so the blocker is not hidden.
    if AUTOMATION_BLOCKER_LOCATION in codes \
            and not candidate.package.attachment_placement_required:
        add(
            TASK_PROVIDE_LOCATION, (AUTOMATION_BLOCKER_LOCATION,),
            "Where is this connection located in the project space?",
            None,
            ANSWER_LOCATION_VALUE, (),
            "Provide the explicit project-space location (x/y/z with rotations) required by the "
            "reviewed connection contract. Coordinates are never derived from member placements, "
            "plate dimensions or page position.",
            field_name="location",
        )

    # 9. Malformed AI fields — preserved verbatim, never coerced.
    if AUTOMATION_BLOCKER_MALFORMED_FIELDS in codes:
        malformed = tuple(sorted(extraction.malformed_fields.items()))
        add(
            TASK_REVIEW_MALFORMED_FIELDS, (AUTOMATION_BLOCKER_MALFORMED_FIELDS,),
            "The preserved AI extraction contains unparseable field(s) "
            + ", ".join(f"'{key}'" for key, _ in malformed)
            + ". Review them against the drawing and supply the affected engineering fields explicitly.",
            malformed,
            ANSWER_ACKNOWLEDGMENT, (),
            "Unparseable AI values are preserved verbatim and are never coerced into engineering "
            "fields; the affected fields must be supplied by the reviewer through their own tasks. "
            "This task grants nothing by itself.",
            field_name=None,
        )

    # 10. Conflicting reviewer decisions — one task per conflicted field, resolved through the
    # existing supplement semantics (confirm the AI value, supply your own, or drop both).
    if AUTOMATION_BLOCKER_CONFLICT in codes:
        conflict_issue_codes = {"CONFIRM_AND_SUPPLY_CONFLICT", "UNKNOWN_CONFIRMED_FIELD"}
        for issue in report.issues:
            if issue.code not in conflict_issue_codes:
                continue
            add(
                TASK_RESOLVE_CONFLICT, (AUTOMATION_BLOCKER_CONFLICT,),
                f"Please resolve this conflicting information: {issue.message}",
                _conflict_current_values(package, issue.field),
                ANSWER_FIELD_DECISION, (),
                "The reviewer's decisions for this field conflict and neither is applied by the "
                "existing review package. Decide: confirm the AI value, supply your own value, or "
                "drop both — never both for the same field.",
                # One task per conflicted field, and still None (J79): the issue the task is
                # built from may name a field outside ENGINEERING_FIELDS entirely
                # (`UNKNOWN_CONFIRMED_FIELD`, raised for a name that "is not a reviewable
                # engineering field"), so no single field can be stated uniformly for this
                # task type. The field is not guessed from the issue and not chosen from the
                # answer.
                field_name=None,
            )

    # 11. The 7V completeness rejection, its error carried verbatim.
    if AUTOMATION_BLOCKER_SPECIFICATION in codes:
        specification = next(b for b in outcome.blockers if b.code == AUTOMATION_BLOCKER_SPECIFICATION)
        add(
            TASK_REVIEW_SPECIFICATION, (AUTOMATION_BLOCKER_SPECIFICATION,),
            "Resolve the missing or invalid reviewed engineering fields the specification contract "
            f"rejects: {specification.message}",
            None,
            ANSWER_ACKNOWLEDGMENT, (),
            "Resolve the missing reviewed engineering fields required by the specification contract. "
            "The existing 7V completeness gate remains authoritative; supplying or confirming the "
            "fields it names resolves this task, and this task itself grants nothing.",
            field_name=None,
        )

    # 12. Failed downstream validation — the preserved failure, verbatim.
    if AUTOMATION_BLOCKER_VALIDATION in codes:
        failure = outcome.validation_failure
        detail = (
            f" {failure.stage}: {failure.error_code}: {failure.message}"
            if failure is not None else ""
        )
        add(
            TASK_REVIEW_VALIDATION, (AUTOMATION_BLOCKER_VALIDATION,),
            f"The downstream validation gate (7R) did not pass:{detail} Review the connection's "
            "engineering fields and correct what the failure describes.",
            None,
            ANSWER_ACKNOWLEDGMENT, (),
            "Automated progression requires validated geometry (7R). Correct the reviewed "
            "engineering fields the failure describes; the existing pipeline re-validates and 7Z "
            "re-decides. This task itself grants nothing.",
            field_name=None,
        )

    # 13. SOURCE-EVIDENCE disagreement — a value the RECORDED drawing contradicts (or a
    # source-stated value the capture never recorded, on a field the existing contract requires).
    # Routed to its OWN task type, never disguised as CONFIRM_AI_VALUES: what the reviewer is
    # asked about is the EVIDENCE, not the extracted value's provenance. Its answer is an
    # ACKNOWLEDGMENT, and `build_resolved_supplement` writes an acknowledgment onto NO supplement
    # field — so approving, confirming or deferring cannot clear it, and neither can a reviewer
    # supplying a different value in their own words (that becomes a HUMAN value, which leaves the
    # drawing's disagreement recorded and this blocker standing). The blocker is re-derived from
    # the immutable recorded reading on every re-evaluation, so it clears only when that reading is
    # re-taken — a capability SteelSpec does not have here. The task states the contradiction and
    # grants nothing.
    if AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in codes:
        disagreement = next(
            b for b in outcome.blockers if b.code == AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT)
        add(
            TASK_REVIEW_SOURCE_DISAGREEMENT, (AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,),
            "The recorded source evidence does not support a value this connection uses: "
            f"{disagreement.message} Check the value against the drawing this reading came from. "
            "Acknowledging this does not clear it: the disagreement is re-derived from the "
            "recorded reading and clears only when that reading is re-taken.",
            None,
            ANSWER_ACKNOWLEDGMENT, (),
            "This is a statement about EVIDENCE, not about the extracted value's provenance: the "
            "drawing contradicts a value the capture recorded. No human answer to this task "
            "changes any supplement field, so approval, confirmation and deferral cannot clear it, "
            "and SteelSpec never silently prefers either the drawing or the recording. A value a "
            "reviewer supplies in their own words is a HUMAN value and remains distinct from the "
            "drawing's agreement, which stays recorded and keeps this blocker standing.",
            field_name=None,
        )

    # 14. Connection identity — the one non-blocker task, appended after the 7Z blocker tasks so
    # their order and ids are unchanged. The AI never supplies connection identity (7W's
    # supplement accepts it "assigned at persistence, or given by the reviewer"), 7Z never blocks
    # on one, and the fabrication-output gate (7AE) requires a specification that carries one —
    # so a candidate without identity gets exactly this task, resolved when the reviewer supplies
    # an identifier. No provenance label is ever attached (7W's contract).
    if package.supplement.connection_id is None:
        add(
            TASK_PROVIDE_CONNECTION_IDENTITY, (),
            "What connection identity should this connection carry?",
            None,
            ANSWER_CONNECTION_IDENTITY, (),
            "Connection identity is never extracted by the AI (7W accepts it 'assigned at "
            "persistence, or given by the reviewer'). Supply the identifier this connection "
            "carries into the fabrication-output chain: a non-empty identifier string. It is "
            "never derived from page data, member marks or list order.",
            # None, and it is not an oversight: `connection_id` is NOT a member of
            # ENGINEERING_FIELDS (the review package's provenance vocabulary is
            # connected_member_marks, position, plate, holes, location, attachments, material).
            # Stating it here would both widen a closed vocabulary and hand every later
            # reader a field name that vocabulary does not contain, so the task states the
            # honest fact instead: it resolves no ENGINEERING_FIELD. The identity it asks
            # for is real and is still asked for — it is simply not one of the seven fields
            # this boundary binds. `review_contract._TASK_FIELDS` labels this task type
            # `connection_id`, which is the PRESENTATION's own wider label; that
            # pre-existing difference is left exactly as it was.
            field_name=None,
        )

    # 14. Material specification — the second non-blocker task, appended after identity so the
    # existing task ids and order never change. Emitted ONLY when the caller asked the reviewer
    # for material (`request_material_specification`) AND the review report shows no material
    # value. Missing material is deliberately NOT a 7Z blocker: a connection without a specified
    # material proceeds to output carrying MATERIAL NOT SPECIFIED, and the fabricator acceptance
    # layer reports that. This task is the explicit, reviewer-facing route for supplying a grade
    # the source drawing does not state — it never appears unless requested.
    if request_material_specification and "material" in report.missing:
        add(
            TASK_PROVIDE_MATERIAL_SPECIFICATION, (),
            "The source drawing states no material grade for this connection. If the project's "
            "own documentation specifies one, supply it exactly as that document states it.",
            None,
            ANSWER_MATERIAL_VALUE, (),
            "Supply the material designation exactly as the project's own documentation states "
            "it (e.g. '300PLUS' or 'AS/NZS 3678-300' — never a converted or paraphrased form). "
            "Material is never inferred from member sections, project conventions, history or "
            "filenames; if no authoritative source states a grade, do not invent one — the "
            "drawing continues to carry MATERIAL NOT SPECIFIED and the production acceptance "
            "reports this task as unresolved.",
            field_name="material",
        )

    # 15. Member-level reviewed values — the third non-blocker task, appended after material
    # so the existing task ids and order never change. It appends when the connection CLAIMS
    # at least one member, because what it asks about is this connection's own members.
    #
    # It is NOT a 7Z blocker and adds no AUTOMATION_BLOCKER_ code: a member whose length is
    # unknown, or whose extraction flagged it review_required, is refused by the CAD adapter
    # (7A) at the geometry stage — 7Z has never had an opinion about it and does not gain one
    # here. What the task supplies is the human decision that unblocks 7A, nothing more.
    #
    # It fires for exactly the members 7A would REFUSE as they stand, and for no others:
    # `_member_needs_review` applies the adapter's own two grounds (no trustworthy positive
    # length, or an extraction that flagged the member review_required), so the task never
    # asks about a member the adapter would admit. `member_rows` is the caller's member
    # context (mark -> the persisted row); a mark that context does not carry is treated as
    # NEEDING review, because absence of evidence that a member is admissible is not
    # evidence that it is, and the safer failure is to ask.
    rows = member_rows or {}
    member_marks = tuple(
        mark for mark in _reviewable_member_marks(package)
        if _member_needs_review(rows.get(mark), mark)
    )
    if member_marks:
        add(
            TASK_REVIEW_MEMBER_VALUES, (),
            "Review each member this connection joins: confirm the member, and supply its "
            "explicit length in millimetres as the source drawing states it.",
            tuple(member_marks),
            ANSWER_MEMBER_REVIEW_VALUES, tuple(member_marks),
            "For each member mark shown: state status 'confirmed' (a human has reviewed this "
            "member) and supply length_mm as the drawing states it. A length is never derived "
            "from a drawing scale, a section depth, a page size, a quantity, a grid spacing or "
            "a catalogue weight, and is never inferred — if the drawing does not state one, "
            "leave it and the member stays blocked. The AI never supplies either value.",
            # None, deliberately: this task resolves no ENGINEERING_FIELD. Its values are
            # member-keyed, not connection-field-keyed, and they leave this layer as the
            # supplement's member_statuses/member_lengths — never as one of the seven.
            field_name=None,
        )

    # M59/M60 — THE EXPLICIT ATTACHMENT PLACEMENT. The task is present whenever the
    # connection REQUIRES one, whether the placement is still missing (OPEN, blocker
    # attached) or already recorded (RESOLVED, no current blocker). It therefore survives
    # in the append-only J22 task list after it is answered instead of disappearing and
    # making the requirement look optional. It is not derived from the AI extraction.
    if candidate.package.attachment_placement_required:
        tasks.append(_attachment_placement_task(
            candidate, index=len(tasks) + 1))

    remaining = codes - {t for task in tasks for t in task.blocker_codes}
    if remaining:
        # A 7Z blocker this contract does not map would silently vanish; fail loudly instead.
        raise ValueError(
            f"7Z reported blocker code(s) {sorted(remaining)} for {package_id} that the exception "
            "resolution contract has no task for; extend the contract before it can hide a blocker."
        )
    return tuple(tasks)


def _confirm_task(
    candidate, outcome, *, request_material_specification: bool = False,
) -> tuple[ExceptionResolutionTask, ...]:
    items = [r.message for r in outcome.reasons if r.code == AUTOMATION_REASON_CONFIRMATION_REQUESTED]
    if any(r.code == AUTOMATION_REASON_VALIDATION_NOT_EVIDENCED for r in outcome.reasons):
        items.append("validation evidence has not been supplied yet")
    question = "Explicitly confirm this connection may proceed toward automated output"
    question += (": " + "; ".join(items)) if items else "."
    tasks = (
        _make_task(
            TASK_CONFIRM_AUTOMATION, (), question, None, ANSWER_AUTOMATION_CONFIRMATION, (),
            "The reviewed information satisfies every automation requirement; only explicit human "
            "confirmation remains. After confirmation the existing automation pipeline is re-run and "
            "7Z re-decides — the confirmation itself never forces AUTO.",
            candidate.review_package_id, 1,
            field_name=None,
        ),
    )
    # The same explicitly-requested material supplementation as the REVIEW task set: appended
    # AFTER the confirmation task (whose id -T01 never moves) when the review report shows no
    # material value. Missing material is not a blocker — this task is the reviewer-facing route.
    if request_material_specification and "material" in build_review_report(candidate.package).missing:
        tasks += (
            _make_task(
                TASK_PROVIDE_MATERIAL_SPECIFICATION, (),
                "The source drawing states no material grade for this connection. If the project's "
                "own documentation specifies one, supply it exactly as that document states it.",
                None,
                ANSWER_MATERIAL_VALUE, (),
                "Supply the material designation exactly as the project's own documentation states "
                "it (e.g. '300PLUS' or 'AS/NZS 3678-300' — never a converted or paraphrased form). "
                "Material is never inferred from member sections, project conventions, history or "
                "filenames; if no authoritative source states a grade, do not invent one — the "
                "drawing continues to carry MATERIAL NOT SPECIFIED and the production acceptance "
                "reports this task as unresolved.",
                candidate.review_package_id, 2,
                field_name="material",
            ),
        )
    return tasks


def _append_member_hole_tasks(
    tasks: list[ExceptionResolutionTask],
    candidate,
    marks: Sequence[str],
    member_rows: Mapping[str, Mapping[str, object]] | None,
) -> None:
    """Append one explicitly requested member-hole task per named EA member.

    This task is not a 7Z blocker and is independent of the connection's AUTO/REVIEW
    decision. It is generated only because the caller explicitly requested it for a
    member that this connection actually joins and whose validated row is an EA section.
    """
    if not marks:
        return
    package_id = candidate.review_package_id
    extraction = candidate.package.extraction
    members = {str(mark) for mark in (extraction.connected_member_references or ())}
    for mark in marks:
        if mark not in members:
            continue
        row = member_rows.get(mark) if isinstance(member_rows, Mapping) else None
        if not isinstance(row, Mapping):
            raise ValueError(
                f"member-hole review for {mark!r} requested, but no validated member row is "
                "available; the task is never generated from a guessed member")
        if str(row.get("section_family") or "").strip().upper() != "EA":
            raise ValueError(
                f"member-hole review for {mark!r} requested, but its section family is "
                f"{row.get('section_family')!r}; this capability supports EA members only")
        tasks.append(_make_task(
            TASK_PROVIDE_MEMBER_HOLES, (),
            f"Provide the complete explicitly reviewed member-face hole group for {mark!r}.",
            None, ANSWER_MEMBER_HOLE_GROUP_VALUE, (),
            "Supply member_mark, section_name, section_family='EA', length_mm, quantity, "
            "face (OUTER_HORIZONTAL/OUTER_VERTICAL), datum_end (START/END), hole_count, "
            "diameter_mm, explicit centres as [along_length_mm, across_leg_mm] pairs, "
            "source_citation, and optional source_page/source_document_sha256/unresolved_notes. "
            "The reviewer's own source evidence is required. No face, datum, centre or "
            "attachment offset is inferred from the drawing.",
            package_id, len(tasks) + 1, field_name=None,
        ))


def _bolt_callout_task(candidate, *, index: int) -> ExceptionResolutionTask:
    """The explicitly requested reviewed BOLT CALL-OUT task.

    The AI `bolts[]` reading is shown only as the CURRENT OBSERVATION, never as an answer or
    a default. The task addresses no engineering field (`field_name=None`), is not a blocker,
    and does not change any gate outcome.
    """
    extraction = candidate.package.extraction
    observations = tuple(repr(bolt) for bolt in (getattr(extraction, "bolts", ()) or ()))
    return _make_task(
        TASK_PROVIDE_BOLT_CALLOUT, (),
        "Record the source BOLT CALL-OUT exactly as the drawing prints it, with its source "
        "address (drawing, page, detail) and the reviewer's own evidence.",
        ("AI bolt observation (NOT a specification): " + "; ".join(observations))
        if observations else None,
        ANSWER_BOLT_CALLOUT_VALUE, (),
        "the literal call-out, its source address, and the reviewer's own source evidence",
        candidate.review_package_id, index, field_name=None)


def _component_placements_task(
    candidate,
    *,
    index: int,
    assembly_reference: str | None = None,
) -> ExceptionResolutionTask:
    """The explicitly requested reviewed COMPONENT PLACEMENTS task (M8B).

    It records a reviewer's own six-number placement per component occurrence of ONE
    assembly. The source corpus contains no coordinate or orientation, so nothing here
    offers a default, a source value or an inference; the task is non-blocking and
    changes no connection field.
    """
    assembly = assembly_reference or "the assembly named by the reviewer"
    return _make_task(
        TASK_PROVIDE_COMPONENT_PLACEMENTS, (),
        f"Record the reviewed component placements for {assembly}: one entry per member "
        "and plate occurrence, with the declared coordinate frame and the reviewer's own "
        "source citation.",
        None,
        ANSWER_COMPONENT_PLACEMENTS_VALUE, (),
        "assembly_id, and one components[] entry per occurrence carrying component_id "
        "(KIND:MARK), component_kind, component_mark, occurrence, decision_state, the six "
        "placement values and frame when SUPPLIED, geometry_provenance, source_citation, "
        "and optional contact/evidence/unresolved_dofs. Never a source coordinate: the "
        "corpus contains none.",
        candidate.review_package_id, index, field_name=None,
        assembly_reference=assembly_reference)


def build_exception_resolution_package(
    project_result: ProjectAutomationResult,
    collection: ProjectConnectionReviewCollection,
    *,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    request_material_specification: bool = False,
    request_member_hole_marks: Sequence[str] = (),
    request_bolt_callout_package_ids: Sequence[str] = (),
    request_component_placement_package_ids: Sequence[str] = (),
    component_placement_assembly_reference: str | None = None,
    component_placement_assembly_references: Mapping[str, str] | None = None,
) -> ExceptionResolutionPackage:
    """
    Converts one 7AB project automation result (plus the 7X collection
    it was evaluated from, for the candidates' source facts) into the
    structured exception-resolution contract, deterministically.

    Every connection is represented in submission order: AUTO
    connections get zero tasks; a CONFIRM connection gets exactly one
    confirmation task; a REVIEW connection gets one task set covering
    every 7Z blocker it carries (all findings stay visible on the
    connection group), plus one PROVIDE_CONNECTION_IDENTITY task when
    its supplement carries no connection identity. `member_rows` (the
    validated member context the
    7AA pipeline consumed) is the ONLY source of member choices; the
    collection's known_member_marks are the fallback; with neither,
    member choices are () — nothing is ever guessed from AI strings.

    `request_material_specification` (default False) is the explicit,
    reviewer-facing request to supplement material: when true, every
    non-AUTO candidate whose review report shows no material value gets
    one PROVIDE_MATERIAL_SPECIFICATION task appended after its other
    tasks. It is a scope decision the CALLER makes for the project —
    missing material remains a non-blocker either way, and a task
    requested but never answered stays OPEN so the production
    acceptance reports it. AUTO candidates are never given the task:
    they have no human interaction point, and asking could never be
    answered.

    `request_member_hole_marks` is an explicit caller scope decision: one
    PROVIDE_MEMBER_HOLES task is appended for each named EA member in the
    connection that actually joins it. It is NOT a 7Z blocker, does NOT change the
    connection's plate/hole group, and may be added beside an AUTO connection. An
    unanswered task stays OPEN. A mark that is absent or appears in more than one
    candidate is refused rather than assigned by guesswork.

    `request_bolt_callout_package_ids` (M5A) names the connections for which the caller
    explicitly requests the optional `PROVIDE_BOLT_CALLOUT` task. It is NOT a 7Z blocker,
    changes no decision, and is appended LAST so every existing task id keeps its position.
    Unlike a material request it is also offered beside an AUTO connection: recording a
    source call-out is independent of the automation decision, and an unanswered task stays
    OPEN. An id that is not a connection of this project is refused rather than ignored.

    `request_component_placement_package_ids` (M8B) names the connections for which the
    caller explicitly requests the optional `PROVIDE_COMPONENT_PLACEMENTS` task. It is NOT
    a 7Z blocker, changes no connection decision, and is appended LAST after the bolt task.
    The reviewer's own assembly reference is REQUIRED with it: a placement is never
    recorded against an inferred assembly. An id that is not a connection of this project
    is refused rather than ignored.

    Read-only and deterministic: nothing is mutated, and two builds
    from equal inputs return equal packages.
    """
    if not isinstance(project_result, ProjectAutomationResult):
        raise TypeError(
            f"project_result must be a ProjectAutomationResult (got {type(project_result).__name__}); "
            "the exception contract consumes the 7AB project result."
        )
    if not isinstance(collection, ProjectConnectionReviewCollection):
        raise TypeError(
            f"collection must be a ProjectConnectionReviewCollection (got {type(collection).__name__})."
        )
    if not isinstance(request_material_specification, bool):
        raise TypeError(
            f"request_material_specification must be a bool (got "
            f"{type(request_material_specification).__name__})."
        )
    if isinstance(request_member_hole_marks, (str, bytes)) \
            or not isinstance(request_member_hole_marks, Sequence):
        raise TypeError(
            "request_member_hole_marks must be a sequence of member marks, never a bare "
            "string")
    requested_marks = tuple(request_member_hole_marks)
    if any(not isinstance(mark, str) or not mark.strip() for mark in requested_marks):
        raise ValueError("request_member_hole_marks must contain non-empty member marks")
    if len(set(requested_marks)) != len(requested_marks):
        raise ValueError("request_member_hole_marks contains a duplicate mark")
    if isinstance(request_bolt_callout_package_ids, (str, bytes)) \
            or not isinstance(request_bolt_callout_package_ids, Sequence):
        raise TypeError(
            "request_bolt_callout_package_ids must be a sequence of review package ids, "
            "never a bare string")
    requested_bolt_ids = tuple(request_bolt_callout_package_ids)
    if any(not isinstance(value, str) or not value.strip() for value in requested_bolt_ids):
        raise ValueError(
            "request_bolt_callout_package_ids must contain non-empty review package ids")
    if len(set(requested_bolt_ids)) != len(requested_bolt_ids):
        raise ValueError("request_bolt_callout_package_ids contains a duplicate id")
    unknown_bolt_ids = sorted(
        set(requested_bolt_ids) - {c.review_package_id for c in collection.candidates})
    if unknown_bolt_ids:
        raise ValueError(
            "bolt-call-out review requested for review package ids that are not connections "
            f"of this project: {unknown_bolt_ids}")
    if isinstance(request_component_placement_package_ids, (str, bytes)) \
            or not isinstance(request_component_placement_package_ids, Sequence):
        raise TypeError(
            "request_component_placement_package_ids must be a sequence of review package "
            "ids, never a bare string")
    requested_placement_ids = tuple(request_component_placement_package_ids)
    if any(not isinstance(value, str) or not value.strip()
           for value in requested_placement_ids):
        raise ValueError(
            "request_component_placement_package_ids must contain non-empty review package "
            "ids")
    if len(set(requested_placement_ids)) != len(requested_placement_ids):
        raise ValueError(
            "request_component_placement_package_ids contains a duplicate id")
    unknown_placement_ids = sorted(
        set(requested_placement_ids) - {c.review_package_id for c in collection.candidates})
    if unknown_placement_ids:
        raise ValueError(
            "component-placement review requested for review package ids that are not "
            f"connections of this project: {unknown_placement_ids}")
    placement_references = dict(component_placement_assembly_references or {})
    if component_placement_assembly_reference is not None:
        reference = component_placement_assembly_reference.strip()
        for package_id in requested_placement_ids:
            placement_references.setdefault(package_id, reference)
    missing_references = sorted(
        package_id for package_id in requested_placement_ids
        if not isinstance(placement_references.get(package_id), str)
        or not placement_references[package_id].strip())
    if missing_references:
        raise ValueError(
            "a component-placement review requires the reviewer's explicit assembly "
            "reference for every requested connection; a placement is never recorded "
            f"against an inferred assembly (missing: {missing_references})")
    placement_references = {
        key: value.strip() for key, value in placement_references.items()}
    if len(project_result.connection_results) != len(collection.candidates):
        raise ValueError(
            f"project_result has {len(project_result.connection_results)} connection results for "
            f"{len(collection.candidates)} collection candidates; they must align one-to-one."
        )
    by_id = {c.review_package_id: c for c in collection.candidates}
    mark_owners: dict[str, list[str]] = {}
    for candidate in collection.candidates:
        members = {
            str(mark)
            for mark in (candidate.package.extraction.connected_member_references or ())
        }
        for mark in requested_marks:
            if mark in members:
                mark_owners.setdefault(mark, []).append(candidate.review_package_id)
    for mark in requested_marks:
        owners = mark_owners.get(mark, [])
        if not owners:
            raise ValueError(
                f"member-hole review for {mark!r} requested, but no connection candidate "
                "joins that member")
        if len(owners) > 1:
            raise ValueError(
                f"member-hole review for {mark!r} requested, but the member appears in "
                f"{owners!r}; the task is not assigned by guesswork")
    for outcome in project_result.connection_results:
        if outcome.review_package_id not in by_id:
            raise ValueError(
                f"project_result names review_package_id {outcome.review_package_id!r} that is not in "
                "the collection; the exception contract never pairs outcomes with different candidates."
            )

    member_choices = _member_choices(member_rows, collection)
    groups: list[ConnectionExceptionTasks] = []
    for outcome in project_result.connection_results:
        candidate = by_id[outcome.review_package_id]
        extraction = candidate.package.extraction
        if outcome.decision == AUTOMATION_DECISION_REVIEW:
            tasks = _review_tasks(
                candidate, outcome, member_choices,
                member_rows=member_rows,
                request_material_specification=request_material_specification,
            )
        elif outcome.decision == AUTOMATION_DECISION_CONFIRM:
            tasks = _confirm_task(
                candidate, outcome,
                request_material_specification=request_material_specification,
            )
        else:
            tasks = ()  # AUTO: no pointless human work
        tasks = list(tasks)
        _append_member_hole_tasks(
            tasks, candidate,
            [mark for mark in requested_marks
             if mark_owners.get(mark) == [candidate.review_package_id]],
            member_rows,
        )
        # M60 — the placement task is carried for REQUIRED connections even when the
        # connection is CONFIRM or AUTO and the placement is already recorded (as a
        # RESOLVED task). That is the durable marker a fresh reconstruction reads. A
        # REVIEW connection already appended it inside `_review_tasks`.
        if candidate.package.attachment_placement_required and not any(
                task.task_type == TASK_SELECT_ATTACHMENT_PLACEMENT for task in tasks):
            tasks.append(_attachment_placement_task(
                candidate, index=len(tasks) + 1))
        # M5A — an explicitly requested reviewed BOLT CALL-OUT. Appended LAST so every
        # existing positional task id is unchanged, and never a blocker. It is offered
        # beside ANY decision, including AUTO: recording source evidence is independent
        # of the automation outcome.
        if outcome.review_package_id in requested_bolt_ids \
                and not any(task.task_type == TASK_PROVIDE_BOLT_CALLOUT for task in tasks):
            tasks.append(_bolt_callout_task(candidate, index=len(tasks) + 1))
        # M8B — an explicitly requested reviewed COMPONENT PLACEMENTS answer. Appended
        # LAST (after the bolt task) so every existing positional task id is unchanged.
        if outcome.review_package_id in requested_placement_ids \
                and not any(task.task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS
                            for task in tasks):
            tasks.append(_component_placements_task(
                candidate, index=len(tasks) + 1,
                assembly_reference=placement_references[
                    outcome.review_package_id]))
        tasks = tuple(tasks)
        groups.append(ConnectionExceptionTasks(
            review_package_id=candidate.review_package_id,
            submission_index=candidate.submission_index,
            source_identity=candidate.source_identity,
            connection_id=candidate.package.supplement.connection_id,
            source_page=extraction.source_page,
            detail_reference=extraction.detail_reference,
            decision=outcome.decision,
            validation_passed=outcome.validation_passed,
            validation_failure=outcome.validation_failure,
            blockers=outcome.blockers,
            warnings=outcome.warnings,
            tasks=tasks,
        ))

    total_tasks = sum(len(g.tasks) for g in groups)
    open_tasks = sum(
        1 for group in groups for task in group.tasks if task.status == STATUS_OPEN)
    summary_lines = list(project_result.summary)
    summary_lines.extend([
        f"tasks = {total_tasks}",
        f"open_tasks = {open_tasks}",
        f"connections_needing_attention = {project_result.review_count + project_result.confirm_count}",
        f"SteelSpec found {open_tasks} task(s) that need your attention.",
    ])
    return ExceptionResolutionPackage(
        project_id=project_result.project_id,
        connections_total=project_result.connections_total,
        auto_count=project_result.auto_count,
        confirm_count=project_result.confirm_count,
        review_count=project_result.review_count,
        intake_scope=project_result.intake_scope,
        connection_tasks=tuple(groups),
        warnings=project_result.warnings,
        open_task_count=open_tasks,
        summary=tuple(summary_lines),
    )


# --------------------------------------------------------------------------------------
# Applying a human resolution
# --------------------------------------------------------------------------------------
def _validate_hole_centres(value: Any) -> tuple[tuple[float, float], ...]:
    """Shape-only validation of one `centres` payload for HOLES_VALUE. Copies; derives nothing.

    Each entry must be a two-number `[along_length_mm, along_width_mm]` pair.
    A number is never coerced from a string, a missing coordinate is never
    defaulted, and `bool` is rejected explicitly because Python makes it an
    `int` subclass. Whether the centres lie inside the plate and match the
    hole count is the adapter's check, not this shape check.
    """
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)) or not value:
        raise ValueError(
            f"{ANSWER_HOLES_VALUE} centres must be a non-empty sequence of "
            f"[along_length_mm, along_width_mm] pairs (got {value!r})."
        )
    centres: list[tuple[float, float]] = []
    for index, pair in enumerate(value, start=1):
        if isinstance(pair, (str, bytes)) or not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(
                f"{ANSWER_HOLES_VALUE} centres entry {index} must be a two-number "
                f"[along_length_mm, along_width_mm] pair (got {pair!r})."
            )
        converted: list[float] = []
        for name, number in zip(("along_length_mm", "along_width_mm"), pair):
            if isinstance(number, bool) or not isinstance(number, (int, float)):
                raise ValueError(
                    f"{ANSWER_HOLES_VALUE} centres entry {index} {name} must be a real number "
                    f"(got {number!r}); a coordinate is never coerced or inferred."
                )
            try:
                value = float(number)
            except OverflowError:
                raise ValueError(
                    f"{ANSWER_HOLES_VALUE} centres entry {index} {name} is not representable as "
                    f"a finite coordinate (got {number!r})."
                ) from None
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(
                    f"{ANSWER_HOLES_VALUE} centres entry {index} {name} must be finite "
                    f"(got {number!r})."
                )
            converted.append(value)
        centres.append((converted[0], converted[1]))
    return tuple(centres)


def _bolt_source_address(value: Any) -> SourceAddress:
    """The declared source address of a reviewed bolt call-out, or a named refusal."""
    if not isinstance(value, Mapping):
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} source_binding must be a mapping "
                         f"(got {value!r}).")
    unknown = sorted(set(value) - set(_BOLT_BINDING_REQUIRED_FIELDS)
                     - set(_BOLT_BINDING_OPTIONAL_FIELDS))
    missing = sorted(set(_BOLT_BINDING_REQUIRED_FIELDS) - set(value))
    if unknown:
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} source_binding carries unrecognised "
                         f"keys {unknown}.")
    if missing:
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} source_binding is missing required "
                         f"keys {missing}.")
    return SourceAddress(
        drawing_id=value["drawing_id"], page_number=value["page_number"],
        detail_reference=value["detail_reference"],
        drawing_number=value.get("drawing_number"), revision=value.get("revision"),
        document_sha256=value.get("document_sha256"))


def bolt_specification_from_answer(answer: Any) -> BoltSpecification:
    """Build the reviewed specification from one validated answer, or refuse.

    The literal call-out is re-parsed and its quantity/designation/grade must equal the
    structured fields the reviewer submitted. AI `bolts[]` readings are never read here.
    """
    if not isinstance(answer, Mapping):
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} requires a mapping (got {answer!r}).")
    unknown = sorted(set(answer) - set(_BOLT_ANSWER_FIELDS))
    missing = sorted(set(_BOLT_ANSWER_FIELDS) - set(answer))
    if unknown:
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} carries unrecognised keys {unknown}; "
                         "only the printed call-out, its values, its grade token and its "
                         "source address are recorded.")
    if missing:
        raise ValueError(f"{ANSWER_BOLT_CALLOUT_VALUE} is missing required keys {missing}.")
    address = _bolt_source_address(answer["source_binding"])
    specification = parse_bolt_callout(
        answer["source_callout"], source_address=address,
        provenance=PROVENANCE_HUMAN_REVIEWED)
    if specification.quantity != answer["quantity"] \
            or specification.nominal_size != str(answer["nominal_size"]).upper() \
            or specification.grade_token != answer["grade_token"]:
        raise ValueError(
            f"{ANSWER_BOLT_CALLOUT_VALUE} values do not agree with the literal call-out: the "
            "call-out states what the reviewer read and the structured fields must equal it.")
    return specification


def validate_reviewed_welded_joint(answer: Any) -> Mapping:
    """The reviewed welded-joint SHAPE contract, reachable without an exception package.

    STAGE 51K6. The evidence-intake contract must validate a candidate joint against
    exactly the rules a recorded `ANSWER_WELDED_JOINT_VALUE` answer is validated
    against — required fields, plate/placement shape, provenance labels, server-owned
    field refusal. It must not restate those rules. This function is that one
    statement: it delegates to the same `_validate_payload` the recording path uses,
    and returns the accepted mapping unchanged.

    SHAPE ONLY, exactly as that path is: geometry, topology and compatibility remain
    the dedicated welded dispatcher's and evidence validators' decisions.
    """
    validated = _validate_payload(ANSWER_WELDED_JOINT_VALUE, answer)
    if not isinstance(validated, Mapping):  # pragma: no cover — defensive
        raise ValueError(
            f"{ANSWER_WELDED_JOINT_VALUE} validated to "
            f"{type(validated).__name__}, not a mapping.")
    return validated


def _validate_payload(answer_type: str, answer: Any) -> Any:
    """Shape-only validation (types); never an engineering check. Returns the payload to store."""
    if answer_type in (ANSWER_APPROVE_REVIEW, ANSWER_AUTOMATION_CONFIRMATION):
        if answer is not None:
            raise ValueError(f"{answer_type} carries no answer payload (got {answer!r}).")
        return None
    if answer_type == ANSWER_POSITION_VALUE:
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError(f"{answer_type} requires a non-empty position string (got {answer!r}).")
        return answer
    if answer_type == ANSWER_CONNECTION_IDENTITY:
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError(
                f"{answer_type} requires a non-empty identifier string (got {answer!r})."
            )
        # M67H — the identity is used as a local filename stem. It is ONE safe
        # segment or it is refused; a value carrying a separator could write
        # outside the connection's workspace. Refusal, never sanitisation: a
        # rewritten identifier would no longer be the identity the reviewer gave.
        return validate_connection_identifier(answer)
    if answer_type == ANSWER_CONNECTION_TYPE_VALUE:
        if not isinstance(answer, str) or answer not in REVIEWED_CONNECTION_TYPES:
            raise ValueError(
                f"{answer_type} requires one of {list(REVIEWED_CONNECTION_TYPES)} "
                f"(got {answer!r}); a captured generic descriptor is never promoted and an "
                "unknown type is never coerced."
            )
        return answer
    if answer_type == ANSWER_WELDED_JOINT_VALUE:
        # SHAPE ONLY. The M48 contract and the dedicated welded dispatcher own geometry,
        # provenance-label and compatibility validation; this layer refuses a malformed or
        # partial envelope before it can be recorded.
        if not isinstance(answer, Mapping):
            raise ValueError(
                f"{answer_type} requires a mapping of the reviewed welded-joint fields "
                f"(got {answer!r})."
            )
        owned = sorted(set(answer) & set(WELDED_JOINT_SERVER_OWNED_FIELDS))
        if owned:
            raise ValueError(
                f"{answer_type} names server-owned field(s) {owned}; the review status, "
                "reviewer, revision and timestamp are decided by the server."
            )
        # M64 — the second supported welded joint type: an explicit SHS-to-PFC tee. It
        # reuses this answer/task and the same human-provenance rule, but its fields are the
        # SHS/PFC topology's own; the plate T-joint fields are not accepted here.
        if answer.get("joint_type") == JOINT_SHS_PFC_TEE:
            try:
                welded_shs_pfc_specification_from_mapping(
                    answer, review_status=REVIEW_STATUS_APPROVED)
            except ValueError as invalid:
                raise ValueError(f"{answer_type}: {invalid}") from invalid
            return copy.deepcopy(dict(answer))
        unknown = sorted(set(answer) - set(WELDED_JOINT_ANSWER_FIELDS))
        if unknown:
            raise ValueError(f"{answer_type} names unknown field(s) {unknown}.")
        missing = [name for name in WELDED_JOINT_REQUIRED_FIELDS if name not in answer]
        if missing:
            raise ValueError(
                f"{answer_type} is missing required field(s) {missing}; a captured weld "
                "descriptor never fills them."
            )
        if answer.get("connection_type") != CONNECTION_TYPE_WELDED:
            raise ValueError(
                f"{answer_type} connection_type must be {CONNECTION_TYPE_WELDED!r} (got "
                f"{answer.get('connection_type')!r})."
            )
        for plate_name in ("base_plate", "web_plate"):
            plate = answer[plate_name]
            if not isinstance(plate, Mapping):
                raise ValueError(
                    f"{answer_type} {plate_name} must be a mapping of the plate's fields "
                    f"(got {plate!r})."
                )
            missing_plate = [name for name in WELDED_PLATE_FIELDS if name not in plate]
            if missing_plate:
                raise ValueError(
                    f"{answer_type} {plate_name} is missing field(s) {missing_plate}.")
            placement = plate.get("placement")
            if not isinstance(placement, Mapping):
                raise ValueError(
                    f"{answer_type} {plate_name}.placement must be an explicit mapping "
                    f"(got {placement!r}); a placement is never defaulted.")
            missing_placement = [
                name for name in WELDED_PLACEMENT_FIELDS if name not in placement]
            if missing_placement:
                raise ValueError(
                    f"{answer_type} {plate_name}.placement is missing field(s) "
                    f"{missing_placement}; a placement is never defaulted.")
        provenance = answer.get("provenance")
        if not isinstance(provenance, Mapping) or not provenance:
            raise ValueError(
                f"{answer_type} provenance must be a non-empty mapping of required field "
                "name to HUMAN_REVIEWED/HUMAN_SUPPLEMENTED.")
        if not all(isinstance(value, str) and value.strip() for value in provenance.values()):
            raise ValueError(
                f"{answer_type} provenance values must be non-empty strings.")
        invalid = sorted(
            name for name, label in provenance.items()
            if label not in SUPPORTED_PROVENANCE_LABELS or label == PROVENANCE_AI_EXTRACTED
        )
        if invalid:
            raise ValueError(
                f"{answer_type} provenance for field(s) {invalid} must be HUMAN_REVIEWED or "
                f"HUMAN_SUPPLEMENTED; {PROVENANCE_AI_EXTRACTED} and unknown labels are refused, "
                "and the captured descriptor never supplies a reviewed value.")
        return copy.deepcopy(dict(answer))
    if answer_type == ANSWER_MATERIAL_VALUE:
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError(
                f"{answer_type} requires a non-empty material designation string (got {answer!r}). "
                "Material is never invented, defaulted or blanked."
            )
        return answer  # verbatim — never stripped, normalised or converted
    if answer_type == ANSWER_ACKNOWLEDGMENT:
        if answer is not None and not isinstance(answer, str):
            raise ValueError(f"{answer_type} requires a note string or None (got {answer!r}).")
        return answer
    if answer_type in (ANSWER_MEMBER_SELECTION, ANSWER_CONFIRMED_FIELDS):
        if not isinstance(answer, (tuple, list)) or not answer or not all(isinstance(v, str) and v for v in answer):
            raise ValueError(f"{answer_type} requires a non-empty sequence of non-empty strings (got {answer!r}).")
        return tuple(answer)
    if answer_type == ANSWER_ATTACHMENTS_VALUE:
        if not isinstance(answer, (tuple, list)) or not answer or not all(isinstance(a, Mapping) for a in answer):
            raise ValueError(
                f"{answer_type} requires a non-empty sequence of {{member_mark, surface_reference}} "
                f"mappings (got {answer!r})."
            )
        return tuple(copy.deepcopy(dict(a)) for a in answer)
    if answer_type == ANSWER_PLATE_VALUE:
        if not isinstance(answer, Mapping):
            raise ValueError(f"{answer_type} requires a mapping of field values (got {answer!r}).")
        payload = copy.deepcopy(dict(answer))
        # OPTIONAL EXPLICIT IDENTITY. A present key must be a non-blank piece mark;
        # an absent key stays absent (never defaulted). The two keys are carried
        # VERBATIM — no trimming, case-folding or matching against plate dimensions.
        for key in _PLATE_IDENTITY_KEYS:
            if key in payload and (not isinstance(payload[key], str) or not payload[key].strip()):
                raise ValueError(
                    f"{answer_type} {key} must be a non-blank piece-mark string when supplied "
                    f"(got {payload[key]!r}); plate identity and hole-pattern ownership are "
                    "never inferred or defaulted."
                )
        # N1 — THE REVIEWED PLATE ORIENTATION. FACE is the only value this contract
        # records: the plate is mounted perpendicular to the connection axis, its broad
        # face against the member end. It is a statement about the plate the reviewer has
        # just identified, so it requires that identity; without a mark there is no member
        # to orient. Absent keeps the existing longitudinal build exactly as it is.
        if "plate_orientation" in payload:
            orientation = payload["plate_orientation"]
            if orientation != PLATE_ORIENTATION_FACE:
                raise ValueError(
                    f"{answer_type} plate_orientation must be {PLATE_ORIENTATION_FACE!r} "
                    f"when supplied (got {orientation!r}); the longitudinal build is the "
                    "ABSENT value, never a second spelling."
                )
            plate_mark = payload.get("plate_mark")
            if not isinstance(plate_mark, str) or not plate_mark.strip():
                raise ValueError(
                    f"{answer_type} plate_orientation={PLATE_ORIENTATION_FACE!r} requires "
                    "plate_mark: the orientation is a statement about the plate member the "
                    "reviewer identified, and no member is ever inferred."
                )
        # M7 — an optional REVIEWED PLATE OUTLINE. It is shape/geometry validated against
        # this answer's own plate dimensions now, so a malformed outline or one that does
        # not describe a cut of that plate cannot be recorded and replayed later.
        if "outline" in payload:
            from app.cad_engine.plate_outline import (
                outline_from_mapping,
                outline_geometry_reasons,
            )
            from app.cad_engine.reviewed_core import PROVENANCE_HUMAN_SUPPLEMENTED
            try:
                outline = outline_from_mapping(
                    payload["outline"], provenance=PROVENANCE_HUMAN_SUPPLEMENTED)
            except ValueError as error:
                raise ValueError(
                    f"{answer_type} outline is invalid: {error}") from error
            width = payload.get("width_mm")
            depth = payload.get("depth_mm")
            if isinstance(width, (int, float)) and not isinstance(width, bool) \
                    and isinstance(depth, (int, float)) and not isinstance(depth, bool):
                reasons = outline_geometry_reasons(
                    outline, width_mm=float(width), height_mm=float(depth))
                if reasons:
                    raise ValueError(
                        f"{answer_type} outline does not describe a valid cut of the "
                        f"{float(width):g} x {float(depth):g} plate: {', '.join(reasons)}.")
        return payload
    if answer_type == ANSWER_HOLES_VALUE:
        if not isinstance(answer, Mapping):
            raise ValueError(f"{answer_type} requires a mapping of field values (got {answer!r}).")
        payload = copy.deepcopy(dict(answer))
        if "state" in payload:
            if payload["state"] != HOLE_STATE_NO_HOLES:
                raise ValueError(
                    f"{answer_type} state must be {HOLE_STATE_NO_HOLES!r} when present "
                    f"(got {payload['state']!r}).")
            extra = set(payload) - {"state"}
            if extra:
                raise ValueError(
                    f"{answer_type} a reviewed NO_HOLES state cannot also carry "
                    f"{sorted(extra)}; a no-hole statement is not a hole pattern.")
            return payload
        if "centres" in payload:
            payload["centres"] = _validate_hole_centres(payload["centres"])
        return payload
    if answer_type == ANSWER_MEMBER_HOLE_GROUP_VALUE:
        if not isinstance(answer, Mapping):
            raise ValueError(
                f"{answer_type} requires a mapping of field values (got {answer!r}).")
        # Shape/contract validation: the complete reviewed group is constructed here and
        # discarded; the workflow reconstructs/binds it to the actual assembly member.
        member_hole_group_from_answer(
            answer, provenance=PROVENANCE_HUMAN_SUPPLEMENTED)
        return copy.deepcopy(dict(answer))
    if answer_type == ANSWER_COMPONENT_PLACEMENTS_VALUE:
        # SHAPE/CONTRACT ONLY. The records are constructed and discarded; the workflow
        # binds them to the project, revision, reviewer and decision id at record time.
        component_placements_from_answer(
            answer, project_id="VALIDATION_ONLY", reviewer="VALIDATION_ONLY")
        return copy.deepcopy(dict(answer))
    if answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE:
        # SHAPE/SANITY ONLY. Member identity, exact coverage, frame agreement and rotation
        # agreement are checked against the connection by the gate; the actual face centroid
        # and plate-face consistency are checked by the pipeline against built geometry.
        try:
            attachment_placements_from_answer(answer)
        except AttachmentPlacementError as invalid:
            raise ValueError(f"{answer_type}: {invalid}") from invalid
        return tuple(copy.deepcopy(dict(entry)) for entry in answer)
    if answer_type == ANSWER_LOCATION_VALUE:
        if not isinstance(answer, Mapping):
            raise ValueError(f"{answer_type} requires a mapping of field values (got {answer!r}).")
        return copy.deepcopy(dict(answer))
    if answer_type == ANSWER_MEMBER_POSITION_ATTACHMENTS:
        if not (isinstance(answer, (tuple, list)) and len(answer) == 3):
            raise ValueError(f"{answer_type} requires (member_marks, position, attachments) (got {answer!r}).")
        marks, position, attachments = answer
        return (
            _validate_payload(ANSWER_MEMBER_SELECTION, marks),
            _validate_payload(ANSWER_POSITION_VALUE, position),
            _validate_payload(ANSWER_ATTACHMENTS_VALUE, attachments),
        )
    if answer_type == ANSWER_FIELD_DECISION:
        if not (isinstance(answer, (tuple, list)) and len(answer) == 3):
            raise ValueError(f"{answer_type} requires (field, action, value) (got {answer!r}).")
        field, action, value = answer
        if not isinstance(field, str) or field not in ENGINEERING_FIELDS:
            raise ValueError(
                f"{answer_type} field must be one of {list(ENGINEERING_FIELDS)} (got {field!r})."
            )
        if action not in FIELD_DECISION_ACTIONS:
            raise ValueError(f"{answer_type} action must be one of {list(FIELD_DECISION_ACTIONS)} (got {action!r}).")
        if action == FIELD_DECISION_SUPPLY and value is None:
            raise ValueError(f"{answer_type} action 'supply' requires a value.")
        return (field, action, copy.deepcopy(value))
    if answer_type == ANSWER_MEMBER_REVIEW_VALUES:
        return _validate_member_review_values(answer)
    if answer_type == ANSWER_BOLT_CALLOUT_VALUE:
        specification = bolt_specification_from_answer(answer)
        return {
            "source_callout": specification.source_callout,
            "quantity": specification.quantity,
            "nominal_size": specification.nominal_size,
            "grade_token": specification.grade_token,
            "source_binding": specification.source_address.as_mapping(),
        }
    raise ValueError(f"unknown answer_type {answer_type!r}.")


def _validate_member_review_values(answer: Any) -> dict[str, dict[str, Any]]:
    """Shape-only validation of one MEMBER_REVIEW_VALUES payload. Copies; derives nothing.

    Every rejection here is a REFUSAL TO RECORD, never a repair: a mark is not trimmed
    into a match, a missing length is not defaulted, a status is not upgraded, and a
    number is not coerced from a string. `bool` is rejected explicitly because Python
    makes it an `int` subclass, so `True` would otherwise be stored as a length of 1.

    What this function canNOT check is whether a mark is one of THIS connection's
    members — it has no package. `build_resolved_supplement` holds that line, against
    the same marks the task was generated from.
    """
    if not isinstance(answer, Mapping) or not answer:
        raise ValueError(
            f"{ANSWER_MEMBER_REVIEW_VALUES} requires a non-empty mapping of member mark to "
            f"{{'status', 'length_mm'}} (got {answer!r})."
        )
    reviewed: dict[str, dict[str, Any]] = {}
    for mark, entry in answer.items():
        if not isinstance(mark, str) or not mark.strip():
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} requires non-empty member marks as keys "
                f"(got {mark!r})."
            )
        if not isinstance(entry, Mapping):
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} entry for {mark!r} must be a mapping with "
                f"'status' and 'length_mm' (got {entry!r})."
            )
        status = entry.get("status")
        if status != MEMBER_REVIEW_STATUS_CONFIRMED:
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} entry for {mark!r} must state status "
                f"{MEMBER_REVIEW_STATUS_CONFIRMED!r} — the only member review_status this answer "
                f"records (got {status!r}). A member is confirmed by a human or it is not; "
                "'approved' is the connection-review vocabulary and is refused here."
            )
        length_mm = entry.get("length_mm")
        if isinstance(length_mm, bool) or not isinstance(length_mm, (int, float)):
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} entry for {mark!r} requires an explicit numeric "
                f"length_mm (got {length_mm!r}). A length is never derived from a scale, a section "
                "depth, a page size, a quantity, a grid spacing, a catalogue weight or any other "
                "proxy, and is never inferred by the AI."
            )
        if length_mm <= 0:
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} entry for {mark!r} requires a length_mm greater "
                f"than zero (got {length_mm!r})."
            )
        reviewed[mark] = {"status": MEMBER_REVIEW_STATUS_CONFIRMED, "length_mm": float(length_mm)}
    return reviewed


def apply_human_resolution(
    package: ExceptionResolutionPackage, resolution: HumanResolution,
) -> ExceptionResolutionPackage:
    """
    Records one human answer: returns a NEW package in which exactly the
    addressed task is RESOLVED and carries the resolution; every other
    task is the same object. An unknown task_id, an already-resolved
    task, a resolution whose task_type does not match the addressed
    task's, or a payload that does not match the task's answer_type are
    programming errors and raise. The task_type check is what makes a
    REPLAY safe: task ids are positional, so a rebuilt task whose id now
    names a different question is refused rather than answered by another
    task's resolution. Nothing here changes any gate outcome and nothing
    is mutated.
    """
    if not isinstance(resolution, HumanResolution):
        raise TypeError(f"resolution must be a HumanResolution (got {type(resolution).__name__}).")
    target = None
    for group in package.connection_tasks:
        for task in group.tasks:
            if task.task_id == resolution.task_id:
                target = task
                break
        if target is not None:
            break
    if target is None:
        raise ValueError(f"No task has task_id {resolution.task_id!r}.")
    if target.status != STATUS_OPEN:
        raise ValueError(f"Task {target.task_id!r} is already {target.status}; a task is resolved once.")
    # The recorded answer carries the task type it was given FOR (HumanResolution.task_type is
    # part of what a human answered, and J22 persists it verbatim). Task ids are assigned by
    # POSITION — `f"{package_id}-T{index:02d}"` over the rebuilt task list — so a rebuilt task
    # whose id now names a DIFFERENT question must be refused rather than answered by another
    # task's resolution. The answer_type check below cannot catch that on its own: two different
    # questions can share one answer shape (several tasks take ANSWER_ACKNOWLEDGMENT).
    if resolution.task_type != target.task_type:
        raise ValueError(
            f"Task {target.task_id!r} is {target.task_type!r}; the resolution records task type "
            f"{resolution.task_type!r}. A recorded answer is replayed only onto the task it was "
            "given for — a rebuilt task that now names a different question is refused."
        )
    if resolution.answer_type != target.answer_type:
        raise ValueError(
            f"Task {target.task_id!r} ({target.task_type}) requires answer_type "
            f"{target.answer_type!r}, got {resolution.answer_type!r}."
        )
    validated = _validate_payload(target.answer_type, resolution.answer)
    if target.answer_type in (
            ANSWER_MEMBER_HOLE_GROUP_VALUE, ANSWER_ATTACHMENT_PLACEMENT_VALUE,
            ANSWER_COMPONENT_PLACEMENTS_VALUE):
        if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
            raise ValueError(
                f"{target.answer_type} requires the resolution's own source evidence; a "
                "reviewed geometry statement is never recorded unsupported.")
    stored = HumanResolution(
        task_id=resolution.task_id,
        task_type=target.task_type,
        answer_type=resolution.answer_type,
        answer=validated,
        evidence=resolution.evidence,
    )
    replaced = replace(target, status=STATUS_RESOLVED, resolution=stored)
    new_groups: list[ConnectionExceptionTasks] = []
    for group in package.connection_tasks:
        if any(t.task_id == target.task_id for t in group.tasks):
            group = replace(
                group, tasks=tuple(replaced if t.task_id == target.task_id else t for t in group.tasks),
            )
        new_groups.append(group)
    return replace(
        package,
        connection_tasks=tuple(new_groups),
        open_task_count=package.open_task_count - 1,
        summary=package.summary + (f"{target.task_id}: RESOLVED ({target.task_type}).",),
    )


# --------------------------------------------------------------------------------------
# Resolutions -> the existing 7W supplement (the one correction representation)
# --------------------------------------------------------------------------------------
_SUPPLIED_FIELD_BY_ANSWER = {
    ANSWER_MEMBER_SELECTION: "connected_member_marks",
    ANSWER_CONNECTION_TYPE_VALUE: "connection_type",
    ANSWER_WELDED_JOINT_VALUE: "welded_joint",
    ANSWER_POSITION_VALUE: "position",
    ANSWER_PLATE_VALUE: "plate",
    ANSWER_HOLES_VALUE: "holes",
    ANSWER_LOCATION_VALUE: "location",
    ANSWER_ATTACHMENTS_VALUE: "attachments",
    ANSWER_ATTACHMENT_PLACEMENT_VALUE: "attachment_placements",
    ANSWER_MATERIAL_VALUE: "material",
}


def build_resolved_supplement(
    package: ConnectionReviewPackage,
    resolutions: Sequence[HumanResolution],
) -> ConnectionReviewSupplement:
    """
    Writes the human answers onto the EXISTING 7W supplement semantics
    and returns the resulting ConnectionReviewSupplement (a new object;
    `package` is never mutated). This is the entire correction path —
    7AC defines no second correction representation.

    The caller then applies it through the existing mechanism
    (7X update_candidate_supplement / create_review_package) and
    re-runs 7AA/7AB; the 7V/7R/7Z gates re-decide everything. Answers
    are applied in the order given (a later answer to the same field
    overrides an earlier one). Pure confirmations and acknowledgments
    (AUTOMATION_CONFIRMATION, ACKNOWLEDGMENT) change no supplement
    field. A connection-identity answer sets supplement.connection_id
    — an identifier, not an engineering field, so it carries no
    provenance label (7W's documented contract) and takes no part in
    the confirm/supply conflict rule. The existing conflict rule is
    honoured, never bypassed:
    confirming a field drops a supplied value for it, and supplying a
    field drops its confirmation — the ambiguous both-states is never
    produced here.
    """
    if not isinstance(package, ConnectionReviewPackage):
        raise TypeError(f"package must be a ConnectionReviewPackage (got {type(package).__name__}).")
    base = copy.deepcopy(package.supplement)
    confirmed = set(base.confirmed_ai_fields)
    updates: dict[str, Any] = {}
    member_review_answer: dict[str, dict[str, Any]] | None = None
    supplied: dict[str, Any] = {
        "connected_member_marks": base.connected_member_marks,
        "connection_type": base.connection_type,
        "welded_joint": base.welded_joint,
        "position": base.position,
        "plate": base.plate,
        "holes": base.holes,
        "location": base.location,
        "attachments": base.attachments,
        "attachment_placements": base.attachment_placements,
        "material": base.material,
    }

    for resolution in resolutions:
        answer_type, answer = resolution.answer_type, resolution.answer
        if answer_type == ANSWER_APPROVE_REVIEW:
            updates["review_status"] = REVIEW_STATUS_APPROVED
        elif answer_type == ANSWER_CONFIRMED_FIELDS:
            for field in answer:
                confirmed.add(field)
                supplied[field] = None  # confirming means accepting the AI value; never both states
        elif answer_type == ANSWER_FIELD_DECISION:
            field, action, value = answer
            if action == FIELD_DECISION_CONFIRM_AI:
                confirmed.add(field)
                supplied[field] = None
            elif action == FIELD_DECISION_SUPPLY:
                confirmed.discard(field)
                supplied[field] = copy.deepcopy(value)
            else:  # FIELD_DECISION_CLEAR
                confirmed.discard(field)
                supplied[field] = None
        elif answer_type == ANSWER_MEMBER_POSITION_ATTACHMENTS:
            marks, position, attachments = answer
            # Supplying a field drops any confirmation of it — the documented conflict rule.
            # An explicit selection is never left carrying a confirmation of the AI value.
            for field in ("connected_member_marks", "position", "attachments"):
                confirmed.discard(field)
            supplied["connected_member_marks"] = list(marks)
            supplied["position"] = position
            supplied["attachments"] = [dict(a) for a in attachments]
        elif answer_type == ANSWER_CONNECTION_IDENTITY:
            # Identity is an identifier, not an engineering field: no provenance label and no
            # conflict-rule participation (there is no confirm path for it — the AI never
            # supplies one).
            updates["connection_id"] = copy.deepcopy(answer)
        elif answer_type == ANSWER_MEMBER_REVIEW_VALUES:
            # MEMBER-LEVEL REVIEWED VALUES. Unlike connection identity these DO carry
            # provenance — they are engineering content and a human supplied them — and 7W
            # assigns it from the supplement's own non-empty mappings, so nothing is labelled
            # here. They take no part in the confirm/supply conflict rule for the same reason
            # identity does not: there is no AI value to confirm, so the ambiguous
            # both-states this rule prevents cannot arise.
            #
            # HELD, NOT APPLIED. Membership is checked against the FINAL member set, after
            # every answer in this submission has been read — see below for why.
            member_review_answer = answer
        elif answer_type == ANSWER_PLATE_VALUE:
            # PLATE DIMENSIONS *AND* OPTIONAL EXPLICIT IDENTITY. The dimensions keep
            # their existing `plate` supplement field unchanged; the two identity keys
            # are split out and written to their own fields. They are engineering
            # statements a human owns, so — unlike connection identity — they carry
            # HUMAN_SUPPLEMENTED provenance (connection_review_package assigns it from
            # the supplement's own non-empty fields). A key that is absent stays absent
            # in the supplement; nothing is inferred from matching dimensions.
            #
            # SOURCE EVIDENCE IS REQUIRED. This is the one answer where a piece mark
            # can enter the record, so a resolution that states one without saying
            # where the reviewer read it is refused rather than recorded unsupported.
            plate_answer = copy.deepcopy(dict(answer))
            plate_mark = plate_answer.pop("plate_mark", None)
            owner_mark = plate_answer.pop("hole_pattern_owner_mark", None)
            # N1 — the reviewed orientation is split out like the identity keys: it is a
            # human statement about the plate member, not a plate DIMENSION, so it never
            # travels inside the `plate` mapping the CAD adapter reshapes.
            plate_orientation = plate_answer.pop("plate_orientation", None)
            if plate_orientation is not None and plate_mark is None:
                raise ValueError(
                    f"{ANSWER_PLATE_VALUE} plate_orientation requires plate_mark; the "
                    "orientation is never recorded against an inferred plate.")
            if plate_orientation is not None:
                connection_members = _reviewable_member_marks(package)
                if plate_mark not in connection_members:
                    raise ValueError(
                        f"{ANSWER_PLATE_VALUE} plate_orientation names plate_mark "
                        f"{plate_mark!r}, which is not a member of this connection "
                        f"({list(connection_members)!r}); the orientation is never recorded "
                        "against a member the connection does not join."
                    )
            if plate_mark is not None or owner_mark is not None \
                    or plate_orientation is not None:
                if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
                    raise ValueError(
                        f"{ANSWER_PLATE_VALUE} supplies an explicit plate mark, hole-pattern "
                        "owner mark or plate orientation but no source evidence; plate "
                        "identity, hole ownership and orientation are recorded only from an "
                        "explicit review answer backed by source evidence."
                    )
                if plate_mark is not None:
                    updates["plate_mark"] = plate_mark
                if owner_mark is not None:
                    updates["hole_pattern_owner_mark"] = owner_mark
                if plate_orientation is not None:
                    updates["plate_orientation"] = plate_orientation
            supplied["plate"] = plate_answer
        elif answer_type == ANSWER_HOLES_VALUE:
            # HOLE DIMENSIONS *AND* OPTIONAL EXPLICIT CENTRES. The count/diameter/
            # spacings keep their existing `holes` supplement field; a present
            # `centres` key is split out into its own reviewed field so it can
            # never be mistaken for a symmetric spacing. A centre set is a human
            # engineering statement, so — exactly like plate identity — it must
            # carry the resolution's OWN source evidence.
            holes_answer = copy.deepcopy(dict(answer))
            centres = holes_answer.pop("centres", None)
            # The SOURCE BINDING travels with the located feature but is NOT a hole dimension:
            # it is removed here so `holes` keeps exactly {quantity, diameter_mm, spacing}. The
            # binding is validated at the 7AD rerun (where the connection's recorded address and
            # the server's source hash are available), so it is never written onto the
            # supplement as if it were a reviewed hole value.
            source_binding = holes_answer.pop("source_binding", None)
            if source_binding is not None and centres is None:
                raise HoleFeatureBindingRefused(
                    (HOLE_BINDING_MALFORMED,),
                    f"{ANSWER_HOLES_VALUE} supplies a {BINDING_KEY} but no explicit hole "
                    "centres; a source binding is a statement about a LOCATED feature and "
                    "cannot be recorded without one",
                )
            if centres is not None:
                if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
                    raise ValueError(
                        f"{ANSWER_HOLES_VALUE} supplies explicit hole centres but no source "
                        "evidence; a reviewed hole placement is recorded only from an explicit "
                        "review answer backed by source evidence."
                    )
                updates["plate_hole_centres"] = tuple(
                    (float(pair[0]), float(pair[1])) for pair in centres
                )
            supplied["holes"] = holes_answer
        elif answer_type == ANSWER_BOLT_CALLOUT_VALUE:
            # M5A — a reviewed BOLT CALL-OUT. It is source evidence, never hardware and never
            # a hole; it requires the reviewer's own evidence and is appended to the
            # supplement's reviewed specifications.
            if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
                raise ValueError(
                    f"{ANSWER_BOLT_CALLOUT_VALUE} requires the resolution's own source "
                    "evidence; a reviewed bolt call-out is never recorded unsupported.")
            specification = bolt_specification_from_answer(answer)
            existing = tuple(
                updates.get("reviewed_bolt_specifications")
                or base.reviewed_bolt_specifications or ())
            updates["reviewed_bolt_specifications"] = existing + (specification,)
        elif answer_type in _SUPPLIED_FIELD_BY_ANSWER:
            field = _SUPPLIED_FIELD_BY_ANSWER[answer_type]
            # Supplying a field drops any confirmation of it (the documented conflict rule),
            # so an explicit SELECT_MEMBER answer cannot coexist with a confirmation of the
            # AI's member set.
            confirmed.discard(field)
            if field == "attachments":
                supplied[field] = [dict(a) for a in answer]
            elif field == "attachment_placements":
                supplied[field] = [dict(a) for a in answer]
            elif field == "connected_member_marks":
                supplied[field] = list(answer)
            elif field in ("position", "connection_type"):
                supplied[field] = copy.deepcopy(answer)  # the reviewed string, verbatim
            elif field == "welded_joint":
                supplied[field] = copy.deepcopy(dict(answer))
            elif field == "material":
                supplied[field] = copy.deepcopy(answer)  # the material designation, verbatim
            else:
                supplied[field] = copy.deepcopy(dict(answer))
        elif answer_type == ANSWER_COMPONENT_PLACEMENTS_VALUE:
            # M8B — the reviewed component placements are an ASSEMBLY record, not a
            # connection supplement field. The answer stays on the HumanResolution/task
            # and is replayed by the workflow; it changes no connection field or gate.
            if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
                raise ValueError(
                    f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} requires the resolution's own "
                    "source evidence; a reviewed placement is never recorded unsupported.")
            continue
        elif answer_type == ANSWER_MEMBER_HOLE_GROUP_VALUE:
            # A separate part-detail review, not a connection supplement field. Its
            # exact answer stays on the HumanResolution/task and is carried to dispatch
            # by the workflow; it changes no connection field and no gate outcome.
            if not isinstance(resolution.evidence, str) or not resolution.evidence.strip():
                raise ValueError(
                    f"{ANSWER_MEMBER_HOLE_GROUP_VALUE} requires the resolution's own source "
                    "evidence; a reviewed member-hole group is never recorded unsupported.")
            continue
        elif answer_type in (ANSWER_AUTOMATION_CONFIRMATION, ANSWER_ACKNOWLEDGMENT):
            continue  # no supplement change; the pipeline re-run decides
        else:
            raise ValueError(f"unknown answer_type {answer_type!r}.")

    # MEMBER REVIEW MEMBERSHIP, checked once the whole submission has been read.
    #
    # Checked HERE rather than inside the loop because a reviewer may correct the
    # connection's members in the SAME submission (ANSWER_MEMBER_POSITION_ATTACHMENTS
    # supplies connected_member_marks), and a member review written against the members the
    # connection joined before that correction would be answering a question whose subject
    # the reviewer has just changed.
    #
    # The accepted set is a UNION, and both halves are the connection's own: the marks the
    # AI's reading named (which is exactly what the member task OFFERED, its
    # allowed_choices), and the marks this submission settles on. A union rather than the
    # final set alone because a reviewer who restates the members has not thereby
    # invalidated a review written against the reading they were shown — and a reviewed
    # value for a mark the connection ends up not joining is never applied anyway, since
    # the seam is driven by the connection's own member list.
    #
    # Nothing earlier can check this: `_validate_payload` sees only the answer and
    # `apply_human_resolution` sees only the tasks. This function holds the package.
    if member_review_answer is not None:
        # The accepted set is the UNION of the AI's reading and the member set this
        # submission settles on, exactly as the comment above states: a reviewer who
        # restates the members has not invalidated a review written against the reading
        # they were shown. The supplied set alone is NOT enough — an explicit SELECT_MEMBER
        # correction often drops an AI candidate, and the member-review answer for that
        # candidate must still be judged against the marks the task offered.
        reviewable = tuple(dict.fromkeys(
            tuple(supplied.get("connected_member_marks") or ())
            + tuple(package.extraction.connected_member_references or ())
        ))
        unknown = sorted(mark for mark in member_review_answer if mark not in set(reviewable))
        if unknown:
            raise ValueError(
                f"{ANSWER_MEMBER_REVIEW_VALUES} names member mark(s) {unknown} that are not "
                f"members of this connection ({sorted(str(m) for m in reviewable)}); a member "
                "the connection does not join is not this connection's to review, and the value "
                "is refused rather than recorded against a member the task never offered."
            )
        updates["member_statuses"] = {
            mark: entry["status"] for mark, entry in member_review_answer.items()
        }
        updates["member_lengths"] = {
            mark: entry["length_mm"] for mark, entry in member_review_answer.items()
        }

    updates["confirmed_ai_fields"] = frozenset(confirmed)
    for field, value in supplied.items():
        # None clears the reviewer's supplied value explicitly — confirming a field or dropping both
        # sides of a conflict must remove the supplied value, never leave it to clash again in 7W.
        updates[field] = value
    return replace(base, **updates)
