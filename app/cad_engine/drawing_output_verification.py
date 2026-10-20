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
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from app.cad_engine.automation_pipeline import ReferenceDataIdentity
from app.cad_engine.drawing_dispatch import (
    OUTPUT_STATUS_BLOCKED_CONFIRMATION,
    OUTPUT_STATUS_BLOCKED_REVIEW,
    OUTPUT_STATUS_GENERATED,
    OUTPUT_STATUS_GENERATION_FAILED,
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

__all__ = [
    "VERIFICATION_STATUS_VERIFIED", "VERIFICATION_STATUS_FAILED",
    "VERIFICATION_STATUS_NOT_VERIFIABLE", "VERIFICATION_STATUS_NO_ARTIFACT",
    "VERIFICATION_STATUSES",
    "CHECK_PASSED", "CHECK_FAILED", "CHECK_NOT_VERIFIABLE_FROM_ARTIFACT", "CHECK_STATUSES",
    "CHECK_FILE_EXISTS", "CHECK_FILE_REGULAR", "CHECK_FILE_NONEMPTY", "CHECK_ARTIFACT_HASH",
    "CHECK_FORMAT_READABLE", "CHECK_FORMAT_STRUCTURE_VALID", "CHECK_PAGE_COUNT_VALID",
    "CHECK_DRAWING_CONTENT_PRESENT", "CHECK_IDENTITY_VERIFIABLE",
    "CHECK_SECTION_DECISION_BINDING",
    "CHECK_GEOMETRY_FIELDS_VERIFIABLE", "VERIFICATION_CHECK_CODES",
    "ARTIFACT_KIND_CONNECTION", "ARTIFACT_KIND_SINGLE_PART", "ARTIFACT_KIND_UNKNOWN",
    "ARTIFACT_KINDS",
    "ARTIFACT_VERIFICATION_SCOPE_STATEMENT", "PROJECT_VERIFICATION_SCOPE_STATEMENT",
    "ArtifactCheck", "VerifiedArtifact", "ArtifactVerificationResult",
    "ProjectConnectionArtifactVerificationOutcome", "ProjectArtifactVerificationResult",
    "verify_drawing_artifact", "verify_project_drawing_outputs",
]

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

# Artifact kinds. CONNECTION is the primary artifact the existing workflow dispatches.
# SINGLE_PART is an additional artifact whose identity expectations the caller supplies;
# UNKNOWN is an additional artifact with no supplied expectations (integrity only).
ARTIFACT_KIND_CONNECTION = "CONNECTION"
ARTIFACT_KIND_SINGLE_PART = "SINGLE_PART"
ARTIFACT_KIND_UNKNOWN = "UNKNOWN"
ARTIFACT_KINDS = (
    ARTIFACT_KIND_CONNECTION, ARTIFACT_KIND_SINGLE_PART, ARTIFACT_KIND_UNKNOWN,
)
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
    #: Every artifact independently verified, in dispatch order. The singular fields above
    #: describe the PRIMARY artifact; an existing single-artifact result carries the one
    #: primary record here when it has one.
    artifacts: tuple[VerifiedArtifact, ...] = ()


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
        for diameter in sorted({hole.diameter for hole in assembly.connection_geometry.holes}):
            strings.append(f"Ø{diameter:g}")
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
    for diameter in sorted({hole.diameter for hole in assembly.connection_geometry.holes}):
        strings.append(f"Ø{diameter:g}")
    return tuple(strings)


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


def _verify_single_artifact(
    dispatch_result: DrawingDispatchResult,
    *,
    assembly: ReviewedTwoMemberConnectionAssembly | ReviewedMultiMemberConnectionAssembly | None = None,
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
    else:
        expected = _expected_geometry_strings(assembly)
        normalized = " ".join(text.split())
        missing = [string for string in expected if string not in normalized]
        if missing:
            checks.append(_check(
                CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_FAILED,
                f"the artifact text does not contain the assembly's deterministic fields: "
                f"{missing}",
            ))
        else:
            checks.append(_check(
                CHECK_GEOMETRY_FIELDS_VERIFIABLE, CHECK_PASSED,
                f"all {len(expected)} assembly-derived fields are present in the artifact text "
                f"(connection ids, member marks, section names, lengths, hole diameters)",
            ))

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
    return dataclasses.replace(
        dispatch_result, generated_files=(path,), single_part_expectations=())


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
        if expectation.no_holes:
            plate_expected.append("HOLES: NONE (REVIEWED NO_HOLES)")
        else:
            plate_expected.append("HOLES:")
            plate_expected.extend(
                f"{count} × Ø{float(diameter):g}"
                for count, diameter in expectation.hole_groups)
        if not expectation.no_holes:
            if expectation.single_hole_centre_mm is not None:
                x, y = expectation.single_hole_centre_mm
                plate_expected.append(
                    f"PATTERN: 1 HOLE X={float(x):g} Y={float(y):g}")
            else:
                plate_expected.append("PATTERN:")
                plate_expected.extend(
                    f" {float(value):g} " for value in expectation.chain_values_mm)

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
        )
    ]
    if not any(check.status == CHECK_FAILED for check in checks):
        if artifact_kind == ARTIFACT_KIND_SINGLE_PART:
            checks.append(_single_part_identity_check(path, expectation))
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
    current_section_bindings: Mapping | None = None,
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
    current_section_bindings: Mapping | None = None,
) -> ArtifactVerificationResult:
    """Verify EVERY artifact the dispatch recorded; the primary keeps its existing fields.

    A single artifact with no expectations takes the unchanged single-artifact verifier and
    gains only a one-entry `artifacts` tuple. More than one artifact — or any supplied
    single-part expectation — verifies every file independently.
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
            current_section_bindings=current_section_bindings,
        )

    result = _verify_single_artifact(dispatch_result, assembly=assembly)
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
