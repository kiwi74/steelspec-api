"""COLLISION-FREE MEMBER LABELS ON THE MULTI-MEMBER CONNECTION ELEVATION.

WHAT THIS PROVES
================
  * The two known Selby collisions are resolved: VIEW A-A's PL008/CL004 and VIEW B-B's
    PL018/PL032/PL025 labels are pairwise disjoint, outside every member/plate rectangle,
    and each is tied to its own member by a leader line (or sits directly above it).
  * The placement is reusable: a synthetic crowded layout is either placed without overlap
    or refused with a DrawingValidationError — never silently overlapped.
  * Geometry is untouched: the projected member/plate boxes are still the solids' own
    BoundingBox() projections, and the generated sheets still carry the same dimensions,
    hole call-outs, material list, source hash and notes.
  * The completed Selby package still passes 7AS.

WHAT THIS DOES NOT PROVE
========================
Package acceptance is deliverable usability, not engineering correctness. The labels are
verified by geometry, not by an engineering review of the steel.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://labels.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "labels-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.drawing_generator import pdf_builder as pb  # noqa: E402
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import (  # noqa: E402
    _7as,
    _build,
    _connection_items,
)


@pytest.fixture(scope="module")
def sheet(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("label-layout"))


def _assembly_and_projection(sheet, suffix: str):
    record = next(
        record for record in sheet.workflow.connection_records
        if record.pipeline is not None
        and record.pipeline.reviewed_assembly.connection.connection_id.endswith(suffix)
    )
    assembly = record.pipeline.reviewed_assembly
    projection = pb._elevation_projection(assembly, pb.ELEVATION_ORIGIN_MM)
    return assembly, projection


def _placements(projection):
    x_end = projection.to_page_x(projection.z_max)
    title_box, dimension_box, bounds = pb._label_layout_boxes(
        projection, pb.ELEVATION_ORIGIN_MM, x_end)
    return pb._place_member_labels(
        projection, title_box=title_box, dimension_box=dimension_box, bounds=bounds)


def _geometry_boxes(projection):
    return tuple(box for _mark, box in projection.member_boxes) + (projection.plate_box,)


def _on_box_edge(point, box, tolerance=0.01):
    x, y = point
    on_vertical = (abs(x - box[0]) <= tolerance or abs(x - box[2]) <= tolerance) \
        and box[1] - tolerance <= y <= box[3] + tolerance
    on_horizontal = (abs(y - box[1]) <= tolerance or abs(y - box[3]) <= tolerance) \
        and box[0] - tolerance <= x <= box[2] + tolerance
    return on_vertical or on_horizontal


def _assert_no_overlap(placements, projection):
    for index, first in enumerate(placements):
        for second in placements[index + 1:]:
            assert not pb._rects_overlap(first.box, second.box), \
                f"{first.mark} overlaps {second.mark}"
        for box in _geometry_boxes(projection):
            assert not pb._rects_overlap(first.box, box), \
                f"{first.mark} overlaps member/plate geometry"
        title_box, dimension_box, _bounds = pb._label_layout_boxes(
            projection, pb.ELEVATION_ORIGIN_MM, projection.to_page_x(projection.z_max))
        assert not pb._rects_overlap(first.box, title_box)
        assert not pb._rects_overlap(first.box, dimension_box)


def _assert_associated(placements, projection):
    member_by_mark = dict(projection.member_boxes)
    assert {p.mark for p in placements} == set(member_by_mark)
    for placement in placements:
        member_box = member_by_mark[placement.mark]
        if placement.leader is not None:
            assert _on_box_edge(placement.leader[2:], member_box), placement.mark
        else:
            assert abs((placement.box[0] + placement.box[2]) / 2
                       - (member_box[0] + member_box[2]) / 2) <= 0.01
            assert placement.box[1] >= member_box[3]


# ======================================================================================
# 1. The two known collisions.
# ======================================================================================
class TestTheKnownCollisions:
    def test_view_a_a_labels_are_disjoint_and_associated(self, sheet):
        _assembly, projection = _assembly_and_projection(sheet, "VIEW-AA")
        placements = _placements(projection)
        _assert_no_overlap(placements, projection)
        _assert_associated(placements, projection)
        by_mark = {p.mark: p for p in placements}
        assert not pb._rects_overlap(by_mark["PL008"].box, by_mark["CL004"].box)
        assert not pb._rects_overlap(by_mark["PL008"].box, by_mark["005"].box)
        assert not pb._rects_overlap(by_mark["CL004"].box, by_mark["005"].box)
        # The old defect: these labels sat inside/over the 005 carrier rectangle.
        carrier = dict(projection.member_boxes)["005"]
        assert not pb._rects_overlap(by_mark["PL008"].box, carrier)
        assert not pb._rects_overlap(by_mark["CL004"].box, carrier)

    def test_view_b_b_labels_are_disjoint_and_associated(self, sheet):
        _assembly, projection = _assembly_and_projection(sheet, "VIEW-BB")
        placements = _placements(projection)
        _assert_no_overlap(placements, projection)
        _assert_associated(placements, projection)
        by_mark = {p.mark: p for p in placements}
        for first, second in (("PL018", "PL032"), ("PL018", "PL025"),
                              ("PL032", "PL025")):
            assert not pb._rects_overlap(by_mark[first].box, by_mark[second].box)
        carrier = dict(projection.member_boxes)["005"]
        for mark in ("PL018", "PL032", "PL025"):
            assert not pb._rects_overlap(by_mark[mark].box, carrier)

    def test_every_label_has_a_leader_or_sits_directly_above(self, sheet):
        for suffix in ("VIEW-AA", "VIEW-BB"):
            _assembly, projection = _assembly_and_projection(sheet, suffix)
            for placement in _placements(projection):
                if placement.leader is None:
                    member = dict(projection.member_boxes)[placement.mark]
                    assert abs((placement.box[0] + placement.box[2]) / 2
                               - (member[0] + member[2]) / 2) <= 0.01
                else:
                    assert _on_box_edge(
                        placement.leader[2:],
                        dict(projection.member_boxes)[placement.mark])


# ======================================================================================
# 2. Geometry and dimensions are untouched.
# ======================================================================================
class TestGeometryIsUnchanged:
    def test_the_projection_boxes_are_the_solids_own_boxes(self, sheet):
        for suffix in ("VIEW-AA", "VIEW-BB"):
            assembly, projection = _assembly_and_projection(sheet, suffix)
            for member in assembly.members:
                bbox = member.geometry.solid.val().BoundingBox()
                expected = (projection.to_page_x(bbox.zmin), projection.to_page_y(bbox.ymin),
                            projection.to_page_x(bbox.zmax), projection.to_page_y(bbox.ymax))
                actual = dict(projection.member_boxes)[member.mark]
                assert actual == pytest.approx(expected, abs=1e-9), member.mark

    def test_the_generated_sheets_still_carry_their_dimensions_and_holes(self, sheet):
        texts = {item.source_filename: "\n".join(
            page.extract_text() or "" for page in
            PdfReader(str(sheet.package_dir / "drawings" / item.filename)).pages)
            for item in _connection_items(sheet.package)}
        aa = next(text for name, text in texts.items() if "VIEW-AA" in name)
        bb = next(text for name, text in texts.items() if "VIEW-BB" in name)
        for needle in ("5017", "180", "340", "20", "HOLES: 4 × Ø22", "PLATE: 180 × 340 × 20 mm"):
            assert needle in aa, needle
        for needle in ("5027", "160", "298", "10", "HOLES: 2 × Ø18", "PLATE: 160 × 298 × 10 mm"):
            assert needle in bb, needle


# ======================================================================================
# 3. Reusable crowding behaviour.
# ======================================================================================
def _synthetic_projection(member_boxes):
    return pb._ElevationProjection(
        member_boxes=tuple(member_boxes), plate_box=(0.0, 0.0, 10.0, 10.0),
        to_page_x=lambda z: z, to_page_y=lambda y: y,
        z_min=0.0, z_max=10.0, max_depth_page=10.0)


def _place_synthetic(member_boxes, *, bounds=(0.0, -10.0, 200.0, 28.0)):
    projection = _synthetic_projection(member_boxes)
    return pb._place_member_labels(
        projection, title_box=(0.0, 30.0, 60.0, 35.0),
        dimension_box=(0.0, -15.0, 200.0, -12.0), bounds=bounds)


class TestCrowdedLayouts:
    def test_a_moderately_crowded_layout_is_placed_without_overlap(self):
        members = [(f"M{index}", (0.0, 0.0, 10.0, 10.0)) for index in range(6)]
        placements = _place_synthetic(members)
        assert len(placements) == 6
        for index, first in enumerate(placements):
            for second in placements[index + 1:]:
                assert not pb._rects_overlap(first.box, second.box)
            for _mark, box in members:
                assert not pb._rects_overlap(first.box, box)

    def test_an_impossible_layout_is_refused_not_overlapped(self):
        members = [(f"M{index}", (0.0, 0.0, 10.0, 10.0)) for index in range(80)]
        with pytest.raises(DrawingValidationError, match="could not place"):
            _place_synthetic(members, bounds=(0.0, -1.0, 20.0, 12.0))


# ======================================================================================
# 4. The package, material list, provenance and 7AS are unchanged.
# ======================================================================================
class TestThePackageIsUnchanged:
    def test_the_material_list_notes_and_source_hash_still_print(self, sheet):
        for item in _connection_items(sheet.package):
            text = "\n".join(page.extract_text() or "" for page in
                             PdfReader(str(sheet.package_dir / "drawings" / item.filename)).pages)
            assert "SHOP MATERIAL LIST — SOURCE STATED" in text
            assert SOURCE_DOCUMENT_SHA256 in text
            assert "ALL WELDS 6 mm FWAR UNO" in text
            assert "SOURCE TOTAL" in text and "222.0" in text

    def test_the_complete_package_still_passes_7as(self, sheet):
        result = _7as(sheet)
        assert result.status == "ACCEPTED"
        assert result.summary.total_drawings == 8
        assert result.summary.accepted_drawings == 8
