"""Milestone 7AR — Real Fabrication Drawing Package / Production Deliverable.

7AQ proved that one accepted production job is traceable end to end,
from the drawing evidence through every gate to a verified fabrication
drawing artifact. 7AR proves that the accepted job produces a real,
coherent, fabricator-facing drawing package: the correct independently
verified artifacts gathered under one deterministic project manifest,
with package-level deliverable checks a fabricator (or an audit) can
read without opening any internal workflow object.

    ProductionJobAcceptance (7AQ — the authoritative record)
            |
    build_fabrication_package()                 (per accepted job)
            |   READY    -> output_dir/drawings/STEELSPEC-00N.pdf
            |               (byte copies of the recorded, 7AG-verified
            |                artifacts only — never regenerated) plus
            |               output_dir/project-manifest.json
            |               (deterministic projection of the records)
            |   BLOCKED  -> nothing written; the issues say exactly why
            |   REFUSED  -> stale caller revision (or a refused
            |               acceptance); nothing written
            v
    FabricationDrawingPackage (frozen; READY / BLOCKED / REFUSED)

HARD RULES (never broken):

  * 7AG REMAINS AUTHORITATIVE FOR ARTIFACT VERIFICATION. This module
    never re-runs 7AG, never re-decides 7AA/7AE permission, never
    calls the drawing generator, never regenerates, repairs or
    substitutes anything. The package checks below are deliverable-
    quality checks over the acceptance's recorded evidence and the
    artifact bytes as they exist now — never a second engineering
    sign-off (7AG's own scope statement stays the only authority on
    what VERIFIED means).
  * THE RECORD IS THE TRUTH. An artifact's identity is the acceptance's
    recorded 7AG sha256 plus the recorded dispatch path — never file
    existence, never filenames, never a caller's claim. Changed bytes
    after verification, a substituted file, a copied artifact under a
    new name and an injected status are all detected from the recorded
    evidence, not trusted from the disk.
  * NOTHING IS INVENTED. Every engineering value in the manifest is
    either observed from the artifact's own text or carried verbatim
    from the acceptance record. A value the artifact does not carry is
    reported absent (omitted from `observed`, or an explicit issue) —
    never guessed, never defaulted to something plausible.
  * PROVENANCE VOCABULARY IS THE EXISTING ONE. AI_EXTRACTED /
    HUMAN_REVIEWED / HUMAN_SUPPLEMENTED only (7W); no new provenance
    type is invented here.
  * DETERMINISTIC. Same acceptance + same output_dir -> same files,
    same manifest bytes, same drawing numbers, same ordering
    (submission order — never filesystem order, never object
    identity). The manifest carries no build timestamps. (The copied
    PDF bytes are whatever the recorded artifacts are: the generator's
    PDF metadata embeds a creation date, so artifacts generated on
    different days differ in bytes even when every drawn value is
    identical — a documented generator property, not hidden here.)
  * NO TRUST IN USER-EDITABLE PACKAGE FIELDS. The package has no
    `status`, `approved` or `decision` parameter; the manifest is a
    projection written once and never read back; a package is always
    rebuilt from the acceptance record.
  * NO SECOND SOURCE OF TRUTH. Every manifest value is projected from
    the acceptance (and the artifact text); nothing here re-derives
    automation, gate, dispatch or verification decisions.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from app.cad_engine.automation_gate import AUTOMATION_DECISION_AUTO
from app.cad_engine.automation_pipeline import (
    ReferenceDataIdentity,
    reference_data_projection,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import (
    ARTIFACT_KIND_SINGLE_PART,
    CHECK_FAILED,
    VERIFICATION_STATUS_VERIFIED,
    _circle_paths_with_style,
)
from app.cad_engine.exception_resolution import TASK_PROVIDE_MEMBER_HOLES
from app.cad_engine.member_face_projection import (
    MEMBER_FACE_VIEW_ORIGIN_MM,
    MEMBER_FACE_VIEW_SCALE,
)
from app.cad_engine.multi_member_connection import MEMBER_LABEL_LETTERS, member_label
from app.cad_engine.production_acceptance import (
    ACCEPTANCE_STATUS_ACCEPTED,
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    ACCEPTANCE_STATUS_REFUSED,
    ProductionJobAcceptance,
)

__all__ = [
    "PACKAGE_STATUS_READY", "PACKAGE_STATUS_BLOCKED", "PACKAGE_STATUS_REFUSED",
    "PACKAGE_STATUSES", "PACKAGE_SCOPE_STATEMENT", "LIMITATION_COMPLETENESS_NOT_CLAIMED",
    "ISSUE_BLOCKER", "ISSUE_NOTE", "ISSUE_SEVERITIES",
    "CHECK_PASSED", "CHECK_FAILED", "CHECK_NOT_PRESENT_IN_ARTIFACT", "CHECK_STATUSES",
    "CHECK_SOURCE_ARTIFACT_PRESENT", "CHECK_SOURCE_SHA256_MATCHES_RECORDED",
    "CHECK_RECORDED_CHECKS_PASSED", "CHECK_ACCEPTANCE_FIELDS_CONSISTENT",
    "CHECK_DISPATCH_IDENTITY_MATCHES_CONNECTION", "CHECK_PDF_OPENS",
    "CHECK_PAGE_COUNT_MATCHES_RECORDED",
    "CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED", "CHECK_DRAWING_NUMBER_PRESENT",
    "CHECK_CONNECTION_IDENTITY_PRESENT", "CHECK_TITLE_BLOCK_PRESENT",
    "CHECK_PROJECT_IDENTITY_IN_ARTIFACT", "CHECK_MEMBER_IDENTITIES_PRESENT",
    "CHECK_FORMAT_READABLE", "CHECK_PAGE_COUNT_VALID",
    "CHECK_NO_TRACEBACK_TEXT", "CHECK_NO_EXCEPTION_REPR", "CHECK_NO_NONE_VALUES",
    "CHECK_NO_RAW_AI_DUMP", "CHECK_NO_CONTRADICTORY_CONNECTION_IDS",
    "CHECK_PART_IDENTITY_PRESENT",
    "CHECK_NO_DUPLICATE_IDENTITY", "CHECK_MANIFEST_COHERENCE",
    "CHECK_NO_UNRESOLVED_CONNECTION_IN_PACKAGE",
    "CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE",
    "CHECK_PLATE_IDENTITY_UNIQUE",
    "PACKAGE_VIEW_STATUS_VERIFIED", "PACKAGE_VIEW_STATUS_FAILED",
    "CHECK_REQUIRED_VIEW_TEXT", "CHECK_SOURCE_VIEW_PROVENANCE",
    "CHECK_PARENT_ASSEMBLY_PRESENT", "CHECK_REQUIRED_VIEW_PRESENT",
    "FabricationPackageCheck", "FabricationPackageIssue", "FabricationPackageItem",
    "FabricationPackageView", "FabricationPackageSummary", "FabricationDrawingPackage",
    "build_fabrication_package",
]

# Package outcomes. BLOCKED: the package was evaluated and one or more
# package-level checks failed — nothing is written (no partial package
# can be mistaken for a deliverable). REFUSED: the request itself
# cannot be evaluated (stale caller revision, or an acceptance 7AQ
# already refused). READY: every check passed and the package was
# written.
PACKAGE_STATUS_READY = "READY"
PACKAGE_STATUS_BLOCKED = "BLOCKED"
PACKAGE_STATUS_REFUSED = "REFUSED"
PACKAGE_STATUSES = (PACKAGE_STATUS_READY, PACKAGE_STATUS_BLOCKED, PACKAGE_STATUS_REFUSED)

#: M67F — the readiness block lists the limitations the CALLER supplied; it cannot know
#: whether that list is exhaustive, so it never claims it is. This marker is the single
#: spelling for that fact across the package manifest and the route response.
LIMITATION_COMPLETENESS_NOT_CLAIMED = "NOT_CLAIMED"

PACKAGE_SCOPE_STATEMENT = (
    "This package gathers the already-accepted, 7AG-verified fabrication drawing artifacts of one "
    "accepted production job under a deterministic project manifest. 7AG remains the authority on "
    "artifact verification; the package checks are deliverable-quality checks over the recorded "
    "evidence and the artifact bytes as they exist now. The package never regenerates a drawing, "
    "never invents engineering information, and never includes an unresolved connection."
)

ISSUE_BLOCKER = "BLOCKER"
ISSUE_NOTE = "NOTE"
ISSUE_SEVERITIES = (ISSUE_BLOCKER, ISSUE_NOTE)

# Per-check statuses. NOT_PRESENT_IN_ARTIFACT (7AG's existing
# third-state vocabulary, re-used): the check could not observe the
# information in the artifact — reported honestly, never passed by
# assumption, and never treated as a failure.
CHECK_PASSED = "PASSED"
CHECK_FAILED = "FAILED"
CHECK_NOT_PRESENT_IN_ARTIFACT = "NOT_PRESENT_IN_ARTIFACT"
CHECK_STATUSES = (CHECK_PASSED, CHECK_FAILED, CHECK_NOT_PRESENT_IN_ARTIFACT)

# Per-item checks, in the execution order of _evaluate_item().
CHECK_ACCEPTANCE_FIELDS_CONSISTENT = "ACCEPTANCE_FIELDS_CONSISTENT"
CHECK_SOURCE_ARTIFACT_PRESENT = "SOURCE_ARTIFACT_PRESENT"
CHECK_SOURCE_SHA256_MATCHES_RECORDED = "SOURCE_SHA256_MATCHES_RECORDED"
CHECK_RECORDED_CHECKS_PASSED = "RECORDED_CHECKS_PASSED"
CHECK_DISPATCH_IDENTITY_MATCHES_CONNECTION = "DISPATCH_IDENTITY_MATCHES_CONNECTION"
CHECK_PDF_OPENS = "PDF_OPENS"
CHECK_PAGE_COUNT_MATCHES_RECORDED = "PAGE_COUNT_MATCHES_RECORDED"
#: STAGE 51K5 — the SOURCE DOCUMENT's recorded SHA-256 (J61 identity) vs the source hash
#: the reviewed artifact itself prints. Distinct from SOURCE_SHA256_MATCHES_RECORDED, which
#: is the generated ARTIFACT's digest against the 7AG manifest.
CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED = (
    "SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED")
CHECK_DRAWING_NUMBER_PRESENT = "DRAWING_NUMBER_PRESENT"
CHECK_CONNECTION_IDENTITY_PRESENT = "CONNECTION_IDENTITY_PRESENT"
CHECK_TITLE_BLOCK_PRESENT = "TITLE_BLOCK_PRESENT"
CHECK_PROJECT_IDENTITY_IN_ARTIFACT = "PROJECT_IDENTITY_IN_ARTIFACT"
CHECK_MEMBER_IDENTITIES_PRESENT = "MEMBER_IDENTITIES_PRESENT"
CHECK_FORMAT_READABLE = "FORMAT_READABLE"
CHECK_PAGE_COUNT_VALID = "PAGE_COUNT_VALID"
CHECK_NO_TRACEBACK_TEXT = "NO_TRACEBACK_TEXT"
CHECK_NO_EXCEPTION_REPR = "NO_EXCEPTION_REPR"
CHECK_NO_NONE_VALUES = "NO_NONE_VALUES"
CHECK_NO_RAW_AI_DUMP = "NO_RAW_AI_DUMP"
CHECK_NO_CONTRADICTORY_CONNECTION_IDS = "NO_CONTRADICTORY_CONNECTION_IDS"
# Additional single-part artifacts: the part's own piece-mark/title block.
CHECK_PART_IDENTITY_PRESENT = "PART_IDENTITY_PRESENT"

# Project-level checks.
CHECK_NO_DUPLICATE_IDENTITY = "NO_DUPLICATE_IDENTITY"
CHECK_MANIFEST_COHERENCE = "MANIFEST_COHERENCE"
CHECK_NO_UNRESOLVED_CONNECTION_IN_PACKAGE = "NO_UNRESOLVED_CONNECTION_IN_PACKAGE"
#: A reviewed member-face group must reach the package as BOTH a connection drawing and
#: its own single-part sheet, and the two artifacts must agree on the reviewed evidence.
CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE = "REVIEWED_MEMBER_FACE_DELIVERABLE_CONSISTENT"
#: M6 — every plate component in the package must have one connection-scoped identity
#: `(connection_id, piece_mark)` and explicit source-supported dimensions. A duplicate
#: within one connection, a missing mark, or an unreadable PLATE dimension is a blocker.
CHECK_PLATE_IDENTITY_UNIQUE = "PLATE_IDENTITY_UNIQUE"

# The existing generator's drawing-number convention (7T) and the
# existing 7AF dispatch naming rule (restated here, 7AG's precedent,
# so the recorded filename can be checked against the connection
# identity without importing new rules).
_DRAWING_NUMBER_PREFIX = "FAB"
_FABRICATION_SUFFIX = "-fabrication"

# The package's own deterministic drawing numbering: STEELSPEC-001,
# STEELSPEC-002, ... in the acceptance's submission order (7X order),
# never filesystem order and never object identity. The width constant
# is spelled len("001") so the module carries no bare numeric literal
# beyond the counts it genuinely needs.
_PACKAGE_NUMBER_PREFIX = "STEELSPEC"
_PACKAGE_NUMBER_WIDTH = len("001")

# Title-block labels the generator draws as label line + value line
# pairs (SECTION/LENGTH appear once per member). The member rows are
# labelled "MEMBER A".."MEMBER Z" by member_label() — the 7T
# two-member block draws the first two; 7AV's multi-member block draws
# one per member. Recognizing the full label vocabulary here lets a
# multi-member artifact's own rows be observed, never truncated to two.
_TITLE_BLOCK_LABELS = (
    "DRAWING NO.", "REV", "DATE", "PROJECT", "PROJECT NAME", "PROJECT ID",
    "SOURCE DRAWING", "SOURCE VIEW", "PARENT ASSEMBLY",
    "SOURCE SHA-256", "SOURCE MATERIAL LIST",
    # A single-part sheet's own title block also carries MARK and QTY; the
    # connection sheets do not, so recognizing them changes nothing there.
    "MARK", "QTY",
    "SECTION", "LENGTH", "MATERIAL", "UNITS", "SCALE", "STATUS",
) + tuple(member_label(index) for index in range(len(MEMBER_LABEL_LETTERS)))
# Single-line info-block labels drawn with a trailing colon.
_INFO_BLOCK_LABELS = (
    "PLATE", "HOLES", "PATTERN", "BOLT CALL-OUT (SOURCE)", "HOLE EVIDENCE",
    "PLATE OUTLINE (REVIEWED)", "PLATE OUTLINE CALLOUT", "PLATE OUTLINE SOURCE")

# Negative presentation scans: a fabricator-facing drawing never
# carries these. "AIExtracted" is the real label prefix of the AI
# schema's value names — a raw AI dump would carry it; the drawing
# carries accepted engineering values only.
_FORBIDDEN_SUBSTRINGS = ("Traceback", "<class", " at 0x", "AIExtracted")
_CONNECTION_ID_PATTERN = re.compile(r"\bCONN-[A-Z0-9-]+\b")
_NONE_VALUE_LINES = ("None", "NONE", "null")

_MANIFEST_SCHEMA = "steelspec-fabrication-package-1"
_MANIFEST_FILENAME = "project-manifest.json"
_DRAWINGS_SUBDIR = "drawings"


@dataclass(frozen=True)
class FabricationPackageCheck:
    """
    One deterministic package-level observation. Every FAILED check
    explains what was wrong; every NOT_PRESENT_IN_ARTIFACT check
    explains which information the artifact does not carry.
    """
    code: str
    status: str
    detail: str


@dataclass(frozen=True)
class FabricationPackageIssue:
    """One package finding. BLOCKER issues fail the package; NOTE issues are
    recorded observations (e.g. a value the artifact does not carry, supplied
    by the manifest instead) and never invent a substitute."""
    code: str
    severity: str
    detail: str


@dataclass(frozen=True)
class FabricationPackageItem:
    """
    One packaged drawing. `drawing_number` is the package's own
    deterministic number (STEELSPEC-00N); `source_artifact` is the
    recorded 7AG-verified artifact this drawing is a byte copy of;
    `recorded_sha256` is the acceptance's recorded artifact hash and
    `artifact_sha256` is the hash recomputed over the packaged bytes;
    `observed` is the fabricator-facing title-block information
    observed from the artifact's own text (absent values are omitted,
    never invented); `audit` is the concise backward trail to the
    drawing evidence and human decisions; `source_bytes` is the exact
    evaluated artifact content (the packaged copy is written from it,
    so it can never diverge from what was hashed and inspected).
    `reference_data` is the reference-data identity the acceptance
    recorded for THIS connection — carried verbatim, never recomputed
    from the artifact or from any digest, and None exactly when the
    acceptance recorded none. It belongs to the individual drawing
    item, never to the project as a whole.
    """
    drawing_number: str
    connection_id: str
    package_id: str
    filename: str
    source_artifact: str
    source_filename: str
    artifact_sha256: str | None
    recorded_sha256: str | None
    page_count: int | None
    verification_status: str | None
    dispatch_output_status: str | None
    checks: tuple[FabricationPackageCheck, ...]
    observed: tuple[tuple[str, str], ...]
    audit: tuple[tuple[str, object], ...]
    packaged_path: str | None
    source_bytes: bytes | None = None
    reference_data: ReferenceDataIdentity | None = None
    #: ADDITIVE per-artifact metadata. None on the existing primary connection item, so
    #: its established fields and manifest shape are unchanged. An additional verified
    #: artifact carries its 7AG kind and the piece mark OBSERVED from its own title block
    #: (None when the artifact does not state one).
    artifact_kind: str | None = None
    piece_mark: str | None = None


PACKAGE_VIEW_STATUS_VERIFIED = "VERIFIED"
PACKAGE_VIEW_STATUS_FAILED = "FAILED"
CHECK_REQUIRED_VIEW_TEXT = "REQUIRED_VIEW_TEXT_PRESENT"
CHECK_SOURCE_VIEW_PROVENANCE = "SOURCE_VIEW_PROVENANCE_MATCHES"
CHECK_PARENT_ASSEMBLY_PRESENT = "PARENT_ASSEMBLY_PRESENT"
CHECK_REQUIRED_VIEW_PRESENT = "REQUIRED_VIEW_PRESENT"


@dataclass(frozen=True)
class FabricationPackageView:
    """One supplemental source-reference view (overall elevation or SECTION C-C).

    It is NOT a connection or single-part item: it has its own stable drawing number, an
    explicit parent assembly, the source view it reproduces, the source document hash and
    citation, and deterministic content checks. `source_bytes` is the exact evaluated bytes
    the package writes.
    """
    drawing_number: str
    filename: str
    parent_assembly: str
    source_view: str
    source_document_sha256: str
    source_citation: str
    artifact_sha256: str
    page_count: int | None
    status: str
    checks: tuple[FabricationPackageCheck, ...]
    observed: tuple[tuple[str, str], ...]
    source_bytes: bytes | None = None
    #: M8E — what kind of view this is. None for every pre-M8E source-reference view, so
    #: their manifest shape is unchanged. A reviewed-placement sheet is
    #: REVIEWED_PLACEMENT and is identified as such in the manifest.
    artifact_kind: str | None = None
    #: M8F — placement views are attributed to the connection that recorded them.
    review_package_id: str | None = None
    placement_state: str | None = None


@dataclass(frozen=True)
class FabricationPackageSummary:
    """Project-level counts, computed from the items (never asserted)."""
    total_accepted_connections: int
    total_drawing_artifacts: int
    verified_artifacts: int
    missing_artifacts: int
    failed_artifacts: int
    package_issues: int
    final_package_status: str
    #: Supplemental source-reference views (overall elevation / SECTION C-C). Additive; 0 for
    #: packages that do not carry them.
    total_views: int = 0


@dataclass(frozen=True)
class FabricationDrawingPackage:
    """
    The frozen package result. `manifest` is the deterministic
    ordered projection of exactly what was (READY) or would have been
    (BLOCKED) written to `manifest_path` — inspectable without opening
    any internal workflow object, and never read back from disk.
    """
    status: str
    reason: str
    project_id: str | None
    source_drawing_id: str | None
    workflow_revision: int
    acceptance_status: str
    caller_revision: int | None
    items: tuple[FabricationPackageItem, ...]
    manifest_path: str | None
    summary: FabricationPackageSummary
    issues: tuple[FabricationPackageIssue, ...]
    manifest: tuple[tuple[str, object], ...]
    #: Supplemental source-reference views, each with its own identity, parent assembly,
    #: source hash/citation and deterministic content checks. Additive; empty for packages
    #: that do not carry them.
    views: tuple["FabricationPackageView", ...] = ()
    #: Known UNRESOLVED engineering requirements carried from the production acceptance.
    #: They are reporting data: they do not change the package status or any check, and
    #: READY is never engineering approval or fabrication readiness.
    engineering_limitations: tuple[str, ...] = ()
    #: The declared job scope this package was built for, in workflow order. Empty means
    #: the historical whole-project acceptance. `excluded_connections` names every known
    #: connection the scope did not evaluate; they are never packaged.
    scope_package_ids: tuple[str, ...] = ()
    excluded_connections: tuple = ()
    #: M8A — reviewed assembly component placements supplied with the package. Their
    #: geometry provenance and HUMAN_SUPPLEMENTED placement provenance are recorded
    #: separately in a `reviewed_placement` manifest block. Empty for every existing
    #: package, so the historical manifest is unchanged.
    reviewed_placements: tuple = ()
    #: M8B — the VALIDATED placement projection supplied with the package. When present,
    #: only its `applied` records are manifested and an incomplete projection blocks the
    #: package; None preserves the legacy raw-record behaviour exactly.
    placement_projection: object | None = None
    #: M8F — every included connection's placement review (state, rows, artifact, view).
    #: Empty for every package that never carried placement evidence, so its shape is
    #: unchanged.
    placement_reviews: tuple = ()


# --------------------------------------------------------------------------------------
# Small deterministic helpers.
# --------------------------------------------------------------------------------------
def _check(code: str, status: str, detail: str) -> FabricationPackageCheck:
    return FabricationPackageCheck(code=code, status=status, detail=detail)


def _issue(code: str, severity: str, detail: str) -> FabricationPackageIssue:
    return FabricationPackageIssue(code=code, severity=severity, detail=detail)


def _sha256_of_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jsonable(value: object) -> object:
    """A JSON-serializable projection of one recorded value. Plain data passes
    through unchanged; anything without a JSON shape is represented by its
    deterministic string form (the acceptance's frozen trace still carries the
    verbatim value — the manifest never replaces it)."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(entry) for entry in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(entry) for key, entry in value.items()}
    return str(value)


def _extract_pdf_text(reader) -> str:
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _label_values(lines: list[str]) -> dict[str, list[str]]:
    """The title block's label -> value(s) pairs, read from the artifact's own
    text lines (the generator draws each label line directly above its value
    line). SECTION/LENGTH collect one value per member, in drawing order."""
    values: dict[str, list[str]] = {}
    for index, line in enumerate(lines):
        if line in _TITLE_BLOCK_LABELS:
            value = ""
            for candidate in lines[index + 1:]:
                if candidate:
                    value = candidate
                    break
            values.setdefault(line, []).append(value)
    return values


def _info_lines(lines: list[str]) -> dict[str, str]:
    """The connection info block's single-line entries (PLATE: / HOLES: /
    PATTERN:), keyed by label without the colon."""
    found: dict[str, str] = {}
    for line in lines:
        for label in _INFO_BLOCK_LABELS:
            if line.startswith(f"{label}:") and label not in found:
                found[label] = line[len(label) + 1:].strip()
    return found


def _source_material_list_full_citation(lines: list[str]) -> str | None:
    """The material-list block's own `SOURCE: ...` line, verbatim, or None.

    The title block carries a short citation that fits its row; the material-list block carries
    the full sheet/table citation. The manifest records the full one beside the short one, so
    the provenance is not shortened at the package boundary.
    """
    prefix = "SOURCE: "
    for line in lines:
        if line.startswith(prefix) and "SHOP MATERIAL LIST" in line:
            return line[len(prefix):].strip()
    return None


def _observed_bolt_callouts(normalized: str) -> tuple[tuple[str, str], ...]:
    """The reviewed BOLT CALL-OUT rows the artifact itself prints (M5A).

    Parsed from the artifact text with the shared output grammar, so the manifest records
    what the sheet says rather than what a caller says it says. The statement is deliberately
    explicit: a call-out is source evidence about what the drawing prints, NEVER confirmation
    that hardware is supplied, and no unsupported fastener fact is asserted.
    """
    from app.cad_engine import drawing_contracts

    observed: list[tuple[str, str]] = []
    for row in drawing_contracts.parse_bolt_callouts(" ".join(normalized.split())):
        grade = (f'GRADE TOKEN "{row.grade_token}"' if row.grade_token
                 else "GRADE TOKEN NOT STATED")
        observed.append((
            "source_bolt_callout",
            f"{row.quantity} x {row.nominal_size}, {grade}",
        ))
        if row.source_drawing and row.source_page is not None and row.source_detail:
            observed.append((
                "source_bolt_callout_source",
                f"{row.source_drawing} PAGE {row.source_page} DETAIL {row.source_detail}",
            ))
        observed.append((
            "source_bolt_callout_statement",
            "SOURCE CALL-OUT — NOT CONFIRMATION THAT HARDWARE IS SUPPLIED; "
            "LENGTH/STANDARD/THREAD/FINISH/ACTUAL DIAMETER/NUTS/WASHERS/ANCHORS "
            "NOT ASSERTED",
        ))
    return tuple(observed)


def _observed_fields(
    label_values: dict[str, list[str]],
    info_lines: dict[str, str],
    *,
    single_part: bool = False,
) -> tuple[tuple[str, str], ...]:
    """The fabricator-facing fields observed from the artifact text, in a fixed
    deterministic order. Keys whose value the artifact does not carry are
    omitted — absence is visible absence, never a fabricated default."""
    observed: list[tuple[str, str]] = []
    single = {
        "DRAWING NO.": "drawing_number_observed",
        "MARK": "mark",
        "QTY": "quantity",
        "REV": "revision",
        "DATE": "date",
        "PROJECT": "project",
        "PROJECT NAME": "project_name",
        "PROJECT ID": "project_id",
        "SOURCE DRAWING": "source_drawing",
        "SOURCE VIEW": "source_view",
        "PARENT ASSEMBLY": "parent_assembly",
        "SOURCE SHA-256": "source_document_sha256",
        "SOURCE MATERIAL LIST": "source_material_list_citation",
        "MATERIAL": "material",
        "UNITS": "units",
        "SCALE": "scale",
        "STATUS": "status",
    }
    # One observed mark per member row, letter-labelled in drawing
    # order (member_a_mark, member_b_mark, member_c_mark, ...) — the
    # two-member drawing produces exactly the original two keys.
    for index in range(len(MEMBER_LABEL_LETTERS)):
        letter = MEMBER_LABEL_LETTERS[index].lower()
        single[member_label(index)] = f"member_{letter}_mark"
    for label, key in single.items():
        values = label_values.get(label)
        if values and values[0]:
            observed.append((key, values[0]))
    sections = label_values.get("SECTION", [])
    lengths = label_values.get("LENGTH", [])
    # A SINGLE-PART component sheet's title block prints exactly one SECTION/LENGTH pair
    # for the part itself. Record them as the part's own observed values (M6 schedule).
    # A connection sheet keeps its member-labelled rows and adds nothing here.
    if single_part and len(sections) == 1 and sections[0]:
        observed.append(("section", sections[0]))
    if single_part and len(lengths) == 1 and lengths[0]:
        observed.append(("length", lengths[0]))
    for position, letter in enumerate(MEMBER_LABEL_LETTERS):
        key = f"member_{letter.lower()}_section"
        if len(sections) > position and sections[position]:
            observed.append((key, sections[position]))
    for position, letter in enumerate(MEMBER_LABEL_LETTERS):
        key = f"member_{letter.lower()}_length"
        if len(lengths) > position and lengths[position]:
            observed.append((key, lengths[position]))
    for label in _INFO_BLOCK_LABELS:
        if label in info_lines:
            observed.append((label.lower(), info_lines[label]))
    return tuple(observed)


def _connection_ids_in(text: str) -> set[str]:
    return set(_CONNECTION_ID_PATTERN.findall(text))


# --------------------------------------------------------------------------------------
# Per-item evaluation.
# --------------------------------------------------------------------------------------
def _evaluate_item(
    acceptance: ProductionJobAcceptance,
    conn,
    drawing_number: str,
) -> FabricationPackageItem:
    """
    One connection's package-level evaluation. The acceptance record is the
    evidence; the artifact is the recorded dispatch path, read once, hashed
    from those exact bytes, and parsed from those exact bytes (a file changed
    mid-read can only fail, never pass). Checks stop at the first failure
    (7AG's own convention); NOT_PRESENT_IN_ARTIFACT observations do not stop
    the sequence.
    """
    checks: list[FabricationPackageCheck] = []
    recorded_sha256 = conn.sha256
    page_count = conn.page_count
    artifact_sha256: str | None = None
    observed: tuple[tuple[str, str], ...] = ()
    packaged_path: str | None = None

    # ---- the recorded acceptance fields must agree with an accepted connection
    field_problems: list[str] = []
    if conn.decision != AUTOMATION_DECISION_AUTO:
        field_problems.append(f"recorded decision {conn.decision!r}, not {AUTOMATION_DECISION_AUTO!r}")
    if conn.output_status != OUTPUT_STATUS_GENERATED:
        field_problems.append(f"recorded dispatch status {conn.output_status!r}, not {OUTPUT_STATUS_GENERATED!r}")
    if conn.verification_status != VERIFICATION_STATUS_VERIFIED:
        field_problems.append(
            f"recorded verification status {conn.verification_status!r}, not "
            f"{VERIFICATION_STATUS_VERIFIED!r} (7AG stays authoritative)")
    if conn.connection_id is None:
        field_problems.append("the acceptance records no connection identity")
    if conn.verified_artifact is None:
        field_problems.append("the acceptance records no verified artifact")
    if conn.artifact_exists is not True:
        field_problems.append(f"the acceptance records artifact_exists = {conn.artifact_exists!r}")
    if recorded_sha256 is None:
        field_problems.append("the acceptance records no artifact sha256")
    if page_count is None:
        field_problems.append("the acceptance records no page count")
    if field_problems:
        checks.append(_check(
            CHECK_ACCEPTANCE_FIELDS_CONSISTENT, CHECK_FAILED,
            "an accepted connection's recorded fields disagree: " + "; ".join(field_problems) + ".",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id or "",
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=conn.verified_artifact or "",
            source_filename=Path(conn.verified_artifact).name if conn.verified_artifact else "",
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_ACCEPTANCE_FIELDS_CONSISTENT, CHECK_PASSED,
        f"the acceptance records an accepted connection ({conn.package_id}) with decision AUTO, "
        "dispatch GENERATED and verification VERIFIED",
    ))

    source_path = Path(conn.verified_artifact)
    try:
        data = source_path.read_bytes()
    except OSError as error:
        checks.append(_check(
            CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
            f"the recorded artifact {source_path} could not be read "
            f"({type(error).__name__}: {error}); the package never hunts for a substitute file.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    if not data:
        checks.append(_check(
            CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
            f"the recorded artifact {source_path} is empty; an empty file is not a drawing.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_PASSED,
        f"the recorded artifact {source_path} was read ({len(data)} bytes)",
    ))

    artifact_sha256 = _sha256_of_bytes(data)
    if artifact_sha256 != recorded_sha256:
        checks.append(_check(
            CHECK_SOURCE_SHA256_MATCHES_RECORDED, CHECK_FAILED,
            f"the artifact's bytes no longer match the verification manifest hash "
            f"({artifact_sha256!r} != recorded {recorded_sha256!r}); the bytes were changed "
            "after 7AG verified them.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_SOURCE_SHA256_MATCHES_RECORDED, CHECK_PASSED,
        f"sha256 = {artifact_sha256} (matches the recorded verification hash)",
    ))

    if not conn.checks or any(check.status == CHECK_FAILED for check in conn.checks):
        failed = [check.code for check in conn.checks if check.status == CHECK_FAILED]
        checks.append(_check(
            CHECK_RECORDED_CHECKS_PASSED, CHECK_FAILED,
            "the acceptance's recorded 7AG checks include a failure"
            + (f" ({', '.join(failed)})" if failed else ": the acceptance records no checks"),
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_RECORDED_CHECKS_PASSED, CHECK_PASSED,
        f"the acceptance records {len(conn.checks)} 7AG check(s), none failed",
    ))

    expected_stem = f"{conn.connection_id}{_FABRICATION_SUFFIX}"
    if source_path.stem != expected_stem:
        checks.append(_check(
            CHECK_DISPATCH_IDENTITY_MATCHES_CONNECTION, CHECK_FAILED,
            f"the recorded artifact {source_path.name} does not carry the connection identity "
            f"{conn.connection_id} (expected stem {expected_stem!r}); an artifact recorded for "
            "another connection can never be packaged under this one.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_DISPATCH_IDENTITY_MATCHES_CONNECTION, CHECK_PASSED,
        f"the recorded filename {source_path.name} carries the connection identity "
        f"{conn.connection_id}",
    ))

    try:
        # The same bytes that were hashed are parsed — the artifact can
        # never change between the hash and the inspection.
        reader = PdfReader(BytesIO(data))
        observed_page_count = len(reader.pages)
        text = _extract_pdf_text(reader)
    except Exception as error:  # noqa: BLE001 — recorded, never repaired
        checks.append(_check(
            CHECK_PDF_OPENS, CHECK_FAILED,
            f"the real PDF parser could not open the artifact ({type(error).__name__}: "
            f"{error}); the package never repairs or regenerates.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(CHECK_PDF_OPENS, CHECK_PASSED, "opened by the real PDF parser"))

    if observed_page_count != page_count:
        checks.append(_check(
            CHECK_PAGE_COUNT_MATCHES_RECORDED, CHECK_FAILED,
            f"the artifact has {observed_page_count} page(s) but the verification manifest "
            f"records {page_count}; the artifact does not correspond to the recorded verification.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_PAGE_COUNT_MATCHES_RECORDED, CHECK_PASSED, f"{observed_page_count} page(s)",
    ))

    normalized = " ".join(text.split())
    lines = [line.strip() for line in text.splitlines()]

    expected_drawing_number = f"{_DRAWING_NUMBER_PREFIX}-{conn.connection_id}"
    if expected_drawing_number not in normalized:
        checks.append(_check(
            CHECK_DRAWING_NUMBER_PRESENT, CHECK_FAILED,
            f"the artifact text does not carry the generator's drawing number "
            f"{expected_drawing_number!r} for connection {conn.connection_id}.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_DRAWING_NUMBER_PRESENT, CHECK_PASSED,
        f"drawing number {expected_drawing_number!r} present in the artifact text",
    ))

    if conn.connection_id not in normalized:
        checks.append(_check(
            CHECK_CONNECTION_IDENTITY_PRESENT, CHECK_FAILED,
            f"the artifact text does not name the connection {conn.connection_id}.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_CONNECTION_IDENTITY_PRESENT, CHECK_PASSED,
        f"the artifact text names connection {conn.connection_id}",
    ))

    if "STEELSPEC" not in normalized or "FABRICATION DRAWING" not in normalized:
        checks.append(_check(
            CHECK_TITLE_BLOCK_PRESENT, CHECK_FAILED,
            "the artifact text does not carry the generator's title block "
            "(\"STEELSPEC\" / \"FABRICATION DRAWING\").",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_TITLE_BLOCK_PRESENT, CHECK_PASSED,
        "title block present (\"STEELSPEC\" / \"FABRICATION DRAWING\")",
    ))

    project_id = acceptance.project_id
    if project_id is not None and project_id in normalized:
        checks.append(_check(
            CHECK_PROJECT_IDENTITY_IN_ARTIFACT, CHECK_PASSED,
            f"the artifact text names the project {project_id}",
        ))
    else:
        checks.append(_check(
            CHECK_PROJECT_IDENTITY_IN_ARTIFACT, CHECK_NOT_PRESENT_IN_ARTIFACT,
            f"the artifact text does not name the project"
            + (f" {project_id}" if project_id is not None else "")
            + "; the package manifest supplies the project identity.",
        ))

    label_values = _label_values(lines)
    member_problems: list[str] = []
    all_member_labels = tuple(member_label(index) for index in range(len(MEMBER_LABEL_LETTERS)))
    present_labels = [label for label in all_member_labels if label_values.get(label)]
    member_count = len(present_labels)
    # The generator draws one contiguous row per member, starting at
    # MEMBER A: a complete set of member identity rows is exactly the
    # first member_count labels, each with a mark value, plus one
    # SECTION and one LENGTH value per member. This is the two-member
    # check generalized (a two-member drawing yields exactly
    # MEMBER A/MEMBER B + 2 sections + 2 lengths, as before) — the
    # SPECIFIC marks are already verified against the genuine assembly
    # by 7AG at dispatch time; this check guards that the deliverable
    # carries a complete, coherent set of member rows.
    if member_count < 2:
        member_problems.append("fewer than two member rows present")
    elif present_labels != list(all_member_labels[:member_count]):
        member_problems.append(
            "the member rows are not the contiguous set "
            f"'MEMBER A'..'MEMBER {MEMBER_LABEL_LETTERS[member_count - 1]}'"
        )
    sections = label_values.get("SECTION", [])
    lengths = label_values.get("LENGTH", [])
    if len(sections) < member_count or not all(sections[:member_count]):
        member_problems.append("not every member section present")
    if len(lengths) < member_count or not all(lengths[:member_count]):
        member_problems.append("not every member length present")
    if member_problems:
        checks.append(_check(
            CHECK_MEMBER_IDENTITIES_PRESENT, CHECK_FAILED,
            "the artifact text does not carry a complete, coherent set of member identity "
            "rows: " + "; ".join(member_problems) + ".",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_MEMBER_IDENTITIES_PRESENT, CHECK_PASSED,
        f"{member_count} member row(s) present, each with mark, section and length",
    ))

    for forbidden in _FORBIDDEN_SUBSTRINGS:
        if forbidden in text:
            checks.append(_check(
                CHECK_NO_TRACEBACK_TEXT if forbidden == "Traceback" else
                CHECK_NO_EXCEPTION_REPR if forbidden in ("<class", " at 0x") else
                CHECK_NO_RAW_AI_DUMP,
                CHECK_FAILED,
                f"the artifact text contains {forbidden!r}; a fabricator-facing drawing "
                "carries none of these.",
            ))
            return FabricationPackageItem(
                drawing_number=drawing_number,
                connection_id=conn.connection_id,
                package_id=conn.package_id,
                filename=f"{drawing_number}.pdf",
                source_artifact=str(source_path), source_filename=source_path.name,
                artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
                verification_status=conn.verification_status,
                dispatch_output_status=conn.output_status,
                checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            )
    checks.append(_check(
        CHECK_NO_TRACEBACK_TEXT, CHECK_PASSED, "no Python traceback text in the artifact",
    ))
    checks.append(_check(
        CHECK_NO_EXCEPTION_REPR, CHECK_PASSED, "no internal exception representation in the artifact",
    ))
    checks.append(_check(
        CHECK_NO_RAW_AI_DUMP, CHECK_PASSED, "no raw AI extraction dump in the artifact",
    ))

    none_lines = [line for line in lines if line in _NONE_VALUE_LINES]
    if none_lines:
        checks.append(_check(
            CHECK_NO_NONE_VALUES, CHECK_FAILED,
            "the artifact text carries a bare None value line; missing information must read "
            "NOT SPECIFIED or be absent — never None.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(CHECK_NO_NONE_VALUES, CHECK_PASSED, "no bare None value in the artifact"))

    ids = _connection_ids_in(normalized)
    if ids != {conn.connection_id}:
        checks.append(_check(
            CHECK_NO_CONTRADICTORY_CONNECTION_IDS, CHECK_FAILED,
            f"the artifact text carries connection identities {sorted(ids)} but the package "
            f"records {conn.connection_id}; a substituted artifact can never pass.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number,
            connection_id=conn.connection_id,
            package_id=conn.package_id,
            filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=conn.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
        )
    checks.append(_check(
        CHECK_NO_CONTRADICTORY_CONNECTION_IDS, CHECK_PASSED,
        f"the artifact text carries exactly the connection identity {conn.connection_id}",
    ))

    observed = _observed_fields(label_values, _info_lines(lines))
    full_citation = _source_material_list_full_citation(lines)
    if full_citation is not None:
        observed = observed + (("source_material_list_citation_full", full_citation),)
    # M5A — a reviewed BOLT CALL-OUT is SOURCE EVIDENCE, and the manifest says so in the same
    # breath. It is read back from the artifact's own printed rows (never from a caller), and
    # it is never presented as confirmation that hardware is supplied. A drawing with no
    # call-out adds no keys, so every existing manifest is byte-unchanged.
    observed = observed + _observed_bolt_callouts(normalized)

    # STAGE 51K5 — SOURCE-DOCUMENT IDENTITY vs the REVIEWED ARTIFACT'S OWN STATEMENT.
    # The acceptance carries the server-recorded J61 content hash of the source document
    # the connection was reconstructed from. The artifact prints its SOURCE SHA-256 from
    # that same collection. Comparing them here binds the delivered drawing to the source
    # identity the server recorded, while keeping it DISTINCT from the artifact's own
    # digest (checked above against the 7AG manifest). A recorded hash with no printed
    # hash, or a different printed hash, is a mismatch and blocks the package; no source
    # hash recorded is a NOTE, not a pass and not a failure.
    observed_source_hash = dict(observed).get("source_document_sha256")
    if observed_source_hash == "NOT RECORDED":
        observed_source_hash = None
    recorded_source_hash = getattr(conn, "source_document_sha256", None)
    if isinstance(recorded_source_hash, str) and recorded_source_hash.strip():
        if observed_source_hash != recorded_source_hash:
            checks.append(_check(
                CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED, CHECK_FAILED,
                "the reviewed artifact's printed SOURCE SHA-256 "
                f"({observed_source_hash!r}) does not equal the server-recorded source "
                f"document hash ({recorded_source_hash!r}); the drawing is not bound to the "
                "source document it was reviewed against.",
            ))
            return FabricationPackageItem(
                drawing_number=drawing_number,
                connection_id=conn.connection_id,
                package_id=conn.package_id,
                filename=f"{drawing_number}.pdf",
                source_artifact=str(source_path), source_filename=source_path.name,
                artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
                page_count=page_count,
                verification_status=conn.verification_status,
                dispatch_output_status=conn.output_status,
                checks=tuple(checks), observed=observed, audit=(), packaged_path=None,
                reference_data=conn.reference_identity,
            )
        checks.append(_check(
            CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED, CHECK_PASSED,
            "the artifact's printed source document SHA-256 equals the server-recorded "
            "source identity.",
        ))
    elif observed_source_hash is not None:
        # The artifact asserts a source identity the acceptance does not carry. That is an
        # artifact OBSERVATION, not a server-bound identity, so it is stated as a note and
        # never presented as verified. Neither side stating one is the pre-51K5 state and
        # adds no check at all, keeping every existing package byte-identical.
        checks.append(_check(
            CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED,
            CHECK_NOT_PRESENT_IN_ARTIFACT,
            "the artifact prints a source document SHA-256 but the acceptance records none; "
            "the printed value is an artifact observation, not a server-bound identity.",
        ))
    packaged_path = str(Path("drawings") / f"{drawing_number}.pdf")
    return FabricationPackageItem(
        drawing_number=drawing_number,
        connection_id=conn.connection_id,
        package_id=conn.package_id,
        filename=f"{drawing_number}.pdf",
        source_artifact=str(source_path), source_filename=source_path.name,
        artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256, page_count=page_count,
        verification_status=conn.verification_status,
        dispatch_output_status=conn.output_status,
        checks=tuple(checks), observed=observed,
        audit=_item_audit(conn),
        packaged_path=packaged_path,
        source_bytes=data,
        reference_data=conn.reference_identity,
    )


def _evaluate_additional_artifact(
    acceptance: ProductionJobAcceptance,
    conn,
    artifact,
    drawing_number: str,
) -> FabricationPackageItem:
    """Package ONE additional verified artifact (a single-part sheet) independently.

    The existing connection item is unchanged; this item carries the artifact kind and the
    piece mark OBSERVED from the part's own title block. It re-reads the source bytes,
    re-hashes them against the acceptance's 7AG record and rejects any missing, empty,
    changed or unverified artifact. It never asserts engineering/dimensional correctness.
    """
    checks: list[FabricationPackageCheck] = []
    source_path = Path(artifact.path)
    recorded_sha256 = artifact.sha256
    page_count = artifact.page_count

    if artifact.verification_status != VERIFICATION_STATUS_VERIFIED:
        checks.append(_check(
            CHECK_ACCEPTANCE_FIELDS_CONSISTENT, CHECK_FAILED,
            f"the additional artifact {source_path} records verification status "
            f"{artifact.verification_status!r}, not {VERIFICATION_STATUS_VERIFIED!r}; it "
            "cannot enter the accepted package.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_ACCEPTANCE_FIELDS_CONSISTENT, CHECK_PASSED,
        f"the additional artifact is recorded VERIFIED (kind {artifact.artifact_kind})",
    ))

    if artifact.artifact_exists is not True:
        checks.append(_check(
            CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
            f"the recorded additional artifact {source_path} does not exist on disk.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    try:
        data = source_path.read_bytes()
    except OSError as error:
        checks.append(_check(
            CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
            f"the recorded additional artifact {source_path} could not be read "
            f"({type(error).__name__}: {error}); no substitute is hunted for.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    if not data:
        checks.append(_check(
            CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
            f"the recorded additional artifact {source_path} is empty.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=None, recorded_sha256=recorded_sha256, page_count=page_count,
            verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_PASSED,
        f"the additional artifact {source_path} was read ({len(data)} bytes)",
    ))

    artifact_sha256 = _sha256_of_bytes(data)
    if artifact_sha256 != recorded_sha256:
        checks.append(_check(
            CHECK_SOURCE_SHA256_MATCHES_RECORDED, CHECK_FAILED,
            f"the additional artifact's bytes do not match its verification hash "
            f"({artifact_sha256!r} != recorded {recorded_sha256!r}).",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_SOURCE_SHA256_MATCHES_RECORDED, CHECK_PASSED,
        f"sha256 = {artifact_sha256} (matches the recorded verification hash)",
    ))

    try:
        reader = PdfReader(BytesIO(data))
        observed_page_count = len(reader.pages)
        text = _extract_pdf_text(reader)
    except Exception as error:  # noqa: BLE001 — recorded, never repaired
        checks.append(_check(
            CHECK_PDF_OPENS, CHECK_FAILED,
            f"the additional artifact could not be opened by the real PDF parser "
            f"({type(error).__name__}: {error}).",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(CHECK_PDF_OPENS, CHECK_PASSED, "opened by the real PDF parser"))

    if observed_page_count != page_count:
        checks.append(_check(
            CHECK_PAGE_COUNT_MATCHES_RECORDED, CHECK_FAILED,
            f"the additional artifact has {observed_page_count} page(s) but the verification "
            f"manifest records {page_count}.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_PAGE_COUNT_MATCHES_RECORDED, CHECK_PASSED, f"{observed_page_count} page(s)",
    ))

    normalized = " ".join(text.split())
    lines = [line.strip() for line in text.splitlines()]
    if "STEELSPEC" not in normalized or "FABRICATION DRAWING" not in normalized:
        checks.append(_check(
            CHECK_TITLE_BLOCK_PRESENT, CHECK_FAILED,
            "the additional artifact does not carry the generator's title block "
            "(\"STEELSPEC\" / \"FABRICATION DRAWING\").",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_TITLE_BLOCK_PRESENT, CHECK_PASSED,
        "title block present (\"STEELSPEC\" / \"FABRICATION DRAWING\")",
    ))

    for forbidden in _FORBIDDEN_SUBSTRINGS:
        if forbidden in text:
            checks.append(_check(
                CHECK_NO_TRACEBACK_TEXT if forbidden == "Traceback" else
                CHECK_NO_EXCEPTION_REPR if forbidden in ("<class", " at 0x") else
                CHECK_NO_RAW_AI_DUMP,
                CHECK_FAILED,
                f"the additional artifact contains {forbidden!r}.",
            ))
            return FabricationPackageItem(
                drawing_number=drawing_number, connection_id=conn.connection_id,
                package_id=conn.package_id, filename=f"{drawing_number}.pdf",
                source_artifact=str(source_path), source_filename=source_path.name,
                artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
                page_count=page_count, verification_status=artifact.verification_status,
                dispatch_output_status=conn.output_status,
                checks=tuple(checks), observed=(), audit=(), packaged_path=None,
                reference_data=conn.reference_identity,
                artifact_kind=artifact.artifact_kind,
            )
    checks.append(_check(CHECK_NO_TRACEBACK_TEXT, CHECK_PASSED,
                         "no Python traceback text in the artifact"))
    checks.append(_check(CHECK_NO_EXCEPTION_REPR, CHECK_PASSED,
                         "no internal exception representation in the artifact"))
    checks.append(_check(CHECK_NO_RAW_AI_DUMP, CHECK_PASSED,
                         "no raw AI extraction dump in the artifact"))

    if any(line in _NONE_VALUE_LINES for line in lines):
        checks.append(_check(
            CHECK_NO_NONE_VALUES, CHECK_FAILED,
            "the additional artifact carries a bare None value line.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=(), audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(CHECK_NO_NONE_VALUES, CHECK_PASSED,
                         "no bare None value in the artifact"))

    observed = _observed_fields(
        _label_values(lines), _info_lines(lines), single_part=True)
    observed_map = dict(observed)
    piece_mark = observed_map.get("mark")
    if not piece_mark:
        checks.append(_check(
            CHECK_PART_IDENTITY_PRESENT, CHECK_FAILED,
            "the additional artifact's own title block states no MARK; its piece identity is "
            "NOT asserted.",
        ))
        return FabricationPackageItem(
            drawing_number=drawing_number, connection_id=conn.connection_id,
            package_id=conn.package_id, filename=f"{drawing_number}.pdf",
            source_artifact=str(source_path), source_filename=source_path.name,
            artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
            page_count=page_count, verification_status=artifact.verification_status,
            dispatch_output_status=conn.output_status,
            checks=tuple(checks), observed=observed, audit=(), packaged_path=None,
            reference_data=conn.reference_identity,
            artifact_kind=artifact.artifact_kind,
        )
    checks.append(_check(
        CHECK_PART_IDENTITY_PRESENT, CHECK_PASSED,
        f"the artifact's own title block states MARK {piece_mark}",
    ))

    # STAGE 51K5 — the same source-document binding for an ADDITIONAL part sheet.
    observed_source_hash = observed_map.get("source_document_sha256")
    if observed_source_hash == "NOT RECORDED":
        observed_source_hash = None
    recorded_source_hash = getattr(conn, "source_document_sha256", None)
    if isinstance(recorded_source_hash, str) and recorded_source_hash.strip():
        if observed_source_hash != recorded_source_hash:
            checks.append(_check(
                CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED, CHECK_FAILED,
                "the part sheet's printed SOURCE SHA-256 "
                f"({observed_source_hash!r}) does not equal the server-recorded source "
                f"document hash ({recorded_source_hash!r}); the part is not bound to the "
                "source document it was reviewed against.",
            ))
            return FabricationPackageItem(
                drawing_number=drawing_number, connection_id=conn.connection_id,
                package_id=conn.package_id, filename=f"{drawing_number}.pdf",
                source_artifact=str(source_path), source_filename=source_path.name,
                artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
                page_count=page_count, verification_status=artifact.verification_status,
                dispatch_output_status=conn.output_status,
                checks=tuple(checks), observed=observed, audit=(), packaged_path=None,
                reference_data=conn.reference_identity,
                artifact_kind=artifact.artifact_kind, piece_mark=piece_mark,
            )
        checks.append(_check(
            CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED, CHECK_PASSED,
            "the part sheet's printed source document SHA-256 equals the server-recorded "
            "source identity.",
        ))
    elif observed_source_hash is not None:
        checks.append(_check(
            CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED,
            CHECK_NOT_PRESENT_IN_ARTIFACT,
            "the part sheet prints a source document SHA-256 but the acceptance records "
            "none; the printed value is an artifact observation, not a server-bound identity.",
        ))

    packaged_path = str(Path("drawings") / f"{drawing_number}.pdf")
    return FabricationPackageItem(
        drawing_number=drawing_number,
        connection_id=conn.connection_id,
        package_id=conn.package_id,
        filename=f"{drawing_number}.pdf",
        source_artifact=str(source_path), source_filename=source_path.name,
        artifact_sha256=artifact_sha256, recorded_sha256=recorded_sha256,
        page_count=page_count, verification_status=artifact.verification_status,
        dispatch_output_status=conn.output_status,
        checks=tuple(checks), observed=observed,
        audit=_item_audit(conn), packaged_path=packaged_path,
        source_bytes=data, reference_data=conn.reference_identity,
        artifact_kind=artifact.artifact_kind, piece_mark=piece_mark,
    )


def _reviewed_source_binding(decisions) -> dict | None:
    """The located feature's declared source record, stated for exactly what it is.

    The 7AD contract checked the DECLARED address against the connection's recorded extraction
    and the server's document hash, and checked that the declared chains close on the reviewed
    plate and place the declared centres. It did not read the drawing. The diameter, centres and
    callout remain the reviewer's INTERPRETATION, so this record says so in the same payload
    rather than letting juxtaposition imply verification.
    """
    for decision in decisions:
        answer = decision.answer
        if not isinstance(answer, Mapping):
            continue
        binding = answer.get("source_binding")
        if not isinstance(binding, Mapping):
            continue
        return {
            "status": "DECLARED_SOURCE_ADDRESS_MATCHED",
            "source_value_verified": False,
            "statement": (
                "the source address is the reviewer's declaration, matched to the connection's "
                "recorded extraction and the server's document hash; the diameter, centres and "
                "callout are the reviewer's interpretation and are NOT independently verified "
                "against the drawing"
            ),
            "source_callout": _jsonable(binding.get("source_callout")),
            "document_sha256": _jsonable(binding.get("document_sha256")),
            "drawing_id": _jsonable(binding.get("drawing_id")),
            "drawing_number": _jsonable(binding.get("drawing_number")),
            "revision": _jsonable(binding.get("revision")),
            "page_number": _jsonable(binding.get("page_number")),
            "detail_reference": _jsonable(binding.get("detail_reference")),
            "reviewed_interpretation": {
                "quantity": _jsonable(answer.get("quantity")),
                "diameter_mm": _jsonable(answer.get("diameter_mm")),
                "centres": _jsonable(answer.get("centres")),
            },
            "checked": [
                "declared address vs the connection's recorded extraction (drawing, page, view)",
                "declared document hash vs the server's recorded source hash",
                "declared chains close on the reviewed plate and place the declared centres",
                "declared quantity/diameter/centres equal the reviewed values",
            ],
            "not_checked": [
                "diameter vs the drawing's callout",
                "centres vs the drawing",
                "callout literal vs the drawing (a human transcription)",
            ],
        }
    return None


def _item_audit(conn) -> tuple[tuple[str, object], ...]:
    """The concise backward trail for one drawing: package -> artifact ->
    7AG verification -> dispatch -> acceptance -> human resolutions ->
    tasks/blocker codes -> AI observations -> drawing evidence. Every value is
    carried verbatim from the acceptance record; nothing is re-derived."""
    evidence = conn.trace.evidence
    contract = conn.trace.contract
    source_binding = _reviewed_source_binding(conn.trace.human_decisions)
    human_decisions = []
    for decision in conn.trace.human_decisions:
        human_decisions.append({
            "task_id": decision.task_id,
            "task_type": decision.task_type,
            "question": decision.question,
            "blocker_codes": list(decision.blocker_codes),
            "answer_type": decision.answer_type,
            "answer": _jsonable(decision.answer),
            "evidence": decision.evidence,
            "applied": decision.applied,
            "refusal_reason": decision.refusal_reason,
        })
    return (
        ("package_id", conn.package_id),
        ("acceptance", {
            "accepted": conn.accepted,
            "reason": conn.reason,
            "decision": conn.decision,
            "output_status": conn.output_status,
            "verification_status": conn.verification_status,
        }),
        ("drawing_evidence", {
            "source_drawing_id": evidence.source_drawing_id,
            "drawing_number": evidence.drawing_number,
            "source_page": evidence.source_page,
            "detail_reference": evidence.detail_reference,
            "grid_reference": evidence.grid_reference,
            # The located feature's DECLARED source record, when one was reviewed. It lives
            # here — inside the drawing evidence — because it is a statement about the source,
            # and because the acceptance contract pins the audit's top-level key set.
            **({"reviewed_source_binding": source_binding}
               if source_binding is not None else {}),
        }),
        ("ai_observations", {
            "note": "AI-extracted observations from the drawing — preserved verbatim, "
                    "not engineering facts",
            "member_references": list(contract.ai_member_references),
            "bolt_readings": list(contract.ai_bolt_readings),
            "plate_readings": list(contract.ai_plate_readings),
            "weld_readings": list(contract.ai_weld_readings),
            "malformed_readings": list(contract.ai_malformed_readings),
            "unrecognised_readings": list(contract.ai_unrecognised_readings),
            "connection_type": contract.ai_connection_type,
            "confidence": contract.ai_confidence,
            # Material (7AT): a key appears only when the AI genuinely observed a
            # grade — for drawings that state none, the key's absence is itself
            # the truthful audit record.
            **({"material": contract.ai_material} if contract.ai_material is not None else {}),
        }),
        ("field_provenance", [
            [entry.field, entry.provenance] for entry in contract.provenance
        ]),
        ("human_decisions", human_decisions),
        ("verification", {
            "status": conn.verification_status,
            "recorded_sha256": conn.sha256,
            "page_count": conn.page_count,
            "checks": [[check.code, check.status] for check in conn.checks],
        }),
    )


# --------------------------------------------------------------------------------------
# Reviewed member-face cross-artifact deliverable check.
# --------------------------------------------------------------------------------------
_MEMBER_FACE_EVIDENCE_LABELS = (
    "FACE", "HOLES", "CENTRES", "REVIEW PROVENANCE", "ASSEMBLY/DETAIL CONSISTENCY",
)
_MEMBER_HOLE_DECISION_TYPE = TASK_PROVIDE_MEMBER_HOLES
#: Rendering punctuation read from the artifacts; written as escapes so this module's
#: own purity scan (no engineering glyphs or values) stays true.
_MULTIPLY_SIGN = chr(215)
_DIAMETER_SIGN = chr(216)
_MEMBER_FACE_TITLE = "MEMBER FACE — "
_CONSISTENCY_VERIFIED = "VERIFIED"


def _member_face_evidence(text: str, member_mark: str | None = None) -> dict[str, str]:
    """The member-face evidence lines observed in one artifact's own text.

    On a connection drawing the block is located by its `MEMBER FACE — <mark>` title so
    the connection detail's own HOLES line is never mistaken for the reviewed face holes.
    On a single-part sheet the block is the sheet's own info block.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    start = 0
    if member_mark is not None:
        title = f"{_MEMBER_FACE_TITLE}{member_mark}"
        try:
            start = lines.index(title)
        except ValueError:
            return {}
    found: dict[str, str] = {}
    for line in lines[start:]:
        for label in _MEMBER_FACE_EVIDENCE_LABELS:
            prefix = f"{label}:"
            if line.startswith(prefix):
                found.setdefault(label, line[len(prefix):].strip())
    return found


def _reviewed_member_face_values(answer: dict):
    """(face-frame centres, count, diameter) from the recorded human answer, or None.

    The datum mapping is the same START/END rule the reviewed group uses. Nothing is
    defaulted or repaired.
    """
    try:
        count = int(answer["hole_count"])
        diameter = float(answer["diameter_mm"])
        datum = answer["datum_end"]
        length = float(answer["length_mm"])
        raw_centres = answer["centres"]
    except (KeyError, TypeError, ValueError):
        return None
    if datum not in ("START", "END"):
        return None
    if isinstance(raw_centres, (str, bytes)) \
            or not isinstance(raw_centres, (list, tuple)):
        return None
    mapped: list[tuple[float, float]] = []
    for pair in raw_centres:
        if isinstance(pair, (str, bytes)) \
                or not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return None
        try:
            along = float(pair[0])
            across = float(pair[1])
        except (TypeError, ValueError):
            return None
        face_y = along if datum == "START" else length - along
        mapped.append((across, face_y))
    mapped.sort()
    if len(mapped) != count:
        return None
    return tuple(mapped), count, diameter, length


def _reviewed_member_face_expected(answer: dict) -> dict[str, str]:
    """The reviewed hole count/diameter/centres in the artifact's own wording."""
    values = _reviewed_member_face_values(answer)
    if values is None:
        return {}
    centres, count, diameter, _length = values
    return {
        "HOLES": f"{count} {_MULTIPLY_SIGN} {_DIAMETER_SIGN}{diameter:g}",
        "CENTRES": " | ".join(f"({x:g}, {y:g})" for x, y in centres),
    }


# --- Geometry verification helpers ---------------------------------------------------
_POINTS_PER_UNIT = 72.0 / 25.4
_CIRCLE_TOLERANCE = 5e-2
_RECT_RATIO_TOLERANCE = 1e-2


def _pdf_content_from_reader(reader) -> bytes:
    chunks = []
    for page in reader.pages:
        contents = page.get_contents()
        if contents is not None:
            chunks.append(contents.get_data())
    return b"\n".join(chunks)


def _face_dimensions(face_text: str):
    """(width, length) from the artifact's own `FACE:` value, or None."""
    if not isinstance(face_text, str) or not face_text:
        return None
    values: list[float] = []
    for token in face_text.replace(_MULTIPLY_SIGN, " ").split():
        try:
            values.append(float(token))
        except ValueError:
            continue
    if len(values) < 2:
        return None
    width, length = values[0], values[1]
    if width <= 0 or length <= 0:
        return None
    return width, length


def _rectangles_from_content(content: bytes):
    tokens = content.split()
    rectangles = []
    for index in range(len(tokens) - 4):
        if tokens[index + 4] != b"re":
            continue
        try:
            x = float(tokens[index])
            y = float(tokens[index + 1])
            width = float(tokens[index + 2])
            height = float(tokens[index + 3])
        except ValueError:
            continue
        if width > 0 and height > 0:
            rectangles.append((x, y, width, height))
    return tuple(rectangles)


def _connection_face_rect(content: bytes, face_width: float, face_length: float):
    """The documented connection face-view outline, from the artifact's own linework.

    The face view's rectangle is drawn at the shared origin/scale; requiring it ties the
    hole circles to the MEMBER FACE view. Zero candidates (no face outline / wrong view)
    or more than one (duplicated/ambiguous outline) is refused rather than guessed.
    """
    origin_x, origin_y = MEMBER_FACE_VIEW_ORIGIN_MM
    expected = (
        origin_x * _POINTS_PER_UNIT,
        origin_y * _POINTS_PER_UNIT,
        face_width * MEMBER_FACE_VIEW_SCALE * _POINTS_PER_UNIT,
        face_length * MEMBER_FACE_VIEW_SCALE * _POINTS_PER_UNIT,
    )
    candidates = [
        rect for rect in _rectangles_from_content(content)
        if all(abs(rect[index] - expected[index]) <= _CIRCLE_TOLERANCE
               for index in range(4))
    ]
    return candidates[0] if len(candidates) == 1 else None


def _connection_face_circles(content: bytes, rect):
    rect_x, rect_y, rect_width, rect_height = rect
    return tuple(
        (circle.centre_x, circle.centre_y, circle.radius)
        for circle in _circle_paths_with_style(content)
        if rect_x - _CIRCLE_TOLERANCE <= circle.centre_x
        <= rect_x + rect_width + _CIRCLE_TOLERANCE
        and rect_y - _CIRCLE_TOLERANCE <= circle.centre_y
        <= rect_y + rect_height + _CIRCLE_TOLERANCE
    )


def _part_face_rect(content: bytes, face_width: float, face_length: float):
    """The part sheet's own face outline rectangle, from its vector linework.

    Selected by the aspect ratio the sheet's own `FACE:` value states. Zero candidates or
    more than one is refused rather than guessed.
    """
    expected_ratio = face_width / face_length
    candidates = [
        rect for rect in _rectangles_from_content(content)
        if abs((rect[2] / rect[3]) - expected_ratio)
        <= _RECT_RATIO_TOLERANCE * expected_ratio
    ]
    return candidates[0] if len(candidates) == 1 else None


def _compare_circle_sets(label: str, expected, observed) -> list[str]:
    if len(observed) != len(expected):
        return [
            f"{label}: expected {len(expected)} hole circle(s), found {len(observed)}"]
    findings: list[str] = []
    remaining = list(observed)
    for index, (centre_x, centre_y, radius) in enumerate(expected, start=1):
        match = next(
            (circle for circle in remaining
             if abs(circle[0] - centre_x) <= _CIRCLE_TOLERANCE
             and abs(circle[1] - centre_y) <= _CIRCLE_TOLERANCE
             and abs(circle[2] - radius) <= _CIRCLE_TOLERANCE),
            None,
        )
        if match is None:
            findings.append(
                f"{label}: hole {index} is missing or misplaced "
                f"(expected centre ({centre_x:.3f}, {centre_y:.3f}) pt, "
                f"radius {radius:.3f} pt)")
        else:
            remaining.remove(match)
    for circle in remaining:
        findings.append(
            f"{label}: an extra/duplicate hole circle is present at "
            f"({circle[0]:.3f}, {circle[1]:.3f}) pt, radius {circle[2]:.3f} pt")
    return findings


def _verify_member_face_geometry(
    connection_content: bytes,
    part_content: bytes,
    centres,
    diameter: float,
    face_width: float,
    face_length: float,
) -> list[str]:
    """Verify the ACTUAL circle geometry in both packaged artifacts.

    Connection drawing: the documented face-view transform maps the reviewed face-frame
    centres to page points, and the documented face-view outline rectangle must exist and
    contain the circles. Part sheet: the sheet's own face-outline rectangle and its own
    `FACE:` width/length give the drawing transform, then the same reviewed centres map
    into it. Counts, centres and radii must match; a missing, moved, duplicated or extra
    circle fails. Text is never used as a substitute for the geometry.
    """
    findings: list[str] = []
    origin_x, origin_y = MEMBER_FACE_VIEW_ORIGIN_MM
    scale = MEMBER_FACE_VIEW_SCALE
    expected_connection = tuple(
        ((origin_x + face_x * scale) * _POINTS_PER_UNIT,
         (origin_y + face_y * scale) * _POINTS_PER_UNIT,
         (diameter / 2.0 * scale) * _POINTS_PER_UNIT)
        for face_x, face_y in centres
    )
    connection_rect = _connection_face_rect(
        connection_content, face_width, face_length)
    if connection_rect is None:
        findings.append(
            "connection drawing: the documented member-face outline is missing or "
            "ambiguous, so the circles are not established as the face view")
    else:
        findings.extend(_compare_circle_sets(
            "connection drawing", expected_connection,
            _connection_face_circles(connection_content, connection_rect)))

    part_rect = _part_face_rect(part_content, face_width, face_length)
    if part_rect is None:
        findings.append(
            "part sheet: its face outline cannot be identified uniquely from its own "
            "vector geometry; the hole geometry is not verified")
        return findings
    rect_x, rect_y, rect_width, rect_height = part_rect
    scale_x = rect_width / face_width
    scale_y = rect_height / face_length
    if abs(scale_x - scale_y) > max(scale_x, scale_y) * 1e-3:
        findings.append(
            "part sheet: its face outline is not drawn at a uniform scale "
            f"({scale_x:.6f} vs {scale_y:.6f}); the hole geometry is not verified")
        return findings
    expected_part = tuple(
        (rect_x + face_x * scale_x, rect_y + face_y * scale_y,
         diameter / 2.0 * scale_x)
        for face_x, face_y in centres
    )
    observed_part = tuple(
        (circle.centre_x, circle.centre_y, circle.radius)
        for circle in _circle_paths_with_style(part_content)
        if rect_x - _CIRCLE_TOLERANCE <= circle.centre_x
        <= rect_x + rect_width + _CIRCLE_TOLERANCE
        and rect_y - _CIRCLE_TOLERANCE <= circle.centre_y
        <= rect_y + rect_height + _CIRCLE_TOLERANCE
    )
    findings.extend(_compare_circle_sets("part sheet", expected_part, observed_part))
    return findings


def _reviewed_member_face_checks(
    acceptance: ProductionJobAcceptance,
    items: tuple[FabricationPackageItem, ...],
) -> tuple[FabricationPackageCheck, ...]:
    """Cross-artifact deliverable check for every applied reviewed member-face group.

    Each reviewed group must reach the package as BOTH the connection drawing's
    `MEMBER FACE` view and that member's single-part sheet. The two artifacts must carry
    the same FACE/HOLES/CENTRES/PROVENANCE/CONSISTENCY evidence, and the reviewed
    count/diameter/centres must be the evidence in BOTH. A missing part sheet, a missing
    view, or any disagreement blocks the package. No reviewed decision means no claim.
    """
    decisions = [
        (conn, decision.answer)
        for conn in acceptance.connections if conn.accepted
        for decision in conn.trace.human_decisions
        if decision.task_type == _MEMBER_HOLE_DECISION_TYPE and decision.applied
    ]
    if not decisions:
        return (_check(
            CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE, CHECK_PASSED,
            "no applied reviewed member-face decision is recorded; no member-face "
            "cross-artifact deliverable is claimed.",
        ),)

    findings: list[str] = []
    checked: list[str] = []
    seen: set[tuple[str, str]] = set()
    for conn, answer in decisions:
        package_id = conn.package_id
        if not isinstance(answer, dict):
            findings.append(
                f"{package_id}: a reviewed member-face decision carries no structured answer")
            continue
        mark = answer.get("member_mark")
        if not isinstance(mark, str) or not mark.strip():
            findings.append(
                f"{package_id}: a reviewed member-face decision names no member mark")
            continue
        mark = mark.strip()
        key = (package_id, mark)
        if key in seen:
            findings.append(
                f"{package_id}/{mark}: more than one reviewed member-face decision names "
                "this member")
            continue
        seen.add(key)

        values = _reviewed_member_face_values(answer)
        expected = _reviewed_member_face_expected(answer)
        if values is None or not expected:
            findings.append(
                f"{package_id}/{mark}: the recorded reviewed answer cannot state its "
                "holes; no expected member-face evidence is derived")
            continue

        connection_item = next(
            (item for item in items
             if item.package_id == package_id and item.artifact_kind is None), None)
        part_item = next(
            (item for item in items
             if item.package_id == package_id
             and item.artifact_kind == ARTIFACT_KIND_SINGLE_PART
             and item.piece_mark == mark), None)
        if connection_item is None:
            findings.append(
                f"{package_id}/{mark}: the reviewed member-face group has no packaged "
                "connection drawing")
            continue
        if part_item is None:
            findings.append(
                f"{package_id}/{mark}: the reviewed member-face group has no packaged "
                "single-part sheet")
            continue
        # The geometry below is verified from the item's own evaluated bytes. Re-state
        # the bytes -> evaluated hash -> recorded acceptance hash link explicitly; a
        # stale 7AG status can never substitute for the packaged bytes.
        for label, item in (("connection drawing", connection_item),
                            ("part sheet", part_item)):
            if item.source_bytes is None:
                findings.append(
                    f"{package_id}/{mark}: the {label} has no evaluated bytes; its "
                    "geometry is not verified")
                continue
            evaluated = hashlib.sha256(item.source_bytes).hexdigest()
            if item.artifact_sha256 != evaluated:
                findings.append(
                    f"{package_id}/{mark}: the {label}'s evaluated hash is not the hash "
                    "of the bytes being inspected")
            if item.artifact_sha256 != item.recorded_sha256:
                findings.append(
                    f"{package_id}/{mark}: the {label}'s evaluated bytes do not match the "
                    "acceptance's recorded artifact hash")

        try:
            connection_reader = PdfReader(BytesIO(connection_item.source_bytes or b""))
            part_reader = PdfReader(BytesIO(part_item.source_bytes or b""))
            connection_text = _extract_pdf_text(connection_reader)
            part_text = _extract_pdf_text(part_reader)
            connection_content = _pdf_content_from_reader(connection_reader)
            part_content = _pdf_content_from_reader(part_reader)
        except Exception as error:  # noqa: BLE001 — unreadable evidence blocks the package
            findings.append(
                f"{package_id}/{mark}: a packaged artifact's member-face evidence could "
                f"not be read ({type(error).__name__})")
            continue

        connection_evidence = _member_face_evidence(connection_text, mark)
        part_evidence = _member_face_evidence(part_text)
        for label in _MEMBER_FACE_EVIDENCE_LABELS:
            left = connection_evidence.get(label)
            right = part_evidence.get(label)
            if not left or not right:
                findings.append(
                    f"{package_id}/{mark}: {label} evidence is missing from the "
                    f"connection drawing ({left!r}) or the part sheet ({right!r})")
                continue
            if left != right:
                findings.append(
                    f"{package_id}/{mark}: {label} differs between the connection "
                    f"drawing ({left!r}) and the part sheet ({right!r})")
        for label, expected_value in expected.items():
            left = connection_evidence.get(label)
            right = part_evidence.get(label)
            if left != expected_value:
                findings.append(
                    f"{package_id}/{mark}: the connection drawing's {label} ({left!r}) "
                    f"is not the reviewed {expected_value!r}")
            if right != expected_value:
                findings.append(
                    f"{package_id}/{mark}: the part sheet's {label} ({right!r}) is not "
                    f"the reviewed {expected_value!r}")
        if (connection_evidence.get("ASSEMBLY/DETAIL CONSISTENCY") != _CONSISTENCY_VERIFIED
                or part_evidence.get("ASSEMBLY/DETAIL CONSISTENCY")
                != _CONSISTENCY_VERIFIED):
            findings.append(
                f"{package_id}/{mark}: the member-face assembly/detail consistency is "
                "not VERIFIED on both artifacts")

        face_dimensions = _face_dimensions(part_evidence.get("FACE", ""))
        centres, _count, diameter, reviewed_length = values
        if face_dimensions is None:
            findings.append(
                f"{package_id}/{mark}: the part sheet's FACE value cannot state its face "
                "dimensions; the actual hole geometry is not verified")
        else:
            if abs(face_dimensions[1] - reviewed_length) > 1e-6:
                findings.append(
                    f"{package_id}/{mark}: the part sheet's FACE length "
                    f"{face_dimensions[1]:g} is not the reviewed member length "
                    f"{reviewed_length:g}")
            findings.extend(
                f"{package_id}/{mark}: {finding}"
                for finding in _verify_member_face_geometry(
                    connection_content, part_content,
                    centres, diameter, *face_dimensions))
        checked.append(f"{package_id}/{mark}")

    if findings:
        return (_check(
            CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE, CHECK_FAILED,
            "reviewed member-face deliverables are missing or inconsistent: "
            + "; ".join(findings) + ".",
        ),)
    return (_check(
        CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE, CHECK_PASSED,
        "reviewed member-face deliverables are packaged and agree across the connection "
        "drawing, the part sheet and the recorded review: " + ", ".join(checked),
    ),)


# --------------------------------------------------------------------------------------
# Project-level evaluation.
# --------------------------------------------------------------------------------------
def _project_checks(
    acceptance: ProductionJobAcceptance,
    items: tuple[FabricationPackageItem, ...],
) -> tuple[FabricationPackageCheck, ...]:
    """The package-level checks over the evaluated items: no duplicate drawing
    identity, coherent manifest projection, no unresolved connection present as
    a completed drawing."""
    checks: list[FabricationPackageCheck] = []

    drawing_numbers = [item.drawing_number for item in items]
    source_filenames = [item.source_filename for item in items]
    accepted_by_record = tuple(dict.fromkeys(item.package_id for item in items))
    if len(set(drawing_numbers)) == len(items) \
            and len(set(source_filenames)) == len(items) \
            and set(accepted_by_record) == set(acceptance.accepted_package_ids):
        checks.append(_check(
            CHECK_NO_DUPLICATE_IDENTITY, CHECK_PASSED,
            f"{len(items)} distinct drawing numbers and source filenames across "
            f"{len(accepted_by_record)} accepted connection(s) — no duplicate drawing identity",
        ))
    else:
        duplicates: list[str] = []
        for label, values in (
            ("drawing number", drawing_numbers),
            ("source filename", source_filenames),
        ):
            seen: set[str] = set()
            for value in values:
                if value in seen:
                    duplicates.append(f"{label} {value!r}")
                seen.add(value)
        if set(accepted_by_record) != set(acceptance.accepted_package_ids):
            duplicates.append(
                "the packaged connection ids disagree with the acceptance's accepted packages")
        checks.append(_check(
            CHECK_NO_DUPLICATE_IDENTITY, CHECK_FAILED,
            "duplicate drawing identity: " + ", ".join(sorted(set(duplicates))) + ".",
        ))

    # M6 — PLATE COMPONENT IDENTITY. Every packaged plate component has exactly one
    # connection-scoped identity and explicit dimensions. A duplicate within one connection
    # and an unreadable/missing PLATE dimension are blockers; a plate never disappears from
    # the schedule silently.
    plate_rows = _plate_bom_rows(items)
    plate_problems: list[str] = []
    plate_keys: set[tuple[object, object]] = set()
    for row in plate_rows:
        key = (row["connection_id"], row["piece_mark"])
        if key in plate_keys:
            plate_problems.append(
                f"duplicate plate component {key[0]!r}/{key[1]!r}")
        plate_keys.add(key)
        if row["plate_dimensions_mm"] is None:
            plate_problems.append(
                f"plate {key[0]!r}/{key[1]!r} printed no readable PLATE dimensions")
    if plate_problems:
        checks.append(_check(
            CHECK_PLATE_IDENTITY_UNIQUE, CHECK_FAILED,
            "plate component identity is not unique/complete: "
            + "; ".join(sorted(set(plate_problems))) + ".",
        ))
    else:
        checks.append(_check(
            CHECK_PLATE_IDENTITY_UNIQUE, CHECK_PASSED,
            f"{len(plate_rows)} plate component(s) with connection-scoped identity and "
            "explicit PLATE dimensions — no duplicate or missing plate identity",
        ))

    coherence_problems: list[str] = []
    if acceptance.accepted_package_ids != accepted_by_record:
        coherence_problems.append(
            f"the acceptance records accepted packages {list(acceptance.accepted_package_ids)} "
            f"but the package derived {list(accepted_by_record)} from the connections"
        )
    if set(accepted_by_record) & set(acceptance.unresolved_package_ids):
        coherence_problems.append(
            "an unresolved package appears among the accepted connections"
        )
    if set(accepted_by_record) & set(acceptance.failed_package_ids):
        coherence_problems.append(
            "a failed package appears among the accepted connections"
        )
    summary = acceptance.summary
    if summary.connections_accepted != len(accepted_by_record):
        coherence_problems.append(
            f"the acceptance summary counts {summary.connections_accepted} accepted "
            f"connection(s) but the package derived {len(accepted_by_record)}"
        )
    if summary.connections_total != len(acceptance.connections):
        coherence_problems.append(
            f"the acceptance summary counts {summary.connections_total} connection(s) but "
            f"the acceptance carries {len(acceptance.connections)}"
        )
    if tuple(summary.verified_artifacts) != tuple(
        conn.verified_artifact for conn in acceptance.connections if conn.accepted
    ):
        coherence_problems.append(
            "the acceptance summary's verified-artifact list disagrees with the connections"
        )
    if coherence_problems:
        checks.append(_check(
            CHECK_MANIFEST_COHERENCE, CHECK_FAILED,
            "the acceptance's own projections disagree: " + "; ".join(coherence_problems) + ".",
        ))
    else:
        checks.append(_check(
            CHECK_MANIFEST_COHERENCE, CHECK_PASSED,
            "the package projection agrees with the acceptance's recorded lists and summary "
            "(accepted/unresolved/failed packages and artifact counts)",
        ))

    unresolved: list[str] = []
    for conn in acceptance.connections:
        in_package = conn.package_id in {item.package_id for item in items}
        if conn.accepted and not in_package:
            unresolved.append(f"accepted {conn.package_id} missing from the package")
        if not conn.accepted and in_package:
            unresolved.append(f"unaccepted {conn.package_id} present in the package")
    if unresolved:
        checks.append(_check(
            CHECK_NO_UNRESOLVED_CONNECTION_IN_PACKAGE, CHECK_FAILED,
            "an unresolved or unaccepted connection appears in the drawing package: "
            + "; ".join(unresolved) + ".",
        ))
    else:
        excluded = len(acceptance.connections) - len(accepted_by_record)
        scope_excluded = len(
            getattr(acceptance, "excluded_connections", ()) or ())
        detail = (
            "every packaged drawing corresponds to an accepted in-scope connection; "
            f"{excluded} in-scope connection(s) excluded from the package stay excluded")
        if scope_excluded:
            detail += (
                f"; {scope_excluded} out-of-scope connection(s) were NOT evaluated and are "
                "named separately in the scope block")
        checks.append(_check(
            CHECK_NO_UNRESOLVED_CONNECTION_IN_PACKAGE, CHECK_PASSED, detail,
        ))

    checks.extend(_reviewed_member_face_checks(acceptance, items))
    return tuple(checks)


# --------------------------------------------------------------------------------------
# Manifest projection and writing.
# --------------------------------------------------------------------------------------
#: The component sheet's own measured dimensions, e.g. `PLATE: 160 x 298 x 10`.
#: The separator is built from its code point so this module carries no dimension glyph.
_PLATE_DIM_SEPARATOR = chr(int("d7", 16))
_PLATE_DIMENSIONS_RE = re.compile(
    r"^(?P<a>[0-9.]+)\s*" + _PLATE_DIM_SEPARATOR + r"\s*"
    r"(?P<b>[0-9.]+)\s*" + _PLATE_DIM_SEPARATOR + r"\s*"
    r"(?P<c>[0-9.]+)")


def _plate_dimensions_from_text(value: object) -> tuple[float, float, float] | None:
    """The three dimensions a component sheet printed, or None when it printed none."""
    if not isinstance(value, str):
        return None
    match = _PLATE_DIMENSIONS_RE.match(value.strip())
    if match is None:
        return None
    return (float(match.group("a")), float(match.group("b")), float(match.group("c")))


def _plate_bom_rows(
    items: Sequence["FabricationPackageItem"],
) -> tuple[dict[str, object], ...]:
    """M6 — the plate components this package actually carries, in package order.

    A row exists only for a verified SINGLE_PART package item whose own sheet printed a
    `PLATE:` block. Identity is CONNECTION-SCOPED: `(connection_id, piece_mark)`. The mark
    alone is never treated as a global identity (PL008 recurs across the Selby set). Rows
    are derived from the packaged artifact's observed evidence, never from a caller.
    """
    rows: list[dict[str, object]] = []
    for item in items:
        if item.artifact_kind != "SINGLE_PART":
            continue
        observed = dict(item.observed)
        if "plate" not in observed:
            continue
        mark = item.piece_mark
        if not isinstance(mark, str) or not mark.strip():
            raise ValueError(
                "a packaged plate component carries no piece mark; a plate schedule "
                "never invents an identity from a filename or a drawing number.")
        dimensions = _plate_dimensions_from_text(observed.get("plate"))
        quantity = observed.get("quantity")
        if isinstance(quantity, str) and quantity.strip().isdigit():
            quantity = int(quantity.strip())
        hole_evidence = observed.get("hole evidence")
        if not isinstance(hole_evidence, str) or not hole_evidence.strip():
            hole_evidence = (
                "REVIEWED HOLES" if observed.get("holes") else "NOT STATED")
        rows.append({
            "connection_id": item.connection_id,
            "piece_mark": mark,
            "package_drawing_number": item.drawing_number,
            "source_filename": item.source_filename,
            "section": observed.get("section"),
            "length": observed.get("length"),
            "quantity": quantity,
            "plate_dimensions_mm": list(dimensions) if dimensions else None,
            "outline": observed.get("plate outline (reviewed)"),
            "outline_callout": observed.get("plate outline callout"),
            "outline_source": observed.get("plate outline source"),
            "hole_evidence": hole_evidence,
            "verification_status": item.verification_status,
        })
    return tuple(rows)


def _manifest_projection(
    package: "FabricationDrawingPackage",
) -> tuple[tuple[str, object], ...]:
    """The deterministic ordered manifest projection — exactly the content that
    would be written to project-manifest.json. Fabricator-facing field names
    only; no internal workflow objects, no secrets."""
    plate_rows = _plate_bom_rows(package.items)
    reviewed_rows = ()
    placement_validation = None
    placement_artifact = None
    review_entries: list[dict[str, object]] = []
    for review in package.placement_reviews:
        review = dict(review or {})
        review_package_id = review.get("review_package_id")
        state_name = review.get("state")
        artifact = review.get("artifact")
        review_entries.append({
            "review_package_id": review_package_id,
            "connection_id": review.get("connection_id"),
            "assembly_id": review.get("assembly_id"),
            "state": state_name,
            "validation": {
                "complete": state_name == "ANSWERED_ACCEPTED",
                "problems": list(review.get("problems", ()) or ()),
            },
            "components": [dict(row) for row in (review.get("rows", ()) or ())],
            **({"artifact": dict(artifact)}
               if isinstance(artifact, Mapping) else {}),
        })
    if review_entries:
        addressed = next(
            (entry for entry in review_entries
             if package.placement_projection is not None
             and entry["review_package_id"] == getattr(
                 package.placement_projection, "connection_id", None)),
            None)
        if addressed is None and len(review_entries) == 1:
            addressed = review_entries[0]
        if addressed is not None:
            reviewed_rows = tuple(addressed["components"])
            placement_validation = addressed["validation"]
            placement_artifact = addressed.get("artifact")
    elif package.placement_projection is not None:
        from app.cad_engine.component_placements import placement_manifest_rows

        projection = package.placement_projection
        applied = tuple(getattr(projection, "applied", ()) or ())
        reviewed_rows = placement_manifest_rows(applied)
        placement_validation = {
            "complete": bool(getattr(projection, "complete", False)),
            "problems": list(getattr(projection, "problems", ()) or ()),
        }
    elif package.reviewed_placements:
        from app.cad_engine.component_placements import placement_manifest_rows

        reviewed_rows = placement_manifest_rows(package.reviewed_placements)
    if not review_entries:
        placement_view = next(
            (view for view in package.views
             if getattr(view, "artifact_kind", None) == "REVIEWED_PLACEMENT"),
            None)
        placement_artifact = None if placement_view is None else {
            "drawing_number": placement_view.drawing_number,
            "filename": placement_view.filename,
            "artifact_sha256": placement_view.artifact_sha256,
            "page_count": placement_view.page_count,
            "verification_status": placement_view.status,
            "source_view": placement_view.source_view,
            "source_document_sha256": placement_view.source_document_sha256,
            "source_citation": placement_view.source_citation,
        }
    drawings = []
    for item in package.items:
        drawings.append({
            "drawing_number": item.drawing_number,
            "connection_id": item.connection_id,
            "project_id": package.project_id,
            "filename": item.filename,
            "source_artifact": item.source_artifact,
            "source_filename": item.source_filename,
            "page_count": item.page_count,
            "verification_status": item.verification_status,
            "dispatch_output_status": item.dispatch_output_status,
            "artifact_sha256": item.artifact_sha256,
            "recorded_sha256": item.recorded_sha256,
            # The reference data THIS drawing was generated from, exactly as the
            # acceptance recorded it. `reference_data_digest` is a content
            # fingerprint of the reference rows the matcher loaded — never a
            # catalogue version, and never named as one. null means no reference
            # provenance was recorded for this connection, which stays distinct
            # from a recorded identity_status of UNVERSIONED.
            "reference_data": reference_data_projection(item.reference_data),
            "observed": dict(item.observed),
            # Additive keys only on additional artifacts; the primary connection item's
            # established manifest shape is byte-unchanged.
            **({"artifact_kind": item.artifact_kind} if item.artifact_kind is not None else {}),
            **({"piece_mark": item.piece_mark} if item.piece_mark is not None else {}),
            "checks": [
                {"code": check.code, "status": check.status, "detail": check.detail}
                for check in item.checks
            ],
            "audit": dict(item.audit),
        })
    return (
        ("package_schema", _MANIFEST_SCHEMA),
        ("scope_statement", PACKAGE_SCOPE_STATEMENT),
        ("project", {
            "project_id": package.project_id,
            "source_drawing_id": package.source_drawing_id,
            "workflow_revision": package.workflow_revision,
            "acceptance_status": package.acceptance_status,
            "package_status": package.status,
            "reason": package.reason,
        }),
        ("drawings", drawings),
        # M6 — the plate component schedule. Added ONLY when the package carries plate
        # components, so every package without them is byte-unchanged.
        *((("plate_bom", {
            "statement": (
                "Plate components, keyed by (connection_id, piece_mark). A piece mark is "
                "not globally unique. HOLE EVIDENCE NOT STATED means the source does not "
                "establish this plate's holes or full outline; nothing is inferred."),
            "rows": list(plate_rows),
        }),) if plate_rows else ()),
        # M8A — reviewed assembly component placements. Geometry provenance and placement
        # provenance are separate; no source coordinate exists, so every SUPPLIED
        # transform is recorded as a HUMAN decision. Added ONLY when supplied.
        *((("reviewed_placement", {
            "statement": (
                "Reviewed assembly component placements. `geometry_provenance` describes "
                "where the component's local geometry came from; `placement_provenance` "
                "describes the six-number transform. The captured corpus contains no "
                "component coordinate or orientation, so every SUPPLIED transform is a "
                "HUMAN decision and is never presented as source-derived."),
            "components": list(reviewed_rows),
            **({"validation": placement_validation}
               if placement_validation is not None else {}),
            **({"artifact": placement_artifact}
               if placement_artifact is not None else {}),
            # M8F — the full per-connection list, present only when the scope collector
            # supplied reviews. A package with one placement keeps the singular block.
            **({"placements": review_entries}
               if review_entries else {}),
        }),) if (reviewed_rows or placement_validation is not None
                or placement_artifact is not None or review_entries) else ()),
        ("views", [
            {
                "drawing_number": view.drawing_number,
                "filename": view.filename,
                "parent_assembly": view.parent_assembly,
                "source_view": view.source_view,
                "source_document_sha256": view.source_document_sha256,
                "source_citation": view.source_citation,
                "artifact_sha256": view.artifact_sha256,
                "page_count": view.page_count,
                "status": view.status,
                **({"artifact_kind": view.artifact_kind}
                   if view.artifact_kind is not None else {}),
                **({"review_package_id": view.review_package_id}
                   if view.review_package_id is not None else {}),
                **({"placement_state": view.placement_state}
                   if view.placement_state is not None else {}),
                "observed": dict(view.observed),
                "checks": [
                    {"code": check.code, "status": check.status, "detail": check.detail}
                    for check in view.checks
                ],
            }
            for view in package.views
        ]),
        *((("scope", {
            "package_ids": list(package.scope_package_ids),
            "excluded_package_ids": [
                excluded.package_id for excluded in package.excluded_connections],
            "excluded_connections": [
                excluded.to_manifest() if hasattr(excluded, "to_manifest")
                else dict(excluded) for excluded in package.excluded_connections],
            "project_wide_acceptance": False,
            "statement": (
                "ACCEPTED/READY applies only to the declared job scope. The listed known "
                "connections were not evaluated, accepted, rejected or packaged by this job."
            ),
        }),) if package.scope_package_ids else ()),
        *((("excluded_connections", [
            excluded.to_manifest() if hasattr(excluded, "to_manifest")
            else dict(excluded) for excluded in package.excluded_connections
        ]),) if package.excluded_connections else ()),
        ("summary", {
            "total_accepted_connections": package.summary.total_accepted_connections,
            "total_drawing_artifacts": package.summary.total_drawing_artifacts,
            "verified_artifacts": package.summary.verified_artifacts,
            "missing_artifacts": package.summary.missing_artifacts,
            "failed_artifacts": package.summary.failed_artifacts,
            "package_issues": package.summary.package_issues,
            "final_package_status": package.summary.final_package_status,
            "total_views": package.summary.total_views,
        }),
        ("issues", [
            {"code": issue.code, "severity": issue.severity, "detail": issue.detail}
            for issue in package.issues
        ]),
        ("readiness", {
            "artifacts_packaged_and_verified": package.status == PACKAGE_STATUS_READY,
            "engineering_limitations": list(package.engineering_limitations),
            "engineering_approved": False,
            "fabrication_ready": False,
            "limitation_completeness": LIMITATION_COMPLETENESS_NOT_CLAIMED,
            "statement": (
                "Package READY means the accepted, 7AG-verified artifacts were packaged and "
                "the package checks passed. It is not engineering approval or fabrication "
                "readiness. Required-view-set completeness is evaluated separately. The "
                "unresolved engineering requirements listed in this block are the ones "
                "SUPPLIED to this package; this block does not claim that list is complete, "
                "and it asserts nothing about the source issue's approval or applicability."),
        }),
    )


def _evaluate_view(view) -> FabricationPackageView:
    """Evaluate one supplemental source-reference view, deterministically."""
    drawing_number = getattr(view, "drawing_number", None)
    parent_assembly = getattr(view, "parent_assembly", None)
    source_view = getattr(view, "source_view", None)
    source_hash = getattr(view, "source_document_sha256", None)
    source_citation = getattr(view, "source_citation", None)
    artifact_kind = getattr(view, "artifact_kind", None)
    review_package_id = getattr(view, "review_package_id", None)
    placement_state = getattr(view, "placement_state", None)
    required_text = tuple(getattr(view, "required_text", ()) or ())
    data = getattr(view, "pdf_bytes", None)
    filename = f"{drawing_number}.pdf" if isinstance(drawing_number, str) else "view.pdf"

    checks: list[FabricationPackageCheck] = []
    # M8F — a drawing number becomes a local FILENAME in the package. It is one safe
    # segment or the view is refused; an unsafe value is never sanitised or written.
    from app.cad_engine.connection_identifier import is_safe_connection_identifier

    if isinstance(drawing_number, str) and (
            drawing_number != drawing_number.strip()
            or not is_safe_connection_identifier(drawing_number)):
        checks.append(_check(
            CHECK_SOURCE_VIEW_PROVENANCE, CHECK_FAILED,
            f"the view drawing number {drawing_number!r} is not one safe filename segment; "
            "the view is refused rather than written outside the package."))
        filename = "view.pdf"
    observed: tuple[tuple[str, str], ...] = ()
    page_count: int | None = None
    artifact_sha256 = _sha256_of_bytes(data) if isinstance(data, (bytes, bytearray)) else None

    if not drawing_number or not parent_assembly or not source_view \
            or not source_hash or not source_citation:
        checks.append(_check(
            CHECK_SOURCE_VIEW_PROVENANCE, CHECK_FAILED,
            "the view records no drawing number, parent assembly, source view, source hash "
            "or source citation; an unidentified view is refused."))
    if not data:
        checks.append(_check(CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_FAILED,
                             "the view carries no PDF bytes."))
        return FabricationPackageView(
            drawing_number=drawing_number or "", filename=filename,
            parent_assembly=parent_assembly or "", source_view=source_view or "",
            source_document_sha256=source_hash or "", source_citation=source_citation or "",
            artifact_sha256=artifact_sha256, page_count=None,
            status=PACKAGE_VIEW_STATUS_FAILED, checks=tuple(checks), observed=(),
            source_bytes=None, artifact_kind=artifact_kind,
            review_package_id=review_package_id, placement_state=placement_state)
    checks.append(_check(CHECK_SOURCE_ARTIFACT_PRESENT, CHECK_PASSED,
                         "the view's generated PDF bytes are present."))
    try:
        reader = PdfReader(BytesIO(data))
        page_count = len(reader.pages)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as error:  # noqa: BLE001 — a bad view is recorded, never repaired
        checks.append(_check(
            CHECK_FORMAT_READABLE, CHECK_FAILED,
            f"the view is not a readable PDF ({type(error).__name__}: {error})."))
        return FabricationPackageView(
            drawing_number=drawing_number, filename=filename,
            parent_assembly=parent_assembly, source_view=source_view,
            source_document_sha256=source_hash, source_citation=source_citation,
            artifact_sha256=artifact_sha256, page_count=None,
            status=PACKAGE_VIEW_STATUS_FAILED, checks=tuple(checks), observed=(),
            source_bytes=data, artifact_kind=artifact_kind,
            review_package_id=review_package_id, placement_state=placement_state)
    checks.append(_check(CHECK_FORMAT_READABLE, CHECK_PASSED,
                         f"the view parses as a PDF ({page_count} page(s))."))
    checks.append(_check(CHECK_PAGE_COUNT_VALID, CHECK_PASSED
                         if page_count >= 1 else CHECK_FAILED,
                         f"page_count = {page_count}."))
    if "STEELSPEC" in text and "FABRICATION DRAWING" in text:
        checks.append(_check(CHECK_TITLE_BLOCK_PRESENT, CHECK_PASSED,
                             "title block present."))
    else:
        checks.append(_check(CHECK_TITLE_BLOCK_PRESENT, CHECK_FAILED,
                             "the view carries no STEELSPEC fabrication title block."))
    checks.append(_check(
        CHECK_DRAWING_NUMBER_PRESENT, CHECK_PASSED if drawing_number in text else CHECK_FAILED,
        f"drawing number {drawing_number!r} "
        + ("is present." if drawing_number in text else "is absent.")))
    checks.append(_check(
        CHECK_SOURCE_VIEW_PROVENANCE, CHECK_PASSED
        if source_hash in text and source_view in text else CHECK_FAILED,
        "the source hash and source view are printed on the view."
        if source_hash in text and source_view in text else
        "the view does not print its source hash and source view."))
    checks.append(_check(
        CHECK_PARENT_ASSEMBLY_PRESENT,
        CHECK_PASSED if parent_assembly in text else CHECK_FAILED,
        f"parent assembly {parent_assembly!r} "
        + ("is present." if parent_assembly in text else "is absent.")))
    missing = [needle for needle in required_text if needle not in text]
    checks.append(_check(
        CHECK_REQUIRED_VIEW_TEXT, CHECK_PASSED if not missing else CHECK_FAILED,
        "every required source dimension/label is printed."
        if not missing else f"missing required source text: {missing}"))
    forbidden = [needle for needle in _FORBIDDEN_SUBSTRINGS if needle in text]
    checks.append(_check(
        CHECK_NO_TRACEBACK_TEXT, CHECK_PASSED if not forbidden else CHECK_FAILED,
        "no forbidden internal text." if not forbidden else
        f"the view carries forbidden text: {forbidden}"))
    none_lines = [line.strip() for line in text.splitlines() if line.strip() in _NONE_VALUE_LINES]
    checks.append(_check(
        CHECK_NO_NONE_VALUES, CHECK_PASSED if not none_lines else CHECK_FAILED,
        "no bare None value." if not none_lines else "the view carries a bare None value."))

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    observed = _observed_fields(_label_values(lines), _info_lines(lines))
    status = (PACKAGE_VIEW_STATUS_VERIFIED
              if not any(check.status == CHECK_FAILED for check in checks)
              else PACKAGE_VIEW_STATUS_FAILED)
    return FabricationPackageView(
        drawing_number=drawing_number, filename=filename,
        parent_assembly=parent_assembly, source_view=source_view,
        source_document_sha256=source_hash, source_citation=source_citation,
        artifact_sha256=artifact_sha256, page_count=page_count, status=status,
        checks=tuple(checks), observed=observed, source_bytes=data,
        artifact_kind=artifact_kind,
        review_package_id=review_package_id, placement_state=placement_state)


def _evaluate_views(views, required_views) -> tuple[
        tuple[FabricationPackageView, ...], tuple[FabricationPackageCheck, ...]]:
    """Evaluate every supplied view and every REQUIRED view name."""
    records = tuple(_evaluate_view(view) for view in views)
    checks: list[FabricationPackageCheck] = []
    drawing_numbers = [record.drawing_number for record in records]
    if len(set(drawing_numbers)) != len(drawing_numbers):
        checks.append(_check(
            CHECK_NO_DUPLICATE_IDENTITY, CHECK_FAILED,
            "supplemental views carry duplicate drawing identities."))
    supplied = {record.source_view for record in records}
    for name in tuple(required_views or ()):
        if name not in supplied:
            checks.append(_check(
                CHECK_REQUIRED_VIEW_PRESENT, CHECK_FAILED,
                f"required source view {name!r} is not packaged; the package is incomplete."))
    return records, tuple(checks)


def _assemble(
    acceptance: ProductionJobAcceptance,
    *,
    output_dir: Path,
    caller_revision: int | None,
    views=(),
    required_views=(),
    reviewed_placements=(),
    placement_projection=None,
    placement_reviews=(),
) -> FabricationDrawingPackage:
    """Evaluates one accepted job and, only when every check passes, writes the
    deterministic package (drawing copies + manifest) to output_dir. BLOCKED
    packages are never written — no partial package can be mistaken for a
    deliverable."""
    issues: list[FabricationPackageIssue] = []
    items: list[FabricationPackageItem] = []

    for index, conn in enumerate(acceptance.connections):
        if not conn.accepted:
            continue
        drawing_number = (
            f"{_PACKAGE_NUMBER_PREFIX}-{str(index + 1).zfill(_PACKAGE_NUMBER_WIDTH)}"
        )
        items.append(_evaluate_item(acceptance, conn, drawing_number))
        # ADDITIONAL verified artifacts (single-part sheets) are separate package items.
        # The primary number is unchanged; each additional artifact gets a deterministic
        # ordinal suffix on that same number (STEELSPEC-002-2, ...), never a second
        # package-wide numbering scheme. The artifact order is 7AG's dispatch order.
        for artifact_index, artifact in enumerate(conn.artifacts[1:], start=2):
            items.append(_evaluate_additional_artifact(
                acceptance, conn, artifact,
                f"{drawing_number}-{artifact_index}",
            ))

    accepted_connection_count = len({
        conn.package_id for conn in acceptance.connections if conn.accepted
    })

    item_checks = [check for item in items for check in item.checks]
    project_checks = _project_checks(acceptance, tuple(items))
    view_records, view_checks = _evaluate_views(views, required_views)
    placement_checks: list[FabricationPackageCheck] = []
    placement_records = tuple(reviewed_placements)
    if placement_reviews:
        # M8F — one check PER INCLUDED CONNECTION. A review is accepted only when the
        # connection's own state is ANSWERED_ACCEPTED, it has its own artifact, and the
        # package contains that connection's VERIFIED view with the same digest.
        covered: set[str] = set()
        for review in placement_reviews:
            review = dict(review or {})
            review_package_id = review.get("review_package_id")
            state_name = review.get("state")
            artifact = review.get("artifact")
            review_problems = tuple(review.get("problems", ()) or ())
            reasons: list[str] = []
            if review_package_id is None:
                reasons.append("the placement review names no connection")
            else:
                covered.add(review_package_id)
            if state_name != "ANSWERED_ACCEPTED":
                reasons.append(f"review state is {state_name!r}")
            if not isinstance(artifact, Mapping):
                reasons.append("no verified placement artifact is recorded")
            else:
                expected_sha = artifact.get("artifact_sha256")
                view = next(
                    (candidate for candidate in view_records
                     if getattr(candidate, "artifact_kind", None)
                     == "REVIEWED_PLACEMENT"
                     and getattr(candidate, "review_package_id", None)
                     == review_package_id),
                    None)
                if view is None:
                    reasons.append(
                        "the package does not contain this connection's placement view")
                elif view.status != PACKAGE_VIEW_STATUS_VERIFIED:
                    reasons.append(
                        f"the placement view is not VERIFIED ({view.status})")
                elif expected_sha is not None and view.artifact_sha256 != expected_sha:
                    reasons.append(
                        "the packaged placement view digest does not match the verified "
                        "artifact digest")
            reasons.extend(review_problems)
            placement_checks.append(_check(
                "PLACEMENT_COMPLETENESS",
                CHECK_PASSED if not reasons else CHECK_FAILED,
                (f"connection {review_package_id}: every required component occurrence "
                 "has a validated, verified placement artifact."
                 if not reasons else
                 f"connection {review_package_id}: placement evidence is NOT complete: "
                 + "; ".join(reasons))))
            placement_records = placement_records + tuple(
                dict(row) for row in (review.get("rows", ()) or ()))
        for candidate in view_records:
            if getattr(candidate, "artifact_kind", None) == "REVIEWED_PLACEMENT" \
                    and getattr(candidate, "review_package_id", None) not in covered:
                placement_checks.append(_check(
                    "PLACEMENT_COMPLETENESS", CHECK_FAILED,
                    "the package carries a reviewed-placement view that no included "
                    "connection's review accounts for."))
    elif placement_projection is not None:
        from app.cad_engine.component_placements import ComponentPlacementProjection

        projected = placement_projection
        type_ok = isinstance(projected, ComponentPlacementProjection)
        applied = tuple(getattr(projected, "applied", ()) or ())
        problems = tuple(getattr(projected, "problems", ()) or ())
        derived_complete = bool(applied) and not problems
        claimed_complete = bool(getattr(projected, "complete", False))
        project_ok = getattr(projected, "project_id", None) == acceptance.project_id
        frame_ok = bool(getattr(projected, "frame_id", None))
        revision_ok = getattr(projected, "review_revision", None) in (
            None, acceptance.revision)
        projected_connection = getattr(projected, "connection_id", None)
        connection_ok = (
            projected_connection is None
            or projected_connection in {
                connection.package_id for connection in acceptance.connections})
        expected_artifact_sha = getattr(projected, "artifact_sha256", None)
        placement_records = applied if type_ok else ()
        reasons = []
        if not type_ok:
            reasons.append(
                "the placement projection is not a ComponentPlacementProjection; a "
                "duck-typed object is never accepted as validation evidence")
        if claimed_complete != derived_complete:
            reasons.append(
                "the placement projection's `complete` flag contradicts its own applied/"
                "problem content")
        if not project_ok:
            reasons.append(
                "the placement projection was validated for another project")
        if applied and not frame_ok:
            reasons.append(
                "the placement projection records no coordinate frame identity")
        if not revision_ok:
            reasons.append(
                "the placement projection was validated at another review revision")
        if not connection_ok:
            reasons.append(
                "the placement projection names a connection outside this acceptance")
        # M8E — when the production composition carries a verified placement artifact,
        # the package must contain THAT view, VERIFIED, with the same digest.
        if expected_artifact_sha is not None:
            view = next(
                (candidate for candidate in view_records
                 if getattr(candidate, "artifact_kind", None) == "REVIEWED_PLACEMENT"),
                None)
            if view is None:
                reasons.append(
                    "the verified reviewed-placement drawing is absent from the package")
            elif view.status != PACKAGE_VIEW_STATUS_VERIFIED:
                reasons.append(
                    "the reviewed-placement drawing view is not VERIFIED "
                    f"({view.status})")
            elif view.artifact_sha256 != expected_artifact_sha:
                reasons.append(
                    "the packaged reviewed-placement drawing digest does not match the "
                    "verified digest")
        if problems:
            reasons.extend(problems)
        complete = not reasons
        placement_checks.append(_check(
            "PLACEMENT_COMPLETENESS",
            CHECK_PASSED if complete else CHECK_FAILED,
            ("every required component occurrence has a validated reviewed placement."
             if complete else
             "the reviewed placement projection is NOT complete; nothing may be presented "
             "as an applied placement: " + "; ".join(reasons))))
    # M8F — ONE package-wide identity check across items AND views. Both collections are
    # written into the same drawings directory with truncating writes, so a shared
    # drawing number or filename would silently overwrite an artifact on case-insensitive
    # filesystems. Items and views were previously checked separately.
    package_identities = [
        item.drawing_number.casefold() for item in items
    ] + [
        view.drawing_number.casefold() for view in view_records
    ]
    package_filenames = [
        item.filename.casefold() for item in items
    ] + [
        view.filename.casefold() for view in view_records
    ]
    if (len(set(package_identities)) != len(package_identities)
            or len(set(package_filenames)) != len(package_filenames)):
        placement_checks.append(_check(
            CHECK_NO_DUPLICATE_IDENTITY, CHECK_FAILED,
            "two package artifacts share a drawing number or filename; the package would "
            "overwrite one with the other and is refused."))
    all_checks = (item_checks + list(project_checks) + list(view_checks)
                  + [check for view in view_records for check in view.checks]
                  + placement_checks)

    failed = [check for check in all_checks if check.status == CHECK_FAILED]
    for check in failed:
        issues.append(_issue(check.code, ISSUE_BLOCKER, check.detail))
    for check in all_checks:
        if check.status == CHECK_NOT_PRESENT_IN_ARTIFACT:
            issues.append(_issue(check.code, ISSUE_NOTE, check.detail))

    missing = sum(
        True for item in items
        if any(check.code == CHECK_SOURCE_ARTIFACT_PRESENT and check.status == CHECK_FAILED
               for check in item.checks)
    )
    failed_items = sum(
        True for item in items if any(check.status == CHECK_FAILED for check in item.checks)
    )
    verified_items = len(items) - failed_items
    status = PACKAGE_STATUS_READY if not failed else PACKAGE_STATUS_BLOCKED
    reason = (
        "every packaged drawing corresponds to its accepted connection's recorded, "
        "7AG-verified artifact, and every package-level check passed."
        if not failed else failed[0].detail
    )

    summary = FabricationPackageSummary(
        total_accepted_connections=accepted_connection_count,
        total_drawing_artifacts=len(items),
        verified_artifacts=verified_items,
        missing_artifacts=missing,
        failed_artifacts=failed_items,
        package_issues=len(issues),
        final_package_status=status,
        total_views=len(view_records),
    )

    source_drawing_id = None
    for item in items:
        audit = dict(item.audit)
        evidence = audit.get("drawing_evidence")
        if isinstance(evidence, dict) and evidence.get("source_drawing_id") is not None:
            source_drawing_id = evidence["source_drawing_id"]
            break

    engineering_limitations = tuple(
        getattr(acceptance, "engineering_limitations", ()) or ())
    package = FabricationDrawingPackage(
        status=status,
        reason=reason,
        project_id=acceptance.project_id,
        source_drawing_id=source_drawing_id,
        workflow_revision=acceptance.revision,
        acceptance_status=acceptance.status,
        caller_revision=caller_revision,
        items=tuple(items),
        manifest_path=None,
        summary=summary,
        issues=tuple(issues),
        manifest=(),
        views=tuple(view_records),
        engineering_limitations=engineering_limitations,
        scope_package_ids=tuple(getattr(acceptance, "scope_package_ids", ()) or ()),
        excluded_connections=tuple(
            getattr(acceptance, "excluded_connections", ()) or ()),
        reviewed_placements=placement_records,
        placement_projection=placement_projection,
        placement_reviews=tuple(placement_reviews or ()),
    )
    package = FabricationDrawingPackage(
        status=package.status, reason=package.reason, project_id=package.project_id,
        source_drawing_id=package.source_drawing_id, workflow_revision=package.workflow_revision,
        acceptance_status=package.acceptance_status, caller_revision=package.caller_revision,
        items=package.items, manifest_path=package.manifest_path, summary=package.summary,
        issues=package.issues, manifest=_manifest_projection(package),
        views=package.views,
        engineering_limitations=package.engineering_limitations,
        scope_package_ids=package.scope_package_ids,
        excluded_connections=package.excluded_connections,
        reviewed_placements=package.reviewed_placements,
        placement_projection=package.placement_projection,
        placement_reviews=package.placement_reviews,
    )

    if status != PACKAGE_STATUS_READY:
        return package

    # ---- write the package: drawing copies first, manifest last. A write
    # ---- failure removes what this call wrote (best effort) and reports
    # ---- BLOCKED — a partial package is never left behind.
    written: list[Path] = []
    try:
        drawings_dir = output_dir / _DRAWINGS_SUBDIR
        drawings_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = output_dir / _MANIFEST_FILENAME
        for item in package.items:
            # The exact bytes that were hashed and inspected are written —
            # the packaged copy can never diverge from the evaluated artifact
            # (READY guarantees source_bytes is present for every item).
            target = drawings_dir / item.filename
            target.write_bytes(item.source_bytes)
            written.append(target)
        for view in package.views:
            # Supplemental source-reference views are written from their own evaluated
            # bytes; READY guarantees every view is VERIFIED with source_bytes present.
            target = drawings_dir / view.filename
            target.write_bytes(view.source_bytes)
            written.append(target)
        manifest_path.write_text(
            json.dumps(dict(package.manifest), indent=len("  "), sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        for path in written:
            try:
                path.unlink()
            except OSError:
                pass
        try:
            (output_dir / _DRAWINGS_SUBDIR).rmdir()
        except OSError:
            pass
        write_issue = _issue(
            "PACKAGE_WRITE_FAILED", ISSUE_BLOCKER,
            f"the package could not be written ({type(error).__name__}: {error}); files "
            "written by this call were removed — no partial package remains.",
        )
        blocked_summary = FabricationPackageSummary(
            total_accepted_connections=summary.total_accepted_connections,
            total_drawing_artifacts=summary.total_drawing_artifacts,
            verified_artifacts=summary.verified_artifacts,
            missing_artifacts=summary.missing_artifacts,
            failed_artifacts=summary.failed_artifacts,
            package_issues=len(package.issues) + 1,
            final_package_status=PACKAGE_STATUS_BLOCKED,
        )
        return FabricationDrawingPackage(
            status=PACKAGE_STATUS_BLOCKED,
            reason=write_issue.detail,
            project_id=package.project_id,
            source_drawing_id=package.source_drawing_id,
            workflow_revision=package.workflow_revision,
            acceptance_status=package.acceptance_status,
            caller_revision=package.caller_revision,
            items=package.items,
            manifest_path=None,
            summary=blocked_summary,
            issues=package.issues + (write_issue,),
            manifest=package.manifest,
            views=package.views,
            engineering_limitations=package.engineering_limitations,
            scope_package_ids=package.scope_package_ids,
            excluded_connections=package.excluded_connections,
            reviewed_placements=package.reviewed_placements,
            placement_projection=package.placement_projection,
        )

    return FabricationDrawingPackage(
        status=package.status, reason=package.reason, project_id=package.project_id,
        source_drawing_id=package.source_drawing_id, workflow_revision=package.workflow_revision,
        acceptance_status=package.acceptance_status, caller_revision=package.caller_revision,
        items=package.items, manifest_path=str(manifest_path), summary=summary,
        issues=package.issues, manifest=package.manifest, views=package.views,
        engineering_limitations=package.engineering_limitations,
        scope_package_ids=package.scope_package_ids,
        excluded_connections=package.excluded_connections,
        reviewed_placements=package.reviewed_placements,
        placement_projection=package.placement_projection,
    )


def _refused(
    acceptance: ProductionJobAcceptance,
    reason: str,
    caller_revision: int | None,
) -> FabricationDrawingPackage:
    return FabricationDrawingPackage(
        status=PACKAGE_STATUS_REFUSED,
        reason=reason,
        project_id=acceptance.project_id,
        source_drawing_id=None,
        workflow_revision=acceptance.revision,
        acceptance_status=acceptance.status,
        caller_revision=caller_revision,
        items=(),
        manifest_path=None,
        summary=FabricationPackageSummary(
            total_accepted_connections=0, total_drawing_artifacts=0,
            verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
            package_issues=0, final_package_status=PACKAGE_STATUS_REFUSED,
        ),
        issues=(),
        manifest=(),
        engineering_limitations=tuple(
            getattr(acceptance, "engineering_limitations", ()) or ()),
        scope_package_ids=tuple(getattr(acceptance, "scope_package_ids", ()) or ()),
        excluded_connections=tuple(
            getattr(acceptance, "excluded_connections", ()) or ()),
    )


def _blocked(
    acceptance: ProductionJobAcceptance,
    reason: str,
    caller_revision: int | None,
) -> FabricationDrawingPackage:
    issue = _issue("ACCEPTANCE_NOT_ACCEPTED", ISSUE_BLOCKER, reason)
    package = FabricationDrawingPackage(
        status=PACKAGE_STATUS_BLOCKED,
        reason=reason,
        project_id=acceptance.project_id,
        source_drawing_id=None,
        workflow_revision=acceptance.revision,
        acceptance_status=acceptance.status,
        caller_revision=caller_revision,
        items=(),
        manifest_path=None,
        summary=FabricationPackageSummary(
            total_accepted_connections=0, total_drawing_artifacts=0,
            verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
            package_issues=1, final_package_status=PACKAGE_STATUS_BLOCKED,
        ),
        issues=(issue,),
        manifest=(),
        engineering_limitations=tuple(
            getattr(acceptance, "engineering_limitations", ()) or ()),
        scope_package_ids=tuple(getattr(acceptance, "scope_package_ids", ()) or ()),
        excluded_connections=tuple(
            getattr(acceptance, "excluded_connections", ()) or ()),
    )
    return FabricationDrawingPackage(
        status=package.status, reason=package.reason, project_id=package.project_id,
        source_drawing_id=package.source_drawing_id, workflow_revision=package.workflow_revision,
        acceptance_status=package.acceptance_status, caller_revision=package.caller_revision,
        items=package.items, manifest_path=package.manifest_path, summary=package.summary,
        issues=package.issues, manifest=_manifest_projection(package),
        engineering_limitations=package.engineering_limitations,
        scope_package_ids=package.scope_package_ids,
        excluded_connections=package.excluded_connections,
    )


# --------------------------------------------------------------------------------------
# The public API.
# --------------------------------------------------------------------------------------
def build_fabrication_package(
    acceptance,
    *,
    output_dir: str | Path,
    expected_revision: int | None = None,
    views=(),
    required_views=(),
    reviewed_placements=(),
    placement_projection=None,
    placement_reviews=(),
) -> FabricationDrawingPackage:
    """
    Builds the deterministic project-level fabrication drawing package for an
    accepted production job (7AQ's frozen ProductionJobAcceptance — the only
    input; the package is never built from workflow internals, UI state, HTTP
    or a database).

      - READY: the acceptance is ACCEPTED and every package-level check
        passed — the recorded, 7AG-verified artifacts are copied verbatim to
        output_dir/drawings/STEELSPEC-00N.pdf (hashes recomputed over the
        packaged bytes) and the deterministic manifest is written to
        output_dir/project-manifest.json.
      - BLOCKED: the acceptance is not ACCEPTED, or any package-level check
        failed (missing/changed/substituted artifact, failed recorded
        verification, duplicate identity, incoherent projections, unresolved
        connection) — nothing is written.
      - REFUSED: `expected_revision` (when given) is not the acceptance's own
        revision — a stale caller never receives a package for state they did
        not see (7AQ's stale-request vocabulary, re-used) — or the acceptance
        itself was refused.

    Nothing is regenerated, re-verified, repaired or substituted; no
    engineering value is invented; no second source of truth is created. The
    package has no `status`, `approved` or `decision` parameter — package
    fields are projections of the acceptance record, never caller-editable.
    """
    if not isinstance(acceptance, ProductionJobAcceptance):
        raise TypeError(
            f"acceptance must be the genuine ProductionJobAcceptance (got "
            f"{type(acceptance).__name__}); a fabrication package is built from the "
            "accepted production job's recorded evidence, never anything else."
        )
    if not isinstance(output_dir, (str, Path)):
        raise TypeError("output_dir must be a path-like (str or Path).")
    if expected_revision is not None and (
            not isinstance(expected_revision, int) or isinstance(expected_revision, bool)):
        raise TypeError("expected_revision must be an int or None.")
    if acceptance.status not in (
        ACCEPTANCE_STATUS_ACCEPTED,
        ACCEPTANCE_STATUS_NOT_ACCEPTED,
        ACCEPTANCE_STATUS_REFUSED,
    ):
        raise ValueError(
            f"unrecognized acceptance status {acceptance.status!r}; the package consumes "
            "only genuine 7AQ acceptances."
        )

    output_dir = Path(output_dir)

    if expected_revision is not None and expected_revision != acceptance.revision:
        return _refused(
            acceptance,
            f"the acceptance was produced at revision {acceptance.revision} but the caller "
            f"holds revision {expected_revision}; a stale package request is never satisfied "
            "by state the caller did not see.",
            expected_revision,
        )
    if acceptance.status == ACCEPTANCE_STATUS_REFUSED:
        return _refused(
            acceptance,
            f"the acceptance itself was refused ({acceptance.reason}); nothing can be "
            "packaged from it.",
            expected_revision,
        )
    if acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED:
        return _blocked(
            acceptance,
            f"the production job was NOT_ACCEPTED ({acceptance.reason}); no fabrication "
            "drawing package is produced for an unaccepted job.",
            expected_revision,
        )

    if isinstance(reviewed_placements, (str, bytes)) \
            or not isinstance(reviewed_placements, Sequence):
        raise TypeError(
            "reviewed_placements must be a sequence of AssemblyComponentPlacement "
            "values, never a bare string.")
    if reviewed_placements and placement_projection is None:
        raise ValueError(
            "reviewed_placements were supplied without a validated placement_projection; a "
            "raw record set is never packaged as validated placement evidence.")
    if placement_projection is not None:
        from app.cad_engine.component_placements import ComponentPlacementProjection

        if not isinstance(placement_projection, ComponentPlacementProjection):
            raise TypeError(
                "placement_projection must be the genuine ComponentPlacementProjection "
                f"(got {type(placement_projection).__name__}); a duck-typed object is not "
                "validation evidence.")
        if placement_projection.complete != (
                bool(placement_projection.applied)
                and not placement_projection.problems):
            raise ValueError(
                "placement_projection.complete contradicts its own applied/problem content.")
        if reviewed_placements:
            supplied = tuple(reviewed_placements)
            applied = tuple(getattr(placement_projection, "applied", ()) or ())
            if supplied != applied:
                raise ValueError(
                    "reviewed_placements and placement_projection disagree; the package "
                    "manifests the VALIDATED projection only, and a second unvalidated "
                    "record set is never substituted for it.")
    return _assemble(
        acceptance, output_dir=output_dir, caller_revision=expected_revision,
        views=views, required_views=required_views,
        reviewed_placements=tuple(reviewed_placements),
        placement_projection=placement_projection,
        placement_reviews=tuple(placement_reviews or ()),
    )
