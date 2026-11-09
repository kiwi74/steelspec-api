"""MILESTONE 37 — TRUE MEMBER ASSEMBLY PROJECTION AND OCCLUSION VALIDATION.

The reviewed member-hole answer and every occlusion fixture here are SYNTHETIC. The
tests prove the true-solid projection and visibility assessment; they do NOT decide the
real Selby CL004 face/leg mapping, its 38|37 datum or the CL004-to-PL008 offset.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-assembly-projection.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-assembly-projection-placeholder-not-a-credential")

import cadquery as cq  # noqa: E402
import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.drawing_dispatch import (  # noqa: E402
    DRAWING_FORMAT_PDF,
    DrawingDispatchResult,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    CHECK_ELEVATION_PROJECTION_VERIFIABLE,
    CHECK_FAILED,
    CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE,
    CHECK_PASSED,
    VERIFICATION_STATUS_VERIFIED,
    _circle_paths_with_style,
    _elevation_projection_check,
    _expected_member_face_projection_strings,
    _member_face_projection_check,
    verify_drawing_artifact,
)
from app.cad_engine.interface import GeneratedMemberGeometry  # noqa: E402
from app.cad_engine.member_face_projection import (  # noqa: E402
    MEMBER_FACE_VIEW_REGION_MM,
    assembly_member_hole_projections,
    project_placed_member_face_holes,
)
from app.cad_engine.member_hole_occlusion import (  # noqa: E402
    HOLE_FULLY_OCCLUDED,
    HOLE_PARTIALLY_OCCLUDED,
    HOLE_VISIBLE,
    OcclusionAssessmentError,
    assess_face_hole_occlusion,
)
from app.cad_engine.member_geometry_consistency import (  # noqa: E402
    measure_placed_face,
)
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from app.cad_engine.rigid_transform import rigid_transform_from_placement  # noqa: E402
from app.cad_engine.solid_projection import (  # noqa: E402
    CONNECTION_ELEVATION_VIEW,
    ProjectionError,
    assembly_projection_solids,
    project_solids,
    projected_drawing_evidence,
    verify_projected_drawing,
)
from app.drawing_generator.interface import (  # noqa: E402
    generate_multi_member_connection_fabrication_drawing_pdf,
)
from tests.test_real_world_ea_member_face_holes import (  # noqa: E402
    _group,
    _validated_cl004,
)
from tests.test_real_world_ea_member_hole_workflow import (  # noqa: E402
    _prepare,
    _resolve,
    _resolutions,
)
from tests.test_real_world_milestone35_assembly_member_face_projection import (  # noqa: E402
    _FakeReader,
    _circle_stream,
    _expected_circles,
)
from tests.test_real_world_milestone36_rotation_aware_member_holes import (  # noqa: E402
    _assembly_cl004,
    _styled_circle_stream,
    _text,
)


POINTS_PER_MM = 72.0 / 25.4


def _placed_occluder(placement, box) -> object:
    geometry = GeneratedMemberGeometry(
        mark="OCC1", section_name="BLOCKER", section_family="BX",
        length_mm=float(box[2]), solid=cq.Workplane("XY").box(*box),
        connection_count=0)
    return place_member_geometry(geometry, placement).solid


def _full_occluder():
    # x 25..65, y -100..-20, z 15..135: covers both CL004 face holes (x=45, z=30/120).
    return _placed_occluder(
        MemberPlacement(x=45, y=-60, z=75), (40, 80, 120))


def _partial_occluder():
    # x 45..65, y -50..-10, z 20..40: covers the +x half of hole (45, 30) only.
    return _placed_occluder(
        MemberPlacement(x=55, y=-30, z=30), (20, 40, 20))


def _dispatch_for(original, path: Path) -> DrawingDispatchResult:
    return DrawingDispatchResult(
        connection_id=original.connection_id,
        decision=original.decision,
        output_status=original.output_status,
        requested_formats=(DRAWING_FORMAT_PDF,),
        generated_files=(path,),
        generation_error=None,
        catalogue_version=original.catalogue_version,
        reference_identity=original.reference_identity,
    )


def _line_content(segments_mm) -> bytes:
    commands = []
    for point_a, point_b in segments_mm:
        commands.append(
            f"{point_a[0] * POINTS_PER_MM:.4f} {point_a[1] * POINTS_PER_MM:.4f} m "
            f"{point_b[0] * POINTS_PER_MM:.4f} {point_b[1] * POINTS_PER_MM:.4f} l S")
    return "\n".join(commands).encode("latin-1")


# ======================================================================================
# 1. True solid projection.
# ======================================================================================
def test_a_known_box_projects_to_its_true_rectangle():
    box = cq.Workplane("XY").box(10, 20, 30).val()   # x ±5, y ±10, z ±15
    drawing = project_solids((box,), CONNECTION_ELEVATION_VIEW)
    assert drawing.x_extent_mm == pytest.approx(30.0)
    assert drawing.y_extent_mm == pytest.approx(20.0)
    assert len(drawing.visible_edges) == 4
    assert len(drawing.hidden_edges) == 4
    assert verify_projected_drawing(drawing, (box,)).status == "VERIFIED"


def test_the_ub_member_outline_is_not_its_bounding_box():
    prepared = _prepare()
    # Use the real workflow assembly only for its PLACED 005 solid; the projection itself
    # is the subject here.
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="m37-ub"))
    workflow, _acceptance, _package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    assembly, _cl004 = _assembly_cl004(workflow)
    member = next(m for m in assembly.members if m.mark == "005")
    drawing = project_solids((member.geometry.solid,), CONNECTION_ELEVATION_VIEW)
    bounds = member.geometry.solid.val().BoundingBox()
    # The projected extents are the true extents...
    assert drawing.x_extent_mm == pytest.approx(bounds.zlen, abs=1e-6)
    assert drawing.y_extent_mm == pytest.approx(bounds.ylen, abs=1e-6)
    # ...but the outline is NOT just the four bounding-box edges: the UB side view
    # carries the flange/web edges as well.
    assert len(drawing.visible_edges) > 4
    aabb_corners = {
        (round(x, 3), round(y, 3))
        for x in (drawing.x_min, drawing.x_max)
        for y in (drawing.y_min, drawing.y_max)
    }
    projected_points = {
        (round(point[0], 3), round(point[1], 3))
        for edge in drawing.visible_edges for point in edge.points}
    assert projected_points - aabb_corners


def test_the_assembly_projection_verifies_against_its_placed_solids():
    prepared = _prepare()
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="m37-assembly"))
    workflow, _acceptance, _package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    assembly, _cl004 = _assembly_cl004(workflow)
    solids, _members = assembly_projection_solids(assembly)
    drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
    verification = verify_projected_drawing(drawing, solids)
    assert verification.status == "VERIFIED"
    assert drawing.x_extent_mm == pytest.approx(5017.0)
    assert drawing.y_extent_mm == pytest.approx(340.0)
    assert len(drawing.visible_edges) == 21
    assert len(drawing.hidden_edges) == 75
    assert "ELEVATION: HLRBRep (PLACED SOLIDS)" in projected_drawing_evidence(drawing)


def test_missing_or_null_solids_are_refused():
    with pytest.raises(ProjectionError, match="no placed solids"):
        project_solids((), CONNECTION_ELEVATION_VIEW)
    with pytest.raises(ProjectionError):
        project_solids((None,), CONNECTION_ELEVATION_VIEW)


# ======================================================================================
# 2. Hole visibility against the placed assembly solids.
# ======================================================================================
def test_no_occluder_leaves_every_hole_visible():
    placed = _placed_member()
    projection = project_placed_member_face_holes(placed)
    assert [item.status for item in projection.hole_visibility] == [
        HOLE_VISIBLE, HOLE_VISIBLE]
    assert all(item.blocked_samples == 0 for item in projection.hole_visibility)


def test_a_full_occluder_hides_every_hole():
    projection = project_placed_member_face_holes(
        _placed_member(), occluder_solids=(_full_occluder(),))
    assert [item.status for item in projection.hole_visibility] == [
        HOLE_FULLY_OCCLUDED, HOLE_FULLY_OCCLUDED]
    assert all(item.blocked_samples == item.total_samples == 9
               for item in projection.hole_visibility)
    assert all(item.blocking_solids == 1 for item in projection.hole_visibility)


def test_a_partial_occluder_reports_partial_and_visible_holes():
    projection = project_placed_member_face_holes(
        _placed_member(), occluder_solids=(_partial_occluder(),))
    first, second = projection.hole_visibility
    assert first.status == HOLE_PARTIALLY_OCCLUDED
    assert 0 < first.blocked_samples < first.total_samples == 9
    assert second.status == HOLE_VISIBLE


def test_an_unevaluable_occluder_is_refused():
    placed = _placed_member()
    transform = rigid_transform_from_placement(placed.placement)
    measurement = measure_placed_face(placed.geometry, _group(), transform)
    with pytest.raises(OcclusionAssessmentError):
        assess_face_hole_occlusion(
            _group(), measurement.frame, measurement.holes, transform,
            occluder_solids=(object(),))


def _placed_member():
    from app.cad_engine.member_face_holes import cut_member_face_holes
    from app.cad_engine.assembly import PlacedMember
    validated = _validated_cl004()
    group = _group()
    local = cut_member_face_holes(validated, 1, group)
    geometry = GeneratedMemberGeometry(
        mark=validated.mark, section_name=validated.section,
        section_family="EA", length_mm=validated.length_mm,
        solid=local.member_solid, member_hole_group=group,
        member_face_result=local)
    placement = MemberPlacement()
    return PlacedMember(
        mark=validated.mark, geometry=place_member_geometry(geometry, placement),
        placement=placement, validated_member=validated, quantity=1)


# ======================================================================================
# 3. The real generated sheet: true elevation + occluded holes.
# ======================================================================================
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    prepared = _prepare()
    root = tmp_path_factory.mktemp("ea-assembly-projection")
    workflow, acceptance, package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    return prepared, workflow, acceptance, package, root


def test_the_sheet_carries_the_true_elevation_and_7ag_checks_every_segment(built):
    _prepared, workflow, acceptance, _package, _root = built
    assert acceptance.status == "ACCEPTED"
    dispatch = workflow.connection_records[0].dispatch_result
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    verification = verify_drawing_artifact(
        dispatch, assembly=assembly,
        single_part_expectations=dispatch.single_part_expectations)
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    check = next(c for c in verification.checks
                 if c.code == CHECK_ELEVATION_PROJECTION_VERIFIABLE)
    assert check.status == CHECK_PASSED
    text = _text(dispatch.generated_files[0])
    assert "CONNECTION ELEVATION — TRUE SOLID OUTLINE" in text
    assert "ELEVATION EDGES:" in text
    assert "ELEVATION: HLRBRep (PLACED SOLIDS)" in text


def test_a_bounding_box_only_elevation_fails_7ag(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    solids, members = assembly_projection_solids(assembly)
    drawing = project_solids(solids, CONNECTION_ELEVATION_VIEW)
    expected_text = " ".join((
        "CONNECTION ELEVATION — TRUE SOLID OUTLINE",
        *projected_drawing_evidence(drawing),
    ))
    # Fabricate ONLY each member/plate's axis-aligned bounding-box rectangle in the
    # elevation's documented frame.
    from app.cad_engine.solid_projection import CONNECTION_ELEVATION_ORIGIN_MM, \
        CONNECTION_ELEVATION_SCALE
    ox, oy = CONNECTION_ELEVATION_ORIGIN_MM
    segments = []
    for solid in solids:
        bounds = solid.val().BoundingBox() if hasattr(solid, "val") else solid.BoundingBox()
        x1 = ox + (bounds.zmin - drawing.x_min) * CONNECTION_ELEVATION_SCALE
        x2 = ox + (bounds.zmax - drawing.x_min) * CONNECTION_ELEVATION_SCALE
        y1 = oy + (bounds.ymin - drawing.y_min) * CONNECTION_ELEVATION_SCALE
        y2 = oy + (bounds.ymax - drawing.y_min) * CONNECTION_ELEVATION_SCALE
        segments.extend([
            ((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)),
            ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1)),
        ])
    check = _elevation_projection_check(
        _FakeReader(_line_content(segments)), expected_text, assembly)
    assert check.status == CHECK_FAILED
    assert "bounding-box outline is not the projected solid" in check.detail


def test_missing_elevation_evidence_fails_7ag(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    check = _elevation_projection_check(
        _FakeReader(b""), "CONNECTION ELEVATION", assembly)
    assert check.status == CHECK_FAILED
    assert "does not carry the true projected elevation evidence" in check.detail


def test_an_occluded_hole_is_drawn_dashed_and_7ag_verifies_it(built, tmp_path):
    _prepared, workflow, acceptance, _package, _root = built
    assert acceptance.status == "ACCEPTED"
    assembly, _cl004 = _assembly_cl004(workflow)
    occluder = _full_occluder()
    projection = assembly_member_hole_projections(
        assembly, extra_occluder_solids=(occluder,))[0]
    assert [item.status for item in projection.hole_visibility] == [
        HOLE_FULLY_OCCLUDED, HOLE_FULLY_OCCLUDED]
    connection_id = workflow.connection_records[0].dispatch_result.connection_id
    path = tmp_path / f"{connection_id}-fabrication.pdf"
    generate_multi_member_connection_fabrication_drawing_pdf(
        assembly, path, date=None, extra_occluder_solids=(occluder,))

    text = _text(path)
    assert "HOLE STATE: 0 VISIBLE, 0 PARTIAL, 2 HIDDEN" in text
    assert "HOLE 1 (45, 30): FULLY_OCCLUDED (9/9)" in text
    assert "HOLE 2 (45, 120): FULLY_OCCLUDED (9/9)" in text

    content = PdfReader(str(path)).pages[0].get_contents().get_data()
    region = tuple(value * POINTS_PER_MM for value in MEMBER_FACE_VIEW_REGION_MM)
    circles = [
        circle for circle in _circle_paths_with_style(content)
        if region[0] <= circle.centre_x <= region[2]
        and region[1] <= circle.centre_y <= region[3]
    ]
    assert len(circles) == 2
    assert all(circle.dashed for circle in circles)

    dispatch = _dispatch_for(
        workflow.connection_records[0].dispatch_result, path)
    verification = verify_drawing_artifact(
        dispatch, assembly=assembly, extra_occluder_solids=(occluder,))
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    check = next(c for c in verification.checks
                 if c.code == CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE)
    assert check.status == CHECK_PASSED


def test_an_occluded_hole_drawn_solid_fails_7ag(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly, _cl004 = _assembly_cl004(workflow)
    occluder = _full_occluder()
    projection = assembly_member_hole_projections(
        assembly, extra_occluder_solids=(occluder,))[0]
    full_text = " ".join(_expected_member_face_projection_strings(projection))
    # Correct text, but the circles are drawn as VISIBLE solid lines.
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(_expected_circles(projection))),
        full_text, assembly, extra_occluder_solids=(occluder,))
    assert check.status == CHECK_FAILED
    assert "wrong line convention" in check.detail


def test_text_claiming_visibility_against_an_occluded_assembly_fails_7ag(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly, _cl004 = _assembly_cl004(workflow)
    occluder = _full_occluder()
    occluded = assembly_member_hole_projections(
        assembly, extra_occluder_solids=(occluder,))[0]
    visible = assembly_member_hole_projections(assembly)[0]
    visible_text = " ".join(_expected_member_face_projection_strings(visible))
    check = _member_face_projection_check(
        _FakeReader(_styled_circle_stream(
            _expected_circles(occluded), occluded.hole_visibility)),
        visible_text, assembly, extra_occluder_solids=(occluder,))
    assert check.status == CHECK_FAILED
    assert "does not carry the reviewed member-face projection evidence" in check.detail


def test_the_occluded_sheet_still_reports_no_engineering_approval(built, tmp_path):
    _prepared, workflow, acceptance, package, _root = built
    # The existing acceptance contract is unchanged: production acceptance and package
    # readiness are not engineering approval or fabrication readiness.
    assert acceptance.status == "ACCEPTED"
    assert package.status == "READY"
    from tests.test_real_world_multi_member_connection import _fabricator_answers
    import app.cad_engine.fabricator_acceptance as fa
    result = fa.evaluate_fabricator_acceptance(
        package, acceptance_answers=_fabricator_answers(package))
    assert result.engineering_approved is False
    assert result.fabrication_readiness is False
