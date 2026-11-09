"""
Fabrication drawing generator (Slice C).

IMPORTANT DISTINCTION: this is NOT app/report/pdf_generator.py. That
module produces a data report — tables, schedules, a cover page. This
module produces an actual technical drawing: a dimensioned elevation
view, a cross-section view, and a title block, output as a real DXF
file. It consumes 3D geometry from cad_engine (a GeneratedMemberGeometry),
never raw engineering data and never the original PDF.

MILESTONE 1: one sheet for one unconnected straight member — proving
the geometry -> DXF pipeline end to end.

MILESTONE 2: if the member's geometry carries a connection (only
END_PLATE exists yet — see app/cad_engine/connections.py), the DXF
sheet also gets an end-plate view (plate outline + hole circles, read
from the actual solid) and shows the plate edge-on in the elevation.
Still no welds, no bolt solids, no other connection types.

MILESTONE 3: a second, independent output format — a PDF fabrication
drawing (app/drawing_generator/pdf_builder.py), including an
END_PLATE connection view where present. This is NOT a replacement
for the DXF path, and NOT app/report/pdf_generator.py's data report —
see pdf_builder.py's module docstring for the distinction. No API
endpoint calls either drawing path yet.

MILESTONE 3.1 (current addition): generate_fabrication_drawing_pdf
gained three optional keyword arguments — `material`, `revision`,
`date` — purely presentational title-block fields (see
pdf_builder.DrawingMetadata). None of them are geometry:
GeneratedMemberGeometry has no material field, so `material` defaults
to None and renders as "NOT SPECIFIED" unless the caller supplies one
explicitly — never invented from anywhere.

MILESTONE 7T (current addition): a third top-level builder,
generate_connection_fabrication_drawing_pdf(), for a reviewed
two-member connection (app.cad_engine.reviewed_connection_assembly.
ReviewedTwoMemberConnectionAssembly) rather than a single
GeneratedMemberGeometry — see pdf_builder.build_connection_pdf()'s own
MILESTONE 7T note for how it renders both members and the actual
generated connection geometry (never Member A alone, which was 7S's
documented, temporary limitation). Reuses _validate_geometry_for_drawing()
unchanged, applied once per member — the identical fail-loudly
precondition check the single-member path already enforces, never
duplicated into a second rule.

MILESTONE 7AV: a fourth top-level builder,
generate_multi_member_connection_fabrication_drawing_pdf(), for a
reviewed 3+-member connection (app.cad_engine.multi_member_connection.
ReviewedMultiMemberConnectionAssembly) — the two-member entry above
is left COMPLETELY unchanged. It applies the same existing
_validate_geometry_for_drawing() precondition check to EVERY member's
own geometry, then renders every member (one elevation rectangle and
one title-block row each — see pdf_builder's MILESTONE 7AV note).
The >26-member label-vocabulary boundary is enforced inside
pdf_builder.build_multi_member_connection_pdf(), where the labels are
actually drawn.

INTERFACE CHANGES FROM THE ORIGINAL STUB, AND WHY:
- The placeholder signature was `generate_fabrication_drawings(geometry)`
  with no type hint, matching cad_engine's single GeneratedMemberGeometry
  output — that part is unchanged. `output_path`, `quantity`, and `status`
  were added because a title block needs quantity/status, and neither
  GeneratedMemberGeometry nor ValidatedSteelMember carries them (they're
  drawing metadata, not CAD geometry or extracted engineering data).
- `generate_fabrication_drawing_pdf` is a new, separate function with the
  same shape, for the new PDF output path. The precondition checks were
  factored into `_validate_geometry_for_drawing()` so both formats enforce
  the identical "fail loudly on missing/invalid geometry" rule from one
  place, rather than duplicating it.
"""
import datetime as _datetime
import math
import re
from collections.abc import Mapping
from pathlib import Path

from app.cad_engine import drawing_contracts
from app.cad_engine.weld_requirements import WeldRequirement, validate_weld_requirement
from app.drawing_generator import dxf_builder, pdf_builder
from app.drawing_generator.errors import DrawingValidationError

__all__ = [
    "DrawingValidationError", "generate_fabrication_drawings", "generate_fabrication_drawing_pdf",
    "generate_placed_member_fabrication_drawing_pdf",
    "generate_connection_fabrication_drawing_pdf",
    "generate_multi_member_connection_fabrication_drawing_pdf",
]


def _validate_geometry_for_drawing(geometry, quantity: int) -> None:
    """
    Fails clearly (DrawingValidationError) on missing/invalid
    geometry, rather than producing an empty or misleading drawing —
    matching this project's validation philosophy throughout
    (see app/validation/rules.py, app/cad_engine/interface.py). Shared
    by both the DXF and PDF drawing paths.
    """
    if geometry is None:
        raise DrawingValidationError("No geometry supplied — cannot generate a drawing from nothing.")
    if getattr(geometry, "solid", None) is None:
        raise DrawingValidationError(
            "Supplied geometry has no CAD solid (geometry.solid is None). A fabrication "
            "drawing is a 2D projection of a real solid — it cannot be produced without one."
        )
    if not getattr(geometry, "mark", None):
        raise DrawingValidationError("Supplied geometry has no member mark.")
    if not getattr(geometry, "section_name", None):
        raise DrawingValidationError("Supplied geometry has no section name.")
    length_mm = getattr(geometry, "length_mm", None)
    if length_mm is None or length_mm <= 0:
        raise DrawingValidationError(
            f"Supplied geometry has an invalid length_mm ({length_mm!r}). A drawing "
            "requires an explicit, positive length — it is never inferred or defaulted."
        )
    if quantity <= 0:
        raise DrawingValidationError(f"Quantity must be positive, got {quantity!r}.")


def generate_fabrication_drawings(
    geometry,
    output_path: str | Path,
    *,
    quantity: int = 1,
    status: str = "TEST",
) -> Path:
    """
    Builds a single-member fabrication drawing (elevation + cross
    section + title block) from a GeneratedMemberGeometry and saves
    it as a real DXF file at output_path.
    """
    _validate_geometry_for_drawing(geometry, quantity)

    doc = dxf_builder.build_drawing(geometry, quantity, status)

    output_path = Path(output_path)
    doc.saveas(output_path)
    return output_path


def generate_fabrication_drawing_pdf(
    geometry,
    output_path: str | Path,
    *,
    quantity: int = 1,
    status: str | None = None,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    section_properties: dict | None = None,
    source_references: tuple[str, ...] | None = None,
    source_document_sha256: str | None = None,
    pilot_marking: str | None = None,
) -> Path:
    """
    Builds a single-member fabrication drawing PDF (bordered A3
    landscape sheet: elevation, cross section, end-plate view when
    present, and a structured title block) from a
    GeneratedMemberGeometry, and saves it at output_path.

    `material`, `revision`, `date` are presentation-only title-block
    fields — see pdf_builder.DrawingMetadata. `date` defaults to
    today; pass an explicit date for deterministic output (e.g. in
    tests). `status` is optional and never defaulted (MILESTONE 7AW):
    None draws no STATUS cell at all, so the drawing never implies an
    approval state that was never recorded.

    `section_properties`, when supplied, is the matched catalogue row the member's section resolved
    to (the same row a ValidatedSteelMember carries). It is the ONLY source of the shop material
    list's weight: with it, the sheet gains a SHOP MATERIAL LIST whose unit weight comes from the
    row's own `weight_per_metre` (kg/m); without it no list is drawn and nothing is invented. A row
    whose unit weight is present but malformed is refused, never rendered as a plausible number.
    """
    _validate_geometry_for_drawing(geometry, quantity)

    pdf_bytes = pdf_builder.build_pdf(
        geometry, quantity, status, material=material, revision=revision, date=date,
        section_properties=section_properties, source_references=source_references,
        source_document_sha256=source_document_sha256,
        pilot_marking=pilot_marking,
    )

    output_path = Path(output_path)
    output_path.write_bytes(pdf_bytes)
    return output_path


_SOURCE_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def source_references_from_refs(source_refs) -> tuple[str, ...]:
    """Deterministic display references from preserved source_refs; never invented.

    A reference contributes only the fields it actually states: drawing id, drawing
    number, revision and/or page. Values are deduplicated in their recorded order.
    """
    references: list[str] = []
    for reference in source_refs or ():
        if not isinstance(reference, Mapping):
            continue
        drawing = reference.get("drawing_id")
        drawing_number = reference.get("drawing_number")
        revision = reference.get("revision")
        page = reference.get("page")
        parts: list[str] = []
        if isinstance(drawing, str) and drawing.strip():
            parts.append(drawing.strip())
        if isinstance(drawing_number, str) and drawing_number.strip():
            parts.append(f"drawing {drawing_number.strip()}")
        if isinstance(revision, str) and revision.strip():
            parts.append(f"rev {revision.strip()}")
        if page is not None:
            parts.append(f"page {page}")
        text = " ".join(parts)
        if text and text not in references:
            references.append(text)
    return tuple(references)


def source_document_sha256_from_refs(source_refs) -> str | None:
    """The ONE exact verified hash the refs state, or None.

    A malformed value is ignored, and two disagreeing hashes are ambiguous and contribute
    nothing — a hash is never repaired, guessed or averaged.
    """
    hashes: set[str] = set()
    for reference in source_refs or ():
        if not isinstance(reference, Mapping):
            continue
        value = reference.get("document_sha256")
        if value is None:
            value = reference.get("source_document_sha256")
        if isinstance(value, str) and _SOURCE_SHA256.fullmatch(value.lower()):
            hashes.add(value.lower())
    return next(iter(hashes)) if len(hashes) == 1 else None


def validated_source_references(validated) -> tuple[str, ...]:
    """The member's OWN preserved source references, as title-block display text."""
    return source_references_from_refs(getattr(validated, "source_refs", ()) or ())


def generate_placed_member_fabrication_drawing_pdf(
    placed_member,
    output_path: str | Path,
    *,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    source_refs: tuple | None = None,
    pilot_marking: str | None = None,
) -> Path:
    """One single-part sheet for one `PlacedMember`, from its VALIDATED member.

    The sheet is generated from the LOCAL-FRAME geometry regenerated deterministically by
    `generate_geometry(placed_member.validated_member)` — never from the placed/project-space
    solid and never by inverse-transforming it. Piece mark, section, length, material and the
    persisted quantity come from the preserved member data; the section catalogue row supplies
    the material list's weight.

    The persisted quantity is REQUIRED and is used verbatim. None, zero, a bool, a float or any
    other non-positive/non-integer value REFUSES generation — it is never silently defaulted to
    1. A `PlacedMember` that carries no validated member is refused for the same reason: its
    local geometry cannot be stated.

    SOURCE REFERENCES: the member's OWN preserved `source_refs` are rendered in the existing
    title block as SOURCE — one deterministic line, e.g. `SELBY-C1136 page 5`. They are read
    from `validated_member.source_refs`, never parsed from the generated PDF. When the member
    carries none, the sheet states `SOURCE NOT RECORDED`; nothing is invented.

    `pilot_marking`, when supplied, is drawn as a prominent banner on the member
    sheet itself, so a review-package warning survives individual distribution.
    It is presentation only and never an approval status.
    """
    from app.cad_engine.assembly import PlacedMember
    from app.cad_engine.interface import generate_geometry

    if not isinstance(placed_member, PlacedMember):
        raise DrawingValidationError(
            f"a single-part sheet requires a PlacedMember (got {type(placed_member).__name__}).")
    validated = placed_member.validated_member
    if validated is None:
        raise DrawingValidationError(
            "this PlacedMember carries no validated member, so its local-frame geometry "
            "cannot be regenerated; no sheet is produced and no geometry is inferred.")

    quantity = placed_member.quantity
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise DrawingValidationError(
            f"the persisted member quantity is {quantity!r}; a single-part fabrication sheet "
            "requires an explicit positive whole number, and it is never defaulted to 1.")

    local_geometry = generate_geometry(validated)

    # The member's OWN preserved source references, in their recorded order, deduplicated.
    # A reference that cannot be described contributes nothing; if none can, the sheet says
    # SOURCE NOT RECORDED rather than inventing a drawing or page.
    #
    # STAGE 51K5 — a caller that holds the reviewed source identity may supply its refs
    # explicitly. That is how a reviewed part sheet prints the SAME document hash the
    # server recorded; absent refs keep the member's own preserved references unchanged.
    if source_refs is None:
        source_references = validated_source_references(validated)
        source_document_sha256 = None
    else:
        source_references = source_references_from_refs(source_refs)
        source_document_sha256 = source_document_sha256_from_refs(source_refs)

    resolved_material = material if material is not None else (validated.material or None)
    return generate_fabrication_drawing_pdf(
        local_geometry,
        output_path,
        quantity=quantity,
        # No status: the sheet never implies an approval state nobody recorded.
        status=None,
        material=resolved_material,
        revision=revision,
        date=date,
        section_properties=validated.section_properties,
        source_references=source_references,
        source_document_sha256=source_document_sha256,
        pilot_marking=pilot_marking,
    )


def _measured_plate_holes(plate_solid):
    """The hole voids, read off the plate SOLID's own face — measured, never from a spec.

    A plate's flat face carries one inner wire per hole, so this both counts the holes and
    measures each one's centre and diameter. A wire that is not a circle is refused rather
    than approximated, and a plate with no holes is refused here: a component detail whose
    holes were invented would be worse than no drawing.
    """
    from app.cad_engine.interface import GeneratedHole

    faces = [face for face in plate_solid.Faces()
             if abs(face.normalAt().z - 1.0) < 1e-9]
    if len(faces) != 1:
        raise DrawingValidationError(
            f"A component plate requires exactly one outward face on its thickness axis "
            f"(found {len(faces)}); this is not a plate this entry point can draw."
        )
    holes = []
    for index, wire in enumerate(faces[0].innerWires(), start=1):
        centre = wire.Center()
        # CIRCULARITY IS READ FROM THE GEOMETRY, NOT FROM A BOUNDING BOX. A void's wire must BE
        # one circular edge: a square's four LINE edges and a rectangle's cannot pass, and neither
        # can an equal-sided bounding box, which a square shares with a circle. The radius then
        # comes off that edge, so the diameter is the circle's own, never a box's extent.
        edges = list(wire.Edges())
        if len(edges) != 1 or edges[0].geomType() != "CIRCLE":
            raise DrawingValidationError(
                f"Component hole {index} is not a single circular edge "
                f"({len(edges)} edge(s), {[str(edge.geomType()) for edge in edges]}); a "
                "non-circular void is never drawn as a hole."
            )
        try:
            diameter = float(edges[0].radius()) * 2.0
        except Exception as error:  # noqa: BLE001 — a CIRCLE that will not reduce IS a refusal
            raise DrawingValidationError(
                f"Component hole {index}'s circularity could not be established ({error}); a void "
                "whose shape is not proven is never drawn as a hole."
            ) from error
        if diameter <= 0 or not math.isfinite(diameter):
            raise DrawingValidationError(
                f"Component hole {index} measures a non-positive or non-finite diameter "
                f"({diameter!r}); the geometry is inconsistent and is not drawn."
            )
        holes.append(GeneratedHole(hole_id=f"hole-{index}",
                                   center=(centre.x, centre.y, 0.0), diameter=diameter))
    if not holes:
        raise DrawingValidationError(
            "The supplied plate solid contains no hole voids; a hole-less plate is not drawn by "
            "this entry point, and none is invented for it."
        )
    return tuple(sorted(holes, key=lambda hole: (round(hole.center[0], 6),
                                                 round(hole.center[1], 6))))


def _measured_plate_outline(plate_solid):
    """The plate's OUTER outline, read off its own top face — or None for a plain rectangle.

    A cut plate's top face is one planar face with a single outer wire of more than four
    edges. The edges are chained by their own endpoints, so the returned order is the actual
    boundary (a non-convex notch cannot be reconstructed by sorting vertices by angle). A
    rectangle (four edges) returns None so every existing sheet keeps the byte-identical
    `c.rect` path.
    """
    # A bounds-only component (the M6 additional-plate path) has no topology: it is a plain
    # rectangle by construction, so there is no outline to measure.
    if not callable(getattr(plate_solid, "Faces", None)):
        return None
    faces = [face for face in plate_solid.Faces()
             if abs(face.normalAt().z - 1.0) < 1e-9]
    if len(faces) != 1:
        return None
    edges = list(faces[0].outerWire().Edges())
    if len(edges) <= 4:
        return None
    tolerance = 1e-6

    def same(left, right):
        return (abs(left.x - right.x) <= tolerance
                and abs(left.y - right.y) <= tolerance)

    first = edges.pop(0)
    start = first.startPoint()
    current = first.endPoint()
    ordered = [(start.x, start.y), (current.x, current.y)]
    remaining = edges
    while remaining:
        for index, edge in enumerate(remaining):
            edge_start, edge_end = edge.startPoint(), edge.endPoint()
            if same(edge_start, current):
                next_point = edge_end
            elif same(edge_end, current):
                next_point = edge_start
            else:
                continue
            remaining.pop(index)
            break
        else:
            return None  # not one closed chain; never approximated
        if same(next_point, start):
            break
        ordered.append((next_point.x, next_point.y))
        current = next_point
    return tuple(ordered) if len(ordered) > 4 else None


def _weld_requirement_note(requirement: WeldRequirement) -> str:
    """The ONE line that states a validated weld requirement, and nothing about where it is.

    Built only from the requirement's own fields, through the SHARED output grammar; it says what
    the source requires (type, size, treatment) and states plainly that the weld is NOT located.
    It carries no location, length, extent or joint — `WeldRequirement` has no such field.
    """
    return drawing_contracts.format_general_weld_note(
        weld_type=requirement.weld_type,
        size_mm=requirement.size_mm,
        all_round=requirement.all_round,
        default_scope=requirement.default_scope,
    )


def generate_component_plate_detail_pdf(
    plate_solid,
    output_path: str | Path,
    *,
    mark: str,
    section: str,
    length_mm: float,
    quantity: int = 1,
    quantity_label: str | None = None,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    drawing_number: str | None = None,
    general_notes=(),
    general_notes_source: str | None = None,
    weld_requirement: WeldRequirement | None = None,
    incomplete_notes=None,
    incomplete_source: str | None = None,
    no_holes_confirmed: bool = False,
    detail_title: str | None = None,
    dimension_label: str = "PLATE",
    extra_info_lines: tuple[str, ...] = (),
    source_refs=None,
    source_material_row=None,
    demonstrator_note: str | None = None,
    warning_banner: str | None = None,
) -> Path:
    """A COMPONENT-LEVEL detail sheet for one plate and the holes it actually contains.

    This is NOT a member drawing and NOT an approved fabrication drawing: the caller supplies a
    plate solid (built by the existing plate/hole geometry — see
    `app.cad_engine.connections.build_end_plate_with_holes`), and every dimension drawn comes
    from that solid's own bounding box and its own faces. There is no carrier member, no
    connection object and no weld anywhere on this path, and the sheet says so.

    The bounds and the holes are MEASURED here, so the drawing cannot disagree with the
    geometry, and an incomplete or nonsense solid is refused rather than filled in.

    `general_notes` / `general_notes_source` are OPTIONAL source evidence, drawn as a
    source-attributed notes block (the same mechanism the connection sheet uses). When a
    `weld_requirement` is supplied it is VALIDATED with `validate_weld_requirement` first — an
    invalid or unattributed requirement is refused, never displayed — and turned into one
    requirement line, so a source's weld requirement reaches the sheet as a stated REQUIREMENT
    without any weld being located, sized on the sheet, or drawn.

    `incomplete_notes` / `incomplete_source` are the one exception to "a plate needs holes": a
    plate whose hole geometry is NOT established is drawn WITHOUT holes, under an INCOMPLETE
    heading, one line per reason. The plate's own measured outline and dimensions are still drawn
    — only the holes, and any claim about them, are withheld.

    `no_holes_confirmed=True` is the DISTINCT explicit reviewed state: the plate is verified to
    contain no hole voids and is drawn under a NO-HOLE heading with `HOLES: NONE (REVIEWED
    NO_HOLES)`. It is never inferred from a missing measurement; it cannot be combined with
    `incomplete_notes`, and a plate solid that actually contains hole voids is refused.

    `source_refs`, when supplied, are the member's OWN preserved source references. A
    reference may state `drawing_id`, `drawing_number`, `revision`, `page` and/or an exact
    `document_sha256`; only stated fields are rendered. The title block prints a SOURCE row
    (identity + source-stated mass/area, when supplied) and, when exactly one valid hash is
    present, a SOURCE SHA-256 cell. Nothing is derived from the plate or invented. None
    draws no SOURCE row; an explicit empty sequence draws SOURCE NOT RECORDED.

    `source_material_row`, when supplied, must be the source material-list row for THIS
    mark. Its `source_weight_kg` and `area_m2` are printed as SOURCE MASS / SOURCE AREA —
    never the catalogue comparison value. A row for another mark is refused.
    """
    if not isinstance(mark, str) or not mark.strip():
        raise DrawingValidationError("A component plate drawing requires a member mark.")
    if not isinstance(section, str) or not section.strip():
        raise DrawingValidationError("A component plate drawing requires a section designation.")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        raise DrawingValidationError(f"Quantity must be a positive whole number (got {quantity!r}).")
    if quantity_label is not None and (
            not isinstance(quantity_label, str) or not quantity_label.strip()):
        raise DrawingValidationError(
            f"quantity_label must be a non-empty string or absent (got {quantity_label!r}); "
            "an unknown quantity is never silently defaulted in the title block.")
    if warning_banner is not None and (
            not isinstance(warning_banner, str) or not warning_banner.strip()):
        raise DrawingValidationError(
            f"warning_banner must be a non-empty string or absent (got {warning_banner!r}).")
    # The member drawing's own length rule, applied unchanged: a drawing needs an explicit,
    # positive length, and none is ever inferred. (`_validate_geometry_for_drawing` itself is
    # not reused here because it also demands a member SOLID, which a plate component is not.)
    if not isinstance(length_mm, (int, float)) or isinstance(length_mm, bool) \
            or not math.isfinite(length_mm) or length_mm <= 0:
        raise DrawingValidationError(
            f"A component plate drawing requires an explicit, positive length "
            f"(got {length_mm!r}); it is never inferred or defaulted."
        )

    bounds = plate_solid.BoundingBox()
    if min(bounds.xlen, bounds.ylen, bounds.zlen) <= 0 or not all(
            math.isfinite(v) for v in (bounds.xlen, bounds.ylen, bounds.zlen)):
        raise DrawingValidationError(
            f"The plate solid's own bounding box is not a positive, finite volume "
            f"({bounds.xlen} x {bounds.ylen} x {bounds.zlen}); no dimension is invented for it."
        )

    if no_holes_confirmed and incomplete_notes is not None:
        raise DrawingValidationError(
            "A component plate cannot be both explicitly reviewed as NO_HOLES and marked "
            "incomplete; the two statements contradict each other."
        )

    # A plate whose holes are NOT established is drawn without any: `incomplete_notes` says why,
    # and the sheet states it. Holes are otherwise MEASURED from the solid, and never invented.
    # An explicitly reviewed NO_HOLES plate is the third state: its solid must genuinely have
    # no hole voids, and the sheet states the reviewed absence.
    if no_holes_confirmed:
        face = plate_solid.faces("<Z")
        if face.innerWires():
            raise DrawingValidationError(
                "The plate was explicitly reviewed as NO_HOLES, but its generated solid "
                "contains hole voids; the reviewed state and the geometry disagree, and the "
                "drawing is refused rather than misstated."
            )
        holes = ()
    elif incomplete_notes is None:
        holes = _measured_plate_holes(plate_solid)
        for hole in holes:
            x, y, _z = hole.center
            if not (0 < x < bounds.xlen and 0 < y < bounds.ylen):
                raise DrawingValidationError(
                    f"Measured hole centre ({x:g}, {y:g}) lies outside the plate "
                    f"({bounds.xlen:g} x {bounds.ylen:g}); the geometry is inconsistent and is not "
                    "corrected here."
                )
    else:
        holes = ()

    # A supplied weld requirement is VALIDATED here, before it can become a note on the sheet —
    # an invalid or unattributed requirement is refused rather than displayed as an engineering
    # fact. Its single requirement line is prepended to any caller-supplied source notes, and its
    # own attribution is used only when the caller named none.
    notes = tuple(general_notes or ())
    notes_source = general_notes_source
    if weld_requirement is not None:
        validate_weld_requirement(
            weld_type=weld_requirement.weld_type,
            size_mm=weld_requirement.size_mm,
            all_round=weld_requirement.all_round,
            default_scope=weld_requirement.default_scope,
            source_drawing=weld_requirement.source_drawing,
            source_page=weld_requirement.source_page,
            source_notes_block=weld_requirement.source_notes_block,
        )
        notes = (_weld_requirement_note(weld_requirement), *notes)
        if notes_source is None:
            notes_source = (weld_requirement.source_notes_block
                            or weld_requirement.source_drawing)

    source_references = (
        None if source_refs is None else source_references_from_refs(source_refs)
    )
    source_document_sha256 = (
        None if source_refs is None else source_document_sha256_from_refs(source_refs)
    )

    source_mass_kg = None
    source_area_m2 = None
    if source_material_row is not None:
        row_mark = getattr(source_material_row, "mark", None)
        if not isinstance(row_mark, str) or row_mark != mark:
            raise DrawingValidationError(
                "a source material row for another mark is never applied to this "
                f"component (row mark {row_mark!r}, component mark {mark!r})."
            )
        source_mass_kg = getattr(source_material_row, "source_weight_kg", None)
        source_area_m2 = getattr(source_material_row, "area_m2", None)
        for field_name, value in (
                ("source_weight_kg", source_mass_kg), ("area_m2", source_area_m2)):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(float(value)) or float(value) <= 0:
                raise DrawingValidationError(
                    f"The source material row's {field_name} is {value!r}; a source-stated "
                    "positive, finite value is required and is never filled in."
                )

    pdf_bytes = pdf_builder.build_component_plate_pdf(
        bounds, holes, mark=mark, section=section, length_mm=length_mm, quantity=quantity,
        quantity_label=quantity_label,
        outline=_measured_plate_outline(plate_solid),
        material=material, revision=revision, date=date, drawing_number=drawing_number,
        general_notes=notes, general_notes_source=notes_source,
        incomplete_notes=incomplete_notes, incomplete_source=incomplete_source,
        no_holes_confirmed=no_holes_confirmed,
        detail_title=detail_title,
        dimension_label=dimension_label,
        extra_info_lines=extra_info_lines,
        source_references=source_references,
        source_document_sha256=source_document_sha256,
        source_mass_kg=source_mass_kg,
        source_area_m2=source_area_m2,
        demonstrator_note=demonstrator_note,
        warning_banner=warning_banner,
    )
    output_path = Path(output_path)
    output_path.write_bytes(pdf_bytes)
    return output_path


def generate_connection_fabrication_drawing_pdf(
    assembly,
    output_path: str | Path,
    *,
    status: str | None = None,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    source_material_list=None,
    envelope_label: str | None = None,
    envelope_note: str | None = None,
    general_notes=(),
    general_notes_source: str | None = None,
    weld_requirement: WeldRequirement | None = None,
    extra_occluder_solids=(),
) -> Path:
    """
    Milestone 7T — builds a two-member connection fabrication drawing
    PDF (project-space connection elevation, connection detail view,
    and a two-member title block — see pdf_builder.build_connection_pdf())
    from a ReviewedTwoMemberConnectionAssembly, and saves it at
    output_path.

    Applies the existing _validate_geometry_for_drawing() precondition
    check to BOTH assembly.member_a.geometry and
    assembly.member_b.geometry — unchanged, never duplicated into a
    second rule.

    `status`, `material`, `revision`, `date` are the same
    presentation-only title-block fields generate_fabrication_drawing_pdf()
    already accepts — see pdf_builder.DrawingMetadata; `status` is
    optional and never defaulted (MILESTONE 7AW — None draws no STATUS
    cell). `project_id` and `source_drawing_id` (Milestone 7AR) are
    optional job-identity title-block fields: when either is None no
    project row is drawn and nothing is invented. There is no
    `quantity` parameter here: a connection drawing names two specific,
    individually marked members, not a repeated quantity of one part.

    `general_notes` / `general_notes_source` (opt-in, defaulting to none) print the SOURCE's
    own general notes verbatim in a NOTES block, attributed to the sheet they came from — for
    a requirement a real sheet states as a note rather than as a dimension. They are source
    EVIDENCE, not a model: no weld symbol, weld solid, joint, length or location is drawn or
    implied, and a note without its source is refused. Omitting them leaves every existing
    sheet exactly as it was.

    `weld_requirement` is an OPTIONAL reviewed `WeldRequirement`; it is validated first and
    prepended to the notes as a source-attributed general requirement, explicitly labelled
    NOT A LOCATED WELD. Its full line is wider than the established top-right notes slot, so
    the notes block is placed in the measured WIDE_NOTES_ORIGIN_MM band in that case only; no
    weld symbol, coordinate, length, side or face is added.

    `extra_occluder_solids` is an OPTIONAL list of additional placed solids used ONLY for the
    reviewed member-face hole visibility assessment (controlled synthetic cases). They are
    not added to the assembly, the member rows or the elevation; supplying none changes
    nothing.
    """
    _validate_geometry_for_drawing(assembly.member_a.geometry, 1)
    _validate_geometry_for_drawing(assembly.member_b.geometry, 1)

    notes = tuple(general_notes or ())
    notes_source = general_notes_source
    notes_origin = pdf_builder.NOTES_ORIGIN_MM
    if weld_requirement is not None:
        validate_weld_requirement(
            weld_type=weld_requirement.weld_type, size_mm=weld_requirement.size_mm,
            all_round=weld_requirement.all_round, default_scope=weld_requirement.default_scope,
            source_drawing=weld_requirement.source_drawing, source_page=weld_requirement.source_page,
            source_notes_block=weld_requirement.source_notes_block,
        )
        notes = (_weld_requirement_note(weld_requirement), *notes)
        if notes_source is None:
            notes_source = (weld_requirement.source_notes_block
                            or weld_requirement.source_drawing)
        notes_origin = pdf_builder.WIDE_NOTES_ORIGIN_MM

    pdf_bytes = pdf_builder.build_connection_pdf(
        assembly, status, material=material, revision=revision, date=date,
        project_id=project_id, source_drawing_id=source_drawing_id,
        source_document_sha256=source_document_sha256,
        source_material_list=source_material_list,
        envelope_label=envelope_label, envelope_note=envelope_note,
        general_notes=notes, general_notes_source=notes_source,
        notes_origin_mm=notes_origin,
        extra_occluder_solids=extra_occluder_solids,
    )

    output_path = Path(output_path)
    output_path.write_bytes(pdf_bytes)
    return output_path


def generate_multi_member_connection_fabrication_drawing_pdf(
    assembly,
    output_path: str | Path,
    *,
    status: str | None = None,
    material: str | None = None,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    project_name: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    schedule=None,
    source_material_list=None,
    relationship_panel=None,
    general_notes=(),
    general_notes_source: str | None = None,
    weld_requirement: WeldRequirement | None = None,
    extra_occluder_solids=(),
) -> Path:
    """
    Milestone 7AV — builds a multi-member (3+) connection fabrication
    drawing PDF (project-space connection elevation, connection detail
    view, and a per-member title block — see
    pdf_builder.build_multi_member_connection_pdf()) from a
    ReviewedMultiMemberConnectionAssembly, and saves it at
    output_path.

    `schedule` (Milestone 7L-O) is the assembly's own material schedule
    (`app.cad_engine.assembly_schedule.AssemblySchedule`), drawn as the
    sheet's SHOP MATERIAL LIST. It is optional and never defaulted: None
    draws no list at all, exactly as before. When supplied it must
    describe THIS assembly — the same members, no collisions, nothing
    unsettled — or the drawing is refused before anything is rendered
    (see pdf_builder._schedule_material_rows). A schedule is presentation
    only: it states what the sheet draws and carries no approval claim.

    Applies the existing _validate_geometry_for_drawing() precondition
    check to EVERY assembly member's own geometry — unchanged, never
    duplicated into a second rule; a missing or invalid member
    geometry fails the whole drawing, and no partial or subset
    drawing is ever produced.

    `status`, `material`, `revision`, `date` are the same
    presentation-only title-block fields generate_fabrication_drawing_pdf()
    already accepts — see pdf_builder.DrawingMetadata; `status` is
    optional and never defaulted (MILESTONE 7AW — None draws no STATUS
    cell). `project_id` and `source_drawing_id` (Milestone 7AR) are
    optional job-identity title-block fields: when either is None no
    project row is drawn and nothing is invented. There is no
    `quantity` parameter here, for the same reason as the two-member
    entry: a connection drawing names specific, individually marked
    members, not a repeated quantity of one part.

    `general_notes` / `general_notes_source` are opt-in source evidence. `weld_requirement`
    is an OPTIONAL reviewed `WeldRequirement`; it is validated first and prepended as a
    source-attributed general requirement, explicitly labelled NOT A LOCATED WELD. Neither
    contributes a weld symbol, coordinate, length, side or face. Supplying both a general
    notes block and a weld requirement is allowed (the weld line is prepended); supplying
    notes together with a material schedule is refused by the builder rather than combined.

    `source_material_list` is the draughtsman's own sheet material list (a
    `SourceMaterialList`). It is validated by the builder and printed in its own block with
    the source's weights and a separate catalogue comparison. It may be combined with the
    general notes (collision-checked); it may not be combined with a catalogue schedule.

    `project_name` is the SOURCE-SUPPORTED project display name. It is separate from
    `project_id`, the internal/workflow identifier; supplying it makes the title block print
    PROJECT NAME, PROJECT ID and SOURCE DRAWING in their own cells.

    `extra_occluder_solids` is an OPTIONAL list of additional placed solids used ONLY for the
    reviewed member-face hole visibility assessment (controlled synthetic cases). They are
    not added to the assembly, the member rows or the elevation; supplying none changes
    nothing.
    """
    for member in assembly.members:
        _validate_geometry_for_drawing(member.geometry, 1)

    notes = tuple(general_notes or ())
    notes_source = general_notes_source
    if weld_requirement is not None:
        validate_weld_requirement(
            weld_type=weld_requirement.weld_type, size_mm=weld_requirement.size_mm,
            all_round=weld_requirement.all_round, default_scope=weld_requirement.default_scope,
            source_drawing=weld_requirement.source_drawing, source_page=weld_requirement.source_page,
            source_notes_block=weld_requirement.source_notes_block,
        )
        notes = (_weld_requirement_note(weld_requirement), *notes)
        if notes_source is None:
            notes_source = (weld_requirement.source_notes_block
                            or weld_requirement.source_drawing)

    pdf_bytes = pdf_builder.build_multi_member_connection_pdf(
        assembly, status, material=material, revision=revision, date=date,
        project_id=project_id, project_name=project_name,
        source_drawing_id=source_drawing_id,
        source_document_sha256=source_document_sha256, schedule=schedule,
        source_material_list=source_material_list,
        relationship_panel=relationship_panel,
        general_notes=notes, general_notes_source=notes_source,
        extra_occluder_solids=extra_occluder_solids,
    )

    output_path = Path(output_path)
    output_path.write_bytes(pdf_bytes)
    return output_path


def generate_reviewed_placement_assembly_drawing_pdf(
    assembly,
    output_path: str | Path,
    *,
    revision: str = "A",
    date: _datetime.date | None = None,
    project_id: str | None = None,
    source_drawing_id: str | None = None,
    source_document_sha256: str | None = None,
    drawing_number: str | None = None,
    source_view: str = "COMPONENT PLACEMENT",
    source_citation: str | None = None,
) -> Path:
    """M8B — draw ONE reviewed component-placement assembly and write it.

    The assembly is `app.cad_engine.reviewed_placement_assembly.ReviewedPlacementAssembly`.
    Every placeable member geometry passes the SAME `_validate_geometry_for_drawing`
    precondition the connection sheets use; a missing/invalid member fails the whole sheet.
    The values printed are the reviewed records (see `placement_sheet_rows`), never
    re-derived from the artifact or the projection.
    """
    for member in assembly.members:
        _validate_geometry_for_drawing(member.geometry, 1)
    pdf_bytes = pdf_builder.build_reviewed_placement_assembly_pdf(
        assembly, revision=revision, date=date,
        project_id=project_id, source_drawing_id=source_drawing_id,
        source_document_sha256=source_document_sha256,
        drawing_number=drawing_number, source_view=source_view,
        source_citation=source_citation,
    )
    output_path = Path(output_path)
    output_path.write_bytes(pdf_bytes)
    return output_path
