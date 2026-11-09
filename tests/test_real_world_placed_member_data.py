"""PER-MEMBER DATA CARRIED THROUGH PLACEMENT — the additive `PlacedMember` fields.

WHAT THIS PROVES
================
`PlacedMember` keeps its original three fields and behaviour, and additionally carries the
7A `validated_member` and the persisted member row's own `quantity`. The geometry stays the
project-space solid; the local-frame solid is deterministically regenerable from the
validated member, so no inverse transform is ever needed.

The values must survive unchanged: mark, source references, section properties and quantity.
A missing quantity is preserved as missing — never defaulted to 1 by this path.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://placed-member-data.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "placed-member-data-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.assembly import PlacedMember  # noqa: E402
from app.cad_engine.interface import ValidatedSteelMember, generate_geometry  # noqa: E402
from app.cad_engine.placement import MemberPlacement, place_member_geometry  # noqa: E402
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_MEMBER_ROWS,
    JOURNEY_SOURCE_DRAWING_ID,
    Page5SectionMatcher,
    _page5_journey,
)

SECTION = Page5SectionMatcher.SECTIONS["310UB40"]


def _member() -> ValidatedSteelMember:
    return ValidatedSteelMember(
        mark="005",
        section="310UB40",
        length_mm=5017,
        material="300",
        orientation=None,
        connection_refs=[],
        source_refs=[{"page": 5, "drawing_id": JOURNEY_SOURCE_DRAWING_ID}],
        validation_status="extracted",
        section_properties=dict(SECTION),
    )


def test_validated_member_source_refs_section_properties_and_quantity_survive():
    member = _member()
    local = generate_geometry(member)
    placement = MemberPlacement(x=100.0, y=200.0, z=300.0)
    placed = place_member_geometry(local, placement)

    placed_member = PlacedMember(
        mark=member.mark, geometry=placed, placement=placement,
        validated_member=member, quantity=4,
    )

    assert placed_member.geometry is placed
    assert placed_member.validated_member is member
    assert placed_member.validated_member.mark == "005"
    assert placed_member.validated_member.source_refs == [
        {"page": 5, "drawing_id": JOURNEY_SOURCE_DRAWING_ID}]
    assert placed_member.validated_member.section_properties == SECTION
    assert placed_member.quantity == 4


def test_a_non_zero_placement_distinguishes_local_from_project_space_geometry():
    member = _member()
    local = generate_geometry(member)
    placement = MemberPlacement(x=100.0, y=200.0, z=300.0)
    placed = place_member_geometry(local, placement)

    local_box = local.solid.val().BoundingBox()
    placed_box = placed.solid.val().BoundingBox()

    assert placed_box.xmin - local_box.xmin == pytest.approx(100.0)
    assert placed_box.ymin - local_box.ymin == pytest.approx(200.0)
    assert placed_box.zmin - local_box.zmin == pytest.approx(300.0)

    # The local solid is regenerated deterministically from the validated member; it is
    # never recovered by transforming the project-space solid back.
    regenerated_box = generate_geometry(member).solid.val().BoundingBox()
    assert regenerated_box.xlen == pytest.approx(local_box.xlen)
    assert regenerated_box.ylen == pytest.approx(local_box.ylen)
    assert regenerated_box.zlen == pytest.approx(local_box.zlen)
    assert regenerated_box.zmin == pytest.approx(local_box.zmin)
    assert regenerated_box.zmin != pytest.approx(placed_box.zmin)


def test_a_missing_quantity_is_preserved_as_missing_not_defaulted():
    member = _member()
    placement = MemberPlacement()
    placed_member = PlacedMember(
        mark=member.mark,
        geometry=place_member_geometry(generate_geometry(member), placement),
        placement=placement,
        validated_member=member,
        quantity=None,
    )
    assert placed_member.quantity is None


def test_the_production_construction_site_passes_values_through_verbatim(monkeypatch, tmp_path):
    """The Selby 4-member journey's real construction site, with one quantity removed."""
    monkeypatch.setitem(JOURNEY_MEMBER_ROWS["005"], "quantity", None)

    journey = _page5_journey(tmp_path)
    assembly = journey.workflow.connection_records[0].pipeline.reviewed_assembly
    placed_by_mark = {member.mark: member for member in assembly.members}

    for mark in ("005", "PL018", "PL032", "PL025"):
        row = JOURNEY_MEMBER_ROWS[mark]
        placed = placed_by_mark[mark]
        assert placed.validated_member is not None
        assert placed.validated_member.mark == mark
        assert placed.validated_member.source_refs == [
            {"page": row["source_page"], "drawing_id": row["source_drawing_id"]}]
        assert placed.validated_member.section_properties["name"].lower() == \
            row["section_name"].lower()
        assert placed.quantity == row["quantity"]

    assert placed_by_mark["005"].quantity is None
