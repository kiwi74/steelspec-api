"""MILESTONE 36 — ROTATION-AWARE MEMBER-HOLE GEOMETRY AND PROJECTION.

The reviewed member-hole answer is the SAME SYNTHETIC fixture used by milestones
31-35. It proves the rigid-transform capability; it does NOT decide the real Selby
CL004 face/leg mapping, its 38|37 datum or the CL004-to-PL008 attachment offset.
"""
from __future__ import annotations

import dataclasses
import math
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-member-rotation.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-member-rotation-placeholder-not-a-credential")

import cadquery as cq  # noqa: E402
import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.drawing_dispatch import (  # noqa: E402
    DRAWING_FORMAT_PDF,
    DrawingDispatchResult,
)
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    CHECK_FAILED,
    CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE,
    CHECK_PASSED,
    VERIFICATION_STATUS_VERIFIED,
    _circle_paths_from_content,
    _expected_member_face_projection_strings,
    _member_face_projection_check,
    verify_drawing_artifact,
)
from app.cad_engine.interface import GeneratedMemberGeometry  # noqa: E402
from app.cad_engine.member_face_holes import cut_member_face_holes  # noqa: E402
from app.cad_engine.member_face_projection import (  # noqa: E402
    FACE_VIEW_VISIBILITY,
    VISIBILITY_EDGE_ON,
    VISIBILITY_FACE_ON,
    VISIBILITY_OBLIQUE,
    MemberFaceProjectionError,
    assembly_member_hole_projections,
    connection_elevation_visibility,
    project_placed_member_face_holes,
)
from app.cad_engine.member_geometry_consistency import (  # noqa: E402
    CONSISTENCY_UNVERIFIED,
    CONSISTENCY_VERIFIED,
    MemberHoleFaceSelectionError,
    measure_placed_face,
    measure_placed_face_holes,
    select_placed_member_face,
    verify_member_hole_consistency,
)
from app.cad_engine.member_hole_group import (  # noqa: E402
    FACE_OUTER_HORIZONTAL,
    FACE_OUTER_VERTICAL,
)
from app.cad_engine.member_hole_occlusion import HOLE_VISIBLE  # noqa: E402
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from app.cad_engine.assembly import PlacedMember  # noqa: E402
from app.cad_engine.rigid_transform import (  # noqa: E402
    RigidTransformError,
    _is_rigid,
    rigid_transform_from_placement,
)
from tests.test_real_world_ea_member_face_holes import (  # noqa: E402
    FIXTURE_CITATION,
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


ROTATED_PLACEMENTS = {
    "rx90": MemberPlacement(rotation_x=90.0),
    "ry90": MemberPlacement(rotation_y=90.0),
    "rz90": MemberPlacement(rotation_z=90.0),
    "rx180": MemberPlacement(rotation_x=180.0),
    "ry180": MemberPlacement(rotation_y=180.0),
    "rz180": MemberPlacement(rotation_z=180.0),
    "combined": MemberPlacement(
        x=10.0, y=20.0, z=30.0,
        rotation_x=30.0, rotation_y=45.0, rotation_z=60.0),
}


def _placed(validated, group, placement):
    local = cut_member_face_holes(validated, 1, group)
    geometry = GeneratedMemberGeometry(
        mark=validated.mark, section_name=validated.section,
        section_family="EA", length_mm=validated.length_mm,
        solid=local.member_solid, member_hole_group=group,
        member_face_result=local)
    placed_geometry = place_member_geometry(geometry, placement)
    return PlacedMember(
        mark=validated.mark, geometry=placed_geometry, placement=placement,
        validated_member=validated, quantity=1)


def _assembly_cl004(workflow):
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    return assembly, next(
        member for member in assembly.members if member.mark == "CL004")


def _rotate_member(member, placement):
    local_geometry = dataclasses.replace(
        member.geometry, solid=member.geometry.member_face_result.member_solid)
    return dataclasses.replace(
        member,
        geometry=place_member_geometry(local_geometry, placement),
        placement=placement,
    )


def _rotated_assembly(assembly, placement):
    return dataclasses.replace(
        assembly,
        members=tuple(
            _rotate_member(member, placement) if member.mark == "CL004" else member
            for member in assembly.members),
    )


def _text(path: Path) -> str:
    return " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages).split())


def _styled_circle_stream(circles, visibility) -> bytes:
    """A fake content stream with each circle's measured visible/hidden line convention."""
    parts: list[str] = []
    for (centre_x, centre_y, radius), state in zip(circles, visibility):
        parts.append(
            "[1.8 1.2] 0 d" if state.status != HOLE_VISIBLE else "[] 0 d")
        parts.append(_circle_stream([(centre_x, centre_y, radius)]).decode("latin-1"))
    return "\n".join(parts).encode("latin-1")


# ======================================================================================
# 1. Transform convention and round trips.
# ======================================================================================
def test_the_transform_is_forward_inverse_consistent():
    transform = rigid_transform_from_placement(
        MemberPlacement(10.0, 20.0, 30.0, 30.0, 45.0, 60.0))
    assert transform.translation_mm == pytest.approx((10.0, 20.0, 30.0))
    assert transform.rotation_deg == (30.0, 45.0, 60.0)
    for point in ((0.0, 0.0, 0.0), (45.0, 0.0, 30.0), (90.0, 90.0, 165.0),
                  (-12.5, 7.25, 100.0)):
        assert transform.inverse_point(transform.forward_point(point)) == pytest.approx(
            point, abs=1e-9)
    direction = transform.forward_direction((0.0, -1.0, 0.0))
    assert math.hypot(*direction) == pytest.approx(1.0, abs=1e-12)
    assert transform.inverse_direction(direction) == pytest.approx(
        (0.0, -1.0, 0.0), abs=1e-9)


def test_the_single_axis_rotation_conventions_are_explicit():
    cases = {
        (90.0, 0.0, 0.0): {
            (1.0, 0.0, 0.0): (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0): (0.0, 0.0, 1.0),
            (0.0, 0.0, 1.0): (0.0, -1.0, 0.0),
        },
        (0.0, 90.0, 0.0): {
            (1.0, 0.0, 0.0): (0.0, 0.0, -1.0),
            (0.0, 1.0, 0.0): (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0): (1.0, 0.0, 0.0),
        },
        (0.0, 0.0, 90.0): {
            (1.0, 0.0, 0.0): (0.0, 1.0, 0.0),
            (0.0, 1.0, 0.0): (-1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0): (0.0, 0.0, 1.0),
        },
    }
    for angles, mappings in cases.items():
        transform = rigid_transform_from_placement(MemberPlacement(0, 0, 0, *angles))
        for local, expected in mappings.items():
            assert transform.forward_direction(local) == pytest.approx(
                expected, abs=1e-9)


def test_the_placed_solid_inverse_moves_back_to_the_local_solid():
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, ROTATED_PLACEMENTS["combined"])
    transform = rigid_transform_from_placement(placed.placement)
    local_solid = placed.geometry.member_face_result.member_solid.val()
    inverse = placed.geometry.solid.val().moved(transform.inverse_location)
    assert inverse.Volume() == pytest.approx(local_solid.Volume(), abs=1e-6)
    before, after = inverse.BoundingBox(), local_solid.BoundingBox()
    for attribute in ("xmin", "ymin", "zmin", "xlen", "ylen", "zlen"):
        assert getattr(after, attribute) == pytest.approx(
            getattr(before, attribute), abs=1e-6)


def test_invalid_and_non_rigid_transforms_are_refused():
    with pytest.raises(RigidTransformError):
        rigid_transform_from_placement(None)
    with pytest.raises(RigidTransformError):
        rigid_transform_from_placement(MemberPlacement(rotation_x=float("nan")))
    # The public placement API can only build an OCC Location (rigid by construction);
    # the explicit rigidity assertion is still exercised directly.
    assert _is_rigid(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                     (0.0, 0.0, 0.0))[0] is True
    assert _is_rigid(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
                     (0.0, 0.0, 0.0))[0] is False  # reflection, det = -1
    assert _is_rigid(((2.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                     (0.0, 0.0, 0.0))[0] is False  # non-orthonormal


# ======================================================================================
# 2. Consistency after every supported rotation.
# ======================================================================================
@pytest.mark.parametrize("label", sorted(ROTATED_PLACEMENTS))
def test_rotated_placement_keeps_count_diameter_and_centres(label):
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, ROTATED_PLACEMENTS[label])
    result = verify_member_hole_consistency(placed, group, placed.geometry.member_face_result)
    assert result.status == CONSISTENCY_VERIFIED
    assert [(h.face_x_mm, h.face_y_mm, h.diameter_mm) for h in result.placed_holes] == [
        (45.0, 30.0, 18.0), (45.0, 120.0, 18.0)]
    assert result.local_holes == result.placed_holes
    assert result.placement_rotation_deg == (
        placed.placement.rotation_x,
        placed.placement.rotation_y,
        placed.placement.rotation_z,
    )


@pytest.mark.parametrize("label", sorted(ROTATED_PLACEMENTS))
def test_rotated_placement_projects_the_same_face_frame(label):
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, ROTATED_PLACEMENTS[label])
    projection = project_placed_member_face_holes(placed)
    assert projection is not None
    assert projection.member_mark == "CL004"
    assert projection.face == FACE_OUTER_HORIZONTAL
    assert projection.datum_end == "START"
    # Reviewed identity, source and provenance survive the transform unchanged.
    assert projection.provenance == "HUMAN_REVIEWED"
    assert projection.source_citation == FIXTURE_CITATION
    assert projection.consistency_status == CONSISTENCY_VERIFIED
    assert [(h.face_x_mm, h.face_y_mm, h.diameter_mm) for h in projection.holes] == [
        (45.0, 30.0, 18.0), (45.0, 120.0, 18.0)]
    assert projection.face_view_visibility == FACE_VIEW_VISIBILITY == VISIBILITY_FACE_ON
    # The transformed face basis is orthonormal and its normal is the transform of -Y.
    transform = rigid_transform_from_placement(placed.placement)
    expected_normal = transform.forward_direction((0.0, -1.0, 0.0))
    assert projection.face_normal == pytest.approx(expected_normal, abs=1e-9)
    for axis in (projection.face_across_axis, projection.face_along_axis,
                 projection.face_normal):
        assert math.hypot(*axis) == pytest.approx(1.0, abs=1e-9)


def test_forward_mapped_reviewed_centres_are_the_measured_assembly_centres():
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, ROTATED_PLACEMENTS["combined"])
    transform = rigid_transform_from_placement(placed.placement)
    measurement = measure_placed_face(placed.geometry, group, transform)
    # E_H local face plane is y=0; the reviewed face-frame points are (45, 30) and (45, 120).
    expected_assembly = sorted(
        transform.forward_point((45.0, 0.0, along)) for along in (30.0, 120.0))
    assert len(measurement.assembly_centres_mm) == len(expected_assembly)
    for actual, expected in zip(measurement.assembly_centres_mm, expected_assembly):
        assert actual == pytest.approx(expected, abs=1e-9)


def test_outer_vertical_face_rotates_too():
    validated = _validated_cl004()
    group = _group(face=FACE_OUTER_VERTICAL, centres=((30.0, 45.0), (120.0, 45.0)))
    placed = _placed(validated, group, MemberPlacement(rotation_x=90.0))
    result = verify_member_hole_consistency(placed, group, placed.geometry.member_face_result)
    assert result.status == CONSISTENCY_VERIFIED
    projection = project_placed_member_face_holes(placed)
    assert [(h.face_x_mm, h.face_y_mm) for h in projection.holes] == [
        (45.0, 30.0), (45.0, 120.0)]
    assert projection.face == FACE_OUTER_VERTICAL


# ======================================================================================
# 3. Visibility classification.
# ======================================================================================
def test_connection_elevation_visibility_is_explicit():
    assert connection_elevation_visibility((1.0, 0.0, 0.0)) == VISIBILITY_FACE_ON
    assert connection_elevation_visibility((-1.0, 0.0, 0.0)) == VISIBILITY_FACE_ON
    assert connection_elevation_visibility((0.0, -1.0, 0.0)) == VISIBILITY_EDGE_ON
    assert connection_elevation_visibility((0.0, 0.0, 1.0)) == VISIBILITY_EDGE_ON
    assert connection_elevation_visibility(
        (0.612372, -0.739199, -0.28033)) == VISIBILITY_OBLIQUE


def test_each_rotation_reports_the_elevation_visibility():
    expected = {
        "rx90": VISIBILITY_EDGE_ON,   # -Y -> -Z
        "ry90": VISIBILITY_EDGE_ON,   # -Y -> -Y
        "rz90": VISIBILITY_FACE_ON,   # -Y -> +X
        "rx180": VISIBILITY_EDGE_ON,  # -Y -> +Y
        "ry180": VISIBILITY_EDGE_ON,  # -Y -> -Y
        "rz180": VISIBILITY_EDGE_ON,  # -Y -> +Y
        "combined": VISIBILITY_OBLIQUE,
    }
    for label, placement in ROTATED_PLACEMENTS.items():
        projection = project_placed_member_face_holes(
            _placed(_validated_cl004(), _group(), placement))
        assert projection.connection_elevation_visibility == expected[label], label


# ======================================================================================
# 4. Incorrect / missing / ambiguous geometry.
# ======================================================================================
def test_a_declared_transform_that_disagrees_with_the_solid_fails():
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, MemberPlacement(x=10.0, y=20.0, z=30.0))
    mismatched = dataclasses.replace(placed, placement=MemberPlacement())
    result = verify_member_hole_consistency(
        mismatched, group, placed.geometry.member_face_result)
    assert result.status != CONSISTENCY_VERIFIED
    with pytest.raises(MemberFaceProjectionError):
        project_placed_member_face_holes(mismatched)


def test_an_invalid_placement_is_reported_unverified():
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, MemberPlacement())
    invalid = SimpleNamespace(
        x=0.0, y=0.0, z=0.0,
        rotation_x=float("nan"), rotation_y=0.0, rotation_z=0.0)
    broken = dataclasses.replace(placed, placement=invalid)
    result = verify_member_hole_consistency(
        broken, group, placed.geometry.member_face_result)
    assert result.status == CONSISTENCY_UNVERIFIED
    assert any(finding.code == "MEMBER_HOLE_TRANSFORM_INVALID"
               for finding in result.findings)


def test_a_solid_that_does_not_carry_the_face_is_refused():
    validated = _validated_cl004()
    group = _group()
    placed = _placed(validated, group, MemberPlacement())
    transform = rigid_transform_from_placement(placed.placement)
    plain_box = SimpleNamespace(solid=cq.Workplane("XY").box(90, 90, 165))
    with pytest.raises(MemberHoleFaceSelectionError, match="absent"):
        select_placed_member_face(plain_box, group, transform)
    with pytest.raises(MemberHoleFaceSelectionError):
        measure_placed_face_holes(plain_box, group, transform)


# ======================================================================================
# 5. A rotated member on the real generated assembly drawing.
# ======================================================================================
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    prepared = _prepare()
    root = tmp_path_factory.mktemp("ea-member-rotation")
    workflow, acceptance, package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    return prepared, workflow, acceptance, package, root


@pytest.mark.parametrize("label", ["rz90", "rx90", "combined"])
def test_a_rotated_member_is_drawn_and_7ag_verifies_the_circles(built, tmp_path, label):
    from app.drawing_generator.interface import (
        generate_multi_member_connection_fabrication_drawing_pdf,
    )

    _prepared, workflow, acceptance, _package, _root = built
    assert acceptance.status == "ACCEPTED"
    assembly, _cl004 = _assembly_cl004(workflow)
    rotated = _rotated_assembly(assembly, ROTATED_PLACEMENTS[label])
    # The recorded filename must carry the connection identity 7AG checks.
    connection_id = workflow.connection_records[0].dispatch_result.connection_id
    path = tmp_path / f"{connection_id}-fabrication.pdf"
    generate_multi_member_connection_fabrication_drawing_pdf(
        rotated, path, date=None)

    text = _text(path)
    assert "MEMBER FACE — CL004" in text
    assert "ROTATION: " in text
    assert "FACE VIEW: FACE-ON (HOLES PROJECTED)" in text
    assert "ELEVATION HOLES: NOT PROJECTED" in text
    projection = assembly_member_hole_projections(rotated)[0]
    assert [(h.face_x_mm, h.face_y_mm) for h in projection.holes] == [
        (45.0, 30.0), (45.0, 120.0)]

    original = workflow.connection_records[0].dispatch_result
    dispatch = DrawingDispatchResult(
        connection_id=original.connection_id,
        decision=original.decision,
        output_status=original.output_status,
        requested_formats=(DRAWING_FORMAT_PDF,),
        generated_files=(path,),
        generation_error=None,
        catalogue_version=original.catalogue_version,
        reference_identity=original.reference_identity,
    )
    verification = verify_drawing_artifact(dispatch, assembly=rotated)
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    check = next(c for c in verification.checks
                 if c.code == CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE)
    assert check.status == CHECK_PASSED

    content = PdfReader(str(path)).pages[0].get_contents().get_data()
    circles = _circle_paths_from_content(content)
    assert len(_expected_circles(projection)) == 2
    assert any(abs(radius - _expected_circles(projection)[0][2]) < 0.02
               for _x, _y, radius in circles)


def test_a_tampered_circle_on_a_rotated_sheet_fails(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly, _cl004 = _assembly_cl004(workflow)
    rotated = _rotated_assembly(assembly, ROTATED_PLACEMENTS["rz90"])
    projection = assembly_member_hole_projections(rotated)[0]
    text = " ".join((
        "MEMBER FACE — CL004",
        "FACE: 90 × 165 × 10 mm",
        "HOLES: 2 × Ø18",
        "CENTRES: (45, 30) | (45, 120)",
        "VIEW: OUTER_HORIZONTAL",
    ))
    # A minimal fabricated text cannot pass: the full evidence set is required.
    styled = _styled_circle_stream(
        _expected_circles(projection), projection.hole_visibility)
    check = _member_face_projection_check(
        _FakeReader(styled), text, rotated)
    assert check.status == CHECK_FAILED
    # With the full expected text present, a moved circle still fails the VECTOR check.
    full_text = " ".join(_expected_member_face_projection_strings(projection))
    circles = list(_expected_circles(projection))
    x, y, radius = circles[0]
    circles[0] = (x + 5.0, y, radius)
    check = _member_face_projection_check(
        _FakeReader(_styled_circle_stream(circles, projection.hole_visibility)),
        full_text, rotated)
    assert check.status == CHECK_FAILED
    # The untouched circles with the same text and line convention PASS, proving the
    # failure was the movement.
    check = _member_face_projection_check(
        _FakeReader(styled), full_text, rotated)
    assert check.status == CHECK_PASSED
