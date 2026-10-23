"""M8B — A REVIEWED PLACEMENT ASSEMBLY AND ITS DRAWING/VERIFICATION CONTRACT.

WHAT THIS IS
============
The production-facing composition of M8A's component-placement records:

    reviewed AssemblyComponentPlacement records (member and plate occurrences)
        + the local geometry of each occurrence
        + the project's CURRENT coordinate frame
            |
    build_reviewed_placement_assembly()
            |
    ReviewedPlacementAssembly (applied placements + placed solids + problems=())
            |
    generate_reviewed_placement_assembly_drawing() / the dispatch and verify helpers

The assembly is only ever built from the validated `applied` projection. A missing
occurrence, an unresolved decision, a stale/foreign frame, a duplicated or ambiguous
record, a wrong kind/identity or an unsatisfied declared contact refuses the whole
assembly: no partial assembly, no default origin, no other component's transform.

WHAT IT DOES NOT CLAIM
======================
The corpus contains NO component coordinate or orientation. Every SUPPLIED transform is a
HUMAN decision (or the existing attachment-placement derivation); the drawing prints that
statement on every sheet. READY/VERIFIED is a software-readiness outcome, never
engineering approval or fabrication readiness. `SYNTHETIC_TEST_FIXTURE` placements are
for contract proofs only and are never presented as genuine source geometry.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.assembly_placement_geometry import (
    PlacedComponent,
    apply_component_placement,
    declared_contact_problems_by_occurrence,
)
from app.cad_engine.component_placements import (
    COMPONENT_KIND_MEMBER,
    AssemblyComponentPlacement,
    project_component_placements,
    rigid_kwargs,
)
from app.cad_engine.connection_identifier import is_safe_connection_identifier
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.placement import MemberPlacement

__all__ = [
    "LocalComponent",
    "ReviewedPlacementAssembly",
    "build_reviewed_placement_assembly",
    "placement_sheet_rows",
    "placement_display_label",
    "PLACEMENT_REFUSED_INCOMPLETE",
    "PLACEMENT_REFUSED_UNSAFE_ID",
]

PLACEMENT_REFUSED_INCOMPLETE = "PLACEMENT_REFUSED_INCOMPLETE"
PLACEMENT_REFUSED_UNSAFE_ID = "PLACEMENT_REFUSED_UNSAFE_ID"


@dataclasses.dataclass(frozen=True)
class LocalComponent:
    """One occurrence's LOCAL geometry and the identity it came from.

    `local_geometry` is a `GeneratedMemberGeometry` for a MEMBER (its own local solid, holes
    and section identity unchanged) or a plate solid/Workplane for a PLATE. Nothing here is
    re-derived: `validated_member` is the existing validated row, carried through verbatim.
    """
    component_id: str
    component_kind: str
    component_mark: str
    occurrence: int
    local_geometry: object
    validated_member: object | None = None
    quantity: int | None = None


@dataclasses.dataclass(frozen=True)
class ReviewedPlacementAssembly:
    """A complete, validated assembly: every applied placement and its placed solid.

    `components` are the actual placed solids. `members` are the MEMBER components in
    occurrence-qualified `PlacedMember` views (display mark `<MARK> #<n>`); the true source
    mark remains on `PlacedComponent.component_mark` and in the manifest/drawing rows.
    Repeated marks are never collapsed into one global identity.
    """
    project_id: str
    assembly_id: str
    frame_id: str
    placements: tuple[AssemblyComponentPlacement, ...]
    components: tuple[PlacedComponent, ...]
    members: tuple[PlacedMember, ...]
    known_components: Mapping[str, str]
    expected_occurrences: Mapping[str, int]
    problems: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return bool(self.components) and not self.problems

    @property
    def solids(self) -> tuple[object, ...]:
        return tuple(component.solid for component in self.components)

    @property
    def drawing_number(self) -> str:
        return f"FAB-{self.assembly_id}"


def placement_display_label(component: PlacedComponent) -> str:
    """`KIND MARK #occurrence` — the ONLY identity a repeated mark is drawn under."""
    return f"{component.component_kind} {component.component_mark} #{component.occurrence}"


def _local_for(
    local_components: Mapping[tuple[str, int], LocalComponent],
    component_id: str,
    occurrence: int,
) -> LocalComponent:
    try:
        return local_components[(component_id, occurrence)]
    except KeyError:
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_INCOMPLETE}:{component_id}#{occurrence}: no local geometry "
            "was supplied for this reviewed occurrence; nothing is defaulted or borrowed "
            "from another occurrence") from None


def build_reviewed_placement_assembly(
    placements: Sequence[AssemblyComponentPlacement],
    local_components: Mapping[tuple[str, int], LocalComponent],
    *,
    project_id: str,
    assembly_id: str,
    known_components: Mapping[str, str],
    expected_occurrences: Mapping[str, int],
    current_frame_id: str | None,
    current_frame_state: str,
) -> ReviewedPlacementAssembly:
    """Validate AND apply every reviewed placement for ONE assembly, or refuse.

    All refusal reasons are collected by `component_placement_problems`; any non-empty
    result raises with every code named. Only then are the governing SUPPLIED records
    applied, each to the local geometry of its own `(component_id, occurrence)`.
    """
    if not isinstance(expected_occurrences, Mapping):
        raise TypeError(
            "expected_occurrences is REQUIRED: the source-stated occurrence count for every "
            "known component. An absent map is not a default of one.")
    expected = dict(expected_occurrences)
    missing_expectations = sorted(set(known_components) - set(expected))
    if missing_expectations:
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_INCOMPLETE}:{assembly_id}: no source-stated occurrence "
            f"count for {missing_expectations}; an occurrence count is never defaulted")
    projection = project_component_placements(
        placements,
        known_components=known_components,
        current_frame_id=current_frame_id,
        current_frame_state=current_frame_state,
        assembly_id=assembly_id,
        expected_occurrences=expected or None,
        project_id=project_id,
    )
    if projection.problems:
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_INCOMPLETE}:{assembly_id}: "
            + "; ".join(projection.problems))
    if not projection.applied:
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_INCOMPLETE}:{assembly_id}: no SUPPLIED placement is "
            "applicable; an empty assembly is never drawn")
    if not is_safe_connection_identifier(assembly_id):
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_UNSAFE_ID}:{assembly_id!r} is not one safe filename "
            "segment; the sheet is refused rather than named from an unsafe identity")

    components: list[PlacedComponent] = []
    for record in projection.applied:
        local = _local_for(local_components, record.component_id, record.occurrence)
        if local.component_kind != record.component_kind \
                or local.component_mark != record.component_mark:
            raise GeometryValidationError(
                f"{PLACEMENT_REFUSED_INCOMPLETE}:{record.component_id}#"
                f"{record.occurrence}: the supplied local component is "
                f"{local.component_kind}:{local.component_mark}, not the reviewed identity "
                f"{record.component_kind}:{record.component_mark}; nothing is re-labelled")
        components.append(apply_component_placement(local.local_geometry, record))

    placed_by_occurrence = {
        (component.component_id, component.occurrence): component
        for component in components
    }
    contact_problems = declared_contact_problems_by_occurrence(
        placed_by_occurrence, projection.applied)
    if contact_problems:
        raise GeometryValidationError(
            f"{PLACEMENT_REFUSED_INCOMPLETE}:{assembly_id}: declared contact is not "
            "satisfied: " + "; ".join(contact_problems))

    members: list[PlacedMember] = []
    for component, record in zip(components, projection.applied):
        if record.component_kind != COMPONENT_KIND_MEMBER:
            continue
        local = _local_for(local_components, record.component_id, record.occurrence)
        members.append(PlacedMember(
            mark=f"{record.component_mark} #{record.occurrence}",
            geometry=component.placed_geometry,
            placement=MemberPlacement(**rigid_kwargs(record)),
            validated_member=local.validated_member,
            quantity=local.quantity,
        ))
    return ReviewedPlacementAssembly(
        project_id=project_id,
        assembly_id=assembly_id,
        frame_id=current_frame_id or "",
        placements=projection.applied,
        components=tuple(components),
        members=tuple(members),
        known_components=dict(known_components),
        expected_occurrences=expected,
        problems=(),
    )


def placement_sheet_rows(assembly: ReviewedPlacementAssembly) -> tuple[dict[str, object], ...]:
    """The exact per-placement rows a sheet prints, in assembly order.

    Each row is a pure function of the reviewed record and the placed component; the
    verifier recomputes these same rows and compares them with the artifact text. Values
    are never parsed back out of the PDF to decide what the assembly is.
    """
    rows: list[dict[str, object]] = []
    by_key = {
        (component.component_id, component.occurrence): component
        for component in assembly.components
    }
    for record in assembly.placements:
        component = by_key[(record.component_id, record.occurrence)]
        values = rigid_kwargs(record) or {}
        contact = record.contact
        rows.append({
            "label": placement_display_label(component),
            "kind": record.component_kind,
            "mark": record.component_mark,
            "occurrence": record.occurrence,
            "frame_id": record.frame_id,
            "x_mm": values.get("x"),
            "y_mm": values.get("y"),
            "z_mm": values.get("z"),
            "rotation_x_deg": values.get("rotation_x"),
            "rotation_y_deg": values.get("rotation_y"),
            "rotation_z_deg": values.get("rotation_z"),
            "placement_provenance": record.placement_provenance,
            "geometry_provenance": record.geometry_provenance,
            "decision_id": record.decision_id,
            "review_revision": record.review_revision,
            "reviewer": record.reviewer,
            "contact": None if contact is None else {
                "target": contact.target_component_id,
                "target_occurrence": contact.target_occurrence,
                "surface_reference": contact.surface_reference,
                "plate_face_reference": contact.plate_face_reference,
                "side_label": contact.side_label,
            },
        })
    return tuple(rows)
