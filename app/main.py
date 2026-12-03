"""
SteelSpec API — the bridge between the frontend, Supabase, and the
DXF/IFC/PDF parsing engines.

Endpoints:
  POST /extract/{project_id}            — triggers extraction on an uploaded file
  POST /continue-extraction/{project_id} — reads the NEXT window of a PDF
                                          drawing set larger than the page cap
  POST /retry-extraction/{project_id}?page=N
                                        — reads ONE page of a PDF drawing set
                                          again, the one the record names as
                                          having failed to parse
  POST /generate-report/{project_id}    — (re)generates the PDF report on demand
  GET  /health                          — simple healthcheck
  GET  /production/review/{project_id}  — the authenticated production review
                                          surface: one project's page-level
                                          exceptions, read from its persisted
                                          record (Milestone J19)
  POST /production/review/{project_id}/pages/{page_number}/retry
                                        — requests the existing J17 retry for
                                          exactly that page of that project
  POST /production/review/{project_id}/connections/{package_id}/resolve
                                        — records ONE human review of one
                                          connection and delivers what it earns:
                                          a generation, a verified drawing stored
                                          durably and a project pointed at it, for
                                          an AUTO outcome; a recorded revision for
                                          every outcome (Milestone J47)
  POST /production/review/{project_id}/open
                                        — opens the project's review by recording
                                          its reconstructed revision-0 baseline.
                                          Generates nothing, stores nothing and
                                          resolves nothing (Milestone J50)
  POST /production/review/{project_id}/document-role
                                        — records the role a human ASSERTS for one
                                          of the project's own source documents.
                                          Infers no role, selects no source and
                                          changes no evidence (Milestone J64)
  /review/...                           — mounted 7AN review UI (internal review
                                          surface; not production-secure)

AUTHENTICATION (Milestone J19)
------------------------------
Every route that reads or mutates a project requires the caller's Supabase Auth
access token, in `Authorization: Bearer <token>`. That is the identity system this
application ALREADY has (the frontend authenticates against it, `projects.user_id`
is a foreign key onto `profiles`, which is the auth user id), so no second
authentication system was created and no credential is invented, configured or
held here. The token is verified against the project's own PUBLIC JWKS — see
`app/production_review/identity.py` — so the only credential involved is a public
key; the JWT signing secret is never read.

A request that presents no verifiable token is refused before it reads anything
(401). Under the approved M1.1 workspace model (M1.1.1), ANY authenticated
SteelSpec workspace user may reach EVERY existing project: project assignments,
invitations and individual ownership are not access barriers inside the
workspace. The project row is still loaded by id and an unknown project is a 404,
because the server talks to PostgreSQL with the service-role key (which bypasses
RLS) and the existence check therefore has to hold here. The caller's own subject
is still what every write records as the reviewer; it is never taken from a
request, and it is never used to decide whether the project may be read.
"""

from app.cad_engine.review_instance_coexistence import (
    DECISION_KINDS,
    CoexistenceRefused,
)
from app.engineering_data.review_instance_coexistence_repository import (
    COEXISTENCE_REFUSED_STORE_UNAVAILABLE as COEXISTENCE_STORE_UNAVAILABLE,
)
from app.production_review_coexistence import (
    record_reviewer_coexistence_decision,
)

import datetime
import logging
import datetime
import os
import tempfile
from fastapi import (
    BackgroundTasks,
    Body,
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response

from app.config import ALLOWED_ORIGINS, REVIEW_UI_ENABLED, SUPABASE_URL
from app.workspace_access import (
    AccessCheckUnavailable,
    RESOLVE_ROLES,
    SIGNOFF_ROLES,
    SignoffLogUnavailable,
    read_workspace_access,
    record_signoff,
    signoff_permitted,
    workspace_access_enabled,
)
from app.storage_download import download_from_uploads
from app.supabase_client import supabase
from app.drawing_reading.dxf_parser import parse_dxf_and_save
from app.pipeline import (
    continue_pdf_extraction,
    parse_pdf_and_save,
    plan_continuation,
    plan_first_window,
    plan_retry,
    retry_pdf_page,
)
from app.validation.page_windows import CONTINUATION_SOURCE_MISMATCH, ContinuationRefused
from app.validation.parse_failures import RetryRefused
from app.production_extraction_source import (
    ExtractionInputRefused,
    parse_extraction_source_request,
    resolve_extraction_source,
)
from app.report.pdf_generator import generate_report_pdf
from app.export.storage_export import upload_and_record
from app.production_annotation_evidence import (
    build_annotation_evidence_review,
    render_annotation_evidence_review,
)
from app.production_reviewer_evidence import (
    build_reviewer_evidence,
    render_reviewer_evidence,
)
# STAGE 7L-U — the assembly MEMBERSHIP decision service. Its refusals are this route's own
# vocabulary, translated to a status by `_status_for_membership_refusal` rather than by string.
from app import production_assembly_memberships as membership
# STAGE 7L-V — the MARK IDENTITY decision service. 7L-T built its recorder and withheld the route;
# without one, A006's `054X`/`054x` collision could be decided by no one.
from app import production_mark_identities as mark_identities
from app.production_member_identities import (
    MemberIdentityRefused,
    MemberSectionDecisionRequest,
    MemberSectionDecisionResponse,
    RefusalResponse,
    record_member_identity,
)
from app.production_member_positions import (
    MemberPositionRouteRefused,
    record_member_position,
)
from app.production_coordinate_frames import (
    FrameRouteRefused,
    current_frame_wire,
    declare_project_frame,
    invalidate_project_frame,
)
from app.production_plate_joints import (
    PlateJointRouteRefused,
    record_plate_joint,
)
from app.production_plate_holes import (
    PlateHoleDatumRouteRefused,
    record_plate_hole_datum,
)
from app.production_plate_hole_source import (
    PlateHoleSourceRouteRefused,
    record_source_observation,
)
from app.production_connection_review import (
    ReviewInstanceRefused,
    build_workflow_review,
    render_workflow_review,
    review_document_identity,
    review_documents,
    review_instance_for_read,
)
from app.production_review_wire import workflow_wire
from app.production_review.source_inventory import (
    SOURCE_INVENTORY_CAPTURE_UNREADABLE,
    SOURCE_INVENTORY_STORE_UNAVAILABLE,
    SourceInventoryRefused,
    build_source_inventory,
)
from app.production_clarifications import build_clarifications_dashboard
from app import engineer_links
from app.production_clarification_workflow.domain import ClarificationWorkflowRefused
from app.production_clarification_workflow.repository import SupabaseClarificationRepository
from app.production_clarification_workflow.service import build_internal_service
from app.visual_clarification.domain import ROLE_ENGINEER, ROLE_FABRICATOR
from app.production_review.evidence_task_pack import build_evidence_task_pack
from app.production_review.evidence_viewer import (
    CROP_QUERY_FIELDS,
    EVIDENCE_FIELD_CITATION,
    EVIDENCE_SOURCE_TEXT,
    EvidenceViewerRefused,
    resolve_evidence_view,
)
from app.production_review.evidence_strip import resolve_evidence_strip
from app.production_document_ingest import (
    INGEST_REFUSED_PROJECT_OWNER_UNKNOWN,
    ingest_documents,
)
from app.production_assembly_schedule import (
    AssemblyEvidenceUnavailable,
    ScheduleScopeRefused,
    SOURCE_SCOPE_CONTENT_UNPROVEN,
    SOURCE_SCOPE_DOCUMENT_NOT_RECORDED,
    SOURCE_SCOPE_DOCUMENT_REQUIRED,
    SOURCE_SCOPE_DRAWING_NUMBER_AMBIGUOUS,
    SOURCE_SCOPE_DRAWING_NUMBER_UNSTATED,
    SOURCE_SCOPE_LINEAGE_AMBIGUOUS,
    SOURCE_SCOPE_LINEAGE_FOREIGN,
    SOURCE_SCOPE_LINEAGE_INCONSISTENT,
    SOURCE_SCOPE_PAGE_COUNT_UNPROVEN,
    SOURCE_SCOPE_PAGE_INVALID,
    SOURCE_SCOPE_PAGE_NOT_READABLE,
    SOURCE_SCOPE_PAGE_NOT_RECORDED,
    SOURCE_SCOPE_PAGE_OUT_OF_RANGE,
    SOURCE_SCOPE_PAGES_REQUIRED,
    SOURCE_SCOPE_REVISION_AMBIGUOUS,
    SOURCE_SCOPE_REVISION_CONFLICT,
    SOURCE_SCOPE_REVISION_UNSTATED,
    SOURCE_SCOPE_STALE,
    page_identities_for_document,
)
from app.production_shop_drawing_package import (
    COMPONENT_DRAWING_MARK_NOT_STATED,
    COMPONENT_DRAWING_PAGE_REFUSED,
    COMPONENT_DRAWING_QUANTITY_CONFLICT,
    COMPONENT_DRAWING_ROW_MISMATCH,
    COMPONENT_DRAWING_SCOPE_FIELD_REFUSED,
    COMPONENT_DRAWING_SCOPE_REQUIRED,
    COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH,
    COMPONENT_DRAWING_VERIFICATION_FAILED,
    ComponentDrawingBundleRefused,
    PILOT_DATE,
    SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED,
    SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED,
    SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH,
    SHOP_DRAWING_PACKAGE_SOURCE_IDENTITY_VERIFICATION_FAILED,
    ShopDrawingPackageRefused,
    build_component_drawing_bundle,
    build_shop_drawing_package,
)
from app.production_source_byte_identity import (
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
    SOURCE_DOCUMENT_IDENTITY_UNBOUND,
    SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
    SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
    SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
    SOURCE_DOCUMENT_PAGES_UNPROVEN,
    SOURCE_DOCUMENT_STORAGE_PATH_ABSENT,
)
# M53 — the read-only welded-evidence composition. It lives beside main rather than inside
# it so this module keeps taking no CAD-engine vocabulary (the J25/E2E boundary); the route
# below only READS and the writer/fabrication pointer are never imported or called.
from app.production_welded_evidence import (
    read_welded_review_evidence,
    read_welded_review_evidence_artifact,
)
from app.cad_engine.source_issue_decisions import AUTHORITY_BASIS_WORKSPACE_APPROVER
from app.production_source_issue_decisions import (
    SourceIssueDecisionRefused,
    record_source_issue_decision,
)
from app.production_review.authorization import authorize_project
from app.production_review.binding import bind_project_review, bound_page_retry, render_bound_review
from app.production_review.identity import (
    IdentityRefused,
    JwksTokenVerifier,
    reviewer_from_authorization,
    supabase_issuer,
    supabase_jwks_url,
)
from app.production_review.project_read import read_project_record
from app.cad_engine.project_workflow import (
    ConnectionAlreadyProcessedError,
    CrossProjectResolutionError,
    StaleProjectWorkflowError,
    UnknownProjectPackageError,
    WorkflowStageFailureError,
)
from app.production_fabrication_artifact import ArtifactRefused
from app.production_fabrication_artifact_access import (
    FABRICATION_ARTIFACT_AMBIGUOUS,
    FABRICATION_ARTIFACT_CONNECTION_MISMATCH,
    FABRICATION_ARTIFACT_IDENTITY_REFUSED,
    FABRICATION_ARTIFACT_INPUT_REFUSED,
    FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
    FABRICATION_ARTIFACT_NOT_FOUND,
    FABRICATION_ARTIFACT_NOT_GENERATED,
    FABRICATION_ARTIFACT_NOT_VERIFIED,
    FABRICATION_ARTIFACT_OBJECT_MISSING,
    FABRICATION_ARTIFACT_PATH_REFUSED,
    FABRICATION_ARTIFACT_SIGN_FAILED,
    FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
    FabricationArtifactRefused,
    resolve_and_sign,
)
from app.production_review.project_review_claim import ClaimRefused
from app.production_review.project_workflow_resumption import (
    ResolutionTaskRefused,
    ResumptionRefused,
)
from app.production_review_resolution import (
    RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE,
    RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME,
    RESOLUTION_REFUSED_BOLT_CALLOUT,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME,
    RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP,
    RESOLUTION_REFUSED_CONCURRENT_REVISION,
    RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS,
    RESOLUTION_REFUSED_LOCATION_FRAME,
    RESOLUTION_REFUSED_NO_REVIEW_LAYER,
    RESOLUTION_REFUSED_NO_SUCH_CONNECTION,
    RESOLUTION_REFUSED_PACKAGE_SCOPE,
    RESOLUTION_REFUSED_PROJECT_UNKNOWN,
    RESOLUTION_REFUSED_SOURCE_EVIDENCE,
    ResolutionInputRefused,
    ResolutionRouteRefused,
    parse_resolution_request,
    resolve_production_connection,
)
from app.production_review_opening import (
    OPENING_REFUSED_PROJECT_UNKNOWN,
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    OpeningInputRefused,
    OpeningRefused,
    ReviewInstanceRefused,
    open_project_review,
    parse_opening_request,
)
from app.production_document_lineage import (
    DocumentLineageInputRefused,
    DocumentLineageRefused,
    parse_lineage_selection_request,
    select_document_lineage,
)
from app.production_document_role import (
    DocumentRoleInputRefused,
    DocumentRoleRefused,
    assert_document_role,
    parse_document_role_request,
)
from app.review_ui.web import review_app

# Wave 3J Phase B — the persisted failure classification. `safe_failure_message` is the
# only value this module may put into `projects.error_message`; it returns one of a
# frozen set of SteelSpec-owned strings and can carry no exception text, response body
# or URL, whatever it is handed.
from app.validation.failure_classification import (
    ReportGenerationFailed,
    safe_failure_message,
)

# Wave 3H Phase A — the module logger for this process's operator diagnostics.
#
# Deliberately unconfigured. The standard library's own last-resort handling routes a
# record at WARNING or above to stderr when no handler is attached, and uvicorn's default
# logging configuration configures only its own `uvicorn*` loggers — it leaves the root
# logger alone and sets `disable_existing_loggers: False`. So a `logger.exception(...)`
# here reaches the process's stderr with no configuration, no dependency and no change to
# how the service is deployed. Railway captures deployment stderr and normalizes it to
# `level.error`; nothing in this application serves that stream over any route.
logger = logging.getLogger(__name__)

app = FastAPI(title="SteelSpec API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    # The package route names its download in this header. Without exposing it, a browser
    # cannot read the filename and falls back to a deterministic local name.
    expose_headers=["Content-Disposition"],
)


# ======================================================================================
# Unhandled application failures — the CORS error path (M1 CORS remediation).
#
# Starlette installs an `Exception` handler on ServerErrorMiddleware, which is OUTSIDE
# CORSMiddleware. The 500 it produces therefore never passes through the CORS middleware,
# so the browser reports a missing Access-Control-Allow-Origin instead of the 500. This
# handler is that 500's only CORS layer: it adds the header itself, for an EXACT
# ALLOWED_ORIGINS match only. It does not normalise origins, interpret a wildcard, or
# replace the existing CORSMiddleware for ordinary responses.
#
# The exception's own text, type and traceback stay on the operator stream. The client
# receives one fixed SteelSpec sentence: no exception detail, credential, token or path.
# ======================================================================================
@app.exception_handler(Exception)
async def unhandled_request_failure(request: Request, exc: Exception) -> JSONResponse:
    """Convert an unhandled exception to a generic JSON 500 with CORS when allowed."""
    logger.exception("SteelSpec API unhandled request failure")

    headers: dict[str, str] = {}
    origin = request.headers.get("origin")
    if origin and origin in ALLOWED_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"

    return JSONResponse(
        status_code=500,
        content={"detail": "The SteelSpec service could not complete this request."},
        headers=headers,
    )


# 7AO: mount the proven 7AN review UI under the real application as an
# internal review surface. The UI stays a pure consumer (7AJ -> 7AK -> 7AM
# -> pages) and its session layer is a deliberately temporary in-process
# slice with NO authentication — mounting it here does not make it
# production-secure public exposure.
#
# 7K-G: mounting it is now an EXPLICIT opt-in. The six routes below this mount carry no
# authentication and sit outside the J19 boundary every `/production/review/...` route
# passes through; they are inert only because nothing in the service ever binds a session
# to them, which is a property of what is currently called rather than of the routes. So
# the safe state is made the DEFAULT one — the mount exists only when a deployment sets
# `REVIEW_UI_ENABLED=true` (see `app/config.py`), and an unmounted path is a 404 that no
# other configuration can re-expose. `review_app` itself is still constructed and imported
# unconditionally: the UI's own module-level behaviour and the tests that drive it directly
# are unchanged, and only its reachability from this application is gated.
if REVIEW_UI_ENABLED:
    app.mount("/review", review_app)


# ======================================================================================
# The authentication and authorization boundary (Milestone J19).
#
# One dependency, applied to every route that touches a project. It answers exactly
# one question — who is calling — and it does so from the one credential this
# application's existing identity system issues: a Supabase Auth access token,
# verified against this project's own public keys. Nothing else in the request can
# establish an identity, and no route below reads a project before this has run.
# ======================================================================================
_identity_verifier = None


def identity_verifier() -> JwksTokenVerifier:
    """This project's token verifier, built once and reused.

    Lazy on purpose: constructing it fetches nothing, but rebuilding it per request
    would refetch the public key set per request. Tests replace this function, which
    is why nothing else holds a reference to the object it returns.
    """
    global _identity_verifier
    if _identity_verifier is None:
        _identity_verifier = JwksTokenVerifier(supabase_jwks_url(SUPABASE_URL))
    return _identity_verifier


def require_reviewer(authorization: str | None = Header(default=None)):
    """The authenticated reviewer behind this request, or a 401.

    The refusal names itself and carries the rule's own code and reason, and it is
    a STATUS, not a rendered page: "this caller was not identified" is not an
    engineering state of any project, so it is never presented as one.
    """
    try:
        return reviewer_from_authorization(
            authorization,
            verifier=identity_verifier(),
            issuer=supabase_issuer(SUPABASE_URL),
        )
    except IdentityRefused as refused:
        raise HTTPException(
            status_code=401,
            detail={"refusal": refused.code, "reason": refused.detail},
        )


def _decide_access(reviewer, project: dict):
    """(decision, workspace_access) for one loaded project row.

    With the workspace rule OFF (the default) this is exactly `authorize_project(reviewer,
    project)` and the second value is None. With it ON (`STEELSPEC_PROJECT_ACCESS=workspace`) the
    database is asked whether this person created the project or belongs to a workspace it is
    shared with; a failure to ask is a 503, never an allow.
    """
    if not workspace_access_enabled():
        return authorize_project(reviewer, project), None
    project_id = project.get("id") if isinstance(project, dict) else None
    user_id = getattr(reviewer, "user_id", None)
    if not (isinstance(project_id, str) and isinstance(user_id, str) and user_id.strip()):
        # No identity or no project to ask about: the rule itself refuses with its own code.
        return authorize_project(reviewer, project), None
    try:
        access = read_workspace_access(supabase, user_id, project_id)
    except AccessCheckUnavailable as unavailable:
        raise HTTPException(
            status_code=503,
            detail={"refusal": "ACCESS_CHECK_UNAVAILABLE", "reason": str(unavailable)},
        )
    if access is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return authorize_project(reviewer, project, workspace_access=access), access


def _project_access_decision(reviewer, project: dict):
    return _decide_access(reviewer, project)[0]


def _authorized_project(project_id: str, reviewer, *, signoff=None) -> dict:
    """The project row this authenticated workspace user may see, or a refusal.

    The rule is `app/production_review/authorization.py`'s, and this function adds
    nothing to it: it loads the row, asks the rule, and refuses with the rule's own
    code. Without the workspace rule (the default) any authenticated workspace member may
    reach any existing project, so the only project refusal is an unknown project (404).

    `signoff=(route, roles)` marks a route that records a person's decision. With the workspace
    rule ON, the person must be the project's creator or hold one of `roles` in the project's
    workspace (403 ROLE_REQUIRED), and the person, their roles and the route are written to
    `production_signoff_log` BEFORE the decision runs; if that cannot be written the decision
    does not run (503). With the rule OFF a sign-off route behaves exactly as before.
    """
    result = supabase.table("projects").select("*").eq("id", project_id).single().execute()
    project = result.data
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    decision, access = _decide_access(reviewer, project)
    if not decision.allowed:
        raise HTTPException(
            status_code=403,
            detail={"refusal": decision.code, "reason": decision.detail},
        )
    if signoff is not None and access is not None:
        route, roles = signoff
        if not signoff_permitted(access, roles):
            raise HTTPException(
                status_code=403,
                detail={
                    "refusal": "ROLE_REQUIRED",
                    "reason": "this step needs one of these roles in the project's workspace: "
                    + ", ".join(roles) + ".",
                },
            )
        try:
            record_signoff(supabase, project_id, reviewer.user_id, access, route)
        except SignoffLogUnavailable:
            raise HTTPException(
                status_code=503,
                detail={"refusal": "SIGNOFF_LOG_UNAVAILABLE",
                        "reason": "the sign-off could not be recorded, so it was not allowed to run."},
            )
    return project


def _source_authority_basis(reviewer, project: dict):
    """`WORKSPACE_APPROVER` only when the workspace rule is ON and the database says this person holds
    the approver role in the project's workspace (Chad, 2 Dec 2026); otherwise None, which leaves the
    source-issue governance gate closed. Never read from a request. A failed check is a 503."""
    if not workspace_access_enabled():
        return None
    project_id = project.get("id") if isinstance(project, dict) else None
    user_id = getattr(reviewer, "user_id", None)
    if not (isinstance(project_id, str) and isinstance(user_id, str) and user_id.strip()):
        return None
    try:
        access = read_workspace_access(supabase, user_id, project_id)
    except AccessCheckUnavailable as unavailable:
        raise HTTPException(
            status_code=503,
            detail={"refusal": "ACCESS_CHECK_UNAVAILABLE", "reason": str(unavailable)},
        )
    if access is not None and access.allowed is True and access.holds_any("approver"):
        return AUTHORITY_BASIS_WORKSPACE_APPROVER
    return None


def _signoff_gate(route: str, roles):
    """A route dependency for a step that records a person's decision.

    Runs before the route's body: with the workspace rule ON it requires the project's creator or
    one of `roles`, and writes who is signing off BEFORE the step runs (see `_authorized_project`).
    With the rule OFF it does nothing beyond what the route already does.
    """
    def gate(project_id: str, reviewer=Depends(require_reviewer)) -> None:
        if workspace_access_enabled():
            _authorized_project(project_id, reviewer, signoff=(route, roles))

    return gate


@app.get("/health")
def health():
    return {"status": "ok"}


def build_and_store_report(project_id: str, user_id: str):
    """Generate the project's report and store it. Returns its storage path.

    Wave 3J Phase B — the body is wrapped so that a report failure arrives at the
    caller as `ReportGenerationFailed` rather than as whatever raised it. Nothing
    about the LIFECYCLE changed: the same exceptions are caught, the same work is
    attempted in the same order, and a failure still propagates to exactly the
    handlers that caught it before — `run_extraction`'s broad handler still marks the
    project failed, and the retry and continuation paths still leave status alone.

    What changed is that the failure is now NAMEABLE at the boundary that persists it,
    which is what lets `projects.error_message` say "the report could not be generated"
    without reading the exception's text. The originating exception is preserved as the
    cause, so the Phase A traceback an operator reads is unchanged and complete.
    """
    try:
        pdf_bytes = generate_report_pdf(project_id)
        report_path = f"{user_id}/{project_id}/steel_schedule.pdf"
        upload_and_record(
            bucket="reports", path=report_path, content=pdf_bytes, content_type="application/pdf",
            table="projects", record_id=project_id, path_column="report_pdf_path",
        )
        return report_path
    except Exception as exc:
        # A fixed SteelSpec-owned sentence, interpolating nothing. `from exc` keeps the
        # detail on the operator channel; the raised object carries none of it.
        raise ReportGenerationFailed(
            "SteelSpec could not generate or store the project report."
        ) from exc


def _safe_source_format_label(source_format) -> str:
    """The source format as it may appear inside a persisted message.

    Wave 3J Phase B. This value is read from the project row and arrives here as
    whatever was stored — not exception text, but still a free-form value being
    interpolated into a column a reader sees. It is admitted only if it is a short
    ASCII alphanumeric token, and replaced by a fixed word otherwise, so that no
    stored value can reshape the sentence it appears in. A normal format ("STEP",
    "IFC") is passed through unchanged, so the existing message is unchanged for
    every project whose row holds a real format.
    """
    if (isinstance(source_format, str)
            and 0 < len(source_format) <= 16
            and source_format.isascii()
            and source_format.isalnum()):
        return source_format
    return "unrecognised"


def run_extraction(project_id: str, storage_path: str, source_format: str, user_id: str,
                   document_id: str | None = None):
    """
    Background task: download the file from Supabase Storage, run the
    appropriate parser, write results back to the DB, then generate
    the PDF report. Wrapped in try/except so a failure at any step
    marks the project as 'failed' with a message instead of leaving
    it stuck on 'processing' forever.
    """
    try:
        # Bounded read (Milestone J37C-8Q): a 120 s per-read deadline and a 900 s
        # total deadline in place of storage3's 20 s read default — see
        # app/storage_download.py for why the transfer, not the stall, was the
        # wrong thing to bound.
        file_bytes = download_from_uploads(storage_path, client=supabase)

        # Wave 3J Phase B — the stored format is normalized ONCE, before either of its
        # two uses: the temp-file suffix immediately below, and the persisted sentence at
        # the end of this function. It is the project row's value rather than exception
        # text, but it is still an external string, and it was previously reaching BOTH a
        # filesystem path (where a separator in it made `NamedTemporaryFile` raise) and a
        # sentence a reader sees. It is now admitted only as a short ASCII alphanumeric
        # token; anything else becomes a fixed word rather than being reproduced.
        format_label = _safe_source_format_label(source_format)

        suffix = f".{format_label.lower()}" if source_format else ".dxf"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        if source_format in ("DXF", "DWG"):
            # Note: DWG files need conversion to DXF first in production
            # (via the ODA File Converter) — not yet wired here.
            parse_dxf_and_save(tmp_path, project_id)
            build_and_store_report(project_id, user_id)
        elif source_format == "PDF":
            parse_pdf_and_save(
                tmp_path, project_id, user_id, storage_path, document_id=document_id)
            build_and_store_report(project_id, user_id)
        elif source_format == "IFC":
            # IFC parsing (via IfcOpenShell) — not yet implemented in
            # this service. Mark for manual follow-up rather than
            # silently doing nothing.
            supabase.table("projects").update({
                "status": "failed",
                "error_message": "IFC extraction isn't wired up yet — DXF, DWG, and PDF are supported.",
            }).eq("id", project_id).execute()
        else:
            # Wave 3J Phase B — the format is normalized before it is interpolated.
            # The message is still SteelSpec's own sentence naming a format the row
            # stated; nothing the row could hold can put anything else into it.
            supabase.table("projects").update({
                "status": "failed",
                "error_message": f"Unsupported source format: {format_label}",
            }).eq("id", project_id).execute()

        os.unlink(tmp_path)

    except Exception as e:
        # Wave 3H Phase A — the operator diagnostic destination for this boundary.
        #
        # Before this milestone the row written below was the ONLY record that a
        # background extraction had failed, and it is also the only record an ordinary
        # reader of the project can see. Those are two different audiences with two
        # different needs, and one column was serving both. This log separates them: the
        # traceback — the part an operator needs and no reader should have — goes to the
        # process stream, and the row is left exactly as it was.
        #
        # The message interpolates nothing. No exception text, no provider response body,
        # no request or response body, no URL and no credential appears in it; the
        # exception's own text travels only inside the traceback that `exc_info` attaches.
        #
        # Logged BEFORE the write, so that a project row which cannot be updated still
        # leaves a diagnostic behind.
        #
        # Wave 3J Phase B — the persisted value is now a SteelSpec-owned classification
        # rather than `str(e)[:500]`. That column is read by the project's own page and
        # by the dashboard, so before this milestone a provider response body, a
        # PostgREST envelope (whose `details` can carry real row values) or a storage URL
        # could be displayed to whoever opened the project. The classification says what
        # happened without carrying any of it; the exception's own text still reaches the
        # operator, in the traceback `exc_info` attaches to the record above.
        #
        # The status, the write ordering and the single project row written are all
        # unchanged: only the value changed.
        logger.exception("SteelSpec extraction task failed")
        supabase.table("projects").update({
            "status": "failed",
            "error_message": safe_failure_message(e),
        }).eq("id", project_id).execute()


def run_continuation(project_id: str, storage_path: str, source_format: str, user_id: str,
                     first_page: int | None = None, last_page: int | None = None,
                     document_id: str | None = None):
    """
    Background task: reads the NEXT window of a PDF drawing set whose earlier
    pages are already extracted (Milestone J16).

    Deliberately NOT wrapped in the "mark the project failed" handler above. A
    project mid-continuation has a truthful status derived from the evidence
    that is persisted against it (Milestone J13 derives it; nothing here writes
    it), and a refused or failed continuation has read nothing and written
    nothing — so it must leave that status alone rather than replace it with a
    failure that describes the ATTEMPT, not the project. A refusal raises with
    the reason it was refused; a caller that wants to know the outcome reads the
    persisted coverage record, which only advances when a window was read in
    full.
    """
    if source_format != "PDF":
        raise ContinuationRefused(
            CONTINUATION_SOURCE_MISMATCH,
            f"only a PDF drawing set is read in windows; this project's source format is "
            f"{source_format!r}",
        )

    file_bytes = download_from_uploads(storage_path, client=supabase)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    try:
        continue_pdf_extraction(
            tmp_path, project_id, user_id, storage_path,
            document_id=document_id,
            requested_first_page=first_page, requested_last_page=last_page,
        )
        build_and_store_report(project_id, user_id)
    finally:
        os.unlink(tmp_path)


def run_retry(project_id: str, storage_path: str, source_format: str, user_id: str, page_number: int,
              document_id: str | None = None):
    """
    Background task: reads ONE page of a PDF drawing set again — the page the
    committed record names as having failed to parse (Milestone J17).

    Deliberately NOT wrapped in the "mark the project failed" handler above, for
    the same reason as `run_continuation`: a project's status is derived from the
    evidence persisted against it (Milestone J13), and a refused retry has read
    nothing and written nothing, so it must leave that status alone rather than
    replace it with a failure that describes the ATTEMPT. A retry whose page still
    cannot be read writes no evidence either — it reports its outcome and leaves
    the page named as failed, exactly as retryable as it was.

    The report is regenerated only when the page was actually read: a retry that
    changed nothing would otherwise overwrite the project's existing report with
    an identical one.
    """
    if source_format != "PDF":
        raise RetryRefused(
            CONTINUATION_SOURCE_MISMATCH,
            f"only a PDF drawing set is read in pages; this project's source format is "
            f"{source_format!r}",
        )

    file_bytes = download_from_uploads(storage_path, client=supabase)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    try:
        result = retry_pdf_page(
            tmp_path, project_id, user_id, storage_path,
            page_number=page_number, document_id=document_id,
        )
        if result["resolved"]:
            build_and_store_report(project_id, user_id)
    finally:
        os.unlink(tmp_path)


def _extraction_source(project: dict, body, *, status_code: int = 409):
    """The source this extraction request reads, or the refusal that answers it.

    Milestone J63. One statement of the contract the three extraction routes share: the
    body may carry exactly the optional `document_id`, and the source is then resolved
    against the project's own persisted documents
    (`app/production_extraction_source.py`, which owns every rule and every refusal code
    here). No route decides any part of this for itself.

    A malformed body is 422 — the caller's own mistake, answered before any persisted state
    is read — and a source that cannot be resolved is `status_code`: a request that names a
    document this project does not have is a conflict with persisted state (409), and
    nothing has been downloaded, queued or written when this raises.
    """
    try:
        document_id = parse_extraction_source_request(body)
    except ExtractionInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    try:
        return resolve_extraction_source(
            project["id"], document_id=document_id, project=project,
        )
    except ContinuationRefused as refused:
        raise HTTPException(
            status_code=status_code,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )


@app.post("/extract/{project_id}")
def extract(project_id: str, background_tasks: BackgroundTasks,
            body: object = Body(default=None),
            reviewer=Depends(require_reviewer)):
    """Reads one source document of this project (Milestones J63, J63A).

    The source is the project's own uploaded file unless the caller ADDRESSES one of the
    project's `project_documents` rows by id, in which case that document's own storage
    path is read instead — the project-level column stops being the only possible source.
    Everything else about the run is unchanged, including the identity it records: J61's
    content rule decides which document the bytes that were read belong to, and a
    re-extraction of a document whose identity is proven resolves back to that same row
    rather than creating a second document.

    The body may carry exactly the optional `document_id` (422 otherwise, by name), the
    project is re-authorized from this request's own credential, and a document that is
    not one of this project's is refused (409) before anything is downloaded or queued.

    An ADDRESSED document is the source, and an OMITTED one reads the project-level
    column — but only on a project whose source is not ambiguous. This route starts a NEW
    reading, so on a project that holds more than one document an omitted address is not
    a default, it is a choice, and the choice is refused rather than made
    (`plan_first_window`, 409, J16's own `CONTINUATION_DRAWING_SET_UNRESOLVED`). A
    project's FIRST extraction is unaffected: with no document, or with one, the request
    is answered exactly as it was before J63 existed.
    """
    project = _authorized_project(project_id, reviewer)
    source = _extraction_source(project, body, status_code=409)
    try:
        source = plan_first_window(project_id, source)
    except ContinuationRefused as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    if not source.storage_path:
        raise HTTPException(status_code=400, detail="Project has no uploaded file")

    background_tasks.add_task(
        run_extraction,
        project_id,
        source.storage_path,
        project.get("source_format"),
        project["user_id"],
        document_id=source.document_id,
    )
    return {"status": "extraction_started", "project_id": project_id}


@app.post("/continue-extraction/{project_id}")
def continue_extraction(project_id: str, background_tasks: BackgroundTasks,
                        first_page: int | None = None, last_page: int | None = None,
                        body: object = Body(default=None),
                        reviewer=Depends(require_reviewer)):
    """
    Reads the next unread window of this project's PDF drawing set.

    Everything that can be decided from persisted state is decided HERE, while
    the caller is still listening: a project with no window left to read, a
    window that is not the next one, an ambiguous drawing set, a different
    source file or a record that disagrees with itself is answered with the
    reason (409) and queues nothing. Only a genuinely continuable project is
    handed to the background task, which re-decides the same way before it reads
    anything — so a duplicate request cannot read a page twice even if two land
    at once.

    The body may carry exactly the optional `document_id` (Milestone J63), which
    names WHICH of the project's source documents these pages belong to. Omitted,
    the source is the project-level column and every rule above is unchanged.
    The path the background task downloads from is the one the plan proved — the
    resolved document's own stored path — so the task re-decides from the same
    source the caller was answered about.
    """
    project = _authorized_project(project_id, reviewer)
    source = _extraction_source(project, body)
    if not source.storage_path:
        raise HTTPException(status_code=400, detail="Project has no uploaded file")
    if (project.get("source_format") or "") != "PDF":
        raise HTTPException(
            status_code=400,
            detail="Only PDF drawing sets are extracted in windows.",
        )

    try:
        plan = plan_continuation(
            project_id, source.storage_path, document_id=source.document_id,
            requested_first_page=first_page, requested_last_page=last_page,
        )
    except ContinuationRefused as refused:
        raise HTTPException(
            status_code=409,
            detail={"refusal": refused.code, "reason": refused.detail},
        )

    # The window is dispatched positionally, exactly as it always was; the document the
    # caller addressed (when it addressed one) rides beside it by name, so a task that
    # re-decides re-decides about the SAME document.
    background_tasks.add_task(
        run_continuation,
        project_id,
        plan.drawing["storage_path"],
        project.get("source_format"),
        project["user_id"],
        plan.window.first_page,
        plan.window.last_page,
        document_id=source.document_id,
    )
    return {
        "status": "continuation_started",
        "project_id": project_id,
        "first_page": plan.window.first_page,
        "last_page": plan.window.last_page,
    }


@app.post("/retry-extraction/{project_id}")
def retry_extraction(project_id: str, background_tasks: BackgroundTasks, page: int | None = None,
                     body: object = Body(default=None),
                     reviewer=Depends(require_reviewer)):
    """
    Reads ONE page of this project's PDF drawing set again: the page the committed
    parse-failure record names (Milestone J17).

    Everything that can be decided from persisted state is decided HERE, while the
    caller is still listening — a project or page that does not exist, a page that
    is not recorded as failed, a page past the document, an ambiguous drawing set,
    a different source file, a record that contradicts itself, or a page that
    already has evidence is answered with the reason (409) and queues nothing.
    Only a page that may be read again is handed to the background task, which
    re-decides the same way before it reads anything — so a duplicate request
    cannot read a page twice even if two land at once.

    A `page` that is not a whole number is rejected by the framework's own request
    validation (422) before this handler runs; a `page` that is absent or outside
    the contract reaches it and is refused by name. Two refusals can only be made
    AFTER the read — a read that came back as a different page, and a member mark
    that is already persisted for this project — and those surface as a failed
    background task, not as a synchronous response. See the J17 report.

    The body may carry exactly the optional `document_id` (Milestone J63), which
    names WHICH of the project's source documents this page belongs to: a page's
    failure is a fact about one document's reading, so the record it is checked
    against must be that document's. Omitted, the source is the project-level
    column and every rule above is unchanged.
    """
    project = _authorized_project(project_id, reviewer)
    source = _extraction_source(project, body)
    if not source.storage_path:
        raise HTTPException(status_code=400, detail="Project has no uploaded file")
    if (project.get("source_format") or "") != "PDF":
        raise HTTPException(
            status_code=400,
            detail="Only PDF drawing sets have pages that can be read again.",
        )

    try:
        plan = plan_retry(
            project_id, source.storage_path,
            page_number=page, document_id=source.document_id,
        )
    except RetryRefused as refused:
        raise HTTPException(
            status_code=409,
            detail={"refusal": refused.code, "reason": refused.detail},
        )

    # The page is dispatched positionally, exactly as it always was; the document the
    # caller addressed (when it addressed one) rides beside it by name.
    background_tasks.add_task(
        run_retry,
        project_id,
        plan.drawing["storage_path"],
        project.get("source_format"),
        project["user_id"],
        plan.page_number,
        document_id=source.document_id,
    )
    return {
        "status": "retry_started",
        "project_id": project_id,
        "page_number": plan.page_number,
    }


@app.post("/generate-report/{project_id}")
def generate_report(project_id: str, reviewer=Depends(require_reviewer)):
    project = _authorized_project(project_id, reviewer)

    try:
        report_path = build_and_store_report(project_id, project["user_id"])
    except Exception as exc:
        # Wave 3J Phase B — this response body is read by a client, so it carries the
        # same frozen SteelSpec classification the project row does, and never the
        # exception's text. Removing the interpolation without replacing the destination
        # would have destroyed the diagnostic rather than redirected it, so the detail
        # goes where Phase A sends every other extraction failure: the operator stream,
        # with its traceback.
        logger.exception("SteelSpec report generation failed")
        raise HTTPException(status_code=500, detail=safe_failure_message(exc))

    return {"status": "report_generated", "report_pdf_path": report_path}


# ======================================================================================
# E2E-001N — the production document ingestion route.
#
# The missing half of a capability the architecture already had. J61 gave a project many
# documents, J63 taught `/extract` to address one, and `plan_first_window` already refuses an
# unaddressed request once a project holds two — but nothing could create the second
# document, because `create_project_document` has one caller and the browser cannot reach
# `project_documents` at all.
#
# WHAT IT IS, AND WHAT IT IS NOT. It authenticates and authorizes exactly as every other
# production route does, then hands the files to `app.production_document_ingest`, which
# stores each under the project's existing `uploads` prefix and registers it through the
# EXISTING `create_project_document` — so content identity and its dedup rule are the
# project's existing ones. It creates no bucket, no policy, no second document authority and
# no extraction: `POST /extract/{project_id}` remains the only thing that reads a document,
# and it is addressed per document by the caller.
#
# WHAT THE CLIENT MAY NOT SAY. The project comes from the URL, the caller from the access
# token and the storage namespace from the project's RECORDED owner, so a form carrying any
# field other than the files is refused BY NAME rather than silently ignored — the same
# posture the resolution route takes, for the same reason: an ignored field is a caller who
# believes they set something. Under M1.1.1 the caller need not be the project's owner; the
# path uses the owner namespace anyway, so a workspace member's upload is readable through
# the project's existing evidence surface.
# ======================================================================================
@app.post("/projects/{project_id}/documents")
async def ingest_project_documents(
    project_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    reviewer=Depends(require_reviewer),
):
    """Registers each uploaded file as a source document of this project.

    One outcome per file, in the order sent: `created`, `deduplicated` (these exact bytes
    were already a document of this project, so nothing new was stored) or `failed` with a
    stated code and reason. A failure is per file — no rollback is attempted and none is
    claimed, because there is no transaction across Storage and Postgres and pretending to
    one would misreport what happened.
    """
    # AUTHORIZATION before anything is read, from this request's own credential.
    project = _authorized_project(project_id, reviewer)

    # The request's own shape, before any side effect. The form is already parsed, so this
    # reads the cached form rather than the stream, and it names what it refuses.
    form = await request.form()
    unexpected = sorted(name for name in form.keys() if name != "files")
    if unexpected:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "INGEST_REFUSED_UNEXPECTED_FIELD",
                f"the request names {unexpected}. The project comes from the URL, the caller "
                "from the access token, and the storage path is composed server-side from "
                "the project's recorded owner — none of them is ever taken from a caller.",
            ),
        )
    if not files:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "INGEST_REFUSED_NO_FILES", "the request carried no files to ingest."
            ),
        )

    payloads = [(upload.filename, await upload.read()) for upload in files]

    # M1.1.1 — the namespace is the project's RECORDED owner, never the caller. Any
    # authenticated workspace member may ingest into any project, but the object still
    # belongs to the project's existing namespace so its evidence surface and storage
    # readers keep finding it. The caller's identity is not substituted, and no request
    # body can move the prefix.
    storage_owner_id = project.get("user_id")
    if not isinstance(storage_owner_id, str) or not storage_owner_id.strip():
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(
                INGEST_REFUSED_PROJECT_OWNER_UNKNOWN,
                "this project records no owner, so it has no storage namespace this route "
                "may file a document under; the caller's own id is never substituted.",
            ),
        )

    outcomes = ingest_documents(
        owner_id=storage_owner_id,
        project_id=project["id"],
        files=payloads,
    )

    return {
        "project_id": project_id,
        "documents": outcomes,
        "created": sum(1 for outcome in outcomes if outcome["status"] == "created"),
        "deduplicated": sum(
            1 for outcome in outcomes if outcome["status"] == "deduplicated"
        ),
        "failed": sum(1 for outcome in outcomes if outcome["status"] == "failed"),
    }


# ======================================================================================
# The production review surface (Milestone J19).
#
# The authenticated path to the review surface J18 built. Loading a project is
# READ-ONLY: it reads the project row and its drawing set, states what the record
# already says, and renders it through the SAME contract -> view -> render chain the
# internal review UI uses. It does not extract, does not call a model, does not
# retry, does not write evidence and does not touch the project's status — which is
# why the status it displays is the one J13 already persisted, printed verbatim.
#
# The retry route is the only mutating one. It authenticates and authorizes again on
# its own request, names exactly one project and exactly one page, and then hands
# that page to the existing J17 retry authority — no second retry implementation
# exists anywhere in this file or in the binding above.
# ======================================================================================
def _bound_review(project_id: str, project_row: dict, reviewer):
    """The authorized, bound review record for one project."""
    record = read_project_record(project_id, project_row=project_row)
    if record is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return bind_project_review(
        identity=reviewer,
        record=record,
        decision=_project_access_decision(reviewer, project_row),
        # M1.1.1 — the project's RECORDED owner is the storage namespace. The
        # caller may be a different workspace member, and using the caller's id
        # here would file artifacts where this project's readers do not look.
        storage_owner_id=project_row.get("user_id"),
    )


def _production_retry_entry(project: dict, background_tasks: BackgroundTasks):
    """The existing J17 retry, wrapped as the entry the review surface calls.

    It is the same decision and the same handoff the `/retry-extraction` route
    performs: `plan_retry` decides against the persisted record WHILE THE CALLER IS
    STILL LISTENING (so a page that may not be read again is refused by name, with
    nothing queued), and only an accepted page is handed to the existing background
    retry. No page number is validated here — J17 owns that — and the shape it
    returns is the route's own `retry_started`, which the surface already knows how
    to state as "accepted, not yet read".
    """
    def entry(page_number: int):
        plan = plan_retry(
            project["id"], project["uploaded_file_path"], page_number=page_number,
        )
        background_tasks.add_task(
            run_retry,
            project["id"],
            project["uploaded_file_path"],
            project.get("source_format"),
            project["user_id"],
            plan.page_number,
        )
        return {
            "status": "retry_started",
            "project_id": project["id"],
            "page_number": plan.page_number,
        }

    return entry


@app.get("/production/review/{project_id}", response_class=HTMLResponse)
def production_review(project_id: str, reviewer=Depends(require_reviewer)):
    """One authorized project's page-level exceptions, read from its record."""
    project = _authorized_project(project_id, reviewer)
    return render_bound_review(
        _bound_review(project_id, project, reviewer),
        action_prefix=f"/production/review/{project_id}",
    )


@app.post("/production/review/{project_id}/pages/{page_number}/retry", response_class=HTMLResponse)
def production_page_retry(project_id: str, page_number: int, background_tasks: BackgroundTasks,
                          reviewer=Depends(require_reviewer)):
    """Requests the existing J17 retry for exactly the addressed page.

    The project is re-authorized on this request rather than trusted from the
    previous one, and the page is taken from the URL — which J17 then validates
    against the committed record. A page the record does not name as failed, a page
    past the document, a record that disagrees with itself or a project whose
    drawing set is ambiguous is answered by J17's own refusal, stated on the page,
    with nothing read and nothing queued.
    """
    project = _authorized_project(project_id, reviewer)
    if not project.get("uploaded_file_path"):
        raise HTTPException(status_code=400, detail="Project has no uploaded file")
    if (project.get("source_format") or "") != "PDF":
        raise HTTPException(
            status_code=400,
            detail="Only PDF drawing sets have pages that can be read again.",
        )
    binding = _bound_review(project_id, project, reviewer)
    return bound_page_retry(
        binding,
        page_number,
        retry_entry=_production_retry_entry(project, background_tasks),
        action_prefix=f"/production/review/{project_id}",
    )


def _review_document_scope(project_id: str, document_id: str | None) -> str | None:
    """The document a review is about, once it is known to be THIS project's.

    E2E-002G. The document arrives in the request, so it is checked against the project the
    request was already authorized for rather than trusted. One that is not this project's
    is a 404 — the addressed thing does not exist here — and nothing is reconstructed with
    it. A caller that named no document passes `None` straight through, which is the
    pre-existing request and behaves exactly as it always did.

    The check is a membership test over the project's OWN documents, so no identifier a
    caller states can reach another project's, and no document is ever inferred from a
    filename, a page count, a role, a recency or how many readings it has.
    """
    if document_id is None:
        return None
    known = {document.get("document_id") for document in review_documents(project_id)}
    if document_id not in known:
        raise HTTPException(
            status_code=404,
            detail=_route_refusal_detail(
                "REVIEW_DOCUMENT_UNKNOWN",
                f"document {document_id!r} is not a source document of project {project_id!r}",
            ),
        )
    return document_id


def _review_document_identity_for(project_id: str, document_id: str | None):
    """The authoritative identity of the review's document, or None when unscoped.

    STAGE 51K6. This is the SAME document `_review_document_scope` just admitted;
    the read states the facts the resolution binds against (the row's page count,
    recorded hash, revision label and linked drawings). A named document whose row
    cannot be read is refused here rather than resolved without it.
    """
    if document_id is None:
        return None
    identity = review_document_identity(project_id, document_id)
    if identity is None:
        raise HTTPException(
            status_code=404,
            detail=_route_refusal_detail(
                "REVIEW_DOCUMENT_UNKNOWN",
                f"document {document_id!r} is not a source document of project {project_id!r}",
            ),
        )
    return identity


def _review_instance_scope(project_id: str, document_id: str | None) -> str | None:
    """The review instance the READ is about, once the document is known to be this project's.

    Stage 7X. It follows `_review_document_scope` and takes its answer, so the ownership check
    happens once and no identifier a caller states can reach another project's review.

    An unnamed request passes `None` straight through — the project-scoped read, unchanged.
    A named one is resolved against the project's own registry, and a picture the registry does
    not state is REFUSED rather than answered from the project's head: a document-scoped read
    that silently returns the project's newest chain is the leak this closes. The refusal names
    the state it met, and the caller can act on it.

    A GET never creates an instance, so the resolution is stated as one that may not.
    """
    try:
        return review_instance_for_read(project_id, document_id=document_id)
    except ReviewInstanceRefused as refused:
        raise HTTPException(
            status_code=(
                503 if refused.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE else 409
            ),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )


@app.get("/production/review/{project_id}/workflow", response_class=HTMLResponse)
def production_workflow_review(
    project_id: str,
    document_id: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
):
    """One authorized project's reconstructed review, read from its own record.

    The project is authorized before anything is read, from this request's own
    credential, and the composition reads the persisted review state and rebuilds
    the initial review from the persisted readings. Nothing here writes, and no
    action on the rendered page can be performed by asking for it.

    `document_id` (E2E-002G) names WHICH of the project's source documents this review is
    about. It is OPTIONAL and omitting it is the pre-existing request: a project whose
    readings belong to one document reconstructs exactly as it always did, and a project
    with several refuses — the reconstruction never chooses. A named document must be this
    project's own, checked here before anything is reconstructed.
    """
    _authorized_project(project_id, reviewer)
    document_id = _review_document_scope(project_id, document_id)
    # Stage 7X — WHICH review instance this read is about. The document is already known to be
    # this project's; this resolves it to the picture the project records for it, and refuses
    # rather than falling back to the project's head.
    review_instance_id = _review_instance_scope(project_id, document_id)
    return render_workflow_review(
        build_workflow_review(
            project_id, document_id=document_id, review_instance_id=review_instance_id
        )
    )


# ======================================================================================
# E2E-001A — the production review READ contract.
#
# The JSON twin of the route above: the SAME composition, the same authorization, the
# same refusal vocabulary — as data instead of a page. It is read-only in the strict
# sense (no claim, no revision, no artifact, no working directory, no write of any
# kind) and it names nothing below the route: the rendering lives in
# `app.production_review_wire`, exactly as the page's rendering lives in
# `app.production_connection_review`.
# ======================================================================================
@app.get("/production/review/{project_id}/review")
def production_review_read(
    project_id: str,
    document_id: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
):
    """One authorized project's review as structured JSON (E2E-001A).

    Authorized before anything is read, from this request's own credential, exactly as
    the page route above is. The composition is that route's own — this function adds no
    rule, re-derives no status and writes nothing at all.

    `document_id` (E2E-002G) is the same optional scope the page route takes, and the
    response carries the project's documents so a client can be told which one a review is
    about. Omitting it is the pre-existing request.
    """
    _authorized_project(project_id, reviewer)
    document_id = _review_document_scope(project_id, document_id)
    # The same instance scope the page route resolves, from the same helper, so the page and
    # its JSON twin cannot read two different chains.
    review_instance_id = _review_instance_scope(project_id, document_id)
    # The recorded per-page drawing identity for the ONE document this read is scoped to.
    # It is read only after authorization and the project's own document check, and it is
    # the same capture mapping the source-scope resolver uses. No unscoped request gets it:
    # there is no single document whose pages could honestly be stated.
    page_captures = (
        page_identities_for_document(project_id, document_id)
        if document_id is not None else None
    )
    review = build_workflow_review(
        project_id, document_id=document_id, review_instance_id=review_instance_id
    )
    return workflow_wire(
        review,
        # The project's own documents, so the client can be TOLD which one a review is about
        # rather than the reconstruction having to choose between them.
        documents=review_documents(project_id),
        # STAGE 7J-E — the frame in force, so a client can build a valid location answer. Read
        # through the existing project-scoped frame surface, under the SAME authorization
        # this response already passed; a project with none, or with more than one, states
        # that rather than being given a frame.
        coordinate_frame=current_frame_wire(project_id),
        page_captures=page_captures,
        # N1 — the member context the section-identity action addresses, composed from the
        # reconstruction this read already performed. Additive: a caller that does not read
        # it is unaffected. `getattr` because existing tests compose a duck-typed double.
        members=getattr(review, "members", ()),
    )


# ======================================================================================
# M1.40 — THE PROJECT'S SOURCE INVENTORY.
#
# A real drawing package is SEVERAL source documents, while every existing review
# surface is deliberately per-document: the reconstruction refuses a project whose
# readings belong to more than one document, because choosing one is a human
# lifecycle decision. This route answers the package-level question that refusal
# leaves open, WITHOUT choosing anything: for every source document, what it is,
# which of its readings is the lineage, what was read, what failed to parse, and
# every AI connection candidate with the review report's own missing fields and
# issues. Candidates are never merged across documents and no recorded human
# decision is applied.
#
# READ-ONLY. No claim, revision, artifact, working directory, storage read or write.
# ======================================================================================
def _status_for_source_inventory_refusal(code: str) -> int:
    """The status a named source-inventory refusal is answered with."""
    if code == SOURCE_INVENTORY_STORE_UNAVAILABLE:
        return 503
    if code == SOURCE_INVENTORY_CAPTURE_UNREADABLE:
        return 409
    return 422


@app.get("/production/review/{project_id}/source-inventory")
def production_source_inventory(
    project_id: str,
    request: Request,
    reviewer=Depends(require_reviewer),
):
    """One authorized project's whole source inventory, as structured JSON.

    Authentication and project authorisation happen first, from this request's own
    credential. The route takes NO selector: the inventory is about the whole project,
    and a caller cannot name a document, a drawing, a path or a bucket. It writes
    nothing and promotes nothing; `fabrication_ready` and `engineering_approval` are
    hard False in the response.
    """
    _authorized_project(project_id, reviewer)
    if request.query_params:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "SOURCE_INVENTORY_INPUT_REFUSED",
                "the source inventory takes no query field: it states the whole "
                "authorized project, and a caller cannot select a document, drawing, "
                "path or bucket.",
            ),
        )
    try:
        inventory = build_source_inventory(project_id)
    except SourceInventoryRefused as refused:
        raise HTTPException(
            status_code=_status_for_source_inventory_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=inventory.to_response(),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# H11A — THE READ-ONLY PROJECT CLARIFICATIONS DASHBOARD.
#
# One project-level read, authorized exactly as the review routes are: authenticated
# from this request's own credential, then admitted by the workspace-access rule
# (M1.1.1: any authenticated workspace member may read any existing project).
# It composes the EXISTING source inventory and states what that inventory already
# reports as missing, blocking, awaiting confirmation or possibly duplicated. It
# creates no clarification record, records no response, applies no decision, writes
# nothing and exposes no storage path. Every item is marked derived/read-only and
# every authority is marked NOT_RECORDED because the existing data records none.
# ======================================================================================
@app.get("/production/clarifications/{project_id}")
def production_clarifications_dashboard(
    project_id: str,
    request: Request,
    reviewer=Depends(require_reviewer),
):
    """One authorized project's read-only clarification dashboard.

    Authentication and workspace access are settled before anything is read. The
    route takes no selector: the dashboard is about the whole authorized project,
    and a caller cannot name a document, path, bucket or role. The composition is
    the existing source inventory, plus a presentation of its own reported gaps.
    """
    project = _authorized_project(project_id, reviewer)
    if request.query_params:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "CLARIFICATIONS_INPUT_REFUSED",
                "the clarifications dashboard takes no query field: it states the "
                "whole authorized project, and a caller cannot select a document, "
                "drawing, path, bucket or respondent.",
            ),
        )
    try:
        dashboard = build_clarifications_dashboard(
            project_id, project_row=project)
    except SourceInventoryRefused as refused:
        raise HTTPException(
            status_code=_status_for_source_inventory_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=dashboard,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# ENGINEER LINKS — ask the engineer one question by a link they open with no account.
#
# A signed-in creator, fabricator, checker or approver writes the question and gets a link to COPY
# (nothing is emailed). The engineer opens it, types a name and picks an answer: ONE submission, 14
# days, revocable. The reply is recorded as EXTERNAL_RESPONDENT_UNVERIFIED (never engineer
# confirmation, never approval) and nothing applies it: a verified person reviews it first.
# Both public routes expose the question only, never the project, the people or any storage path.
# Creating a link needs the workspace access rule ON, so a link cannot be made under the older
# "any signed-in user, any project" rule. The whole workflow is OFF unless
# STEELSPEC_M1_CLARIFICATION_WORKFLOW=1.
# ======================================================================================
_engineer_link_limiter = engineer_links.RateLimiter(limit=60, window=60.0)
_NO_STORE = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _engineer_service():
    return build_internal_service(SupabaseClarificationRepository())


def _caller_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    return first or (request.client.host if request.client else "unknown")


def _engineer_refusal(refused: ClarificationWorkflowRefused, status_code: int = 422):
    return HTTPException(
        status_code=status_code,
        detail={"refusal": refused.code, "reason": refused.message},
    )


def _require_workspace_rule() -> None:
    if not workspace_access_enabled():
        raise HTTPException(
            status_code=503,
            detail={"refusal": "WORKSPACE_RULE_REQUIRED",
                    "reason": "engineer links need project access by workspace to be switched on."},
        )


def _own_clarification(service, project_id: str, clarification_id: str):
    record = service.repository.get_clarification(clarification_id)
    if record is None or record.project_id != project_id:
        raise HTTPException(status_code=404, detail={"refusal": "CLARIFICATION_NOT_FOUND",
                                                      "reason": "no such question on this project."})
    return record


@app.post("/production/engineer-links/{project_id}",
          dependencies=[Depends(_signoff_gate("engineer-links", SIGNOFF_ROLES))])
def create_engineer_link(project_id: str, body: dict, reviewer=Depends(require_reviewer)):
    _require_workspace_rule()
    _authorized_project(project_id, reviewer)
    try:
        fields = engineer_links.question_fields(body if isinstance(body, dict) else {})
    except engineer_links.EngineerLinkInputRefused as refused:
        raise HTTPException(status_code=422, detail={"refusal": refused.code, "reason": refused.message})
    service = _engineer_service()
    # The service's "actor role" is its coarse workspace-actor check; who this really was, and in
    # which roles, is the verified identity below and the production_signoff_log row the gate wrote.
    actor = {"actor_role": ROLE_FABRICATOR, "actor_identity": reviewer.user_id}
    recipient_name = fields.pop("recipient_name")
    recipient_email = fields.pop("recipient_email")
    try:
        record = service.create_clarification(
            project_id=project_id, intended_role=ROLE_ENGINEER, allowed_roles=(ROLE_ENGINEER,),
            source_id="engineer-link", source_sha256=None, revision="",
            created_by=reviewer.user_id, **fields)
        issued = service.send_clarification(
            record.clarification_id, recipient_name=recipient_name,
            recipient_email=recipient_email, role=ROLE_ENGINEER, **actor)
    except ClarificationWorkflowRefused as refused:
        raise _engineer_refusal(refused, 503 if refused.code == "CLARIFICATION_WORKFLOW_DISABLED" else 422)
    return JSONResponse(
        content={
            "clarification_id": record.clarification_id,
            "token_id": issued.link.token_id,
            "token": issued.token,
            "path": f"/c/{issued.token}",
            "expires_at": issued.link.expires_at,
            "shown_once": "Copy the link now: only its hash is kept, so it cannot be shown again.",
            "delivery": "COPY_ONLY_NOT_SENT",
        },
        headers=_NO_STORE,
    )


@app.get("/production/engineer-links/{project_id}")
def list_engineer_links(project_id: str, reviewer=Depends(require_reviewer)):
    _require_workspace_rule()
    _authorized_project(project_id, reviewer)
    service = _engineer_service()
    try:
        records = service.list_clarifications(
            project_id, actor_role=ROLE_FABRICATOR, actor_identity=reviewer.user_id)
    except ClarificationWorkflowRefused as refused:
        raise _engineer_refusal(refused, 503 if refused.code == "CLARIFICATION_WORKFLOW_DISABLED" else 422)
    repo = service.repository
    items = []
    for record in records:
        if record.intended_role != ROLE_ENGINEER or record.source_id != "engineer-link":
            continue
        items.append({
            "clarification_id": record.clarification_id,
            "title": record.title,
            "question": record.question,
            "status": record.status,
            "created_at": record.created_at,
            "options": [{"option_id": o.option_id, "label": o.label} for o in record.options],
            "links": [link.public_dict() for link in repo.list_share_links(record.clarification_id)],
            "answers": [
                {
                    "decision_id": d.decision_id,
                    "option_id": d.chosen_option_id,
                    "option_label": d.chosen_option_label,
                    "free_text": d.free_text,
                    "respondent_name_as_typed": d.respondent_identity,
                    "identity_status": d.identity_status,
                    "authority_state": d.authority_state,
                    "answered_at": d.decision_time,
                    "review_status": d.review_status,
                }
                for d in repo.list_decisions(record.clarification_id)
            ],
            "reviews": [
                {"outcome": r.outcome, "note": r.note, "reviewed_by": r.actor_identity,
                 "reviewed_at": r.reviewed_at}
                for r in repo.list_reviews(record.clarification_id)
            ],
            "engineering_approval": False,
        })
    return JSONResponse(content={"items": items}, headers=_NO_STORE)


@app.post("/production/engineer-links/{project_id}/{clarification_id}/review",
          dependencies=[Depends(_signoff_gate("engineer-link-review", SIGNOFF_ROLES))])
def review_engineer_answer(project_id: str, clarification_id: str, body: dict,
                           reviewer=Depends(require_reviewer)):
    _require_workspace_rule()
    _authorized_project(project_id, reviewer)
    service = _engineer_service()
    try:
        _own_clarification(service, project_id, clarification_id)
        review = service.record_fabricator_review(
            clarification_id, actor_role=ROLE_FABRICATOR, actor_identity=reviewer.user_id,
            outcome=str((body or {}).get("outcome", "")), note=str((body or {}).get("note", ""))[:4000])
    except ClarificationWorkflowRefused as refused:
        raise _engineer_refusal(refused, 503 if refused.code == "CLARIFICATION_WORKFLOW_DISABLED" else 422)
    return JSONResponse(
        content={"review_id": review.review_id, "outcome": review.outcome,
                 "engineering_approval": False},
        headers=_NO_STORE,
    )


@app.post("/production/engineer-links/{project_id}/{clarification_id}/revoke",
          dependencies=[Depends(_signoff_gate("engineer-link-revoke", SIGNOFF_ROLES))])
def revoke_engineer_link(project_id: str, clarification_id: str, reviewer=Depends(require_reviewer)):
    _require_workspace_rule()
    _authorized_project(project_id, reviewer)
    service = _engineer_service()
    revoked = []
    try:
        _own_clarification(service, project_id, clarification_id)
        for link in service.repository.list_share_links(clarification_id):
            if link.revoked_at is None and link.used_at is None:
                service.revoke_share_link(
                    link.token_id, actor_role=ROLE_FABRICATOR, actor_identity=reviewer.user_id)
                revoked.append(link.token_id)
    except ClarificationWorkflowRefused as refused:
        raise _engineer_refusal(refused, 503 if refused.code == "CLARIFICATION_WORKFLOW_DISABLED" else 422)
    return JSONResponse(content={"revoked": revoked}, headers=_NO_STORE)


@app.get("/engineer-links/{token}")
def open_engineer_link(token: str, request: Request):
    if not _engineer_link_limiter.allow(_caller_key(request)):
        raise HTTPException(status_code=429, detail={"refusal": "TOO_MANY_REQUESTS",
                                                      "reason": "Please wait a minute and try again."})
    try:
        link, record = _engineer_service().open_link(token)
    except ClarificationWorkflowRefused as refused:
        status_code, detail = engineer_links.public_refusal(refused)
        raise HTTPException(status_code=status_code, detail=detail)
    return JSONResponse(content=engineer_links.public_view(link, record), headers=_NO_STORE)


@app.post("/engineer-links/{token}/answer")
def answer_engineer_link(token: str, body: dict, request: Request):
    if not _engineer_link_limiter.allow(_caller_key(request)):
        raise HTTPException(status_code=429, detail={"refusal": "TOO_MANY_REQUESTS",
                                                      "reason": "Please wait a minute and try again."})
    body = body if isinstance(body, dict) else {}
    name = body.get("respondent_name")
    option_id = body.get("option_id")
    free_text = body.get("free_text", "")
    if not (isinstance(name, str) and isinstance(option_id, str) and isinstance(free_text, str)):
        raise HTTPException(status_code=422, detail={"refusal": "ANSWER_REFUSED",
                                                      "reason": "Please type your name and choose an answer."})
    if len(name) > 200 or len(free_text) > 4000:
        raise HTTPException(status_code=422, detail={"refusal": "ANSWER_REFUSED",
                                                      "reason": "That is too long."})
    try:
        response = _engineer_service().record_external_response(
            token, respondent_name=name, option_id=option_id, free_text=free_text)
    except ClarificationWorkflowRefused as refused:
        status_code, detail = engineer_links.public_refusal(refused)
        raise HTTPException(status_code=status_code, detail=detail)
    return JSONResponse(
        content={
            "recorded": True,
            "recorded_as": "Your name and answer were recorded as you typed them, unverified.",
            "answered_at": response.decision.decision_time,
        },
        headers=_NO_STORE,
    )


# ======================================================================================
# M1.41 — THE EVIDENCE-CITED REVIEWER TASK PACK.
#
# The SAME inventory shape with one `evidence` block added per candidate: the exact
# J28 annotation occurrences on that candidate's page (coordinates, run, extractor
# version, source SHA), any recorded J66 citations that name the SAME document and
# package id, and the genuine 7AC task set with each task's own field/answer mapping.
# It writes nothing, applies no decision, groups tasks only over identical source
# addresses, and keeps `engineering_approval`/`fabrication_ready` hard False.
# ======================================================================================
@app.get("/production/review/{project_id}/source-inventory/evidence")
def production_evidence_task_pack(
    project_id: str,
    request: Request,
    reviewer=Depends(require_reviewer),
):
    """One authorized project's evidence-cited reviewer task pack.

    Authorisation first, from this request's own credential. The route takes NO
    selector. The evidence layer is read-only: no claim, revision, artifact, storage
    read/write or engineering decision.
    """
    _authorized_project(project_id, reviewer)
    if request.query_params:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_TASK_PACK_INPUT_REFUSED",
                "the evidence task pack takes no query field: it states the whole "
                "authorized project, and a caller cannot select a document, drawing, "
                "candidate, path or bucket.",
            ),
        )
    try:
        pack = build_evidence_task_pack(project_id)
    except SourceInventoryRefused as refused:
        raise HTTPException(
            status_code=_status_for_source_inventory_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=pack.to_response(),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# M1.42 — THE COORDINATE-ANCHORED EVIDENCE VIEWER.
#
# One recorded J28 occurrence (or the J66 citation naming it) → one bounded crop of
# the REAL source page, rendered by the EXISTING `render_region_to_png`. The request
# names only the occurrence's own primary key; it cannot name a document, path, bucket
# or output file. The document is resolved from the drawing's own `document_id`, the
# bytes are read through the existing bounded uploads downloader and hash-checked, and
# nothing is written. A crop is never an engineering interpretation or approval.
# ======================================================================================
_CROP_REQUIRED_FIELDS = ("drawing_id", "page_number", "analysis_run_id",
                         "annotation_x", "annotation_y")


def _parse_crop_query(request: Request) -> dict:
    """The crop selector, or the refusal that answers it. No caller-named path."""
    pairs = request.query_params.multi_items()
    unknown = sorted({key for key, _ in pairs} - CROP_QUERY_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                f"the evidence viewer names only {sorted(CROP_QUERY_FIELDS)}; it never "
                f"names a document, path, bucket or output (unexpected: {unknown}).",
            ),
        )
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    "EVIDENCE_VIEWER_INPUT_REFUSED",
                    f"query field {key!r} is named more than once; one evidence item "
                    "has one address.",
                ),
            )
        seen.add(key)
    if request.headers.get("content-length") not in (None, "0"):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "the evidence viewer accepts query selectors only; a request body is "
                "not an evidence address.",
            ),
        )
    params = request.query_params
    missing = [name for name in _CROP_REQUIRED_FIELDS if not params.get(name)]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                f"the evidence address is missing {missing}.",
            ),
        )
    try:
        page_number = int(params["page_number"])
        annotation_x = float(params["annotation_x"])
        annotation_y = float(params["annotation_y"])
    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "page_number must be an integer and the coordinates finite numbers.",
            ),
        ) from error
    if page_number < 1:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "page_number must be a positive integer.",
            ),
        )
    kind = params.get("evidence_kind") or EVIDENCE_SOURCE_TEXT
    selector = {
        "evidence_kind": kind,
        "drawing_id": params["drawing_id"],
        "page_number": page_number,
        "analysis_run_id": params["analysis_run_id"],
        "annotation_x": annotation_x,
        "annotation_y": annotation_y,
    }
    citation_fields = ("review_revision", "review_package_id", "field_name",
                       "ordinal")
    if kind == EVIDENCE_SOURCE_TEXT and any(params.get(name) for name in citation_fields):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "a SOURCE_TEXT view takes no citation selector; the caller does not "
                "silently set a value the viewer would ignore.",
            ),
        )
    if kind == EVIDENCE_FIELD_CITATION:
        missing_citation = [name for name in citation_fields if not params.get(name)]
        if missing_citation:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    "EVIDENCE_VIEWER_INPUT_REFUSED",
                    f"a FIELD_CITATION view is missing {missing_citation}.",
                ),
            )
        try:
            selector["review_revision"] = int(params["review_revision"])
            selector["ordinal"] = int(params["ordinal"])
        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    "EVIDENCE_VIEWER_INPUT_REFUSED",
                    "review_revision and ordinal must be integers.",
                ),
            ) from error
        if selector["review_revision"] < 0 or selector["ordinal"] < 1:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    "EVIDENCE_VIEWER_INPUT_REFUSED",
                    "review_revision must be >= 0 and ordinal >= 1.",
                ),
            )
        selector["review_package_id"] = params["review_package_id"]
        selector["field_name"] = params["field_name"]
    return selector


def _status_for_evidence_viewer_refusal(code: str) -> int:
    if code in ("EVIDENCE_VIEWER_INPUT_REFUSED",
                "EVIDENCE_VIEWER_COORDINATE_OUT_OF_PAGE",
                "EVIDENCE_VIEWER_STRIP_LIMIT"):
        return 422
    if code == "EVIDENCE_VIEWER_EVIDENCE_NOT_FOUND":
        return 404
    if code in (
        "EVIDENCE_VIEWER_EVIDENCE_AMBIGUOUS",
        "EVIDENCE_VIEWER_DOCUMENT_UNRESOLVED",
        "EVIDENCE_VIEWER_DOCUMENT_MISMATCH",
        "EVIDENCE_VIEWER_LINEAGE_AMBIGUOUS",
        "EVIDENCE_VIEWER_LINEAGE_NOT_SELECTED",
        "EVIDENCE_VIEWER_SOURCE_BYTES_MISMATCH",
        "EVIDENCE_VIEWER_PAGE_MISMATCH",
        "EVIDENCE_VIEWER_COORDINATE_FRAME_UNSUPPORTED",
        "EVIDENCE_VIEWER_PAGE_ROTATED_UNSUPPORTED",
    ):
        return 409
    if code in ("EVIDENCE_VIEWER_SOURCE_UNAVAILABLE",
                "EVIDENCE_VIEWER_STORE_UNAVAILABLE"):
        return 503
    return 500


@app.get("/production/review/{project_id}/source-inventory/evidence/crop")
def production_evidence_crop(
    project_id: str,
    request: Request,
    reviewer=Depends(require_reviewer),
):
    """One recorded evidence address rendered as a bounded source-page crop.

    Authentication and project authorisation happen first, from this request's own
    credential. The selector is the occurrence's own primary key; the document is
    derived from the drawing, never named by the caller. The response carries a
    base64 PNG plus the exact address, page facts, crop rectangle and association
    state. It writes nothing and is not engineering approval.
    """
    project = _authorized_project(project_id, reviewer)
    selector = _parse_crop_query(request)
    try:
        view = resolve_evidence_view(
            project_id, owner_id=project["user_id"], **selector,
        )
    except EvidenceViewerRefused as refused:
        raise HTTPException(
            status_code=_status_for_evidence_viewer_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=view.to_response(),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# M1.43 — THE ONE-PAGE EVIDENCE STRIP.
#
# The page's AUTHORITATIVE J28 occurrences, each independently rendered from ONE
# source download, ONE page-facts read and ONE local temporary PDF. Selection is the
# explicit drawing + page in the query; the caller never names a document, path,
# bucket, coordinate or output. A refused item carries no crop. Read-only.
# ======================================================================================
_STRIP_QUERY_FIELDS = frozenset({"drawing_id", "page_number"})


def _parse_strip_query(request: Request) -> tuple[str, int]:
    pairs = request.query_params.multi_items()
    unknown = sorted({key for key, _ in pairs} - _STRIP_QUERY_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                f"the evidence strip names only drawing_id and page_number; it never "
                f"names a document, coordinate, path, bucket or output "
                f"(unexpected: {unknown}).",
            ),
        )
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    "EVIDENCE_VIEWER_INPUT_REFUSED",
                    f"query field {key!r} is named more than once; one strip is one "
                    "drawing and one page.",
                ),
            )
        seen.add(key)
    if request.headers.get("content-length") not in (None, "0"):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "the evidence strip accepts query selectors only; a request body is "
                "not a page selection.",
            ),
        )
    params = request.query_params
    missing = [name for name in ("drawing_id", "page_number") if not params.get(name)]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                f"the strip selection is missing {missing}.",
            ),
        )
    try:
        page_number = int(params["page_number"])
    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "page_number must be an integer.",
            ),
        ) from error
    if page_number < 1:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                "EVIDENCE_VIEWER_INPUT_REFUSED",
                "page_number must be a positive integer.",
            ),
        )
    return params["drawing_id"], page_number


@app.get("/production/review/{project_id}/source-inventory/evidence/strip")
def production_evidence_strip(
    project_id: str,
    request: Request,
    reviewer=Depends(require_reviewer),
):
    """One authorized project's selected page, as an evidence strip.

    Authentication and project authorisation happen first. The selector is exactly
    one drawing and one page; the document, source bytes and lineage are derived by
    the same rules as M1.42. Nothing is written and nothing is engineering approval.
    """
    project = _authorized_project(project_id, reviewer)
    drawing_id, page_number = _parse_strip_query(request)
    try:
        strip = resolve_evidence_strip(
            project_id, owner_id=project["user_id"], drawing_id=drawing_id,
            page_number=page_number,
        )
    except EvidenceViewerRefused as refused:
        raise HTTPException(
            status_code=_status_for_evidence_viewer_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=strip.to_response(),
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# M1.38 — AUTHENTICATED, PROJECT-SCOPED FABRICATION ARTIFACT ACCESS.
#
# One read-only route: authenticate, authorise the project, resolve the recorded
# review item at the named revision/package, derive the object path from the
# RECORDED identifiers (never from the caller), and mint a short-lived signed URL
# with the server's storage client. It writes nothing: no upload, delete, bucket,
# policy, database row, migration, pointer or approval.
#
# The live `connection_review_items` table does not carry M67H's durable columns,
# so the reference basis is the recorded review item itself plus the deterministic
# path the uploader already uses. The project-level `fab_drawings_pdf_path` pointer
# is a last-write convenience and is deliberately not used.
# ======================================================================================
_FABRICATION_ARTIFACT_QUERY_FIELDS = frozenset({
    "review_revision", "review_package_id", "connection_id",
})


def _refuse_unknown_fabrication_artifact_query(request: Request) -> None:
    """Query-only, exact-name contract. No caller names a path, bucket or key."""
    unknown = sorted(
        {key for key, _ in request.query_params.multi_items()}
        - _FABRICATION_ARTIFACT_QUERY_FIELDS
    )
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                FABRICATION_ARTIFACT_INPUT_REFUSED,
                f"the request names query field(s) {unknown}; artifact access names "
                "only review_revision, review_package_id and connection_id. It never "
                "names a storage path, bucket or key.",
            ),
        )
    for key in _FABRICATION_ARTIFACT_QUERY_FIELDS:
        if len(request.query_params.getlist(key)) > 1:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    FABRICATION_ARTIFACT_INPUT_REFUSED,
                    f"query field {key!r} is named more than once; one artifact is "
                    "resolved from one revision and one package.",
                ),
            )
    if request.headers.get("content-length") not in (None, "0"):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                FABRICATION_ARTIFACT_INPUT_REFUSED,
                "the artifact-access route accepts query selectors only; a request "
                "body is not an artifact reference.",
            ),
        )


def _status_for_fabrication_artifact_refusal(code: str) -> int:
    """The status a named artifact-access refusal is answered with."""
    if code in (FABRICATION_ARTIFACT_NOT_FOUND, FABRICATION_ARTIFACT_OBJECT_MISSING):
        return 404
    if code in (
        FABRICATION_ARTIFACT_AMBIGUOUS,
        FABRICATION_ARTIFACT_CONNECTION_MISMATCH,
        FABRICATION_ARTIFACT_NOT_GENERATED,
        FABRICATION_ARTIFACT_NOT_VERIFIED,
        FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
        FABRICATION_ARTIFACT_IDENTITY_REFUSED,
    ):
        return 409
    if code == FABRICATION_ARTIFACT_PATH_REFUSED:
        return 500
    if code in (
        FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
        FABRICATION_ARTIFACT_SIGN_FAILED,
    ):
        return 503
    return 422


@app.get("/production/review/{project_id}/fabrication-artifact")
def production_fabrication_artifact_access(
    project_id: str,
    request: Request,
    review_revision: int = Query(..., ge=0),
    review_package_id: str = Query(..., min_length=1),
    connection_id: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
):
    """One authorised project's generated fabrication PDF as a short-lived URL.

    Authentication and project authorisation happen first, from this request's own
    credential. The selector names a recorded review revision and package; the
    server resolves the project's own row and derives the durable object path from
    the identifiers that row records. A caller cannot name a path, bucket or key.

    The response carries no storage path and no credential. It is a generated
    artifact, not engineering approval and not fabrication release.
    """
    project = _authorized_project(project_id, reviewer)
    _refuse_unknown_fabrication_artifact_query(request)
    try:
        payload = resolve_and_sign(
            project_row=project,
            review_revision=review_revision,
            review_package_id=review_package_id,
            connection_id=connection_id,
        )
    except FabricationArtifactRefused as refused:
        raise HTTPException(
            status_code=_status_for_fabrication_artifact_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return JSONResponse(
        content=payload,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# M53 — AUTHENTICATED, READ-ONLY WELDED REVIEW EVIDENCE.
#
# The durable record M51A/M52D write is read back through the SAME application identity and
# workspace-access rule every other production review route uses. M1.1.1: any authenticated
# workspace member may read evidence recorded by another member; the record's own reviewer
# id is returned verbatim and remains the audit identity. This route writes nothing: no
# claim, no revision, no review decision, no fabrication pointer, no acceptance. It does not
# acquire the project review claim because a read has nothing to protect.
# ======================================================================================
@app.get("/production/review/{project_id}/connections/{package_id}/welded-evidence")
def production_welded_evidence_read(
    project_id: str,
    package_id: str,
    review_revision: int = Query(..., ge=0),
    reviewer=Depends(require_reviewer),
):
    """One authorized project's durable welded review evidence, reconstructed read-only.

    The caller is authenticated and the project is authorized from THIS request's own
    credential before anything is read, exactly as the review routes are. The evidence is
    then fetched by the exact project, revision and package; the repository rechecks the
    bytes, the persisted answer, the recorded reviewer identity and the M48
    geometry/drawing verification. Under M1.1.1 the caller need not be the recorded
    reviewer — any authenticated workspace member may read the evidence — and nothing here
    re-labels the auditor on the record. Nothing here writes, claims, uploads or sets an
    acceptance.
    """
    _authorized_project(project_id, reviewer)
    outcome = read_welded_review_evidence(
        project_id,
        review_revision,
        package_id,
        # M1.1.1 — the caller is an authenticated workspace member, not necessarily the
        # reviewer who recorded this evidence. Passing the caller's id here would refuse
        # every cross-member read, so no caller binding is asserted on read. The record's
        # OWN reviewer id is still read from the row, returned verbatim and never
        # re-labelled; it is audit identity, not an access predicate.
        None,
    )
    if outcome.response is not None:
        return outcome.response
    raise HTTPException(
        status_code=outcome.status_code,
        detail=_route_refusal_detail(outcome.refusal, outcome.reason),
    )


@app.get(
    "/production/review/{project_id}/connections/{package_id}/welded-evidence/artifact"
)
def production_welded_evidence_artifact(
    project_id: str,
    package_id: str,
    review_revision: int = Query(..., ge=0),
    reviewer=Depends(require_reviewer),
):
    """The exact verified PDF bytes of one authorized welded-evidence record.

    The SAME `require_reviewer` + `_authorized_project` boundary and the SAME M51A
    reconstruction as the metadata route run first; the bytes are returned only after the
    SHA/size/page, persisted-answer, geometry and drawing checks pass. This is review
    evidence access, not a fabrication deliverable: nothing is uploaded, registered,
    accepted or pointed at, and no review decision or claim is written.
    """
    _authorized_project(project_id, reviewer)
    outcome = read_welded_review_evidence_artifact(
        project_id,
        review_revision,
        package_id,
        # M1.1.1 — same rule as the metadata read: workspace members may read evidence
        # recorded by another member; the recorded reviewer stays in the record verbatim.
        None,
    )
    if outcome.content is not None and outcome.filename is not None:
        return Response(
            content=outcome.content,
            media_type="application/pdf",
            headers={
                # The filename is sanitized to a conservative ASCII set by the composition;
                # no caller-supplied path, quote or newline reaches this header.
                "Content-Disposition": f'attachment; filename="{outcome.filename}"',
                "Content-Length": str(len(outcome.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    raise HTTPException(
        status_code=outcome.status_code,
        detail=_route_refusal_detail(outcome.refusal, outcome.reason),
    )


@app.get("/production/review/{project_id}/annotations", response_class=HTMLResponse)
def production_annotation_evidence(project_id: str,
                                   page: int | None = Query(default=None, ge=1),
                                   reviewer=Depends(require_reviewer)):
    """One authorized project's recorded PDF annotation evidence, as J28 read it.

    The project is authorized before anything is read, from this request's own
    credential, and the optional page selector only narrows which pages are SHOWN — it
    never narrows what is read. This surface is a viewer: it renders what the evidence
    layer recorded, creates nothing, resolves nothing and changes nothing. Where the
    evidence store is not present in the deployment, that is rendered as its own state
    rather than acted on.
    """
    _authorized_project(project_id, reviewer)
    return render_annotation_evidence_review(
        build_annotation_evidence_review(project_id, page=page)
    )


# ======================================================================================
# Milestone J63B — the READ-ONLY reviewer evidence surface.
#
# One project's members and connection requirements, with the catalogue answer, the
# identity resolution and the readiness diagnostic beside the source evidence. It reuses
# this application's own authentication and project-ownership authorization (`require_reviewer`
# + `_authorized_project`), exactly like every other production route, and it is a VIEWER:
# it takes no body, opens no review, records no revision, generates no artifact and applies
# no resolution. `member_readiness` stays diagnostic-only — this route renders its findings,
# it does not consume them to advance anything.
# ======================================================================================
@app.get("/production/review/{project_id}/evidence", response_class=HTMLResponse)
def production_reviewer_evidence(project_id: str, assembly: str | None = Query(default=None),
                                 reviewer=Depends(require_reviewer)):
    """One authorized project's reviewer evidence, read-only. `assembly`, when given, adds one
    read-only section classifying each captured mark against that requested assembly."""
    _authorized_project(project_id, reviewer)
    if assembly is None:
        return render_reviewer_evidence(build_reviewer_evidence(project_id))
    return render_reviewer_evidence(
        build_reviewer_evidence(project_id, requested_assembly=assembly))


# ======================================================================================
# THE PRODUCTION PILOT SHOP-DRAWING PACKAGE.
#
# The first production operation that turns a project's RECORDED evidence into the
# downloadable package the offline A006 pilot proved: one assembly schedule, the
# single-part member sheets the evidence actually supports, and a deterministic manifest
# naming every blocked member and capability.
#
# WHAT IT IS NOT. It is not a fabrication package and never says READY. It does not
# resolve a connection, re-run a gate, call a model, take a claim, record a revision,
# write a pointer or upload a storage object. The ZIP is built in memory and returned to
# the caller; the only output that exists afterwards is the caller's own download.
#
# THE ASSEMBLY IS AN ARGUMENT. The route requires it by name, because no persisted row
# states which assembly a caller means and this route never chooses one. The evidence is
# composed over EVERY recorded document (7L-Q), so a multi-document assembly is not
# silently read from one sheet.
# ======================================================================================
def _shop_drawing_package_label(project: dict) -> str:
    """The project label a package presents, from the authorized project row itself."""
    project_id = str(project.get("id") or "")
    name = project.get("name")
    if isinstance(name, str) and name.strip():
        return f"{name.strip()} ({project_id})"
    return project_id


def _shop_drawing_package_date(project: dict) -> datetime.date:
    """A deterministic, project-owned package date — never `today()`.

    The title block's DATE cell is not a drawing issue date; the package's limitations
    say so. The project's own recorded creation date is used when it is present.
    """
    raw = project.get("created_at")
    if isinstance(raw, str) and len(raw) >= 10:
        try:
            return datetime.date.fromisoformat(raw[:10])
        except ValueError:
            pass
    return PILOT_DATE


#: A selector that names no record of THIS project. Foreign and unknown ids get the same
#: 404 shape, so the route is not an existence oracle across projects.
_SHOP_DRAWING_LOOKUP_REFUSALS = frozenset({
    SOURCE_SCOPE_DOCUMENT_NOT_RECORDED,
    SOURCE_SCOPE_PAGE_NOT_RECORDED,
})

#: Identity/evidence conditions the project's own records cannot prove. These are project
#: state, not caller-claim errors, so they are 409 rather than 422.
_SHOP_DRAWING_EVIDENCE_REFUSALS = frozenset({
    SOURCE_SCOPE_CONTENT_UNPROVEN,
    SOURCE_SCOPE_LINEAGE_AMBIGUOUS,
    SOURCE_SCOPE_LINEAGE_FOREIGN,
    SOURCE_SCOPE_PAGE_NOT_READABLE,
    SOURCE_SCOPE_DRAWING_NUMBER_UNSTATED,
    SOURCE_SCOPE_DRAWING_NUMBER_AMBIGUOUS,
    SOURCE_SCOPE_REVISION_UNSTATED,
    SOURCE_SCOPE_REVISION_AMBIGUOUS,
    SOURCE_SCOPE_REVISION_CONFLICT,
    SOURCE_SCOPE_PAGE_COUNT_UNPROVEN,
    SOURCE_SCOPE_PAGE_OUT_OF_RANGE,
    SOURCE_SCOPE_LINEAGE_INCONSISTENT,
    SOURCE_SCOPE_STALE,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH,
    SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED,
    SOURCE_DOCUMENT_IDENTITY_UNBOUND,
    SOURCE_DOCUMENT_IDENTITY_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_COUNT_UNPROVEN,
    SOURCE_DOCUMENT_PAGES_UNPROVEN,
    SOURCE_DOCUMENT_PAGE_OUT_OF_RANGE,
    SOURCE_DOCUMENT_LINEAGE_INCONSISTENT,
    SOURCE_DOCUMENT_STORAGE_PATH_ABSENT,
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
})


#: A server-side artifact that cannot verify is not the caller's mistake.
_SHOP_DRAWING_SERVER_FAULTS = frozenset({
    SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED,
    SHOP_DRAWING_PACKAGE_SOURCE_IDENTITY_VERIFICATION_FAILED,
})


def _status_for_shop_drawing_refusal(code: str) -> int:
    """The status a shop-drawing refusal is answered with, by the refusal's own kind."""
    if code in _SHOP_DRAWING_SERVER_FAULTS:
        return 500
    if code in _SHOP_DRAWING_LOOKUP_REFUSALS:
        return 404
    if code in _SHOP_DRAWING_EVIDENCE_REFUSALS:
        return 409
    return 422


def _refuse_unknown_shop_drawing_query(request: Request) -> None:
    """Query-only, exact-name contract. Nothing outside the selector set is accepted.

    FastAPI ignores undeclared query parameters; a caller could then believe a revision,
    drawing number or hash constrained the result when it did not. The allow-list makes
    that a named refusal instead.
    """
    allowed = {"assembly", "document_id", "page"}
    unknown = sorted({key for key, _ in request.query_params.multi_items()} - allowed)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
                f"the request names query field(s) {unknown}; a source scope names only "
                "document_id and page, and every identity field is resolved from the "
                "project's own records.",
            ),
        )
    for key in ("document_id", "page"):
        if len(request.query_params.getlist(key)) > 1:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
                    f"query field {key!r} is named more than once; a scope names one "
                    "document and one page.",
                ),
            )
    if request.headers.get("content-length") not in (None, "0"):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
                "the shop-drawing route accepts query selectors only; a request body is "
                "not a source scope.",
            ),
        )


def _shop_drawing_source_scope(document_id: str | None, page: str | None):
    """The two-field lookup selector, or None for the unchanged project-wide request.

    PRESENCE, not truthiness, declares a scope: a blank document or a missing page is a
    refusal, never a silent fall back to the project-wide package.
    """
    if document_id is None and page is None:
        return None
    if document_id is None or not document_id.strip():
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SOURCE_SCOPE_DOCUMENT_REQUIRED,
                "a source-scoped request must name the project document it selects; the "
                "document is never inferred and a page alone cannot widen the read.",
            ),
        )
    if page is None:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SOURCE_SCOPE_PAGES_REQUIRED,
                "a source-scoped request must name at least one recorded page.",
            ),
        )
    try:
        page_number = int(page)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SOURCE_SCOPE_PAGE_INVALID,
                "the selected page must be a positive integer.",
            ),
        ) from None
    if page_number < 1:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SOURCE_SCOPE_PAGE_INVALID,
                "the selected page must be a positive integer.",
            ),
        )
    return {"document_id": document_id.strip(), "page_numbers": (page_number,)}


# --------------------------------------------------------------------------------------
# A007 COMPONENT DRAWINGS — one source-scoped envelope sheet, never a package.
# --------------------------------------------------------------------------------------
#: A selector that names no record of THIS project, or a mark the server cannot state.
_COMPONENT_DRAWING_LOOKUP_REFUSALS = _SHOP_DRAWING_LOOKUP_REFUSALS | frozenset({
    COMPONENT_DRAWING_MARK_NOT_STATED,
})

#: Identity/evidence conditions the project's records cannot prove — 409, not a caller typo.
_COMPONENT_DRAWING_EVIDENCE_REFUSALS = _SHOP_DRAWING_EVIDENCE_REFUSALS | frozenset({
    COMPONENT_DRAWING_QUANTITY_CONFLICT,
    COMPONENT_DRAWING_ROW_MISMATCH,
    COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH,
})

#: A server-side artifact that cannot verify is not the caller's mistake.
_COMPONENT_DRAWING_SERVER_FAULTS = frozenset({
    COMPONENT_DRAWING_VERIFICATION_FAILED,
})


def _status_for_component_drawing_refusal(code: str) -> int:
    """The status a component-drawing refusal is answered with, by its own kind."""
    if code in _COMPONENT_DRAWING_SERVER_FAULTS:
        return 500
    if code in _COMPONENT_DRAWING_LOOKUP_REFUSALS:
        return 404
    if code in _COMPONENT_DRAWING_EVIDENCE_REFUSALS:
        return 409
    return 422


def _refuse_unknown_component_query(request: Request) -> None:
    """Query-only, exact-name contract: a component request names document_id and page.

    FastAPI ignores undeclared query parameters; a caller could then believe a hash, a
    revision, a drawing number or an assembly constrained the result when it did not.
    """
    allowed = {"document_id", "page"}
    unknown = sorted({key for key, _ in request.query_params.multi_items()} - allowed)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                COMPONENT_DRAWING_SCOPE_FIELD_REFUSED,
                f"the request names query field(s) {unknown}; a component drawing names "
                "only document_id and page, and every identity field is resolved from "
                "the project's own records.",
            ),
        )
    for key in ("document_id", "page"):
        if len(request.query_params.getlist(key)) > 1:
            raise HTTPException(
                status_code=422,
                detail=_route_refusal_detail(
                    COMPONENT_DRAWING_SCOPE_FIELD_REFUSED,
                    f"query field {key!r} is named more than once; a component drawing "
                    "names one document and one page.",
                ),
            )
    if request.headers.get("content-length") not in (None, "0"):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                COMPONENT_DRAWING_SCOPE_FIELD_REFUSED,
                "the component-drawing route accepts query selectors only; a request "
                "body is not a source scope.",
            ),
        )


@app.get("/production/review/{project_id}/component-drawings/{mark}")
def production_component_drawing(
    project_id: str,
    mark: str,
    request: Request,
    document_id: str | None = Query(default=None),
    page: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
):
    """One verified A007 envelope component sheet as a downloadable ZIP.

    Authenticated and project-authorized before anything is read. The caller names a
    mark, a document and a page; the document's content SHA-256, drawing number, revision
    and page count are resolved from the project's own records and must equal the
    verified A007 source identity. A caller-supplied hash is never accepted as proof.

    The ZIP holds the component PDF and its component manifest only. It is NOT either
    shop-drawing package, contains no member sheets and releases nothing project-wide.
    PL038 is refused (quantity 2 vs 1 + 1, unsettled); unknown marks are not stated.
    """
    project = _authorized_project(project_id, reviewer)
    _refuse_unknown_component_query(request)
    source_scope = _shop_drawing_source_scope(document_id, page)
    if source_scope is None:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                COMPONENT_DRAWING_SCOPE_REQUIRED,
                "a component drawing must name the project document and page it is "
                "scoped to; the source identity is never inferred.",
            ),
        )
    try:
        with tempfile.TemporaryDirectory(prefix="steelspec-component-drawing-") as directory:
            bundle = build_component_drawing_bundle(
                project_id,
                mark,
                document_id=source_scope["document_id"],
                page_number=source_scope["page_numbers"][0],
                output_dir=directory,
                project_id_label=_shop_drawing_package_label(project),
                date=_shop_drawing_package_date(project),
            )
            # Held in memory before the staging directory is removed; nothing generated
            # here outlives the response.
            zip_bytes = bundle.zip_bytes
            zip_filename = bundle.zip_filename
    except AssemblyEvidenceUnavailable as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    except ScheduleScopeRefused as refused:
        raise HTTPException(
            status_code=_status_for_component_drawing_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except ComponentDrawingBundleRefused as refused:
        raise HTTPException(
            status_code=_status_for_component_drawing_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{zip_filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/production/review/{project_id}/shop-drawings")
def production_shop_drawing_package(
    project_id: str,
    request: Request,
    assembly: str | None = Query(default=None),
    document_id: str | None = Query(default=None),
    page: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
):
    """One project's pilot shop-drawing package as a downloadable ZIP.

    Authenticated and project-authorized before anything is read. `assembly` is required
    and is used verbatim; no assembly is inferred. A project whose recorded reading cannot
    be composed is answered with the evidence boundary's own refusal (409), never with an
    empty package.

    `document_id` + `page` are an OPTIONAL source-scope selector. They are a lookup only:
    the document's content SHA-256, drawing number, revision, page count and lineage are
    resolved from the project's own records, and a caller cannot supply them. Naming
    neither selector is the pre-existing project-wide request; naming either one is a
    scoped request, and a partial/invalid selector refuses rather than falling back.
    """
    project = _authorized_project(project_id, reviewer)
    if assembly is None or not assembly.strip():
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(
                SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED,
                "the request must name the assembly mark the package is for; the assembly "
                "is never inferred from a page, a filename, a member mark or a section.",
            ),
        )
    _refuse_unknown_shop_drawing_query(request)
    source_scope = _shop_drawing_source_scope(document_id, page)
    try:
        with tempfile.TemporaryDirectory(prefix="steelspec-shop-drawings-") as directory:
            package = build_shop_drawing_package(
                project_id,
                assembly.strip(),
                output_dir=directory,
                project_id_label=_shop_drawing_package_label(project),
                date=_shop_drawing_package_date(project),
                source_scope=source_scope,
            )
            # The ZIP is held in memory before its staging directory is removed; nothing
            # generated here outlives the response.
            zip_bytes = package.zip_bytes
            zip_filename = package.zip_filename
    except AssemblyEvidenceUnavailable as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    except ScheduleScopeRefused as refused:
        raise HTTPException(
            status_code=_status_for_shop_drawing_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except ShopDrawingPackageRefused as refused:
        raise HTTPException(
            status_code=_status_for_shop_drawing_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{zip_filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ======================================================================================
# Milestone J63E1 — recording a human MEMBER SECTION IDENTITY decision.
#
# One authenticated, project-authorized write: it records a reviewer's decision about one
# member's section identity — resolved from an authoritative document, resolved by the
# reviewer alone, or explicitly unresolved/rejected. It generates no drawing, resolves no
# suffix fallback, creates no catalogue row and takes no gate decision: recording a decision
# changes no gate outcome, and the existing identity rule and every downstream gate re-decide
# exactly as before. The project, the reviewer, the revision and the timestamp are all
# server-controlled; only the decision itself comes from the body.
# ======================================================================================
def _status_for_member_identity_refusal(code: str) -> int:
    """The status a stated identity refusal is answered with, by the refusal's own code."""
    if code == "MEMBER_DECISION_REFUSED_STORE_UNAVAILABLE":
        # The deployment cannot serve this yet — the table is not there. 503, stated, rather
        # than an unhandled 500 carrying the database's own exception text.
        return 503
    if code in ("MEMBER_IDENTITY_REFUSED_MEMBER_UNKNOWN",
                "MEMBER_IDENTITY_REFUSED_MEMBER_MISMATCH",
                "MEMBER_IDENTITY_REFUSED_MEMBER_NOT_SELECTED",
                "MEMBER_IDENTITY_REFUSED_SOURCE_CONTEXT_UNAVAILABLE",
                "MEMBER_IDENTITY_REFUSED_DRAWING_NOT_OWNED",
                "MEMBER_IDENTITY_REFUSED_DOCUMENT_NOT_OWNED"):
        return 404
    if code in ("MEMBER_IDENTITY_REFUSED_STALE_REVISION",
                "MEMBER_IDENTITY_REFUSED_DUPLICATE",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_UNKNOWN",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_CROSS_MEMBER",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_NOT_GOVERNING",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_REQUIRED",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_DUPLICATE",
                "MEMBER_IDENTITY_REFUSED_SUPERSESSION_CYCLE",
                "MEMBER_IDENTITY_REFUSED_DECISION_AMBIGUOUS",
                "MEMBER_IDENTITY_REFUSED_CLAIM"):
        return 409
    if code.startswith("MEMBER_IDENTITY_INPUT_REFUSED_"):
        return 422
    return 422


@app.post(
    "/production/review/{project_id}/section-identities",
    response_model=MemberSectionDecisionResponse,
    dependencies=[Depends(_signoff_gate("section-identities", SIGNOFF_ROLES))],
    responses={
        403: {"model": RefusalResponse,
              "description": "The reviewer is not authorized for this project."},
        404: {"model": RefusalResponse,
              "description": "The member, drawing, document or prior decision is not "
                             "recorded for this project."},
        409: {"model": RefusalResponse,
              "description": "The decision conflicts with the current review state or the "
                             "supersession chain."},
        422: {"model": RefusalResponse,
              "description": "The request body is missing a required field, names an "
                             "unknown/server-owned field, or carries an invalid value; "
                             "FastAPI request-validation errors also use 422."},
        503: {"model": RefusalResponse,
              "description": "The decision store or the M66F columns are not available in "
                             "this deployment."},
    },
)
def production_member_identity_decision(
    project_id: str,
    body: MemberSectionDecisionRequest,
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about ONE member's section identity.

    The typed request documents the client-owned contract. The runtime service still
    validates every business rule, including the fields the server owns; a request naming
    one of those fields is refused rather than silently corrected. `supersedes_decision_id`
    is the one client-named prior required for an explicit correction: the server validates
    that it is the CURRENT governing decision for this exact member and derives the new
    sequence. Nothing below the route decides a gate or a status.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = record_member_identity(
            project_id, reviewer=reviewer.user_id, body=body.model_dump(),
        )
    except MemberIdentityRefused as refused:
        raise HTTPException(
            status_code=_status_for_member_identity_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "member_id": decision.get("member_id"),
        "member_mark": decision.get("member_mark"),
        "decision_kind": decision.get("decision_kind"),
        "resolved_section_name": decision.get("resolved_section_name"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "decision_sequence": decision.get("decision_sequence"),
        "supersedes_decision_id": decision.get("supersedes_decision_id"),
        "catalogue_binding_digest": (
            (decision.get("catalogue_binding") or {}).get("digest")
            if isinstance(decision.get("catalogue_binding"), dict) else None),
        "recorded_at": decision.get("recorded_at"),
    }


# ======================================================================================
# M57 — recording an explicit SOURCE-ISSUE applicability / supersession decision.
#
# One authenticated, project-authorized write. When authority is established it records the
# reviewer's own choice of the governing issue, an explicit supersession, or an explicit
# UNRESOLVED decision. It does not choose an issue, rewrite a source document or extraction,
# or make coverage VERIFIED: the coverage evaluator consumes the recorded decision and still
# requires every completeness and independent engineering limitation to be satisfied.
#
# M58: real recording is BLOCKED by a governance prerequisite. Project ownership is not
# qualified source/document authority, and the application has no way to prove one. The
# route answers SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY (403) and writes nothing until a
# governance model explicitly establishes that basis.
# ======================================================================================
def _status_for_source_issue_decision_refusal(code: str) -> int:
    if code == "SOURCE_ISSUE_DECISION_REFUSED_STORE_UNAVAILABLE":
        return 503
    if code == "SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY":
        # The caller is authenticated and owns the project, but the governance model does
        # not establish source/document authority. This is a prerequisite, not a role.
        return 403
    if code == "SOURCE_ISSUE_DECISION_REFUSED_PRIOR_DECISION":
        return 404
    if code in (
        "SOURCE_ISSUE_DECISION_REFUSED_STALE_REVISION",
        "SOURCE_ISSUE_DECISION_REFUSED_DUPLICATE",
        "SOURCE_ISSUE_DECISION_REFUSED_APPEND_ONLY",
        "SOURCE_ISSUE_DECISION_REFUSED_CLAIM",
    ):
        return 409
    return 422


@app.post("/production/review/{project_id}/source-issues",
          dependencies=[Depends(_signoff_gate("source-issues", SIGNOFF_ROLES))])
def production_source_issue_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Record one explicit source-issue applicability/supersession decision.

    Authorized before anything is read or written, from this request's own credential. The
    project, reviewer, review revision and authority basis are server-controlled; the body
    carries only the decision and its evidence. Nothing here decides an engineering fact.

    RECORDING IS BLOCKED while the governance prerequisite is unsatisfied: project ownership
    is not qualified source/document authority, and the application cannot distinguish the
    two. `record_source_issue_decision` refuses with 403 in that state; an authorized caller
    still receives the refusal, and nothing is written.
    """
    project = _authorized_project(project_id, reviewer)
    try:
        decision = record_source_issue_decision(
            project_id, reviewer=reviewer.user_id, body=body,
            authority_basis=_source_authority_basis(reviewer, project),
        )
    except SourceIssueDecisionRefused as refused:
        raise HTTPException(
            status_code=_status_for_source_issue_decision_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return decision


# ======================================================================================
# Stage 7L-U — recording a human ASSEMBLY MEMBERSHIP decision.
#
# One authenticated, project-authorized write: it records a reviewer's own answer to "which
# assembly does this mark belong to, by the source evidence?". It merges nothing, rewrites no
# capture, resolves no section or mark identity, takes no gate decision and produces no artifact —
# the assembly schedule applies the record only when it is approved.
#
# THE PATH NAMES BOTH SUBJECTS, deliberately. A membership decision is `assembly` AND `mark`: its
# subject is not "a member" but "a member IN an assembly", and a path that named only the mark
# would let a reader believe an approval travels with the member rather than with one claim.
# ======================================================================================
def _status_for_membership_refusal(code: str) -> int:
    """The status a stated membership refusal is answered with, by the refusal's own code."""
    if code == membership.REFUSED_STORE_UNAVAILABLE:
        # The deployment cannot serve this yet — the table is not there. NOT the client's fault,
        # and NOT an empty history: 503, stated, rather than an unhandled 500.
        return 503
    if code in (membership.REFUSED_MEMBER_UNKNOWN, membership.REFUSED_DOCUMENT_NOT_OWNED):
        return 404
    if code in (membership.REFUSED_STALE_REVISION, membership.REFUSED_DUPLICATE,
                membership.REFUSED_CLAIM):
        return 409
    return 422


def _status_for_mark_identity_refusal(code: str) -> int:
    """The status a stated mark identity refusal is answered with, by the refusal's own code."""
    if code == mark_identities.REFUSED_STORE_UNAVAILABLE:
        return 503
    if code in (mark_identities.REFUSED_MARKS_UNKNOWN,
                mark_identities.REFUSED_DOCUMENT_NOT_OWNED):
        return 404
    if code in (mark_identities.REFUSED_STALE_REVISION, mark_identities.REFUSED_DUPLICATE,
                mark_identities.REFUSED_CLAIM):
        return 409
    return 422


@app.post("/production/review/{project_id}/mark-identities",
          dependencies=[Depends(_signoff_gate("mark-identities", SIGNOFF_ROLES))])
def production_mark_identity_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about which of several captured SPELLINGS is one mark.

    Authorized before anything is read or written, from this request's own credential. It merges
    nothing itself: the assembly schedule applies the record only when it is approved.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = mark_identities.record_mark_identity(
            project_id, reviewer=reviewer.user_id, body=body,
        )
    except mark_identities.MarkIdentityRefused as refused:
        raise HTTPException(
            status_code=_status_for_mark_identity_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "candidate_marks": decision.get("candidate_marks"),
        "canonical_mark": decision.get("canonical_mark"),
        "decision_kind": decision.get("decision_kind"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "recorded_at": decision.get("recorded_at"),
    }


@app.post("/production/review/{project_id}/assembly-memberships",
          dependencies=[Depends(_signoff_gate("assembly-memberships", SIGNOFF_ROLES))])
def production_assembly_membership_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about ONE member's membership in ONE assembly.

    Authorized before anything is read or written, from this request's own credential. Nothing
    below the route composes a schedule, draws a sheet or decides a gate.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = membership.record_assembly_membership(
            project_id, reviewer=reviewer.user_id, body=body,
        )
    except membership.MembershipRefused as refused:
        raise HTTPException(
            status_code=_status_for_membership_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "member_mark": decision.get("member_mark"),
        "captured_references": decision.get("captured_references"),
        "approved_assembly_reference": decision.get("approved_assembly_reference"),
        "decision_kind": decision.get("decision_kind"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "recorded_at": decision.get("recorded_at"),
    }


# ======================================================================================
# Milestone J63J1 — recording a human PLATE JOINT decision.
#
# One authenticated, project-authorized write: it records a reviewer's own words for how ONE
# plate is joined to ONE carrier, with an optional datum offset, evidence and a rationale. It
# places nothing, draws nothing, models no weld and reads no free text as a geometry: a recorded
# joint authorises no drawing. The project, the reviewer, the revision and the timestamp are all
# server-controlled; only the decision comes from the body.
# ======================================================================================
def _status_for_plate_joint_refusal(code: str) -> int:
    """The status a stated joint refusal is answered with, by the refusal's own code."""
    if code == "PLATE_JOINT_REFUSED_STORE_UNAVAILABLE":
        # The deployment cannot serve this yet — the table is not there. NOT the client's fault,
        # and NOT an empty history: 503, stated, rather than an unhandled 500 carrying the
        # database's own exception text.
        return 503
    if code in ("PLATE_JOINT_REFUSED_MEMBER_UNKNOWN",
                "PLATE_JOINT_REFUSED_DOCUMENT_NOT_OWNED"):
        return 404
    if code in ("PLATE_JOINT_REFUSED_STALE_REVISION",
                "PLATE_JOINT_REFUSED_DUPLICATE",
                "PLATE_JOINT_REFUSED_CLAIM"):
        return 409
    return 422


@app.post("/production/review/{project_id}/plate-joints",
          dependencies=[Depends(_signoff_gate("plate-joints", SIGNOFF_ROLES))])
def production_plate_joint_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about how ONE plate is joined to ONE carrier.

    Authorized before anything is read or written, from this request's own credential. Nothing
    below the route places a plate, draws a weld or decides a gate.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = record_plate_joint(project_id, reviewer=reviewer.user_id, body=body)
    except PlateJointRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_plate_joint_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "plate_mark": decision.get("plate_mark"),
        "carrier_mark": decision.get("carrier_mark"),
        "decision_kind": decision.get("decision_kind"),
        "joint_face_statement": decision.get("joint_face_statement"),
        "datum_statement": decision.get("datum_statement"),
        "datum_offset_mm": decision.get("datum_offset_mm"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "recorded_at": decision.get("recorded_at"),
    }


# ======================================================================================
# Milestone J63G2 (Stage 2B) — recording a human PLATE HOLE DATUM decision.
#
# One authenticated, project-authorized write: it records a reviewer's decision about WHERE a
# plate's hole chain is measured from and HOW the source's competing dimensions are read. It places
# no hole, builds no geometry, models no weld and reads no free text as a geometry. It does NOT
# resolve the 30/35 mm conflict against source evidence: no source chain is persisted, so the
# offset-membership and chain-closure checks belong to the later readiness stage, which refuses to
# apply a stored claim the source does not support. A recorded decision CLEARS NO GATE. The project,
# the reviewer, the revision and the timestamp are all server-controlled; only the decision comes
# from the body.
# ======================================================================================
def _status_for_plate_hole_datum_refusal(code: str) -> int:
    """The status a stated datum refusal is answered with, by the refusal's own code."""
    if code == "PLATE_HOLE_DATUM_REFUSED_STORE_UNAVAILABLE":
        # The deployment cannot serve this yet — the table is not there. NOT the client's fault,
        # and NOT an empty history: 503, stated, rather than an unhandled 500 carrying the
        # database's own exception text.
        return 503
    if code in ("PLATE_HOLE_DATUM_REFUSED_PLATE_UNKNOWN",
                "PLATE_HOLE_DATUM_REFUSED_DOCUMENT_NOT_OWNED"):
        return 404
    if code in ("PLATE_HOLE_DATUM_REFUSED_STALE_REVISION",
                "PLATE_HOLE_DATUM_REFUSED_DUPLICATE",
                "PLATE_HOLE_DATUM_REFUSED_CLAIM"):
        return 409
    return 422


@app.post("/production/review/{project_id}/plate-hole-data",
          dependencies=[Depends(_signoff_gate("plate-hole-data", SIGNOFF_ROLES))])
def production_plate_hole_datum_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about a plate's hole datum and dimension interpretation.

    Authorized before anything is read or written, from this request's own credential. Nothing below
    the route places a hole, draws a weld or decides a gate; a stored decision clears no gate in
    this stage.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = record_plate_hole_datum(project_id, reviewer=reviewer.user_id, body=body)
    except PlateHoleDatumRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_plate_hole_datum_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "plate_mark": decision.get("plate_mark"),
        "chain_axis": decision.get("chain_axis"),
        "decision_kind": decision.get("decision_kind"),
        "datum_end": decision.get("datum_end"),
        "dimension_interpretation": decision.get("dimension_interpretation"),
        "governing_offset_mm": decision.get("governing_offset_mm"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "recorded_at": decision.get("recorded_at"),
    }


# ======================================================================================
# Milestone J63G2 (Stage 3F) — recording a PLATE-HOLE SOURCE OBSERVATION.
#
# One authenticated, project-authorized write: it transcribes what a specific drawing page STATES
# about one plate's hole chain — the chain, its competing dimensions, and whether a datum end is
# stated. It decides no datum, approves nothing (the source's own issue status is recorded as a
# fact, and FOR_APPROVAL is never an approval), builds no geometry, places no hole and takes no gate
# decision. A correction is a NEW row at a HIGHER server-allocated revision. The project, the
# recorder, the revision and the timestamp are server-controlled; only the observation comes from
# the body.
# ======================================================================================
def _status_for_plate_hole_source_refusal(code: str) -> int:
    """The status a stated source-observation refusal is answered with, by the refusal's own code."""
    if code in ("PLATE_HOLE_SOURCE_REFUSED_STORE_UNAVAILABLE",
                "PLATE_HOLE_SOURCE_REFUSED_CLAIM_UNAVAILABLE"):
        # The deployment cannot serve this yet — the table is not there, or the claim service did
        # not answer. NOT the client's fault, and NOT an empty history or a busy project: 503.
        return 503
    if code in ("PLATE_HOLE_SOURCE_REFUSED_PLATE_UNKNOWN",
                "PLATE_HOLE_SOURCE_REFUSED_DOCUMENT_NOT_OWNED"):
        return 404
    if code in ("PLATE_HOLE_SOURCE_REFUSED_DUPLICATE",
                "PLATE_HOLE_SOURCE_REFUSED_CLAIM"):
        return 409
    return 422


@app.post("/production/review/{project_id}/plate-hole-source-evidence",
          dependencies=[Depends(_signoff_gate("plate-hole-source-evidence", SIGNOFF_ROLES))])
def production_plate_hole_source_observation(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE transcription of a drawing page's plate-hole evidence for one plate.

    Authorized before anything is read or written, from this request's own credential. Nothing below
    the route places a hole, decides a datum or takes a gate decision; a recorded observation clears
    no gate.
    """
    _authorized_project(project_id, reviewer)
    try:
        observation = record_source_observation(project_id, reviewer=reviewer.user_id, body=body)
    except PlateHoleSourceRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_plate_hole_source_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "plate_mark": observation.get("plate_mark"),
        "document_id": observation.get("document_id"),
        "page_number": observation.get("page_number"),
        "chain_axis": observation.get("chain_axis"),
        "evidence_revision": observation.get("evidence_revision"),
        "issue_status": observation.get("issue_status"),
        "recorded_by": observation.get("recorded_by"),
        "recorded_at": observation.get("recorded_at"),
    }


# ======================================================================================
# Milestone J63E2 — recording a human MEMBER PLACEMENT decision.
#
# One authenticated, project-authorized write: it records a reviewer's placement for one member
# — a position in a frame the reviewer DECLARES, or an explicit statement that it could not be
# resolved. It infers no coordinate from a drawing, builds no geometry, imports no CAD, sets no
# status and takes no gate decision: recording a placement changes no gate outcome, and 7Q,
# 7AA and every downstream gate re-decide exactly as before. The project, the reviewer, the
# revision and the timestamp are all server-controlled; only the decision comes from the body.
# ======================================================================================
def _status_for_member_position_refusal(code: str) -> int:
    """The status a stated placement refusal is answered with, by the refusal's own code."""
    if code in ("MEMBER_POSITION_REFUSED_MEMBER_UNKNOWN",
                "MEMBER_POSITION_REFUSED_DOCUMENT_NOT_OWNED",
                "MEMBER_POSITION_REFUSED_FRAME_NOT_OWNED"):
        return 404
    if code in ("MEMBER_POSITION_REFUSED_STALE_REVISION",
                "MEMBER_POSITION_REFUSED_DUPLICATE",
                "MEMBER_POSITION_REFUSED_CLAIM"):
        return 409
    return 422


@app.post("/production/review/{project_id}/positions",
          dependencies=[Depends(_signoff_gate("positions", SIGNOFF_ROLES))])
def production_member_position_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer placement decision for ONE member.

    Authorized before anything is read or written, from this request's own credential. Each
    refusal is answered with its own code so a caller can branch on it. Nothing below the route
    decides a gate, a placement or a status.
    """
    _authorized_project(project_id, reviewer)
    try:
        decision = record_member_position(project_id, reviewer=reviewer.user_id, body=body)
    except MemberPositionRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_member_position_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "member_mark": decision.get("member_mark"),
        "decision_state": decision.get("decision_state"),
        "frame_id": decision.get("frame_id"),
        "reviewer": decision.get("reviewer"),
        "review_revision": decision.get("review_revision"),
        "recorded_at": decision.get("recorded_at"),
    }


# ======================================================================================
# Milestone J63E6 — the project COORDINATE FRAME: one declaration, and its invalidation.
#
# DECLARE records the ONE frame every supplied placement is expressed in — origin, the three
# axes, and the fixed mm/degrees/right-handed convention. It is a HUMAN DECLARATION, not
# engineering approval: nothing verifies it against the drawing's datum. INVALIDATE retires the
# frame in force with a mandatory rationale and an append-only record; every placement
# referencing it is then excluded from reconstruction, never rewritten or converted. The
# single-current-frame guarantee is the database's (a partial unique index), not this route's.
# ======================================================================================
def _status_for_frame_refusal(code: str) -> int:
    """The status a stated frame refusal is answered with, by the refusal's own code."""
    if code in ("FRAME_REFUSED_DOCUMENT_NOT_OWNED",):
        return 404
    if code in ("FRAME_REFUSED_ALREADY_CURRENT", "FRAME_REFUSED_STALE_REVISION",
                "FRAME_REFUSED_CLAIM", "FRAME_INVALIDATION_REFUSED_NOT_CURRENT",
                "FRAME_INVALIDATION_REFUSED_DUPLICATE"):
        return 409
    return 422


@app.post("/production/review/{project_id}/coordinate-frames",
          dependencies=[Depends(_signoff_gate("coordinate-frames", SIGNOFF_ROLES))])
def production_declare_coordinate_frame(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Declares ONE project coordinate frame, or states why it is refused.

    Authorized before anything is read or written, from this request's own credential. The
    frame records what a human declared; it makes no claim of engineering verification.
    """
    _authorized_project(project_id, reviewer)
    try:
        frame = declare_project_frame(project_id, reviewer=reviewer.user_id, body=body)
    except FrameRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_frame_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "frame_id": frame.get("id"),
        "frame_revision": frame.get("frame_revision"),
        "name": frame.get("name"),
        "units": frame.get("units"),
        "rotation_units": frame.get("rotation_units"),
        "handedness": frame.get("handedness"),
        "declared_by": frame.get("declared_by"),
        "current": frame.get("current"),
    }


@app.post("/production/review/{project_id}/coordinate-frame-invalidations",
          dependencies=[Depends(_signoff_gate("coordinate-frame-invalidations", SIGNOFF_ROLES))])
def production_invalidate_coordinate_frame(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Invalidates the frame in force, with an append-only record and a mandatory rationale.

    Every placement referencing the frame is excluded from reconstruction afterwards. No
    placement is rewritten, converted or deleted.
    """
    _authorized_project(project_id, reviewer)
    try:
        invalidation = invalidate_project_frame(
            project_id, reviewer=reviewer.user_id, body=body,
        )
    except FrameRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_frame_refusal(refused.code),
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    return {
        "frame_id": invalidation.get("frame_id"),
        "invalidated_by": invalidation.get("invalidated_by"),
        "invalidated_at": invalidation.get("invalidated_at"),
    }


# ======================================================================================
# Milestone J47 — the production review resolution route.
#
# The FIRST route in this application that performs a real production write: it records
# a human review, may generate and durably store a fabrication drawing, and may point a
# project at it. Everything it composes already existed — J44's claim, J46's resumption,
# 7AJ's resolver (which itself runs 7AC/7AD/7AA/7Z/7AE/7AF/7AG), J45's storage, J22's
# persistence — and this route invents no gate, no status and no second authority.
#
# WHAT THE CLIENT MAY NOT SAY. The body is `{"expected_revision": int, "resolutions":
# [...]}` and nothing else. The project comes from the URL and is authorized against this
# request's own token; the connection, the reviewer, the claim, the artifact's location
# and every decision/status come from server-controlled state. A body naming any of them
# is REFUSED rather than quietly corrected, which is why the parser is the first thing
# that runs and why its refusals are 422 rather than ignored.
# ======================================================================================
def _route_refusal_detail(code: str, statement: str, **extra) -> dict:
    """One refusal, in the shape the other production routes already use."""
    detail = {"refusal": code, "reason": statement}
    detail.update(extra)
    return detail


def _status_for_route_refusal(refused: ResolutionRouteRefused) -> int:
    """The status a stated route refusal is answered with.

    A refusal whose cause is the ADDRESSED THING NOT EXISTING is 404; one whose cause is
    the project's CURRENT STATE is 409; one whose cause is this deployment or the store
    failing is 500. The mapping is by the refusal's own code, so a caller can branch on
    the code and the status never disagrees with it.
    """
    if refused.code in (
        RESOLUTION_REFUSED_PROJECT_UNKNOWN,
        RESOLUTION_REFUSED_NO_SUCH_CONNECTION,
    ):
        return 404
    # A declared scope or a supplied source-evidence claim that does not match this
    # project's own workflow is a CALLER-CLAIM error (422), never a 500 and never a
    # silent widening to the whole project.
    if refused.code in (
        RESOLUTION_REFUSED_PACKAGE_SCOPE,
        RESOLUTION_REFUSED_SOURCE_EVIDENCE,
        # M5A/M8B — a request that names a reviewed call-out/placement but carries no task
        # to record it against, or answers the same task twice, is a caller-claim error.
        RESOLUTION_REFUSED_BOLT_CALLOUT,
        RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
        # M8G — the caller named an assembly its own evidence does not place these
        # components in; a caller-claim error, not a project-state conflict.
        RESOLUTION_REFUSED_COMPONENT_PLACEMENT_MEMBERSHIP,
    ):
        return 422
    if refused.code in (
        RESOLUTION_REFUSED_NO_REVIEW_LAYER,
        RESOLUTION_REFUSED_CONCURRENT_REVISION,
        # STAGE 7J-E — a location answer that does not name the CURRENT frame is a refusal
        # about the project's STATE, exactly like a concurrent revision: 409, never 500. The
        # fall-through below stays 500, so an unclassified fault is NOT reclassified as a
        # client conflict.
        RESOLUTION_REFUSED_LOCATION_FRAME,
        # M59 — a placement answer whose frame is not the project's current frame is the
        # same project-state refusal as a stale location frame: 409, never 500.
        RESOLUTION_REFUSED_ATTACHMENT_PLACEMENT_FRAME,
        # M8D — a component placement answer whose frame is not the project's current frame
        # is the same project-state refusal: 409, never 500.
        RESOLUTION_REFUSED_COMPONENT_PLACEMENT_FRAME,
        # STAGE 7L-R — an assembly the reviewer NAMED whose schedule this project's recorded
        # evidence cannot compose. A refusal about the project's STATE, like a concurrent
        # revision: 409, never 500, and never an empty schedule presented as one.
        RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE,
        # M67H — a project with several review instances and no named one is a
        # project-state conflict: name the document/review instance and retry.
        RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS,
    ):
        return 409
    return 500


@app.post("/production/review/{project_id}/connections/{package_id}/resolve")
def production_connection_resolve(
    project_id: str,
    package_id: str,
    body: dict = Body(...),
    document_id: str | None = Query(default=None),
    reviewer=Depends(require_reviewer),
    _signoff: None = Depends(_signoff_gate("connections/{package_id}/resolve", RESOLVE_ROLES)),
):
    """Records one human review of one connection, and delivers what it earns.

    The order is the safety property, and it is J47's own: authenticate, authorize, read
    the request, validate the artifact working directory, take the project claim, resume
    the workflow, validate the tasks belong to this connection, resolve, then — for an
    AUTO outcome whose artifact genuinely verified — store the artifact durably, record
    the revision, point the project at it, and release the claim.

    For a SINGLE-connection AUTO outcome, the same request also composes the accepted
    7AQ/7AR fabrication package (including any requested single-part sheets) and uploads
    its packaged drawings through the existing PDF storage path. The additive `package`
    response states the package and delivery status, the manifest, durable paths and
    hashes, and why no package was composed when the conditions were not met.

    A generation, verification, upload, pointer or package failure is not an HTTP error:
    the review happened, the revision is recorded, and what did not happen is named in
    `failures` or `package`. What IS an HTTP error is a request that never became a
    review — a caller who is not identified, named a project that is not there, named
    something that is not there, held a stale revision, or lost the claim to another
    reviewer. Ownership of the project is not required: M1.1.1 admits every authenticated
    workspace member, while the reviewer recorded is always the token's own subject.

    `durable_artifact_path` is the Storage identity of an artifact that was stored, and
    is stated even when a later step failed, so a caller learns of a stored-but-unpointed
    artifact rather than assuming nothing was written. No local path is ever returned.
    """
    # AUTHORIZATION before anything is read, from this request's own credential.
    project = _authorized_project(project_id, reviewer)
    binding = _bound_review(project_id, project, reviewer)
    # M1.1.1 — a resolve can WRITE artifacts and pointers, and every one of them lives
    # under the project's RECORDED owner namespace. A project that records no owner has
    # no such namespace, and the caller's id is never substituted: this is a conflict
    # with the project's record, refused before any claim or side effect.
    storage_owner_id = project.get("user_id")
    if not isinstance(storage_owner_id, str) or not storage_owner_id.strip():
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(
                "RESOLUTION_REFUSED_PROJECT_OWNER_UNKNOWN",
                "this project records no owner, so it has no storage namespace this route "
                "may write under; the caller's own id is never substituted.",
            ),
        )
    # The document scope, checked against this project's own documents before any side
    # effect — so a document that is not this project's is refused while nothing has been
    # claimed, resumed or resolved.
    document_id = _review_document_scope(project_id, document_id)
    # STAGE 51K6 — the document row's own identity, read at the same boundary and
    # carried into the resolution so the stage binding is checked against the page
    # count, hash, revision and drawings the decision actually used.
    document_identity = _review_document_identity_for(project_id, document_id)

    # The request body, before any side effect. A malformed request is malformed
    # whatever this deployment's configuration is, so it is answered as itself rather
    # than as whichever deployment problem would have been found first.
    try:
        request = parse_resolution_request(body)
    except ResolutionInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    try:
        outcome = resolve_production_connection(
            binding=binding,
            package_id=package_id,
            request=request,
            # The SAME document scope the review was read under, so a connection is never
            # resolved against a project-wide reconstruction the review did not use.
            document_id=document_id,
            # STAGE 51K6 — the authoritative row identity of that same document.
            document_identity=document_identity,
        )
    except ClaimRefused as refused:
        # J44's refusal already carries when the lease ends, so a caller learns when the
        # project becomes reviewable again without learning WHO holds it. The holder is
        # never named here, and nothing in this route could name it: no claim holder is
        # read, held or logged.
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(
                refused.code, refused.statement, lease_expires_at=refused.lease_expires_at,
            ),
        )
    except ResolutionTaskRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    except ResumptionRefused as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    except ResolutionRouteRefused as refused:
        raise HTTPException(
            status_code=_status_for_route_refusal(refused),
            detail=_route_refusal_detail(
                refused.code,
                refused.statement,
                durable_artifact_path=refused.durable_artifact_path,
            ),
        )
    except UnknownProjectPackageError as refused:
        raise HTTPException(
            status_code=404,
            detail=_route_refusal_detail("UNKNOWN_PROJECT_PACKAGE", str(refused)),
        )
    except (
        StaleProjectWorkflowError,
        ConnectionAlreadyProcessedError,
        CrossProjectResolutionError,
    ) as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(type(refused).__name__, str(refused)),
        )
    except WorkflowStageFailureError as refused:
        raise HTTPException(
            status_code=500,
            detail=_route_refusal_detail(type(refused).__name__, str(refused)),
        )
    except ArtifactRefused as refused:
        # J45 refused before storing anything OR refused the working directory. Both are
        # this deployment's condition rather than this caller's, and both are answered
        # without pretending any artifact exists.
        raise HTTPException(
            status_code=500,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except ValueError as refused:
        # The existing exception-resolution contract refused an answer against its task —
        # an answer type it does not carry, a task it does not hold, an answer already
        # decided. It raises plain ValueError rather than a named type, and everything
        # that could mean is the CALLER's to fix, so it is 422. Every refusal type above
        # is itself a ValueError, which is why this clause is last and why that ordering
        # is load-bearing rather than stylistic.
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail("RESOLUTION_REFUSED_BY_THE_CONTRACT", str(refused)),
        )

    return outcome.to_response()


# ======================================================================================
# Milestone J50 — the production review baseline-opening route.
#
# The SECOND route in this application that performs a production write, and the smallest
# one it could be: it records the reconstruction's own revision-0 baseline and nothing
# else. J48 established that a project's first recorded revision is 0 and that J22's
# writer accepts it; J49 established that no production caller recorded it, and that
# without it a review cannot start at all — J22's builder derives `expected = 0` from an
# empty chain while the first human resolution is already revision 1, so the baseline can
# never be a side effect of a resolution. This route is the explicit operation J49
# designed.
#
# NO CLAIM AND NO WORKING DIRECTORY. J44's claim is a liveness device, not the correctness
# barrier — that is J22's advisory-locked append-only write — and an open generates no
# artifact, so `require_artifact_working_directory` is not called and `ARTIFACT_WORKING_DIR`
# need not be set for a review to be opened.
#
# WHAT THE CLIENT MAY NOT SAY. Nothing. The body is empty; a body naming a field at all is
# refused. The project comes from the URL, the reviewer from the access token, the revision
# from the reconstruction and the evidence from the project's own persisted rows.
# ======================================================================================
def _status_for_opening_refusal(refused: OpeningRefused) -> int:
    """The status an opening refusal is answered with.

    A refusal whose cause is the ADDRESSED THING NOT EXISTING is 404; one whose cause is
    this deployment or the store failing is 500. The mapping is by the refusal's own code,
    so a caller can branch on the code and the status never disagrees with it.
    """
    if refused.code == OPENING_REFUSED_PROJECT_UNKNOWN:
        return 404
    return 500


def _status_for_instance_refusal(refused: ReviewInstanceRefused) -> int:
    """The status a review-instance refusal is answered with, by the refusal's own code.

    Every code here is a state of the PROJECT — which evidence picture is meant, or that a
    chain's picture was never stated — and a state of the project is a conflict with the
    request rather than a fault, so it is 409. The one exception is the registry not being
    present in this deployment at all: nothing about the project was asked, the deployment is
    what cannot answer, and that is 503.
    """
    if refused.code == REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE:
        return 503
    return 409


@app.post("/production/review/{project_id}/open")
def production_review_open(
    project_id: str,
    body: object = Body(default=None),
    reviewer=Depends(require_reviewer),
):
    """Opens one authorized project's review by recording its revision-0 baseline.

    The order is small and it is the whole of the operation: authenticate, authorize,
    read the request, then — only when the project has recorded NOTHING — reconstruct the
    workflow, record its revision-0 baseline through J22 and read that baseline back.

    It is idempotent: a project whose review is already open is reported as it is, with no
    reconstruction, no write and no revision consumed. It generates nothing, verifies
    nothing, uploads nothing, points at nothing, resolves nothing and dispatches nothing,
    and it takes no claim and needs no artifact working directory.

    A caller who is not identified (401), names a project that is not there (404), or sends
    a body carrying any field other than the optional `document_id` (422), never reaches the
    store. A caller does not have to own the project: M1.1.1 admits every authenticated
    workspace member. A baseline that J22 refuses is not reported as an open review.

    `document_id` (Milestone J61) is OPTIONAL and says which of the project's source
    documents this review is about. Omitting it is the ordinary request and resolves exactly
    as it did before this field existed — a project with one readable document is opened
    without naming it. It is never inferred from the URL, the token, the drawing set or the
    project's other rows: a project with several readable documents and no `document_id`
    named is refused by the reconstruction rather than guessed at.
    """
    # AUTHORIZATION before anything is read, from this request's own credential.
    project = _authorized_project(project_id, reviewer)
    binding = _bound_review(project_id, project, reviewer)

    # The request body, before any state is read or written. The only thing an opening
    # request may carry is the document it is about; everything else is the caller's
    # mistake to be told about rather than one to interpret.
    try:
        document_id = parse_opening_request(body)
    except OpeningInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    try:
        opening = open_project_review(binding=binding, document_id=document_id)
    except OpeningRefused as refused:
        raise HTTPException(
            status_code=_status_for_opening_refusal(refused),
            detail=_route_refusal_detail(
                refused.code, refused.statement, baseline_recorded=refused.baseline_recorded,
            ),
        )
    except ResumptionRefused as refused:
        # J46's own refusal, propagating unchanged: the persisted chain cannot be read, or
        # the reconstruction is not at the revision an open requires. It is the project's
        # state rather than this request's shape, so it is a conflict.
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.detail),
        )
    except ReviewInstanceRefused as refused:
        # Stage 7V's own refusal, propagating unchanged: the project's registry does not state
        # which evidence picture this open is about. It is the project's state, not a fault and
        # not this request's shape — and where the registry is absent altogether the mapping
        # says so with 503 rather than pretending the project holds nothing.
        raise HTTPException(
            status_code=_status_for_instance_refusal(refused),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    return opening.to_response()


@app.post("/production/review/{project_id}/document-role")
def production_document_role(
    project_id: str,
    body: object = Body(default=None),
    reviewer=Depends(require_reviewer),
):
    """Records the role a human ASSERTS for one of this project's own documents.

    The order is the whole of the operation: authenticate, authorize, read the request,
    then — only for a document THIS project keeps — write the asserted role and report what
    the store says it now holds.

    The role is an assertion and never an inference. Nothing here reads a file, a filename,
    an extension, a page count, a path, a drawing number or any model output, and nothing
    this route writes is later used to choose a source: extraction, continuation, retry,
    reconstruction and opening are unchanged by a role, and J63A's ambiguity rule still
    refuses an unaddressed extraction on a multi-document project whatever roles its
    documents carry.

    A caller who is not identified (401), names a project that is not there (404), sends a
    body that names no document or no role, names a field this boundary never takes, or
    asserts a role outside the stored vocabulary (422), or addresses a document that is not
    one of this project's own (409), reaches no write. Any authenticated workspace member
    may assert a role: M1.1.1 does not require the caller to own the project, and the
    reviewer recorded is the token's own subject.
    Re-asserting the role a document already holds writes nothing at all.

    The vocabulary is the one J61's schema already stores and enforces — no column, no value
    and no migration is added by this route, and a role the database would refuse to store
    is refused here first.
    """
    # AUTHORIZATION before anything is read, from this request's own credential.
    _authorized_project(project_id, reviewer)

    try:
        request = parse_document_role_request(body)
    except DocumentRoleInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    try:
        assertion = assert_document_role(
            project_id, document_id=request.document_id, role=request.role,
        )
    except DocumentRoleInputRefused as refused:
        # The vocabulary rule, stated at the second boundary as well. Unreachable through
        # this route — the parser above refused the same value first — and kept because the
        # rule has to hold for every caller of the operation, not only for this one.
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except DocumentRoleRefused as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    return assertion.to_response()


@app.post("/production/review/{project_id}/documents/{document_id}/selected-drawing")
def production_document_selected_drawing(
    project_id: str,
    document_id: str,
    body: object = Body(default=None),
    reviewer=Depends(require_reviewer),
):
    """Records which ONE extraction lineage a document is reviewed from.

    Milestone L19. The order is the whole of the operation: authenticate, authorize, read
    the request, then — only for a drawing that is THIS document's, in THIS project, and
    that carries a persisted reading — write the selection and report what the store says
    it now holds.

    It is a SELECTION and never an inference. Nothing here reads a timestamp, a run status,
    a page count, a member count, a model name or any model output, and nothing here chooses
    between lineages: a caller that names no drawing is refused rather than given one, and a
    drawing this document does not own is refused rather than substituted. The rule that a
    document with several readings and no selection refuses to reconstruct is UNCHANGED by
    this route — this route is how a human answers that refusal, and it is the only way.

    A caller who is not identified (401), names a project that is not there (404), sends a
    body naming no drawing or naming a field this boundary never takes (422), or addresses a
    document or drawing that is not this project's own, or a drawing that is another
    document's, or a drawing with no persisted reading (409), reaches no write. Any
    authenticated workspace member may select a drawing: project ownership is not required
    under M1.1.1, and the reviewer recorded is the token's own subject.

    No review is opened, no revision is recorded, no claim is taken and no artifact is
    produced. A selection makes a reconstruction possible; it performs none.
    """
    # AUTHORIZATION before anything is read, from this request's own credential.
    _authorized_project(project_id, reviewer)

    try:
        drawing_id = parse_lineage_selection_request(body)
    except DocumentLineageInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    try:
        selection = select_document_lineage(
            project_id=project_id, document_id=document_id, drawing_id=drawing_id,
        )
    except DocumentLineageInputRefused as refused:
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except DocumentLineageRefused as refused:
        raise HTTPException(
            status_code=409,
            detail=_route_refusal_detail(refused.code, refused.statement),
        )

    return selection



# ======================================================================================
# STAGE 8J — RECORDING A COEXISTENCE DECISION.
#
# One authenticated, project-authorized write: a reviewer's own answer to "may this document's
# review exist BESIDE the legacy chain?". It opens nothing and re-decides nothing — the rules of
# the history are the DATABASE's, and the eligibility rules are the service's.
# ======================================================================================
COEXISTENCE_DECISION_FIELDS = (
    "legacy_instance_id", "document_id", "decision_kind", "rationale", "supersedes_id",
)
COEXISTENCE_DECISION_REQUIRED = ("legacy_instance_id", "document_id", "decision_kind", "rationale")
COEXISTENCE_RESPONSE_FIELDS = (
    "id", "project_id", "legacy_instance_id", "document_id", "decision_kind",
    "rationale", "reviewer", "recorded_at", "supersedes_id",
)
COEXISTENCE_INPUT_REFUSED = "COEXISTENCE_DECISION_INPUT_REFUSED"


def _coexistence_request(body) -> dict:
    """The request's own arguments from the body, or refuse it.

    `reviewer` is NOT a request field, and it is refused rather than ignored: a field silently
    dropped would leave the caller believing it had been honoured, and one honoured would put an
    unauthenticated name into the record of who decided.
    """
    def refuse(reason: str):
        raise HTTPException(
            status_code=422,
            detail=_route_refusal_detail(COEXISTENCE_INPUT_REFUSED, reason),
        )

    if not isinstance(body, dict):
        refuse(f"the request body is {type(body).__name__} rather than an object")
    if "reviewer" in body:
        refuse("reviewer is supplied by the verified credential and is not a request field")
    unknown = sorted(set(body) - set(COEXISTENCE_DECISION_FIELDS))
    if unknown:
        refuse(f"unknown request field(s): {unknown}")
    missing = [name for name in COEXISTENCE_DECISION_REQUIRED if name not in body]
    if missing:
        refuse(f"missing required field(s): {missing}")
    arguments = {}
    for name in COEXISTENCE_DECISION_REQUIRED:
        value = body[name]
        if not isinstance(value, str) or not value.strip():
            refuse(f"{name} must be a non-empty string")
        arguments[name] = value
    if body.get("supersedes_id") is not None:
        if not isinstance(body["supersedes_id"], str) or not body["supersedes_id"].strip():
            refuse("supersedes_id must be a non-empty string, or absent")
        arguments["supersedes_id"] = body["supersedes_id"]
    if arguments["decision_kind"] not in DECISION_KINDS:
        refuse(f"decision_kind must be one of {list(DECISION_KINDS)}")
    return arguments


def _status_for_coexistence_refusal(refused: CoexistenceRefused) -> int:
    """The status the DATABASE's own refusal is answered with, by its code.

    A store that is not in this deployment is 503 — the deployment cannot serve this, which is
    not a conflict with the request. A document this project does not have is 404: the addressed
    thing does not exist here. Everything else is a state of the project's recorded history —
    a duplicate initial decision, a supersession of something that is not the current head —
    so it is 409.
    """
    if refused.code == COEXISTENCE_STORE_UNAVAILABLE:
        return 503
    if refused.code in ("COEXISTENCE_REFUSED_DOCUMENT_UNKNOWN",
                        "COEXISTENCE_REFUSED_DOCUMENT_NOT_OF_PROJECT"):
        return 404
    return 409


@app.post("/production/review/{project_id}/coexistence-decisions",
          dependencies=[Depends(_signoff_gate("coexistence-decisions", SIGNOFF_ROLES))])
def production_coexistence_decision(
    project_id: str,
    body: dict = Body(...),
    reviewer=Depends(require_reviewer),
):
    """Records ONE reviewer decision about whether ONE document's review may exist BESIDE its
    project's legacy review chain.

    Authorized before anything is read or written, from this request's own credential. The
    reviewer recorded is the identity behind that credential — never a field of the body. The
    refusal vocabulary is this route's own where the state is this route's, and the domain's
    where it is the domain's, and every refusal is answered with its code.
    """
    _authorized_project(project_id, reviewer)
    arguments = _coexistence_request(body)
    try:
        decision = record_reviewer_coexistence_decision(
            project_id, reviewer=reviewer.user_id, **arguments,
        )
    except ReviewInstanceRefused as refused:
        # The registry's own vocabulary — an ineligible or ambiguous legacy instance, a document
        # that already has one, or a registry that cannot be read — answered with the mapping
        # that vocabulary already has.
        raise HTTPException(
            status_code=_status_for_instance_refusal(refused),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    except CoexistenceRefused as refused:
        raise HTTPException(
            status_code=_status_for_coexistence_refusal(refused),
            detail=_route_refusal_detail(refused.code, refused.statement),
        )
    return {field: decision.get(field) for field in COEXISTENCE_RESPONSE_FIELDS}
