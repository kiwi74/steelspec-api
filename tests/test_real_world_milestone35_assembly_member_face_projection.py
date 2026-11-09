"""MILESTONE 35 — ASSEMBLY PROJECTION OF REVIEWED MEMBER-FACE HOLES.

The reviewed member-hole answer here is the SAME SYNTHETIC fixture used by milestones
31, 32 and 34. It proves the assembly-drawing capability; it does NOT decide the real
Selby CL004 face/leg mapping, its 38|37 datum or the CL004-to-PL008 attachment offset.
No synthetic value is applied to the real Selby review record.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-member-face-projection.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-member-face-projection-placeholder-not-a-credential")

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
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_VERIFIED,
    _circle_paths_from_content,
    _member_face_projection_check,
    verify_drawing_artifact,
)
from app.cad_engine.interface import GeneratedMemberGeometry  # noqa: E402
from app.cad_engine.member_face_holes import cut_member_face_holes  # noqa: E402
from app.cad_engine.member_face_projection import (  # noqa: E402
    MEMBER_FACE_VIEW_ORIGIN_MM,
    MEMBER_FACE_VIEW_SCALE,
    MemberFaceProjectionError,
    assembly_member_hole_projections,
    project_placed_member_face_holes,
)
from app.cad_engine.member_hole_group import (  # noqa: E402
    FACE_OUTER_HORIZONTAL,
    FACE_OUTER_VERTICAL,
)
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from app.cad_engine.assembly import PlacedMember  # noqa: E402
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


def _text(path: Path) -> str:
    return " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages).split())


def _assembly_cl004(workflow):
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    members = getattr(assembly, "members", None) or (
        getattr(assembly, "member_a", None), getattr(assembly, "member_b", None))
    return assembly, next(
        member for member in members
        if member is not None and member.mark == "CL004")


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


class _FakeContents:
    def __init__(self, data: bytes):
        self._data = data

    def get_data(self) -> bytes:
        return self._data


class _FakePage:
    def __init__(self, data: bytes):
        self._contents = _FakeContents(data)

    def get_contents(self):
        return self._contents


class _FakeReader:
    def __init__(self, data: bytes):
        self.pages = [_FakePage(data)]


def _circle_stream(circles) -> bytes:
    """A ReportLab-shaped content stream: `m` + four cubic Bézier `c` segments per circle."""
    kappa = 0.5522847498307936
    commands: list[str] = []
    for centre_x, centre_y, radius in circles:
        x, y, r, k = centre_x, centre_y, radius, radius * kappa
        commands.append(f"{x + r:.4f} {y:.4f} m")
        commands.append(f"{x + r:.4f} {y + k:.4f} {x + k:.4f} {y + r:.4f} {x:.4f} {y + r:.4f} c")
        commands.append(f"{x - k:.4f} {y + r:.4f} {x - r:.4f} {y + k:.4f} {x - r:.4f} {y:.4f} c")
        commands.append(f"{x - r:.4f} {y - k:.4f} {x - k:.4f} {y - r:.4f} {x:.4f} {y - r:.4f} c")
        commands.append(f"{x + k:.4f} {y - r:.4f} {x + r:.4f} {y - k:.4f} {x + r:.4f} {y:.4f} c")
        commands.append("S")
    return "\n".join(commands).encode("latin-1")


def _expected_circles(projection):
    points_per_mm = 72.0 / 25.4
    origin_x, origin_y = MEMBER_FACE_VIEW_ORIGIN_MM
    return [
        (
            (origin_x + hole.face_x_mm * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
            (origin_y + hole.face_y_mm * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
            (hole.diameter_mm / 2.0 * MEMBER_FACE_VIEW_SCALE) * points_per_mm,
        )
        for hole in projection.holes
    ]


# ======================================================================================
# 1. The projection is measured from the PLACED solid and its explicit transform.
# ======================================================================================
def test_the_placed_face_holes_are_projected_in_the_face_frame():
    projection = project_placed_member_face_holes(
        _placed(_validated_cl004(), _group(), MemberPlacement()))
    assert projection is not None
    assert projection.member_mark == "CL004"
    assert projection.face == FACE_OUTER_HORIZONTAL
    assert projection.datum_end == "START"
    assert projection.face_normal == (0.0, -1.0, 0.0)
    assert projection.width_mm == 90.0
    assert projection.length_mm == 165.0
    assert projection.thickness_mm == 10.0
    assert [(h.face_x_mm, h.face_y_mm, h.diameter_mm) for h in projection.holes] == [
        (45.0, 30.0, 18.0), (45.0, 120.0, 18.0)]
    assert projection.provenance == "HUMAN_REVIEWED"
    assert projection.source_citation == FIXTURE_CITATION
    assert projection.consistency_status == "VERIFIED"


def test_a_translation_preserves_the_face_frame_and_is_recorded():
    placed = _placed(
        _validated_cl004(), _group(),
        MemberPlacement(x=10.0, y=20.0, z=30.0))
    projection = project_placed_member_face_holes(placed)
    assert projection.placement_mm == (10.0, 20.0, 30.0)
    assert [(h.face_x_mm, h.face_y_mm) for h in projection.holes] == [
        (45.0, 30.0), (45.0, 120.0)]
    # The PLACED solid really carries the holes at the translated project coordinates.
    measured = [
        wire.Center().toTuple()
        for wire in placed.geometry.solid.faces("<Y").val().innerWires()
    ]
    assert sorted((round(x, 6), round(z, 6)) for x, _y, z in measured) == [
        (55.0, 60.0), (55.0, 150.0)]


def test_the_other_supported_face_projects_with_its_own_normal():
    validated = _validated_cl004()
    group = _group(face=FACE_OUTER_VERTICAL, centres=((30.0, 45.0), (120.0, 45.0)))
    projection = project_placed_member_face_holes(
        _placed(validated, group, MemberPlacement()))
    assert projection.face == FACE_OUTER_VERTICAL
    assert projection.face_normal == (-1.0, 0.0, 0.0)
    assert [(h.face_x_mm, h.face_y_mm) for h in projection.holes] == [
        (45.0, 30.0), (45.0, 120.0)]


def test_a_supported_rotation_is_projected_through_the_rigid_transform():
    placed = _placed(
        _validated_cl004(), _group(), MemberPlacement(rotation_z=90.0))
    projection = project_placed_member_face_holes(placed)
    assert projection.placement_rotation_deg == (0.0, 0.0, 90.0)
    assert projection.face_normal == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    assert [(h.face_x_mm, h.face_y_mm) for h in projection.holes] == [
        (45.0, 30.0), (45.0, 120.0)]
    assert projection.connection_elevation_visibility == "FACE_ON"


def test_a_declared_transform_that_does_not_match_the_placed_solid_is_refused():
    placed = _placed(
        _validated_cl004(), _group(),
        MemberPlacement(x=10.0, y=20.0, z=30.0))
    mismatched = dataclasses.replace(placed, placement=MemberPlacement())
    with pytest.raises(MemberFaceProjectionError, match="consistency is FAILED"):
        project_placed_member_face_holes(mismatched)


def test_no_reviewed_group_projects_nothing():
    validated = _validated_cl004()
    geometry = GeneratedMemberGeometry(
        mark=validated.mark, section_name=validated.section,
        section_family="EA", length_mm=validated.length_mm,
        solid=cut_member_face_holes(validated, 1, _group()).member_solid)
    placed = PlacedMember(
        mark=validated.mark, geometry=geometry, placement=MemberPlacement(),
        validated_member=validated, quantity=1)
    assert project_placed_member_face_holes(placed) is None


# ======================================================================================
# 2. The real workflow assembly and the generated connection drawing.
# ======================================================================================
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    prepared = _prepare()
    root = tmp_path_factory.mktemp("ea-member-face-projection")
    workflow, acceptance, package = _resolve(
        prepared, root, _resolutions(prepared.exception.connection_tasks[0]))
    return prepared, workflow, acceptance, package, root


def test_the_workflow_assembly_carries_one_projection(built):
    _prepared, workflow, acceptance, _package, _root = built
    assert acceptance.status == "ACCEPTED"
    assembly, cl004 = _assembly_cl004(workflow)
    projections = assembly_member_hole_projections(assembly)
    assert len(projections) == 1
    assert projections[0].member_mark == "CL004"
    assert cl004.geometry.member_face_result is not None


def test_the_connection_drawing_carries_the_projection_and_7ag_verifies_it(built):
    _prepared, workflow, acceptance, _package, _root = built
    assert acceptance.status == "ACCEPTED"
    dispatch = workflow.connection_records[0].dispatch_result
    artifact = dispatch.generated_files[0]
    text = _text(artifact)
    for needle in (
        "MEMBER FACE — CL004",
        "FACE: 90 × 165 × 10 mm",
        "HOLES: 2 × Ø18",
        "CENTRES: (45, 30) | (45, 120)",
        "VIEW: OUTER_HORIZONTAL",
        "NORMAL: -Y",
        "DATUM: START",
        "PLACEMENT: X 0 Y 0 Z 0 mm (TRANSLATION)",
        "ELEVATION: EDGE_ON",
        "ELEVATION HOLES: NOT PROJECTED",
        "FACE VIEW: FACE-ON (HOLES PROJECTED)",
        "PROJECTION: PLACED MEMBER SOLID",
        "REVIEW PROVENANCE: HUMAN_SUPPLEMENTED",
        "ASSEMBLY/DETAIL CONSISTENCY: VERIFIED",
    ):
        assert needle in text, needle

    verification = verify_drawing_artifact(
        dispatch, assembly=workflow.connection_records[0].pipeline.reviewed_assembly,
        single_part_expectations=dispatch.single_part_expectations)
    assert verification.verification_status == VERIFICATION_STATUS_VERIFIED
    projection_check = next(
        check for check in verification.checks
        if check.code == CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE)
    assert projection_check.status == CHECK_PASSED
    assert "circular vector path(s)" in projection_check.detail

    # The drawn circles are genuinely in the artifact — not only a text line.
    content = PdfReader(str(artifact)).pages[0].get_contents().get_data()
    circles = _circle_paths_from_content(content)
    assert any(abs(radius - _expected_circles(
        assembly_member_hole_projections(
            workflow.connection_records[0].pipeline.reviewed_assembly)[0])[0][2]) < 0.02
        for _x, _y, radius in circles)


# ======================================================================================
# 3. Negative controls: missing, misplaced, duplicated and tampered projections.
# ======================================================================================
def _projection_and_text(built):
    _prepared, workflow, _acceptance, _package, _root = built
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    dispatch = workflow.connection_records[0].dispatch_result
    projection = assembly_member_hole_projections(assembly)[0]
    text = _text(dispatch.generated_files[0])
    return assembly, projection, text


def test_the_recomputed_circles_pass_the_vector_check(built):
    assembly, projection, text = _projection_and_text(built)
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(_expected_circles(projection))), text, assembly)
    assert check is not None and check.status == CHECK_PASSED


def test_a_missing_projected_circle_fails(built):
    assembly, projection, text = _projection_and_text(built)
    circles = _expected_circles(projection)[:-1]
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(circles)), text, assembly)
    assert check.status == CHECK_FAILED
    assert "missing, duplicated, misplaced or tampered" in check.detail


def test_a_misplaced_projected_circle_fails(built):
    assembly, projection, text = _projection_and_text(built)
    circles = list(_expected_circles(projection))
    x, y, radius = circles[0]
    circles[0] = (x + 5.0, y, radius)
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(circles)), text, assembly)
    assert check.status == CHECK_FAILED


def test_a_duplicated_projected_circle_fails(built):
    assembly, projection, text = _projection_and_text(built)
    circles = list(_expected_circles(projection))
    circles.append(circles[0])
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(circles)), text, assembly)
    assert check.status == CHECK_FAILED


def test_a_tampered_hole_radius_fails(built):
    assembly, projection, text = _projection_and_text(built)
    circles = list(_expected_circles(projection))
    x, y, radius = circles[0]
    circles[0] = (x, y, radius * 1.5)
    check = _member_face_projection_check(
        _FakeReader(_circle_stream(circles)), text, assembly)
    assert check.status == CHECK_FAILED


def test_missing_projection_evidence_in_a_generated_artifact_fails_7ag(built, tmp_path):
    """A connection sheet generated WITHOUT the face view is not accepted by 7AG."""
    from app.drawing_generator.interface import (
        generate_multi_member_connection_fabrication_drawing_pdf,
    )

    _prepared, workflow, _acceptance, _package, _root = built
    assembly, cl004 = _assembly_cl004(workflow)
    stripped_geometry = dataclasses.replace(
        cl004.geometry, member_hole_group=None, member_face_result=None)
    stripped_assembly = dataclasses.replace(
        assembly,
        members=tuple(
            dataclasses.replace(member, geometry=stripped_geometry)
            if member.mark == "CL004" else member
            for member in assembly.members))
    path = tmp_path / "no-face-view.pdf"
    generate_multi_member_connection_fabrication_drawing_pdf(
        stripped_assembly, path, date=None)
    assert "MEMBER FACE — CL004" not in _text(path)

    original_dispatch = workflow.connection_records[0].dispatch_result
    stripped_dispatch = DrawingDispatchResult(
        connection_id=original_dispatch.connection_id,
        decision=original_dispatch.decision,
        output_status=original_dispatch.output_status,
        requested_formats=(DRAWING_FORMAT_PDF,),
        generated_files=(path,),
        generation_error=None,
        catalogue_version=original_dispatch.catalogue_version,
        reference_identity=original_dispatch.reference_identity,
    )
    verification = verify_drawing_artifact(
        stripped_dispatch, assembly=assembly)
    assert verification.verification_status == VERIFICATION_STATUS_FAILED
    projection_check = next(
        check for check in verification.checks
        if check.code == CHECK_MEMBER_FACE_PROJECTION_VERIFIABLE)
    assert projection_check.status == CHECK_FAILED


def test_a_group_without_the_carried_cut_result_fails_closed(built):
    """A reviewed group on a placed member with no carried cut result is never projected."""
    _prepared, workflow, _acceptance, _package, _root = built
    _assembly, cl004 = _assembly_cl004(workflow)
    uncut_geometry = dataclasses.replace(cl004.geometry, member_face_result=None)
    uncut = dataclasses.replace(cl004, geometry=uncut_geometry)
    with pytest.raises(MemberFaceProjectionError, match="local cut result"):
        project_placed_member_face_holes(uncut)
