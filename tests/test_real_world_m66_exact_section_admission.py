"""M66 — EXACT SECTION ADMISSION: UC GEOMETRY AND EA/FLAT ADAPTATION.

WHAT THIS PROVES
================
  * A genuine UC I-profile builder exists and consumes the FOUR authoritative dimension
    fields (depth, flange_width, flange_thickness, web_thickness). It never infers a
    dimension from the "UC73" name.
  * The live-to-local adapter is wired into the real CAD admission boundary: live EA
    `leg_size` becomes the builder's `width`, live FLAT becomes the local FL, PL is never
    renamed, and an EA row with neither a leg size nor a canonical width is refused.
  * A UC member with a complete dimensioned fixture reaches geometry, a single-part PDF and
    the existing 7AG verification.
  * The REAL captured Sarsfield 250UC73 member is resolved and admitted by family, but its
    authoritative dimensioned catalogue row is ABSENT from local evidence; geometry stops
    with a precise missing-field refusal and no PDF is produced. No catalogue row or
    dimension is invented.
  * A suffix fallback is still refused before the mapped row can reach CAD.

All fixtures are local and synthetic except the captured member row, which is read
verbatim from tests/data. No live DB, migration or catalogue write. UC acceptance here is
profile mechanics, not a claim of general drawing-set coverage.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from app.cad_engine.drawing_dispatch import (
    SinglePartArtifactExpectation,
    DrawingDispatchResult,
)
from app.cad_engine.drawing_output_verification import (
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    _single_part_identity_check,
    verify_drawing_artifact,
)
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.cad_engine.sections import (
    PROFILE_BUILDERS,
    PROFILE_REQUIRED_FIELDS,
    build_uc_profile,
)
from app.drawing_generator.interface import generate_fabrication_drawing_pdf
from app.engineering_data.section_matcher import (
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    RESOLUTION_SUFFIX_FALLBACK,
    SectionMatch,
)
from app.engineering_data.source_of_truth import map_live_section_to_local

REPO = Path(__file__).resolve().parent.parent
SARSFIELD_FABS = REPO / "tests" / "data" / "sarsfield_fabs_page_extractions.json"
FIXED_DATE = datetime.date(2026, 10, 20)


class _Matcher:
    """A deterministic, in-memory matcher (the supplied matcher is the caller's own seam)."""

    def __init__(self, rows, *, resolution=RESOLUTION_EXACT):
        self._rows = {name.upper(): dict(row) for name, row in rows.items()}
        self._resolution = resolution

    def match(self, raw_name):
        return self._rows.get(str(raw_name).strip().upper())

    def resolve(self, raw_name):
        token = str(raw_name).strip().upper()
        row = self._rows.get(token)
        if row is not None:
            return SectionMatch(
                drawing_token=token, drawing_token_raw=str(raw_name).strip(),
                catalogue_row=row, resolution=RESOLUTION_EXACT,
            )
        if self._resolution == RESOLUTION_SUFFIX_FALLBACK:
            for name, candidate in sorted(self._rows.items()):
                suffix = name[len(token):] if name.startswith(token) else ""
                if suffix.startswith(".") and suffix[1:].isdigit():
                    return SectionMatch(
                        drawing_token=token, drawing_token_raw=str(raw_name).strip(),
                        catalogue_row=candidate, resolution=RESOLUTION_SUFFIX_FALLBACK,
                    )
        return SectionMatch(
            drawing_token=token, drawing_token_raw=str(raw_name).strip(),
            catalogue_row=None, resolution=RESOLUTION_NONE,
        )


# ======================================================================================
# 1. UC profile geometry — synthetic dimensioned fixture, explicitly not 250UC73.
# ======================================================================================
UC_SECTION = {
    # SYNTHETIC profile values: round numbers chosen to make the area/bbox arithmetic
    # obvious. They are NOT 250UC73's dimensions and are never presented as such.
    "name": "TEST-UC-1", "family": "UC",
    "depth": 300.0, "flange_width": 300.0,
    "flange_thickness": 15.0, "web_thickness": 10.0,
    "weight_per_metre": 73.0,
}


def _bbox_volume(profile, length_mm):
    solid = profile.extrude(length_mm)
    return solid.val().BoundingBox(), solid.val().Volume()


def test_the_uc_profile_is_a_symmetric_i_section_with_the_supplied_dimensions():
    bbox, volume = _bbox_volume(build_uc_profile(dict(UC_SECTION), "C1"), 1.0)
    assert bbox.xlen == pytest.approx(300.0)
    assert bbox.ylen == pytest.approx(300.0)
    expected_area = (
        2 * 300.0 * 15.0 + (300.0 - 2 * 15.0) * 10.0
    )
    assert volume == pytest.approx(expected_area)
    # A solid square or a flat plate would not match this area.
    assert volume != pytest.approx(300.0 * 300.0)
    assert volume != pytest.approx(300.0 * 10.0)


def test_the_uc_profile_uses_the_supplied_dimensions_not_a_hardcoded_section():
    other = dict(UC_SECTION, name="TEST-UC-2", depth=200.0, flange_width=180.0,
                 flange_thickness=12.0, web_thickness=8.0)
    bbox, volume = _bbox_volume(build_uc_profile(other, "C2"), 1.0)
    assert bbox.xlen == pytest.approx(180.0)
    assert bbox.ylen == pytest.approx(200.0)
    assert volume == pytest.approx(2 * 180.0 * 12.0 + (200.0 - 24.0) * 8.0)


@pytest.mark.parametrize("field", PROFILE_REQUIRED_FIELDS)
def test_a_missing_uc_dimension_is_refused(field):
    incomplete = dict(UC_SECTION)
    incomplete.pop(field)
    with pytest.raises(GeometryValidationError,
                       match="missing required UC geometry field"):
        build_uc_profile(incomplete, "C1")


@pytest.mark.parametrize("changes", [
    {"web_thickness": 0.0},
    {"web_thickness": 300.0},
    {"flange_thickness": 0.0},
    {"flange_thickness": 150.0},
])
def test_invalid_uc_dimensions_are_refused(changes):
    with pytest.raises(GeometryValidationError, match="geometrically inconsistent UC"):
        build_uc_profile(dict(UC_SECTION, **changes), "C1")


def test_uc_is_the_eighth_profile_builder():
    assert PROFILE_BUILDERS["UC"] is build_uc_profile
    assert sorted(PROFILE_BUILDERS) == [
        "EA", "FL", "PFC", "PL", "RHS", "SHS", "UB", "UC",
    ]


# ======================================================================================
# 2. UC admission through the real member adapter and single-part drawing verification.
# ======================================================================================
def _member_row(mark, section_name, length_mm, **overrides):
    row = {
        "mark": mark,
        "section_name": section_name,
        "section_name_raw": section_name,
        "section_family": "UC",
        "length_mm": length_mm,
        "grade": "300",
        "quantity": 1,
        "review_status": "approved",
        "source_page": 1,
        "source_drawing_id": "SYNTH-UC",
    }
    row.update(overrides)
    return row


def test_a_dimensioned_uc_member_reaches_a_verified_single_part_pdf(tmp_path):
    row = _member_row("C1", "TEST-UC-1", 4000.0)
    validated = real_member_to_validated_member(row, _Matcher({"TEST-UC-1": UC_SECTION}))
    geometry = generate_geometry(validated)
    assert geometry.section_family == "UC"
    bbox = geometry.solid.val().BoundingBox()
    assert bbox.xlen == pytest.approx(300.0)
    assert bbox.ylen == pytest.approx(300.0)
    assert bbox.zlen == pytest.approx(4000.0)

    path = tmp_path / "C1-part.pdf"
    generate_fabrication_drawing_pdf(
        geometry, path, quantity=1, material="300", date=FIXED_DATE,
        section_properties=dict(UC_SECTION),
        source_references=("SYNTH-UC page 1",),
    )
    assert path.exists() and path.stat().st_size > 0

    expectation = SinglePartArtifactExpectation(
        path=path, piece_mark="C1", section="TEST-UC-1",
        length_mm=4000.0, quantity=1,
    )
    dispatch = DrawingDispatchResult(
        connection_id=None,
        decision="AUTO",
        output_status="GENERATED",
        requested_formats=("pdf",),
        generated_files=(path,),
        generation_error=None,
    )
    verified = verify_drawing_artifact(dispatch)
    by_code = {check.code: check for check in verified.checks}
    for code in ("FILE_EXISTS", "ARTIFACT_HASH", "FORMAT_READABLE",
                 "DRAWING_CONTENT_PRESENT"):
        assert by_code[code].status == "PASSED", (code, by_code[code])
    # A standalone part has no reviewed connection assembly, so the connection-oriented
    # correspondence checks are honestly NOT_VERIFIABLE. The SINGLE-PART identity mechanism
    # is the existing check for this artifact kind and is verified directly.
    assert verified.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE
    identity = _single_part_identity_check(path, expectation)
    assert identity.status == "PASSED", identity


# ======================================================================================
# 3. The REAL captured 250UC73 member — admission succeeds, dimensions are absent.
# ======================================================================================
def _captured_250uc73():
    pages = json.loads(SARSFIELD_FABS.read_text())
    page = next(p for p in pages if p["page_number"] == 1)
    member = next(
        m for m in page["raw_members"] if m["section"] == "250UC73" and m["mark"] == "001")
    return page, member


def test_the_real_captured_250uc73_member_is_the_pinned_row():
    page, member = _captured_250uc73()
    assert page["drawing_number"] == "001"
    assert member["mark"] == "001"
    assert member["section"] == "250UC73"
    assert member["length_mm"] == 5402
    assert member["confidence"] == 90


def test_the_real_250uc73_is_admitted_by_family_but_stops_at_missing_dimensions(tmp_path):
    _page, captured = _captured_250uc73()
    row = _member_row(
        captured["mark"], captured["section"], captured["length_mm"],
        source_page=captured.get("source_page", 1),
        source_drawing_id="SARSFIELD-FABS",
    )
    # A weight-only row is the local evidence state: no authoritative dimensions exist.
    matcher = _Matcher({"250UC73": {"name": "250UC73", "family": "UC"}})

    validated = real_member_to_validated_member(row, matcher)
    assert validated.section == "250UC73"
    assert validated.section_properties["family"] == "UC"

    with pytest.raises(GeometryValidationError) as refused:
        generate_geometry(validated)
    message = str(refused.value)
    assert "missing required UC geometry field" in message
    for field in PROFILE_REQUIRED_FIELDS:
        assert field in message

    output = tmp_path / "250UC73-should-not-exist.pdf"
    assert not output.exists()


# ======================================================================================
# 4. EA and FLAT live-row mapping through the real CAD admission boundary.
# ======================================================================================
LIVE_EA = {
    "name": "90x90x10EA", "family": "EA", "leg_size": 90.0,
    "thickness": 10.0, "weight_per_metre": 13.3,
}
LIVE_FLAT = {
    "name": "100x10FL", "family": "FLAT", "width": 100.0,
    "thickness": 10.0, "weight_per_metre": 7.85,
}


def test_ea_leg_size_maps_to_width_without_mutating_or_renaming_the_source():
    source = dict(LIVE_EA)
    adapted = map_live_section_to_local(source)
    assert adapted == {
        "name": "90x90x10EA", "family": "EA", "width": 90.0,
        "thickness": 10.0, "weight_per_metre": 13.3,
    }
    assert "leg_size" not in adapted
    assert source == LIVE_EA          # source record untouched


def test_flat_maps_to_fl_and_pl_is_never_renamed():
    adapted = map_live_section_to_local(dict(LIVE_FLAT))
    assert adapted["family"] == "FL"
    assert adapted["name"] == "100x10FL"
    assert adapted["width"] == 100.0

    pl = {"name": "100X10PL", "family": "PL", "width": 100.0, "thickness": 10.0}
    assert map_live_section_to_local(dict(pl)) == pl


def test_a_canonical_ea_row_with_width_but_no_leg_size_passes_through():
    canonical = {"name": "90X10EA", "family": "EA", "width": 90.0, "thickness": 10.0}
    assert map_live_section_to_local(dict(canonical)) == canonical


def test_ea_with_neither_leg_size_nor_width_is_refused():
    with pytest.raises(ValueError, match="leg dimension"):
        map_live_section_to_local({"name": "BAD-EA", "family": "EA", "thickness": 10.0})


def test_a_live_ea_member_builds_a_genuine_l_section_through_the_production_adapter():
    row = _member_row("CL1", "90x90x10EA", 165.0, section_family="EA")
    row["section_name_raw"] = "90X10EA"       # the drawing's own token, preserved separately
    validated = real_member_to_validated_member(row, _Matcher({"90x90x10EA": LIVE_EA}))
    assert validated.section == "90x90x10EA"  # resolved catalogue identity
    assert row["section_name_raw"] == "90X10EA"
    assert validated.section_properties["family"] == "EA"
    assert validated.section_properties["width"] == 90.0
    geometry = generate_geometry(validated)
    assert geometry.section_family == "EA"
    bbox = geometry.solid.val().BoundingBox()
    assert bbox.xlen == pytest.approx(90.0)
    assert bbox.ylen == pytest.approx(90.0)
    assert bbox.zlen == pytest.approx(165.0)


def test_a_live_flat_member_builds_a_plate_and_reports_fl():
    row = _member_row("PL1", "100x10FL", 340.0, section_family="FLAT")
    validated = real_member_to_validated_member(row, _Matcher({"100x10FL": LIVE_FLAT}))
    assert validated.section_properties["family"] == "FL"
    geometry = generate_geometry(validated)
    assert geometry.section_family == "FL"
    bbox = geometry.solid.val().BoundingBox()
    assert bbox.xlen == pytest.approx(100.0)
    assert bbox.ylen == pytest.approx(10.0)
    assert bbox.zlen == pytest.approx(340.0)


def test_ea_without_a_mappable_leg_is_refused_at_the_cad_boundary():
    row = _member_row("CL2", "BAD-EA", 165.0, section_family="EA")
    matcher = _Matcher({"BAD-EA": {"name": "BAD-EA", "family": "EA", "thickness": 10.0}})
    with pytest.raises(GeometryValidationError, match="could not be adapted"):
        real_member_to_validated_member(row, matcher)


# ======================================================================================
# 5. Exact identity is still required — a suffix fallback never reaches CAD.
# ======================================================================================
def test_a_uc_suffix_fallback_is_still_refused_before_any_geometry():
    row = _member_row("C2", "200UC46", 4000.0)
    offered = dict(UC_SECTION, name="200UC46.2")
    matcher = _Matcher({"200UC46.2": offered}, resolution=RESOLUTION_SUFFIX_FALLBACK)
    with pytest.raises(GeometryValidationError) as refused:
        real_member_to_validated_member(row, matcher)
    message = str(refused.value)
    assert RESOLUTION_SUFFIX_FALLBACK in message
    assert "200UC46.2" in message
