"""
J47 — THE PRODUCTION REVIEW RESOLUTION ROUTE.

WHY THIS MODULE EXISTS
----------------------
J44 built the liveness device, J45 the durable storage, J46 the replay. None of
them registered an HTTP route of its own: J46 says so of itself ("no generator,
no verifier, no dispatch, no upload, no claim, no AI call"), and J45 likewise has
no route of its own. This module is the composition they were built for — the
first request that may perform real production side effects — and it is the only
new thing J47 adds that does.

WHAT IT COMPOSES, AND WHAT IT DOES NOT REIMPLEMENT
--------------------------------------------------
Every step is an existing authority, called in the order the review requires:

    AUTH                       app/production_review/identity.py      (in main.py)
    AUTHORIZATION              app/production_review/authorization.py (in main.py)
    WORKING-DIRECTORY PREFLIGHT   this module
    CLAIM                      app/production_review/project_review_claim.py (J44)
    RESUME                     app/production_review/project_workflow_resumption.py (J46)
    EXPECTED-REVISION CHECK    J46's own `check_expected_revision`, inside `resume`
    PACKAGE VALIDATION         this module's index into the resumed workflow
    TASK OWNERSHIP VALIDATION  J46's reusable pre-validation seam
    RESOLUTION                 app/cad_engine/project_workflow.py (7AJ's resolver)
    LOCAL GENERATION + VERIFICATION   7AF's dispatch and 7AG's verification, both
                               invoked INSIDE the resolver — never called here
    DURABLE STORAGE UPLOAD     app/production_fabrication_artifact.py (J45)
    J22 PERSISTENCE            app/engineering_data/connection_review_repository.py
    FABRICATION POINTER UPDATE app/production_fabrication_pointer.py
    ACCEPTED PACKAGE           app/cad_engine/production_acceptance.py (7AQ)
                               app/cad_engine/fabrication_package.py (7AR)
                               package drawings uploaded through the same PDF bucket (M67E)
    CLAIM RELEASE              J44's token-based release

Nothing here decides a decision, an AUTO eligibility, a provenance requirement, a
review status, a fabrication gate or an evidence interpretation. The reviewer
supplies requested facts; the reviewer never selects AUTO. Human resolution stays
subject to every existing downstream gate, because the gates are the ones that
run. `resolve_project_connection` is called, not copied, and not modified.

THE ORDERING IS THE SAFETY PROPERTY
-----------------------------------
Two orderings are load-bearing and are tested as such:

  * the working-directory preflight runs BEFORE the claim, because a request that
    could never produce an artifact must not consume a revision or take a claim
    from a reviewer who can;
  * the pointer is written AFTER the connection's durable upload returned and
    after J22 accepted the revision, and BEFORE the M67E package composition. It
    is the last write to the review's pointer, not the last side effect of the
    request: a package is composed only from a durable artifact the pointer
    already names. A pointer with nothing behind it would be a claim about a
    deliverable that does not exist; a package behind a pointer that was never
    recorded would describe one the project does not name.

THE CORRECTNESS BARRIER IS J22, NOT THE CLAIM
---------------------------------------------
The claim is a liveness and concurrency device; it stops two reviewers working at
once, and it is not what makes the workflow correct. The barrier is J22's own
chain: the revision is re-read immediately before the write and the write itself
refuses a gap, so a request whose view has gone stale fails safely instead of
recording a second opinion about a revision that already happened.

ONE THING THIS ROUTE CANNOT CHECK, STATED RATHER THAN FAKED
-----------------------------------------------------------
J44 exposes `acquire` and `release` and no read: there is no way to ask "is this
token still the live claim?" without either acquiring again or altering J44's
semantics, and J47 may do neither. So the route cannot confirm claim OWNERSHIP
immediately before writing, and does not pretend to. What it does instead is the
thing that actually protects the record: it re-reads the persisted revision and
refuses to write if it moved. A lease that expired and was taken over by another
reviewer therefore costs a liveness guarantee, never a correctness one.

WHAT A FAILED STEP MEANS FOR THE STEPS AFTER IT
-----------------------------------------------
Generation, verification and upload failures are OUTCOMES, not exceptions. A
generation failure is a completed review: the workflow records it, and the route
persists it and reports it. The pointer is skipped for all three, because none of
them produced a durable artifact to point at. A J22 failure is the one write that
must not be worked around — the pointer is skipped, the durable artifact is
reported as stored-but-unpointed rather than deleted, and no second revision is
invented. A pointer failure leaves the recorded revision alone, because the
revision was already correct.

WHAT IT REFUSES TO ACCEPT FROM A CLIENT
---------------------------------------
The body carries the revision, the human resolutions, the OPTIONAL reviewer choices
`assembly_reference`, `single_part_member_marks` and `engineering_limitations`, an OPTIONAL
declared `scope_package_ids`, and OPTIONAL reviewer-attested source-evidence payloads
(`source_issue`, `source_material_list`, `general_notes`/`general_notes_source`,
`drawing_date`, `project_name`, an optional source-stated `reviewed_weld_requirement`, and
an optional source-read `reviewed_bolt_specifications` call-out).
A project id, a connection identity, a reviewer identity, a claim token, an artifact path,
an output status, a verification status, a package status and a decision remain
server-controlled, and any of them appearing in the body is refused
rather than ignored. A declared scope is validated against the current workflow; supplied
source evidence must bind to the server's recorded document identity or it is refused. None
of these selects a package status, an acceptance or a delivery result.

WHAT IT NEVER DOES
------------------
No Anthropic call, no extraction, no model, no second status vocabulary, no
second artifact-storage path, no reviewer-identity column, and no migration.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

def _log():
    """The module logger, resolved at use time (no module-level mutable state)."""
    return logging.getLogger(__name__)

from app.cad_engine.connection_review_snapshot import (
    POINTER_ATTESTATION_CONTRACT,
    POINTER_ATTESTATION_KEY,
    POINTER_ATTESTATION_OBSERVATION,
    SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS,
    SNAPSHOT_REFUSED_NO_REVIEW_LAYER,
    SNAPSHOT_REFUSED_REVISION_GAP,
    SnapshotRefused,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import VERIFICATION_STATUS_VERIFIED
from app.cad_engine.connection_identifier import validate_connection_identifier
from app.cad_engine.component_placements import (
    COMPONENT_KIND_MEMBER,
    COMPONENT_KIND_PLATE,
    ComponentPlacementProjection,
    bind_component_placement_answer_to_current_frame,
    bind_component_placements_to_assembly,
    component_placements_from_answer,
    project_component_placements,
)
from app.cad_engine.reviewed_placement_assembly import (
    LocalComponent,
    build_reviewed_placement_assembly,
)
from app.cad_engine.drawing_dispatch import (
    OUTPUT_STATUS_GENERATED,
    dispatch_reviewed_placement_drawing,
)
from app.cad_engine.drawing_output_verification import (
    VERIFICATION_STATUS_VERIFIED,
    verify_reviewed_placement_drawing,
)
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.interface import generate_geometry
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.exception_resolution import (
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    ANSWER_BOLT_CALLOUT_VALUE,
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    ANSWER_CONNECTION_IDENTITY,
    ANSWER_LOCATION_VALUE,
    TASK_PROVIDE_BOLT_CALLOUT,
    TASK_PROVIDE_COMPONENT_PLACEMENTS,
    HumanResolution,
    bolt_specification_from_answer,
)
from app.cad_engine.bolt_specification import BoltSpecification
from app.cad_engine.fabrication_package import (
    LIMITATION_COMPLETENESS_NOT_CLAIMED,
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    PACKAGE_STATUS_REFUSED,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import (
    ACCEPTANCE_STATUS_ACCEPTED,
    accept_production_job,
)
from app.cad_engine.project_workflow import resolve_project_connection
from app.cad_engine.project_workflow import WorkflowStageFailureError
from app.cad_engine.source_issue import ISSUE_UNKNOWN, SourceIssueIdentity
from app.cad_engine.weld_requirements import WeldRequirement, validate_weld_requirement
from app.drawing_generator.material_list import (
    SourceMaterialList,
    SourceMaterialListRow,
)
from app.cad_engine.welded_review_evidence import (
    WeldedReviewEvidenceRefused,
    build_welded_review_evidence,
)
# STAGE 7L-R — the project-wide assembly schedule source. Read-only: it composes what the
# project's recorded documents state for ONE named assembly, and names none itself.
from app.production_assembly_schedule import (
    AssemblyEvidenceUnavailable,
    assembly_schedule_for_project,
)
# STAGE 51K6 — the reviewed workflow's source identity boundary. Pure comparison
# helpers; the document row itself is read by the route (or supplied by a caller's
# own repository) and passed in.
from app.production_reviewed_source_identity import (
    ReviewedDocumentIdentity,
    document_identity_from_documents,
    document_identity_from_row,
    pages_of,
    reviewed_source_identity_failure,
)
from app.production_fabrication_artifact import (
    ARTIFACT_REFUSED_NO_WORKING_DIR,
    ARTIFACT_REFUSED_NOT_A_PDF,
    ARTIFACT_REFUSED_OBJECT_EXISTS,
    ARTIFACT_REFUSED_OBJECT_MISSING,
    ARTIFACT_REFUSED_OBJECT_TOO_LARGE,
    ARTIFACT_REFUSED_RELATIVE_WORKING_DIR,
    ARTIFACT_REFUSED_SHA_MISMATCH,
    ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
    ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
    VERIFIED_STATUS,
    ArtifactRefused,
    connection_artifact_segment,
    connection_artifact_segment as artifact_segment_for_connection,
    connection_workspace,
    download_connection_artifact,
    download_single_part_artifact,
    durable_object_path,
    durable_single_part_object_path,
    package_scope_token,
    upload_package_drawing,
    upload_single_part_artifact,
    upload_verified_artifact,
)
from app.production_fabrication_pointer import (
    read_fabrication_pointer,
    record_fabrication_pointer,
)
from app.production_review.project_review_claim import (
    ClaimRefused,
    acquire_project_review_claim,
    release_project_review_claim,
)
# `ResumptionRefused` and `ResolutionTaskRefused` are not raised by this module — J46
# raises them, and this module lets them through unchanged. They are imported and
# re-exported so that the route's whole refusal surface can be named from one place, and
# so no caller has to know which layer inside the route is the one that refuses.
from app.production_review.project_workflow_resumption import (
    ResolutionTaskRefused,
    ResumptionRefused,
    resume_project_workflow,
    task_index_from_exception_package,
    validate_resolution_task_ownership,
)

#: The route this module composes. Declared here rather than only in `app.main` so that
#: "which path is the production resolution" has one answer in the codebase.
ROUTE_PATH = "/production/review/{project_id}/connections/{package_id}/resolve"

#: The decision that permits a fabrication artifact to exist. The literal is 7Z's own
#: vocabulary, read from the workflow's recorded decision — never re-derived here.
AUTOMATION_DECISION_AUTO = "AUTO"

# ---------------------------------------------------------------- working-directory refusal
# The codes are J45's, because the rules are J45's: an unset, blank, relative, absent,
# non-directory or unwritable working directory is the SAME condition whichever layer
# notices it, and a second vocabulary for it would be a second answer to one question.
#
# The one difference is deliberate and is the point of the preflight: J45's
# `working_directory()` CREATES the directory, because it is the layer that needs it.
# This preflight runs before the claim and creates nothing, so a configured-but-absent
# directory is refused here where that function would have made it.
WORKING_DIRECTORY_REFUSALS = (
    ARTIFACT_REFUSED_NO_WORKING_DIR,
    ARTIFACT_REFUSED_RELATIVE_WORKING_DIR,
    ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
)

# ---------------------------------------------------------------- request-input refusal
INPUT_REFUSED_NOT_A_MAPPING = "INPUT_REFUSED_NOT_A_MAPPING"
INPUT_REFUSED_UNKNOWN_FIELD = "INPUT_REFUSED_UNKNOWN_FIELD"
INPUT_REFUSED_SERVER_OWNED_FIELD = "INPUT_REFUSED_SERVER_OWNED_FIELD"
INPUT_REFUSED_EXPECTED_REVISION = "INPUT_REFUSED_EXPECTED_REVISION"
INPUT_REFUSED_NO_RESOLUTIONS = "INPUT_REFUSED_NO_RESOLUTIONS"
INPUT_REFUSED_RESOLUTION_NOT_A_MAPPING = "INPUT_REFUSED_RESOLUTION_NOT_A_MAPPING"
INPUT_REFUSED_MISSING_TASK_FIELD = "INPUT_REFUSED_MISSING_TASK_FIELD"
#: M67H — a reviewer-supplied connection identity is used as a local filename stem.
#: It must be ONE safe segment; refusing it at the request boundary happens before
#: the claim, before generation and before any file is written.
INPUT_REFUSED_CONNECTION_IDENTITY = "INPUT_REFUSED_CONNECTION_IDENTITY"
#: STAGE 7L-R — the assembly the reviewer selected, when they selected one. Present but not a
#: usable name is refused rather than read as "no assembly": a caller who names the field has
#: asked for an assembly schedule, and answering that with silence would be a different answer.
INPUT_REFUSED_ASSEMBLY_REFERENCE = "INPUT_REFUSED_ASSEMBLY_REFERENCE"
#: M67E — the optional part-sheet request. Present but not a list of non-empty marks is
#: refused rather than read as "no part sheets": a caller that names the field has asked for
#: part sheets, and answering that with silence would be a different answer.
INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS = "INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS"
#: M67F — the optional reviewer-supplied engineering limitations. They are reporting data
#: only; supplying them never sets a status, an acceptance or a delivery result.
INPUT_REFUSED_ENGINEERING_LIMITATIONS = "INPUT_REFUSED_ENGINEERING_LIMITATIONS"
#: The declared job scope and the reviewed source-evidence payloads. Present but unusable
#: is refused before the claim; absent leaves the historical behaviour exactly unchanged.
INPUT_REFUSED_PACKAGE_SCOPE = "INPUT_REFUSED_PACKAGE_SCOPE"
INPUT_REFUSED_SOURCE_EVIDENCE = "INPUT_REFUSED_SOURCE_EVIDENCE"
#: M5A — the optional reviewed bolt call-out. Present but unusable is refused, never read as
#: "no call-out": a caller that names the field has asked to record one.
INPUT_REFUSED_BOLT_CALLOUT = "INPUT_REFUSED_BOLT_CALLOUT"
#: M8B — the optional reviewed component placements for one assembly. Present but unusable
#: is refused, never read as "no placements": naming the field asks to record them.
INPUT_REFUSED_COMPONENT_PLACEMENT = "INPUT_REFUSED_COMPONENT_PLACEMENT"

INPUT_REFUSALS = (
    INPUT_REFUSED_NOT_A_MAPPING,
    INPUT_REFUSED_UNKNOWN_FIELD,
    INPUT_REFUSED_SERVER_OWNED_FIELD,
    INPUT_REFUSED_EXPECTED_REVISION,
    INPUT_REFUSED_NO_RESOLUTIONS,
    INPUT_REFUSED_RESOLUTION_NOT_A_MAPPING,
    INPUT_REFUSED_MISSING_TASK_FIELD,
    INPUT_REFUSED_CONNECTION_IDENTITY,
    INPUT_REFUSED_ASSEMBLY_REFERENCE,
    INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS,
    INPUT_REFUSED_ENGINEERING_LIMITATIONS,
    INPUT_REFUSED_PACKAGE_SCOPE,
    INPUT_REFUSED_SOURCE_EVIDENCE,
    INPUT_REFUSED_BOLT_CALLOUT,
    INPUT_REFUSED_COMPONENT_PLACEMENT,
)

#: The keys a resolution request may carry. `assembly_reference` is the reviewer's own
#: selection of WHICH assembly this connection's sheet is drawn for — a human statement, and
#: the only way an assembly schedule is ever requested. It is never inferred from a connection
#: package, a fabrication mark, a section size, a drawing's proximity or a capture.
#: `single_part_member_marks` is the optional list of member marks whose single-part sheets
#: the reviewer explicitly requests. It is forwarded to the existing dispatch seam unchanged;
#: omitting it keeps every existing request exactly as it was.
REQUEST_FIELDS = (
    "expected_revision", "resolutions", "assembly_reference", "single_part_member_marks",
    "engineering_limitations", "scope_package_ids", "source_issue",
    "source_material_list", "general_notes", "general_notes_source", "drawing_date",
    "project_name", "reviewed_weld_requirement", "reviewed_bolt_specifications",
    "reviewed_component_placements")

#: The fields one resolution entry may carry.
RESOLUTION_FIELDS = ("task_id", "task_type", "answer_type", "answer", "evidence")
REQUIRED_RESOLUTION_FIELDS = ("task_id", "task_type", "answer_type", "answer")

#: Everything a client may NOT supply, because it is established server-side: the
#: addressed project, the target connection, the reviewer, the claim, the artifact's
#: location, and every status the gates own. Refused by name rather than ignored, so a
#: client that tries to name one is told rather than silently corrected.
SERVER_OWNED_FIELDS = (
    "project_id",
    "connection_id",
    "package_id",
    "reviewer",
    "reviewer_id",
    "user_id",
    "claim_token",
    "artifact_path",
    "output_status",
    "verification_status",
    "decision",
    "resolutions_expected",
)

# ---------------------------------------------------------------- route refusal
RESOLUTION_REFUSED_PROJECT_UNKNOWN = "RESOLUTION_REFUSED_PROJECT_UNKNOWN"
RESOLUTION_REFUSED_NO_SUCH_CONNECTION = "RESOLUTION_REFUSED_NO_SUCH_CONNECTION"
RESOLUTION_REFUSED_NO_REVIEW_LAYER = "RESOLUTION_REFUSED_NO_REVIEW_LAYER"
RESOLUTION_REFUSED_CONCURRENT_REVISION = "RESOLUTION_REFUSED_CONCURRENT_REVISION"
RESOLUTION_REFUSED_NOT_PERSISTED = "RESOLUTION_REFUSED_NOT_PERSISTED"
#: STAGE 7J-C — a reviewed location must name the project's CURRENT coordinate frame.
RESOLUTION_REFUSED_LOCATION_FRAME = "RESOLUTION_REFUSED_LOCATION_FRAME"
#: M59 — an attachment-placement answer whose frame identity is missing, not the frame in
#: force, or unreadable. A placement in a frame nobody declared is never applied.
RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME = (
    "RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME")
#: STAGE 7L-R — the named assembly's schedule could not be obtained from the project's recorded
#: evidence. A refusal about the project's STATE (like a concurrent revision), never a 500: the
#: request was well formed and the records simply do not support the answer. It is NOT an empty
#: schedule — "the records state nothing about this assembly" and "these records could not be
#: read" are different findings, and the second must never be presented as the first.
RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE = "RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE"
#: M51A — a verified welded result could not be recorded as review evidence (the bytes no
#: longer match their manifest, a version was not recorded, or the atomic evidence writer
#: refused). Nothing is recorded: the revision and its evidence commit together or not at all.
RESOLUTION_REFUSED_WELDED_EVIDENCE = "RESOLUTION_REFUSED_WELDED_EVIDENCE"
#: M67H — a project-scoped read/write met more than one review instance and the
#: request named none. It is the project's STATE (a 409), not a fault: the caller
#: can name the document/review instance and retry.
RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS = "RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS"
#: The declared job scope is not a subset of THIS project's current workflow, is empty,
#: duplicates an id, or omits the connection the URL addresses. Nothing is resolved.
RESOLUTION_REFUSED_PACKAGE_SCOPE = "RESOLUTION_REFUSED_PACKAGE_SCOPE"
#: A supplied source-evidence value could not be bound to the server's own recorded source
#: identity. This is a caller-claim refusal (422), never a 500 and never a silent drop.
RESOLUTION_REFUSED_SOURCE_EVIDENCE = "RESOLUTION_REFUSED_SOURCE_EVIDENCE"
#: M5A — the request named a reviewed bolt call-out but the addressed connection has no
#: optional bolt-call-out task in the resumed contract, or the same task was answered twice.
#: The call-out is never attached to a connection silently or applied twice.
RESOLUTION_REFUSED_BOLT_CALLOUT = "RESOLUTION_REFUSED_BOLT_CALLOUT"
#: M8B — the request named reviewed component placements but the addressed connection has
#: no optional placement task, the caller also answered that task, or the assembly
#: reference is missing/contradictory. Nothing is attached by guesswork.
RESOLUTION_REFUSED_COMPONENT_PLACEMENT = "RESOLUTION_REFUSED_COMPONENT_PLACEMENT"
#: M8D — the placement answer names a frame that is not the project's CURRENT frame (or
#: the frame is missing/ambiguous/unreadable). The answer is not applied and nothing is
#: recorded; the client refreshes the displayed frame and retries.
RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME = (
    "RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME")
#: M8G — the placement answer names an assembly that the project's recorded evidence (or an
#: approved membership decision) does not place one of its components in, or states no
#: occurrence quantity. A client-provided assembly id is never membership.
RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP = (
    "RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP")

RESOLUTION_REFUSALS = (
    RESOLUTION_REFUSED_PROJECT_UNKNOWN,
    RESOLUTION_REFUSED_NO_SUCH_CONNECTION,
    RESOLUTION_REFUSED_NO_REVIEW_LAYER,
    RESOLUTION_REFUSED_CONCURRENT_REVISION,
    RESOLUTION_REFUSED_NOT_PERSISTED,
    RESOLUTION_REFUSED_LOCATION_FRAME,
    RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME,
    RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE,
    RESOLUTION_REFUSED_WELDED_EVIDENCE,
    RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS,
    RESOLUTION_REFUSED_PACKAGE_SCOPE,
    RESOLUTION_REFUSED_SOURCE_EVIDENCE,
    RESOLUTION_REFUSED_BOLT_CALLOUT,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP,
)

# ---------------------------------------------------------------- outcome failure codes
# A failure that is part of a truthfully completed review, rather than a request that
# did not happen. Each names the step that did not deliver, so a caller can tell a
# recorded-but-undelivered artifact from a review that was never recorded.
ARTIFACT_NOT_VERIFIED = "ARTIFACT_NOT_VERIFIED"
ARTIFACT_READ_FAILED = "ARTIFACT_READ_FAILED"
ARTIFACT_UPLOAD_FAILED = "ARTIFACT_UPLOAD_FAILED"
ARTIFACT_HASH_MISSING = "ARTIFACT_HASH_MISSING"
ARTIFACT_UNSAFE_IDENTIFIER = "ARTIFACT_UNSAFE_IDENTIFIER"
ARTIFACT_HASH_MISMATCH = "ARTIFACT_HASH_MISMATCH"
POINTER_WRITE_FAILED = "POINTER_WRITE_FAILED"

OUTCOME_FAILURES = (
    ARTIFACT_NOT_VERIFIED,
    ARTIFACT_READ_FAILED,
    ARTIFACT_UPLOAD_FAILED,
    ARTIFACT_HASH_MISSING,
    ARTIFACT_UNSAFE_IDENTIFIER,
    ARTIFACT_HASH_MISMATCH,
    POINTER_WRITE_FAILED,
)

# ---------------------------------------------------------------- claim release codes
CLAIM_RELEASED = "CLAIM_RELEASED"


class ResolutionInputRefused(ValueError):
    """The request body was not a resolution request. Nothing was read or changed."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


class ResolutionRouteRefused(ValueError):
    """The request was well-formed but the project's own state refused it.

    `durable_artifact_path` is carried only on the one refusal where a durable artifact
    genuinely exists and the request still failed — a J22 write that did not land after a
    successful upload. It is stated so the caller learns the artifact is stored but
    unpointed, rather than being left to assume nothing was written anywhere.
    """

    def __init__(
        self, code: str, statement: str, *, durable_artifact_path: str | None = None
    ) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement
        self.durable_artifact_path = durable_artifact_path


# ======================================================================================
# The working-directory preflight — BEFORE the claim, BEFORE any resolution.
# ======================================================================================
def require_artifact_working_directory(working_dir: object = None) -> Path:
    """The configured artifact working directory, or a refusal. It creates nothing.

    This runs before the project claim is acquired, so a deployment that could not
    produce an artifact refuses the request while it still owns nothing: no claim is
    taken from a reviewer who could have used it, and no revision is consumed by a
    resolution whose AUTO outcome could never have been delivered.

    There is no default, no `/tmp` fallback and no current-working-directory
    fallback. Every one of those would be a decision about where a customer's
    fabrication drawing is written, and the decision is the deployment's to state,
    not this module's to guess.

    Parameters
    ----------
    working_dir
        Overrides `app.config.ARTIFACT_WORKING_DIR`. Injected by tests; production
        callers pass nothing, and the value is then read from the configuration at
        this moment rather than at import.

    Returns
    -------
    pathlib.Path
        The configured directory, absolute, already existing and writable.

    Raises
    ------
    ArtifactRefused
        J45's own codes, because these are J45's own rules:
        `ARTIFACT_REFUSED_NO_WORKING_DIR` when nothing is configured or the value is
        blank; `ARTIFACT_REFUSED_RELATIVE_WORKING_DIR` when it is not absolute;
        `ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR` when it does not exist, is not a
        directory, or cannot be written to. The non-existence case is the one this
        function refuses and `working_directory()` would have created.
    """
    if working_dir is None:
        from app.config import ARTIFACT_WORKING_DIR as working_dir

    if not isinstance(working_dir, (str, os.PathLike)) or (
        isinstance(working_dir, str) and not working_dir.strip()
    ):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NO_WORKING_DIR,
            "no artifact working directory is configured, so an AUTO outcome could never "
            "be stored. This is a deployment configuration, not a request error, and it "
            "is refused before the claim is taken and before any resolution is applied. "
            "There is no default and no fallback, by design.",
        )

    path = Path(working_dir)
    if not path.is_absolute():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_RELATIVE_WORKING_DIR,
            "the artifact working directory must be absolute; a relative path resolves "
            "against whatever directory the process happened to start in, which is how "
            "one deployment's drawings end up beside another's",
        )
    if not path.exists():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the configured artifact working directory {str(path)!r} does not exist. This "
            "preflight does not create it: a directory created at request time is one "
            "nobody chose, and the deployment that names it is the one that must have made "
            "it",
        )
    if not path.is_dir():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the configured artifact working directory {str(path)!r} exists and is not a "
            "directory",
        )
    if not os.access(path, os.W_OK | os.X_OK):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the configured artifact working directory {str(path)!r} is not writable by "
            "this process",
        )
    return path


# ======================================================================================
# The request body.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class ResolutionRequest:
    """One parsed request: the revision the caller holds, the answers it supplies, and the
    assembly the reviewer selected (STAGE 7L-R), when they selected one.

    `assembly_reference` is a HUMAN STATEMENT about which assembly this connection's sheet is
    drawn for. It is `None` when the reviewer named none — and then no assembly schedule is
    composed at all, which is the behaviour every existing caller already has. Nothing infers it.
    """

    expected_revision: int
    resolutions: tuple[HumanResolution, ...]
    assembly_reference: str | None = None
    #: Member marks whose single-part sheets the reviewer explicitly requested, in their own
    #: order and de-duplicated. Empty means no part sheets were requested.
    single_part_member_marks: tuple[str, ...] = ()
    #: M67F — the project/source engineering limitations the reviewer SUPPLIED with this
    #: request, in their own order and de-duplicated. They are reporting data for the package
    #: only; they never reach generation or a gate, and an empty tuple means none were supplied
    #: (which the response reports explicitly, never as complete).
    engineering_limitations: tuple[str, ...] = ()
    #: The declared job scope: connection package ids this request accepts/packages.
    #: None preserves the historical behaviour exactly. A declared tuple is canonicalised
    #: to workflow order; empty, duplicate, unknown or addressed-connection-missing scopes
    #: are refused before any resolution.
    scope_package_ids: tuple[str, ...] | None = None
    #: Reviewed source evidence, passed through to the existing resolver channels. They are
    #: OPTIONAL and never inferred; absent means the channel is NOT_SUPPLIED.
    source_issue: SourceIssueIdentity | None = None
    source_material_list: SourceMaterialList | None = None
    general_notes: tuple[str, ...] = ()
    general_notes_source: str | None = None
    drawing_date: datetime.date | None = None
    project_name: str | None = None
    #: An explicit reviewer-read GENERAL weld requirement, bound to this connection's own
    #: source drawing/page and validated before use. It records type/size/treatment only:
    #: never a location, joint, face, side, length or run. Absent means none was stated.
    reviewed_weld_requirement: WeldRequirement | None = None
    #: M5A — an explicit reviewer-read BOLT CALL-OUT, bound to this connection's recorded
    #: source drawing/page/detail and recorded through the connection's own review task.
    #: It is source evidence, never hardware and never a hole. Absent means none was stated.
    reviewed_bolt_specifications: tuple[ReviewedBoltCallout, ...] = ()
    #: M8B — an explicit reviewer-recorded component-placement answer for ONE assembly,
    #: bound to the reviewer's own assembly reference. It is recorded through the
    #: connection's `PROVIDE_COMPONENT_PLACEMENTS` task; absent means none was stated.
    reviewed_component_placements: ReviewedComponentPlacements | None = None


def _server_owned(payload: Mapping) -> list[str]:
    """Every server-owned field name this mapping names. Reported, never ignored."""
    return sorted(name for name in SERVER_OWNED_FIELDS if name in payload)


def _non_empty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def resolution_from_payload(payload: object, *, where: str) -> HumanResolution:
    """One resolution entry as a `HumanResolution`, or a refusal naming the entry.

    The four task fields are REQUIRED and the two vocabulary fields are checked for
    shape. The ANSWER's own shape is validated by the existing exception-resolution
    contract against the task's `answer_type` — this parser states what a resolution
    REQUEST is, and leaves what an answer MEANS to the layer that already decides it.
    """
    if not isinstance(payload, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_RESOLUTION_NOT_A_MAPPING,
            f"{where} is {type(payload).__name__} rather than an object; a resolution is "
            "one task's answer",
        )
    owned = _server_owned(payload)
    if owned:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"{where} names {owned}, which the server establishes from the authenticated "
            "request and never accepts from a caller",
        )
    unknown = sorted(
        name for name in payload if name not in RESOLUTION_FIELDS
    )
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"{where} carries {unknown}, which is not a field of a resolution "
            f"({list(RESOLUTION_FIELDS)})",
        )
    missing = [name for name in REQUIRED_RESOLUTION_FIELDS if name not in payload]
    if missing:
        raise ResolutionInputRefused(
            INPUT_REFUSED_MISSING_TASK_FIELD,
            f"{where} is missing {missing}; a resolution names the task it answers and the "
            "answer it gives, and an answer is never assembled from a partial entry",
        )
    for name in ("task_id", "task_type", "answer_type"):
        if not _non_empty_text(payload[name]):
            raise ResolutionInputRefused(
                INPUT_REFUSED_MISSING_TASK_FIELD,
                f"{where}.{name} is {payload[name]!r}; a task identity and an answer type "
                "are non-empty strings",
            )
    evidence = payload.get("evidence", "")
    if not isinstance(evidence, str):
        raise ResolutionInputRefused(
            INPUT_REFUSED_MISSING_TASK_FIELD,
            f"{where}.evidence is {type(evidence).__name__} rather than a string; the "
            "reviewer's stated source is free text",
        )
    # M67H — the identity becomes a local filename stem, so it is validated HERE,
    # before the claim and before any generation. Refuse rather than sanitise: a
    # rewritten name would no longer be the identity the reviewer recorded.
    if payload["answer_type"] == ANSWER_CONNECTION_IDENTITY:
        try:
            validate_connection_identifier(payload.get("answer"))
        except ValueError as refused:
            raise ResolutionInputRefused(
                INPUT_REFUSED_CONNECTION_IDENTITY,
                f"{where}.answer: {refused}",
            ) from None
    return HumanResolution(
        task_id=payload["task_id"],
        task_type=payload["task_type"],
        answer_type=payload["answer_type"],
        answer=payload["answer"],
        evidence=evidence,
    )


def _source_issue_from_payload(payload: object, where: str) -> SourceIssueIdentity:
    """One reviewed source-issue identity, or a request refusal. Never a traceback."""
    if not isinstance(payload, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} is {type(payload).__name__} rather than an object",
        )
    allowed = {"document_sha256", "drawing_number", "revision", "issue_status",
               "issue_date", "citation"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} carries {unknown}; the server owns project/document identity and "
            "refuses it from the body",
        )
    for key in ("document_sha256", "drawing_number", "citation"):
        if not _non_empty_text(payload.get(key)):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.{key} must be a non-empty string; a source identity without its "
                "citation is not recordable",
            )
    issue_date = None
    if payload.get("issue_date") is not None:
        if not isinstance(payload["issue_date"], str):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.issue_date must be an ISO date string or null",
            )
        try:
            issue_date = datetime.date.fromisoformat(payload["issue_date"])
        except ValueError:
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.issue_date is not an ISO date (YYYY-MM-DD)",
            ) from None
    try:
        return SourceIssueIdentity(
            document_sha256=payload["document_sha256"].strip(),
            drawing_number=payload["drawing_number"].strip(),
            revision=payload.get("revision"),
            issue_status=payload.get("issue_status", ISSUE_UNKNOWN),
            issue_date=issue_date,
            citation=payload["citation"].strip(),
        )
    except (TypeError, ValueError) as error:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE, f"{where}: {error}") from None


def _weld_requirement_from_payload(payload: object, where: str) -> WeldRequirement:
    """One reviewed GENERAL weld requirement, or a request refusal.

    It records what the source states about the requirement — type, size, all-round and
    default-scope treatment, and the source address — and nothing else. A location, joint,
    face, side, length or run is refused by name rather than ignored.
    """
    if not isinstance(payload, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} is {type(payload).__name__} rather than an object",
        )
    allowed = {"weld_type", "size_mm", "all_round", "default_scope",
               "source_drawing", "source_page", "source_notes_block"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} carries {unknown}; a weld requirement records a type, size, treatment "
            "flags and source only — never a location, joint, side, length or run",
        )
    for key in ("weld_type", "size_mm", "all_round", "default_scope"):
        if key not in payload:
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.{key} is required; the captured weld reading never fills it",
            )
    try:
        validate_weld_requirement(
            weld_type=payload.get("weld_type"), size_mm=payload.get("size_mm"),
            all_round=payload.get("all_round"), default_scope=payload.get("default_scope"),
            source_drawing=payload.get("source_drawing"),
            source_page=payload.get("source_page"),
            source_notes_block=payload.get("source_notes_block"),
        )
        return WeldRequirement(
            weld_type=payload["weld_type"], size_mm=float(payload["size_mm"]),
            all_round=payload["all_round"], default_scope=payload["default_scope"],
            source_drawing=payload.get("source_drawing"),
            source_page=payload.get("source_page"),
            source_notes_block=payload.get("source_notes_block"),
        )
    except (TypeError, ValueError) as error:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE, f"{where}: {error}") from None


@dataclasses.dataclass(frozen=True)
class ReviewedBoltCallout:
    """One reviewer-read BOLT CALL-OUT and the evidence they state for it.

    `specification` is the M5 `BoltSpecification` (literal call-out, quantity, nominal
    designation, verbatim grade token and declared source address). `evidence` is the
    reviewer's own source statement, required because a reviewed call-out is never recorded
    unsupported. Nothing here is physical hardware and nothing is taken from the AI
    `bolts[]` observation.
    """

    specification: BoltSpecification
    evidence: str


_BOLT_CALLOUT_ANSWER_FIELDS = (
    "source_callout", "quantity", "nominal_size", "grade_token", "source_binding")


def _reviewed_bolt_callouts_from_payload(
    payload: object, where: str,
) -> tuple[ReviewedBoltCallout, ...]:
    """One reviewed BOLT CALL-OUT request payload, or a request refusal.

    The payload is a one-entry list — the review contract records ONE call-out per task.
    Each entry names the literal call-out, its structured values, its declared source
    binding and the reviewer's own evidence. The M5 parser is reused; the literal is
    re-parsed and every structured field must equal it. AI `bolts[]` values are never read.
    """
    if isinstance(payload, (str, bytes)) or not isinstance(payload, (list, tuple)):
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where} is {type(payload).__name__} rather than a list of call-out objects",
        )
    if not payload:
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where} is empty; a caller that names it has asked to record a call-out",
        )
    if len(payload) != 1:
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where} carries {len(payload)} call-outs; the review contract records ONE "
            "call-out per connection and this request cannot choose which one an answer "
            "would be",
        )
    entry = payload[0]
    if not isinstance(entry, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where}[0] is {type(entry).__name__} rather than an object",
        )
    allowed = set(_BOLT_CALLOUT_ANSWER_FIELDS) | {"evidence"}
    unknown = sorted(set(entry) - allowed)
    missing = sorted(allowed - set(entry))
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where}[0] carries {unknown}; a reviewed call-out records the literal, its "
            "values, its declared source address and the reviewer's evidence only",
        )
    if missing:
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where}[0] is missing {missing}",
        )
    evidence = entry.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT,
            f"{where}[0].evidence must be the reviewer's non-empty source evidence",
        )
    try:
        specification = bolt_specification_from_answer(
            {name: entry[name] for name in _BOLT_CALLOUT_ANSWER_FIELDS})
    except (TypeError, ValueError) as error:
        raise ResolutionInputRefused(
            INPUT_REFUSED_BOLT_CALLOUT, f"{where}[0]: {error}") from None
    return (ReviewedBoltCallout(specification=specification,
                                evidence=evidence.strip()),)


@dataclasses.dataclass(frozen=True)
class ReviewedComponentPlacements:
    """One request-supplied reviewed placement answer for ONE assembly (M8B).

    `answer` is the exact recorded-answer shape (`assembly_id`, `components`); `evidence`
    is the reviewer's own source evidence. Neither carries a server-owned field: the
    project, revision, reviewer, decision id and placement provenance are assigned when the
    answer is recorded.
    """

    assembly_id: str
    answer: Mapping[str, object]
    evidence: str


def _reviewed_component_placements_from_payload(
    payload: object, where: str,
) -> ReviewedComponentPlacements:
    """One assembly's reviewed placements, or a request refusal. Never a traceback."""
    if not isinstance(payload, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT,
            f"{where} is {type(payload).__name__} rather than an object",
        )
    allowed = {"assembly_id", "components", "evidence"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT,
            f"{where} carries {unknown}; a reviewed placement request states the assembly, "
            "one components[] entry per occurrence, and the reviewer's evidence only",
        )
    missing = sorted(allowed - set(payload))
    if missing:
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT, f"{where} is missing {missing}")
    assembly_id = payload["assembly_id"]
    if not isinstance(assembly_id, str) or not assembly_id.strip():
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT,
            f"{where}.assembly_id must be the reviewer's non-empty assembly reference",
        )
    evidence = payload["evidence"]
    if not isinstance(evidence, str) or not evidence.strip():
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT,
            f"{where}.evidence must be the reviewer's non-empty source evidence",
        )
    answer = {"assembly_id": assembly_id.strip(), "components": payload["components"]}
    try:
        component_placements_from_answer(
            answer, project_id="VALIDATION_ONLY", assembly_id=assembly_id.strip(),
            reviewer="VALIDATION_ONLY")
    except (TypeError, ValueError) as error:
        raise ResolutionInputRefused(
            INPUT_REFUSED_COMPONENT_PLACEMENT, f"{where}: {error}") from None
    return ReviewedComponentPlacements(
        assembly_id=assembly_id.strip(), answer=answer, evidence=evidence.strip())


def _source_material_list_from_payload(payload: object, where: str) -> SourceMaterialList:
    """One reviewed source material list, or a request refusal. Never a traceback."""
    if not isinstance(payload, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} is {type(payload).__name__} rather than an object",
        )
    allowed = {"rows", "source_citation", "source_document_sha256", "source_drawing_id",
               "source_page", "stated_total_area_m2", "stated_total_weight_kg"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where} carries {unknown}; only the established source-list fields are accepted",
        )
    supplied_rows = payload.get("rows")
    if (isinstance(supplied_rows, (str, bytes))
            or not isinstance(supplied_rows, Sequence) or not supplied_rows):
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            f"{where}.rows must be a non-empty list of source rows",
        )
    row_allowed = {"mark", "section", "grade", "length_mm", "quantity", "area_m2",
                   "source_weight_kg", "source_citation", "source_document_sha256"}
    rows = []
    for index, row in enumerate(supplied_rows):
        if not isinstance(row, Mapping):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.rows[{index}] is {type(row).__name__} rather than an object",
            )
        row_unknown = sorted(set(row) - row_allowed)
        if row_unknown:
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.rows[{index}] carries {row_unknown}",
            )
        try:
            rows.append(SourceMaterialListRow(**{
                key: value for key, value in row.items() if key in row_allowed}))
        except (TypeError, ValueError) as error:
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                f"{where}.rows[{index}]: {error}",
            ) from None
    try:
        return SourceMaterialList(
            rows=tuple(rows),
            source_citation=payload.get("source_citation"),
            source_document_sha256=payload.get("source_document_sha256"),
            source_drawing_id=payload.get("source_drawing_id"),
            source_page=payload.get("source_page"),
            stated_total_area_m2=payload.get("stated_total_area_m2"),
            stated_total_weight_kg=payload.get("stated_total_weight_kg"),
        )
    except (TypeError, ValueError) as error:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE, f"{where}: {error}") from None


def parse_resolution_request(body: object) -> ResolutionRequest:
    """The body as a `ResolutionRequest`, or a refusal. Reads nothing, changes nothing.

    The revision is REQUIRED and must be a whole number: a request that does not say
    which revision it decided against is a request whose staleness cannot be judged, and
    defaulting it to "the current one" would let a stale click be applied as if it were
    current.
    """
    if not isinstance(body, Mapping):
        raise ResolutionInputRefused(
            INPUT_REFUSED_NOT_A_MAPPING,
            f"the request body is {type(body).__name__} rather than an object",
        )
    owned = _server_owned(body)
    if owned:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SERVER_OWNED_FIELD,
            f"the request body names {owned}. The project comes from the URL, the "
            "connection from the resumed workflow, the reviewer from the access token, "
            "and every status from the gates — none of them is ever taken from a caller",
        )
    unknown = sorted(name for name in body if name not in REQUEST_FIELDS)
    if unknown:
        raise ResolutionInputRefused(
            INPUT_REFUSED_UNKNOWN_FIELD,
            f"the request body carries {unknown}; a resolution request is "
            f"{list(REQUEST_FIELDS)}",
        )

    expected_revision = body.get("expected_revision")
    if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
        raise ResolutionInputRefused(
            INPUT_REFUSED_EXPECTED_REVISION,
            f"expected_revision is {expected_revision!r}; it is the review revision this "
            "decision was made against, and a request that does not state one cannot be "
            "judged stale",
        )

    supplied = body.get("resolutions")
    if not isinstance(supplied, Sequence) or isinstance(supplied, (str, bytes)):
        raise ResolutionInputRefused(
            INPUT_REFUSED_NO_RESOLUTIONS,
            f"resolutions is {type(supplied).__name__} rather than a list; a resolve "
            "records the human answers it was given",
        )
    if not supplied:
        # M8D — a PLACEMENTS-ONLY resolve is a real human answer: the request field is
        # converted into the connection's own task resolution before the workflow runs.
        # It is permitted only when that field is present; an empty request that records
        # nothing is still refused.
        if not isinstance(body.get("reviewed_component_placements"), Mapping):
            raise ResolutionInputRefused(
                INPUT_REFUSED_NO_RESOLUTIONS,
                "resolutions is empty. A connection is resolved at most once, and a resolve "
                "that records no human answer would consume that single attempt and process "
                "nothing",
            )
    answers = tuple(
        resolution_from_payload(entry, where=f"resolutions[{index}]")
        for index, entry in enumerate(supplied)
    )

    # STAGE 7L-R — the assembly the REVIEWER selected. Absent is the ordinary case and means
    # "no assembly schedule was asked for": every caller that has never heard of this field
    # resolves exactly as it did before. Present-but-unusable is REFUSED rather than read as
    # absent, because a caller who names the field has asked for a schedule and silence would
    # be a different answer to the one they asked for.
    assembly_reference: str | None = None
    if "assembly_reference" in body:
        candidate = body["assembly_reference"]
        if not _non_empty_text(candidate):
            raise ResolutionInputRefused(
                INPUT_REFUSED_ASSEMBLY_REFERENCE,
                f"assembly_reference is {candidate!r}; it is the assembly the reviewer "
                "selected for this connection's sheet, and a request that names the field "
                "must name an assembly. Omit the field entirely to ask for no assembly "
                "schedule — it is never inferred from the connection, the marks or the "
                "captures",
            )
        assembly_reference = candidate.strip()

    # M67E — the optional part-sheet request. Absent is the ordinary case and means no part
    # sheets. Present but not a list of non-empty strings is REFUSED: a caller that asks for
    # part sheets must name them, and a malformed list is never silently read as none. A
    # repeated mark is REFUSED rather than collapsed (M6): one request could mean one
    # component at qty 2 or two components with the same mark, and the route never chooses.
    # The dispatch validates that each named mark exists in the reviewed assembly and records
    # a controlled generation failure when it does not.
    single_part_member_marks: tuple[str, ...] = ()
    if "single_part_member_marks" in body:
        supplied_marks = body["single_part_member_marks"]
        if isinstance(supplied_marks, (str, bytes)) or not isinstance(
                supplied_marks, Sequence):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS,
                f"single_part_member_marks is {type(supplied_marks).__name__} rather than "
                "a list of member marks; a request that names the field must name the part "
                "sheets it asks for. Omit the field entirely to request none — it is never "
                "inferred from the connection, the assembly or the captures",
            )
        ordered: list[str] = []
        for index, mark in enumerate(supplied_marks):
            if not _non_empty_text(mark):
                raise ResolutionInputRefused(
                    INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS,
                    f"single_part_member_marks[{index}] is {mark!r}; every part-sheet mark "
                    "must be a non-empty string",
                )
            candidate = mark.strip()
            if candidate in ordered:
                raise ResolutionInputRefused(
                    INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS,
                    f"single_part_member_marks[{index}] repeats {candidate!r}; a duplicate "
                    "part-sheet request is ambiguous (one component at qty 2, or two with "
                    "the same mark) and is refused rather than collapsed",
                )
            ordered.append(candidate)
        single_part_member_marks = tuple(ordered)

    # M67F — the optional project/source limitations the reviewer SUPPLIED. Absent means
    # none were supplied, and the package response says so explicitly. Present but not a
    # list of non-empty strings is refused. The list is de-duplicated in first-appearance
    # order; it is never read as an attestation of completeness and never reaches 7AJ.
    engineering_limitations: tuple[str, ...] = ()
    if "engineering_limitations" in body:
        supplied_limitations = body["engineering_limitations"]
        if isinstance(supplied_limitations, (str, bytes)) or not isinstance(
                supplied_limitations, Sequence):
            raise ResolutionInputRefused(
                INPUT_REFUSED_ENGINEERING_LIMITATIONS,
                f"engineering_limitations is {type(supplied_limitations).__name__} rather "
                "than a list of limitation statements; omit the field entirely to supply "
                "none",
            )
        ordered_limitations: list[str] = []
        for index, limitation in enumerate(supplied_limitations):
            if not _non_empty_text(limitation):
                raise ResolutionInputRefused(
                    INPUT_REFUSED_ENGINEERING_LIMITATIONS,
                    f"engineering_limitations[{index}] is {limitation!r}; every limitation "
                    "must be a non-empty string",
                )
            candidate = limitation.strip()
            if candidate not in ordered_limitations:
                ordered_limitations.append(candidate)
        engineering_limitations = tuple(ordered_limitations)

    # ---- THE DECLARED JOB SCOPE. Optional; absent preserves the historical behaviour.
    # ---- Present must be a non-empty list of unique, non-empty connection package ids.
    # ---- The ids are validated against the CURRENT workflow later, after the resume.
    scope_package_ids: tuple[str, ...] | None = None
    if "scope_package_ids" in body:
        supplied_scope = body["scope_package_ids"]
        if isinstance(supplied_scope, (str, bytes)) or not isinstance(
                supplied_scope, Sequence):
            raise ResolutionInputRefused(
                INPUT_REFUSED_PACKAGE_SCOPE,
                "scope_package_ids must be a list of connection package ids; the field is "
                "never read as a single id or as no scope",
            )
        ordered_scope: list[str] = []
        for index, candidate in enumerate(supplied_scope):
            if not _non_empty_text(candidate):
                raise ResolutionInputRefused(
                    INPUT_REFUSED_PACKAGE_SCOPE,
                    f"scope_package_ids[{index}] is {candidate!r}; every scope member is a "
                    "non-empty connection package id",
                )
            package_id_candidate = candidate.strip()
            if package_id_candidate in ordered_scope:
                raise ResolutionInputRefused(
                    INPUT_REFUSED_PACKAGE_SCOPE,
                    f"scope_package_ids names {package_id_candidate!r} more than once; the "
                    "scope's cardinality is part of the job it declares",
                )
            ordered_scope.append(package_id_candidate)
        if not ordered_scope:
            raise ResolutionInputRefused(
                INPUT_REFUSED_PACKAGE_SCOPE,
                "scope_package_ids is empty; a job over no connection has no output",
            )
        scope_package_ids = tuple(ordered_scope)

    # ---- REVIEWED SOURCE EVIDENCE. Every channel is optional; absent means NOT_SUPPLIED.
    # ---- Each payload is validated by the established constructor, never trusted raw.
    source_issue: SourceIssueIdentity | None = None
    if "source_issue" in body:
        source_issue = _source_issue_from_payload(body["source_issue"], "source_issue")

    source_material_list: SourceMaterialList | None = None
    if "source_material_list" in body:
        source_material_list = _source_material_list_from_payload(
            body["source_material_list"], "source_material_list")

    general_notes: tuple[str, ...] = ()
    general_notes_source: str | None = None
    if "general_notes" in body or "general_notes_source" in body:
        if "general_notes" not in body or not _non_empty_text(
                body.get("general_notes_source")):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                "general_notes and general_notes_source are supplied together: a note "
                "without its source is not recordable",
            )
        supplied_notes = body["general_notes"]
        if (isinstance(supplied_notes, (str, bytes))
                or not isinstance(supplied_notes, Sequence) or not supplied_notes):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                "general_notes must be a non-empty list of note strings",
            )
        ordered_notes = []
        for index, note in enumerate(supplied_notes):
            if not _non_empty_text(note):
                raise ResolutionInputRefused(
                    INPUT_REFUSED_SOURCE_EVIDENCE,
                    f"general_notes[{index}] is {note!r}; every note is a non-empty string",
                )
            ordered_notes.append(note.strip())
        general_notes = tuple(ordered_notes)
        general_notes_source = body["general_notes_source"].strip()

    drawing_date: datetime.date | None = None
    if "drawing_date" in body:
        if not isinstance(body["drawing_date"], str):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                "drawing_date must be an ISO date string (YYYY-MM-DD)",
            )
        try:
            drawing_date = datetime.date.fromisoformat(body["drawing_date"])
        except ValueError:
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                "drawing_date is not an ISO date (YYYY-MM-DD)",
            ) from None

    project_name: str | None = None
    if "project_name" in body:
        if not _non_empty_text(body["project_name"]):
            raise ResolutionInputRefused(
                INPUT_REFUSED_SOURCE_EVIDENCE,
                "project_name must be a non-empty string",
            )
        project_name = body["project_name"].strip()

    reviewed_weld_requirement: WeldRequirement | None = None
    if "reviewed_weld_requirement" in body:
        reviewed_weld_requirement = _weld_requirement_from_payload(
            body["reviewed_weld_requirement"], "reviewed_weld_requirement")

    reviewed_bolt_specifications: tuple[ReviewedBoltCallout, ...] = ()
    if "reviewed_bolt_specifications" in body:
        reviewed_bolt_specifications = _reviewed_bolt_callouts_from_payload(
            body["reviewed_bolt_specifications"], "reviewed_bolt_specifications")

    reviewed_component_placements: ReviewedComponentPlacements | None = None
    if "reviewed_component_placements" in body:
        reviewed_component_placements = _reviewed_component_placements_from_payload(
            body["reviewed_component_placements"], "reviewed_component_placements")
        if assembly_reference is not None \
                and reviewed_component_placements.assembly_id != assembly_reference:
            raise ResolutionInputRefused(
                INPUT_REFUSED_COMPONENT_PLACEMENT,
                "reviewed_component_placements.assembly_id "
                f"{reviewed_component_placements.assembly_id!r} disagrees with the "
                f"request's assembly_reference {assembly_reference!r}; a placement is "
                "recorded against exactly one assembly",
            )

    # The existing builders refuse these combinations; refusing them at the request
    # boundary keeps a caller-claim mistake a 422 instead of a 500.
    if source_material_list is not None and assembly_reference is not None:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            "source_material_list and assembly_reference cannot both be supplied: the "
            "established builders refuse a source material list together with an assembly "
            "schedule",
        )
    if general_notes and assembly_reference is not None:
        raise ResolutionInputRefused(
            INPUT_REFUSED_SOURCE_EVIDENCE,
            "general_notes and assembly_reference cannot both be supplied: the established "
            "builders refuse source notes together with an assembly schedule",
        )

    return ResolutionRequest(
        expected_revision=expected_revision, resolutions=answers,
        assembly_reference=assembly_reference,
        single_part_member_marks=single_part_member_marks,
        engineering_limitations=engineering_limitations,
        scope_package_ids=scope_package_ids,
        source_issue=source_issue,
        source_material_list=source_material_list,
        general_notes=general_notes,
        general_notes_source=general_notes_source,
        drawing_date=drawing_date,
        project_name=project_name,
        reviewed_weld_requirement=reviewed_weld_requirement,
        reviewed_bolt_specifications=reviewed_bolt_specifications,
        reviewed_component_placements=reviewed_component_placements,
    )


# ======================================================================================
# The outcome.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class ProductionResolutionOutcome:
    """One completed production resolution, as this request performed it.

    `review_revision` is the revision J22 RECORDED — the workflow's own new revision,
    carried by the snapshot the writer accepted. The store does not read the revision
    back (the RPC returns void and `record_project_review` returns the snapshot it was
    given), so a lost response AFTER a committed write is indistinguishable here from a
    refusal; that remains a stated limitation, not an attribution. `generated_files`
    carries DURABLE identities only: for an AUTO that delivered, the one Storage object
    this request stored; for every other outcome, nothing. A local working path is never
    part of this object, and there is no field it could occupy.
    """

    project_id: str
    review_revision: int
    review_package_id: str
    connection_id: str | None
    decision: str
    output_status: str | None
    verification_status: str | None
    generated_files: tuple[str, ...]
    blocker_codes: tuple[str, ...]
    warning_codes: tuple[str, ...]
    durable_artifact_path: str | None
    pointer_recorded: bool
    claim_release: str
    failures: tuple[str, ...] = ()
    #: M50 — the dedicated WELDED dispatch outcome/refusal, when this connection took that
    #: path. None for every other connection, and omitted from the wire form in that case so
    #: existing responses are unchanged. It contains geometry/verification evidence only —
    #: never a local path, and never an approval or fabrication-release claim.
    welded: dict[str, Any] | None = None
    #: M67E — the accepted fabrication package this request composed, or the explicit reason
    #: it composed none. None only for an outcome built outside the production composition
    #: (the existing wire shape is then unchanged). The dict carries package status, delivery
    #: status, manifest, per-artifact durable paths and hashes, failures and limitations.
    package: dict[str, Any] | None = None
    package_failures: tuple[str, ...] = ()
    #: M67G — the instance-scoped durable reference for the connection artifact. It names
    #: the review instance/revision/package the path belongs to, so a caller never has to
    #: infer attribution from the project-level pointer (which is a last-write convenience,
    #: not a per-instance reference). None when no durable artifact was stored.
    artifact_reference: dict[str, Any] | None = None
    #: The declared job scope and every known connection it did NOT evaluate. Empty for a
    #: request that declared no scope, so existing responses are unchanged.
    scope_package_ids: tuple[str, ...] = ()
    excluded_connections: tuple[dict[str, Any], ...] = ()
    #: M8D — the recorded placement composition for this connection, when one was recorded.
    #: It carries the projection's context/completeness, the generated sheet filename and
    #: the independent verification result; None for connections with no placement answer.
    placement: dict[str, Any] | None = None

    def to_response(self) -> dict[str, Any]:
        """The wire form. Every field below is one a caller may see.

        There is no claim token, no holder, no credential, no local path and no raw
        authorization value anywhere in this dictionary, and no field of this object
        holds one to be leaked here.
        """
        response = {
            "project_id": self.project_id,
            "review_revision": self.review_revision,
            "review_package_id": self.review_package_id,
            "connection_id": self.connection_id,
            "decision": self.decision,
            "output_status": self.output_status,
            "verification_status": self.verification_status,
            "generated_files": list(self.generated_files),
            "blocker_codes": list(self.blocker_codes),
            "warning_codes": list(self.warning_codes),
            "durable_artifact_path": self.durable_artifact_path,
            "pointer_recorded": self.pointer_recorded,
            "claim_release": self.claim_release,
            "failures": list(self.failures),
        }
        # ADDITIVE and only when the connection actually took the M50 path, so every
        # existing response stays byte-identical.
        if self.welded is not None:
            # M67F — the welded detail is client-visible too; scrub paths, URLs and raw
            # exception/provider markers from it without changing its verified identities.
            response["welded"] = _scrub_wire_value(self.welded)
        # M67E — ADDITIVE package delivery. The field is present for every REAL production
        # resolve (including the explicit "not attempted" reasons); an outcome built outside
        # the production composition keeps the old response shape.
        if self.package is not None:
            response["package"] = self.package
            response["package_failures"] = list(self.package_failures)
        if self.artifact_reference is not None:
            response["artifact_reference"] = _scrub_wire_value(self.artifact_reference)
        if self.placement is not None:
            response["placement"] = _scrub_wire_value(self.placement)
        if self.scope_package_ids:
            response["scope"] = _scrub_wire_value({
                "package_ids": list(self.scope_package_ids),
                "excluded_connections": list(self.excluded_connections),
                "project_wide_acceptance": False,
                "statement": (
                    "ACCEPTED/READY applies only to the declared job scope. The listed known "
                    "connections were not evaluated, accepted, rejected or packaged by this "
                    "job."
                ),
            })
        return response


# ======================================================================================
# M67E — THE ACCEPTED FABRICATION PACKAGE, COMPOSED IN THE SAME RESOLVE REQUEST.
# ======================================================================================
#: The package status vocabulary reuses 7AR's own READY/BLOCKED/REFUSED values and adds the
#: ONE state 7AR does not have: NOT_ATTEMPTED, meaning this request deliberately did not ask
#: the package builder. It is never a synonym for READY.
PACKAGE_STATUS_NOT_ATTEMPTED = "NOT_ATTEMPTED"
PACKAGE_STATUSES = (
    PACKAGE_STATUS_READY, PACKAGE_STATUS_BLOCKED, PACKAGE_STATUS_REFUSED,
    PACKAGE_STATUS_NOT_ATTEMPTED,
)

#: Delivery is a SEPARATE fact from the package builder's verdict. A READY package whose
#: uploads failed is READY + FAILED delivery, never READY deliverable.
PACKAGE_DELIVERY_COMPLETE = "COMPLETE"
PACKAGE_DELIVERY_PARTIAL = "PARTIAL"
PACKAGE_DELIVERY_FAILED = "FAILED"
PACKAGE_DELIVERY_NOT_ATTEMPTED = "NOT_ATTEMPTED"
PACKAGE_DELIVERY_STATUSES = (
    PACKAGE_DELIVERY_COMPLETE, PACKAGE_DELIVERY_PARTIAL, PACKAGE_DELIVERY_FAILED,
    PACKAGE_DELIVERY_NOT_ATTEMPTED,
)

PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION = "PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION"
#: A declared scope is unusable for this workflow (the request-level validation normally
#: refuses it before composition; this is the defensive composition-side code).
PACKAGE_NOT_ATTEMPTED_SCOPE = "PACKAGE_NOT_ATTEMPTED_SCOPE"
#: A supplied source-evidence value or a supplied limitation did not reach the built
#: package/manifest. Delivery is refused; nothing is uploaded.
PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED = "PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED"
PACKAGE_NOT_ATTEMPTED_DECISION = "PACKAGE_NOT_ATTEMPTED_DECISION"
PACKAGE_NOT_ATTEMPTED_NOT_GENERATED = "PACKAGE_NOT_ATTEMPTED_NOT_GENERATED"
PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED = "PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED"
PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE = "PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE"
PACKAGE_NOT_ATTEMPTED_ACCEPTANCE = "PACKAGE_NOT_ATTEMPTED_ACCEPTANCE"
PACKAGE_BUILD_BLOCKED = "PACKAGE_BUILD_BLOCKED"
PACKAGE_BUILD_REFUSED = "PACKAGE_BUILD_REFUSED"
PACKAGE_BUILD_FAILED = "PACKAGE_BUILD_FAILED"
PACKAGE_NO_ARTIFACTS = "PACKAGE_NO_ARTIFACTS"
PACKAGE_ARTIFACT_READ_FAILED = "PACKAGE_ARTIFACT_READ_FAILED"
PACKAGE_ARTIFACT_SHA256_MISMATCH = "PACKAGE_ARTIFACT_SHA256_MISMATCH"
#: Per-artifact durability outcomes. A prior connection's verified artifact was
#: required by the package but could not be recovered from durable Storage, or its
#: recorded references were incomplete/ambiguous.
PACKAGE_ARTIFACT_NOT_FOUND = "PACKAGE_ARTIFACT_NOT_FOUND"
PACKAGE_ARTIFACT_MATERIALIZATION_FAILED = "PACKAGE_ARTIFACT_MATERIALIZATION_FAILED"
PACKAGE_ARTIFACT_REFERENCE_MISSING = "PACKAGE_ARTIFACT_REFERENCE_MISSING"
PACKAGE_ARTIFACT_REFERENCE_MISMATCH = "PACKAGE_ARTIFACT_REFERENCE_MISMATCH"
PACKAGE_ARTIFACT_ATTRIBUTION_AMBIGUOUS = "PACKAGE_ARTIFACT_ATTRIBUTION_AMBIGUOUS"
PACKAGE_UPLOAD_REFUSED = "PACKAGE_UPLOAD_REFUSED"
PACKAGE_UPLOAD_FAILED = "PACKAGE_UPLOAD_FAILED"
#: M67F — the package drawing's durable identity is already occupied by an object this
#: request did not write. The existing object was not read, replaced or deleted.
PACKAGE_UPLOAD_COLLISION = "PACKAGE_UPLOAD_COLLISION"
#: M67F — the connection's AUTO artifact was never stored, so no deliverable exists to
#: package. Distinct from "not generated" and "not verified": those say why no artifact was
#: produced; these say why a produced artifact is not a project deliverable.
PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT = (
    "PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT")
PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT = (
    "PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT")
PACKAGE_NOT_ATTEMPTED_NOT_POINTERED = "PACKAGE_NOT_ATTEMPTED_NOT_POINTERED"
#: A PRIOR connection carries no valid recorded pointer observation. This is deliberately
#: distinct from NOT_POINTERED: "the column no longer names this connection" is UNKNOWN,
#: not proof that the connection was never pointed.
PACKAGE_POINTER_ATTESTATION_MISSING = "PACKAGE_POINTER_ATTESTATION_MISSING"
#: Closed DETAIL codes (not failure codes) for a per-artifact record.
PACKAGE_ARTIFACT_MISSING = "PACKAGE_ARTIFACT_MISSING"
PACKAGE_ARTIFACT_UNREADABLE = "PACKAGE_ARTIFACT_UNREADABLE"
PACKAGE_UPLOAD_STORAGE_ERROR = "PACKAGE_UPLOAD_STORAGE_ERROR"

PACKAGE_FAILURES = (
    PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION,
    PACKAGE_NOT_ATTEMPTED_SCOPE,
    PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED,
    PACKAGE_NOT_ATTEMPTED_DECISION,
    PACKAGE_NOT_ATTEMPTED_NOT_GENERATED,
    PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED,
    PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE,
    PACKAGE_NOT_ATTEMPTED_ACCEPTANCE,
    PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT,
    PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT,
    PACKAGE_NOT_ATTEMPTED_NOT_POINTERED,
    PACKAGE_POINTER_ATTESTATION_MISSING,
    PACKAGE_BUILD_BLOCKED,
    PACKAGE_BUILD_REFUSED,
    PACKAGE_BUILD_FAILED,
    PACKAGE_NO_ARTIFACTS,
    PACKAGE_ARTIFACT_READ_FAILED,
    PACKAGE_ARTIFACT_SHA256_MISMATCH,
    PACKAGE_ARTIFACT_NOT_FOUND,
    PACKAGE_ARTIFACT_MATERIALIZATION_FAILED,
    PACKAGE_ARTIFACT_REFERENCE_MISSING,
    PACKAGE_ARTIFACT_REFERENCE_MISMATCH,
    PACKAGE_ARTIFACT_ATTRIBUTION_AMBIGUOUS,
    PACKAGE_UPLOAD_REFUSED,
    PACKAGE_UPLOAD_FAILED,
    PACKAGE_UPLOAD_COLLISION,
)

SOURCE_EVIDENCE_SUPPLIED = "SUPPLIED"
SOURCE_EVIDENCE_NOT_SUPPLIED = "NOT_SUPPLIED"
SOURCE_EVIDENCE_NOT_ASSERTED = "NOT_ASSERTED"
FABRICATOR_ACCEPTANCE_NOT_RUN = "NOT_RUN"

#: The one limitation this slice can truthfully state about EVERY package it composes. It is
#: a statement about the package's scope, not an engineering finding, and it never changes a
#: package status. The package manifest's own readiness block already carries the same two
#: false flags.
PRODUCTION_PACKAGE_LIMITATION = (
    "The package is composed from the accepted, 7AG-verified artifacts of this resolve "
    "request. It is not engineering approval or fabrication readiness, and the source "
    "issue's approval status is not asserted by this route.")

#: M67F — the package response NEVER publishes a raw exception, a local path or a provider
#: detail. These helpers are the single place that decides what a wire string may contain.
#: The primary control is that the callers publish closed codes and static statements; this
#: scrubber is the defensive second layer over free-text provenance/limitation values.
_WIRE_CODE_PATTERN = r"[A-Z][A-Z0-9_]{0,63}"
_WIRE_HASH_PATTERN = r"[0-9a-f]{64}"
_EXCEPTION_MARKERS_PATTERN = (
    r"Traceback \(most recent call last\)|\[Errno\s*\d+\]|\bErrno\s*\d+\b|<class '|"
    r" at 0x[0-9a-fA-F]+|\b(?:FileNotFoundError|PermissionError|OSError|IOError|"
    r"RuntimeError|ValueError|KeyError|StorageApiError|StorageException|HTTPError|"
    r"ClientError|JSONDecodeError)\b|\b(?:service_role|apikey|api[_-]?key|authorization|"
    r"bearer|x-amz-|access[_-]?token)\b|\b(?:fabrication-drawings|storage/v1|"
    r"supabase\.co)\b")
_URL_PATTERN = r"\b(?:https?|s3|gs|file)://[^\s'\"<>]+"
_ABSOLUTE_START_PATTERN = r"(?:[A-Za-z]:[\\/]|\\\\)|(?<![\w:/])/(?=[A-Za-z._~])"
_RELATIVE_PDF_PATTERN = r"(?<![\w/.])(?:\.{0,2}/)?(?:[\w.-]+/)+[\w.-]+\.pdf\b"
_PATH_TERMINATORS = "\"'`<>;)]}，,|\n\r\t"
_EXTENSION_TAIL_PATTERN = r"\.[A-Za-z0-9]{1,6}$"


def _wire_code(value: Any) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(_WIRE_CODE_PATTERN, value) else None


def _wire_hash(value: Any) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(_WIRE_HASH_PATTERN, value) else None


def _replace_absolute_paths(text: str) -> str:
    """Replace absolute/UNC path runs with '<local-path>', including paths with spaces.

    The scanner stops at a quote/bracket/list terminator, or at whitespace once the run
    already ends in a filename-shaped extension. That is a bounded heuristic: known working
    roots are replaced exactly before this runs, and any string carrying an exception or
    credential marker is redacted whole, so the heuristic is not the only control.
    """
    out: list[str] = []
    index = 0
    pattern = re.compile(_ABSOLUTE_START_PATTERN)
    while True:
        match = pattern.search(text, index)
        if match is None:
            out.append(text[index:])
            return "".join(out)
        out.append(text[index:match.start()])
        cursor = match.start()
        while cursor < len(text):
            char = text[cursor]
            if char in _PATH_TERMINATORS:
                break
            if char.isspace() and re.search(
                    _EXTENSION_TAIL_PATTERN, text[match.start():cursor]):
                break
            cursor += 1
        out.append("<local-path>")
        index = cursor


_DURABLE_IDENTITY_PATTERN = (
    r"\A[0-9a-f-]{36}/[0-9a-f-]{36}/[A-Za-z0-9._:-]+/fabrication\.pdf\Z")


def _scrub_text(value: str, roots: Sequence[str] = ()) -> str:
    # A durable object identity is a truthful identifier, not a local path. Never run the
    # path scrubber over it (the generic relative-PDF rule would otherwise eat it).
    if re.fullmatch(_DURABLE_IDENTITY_PATTERN, value):
        return value
    for root in roots:
        if root:
            value = value.replace(root, "<package>")
    if re.search(_EXCEPTION_MARKERS_PATTERN, value, re.IGNORECASE):
        return "<redacted-detail>"
    value = re.sub(_URL_PATTERN, "<remote-reference>", value, flags=re.IGNORECASE)
    value = _replace_absolute_paths(value)
    return re.sub(_RELATIVE_PDF_PATTERN, "<local-path>", value)


def _scrub_wire_value(value: Any, roots: Sequence[str] = ()) -> Any:
    if isinstance(value, str):
        return _scrub_text(value, roots)
    if isinstance(value, dict):
        return {key: _scrub_wire_value(item, roots) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_wire_value(item, roots) for item in value]
    return value


def _package_reason_statements():
    return {

        PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION:
            "the resolved workflow does not hold exactly one connection; this slice composes a "
            "package for exactly one. No package was built and no artifact was uploaded.",
        PACKAGE_NOT_ATTEMPTED_SCOPE:
            "the declared job scope is unusable for this workflow; no package was built and "
            "no artifact was uploaded.",
        PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED:
            "a supplied source-evidence value or engineering limitation did not reach the "
            "built package and manifest; delivery was refused and nothing was uploaded.",
        PACKAGE_ARTIFACT_NOT_FOUND:
            "a verified artifact required by the declared scope is not present in durable "
            "storage; no package was built or uploaded.",
        PACKAGE_ARTIFACT_SHA256_MISMATCH:
            "a verified artifact's durable bytes did not match the digest recorded for it; "
            "no package was built or uploaded.",
        PACKAGE_ARTIFACT_MATERIALIZATION_FAILED:
            "a verified artifact could not be re-materialized from durable storage; no "
            "package was built or uploaded.",
        PACKAGE_ARTIFACT_REFERENCE_MISSING:
            "a prior connection's recorded artifact references are incomplete for the "
            "artifacts its acceptance requires; no package was built or uploaded.",
        PACKAGE_ARTIFACT_REFERENCE_MISMATCH:
            "a recorded artifact reference does not match its identity, kind, digest, page "
            "count or deterministic address; no package was built or uploaded.",
        PACKAGE_ARTIFACT_ATTRIBUTION_AMBIGUOUS:
            "a recorded artifact reference cannot be attributed to exactly one artifact of "
            "one connection; no package was built or uploaded.",
        PACKAGE_NOT_ATTEMPTED_DECISION:
            "the resolve outcome is not AUTO; a fabrication package is composed only for an AUTO "
            "outcome. No package was built.",
        PACKAGE_NOT_ATTEMPTED_NOT_GENERATED:
            "7AF did not record a GENERATED artifact for this connection; no package was built. "
            "The dispatch failure is recorded in the server log.",
        PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED:
            "7AG did not record a VERIFIED artifact for this connection; no package was built.",
        PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE:
            "the visible connection state and its recorded dispatch/verification evidence "
            "disagree; no package was built.",
        PACKAGE_NOT_ATTEMPTED_ACCEPTANCE:
            "7AQ did not accept the job; no package was built. The acceptance findings are "
            "recorded in the server log.",
        PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT:
            "no durable artifact was stored for this connection's AUTO outcome, so there is no "
            "deliverable to compose a package from; no package was built.",
        PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT:
            "the connection's artifact identity is not the durable object this connection would "
            "name; a local working path or a package path is never a deliverable, and no package "
            "was built.",
        PACKAGE_NOT_ATTEMPTED_NOT_POINTERED:
            "the connection's durable artifact was stored but this request could not record "
            "the project pointer for it, so the project does not name this deliverable; no "
            "package was built.",
        PACKAGE_POINTER_ATTESTATION_MISSING:
            "a prior connection's durable artifact is recorded, but no valid per-connection "
            "pointer observation is recorded for it; the project's last-write pointer "
            "cannot prove that this connection was named, and no package was built or "
            "uploaded.",
        PACKAGE_BUILD_REFUSED:
            "7AR refused to build the package; no package was delivered.",
        PACKAGE_BUILD_FAILED:
            "the package builder could not complete; no package was written or uploaded.",
        PACKAGE_NO_ARTIFACTS:
            "the package contained no deliverable artifacts; nothing was uploaded.",
    }

def _artifact_statements():
    return {

        PACKAGE_ARTIFACT_READ_FAILED:
            "the packaged file could not be read; nothing was uploaded for this drawing.",
        PACKAGE_ARTIFACT_SHA256_MISMATCH:
            "the packaged bytes did not match the package's recorded SHA-256; nothing was "
            "uploaded for this drawing.",
        PACKAGE_UPLOAD_REFUSED:
            "storage refused the packaged drawing's identifier before the upload; nothing was "
            "uploaded for this drawing.",
        PACKAGE_UPLOAD_COLLISION:
            "an object already exists at this drawing's durable identity; this request did not "
            "replace or delete it and uploaded nothing for this drawing.",
        PACKAGE_UPLOAD_FAILED:
            "storage did not accept the packaged drawing; nothing was uploaded for this drawing.",
    }

def _delivery_statements():
    return {

        PACKAGE_DELIVERY_COMPLETE:
            "the accepted package was built and every packaged drawing was uploaded.",
        PACKAGE_DELIVERY_PARTIAL:
            "the accepted package was built and some, but not all, packaged drawings were "
            "uploaded; see artifacts[] for each drawing's status.",
        PACKAGE_DELIVERY_FAILED:
            "the accepted package was built but no packaged drawing was uploaded; see "
            "artifacts[] for each drawing's status.",
        PACKAGE_DELIVERY_NOT_ATTEMPTED:
            "package delivery was not attempted.",
    }


def _wire_package_reason(reason_code: Any, status: str, delivery_status: str,
                         failures: Sequence[str]) -> str:
    code = _wire_code(reason_code)
    if code == PACKAGE_BUILD_BLOCKED:
        codes = ", ".join(failure for failure in failures if _wire_code(failure))
        return (f"7AR reported blocking package check(s){': ' + codes if codes else ''}; "
                "no package was delivered.")
    if code in _package_reason_statements():
        return _package_reason_statements()[code]
    if status == PACKAGE_STATUS_READY:
        return _delivery_statements().get(delivery_status,
                                        _delivery_statements()[PACKAGE_DELIVERY_FAILED])
    return _package_reason_statements()[PACKAGE_BUILD_FAILED]


def package_provenance(
    engineering_limitations: Sequence[str],
    *,
    source_issue=None,
    source_material_list=None,
    general_notes=(),
    project_name=None,
    server_document_sha256: str | None = None,
) -> dict[str, Any]:
    """The truthful provenance report for a package composed through this route.

    It distinguishes what this request SUPPLIED from what the SERVER established. A
    supplied source document hash is accepted only when the server's recorded document
    identity is available and equal; otherwise the evidence is reviewer-attested and is
    stated as such, never presented as server-verified. The limitation list is never
    claimed complete; 7AS was not run.
    """
    supplied = tuple(engineering_limitations)
    any_source_evidence = (
        source_issue is not None or source_material_list is not None
        or bool(general_notes) or project_name is not None
    )
    # A source DOCUMENT hash exists only when a source issue or a material list was
    # supplied. Notes/project name alone do not carry one, and must never be reported as
    # "supplied and compared".
    hash_supplied = source_issue is not None or source_material_list is not None
    server_hash = server_document_sha256 if isinstance(server_document_sha256, str) else None
    issue_bound = (
        source_issue is not None and server_hash is not None
        and getattr(source_issue, "document_sha256", None) == server_hash
    )
    list_bound = (
        source_material_list is not None and server_hash is not None
        and getattr(source_material_list, "source_document_sha256", None) == server_hash
    )
    server_bound = issue_bound or list_bound
    if any_source_evidence and hash_supplied:
        statement = (
            "Source evidence supplied with this request is REVIEWER-ATTESTED. Its source "
            "document SHA-256 was compared with the server's recorded document identity "
            f"(server_bound={server_bound}); material-list values, notes and the project "
            "name are the reviewer's values and were not re-derived. The engineering "
            "limitations are the ones supplied; the list is not claimed complete. 7AQ/7AR "
            "package status is not 7AS fabricator acceptance, which was not run."
        )
    elif any_source_evidence:
        statement = (
            "The source notes and/or project name supplied with this request are "
            "REVIEWER-ATTESTED. No source document SHA-256, source-issue identity or source "
            "material list was supplied, so no source identity is asserted. The engineering "
            "limitations are the ones supplied; the list is not claimed complete. 7AQ/7AR "
            "package status is not 7AS fabricator acceptance, which was not run."
        )
    else:
        statement = (
            "The engineering limitations listed by this package are the ones supplied with "
            "this resolve request; this route does not claim that list is complete. No "
            "source issue identity, source document hash, source revision, source material "
            "list or source notes were supplied, so none is asserted. 7AQ/7AR package "
            "status is not 7AS fabricator acceptance, which was not run."
        )
    return {
        "engineering_limitations": {
            "status": (SOURCE_EVIDENCE_SUPPLIED if supplied
                       else SOURCE_EVIDENCE_NOT_SUPPLIED),
            "count": len(supplied),
        },
        "limitation_completeness": LIMITATION_COMPLETENESS_NOT_CLAIMED,
        "source_issue_identity": (
            "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND" if issue_bound
            else SOURCE_EVIDENCE_SUPPLIED if source_issue is not None
            else SOURCE_EVIDENCE_NOT_ASSERTED),
        "source_document_sha256": (
            "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND" if server_bound
            else SOURCE_EVIDENCE_SUPPLIED if hash_supplied
            else SOURCE_EVIDENCE_NOT_ASSERTED),
        "source_revision": (
            SOURCE_EVIDENCE_SUPPLIED if (
                source_issue is not None
                and getattr(source_issue, "revision", None) is not None)
            else SOURCE_EVIDENCE_NOT_ASSERTED),
        "source_material_list": (
            SOURCE_EVIDENCE_SUPPLIED if source_material_list is not None
            else SOURCE_EVIDENCE_NOT_SUPPLIED),
        "source_notes": (
            SOURCE_EVIDENCE_SUPPLIED if general_notes
            else SOURCE_EVIDENCE_NOT_SUPPLIED),
        "project_name": (
            SOURCE_EVIDENCE_SUPPLIED if project_name is not None
            else SOURCE_EVIDENCE_NOT_SUPPLIED),
        "server_document_sha256_bound": bool(server_bound),
        "fabricator_acceptance": FABRICATOR_ACCEPTANCE_NOT_RUN,
        "statement": statement,
    }


@dataclasses.dataclass(frozen=True)
class PackageArtifactDelivery:
    """One packaged drawing and exactly how far it was delivered.

    `sha256` is computed from the BYTES THIS REQUEST READ from the package's own written
    file, and is checked EQUAL to the package builder's recorded hash before any upload.
    `durable_path` is set only after the storage call returned without raising. `failure` is
    one of PACKAGE_FAILURES and is None exactly when `uploaded` is True.
    """

    drawing_number: str
    filename: str
    sha256: str
    durable_path: str | None
    uploaded: bool
    failure: str | None = None
    detail: str = ""
    #: Closed detail/refusal codes. `detail` is SERVER-SIDE diagnosis only and is never
    #: published; the wire carries the code and a static statement.
    detail_code: str | None = None
    refusal_code: str | None = None

    def to_response(self) -> dict[str, Any]:
        return {
            "drawing_number": self.drawing_number,
            "filename": self.filename,
            "sha256": _wire_hash(self.sha256) or "",
            "durable_path": self.durable_path,
            "uploaded": self.uploaded,
            "failure": _wire_code(self.failure),
            "detail": _artifact_statements().get(self.failure, ""),
            "detail_code": _wire_code(self.detail_code),
            "refusal_code": _wire_code(self.refusal_code),
        }


@dataclasses.dataclass(frozen=True)
class ProductionPackageDelivery:
    """The accepted package this request composed, or the explicit reason it composed none.

    `status` is the package builder's own verdict (READY/BLOCKED/REFUSED) or NOT_ATTEMPTED.
    `delivery_status` is the separate upload verdict. `manifest` is the package's own
    deterministic manifest projection when a package was actually built; it never contains a
    local path, and `manifest["readiness"]` always states `engineering_approved: False` and
    `fabrication_ready: False`.
    """

    status: str
    delivery_status: str
    reason_code: str | None
    reason: str
    acceptance_status: str | None
    manifest: dict[str, Any] | None
    artifacts: tuple[PackageArtifactDelivery, ...] = ()
    failures: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    #: M67F — what this request supplied and what it did not. Additive; None only for an
    #: outcome constructed outside the production composition.
    provenance: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in PACKAGE_STATUSES:
            raise ValueError(f"package status must be one of {list(PACKAGE_STATUSES)} "
                             f"(got {self.status!r}).")
        if self.delivery_status not in PACKAGE_DELIVERY_STATUSES:
            raise ValueError(
                f"package delivery status must be one of "
                f"{list(PACKAGE_DELIVERY_STATUSES)} (got {self.delivery_status!r}).")

    def to_response(self) -> dict[str, Any]:
        failures = tuple(
            code for code in (_wire_code(failure) for failure in self.failures) if code)
        response = {
            "status": self.status,
            "delivery_status": self.delivery_status,
            "reason_code": _wire_code(self.reason_code),
            "reason": _wire_package_reason(
                self.reason_code, self.status, self.delivery_status, failures),
            "acceptance_status": self.acceptance_status,
            "manifest": self.manifest,
            "artifacts": [artifact.to_response() for artifact in self.artifacts],
            "failures": list(failures),
            "engineering_approved": False,
            "fabrication_ready": False,
            "limitations": _scrub_wire_value(list(self.limitations)),
        }
        if self.provenance is not None:
            response["provenance"] = _scrub_wire_value(self.provenance)
        return response


#: Any absolute PDF path a package check quotes. The package manifest is built by reading
#: LOCAL verified artifacts, so its check details contain those paths. They are evidence in
#: the package's own file; an HTTP response carries a durable identity instead.
_LOCAL_PDF_PATH_PATTERN = r"(?:[A-Za-z]:)?(?:/[^\s'\"]+)+\.pdf"


def _check_statements():
    return {

        "SOURCE_ARTIFACT_PRESENT": "the recorded source artifact is absent, unreadable or empty.",
        "SOURCE_SHA256_MATCHES_RECORDED": "the artifact bytes do not match the recorded hash.",
        "FORMAT_READABLE": "the artifact could not be parsed as a PDF.",
        "ACCEPTANCE_FIELDS_CONSISTENT": "the accepted connection's recorded fields disagree.",
        "PACKAGE_WRITE_FAILED": "the package could not be written; no partial package remains.",
        "ACCEPTANCE_NOT_ACCEPTED": "the production job was not accepted; no package was produced.",
        "SOURCE_VIEW_PROVENANCE_MATCHES": "the view's provenance is incomplete or does not match.",
        "REQUIRED_VIEW_TEXT_PRESENT": "the required view text was not found in the artifact.",
        "PAGE_COUNT_VALID": "the artifact's page count is not valid.",
        "TITLE_BLOCK_PRESENT": "the artifact's title block is absent or incomplete.",
    }


def _wire_check_detail(code: Any, status: Any) -> str:
    safe_code = _wire_code(code)
    if safe_code in _check_statements():
        return _check_statements()[safe_code]
    return (f"check {safe_code or 'UNKNOWN'} reported "
            f"{_wire_code(status) or 'UNKNOWN'}.")


def _sanitize_check_list(checks: Any) -> list[Any]:
    safe_checks = []
    for check in checks or ():
        if isinstance(check, dict):
            entry = dict(check)
            entry["detail"] = _wire_check_detail(entry.get("code"), entry.get("status"))
            safe_checks.append(entry)
        else:
            safe_checks.append(check)
    return safe_checks


def _sanitize_manifest_value(value: Any, package_root: str | None) -> Any:
    """Recursively remove local paths and free-text exception channels from a manifest.

    Structural rules first: `source_artifact`, `audit.acceptance.reason` and
    `human_decisions[*].refusal_reason` are dropped; every check `detail` becomes a static
    statement derived from its code. Remaining strings are then scrubbed for the package
    root, absolute paths, URLs and exception/credential markers. Truthful identifiers,
    filenames, hashes, observed values, audit codes and readiness pass unchanged.
    """
    if isinstance(value, str):
        return _scrub_text(value, (package_root,) if package_root else ())
    if isinstance(value, dict):
        safe: dict[Any, Any] = {}
        for key, item in value.items():
            if key in ("source_artifact", "refusal_reason"):
                continue
            if key == "reason" and isinstance(value.get("accepted"), (bool, type(None))):
                # audit.acceptance.reason — free text built from stage findings.
                continue
            safe[key] = _sanitize_manifest_value(item, package_root)
        return safe
    if isinstance(value, (list, tuple)):
        return [_sanitize_manifest_value(item, package_root) for item in value]
    return value


def _response_manifest(package, package_root: Path | None = None) -> dict[str, Any] | None:
    """The package manifest, made safe for an HTTP response.

    The builder's manifest is evidence in its own file; the response copy is a sanitised
    projection: local source paths and free-text exception details are removed, check
    details become static statements, and every remaining string is scrubbed. Drawing
    numbers, filenames, hashes, observed title-block values, audit codes and readiness are
    preserved.
    """
    if not package.manifest:
        return None
    projection = dict(package.manifest)
    drawings = []
    for drawing in projection.get("drawings", ()) or ():
        safe = dict(drawing)
        safe.pop("source_artifact", None)
        if "checks" in safe:
            safe["checks"] = _sanitize_check_list(safe.get("checks"))
        audit = safe.get("audit")
        if isinstance(audit, dict):
            audit = dict(audit)
            acceptance = audit.get("acceptance")
            if isinstance(acceptance, dict):
                acceptance = dict(acceptance)
                acceptance.pop("reason", None)
                audit["acceptance"] = acceptance
            decisions = audit.get("human_decisions")
            if isinstance(decisions, list):
                audit["human_decisions"] = [
                    {k: v for k, v in decision.items() if k != "refusal_reason"}
                    if isinstance(decision, dict) else decision
                    for decision in decisions]
            safe["audit"] = audit
        drawings.append(safe)
    projection["drawings"] = drawings
    views = []
    for view in projection.get("views", ()) or ():
        safe = dict(view) if isinstance(view, dict) else view
        if isinstance(safe, dict) and "checks" in safe:
            safe["checks"] = _sanitize_check_list(safe.get("checks"))
        views.append(safe)
    projection["views"] = views
    issues = []
    for issue in projection.get("issues", ()) or ():
        if isinstance(issue, dict):
            entry = dict(issue)
            entry["detail"] = (
                f"package issue {_wire_code(entry.get('code')) or 'UNKNOWN'} "
                f"({_wire_code(entry.get('severity')) or 'UNKNOWN'}).")
            issues.append(entry)
        else:
            issues.append(issue)
    projection["issues"] = issues
    project = projection.get("project")
    if isinstance(project, dict):
        project = dict(project)
        project.pop("reason", None)
        projection["project"] = project
    return _sanitize_manifest_value(
        projection, str(package_root) if package_root is not None else None)


def _package_not_attempted(
    code: str, reason: str | None = None, *, acceptance_status: str | None = None,
    limitations: tuple[str, ...] = (), provenance: dict[str, Any] | None = None,
) -> ProductionPackageDelivery:
    del reason  # the wire reason is a static statement selected from the closed code
    return ProductionPackageDelivery(
        status=PACKAGE_STATUS_NOT_ATTEMPTED,
        delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
        reason_code=code,
        reason="",
        acceptance_status=acceptance_status,
        manifest=None,
        limitations=limitations,
        provenance=provenance,
    )


def _read_and_hash_package_file(package_root: Path, relative_path: str) -> tuple[bytes, str]:
    """The packaged file's exact bytes and SHA-256. Raises OSError on an unreadable file."""
    content = (package_root / relative_path).read_bytes()
    return content, hashlib.sha256(content).hexdigest()


def _deliver_package_artifacts(
    package, *, package_root: Path, project_id: str, user_id: str,
    review_instance_id: str | None, package_id: str,
    package_revision: int, artifact_client: Any,
) -> tuple[tuple[PackageArtifactDelivery, ...], tuple[str, ...]]:
    """Upload every packaged drawing and view, recording each artifact's outcome.

    Every file is read from the package builder's OWN written copy, hashed here, and compared
    with the builder's recorded hash BEFORE the upload. A missing file, a hash mismatch, a
    refused identifier, a collision or a storage error is recorded per artifact; the loop
    continues so a partial delivery names exactly what was and was not stored. Nothing is
    deleted, and no upload is retried. Client-visible `detail` is a static statement; the
    exception/path detail is logged server-side only.
    """
    deliveries: list[PackageArtifactDelivery] = []
    failures: list[str] = []

    targets: list[tuple[str, str, str | None, Any]] = []
    for item in package.items:
        relative = item.packaged_path or f"drawings/{item.filename}"
        targets.append((item.drawing_number, relative, item.artifact_sha256,
                        item.verification_status))
    for view in package.views:
        targets.append((view.drawing_number, f"drawings/{view.filename}",
                        view.artifact_sha256, view.status))

    for drawing_number, relative, recorded_sha, verification_status in targets:
        try:
            content, actual_sha = _read_and_hash_package_file(package_root, relative)
        except OSError as error:
            _log().warning("package drawing %s could not be read from %s",
                           drawing_number, package_root / relative, exc_info=True)
            detail_code = (PACKAGE_ARTIFACT_MISSING
                           if isinstance(error, FileNotFoundError)
                           else PACKAGE_ARTIFACT_UNREADABLE)
            deliveries.append(PackageArtifactDelivery(
                drawing_number=drawing_number, filename=Path(relative).name,
                sha256="", durable_path=None, uploaded=False,
                failure=PACKAGE_ARTIFACT_READ_FAILED, detail_code=detail_code))
            failures.append(PACKAGE_ARTIFACT_READ_FAILED)
            continue
        if not isinstance(recorded_sha, str) or actual_sha != recorded_sha:
            _log().warning("package drawing %s hash %s does not match recorded %r",
                           drawing_number, actual_sha, recorded_sha)
            deliveries.append(PackageArtifactDelivery(
                drawing_number=drawing_number, filename=Path(relative).name,
                sha256=actual_sha, durable_path=None, uploaded=False,
                failure=PACKAGE_ARTIFACT_SHA256_MISMATCH))
            failures.append(PACKAGE_ARTIFACT_SHA256_MISMATCH)
            continue
        try:
            durable = upload_package_drawing(
                user_id=user_id, project_id=project_id,
                review_instance_id=review_instance_id, package_id=package_id,
                review_revision=package_revision,
                drawing_number=drawing_number, content=content,
                verification_status=verification_status,
                client=artifact_client,
                expected_sha256=actual_sha,
            )
        except ArtifactRefused as refused:
            _log().warning("package drawing %s refused before storage: %s",
                           drawing_number, refused.code)
            failure = (PACKAGE_UPLOAD_COLLISION
                       if refused.code == ARTIFACT_REFUSED_OBJECT_EXISTS
                       else PACKAGE_UPLOAD_REFUSED)
            deliveries.append(PackageArtifactDelivery(
                drawing_number=drawing_number, filename=Path(relative).name,
                sha256=actual_sha, durable_path=None, uploaded=False,
                failure=failure, refusal_code=refused.code))
            failures.append(failure)
            continue
        except Exception:  # noqa: BLE001 — storage failure is a delivery outcome
            _log().warning("package drawing %s was not accepted by storage",
                           drawing_number, exc_info=True)
            deliveries.append(PackageArtifactDelivery(
                drawing_number=drawing_number, filename=Path(relative).name,
                sha256=actual_sha, durable_path=None, uploaded=False,
                failure=PACKAGE_UPLOAD_FAILED,
                detail_code=PACKAGE_UPLOAD_STORAGE_ERROR))
            failures.append(PACKAGE_UPLOAD_FAILED)
            continue
        deliveries.append(PackageArtifactDelivery(
            drawing_number=drawing_number, filename=Path(relative).name,
            sha256=actual_sha, durable_path=durable, uploaded=True))
    return tuple(deliveries), tuple(dict.fromkeys(failures))


def _source_evidence_failure(
    package,
    manifest: dict[str, Any] | None,
    *,
    source_material_list,
    source_issue,
    project_name,
    engineering_limitations: tuple[str, ...],
) -> str | None:
    """Why supplied evidence/limitations did not reach the built package, or None.

    This is a delivery gate, not a second verification authority: it only confirms that
    the values the caller supplied are present in the package's own manifest/limitations.
    """
    limitations = tuple(getattr(package, "engineering_limitations", ()) or ())
    for limitation in engineering_limitations:
        if limitation not in limitations:
            return "limitation_not_carried"
    observed = [
        (drawing.get("observed") or {})
        for drawing in ((manifest or {}).get("drawings") or [])
        if isinstance(drawing, Mapping)
    ]
    if source_material_list is not None:
        citation = getattr(source_material_list, "source_citation", None)
        if not any(
            observed_value.get("source_material_list_citation_full") == citation
            or observed_value.get("source_material_list_citation") == citation
            for observed_value in observed
        ):
            return "material_list_not_observed"
    if source_issue is not None:
        document_sha256 = getattr(source_issue, "document_sha256", None)
        if not any(
            observed_value.get("source_document_sha256") == document_sha256
            for observed_value in observed
        ):
            return "source_issue_not_observed"
    if project_name is not None:
        if not any(
            observed_value.get("project_name") == project_name
            for observed_value in observed
        ):
            return "project_name_not_observed"
    return None


def _stage_durable_entries(stage: Mapping) -> list[dict[str, Any]] | None:
    """Normalize the recorded per-artifact references, or None when malformed.

    A v1 record (one primary entry, no index/role) remains readable as index 0 /
    CONNECTION. Anything else must state its index and role explicitly.
    """
    entries = stage.get("durable_artifacts") or ()
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            return None
        index = entry.get("artifact_index", entry.get("index"))
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            return None
        role = entry.get("role") or ("CONNECTION" if index == 0 else "SINGLE_PART")
        normalized.append({**dict(entry), "index": index, "role": role})
    return normalized


def _primary_durable_entry(stage: Mapping) -> dict[str, Any] | None:
    """The connection's primary durable reference (index 0), or None.

    A component sheet is never the deliverable that a pointer names, so only the
    index-0 entry may be compared with the pointer's target.
    """
    for entry in stage.get("durable_artifacts", ()) or ():
        if not isinstance(entry, Mapping):
            continue
        index = entry.get("artifact_index", entry.get("index"))
        if index == 0:
            return dict(entry)
    return None


def _pointer_observation(
    stage: Mapping, *, state, project_id: str, review_instance_id: str | None,
    observed_at_revision: int, prior_pointer: str,
) -> dict[str, Any] | None:
    """One truthful per-connection pointer observation, or None.

    It is returned only when the prior project pointer names THIS connection's recorded
    primary durable path and the carried stage still names the same connection, package
    and producing revision. It records an OBSERVATION made before the request overwrites
    the column — not a write receipt, and not the project's current pointer.
    """
    primary = _primary_durable_entry(stage)
    if primary is None:
        return None
    path = primary.get("durable_path")
    digest = primary.get("sha256")
    producing = stage.get("processed_revision")
    binding = stage.get("binding") or {}
    if (not isinstance(path, str) or path != prior_pointer
            or not isinstance(producing, int) or isinstance(producing, bool)
            or not isinstance(observed_at_revision, int)
            or observed_at_revision <= producing
            or binding.get("project_id") != project_id
            or binding.get("review_instance_id") != review_instance_id
            or binding.get("review_revision") != producing
            or binding.get("review_package_id") != state.package_id
            or binding.get("connection_id") != state.connection_id
            or state.last_processed_revision != producing
            or not isinstance(digest, str)):
        return None
    return {
        "contract": POINTER_ATTESTATION_CONTRACT,
        "observation": POINTER_ATTESTATION_OBSERVATION,
        "attested": True,
        "connection_id": state.connection_id,
        "review_package_id": state.package_id,
        "review_instance_id": review_instance_id,
        "producing_revision": producing,
        "observed_at_revision": observed_at_revision,
        "durable_path": path,
        "sha256": digest,
        "artifact_index": 0,
    }


def _recorded_pointer_attestation(
    stage: Mapping, *, state, project_id: str, review_instance_id: str | None,
) -> bool:
    """Whether the carried stage holds a valid observation for THIS connection.

    Any doubt — a missing key, a wrong identity, a wrong producing revision or a path
    that is not the recorded primary durable path — is False, and the package gate then
    fails closed. An absent attestation is UNKNOWN, never "never pointed".
    """
    attestation = stage.get(POINTER_ATTESTATION_KEY)
    if not isinstance(attestation, Mapping):
        return False
    primary = _primary_durable_entry(stage)
    producing = stage.get("processed_revision")
    binding = stage.get("binding") or {}
    observed_at = attestation.get("observed_at_revision")
    digest = None if primary is None else primary.get("sha256")
    return bool(
        isinstance(primary, Mapping)
        and attestation.get("contract") == POINTER_ATTESTATION_CONTRACT
        and attestation.get("observation") == POINTER_ATTESTATION_OBSERVATION
        and attestation.get("attested") is True
        and attestation.get("connection_id") == state.connection_id
        and attestation.get("review_package_id") == state.package_id
        and attestation.get("review_instance_id") == review_instance_id
        and attestation.get("producing_revision") == producing
        and isinstance(observed_at, int) and not isinstance(observed_at, bool)
        and observed_at > producing
        and attestation.get("durable_path") == primary.get("durable_path")
        and attestation.get("sha256") == digest
        and attestation.get("artifact_index") == 0
        and binding.get("project_id") == project_id
        and binding.get("review_instance_id") == review_instance_id
        and binding.get("review_revision") == producing
        and binding.get("review_package_id") == state.package_id
        and binding.get("connection_id") == state.connection_id
        and state.last_processed_revision == producing)


def _materialization_failure_code(refused: ArtifactRefused) -> str:
    code = getattr(refused, "code", None)
    if code == ARTIFACT_REFUSED_OBJECT_MISSING:
        return PACKAGE_ARTIFACT_NOT_FOUND
    if code == ARTIFACT_REFUSED_SHA_MISMATCH:
        return PACKAGE_ARTIFACT_SHA256_MISMATCH
    return PACKAGE_ARTIFACT_MATERIALIZATION_FAILED


def _materialize_recorded_artifacts(
    resolved, *,
    scope_package_ids: tuple[str, ...] | None,
    user_id: str,
    project_id: str,
    review_instance_id: str | None,
    working_root: Path,
    artifact_client: Any,
) -> Any:
    """Download every recorded in-scope artifact from durable Storage into this request.

    Returns a COPY of the workflow whose recorded acceptance's artifact paths point at
    the materialized files, or a closed failure code string. The recorded revision is
    never mutated.

    A connection is materialized whenever its record carries recorded production-stage
    evidence. A record freshly resolved in THIS request carries none — its bytes were
    produced and verified here — so the presence of stage evidence, not the package id,
    decides. An addressed connection that was replayed rather than resolved is therefore
    still fetched from Storage: a local file is never a fallback, and skipping by
    package id would let a replayed record be consumed from whatever local path it
    happened to record.
    """
    wanted = None if scope_package_ids is None else set(scope_package_ids)
    states = tuple(getattr(resolved, "connections", ()) or ())
    records = tuple(getattr(resolved, "connection_records", ()) or ())
    new_records = list(records)
    changed = False
    for position, (state, record) in enumerate(zip(states, records)):
        if wanted is not None and state.package_id not in wanted:
            continue
        stage = getattr(record, "recorded_stage_evidence", None)
        if not isinstance(stage, Mapping):
            continue
        acceptance = stage.get("acceptance")
        if not isinstance(acceptance, Mapping) or acceptance.get("accepted") is not True:
            continue
        artifacts = acceptance.get("artifacts") or ()
        entries = _stage_durable_entries(stage)
        if entries is None:
            return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
        if len(entries) != len(artifacts):
            return PACKAGE_ARTIFACT_REFERENCE_MISSING
        indices = sorted(entry["index"] for entry in entries)
        if indices != list(range(len(artifacts))):
            return PACKAGE_ARTIFACT_ATTRIBUTION_AMBIGUOUS
        binding = stage.get("binding") or {}
        producing_revision = stage.get("processed_revision")
        if (binding.get("project_id") != project_id
                or binding.get("review_instance_id") != review_instance_id
                or binding.get("review_revision") != producing_revision
                or binding.get("review_package_id") != state.package_id
                or binding.get("connection_id") != state.connection_id
                or producing_revision != state.last_processed_revision):
            return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
        # A recorded pointer observation travels with the stage; when it is present it
        # must name exactly this connection, package, producing revision, durable path
        # and digest. A malformed or conflicting attestation fails closed here rather
        # than being treated as attribution.
        if stage.get(POINTER_ATTESTATION_KEY) is not None \
                and not _recorded_pointer_attestation(
                    stage, state=state, project_id=project_id,
                    review_instance_id=review_instance_id):
            return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
        segment = artifact_segment_for_connection(
            state.package_id, review_instance_id, producing_revision)
        new_stage = copy.deepcopy(dict(stage))
        new_artifacts = new_stage["acceptance"]["artifacts"]
        for entry in entries:
            index = entry["index"]
            artifact = artifacts[index]
            if (entry.get("sha256") != artifact.get("sha256")
                    or entry.get("artifact_kind") != artifact.get("artifact_kind")
                    or entry.get("page_count") != artifact.get("page_count")):
                return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
            if index == 0:
                expected = durable_object_path(user_id, project_id, segment)
                if entry.get("durable_path") != expected:
                    return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
                try:
                    local_path, _actual = download_connection_artifact(
                        user_id=user_id, project_id=project_id,
                        artifact_segment=segment,
                        connection_id=state.connection_id,
                        expected_sha256=entry["sha256"],
                        working_dir=working_root, client=artifact_client)
                except ArtifactRefused as refused:
                    return _materialization_failure_code(refused)
                new_stage["acceptance"]["verified_artifact"] = str(local_path)
                new_stage["acceptance"]["artifact_exists"] = True
            else:
                mark = entry.get("piece_mark")
                if not isinstance(mark, str) or not mark:
                    return PACKAGE_ARTIFACT_REFERENCE_MISSING
                expected = durable_single_part_object_path(
                    user_id, project_id, segment, state.connection_id, mark)
                if entry.get("durable_path") != expected:
                    return PACKAGE_ARTIFACT_REFERENCE_MISMATCH
                try:
                    local_path, _actual = download_single_part_artifact(
                        user_id=user_id, project_id=project_id,
                        artifact_segment=segment,
                        connection_id=state.connection_id, mark=mark,
                        expected_sha256=entry["sha256"],
                        working_dir=working_root, client=artifact_client)
                except ArtifactRefused as refused:
                    return _materialization_failure_code(refused)
            new_artifacts[index]["path"] = str(local_path)
            new_artifacts[index]["artifact_exists"] = True
        new_records[position] = dataclasses.replace(
            record, recorded_stage_evidence=new_stage)
        changed = True
    if not changed:
        return resolved
    return dataclasses.replace(resolved, connection_records=tuple(new_records))


def compose_production_package(
    resolved,
    *,
    project_id: str,
    user_id: str,
    package_id: str,
    review_instance_id: str | None,
    working_root: Path,
    artifact_client: Any,
    connection_artifact_durable_path: str | None = None,
    connection_artifact_segment: str | None = None,
    pointer_recorded: bool = False,
    engineering_limitations: tuple[str, ...] = (),
    scope_package_ids: tuple[str, ...] | None = None,
    source_material_list=None,
    source_issue=None,
    general_notes=(),
    project_name=None,
    connection_durable_paths: Mapping[str, str] | None = None,
    connection_pointer_recorded: Mapping[str, bool] | None = None,
    placement_projection=None,
    views=(),
    addressed_placement_review=None,
    repository=None,
) -> ProductionPackageDelivery:
    """Compose and deliver the 7AQ/7AR package for ONE resolved connection, or say why not.

    Conditions, in the order they are checked: exactly one connection; 7Z's AUTO decision;
    7AF GENERATED; 7AG VERIFIED; the connection's artifact is the durable object its pointer
    would name; the pointer was recorded; 7AQ ACCEPTED; 7AR READY. Anything else returns an
    explicit NOT_ATTEMPTED/BLOCKED/REFUSED result — the function never raises for a known
    input/generation/builder/upload failure, and never reports a package it did not build or
    an artifact it did not store.

    `engineering_limitations` are the reviewer-SUPPLIED project/source limitations. They are
    reporting data only: they reach 7AQ/7AR and the response, never generation or a gate.
    The response provenance states what was supplied and what was not; completeness is never
    claimed. The 7AQ and 7AR calls are the existing authorities, called unchanged.
    """
    package_limitations = tuple(dict.fromkeys(
        (PRODUCTION_PACKAGE_LIMITATION, *engineering_limitations)))
    provenance = package_provenance(
        engineering_limitations,
        source_issue=source_issue,
        source_material_list=source_material_list,
        general_notes=general_notes,
        project_name=project_name,
        server_document_sha256=getattr(
            getattr(resolved, "collection", None), "source_document_sha256", None),
    )
    not_attempted = lambda code: _package_not_attempted(
        code, limitations=package_limitations, provenance=provenance)

    connections = tuple(getattr(resolved, "connections", ()) or ())
    records = tuple(getattr(resolved, "connection_records", ()) or ())
    if scope_package_ids is None:
        # Legacy path: exactly one connection, exactly as before.
        if len(connections) != 1 or len(records) != 1:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION)
        selected = ((connections[0], records[0]),)
    else:
        wanted = set(scope_package_ids)
        if not wanted or package_id not in wanted:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_SCOPE)
        selected = tuple(
            (state, record) for state, record in zip(connections, records)
            if state.package_id in wanted)
        if not selected:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_SCOPE)
        # The packaged set must be EXACTLY the declared scope. A short records tuple or a
        # duplicated/unknown id must never quietly shrink the job and still report a
        # complete package for a larger declared scope.
        if {state.package_id for state, _record in selected} != wanted:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_SCOPE)

    # Every in-scope connection must independently be AUTO / GENERATED / VERIFIED. A
    # scoped package is never built from a connection that was not evaluated.
    for state, record in selected:
        # A connection reconstructed from recorded production-stage evidence has no live
        # 7AD/7AF/7AG objects. Its RECORDED acceptance is the genuine prior outcome; the
        # live precondition checks below do not apply, and 7AQ re-validates the recorded
        # acceptance (including the artifact bytes) when the job is evaluated.
        recorded_stage = getattr(record, "recorded_stage_evidence", None)
        if isinstance(recorded_stage, Mapping):
            recorded = recorded_stage.get("acceptance") or {}
            if recorded.get("decision") != AUTOMATION_DECISION_AUTO:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_DECISION)
            if recorded.get("output_status") != OUTPUT_STATUS_GENERATED:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_GENERATED)
            if recorded.get("verification_status") != VERIFICATION_STATUS_VERIFIED:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED)
            if not recorded.get("accepted"):
                return not_attempted(PACKAGE_NOT_ATTEMPTED_ACCEPTANCE)
            continue
        if state.decision != AUTOMATION_DECISION_AUTO:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_DECISION)
        dispatch = getattr(record, "dispatch_result", None)
        dispatch_generated = (
            dispatch is not None
            and getattr(dispatch, "output_status", None) == OUTPUT_STATUS_GENERATED)
        state_generated = state.output_status == OUTPUT_STATUS_GENERATED
        if not (dispatch_generated and state_generated):
            if dispatch is not None:
                _log().warning("package not attempted: 7AF generation_error=%r",
                               getattr(dispatch, "generation_error", None))
            return not_attempted(
                PACKAGE_NOT_ATTEMPTED_NOT_GENERATED if not dispatch_generated
                else PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE)
        verification = getattr(record, "verification_result", None)
        verification_verified = (
            verification is not None
            and getattr(verification, "verification_status", None)
            == VERIFICATION_STATUS_VERIFIED)
        state_verified = state.verification_status == VERIFICATION_STATUS_VERIFIED
        if not (verification_verified and state_verified):
            return not_attempted(
                PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED if not verification_verified
                else PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE)

    # M67F PROVENANCE GATE — every in-scope connection's own deliverable must already
    # exist and be named by the project before a package is composed from it. A scoped
    # package requires per-connection evidence; one project pointer cannot evidence N
    # connections. Checked BEFORE acceptance, build or upload.
    if scope_package_ids is None:
        try:
            # M67G — the expected identity is the SAME instance/revision-scoped segment the
            # upload and pointer used. A direct caller that supplies no segment keeps the
            # legacy project/package identity; the production route always supplies one.
            expected_durable = durable_object_path(
                user_id, project_id, connection_artifact_segment or package_id)
        except ArtifactRefused:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT)
        if not isinstance(connection_artifact_durable_path, str) \
                or not connection_artifact_durable_path:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT)
        if connection_artifact_durable_path != expected_durable:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT)
        if pointer_recorded is not True:
            return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_POINTERED)
    else:
        durable_paths = connection_durable_paths
        if durable_paths is None:
            durable_paths = (
                {package_id: connection_artifact_durable_path}
                if isinstance(connection_artifact_durable_path, str)
                else {})
        pointer_map = connection_pointer_recorded
        if pointer_map is None:
            pointer_map = {package_id: pointer_recorded}
        for selected_state, _selected_record in selected:
            selected_id = selected_state.package_id
            # Each connection's artifact was stored at the revision that PROCESSED it,
            # not at the later revision that composes this package.
            producing_revision = getattr(
                selected_state, "last_processed_revision", None)
            if not isinstance(producing_revision, int):
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT)
            try:
                selected_segment = artifact_segment_for_connection(
                    selected_id, review_instance_id, producing_revision)
                expected_durable = durable_object_path(
                    user_id, project_id, selected_segment)
            except ArtifactRefused:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT)
            selected_path = durable_paths.get(selected_id)
            if not isinstance(selected_path, str) or not selected_path:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT)
            if selected_path != expected_durable:
                return not_attempted(PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT)
            if pointer_map.get(selected_id) is not True:
                # The addressed connection's own write either succeeded or did not. A
                # PRIOR connection is different: the column no longer naming it proves
                # nothing, so its missing observation is stated as UNKNOWN rather than
                # as "was never pointed".
                return not_attempted(
                    PACKAGE_NOT_ATTEMPTED_NOT_POINTERED
                    if selected_id == package_id
                    else PACKAGE_POINTER_ATTESTATION_MISSING)

    # PER-ARTIFACT DURABILITY — every prior in-scope artifact is downloaded from
    # durable Storage and SHA-verified into THIS request's workspace before 7AQ/7AR
    # see it. A local file from the producing request is never a fallback. A failure
    # is a named package outcome, never a READY/COMPLETE package.
    materialized = _materialize_recorded_artifacts(
        resolved,
        scope_package_ids=scope_package_ids,
        user_id=user_id,
        project_id=project_id,
        review_instance_id=review_instance_id,
        working_root=working_root,
        artifact_client=artifact_client,
    )
    if isinstance(materialized, str):
        return not_attempted(materialized)
    compose_resolved = materialized

    try:
        acceptance = accept_production_job(
            compose_resolved, expected_revision=compose_resolved.revision,
            engineering_limitations=package_limitations,
            scope_package_ids=scope_package_ids,
        )
    except Exception:  # noqa: BLE001 — acceptance failure is a package outcome
        _log().warning("package not attempted: 7AQ acceptance raised", exc_info=True)
        return not_attempted(PACKAGE_NOT_ATTEMPTED_ACCEPTANCE)
    if acceptance.status != ACCEPTANCE_STATUS_ACCEPTED:
        for connection in acceptance.connections:
            if not connection.accepted:
                _log().warning("7AQ refused %s: %s",
                               connection.package_id, connection.reason)
        return ProductionPackageDelivery(
            status=PACKAGE_STATUS_NOT_ATTEMPTED,
            delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
            reason_code=PACKAGE_NOT_ATTEMPTED_ACCEPTANCE,
            reason="",
            acceptance_status=acceptance.status,
            manifest=None,
            failures=(PACKAGE_NOT_ATTEMPTED_ACCEPTANCE,),
            limitations=tuple(acceptance.engineering_limitations),
            provenance=provenance,
        )

    try:
        package_root = connection_workspace(
            project_id,
            f"{package_id}-{package_scope_token(review_instance_id)}-package",
            working_dir=working_root)
        # M8F — every INCLUDED connection's placement review, not only the addressed one.
        # A prior connection's verified sheet is materialized from its durable identity;
        # an OPEN or incomplete review contributes a blocking review, never an omission.
        placement_reviews = _scope_placement_reviews(
            resolved, project_id=project_id, user_id=user_id,
            working_root=working_root, artifact_client=artifact_client,
            package_id=package_id, scope_package_ids=scope_package_ids,
            addressed_review=addressed_placement_review, repository=repository)
        placement_views = tuple(
            review.get("view") for review in placement_reviews
            if review.get("view") is not None)
        package = build_fabrication_package(
            acceptance, output_dir=package_root,
            expected_revision=resolved.revision,
            placement_projection=placement_projection,
            views=tuple(views or ()) + placement_views,
            placement_reviews=placement_reviews,
        )
    except Exception:  # noqa: BLE001 — builder failure is a package outcome
        _log().warning("package not attempted: 7AR builder raised", exc_info=True)
        return ProductionPackageDelivery(
            status=PACKAGE_STATUS_NOT_ATTEMPTED,
            delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
            reason_code=PACKAGE_BUILD_FAILED,
            reason="",
            acceptance_status=acceptance.status,
            manifest=None,
            failures=(PACKAGE_BUILD_FAILED,),
            limitations=tuple(acceptance.engineering_limitations),
            provenance=provenance,
        )

    if package.status != PACKAGE_STATUS_READY:
        blocker_codes = tuple(dict.fromkeys(
            code for code in (_wire_code(getattr(issue, "code", None))
                              for issue in package.issues
                              if getattr(issue, "severity", None) == "BLOCKER")
            if code))
        code = (PACKAGE_BUILD_REFUSED if package.status == PACKAGE_STATUS_REFUSED
                else PACKAGE_BUILD_BLOCKED)
        return ProductionPackageDelivery(
            status=package.status,
            delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
            reason_code=code,
            reason="",
            acceptance_status=acceptance.status,
            manifest=_response_manifest(package, package_root),
            failures=blocker_codes,
            limitations=tuple(package.engineering_limitations),
            provenance=provenance,
        )

    manifest = _response_manifest(package, package_root)
    source_failure = _source_evidence_failure(
        package, manifest,
        source_material_list=source_material_list,
        source_issue=source_issue,
        project_name=project_name,
        engineering_limitations=engineering_limitations,
    )
    if source_failure is not None:
        _log().warning("package delivery refused: source evidence %s did not reach the "
                       "package", source_failure)
        return ProductionPackageDelivery(
            status=PACKAGE_STATUS_NOT_ATTEMPTED,
            delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
            reason_code=PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED,
            reason="",
            acceptance_status=acceptance.status,
            manifest=manifest,
            failures=(PACKAGE_SOURCE_EVIDENCE_NOT_OBSERVED,),
            limitations=tuple(package.engineering_limitations),
            provenance=provenance,
        )

    artifacts, failures = _deliver_package_artifacts(
        package, package_root=package_root, project_id=project_id, user_id=user_id,
        review_instance_id=review_instance_id, package_id=package_id,
        package_revision=resolved.revision, artifact_client=artifact_client,
    )
    if not artifacts:
        delivery_status = PACKAGE_DELIVERY_NOT_ATTEMPTED
        failures = tuple(dict.fromkeys((*failures, PACKAGE_NO_ARTIFACTS)))
    elif all(artifact.uploaded for artifact in artifacts):
        delivery_status = PACKAGE_DELIVERY_COMPLETE
    elif any(artifact.uploaded for artifact in artifacts):
        delivery_status = PACKAGE_DELIVERY_PARTIAL
    else:
        delivery_status = PACKAGE_DELIVERY_FAILED

    return ProductionPackageDelivery(
        status=PACKAGE_STATUS_READY,
        delivery_status=delivery_status,
        reason_code=None if delivery_status == PACKAGE_DELIVERY_COMPLETE else (
            failures[0] if failures else PACKAGE_UPLOAD_FAILED),
        reason="",
        acceptance_status=acceptance.status,
        manifest=manifest,
        artifacts=artifacts,
        failures=failures,
        limitations=tuple(package.engineering_limitations),
        provenance=provenance,
    )


# ======================================================================================
# The injectable seams.
# ======================================================================================
def section_matcher_for_review():
    """The section matcher J24A and J46 both require their caller to supply.

    Built per request because the production matcher performs a live catalogue select
    when it is constructed. This is the same seam `app.production_connection_review`
    exposes, reached through this module so the route has one place to replace it.
    """
    from app.production_connection_review import section_matcher_for_review as seam

    return seam()


def _review_store():
    from app.engineering_data import connection_review_repository as store

    return store


def _instance_store():
    """The review-instance registry, imported on use like every other collaborator here."""
    from app.engineering_data import review_instance_repository as instances

    return instances


def instance_for_resolution(
    project_id: str, *, document_id: str | None, review_client: Any = None, registry: Any = None
) -> Any:
    """The review instance this resolution is about, or a refusal saying why none is stated.

    Stage 7W. A resolution NEVER brings an instance into existence — there is nothing to
    resolve until a review has been opened, and an instance created by a resolve would be one
    whose first revision was written by a different act than the one that opened it. So
    `may_create=False` is stated here rather than left to the rule's default.

    The project's own head is read for ONE distinction — a chain recorded before instances
    existed against a project with no review at all — and for nothing else. The rule is
    `app.cad_engine.review_instance_identity`'s and is not restated.

    An unnamed, legacy caller reads the project's head and names no instance, exactly as it
    did before this stage.
    """
    instances = _instance_store() if registry is None else registry
    # The recorded-revision count is consulted by the rule in EXACTLY ONE case — a document is
    # named and the project holds no instance, which is how "a chain recorded before instances
    # existed" is told from "a project with no review yet". An unnamed caller never consults
    # it, and the read is SKIPPED for one: this happens BEFORE the claim, and a claim that is
    # refused must have read nothing of the review chain. The registry read above is not the
    # chain; it is what makes the claim instance-scoped, and it is the only read that precedes
    # the claim.
    recorded: tuple[int, ...] = ()
    if document_id is not None:
        head = _review_store().latest_recorded_revision(project_id, client=review_client)
        recorded = () if head is None else (head,)
    return instances.resolve_for_document(
        project_id,
        document_id=document_id,
        recorded_revisions=recorded,
        may_create=False,
        client=review_client,
    )


def _release_claim(
    project_id: str, claim_token: str, client, *, review_instance_id: str | None = None
) -> str:
    """Release the claim this request took, and say what the release actually was.

    `CLAIM_REFUSED_NOT_ACTIVE` and `CLAIM_REFUSED_NOT_HOLDER` are EXPECTED here and are
    recorded rather than raised: they mean the claim this request wanted free is already
    free or already another reviewer's. Neither is a failure of the work being finished,
    and neither is ever treated as permission to release something else — there is no
    second release, no release by holder, and no retry. Any other failure propagates,
    because a release that broke for a reason this module cannot name is not one it
    should swallow.
    """
    try:
        release_project_review_claim(
            project_id,
            claim_token,
            review_instance_id=review_instance_id,
            client=client,
        )
    except ClaimRefused as refused:
        return refused.code
    return CLAIM_RELEASED


# ======================================================================================
# The composition.
# ======================================================================================
def _deliver_single_part_artifacts(
    *, verification, record, project_id, user_id, connection_id,
    artifact_segment, artifact_client,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Upload every 7AG-verified SINGLE_PART sheet to its own durable sibling object.

    The piece mark comes ONLY from the dispatch's own `single_part_expectations`;
    it is never inferred from a filename. Missing/mismatched bytes are not uploaded.
    """
    references: list[dict[str, Any]] = []
    failures: list[str] = []
    if verification is None:
        return references, failures
    expectations: dict[str, str] = {}
    dispatch = getattr(record, "dispatch_result", None)
    for expectation in getattr(dispatch, "single_part_expectations", ()) or ():
        path = getattr(expectation, "path", None)
        mark = getattr(expectation, "piece_mark", None)
        if isinstance(path, (str, Path)) and isinstance(mark, str) and mark:
            expectations[str(path)] = mark
    for index, artifact in enumerate(getattr(verification, "artifacts", ()) or ()):
        if index == 0:
            continue
        if getattr(artifact, "artifact_kind", None) != "SINGLE_PART":
            continue
        if getattr(artifact, "verification_status", None) != VERIFIED_STATUS:
            continue
        artifact_path = getattr(artifact, "artifact_path", None)
        sha = getattr(artifact, "sha256", None)
        mark = expectations.get(str(artifact_path))
        if artifact_path is None or not mark:
            failures.append(ARTIFACT_UNSAFE_IDENTIFIER)
            continue
        if not isinstance(sha, str) or not re.fullmatch(_WIRE_HASH_PATTERN, sha):
            failures.append(ARTIFACT_HASH_MISSING)
            continue
        try:
            content = Path(str(artifact_path)).read_bytes()
        except OSError:
            failures.append(ARTIFACT_READ_FAILED)
            continue
        if hashlib.sha256(content).hexdigest() != sha:
            failures.append(ARTIFACT_HASH_MISMATCH)
            continue
        try:
            durable = upload_single_part_artifact(
                user_id=user_id, project_id=project_id,
                artifact_segment=artifact_segment,
                connection_id=connection_id, mark=mark,
                content=content,
                verification_status=artifact.verification_status,
                client=artifact_client,
            )
        except ArtifactRefused as refused:
            if getattr(refused, "code", None) == ARTIFACT_REFUSED_OBJECT_EXISTS:
                failures.append(ARTIFACT_UPLOAD_FAILED)
                continue
            raise
        except Exception:  # noqa: BLE001 — a storage failure is a delivery failure
            failures.append(ARTIFACT_UPLOAD_FAILED)
            continue
        references.append({
            "artifact_index": index,
            "artifact_kind": "SINGLE_PART",
            "role": "SINGLE_PART",
            "piece_mark": mark,
            "connection_id": connection_id,
            "durable_path": durable,
            "sha256": sha,
            "page_count": getattr(artifact, "page_count", None),
            "filename": Path(str(artifact_path)).name,
        })
    return references, failures


def _deliver_artifact(
    *, verification, project_id, user_id, connection_segment, artifact_client
) -> tuple[str | None, str | None, list[str]]:
    """Upload one connection's verified local artifact, or say why none was stored.

    The local path is taken from 7AG's OWN verification manifest — the artifact it
    actually verified — and never composed here. Reading it is the only use this function
    makes of a local path, and it never leaves this function: what is returned is the
    DURABLE identity and the digest of the EXACT bytes handed to the upload.

    M67H — a missing or mismatched digest means the bytes this request would store are
    not proven to be the bytes 7AG verified; nothing is uploaded and the failure is named.
    The compare lives here rather than inside the upload seam because that seam may
    transform its input in tests (M67G tags bytes after this read), and a digest taken
    inside it would describe those bytes rather than the verified ones.

    `connection_segment` is the ONE instance-scoped segment computed by
    `connection_artifact_segment`; the durable object, the local workspace, the pointer
    and the package gate all use the same value.
    """
    if verification is None or verification.verification_status != VERIFIED_STATUS:
        return None, None, [ARTIFACT_NOT_VERIFIED]
    if verification.artifact_path is None:
        return None, None, [ARTIFACT_NOT_VERIFIED]
    try:
        content = Path(verification.artifact_path).read_bytes()
    except OSError:
        return None, None, [ARTIFACT_READ_FAILED]
    # M67H — compare the bytes this request would store with the bytes 7AG verified.
    # Missing and mismatched digests both fail closed: nothing is uploaded. The
    # compare is BEFORE the upload seam, which tests may legitimately wrap.
    recorded = getattr(verification, "sha256", None)
    if not isinstance(recorded, str) or not re.fullmatch(_WIRE_HASH_PATTERN, recorded):
        return None, None, [ARTIFACT_HASH_MISSING]
    actual = hashlib.sha256(content).hexdigest()
    if actual != recorded:
        return None, None, [ARTIFACT_HASH_MISMATCH]
    try:
        durable = upload_verified_artifact(
            user_id=user_id,
            project_id=project_id,
            connection_id=connection_segment,
            content=content,
            verification_status=verification.verification_status,
            client=artifact_client,
            expected_sha256=verification.sha256,
        )
    except ArtifactRefused:
        # J45 refused the bytes or an identifier BEFORE the storage call. That is a
        # refusal this route has nothing to add to, so it is not turned into an outcome.
        raise
    except Exception:
        # Storage itself did not accept the object. The review is still a completed
        # review; what failed is delivery, and it is reported as exactly that.
        return None, None, [ARTIFACT_UPLOAD_FAILED]
    return durable, actual, []


#: The resolver states these in human-readable prose. Matching the PROSE (not a generic
#: substring) keeps a source-evidence claim refusal a 422 without relabelling an unrelated
#: stage failure. The pre-resolver binding below handles the hash/page/drawing/revision
#: mismatches before the resolver; these markers cover the remaining builder refusals.
_SOURCE_EVIDENCE_STAGE_MARKERS = (
    "source material list", "source-stated sheet material list",
    "source issue", "source notes", "general notes",
    "project display name", "drawing date", "weld requirement",
    "located hole feature", "bolt call-out",
    "source_material_list", "source_issue", "general_notes",
    "project_name", "drawing_date", "reviewed_bolt_specifications",
)


def _is_source_evidence_stage_failure(error: BaseException) -> bool:
    message = str(error)
    return any(marker in message for marker in _SOURCE_EVIDENCE_STAGE_MARKERS)


def _check_record_payload(check) -> dict[str, Any]:
    return {
        "code": getattr(check, "code", None),
        "status": getattr(check, "status", None),
    }


def _acceptance_record_payload(acceptance) -> dict[str, Any]:
    """The recorded 7AQ acceptance, as plain JSON. Every value is read, never derived."""
    trace = getattr(acceptance, "trace", None)
    decisions = tuple(getattr(trace, "human_decisions", ()) or ())
    return {
        "accepted": bool(acceptance.accepted),
        "reason": acceptance.reason,
        "decision": acceptance.decision,
        "output_status": acceptance.output_status,
        "verification_status": acceptance.verification_status,
        "verified_artifact": acceptance.verified_artifact,
        # STAGE 51K5 — the SOURCE DOCUMENT's recorded content hash, kept DISTINCT from the
        # generated artifact's `sha256` below. It is the server's J61 identity, carried from
        # the workflow collection; 7AQ compares it to the source hash the artifact prints.
        "source_document_sha256": getattr(
            acceptance, "source_document_sha256", None),
        "artifact_exists": acceptance.artifact_exists,
        "sha256": acceptance.sha256,
        "page_count": acceptance.page_count,
        "checks": [_check_record_payload(check) for check in acceptance.checks],
        "failures": [_check_record_payload(check) for check in acceptance.failures],
        "failure_notes": list(acceptance.failure_notes),
        "artifacts": [
            {
                "path": artifact.path,
                "artifact_kind": artifact.artifact_kind,
                "verification_status": artifact.verification_status,
                "sha256": artifact.sha256,
                "page_count": artifact.page_count,
                "artifact_exists": artifact.artifact_exists,
            }
            for artifact in acceptance.artifacts
        ],
        "trace": {
            "human_decisions": [
                {
                    "task_id": getattr(decision, "task_id", None),
                    "task_type": getattr(decision, "task_type", None),
                    "question": getattr(decision, "question", None),
                    "blocker_codes": list(getattr(decision, "blocker_codes", ()) or ()),
                    "answer_type": getattr(decision, "answer_type", None),
                    "answer": getattr(decision, "answer", None),
                    "evidence": getattr(decision, "evidence", None),
                    "fields": list(getattr(decision, "fields", ()) or ()),
                    "field_provenance": [
                        list(pair) for pair in
                        (getattr(decision, "field_provenance", ()) or ())
                    ],
                    "applied": bool(getattr(decision, "applied", False)),
                    "refusal_reason": getattr(decision, "refusal_reason", None),
                }
                for decision in decisions
            ],
        },
    }


def _stage_evidence_record(
    resolved, index: int, package_id: str, request, *,
    durable: str | None, durable_sha: str | None,
    durable_artifacts: Sequence[dict[str, Any]] = (),
    placement_artifact: Mapping[str, Any] | None = None,
    review_instance_id: str | None, document_id: str | None,
    document_identity: ReviewedDocumentIdentity | None = None,
) -> dict[str, Any] | None:
    """The versioned stage record written inside `evidence.production_stages`.

    It contains ONLY what this revision genuinely produced: 7AQ's own acceptance for
    the addressed connection, the recorded 7AE gate decision, the durable primary
    address, and the request's source-evidence provenance. No local path is promoted
    to a durable identity, and no missing value is filled in.
    """
    acceptance_job = accept_production_job(
        resolved, expected_revision=resolved.revision,
        engineering_limitations=request.engineering_limitations,
        scope_package_ids=(package_id,),
    )
    acceptance = next(
        (entry for entry in acceptance_job.connections
         if entry.package_id == package_id), None)
    if acceptance is None:
        return None
    record = resolved.connection_records[index]
    gate_decision = None
    gate = getattr(record, "gate_result", None)
    if gate is not None:
        gate_decision = getattr(gate, "decision", None)
    provenance = package_provenance(
        request.engineering_limitations,
        source_issue=request.source_issue,
        source_material_list=request.source_material_list,
        general_notes=request.general_notes,
        project_name=request.project_name,
        server_document_sha256=getattr(
            getattr(resolved, "collection", None), "source_document_sha256", None),
    )
    return {
        "contract": "production_stages.v2",
        "binding": {
            "project_id": resolved.project_id,
            "review_instance_id": review_instance_id,
            "review_revision": resolved.revision,
            "review_package_id": package_id,
            "connection_id": acceptance.connection_id,
            # STAGE 51K6 — the authoritative project_documents row this review was
            # scoped to (None for a legitimate unscoped workflow: no id is fabricated),
            # plus the row's own page count and recorded hash, so a later reader can
            # check the binding against the document rather than re-derive it.
            "document_id": document_id,
            "document_page_count": (
                None if document_identity is None else document_identity.page_count),
            "document_content_sha256": (
                None if document_identity is None else document_identity.content_sha256),
        },
        "processed_revision": resolved.revision,
        "gate_decision": gate_decision,
        "acceptance": _acceptance_record_payload(acceptance),
        "durable_artifacts": list(durable_artifacts),
        # M8E — a SIBLING key, never an entry in the acceptance-indexed list above. It
        # records the verified placement sheet's exact durable identity so later packages
        # can reuse the same bytes instead of recomposing geometry.
        **({"placement_artifact": dict(placement_artifact)}
           if placement_artifact is not None else {}),
        "source_evidence": {
            "provenance": provenance,
            "limitations": list(request.engineering_limitations),
            "scope_package_ids": (
                list(request.scope_package_ids)
                if request.scope_package_ids is not None else None),
        },
    }


def _source_evidence_binding_failure(workflow, request, package_id: str) -> str | None:
    """Why supplied source evidence is not bound to the server's source identity, or None.

    The server's recorded document hash is the anchor, and the connection's own recorded
    extraction supplies the drawing number, revision, page and drawing id. A mismatch is
    a caller-claim refusal BEFORE the resolver, so it is a 422 route refusal rather than a
    stage failure that would become a 500.
    """
    collection = getattr(workflow, "collection", None)
    server_sha256 = getattr(collection, "source_document_sha256", None)
    if not isinstance(server_sha256, str) or not server_sha256:
        server_sha256 = None

    recorded_source = None
    for candidate in getattr(collection, "candidates", ()) or ():
        if getattr(candidate, "review_package_id", None) == package_id:
            recorded_source = getattr(candidate, "extraction", None)
            break

    if request.source_issue is not None:
        if server_sha256 is None:
            return "server_source_identity_unavailable"
        if request.source_issue.document_sha256 != server_sha256:
            return "source_issue_document_sha256_mismatch"
        if recorded_source is not None:
            recorded_drawing = getattr(recorded_source, "drawing_number", None)
            if (isinstance(recorded_drawing, str) and recorded_drawing
                    and request.source_issue.drawing_number != recorded_drawing):
                return "source_issue_drawing_number_mismatch"
            recorded_revision = getattr(recorded_source, "source_revision", None)
            supplied_revision = getattr(request.source_issue, "revision", None)
            if (isinstance(recorded_revision, str) and recorded_revision
                    and supplied_revision is not None
                    and supplied_revision != recorded_revision):
                return "source_issue_revision_mismatch"
    if request.source_material_list is not None:
        if server_sha256 is None:
            return "server_source_identity_unavailable"
        if request.source_material_list.source_document_sha256 != server_sha256:
            return "source_material_list_document_sha256_mismatch"
        if recorded_source is not None:
            recorded_page = getattr(recorded_source, "source_page", None)
            supplied_page = getattr(request.source_material_list, "source_page", None)
            if (recorded_page is not None and supplied_page is not None
                    and supplied_page != recorded_page):
                return "source_material_list_page_mismatch"
            recorded_drawing_id = getattr(recorded_source, "source_drawing_id", None)
            supplied_drawing_id = getattr(
                request.source_material_list, "source_drawing_id", None)
            if (isinstance(recorded_drawing_id, str) and recorded_drawing_id
                    and supplied_drawing_id is not None
                    and supplied_drawing_id != recorded_drawing_id):
                return "source_material_list_drawing_id_mismatch"
    return None


def _reviewed_document_identity(
    *, project_id: str, document_id: str | None,
    document_identity, repository,
) -> ReviewedDocumentIdentity | None:
    """The authoritative document identity this review is bound to, or None.

    STAGE 51K6. The route reads the row and supplies it. A direct caller may supply
    it too, or may pass a repository this module can read the project's own
    `project_documents` rows from. Nothing is fabricated: an UNSCOPED review has no
    document id and therefore no identity, and a named document whose row cannot be
    read is left unidentified for the caller to refuse.
    """
    if document_identity is not None:
        if isinstance(document_identity, ReviewedDocumentIdentity):
            return document_identity
        if isinstance(document_identity, Mapping):
            return document_identity_from_row(
                document_identity, document_id=document_id)
        raise TypeError(
            "document_identity must be a ReviewedDocumentIdentity, a mapping or None "
            f"(got {type(document_identity).__name__}).")
    if document_id is None:
        return None
    reader = getattr(repository, "project_documents_for_project", None)
    if not callable(reader):
        return None
    documents = reader(project_id)
    drawing_ids: list[str] = []
    sets_reader = getattr(repository, "drawing_sets_for_project", None)
    drawings_reader = getattr(repository, "drawings_for_drawing_set", None)
    if callable(sets_reader) and callable(drawings_reader):
        for drawing_set in sets_reader(project_id) or ():
            for drawing in drawings_reader(drawing_set.get("id")) or ():
                if drawing.get("document_id") == document_id and drawing.get("id"):
                    drawing_ids.append(drawing.get("id"))
    return document_identity_from_documents(
        documents, project_id=project_id, document_id=document_id,
        drawing_ids=drawing_ids)


def _reviewed_source_identity_failure(
    workflow, request, package_id: str, *, project_id: str,
    document_id: str | None, document_identity, repository,
) -> str | None:
    """Why the review's named document does not agree with its evidence, or None.

    STAGE 51K6, the reviewed half of 51K5's two gaps:

      * every page the recorded extraction or the caller's supplied source evidence
        cites is bounded by the AUTHORITATIVE document row's page count — an
        out-of-range page is refused BEFORE the resolver runs and nothing is
        persisted;
      * the named `project_documents` row is checked against the project, the
        drawings the project links to it, the row's revision label and the source
        hash the workflow recorded.

    An unscoped review (no document named) returns None: its compatibility is
    preserved and no document id is invented for it. A named document that the
    caller supplied no identity for and no repository can state is also returned as
    None — the route always supplies one, and no claim of validation is made where
    no record was read.
    """
    if document_id is None:
        return None
    identity = _reviewed_document_identity(
        project_id=project_id, document_id=document_id,
        document_identity=document_identity, repository=repository)
    if identity is None:
        return None

    collection = getattr(workflow, "collection", None)
    recorded_source = None
    for candidate in getattr(collection, "candidates", ()) or ():
        if getattr(candidate, "review_package_id", None) == package_id:
            recorded_source = getattr(candidate, "extraction", None)
            break

    recorded_pages = (
        pages_of(getattr(recorded_source, "source_page", None))
        if recorded_source is not None else ())
    supplied_pages = (
        pages_of(request.source_material_list.source_page)
        if request.source_material_list is not None else ())
    drawing_ids = (
        (getattr(recorded_source, "source_drawing_id", None),)
        if recorded_source is not None else ())
    recorded_revision = (
        getattr(recorded_source, "source_revision", None)
        if recorded_source is not None else None)
    supplied_revision = (
        getattr(request.source_issue, "revision", None)
        if request.source_issue is not None else None)

    return reviewed_source_identity_failure(
        project_id=project_id,
        document_id=document_id,
        identity=identity,
        collection_source_sha256=getattr(
            collection, "source_document_sha256", None),
        recorded_pages=recorded_pages,
        supplied_pages=supplied_pages,
        recorded_drawing_ids=drawing_ids,
        recorded_revision=recorded_revision,
        supplied_revision=supplied_revision,
    )


def _resolutions_with_reviewed_bolt_callout(
    *,
    resolutions: tuple[HumanResolution, ...],
    callouts: tuple[ReviewedBoltCallout, ...],
    package_id: str,
    exception_package,
) -> tuple[HumanResolution, ...]:
    """The request's answers plus one recorded answer for the reviewed BOLT CALL-OUT.

    The production request supplies the call-out; the CONNECTION's own optional
    `PROVIDE_BOLT_CALLOUT` task is what RECORDS it. Turning the request field into an answer
    means the call-out is persisted in the append-only J22 task list with the rest of the
    review, so a later resume replays it instead of silently losing the evidence. The
    conversion is only possible when the addressed connection has that task — and the
    caller's request is what causes it to be emitted — so a missing task, a contradictory
    task shape, or a second answer to the same task is a named refusal, never a downgrade.
    """
    group = next(
        (group for group in exception_package.connection_tasks
         if group.review_package_id == package_id),
        None,
    )
    if group is None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_BOLT_CALLOUT,
            f"the connection {package_id!r} has no review task group, so a reviewed bolt "
            "call-out has nothing to be recorded against; nothing was resolved",
        )
    task = next(
        (task for task in group.tasks if task.task_type == TASK_PROVIDE_BOLT_CALLOUT),
        None,
    )
    if task is None or task.answer_type != ANSWER_BOLT_CALLOUT_VALUE:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_BOLT_CALLOUT,
            f"the connection {package_id!r} carries no reviewed bolt-call-out task of the "
            "expected shape; the call-out is never attached without the task that records "
            "it",
        )
    if any(resolution.task_id == task.task_id for resolution in resolutions):
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_BOLT_CALLOUT,
            f"the reviewed bolt call-out for {package_id!r} was supplied twice (task "
            f"{task.task_id!r}); the request never applies one evidence record twice",
        )
    callout = callouts[0]
    specification = callout.specification
    answer = {
        "source_callout": specification.source_callout,
        "quantity": specification.quantity,
        "nominal_size": specification.nominal_size,
        "grade_token": specification.grade_token,
        "source_binding": specification.source_address.as_mapping(),
    }
    return tuple(resolutions) + (HumanResolution(
        task_id=task.task_id,
        task_type=TASK_PROVIDE_BOLT_CALLOUT,
        answer_type=ANSWER_BOLT_CALLOUT_VALUE,
        answer=answer,
        evidence=callout.evidence,
    ),)


def _resolutions_with_reviewed_component_placements(
    *,
    resolutions: tuple[HumanResolution, ...],
    placements: ReviewedComponentPlacements,
    package_id: str,
    exception_package,
) -> tuple[HumanResolution, ...]:
    """The request's answers plus one recorded component-placement answer (M8B).

    The request supplies the placements; the connection's optional
    `PROVIDE_COMPONENT_PLACEMENTS` task is what RECORDS them. Converting the request field
    into an answer means the placements are persisted in the append-only J22 task list with
    the rest of the review, so a later resume replays them instead of losing the evidence.
    A missing task, a contradictory task shape or a second answer to the same task is a
    named refusal, never a downgrade.
    """
    group = next(
        (group for group in exception_package.connection_tasks
         if group.review_package_id == package_id),
        None,
    )
    if group is None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
            f"the connection {package_id!r} has no review task group, so reviewed component "
            "placements have nothing to be recorded against; nothing was resolved",
        )
    task = next(
        (task for task in group.tasks
         if task.task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS),
        None,
    )
    if task is None or task.answer_type != ANSWER_COMPONENT_PLACEMENTS_VALUE:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
            f"the connection {package_id!r} carries no reviewed component-placement task of "
            "the expected shape; placements are never attached without the task that "
            "records them",
        )
    if any(resolution.task_id == task.task_id for resolution in resolutions):
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
            f"the reviewed component placements for {package_id!r} were supplied twice "
            f"(task {task.task_id!r}); the request never applies one answer twice",
        )
    return tuple(resolutions) + (HumanResolution(
        task_id=task.task_id,
        task_type=TASK_PROVIDE_COMPONENT_PLACEMENTS,
        answer_type=ANSWER_COMPONENT_PLACEMENTS_VALUE,
        answer=copy.deepcopy(dict(placements.answer)),
        evidence=placements.evidence,
    ),)


@dataclasses.dataclass(frozen=True)
class PlacementComposition:
    """The production composition of ONE connection's recorded placement answer (M8D/M8E)."""
    projection: ComponentPlacementProjection
    assembly: object | None = None
    dispatch_result: object | None = None
    verification: object | None = None
    artifact_filename: str | None = None
    #: M8E — the exact verified bytes, their digest, the package drawing number, and the
    #: durable identity recorded for reconstruction. All None unless verification passed.
    artifact_bytes: bytes | None = None
    artifact_sha256: str | None = None
    drawing_number: str | None = None
    durable_path: str | None = None
    durable_segment: str | None = None
    source_document_sha256: str | None = None
    source_drawing_id: str | None = None
    source_citation: str | None = None
    #: M8F — the recorded answer and its attribution, so a later package can reproduce
    #: the placement rows without a live pipeline and without re-stamping the reviewer.
    review_answer: Mapping[str, object] | None = None
    reviewer: str | None = None
    decision_id: str | None = None
    review_evidence: str | None = None


def _recorded_placement_resolution(resolved, package_id: str):
    """The one RECORDED placement resolution on this connection, or None.

    It reads the replayed/live exception package, never the request object: the package
    is the durable record after `resolve_project_connection`. Two answered placement tasks
    on one connection are contradictory and refused.
    """
    package = getattr(resolved, "exception_package", None)
    if package is None:
        return None
    group = next(
        (group for group in package.connection_tasks
         if group.review_package_id == package_id), None)
    if group is None:
        return None
    answered = [
        task.resolution for task in group.tasks
        if task.task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS
        and task.resolution is not None
    ]
    if not answered:
        return None
    if len(answered) > 1:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
            f"the connection {package_id!r} carries {len(answered)} answered component-"
            "placement tasks; one connection records ONE assembly placement set",
        )
    return answered[0]


def _placement_local_components(
    resolved, *, index: int, member_rows: Mapping[str, Mapping[str, object]] | None,
    section_matcher,
) -> tuple[dict[tuple[str, int], LocalComponent], dict[str, str], dict[str, int],
           tuple[str, ...]]:
    """Derive occurrence-aware LOCAL geometry and source expectations for one connection.

    Members come from the resolved assembly's own validated members, regenerated from the
    persisted member row when the replayed pipeline carries no live geometry. The connection
    plate is inverse-moved from its POSITIONED solid by the reviewed connection location.
    A missing/ambiguous source quantity or plate mark is a stated problem, never a default.
    """
    import cadquery as cq

    pipeline = resolved.connection_records[index].pipeline
    assembly = getattr(pipeline, "reviewed_assembly", None)
    problems: list[str] = []
    local: dict[tuple[str, int], LocalComponent] = {}
    known: dict[str, str] = {}
    expected: dict[str, int] = {}
    if assembly is None:
        return local, known, expected, ("PLACEMENT_ASSEMBLY_UNAVAILABLE",)
    members = list(getattr(assembly, "members", ()) or ())
    if not members:
        members = [
            member for member in (
                getattr(assembly, "member_a", None), getattr(assembly, "member_b", None))
            if member is not None
        ]
    rows = member_rows or {}
    for member in members:
        mark = getattr(member, "mark", None)
        if not isinstance(mark, str) or not mark.strip():
            problems.append("PLACEMENT_MEMBER_IDENTITY_UNKNOWN")
            continue
        quantity = getattr(member, "quantity", None)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            row = rows.get(mark) or {}
            quantity = row.get("quantity")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            problems.append(f"PLACEMENT_EXPECTATION_UNKNOWN:MEMBER:{mark}")
            quantity = 1
        validated = getattr(member, "validated_member", None)
        if validated is None:
            row = rows.get(mark)
            if row is None:
                problems.append(f"PLACEMENT_LOCAL_GEOMETRY_UNKNOWN:MEMBER:{mark}")
                continue
            validated = real_member_to_validated_member(dict(row), section_matcher)
        geometry = generate_geometry(validated)
        component_id = f"MEMBER:{mark}"
        known[component_id] = COMPONENT_KIND_MEMBER
        expected[component_id] = quantity
        for occurrence in range(1, quantity + 1):
            local[(component_id, occurrence)] = LocalComponent(
                component_id=component_id, component_kind=COMPONENT_KIND_MEMBER,
                component_mark=mark, occurrence=occurrence,
                local_geometry=geometry, validated_member=validated,
                quantity=quantity)
    specification = getattr(pipeline, "specification", None)
    plate_mark = getattr(specification, "plate_mark", None)
    connection_geometry = getattr(assembly, "connection_geometry", None)
    plate = getattr(connection_geometry, "plate", None)
    location = getattr(assembly, "location", None)
    if not isinstance(plate_mark, str) or not plate_mark.strip():
        problems.append("PLACEMENT_PLATE_IDENTITY_UNKNOWN")
    elif plate is None or location is None:
        problems.append(f"PLACEMENT_LOCAL_GEOMETRY_UNKNOWN:PLATE:{plate_mark}")
    else:
        local_solid = plate.val() if hasattr(plate, "val") else plate
        inverse = cq.Location(
            location.x, location.y, location.z,
            location.rotation_x, location.rotation_y, location.rotation_z).inverse
        component_id = f"PLATE:{plate_mark}"
        known[component_id] = COMPONENT_KIND_PLATE
        expected[component_id] = 1
        local[(component_id, 1)] = LocalComponent(
            component_id=component_id, component_kind=COMPONENT_KIND_PLATE,
            component_mark=plate_mark, occurrence=1,
            local_geometry=local_solid.moved(inverse))
    return local, known, expected, tuple(problems)


def _compose_recorded_placements(
    resolved, *, index: int, project_id: str, package_id: str, user_id: str,
    review_client, working_root: Path, review_instance_id: str | None,
    member_rows: Mapping[str, Mapping[str, object]] | None, section_matcher,
    artifact_client=None, repository=None,
) -> PlacementComposition | None:
    """Compose the recorded placement answer into a projection, sheet and verification.

    Returns None when no placement answer was recorded. A recorded answer that cannot be
    comprised into a complete projection returns an INCOMPLETE projection: the package
    then blocks on PLACEMENT_COMPLETENESS rather than the review failing.
    """
    from app.production_coordinate_frames import current_frame_wire

    resolution = _recorded_placement_resolution(resolved, package_id)
    if resolution is None:
        return None
    answer = resolution.answer
    assembly_id = answer.get("assembly_id") if isinstance(answer, Mapping) else None
    if not isinstance(assembly_id, str) or not assembly_id.strip():
        projection = ComponentPlacementProjection(
            applied=(), problems=("PLACEMENT_ASSEMBLY_ID_UNKNOWN",),
            project_id=project_id)
        return PlacementComposition(projection=projection)
    assembly_id = assembly_id.strip()
    try:
        records = component_placements_from_answer(
            answer, project_id=project_id, assembly_id=assembly_id,
            review_revision=resolved.revision, reviewer=user_id,
            decision_id=(
                f"{package_id}/{resolved.revision}/PROVIDE_COMPONENT_PLACEMENTS"),
            review_evidence=resolution.evidence,
        )
    except (TypeError, ValueError) as invalid:
        projection = ComponentPlacementProjection(
            applied=(), problems=(f"PLACEMENT_ANSWER_INVALID:{invalid}",),
            project_id=project_id, assembly_id=assembly_id)
        return PlacementComposition(projection=projection)

    from app.cad_engine.component_placements import PROVENANCE_SYNTHETIC_TEST_FIXTURE

    synthetic = [
        record.component_id for record in records
        if record.placement_provenance == PROVENANCE_SYNTHETIC_TEST_FIXTURE]
    if synthetic:
        projection = ComponentPlacementProjection(
            applied=(), problems=tuple(
                f"PLACEMENT_SYNTHETIC_FIXTURE_REFUSED:{component_id}"
                for component_id in synthetic),
            project_id=project_id, assembly_id=assembly_id)
        return PlacementComposition(projection=projection)

    frame = current_frame_wire(project_id, client=review_client)
    try:
        local, known, expected, derivation_problems = _placement_local_components(
            resolved, index=index, member_rows=member_rows,
            section_matcher=section_matcher)
    except Exception as unavailable:  # noqa: BLE001 — a stated problem, not a 500
        projection = ComponentPlacementProjection(
            applied=(), problems=(
                f"PLACEMENT_LOCAL_GEOMETRY_UNAVAILABLE:{unavailable}",),
            project_id=project_id, assembly_id=assembly_id,
            frame_id=frame.get("frame_id"))
        return PlacementComposition(projection=projection)

    # M8G — the answer's assembly_id is a CLAIM, not membership. Bind every placed
    # component (and every connection component) to the project's AUTHORITATIVE schedule,
    # composed from recorded pages and approved membership decisions. The schedule's own
    # quantity is the expected occurrence count; it is never defaulted to one.
    try:
        membership_schedule = assembly_schedule_for_project(
            project_id, assembly_id, repository=repository)
    except AssemblyEvidenceUnavailable as unavailable:
        projection = ComponentPlacementProjection(
            applied=(), problems=(
                f"PLACEMENT_ASSEMBLY_UNAVAILABLE:{unavailable.code}:{unavailable.detail}",),
            project_id=project_id, assembly_id=assembly_id,
            frame_id=frame.get("frame_id"))
        return PlacementComposition(projection=projection)
    membership_problems, schedule_expected = bind_component_placements_to_assembly(
        records, schedule=membership_schedule, known_components=known)
    derivation_problems = tuple(dict.fromkeys(
        (*derivation_problems, *membership_problems)))
    if schedule_expected:
        expected = {**expected, **schedule_expected}

    projection = project_component_placements(
        records, known_components=known, current_frame_id=frame.get("frame_id"),
        current_frame_state=frame.get("state"), assembly_id=assembly_id,
        expected_occurrences=expected, project_id=project_id)
    problems = tuple(dict.fromkeys((*derivation_problems, *projection.problems)))
    if problems != projection.problems:
        projection = dataclasses.replace(projection, problems=problems)
    if not projection.complete:
        return PlacementComposition(projection=projection)

    try:
        assembly = build_reviewed_placement_assembly(
            records, local, project_id=project_id, assembly_id=assembly_id,
            known_components=known, expected_occurrences=expected,
            current_frame_id=frame.get("frame_id"),
            current_frame_state=frame.get("state"))
    except GeometryValidationError as refused:
        return PlacementComposition(projection=dataclasses.replace(
            projection, problems=(f"PLACEMENT_ASSEMBLY_REFUSED:{refused}",)))
    segment = connection_artifact_segment(
        package_id, review_instance_id, resolved.revision)
    # M8E — the drawing number identifies the PACKAGE + ASSEMBLY, so two connections
    # naming the same assembly cannot share a package artifact identity.
    drawing_number = f"FAB-{package_id}-{assembly_id}"
    collection = getattr(resolved, "collection", None)
    source_hash = getattr(collection, "source_document_sha256", None)
    source_drawing_id = getattr(collection, "source_drawing_id", None)
    source_citation = (
        f"REVIEWED PLACEMENT DECISION "
        f"{package_id}/{resolved.revision}/PROVIDE_COMPONENT_PLACEMENTS")
    output_dir = connection_workspace(
        project_id, f"{segment}-placement", working_dir=working_root)
    dispatch = dispatch_reviewed_placement_drawing(
        assembly, output_dir,
        pdf_kwargs={
            "drawing_number": drawing_number,
            "revision": str(resolved.revision),
            "project_id": project_id,
            "source_drawing_id": source_drawing_id,
            "source_document_sha256": source_hash,
            "source_view": "COMPONENT PLACEMENT",
            "source_citation": source_citation,
        })
    if dispatch.output_status != OUTPUT_STATUS_GENERATED or not dispatch.generated_files:
        return PlacementComposition(
            projection=dataclasses.replace(
                projection, problems=(
                    "PLACEMENT_DRAWING_NOT_GENERATED:"
                    f"{dispatch.generation_error or dispatch.output_status}",)),
            assembly=assembly, dispatch_result=dispatch)
    verification = verify_reviewed_placement_drawing(dispatch, assembly=assembly)
    if verification.verification_status != VERIFICATION_STATUS_VERIFIED:
        failures = tuple(
            f"{check.code}:{check.status}" for check in verification.failures)
        return PlacementComposition(
            projection=dataclasses.replace(
                projection, problems=(
                    "PLACEMENT_DRAWING_NOT_VERIFIED:"
                    + (",".join(failures) or verification.verification_status),)),
            assembly=assembly, dispatch_result=dispatch, verification=verification)

    # M8E — bind the package artifact to the EXACT bytes the independent verifier read.
    path = Path(dispatch.generated_files[0])
    try:
        content = path.read_bytes()
    except OSError as unavailable:
        return PlacementComposition(
            projection=dataclasses.replace(
                projection, problems=(
                    f"PLACEMENT_DRAWING_UNREADABLE:{unavailable}",)),
            assembly=assembly, dispatch_result=dispatch, verification=verification)
    actual_sha = hashlib.sha256(content).hexdigest()
    if actual_sha != verification.sha256 or actual_sha != dispatch.artifact_sha256:
        return PlacementComposition(
            projection=dataclasses.replace(
                projection, problems=(
                    "PLACEMENT_DRAWING_DIGEST_MISMATCH:"
                    f"verified={verification.sha256},dispatch={dispatch.artifact_sha256},"
                    f"read={actual_sha}",)),
            assembly=assembly, dispatch_result=dispatch, verification=verification)

    # Durable identity for later package reconstruction. The uploaded bytes are the same
    # bytes the verifier read, enforced by `expected_sha256` before the storage call.
    durable_segment = f"{segment}-placement"
    durable = None
    storage_problem = None
    try:
        durable = upload_verified_artifact(
            user_id=user_id,
            project_id=project_id,
            connection_id=durable_segment,
            content=content,
            verification_status=VERIFICATION_STATUS_VERIFIED,
            client=artifact_client,
            expected_sha256=actual_sha,
            upsert=True,
        )
    except Exception as unavailable:  # noqa: BLE001 — a stated blocker, never a false pass
        storage_problem = f"PLACEMENT_ARTIFACT_NOT_STORED:{unavailable}"
    if storage_problem is not None:
        return PlacementComposition(
            projection=dataclasses.replace(
                projection, problems=(storage_problem,)),
            assembly=assembly, dispatch_result=dispatch, verification=verification,
            artifact_filename=path.name, artifact_bytes=content,
            artifact_sha256=actual_sha, drawing_number=drawing_number,
            durable_segment=durable_segment,
            source_document_sha256=source_hash,
            source_drawing_id=source_drawing_id, source_citation=source_citation)

    projection = dataclasses.replace(
        projection,
        connection_id=package_id,
        review_revision=resolved.revision,
        artifact_sha256=actual_sha,
        artifact_drawing_number=drawing_number,
        artifact_filename=path.name,
        artifact_verified=True,
    )
    return PlacementComposition(
        projection=projection, assembly=assembly, dispatch_result=dispatch,
        verification=verification, artifact_filename=path.name,
        artifact_bytes=content, artifact_sha256=actual_sha,
        drawing_number=drawing_number, durable_path=durable,
        durable_segment=durable_segment,
        source_document_sha256=source_hash,
        source_drawing_id=source_drawing_id, source_citation=source_citation,
        review_answer=answer, reviewer=user_id,
        decision_id=f"{package_id}/{resolved.revision}/PROVIDE_COMPONENT_PLACEMENTS",
        review_evidence=resolution.evidence)


def _placement_package_view(composition: PlacementComposition):
    """The package view record for a VERIFIED placement sheet, or None."""
    if (composition.artifact_bytes is None
            or composition.artifact_sha256 is None
            or composition.drawing_number is None):
        return None
    import types

    return types.SimpleNamespace(
        drawing_number=composition.drawing_number,
        parent_assembly=composition.projection.assembly_id,
        source_view="COMPONENT PLACEMENT",
        source_document_sha256=composition.source_document_sha256 or "",
        source_citation=composition.source_citation or "",
        required_text=(),
        pdf_bytes=composition.artifact_bytes,
        artifact_kind="REVIEWED_PLACEMENT",
    )


def _recorded_placement_entry(resolved, *, index: int, package_id: str):
    """The recorded placement-artifact entry for this connection, or None."""
    record = resolved.connection_records[index]
    stage = getattr(record, "recorded_stage_evidence", None)
    if not isinstance(stage, Mapping):
        return None
    entry = stage.get("placement_artifact")
    if not isinstance(entry, Mapping):
        return None
    if entry.get("review_package_id") != package_id:
        return None
    return entry


def _recorded_placement_view(
    resolved, *, index: int, project_id: str, package_id: str, user_id: str,
    working_root: Path, artifact_client, entry=None, repository=None,
):
    """A package view rebuilt from the DURABLE placement artifact recorded earlier.

    It does not recompose geometry (a replayed connection carries no live pipeline); it
    downloads the exact recorded bytes with their recorded digest and reuses them. None
    when no recorded artifact exists or it cannot be verified.
    """
    entry = entry or _recorded_placement_entry(
        resolved, index=index, package_id=package_id)
    if not isinstance(entry, Mapping):
        return None
    durable_path = entry.get("durable_path")
    durable_segment = entry.get("durable_segment")
    expected_sha = entry.get("sha256")
    assembly_id = entry.get("assembly_id")
    drawing_number = entry.get("drawing_number")
    if entry.get("artifact_kind") != "REVIEWED_PLACEMENT" \
            or entry.get("verification_status") != VERIFICATION_STATUS_VERIFIED \
            or entry.get("review_package_id") != package_id \
            or not isinstance(assembly_id, str) or not assembly_id.strip() \
            or not isinstance(drawing_number, str) or not drawing_number.strip() \
            or not isinstance(durable_path, str) or not isinstance(durable_segment, str) \
            or not isinstance(expected_sha, str) \
            or not isinstance(entry.get("review_revision"), int) \
            or entry["review_revision"] < 0:
        return None
    # M8F — the entry must name THIS connection's own durable object, not merely a
    # segment that happens to resolve. A stale/foreign/revision-shifted entry is refused.
    expected_path = durable_object_path(user_id, project_id, durable_segment)
    if durable_path != expected_path:
        return None
    try:
        local_path, actual_sha = download_connection_artifact(
            user_id=user_id, project_id=project_id,
            artifact_segment=durable_segment, connection_id=durable_segment,
            expected_sha256=expected_sha, working_dir=working_root,
            client=artifact_client)
        content = Path(local_path).read_bytes()
    except Exception:  # noqa: BLE001 — an unreachable artifact is not a verified one
        return None
    if hashlib.sha256(content).hexdigest() != expected_sha:
        return None
    import types

    rows: tuple[dict[str, object], ...] = ()
    answer = entry.get("answer")
    if not isinstance(answer, Mapping) \
            or not isinstance(answer.get("components"), (list, tuple)):
        return None
    try:
        records = component_placements_from_answer(
            answer, project_id=project_id, assembly_id=assembly_id,
            review_revision=entry["review_revision"],
            reviewer=entry.get("reviewer") or "RECORDED REVIEWER",
            decision_id=entry.get("decision_id"),
            review_evidence=entry.get("review_evidence"))
    except (TypeError, ValueError):
        return None
    if not records:
        return None
    # M8G — replay is not a bypass: the recorded answer is re-bound to the project's
    # authoritative schedule before the artifact can be reported as accepted.
    try:
        membership_schedule = assembly_schedule_for_project(
            project_id, assembly_id, repository=repository)
    except AssemblyEvidenceUnavailable:
        return None
    membership_problems, _expected = bind_component_placements_to_assembly(
        records, schedule=membership_schedule,
        known_components={record.component_id: record.component_kind
                          for record in records})
    if membership_problems:
        return None
    from app.cad_engine.component_placements import placement_manifest_rows

    rows = placement_manifest_rows(records)
    artifact = {
        "drawing_number": drawing_number,
        "filename": f"{drawing_number}.pdf",
        "artifact_sha256": expected_sha,
        "verification_status": VERIFICATION_STATUS_VERIFIED,
        "review_revision": entry["review_revision"],
        "assembly_id": assembly_id,
        "source_document_sha256": entry.get("source_document_sha256"),
        "source_citation": entry.get("source_citation"),
    }
    return types.SimpleNamespace(
        drawing_number=drawing_number,
        parent_assembly=assembly_id,
        source_view="COMPONENT PLACEMENT",
        source_document_sha256=entry.get("source_document_sha256") or "",
        source_citation=entry.get("source_citation") or "",
        required_text=(),
        pdf_bytes=content,
        artifact_kind="REVIEWED_PLACEMENT",
        review_package_id=package_id,
        placement_state="ANSWERED_ACCEPTED",
        placement_rows=rows,
        placement_artifact=artifact,
    )


def _scope_placement_reviews(
    resolved, *, project_id: str, user_id: str, working_root: Path, artifact_client,
    package_id: str, scope_package_ids: Sequence[str] | None,
    addressed_review: Mapping[str, Any] | None = None, repository=None,
) -> tuple[dict[str, Any], ...]:
    """Every included connection's placement review, or a fail-closed blocker.

    A connection with no placement task contributes nothing (review never requested). A
    connection whose task is OPEN, answered-but-unrefused, or whose recorded artifact is
    missing/unreadable contributes a review that BLOCKS the package. A recorded verified
    artifact contributes its exact bytes and recorded rows.
    """
    from app.cad_engine.component_placements import (
        PLACEMENT_STATE_NOT_REQUESTED,
        PLACEMENT_STATE_OPEN,
        component_placement_review_state,
    )

    scope = set(scope_package_ids) if scope_package_ids is not None else None
    reviews: list[dict[str, Any]] = []
    for position, state in enumerate(resolved.connections):
        connection = resolved.connections[position]
        state_package_id = connection.package_id
        if scope is not None and state_package_id not in scope:
            continue
        if addressed_review is not None and state_package_id == package_id:
            reviews.append(dict(addressed_review))
            continue
        group = next(
            (group for group in getattr(
                getattr(resolved, "exception_package", None), "connection_tasks", ())
             if group.review_package_id == state_package_id),
            None)
        tasks = tuple(group.tasks) if group is not None else ()
        try:
            review_state = component_placement_review_state(
                tasks, review_package_id=state_package_id,
                head_revision=getattr(resolved, "revision", None))
        except ValueError as contradictory:
            reviews.append({
                "review_package_id": state_package_id,
                "connection_id": getattr(connection, "connection_id", None),
                "assembly_id": None, "state": "CONTRADICTORY",
                "rows": (), "artifact": None, "view": None,
                "problems": (f"PLACEMENT_REVIEW_CONTRADICTORY:{contradictory}",),
            })
            continue
        if review_state.state == PLACEMENT_STATE_NOT_REQUESTED:
            continue
        entry = _recorded_placement_entry(
            resolved, index=position, package_id=state_package_id)
        if entry is not None:
            view = _recorded_placement_view(
                resolved, index=position, project_id=project_id,
                package_id=state_package_id, user_id=user_id,
                working_root=working_root, artifact_client=artifact_client,
                entry=entry, repository=repository)
            if view is not None:
                reviews.append({
                    "review_package_id": state_package_id,
                    "connection_id": getattr(connection, "connection_id", None),
                    "assembly_id": view.parent_assembly,
                    "state": view.placement_state,
                    "rows": view.placement_rows,
                    "artifact": view.placement_artifact,
                    "view": view,
                    "problems": (),
                })
                continue
            reviews.append({
                "review_package_id": state_package_id,
                "connection_id": getattr(connection, "connection_id", None),
                "assembly_id": entry.get("assembly_id"),
                "state": "ANSWERED_REFUSED",
                "rows": (), "artifact": None, "view": None,
                "problems": (
                    "PLACEMENT_ARTIFACT_UNAVAILABLE: the recorded placement artifact "
                    "could not be retrieved with its verified digest",),
            })
            continue
        code = (
            "PLACEMENT_REVIEW_OPEN: a placement review is requested but unanswered"
            if review_state.state == PLACEMENT_STATE_OPEN
            else "PLACEMENT_ARTIFACT_MISSING: the placement review was answered but no "
                 "verified artifact was recorded")
        reviews.append({
            "review_package_id": state_package_id,
            "connection_id": getattr(connection, "connection_id", None),
            "assembly_id": review_state.assembly_id,
            "state": review_state.state,
            "rows": (), "artifact": None, "view": None,
            "problems": (code,),
        })

    # M8G — two included connections may not claim the SAME component occurrence of the
    # same assembly. The occurrence identity is (assembly, component occurrence); a
    # duplicate is a refusal, never two independently accepted artifacts.
    occurrence_owner: dict[tuple[str, str, int], str] = {}
    for review in reviews:
        assembly = review.get("assembly_id")
        review_package_id = review.get("review_package_id")
        if not isinstance(assembly, str) or not isinstance(review_package_id, str):
            continue
        for row in review.get("rows", ()) or ():
            component_id = row.get("component_id")
            occurrence = row.get("occurrence")
            if not isinstance(component_id, str) or not isinstance(occurrence, int):
                continue
            key = (assembly, component_id, occurrence)
            owner = occurrence_owner.get(key)
            if owner is not None and owner != review_package_id:
                review["state"] = "ANSWERED_REFUSED"
                review["problems"] = tuple(review.get("problems", ())) + (
                    f"PLACEMENT_DUPLICATE:{assembly}/{component_id}/{occurrence} "
                    f"(also claimed by {owner})",)
            else:
                occurrence_owner[key] = review_package_id
    return tuple(reviews)


def _resolve(
    *,
    binding,
    package_id: str,
    request: ResolutionRequest,
    working_root: Path,
    artifact_client,
    review_client,
    pointer_client,
    section_matcher,
    repository,
    history,
    document_id: str | None = None,
    document_identity: ReviewedDocumentIdentity | None = None,
    review_instance_id: str | None = None,
) -> ProductionResolutionOutcome:
    """Every step between the claim and the release, in the required order."""
    project_id = binding.project_id
    # M1.1.1 — TWO IDENTITIES. `binding.identity` is the authenticated reviewer and is
    # what every recorded reviewer field carries. `storage_owner_id` is the project's
    # RECORDED owner and is the first segment of every object this project owns. Under
    # workspace access they are different people, so using the caller's id as the
    # storage namespace would file artifacts where the project's own readers never look.
    # The fallback keeps direct library callers that predate the field behaving exactly
    # as they did (the single-user case, where reviewer and owner were the same).
    storage_owner_id = getattr(binding, "storage_owner_id", None) or binding.identity.user_id

    # ---- RESUME: revision 0 plus the persisted chain, and the expected-revision guard.
    # ---- STAGE 7W — the chain replayed is the NAMED INSTANCE's own, so an ISO revision can
    # ---- never enter an ASSY resolution and the revision this request is compared against is
    # ---- the revision of the chain it will write into.
    resume_kwargs = {
        "section_matcher": section_matcher,
        "expected_revision": request.expected_revision,
        "repository": repository,
        "history": history,
        # The SAME document scope the review was read under. Resolution must not silently
        # fall back to a project-wide reconstruction the review never used.
        "document_id": document_id,
        "review_instance_id": review_instance_id,
    }
    if request.reviewed_bolt_specifications:
        # M5A — this request explicitly asks to record a bolt call-out, so the connection's
        # OPTIONAL task must exist in the contract it is answered against. The recorded task
        # history is recovered inside the resume, so later requests need not repeat this.
        # Omitted entirely when no call-out is supplied, so every existing caller and test
        # double keeps the exact keyword set it had.
        resume_kwargs["request_bolt_callout_package_ids"] = (package_id,)
    if request.reviewed_component_placements is not None:
        # M8B — the placement task must exist in the contract the answer is recorded
        # against, and it must name the reviewer's own assembly reference.
        resume_kwargs["request_component_placement_package_ids"] = (package_id,)
        resume_kwargs["component_placement_assembly_reference"] = (
            request.reviewed_component_placements.assembly_id)
    resumed = resume_project_workflow(project_id, **resume_kwargs)
    if resumed is None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_PROJECT_UNKNOWN,
            f"the reconstruction found no project {project_id!r}, so there is nothing to "
            "resolve",
        )

    # The ten-key agreement guard is NOT restated here, because it has already run and
    # has already refused: `replay_revision` compares every rebuilt state against the
    # rows it was rebuilt from and raises `RESUMPTION_DISAGREES_WITH_HISTORY` on any
    # divergence, so a `ResumedProjectWorkflow` that exists at all is one whose every
    # replayed revision agreed. A second check over `resumed.agreements` would be a
    # branch no request can reach, and a guard that cannot fire is worse than no guard:
    # it reads as protection while proving nothing. The route inherits the refusal
    # instead, and `ResumptionRefused` propagates to the caller as itself.
    workflow = resumed.workflow
    exception_package = workflow.exception_package
    if exception_package is None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_NO_REVIEW_LAYER,
            f"the resumed workflow for {project_id!r} carries no exception-resolution "
            "contract, so no task can be validated against a connection and no answer "
            "could be recorded",
        )

    # ---- M5A — the reviewed BOLT CALL-OUT becomes the connection's own recorded answer
    # ---- BEFORE ownership/replay, so it is validated, applied and persisted by exactly the
    # ---- same path as every other human answer.
    effective_resolutions = request.resolutions
    if request.reviewed_bolt_specifications:
        effective_resolutions = _resolutions_with_reviewed_bolt_callout(
            resolutions=effective_resolutions,
            callouts=request.reviewed_bolt_specifications,
            package_id=package_id,
            exception_package=exception_package,
        )
    if request.reviewed_component_placements is not None:
        effective_resolutions = _resolutions_with_reviewed_component_placements(
            resolutions=effective_resolutions,
            placements=request.reviewed_component_placements,
            package_id=package_id,
            exception_package=exception_package,
        )

    # ---- THE DECLARED JOB SCOPE. Validated against THIS project's CURRENT workflow,
    # ---- after the resume and before any task is applied. The addressed connection must
    # ---- be in the scope; every member must be a known connection; duplicates are refused
    # ---- at the request boundary. Canonical order is the workflow's own submission order.
    scope_package_ids = request.scope_package_ids
    if scope_package_ids is not None:
        known_package_ids = tuple(c.package_id for c in workflow.connections)
        if not scope_package_ids:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_PACKAGE_SCOPE,
                "the declared job scope is empty; nothing was resolved",
            )
        if len(set(scope_package_ids)) != len(scope_package_ids):
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_PACKAGE_SCOPE,
                "the declared job scope names a connection more than once; nothing was "
                "resolved",
            )
        unknown_scope = tuple(
            pid for pid in scope_package_ids if pid not in known_package_ids)
        if unknown_scope:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_PACKAGE_SCOPE,
                f"the declared job scope names {list(unknown_scope)}, which are not "
                f"connections of this project's current workflow "
                f"({list(known_package_ids)}); nothing was resolved",
            )
        if package_id not in scope_package_ids:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_PACKAGE_SCOPE,
                f"the declared job scope does not include the addressed connection "
                f"{package_id!r}; a request never resolves a connection outside its own "
                "scope",
            )
        scope_package_ids = tuple(
            pid for pid in known_package_ids if pid in set(scope_package_ids))

    # ---- SOURCE-EVIDENCE BINDING. Supplied source evidence must be anchored to the
    # ---- server's own recorded document identity. If the store cannot establish one, the
    # ---- evidence is refused rather than printed as a server fact; a mismatching hash is a
    # ---- caller-claim refusal (422), never a 500.
    source_binding_failure = _source_evidence_binding_failure(
        workflow, request, package_id)
    if source_binding_failure is not None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_SOURCE_EVIDENCE,
            "the supplied source evidence cannot be bound to the server's recorded source "
            f"identity ({source_binding_failure}); nothing was resolved and nothing was "
            "recorded",
        )

    # ---- STAGE 51K6 — THE REVIEWED DOCUMENT'S OWN IDENTITY AND PAGE COUNT. Every
    # ---- cited page is bounded by the authoritative document row BEFORE the resolver
    # ---- runs, and the row must agree with the project, the drawing, the revision and
    # ---- the recorded source hash the decision used. Refused as a caller/evidence
    # ---- refusal (422), never a 500, and nothing has been persisted.
    reviewed_identity_failure = _reviewed_source_identity_failure(
        workflow, request, package_id, project_id=project_id,
        document_id=document_id, document_identity=document_identity,
        repository=repository)
    if reviewed_identity_failure is not None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_SOURCE_EVIDENCE,
            "the reviewed document's own identity does not agree with the decision's "
            f"evidence ({reviewed_identity_failure}); nothing was resolved and nothing "
            "was recorded",
        )

    # Every known connection the declared scope did NOT evaluate. Reported on the response
    # and (through 7AQ/7AR) in the package manifest; never dropped silently.
    excluded_connections: tuple[dict[str, Any], ...] = ()
    if scope_package_ids is not None:
        included = set(scope_package_ids)
        excluded_connections = tuple(
            {
                "package_id": connection.package_id,
                "connection_id": connection.connection_id,
                "decision": connection.decision,
                "output_status": connection.output_status,
                "verification_status": connection.verification_status,
                "evaluated": False,
                "reason_code": "EXCLUDED_OUT_OF_REQUESTED_SCOPE",
            }
            for connection in workflow.connections
            if connection.package_id not in included
        )

    # ---- TASK OWNERSHIP: J46's reusable seam, BEFORE any part of the request is applied
    validate_resolution_task_ownership(
        package_id=package_id,
        task_index=task_index_from_exception_package(exception_package),
        resolutions=effective_resolutions,
    )

    # ---- PACKAGE VALIDATION: the target is a connection OF THE RESUMED WORKFLOW, and
    # ---- its position comes from the workflow's own order, never from anything a caller
    # ---- said. The ownership seam above already refused a package that is not a
    # ---- connection of this project, so this is expected to be satisfied — but the two
    # ---- sets are not the same derivation (that seam reads the exception contract's task
    # ---- groups, this reads the workflow's connections), and this route does not assume
    # ---- two independently derived groupings of the same project coincide.
    index = next(
        (
            position
            for position, connection in enumerate(workflow.connections)
            if connection.package_id == package_id
        ),
        None,
    )
    if index is None:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_NO_SUCH_CONNECTION,
            f"{package_id!r} is not a connection of this project's resumed workflow "
            f"(connections: {[c.package_id for c in workflow.connections]}); nothing was "
            "resolved and nothing was recorded",
        )

    # ---- LOCATION FRAME BINDING (STAGE 7J-C). A reviewed location is only meaningful in a
    # ---- coordinate frame, so its answer must name the frame in force. The identity the
    # ---- client submitted is COMPARED with the project's OWN current frame and is never
    # ---- trusted: a missing, forged, unknown or stale identity (the frame changed between
    # ---- display and submission) is refused here, and this route chooses no frame. Every
    # ---- refusal is stated before anything is resolved or recorded.
    from app.cad_engine.attachment_placement import (
        bind_attachment_placement_answer_to_current_frame,
    )
    from app.cad_engine.connection_locations import (
        bind_location_answer_to_current_frame,
        current_frame_identity,
    )

    for resolution in effective_resolutions:
        if resolution.answer_type == ANSWER_LOCATION_VALUE:
            _bound, frame_refusal = bind_location_answer_to_current_frame(
                resolution.answer, project_id=project_id, client=review_client,
            )
            if frame_refusal is not None:
                raise ResolutionRouteRefused(
                    RESOLUTION_REFUSED_LOCATION_FRAME,
                    f"{frame_refusal}: the location answer for package {package_id!r} does not "
                    "name the project's current coordinate frame; nothing was resolved and "
                    "nothing was recorded",
                )
        elif resolution.answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE:
            try:
                current_id = current_frame_identity(project_id, client=review_client)
            except Exception as unreadable:  # noqa: BLE001 — an unreadable frame is a refusal
                raise ResolutionRouteRefused(
                    RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME,
                    "the project's coordinate frame could not be read "
                    f"({unreadable}); the attachment placement answer was not applied",
                ) from unreadable
            _bound, frame_refusal = bind_attachment_placement_answer_to_current_frame(
                resolution.answer, current_frame_id=current_id,
            )
            if frame_refusal is not None:
                raise ResolutionRouteRefused(
                    RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME,
                    f"{frame_refusal}: the attachment placement answer for package "
                    f"{package_id!r} does not name the project's current coordinate frame; "
                    "nothing was resolved and nothing was recorded",
                )
        elif resolution.answer_type == ANSWER_COMPONENT_PLACEMENTS_VALUE:
            # M8D — compare the submitted frame identity with the project's OWN current
            # frame. A forged, stale, missing or non-current frame is refused; this branch
            # never declares a frame and never rewrites a client value.
            from app.production_coordinate_frames import current_frame_wire

            frame_block = current_frame_wire(project_id, client=review_client)
            _bound, frame_refusal = bind_component_placement_answer_to_current_frame(
                resolution.answer,
                current_frame_state=frame_block["state"],
                current_frame_id=frame_block["frame_id"],
            )
            if frame_refusal is not None:
                raise ResolutionRouteRefused(
                    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME,
                    f"{frame_refusal}: the component placement answer for package "
                    f"{package_id!r} is not expressed in the project's current coordinate "
                    "frame; nothing was resolved and nothing was recorded",
                )

    # M8G — the review field's assembly_id is a client CLAIM. Before anything is resolved or
    # recorded, bind its components to the project's AUTHORITATIVE assembly schedule. An
    # unknown/empty assembly, a mark the assembly does not state, an unresolved membership or
    # an uncontested source quantity is a refusal; a client id never proves membership.
    if request.reviewed_component_placements is not None:
        claimed = request.reviewed_component_placements
        try:
            claimed_records = component_placements_from_answer(
                claimed.answer, project_id=project_id,
                assembly_id=claimed.assembly_id, reviewer="VALIDATION_ONLY")
        except (TypeError, ValueError) as invalid:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
                f"the reviewed component placements could not be decoded: {invalid}",
            ) from invalid
        try:
            claimed_schedule = assembly_schedule_for_project(
                project_id, claimed.assembly_id, repository=repository)
        except AssemblyEvidenceUnavailable as unavailable:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE,
                f"the placement answer names assembly {claimed.assembly_id!r}, but this "
                f"project's recorded evidence could not be composed "
                f"({unavailable.code}: {unavailable.detail}); nothing was recorded",
            ) from unavailable
        # The request-boundary check answers MEMBERSHIP only. Occurrence counts are checked
        # against the same schedule by the projection, where the package reports them.
        membership_problems, _expected = bind_component_placements_to_assembly(
            claimed_records, schedule=claimed_schedule,
            known_components={
                record.component_id: record.component_kind
                for record in claimed_records},
            check_occurrences=False)
        if membership_problems:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP,
                "the reviewed placement names assembly "
                f"{claimed.assembly_id!r}, but the project's own evidence does not place "
                f"every component there: {'; '.join(membership_problems)}; nothing was "
                "resolved and nothing was recorded",
            )

    # ---- RESOLUTION: 7AJ's own resolver, which runs 7AC, 7AD, 7AA, 7Z, 7AE, 7AF and
    # ---- 7AG for this one connection and nothing else. Generation and verification
    # ---- happen inside it; this route calls neither of them.
    #
    # `expected_revision` is the head the resume just established, which IS this
    # workflow's own revision — the resolver's optimistic check is therefore satisfied by
    # construction. It is passed rather than omitted so that the resolver's guard is
    # exercised against the persisted head and not against whatever revision a
    # future reconstruction happens to carry.
    # STAGE 7L-R — the assembly schedule the REVIEWER's own selection asks for, composed from
    # the project's recorded evidence over every document it has (7L-Q) and handed down the
    # existing seam as plain data. `None` when the reviewer named no assembly: nothing is
    # composed, and the sheet is drawn exactly as it was before this stage.
    #
    # An assembly whose evidence cannot be READ is refused here rather than passed on as an
    # empty schedule. The two are different findings — "the records state nothing about this
    # assembly" and "these records could not be composed" — and the second must never wear the
    # first's clothes. The refusal is about the project's STATE, so it is a 409 like a stale
    # revision, not a 500 and not a 422: the request was well formed.
    assembly_schedule = None
    if request.assembly_reference is not None:
        try:
            assembly_schedule = assembly_schedule_for_project(
                project_id, request.assembly_reference, repository=repository,
            )
        except AssemblyEvidenceUnavailable as unavailable:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE,
                f"the reviewer named assembly {request.assembly_reference!r} for this "
                "connection, but this project's recorded evidence could not be composed "
                f"({unavailable.code}: {unavailable.detail}). Nothing was recorded, and an "
                "unreadable source is never presented as an empty assembly",
            )

    # M67G — the connection artifact's identity is review-instance scoped. The resolver
    # contract increments the workflow revision by exactly one; the local workspace is
    # created with the same segment the durable upload/pointer/package gate will use.
    workspace_segment = connection_artifact_segment(
        package_id, review_instance_id, workflow.revision + 1)
    workspace = connection_workspace(project_id, workspace_segment, working_dir=working_root)
    # The existing call's keyword set is preserved EXACTLY when no reviewed source evidence
    # is supplied, so every existing caller and test double keeps its signature. Each new
    # channel is additive and present only when the caller actually supplied it.
    resolve_kwargs: dict[str, Any] = {
        "package_id": package_id,
        "resolutions": list(effective_resolutions),
        "output_dir": str(workspace),
        "expected_revision": resumed.head_revision,
        "assembly_schedule": assembly_schedule,
        # SOURCE-EVIDENCE disagreements, carried by the resume from the reconstruction that
        # read this project's pages. They reach the rerun (site C) and the paired re-obtain
        # (site D) as plain data, so a value the drawing contradicts cannot drive an
        # automated output for the connection being resolved — and both sites decide on
        # IDENTICAL inputs.
        "source_disagreements_by_package_id": resumed.source_disagreements_by_package_id,
        # M67E — the reviewer's explicit part-sheet request, forwarded unchanged to the
        # existing dispatch seam. Empty means no part sheets, preserving every existing
        # request exactly.
        "single_part_member_marks": request.single_part_member_marks or None,
        # M50 — the AUTHENTICATED reviewer this request was authorized as. The dedicated
        # welded path records it in its outcome and refuses without it; it is never taken
        # from the request body.
        "reviewer": binding.identity.user_id,
    }
    if request.source_material_list is not None:
        resolve_kwargs["source_material_list"] = request.source_material_list
    if request.source_issue is not None:
        resolve_kwargs["source_issue"] = request.source_issue
    if request.general_notes:
        resolve_kwargs["general_notes"] = request.general_notes
    if request.general_notes_source is not None:
        resolve_kwargs["general_notes_source"] = request.general_notes_source
    if request.drawing_date is not None:
        resolve_kwargs["drawing_date"] = request.drawing_date
    if request.project_name is not None:
        resolve_kwargs["project_name"] = request.project_name
    if request.reviewed_weld_requirement is not None:
        # An explicit reviewer-read GENERAL weld requirement. The rerun validates it,
        # binds it to this connection's recorded source, refuses a conflict with a usable
        # captured reading, and carries it to the spec/drawing. It is never inferred.
        resolve_kwargs["reviewed_weld_requirement"] = request.reviewed_weld_requirement
    try:
        resolved = resolve_project_connection(workflow, **resolve_kwargs)
    except WorkflowStageFailureError as error:
        # Only a stage failure that NAMES a supplied source-evidence channel is a
        # caller-claim refusal (422). An unrelated stage failure stays the 500 it was.
        supplied_source_evidence = (
            request.source_material_list is not None
            or request.source_issue is not None
            or bool(request.general_notes)
            or request.project_name is not None
            or request.drawing_date is not None
            or request.reviewed_weld_requirement is not None
            or bool(request.reviewed_bolt_specifications)
            or request.reviewed_component_placements is not None)
        if supplied_source_evidence and _is_source_evidence_stage_failure(error):
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_SOURCE_EVIDENCE,
                "the supplied source evidence could not be bound to the project's recorded "
                f"source identity: {error}; nothing was resolved and nothing was recorded",
            ) from error
        raise

    # The resolver's own contract is that every other connection keeps its previous state
    # object and record untouched and the addressed one is replaced IN PLACE, so the
    # position found above is the position in the next state.
    state = resolved.connections[index]
    record = resolved.connection_records[index]
    # M67G — the one segment every artifact identity in this request uses. It is derived
    # from the RECORDED resolver revision (which the persistence barrier below re-reads),
    # never from a caller value.
    artifact_segment = connection_artifact_segment(
        package_id, review_instance_id, resolved.revision)
    # M50 — the dedicated welded dispatch, when this resolve took that path. It is a
    # geometry/drawing proof, never a fabrication-output decision, and it is delivered as a
    # verified artifact without writing the fabrication pointer.
    welded = getattr(record, "welded_dispatch", None)
    # M51A — turn the verified dispatch into the exact evidence record that will be written
    # ATOMICALLY with this revision. Building it now, before any persistence, means a record
    # whose bytes no longer match their own verification manifest refuses the whole revision
    # rather than being written and discovered later.
    welded_evidence = None
    if welded is not None and getattr(welded, "dispatched", False):
        # M65 — the evidence contract now dispatches by topology. T_JOINT_90 keeps its M48
        # schema; SHS_PFC_TEE uses its own specification/geometry/verifier. The store's
        # topology CHECK and writer permit both only after the prepared M65 migration is
        # applied; until then the write refuses and nothing is recorded.
        try:
            welded_evidence = build_welded_review_evidence(
                project_id=project_id,
                review_revision=resolved.revision,
                review_package_id=package_id,
                review_instance_id=review_instance_id,
                reviewer_id=binding.identity.user_id,
                dispatch=welded,
            )
        except WeldedReviewEvidenceRefused as refused:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_WELDED_EVIDENCE,
                f"the verified welded result could not be recorded as review evidence "
                f"({refused.code}: {refused.detail}). Nothing was recorded.",
            ) from refused

    failures: list[str] = []

    # ---- UPLOAD: AUTO only, and only for an artifact that genuinely verified.
    # ----
    # ---- M50 — the dedicated welded proof is deliberately NOT uploaded through the
    # ---- fabrication-artifact path. That path stores every object as
    # ---- `<connection>/fabrication.pdf`, which would present a synthetic geometry proof as
    # ---- a fabrication deliverable. The welded artifact stays in this request's workspace,
    # ---- and its verified identity (filename/sha256/size/pages, never a local path) is
    # ---- exposed in the response's `welded` detail and in the recorded manifests.
    durable: str | None = None
    durable_sha: str | None = None
    durable_artifacts: list[dict[str, Any]] = []
    if state.decision == AUTOMATION_DECISION_AUTO:
        verification_result = record.verification_result
        durable, durable_sha, failures = _deliver_artifact(
            verification=verification_result,
            project_id=project_id,
            user_id=storage_owner_id,
            connection_segment=artifact_segment,
            artifact_client=artifact_client,
        )
        if durable is not None and durable_sha is not None:
            primary_path = getattr(verification_result, "artifact_path", None)
            durable_artifacts.append({
                "artifact_index": 0,
                "artifact_kind": "CONNECTION",
                "role": "CONNECTION",
                "connection_id": state.connection_id,
                "durable_path": durable,
                "sha256": durable_sha,
                "page_count": getattr(verification_result, "page_count", None),
                "filename": (Path(str(primary_path)).name
                             if primary_path is not None else None),
            })
        # Components are only stored alongside a stored PRIMARY: a failed primary is
        # not a durable connection, and uploading its parts would leave a partial set
        # that history could never assemble.
        if durable is not None:
            part_refs, part_failures = _deliver_single_part_artifacts(
                verification=verification_result,
                record=record,
                project_id=project_id,
                user_id=storage_owner_id,
                connection_id=state.connection_id,
                artifact_segment=artifact_segment,
                artifact_client=artifact_client,
            )
            durable_artifacts.extend(part_refs)
            failures.extend(part_failures)

    # ---- J22 PERSISTENCE: the correctness barrier, re-read immediately before the write.
    # The re-read is the strongest ownership question this route CAN ask. It cannot ask
    # "is this request still the claim holder?" — see the module docstring — so it asks
    # the one that decides the record instead: is the project still at the revision this
    # request resumed from? If it is not, this request's view of the project is stale and
    # its resolution must not be applied.
    #
    # `latest_recorded_revision` answers None when the project has recorded nothing, and
    # that is revision 0 — the head a first resolution resumes at. Comparing the None
    # itself against 0 would refuse every project's first revision, so the absence is
    # normalized to the 0 it means before it is compared.
    store = _review_store()
    if (
        store.latest_recorded_revision(
            project_id, review_instance_id=review_instance_id, client=review_client
        )
        or 0
    ) != resumed.head_revision:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_CONCURRENT_REVISION,
            f"the project's persisted review chain moved while this request was working; "
            f"it was at revision {resumed.head_revision} when this request resumed and is "
            "no longer. Nothing was recorded, and a resolution is never applied twice",
            durable_artifact_path=durable,
        )
    # The pointer at the START of this request is the PRIOR connection's last successful
    # write (if any). Read it BEFORE this request overwrites it and BEFORE the revision is
    # committed, so the observation can be recorded atomically with that revision. It is
    # an observation of a last-write slot, never a per-connection write receipt.
    prior_pointer: str | None = None
    if scope_package_ids is not None:
        try:
            prior_pointer = read_fabrication_pointer(
                project_id=project_id, client=pointer_client)
        except Exception:  # noqa: BLE001 — an unreadable pointer is UNKNOWN, not success
            prior_pointer = None

    # A prior connection is attested only by the observation that the column still held
    # its recorded durable path. Match at most one; two would be an attribution conflict
    # and is never resolved by choosing one.
    pointer_observations: dict[str, dict[str, Any]] = {}
    if scope_package_ids is not None and prior_pointer is not None:
        matched = []
        for connection, prior_record in zip(
                resolved.connections, resolved.connection_records):
            if connection.package_id == package_id:
                continue
            stage = getattr(prior_record, "recorded_stage_evidence", None)
            if not isinstance(stage, Mapping):
                continue
            observation = _pointer_observation(
                stage, state=connection, project_id=project_id,
                review_instance_id=review_instance_id,
                observed_at_revision=resolved.revision,
                prior_pointer=prior_pointer)
            if observation is not None:
                matched.append((connection.package_id, observation))
        if len(matched) == 1:
            pointer_observations = dict(matched)

    # M8D/M8E — consume the RECORDED placement answer, not the request object. Composition
    # runs BEFORE the revision is recorded so the verified artifact's durable identity is
    # written atomically with that revision. A placement failure blocks the PACKAGE; it
    # never prevents the human answer itself from being recorded.
    placement_composition: PlacementComposition | None = None
    try:
        placement_composition = _compose_recorded_placements(
            resolved, index=index, project_id=project_id, package_id=package_id,
            user_id=storage_owner_id, review_client=review_client,
            working_root=working_root, review_instance_id=review_instance_id,
            member_rows=getattr(workflow, "_member_rows", None),
            section_matcher=section_matcher, artifact_client=artifact_client,
            repository=repository)
    except Exception as unavailable:  # noqa: BLE001 — a stated blocker, never a 500
        _log().warning("placement composition raised unexpectedly; the package will be "
                       "blocked rather than falsely complete", exc_info=True)
        placement_composition = PlacementComposition(
            projection=ComponentPlacementProjection(
                applied=(),
                problems=(f"PLACEMENT_COMPOSITION_FAILED:{unavailable}",),
                project_id=project_id))

    placement_view = (
        _placement_package_view(placement_composition)
        if placement_composition is not None else None)
    placement_artifact_entry: dict[str, Any] | None = None
    if placement_composition is not None \
            and placement_composition.projection.artifact_sha256 is not None \
            and placement_composition.durable_path is not None:
        placement_artifact_entry = {
            "artifact_kind": "REVIEWED_PLACEMENT",
            "review_package_id": package_id,
            "assembly_id": placement_composition.projection.assembly_id,
            "drawing_number": placement_composition.drawing_number,
            "filename": placement_composition.artifact_filename,
            "durable_path": placement_composition.durable_path,
            "durable_segment": placement_composition.durable_segment,
            "sha256": placement_composition.artifact_sha256,
            "verification_status": VERIFICATION_STATUS_VERIFIED,
            "review_revision": placement_composition.projection.review_revision,
            "source_document_sha256": placement_composition.source_document_sha256,
            "source_citation": placement_composition.source_citation,
            "answer": copy.deepcopy(dict(placement_composition.review_answer or {})),
            "reviewer": placement_composition.reviewer,
            "decision_id": placement_composition.decision_id,
            "review_evidence": placement_composition.review_evidence,
        }
    elif placement_composition is None or (
            placement_composition.artifact_bytes is None
            and any(
                "PLACEMENT_ASSEMBLY_UNAVAILABLE" in problem
                or "PLACEMENT_LOCAL_GEOMETRY_UNAVAILABLE" in problem
                for problem in placement_composition.projection.problems)):
        # A replayed connection has no live pipeline. Reuse the DURABLE bytes recorded
        # when the placement was first verified; never regenerate a different PDF.
        recorded_entry = _recorded_placement_entry(
            resolved, index=index, package_id=package_id)
        if recorded_entry is not None:
            recorded_view = _recorded_placement_view(
                resolved, index=index, project_id=project_id, package_id=package_id,
                user_id=storage_owner_id, working_root=working_root,
                artifact_client=artifact_client, entry=recorded_entry)
            if recorded_view is not None:
                placement_view = recorded_view
                placement_artifact_entry = dict(recorded_entry)
                placement_composition = None  # the recorded artifact is the authority

    # M8F — the addressed connection's own review, in the same shape the scope collector
    # uses. It is accepted only when the projection is complete AND a verified artifact
    # was stored; otherwise it names why the package must block.
    addressed_placement_review: dict[str, Any] | None = None
    if placement_composition is not None:
        from app.cad_engine.component_placements import (
            PLACEMENT_STATE_ANSWERED_ACCEPTED,
            PLACEMENT_STATE_ANSWERED_REFUSED,
            PLACEMENT_STATE_ANSWERED_UNRESOLVED,
        )

        projection = placement_composition.projection
        if projection.complete and projection.artifact_sha256 is not None:
            state_name = PLACEMENT_STATE_ANSWERED_ACCEPTED
        elif any("PLACEMENT_UNRESOLVED" in problem for problem in projection.problems):
            state_name = PLACEMENT_STATE_ANSWERED_UNRESOLVED
        else:
            state_name = PLACEMENT_STATE_ANSWERED_REFUSED
        rows = ()
        if projection.complete:
            from app.cad_engine.component_placements import placement_manifest_rows

            rows = placement_manifest_rows(projection.applied)
        addressed_placement_review = {
            "review_package_id": package_id,
            "connection_id": getattr(state, "connection_id", None),
            "assembly_id": projection.assembly_id,
            "state": state_name,
            "rows": rows,
            "artifact": (
                {
                    "drawing_number": placement_composition.drawing_number,
                    "filename": f"{placement_composition.drawing_number}.pdf",
                    "artifact_sha256": projection.artifact_sha256,
                    "verification_status": VERIFICATION_STATUS_VERIFIED,
                    "review_revision": projection.review_revision,
                    "assembly_id": projection.assembly_id,
                    "source_document_sha256": (
                        placement_composition.source_document_sha256),
                    "source_citation": placement_composition.source_citation,
                }
                if projection.artifact_sha256 is not None else None),
            "view": placement_view,
            "problems": tuple(projection.problems),
        }
    elif placement_view is not None and placement_artifact_entry is not None:
        addressed_placement_review = {
            "review_package_id": package_id,
            "connection_id": getattr(state, "connection_id", None),
            "assembly_id": placement_artifact_entry.get("assembly_id"),
            "state": "ANSWERED_ACCEPTED",
            "rows": tuple(getattr(placement_view, "placement_rows", ()) or ()),
            "artifact": dict(getattr(placement_view, "placement_artifact", {}) or {}),
            "view": placement_view,
            "problems": (),
        }

    if placement_view is not None and addressed_placement_review is not None:
        # M8F — attribute the view to its own connection for package/manifest matching.
        placement_view.review_package_id = package_id
        placement_view.placement_state = addressed_placement_review["state"]

    placement_response: dict[str, Any] | None = None
    if placement_composition is not None:
        placement_response = {
            "assembly_id": placement_composition.projection.assembly_id,
            "frame_id": placement_composition.projection.frame_id,
            "complete": placement_composition.projection.complete,
            "problems": list(placement_composition.projection.problems),
            "applied_count": len(placement_composition.projection.applied),
            "artifact_filename": placement_composition.artifact_filename,
            "artifact_sha256": placement_composition.artifact_sha256,
            "drawing_number": placement_composition.drawing_number,
            "durable_path": placement_composition.durable_path,
            "verification_status": getattr(
                placement_composition.verification, "verification_status", None),
            "checks": [
                {"code": check.code, "status": check.status}
                for check in getattr(placement_composition.verification, "checks", ())
            ],
        }
    elif placement_artifact_entry is not None:
        placement_response = {
            "assembly_id": placement_artifact_entry.get("assembly_id"),
            "frame_id": None,
            "complete": True,
            "problems": [],
            "applied_count": None,
            "artifact_filename": placement_artifact_entry.get("filename"),
            "artifact_sha256": placement_artifact_entry.get("sha256"),
            "drawing_number": placement_artifact_entry.get("drawing_number"),
            "durable_path": placement_artifact_entry.get("durable_path"),
            "verification_status": placement_artifact_entry.get(
                "verification_status"),
            "checks": [],
        }

    record_kwargs = {
        "evidence_rows": store.project_evidence_rows(project_id, repository=repository),
        "evidence_run_ids": resumed.capture_run_ids,
        # The SAME instance the head above was read from and the chain above was replayed
        # from. A resolution writes into the chain it resumed, and into no other.
        "review_instance_id": review_instance_id,
        # M67H — the artifact address THIS request produced, recorded atomically with
        # the revision. `(None, None)` is stated explicitly for the connection this
        # request processed and for which it stored nothing, so it cannot silently
        # inherit an earlier revision's address. Every other connection carries its
        # prior address in `build_review_snapshot` because it was not re-produced.
        "durable_references": {package_id: (durable, durable_sha)},
        "client": review_client,
    }
    # The versioned production-stage record travels INSIDE the item's existing evidence
    # JSON, so it commits atomically with the revision and needs no schema change.
    stage_record = _stage_evidence_record(
        resolved, index, package_id, request,
        durable=durable, durable_sha=durable_sha,
        durable_artifacts=durable_artifacts,
        placement_artifact=placement_artifact_entry,
        review_instance_id=review_instance_id, document_id=document_id,
        document_identity=document_identity,
    )
    if stage_record is not None:
        record_kwargs["stage_evidence"] = {package_id: stage_record}
    if pointer_observations:
        record_kwargs["pointer_observations"] = pointer_observations
    if welded_evidence is not None:
        # ADDITIVE: non-welded calls remain exactly the call they were. The evidence is
        # written by the same revision RPC, in the same transaction.
        record_kwargs["welded_evidence"] = welded_evidence
    try:
        snapshot = store.record_project_review(binding, resolved, **record_kwargs)
    except WeldedReviewEvidenceRefused as refused:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_WELDED_EVIDENCE,
            f"the review revision and its welded evidence were refused together: "
            f"{refused.code}: {refused.detail}. Nothing was recorded.",
        ) from refused
    except SnapshotRefused as refusal:
        # Two of J22's refusals are CONFLICTS rather than faults: a revision gap is
        # another writer having recorded between this request's re-read and its write —
        # the precise race the re-read narrows and the write itself closes — and a
        # missing review layer is a project state, not a broken request. They are stated
        # as conflicts so a caller retries them rather than treating them as a fault.
        if refusal.code == SNAPSHOT_REFUSED_REVISION_GAP:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_CONCURRENT_REVISION,
                f"the project's review chain advanced between this request's re-read and "
                f"its write: {refusal.statement}. Nothing was recorded, and the durable "
                "artifact below — if one is named — was stored but is not pointed at",
                durable_artifact_path=durable,
            ) from refusal
        if refusal.code == SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS,
                f"the project has more than one review instance at this revision and "
                f"this request named none: {refusal.statement}. Nothing was recorded, "
                "and one instance's recorded artifact reference is never attributed "
                "to another",
                durable_artifact_path=durable,
            ) from refusal
        if refusal.code == SNAPSHOT_REFUSED_NO_REVIEW_LAYER:
            raise ResolutionRouteRefused(
                RESOLUTION_REFUSED_NO_REVIEW_LAYER,
                f"the project carries no review layer to record against: "
                f"{refusal.statement}",
                durable_artifact_path=durable,
            ) from refusal
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_NOT_PERSISTED,
            f"the review revision was refused by the persistence layer: "
            f"{refusal.statement}. The revision is the review's own truth and was not "
            "written; the project pointer is deliberately not updated, because it is "
            "downstream of the revision and must never describe a review that was not "
            "recorded",
            durable_artifact_path=durable,
        ) from refusal
    except Exception as failure:
        raise ResolutionRouteRefused(
            RESOLUTION_REFUSED_NOT_PERSISTED,
            f"the review revision could not be recorded: {failure}. The revision is the "
            "review's own truth and was not written; the project pointer is deliberately "
            "not updated, because it is downstream of the revision and must never "
            "describe a review that was not recorded",
            durable_artifact_path=durable,
        ) from failure

    # `prior_pointer` was read before this revision was committed, so the observation of
    # it is already sealed inside the revision's carried stage for the connection it
    # named. It is deliberately not read again here: a second read could only observe a
    # different moment and would be a second, weaker attestation.

    # ---- POINTER: AUTO with a DURABLE artifact, and only after the revision was recorded
    pointer_recorded = False
    if state.decision == AUTOMATION_DECISION_AUTO and durable is not None:
        try:
            record_fabrication_pointer(
                user_id=storage_owner_id,
                project_id=project_id,
                connection_id=artifact_segment,
                durable_path=durable,
                client=pointer_client,
            )
        except Exception:
            # The revision stands, the artifact stands, the pointer does not. That is a
            # partial outcome and is reported as one — the revision is never rewritten to
            # describe a pointer that failed, and no second revision is invented.
            failures.append(POINTER_WRITE_FAILED)
        else:
            pointer_recorded = True

    # M67G — the per-instance durable reference. The project pointer can hold only one
    # last-write value; this reference is the caller-visible, instance/revision/package
    # attribution of THIS request's stored object. It is not written to the project row.
    artifact_reference: dict[str, Any] | None = None
    if durable is not None and state.decision == AUTOMATION_DECISION_AUTO:
        artifact_reference = {
            "scope": "REVIEW_INSTANCE" if review_instance_id is not None else "PROJECT",
            "review_instance_id": review_instance_id,
            "review_revision": snapshot.review_revision,
            "review_package_id": package_id,
            "connection_id": state.connection_id,
            "durable_path": durable,
            # M67H — the SAME digest that was written to the item row, not a second
            # derivation from the verification manifest. The response can therefore
            # never state an identity the recorded revision does not carry.
            "sha256": durable_sha,
        }

    # ---- M67E PACKAGE COMPOSITION: AFTER the revision and the pointer, so a package
    # ---- failure can never rewrite either. The helper composes 7AQ/7AR and delivers the
    # ---- packaged drawings through the existing PDF bucket; it returns an explicit
    # ---- NOT_ATTEMPTED/BLOCKED/REFUSED/PARTIAL result instead of raising. The outer guard
    # ---- exists so even an unexpected composition defect is reported, never a 500.
    # Per-connection durable/pointer maps for the whole declared scope. The addressed
    # connection uses this request's live values; a prior connection uses the durable
    # identity recorded in its stage evidence and the pointer equality read above.
    connection_durable_paths: dict[str, str] = {}
    connection_pointer_recorded: dict[str, bool] = {}
    if durable is not None:
        connection_durable_paths[package_id] = durable
    connection_pointer_recorded[package_id] = pointer_recorded
    if scope_package_ids is not None:
        for connection, prior_record in zip(
                resolved.connections, resolved.connection_records):
            if connection.package_id == package_id:
                continue
            stage = getattr(prior_record, "recorded_stage_evidence", None)
            if not isinstance(stage, Mapping):
                continue
            stage_path = None
            for artifact in stage.get("durable_artifacts", ()) or ():
                if not isinstance(artifact, Mapping):
                    continue
                # Only the CONNECTION artifact is the connection's primary durable
                # identity; a component sheet must never take its place.
                if artifact.get("artifact_kind") != "CONNECTION" and \
                        artifact.get("artifact_index", artifact.get("index", 0)) != 0:
                    continue
                path = artifact.get("durable_path")
                if isinstance(path, str) and path:
                    connection_durable_paths[connection.package_id] = path
                    stage_path = path
                    break
            # A prior connection is attested by ITS OWN recorded observation, or by the
            # observation this revision just made before overwriting the column. It is
            # never inferred from "the column does not equal this path": inequality is
            # UNKNOWN, and the composition gate fails closed on it.
            connection_pointer_recorded[connection.package_id] = bool(
                (stage_path is not None and _recorded_pointer_attestation(
                    stage, state=connection, project_id=project_id,
                    review_instance_id=review_instance_id))
                or connection.package_id in pointer_observations)

    try:
        package_delivery = compose_production_package(
            resolved,
            project_id=project_id,
            user_id=storage_owner_id,
            package_id=package_id,
            review_instance_id=review_instance_id,
            working_root=working_root,
            artifact_client=artifact_client,
            connection_artifact_durable_path=durable,
            connection_artifact_segment=artifact_segment,
            pointer_recorded=pointer_recorded,
            engineering_limitations=request.engineering_limitations,
            scope_package_ids=scope_package_ids,
            source_material_list=request.source_material_list,
            source_issue=request.source_issue,
            general_notes=request.general_notes,
            project_name=request.project_name,
            connection_durable_paths=connection_durable_paths,
            connection_pointer_recorded=connection_pointer_recorded,
            placement_projection=(
                placement_composition.projection
                if placement_composition is not None else None),
            views=(),
            addressed_placement_review=addressed_placement_review,
            repository=repository,
        )
    except Exception:  # noqa: BLE001 — composition must not break a recorded review
        _log().warning("package composition raised unexpectedly; the review revision and "
                       "pointer are unaffected", exc_info=True)
        package_delivery = ProductionPackageDelivery(
            status=PACKAGE_STATUS_NOT_ATTEMPTED,
            delivery_status=PACKAGE_DELIVERY_NOT_ATTEMPTED,
            reason_code=PACKAGE_BUILD_FAILED,
            reason="",
            acceptance_status=None,
            manifest=None,
            failures=(PACKAGE_BUILD_FAILED,),
            limitations=tuple(dict.fromkeys(
                (PRODUCTION_PACKAGE_LIMITATION, *request.engineering_limitations))),
            provenance=package_provenance(
                request.engineering_limitations,
                source_issue=request.source_issue,
                source_material_list=request.source_material_list,
                general_notes=request.general_notes,
                project_name=request.project_name,
                server_document_sha256=getattr(
                    getattr(workflow, "collection", None),
                    "source_document_sha256", None),
            ),
        )

    return ProductionResolutionOutcome(
        project_id=project_id,
        review_revision=snapshot.review_revision,
        review_package_id=package_id,
        connection_id=state.connection_id,
        decision=state.decision,
        output_status=state.output_status,
        verification_status=state.verification_status,
        # Durable identities only. A local working path is never placed here, whether or
        # not an artifact was generated, because what a caller may act on is what was
        # STORED.
        generated_files=(durable,) if durable is not None else (),
        blocker_codes=tuple(state.blockers),
        warning_codes=tuple(state.warnings),
        durable_artifact_path=durable,
        pointer_recorded=pointer_recorded,
        claim_release=CLAIM_RELEASED,
        failures=tuple(failures),
        welded=welded.to_response() if welded is not None else None,
        package=package_delivery.to_response(),
        package_failures=package_delivery.failures,
        artifact_reference=artifact_reference,
        scope_package_ids=scope_package_ids or (),
        excluded_connections=excluded_connections,
        placement=placement_response,
    )


def resolve_production_connection(
    *,
    binding,
    package_id: str,
    request: ResolutionRequest,
    artifact_client: Any = None,
    review_client: Any = None,
    claim_client: Any = None,
    pointer_client: Any = None,
    section_matcher: Any = None,
    repository: Any = None,
    history: Sequence | None = None,
    working_dir: object = None,
    #: E2E-002G — the document this review is about, when the caller named one. It reaches
    #: the reconstruction unchanged and is `None` by default, so a caller that has never
    #: heard of it resolves exactly as it did before. The route has already established that
    #: the document belongs to this project; nothing here infers or re-checks one.
    document_id: str | None = None,
    #: STAGE 51K6 — the authoritative `project_documents` identity the route read for
    #: that document (page count, recorded hash, revision and linked drawings). When
    #: supplied, the resolution checks the decision's evidence against it and records
    #: its page count and hash beside the document id in the stage binding. None is
    #: the legitimate unscoped case; no identity is fabricated for it.
    document_identity: ReviewedDocumentIdentity | None = None,
) -> ProductionResolutionOutcome:
    """One authorized project's resolution of one connection, from claim to release.

    `binding` is a J19 `ProjectReviewBinding` — the caller's proof that an identity was
    established and that project was authorized FOR IT. Taking the binding rather than a
    project id is the authorization boundary expressed as a type: there is no argument
    here that could resolve a connection of someone else's project.

    The working directory is validated FIRST, before the claim: a request that could
    never store an artifact must not take a claim from a reviewer who could, and must
    not consume a revision. The claim is then acquired AFTER authentication and
    authorization (both performed by the caller, in `app.main`), and released on every
    path out of this function.

    Raises
    ------
    ArtifactRefused
        The working directory is unset, blank, relative, absent, not a directory or not
        writable — before the claim and before any resolution; or J45 refused the
        artifact itself.
    ClaimRefused
        Another reviewer holds the project's live claim. Nothing was read or changed.
    ResumptionRefused
        The persisted chain cannot be replayed, or the caller's `expected_revision` is
        stale, ahead or malformed.
    ResolutionTaskRefused
        A named task is not the target connection's, or is named twice, or the target
        package is not a connection of this project. Raised BEFORE any answer is applied.
    ResolutionRouteRefused
        The project is unknown to the reconstruction, its history disagrees with the
        replay, it carries no review layer, its revision moved during the request, or its
        revision could not be recorded.
    app.cad_engine.project_workflow.ProjectWorkflowError
        7AJ's own refusals — an unknown package, an already-processed connection, a
        stale workflow or a disagreeing stage result.
    ValueError
        The existing exception-resolution contract refused an answer against its task.
        Raised before anything is generated.
    """
    project_id = binding.project_id
    matcher = section_matcher if section_matcher is not None else section_matcher_for_review()

    # BEFORE the claim and BEFORE any resolution. Creates nothing.
    working_root = require_artifact_working_directory(working_dir)

    # ---- WHICH REVIEW INSTANCE (Stage 7W), and it is resolved BEFORE the claim so that the
    # ---- claim taken and the chain written into are the same picture's. Resolving it after
    # ---- the claim would let this request hold one instance's claim while writing another
    # ---- instance's revision — a claim that protects nothing it was taken for. It refuses
    # ---- rather than choosing wherever the project's registry does not state the picture,
    # ---- and it never creates an instance.
    resolution_scope = instance_for_resolution(
        project_id, document_id=document_id, review_client=review_client
    )
    review_instance_id = resolution_scope.review_instance_id

    # The lease is J44's own default, not repeated here: a second copy of "15 minutes"
    # would be a second answer to how long a claim lives.
    claim = acquire_project_review_claim(
        project_id,
        binding.identity.user_id,
        review_instance_id=review_instance_id,
        client=claim_client,
    )

    failure: BaseException | None = None
    release: dict[str, str] = {}
    try:
        outcome = _resolve(
            binding=binding,
            package_id=package_id,
            request=request,
            working_root=working_root,
            artifact_client=artifact_client,
            review_client=review_client,
            pointer_client=pointer_client,
            section_matcher=matcher,
            repository=repository,
            history=history,
            document_id=document_id,
            document_identity=document_identity,
            review_instance_id=review_instance_id,
        )
    except BaseException as raised:
        failure = raised
        raise
    finally:
        try:
            release["code"] = _release_claim(
                project_id,
                claim.claim_token,
                claim_client,
                # The SAME instance the claim was acquired for. A release against another key
                # would not free the claim this request took.
                review_instance_id=review_instance_id,
            )
        except Exception:
            # An UNEXPECTED release failure — not one of J44's own refusals, which
            # `_release_claim` already turns into a recorded code. When the request has
            # already failed for a stated reason, that reason is what the caller is owed,
            # and replacing it with a release error would hide the actual failure behind
            # its own cleanup. Nothing here reports the release as successful: the caller
            # gets the original exception, and an un-released claim is freed by J44's own
            # lease expiry.
            if failure is None:
                raise

    return dataclasses.replace(outcome, claim_release=release["code"])


__all__ = [
    "ARTIFACT_NOT_VERIFIED",
    "ARTIFACT_READ_FAILED",
    "ARTIFACT_UPLOAD_FAILED",
    "ARTIFACT_HASH_MISSING",
    "ARTIFACT_HASH_MISMATCH",
    "AUTOMATION_DECISION_AUTO",
    "CLAIM_RELEASED",
    "FABRICATOR_ACCEPTANCE_NOT_RUN",
    "INPUT_REFUSALS",
    "INPUT_REFUSED_CONNECTION_IDENTITY",
    "INPUT_REFUSED_ENGINEERING_LIMITATIONS",
    "INPUT_REFUSED_SINGLE_PART_MEMBER_MARKS",
    "OUTCOME_FAILURES",
    "POINTER_WRITE_FAILED",
    "PACKAGE_ARTIFACT_MISSING",
    "PACKAGE_ARTIFACT_READ_FAILED",
    "PACKAGE_ARTIFACT_SHA256_MISMATCH",
    "PACKAGE_ARTIFACT_UNREADABLE",
    "PACKAGE_UPLOAD_STORAGE_ERROR",
    "PACKAGE_BUILD_BLOCKED",
    "PACKAGE_BUILD_FAILED",
    "PACKAGE_BUILD_REFUSED",
    "PACKAGE_DELIVERY_COMPLETE",
    "PACKAGE_DELIVERY_FAILED",
    "PACKAGE_DELIVERY_NOT_ATTEMPTED",
    "PACKAGE_DELIVERY_PARTIAL",
    "PACKAGE_DELIVERY_STATUSES",
    "PACKAGE_FAILURES",
    "PACKAGE_NOT_ATTEMPTED_ACCEPTANCE",
    "PACKAGE_NOT_ATTEMPTED_DECISION",
    "PACKAGE_NOT_ATTEMPTED_INCONSISTENT_STATE",
    "PACKAGE_NOT_ATTEMPTED_MULTI_CONNECTION",
    "PACKAGE_NOT_ATTEMPTED_NOT_DURABLE_ARTIFACT",
    "PACKAGE_NOT_ATTEMPTED_NOT_GENERATED",
    "PACKAGE_NOT_ATTEMPTED_NOT_POINTERED",
    "PACKAGE_NOT_ATTEMPTED_NOT_VERIFIED",
    "PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT",
    "PACKAGE_NO_ARTIFACTS",
    "PACKAGE_POINTER_ATTESTATION_MISSING",
    "PACKAGE_UPLOAD_COLLISION",
    "SOURCE_EVIDENCE_NOT_ASSERTED",
    "SOURCE_EVIDENCE_NOT_SUPPLIED",
    "SOURCE_EVIDENCE_SUPPLIED",
    "package_provenance",
    "PACKAGE_STATUSES",
    "PACKAGE_STATUS_BLOCKED",
    "PACKAGE_STATUS_NOT_ATTEMPTED",
    "PACKAGE_STATUS_READY",
    "PACKAGE_STATUS_REFUSED",
    "PACKAGE_UPLOAD_FAILED",
    "PACKAGE_UPLOAD_REFUSED",
    "PRODUCTION_PACKAGE_LIMITATION",
    "PackageArtifactDelivery",
    "ProductionPackageDelivery",
    "compose_production_package",
    "REQUEST_FIELDS",
    "REQUIRED_RESOLUTION_FIELDS",
    "RESOLUTION_FIELDS",
    "RESOLUTION_REFUSALS",
    "RESOLUTION_REFUSED_CONCURRENT_REVISION",
    "RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS",
    "RESOLUTION_REFUSED_NOT_PERSISTED",
    "RESOLUTION_REFUSED_NO_REVIEW_LAYER",
    "RESOLUTION_REFUSED_NO_SUCH_CONNECTION",
    "RESOLUTION_REFUSED_PROJECT_UNKNOWN",
    "ROUTE_PATH",
    "SERVER_OWNED_FIELDS",
    "WORKING_DIRECTORY_REFUSALS",
    "ProductionResolutionOutcome",
    "ResolutionInputRefused",
    "ResolutionRouteRefused",
    "ResolutionRequest",
    "ResolutionTaskRefused",
    "ResumptionRefused",
    "RESOLUTION_REFUSED_LOCATION_FRAME",
    "RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME",
    "RESOLUTION_REFUSED_BOLT_CALLOUT",
    "RESOLUTION_REFUSED_COMPONENT_PLACEMENT",
    "RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME",
    "RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP",
    "parse_resolution_request",
    "require_artifact_working_directory",
    "resolution_from_payload",
    "resolve_production_connection",
]
