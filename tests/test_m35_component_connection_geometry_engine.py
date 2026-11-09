"""M35 — synthetic tests for the reusable component/connection geometry engine.

These tests use invented, clearly synthetic evidence.  They exercise the engine's
contracts (provenance, calculation, conflict, missing value, coordinate frame,
drawing refusal) and never claim real Sarsfield evidence.  Real-world evidence
tests live in tests/test_real_world_m35_*.py.
"""
from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from app.cad_engine.component_geometry_engine import (
    COMPLETE,
    PARTIAL,
    ComponentContext,
    build_component_geometry,
)
from app.cad_engine.connection_geometry_engine import (
    BOLT,
    CHEMICAL_ANCHOR,
    build_connection_geometry,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    FACT,
    NOT_ESTABLISHED,
    UNRESOLVED,
)
from app.cad_engine.geometry_evidence import (
    CoordinateFrame,
    GeometryField,
    GeometryRefused,
    GeometrySource,
    dimension_chain_total,
    fact_field,
    not_established_field,
    transform_points,
)
from app.drawing_generator.component_geometry_sheet import (
    render_component_geometry_sheet,
    render_connection_geometry_sheet,
)

SOURCE = GeometrySource(
    source_id="synthetic-design-source",
    file_name="SYNTHETIC-design.pdf",
    role="DESIGN_STRUCTURAL",
    drawing_number="S900",
    revision="A",
    page_number=1,
    detail_reference="1/S900")


def _source_payload(field: str) -> dict:
    return {
        "source_id": SOURCE.source_id,
        "file_name": SOURCE.file_name,
        "drawing_number": SOURCE.drawing_number,
        "revision": SOURCE.revision,
        "page_number": SOURCE.page_number,
        "detail_reference": SOURCE.detail_reference,
        "annotation_reference": field,
        "document_sha256": "0" * 64,
        "interpretation": None,
        "scope_limitation": None,
    }


def _entry(
    value, *, status: str = "A_PRINTED_FACT", admitted: bool = True,
    classification: str = "EXPLICITLY_SUPPORTED", field: str = "field",
    note: str | None = None, conflict_id: str | None = None,
) -> dict:
    payload = {
        "value": value,
        "status": status,
        "admitted": admitted,
        "classification": classification,
        "note": note,
        "source": _source_payload(field),
    }
    if conflict_id:
        payload["conflict_id"] = conflict_id
    return payload


def _part(**overrides) -> dict:
    evidence = {
        "outline_length_mm": _entry(400, field="outline_length_mm"),
        "outline_width_mm": _entry(200, field="outline_width_mm"),
        "outline_thickness_mm": _entry(12, field="outline_thickness_mm"),
        "hole_centres_mm": _entry(
            [[50, 50], [350, 50], [50, 150], [350, 150]],
            field="hole_centres_mm"),
        "hole_count": _entry(4, status="B_DERIVED", field="hole_count"),
    }
    row = {
        "part_id": "SS-PT-SYNTH",
        "source_component_id": "SYN-COMP-1",
        "description": "SYNTHETIC PLATE",
        "kind": "PLATE",
        "quantity": None,
        "missing_fields": [],
        "connection_ids": ["SS-CX-SYNTH"],
        "field_evidence": evidence,
    }
    row.update(overrides)
    return row


def _component(row: dict | None = None, context: ComponentContext | None = None):
    return build_component_geometry(
        row or _part(), source_files={SOURCE.source_id: SOURCE.file_name},
        source_roles={SOURCE.source_id: SOURCE.role}, context=context)


def _connection_row(**overrides) -> dict:
    row = {
        "connection_id": "SS-CX-SYNTH",
        "connection_type": "bolted",
        "detail_reference": "1/S900",
        "source_id": SOURCE.source_id,
        "drawing_number_source": SOURCE.drawing_number,
        "revision_source": SOURCE.revision,
        "page_number": SOURCE.page_number,
        "part_ids": ["SS-PT-SYNTH"],
        "connects_members": [],
        "connection_field_evidence": {
            "connection_type": {
                "classification": "FACT", "admitted": True,
                "value": "bolted", "status": "PRINTED"},
            "detail_reference": {
                "classification": "FACT", "admitted": True,
                "value": "1/S900", "status": "PRINTED"},
            "member_association": {
                "classification": "NOT_ESTABLISHED", "admitted": False,
                "value": [], "status": "NOT_ESTABLISHED",
                "statement": "the detail prints no member applicability."},
        },
        "bolt_evidence": [{
            "classification": "FACT",
            "nominal_size": "M16",
            "quantity": 2,
            "grade": "8.8",
            "hole_diameter_mm": None,
            "hole_centres_mm": None,
            "hole_count": None,
        }],
        "weld_evidence": [],
    }
    row.update(overrides)
    return row


def _connection(component=None, row=None, part_row=None):
    component = component or _component()
    return build_connection_geometry(
        row or _connection_row(),
        components_by_id={component.component_id: component},
        part_rows_by_id={component.component_id: part_row or _part()},
        source_files={SOURCE.source_id: SOURCE.file_name},
        source_roles={SOURCE.source_id: SOURCE.role})


# ======================================================================================
# Evidence contract
# ======================================================================================
def test_fact_requires_an_admitted_source():
    with pytest.raises(GeometryRefused) as error:
        GeometryField(
            entity_type="PART", entity_id="SS-PT-SYNTH",
            field="outline_length_mm", value=400, status=FACT)
    assert error.value.code == "FACT_WITHOUT_SOURCE"


def test_not_established_cannot_carry_a_value():
    with pytest.raises(GeometryRefused) as error:
        GeometryField(
            entity_type="PART", entity_id="SS-PT-SYNTH",
            field="hole_diameter_mm", value=18, status=NOT_ESTABLISHED,
            reason="not printed")
    assert error.value.code == "NOT_ESTABLISHED_WITH_VALUE"


def test_derived_requires_a_calculation():
    with pytest.raises(GeometryRefused) as error:
        GeometryField(
            entity_type="PART", entity_id="SS-PT-SYNTH",
            field="outline_length_mm", value=400, status="DERIVED",
            source=SOURCE)
    assert error.value.code == "DERIVED_WITHOUT_CALCULATION"


def test_conflicted_requires_identity_and_reason():
    with pytest.raises(GeometryRefused):
        GeometryField(
            entity_type="PART", entity_id="SS-PT-SYNTH", field="bolt_grade",
            value="8.8", status=CONFLICTED, reason="competing readings")


def test_conflicted_value_is_retained_but_not_established():
    field = GeometryField(
        entity_type="PART", entity_id="SS-PT-SYNTH", field="bolt_grade",
        value="8.8", status=CONFLICTED, conflict_id="SYN-CONFLICT",
        reason="no printed grade", source=SOURCE)
    assert field.value == "8.8"
    assert field.established is False
    assert field.manufacturing is False


# ======================================================================================
# Component geometry
# ======================================================================================
def test_plate_outline_and_thickness_reconstruction():
    component = _component()
    assert component.outline.profile == "RECTANGLE"
    assert component.outline.complete is True
    assert component.outline.length.status == FACT
    assert component.outline.length.value == 400
    assert component.outline.width.value == 200
    assert component.outline.thickness.value == 12
    assert component.outline.corners_mm() == (
        (0.0, 0.0), (400.0, 0.0), (400.0, 200.0), (0.0, 200.0))
    assert component.outline.length.source.file_name == "SYNTHETIC-design.pdf"
    assert component.outline.length.source.page_number == 1
    assert component.outline.length.source.revision == "A"


def test_hole_centres_are_reconstructed_without_a_diameter():
    component = _component()
    assert len(component.holes) == 4
    assert [hole.centre.value for hole in component.holes] == [
        (50.0, 50.0), (350.0, 50.0), (50.0, 150.0), (350.0, 150.0)]
    assert component.hole_pattern_established is True
    assert component.hole_diameters_established is False
    for hole in component.holes:
        assert hole.diameter.status == NOT_ESTABLISHED
        assert hole.diameter.value is None
        assert hole.complete is False


def test_missing_thickness_is_explicit_only():
    row = _part()
    row["field_evidence"].pop("outline_thickness_mm")
    component = _component(row)
    assert component.outline.thickness.status == NOT_ESTABLISHED
    assert component.outline.thickness.value is None
    assert component.outline.complete is False
    assert "outline_thickness_mm" in [
        field.field for field in component.missing_fields]
    assert "thickness" in component.outline.thickness.reason.lower()


def test_unresolved_observation_is_not_admitted_geometry():
    row = _part()
    row["field_evidence"]["outline_width_mm"] = _entry(
        45, status="D_AMBIGUOUS_OBSERVATION", admitted=False,
        classification="AMBIGUOUS", field="outline_width_mm",
        note="partial outline only")
    component = _component(row)
    field = component.outline.width
    assert field.status == UNRESOLVED
    assert field.value == 45
    assert field.established is False
    assert "partial outline" in field.reason


def test_component_with_no_established_geometry_is_not_reconstructable():
    row = _part(field_evidence={})
    component = _component(row)
    # Thickness is absent too, so nothing is established.
    assert component.geometry_status == "NOT_RECONSTRUCTABLE"


def test_partial_component_remains_partial():
    component = _component()
    assert component.geometry_status == PARTIAL
    assert component.geometry_status != COMPLETE
    assert component.fabrication_ready is False


# ======================================================================================
# Derivations and coordinates
# ======================================================================================
def test_dimension_chain_arithmetic_is_auditable():
    total, calculation = dimension_chain_total((170, 150, 30), field="width")
    assert total == 350
    assert calculation == "width: 170 + 150 + 30 = 350 mm"
    with pytest.raises(GeometryRefused):
        dimension_chain_total((170, -150))
    with pytest.raises(GeometryRefused):
        dimension_chain_total(())
    with pytest.raises(GeometryRefused):
        dimension_chain_total(("170",))


def test_coordinate_frame_round_trip_and_rotation():
    frame = CoordinateFrame(origin=(100, 50), rotation_deg=90)
    assert frame.to_global((1, 0)) == (100.0, 51.0)
    assert frame.to_local(frame.to_global((17.5, -3.25))) == (17.5, -3.25)
    mirrored = CoordinateFrame(mirrored=True)
    assert mirrored.to_global((4, 5)) == (-4.0, 5.0)
    assert transform_points(((0, 0), (10, 0)), frame) == (
        (100.0, 50.0), (100.0, 60.0))


def test_coordinate_frame_refuses_invalid_points():
    with pytest.raises(GeometryRefused):
        CoordinateFrame().to_global((1, "two"))


def test_component_records_a_drawing_local_coordinate_frame():
    component = _component()
    frame = component.coordinate_frame
    assert frame.status == "DERIVED"
    assert frame.value == "DRAWING_LOCAL_MM"
    assert frame.calculation
    assert frame.source is not None
    assert "global" in frame.calculation.lower()
    assert component.orientation.status == NOT_ESTABLISHED


# ======================================================================================
# Connection geometry
# ======================================================================================
def test_connection_interfaces_are_not_inferred():
    connection = _connection()
    assert len(connection.interfaces) == 1
    interface = connection.interfaces[0]
    assert interface.member_side.status == NOT_ESTABLISHED
    assert interface.face.status == NOT_ESTABLISHED
    assert interface.orientation.status == NOT_ESTABLISHED
    assert interface.component_side.established is True
    assert interface.established is False
    assert connection.interfaces_established is False


def test_bolt_pattern_represents_size_quantity_grade_but_not_hole_diameter():
    connection = _connection()
    group = next(
        item for item in connection.fastener_groups
        if item.fastener_kind == BOLT)
    assert group.nominal_size.value == "M16"
    assert group.quantity.value == 2
    assert group.grade.value == "8.8"
    assert group.grade.established is True
    assert group.hole_diameter.status == NOT_ESTABLISHED
    assert group.hole_diameter.value is None
    assert group.positions_established is False
    assert group.complete is False


def test_chemical_anchor_and_web_cleat_bolts_stay_separate():
    evidence = {
        "outline_length_mm": _entry(400, field="outline_length_mm"),
        "outline_width_mm": _entry(200, field="outline_width_mm"),
        "outline_thickness_mm": _entry(12, field="outline_thickness_mm"),
        "hole_centres_mm": _entry(
            [[50, 50], [350, 50], [50, 150], [350, 150]],
            field="hole_centres_mm"),
        "bolt_size": _entry("M16", field="bolt_size"),
        "bolt_quantity": _entry(4, field="bolt_quantity"),
        "bolt_grade": _entry(
            "8.8", status="CONFLICTED", admitted=False,
            classification="CONFLICTED", field="bolt_grade",
            note="no printed anchor grade",
            conflict_id="SYN-ANCHOR-GRADE"),
    }
    row = _part(field_evidence=evidence)
    component = _component(
        row, ComponentContext(
            component_id="SS-PT-SYNTH", fastener_kind=CHEMICAL_ANCHOR))
    connection = _connection(component, _connection_row(part_ids=[
        "SS-PT-SYNTH"]), part_row=row)
    kinds = {group.fastener_kind for group in connection.fastener_groups}
    assert kinds == {BOLT, CHEMICAL_ANCHOR}
    bolt = next(
        item for item in connection.fastener_groups
        if item.fastener_kind == BOLT)
    anchor = next(
        item for item in connection.fastener_groups
        if item.fastener_kind == CHEMICAL_ANCHOR)
    assert bolt.quantity.value == 2 and bolt.grade.value == "8.8"
    assert bolt.grade.established is True
    assert anchor.quantity.value == 4
    assert anchor.grade.status == CONFLICTED
    assert anchor.grade.established is False
    assert anchor.positions_established is True


def test_weld_absence_is_not_a_no_weld_instruction():
    connection = _connection()
    assert connection.welds == ()
    assert connection.welds_determined is False
    # No weld requirement field is invented either way.
    assert connection.geometry_status == PARTIAL


def test_connection_without_geometry_is_not_reconstructable():
    component = _component(_part(field_evidence={}))
    row = _connection_row(
        part_ids=[],
        bolt_evidence=[],
        connection_field_evidence={
            "connection_type": {
                "classification": "FACT", "admitted": True,
                "value": "welded", "status": "PRINTED"},
            "detail_reference": {
                "classification": "FACT", "admitted": True,
                "value": "1/S900", "status": "PRINTED"},
            "member_association": {
                "classification": "NOT_ESTABLISHED", "admitted": False,
                "value": [], "status": "NOT_ESTABLISHED",
                "statement": "no member applicability."},
        })
    connection = build_connection_geometry(
        row, components_by_id={}, part_rows_by_id={},
        source_files={SOURCE.source_id: SOURCE.file_name},
        source_roles={SOURCE.source_id: SOURCE.role})
    assert connection.geometry_status == "NOT_RECONSTRUCTABLE"


# ======================================================================================
# Drawing generation from incomplete geometry
# ======================================================================================
def test_drawing_of_incomplete_component_keeps_the_banner(tmp_path: Path):
    row = _part()
    row["field_evidence"].pop("outline_width_mm")
    component = _component(row)
    path = tmp_path / "incomplete.pdf"
    render_component_geometry_sheet(
        component, component.connection_ids, path, package_id="PKG",
        project_id="PROJECT", issue_date=datetime.date(2026, 11, 7),
        drawing_number="SS-DWG-CG-TEST")
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)
    assert "NOT FOR FABRICATION" in text
    assert "OUTLINE NOT COMPLETE" in text
    assert "No dimension is inferred" in text
    assert component.geometry_status == PARTIAL


def test_drawing_never_invents_a_hole_diameter(tmp_path: Path):
    component = _component()
    path = tmp_path / "holes.pdf"
    render_component_geometry_sheet(
        component, component.connection_ids, path, package_id="PKG",
        project_id="PROJECT", issue_date=datetime.date(2026, 11, 7),
        drawing_number="SS-DWG-CG-TEST")
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)
    assert "Ø NOT ESTABLISHED" in text
    assert "Ø18" not in text and "Ø20" not in text and "Ø22" not in text


def test_connection_sheet_marks_weld_absence_as_not_established(tmp_path: Path):
    connection = _connection()
    path = tmp_path / "connection.pdf"
    render_connection_geometry_sheet(
        connection, path, package_id="PKG", project_id="PROJECT",
        issue_date=datetime.date(2026, 11, 7),
        drawing_number="SS-DWG-XG-TEST")
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "") for page in PdfReader(str(path)).pages)
    assert "NOT FOR FABRICATION" in text
    assert "NOT a no-weld instruction" in text


def test_rendered_sheets_are_never_fabrication_releases(tmp_path: Path):
    component = _component()
    connection = _connection(component)
    assert component.fabrication_ready is False
    assert connection.fabrication_ready is False
    assert component.geometry_status != COMPLETE
