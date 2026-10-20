"""M66C — AUTHORITATIVE UC SOURCE EVIDENCE AND CAPTURED-MEMBER PROOF.

WHAT THIS PROVES
================
  * The Easysteel Structural Sections Universal Columns table (printed page 20) supplies the
    two UC rows used here, with the published values preserved verbatim.
  * The supplier's designation (`250 × 73 UC`, `200 × 46 UC`) is NOT a SteelSpec matcher alias.
    There is no fuzzy/suffix rule for it; the fixture is keyed by the EXACT SteelSpec tokens
    (`250UC73`, `200UC46.2`) and carries the supplier designation separately as provenance.
  * The real captured Sarsfield FABS page 1 member `001` (`250UC73`, 5402 mm) reaches actual UC
    geometry and a verified single-part artifact through the unchanged real-member admission
    path, using a source-backed LOCAL FIXTURE — not the production catalogue.
  * Missing dimensions, the supplier alias, a PL row and a suffix fallback still fail closed.

The artifact is a SOURCE-BACKED FIXTURE ARTIFACT. `CatalogueMatcher` built from the fixture
declares `catalogue_version = None`; the production `CATALOGUE` is unchanged and contains no
dimensioned UC row. This is not production-catalogue proof.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation, DrawingDispatchResult
from app.cad_engine.drawing_output_verification import (
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    _single_part_identity_check,
    verify_drawing_artifact,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.sections import PROFILE_REQUIRED_FIELDS
from app.drawing_generator.interface import generate_fabrication_drawing_pdf
from app.engineering_data.section_catalogue import CATALOGUE, CatalogueMatcher
from app.engineering_data.source_of_truth import map_live_section_to_local
from tests.data.uc_supplier_sections import (
    SUPPLIER_CATALOGUE_TITLE,
    SUPPLIER_PAGE,
    SUPPLIER_RETRIEVED_ON,
    SUPPLIER_SOURCE_URL,
    UC_SUPPLIER_EVIDENCE,
    fixture_catalogue,
)

REPO = Path(__file__).resolve().parent.parent
FABS = REPO / "tests" / "data" / "sarsfield_fabs_page_extractions.json"
# The portable fixture retains the exact FABS page-1 row 001 values the test uses;
# machine-specific source paths from the original coverage plan are deliberately absent.
MATERIAL_ROW_FIXTURE = (
    REPO / "tests" / "data" / "m66c_fabs_page1_material_row_001.json")
FIXED_DATE = datetime.date(2026, 10, 20)
FIXTURE_MARKING = "M66C SOURCE-BACKED FIXTURE — NOT PRODUCTION CATALOGUE"


def _matcher():
    return CatalogueMatcher(fixture_catalogue())


def _captured_member():
    pages = json.loads(FABS.read_text())
    page = next(p for p in pages if p["page_number"] == 1)
    member = next(m for m in page["raw_members"] if m["mark"] == "001")
    return page, member


def _material_row():
    plan = json.loads(MATERIAL_ROW_FIXTURE.read_text())
    for sheet in plan["inventory"]:
        if sheet["document"] == "FABS.pdf" and sheet["page"] == 1:
            for row in sheet["rows"]:
                if row["mark"] == "001":
                    return row
    raise AssertionError("the FABS page-1 material-list row 001 is absent")


def _member_row():
    page, captured = _captured_member()
    material = _material_row()
    return {
        "mark": captured["mark"],
        "section_name": captured["section"],
        "section_name_raw": captured["section"],
        "section_family": "UC",
        "length_mm": captured["length_mm"],
        "grade": material["grade"],
        "quantity": captured["quantity"],
        "review_status": "extracted",
        "source_page": page["page_number"],
        "source_drawing_id": page["drawing_number"],
    }


# ======================================================================================
# 1. The source evidence itself.
# ======================================================================================
def test_the_supplier_rows_carry_the_published_values_and_provenance():
    assert SUPPLIER_CATALOGUE_TITLE == "Easysteel Structural Sections"
    assert SUPPLIER_SOURCE_URL == (
        "https://www.easysteel.co.nz/web/assets/"
        "Structural-Steel_V13.02.0621_WEB.pdf")
    assert SUPPLIER_PAGE == 20
    assert SUPPLIER_RETRIEVED_ON == "2026-10-20"

    uc250 = UC_SUPPLIER_EVIDENCE["250UC73"]
    assert uc250["source"]["source_designation"] == "250 × 73 UC"
    assert uc250["source"]["exact_source_values"] == {
        "depth": "254 mm", "flange_width": "254 mm",
        "flange_thickness": "14.2 mm", "web_thickness": "8.64 mm",
        "mass": "72.9 kg/m",
    }
    assert uc250["row"] == {
        "name": "250UC73", "family": "UC",
        "depth": 254.0, "flange_width": 254.0,
        "flange_thickness": 14.2, "web_thickness": 8.64,
        "weight_per_metre": 72.9,
    }

    uc200 = UC_SUPPLIER_EVIDENCE["200UC46.2"]
    assert uc200["source"]["source_designation"] == "200 × 46 UC"
    assert uc200["source"]["exact_source_values"] == {
        "depth": "203 mm", "flange_width": "203 mm",
        "flange_thickness": "11 mm", "web_thickness": "7.32 mm",
        "mass": "46.2 kg/m",
    }
    assert uc200["row"]["weight_per_metre"] == 46.2
    assert uc200["row"]["flange_thickness"] == 11.0


def test_the_fixture_is_not_the_production_catalogue():
    assert "250UC73" not in CATALOGUE
    # The production-local 200UC46.2 remains the weight-only row.
    assert set(CATALOGUE["200UC46.2"]) == {"name", "family", "weight_per_metre"}
    matcher = _matcher()
    assert matcher.catalogue_version is None
    assert matcher.match("250UC73") == fixture_catalogue()["250UC73"]


def test_the_supplier_designation_is_not_a_silent_matcher_alias():
    matcher = _matcher()
    assert matcher.match("250 × 73 UC") is None
    assert matcher.match("200 × 46 UC") is None

    row = _member_row()
    row["section_name"] = "250 × 73 UC"
    with pytest.raises(GeometryValidationError, match="not a recognised entry"):
        real_member_to_validated_member(row, matcher)


# ======================================================================================
# 2. The real captured member and its source corroboration.
# ======================================================================================
def test_the_captured_member_is_the_pinned_001_row_with_source_corroboration():
    page, member = _captured_member()
    assert page["drawing_number"] == "001"
    assert page["revision"] == "2"
    assert member == {
        "mark": "001", "member_type": "column/UC", "section": "250UC73",
        "quantity": 1, "length_mm": 5402, "grid_reference": None,
        "detail_reference": None, "assembly_reference": None, "confidence": 90,
    }
    material = _material_row()
    assert material["grade"] == "300+"
    assert material["weight_or_surface"] == 393.8
    # The source's own line weight corroborates the published unit mass.
    assert round(72.9 * 5.402, 1) == 393.8


# ======================================================================================
# 3. Geometry and the verified single-part artifact (fixture-backed).
# ======================================================================================
def _build_250uc73():
    row = _member_row()
    validated = real_member_to_validated_member(row, _matcher())
    return row, validated, generate_geometry(validated)


def test_the_captured_250uc73_builds_the_published_uc_profile():
    _row, validated, geometry = _build_250uc73()
    assert validated.section == "250UC73"
    assert validated.section_properties["depth"] == 254.0
    assert validated.section_properties["flange_width"] == 254.0
    assert validated.section_properties["flange_thickness"] == 14.2
    assert validated.section_properties["web_thickness"] == 8.64
    assert validated.length_mm == 5402.0

    bbox = geometry.solid.val().BoundingBox()
    assert bbox.xlen == pytest.approx(254.0)
    assert bbox.ylen == pytest.approx(254.0)
    assert bbox.zlen == pytest.approx(5402.0)
    # Parallel-flange I-section area: two flanges + the web between them.
    expected_area = 2 * 254.0 * 14.2 + (254.0 - 2 * 14.2) * 8.64
    assert geometry.solid.val().Volume() == pytest.approx(expected_area * 5402.0)


def test_the_captured_250uc73_reaches_a_verified_single_part_pdf(tmp_path):
    row, _validated, geometry = _build_250uc73()
    path = tmp_path / "001-250UC73.pdf"
    generate_fabrication_drawing_pdf(
        geometry, path, quantity=1, material=row["grade"], date=FIXED_DATE,
        section_properties=dict(fixture_catalogue()["250UC73"]),
        source_references=("FABS 001 page 1",),
        pilot_marking=FIXTURE_MARKING,
    )
    assert path.exists() and path.stat().st_size > 0

    text = " ".join(PdfReader(str(path)).pages[0].extract_text().split())
    for expected in (
        "MARK 001", "SECTION 250UC73", "LENGTH 5402 mm", "QTY 1",
        "254", "FLANGE THK: 14.2 mm", "WEB THK: 8.64 mm", "72.9",
    ):
        assert expected in text, expected
    assert FIXTURE_MARKING in text

    dispatch = DrawingDispatchResult(
        connection_id=None, decision="AUTO", output_status="GENERATED",
        requested_formats=("pdf",), generated_files=(path,), generation_error=None,
    )
    verified = verify_drawing_artifact(dispatch)
    by_code = {check.code: check for check in verified.checks}
    for code in ("FILE_EXISTS", "ARTIFACT_HASH", "FORMAT_READABLE",
                 "DRAWING_CONTENT_PRESENT"):
        assert by_code[code].status == "PASSED", (code, by_code[code])
    # No connection assembly exists for a standalone part; that correspondence is honestly
    # NOT_VERIFIABLE. The existing single-part identity mechanism is verified directly.
    assert verified.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE
    identity = _single_part_identity_check(
        path,
        SinglePartArtifactExpectation(
            path=path, piece_mark="001", section="250UC73",
            length_mm=5402.0, quantity=1),
    )
    assert identity.status == "PASSED", identity


def test_the_200x46_fixture_builds_its_published_profile():
    row = {
        "mark": "C200", "section_name": "200UC46.2", "section_name_raw": "200UC46.2",
        "section_family": "UC", "length_mm": 3000.0, "grade": "300",
        "quantity": 1, "review_status": "extracted", "source_page": 20,
        "source_drawing_id": "EASYSTEEL",
    }
    validated = real_member_to_validated_member(row, _matcher())
    geometry = generate_geometry(validated)
    bbox = geometry.solid.val().BoundingBox()
    assert (bbox.xlen, bbox.ylen, bbox.zlen) == pytest.approx((203.0, 203.0, 3000.0))
    expected_area = 2 * 203.0 * 11.0 + (203.0 - 22.0) * 7.32
    assert geometry.solid.val().Volume() == pytest.approx(expected_area * 3000.0)


# ======================================================================================
# 4. Negative identity/geometry cases.
# ======================================================================================
@pytest.mark.parametrize("field", PROFILE_REQUIRED_FIELDS)
def test_a_missing_published_dimension_still_refuses(field):
    rows = fixture_catalogue()
    rows["250UC73"].pop(field)
    row = _member_row()
    with pytest.raises(GeometryValidationError, match="missing required UC geometry field"):
        generate_geometry(real_member_to_validated_member(row, CatalogueMatcher(rows)))


def test_a_suffix_fallback_is_still_refused_with_the_fixture_present():
    # The fixture contains 200UC46.2; the drawing habit "200UC46" would resolve by the
    # matcher's suffix rule. The CAD authority rule must still refuse it.
    row = {
        "mark": "C201", "section_name": "200UC46", "section_name_raw": "200UC46",
        "section_family": "UC", "length_mm": 3000.0, "grade": "300",
        "quantity": 1, "review_status": "extracted", "source_page": 20,
        "source_drawing_id": "EASYSTEEL",
    }
    with pytest.raises(GeometryValidationError) as refused:
        real_member_to_validated_member(row, _matcher())
    message = str(refused.value)
    assert "200UC46.2" in message
    assert "DIFFERENT section" in message


def test_a_pl_row_is_never_reclassified_as_uc():
    pl_row = {"name": "250X10PL", "family": "PL", "width": 250.0, "thickness": 10.0}
    assert map_live_section_to_local(dict(pl_row)) == pl_row

    row = {
        "mark": "PL1", "section_name": "250X10PL", "section_name_raw": "250X10PL",
        "section_family": "PL", "length_mm": 1000.0, "grade": "300",
        "quantity": 1, "review_status": "extracted", "source_page": 1,
        "source_drawing_id": "TEST",
    }
    validated = real_member_to_validated_member(
        row, CatalogueMatcher({"250X10PL": pl_row}))
    assert validated.section_properties["family"] == "PL"
    geometry = generate_geometry(validated)
    assert geometry.section_family == "PL"
    assert geometry.solid.val().BoundingBox().xlen == pytest.approx(250.0)
    assert geometry.solid.val().BoundingBox().ylen == pytest.approx(10.0)


def test_app_does_not_import_the_fixture_module():
    for path in (REPO / "app").rglob("*.py"):
        assert "uc_supplier_sections" not in path.read_text(encoding="utf-8"), path
