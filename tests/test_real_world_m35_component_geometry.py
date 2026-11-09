"""M35 — real Sarsfield component and connection geometry tests.

These tests read the admitted M34 package and the original design evidence
captured in it.  They are deliberately separate from the synthetic engine tests:
every assertion below is about real Sarsfield evidence.

They prove that SS-PT-0014 and SS-PT-0013 are reconstructed without inventing a
hole diameter, grade, quantity, weld requirement or connection geometry, and that
the four chemical anchors remain distinct from the two M16 8.8/S web-cleat bolts.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cad_engine.component_geometry_engine import (
    COMPLETE as COMPONENT_COMPLETE,
    ComponentContext,
    build_all_component_geometries,
    component_geometry_summary,
)
from app.cad_engine.connection_geometry_engine import (
    BOLT,
    CHEMICAL_ANCHOR,
    build_all_connection_geometries,
    connection_geometry_summary,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    FACT,
    NOT_ESTABLISHED,
)

REPO = Path(__file__).resolve().parents[1]
M34 = REPO / "artifacts" / "a006-m34-production-package"


def _read(relative: str):
    return json.loads((M34 / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def evidence():
    if not M34.is_dir():
        pytest.skip("the M34 package has not been built")
    sources = _read("registers/source-revision-register.json")["sources"]
    source_files = {
        item["source_id"]: item["file_name"] for item in sources
        if item.get("included")}
    source_roles = {
        item["source_id"]: item["role"] for item in sources
        if item.get("included")}
    plate_rows = _read("schedules/plate_schedule.json")
    connection_rows = _read("schedules/connection_schedule.json")
    bom_rows = _read("bom/bill-of-materials.json")["rows"]
    connection_ids_by_part = {
        row["steel_spec_id"]: tuple(row.get("connection_ids") or ())
        for row in bom_rows if row.get("steel_spec_id")}
    contexts = {
        "SS-PT-0014": ComponentContext(
            component_id="SS-PT-0014", fastener_kind=CHEMICAL_ANCHOR,
            conflict_id="M30B-SS-PT-0014-ANCHOR-GRADE",
            conflict_reason="the original detail prints no anchor grade"),
    }
    components = build_all_component_geometries(
        plate_rows, source_files=source_files, source_roles=source_roles,
        contexts=contexts, connection_ids_by_part=connection_ids_by_part)
    connections = build_all_connection_geometries(
        connection_rows, components=components,
        part_rows_by_id={row["part_id"]: row for row in plate_rows},
        source_files=source_files, source_roles=source_roles)
    return {
        "components": components,
        "connections": connections,
        "by_component": {item.component_id: item for item in components},
        "by_connection": {item.connection_id: item for item in connections},
        "source_files": source_files,
    }


def test_all_sixteen_components_and_twenty_six_connections(evidence):
    assert len(evidence["components"]) == 16
    assert len(evidence["connections"]) == 26
    assert [item.component_id for item in evidence["components"][:2]] == [
        "SS-PT-0014", "SS-PT-0013"]
    assert evidence["connections"][0].connection_id == "SS-CX-0024"
    summary = component_geometry_summary(evidence["components"])
    assert summary["component_count"] == 16
    assert summary["geometry_status_counts"][COMPONENT_COMPLETE] == 0
    assert summary["fabrication_ready_count"] == 0
    connection_summary = connection_geometry_summary(evidence["connections"])
    assert connection_summary["connection_count"] == 26
    assert connection_summary["fabrication_ready_count"] == 0


def test_ss_pt_0014_plate_outline_is_source_linked(evidence):
    plate = evidence["by_component"]["SS-PT-0014"]
    assert plate.outline.complete is True
    assert plate.outline.length.value == 350
    assert plate.outline.width.value == 250
    assert plate.outline.thickness.value == 10
    assert plate.outline.length.status == FACT
    assert plate.outline.length.unit == "mm"
    source = plate.outline.length.source
    assert source.file_name == "38958_60 Sarsfield Structural drawings.pdf"
    assert source.drawing_number == "S402"
    assert source.page_number == 13
    assert source.revision == "B"
    assert source.detail_reference == "41/S101"
    assert source.document_sha256 == (
        "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
    assert plate.outline.length.calculation is not None
    assert "170" in plate.outline.length.calculation


def test_ss_pt_0014_hole_centres_are_exact(evidence):
    plate = evidence["by_component"]["SS-PT-0014"]
    assert len(plate.holes) == 4
    assert [hole.centre.value for hole in plate.holes] == [
        (170.0, 40.0), (320.0, 40.0), (170.0, 210.0), (320.0, 210.0)]
    assert all(hole.kind == CHEMICAL_ANCHOR for hole in plate.holes)
    assert plate.hole_pattern_established is True
    assert plate.hole_count_field.value == 4
    assert plate.hole_count_field.status == "DERIVED"
    for hole in plate.holes:
        assert hole.centre.status == FACT
        assert hole.diameter.status == NOT_ESTABLISHED
        assert hole.diameter.value is None
    assert plate.hole_diameters_established is False


def test_ss_pt_0014_never_invents_a_hole_diameter_grade_quantity_or_weld(evidence):
    plate = evidence["by_component"]["SS-PT-0014"]
    assert plate.hole_diameters.value is None
    assert plate.fastener_field("bolt_grade").status == CONFLICTED
    assert plate.fastener_field("bolt_grade").established is False
    assert plate.grouping.status == NOT_ESTABLISHED
    assert plate.grouping.value is None
    assert plate.orientation.status == NOT_ESTABLISHED
    assert "material_grade" in plate.manufacturing_missing
    assert "quantity" in plate.manufacturing_missing
    assert "weld_evidence" in plate.manufacturing_missing
    assert "hole_diameter_mm" in plate.manufacturing_missing
    # No weld is attached to the plate itself; the connection has only the
    # separately component-associated SS-PT-0013 weld.
    connection = evidence["by_connection"]["SS-CX-0024"]
    assert all(
        weld.part_id != "SS-PT-0014" for weld in connection.welds)


def test_ss_pt_0013_cleat_geometry_stays_incomplete(evidence):
    cleat = evidence["by_component"]["SS-PT-0013"]
    assert cleat.outline.thickness.value == 10
    assert cleat.outline.thickness.status == FACT
    assert cleat.outline.length.status == NOT_ESTABLISHED
    assert cleat.outline.width.status == NOT_ESTABLISHED
    assert cleat.outline.complete is False
    assert cleat.holes == ()
    assert cleat.hole_pattern_established is False
    assert cleat.fastener_field("bolt_size").value == "M16"
    assert cleat.fastener_field("bolt_quantity").value == 2
    assert cleat.fastener_field("bolt_grade").value == "8.8"
    assert cleat.fastener_field("bolt_grade").status == FACT
    assert cleat.fastener_field("bolt_grade").established is True


def test_anchor_and_web_cleat_bolt_groups_are_distinct(evidence):
    connection = evidence["by_connection"]["SS-CX-0024"]
    assert connection.part_ids == ("SS-PT-0013", "SS-PT-0014")
    assert {group.fastener_kind for group in connection.fastener_groups} == {
        BOLT, CHEMICAL_ANCHOR}
    bolt = next(
        group for group in connection.fastener_groups
        if group.fastener_kind == BOLT)
    anchor = next(
        group for group in connection.fastener_groups
        if group.fastener_kind == CHEMICAL_ANCHOR)
    assert bolt.nominal_size.value == "M16"
    assert bolt.quantity.value == 2
    assert bolt.grade.value == "8.8"
    assert bolt.grade.status == FACT
    assert bolt.grade.established is True
    assert bolt.hole_diameter.status == NOT_ESTABLISHED
    assert bolt.positions_established is False
    assert anchor.nominal_size.value == "M16"
    assert anchor.quantity.value == 4
    assert anchor.grade.value == "8.8"
    assert anchor.grade.status == CONFLICTED
    assert anchor.grade.established is False
    assert anchor.hole_diameter.status == NOT_ESTABLISHED
    assert anchor.positions_established is True
    assert anchor.part_ids == ("SS-PT-0014",)


def test_connection_member_applicability_is_not_inferred(evidence):
    connection = evidence["by_connection"]["SS-CX-0024"]
    assert connection.connection_type.value == "bolted"
    assert connection.detail_reference.value == "41/S101"
    assert connection.interfaces_established is False
    for interface in connection.interfaces:
        assert interface.member_side.status == NOT_ESTABLISHED
        assert interface.face.status == NOT_ESTABLISHED
        assert interface.orientation.status == NOT_ESTABLISHED
    assert connection.member_association.status == NOT_ESTABLISHED


def test_component_associated_weld_is_not_a_connection_weld(evidence):
    connection = evidence["by_connection"]["SS-CX-0024"]
    welds = [weld for weld in connection.welds
             if weld.association == "COMPONENT_ASSOCIATED"]
    assert len(welds) == 1
    weld = welds[0]
    assert weld.part_id == "SS-PT-0013"
    assert weld.weld_type.value == "fillet weld"
    assert weld.weld_size.value == 6
    assert weld.weld_extent.status == NOT_ESTABLISHED
    assert weld.complete is False
    assert connection.welds_determined is False


def test_no_component_has_an_established_hole_diameter(evidence):
    for component in evidence["components"]:
        assert component.hole_diameters_established is False
        assert component.hole_diameters.value is None
        for hole in component.holes:
            assert hole.diameter.value is None


def test_every_established_geometry_field_has_full_provenance(evidence):
    for component in evidence["components"]:
        for field in component.established_fields:
            source = field.source
            assert source is not None, (
                f"{field.entity_id}.{field.field} has no source")
            assert source.file_name
            assert source.drawing_number
            assert source.page_number is not None
            assert source.revision
            assert source.citation
            if field.status == "DERIVED":
                assert field.calculation
        for field in component.fastener_fields:
            if field.established:
                assert field.source is not None
    for connection in evidence["connections"]:
        for field in connection.established_fields:
            assert field.source is not None
            assert field.source.file_name
            assert field.source.citation


def test_every_missing_field_states_its_reason_and_no_conflict_is_resolved(evidence):
    for component in evidence["components"]:
        for field in component.missing_fields:
            assert field.reason
            assert field.value is None or field.status == "UNRESOLVED"
        for field in component.conflicted_fields:
            assert field.conflict_id
            assert field.established is False
        for field in component.fastener_conflicted_fields:
            assert field.conflict_id
            assert field.established is False
    for connection in evidence["connections"]:
        for field in connection.missing_fields:
            assert field.reason
        for field in connection.conflicted_fields:
            assert field.conflict_id
            assert field.established is False


def test_hole_pattern_records_a_drawing_local_frame_not_a_global_position(evidence):
    plate = evidence["by_component"]["SS-PT-0014"]
    frame = plate.coordinate_frame
    assert frame.status == "DERIVED"
    assert frame.value == "DRAWING_LOCAL_MM"
    assert frame.source.drawing_number == "S402"
    assert "no global" in frame.calculation.lower()
    assert plate.orientation.status == NOT_ESTABLISHED
    for hole in plate.holes:
        assert hole.centre.status == FACT
        assert hole.centre.unit == "mm"


def test_summary_reports_partial_reconstruction_not_completion(evidence):
    summary = component_geometry_summary(evidence["components"])
    assert summary["outline_complete_count"] == 6
    assert summary["with_established_hole_pattern_count"] == 1
    assert summary["with_established_hole_diameter_count"] == 0
    assert summary["with_cuts_determined_count"] == 0
    assert summary["with_orientation_count"] == 0
    assert summary["with_coordinate_frame_count"] == 16
    assert summary["with_quantity_count"] == 0
    connection_summary = connection_geometry_summary(evidence["connections"])
    assert connection_summary["interfaces_established_count"] == 0
    assert connection_summary["fasteners_complete_count"] == 0
    assert connection_summary["welds_determined_count"] == 0
