"""
Milestone 7AA — the automation pipeline: the single orchestration seam
connecting the existing reviewed-connection assembly (7O) and
validation gate (7R) to the 7Z automation gate, so that 7Z ALWAYS
receives genuine validation evidence produced by the existing
validation path — never a value the caller invented or guessed:

    ConnectionReviewPackage (already reviewed)
            |
    build_reviewed_connection_specification()      (7W -> 7V specification, unchanged)
            |
    7D real_connection_to_validated_connection()   (existing adapter, unchanged)
    7J real_connection_location_to_connection_location()
    7N reviewed_connection_detail_to_attachments()
            |
    7AA scope: exactly two connected members  -> 7O/7R (unchanged);
    three or more connected members           -> 7AV's multi-member path
       (multi_member_connection.py — the per-member generalization of 7O/7R)
    7A real_member_to_validated_member() + generate_geometry() + 7I place_member_geometry()
            |
    build_reviewed_two_member_connection_assembly()   (7O, unchanged)
    build_reviewed_multi_member_connection_assembly() (7AV, new, beside 7O)
            |
    validate_reviewed_connection_assembly()           (7R, unchanged — composes 7P and 7Q)
    validate_multi_member_connection_assembly()       (7AV, new, beside 7R)
            |
    evaluate_automation_gate(package, validation_passed=<validation outcome>)   (7Z, unchanged)
            |
    AutomationPipelineResult — AUTO / CONFIRM / REVIEW is decided by 7Z, never by this module

HARD RULES:

  - 7Z REMAINS THE FINAL DECISION. This module never writes
    `if validation_passed: AUTO` and never inspects the gate's
    outcome beyond returning it. There is exactly one call to
    evaluate_automation_gate() and exactly one source of
    `validation_passed`: whether validate_reviewed_connection_assembly()
    (7R) actually returned. The pipeline's public API takes NO
    validation_passed parameter — the caller cannot inject one.
  - NOTHING IS WEAKENED, BYPASSED OR REPLACED. Every check runs
    exactly as its owning module implements it; a
    GeometryValidationError from any layer (7D/7J/7N/7A/7I/7O/7R)
    propagates into the result as a preserved failure, and 7Z is then
    called with validation_passed=False. It is never caught and
    converted into a successful validation, and 7R is never
    substituted with a simplified check.
  - FAILURE INFORMATION IS PRESERVED FOR THE UI. A failure records
    (a) the stage that rejected the connection — a stable string
    naming the existing layer (7D_CONNECTION, 7J_LOCATION,
    7N_ATTACHMENT, 7A_MEMBER, 7O_ASSEMBLY, 7R_VALIDATION) or one of
    this module's own two context stages (7AA_SCOPE,
    7AA_MEMBER_CONTEXT); (b) the error_code — the existing exception
    type's own stable name (e.g. "GeometryValidationError"; the
    existing error type carries no code field, so its class name is
    reused, never a parallel vocabulary), or
    AUTOMATION_PIPELINE_INPUT_GAP for the two context stages, which
    are input-context gaps, not engineering findings; (c) the
    message — the existing exception's text, verbatim.
  - NO SECOND COMPLETENESS DEFINITION. The pipeline builds the
    specification via 7W's builder and lets 7D/7J/7N/7O/7R reject
    whatever they reject, in their own words; it never pre-checks the
    7V completeness result or the 7Z report to skip or change a step.
    An incomplete connection fails at the first existing adapter that
    requires the missing field — before any assembly exists.
  - NO ENGINEERING JUDGMENT HERE. The two context stages state only
    this pipeline's own input contract: a connection names two
    members (7O) or three or more (7AV's multi-member path); one or
    zero connected members can be assembled by neither, and nothing
    is inferred, dropped or re-paired to make a connection fit a
    path. The caller must supply the member rows, placements and
    section matcher (this milestone adds no database, so member
    context is an explicit input). "reviewed" status, AI confidence,
    or a passing gate NEVER stand in for geometric validation: if the
    assembly cannot be built or validation rejects,
    validation_passed is False and 7Z cannot return AUTO.
  - DETERMINISTIC, READ-ONLY, NO I/O. No database, no network, no
    Claude, no API route, no file writes, no Supabase, no FastAPI, no
    AI-extraction import. The package and every supplied mapping are
    never mutated; repeated calls return equal results.

BOUNDARY: a successful pipeline result means only that the reviewed
connection's assembly passed the existing geometric consistency gates
and that 7Z then decided AUTO/CONFIRM/REVIEW on that genuine evidence.
It is NOT engineering approval, structural adequacy, code compliance
or fabrication readiness (see 7R's and 7Z's own scope statements).
"""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.assembly_membership import ASSEMBLY_MEMBERSHIP_EXPLICIT
from app.cad_engine.assembly_schedule import AssemblySchedule
from app.cad_engine.automation_gate import AutomationGateResult, evaluate_automation_gate
from app.cad_engine.connection_location import (
    ConnectionLocation,
    real_connection_location_to_connection_location,
)
from app.cad_engine.connection_review_package import (
    ConnectionReviewPackage,
    build_reviewed_connection_specification,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import MemberPlacement, place_member_geometry
from app.cad_engine.plate_joint_readiness import (
    JointDecisionRead,
    is_plate_family,
    joint_readiness,
    plate_marks_in_connection,
)
from app.cad_engine.real_connection_adapter import real_connection_to_validated_connection
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.reviewed_connection_assembly import (
    ReviewedTwoMemberConnectionAssembly,
    build_reviewed_two_member_connection_assembly,
)
from app.cad_engine.reviewed_connection_attachment import reviewed_connection_detail_to_attachments
from app.cad_engine.reviewed_connection_specification import (
    GEOMETRY_PATH_BY_CONNECTION_TYPE,
    PLATE_ORIENTATION_FACE,
    REVIEWED_CONNECTION_TYPES,
    ReviewedConnectionSpecification,
)
from app.cad_engine.attachment_placement import (
    ATTACHMENT_PLACEMENT_TOLERANCE_MM,
    ATTACHMENT_ROTATION_TOLERANCE_DEG,
    AttachmentPlacement,
    AttachmentPlacementError,
    attachment_placements_from_answer,
    validate_attachment_placements,
)
from app.cad_engine.attachment_placement_geometry import (
    DerivedConnectionTransform,
    derive_connection_transform_from_placements,
    validate_attachment_placements_against_geometry,
)
from app.cad_engine.reviewed_connection_validation_gate import (
    ReviewedConnectionValidationResult,
    validate_reviewed_connection_assembly,
)
from app.cad_engine.multi_member_connection import (
    ReviewedMultiMemberConnectionAssembly,
    MultiMemberValidationResult,
    build_reviewed_multi_member_connection_assembly,
    validate_multi_member_connection_assembly,
)

__all__ = [
    "PIPELINE_STAGE_CONNECTION", "PIPELINE_STAGE_LOCATION", "PIPELINE_STAGE_ATTACHMENTS",
    "PIPELINE_STAGE_SCOPE", "PIPELINE_STAGE_CONNECTION_TYPE",
    "PIPELINE_STAGE_MEMBER_CONTEXT", "PIPELINE_STAGE_MEMBER",
    "PIPELINE_STAGE_ASSEMBLY", "PIPELINE_STAGE_VALIDATION",
    "PIPELINE_STAGE_MULTI_ASSEMBLY", "PIPELINE_STAGE_MULTI_VALIDATION", "PIPELINE_STAGES",
    "PIPELINE_GAP_ERROR_CODE", "ATTACHMENT_PLACEMENT_ERROR_CODE",
    "REFERENCE_SOURCE_LIVE_SUPABASE", "REFERENCE_SOURCE_KINDS",
    "REFERENCE_IDENTITY_UNVERSIONED", "REFERENCE_IDENTITY_STATUSES",
    "ReferenceDataIdentity", "capture_reference_identity", "reference_data_projection",
    "AutomationValidationFailure", "AutomationPipelineResult",
    "evaluate_reviewed_connection_for_automation",
    "assembly_membership_failure",
]

# Where a failure happened. Each stage names an existing layer, in pipeline order; the two 7AA_*
# stages are this module's own input-contract statements (not engineering findings), and the two
# 7AV_* stages are 7AV's own multi-member counterpart layers (milestone 7AV, which generalize
# 7O/7R's checks to 3+ members — see multi_member_connection.py).
PIPELINE_STAGE_CONNECTION = "7D_CONNECTION"
PIPELINE_STAGE_LOCATION = "7J_LOCATION"
PIPELINE_STAGE_ATTACHMENTS = "7N_ATTACHMENT"
PIPELINE_STAGE_SCOPE = "7AA_SCOPE"
#: M47 — the reviewed connection/joint type. The captured generic descriptor is never a
#: reviewed type; a missing type or a type with no compatible geometry implementation blocks
#: here, before any plate/hole/attachment geometry is built.
PIPELINE_STAGE_CONNECTION_TYPE = "7AA_CONNECTION_TYPE"
PIPELINE_STAGE_MEMBER_CONTEXT = "7AA_MEMBER_CONTEXT"
#: J63J3 — the plate-joint gate. It runs BEFORE any geometry is placed: a connection that joins a
#: plate to a carrier is a plate joint, and its joint must be DECIDED first.
PIPELINE_STAGE_PLATE_JOINT = "7AA_PLATE_JOINT"
PIPELINE_STAGE_MEMBER = "7A_MEMBER"
PIPELINE_STAGE_ASSEMBLY = "7O_ASSEMBLY"
PIPELINE_STAGE_VALIDATION = "7R_VALIDATION"
PIPELINE_STAGE_MULTI_ASSEMBLY = "7AV_MULTI_ASSEMBLY"
PIPELINE_STAGE_MULTI_VALIDATION = "7AV_MULTI_VALIDATION"
PIPELINE_STAGES = (
    PIPELINE_STAGE_CONNECTION, PIPELINE_STAGE_LOCATION, PIPELINE_STAGE_ATTACHMENTS,
    PIPELINE_STAGE_SCOPE, PIPELINE_STAGE_CONNECTION_TYPE, PIPELINE_STAGE_MEMBER_CONTEXT,
    PIPELINE_STAGE_PLATE_JOINT,
    PIPELINE_STAGE_MEMBER, PIPELINE_STAGE_ASSEMBLY, PIPELINE_STAGE_VALIDATION,
    PIPELINE_STAGE_MULTI_ASSEMBLY, PIPELINE_STAGE_MULTI_VALIDATION,
)

# error_code for the two 7AA_* stages: an input-context gap in THIS pipeline's call, never an
# engineering finding about the connection itself.
PIPELINE_GAP_ERROR_CODE = "AUTOMATION_PIPELINE_INPUT_GAP"
#: M59 — the reviewed attachment placement is missing, incomplete, or inconsistent with
#: the actual member/plate geometry. This is a stated input/geometry finding, never a
#: repair: the pipeline stops before drawing generation and names what is unresolved.
ATTACHMENT_PLACEMENT_ERROR_CODE = "ATTACHMENT_PLACEMENT_INVALID"

# ---------------------------------------------------------------------------
# Reference-data identity — the CAD chain's own record of WHICH reference
# dataset a run's section lookups consulted, and whether that dataset is
# formally versioned. This is provenance OF THE REFERENCE DATA, never of a
# member and never a section decision: nothing in this module, and nothing
# downstream, may read it when deciding what a token means.
#
# The vocabulary is a closed set of plain constants, the same convention as
# the matcher's own RESOLUTION_*/SOURCE_*/IDENTITY_* sets: no ranking, no
# default, and an unrecognised value cannot be constructed. The two spellings
# below are COPIED from app/engineering_data/section_matcher.py, deliberately
# not imported — that module reaches app.supabase_client -> app.config, which
# reads os.environ at import time, so importing it would make every CAD module
# unusable without a configured environment (the same reason
# real_member_adapter.py copies RESOLUTION_EXACT). tests/
# test_real_world_reference_identity_persistence.py asserts the two spellings
# are the same value, so they cannot drift apart silently.
# ---------------------------------------------------------------------------
REFERENCE_SOURCE_LIVE_SUPABASE = "LIVE_SUPABASE"
REFERENCE_SOURCE_KINDS = (REFERENCE_SOURCE_LIVE_SUPABASE,)

# The FORMAL status of the dataset. The live steel_sections table has never had
# a catalogue version declared for it, and no content digest makes one exist, so
# UNVERSIONED is the only status there is today. A formally versioned dataset
# would be a NEW status added here together with the field that carries its
# version — never a value smuggled into this one.
REFERENCE_IDENTITY_UNVERSIONED = "UNVERSIONED"
REFERENCE_IDENTITY_STATUSES = (REFERENCE_IDENTITY_UNVERSIONED,)


def _is_sha256_hex(value) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


@dataclass(frozen=True)
class ReferenceDataIdentity:
    """
    WHICH reference dataset a run consulted, in this chain's own words.

    `source_kind`  REFERENCE_SOURCE_LIVE_SUPABASE today.

    `identity_status`  the FORMAL status of that dataset:
        REFERENCE_IDENTITY_UNVERSIONED — no catalogue version has been
        declared for it. This is a complete, honest statement, and it is the
        reason this record exists: it is what keeps "provenance exists and the
        source is formally unversioned" (this record, with this status) from
        being the same value as "no reference provenance exists" (no record at
        all — `None`).

    `reference_data_digest`  the digest of the exact reference rows the
        matcher observed. A CONTENT FINGERPRINT, not a version, not an
        approval, and never to be called a catalogue version. Kept in its own
        field so stable content can never be mistaken for a declared version.
        None means no digest was recorded, which is not the same as UNVERSIONED.

    Frozen, and with no methods: a value to be read, never something that can
    be called to change a decision.
    """
    source_kind: str
    identity_status: str
    reference_data_digest: str | None = None

    def __post_init__(self):
        if self.source_kind not in REFERENCE_SOURCE_KINDS:
            raise ValueError(
                f"source_kind must be exactly one of {list(REFERENCE_SOURCE_KINDS)} "
                f"(got {self.source_kind!r}); there is no default source and no reference "
                "dataset this chain does not know may be recorded."
            )
        if self.identity_status not in REFERENCE_IDENTITY_STATUSES:
            raise ValueError(
                f"identity_status must be exactly one of {list(REFERENCE_IDENTITY_STATUSES)} "
                f"(got {self.identity_status!r}). A declared catalogue version is a new status "
                "added to REFERENCE_IDENTITY_STATUSES together with the field that carries it — "
                "never a value smuggled into an existing status, and never a digest standing in "
                "for a version."
            )
        if self.reference_data_digest is not None and not _is_sha256_hex(self.reference_data_digest):
            raise ValueError(
                "reference_data_digest must be a lowercase sha256 hex digest "
                f"(got {self.reference_data_digest!r})."
            )


def capture_reference_identity(section_matcher: object) -> ReferenceDataIdentity | None:
    """
    The reference identity the supplied section matcher declares, as this
    chain's own frozen record — or None when the matcher declares none.

    THIS IS THE SMALLEST UPSTREAM EXTENSION, and it happens exactly here,
    where the genuine matcher is still in hand: the three values are read
    verbatim from the matcher's own identity object and never reconstructed
    from a digest string anywhere downstream. A matcher that declares no
    `reference_identity` (the local in-process catalogue, a fake, or no
    matcher at all) yields None — absence is recorded as absence, never filled
    in with a default identity.

    A declared identity this chain cannot honestly record — an unknown
    source_kind or identity_status, or a malformed digest — raises, because
    silently dropping it would report "no provenance" for a run that has some,
    and silently accepting it would put a value in the deliverable that the
    chain does not understand.
    """
    identity = getattr(section_matcher, "reference_identity", None)
    if identity is None:
        return None
    return ReferenceDataIdentity(
        source_kind=getattr(identity, "source_kind", None),
        identity_status=getattr(identity, "identity_status", None),
        reference_data_digest=getattr(identity, "reference_data_digest", None),
    )


def reference_data_projection(identity: ReferenceDataIdentity | None) -> dict | None:
    """
    The deterministic serialisable projection of a recorded reference identity,
    or None when no identity was recorded. The one projection used by every
    downstream manifest, so the deliverable's shape cannot drift from one
    stage to the next.

    None means NO IDENTITY WAS RECORDED. A recorded UNVERSIONED identity is a
    dict carrying that status, so the two are never the same JSON value.
    """
    if identity is None:
        return None
    return {
        "source_kind": identity.source_kind,
        "identity_status": identity.identity_status,
        "reference_data_digest": identity.reference_data_digest,
    }


@dataclass(frozen=True)
class AutomationValidationFailure:
    """
    One preserved validation failure: `stage` (which existing layer
    rejected the connection), `error_code` (the existing exception
    type's own name, or PIPELINE_GAP_ERROR_CODE), and `message` (the
    existing exception's text, verbatim — nothing reinterpreted).
    """
    stage: str
    error_code: str
    message: str


@dataclass(frozen=True)
class AutomationPipelineResult:
    """
    The complete outcome of one assembly -> validation -> 7Z run
    (two-member connections via 7O/7R; 3+-member connections via
    7AV's multi-member builder/validator — see
    multi_member_connection.py). The final automation decision lives
    ONLY in `automation_gate_result` (7Z's own result).
    `validation_passed` records what the existing validation path
    actually did. `validation_failure` is set exactly when validation
    did not pass. `reviewed_assembly` is present whenever the
    assembly layer succeeded (even if validation then rejected it —
    the assembly existed, the gate failed); `validation_result` only
    when the matching validation layer returned. `specification` is
    always the 7W-built specification. `catalogue_version` is the
    supplied section matcher's own declared catalogue version (the
    local catalogue's CATALOGUE_VERSION), or None when the matcher
    declares none (live/fake matchers) or none was supplied — it is
    provenance of which section catalogue the member geometry inputs
    were resolved from, recorded here so the 7AF drawing manifest can
    identify it. It is NEVER derived from the AI extraction evidence
    and never touches any evidence digest.
    `reference_identity` is the supplied matcher's own declared reference
    identity (source kind, formal identity status and the digest of the rows it
    loaded — see ReferenceDataIdentity), carried verbatim so the whole
    downstream chain can state WHICH reference data a delivered drawing was
    generated from. It is None when the matcher declares none, which is
    recorded as absence and never filled in. It is provenance of the reference
    data only: it decides no section, and no later stage may recompute it or
    present the digest as a catalogue version.
    """
    automation_gate_result: AutomationGateResult
    validation_passed: bool
    validation_failure: AutomationValidationFailure | None
    validation_result: ReviewedConnectionValidationResult | MultiMemberValidationResult | None
    reviewed_assembly: (
        ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly | None
    )
    specification: ReviewedConnectionSpecification
    catalogue_version: str | None = None
    reference_identity: ReferenceDataIdentity | None = None
    #: M59 — the explicit reviewed attachment placements that were checked, or () when
    #: none were supplied/required. The original mappings remain on the specification.
    attachment_placements: tuple[AttachmentPlacement, ...] = ()
    #: M62 — when the placements establish the connection transform (whether or not a
    #: corroborating ConnectionLocation was also supplied), this carries the derived
    #: translation/orientation, its common frame, the exact source placements and the
    #: distinct derived provenance label. None when no placement derived a transform.
    derived_connection_transform: DerivedConnectionTransform | None = None


def _attempt(stage: str, function):
    """Runs one existing layer; returns (value, None) or (None, failure) with the existing error
    preserved verbatim. Only GeometryValidationError (the documented failure mode of every layer
    composed here) is captured — anything else propagates loudly."""
    try:
        return function(), None
    except GeometryValidationError as error:
        return None, AutomationValidationFailure(stage, type(error).__name__, str(error))


def _with_reviewed_member_values(
    row: Mapping[str, object],
    mark: str,
    *,
    reviewed_statuses: Mapping[str, str],
    reviewed_lengths: Mapping[str, float],
    reviewed_plate_orientation: str | None = None,
    plate_mark: str | None = None,
) -> dict[str, object]:
    """A COPY of one member row with this connection's reviewed member values overlaid.

    The MVP member review's whole effect, and deliberately the only one. Pure: no I/O, no
    database, no calculation, and every value it writes is copied verbatim from the
    reviewer's answer — nothing here derives, rounds, scales or fills in anything.

    A mark the reviewer said nothing about gets the row EXACTLY as extraction wrote it:
    an extracted value is never replaced because the reviewed mapping is silent about it,
    and a missing one is never filled in because some other member was reviewed. The
    caller's mapping is never mutated — the row handed to the adapter is a different
    object, so a failure downstream cannot have edited the evidence.

    `reviewed_plate_orientation` (N1) is the reviewed FACE statement, and `plate_mark` is
    the ONE member it names. The value is applied only when this row IS that mark, so no
    caller can apply it to a member the reviewer did not identify; the pipeline's
    applicability check additionally refuses a mark the connection does not join or a
    family that is not a plate.

    It does NOT decide whether the result is usable. `real_member_to_validated_member`
    still refuses a row with no trustworthy length and still refuses a `review_required`
    status, and it remains the only thing that does — so a connection whose members were
    never reviewed behaves exactly as it did before this function existed.
    """
    overlaid = dict(row)
    if mark in reviewed_statuses:
        overlaid["review_status"] = reviewed_statuses[mark]
    if mark in reviewed_lengths:
        overlaid["length_mm"] = reviewed_lengths[mark]
    if reviewed_plate_orientation is not None and plate_mark is not None \
            and mark == plate_mark:
        overlaid["plate_orientation"] = reviewed_plate_orientation
    return overlaid


def _plate_joint_failure(
    marks: Sequence[str],
    rows: Mapping[str, Mapping[str, object]],
    section_matcher: object,
    plate_joint_reader: Callable[[str], JointDecisionRead] | None,
    project_id: str | None = None,
) -> AutomationValidationFailure | None:
    """The plate-joint gate, or None when this connection is not a plate joint or it is decided.

    SCOPE IS READ, NOT DECLARED. Which members are PLATES comes from the CATALOGUE family of each
    member's OWN recorded section, and the connection's own member list supplies the carrier — so
    a mark prefix, a drawing's proximity and a caller's boolean can neither put a connection in
    scope nor take one out. When the connection IS a plate joint:

      * a decision reader that was NOT supplied FAILS CLOSED — an unreadable decision is not a
        decided one, and this pipeline knows a joint is required;
      * each plate's decision is read through that reader and gated by `joint_readiness`, which
        reads the store's own answer (a store that did not answer blocks, and is never an empty
        history);
      * the decision must match THIS connection exactly: this project, this plate mark, and ONE
        of the connection's own carrier candidates. Where the connection names several carriers
        and the decision names none of them, which carrier the plate is joined to is not
        established — and this gate BLOCKS rather than choosing one.

    A resolved decision is a PREREQUISITE only: it supplies no face, no coordinate, no attachment
    and no weld, and nothing here returns a value a geometry stage could consume.
    """
    if section_matcher is None or not marks:
        return None
    member_rows = {mark: rows.get(mark) or {} for mark in marks}
    plates = plate_marks_in_connection(member_rows, section_matcher)
    if not plates:
        return None
    if plate_joint_reader is None:
        return AutomationValidationFailure(
            PIPELINE_STAGE_PLATE_JOINT, PIPELINE_GAP_ERROR_CODE,
            f"this connection joins plate(s) {list(plates)} to a carrier, so a plate-joint "
            "decision is required; no decision reader was supplied, so the decisions could not be "
            "read. An unreadable decision is never treated as a decided one.",
        )
    carriers = [mark for mark in marks if mark not in plates]
    for plate in plates:
        read = plate_joint_reader(plate)
        if not isinstance(read, JointDecisionRead):
            return AutomationValidationFailure(
                PIPELINE_STAGE_PLATE_JOINT, PIPELINE_GAP_ERROR_CODE,
                f"the decision reader returned {type(read).__name__} for plate {plate!r}, not a "
                "read of the decision store; only the store's own answer is authoritative.",
            )
        # The decision must match THIS connection EXACTLY: this project, this plate mark, and one
        # of this connection's own carrier candidates — and the connection names them ALL, so a
        # decision that identifies none of them is never resolved by choosing one here.
        readiness = joint_readiness(plate, read.decisions, store_read=read.store_read,
                                    project_id=project_id, carrier_marks=carriers)
        if readiness.blockers:
            return AutomationValidationFailure(
                PIPELINE_STAGE_PLATE_JOINT, readiness.blockers[0],
                f"plate {plate!r}: {readiness.note}",
            )
    return None


def _plate_orientation_failure(
    marks: Sequence[str],
    rows: Mapping[str, Mapping[str, object]],
    section_matcher: object,
    specification: ReviewedConnectionSpecification,
) -> AutomationValidationFailure | None:
    """The reviewed plate-orientation gate, or None when no orientation was stated.

    N1. `plate_orientation='FACE'` is a statement about ONE identified plate member: the
    plate is mounted perpendicular to the connection axis, its broad face against the
    member end. The value is refused when it names no connected member or names a member
    the catalogue does not classify as a plate — the orientation is never applied to a
    member the reviewer did not identify, and never interpreted for a non-plate.

    Absence is the existing longitudinal build and returns None without reading anything:
    a connection whose reviewer said nothing keeps its previous behaviour exactly.
    """
    orientation = getattr(specification, "plate_orientation", None)
    if orientation is None:
        return None
    if orientation != PLATE_ORIENTATION_FACE:
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            f"the reviewed specification states plate_orientation {orientation!r}; only "
            f"{PLATE_ORIENTATION_FACE!r} is supported, and the longitudinal build is the "
            "ABSENT value. Nothing is reinterpreted.",
        )
    plate_mark = getattr(specification, "plate_mark", None)
    if not isinstance(plate_mark, str) or plate_mark not in marks:
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            f"the reviewed plate orientation names {plate_mark!r}, which is not a connected "
            f"member of this connection ({list(marks)!r}). The orientation is never applied "
            "to a member the connection does not join.",
        )
    if section_matcher is None:
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            f"the reviewed plate orientation names member {plate_mark!r}, but no section "
            "matcher was supplied, so its catalogue family cannot be determined. A face-on "
            "plate statement is refused rather than assumed.",
        )
    row = rows.get(plate_mark) or {}
    token = row.get("section_name") or row.get("section")
    matched = section_matcher.match(token) if isinstance(token, str) and token.strip() else None
    family = (matched or {}).get("family") if isinstance(matched, Mapping) else None
    if not is_plate_family(family):
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            f"the reviewed plate orientation names member {plate_mark!r}, whose catalogue "
            f"family {family!r} is not a plate family. A face-on plate statement is only "
            "meaningful for a plate member.",
        )
    return None


def _assembly_membership_failure(
    marks: Sequence[str],
    assembly_schedule: AssemblySchedule | None,
) -> AutomationValidationFailure | None:
    """The reviewed-assembly membership gate, or None when no assembly was named.

    This is the boundary the connection review was missing: a connection can name a member, and
    the member can pass every geometry check, while the SOURCE still disagrees about which
    assembly that member belongs to. The schedule is the project-wide composition of the
    project's recorded statements and its APPROVED membership decisions (7L-Q/7L-U), so it is
    the one place that answers "is this mark placed in THIS assembly by evidence or by a human
    decision?".

    It is OPT-IN by the caller naming an assembly — `assembly_schedule is None` is the
    pre-existing request and changes nothing. When a schedule IS supplied, each connected member
    must be PLACED in that schedule's assembly by an explicit source statement or by a recorded
    approval for that same assembly. Nothing here chooses, infers, merges or repairs:
      * a mark the schedule does not state is refused;
      * an UNRESOLVED/conflicting membership with no approval is refused;
      * an approval naming another assembly is refused;
      * an unresolved spelling collision covering a connected mark is refused.

    A refused membership is an INPUT-CONTEXT gap (`7AA_MEMBER_CONTEXT`), never a geometry
    finding: no member is placed and no drawing is produced from it.
    """
    if assembly_schedule is None:
        return None
    if not isinstance(assembly_schedule, AssemblySchedule):
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            "an assembly schedule was supplied but it is not an AssemblySchedule; the connected "
            "members' reviewed assembly membership cannot be read, so no geometry is built from "
            "it.",
        )

    reference = assembly_schedule.assembly_reference
    by_token: dict[str, object] = {}
    for row in assembly_schedule.rows:
        for token in (row.mark, *row.drawing_tokens):
            by_token.setdefault(token, row)

    for group in assembly_schedule.spelling_variants:
        if set(group) & set(marks):
            return AutomationValidationFailure(
                PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
                f"the assembly schedule for {reference!r} reports a spelling collision "
                f"{list(group)!r} covering a connected member; no mark identity decision "
                "settles it, so the participating member set is ambiguous and no geometry is "
                "built.",
            )

    for mark in marks:
        row = by_token.get(mark)
        if row is None:
            return AutomationValidationFailure(
                PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
                f"member {mark!r} is not stated in assembly {reference!r} by the recorded "
                "evidence; a connected member must be placed by the source or by a recorded "
                "assembly-membership decision, and neither does.",
            )
        approved = row.approved_membership
        if approved is not None:
            if approved != reference:
                return AutomationValidationFailure(
                    PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
                    f"member {mark!r} is approved for assembly {approved!r}, not "
                    f"{reference!r}; a connection in {reference!r} cannot consume it.",
                )
            # A recorded approval for THIS assembly settles the membership. Other conflicts
            # (section, quantity, weight) remain visible on the row and are not this gate's.
            continue
        if row.membership_state == ASSEMBLY_MEMBERSHIP_EXPLICIT:
            continue
        stated = ", ".join(row.stated_assemblies) or "none"
        return AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            f"member {mark!r} has no reviewed placement in assembly {reference!r}: membership "
            f"is {row.membership_state} ({row.membership_reason}); the sources state "
            f"{stated!r}. Record an assembly-membership decision for {mark!r} before this "
            "connection can proceed; nothing here chooses between the statements.",
        )
    return None


def assembly_membership_failure(
    marks: Sequence[str],
    assembly_schedule: AssemblySchedule | None,
) -> AutomationValidationFailure | None:
    """M50 — the established M45 assembly-membership gate, for the dedicated WELDED path.

    The 7AA_CONNECTION_TYPE gate blocks a WELDED connection before member context is
    evaluated, so the dedicated welded dispatcher cannot read membership evidence from the
    generic pipeline result. This exposes the SAME validator (no second rule) so the welded
    path can require exactly the membership the END_PLATE path requires — and refuse with the
    same 7AA_MEMBER_CONTEXT finding. It is opt-in by naming an assembly, like the gate.
    """
    return _assembly_membership_failure(marks, assembly_schedule)


def _connection_type_failure(
    specification: ReviewedConnectionSpecification,
) -> AutomationValidationFailure | None:
    """The reviewed connection-type gate, or None when the type is valid and compatible.

    The captured generic descriptor is never a reviewed type. This gate runs BEFORE any
    geometry is built, so an unreviewed type or a type with no compatible implementation can
    never be silently routed into the END_PLATE path. BOLTED and BOLTED_AND_WELDED enter
    END_PLATE (the bolted component; a weld stays a separate reviewed requirement). A pure
    WELDED joint has no implementation and blocks here by name.
    """
    reviewed = specification.connection_type
    if reviewed is None:
        return AutomationValidationFailure(
            PIPELINE_STAGE_CONNECTION_TYPE, PIPELINE_GAP_ERROR_CODE,
            "the connection/joint type has not been reviewed; an explicit reviewed type is "
            "required before any geometry path is entered.",
        )
    if reviewed not in REVIEWED_CONNECTION_TYPES:
        return AutomationValidationFailure(
            PIPELINE_STAGE_CONNECTION_TYPE, PIPELINE_GAP_ERROR_CODE,
            f"{reviewed!r} is not one of the reviewed connection types "
            f"{list(REVIEWED_CONNECTION_TYPES)}; a captured generic descriptor is never "
            "promoted and an unknown type is never coerced.",
        )
    if GEOMETRY_PATH_BY_CONNECTION_TYPE.get(reviewed) is None:
        return AutomationValidationFailure(
            PIPELINE_STAGE_CONNECTION_TYPE, PIPELINE_GAP_ERROR_CODE,
            f"the reviewed connection type is {reviewed}; SteelSpec has no compatible "
            "welded-connection geometry implementation. The only supported path is END_PLATE "
            "for BOLTED and BOLTED_AND_WELDED. The connection is blocked here rather than "
            "silently converted to an END_PLATE geometry.",
        )
    return None


def evaluate_reviewed_connection_for_automation(
    package: ConnectionReviewPackage,
    *,
    member_rows: Mapping[str, Mapping[str, object]] | None = None,
    member_placements: Mapping[str, MemberPlacement] | None = None,
    section_matcher: object = None,
    require_confirmation: Sequence[str] = (),
    plate_joint_reader: Callable[[str], JointDecisionRead] | None = None,
    source_disagreements: Sequence[tuple[str, str]] = (),
    assembly_schedule: AssemblySchedule | None = None,
) -> AutomationPipelineResult:
    """
    Runs the genuine existing validation path for one reviewed
    connection package and hands its outcome to 7Z:

      1. Build the 7V specification via 7W's own builder.
      2. Run the existing adapters unchanged: 7D (connection), 7J
         (location), 7N (attachments). Each rejection is preserved
         and the run concludes with validation_passed=False.
      3. State this pipeline's input contract: a connection names two
         members (7O) or three or more (7AV); the caller must supply a
         member row and a member placement for each connected mark,
         plus a section matcher. Gaps are preserved as
         PIPELINE_GAP_ERROR_CODE failures — never repaired by inference.
      4. Build the members via the existing 7A adapter,
         generate_geometry() and 7I place_member_geometry().
      5. Build the assembly and validate via the matching layers —
         two members: 7O then 7R (unchanged); three or more: 7AV's
         multi-member assembly and validation (multi_member_connection.py,
         the per-member generalization of the same layers). This is
         the one genuine source of validation evidence.
      6. Call 7Z exactly once with validation_passed=True only when
         the matching validation layer (7R or 7AV's) actually
         returned, else False; return its result inside
         AutomationPipelineResult. 7Z alone decides AUTO/CONFIRM/
         REVIEW.

    There is deliberately no `validation_passed` parameter on this
    function: the caller cannot invent or guess validation evidence.

    `member_rows` maps member mark -> the real steel_members row 7A
    consumes; `member_placements` maps member mark -> the explicit
    7I MemberPlacement; `section_matcher` is the caller's section
    matcher (the same one 7A takes). `require_confirmation` forwards
    unchanged to 7Z. Deterministic, read-only, no I/O.

    When the supplied matcher declares a `catalogue_version` attribute
    (the local section catalogue does), that value is recorded on the
    result's `catalogue_version` field — never invented, never read
    from anywhere else. Likewise, when it declares a
    `reference_identity` (the live Supabase matcher does), that identity
    is recorded on `reference_identity` for the downstream chain — read
    from the matcher's own object at this one seam, never reconstructed
    from a digest string later, and absent when the matcher declares
    none.
    """
    if not isinstance(package, ConnectionReviewPackage):
        raise TypeError(
            f"package must be a ConnectionReviewPackage (got {type(package).__name__}); "
            "the pipeline evaluates reviewed packages, never raw AI objects."
        )
    specification = build_reviewed_connection_specification(package)
    # Provenance: the supplied matcher's own declared catalogue version,
    # or None when the matcher declares none. Read from the matcher only —
    # a fake, a live Supabase matcher, or a missing matcher all yield None
    # honestly; the pipeline never substitutes a version of its own.
    catalogue_version = getattr(section_matcher, "catalogue_version", None)
    # Reference-data provenance: the supplied matcher's OWN declared identity,
    # read once here (the only place the matcher is in hand) and carried
    # unchanged. A matcher that declares none yields None — the pipeline never
    # invents a source, and never derives one from the digest.
    reference_identity = capture_reference_identity(section_matcher)

    placement_objects: tuple[AttachmentPlacement, ...] = ()
    derived_connection_transform: DerivedConnectionTransform | None = None

    def conclude(passed, *, failure=None, assembly=None, validation_result=None):
        gate_result = evaluate_automation_gate(
            package, validation_passed=passed, require_confirmation=require_confirmation,
            source_disagreements=source_disagreements,
        )
        return AutomationPipelineResult(
            automation_gate_result=gate_result,
            validation_passed=passed,
            validation_failure=failure,
            validation_result=validation_result,
            reviewed_assembly=assembly,
            specification=specification,
            catalogue_version=catalogue_version,
            reference_identity=reference_identity,
            attachment_placements=placement_objects,
            derived_connection_transform=derived_connection_transform,
        )

    # 1b. THE REVIEWED CONNECTION-TYPE GATE. It runs before any geometry is built, so a
    # captured WELDED descriptor cannot reach the END_PLATE path without an explicit,
    # compatible reviewed type. A missing type blocks here as well.
    type_failure = _connection_type_failure(specification)
    if type_failure is not None:
        return conclude(False, failure=type_failure)

    # 2. Existing adapters, unchanged. Missing plate/hole/location data stays missing: the record
    # builder never fabricates a value for it — the adapter's own rejection is what runs.
    no_holes = (
        isinstance(specification.holes, dict)
        and specification.holes.get("state") == HOLE_STATE_NO_HOLES
    )
    connection_record = {
        "connection_id": specification.connection_id,
        "connected_member_marks": list(specification.connected_member_marks),
        "position": specification.position,
        "plates": [specification.plate] if specification.plate is not None else [],
        # NO_HOLES is carried as an explicit state, never as a zero-quantity bolt group.
        "bolts": [] if no_holes else (
            [{**specification.holes}] if specification.holes is not None else []),
        "holes_state": HOLE_STATE_NO_HOLES if no_holes else None,
        "source_page": specification.source_page,
        "source_drawing_id": specification.source_drawing_id,
        # Explicit reviewed plate identity, copied verbatim from the specification.
        # Absent stays absent; the adapter never derives either value.
        "plate_mark": specification.plate_mark,
        "hole_pattern_owner_mark": specification.hole_pattern_owner_mark,
        # Explicit reviewed hole centres `(along_length_mm, along_width_mm)`;
        # absent stays absent and the existing symmetric-pattern path is used.
        "plate_hole_centres": (
            [list(pair) for pair in specification.plate_hole_centres]
            if specification.plate_hole_centres is not None else None
        ),
        # M5A — reviewed BOLT CALL-OUTS, copied verbatim. They are evidence, not hardware.
        "reviewed_bolt_specifications": tuple(
            specification.reviewed_bolt_specifications or ()),
    }
    validated_connection, failure = _attempt(
        PIPELINE_STAGE_CONNECTION, lambda: real_connection_to_validated_connection(connection_record),
    )
    if failure is not None:
        return conclude(False, failure=failure)

    # 2a. M59/M61 — THE EXPLICIT ATTACHMENT PLACEMENTS are read BEFORE the location, because
    # they can SUPPLY the connection transform. Shape, member identity, exact coverage, frame
    # agreement and rotation agreement are checked here; the face-centroid derivation needs
    # the placed members and happens below. Nothing is defaulted to zero or to a member centre.
    placement_required = bool(package.attachment_placement_required)
    placement_values = tuple(specification.attachment_placements or ())
    placement_objects = ()
    location: ConnectionLocation | None = None
    reviewed_location: ConnectionLocation | None = None
    if placement_required or placement_values:
        try:
            placement_objects = (
                attachment_placements_from_answer(placement_values)
                if placement_values else ())
            validate_attachment_placements(
                placement_objects,
                connected_members=validated_connection.connected_members,
                location=specification.location,
                require_complete=True,
            )
        except AttachmentPlacementError as invalid:
            prefix = (
                "This connection requires an explicit reviewed attachment placement, and it "
                "is not established. " if placement_required else
                "A reviewed attachment placement was supplied but is not usable. "
            )
            return conclude(False, failure=AutomationValidationFailure(
                PIPELINE_STAGE_ATTACHMENTS, ATTACHMENT_PLACEMENT_ERROR_CODE,
                prefix + str(invalid),
            ))

    # The reviewed ConnectionLocation is still read when it is supplied (it must agree with
    # the placement-derived transform), and when there are no placements it is the only
    # transform. A placement-bearing connection with no location DEFERS the location adapter
    # until the placements can derive it from the actual placed faces.
    if specification.location is not None or not placement_values:
        location_record = (
            dict(specification.location)
            if specification.location is not None
            else {"connection_id": specification.connection_id}
        )
        reviewed_location, failure = _attempt(
            PIPELINE_STAGE_LOCATION,
            lambda: real_connection_location_to_connection_location(location_record),
        )
        if failure is not None:
            return conclude(False, failure=failure)
        location = reviewed_location

    detail_record = {
        "connection_id": specification.connection_id,
        "review_status": specification.review_status,
        "attachments": list(specification.attachments),
    }
    attachments, failure = _attempt(
        PIPELINE_STAGE_ATTACHMENTS,
        lambda: reviewed_connection_detail_to_attachments(detail_record, validated_connection.connected_members),
    )
    if failure is not None:
        return conclude(False, failure=failure)

    # 3. This pipeline's input contract — stated, never worked around. Two connected members run
    # 7O (unchanged); three or more run 7AV's explicit multi-member path (multi_member_connection.py,
    # which generalizes 7O/7R's own checks per member); fewer than two can be assembled by neither,
    # and nothing is inferred, dropped or re-paired to make a connection fit a path.
    marks = list(validated_connection.connected_members)
    if len(marks) < 2:
        return conclude(False, failure=AutomationValidationFailure(
            PIPELINE_STAGE_SCOPE, PIPELINE_GAP_ERROR_CODE,
            f"The reviewed connection assembly layers compose two members (7O) or three or more "
            f"(7AV); this connection connects {len(marks)} ({marks!r}), so no assembly can be "
            "built. Nothing is inferred, dropped or re-paired to make it fit.",
        ))
    if section_matcher is None:
        return conclude(False, failure=AutomationValidationFailure(
            PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
            "No section_matcher was supplied; member section data cannot be resolved without one.",
        ))

    # 3c. THE REVIEWED-ASSEMBLY MEMBERSHIP GATE (M45). A connection that names an assembly must
    # consume only members the recorded evidence or a human membership decision places in THAT
    # assembly. It runs BEFORE the plate-joint gate and before any geometry is placed, and it is
    # opt-in: a caller that names no assembly is the pre-existing request and is unchanged.
    membership_failure = _assembly_membership_failure(marks, assembly_schedule)
    if membership_failure is not None:
        return conclude(False, failure=membership_failure)

    rows = member_rows or {}
    placements = member_placements or {}

    # 3b. THE PLATE-JOINT GATE — before ANY geometry is placed (J63J3). A connection that joins a
    # plate to a carrier must have its joint DECIDED first. This is the enforcement boundary: the
    # assembly builders below stay pure functions over already-validated inputs, and no reader for
    # the decision store is opened inside them.
    joint_failure = _plate_joint_failure(marks, rows, section_matcher, plate_joint_reader,
                                         package.extraction.project_id)
    if joint_failure is not None:
        return conclude(False, failure=joint_failure)

    # 3c. THE REVIEWED PLATE ORIENTATION — a FACE statement is applied only to the one
    # plate member the reviewer identified. The check is here, before any geometry, so a
    # value whose mark is not a connected plate-family member fails closed instead of
    # being silently ignored or applied to the wrong member.
    orientation_failure = _plate_orientation_failure(
        marks, rows, section_matcher, specification)
    if orientation_failure is not None:
        return conclude(False, failure=orientation_failure)

    # 4. The member pair via the existing 7A adapter + generate_geometry() + 7I placement.
    placed_members = []
    for mark in marks:
        row = rows.get(mark)
        if row is None:
            return conclude(False, failure=AutomationValidationFailure(
                PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
                f"No member row was supplied for mark {mark!r} (member_rows did not include it); "
                "member geometry cannot be generated without the member's recorded data.",
            ))
        # THE MVP MEMBER-REVIEW SEAM. The reviewed member values this connection's reviewer
        # supplied are overlaid onto a COPY of the row, immediately before the unchanged
        # 7A adapter. 7A is not told where a length came from and does not need to be: it
        # applies the same rule to every row, and a row with no reviewed value is the row
        # extraction wrote.
        row = _with_reviewed_member_values(
            row, mark,
            reviewed_statuses=specification.member_statuses,
            reviewed_lengths=specification.member_lengths,
            # N1 — the FACE statement is applied only when this row IS the connection's
            # reviewed plate mark. The applicability check above has already refused a
            # mark this connection does not join or a family that is not a plate.
            reviewed_plate_orientation=specification.plate_orientation,
            plate_mark=specification.plate_mark,
        )
        validated_member, failure = _attempt(
            PIPELINE_STAGE_MEMBER, lambda row=row: real_member_to_validated_member(row, section_matcher),
        )
        if failure is not None:
            return conclude(False, failure=failure)
        geometry, failure = _attempt(
            PIPELINE_STAGE_MEMBER, lambda member=validated_member: generate_geometry(member),
        )
        if failure is not None:
            return conclude(False, failure=failure)
        placement = placements.get(mark)
        if placement is None:
            return conclude(False, failure=AutomationValidationFailure(
                PIPELINE_STAGE_MEMBER_CONTEXT, PIPELINE_GAP_ERROR_CODE,
                f"No member placement was supplied for mark {mark!r} (member_placements did not include "
                "it); a member placement is never inferred from a connection or another member.",
            ))
        placed_geometry, failure = _attempt(
            PIPELINE_STAGE_MEMBER, lambda: place_member_geometry(geometry, placement),
        )
        if failure is not None:
            return conclude(False, failure=failure)
        placed_members.append(PlacedMember(
            mark=validated_member.mark,
            geometry=placed_geometry,
            placement=placement,
            # PRESENTATION/SOURCE DATA, carried through unchanged. The validated member
            # retains source refs and section properties; the quantity is the persisted
            # row's own value verbatim — None/zero is never normalised to 1 here.
            validated_member=validated_member,
            quantity=row.get("quantity"),
        ))

    # 4b. M61 — THE PLACEMENT NOW GOVERNS THE CONNECTION TRANSFORM. The reviewed offset on
    # every member, applied to that member's ACTUAL resolved attachment-face centroid, must
    # derive ONE plate origin and ONE orientation. That derived transform is what positions
    # the plate below. A separately supplied reviewed location is a corroborating answer:
    # it must agree with the derived transform, and it is never used to overrule it.
    if placement_objects:
        derived = derive_connection_transform_from_placements(
            placement_objects,
            placed_members=placed_members,
            attachments=attachments,
        )
        if not derived.established:
            return conclude(False, failure=AutomationValidationFailure(
                PIPELINE_STAGE_ATTACHMENTS, ATTACHMENT_PLACEMENT_ERROR_CODE,
                "The reviewed attachment placements do not state ONE connection transform. "
                + " ".join(derived.problems),
            ))
        derived_connection_transform = derived
        derived_location = ConnectionLocation(
            x=derived.translation_mm[0],
            y=derived.translation_mm[1],
            z=derived.translation_mm[2],
            rotation_x=derived.rotation_deg[0],
            rotation_y=derived.rotation_deg[1],
            rotation_z=derived.rotation_deg[2],
        )
        if reviewed_location is not None:
            mismatch = (
                any(abs(derived.translation_mm[index] - value)
                    > ATTACHMENT_PLACEMENT_TOLERANCE_MM
                    for index, value in enumerate((
                        reviewed_location.x, reviewed_location.y, reviewed_location.z)))
                or any(abs(derived.rotation_deg[index] - value)
                       > ATTACHMENT_ROTATION_TOLERANCE_DEG
                       for index, value in enumerate((
                           reviewed_location.rotation_x,
                           reviewed_location.rotation_y,
                           reviewed_location.rotation_z)))
            )
            if mismatch:
                return conclude(False, failure=AutomationValidationFailure(
                    PIPELINE_STAGE_ATTACHMENTS, ATTACHMENT_PLACEMENT_ERROR_CODE,
                    "The reviewed attachment placement offset_mm/rotation_deg derive a "
                    "connection transform "
                    f"(translation {derived.translation_mm!r}, rotation "
                    f"{derived.rotation_deg!r}) that disagrees with the reviewed "
                    f"ConnectionLocation (translation "
                    f"{(reviewed_location.x, reviewed_location.y, reviewed_location.z)!r}, "
                    f"rotation {(reviewed_location.rotation_x, reviewed_location.rotation_y, reviewed_location.rotation_z)!r}). "
                    "The placement is not overruled by the separate location, and neither "
                    "is repositioned to agree.",
                ))
        location = derived_location

    if location is None:
        return conclude(False, failure=AutomationValidationFailure(
            PIPELINE_STAGE_LOCATION, PIPELINE_GAP_ERROR_CODE,
            "No connection transform could be established: there is no reviewed "
            "ConnectionLocation and no complete explicit attachment placement to derive "
            "one from.",
        ))

    # 5. The genuine validation path: exactly two members -> 7O then 7R (unchanged);
    # three or more -> 7AV's multi-member assembly + validation (the per-member generalization
    # of the same layers). 7N already guarantees the attachments exactly cover the connected
    # marks, so each per-mark match below exists.
    if len(marks) == 2:
        placed_a, placed_b = placed_members
        attachment_a = next(a for a in attachments if a.member_mark == placed_a.mark)
        attachment_b = next(a for a in attachments if a.member_mark == placed_b.mark)

        assembly, failure = _attempt(
            PIPELINE_STAGE_ASSEMBLY,
            lambda: build_reviewed_two_member_connection_assembly(
                placed_a, placed_b, validated_connection, location, attachment_a, attachment_b,
            ),
        )
        if failure is not None:
            return conclude(False, failure=failure)

        validation_result, failure = _attempt(
            PIPELINE_STAGE_VALIDATION, lambda: validate_reviewed_connection_assembly(assembly),
        )
    else:
        ordered_attachments = tuple(
            next(a for a in attachments if a.member_mark == member.mark)
            for member in placed_members
        )
        assembly, failure = _attempt(
            PIPELINE_STAGE_MULTI_ASSEMBLY,
            lambda: build_reviewed_multi_member_connection_assembly(
                tuple(placed_members), validated_connection, location, ordered_attachments,
            ),
        )
        if failure is not None:
            return conclude(False, failure=failure)

        validation_result, failure = _attempt(
            PIPELINE_STAGE_MULTI_VALIDATION,
            lambda: validate_multi_member_connection_assembly(assembly),
        )
    if failure is not None:
        return conclude(False, failure=failure, assembly=assembly)

    # 5b. M59 — GEOMETRY-CONSISTENCY CHECK FOR THE EXPLICIT PLACEMENT. The offset is
    # checked against the ACTUAL resolved member face centroid and the reviewed connection
    # location; the explicit plate-face reference is checked against the ACTUAL plate face
    # normal. This runs after assembly/validation (it needs the geometry) and before the
    # pipeline reports success, so no drawing is generated from a contradictory placement.
    if placement_objects:
        try:
            validate_attachment_placements_against_geometry(
                placement_objects,
                placed_members=placed_members,
                attachments=attachments,
                # The reviewed location is the corroborating transform when present; with no
                # reviewed location the derived transform is the only one. The plate-face
                # normal check is independent of this choice.
                connection_location=reviewed_location or location,
                plate=assembly.connection_geometry.plate,
            )
        except AttachmentPlacementError as invalid:
            return conclude(False, failure=AutomationValidationFailure(
                PIPELINE_STAGE_ATTACHMENTS, ATTACHMENT_PLACEMENT_ERROR_CODE,
                "The reviewed attachment placement does not agree with the built geometry. "
                + str(invalid),
            ), assembly=assembly, validation_result=validation_result)

    # 5c. M63 — carry the reviewed placement records and the derived transform ON the
    # assembly the drawing is rendered from. The drawing prints these exact values; it does
    # not re-derive them from the projected geometry. An assembly with no explicit placement
    # is unchanged (both fields keep their empty defaults).
    # Preserve the assembly's OBJECT IDENTITY when there is nothing to carry. Existing
    # callers and tests hold the exact assembly the pipeline validated; replacing it with
    # an equal copy would break that identity without adding any evidence.
    if (placement_objects
            or derived_connection_transform is not None
            or assembly.attachment_placement_required != placement_required):
        assembly = replace(
            assembly,
            attachment_placements=placement_objects,
            derived_connection_transform=derived_connection_transform,
            attachment_placement_required=placement_required,
        )

    # 6. Genuine evidence into 7Z — the one and only source of validation_passed=True.
    return conclude(True, assembly=assembly, validation_result=validation_result)
