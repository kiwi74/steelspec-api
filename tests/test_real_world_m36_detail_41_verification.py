"""M36 — real Sarsfield detail 41/S101 verification tests.

These tests read the admitted original structural PDF, extract the page-level vector and OCR
evidence, and verify detail 41/S101 against it.  They do not rely solely on M34 structured
values.  Real page rendering and OCR are exercised, so the module-scoped fixture is cached.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from app.cad_engine.component_geometry_engine import (
    ComponentContext,
    build_all_component_geometries,
)
from app.cad_engine.connection_geometry_engine import (
    CHEMICAL_ANCHOR,
    build_all_connection_geometries,
)
from app.cad_engine.design_feature_binding import (
    apply_component_binding,
    apply_connection_binding,
)
from app.cad_engine.design_page_verification import (
    sha256_file,
    source_for_feature,
)
from app.cad_engine.detail_41_s101_evidence import (
    CLEAT_ENVELOPE_BBOX,
    DETAIL_REFERENCE,
    DRAWING_NUMBER,
    EXPECTED_SOURCE_SHA256,
    PAGE_NUMBER,
    PLATE_OUTLINE_BBOX,
    REVISION,
    SCALE,
    verify_and_bind_detail_41_s101,
)
from app.cad_engine.geometry_evidence import GeometrySource

REPO = Path(__file__).resolve().parents[1]
M34 = REPO / "artifacts" / "a006-m34-production-package"


@pytest.fixture(scope="module")
def verification():
    if not M34.is_dir():
        pytest.skip("the M34 package has not been built")
    from scripts import m36_design_detail_feature_binding as m36

    pdf = m36.STRUCTURAL_PDF
    if not pdf.is_file():
        pytest.skip("the admitted structural PDF is unavailable")
    assert sha256_file(pdf) == EXPECTED_SOURCE_SHA256

    files, roles, structural = m36._source_catalogue()
    source = m36.SourceIdentity(
        source_id="a006-design-structural-38958",
        file_name=structural["file_name"], role=structural["role"],
        sha256=str(structural["content_sha256"]),
        page_count=int(structural["page_count"]))
    page = m36._page_identity()
    ocr_pages = {
        int(item["page_number"]): item
        for item in json.loads(
            (M34 / "registers" / "structural-ocr-register.json").read_text()
        )["pages"]}
    words = ocr_pages[PAGE_NUMBER]["words"]

    work_root = REPO / ".m36-test-tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=work_root) as tmp:
            work_dir = Path(tmp)
            subprocess.run(
                ["pdftocairo", "-svg", "-f", str(PAGE_NUMBER),
                 "-l", str(PAGE_NUMBER), str(pdf),
                 str(work_dir / "page13.svg")],
                check=True, capture_output=True, text=True)
            page_evidence, ocr = m36._build_page_evidence(
                source, page, work_dir, words)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    plate_rows = json.loads(
        (M34 / "schedules" / "plate_schedule.json").read_text())
    connection_rows = json.loads(
        (M34 / "schedules" / "connection_schedule.json").read_text())
    bom_rows = json.loads(
        (M34 / "bom" / "bill-of-materials.json").read_text())["rows"]
    connection_ids = {
        row["steel_spec_id"]: tuple(row.get("connection_ids") or ())
        for row in bom_rows if row.get("steel_spec_id")}
    contexts = {
        "SS-PT-0014": ComponentContext(
            component_id="SS-PT-0014", fastener_kind=CHEMICAL_ANCHOR,
            conflict_id="M30B-SS-PT-0014-ANCHOR-GRADE",
            conflict_reason="the detail prints no anchor grade"),
    }
    components = build_all_component_geometries(
        plate_rows, source_files=files, source_roles=roles,
        contexts=contexts, connection_ids_by_part=connection_ids)
    connections = build_all_connection_geometries(
        connection_rows, components=components,
        part_rows_by_id={row["part_id"]: row for row in plate_rows},
        source_files=files, source_roles=roles)
    by_component = {item.component_id: item for item in components}
    by_connection = {item.connection_id: item for item in connections}
    result = verify_and_bind_detail_41_s101(
        page_evidence, plate_component=by_component["SS-PT-0014"],
        cleat_component=by_component["SS-PT-0013"],
        connection=by_connection["SS-CX-0024"])
    apply_source = GeometrySource(
        source_id=source.source_id, file_name=source.file_name,
        role=source.role, drawing_number=DRAWING_NUMBER, revision=REVISION,
        page_number=PAGE_NUMBER, detail_reference=DETAIL_REFERENCE,
        annotation_reference="M36-TEST", document_sha256=source.sha256)
    verified_components = {
        binding.component_id: apply_component_binding(
            by_component[binding.component_id], binding, source=apply_source,
            source_for=lambda feature: source_for_feature(
                page_evidence, feature, annotation_reference=feature.field,
                detail_reference=DETAIL_REFERENCE))
        for binding in result.component_bindings}
    verified_connection = apply_connection_binding(
        by_connection["SS-CX-0024"], result.connection_bindings[0],
        source=apply_source,
        source_for=lambda feature: source_for_feature(
            page_evidence, feature, annotation_reference=feature.field,
            detail_reference=DETAIL_REFERENCE))
    return {
        "source": source, "page": page, "evidence": page_evidence,
        "ocr": ocr, "result": result,
        "components": verified_components,
        "connection": verified_connection,
        "by_component": by_component,
    }


def test_source_and_page_identity(verification):
    assert verification["source"].sha256 == EXPECTED_SOURCE_SHA256
    assert sha256_file(
        Path("/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
    ) == EXPECTED_SOURCE_SHA256
    page = verification["page"]
    assert page.page_number == PAGE_NUMBER
    assert page.drawing_number == DRAWING_NUMBER
    assert page.revision == REVISION
    assert page.page_width_pt == 2384.0
    assert page.page_height_pt == 1684.0


def test_detail_bubble_and_text_are_verified(verification):
    detail = verification["result"].detail
    assert detail.detail_reference == DETAIL_REFERENCE
    assert detail.scale == SCALE
    assert detail.status == "FACT"
    assert detail.bubble_bbox == pytest.approx(
        (1306.7, 398.1, 1351.8, 443.2), abs=0.2)
    text = {item.observation_id: item for item in
            verification["evidence"].text_observations}
    assert text["T-DETAIL"].text == "DETAIL"
    assert "41" in text["T-DETAIL-41"].text
    assert "S101" in text["T-S101"].text
    assert "1:10" in text["T-SCALE"].text


def test_leaders_bind_the_web_cleat_and_plate_to_distinct_components(verification):
    leaders = {
        binding.leader_id: binding
        for binding in verification["result"].leaders}
    targets = {
        binding.target_feature_id: binding for binding in leaders.values()}
    assert set(targets) == {"SS-PT-0013", "SS-PT-0014"}
    for binding in leaders.values():
        assert binding.association_status == "VERIFIED"
        assert binding.text_to_leader_distance_pt <= 8.0
        assert binding.arrow_to_target_distance_pt <= 3.0
    assert targets["SS-PT-0013"].text_observation_id == "T-CLEAT-CALLOUT"
    assert targets["SS-PT-0014"].text_observation_id == "T-PLATE-CALLOUT"


def test_dimension_chains_are_derived_from_printed_labels(verification):
    chains = {chain.chain_id: chain for chain in verification["result"].chains}
    assert chains["D41-HORIZONTAL"].labels == (170.0, 150.0, 30.0)
    assert chains["D41-HORIZONTAL"].total == 350.0
    assert "170 + 150 + 30 = 350" in chains["D41-HORIZONTAL"].calculation
    assert chains["D41-VERTICAL"].labels == (40.0, 170.0, 40.0)
    assert chains["D41-VERTICAL"].total == 250.0
    assert "not a scaled measurement" in chains["D41-VERTICAL"].calculation


def test_four_hole_symbols_bind_to_the_printed_tick_intersections(verification):
    bindings = verification["result"].hole_bindings
    assert len(bindings) == 4
    assert all(item["status"] == "DERIVED" for item in bindings)
    centres = sorted(
        tuple(item["centre_mm"]) for item in bindings)
    assert centres == [
        (170.0, 40.0), (170.0, 210.0),
        (320.0, 40.0), (320.0, 210.0)]


def test_plate_outline_is_verified_and_hole_diameter_is_not(verification):
    plate = verification["components"]["SS-PT-0014"]
    assert plate.verification_status == "PAGE_VERIFIED"
    assert plate.outline.length.value == 350
    assert plate.outline.width.value == 250
    assert plate.outline.thickness.value == 10
    assert plate.outline.length.status == "DERIVED"
    assert plate.outline.width.status == "DERIVED"
    assert plate.outline.thickness.status == "FACT"
    assert [hole.centre.value for hole in plate.holes] == [
        (170.0, 40.0), (320.0, 40.0), (170.0, 210.0), (320.0, 210.0)]
    assert all(hole.centre.status == "DERIVED" for hole in plate.holes)
    assert plate.hole_diameters_established is False
    assert plate.hole_diameters.value is None
    for hole in plate.holes:
        assert hole.diameter.status == "NOT_ESTABLISHED"


def test_bolt_and_anchor_evidence_remain_separate(verification):
    plate = verification["components"]["SS-PT-0014"]
    cleat = verification["components"]["SS-PT-0013"]
    assert plate.fastener_field("bolt_size").value == "M16"
    assert plate.fastener_field("bolt_quantity").value == 4
    assert plate.fastener_field("bolt_grade").status == "CONFLICTED"
    assert plate.fastener_field("bolt_grade").value == "8.8"
    assert plate.fastener_field("bolt_grade").established is False
    assert plate.fastener_field("fastener_type").value == "CHEMICAL_ANCHOR"
    assert plate.fastener_field("fastener_type").status == "INFERENCE"

    assert cleat.fastener_field("bolt_size").value == "M16"
    assert cleat.fastener_field("bolt_quantity").value == 2
    assert cleat.fastener_field("bolt_grade").value == "8.8/S"
    assert cleat.fastener_field("bolt_grade").status == "FACT"
    assert cleat.fastener_field("bolt_grade").established is True
    assert cleat.fastener_field("fastener_type").value == "BOLT"

    connection = verification["connection"]
    groups = {
        group.fastener_kind: group
        for group in connection.fastener_groups}
    assert set(groups) == {"BOLT", "CHEMICAL_ANCHOR"}
    assert groups["BOLT"].quantity.value == 2
    assert groups["BOLT"].grade.value == "8.8/S"
    assert groups["BOLT"].grade.established is True
    assert groups["BOLT"].hole_diameter.status == "NOT_ESTABLISHED"
    assert len(groups["CHEMICAL_ANCHOR"].hole_centres) == 4
    assert groups["CHEMICAL_ANCHOR"].grade.status == "CONFLICTED"
    assert groups["CHEMICAL_ANCHOR"].grade.value == "8.8"
    assert groups["CHEMICAL_ANCHOR"].grade.established is False


def test_anchor_grade_conflict_is_preserved(verification):
    conflicts = {
        item["conflict_id"]: item for item in verification["result"].conflicts}
    anchor = conflicts["M30B-SS-PT-0014-ANCHOR-GRADE"]
    assert anchor["status"] == "CONFLICTED"
    assert anchor["recorded_value"] == "8.8"
    assert anchor["admitted"] is False
    assert anchor["replacement_value_proposed"] is False


def test_weld_claim_is_not_verified_and_is_recorded_as_a_conflict(verification):
    weld = verification["result"].weld_verification
    assert weld["detail_has_weld_callout"] is False
    assert weld["verified_status"] == "NOT_ESTABLISHED"
    assert weld["conflict_id"] == "M36-SS-PT-0013-WELD-MISATTRIBUTION"
    assert weld["conflict_status"] == "CONFLICTED"
    assert weld["replacement_value_proposed"] is False
    assert weld["page_12_observation"]["drawing_number"] == "S401"
    assert weld["page_12_observation"]["page_number"] == 12
    assert verification["connection"].welds == ()
    cleat = verification["components"]["SS-PT-0013"]
    weld_feature = cleat.fastener_field("weld_evidence")
    # The component model carries no admitted weld field; the conflict lives in
    # the binding and connection verification registers.
    assert weld_feature is None or weld_feature.established is False


def test_member_applicability_and_interface_orientation_are_not_inferred(verification):
    member = verification["result"].member_applicability
    assert member["status"] == "NOT_ESTABLISHED"
    assert member["member_marks"] == []
    connection = verification["connection"]
    assert connection.member_association.status == "NOT_ESTABLISHED"
    assert connection.interfaces_established is False


def test_verified_geometry_fields_retain_page_provenance(verification):
    plate = verification["components"]["SS-PT-0014"]
    for field in plate.established_fields:
        source = field.source
        assert source is not None
        assert source.file_name == "38958_60 Sarsfield Structural drawings.pdf"
        assert source.drawing_number == "S402"
        assert source.revision == "B"
        assert source.page_number == 13
        assert source.detail_reference == "41/S101"
        assert source.document_sha256 == EXPECTED_SOURCE_SHA256
        assert source.bbox is not None
        if field.status == "DERIVED":
            assert field.calculation


def test_plot_extents_are_exact(verification):
    assert PLATE_OUTLINE_BBOX == (1245.1, 221.6, 1344.4, 292.5)
    assert CLEAT_ENVELOPE_BBOX == (1245.1, 203.2, 1296.4, 284.2)
    assert DETAIL_REFERENCE == "41/S101"
    assert SCALE == "1:10"
