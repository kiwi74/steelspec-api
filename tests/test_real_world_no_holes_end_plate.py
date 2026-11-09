"""MILESTONE 28 — EXPLICITLY REVIEWED ZERO-HOLE PLATE SUPPORT.

The synthetic reviewed answer below explicitly states `{"state": "NO_HOLES"}`. It does
not use Sarsfield's source annotations, inventory or reviewed answers, and it never
treats a missing hole list as a no-hole statement.

The slice proves:
  * NO_HOLES is an explicit reviewed state, distinct from absent/empty evidence;
  * the plate solid builds with no hole voids;
  * the connection and component-plate sheets state the reviewed absence and never
    print a zero-quantity normal hole pattern;
  * 7AG verifies the explicit NO_HOLES evidence;
  * existing one-, two- and four-hole behaviour is unchanged.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://no-holes-end-plate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "no-holes-end-plate-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import connections as connection_geometry  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_HOLES_VALUE,
    _validate_payload,
)
from app.cad_engine.real_connection_adapter import (  # noqa: E402
    real_connection_to_validated_connection,
)
from tests.test_real_world_single_hole_end_plate import (  # noqa: E402
    PLATE,
    _build as _build_single_hole,
    _record,
)

NO_HOLES = {"state": "NO_HOLES"}
NO_HOLES_PLATE = {
    key: value for key, value in PLATE.items()
    if key != "hole_pattern_owner_mark"
}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build_single_hole(
        tmp_path_factory.mktemp("no-holes-end-plate"),
        holes_answer=NO_HOLES,
        plate_answer=NO_HOLES_PLATE,
        connection_id="CONN-TEST-001-NO-HOLES",
    )


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


# ======================================================================================
# 1. Explicit review state, never inferred from missing evidence.
# ======================================================================================
def test_the_adapter_accepts_an_explicit_no_holes_state():
    validated = real_connection_to_validated_connection(_record(
        bolts=[], plate_hole_centres=None, holes_state="NO_HOLES",
        hole_pattern_owner_mark=None))
    assert validated.bolts == []
    assert validated.holes_state == "NO_HOLES"
    assert validated.plate_hole_centres is None


def test_missing_hole_evidence_is_not_no_holes():
    with pytest.raises(GeometryValidationError, match="no hole/bolt information"):
        real_connection_to_validated_connection(_record(
            bolts=[], plate_hole_centres=None, hole_pattern_owner_mark=None))


def test_no_holes_cannot_be_combined_with_hole_geometry():
    with pytest.raises(GeometryValidationError, match="cannot also carry bolt-hole data"):
        real_connection_to_validated_connection(_record(
            holes_state="NO_HOLES", hole_pattern_owner_mark=None))
    with pytest.raises(GeometryValidationError, match="cannot also carry explicit hole centres"):
        real_connection_to_validated_connection(_record(
            bolts=[], holes_state="NO_HOLES", hole_pattern_owner_mark=None))
    with pytest.raises(GeometryValidationError, match="cannot also carry hole_pattern_owner_mark"):
        real_connection_to_validated_connection(_record(
            bolts=[], plate_hole_centres=None, holes_state="NO_HOLES"))
    with pytest.raises(GeometryValidationError, match="not a supported reviewed state"):
        real_connection_to_validated_connection(_record(
            bolts=[], plate_hole_centres=None, holes_state="MAYBE",
            hole_pattern_owner_mark=None))


def test_the_reviewed_answer_requires_the_explicit_state_literal():
    assert _validate_payload(ANSWER_HOLES_VALUE, NO_HOLES) == NO_HOLES
    for invalid in (
        {"state": "NO_HOLES", "quantity": 1},
        {"state": "NO_HOLES", "diameter_mm": 26.0},
        {"state": "MAYBE"},
    ):
        with pytest.raises(ValueError):
            _validate_payload(ANSWER_HOLES_VALUE, invalid)


# ======================================================================================
# 2. Geometry: a solid plate with no hole voids.
# ======================================================================================
def test_the_plate_builds_without_holes():
    plate_spec = {"width": 250.0, "height": 210.0, "thickness": 10.0}
    solid = connection_geometry.build_plate_without_holes(plate_spec, "P1")
    bounds = solid.BoundingBox()
    assert (round(bounds.xlen, 6), round(bounds.ylen, 6), round(bounds.zlen, 6)) == (
        250.0, 210.0, 10.0)
    assert solid.faces("<Z").innerWires() == []

    built_solid, canonical = connection_geometry.build_connection_plate(
        plate_spec, NO_HOLES, None, "P1")
    assert canonical == []
    assert built_solid.faces("<Z").innerWires() == []


def test_a_no_holes_plate_cannot_carry_centres_in_the_geometry_builder():
    with pytest.raises(GeometryValidationError, match="cannot also carry reviewed hole centres"):
        connection_geometry.build_connection_plate(
            {"width": 250.0, "height": 210.0, "thickness": 10.0},
            NO_HOLES, ((70.0, 90.0),), "P1")


# ======================================================================================
# 3. Workflow, drawing output and 7AG verification.
# ======================================================================================
def test_the_no_holes_workflow_packages_and_verifies(built):
    assert built.acceptance.status == "ACCEPTED"
    assert built.package.status == "READY"
    record = built.workflow.connection_records[0]
    assert record.verification_result.verification_status == "VERIFIED"
    assert all(
        artifact.verification_status == "VERIFIED"
        for artifact in record.verification_result.artifacts)

    assembly = record.pipeline.reviewed_assembly
    assert assembly.connection.holes_state == "NO_HOLES"
    assert assembly.connection.bolts == []
    assert assembly.connection_geometry.holes_state == "NO_HOLES"
    assert assembly.connection_geometry.holes == []

    package_dir = Path(built.package.manifest_path).parent
    primary = next(item for item in built.package.items if item.artifact_kind is None)
    primary_text = _text(package_dir / primary.packaged_path)
    part = next(item for item in built.package.items if item.piece_mark == "P1")
    part_text = _text(package_dir / part.packaged_path)

    for text in (primary_text, part_text):
        assert "HOLES: NONE (REVIEWED NO_HOLES)" in text
        assert "HOLES: 0" not in text
        assert "0 × Ø" not in text
        assert "PATTERN:" not in text

    assert "NO-HOLE PLATE — COMPONENT DETAIL (REVIEWED)" in part_text
    assert "PLATE: 250 × 210 × 10 mm" in part_text


# ======================================================================================
# 4. Existing one-, two- and four-hole behaviour remains available.
# ======================================================================================
def test_the_existing_hole_patterns_are_unchanged():
    two = connection_geometry._compute_hole_centers(
        250.0, 210.0, {"quantity": 2, "vertical_spacing": 100.0}, "P1")
    assert two == [(125.0, 55.0), (125.0, 155.0)]
    four = connection_geometry._compute_hole_centers(
        250.0, 210.0,
        {"quantity": 4, "vertical_spacing": 70.0, "horizontal_spacing": 70.0},
        "P1")
    assert four == [
        (90.0, 70.0), (160.0, 70.0), (90.0, 140.0), (160.0, 140.0),
    ]
