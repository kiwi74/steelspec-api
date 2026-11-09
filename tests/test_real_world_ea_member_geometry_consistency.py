"""MILESTONE 34 — SHARED MEMBER GEOMETRY AND ASSEMBLY/DETAIL CONSISTENCY.

The reviewed member-hole answer is synthetic and isolated. It proves the geometry
lifecycle (one cut before placement) and the consistency verifier; it does not decide
the real Selby CL004 face/leg, datum or attachment offset.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-member-consistency.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-member-consistency-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.assembly import PlacedMember  # noqa: E402
from app.cad_engine.member_face_holes import cut_member_face_holes  # noqa: E402
from app.cad_engine.member_geometry_consistency import (  # noqa: E402
    CONSISTENCY_FAILED,
    CONSISTENCY_UNVERIFIED,
    CONSISTENCY_VERIFIED,
    verify_member_hole_consistency,
)
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from tests.test_real_world_ea_member_face_holes import (  # noqa: E402
    _group,
    _validated_cl004,
)
from tests.test_real_world_ea_member_hole_workflow import (  # noqa: E402
    _prepare,
    _resolve,
    _resolutions,
)
from tests.test_real_world_selby_sheet_005_complete import _build as _build_selby  # noqa: E402


def _assembly_cl004(workflow):
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    members = getattr(assembly, "members", None)
    if members is None:
        members = (
            getattr(assembly, "member_a", None),
            getattr(assembly, "member_b", None),
        )
    return next(member for member in members
                if member is not None and member.mark == "CL004")


def _local_and_placed_geometry():
    validated = _validated_cl004()
    group = _group()
    local = cut_member_face_holes(validated, 1, group)
    from app.cad_engine.interface import GeneratedMemberGeometry

    geometry = GeneratedMemberGeometry(
        mark=validated.mark, section_name=validated.section,
        section_family="EA", length_mm=validated.length_mm,
        solid=local.member_solid, member_hole_group=group,
        member_face_result=local)
    return validated, group, local, geometry


def _placed(validated, geometry, local, placement):
    placed_geometry = place_member_geometry(geometry, placement)
    return PlacedMember(
        mark=validated.mark, geometry=placed_geometry, placement=placement,
        validated_member=validated, quantity=1), placed_geometry


# ======================================================================================
# 1. The integrated workflow shares one cut geometry.
# ======================================================================================
def test_the_integrated_workflow_places_the_same_two_holes(tmp_path):
    prepared = _prepare()
    workflow, acceptance, package = _resolve(
        prepared, tmp_path, _resolutions(prepared.exception.connection_tasks[0]))
    assert acceptance.status == "ACCEPTED"
    assert package.status == "READY"
    cl004 = _assembly_cl004(workflow)
    assert len(cl004.geometry.solid.faces("<Y").val().innerWires()) == 2
    result = cl004.geometry.member_face_result
    group = cl004.geometry.member_hole_group
    assert result is not None and group is not None
    verified = verify_member_hole_consistency(cl004, group, result)
    assert verified.status == CONSISTENCY_VERIFIED
    assert verified.local_holes == verified.placed_holes
    assert [(h.face_x_mm, h.face_y_mm, h.diameter_mm)
            for h in verified.placed_holes] == [
        (45.0, 30.0, 18.0), (45.0, 120.0, 18.0)]

    part = next(item for item in package.items if item.piece_mark == "CL004")
    text = " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(
            str(Path(package.manifest_path).parent / part.packaged_path)).pages).split())
    assert "ASSEMBLY/DETAIL CONSISTENCY: VERIFIED" in text
    assert "REVIEW PROVENANCE: HUMAN_SUPPLEMENTED" in text
    assert "HOLES: 2 × Ø18" in text


# ======================================================================================
# 2. The old zero-hole assembly versus two-hole detail fails.
# ======================================================================================
@pytest.fixture(scope="module")
def real_selby(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("ea-member-consistency-real"))


def test_the_old_zero_hole_assembly_fails_consistency(real_selby):
    cl004 = _assembly_cl004(real_selby.workflow)
    assert len(cl004.geometry.solid.faces("<Y").val().innerWires()) == 0
    group = _group()
    local = cut_member_face_holes(cl004.validated_member, cl004.quantity, group)
    assert len(local.measured_holes) == 2
    verified = verify_member_hole_consistency(cl004, group, local)
    assert verified.status == CONSISTENCY_FAILED
    assert len(verified.local_holes) == 2
    assert len(verified.placed_holes) == 0
    codes = {finding.code for finding in verified.findings}
    assert "MEMBER_HOLE_CARRIED_DETAIL" in codes
    assert "MEMBER_HOLE_PLACED_HOLES" in codes


# ======================================================================================
# 3. Missing evidence is UNVERIFIED; identity gaps fail.
# ======================================================================================
def test_missing_evidence_is_unverified():
    result = verify_member_hole_consistency(None, None, None)
    assert result.status == CONSISTENCY_UNVERIFIED
    assert any(finding.code == "MEMBER_HOLE_EVIDENCE_MISSING"
               for finding in result.findings)


@pytest.mark.parametrize("changes", [
    {"member_mark": "OTHER"},
    {"section_name": "100X10EA"},
    {"length_mm": 166.0},
    {"quantity": 2},
    {"source_page": 6},
])
def test_identity_or_source_gaps_fail_consistency(changes):
    validated, group, local, geometry = _local_and_placed_geometry()
    wrong = dataclasses.replace(group, **changes)
    placement = MemberPlacement()
    placed, _ = _placed(validated, geometry, local, placement)
    result = verify_member_hole_consistency(placed, wrong, local)
    assert result.status == CONSISTENCY_FAILED


# ======================================================================================
# 4. Translation correspondence passes; rotation is explicitly unsupported.
# ======================================================================================
def test_translation_is_mapped_into_the_local_face_frame():
    validated, group, local, geometry = _local_and_placed_geometry()
    placement = MemberPlacement(x=10.0, y=20.0, z=30.0)
    placed, placed_geometry = _placed(validated, geometry, local, placement)
    result = verify_member_hole_consistency(placed, group, local)
    assert result.status == CONSISTENCY_VERIFIED
    assert result.placement_mm == (10.0, 20.0, 30.0)
    assert result.local_holes == result.placed_holes
    placed_bounds = placed_geometry.solid.val().BoundingBox()
    local_bounds = local.member_solid.val().BoundingBox()
    assert abs(placed_bounds.xmin - (local_bounds.xmin + 10.0)) < 1e-6
    assert abs(placed_bounds.ymin - (local_bounds.ymin + 20.0)) < 1e-6
    assert abs(placed_bounds.zmin - (local_bounds.zmin + 30.0)) < 1e-6


@pytest.mark.parametrize("placement", [
    MemberPlacement(rotation_z=90.0),
    MemberPlacement(rotation_x=90.0),
    MemberPlacement(rotation_y=90.0),
    MemberPlacement(rotation_x=30.0, rotation_y=45.0, rotation_z=60.0),
    MemberPlacement(x=10.0, y=20.0, z=30.0,
                    rotation_x=15.0, rotation_y=-20.0, rotation_z=75.0),
])
def test_supported_rigid_rotations_are_verified(placement):
    """The full rigid transform is mapped forward/inverse; rotation is not refused."""
    validated, group, local, geometry = _local_and_placed_geometry()
    placed, _ = _placed(validated, geometry, local, placement)
    result = verify_member_hole_consistency(placed, group, local)
    assert result.status == CONSISTENCY_VERIFIED
    assert result.local_holes == result.placed_holes
    assert result.placement_rotation_deg == (
        placement.rotation_x, placement.rotation_y, placement.rotation_z)


def test_forward_and_inverse_transforms_round_trip():
    from app.cad_engine.rigid_transform import rigid_transform_from_placement

    transform = rigid_transform_from_placement(
        MemberPlacement(10.0, 20.0, 30.0, 30.0, 45.0, 60.0))
    for point in ((0.0, 0.0, 0.0), (45.0, 0.0, 30.0), (90.0, 90.0, 165.0),
                  (-12.5, 7.25, 100.0)):
        mapped = transform.forward_point(point)
        back = transform.inverse_point(mapped)
        assert all(abs(a - b) < 1e-9 for a, b in zip(back, point))
    direction = transform.forward_direction((0.0, -1.0, 0.0))
    back_direction = transform.inverse_direction(direction)
    assert all(abs(a - b) < 1e-9 for a, b in zip(back_direction, (0.0, -1.0, 0.0)))


def test_a_declared_placement_that_disagrees_with_the_placed_solid_fails():
    validated, group, local, geometry = _local_and_placed_geometry()
    placed, _ = _placed(
        validated, geometry, local, MemberPlacement(x=10.0, y=20.0, z=30.0))
    mismatched = dataclasses.replace(placed, placement=MemberPlacement())
    result = verify_member_hole_consistency(mismatched, group, local)
    assert result.status == CONSISTENCY_FAILED
    assert any(finding.code == "MEMBER_HOLE_PLACED_FACE"
               for finding in result.findings)
