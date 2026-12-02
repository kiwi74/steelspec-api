"""
Milestone 7AG — REAL OUTPUT VERIFICATION: an independent, read-only
inspection of the ACTUAL generated fabrication drawing artifact that
7AF's dispatch recorded.

    7AF answered "the generator produced a file";
    7AG answers "the produced file is a real, readable drawing
    artifact and its recorded content/metadata corresponds to the
    authorized output".

    DrawingDispatchResult (7AF manifest, never re-executed)
            |
    verify_drawing_artifact()           (per connection)
            |   BLOCKED_REVIEW / BLOCKED_CONFIRMATION / GENERATION_FAILED
            |       -> NO_ARTIFACT (nothing parsed, nothing touched)
            |   GENERATED -> the recorded artifact is located, hashed,
            |       parsed with the real PDF parser (pypdf), and its
            |       observable content is compared with the genuine
            |       reviewed assembly's own plain-data fields
            v
    ArtifactVerificationResult (frozen; VERIFIED / FAILED /
                                NOT_VERIFIABLE / NO_ARTIFACT)
            |
    verify_project_drawing_outputs()    (per project, every 7AF
            v                            outcome preserved)
    ProjectArtifactVerificationResult (frozen; counts derived)

SCOPE — ARTIFACT INTEGRITY AND OBSERVABLE CORRESPONDENCE ONLY:

  - This is NOT an engineering sign-off. A valid PDF is not an
    engineering-correct drawing; a PDF containing dimension text is
    not structurally adequate steelwork; a PDF that opens is not
    fabrication-ready. 7AG verifies that the produced artifact is a
    real, readable drawing whose observable, deterministic fields
    correspond to the authorized assembly. Nothing more.
  - 7AG never re-runs 7AA/7Z/7AE, never re-decides permission and
    never calls the drawing generator again. The only input is the
    genuine 7AF DrawingDispatchResult (plus, for correspondence, the
    genuine reviewed assembly it was generated from).
  - 7AG never generates, regenerates, repairs, rewrites, annotates or
    substitutes anything. If an artifact is missing, empty, corrupt,
    truncated or content-less, verification FAILS and the failed check
    says why. There is NO fallback artifact, ever.
  - The SHA-256 hash is a deterministic ARTIFACT IDENTITY — it proves
    which bytes were verified and detects any later mutation. It is
    not an engineering verification mechanism and is never described
    as one.

WHAT THE CURRENT ARTIFACT GENUINELY CONTAINS (established by
inspection of app/drawing_generator/pdf_builder.py and the real
generated PDF, not assumed):

  The reviewed-connection PDF's extractable text layer carries these
  deterministic, assembly-derived fields:
    - "FAB-{connection.connection_id}"                    (drawing number)
    - "CONNECTION DETAIL — {connection_geometry.connection_id}" (detail title)
    - "MEMBER A {mark} / SECTION {section_name} / LENGTH {length_mm:g} mm"
    - "MEMBER B {mark} / SECTION {section_name} / LENGTH {length_mm:g} mm"
      (the two-member title block rows) — and for a multi-member
      assembly (7AV), one such row PER MEMBER, labelled
      "MEMBER A".."MEMBER Z" in the assembly's own member order, the
      exact labels member_label() assigns
    - "Ø{diameter:g}" for every generated hole diameter
      (the HOLES summary line, built from the genuine generated holes)
  and its content stream carries vector drawing operators (m/l/c/re
  path construction plus S/B/f painting) for the borders, elevation,
  detail and dimensions.

  The plate/pattern/bolts lines and the elevation dimension are
  DERIVED inside the generator from bounding-box measurements of the
  genuine CAD solids. 7AG deliberately re-derives NONE of those
  generator-internal geometry computations: it only re-formats plain
  data fields (ids, marks, section names, lengths, hole diameters)
  with the exact formatting the generator already applies. Fields the
  artifact does not represent are reported
  NOT_VERIFIABLE_FROM_ARTIFACT — never invented, never passed by
  assumption.

  Status/revision/date/material are presentation-only title-block
  kwargs of the dispatch, not assembly-derived identity, so they are
  not part of correspondence verification.
"""
import dataclasses
import hashlib
import io
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.cad_engine.automation_pipeline import ReferenceDataIdentity
from app.cad_engine.assembly_schedule import assembly_schedule
from app.cad_engine.schedule_content_evidence import (
    ScheduleContentBlockError,
    content_fingerprint,
    parse_schedule_content_block,
    project_wide_projection,
    schedule_cell,
    scope_evidence_fingerprint,
)
from app.cad_engine.source_byte_identity import (
    SOURCE_BYTE_MALFORMED,
    SOURCE_BYTE_MATCH,
    SOURCE_BYTE_MISMATCH,
    SOURCE_BYTE_UNAVAILABLE,
    validate_source_byte_identity_block,
)
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.attachment_placement import (
    ATTACHMENT_PLACEMENT_TOLERANCE_MM,
    ATTACHMENT_ROTATION_TOLERANCE_DEG,
)
from app.cad_engine.attachment_placement_geometry import (
    derive_connection_transform_from_placements,
)
from app.cad_engine.member_face_projection import (
    MAXIMUM_ASSEMBLY_FACE_PROJECTIONS,
    MEMBER_FACE_VIEW_ORIGIN_MM,
    MEMBER_FACE_VIEW_REGION_MM,
    MEMBER_FACE_VIEW_SCALE,
    MemberFaceProjection,
    MemberFaceProjectionError,
    assembly_member_hole_projections,
)
from app.cad_engine.member_hole_occlusion import (
    HOLE_FULLY_OCCLUDED,
    HOLE_PARTIALLY_OCCLUDED,
    HOLE_VISIBLE,
)
from app.cad_engine.solid_projection import (
    CONNECTION_ELEVATION_ORIGIN_MM,
    CONNECTION_ELEVATION_SCALE,
    CONNECTION_ELEVATION_VIEW,
    ProjectionError,
    assembly_projection_solids,
    project_solids,
    projected_drawing_evidence,
)
import app.cad_engine.drawing_contracts as drawing_contracts
import app.cad_engine.hole_layout as hole_layout
from app.cad_engine.reviewed_placement_assembly import placement_sheet_rows
from app.cad_engine.drawing_dispatch import (
    OUTPUT_STATUS_BLOCKED_CONFIRMATION,
    OUTPUT_STATUS_BLOCKED_REVIEW,
    OUTPUT_STATUS_GENERATED,
    OUTPUT_STATUS_GENERATION_FAILED,
    DECISION_REVIEWED_PLACEMENT,
    DrawingDispatchResult,
    ProjectDrawingDispatchResult,
    SinglePartArtifactExpectation,
)
from app.cad_engine.member_section_identities import catalogue_binding_digest
from app.cad_engine.multi_member_connection import (
    ReviewedMultiMemberConnectionAssembly,
    member_label,
)
from app.cad_engine.reviewed_connection_assembly import ReviewedTwoMemberConnectionAssembly
from app.cad_engine.member_section_identities import catalogue_binding_digest

__all__ = [
    "VERIFICATION_STATUS_VERIFIED", "VERIFICATION_STATUS_FAILED",
    "VERIFICATION_STATUS_NOT_VERIFIABLE", "VERIFICATION_STATUS_NO_ARTIFACT",
    "VERIFICATION_STATUSES",
    "CHECK_PASSED", "CHECK_FAILED", "CHECK_NOT_VERIFIABLE_FROM_ARTIFACT", "CHECK_STATUSES",
    "CHECK_FILE_EXISTS", "CHECK_FILE_REGULAR", "CHECK_FILE_NONEMPTY", "CHECK_ARTIFACT_HASH",
    "CHECK_FORMAT_READABLE", "CHECK_FORMAT_STRUCTURE_VALID", "CHECK_PAGE_COUNT_VALID",
    "CHECK_DRAWING_CONTENT_PRESENT", "CHECK_IDENTITY_VERIFIABLE",
    "CHECK_SECTION_DECISION_BINDING",
    "CHECK_GEOMETRY_FIELDS_VERIFIABLE", "CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE",
    "CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE",
    "CHECK_ELEVATION_PROJECTION_VERIFIABLE", "CHECK_PLATE_OUTLINE_VERIFIABLE",
    "CHECK_COMPONENT_PLACEMENT_VERIFIABLE",
    "VERIFICATION_CHECK_CODES",
    "ARTIFACT_VERIFICATION_SCOPE_STATEMENT", "PROJECT_VERIFICATION_SCOPE_STATEMENT",
    "ArtifactCheck", "ArtifactVerificationResult",
    "ARTIFACT_KIND_CONNECTION", "ARTIFACT_KIND_SINGLE_PART", "ARTIFACT_KIND_UNKNOWN",
    "ARTIFACT_KINDS", "SinglePartArtifactExpectation", "VerifiedArtifact",
    "ProjectConnectionArtifactVerificationOutcome", "ProjectArtifactVerificationResult",
    "verify_drawing_artifact", "verify_project_drawing_outputs",
    "verify_reviewed_placement_drawing",
]

# Artifact kinds. CONNECTION is the primary artifact the existing workflow dispatches.
# SINGLE_PART is an additional artifact whose identity expectations the caller supplies;
# UNKNOWN is an additional artifact with no supplied expectations (integrity only).
ARTIFACT_KIND_CONNECTION = "CONNECTION"
ARTIFACT_KIND_SINGLE_PART = "SINGLE_PART"
ARTIFACT_KIND_UNKNOWN = "UNKNOWN"
ARTIFACT_KINDS = (
    ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART, ARTIFACT_KIND_UNKNOWN,
)

# Verification outcomes. NO_ARTIFACT: 7AF recorded no generated output
# (blocked or failed generation) — there is nothing to verify and
# nothing was parsed. NOT_VERIFIABLE: the artifact is a real readable
# drawing, but correspondence to the authorized assembly could not be
# established from the evidence available (never reported as VERIFIED).
VERIFICATION_STATUS_VERIFIED = "VERIFIED"
VERIFICATION_STATUS_FAILED = "FAILED"
VERIFICATION_STATUS_NOT_VERIFIABLE = "NOT_VERIFIABLE"
VERIFICATION_STATUS_NO_ARTIFACT = "NO_ARTIFACT"
VERIFICATION_STATUSES = (
    VERIFICATION_STATUS_VERIFIED,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    VERIFICATION_STATUS_NO_ARTIFACT,
)

# Per-check statuses. NOT_VERIFIABLE_FROM_ARTIFACT means the artifact
# (or the manifest) does not expose the information the check needs —
# the check is reported honestly as unevaluable, never passed.
CHECK_PASSED = "PASSED"
CHECK_FAILED = "FAILED"
CHECK_NOT_VERIFIABLE_FROM_ARTIFACT = "NOT_VERIFIABLE_FROM_ARTIFACT"
CHECK_STATUSES = (CHECK_PASSED, CHECK_FAILED, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT)

# Individual checks, each with a deterministic identity and an
# explanation of exactly what it observed (or why it could not).
CHECK_FILE_EXISTS = "FILE_EXISTS"
CHECK_FILE_REGULAR = "FILE_REGULAR"
CHECK_FILE_NONEMPTY = "FILE_NONEMPTY"
CHECK_ARTIFACT_HASH = "ARTIFACT_HASH"
CHECK_FORMAT_READABLE = "FORMAT_READABLE"
CHECK_FORMAT_STRUCTURE_VALID = "FORMAT_STRUCTURE_VALID"
CHECK_PAGE_COUNT_VALID = "PAGE_COUNT_VALID"
CHECK_DRAWING_CONTENT_PRESENT = "DRAWING_CONTENT_PRESENT"
CHECK_IDENTITY_VERIFIABLE = "IDENTITY_VERIFIABLE"
CHECK_SECTION_DECISION_BINDING = "SECTION_DECISION_BINDING"
CHECK_GEOMETRY_FIELDS_VERIFIABLE = "GEOMETRY_FIELDS_VERIFIABLE"
#: M63 — the reviewed attachment-placement annotation: the exact per-member surface,
#: plate-face, offset, rotation and frame text is present AND the values re-derive the
#: assembly's actual plate transform from the placed member faces. Matching text alone is
#: not accepted.
CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE = "ATTACHMENT_PLACEMENT_VERIFIABLE"
#: The reviewed member-face group's projected evidence: exact count/diameter/centre text
#: AND the drawn circular vector paths at the coordinates recomputed from the placed solid.
#: A textual claim alone is never accepted as proof of the projection.
CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE = "MEMBER_FACE_PROJECTION_VERIFIABLE"
#: The TRUE connection elevation: HLR-projected visible outline of the placed solids.
#: The evidence counts/extents are recomputed from the assembly AND every expected
#: visible edge segment is found in the artifact's vector linework.
CHECK_ELEVATION_PROJECTION_VERIFIABLE = "ELEVATION_PROJECTION_VERIFIABLE"
#: M7 — a reviewed plate OUTLINE. The expected outline is the DISPATCH-MEASURED solid
#: boundary, and every expected edge must be present in the artifact's real m/l linework.
#: Exported but deliberately NOT in VERIFICATION_CHECK_CODES: the primary-artifact check list
#: is asserted exactly elsewhere, and this check is appended only for a component part.
CHECK_PLATE_OUTLINE_VERIFIABLE = "PLATE_OUTLINE_VERIFIABLE"
#: M8B — a reviewed component-placement assembly sheet. Every applied occurrence's exact
#: identity, frame, six values, both provenances, decision and reviewer must be printed,
#: and the projected outline is re-derived from the placed solids. A missing, duplicated or
#: altered placement row fails; the absence of evidence never passes.
CHECK_COMPONENT_PLACEMENT_VERIFIABLE = "COMPONENT_PLACEMENT_VERIFIABLE"
# In the exact execution order of verify_drawing_artifact(): the hash is
# computed for every located artifact (even an empty one), then the
# remaining checks stop at the first failure.
VERIFICATION_CHECK_CODES = (
    CHECK_FILE_EXISTS,
    CHECK_FILE_REGULAR,
    CHECK_ARTIFACT_HASH,
    CHECK_FILE_NONEMPTY,
    CHECK_FORMAT_READABLE,
    CHECK_FORMAT_STRUCTURE_VALID,
    CHECK_PAGE_COUNT_VALID,
    CHECK_DRAWING_CONTENT_PRESENT,
    CHECK_IDENTITY_VERIFIABLE,
    CHECK_GEOMETRY_FIELDS_VERIFIABLE,
    CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE,
    CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE,
    CHECK_ELEVATION_PROJECTION_VERIFIABLE,
)

ARTIFACT_VERIFICATION_SCOPE_STATEMENT = (
    "This result inspects the actual artifact 7AF's dispatch recorded: it verifies artifact "
    "integrity and observable correspondence with the authorized reviewed assembly. It is NOT "
    "an engineering sign-off — a valid readable PDF is not fabrication-ready steelwork."
)
PROJECT_VERIFICATION_SCOPE_STATEMENT = (
    "This manifest verifies every artifact 7AF's dispatch recorded, one outcome per connection. "
    "It never claims the project is verified or fabrication-ready; a single failed artifact "
    "fails the corresponding connection, and blocked connections stay visible."
)

# The 7AF dispatch naming rule, restated here so the recorded filename
# can be checked against the manifest's connection identity.
_FABRICATION_SUFFIX = "-fabrication"

# Reading a file in fixed chunks for the SHA-256 digest; the %%EOF
# trailer marker must sit at the very end of the bytes (trailing
# whitespace tolerated) for the PDF not to count as truncated.
_HASH_READ_CHUNK_BYTES = 65536
_TRAILING_BYTES_TO_IGNORE = b"\r\n \t\x00"

# Vector drawing evidence: the existing generator's content stream
# contains path-construction operators (m/l/c/re) and a painting
# operator (S/B/f/s/b) for every drawn shape. A valid-but-blank page
# has neither.
_PATH_OPERATOR_PATTERN = re.compile(rb"\b(?:m|l|c|re)\b")
_PAINT_OPERATOR_PATTERN = re.compile(rb"\b(?:S|B|f|s|b)\b")


@dataclass(frozen=True)
class ArtifactCheck:
    """
    One deterministic verification observation. Every FAILED check
    explains what was wrong; every NOT_VERIFIABLE_FROM_ARTIFACT check
    explains which information the artifact or manifest does not
    expose.
    """
    code: str
    status: str
    detail: str


@dataclass(frozen=True)
class VerifiedArtifact:
    """One artifact's independent verification record, in dispatch order.

    `artifact_kind` is CONNECTION for the primary artifact, SINGLE_PART when the caller
    supplied identity expectations for an additional artifact, and UNKNOWN otherwise.
    `checks`/`failures` are this artifact's own; one artifact's failure never changes
    another's record.
    """
    artifact_path: Path
    artifact_kind: str
    verification_status: str
    artifact_format: str | None
    file_size_bytes: int | None
    sha256: str | None
    page_count: int | None
    checks: tuple[ArtifactCheck, ...]
    failures: tuple[ArtifactCheck, ...]


@dataclass(frozen=True)
class ArtifactVerificationResult:
    """
    The immutable verification manifest of one 7AF dispatch: the
    dispatch outcome carried verbatim, the verification status, and —
    when an artifact was actually located — its recorded path, format,
    size, SHA-256 identity and page count, plus every executed check.
    `failures` is derived from `checks`, never asserted.
    `reference_identity` is the genuine 7AF dispatch manifest's own
    reference-data identity, carried through unchanged (None exactly
    when the dispatch recorded none) — this stage preserves it and never
    recomputes it from anywhere else. It describes the REFERENCE DATA a
    run consulted; it is not part of artifact verification, and no
    verification outcome above depends on it.
    """
    connection_id: str | None
    dispatch_output_status: str
    verification_status: str
    artifact_path: Path | None
    artifact_format: str | None
    file_size_bytes: int | None
    sha256: str | None
    page_count: int | None
    checks: tuple[ArtifactCheck, ...]
    failures: tuple[ArtifactCheck, ...]
    summary: tuple[str, ...]
    reference_identity: ReferenceDataIdentity | None = None
    #: Every artifact the dispatch supplied, independently verified, in dispatch order.
    #: The singular fields above remain the PRIMARY artifact's (the first recorded file),
    #: so existing consumers are unchanged; this tuple is additive.
    artifacts: tuple["VerifiedArtifact", ...] = ()


@dataclass(frozen=True)
class ProjectConnectionArtifactVerificationOutcome:
    """
    One connection's verification outcome in the project's own
    submission order: the 7X identity plus its verification manifest.
    """
    review_package_id: str
    submission_index: int
    source_identity: str | None
    verification_result: ArtifactVerificationResult


@dataclass(frozen=True)
class ProjectArtifactVerificationResult:
    """
    The immutable project verification manifest. Counts are DERIVED
    from the connection outcomes, never asserted; every 7AF outcome is
    preserved, and the project is never described as verified.
    """
    project_id: str | None
    connections_total: int
    generated_count: int
    verified_count: int
    failed_count: int
    not_verifiable_count: int
    blocked_count: int
    connection_results: tuple[ProjectConnectionArtifactVerificationOutcome, ...]
    summary: tuple[str, ...]


def _check(code: str, status: str, detail: str) -> ArtifactCheck:
    return ArtifactCheck(code=code, status=status, detail=detail)


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_READ_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _no_artifact_result(dispatch_result: DrawingDispatchResult, explanation: str) -> ArtifactVerificationResult:
    return ArtifactVerificationResult(
        connection_id=dispatch_result.connection_id,
        dispatch_output_status=dispatch_result.output_status,
        verification_status=VERIFICATION_STATUS_NO_ARTIFACT,
        artifact_path=None,
        artifact_format=None,
        file_size_bytes=None,
        sha256=None,
        page_count=None,
        checks=(),
        failures=(),
        summary=(
            ARTIFACT_VERIFICATION_SCOPE_STATEMENT,
            f"verification_status = {VERIFICATION_STATUS_NO_ARTIFACT}",
            f"dispatch_output_status = {dispatch_result.output_status}",
            explanation,
        ),
        reference_identity=dispatch_result.reference_identity,
    )


def _extract_pdf_text(reader) -> str:
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _vector_drawing_present(reader) -> bool:
    for page in reader.pages:
        contents = page.get_contents()
        if contents is None:
            continue
        data = contents.get_data()
        if _PATH_OPERATOR_PATTERN.search(data) and _PAINT_OPERATOR_PATTERN.search(data):
            return True
    return False


def _single_hole_pattern_string(hole) -> str:
    """The single-hole line for this MEASURED centre, from the shared grammar.

    The value is still the verifier's own measured centre; only the wording is shared.
    """
    layout = hole_layout.classify_centres([(hole.center[0], hole.center[1])])
    line = drawing_contracts.format_pattern_line(layout)
    assert line is not None
    return line


def _hole_evidence_strings(connection) -> list[str]:
    """Hole evidence for one generated connection.

    An explicitly reviewed NO_HOLES connection carries the reviewed-absence line and no
    diameter/pattern strings. Otherwise every generated diameter is expected, and a
    single hole also expects its measured centre line.
    """
    if getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES:
        return ["HOLES: NONE (REVIEWED NO_HOLES)"]
    holes = connection.holes
    strings = [f"Ø{diameter:g}" for diameter in sorted({hole.diameter for hole in holes})]
    if len(holes) == 1:
        strings.append(_single_hole_pattern_string(holes[0]))
    return strings


def _attachment_placement_expected_strings(assembly) -> tuple[str, ...]:
    """M63 — the exact title-block fragments for each explicit reviewed placement.

    The values are the assembly's own placement records, verbatim and formatted with the
    same g-precision the drawing uses. The datum and frame are part of the expected text,
    so an annotation without them does not satisfy this check.
    """
    strings: list[str] = []
    for placement in getattr(assembly, "attachment_placements", ()) or ():
        offset = placement.offset_mm
        rotation = placement.rotation_deg
        strings.extend([
            f"ATTACH PLACEMENT — {placement.member_mark}",
            f"FROM {placement.surface_reference} FACE CENTROID TO CONNECTION ORIGIN",
            f"OFFSET X {offset[0]:g} Y {offset[1]:g} Z {offset[2]:g} mm",
            f"ROT {rotation[0]:g}/{rotation[1]:g}/{rotation[2]:g}°",
            f"FRAME {placement.frame_id}",
        ])
    return tuple(strings)


def _hole_feature_expected_strings(assembly) -> tuple[str, ...]:
    """The exact reviewed source-located hole-feature rows the drawing must carry.

    Mirrors the generator's literal formatting. Emitted only under the same conditions
    as the generator: a reviewed centre set, generated holes, one unambiguous diameter
    and not a reviewed NO_HOLES plate. A missing row then fails the existing geometry
    check; a drawing cannot silently drop the feature's location or provenance.
    """
    connection = assembly.connection
    holes = assembly.connection_geometry.holes
    centres = getattr(connection, "plate_hole_centres", None)
    if (not holes or centres is None
            or getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES):
        return ()
    diameters = sorted({round(float(hole.diameter), 6) for hole in holes})
    if len(diameters) != 1:
        return ()
    return drawing_contracts.format_hole_feature_rows(
        count=len(holes),
        diameter=diameters[0],
        centres=centres,
        source_refs=getattr(connection, "source_refs", ()) or (),
    )


def _same_centres(left, right) -> bool:
    left_sorted = sorted((float(x), float(y)) for x, y in left)
    right_sorted = sorted((float(x), float(y)) for x, y in right)
    if len(left_sorted) != len(right_sorted):
        return False
    return all(abs(a[0] - b[0]) <= 1e-6 and abs(a[1] - b[1]) <= 1e-6
               for a, b in zip(left_sorted, right_sorted))


def _bolt_callout_structure_failure(specifications, normalized: str) -> str | None:
    """Compare the PRINTED bolt call-out rows with the reviewed specifications.

    The artifact's rows are parsed and compared field-by-field with the reviewed
    specifications — quantity, nominal designation, verbatim grade token and source address.
    The formatter is never asked what to expect, and an address match is not accepted as proof
    of the values.
    """
    specifications = tuple(specifications or ())
    if not specifications:
        return None
    parsed = drawing_contracts.parse_bolt_callouts(normalized)
    if len(parsed) != len(specifications):
        return (f"expected {len(specifications)} reviewed bolt call-out row(s), found "
                f"{len(parsed)}")
    expected = []
    for specification in specifications:
        address = getattr(specification, "source_address", None)
        expected.append((
            getattr(specification, "quantity", None),
            getattr(specification, "nominal_size", None),
            getattr(specification, "grade_token", None),
            getattr(address, "drawing_id", None),
            getattr(address, "page_number", None),
            getattr(address, "detail_reference", None),
        ))
    printed = [(row.quantity, row.nominal_size, row.grade_token, row.source_drawing,
                row.source_page, row.source_detail) for row in parsed]
    if sorted(printed, key=repr) != sorted(expected, key=repr):
        return "the printed bolt call-out rows differ from the reviewed specification"
    return None


def _weld_note_structure_failure(requirement, normalized: str) -> str | None:
    """Compare the PRINTED general-weld note with the reviewed requirement.

    The note is parsed from the artifact and compared with the reviewed values; the formatter is
    never asked what to expect. The general note is not a located weld and this check says
    nothing about any joint.
    """
    if requirement is None:
        return None
    parsed = drawing_contracts.parse_general_weld_note(normalized)
    if parsed.occurrences == 0:
        return "the reviewed general weld requirement is not printed on the sheet"
    if parsed.occurrences > 1:
        return (f"the general weld note is printed {parsed.occurrences} times; exactly one "
                "is required")
    expected_type = str(getattr(requirement, "weld_type", "")).upper()
    expected_size = float(getattr(requirement, "size_mm", 0.0))
    if parsed.weld_type != expected_type:
        return (f"the printed weld type {parsed.weld_type!r} is not the reviewed "
                f"{expected_type!r}")
    if parsed.size_mm is None or abs(parsed.size_mm - expected_size) > 1e-6:
        return (f"the printed weld size {parsed.size_mm} is not the reviewed "
                f"{expected_size:g} mm")
    if parsed.all_round != bool(getattr(requirement, "all_round", False)):
        return "the printed ALL ROUND treatment is not the reviewed one"
    if parsed.default_scope != bool(getattr(requirement, "default_scope", False)):
        return "the printed UNLESS NOTED OTHERWISE scope is not the reviewed one"
    return None


def _hole_feature_structure_failure(assembly, normalized: str) -> str | None:
    """Compare what the ARTIFACT says about a located feature with the reviewed values.

    This is not a string-presence check: the rows are PARSED from the artifact and then
    compared with the verifier's own reviewed centres and measured holes. A formatter that
    agreed with itself would still be caught by a wrong value here.
    """
    connection = assembly.connection
    holes = assembly.connection_geometry.holes
    centres = getattr(connection, "plate_hole_centres", None)
    if (not holes or centres is None
            or getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES):
        return None
    diameters = sorted({round(float(hole.diameter), 6) for hole in holes})
    if len(diameters) != 1:
        return None  # a mixed set is not one labelled feature (existing rule)

    parsed = drawing_contracts.parse_hole_feature_text(normalized)
    if parsed.occurrences != 1:
        return f"expected exactly one HOLE FEATURE row, found {parsed.occurrences}"
    if parsed.count != len(holes):
        return (f"the artifact states {parsed.count} hole(s) in the feature row; the "
                f"reviewed assembly has {len(holes)}")
    if parsed.diameter is None or abs(parsed.diameter - diameters[0]) > 1e-6:
        return (f"the artifact states Ø{parsed.diameter}; the measured diameter is "
                f"Ø{diameters[0]:g}")
    if not _same_centres(parsed.centres, centres):
        return "the artifact's printed centres differ from the reviewed centres"
    for reference in getattr(connection, "source_refs", ()) or ():
        if not isinstance(reference, dict):
            continue
        drawing = reference.get("drawing_id")
        page = reference.get("page")
        if not (isinstance(drawing, str) and drawing.strip()) and page is None:
            continue
        if isinstance(drawing, str) and drawing.strip() \
                and parsed.source_drawing != drawing.strip():
            return (f"the artifact's source row names {parsed.source_drawing!r}; the "
                    f"reviewed source is {drawing.strip()!r}")
        if page is not None and parsed.source_page != page:
            return (f"the artifact's source row names page {parsed.source_page}; the "
                    f"reviewed page is {page}")
        break
    return None


def _expected_geometry_strings(
    assembly: ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly,
) -> tuple[str, ...]:
    """
    The exact deterministic strings the existing generator embeds in
    the artifact, reformatted from the assembly's own plain data
    fields with the generator's own formatting — never from any
    generator-internal geometry computation, and never invented. For
    a multi-member assembly (7AV) this is the same field set PER
    MEMBER, with the per-member labels ("MEMBER A", "MEMBER B", ...)
    the multi-member title block draws, in the assembly's own member
    order — a multi-member artifact must carry EVERY member's row.
    """
    if isinstance(assembly, ReviewedMultiMemberConnectionAssembly):
        strings = [
            f"FAB-{assembly.connection.connection_id}",
            f"CONNECTION DETAIL — {assembly.connection_geometry.connection_id}",
        ]
        for index, member in enumerate(assembly.members):
            geometry = member.geometry
            strings.extend([
                f"{member_label(index)} {geometry.mark}",
                f"SECTION {geometry.section_name}",
                f"LENGTH {geometry.length_mm:g} mm",
            ])
        strings.extend(_attachment_placement_expected_strings(assembly))
        strings.extend(_hole_evidence_strings(assembly.connection_geometry))
        strings.extend(_hole_feature_expected_strings(assembly))
        return tuple(strings)

    member_a = assembly.member_a.geometry
    member_b = assembly.member_b.geometry
    strings = [
        f"FAB-{assembly.connection.connection_id}",
        f"CONNECTION DETAIL — {assembly.connection_geometry.connection_id}",
        f"MEMBER A {member_a.mark}",
        f"SECTION {member_a.section_name}",
        f"LENGTH {member_a.length_mm:g} mm",
        f"MEMBER B {member_b.mark}",
        f"SECTION {member_b.section_name}",
        f"LENGTH {member_b.length_mm:g} mm",
    ]
    strings.extend(_attachment_placement_expected_strings(assembly))
    strings.extend(_hole_evidence_strings(assembly.connection_geometry))
    strings.extend(_hole_feature_expected_strings(assembly))
    return tuple(strings)


def _expected_face_normal_text(normal) -> str:
    """The generator's exact normal wording: `-Y`/`+X` or the measured vector."""
    rounded = tuple(round(float(value), 6) for value in normal)
    for index, axis in enumerate("XYZ"):
        if abs(abs(rounded[index]) - 1.0) <= 1e-6 and all(
                abs(rounded[other]) <= 1e-6
                for other in range(3) if other != index):
            return ("+" if rounded[index] > 0 else "-") + axis
    return "(" + ", ".join(f"{value:g}" for value in rounded) + ")"


def _expected_member_face_projection_strings(
    projection: MemberFaceProjection,
) -> tuple[str, ...]:
    """The exact text the assembly face view carries for one projected group.

    Every value is reformatted from the SAME projection record the generator drew; the
    projection itself was recomputed from the placed member solid and its reviewed group,
    using the placement's actual rigid forward/inverse transform. These are literal labels
    kept here, like the other expected strings, so 7AG does not trust a "VERIFIED" marker
    the artifact may simply print.
    """
    is_rotated = any(abs(float(value)) > 1e-9
                     for value in projection.placement_rotation_deg)
    strings = [
        f"MEMBER FACE — {projection.member_mark}",
        f"FACE: {projection.width_mm:g} × {projection.length_mm:g} × "
        f"{projection.thickness_mm:g} mm",
        f"HOLES: {len(projection.holes)} × Ø{projection.holes[0].diameter_mm:g}",
        "CENTRES: " + " | ".join(
            f"({hole.face_x_mm:g}, {hole.face_y_mm:g})" for hole in projection.holes),
        f"VIEW: {projection.face}",
        f"NORMAL: {_expected_face_normal_text(projection.face_normal)}",
        f"DATUM: {projection.datum_end}",
        "PLACEMENT: X "
        f"{projection.placement_mm[0]:g} Y {projection.placement_mm[1]:g} "
        f"Z {projection.placement_mm[2]:g} mm"
        + ("" if is_rotated else " (TRANSLATION)"),
    ]
    if is_rotated:
        strings.append(
            "ROTATION: "
            f"RX {projection.placement_rotation_deg[0]:g} "
            f"RY {projection.placement_rotation_deg[1]:g} "
            f"RZ {projection.placement_rotation_deg[2]:g} deg (RIGID)")
    visible_count = sum(
        1 for item in projection.hole_visibility if item.status == HOLE_VISIBLE)
    partial_count = sum(
        1 for item in projection.hole_visibility
        if item.status == HOLE_PARTIALLY_OCCLUDED)
    hidden_count = sum(
        1 for item in projection.hole_visibility
        if item.status == HOLE_FULLY_OCCLUDED)
    strings.extend([
        f"ELEVATION: {projection.connection_elevation_visibility}",
        "ELEVATION HOLES: NOT PROJECTED",
        "FACE VIEW: FACE-ON (HOLES PROJECTED)",
        "OCCLUSION: 9 SAMPLES/HOLE, PLACED SOLIDS",
        f"HOLE STATE: {visible_count} VISIBLE, {partial_count} PARTIAL, "
        f"{hidden_count} HIDDEN",
        *[
            f"HOLE {index + 1} ({item.face_x_mm:g}, {item.face_y_mm:g}): "
            f"{item.status} ({item.blocked_samples}/{item.total_samples})"
            for index, item in enumerate(projection.hole_visibility)
        ],
        "PROJECTION: PLACED MEMBER SOLID",
        f"REVIEW PROVENANCE: {projection.provenance}",
        f"ASSEMBLY/DETAIL CONSISTENCY: {projection.consistency_status}",
    ])
    return tuple(strings)


@dataclasses.dataclass(frozen=True)
class _CirclePath:
    centre_x: float
    centre_y: float
    radius: float
    dashed: bool


#: Curve-interior validation. Four endpoints on a circle are NOT enough: a path whose
#: control points make straight lines is a diamond, not a circle. Sample each cubic at
#: these parameters and require the sampled points to stay on the circle. The standard
#: four-Bézier circle approximation deviates by a small fraction of the radius at these
#: parameters; a straight line between two cardinal points deviates by ~29% of the radius.
_CIRCLE_SAMPLE_TS = (0.25, 0.5, 0.75)
_CIRCLE_SAMPLE_RADIUS_FRACTION = 0.005
_CIRCLE_SAMPLE_MIN_POINTS = 0.05


def _bezier_interior_on_circle(segments, centre_x: float, centre_y: float,
                               radius: float) -> bool:
    tolerance = max(radius * _CIRCLE_SAMPLE_RADIUS_FRACTION,
                    _CIRCLE_SAMPLE_MIN_POINTS)
    for point0, control1, control2, point3 in segments:
        for t in _CIRCLE_SAMPLE_TS:
            one_minus = 1.0 - t
            x = (one_minus ** 3 * point0[0]
                 + 3.0 * one_minus ** 2 * t * control1[0]
                 + 3.0 * one_minus * t ** 2 * control2[0]
                 + t ** 3 * point3[0])
            y = (one_minus ** 3 * point0[1]
                 + 3.0 * one_minus ** 2 * t * control1[1]
                 + 3.0 * one_minus * t ** 2 * control2[1]
                 + t ** 3 * point3[1])
            if abs(math.hypot(x - centre_x, y - centre_y) - radius) > tolerance:
                return False
    return True


def _circle_paths_with_style(data: bytes) -> tuple[_CirclePath, ...]:
    """Every circular path + its stroke-dash state in one PDF content stream.

    The existing generator draws a circle as one `m` followed by four cubic Bézier `c`
    segments. The four segment end points are 90° apart on the circle, so their centroid
    is the centre and their mean distance from it is the radius. The latest `[array] 0 d`
    operator before the circle start is tracked, so a circle drawn under the hidden-line
    convention is distinguishable from a visible solid circle. A path whose four end
    points are not on one circle is NOT reported — this reads the real vector linework.
    """
    tokens = data.split()
    circles: list[_CirclePath] = []
    dashed = False
    bracket = ""
    in_bracket = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if in_bracket:
            part = token.decode("latin-1")
            if part.endswith("]"):
                bracket = f"{bracket} {part[:-1]}".strip()
                in_bracket = False
            else:
                bracket = f"{bracket} {part}".strip()
        elif token.startswith(b"["):
            part = token[1:].decode("latin-1")
            if part.endswith("]"):
                bracket = part[:-1].strip()
            else:
                bracket = part.strip()
                in_bracket = True
        if token == b"d":
            dashed = bool(bracket.strip())
            bracket = ""

        if index + 2 < len(tokens) and tokens[index + 2] == b"m":
            try:
                start = (float(tokens[index]), float(tokens[index + 1]))
            except ValueError:
                index += 1
                continue
            cursor = index + 3
            endpoints: list[tuple[float, float]] = []
            segments: list[tuple] = []
            complete = True
            segment_start = start
            for _segment in range(4):
                if cursor + 6 >= len(tokens) or tokens[cursor + 6] != b"c":
                    complete = False
                    break
                try:
                    control1 = (float(tokens[cursor]), float(tokens[cursor + 1]))
                    control2 = (float(tokens[cursor + 2]), float(tokens[cursor + 3]))
                    endpoint = (float(tokens[cursor + 4]), float(tokens[cursor + 5]))
                except ValueError:
                    complete = False
                    break
                segments.append((segment_start, control1, control2, endpoint))
                endpoints.append(endpoint)
                segment_start = endpoint
                cursor += 7
            if complete and len(endpoints) == 4:
                centre_x = sum(point[0] for point in endpoints) / 4.0
                centre_y = sum(point[1] for point in endpoints) / 4.0
                radii = [math.hypot(point[0] - centre_x, point[1] - centre_y)
                         for point in endpoints]
                radius = sum(radii) / 4.0
                closed = math.hypot(endpoints[3][0] - start[0],
                                    endpoints[3][1] - start[1])
                if radius > 1e-9 \
                        and max(abs(value - radius) for value in radii) < 1e-3 \
                        and closed < 1e-3 \
                        and _bezier_interior_on_circle(segments, centre_x, centre_y, radius):
                    circles.append(_CirclePath(
                        centre_x=centre_x,
                        centre_y=centre_y,
                        radius=radius,
                        dashed=dashed,
                    ))
                    index = cursor
                    continue
        index += 1
    return tuple(circles)


def _circle_paths_from_content(data: bytes) -> tuple[tuple[float, float, float], ...]:
    """Compatibility view: (centre_x_pt, centre_y_pt, radius_pt) per circular path."""
    return tuple(
        (circle.centre_x, circle.centre_y, circle.radius)
        for circle in _circle_paths_with_style(data)
    )


def _member_face_projection_check(
    reader, text: str, assembly, *, extra_occluder_solids=(),
) -> ArtifactCheck:
    """Verify the artifact's member-face projection against the placed member geometry.

    With no reviewed member-hole group the check PASSES with an explicit statement that no
    projection is claimed — the check is still reported, so the verification record says
    the face-projection question was asked and answered. A group that cannot be re-projected
    from the genuine assembly FAILS. `extra_occluder_solids` are the SAME additional placed
    solids the drawing used for a controlled occlusion case; they are never members.
    """
    try:
        projections = assembly_member_hole_projections(
            assembly, extra_occluder_solids=extra_occluder_solids)
    except MemberFaceProjectionError as error:
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the authorized assembly carries a reviewed member-face group, but its "
            f"projection could not be recomputed from the placed geometry: {error}; the "
            "artifact is NOT verified against it.",
        )
    if not projections:
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_PASSED,
            "the authorized assembly carries no reviewed member-face group; no member-face "
            "projection is claimed by the artifact or asserted by this check.",
        )
    if len(projections) > MAXIMUM_ASSEMBLY_FACE_PROJECTIONS:
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_FAILED,
            f"the authorized assembly carries {len(projections)} reviewed member-face "
            "groups, but the sheet reserves one view; no projection is verified.",
        )

    projection = projections[0]
    normalized = " ".join(text.split())
    missing = [
        value for value in _expected_member_face_projection_strings(projection)
        if value not in normalized
    ]
    if missing:
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact text does not carry the reviewed member-face projection "
            f"evidence for {projection.member_mark} ({missing}); count, diameter and centre "
            "evidence is required, and a textual VERIFIED marker alone is not accepted.",
        )

    # The DRAWN circles must sit exactly where the placed solid's measured holes project.
    # Points are PDF user-space points; the face-view origin and scale are the documented
    # layout contract shared with the generator.
    points_per_mm = 72.0 / 25.4
    origin_x, origin_y = MEMBER_FACE_VIEW_ORIGIN_MM
    expected_circles = tuple(
        (
            (origin_x + hole.face_x_mm * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
            (origin_y + hole.face_y_mm * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
            (hole.diameter_mm / 2.0 * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
            # A hole the re-assessed placed assembly occludes MUST be drawn under the
            # hidden-geometry convention, never as a visible solid-line circle.
            bool(index < len(projection.hole_visibility)
                 and projection.hole_visibility[index].status != HOLE_VISIBLE),
        )
        for index, hole in enumerate(projection.holes)
    )
    region = tuple(value * points_per_mm for value in MEMBER_FACE_VIEW_REGION_MM)

    drawn: list[_CirclePath] = []
    try:
        for page in reader.pages:
            contents = page.get_contents()
            if contents is None:
                continue
            drawn.extend(_circle_paths_with_style(contents.get_data()))
    except Exception as error:  # noqa: BLE001 — an unreadable stream cannot be verified
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector content could not be read for the member-face "
            f"projection ({type(error).__name__}: {error}); no circle is asserted.",
        )
    in_region = [
        circle for circle in drawn
        if region[0] <= circle.centre_x <= region[2]
        and region[1] <= circle.centre_y <= region[3]
    ]

    tolerance_pt = 0.02
    unmatched: list[tuple[float, float, float, bool]] = []
    remaining = list(in_region)
    for expected in expected_circles:
        match = next(
            (circle for circle in remaining
             if abs(circle.centre_x - expected[0]) <= tolerance_pt
             and abs(circle.centre_y - expected[1]) <= tolerance_pt
             and abs(circle.radius - expected[2]) <= tolerance_pt
             and circle.dashed == expected[3]),
            None,
        )
        if match is None:
            unmatched.append(expected)
        else:
            remaining.remove(match)
    if unmatched or len(in_region) != len(expected_circles):
        return _check(
            CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact's drawn member-face circles do not correspond to the placed "
            f"member's measured holes and their line convention: expected "
            f"{len(expected_circles)} circle(s) at "
            f"{[(round(x, 2), round(y, 2), round(r, 2), 'HIDDEN' if dashed else 'VISIBLE') for x, y, r, dashed in expected_circles]} "
            f"(pt), found {len(in_region)} in the reserved view "
            f"{[(round(c.centre_x, 2), round(c.centre_y, 2), round(c.radius, 2), 'HIDDEN' if c.dashed else 'VISIBLE') for c in in_region]}; "
            f"unmatched expected {len(unmatched)}. A missing, duplicated, misplaced or "
            "tampered projection (including a wrong line convention) is never accepted.",
        )
    return _check(
        CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE, CHECK_PASSED,
        f"the artifact carries the reviewed member-face projection for "
        f"{projection.member_mark}: exact face/count/diameter/centre/placement text and "
        f"{len(expected_circles)} circular vector path(s) at the coordinates measured from "
        "the placed solid. This is artifact-to-geometry correspondence, not engineering "
        "correctness.",
    )


def _ordered_segment(first, second):
    return (first, second) if first <= second else (second, first)


#: Segment matching resolution. 0.1 pt = 0.035 mm, well below any drawn outline
#: distinction while absorbing the PDF writer's coordinate formatting and tiny
#: discretisation steps.
_SEGMENT_ROUNDING = 1


def _segment_key_mm(point_a_mm, point_b_mm):
    """A direction-independent key for one PAGE-MM segment, in 0.1 pt."""
    points_per_mm = 72.0 / 25.4
    return _ordered_segment(
        (round(point_a_mm[0] * points_per_mm, _SEGMENT_ROUNDING),
         round(point_a_mm[1] * points_per_mm, _SEGMENT_ROUNDING)),
        (round(point_b_mm[0] * points_per_mm, _SEGMENT_ROUNDING),
         round(point_b_mm[1] * points_per_mm, _SEGMENT_ROUNDING)),
    )


def _segment_key_pt(point_a_pt, point_b_pt):
    """A direction-independent key for one PDF-POINT segment, rounded to 0.1 pt."""
    return _ordered_segment(
        (round(point_a_pt[0], _SEGMENT_ROUNDING),
         round(point_a_pt[1], _SEGMENT_ROUNDING)),
        (round(point_b_pt[0], _SEGMENT_ROUNDING),
         round(point_b_pt[1], _SEGMENT_ROUNDING)),
    )


def _line_segments_from_content(data: bytes) -> set[tuple]:
    """Every straight `m`/`l` segment in one PDF content stream, in points."""
    tokens = data.split()
    segments: set[tuple] = set()
    current = None
    index = 0
    while index < len(tokens):
        if index + 2 < len(tokens):
            operator = tokens[index + 2]
            if operator in (b"m", b"l"):
                try:
                    point = (float(tokens[index]), float(tokens[index + 1]))
                except ValueError:
                    point = None
                if point is not None:
                    if operator == b"l" and current is not None:
                        segments.add(_segment_key_pt(current, point))
                    current = point
        index += 1
    return segments


def _plate_outline_check(
    path: Path, expectation: SinglePartArtifactExpectation,
) -> ArtifactCheck | None:
    """M7 — whether the artifact actually DRAWS the dispatch-measured plate outline.

    The expected outline is the vertices measured from the generated plate solid (dispatch),
    mapped to the component sheet with the SAME pure layout the drawing uses. Every expected
    edge must be present in the artifact's real `m`/`l` linework. A textual annotation alone
    is never accepted, and a rectangular `re` outline cannot satisfy this check.
    """
    if not expectation.plate_outline:
        return None
    if expectation.plate_dimensions_mm is None:
        return _check(
            CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
            "a reviewed plate outline is expected but the dispatch recorded no measured plate "
            "dimensions; the drawn outline cannot be located.")
    try:
        from app.cad_engine.component_layout import component_layout

        width, height, _thickness = (
            float(value) for value in expectation.plate_dimensions_mm)
        origin, scale = component_layout(width, height)
        points_mm = [
            (origin[0] + float(x) * scale, origin[1] + float(y) * scale)
            for x, y in expectation.plate_outline
        ]
    except (TypeError, ValueError) as error:
        return _check(
            CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
            f"the expected plate outline could not be mapped to the sheet ({error}); no "
            "outline is asserted.")
    expected_segments = {
        _segment_key_mm(points_mm[index], points_mm[(index + 1) % len(points_mm)])
        for index in range(len(points_mm))
    }
    drawn: set[tuple] = set()
    try:
        reader = PdfReader(str(path))
        raw_text = _extract_pdf_text(reader)
        from app.cad_engine.drawing_contracts import parse_plate_outline_text

        parsed = parse_plate_outline_text(raw_text)
        expected = parse_plate_outline_text(
            "\n".join(expectation.plate_outline_annotation))
        if parsed.occurrences != 1:
            return _check(
                CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
                f"the artifact carries {parsed.occurrences} reviewed plate-outline row(s); "
                "exactly one is required and a duplicate or missing row is refused.")
        if (parsed.vertex_count, parsed.chamfer_count, parsed.oblique_count,
                parsed.straight_count, parsed.callout, parsed.source_drawing,
                parsed.source_page, parsed.source_detail) != (
                expected.vertex_count, expected.chamfer_count, expected.oblique_count,
                expected.straight_count, expected.callout, expected.source_drawing,
                expected.source_page, expected.source_detail):
            return _check(
                CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
                "the artifact's reviewed plate-outline rows differ from the reviewed record "
                "(vertex/feature counts, literal callout or source address); no outline is "
                "asserted.")
        for page in reader.pages:
            contents = page.get_contents()
            if contents is not None:
                drawn.update(_line_segments_from_content(contents.get_data()))
    except Exception as error:  # noqa: BLE001 — an unreadable stream cannot be verified
        return _check(
            CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector content could not be read for the plate outline "
            f"({type(error).__name__}: {error}); no outline is asserted.")
    missing = [segment for segment in expected_segments if segment not in drawn]
    if missing:
        sample = sorted(missing)[:5]
        return _check(
            CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_FAILED,
            f"the artifact's linework does not contain the measured plate outline: "
            f"{len(missing)} of {len(expected_segments)} expected edge segment(s) are missing "
            f"(sample {sample}); a bounding box or an annotation is not the reviewed outline.")
    return _check(
        CHECK_PLATE_OUTLINE_VERIFIABLE, CHECK_PASSED,
        f"the artifact draws every one of {len(expected_segments)} measured plate-outline "
        "edge segment(s) at the reviewed cut vertices; artifact-to-measurement correspondence "
        "only, not engineering approval.")


def _elevation_projection_check(reader, text: str, assembly) -> ArtifactCheck:
    """Verify the TRUE connection-elevation outline against the placed solids.

    Recomputes the HLR projection from the authorized assembly, checks the exact evidence
    text, then requires every expected VISIBLE projected edge segment to be present in the
    artifact's real vector linework. An axis-aligned bounding-box drawing cannot satisfy
    this: its edges are not the projected silhouette's edges.
    """
    try:
        solids, _members = assembly_projection_solids(assembly)
        drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
    except ProjectionError as error:
        return _check(
            CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the authorized assembly's connection elevation could not be recomputed from "
            f"its placed solids: {error}; the artifact is NOT verified against it.",
        )

    normalized = " ".join(text.split())
    expected_text = (
        "CONNECTION ELEVATION — TRUE SOLID OUTLINE",
        *projected_drawing_evidence(drawing),
    )
    missing_text = [value for value in expected_text if value not in normalized]
    if missing_text:
        return _check(
            CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact text does not carry the true projected elevation evidence "
            f"({missing_text}); an outline claim is required, and a textual marker alone "
            "is not accepted.",
        )

    expected_segments = set()
    for edge in drawing.visible_edges:
        for point_a, point_b in zip(edge.points, edge.points[1:]):
            expected_segments.add(_segment_key_mm(
                drawing.to_page(point_a), drawing.to_page(point_b)))
    if not expected_segments:
        return _check(
            CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the recomputed elevation has no visible edge segments to verify.",
        )

    drawn: set[tuple] = set()
    try:
        for page in reader.pages:
            contents = page.get_contents()
            if contents is None:
                continue
            drawn.update(_line_segments_from_content(contents.get_data()))
    except Exception as error:  # noqa: BLE001 — an unreadable stream cannot be verified
        return _check(
            CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector content could not be read for the projected elevation "
            f"({type(error).__name__}: {error}); no outline is asserted.",
        )

    missing_segments = [segment for segment in expected_segments if segment not in drawn]
    if missing_segments:
        sample = sorted(missing_segments)[:5]
        return _check(
            CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector linework does not contain the true projected outline: "
            f"{len(missing_segments)} of {len(expected_segments)} expected visible edge "
            f"segment(s) are missing (sample {sample}); a bounding-box outline is not the "
            "projected solid, and no substitute outline is accepted.",
        )

    return _check(
        CHECK_ELEVATION_PROJECTION_VERIFIABLE, CHECK_PASSED,
        f"the artifact carries the HLR-projected outline of {len(solids)} placed solid(s): "
        f"{len(drawing.visible_edges)} visible / {len(drawing.hidden_edges)} hidden edges, "
        f"extent {drawing.x_extent_mm:g} × {drawing.y_extent_mm:g} mm, and every one of "
        f"{len(expected_segments)} expected visible edge segment is present in the vector "
        "linework. Artifact-to-geometry correspondence only; no engineering approval.",
    )


def _artifact_result(
    dispatch_result: DrawingDispatchResult,
    verification_status: str,
    path: Path | None,
    file_size: int | None,
    sha256: str | None,
    page_count: int | None,
    checks: tuple[ArtifactCheck, ...],
    recorded_file_count: int,
) -> ArtifactVerificationResult:
    summary_lines = [
        ARTIFACT_VERIFICATION_SCOPE_STATEMENT,
        f"verification_status = {verification_status}",
        f"dispatch_output_status = {dispatch_result.output_status}",
    ]
    if path is None:
        summary_lines.append("artifact = none")
    else:
        parts = [f"artifact = {path}"]
        if file_size is not None:
            parts.append(f"{file_size} bytes")
        if sha256 is not None:
            parts.append(f"sha256 = {sha256}")
        if page_count is not None:
            parts.append(f"{page_count} page(s)")
        summary_lines.append(", ".join(parts))
    if recorded_file_count > 1:
        summary_lines.append(
            f"note: the manifest records {recorded_file_count} generated files; verification "
            "inspected the first recorded artifact"
        )
    return ArtifactVerificationResult(
        connection_id=dispatch_result.connection_id,
        dispatch_output_status=dispatch_result.output_status,
        verification_status=verification_status,
        artifact_path=path,
        artifact_format=path.suffix.lstrip(".") if path is not None else None,
        file_size_bytes=file_size,
        sha256=sha256,
        page_count=page_count,
        checks=checks,
        failures=tuple(check for check in checks if check.status == CHECK_FAILED),
        summary=tuple(summary_lines),
        reference_identity=dispatch_result.reference_identity,
    )


def _attachment_placement_check(assembly, text: str) -> ArtifactCheck:
    """M63 — verify the reviewed attachment-placement annotation AND its geometry tie.

    The exact per-member surface, plate-face, offset, rotation and frame text must be
    present. Matching text is not sufficient on its own: the same placement records are
    re-derived against the ACTUAL placed member faces and must reproduce the assembly's
    own plate transform within the existing tolerances. Missing, altered or contradictory
    annotations fail; an assembly with no explicit placement has no annotation to check.
    """
    placements = tuple(getattr(assembly, "attachment_placements", ()) or ())
    requirement = getattr(assembly, "attachment_placement_required", False)
    normalized = " ".join(text.split())
    if not placements:
        # M8B — ABSENCE IS NOT EVIDENCE OF "NOT REQUIRED". The tri-state requirement, a
        # carried derived transform, or an annotation printed by the artifact each makes the
        # missing evidence a refusal; only a positively-not-required assembly keeps the
        # historical pass.
        if getattr(assembly, "derived_connection_transform", None) is not None:
            return _check(
                CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
                "the assembly carries a derived connection transform but no reviewed "
                "attachment placement records; the derivation has no evidence and is not "
                "accepted.")
        if "ATTACH PLACEMENT —" in normalized:
            return _check(
                CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
                "the artifact prints an attachment-placement annotation but the assembly "
                "carries no reviewed attachment placement records; a rendered annotation "
                "that no record substantiates is not accepted.")
        if requirement is True:
            return _check(
                CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
                "a reviewed attachment placement is REQUIRED for this assembly, but none "
                "is carried; the drawing carries no placement evidence and no transform can "
                "be re-derived.")
        if requirement is None:
            return _check(
                CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE,
                CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
                "whether this assembly requires an attachment placement could not be "
                "established; absence of evidence is not treated as absence of a "
                "requirement.")
        return _check(
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_PASSED,
            "no explicit attachment placement is required for this assembly; no placement "
            "annotation is required.",
        )
    expected = _attachment_placement_expected_strings(assembly)
    missing = [value for value in expected if value not in normalized]
    if missing:
        return _check(
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact text does not contain the reviewed attachment-placement "
            f"annotation fragments {missing}; an annotation is required when an explicit "
            "placement is carried, and a partial or altered one is not accepted.",
        )

    if isinstance(assembly, ReviewedMultiMemberConnectionAssembly):
        placed_members = tuple(assembly.members)
        attachments = tuple(assembly.attachments)
    else:
        placed_members = (assembly.member_a, assembly.member_b)
        attachments = (assembly.attachment_a, assembly.attachment_b)
    derived = derive_connection_transform_from_placements(
        placements, placed_members=placed_members, attachments=attachments)
    if not derived.established:
        return _check(
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the annotated attachment placements do not state ONE transform against the "
            "actual placed member faces: " + " ".join(derived.problems),
        )

    recorded = getattr(assembly, "derived_connection_transform", None)
    target_translation = (
        recorded.translation_mm if recorded is not None
        else (assembly.location.x, assembly.location.y, assembly.location.z))
    target_rotation = (
        recorded.rotation_deg if recorded is not None
        else (assembly.location.rotation_x, assembly.location.rotation_y,
              assembly.location.rotation_z))
    if any(abs(derived.translation_mm[index] - target_translation[index])
           > ATTACHMENT_PLACEMENT_TOLERANCE_MM for index in range(3)) or any(
            abs(derived.rotation_deg[index] - target_rotation[index])
            > ATTACHMENT_ROTATION_TOLERANCE_DEG for index in range(3)):
        return _check(
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the annotated placement values re-derive transform "
            f"{derived.translation_mm!r}/{derived.rotation_deg!r}, which does not agree "
            f"with the assembly's own transform {target_translation!r}/"
            f"{target_rotation!r}; matching text is not accepted as proof of the feature.",
        )

    # M8B — the transform the plate was ACTUALLY built with. A re-pointed assembly whose
    # records and text agree with each other must still fail when the built plate sits
    # somewhere else.
    built_location = getattr(
        getattr(assembly, "connection_geometry", None), "location", None)
    if built_location is not None:
        built_translation = (
            built_location.x, built_location.y, built_location.z)
        built_rotation = (
            built_location.rotation_x, built_location.rotation_y,
            built_location.rotation_z)
        if any(abs(derived.translation_mm[index] - built_translation[index])
               > ATTACHMENT_PLACEMENT_TOLERANCE_MM for index in range(3)) or any(
                abs(derived.rotation_deg[index] - built_rotation[index])
                > ATTACHMENT_ROTATION_TOLERANCE_DEG for index in range(3)):
            return _check(
                CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
                "the reviewed placement transform does not agree with the transform the "
                "plate was ACTUALLY built with; the assembly was re-pointed after the "
                "plate was positioned, and matching records/text do not override the "
                "built geometry.")

    return _check(
        CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_PASSED,
        f"{len(placements)} attachment placement(s): the exact surface/plate-face/offset/"
        "rotation/frame text is present AND the values re-derive the assembly's actual "
        "plate transform from the placed member faces.",
    )


def _verify_single_artifact(
    dispatch_result: DrawingDispatchResult,
    *,
    assembly: ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly | None = None,
    extra_occluder_solids=(),
    weld_requirement: object | None = None,
    bolt_specifications: Sequence[object] = (),
) -> ArtifactVerificationResult:
    """
    Independently inspects the actual artifact recorded by the genuine
    7AF DrawingDispatchResult — never by re-dispatching, never by
    calling the drawing generator, never by re-running any gate.

      - BLOCKED_REVIEW / BLOCKED_CONFIRMATION -> NO_ARTIFACT: the
        generator was never invoked by 7AF, so nothing is located,
        opened or parsed.
      - GENERATION_FAILED -> NO_ARTIFACT: a failed generation is never
        reinterpreted as a produced artifact.
      - GENERATED -> the first recorded file is verified by executing,
        in order, the deterministic checks FILE_EXISTS, FILE_REGULAR,
        ARTIFACT_HASH, FILE_NONEMPTY, FORMAT_READABLE (real parser),
        FORMAT_STRUCTURE_VALID, PAGE_COUNT_VALID,
        DRAWING_CONTENT_PRESENT, IDENTITY_VERIFIABLE and
        GEOMETRY_FIELDS_VERIFIABLE, stopping at the first failure.
        Any FAILED check -> FAILED; otherwise any
        NOT_VERIFIABLE_FROM_ARTIFACT check -> NOT_VERIFIABLE; otherwise
        VERIFIED.

    `assembly` is the genuine reviewed assembly the artifact was
    generated from (the pipeline's reviewed_assembly). Without it the
    artifact-to-assembly correspondence check reports
    NOT_VERIFIABLE_FROM_ARTIFACT — correspondence is never asserted on
    faith.

    Read-only and deterministic: the artifact is hashed and parsed,
    never opened for writing, never repaired, never replaced.
    """
    if not isinstance(dispatch_result, DrawingDispatchResult):
        raise TypeError(
            f"dispatch_result must be the genuine DrawingDispatchResult (got "
            f"{type(dispatch_result).__name__}); verification inspects what 7AF actually "
            "recorded, never anything else."
        )
    if assembly is not None and not isinstance(
        assembly, (ReviewedTwoMemberConnectionAssembly, ReviewedMultiMemberConnectionAssembly)
    ):
        raise TypeError(
            f"assembly must be a ReviewedTwoMemberConnectionAssembly or a "
            f"ReviewedMultiMemberConnectionAssembly (got {type(assembly).__name__}); "
            "correspondence is verified against the genuine reviewed assembly only."
        )

    status = dispatch_result.output_status
    if status == OUTPUT_STATUS_BLOCKED_REVIEW:
        return _no_artifact_result(
            dispatch_result,
            "7AF recorded BLOCKED_REVIEW: the drawing generator was never invoked, no artifact "
            "exists and nothing was parsed.",
        )
    if status == OUTPUT_STATUS_BLOCKED_CONFIRMATION:
        return _no_artifact_result(
            dispatch_result,
            "7AF recorded BLOCKED_CONFIRMATION: the drawing generator was never invoked, no "
            "artifact exists and nothing was parsed.",
        )
    if status == OUTPUT_STATUS_GENERATION_FAILED:
        error = dispatch_result.generation_error or "no error detail recorded"
        return _no_artifact_result(
            dispatch_result,
            f"7AF recorded GENERATION_FAILED ({error}); a failed generation is never "
            "reinterpreted as a produced artifact.",
        )
    if status != OUTPUT_STATUS_GENERATED:
        raise ValueError(
            f"unrecognized 7AF output_status {status!r}; verification understands only the "
            "genuine 7AF statuses."
        )

    files = dispatch_result.generated_files
    if not files:
        checks = (
            _check(
                CHECK_FILE_EXISTS,
                CHECK_FAILED,
                "the 7AF manifest records GENERATED but no artifact file; there is nothing to "
                "verify",
            ),
        )
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, None, None, None, None, checks, 0,
        )

    path = files[0]
    checks: list[ArtifactCheck] = []
    file_size: int | None = None
    sha256: str | None = None
    page_count: int | None = None

    if not path.exists():
        checks.append(_check(
            CHECK_FILE_EXISTS, CHECK_FAILED,
            f"the recorded artifact {path} does not exist; 7AG never hunts for a substitute "
            "file and never regenerates.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, 0, None, None, tuple(checks),
            len(files),
        )
    checks.append(_check(CHECK_FILE_EXISTS, CHECK_PASSED, f"{path} exists"))

    if not path.is_file():
        checks.append(_check(
            CHECK_FILE_REGULAR, CHECK_FAILED,
            f"{path} is not a regular file; nothing was opened.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, 0, None, None, tuple(checks),
            len(files),
        )
    checks.append(_check(CHECK_FILE_REGULAR, CHECK_PASSED, f"{path} is a regular file"))

    try:
        sha256 = _sha256_of(path)
    except OSError as error:
        checks.append(_check(
            CHECK_ARTIFACT_HASH, CHECK_FAILED,
            f"the artifact could not be read for hashing: {type(error).__name__}: {error}",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, 0, None, None, tuple(checks),
            len(files),
        )
    checks.append(_check(
        CHECK_ARTIFACT_HASH, CHECK_PASSED,
        f"sha256 = {sha256} (a deterministic artifact identity, not an engineering "
        "verification)",
    ))

    try:
        file_size = path.stat().st_size
    except OSError as error:
        checks.append(_check(
            CHECK_FILE_NONEMPTY, CHECK_FAILED,
            f"the artifact's size could not be read: {type(error).__name__}: {error}",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, 0, sha256, None, tuple(checks),
            len(files),
        )
    if file_size <= 0:
        checks.append(_check(
            CHECK_FILE_NONEMPTY, CHECK_FAILED,
            "the artifact is empty (0 bytes); an empty file is not a drawing.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, 0, sha256, None, tuple(checks),
            len(files),
        )
    checks.append(_check(CHECK_FILE_NONEMPTY, CHECK_PASSED, f"{file_size} bytes"))

    try:
        reader = PdfReader(path)
    except Exception as error:  # noqa: BLE001 — every parse failure is recorded, never repaired
        checks.append(_check(
            CHECK_FORMAT_READABLE, CHECK_FAILED,
            f"the real PDF parser could not open the artifact ({type(error).__name__}: "
            f"{error}); the file is not a readable PDF and was NOT repaired or regenerated.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), len(files),
        )
    if reader.is_encrypted:
        checks.append(_check(
            CHECK_FORMAT_READABLE, CHECK_FAILED,
            "the artifact is encrypted; its content cannot be read and it cannot be verified.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), len(files),
        )
    checks.append(_check(CHECK_FORMAT_READABLE, CHECK_PASSED, "opened by the real PDF parser"))

    data = path.read_bytes()
    header_ok = data.startswith(b"%PDF-")
    trailer_ok = data.rstrip(_TRAILING_BYTES_TO_IGNORE).endswith(b"%%EOF")
    if not header_ok and not trailer_ok:
        checks.append(_check(
            CHECK_FORMAT_STRUCTURE_VALID, CHECK_FAILED,
            "the artifact has no PDF header and no %%EOF trailer marker; the PDF appears "
            "truncated or structurally incomplete.",
        ))
    elif not header_ok:
        checks.append(_check(
            CHECK_FORMAT_STRUCTURE_VALID, CHECK_FAILED,
            "the artifact does not start with a PDF header; the PDF appears structurally "
            "incomplete.",
        ))
    elif not trailer_ok:
        checks.append(_check(
            CHECK_FORMAT_STRUCTURE_VALID, CHECK_FAILED,
            "the artifact has no %%EOF trailer marker at the end of the bytes; the PDF "
            "appears truncated.",
        ))
    else:
        checks.append(_check(
            CHECK_FORMAT_STRUCTURE_VALID, CHECK_PASSED,
            "PDF header present and %%EOF trailer marker present at the end of the bytes",
        ))

    if checks[-1].status == CHECK_FAILED:
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), len(files),
        )

    try:
        page_count = len(reader.pages)
    except Exception as error:  # noqa: BLE001
        checks.append(_check(
            CHECK_PAGE_COUNT_VALID, CHECK_FAILED,
            f"the page count could not be read ({type(error).__name__}: {error}).",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), len(files),
        )
    if page_count <= 0:
        checks.append(_check(
            CHECK_PAGE_COUNT_VALID, CHECK_FAILED,
            "the PDF contains zero pages; a drawing with no pages has no content.",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), len(files),
        )
    checks.append(_check(CHECK_PAGE_COUNT_VALID, CHECK_PASSED, f"{page_count} page(s)"))

    try:
        text = _extract_pdf_text(reader)
    except Exception as error:  # noqa: BLE001
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_FAILED,
            f"text could not be extracted from the artifact ({type(error).__name__}: {error}).",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, page_count,
            tuple(checks), len(files),
        )
    try:
        vector_present = _vector_drawing_present(reader)
    except Exception as error:  # noqa: BLE001
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_FAILED,
            f"the content stream could not be inspected for vector linework "
            f"({type(error).__name__}: {error}).",
        ))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, page_count,
            tuple(checks), len(files),
        )

    text_present = bool(text.strip())
    if text_present and vector_present:
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_PASSED,
            "extractable text present and vector drawing operators present in the content "
            "stream — the artifact is a drawing, not a blank page",
        ))
    elif text_present:
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_FAILED,
            "the artifact has extractable text but NO vector drawing operators in its content "
            "stream; the existing generator's output always carries vector linework, so this "
            "is not a drawing the generator produced.",
        ))
    elif vector_present:
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_FAILED,
            "the artifact has vector linework but NO extractable text; the existing "
            "generator's output always carries its title-block and dimension text.",
        ))
    else:
        checks.append(_check(
            CHECK_DRAWING_CONTENT_PRESENT, CHECK_FAILED,
            "the artifact has neither extractable text nor vector drawing operators: it is a "
            "technically valid blank page, not a drawing.",
        ))

    if checks[-1].status == CHECK_FAILED:
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, page_count,
            tuple(checks), len(files),
        )

    if dispatch_result.connection_id is None:
        checks.append(_check(
            CHECK_IDENTITY_VERIFIABLE, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "the 7AF manifest carries no connection identity, so the recorded filename can be "
            "checked against nothing; identity is NOT asserted.",
        ))
    else:
        expected_stem = f"{dispatch_result.connection_id}{_FABRICATION_SUFFIX}"
        if path.stem == expected_stem:
            checks.append(_check(
                CHECK_IDENTITY_VERIFIABLE, CHECK_PASSED,
                f"the recorded filename {path.name} carries the manifest's connection identity "
                f"{dispatch_result.connection_id}",
            ))
        else:
            checks.append(_check(
                CHECK_IDENTITY_VERIFIABLE, CHECK_FAILED,
                f"the recorded artifact {path.name} does not carry the manifest's connection "
                f"identity {dispatch_result.connection_id} (expected stem "
                f"{expected_stem!r}).",
            ))

    if assembly is None:
        checks.append(_check(
            CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "no authorized reviewed assembly was supplied for comparison; "
            "artifact-to-assembly correspondence was not evaluated and is NOT asserted.",
        ))
        checks.append(_check(
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "no reviewed assembly was supplied, so no attachment-placement annotation can "
            "be checked against it; NOT asserted.",
        ))
    else:
        expected = _expected_geometry_strings(assembly)
        normalized = " ".join(text.split())
        missing = [string for string in expected if string not in normalized]
        hole_structure_failure = _hole_feature_structure_failure(assembly, normalized)
        # M4 — the reviewed GENERAL weld requirement is printed as a source-attributed note.
        # It is checked only when the caller supplies one, and it is never a located weld.
        weld_note_failure = _weld_note_structure_failure(weld_requirement, normalized)
        # M5 — a reviewed bolt CALL-OUT is compared only when the caller supplies specifications.
        bolt_callout_failure = _bolt_callout_structure_failure(
            bolt_specifications, normalized)
        structural_failures = [text for text in (hole_structure_failure, weld_note_failure,
                                                 bolt_callout_failure) if text]
        if missing or structural_failures:
            detail = f"the artifact text does not contain the assembly's deterministic "
            detail += f"fields: {missing}" if missing else ""
            if structural_failures:
                detail += ("; " if missing else "") + "; ".join(structural_failures)
            checks.append(_check(
                CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_FAILED, detail,
            ))
        else:
            checks.append(_check(
                CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_PASSED,
                f"all {len(expected)} assembly-derived fields are present in the artifact text "
                "(connection ids, member marks, section names, lengths, hole diameters, and "
                "reviewed hole-feature locations)",
            ))

        # M63 — the explicit reviewed attachment placement: exact annotation text AND the
        # values re-derived against the placed member faces / assembly transform.
        checks.append(_attachment_placement_check(assembly, text))

        # MILESTONE 35 — a reviewed member-face group is verified from the PLACED member
        # geometry, not from a textual VERIFIED line: the expected evidence is recomputed and
        # the drawn circular paths are matched at those projected coordinates.
        checks.append(_member_face_projection_check(
            reader, text, assembly,
            extra_occluder_solids=extra_occluder_solids))
        checks.append(_elevation_projection_check(reader, text, assembly))

    statuses = {check.status for check in checks}
    if CHECK_FAILED in statuses:
        verification_status = VERIFICATION_STATUS_FAILED
    elif CHECK_NOT_VERIFIABLE_FROM_ARTIFACT in statuses:
        verification_status = VERIFICATION_STATUS_NOT_VERIFIABLE
    else:
        verification_status = VERIFICATION_STATUS_VERIFIED

    return _artifact_result(
        dispatch_result, verification_status, path, file_size, sha256, page_count,
        tuple(checks), len(files),
    )


def _one_file_dispatch(dispatch_result: DrawingDispatchResult, path: Path) -> DrawingDispatchResult:
    """A one-file view of the same dispatch, for the UNCHANGED per-artifact verifier."""
    return dataclasses.replace(dispatch_result, generated_files=(path,))


def _single_part_identity_check(
    path: Path, expectation: SinglePartArtifactExpectation,
) -> ArtifactCheck:
    """Whether the part sheet's own title-block text carries the expected identity fields.

    Presence only: no dimension is measured, no engineering value is judged. A missing or
    unreadable artifact is FAILED; the generic checks already name the underlying cause.
    """
    try:
        text = " ".join(_extract_pdf_text(PdfReader(path)).split())
    except Exception as error:  # noqa: BLE001 — identity cannot be read from an unreadable file
        return _check(
            CHECK_IDENTITY_VERIFIABLE, CHECK_FAILED,
            f"the single-part artifact could not be read for identity ({type(error).__name__}: "
            f"{error}); no identity is asserted.",
        )

    expected = [f"MARK {expectation.piece_mark}"]
    if expectation.section is not None:
        expected.append(f"SECTION {expectation.section}")
    if expectation.length_mm is not None:
        expected.append(f"LENGTH {float(expectation.length_mm):g} mm")
    if expectation.quantity is not None:
        expected.append(f"QTY {expectation.quantity}")

    # A component-plate part sheet must carry the reviewed plate/hole evidence. The values
    # are the dispatch's own measured expectations (plate bounds, hole groups, edge/spacing
    # chains and preserved source references); this is PRESENCE evidence, never a claim that
    # the drawn geometry is dimensionally correct beyond the reviewed source.
    plate_expected: list[str] = []
    if expectation.member_hole_detail_required:
        if expectation.plate_dimensions_mm is not None:
            xlen, ylen, zlen = (
                float(value) for value in expectation.plate_dimensions_mm)
            plate_expected.append(
                f"FACE: {xlen:g} × {ylen:g} × {zlen:g} mm")
        else:
            plate_expected.append("FACE:")
        plate_expected.append("HOLES:")
        plate_expected.extend(
            f"{count} × Ø{float(diameter):g}"
            for count, diameter in expectation.hole_groups)
        if expectation.chain_values_mm:
            plate_expected.append("PATTERN:")
            plate_expected.extend(
                f" {float(value):g} " for value in expectation.chain_values_mm)
        if expectation.member_hole_centres_mm:
            plate_expected.append(
                "CENTRES: " + " | ".join(
                    f"({float(x):g}, {float(y):g})"
                    for x, y in expectation.member_hole_centres_mm))
        if expectation.member_hole_provenance is not None:
            plate_expected.append(
                f"REVIEW PROVENANCE: {expectation.member_hole_provenance}")
        if expectation.member_hole_consistency_status is not None:
            plate_expected.append(
                "ASSEMBLY/DETAIL CONSISTENCY: "
                f"{expectation.member_hole_consistency_status}")
    elif expectation.plate_detail_required:
        if expectation.plate_dimensions_mm is not None:
            xlen, ylen, zlen = (
                float(value) for value in expectation.plate_dimensions_mm)
            plate_expected.append(
                f"PLATE: {xlen:g} × {ylen:g} × {zlen:g} mm")
        else:
            plate_expected.append("PLATE:")
        if expectation.plate_holes_not_stated:
            # M6 — an ADDITIONAL plate whose holes/outline are not source-established is
            # drawn under the INCOMPLETE heading, with the exact reasons. It must NOT
            # carry any hole/pattern evidence: a plate never borrows another plate's holes.
            plate_expected.extend(expectation.plate_incomplete_notes)
        elif expectation.no_holes:
            plate_expected.append("HOLES: NONE (REVIEWED NO_HOLES)")
        else:
            plate_expected.append("HOLES:")
            plate_expected.extend(
                f"{count} × Ø{float(diameter):g}"
                for count, diameter in expectation.hole_groups)
            if expectation.single_hole_centre_mm is not None:
                x, y = expectation.single_hole_centre_mm
                plate_expected.append(
                    f"PATTERN: 1 HOLE X={float(x):g} Y={float(y):g}")
            else:
                plate_expected.append("PATTERN:")
                plate_expected.extend(
                    f" {float(value):g} " for value in expectation.chain_values_mm)

    if expectation.plate_outline_annotation:
        # M7 — the exact reviewed outline rows, including the literal source callout and the
        # source address. Presence only; the geometry is checked separately below.
        plate_expected.extend(expectation.plate_outline_annotation)

    if expectation.member_hole_detail_required or expectation.plate_detail_required:
        plate_expected.extend(expectation.source_references)
        if expectation.source_document_sha256 is not None:
            plate_expected.append(expectation.source_document_sha256)
        if expectation.source_mass_kg is not None:
            plate_expected.append(
                f"SOURCE MASS {float(expectation.source_mass_kg):.1f} kg")
        if expectation.source_area_m2 is not None:
            plate_expected.append(
                f"SOURCE AREA {float(expectation.source_area_m2):.2f} m²")

    if not expectation.plate_outline and "PLATE OUTLINE (REVIEWED):" in text:
        return _check(
            CHECK_IDENTITY_VERIFIABLE, CHECK_FAILED,
            "the sheet prints a PLATE OUTLINE but no reviewed outline was supplied for this "
            "component; a cut is never drawn or claimed without a reviewed source record.",
        )

    if expectation.plate_holes_not_stated:
        borrowed = [label for label in ("HOLES:", "PATTERN:") if label in text]
        if borrowed:
            return _check(
                CHECK_IDENTITY_VERIFIABLE, CHECK_FAILED,
                "the plate's hole evidence is NOT STATED, but the sheet prints "
                f"{borrowed}; a plate component must never carry another plate's hole "
                "pattern or a hole count the source does not state.",
            )

    missing = [value for value in (*expected, *plate_expected) if value not in text]
    if missing:
        return _check(
            CHECK_IDENTITY_VERIFIABLE, CHECK_FAILED,
            f"the single-part artifact text does not contain the expected identity/plate "
            f"evidence: {missing}; dimensional or engineering correctness is NOT evaluated "
            "here.",
        )
    return _check(
        CHECK_IDENTITY_VERIFIABLE, CHECK_PASSED,
        f"the single-part artifact text carries every expected identity field "
        f"({len(expected)})"
        + (f" and every expected plate/hole evidence item ({len(plate_expected)})"
           if plate_expected else "")
        + "; identity/evidence presence only — dimensional or engineering correctness is "
        "NOT evaluated here.",
    )


def _artifact_status(checks: Sequence[ArtifactCheck]) -> str:
    statuses = {check.status for check in checks}
    if CHECK_FAILED in statuses:
        return VERIFICATION_STATUS_FAILED
    if CHECK_NOT_VERIFIABLE_FROM_ARTIFACT in statuses:
        return VERIFICATION_STATUS_NOT_VERIFIABLE
    return VERIFICATION_STATUS_VERIFIED


def _section_decision_binding_check(
    expectation: SinglePartArtifactExpectation,
    current_section_bindings: Mapping | None,
) -> ArtifactCheck | None:
    """M66F — is this part's recorded decision/catalogue binding still current?

    An expectation with no recorded binding predates the M66F contract and gets no check
    (existing behaviour unchanged). An expectation WITH a binding can only be called current
    if the caller supplied the current governing binding for the same member/piece. Absence
    of that current binding is NOT_VERIFIABLE, never PASSED: an artifact must not keep
    appearing current merely because its bytes still hash.
    """
    recorded = getattr(expectation, "section_decision_binding", None)
    if recorded is None:
        return None
    recorded_digest = catalogue_binding_digest(recorded)
    if recorded_digest is None:
        return _check(
            CHECK_SECTION_DECISION_BINDING, CHECK_FAILED,
            "the part expectation records a section-decision binding without a valid digest; "
            "it cannot be revalidated.",
        )
    if current_section_bindings is None:
        return _check(
            CHECK_SECTION_DECISION_BINDING, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "the part carries a recorded section-decision binding, but no current governing "
            "binding was supplied; the artifact must be revalidated before it is presented as "
            "current.",
        )
    key = getattr(expectation, "member_id", None) or expectation.piece_mark
    current = current_section_bindings.get(key)
    current_digest = catalogue_binding_digest(current)
    if current_digest is None:
        return _check(
            CHECK_SECTION_DECISION_BINDING, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            f"no current section-decision binding is available for {key!r}; the artifact "
            "must be revalidated before it is presented as current.",
        )
    if current_digest != recorded_digest:
        return _check(
            CHECK_SECTION_DECISION_BINDING, CHECK_FAILED,
            f"the part was produced under section-decision binding {recorded_digest}, but "
            f"the governing binding is {current_digest}; the artifact is STALE until "
            "regenerated or explicitly revalidated.",
        )
    return _check(
        CHECK_SECTION_DECISION_BINDING, CHECK_PASSED,
        f"the part's recorded section-decision binding matches the governing binding "
        f"({recorded_digest}).",
    )


def _additional_artifact(
    dispatch_result: DrawingDispatchResult,
    path: Path,
    *,
    artifact_kind: str,
    expectation: SinglePartArtifactExpectation | None,
    current_section_bindings: Mapping | None = None,
) -> VerifiedArtifact:
    """Verify one ADDITIONAL artifact independently, reusing the unchanged per-file checks.

    The existing verifier is invoked on a one-file view with no assembly; its connection
    filename check and assembly-correspondence check do not apply to an additional artifact
    and are removed. A single-part artifact's identity is then checked against the caller's
    expectations; an artifact with no expectation gets identity NOT_VERIFIABLE.
    """
    base = verify_drawing_artifact(_one_file_dispatch(dispatch_result, path))
    checks = [
        check for check in base.checks
        if check.code not in (
            CHECK_IDENTITY_VERIFIABLE,
            CHECK_GEOMETRY_FIELDS_VERIFIABLE,
            # M63 — attachment placement is a CONNECTION-artifact check. A single-part or
            # unknown additional artifact has no connection transform or placement row; the
            # check is not applicable and must not downgrade the part artifact's status.
            CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE,
        )
    ]
    if not any(check.status == CHECK_FAILED for check in checks):
        if artifact_kind == ARTIFACT_KIND_SINGLE_PART:
            checks.append(_single_part_identity_check(path, expectation))
            outline_check = _plate_outline_check(path, expectation)
            if outline_check is not None:
                checks.append(outline_check)
            binding_check = _section_decision_binding_check(
                expectation, current_section_bindings)
            if binding_check is not None:
                checks.append(binding_check)
        else:
            checks.append(_check(
                CHECK_IDENTITY_VERIFIABLE, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
                "no identity expectation was supplied for this additional artifact; it was "
                "verified for integrity only and its identity is NOT asserted.",
            ))
    checks = tuple(checks)
    return VerifiedArtifact(
        artifact_path=path,
        artifact_kind=artifact_kind,
        verification_status=_artifact_status(checks),
        artifact_format=base.artifact_format,
        file_size_bytes=base.file_size_bytes,
        sha256=base.sha256,
        page_count=base.page_count,
        checks=checks,
        failures=tuple(check for check in checks if check.status == CHECK_FAILED),
    )


def _verify_every_artifact(
    dispatch_result: DrawingDispatchResult,
    *,
    assembly: ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly | None,
    single_part_expectations: Sequence[SinglePartArtifactExpectation],
    extra_occluder_solids=(),
    current_section_bindings: Mapping | None = None,
    weld_requirement: object | None = None,
    bolt_specifications: Sequence[object] = (),
) -> ArtifactVerificationResult:
    """Verify every recorded artifact; the primary keeps the existing singular fields."""
    files = tuple(dispatch_result.generated_files)
    expectations: dict[Path, SinglePartArtifactExpectation] = {}
    for expectation in single_part_expectations:
        if not isinstance(expectation, SinglePartArtifactExpectation):
            raise TypeError(
                "single_part_expectations must hold SinglePartArtifactExpectation records "
                f"(got {type(expectation).__name__}).")
        if not isinstance(expectation.piece_mark, str) or not expectation.piece_mark.strip():
            raise ValueError("a single-part expectation requires a non-empty piece_mark.")
        if expectation.section is not None and (
            not isinstance(expectation.section, str) or not expectation.section.strip()
        ):
            raise ValueError("a single-part expectation's section must be a non-empty string.")
        if expectation.length_mm is not None and (
            isinstance(expectation.length_mm, bool)
            or not isinstance(expectation.length_mm, (int, float))
        ):
            raise ValueError("a single-part expectation's length_mm must be a number.")
        if expectation.quantity is not None and (
            isinstance(expectation.quantity, bool)
            or not isinstance(expectation.quantity, int) or expectation.quantity < 1
        ):
            raise ValueError(
                "a single-part expectation's quantity must be a positive whole number.")
        path = Path(expectation.path)
        if path in expectations:
            raise ValueError(f"more than one single-part expectation names {path}.")
        if path not in files:
            raise ValueError(
                f"the single-part expectation names {path}, which the dispatch did not record.")
        if path == files[0]:
            raise ValueError(
                "the first recorded artifact is the PRIMARY connection artifact and cannot "
                "be named by a single-part expectation.")
        expectations[path] = expectation

    primary_base = verify_drawing_artifact(
        _one_file_dispatch(dispatch_result, files[0]),
        assembly=assembly,
        extra_occluder_solids=extra_occluder_solids,
        weld_requirement=weld_requirement,
        bolt_specifications=bolt_specifications,
    )
    records: list[VerifiedArtifact] = [VerifiedArtifact(
        artifact_path=files[0],
        artifact_kind=ARTIFACT_KIND_CONNECTION,
        verification_status=primary_base.verification_status,
        artifact_format=primary_base.artifact_format,
        file_size_bytes=primary_base.file_size_bytes,
        sha256=primary_base.sha256,
        page_count=primary_base.page_count,
        checks=primary_base.checks,
        failures=primary_base.failures,
    )]
    for path in files[1:]:
        expectation = expectations.get(path)
        records.append(_additional_artifact(
            dispatch_result, path,
            artifact_kind=ARTIFACT_KIND_SINGLE_PART if expectation is not None
            else ARTIFACT_KIND_UNKNOWN,
            expectation=expectation,
            current_section_bindings=current_section_bindings,
        ))

    statuses = {record.verification_status for record in records}
    if VERIFICATION_STATUS_FAILED in statuses:
        overall_status = VERIFICATION_STATUS_FAILED
    elif VERIFICATION_STATUS_NOT_VERIFIABLE in statuses:
        overall_status = VERIFICATION_STATUS_NOT_VERIFIABLE
    else:
        overall_status = VERIFICATION_STATUS_VERIFIED

    primary = records[0]
    summary_lines = [
        ARTIFACT_VERIFICATION_SCOPE_STATEMENT,
        f"verification_status = {overall_status}",
        f"dispatch_output_status = {dispatch_result.output_status}",
    ]
    parts = [f"artifact = {primary.artifact_path}"]
    if primary.file_size_bytes is not None:
        parts.append(f"{primary.file_size_bytes} bytes")
    if primary.sha256 is not None:
        parts.append(f"sha256 = {primary.sha256}")
    if primary.page_count is not None:
        parts.append(f"{primary.page_count} page(s)")
    summary_lines.append(", ".join(parts))
    summary_lines.append(
        f"note: the manifest records {len(files)} generated files; verification inspected "
        "every recorded artifact")
    for index, record in enumerate(records[1:], start=2):
        summary_lines.append(
            f"artifact[{index}] = {record.artifact_path}, kind = {record.artifact_kind}, "
            f"{record.verification_status}, sha256 = {record.sha256}, "
            f"{record.page_count} page(s)")
    return ArtifactVerificationResult(
        connection_id=dispatch_result.connection_id,
        dispatch_output_status=dispatch_result.output_status,
        verification_status=overall_status,
        artifact_path=primary.artifact_path,
        artifact_format=primary.artifact_format,
        file_size_bytes=primary.file_size_bytes,
        sha256=primary.sha256,
        page_count=primary.page_count,
        checks=primary.checks,
        failures=primary.failures,
        summary=tuple(summary_lines),
        reference_identity=dispatch_result.reference_identity,
        artifacts=tuple(records),
    )


def verify_drawing_artifact(
    dispatch_result: DrawingDispatchResult,
    *,
    assembly: ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly | None = None,
    single_part_expectations: Sequence[SinglePartArtifactExpectation] = (),
    extra_occluder_solids=(),
    current_section_bindings: Mapping | None = None,
    weld_requirement: object | None = None,
    bolt_specifications: Sequence[object] = (),
) -> ArtifactVerificationResult:
    """Verify EVERY artifact the dispatch recorded; the primary keeps its existing fields.

    A single artifact with no expectations takes the unchanged single-artifact verifier and
    gains only a one-entry `artifacts` tuple. More than one artifact — or any supplied
    single-part expectation — verifies every file independently.

    `extra_occluder_solids` are the SAME additional placed solids a controlled synthetic
    drawing used for the member-face hole visibility assessment. They are never assembly
    members and never affect identity, title-block or outline correspondence.
    """
    if not isinstance(dispatch_result, DrawingDispatchResult):
        raise TypeError(
            f"dispatch_result must be the genuine DrawingDispatchResult (got "
            f"{type(dispatch_result).__name__}); verification inspects what 7AF actually "
            "recorded, never anything else."
        )
    if assembly is not None and not isinstance(
        assembly, (ReviewedTwoMemberConnectionAssembly, ReviewedMultiMemberConnectionAssembly)
    ):
        raise TypeError(
            f"assembly must be a ReviewedTwoMemberConnectionAssembly or a "
            f"ReviewedMultiMemberConnectionAssembly (got {type(assembly).__name__}); "
            "correspondence is verified against the genuine reviewed assembly only."
        )

    if dispatch_result.output_status == OUTPUT_STATUS_GENERATED and (
        dispatch_result.generated_files
        and (len(dispatch_result.generated_files) > 1 or single_part_expectations)
    ):
        return _verify_every_artifact(
            dispatch_result,
            assembly=assembly,
            single_part_expectations=single_part_expectations,
            extra_occluder_solids=extra_occluder_solids,
            current_section_bindings=current_section_bindings,
            weld_requirement=weld_requirement,
            bolt_specifications=bolt_specifications,
        )

    result = _verify_single_artifact(
        dispatch_result, assembly=assembly,
        extra_occluder_solids=extra_occluder_solids,
        weld_requirement=weld_requirement,
        bolt_specifications=bolt_specifications)
    if result.artifact_path is None:
        return result
    record = VerifiedArtifact(
        artifact_path=result.artifact_path,
        artifact_kind=ARTIFACT_KIND_CONNECTION,
        verification_status=result.verification_status,
        artifact_format=result.artifact_format,
        file_size_bytes=result.file_size_bytes,
        sha256=result.sha256,
        page_count=result.page_count,
        checks=result.checks,
        failures=result.failures,
    )
    return dataclasses.replace(result, artifacts=(record,))


def verify_project_drawing_outputs(
    project_dispatch_result: ProjectDrawingDispatchResult,
    assemblies: Mapping[
        str, ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly
    ] | None = None,
    current_section_bindings: Mapping | None = None,
) -> ProjectArtifactVerificationResult:
    """
    Verifies every artifact the genuine 7AF project dispatch recorded,
    one verification per connection outcome, in the project's own
    submission order — blocked and failed connections stay visible as
    NO_ARTIFACT outcomes and are never collapsed, omitted or counted
    as verified. Counts are derived from the outcomes, never
    asserted; the project is never described as verified.

    `assemblies` maps review_package_id to the genuine reviewed
    assembly that connection's artifact was generated from. Connections
    without an entry are verified for integrity only, with
    correspondence reported NOT_VERIFIABLE_FROM_ARTIFACT.
    """
    if not isinstance(project_dispatch_result, ProjectDrawingDispatchResult):
        raise TypeError(
            f"project_dispatch_result must be the genuine ProjectDrawingDispatchResult (got "
            f"{type(project_dispatch_result).__name__})."
        )
    if assemblies is not None and not isinstance(assemblies, Mapping):
        raise TypeError(
            f"assemblies must be a mapping of review_package_id -> "
            f"ReviewedTwoMemberConnectionAssembly or ReviewedMultiMemberConnectionAssembly "
            f"(got {type(assemblies).__name__})."
        )
    assembly_by_id = dict(assemblies) if assemblies is not None else {}

    outcomes = tuple(
        ProjectConnectionArtifactVerificationOutcome(
            review_package_id=outcome.review_package_id,
            submission_index=outcome.submission_index,
            source_identity=outcome.source_identity,
            verification_result=verify_drawing_artifact(
                outcome.dispatch_result,
                assembly=assembly_by_id.get(outcome.review_package_id),
                current_section_bindings=current_section_bindings,
            ),
        )
        for outcome in project_dispatch_result.connection_outputs
    )

    generated_count = len([
        o for o in outcomes
        if o.verification_result.dispatch_output_status == OUTPUT_STATUS_GENERATED
    ])
    verified_count = len([
        o for o in outcomes
        if o.verification_result.verification_status == VERIFICATION_STATUS_VERIFIED
    ])
    failed_count = len([
        o for o in outcomes
        if o.verification_result.verification_status == VERIFICATION_STATUS_FAILED
    ])
    not_verifiable_count = len([
        o for o in outcomes
        if o.verification_result.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE
    ])
    blocked_count = len([
        o for o in outcomes
        if o.verification_result.verification_status == VERIFICATION_STATUS_NO_ARTIFACT
    ])

    lines = [
        f"connections_total = {len(outcomes)}",
        f"generated_count = {generated_count}",
        f"verified_count = {verified_count}",
        f"failed_count = {failed_count}",
        f"not_verifiable_count = {not_verifiable_count}",
        f"blocked_count = {blocked_count}",
        PROJECT_VERIFICATION_SCOPE_STATEMENT,
    ]
    if failed_count:
        lines.append(
            f"the project is NOT fully verified: {failed_count} connection artifact(s) failed "
            "verification"
        )
    for outcome in outcomes:
        result = outcome.verification_result
        artifact = result.artifact_path.name if result.artifact_path is not None else "no artifact"
        lines.append(f"{outcome.review_package_id}: {result.verification_status} — {artifact}")

    return ProjectArtifactVerificationResult(
        project_id=project_dispatch_result.project_id,
        connections_total=len(outcomes),
        generated_count=generated_count,
        verified_count=verified_count,
        failed_count=failed_count,
        not_verifiable_count=not_verifiable_count,
        blocked_count=blocked_count,
        connection_results=outcomes,
        summary=tuple(lines),
    )


# ======================================================================================
# M8B — verify a reviewed component-placement assembly sheet.
# ======================================================================================
def _placement_row_fragments(row: Mapping) -> tuple[str, ...]:
    """Every exact text fragment the sheet must carry for one occurrence."""
    contact = row["contact"]
    if contact is None:
        contact_text = "NONE DECLARED — NO CONTACT CLAIM"
    else:
        contact_text = (
            f"TARGET {contact['target'] or 'NOT STATED'}"
            f"#{contact['target_occurrence'] if contact['target_occurrence'] is not None else '?'}"
            f" SURFACE {contact['surface_reference'] or '—'}"
            f" PLATE FACE {contact['plate_face_reference'] or '—'}"
            f" SIDE {contact['side_label'] or '—'} (A SOURCE SIDE, NEVER A ROTATION)")
    return (
        f"{row['label']} — FRAME {row['frame_id']}",
        f"{row['mark']} / {row['kind']} / {row['occurrence']}",
        f"{row['x_mm']:g} / {row['y_mm']:g} / {row['z_mm']:g}",
        f"{row['rotation_x_deg']:g} / {row['rotation_y_deg']:g} / "
        f"{row['rotation_z_deg']:g}",
        str(row["placement_provenance"]),
        str(row["geometry_provenance"]),
        str(row["decision_id"] or "NOT RECORDED"),
        f"{row['reviewer']} / {row['review_revision']}",
        contact_text,
    )


def _placement_elevation_check(reader, text: str, assembly) -> ArtifactCheck:
    """Re-derive the sheet's HLR outline from the placed solids and require it drawn."""
    from app.cad_engine.reviewed_placement_assembly import ReviewedPlacementAssembly

    if not isinstance(assembly, ReviewedPlacementAssembly):
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the verifier was given no reviewed placement assembly; absence of evidence is "
            "not verified.")
    solids = assembly.solids
    try:
        drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
    except ProjectionError as error:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            f"the assembly outline could not be recomputed from its placed solids: {error}; "
            "the artifact is NOT verified against it.")

    normalized = " ".join(text.split())
    expected_text = (
        "ASSEMBLY ELEVATION — TRUE SOLID OUTLINE",
        *projected_drawing_evidence(drawing),
    )
    missing_text = [value for value in expected_text if value not in normalized]
    if missing_text:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact text does not carry the projected assembly evidence "
            f"({missing_text}); a title alone is not an outline.")

    expected_segments = set()
    for edge in drawing.visible_edges:
        for point_a, point_b in zip(edge.points, edge.points[1:]):
            expected_segments.add(_segment_key_mm(
                drawing.to_page(point_a), drawing.to_page(point_b)))
    if not expected_segments:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the recomputed assembly outline has no visible edge segments to verify.")
    drawn: set[tuple] = set()
    try:
        for page in reader.pages:
            contents = page.get_contents()
            if contents is None:
                continue
            drawn.update(_line_segments_from_content(contents.get_data()))
    except Exception as error:  # noqa: BLE001 — an unreadable stream cannot be verified
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector content could not be read for the assembly outline "
            f"({type(error).__name__}: {error}); no outline is asserted.")
    missing_segments = [segment for segment in expected_segments if segment not in drawn]
    if missing_segments:
        sample = sorted(missing_segments)[:5]
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact's vector linework does not contain the true projected assembly "
            f"outline: {len(missing_segments)} of {len(expected_segments)} expected visible "
            f"edge segment(s) are missing (sample {sample}).")

    rows = placement_sheet_rows(assembly)
    missing_fragments: list[str] = []
    for row in rows:
        for fragment in _placement_row_fragments(row):
            if fragment not in normalized:
                missing_fragments.append(fragment)
        # The occurrence-qualified label is drawn once in the elevation and once in the
        # title block; a single occurrence proves one of the two blocks was omitted.
        if normalized.count(str(row["label"])) < 2:
            missing_fragments.append(
                f"{row['label']} (drawn fewer than twice: elevation and title rows)")
    if missing_fragments:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact text does not carry the reviewed placement evidence for every "
            f"occurrence: {missing_fragments[:8]}"
            + (" ..." if len(missing_fragments) > 8 else "")
            + "; matching text alone would not be accepted either, and every expected "
            "visible edge is separately required.")
    if normalized.count(" — FRAME ") != len(rows):
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact does not carry exactly one title-block placement group per "
            f"expected occurrence ({normalized.count(' — FRAME ')} found, {len(rows)} "
            "required); an extra row is unverified evidence.")
    if "NOT ENGINEERING APPROVAL; NOT FABRICATION-READY" not in normalized:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact does not carry the NOT ENGINEERING APPROVAL / NOT "
            "FABRICATION-READY statement; a placement sheet without it overstates its "
            "authority.")
    if "NO SOURCE COORDINATE OR ORIENTATION EXISTS" not in normalized:
        return _check(
            CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_FAILED,
            "the artifact does not state that no source coordinate or orientation exists; "
            "a placement sheet without that statement implies a source authority it does "
            "not have.")
    return _check(
        CHECK_COMPONENT_PLACEMENT_VERIFIABLE, CHECK_PASSED,
        f"the artifact carries all {len(rows)} reviewed placement row(s), both provenance "
        f"axes, and the HLR projected outline of {len(solids)} placed solid(s) "
        f"({len(drawing.visible_edges)} visible / {len(drawing.hidden_edges)} hidden edges, "
        f"extent {drawing.x_extent_mm:g} × {drawing.y_extent_mm:g} mm). "
        "Artifact-to-record correspondence only; NOT engineering approval or "
        "fabrication readiness.")


def verify_reviewed_placement_drawing(
    dispatch_result: DrawingDispatchResult,
    *,
    assembly,
) -> ArtifactVerificationResult:
    """Verify ONE dispatched reviewed-placement assembly sheet against its records.

    The verification recomputes the expected placement rows and the HLR outline from the
    authorized assembly. It never parses a value out of the PDF to decide what the assembly
    is, and an absent/unreadable artifact is never reported as verified.
    """
    from app.cad_engine.reviewed_placement_assembly import ReviewedPlacementAssembly

    if not isinstance(dispatch_result, DrawingDispatchResult):
        raise TypeError(
            "dispatch_result must be the genuine DrawingDispatchResult (got "
            f"{type(dispatch_result).__name__}).")
    if not isinstance(assembly, ReviewedPlacementAssembly):
        raise TypeError(
            "assembly must be a ReviewedPlacementAssembly (got "
            f"{type(assembly).__name__}); correspondence is verified against the genuine "
            "reviewed assembly only.")
    if dispatch_result.output_status != OUTPUT_STATUS_GENERATED \
            or not dispatch_result.generated_files:
        return _no_artifact_result(
            dispatch_result,
            "the dispatch recorded no generated artifact; there is nothing to verify.")
    # M8E — the artifact must be the PLACEMENT dispatch for THIS assembly, not merely a
    # file that happens to pass the content checks.
    identity_reasons = []
    if dispatch_result.decision != DECISION_REVIEWED_PLACEMENT:
        identity_reasons.append(
            f"decision is {dispatch_result.decision!r}, not "
            f"{DECISION_REVIEWED_PLACEMENT!r}")
    if dispatch_result.connection_id != assembly.assembly_id:
        identity_reasons.append(
            f"connection_id {dispatch_result.connection_id!r} is not the assembly "
            f"{assembly.assembly_id!r}")
    if len(dispatch_result.generated_files) != 1:
        identity_reasons.append(
            f"{len(dispatch_result.generated_files)} files are recorded; exactly one "
            "placement sheet is required")
    expected_sha = getattr(dispatch_result, "artifact_sha256", None)
    if not isinstance(expected_sha, str) or len(expected_sha) != 64:
        identity_reasons.append("the dispatch recorded no usable SHA-256 digest")
    if identity_reasons:
        checks = (_check(CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_FAILED,
                         "the dispatch is not the reviewed-placement artifact for this "
                         f"assembly: {'; '.join(identity_reasons)}."),)
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED,
            Path(dispatch_result.generated_files[0]) if dispatch_result.generated_files
            else None, None, None, None, checks, len(dispatch_result.generated_files))
    path = Path(dispatch_result.generated_files[0])
    expected_filename = f"{assembly.assembly_id}-assembly.pdf"
    if path.name != expected_filename:
        checks = (_check(
            CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_FAILED,
            f"the artifact filename {path.name!r} is not the placement sheet name "
            f"{expected_filename!r}."),)
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, None, None, None,
            checks, 1)
    recorded_count = len(dispatch_result.generated_files)

    checks: list[ArtifactCheck] = []
    if not path.exists():
        checks.append(_check(CHECK_FILE_EXISTS, CHECK_FAILED,
                             f"the recorded artifact {path} does not exist."))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, None, None, None,
            tuple(checks), recorded_count)
    checks.append(_check(CHECK_FILE_EXISTS, CHECK_PASSED, f"artifact {path} exists."))
    if not path.is_file():
        checks.append(_check(CHECK_FILE_REGULAR, CHECK_FAILED,
                             f"the recorded artifact {path} is not a regular file."))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, None, None, None,
            tuple(checks), recorded_count)
    checks.append(_check(CHECK_FILE_REGULAR, CHECK_PASSED,
                         "the artifact is a regular file."))
    file_size = path.stat().st_size
    sha256 = _sha256_of(path)
    expected_sha = getattr(dispatch_result, "artifact_sha256", None)
    if expected_sha is not None and expected_sha != sha256:
        checks.append(_check(
            CHECK_ARTIFACT_HASH, CHECK_FAILED,
            f"the artifact on disk hashes to {sha256}, but the dispatch recorded "
            f"{expected_sha}; the bytes changed after dispatch and are NOT verified."))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), recorded_count)
    checks.append(_check(CHECK_ARTIFACT_HASH, CHECK_PASSED,
                         f"sha256 = {sha256}"
                         + (f" (matches the dispatch-recorded digest)."
                            if expected_sha is not None else ".")))
    if file_size == 0:
        checks.append(_check(CHECK_FILE_NONEMPTY, CHECK_FAILED,
                             "the artifact is empty."))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), recorded_count)
    checks.append(_check(CHECK_FILE_NONEMPTY, CHECK_PASSED,
                         f"{file_size} bytes."))

    try:
        reader = PdfReader(str(path))
        page_count = len(reader.pages)
        text = _extract_pdf_text(reader)
    except Exception as error:  # noqa: BLE001 — an unreadable artifact is a failure
        checks.append(_check(
            CHECK_FORMAT_READABLE, CHECK_FAILED,
            f"the artifact could not be read as a PDF ({type(error).__name__}: {error})."))
        return _artifact_result(
            dispatch_result, VERIFICATION_STATUS_FAILED, path, file_size, sha256, None,
            tuple(checks), recorded_count)
    checks.append(_check(CHECK_FORMAT_READABLE, CHECK_PASSED,
                         "the artifact is a readable PDF."))
    checks.append(_check(
        CHECK_PAGE_COUNT_VALID,
        CHECK_PASSED if page_count == 1 else CHECK_FAILED,
        f"{page_count} page(s); exactly one placement sheet is required."))
    checks.append(_check(
        CHECK_DRAWING_CONTENT_PRESENT,
        CHECK_PASSED if "STEELSPEC" in text else CHECK_FAILED,
        "the sheet masthead is present." if "STEELSPEC" in text
        else "the artifact carries no sheet masthead."))
    checks.append(_placement_elevation_check(reader, text, assembly))

    failures = tuple(check for check in checks if check.status == CHECK_FAILED)
    status = VERIFICATION_STATUS_FAILED if failures else VERIFICATION_STATUS_VERIFIED
    return _artifact_result(
        dispatch_result, status, path, file_size, sha256, page_count,
        tuple(checks), recorded_count)


# ======================================================================================
# THE ASSEMBLY-SCHEDULE ARTIFACT VERIFIER — a SEPARATE, narrower claim than 7AG.
#
# It proves artifact integrity and manifest-to-server-scope correspondence only. It does
# not read the source document bytes, does not recompute their hash, and does not perform
# engineering or dimensional verification. Its status vocabulary is deliberately distinct
# from 7AG's VERIFIED, which means correspondence to a reviewed connection assembly.
# ======================================================================================
SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED = "INTEGRITY_VERIFIED"
SCHEDULE_ARTIFACT_STATUS_FAILED = "FAILED"
SCHEDULE_ARTIFACT_STATUS_NOT_VERIFIABLE = "NOT_VERIFIABLE"
SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED = "SOURCE_AUTHENTICITY_NOT_VERIFIED"
SCHEDULE_ENGINEERING_VERIFICATION_NOT_PERFORMED = "ENGINEERING_VERIFICATION_NOT_PERFORMED"
SCHEDULE_SEVEN_AG_NOT_APPLIED = "7AG_NOT_APPLIED"
SCHEDULE_ARTIFACT_VERIFICATION_STATUSES = (
    SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED,
    SCHEDULE_ARTIFACT_STATUS_FAILED,
    SCHEDULE_ARTIFACT_STATUS_NOT_VERIFIABLE,
)

SCHEDULE_MANIFEST_SERIALIZATION = "SCHEDULE_MANIFEST_SERIALIZATION"
SCHEDULE_MANIFEST_SCHEMA = "SCHEDULE_MANIFEST_SCHEMA"
SCHEDULE_ARTIFACT_RECORDED = "SCHEDULE_ARTIFACT_RECORDED"
SCHEDULE_ARTIFACT_HASH = "SCHEDULE_ARTIFACT_HASH"
SCHEDULE_ARTIFACT_NONEMPTY = "SCHEDULE_ARTIFACT_NONEMPTY"
SCHEDULE_FORMAT_READABLE = "SCHEDULE_FORMAT_READABLE"
SCHEDULE_FORMAT_STRUCTURE_VALID = "SCHEDULE_FORMAT_STRUCTURE_VALID"
SCHEDULE_PAGE_COUNT_VALID = "SCHEDULE_PAGE_COUNT_VALID"
SCHEDULE_ASSEMBLY_MARKER = "SCHEDULE_ASSEMBLY_MARKER"
SCHEDULE_SCOPE_MARKER = "SCHEDULE_SCOPE_MARKER"
SCHEDULE_ROW_MARKERS = "SCHEDULE_ROW_MARKERS"
SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY = "SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY"
SCHEDULE_SOURCE_IDENTITY_AGREEMENT = "SCHEDULE_SOURCE_IDENTITY_AGREEMENT"
SCHEDULE_ARTIFACT_LEDGER = "SCHEDULE_ARTIFACT_LEDGER"
SCHEDULE_CONTENT_BLOCK = "SCHEDULE_CONTENT_BLOCK"
SCHEDULE_CONTENT_ROWS = "SCHEDULE_CONTENT_ROWS"
SCHEDULE_CONTENT_TOTAL = "SCHEDULE_CONTENT_TOTAL"
SCHEDULE_CONTENT_FINGERPRINT = "SCHEDULE_CONTENT_FINGERPRINT"
SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT = "SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT"
SCHEDULE_PROJECT_WIDE_DISCLOSURE = "SCHEDULE_PROJECT_WIDE_DISCLOSURE"
SCHEDULE_CLAIM_BOUNDARY = "SCHEDULE_CLAIM_BOUNDARY"
SCHEDULE_EXPECTED_SCOPE_COMPLETE = "SCHEDULE_EXPECTED_SCOPE_COMPLETE"
SCHEDULE_SOURCE_BYTE_IDENTITY = "SCHEDULE_SOURCE_BYTE_IDENTITY"
SCHEDULE_VERIFICATION_CHECK_CODES = (
    SCHEDULE_MANIFEST_SERIALIZATION,
    SCHEDULE_MANIFEST_SCHEMA,
    SCHEDULE_ARTIFACT_RECORDED,
    SCHEDULE_ARTIFACT_HASH,
    SCHEDULE_ARTIFACT_NONEMPTY,
    SCHEDULE_FORMAT_READABLE,
    SCHEDULE_FORMAT_STRUCTURE_VALID,
    SCHEDULE_PAGE_COUNT_VALID,
    SCHEDULE_ASSEMBLY_MARKER,
    SCHEDULE_SCOPE_MARKER,
    SCHEDULE_ROW_MARKERS,
    SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY,
    SCHEDULE_SOURCE_IDENTITY_AGREEMENT,
    SCHEDULE_ARTIFACT_LEDGER,
    SCHEDULE_CONTENT_BLOCK,
    SCHEDULE_CONTENT_ROWS,
    SCHEDULE_CONTENT_TOTAL,
    SCHEDULE_CONTENT_FINGERPRINT,
    SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT,
    SCHEDULE_PROJECT_WIDE_DISCLOSURE,
    SCHEDULE_CLAIM_BOUNDARY,
    SCHEDULE_EXPECTED_SCOPE_COMPLETE,
    SCHEDULE_SOURCE_BYTE_IDENTITY,
)

_SCHEDULE_SHA256 = re.compile(r"[0-9a-f]{64}")
_SCHEDULE_UNQUALIFIED_COMPLETE = re.compile(r"SCHEDULE STATE COMPLETE(?! \(SCOPE-LOCAL ONLY\))")


@dataclass(frozen=True)
class ScheduleArtifactVerificationResult:
    verification_status: str
    artifact_filename: str | None
    artifact_sha256: str | None
    manifest_sha256: str | None
    artifact_size_bytes: int | None
    page_count: int | None
    checks: tuple[ArtifactCheck, ...]
    failures: tuple[ArtifactCheck, ...]
    source_authenticity: str
    engineering_verification: str
    seven_ag_status: str
    summary: tuple[str, ...]
    artifact_integrity: str = CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
    content_consistency: str = CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
    source_evidence_consistency: str = CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
    fabrication_ready: bool = False
    project_wide_acceptance: bool = False
    engineering_approval: str = "NOT_GRANTED"
    artifact_origin: str = "NOT_VERIFIED"
    expected_scope_provenance: str = "NOT_VERIFIED_BY_VERIFIER"
    source_byte_identity: str = CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
    source_byte_identity_status: str | None = None
    source_byte_identity_provenance: str = "NOT_VERIFIED"


def _normalised_schedule_text(text: str) -> str:
    return " ".join((text or "").split())


def verify_assembly_schedule_artifact(
    *,
    schedule_pdf_bytes: bytes,
    manifest: Mapping[str, Any],
    manifest_bytes: bytes,
    schedule_pdf_filename: str | None = None,
    expected_assembly_reference: str | None = None,
    expected_scope: Mapping[str, Any] | None = None,
    expected_pages: Sequence[Mapping[str, Any]] | None = None,
    source_document_bytes: bytes | None = None,
    delivered_artifact_bytes: Mapping[str, bytes] | None = None,
) -> ScheduleArtifactVerificationResult:
    """Verify a delivered schedule sheet against its manifest and declared source scope.

    The manifest is NOT trusted as its own proof: every check re-derives what it can from
    the delivered bytes, and the scoped checks require `expected_scope`, which the caller
    must obtain from the SERVER-RESOLVED scope. With no expected scope a scoped artifact
    is NOT_VERIFIABLE, never INTEGRITY_VERIFIED.
    """
    if not isinstance(schedule_pdf_bytes, bytes):
        raise TypeError("schedule_pdf_bytes must be bytes.")
    if not isinstance(manifest_bytes, bytes):
        raise TypeError("manifest_bytes must be bytes.")
    if not isinstance(manifest, Mapping):
        raise TypeError("manifest must be a mapping.")
    if expected_scope is not None and not isinstance(expected_scope, Mapping):
        raise TypeError("expected_scope must be a mapping or None.")
    if expected_pages is not None and (
            isinstance(expected_pages, (str, bytes))
            or not isinstance(expected_pages, Sequence)):
        raise TypeError("expected_pages must be a sequence of page mappings or None.")
    if source_document_bytes is not None and not isinstance(source_document_bytes, bytes):
        raise TypeError("source_document_bytes must be bytes or None.")
    if delivered_artifact_bytes is not None and not isinstance(
            delivered_artifact_bytes, Mapping):
        raise TypeError("delivered_artifact_bytes must be a mapping or None.")

    checks: list[ArtifactCheck] = []

    def add(code: str, status: str, detail: str) -> None:
        checks.append(ArtifactCheck(code=code, status=status, detail=detail))

    # 1. The manifest bytes are the canonical serialization of the manifest object.
    canonical = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if manifest_bytes == canonical:
        add(SCHEDULE_MANIFEST_SERIALIZATION, CHECK_PASSED,
            "the delivered manifest bytes are the canonical serialization.")
    else:
        add(SCHEDULE_MANIFEST_SERIALIZATION, CHECK_FAILED,
            "the delivered manifest bytes are not the canonical serialization of the "
            "manifest object.")

    # 2. Schema and status. READY is never a schedule status.
    scoped = manifest.get("schedule_scope") is not None
    schema = manifest.get("schema")
    expected_schema = (
        "steelspec-production-shop-drawing-package-4" if scoped
        else "steelspec-production-shop-drawing-package-1")
    status = manifest.get("status")
    if schema == expected_schema and status in ("PILOT", "INCOMPLETE"):
        add(SCHEDULE_MANIFEST_SCHEMA, CHECK_PASSED,
            f"schema {schema!r} and status {status!r} are a schedule package's.")
    else:
        add(SCHEDULE_MANIFEST_SCHEMA, CHECK_FAILED,
            f"schema {schema!r} (expected {expected_schema!r}) or status {status!r} is "
            "not a schedule package's; READY is never a schedule status.")

    # 3. Exactly one schedule artifact, named and hashed in the manifest.
    artifacts = [entry for entry in manifest.get("artifacts") or ()
                 if isinstance(entry, Mapping)
                 and entry.get("artifact_kind") == "ASSEMBLY_SCHEDULE"]
    assembly = manifest.get("assembly") or {}
    assembly_reference = (
        expected_assembly_reference
        or (assembly.get("assembly_reference") if isinstance(assembly, Mapping) else None)
    )
    fallback_name = (
        f"{assembly_reference}-schedule.pdf" if assembly_reference else None)
    artifact_entry = artifacts[0] if len(artifacts) == 1 else None
    recorded_name = artifact_entry.get("filename") if artifact_entry else None
    recorded_sha = artifact_entry.get("sha256") if artifact_entry else None
    expected_name = schedule_pdf_filename or fallback_name
    if (artifact_entry is not None
            and isinstance(recorded_sha, str)
            and bool(_SCHEDULE_SHA256.fullmatch(recorded_sha))
            and (expected_name is None or recorded_name == expected_name)):
        add(SCHEDULE_ARTIFACT_RECORDED, CHECK_PASSED,
            f"one ASSEMBLY_SCHEDULE artifact {recorded_name!r} is recorded with a "
            "lowercase SHA-256.")
    else:
        add(SCHEDULE_ARTIFACT_RECORDED, CHECK_FAILED,
            "the manifest must record exactly ONE ASSEMBLY_SCHEDULE artifact with its "
            "filename and a lowercase 64-character SHA-256.")

    # 4. Artifact bytes against the recorded hash.
    actual_sha = hashlib.sha256(schedule_pdf_bytes).hexdigest()
    if artifact_entry is not None and actual_sha == recorded_sha:
        add(SCHEDULE_ARTIFACT_HASH, CHECK_PASSED,
            f"delivered bytes hash to the recorded SHA-256 {actual_sha}.")
    else:
        add(SCHEDULE_ARTIFACT_HASH, CHECK_FAILED,
            f"delivered bytes hash to {actual_sha}, not the manifest's recorded hash.")

    if schedule_pdf_bytes:
        add(SCHEDULE_ARTIFACT_NONEMPTY, CHECK_PASSED,
            f"the artifact is {len(schedule_pdf_bytes)} bytes.")
    else:
        add(SCHEDULE_ARTIFACT_NONEMPTY, CHECK_FAILED, "the artifact is empty.")

    # 5-8. PDF readability, structure, page count.
    page_texts: list[str] = []
    raw_page_texts: list[str] = []
    reader = None
    if schedule_pdf_bytes:
        try:
            reader = PdfReader(io.BytesIO(schedule_pdf_bytes))
            raw_page_texts = [page.extract_text() or "" for page in reader.pages]
            page_texts = [
                _normalised_schedule_text(text) for text in raw_page_texts
            ]
            add(SCHEDULE_FORMAT_READABLE, CHECK_PASSED,
                f"the artifact is a readable PDF with {len(reader.pages)} page(s).")
        except Exception as error:  # noqa: BLE001 — an unreadable PDF is a failed check
            add(SCHEDULE_FORMAT_READABLE, CHECK_FAILED,
                f"the artifact is not a readable PDF: {type(error).__name__}.")
    else:
        add(SCHEDULE_FORMAT_READABLE, CHECK_FAILED,
            "an empty artifact cannot be a readable PDF.")

    header_ok = schedule_pdf_bytes.startswith(b"%PDF-")
    trailer_ok = b"%%EOF" in schedule_pdf_bytes[-2048:]
    if header_ok and trailer_ok:
        add(SCHEDULE_FORMAT_STRUCTURE_VALID, CHECK_PASSED,
            "the artifact carries a %PDF- header and a %%EOF trailer.")
    else:
        add(SCHEDULE_FORMAT_STRUCTURE_VALID, CHECK_FAILED,
            "the artifact is missing its %PDF- header or %%EOF trailer.")

    if page_texts:
        add(SCHEDULE_PAGE_COUNT_VALID, CHECK_PASSED,
            f"the artifact has {len(page_texts)} page(s).")
    else:
        add(SCHEDULE_PAGE_COUNT_VALID, CHECK_FAILED,
            "the artifact exposes no page text.")

    # 9. Assembly and pilot markers on EVERY page.
    marker = (
        f"{assembly_reference} — ASSEMBLY SCHEDULE — PILOT REVIEW"
        if assembly_reference else None)
    if marker and page_texts and all(
            marker in text and "NOT A FABRICATION-READY DRAWING" in text
            for text in page_texts):
        add(SCHEDULE_ASSEMBLY_MARKER, CHECK_PASSED,
            f"every page carries the {assembly_reference!r} pilot schedule masthead.")
    else:
        add(SCHEDULE_ASSEMBLY_MARKER, CHECK_FAILED,
            "a page is missing the assembly/pilot schedule masthead.")

    # 10. Scope markers. A scoped sheet must never print an unqualified COMPLETE.
    scope_block = manifest.get("schedule_scope")
    if scoped and isinstance(scope_block, Mapping):
        project_wide = scope_block.get("project_wide") or {}
        project_state = project_wide.get("schedule_state")
        required = (
            "SOURCE SCOPE",
            "(SCOPE-LOCAL ONLY)",
            f"PROJECT-WIDE EVIDENCE: {project_state}",
            "PROJECT-WIDE ACCEPTANCE: NOT GRANTED",
        )
        pages_ok = bool(page_texts) and all(
            all(fragment in text for fragment in required) for text in page_texts)
        combined = " ".join(page_texts)
        block_ok = (
            "COMPLETE ONLY WITHIN THIS DECLARED SOURCE SCOPE" in combined
            and not _SCHEDULE_UNQUALIFIED_COMPLETE.search(combined)
        )
        if pages_ok and block_ok:
            add(SCHEDULE_SCOPE_MARKER, CHECK_PASSED,
                "every page carries the declared scope identity and the project-wide "
                "state; no unqualified COMPLETE is printed.")
        else:
            add(SCHEDULE_SCOPE_MARKER, CHECK_FAILED,
                "the scoped sheet is missing its scope/project-wide lines or prints an "
                "unqualified COMPLETE.")
    elif scoped:
        add(SCHEDULE_SCOPE_MARKER, CHECK_FAILED,
            "the manifest declares a scope block that is not a mapping.")
    else:
        combined = " ".join(page_texts)
        leaked = (
            "(SCOPE-LOCAL ONLY)" in combined
            or "SOURCE SCOPE — DECLARED" in combined
            or "PROJECT-WIDE ACCEPTANCE" in combined
        )
        if leaked:
            add(SCHEDULE_SCOPE_MARKER, CHECK_FAILED,
                "an unscoped schedule prints source-scope markers.")
        else:
            add(SCHEDULE_SCOPE_MARKER, CHECK_PASSED,
                "the unscoped schedule prints no source-scope markers.")

    # 11. Every scheduled row is printed; the scoped row set is the schedule's own.
    row_marks = [
        row.get("mark") for row in manifest.get("schedule_rows") or ()
        if isinstance(row, Mapping) and isinstance(row.get("mark"), str)
    ]
    combined_text = " ".join(page_texts)
    rows_ok = bool(row_marks) and all(mark in combined_text for mark in row_marks)
    scoped_rows_ok = True
    if scoped and isinstance(scope_block, Mapping):
        scoped_rows_ok = list(scope_block.get("scoped_rows") or ()) == row_marks
        quantities = [
            row.get("quantity") for row in manifest.get("schedule_rows") or ()
            if isinstance(row, Mapping)
        ]
        scoped_rows_ok = scoped_rows_ok and all(
            isinstance(quantity, int) and not isinstance(quantity, bool)
            for quantity in quantities)
        scoped_rows_ok = scoped_rows_ok and (
            scope_block.get("scoped_total_occurrences") == sum(quantities))
    if rows_ok and scoped_rows_ok:
        add(SCHEDULE_ROW_MARKERS, CHECK_PASSED,
            "every scheduled row mark is printed and the scoped row set matches the "
            "manifest.")
    else:
        add(SCHEDULE_ROW_MARKERS, CHECK_FAILED,
            "a scheduled row mark is missing, or the scoped row set/total disagrees with "
            "the manifest.")

    # 12. Manifest consistency: no release/verification claim, and paired states present.
    consistency_failures: list[str] = []
    if status == "READY":
        consistency_failures.append("status is READY")
    if scoped and isinstance(scope_block, Mapping):
        flags = scope_block.get("status_flags") or {}
        project_wide = scope_block.get("project_wide") or {}
        if manifest.get("project_wide_acceptance") is not False:
            consistency_failures.append("project_wide_acceptance is not false")
        if flags.get("project_wide_acceptance") is not False:
            consistency_failures.append("scope status_flags project_wide_acceptance")
        if flags.get("release_qualified") is not False:
            consistency_failures.append("scope status_flags release_qualified")
        if flags.get("seven_ag_verified") is not False:
            consistency_failures.append("scope status_flags seven_ag_verified")
        if flags.get("engineering_verification_performed") is not False:
            consistency_failures.append("scope status_flags engineering verification")
        if flags.get("fabrication_ready") is not False:
            consistency_failures.append("scope status_flags fabrication_ready")
        if not isinstance(project_wide.get("schedule_state"), str):
            consistency_failures.append("project-wide schedule state is missing")
        if (scope_block.get("scoped_schedule_state") == "COMPLETE"
                and project_wide.get("schedule_state") != "COMPLETE"):
            blocked_codes = {
                item.get("code") for item in manifest.get("blocked_items") or ()
                if isinstance(item, Mapping)
            }
            if "PROJECT_WIDE_SCHEDULE_CONFLICTED" not in blocked_codes:
                consistency_failures.append(
                    "scoped COMPLETE without the project-wide conflict blocker")
        if (assembly.get("schedule_state")
                != scope_block.get("scoped_schedule_state")):
            consistency_failures.append(
                "assembly.schedule_state disagrees with the scoped state")
    if consistency_failures:
        add(SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY, CHECK_FAILED,
            "; ".join(consistency_failures))
    else:
        add(SCHEDULE_MANIFEST_ARTIFACT_CONSISTENCY, CHECK_PASSED,
            "the manifest carries no release claim and its paired states are consistent.")

    # 13. Source identity agreement against the SERVER-RESOLVED expected scope.
    if not scoped:
        add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT, CHECK_PASSED,
            "an unscoped schedule declares no source identity to verify.")
    elif not isinstance(scope_block, Mapping):
        add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT, CHECK_FAILED,
            "the scoped manifest has no source block.")
    else:
        source = scope_block.get("source") or {}
        identity_failures: list[str] = []
        for field in (
                "document_id", "content_sha256", "drawing_number", "revision",
                "page_number"):
            if source.get(field) in (None, ""):
                identity_failures.append(f"missing {field}")
        if not (isinstance(source.get("content_sha256"), str)
                and _SCHEDULE_SHA256.fullmatch(source.get("content_sha256"))):
            identity_failures.append("content_sha256 is not lowercase 64-hex")
        if expected_scope is None:
            if identity_failures:
                add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT, CHECK_FAILED,
                    "; ".join(identity_failures))
            else:
                add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT,
                    CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
                    "no server-resolved expected scope was supplied; the manifest's source "
                    "identity cannot be checked against the server records.")
        else:
            for field in (
                    "document_id", "content_sha256", "drawing_number", "revision",
                    "page_number"):
                if expected_scope.get(field) != source.get(field):
                    identity_failures.append(
                        f"{field} disagrees with the server-resolved scope")
            if identity_failures:
                add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT, CHECK_FAILED,
                    "; ".join(identity_failures))
            else:
                add(SCHEDULE_SOURCE_IDENTITY_AGREEMENT, CHECK_PASSED,
                    "the manifest source identity equals the server-resolved scope.")

    # 14. Any other delivered artifact follows its recorded hash when bytes are supplied.
    other_entries = [
        entry for entry in manifest.get("artifacts") or ()
        if isinstance(entry, Mapping)
        and entry.get("artifact_kind") != "ASSEMBLY_SCHEDULE"
    ]
    if not other_entries:
        add(SCHEDULE_ARTIFACT_LEDGER, CHECK_PASSED,
            "the package carries no other artifacts.")
    elif delivered_artifact_bytes is None:
        add(SCHEDULE_ARTIFACT_LEDGER, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "other artifacts are recorded but their delivered bytes were not supplied.")
    else:
        ledger_failures = []
        for entry in other_entries:
            name = entry.get("filename")
            delivered = delivered_artifact_bytes.get(name)
            if not isinstance(delivered, bytes):
                ledger_failures.append(f"{name}: no delivered bytes")
            elif hashlib.sha256(delivered).hexdigest() != entry.get("sha256"):
                ledger_failures.append(f"{name}: hash mismatch")
        if ledger_failures:
            add(SCHEDULE_ARTIFACT_LEDGER, CHECK_FAILED,
                "; ".join(ledger_failures))
        else:
            add(SCHEDULE_ARTIFACT_LEDGER, CHECK_PASSED,
                "every delivered artifact matches its recorded SHA-256.")

    # ==================================================================================
    # CONTENT-EVIDENCE CHECKS — the PDF, manifest and expected server scope agree.
    # ==================================================================================
    evidence = manifest.get("schedule_evidence")
    scope_source = (
        (scope_block.get("source") or {})
        if isinstance(scope_block, Mapping) else {}
    )
    parsed_block = None
    if scoped:
        try:
            parsed_block = parse_schedule_content_block(raw_page_texts)
            add(SCHEDULE_CONTENT_BLOCK, CHECK_PASSED,
                "the canonical schedule-content block is present and well formed.")
        except ScheduleContentBlockError as error:
            add(SCHEDULE_CONTENT_BLOCK, CHECK_FAILED,
                f"{error.code}: {error.detail}")
    else:
        leaked = any("SCHEDULE-CONTENT v1" in text for text in raw_page_texts)
        add(SCHEDULE_CONTENT_BLOCK, CHECK_FAILED if leaked else CHECK_PASSED,
            "an unscoped sheet carries a canonical content block."
            if leaked else "the unscoped sheet carries no canonical block.")

    required_scope_fields = (
        "document_id", "content_sha256", "drawing_id", "drawing_set_id",
        "drawing_number", "revision", "page_number", "page_numbers",
        "evidence_fingerprint", "project_wide",
    )
    if expected_scope is not None and not scoped:
        add(SCHEDULE_EXPECTED_SCOPE_COMPLETE, CHECK_FAILED,
            "a source-scoped expected scope was supplied but the artifact is an "
            "unscoped package; a scoped artifact is never downgraded.")
    elif scoped and expected_scope is None:
        add(SCHEDULE_EXPECTED_SCOPE_COMPLETE,
            CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "no server-resolved expected scope was supplied; a scoped artifact is never "
            "reported INTEGRITY_VERIFIED without one.")
    elif scoped:
        missing = [field for field in required_scope_fields
                   if field not in expected_scope]
        if missing:
            add(SCHEDULE_EXPECTED_SCOPE_COMPLETE,
                CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
                f"the expected scope is incomplete: {missing}.")
        else:
            add(SCHEDULE_EXPECTED_SCOPE_COMPLETE, CHECK_PASSED,
                "the expected scope carries the full identity, evidence fingerprint "
                "and project-wide disclosure.")
    else:
        add(SCHEDULE_EXPECTED_SCOPE_COMPLETE, CHECK_PASSED,
            "an unscoped artifact declares no source scope to verify.")

    expected_rows: list[dict[str, str]] = []
    if isinstance(evidence, Mapping):
        expected_rows = [
            {
                "mark": schedule_cell(row.get("mark")),
                "section": schedule_cell(row.get("section")),
                "approved_section": schedule_cell(row.get("approved_section")),
                "length_mm": schedule_cell(row.get("length_mm")),
                "quantity": schedule_cell(row.get("quantity")),
            }
            for row in evidence.get("rows") or () if isinstance(row, Mapping)
        ]

    def _comparable(row: Mapping[str, Any]) -> dict[str, str]:
        return {
            "mark": schedule_cell(row.get("mark")),
            "section": schedule_cell(row.get("section")),
            "approved_section": schedule_cell(row.get("approved_section")),
            "length_mm": schedule_cell(row.get("length_mm")),
            "quantity": schedule_cell(row.get("quantity")),
        }

    manifest_rows = [
        _comparable(row) for row in manifest.get("schedule_rows") or ()
        if isinstance(row, Mapping)
    ]
    pdf_rows = (
        [_comparable(row) for row in parsed_block["rows"]]
        if parsed_block is not None else None
    )
    evidence_rows = (
        [_comparable(row) for row in evidence.get("rows") or ()]
        if isinstance(evidence, Mapping) else None
    )

    raw_rows_ok = True
    raw_state_ok = True
    if not scoped:
        add(SCHEDULE_CONTENT_ROWS, CHECK_PASSED,
            "an unscoped artifact has no scoped content rows to verify.")
    elif evidence_rows is None or expected_scope is None or expected_pages is None:
        add(SCHEDULE_CONTENT_ROWS, CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "the scoped rows cannot be checked without the server evidence payload and "
            "the raw expected pages.")
    else:
        try:
            recomposed = assembly_schedule(
                assembly_reference, expected_pages)
            raw_rows_ok = [
                _comparable({
                    "mark": row.mark, "section": row.section,
                    "approved_section": row.approved_section,
                    "length_mm": row.length_mm, "quantity": row.quantity,
                })
                for row in recomposed.rows
            ] == expected_rows
            raw_state_ok = (
                recomposed.state == evidence.get("scoped_schedule_state"))
        except Exception as error:  # noqa: BLE001 — a failed recomposition is a failure
            raw_rows_ok = False
            raw_state_ok = False
        if (pdf_rows == evidence_rows == manifest_rows == expected_rows
                and raw_rows_ok and raw_state_ok):
            add(SCHEDULE_CONTENT_ROWS, CHECK_PASSED,
                "the PDF block, manifest evidence, full manifest rows and the rows "
                "recomposed from the server's raw pages agree in order and value.")
        else:
            add(SCHEDULE_CONTENT_ROWS, CHECK_FAILED,
                "the PDF rows, manifest evidence, full manifest rows or the rows "
                "recomposed from the server's raw pages disagree.")

    expected_total = None
    if isinstance(evidence, Mapping):
        quantities = [
            int(row["quantity"]) for row in evidence.get("rows") or ()
            if isinstance(row, Mapping)
            and isinstance(row.get("quantity"), str)
            and row["quantity"].isdigit()
        ]
        expected_total = sum(quantities)
    total_ok = (
        isinstance(expected_total, int)
        and isinstance(evidence, Mapping)
        and evidence.get("total_occurrences") == expected_total
        and isinstance(parsed_block, dict)
        and parsed_block["total"].get("total_occurrences") == expected_total
        and isinstance(scope_block, Mapping)
        and scope_block.get("scoped_total_occurrences") == expected_total
        and sum(
            int(row["quantity"]) for row in manifest_rows
            if row["quantity"].isdigit()) == expected_total
    )
    if not scoped:
        add(SCHEDULE_CONTENT_TOTAL, CHECK_PASSED,
            "an unscoped artifact has no scoped occurrence total to verify.")
    elif total_ok:
        add(SCHEDULE_CONTENT_TOTAL, CHECK_PASSED,
            f"the scoped occurrence total is {expected_total} in every representation.")
    else:
        add(SCHEDULE_CONTENT_TOTAL, CHECK_FAILED,
            "the scoped occurrence total disagrees between the PDF block, manifest "
            "evidence, full manifest rows and the scope block.")

    content_fp_ok = (
        isinstance(evidence, Mapping)
        and isinstance(parsed_block, dict)
        and content_fingerprint(evidence) == evidence.get("fingerprint")
        == parsed_block.get("fingerprint")
    )
    if not scoped:
        add(SCHEDULE_CONTENT_FINGERPRINT, CHECK_PASSED,
            "an unscoped artifact carries no content-evidence fingerprint.")
    elif isinstance(evidence, Mapping) and content_fp_ok:
        add(SCHEDULE_CONTENT_FINGERPRINT, CHECK_PASSED,
            "the manifest content fingerprint recomputes and equals the PDF block.")
    else:
        add(SCHEDULE_CONTENT_FINGERPRINT, CHECK_FAILED,
            "the manifest content fingerprint does not recompute to the PDF block.")

    if not scoped:
        add(SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT, CHECK_PASSED,
            "an unscoped artifact carries no source-scope evidence fingerprint.")
    elif expected_scope is None or expected_pages is None:
        add(SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT,
            CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
            "the source-scope evidence fingerprint cannot be recomputed without the "
            "server-resolved identity and raw pages.")
    else:
        expected_document = {
            "document_id": expected_scope.get("document_id"),
            "drawing_id": expected_scope.get("drawing_id"),
            "drawing_set_id": expected_scope.get("drawing_set_id"),
            "content_sha256": expected_scope.get("content_sha256"),
            "page_count": expected_scope.get("page_count"),
            "document_revision_label": expected_scope.get(
                "document_revision_label"),
        }
        project_id = (
            expected_scope.get("project_id")
            or (assembly.get("project_id") if isinstance(assembly, Mapping) else None)
        )
        recomputed_scope_fp = scope_evidence_fingerprint(
            project_id=project_id,
            document=expected_document,
            pages=expected_pages,
            selected_drawing_id=expected_scope.get("selected_drawing_id"),
        )
        evidence_scope_fp = (
            (evidence.get("source") or {}).get("evidence_fingerprint")
            if isinstance(evidence, Mapping) else None)
        expected_fp = expected_scope.get("evidence_fingerprint")
        if (recomputed_scope_fp == expected_fp == scope_source.get(
                "evidence_fingerprint") == evidence_scope_fp):
            add(SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT, CHECK_PASSED,
                "the source-scope evidence fingerprint recomputes from the server's raw "
                "pages and agrees with the manifest and the scope block.")
        else:
            add(SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT, CHECK_FAILED,
                "the source-scope evidence fingerprint does not agree with the "
                "server-resolved scope and the raw pages.")

    pw_ok = False
    if not scoped:
        add(SCHEDULE_PROJECT_WIDE_DISCLOSURE, CHECK_PASSED,
            "an unscoped artifact makes no scoped project-wide disclosure.")
    elif isinstance(evidence, Mapping) and isinstance(scope_block, Mapping):
        pw = evidence.get("project_wide")
        scope_pw = scope_block.get("project_wide")
        expected_pw = (
            expected_scope.get("project_wide")
            if isinstance(expected_scope, Mapping) else None)

        def _same_projection(left, right) -> bool:
            if not isinstance(left, Mapping) or not isinstance(right, Mapping):
                return False
            keys = (
                "schedule_state", "row_count", "row_marks", "spelling_variants",
                "conflicts",
            )
            return all(left.get(key) == right.get(key) for key in keys)

        pw_ok = (
            _same_projection(pw, scope_pw)
            and (expected_pw is None or _same_projection(pw, expected_pw)))
        variants = (pw or {}).get("spelling_variants") or []
        variant_line = (
            "PROJECT-WIDE SPELLING COLLISIONS: "
            + ", ".join("/".join(group) for group in variants))
        conflict_lines = []
        for conflict in (pw or {}).get("conflicts") or ():
            details = (conflict.get("unresolved_conflicts")
                       or conflict.get("conflicts") or ("UNRESOLVED",))
            statements = (
                "; ".join(conflict.get("statements") or ()) or "NO STATEMENTS")
            conflict_lines.append(
                f"{conflict.get('mark')}: {statements} — "
                f"{'; '.join(details)} NOT SETTLED")
        conflict_line = "PROJECT-WIDE CONFLICTS: " + "; ".join(conflict_lines)
        project_state = (pw or {}).get("schedule_state")
        pages_ok = bool(page_texts) and all(
            "PROJECT-WIDE EVIDENCE: " + str(project_state) in text
            and "(SCOPE-LOCAL ONLY)" in text
            and "PROJECT-WIDE ACCEPTANCE: NOT GRANTED" in text
            for text in page_texts)
        pl038 = next(
            (item for item in (pw or {}).get("conflicts") or ()
             if item.get("mark") == "PL038"), None)
        pl038_ok = (
            pl038 is not None and pl038.get("quantity") == 2
            and len(pl038.get("statements") or ()) == 3)
        if (pw_ok and pages_ok and variant_line in combined_text
                and conflict_line in combined_text and pl038_ok):
            add(SCHEDULE_PROJECT_WIDE_DISCLOSURE, CHECK_PASSED,
                "the project-wide state, spelling collisions and PL038 conflict are "
                "disclosed identically in the manifest and the PDF.")
        else:
            add(SCHEDULE_PROJECT_WIDE_DISCLOSURE, CHECK_FAILED,
                "the project-wide state, collisions or PL038 conflict is missing or "
                "disagrees between the manifest and the PDF.")
    else:
        add(SCHEDULE_PROJECT_WIDE_DISCLOSURE, CHECK_FAILED,
            "the scoped artifact carries no project-wide disclosure.")

    if scoped:
        forbidden_claims = (
            "PACKAGE STATUS READY", "7AG VERIFIED", "ENGINEERING APPROVED",
            "FABRICATION READY", "SOURCE BYTES AUTHENTICATED",
        )
        leaked_claims = [claim for claim in forbidden_claims
                         if claim in combined_text]
        disclaimers_ok = bool(page_texts) and all(
            "PILOT REVIEW — NOT FOR CONSTRUCTION" in text
            and "NOT A FABRICATION-READY DRAWING" in text
            for text in page_texts)
        if leaked_claims or not disclaimers_ok:
            add(SCHEDULE_CLAIM_BOUNDARY, CHECK_FAILED,
                f"a forbidden readiness/approval claim is printed {leaked_claims} or a "
                "pilot disclaimer is missing from a page.")
        else:
            add(SCHEDULE_CLAIM_BOUNDARY, CHECK_PASSED,
                "the sheet prints the pilot disclaimers and no readiness, verification "
                "or approval claim.")
    else:
        add(SCHEDULE_CLAIM_BOUNDARY, CHECK_PASSED,
            "an unscoped artifact keeps its existing claim boundary.")

    # ==================================================================================
    # SOURCE-BYTE IDENTITY — the manifest's claim boundary against supplied source bytes.
    # ==================================================================================
    byte_block = manifest.get("source_byte_identity")
    byte_status = byte_block.get("status") if isinstance(byte_block, Mapping) else None
    if not scoped:
        if byte_block is not None:
            add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                "an unscoped package declares a source-byte identity block.")
        else:
            add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_PASSED,
                "an unscoped package makes no source-byte identity claim.")
    elif byte_block is None:
        add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
            "the scoped package carries no source-byte identity block.")
    else:
        block_ok, block_errors = validate_source_byte_identity_block(
            byte_block, expected_scope=expected_scope)
        if byte_status in (SOURCE_BYTE_MISMATCH, SOURCE_BYTE_MALFORMED):
            add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                "a delivered manifest carries a refused source-byte outcome.")
        elif byte_status == SOURCE_BYTE_UNAVAILABLE:
            if source_document_bytes is not None:
                add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                    "the builder supplied source bytes but the manifest claims the "
                    "source was unavailable.")
            elif block_ok:
                add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_PASSED,
                    "the manifest makes a well-formed, explicit non-match; no source-byte "
                    "identity is claimed.")
            else:
                add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                    "; ".join(block_errors))
        elif byte_status == SOURCE_BYTE_MATCH:
            if not block_ok:
                add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                    "; ".join(block_errors))
            elif source_document_bytes is None:
                add(SCHEDULE_SOURCE_BYTE_IDENTITY,
                    CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
                    "the manifest claims a source-byte match but the verifier was not "
                    "supplied the source bytes.")
            else:
                actual = hashlib.sha256(source_document_bytes).hexdigest()
                actual_pages = None
                try:
                    actual_pages = len(PdfReader(io.BytesIO(source_document_bytes)).pages)
                except Exception:  # noqa: BLE001 — an unreadable source fails the claim
                    actual_pages = None
                computed = (byte_block.get("computed") or {})
                recorded_block = (byte_block.get("recorded") or {})
                if (actual == computed.get("content_sha256")
                        == recorded_block.get("content_sha256")
                        and actual_pages == computed.get("page_count")):
                    add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_PASSED,
                        "the supplied source bytes hash to the manifest's recorded and "
                        "computed document hash, and their PDF page count agrees.")
                else:
                    add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                        "the supplied source bytes do not match the manifest's computed "
                        "identity or page count.")
        else:
            add(SCHEDULE_SOURCE_BYTE_IDENTITY, CHECK_FAILED,
                f"the source-byte status {byte_status!r} is not a closed value.")

    def _dimension(codes) -> str:
        statuses = {check.status for check in checks if check.code in codes}
        if CHECK_FAILED in statuses:
            return CHECK_FAILED
        if CHECK_NOT_VERIFIABLE_FROM_ARTIFACT in statuses:
            return CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
        return CHECK_PASSED

    artifact_integrity = _dimension({
        SCHEDULE_MANIFEST_SERIALIZATION, SCHEDULE_ARTIFACT_HASH,
        SCHEDULE_ARTIFACT_NONEMPTY, SCHEDULE_FORMAT_READABLE,
        SCHEDULE_FORMAT_STRUCTURE_VALID, SCHEDULE_PAGE_COUNT_VALID,
    })
    content_consistency = _dimension({
        SCHEDULE_CONTENT_BLOCK, SCHEDULE_CONTENT_ROWS, SCHEDULE_CONTENT_TOTAL,
        SCHEDULE_CONTENT_FINGERPRINT, SCHEDULE_PROJECT_WIDE_DISCLOSURE,
        SCHEDULE_CLAIM_BOUNDARY, SCHEDULE_ASSEMBLY_MARKER,
        SCHEDULE_SCOPE_MARKER,
    })
    source_evidence_consistency = _dimension({
        SCHEDULE_SCOPE_EVIDENCE_FINGERPRINT, SCHEDULE_SOURCE_IDENTITY_AGREEMENT,
        SCHEDULE_EXPECTED_SCOPE_COMPLETE,
    })
    source_byte_identity = _dimension({SCHEDULE_SOURCE_BYTE_IDENTITY})
    failures = tuple(check for check in checks if check.status == CHECK_FAILED)
    not_verifiable = any(
        check.status == CHECK_NOT_VERIFIABLE_FROM_ARTIFACT for check in checks)
    if failures:
        overall = SCHEDULE_ARTIFACT_STATUS_FAILED
    elif not_verifiable:
        overall = SCHEDULE_ARTIFACT_STATUS_NOT_VERIFIABLE
    else:
        overall = SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED

    summary = [
        "This result proves artifact byte integrity and that the delivered PDF, "
        "manifest and content-evidence fingerprint correspond to the EXPECTED SCOPE "
        "SUPPLIED TO THIS CALL. It does NOT prove that the expected scope was resolved "
        "from the server, that the server produced these bytes, or that the source "
        "bytes are authentic.",
        "It is NOT 7AG verification, engineering approval, project-wide acceptance or "
        "fabrication readiness.",
        f"source_authenticity = {SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED}",
        f"engineering_verification = {SCHEDULE_ENGINEERING_VERIFICATION_NOT_PERFORMED}",
        f"seven_ag_status = {SCHEDULE_SEVEN_AG_NOT_APPLIED}",
        "expected_scope_provenance = NOT_VERIFIED_BY_VERIFIER",
        f"source_byte_identity = {source_byte_identity} ({byte_status})",
    ]
    return ScheduleArtifactVerificationResult(
        verification_status=overall,
        artifact_filename=recorded_name,
        artifact_sha256=actual_sha if schedule_pdf_bytes else None,
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        artifact_size_bytes=len(schedule_pdf_bytes),
        page_count=len(page_texts) or None,
        checks=tuple(checks),
        failures=failures,
        source_authenticity=SCHEDULE_SOURCE_AUTHENTICITY_NOT_VERIFIED,
        engineering_verification=SCHEDULE_ENGINEERING_VERIFICATION_NOT_PERFORMED,
        seven_ag_status=SCHEDULE_SEVEN_AG_NOT_APPLIED,
        summary=tuple(summary),
        artifact_integrity=artifact_integrity,
        content_consistency=content_consistency,
        source_evidence_consistency=source_evidence_consistency,
        fabrication_ready=False,
        project_wide_acceptance=False,
        engineering_approval="NOT_GRANTED",
        artifact_origin="NOT_VERIFIED",
        expected_scope_provenance="NOT_VERIFIED_BY_VERIFIER",
        source_byte_identity=source_byte_identity,
        source_byte_identity_status=byte_status,
        source_byte_identity_provenance=(
            "SUPPLIED_TO_VERIFIER_BY_BUILDER" if source_document_bytes is not None
            else "NOT_VERIFIED"),
    )
