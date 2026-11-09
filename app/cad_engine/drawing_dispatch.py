"""
Milestone 7AF — REAL DRAWING DISPATCH: the execution layer that
carries an accepted 7AE fabrication-output permission to the EXISTING
SteelSpec drawing generator.

    7AE FabricationOutputGateResult (AUTO / CONFIRM / REVIEW)
            |
    dispatch_fabrication_drawing()          (per connection)
            |   REVIEW  -> BLOCKED_REVIEW         (generator never called)
            |   CONFIRM -> BLOCKED_CONFIRMATION   (generator never called)
            |   AUTO    -> existing drawing generator (7S boundary ->
            |              generate_connection_fabrication_drawing_pdf)
            v
    DrawingDispatchResult (frozen manifest)
            |
    dispatch_project_fabrication_drawings() (per project, all outcomes kept)
            v
    ProjectDrawingDispatchResult (frozen manifest)

7AF EXECUTES PERMISSION. IT NEVER DECIDES IT. Every engineering
question — review status, provenance, member identity, position,
plate, hole diameter, location, attachment, specification, validation,
geometry, AI confidence — was decided upstream by 7V/7R/7Z/7AA/7AE;
7AF re-checks none of them and calls none of those gates.

HARD RULES:

  - 7AE REMAINS THE ONLY PERMISSION BOUNDARY. The decision consumed
    here is the genuine FabricationOutputGateResult's `decision`
    field. There is deliberately NO `approved`, NO `validation_passed`
    and NO `decision` parameter anywhere in this API — a caller cannot
    inject authorization, and 7AF cannot self-authorize.
  - REVIEW NEVER GENERATES. BLOCKED_REVIEW, the generator untouched.
  - CONFIRM NEVER GENERATES. BLOCKED_CONFIRMATION, the generator
    untouched. 7AF never asks the user for confirmation and never
    converts CONFIRM into AUTO: only a genuine subsequent 7AE decision
    of AUTO (obtained upstream by rerunning the normal pipeline) may
    reach the generator.
  - GENUINE REVIEWED ASSEMBLY ONLY. The drawing generator receives
    exactly pipeline_result.reviewed_assembly — the project-space
    geometry the accepted automation pipeline built (the 7O
    ReviewedTwoMemberConnectionAssembly for two-member connections,
    or 7AV's ReviewedMultiMemberConnectionAssembly for three or
    more). Nothing is reconstructed from raw AI data, rebuilt from
    marks, or faked; no dimension, coordinate, hole size, plate size,
    member length or attachment location is invented here (this
    module contains no numeric literal at all).
  - THE EXISTING GENERATOR IS REUSED, NEVER DUPLICATED. The default
    entry for a two-member assembly is the 7S production boundary
    generate_fabrication_drawing_from_reviewed_assembly(), which runs
    the existing 7R re-check and then the existing 7T PDF builder;
    for a multi-member assembly it is 7AV's drawing gate
    generate_fabrication_drawing_from_reviewed_multi_member_assembly()
    (which runs 7AV's per-member validation re-check and then the
    same drawing primitives the 7T builder uses). 7AF writes no
    DXF/PDF/STEP construction code of its own. The entries are
    injectable (`drawing_entry`, `multi_member_drawing_entry`) for
    tests, nothing else.
  - NO FALLBACK DRAWING, EVER. If the requested format has no existing
    generator entry (the reviewed-connection drawing generator exists
    for PDF only; the single-member DXF path is not a connection
    drawing), or the generator raises, the dispatch reports
    GENERATION_FAILED with a deterministic representation of the
    actual error. No simplified, placeholder, generic, approximate or
    partial drawing is ever produced.
  - FAILURES ARE HONEST. A failed generator call is never reported as
    GENERATED; files that WERE written before a failure stay recorded
    in generated_files, and the manifest never hides them.
  - THE MANIFEST RECORDS, IT DOES NOT GRANT. Immutable frozen
    plain-data results; deterministic repeated dispatches; no hidden
    global state, no AI calls, no database calls, no network, no
    uploads (app/export/storage_export.py stays untouched), no
    mutation of any reviewed assembly or pipeline result.
  - OUTPUT NAMING: output files are named by connection identity
    (f"{connection_id}-fabrication.pdf"); dispatching the same
    connection twice therefore writes the same path — the later
    dispatch replaces the earlier file, and each manifest records its
    own outcome honestly.
  - PROJECT DISPATCH KEEPS EVERY OUTCOME. Every input connection has
    exactly one output outcome — blocked connections are never
    collapsed, omitted or downgraded, and the project manifest never
    describes the project as generated or fabrication-ready.
"""
import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.cad_engine import drawing_contracts, sections
from app.cad_engine.connection_identifier import is_safe_connection_identifier
import app.cad_engine.hole_layout as hole_layout
from app.cad_engine.automation_gate import (
    AUTOMATION_DECISION_AUTO,
    AUTOMATION_DECISION_CONFIRM,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.automation_pipeline import (
    AutomationPipelineResult,
    ReferenceDataIdentity,
)
from app.cad_engine.hole_state import HOLE_STATE_NO_HOLES
from app.cad_engine.member_geometry_consistency import (
    CONSISTENCY_VERIFIED,
    verify_member_hole_consistency,
)
from app.cad_engine.member_hole_group import MemberHoleGroup
from app.cad_engine.fabrication_output_gate import (
    FabricationOutputGateResult,
    ProjectFabricationOutputGateResult,
)
from app.cad_engine.interface import SINGLE_PART_DETAIL_PLATE_COMPONENT
from app.cad_engine.multi_member_connection import (
    ReviewedMultiMemberConnectionAssembly,
    generate_fabrication_drawing_from_reviewed_multi_member_assembly,
)
from app.cad_engine.reviewed_connection_assembly import ReviewedTwoMemberConnectionAssembly
from app.cad_engine.reviewed_connection_drawing_gate import (
    generate_fabrication_drawing_from_reviewed_assembly,
)

__all__ = [
    "OUTPUT_STATUS_BLOCKED_REVIEW", "OUTPUT_STATUS_BLOCKED_CONFIRMATION",
    "OUTPUT_STATUS_GENERATED", "OUTPUT_STATUS_GENERATION_FAILED", "OUTPUT_STATUSES",
    "DRAWING_FORMAT_PDF", "DRAWING_FORMAT_DXF", "KNOWN_DRAWING_FORMATS",
    "PROJECT_DISPATCH_SCOPE_STATEMENT",
    "DrawingDispatchResult", "SinglePartArtifactExpectation",
    "ProjectConnectionDrawingOutcome", "ProjectDrawingDispatchResult",
    "dispatch_fabrication_drawing", "dispatch_project_fabrication_drawings",
    "DECISION_REVIEWED_PLACEMENT", "dispatch_reviewed_placement_drawing",
]

OUTPUT_STATUS_BLOCKED_REVIEW = "BLOCKED_REVIEW"
OUTPUT_STATUS_BLOCKED_CONFIRMATION = "BLOCKED_CONFIRMATION"
OUTPUT_STATUS_GENERATED = "GENERATED"
OUTPUT_STATUS_GENERATION_FAILED = "GENERATION_FAILED"
OUTPUT_STATUSES = (
    OUTPUT_STATUS_BLOCKED_REVIEW,
    OUTPUT_STATUS_BLOCKED_CONFIRMATION,
    OUTPUT_STATUS_GENERATED,
    OUTPUT_STATUS_GENERATION_FAILED,
)

# The formats SteelSpec knows. The EXISTING reviewed-connection drawing
# generator produces PDF only (7T); the single-member DXF path is not a
# connection drawing, so a "dxf" request for a connection fails honestly.
DRAWING_FORMAT_PDF = "pdf"
DRAWING_FORMAT_DXF = "dxf"
KNOWN_DRAWING_FORMATS = (DRAWING_FORMAT_PDF, DRAWING_FORMAT_DXF)

PROJECT_DISPATCH_SCOPE_STATEMENT = (
    "This manifest records what happened for every supplied connection. It grants no "
    "permission, never describes the project as generated or fabrication-ready, and keeps "
    "every blocked connection visible."
)


@dataclass(frozen=True)
class _PlateComponentBounds:
    """A plate component's measured outline dimensions, in drawing order.

    `generate_component_plate_detail_pdf` consumes a plate solid's own bounding box. An
    ADDITIONAL plate component is not part of the connection's single generated plate solid,
    so its outline is stated from that member's own reviewed section width/thickness and
    source-stated length. This value object exposes exactly the box interface the component
    drawing reads; it carries no topology and no holes, because none is established for it.
    """
    xlen: float
    ylen: float
    zlen: float

    # The drawing helpers read the same box interface a CadQuery BoundBox exposes. The
    # component is laid out in its own positive quadrant; the minimum is the additive
    # identity, never a dimension this module chooses.
    xmin: float = field(default_factory=float)
    ymin: float = field(default_factory=float)
    zmin: float = field(default_factory=float)

    @property
    def xmax(self) -> float:
        return self.xlen

    @property
    def ymax(self) -> float:
        return self.ylen

    @property
    def zmax(self) -> float:
        return self.zlen

    def BoundingBox(self) -> "_PlateComponentBounds":
        return self


#: The two INCOMPLETE reasons printed for an additional plate whose holes/outline are not
#: established by the source. They are notes, not engineering values: nothing is inferred.
PLATE_INCOMPLETE_NOTE_HOLES = (
    "HOLE EVIDENCE NOT STATED FOR THIS PLATE — OUTLINE ONLY")
PLATE_INCOMPLETE_NOTE_OUTLINE = (
    "SOURCE OUTLINE FEATURES NOT MODELLED (e.g. chamfers)")
PLATE_HOLE_EVIDENCE_NOT_STATED = "NOT STATED — OUTLINE ONLY"


@dataclass(frozen=True)
class SinglePartArtifactExpectation:
    """The identity a caller expects ONE additional single-part artifact to carry.

    Carried on the dispatch result so 7AG verifies the part against the member data the
    dispatch ACTUALLY used, never against identity inferred from the generated PDF.
    `piece_mark` is required; section/length/quantity are the preserved member values.

    `plate_detail_required` is set only when this part was drawn through the component-plate
    detail path. The remaining fields are then the REVIEWED evidence measured from the
    generated connection plate itself — the plate's own bounds, its actual hole groups and
    its own edge/spacing chain values — plus the member's preserved source references. They
    are verification expectations, never new engineering values.
    """
    path: Path | str
    piece_mark: str
    section: str | None = None
    length_mm: float | int | None = None
    quantity: int | None = None
    plate_detail_required: bool = False
    plate_dimensions_mm: tuple[float, float, float] | None = None
    hole_groups: tuple[tuple[int, float], ...] = ()
    #: A measured single-hole centre, for the one-hole pattern. The component sheet
    #: reports this measured location instead of a two-edge/spacing chain; 7AG expects
    #: the exact same line. None for every 2- or 4-hole pattern.
    single_hole_centre_mm: tuple[float, float] | None = None
    #: True only when the reviewed connection explicitly stated NO_HOLES. The
    #: component sheet then carries "HOLES: NONE (REVIEWED NO_HOLES)"; it never
    #: reports a zero-quantity normal pattern.
    no_holes: bool = False
    #: True when the part is an EA member-face detail produced from a reviewed
    #: MemberHoleGroup. The sheet carries FACE:/HOLES:/PATTERN:/CENTRES: evidence,
    #: and 7AG verifies those instead of the plate-detail wording.
    member_hole_detail_required: bool = False
    member_face: str | None = None
    member_datum_end: str | None = None
    member_hole_centres_mm: tuple[tuple[float, float], ...] = ()
    member_hole_provenance: str | None = None
    member_hole_consistency_status: str | None = None
    chain_values_mm: tuple[float, ...] = ()
    source_references: tuple[str, ...] = ()
    #: M66F — the persisted member id and the catalogue binding the part was produced
    #: under. They are copied from the validated member row, never inferred from the PDF.
    #: A later verification compares the binding with the CURRENT governing decision/catalogue
    #: and refuses to call the part current when they differ.
    member_id: str | None = None
    section_decision_binding: dict | None = None
    #: The exact verified source hash, when the provenance chain supplied one.
    source_document_sha256: str | None = None
    #: The part's OWN source-stated material-list values, never the catalogue comparison.
    source_mass_kg: float | None = None
    source_area_m2: float | None = None
    #: M6 — the CONNECTION-SCOPED plate identity `(connection_id, piece_mark)`. A plate
    #: mark is not globally unique (PL008 recurs across the Selby set; PL009 names different
    #: sections in Selby and Sarsfield), so the schedule keys on this pair, never the mark
    #: alone. None for a generic member sheet that is not a plate component.
    plate_identity: tuple[str, str] | None = None
    #: M6 — True only for an additional plate component drawn WITHOUT holes because the
    #: source does not establish them. The verifier then requires the INCOMPLETE statement
    #: and refuses any printed hole/pattern evidence (a plate never borrows another plate's
    #: holes). False for a hole-bearing reviewed connection plate.
    plate_holes_not_stated: bool = False
    #: The exact INCOMPLETE note lines the sheet must carry, in printed order.
    plate_incomplete_notes: tuple[str, ...] = ()
    #: M7 — the plate's measured outline (from its own solid) and the reviewed outline it
    #: was generated from. Empty for a plain rectangular plate. A non-empty pair means the
    #: sheet must carry the reviewed annotation and the drawn outline must match `measured`.
    plate_outline: tuple[tuple[float, float], ...] = ()
    plate_outline_reviewed: tuple[tuple[float, float], ...] = ()
    plate_outline_annotation: tuple[str, ...] = ()


def _is_reviewed_plate_member(validated, reviewed_marks) -> bool:
    """Whether this member IS the connection's explicitly reviewed plate.

    Uses reviewed identity only (`plate_mark` / `hole_pattern_owner_mark`) plus the
    authoritative plate family. It never infers from a mark similarity, dimensions,
    proximity or existing plate-joint data. This lets a real member row route to the
    component detail without a new database column; the explicit `single_part_detail`
    field remains a narrower, optional reviewed override.
    """
    if not reviewed_marks or getattr(validated, "mark", None) not in reviewed_marks:
        return False
    family = (getattr(validated, "section_properties", None) or {}).get("family")
    return sections.cad_family_for(family) in ("FL", "PL")


def _plate_chain_values(extent: float, positions: Sequence[float]) -> set[float]:
    """The values a component sheet's hole-dimension chain draws for one axis.

    Derived from the plate's OWN measured extent and hole centres — never from a source
    constant. The component detail draws the FULL chain (both edges + adjacent spacings)
    only when two distinct positions exist on that axis; a single-position axis (a 2-hole
    line/row) draws only its one offset from the low edge. An empty list contributes nothing.
    """
    if not positions:
        return set()
    if len(positions) == 1:
        return {round(float(positions[0]), 6)}
    values = {
        round(float(positions[0]), 6),
        round(float(extent) - float(positions[-1]), 6),
    }
    values.update(
        round(float(b) - float(a), 6) for a, b in zip(positions, positions[1:]))
    return values


@dataclass(frozen=True)
class DrawingDispatchResult:
    """
    The immutable manifest of one dispatch: the 7AE decision that was
    executed, the outcome status, the formats requested, the files the
    existing drawing generator actually wrote, and — when the status is
    GENERATION_FAILED — a deterministic representation of the actual
    error. `catalogue_version` is the genuine 7AA pipeline result's own
    recorded catalogue version (None when the producing run used a
    matcher that declares none) — so the record OF a produced drawing
    identifies which section catalogue its geometry came from.
    `reference_identity` is the 7AA result's own reference-data identity
    (source kind, formal identity status, and the digest of the reference
    rows the matcher loaded), carried through unchanged so the record of a
    produced drawing states WHICH reference data it came from. It is None
    exactly when the producing run recorded none. The digest is a content
    fingerprint, never a catalogue version, and nothing here recomputes it.
    Plain frozen data only; it records, it never grants.
    """
    connection_id: str | None
    decision: str
    output_status: str
    requested_formats: tuple[str, ...]
    generated_files: tuple[Path, ...]
    generation_error: str | None
    catalogue_version: str | None = None
    reference_identity: ReferenceDataIdentity | None = None
    #: ADDITIVE — the explicit identity expectations for additional single-part artifacts
    #: this dispatch produced. Empty for the existing connection-only dispatch. 7AG verifies
    #: each additional artifact against these; identity is never inferred from the PDF.
    single_part_expectations: tuple[SinglePartArtifactExpectation, ...] = ()
    #: M8D — the sha256 of the artifact bytes as this dispatch wrote them. Verification
    #: compares the file on disk with this value; a post-dispatch edit is a failure.
    artifact_sha256: str | None = None


@dataclass(frozen=True)
class ProjectConnectionDrawingOutcome:
    """
    One connection's dispatch outcome in the project's own submission
    order: the 7X identity plus its dispatch manifest.
    """
    review_package_id: str
    submission_index: int
    source_identity: str | None
    dispatch_result: DrawingDispatchResult


@dataclass(frozen=True)
class ProjectDrawingDispatchResult:
    """
    The immutable project dispatch manifest. Counts are DERIVED from
    connection_outputs, never asserted; every input connection has
    exactly one outcome, and blocked/failed connections are never
    collapsed or omitted.
    """
    project_id: str | None
    connections_total: int
    generated_count: int
    blocked_review_count: int
    blocked_confirmation_count: int
    generation_failed_count: int
    connection_outputs: tuple[ProjectConnectionDrawingOutcome, ...]
    summary: tuple[str, ...]


def _blocked_result(
    gate_result: FabricationOutputGateResult,
    status: str,
    requested_formats: tuple[str, ...],
    catalogue_version: str | None,
    reference_identity: ReferenceDataIdentity | None = None,
) -> DrawingDispatchResult:
    return DrawingDispatchResult(
        connection_id=gate_result.connection_id,
        decision=gate_result.decision,
        output_status=status,
        requested_formats=requested_formats,
        generated_files=(),
        generation_error=None,
        catalogue_version=catalogue_version,
        reference_identity=reference_identity,
    )


def _failed_result(
    gate_result: FabricationOutputGateResult,
    requested_formats: tuple[str, ...],
    generated_files: tuple[Path, ...],
    error: str,
    catalogue_version: str | None,
    reference_identity: ReferenceDataIdentity | None = None,
) -> DrawingDispatchResult:
    return DrawingDispatchResult(
        connection_id=gate_result.connection_id,
        decision=gate_result.decision,
        output_status=OUTPUT_STATUS_GENERATION_FAILED,
        requested_formats=requested_formats,
        generated_files=generated_files,
        generation_error=error,
        catalogue_version=catalogue_version,
        reference_identity=reference_identity,
    )


def dispatch_fabrication_drawing(
    gate_result: FabricationOutputGateResult,
    pipeline_result: AutomationPipelineResult,
    output_dir: str | Path,
    *,
    requested_formats: Sequence[str] = (DRAWING_FORMAT_PDF,),
    drawing_entry: Callable[..., Path] = generate_fabrication_drawing_from_reviewed_assembly,
    multi_member_drawing_entry: Callable[..., Path] = generate_fabrication_drawing_from_reviewed_multi_member_assembly,
    pdf_kwargs: Mapping[str, object] | None = None,
    single_part_member_mark: str | None = None,
    single_part_member_marks: Sequence[str] | None = None,
    single_part_source_identity: Mapping[str, object] | None = None,
    reviewed_member_hole_groups: Mapping[str, MemberHoleGroup] | None = None,
) -> DrawingDispatchResult:
    """
    Executes one accepted 7AE fabrication-output permission.

    `gate_result` is the GENUINE FabricationOutputGateResult (7AE's
    decision — never re-derived and never accepted from the caller as a
    string); `pipeline_result` is the genuine 7AA result that produced
    it, whose reviewed_assembly is the only geometry that may reach the
    drawing generator.

      - decision REVIEW  -> BLOCKED_REVIEW, generator never called,
                            nothing written (output_dir not even created)
      - decision CONFIRM -> BLOCKED_CONFIRMATION, generator never
                            called, nothing written
      - decision AUTO    -> the genuine reviewed assembly is passed to
                            the matching drawing generator (default: the
                            7S boundary for two-member assemblies — the
                            existing 7R re-check and the existing 7T PDF
                            builder; 7AV's multi-member drawing gate for
                            3+-member assemblies — the per-member
                            validation re-check and the same drawing
                            primitives) for each requested format; every
                            generator error or format with no existing
                            generator entry yields GENERATION_FAILED
                            with the actual error, and files already
                            written stay recorded — never hidden

    Formats: "pdf" (the existing reviewed-connection generator);
    "dxf" exists only for single members, so a connection "dxf" request
    fails honestly with no fallback drawing. `pdf_kwargs` forwards
    presentation-only title-block fields (status/material/revision/date)
    to the existing generator, exactly as it already accepts them.
    `single_part_source_identity` is a separate, presentation-only
    structured identity (drawing id/number/revision/page and, when the
    provenance chain holds it, the exact source hash) for the additional
    single-part artifacts. It is never forwarded to the connection
    generator and changes no geometry.

    Read-only and deterministic: never mutates the pipeline result, the
    assembly or the gate result; repeated dispatches of the same inputs
    return equal manifests.
    """
    if not isinstance(gate_result, FabricationOutputGateResult):
        raise TypeError(
            f"gate_result must be the genuine FabricationOutputGateResult (got "
            f"{type(gate_result).__name__}); dispatch executes an accepted 7AE permission, "
            "never anything else."
        )
    if not isinstance(pipeline_result, AutomationPipelineResult):
        raise TypeError(
            f"pipeline_result must be an AutomationPipelineResult (got "
            f"{type(pipeline_result).__name__}); only the genuine pipeline's reviewed assembly "
            "may reach the drawing generator."
        )
    if not callable(drawing_entry):
        raise TypeError("drawing_entry must be callable: the existing drawing generator entry.")
    formats = tuple(requested_formats)
    if not formats:
        raise ValueError("requested_formats must name at least one output format.")
    for fmt in formats:
        if fmt not in KNOWN_DRAWING_FORMATS:
            raise ValueError(f"Unknown output format {fmt!r}; known formats: {list(KNOWN_DRAWING_FORMATS)}.")
    pdf_kwargs = dict(pdf_kwargs or {})
    # A REVIEWED WELD REQUIREMENT is data of the pipeline result's own specification, never a
    # caller-supplied presentation field. Refuse a caller that tries to inject or override it;
    # when the specification carries one, forward it to the entry so the sheet can print the
    # source-attributed general requirement (and nothing about where a weld is).
    if "weld_requirement" in pdf_kwargs:
        raise ValueError(
            "weld_requirement is carried on the reviewed pipeline specification; a caller "
            "cannot supply or override it through pdf_kwargs."
        )
    reviewed_weld_requirement = getattr(
        getattr(pipeline_result, "specification", None), "weld_requirement", None,
    )
    member_hole_groups: dict[str, MemberHoleGroup] = {}
    for mark, group in dict(reviewed_member_hole_groups or {}).items():
        if not isinstance(mark, str) or not mark.strip():
            raise ValueError(
                "reviewed_member_hole_groups keys must be non-empty member marks")
        if not isinstance(group, MemberHoleGroup):
            raise TypeError(
                "reviewed_member_hole_groups values must be MemberHoleGroup records "
                f"(got {type(group).__name__} for {mark!r})")
        if group.member_mark != mark:
            raise ValueError(
                f"reviewed member-hole group key {mark!r} does not match the group's "
                f"member_mark {group.member_mark!r}")
        member_hole_groups[mark] = group

    if gate_result.decision == AUTOMATION_DECISION_REVIEW:
        return _blocked_result(
            gate_result, OUTPUT_STATUS_BLOCKED_REVIEW, formats,
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )
    if gate_result.decision == AUTOMATION_DECISION_CONFIRM:
        return _blocked_result(
            gate_result, OUTPUT_STATUS_BLOCKED_CONFIRMATION, formats,
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )
    if gate_result.decision != AUTOMATION_DECISION_AUTO:
        return _failed_result(
            gate_result, formats, (),
            f"unrecognized 7AE decision {gate_result.decision!r}; dispatch refuses to generate "
            "without an accepted AUTO permission.",
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )

    assembly = pipeline_result.reviewed_assembly
    if assembly is None:
        return _failed_result(
            gate_result, formats, (),
            "the authorized pipeline result carries no reviewed assembly; nothing was rebuilt "
            "and nothing was generated.",
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )
    if isinstance(assembly, ReviewedTwoMemberConnectionAssembly):
        entry = drawing_entry
    elif isinstance(assembly, ReviewedMultiMemberConnectionAssembly):
        entry = multi_member_drawing_entry
    else:
        return _failed_result(
            gate_result, formats, (),
            f"the pipeline result's reviewed_assembly is a {type(assembly).__name__}, not a "
            "ReviewedTwoMemberConnectionAssembly or a ReviewedMultiMemberConnectionAssembly; "
            "dispatch never substitutes a rebuilt assembly.",
        )

    # The reviewed weld requirement is a NOTE on either connection sheet; the entry places it
    # in its own documented notes band and never draws a located weld. It is always carried
    # from the reviewed specification and never silently dropped.
    entry_kwargs = dict(pdf_kwargs)
    if reviewed_weld_requirement is not None:
        entry_kwargs["weld_requirement"] = reviewed_weld_requirement

    if gate_result.connection_id is None:
        return _failed_result(
            gate_result, formats, (),
            "the accepted 7AE permission carries no connection identity; dispatch refuses to "
            "name an output file from nothing.",
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )

    # M67H — defense in depth. The request boundary and the resolution contract
    # already refuse an unsafe identifier, but this is the function that turns it
    # into a PATH. A value that is not one safe segment is a controlled generation
    # failure here; no file is touched.
    connection_id = gate_result.connection_id
    if not is_safe_connection_identifier(connection_id):
        return _failed_result(
            gate_result, formats, (),
            f"the accepted 7AE permission carries {connection_id!r}, which is not one "
            "safe filename segment (no '/', no '\\\\', no leading '.', no whitespace); "
            "dispatch refuses to turn it into a path.",
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )

    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return _failed_result(
            gate_result, formats, (),
            "the output directory could not be created; nothing was generated.",
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )

    generated: list[Path] = []
    errors: list[str] = []
    for fmt in formats:
        if fmt != DRAWING_FORMAT_PDF:
            errors.append(
                "no reviewed-connection DXF entry exists in the drawing generator (DXF exists "
                "only for single members); no fallback drawing is produced"
            )
            continue
        try:
            output_path = output_dir / f"{connection_id}-fabrication.pdf"
            # The segment rule above already makes this true; assert the property
            # that matters on the RESOLVED path, so a future rule change cannot
            # quietly reintroduce an escape.
            if not output_path.resolve().is_relative_to(output_dir.resolve()):
                errors.append(
                    f"the connection artifact path for {connection_id!r} resolves outside "
                    "its workspace; nothing was written")
                continue
            entry(assembly, output_path, **entry_kwargs)
            if not output_path.exists():
                raise FileNotFoundError(f"the drawing entry returned without writing {output_path.name}")
            generated.append(output_path)
        except Exception as error:  # noqa: BLE001 — every failure is recorded, never swallowed
            errors.append(f"{type(error).__name__}: {error}")

    # OPTIONAL SINGLE-PART SHEETS. Explicitly requested by member mark(s); never inferred
    # from the assembly, the connection or an artifact. The connection PDF stays the primary
    # artifact and is generated first. Members are emitted in the ASSEMBLY's own order (never
    # the caller's sequence order), so naming and ordering are deterministic. Each part is
    # produced by the already-tested PlacedMember helper from the preserved validated
    # member/quantity, and its expected identity is carried on the dispatch result for 7AG —
    # never derived from the PDF. A member that fails (missing validated member, invalid
    # quantity, unsupported geometry) is recorded as an explicit generation failure and the
    # dispatch is not GENERATED; the successful files stay recorded.
    single_part_expectations: list[SinglePartArtifactExpectation] = []
    requested_marks: list[str] = []
    if single_part_member_mark is not None:
        requested_marks.append(single_part_member_mark)
    if single_part_member_marks is not None:
        if isinstance(single_part_member_marks, (str, bytes)) or \
                not isinstance(single_part_member_marks, Sequence):
            raise TypeError(
                "single_part_member_marks must be a sequence of member marks, never a bare "
                "string.")
        requested_marks.extend(single_part_member_marks)
    seen_marks: set[str] = set()
    for mark in requested_marks:
        if not isinstance(mark, str) or not mark.strip():
            raise ValueError(
                f"single-part member marks must be non-empty strings (got {mark!r}).")
        # M67H — the mark is concatenated into a filename, so it must be one safe
        # segment too. An unsafe mark is a controlled generation failure, never a
        # path.
        if not is_safe_connection_identifier(mark):
            errors.append(
                f"single-part member mark {mark!r} is not one safe filename segment; "
                "its part sheet was not generated.")
            continue
        # M6 — a repeated request is AMBIGUOUS, not a harmless duplicate: it could mean one
        # component at qty 2 or two components with the same mark. Nothing is collapsed.
        if mark in seen_marks:
            errors.append(
                f"single-part member mark {mark!r} was requested more than once; a "
                "duplicate component request is refused rather than collapsed.")
            continue
        seen_marks.add(mark)

    if not errors and seen_marks:
        members = getattr(assembly, "members", None)
        if members is None:
            members = (getattr(assembly, "member_a", None), getattr(assembly, "member_b", None))
        members = tuple(member for member in members if member is not None)
        by_mark = {getattr(member, "mark", None): member for member in members}
        for mark in sorted(seen_marks):
            if mark not in by_mark:
                errors.append(
                    f"no reviewed member {mark!r} exists in the assembly; its single-part "
                    "sheet was not generated.")
        for mark in sorted(member_hole_groups):
            if mark not in seen_marks:
                errors.append(
                    f"reviewed member-hole group for {mark!r} was supplied but {mark!r} was "
                    "not requested as a single-part sheet; nothing was generated for it.")
            elif mark not in by_mark:
                errors.append(
                    f"reviewed member-hole group for {mark!r} names a member that is not in "
                    "the reviewed assembly.")

        for member in members:
            mark = getattr(member, "mark", None)
            if mark not in seen_marks:
                continue
            part_path = output_dir / f"{connection_id}-{mark}-part.pdf"
            if not part_path.resolve().is_relative_to(output_dir.resolve()):
                errors.append(
                    f"the part-sheet path for {mark!r} resolves outside its workspace; "
                    "nothing was written")
                continue
            kwargs = dict(pdf_kwargs or {})
            plate_detail_required = False
            plate_identity: tuple[str, str] | None = None
            plate_holes_not_stated = False
            plate_incomplete_notes: tuple[str, ...] = ()
            plate_outline: tuple[tuple[float, float], ...] = ()
            plate_outline_reviewed: tuple[tuple[float, float], ...] = ()
            plate_outline_annotation: tuple[str, ...] = ()
            plate_dimensions = None
            hole_groups: tuple[tuple[int, float], ...] = ()
            single_hole_centre: tuple[float, float] | None = None
            member_hole_detail_required = False
            member_face: str | None = None
            member_datum_end: str | None = None
            member_hole_centres: tuple[tuple[float, float], ...] = ()
            member_hole_provenance: str | None = None
            member_hole_consistency_status: str | None = None
            chain_values: tuple[float, ...] = ()
            source_references: tuple[str, ...] = ()
            source_document_sha256: str | None = None
            source_mass_kg: float | None = None
            source_area_m2: float | None = None
            try:
                validated = member.validated_member
                connection = getattr(pipeline_result.reviewed_assembly, "connection", None)
                no_holes = getattr(connection, "holes_state", None) == HOLE_STATE_NO_HOLES
                reviewed_marks = {
                    value for value in (
                        getattr(connection, "plate_mark", None),
                        getattr(connection, "hole_pattern_owner_mark", None),
                    ) if isinstance(value, str) and value
                }
                # FACE is the existing geometric orientation; PLATE_COMPONENT is the explicit,
                # rendering-only routing field. Neither is inferred here: both are reviewed input.
                single_part_detail = getattr(validated, "single_part_detail", None)
                if single_part_detail not in (
                        None, SINGLE_PART_DETAIL_PLATE_COMPONENT):
                    raise ValueError(
                        f"member {mark!r}: single_part_detail {single_part_detail!r} is not "
                        "supported; the accepted values are None (the generic single-part "
                        f"sheet) and {SINGLE_PART_DETAIL_PLATE_COMPONENT!r}."
                    )
                wants_component_detail = (
                    getattr(validated, "plate_orientation", None) == "FACE"
                    or single_part_detail == SINGLE_PART_DETAIL_PLATE_COMPONENT
                    # Real member rows need no new column: the connection's own reviewed
                    # plate identity is sufficient, and it is checked again below.
                    or _is_reviewed_plate_member(validated, reviewed_marks)
                )
                # M6 — an ADDITIONAL plate component is drawn only when the reviewer
                # EXPLICITLY routed this member to the component path (`PLATE_COMPONENT` or
                # FACE). Routing is never inferred from the section family or a requested
                # part sheet: a plate-family member requested as an ordinary part sheet keeps
                # its generic sheet.
                group = member_hole_groups.get(mark)
                if group is not None:
                    # A reviewed member-face hole detail. This is separate from the
                    # connection plate's own hole group; the EA member is rebuilt in its
                    # LOCAL frame from the same validated member and the reviewed holes
                    # are cut/measured. Nothing is inferred from the source text.
                    from app.drawing_generator.interface import (
                        generate_component_plate_detail_pdf,
                        source_document_sha256_from_refs,
                        source_references_from_refs,
                    )

                    result = getattr(member.geometry, "member_face_result", None)
                    carried_group = getattr(member.geometry, "member_hole_group", None)
                    if result is None or carried_group is None:
                        raise ValueError(
                            f"member {mark!r}: the reviewed member-hole group was not "
                            "applied to the assembly member; no component detail is "
                            "generated from an independent rebuild")
                    if carried_group != group:
                        raise ValueError(
                            f"member {mark!r}: the assembly member carries a different "
                            "reviewed member-hole group; no detail is generated")
                    consistency = verify_member_hole_consistency(
                        member, group, result)
                    if consistency.status != CONSISTENCY_VERIFIED:
                        raise ValueError(
                            f"member {mark!r}: assembly/detail consistency is "
                            f"{consistency.status}: "
                            + "; ".join(
                                f"{finding.code}: {finding.detail}"
                                for finding in consistency.findings))
                    measured = result.measured_holes
                    centre_line = "CENTRES: " + " | ".join(
                        f"({hole.face_x_mm:g}, {hole.face_y_mm:g})"
                        for hole in measured)
                    unresolved = (
                        result.unresolved_notes[0]
                        if result.unresolved_notes else
                        "ATTACHMENT OFFSET NOT ESTABLISHED BY THIS MEMBER-HOLE REVIEW.")
                    if not unresolved.upper().startswith("UNRESOLVED:"):
                        unresolved = "UNRESOLVED: " + unresolved
                    # The component notes block is deliberately small. The face, centres
                    # and unresolved limitation are drawn in the information block beside
                    # the face; one source note (with its own attribution) fits the notes
                    # block. Nothing is clipped or silently dropped.
                    notes = ("REVIEWED MEMBER-FACE HOLES — see source line.",)
                    member_refs = tuple(getattr(validated, "source_refs", ()) or ())
                    refs = [dict(ref) for ref in member_refs if isinstance(ref, Mapping)]
                    # STAGE 51K5 — the group's own document hash wins when the review
                    # stated one. Otherwise the collection's server-recorded source hash is
                    # used, exactly as the plate/part branches do, so the reviewed member-
                    # face sheet is bound to the same source document as its connection.
                    group_identity = dict(single_part_source_identity or {})
                    member_face_hash = (
                        group.source_document_sha256
                        or group_identity.get("document_sha256")
                        or kwargs.get("source_document_sha256"))
                    if member_face_hash is not None:
                        refs.append({
                            "page": (
                                group.source_page
                                if group.source_page is not None
                                else group_identity.get("page")),
                            "document_sha256": member_face_hash,
                        })
                    source_refs = tuple(refs)
                    source_references = source_references_from_refs(source_refs)
                    source_document_sha256 = source_document_sha256_from_refs(source_refs)
                    source_material_row = None
                    source_material_list = kwargs.get("source_material_list")
                    if source_material_list is not None:
                        source_material_row = next(
                            (row for row in getattr(source_material_list, "rows", ())
                             if getattr(row, "mark", None) == validated.mark),
                            None,
                        )
                    if source_material_row is not None:
                        source_mass_kg = getattr(
                            source_material_row, "source_weight_kg", None)
                        source_area_m2 = getattr(
                            source_material_row, "area_m2", None)

                    generate_component_plate_detail_pdf(
                        result.face_plate_solid,
                        part_path,
                        mark=validated.mark,
                        section=validated.section,
                        length_mm=validated.length_mm,
                        quantity=member.quantity,
                        material=kwargs.get("material") or validated.material,
                        revision=kwargs.get("revision", "A"),
                        date=kwargs.get("date"),
                        drawing_number=f"FAB-{validated.mark}",
                        detail_title="ANGLE LEG FACE — COMPONENT DETAIL",
                        dimension_label="FACE",
                        extra_info_lines=(
                            f"REVIEWED FACE: {result.face} (DATUM {result.datum_end})",
                            centre_line,
                            unresolved,
                            f"REVIEW PROVENANCE: {group.provenance}",
                            f"ASSEMBLY/DETAIL CONSISTENCY: {consistency.status}",
                        ),
                        general_notes=notes,
                        general_notes_source=group.source_citation,
                        source_refs=source_refs,
                        source_material_row=source_material_row,
                    )

                    plate_dimensions = result.face_dimensions_mm
                    groups_by_diameter: dict[float, int] = {}
                    for hole in measured:
                        diameter = round(float(hole.diameter_mm), 6)
                        groups_by_diameter[diameter] = \
                            groups_by_diameter.get(diameter, 0) + 1
                    hole_groups = tuple(
                        (count, diameter)
                        for diameter, count in sorted(groups_by_diameter.items()))
                    layout = hole_layout.classify_centres(
                        [(hole.face_x_mm, hole.face_y_mm) for hole in measured])
                    if layout.kind not in (hole_layout.SINGLE_HOLE,
                                           hole_layout.UNSUPPORTED_LAYOUT):
                        chain_values = hole_layout.chain_values(
                            layout, extent_x=result.face_dimensions_mm[0],
                            extent_y=result.face_dimensions_mm[1])
                    member_hole_detail_required = True
                    member_face = result.face
                    member_datum_end = result.datum_end
                    member_hole_centres = tuple(
                        (hole.face_x_mm, hole.face_y_mm) for hole in measured)
                    member_hole_provenance = group.provenance
                    member_hole_consistency_status = consistency.status
                elif wants_component_detail and mark not in reviewed_marks:
                    # M6 — an ADDITIONAL plate component of this connection. It is a
                    # separate fabricated part with its own mark, section and source-stated
                    # length, but it is NOT the connection's single reviewed plate solid.
                    # Draw it from ITS OWN dimensions; never reuse the connection plate (the
                    # old path drew `geometry.plate` for every requested mark) and never
                    # borrow the hole owner's pattern. Its holes/outline are drawn only when
                    # the source establishes them; here it does not, so the sheet is
                    # INCOMPLETE and says exactly what is missing.
                    from app.drawing_generator.interface import (
                        generate_component_plate_detail_pdf,
                        source_document_sha256_from_refs,
                        source_references_from_refs,
                    )

                    section_properties = dict(validated.section_properties or {})
                    if sections.cad_family_for(section_properties.get("family")) \
                            not in ("FL", "PL"):
                        raise ValueError(
                            f"member {mark!r} is routed to the component-plate path but its "
                            f"section family {section_properties.get('family')!r} is not a "
                            "plate family; no component sheet is forced onto it.")
                    width = section_properties.get("width")
                    thickness = section_properties.get("thickness")
                    length = validated.length_mm
                    for field_name, value in (
                            ("width", width), ("thickness", thickness),
                            ("length_mm", length)):
                        if isinstance(value, bool) \
                                or not isinstance(value, (int, float)) \
                                or not math.isfinite(float(value)) \
                                or not (float(value) > 0):
                            raise ValueError(
                                f"member {mark!r}: plate component {field_name} is "
                                f"{value!r}; a positive source-supported value is required "
                                "and no dimension is substituted from another plate.")

                    # The member's OWN source identity, exactly as the connection-plate path
                    # carries it. Nothing is inferred from the PDF or from a neighbouring
                    # component.
                    member_refs = tuple(
                        getattr(validated, "source_refs", ()) or ())
                    first_ref = next(iter(member_refs), {})
                    if not isinstance(first_ref, Mapping):
                        first_ref = {}
                    identity = dict(single_part_source_identity or {})
                    source_page = identity.get("page")
                    if source_page is None:
                        source_page = first_ref.get("page")
                    source_revision = identity.get("revision")
                    if source_revision is None:
                        source_revision = kwargs.get("revision")
                    if source_revision == "NOT RECORDED":
                        source_revision = None
                    source_ref = {
                        "drawing_id": (
                            identity.get("drawing_id")
                            or kwargs.get("source_drawing_id")
                            or first_ref.get("drawing_id")),
                        "drawing_number": identity.get("drawing_number"),
                        "revision": source_revision,
                        "page": source_page,
                        "document_sha256": (
                            identity.get("document_sha256")
                            or kwargs.get("source_document_sha256")),
                    }
                    source_refs = (
                        (source_ref,)
                        if any(value is not None for value in source_ref.values())
                        else member_refs
                    )
                    source_references = source_references_from_refs(source_refs)
                    source_document_sha256 = source_document_sha256_from_refs(source_refs)
                    source_material_row = None
                    source_material_list = kwargs.get("source_material_list")
                    if source_material_list is not None:
                        source_material_row = next(
                            (row for row in getattr(source_material_list, "rows", ())
                             if getattr(row, "mark", None) == validated.mark),
                            None,
                        )
                    if source_material_row is not None:
                        source_mass_kg = getattr(
                            source_material_row, "source_weight_kg", None)
                        source_area_m2 = getattr(
                            source_material_row, "area_m2", None)

                    bounds = _PlateComponentBounds(
                        float(width), float(length), float(thickness))
                    generate_component_plate_detail_pdf(
                        bounds,
                        part_path,
                        mark=validated.mark,
                        section=validated.section,
                        length_mm=float(length),
                        quantity=member.quantity,
                        material=kwargs.get("material") or validated.material,
                        revision=kwargs.get("revision", "A"),
                        date=kwargs.get("date"),
                        drawing_number=f"FAB-{validated.mark}",
                        incomplete_notes=(
                            PLATE_INCOMPLETE_NOTE_HOLES,
                            PLATE_INCOMPLETE_NOTE_OUTLINE,
                        ),
                        incomplete_source=(
                            "M6: the source does not establish this plate's holes or "
                            "full outline"),
                        extra_info_lines=(
                            f"HOLE EVIDENCE: {PLATE_HOLE_EVIDENCE_NOT_STATED}",
                            f"PLATE IDENTITY: {connection_id} / {validated.mark}",
                        ),
                        source_refs=source_refs,
                        source_material_row=source_material_row,
                    )
                    plate_dimensions = (
                        float(width), float(length), float(thickness))
                    plate_detail_required = True
                    plate_holes_not_stated = True
                    plate_incomplete_notes = (
                        PLATE_INCOMPLETE_NOTE_HOLES,
                        PLATE_INCOMPLETE_NOTE_OUTLINE,
                    )
                    plate_identity = (connection_id, validated.mark)
                elif wants_component_detail:
                    # A component-plate part sheet is the connection's reviewed plate itself.
                    # Reuse the existing path, which MEASURES the plate's own outline and hole
                    # voids from the generated connection plate solid (no spacing is re-derived
                    # from the reviewed spec). The member must be the connection's reviewed
                    # plate; anything else is ambiguous and fails closed.
                    if not reviewed_marks or validated.mark not in reviewed_marks:
                        raise ValueError(
                            f"member {mark!r} requests the component-plate detail but is not "
                            f"the connection's reviewed plate (reviewed: "
                            f"{sorted(reviewed_marks) or 'absent'}); its part sheet is not "
                            "drawn rather than matched by proximity."
                        )
                    family = (validated.section_properties or {}).get("family")
                    if sections.cad_family_for(family) not in ("FL", "PL"):
                        raise ValueError(
                            f"member {mark!r} requests the component-plate detail but its "
                            f"section family {family!r} is not a plate family; its part "
                            "sheet is not forced onto the plate path."
                        )
                    from app.drawing_generator.interface import (
                        generate_component_plate_detail_pdf,
                        source_document_sha256_from_refs,
                        source_references_from_refs,
                    )

                    geometry = getattr(
                        pipeline_result.reviewed_assembly, "connection_geometry", None)
                    plate = getattr(geometry, "plate", None)
                    if plate is None:
                        raise ValueError(
                            f"member {mark!r} requests the component-plate detail but the "
                            "reviewed assembly carries no generated connection plate; no "
                            "part sheet is inferred."
                        )
                    plate_solid = plate.val() if hasattr(plate, "val") else plate
                    if no_holes and tuple(getattr(geometry, "holes", ()) or ()):
                        raise ValueError(
                            f"member {mark!r}: the connection was reviewed as NO_HOLES but "
                            "its generated connection plate contains hole voids; the part "
                            "sheet is refused rather than misstated."
                        )

                    # M7 — A REVIEWED PLATE OUTLINE. When the connection plate carries one,
                    # the solid was built from its vertices. The solid's OWN measured outline
                    # must match the reviewed outline here; the sheet then prints the literal
                    # source callout and the reviewed feature summary, separately.
                    outline_lines: tuple[str, ...] = ()
                    connection_plates = getattr(connection, "plates", None) or ()
                    plate_record = (
                        connection_plates[0]
                        if connection_plates and isinstance(connection_plates[0], Mapping)
                        else {})
                    raw_outline = plate_record.get("outline") \
                        if isinstance(plate_record, Mapping) else None
                    if raw_outline is not None:
                        from app.cad_engine.plate_outline import (
                            outline_from_mapping,
                            outline_segments,
                            outlines_match,
                        )
                        from app.cad_engine.reviewed_core import (
                            PROVENANCE_HUMAN_SUPPLEMENTED,
                        )
                        from app.drawing_generator.interface import (
                            _measured_plate_outline,
                        )
                        outline = outline_from_mapping(
                            raw_outline, provenance=PROVENANCE_HUMAN_SUPPLEMENTED)
                        measured_outline = _measured_plate_outline(plate_solid)
                        if measured_outline is None or not outlines_match(
                                outline.vertices, measured_outline):
                            raise ValueError(
                                f"member {mark!r}: the generated plate outline does not "
                                "match the reviewed outline; the drawing is refused rather "
                                "than showing a different shape.")
                        segments = outline_segments(outline)
                        counts = {"STRAIGHT": 0, "CHAMFER_45": 0, "OBLIQUE": 0}
                        for segment in segments:
                            counts[segment.kind] += 1
                        address = outline.source_address
                        outline_lines = drawing_contracts.format_plate_outline_rows(
                            vertex_count=len(outline.vertices),
                            chamfer_count=counts["CHAMFER_45"],
                            oblique_count=counts["OBLIQUE"],
                            straight_count=counts["STRAIGHT"],
                            callout=outline.source_callout,
                            drawing_id=address.drawing_id,
                            page=address.page_number,
                            detail=address.detail_reference,
                        )
                        plate_outline = tuple(measured_outline)
                        plate_outline_reviewed = tuple(outline.vertices)
                        plate_outline_annotation = outline_lines

                    # STRUCTURED SOURCE IDENTITY — only fields the existing chain actually
                    # states. `pdf_kwargs` already carries the source drawing id, the exact
                    # verified document hash and the revision; the workflow now also carries
                    # the extraction's drawing number and page. Missing fields are omitted.
                    member_refs = tuple(
                        getattr(validated, "source_refs", ()) or ())
                    first_ref = next(iter(member_refs), {})
                    if not isinstance(first_ref, Mapping):
                        first_ref = {}
                    identity = dict(single_part_source_identity or {})
                    source_page = identity.get("page")
                    if source_page is None:
                        source_page = first_ref.get("page")
                    source_revision = identity.get("revision")
                    if source_revision is None:
                        source_revision = kwargs.get("revision")
                    if source_revision == "NOT RECORDED":
                        source_revision = None
                    source_ref = {
                        "drawing_id": (
                            identity.get("drawing_id")
                            or kwargs.get("source_drawing_id")
                            or first_ref.get("drawing_id")),
                        "drawing_number": identity.get("drawing_number"),
                        "revision": source_revision,
                        "page": source_page,
                        "document_sha256": (
                            identity.get("document_sha256")
                            or kwargs.get("source_document_sha256")),
                    }
                    source_refs = (
                        (source_ref,)
                        if any(value is not None for value in source_ref.values())
                        else member_refs
                    )
                    source_references = source_references_from_refs(source_refs)
                    source_document_sha256 = source_document_sha256_from_refs(source_refs)

                    # SOURCE-STATED MATERIAL ROW for THIS mark only. Its source_weight_kg
                    # and area_m2 are the draughtsman's cells; the catalogue comparison is
                    # never forwarded or labelled as source.
                    source_material_row = None
                    source_material_list = kwargs.get("source_material_list")
                    if source_material_list is not None:
                        source_material_row = next(
                            (row for row in getattr(source_material_list, "rows", ())
                             if getattr(row, "mark", None) == validated.mark),
                            None,
                        )
                    if source_material_row is not None:
                        source_mass_kg = getattr(
                            source_material_row, "source_weight_kg", None)
                        source_area_m2 = getattr(
                            source_material_row, "area_m2", None)

                    generate_component_plate_detail_pdf(
                        plate_solid,
                        part_path,
                        mark=validated.mark,
                        section=validated.section,
                        length_mm=validated.length_mm,
                        quantity=member.quantity,
                        material=kwargs.get("material") or validated.material,
                        revision=kwargs.get("revision", "A"),
                        date=kwargs.get("date"),
                        # The package's single-part identity (7AG/7AS) is FAB-<mark>; the
                        # component path's COMP- default is left unchanged for its other callers.
                        drawing_number=f"FAB-{validated.mark}",
                        no_holes_confirmed=no_holes,
                        extra_info_lines=outline_lines,
                        source_refs=source_refs,
                        source_material_row=source_material_row,
                    )

                    # The verification expectation is MEASURED from the same reviewed plate
                    # solid/holes that produced the artifact, never typed from the source.
                    bounds = plate_solid.BoundingBox()
                    plate_dimensions = (
                        float(bounds.xlen), float(bounds.ylen), float(bounds.zlen))
                    holes = tuple(getattr(geometry, "holes", ()) or ())
                    groups: dict[float, int] = {}
                    for hole in holes:
                        diameter = round(float(hole.diameter), 6)
                        groups[diameter] = groups.get(diameter, 0) + 1
                    hole_groups = tuple(
                        (count, diameter) for diameter, count in sorted(groups.items()))
                    # ONE classification decides whether a chain is drawn at all. The shape
                    # must match the HOLE COUNT, so a diagonal pair or an L-shaped set is
                    # UNSUPPORTED and gets no chain (and no pattern expectation).
                    layout = hole_layout.classify_centres(
                        [(float(hole.center[0]), float(hole.center[1])) for hole in holes])
                    if not no_holes and layout.kind == hole_layout.SINGLE_HOLE:
                        # A single reviewed hole has a measured location, not a chain.
                        single_hole_centre = layout.centres[0]
                    elif not no_holes and layout.supported:
                        chain_values = hole_layout.chain_values(
                            layout, extent_x=bounds.xlen, extent_y=bounds.ylen)
                    plate_detail_required = True
                    # M6 — the connection-scoped identity of this plate component. The
                    # mark alone is not identity; PL008/PL032 recur across connections.
                    plate_identity = (connection_id, validated.mark)
                else:
                    # Imported on USE, so the module's import surface stays the connection
                    # dispatch's unless single-part sheets are explicitly requested.
                    from app.drawing_generator.interface import (
                        generate_placed_member_fabrication_drawing_pdf,
                    )
                    # STAGE 51K5 — a reviewed part sheet prints the SAME source identity
                    # the connection sheet does, so 7AQ can bind it to the server-recorded
                    # source document hash. Only a hash the review actually holds is
                    # supplied; with none, the member's own preserved refs stay unchanged.
                    identity = dict(single_part_source_identity or {})
                    generic_hash = (
                        identity.get("document_sha256")
                        or kwargs.get("source_document_sha256"))
                    generic_refs = None
                    if generic_hash is not None:
                        generic_refs = ({
                            "drawing_id": (
                                identity.get("drawing_id")
                                or kwargs.get("source_drawing_id")),
                            "drawing_number": identity.get("drawing_number"),
                            "revision": (
                                identity.get("revision")
                                or kwargs.get("revision")),
                            "page": identity.get("page"),
                            "document_sha256": generic_hash,
                        },)
                    generate_placed_member_fabrication_drawing_pdf(
                        member,
                        part_path,
                        material=kwargs.get("material"),
                        revision=kwargs.get("revision", "A"),
                        date=kwargs.get("date"),
                        source_refs=generic_refs,
                    )
            except Exception as error:  # noqa: BLE001 — recorded per member, never invented
                errors.append(f"{mark}: {type(error).__name__}: {error}")
            else:
                generated.append(part_path)
                single_part_expectations.append(SinglePartArtifactExpectation(
                    path=part_path,
                    piece_mark=validated.mark,
                    section=validated.section,
                    length_mm=validated.length_mm,
                    quantity=member.quantity,
                    plate_detail_required=plate_detail_required,
                    plate_identity=plate_identity,
                    plate_holes_not_stated=plate_holes_not_stated,
                    plate_incomplete_notes=plate_incomplete_notes,
                    plate_outline=plate_outline,
                    plate_outline_reviewed=plate_outline_reviewed,
                    plate_outline_annotation=plate_outline_annotation,
                    plate_dimensions_mm=plate_dimensions,
                    hole_groups=hole_groups,
                    single_hole_centre_mm=single_hole_centre,
                    no_holes=no_holes,
                    member_hole_detail_required=member_hole_detail_required,
                    member_face=member_face,
                    member_datum_end=member_datum_end,
                    member_hole_centres_mm=member_hole_centres,
                    member_hole_provenance=member_hole_provenance,
                    member_hole_consistency_status=member_hole_consistency_status,
                    chain_values_mm=chain_values,
                    source_references=source_references,
                    source_document_sha256=source_document_sha256,
                    source_mass_kg=source_mass_kg,
                    source_area_m2=source_area_m2,
                    member_id=getattr(validated, "member_id", None),
                    section_decision_binding=(
                        dict(validated.section_decision_binding)
                        if isinstance(
                            getattr(validated, "section_decision_binding", None), Mapping)
                        else None),
                ))

    if errors:
        return _failed_result(
            gate_result, formats, tuple(generated), "; ".join(errors),
            pipeline_result.catalogue_version,
            pipeline_result.reference_identity,
        )
    return DrawingDispatchResult(
        connection_id=gate_result.connection_id,
        decision=gate_result.decision,
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=formats,
        generated_files=tuple(generated),
        generation_error=None,
        catalogue_version=pipeline_result.catalogue_version,
        reference_identity=pipeline_result.reference_identity,
        single_part_expectations=tuple(single_part_expectations),
    )


def dispatch_project_fabrication_drawings(
    project_gate_result: ProjectFabricationOutputGateResult,
    pipeline_results: Mapping[str, AutomationPipelineResult],
    output_dir: str | Path,
    *,
    requested_formats: Sequence[str] = (DRAWING_FORMAT_PDF,),
    drawing_entry: Callable[..., Path] = generate_fabrication_drawing_from_reviewed_assembly,
    multi_member_drawing_entry: Callable[..., Path] = generate_fabrication_drawing_from_reviewed_multi_member_assembly,
    pdf_kwargs: Mapping[str, object] | None = None,
) -> ProjectDrawingDispatchResult:
    """
    Executes the accepted project-level 7AE permission: dispatches each
    connection through the single-connection rule using the genuine
    per-connection 7AE outcome (project_gate_result.connection_results)
    and the genuine underlying pipeline result.

    `pipeline_results` must align one-to-one with the project gate's
    connection_results by review_package_id (anything else raises) —
    one connection's evidence is never applied to another. Every input
    connection has exactly one outcome; AUTO connections generate their
    own outputs while REVIEW/CONFIRM connections stay blocked, and the
    counts are derived from the outcomes, never asserted.
    """
    if not isinstance(project_gate_result, ProjectFabricationOutputGateResult):
        raise TypeError(
            f"project_gate_result must be the genuine ProjectFabricationOutputGateResult (got "
            f"{type(project_gate_result).__name__})."
        )
    if not isinstance(pipeline_results, Mapping):
        raise TypeError(f"pipeline_results must be a mapping of review_package_id -> "
                        f"AutomationPipelineResult (got {type(pipeline_results).__name__}).")
    expected_ids = [outcome.review_package_id for outcome in project_gate_result.connection_results]
    if sorted(pipeline_results) != sorted(expected_ids):
        raise ValueError(
            "pipeline_results must align one-to-one with the project gate's connection_results "
            "by review_package_id; a connection's dispatch never uses another connection's "
            "pipeline evidence."
        )

    outcomes = tuple(
        ProjectConnectionDrawingOutcome(
            review_package_id=outcome.review_package_id,
            submission_index=outcome.submission_index,
            source_identity=outcome.source_identity,
            dispatch_result=dispatch_fabrication_drawing(
                outcome.gate_result,
                pipeline_results[outcome.review_package_id],
                output_dir,
                requested_formats=requested_formats,
                drawing_entry=drawing_entry,
                multi_member_drawing_entry=multi_member_drawing_entry,
                pdf_kwargs=pdf_kwargs,
            ),
        )
        for outcome in project_gate_result.connection_results
    )

    total = len(outcomes)
    generated_count = len([o for o in outcomes if o.dispatch_result.output_status == OUTPUT_STATUS_GENERATED])
    blocked_review_count = len([o for o in outcomes if o.dispatch_result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW])
    blocked_confirmation_count = len([
        o for o in outcomes if o.dispatch_result.output_status == OUTPUT_STATUS_BLOCKED_CONFIRMATION
    ])
    generation_failed_count = len([
        o for o in outcomes if o.dispatch_result.output_status == OUTPUT_STATUS_GENERATION_FAILED
    ])

    lines = [
        f"connections_total = {total}",
        f"generated_count = {generated_count}",
        f"blocked_review_count = {blocked_review_count}",
        f"blocked_confirmation_count = {blocked_confirmation_count}",
        f"generation_failed_count = {generation_failed_count}",
        PROJECT_DISPATCH_SCOPE_STATEMENT,
    ]
    for outcome in outcomes:
        lines.append(
            f"{outcome.review_package_id}: {outcome.dispatch_result.output_status} — "
            + (
                ", ".join(str(path.name) for path in outcome.dispatch_result.generated_files)
                if outcome.dispatch_result.generated_files else "no files"
            )
        )

    return ProjectDrawingDispatchResult(
        project_id=project_gate_result.project_id,
        connections_total=total,
        generated_count=generated_count,
        blocked_review_count=blocked_review_count,
        blocked_confirmation_count=blocked_confirmation_count,
        generation_failed_count=generation_failed_count,
        connection_outputs=outcomes,
        summary=tuple(lines),
    )


# ======================================================================================
# M8B — dispatch ONE reviewed placement assembly.
# ======================================================================================
DECISION_REVIEWED_PLACEMENT = "REVIEWED_PLACEMENT"


def dispatch_reviewed_placement_drawing(
    assembly,
    output_dir: str | Path,
    *,
    drawing_entry=None,
    pdf_kwargs: Mapping | None = None,
) -> DrawingDispatchResult:
    """Write one `<assembly>-assembly.pdf` from a validated placement assembly.

    Deliberately separate from `dispatch_fabrication_drawing`: that function's type gate
    exists so only a genuine pipeline's reviewed CONNECTION assembly reaches a connection
    generator. A placement assembly has no AutomationPipelineResult and must not be routed
    through a connection path. All failures are recorded, never swallowed or retried.
    """
    from app.drawing_generator.interface import (
        generate_reviewed_placement_assembly_drawing_pdf,
    )

    entry = drawing_entry or generate_reviewed_placement_assembly_drawing_pdf
    assembly_id = getattr(assembly, "assembly_id", None)

    def failed(message: str) -> DrawingDispatchResult:
        return DrawingDispatchResult(
            connection_id=assembly_id if isinstance(assembly_id, str) else None,
            decision=DECISION_REVIEWED_PLACEMENT,
            output_status=OUTPUT_STATUS_GENERATION_FAILED,
            requested_formats=(DRAWING_FORMAT_PDF,),
            generated_files=(),
            generation_error=message,
        )

    if not getattr(assembly, "complete", False):
        problems = tuple(getattr(assembly, "problems", ()) or ())
        return failed(
            "the reviewed placement assembly is not complete; nothing was drawn"
            + (": " + "; ".join(problems) if problems else "."))
    if not isinstance(assembly_id, str) or not is_safe_connection_identifier(assembly_id):
        return failed(
            f"the assembly identity {assembly_id!r} is not one safe filename segment; "
            "dispatch refuses to turn it into a path.")

    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return failed("the output directory could not be created; nothing was generated.")

    output_path = output_dir / f"{assembly_id}-assembly.pdf"
    try:
        if not output_path.resolve().is_relative_to(output_dir.resolve()):
            return failed(
                f"the assembly artifact path for {assembly_id!r} resolves outside its "
                "workspace; nothing was written")
        entry(assembly, output_path, **dict(pdf_kwargs or {}))
        if not output_path.exists():
            raise FileNotFoundError(
                f"the drawing entry returned without writing {output_path.name}")
    except Exception as error:  # noqa: BLE001 — every failure is recorded, never swallowed
        return failed(f"{type(error).__name__}: {error}")
    return DrawingDispatchResult(
        connection_id=assembly_id,
        decision=DECISION_REVIEWED_PLACEMENT,
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=(DRAWING_FORMAT_PDF,),
        generated_files=(output_path,),
        generation_error=None,
        artifact_sha256=_sha256_path(output_path),
    )


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
