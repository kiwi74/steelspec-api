"""M8A — REVIEWED ASSEMBLY COMPONENT PLACEMENT (CONTRACT + FAIL-CLOSED PROOF).

WHAT THIS IS
============
The captured corpus contains NO source coordinate or orientation for any assembly (M8). M8A
therefore proves a narrower, honest capability: given component identities and local geometry
that already exist, a reviewer can record an occurrence-aware, frame-referenced six-number
placement, and the engine can apply it rigidly, verify that local geometry is unchanged,
check only EXPLICITLY declared contacts, and record geometry provenance separately from the
human placement.

The A001 rows used here are the hash-pinned, human-transcribed Selby C1136 assembly A001
material list. The six-number values in this file are SYNTHETIC CONTRACT VALUES, clearly
labelled; they are NOT a reviewed A001 decision and no A001/Sarsfield assembly is claimed.
The CAD geometry in the generic tests is synthetic boxes, clearly labelled.

WHAT IS PROVED
==============
- source-derived component identities (marks/sections/lengths) are not re-entered or altered;
- missing placements are reported, never defaulted;
- a complete HUMAN_SUPPLEMENTED placement validates and applies to the intended component;
- a rigid placement preserves the component's own volume and local extents (holes/outline/
  dimensions are not rewritten);
- explicitly declared contact passes only for a real shared face; a gap or penetration fails;
- wrong identity/kind, duplicates, same-revision ambiguity, stale/mismatched frames, partial
  transforms, unknown contact targets and NEA/FAR-as-rotation fail closed;
- the manifest keeps `geometry_provenance` and `placement_provenance` distinct, and the
  annotation states that no source coordinate exists.

PROOF KIND: contract + synthetic CAD geometry; source identities only. No database, Storage,
migration or network. Engineering approval and fabrication readiness remain FALSE.
"""
from __future__ import annotations

import cadquery as cq
import pytest

from app.accuracy.selby_assembly_a001 import A001_ROWS, SOURCE_DOCUMENT_SHA256
from app.cad_engine.assembly_placement_geometry import (
    CONTACT_GAP,
    CONTACT_OVERLAP,
    PlacedComponent,
    apply_component_placement,
    contact_problems,
    declared_contact_problems,
)
from app.cad_engine.component_placements import (
    COMPONENT_KIND_MEMBER,
    COMPONENT_KIND_PLATE,
    PLACEMENT_PROBLEM_AMBIGUOUS,
    PLACEMENT_PROBLEM_CONTACT_UNKNOWN,
    PLACEMENT_PROBLEM_DUPLICATE,
    PLACEMENT_PROBLEM_FRAME_MISMATCH,
    PLACEMENT_PROBLEM_FRAME_NOT_CURRENT,
    PLACEMENT_PROBLEM_KIND_MISMATCH,
    PLACEMENT_PROBLEM_MISSING,
    PLACEMENT_PROBLEM_UNKNOWN_COMPONENT,
    PLACEMENT_PROBLEM_UNRESOLVED,
    AssemblyComponentPlacement,
    ComponentContactReference,
    component_placement_problems,
    from_member_position_decision,
    placement_annotation_lines,
    placement_manifest_rows,
    project_component_placements,
    rigid_kwargs,
)
from app.cad_engine.fabrication_package import (
    PACKAGE_STATUS_READY,
    FabricationDrawingPackage,
    FabricationPackageSummary,
    _manifest_projection,
)
from app.cad_engine.interface import GeneratedMemberGeometry
from app.cad_engine.member_positions import (
    STATE_SUPPLIED,
    STATE_UNRESOLVED,
    MemberPositionDecision,
)

FRAME = "FRAME-M8A-TEST"
SYNTHETIC_CITATION = (
    "SYNTHETIC CONTRACT VALUE — not a reviewed drawing decision")


def _kind_for(section: str) -> str:
    return COMPONENT_KIND_PLATE if section[-2:].upper() in ("FL", "PL") \
        else COMPONENT_KIND_MEMBER


def _component_id(kind: str, mark: str) -> str:
    return f"{kind}:{mark}"


def _record(mark: str, kind: str, *, x: float = 0.0, revision: int = 0,
            frame: str | None = FRAME,
            state: str = STATE_SUPPLIED,
            occurrence: int = 1,
            geometry_provenance: str = "HUMAN_REVIEWED",
            contact: ComponentContactReference | None = None,
            ) -> AssemblyComponentPlacement:
    if state == STATE_UNRESOLVED:
        return AssemblyComponentPlacement(
            project_id="PROJ-M8A", assembly_id="A001-SYNTHETIC",
            component_id=_component_id(kind, mark), component_kind=kind,
            component_mark=mark, occurrence=occurrence, decision_state=state,
            rationale="SYNTHETIC: reviewer could not establish the placement",
            reviewer="test-reviewer", geometry_provenance=geometry_provenance,
            unresolved_dofs=("x", "y", "z", "rotation_x", "rotation_y", "rotation_z"),
        )
    return AssemblyComponentPlacement(
        project_id="PROJ-M8A", assembly_id="A001-SYNTHETIC",
        component_id=_component_id(kind, mark), component_kind=kind,
        component_mark=mark, occurrence=occurrence, decision_state=state,
        rationale="SYNTHETIC: reviewer-supplied contract placement",
        review_revision=revision, reviewer="test-reviewer", frame_id=frame,
        x_mm=x, y_mm=0.0, z_mm=0.0,
        rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
        placement_provenance="HUMAN_SUPPLEMENTED",
        geometry_provenance=geometry_provenance,
        source_citation=SYNTHETIC_CITATION, contact=contact,
    )


def _all_a001_records() -> tuple[AssemblyComponentPlacement, ...]:
    return tuple(
        _record(mark, _kind_for(section), x=index * 1000.0,
                geometry_provenance="HUMAN_REVIEWED")
        for index, (mark, section, _grade, _length, _qty, _area, _weight, _row)
        in enumerate(A001_ROWS)
    )


def _known_a001() -> dict[str, str]:
    return {
        _component_id(_kind_for(section), mark): _kind_for(section)
        for mark, section, *_rest in A001_ROWS
    }


def _box(size=(10.0, 10.0, 10.0)):
    return cq.Workplane("XY").box(*size).val()


# ======================================================================================
# 1. Source-derived identities are preserved; missing placements are reported.
# ======================================================================================
def test_a001_source_facts_are_preserved_and_not_rewritten():
    assert len(A001_ROWS) == 11
    assert SOURCE_DOCUMENT_SHA256 == (
        "9db426ee90fd4910387f948049db5b6007d237a6bc5589e07ff08656411a3152")
    assert [row[0] for row in A001_ROWS] == [
        "016X", "024X", "027X", "028X", "029X",
        "PL008", "PL009", "PL010", "PL011", "PL012", "PL022"]
    assert {row[1] for row in A001_ROWS} == {
        "310UB40", "200UB25", "180X20FL", "210X10PL", "140X10PL"}
    records = _all_a001_records()
    assert [record.component_mark for record in records] == [
        row[0] for row in A001_ROWS]
    assert all(record.geometry_provenance == "HUMAN_REVIEWED" for record in records)
    # The records carry identity + provenance; they do not restate the source dimensions.
    assert all(not hasattr(record, "length_mm") for record in records)


def test_missing_placements_are_reported_never_defaulted():
    partial = tuple(_record(mark, _kind_for(section)) for mark, section, *_ in A001_ROWS[:3])
    problems = component_placement_problems(
        partial, known_components=_known_a001(),
        current_frame_id=FRAME, current_frame_state="CURRENT",
        assembly_id="A001-SYNTHETIC")
    missing = [problem for problem in problems if problem.startswith(PLACEMENT_PROBLEM_MISSING)]
    assert len(missing) == 8
    projection = project_component_placements(
        partial, known_components=_known_a001(),
        current_frame_id=FRAME, current_frame_state="CURRENT",
        assembly_id="A001-SYNTHETIC")
    assert not projection.complete
    assert len(projection.applied) == 3


def test_a_complete_human_reviewed_record_validates():
    projection = project_component_placements(
        _all_a001_records(), known_components=_known_a001(),
        current_frame_id=FRAME, current_frame_state="CURRENT",
        assembly_id="A001-SYNTHETIC")
    assert projection.problems == ()
    assert projection.complete
    assert len(projection.applied) == 11
    assert all(record.placement_provenance == "HUMAN_SUPPLEMENTED"
               for record in projection.applied)


# ======================================================================================
# 2. A rigid placement applies without changing component-local geometry.
# ======================================================================================
def test_a_member_placement_preserves_volume_and_local_extents():
    geometry = GeneratedMemberGeometry(
        mark="SYN-M1", section_name="SYNTHETIC", section_family="FL",
        length_mm=30.0, solid=cq.Workplane("XY").box(10.0, 20.0, 30.0))
    placement = _record("SYN-M1", COMPONENT_KIND_MEMBER, x=250.0)
    placed = apply_component_placement(geometry, placement)
    assert isinstance(placed, PlacedComponent)
    assert placed.placed_volume_mm3 == pytest.approx(placed.local_volume_mm3)
    assert placed.placed_extents_mm == pytest.approx(placed.local_extents_mm)
    assert rigid_kwargs(placement) == {
        "x": 250.0, "y": 0.0, "z": 0.0,
        "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 0.0}


def test_a_plate_placement_preserves_volume_and_local_extents():
    plate = _box((160.0, 298.0, 10.0))
    placement = _record("PL018", COMPONENT_KIND_PLATE, x=500.0)
    placed = apply_component_placement(plate, placement)
    assert placed.placed_volume_mm3 == pytest.approx(160.0 * 298.0 * 10.0)
    assert placed.placed_extents_mm == pytest.approx((160.0, 298.0, 10.0))


def test_an_unresolved_placement_is_never_applied():
    geometry = GeneratedMemberGeometry(
        mark="SYN-M1", section_name="SYNTHETIC", section_family="FL",
        length_mm=30.0, solid=cq.Workplane("XY").box(10.0, 20.0, 30.0))
    with pytest.raises(Exception, match="UNRESOLVED"):
        apply_component_placement(
            geometry, _record("SYN-M1", COMPONENT_KIND_MEMBER, state=STATE_UNRESOLVED))


# ======================================================================================
# 3. Contract fail-closed cases.
# ======================================================================================
def test_a_partial_transform_is_refused_at_construction():
    with pytest.raises(ValueError, match="all six"):
        AssemblyComponentPlacement(
            project_id="P", assembly_id="A", component_id="MEMBER:M",
            component_kind="MEMBER", component_mark="M", decision_state="SUPPLIED",
            rationale="synthetic", reviewer="r", frame_id=FRAME,
            x_mm=1.0, y_mm=None, z_mm=0.0,
            rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
            placement_provenance="HUMAN_SUPPLEMENTED",
            geometry_provenance="HUMAN_REVIEWED", source_citation="synthetic")


def test_unresolved_with_values_is_refused():
    with pytest.raises(ValueError, match="UNRESOLVED"):
        AssemblyComponentPlacement(
            project_id="P", assembly_id="A", component_id="MEMBER:M",
            component_kind="MEMBER", component_mark="M",
            decision_state="UNRESOLVED", rationale="synthetic", reviewer="r",
            geometry_provenance="HUMAN_REVIEWED", x_mm=1.0,
            unresolved_dofs=("z",))


def test_wrong_kind_unknown_component_duplicate_and_ambiguity_fail_closed():
    import dataclasses

    known = {"MEMBER:M1": "MEMBER"}
    wrong_kind = dataclasses.replace(
        _record("M1", COMPONENT_KIND_MEMBER), component_kind=COMPONENT_KIND_PLATE)
    problems = component_placement_problems(
        (wrong_kind,), known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(problem.startswith(PLACEMENT_PROBLEM_KIND_MISMATCH) for problem in problems)

    unknown = _record("OTHER", COMPONENT_KIND_MEMBER)
    problems = component_placement_problems(
        (unknown,), known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(problem.startswith(PLACEMENT_PROBLEM_UNKNOWN_COMPONENT) for problem in problems)

    ambiguous = (
        _record("M1", COMPONENT_KIND_MEMBER, x=0.0),
        _record("M1", COMPONENT_KIND_MEMBER, x=10.0),
    )
    problems = component_placement_problems(
        ambiguous, known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(problem.startswith(PLACEMENT_PROBLEM_AMBIGUOUS) for problem in problems)


def test_stale_or_mismatched_frames_fail_closed():
    known = {"MEMBER:M1": "MEMBER"}
    problems = component_placement_problems(
        (_record("M1", COMPONENT_KIND_MEMBER),), known_components=known,
        current_frame_id=FRAME, current_frame_state="NONE_DECLARED")
    assert any(
        problem.startswith(PLACEMENT_PROBLEM_FRAME_NOT_CURRENT) for problem in problems)

    problems = component_placement_problems(
        (_record("M1", COMPONENT_KIND_MEMBER, frame="OTHER-FRAME"),),
        known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(
        problem.startswith(PLACEMENT_PROBLEM_FRAME_MISMATCH) for problem in problems)


def test_an_unresolved_record_is_reported_not_applied():
    known = {"MEMBER:M1": "MEMBER"}
    problems = component_placement_problems(
        (_record("M1", COMPONENT_KIND_MEMBER, state=STATE_UNRESOLVED),),
        known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(problem.startswith(PLACEMENT_PROBLEM_UNRESOLVED) for problem in problems)
    projection = project_component_placements(
        (_record("M1", COMPONENT_KIND_MEMBER, state=STATE_UNRESOLVED),),
        known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert projection.applied == ()


def test_an_unknown_contact_target_is_refused_but_a_side_label_is_not_a_rotation():
    known = {"MEMBER:M1": "MEMBER", "MEMBER:M2": "MEMBER"}
    contact = ComponentContactReference(
        target_component_id="MEMBER:UNKNOWN", side_label="FAR")
    record = _record("M1", COMPONENT_KIND_MEMBER, contact=contact)
    problems = component_placement_problems(
        (record,), known_components=known,
        current_frame_id=FRAME, current_frame_state="CURRENT")
    assert any(problem.startswith(PLACEMENT_PROBLEM_CONTACT_UNKNOWN)
               for problem in problems)
    # FAR is preserved verbatim and never becomes an angle.
    assert record.contact.side_label == "FAR"
    assert record.rotation_x_deg == record.rotation_y_deg == record.rotation_z_deg == 0.0


# ======================================================================================
# 4. Contact is real geometry, not proximity.
# ======================================================================================
def _placed_box(mark: str, *, z: float,
                contact: ComponentContactReference | None = None) -> PlacedComponent:
    geometry = GeneratedMemberGeometry(
        mark=mark, section_name="SYNTHETIC", section_family="FL",
        length_mm=10.0, solid=cq.Workplane("XY").box(10.0, 10.0, 10.0))
    placement = _record(mark, COMPONENT_KIND_MEMBER, contact=contact)
    placement = type(placement)(
        **{**placement.__dict__, "z_mm": z})
    return apply_component_placement(geometry, placement)


def test_a_declared_contact_is_checked_only_for_the_reviewed_target():
    touching = {
        "MEMBER:M1": _placed_box("M1", z=0.0),
        "MEMBER:M2": _placed_box(
            "M2", z=10.0,
            contact=ComponentContactReference(target_component_id="MEMBER:M1")),
    }
    records = tuple(item.placement for item in touching.values())
    assert declared_contact_problems(touching, records) == ()

    gapped = {
        "MEMBER:M1": _placed_box("M1", z=0.0),
        "MEMBER:M2": _placed_box(
            "M2", z=20.0,
            contact=ComponentContactReference(target_component_id="MEMBER:M1")),
    }
    problems = declared_contact_problems(
        gapped, tuple(item.placement for item in gapped.values()))
    assert any(CONTACT_GAP in problem for problem in problems)


def test_a_shared_face_is_contact_and_a_gap_or_penetration_is_not():
    a = _box()
    face = cq.Workplane("XY").box(10.0, 10.0, 10.0).translate((0, 0, 10.0)).val()
    gap = cq.Workplane("XY").box(10.0, 10.0, 10.0).translate((0, 0, 20.0)).val()
    penetrating = cq.Workplane("XY").box(10.0, 10.0, 10.0).translate((0, 0, 5.0)).val()
    assert contact_problems(a, face) == ()
    assert any(reason.startswith(CONTACT_GAP) for reason in contact_problems(a, gap))
    assert any(
        reason.startswith(CONTACT_OVERLAP) for reason in contact_problems(a, penetrating))


# ======================================================================================
# 5. Provenance survives into the annotation and the package manifest.
# ======================================================================================
def test_annotation_and_manifest_keep_the_two_provenance_axes_separate():
    record = _record("027X", COMPONENT_KIND_MEMBER, x=123.0)
    lines = placement_annotation_lines((record,))
    assert "HUMAN_SUPPLEMENTED" in lines[0]
    assert "NO SOURCE COORDINATE EXISTS" in lines[0]
    assert "X 123" in lines[0]

    unresolved = placement_annotation_lines((
        _record("028X", COMPONENT_KIND_MEMBER, state=STATE_UNRESOLVED),))
    assert "UNRESOLVED" in unresolved[0] and "NOT PLACED" in unresolved[0]

    row = placement_manifest_rows((record,))[0]
    assert row["geometry_provenance"] == "HUMAN_REVIEWED"
    assert row["placement_provenance"] == "HUMAN_SUPPLEMENTED"
    assert row["translation_mm"] == [123.0, 0.0, 0.0]
    assert "never a source-derived fact" in row["statement"]


def test_the_package_manifest_carries_a_reviewed_placement_block():
    record = _record("027X", COMPONENT_KIND_MEMBER, x=123.0)
    package = FabricationDrawingPackage(
        status=PACKAGE_STATUS_READY, reason="synthetic manifest projection",
        project_id="PROJ-M8A", source_drawing_id=None, workflow_revision=0,
        acceptance_status="ACCEPTED", caller_revision=0, items=(), manifest_path=None,
        summary=FabricationPackageSummary(
            total_accepted_connections=0, total_drawing_artifacts=0,
            verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
            package_issues=0, final_package_status=PACKAGE_STATUS_READY, total_views=0),
        issues=(), manifest=(), reviewed_placements=(record,),
    )
    manifest = dict(_manifest_projection(package))
    assert "reviewed_placement" in manifest
    block = manifest["reviewed_placement"]
    assert "no component coordinate" in block["statement"]
    row = block["components"][0]
    assert row["geometry_provenance"] == "HUMAN_REVIEWED"
    assert row["placement_provenance"] == "HUMAN_SUPPLEMENTED"


# ======================================================================================
# 6. Reuse the durable member-position record without a new store.
# ======================================================================================
def test_a_supplied_member_position_projects_into_the_assembly_record():
    decision = MemberPositionDecision(
        member_mark="027X", decision_state=STATE_SUPPLIED,
        rationale="SYNTHETIC: reviewer supplied the placement",
        review_revision=2, reviewer="test-reviewer",
        x_mm=10.0, y_mm=20.0, z_mm=30.0,
        rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=90.0,
        frame_id=FRAME)
    record = from_member_position_decision(
        decision, project_id="PROJ-M8A", assembly_id="A001-SYNTHETIC",
        component_id="MEMBER:027X", geometry_provenance="HUMAN_REVIEWED",
        source_citation=SYNTHETIC_CITATION)
    assert record.component_mark == "027X"
    assert record.frame_id == FRAME
    assert rigid_kwargs(record) == {
        "x": 10.0, "y": 20.0, "z": 30.0,
        "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 90.0}
    assert record.placement_provenance == "HUMAN_SUPPLEMENTED"


def test_an_unresolved_member_position_stays_unresolved():
    decision = MemberPositionDecision(
        member_mark="028X", decision_state=STATE_UNRESOLVED,
        rationale="SYNTHETIC: reviewer could not establish it",
        review_revision=2, reviewer="test-reviewer")
    record = from_member_position_decision(
        decision, project_id="PROJ-M8A", assembly_id="A001-SYNTHETIC",
        component_id="MEMBER:028X", geometry_provenance="HUMAN_REVIEWED")
    assert record.decision_state == STATE_UNRESOLVED
    assert record.frame_id is None and record.x_mm is None
    assert record.placement_provenance is None
    assert record.unresolved_dofs
